import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from html import escape

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from starlette.concurrency import run_in_threadpool

import storage
from core import audit, current_member, db, get_org, new_id, now, set_tenant, tenant
from logic import fail, get_doc, request_approval, save
from vendor_onboarding import BANK_KEYS, DOC_TYPES, PROCURE, checklist, prepare_vendor

router = APIRouter(prefix="/api")
LINK_DAYS = 14
FIELDS = ["legal_name", "vendor_type", "category", "contact_person", "email", "phone", "website", "address_line1", "address_line2", "city", "state", "pincode",
          "country", "gst_registration", "gstin", "pan", "msme_number", "msme_type", "bank_account_name", "bank_account_number", "bank_ifsc", "bank_name"]
PORTAL_EXT = {"pdf", "png", "jpg", "jpeg"}
OPEN = {"onboarding", "rejected"}


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


@router.post("/vendors/{vid}/onboarding-link", status_code=201)
async def create_link(vid: str, request: Request, body: dict | None = None, member: dict = Depends(current_member)):
    body = body or {}
    if member["role"] not in PROCURE or "inventory" not in member["plan_modules"] or member["read_only"]:
        fail(403, "Only admin, operations or finance can send onboarding links")
    v = await get_doc("vendors", vid)
    if v["status"] not in OPEN:
        fail(409, "Links can only be sent while the vendor is being onboarded")
    email = (body.get("email") or v.get("email") or "").strip().lower()
    token = (body.get("token") or "").strip()
    reuse = token and await db.vendor_links.find_one({"tenant_id": tenant(), "vendor_id": vid, "status": "active", "token_hash": _hash(token),
                                                       "expires_at": {"$gt": datetime.now(timezone.utc).isoformat()}}, {"_id": 0})
    if reuse:
        exp = reuse["expires_at"]
    else:
        token = secrets.token_urlsafe(32)
        exp = (datetime.now(timezone.utc) + timedelta(days=LINK_DAYS)).isoformat()
        await db.vendor_links.update_many({"tenant_id": tenant(), "vendor_id": vid, "status": "active"}, {"$set": {"status": "replaced"}})
        await db.vendor_links.insert_one({"id": new_id(), "tenant_id": tenant(), "vendor_id": vid, "token_hash": _hash(token), "status": "active", "expires_at": exp,
                                          "created_by": member["user_id"], "created_at": now(), "email": email})
    from billing import app_url
    url = f"{app_url(request)}/vendor-onboarding/{token}"
    sent = None
    if body.get("send_email"):
        if "@" not in email:
            fail(422, "Add the vendor's email address first")
        from emailer import _wrap, send_email
        org = await get_org()
        html = _wrap(f"{escape(org.get('name', ''))} vendor registration",
                     f"<p>Hello {escape(v.get('contact_person') or v['name'])},</p><p>{escape(org.get('name', ''))} has invited <strong>{escape(v['name'])}</strong> to complete "
                     f"vendor registration. Please fill in your company, GST and payment details and upload the requested documents.</p>"
                     f"<p>The link is private to your company and works for {LINK_DAYS} days.</p>", url, "Complete registration")
        sent = await send_email(to=email, subject=f"Vendor registration for {org.get('name', '')}", html=html)
    await audit(member, "onboarding_link", "vendors", vid, f"emailed {email}" if body.get("send_email") else "link created")
    return {"url": url, "expires_at": exp, "emailed": bool(sent), "email": email, "reused": bool(reuse)}


@router.get("/vendors/{vid}/onboarding-link")
async def link_status(vid: str, member: dict = Depends(current_member)):
    if member["role"] not in PROCURE:
        fail(403, "Not allowed")
    await get_doc("vendors", vid)
    ln = await db.vendor_links.find_one({"tenant_id": tenant(), "vendor_id": vid, "status": "active", "expires_at": {"$gt": datetime.now(timezone.utc).isoformat()}},
                                        {"_id": 0, "expires_at": 1, "created_at": 1, "email": 1})
    return {"active": bool(ln), **(ln or {})}


async def _link(token: str, view=False):
    ln = await db.vendor_links.find_one({"token_hash": _hash(token or "")}, {"_id": 0})
    if not ln or ln["status"] not in ({"active", "used"} if view else {"active"}):
        fail(404, "This registration link is not valid. Ask the company for a new one.")
    if ln["expires_at"] < datetime.now(timezone.utc).isoformat():
        fail(410, "This registration link has expired. Ask the company for a new one.")
    set_tenant(ln["tenant_id"])
    v = await db.vendors.find_one({"tenant_id": ln["tenant_id"], "id": ln["vendor_id"]}, {"_id": 0})
    if not v:
        fail(404, "This registration link is not valid.")
    return ln, v


def _actor(v):
    return {"user_id": f"vendor:{v['id']}", "name": f"{v['name']} (vendor portal)", "role": "vendor", "email": v.get("email", "")}


async def _view(v):
    org = await get_org()
    docs = await db.vendor_documents.find({"tenant_id": tenant(), "vendor_id": v["id"], "status": "active"}, {"_id": 0, "id": 1, "doc_type": 1, "filename": 1, "created_at": 1}).to_list(100)
    data = {k: v.get(k, "") for k in FIELDS}
    if data.get("bank_account_number"):
        data["bank_account_number"] = "•" * max(0, len(data["bank_account_number"]) - 4) + data["bank_account_number"][-4:]
    return {"company": org.get("name", ""), "vendor_name": v["name"], "status": v["status"], "editable": v["status"] in OPEN, "details": data,
            "documents": docs, "checklist": await checklist(v), "doc_types": sorted(DOC_TYPES)}


@router.get("/public/vendor-onboarding/{token}")
async def portal_get(token: str):
    _, v = await _link(token, view=True)
    return await _view(v)


@router.put("/public/vendor-onboarding/{token}")
async def portal_save(token: str, body: dict):
    _, v = await _link(token)
    if v["status"] not in OPEN:
        fail(409, "Your registration has been submitted and can no longer be edited")
    changes = {k: str(body[k]).strip()[:200] for k in FIELDS if k in body and body[k] is not None}
    if "•" in changes.get("bank_account_number", ""):
        changes.pop("bank_account_number")
    merged = {**v, **changes}
    await prepare_vendor("vendors", merged, {"user_id": "vendor-portal", "role": "vendor"}, False)
    merged["status"] = v["status"]
    upd = {k: merged.get(k) for k in [*FIELDS, "payment_terms_days"] if k in merged}
    upd.update(portal_updated_at=now(), bank_change_pending=v.get("bank_change_pending", False))
    await db.vendors.update_one({"id": v["id"], "tenant_id": tenant()}, {"$set": upd, "$inc": {"version": 1}})
    await audit(_actor(v), "portal_update", "vendors", v["id"], ", ".join(sorted(changes)))
    return await _view({**v, **upd})


@router.post("/public/vendor-onboarding/{token}/documents", status_code=201)
async def portal_upload(token: str, doc_type: str = Form(...), file: UploadFile = File(...)):
    _, v = await _link(token)
    if v["status"] not in OPEN:
        fail(409, "Your registration has been submitted and can no longer be edited")
    if doc_type not in DOC_TYPES:
        fail(422, "Unknown document type")
    ext = (file.filename or "").rsplit(".", 1)[-1].lower() if "." in (file.filename or "") else ""
    if ext not in PORTAL_EXT:
        fail(422, "Upload PDF, JPG or PNG files")
    data = await file.read()
    if not data or len(data) > 10 * 1024 * 1024:
        fail(422, "File must be between 1 byte and 10 MB")
    if await db.vendor_documents.count_documents({"tenant_id": tenant(), "vendor_id": v["id"]}) >= 40:
        fail(429, "Too many documents uploaded; contact the company")
    ctype = file.content_type if file.content_type in {"application/pdf", "image/png", "image/jpeg"} else "application/octet-stream"
    try:
        res = await run_in_threadpool(storage.put_object, f"{storage.APP_NAME}/{tenant()}/{new_id()}.{ext}", data, ctype)
    except Exception:
        fail(502, "File storage is unavailable, please retry")
    actor = _actor(v)
    fid = new_id()
    await db.files.insert_one({"id": fid, "tenant_id": tenant(), "storage_path": res["path"], "filename": file.filename, "content_type": ctype, "size": len(data),
                               "uploaded_by": actor["user_id"], "is_deleted": False, "created_at": now()})
    doc = {"id": new_id(), "tenant_id": tenant(), "vendor_id": v["id"], "vendor_name": v["name"], "doc_type": doc_type, "file_id": fid, "filename": file.filename,
           "title": doc_type.replace("_", " ").title(), "status": "active", "source": "vendor portal", "version": 1, "created_at": now(), "updated_at": now(),
           "created_by": actor["user_id"], "created_by_name": actor["name"]}
    await db.vendor_documents.insert_one(doc)
    await audit(actor, "portal_upload", "vendors", v["id"], doc_type)
    return await _view(v)


@router.post("/public/vendor-onboarding/{token}/submit")
async def portal_submit(token: str):
    ln, v = await _link(token)
    if v["status"] not in OPEN:
        fail(409, "Already submitted")
    c = await checklist(v)
    if not c["ready"]:
        fail(422, "Please complete: " + "; ".join(i["label"] for i in c["items"] if not i["done"] and not i.get("optional")))
    actor = _actor(v)
    v = await save("vendors", v, actor, "portal_submit", {"status": "pending_approval", "submitted_at": now(), "submitted_via": "vendor portal"})
    await request_approval("vendors", v, actor, f"Vendor onboarding (self-registered): {v['name']}", 0, "Submitted by the vendor through the registration link", "finance")
    await db.vendor_links.update_one({"id": ln["id"]}, {"$set": {"status": "used", "used_at": now()}})
    return await _view(v)


__all__ = ["BANK_KEYS"]
