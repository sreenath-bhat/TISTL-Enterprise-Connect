import re

from fastapi import APIRouter, Depends

from core import current_member, db, get_org, now, tenant
from gst_returns import GSTIN_RE, STATE_CODES
from logic import ACTIONS, ENTITIES, access, fail, get_doc, request_approval, save

router = APIRouter(prefix="/api")
PROCURE = {"admin", "operations", "finance"}
APPROVE = {"admin", "finance"}
PAN_RE = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]$")
IFSC_RE = re.compile(r"^[A-Z]{4}0[A-Z0-9]{6}$")
BANK_KEYS = ("bank_account_name", "bank_account_number", "bank_ifsc")
DOC_TYPES = {"gst_certificate", "pan_card", "cancelled_cheque", "msme_certificate", "incorporation_certificate", "agreement", "nda", "bank_letter", "other"}

ENTITIES["vendors"].update(status="onboarding", editable={"onboarding", "rejected", "active"}, search=["name", "gstin", "number", "city", "contact_person", "pan"],
                           prefix="VEN")
ENTITIES["vendor_documents"] = dict(module="inventory", required=["vendor_id", "doc_type", "file_id"], search=["vendor_name", "doc_type", "title"],
                                    roles=(PROCURE, PROCURE), status="active")


def _required_docs(v: dict) -> list:
    req = ["pan_card", "cancelled_cheque"]
    if v.get("gst_registration", "registered") != "unregistered":
        req.insert(0, "gst_certificate")
    if v.get("msme_number"):
        req.append("msme_certificate")
    return req


async def prepare_vendor(entity, doc, member, creating):
    if entity in {"purchase_orders", "bills"} and creating and doc.get("vendor_id"):
        v = await get_doc("vendors", doc["vendor_id"])
        if v.get("status") != "active":
            fail(409, f"Vendor {v['name']} is not approved yet ({v.get('status', '').replace('_', ' ')}). Finish onboarding first.")
    if entity == "vendor_documents":
        if doc["doc_type"] not in DOC_TYPES:
            fail(422, "Unknown document type")
        doc["vendor_name"] = (await get_doc("vendors", doc["vendor_id"]))["name"]
        if creating:
            f = await db.files.find_one({"id": doc["file_id"], "tenant_id": tenant(), "uploaded_by": member["user_id"], "is_deleted": False}, {"_id": 0, "id": 1})
            if not f and member["user_id"] != "system":
                fail(403, "You can only attach files you uploaded")
    if entity != "vendors":
        return
    for k in ("gstin", "pan", "bank_ifsc"):
        doc[k] = (doc.get(k) or "").strip().upper()
    doc["email"] = (doc.get("email") or "").strip().lower()
    reg = doc.setdefault("gst_registration", "registered" if doc["gstin"] else "unregistered")
    if reg not in {"registered", "composition", "unregistered"}:
        fail(422, "GST registration must be registered, composition or unregistered")
    if doc["gstin"]:
        if not GSTIN_RE.match(doc["gstin"]):
            fail(422, "GSTIN format is invalid (15 characters, e.g. 29ABCDE1234F1Z5)")
        code = STATE_CODES.get(doc.get("state") or "")
        if doc.get("state") and code and code != doc["gstin"][:2]:
            fail(422, f"GSTIN starts with {doc['gstin'][:2]} but {doc['state']} is state code {code}")
        if doc["pan"] and doc["pan"] != doc["gstin"][2:12]:
            fail(422, "PAN does not match the PAN inside the GSTIN")
        doc["pan"] = doc["pan"] or doc["gstin"][2:12]
    elif reg != "unregistered" and member["user_id"] != "system":
        fail(422, "GSTIN is required for GST-registered vendors")
    if doc["pan"] and not PAN_RE.match(doc["pan"]):
        fail(422, "PAN format is invalid (e.g. ABCDE1234F)")
    if doc["bank_ifsc"] and not IFSC_RE.match(doc["bank_ifsc"]):
        fail(422, "IFSC format is invalid (e.g. HDFC0001234)")
    acct = re.sub(r"\s", "", str(doc.get("bank_account_number") or ""))
    if acct and not re.fullmatch(r"[0-9]{6,18}", acct):
        fail(422, "Bank account number must be 6-18 digits")
    doc["bank_account_number"] = acct
    if doc.get("pincode") and not re.fullmatch(r"[1-9][0-9]{5}", str(doc["pincode"])):
        fail(422, "PIN code must be 6 digits")
    if doc["email"] and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", doc["email"]):
        fail(422, "Email is invalid")
    doc["payment_terms_days"] = int(doc.get("payment_terms_days") or 30)
    doc.setdefault("country", "India")
    if not creating and doc.get("status") == "active":
        prev = await db.vendors.find_one({"id": doc["id"]}, {"_id": 0, **{k: 1 for k in BANK_KEYS}}) or {}
        if any((prev.get(k) or "") != (doc.get(k) or "") for k in BANK_KEYS) and any(prev.get(k) for k in BANK_KEYS):
            doc.update(status="onboarding", bank_change_pending=True)


async def checklist(v: dict) -> dict:
    docs = await db.vendor_documents.find({"tenant_id": tenant(), "vendor_id": v["id"], "status": "active"}, {"_id": 0, "doc_type": 1}).to_list(200)
    have = {d["doc_type"] for d in docs}
    agreement = "agreement" in have or bool(await db.contracts.find_one({"tenant_id": tenant(), "vendor_id": v["id"], "status": {"$nin": ["rejected", "terminated"]}}, {"_id": 1}))
    items = [{"key": "address", "label": "Registered address with PIN code", "done": bool(v.get("address_line1") and v.get("city") and v.get("state") and v.get("pincode"))},
             {"key": "contact", "label": "Contact person, email and phone", "done": bool(v.get("contact_person") and v.get("email") and v.get("phone"))},
             {"key": "tax", "label": "GSTIN / PAN", "done": bool(v.get("pan") and (v.get("gstin") or v.get("gst_registration") == "unregistered"))},
             {"key": "bank", "label": "Bank account, IFSC and account name", "done": all(v.get(k) for k in BANK_KEYS)}]
    labels = {"gst_certificate": "GST registration certificate", "pan_card": "PAN card", "cancelled_cheque": "Cancelled cheque / bank letter", "msme_certificate": "MSME / Udyam certificate"}
    for t in _required_docs(v):
        items.append({"key": t, "label": f"Upload {labels[t]}", "done": t in have or (t == "cancelled_cheque" and "bank_letter" in have), "document": t})
    items.append({"key": "agreement", "label": "Signed agreement or contract (recommended)", "done": agreement, "optional": True})
    return {"items": items, "ready": all(i["done"] for i in items if not i.get("optional"))}


async def v_submit(d, b, m):
    if d["status"] not in {"onboarding", "rejected"}:
        fail(409, "Only vendors being onboarded can be submitted")
    c = await checklist(d)
    if not c["ready"]:
        fail(422, "Complete the onboarding checklist first: " + "; ".join(i["label"] for i in c["items"] if not i["done"] and not i.get("optional")))
    d = await save("vendors", d, m, "submit", {"status": "pending_approval", "submitted_at": now()})
    await request_approval("vendors", d, m, f"Vendor onboarding: {d['name']}" + (" · bank details changed" if d.get("bank_change_pending") else ""), 0,
                           "Bank details changed — verify before approving" if d.get("bank_change_pending") else "New vendor onboarding", "finance")
    return d


async def v_block(d, b, m):
    if m["role"] not in APPROVE:
        fail(403, "Only admin or finance can block vendors")
    if d["status"] != "active":
        fail(409, "Only active vendors can be blocked")
    if not (b.get("reason") or "").strip():
        fail(422, "Reason is required")
    return await save("vendors", d, m, "block", {"status": "blocked", "block_reason": b["reason"].strip()})


async def v_unblock(d, b, m):
    if m["role"] not in APPROVE:
        fail(403, "Only admin or finance can unblock vendors")
    if d["status"] != "blocked":
        fail(409, "Vendor is not blocked")
    return await save("vendors", d, m, "unblock", {"status": "active", "block_reason": ""})


async def doc_archive(d, b, m):
    if d["status"] != "active":
        fail(409, "Document already archived")
    return await save("vendor_documents", d, m, "archive", {"status": "archived"})


ACTIONS.update({("vendors", "submit"): v_submit, ("vendors", "block"): v_block, ("vendors", "unblock"): v_unblock, ("vendor_documents", "archive"): doc_archive})


@router.get("/vendors/{vid}/onboarding")
async def onboarding(vid: str, member: dict = Depends(current_member)):
    v = await get_doc("vendors", vid, access("vendors", member))
    return await checklist(v)


__all__ = ["get_org"]
