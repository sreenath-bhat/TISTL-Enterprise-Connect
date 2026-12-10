# Setup for iteration 12 UI test: creates two bank rule suggestions (accept + dismiss) via API
import json, os, random, string, requests
from datetime import date
BASE = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
t = json.load(open("/tmp/tokens.json"))
H = {"Authorization": f"Bearer {t['finance']['token']}"}
out = {}
for tag in ("ACC", "DIS"):
    w = "QUOKKA" + tag + "".join(random.choice(string.ascii_uppercase) for _ in range(5))
    d = date.today().isoformat()
    csv = "date,description,amount,reference\n" + "".join(f"{d},NEFT {w} SERVICES {i}x,-{300 + i},TESTUI{w}{i}\n" for i in range(4))
    r = requests.post(BASE + "/bank/import", json={"csv": csv}, headers=H); r.raise_for_status()
    lines = sorted(requests.get(BASE + "/v1/bank_lines", params={"search": w, "limit": 50}, headers=H).json()["items"], key=lambda x: x["reference"])
    s = None
    for ln in lines[:3]:
        s = requests.post(BASE + f"/bank/lines/{ln['id']}/book", json={"account_code": "5300"}, headers=H).json()["rule_suggestion"]
    out[tag] = {"word": w, "key": s["key"] if s else None, "lines": [x["id"] for x in lines], "sugg": s}
json.dump(out, open("/tmp/bank_sugg.json", "w"))
print(json.dumps({k: (v["word"], v["key"]) for k, v in out.items()}))
