# Iteration 10: Phase-2 lifecycles over HTTP — 3-way match, credit notes, bank reconciliation, project billing, SSO OIDC settings, digest toggle, cron auth.
# Run with: pytest tests/test_iteration10_lifecycle.py -n 0 -v  (sequential, shares state through module dict S)
import os
import sys
import uuid
from datetime import date

import pytest
import requests
from dotenv import load_dotenv

sys.path.insert(0, os.path.dirname(__file__))
from conftest import BASE  # noqa: E402

load_dotenv("/app/backend/.env")
from pymongo import MongoClient  # noqa: E402

MDB = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
TOK = "TEST_it10_" + uuid.uuid4().hex[:6]
S = {}
CREATED = {k: [] for k in ("purchase_orders", "bills", "invoices", "credit_notes", "payments", "project_milestones", "bank_lines", "journals")}


def act(cl, entity, rid, action, body=None):
    return cl.post(f"/v1/{entity}/{rid}/actions/{action}", body or {})


def track(entity, doc):
    CREATED[entity].append(doc["id"])
    if doc.get("journal_id"):
        CREATED["journals"].append(doc["journal_id"])
    return doc


@pytest.fixture(scope="module", autouse=True)
def cleanup():
    yield
    for p in MDB.payments.find({"id": {"$in": CREATED["payments"]}}, {"journal_id": 1}):
        if p.get("journal_id"):
            CREATED["journals"].append(p["journal_id"])
    for b in MDB.bank_lines.find({"id": {"$in": CREATED["bank_lines"]}}, {"journal_id": 1}):
        if b.get("journal_id"):
            CREATED["journals"].append(b["journal_id"])
    for coll in ("credit_notes", "bills", "invoices"):
        for d in MDB[coll].find({"id": {"$in": CREATED[coll]}}, {"journal_id": 1}):
            if d.get("journal_id"):
                CREATED["journals"].append(d["journal_id"])
    for coll, ids in CREATED.items():
        if ids:
            MDB[coll].delete_many({"id": {"$in": list(set(ids))}})


@pytest.fixture(scope="module")
def ctx(c):
    a = c["admin"]
    accs = a.get("/v1/accounts", params={"limit": 20}).json()["items"]
    vendors = a.get("/v1/vendors").json()["items"]
    whs = a.get("/v1/warehouses").json()["items"]
    projs = [p for p in a.get("/v1/projects", params={"limit": 100}).json()["items"] if p.get("account_id")]
    return {"acc": accs[0], "vendor": next(v for v in vendors if v.get("status") == "active"), "wh": whs[0], "proj": projs[0]}


# ---------- 3-way match ----------
class TestThreeWayMatch:
    def _po_bill(self, c, ctx, qty, recv):
        o, f = c["operations"], c["finance"]
        po = o.post("/v1/purchase_orders", {"vendor_id": ctx["vendor"]["id"], "warehouse_id": ctx["wh"]["id"],
                                            "lines": [{"description": f"{TOK} widget", "qty": qty, "rate": 1000, "gst_rate": 18}]})
        assert po.status_code == 201, po.text
        po = track("purchase_orders", po.json())
        assert act(o, "purchase_orders", po["id"], "submit").json()["status"] == "approved"
        r = act(o, "purchase_orders", po["id"], "receive", {"quantities": {"0": recv}})
        assert r.status_code == 200, r.text
        b = act(o, "purchase_orders", po["id"], "bill")
        assert b.status_code == 200, b.text
        bill = f.get(f"/v1/bills/{b.json()['bill_id']}").json()
        track("bills", bill)
        return po, bill

    def test_matched_bill_posts(self, c, ctx):
        f = c["finance"]
        po, bill = self._po_bill(c, ctx, 2, 2)
        m = act(f, "bills", bill["id"], "check_match")
        assert m.status_code == 200, m.text
        assert m.json()["match"]["status"] == "matched" and m.json()["match"]["issues"] == []
        p = act(f, "bills", bill["id"], "post")
        assert p.status_code == 200 and p.json()["status"] == "posted", p.text
        track("bills", p.json())

    def test_qty_and_rate_exception(self, c, ctx):
        f, o = c["finance"], c["operations"]
        po, bill = self._po_bill(c, ctx, 3, 1)
        lines = [{**bill["lines"][0], "qty": 2, "rate": 1100}]
        r = f.patch(f"/v1/bills/{bill['id']}", {"lines": lines, "version": bill.get("version")})
        assert r.status_code == 200, r.text
        p = act(f, "bills", bill["id"], "post")
        assert p.status_code == 409 and "3-way match failed" in p.text, p.text
        got = f.get(f"/v1/bills/{bill['id']}").json()
        assert got["match"]["status"] == "exception" and len(got["match"]["issues"]) == 2, got["match"]
        assert act(o, "bills", bill["id"], "post", {"override_reason": "x"}).status_code == 403
        ok = act(f, "bills", bill["id"], "post", {"override_reason": f"{TOK} agreed price rise"})
        assert ok.status_code == 200, ok.text
        track("bills", ok.json())
        got = f.get(f"/v1/bills/{bill['id']}").json()
        assert got["status"] == "posted" and got["match"]["override_reason"].startswith(TOK)
        assert MDB.audit_logs.find_one({"record_id": bill["id"], "action": "match_override"})

    def test_rate_within_tolerance(self, c, ctx):
        f = c["finance"]
        po, bill = self._po_bill(c, ctx, 1, 1)
        f.patch(f"/v1/bills/{bill['id']}", {"lines": [{**bill["lines"][0], "rate": 1015}], "version": bill.get("version")})
        m = act(f, "bills", bill["id"], "check_match").json()
        assert m["match"]["status"] == "matched", m["match"]

    def test_bill_without_po(self, c, ctx):
        f = c["finance"]
        b = f.post("/v1/bills", {"vendor_id": ctx["vendor"]["id"], "lines": [{"description": f"{TOK} misc", "qty": 1, "rate": 500, "gst_rate": 18}]})
        assert b.status_code == 201, b.text
        track("bills", b.json())
        p = act(f, "bills", b.json()["id"], "post")
        assert p.status_code == 200, p.text
        track("bills", p.json())


# ---------- Project billing + credit notes ----------
class TestMilestonesCreditNotes:
    def test_milestone_flow(self, c, ctx):
        a, f = c["admin"], c["finance"]
        pid = ctx["proj"]["id"]
        fin0 = a.get(f"/projects/{pid}/financials")
        assert fin0.status_code == 200, fin0.text
        S["fin0"] = fin0.json()
        assert {"revenue", "margin", "labour_cost", "expenses", "milestones_pending", "cost_rate"} <= set(S["fin0"])
        m = a.post("/v1/project_milestones", {"project_id": pid, "name": f"{TOK} design", "amount": 10000})
        assert m.status_code == 201, m.text
        m = track("project_milestones", m.json())
        assert m["status"] == "planned" and m["project_name"] == ctx["proj"]["name"]
        assert a.post("/v1/project_milestones", {"project_id": pid, "name": "x", "amount": 0}).status_code == 422
        assert act(a, "project_milestones", m["id"], "invoice").status_code == 409
        assert act(a, "project_milestones", m["id"], "complete").json()["status"] == "completed"
        r = act(a, "project_milestones", m["id"], "invoice")
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "invoiced"
        inv = f.get(f"/v1/invoices/{r.json()['invoice_id']}").json()
        track("invoices", inv)
        assert inv["status"] == "draft" and inv["subtotal"] == 10000 and inv["tax_total"] == 1800 and inv["project_id"] == pid
        assert act(a, "project_milestones", m["id"], "invoice").status_code == 409
        S["inv"] = inv

    def test_cn_against_draft_409(self, c):
        r = c["finance"].post("/v1/credit_notes", {"invoice_id": S["inv"]["id"], "taxable_amount": 100, "reason": f"{TOK} r"})
        assert r.status_code == 409, r.text

    def test_cn_post_flow(self, c, ctx):
        f, a = c["finance"], c["admin"]
        p = act(f, "invoices", S["inv"]["id"], "post")
        assert p.status_code == 200, p.text
        track("invoices", p.json())
        fin1 = a.get(f"/projects/{ctx['proj']['id']}/financials").json()
        assert round(fin1["revenue"] - S["fin0"]["revenue"], 2) == 10000
        assert c["sales"].post("/v1/credit_notes", {"invoice_id": S["inv"]["id"], "taxable_amount": 1, "reason": "x"}).status_code == 403
        assert f.post("/v1/credit_notes", {"invoice_id": S["inv"]["id"], "taxable_amount": 10001, "reason": "x"}).status_code == 422
        cn = f.post("/v1/credit_notes", {"invoice_id": S["inv"]["id"], "taxable_amount": 1000, "reason": f"{TOK} discount"})
        assert cn.status_code == 201, cn.text
        cn = track("credit_notes", cn.json())
        assert cn["tax_amount"] == 180 and cn["total"] == 1180 and cn["gst_rate"] == 18
        assert act(c["sales"], "credit_notes", cn["id"], "post").status_code == 403
        s = act(f, "credit_notes", cn["id"], "submit")
        assert s.json()["status"] == "approved", s.text
        pp = act(f, "credit_notes", cn["id"], "post")
        assert pp.status_code == 200, pp.text
        track("credit_notes", pp.json())
        assert pp.json()["status"] == "posted" and pp.json()["refund_due"] == 0
        j = f.get(f"/v1/journals/{pp.json()['journal_id']}").json()
        codes = {(l["account_code"], l["debit"], l["credit"]) for l in j["lines"]}
        assert ("4100", 1000, 0) in codes and ("2100", 180, 0) in codes and ("1100", 0, 1180) in codes, codes
        iv = f.get(f"/v1/invoices/{S['inv']['id']}").json()
        assert iv["balance"] == 11800 - 1180 and iv["credited"] == 1180
        assert act(f, "credit_notes", cn["id"], "post").status_code == 409
        fin2 = a.get(f"/projects/{ctx['proj']['id']}/financials").json()
        assert round(fin2["revenue"] - S["fin0"]["revenue"], 2) == 9000

    def test_cn_large_needs_approval_and_cap(self, c):
        f = c["finance"]
        inv = f.post("/v1/invoices", {"account_id": S["inv"]["account_id"], "lines": [{"description": f"{TOK} big", "qty": 1, "rate": 60000, "gst_rate": 18}]}).json()
        track("invoices", inv)
        track("invoices", act(f, "invoices", inv["id"], "post").json())
        cn = f.post("/v1/credit_notes", {"invoice_id": inv["id"], "taxable_amount": 50000, "reason": f"{TOK} big"}).json()
        track("credit_notes", cn)
        s = act(f, "credit_notes", cn["id"], "submit")
        assert s.json()["status"] == "pending_approval", s.text
        ap = MDB.approvals.find_one({"record_id": cn["id"]}, {"_id": 0})
        assert ap and ap["entity"] == "credit_notes"
        MDB.approvals.delete_one({"id": ap["id"]})
        r = f.post("/v1/credit_notes", {"invoice_id": inv["id"], "taxable_amount": 11000, "reason": "x"})
        assert r.status_code == 422, r.text

    def test_refund_due_on_paid_invoice(self, c):
        f = c["finance"]
        inv = f.post("/v1/invoices", {"account_id": S["inv"]["account_id"], "lines": [{"description": f"{TOK} r", "qty": 1, "rate": 1000, "gst_rate": 18}]}).json()
        track("invoices", inv)
        track("invoices", act(f, "invoices", inv["id"], "post").json())
        pay = f.post("/v1/payments", {"invoice_id": inv["id"], "amount": 1180})
        track("payments", pay.json())
        cn = track("credit_notes", f.post("/v1/credit_notes", {"invoice_id": inv["id"], "taxable_amount": 100, "reason": f"{TOK}"}).json())
        act(f, "credit_notes", cn["id"], "submit")
        pp = act(f, "credit_notes", cn["id"], "post").json()
        track("credit_notes", pp)
        assert pp["refund_due"] == 118 and pp["applied_to_invoice"] == 0, pp


# ---------- Bank reconciliation ----------
class TestBankRec:
    def test_rbac(self, c):
        for r in ("member", "sales", "operations"):
            assert c[r].post("/bank/import", {"csv": "date,description,amount\n2026-12-01,x,1"}).status_code == 403
            assert c[r].get("/bank/summary").status_code == 403

    def test_import_auto_manual_book(self, c):
        f = c["finance"]
        d = date.today().isoformat()
        inv = f.post("/v1/invoices", {"account_id": f.get("/v1/accounts", params={"limit": 1}).json()["items"][0]["id"], "lines": [{"description": f"{TOK} bank", "qty": 1, "rate": 20000, "gst_rate": 18}]}).json()
        track("invoices", inv)
        track("invoices", act(f, "invoices", inv["id"], "post").json())
        p1 = track("payments", f.post("/v1/payments", {"invoice_id": inv["id"], "amount": 7777.71}).json())
        p2 = track("payments", f.post("/v1/payments", {"invoice_id": inv["id"], "amount": 2222.21}).json())
        p3 = track("payments", f.post("/v1/payments", {"invoice_id": inv["id"], "amount": 2222.21}).json())
        assert p1["direction"] == "in"
        csv = ("date,description,amount,reference\n"
               f"{d},{TOK} NEFT A,7777.71,R1\n{d},{TOK} NEFT B,2222.21,R2\n{d},{TOK} NEFT C,2222.21,R3\n"
               f"{d},{TOK} charges,-45.50,R4\n{d},{TOK} interest,12.34,R5\nbad-date,{TOK} junk,1,R6\n")
        r = f.post("/bank/import", {"csv": csv})
        assert r.status_code == 200, r.text
        assert r.json()["imported"] == 5 and r.json()["skipped"] == 1 and r.json()["auto_matched"] >= 1, r.json()
        again = f.post("/bank/import", {"csv": csv}).json()
        assert again["imported"] == 0 and again["skipped"] == 6
        lines = {x["description"]: x for x in f.get("/v1/bank_lines", params={"search": TOK, "limit": 50}).json()["items"]}
        for x in lines.values():
            CREATED["bank_lines"].append(x["id"])
        assert len(lines) == 5, list(lines)
        a_ = lines[f"{TOK} NEFT A"]
        assert a_["status"] == "matched" and a_["payment_id"] == p1["id"] and a_["match_type"] == "auto"
        assert MDB.payments.find_one({"id": p1["id"]})["reconciled"] is True
        b_, c_ = lines[f"{TOK} NEFT B"], lines[f"{TOK} NEFT C"]
        assert b_["status"] == "unmatched"
        sug = f.get(f"/bank/lines/{b_['id']}/suggestions").json()
        assert {s["id"] for s in sug} == {p2["id"], p3["id"]}
        assert f.post(f"/bank/lines/{b_['id']}/match", {"payment_id": p1["id"]}).status_code == 422  # amount differs
        assert f.post(f"/bank/lines/{b_['id']}/match", {"payment_id": p2["id"]}).status_code == 200
        assert f.post(f"/bank/lines/{c_['id']}/match", {"payment_id": p2["id"]}).status_code == 409
        assert f.post(f"/bank/lines/{c_['id']}/match", {"payment_id": p3["id"]}).status_code == 200
        ch, it = lines[f"{TOK} charges"], lines[f"{TOK} interest"]
        assert f.post(f"/bank/lines/{ch['id']}/book", {"kind": "interest"}).status_code == 422
        bk = f.post(f"/bank/lines/{ch['id']}/book", {"kind": "bank_charges"})
        assert bk.status_code == 200 and bk.json()["status"] == "matched", bk.text
        j = f.get(f"/v1/journals/{bk.json()['journal_id']}").json()
        assert {(l["account_code"], l["debit"], l["credit"]) for l in j["lines"]} == {("5350", 45.5, 0), ("1010", 0, 45.5)}
        bi = f.post(f"/bank/lines/{it['id']}/book", {"kind": "interest"}).json()
        j = f.get(f"/v1/journals/{bi['journal_id']}").json()
        assert {(l["account_code"], l["debit"], l["credit"]) for l in j["lines"]} == {("1010", 12.34, 0), ("4300", 0, 12.34)}
        assert f.post(f"/bank/lines/{it['id']}/book", {"kind": "interest"}).status_code in (404, 409)
        sm = f.get("/bank/summary").json()
        assert {"book_balance", "statement_net", "unmatched_lines", "matched_lines", "unreconciled_payments"} <= set(sm)

    def test_debit_credit_columns(self, c):
        f = c["finance"]
        csv = f"date,description,debit,credit,reference\n2026-11-02,{TOK} DC out,\"1,000.00\",,X1\n2026-11-02,{TOK} DC in,,250,X2\n"
        r = f.post("/bank/import", {"csv": csv}).json()
        assert r["imported"] == 2, r
        rows = [x for x in f.get("/v1/bank_lines", params={"search": TOK, "limit": 50}).json()["items"] if " DC " in x["description"]]
        CREATED["bank_lines"].extend(x["id"] for x in rows)
        assert sorted(x["amount"] for x in rows) == [-1000, 250]
        assert f.post("/bank/import", {"csv": "foo,bar\n1,2"}).status_code == 422


# ---------- SSO OIDC settings + start ----------
class TestSsoOidc:
    DOM = f"{TOK.lower().replace('_', '-')}.example.org"

    def test_settings_validation_and_secret_hidden(self, c):
        a = c["admin"]
        S["sso_prev"] = MDB.organizations.find_one({"tenant_id": "tistl-demo"}, {"sso": 1}).get("sso")
        base = {"enabled": True, "provider": "microsoft", "domains": [self.DOM], "default_role": "member"}
        assert a.s.put(BASE + "/sso", json=base).status_code == 422
        r = a.s.put(BASE + "/sso", json={**base, "issuer_url": "http://x", "client_id": "id", "client_secret": "s"})
        assert r.status_code == 422
        r = a.s.put(BASE + "/sso", json={**base, "issuer_url": "https://login.microsoftonline.com/72f988bf-86f1-41af-91ab-2d7cd011db47/v2.0", "client_id": "cid"})
        assert r.status_code == 422
        r = a.s.put(BASE + "/sso", json={**base, "issuer_url": "https://login.microsoftonline.com/72f988bf-86f1-41af-91ab-2d7cd011db47/v2.0", "client_id": "cid-123", "client_secret": "TOPSECRET"})
        assert r.status_code == 200, r.text
        assert "TOPSECRET" not in r.text
        g = a.get("/sso").json()
        assert "client_secret" not in g and g["has_client_secret"] is True and g["status"] == "live"
        assert g["redirect_uri"].endswith("/api/sso/oidc/callback")
        r = a.s.put(BASE + "/sso", json={**base, "issuer_url": "https://login.microsoftonline.com/72f988bf-86f1-41af-91ab-2d7cd011db47/v2.0", "client_id": "cid-123"})
        assert r.status_code == 200, "secret should be kept when left blank"
        assert c["finance"].get("/sso").status_code == 403

    def test_discover_and_start_redirect(self, c):
        d = requests.post(BASE + "/public/sso/discover", json={"email": f"jo@{self.DOM}"}).json()
        assert d["found"] and d["provider"] == "microsoft" and d["status"] == "live"
        r = requests.get(BASE + "/sso/oidc/start", params={"email": f"jo@{self.DOM}"}, allow_redirects=False)
        assert r.status_code == 302, r.text
        loc = r.headers["location"]
        assert loc.startswith("https://login.microsoftonline.com/") and "code_challenge_method=S256" in loc and "nonce=" in loc and "state=" in loc and "login_hint=" in loc
        assert "client_id=cid-123" in loc
        r = requests.get(BASE + "/sso/oidc/start", params={"email": "jo@nobody-it10.example.org"}, allow_redirects=False)
        assert r.status_code in (302, 303) and "sso_error=not_configured" in r.headers["location"]

    def test_callback_bad_state(self):
        r = requests.get(BASE + "/sso/oidc/callback", params={"state": "nope", "code": "x"}, allow_redirects=False)
        assert r.status_code in (302, 303) and "sso_error=expired" in r.headers["location"]

    def test_zz_reset(self):
        prev = S.get("sso_prev")
        if prev:
            MDB.organizations.update_one({"tenant_id": "tistl-demo"}, {"$set": {"sso": prev}})
        else:
            MDB.organizations.update_one({"tenant_id": "tistl-demo"}, {"$unset": {"sso": ""}})
        MDB.sso_states.delete_many({"email": {"$regex": "it10"}})


# ---------- Digest toggle + cron auth ----------
class TestDigestCron:
    def test_toggle(self, c):
        m = c["member"]
        assert m.s.put(BASE + "/me/digest", json={"enabled": False}).json() == {"digest": False}
        assert m.get("/inbox").json()["digest"] is False
        assert m.s.put(BASE + "/me/digest", json={"enabled": True}).json() == {"digest": True}
        assert m.get("/inbox").json()["digest"] is True

    @pytest.mark.parametrize("path", ["/cron/inbox-digest", "/cron/sla-escalation"])
    def test_cron_auth_and_duplicate(self, path):
        assert requests.post(BASE + path).status_code == 401
        assert requests.post(BASE + path, headers={"Authorization": "Bearer wrong"}).status_code == 401
        rid = f"{TOK}_{path[6:]}"
        MDB.cron_runs.insert_one({"_id": rid, "name": "TEST"})
        try:
            r = requests.post(BASE + path, headers={"Authorization": f"Bearer {os.environ['WEBHOOK_CRON_SECRET']}", "x-webhook-id": rid})
            assert r.status_code == 200 and r.json().get("duplicate") is True, r.text
        finally:
            MDB.cron_runs.delete_one({"_id": rid})
