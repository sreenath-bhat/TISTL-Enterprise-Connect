# Ad-hoc probes for iteration 12 (ITC in GSTR-3B from a posted bill, vendor self-approval). Cleans up its own records.
import json, os, uuid
from datetime import date
import requests
from dotenv import load_dotenv
load_dotenv("/app/backend/.env")
from pymongo import MongoClient
MDB = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
BASE = [l.split("=", 1)[1].strip() for l in open("/app/frontend/.env") if l.startswith("REACT_APP_BACKEND_URL=")][0] + "/api"
tok = json.load(open("/tmp/tokens.json"))
H = {r: {"Authorization": f"Bearer {v['token']}"} for r, v in tok.items()}
P = date.today().strftime("%Y-%m")
made = {"bills": [], "journals": [], "vendors": [], "approvals": []}
try:
    g0 = requests.get(f"{BASE}/compliance/gst-returns/gstr3b", params={"period": P}, headers=H["finance"]).json()
    v = MDB.vendors.find_one({"tenant_id": "tistl-demo", "status": "active", "gstin": {"$regex": "^[0-9]{2}[A-Z]{5}"}}, {"_id": 0, "id": 1, "name": 1, "gstin": 1, "state": 1})
    print("vendor", v)
    r = requests.post(f"{BASE}/v1/bills", json={"vendor_id": v["id"], "date": date.today().isoformat(), "vendor_ref": "TEST_" + uuid.uuid4().hex[:5],
                                              "lines": [{"description": "TEST part", "qty": 1, "rate": 1000, "gst_rate": 18}]}, headers=H["finance"])
    print("bill create", r.status_code, r.text[:200])
    b = r.json(); made["bills"].append(b["id"])
    r = requests.post(f"{BASE}/v1/bills/{b['id']}/actions/post", json={}, headers=H["finance"])
    print("post", r.status_code, r.text[:150])
    jb = MDB.bills.find_one({"id": b["id"]}, {"_id": 0, "journal_id": 1, "igst": 1, "cgst": 1, "sgst": 1, "status": 1})
    print("bill", jb)
    if jb.get("journal_id"): made["journals"].append(jb["journal_id"])
    g1 = requests.get(f"{BASE}/compliance/gst-returns/gstr3b", params={"period": P}, headers=H["finance"]).json()
    print("ITC before", g0["itc"], "after", g1["itc"], "bills", g0["bills"], g1["bills"])
    print("payable before", g0["cash_payable"], "after", g1["cash_payable"])
    # vendor self-approval: finance creates + submits, then approves own
    U = uuid.uuid4().hex[:5]
    vb = {"name": f"TEST_Self {U}", "gst_registration": "unregistered", "pan": "ABCDE1234F", "contact_person": "x", "email": f"t{U}@example.com", "phone": "9",
          "address_line1": "a", "city": "b", "state": "Karnataka", "pincode": "560001", "bank_account_name": "x", "bank_account_number": "1234567", "bank_ifsc": "HDFC0001234"}
    r = requests.post(f"{BASE}/v1/vendors", json=vb, headers=H["finance"]); vv = r.json(); made["vendors"].append(vv["id"])
    print("unreg checklist", [i["key"] for i in requests.get(f"{BASE}/vendors/{vv['id']}/onboarding", headers=H["finance"]).json()["items"]])
    MDB.vendor_documents.insert_many([{"id": f"TEST_{U}_{t}", "tenant_id": "tistl-demo", "vendor_id": vv["id"], "doc_type": t, "status": "active", "file_id": "x"} for t in ("pan_card", "cancelled_cheque")])
    r = requests.post(f"{BASE}/v1/vendors/{vv['id']}/actions/submit", json={}, headers=H["finance"]); print("submit", r.status_code)
    ap = MDB.approvals.find_one({"record_id": vv["id"]}, {"_id": 0, "id": 1, "requested_by": 1}); made["approvals"].append(ap["id"])
    r = requests.post(f"{BASE}/approvals/{ap['id']}/approve", json={"comment": "ok"}, headers=H["finance"]); print("self-approve by submitter", r.status_code, r.text[:150])
    r = requests.post(f"{BASE}/approvals/{ap['id']}/approve", json={"comment": "ok"}, headers=H["operations"]); print("ops approve", r.status_code, r.text[:120])
finally:
    MDB.vendor_documents.delete_many({"id": {"$regex": "^TEST_"}, "vendor_id": {"$in": made["vendors"]}})
    for k, ids in made.items():
        if ids: MDB[k].delete_many({"id": {"$in": ids}})
    print("cleaned", made)
