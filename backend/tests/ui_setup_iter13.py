# UI setup for iteration 13: creates TEST data and writes ids to /tmp/ui13.json. Run with "clean" arg to delete them.
import json, os, sys, uuid
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
import requests
from dotenv import load_dotenv
from pymongo import MongoClient
load_dotenv("/app/backend/.env")
MDB = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
T = "tistl-demo"
BASE = [l.split("=", 1)[1].strip() for l in open("/app/frontend/.env") if l.startswith("REACT_APP_BACKEND_URL=")][0] + "/api"
tok = json.load(open("/tmp/tokens.json"))
H = lambda r: {"Authorization": f"Bearer {tok[r]['token']}"}
ist = lambda m: (datetime.now(ZoneInfo("Asia/Kolkata")) + timedelta(minutes=m)).strftime("%Y-%m-%dT%H:%M")

if len(sys.argv) > 1 and sys.argv[1] == "clean":
    d = json.load(open("/tmp/ui13.json"))
    org_saved = d.pop("_org")
    ids = [i for v in d.values() for i in v]
    extra = {"tasks": [t["id"] for t in MDB.tasks.find({"tenant_id": T, "related_id": {"$in": ids}})],
             "approvals": [a["id"] for a in MDB.approvals.find({"record_id": {"$in": ids}})],
             "vendor_documents": [x["id"] for x in MDB.vendor_documents.find({"vendor_id": {"$in": d.get("vendors", [])}})],
             "vendor_links": [x["id"] for x in MDB.vendor_links.find({"vendor_id": {"$in": d.get("vendors", [])}})],
             "shipments": [x["id"] for x in MDB.shipments.find({"sales_order_id": {"$in": d.get("sales_orders", [])}})],
             "journals": [i["journal_id"] for i in MDB.invoices.find({"id": {"$in": d.get("invoices", [])}}) if i.get("journal_id")]}
    MDB.stock_movements.delete_many({"tenant_id": T, "item_id": {"$in": d.get("items", [])}})
    for k, v in {**d, **extra}.items():
        if v:
            print(k, MDB[k].delete_many({"tenant_id": T, "id": {"$in": v}}).deleted_count)
    MDB.organizations.update_one({"tenant_id": T}, {"$set": {"einvoice": org_saved}} if org_saved else {"$unset": {"einvoice": ""}})
    sys.exit()

U = uuid.uuid4().hex[:6]
out = {"_org": (MDB.organizations.find_one({"tenant_id": T}) or {}).get("einvoice")}
def mk(role, ent, body):
    r = requests.post(f"{BASE}/v1/{ent}", json=body, headers=H(role)); assert r.status_code in (200, 201), (ent, r.text)
    out.setdefault(ent, []).append(r.json()["id"]); return r.json()
act = lambda role, ent, i, a, b=None: requests.post(f"{BASE}/v1/{ent}/{i}/actions/{a}", json=b or {}, headers=H(role))
v = mk("operations", "vendors", {"name": f"TEST_UIVendor {U}", "email": f"test_uiv_{U}@example.com", "state": "Karnataka", "gst_registration": "registered"})
lk = requests.post(f"{BASE}/vendors/{v['id']}/onboarding-link", json={"send_email": False}, headers=H("operations")).json()
vis = mk("operations", "visitors", {"visitor_name": f"TEST_UIVisitor {U}", "phone": "9000000003", "purpose": "TEST", "host_id": tok["operations"]["user_id"], "valid_from": ist(-10), "valid_until": ist(180)})
code = act("operations", "visitors", vis["id"], "issue_pass").json()["pass_code"]
requests.put(f"{BASE}/einvoice/settings", json={"einvoice_enabled": True, "eway_enabled": True}, headers=H("admin"))
a = mk("admin", "accounts", {"name": f"TEST_UIB2B {U}", "gstin": "29AAACT1234A1Z5", "state": "Karnataka", "address": "1 MG Rd, Bengaluru 560001"})
inv = mk("finance", "invoices", {"account_id": a["id"], "lines": [{"description": "TEST_ui", "qty": 1, "rate": 1000, "gst_rate": 18, "hsn": "998314"}]})
print(act("finance", "invoices", inv["id"], "post").status_code)
draft = mk("finance", "invoices", {"account_id": a["id"], "lines": [{"description": "TEST_ui draft", "qty": 1, "rate": 10, "gst_rate": 18, "hsn": "998314"}]})
it = mk("admin", "items", {"sku": f"TEST-UI-{U}", "name": f"TEST_UIitem {U}", "price": 100, "cost": 50, "hsn": "847130", "gst_rate": 18, "track_stock": True})
wh = MDB.warehouses.find_one({"tenant_id": T}, {"_id": 0, "id": 1})["id"]
requests.post(f"{BASE}/inventory/adjust", json={"item_id": it["id"], "warehouse_id": wh, "qty": 10, "reason": "TEST stock"}, headers=H("admin"))
eq = mk("operations", "equipment", {"name": f"TEST_UIChiller {U}"})
wo = mk("operations", "work_orders", {"equipment_id": eq["id"], "title": f"TEST_UI WO {U}", "wo_type": "breakdown", "checklist": "Check pressure\nCheck belt"})
print(act("operations", "work_orders", wo["id"], "start").status_code)
so = mk("admin", "sales_orders", {"account_id": a["id"], "lines": [{"item_id": it["id"], "description": "TEST_ui", "qty": 4, "rate": 100, "gst_rate": 18}]})
json.dump(out, open("/tmp/ui13.json", "w"))
print(json.dumps({"token": lk["url"].rsplit("/", 1)[1], "code": code, "inv": inv["id"], "draft": draft["id"], "wo": wo["id"], "so": so["id"], "item": it["name"]}))
