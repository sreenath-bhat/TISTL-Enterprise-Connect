# Iteration 5: multi-tenancy, subscriptions (platform super admin), invites/seat limits, plan entitlements,
# read-only expiry, HR (employees, leave, attendance, documents, appraisals) and payroll with Indian deductions.
# Run serially: pytest tests/test_iteration5_tenancy_hr.py -n 0
import io
import os
from datetime import date

import pytest
from pymongo import MongoClient

from conftest import BASE  # noqa: F401

ENV = dict(l.strip().split("=", 1) for l in open("/app/backend/.env") if "=" in l and not l.startswith("#"))
MDB = MongoClient(ENV["MONGO_URL"].strip('"'))[ENV["DB_NAME"].strip('"')]
DEMO = "tistl-demo"
OPS_EMAIL = "ec.ops+clerk_test@example.com"


def _plan(name):
    return MDB.plans.find_one({"name": name}, {"_id": 0})


# ---------------- Platform super admin ----------------
class TestPlatformAccess:
    @pytest.mark.parametrize("role", ["hr", "finance", "member", "sales"])
    def test_non_super_403(self, c, role):
        assert c[role].get("/platform/plans").status_code == 403
        assert c[role].get("/platform/tenants").status_code == 403
        assert c[role].post("/platform/tenants", json={}).status_code in (403, 422)

    def test_super_lists_plans(self, c):
        r = c["admin"].get("/platform/plans")
        assert r.status_code == 200
        names = [p["name"] for p in r.json()]
        assert {"Basic", "Advanced", "Premium"} <= set(names)
        basic = next(p for p in r.json() if p["name"] == "Basic")
        assert set(basic["modules"]) == {"crm", "finance"}

    def test_plan_create_update_validation(self, c):
        bad = c["admin"].post("/platform/plans", json={"name": "TEST_bad", "price_monthly": 1, "price_yearly": 1, "max_users": 0, "modules": ["crm"]})
        assert bad.status_code == 422
        bad2 = c["admin"].post("/platform/plans", json={"name": "TEST_bad", "price_monthly": 1, "price_yearly": 1, "max_users": 1, "modules": ["xyz"]})
        assert bad2.status_code == 422
        r = c["admin"].post("/platform/plans", json={"name": "TEST_plan", "price_monthly": 100, "price_yearly": 1000, "max_users": 2, "modules": ["crm"]})
        assert r.status_code == 201
        pid = r.json()["id"]
        try:
            u = c["admin"].s.put(f"{BASE}/platform/plans/{pid}", json={"name": "TEST_plan2", "price_monthly": 200, "price_yearly": 2000, "max_users": 3, "modules": ["crm", "hr"]}, timeout=30)
            assert u.status_code == 200 and u.json()["name"] == "TEST_plan2" and u.json()["max_users"] == 3
            assert any(p["id"] == pid and p["price_monthly"] == 200 for p in c["admin"].get("/platform/plans").json())
        finally:
            MDB.plans.delete_one({"id": pid})


# ---------------- Tenant onboarding, isolation, invites, entitlements, expiry ----------------
@pytest.fixture(scope="class")
def test_tenant(c):
    basic = _plan("Basic")
    r = c["admin"].post("/platform/tenants", json={"name": "TEST_Tenant Iter5", "admin_email": "test_iter5_admin@example.com",
                                                   "admin_name": "TEST Admin", "plan_id": basic["id"], "cycle": "monthly", "start_date": "2026-12-15"})
    assert r.status_code == 201, r.text
    org = r.json()
    tid = org["tenant_id"]
    ops = MDB.users.find_one({"email": OPS_EMAIL})
    MDB.users.update_one({"email": OPS_EMAIL}, {"$set": {"tenant_id": tid, "role": "admin"}})
    yield org
    MDB.users.update_one({"email": OPS_EMAIL}, {"$set": {"tenant_id": ops["tenant_id"], "role": ops["role"]}})
    for name in MDB.list_collection_names():
        if name in ("users",):
            continue
        MDB[name].delete_many({"tenant_id": tid})
    MDB.counters.delete_many({"_id": {"$regex": f"^{tid}:"}})
    MDB.organizations.delete_many({"tenant_id": tid})


class TestTenancy:
    def test_onboard_expiry_monthly(self, test_tenant):
        sub = test_tenant["subscription"]
        assert sub["start_date"] == "2026-12-15" and sub["expiry_date"] == "2027-01-14"
        assert sub["plan_name"] == "Basic" and sub["max_users"] == 5 and sub["price"] == 1499

    def test_duplicate_admin_email_409(self, c, test_tenant):
        r = c["admin"].post("/platform/tenants", json={"name": "TEST_dup", "admin_email": "ec.member+clerk_test@example.com",
                                                       "plan_id": _plan("Basic")["id"], "cycle": "monthly", "start_date": "2026-12-15"})
        assert r.status_code == 409

    def test_tenant_listed_with_seats(self, c, test_tenant):
        t = next(o for o in c["admin"].get("/platform/tenants").json() if o["tenant_id"] == test_tenant["tenant_id"])
        assert t["pending_invites"] == 1

    def test_me_in_new_tenant_modules(self, c, test_tenant):
        me = c["operations"].get("/me").json()
        assert me["user"]["tenant_id"] == test_tenant["tenant_id"]
        assert set(me["user"]["plan_modules"]) == {"crm", "finance", "work"}  # workspace is always on
        assert "inventory" not in me["modules"] and "hr" not in me["modules"]

    @pytest.mark.parametrize("ent", ["items", "projects", "tickets", "employees", "payroll_runs"])
    def test_plan_blocks_modules(self, c, test_tenant, ent):
        r = c["operations"].get(f"/v1/{ent}")
        assert r.status_code == 403 and "subscription plan" in r.json()["detail"]

    def test_hr_self_service_blocked(self, c, test_tenant):
        assert c["operations"].post("/hr/attendance/in").status_code == 403
        assert c["operations"].get("/hr/org-chart").status_code == 403

    def test_isolation(self, c, test_tenant):
        assert c["operations"].get("/v1/accounts").json()["total"] == 0
        r = c["operations"].post("/v1/accounts", json={"name": "TEST_IsoAccount5", "state": "Karnataka"})
        assert r.status_code == 201, r.text
        aid = r.json()["id"]
        assert c["admin"].get(f"/v1/accounts/{aid}").status_code == 404
        assert c["admin"].get("/v1/accounts?q=TEST_IsoAccount5").json()["total"] == 0
        demo = c["admin"].get("/v1/accounts?limit=1").json()["items"][0]
        assert c["operations"].get(f"/v1/accounts/{demo['id']}").status_code == 404
        users = c["operations"].get("/users").json()
        assert all(u["tenant_id"] == test_tenant["tenant_id"] for u in users["users"])

    def test_lead_round_robin_stays_in_tenant(self, c, test_tenant):
        r = c["operations"].post("/v1/leads", json={"name": "TEST_Lead5", "company": "TEST Co", "email": "test_lead5@example.com", "source": "website"})
        assert r.status_code == 201, r.text
        owner = r.json().get("owner_id")
        demo_sales = {u["user_id"] for u in MDB.users.find({"tenant_id": DEMO, "role": "sales"})}
        assert owner not in demo_sales, f"Lead in new tenant assigned to demo-tenant sales user {owner} ({r.json().get('owner_name')})"

    def test_invites_and_seat_limit(self, c, test_tenant):
        cl = c["operations"]
        seats = cl.get("/users").json()["seats"]
        assert seats["limit"] == 5 and seats["used"] == 1 and seats["pending"] == 1
        ids = []
        for i in range(3):
            r = cl.post("/invites", json={"email": f"test_iter5_u{i}@example.com", "role": "sales"})
            assert r.status_code == 201, r.text
            ids.append(r.json()["id"])
        over = cl.post("/invites", json={"email": "test_iter5_over@example.com", "role": "member"})
        assert over.status_code == 409 and "limit" in over.json()["detail"].lower()
        assert cl.s.delete(f"{BASE}/invites/{ids[0]}", timeout=30).status_code == 200
        assert cl.post("/invites", json={"email": "test_iter5_over@example.com", "role": "member"}).status_code == 201
        assert cl.post("/invites", json={"email": "ec.member+clerk_test@example.com", "role": "member"}).status_code == 409

    def test_expired_read_only(self, c, test_tenant):
        tid = test_tenant["tenant_id"]
        r = c["admin"].s.put(f"{BASE}/platform/tenants/{tid}/subscription", json={"plan_id": _plan("Basic")["id"], "cycle": "monthly", "start_date": "2025-01-01"}, timeout=30)
        assert r.status_code == 200 and r.json()["expiry_date"] == "2025-01-31"
        try:
            me = c["operations"].get("/me").json()
            assert me["user"]["read_only"] is True
            assert c["operations"].get("/v1/accounts").status_code == 200
            w = c["operations"].post("/v1/accounts", json={"name": "TEST_ro", "state": "Karnataka"})
            assert w.status_code == 403 and "read-only" in w.json()["detail"]
        finally:
            r = c["admin"].s.put(f"{BASE}/platform/tenants/{tid}/subscription", json={"plan_id": _plan("Basic")["id"], "cycle": "yearly", "start_date": "2026-12-15"}, timeout=30)
            assert r.json()["expiry_date"] == "2027-12-14"

    def test_non_entity_endpoints_respect_plan(self, c, test_tenant):
        # Basic plan (crm, finance): inventory stock + HR/inventory reports must be blocked too
        stock = c["operations"].get("/inventory/stock").status_code
        rep = c["operations"].get("/reports/R-060").status_code
        cat = c["operations"].get("/reports").json()
        mods = {r.get("module") for r in (cat if isinstance(cat, list) else cat.get("items", []))}
        print("stock", stock, "R-060", rep, "catalog modules", mods)
        assert stock == 403, "GET /inventory/stock ignores plan entitlement"
        assert rep == 403, "HR report R-060 reachable on Basic plan"
        assert "hr" not in mods and "inventory" not in mods

    def test_expired_blocks_admin_writes(self, c, test_tenant):
        tid = test_tenant["tenant_id"]
        c["admin"].s.put(f"{BASE}/platform/tenants/{tid}/subscription", json={"plan_id": _plan("Basic")["id"], "cycle": "monthly", "start_date": "2025-01-01"}, timeout=30)
        try:
            r = c["operations"].patch("/organization", json={"city": "TEST_ro_city"})
            assert r.status_code == 403, "PATCH /organization allowed while subscription expired (read-only)"
        finally:
            c["admin"].s.put(f"{BASE}/platform/tenants/{tid}/subscription", json={"plan_id": _plan("Basic")["id"], "cycle": "yearly", "start_date": "2026-12-15"}, timeout=30)

    def test_suspend_activate(self, c, test_tenant):
        tid = test_tenant["tenant_id"]
        assert c["admin"].s.put(f"{BASE}/platform/tenants/{DEMO}/status", json={"status": "suspended"}, timeout=30).status_code == 409
        assert c["admin"].s.put(f"{BASE}/platform/tenants/{tid}/status", json={"status": "suspended"}, timeout=30).status_code == 200
        try:
            assert c["operations"].get("/v1/accounts").status_code == 403
        finally:
            assert c["admin"].s.put(f"{BASE}/platform/tenants/{tid}/status", json={"status": "active"}, timeout=30).status_code == 200
        assert c["operations"].get("/v1/accounts").status_code == 200


# ---------------- HR & payroll (demo tenant) ----------------
@pytest.fixture(scope="class")
def cleanup():
    ids = {"employees": [], "leave_requests": [], "appraisals": [], "employee_documents": [], "payroll_runs": [], "journals": [], "files": [], "attendance": []}
    yield ids
    for coll, lst in ids.items():
        if lst:
            MDB[coll].delete_many({"id": {"$in": lst}})
    if ids["payroll_runs"]:
        MDB.payslips.delete_many({"run_id": {"$in": ids["payroll_runs"]}})


def _emp(c, role):
    return c[role].get("/me").json()["employee"]


class TestHR:
    def test_hr_employees_crud(self, c, cleanup):
        lst = c["hr"].get("/v1/employees?limit=100").json()
        assert lst["total"] >= 8
        dep = c["hr"].get("/v1/departments").json()["items"][0]
        r = c["hr"].post("/v1/employees", json={"name": "TEST_Emp5", "email": "TEST_emp5@example.com", "department_id": dep["id"], "ctc_annual": 600000})
        assert r.status_code == 201, r.text
        e = r.json()
        cleanup["employees"].append(e["id"])
        assert e["email"] == "test_emp5@example.com" and e["department_name"] == dep["name"]
        u = c["hr"].patch(f"/v1/employees/{e['id']}", json={"designation": "QA", "version": e["version"]})
        assert u.status_code == 200 and u.json()["designation"] == "QA"
        assert c["hr"].post("/v1/employees", json={"name": "TEST_dup", "email": "test_emp5@example.com"}).status_code == 409
        assert c["member"].post("/v1/employees", json={"name": "TEST_x", "email": "test_x5@example.com"}).status_code == 403

    def test_member_sees_only_self(self, c):
        lst = c["member"].get("/v1/employees?limit=100").json()
        assert lst["total"] == 1 and lst["items"][0]["email"] == "ec.member+clerk_test@example.com"
        slips = c["member"].get("/v1/payslips?limit=100").json()["items"]
        assert slips and all(s["employee_email"] == "ec.member+clerk_test@example.com" for s in slips)
        other = c["hr"].get("/v1/employees?q=Ananya").json()["items"][0]
        assert c["member"].get(f"/v1/employees/{other['id']}").status_code == 404
        assert c["member"].get("/v1/payroll_runs").status_code == 403

    def test_member_patch_ignores_ctc_and_validates_nominees(self, c):
        me = c["member"].get(f"/v1/employees/{_emp(c, 'member')['id']}").json()
        r = c["member"].patch(f"/v1/employees/{me['id']}", json={"ctc_annual": 9999999, "phone": me.get("phone"), "designation": "CEO"})
        assert r.status_code == 200 and r.json()["ctc_annual"] == me["ctc_annual"] and r.json()["designation"] == me["designation"]
        bad = c["member"].patch(f"/v1/employees/{me['id']}", json={"nominees": [{"name": "A", "share_pct": 60}, {"name": "B", "share_pct": 50}]})
        assert bad.status_code == 422
        fam = c["member"].patch(f"/v1/employees/{me['id']}", json={"family": [{"name": "TEST_Kid", "relation": "child"}], "nominees": me.get("nominees")})
        assert fam.status_code == 200 and fam.json()["family"][0]["name"] == "TEST_Kid"
        c["member"].patch(f"/v1/employees/{me['id']}", json={"family": me.get("family") or []})

    def test_leave_flow(self, c, cleanup):
        bal = c["member"].get("/hr/leave-balance").json()
        assert bal["CL"]["quota"] == 12
        over = c["member"].post("/v1/leave_requests", json={"leave_type": "EL", "from_date": "2031-03-01", "to_date": "2031-04-30"})
        assert over.status_code == 422
        r = c["member"].post("/v1/leave_requests", json={"leave_type": "CL", "from_date": "2031-03-02", "to_date": "2031-03-02", "reason": "TEST"})
        assert r.status_code == 201, r.text
        lv = r.json()
        cleanup["leave_requests"].append(lv["id"])
        assert lv["days"] == 1 and lv["manager_email"] == "ec.admin+clerk_test@example.com"
        assert c["member"].post(f"/v1/leave_requests/{lv['id']}/actions/approve").status_code == 403
        a = c["admin"].post(f"/v1/leave_requests/{lv['id']}/actions/approve")
        assert a.status_code == 200 and a.json()["status"] == "approved"
        r2 = c["member"].post("/v1/leave_requests", json={"leave_type": "SL", "from_date": "2031-03-05", "to_date": "2031-03-06", "reason": "TEST"})
        lv2 = r2.json()
        cleanup["leave_requests"].append(lv2["id"])
        assert c["hr"].post(f"/v1/leave_requests/{lv2['id']}/actions/reject").status_code == 422
        rj = c["hr"].post(f"/v1/leave_requests/{lv2['id']}/actions/reject", json={"reason": "TEST busy"})
        assert rj.status_code == 200 and rj.json()["status"] == "rejected"

    def test_leave_patch_cannot_bypass_balance(self, c, cleanup):
        r = c["member"].post("/v1/leave_requests", json={"leave_type": "CL", "from_date": "2031-05-04", "to_date": "2031-05-04", "reason": "TEST"})
        lv = r.json()
        cleanup["leave_requests"].append(lv["id"])
        p = c["member"].patch(f"/v1/leave_requests/{lv['id']}", json={"to_date": "2031-06-30"})
        assert p.status_code == 422, f"PATCH extended leave to {p.json().get('days')} days beyond CL balance"

    def test_attendance_clock(self, c, cleanup):
        before = MDB.attendance.find_one({"employee_email": "ec.member+clerk_test@example.com", "date": {"$regex": "^"}, "mode": "web"}, sort=[("created_at", -1)])
        r = c["member"].post("/hr/attendance/in")
        assert r.status_code in (201, 200, 409), r.text
        if r.status_code != 409:
            cleanup["attendance"].append(r.json()["id"])
            assert c["member"].post("/hr/attendance/in").status_code == 409
            o = c["member"].post("/hr/attendance/out")
            assert o.status_code == 200 and o.json()["check_out"]
        assert c["hr"].get("/v1/attendance?limit=5").json()["total"] > 0

    def test_documents_upload_and_download_auth(self, c, cleanup):
        pdf = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF"
        up = c["member"].s.post(f"{BASE}/files", files={"file": ("TEST_resume.pdf", io.BytesIO(pdf), "application/pdf")}, timeout=60)
        assert up.status_code == 201, up.text
        fid = up.json()["file_id"]
        cleanup["files"].append(fid)
        bad = c["member"].s.post(f"{BASE}/files", files={"file": ("x.exe", io.BytesIO(b"MZ"), "application/octet-stream")}, timeout=30)
        assert bad.status_code == 422
        d = c["member"].post("/v1/employee_documents", json={"doc_type": "resume", "file_id": fid, "title": "TEST resume"})
        assert d.status_code == 201, d.text
        cleanup["employee_documents"].append(d.json()["id"])
        assert c["member"].get(f"/files/{fid}").content == pdf
        assert c["hr"].get(f"/files/{fid}").status_code == 200
        assert c["sales"].get(f"/files/{fid}").status_code == 403

    def test_file_id_reference_cannot_grant_access(self, c, cleanup):
        # sales references member's file in its own employee_document -> must not unlock download
        pdf = b"%PDF-1.4 TEST other"
        fid = c["member"].s.post(f"{BASE}/files", files={"file": ("TEST_edu.pdf", io.BytesIO(pdf), "application/pdf")}, timeout=60).json()["file_id"]
        cleanup["files"].append(fid)
        d = c["sales"].post("/v1/employee_documents", json={"doc_type": "education", "file_id": fid, "title": "TEST steal"})
        if d.status_code == 201:
            cleanup["employee_documents"].append(d.json()["id"])
        assert c["sales"].get(f"/files/{fid}").status_code == 403, "Any employee can read another's file by referencing its file_id"

    def test_appraisal_flow(self, c, cleanup):
        emp = _emp(c, "member")
        orig = MDB.employees.find_one({"id": emp["id"]}, {"_id": 0, "rating": 1, "last_appraisal": 1})
        r = c["hr"].post("/v1/appraisals", json={"employee_id": emp["id"], "cycle": "TEST_FY31", "goals": "TEST"})
        assert r.status_code == 201, r.text
        ap = r.json()
        cleanup["appraisals"].append(ap["id"])
        assert c["member"].post(f"/v1/appraisals/{ap['id']}/actions/self_submit", json={"self_rating": 9}).status_code == 422
        s = c["member"].post(f"/v1/appraisals/{ap['id']}/actions/self_submit", json={"self_rating": 4, "self_comments": "TEST"})
        assert s.status_code == 200 and s.json()["status"] == "manager_review"
        assert c["member"].post(f"/v1/appraisals/{ap['id']}/actions/manager_submit", json={"manager_rating": 5}).status_code == 403
        m = c["admin"].post(f"/v1/appraisals/{ap['id']}/actions/manager_submit", json={"manager_rating": 3, "manager_comments": "TEST"})
        assert m.status_code == 200 and m.json()["final_rating"] == 3
        assert MDB.employees.find_one({"id": emp["id"]})["rating"] == 3
        MDB.employees.update_one({"id": emp["id"]}, {"$set": {k: orig.get(k) for k in ("rating", "last_appraisal")}} if orig.get("rating") else {"$unset": {"rating": "", "last_appraisal": ""}})

    def test_payroll_compute_and_finalize(self, c, cleanup):
        month = "2031-01"
        assert not MDB.payroll_runs.find_one({"tenant_id": DEMO, "month": month})
        r = c["hr"].post("/v1/payroll_runs", json={"month": month})
        assert r.status_code == 201, r.text
        run = r.json()
        cleanup["payroll_runs"].append(run["id"])
        assert c["hr"].post("/v1/payroll_runs", json={"month": month}).status_code == 409
        assert c["hr"].post("/v1/payroll_runs", json={"month": "2031-13"}).status_code == 422
        slips = {s["employee_email"]: s for s in c["hr"].get(f"/hr/payroll/{run['id']}/payslips").json()}
        m = slips["ec.member+clerk_test@example.com"]
        assert (m["gross"], m["basic"], m["pf"], m["esi"], m["professional_tax"], m["tds"], m["net_pay"]) == (75000, 37500, 1800, 0, 200, 0, 73000)
        s = slips["ec.sales+clerk_test@example.com"]
        assert s["tds"] == 20041.67 and s["pf"] == 1800
        rv = slips["ravi.kumar@tistl.example"]
        assert (rv["gross"], rv["esi"], rv["pf"], rv["professional_tax"]) == (18000, 135, 1080, 0)
        assert c["member"].get(f"/hr/payroll/{run['id']}/payslips").status_code == 403
        assert c["finance"].get(f"/hr/payroll/{run['id']}/payslips").status_code == 200
        assert c["finance"].post(f"/v1/payroll_runs/{run['id']}/actions/finalize").status_code == 409
        assert c["finance"].post(f"/v1/payroll_runs/{run['id']}/actions/submit").status_code == 403
        assert c["hr"].post(f"/v1/payroll_runs/{run['id']}/actions/submit").status_code == 200
        assert c["hr"].post(f"/v1/payroll_runs/{run['id']}/actions/finalize").status_code == 403
        f = c["finance"].post(f"/v1/payroll_runs/{run['id']}/actions/finalize")
        assert f.status_code == 200 and f.json()["status"] == "finalized"
        jid = MDB.payroll_runs.find_one({"id": run["id"]})["journal_id"]
        cleanup["journals"].append(jid)
        j = MDB.journals.find_one({"id": jid})
        lines = {l["account_code"]: (l["debit"], l["credit"]) for l in j["lines"]}
        assert lines["5200"][0] == run["gross"] and lines["2200"][1] == run["net"] and lines["2300"][1] == run["deductions"]
        assert c["finance"].post(f"/v1/payroll_runs/{run['id']}/actions/finalize").status_code == 409
        assert c["hr"].patch(f"/v1/payroll_runs/{run['id']}", json={"month": "2031-02"}).status_code == 409

    @pytest.mark.parametrize("rid", ["R-060", "R-061", "R-062", "R-063", "R-064", "R-065"])
    def test_hr_reports(self, c, rid):
        r = c["hr"].get(f"/reports/{rid}")
        assert r.status_code == 200, r.text
        assert c["sales"].get(f"/reports/{rid}").status_code == 403

    def test_org_chart_and_policies(self, c):
        oc = c["member"].get("/hr/org-chart")
        assert oc.status_code == 200 and len(oc.json()) >= 8
        assert c["member"].get("/v1/hr_documents").json()["total"] >= 5
        assert c["member"].post("/v1/hr_documents", json={"title": "TEST", "category": "policy"}).status_code == 403
