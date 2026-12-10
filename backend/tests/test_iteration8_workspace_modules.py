# Iteration 8: branding/logo, SSO, inbox, universal tasks, multi-level approvals & delegations,
# document library, master data, recruitment, travel & expenses, assets, contracts, daily-ops cron.
import io
import os
import uuid
from datetime import date, timedelta

import pytest
import requests
from dotenv import dotenv_values
from pymongo import MongoClient

from conftest import BASE

ENV = dotenv_values("/app/backend/.env")
MDB = MongoClient(ENV["MONGO_URL"])[ENV["DB_NAME"]]
CREATED = []  # (collection, id) for cleanup
PNG = bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010806000000"
                    "1f15c4890000000d49444154789c6360000002000154a24f5d0000000049454e44ae426082")
D = lambda n: (date.today() + timedelta(days=n)).isoformat()  # noqa: E731
TAG = uuid.uuid4().hex[:6]


def track(coll, rid):
    CREATED.append((coll, rid))
    return rid


@pytest.fixture(scope="module", autouse=True)
def cleanup():
    yield
    ids = {}
    for coll, rid in CREATED:
        ids.setdefault(coll, []).append(rid)
    rec_ids = [r for v in ids.values() for r in v]
    for coll, v in ids.items():
        MDB[coll].delete_many({"id": {"$in": v}})
    MDB.approvals.delete_many({"record_id": {"$in": rec_ids}})
    MDB.tasks.delete_many({"$or": [{"recurs_from": {"$in": rec_ids}}, {"employee_id": {"$in": rec_ids}}]})
    MDB.organizations.update_one({"tenant_id": "tistl-demo"}, {"$unset": {"theme_primary": "", "theme_sidebar": "", "logo_file_id": "", "sso": ""}})
    MDB.organizations.delete_many({"tenant_id": f"TEST_other_{TAG}"})


def upload(cl, name="TEST_logo.png", data=PNG, ctype="image/png"):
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


def pending_approval(cl, record_id):
    return next(a for a in cl.get("/approvals").json() if a["record_id"] == record_id)


# ---------- Branding ----------
class TestBranding:
    def test_theme_validation_and_persist(self, c):
        assert c["admin"].patch("/organization", {"theme_primary": "#zzz"}).status_code == 422
        assert c["admin"].patch("/organization", {"theme_sidebar": "red"}).status_code == 422
        r = c["admin"].patch("/organization", {"theme_primary": "#123ABC", "theme_sidebar": "#0F172A"})
        assert r.status_code == 200
        o = c["admin"].get("/organization").json()
        assert o["theme_primary"] == "#123ABC" and o["theme_sidebar"] == "#0F172A"

    def test_non_admin_cannot_change_theme(self, c):
        assert c["member"].patch("/organization", {"theme_primary": "#000000"}).status_code == 403

    def test_logo_upload_and_public_serve(self, c):
        fid = upload(c["admin"])
        assert c["admin"].patch("/organization", {"logo_file_id": fid}).status_code == 200
        r = requests.get(f"{BASE}/public/logo/{fid}", timeout=30)
        assert r.status_code == 200 and r.headers["content-type"].startswith("image/")
        other = upload(c["admin"], "TEST_other.png")
        assert requests.get(f"{BASE}/public/logo/{other}", timeout=30).status_code == 404

    def test_non_image_logo_rejected(self, c):
        fid = upload(c["admin"], "TEST_note.txt", b"hello", "text/plain")
        assert c["admin"].patch("/organization", {"logo_file_id": fid}).status_code == 422

    def test_reset(self, c):
        r = c["admin"].patch("/organization", {"theme_primary": "", "theme_sidebar": "", "logo_file_id": ""})
        assert r.status_code == 200 and not r.json().get("logo_file_id")


# ---------- SSO ----------
class TestSso:
    dom = f"test-{TAG}.example.com"

    def test_admin_only(self, c):
        assert c["member"].get("/sso").status_code == 403
        assert c["hr"].s.put(BASE + "/sso", json={"provider": "google", "domains": [self.dom]}).status_code == 403
        assert c["admin"].get("/sso").status_code == 200

    def test_validation(self, c):
        put = lambda b: c["admin"].s.put(BASE + "/sso", json=b, timeout=30)  # noqa: E731
        assert put({"provider": "google", "domains": "not a domain", "enabled": True}).status_code == 422
        assert put({"provider": "google", "domains": [self.dom], "default_role": "admin"}).status_code == 422
        assert put({"provider": "github", "domains": [self.dom]}).status_code == 422

    def test_google_live_and_discover(self, c):
        r = c["admin"].s.put(BASE + "/sso", json={"enabled": True, "provider": "google", "domains": f"{self.dom}", "default_role": "member"})
        assert r.status_code == 200 and r.json()["status"] == "live" and r.json()["domains"] == [self.dom]
        d = requests.post(f"{BASE}/public/sso/discover", json={"email": f"a@{self.dom}"}).json()
        assert d["found"] is True and d["provider"] == "google" and d["status"] == "live"
        assert requests.post(f"{BASE}/public/sso/discover", json={"email": "a@nowhere-xyz.com"}).json() == {"found": False}
        assert requests.post(f"{BASE}/public/sso/discover", json={"email": "bad"}).status_code == 422

    def test_microsoft_pending(self, c):
        # Iteration 10: enabling microsoft/okta now requires https issuer + client id + secret (422); saving it disabled without secret is setup_pending
        r = c["admin"].s.put(BASE + "/sso", json={"enabled": True, "provider": "microsoft", "domains": [self.dom], "issuer_url": "https://login.microsoftonline.com/x"})
        assert r.status_code == 422
        # Iteration 11: issuer must be a tenant-specific GUID issuer even when disabled (multi-tenant issuer fix)
        r = c["admin"].s.put(BASE + "/sso", json={"enabled": False, "provider": "microsoft", "domains": [self.dom], "issuer_url": "https://login.microsoftonline.com/x"})
        assert r.status_code == 422
        r = c["admin"].s.put(BASE + "/sso", json={"enabled": False, "provider": "microsoft", "domains": [self.dom],
                                                  "issuer_url": "https://login.microsoftonline.com/72f988bf-86f1-41af-91ab-2d7cd011db47/v2.0"})
        assert r.status_code == 200 and r.json()["status"] == "setup_pending"
        MDB.organizations.update_one({"tenant_id": "tistl-demo"}, {"$set": {"sso.enabled": True}})
        assert requests.post(f"{BASE}/public/sso/discover", json={"email": f"a@{self.dom}"}).json()["status"] == "setup_pending"

    def test_domain_clash(self, c):
        MDB.organizations.insert_one({"tenant_id": f"TEST_other_{TAG}", "name": "TEST_Other", "sso": {"enabled": True, "domains": [f"clash-{TAG}.com"]}})
        r = c["admin"].s.put(BASE + "/sso", json={"enabled": True, "provider": "google", "domains": [f"clash-{TAG}.com"]})
        assert r.status_code == 409

    def test_disable(self, c):
        r = c["admin"].s.put(BASE + "/sso", json={"enabled": False, "provider": "google", "domains": []})
        assert r.status_code == 200


# ---------- Inbox ----------
@pytest.mark.parametrize("role", ["admin", "hr", "finance", "sales", "operations", "support", "member"])
def test_inbox_all_roles(c, role):
    r = c[role].get("/inbox")
    assert r.status_code == 200
    j = r.json()
    assert isinstance(j["items"], list) and isinstance(j["counts"], dict) and isinstance(j["overdue"], int)


# ---------- Tasks ----------
class TestTasks:
    def test_dependencies_recurrence_comments(self, c, tokens):
        a = c["admin"]
        t1 = create(a, "tasks", {"title": "TEST_dep1", "due_date": D(1), "assignee_id": tokens["member"]["user_id"]})
        assert t1["number"].startswith("TSK") and t1["assignee_name"]
        t2 = create(a, "tasks", {"title": "TEST_dep2", "depends_on": [t1["id"]]})
        r = act(a, "tasks", t2["id"], "complete")
        assert r.status_code == 409 and "dependencies" in r.text
        assert act(a, "tasks", t1["id"], "complete").status_code == 200
        assert act(a, "tasks", t2["id"], "complete").status_code == 200
        # member inbox shows tasks assigned to them
        t3 = create(a, "tasks", {"title": "TEST_rec", "due_date": D(0), "recurrence": "weekly", "checklist": [{"text": "x", "done": True}]})
        r = act(a, "tasks", t3["id"], "complete")
        assert r.status_code == 200 and r.json().get("next_task_id")
        nxt = a.get(f"/v1/tasks/{r.json()['next_task_id']}").json()
        track("tasks", nxt["id"])
        assert nxt["due_date"] == D(7) and nxt["checklist"][0]["done"] is False
        sub = create(a, "tasks", {"title": "TEST_sub", "parent_id": t3["id"]})
        assert sub["parent_title"] == "TEST_rec"
        assert act(a, "tasks", sub["id"], "comment", {"text": ""}).status_code == 422
        r = act(a, "tasks", sub["id"], "comment", {"text": "TEST_comment"})
        assert r.status_code == 200 and r.json()["comments"][-1]["text"] == "TEST_comment"
        assert create(a, "tasks", {"title": "TEST_bad", "recurrence": "hourly"}, 422)

    def test_inbox_lists_assigned_task(self, c, tokens):
        t = create(c["admin"], "tasks", {"title": "TEST_inbox_task", "assignee_id": tokens["member"]["user_id"], "due_date": D(-1)})
        items = c["member"].get("/inbox").json()["items"]
        it = next(i for i in items if i["link"] == f"/app/tasks/{t['id']}")
        assert it["overdue"] is True


# ---------- Approval rules & multi-level ----------
class TestApprovals:
    def test_rules_admin_only(self, c):
        assert c["finance"].get("/v1/approval_rules").status_code == 403
        assert c["admin"].get("/v1/approval_rules").status_code == 200
        create(c["admin"], "approval_rules", {"name": "TEST_bad", "entity": "quotes", "levels": "finance, ceo"}, 422)
        create(c["admin"], "approval_rules", {"name": "TEST_bad", "entity": "invoices", "levels": "finance"}, 422)

    def _claim(self, cl, amount=12000):
        f = upload(cl, "TEST_receipt.png")
        e = create(cl, "expense_claims", {"kind": "claim", "category": "travel", "amount": amount, "date": D(0), "purpose": "TEST_trip", "file_id": f})
        # Iteration 11: identical TEST claims are now flagged as possible duplicates -> submit with explanation
        a = "submit_explained" if e.get("fraud_flags") else "submit"
        assert act(cl, "expense_claims", e["id"], a, {"explanation": "TEST distinct trip"}).status_code == 200
        return e

    def test_multilevel_flow(self, c):
        e = self._claim(c["member"])
        ap = pending_approval(c["finance"], e["id"])
        assert ap["levels"] == ["finance", "admin"] and ap["can_decide"]
        r = c["finance"].post(f"/approvals/{ap['id']}/approve", {"comment": ""})
        assert r.status_code == 200 and r.json()["next_level"] == "admin"
        assert c["finance"].post(f"/approvals/{ap['id']}/approve", {}).status_code == 403
        assert c["admin"].post(f"/approvals/{ap['id']}/approve", {}).status_code == 200
        assert c["member"].get(f"/v1/expense_claims/{e['id']}").json()["status"] == "approved"
        # settle
        assert act(c["member"], "expense_claims", e["id"], "settle").status_code == 403
        r = act(c["finance"], "expense_claims", e["id"], "settle")
        assert r.status_code == 200 and r.json()["status"] == "reimbursed" and r.json()["journal_id"]
        track("journals", r.json()["journal_id"])
        assert act(c["finance"], "expense_claims", e["id"], "settle").status_code == 409

    def test_same_user_cannot_approve_two_levels(self, c):
        e = self._claim(c["member"])
        ap = pending_approval(c["admin"], e["id"])
        assert c["admin"].post(f"/approvals/{ap['id']}/approve", {}).json().get("next_level") == "admin"
        r = c["admin"].post(f"/approvals/{ap['id']}/approve", {})
        assert r.status_code in (403, 409), f"same user approved twice: {r.status_code} {r.text}"

    def test_delegation(self, c, tokens):
        dlg = create(c["finance"], "approval_delegations", {"delegate_id": tokens["sales"]["user_id"], "until": D(2)})
        assert dlg["delegator_role"] == "finance"
        create(c["finance"], "approval_delegations", {"delegate_id": tokens["finance"]["user_id"], "until": D(2)}, 422)
        e = self._claim(c["member"])
        ap = pending_approval(c["sales"], e["id"])
        assert ap["can_decide"] is True
        r = c["sales"].post(f"/approvals/{ap['id']}/approve", {})
        assert r.status_code == 200 and r.json()["next_level"] == "admin"

    def test_advance_then_claim_offset(self, c):
        m = c["member"]
        adv = create(m, "expense_claims", {"kind": "advance", "category": "travel", "amount": 3000, "date": D(-1), "purpose": "TEST_adv"})
        assert act(m, "expense_claims", adv["id"], "submit").status_code == 200
        assert c["finance"].post(f"/approvals/{pending_approval(c['finance'], adv['id'])['id']}/approve", {}).status_code == 200
        r = act(c["finance"], "expense_claims", adv["id"], "settle")
        assert r.status_code == 200 and r.json()["status"] == "disbursed"
        track("journals", r.json()["journal_id"])
        create(m, "expense_claims", {"kind": "claim", "category": "food", "amount": 800, "date": D(0)}, 422)  # receipt needed
        f = upload(m, "TEST_r.png")
        cl = create(m, "expense_claims", {"kind": "claim", "category": "food", "amount": 2500, "date": D(0), "file_id": f})
        assert cl["policy_breach"] is True
        act(m, "expense_claims", cl["id"], "submit")
        c["finance"].post(f"/approvals/{pending_approval(c['finance'], cl['id'])['id']}/approve", {})
        r = act(c["finance"], "expense_claims", cl["id"], "settle")
        assert r.status_code == 200, r.text
        j = r.json()
        track("journals", j["journal_id"])
        assert j["status"] == "reimbursed" and j["advance_adjusted"] > 0
        jr = MDB.journals.find_one({"id": j["journal_id"]}, {"_id": 0})
        codes = {ln["account_code"] for ln in jr["lines"]}
        assert "5150" in codes and "1050" in codes

    def test_staff_sees_only_own_claims(self, c, tokens):
        rows = c["sales"].get("/v1/expense_claims").json()
        rows = rows.get("items", rows) if isinstance(rows, dict) else rows
        assert all(r["employee_user_id"] == tokens["sales"]["user_id"] for r in rows)


# ---------- Document library ----------
class TestDocuments:
    def test_lifecycle(self, c):
        f = upload(c["hr"], "TEST_policy.pdf", b"%PDF-1.4 test", "application/pdf")
        d = create(c["hr"], "library_documents", {"title": f"TEST_Policy {TAG}", "category": "policy", "file_id": f, "requires_ack": True})
        assert d["status"] == "draft" and d["doc_version"] == 1
        create(c["member"], "library_documents", {"title": "TEST_x", "category": "policy", "file_id": f}, 403)
        assert c["member"].get(f"/v1/library_documents/{d['id']}").status_code == 404
        assert act(c["hr"], "library_documents", d["id"], "approve").status_code == 200
        assert c["member"].get(f"/v1/library_documents/{d['id']}").status_code == 200
        assert c["member"].get(f"/files/{f}").status_code == 200
        assert any(i["kind"] == "acknowledgement" and d["id"] in i["link"] for i in c["member"].get("/inbox").json()["items"])
        assert c["member"].post(f"/documents/{d['id']}/acknowledge").json() == {"ok": True}
        assert c["member"].post(f"/documents/{d['id']}/acknowledge").json().get("already") is True
        assert not any(d["id"] in i["link"] for i in c["member"].get("/inbox").json()["items"])
        acks = c["hr"].get(f"/documents/{d['id']}/acknowledgements").json()
        assert acks["acknowledged"] is False and len(acks["items"]) == 1
        assert c["member"].get(f"/documents/{d['id']}/acknowledgements").json()["items"] == []
        f2 = upload(c["hr"], "TEST_policy2.pdf", b"%PDF-1.4 v2", "application/pdf")
        r = act(c["hr"], "library_documents", d["id"], "new_version", {"file_id": f2, "filename": "TEST_policy2.pdf"})
        assert r.status_code == 200 and r.json()["doc_version"] == 2 and r.json()["status"] == "draft" and r.json()["versions"][0]["doc_version"] == 1
        assert act(c["hr"], "library_documents", d["id"], "archive").json()["status"] == "archived"
        MDB.doc_acks.delete_many({"document_id": d["id"]})


# ---------- Master data ----------
class TestMasterData:
    def test_rules(self, c):
        cc = create(c["finance"], "cost_centres", {"code": f"TEST_CC{TAG}", "name": f"TEST_CC {TAG}"})
        create(c["finance"], "cost_centres", {"code": f"TEST_CC{TAG}", "name": "TEST_other"}, 409)
        create(c["admin"], "cost_centres", {"code": "TEST_new", "name": cc["name"]}, 409)
        create(c["sales"], "cost_centres", {"code": "TEST_s", "name": "TEST_s"}, 403)
        create(c["finance"], "tax_codes", {"code": f"TEST_T{TAG}", "rate": 150}, 422)
        create(c["finance"], "tax_codes", {"code": f"TEST_T{TAG}", "rate": 18})
        create(c["finance"], "locations", {"code": "TEST_L", "name": "TEST_L"}, 403)
        create(c["admin"], "locations", {"code": f"TEST_L{TAG}", "name": f"TEST_L{TAG}"})
        create(c["operations"], "units", {"code": f"TEST_U{TAG}", "name": "TEST_unit"})
        create(c["finance"], "units", {"code": "TEST_U2", "name": "TEST_unit"}, 403)


# ---------- Recruitment ----------
class TestRecruitment:
    def test_flow(self, c):
        hr, a = c["hr"], c["admin"]
        req = create(hr, "job_requisitions", {"title": f"TEST_Engineer {TAG}", "positions": 1, "budget_ctc": 1000000})
        create(hr, "candidates", {"name": "TEST_C", "email": f"test_c_{TAG}@example.com", "requisition_id": req["id"]}, 409)
        assert act(hr, "job_requisitions", req["id"], "submit").status_code == 200
        ap = pending_approval(a, req["id"])
        assert a.post(f"/approvals/{ap['id']}/approve", {}).status_code == 200
        cand = create(hr, "candidates", {"name": "TEST_Cand", "email": f"TEST_c_{TAG}@example.com", "requisition_id": req["id"]})
        create(hr, "candidates", {"name": "TEST_Dup", "email": f"test_c_{TAG}@example.com", "requisition_id": req["id"]}, 409)
        iv = create(hr, "interviews", {"candidate_id": cand["id"], "scheduled_at": D(1) + "T10:00"})
        assert act(hr, "interviews", iv["id"], "complete", {"rating": 6, "feedback": "x"}).status_code == 422
        assert act(hr, "interviews", iv["id"], "complete", {"rating": 4, "feedback": "TEST good"}).status_code == 200
        assert act(hr, "candidates", cand["id"], "advance").json()["status"] == "screening"
        assert act(hr, "candidates", cand["id"], "hire").status_code == 409
        r = act(hr, "candidates", cand["id"], "offer", {"offer_ctc": 900000, "joining_date": D(10)})
        assert r.status_code == 200 and r.json()["status"] == "offered"
        r = act(hr, "candidates", cand["id"], "hire")
        assert r.status_code == 200, r.text
        j = r.json()
        track("employees", j["employee_id"])
        assert j["status"] == "hired" and j["employee_number"].startswith("EMP")
        emp = MDB.employees.find_one({"id": j["employee_id"]})
        assert emp["probation_end"] == (date.fromisoformat(D(10)) + timedelta(days=180)).isoformat()
        assert MDB.tasks.count_documents({"employee_id": j["employee_id"]}) == 4
        rq = hr.get(f"/v1/job_requisitions/{req['id']}").json()
        assert rq["filled"] == 1 and rq["status"] == "filled"
        c2 = MDB.candidates.find_one({"id": cand["id"]})
        assert c2["status"] == "hired"

    def test_reject_needs_reason(self, c):
        req = MDB.job_requisitions.find_one({"tenant_id": "tistl-demo", "status": "approved"}, {"_id": 0, "id": 1})
        if not req:
            pytest.skip("no approved requisition")
        cand = create(c["hr"], "candidates", {"name": "TEST_Rej", "email": f"test_rej_{TAG}@example.com", "requisition_id": req["id"]})
        assert act(c["hr"], "candidates", cand["id"], "reject", {}).status_code == 422
        assert act(c["hr"], "candidates", cand["id"], "reject", {"reason": "TEST no fit"}).json()["status"] == "rejected"
        assert c["member"].get("/v1/candidates").status_code == 403


# ---------- Assets ----------
class TestAssets:
    def test_lifecycle(self, c):
        o = c["operations"]
        ast = create(o, "assets", {"name": "TEST_Laptop", "category": "laptop", "purchase_cost": 36500, "purchase_date": D(-365), "useful_life_years": 1,
                                   "serial_no": f"TEST_SN{TAG}"})
        assert ast["book_value"] < 200
        emp = MDB.employees.find_one({"tenant_id": "tistl-demo", "email": "ec.member+clerk_test@example.com"})
        r = act(o, "assets", ast["id"], "allocate", {"employee_id": emp["id"]})
        assert r.status_code == 200 and r.json()["status"] == "allocated"
        mine = c["member"].get("/v1/assets").json()
        mine = mine.get("items", mine) if isinstance(mine, dict) else mine
        assert any(x["id"] == ast["id"] for x in mine) and all(x.get("custodian_email") == emp["email"] for x in mine)
        assert act(o, "assets", ast["id"], "dispose", {"sale_value": 100}).status_code == 409
        assert act(o, "assets", ast["id"], "return").json()["status"] == "in_stock"
        assert act(o, "assets", ast["id"], "maintenance", {}).status_code == 422
        assert act(o, "assets", ast["id"], "maintenance", {"note": "TEST screen"}).json()["status"] == "in_maintenance"
        r = act(o, "assets", ast["id"], "repaired", {"cost": 500})
        assert r.json()["status"] == "in_stock" and r.json()["maintenance_cost"] == 500
        r = act(o, "assets", ast["id"], "dispose", {"sale_value": 5000})
        assert r.status_code == 200, r.text
        j = r.json()
        assert j["status"] == "disposed" and j["gain_loss"] > 0 and j["journal_id"]
        track("journals", j["journal_id"])
        assert [m["kind"] for m in j["movements"]] == ["allocated", "returned", "maintenance", "repaired", "disposed"]
        create(c["member"], "assets", {"name": "TEST_x", "category": "laptop", "purchase_cost": 1}, 403)


# ---------- Contracts ----------
class TestContracts:
    def test_lifecycle(self, c):
        s = c["sales"]
        acc = MDB.accounts.find_one({"tenant_id": "tistl-demo"})
        create(s, "contracts", {"title": "TEST_bad", "party_type": "customer", "account_id": acc["id"], "start_date": D(5), "end_date": D(1)}, 422)
        ct = create(s, "contracts", {"title": "TEST_Contract", "party_type": "customer", "account_id": acc["id"], "start_date": D(0), "end_date": D(100), "value": 1000})
        assert act(s, "contracts", ct["id"], "activate").status_code == 409
        assert act(s, "contracts", ct["id"], "submit").status_code == 200
        assert c["admin"].post(f"/approvals/{pending_approval(c['admin'], ct['id'])['id']}/approve", {}).status_code == 200
        assert act(s, "contracts", ct["id"], "activate").json()["status"] == "active"
        assert act(s, "contracts", ct["id"], "renew", {"new_end_date": D(50)}).status_code == 422
        r = act(s, "contracts", ct["id"], "renew", {"new_end_date": D(400)})
        assert r.status_code == 200 and r.json()["end_date"] == D(400) and len(r.json()["renewals"]) == 1
        assert act(s, "contracts", ct["id"], "terminate", {}).status_code == 422
        assert act(s, "contracts", ct["id"], "terminate", {"reason": "TEST end"}).json()["status"] == "terminated"
        assert c["member"].get("/v1/contracts").status_code == 403


# ---------- Cron ----------
class TestCron:
    def test_auth_and_idempotency(self):
        url = f"{BASE}/cron/daily-ops"
        assert requests.post(url, timeout=30).status_code == 401
        assert requests.post(url, headers={"Authorization": "Bearer wrong"}, timeout=30).status_code == 401
        h = {"Authorization": f"Bearer {ENV['WEBHOOK_CRON_SECRET']}", "x-webhook-id": f"TEST_{TAG}"}
        r = requests.post(url, headers=h, timeout=30)
        assert r.status_code == 200 and r.json() == {"ok": True}
        assert requests.post(url, headers=h, timeout=30).json().get("duplicate") is True
        MDB.cron_runs.delete_one({"_id": f"TEST_{TAG}"})
