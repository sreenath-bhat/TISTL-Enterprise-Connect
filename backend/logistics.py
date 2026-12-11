from core import now, r2, tenant, db
from logic import ACTIONS, ENTITIES, fail, get_doc, move_stock, save, stock_levels

SHIP = {"admin", "operations"}
OPEN = ["packed", "dispatched", "delivery_failed"]
ENTITIES["shipments"] = dict(module="inventory", prefix="SHP", required=["sales_order_id", "warehouse_id"], search=["number", "so_number", "account_name", "tracking_no", "carrier"],
                             roles=(SHIP | {"finance", "sales"}, SHIP), status="packed", editable={"packed"})


async def _pending(so_id, exclude=""):
    held = {}
    for s in await db.shipments.find({"tenant_id": tenant(), "sales_order_id": so_id, "status": "packed", "id": {"$ne": exclude}}, {"_id": 0, "lines": 1}).to_list(200):
        for l in s["lines"]:
            held[l["line_index"]] = held.get(l["line_index"], 0) + l["qty"]
    return held


async def prepare_logistics(entity, doc, member, creating):
    if entity == "sales_orders" and not creating:
        prev = await db.sales_orders.find_one({"id": doc["id"]}, {"_id": 0, "lines": 1})
        if any(l.get("shipped_qty") for l in (prev or {}).get("lines", [])) or await db.shipments.find_one({"tenant_id": tenant(), "sales_order_id": doc["id"], "status": {"$ne": "cancelled"}}, {"_id": 1}):
            fail(409, "This order already has shipments; it can no longer be edited")
    if entity != "shipments":
        return
    so = await get_doc("sales_orders", doc["sales_order_id"])
    if so["status"] != "confirmed":
        fail(409, "Only confirmed sales orders can be shipped")
    wh = await get_doc("warehouses", doc["warehouse_id"])
    held = await _pending(so["id"], doc["id"])
    want = doc.get("lines") or [{"line_index": i, "qty": l["qty"] - l.get("shipped_qty", 0) - held.get(i, 0)} for i, l in enumerate(so["lines"])]
    lines = []
    for w in want:
        i, qty = int(w.get("line_index", -1)), r2(w.get("qty"))
        if qty <= 0:
            continue
        if not 0 <= i < len(so["lines"]):
            fail(422, "Unknown order line")
        sl = so["lines"][i]
        left = r2(sl["qty"] - sl.get("shipped_qty", 0) - held.get(i, 0))
        if qty > left:
            fail(422, f"Only {left:g} of {sl.get('sku') or sl.get('description')} is left to ship")
        lines.append({"line_index": i, "item_id": sl.get("item_id"), "sku": sl.get("sku", ""), "description": sl.get("description", ""), "qty": qty})
    if not lines:
        fail(422, "Nothing left to ship on this order")
    if creating:
        await db.sales_orders.update_one({"id": so["id"]}, {"$set": {"has_shipments": True}})
    doc.update(lines=lines, so_number=so["number"], account_id=so["account_id"], account_name=so.get("account_name", ""), warehouse_name=wh["name"],
               packages=int(doc.get("packages") or 1))


async def _so_lines(so_id, lines, sign):
    for _ in range(5):
        so = await get_doc("sales_orders", so_id)
        if await _so_apply(so, lines, sign):
            return
    fail(409, "The sales order is busy; please retry")


async def _so_apply(so, lines, sign):
    so_id = so["id"]
    sl = so["lines"]
    for l in lines:
        sl[l["line_index"]]["shipped_qty"] = r2(sl[l["line_index"]].get("shipped_qty", 0) + sign * l["qty"])
    full = all(r2(x.get("shipped_qty", 0)) >= x["qty"] for x in sl)
    upd = {"lines": sl, "status": "fulfilled" if full and sign > 0 else ("confirmed" if so["status"] == "fulfilled" and sign < 0 else so["status"])}
    if upd["status"] == "fulfilled":
        upd.update(fulfilled_at=now(), warehouse_id=so.get("warehouse_id"))
    res = await db.sales_orders.update_one({"id": so_id, "version": so["version"]}, {"$set": upd, "$inc": {"version": 1}})
    return res.modified_count == 1


async def sh_dispatch(d, b, m):
    if d["status"] != "packed":
        fail(409, "Only packed shipments can be dispatched")
    carrier = (b.get("carrier") or d.get("carrier") or "").strip()
    if not carrier:
        fail(422, "Carrier or vehicle is required")
    claimed = await db.shipments.find_one_and_update({"id": d["id"], "status": "packed", "version": d["version"]}, {"$set": {"status": "dispatching"}})
    if not claimed:
        fail(409, "Shipment was changed by someone else; reload and retry")
    tracked, done = [], []
    try:
        for l in d["lines"]:
            if l.get("item_id") and (await get_doc("items", l["item_id"])).get("track_stock", True):
                tracked.append(l)
        for l in tracked:
            if await stock_levels(l["item_id"], d["warehouse_id"]) < l["qty"]:
                fail(422, f"Not enough {l['sku'] or l['description']} in {d['warehouse_name']}")
            await move_stock(l["item_id"], d["warehouse_id"], -l["qty"], "sale_issue", d["number"], m)
            done.append(l)
    except Exception:
        for l in done:
            await move_stock(l["item_id"], d["warehouse_id"], l["qty"], "sale_return", d["number"], m)
        await db.shipments.update_one({"id": d["id"]}, {"$set": {"status": "packed"}})
        raise
    await _so_lines(d["sales_order_id"], d["lines"], 1)
    return await save("shipments", {**d, "status": "dispatching"}, m, "dispatch", {"status": "dispatched", "carrier": carrier, "tracking_no": (b.get("tracking_no") or d.get("tracking_no") or "").strip(),
                                                                                  "vehicle_no": (b.get("vehicle_no") or "").strip().upper(), "dispatched_at": now(), "stock_issued": [l["line_index"] for l in tracked]})


async def sh_deliver(d, b, m):
    if d["status"] not in {"dispatched", "delivery_failed"}:
        fail(409, "Only dispatched shipments can be delivered")
    who = (b.get("receiver_name") or "").strip()
    if not who:
        fail(422, "Receiver name is required as proof of delivery")
    if b.get("pod_file_id") and not await db.files.find_one({"id": b["pod_file_id"], "tenant_id": tenant(), "uploaded_by": m["user_id"], "is_deleted": False}, {"_id": 1}):
        fail(422, "Proof of delivery must be a file you uploaded")
    return await save("shipments", d, m, "deliver", {"status": "delivered", "delivered_at": now(), "receiver_name": who, "pod_file_id": b.get("pod_file_id")})


async def sh_fail(d, b, m):
    if d["status"] != "dispatched":
        fail(409, "Only dispatched shipments can fail delivery")
    if not (b.get("reason") or "").strip():
        fail(422, "Reason is required")
    return await save("shipments", d, m, "delivery_failed", {"status": "delivery_failed", "attempts": [*d.get("attempts", []), {"at": now(), "reason": b["reason"].strip()}]})


async def sh_redispatch(d, b, m):
    if d["status"] != "delivery_failed":
        fail(409, "Only failed deliveries can be re-attempted")
    return await save("shipments", d, m, "redispatch", {"status": "dispatched", "redispatched_at": now()})


async def sh_return(d, b, m):
    if d["status"] not in {"delivery_failed", "dispatched"}:
        fail(409, "Only undelivered shipments can be returned")
    claimed = await db.shipments.find_one_and_update({"id": d["id"], "status": d["status"], "version": d["version"]}, {"$set": {"status": "returning"}})
    if not claimed:
        fail(409, "Shipment was changed by someone else; reload and retry")
    for l in d["lines"]:
        if l["line_index"] in d.get("stock_issued", []):
            await move_stock(l["item_id"], d["warehouse_id"], l["qty"], "sale_return", d["number"], m)
    await _so_lines(d["sales_order_id"], d["lines"], -1)
    return await save("shipments", {**d, "status": "returning"}, m, "return", {"status": "returned", "returned_at": now(), "return_reason": (b.get("reason") or "").strip()})


async def sh_cancel(d, b, m):
    if d["status"] != "packed":
        fail(409, "Only packed shipments can be cancelled")
    return await save("shipments", d, m, "cancel", {"status": "cancelled"})


ACTIONS.update({("shipments", "dispatch"): sh_dispatch, ("shipments", "deliver"): sh_deliver, ("shipments", "fail_delivery"): sh_fail,
                ("shipments", "redispatch"): sh_redispatch, ("shipments", "return"): sh_return, ("shipments", "cancel"): sh_cancel})
