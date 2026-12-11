# Ad-hoc probes for iteration 13 edge cases (creates TEST data, cleans by id).
import json, os, uuid
from datetime import datetime, timedelta, date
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
ist = lambda m=0: (datetime.now(ZoneInfo("Asia/Kolkata")) + timedelta(minutes=m)).strftime("%Y-%m-%dT%H:%M")
U = uuid.uuid4().hex[:6]
C = {}
def mk(role, ent, body):
    r = requests.post(f"{BASE}/v1/{ent}", json=body, headers=H(role))
    if r.status_code in (200, 201):
        C.setdefault(ent, []).append(r.json()["id"])
    return r
act = lambda role, ent, i, a, b=None: requests.post(f"{BASE}/v1/{ent}/{i}/actions/{a}", json=b or {}, headers=H(role))
try:
    v = mk("sales", "visitors", {"visitor_name": f"TEST_P {U}", "phone": "9", "purpose": "x", "host_id": tok["operations"]["user_id"], "valid_from": ist(60), "valid_until": ist(120)}).json()
    print("creator(sales) GET own-created visit for other host:", requests.get(f"{BASE}/v1/visitors/{v['id']}", headers=H("sales")).status_code)
    print("creator(sales) cancel:", act("sales", "visitors", v["id"], "cancel").status_code)
    print("host(ops) sees:", requests.get(f"{BASE}/v1/visitors/{v['id']}", headers=H("operations")).status_code)
    res = mk("operations", "resources", {"name": f"TEST_R {U}", "resource_type": "desk"}).json()
    now = ist()
    hour = now[:14] + "00"
    r = mk("member", "bookings", {"resource_id": res["id"], "start_at": hour, "end_at": now[:11] + f"{int(now[11:13])+1:02d}:00" if int(now[11:13]) < 23 else hour, "purpose": "TEST"})
    print(f"booking starting {hour} (now {now}):", r.status_code, r.text[:120])
    r = mk("member", "bookings", {"resource_id": res["id"], "start_at": "2027-01-05T10:00", "end_at": "2027-01-05T09:00", "purpose": "TEST"})
    print("end before start:", r.status_code)
    r = mk("member", "bookings", {"resource_id": res["id"], "start_at": "garbage", "end_at": "2027-01-05T09:00", "purpose": "TEST"})
    print("garbage start:", r.status_code)
    r = requests.get(f"{BASE}/resources/{res['id']}/schedule", params={"day": "bad"}, headers=H("member"))
    print("schedule bad day:", r.status_code)
    r = requests.get(f"{BASE}/field/day-route", params={"date": "2030-01-01"}, headers=H("member"), timeout=60)
    print("empty day route:", r.status_code, {k: r.json().get(k) for k in ("stops", "finish", "total_km", "source")} if r.ok else r.text[:100])
    r = requests.get(f"{BASE}/field/day-route", params={"date": date.today().isoformat(), "onsite": "abc"}, headers=H("operations"), timeout=60)
    print("onsite=abc:", r.status_code)
    r = mk("member", "trips", {"vehicle_id": "nope", "purpose": "x", "from_place": "a", "to_place": "b", "planned_start": ist(60)})
    print("trip bad vehicle:", r.status_code)
    r = requests.post(f"{BASE}/vendors/nope/onboarding-link", json={}, headers=H("operations"))
    print("link unknown vendor:", r.status_code)
    r = requests.put(f"{BASE}/einvoice/settings", json={"eway_threshold": "abc"}, headers=H("admin"))
    print("threshold abc:", r.status_code)
    r = requests.post(f"{BASE}/v1/material_passes", json={"item_description": "x", "qty": "abc", "direction": "out"}, headers=H("operations"))
    print("material qty abc:", r.status_code)
    r = act("operations", "material_passes", "nope", "record_return", {"qty": "x"})
    print("return bad id:", r.status_code)
finally:
    ids = [i for v in C.values() for i in v]
    for k, v in C.items():
        MDB[k].delete_many({"tenant_id": T, "id": {"$in": v}})
    print("cleaned", {k: len(v) for k, v in C.items()})
