# Iteration 6: in-process unit tests for PayU callback / Razorpay verify (dummy keys, no real checkout)
import asyncio
import hashlib
import json
import os
import sys
from datetime import date, timedelta

import pytest

os.environ["PAYU_KEY"] = "TESTKEY"
os.environ["PAYU_SALT"] = "TESTSALT"
os.environ["PAYU_PAYMENT_URL"] = "https://test.payu.in/_payment"
os.environ["RAZORPAY_KEY_ID"] = "rzp_test_dummy"
os.environ["RAZORPAY_KEY_SECRET"] = "dummysecret"
sys.path.insert(0, "/app/backend")
from dotenv import load_dotenv  # noqa: E402

load_dotenv("/app/backend/.env")
import httpx  # noqa: E402
from pymongo import MongoClient  # noqa: E402

import server  # noqa: E402

MDB = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
DEMO = "tistl-demo"
KEY, SALT = "TESTKEY", "TESTSALT"
TXNS = []
START = server.now() if hasattr(server, "now") else ""


def sha(s):
    return hashlib.sha512(s.encode()).hexdigest()


def rev_hash(status, email, first, info, amount, txnid, udf=("", "", "", "", "")):
    u1, u2, u3, u4, u5 = udf
    return sha("|".join([SALT, status, "", "", "", "", "", u5, u4, u3, u2, u1, email, first, info, amount, txnid, KEY]))


@pytest.fixture(scope="module", autouse=True)
def restore():
    backup = MDB.organizations.find_one({"tenant_id": DEMO}, {"_id": 0, "subscription": 1, "plan": 1, "seat_limit": 1})
    yield
    MDB.organizations.update_one({"tenant_id": DEMO}, {"$set": backup})
    MDB.billing_payments.delete_many({"order_id": {"$in": TXNS}})
    MDB.audit_logs.delete_many({"action": "subscription_paid", "record_id": DEMO, "actor_id": "billing", "detail": {"$regex": "^(Premium|Basic) "}, "at": {"$gte": START}})


LOOP = asyncio.new_event_loop()


def run(coro):
    # one loop for the whole module: motor binds to the first loop it is used on
    return LOOP.run_until_complete(coro)


async def _post(path, data=None, json_=None, headers=None):
    tr = httpx.ASGITransport(app=server.app)
    async with httpx.AsyncClient(transport=tr, base_url="https://enterprise.test") as cl:
        return await cl.post(path, data=data, json=json_, headers=headers or {})


def premium():
    return MDB.plans.find_one({"name": "Premium"})


def basic():
    return MDB.plans.find_one({"name": "Basic"})


def mk_payment(plan, cycle="monthly", amount="9438.82"):
    txn = "ECTEST" + os.urandom(6).hex()
    TXNS.append(txn)
    MDB.billing_payments.insert_one({"id": "TEST_" + txn, "tenant_id": DEMO, "provider": "payu", "order_id": txn, "plan_id": plan["id"],
                                     "plan_name": plan["name"], "cycle": cycle, "base_amount": 0, "gst": 0, "amount": float(amount),
                                     "amount_str": amount, "status": "created", "created_at": "2026-12-01"})
    return txn


def cb_form(txn, amount="9438.82", status="success", h=None, email="a@example.com", first="Admin", info="EC Premium monthly"):
    return {"key": KEY, "txnid": txn, "amount": amount, "productinfo": info, "firstname": first, "email": email, "status": status,
            "mihpayid": "MIH" + txn, "hash": h or rev_hash(status, email, first, info, amount, txn)}


def set_sub(plan_id, expiry, cycle="monthly"):
    MDB.organizations.update_one({"tenant_id": DEMO}, {"$set": {"subscription.plan_id": plan_id, "subscription.expiry_date": expiry,
                                                                 "subscription.cycle": cycle}})


class TestPayU:
    def test_valid_callback_same_plan_active_extends_from_expiry(self):
        p = premium()
        exp = (date.today() + timedelta(days=5)).isoformat()
        set_sub(p["id"], exp)
        txn = mk_payment(p)
        r = run(_post("/api/billing/payu/callback", data=cb_form(txn)))
        assert r.status_code == 303 and "payment=success" in r.headers["location"], r.headers.get("location")
        sub = MDB.organizations.find_one({"tenant_id": DEMO})["subscription"]
        assert sub["start_date"] == (date.fromisoformat(exp) + timedelta(days=1)).isoformat()
        assert sub["plan_id"] == p["id"] and sub["cycle"] == "monthly"
        pay = MDB.billing_payments.find_one({"order_id": txn})
        assert pay["status"] == "paid" and pay["payment_id"] == "MIH" + txn and pay["valid_until"] == sub["expiry_date"]

    def test_duplicate_callback_idempotent(self):
        p = premium()
        set_sub(p["id"], (date.today() + timedelta(days=3)).isoformat())
        txn = mk_payment(p)
        run(_post("/api/billing/payu/callback", data=cb_form(txn)))
        first = MDB.organizations.find_one({"tenant_id": DEMO})["subscription"]
        r = run(_post("/api/billing/payu/callback", data=cb_form(txn)))
        assert r.status_code == 303 and "payment=success" in r.headers["location"]
        assert MDB.organizations.find_one({"tenant_id": DEMO})["subscription"] == first

    def test_different_plan_starts_today(self):
        set_sub(premium()["id"], (date.today() + timedelta(days=20)).isoformat(), "yearly")
        b = basic()
        txn = mk_payment(b, amount="1768.82")
        r = run(_post("/api/billing/payu/callback", data=cb_form(txn, amount="1768.82", info="x")))
        assert "payment=success" in r.headers["location"]
        sub = MDB.organizations.find_one({"tenant_id": DEMO})["subscription"]
        assert sub["start_date"] == date.today().isoformat() and sub["plan_id"] == b["id"]

    def test_expired_same_plan_starts_today(self):
        p = premium()
        set_sub(p["id"], (date.today() - timedelta(days=3)).isoformat())
        txn = mk_payment(p)
        run(_post("/api/billing/payu/callback", data=cb_form(txn)))
        assert MDB.organizations.find_one({"tenant_id": DEMO})["subscription"]["start_date"] == date.today().isoformat()

    def test_tampered_hash_rejected(self):
        p = premium()
        set_sub(p["id"], "2027-03-31", "yearly")
        before = MDB.organizations.find_one({"tenant_id": DEMO})["subscription"]
        txn = mk_payment(p)
        r = run(_post("/api/billing/payu/callback", data=cb_form(txn, h="0" * 128)))
        assert "payment=invalid" in r.headers["location"]
        assert MDB.organizations.find_one({"tenant_id": DEMO})["subscription"] == before
        assert MDB.billing_payments.find_one({"order_id": txn})["status"] == "created"

    def test_tampered_amount_rejected(self):
        p = premium()
        txn = mk_payment(p)
        before = MDB.organizations.find_one({"tenant_id": DEMO})["subscription"]
        # correctly signed but for a smaller amount than the order
        r = run(_post("/api/billing/payu/callback", data=cb_form(txn, amount="1.00")))
        assert "payment=invalid" in r.headers["location"]
        assert MDB.organizations.find_one({"tenant_id": DEMO})["subscription"] == before

    def test_failure_status_marks_failed(self):
        txn = mk_payment(premium())
        r = run(_post("/api/billing/payu/callback", data=cb_form(txn, status="failure")))
        assert "payment=failed" in r.headers["location"]
        assert MDB.billing_payments.find_one({"order_id": txn})["status"] == "failed"

    def test_wrong_key_or_unknown_txn_invalid(self):
        f = cb_form("NOPE-unknown")
        assert "payment=invalid" in run(_post("/api/billing/payu/callback", data=f)).headers["location"]
        txn = mk_payment(premium())
        f = cb_form(txn)
        f["key"] = "OTHER"
        assert "payment=invalid" in run(_post("/api/billing/payu/callback", data=f)).headers["location"]

    def test_forged_callback_can_poison_real_order(self):
        """Attacker posting a bad hash for a known txnid flips the order to failed; a later genuine callback is then ignored."""
        p = premium()
        set_sub(p["id"], (date.today() + timedelta(days=2)).isoformat())
        txn = mk_payment(p)
        run(_post("/api/billing/payu/callback", data=cb_form(txn, h="f" * 128)))
        before = MDB.organizations.find_one({"tenant_id": DEMO})["subscription"]
        r = run(_post("/api/billing/payu/callback", data=cb_form(txn)))
        renewed = MDB.organizations.find_one({"tenant_id": DEMO})["subscription"] != before
        assert renewed, f"genuine callback after forged one did not renew (redirect {r.headers['location']})"

    def test_order_request_hash_field_count(self):
        tok = json.load(open("/tmp/tokens.json"))["admin"]["token"]
        r = run(_post("/api/billing/payu/order", json_={"plan_id": premium()["id"], "cycle": "monthly"}, headers={"Authorization": f"Bearer {tok}"}))
        assert r.status_code == 200, r.text
        f = r.json()["fields"]
        TXNS.append(f["txnid"])
        assert f["amount"] == "9438.82"
        # PayU spec: key|txnid|amount|productinfo|firstname|email|udf1|udf2|udf3|udf4|udf5||||||SALT
        spec = sha("|".join([KEY, f["txnid"], f["amount"], f["productinfo"], f["firstname"], f["email"], "", "", "", "", "", "", "", "", "", "", SALT]))
        assert f["hash"] == spec, "request hash does not match PayU spec (extra/missing empty field)"


class TestRazorpayVerify:
    def test_bad_signature_400_and_marks_failed(self):
        tok = json.load(open("/tmp/tokens.json"))["admin"]["token"]
        oid = "order_TEST" + os.urandom(5).hex()
        TXNS.append(oid)
        MDB.billing_payments.insert_one({"id": "TEST_" + oid, "tenant_id": DEMO, "order_id": oid, "plan_id": premium()["id"], "plan_name": "Premium",
                                         "cycle": "monthly", "amount": 9438.82, "status": "created", "created_at": "2026-12-01"})
        before = MDB.organizations.find_one({"tenant_id": DEMO})["subscription"]
        r = run(_post("/api/billing/verify", json_={"razorpay_order_id": oid, "razorpay_payment_id": "pay_x", "razorpay_signature": "bad"},
                      headers={"Authorization": f"Bearer {tok}"}))
        assert r.status_code == 400, r.text
        assert MDB.billing_payments.find_one({"order_id": oid})["status"] == "failed"
        assert MDB.organizations.find_one({"tenant_id": DEMO})["subscription"] == before

    def test_good_signature_renews(self):
        import hmac as _h
        tok = json.load(open("/tmp/tokens.json"))["admin"]["token"]
        oid = "order_TEST" + os.urandom(5).hex()
        TXNS.append(oid)
        MDB.billing_payments.insert_one({"id": "TEST_" + oid, "tenant_id": DEMO, "order_id": oid, "plan_id": premium()["id"], "plan_name": "Premium",
                                         "cycle": "monthly", "amount": 9438.82, "status": "created", "created_at": "2026-12-01"})
        sig = _h.new(b"dummysecret", f"{oid}|pay_good".encode(), hashlib.sha256).hexdigest()
        r = run(_post("/api/billing/verify", json_={"razorpay_order_id": oid, "razorpay_payment_id": "pay_good", "razorpay_signature": sig},
                      headers={"Authorization": f"Bearer {tok}"}))
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "paid" and r.json()["valid_until"]

    def test_unknown_order_404(self):
        tok = json.load(open("/tmp/tokens.json"))["admin"]["token"]
        r = run(_post("/api/billing/verify", json_={"razorpay_order_id": "order_none", "razorpay_payment_id": "p", "razorpay_signature": "s"},
                      headers={"Authorization": f"Bearer {tok}"}))
        assert r.status_code == 404
