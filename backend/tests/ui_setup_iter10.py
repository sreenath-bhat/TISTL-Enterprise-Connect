# Iteration 10 UI setup/cleanup: creates TEST_ PO→bill with match exception and a TEST_ milestone; `--cleanup` removes by recorded ids.
import json
import os
import sys
import uuid

import requests
from dotenv import load_dotenv
from pymongo import MongoClient

sys.path.insert(0, "/app/backend/tests")
from conftest import BASE  # noqa: E402

load_dotenv("/app/backend/.env")
MDB = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
OUT = "/tmp/ui10.json"

if "--cleanup" in sys.argv:
    d = json.load(open(OUT))
    for extra, coll in (("/tmp/ui10_cn.txt", "credit_notes"), ("/tmp/ui10_claim.txt", "expense_claims")):
        if os.path.exists(extra):
            d["created"].setdefault(coll, []).append(open(extra).read().strip())
    files = [c.get("file_id") for c in MDB.expense_claims.find({"id": {"$in": d["created"].get("expense_claims", [])}})]
    MDB.files.delete_many({"id": {"$in": [f for f in files if f]}})
    jids = [x.get("journal_id") for coll, ids in d["created"].items() for x in MDB[coll].find({"id": {"$in": ids}}, {"journal_id": 1}) if x.get("journal_id")]
    MDB.journals.delete_many({"id": {"$in": jids}})
    for coll, ids in d["created"].items():
        MDB[coll].delete_many({"id": {"$in": ids}})
    MDB.bank_lines.delete_many({"description": {"$in": ["TEST_ui10 charges", "TEST_ui10 credit"]}, "tenant_id": "tistl-demo", "status": "unmatched"})
    print("cleaned", {k: len(v) for k, v in d["created"].items()})
    sys.exit()

T = json.load(open("/tmp/tokens.json"))
H = lambda r: {"Authorization": f"Bearer {T[r]['token']}"}
TOK = "TEST_ui10_" + uuid.uuid4().hex[:4]
cr = {"purchase_orders": [], "bills": [], "project_milestones": [], "invoices": []}
get = lambda r, p, **k: requests.get(BASE + p, headers=H(r), **k).json()
post = lambda r, p, b=None: requests.post(BASE + p, headers=H(r), json=b or {})
vendor = get("admin", "/v1/vendors")["items"][0]
wh = get("admin", "/v1/warehouses")["items"][0]
proj = [p for p in get("admin", "/v1/projects", params={"limit": 100})["items"] if p.get("account_id")][0]
po = post("operations", "/v1/purchase_orders", {"vendor_id": vendor["id"], "warehouse_id": wh["id"], "lines": [{"description": f"{TOK} cable", "qty": 3, "rate": 1000, "gst_rate": 18}]}).json()
cr["purchase_orders"].append(po["id"])
post("operations", f"/v1/purchase_orders/{po['id']}/actions/submit")
post("operations", f"/v1/purchase_orders/{po['id']}/actions/receive", {"quantities": {"0": 1}})
bid = post("operations", f"/v1/purchase_orders/{po['id']}/actions/bill").json()["bill_id"]
cr["bills"].append(bid)
bill = get("finance", f"/v1/bills/{bid}")
requests.patch(BASE + f"/v1/bills/{bid}", headers=H("finance"), json={"lines": [{**bill["lines"][0], "qty": 2}], "version": bill.get("version")})
ms = post("admin", "/v1/project_milestones", {"project_id": proj["id"], "name": f"{TOK} phase 1", "amount": 25000}).json()
cr["project_milestones"].append(ms["id"])
json.dump({"tok": TOK, "bill_id": bid, "project_id": proj["id"], "milestone_id": ms["id"], "created": cr}, open(OUT, "w"))
print(json.dumps({"tok": TOK, "bill_id": bid, "project_id": proj["id"], "milestone_id": ms["id"]}))
