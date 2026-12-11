# Iteration 16 UI setup: creates a TEST_ approved PO (2 lines) and a TEST_ host invite; prints ids to /tmp/it16_ui.json
import json
from datetime import datetime, timedelta, timezone

import requests
from conftest import BASE

T = json.load(open("/tmp/tokens.json"))
H = {r: {"Authorization": f"Bearer {v['token']}"} for r, v in T.items()}
IST = timezone(timedelta(hours=5, minutes=30))
o = H["operations"]
vendor = next(v for v in requests.get(BASE + "/v1/vendors", headers=o).json()["items"] if v.get("status") == "active")
wh = requests.get(BASE + "/v1/warehouses", headers=o).json()["items"][0]
item = requests.get(BASE + "/v1/items", headers=o, params={"limit": 5}).json()["items"][0]
po = requests.post(BASE + "/v1/purchase_orders", headers=o, json={"vendor_id": vendor["id"], "warehouse_id": wh["id"], "lines": [
    {"item_id": item["id"], "description": "TEST_it16ui line A", "qty": 10, "rate": 50, "gst_rate": 18},
    {"description": "TEST_it16ui line B", "qty": 4, "rate": 20, "gst_rate": 18}]}).json()
print(requests.post(BASE + f"/v1/purchase_orders/{po['id']}/actions/submit", headers=o, json={}).json()["status"])
m = H["member"]
s = datetime.now(IST)
v = requests.post(BASE + "/v1/visitors", headers=m, json={"visitor_name": "TEST_it16ui Invitee", "phone": "+91 90000 44444", "purpose": "Interview",
                                                         "host_id": T["member"]["user_id"], "valid_from": s.strftime("%Y-%m-%dT%H:%M"),
                                                         "valid_until": (s + timedelta(hours=5)).strftime("%Y-%m-%dT%H:%M")}).json()
inv = requests.post(BASE + f"/v1/visitors/{v['id']}/actions/send_invite", headers=m, json={"send_email": False, "origin": ""}).json()
out = {"po_id": po["id"], "po_number": po["number"], "visitor_id": v["id"], "invite": inv["invite_url"].rsplit("/", 1)[1]}
json.dump(out, open("/tmp/it16_ui.json", "w"))
print(out)
