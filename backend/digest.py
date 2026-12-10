import hmac
import logging
import os
from html import escape

from fastapi import APIRouter, BackgroundTasks, Header, HTTPException, Request

import emailer
from billing import app_url
from core import IN_ENV, db, get_org, new_id, now, set_tenant, today

router = APIRouter(prefix="/api")
log = logging.getLogger(__name__)


def _digest_html(name: str, org: str, items: list, base: str) -> str:
    rows = "".join(
        f'<tr><td style="padding:8px 0;border-bottom:1px solid #E2E8F0;font-size:14px">{escape(i["title"])}'
        f'<br><span style="color:#64748B;font-size:12px">{escape(i["kind"].title())}{" · due " + escape(i["due"][:10]) if i.get("due") else ""}'
        f'{" · OVERDUE" if i["overdue"] else ""}</span></td></tr>' for i in items[:15])
    more = f'<p style="font-size:13px;color:#64748B">…and {len(items) - 15} more.</p>' if len(items) > 15 else ""
    body = (f'<p>Good morning {escape(name or "there")},</p><p>Here is what is waiting on you at <strong>{escape(org)}</strong> today.</p>'
            f'<table role="presentation" width="100%">{rows}</table>{more}'
            f'<p style="font-size:12px;color:#64748B">You get this on weekdays only when something is pending. Turn it off from My inbox in the app.</p>')
    return emailer._wrap(f"{len(items)} item{'s' if len(items) != 1 else ''} need your attention", body, f"{base}/app/inbox", "Open my inbox")


async def run_digest(run_id: str, base: str):
    sent = 0
    for u in await db.users.find({**IN_ENV, "status": {"$ne": "revoked"}, "digest_opt_out": {"$ne": True}, "tenant_id": {"$nin": [None, ""]},
                                  "email": {"$regex": "@"}}, {"_id": 0}).to_list(10000):
        try:
            sent += await _digest_one(u, run_id, base)
        except Exception as exc:
            log.exception("digest failed for %s: %s", u.get("user_id"), exc)
    await db.cron_runs.update_one({"_id": run_id}, {"$set": {"result": {"sent": sent}}})
    log.info("inbox digest %s: %s emails", run_id, sent)


async def _digest_one(u, run_id, base) -> int:
    from workspace import build_inbox
    key = f"digest:{today()}:{u['user_id']}"
    if await db.reminders.find_one({"_id": key, "status": "sent"}):
        return 0
    set_tenant(u["tenant_id"])
    org = await get_org()
    if org.get("status") == "suspended" or not u.get("role"):
        return 0
    member = {**u, "plan_modules": [*(org.get("subscription") or {}).get("modules", []), "work"]}
    items = [i for i in (await build_inbox(member))["items"] if i["overdue"] or i["kind"] == "approval"]
    if not items:
        return 0
    ok = await emailer.send_email(to=u["email"], subject=f"{org['name']}: {len(items)} item{'s' if len(items) != 1 else ''} waiting on you",
                                  html=_digest_html(u.get("name", ""), org["name"], items, base))
    await db.reminders.update_one({"_id": key}, {"$set": {"tenant_id": u["tenant_id"], "kind": "digest", "run_id": run_id, "at": now(),
                                                          "items": len(items), "status": "sent" if ok else "failed"}}, upsert=True)
    return int(bool(ok))


@router.post("/cron/inbox-digest")
async def cron_digest(request: Request, tasks: BackgroundTasks, authorization: str = Header("")):
    # Cron endpoints must ack 2xx immediately; enqueue/background the actual work.
    secret = os.environ.get("WEBHOOK_CRON_SECRET", "")
    token = authorization[7:] if authorization.lower().startswith("bearer ") else ""
    if not secret or not token or not hmac.compare_digest(token, secret):
        raise HTTPException(401, "Unauthorized")
    run_id = request.headers.get("x-webhook-id") or new_id()
    try:
        await db.cron_runs.insert_one({"_id": run_id, "name": "inbox-digest", "at": now()})
    except Exception:
        return {"ok": True, "duplicate": True}
    tasks.add_task(run_digest, run_id, app_url(request))
    return {"ok": True}
