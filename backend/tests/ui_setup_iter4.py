# Iteration 4 UI setup: member TEST ticket with a support internal note; prints ids + tickets
import json
import requests
from conftest import BASE

T = json.load(open("/tmp/tokens.json"))
h = lambda r: {"Authorization": f"Bearer {T[r]['token']}"}
t = requests.post(BASE + "/v1/tickets", json={"subject": "TEST_it4 UI ticket", "priority": "low", "description": "TEST"}, headers=h("member")).json()
requests.post(BASE + f"/v1/tickets/{t['id']}/actions/reply", json={"message": "TEST_IT4_UI_SECRET", "internal": True}, headers=h("support"))
requests.post(BASE + f"/v1/tickets/{t['id']}/actions/reply", json={"message": "TEST_it4 UI public"}, headers=h("support"))
json.dump({"id": t["id"], "member": T["member"]["ticket"], "support": T["support"]["ticket"]}, open("/tmp/ui4.json", "w"))
print(t["id"])
