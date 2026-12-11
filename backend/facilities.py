import secrets
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends

from core import ROLES, SYSTEM, current_member, db, now, r2, set_tenant, tenant, today
from logic import ACTIONS, ENTITIES, access, fail, get_doc, insert, move_stock, save, stock_levels

router = APIRouter(prefix="/api")
FAC = {"admin", "operations"}
ALL = set(ROLES)
IST = ZoneInfo("Asia/Kolkata")
SLOT_MIN = 30


def ist_now() -> str:
    return datetime.now(IST).strftime("%Y-%m-%dT%H:%M")


def ist_today() -> date:
    return datetime.now(IST).date()


def _num(v, label):
    try:
        return r2(v)
    except (TypeError, ValueError):
        fail(422, f"{label} must be a number")


ENTITIES.update({
    "visitors": dict(module="facilities", prefix="VIS", required=["visitor_name", "phone", "host_id", "purpose", "valid_from", "valid_until"],
                     search=["number", "visitor_name", "company", "host_name", "pass_code", "phone"], roles=(ALL, ALL), own=ALL - FAC, own_field="host_id", own_alt="created_by",
                     status="pending_approval", editable={"pending_approval"}),
    "material_passes": dict(module="facilities", prefix="MGP", required=["item_description", "qty", "direction"], search=["number", "item_description", "party_name", "visitor_name"],
                            roles=(FAC, FAC), status="issued", editable=set()),
    "equipment": dict(module="facilities", prefix="EQP", required=["name"], search=["number", "name", "serial_no", "category", "location_name"], roles=(FAC | {"member"}, FAC),
                      status="operational", editable={"operational", "down"}),
    "maintenance_plans": dict(module="facilities", prefix="MP", required=["equipment_id", "title", "frequency_days", "next_due"], search=["number", "title", "equipment_name"],
                              roles=(FAC, FAC), status="active", editable={"active", "paused"}),
    "work_orders": dict(module="facilities", prefix="WO", required=["equipment_id", "title", "wo_type"], search=["number", "title", "equipment_name", "technician_name"],
                        roles=(FAC | {"member"}, FAC | {"member"}), create=FAC, own={"member"}, own_field="technician_id", status="open", editable={"open"}),
    "resources": dict(module="facilities", prefix="RES", required=["name", "resource_type"], search=["name", "resource_type", "location_name"], roles=(ALL, FAC), status="active",
                      editable={"active", "inactive"}),
    "bookings": dict(module="facilities", prefix="BKG", required=["resource_id", "start_at", "end_at", "purpose"], search=["number", "resource_name", "purpose", "created_by_name"],
                     roles=(ALL, ALL), own=ALL - FAC, own_field="created_by", status="confirmed", editable=set()),
    "vehicles": dict(module="facilities", prefix="VEH", required=["registration_no", "vehicle_type"], search=["registration_no", "make_model", "number"], roles=(ALL, FAC),
                     status="available", editable={"available", "maintenance"}),
    "trips": dict(module="facilities", prefix="TRP", required=["vehicle_id", "purpose", "from_place", "to_place", "planned_start"],
                  search=["number", "vehicle_no", "driver_name", "from_place", "to_place", "purpose"], roles=(ALL, ALL), own=ALL - FAC, own_field="created_by",
                  status="requested", editable={"requested"}),
})


async def _user(uid, label):
    u = await db.users.find_one({"tenant_id": tenant(), "user_id": uid, "status": {"$ne": "revoked"}}, {"_id": 0, "name": 1, "email": 1, "user_id": 1})
    if not u:
        fail(422, f"{label} must be an active user")
    return u


def _slots(rid, start, end):
    out, t = [], start
    while t < end:
        out.append(f"{tenant()}|{rid}|{t.strftime('%Y-%m-%dT%H:%M')}")
        t += timedelta(minutes=SLOT_MIN)
    return out


def _dt(v, label):
    try:
        return datetime.fromisoformat(str(v)[:16])
    except ValueError:
        fail(422, f"{label} must be a date and time")


async def prepare_facilities(entity, doc, member, creating):
    if entity == "visitors":
        host = await _user(doc["host_id"], "Host")
        doc.update(host_name=host.get("name", ""), host_email=host.get("email", ""))
        if _dt(doc["valid_until"], "Valid until") <= _dt(doc["valid_from"], "Valid from"):
            fail(422, "Valid until must be after valid from")
        last4 = str(doc.get("id_last4") or "").strip()
        if last4 and len(last4) != 4:
            fail(422, "Record only the last 4 characters of the visitor's ID")
        if doc.get("location_id"):
            doc["location_name"] = (await get_doc("locations", doc["location_id"])).get("name", "")
        if creating and doc["host_id"] == member["user_id"]:
            doc.update(status="approved", approved_by=member.get("name", ""), approved_at=now())
        elif creating and doc.get("status") == "pending_approval" and member["role"] not in {"visitor", "system"} and not str(member["user_id"]).startswith("visitor-"):
            from core import get_org
            if ((await get_org()).get("reception") or {}).get("host_approval", "none") in {"none", "walk_ins"}:
                doc.update(status="approved", approved_by="Site policy (pre-registered)", approved_at=now())
    elif entity == "material_passes":
        doc["qty"] = _num(doc["qty"], "Quantity")
        if doc["qty"] <= 0:
            fail(422, "Quantity must be more than zero")
        if doc["direction"] not in {"out", "in"}:
            fail(422, "Direction must be out or in")
        doc["returnable"] = bool(doc.get("returnable"))
        if doc["returnable"] and not doc.get("return_due"):
            fail(422, "Return due date is required for returnable material")
        doc.setdefault("returned_qty", 0)
        doc.setdefault("returns", [])
        if doc.get("visitor_id"):
            vis = await get_doc("visitors", doc["visitor_id"])
            doc["visitor_name"] = vis["visitor_name"]
        doc["issued_at"] = doc.get("issued_at") or now()
    elif entity in {"equipment", "resources"} and doc.get("location_id"):
        doc["location_name"] = (await get_doc("locations", doc["location_id"])).get("name", "")
    elif entity == "maintenance_plans":
        doc["equipment_name"] = (await get_doc("equipment", doc["equipment_id"]))["name"]
        doc["frequency_days"] = int(doc["frequency_days"])
        if not 1 <= doc["frequency_days"] <= 730:
            fail(422, "Frequency must be 1 to 730 days")
    elif entity == "work_orders":
        doc["equipment_name"] = (await get_doc("equipment", doc["equipment_id"]))["name"]
        if doc["wo_type"] not in {"breakdown", "preventive", "corrective"}:
            fail(422, "Type must be breakdown, preventive or corrective")
        if isinstance(doc.get("checklist"), str):
            doc["checklist"] = [x.strip() for x in doc["checklist"].splitlines() if x.strip()]
        if doc.get("technician_id"):
            u = await _user(doc["technician_id"], "Technician")
            doc.update(technician_name=u.get("name", ""), status="assigned" if doc.get("status") == "open" else doc.get("status"))
    elif entity == "bookings" and creating:
        res = await get_doc("resources", doc["resource_id"])
        if res["status"] != "active":
            fail(409, "This resource is not available for booking")
        s, e = _dt(doc["start_at"], "Start"), _dt(doc["end_at"], "End")
        s = s.replace(minute=s.minute - s.minute % SLOT_MIN)
        if e.minute % SLOT_MIN:
            e = e.replace(minute=e.minute - e.minute % SLOT_MIN) + timedelta(minutes=SLOT_MIN)
        if e <= s or e - s > timedelta(days=14):
            fail(422, "End must be after start and within 14 days")
        if s.strftime("%Y-%m-%dT%H:%M") < ist_now():
            fail(422, "Bookings must start in the future")
        doc.update(start_at=s.strftime("%Y-%m-%dT%H:%M"), end_at=e.strftime("%Y-%m-%dT%H:%M"), resource_name=res["name"], resource_type=res["resource_type"],
                   slots=_slots(res["id"], s, e), status="pending_approval" if res.get("requires_approval") else "confirmed")
    elif entity == "vehicles":
        doc["registration_no"] = str(doc["registration_no"]).replace(" ", "").replace("-", "").upper()
        doc["odometer_km"] = int(doc.get("odometer_km") or 0)
    elif entity == "trips":
        v = await get_doc("vehicles", doc["vehicle_id"])
        doc.update(vehicle_no=v["registration_no"], vehicle_type=v["vehicle_type"])


async def _release_slots(d, m, action, fields):
    d = await save("bookings", d, m, action, fields)
    await db.bookings.update_one({"id": d["id"]}, {"$unset": {"slots": ""}})
    return d


def _fac(m):
    if m["role"] not in FAC:
        fail(403, "Only admin or operations (reception / security / facility team) can do this")


# ---------- Visitors ----------
async def vis_approve(d, b, m):
    if m["role"] not in FAC and d["host_id"] != m["user_id"]:
        fail(403, "Only the host can approve this visit")
    if d["status"] != "pending_approval":
        fail(409, "Only visits awaiting approval can be approved")
    return await save("visitors", d, m, "approve", {"status": "approved", "approved_by": m.get("name", ""), "approved_at": now()})


async def vis_reject(d, b, m):
    if m["role"] not in FAC and d["host_id"] != m["user_id"]:
        fail(403, "Only the host can reject this visit")
    if d["status"] not in {"pending_approval", "approved"}:
        fail(409, "This visit can no longer be rejected")
    return await save("visitors", d, m, "reject", {"status": "rejected", "reject_reason": (b.get("reason") or "").strip()})


async def vis_pass(d, b, m):
    _fac(m)
    if d["status"] != "approved":
        fail(409, "The host must approve the visit before a pass is issued")
    if d["valid_until"] <= ist_now():
        fail(409, "The visit window has already ended")
    code = "".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(6))
    return await save("visitors", d, m, "issue_pass", {"status": "pass_issued", "pass_code": code, "pass_issued_at": now(), "pass_issued_by": m.get("name", "")})


async def vis_in(d, b, m):
    _fac(m)
    if d["status"] != "pass_issued":
        fail(409, "A valid pass is needed to enter")
    t = ist_now()
    if t > d["valid_until"][:16]:
        await save("visitors", d, m, "expire", {"status": "expired"})
        fail(409, "This pass has expired — entry refused")
    if t < d["valid_from"][:16]:
        fail(409, f"This pass is valid from {d['valid_from'].replace('T', ' ')}")
    return await save("visitors", d, m, "check_in", {"status": "checked_in", "checked_in_at": now(), "gate_in": b.get("gate", "")})


async def vis_out(d, b, m):
    _fac(m)
    if d["status"] != "checked_in" and not (d["status"] == "expired" and d.get("checked_in_at") and not d.get("checked_out_at")):
        fail(409, "Visitor is not checked in")
    open_mat = await db.material_passes.count_documents({"tenant_id": tenant(), "visitor_id": d["id"], "returnable": True, "status": {"$in": ["issued", "partially_returned", "overdue"]}})
    return await save("visitors", d, m, "check_out", {"status": "checked_out", "checked_out_at": now(), "gate_out": b.get("gate", ""), "materials_outstanding": open_mat})


async def vis_cancel(d, b, m):
    if m["role"] not in FAC and m["user_id"] not in {d["host_id"], d["created_by"]}:
        fail(403, "Only the host or reception can cancel")
    if d["status"] not in {"pending_approval", "approved", "pass_issued"}:
        fail(409, "This visit can no longer be cancelled")
    return await save("visitors", d, m, "cancel", {"status": "cancelled"})


async def mat_return(d, b, m):
    _fac(m)
    if not d.get("returnable"):
        fail(409, "This material is not returnable")
    if d["status"] not in {"issued", "partially_returned", "overdue"}:
        fail(409, "This pass is already closed")
    qty = _num(b.get("qty"), "Quantity")
    bal = r2(d["qty"] - d.get("returned_qty", 0))
    if qty <= 0:
        fail(422, "Return quantity must be more than zero")
    if qty > bal:
        fail(422, f"Only {bal:g} is still outstanding — cannot return {qty:g}")
    got = r2(d.get("returned_qty", 0) + qty)
    status = "closed" if got >= d["qty"] else ("overdue" if d.get("return_due") and d["return_due"] < today() else "partially_returned")
    return await save("material_passes", d, m, "record_return", {"returned_qty": got, "status": status,
                                                                  "returns": [*d.get("returns", []), {"qty": qty, "at": now(), "by": m.get("name", ""), "note": b.get("note", "")}]})


# ---------- Maintenance ----------
def _tech_or_fac(d, m):
    if m["role"] not in FAC and d.get("technician_id") != m["user_id"]:
        fail(403, "Only the assigned technician or the facility team can do this")


async def wo_assign(d, b, m):
    _fac(m)
    if d["status"] not in {"open", "assigned"}:
        fail(409, "Only open work orders can be assigned")
    u = await _user(b.get("technician_id"), "Technician")
    return await save("work_orders", d, m, "assign", {"status": "assigned", "technician_id": u["user_id"], "technician_name": u.get("name", "")})


async def wo_start(d, b, m):
    _tech_or_fac(d, m)
    if d["status"] not in {"open", "assigned"}:
        fail(409, "This work order has already started")
    fields = {"status": "in_progress", "started_at": now()}
    if d["wo_type"] == "breakdown":
        eq = await get_doc("equipment", d["equipment_id"])
        await db.equipment.update_one({"id": eq["id"]}, {"$set": {"status": "down", "down_since": now()}, "$inc": {"version": 1}})
        fields["downtime_start"] = eq.get("down_since") or now()
    return await save("work_orders", d, m, "start", fields)


async def wo_spares(d, b, m):
    _tech_or_fac(d, m)
    if d["status"] != "in_progress":
        fail(409, "Start the work order before using spares")
    it = await get_doc("items", b.get("item_id") or "")
    wh = await get_doc("warehouses", b.get("warehouse_id") or "")
    qty = r2(b.get("qty"))
    if qty <= 0:
        fail(422, "Quantity must be more than zero")
    if it.get("track_stock", True) and await stock_levels(it["id"], wh["id"]) < qty:
        fail(422, f"Not enough {it['sku']} in {wh['name']}")
    if it.get("track_stock", True):
        await move_stock(it["id"], wh["id"], -qty, "maintenance", d["number"], m)
    sp = [*d.get("spares", []), {"item_id": it["id"], "sku": it["sku"], "name": it["name"], "qty": qty, "warehouse_name": wh["name"], "cost": r2(qty * (it.get("cost") or 0))}]
    return await save("work_orders", d, m, "consume_spares", {"spares": sp, "spares_cost": r2(sum(s["cost"] for s in sp))})


async def wo_inspect(d, b, m):
    _tech_or_fac(d, m)
    if d["status"] != "in_progress":
        fail(409, "Only work in progress can be inspected")
    checks = b.get("checks") or [{"item": c, "ok": False} for c in d.get("checklist", [])]
    safety = bool(b.get("safety_ok"))
    passed = safety and all(bool(c.get("ok")) for c in checks)
    rec = {"at": now(), "by": m.get("name", ""), "checks": checks, "safety_ok": safety, "passed": passed, "notes": (b.get("notes") or "").strip()}
    fields = {"inspections": [*d.get("inspections", []), rec]}
    if passed:
        fields["status"] = "inspected"
    else:
        fields["failed_inspections"] = int(d.get("failed_inspections") or 0) + 1
        await insert("tasks", {"title": f"Follow up failed inspection — {d['number']} {d['equipment_name']}", "priority": "high", "due_date": today(),
                               "assignee_id": d.get("technician_id") or m["user_id"], "assignee_name": d.get("technician_name") or m.get("name", ""),
                               "description": rec["notes"] or "Inspection failed; fix and re-inspect before closing.", "related_entity": "work_orders", "related_id": d["id"]}, m)
    return await save("work_orders", d, m, "inspect", fields)


async def wo_complete(d, b, m):
    _tech_or_fac(d, m)
    if d["status"] != "inspected":
        fail(409, "A passed inspection (including safety checks) is required before closing")
    fields = {"status": "completed", "completed_at": now(), "resolution": (b.get("resolution") or "").strip()}
    if d.get("downtime_start"):
        hrs = (datetime.fromisoformat(now()) - datetime.fromisoformat(d["downtime_start"])).total_seconds() / 3600
        fields["downtime_hours"] = round(hrs, 2)
        await db.equipment.update_one({"id": d["equipment_id"]}, {"$set": {"status": "operational", "down_since": None}, "$inc": {"downtime_hours": round(hrs, 2), "version": 1}})
    return await save("work_orders", d, m, "complete", fields)


async def wo_cancel(d, b, m):
    _fac(m)
    if d["status"] not in {"open", "assigned"}:
        fail(409, "Only work that has not started can be cancelled")
    return await save("work_orders", d, m, "cancel", {"status": "cancelled", "cancel_reason": (b.get("reason") or "").strip()})


async def plan_toggle(d, b, m):
    return await save("maintenance_plans", d, m, "toggle", {"status": "paused" if d["status"] == "active" else "active"})


# ---------- Bookings ----------
async def bk_approve(d, b, m):
    _fac(m)
    if d["status"] != "pending_approval":
        fail(409, "Only pending bookings can be approved")
    return await save("bookings", d, m, "approve", {"status": "confirmed", "approved_by": m.get("name", "")})


async def bk_reject(d, b, m):
    _fac(m)
    if d["status"] != "pending_approval":
        fail(409, "Only pending bookings can be rejected")
    return await _release_slots(d, m, "reject", {"status": "rejected", "reject_reason": (b.get("reason") or "").strip()})


async def bk_cancel(d, b, m):
    if m["role"] not in FAC and d["created_by"] != m["user_id"]:
        fail(403, "Only the person who booked can cancel")
    if d["status"] not in {"pending_approval", "confirmed"}:
        fail(409, "This booking can no longer be cancelled")
    return await _release_slots(d, m, "cancel", {"status": "cancelled"})


async def bk_checkin(d, b, m):
    if d["created_by"] != m["user_id"] and m["role"] not in FAC:
        fail(403, "Only the person who booked can check in")
    if d["status"] != "confirmed":
        fail(409, "Only confirmed bookings can be checked in")
    t = ist_now()
    early = (datetime.fromisoformat(d["start_at"]) - timedelta(minutes=15)).strftime("%Y-%m-%dT%H:%M")
    if not early <= t <= d["end_at"]:
        fail(409, "Check-in opens 15 minutes before the start time")
    return await save("bookings", d, m, "check_in", {"status": "checked_in", "checked_in_at": now()})


# ---------- Fleet ----------
DOCS = (("insurance_until", "Insurance"), ("puc_until", "PUC certificate"), ("fitness_until", "Fitness certificate"), ("permit_until", "Permit"))


async def trip_approve(d, b, m):
    _fac(m)
    if d["status"] != "requested":
        fail(409, "Only requested trips can be approved")
    return await save("trips", d, m, "approve", {"status": "approved", "driver_name": (b.get("driver_name") or d.get("driver_name") or "").strip(),
                                                  "driver_phone": (b.get("driver_phone") or d.get("driver_phone") or "").strip(), "approved_by": m.get("name", "")})


async def trip_start(d, b, m):
    _fac(m)
    if d["status"] != "approved":
        fail(409, "Approve the trip before starting it")
    v = await get_doc("vehicles", d["vehicle_id"])
    expired = [label for k, label in DOCS if v.get(k) and v[k] < today()]
    if expired:
        fail(409, f"{v['registration_no']} cannot leave: {', '.join(expired)} expired")
    odo = int(b.get("start_odometer") or v.get("odometer_km") or 0)
    if odo < int(v.get("odometer_km") or 0):
        fail(422, f"Start odometer cannot be below the last reading ({v.get('odometer_km')} km)")
    res = await db.vehicles.update_one({"id": v["id"], "status": "available"}, {"$set": {"status": "in_trip", "current_trip": d["number"]}, "$inc": {"version": 1}})
    if not res.modified_count:
        fail(409, f"{v['registration_no']} is not available ({v['status'].replace('_', ' ')})")
    return await save("trips", d, m, "start", {"status": "in_progress", "start_odometer": odo, "started_at": now()})


async def trip_end(d, b, m):
    _fac(m)
    if d["status"] != "in_progress":
        fail(409, "Trip is not in progress")
    end = int(b.get("end_odometer") or 0)
    if end < d["start_odometer"]:
        fail(422, "End odometer must be at or above the start reading")
    costs = {k: r2(b.get(k)) for k in ("fuel_litres", "fuel_cost", "toll_cost")}
    await db.vehicles.update_one({"id": d["vehicle_id"]}, {"$set": {"status": "available", "current_trip": None, "odometer_km": end}, "$inc": {"version": 1}})
    return await save("trips", d, m, "end", {"status": "completed", "end_odometer": end, "distance_km": end - d["start_odometer"], "ended_at": now(), **costs,
                                              "trip_cost": r2(costs["fuel_cost"] + costs["toll_cost"])})


async def trip_cancel(d, b, m):
    if m["role"] not in FAC and d["created_by"] != m["user_id"]:
        fail(403, "Only the requester or the transport desk can cancel")
    if d["status"] not in {"requested", "approved"}:
        fail(409, "Trips already on the road cannot be cancelled")
    return await save("trips", d, m, "cancel", {"status": "cancelled", "cancel_reason": (b.get("reason") or "").strip()})


ACTIONS.update({
    ("visitors", "approve"): vis_approve, ("visitors", "reject"): vis_reject, ("visitors", "issue_pass"): vis_pass, ("visitors", "check_in"): vis_in,
    ("visitors", "check_out"): vis_out, ("visitors", "cancel"): vis_cancel, ("material_passes", "record_return"): mat_return,
    ("work_orders", "assign"): wo_assign, ("work_orders", "start"): wo_start, ("work_orders", "consume_spares"): wo_spares, ("work_orders", "inspect"): wo_inspect,
    ("work_orders", "complete"): wo_complete, ("work_orders", "cancel"): wo_cancel, ("maintenance_plans", "toggle"): plan_toggle,
    ("bookings", "approve"): bk_approve, ("bookings", "reject"): bk_reject, ("bookings", "cancel"): bk_cancel, ("bookings", "check_in"): bk_checkin,
    ("trips", "approve"): trip_approve, ("trips", "start"): trip_start, ("trips", "end"): trip_end, ("trips", "cancel"): trip_cancel,
})


@router.get("/gate/pass/{code}")
async def gate_lookup(code: str, member: dict = Depends(current_member)):
    access("visitors", member)
    _fac(member)
    c = code.strip()
    v = await db.visitors.find_one({"tenant_id": tenant(), "$or": [{"pass_code": c.upper()}, {"pass_number": c.upper()}, {"qr_token": c}]}, {"_id": 0, "reg_hash": 0, "invite_hash": 0})
    if not v:
        fail(404, "No visitor pass with this code")
    v["window_open"] = v["valid_from"][:16] <= ist_now() <= v["valid_until"][:16]
    v["materials"] = await db.material_passes.find({"tenant_id": tenant(), "visitor_id": v["id"]}, {"_id": 0}).to_list(50)
    return v


@router.get("/resources/{rid}/schedule")
async def schedule(rid: str, day: str, member: dict = Depends(current_member)):
    access("resources", member)
    await get_doc("resources", rid)
    try:
        nxt = (date.fromisoformat(day) + timedelta(days=1)).isoformat()
    except ValueError:
        fail(422, "day must be YYYY-MM-DD")
    rows = await db.bookings.find({"tenant_id": tenant(), "resource_id": rid, "status": {"$in": ["pending_approval", "confirmed", "checked_in"]},
                                   "start_at": {"$lt": nxt}, "end_at": {"$gt": day}}, {"_id": 0, "start_at": 1, "end_at": 1, "status": 1, "created_by_name": 1, "number": 1}).to_list(200)
    return {"day": day, "busy": rows}


async def facilities_daily():
    n = {"work_orders": 0, "passes_expired": 0, "materials_overdue": 0, "vehicle_reminders": 0}
    horizon = (ist_today() + timedelta(days=3)).isoformat()
    for p in await db.maintenance_plans.find({"status": "active", "next_due": {"$lte": horizon}}, {"_id": 0}).to_list(5000):
        set_tenant(p["tenant_id"])
        due = p["next_due"]
        if not await db.work_orders.find_one({"tenant_id": p["tenant_id"], "plan_id": p["id"], "due_date": due}, {"_id": 1}):
            await insert("work_orders", {"equipment_id": p["equipment_id"], "title": p["title"], "wo_type": "preventive", "priority": p.get("priority", "medium"), "plan_id": p["id"],
                                         "due_date": due, "checklist": p.get("checklist") or "", "technician_id": p.get("technician_id") or None}, SYSTEM)
            n["work_orders"] += 1
        nd = (date.fromisoformat(due) + timedelta(days=int(p["frequency_days"]))).isoformat()
        await db.maintenance_plans.update_one({"id": p["id"], "next_due": due}, {"$set": {"next_due": nd, "last_generated": due}})
    res = await db.visitors.update_many({"status": {"$in": ["approved", "pass_issued", "pending_approval"]}, "valid_until": {"$lt": ist_now()}}, {"$set": {"status": "expired"}})
    n["passes_expired"] = res.modified_count
    res = await db.visitors.update_many({"status": "checked_in", "valid_until": {"$lt": ist_now()}}, {"$set": {"status": "expired", "overstayed": True, "expired_at": now()}})
    n["passes_expired"] += res.modified_count
    from reception import purge_photos
    n["photos_purged"] = await purge_photos()
    res = await db.material_passes.update_many({"returnable": True, "status": {"$in": ["issued", "partially_returned"]}, "return_due": {"$lt": today()}}, {"$set": {"status": "overdue"}})
    n["materials_overdue"] = res.modified_count
    soon = (ist_today() + timedelta(days=15)).isoformat()
    for v in await db.vehicles.find({"$or": [{k: {"$lte": soon, "$nin": [None, ""]}} for k, _ in DOCS]}, {"_id": 0}).to_list(5000):
        set_tenant(v["tenant_id"])
        for k, label in DOCS:
            if v.get(k) and v[k] <= soon and (v.get("reminded") or {}).get(k) != v[k]:
                owner = await db.users.find_one({"tenant_id": v["tenant_id"], "role": {"$in": ["operations", "admin"]}, "status": {"$ne": "revoked"}}, {"_id": 0})
                await insert("tasks", {"title": f"Renew {label} for {v['registration_no']} — expires {v[k]}", "priority": "high", "due_date": v[k],
                                       "assignee_id": (owner or {}).get("user_id", ""), "assignee_name": (owner or {}).get("name", ""), "related_entity": "vehicles",
                                       "related_id": v["id"]}, SYSTEM)
                await db.vehicles.update_one({"id": v["id"]}, {"$set": {f"reminded.{k}": v[k]}})
                n["vehicle_reminders"] += 1
    return n
