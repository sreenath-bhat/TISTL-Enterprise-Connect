import json
import os
import sys
import urllib.error
import urllib.request

from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")
SK = os.environ["CLERK_SECRET_KEY"]
USERS = {"admin": "ec.admin+clerk_test@example.com", "hr": "ec.hr+clerk_test@example.com", "finance": "ec.finance+clerk_test@example.com",
         "sales": "ec.sales+clerk_test@example.com", "operations": "ec.ops+clerk_test@example.com",
         "support": "ec.support+clerk_test@example.com", "member": "ec.member+clerk_test@example.com"}


def bapi(path, body=None, method="POST"):
    req = urllib.request.Request("https://api.clerk.com/v1" + path, data=json.dumps(body).encode() if body is not None else None, method=method,
                                 headers={"Authorization": "Bearer " + SK, "Content-Type": "application/json", "User-Agent": "emergent-test"})
    return json.load(urllib.request.urlopen(req))


db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
out = {}
for role, email in USERS.items():
    found = bapi(f"/users?email_address={urllib.request.quote(email)}", method="GET")
    user = found[0] if found else bapi("/users", {"email_address": [email], "password": "Test-pass-12345!", "skip_password_checks": True,
                                                  "first_name": role.capitalize(), "last_name": "Tester"})
    db.users.update_one({"user_id": user["id"]}, {"$set": {"role": role, "env": "preview", "email": email, "name": f"{role.capitalize()} Tester",
                                                           "status": "active", "tenant_id": "tistl-demo", "is_super": role == "admin"}}, upsert=True)
    session = bapi("/sessions", {"user_id": user["id"]})
    tok = bapi(f"/sessions/{session['id']}/tokens", {"expires_in_seconds": 3600})["jwt"]
    entry = {"user_id": user["id"], "email": email, "token": tok}
    if "--ticket" in sys.argv:
        entry["ticket"] = bapi("/sign_in_tokens", {"user_id": user["id"], "expires_in_seconds": 3600})["token"]
    out[role] = entry
json.dump(out, open("/tmp/tokens.json", "w"), indent=1)
print("ok", list(out))
