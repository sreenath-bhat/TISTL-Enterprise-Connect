import os
import uuid
from contextvars import ContextVar
from datetime import date, datetime, timezone

import requests
from fastapi import Depends, HTTPException
from motor.motor_asyncio import AsyncIOMotorClient
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError
from starlette.concurrency import run_in_threadpool

try:
    from backend.clerk_auth import require_user
except ModuleNotFoundError:
    from clerk_auth import require_user

client = AsyncIOMotorClient(os.environ["MONGO_URL"])
db = client[os.environ["DB_NAME"]]
DEMO_TENANT = "tistl-demo"
_tenant = ContextVar("tenant", default=DEMO_TENANT)

# Role list is code. Highest first; keep `admin`.
ROLES = ["admin", "hr", "finance", "sales", "operations", "support", "member"]
DEFAULT_ROLE = "member"
RETIRED_ROLES = {}
RANK = {r: len(ROLES) - i for i, r in enumerate(ROLES)}
ENV = "live" if os.environ.get("CLERK_PUBLISHABLE_KEY", "").startswith("pk_live_") else "preview"
IN_ENV = {"env": {"$in": [ENV, None]}}
ALL_MODULES = ["crm", "finance", "inventory", "projects", "support", "hr", "facilities"]

MODULE_ACCESS = {
    "crm": {"admin", "sales"},
    "finance": {"admin", "finance"},
    "inventory": {"admin", "operations", "finance"},
    "projects": {"admin", "operations", "finance", "member"},
    "support": {"admin", "support"},
    "hr": {"admin", "hr"},
    "facilities": {"admin", "operations"},
    "admin": {"admin"},
    "work": set(ROLES),
}
SYSTEM = {"user_id": "system", "name": "System", "role": "admin", "email": "", "plan_modules": [*ALL_MODULES, "work"]}


def tenant() -> str:
    return _tenant.get()


def set_tenant(t: str):
    _tenant.set(t)


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def new_id() -> str:
    return str(uuid.uuid4())


def r2(x) -> float:
    return round(float(x or 0) + 1e-9, 2)


def effective_role(role) -> str:
    role = RETIRED_ROLES.get(role, role)
    return role if role in ROLES else DEFAULT_ROLE


def has_module(member: dict, module: str) -> bool:
    return member["role"] in MODULE_ACCESS[module] and (module == "admin" or module in member.get("plan_modules", []))


async def next_number(prefix: str) -> str:
    c = await db.counters.find_one_and_update(
        {"_id": f"{tenant()}:{prefix}"}, {"$inc": {"seq": 1}}, upsert=True, return_document=ReturnDocument.AFTER)
    return f"{prefix}-{c['seq']:05d}"


async def audit(member: dict, action: str, entity: str, record_id: str, detail: str = "", result: str = "success"):
    await db.audit_logs.insert_one({
        "id": new_id(), "tenant_id": tenant(), "actor_id": member["user_id"], "actor": member.get("name", ""),
        "action": action, "entity": entity, "record_id": record_id, "detail": detail, "result": result, "at": now()})


async def get_org() -> dict:
    return await db.organizations.find_one({"tenant_id": tenant()}, {"_id": 0}) or {}


def _clerk_user(user_id: str) -> dict:
    r = requests.get(f"https://api.clerk.com/v1/users/{user_id}", timeout=10,
                     headers={"Authorization": f"Bearer {os.environ['CLERK_SECRET_KEY']}", "User-Agent": "emergent-app"})
    r.raise_for_status()
    return r.json()


def _verified_emails(cu: dict) -> set:
    return {e["email_address"].lower() for e in cu.get("email_addresses", []) if (e.get("verification") or {}).get("status") == "verified"}


def _env_set(key: str) -> set:
    return {e.strip().lower() for e in os.environ.get(key, "").split(",") if e.strip()}


def _identity(cu: dict) -> tuple:
    emails = cu.get("email_addresses", [])
    primary = next((e["email_address"] for e in emails if e["id"] == cu.get("primary_email_address_id")), "")
    email = (primary or (emails[0]["email_address"] if emails else "")).lower()
    name = " ".join(x for x in [cu.get("first_name"), cu.get("last_name")] if x) or email.split("@")[0]
    return email, name


async def seats_used(tid: str) -> int:
    return await db.users.count_documents({"tenant_id": tid, "status": {"$ne": "revoked"}, **IN_ENV})


async def _accept_invite(uid: str, emails: set):
    inv = await db.invites.find_one({"email": {"$in": list(emails)}, "status": "pending"}, {"_id": 0})
    if not inv:
        return None
    org = await db.organizations.find_one({"tenant_id": inv["tenant_id"]}, {"_id": 0}) or {}
    limit = (org.get("subscription") or {}).get("max_users", 0)
    if limit and await seats_used(inv["tenant_id"]) >= limit:
        raise HTTPException(403, "Your organisation has reached its user limit. Ask your administrator to upgrade the plan.")
    claimed = await db.invites.find_one_and_update({"id": inv["id"], "status": "pending"}, {"$set": {"status": "accepted", "accepted_at": now(), "user_id": uid}})
    return inv if claimed else None


async def current_member(user: dict = Depends(require_user)) -> dict:
    uid = user["user_id"]
    member = await db.users.find_one({"user_id": uid}, {"_id": 0})
    if member is None or not member.get("role") or not member.get("tenant_id"):
        cu = await run_in_threadpool(_clerk_user, uid)
        verified = _verified_emails(cu)
        email, name = _identity(cu)
        inv = await _accept_invite(uid, verified)
        is_super = bool(verified & _env_set("SUPER_ADMIN_EMAIL"))
        if inv:
            tid, role = inv["tenant_id"], inv["role"]
        elif verified & _env_set("ADMIN_EMAIL") or is_super:
            tid, role = DEMO_TENANT, "admin"
        else:
            tid, role = (member or {}).get("tenant_id"), (member or {}).get("role") or DEFAULT_ROLE
            if not tid:
                from workspace import sso_provision
                jit = await sso_provision(uid, verified, cu)
                if jit:
                    org = await db.organizations.find_one({"tenant_id": jit[0]}, {"_id": 0}) or {}
                    limit = (org.get("subscription") or {}).get("max_users", 0)
                    if limit and await seats_used(jit[0]) >= limit:
                        raise HTTPException(403, "Your organisation has reached its user limit. Ask your administrator to upgrade the plan.")
                    tid, role = jit
        fields = {"role": role, "tenant_id": tid, "email": email, "name": (member or {}).get("name") or name, "is_super": is_super}
        try:
            member = await db.users.find_one_and_update(
                {"user_id": uid}, {"$set": fields, "$setOnInsert": {"user_id": uid, "status": "active", "created_at": now()}},
                upsert=True, projection={"_id": 0}, return_document=ReturnDocument.AFTER)
        except DuplicateKeyError:
            member = await db.users.find_one({"user_id": uid}, {"_id": 0})
    if "is_super" not in member:
        cu = await run_in_threadpool(_clerk_user, uid)
        member["is_super"] = bool(_verified_emails(cu) & _env_set("SUPER_ADMIN_EMAIL"))
        await db.users.update_one({"user_id": uid}, {"$set": {"is_super": member["is_super"]}})
    if member.get("env") != ENV:
        await db.users.update_one({"user_id": uid}, {"$set": {"env": ENV}})
    if member.get("status") == "revoked":
        raise HTTPException(status_code=403, detail="Your access has been revoked")
    if not member.get("tenant_id"):
        raise HTTPException(status_code=403, detail="NO_TENANT: You are not part of any organisation yet. Ask your administrator to invite this email.")
    set_tenant(member["tenant_id"])
    org = await get_org()
    sub = org.get("subscription") or {}
    if org.get("status") == "suspended" and not member.get("is_super"):
        raise HTTPException(status_code=403, detail="Your organisation's account is suspended. Contact the platform administrator.")
    expired = bool(sub.get("expiry_date")) and sub["expiry_date"] < date.today().isoformat()
    await db.users.update_one({"user_id": uid}, {"$set": {"last_login": now()}})
    return {**member, "env": ENV, "role": effective_role(member["role"]), "plan_modules": [*sub.get("modules", ALL_MODULES), "work"],
            "read_only": expired, "is_super": bool(member.get("is_super"))}


def require_role(*roles: str):
    async def check(member: dict = Depends(current_member)) -> dict:
        if member["role"] not in roles:
            raise HTTPException(status_code=403, detail="Not allowed")
        return member
    return check


async def require_super(member: dict = Depends(current_member)) -> dict:
    if not member.get("is_super"):
        raise HTTPException(status_code=403, detail="Platform super admin only")
    return member
