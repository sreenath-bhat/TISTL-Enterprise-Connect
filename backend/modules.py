from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException

from core import ROLES, audit, current_member, db, get_org, now, r2, set_tenant, tenant, today
from hr import HR_ADMIN
from logic import ACCOUNT_NAMES, ACTIONS, ENTITIES, approval_rule, fail, get_doc, insert, post_journal, request_approval, save

router = APIRouter(prefix="/api")
ALL = set(ROLES)
STAFF = ALL - {"admin", "finance"}
ACCOUNT_NAMES.update({"1050": "Employee Advances", "1500": "Fixed Assets", "4200": "Gain on Asset Disposal", "5400": "Loss on Asset Disposal",
                      "5150": "Travel & Business Expenses"})
EXPENSE_LIMITS = {"travel": 25000, "lodging": 6000, "food": 2000, "local_conveyance": 1500, "other": 5000}
CAND_STAGES = ["applied", "screening", "interview", "offered", "hired", "rejected"]

ENTITIES.update({
    "job_requisitions": dict(module="hr", prefix="REQ", required=["title", "positions"], search=["title", "number", "department_name"],
                             roles=(HR_ADMIN | {"operations"}, HR_ADMIN), status="draft", editable={"draft", "rejected"}),
    "candidates": dict(module="hr", prefix="CAN", required=["name", "email", "requisition_id"], search=["name", "email", "number", "requisition_title"],
                       roles=(HR_ADMIN, HR_ADMIN), status="applied", unique=["email"]),
    "interviews": dict(module="hr", required=["candidate_id", "scheduled_at"], search=["candidate_name", "interviewer_name"], roles=(HR_ADMIN, HR_ADMIN),
                       status="scheduled"),
    "expense_claims": dict(module="finance", prefix="EXP", required=["kind", "category", "amount", "date"], search=["number", "employee_name", "purpose"],
                           roles=(ALL, ALL), own=STAFF, status="draft", editable={"draft", "rejected"}),
    "assets": dict(module="inventory", prefix="AST", required=["name", "category", "purchase_cost"], search=["name", "number", "serial_no", "custodian_name"],
                   roles=(ALL, {"admin", "operations", "finance"}), own=ALL - {"admin", "operations", "finance"}, own_field="custodian_email",
                   own_value="email", status="in_stock", unique=["serial_no"]),
    "contracts": dict(module="crm", prefix="CT", required=["title", "party_type", "start_date", "end_date"], search=["title", "number", "party_name"],
                      roles=({"admin", "sales", "finance", "operations"}, {"admin", "sales", "finance", "operations"}), status="draft",
                      editable={"draft", "rejected"}),
})


def _date(v, label):
    try:
        return date.fromisoformat(str(v)[:10])
    except ValueError:
        fail(422, f"{label} must be a date")


async def prepare_modules(entity, doc, member, creating):
    if entity == "job_requisitions":
        doc["positions"] = int(doc.get("positions") or 0)
        if doc["positions"] < 1:
            fail(422, "Positions must be at least 1")
        doc["department_name"] = (await get_doc("departments", doc["department_id"]))["name"] if doc.get("department_id") else ""
        doc["budget_ctc"] = r2(doc.get("budget_ctc"))
        doc.setdefault("filled", 0)
    if entity == "candidates":
        doc["email"] = doc["email"].strip().lower()
        req = await get_doc("job_requisitions", doc["requisition_id"])
        if creating and req["status"] != "approved":
            fail(409, "Candidates can only be added to an approved requisition")
        doc.update(requisition_title=req["title"], department_id=req.get("department_id"), department_name=req.get("department_name", ""))
    if entity == "interviews":
        c = await get_doc("candidates", doc["candidate_id"])
        doc["candidate_name"] = c["name"]
        if doc.get("interviewer_id"):
            u = await db.users.find_one({"user_id": doc["interviewer_id"], "tenant_id": tenant()}, {"_id": 0, "name": 1})
            doc["interviewer_name"] = (u or {}).get("name", "")
    if entity == "expense_claims":
        if doc["kind"] not in {"claim", "advance"}:
            fail(422, "Kind must be claim or advance")
        if doc["category"] not in EXPENSE_LIMITS:
            fail(422, "Unknown expense category")
        doc["amount"] = r2(doc["amount"])
        if doc["amount"] <= 0:
            fail(422, "Amount must be more than zero")
        _date(doc["date"], "Date")
        if creating:
            doc.update(employee_name=member.get("name", ""), employee_email=(member.get("email") or "").lower(), employee_user_id=member["user_id"])
        limits = {**EXPENSE_LIMITS, **((await get_org()).get("expense_limits") or {})}
        cap = float(limits.get(doc["category"]) or 0)
        doc["policy_limit"] = cap
        doc["policy_breach"] = doc["kind"] == "claim" and cap > 0 and doc["amount"] > cap
        if doc["kind"] == "claim" and doc["amount"] > 500 and not doc.get("file_id"):
            fail(422, "Attach a receipt for claims above ₹500")
        if doc["kind"] == "claim":
            doc["fraud_flags"], doc["duplicate_of"] = await duplicate_check(doc)
    if entity == "assets":
        doc["purchase_cost"] = r2(doc["purchase_cost"])
        doc["useful_life_years"] = float(doc.get("useful_life_years") or 3)
        doc["salvage_value"] = r2(doc.get("salvage_value"))
        if doc["useful_life_years"] <= 0 or doc["salvage_value"] > doc["purchase_cost"]:
            fail(422, "Useful life must be positive and salvage value cannot exceed cost")
        doc["book_value"] = book_value(doc)
        doc.setdefault("movements", [])
        if doc.get("vendor_id"):
            doc["vendor_name"] = (await get_doc("vendors", doc["vendor_id"]))["name"]
    if entity == "contracts":
        s, e = _date(doc["start_date"], "Start date"), _date(doc["end_date"], "End date")
        if e <= s:
            fail(422, "End date must be after start date")
        if doc["party_type"] not in {"customer", "vendor"}:
            fail(422, "Party must be customer or vendor")
        ref = ("accounts", "account_id") if doc["party_type"] == "customer" else ("vendors", "vendor_id")
        if not doc.get(ref[1]):
            fail(422, f"Choose the {doc['party_type']}")
        doc["party_name"] = (await get_doc(ref[0], doc[ref[1]]))["name"]
        doc["value"] = r2(doc.get("value"))
        doc["notice_days"] = int(doc.get("notice_days") or 30)
        doc.setdefault("renewals", [])


def book_value(a: dict, on: date = None) -> float:
    if not a.get("purchase_date"):
        return r2(a["purchase_cost"])
    years = max(0.0, ((on or date.today()) - _date(a["purchase_date"], "Purchase date")).days / 365.25)
    dep = (a["purchase_cost"] - a.get("salvage_value", 0)) / a["useful_life_years"] * years
    return r2(max(a.get("salvage_value", 0), a["purchase_cost"] - dep))


# ---------- Approval-routed submits ----------
async def _submit(entity, d, m, title, amount, default_role, ok_status="draft"):
    if d["status"] not in {ok_status, "rejected"}:
        fail(409, "Only draft records can be submitted")
    d = await save(entity, d, m, "submit", {"status": "pending_approval", "submitted_at": now()})
    await request_approval(entity, d, m, title, amount, "Submitted for approval", default_role, await approval_rule(entity, amount))
    return d


async def req_submit(d, b, m):
    return await _submit("job_requisitions", d, m, f"Requisition {d['number']}: {d['title']} × {d['positions']}", d.get("budget_ctc", 0) * d["positions"], "admin")


async def req_close(d, b, m):
    return await save("job_requisitions", d, m, "close", {"status": "closed"})


async def cand_advance(d, b, m):
    order = ["applied", "screening", "interview"]
    if d["status"] not in order[:-1]:
        fail(409, "Candidate cannot advance from this stage")
    return await save("candidates", d, m, "advance", {"status": order[order.index(d["status"]) + 1]})


async def cand_offer(d, b, m):
    if d["status"] not in {"interview", "screening"}:
        fail(409, "Offer after screening or interview")
    ctc, doj = r2(b.get("offer_ctc")), b.get("joining_date")
    if ctc <= 0:
        fail(422, "Offer CTC is required")
    _date(doj, "Joining date")
    return await save("candidates", d, m, "offer", {"status": "offered", "offer_ctc": ctc, "joining_date": doj, "offered_at": now()})


async def cand_reject(d, b, m):
    if d["status"] in {"hired", "rejected"}:
        fail(409, "Candidate is already closed")
    if not (b.get("reason") or "").strip():
        fail(422, "Reason is required")
    return await save("candidates", d, m, "reject", {"status": "rejected", "reject_reason": b["reason"]})


async def cand_hire(d, b, m):
    if d["status"] != "offered":
        fail(409, "Only candidates with an offer can be hired")
    res = await db.candidates.update_one({"id": d["id"], "status": "offered", "employee_id": {"$in": [None, ""]}}, {"$set": {"status": "hiring"}})
    if not res.modified_count:
        fail(409, "Candidate is already being hired")
    req = await get_doc("job_requisitions", d["requisition_id"])
    try:
        emp = await insert("employees", {"name": d["name"], "email": d["email"], "phone": d.get("phone", ""), "designation": req["title"],
                                         "department_id": req.get("department_id") or None, "date_of_joining": d["joining_date"],
                                         "ctc_annual": d["offer_ctc"], "employment_type": "full_time",
                                         "probation_end": (_date(d["joining_date"], "Joining date") + timedelta(days=180)).isoformat()}, m)
    except Exception:
        await db.candidates.update_one({"id": d["id"]}, {"$set": {"status": "offered"}})
        raise
    for i, t in enumerate(["Collect joining documents", "Laptop, email & system access", "Bank, PF & ESI details", "Induction & policy acknowledgement"]):
        await insert("tasks", {"title": f"{t} — {d['name']}", "due_date": d["joining_date"], "priority": "high", "team": "onboarding",
                               "description": f"Joining checklist for {emp['number']}", "employee_id": emp["id"], "order": i}, m)
    filled = req.get("filled", 0) + 1
    await db.job_requisitions.update_one({"id": req["id"]}, {"$set": {"filled": filled, **({"status": "filled"} if filled >= req["positions"] else {})}})
    await db.candidates.update_one({"id": d["id"]}, {"$set": {"status": "offered"}})
    return await save("candidates", {**d, "status": "offered"}, m, "hire", {"status": "hired", "employee_id": emp["id"], "employee_number": emp["number"]})


async def interview_complete(d, b, m):
    if d["status"] != "scheduled":
        fail(409, "Interview already completed")
    rating = int(b.get("rating") or 0)
    if not 1 <= rating <= 5 or not (b.get("feedback") or "").strip():
        fail(422, "Rating (1-5) and feedback are required")
    return await save("interviews", d, m, "complete", {"status": "completed", "rating": rating, "feedback": b["feedback"], "recommendation": b.get("recommendation", "")})


async def exp_submit(d, b, m):
    flags = d.get("fraud_flags") or []
    if flags and not (b.get("explanation") or "").strip():
        fail(409, "This claim looks like an earlier one (" + "; ".join(flags) + "). Add an explanation to submit it anyway.")
    if flags:
        d = await save("expense_claims", d, m, "explain_duplicate", {"duplicate_explanation": b["explanation"].strip()})
    d2 = await _submit("expense_claims", d, m, f"{d['kind'].title()} {d['number']} · {d['employee_name']} · {d['category']}"
                       + (" · ⚠ possible duplicate" if flags else ""), d["amount"], "finance")
    if flags:
        await db.approvals.update_one({"record_id": d["id"], "status": "pending"}, {"$set": {"reason": "Possible duplicate: " + "; ".join(flags)
                                                                                        + f" — employee says: {b['explanation'].strip()}"}})
    return d2


async def exp_settle(d, b, m):
    if m["role"] not in {"admin", "finance"}:
        fail(403, "Only finance can settle claims")
    if d.get("employee_user_id") == m["user_id"]:
        fail(403, "You cannot settle your own claim")
    if d["status"] != "approved":
        fail(409, "Only approved claims can be settled")
    claimed = await db.expense_claims.find_one_and_update({"id": d["id"], "status": "approved"}, {"$set": {"status": "settling"}})
    if not claimed:
        fail(409, "Claim is already being settled")
    try:
        if d["kind"] == "advance":
            j = await post_journal(today(), f"Advance {d['number']} to {d['employee_name']}", [("1050", d["amount"], 0), ("1010", 0, d["amount"])], d["number"], "expenses", m)
            fields = {"status": "disbursed", "advance_balance": d["amount"], "journal_id": j["id"], "settled_at": now()}
        else:
            adv_used, left = [], d["amount"]
            for a in await db.expense_claims.find({"tenant_id": tenant(), "kind": "advance", "status": "disbursed", "employee_user_id": d["employee_user_id"],
                                                   "advance_balance": {"$gt": 0}}, {"_id": 0}).sort("date", 1).to_list(50):
                use = min(left, a["advance_balance"])
                if use <= 0:
                    break
                adv_used.append((a, use))
                left = r2(left - use)
            offset = r2(d["amount"] - left)
            lines = [("5150", d["amount"], 0)] + ([("1050", 0, offset)] if offset else []) + ([("1010", 0, left)] if left else [])
            j = await post_journal(today(), f"Expense claim {d['number']} · {d['employee_name']}", lines, d["number"], "expenses", m)
            for a, use in adv_used:
                bal = r2(a["advance_balance"] - use)
                await db.expense_claims.update_one({"id": a["id"]}, {"$set": {"advance_balance": bal, **({"status": "settled"} if bal <= 0 else {})}})
            fields = {"status": "reimbursed", "advance_adjusted": offset, "paid_amount": left, "journal_id": j["id"], "settled_at": now()}
    except Exception:
        await db.expense_claims.update_one({"id": d["id"]}, {"$set": {"status": "approved"}})
        raise
    return await save("expense_claims", {**d, "status": "settling"}, m, "settle", fields)


def _move(a, kind, m, note=""):
    return [*a.get("movements", []), {"kind": kind, "by": m.get("name", ""), "custodian": a.get("custodian_name", ""), "note": note, "at": now()}]


async def asset_allocate(d, b, m):
    if d["status"] != "in_stock":
        fail(409, "Only in-stock assets can be allocated")
    emp = await get_doc("employees", b.get("employee_id") or "")
    d2 = {**d, "custodian_name": emp["name"]}
    return await save("assets", d, m, "allocate", {"status": "allocated", "custodian_id": emp["id"], "custodian_name": emp["name"], "custodian_email": emp["email"],
                                                   "allocated_on": today(), "movements": _move(d2, "allocated", m, b.get("note", ""))})


async def asset_return(d, b, m):
    if d["status"] != "allocated":
        fail(409, "Asset is not allocated")
    return await save("assets", d, m, "return", {"status": "in_stock", "movements": _move(d, "returned", m, b.get("note", "")),
                                                 "custodian_id": None, "custodian_name": "", "custodian_email": ""})


async def asset_maintenance(d, b, m):
    if d["status"] not in {"in_stock", "allocated"}:
        fail(409, "Asset cannot go to maintenance now")
    if not (b.get("note") or "").strip():
        fail(422, "Describe the issue")
    return await save("assets", d, m, "maintenance", {"status": "in_maintenance", "prior_status": d["status"], "movements": _move(d, "maintenance", m, b["note"])})


async def asset_repaired(d, b, m):
    if d["status"] != "in_maintenance":
        fail(409, "Asset is not in maintenance")
    cost = r2(b.get("cost"))
    return await save("assets", d, m, "repaired", {"status": d.get("prior_status") or "in_stock", "maintenance_cost": r2(d.get("maintenance_cost", 0) + cost),
                                                   "movements": _move(d, "repaired", m, f"cost ₹{cost}")})


async def asset_dispose(d, b, m):
    if d["status"] == "disposed":
        fail(409, "Asset already disposed")
    if d["status"] == "allocated":
        fail(409, "Return the asset before disposal")
    sale, bv = r2(b.get("sale_value")), book_value(d)
    diff = r2(sale - bv)
    lines = [("1010", sale, 0), ("1500", 0, bv)] + ([("4200", 0, diff)] if diff > 0 else [("5400", -diff, 0)] if diff < 0 else [])
    j = await post_journal(today(), f"Disposal of {d['number']} {d['name']}", lines, d["number"], "assets", m) if bv or sale else None
    return await save("assets", d, m, "dispose", {"status": "disposed", "disposed_on": today(), "sale_value": sale, "book_value": bv, "gain_loss": diff,
                                                  "journal_id": (j or {}).get("id"), "movements": _move(d, "disposed", m, f"sold ₹{sale}")})


async def contract_submit(d, b, m):
    return await _submit("contracts", d, m, f"Contract {d['number']}: {d['title']} · {d['party_name']}", d.get("value", 0), "admin")


async def contract_activate(d, b, m):
    if d["status"] != "approved":
        fail(409, "Only approved contracts can be activated")
    return await save("contracts", d, m, "activate", {"status": "active", "activated_at": now()})


async def contract_renew(d, b, m):
    if d["status"] not in {"active", "expired"}:
        fail(409, "Only active or expired contracts can be renewed")
    new_end = _date(b.get("new_end_date"), "New end date")
    if new_end <= _date(d["end_date"], "End date"):
        fail(422, "New end date must be after the current end date")
    hist = [*d.get("renewals", []), {"from": d["end_date"], "to": new_end.isoformat(), "value": d.get("value"), "by": m.get("name", ""), "at": now()}]
    return await save("contracts", d, m, "renew", {"status": "active", "end_date": new_end.isoformat(), "value": r2(b.get("value") or d.get("value")),
                                                   "renewals": hist, "renewal_task_id": None})


async def contract_terminate(d, b, m):
    if d["status"] not in {"active", "approved"}:
        fail(409, "Only active contracts can be terminated")
    if not (b.get("reason") or "").strip():
        fail(422, "Reason is required")
    return await save("contracts", d, m, "terminate", {"status": "terminated", "terminated_on": today(), "termination_reason": b["reason"]})


async def contract_reminders() -> int:
    n, td = 0, date.today()
    for c in await db.contracts.find({"status": "active"}, {"_id": 0}).to_list(5000):
        try:
            set_tenant(c["tenant_id"])
            end = date.fromisoformat(c["end_date"])
            sysm = {"user_id": "system", "name": "System", "role": "admin", "email": "", "plan_modules": ["work"]}
            if end < td:
                await db.contracts.update_one({"id": c["id"], "status": "active"}, {"$set": {"status": "expired"}})
                await audit(sysm, "expire", "contracts", c["id"], c["number"])
            elif end - timedelta(days=c.get("notice_days", 30)) <= td and not c.get("renewal_task_id"):
                owner = await db.users.find_one({"user_id": c["created_by"], "tenant_id": c["tenant_id"], "status": {"$ne": "revoked"}}, {"_id": 0, "user_id": 1}) \
                    or await db.users.find_one({"tenant_id": c["tenant_id"], "role": "admin", "status": {"$ne": "revoked"}}, {"_id": 0, "user_id": 1})
                t = await insert("tasks", {"title": f"Renewal due: {c['number']} {c['title']}", "due_date": (end - timedelta(days=1)).isoformat(),
                                           "assignee_id": (owner or {}).get("user_id") or "", "priority": "high", "team": "contracts",
                                           "description": f"Contract with {c['party_name']} ends {c['end_date']}. Renew or let it lapse."}, sysm)
                await db.contracts.update_one({"id": c["id"]}, {"$set": {"renewal_task_id": t["id"]}})
                n += 1
        except Exception as exc:
            import logging
            logging.getLogger(__name__).exception("renewal reminder failed for %s: %s", c.get("number"), exc)
    return n


ACTIONS.update({
    ("job_requisitions", "submit"): req_submit, ("job_requisitions", "close"): req_close,
    ("candidates", "advance"): cand_advance, ("candidates", "offer"): cand_offer, ("candidates", "reject"): cand_reject, ("candidates", "hire"): cand_hire,
    ("interviews", "complete"): interview_complete,
    ("expense_claims", "submit"): exp_submit, ("expense_claims", "submit_explained"): exp_submit, ("expense_claims", "settle"): exp_settle,
    ("assets", "allocate"): asset_allocate, ("assets", "return"): asset_return, ("assets", "maintenance"): asset_maintenance,
    ("assets", "repaired"): asset_repaired, ("assets", "dispose"): asset_dispose,
    ("contracts", "submit"): contract_submit, ("contracts", "activate"): contract_activate, ("contracts", "renew"): contract_renew,
    ("contracts", "terminate"): contract_terminate,
})


@router.get("/expenses/policy")
async def expense_policy(member: dict = Depends(current_member)):
    return {**EXPENSE_LIMITS, **((await get_org()).get("expense_limits") or {})}


def _norm(s: str) -> str:
    import re
    return " ".join(w for w in re.sub(r"[^a-z0-9 ]", " ", (s or "").lower()).split() if w not in {"pvt", "ltd", "private", "limited", "the", "and", "restaurant", "hotel"})


async def duplicate_check(doc: dict):
    from difflib import SequenceMatcher
    flags, dups = [], []
    try:
        d0 = date.fromisoformat(doc["date"][:10])
    except ValueError:
        return flags, dups
    lo, hi = doc["amount"] * 0.98, doc["amount"] * 1.02
    q = {"tenant_id": tenant(), "kind": "claim", "id": {"$ne": doc.get("id")}, "status": {"$ne": "rejected"},
         "$or": [{"amount": {"$gte": lo, "$lte": hi}, "date": {"$gte": (d0 - timedelta(days=3)).isoformat(), "$lte": (d0 + timedelta(days=3)).isoformat()}},
                 *([{"receipt_hash": doc["receipt_hash"]}] if doc.get("receipt_hash") else []),
                 *([{"merchant_gstin": doc["merchant_gstin"], "amount": {"$gte": lo, "$lte": hi}}] if doc.get("merchant_gstin") else [])]}
    me = _norm(doc.get("merchant") or doc.get("purpose", "").split(":")[0])
    for o in await db.expense_claims.find(q, {"_id": 0, "number": 1, "merchant": 1, "purpose": 1, "receipt_hash": 1, "employee_name": 1, "amount": 1,
                                             "date": 1, "employee_user_id": 1, "merchant_gstin": 1}).to_list(50):
        if doc.get("receipt_hash") and o.get("receipt_hash") == doc["receipt_hash"]:
            dups.append(o["number"])
            flags.append(f"Same receipt image as {o['number']} ({o.get('employee_name')})")
            continue
        other = _norm(o.get("merchant") or (o.get("purpose") or "").split(":")[0])
        sim = SequenceMatcher(None, me, other).ratio() if me and other else 0
        if sim >= 0.8 or (doc.get("merchant_gstin") and doc["merchant_gstin"] == o.get("merchant_gstin")):
            dups.append(o["number"])
            who = "you" if o.get("employee_user_id") == doc.get("employee_user_id") else o.get("employee_name")
            flags.append(f"Looks like {o['number']} by {who}: {o.get('merchant') or o.get('purpose')} ₹{o['amount']} on {o['date']}")
    return flags, dups


SCAN_PROMPT = ("You read expense receipts for an Indian company. Reply with ONLY a JSON object, no prose: "
               '{"merchant": string, "date": "YYYY-MM-DD" or null, "amount": number (grand total in INR incl. taxes) or null, '
               '"category": one of ["travel","lodging","food","local_conveyance","other"], "gstin": string or null, "summary": short string, '
               '"confidence": number 0-1}. travel = flights/trains/buses/intercity cabs; lodging = hotels; food = meals/restaurants; '
               "local_conveyance = local taxi/auto/metro/fuel/parking. If this is not a receipt, set amount null and confidence 0.")


def _jpeg(raw: bytes) -> str:
    import base64
    import io
    from PIL import Image, ImageOps
    img = ImageOps.exif_transpose(Image.open(io.BytesIO(raw))).convert("RGB")
    img.thumbnail((2048, 2048))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85)
    if buf.tell() > 7_500_000:
        fail(413, "Receipt photo is too large")
    return base64.b64encode(buf.getvalue()).decode()


async def read_receipt(raw: bytes) -> dict:
    import json
    import os
    import re
    from emergentintegrations.llm.chat import ImageContent, LlmChat, UserMessage
    try:
        b64 = _jpeg(raw)
    except HTTPException:
        raise
    except Exception:
        fail(422, "Upload a photo of the receipt (JPG, PNG or WEBP)")
    chat = LlmChat(api_key=os.environ["EMERGENT_LLM_KEY"], session_id=f"receipt-{now()}", system_message=SCAN_PROMPT).with_model("anthropic", "claude-sonnet-5-5")
    try:
        text = await chat.send_message(UserMessage(text="Extract the receipt fields.", file_contents=[ImageContent(image_base64=b64)]))
    except Exception as exc:
        msg = str(exc)
        fail(402 if "budget" in msg.lower() else 502, "Receipt reading is unavailable right now (AI balance or service). Enter the claim manually.")
    m = re.search(r"\{.*\}", str(text), re.S)
    try:
        data = json.loads(m.group(0)) if m else {}
    except ValueError:
        data = {}
    return data


@router.post("/expenses/scan", status_code=201)
async def scan_receipt(body: dict, member: dict = Depends(current_member)):
    import storage
    from starlette.concurrency import run_in_threadpool
    if member["read_only"]:
        fail(403, "Your subscription has expired. The workspace is read-only until the plan is renewed.")
    if "finance" not in member["plan_modules"]:
        fail(403, "Travel & expenses is not part of your subscription plan")
    f = await db.files.find_one({"id": body.get("file_id"), "tenant_id": tenant(), "uploaded_by": member["user_id"], "is_deleted": False}, {"_id": 0})
    if not f or not str(f.get("content_type", "")).startswith("image/"):
        fail(422, "Upload a photo of the receipt first")
    if await db.expense_claims.find_one({"tenant_id": tenant(), "file_id": f["id"]}):
        fail(409, "This receipt is already on a claim")
    raw, _ = await run_in_threadpool(storage.get_object, f["storage_path"])
    import hashlib
    rhash = hashlib.sha256(raw).hexdigest()
    dup = await db.expense_claims.find_one({"tenant_id": tenant(), "receipt_hash": rhash, "status": {"$ne": "rejected"}}, {"_id": 0, "number": 1, "employee_name": 1})
    if dup:
        fail(409, f"This receipt image is already on claim {dup['number']} ({dup.get('employee_name')})")
    data = await read_receipt(raw)
    amount = data.get("amount")
    try:
        amount = r2(float(amount)) if amount is not None else 0
    except (TypeError, ValueError):
        amount = 0
    if amount <= 0:
        fail(422, "Could not read a total from this photo. Retake it in good light or enter the claim manually.")
    try:
        d = date.fromisoformat(str(data.get("date"))[:10]).isoformat()
        if d > today():
            d = today()
    except ValueError:
        d = today()
    cat = data.get("category") if data.get("category") in EXPENSE_LIMITS else "other"
    merchant = str(data.get("merchant") or "Receipt")[:80]
    claim = await insert("expense_claims", {"kind": "claim", "category": cat, "amount": amount, "date": d, "file_id": f["id"], "filename": f["filename"],
                                            "purpose": f"{merchant}: {str(data.get('summary') or '')[:120]}".strip(": "), "merchant": merchant,
                                            "merchant_gstin": (data.get("gstin") or "").upper(), "scanned": True, "receipt_hash": rhash,
                                            "scan_confidence": float(data.get("confidence") or 0)}, member)
    extra = {"receipt_hash": rhash, "scan_confidence": float(data.get("confidence") or 0)}
    await db.expense_claims.update_one({"id": claim["id"]}, {"$set": extra})
    claim.update(extra)
    await audit(member, "receipt_scanned", "expense_claims", claim["id"], f"{merchant} ₹{amount}")
    return claim
