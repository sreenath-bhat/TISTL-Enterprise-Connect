# Helper (not a test): creates TEST_ data for iteration-2 UI checks, prints ids as JSON
import json
import subprocess
import sys
import uuid
from datetime import datetime, timedelta, timezone

import requests

subprocess.run([sys.executable, "/app/scripts/clerk_tokens.py", "--ticket"], capture_output=True)
T = json.load(open("/tmp/tokens.json"))
url = [l.split("=", 1)[1].strip() for l in open("/app/frontend/.env") if l.startswith("REACT_APP_BACKEND_URL=")][0] + "/api"
U = uuid.uuid4().hex[:5]
TODAY = (datetime.now(timezone.utc) + timedelta(hours=5, minutes=30)).date().isoformat()


def cl(role):
    s = requests.Session()
    s.headers["Authorization"] = f"Bearer {T[role]['token']}"
    return s


a, o, m, s = cl("admin"), cl("operations"), cl("member"), cl("support")
acc = a.get(f"{url}/v1/accounts?limit=1").json()["items"][0]
prj = o.post(f"{url}/v1/projects", json={"name": f"TEST_UIPrj {U}", "account_id": acc["id"], "rate": 1800}).json()
ts = m.post(f"{url}/v1/timesheets", json={"project_id": prj["id"], "date": TODAY, "hours": 2, "notes": "TEST_ui"}).json()
m.post(f"{url}/v1/timesheets/{ts['id']}/actions/submit", json={})
print(o.post(f"{url}/v1/timesheets/{ts['id']}/actions/approve", json={}).status_code, file=sys.stderr)
deal = a.post(f"{url}/v1/deals", json={"name": f"TEST_UIDeal {U}", "account_id": acc["id"], "amount": 1234}).json()
tk = m.post(f"{url}/v1/tickets", json={"subject": f"TEST_UITicket {U}", "priority": "medium", "description": "TEST ui ticket"}).json()
print(json.dumps({"project": prj["id"], "deal": deal["number"], "deal_id": deal["id"], "ticket": tk["id"], "ts": ts["id"], "U": U}))
