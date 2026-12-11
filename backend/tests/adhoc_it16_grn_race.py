# Iteration 16 probe: concurrent goods receipts on one PO — does the losing (409) request still move stock?
import json
import os
from concurrent.futures import ThreadPoolExecutor

import requests
from dotenv import load_dotenv
from pymongo import MongoClient

from conftest import BASE

load_dotenv("/app/backend/.env")
MDB = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
T = json.load(open("/tmp/tokens.json"))
o = {"Authorization": f"Bearer {T['operations']['token']}"}
vendor = next(v for v in requests.get(BASE + "/v1/vendors", headers=o).json()["items"] if v.get("status") == "active")
wh = requests.get(BASE + "/v1/warehouses", headers=o).json()["items"][0]
item = requests.get(BASE + "/v1/items", headers=o, params={"limit": 5}).json()["items"][0]
po = requests.post(BASE + "/v1/purchase_orders", headers=o, json={"vendor_id": vendor["id"], "warehouse_id": wh["id"], "lines": [
    {"item_id": item["id"], "description": "TEST_it16race", "qty": 5, "rate": 10, "gst_rate": 18}]}).json()
requests.post(BASE + f"/v1/purchase_orders/{po['id']}/actions/submit", headers=o, json={})
try:
    with ThreadPoolExecutor(4) as ex:
        rs = list(ex.map(lambda _: requests.post(BASE + f"/v1/purchase_orders/{po['id']}/actions/receive", headers=o, json={"quantities": {"0": 5}}), range(4)))
    print("codes", sorted(r.status_code for r in rs))
    moves = [m["qty"] for m in MDB.stock_movements.find({"reference": po["number"], "tenant_id": "tistl-demo"})]
    print("stock movements", moves, "total", sum(moves), "accepted on PO", MDB.purchase_orders.find_one({"id": po["id"]})["lines"][0].get("accepted_qty"))
finally:
    MDB.stock_movements.delete_many({"reference": po["number"], "tenant_id": "tistl-demo", "type": "purchase_receipt"})
    MDB.purchase_orders.delete_one({"id": po["id"]})
