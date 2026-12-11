import hashlib
import re
import secrets
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, File, Response, UploadFile
from starlette.concurrency import run_in_threadpool

import storage
from core import audit, current_member, db, get_org, new_id, now, set_tenant, tenant
from facilities import FAC, IST, ist_now
from logic import ACTIONS, fail, get_doc, insert, save

router = APIRouter(prefix="/api")
DEFAULT = {"host_approval": "none", "photo_retention_days": 90, "pass_template": "badge", "pass_validity_hours": 8, "site_name": "", "reception_contact": "",
           "instructions": "Wear this pass visibly at all times. Return it to reception when you leave.", "permitted_areas": "Reception, meeting rooms",
           "kiosk_timeout_seconds": 90, "require_photo": True}
POLICIES = {"none", "walk_ins", "all"}
TEMPLATES = {"badge", "a4", "thermal"}
REG_FIELDS = ("visitor_name", "phone", "email", "company", "purpose", "vehicle_no")
OPEN = {"pending_approval", "approved"}


def _h(t: str) -> str:
    return hashlib.sha256((t or "").encode()).hexdigest()


async def settings():
    org = await get_org()
    s = {**DEFAULT, **(org.get("reception") or {})}
    s["site_name"] = s["site_name"] or org.get("name", "")
    return s


def _fac(m):
    if m["role"] not in FAC or "facilities" not in m["plan_modules"]:
        fail(403, "Only reception (admin / operations) can do this")


@router.get("/reception/settings")
async def get_settings(member: dict = Depends(current_member)):
    _fac(member)
    s = await settings()
    if not s.get("site_token"):
        s["site_token"] = secrets.token_urlsafe(18)
        await db.organizations.update_one({"tenant_id": tenant(), "reception.site_token": {"$exists": False}}, {"$set": {"reception.site_token": s["site_token"]}})
        s = await settings()
    return s


@router.put("/reception/settings")
async def put_settings(body: dict, member: dict = Depends(current_member)):
    _fac(member)
    if member["read_only"]:
        fail(403, "Your subscription has expired. The workspace is read-only until the plan is renewed.")
    s = await settings()
    if "host_approval" in body:
        if body["host_approval"] not in POLICIES:
            fail(422, "Host approval must be none, walk_ins or all")
        s["host_approval"] = body["host_approval"]
    if "pass_template" in body:
        if body["pass_template"] not in TEMPLATES:
            fail(422, "Template must be badge, a4 or thermal")
        s["pass_template"] = body["pass_template"]
    for k, lo, hi in (("photo_retention_days", 1, 3650), ("pass_validity_hours", 1, 24), ("kiosk_timeout_seconds", 30, 600)):
        if k in body:
            try:
                v = int(body[k])
            except (TypeError, ValueError):
                fail(422, f"{k.replace('_', ' ')} must be a number")
            if not lo <= v <= hi:
                fail(422, f"{k.replace('_', ' ')} must be between {lo} and {hi}")
            s[k] = v
    for k in ("site_name", "reception_contact", "instructions", "permitted_areas"):
        if k in body:
            s[k] = str(body[k] or "").strip()[:400]
    if "require_photo" in body:
        s["require_photo"] = bool(body["require_photo"])
    if body.get("rotate_site_token"):
        s["site_token"] = secrets.token_urlsafe(18)
    await db.organizations.update_one({"tenant_id": tenant()}, {"$set": {"reception": s}})
    await audit(member, "reception_settings", "organizations", tenant(), f"policy={s['host_approval']} retention={s['photo_retention_days']}")
    return s


async def _site(token: str):
    org = await db.organizations.find_one({"reception.site_token": token or "~"}, {"_id": 0, "tenant_id": 1})
    if not token or not org:
        fail(404, "This registration link is not valid. Please ask at reception.")
    set_tenant(org["tenant_id"])
    return await settings()


def _clean(body):
    data = {k: str(body.get(k) or "").strip()[:120] for k in REG_FIELDS}
    if len(data["visitor_name"]) < 2:
        fail(422, "Please enter your full name")
    if not re.fullmatch(r"[+0-9 ()-]{8,18}", data["phone"]):
        fail(422, "Please enter a valid phone number")
    if data["email"] and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", data["email"]):
        fail(422, "Email looks invalid")
    if len(data["purpose"]) < 2:
        fail(422, "Please tell us the purpose of your visit")
    return data


async def _notify_host(v, s):
    if not v.get("host_email"):
        return
    try:
        from emailer import _wrap, send_email
        need = v["status"] == "pending_approval"
        body = (f"<p><strong>{v['visitor_name']}</strong>{' from ' + v['company'] if v.get('company') else ''} has registered at reception to meet you "
                f"({v.get('purpose', '')}).</p><p>{'Please approve or reject the visit in Enterprise Connect.' if need else 'Reception will verify and check them in.'}</p>")
        await send_email(to=v["host_email"], subject=f"Visitor for you: {v['visitor_name']}", html=_wrap("Visitor at reception", body))
    except Exception:
        pass


async def _register(data, host_id, channel, actor, s, existing=None):
    if existing:
        v = existing
        upd = {**data, "channel": existing.get("channel") or channel, "registered_at": now(), "invite_hash": None}
        v = await save("visitors", v, actor, "self_register", upd)
    else:
        start = datetime.now(IST)
        status = "pending_approval" if s["host_approval"] == "all" or (s["host_approval"] == "walk_ins" and channel != "invite") else "approved"
        v = await insert("visitors", {**data, "host_id": host_id, "valid_from": start.strftime("%Y-%m-%dT%H:%M"), "channel": channel, "registered_at": now(),
                                      "valid_until": (start + timedelta(hours=s["pass_validity_hours"])).strftime("%Y-%m-%dT%H:%M")}, actor, status=status)
        if status == "approved":
            await db.visitors.update_one({"id": v["id"]}, {"$set": {"approved_by": "Site policy (no host approval needed)"}})
    reg = secrets.token_urlsafe(24)
    await db.visitors.update_one({"id": v["id"]}, {"$set": {"reg_hash": _h(reg), "reg_expires": (datetime.now(IST) + timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M")}})
    await _notify_host(v, s)
    return {"reference": v["number"], "status": v["status"], "reg_token": reg, "require_photo": s["require_photo"], "host_name": v.get("host_name", ""),
            "kiosk_timeout_seconds": s["kiosk_timeout_seconds"]}


def _actor(channel):
    return {"user_id": f"visitor-{channel}", "name": f"Visitor ({channel})", "role": "visitor", "email": ""}


@router.get("/public/reception/{token}")
async def site_info(token: str):
    s = await _site(token)
    org = await get_org()
    return {"site_name": s["site_name"], "logo_file_id": org.get("logo_file_id"), "require_photo": s["require_photo"], "kiosk_timeout_seconds": s["kiosk_timeout_seconds"]}


@router.get("/public/reception/{token}/hosts")
async def hosts(token: str, q: str = ""):
    await _site(token)
    if len(q.strip()) < 2:
        return []
    rx = {"$regex": re.escape(q.strip()), "$options": "i"}
    users = await db.users.find({"tenant_id": tenant(), "status": {"$ne": "revoked"}, "name": rx}, {"_id": 0, "user_id": 1, "name": 1, "email": 1}).to_list(8)
    deps = {e["email"].lower(): e.get("department_name", "") for e in await db.employees.find(
        {"tenant_id": tenant(), "email": {"$in": [u.get("email", "").lower() for u in users]}}, {"_id": 0, "email": 1, "department_name": 1}).to_list(8)}
    return [{"user_id": u["user_id"], "name": u.get("name", ""), "department": deps.get((u.get("email") or "").lower(), "")} for u in users]


@router.post("/public/reception/{token}/register", status_code=201)
async def public_register(token: str, body: dict):
    s = await _site(token)
    channel = "kiosk" if body.get("kiosk") else "qr"
    data = _clean(body)
    host = await db.users.find_one({"tenant_id": tenant(), "user_id": body.get("host_id") or "~", "status": {"$ne": "revoked"}}, {"_id": 1})
    if not host:
        fail(422, "Please choose the person you are visiting")
    return await _register(data, body["host_id"], channel, _actor(channel), s)


@router.get("/public/visitor-invite/{token}")
async def invite_get(token: str):
    v = await db.visitors.find_one({"invite_hash": _h(token)}, {"_id": 0})
    if not v or v["status"] not in OPEN or (v.get("invite_expires") or "") < ist_now():
        fail(404, "This invitation is not valid or has expired. Please ask your host for a new one.")
    set_tenant(v["tenant_id"])
    s = await settings()
    return {"site_name": s["site_name"], "host_name": v.get("host_name", ""), "valid_from": v["valid_from"], "require_photo": s["require_photo"],
            "details": {k: v.get(k, "") for k in REG_FIELDS}}


@router.post("/public/visitor-invite/{token}/register", status_code=201)
async def invite_register(token: str, body: dict):
    v = await db.visitors.find_one({"invite_hash": _h(token)}, {"_id": 0})
    if not v or v["status"] not in OPEN or (v.get("invite_expires") or "") < ist_now():
        fail(404, "This invitation is not valid or has expired. Please ask your host for a new one.")
    set_tenant(v["tenant_id"])
    s = await settings()
    return await _register(_clean(body), v["host_id"], "invite", _actor("invite"), s, existing=v)


async def _by_reg(reg):
    v = await db.visitors.find_one({"reg_hash": _h(reg)}, {"_id": 0})
    if not v or (v.get("reg_expires") or "") < ist_now():
        fail(404, "This registration session has ended. Please ask at reception.")
    set_tenant(v["tenant_id"])
    if v["status"] not in OPEN:
        fail(409, "Your visit has already been processed by reception")
    return v


async def _store_photo(v, data, ctype, actor, by):
    if ctype not in {"image/jpeg", "image/png", "image/webp"}:
        fail(422, "Photo must be a JPG, PNG or WebP image")
    if not data or len(data) > 5 * 1024 * 1024:
        fail(422, "Photo must be under 5 MB")
    try:
        res = await run_in_threadpool(storage.put_object, f"{storage.APP_NAME}/{tenant()}/visitor-photos/{new_id()}.jpg", data, ctype)
    except Exception:
        fail(502, "Photo storage is unavailable, please retry")
    fid = new_id()
    await db.files.insert_one({"id": fid, "tenant_id": tenant(), "storage_path": res["path"], "filename": f"{v['number']}-photo.jpg", "content_type": ctype, "size": len(data),
                               "uploaded_by": actor["user_id"], "purpose": "visitor_photo", "visitor_id": v["id"], "is_deleted": False, "created_at": now()})
    if v.get("photo_file_id"):
        await db.files.update_one({"id": v["photo_file_id"]}, {"$set": {"is_deleted": True, "deleted_at": now(), "deleted_reason": "retaken"}})
    retakes = int(v.get("photo_retakes") or 0) + (1 if v.get("photo_file_id") else 0)
    return await save("visitors", v, actor, "photo", {"photo_file_id": fid, "photo_by": by, "photo_at": now(), "photo_retakes": retakes, "photo_skipped_reason": None})


@router.post("/public/reception/photo/{reg}", status_code=201)
async def public_photo(reg: str, file: UploadFile = File(...)):
    v = await _by_reg(reg)
    v = await _store_photo(v, await file.read(), file.content_type, _actor(v.get("channel") or "qr"), "visitor")
    return {"ok": True, "photo_retakes": v.get("photo_retakes", 0)}


@router.post("/public/reception/photo/{reg}/skip")
async def public_skip(reg: str, body: dict):
    v = await _by_reg(reg)
    reason = (body.get("reason") or "").strip()[:200]
    if not reason:
        fail(422, "Please tell us why a photo can't be taken")
    await save("visitors", v, _actor(v.get("channel") or "qr"), "photo_skip", {"photo_skipped_reason": reason})
    return {"ok": True}


@router.post("/reception/visitors/{vid}/photo", status_code=201)
async def desk_photo(vid: str, file: UploadFile = File(...), member: dict = Depends(current_member)):
    _fac(member)
    v = await get_doc("visitors", vid)
    if v["status"] not in OPEN:
        fail(409, "Photos can only be taken before check-in")
    v = await _store_photo(v, await file.read(), file.content_type, member, "reception")
    return {"ok": True, "photo_retakes": v.get("photo_retakes", 0)}


@router.get("/reception/visitors/{vid}/photo")
async def photo(vid: str, member: dict = Depends(current_member)):
    v = await get_doc("visitors", vid)
    if member["role"] not in FAC and v["host_id"] != member["user_id"]:
        fail(403, "Visitor photos are restricted to reception and the host")
    f = await db.files.find_one({"id": v.get("photo_file_id") or "~", "tenant_id": tenant(), "is_deleted": False}, {"_id": 0})
    if not f:
        fail(404, "No photo on file (not taken or removed under the retention policy)")
    data, ctype = await run_in_threadpool(storage.get_object, f["storage_path"])
    await audit(member, "view_photo", "visitors", vid, "")
    return Response(content=data, media_type=ctype, headers={"Cache-Control": "private, no-store"})


async def verify_checkin(d, b, m):
    _fac(m)
    s = await settings()
    if d["status"] == "pending_approval":
        fail(409, "Waiting for the host to approve this visit")
    if d["status"] != "approved":
        fail(409, f"Cannot check in a visit that is {d['status'].replace('_', ' ')}")
    if d["valid_until"][:16] < ist_now():
        fail(409, "This visit's approved window has ended — register again")
    if not d.get("photo_file_id") and s["require_photo"]:
        if not (d.get("photo_skipped_reason") or b.get("no_photo_reason")) or not b.get("visual_id_check"):
            fail(422, "Take the visitor's photo, or record why it can't be taken and confirm you checked their ID visually")
    if d.get("photo_file_id") and not b.get("photo_matches"):
        fail(422, "Confirm the photo matches the person at the desk")
    last4 = str(b.get("id_last4") or "").strip()
    if last4 and len(last4) != 4:
        fail(422, "Record only the last 4 characters of the ID")
    hours = min(24, max(1, int(b.get("valid_hours") or s["pass_validity_hours"])))
    start = datetime.now(IST)
    d = await save("visitors", d, m, "verify_checkin", {
        "status": "checked_in", "checked_in_at": now(), "verified_by": m.get("name", ""), "verified_at": now(), "id_type": b.get("id_type") or d.get("id_type"),
        "id_last4": last4 or d.get("id_last4"), "photo_skipped_reason": d.get("photo_skipped_reason") or b.get("no_photo_reason"), "visual_id_check": bool(b.get("visual_id_check")),
        "qr_token": secrets.token_urlsafe(16), "permitted_areas": (b.get("permitted_areas") or s["permitted_areas"]).strip()[:200],
        "valid_until": (start + timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M"), "print_count": 0})
    seq = (await db.counters.find_one_and_update({"_id": f"{tenant()}:VP:{start.date()}"}, {"$inc": {"seq": 1}}, upsert=True, return_document=True))["seq"]
    d["pass_number"] = f"VP-{start.strftime('%y%m%d')}-{seq:04d}"
    await db.visitors.update_one({"id": d["id"]}, {"$set": {"pass_number": d["pass_number"]}})
    from release_b import visitor_arrived
    await visitor_arrived(d)
    return await get_doc("visitors", d["id"])


async def send_invite(d, b, m):
    if m["role"] not in FAC and d["host_id"] != m["user_id"]:
        fail(403, "Only the host or reception can invite this visitor")
    if d["status"] not in OPEN:
        fail(409, "Invites can only be sent before check-in")
    email = (b.get("email") or d.get("email") or "").strip().lower()
    tok = secrets.token_urlsafe(24)
    exp = max(d["valid_until"][:16], (datetime.now(IST) + timedelta(hours=24)).strftime("%Y-%m-%dT%H:%M"))
    d = await save("visitors", d, m, "send_invite", {"invite_hash": _h(tok), "invite_expires": exp, "email": email or d.get("email", "")})
    origin = (b.get("origin") or "").rstrip("/")
    url = f"{origin}/visit/invite/{tok}" if re.fullmatch(r"https://[A-Za-z0-9.-]+(:\d+)?", origin) else f"/visit/invite/{tok}"
    sent = False
    if email and b.get("send_email", True):
        try:
            from emailer import _wrap, send_email
            s = await settings()
            sent = bool(await send_email(to=email, subject=f"Your visit to {s['site_name']}", html=_wrap(
                f"Visit to {s['site_name']}", f"<p>Hello {d['visitor_name']},</p><p>{m.get('name', '')} has invited you on {d['valid_from'].replace('T', ' ')}. "
                f"Please complete your details and add a photo before you arrive to speed up reception.</p>", url, "Complete my visit details")))
        except Exception:
            sent = False
    return {**d, "invite_url": url, "invite_emailed": sent}


ACTIONS.update({("visitors", "verify_checkin"): verify_checkin, ("visitors", "send_invite"): send_invite})


async def pass_data(v):
    s = await settings()
    org = await get_org()
    emp = await db.employees.find_one({"tenant_id": tenant(), "email": {"$regex": f"^{re.escape(v.get('host_email') or '~')}$", "$options": "i"}}, {"_id": 0, "department_name": 1})
    return {"id": v["id"], "pass_number": v.get("pass_number"), "reference": v["number"], "visitor_name": v["visitor_name"], "company": v.get("company", ""),
            "host_name": v.get("host_name", ""), "host_department": (emp or {}).get("department_name", ""), "purpose": v.get("purpose", ""),
            "visit_date": (v.get("checked_in_at") or "")[:10], "checked_in_at": v.get("checked_in_at"), "valid_until": v["valid_until"], "permitted_areas": v.get("permitted_areas", ""),
            "qr_token": v.get("qr_token"), "has_photo": bool(v.get("photo_file_id")), "logo_file_id": org.get("logo_file_id"), "site_name": s["site_name"],
            "reception_contact": s["reception_contact"], "instructions": s["instructions"], "template": s["pass_template"], "status": v["status"],
            "print_count": v.get("print_count", 0), "print_log": v.get("print_log", [])}


@router.get("/reception/visitors/{vid}/pass")
async def get_pass(vid: str, member: dict = Depends(current_member)):
    _fac(member)
    v = await get_doc("visitors", vid)
    if not v.get("pass_number"):
        fail(409, "Check the visitor in to create the pass")
    return await pass_data(v)


@router.post("/reception/visitors/{vid}/print")
async def print_pass(vid: str, body: dict, member: dict = Depends(current_member)):
    _fac(member)
    v = await get_doc("visitors", vid)
    if v["status"] != "checked_in":
        fail(409, "Passes can only be printed for visitors who are checked in")
    tpl = body.get("template") or (await settings())["pass_template"]
    if tpl not in TEMPLATES:
        fail(422, "Unknown template")
    n = int(v.get("print_count") or 0)
    reason = (body.get("reason") or "").strip()[:200]
    if n and not reason:
        fail(422, "A reason is required to reprint a pass")
    entry = {"at": now(), "by": member.get("name", ""), "by_id": member["user_id"], "template": tpl, "kind": "reprint" if n else "print", "reason": reason}
    res = await db.visitors.update_one({"id": vid, "tenant_id": tenant(), "print_count": n},
                                       {"$push": {"print_log": entry}, "$inc": {"print_count": 1, "version": 1}})
    if not res.modified_count:
        fail(409, "Someone else just printed this pass — reload and give a reprint reason")
    await audit(member, entry["kind"], "visitors", vid, f"{tpl} {reason}")
    return {**(await pass_data(await get_doc("visitors", vid))), "template": tpl}


@router.get("/public/visitor-pass/{qr}")
async def verify_pass(qr: str):
    v = await db.visitors.find_one({"qr_token": qr or "~"}, {"_id": 0})
    if not v:
        fail(404, "Unknown visitor pass")
    set_tenant(v["tenant_id"])
    if v["status"] == "checked_in" and v["valid_until"][:16] < ist_now():
        await db.visitors.update_one({"id": v["id"], "status": "checked_in"}, {"$set": {"status": "expired", "expired_at": now(), "overstayed": True}})
        v["status"] = "expired"
    s = await settings()
    return {"valid": v["status"] == "checked_in", "status": v["status"], "pass_number": v.get("pass_number"), "visitor_name": v["visitor_name"], "company": v.get("company", ""),
            "host_name": v.get("host_name", ""), "valid_until": v["valid_until"], "permitted_areas": v.get("permitted_areas", ""), "site_name": s["site_name"]}


@router.get("/reception/queue")
async def queue(member: dict = Depends(current_member)):
    _fac(member)
    day = ist_now()[:10]
    rows = await db.visitors.find({"tenant_id": tenant(), "$or": [{"status": {"$in": ["pending_approval", "approved", "checked_in"]}}, {"checked_out_at": {"$gte": day}},
                                                                    {"expired_at": {"$gte": day}}]},
                                  {"_id": 0, "reg_hash": 0, "invite_hash": 0}).sort("created_at", -1).to_list(300)
    return {"items": rows, "now": ist_now()}


async def purge_photos():
    n = 0
    async for org in db.organizations.find({}, {"_id": 0, "tenant_id": 1, "reception": 1}):
        days = int((org.get("reception") or {}).get("photo_retention_days") or DEFAULT["photo_retention_days"])
        cutoff = (datetime.now(IST) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M")
        async for v in db.visitors.find({"tenant_id": org["tenant_id"], "photo_file_id": {"$nin": [None, ""]}, "status": {"$in": ["checked_out", "expired", "cancelled", "rejected"]},
                                         "valid_until": {"$lt": cutoff}}, {"_id": 0, "id": 1, "photo_file_id": 1}):
            await db.files.update_many({"tenant_id": org["tenant_id"], "visitor_id": v["id"], "purpose": "visitor_photo", "is_deleted": False},
                                       {"$set": {"is_deleted": True, "deleted_at": now(), "deleted_reason": f"retention {days} days"}})
            await db.visitors.update_one({"id": v["id"]}, {"$set": {"photo_file_id": None, "photo_purged_at": now()}})
            n += 1
    return n
