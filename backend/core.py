import os
import uuid
from datetime import datetime, timezone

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
TENANT = "tistl-demo"

# Role list is code. Highest first; keep `admin`.
ROLES = ["admin", "finance", "sales", "operations", "support", "member"]
DEFAULT_ROLE = "member"
RETIRED_ROLES = {}
RANK = {r: len(ROLES) - i for i, r in enumerate(ROLES)}
ENV = "live" if os.environ.get("CLERK_PUBLISHABLE_KEY", "").startswith("pk_live_") else "preview"
IN_ENV = {"env": {"$in": [ENV, None]}}

MODULE_ACCESS = {
    "crm": {"admin", "sales"},
    "finance": {"admin", "finance"},
    "inventory": {"admin", "operations", "finance"},
    "projects": {"admin", "operations", "finance", "member"},
    "support": {"admin", "support"},
    "admin": {"admin"},
}
SYSTEM = {"user_id": "system", "name": "System", "role": "admin"}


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


async def next_number(prefix: str) -> str:
    c = await db.counters.find_one_and_update(
        {"_id": f"{TENANT}:{prefix}"}, {"$inc": {"seq": 1}}, upsert=True, return_document=ReturnDocument.AFTER)
    return f"{prefix}-{c['seq']:05d}"


async def audit(member: dict, action: str, entity: str, record_id: str, detail: str = "", result: str = "success"):
    await db.audit_logs.insert_one({
        "id": new_id(), "tenant_id": TENANT, "actor_id": member["user_id"], "actor": member.get("name", ""),
        "action": action, "entity": entity, "record_id": record_id, "detail": detail, "result": result, "at": now()})


async def get_org() -> dict:
    return await db.organizations.find_one({"tenant_id": TENANT}, {"_id": 0}) or {}


def _clerk_user(user_id: str) -> dict:
    r = requests.get(f"https://api.clerk.com/v1/users/{user_id}", timeout=10,
                     headers={"Authorization": f"Bearer {os.environ['CLERK_SECRET_KEY']}", "User-Agent": "emergent-app"})
    r.raise_for_status()
    return r.json()


def _is_admin(cu: dict) -> bool:
    admins = {e.strip().lower() for e in os.environ.get("ADMIN_EMAIL", "").split(",") if e.strip()}
    return any(e["email_address"].lower() in admins and (e.get("verification") or {}).get("status") == "verified"
               for e in cu.get("email_addresses", []))


def _identity(cu: dict) -> tuple:
    emails = cu.get("email_addresses", [])
    primary = next((e["email_address"] for e in emails if e["id"] == cu.get("primary_email_address_id")), "")
    email = primary or (emails[0]["email_address"] if emails else "")
    name = " ".join(x for x in [cu.get("first_name"), cu.get("last_name")] if x) or email.split("@")[0]
    return email, name


async def current_member(user: dict = Depends(require_user)) -> dict:
    uid = user["user_id"]
    member = await db.users.find_one({"user_id": uid}, {"_id": 0})
    if member is None or not member.get("role"):
        cu = await run_in_threadpool(_clerk_user, uid)
        role = "admin" if _is_admin(cu) else DEFAULT_ROLE
        email, name = _identity(cu)
        await db.users.update_one({"user_id": uid, "role": {"$in": [None, ""]}}, {"$set": {"role": role}})
        try:
            member = await db.users.find_one_and_update(
                {"user_id": uid},
                {"$setOnInsert": {"user_id": uid, "role": role, "email": email, "name": name,
                                  "status": "active", "tenant_id": TENANT, "created_at": now()}},
                upsert=True, projection={"_id": 0}, return_document=ReturnDocument.AFTER)
        except DuplicateKeyError:
            member = await db.users.find_one({"user_id": uid}, {"_id": 0})
    if member.get("env") != ENV:
        await db.users.update_one({"user_id": uid}, {"$set": {"env": ENV}})
    if member.get("status") == "revoked":
        raise HTTPException(status_code=403, detail="Your access has been revoked")
    await db.users.update_one({"user_id": uid}, {"$set": {"last_login": now()}})
    return {**member, "env": ENV, "role": effective_role(member["role"])}


def require_role(*roles: str):
    async def check(member: dict = Depends(current_member)) -> dict:
        if member["role"] not in roles:
            raise HTTPException(status_code=403, detail="Not allowed")
        return member
    return check
