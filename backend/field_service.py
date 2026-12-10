from fastapi import APIRouter, Depends

from core import current_member, db, now, r2, tenant, today
from logic import ACTIONS, ENTITIES, FILTERS, fail, get_doc, insert, move_stock, save, stock_levels

router = APIRouter(prefix="/api")
DISPATCH = {"admin", "support", "operations"}
TECHS = DISPATCH | {"member"}
LABOUR_SAC = "998719"

ENTITIES["service_visits"] = dict(module="support", prefix="SV", required=["account_id", "problem", "scheduled_at", "technician_id"],
                                  search=["number", "account_name", "technician_name", "site_address", "equipment", "problem"],
                                  roles=(TECHS | {"finance"}, TECHS | {"finance"}), create=DISPATCH, own={"member"}, own_field="technician_id",
                                  status="scheduled", editable={"scheduled"})
FILTERS.add("technician_id")


async def prepare_field(entity, doc, member, creating):
    if entity != "service_visits":
        return
    if member["role"] not in DISPATCH and member["user_id"] != "system":
        fail(403, "Only dispatchers (admin, support, operations) can edit a visit")
    u = await db.users.find_one({"tenant_id": tenant(), "user_id": doc["technician_id"], "status": {"$ne": "revoked"}}, {"_id": 0, "name": 1, "email": 1, "role": 1})
    if not u:
        fail(422, "Technician must be an active user")
    doc.update(technician_name=u.get("name", ""), technician_email=u.get("email", ""))
    if doc.get("ticket_id"):
        t = await get_doc("tickets", doc["ticket_id"])
        doc["ticket_number"] = t["number"]
    if doc.get("warehouse_id"):
        doc["warehouse_name"] = (await get_doc("warehouses", doc["warehouse_id"]))["name"]
    doc["labour_rate"] = r2(doc.get("labour_rate") or 0)
    doc["chargeable"] = bool(doc.get("chargeable", True))
    doc.setdefault("parts", [])


def _mine(d, m):
    if m["role"] not in DISPATCH and d["technician_id"] != m["user_id"]:
        fail(403, "Only the assigned technician can update this visit")


def _loc(b):
    loc = b.get("location") or {}
    try:
        return {"lat": round(float(loc["lat"]), 6), "lng": round(float(loc["lng"]), 6), "accuracy_m": round(float(loc.get("accuracy") or 0))} if loc else None
    except (KeyError, TypeError, ValueError):
        return None


async def sv_start(d, b, m):
    _mine(d, m)
    if d["status"] != "scheduled":
        fail(409, "Only scheduled visits can be started")
    return await save("service_visits", d, m, "start", {"status": "in_progress", "started_at": now(), "start_location": _loc(b)})


async def _file_ok(fid, m, label):
    f = await db.files.find_one({"id": fid, "tenant_id": tenant(), "uploaded_by": m["user_id"], "is_deleted": False}, {"_id": 0, "content_type": 1})
    if not f or not str(f.get("content_type", "")).startswith("image/"):
        fail(422, f"{label} must be an image you uploaded")


async def sv_complete(d, b, m):
    _mine(d, m)
    if d["status"] != "in_progress":
        fail(409, "Start the visit before completing it")
    work = (b.get("work_done") or "").strip()
    signer = (b.get("signer_name") or "").strip()
    if not work:
        fail(422, "Describe the work done")
    if not signer or not b.get("signature_file_id"):
        fail(422, "Customer name and signature are required for sign-off")
    await _file_ok(b["signature_file_id"], m, "Signature")
    photos = [p for p in (b.get("photo_file_ids") or [])][:6]
    for p in photos:
        await _file_ok(p, m, "Photo")
    parts, need = [], {}
    for p in b.get("parts") or []:
        qty = r2(p.get("qty"))
        if qty <= 0:
            fail(422, "Part quantity must be more than zero")
        it = await get_doc("items", p.get("item_id") or "")
        parts.append({"item_id": it["id"], "sku": it["sku"], "name": it["name"], "hsn": it.get("hsn", ""), "qty": qty, "rate": r2(it.get("price")),
                      "gst_rate": float(it.get("gst_rate") or 18), "track_stock": bool(it.get("track_stock"))})
        if it.get("track_stock"):
            need[it["id"]] = need.get(it["id"], 0) + qty
    if need and not d.get("warehouse_id"):
        fail(422, "This visit has no stock location to issue parts from; ask the dispatcher to set one")
    for iid, qty in need.items():
        if await stock_levels(iid, d["warehouse_id"]) < qty:
            it = next(p for p in parts if p["item_id"] == iid)
            fail(422, f"Not enough {it['sku']} in {d.get('warehouse_name')}")
    hours = r2(b.get("labour_hours"))
    if hours < 0 or hours > 24:
        fail(422, "Labour hours must be between 0 and 24")
    claimed = await db.service_visits.find_one_and_update({"id": d["id"], "status": "in_progress", "version": d["version"]}, {"$set": {"status": "completing"}})
    if not claimed:
        fail(409, "Visit was changed by someone else; reload and retry")
    try:
        for p in parts:
            if p["track_stock"]:
                await move_stock(p["item_id"], d["warehouse_id"], -p["qty"], "service", d["number"], m)
    except Exception:
        await db.service_visits.update_one({"id": d["id"]}, {"$set": {"status": "in_progress"}})
        raise
    rating = int(b.get("customer_rating") or 0)
    return await save("service_visits", {**d, "status": "completing"}, m, "complete", {
        "status": "completed", "completed_at": now(), "work_done": work, "parts": parts, "labour_hours": hours, "signer_name": signer,
        "signature_file_id": b["signature_file_id"], "photo_file_ids": photos, "customer_rating": rating if 1 <= rating <= 5 else None,
        "customer_feedback": (b.get("customer_feedback") or "").strip(), "end_location": _loc(b), "signed_at": now()})


async def sv_cancel(d, b, m):
    if m["role"] not in DISPATCH:
        fail(403, "Only dispatchers can cancel visits")
    if d["status"] not in {"scheduled", "in_progress"}:
        fail(409, "Only open visits can be cancelled")
    if not (b.get("reason") or "").strip():
        fail(422, "Reason is required")
    return await save("service_visits", d, m, "cancel", {"status": "cancelled", "cancel_reason": b["reason"].strip()})


async def sv_invoice(d, b, m):
    if m["role"] not in {"admin", "finance", "support", "operations"}:
        fail(403, "Not allowed to bill visits")
    if d["status"] != "completed":
        fail(409, "Only completed visits can be invoiced")
    if not d.get("chargeable", True):
        fail(409, "This visit is marked as not chargeable (warranty / AMC)")
    lines = [{"item_id": p["item_id"], "sku": p["sku"], "description": p["name"], "hsn": p.get("hsn", ""), "qty": p["qty"], "rate": p["rate"], "gst_rate": p["gst_rate"]}
             for p in d.get("parts", []) if p["rate"] > 0]
    if d.get("labour_hours") and d.get("labour_rate"):
        lines.append({"description": f"Field service labour — {d['number']}", "hsn": LABOUR_SAC, "qty": d["labour_hours"], "rate": d["labour_rate"], "gst_rate": 18})
    if not lines:
        fail(422, "Nothing to bill: no priced parts or labour on this visit")
    claimed = await db.service_visits.find_one_and_update({"id": d["id"], "status": "completed"}, {"$set": {"status": "invoicing"}})
    if not claimed:
        fail(409, "Visit is already being invoiced")
    try:
        inv = await insert("invoices", {"account_id": d["account_id"], "lines": lines, "date": today(), "reference": d["number"], "notes": f"Service visit {d['number']}"}, m)
    except Exception:
        await db.service_visits.update_one({"id": d["id"]}, {"$set": {"status": "completed"}})
        raise
    return await save("service_visits", {**d, "status": "invoicing"}, m, "invoice", {"status": "invoiced", "invoice_id": inv["id"], "invoice_number": inv["number"]})


ACTIONS.update({("service_visits", "start"): sv_start, ("service_visits", "complete"): sv_complete, ("service_visits", "cancel"): sv_cancel,
                ("service_visits", "invoice"): sv_invoice})


@router.get("/field/my-visits")
async def my_visits(member: dict = Depends(current_member)):
    if "support" not in member["plan_modules"]:
        fail(403, "Field service is not part of your subscription plan")
    items = await db.service_visits.find({"tenant_id": tenant(), "technician_id": member["user_id"], "status": {"$in": ["scheduled", "in_progress", "completed"]}},
                                         {"_id": 0}).sort("scheduled_at", 1).to_list(200)
    return {"items": [i for i in items if i["status"] != "completed" or (i.get("completed_at") or "")[:10] >= today()]}
