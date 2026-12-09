import asyncio
import hashlib
import hmac
from decimal import Decimal, InvalidOperation
import logging
import os
from datetime import date, datetime, timedelta, timezone

import razorpay
from fastapi import APIRouter, BackgroundTasks, Depends, Form, Header, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

import emailer
from core import audit, current_member, db, new_id, now, r2, set_tenant, tenant
from platform_api import build_subscription

router = APIRouter(prefix="/api")
log = logging.getLogger(__name__)
GST_RATE = 18


def app_url(request: Request) -> str:
    host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or "").split(",")[0].strip()
    return os.environ.get("APP_PUBLIC_URL") or f"https://{host}"


def _client():
    kid, sec = os.environ.get("RAZORPAY_KEY_ID"), os.environ.get("RAZORPAY_KEY_SECRET")
    if not kid or not sec:
        raise HTTPException(503, "Online payments are not configured yet")
    return razorpay.Client(auth=(kid, sec))


def _admin(member):
    if member["role"] != "admin":
        raise HTTPException(403, "Only your organisation admin can manage billing")


class OrderIn(BaseModel):
    plan_id: str
    cycle: str


@router.get("/billing")
async def billing(member: dict = Depends(current_member)):
    _admin(member)
    org = await db.organizations.find_one({"tenant_id": tenant()}, {"_id": 0})
    plans = await db.plans.find({"active": True}, {"_id": 0}).sort("price_monthly", 1).to_list(50)
    pays = await db.billing_payments.find({"tenant_id": tenant()}, {"_id": 0}).sort("created_at", -1).to_list(50)
    return {"subscription": org.get("subscription"), "plans": plans, "payments": pays, "gst_rate": GST_RATE,
            "key_id": os.environ.get("RAZORPAY_KEY_ID", ""), "configured": _razorpay_on() or _payu_on(),
            "providers": [p for p, on in (("razorpay", _razorpay_on()), ("payu", _payu_on())) if on]}


def _razorpay_on():
    return bool(os.environ.get("RAZORPAY_KEY_ID") and os.environ.get("RAZORPAY_KEY_SECRET"))


def _payu_on():
    return bool(os.environ.get("PAYU_KEY") and os.environ.get("PAYU_SALT"))


async def _priced(body):
    plan = await db.plans.find_one({"id": body.plan_id, "active": True}, {"_id": 0})
    if not plan or body.cycle not in {"monthly", "yearly"}:
        raise HTTPException(422, "Choose a valid plan and billing cycle")
    base = plan["price_yearly"] if body.cycle == "yearly" else plan["price_monthly"]
    return plan, base, r2(base * (1 + GST_RATE / 100))


def _sha512(v: str) -> str:
    return hashlib.sha512(v.encode()).hexdigest()


@router.post("/billing/payu/order")
async def payu_order(body: OrderIn, request: Request, member: dict = Depends(current_member)):
    _admin(member)
    if not _payu_on():
        raise HTTPException(503, "PayU is not configured yet")
    plan, base, total = await _priced(body)
    key, salt = os.environ["PAYU_KEY"], os.environ["PAYU_SALT"]
    txnid = "EC" + new_id().replace("-", "")[:20]
    amount = f"{total:.2f}"
    org = await db.organizations.find_one({"tenant_id": tenant()}, {"_id": 0, "name": 1})
    first = (member.get("name") or "Admin").split(" ")[0][:40]
    email = member.get("email") or "billing@example.com"
    info = f"Enterprise Connect {plan['name']} {body.cycle}"
    await db.billing_payments.insert_one({"id": new_id(), "tenant_id": tenant(), "provider": "payu", "order_id": txnid, "plan_id": plan["id"],
                                          "plan_name": plan["name"], "cycle": body.cycle, "base_amount": base, "gst": r2(total - base), "amount": total,
                                          "amount_str": amount, "status": "created", "created_by": member["user_id"], "created_at": now()})
    cb = f"{app_url(request)}/api/billing/payu/callback"
    h = _sha512("|".join([key, txnid, amount, info, first, email, *[""] * 5, *[""] * 5, salt]))
    return {"action": os.environ["PAYU_PAYMENT_URL"], "fields": {"key": key, "txnid": txnid, "amount": amount, "productinfo": info, "firstname": first,
            "email": email, "phone": "9999999999", "surl": cb, "furl": cb, "hash": h, "service_provider": "payu_paisa"}, "org": org.get("name", "")}


@router.post("/billing/payu/callback")
async def payu_callback(request: Request, key: str = Form(""), txnid: str = Form(""), amount: str = Form(""), productinfo: str = Form(""),
                        firstname: str = Form(""), email: str = Form(""), status: str = Form(""), hash: str = Form(""), mihpayid: str = Form(""),
                        udf1: str = Form(""), udf2: str = Form(""), udf3: str = Form(""), udf4: str = Form(""), udf5: str = Form(""), additional_charges: str = Form("")):
    base = app_url(request)
    pay = await db.billing_payments.find_one({"order_id": txnid, "provider": "payu"}, {"_id": 0})
    if not pay or not _payu_on() or key != os.environ["PAYU_KEY"]:
        return RedirectResponse(f"{base}/app/billing?payment=invalid", 303)
    raw = ("" if not additional_charges else additional_charges + "|") + "|".join([os.environ["PAYU_SALT"], status, "", "", "", "", "", udf5, udf4, udf3, udf2, udf1, email, firstname, productinfo, amount, txnid, key])
    try:
        same_amount = Decimal(amount).quantize(Decimal("0.01")) == Decimal(pay["amount_str"])
    except InvalidOperation:
        same_amount = False
    if not hmac.compare_digest(_sha512(raw), hash) or not same_amount:
        log.warning("PayU callback verification failed for %s", txnid)
        return RedirectResponse(f"{base}/app/billing?payment=invalid", 303)
    if status.lower() != "success":
        await db.billing_payments.update_one({"order_id": txnid, "status": "created"}, {"$set": {"status": "failed", "payu_status": status}})
        return RedirectResponse(f"{base}/app/billing?payment=failed", 303)
    res = await apply_payment(txnid, mihpayid, "payu")
    return RedirectResponse(f"{base}/app/billing?payment={'success' if res and res.get('status') == 'paid' else 'invalid'}", 303)


@router.post("/billing/order")
async def create_order(body: OrderIn, member: dict = Depends(current_member)):
    _admin(member)
    plan = await db.plans.find_one({"id": body.plan_id, "active": True}, {"_id": 0})
    if not plan or body.cycle not in {"monthly", "yearly"}:
        raise HTTPException(422, "Choose a valid plan and billing cycle")
    base = plan["price_yearly"] if body.cycle == "yearly" else plan["price_monthly"]
    total = r2(base * (1 + GST_RATE / 100))
    rid = new_id()
    order = await run_in_threadpool(_client().order.create, {"amount": int(round(total * 100)), "currency": "INR", "receipt": rid[:36],
                                                              "notes": {"tenant_id": tenant(), "plan": plan["name"], "cycle": body.cycle}})
    await db.billing_payments.insert_one({"id": rid, "tenant_id": tenant(), "order_id": order["id"], "plan_id": plan["id"], "plan_name": plan["name"],
                                          "cycle": body.cycle, "base_amount": base, "gst": r2(total - base), "amount": total, "status": "created",
                                          "created_by": member["user_id"], "created_at": now()})
    org = await db.organizations.find_one({"tenant_id": tenant()}, {"_id": 0, "name": 1})
    return {"order_id": order["id"], "amount": order["amount"], "currency": "INR", "key_id": os.environ["RAZORPAY_KEY_ID"],
            "name": org.get("name", ""), "email": member.get("email", ""), "description": f"{plan['name']} plan · {body.cycle}"}


async def apply_payment(order_id: str, payment_id: str, source: str):
    pay = await db.billing_payments.find_one_and_update({"order_id": order_id, "status": "created"},
                                                         {"$set": {"status": "paid", "payment_id": payment_id, "paid_at": now(), "source": source}})
    if not pay:
        return await db.billing_payments.find_one({"order_id": order_id}, {"_id": 0})
    set_tenant(pay["tenant_id"])
    org = await db.organizations.find_one({"tenant_id": pay["tenant_id"]}, {"_id": 0})
    cur = org.get("subscription") or {}
    start = date.today()
    if cur.get("expiry_date") and cur["expiry_date"] >= start.isoformat() and cur.get("plan_id") == pay["plan_id"]:
        start = date.fromisoformat(cur["expiry_date"]) + timedelta(days=1)
    sub = await build_subscription(pay["plan_id"], pay["cycle"], start.isoformat())
    await db.organizations.update_one({"tenant_id": pay["tenant_id"]}, {"$set": {"subscription": sub, "plan": sub["plan_name"], "seat_limit": sub["max_users"]}})
    await db.billing_payments.update_one({"order_id": order_id}, {"$set": {"valid_from": sub["start_date"], "valid_until": sub["expiry_date"]}})
    await audit({"user_id": "billing", "name": "PayU" if source == "payu" else "Razorpay"}, "subscription_paid", "organizations", pay["tenant_id"],
                f"{pay['plan_name']} {pay['cycle']} ₹{pay['amount']} until {sub['expiry_date']}")
    return await db.billing_payments.find_one({"order_id": order_id}, {"_id": 0})


class VerifyIn(BaseModel):
    razorpay_order_id: str
    razorpay_payment_id: str
    razorpay_signature: str


@router.post("/billing/verify")
async def verify(body: VerifyIn, member: dict = Depends(current_member)):
    _admin(member)
    if not await db.billing_payments.find_one({"order_id": body.razorpay_order_id, "tenant_id": tenant()}):
        raise HTTPException(404, "Order not found")
    try:
        _client().utility.verify_payment_signature(body.model_dump())
    except razorpay.errors.SignatureVerificationError:
        await db.billing_payments.update_one({"order_id": body.razorpay_order_id, "status": "created"}, {"$set": {"status": "failed"}})
        raise HTTPException(400, "Payment signature could not be verified")
    return await apply_payment(body.razorpay_order_id, body.razorpay_payment_id, "checkout")


@router.post("/billing/webhook")
async def webhook(request: Request, x_razorpay_signature: str = Header("")):
    secret = os.environ.get("RAZORPAY_WEBHOOK_SECRET")
    raw = await request.body()
    if not secret:
        raise HTTPException(503, "Webhook not configured")
    try:
        _client().utility.verify_webhook_signature(raw.decode(), x_razorpay_signature, secret)
    except razorpay.errors.SignatureVerificationError:
        raise HTTPException(400, "Bad signature")
    evt = await request.json()
    if evt.get("event") in {"payment.captured", "order.paid"}:
        p = evt["payload"]["payment"]["entity"]
        await apply_payment(p["order_id"], p["id"], "webhook")
    return {"ok": True}


# ---------- Expiry reminders (cron) ----------
async def run_reminders(base_url: str, run_id: str):
    today = (datetime.now(timezone.utc) + timedelta(hours=5, minutes=30)).date()
    sent = 0
    for org in await db.organizations.find({"status": "active", "subscription.expiry_date": {"$gte": today.isoformat(),
                                                                                             "$lte": (today + timedelta(days=7)).isoformat()}}, {"_id": 0}).to_list(5000):
        sub = org["subscription"]
        key = f"{org['tenant_id']}:{sub['expiry_date']}"
        if await db.reminders.find_one({"_id": key, "status": "sent"}):
            continue
        days = (date.fromisoformat(sub["expiry_date"]) - today).days
        ok = 0
        for u in await db.users.find({"tenant_id": org["tenant_id"], "role": "admin", "status": {"$ne": "revoked"}}, {"_id": 0, "email": 1}).to_list(50):
            if u.get("email") and await emailer.send_expiry_reminder(base_url, u["email"], org["name"], sub["plan_name"], sub["expiry_date"], days):
                ok += 1
        sent += ok
        await db.reminders.update_one({"_id": key}, {"$set": {"tenant_id": org["tenant_id"], "expiry_date": sub["expiry_date"], "run_id": run_id, "at": now(),
                                                             "status": "sent" if ok else "failed"}}, upsert=True)
    log.info("expiry reminders run %s: %s emails", run_id, sent)


@router.post("/cron/expiry-reminders")
async def cron_reminders(request: Request, tasks: BackgroundTasks, authorization: str = Header("")):
    # Cron endpoints must ack 2xx immediately; enqueue/background the actual work.
    secret = os.environ.get("WEBHOOK_CRON_SECRET", "")
    token = authorization[7:] if authorization.lower().startswith("bearer ") else ""
    if not secret or not token or not hmac.compare_digest(token, secret):
        raise HTTPException(401, "Unauthorized")
    run_id = request.headers.get("x-webhook-id") or new_id()
    try:
        await db.cron_runs.insert_one({"_id": run_id, "name": "expiry-reminders", "at": now()})
    except Exception:
        return {"ok": True, "duplicate": True}
    tasks.add_task(run_reminders, app_url(request), run_id)
    return {"ok": True}


__all__ = ["router", "app_url", "asyncio"]
