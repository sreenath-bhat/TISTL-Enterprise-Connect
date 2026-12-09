# Iteration 6: billing page API, invite/onboard emails, expiry-reminder cron, PF ECR / ESI challan, Form 16, TAN
import os
import time
from datetime import date, timedelta

import pytest
import requests
from dotenv import dotenv_values
from pymongo import MongoClient

from conftest import BASE

ENV = dotenv_values("/app/backend/.env")
MDB = MongoClient(ENV["MONGO_URL"])[ENV["DB_NAME"]]
DEMO = "tistl-demo"
CRON = ENV.get("WEBHOOK_CRON_SECRET", "")


def run_id():
    return MDB.payroll_runs.find_one({"tenant_id": DEMO, "status": "finalized"}, {"_id": 0})["id"]


# ---------- Billing ----------
class TestBilling:
    def test_admin_billing(self, c):
        r = c["admin"].get("/billing")
        assert r.status_code == 200, r.text
        d = r.json()
        # iteration 7: live PayU keys are now injected via process env; Razorpay still unconfigured
        assert d["configured"] is True and d["providers"] == ["payu"] and d["gst_rate"] == 18
        assert d["subscription"]["plan_name"] == "Premium" and len(d["plans"]) >= 3

    @pytest.mark.parametrize("role", ["hr", "finance", "member", "sales"])
    def test_non_admin_403(self, c, role):
        assert c[role].get("/billing").status_code == 403

    def test_orders_503(self, c):
        pid = MDB.plans.find_one({"name": "Premium"})["id"]
        r = c["admin"].post("/billing/order", json={"plan_id": pid, "cycle": "monthly"})
        assert r.status_code == 503 and "not configured" in r.json()["detail"], r.text

    def test_payu_order_fields(self, c):
        # PayU configured: order returns hosted-checkout form; record left 'created' (cleaned up by txnid)
        pid = MDB.plans.find_one({"name": "Premium"})["id"]
        r = c["admin"].post("/billing/payu/order", json={"plan_id": pid, "cycle": "monthly"})
        assert r.status_code == 200, r.text
        f = r.json()["fields"]
        try:
            assert f["amount"] == "9438.82" and len(f["hash"]) == 128 and f["surl"].endswith("/api/billing/payu/callback")
            assert MDB.billing_payments.find_one({"order_id": f["txnid"]})["status"] == "created"
        finally:
            MDB.billing_payments.delete_one({"order_id": f["txnid"], "status": "created"})

    def test_order_non_admin_403(self, c):
        assert c["member"].post("/billing/order", json={"plan_id": "x", "cycle": "monthly"}).status_code == 403

    def test_webhook_unconfigured(self, c):
        r = requests.post(BASE + "/billing/webhook", data="{}", headers={"X-Razorpay-Signature": "x"}, timeout=30)
        assert r.status_code == 503

    def test_payu_callback_unconfigured_redirects_invalid(self):
        r = requests.post(BASE + "/billing/payu/callback", data={"txnid": "nope"}, allow_redirects=False, timeout=30)
        assert r.status_code == 303 and "payment=invalid" in r.headers["location"]


# ---------- Invite / onboarding email ----------
@pytest.fixture(scope="class")
def created():
    d = {"invites": [], "tenants": [], "users": []}
    yield d
    if d["invites"]:
        MDB.invites.delete_many({"id": {"$in": d["invites"]}})
    for tid in d["tenants"]:
        assert tid != DEMO
        for col in MDB.list_collection_names():
            MDB[col].delete_many({"tenant_id": tid})
        MDB.reminders.delete_many({"tenant_id": tid})
    if d["users"]:
        MDB.users.delete_many({"user_id": {"$in": d["users"]}})


def wait_email(iid, t=20):
    for _ in range(t):
        doc = MDB.invites.find_one({"id": iid})
        if doc.get("email_status"):
            return doc
        time.sleep(1)
    return MDB.invites.find_one({"id": iid})


class TestEmails:
    def test_invite_email_sent(self, c, created):
        r = c["admin"].post("/invites", json={"email": "delivered@resend.dev", "role": "member", "name": "TEST_Invitee"})
        assert r.status_code == 201, r.text
        iid = r.json()["id"]
        created["invites"].append(iid)
        doc = wait_email(iid)
        assert doc.get("email_status") == "sent" and doc.get("email_id"), doc
        assert c["admin"].s.delete(BASE + f"/invites/{iid}", timeout=30).status_code == 200

    def test_onboard_emails_admin(self, c, created):
        plan = MDB.plans.find_one({"name": "Basic"})
        r = c["admin"].post("/platform/tenants", json={"name": "TEST_Iter6 Co", "admin_email": "delivered+iter6@resend.dev", "admin_name": "TEST Admin",
                                                        "plan_id": plan["id"], "cycle": "monthly", "start_date": date.today().isoformat()})
        assert r.status_code == 201, r.text
        tid = r.json()["tenant_id"]
        created["tenants"].append(tid)
        inv = MDB.invites.find_one({"tenant_id": tid})
        created["invites"].append(inv["id"])
        doc = wait_email(inv["id"])
        assert doc.get("email_status") == "sent", doc

    # ---------- Cron ----------
    def test_cron_unauthorized(self):
        assert requests.post(BASE + "/cron/expiry-reminders", timeout=30).status_code == 401
        assert requests.post(BASE + "/cron/expiry-reminders", headers={"Authorization": "Bearer wrong"}, timeout=30).status_code == 401

    def test_cron_reminder_once(self, created):
        assert CRON
        tid = created["tenants"][0]
        exp = (date.today() + timedelta(days=5)).isoformat()
        MDB.organizations.update_one({"tenant_id": tid}, {"$set": {"subscription.expiry_date": exp}})
        uid = "TEST_iter6_admin"
        MDB.users.insert_one({"user_id": uid, "tenant_id": tid, "role": "admin", "email": "delivered@resend.dev", "status": "active", "name": "TEST"})
        created["users"].append(uid)
        demo_exp = MDB.organizations.find_one({"tenant_id": DEMO})["subscription"]["expiry_date"]
        assert demo_exp > (date.today() + timedelta(days=7)).isoformat(), "demo tenant would email real admin"
        h = {"Authorization": f"Bearer {CRON}", "X-Webhook-Id": "TEST_iter6_run1"}
        try:
            r = requests.post(BASE + "/cron/expiry-reminders", headers=h, timeout=30)
            assert r.status_code == 200 and r.json() == {"ok": True}, r.text
            r2 = requests.post(BASE + "/cron/expiry-reminders", headers=h, timeout=30)
            assert r2.json().get("duplicate") is True
            for _ in range(15):
                if MDB.reminders.find_one({"_id": f"{tid}:{exp}"}):
                    break
                time.sleep(1)
            assert MDB.reminders.count_documents({"tenant_id": tid}) == 1
            h2 = {"Authorization": f"Bearer {CRON}", "X-Webhook-Id": "TEST_iter6_run2"}
            assert requests.post(BASE + "/cron/expiry-reminders", headers=h2, timeout=30).json() == {"ok": True}
            time.sleep(4)
            assert MDB.reminders.count_documents({"tenant_id": tid}) == 1
            assert not MDB.reminders.find_one({"tenant_id": DEMO})
        finally:
            MDB.cron_runs.delete_many({"_id": {"$in": ["TEST_iter6_run1", "TEST_iter6_run2"]}})


# ---------- Statutory exports ----------
class TestExports:
    def test_pf_ecr(self, c):
        rid = run_id()
        r = c["hr"].get(f"/hr/payroll/{rid}/pf-ecr")
        assert r.status_code == 200 and "attachment" in r.headers["content-disposition"] and ".txt" in r.headers["content-disposition"]
        slips = {s["employee_name"].upper(): s for s in MDB.payslips.find({"run_id": rid})}
        lines = r.text.strip().split("\n")
        assert len(lines) == len(slips)
        for ln in lines:
            f = ln.split("#~#")
            assert len(f) == 11, ln
            s = slips[f[1]]
            w = round(min(s["basic"], 15000))
            assert f[0] == str(s.get("uan", "")) and int(f[2]) == round(s["gross"])
            assert int(f[3]) == int(f[4]) == int(f[5]) == w
            assert int(f[6]) == round(w * 0.12) and int(f[7]) == round(w * 0.0833) <= 1250
            assert int(f[8]) == int(f[6]) - int(f[7]) and f[10] == "0"

    def test_esi(self, c):
        rid = run_id()
        r = c["hr"].get(f"/hr/payroll/{rid}/esi-challan")
        assert r.status_code == 200 and "csv" in r.headers["content-type"]
        rows = r.text.strip().split("\n")
        body, total = rows[1:-1], rows[-1].split(",")
        elig = [s for s in MDB.payslips.find({"run_id": rid}) if s["gross"] <= 21000]
        assert len(body) == len(elig) and total[1] == "TOTAL"
        te = sum(round(s["gross"] * 0.0075, 2) for s in elig)
        tr = sum(round(s["gross"] * 0.0325, 2) for s in elig)
        assert abs(float(total[4]) - te) < 0.02 and abs(float(total[5]) - tr) < 0.02

    @pytest.mark.parametrize("role", ["member", "finance", "sales"])
    def test_non_hr_403(self, c, role):
        rid = run_id()
        assert c[role].get(f"/hr/payroll/{rid}/pf-ecr").status_code == 403
        assert c[role].get(f"/hr/payroll/{rid}/esi-challan").status_code == 403

    def test_draft_409_and_404(self, c):
        r = c["hr"].post("/v1/payroll_runs", json={"month": "2031-04"})
        assert r.status_code in (200, 201), r.text
        rid = r.json()["id"]
        try:
            assert c["hr"].get(f"/hr/payroll/{rid}/pf-ecr").status_code == 409
            assert c["hr"].get(f"/hr/payroll/{rid}/esi-challan").status_code == 409
            assert c["hr"].get("/hr/payroll/nope/pf-ecr").status_code == 404
        finally:
            MDB.payslips.delete_many({"run_id": rid})
            MDB.payroll_runs.delete_one({"id": rid})


# ---------- Form 16 / TAN ----------
class TestForm16:
    def test_member_own(self, c, tokens):
        r = c["member"].get("/hr/form16?fy=2026-27")
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["employee"]["email"].lower() == tokens["member"]["email"].lower()
        b = d["part_b"]
        assert d["assessment_year"] == "2027-28"
        # iteration 7: standard deduction capped at gross
        assert b["standard_deduction"] == min(b["gross_salary"], 75000) and b["taxable_income"] == max(0, b["gross_salary"] - 75000)
        assert abs(sum(q["tds"] for q in d["part_a"]) - b["tds_deducted"]) < 0.02

    def test_member_cannot_pick_other(self, c, tokens):
        other = MDB.employees.find_one({"tenant_id": DEMO, "email": tokens["hr"]["email"]})
        d = c["member"].get(f"/hr/form16?fy=2026-27&employee_id={other['id']}").json()
        assert d["employee"]["email"].lower() == tokens["member"]["email"].lower()

    def test_hr_any(self, c, tokens):
        other = MDB.employees.find_one({"tenant_id": DEMO, "email": tokens["member"]["email"]})
        d = c["hr"].get(f"/hr/form16?fy=2026-27&employee_id={other['id']}").json()
        assert d["employee"]["email"].lower() == tokens["member"]["email"].lower()

    @pytest.mark.parametrize("fy", ["2026", "abcd-ef", "26-27"])
    def test_invalid_fy(self, c, fy):
        assert c["member"].get(f"/hr/form16?fy={fy}").status_code == 422

    def test_tan_saves(self, c):
        orig = MDB.organizations.find_one({"tenant_id": DEMO}).get("tan")
        try:
            r = c["admin"].patch("/organization", json={"tan": "BLRT12345E"})
            assert r.status_code == 200 and r.json()["tan"] == "BLRT12345E"
            assert c["member"].get("/hr/form16?fy=2026-27").json()["employer"]["tan"] == "BLRT12345E"
        finally:
            if orig is None:
                MDB.organizations.update_one({"tenant_id": DEMO}, {"$unset": {"tan": ""}})
            else:
                MDB.organizations.update_one({"tenant_id": DEMO}, {"$set": {"tan": orig}})
