# Iteration 9: retest of iteration 8 fixes - cron daily-ops, system-assigned tasks, approval same-user guard,
# SSO public/own-domain rules, library document published-version visibility, finance self-settle.
import io
import time
import uuid
from datetime import date, timedelta

import pytest
import requests
from dotenv import dotenv_values
from pymongo import MongoClient

from conftest import BASE

ENV = dotenv_values("/app/backend/.env")
MDB = MongoClient(ENV["MONGO_URL"])[ENV["DB_NAME"]]
CREATED = []
TAG = uuid.uuid4().hex[:6]
D = lambda n: (date.today() + timedelta(days=n)).isoformat()  # noqa: E731
PNG = bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010806000000"
                    "1f15c4890000000d49444154789c6360000002000154a24f5d0000000049454e44ae426082")


def track(coll, rid):
    CREATED.append((coll, rid))
    return rid


@pytest.fixture(scope="module", autouse=True)
def cleanup():
    snap = {t["id"]: t for t in MDB.tasks.find({"tenant_id": "tistl-demo", "assignee_id": "system"}, {"_id": 0})}
    yield
    ids = {}
    for coll, rid in CREATED:
        ids.setdefault(coll, []).append(rid)
    rec = [r for v in ids.values() for r in v]
    for coll, v in ids.items():
        MDB[coll].delete_many({"id": {"$in": v}})
    MDB.approvals.delete_many({"record_id": {"$in": rec}})
    MDB.doc_acks.delete_many({"document_id": {"$in": rec}})
    # restore seeded system tasks we started/completed
    for tid, t in snap.items():
        MDB.tasks.replace_one({"id": tid}, t)
    MDB.organizations.update_one({"tenant_id": "tistl-demo"}, {"$unset": {"sso": ""}})


def upload(cl, name="TEST_r.png", data=PNG, ctype="image/png"):
    r = cl.s.post(BASE + "/files", files={"file": (name, io.BytesIO(data), ctype)}, timeout=30)
    assert r.status_code == 201, r.text
    return track("files", r.json()["file_id"])


def create(cl, entity, body, code=201):
    r = cl.post(f"/v1/{entity}", body)
    assert r.status_code == code, f"{entity}: {r.status_code} {r.text}"
    if code == 201:
        track(entity, r.json()["id"])
    return r.json()


def act(cl, entity, rid, action, body=None):
    return cl.post(f"/v1/{entity}/{rid}/actions/{action}", body or {})


def pending(cl, rid):
    return next(a for a in cl.get("/approvals").json() if a["record_id"] == rid)


def claim(cl, amount=12000):
    f = upload(cl)
    e = create(cl, "expense_claims", {"kind": "claim", "category": "travel", "amount": amount, "date": D(0), "purpose": "TEST_trip", "file_id": f})
    a = "submit_explained" if e.get("fraud_flags") else "submit"  # Iteration 11 duplicate check
    assert act(cl, "expense_claims", e["id"], a, {"explanation": "TEST distinct trip"}).status_code == 200
    return e


# FIX 1: cron daily-ops
class TestCron:
    def test_daily_ops_runs_and_creates_renewal_task(self):
        ct = MDB.contracts.find_one({"tenant_id": "tistl-demo", "title": "Annual maintenance & support"}, {"_id": 0})
        assert ct, "seed contract missing"
        had_task = ct.get("renewal_task_id")
        rid = f"TEST_{TAG}"
        h = {"Authorization": f"Bearer {ENV['WEBHOOK_CRON_SECRET']}", "x-webhook-id": rid}
        r = requests.post(f"{BASE}/cron/daily-ops", headers=h, timeout=30)
        assert r.status_code == 200 and r.json() == {"ok": True}
        run = None
        for _ in range(20):
            run = MDB.cron_runs.find_one({"_id": rid})
            if run and run.get("result"):
                break
            time.sleep(1)
        MDB.cron_runs.delete_one({"_id": rid})
        assert run and run.get("result"), f"cron_runs.result not written: {run}"
        res = run["result"]
        assert "contracts_error" not in res, res
        ct2 = MDB.contracts.find_one({"id": ct["id"]}, {"_id": 0})
        assert ct2.get("renewal_task_id"), "renewal task not created"
        t = MDB.tasks.find_one({"id": ct2["renewal_task_id"]}, {"_id": 0})
        assert t and t["title"].startswith("Renewal due") and t["priority"] == "high"
        pytest.renewal = (t, had_task, res)
        print("cron result", res, "renewal assignee", repr(t.get("assignee_id")))

    def test_escalated_not_reescalated(self, c):
        # approval with escalate_at in the past and level role finance -> escalates to admin once
        aid = track("approvals", f"TEST_ap_{TAG}")
        MDB.approvals.insert_one({"id": aid, "tenant_id": "tistl-demo", "entity": "expense_claims", "record_id": aid, "title": "TEST_esc",
                                  "approver_role": "finance", "status": "pending", "levels": ["finance"], "level": 0, "steps": [],
                                  "escalated": False, "escalate_at": "2000-01-01T00:00:00+00:00", "requested_by": "x", "created_at": "2000"})
        h = {"Authorization": f"Bearer {ENV['WEBHOOK_CRON_SECRET']}"}
        for i in range(2):
            rid = f"TEST_{TAG}_{i}"
            requests.post(f"{BASE}/cron/daily-ops", headers={**h, "x-webhook-id": rid}, timeout=30)
            for _ in range(20):
                run = MDB.cron_runs.find_one({"_id": rid})
                if run and run.get("result"):
                    break
                time.sleep(1)
            MDB.cron_runs.delete_one({"_id": rid})
        a = MDB.approvals.find_one({"id": aid})
        MDB.approvals.delete_one({"id": aid})
        assert a["approver_role"] == "admin" and a["escalated"] is True
        assert sum(1 for s in a["steps"] if s.get("decision") == "escalated") == 1


# FIX 2: system-assigned tasks can be started/completed/edited
class TestSystemTasks:
    @pytest.mark.parametrize("rec", ["none", "weekly"])
    def test_start_complete_edit_system_task(self, c, rec):
        a = c["admin"]
        t = create(a, "tasks", {"title": f"TEST_sys_{rec}", "recurrence": rec, "due_date": D(1)})
        MDB.tasks.update_one({"id": t["id"]}, {"$set": {"assignee_id": "system"}})
        r = a.patch(f"/v1/tasks/{t['id']}", {"title": f"TEST_sys_{rec} edited"})
        assert r.status_code == 200, r.text
        assert act(a, "tasks", t["id"], "start").status_code == 200
        r = act(a, "tasks", t["id"], "complete")
        nxt = MDB.tasks.find_one({"recurs_from": t["id"]}, {"_id": 0, "id": 1})
        if nxt:
            track("tasks", nxt["id"])
        assert r.status_code == 200, f"complete {rec}: {r.status_code} {r.text}"
        assert r.json()["status"] == "done"

    def test_change_to_revoked_assignee_rejected(self, c):
        t = create(c["admin"], "tasks", {"title": "TEST_assign"})
        r = c["admin"].patch(f"/v1/tasks/{t['id']}", {"assignee_id": "nonexistent_user", "version": t.get("version")})
        assert r.status_code == 422, r.text


# FIX 3: same user cannot approve two levels
class TestApprovalGuard:
    def test_admin_cannot_approve_two_levels(self, c):
        e = claim(c["member"])
        ap = pending(c["admin"], e["id"])
        r = c["admin"].post(f"/approvals/{ap['id']}/approve", {})
        assert r.json().get("next_level") == "admin"
        r = c["admin"].post(f"/approvals/{ap['id']}/approve", {})
        assert r.status_code == 409 and "already approved" in r.text
        assert MDB.expense_claims.find_one({"id": e["id"]})["status"] == "pending_approval"

    def test_delegate_cannot_approve_two_levels(self, c, tokens):
        # finance delegates to sales; admin delegates to sales -> sales holds both roles
        create(c["finance"], "approval_delegations", {"delegate_id": tokens["sales"]["user_id"], "until": D(2)})
        create(c["admin"], "approval_delegations", {"delegate_id": tokens["sales"]["user_id"], "until": D(2)})
        e = claim(c["member"])
        ap = pending(c["sales"], e["id"])
        assert c["sales"].post(f"/approvals/{ap['id']}/approve", {}).json().get("next_level") == "admin"
        r = c["sales"].post(f"/approvals/{ap['id']}/approve", {})
        assert r.status_code == 409, r.text
        # a different approver (admin) can finish
        assert c["admin"].post(f"/approvals/{ap['id']}/approve", {}).status_code == 200
        assert MDB.expense_claims.find_one({"id": e["id"]})["status"] == "approved"
        MDB.approval_delegations.delete_many({"delegate_id": tokens["sales"]["user_id"], "id": {"$in": [i for k, i in CREATED if k == "approval_delegations"]}})

    def test_reject_allowed_after_own_approve(self, c):
        e = claim(c["member"])
        ap = pending(c["finance"], e["id"])
        assert c["finance"].post(f"/approvals/{ap['id']}/approve", {}).status_code == 200
        assert c["admin"].post(f"/approvals/{ap['id']}/reject", {"comment": "TEST no"}).status_code == 200
        assert MDB.expense_claims.find_one({"id": e["id"]})["status"] == "rejected"

    def test_rollback_pops_step(self, c):
        e = claim(c["member"], amount=500)
        ap = pending(c["finance"], e["id"])
        if len(ap["levels"]) != 1:
            pytest.skip("needs single-level approval")
        MDB.expense_claims.update_one({"id": e["id"]}, {"$set": {"status": "draft"}})
        r = c["finance"].post(f"/approvals/{ap['id']}/approve", {})
        assert r.status_code == 409, r.text
        a = MDB.approvals.find_one({"id": ap["id"]})
        assert a["status"] == "pending" and a.get("steps") == []


# FIX 4: SSO public domains, clash
class TestSso:
    def test_public_domain_rejected(self, c):
        for d in ("gmail.com", "outlook.com", "yahoo.com"):
            r = c["admin"].s.put(BASE + "/sso", json={"enabled": True, "provider": "google", "domains": [d]}, timeout=30)
            assert r.status_code == 422, (d, r.text)

    def test_super_admin_any_domain(self, c):
        r = c["admin"].s.put(BASE + "/sso", json={"enabled": True, "provider": "google", "domains": [f"test-{TAG}.example.org"]}, timeout=30)
        assert r.status_code == 200, r.text

    def test_clash_409(self, c):
        MDB.organizations.insert_one({"tenant_id": f"TEST_o9_{TAG}", "name": "TEST_O", "sso": {"enabled": True, "domains": [f"clash9-{TAG}.com"]}})
        try:
            r = c["admin"].s.put(BASE + "/sso", json={"enabled": True, "provider": "google", "domains": [f"clash9-{TAG}.com"]}, timeout=30)
            assert r.status_code == 409
        finally:
            MDB.organizations.delete_one({"tenant_id": f"TEST_o9_{TAG}"})


# FIX 5: library documents published version
class TestDocuments:
    def test_published_visibility(self, c):
        hr, m = c["hr"], c["member"]
        f1 = upload(hr, "TEST_p1.pdf", b"%PDF-1.4 v1", "application/pdf")
        d = create(hr, "library_documents", {"title": f"TEST_Doc {TAG}", "category": "policy", "file_id": f1, "requires_ack": True})
        assert m.get(f"/v1/library_documents/{d['id']}").status_code == 404
        assert m.get(f"/files/{f1}").status_code == 403
        assert act(hr, "library_documents", d["id"], "approve").status_code == 200
        assert m.get(f"/v1/library_documents/{d['id']}").status_code == 200
        assert m.get(f"/files/{f1}").status_code == 200
        f2 = upload(hr, "TEST_p2.pdf", b"%PDF-1.4 v2", "application/pdf")
        r = act(hr, "library_documents", d["id"], "new_version", {"file_id": f2, "filename": "TEST_p2.pdf"})
        assert r.status_code == 200 and r.json()["status"] == "draft" and r.json()["published"]["doc_version"] == 1
        g = m.get(f"/v1/library_documents/{d['id']}")
        assert g.status_code == 200 and g.json()["published"]["file_id"] == f1
        assert m.get(f"/files/{f1}").status_code == 200
        assert m.get(f"/files/{f2}").status_code == 403
        assert hr.get(f"/files/{f2}").status_code == 200
        inbox = [i for i in m.get("/inbox").json()["items"] if d["id"] in i["link"]]
        assert inbox and inbox[0]["detail"] == "v1"
        assert m.post(f"/documents/{d['id']}/acknowledge").json() == {"ok": True}
        assert m.get(f"/documents/{d['id']}/acknowledgements").json()["version"] == 1
        assert act(hr, "library_documents", d["id"], "approve").status_code == 200
        inbox = [i for i in m.get("/inbox").json()["items"] if d["id"] in i["link"]]
        assert inbox and inbox[0]["detail"] == "v2"
        assert m.get(f"/files/{f2}").status_code == 200
        assert m.get(f"/files/{f1}").status_code == 403
        assert act(hr, "library_documents", d["id"], "archive").status_code == 200
        assert m.get(f"/v1/library_documents/{d['id']}").status_code == 404
        assert m.get(f"/files/{f2}").status_code == 403
        lst = m.get("/v1/library_documents").json()
        lst = lst.get("items", lst) if isinstance(lst, dict) else lst
        assert all(x["id"] != d["id"] for x in lst)


# FIX 6: finance cannot settle own claim
class TestSettle:
    def test_finance_cannot_settle_own(self, c):
        e = claim(c["finance"], amount=500)
        ap = pending(c["admin"], e["id"])
        r = c["admin"].post(f"/approvals/{ap['id']}/approve", {})
        if r.json().get("next_level"):
            pytest.skip("admin cannot approve second level alone")
        r = act(c["finance"], "expense_claims", e["id"], "settle")
        assert r.status_code == 403, r.text


# Regression (found iteration 9): member could download ANY tenant file once any library document was published
def test_member_cannot_download_unrelated_file_when_doc_published(c):
    hr, m = c["hr"], c["member"]
    secret = upload(c["finance"], "TEST_secret.txt", b"secret", "text/plain")
    f = upload(hr, "TEST_pub.pdf", b"%PDF-1.4", "application/pdf")
    d = create(hr, "library_documents", {"title": f"TEST_pub {TAG}", "category": "policy", "file_id": f})
    assert act(hr, "library_documents", d["id"], "approve").status_code == 200
    assert m.get(f"/files/{f}").status_code == 200
    assert m.get(f"/files/{secret}").status_code == 403
