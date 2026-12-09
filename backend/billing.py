import asyncio
import hmac
import logging
import os
from datetime import date, timedelta

import razorpay
from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Request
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


@router.get("/billing")
async def billing(member: dict = Depends(current_member)):
    _admin(member)
    org = await db.organizations.find_one({"tenant_id": tenant()}, {"_id": 0})
    plans = await db.plans.find({"active": True}, {"_id": 0}).sort("price_monthly", 1).to_list(50)
    pays = await db.billing_payments.find({"tenant_id": tenant()}, {"_id": 0}).sort("created_at", -1).to_list(50)
    return {"subscription": org.get("subscription"), "plans": plans, "payments": pays, "gst_rate": GST_RATE,
            "key_id": os.environ.get("RAZORPAY_KEY_ID", ""), "configured": bool(os.environ.get("RAZORPAY_KEY_ID") and os.environ.get("RAZORPAY_KEY_SECRET"))}


class OrderIn(BaseModel):
    plan_id: str
    cycle: str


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
    await audit({"user_id": "billing", "name": "Razorpay"}, "subscription_paid", "organizations", pay["tenant_id"],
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
    today = date.today()
    sent = 0
    for org in await db.organizations.find({"status": "active", "subscription.expiry_date": {"$gte": today.isoformat(),
                                                                                             "$lte": (today + timedelta(days=7)).isoformat()}}, {"_id": 0}).to_list(5000):
        sub = org["subscription"]
        key = f"{org['tenant_id']}:{sub['expiry_date']}"
        try:
            await db.reminders.insert_one({"_id": key, "tenant_id": org["tenant_id"], "expiry_date": sub["expiry_date"], "run_id": run_id, "at": now()})
        except Exception:
            continue
        days = (date.fromisoformat(sub["expiry_date"]) - today).days
        for u in await db.users.find({"tenant_id": org["tenant_id"], "role": "admin", "status": {"$ne": "revoked"}}, {"_id": 0, "email": 1}).to_list(50):
            if u.get("email"):
                await emailer.send_expiry_reminder(base_url, u["email"], org["name"], sub["plan_name"], sub["expiry_date"], days)
                sent += 1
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
