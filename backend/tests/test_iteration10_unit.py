# Iteration 10: in-process unit tests — OIDC callback (mocked IdP/JWKS/Clerk), SLA escalation runner, inbox digest runner. Run alone: pytest <file> -n 0
import asyncio
import os
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

sys.path.insert(0, "/app/backend")
from dotenv import load_dotenv  # noqa: E402

load_dotenv("/app/backend/.env")
from pymongo import MongoClient  # noqa: E402
from starlette.requests import Request  # noqa: E402

import core  # noqa: E402
import digest  # noqa: E402
import emailer  # noqa: E402
import lifecycle  # noqa: E402
import sso_oidc  # noqa: E402

MDB = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
LOOP = asyncio.new_event_loop()
TID = "TEST_it10_" + uuid.uuid4().hex[:6]
DOM = "acme-it10.example.org"
ISS = "https://idp.test/tenant"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
CLERK_USERS = {}
CREATED_UIDS = []


def run(coro):
    return LOOP.run_until_complete(coro)


def req():
    return Request({"type": "http", "method": "GET", "path": "/", "headers": [(b"host", b"app.test")], "query_string": b""})


def id_token(**over):
    key = over.pop("_key", None) or KEY
    t = int(time.time())
    claims = {"iss": ISS, "aud": "cid", "sub": "s1", "iat": t, "exp": t + 600, "nonce": "N1", "email": f"jo.{TID.lower()}@{DOM}", "name": "Jo Test"}
    claims.update(over)
    claims = {k: v for k, v in claims.items() if v is not None}
    return jwt.encode(claims, key, algorithm="RS256", headers={"kid": "k1"})


class FakeJWKS:
    def get_signing_key_from_jwt(self, token):
        return type("K", (), {"key": KEY.public_key()})()


class FakeResp:
    def __init__(self, data):
        self.data = data

    def raise_for_status(self):
        pass

    def json(self):
        return self.data


class FakeClient:
    token = None

    def __init__(self, *a, **k):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def post(self, url, data=None):
        assert data["code_verifier"] == "V1" and data["client_secret"] == "sec" and data["grant_type"] == "authorization_code"
        return FakeResp({"id_token": FakeClient.token})


def fake_clerk(method, path, **kw):
    if method == "GET" and path == "/users":
        e = kw["params"]["email_address"]
        return [CLERK_USERS[e]] if e in CLERK_USERS else []
    if method == "POST" and path == "/users":
        u = {"id": "user_TEST_" + uuid.uuid4().hex[:8]}
        CLERK_USERS[kw["json"]["email_address"][0]] = u
        CREATED_UIDS.append(u["id"])
        return u
    if path == "/sign_in_tokens":
        return {"token": "tkt_" + kw["json"]["user_id"]}
    raise AssertionError(path)


@pytest.fixture(scope="module", autouse=True)
def setup():
    mp = pytest.MonkeyPatch()

    async def disc(issuer):
        return {"issuer": ISS, "token_endpoint": "https://idp.test/token", "jwks_uri": "https://idp.test/jwks", "authorization_endpoint": "https://idp.test/auth"}
    mp.setattr(sso_oidc, "_discovery", disc)
    mp.setitem(sso_oidc._jwks, "https://idp.test/jwks", FakeJWKS())
    mp.setattr(sso_oidc.httpx, "AsyncClient", FakeClient)
    mp.setattr(sso_oidc, "_clerk", fake_clerk)
    MDB.organizations.insert_one({"tenant_id": TID, "name": "TEST_it10 org", "status": "active", "subscription": {"max_users": 0},
                                  "sso": {"enabled": True, "provider": "okta", "domains": [DOM], "auto_provision": True, "default_role": "member",
                                          "issuer_url": ISS, "client_id": "cid", "client_secret": "sec", "status": "live"}})
    yield
    mp.undo()
    MDB.organizations.delete_one({"tenant_id": TID})
    MDB.users.delete_many({"tenant_id": TID})
    MDB.users.delete_many({"user_id": {"$in": CREATED_UIDS}})
    MDB.audit_logs.delete_many({"tenant_id": TID})
    MDB.sso_states.delete_many({"tenant_id": TID})
    MDB.tickets.delete_many({"tenant_id": TID})
    MDB.cron_runs.delete_many({"_id": {"$regex": f"^{TID}"}})


def callback(token, state=None, exp=600, nonce="N1", code="c1"):
    st = state or uuid.uuid4().hex
    if not state:
        MDB.sso_states.insert_one({"_id": st, "tenant_id": TID, "nonce": nonce, "verifier": "V1", "email": "x", "exp": time.time() + exp})
    FakeClient.token = token
    r = run(sso_oidc.oidc_callback(req(), state=st, code=code))
    return r.headers["location"], st


class TestOidcCallback:
    def test_happy_path_provisions_and_redirects(self):
        loc, st = callback(id_token())
        assert "/sso-ticket#ticket=tkt_" in loc, loc
        u = MDB.users.find_one({"email": f"jo.{TID.lower()}@{DOM}"})
        assert u and u["tenant_id"] == TID and u["role"] == "member" and u["status"] == "active"
        assert MDB.audit_logs.find_one({"tenant_id": TID, "action": "sso_login"})
        loc2, _ = callback(id_token(), state=st)
        assert "sso_error=expired" in loc2, "state must be single-use"

    def test_returning_user(self):
        loc, _ = callback(id_token())
        assert "/sso-ticket#ticket=" in loc

    def test_expired_state(self):
        assert "sso_error=expired" in callback(id_token(), exp=-5)[0]

    def test_bad_nonce(self):
        assert "sso_error=verification_failed" in callback(id_token(nonce="EVIL"))[0]

    def test_missing_nonce(self):
        assert "sso_error=verification_failed" in callback(id_token(nonce=None))[0]

    def test_wrong_audience(self):
        assert "sso_error=verification_failed" in callback(id_token(aud="other-app"))[0]

    def test_wrong_issuer(self):
        assert "sso_error=verification_failed" in callback(id_token(iss="https://evil.test"))[0]

    def test_expired_token(self):
        t = int(time.time())
        assert "sso_error=verification_failed" in callback(id_token(iat=t - 7200, exp=t - 3600))[0]

    def test_bad_signature(self):
        assert "sso_error=verification_failed" in callback(id_token(_key=OTHER_KEY))[0]

    def test_wrong_domain(self):
        assert "sso_error=domain_mismatch" in callback(id_token(email="eve@evil.example.com"))[0]

    def test_unverified_email(self):
        assert "sso_error=domain_mismatch" in callback(id_token(email_verified=False))[0]

    def test_idp_error(self):
        st = uuid.uuid4().hex
        MDB.sso_states.insert_one({"_id": st, "tenant_id": TID, "nonce": "N1", "verifier": "V1", "email": "x", "exp": time.time() + 600})
        r = run(sso_oidc.oidc_callback(req(), state=st, code="", error="access_denied"))
        assert "sso_error=denied" in r.headers["location"]

    def test_other_organisation(self):
        email = f"mo.{TID.lower()}@{DOM}"
        CLERK_USERS[email] = {"id": "user_TEST_other_" + TID}
        CREATED_UIDS.append(CLERK_USERS[email]["id"])
        MDB.users.insert_one({"user_id": CLERK_USERS[email]["id"], "tenant_id": "someone-else", "email": email, "env": core.ENV, "status": "revoked", "role": "member"})
        assert "sso_error=other_organisation" in callback(id_token(email=email))[0]

    def test_not_invited_and_seat_limit(self):
        MDB.organizations.update_one({"tenant_id": TID}, {"$set": {"sso.auto_provision": False}})
        try:
            assert "sso_error=not_invited" in callback(id_token(email=f"ni.{TID.lower()}@{DOM}"))[0]
        finally:
            MDB.organizations.update_one({"tenant_id": TID}, {"$set": {"sso.auto_provision": True, "subscription.max_users": 1}})
        try:
            assert "sso_error=seat_limit" in callback(id_token(email=f"sl.{TID.lower()}@{DOM}"))[0]
        finally:
            MDB.organizations.update_one({"tenant_id": TID}, {"$set": {"subscription.max_users": 0}})

    def test_disabled_sso(self):
        MDB.organizations.update_one({"tenant_id": TID}, {"$set": {"sso.enabled": False}})
        try:
            assert "sso_error=not_configured" in callback(id_token())[0]
        finally:
            MDB.organizations.update_one({"tenant_id": TID}, {"$set": {"sso.enabled": True}})


# ---------- SLA escalation runner (db proxy restricts to this test's tickets) ----------
class _Tickets:
    def __init__(self, real):
        self.real = real

    def find(self, q, p=None):
        return self.real.find({"$and": [q, {"tenant_id": TID}]}, p)

    def __getattr__(self, n):
        return getattr(self.real, n)


class _Db:
    def __init__(self, real):
        self.real = real
        self.tickets = _Tickets(real.tickets)

    def __getattr__(self, n):
        return getattr(self.real, n)


def iso(h):
    return (datetime.now(timezone.utc) + timedelta(hours=h)).isoformat()


class TestSla:
    def test_escalation_levels(self):
        mk = lambda n, **kw: {"id": f"{TID}_{n}", "tenant_id": TID, "number": n, "subject": f"TEST_{n}", "status": "open", "priority": "low",
                              "first_response_due": iso(4), "resolution_due": iso(24), "first_response_at": None, "version": 1, **kw}
        MDB.tickets.insert_many([mk("T1", first_response_due=iso(-1)), mk("T2", priority="medium", first_response_due=iso(-30), resolution_due=iso(-2)),
                                 mk("T3", status="closed", first_response_due=iso(-1)), mk("T4", first_response_due=iso(-1), first_response_at=iso(-2)),
                                 mk("T5", priority="urgent", status="pending", resolution_due=iso(-1), first_response_due=iso(-5)),
                                 {k: v for k, v in mk("T6", first_response_due=iso(-1)).items() if k != "first_response_at"}])
        mp = pytest.MonkeyPatch()
        mp.setattr(lifecycle, "db", _Db(lifecycle.db))
        try:
            MDB.cron_runs.insert_one({"_id": f"{TID}_r1"})
            run(lifecycle.run_sla(f"{TID}_r1"))
            g = {t["number"]: t for t in MDB.tickets.find({"tenant_id": TID})}
            assert g["T1"]["sla_level"] == 1 and g["T1"]["priority"] == "low" and g["T1"]["sla_breach"] == "first_response" and g["T1"]["escalated"]
            assert g["T2"]["sla_level"] == 2 and g["T2"]["priority"] == "high" and g["T2"]["sla_breach"] == "resolution"
            assert "sla_level" not in g["T3"] and "sla_level" not in g["T4"]
            assert g["T5"]["sla_level"] == 2 and g["T5"]["priority"] == "urgent"
            assert g["T6"].get("sla_level") == 1, "ticket without first_response_at field should escalate"
            assert MDB.cron_runs.find_one({"_id": f"{TID}_r1"})["result"]["escalated"] == 4
            MDB.tickets.update_one({"id": f"{TID}_T1"}, {"$set": {"resolution_due": iso(-1)}})
            MDB.cron_runs.insert_one({"_id": f"{TID}_r2"})
            run(lifecycle.run_sla(f"{TID}_r2"))
            g = {t["number"]: t for t in MDB.tickets.find({"tenant_id": TID})}
            assert g["T1"]["sla_level"] == 2 and g["T1"]["priority"] == "medium"
            assert g["T2"]["priority"] == "high", "level-2 tickets must not bump again"
            assert MDB.cron_runs.find_one({"_id": f"{TID}_r2"})["result"]["escalated"] == 1
            assert MDB.audit_logs.count_documents({"tenant_id": TID, "action": "sla_escalated"}) == 5
        finally:
            mp.undo()

    def test_inbox_shows_escalated_urgent(self):
        import workspace
        core.set_tenant(TID)
        out = run(workspace.build_inbox({"user_id": "TEST_x", "email": "x@x.com", "role": "support", "plan_modules": ["support", "work"]}))
        esc = [i for i in out["items"] if f"{TID}_T2" in (i.get("link") or "")]
        assert esc and esc[0]["urgent"], out["items"][:3]


# ---------- Inbox digest runner (email mocked; fake date key so real users' today digest is untouched) ----------
class TestDigest:
    def test_digest_run(self):
        sent, fail_for = [], set()

        async def fake_send(*, to, subject, html):
            sent.append((to, subject))
            return to not in fail_for
        fin = MDB.users.find_one({"email": "ec.finance+clerk_test@example.com"}, {"digest_opt_out": 1, "user_id": 1})
        prev = fin.get("digest_opt_out")
        mp = pytest.MonkeyPatch()
        mp.setattr(emailer, "send_email", fake_send)
        mp.setattr(digest, "today", lambda: "2099-01-01")
        MDB.users.update_one({"user_id": fin["user_id"]}, {"$set": {"digest_opt_out": True}})
        try:
            MDB.cron_runs.insert_one({"_id": f"{TID}_d1"})
            run(digest.run_digest(f"{TID}_d1", "https://app.test"))
            assert sent, "expected at least one user with pending items"
            assert all("waiting on you" in s for _, s in sent)
            assert "ec.finance+clerk_test@example.com" not in {t for t, _ in sent}
            n = MDB.reminders.count_documents({"_id": {"$regex": "^digest:2099-01-01:"}, "status": "sent"})
            assert n == len(sent)
            first = sent[0][0]
            uid = MDB.users.find_one({"email": first})["user_id"]
            MDB.reminders.update_one({"_id": f"digest:2099-01-01:{uid}"}, {"$set": {"status": "failed"}})
            sent.clear()
            MDB.cron_runs.insert_one({"_id": f"{TID}_d2"})
            run(digest.run_digest(f"{TID}_d2", "https://app.test"))
            assert [t for t, _ in sent] == [first], "only the failed one should be retried"
        finally:
            mp.undo()
            MDB.users.update_one({"user_id": fin["user_id"]}, {"$set": {"digest_opt_out": prev}} if prev is not None else {"$unset": {"digest_opt_out": ""}})
            MDB.reminders.delete_many({"_id": {"$regex": "^digest:2099-01-01:"}})


# ---------- SECURITY (expected to FAIL until fixed): multi-tenant Microsoft issuer must not accept tokens from foreign Entra tenants ----------
class TestOidcMultiTenantIssuer:
    def test_foreign_tenant_rejected(self):
        tmpl = "https://login.microsoftonline.com/{tenantid}/v2.0"

        async def disc(issuer):
            return {"issuer": tmpl, "token_endpoint": "https://idp.test/token", "jwks_uri": "https://idp.test/jwks", "authorization_endpoint": "https://idp.test/auth"}
        mp = pytest.MonkeyPatch()
        mp.setattr(sso_oidc, "_discovery", disc)
        MDB.organizations.update_one({"tenant_id": TID}, {"$set": {"sso.provider": "microsoft", "sso.issuer_url": "https://login.microsoftonline.com/organizations/v2.0"}})
        try:
            tok = id_token(iss="https://login.microsoftonline.com/ATTACKER-TENANT/v2.0", tid="ATTACKER-TENANT", email=f"victim.{TID.lower()}@{DOM}")
            loc, _ = callback(tok)
            assert "/sso-ticket" not in loc, f"token from a foreign Entra tenant was accepted: {loc}"
        finally:
            mp.undo()
            MDB.organizations.update_one({"tenant_id": TID}, {"$set": {"sso.provider": "okta", "sso.issuer_url": ISS}})
