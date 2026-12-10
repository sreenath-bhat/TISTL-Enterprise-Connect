import base64
import logging
import re
import secrets
import time
import zlib
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode
from xml.sax.saxutils import escape

from fastapi import APIRouter, Form
from fastapi.responses import RedirectResponse, Response
from lxml import etree
from signxml import XMLVerifier
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request

from billing import app_url
from core import db
from sso_oidc import _fail, _org_for, finish_login

router = APIRouter(prefix="/api")
log = logging.getLogger(__name__)
NS = {"samlp": "urn:oasis:names:tc:SAML:2.0:protocol", "saml": "urn:oasis:names:tc:SAML:2.0:assertion"}
EMAIL_ATTRS = ("http://schemas.xmlsoap.org/ws/2005/05/identity/claims/emailaddress", "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/upn",
               "email", "mail", "urn:oid:0.9.2342.19200300.100.1.3")
NAME_ATTRS = ("http://schemas.xmlsoap.org/ws/2005/05/identity/claims/name", "http://schemas.microsoft.com/identity/claims/displayname", "displayName", "name")
SKEW = 120


def sp_urls(base: str) -> dict:
    return {"entity_id": f"{base}/api/sso/saml/metadata", "acs_url": f"{base}/api/sso/saml/acs", "metadata_url": f"{base}/api/sso/saml/metadata"}


def normalize_cert(raw: str) -> str:
    body = re.sub(r"-----(BEGIN|END) CERTIFICATE-----|\s", "", raw or "")
    if len(body) < 200 or not re.fullmatch(r"[A-Za-z0-9+/=]+", body):
        raise ValueError("bad certificate")
    from cryptography import x509
    c = x509.load_der_x509_certificate(base64.b64decode(body))
    if c.not_valid_after_utc < datetime.now(timezone.utc):
        raise ValueError("certificate expired")
    return "-----BEGIN CERTIFICATE-----\n" + "\n".join(body[i:i + 64] for i in range(0, len(body), 64)) + "\n-----END CERTIFICATE-----\n"


def saml_ready(sso: dict) -> bool:
    return bool(sso.get("provider") == "saml" and str(sso.get("idp_sso_url", "")).startswith("https://") and sso.get("idp_entity_id") and sso.get("idp_cert"))


@router.get("/sso/saml/metadata")
async def metadata(request: Request):
    u = sp_urls(app_url(request))
    xml = (f'<?xml version="1.0"?><md:EntityDescriptor xmlns:md="urn:oasis:names:tc:SAML:2.0:metadata" entityID="{escape(u["entity_id"])}">'
           '<md:SPSSODescriptor AuthnRequestsSigned="false" WantAssertionsSigned="true" protocolSupportEnumeration="urn:oasis:names:tc:SAML:2.0:protocol">'
           '<md:NameIDFormat>urn:oasis:names:tc:SAML:1.1:nameid-format:emailAddress</md:NameIDFormat>'
           f'<md:AssertionConsumerService Binding="urn:oasis:names:tc:SAML:2.0:bindings:HTTP-POST" Location="{escape(u["acs_url"])}" index="0" isDefault="true"/>'
           '</md:SPSSODescriptor></md:EntityDescriptor>')
    return Response(xml, media_type="application/samlmetadata+xml")


@router.get("/sso/saml/start")
async def saml_start(request: Request, email: str):
    base = app_url(request)
    org = await _org_for(email.strip().lower())
    if not org or not saml_ready(org["sso"]):
        return _fail(base, "not_configured")
    sso, u = org["sso"], sp_urls(base)
    rid, relay = "_" + secrets.token_hex(20), secrets.token_urlsafe(24)
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    req = (f'<samlp:AuthnRequest xmlns:samlp="{NS["samlp"]}" xmlns:saml="{NS["saml"]}" ID="{rid}" Version="2.0" IssueInstant="{stamp}" '
           f'Destination="{escape(sso["idp_sso_url"])}" AssertionConsumerServiceURL="{escape(u["acs_url"])}" '
           f'ProtocolBinding="urn:oasis:names:tc:SAML:2.0:bindings:HTTP-POST"><saml:Issuer>{escape(u["entity_id"])}</saml:Issuer>'
           '<samlp:NameIDPolicy Format="urn:oasis:names:tc:SAML:1.1:nameid-format:unspecified" AllowCreate="true"/></samlp:AuthnRequest>')
    deflated = zlib.compress(req.encode())[2:-4]
    await db.sso_states.create_index("exp_at", expireAfterSeconds=0)
    await db.sso_states.insert_one({"_id": relay, "kind": "saml", "tenant_id": org["tenant_id"], "request_id": rid, "email": email.lower(), "exp": time.time() + 600,
                                    "exp_at": datetime.now(timezone.utc) + timedelta(minutes=10)})
    sep = "&" if "?" in sso["idp_sso_url"] else "?"
    return RedirectResponse(f"{sso['idp_sso_url']}{sep}{urlencode({'SAMLRequest': base64.b64encode(deflated).decode(), 'RelayState': relay})}", 302)


def _ts(v: str) -> float:
    return datetime.fromisoformat(v.replace("Z", "+00:00")).timestamp()


def verify_response(raw_b64: str, sso: dict, sp: dict, request_id: str) -> dict:
    xml = base64.b64decode(raw_b64)
    parser = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False)
    root = etree.fromstring(xml, parser=parser)
    status = root.find("samlp:Status/samlp:StatusCode", NS)
    if status is None or not status.get("Value", "").endswith(":Success"):
        raise ValueError("IdP status not success")
    if root.find(".//saml:EncryptedAssertion", NS) is not None:
        raise ValueError("encrypted assertions are not supported")
    signed = XMLVerifier().verify(xml, x509_cert=sso["idp_cert"]).signed_xml
    tag = etree.QName(signed).localname
    assertions = [signed] if tag == "Assertion" else signed.findall("saml:Assertion", NS) if tag == "Response" else []
    if len(assertions) != 1:
        raise ValueError("expected exactly one signed assertion")
    a, now = assertions[0], time.time()
    if (a.findtext("saml:Issuer", namespaces=NS) or "").strip() != sso["idp_entity_id"]:
        raise ValueError("issuer mismatch")
    cond = a.find("saml:Conditions", NS)
    if cond is None or (cond.get("NotBefore") and _ts(cond.get("NotBefore")) > now + SKEW) or (cond.get("NotOnOrAfter") and _ts(cond.get("NotOnOrAfter")) <= now - SKEW):
        raise ValueError("assertion not valid now")
    if sp["entity_id"] not in [x.text.strip() for x in cond.findall("saml:AudienceRestriction/saml:Audience", NS) if x.text]:
        raise ValueError("audience mismatch")
    scd = a.find("saml:Subject/saml:SubjectConfirmation/saml:SubjectConfirmationData", NS)
    if scd is None or scd.get("Recipient") != sp["acs_url"] or scd.get("InResponseTo") != request_id or not scd.get("NotOnOrAfter") or _ts(scd.get("NotOnOrAfter")) <= now - SKEW:
        raise ValueError("subject confirmation mismatch")
    attrs = {at.get("Name"): (at.findtext("saml:AttributeValue", namespaces=NS) or "").strip() for at in a.findall("saml:AttributeStatement/saml:Attribute", NS)}
    nameid = (a.findtext("saml:Subject/saml:NameID", namespaces=NS) or "").strip()
    email = next((attrs[k] for k in EMAIL_ATTRS if attrs.get(k) and "@" in attrs[k]), nameid if "@" in nameid else "")
    name = next((attrs[k] for k in NAME_ATTRS if attrs.get(k)), "")
    return {"email": email.lower(), "name": name, "nameid": nameid, "assertion_id": a.get("ID", "")}


@router.post("/sso/saml/acs")
async def saml_acs(request: Request, SAMLResponse: str = Form(""), RelayState: str = Form("")):
    base = app_url(request)
    st = await db.sso_states.find_one_and_delete({"_id": RelayState, "kind": "saml"}) if RelayState else None
    if not st or st["exp"] < time.time():
        return _fail(base, "expired")
    org = await db.organizations.find_one({"tenant_id": st["tenant_id"]}, {"_id": 0})
    sso = (org or {}).get("sso") or {}
    if not sso.get("enabled") or not saml_ready(sso) or not SAMLResponse:
        return _fail(base, "not_configured")
    try:
        info = await run_in_threadpool(verify_response, SAMLResponse, sso, sp_urls(base), st["request_id"])
        await db.sso_states.insert_one({"_id": f"assertion:{info['assertion_id']}", "kind": "replay", "exp_at": datetime.now(timezone.utc) + timedelta(hours=1)})
    except Exception as exc:
        log.warning("SAML response rejected for %s: %s", st["tenant_id"], exc)
        return _fail(base, "verification_failed")
    email = info["email"]
    if "@" not in email or email.split("@")[1] not in sso.get("domains", []):
        return _fail(base, "domain_mismatch")
    return await finish_login(base, org, sso, email, info["name"] or email.split("@")[0], f"saml:{sso['idp_entity_id']}:{info['nameid'] or email}")
