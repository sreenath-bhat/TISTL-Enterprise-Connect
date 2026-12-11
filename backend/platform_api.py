import re
from datetime import date, timedelta

import asyncio

from fastapi import APIRouter, Body, Depends, File, HTTPException, Request, Response, UploadFile
from pydantic import BaseModel, EmailStr
from starlette.concurrency import run_in_threadpool

import hr
from logic import access, can_read
import storage
from core import (ALL_MODULES, IN_ENV, ROLES, SYSTEM, audit, current_member, db, get_org, has_module, new_id, now, r2, require_role,
                  require_super, seats_used, set_tenant, tenant)

router = APIRouter(prefix="/api")
ALLOWED_EXT = {"pdf", "png", "jpg", "jpeg", "doc", "docx", "xls", "xlsx", "ppt", "pptx", "txt"}
MAX_BYTES = 10 * 1024 * 1024


def expiry_for(start: str, cycle: str) -> str:
    d = date.fromisoformat(start)
    if cycle == "yearly":
        try:
            end = d.replace(year=d.year + 1)
        except ValueError:
            end = d.replace(year=d.year + 1, day=28)
    else:
        y, m = (d.year + 1, 1) if d.month == 12 else (d.year, d.month + 1)
        import calendar
        end = d.replace(year=y, month=m, day=min(d.day, calendar.monthrange(y, m)[1]))
    return (end - timedelta(days=1)).isoformat()


async def build_subscription(plan_id: str, cycle: str, start: str) -> dict:
    plan = await db.plans.find_one({"id": plan_id}, {"_id": 0})
    if not plan:
        raise HTTPException(422, "Plan not found")
    if cycle not in {"monthly", "yearly"}:
        raise HTTPException(422, "Billing cycle must be monthly or yearly")
    try:
        date.fromisoformat(start)
    except (TypeError, ValueError):
        raise HTTPException(422, "Start date must be YYYY-MM-DD")
    return {"plan_id": plan["id"], "plan_name": plan["name"], "cycle": cycle, "start_date": start, "expiry_date": expiry_for(start, cycle),
            "price": plan["price_yearly"] if cycle == "yearly" else plan["price_monthly"], "max_users": plan["max_users"], "modules": plan["modules"]}


# ---------- Plans ----------
class PlanIn(BaseModel):
    name: str
    description: str = ""
    price_monthly: float
    price_yearly: float
    max_users: int
    modules: list[str]
    active: bool = True


def _check_plan(p: PlanIn):
    if not p.name.strip() or p.price_monthly < 0 or p.price_yearly < 0 or p.max_users < 1:
        raise HTTPException(422, "Name, non-negative prices and at least 1 user are required")
    bad = set(p.modules) - set(ALL_MODULES)
    if bad or not p.modules:
        raise HTTPException(422, f"Choose modules from {', '.join(ALL_MODULES)}")


@router.get("/platform/plans")
async def plans(member: dict = Depends(require_super)):
    return await db.plans.find({}, {"_id": 0}).sort("price_monthly", 1).to_list(100)


@router.post("/platform/plans", status_code=201)
async def create_plan(body: PlanIn, member: dict = Depends(require_super)):
    _check_plan(body)
    doc = {"id": new_id(), **body.model_dump(), "created_at": now()}
    await db.plans.insert_one(doc)
    doc.pop("_id", None)
    await audit(member, "create_plan", "plans", doc["id"], body.name)
    return doc


@router.put("/platform/plans/{pid}")
async def update_plan(pid: str, body: PlanIn, member: dict = Depends(require_super)):
    _check_plan(body)
    res = await db.plans.update_one({"id": pid}, {"$set": {**body.model_dump(), "updated_at": now()}})
    if not res.matched_count:
        raise HTTPException(404, "Plan not found")
    await audit(member, "update_plan", "plans", pid, body.name)
    return await db.plans.find_one({"id": pid}, {"_id": 0})


# ---------- Tenants ----------
class TenantIn(BaseModel):
    name: str
    legal_name: str = ""
    gstin: str = ""
    state: str = "Karnataka"
    city: str = ""
    admin_email: EmailStr
    admin_name: str = ""
    plan_id: str
    cycle: str = "monthly"
    start_date: str


@router.get("/platform/tenants")
async def tenants(member: dict = Depends(require_super)):
    out = []
    for o in await db.organizations.find({}, {"_id": 0}).sort("created_at", -1).to_list(1000):
        o["seats_used"] = await seats_used(o["tenant_id"])
        o["pending_invites"] = await db.invites.count_documents({"tenant_id": o["tenant_id"], "status": "pending"})
        out.append(o)
    return out


@router.post("/platform/tenants", status_code=201)
async def onboard(body: TenantIn, request: Request, member: dict = Depends(require_super)):
    if not body.name.strip():
        raise HTTPException(422, "Business name is required")
    email = body.admin_email.lower()
    if await db.users.find_one({"email": email, "tenant_id": {"$nin": [None, ""]}}):
        raise HTTPException(409, "This email already belongs to an organisation")
    sub = await build_subscription(body.plan_id, body.cycle, body.start_date)
    tid = f"{re.sub(r'[^a-z0-9]+', '-', body.name.lower()).strip('-')[:24]}-{new_id()[:6]}"
    home = tenant()
    org = {"tenant_id": tid, "name": body.name.strip(), "legal_name": body.legal_name or body.name, "gstin": body.gstin, "state": body.state,
           "city": body.city, "timezone": "Asia/Kolkata", "currency": "INR", "fiscal_start": "04-01", "books_locked_until": "",
           "discount_approval_threshold": 10, "po_approval_threshold": 100000, "status": "active", "subscription": sub,
           "plan": sub["plan_name"], "seat_limit": sub["max_users"], "created_at": now(), "onboarded_by": member.get("name", "")}
    await db.organizations.insert_one(org)
    org.pop("_id", None)
    try:
        set_tenant(tid)
        await hr.bootstrap_tenant(SYSTEM)
        await audit(member, "tenant_onboarded", "organizations", tid, body.name)
    finally:
        set_tenant(home)
    from billing import app_url
    await _invite(tid, email, "admin", member, body.admin_name, app_url(request))
    await audit(member, "onboard_tenant", "organizations", tid, f"{body.name} · admin {email}")
    return org


class SubIn(BaseModel):
    plan_id: str
    cycle: str
    start_date: str


@router.put("/platform/tenants/{tid}/subscription")
async def set_subscription(tid: str, body: SubIn, member: dict = Depends(require_super)):
    sub = await build_subscription(body.plan_id, body.cycle, body.start_date)
    res = await db.organizations.update_one({"tenant_id": tid}, {"$set": {"subscription": sub, "plan": sub["plan_name"], "seat_limit": sub["max_users"]}})
    if not res.matched_count:
        raise HTTPException(404, "Tenant not found")
    await audit(member, "set_subscription", "organizations", tid, f"{sub['plan_name']} {sub['cycle']} until {sub['expiry_date']}")
    return sub


@router.put("/platform/tenants/{tid}/status")
async def set_status(tid: str, body: dict = Body(...), member: dict = Depends(require_super)):
    if body.get("status") not in {"active", "suspended"}:
        raise HTTPException(422, "Status must be active or suspended")
    if tid == tenant():
        raise HTTPException(409, "You cannot suspend your own organisation")
    res = await db.organizations.update_one({"tenant_id": tid}, {"$set": {"status": body["status"]}})
    if not res.matched_count:
        raise HTTPException(404, "Tenant not found")
    await audit(member, f"tenant_{body['status']}", "organizations", tid)
    return {"ok": True}


# ---------- Invites ----------
async def _invite(tid: str, email: str, role: str, member: dict, name: str = "", base_url: str = ""):
    if role not in ROLES:
        raise HTTPException(422, "Unknown role")
    existing = await db.users.find_one({"email": email}, {"_id": 0})
    if existing and existing.get("tenant_id"):
        raise HTTPException(409, "This email already belongs to an organisation")
    org = await db.organizations.find_one({"tenant_id": tid}, {"_id": 0})
    limit = (org.get("subscription") or {}).get("max_users", 0)
    pending = await db.invites.count_documents({"tenant_id": tid, "status": "pending"})
    if limit and await seats_used(tid) + pending >= limit:
        raise HTTPException(409, f"User limit reached for the {org['subscription']['plan_name']} plan ({limit} users). Upgrade to add more.")
    await db.invites.update_many({"email": email, "status": "pending"}, {"$set": {"status": "superseded"}})
    inv = {"id": new_id(), "tenant_id": tid, "email": email, "role": role, "name": name, "status": "pending", "invited_by": member.get("name", ""), "created_at": now()}
    await db.invites.insert_one(inv)
    inv.pop("_id", None)
    if base_url:
        import emailer

        async def _send():
            eid = await emailer.send_invite(base_url, email, org.get("name", ""), role, member.get("name", ""), name)
            await db.invites.update_one({"id": inv["id"]}, {"$set": {"email_status": "sent" if eid else "failed", "email_id": eid}})
        asyncio.create_task(_send())
    if existing:
        await db.users.update_one({"user_id": existing["user_id"]}, {"$set": {"tenant_id": tid, "role": role}})
        await db.invites.update_one({"id": inv["id"]}, {"$set": {"status": "accepted", "accepted_at": now(), "user_id": existing["user_id"]}})
        inv["status"] = "accepted"
    return inv


class InviteIn(BaseModel):
    email: EmailStr
    role: str = "member"
    name: str = ""


@router.post("/invites", status_code=201)
async def invite(body: InviteIn, request: Request, member: dict = Depends(require_role("admin"))):
    if member["read_only"]:
        raise HTTPException(403, "Subscription expired; renew to invite users")
    from billing import app_url
    inv = await _invite(tenant(), body.email.lower(), body.role, member, body.name, app_url(request))
    await audit(member, "invite", "users", inv["id"], f"{inv['email']} as {inv['role']}")
    return inv


@router.delete("/invites/{iid}")
async def cancel_invite(iid: str, member: dict = Depends(require_role("admin"))):
    res = await db.invites.update_one({"id": iid, "tenant_id": tenant(), "status": "pending"}, {"$set": {"status": "cancelled"}})
    if not res.modified_count:
        raise HTTPException(404, "Invite not found")
    return {"ok": True}


# ---------- Files ----------
@router.post("/files", status_code=201)
async def upload(file: UploadFile = File(...), member: dict = Depends(current_member)):
    ext = (file.filename or "").rsplit(".", 1)[-1].lower() if "." in (file.filename or "") else ""
    if ext not in ALLOWED_EXT:
        raise HTTPException(422, "Allowed: PDF, images, Word, Excel, PowerPoint, text")
    data = await file.read()
    if not data or len(data) > MAX_BYTES:
        raise HTTPException(422, "File must be between 1 byte and 10 MB")
    path = f"{storage.APP_NAME}/{tenant()}/{new_id()}.{ext}"
    ctype = file.content_type or "application/octet-stream"
    try:
        res = await run_in_threadpool(storage.put_object, path, data, ctype)
    except Exception:
        raise HTTPException(502, "File storage is unavailable, please retry")
    doc = {"id": new_id(), "tenant_id": tenant(), "storage_path": res["path"], "filename": file.filename, "content_type": ctype, "size": len(data),
           "uploaded_by": member["user_id"], "is_deleted": False, "created_at": now()}
    await db.files.insert_one(doc)
    return {"file_id": doc["id"], "filename": doc["filename"], "size": doc["size"]}


@router.get("/files/{fid}")
async def download(fid: str, member: dict = Depends(current_member)):
    f = await db.files.find_one({"id": fid, "tenant_id": tenant(), "is_deleted": False}, {"_id": 0})
    if not f:
        raise HTTPException(404, "File not found")
    ok = f["uploaded_by"] == member["user_id"]
    if not ok and can_read("employee_documents", member):
        ok = bool(await db.employee_documents.find_one({"tenant_id": tenant(), "file_id": fid, **access("employee_documents", member)}))
    if not ok and can_read("hr_documents", member):
        ok = bool(await db.hr_documents.find_one({"tenant_id": tenant(), "file_id": fid}))
    for ent in ("library_documents", "expense_claims", "contracts", "candidates"):
        if not ok and can_read(ent, member):
            match = {"published.file_id": fid} if ent == "library_documents" and member["role"] not in {"admin", "hr"} else {"$or": [{"file_id": fid}, {"versions.file_id": fid}]}
            ok = bool(await db[ent].find_one({"tenant_id": tenant(), "$and": [match, access(ent, member)]}))
    org = await get_org()
    if not ok and fid in {org.get("signature_file_id"), org.get("logo_file_id"), (org.get("id_card") or {}).get("template_file_id"), (org.get("id_card") or {}).get("back_file_id")}:
        ok = True
    if not ok and can_read("vendor_documents", member):
        ok = bool(await db.vendor_documents.find_one({"tenant_id": tenant(), "file_id": fid}))
    if not ok and can_read("service_visits", member):
        ok = bool(await db.service_visits.find_one({"tenant_id": tenant(), "$and": [{"$or": [{"signature_file_id": fid}, {"photo_file_ids": fid}]},
                                                                                     access("service_visits", member)]}))
    if not ok and can_read("employees", member):
        ok = bool(await db.employees.find_one({"tenant_id": tenant(), "$and": [{"photo_file_id": fid}, access("employees", member)]}))
    if not ok:
        raise HTTPException(403, "Not allowed")
    data, ctype = await run_in_threadpool(storage.get_object, f["storage_path"])
    safe = re.sub(r'[^A-Za-z0-9._-]', "_", f["filename"])
    return Response(content=data, media_type=f.get("content_type") or ctype, headers={"Content-Disposition": f'inline; filename="{safe}"'})


# ---------- HR self-service ----------
def _hr_user(member):
    if "hr" not in member["plan_modules"] or member["role"] not in hr.HR_ADMIN | hr.SELF:
        raise HTTPException(403, "HR is not included in your subscription plan")


@router.post("/hr/attendance/{kind}")
async def clock(kind: str, member: dict = Depends(current_member)):
    _hr_user(member)
    if kind not in {"in", "out"}:
        raise HTTPException(404, "Unknown action")
    if member["read_only"]:
        raise HTTPException(403, "Subscription expired")
    return await hr.clock(member, kind)


@router.get("/hr/leave-balance")
async def leave_balance(employee_id: str = "", year: str = "", member: dict = Depends(current_member)):
    _hr_user(member)
    if member["role"] not in hr.HR_ADMIN or not employee_id:
        employee_id = (await hr.own_employee(member))["id"]
    return await hr.leave_balance(employee_id, year or date.today().isoformat()[:4])


@router.get("/hr/org-chart")
async def org_chart(member: dict = Depends(current_member)):
    _hr_user(member)
    return await db.employees.find({"tenant_id": tenant(), "status": "active"},
                                   {"_id": 0, "id": 1, "name": 1, "designation": 1, "department_name": 1, "manager_id": 1, "number": 1}).to_list(5000)


@router.get("/hr/payroll/{rid}/payslips")
async def run_payslips(rid: str, member: dict = Depends(current_member)):
    if not has_module(member, "hr") and not (member["role"] == "finance" and "hr" in member["plan_modules"]):
        raise HTTPException(403, "Not allowed")
    return await db.payslips.find({"tenant_id": tenant(), "run_id": rid}, {"_id": 0}).sort("employee_name", 1).to_list(5000)


def _hr_only(member):
    if not has_module(member, "hr"):
        raise HTTPException(403, "Only HR can export statutory files")


async def _final_slips(rid):
    run = await db.payroll_runs.find_one({"tenant_id": tenant(), "id": rid}, {"_id": 0})
    if not run:
        raise HTTPException(404, "Payroll run not found")
    if run["status"] != "finalized":
        raise HTTPException(409, "Finalise the payroll before exporting statutory files")
    return run, await db.payslips.find({"tenant_id": tenant(), "run_id": rid}, {"_id": 0}).sort("employee_name", 1).to_list(5000)


@router.get("/hr/payroll/{rid}/pf-ecr")
async def pf_ecr(rid: str, member: dict = Depends(current_member)):
    _hr_only(member)
    run, slips = await _final_slips(rid)
    lines = []
    for s in slips:
        epf_w = round(min(s["basic"], 15000))
        epf, eps = round(epf_w * 0.12), round(min(epf_w, 15000) * 0.0833)
        lines.append("#~#".join(map(str, [s.get("uan", ""), s["employee_name"].upper(), round(s["gross"]), epf_w, epf_w, epf_w, epf, eps, epf - eps, int(s["lop_days"]), 0])))
    await audit(member, "export", "payroll_runs", rid, "PF ECR")
    return Response("\n".join(lines), media_type="text/plain", headers={"Content-Disposition": f'attachment; filename="PF_ECR_{run["month"]}.txt"'})


@router.get("/hr/payroll/{rid}/esi-challan")
async def esi_challan(rid: str, member: dict = Depends(current_member)):
    _hr_only(member)
    run, slips = await _final_slips(rid)
    rows = ["IP Number,Employee,Days paid,ESI wages,Employee contribution (0.75%),Employer contribution (3.25%),Total"]
    te = tr = 0
    for s in slips:
        if s["gross"] > 21000:
            continue
        e, r = r2(s["gross"] * 0.0075), r2(s["gross"] * 0.0325)
        te, tr = te + e, tr + r
        rows.append(f'{s.get("esi_ip", "")},{s["employee_name"]},{s["days_in_month"] - s["lop_days"]},{s["gross"]},{e},{r},{r2(e + r)}')
    rows.append(f",TOTAL,,,{r2(te)},{r2(tr)},{r2(te + tr)}")
    await audit(member, "export", "payroll_runs", rid, "ESI challan")
    return Response("\n".join(rows), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="ESI_Challan_{run["month"]}.csv"'})


@router.get("/hr/form16")
async def form16(fy: str, employee_id: str = "", member: dict = Depends(current_member)):
    _hr_user(member)
    if not re.fullmatch(r"\d{4}-\d{2}", fy):
        raise HTTPException(422, "Financial year must look like 2026-27")
    emp = await db.employees.find_one({"tenant_id": tenant(), "id": employee_id}, {"_id": 0}) if member["role"] in hr.HR_ADMIN and employee_id else await hr.own_employee(member)
    if not emp:
        raise HTTPException(404, "Employee not found")
    y = int(fy[:4])
    months = [f"{y}-{m:02d}" for m in range(4, 13)] + [f"{y + 1}-{m:02d}" for m in range(1, 4)]
    slips = await db.payslips.find({"tenant_id": tenant(), "employee_id": emp["id"], "status": "final", "month": {"$in": months}}, {"_id": 0}).sort("month", 1).to_list(12)
    gross = r2(sum(s["gross"] for s in slips))
    pt = r2(sum(s["professional_tax"] for s in slips))
    tds = r2(sum(s["tds"] for s in slips))
    taxable = max(0, gross - 75000)
    quarters = {}
    for s in slips:
        m = int(s["month"][5:])
        q = "Q1 (Apr-Jun)" if 4 <= m <= 6 else "Q2 (Jul-Sep)" if 7 <= m <= 9 else "Q3 (Oct-Dec)" if m >= 10 else "Q4 (Jan-Mar)"
        quarters[q] = r2(quarters.get(q, 0) + s["tds"])
    org = await get_org()
    return {"fy": fy, "assessment_year": f"{y + 1}-{str(y + 2)[2:]}", "employer": {"name": org.get("legal_name") or org.get("name"), "pan": org.get("pan", ""),
            "tan": org.get("tan", ""), "address": org.get("address", "")},
            "employee": {k: emp.get(k, "") for k in ("name", "number", "pan", "designation", "email")}, "months": len(slips),
            "part_a": [{"quarter": q, "tds": v} for q, v in quarters.items()],
            "part_b": {"gross_salary": gross, "standard_deduction": min(gross, 75000), "professional_tax": pt, "regime": "New (115BAC)",
                       "taxable_income": r2(taxable), "tax_on_income": r2(hr.income_tax(taxable)), "tds_deducted": tds,
                       "pf_employee": r2(sum(s["pf"] for s in slips))}}


__all__ = ["router", "IN_ENV", "get_org", "r2"]
