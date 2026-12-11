# Iteration 17 UI seed/cleanup: TEST_ visitor checked-in with photo + PO with GRN rejects. Usage: python3 it17_ui_seed.py seed|clean
import json
import os
import sys
from datetime import datetime, timedelta, timezone

import requests

sys.path.insert(0, os.path.dirname(__file__))
from conftest import BASE  # noqa: E402
from test_iteration16_reception_integrity import MDB, TEN, img_bytes  # noqa: E402

IST = timezone(timedelta(hours=5, minutes=30))
T = json.load(open("/tmp/tokens.json"))
H = lambda r: {"Authorization": f"Bearer {T[r]['token']}"}
OUT = "/tmp/it17_ui.json"


def seed():
    o = H("operations")
    start = datetime.now(IST)
    r = requests.post(BASE + "/v1/visitors", headers=o, json={"visitor_name": "TEST_it17 UIVisitor", "phone": "+91 90000 00041", "company": "TEST Co", "purpose": "Meeting",
                                                            "host_id": T["member"]["user_id"], "valid_from": start.strftime("%Y-%m-%dT%H:%M"),
                                                            "valid_until": (start + timedelta(hours=6)).strftime("%Y-%m-%dT%H:%M")}).json()
    vid = r["id"]
    v = requests.post(BASE + f"/v1/visitors/{vid}/actions/verify_checkin", headers=o, json={"visual_id_check": True, "no_photo_reason": "TEST", "valid_hours": 12}).json()
    p = requests.post(BASE + f"/reception/visitors/{vid}/print", headers=o, json={"template": "badge"})
    vendor = next(x for x in requests.get(BASE + "/v1/vendors", headers=H("admin")).json()["items"] if x.get("status") == "active")
    wh = requests.get(BASE + "/v1/warehouses", headers=H("admin")).json()["items"][0]
    item = requests.get(BASE + "/v1/items", headers=H("admin"), params={"limit": 5}).json()["items"][0]
    po = requests.post(BASE + "/v1/purchase_orders", headers=o, json={"vendor_id": vendor["id"], "warehouse_id": wh["id"], "lines": [
        {"item_id": item["id"], "description": "TEST_it17 ui line", "qty": 10, "rate": 100, "gst_rate": 18}]}).json()
    requests.post(BASE + f"/v1/purchase_orders/{po['id']}/actions/submit", headers=o, json={})
    g = requests.post(BASE + f"/v1/purchase_orders/{po['id']}/actions/receive", headers=o, json={"quantities": {"0": 6}, "rejected": {"0": 2}, "inspection_note": "TEST_it17 2 cracked"})
    d = {"visitor_id": vid, "pass": v.get("pass_number"), "print": p.status_code, "valid_until": v.get("valid_until"), "checked_in_at": v.get("checked_in_at"),
         "po_id": po["id"], "po_number": po["number"], "grn": g.status_code}
    json.dump(d, open(OUT, "w"))
    print(d)


def clean():
    d = json.load(open(OUT))
    requests.post(BASE + f"/v1/visitors/{d['visitor_id']}/actions/check_out", headers=H("operations"), json={})
    MDB.stock_movements.delete_many({"tenant_id": TEN, "reference": d["po_number"], "type": "purchase_receipt"})
    MDB.purchase_orders.delete_one({"id": d["po_id"]})
    MDB.visitors.delete_one({"id": d["visitor_id"]})
    for vid in json.load(open("/tmp/it17_extra.json")) if os.path.exists("/tmp/it17_extra.json") else []:
        MDB.files.delete_many({"tenant_id": TEN, "visitor_id": vid})
        MDB.visitors.delete_one({"id": vid})
    print("cleaned")


if __name__ == "__main__":
    {"seed": seed, "clean": clean}[sys.argv[1]]()
