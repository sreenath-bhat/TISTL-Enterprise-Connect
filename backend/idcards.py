import re
import secrets
from datetime import date, timedelta

from fastapi import APIRouter, Depends

from core import audit, current_member, db, get_org, now, tenant, today
from hr import HR_ADMIN, SELF
from logic import ACTIONS, ENTITIES, fail, get_doc, insert, save

router = APIRouter(prefix="/api")
CARD_FIELDS = ["designation", "department_name", "number", "blood_group", "phone", "emergency_contact", "valid_until", "date_of_joining"]
DEFAULT = {"orientation": "portrait", "text_color": "#0B1220", "accent_color": "#FACC15", "fields": ["designation", "department_name", "number", "blood_group", "valid_until"],
           "validity_years": 3, "back_text": "This card is the property of the company. If found, please return it to the address below.",
           "template_file_id": None, "back_file_id": None, "show_logo": True, "photo_shape": "rounded", "wallet_enabled": True}
HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")

ENTITIES["id_cards"] = dict(module="hr", prefix="IDC", search=["employee_name", "employee_number", "number", "designation"], roles=(HR_ADMIN | SELF, HR_ADMIN),
                            own=SELF, own_field="employee_email", own_value="email", status="active", readonly=True)


async def card_settings():
    return {**DEFAULT, **((await get_org()).get("id_card") or {})}


def _snap(emp: dict) -> dict:
    return {"employee_id": emp["id"], "employee_name": emp["name"], "employee_email": emp["email"], "employee_number": emp.get("number", ""),
            "designation": emp.get("designation", ""), "department_name": emp.get("department_name", ""), "blood_group": emp.get("blood_group", ""),
            "phone": emp.get("phone", ""), "emergency_contact": emp.get("emergency_contact", ""), "photo_file_id": emp.get("photo_file_id"),
            "date_of_joining": emp.get("date_of_joining", "")}


async def issue_card(emp: dict, member: dict, reason: str = "onboarding") -> dict:
    s = await card_settings()
    await db.id_cards.update_many({"tenant_id": tenant(), "employee_id": emp["id"], "status": "active"}, {"$set": {"status": "replaced", "replaced_at": now()}})
    snap = _snap(emp)
    card = await insert("id_cards", {**snap, "issued_on": today(), "valid_until": (date.today() + timedelta(days=365 * int(s["validity_years"]))).isoformat(),
                                     "token": secrets.token_urlsafe(18), "issue_reason": reason, "print_count": 0}, member)
    fixed = {k: snap[k] for k in ("employee_name", "employee_email", "employee_number")}
    await db.id_cards.update_one({"id": card["id"]}, {"$set": fixed})
    card.update(fixed)
    await db.employees.update_one({"id": emp["id"]}, {"$set": {"id_card_id": card["id"], "id_card_number": card["number"]}})
    return card


async def revoke(d, b, m):
    if d["status"] != "active":
        fail(409, "Only active cards can be revoked")
    if not (b.get("reason") or "").strip():
        fail(422, "Reason is required")
    return await save("id_cards", d, m, "revoke", {"status": "revoked", "revoked_on": today(), "revoke_reason": b["reason"].strip()})


async def printed(d, b, m):
    if d["status"] != "active":
        fail(409, "Only active cards can be printed")
    return await save("id_cards", d, m, "printed", {"print_count": int(d.get("print_count") or 0) + 1, "printed_at": now(), "printed_by": m.get("name", "")})


ACTIONS.update({("id_cards", "revoke"): revoke, ("id_cards", "printed"): printed})


def _hr(member):
    if "hr" not in member["plan_modules"] or member["role"] not in HR_ADMIN:
        fail(403, "Only HR can manage ID cards")
    if member["read_only"]:
        fail(403, "Your subscription has expired. The workspace is read-only until the plan is renewed.")


@router.get("/hr/id-card/settings")
async def get_settings(member: dict = Depends(current_member)):
    org = await get_org()
    return {**await card_settings(), "company": org.get("name", ""), "address": org.get("address", ""), "logo_file_id": org.get("logo_file_id"),
            "available_fields": CARD_FIELDS}


@router.put("/hr/id-card/settings")
async def put_settings(body: dict, member: dict = Depends(current_member)):
    _hr(member)
    s = await card_settings()
    for k in ("template_file_id", "back_file_id"):
        if k in body:
            fid = body[k] or None
            if fid:
                f = await db.files.find_one({"id": fid, "tenant_id": tenant(), "is_deleted": False}, {"_id": 0, "content_type": 1})
                if not f or not str(f.get("content_type", "")).startswith("image/"):
                    fail(422, "Card designs must be PNG or JPG images")
            s[k] = fid
    if "orientation" in body:
        if body["orientation"] not in {"portrait", "landscape"}:
            fail(422, "Orientation must be portrait or landscape")
        s["orientation"] = body["orientation"]
    for k in ("text_color", "accent_color"):
        if k in body:
            if not HEX.match(body[k] or ""):
                fail(422, "Colours must be 6-digit hex codes like #0B1220")
            s[k] = body[k]
    if "fields" in body:
        s["fields"] = [f for f in body["fields"] if f in CARD_FIELDS]
    if "validity_years" in body:
        v = int(body["validity_years"] or 0)
        if not 1 <= v <= 10:
            fail(422, "Validity must be 1 to 10 years")
        s["validity_years"] = v
    if "photo_shape" in body:
        s["photo_shape"] = "circle" if body["photo_shape"] == "circle" else "rounded"
    if "show_logo" in body:
        s["show_logo"] = bool(body["show_logo"])
    if "wallet_enabled" in body:
        s["wallet_enabled"] = bool(body["wallet_enabled"])
    if "back_text" in body:
        s["back_text"] = str(body["back_text"] or "")[:300]
    await db.organizations.update_one({"tenant_id": tenant()}, {"$set": {"id_card": s}})
    await audit(member, "id_card_design", "organizations", tenant(), s["orientation"])
    return await get_settings(member)


@router.post("/hr/employees/{eid}/id-card", status_code=201)
async def reissue(eid: str, member: dict = Depends(current_member)):
    _hr(member)
    emp = await get_doc("employees", eid)
    if emp.get("status") not in {None, "active"}:
        fail(409, "Cards can only be issued to active employees")
    return await issue_card(emp, member, "reissue")


@router.post("/hr/id-cards/issue-missing")
async def issue_missing(member: dict = Depends(current_member)):
    _hr(member)
    have = set(await db.id_cards.distinct("employee_id", {"tenant_id": tenant(), "status": "active"}))
    n = 0
    for emp in await db.employees.find({"tenant_id": tenant(), "status": "active"}, {"_id": 0}).to_list(5000):
        if emp["id"] not in have:
            await issue_card(emp, member, "bulk issue")
            n += 1
    return {"issued": n}


@router.put("/hr/employees/{eid}/photo")
async def set_photo(eid: str, body: dict, member: dict = Depends(current_member)):
    if "hr" not in member["plan_modules"] or member["read_only"]:
        fail(403, "Not allowed")
    emp = await get_doc("employees", eid)
    if member["role"] not in HR_ADMIN and emp["email"] != (member.get("email") or "").lower():
        fail(403, "You can only change your own photo")
    f = await db.files.find_one({"id": body.get("file_id"), "tenant_id": tenant(), "uploaded_by": member["user_id"], "is_deleted": False}, {"_id": 0, "content_type": 1})
    if not f or not str(f.get("content_type", "")).startswith("image/"):
        fail(422, "Upload a JPG or PNG photo first")
    await db.employees.update_one({"id": eid}, {"$set": {"photo_file_id": body["file_id"]}, "$inc": {"version": 1}})
    await db.id_cards.update_many({"tenant_id": tenant(), "employee_id": eid, "status": "active"}, {"$set": {"photo_file_id": body["file_id"]}})
    await audit(member, "photo", "employees", eid, emp.get("number", ""))
    return {"photo_file_id": body["file_id"]}


@router.get("/hr/my-id-card")
async def my_card(member: dict = Depends(current_member)):
    s = await card_settings()
    if not s["wallet_enabled"]:
        fail(403, "Phone ID cards are switched off by HR")
    c = await db.id_cards.find_one({"tenant_id": tenant(), "employee_email": (member.get("email") or "").lower(), "status": "active"}, {"_id": 0})
    if not c:
        fail(404, "You don't have an active ID card yet — ask HR to issue one")
    return {"card": c, "settings": await get_settings(member)}


@router.get("/public/id-cards/{token}")
async def verify(token: str):
    c = await db.id_cards.find_one({"token": token}, {"_id": 0})
    if not c:
        fail(404, "This ID card is not recognised")
    org = await db.organizations.find_one({"tenant_id": c["tenant_id"]}, {"_id": 0, "name": 1})
    valid = c["status"] == "active" and c["valid_until"] >= today()
    return {"valid": valid, "status": "expired" if c["status"] == "active" and not valid else c["status"], "name": c["employee_name"],
            "designation": c.get("designation", ""), "employee_number": c.get("employee_number", ""), "company": (org or {}).get("name", ""),
            "card_number": c["number"], "valid_until": c["valid_until"]}
