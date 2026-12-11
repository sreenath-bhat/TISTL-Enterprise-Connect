# Ad-hoc: daily cron generates preventive WO from a TEST maintenance plan and vehicle renewal tasks. Cleans up its TEST data.
import json, os, time, uuid
from datetime import date, timedelta
import requests
from dotenv import load_dotenv
from pymongo import MongoClient
load_dotenv("/app/backend/.env")
MDB = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
BASE = [l.split("=", 1)[1].strip() for l in open("/app/frontend/.env") if l.startswith("REACT_APP_BACKEND_URL=")][0] + "/api"
tok = json.load(open("/tmp/tokens.json"))
H = lambda r: {"Authorization": f"Bearer {tok[r]['token']}"}
U = uuid.uuid4().hex[:6]
created = {"equipment": [], "maintenance_plans": [], "work_orders": [], "vehicles": [], "tasks": []}
try:
    eq = requests.post(BASE + "/v1/equipment", json={"name": f"TEST_Pump {U}"}, headers=H("operations")).json(); created["equipment"].append(eq["id"])
    p = requests.post(BASE + "/v1/maintenance_plans", json={"equipment_id": eq["id"], "title": f"TEST_PM {U}", "frequency_days": 30, "next_due": date.today().isoformat(),
                                                           "checklist": "Oil\nBelt"}, headers=H("operations")).json(); created["maintenance_plans"].append(p["id"])
    v = requests.post(BASE + "/v1/vehicles", json={"registration_no": f"KA09Z{U[:4].upper()}", "vehicle_type": "car", "puc_until": (date.today() + timedelta(days=5)).isoformat()},
                      headers=H("operations")).json(); created["vehicles"].append(v["id"])
    sec = [l.split("=", 1)[1].strip().strip('"') for l in open("/app/backend/.env") if l.startswith("WEBHOOK_CRON_SECRET=")][0]
    r = requests.post(BASE + "/cron/daily-ops", headers={"Authorization": f"Bearer {sec}", "x-webhook-id": f"test-{U}"}, timeout=60)
    print("cron", r.status_code, r.text[:200])
    for _ in range(30):
        time.sleep(3)
        wos = list(MDB.work_orders.find({"plan_id": p["id"]}, {"_id": 0}))
        tasks = list(MDB.tasks.find({"related_id": v["id"]}, {"_id": 0}))
        if wos and tasks:
            break
    print("WOs:", [(w["number"], w["wo_type"], w["due_date"], w["checklist"]) for w in wos])
    print("plan next_due:", MDB.maintenance_plans.find_one({"id": p["id"]})["next_due"])
    print("vehicle tasks:", [t["title"] for t in tasks])
    created["work_orders"] += [w["id"] for w in wos]; created["tasks"] += [t["id"] for t in tasks]
    # second cron run must not duplicate
    r = requests.post(BASE + "/cron/daily-ops", headers={"Authorization": f"Bearer {sec}", "x-webhook-id": f"test2-{U}"}, timeout=60)
    time.sleep(15)
    print("after 2nd run WOs:", MDB.work_orders.count_documents({"plan_id": p["id"]}), "tasks:", MDB.tasks.count_documents({"related_id": v["id"]}))
    created["work_orders"] += [w["id"] for w in MDB.work_orders.find({"plan_id": p["id"]})]; created["tasks"] += [t["id"] for t in MDB.tasks.find({"related_id": v["id"]})]
    seed = MDB.vehicles.find_one({"registration_no": "KA01AB4521"}, {"_id": 0, "id": 1, "reminded": 1})
    print("seeded vehicle reminded:", seed and seed.get("reminded"), "tasks:", MDB.tasks.count_documents({"related_id": (seed or {}).get("id")}))
finally:
    for k, ids in created.items():
        if ids:
            MDB[k].delete_many({"id": {"$in": ids}})
    print("cleaned", {k: len(v) for k, v in created.items()})
