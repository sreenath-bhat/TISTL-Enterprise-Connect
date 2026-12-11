import asyncio
import logging
import re
import sys
from contextlib import suppress
from pathlib import Path

from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).parent))

load_dotenv(Path(__file__).parent / ".env")

from fastapi import APIRouter, Body, Depends, FastAPI, File, Form, Header, HTTPException, Request, Response, UploadFile  # noqa: E402
from starlette.concurrency import run_in_threadpool  # noqa: E402
from pydantic import BaseModel  # noqa: E402
from pymongo import ASCENDING, DESCENDING, IndexModel  # noqa: E402
from pymongo.errors import DuplicateKeyError  # noqa: E402
from fastapi.responses import JSONResponse  # noqa: E402
from starlette.middleware.cors import CORSMiddleware  # noqa: E402
import os  # noqa: E402

try:
    from backend.clerk_auth import clerk_router
except ModuleNotFoundError:
    from clerk_auth import clerk_router

from core import (ALL_MODULES, DEMO_TENANT, IN_ENV, MODULE_ACCESS, RANK, RETIRED_ROLES, ROLES, tenant, audit, client, current_member, db,  # noqa: E402
                  effective_role, get_org, has_module, new_id, now, require_role, require_super, seats_used, set_tenant)
import hr  # noqa: E402
import storage  # noqa: E402
import workspace  # noqa: E402
import modules  # noqa: E402
import lifecycle  # noqa: E402
import digest  # noqa: E402
import sso_oidc  # noqa: E402
import sso_saml  # noqa: E402
import compliance  # noqa: E402
import gst_returns  # noqa: E402
import field_service  # noqa: E402
import idcards  # noqa: E402
import vendor_onboarding  # noqa: E402
import field_route  # noqa: E402
import vendor_portal  # noqa: E402
import einvoice  # noqa: E402
import facilities  # noqa: E402
import logistics  # noqa: E402,F401
import reception  # noqa: E402
import release_b  # noqa: E402
from logic import (access, can_read, entity_or_404, ACTIONS, ENTITIES, FILTERS, PROTECTED, apply_decision, fail, get_doc, insert, move_stock, prepare,  # noqa: E402
                   record_payment, roles_for, save)
import reports  # noqa: E402
from seed import seed  # noqa: E402

INDEXES = {"users": [IndexModel([("user_id", ASCENDING)], name="user_id", unique=True)],
           "audit_logs": [IndexModel([("tenant_id", ASCENDING), ("at", DESCENDING)], name="tenant_at")],
           "approvals": [IndexModel([("tenant_id", ASCENDING), ("status", ASCENDING)], name="tenant_status")],
           "payments": [IndexModel([("idempotency_key", ASCENDING)], name="idem", sparse=True)],
           "bookings": [IndexModel([("slots", ASCENDING)], name="slot_unique", unique=True, partialFilterExpression={"slots": {"$exists": True}})],
           "vendor_links": [IndexModel([("token_hash", ASCENDING)], name="token_hash", unique=True)],
           "geocache": [IndexModel([("key", ASCENDING)], name="key", unique=True)],
           "stock_movements": [IndexModel([("tenant_id", ASCENDING), ("item_id", ASCENDING), ("warehouse_id", ASCENDING)], name="stock")]}
for _e in ENTITIES:
    INDEXES.setdefault(_e, []).extend([IndexModel([("id", ASCENDING)], name="id", unique=True),
                                       IndexModel([("tenant_id", ASCENDING), ("status", ASCENDING), ("created_at", DESCENDING)], name="tenant_status_created")])

app = FastAPI(title="Enterprise Connect API")
api = APIRouter(prefix="/api")
log = logging.getLogger(__name__)


async def ensure_indexes():
    for coll, models in INDEXES.items():
        for m in models:
            try:
                await db[coll].create_indexes([m])
            except Exception as exc:
                log.error("ensure_indexes(%s.%s): %s", coll, m.document["name"], exc)


@app.exception_handler(DuplicateKeyError)
async def duplicate_key(request: Request, exc: DuplicateKeyError):
    msg = "That time slot is already booked — pick another time" if "slot" in str(exc) else "This record already exists"
    return JSONResponse(status_code=409, content={"detail": msg})


async def add_facilities_module():
    await db.plans.update_one({"name": "Premium", "modules": {"$ne": "facilities"}}, {"$push": {"modules": "facilities"}})
    await db.organizations.update_one({"tenant_id": DEMO_TENANT, "subscription.modules": {"$ne": "facilities"}}, {"$push": {"subscription.modules": "facilities"}})


def redact(entity: str, doc, member: dict):
    if isinstance(doc, dict):
        for k in [k for k in doc if k.endswith("_hash")]:
            doc.pop(k)
    if entity == "tickets" and member["role"] == "member" and isinstance(doc, dict):
        doc["thread"] = [x for x in doc.get("thread", []) if not x.get("internal")]
        if "_history" in doc:
            doc["_history"] = [h for h in doc["_history"] if h.get("action") != "internal_note"]
    if entity == "library_documents" and member["role"] not in {"admin", "hr"} and isinstance(doc, dict) and doc.get("published"):
        p = doc["published"]
        doc.update(file_id=p["file_id"], filename=p.get("filename", ""), doc_version=p["doc_version"], approved_by=p.get("approved_by"),
                   approved_at=p.get("approved_at"), status="approved" if doc.get("status") != "archived" else "archived", versions=[], change_note="")
    return doc


@api.get("/")
async def root():
    return {"app": "Enterprise Connect", "status": "ok"}


@api.get("/me")
async def me(member: dict = Depends(current_member)):
    org = await get_org()
    modules = [m for m in MODULE_ACCESS if has_module(member, m)]
    perms = {e: {"read": can_read(e, member), "write": can_read(e, member) and member["role"] in roles_for(e)[1] and not member["read_only"],
                 "create": not ENTITIES[e].get("create") or member["role"] in ENTITIES[e]["create"]} for e in ENTITIES}
    emp = await db.employees.find_one({"tenant_id": tenant(), "email": member.get("email") or "__none__"}, {"_id": 0, "id": 1, "name": 1})
    return {"user": member, "modules": modules, "permissions": perms, "organization": org, "employee": emp}


BLOCKED_FILTER = re.compile(r"(^|_)(salary|ctc|pan|aadhaar|bank|token|password|secret|notes?|internal|hash|tenant|ifsc|uan|esic|basic|gross|net|pay|earnings|deductions)(_|$)|account_number")
LIST_FILTERS = {"category", "type", "priority", "resource_type", "vehicle_type", "wo_type", "direction", "doc_type", "role", "source", "stage", "industry", "city",
                "state", "vendor_type", "gst_registration", "leave_type", "department_name", "designation", "employment_type", "returnable", "chargeable",
                "requires_approval", "billable", "fuel_type", "msme_type", "account_name", "vendor_name", "technician_name", "host_name", "party_type", "kind",
                "account_type", "code", "method", "mode", "location_name", "warehouse_name", "assignee_name", "owner_name", "frequency"}
DATE_FIELDS = {"created_at", "date", "due_date", "scheduled_at", "start_at", "valid_from", "planned_start", "issued_on", "return_due", "next_due", "start_date",
               "end_date", "expiry_date", "renewal_date", "period"}


@api.get("/v1/{entity}")
async def list_records(entity: str, request: Request, member: dict = Depends(current_member)):
    scope = access(entity, member)
    q = dict(request.query_params)
    flt = {"tenant_id": tenant(), **({"$and": [scope]} if scope else {})}
    if q.get("status"):
        flt["status"] = {"$in": q["status"].split(",")}
    for f in FILTERS & q.keys():
        flt[f] = (q[f] == "true") if f == "billable" else q[f]
    e = ENTITIES[entity]
    for k, v in q.items():
        if k.startswith("f_") and v != "" and re.fullmatch(r"[a-z_]{2,40}", k[2:]) and not BLOCKED_FILTER.search(k[2:]):
            if v in ("true", "false"):
                flt[k[2:]] = v == "true"
            elif re.fullmatch(r"-?\d+(\.\d+)?", v):
                flt[k[2:]] = {"$in": [v, float(v), int(float(v))] if float(v).is_integer() else [v, float(v)]}
            else:
                flt[k[2:]] = v
    df = q.get("date_field") or "created_at"
    if (q.get("date_from") or q.get("date_to")) and re.fullmatch(r"[a-z_]{2,40}", df) and (df in DATE_FIELDS or df in {"until", "from"} or df.endswith(("_date", "_at", "_on", "_until", "_from"))):
        rng = {}
        if q.get("date_from"):
            rng["$gte"] = q["date_from"]
        if q.get("date_to"):
            rng["$lte"] = q["date_to"] + ("T23:59:59.999999+99:99" if df.endswith("_at") or len(q["date_to"]) == 10 else "")
        flt[df] = rng
    if q.get("q"):
        rx = {"$regex": re.escape(q["q"]), "$options": "i"}
        flt["$or"] = [{f: rx} for f in ENTITIES[entity].get("search", ["name"])]
    try:
        limit = max(1, min(int(q.get("limit", 50)), 500))
        skip = max(0, int(q.get("skip", 0)))
    except ValueError:
        raise HTTPException(422, "limit and skip must be numbers")
    sort = q.get("sort") or "-created_at"
    if not re.fullmatch(r"-?[a-z_]+", sort):
        raise HTTPException(422, "Invalid sort")
    total = await db[entity].count_documents(flt)
    items = await db[entity].find(flt, {"_id": 0}).sort(sort.lstrip("-"), -1 if sort.startswith("-") else 1).skip(skip).limit(limit).to_list(limit)
    for t in items:
        redact(entity, t, member)
    return {"items": items, "total": total}


@api.post("/v1/payments", status_code=201)
async def create_payment(body: dict = Body(...), idempotency_key: str = Header(None), member: dict = Depends(current_member)):
    access("payments", member, write=True, create=True)
    return await record_payment(body, member, idempotency_key)


@api.post("/v1/{entity}", status_code=201)
async def create_record(entity: str, body: dict = Body(...), member: dict = Depends(current_member)):
    access(entity, member, write=True, create=True)
    if ENTITIES[entity].get("readonly"):
        raise HTTPException(405, "Records are created by business actions")
    return await insert(entity, body, member)


@api.get("/v1/{entity}/{rid}")
async def get_record(entity: str, rid: str, member: dict = Depends(current_member)):
    doc = await get_doc(entity, rid, access(entity, member))
    history = await db.audit_logs.find({"tenant_id": tenant(), "record_id": rid}, {"_id": 0}).sort("at", -1).to_list(50)
    return redact(entity, {**doc, "_history": history}, member)


@api.patch("/v1/{entity}/{rid}")
async def update_record(entity: str, rid: str, body: dict = Body(...), member: dict = Depends(current_member)):
    e = ENTITIES.get(entity) or entity_or_404(entity)
    doc = await get_doc(entity, rid, access(entity, member, write=True))
    if e.get("readonly"):
        raise HTTPException(405, "Read-only record")
    if "editable" in e and doc["status"] not in e["editable"]:
        raise HTTPException(409, f"Record is {doc['status'].replace('_', ' ')} and can no longer be edited")
    if "version" in body and int(body["version"]) != doc["version"]:
        raise HTTPException(409, "Record was changed by someone else; reload and retry")
    changes = {k: v for k, v in body.items() if k not in PROTECTED}
    if entity == "timesheets" and member["role"] == "member":
        changes.pop("rate", None)
    if entity == "employees" and member["role"] not in hr.HR_ADMIN:
        changes = {k: v for k, v in changes.items() if k in hr.SELF_EDIT}
    if entity in hr.LINKED and member["role"] not in hr.HR_ADMIN:
        changes.pop("employee_id", None)
    if entity in {"attendance", "employee_documents"} and member["role"] not in hr.HR_ADMIN:
        raise HTTPException(403, "Only HR can edit these records")
    if e.get("status_editable") and body.get("status") and member["role"] not in e.get("own", set()):
        changes["status"] = body["status"]
    if entity == "sales_orders" and doc.get("invoice_id"):
        raise HTTPException(409, "Order is already invoiced and can no longer be edited")
    if entity == "deals" and changes.get("stage") in {"closed_won", "closed_lost"}:
        raise HTTPException(422, "Use Win / Lose actions to close a deal")
    if entity == "deals" and doc["stage"] in {"closed_won", "closed_lost"}:
        raise HTTPException(409, "Closed deals cannot be edited")
    merged = {**doc, **changes}
    merged.pop("_history", None)
    await prepare(entity, merged, member, False)
    fields = {k: v for k, v in merged.items() if k not in {"id", "version", "_id"}}
    was = doc["status"]
    out = await save(entity, doc, member, "update", fields)
    if entity == "tasks" and was != "done" and out["status"] == "done":
        await workspace.after_task_done(out, member)
    return redact(entity, out, member)


@api.post("/v1/{entity}/{rid}/actions/{action}")
async def run_action(entity: str, rid: str, action: str, body: dict = Body(default={}), member: dict = Depends(current_member)):
    fn = ACTIONS.get((entity, action))
    if not fn:
        raise HTTPException(404, "Unknown action")
    doc = await get_doc(entity, rid, access(entity, member, write=True))
    return redact(entity, await fn(doc, body or {}, member), member)


# ---------- Approvals ----------
@api.get("/directory")
async def people_directory(member: dict = Depends(current_member)):
    rows = await db.users.find({**IN_ENV, "tenant_id": tenant(), "status": {"$ne": "revoked"}}, {"_id": 0, "user_id": 1, "name": 1, "role": 1}).sort("name", 1).to_list(1000)
    return {"items": [{"id": u["user_id"], "name": f"{u.get('name') or 'User'} · {u['role']}"} for u in rows]}


@api.get("/approvals")
async def list_approvals(status: str = "pending", member: dict = Depends(current_member)):
    flt = {"tenant_id": tenant(), "status": status}
    roles = await workspace.acting_roles(member)
    if member["role"] != "admin":
        flt["$or"] = [{"approver_role": {"$in": list(roles)}}, {"requested_by": member["user_id"]}]
    items = await db.approvals.find(flt, {"_id": 0}).sort("created_at", -1).to_list(200)
    for a in items:
        a["can_decide"] = a["status"] == "pending" and (a["requested_by"] != member["user_id"] and (member["role"] == "admin" or a["approver_role"] in roles)) \
            and not any(st.get("by_id") == member["user_id"] and st.get("decision") == "approve" for st in a.get("steps") or [])
    return items


class Decision(BaseModel):
    comment: str = ""


@api.post("/approvals/{aid}/{decision}")
async def decide(aid: str, decision: str, body: Decision, member: dict = Depends(current_member)):
    if decision not in {"approve", "reject"}:
        raise HTTPException(404, "Unknown decision")
    writable(member)
    ap = await db.approvals.find_one({"id": aid, "tenant_id": tenant()}, {"_id": 0})
    if not ap:
        raise HTTPException(404, "Not found")
    roles = await workspace.acting_roles(member)
    if member["role"] != "admin" and ap["approver_role"] not in roles:
        await audit(member, f"approval_{decision}", ap["entity"], ap["record_id"], "denied", "denied")
        raise HTTPException(403, "You are not an approver for this request")
    if ap["requested_by"] == member["user_id"]:
        raise HTTPException(403, "You cannot approve your own request")
    if ap["status"] != "pending":
        raise HTTPException(409, "Already decided")
    if decision == "reject" and not body.comment.strip():
        raise HTTPException(422, "A comment is required when rejecting")
    if decision == "approve" and any(st.get("by_id") == member["user_id"] and st.get("decision") == "approve" for st in ap.get("steps") or []):
        raise HTTPException(409, "You already approved an earlier level; a different approver must decide this level")
    step = {"level": ap.get("level", 0) + 1, "role": ap["approver_role"], "decision": decision, "by": member.get("name", ""), "by_id": member["user_id"],
            "on_behalf": ap["approver_role"] != member["role"] and member["role"] != "admin", "comment": body.comment, "at": now()}
    levels = ap.get("levels") or [ap["approver_role"]]
    if decision == "approve" and ap.get("level", 0) + 1 < len(levels):
        nxt = ap.get("level", 0) + 1
        res = await db.approvals.update_one({"id": aid, "status": "pending", "level": ap.get("level", 0)},
                                            {"$set": {"level": nxt, "approver_role": levels[nxt], "escalated": False}, "$push": {"steps": step}})
        if res.modified_count == 0:
            raise HTTPException(409, "Already decided")
        await audit(member, "approval_step", ap["entity"], ap["record_id"], f"level {nxt} of {len(levels)} approved; next: {levels[nxt]}")
        return {"ok": True, "next_level": levels[nxt]}
    res = await db.approvals.update_one({"id": aid, "status": "pending", "level": ap.get("level", 0)}, {"$set": {
        "status": "approved" if decision == "approve" else "rejected", "decided_by": member.get("name", ""), "decided_by_id": member["user_id"],
        "decided_at": now(), "comment": body.comment}, "$push": {"steps": step}})
    if res.modified_count == 0:
        raise HTTPException(409, "Already decided")
    try:
        await apply_decision(ap, decision, member)
    except HTTPException:
        await db.approvals.update_one({"id": aid}, {"$set": {"status": "pending", "decided_by": None, "decided_at": None}, "$pop": {"steps": 1}})
        raise
    return {"ok": True}


# ---------- Inventory ----------
def writable(member: dict):
    if member["read_only"]:
        raise HTTPException(403, "Your subscription has expired. The workspace is read-only until the plan is renewed.")


@api.get("/inventory/stock")
async def stock(member: dict = Depends(current_member)):
    if member["role"] not in MODULE_ACCESS["inventory"] | {"sales"} or "inventory" not in member["plan_modules"]:
        raise HTTPException(403, "Not allowed")
    return await reports.stock_summary()


class Adjust(BaseModel):
    item_id: str
    warehouse_id: str
    qty: float
    reason: str


@api.post("/inventory/adjust")
async def adjust(body: Adjust, member: dict = Depends(require_role("admin", "operations"))):
    writable(member)
    if "inventory" not in member["plan_modules"]:
        raise HTTPException(403, "This module is not included in your subscription plan")
    if not body.qty or not body.reason.strip():
        raise HTTPException(422, "Quantity and reason are required")
    await move_stock(body.item_id, body.warehouse_id, body.qty, "adjustment", body.reason, member)
    await audit(member, "adjust", "stock_movements", body.item_id, f"{body.qty} · {body.reason}")
    return {"ok": True}


# ---------- Reports & dashboard ----------
@api.get("/dashboard")
async def get_dashboard(member: dict = Depends(current_member)):
    return await reports.dashboard(member)


@api.get("/reports")
async def report_catalog(member: dict = Depends(current_member)):
    return reports.catalog_for(member)


@api.get("/reports/{rid}")
async def report(rid: str, request: Request, member: dict = Depends(current_member)):
    data = await reports.run_report(rid, member, dict(request.query_params))
    await audit(member, "view_report", "reports", rid, f"{data['row_count']} rows")
    return data


@api.post("/reports/{rid}/export-log")
async def export_log(rid: str, body: dict = Body(default={}), member: dict = Depends(current_member)):
    await audit(member, "export", "reports", rid, f"{body.get('format', 'csv')} · {body.get('rows', 0)} rows")
    return {"ok": True}


@api.get("/search")
async def search(q: str, member: dict = Depends(current_member)):
    out = []
    if len(q.strip()) < 2:
        return out
    rx = {"$regex": re.escape(q), "$options": "i"}
    for entity in ["leads", "accounts", "deals", "quotes", "invoices", "items", "projects", "tickets", "vendors", "employees"]:
        if not can_read(entity, member):
            continue
        scope = access(entity, member)
        flt = {"tenant_id": tenant(), **({"$and": [scope]} if scope else {}), "$or": [{f: rx} for f in ENTITIES[entity]["search"]]}
        for d in await db[entity].find(flt, {"_id": 0, "id": 1, "number": 1, "name": 1, "subject": 1, "account_name": 1, "status": 1}).limit(5).to_list(5):
            out.append({"entity": entity, "id": d["id"], "title": d.get("name") or d.get("subject") or d.get("number"),
                        "subtitle": " · ".join(x for x in [d.get("number"), d.get("account_name"), d.get("status")] if x)})
    return out


# ---------- Admin ----------
@api.get("/organization")
async def org_get(member: dict = Depends(current_member)):
    return await get_org()


PRINT_FLAGS = ("invoice_show_logo", "invoice_show_ship_to", "invoice_show_discount", "invoice_show_bank", "invoice_show_signatory")
ORG_FIELDS = {"name", "legal_name", "gstin", "pan", "state", "address", "city", "timezone", "currency", "fiscal_start", "books_locked_until",
              "discount_approval_threshold", "po_approval_threshold", "tan", "brand_color", "logo_url", "branches",
              "theme_primary", "theme_sidebar", "logo_file_id", "expense_limits", "bank_account_name", "bank_name", "bank_account_number", "bank_ifsc",
              "bank_branch", "upi_id", "signatory_name", "signatory_designation", "signature_file_id", "invoice_terms", *PRINT_FLAGS}


@api.patch("/organization")
async def org_patch(body: dict = Body(...), member: dict = Depends(require_role("admin"))):
    writable(member)
    changes = {k: v for k, v in body.items() if k in ORG_FIELDS}
    try:
        for k, hi in (("discount_approval_threshold", 100), ("po_approval_threshold", 1e12)):
            if k in changes:
                changes[k] = float(changes[k])
                if not 0 <= changes[k] <= hi:
                    raise ValueError
    except (TypeError, ValueError):
        raise HTTPException(422, "Approval thresholds must be valid non-negative numbers (discount ≤ 100%)")
    for k in PRINT_FLAGS:
        if k in changes:
            changes[k] = changes[k] not in (False, 0, "false", "False", "0", "", None, "no")
    if changes.get("bank_ifsc"):
        changes["bank_ifsc"] = str(changes["bank_ifsc"]).strip().upper()
        if not re.fullmatch(r"[A-Z]{4}0[A-Z0-9]{6}", changes["bank_ifsc"]):
            raise HTTPException(422, "IFSC format is invalid (e.g. HDFC0001234)")
    if changes.get("bank_account_number"):
        changes["bank_account_number"] = re.sub(r"\s", "", str(changes["bank_account_number"]))
        if not re.fullmatch(r"[0-9]{6,18}", changes["bank_account_number"]):
            raise HTTPException(422, "Bank account number must be 6-18 digits")
    if changes.get("signature_file_id") and not await db.files.find_one({"id": changes["signature_file_id"], "tenant_id": tenant(), "content_type": {"$regex": "^image/"}}):
        raise HTTPException(422, "Signature must be an uploaded image")
    for k in ("theme_primary", "theme_sidebar"):
        if changes.get(k) and not re.fullmatch(r"#[0-9A-Fa-f]{6}", changes[k]):
            raise HTTPException(422, "Colours must be 6-digit hex codes like #FACC15")
    if changes.get("logo_file_id") and not await db.files.find_one({"id": changes["logo_file_id"], "tenant_id": tenant(), "content_type": {"$regex": "^image/"}}):
        raise HTTPException(422, "Logo must be an uploaded image")
    await db.organizations.update_one({"tenant_id": tenant()}, {"$set": {**changes, "updated_at": now()}})
    await audit(member, "configure", "organizations", tenant(), ", ".join(changes))
    return await get_org()


@api.get("/users")
async def list_users(admin: dict = Depends(require_role("admin"))):
    people = await db.users.find({**IN_ENV, "tenant_id": tenant()}, {"_id": 0}).to_list(1000)
    org = await get_org()
    sub = org.get("subscription") or {}
    invites = await db.invites.find({"tenant_id": tenant(), "status": "pending"}, {"_id": 0}).to_list(500)
    return {"roles": [r for r in ROLES if RANK[r] <= RANK[admin["role"]] and (r != "hr" or "hr" in admin["plan_modules"])], "invites": invites,
            "seats": {"used": await seats_used(tenant()), "pending": len(invites), "limit": sub.get("max_users", 0), "plan": sub.get("plan_name", "")},
            "users": [{**p, "role": effective_role(p.get("role"))} for p in people]}


@api.get("/users/directory")
async def directory(member: dict = Depends(current_member)):
    return await db.users.find({**IN_ENV, "tenant_id": tenant(), "status": {"$ne": "revoked"}}, {"_id": 0, "user_id": 1, "name": 1, "role": 1}).to_list(1000)


class RoleIn(BaseModel):
    role: str


async def _admin_guard(user_id: str, keep_admin: bool):
    target = await db.users.find_one({"user_id": user_id, "tenant_id": tenant(), **IN_ENV}, {"_id": 0})
    if target is None:
        raise HTTPException(404, "Not found")
    if (effective_role(target.get("role")) == "admin" and not keep_admin
            and await db.users.count_documents({"role": "admin", "tenant_id": tenant(), "status": {"$ne": "revoked"}, **IN_ENV}) <= 1):
        raise HTTPException(409, "Keep at least one admin")
    return target


@api.patch("/users/{user_id}/role")
async def set_role(user_id: str, body: RoleIn, admin: dict = Depends(require_role("admin"))):
    writable(admin)
    if body.role not in ROLES or RANK[body.role] > RANK[admin["role"]]:
        raise HTTPException(403, "Not allowed")
    await _admin_guard(user_id, body.role == "admin")
    await db.users.update_one({"user_id": user_id, "tenant_id": tenant()}, {"$set": {"role": body.role}})
    await audit(admin, "set_role", "users", user_id, body.role)
    return {"user_id": user_id, "role": body.role}


@api.post("/users/{user_id}/{action}")
async def user_status(user_id: str, action: str, admin: dict = Depends(require_role("admin"))):
    if action not in {"revoke", "restore"}:
        raise HTTPException(404, "Unknown action")
    writable(admin)
    if user_id == admin["user_id"]:
        raise HTTPException(409, "You cannot revoke yourself")
    await _admin_guard(user_id, action == "restore")
    if action == "restore":
        org = await get_org()
        limit = (org.get("subscription") or {}).get("max_users", 0)
        if limit and await seats_used(tenant()) >= limit:
            raise HTTPException(409, "User limit for your plan is reached")
    await db.users.update_one({"user_id": user_id, "tenant_id": tenant()}, {"$set": {"status": "revoked" if action == "revoke" else "active"}})
    await audit(admin, action, "users", user_id)
    return {"ok": True}


from platform_api import router as platform_router  # noqa: E402
app.include_router(platform_router)
from billing import router as billing_router  # noqa: E402
app.include_router(billing_router)
app.include_router(workspace.router)
app.include_router(modules.router)
app.include_router(lifecycle.router)
app.include_router(digest.router)
app.include_router(sso_oidc.router)
app.include_router(sso_saml.router)
app.include_router(compliance.router)
app.include_router(gst_returns.router)
app.include_router(field_service.router)
app.include_router(idcards.router)
app.include_router(vendor_onboarding.router)
app.include_router(field_route.router)
app.include_router(vendor_portal.router)
app.include_router(einvoice.router)
app.include_router(facilities.router)
app.include_router(reception.router)
app.include_router(release_b.router)
app.include_router(api)
app.include_router(clerk_router)
app.add_middleware(CORSMiddleware, allow_credentials=False, allow_origins=os.environ.get("CORS_ORIGINS", "*").split(","),
                   allow_methods=["*"], allow_headers=["*"])
logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")


@app.on_event("startup")
async def startup():
    for old, new in RETIRED_ROLES.items():
        await db.users.update_many({"role": old}, {"$set": {"role": new}})
    app.state.index_task = asyncio.create_task(ensure_indexes())
    try:
        set_tenant(DEMO_TENANT)
        await seed()
        from seed_hr import seed_platform
        await seed_platform()
        from seed_work import seed_facilities, seed_field_vendor, seed_route_demo, seed_work
        await seed_work()
        await seed_field_vendor()
        await add_facilities_module()
        await seed_route_demo()
        await seed_facilities()
    except Exception as exc:
        log.exception("seed failed: %s", exc)
    try:
        await run_in_threadpool(storage.init_storage)
    except Exception as exc:
        log.error("storage init failed: %s", exc)


@app.on_event("shutdown")
async def shutdown():
    app.state.index_task.cancel()
    with suppress(asyncio.CancelledError):
        await app.state.index_task
    client.close()
