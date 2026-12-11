import calendar
import hashlib
import re
import secrets
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends

from core import audit, current_member, db, get_org, new_id, now, r2, tenant, today
from facilities import IST
from logic import ACCOUNT_NAMES, ACTIONS, ENTITIES, SLA_HOURS, fail, get_doc, post_journal, save

router = APIRouter(prefix="/api")
HR_ADMIN, FIN, AGENTS, PM = {"admin", "hr"}, {"admin", "finance"}, {"admin", "support"}, {"admin", "operations"}
SELF = {"finance", "sales", "operations", "support", "member"}
ACCOUNT_NAMES.update({"2200": "Salaries Payable"})


def _h(t):
    return hashlib.sha256((t or "").encode()).hexdigest()


def _ro(m):
    if m.get("read_only"):
        fail(403, "Your subscription has expired. The workspace is read-only until the plan is renewed.")


# ---------- In-app alerts ----------
async def alert(user_id, title, link="", detail="", kind="alert"):
    if user_id:
        await db.alerts.insert_one({"id": new_id(), "tenant_id": tenant(), "user_id": user_id, "kind": kind, "title": title, "link": link,
                                    "detail": detail, "read": False, "at": now()})


@router.get("/alerts")
async def list_alerts(member: dict = Depends(current_member)):
    q = {"tenant_id": tenant(), "user_id": member["user_id"]}
    items = await db.alerts.find(q, {"_id": 0}).sort("at", -1).to_list(30)
    return {"items": items, "unread": await db.alerts.count_documents({**q, "read": False})}


@router.post("/alerts/{aid}/read")
async def read_alert(aid: str, member: dict = Depends(current_member)):
    q = {"tenant_id": tenant(), "user_id": member["user_id"]}
    if aid == "all":
        await db.alerts.update_many({**q, "read": False}, {"$set": {"read": True, "read_at": now()}})
    elif not (await db.alerts.update_one({**q, "id": aid}, {"$set": {"read": True, "read_at": now()}})).matched_count:
        fail(404, "Alert not found")
    return {"ok": True}


async def visitor_arrived(v):
    host = v.get("host_id")
    detail = f"Pass {v.get('pass_number', '')} · {v.get('purpose', '')}".strip(" ·")
    await alert(host, f"{v['visitor_name']}{' (' + v['company'] + ')' if v.get('company') else ''} has arrived at reception",
                f"/app/visitors/{v['id']}", detail, "visitor_arrival")
    status = "skipped"
    if v.get("host_email"):
        from emailer import _wrap, send_email
        body = (f"<p><strong>{v['visitor_name']}</strong>{' from ' + v['company'] if v.get('company') else ''} has checked in at reception and is waiting for you.</p>"
                f"<p>Purpose: {v.get('purpose', '')}<br/>Pass: {v.get('pass_number', '')}</p>")
        status = "sent" if await send_email(to=v["host_email"], subject=f"Your visitor has arrived: {v['visitor_name']}", html=_wrap("Visitor arrived", body)) else "failed"
    await db.visitors.update_one({"id": v["id"]}, {"$set": {"host_alerted_at": now(), "host_alert_email": status}})
    return status


# ---------- Employee exit & full-and-final settlement ----------
ENTITIES["employee_exits"] = dict(module="hr", prefix="EXT", required=["last_working_day"], search=["employee_name", "number", "exit_type"],
                                  write=HR_ADMIN | SELF, create=HR_ADMIN | SELF, editable={"submitted"}, status="submitted",
                                  own={"sales", "support", "member"}, own_field="employee_email", own_value="email", team_field="manager_email")
EXIT_TYPES = {"resignation", "termination", "retirement", "end_of_contract"}
CLEARANCE = [("handover", "Work handed over to manager", "manager"), ("assets", "Company assets returned", "operations"),
             ("finance", "Advances and expense claims settled", "finance"), ("id_card", "ID card returned and revoked", "hr"),
             ("access", "System access revoked", "admin")]
OWNER_ROLES = {"manager": HR_ADMIN, "operations": {"admin", "operations"}, "finance": FIN, "hr": HR_ADMIN, "admin": {"admin"}}


def _d(v, label):
    try:
        return date.fromisoformat(str(v)[:10])
    except ValueError:
        fail(422, f"{label} must be a date (YYYY-MM-DD)")


async def prepare_exit(doc, member, creating):
    if not creating:
        if member["role"] not in HR_ADMIN and (member.get("email") or "").lower() != doc.get("employee_email"):
            fail(403, "Only HR or the employee can edit this exit")
        return
    if member["role"] in HR_ADMIN:
        emp = await get_doc("employees", doc.get("employee_id") or fail(422, "Employee is required"))
    else:
        from hr import own_employee
        emp = await own_employee(member)
        doc["exit_type"] = "resignation"
    doc.setdefault("exit_type", "resignation")
    if doc["exit_type"] not in EXIT_TYPES:
        fail(422, "Exit type must be resignation, termination, retirement or end_of_contract")
    if emp.get("status") != "active":
        fail(409, "Only active employees can be exited")
    if await db.employee_exits.find_one({"tenant_id": tenant(), "employee_id": emp["id"], "status": {"$nin": ["withdrawn", "rejected"]}}, {"_id": 1}):
        fail(409, "An exit is already in progress for this employee")
    notice_date = _d(doc.get("notice_date") or today(), "Notice date")
    lwd = _d(doc["last_working_day"], "Last working day")
    if lwd < notice_date:
        fail(422, "Last working day cannot be before the notice date")
    notice = int((await get_org()).get("notice_period_days", 30))
    doc.update(employee_id=emp["id"], employee_name=emp["name"], employee_email=emp["email"].lower(), manager_email=(emp.get("manager_email") or "").lower(),
               department_name=emp.get("department_name", ""), date_of_joining=emp.get("date_of_joining", ""), ctc_annual=r2(emp.get("ctc_annual") or 0),
               notice_date=notice_date.isoformat(), last_working_day=lwd.isoformat(), notice_period_days=notice,
               notice_shortfall_days=max(0, notice - (lwd - notice_date).days), reason=(doc.get("reason") or "").strip(), clearance=[])


def _not_employee(d, m, what):
    if (m.get("email") or "").lower() == d["employee_email"]:
        fail(403, f"You cannot {what} your own exit")


async def exit_approve(d, b, m):
    if m["role"] not in HR_ADMIN:
        fail(403, "Only HR can approve an exit")
    _not_employee(d, m, "approve")
    if d["status"] != "submitted":
        fail(409, "Only submitted exits can be approved")
    items = [{"key": k, "label": lbl, "owner": o, "done": False, "note": "", "by": "", "at": None} for k, lbl, o in CLEARANCE]
    d = await save("employee_exits", d, m, "approve", {"status": "clearance", "approved_by": m.get("name", ""), "approved_by_id": m["user_id"], "approved_at": now(), "clearance": items})
    await db.employees.update_one({"id": d["employee_id"]}, {"$set": {"exit_date": d["last_working_day"], "exit_id": d["id"]}})
    return d


async def exit_reject(d, b, m):
    if m["role"] not in HR_ADMIN:
        fail(403, "Only HR can reject an exit")
    _not_employee(d, m, "reject")
    if d["status"] != "submitted":
        fail(409, "Only submitted exits can be rejected")
    if not (b.get("reason") or "").strip():
        fail(422, "Give a reason")
    return await save("employee_exits", d, m, "reject", {"status": "rejected", "rejection_reason": b["reason"].strip()})


async def exit_withdraw(d, b, m):
    if m["role"] not in HR_ADMIN and (m.get("email") or "").lower() != d["employee_email"]:
        fail(403, "Only the employee or HR can withdraw")
    if d["status"] not in {"submitted", "clearance"} or any(i["done"] for i in d.get("clearance", []) if i["key"] in {"access", "id_card"}):
        fail(409, "This exit can no longer be withdrawn")
    d = await save("employee_exits", d, m, "withdraw", {"status": "withdrawn", "withdrawn_at": now()})
    await db.employees.update_one({"id": d["employee_id"], "exit_id": d["id"]}, {"$unset": {"exit_date": "", "exit_id": ""}})
    return d


async def _check_item(d, key):
    if key == "assets":
        left = await db.assets.find({"tenant_id": tenant(), "status": {"$in": ["allocated", "in_maintenance"]}, "custodian_email": {"$regex": f"^{re.escape(d['employee_email'])}$", "$options": "i"}},
                                    {"_id": 0, "number": 1, "name": 1}).to_list(50)
        if left:
            fail(409, "Return these assets first: " + ", ".join(f"{a['number']} {a['name']}" for a in left))
    if key == "finance":
        users = [u["user_id"] for u in await db.users.find({"tenant_id": tenant(), "email": d["employee_email"]}, {"_id": 0, "user_id": 1}).to_list(5)]
        open_ = await db.expense_claims.find({"tenant_id": tenant(), "status": {"$in": ["submitted", "approved"]},
                                              "$or": [{"employee_email": d["employee_email"]}, {"created_by": {"$in": users}}]}, {"_id": 0, "number": 1}).to_list(50)
        if open_:
            fail(409, "Settle these claims or advances first: " + ", ".join(c["number"] for c in open_))
    if key == "id_card":
        await db.id_cards.update_many({"tenant_id": tenant(), "employee_id": d["employee_id"], "status": "active"},
                                      {"$set": {"status": "revoked", "revoked_on": today(), "revoke_reason": f"Employee exit {d['number']}"}})
    if key == "access":
        await db.users.update_many({"tenant_id": tenant(), "email": d["employee_email"], "role": {"$ne": "admin"}}, {"$set": {"status": "revoked", "revoked_reason": f"Exit {d['number']}"}})


async def exit_clear(d, b, m):
    if d["status"] != "clearance":
        fail(409, "Clearance is not open for this exit")
    items = [dict(i) for i in d["clearance"]]
    it = next((i for i in items if i["key"] == b.get("key")), None) or fail(422, "Unknown clearance item")
    if it["done"]:
        fail(409, "Already cleared")
    if m["role"] not in OWNER_ROLES[it["owner"]] and not (it["owner"] == "manager" and (m.get("email") or "").lower() == d["manager_email"]):
        fail(403, f"Only {it['owner']} can clear this item")
    _not_employee(d, m, "clear")
    await _check_item(d, it["key"])
    it.update(done=True, note=(b.get("note") or "").strip(), by=m.get("name", ""), at=now())
    done = all(i["done"] for i in items)
    return await save("employee_exits", d, m, f"clear_{it['key']}", {"clearance": items, **({"status": "settlement_due"} if done else {})})


async def settlement_calc(d, b):
    lwd = date.fromisoformat(d["last_working_day"])
    monthly = d["ctc_annual"] / 12
    dim = calendar.monthrange(lwd.year, lwd.month)[1]
    from hr import leave_balance
    el = max(0, (await leave_balance(d["employee_id"], str(lwd.year)))["EL"]["available"] or 0)
    basic_day = monthly * 0.5 / 30
    years = 0
    if d.get("date_of_joining"):
        years = (lwd - _d(d["date_of_joining"], "Date of joining")).days / 365.25
    other_e, other_d = (r2(b.get(k) or 0) for k in ("other_earnings", "other_deductions"))
    if other_e < 0 or other_d < 0:
        fail(422, "Other amounts cannot be negative")
    waive = bool(b.get("waive_notice"))
    lines = {"salary_for_last_month": r2(monthly * lwd.day / dim), "leave_encashment": r2(el * basic_day),
             "gratuity": r2(15 / 26 * monthly * 0.5 * int(years)) if years >= 5 else 0, "other_earnings": other_e,
             "notice_recovery": 0 if waive else r2(d["notice_shortfall_days"] * monthly / 30), "other_deductions": other_d}
    earn = r2(lines["salary_for_last_month"] + lines["leave_encashment"] + lines["gratuity"] + other_e)
    ded = r2(lines["notice_recovery"] + other_d)
    return {**lines, "el_days_encashed": el, "years_of_service": round(years, 2), "notice_waived": waive, "total_earnings": earn,
            "total_deductions": ded, "net_payable": r2(earn - ded), "notes": (b.get("notes") or "").strip()}


async def exit_prepare_settlement(d, b, m):
    if m["role"] not in HR_ADMIN:
        fail(403, "Only HR prepares the settlement")
    _not_employee(d, m, "prepare")
    if d["status"] not in {"settlement_due", "settlement_prepared"}:
        fail(409, "Finish clearance before preparing the settlement")
    s = await settlement_calc(d, b)
    return await save("employee_exits", d, m, "prepare_settlement", {"status": "settlement_prepared", "settlement": s, "prepared_by": m.get("name", ""),
                                                                      "prepared_by_id": m["user_id"], "prepared_at": now()})


def _distinct(d, m, keys, what):
    if m["user_id"] in {d.get(k) for k in keys}:
        fail(403, f"A different person must {what}")


async def _claim_post(coll, d, frm, to, journal):
    claim = await db[coll].update_one({"id": d["id"], "tenant_id": tenant(), "status": frm, "version": d["version"]}, {"$set": {"status": to}})
    if not claim.modified_count:
        fail(409, "This record was changed by someone else; reload and retry")
    try:
        return await journal()
    except Exception:
        await db[coll].update_one({"id": d["id"], "status": to}, {"$set": {"status": frm}})
        raise


async def exit_approve_settlement(d, b, m):
    if m["role"] not in FIN:
        fail(403, "Only finance can approve the settlement")
    _not_employee(d, m, "approve")
    _distinct(d, m, ("prepared_by_id", "created_by"), "approve the settlement than the person who prepared it")
    if d["status"] != "settlement_prepared":
        fail(409, "Settlement is not waiting for approval")
    s = d["settlement"]
    j = await _claim_post("employee_exits", d, "settlement_prepared", "approving", lambda: post_journal(
        today(), f"Full and final settlement {d['employee_name']}", [("5200", s["net_payable"], 0), ("2200", 0, s["net_payable"])], d["number"], "exit", m)) if s["net_payable"] > 0 else None
    return await save("employee_exits", {**d, "status": "approving" if j else d["status"]}, m, "approve_settlement",
                      {"status": "settlement_approved", "settlement_approved_by": m.get("name", ""), "settlement_approved_by_id": m["user_id"], "accrual_journal_id": (j or {}).get("id")})


async def exit_pay(d, b, m):
    if m["role"] not in FIN:
        fail(403, "Only finance can release the payment")
    _not_employee(d, m, "pay")
    _distinct(d, m, ("prepared_by_id", "settlement_approved_by_id"), "release the payment than the preparer and approver")
    if d["status"] != "settlement_approved":
        fail(409, "Settlement must be approved before payment")
    ref = (b.get("payment_reference") or "").strip() or fail(422, "Enter the bank payment reference")
    net = d["settlement"]["net_payable"]
    j = await _claim_post("employee_exits", d, "settlement_approved", "paying", lambda: post_journal(
        today(), f"F&F payment {d['employee_name']} ({ref})", [("2200", net, 0), ("1010", 0, net)], d["number"], "exit", m)) if net > 0 else None
    d = await save("employee_exits", {**d, "status": "paying" if j else d["status"]}, m, "pay_settlement",
                   {"status": "closed", "paid_by": m.get("name", ""), "paid_by_id": m["user_id"], "paid_at": now(), "payment_reference": ref, "payment_journal_id": (j or {}).get("id")})
    await db.employees.update_one({"id": d["employee_id"]}, {"$set": {"status": "exited", "exited_on": d["last_working_day"]}})
    return d


# ---------- Payroll: prepare -> approve -> release ----------
async def payroll_submit(d, b, m):
    if m["role"] not in HR_ADMIN:
        fail(403, "Only HR prepares payroll")
    if d["status"] != "draft":
        fail(409, "Only draft runs can be submitted")
    if not d.get("employees"):
        fail(422, "No payslips in this run")
    return await save("payroll_runs", d, m, "submit", {"status": "submitted", "prepared_by": m.get("name", ""), "prepared_by_id": m["user_id"], "submitted_at": now(), "sent_back_reason": ""})


async def payroll_send_back(d, b, m):
    if m["role"] not in FIN:
        fail(403, "Only finance reviews payroll")
    if d["status"] != "submitted":
        fail(409, "Run is not waiting for approval")
    reason = (b.get("reason") or "").strip() or fail(422, "Give a reason")
    return await save("payroll_runs", d, m, "send_back", {"status": "draft", "sent_back_reason": reason})


async def payroll_release(d, b, m):
    if m["role"] not in FIN:
        fail(403, "Only finance releases salary payments")
    _distinct(d, m, ("prepared_by_id", "created_by", "finalized_by_id"), "release payment than the preparer and approver")
    if d["status"] != "finalized":
        fail(409, "Approve the payroll before releasing payment")
    ref = (b.get("payment_reference") or "").strip() or fail(422, "Enter the bank payment reference")
    j = await _claim_post("payroll_runs", d, "finalized", "releasing", lambda: post_journal(
        today(), f"Salary payment {d['month']} ({ref})", [("2200", d["net"], 0), ("1010", 0, d["net"])], d["number"], "payroll", m))
    d = await save("payroll_runs", {**d, "status": "releasing"}, m, "release", {"status": "paid", "released_by": m.get("name", ""), "released_by_id": m["user_id"],
                                                                                "released_at": now(), "payment_reference": ref, "payment_journal_id": j["id"]})
    await db.payslips.update_many({"run_id": d["id"]}, {"$set": {"status": "paid", "paid_at": now()}})
    return d


# ---------- Project scope changes & milestone acceptance ----------
ENTITIES["project_changes"] = dict(module="projects", prefix="PCR", required=["project_id", "title"], search=["title", "number", "project_name"],
                                   roles=({"admin", "operations", "finance", "member"}, {"admin", "operations", "member"}), status="draft", editable={"draft", "rejected"})


async def prepare_change(doc, member, creating):
    p = await get_doc("projects", doc["project_id"])
    try:
        cost, days = r2(doc.get("cost_impact") or 0), int(doc.get("schedule_impact_days") or 0)
    except (TypeError, ValueError):
        fail(422, "Cost and schedule impact must be numbers")
    if not -365 <= days <= 365:
        fail(422, "Schedule impact must be between -365 and 365 days")
    if not (doc.get("reason") or "").strip():
        fail(422, "Explain why the scope is changing")
    doc.update(project_name=p["name"], cost_impact=cost, schedule_impact_days=days)
    doc.setdefault("decisions", [])


async def pcr_submit(d, b, m):
    if d["status"] not in {"draft", "rejected"}:
        fail(409, "Only draft or rejected changes can be submitted")
    return await save("project_changes", d, m, "submit", {"status": "submitted", "submitted_by_id": m["user_id"], "submitted_at": now()})


async def pcr_decide(d, b, m, ok):
    if m["role"] not in PM:
        fail(403, "Only project managers or admins decide scope changes")
    _distinct(d, m, ("created_by", "submitted_by_id"), "decide this change than the person who raised it")
    if d["status"] != "submitted":
        fail(409, "Change is not waiting for a decision")
    note = (b.get("note") or b.get("reason") or "").strip()
    if not ok and not note:
        fail(422, "Give a reason for rejecting")
    entry = {"decision": "approved" if ok else "rejected", "by": m.get("name", ""), "note": note, "at": now()}
    p = await get_doc("projects", d["project_id"])
    before = {"budget": r2(p.get("budget") or 0), "end_date": p.get("end_date") or ""}
    after = {"budget": r2(before["budget"] + d["cost_impact"]),
             "end_date": (date.fromisoformat(before["end_date"]) + timedelta(days=d["schedule_impact_days"])).isoformat() if ok and before["end_date"] else before["end_date"]}
    fields = {"status": "approved" if ok else "rejected", "decisions": [*d.get("decisions", []), entry]}
    if ok:
        fields.update(before=before, after=after)
    d = await save("project_changes", d, m, "approve" if ok else "reject", fields)
    if ok:
        await db.projects.update_one({"id": p["id"]}, {"$inc": {"budget": d["cost_impact"], "version": 1}, "$set": {"end_date": after["end_date"]},
                                                       "$push": {"change_log": {"number": d["number"], "title": d["title"], "cost_impact": d["cost_impact"],
                                                                                "schedule_impact_days": d["schedule_impact_days"], "approved_by": m.get("name", ""), "at": now(), "before": before, "after": after}}})
    return d


def _origin(b):
    o = (b.get("origin") or "").rstrip("/")
    if not re.fullmatch(r"https?://[A-Za-z0-9.-]+(:\d+)?", o):
        fail(422, "Missing app address")
    return o


async def ms_request_acceptance(d, b, m):
    if m["role"] not in PM:
        fail(403, "Only project managers can request customer acceptance")
    if d["status"] not in {"completed", "awaiting_acceptance"}:
        fail(409, "Complete the milestone first")
    email = (b.get("email") or "").strip().lower()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        fail(422, "Enter the customer's email")
    tok = secrets.token_urlsafe(24)
    link = f"{_origin(b)}/accept/milestone/{tok}"
    d = await save("project_milestones", d, m, "request_acceptance", {"status": "awaiting_acceptance", "acceptance_hash": _h(tok), "acceptance_email": email,
                                                                       "acceptance_requested_at": now()})
    sent = None
    if b.get("send_email", True):
        from emailer import _wrap, send_email
        org = await get_org()
        sent = await send_email(to=email, subject=f"Please review milestone: {d['name']}", html=_wrap("Milestone sign-off", (
            f"<p>{org.get('name', 'Our team')} has completed <strong>{d['name']}</strong> for project {d['project_name']}.</p>"
            f"<p><a href=\"{link}\">Review and accept or reject the milestone</a></p>")))
    return {**d, "acceptance_url": link, "email_sent": bool(sent)}


async def ms_record_acceptance(d, b, m):
    if m["role"] not in PM:
        fail(403, "Only project managers can record acceptance")
    if d["status"] not in {"completed", "awaiting_acceptance"}:
        fail(409, "Complete the milestone first")
    name, note = (b.get("signer_name") or "").strip(), (b.get("note") or "").strip()
    if len(name) < 2 or len(note) < 3:
        fail(422, "Enter who accepted and how (e.g. signed PDF, email)")
    return await save("project_milestones", d, m, "record_acceptance", {"status": "accepted", "accepted_by_name": name, "acceptance_note": note,
                                                                         "acceptance_method": "recorded", "accepted_at": now(), "acceptance_hash": None})


async def _ms_by_token(token):
    from core import set_tenant
    ms = await db.project_milestones.find_one({"acceptance_hash": _h(token), "status": "awaiting_acceptance"}, {"_id": 0})
    if not ms:
        fail(404, "This link is invalid or has already been used")
    set_tenant(ms["tenant_id"])
    return ms


@router.get("/public/milestone-acceptance/{token}")
async def public_ms(token: str):
    ms = await _ms_by_token(token)
    org = await get_org()
    return {"company": org.get("name", ""), "project": ms["project_name"], "milestone": ms["name"], "amount": ms["amount"], "due_date": ms.get("due_date", ""),
            "completed_on": ms.get("completed_on", ""), "description": ms.get("description", "")}


@router.post("/public/milestone-acceptance/{token}")
async def public_ms_decide(token: str, body: dict):
    ms = await _ms_by_token(token)
    name, comment, dec = (body.get("name") or "").strip(), (body.get("comment") or "").strip(), body.get("decision")
    if dec not in {"accept", "reject"} or len(name) < 2:
        fail(422, "Enter your name and choose accept or reject")
    if dec == "reject" and len(comment) < 3:
        fail(422, "Tell us what needs to change")
    actor = {"user_id": "customer", "name": f"Customer: {name}", "role": "system", "email": ms.get("acceptance_email", "")}
    fields = {"acceptance_hash": None, "customer_comment": comment, "accepted_by_name": name, "acceptance_method": "customer_link"}
    fields.update({"status": "accepted", "accepted_at": now()} if dec == "accept" else {"status": "rework", "rejected_at": now()})
    d = await save("project_milestones", ms, actor, "customer_" + dec, fields)
    p = await db.projects.find_one({"id": d["project_id"]}, {"_id": 0, "created_by": 1})
    await alert((p or {}).get("created_by"), f"Customer {'accepted' if dec == 'accept' else 'rejected'} milestone {d['name']}", f"/app/project_milestones/{d['id']}", comment)
    return {"status": d["status"]}


# ---------- Support: business-hours SLA, pause, reopen ----------
SUPPORT_DEFAULT = {"business_hours": True, "work_days": [0, 1, 2, 3, 4, 5], "start": "09:00", "end": "18:00", "holidays": [],
                   "reopen_window_days": 7, "reopen_policy": "resume", "supervisors": {}}


async def support_settings():
    return {**SUPPORT_DEFAULT, **((await get_org()).get("support") or {})}


def _mins(hm):
    h, mi = map(int, hm.split(":"))
    return h * 60 + mi


def _window(day, s):
    if not s["business_hours"]:
        return 0, 1440
    if day.weekday() not in s["work_days"] or day.isoformat() in s["holidays"]:
        return None
    return _mins(s["start"]), _mins(s["end"])


def add_business(start, minutes, s):
    cur = start.astimezone(IST)
    for _ in range(800):
        w = _window(cur.date(), s)
        day0 = cur.replace(hour=0, minute=0, second=0, microsecond=0)
        at = cur.hour * 60 + cur.minute + cur.second / 60
        if w and at < w[1]:
            at = max(at, w[0])
            avail = w[1] - at
            if minutes <= avail:
                return (day0 + timedelta(minutes=at + minutes)).astimezone(timezone.utc)
            minutes -= avail
        cur = day0 + timedelta(days=1)
    fail(422, "Support calendar has no working time")


def business_between(a, b, s):
    if b <= a:
        return 0.0
    a, b, total = a.astimezone(IST), b.astimezone(IST), 0.0
    cur = a
    for _ in range(800):
        if cur >= b:
            break
        day0 = cur.replace(hour=0, minute=0, second=0, microsecond=0)
        w = _window(cur.date(), s)
        if w:
            lo, hi = max(day0 + timedelta(minutes=w[0]), cur), min(day0 + timedelta(minutes=w[1]), b)
            total += max(0.0, (hi - lo).total_seconds() / 60)
        cur = day0 + timedelta(days=1)
    return total


def _p(v):
    return datetime.fromisoformat(v) if v else None


@router.get("/support/settings")
async def get_support(member: dict = Depends(current_member)):
    if member["role"] not in AGENTS:
        fail(403, "Only admins or support can view support settings")
    return await support_settings()


@router.put("/support/settings")
async def put_support(body: dict, member: dict = Depends(current_member)):
    if member["role"] != "admin":
        fail(403, "Only admins can change the support calendar")
    _ro(member)
    s = await support_settings()
    if "business_hours" in body:
        s["business_hours"] = bool(body["business_hours"])
    if "work_days" in body:
        wd = sorted({int(x) for x in body["work_days"]}) if isinstance(body["work_days"], list) else []
        if not wd or any(not 0 <= x <= 6 for x in wd):
            fail(422, "Choose at least one working day")
        s["work_days"] = wd
    for k in ("start", "end"):
        if k in body:
            if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", str(body[k])):
                fail(422, f"{k.title()} time must be HH:MM")
            s[k] = body[k]
    if _mins(s["start"]) >= _mins(s["end"]):
        fail(422, "End time must be after start time")
    if "holidays" in body:
        hol = body["holidays"] if isinstance(body["holidays"], list) else str(body["holidays"]).replace("\n", ",").split(",")
        s["holidays"] = sorted({_d(h.strip(), "Holiday").isoformat() for h in hol if str(h).strip()})
    if "reopen_window_days" in body:
        try:
            s["reopen_window_days"] = int(body["reopen_window_days"])
        except (TypeError, ValueError):
            fail(422, "Reopen window must be a number")
        if not 0 <= s["reopen_window_days"] <= 90:
            fail(422, "Reopen window must be 0-90 days")
    if "reopen_policy" in body:
        if body["reopen_policy"] not in {"resume", "restart"}:
            fail(422, "Reopen policy must be resume or restart")
        s["reopen_policy"] = body["reopen_policy"]
    if "supervisors" in body:
        sup = body["supervisors"] if isinstance(body["supervisors"], dict) else fail(422, "Supervisors must map queue to user")
        for uid in sup.values():
            if uid and not await db.users.find_one({"tenant_id": tenant(), "user_id": uid, "status": {"$ne": "revoked"}}, {"_id": 1}):
                fail(422, "Supervisor must be an active user")
        s["supervisors"] = {str(k): v for k, v in sup.items() if v}
    await db.organizations.update_one({"tenant_id": tenant()}, {"$set": {"support": s}})
    await audit(member, "support_settings", "organizations", tenant(), "")
    return s


async def ticket_dues(doc, start, fr_min=None, res_min=None):
    s = await support_settings()
    fr, res = SLA_HOURS[doc["priority"]]
    out = {"resolution_due": add_business(start, res * 60 if res_min is None else res_min, s).isoformat(), "sla_calendar": "business" if s["business_hours"] else "24x7"}
    if not doc.get("first_response_at"):
        out["first_response_due"] = add_business(start, fr * 60 if fr_min is None else fr_min, s).isoformat()
    return out


async def _remaining(d):
    s, t = await support_settings(), datetime.now(timezone.utc)
    left = {"res": business_between(t, _p(d["resolution_due"]), s) if d.get("resolution_due") else 0}
    if not d.get("first_response_at") and d.get("first_response_due"):
        left["fr"] = business_between(t, _p(d["first_response_due"]), s)
    return left


async def ticket_pause(d, b, m):
    if m["role"] not in AGENTS:
        fail(403, "Only agents can pause the SLA")
    if d["status"] != "open":
        fail(409, "Only open tickets can be put on hold")
    reason = (b.get("reason") or "").strip() or fail(422, "Say what you are waiting for")
    left = await _remaining(d)
    log = [*d.get("pause_log", []), {"paused_at": now(), "reason": reason, "by": m.get("name", ""), "resumed_at": None}]
    return await save("tickets", d, m, "pause", {"status": "pending", "sla_paused": True, "sla_left": left, "pause_log": log})


async def ticket_resume(d, b, m, auto=False):
    if not auto and m["role"] not in AGENTS:
        fail(403, "Only agents can resume the SLA")
    if d["status"] != "pending":
        fail(409, "Ticket is not on hold")
    left = d.get("sla_left") or {}
    dues = await ticket_dues(d, datetime.now(timezone.utc), left.get("fr"), left.get("res"))
    log = [dict(x) for x in d.get("pause_log", [])]
    if log and not log[-1].get("resumed_at"):
        log[-1]["resumed_at"] = now()
    fields = {"status": "open", "sla_paused": False, "sla_left": None, "pause_log": log, **dues}
    return fields if auto else await save("tickets", d, m, "resume", fields)


async def ticket_resolve(d, b, m):
    if d["status"] in {"resolved", "closed"}:
        fail(409, "Ticket already resolved")
    if m["role"] not in AGENTS:
        fail(403, "Only agents can resolve tickets")
    left = d.get("sla_left") if d["status"] == "pending" else await _remaining(d)
    return await save("tickets", d, m, "resolve", {"status": "resolved", "resolved_at": now(), "sla_paused": False, "sla_left_at_resolve": left})


async def ticket_reopen(d, b, m):
    if d["status"] not in {"resolved", "closed"}:
        fail(409, "Ticket is not resolved")
    s = await support_settings()
    if d.get("resolved_at") and datetime.now(timezone.utc) > _p(d["resolved_at"]) + timedelta(days=s["reopen_window_days"]):
        fail(409, f"Tickets can be reopened within {s['reopen_window_days']} days of resolution. Please raise a new ticket.")
    reason = (b.get("reason") or "").strip() or fail(422, "Say why the ticket is being reopened")
    left = d.get("sla_left_at_resolve") or {}
    dues = await ticket_dues(d, datetime.now(timezone.utc), *((left.get("fr"), left.get("res")) if s["reopen_policy"] == "resume" else (None, None)))
    log = [*d.get("reopen_log", []), {"at": now(), "by": m.get("name", ""), "reason": reason, "policy": s["reopen_policy"]}]
    return await save("tickets", d, m, "reopen", {"status": "open", "resolved_at": None, "reopened": d.get("reopened", 0) + 1, "reopen_log": log,
                                                  "sla_level": 0, "sla_breach": None, "escalated": False, **dues})


async def escalated(tk, level):
    s = await support_settings()
    sup = s["supervisors"].get(tk.get("queue") or "General") or s["supervisors"].get("*")
    if sup:
        await alert(sup, f"SLA {'resolution' if level == 2 else 'first response'} breached: {tk['number']} {tk['subject']}", f"/app/tickets/{tk['id']}",
                    f"Queue {tk.get('queue') or 'General'} · {tk['priority']}", "sla_breach")
        await db.tickets.update_one({"id": tk["id"]}, {"$set": {"escalated_to": sup}})


async def ticket_close(d, b, m):
    if m["role"] not in AGENTS and d.get("created_by") != m["user_id"]:
        fail(403, "Only agents or the requester can close")
    if d["status"] != "resolved":
        fail(409, "Resolve the ticket before closing")
    return await save("tickets", d, m, "close", {"status": "closed", "closed_at": now()})


ACTIONS.update({
    ("tickets", "close"): ticket_close,
    ("employee_exits", "approve"): exit_approve, ("employee_exits", "reject"): exit_reject, ("employee_exits", "withdraw"): exit_withdraw,
    ("employee_exits", "clear"): exit_clear, ("employee_exits", "prepare_settlement"): exit_prepare_settlement,
    ("employee_exits", "approve_settlement"): exit_approve_settlement, ("employee_exits", "pay_settlement"): exit_pay,
    ("payroll_runs", "submit"): payroll_submit, ("payroll_runs", "send_back"): payroll_send_back, ("payroll_runs", "release"): payroll_release,
    ("project_changes", "submit"): pcr_submit, ("project_changes", "approve"): lambda d, b, m: pcr_decide(d, b, m, True),
    ("project_changes", "reject"): lambda d, b, m: pcr_decide(d, b, m, False),
    ("project_milestones", "request_acceptance"): ms_request_acceptance, ("project_milestones", "record_acceptance"): ms_record_acceptance,
    ("tickets", "pause"): ticket_pause, ("tickets", "resume"): ticket_resume, ("tickets", "resolve"): ticket_resolve, ("tickets", "reopen"): ticket_reopen,
})
