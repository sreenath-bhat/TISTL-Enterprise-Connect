# Release B UI test data seed/cleanup (iteration 18). Usage: python3 tests/it18_ui_seed.py seed|clean  -> /tmp/it18.json
import json
import os
import sys
import uuid
from datetime import date, timedelta

import requests
from dotenv import load_dotenv
from pymongo import MongoClient

sys.path.insert(0, os.path.dirname(__file__))
from conftest import BASE  # noqa: E402

load_dotenv("/app/backend/.env")
MDB = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
TEN = "tistl-demo"
T = json.load(open("/tmp/tokens.json"))
OUT = "/tmp/it18.json"


def h(role):
    return {"Authorization": f"Bearer {T[role]['token']}"}


def post(role, p, body):
    r = requests.post(BASE + p, json=body, headers=h(role), timeout=30)
    assert r.status_code in (200, 201), (p, r.status_code, r.text)
    return r.json()


def seed():
    U = uuid.uuid4().hex[:5]
    d = {"U": U, "made": {}}
    org = MDB.organizations.find_one({"tenant_id": TEN}, {"_id": 0, "support": 1, "reception": 1})
    d["orig_reception"] = org.get("reception")
    rs = requests.get(BASE + "/reception/settings", headers=h("admin"), timeout=30).json()
    requests.put(BASE + "/reception/settings", json={"host_approval": "none", "require_photo": True}, headers=h("admin"), timeout=30)
    r = requests.post(f"{BASE}/public/reception/{rs['site_token']}/register", json={"visitor_name": f"TEST Arrive {U}", "phone": "9876500011", "company": "Acme",
                                                                                 "purpose": "Demo", "host_id": T["member"]["user_id"]}, timeout=30)
    assert r.status_code in (200, 201), r.text
    v = MDB.visitors.find_one({"number": r.json()["reference"], "tenant_id": TEN})
    requests.post(f"{BASE}/public/reception/photo/{r.json()['reg_token']}/skip", json={"reason": "camera broken"}, timeout=30)
    d["visitor_id"] = v["id"]
    post("operations", f"/v1/visitors/{v['id']}/actions/verify_checkin", {"visual_id_check": True, "no_photo_reason": "camera broken", "id_type": "Aadhaar", "id_last4": "1234"})
    doj = (date.today() - timedelta(days=int(365.25 * 6) + 5)).isoformat()
    emp = post("hr", "/v1/employees", {"name": f"TEST Leaver {U}", "email": f"test.leaver.{U}@example.com", "ctc_annual": 1200000, "date_of_joining": doj, "manager_email": "nobody@example.com"})
    d["emp_id"], d["emp_name"] = emp["id"], emp["name"]
    acc = MDB.accounts.find_one({"tenant_id": TEN, "is_deleted": {"$ne": True}})["id"]
    p = post("operations", "/v1/projects", {"name": f"TEST Proj {U}", "budget": 100000, "end_date": "2027-03-31", "customer_acceptance_required": True, "account_id": acc})
    ms = post("operations", "/v1/project_milestones", {"project_id": p["id"], "name": f"TEST M1 {U}", "amount": 25000})
    d["project_id"], d["ms_id"] = p["id"], ms["id"]
    t = post("member", "/v1/tickets", {"subject": f"TEST SLA {U}", "priority": "low"})
    d["ticket_id"] = t["id"]
    json.dump(d, open(OUT, "w"), default=str)
    print(json.dumps(d, default=str))


def clean():
    d = json.load(open(OUT))
    U = d["U"]
    MDB.organizations.update_one({"tenant_id": TEN}, {"$set": {"reception": d["orig_reception"]}})
    exits = list(MDB.employee_exits.find({"tenant_id": TEN, "employee_id": d["emp_id"]}))
    runs = list(MDB.payroll_runs.find({"tenant_id": TEN, "month": "2016-05"}))
    jids = [x.get(k) for x in exits + runs for k in ("journal_id", "payment_journal_id", "accrual_journal_id") if x.get(k)]
    MDB.journals.delete_many({"tenant_id": TEN, "id": {"$in": jids}})
    MDB.payslips.delete_many({"run_id": {"$in": [r["id"] for r in runs]}})
    MDB.payroll_runs.delete_many({"tenant_id": TEN, "id": {"$in": [r["id"] for r in runs]}})
    MDB.employee_exits.delete_many({"tenant_id": TEN, "id": {"$in": [x["id"] for x in exits]}})
    MDB.employees.delete_many({"tenant_id": TEN, "id": d["emp_id"]})
    inv = [m.get("invoice_id") for m in MDB.project_milestones.find({"project_id": d["project_id"]}) if m.get("invoice_id")]
    MDB.invoices.delete_many({"tenant_id": TEN, "id": {"$in": inv}})
    MDB.project_milestones.delete_many({"tenant_id": TEN, "project_id": d["project_id"]})
    MDB.project_changes.delete_many({"tenant_id": TEN, "project_id": d["project_id"]})
    MDB.projects.delete_many({"tenant_id": TEN, "id": d["project_id"]})
    MDB.tickets.delete_many({"tenant_id": TEN, "id": d["ticket_id"]})
    MDB.visitors.delete_many({"tenant_id": TEN, "id": {"$in": [d["visitor_id"], d.get("visitor2_id")]}})
    MDB.alerts.delete_many({"tenant_id": TEN, "title": {"$regex": U}})
    print("cleaned", len(exits), "exits", len(runs), "runs")


if __name__ == "__main__":
    seed() if sys.argv[1] == "seed" else clean()
