import logging
from calendar import monthrange
from datetime import date, timedelta

from fastapi import APIRouter, Depends
from pymongo.errors import DuplicateKeyError

import emailer
from core import ROLES, audit, current_member, db, get_org, now, r2, set_tenant, tenant, today
from logic import ACTIONS, ENTITIES, fail, insert, save

router = APIRouter(prefix="/api")
log = logging.getLogger(__name__)
OWNERS = {"admin", "finance", "hr"}
LEAD_DAYS = 7

# code: (law, title, frequency, owner_role, due(period_start) -> date)
def _next_month(d: date, day: int) -> date:
    y, m = (d.year + 1, 1) if d.month == 12 else (d.year, d.month + 1)
    return date(y, m, min(day, monthrange(y, m)[1]))


def _tds_deposit(d: date) -> date:
    return date(d.year, 4, 30) if d.month == 3 else _next_month(d, 7)


def _q_return(d: date) -> date:
    return {4: date(d.year, 7, 31), 7: date(d.year, 10, 31), 10: date(d.year + 1, 1, 31), 1: date(d.year, 5, 31)}[d.month]


OBLIGATIONS = {
    "GSTR1": ("GST", "GSTR-1 outward supplies return", "monthly", "finance", lambda d: _next_month(d, 11)),
    "GSTR3B": ("GST", "GSTR-3B summary return & GST payment", "monthly", "finance", lambda d: _next_month(d, 20)),
    "TDS_DEP": ("TDS", "TDS deposit (challan ITNS 281) on salaries & payments", "monthly", "finance", _tds_deposit),
    "PF_ECR": ("PF", "PF ECR upload & EPF payment", "monthly", "hr", lambda d: _next_month(d, 15)),
    "ESI": ("ESI", "ESI contribution payment", "monthly", "hr", lambda d: _next_month(d, 15)),
    "TDS_24Q": ("TDS", "TDS return Form 24Q (salaries)", "quarterly", "finance", _q_return),
    "TDS_26Q": ("TDS", "TDS return Form 26Q (non-salary)", "quarterly", "finance", _q_return),
    "FORM16": ("TDS", "Issue Form 16 to employees", "yearly", "hr", lambda d: date(d.year + 1, 6, 15)),
    "GSTR9": ("GST", "GSTR-9 annual GST return", "yearly", "finance", lambda d: date(d.year + 1, 12, 31)),
}

ENTITIES["compliance_items"] = dict(module="work", required=["code", "period", "due_date"], search=["title", "law", "period", "reference"],
                                    roles=(OWNERS, OWNERS), status="pending")


def _periods(code: str, start: date, end: date):
    freq = OBLIGATIONS[code][2]
    d = date(start.year, start.month, 1) - timedelta(days=800)
    d = date(d.year, d.month, 1)
    while d <= end:
        ok = freq == "monthly" or (freq == "quarterly" and d.month in {1, 4, 7, 10}) or (freq == "yearly" and d.month == 4)
        if ok:
            due = OBLIGATIONS[code][4](d)
            if start <= due <= end:
                label = d.strftime("%Y-%m") if freq == "monthly" else f"Q{((d.month - 4) % 12) // 3 + 1} FY{d.year if d.month >= 4 else d.year - 1}-{(d.year + 1 if d.month >= 4 else d.year) % 100:02d}" \
                    if freq == "quarterly" else f"FY{d.year}-{(d.year + 1) % 100:02d}"
                yield d, label, due
        d = _next_month(d, 1)


async def _estimate(code: str, period_start: date):
    if code in {"PF_ECR", "ESI", "TDS_DEP"}:
        run = await db.payroll_runs.find_one({"tenant_id": tenant(), "month": period_start.strftime("%Y-%m"), "status": "finalized"}, {"_id": 0, "id": 1})
        if not run:
            return None
        key, factor = {"PF_ECR": ("pf", 2), "ESI": ("esi", 4 / 0.75), "TDS_DEP": ("tds", 1)}[code]
        slips = await db.payslips.find({"tenant_id": tenant(), "run_id": run["id"]}, {"_id": 0, key: 1}).to_list(5000)
        return r2(sum(float(s.get(key) or 0) for s in slips) * factor)
    if code == "GSTR3B":
        end = _next_month(period_start, 1)
        rows = await db.journals.aggregate([{"$match": {"tenant_id": tenant(), "status": "posted", "date": {"$gte": period_start.isoformat(), "$lt": end.isoformat()}}},
                                            {"$unwind": "$lines"}, {"$match": {"lines.account_code": "2100"}},
                                            {"$group": {"_id": None, "v": {"$sum": {"$subtract": ["$lines.credit", "$lines.debit"]}}}}]).to_list(1)
        return r2(rows[0]["v"]) if rows else None
    return None


async def ensure_calendar(horizon_days: int = 120):
    org = await get_org()
    off = set(org.get("compliance_disabled") or [])
    await db.compliance_items.create_index([("tenant_id", 1), ("code", 1), ("period", 1)], unique=True)
    start, end, made = date.today() - timedelta(days=45), date.today() + timedelta(days=horizon_days), 0
    for code, (law, title, freq, owner, _) in OBLIGATIONS.items():
        if code in off:
            continue
        for ps, label, due in _periods(code, start, end):
            if await db.compliance_items.find_one({"tenant_id": tenant(), "code": code, "period": label}, {"_id": 1}):
                continue
            try:
                await insert("compliance_items", {"code": code, "law": law, "title": f"{title} — {label}", "frequency": freq, "owner_role": owner, "period": label,
                                                "period_start": ps.isoformat(), "due_date": due.isoformat(), "estimated_amount": await _estimate(code, ps)},
                           {"user_id": "system", "name": "Compliance calendar", "role": "admin", "email": "", "plan_modules": ["work"]})
            except DuplicateKeyError:
                continue
            made += 1
    for it in await db.compliance_items.find({"tenant_id": tenant(), "status": {"$in": ["pending", "overdue"]}, "period_start": {"$lte": today()},
                                              "code": {"$in": ["PF_ECR", "ESI", "TDS_DEP", "GSTR3B"]}}, {"_id": 0, "id": 1, "code": 1, "period_start": 1, "estimated_amount": 1}).to_list(200):
        est = await _estimate(it["code"], date.fromisoformat(it["period_start"]))
        if est is not None and est != it.get("estimated_amount"):
            await db.compliance_items.update_one({"id": it["id"]}, {"$set": {"estimated_amount": est}})
    return made


@router.get("/compliance/calendar")
async def calendar(member: dict = Depends(current_member)):
    if member["role"] not in OWNERS:
        fail(403, "Only admin, finance and HR can see the compliance calendar")
    if not member["read_only"]:
        await ensure_calendar()
    items = await db.compliance_items.find({"tenant_id": tenant()}, {"_id": 0}).sort("due_date", 1).to_list(1000)
    td = today()
    for i in items:
        i["overdue"] = i["status"] in {"pending", "overdue"} and i["due_date"] < td
        i["days_left"] = (date.fromisoformat(i["due_date"]) - date.today()).days
    org = await get_org()
    people = await _eligible()
    names = {p["user_id"]: p["name"] for p in people}
    owners = {k: v for k, v in (org.get("compliance_owners") or {}).items() if v in names}
    for i in items:
        i["owner_name"] = names.get(owners.get(i["code"]), "")
    return {"items": items, "obligations": {k: {"law": v[0], "title": v[1], "frequency": v[2], "owner_role": v[3], "owner_id": owners.get(k, ""),
                                                "owner_name": names.get(owners.get(k), "")} for k, v in OBLIGATIONS.items()},
            "disabled": org.get("compliance_disabled") or [], "people": people}


async def _eligible():
    rows = await db.users.find({"tenant_id": tenant(), "status": {"$ne": "revoked"}, "role": {"$in": list(OWNERS)}}, {"_id": 0, "user_id": 1, "name": 1, "role": 1, "email": 1}).to_list(500)
    return [{"user_id": u["user_id"], "name": u.get("name") or u.get("email") or "User", "role": u["role"]} for u in sorted(rows, key=lambda u: u.get("name") or "")]


@router.put("/compliance/owners")
async def set_owners(body: dict, member: dict = Depends(current_member)):
    if member["role"] != "admin" or member["read_only"]:
        fail(403, "Only an admin can assign compliance owners")
    ok = {p["user_id"]: p["name"] for p in await _eligible()}
    old = (await get_org()).get("compliance_owners") or {}
    incoming = {**old, body["code"]: body.get("user_id") or ""} if "code" in body else (body.get("owners") or {})
    owners = {}
    for code, uid in incoming.items():
        if code not in OBLIGATIONS:
            fail(422, f"Unknown filing {code}")
        if uid and uid not in ok:
            fail(422, "Owners must be active admin, finance or HR users")
        if uid:
            owners[code] = uid
    await db.organizations.update_one({"tenant_id": tenant()}, {"$set": {"compliance_owners": owners}})
    moved = 0
    for it in await db.compliance_items.find({"tenant_id": tenant(), "status": {"$in": ["pending", "overdue"]}, "task_id": {"$nin": [None, ""]}},
                                             {"_id": 0, "task_id": 1, "code": 1, "owner_role": 1}).to_list(2000):
            u = await _owner(it, owners)
            res = await db.tasks.update_one({"tenant_id": tenant(), "id": it["task_id"], "status": {"$ne": "done"}, "assignee_id": {"$ne": (u or {}).get("user_id", "")}},
                                            {"$set": {"assignee_id": (u or {}).get("user_id", ""), "assignee_name": (u or {}).get("name", ""), "assignee_email": (u or {}).get("email", "")}, "$inc": {"version": 1}})
            moved += res.modified_count
    await audit(member, "compliance_owners", "organizations", tenant(), ", ".join(f"{k}={ok[v]}" for k, v in owners.items()) or "defaults")
    return {"owners": owners, "tasks_reassigned": moved}


async def mark_filed(d, b, m):
    if d["status"] == "filed":
        fail(409, "Already marked as filed")
    ref = (b.get("reference") or "").strip()
    if not ref:
        fail(422, "Enter the ARN / challan / acknowledgement number")
    try:
        filed_on = date.fromisoformat(str(b.get("filed_on") or today())[:10]).isoformat()
    except ValueError:
        fail(422, "Filed on must be a date")
    if filed_on > today():
        fail(422, "Filed on cannot be in the future")
    out = await save("compliance_items", d, m, "file", {"status": "filed", "reference": ref, "filed_on": filed_on, "amount_paid": r2(b.get("amount_paid")),
                                                        "filed_late": filed_on > d["due_date"], "filed_by": m.get("name", "")})
    if d.get("task_id"):
        await db.tasks.update_one({"id": d["task_id"], "status": {"$ne": "done"}}, {"$set": {"status": "done", "completed_at": now()}, "$inc": {"version": 1}})
    return out


ACTIONS[("compliance_items", "file")] = mark_filed


async def _owner(it: dict, owners: dict | None = None):
    uid = (owners if owners is not None else ((await get_org()).get("compliance_owners") or {})).get(it["code"])
    if uid:
        u = await db.users.find_one({"tenant_id": tenant(), "user_id": uid, "status": {"$ne": "revoked"}, "role": {"$in": list(OWNERS)}}, {"_id": 0})
        if u:
            return u
    for r in (it["owner_role"], "admin"):
        u = await db.users.find_one({"tenant_id": tenant(), "role": r, "status": {"$ne": "revoked"}}, {"_id": 0}, sort=[("created_at", 1)])
        if u:
            return u
    return None


async def compliance_daily() -> dict:
    n = {"created": 0, "tasks": 0, "overdue": 0}
    for org in await db.organizations.find({"status": {"$ne": "suspended"}}, {"_id": 0, "tenant_id": 1, "name": 1}).to_list(5000):
        set_tenant(org["tenant_id"])
        try:
            n["created"] += await ensure_calendar()
            horizon = (date.today() + timedelta(days=LEAD_DAYS)).isoformat()
            for it in await db.compliance_items.find({"tenant_id": tenant(), "status": {"$in": ["pending", "overdue"]}, "task_id": {"$in": [None, ""]}, "due_date": {"$lte": horizon}},
                                                     {"_id": 0}).to_list(500):
                owner = await _owner(it)
                sysm = {"user_id": "system", "name": "Compliance calendar", "role": "admin", "email": "", "plan_modules": ["work"]}
                t = await insert("tasks", {"title": f"File {it['title']}", "due_date": it["due_date"], "priority": "high", "team": "compliance",
                                           "assignee_id": (owner or {}).get("user_id", ""), "description": f"{it['law']} compliance due {it['due_date']}. "
                                           f"Estimated ₹{it.get('estimated_amount') or '—'}. Mark it filed in the compliance calendar with the ARN/challan number."}, sysm)
                await db.compliance_items.update_one({"id": it["id"]}, {"$set": {"task_id": t["id"], "reminded_at": now()}})
                n["tasks"] += 1
                if owner and owner.get("email"):
                    await emailer.send_email(to=owner["email"], subject=f"{org['name']}: {it['title']} due {it['due_date']}",
                                             html=emailer._wrap(f"{it['law']} filing due {it['due_date']}", f"<p>{it['title']} is due on <strong>{it['due_date']}</strong>. "
                                                                "A task has been added to your inbox."
                                                                + (" The return draft is ready to review under Compliance calendar." if it["code"] in {"GSTR1", "GSTR3B"} else "")
                                                                + "</p>", "", ""))
            res = await db.compliance_items.update_many({"tenant_id": tenant(), "status": "pending", "due_date": {"$lt": today()}}, {"$set": {"status": "overdue"}})
            n["overdue"] += res.modified_count
        except Exception as exc:
            log.exception("compliance daily failed for %s: %s", org["tenant_id"], exc)
    return n


@router.put("/compliance/settings")
async def settings(body: dict, member: dict = Depends(current_member)):
    if member["role"] != "admin" or member["read_only"]:
        fail(403, "Only an admin can change the compliance calendar")
    off = [c for c in body.get("disabled") or [] if c in OBLIGATIONS]
    await db.organizations.update_one({"tenant_id": tenant()}, {"$set": {"compliance_disabled": off}})
    await audit(member, "compliance_settings", "organizations", tenant(), ", ".join(off) or "all on")
    return {"disabled": off}


__all__ = ["ROLES"]
