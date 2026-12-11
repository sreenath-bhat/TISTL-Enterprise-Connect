import calendar
import re
from datetime import date, datetime, timedelta, timezone

from core import db, has_module, now, r2, tenant, today
from logic import ACCOUNT_NAMES, ACTIONS, ENTITIES, fail, get_doc, insert, post_journal, save

HR_ADMIN = {"admin", "hr"}
SELF = {"finance", "sales", "operations", "support", "member"}
LINKED = {"leave_requests", "attendance", "appraisals", "employee_documents", "payslips"}
SELF_EDIT = {"phone", "address", "emergency_contact", "nominees", "family", "blood_group", "personal_email"}
LEAVE_QUOTA = {"CL": 12, "SL": 12, "EL": 18, "LWP": None}
ACCOUNT_NAMES.update({"2200": "Salaries Payable", "2300": "Statutory Dues Payable (PF/ESI/PT/TDS)"})
mine = dict(own=SELF, own_field="employee_email", own_value="email", team_field="manager_email")

ENTITIES.update({
    "departments": dict(module="hr", required=["name"], search=["name", "head_name"], read=SELF, status="active"),
    "employees": dict(module="hr", prefix="EMP", required=["name", "email"], search=["name", "email", "number", "designation", "department_name"],
                      write=HR_ADMIN | SELF, create=HR_ADMIN, own=SELF, own_field="email", own_value="email", status="active"),
    "leave_requests": dict(module="hr", prefix="LV", required=["leave_type", "from_date", "to_date"], search=["employee_name", "number", "leave_type"],
                           write=HR_ADMIN | SELF, editable={"pending"}, status="pending", **mine),
    "attendance": dict(module="hr", required=["date"], search=["employee_name", "date"], write=HR_ADMIN | SELF, create=HR_ADMIN, status="present",
                       status_editable=True, **mine),
    "appraisals": dict(module="hr", prefix="APR", required=["cycle"], search=["employee_name", "cycle", "number"], write=HR_ADMIN | SELF,
                       status="self_review", editable={"self_review"}, **mine),
    "employee_documents": dict(module="hr", required=["doc_type", "file_id"], search=["employee_name", "doc_type", "title"], write=HR_ADMIN | SELF,
                               status="active", own=SELF, own_field="employee_email", own_value="email"),
    "hr_documents": dict(module="hr", required=["title", "category"], search=["title", "category"], read=SELF, write=HR_ADMIN, status="published"),
    "payroll_runs": dict(module="hr", prefix="PR", required=["month"], search=["month", "number"], read={"finance"}, write=HR_ADMIN | {"finance"}, create=HR_ADMIN, status="draft", editable=set()),
    "payslips": dict(module="hr", search=["employee_name", "month"], read={"finance"} | SELF, readonly=True, own=SELF, own_field="employee_email", own_value="email"),
})


async def own_employee(member):
    emp = await db.employees.find_one({"tenant_id": tenant(), "email": (member.get("email") or "").lower()}, {"_id": 0})
    if not emp:
        fail(422, "No employee record is linked to your email. Ask HR to add you.")
    return emp


def _days(a, b):
    try:
        d1, d2 = date.fromisoformat(a), date.fromisoformat(b)
    except (TypeError, ValueError):
        fail(422, "Dates must be YYYY-MM-DD")
    if d2 < d1:
        fail(422, "End date must be on or after start date")
    return (d2 - d1).days + 1


async def leave_balance(emp_id: str, year: str) -> dict:
    out = {}
    for t, q in LEAVE_QUOTA.items():
        rows = await db.leave_requests.find({"tenant_id": tenant(), "employee_id": emp_id, "leave_type": t, "status": {"$in": ["approved", "pending"]},
                                             "from_date": {"$regex": f"^{year}"}}, {"_id": 0, "days": 1}).to_list(500)
        used = sum(r["days"] for r in rows)
        out[t] = {"quota": q, "used": used, "available": None if q is None else q - used}
    return out


async def prepare_hr(entity, doc, member, creating):
    if entity in {"employee_documents", "hr_documents"} and creating and doc.get("file_id") and member["role"] not in HR_ADMIN | {"system"}:
        f = await db.files.find_one({"id": doc["file_id"], "tenant_id": tenant()}, {"_id": 0, "uploaded_by": 1})
        if not f or f["uploaded_by"] != member["user_id"]:
            fail(403, "You can only attach files you uploaded")
    if entity in LINKED:
        if creating and member["role"] not in HR_ADMIN:
            doc["employee_id"] = (await own_employee(member))["id"]
        emp = await get_doc("employees", doc.get("employee_id") or "") if doc.get("employee_id") else fail(422, "Employee is required")
        doc.update(employee_name=emp["name"], employee_email=emp["email"], manager_email=emp.get("manager_email", ""),
                   department_name=emp.get("department_name", ""), employee_code=emp.get("number", ""))
    if entity == "employees":
        doc["email"] = doc["email"].strip().lower()
        if creating and await db.employees.find_one({"tenant_id": tenant(), "email": doc["email"]}):
            fail(409, "An employee with this email already exists")
        doc["department_name"] = (await get_doc("departments", doc["department_id"]))["name"] if doc.get("department_id") else ""
        mgr = await get_doc("employees", doc["manager_id"]) if doc.get("manager_id") else {}
        if mgr and mgr["id"] == doc.get("id"):
            fail(422, "An employee cannot report to themselves")
        doc["manager_name"], doc["manager_email"] = mgr.get("name", ""), mgr.get("email", "")
        doc["ctc_annual"] = r2(doc.get("ctc_annual"))
        noms = doc.get("nominees") or []
        if sum(float(n.get("share_pct") or 0) for n in noms) > 100:
            fail(422, "Nominee shares cannot exceed 100%")
    if entity == "departments" and doc.get("head_id"):
        doc["head_name"] = (await get_doc("employees", doc["head_id"]))["name"]
    if entity == "leave_requests":
        if doc["leave_type"] not in LEAVE_QUOTA:
            fail(422, "Leave type must be CL, SL, EL or LWP")
        doc["days"] = _days(doc["from_date"], doc["to_date"])
        if LEAVE_QUOTA[doc["leave_type"]] is not None:
            bal = (await leave_balance(doc["employee_id"], doc["from_date"][:4]))[doc["leave_type"]]
            if not creating:
                prev = await db.leave_requests.find_one({"id": doc["id"]}, {"_id": 0, "days": 1, "leave_type": 1})
                if prev and prev["leave_type"] == doc["leave_type"]:
                    bal["available"] += prev["days"]
            if doc["days"] > bal["available"]:
                fail(422, f"Only {bal['available']} {doc['leave_type']} days available")
    if entity == "attendance" and creating:
        if await db.attendance.find_one({"tenant_id": tenant(), "employee_id": doc["employee_id"], "date": doc["date"], "status": {"$ne": "exception"}}):
            fail(409, "Attendance already recorded for this date")
    if entity == "payroll_runs":
        if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", doc.get("month") or ""):
            fail(422, "Month must be YYYY-MM")
        if creating and await db.payroll_runs.find_one({"tenant_id": tenant(), "month": doc["month"]}):
            fail(409, "A payroll run already exists for this month")


def income_tax(annual_taxable: float) -> float:
    if annual_taxable <= 1200000:
        return 0
    tax, prev = 0.0, 0
    for limit, rate in [(400000, 0), (800000, 5), (1200000, 10), (1600000, 15), (2000000, 20), (2400000, 25), (10 ** 12, 30)]:
        if annual_taxable > prev:
            tax += (min(annual_taxable, limit) - prev) * rate / 100
        prev = limit
    return tax * 1.04


def compute_payslip(emp: dict, month: str, lop_days: float) -> dict:
    y, m = map(int, month.split("-"))
    dim = calendar.monthrange(y, m)[1]
    monthly = emp["ctc_annual"] / 12
    basic, hra = monthly * 0.5, monthly * 0.2
    special = monthly - basic - hra
    factor = max(0.0, (dim - lop_days) / dim)
    gross = r2(monthly * factor)
    pf = r2(min(basic * factor, 15000) * 0.12)
    esi = r2(gross * 0.0075) if gross <= 21000 else 0
    pt = 200 if gross >= 25000 else 0
    tds = r2(income_tax(max(0, emp["ctc_annual"] - 75000)) / 12)
    ded = r2(pf + esi + pt + tds)
    return {"basic": r2(basic * factor), "hra": r2(hra * factor), "special_allowance": r2(special * factor), "gross": gross,
            "lop_days": lop_days, "days_in_month": dim, "pf": pf, "esi": esi, "professional_tax": pt, "tds": tds,
            "total_deductions": ded, "net_pay": r2(gross - ded)}


async def after_create(entity, doc, member):
    if entity != "payroll_runs":
        return
    y, m = map(int, doc["month"].split("-"))
    start, end = f"{doc['month']}-01", f"{doc['month']}-{calendar.monthrange(y, m)[1]:02d}"
    totals = {"gross": 0, "net": 0, "deductions": 0, "employees": 0}
    for emp in await db.employees.find({"tenant_id": tenant(), "status": "active", "ctc_annual": {"$gt": 0}, "exit_date": {"$not": {"$lte": end}}}, {"_id": 0}).to_list(5000):
        lwp = await db.leave_requests.find({"tenant_id": tenant(), "employee_id": emp["id"], "leave_type": "LWP", "status": "approved",
                                            "from_date": {"$lte": end}, "to_date": {"$gte": start}}, {"_id": 0}).to_list(100)
        lop = sum((min(date.fromisoformat(l["to_date"]), date.fromisoformat(end)) - max(date.fromisoformat(l["from_date"]), date.fromisoformat(start))).days + 1 for l in lwp)
        slip = compute_payslip(emp, doc["month"], lop)
        await db.payslips.insert_one({"id": f"{doc['id']}:{emp['id']}", "tenant_id": tenant(), "run_id": doc["id"], "month": doc["month"],
                                      "employee_id": emp["id"], "employee_name": emp["name"], "employee_email": emp["email"],
                                      "manager_email": emp.get("manager_email", ""), "employee_code": emp.get("number", ""),
                                      "designation": emp.get("designation", ""), "department_name": emp.get("department_name", ""),
                                      "pan": emp.get("pan", ""), "uan": emp.get("uan", ""), "bank_account": emp.get("bank_account", ""),
                                      **slip, "status": "draft", "created_at": now(), "version": 1})
        totals["gross"] += slip["gross"]
        totals["net"] += slip["net_pay"]
        totals["deductions"] += slip["total_deductions"]
        totals["employees"] += 1
    fields = {k: r2(v) for k, v in totals.items()}
    await db.payroll_runs.update_one({"id": doc["id"]}, {"$set": fields})
    doc.update(fields)


def _manager_or_hr(d, m):
    if m["role"] in HR_ADMIN:
        return
    if d.get("manager_email") and d["manager_email"] == (m.get("email") or "").lower() and d.get("employee_email") != m.get("email"):
        return
    fail(403, "Only HR or the reporting manager can do this")


async def leave_decide(d, b, m, to):
    _manager_or_hr(d, m)
    if d["status"] != "pending":
        fail(409, "Leave already decided")
    if to == "rejected" and not (b.get("reason") or "").strip():
        fail(422, "A reason is required")
    return await save("leave_requests", d, m, to, {"status": to, "decided_by": m.get("name", ""), "decision_note": b.get("reason", "")})


async def leave_cancel(d, b, m):
    if d["status"] != "pending" or (d["employee_email"] != m.get("email") and m["role"] not in HR_ADMIN):
        fail(409, "Only your own pending leave can be cancelled")
    return await save("leave_requests", d, m, "cancel", {"status": "cancelled"})


def _rating(v):
    try:
        r = int(v)
    except (TypeError, ValueError):
        r = 0
    if not 1 <= r <= 5:
        fail(422, "Rating must be 1 to 5")
    return r


async def appraisal_self(d, b, m):
    if d["status"] != "self_review" or d["employee_email"] != m.get("email"):
        fail(403, "Only the employee can submit the self appraisal")
    return await save("appraisals", d, m, "self_submit", {"status": "manager_review", "self_rating": _rating(b.get("self_rating")),
                                                          "self_comments": b.get("self_comments", ""), "achievements": b.get("achievements", "")})


async def appraisal_manager(d, b, m):
    _manager_or_hr(d, m)
    if d["status"] != "manager_review":
        fail(409, "Waiting for self appraisal")
    r = _rating(b.get("manager_rating"))
    d = await save("appraisals", d, m, "manager_submit", {"status": "completed", "manager_rating": r, "final_rating": r,
                                                          "manager_comments": b.get("manager_comments", ""), "reviewed_by": m.get("name", "")})
    await db.employees.update_one({"id": d["employee_id"]}, {"$set": {"rating": r, "last_appraisal": d["cycle"]}})
    return d


async def payroll_finalize(d, b, m):
    if m["role"] not in {"admin", "finance"}:
        fail(403, "Only finance can approve payroll")
    if m["user_id"] in {d.get("prepared_by_id"), d.get("created_by")}:
        fail(403, "A different person must approve payroll than the person who prepared it")
    if d["status"] != "submitted":
        fail(409, "Payroll must be submitted for approval first")
    if not d.get("employees"):
        fail(422, "No payslips in this run")
    claim = await db.payroll_runs.update_one({"id": d["id"], "tenant_id": tenant(), "status": "submitted", "version": d["version"]}, {"$set": {"status": "finalizing"}})
    if not claim.modified_count:
        fail(409, "Payroll run was changed or is already being finalised; reload")
    y, mo = map(int, d["month"].split("-"))
    try:
        j = await post_journal(f"{d['month']}-{calendar.monthrange(y, mo)[1]:02d}", f"Payroll {d['month']}",
                               [("5200", d["gross"], 0), ("2200", 0, d["net"]), ("2300", 0, d["deductions"])], d["number"], "payroll", m)
    except Exception:
        await db.payroll_runs.update_one({"id": d["id"], "status": "finalizing"}, {"$set": {"status": "submitted"}})
        raise
    d = await save("payroll_runs", {**d, "status": "finalizing"}, m, "finalize", {"status": "finalized", "finalized_by": m.get("name", ""), "finalized_by_id": m["user_id"], "journal_id": j["id"]})
    await db.payslips.update_many({"run_id": d["id"]}, {"$set": {"status": "final"}})
    return d


ACTIONS.update({
    ("leave_requests", "approve"): lambda d, b, m: leave_decide(d, b, m, "approved"),
    ("leave_requests", "reject"): lambda d, b, m: leave_decide(d, b, m, "rejected"),
    ("leave_requests", "cancel"): leave_cancel,
    ("appraisals", "self_submit"): appraisal_self, ("appraisals", "manager_submit"): appraisal_manager,
    ("payroll_runs", "finalize"): payroll_finalize,
})


MAX_SHIFT_HOURS = 16


async def clock(member, kind):
    if not has_module(member, "hr") and member["role"] not in SELF:
        fail(403, "Not allowed")
    emp = await own_employee(member)
    t = datetime.now(timezone.utc) + timedelta(hours=5, minutes=30)
    day, hhmm = t.date().isoformat(), t.strftime("%H:%M")
    yday = (t.date() - timedelta(days=1)).isoformat()
    week = (t.date() - timedelta(days=7)).isoformat()
    for stale in await db.attendance.find({"tenant_id": tenant(), "employee_id": emp["id"], "date": {"$gte": week, "$lt": yday}, "check_in": {"$nin": [None, ""]},
                                           "check_out": {"$in": [None, ""]}, "status": {"$ne": "exception"}}, {"_id": 0}).to_list(10):
        await save("attendance", stale, member, "missed_checkout", {"status": "exception", "exception": "Missed check-out — needs regularisation"})
    open_rec = await db.attendance.find_one({"tenant_id": tenant(), "employee_id": emp["id"], "date": {"$in": [day, yday]}, "check_in": {"$nin": [None, ""]},
                                             "check_out": {"$in": [None, ""]}, "status": {"$ne": "exception"}}, {"_id": 0}, sort=[("date", -1)])
    started = datetime.fromisoformat(f"{open_rec['date']}T{open_rec['check_in']}") if open_rec else None
    naive = t.replace(tzinfo=None)
    if open_rec and (naive - started) > timedelta(hours=MAX_SHIFT_HOURS):
        await save("attendance", open_rec, member, "missed_checkout", {"status": "exception", "exception": "Missed check-out — needs regularisation"})
        open_rec = None
    if kind == "in":
        if open_rec:
            fail(409, "You are still checked in from " + ("today" if open_rec["date"] == day else "yesterday's shift") + " — check out first")
        if await db.attendance.find_one({"tenant_id": tenant(), "employee_id": emp["id"], "date": day, "status": {"$ne": "exception"}}, {"_id": 1}):
            fail(409, "Already checked in today")
        return await insert("attendance", {"employee_id": emp["id"], "date": day, "check_in": hhmm, "mode": "web"}, member)
    if not open_rec:
        fail(409, "Check in first")
    hours = r2(max(0, (naive - started).total_seconds() / 3600))
    return await save("attendance", open_rec, member, "check_out", {"check_out": hhmm, "check_out_date": day, "overnight": open_rec["date"] != day, "hours": hours,
                                                                 "status": "present" if hours >= 4 else "half_day"})


async def bootstrap_tenant(member):
    from seed import LEDGER
    for code, name, typ in LEDGER:
        await insert("ledger_accounts", {"code": code, "name": name, "type": typ}, member)
    await insert("warehouses", {"name": "Main Warehouse", "code": "WH-01"}, member)
    for d in ["Management", "Operations", "Sales", "Finance", "Human Resources"]:
        await insert("departments", {"name": d}, member)


def today_ist():
    return (datetime.now(timezone.utc) + timedelta(hours=5, minutes=30)).date().isoformat()


__all__ = ["prepare_hr", "after_create", "clock", "leave_balance", "own_employee", "bootstrap_tenant", "today", "today_ist"]
