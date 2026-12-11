import ipaddress
import logging
import os
import re
from html import escape
from html.parser import HTMLParser
from urllib.parse import urlparse

import httpx

log = logging.getLogger(__name__)
EMAIL_BASE_URL = "https://integrations.emergentagent.com"

_SHORTENERS = ("bit.ly", "tinyurl.com", "t.co", "is.gd", "cutt.ly", "goo.gl", "rebrand.ly")
_CRED_ASK = ("reply with your password", "reply with the code", "send your password", "cvv",
             "send us your password", "enter your password below", "confirm your card number",
             "your full card number", "seed phrase", "recovery phrase", "verify your card",
             "social security number", "confirm your bank details")
_HOSTISH = re.compile(r"\b(?:https?://)?((?:[a-z0-9-]+\.)+[a-z]{2,})", re.I)


def _host_ok(host: str) -> bool:
    if not host or "xn--" in host:
        return False
    try:
        ipaddress.ip_address(host)
        return False
    except ValueError:
        pass
    return not any(host == s or host.endswith("." + s) for s in _SHORTENERS)


def _same_site(shown: str, real: str) -> bool:
    return shown == real or real.endswith("." + shown) or shown.endswith("." + real)


class _EmailScan(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags, self.urls, self.anchors = set(), [], []
        self._href, self._text = None, []

    def handle_starttag(self, tag, attrs):
        self.tags.add(tag.lower())
        self.urls += [v for k, v in attrs if k.lower() in ("href", "src") and v]
        if tag.lower() == "a":
            self._href = dict((k.lower(), v) for k, v in attrs).get("href")
            self._text = []

    def handle_data(self, data):
        if self._href is not None:
            self._text.append(data)

    def handle_endtag(self, tag):
        if tag.lower() == "a" and self._href is not None:
            self.anchors.append((self._href, "".join(self._text)))
            self._href, self._text = None, []


def _assert_safe_email(subject: str, html: str) -> None:
    scan = _EmailScan()
    scan.feed(html)
    if scan.tags & {"form", "input", "textarea", "select"}:
        raise ValueError("No forms or input fields in email (G2)")
    body = f"{subject}\n{html}".lower()
    for p in _CRED_ASK:
        if p in body:
            raise ValueError(f"Email asks the recipient for credentials: {p!r} (G2)")
    for url in scan.urls:
        low = url.strip().lower()
        if low.startswith(("mailto:", "tel:", "cid:", "#")):
            continue
        if not low.startswith("https://"):
            raise ValueError(f"Email links/assets must be absolute https: {url!r} (G3)")
        host = urlparse(low).hostname or ""
        if not _host_ok(host) or urlparse(low).username is not None:
            raise ValueError(f"Shortened, numeric-host or credential-bearing URL: {url!r} (G3)")
    for href, text in scan.anchors:
        real = urlparse(href.strip().lower()).hostname or ""
        if not real:
            continue
        for m in _HOSTISH.finditer(text):
            if not _same_site(m.group(1).lower(), real):
                raise ValueError(f"Anchor text {m.group(1)!r} ≠ real link host {real!r} (G3)")


async def send_email(*, to: str, subject: str, html: str):
    """Best-effort send; returns email id or None. Never raises to callers."""
    _assert_safe_email(subject, html)
    payload = {"to": [to], "subject": subject, "html": html, "from_name": os.environ["EMAIL_FROM_NAME"]}
    if os.environ.get("EMAIL_REPLY_TO"):
        payload["contact_email"] = os.environ["EMAIL_REPLY_TO"]
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(f"{EMAIL_BASE_URL}/api/v1/email/send", headers={"X-Email-Key": os.environ["EMERGENT_EMAIL_KEY"]}, json=payload)
        resp.raise_for_status()
        return resp.json().get("id")
    except httpx.HTTPStatusError as e:
        log.warning("Email not sent (%s): %s", e.response.status_code, e.response.text[:300])
    except Exception as e:
        log.error("Email send error: %s", e)
    return None


def _wrap(title: str, body_html: str, cta_url: str = "", cta: str = "") -> str:
    brand = escape(os.environ["EMAIL_FROM_NAME"])
    return (f'<table role="presentation" width="100%" style="background:#0B1220;padding:24px 0"><tr><td align="center">'
            f'<table role="presentation" width="560" style="background:#ffffff;border-radius:10px;font-family:Arial,sans-serif;color:#0F172A">'
            f'<tr><td style="background:#FACC15;padding:16px 24px;border-radius:10px 10px 0 0;font-weight:bold;font-size:18px">{brand}</td></tr>'
            f'<tr><td style="padding:24px"><h2 style="margin:0 0 12px;font-size:20px">{escape(title)}</h2>{body_html}'
            + (f'<p style="margin:24px 0"><a href="{escape(cta_url)}" style="background:#FACC15;color:#0F172A;padding:12px 20px;border-radius:6px;'
               f'text-decoration:none;font-weight:bold">{escape(cta)}</a></p>' if cta_url else "") +
            f'<p style="font-size:12px;color:#64748B">Sent by {brand}. We never ask for your password or card details by email.</p></td></tr></table>'
            f'</td></tr></table>')


async def send_invite(app_url: str, email: str, org_name: str, role: str, inviter: str, name: str = ""):
    html = _wrap(f"You're invited to {org_name}",
                 f'<p>Hi {escape(name or "there")},</p><p>{escape(inviter or "Your administrator")} has invited you to join '
                 f'<strong>{escape(org_name)}</strong> on Enterprise Connect as <strong>{escape(role)}</strong>.</p>'
                 f'<p>Create your account using this email address ({escape(email)}) and you will land straight in your organisation.</p>',
                 f"{app_url}/sign-up", "Create your account")
    return await send_email(to=email, subject=f"Join {org_name} on Enterprise Connect", html=html)


async def send_expiry_reminder(app_url: str, email: str, org_name: str, plan: str, expiry: str, days: int):
    html = _wrap(f"Your {plan} plan expires in {days} day{'s' if days != 1 else ''}",
                 f'<p>The {escape(plan)} subscription for <strong>{escape(org_name)}</strong> expires on <strong>{escape(expiry)}</strong>.</p>'
                 f'<p>After expiry the workspace becomes read-only. Renew online from Billing &amp; plan to keep working without interruption.</p>',
                 f"{app_url}/app/billing", "Renew now")
    return await send_email(to=email, subject=f"{org_name}: subscription expires on {expiry}", html=html)
