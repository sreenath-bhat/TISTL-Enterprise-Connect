# Release B: visitor arrival alerts, payroll prepare/approve/release, employee exit & F&F, project scope changes & customer
# milestone acceptance, support business-hours SLA / pause / reopen.  Run: pytest tests/test_release_b.py -n 0 -v
import os
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone

import pytest
import requests
from dotenv import load_dotenv

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from conftest import BASE  # noqa: E402

load_dotenv("/app/backend/.env")
from pymongo import MongoClient  # noqa: E402

MDB = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
TEN = "tistl-demo"
U = uuid.uuid4().hex[:6]
S = {}
MADE = {k: [] for k in ("visitors", "payroll_runs", "employees", "employee_exits", "assets", "projects", "project_milestones", "project_changes", "tickets", "invoices", "journals")}
ORIGIN = "https://example.test"


def act(cl, entity, rid, action, body=None):
    return cl.post(f"/v1/{entity}/{rid}/actions/{action}", body or {})


def mk(cl, entity, body, coll=None):
    r = cl.post(f"/v1/{entity}", body)
    assert r.status_code == 201, r.text
    MADE[coll or entity].append(r.json()["id"])
    return r.json()


def parallel(*fns):
    with ThreadPoolExecutor(len(fns)) as ex:
        return [f.result() for f in [ex.submit(fn) for fn in fns]]


@pytest.fixture(scope="module", autouse=True)
def restore():
    org = MDB.organizations.find_one({"tenant_id": TEN}, {"support": 1, "reception": 1})
    yield
    MDB.organizations.update_one({"tenant_id": TEN}, {"$set": {"support": org.get("support"), "reception": org.get("reception")}} if org.get("support") else
                                 {"$unset": {"support": ""}, "$set": {"reception": org.get("reception")}})
    jids = [x.get(k) for coll in ("payroll_runs", "employee_exits") for x in MDB[coll].find({"id": {"$in": MADE[coll]}})
            for k in ("journal_id", "payment_journal_id", "accrual_journal_id") if x.get(k)]
    MDB.journals.delete_many({"id": {"$in": jids + MADE["journals"]}})
    MDB.payslips.delete_many({"run_id": {"$in": MADE["payroll_runs"]}})
    for coll, ids in MADE.items():
        if ids:
            MDB[coll].delete_many({"tenant_id": TEN, "id": {"$in": ids}})
    MDB.alerts.delete_many({"tenant_id": TEN, "title": {"$regex": U}})


# ---------- Visitor arrival alerts ----------
class TestArrivalAlert:
    def test_host_gets_alert_and_email_status(self, c, tokens):
        site = c["admin"].get("/reception/settings").json()["site_token"]
        c["admin"].s.put(BASE + "/reception/settings", json={"host_approval": "none", "require_photo": True}, timeout=30)
        host = tokens["member"]["user_id"]
        r = requests.post(f"{BASE}/public/reception/{site}/register", json={"visitor_name": f"TEST Arrive {U}", "phone": "9876500011", "company": "Acme",
                                                                            "purpose": "Demo", "host_id": host}, timeout=30)
        assert r.status_code in (200, 201), r.text
        reg = r.json()["reg_token"]
        v = MDB.visitors.find_one({"number": r.json()["reference"], "tenant_id": TEN})
        MADE["visitors"].append(v["id"])
        assert requests.post(f"{BASE}/public/reception/photo/{reg}/skip", json={"reason": "camera broken"}, timeout=30).status_code == 200
        before = c["member"].get("/alerts").json()["unread"]
        r = act(c["operations"], "visitors", v["id"], "verify_checkin", {"visual_id_check": True, "no_photo_reason": "camera broken", "id_type": "Aadhaar", "id_last4": "1234"})
        assert r.status_code == 200, r.text
        got = MDB.visitors.find_one({"id": v["id"]})
        assert got["host_alerted_at"] and got["host_alert_email"] in {"sent", "failed"}
        a = c["member"].get("/alerts").json()
        assert a["unread"] == before + 1
        al = next(x for x in a["items"] if f"TEST Arrive {U}" in x["title"])
        assert al["kind"] == "visitor_arrival" and al["link"] == f"/app/visitors/{v['id']}" and got["pass_number"] in al["detail"]
        inbox = c["member"].get("/inbox").json()["items"]
        assert any(i.get("alert_id") == al["id"] for i in inbox)
        assert c["sales"].post(f"/alerts/{al['id']}/read").status_code == 404
        assert c["member"].post(f"/alerts/{al['id']}/read").status_code == 200
        assert c["member"].get("/alerts").json()["unread"] == before
        assert not any(i.get("alert_id") == al["id"] for i in c["member"].get("/inbox").json()["items"])
        assert not any(f"TEST Arrive {U}" in x["title"] for x in c["sales"].get("/alerts").json()["items"])


# ---------- Payroll three-person control ----------
class TestPayroll:
    def test_prepare_approve_release(self, c):
        month = f"2017-{1 + int(U, 16) % 12:02d}"
        if MDB.payroll_runs.find_one({"tenant_id": TEN, "month": month}):
            pytest.skip("month in use")
        run = mk(c["hr"], "payroll_runs", {"month": month})
        if not run.get("employees"):
            pytest.skip("no employees")
        rid = run["id"]
        assert act(c["finance"], "payroll_runs", rid, "finalize").status_code == 409
        assert act(c["finance"], "payroll_runs", rid, "submit").status_code == 403
        assert act(c["hr"], "payroll_runs", rid, "submit").status_code == 200
        assert act(c["hr"], "payroll_runs", rid, "finalize").status_code == 403
        assert act(c["finance"], "payroll_runs", rid, "send_back").status_code == 422
        assert act(c["finance"], "payroll_runs", rid, "send_back", {"reason": "check LOP"}).json()["status"] == "draft"
        assert act(c["hr"], "payroll_runs", rid, "submit").status_code == 200
        assert act(c["finance"], "payroll_runs", rid, "release", {"payment_reference": "X"}).status_code == 409
        r = act(c["finance"], "payroll_runs", rid, "finalize")
        assert r.status_code == 200 and r.json()["status"] == "finalized", r.text
        assert act(c["finance"], "payroll_runs", rid, "release", {"payment_reference": "X"}).status_code == 403
        assert act(c["hr"], "payroll_runs", rid, "release", {"payment_reference": "X"}).status_code == 403
        assert act(c["admin"], "payroll_runs", rid, "release").status_code == 422
        rs = parallel(lambda: act(c["admin"], "payroll_runs", rid, "release", {"payment_reference": f"UTR{U}"}),
                      lambda: act(c["admin"], "payroll_runs", rid, "release", {"payment_reference": f"UTR{U}"}))
        assert sorted(x.status_code for x in rs) == [200, 409], [x.text for x in rs]
        got = MDB.payroll_runs.find_one({"id": rid})
        assert got["status"] == "paid" and got["payment_reference"] == f"UTR{U}"
        assert len({got["prepared_by_id"], got["finalized_by_id"], got["released_by_id"]}) == 3
        j = MDB.journals.find_one({"id": got["payment_journal_id"]})
        lines = {l["account_code"]: (l["debit"], l["credit"]) for l in j["lines"]}
        assert lines["2200"][0] == got["net"] and lines["1010"][1] == got["net"]
        assert MDB.journals.count_documents({"tenant_id": TEN, "reference": got["number"]}) == 2
        assert MDB.payslips.count_documents({"run_id": rid, "status": {"$ne": "paid"}}) == 0


# ---------- Employee exit & full and final ----------
class TestExit:
    def test_exit_flow(self, c):
        doj = (date.today() - timedelta(days=int(365.25 * 6) + 5)).isoformat()
        emp = mk(c["hr"], "employees", {"name": f"TEST Leaver {U}", "email": f"test.leaver.{U}@example.com", "ctc_annual": 1200000, "date_of_joining": doj,
                                        "manager_email": "nobody@example.com"})
        lwd = (date.today() + timedelta(days=10)).isoformat()
        assert c["hr"].post("/v1/employee_exits", {"employee_id": emp["id"], "last_working_day": (date.today() - timedelta(days=3)).isoformat(),
                                                   "notice_date": date.today().isoformat()}).status_code == 422
        ex = mk(c["hr"], "employee_exits", {"employee_id": emp["id"], "last_working_day": lwd, "exit_type": "resignation", "reason": "TEST"})
        assert ex["notice_shortfall_days"] == 20 and ex["status"] == "submitted"
        assert c["hr"].post("/v1/employee_exits", {"employee_id": emp["id"], "last_working_day": lwd}).status_code == 409
        assert act(c["finance"], "employee_exits", ex["id"], "approve").status_code in (403, 404)
        rs = parallel(lambda: act(c["hr"], "employee_exits", ex["id"], "approve"), lambda: act(c["admin"], "employee_exits", ex["id"], "approve"))
        assert sorted(x.status_code for x in rs) == [200, 409], [x.text for x in rs]
        assert MDB.employees.find_one({"id": emp["id"]})["exit_date"] == lwd
        asset = mk(c["operations"], "assets", {"name": f"TEST Laptop {U}", "category": "IT", "purchase_cost": 50000, "serial_no": f"TSN{U}"})
        assert act(c["operations"], "assets", asset["id"], "allocate", {"employee_id": emp["id"]}).status_code == 200
        r = act(c["operations"], "employee_exits", ex["id"], "clear", {"key": "assets"})
        assert r.status_code == 409 and asset["number"] in r.text
        assert act(c["operations"], "assets", asset["id"], "return", {"note": "back"}).status_code == 200
        assert act(c["hr"], "employee_exits", ex["id"], "clear", {"key": "assets"}).status_code == 403
        assert act(c["operations"], "employee_exits", ex["id"], "clear", {"key": "assets"}).status_code == 200
        assert act(c["operations"], "employee_exits", ex["id"], "clear", {"key": "assets"}).status_code == 409
        assert act(c["hr"], "employee_exits", ex["id"], "clear", {"key": "access"}).status_code == 403
        assert act(c["hr"], "employee_exits", ex["id"], "prepare_settlement").status_code == 409
        for who, key in (("hr", "handover"), ("finance", "finance"), ("hr", "id_card"), ("admin", "access")):
            r = act(c[who], "employee_exits", ex["id"], "clear", {"key": key, "note": "ok"})
            assert r.status_code == 200, (key, r.text)
        assert r.json()["status"] == "settlement_due"
        assert act(c["hr"], "employee_exits", ex["id"], "withdraw").status_code == 409
        r = act(c["hr"], "employee_exits", ex["id"], "prepare_settlement", {"other_deductions": 1000})
        assert r.status_code == 200, r.text
        s = r.json()["settlement"]
        monthly = 100000
        lwd_d = date.fromisoformat(lwd)
        import calendar
        assert s["salary_for_last_month"] == round(monthly * lwd_d.day / calendar.monthrange(lwd_d.year, lwd_d.month)[1], 2)
        assert s["gratuity"] == round(15 / 26 * monthly * 0.5 * 6, 2) and s["notice_recovery"] == round(20 * monthly / 30, 2)
        assert s["net_payable"] == round(s["total_earnings"] - s["total_deductions"], 2)
        assert act(c["hr"], "employee_exits", ex["id"], "approve_settlement").status_code == 403
        rs = parallel(lambda: act(c["finance"], "employee_exits", ex["id"], "approve_settlement"), lambda: act(c["admin"], "employee_exits", ex["id"], "approve_settlement"))
        assert sorted(x.status_code for x in rs) == [200, 409], [x.text for x in rs]
        approver = "finance" if rs[0].status_code == 200 else "admin"
        payer = "admin" if approver == "finance" else "finance"
        assert act(c[approver], "employee_exits", ex["id"], "pay_settlement", {"payment_reference": "R"}).status_code == 403
        assert act(c[payer], "employee_exits", ex["id"], "pay_settlement").status_code == 422
        r = act(c[payer], "employee_exits", ex["id"], "pay_settlement", {"payment_reference": f"FNF{U}"})
        assert r.status_code == 200 and r.json()["status"] == "closed", r.text
        assert MDB.employees.find_one({"id": emp["id"]})["status"] == "exited"
        got = MDB.employee_exits.find_one({"id": ex["id"]})
        assert MDB.journals.count_documents({"tenant_id": TEN, "reference": got["number"]}) == 2
        assert all(i["done"] for i in got["clearance"])

    def test_member_cannot_see_others_exit(self, c):
        ids = [x["id"] for x in c["member"].get("/v1/employee_exits", params={"limit": 200}).json()["items"]]
        assert not set(ids) & set(MADE["employee_exits"])


# ---------- Projects ----------
class TestProjects:
    def test_milestone_customer_acceptance(self, c):
        p = mk(c["operations"], "projects", {"name": f"TEST Proj {U}", "budget": 100000, "end_date": "2027-03-31", "customer_acceptance_required": True,
                                         "account_id": MDB.accounts.find_one({"tenant_id": TEN, "is_deleted": {"$ne": True}})["id"]})
        ms = mk(c["operations"], "project_milestones", {"project_id": p["id"], "name": f"TEST M1 {U}", "amount": 25000})
        S["proj"] = p
        assert act(c["operations"], "project_milestones", ms["id"], "request_acceptance", {"email": "a@b.co", "origin": ORIGIN}).status_code == 409
        assert act(c["operations"], "project_milestones", ms["id"], "complete").status_code == 200
        assert act(c["operations"], "project_milestones", ms["id"], "invoice").status_code == 409
        assert act(c["member"], "project_milestones", ms["id"], "request_acceptance", {"email": "a@b.co", "origin": ORIGIN}).status_code == 403
        r = act(c["operations"], "project_milestones", ms["id"], "request_acceptance", {"email": "cust@example.com", "origin": ORIGIN, "send_email": False})
        assert r.status_code == 200 and r.json()["acceptance_url"].startswith(ORIGIN + "/accept/milestone/")
        tok = r.json()["acceptance_url"].rsplit("/", 1)[1]
        assert "acceptance_hash" not in r.json()
        g = requests.get(f"{BASE}/public/milestone-acceptance/{tok}", timeout=30)
        assert g.status_code == 200 and g.json()["milestone"] == f"TEST M1 {U}" and g.json()["amount"] == 25000
        assert requests.post(f"{BASE}/public/milestone-acceptance/{tok}", json={"decision": "reject", "name": "Cust"}, timeout=30).status_code == 422
        assert requests.post(f"{BASE}/public/milestone-acceptance/{tok}", json={"decision": "reject", "name": "Cust", "comment": "Fix login"}, timeout=30).json()["status"] == "rework"
        assert requests.get(f"{BASE}/public/milestone-acceptance/{tok}", timeout=30).status_code == 404
        assert act(c["operations"], "project_milestones", ms["id"], "complete").status_code == 200
        tok2 = act(c["operations"], "project_milestones", ms["id"], "request_acceptance", {"email": "cust@example.com", "origin": ORIGIN, "send_email": False}).json()["acceptance_url"].rsplit("/", 1)[1]
        rs = parallel(lambda: requests.post(f"{BASE}/public/milestone-acceptance/{tok2}", json={"decision": "accept", "name": "Cust"}, timeout=30),
                      lambda: requests.post(f"{BASE}/public/milestone-acceptance/{tok2}", json={"decision": "accept", "name": "Cust"}, timeout=30))
        assert sorted(x.status_code for x in rs) in ([200, 404], [200, 409]), [x.text for x in rs]
        got = MDB.project_milestones.find_one({"id": ms["id"]})
        assert got["status"] == "accepted" and got["accepted_by_name"] == "Cust" and got["acceptance_method"] == "customer_link"
        r = act(c["finance"], "project_milestones", ms["id"], "invoice")
        assert r.status_code == 200, r.text
        MADE["invoices"].append(MDB.project_milestones.find_one({"id": ms["id"]})["invoice_id"])
        ms2 = mk(c["operations"], "project_milestones", {"project_id": p["id"], "name": f"TEST M2 {U}", "amount": 5000})
        act(c["operations"], "project_milestones", ms2["id"], "complete")
        assert act(c["operations"], "project_milestones", ms2["id"], "record_acceptance", {"signer_name": "X"}).status_code == 422
        assert act(c["operations"], "project_milestones", ms2["id"], "record_acceptance", {"signer_name": "Mr Rao", "note": "signed PDF"}).json()["status"] == "accepted"

    def test_scope_change(self, c):
        p = S["proj"]
        pcr = mk(c["member"], "project_changes", {"project_id": p["id"], "title": f"TEST SSO {U}", "reason": "Customer asked for SSO", "cost_impact": 15000, "schedule_impact_days": 10})
        assert c["member"].post("/v1/project_changes", {"project_id": p["id"], "title": "x", "cost_impact": 1}).status_code == 422
        assert act(c["operations"], "project_changes", pcr["id"], "approve").status_code == 409
        assert act(c["member"], "project_changes", pcr["id"], "submit").status_code == 200
        assert act(c["member"], "project_changes", pcr["id"], "approve").status_code == 403
        assert act(c["admin"], "project_changes", pcr["id"], "reject").status_code == 422
        assert act(c["admin"], "project_changes", pcr["id"], "reject", {"reason": "Need estimate"}).json()["status"] == "rejected"
        assert c["member"].patch(f"/v1/project_changes/{pcr['id']}", {"cost_impact": 20000, "version": MDB.project_changes.find_one({"id": pcr["id"]})["version"]}).status_code == 200
        assert act(c["member"], "project_changes", pcr["id"], "submit").status_code == 200
        rs = parallel(lambda: act(c["admin"], "project_changes", pcr["id"], "approve", {"note": "ok"}), lambda: act(c["operations"], "project_changes", pcr["id"], "approve", {"note": "ok"}))
        assert sorted(x.status_code for x in rs) == [200, 409], [x.text for x in rs]
        got = MDB.project_changes.find_one({"id": pcr["id"]})
        assert [d["decision"] for d in got["decisions"]] == ["rejected", "approved"]
        pr = MDB.projects.find_one({"id": p["id"]})
        assert pr["budget"] == 120000 and pr["end_date"] == "2027-04-10" and len(pr["change_log"]) == 1
        assert pr["change_log"][0]["before"] == {"budget": 100000, "end_date": "2027-03-31"}
        own = mk(c["operations"], "project_changes", {"project_id": p["id"], "title": f"TEST own {U}", "reason": "x", "cost_impact": 1})
        act(c["operations"], "project_changes", own["id"], "submit")
        assert act(c["operations"], "project_changes", own["id"], "approve").status_code == 403


# ---------- Support SLA ----------
class TestSupport:
    def test_calendar_math(self):
        from release_b import add_business, business_between
        s = {"business_hours": True, "work_days": [0, 1, 2, 3, 4], "start": "09:00", "end": "18:00", "holidays": ["2026-12-14"]}
        ist = timezone(timedelta(hours=5, minutes=30))
        sat = datetime(2026, 12, 12, 17, 0, tzinfo=ist)
        due = add_business(sat, 120, s).astimezone(ist)
        assert due == datetime(2026, 12, 15, 11, 0, tzinfo=ist)
        fri = datetime(2026, 12, 11, 17, 0, tzinfo=ist)
        assert add_business(fri, 120, s).astimezone(ist) == datetime(2026, 12, 15, 10, 0, tzinfo=ist)
        assert business_between(fri, datetime(2026, 12, 15, 10, 0, tzinfo=ist), s) == 120
        assert add_business(sat, 120, {**s, "business_hours": False}).astimezone(ist) == datetime(2026, 12, 12, 19, 0, tzinfo=ist)

    def test_settings_rbac_and_validation(self, c, tokens):
        assert c["sales"].get("/support/settings").status_code == 403
        assert c["support"].get("/support/settings").status_code == 200
        assert c["support"].s.put(BASE + "/support/settings", json={"reopen_policy": "restart"}, timeout=30).status_code == 403
        for bad in ({"start": "25:00"}, {"start": "18:00", "end": "09:00"}, {"work_days": []}, {"reopen_policy": "x"}, {"holidays": ["notadate"]}, {"supervisors": {"*": "user_nope"}}):
            assert c["admin"].s.put(BASE + "/support/settings", json=bad, timeout=30).status_code == 422, bad
        r = c["admin"].s.put(BASE + "/support/settings", json={"business_hours": True, "work_days": [0, 1, 2, 3, 4], "start": "09:00", "end": "18:00", "holidays": [],
                                                              "reopen_window_days": 7, "reopen_policy": "resume", "supervisors": {"*": tokens["support"]["user_id"]}}, timeout=30)
        assert r.status_code == 200, r.text

    def test_ticket_pause_resume_reopen(self, c):
        from release_b import business_between
        cal = MDB.organizations.find_one({"tenant_id": TEN})["support"]
        t = mk(c["member"], "tickets", {"subject": f"TEST SLA {U}", "priority": "low"})
        created = datetime.fromisoformat(t["created_at"]) if t.get("created_at") else datetime.now(timezone.utc)
        assert t["sla_calendar"] == "business"
        assert abs(business_between(created, datetime.fromisoformat(t["resolution_due"]), cal) - 48 * 60) < 2
        assert c["support"].patch(f"/v1/tickets/{t['id']}", {"status": "closed", "version": t["version"]}).status_code in (200, 409, 422)
        assert MDB.tickets.find_one({"id": t["id"]})["status"] == "open"
        assert act(c["member"], "tickets", t["id"], "pause", {"reason": "x"}).status_code == 403
        assert act(c["support"], "tickets", t["id"], "pause").status_code == 422
        r = act(c["support"], "tickets", t["id"], "pause", {"reason": "Need logs"})
        assert r.status_code == 200 and r.json()["status"] == "pending" and r.json()["sla_paused"]
        left = r.json()["sla_left"]["res"]
        MDB.tickets.update_one({"id": t["id"]}, {"$set": {"resolution_due": "2000-01-01T00:00:00+00:00"}})
        r = act(c["member"], "tickets", t["id"], "reply", {"message": "Here are the logs"})
        assert r.status_code == 200 and r.json()["status"] == "open", r.text
        due = datetime.fromisoformat(r.json()["resolution_due"])
        assert abs(business_between(datetime.now(timezone.utc), due, cal) - left) < 3
        assert r.json()["pause_log"][0]["resumed_at"]
        assert act(c["member"], "tickets", t["id"], "resolve").status_code == 403
        assert act(c["support"], "tickets", t["id"], "resolve").json()["status"] == "resolved"
        assert act(c["support"], "tickets", t["id"], "reopen").status_code == 422
        r = act(c["member"], "tickets", t["id"], "reopen", {"reason": "Still broken"})
        assert r.status_code == 200 and r.json()["reopen_log"][0]["policy"] == "resume"
        assert abs(business_between(datetime.now(timezone.utc), datetime.fromisoformat(r.json()["resolution_due"]), cal) - left) < 5
        act(c["support"], "tickets", t["id"], "resolve")
        c["admin"].s.put(BASE + "/support/settings", json={"reopen_policy": "restart"}, timeout=30)
        r = act(c["member"], "tickets", t["id"], "reopen", {"reason": "Again"})
        assert abs(business_between(datetime.now(timezone.utc), datetime.fromisoformat(r.json()["resolution_due"]), cal) - 48 * 60) < 3
        act(c["support"], "tickets", t["id"], "resolve")
        MDB.tickets.update_one({"id": t["id"]}, {"$set": {"resolved_at": (datetime.now(timezone.utc) - timedelta(days=8)).isoformat()}})
        r = act(c["member"], "tickets", t["id"], "reopen", {"reason": "late"})
        assert r.status_code == 409 and "new ticket" in r.text
        assert act(c["support"], "tickets", t["id"], "close").json()["status"] == "closed"
        S["t"] = t

    def test_breach_alerts_supervisor_and_skips_paused(self, c, tokens):
        t1 = mk(c["member"], "tickets", {"subject": f"TEST breach {U}", "priority": "urgent"})
        t2 = mk(c["member"], "tickets", {"subject": f"TEST paused {U}", "priority": "urgent"})
        act(c["support"], "tickets", t2["id"], "pause", {"reason": "waiting"})
        past = "2000-01-01T00:00:00+00:00"
        MDB.tickets.update_many({"id": {"$in": [t1["id"], t2["id"]]}}, {"$set": {"first_response_due": past, "resolution_due": past}})
        r = requests.post(BASE + "/cron/sla-escalation", headers={"Authorization": f"Bearer {os.environ['WEBHOOK_CRON_SECRET']}", "x-webhook-id": f"test-{U}"}, timeout=30)
        assert r.status_code == 200
        for _ in range(20):
            if MDB.tickets.find_one({"id": t1["id"]}).get("escalated_to"):
                break
            time.sleep(0.5)
        g1, g2 = MDB.tickets.find_one({"id": t1["id"]}), MDB.tickets.find_one({"id": t2["id"]})
        assert g1["escalated_to"] == tokens["support"]["user_id"] and g1["sla_breach"] == "resolution"
        assert not g2.get("sla_breach")
        al = c["support"].get("/alerts").json()["items"]
        assert any(t1["number"] in a["title"] and a["kind"] == "sla_breach" for a in al)
