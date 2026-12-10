# Iteration 11: in-process SAML 2.0 tests (start → ACS) with self-signed IdP cert and mocked Clerk. Run alone: pytest <file> -n 0
import asyncio
import base64
import datetime as dt
import os
import re
import sys
import time
import uuid
import zlib
from urllib.parse import parse_qs, urlparse

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from lxml import etree
from signxml import XMLSigner

sys.path.insert(0, "/app/backend")
from dotenv import load_dotenv  # noqa: E402

load_dotenv("/app/backend/.env")
from pymongo import MongoClient  # noqa: E402
from starlette.requests import Request  # noqa: E402

import billing  # noqa: E402
import sso_oidc  # noqa: E402
import sso_saml  # noqa: E402

MDB = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
LOOP = asyncio.new_event_loop()
TID = "TEST_it11_" + uuid.uuid4().hex[:6]
DOM = f"saml-{TID.lower().replace('_', '')}.example.org"
IDP = "http://adfs.test/adfs/services/trust"
CLERK_USERS, CREATED_UIDS = {}, []


def _keypair(serial):
    k = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    n = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "TEST ADFS")])
    now = dt.datetime.now(dt.timezone.utc)
    c = (x509.CertificateBuilder().subject_name(n).issuer_name(n).public_key(k.public_key()).serial_number(serial)
         .not_valid_before(now - dt.timedelta(days=1)).not_valid_after(now + dt.timedelta(days=30)).sign(k, hashes.SHA256()))
    return (k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()),
            c.public_bytes(serialization.Encoding.PEM).decode())


KEY, CERT = _keypair(1)
KEY2, CERT2 = _keypair(2)


def run(coro):
    return LOOP.run_until_complete(coro)


def req():
    return Request({"type": "http", "method": "GET", "path": "/", "headers": [(b"host", b"app.test")], "query_string": b""})


SP = sso_saml.sp_urls(billing.app_url(req()))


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
    mp.setattr(sso_oidc, "_clerk", fake_clerk)
    MDB.organizations.insert_one({"tenant_id": TID, "name": "TEST_it11 org", "status": "active", "subscription": {"max_users": 0},
                                  "sso": {"enabled": True, "provider": "saml", "domains": [DOM], "auto_provision": True, "default_role": "member",
                                          "idp_sso_url": "https://adfs.test/adfs/ls/", "idp_entity_id": IDP, "idp_cert": sso_saml.normalize_cert(CERT),
                                          "status": "live"}})
    yield
    mp.undo()
    MDB.organizations.delete_one({"tenant_id": TID})
    MDB.users.delete_many({"tenant_id": TID})
    MDB.users.delete_many({"user_id": {"$in": CREATED_UIDS}})
    MDB.audit_logs.delete_many({"tenant_id": TID})
    MDB.sso_states.delete_many({"tenant_id": TID})


def start():
    r = run(sso_saml.saml_start(req(), email=f"asha@{DOM}"))
    assert r.status_code == 302
    q = parse_qs(urlparse(r.headers["location"]).query)
    relay = q["RelayState"][0]
    return relay, MDB.sso_states.find_one({"_id": relay})["request_id"], q


def ts(minutes):
    return (dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")


def assertion(rid, email, aud=None, iss=IDP, nb=-1, noa=5, recipient=None, aid=None):
    aid = aid or "_" + uuid.uuid4().hex
    return (f'<saml:Assertion xmlns:saml="urn:oasis:names:tc:SAML:2.0:assertion" ID="{aid}" Version="2.0" IssueInstant="{ts(0)}">'
            f'<saml:Issuer>{iss}</saml:Issuer><saml:Subject><saml:NameID>{email}</saml:NameID>'
            f'<saml:SubjectConfirmation Method="urn:oasis:names:tc:SAML:2.0:cm:bearer"><saml:SubjectConfirmationData InResponseTo="{rid}" '
            f'NotOnOrAfter="{ts(noa)}" Recipient="{recipient or SP["acs_url"]}"/></saml:SubjectConfirmation></saml:Subject>'
            f'<saml:Conditions NotBefore="{ts(nb)}" NotOnOrAfter="{ts(noa)}"><saml:AudienceRestriction><saml:Audience>{aud or SP["entity_id"]}</saml:Audience>'
            f'</saml:AudienceRestriction></saml:Conditions><saml:AttributeStatement>'
            f'<saml:Attribute Name="http://schemas.xmlsoap.org/ws/2005/05/identity/claims/emailaddress"><saml:AttributeValue>{email}</saml:AttributeValue></saml:Attribute>'
            f'<saml:Attribute Name="http://schemas.xmlsoap.org/ws/2005/05/identity/claims/name"><saml:AttributeValue>Asha TEST</saml:AttributeValue></saml:Attribute>'
            f'</saml:AttributeStatement></saml:Assertion>')


def sign(xml, key=KEY, cert=CERT):
    return XMLSigner(c14n_algorithm="http://www.w3.org/2001/10/xml-exc-c14n#").sign(etree.fromstring(xml), key=key, cert=cert)


def response(rid, children, status="urn:oasis:names:tc:SAML:2.0:status:Success"):
    r = etree.fromstring(f'<samlp:Response xmlns:samlp="urn:oasis:names:tc:SAML:2.0:protocol" ID="_r{uuid.uuid4().hex}" Version="2.0" '
                         f'IssueInstant="{ts(0)}" InResponseTo="{rid}"><samlp:Status><samlp:StatusCode Value="{status}"/></samlp:Status></samlp:Response>')
    for ch in children:
        r.append(ch if not isinstance(ch, str) else etree.fromstring(ch))
    return base64.b64encode(etree.tostring(r)).decode()


def acs(relay, b64):
    return run(sso_saml.saml_acs(req(), SAMLResponse=b64, RelayState=relay)).headers["location"]


EMAIL = f"asha@{DOM}"


class TestSamlStartAndMetadata:
    def test_start_builds_deflated_authn_request(self):
        relay, rid, q = start()
        xml = zlib.decompress(base64.b64decode(q["SAMLRequest"][0]), -15).decode()
        assert f'ID="{rid}"' in xml and SP["acs_url"] in xml and SP["entity_id"] in xml
        assert urlparse(start.__globals__["MDB"].organizations.find_one({"tenant_id": TID})["sso"]["idp_sso_url"]).netloc == "adfs.test"

    def test_start_unknown_domain(self):
        r = run(sso_saml.saml_start(req(), email="x@not-configured-it11.example.org"))
        assert "sso_error=not_configured" in r.headers["location"]

    def test_metadata_xml(self):
        r = run(sso_saml.metadata(req()))
        body = r.body.decode()
        assert "EntityDescriptor" in body and SP["acs_url"] in body and 'WantAssertionsSigned="true"' in body


class TestSamlAcs:
    def test_happy_path_provisions_user(self):
        relay, rid, _ = start()
        loc = acs(relay, response(rid, [sign(assertion(rid, EMAIL))]))
        assert "/sso-ticket#ticket=tkt_" in loc, loc
        u = MDB.users.find_one({"email": EMAIL})
        assert u and u["tenant_id"] == TID and u["role"] == "member" and u["sso_subject"] == f"saml:{IDP}:{EMAIL}"

    def test_signed_response_envelope_also_ok(self):
        relay, rid, _ = start()
        raw = base64.b64decode(response(rid, [assertion(rid, EMAIL)]))
        signed = sign(raw.decode())
        assert "/sso-ticket#ticket=" in acs(relay, base64.b64encode(etree.tostring(signed)).decode())

    def test_replayed_relay_state(self):
        relay, rid, _ = start()
        good = response(rid, [sign(assertion(rid, EMAIL))])
        assert "/sso-ticket#" in acs(relay, good)
        assert "sso_error=expired" in acs(relay, good)

    def test_replayed_assertion_id(self):
        relay, rid, _ = start()
        aid = "_" + uuid.uuid4().hex
        good = response(rid, [sign(assertion(rid, EMAIL, aid=aid))])
        assert "/sso-ticket#" in acs(relay, good)
        st = MDB.sso_states.find_one({"_id": relay})
        assert st is None
        relay2 = "TEST_relay_" + uuid.uuid4().hex
        MDB.sso_states.insert_one({"_id": relay2, "kind": "saml", "tenant_id": TID, "request_id": rid, "email": EMAIL, "exp": time.time() + 600})
        assert "sso_error=verification_failed" in acs(relay2, good)

    def test_wrong_audience(self):
        relay, rid, _ = start()
        assert "verification_failed" in acs(relay, response(rid, [sign(assertion(rid, EMAIL, aud="https://evil.example"))]))

    def test_wrong_issuer(self):
        relay, rid, _ = start()
        assert "verification_failed" in acs(relay, response(rid, [sign(assertion(rid, EMAIL, iss="http://evil/trust"))]))

    def test_wrong_signing_key(self):
        relay, rid, _ = start()
        assert "verification_failed" in acs(relay, response(rid, [sign(assertion(rid, EMAIL), key=KEY2, cert=CERT2)]))

    def test_tampered_after_signing(self):
        relay, rid, _ = start()
        s = etree.tostring(sign(assertion(rid, EMAIL))).decode().replace(EMAIL, f"ceo@{DOM}")
        assert "verification_failed" in acs(relay, response(rid, [s]))
        assert not MDB.users.find_one({"email": f"ceo@{DOM}"})

    def test_unsigned_assertion(self):
        relay, rid, _ = start()
        assert "verification_failed" in acs(relay, response(rid, [assertion(rid, EMAIL)]))

    def test_in_response_to_mismatch(self):
        relay, rid, _ = start()
        assert "verification_failed" in acs(relay, response(rid, [sign(assertion("_nope", EMAIL))]))

    def test_wrong_recipient(self):
        relay, rid, _ = start()
        assert "verification_failed" in acs(relay, response(rid, [sign(assertion(rid, EMAIL, recipient="https://evil/acs"))]))

    def test_expired_assertion(self):
        relay, rid, _ = start()
        assert "verification_failed" in acs(relay, response(rid, [sign(assertion(rid, EMAIL, nb=-30, noa=-10))]))

    def test_not_yet_valid(self):
        relay, rid, _ = start()
        assert "verification_failed" in acs(relay, response(rid, [sign(assertion(rid, EMAIL, nb=10, noa=20))]))

    def test_wrong_domain(self):
        relay, rid, _ = start()
        assert "domain_mismatch" in acs(relay, response(rid, [sign(assertion(rid, "asha@other-it11.example.org"))]))

    def test_idp_status_failure(self):
        relay, rid, _ = start()
        assert "verification_failed" in acs(relay, response(rid, [sign(assertion(rid, EMAIL))], status="urn:oasis:names:tc:SAML:2.0:status:Responder"))

    def test_two_signed_assertions_rejected_or_signed_one_used(self):
        # XSW: an unsigned evil assertion next to a validly signed one must never log in as the evil email
        relay, rid, _ = start()
        evil = f"evil@{DOM}"
        loc = acs(relay, response(rid, [assertion(rid, evil), sign(assertion(rid, EMAIL))]))
        assert not MDB.users.find_one({"email": evil}), loc

    def test_encrypted_assertion_rejected(self):
        relay, rid, _ = start()
        enc = '<saml:EncryptedAssertion xmlns:saml="urn:oasis:names:tc:SAML:2.0:assertion"><x/></saml:EncryptedAssertion>'
        assert "verification_failed" in acs(relay, response(rid, [enc]))

    def test_missing_relay(self):
        assert "sso_error=expired" in acs("", response("_x", [sign(assertion("_x", EMAIL))]))


def test_normalize_cert_rejects_junk():
    with pytest.raises(ValueError):
        sso_saml.normalize_cert("hello")
    assert sso_saml.normalize_cert(CERT).startswith("-----BEGIN CERTIFICATE-----")
    assert re.search(r"[A-Za-z0-9+/=]{64}\n", sso_saml.normalize_cert(CERT.replace("\n", "")))


def test_normalize_cert_rejects_random_base64_not_x509():
    # spec: enabled SAML requires a *valid* certificate
    with pytest.raises(ValueError):
        sso_saml.normalize_cert(base64.b64encode(os.urandom(300)).decode())
