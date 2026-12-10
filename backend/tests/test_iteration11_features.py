# Iteration 11 over HTTP: Compliance calendar, Statement (bank) rules, Expense fraud/duplicate check, SAML settings/metadata/start.
# Run: pytest tests/test_iteration11_features.py -n 0 -v  (sequential; module dict S shares state; real AI scan in TestReceiptHash ~10s)
import hashlib
import os
import sys
import uuid
from datetime import date, timedelta
from urllib.parse import parse_qs, urlparse

import pytest
import requests
from dotenv import load_dotenv

sys.path.insert(0, os.path.dirname(__file__))
from conftest import BASE  # noqa: E402

load_dotenv("/app/backend/.env")
from pymongo import MongoClient  # noqa: E402

MDB = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
T = "tistl-demo"
TOK = "TEST_it11_" + uuid.uuid4().hex[:6]
S = {}
CREATED = {k: [] for k in ("bank_rules", "bank_lines", "journals", "expense_claims", "files", "approvals")}


def act(cl, entity, rid, action, body=None):
    return cl.post(f"/v1/{entity}/{rid}/actions/{action}", body or {})


@pytest.fixture(scope="module", autouse=True)
def cleanup():
    yield
    for b in MDB.bank_lines.find({"id": {"$in": CREATED["bank_lines"]}}, {"journal_id": 1}):
        if b.get("journal_id"):
            CREATED["journals"].append(b["journal_id"])
    CREATED["approvals"] += [a["id"] for a in MDB.approvals.find({"record_id": {"$in": CREATED["expense_claims"]}}, {"id": 1})]
    for coll, ids in CREATED.items():
        if ids:
            MDB[coll].delete_many({"id": {"$in": list(set(ids))}})
    if S.get("filed_item"):
        it = S["filed_item"]
        MDB.compliance_items.update_one({"id": it["id"]}, {"$set": {"status": it["status"], "task_id": it.get("task_id")},
                                                           "$unset": {"reference": "", "filed_on": "", "amount_paid": "", "filed_late": "", "filed_by": ""}})
    if S.get("task_id"):
        MDB.tasks.delete_one({"id": S["task_id"]})
    MDB.organizations.update_one({"tenant_id": T}, {"$set": {"compliance_disabled": []}})


# ---------- Compliance calendar ----------
def _next_month(d, day):
    y, m = (d.year + 1, 1) if d.month == 12 else (d.year, d.month + 1)
    return date(y, m, day)


EXPECT = {"GSTR1": lambda d: _next_month(d, 11), "GSTR3B": lambda d: _next_month(d, 20), "PF_ECR": lambda d: _next_month(d, 15), "ESI": lambda d: _next_month(d, 15),
          "TDS_DEP": lambda d: date(d.year, 4, 30) if d.month == 3 else _next_month(d, 7),
          "TDS_24Q": lambda d: {4: date(d.year, 7, 31), 7: date(d.year, 10, 31), 10: date(d.year + 1, 1, 31), 1: date(d.year, 5, 31)}[d.month],
          "FORM16": lambda d: date(d.year + 1, 6, 15), "GSTR9": lambda d: date(d.year + 1, 12, 31)}
EXPECT["TDS_26Q"] = EXPECT["TDS_24Q"]


class TestCompliance:
    def test_roles(self, c):
        for r in ("admin", "finance", "hr"):
            assert c[r].get("/compliance/calendar").status_code == 200, r
        for r in ("sales", "member", "operations", "support"):
            assert c[r].get("/compliance/calendar").status_code == 403, r
        assert c["anon"].get("/compliance/calendar").status_code in (401, 403)

    def test_generation_idempotent_and_due_dates(self, c):
        a = c["admin"].get("/compliance/calendar").json()
        b = c["admin"].get("/compliance/calendar").json()
        S["items"] = b["items"]
        assert len(a["items"]) == len(b["items"]) > 0
        keys = [(i["code"], i["period"]) for i in b["items"]]
        assert len(keys) == len(set(keys)), "duplicate compliance items"
        lo, hi = date.today() - timedelta(days=45), date.today() + timedelta(days=120)
        codes = set()
        for i in b["items"]:
            ps, due = date.fromisoformat(i["period_start"]), date.fromisoformat(i["due_date"])
            assert EXPECT[i["code"]](ps) == due, i
            codes.add(i["code"])
            assert i["law"] in {"GST", "PF", "ESI", "TDS"}
            assert i["days_left"] == (due - date.today()).days
            if lo <= due <= hi:
                pass
        assert set(b["obligations"]) == set(EXPECT)
        assert {"GSTR1", "GSTR3B", "TDS_DEP", "PF_ECR", "ESI"} <= codes, codes

    def test_gstr9_generated(self):
        # GSTR-9 for FY2025-26 is due 2026-12-31 (inside the 120-day horizon) — must be on the calendar
        due = [i for i in S["items"] if i["code"] == "GSTR9"]
        assert due, "GSTR-9 (due 31 Dec) missing: _periods only looks back 400 days but GSTR-9 is due ~20 months after its April period start"

    def test_estimates_from_payroll(self, c):
        run = MDB.payroll_runs.find_one({"tenant_id": T, "status": "finalized"}, sort=[("month", -1)])
        if not run:
            pytest.skip("no finalized payroll")
        slips = list(MDB.payslips.find({"tenant_id": T, "run_id": run["id"]}))
        pf = round(sum(float(s.get("pf") or 0) for s in slips) * 2, 2)
        tds = round(sum(float(s.get("tds") or 0) for s in slips), 2)
        esi = round(sum(float(s.get("esi") or 0) for s in slips) * 4 / 0.75, 2)
        by = {(i["code"], i["period"]): i for i in S["items"]}
        for code, val in (("PF_ECR", pf), ("TDS_DEP", tds), ("ESI", esi)):
            it = by.get((code, run["month"]))
            if it:
                assert it["estimated_amount"] == val, (code, it["estimated_amount"], val)

    def test_mark_filed_requires_reference_and_closes_task(self, c):
        it = next(i for i in S["items"] if i["status"] in ("pending", "overdue") and i["code"] == "GSTR1")
        S["filed_item"] = {"id": it["id"], "status": it["status"], "task_id": it.get("task_id")}
        task = c["admin"].post("/v1/tasks", {"title": f"{TOK} compliance task", "priority": "high", "team": "compliance"})
        assert task.status_code in (200, 201), task.text
        S["task_id"] = task.json()["id"]
        MDB.compliance_items.update_one({"id": it["id"]}, {"$set": {"task_id": S["task_id"]}})
        assert act(c["sales"], "compliance_items", it["id"], "file", {"reference": "X"}).status_code == 403
        r = act(c["finance"], "compliance_items", it["id"], "file", {"reference": "  "})
        assert r.status_code == 422, r.text
        late_day = (date.fromisoformat(it["due_date"]) + timedelta(days=1)).isoformat()
        r = act(c["finance"], "compliance_items", it["id"], "file", {"reference": f"{TOK}_ARN", "filed_on": late_day, "amount_paid": 10})
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["status"] == "filed" and d["reference"] == f"{TOK}_ARN" and d["filed_late"] is True
        assert MDB.tasks.find_one({"id": S["task_id"]})["status"] == "done"
        assert act(c["finance"], "compliance_items", it["id"], "file", {"reference": "again"}).status_code == 409

    def test_settings(self, c):
        for r in ("finance", "hr"):
            assert c[r].s.put(BASE + "/compliance/settings", json={"disabled": ["GSTR9"]}).status_code == 403
        r = c["admin"].s.put(BASE + "/compliance/settings", json={"disabled": ["GSTR9", "BOGUS"]})
        assert r.status_code == 200 and r.json() == {"disabled": ["GSTR9"]}
        assert c["admin"].get("/compliance/calendar").json()["disabled"] == ["GSTR9"]
        assert c["admin"].s.put(BASE + "/compliance/settings", json={"disabled": []}).json() == {"disabled": []}


# ---------- Statement rules ----------
class TestBankRules:
    def test_accounts_exclude_bank(self, c):
        accs = c["finance"].get("/bank/accounts").json()
        codes = [a["code"] for a in accs]
        assert "1010" not in codes and "5200" in codes
        assert c["sales"].get("/bank/accounts").status_code == 403

    def test_validation(self, c):
        f = c["finance"]
        base = {"name": f"{TOK} payroll", "contains": f"{TOK}PAY", "account_code": "5200", "direction": "out"}
        assert f.post("/v1/bank_rules", {**base, "contains": "ab"}).status_code == 422
        assert f.post("/v1/bank_rules", {**base, "account_code": "1010"}).status_code == 422
        assert f.post("/v1/bank_rules", {**base, "account_code": "9999"}).status_code == 422
        assert f.post("/v1/bank_rules", {**base, "direction": "sideways"}).status_code == 422
        assert c["sales"].post("/v1/bank_rules", base).status_code == 403
        r = f.post("/v1/bank_rules", base)
        assert r.status_code in (200, 201), r.text
        d = r.json()
        CREATED["bank_rules"].append(d["id"])
        assert d["account_name"] and d["hits"] == 0 and d["priority"] == 100 and d["status"] == "active"
        S["rule"] = d
        dup = f.post("/v1/bank_rules", {**base, "contains": f"{TOK}OTHER"})
        assert dup.status_code in (409, 422), dup.text
        r2 = f.post("/v1/bank_rules", {"name": f"{TOK} inactive", "contains": f"{TOK}OFF", "account_code": "5350", "status": "inactive"})
        assert r2.status_code in (200, 201), r2.text
        CREATED["bank_rules"].append(r2.json()["id"])
        S["inactive"] = r2.json()
        if r2.json()["status"] != "inactive":  # BUG: status dropped on create (PROTECTED) -> force via PATCH so the import test can continue
            p = f.patch(f"/v1/bank_rules/{r2.json()['id']}", {"status": "inactive", "version": r2.json().get("version")})
            assert p.status_code == 200 and p.json()["status"] == "inactive", p.text

    def test_create_inactive_rule_respected(self):
        assert S["inactive"]["status"] == "inactive", "rule created with status=inactive was saved as active"

    def test_import_books_by_rule(self, c):
        f = c["finance"]
        d = date.today().isoformat()
        csv = (f"date,description,amount,reference\n{d},NEFT {TOK}pay Dec,-1234.5,R1\n{d},Refund {TOK}PAY in,777,R2\n"
               f"{d},{TOK}OFF fee,-12,R3\n{d},{TOK} unknown,-9.99,R4\n")
        r = f.post("/bank/import", {"csv": csv})
        assert r.status_code == 200, r.text
        res = r.json()
        lines = {x["reference"]: x for x in f.get("/v1/bank_lines", params={"search": TOK, "limit": 50}).json()["items"]}
        CREATED["bank_lines"].extend(x["id"] for x in lines.values())
        print("LINES", {k: (v["status"], v.get("match_type"), v["amount"]) for k, v in lines.items()}, MDB.bank_rules.find_one({"id": S["rule"]["id"]}, {"_id": 0, "direction": 1, "contains": 1}))
        assert res["imported"] == 4 and res["rule_booked"] == 1, res
        out = lines["R1"]
        assert out["status"] == "matched" and out["match_type"] == f"rule: {TOK} payroll" and out["account_code"] == "5200" and out["journal_id"]
        j = MDB.journals.find_one({"id": out["journal_id"]})
        dr = {(ln["account_code"], ln["debit"], ln["credit"]) for ln in j["lines"]}
        assert ("5200", 1234.5, 0) in dr and ("1010", 0, 1234.5) in dr, dr
        assert lines["R2"]["status"] == "unmatched", "direction=out rule must not book inflow"
        assert lines["R3"]["status"] == "unmatched", "inactive rule must not book"
        assert lines["R4"]["status"] == "unmatched"
        assert MDB.bank_rules.find_one({"id": S["rule"]["id"]})["hits"] == 1
        S["lines"] = lines

    def test_auto_match_endpoint_and_in_rule(self, c):
        f = c["finance"]
        r = f.post("/v1/bank_rules", {"name": f"{TOK} refunds", "contains": f"refund {TOK}".lower(), "account_code": "4300", "direction": "in", "priority": 5})
        assert r.status_code in (200, 201), r.text
        CREATED["bank_rules"].append(r.json()["id"])
        res = f.post("/bank/auto-match").json()
        assert res["rule_booked"] == 1, res
        ln = f.get(f"/v1/bank_lines/{S['lines']['R2']['id']}").json()
        assert ln["status"] == "matched" and ln["account_code"] == "4300"
        j = MDB.journals.find_one({"id": ln["journal_id"]})
        dr = {(x["account_code"], x["debit"], x["credit"]) for x in j["lines"]}
        assert ("1010", 777, 0) in dr and ("4300", 0, 777) in dr
        assert c["sales"].post("/bank/auto-match").status_code == 403

    def test_manual_book(self, c):
        f = c["finance"]
        lid = S["lines"]["R4"]["id"]
        assert f.post(f"/bank/lines/{lid}/book", {"account_code": "1010"}).status_code == 422
        assert f.post(f"/bank/lines/{lid}/book", {"account_code": "nope"}).status_code == 422
        r = f.post(f"/bank/lines/{lid}/book", {"account_code": "5350"})
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "matched" and r.json()["account_code"] == "5350" and r.json()["match_type"] == "manual"
        assert f.post(f"/bank/lines/{lid}/book", {"account_code": "5350"}).status_code in (404, 409)


# ---------- Fraud / duplicate check ----------
def claim(cl, **kw):
    body = {"kind": "claim", "category": "food", "amount": 300, "date": "2026-11-20", "purpose": f"{TOK} lunch"} | kw
    r = cl.post("/v1/expense_claims", body)
    assert r.status_code in (200, 201), r.text
    CREATED["expense_claims"].append(r.json()["id"])
    return r.json()


class TestFraud:
    def test_flags_similar_merchant_other_employee(self, c):
        a = claim(c["member"], merchant=f"Udupi Grand {TOK} Pvt Ltd", amount=300, date="2026-11-20")
        assert a["fraud_flags"] == [] and not a.get("duplicate_of")
        b = claim(c["sales"], merchant=f"The Udupi Grand {TOK}", amount=305, date="2026-11-22")
        assert b["duplicate_of"] == [a["number"]], b
        assert b["fraud_flags"] and a["number"] in b["fraud_flags"][0]
        S["a"], S["b"] = a, b

    def test_not_flagged_outside_window(self, c):
        x = claim(c["member"], merchant=f"Udupi Grand {TOK}", amount=300, date="2026-11-25")  # 5 days from A
        assert x["fraud_flags"] == [] or all(S["a"]["number"] not in f for f in x["fraud_flags"]), x["fraud_flags"]
        y = claim(c["member"], merchant=f"Completely Different {TOK} Cafe", amount=300, date="2026-11-20")
        assert all(S["a"]["number"] not in f for f in y["fraud_flags"]), y["fraud_flags"]
        z = claim(c["member"], merchant=f"Udupi Grand {TOK}", amount=310, date="2026-11-20")  # +3.3%
        assert all(S["a"]["number"] not in f for f in z["fraud_flags"]), z["fraud_flags"]

    def test_same_gstin_flags(self, c):
        g = "29ABCDE1234F1Z5"
        p = claim(c["member"], merchant=f"Alpha {TOK}", merchant_gstin=g, amount=222, date="2026-10-01")
        q = claim(c["hr"], merchant=f"Zeta Foods {TOK}", merchant_gstin=g, amount=222, date="2026-10-02")
        assert q["duplicate_of"] == [p["number"]], q

    def test_flags_protected(self, c):
        b = S["b"]
        r = c["sales"].patch(f"/v1/expense_claims/{b['id']}", {"fraud_flags": [], "duplicate_of": [], "purpose": f"{TOK} lunch edited", "version": b.get("version")})
        assert r.status_code == 200, r.text
        g = c["sales"].get(f"/v1/expense_claims/{b['id']}").json()
        assert g["fraud_flags"] and S["a"]["number"] in g["duplicate_of"]
        S["b"] = g

    def test_submit_requires_explanation(self, c):
        b = S["b"]
        r = act(c["sales"], "expense_claims", b["id"], "submit")
        assert r.status_code == 409 and "explanation" in r.text.lower(), r.text
        r = act(c["sales"], "expense_claims", b["id"], "submit_explained", {"explanation": "   "})
        assert r.status_code == 409
        r = act(c["sales"], "expense_claims", b["id"], "submit_explained", {"explanation": "Second team lunch, separate bill"})
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "pending_approval" and r.json()["duplicate_explanation"] == "Second team lunch, separate bill"
        ap = MDB.approvals.find_one({"record_id": b["id"], "status": "pending"})
        assert ap and ap["reason"].startswith("Possible duplicate") and "employee says: Second team lunch" in ap["reason"]

    def test_unflagged_submit_ok(self, c):
        a = S["a"]
        r = act(c["member"], "expense_claims", a["id"], "submit")
        assert r.status_code == 200 and r.json()["status"] in ("pending_approval", "approved"), r.text

    def test_update_recomputes(self, c):
        x = claim(c["member"], merchant=f"Udupi Grand {TOK}", amount=301, date="2026-11-21")
        assert x["fraud_flags"]
        r = c["member"].patch(f"/v1/expense_claims/{x['id']}", {"amount": 150, "version": x.get("version")})
        assert r.status_code == 200, r.text
        assert r.json()["fraud_flags"] == [], r.json()["fraud_flags"]


class TestReceiptHash:
    def test_same_file_twice_and_same_image_new_upload(self, c):
        raw = open("/app/backend/tests/fixtures/receipt.jpg", "rb").read()

        def up():
            r = c["finance"].s.post(BASE + "/files", files={"file": (f"{TOK}.jpg", raw, "image/jpeg")}, timeout=60)
            assert r.status_code == 201, r.text
            CREATED["files"].append(r.json()["file_id"])
            return r.json()["file_id"]
        fid = up()
        r = c["finance"].s.post(BASE + "/expenses/scan", json={"file_id": fid}, timeout=150)
        assert r.status_code == 201, r.text
        CREATED["expense_claims"].append(r.json()["id"])
        first = r.json()
        stored_hash = MDB.expense_claims.find_one({"id": first["id"]}).get("receipt_hash")
        again = c["finance"].s.post(BASE + "/expenses/scan", json={"file_id": fid}, timeout=150)
        assert again.status_code == 409 and "already on a claim" in again.text
        r2 = c["finance"].s.post(BASE + "/expenses/scan", json={"file_id": up()}, timeout=150)
        # same image uploaded as a new file is blocked before any AI call
        assert r2.status_code == 409 and first["number"] in r2.text, r2.text
        assert stored_hash == hashlib.sha256(raw).hexdigest(), "receipt_hash not persisted"


# ---------- SAML settings over HTTP ----------
class TestSamlHttp:
    DOM = "samlhttp-it11.example.org"

    def test_a_settings_validation(self, c):
        a = c["admin"]
        S["sso_prev"] = MDB.organizations.find_one({"tenant_id": T}, {"sso": 1}).get("sso")
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.x509.oid import NameOID
        import datetime as dt
        k = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        n = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "TEST")])
        now = dt.datetime.now(dt.timezone.utc)
        pem = x509.CertificateBuilder().subject_name(n).issuer_name(n).public_key(k.public_key()).serial_number(5).not_valid_before(now).not_valid_after(
            now + dt.timedelta(days=5)).sign(k, hashes.SHA256()).public_bytes(serialization.Encoding.PEM).decode()
        base = {"enabled": True, "provider": "saml", "domains": self.DOM, "auto_provision": True, "default_role": "member",
                "idp_sso_url": "https://adfs.samlhttp-it11.example.org/adfs/ls/", "idp_entity_id": "http://adfs.it11/trust"}
        assert a.s.put(BASE + "/sso", json=base).status_code == 422, "cert required"
        assert a.s.put(BASE + "/sso", json={**base, "idp_cert": "garbage"}).status_code == 422
        assert a.s.put(BASE + "/sso", json={**base, "idp_cert": pem, "idp_sso_url": "http://adfs/ls"}).status_code == 422
        assert a.s.put(BASE + "/sso", json={**base, "idp_cert": pem, "idp_entity_id": ""}).status_code == 422
        r = a.s.put(BASE + "/sso", json={**base, "idp_cert": pem})
        assert r.status_code == 200, r.text
        assert "idp_cert" not in r.json() and "BEGIN CERT" not in r.text and r.json()["has_idp_cert"] is True and r.json()["status"] == "live"
        g = a.get("/sso").json()
        assert g["saml_sp"]["acs_url"].endswith("/api/sso/saml/acs") and g["saml_sp"]["entity_id"].endswith("/api/sso/saml/metadata")
        assert "idp_cert" not in g
        r = a.s.put(BASE + "/sso", json=base)
        assert r.status_code == 200, "cert must be kept when left blank"

    def test_b_metadata_discover_start(self, c):
        m = requests.get(BASE + "/sso/saml/metadata")
        assert m.status_code == 200 and "samlmetadata+xml" in m.headers["content-type"] and "AssertionConsumerService" in m.text
        d = requests.post(BASE + "/public/sso/discover", json={"email": f"jo@{self.DOM}"}).json()
        assert d["found"] and d["provider"] == "saml", d
        r = requests.get(BASE + "/sso/saml/start", params={"email": f"jo@{self.DOM}"}, allow_redirects=False)
        assert r.status_code == 302, r.text
        q = parse_qs(urlparse(r.headers["location"]).query)
        assert r.headers["location"].startswith("https://adfs.samlhttp-it11.example.org/adfs/ls/?") and q["SAMLRequest"] and q["RelayState"]
        bad = requests.post(BASE + "/sso/saml/acs", data={"SAMLResponse": "x", "RelayState": "nope"}, allow_redirects=False)
        assert bad.status_code in (302, 303) and "sso_error=expired" in bad.headers["location"]
        bad = requests.post(BASE + "/sso/saml/acs", data={"SAMLResponse": "bm90IHhtbA==", "RelayState": q["RelayState"][0]}, allow_redirects=False)
        assert "sso_error=verification_failed" in bad.headers["location"]

    def test_zz_reset(self):
        prev = S.get("sso_prev")
        if prev:
            MDB.organizations.update_one({"tenant_id": T}, {"$set": {"sso": prev}})
        else:
            MDB.organizations.update_one({"tenant_id": T}, {"$unset": {"sso": ""}})
        MDB.sso_states.delete_many({"email": {"$regex": "it11"}})
