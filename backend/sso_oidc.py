import base64
import hashlib
import logging
import os
import secrets
import time
from urllib.parse import urlencode

import httpx
import jwt
from datetime import datetime, timedelta, timezone
from starlette.concurrency import run_in_threadpool
from fastapi import APIRouter
from fastapi.responses import RedirectResponse
from starlette.requests import Request

from billing import app_url
from core import ENV, ROLES, audit, db, now, seats_used, set_tenant

router = APIRouter(prefix="/api")
log = logging.getLogger(__name__)
CLERK_API = "https://api.clerk.com/v1"
_jwks: dict = {}


def _fail(base: str, msg: str):
    return RedirectResponse(f"{base}/sign-in?sso_error={msg}", 303)


async def _discovery(issuer: str) -> dict:
    async with httpx.AsyncClient(timeout=15) as c:
        r = await c.get(issuer.rstrip("/") + "/.well-known/openid-configuration")
        r.raise_for_status()
        return r.json()


async def _org_for(email: str):
    dom = email.split("@")[-1].lower()
    return await db.organizations.find_one({"sso.enabled": True, "sso.provider": {"$in": ["microsoft", "okta", "saml"]}, "sso.domains": dom,
                                            "status": {"$ne": "suspended"}}, {"_id": 0})


def oidc_ready(sso: dict) -> bool:
    return bool(sso.get("provider") in {"microsoft", "okta"} and sso.get("issuer_url", "").startswith("https://") and sso.get("client_id") and sso.get("client_secret"))


@router.get("/sso/oidc/start")
async def oidc_start(request: Request, email: str):
    base = app_url(request)
    org = await _org_for(email.strip().lower())
    if not org or org["sso"]["provider"] == "saml" or not oidc_ready(org["sso"]):
        return _fail(base, "not_configured")
    sso = org["sso"]
    try:
        conf = await _discovery(sso["issuer_url"])
    except Exception as exc:
        log.warning("OIDC discovery failed for %s: %s", org["tenant_id"], exc)
        return _fail(base, "provider_unreachable")
    state, nonce, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(24), secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    await db.sso_states.create_index("exp_at", expireAfterSeconds=0)
    await db.sso_states.insert_one({"_id": state, "tenant_id": org["tenant_id"], "nonce": nonce, "verifier": verifier, "email": email.lower(),
                                    "exp": time.time() + 600, "exp_at": datetime.now(timezone.utc) + timedelta(minutes=10)})
    q = {"client_id": sso["client_id"], "response_type": "code", "scope": "openid email profile", "redirect_uri": f"{base}/api/sso/oidc/callback",
         "state": state, "nonce": nonce, "code_challenge": challenge, "code_challenge_method": "S256", "login_hint": email}
    return RedirectResponse(f"{conf['authorization_endpoint']}?{urlencode(q)}", 302)


def _clerk(method: str, path: str, **kw):
    r = httpx.request(method, CLERK_API + path, headers={"Authorization": f"Bearer {os.environ['CLERK_SECRET_KEY']}"}, timeout=20, **kw)
    r.raise_for_status()
    return r.json()


async def _verify_id_token(token: str, conf: dict, sso: dict, nonce: str) -> dict:
    url = conf["jwks_uri"]
    if url not in _jwks:
        _jwks[url] = jwt.PyJWKClient(url, cache_keys=True)
    key = _jwks[url].get_signing_key_from_jwt(token).key
    claims = jwt.decode(token, key, algorithms=["RS256", "RS384", "RS512", "ES256"], audience=sso["client_id"], options={"require": ["exp", "iat", "iss", "aud"]},
                        leeway=60)
    iss = claims["iss"]
    expected = conf["issuer"]
    if "{tenantid}" in expected:
        expected = expected.replace("{tenantid}", claims.get("tid", ""))
    if iss != expected or "{tenantid}" in conf["issuer"] and claims.get("tid", "").lower() not in sso["issuer_url"].lower():
        raise ValueError("issuer mismatch")
    if claims.get("nonce") != nonce:
        raise ValueError("nonce mismatch")
    return claims


@router.get("/sso/oidc/callback")
async def oidc_callback(request: Request, state: str = "", code: str = "", error: str = ""):
    base = app_url(request)
    st = await db.sso_states.find_one_and_delete({"_id": state}) if state else None
    if not st or st["exp"] < time.time():
        return _fail(base, "expired")
    if error or not code:
        return _fail(base, "denied")
    org = await db.organizations.find_one({"tenant_id": st["tenant_id"]}, {"_id": 0})
    sso = (org or {}).get("sso") or {}
    if not oidc_ready(sso) or not sso.get("enabled"):
        return _fail(base, "not_configured")
    try:
        conf = await _discovery(sso["issuer_url"])
        async with httpx.AsyncClient(timeout=20) as c:
            tr = await c.post(conf["token_endpoint"], data={"grant_type": "authorization_code", "code": code, "redirect_uri": f"{base}/api/sso/oidc/callback",
                                                            "client_id": sso["client_id"], "client_secret": sso["client_secret"], "code_verifier": st["verifier"]})
        tr.raise_for_status()
        claims = await _verify_id_token(tr.json()["id_token"], conf, sso, st["nonce"])
    except Exception as exc:
        log.warning("OIDC callback failed for %s: %s", st["tenant_id"], exc)
        return _fail(base, "verification_failed")
    email = (claims.get("email") or claims.get("preferred_username") or claims.get("upn") or "").strip().lower()
    if claims.get("email_verified") is False or "@" not in email or email.split("@")[1] not in sso.get("domains", []):
        return _fail(base, "domain_mismatch")
    subject = f"{sso['provider']}:{claims.get('tid', '')}:{claims.get('oid') or claims['sub']}"
    return await finish_login(base, org, sso, email, claims.get("name") or email.split("@")[0], subject)


async def finish_login(base: str, org: dict, sso: dict, email: str, name: str, subject: str):
    try:
        found = await run_in_threadpool(_clerk, "GET", "/users", params={"email_address": email})
        cu = found[0] if found else await run_in_threadpool(_clerk, "POST", "/users", json={"email_address": [email], "skip_password_requirement": True,
                                                                    "first_name": name.split(" ")[0][:50], "last_name": " ".join(name.split(" ")[1:])[:50]})
    except Exception as exc:
        log.warning("Clerk user lookup failed: %s", exc)
        return _fail(base, "account_error")
    uid = cu["id"]
    existing = await db.users.find_one({"user_id": uid}, {"_id": 0})
    if existing and existing.get("tenant_id") and existing["tenant_id"] != org["tenant_id"]:
        return _fail(base, "other_organisation")
    if existing and existing.get("status") == "revoked":
        return _fail(base, "revoked")
    if existing and existing.get("sso_subject") and existing["sso_subject"] != subject:
        return _fail(base, "verification_failed")
    await db.users.update_one({"user_id": uid, "sso_subject": {"$exists": False}}, {"$set": {"sso_subject": subject}})
    if not existing or not existing.get("tenant_id"):
        if not sso.get("auto_provision") and not await db.invites.find_one({"email": email, "tenant_id": org["tenant_id"], "status": "pending"}):
            return _fail(base, "not_invited")
        limit = (org.get("subscription") or {}).get("max_users", 0)
        if limit and await seats_used(org["tenant_id"]) >= limit:
            return _fail(base, "seat_limit")
        inv = await db.invites.find_one_and_update({"email": email, "tenant_id": org["tenant_id"], "status": "pending"},
                                                   {"$set": {"status": "accepted", "accepted_at": now(), "user_id": uid}})
        role = (inv or {}).get("role") or sso.get("default_role", "member")
        await db.users.update_one({"user_id": uid}, {"$set": {"tenant_id": org["tenant_id"], "role": role if role in ROLES else "member", "email": email, "name": name,
                                                              "env": ENV, "is_super": False, "sso_subject": subject}, "$setOnInsert": {"status": "active", "created_at": now()}}, upsert=True)
    try:
        ticket = (await run_in_threadpool(_clerk, "POST", "/sign_in_tokens", json={"user_id": uid, "expires_in_seconds": 120}))["token"]
    except Exception as exc:
        log.warning("Clerk sign-in token failed: %s", exc)
        return _fail(base, "account_error")
    set_tenant(org["tenant_id"])
    await audit({"user_id": uid, "name": name}, "sso_login", "users", uid, sso["provider"])
    return RedirectResponse(f"{base}/sso-ticket#{urlencode({'ticket': ticket})}", 303)
