import hmac
import logging
import os
import re
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, BackgroundTasks, Body, Depends, Header, HTTPException, Request, Response
from starlette.concurrency import run_in_threadpool

import storage
from core import ROLES, audit, current_member, db, get_org, new_id, now, require_role, set_tenant, tenant, today
from logic import ACTIONS, ENTITIES, fail, get_doc, insert, save

router = APIRouter(prefix="/api")
log = logging.getLogger(__name__)
ALL = set(ROLES)
ADMIN_FIN = {"admin", "finance"}
APPROVABLE = {"quotes", "purchase_orders", "expense_claims", "job_requisitions", "contracts", "credit_notes"}
RECURRENCE = {"none": None, "daily": 1, "weekly": 7, "monthly": "month"}


def next_due(due, step, anchor=None):
    if step != "month":
        return due + timedelta(days=step)
    import calendar
    y, mth = (due.year + 1, 1) if due.month == 12 else (due.year, due.month + 1)
    return due.replace(year=y, month=mth, day=min(anchor or due.day, calendar.monthrange(y, mth)[1]))
SSO_PROVIDERS = {"google", "microsoft", "okta", "saml"}
PUBLIC_DOMAINS = {"gmail.com", "googlemail.com", "yahoo.com", "yahoo.co.in", "outlook.com", "hotmail.com", "live.com", "msn.com", "icloud.com", "me.com",
                  "aol.com", "proton.me", "protonmail.com", "rediffmail.com", "zoho.com", "zohomail.in", "gmx.com", "yandex.com", "mail.com"}

ENTITIES.update({
    "library_documents": dict(module="work", prefix="DOC", required=["title", "category", "file_id"], search=["title", "category", "number"],
                              roles=(ALL, {"admin", "hr"}), status="draft", reader_filter={"status": {"$ne": "archived"}, "published.file_id": {"$exists": True}}),
    "cost_centres": dict(module="work", required=["code", "name"], search=["code", "name"], roles=(ALL, ADMIN_FIN), unique=["code", "name"], status="active"),
    "locations": dict(module="work", required=["code", "name"], search=["code", "name", "city"], roles=(ALL, {"admin"}), unique=["code", "name"], status="active"),
    "units": dict(module="work", required=["code", "name"], search=["code", "name"], roles=(ALL, {"admin", "operations"}), unique=["code"], status="active"),
    "tax_codes": dict(module="work", required=["code", "rate"], search=["code", "description"], roles=(ALL, ADMIN_FIN), unique=["code"], status="active"),
    "approval_rules": dict(module="work", required=["name", "entity", "levels"], search=["name", "entity"], roles=({"admin"}, {"admin"}), status="active",
                           status_editable=True),
    "approval_delegations": dict(module="work", required=["delegate_id", "until"], search=["delegate_name", "delegator_name"], roles=(ALL, ALL),
                                 own=ALL - {"admin"}, status="active", status_editable=True),
})


async def _user(uid: str) -> dict:
    u = await db.users.find_one({"user_id": uid, "tenant_id": tenant(), "status": {"$ne": "revoked"}}, {"_id": 0}) if uid else None
    if uid and not u:
        fail(422, "Selected person is not an active user of this organisation")
    return u or {}


async def prepare_work(entity, doc, member, creating):
    if entity == "tasks":
        prev = (await db.tasks.find_one({"id": doc["id"], "tenant_id": tenant()}, {"_id": 0, "assignee_id": 1}) or {}) if doc.get("id") and not creating else {}
        if doc.get("assignee_id") and doc["assignee_id"] != prev.get("assignee_id"):
            u = await _user(doc["assignee_id"])
            doc.update(assignee_name=u.get("name", ""), assignee_email=u.get("email", ""))
        elif creating:
            doc.update(assignee_id=member["user_id"], assignee_name=member.get("name", ""), assignee_email=member.get("email", ""))
        if doc.get("recurrence", "none") not in RECURRENCE:
            fail(422, "Recurrence must be none, daily, weekly or monthly")
        deps = [d for d in doc.get("depends_on") or [] if d]
        if doc.get("id") in deps:
            fail(422, "A task cannot depend on itself")
        if deps and await db.tasks.count_documents({"tenant_id": tenant(), "id": {"$in": deps}}) != len(set(deps)):
            fail(422, "A dependency task was not found")
        if deps and doc.get("id"):
            seen, frontier = set(), list(deps)
            while frontier:
                rows = await db.tasks.find({"tenant_id": tenant(), "id": {"$in": frontier}}, {"_id": 0, "id": 1, "depends_on": 1}).to_list(500)
                seen |= set(frontier)
                nxt = {x for r in rows for x in (r.get("depends_on") or [])}
                if doc["id"] in nxt:
                    fail(422, "These dependencies would create a loop (a task would end up waiting on itself)")
                frontier = list(nxt - seen)
        doc["depends_on"] = deps
        if doc.get("parent_id"):
            doc["parent_title"] = (await get_doc("tasks", doc["parent_id"]))["title"]
        doc["checklist"] = [{"text": str(c.get("text", ""))[:200], "done": bool(c.get("done"))} for c in doc.get("checklist") or [] if c.get("text")]
        doc.setdefault("comments", [])
        if doc.get("status") not in {"todo", "in_progress", "review", "blocked", "done"}:
            fail(422, "Unknown task status")
        if doc["status"] in {"in_progress", "done"} and deps:
            open_deps = await db.tasks.find({"tenant_id": tenant(), "id": {"$in": deps}, "status": {"$ne": "done"}}, {"_id": 0, "title": 1}).to_list(50)
            if open_deps:
                fail(409, "Finish the dependencies first: " + ", ".join(t["title"] for t in open_deps))
    if entity == "approval_rules":
        if doc["entity"] not in APPROVABLE:
            fail(422, "Rules can be set for " + ", ".join(sorted(APPROVABLE)))
        levels = doc["levels"] if isinstance(doc["levels"], list) else [x.strip() for x in str(doc["levels"]).split(",")]
        levels = [x for x in levels if x]
        if not levels or any(x not in ROLES for x in levels):
            fail(422, "Levels must be roles in order, e.g. finance, admin")
        doc["levels"] = levels
        doc["min_amount"] = float(doc.get("min_amount") or 0)
        doc["escalate_after_hours"] = float(doc.get("escalate_after_hours") or 48)
        if doc.get("status") not in {"active", "inactive"}:
            fail(422, "Status must be active or inactive")
    if entity == "approval_delegations":
        if creating:
            doc.update(delegator_id=member["user_id"], delegator_name=member.get("name", ""), delegator_role=member["role"])
        u = await _user(doc["delegate_id"])
        if u["user_id"] == doc["delegator_id"]:
            fail(422, "You cannot delegate to yourself")
        doc["delegate_name"] = u.get("name", "")
        try:
            date.fromisoformat(doc["until"])
        except ValueError:
            fail(422, "Until must be a date")
    if entity == "tax_codes":
        doc["rate"] = float(doc["rate"])
        if not 0 <= doc["rate"] <= 100:
            fail(422, "Rate must be between 0 and 100")
    if entity == "library_documents" and creating:
        doc.update(doc_version=1, versions=[], ack_count=0)


async def acting_roles(member) -> set:
    rows = await db.approval_delegations.find({"tenant_id": tenant(), "delegate_id": member["user_id"], "status": "active", "until": {"$gte": today()}},
                                              {"_id": 0, "delegator_role": 1}).to_list(50)
    return {member["role"], *[r["delegator_role"] for r in rows]}


# ---------- Tasks ----------
async def after_task_done(t, m):
    days = RECURRENCE.get(t.get("recurrence") or "none")
    if not days or t.get("next_task_id"):
        return
    claim = await db.tasks.update_one({"id": t["id"], "tenant_id": tenant(), "next_task_id": None}, {"$set": {"next_task_id": "__pending__"}})
    if not claim.modified_count:
        return
    due = date.fromisoformat(t["due_date"]) if t.get("due_date") else date.today()
    active = t.get("assignee_id") and await db.users.find_one({"user_id": t["assignee_id"], "tenant_id": tenant(), "status": {"$ne": "revoked"}}, {"_id": 1})
    anchor = int(t.get("recurrence_anchor_day") or due.day)
    nd = next_due(due, days, anchor)
    try:
        nxt = await insert("tasks", {k: t.get(k) for k in ("title", "description", "priority", "project_id", "recurrence", "team")}
                           | {"assignee_id": t["assignee_id"] if active else m["user_id"]}
                           | {"due_date": nd.isoformat(), "checklist": [{"text": c["text"], "done": False} for c in t.get("checklist", [])], "recurrence_anchor_day": anchor,
                              "recurs_from": t["id"], "occurrence_key": f"{t['id']}:{nd.isoformat()}"}, m)
    except Exception:
        await db.tasks.update_one({"id": t["id"], "next_task_id": "__pending__"}, {"$set": {"next_task_id": None}})
        raise
    await db.tasks.update_one({"id": t["id"]}, {"$set": {"next_task_id": nxt["id"]}})
    t["next_task_id"] = nxt["id"]


async def _task_status(d, m, to):
    out = await save("tasks", {**d}, m, to, {"status": to, **({"completed_at": now()} if to == "done" else {})})
    if to == "done":
        d2 = {**d, **out}
        await prepare_work("tasks", d2, m, False)
        await after_task_done(out, m)
    return out


async def task_start(d, b, m):
    if d["status"] == "done":
        fail(409, "Task is already done")
    await prepare_work("tasks", {**d, "status": "in_progress"}, m, False)
    return await _task_status(d, m, "in_progress")


async def task_complete(d, b, m):
    if d["status"] == "done":
        fail(409, "Task is already done")
    await prepare_work("tasks", {**d, "status": "done"}, m, False)
    return await _task_status(d, m, "done")


async def task_comment(d, b, m):
    text = (b.get("text") or "").strip()
    if not text:
        fail(422, "Comment cannot be empty")
    c = {"by": m.get("name", ""), "by_id": m["user_id"], "text": text[:2000], "at": now()}
    return await save("tasks", d, m, "comment", {"comments": [*d.get("comments", []), c]})


# ---------- Documents ----------
async def doc_approve(d, b, m):
    if d["status"] != "draft":
        fail(409, "Only draft versions can be approved")
    pub = {"doc_version": d.get("doc_version", 1), "file_id": d["file_id"], "filename": d.get("filename", ""), "approved_by": m.get("name", ""), "approved_at": now()}
    return await save("library_documents", d, m, "approve", {"status": "approved", "approved_by": m.get("name", ""), "approved_at": pub["approved_at"], "published": pub,
                                                             **({"ack_count": 0} if (d.get("published") or {}).get("doc_version") != pub["doc_version"] else {})})


async def doc_new_version(d, b, m):
    if not b.get("file_id") or not await db.files.find_one({"id": b["file_id"], "tenant_id": tenant()}):
        fail(422, "Upload the new version file")
    prev = {k: d.get(k) for k in ("doc_version", "file_id", "filename", "status", "approved_by", "approved_at", "change_note")}
    return await save("library_documents", d, m, "new_version", {
        "versions": [*d.get("versions", []), prev], "doc_version": d.get("doc_version", 1) + 1,
        "file_id": b["file_id"], "filename": b.get("filename", ""), "change_note": b.get("change_note", ""), "status": "draft",
        "approved_by": None, "approved_at": None})  # published version stays visible until this draft is approved


async def doc_archive(d, b, m):
    return await save("library_documents", d, m, "archive", {"status": "archived"})


ACTIONS.update({("tasks", "start"): task_start, ("tasks", "complete"): task_complete, ("tasks", "comment"): task_comment,
                ("library_documents", "approve"): doc_approve, ("library_documents", "new_version"): doc_new_version,
                ("library_documents", "archive"): doc_archive})


@router.post("/documents/{did}/acknowledge")
async def acknowledge(did: str, member: dict = Depends(current_member)):
    d = await get_doc("library_documents", did, {"status": {"$ne": "archived"}, "published.file_id": {"$exists": True}})
    ver = d["published"]["doc_version"]
    key = f"{did}:{ver}:{member['user_id']}"
    try:
        await db.doc_acks.insert_one({"_id": key, "tenant_id": tenant(), "document_id": did, "version": ver, "user_id": member["user_id"],
                                      "name": member.get("name", ""), "at": now()})
    except Exception:
        return {"ok": True, "already": True}
    await db.library_documents.update_one({"id": did}, {"$inc": {"ack_count": 1}})
    await audit(member, "acknowledge", "library_documents", did, f"v{ver}")
    return {"ok": True}


@router.get("/documents/{did}/acknowledgements")
async def acknowledgements(did: str, member: dict = Depends(current_member)):
    d = await get_doc("library_documents", did, {} if member["role"] in {"admin", "hr"} else {"published.file_id": {"$exists": True}, "status": {"$ne": "archived"}})
    ver = (d.get("published") or {}).get("doc_version", 0)
    mine = await db.doc_acks.find_one({"_id": f"{did}:{ver}:{member['user_id']}"}, {"_id": 0})
    rows = await db.doc_acks.find({"tenant_id": tenant(), "document_id": did, "version": ver}, {"_id": 0}).to_list(2000) if member["role"] in {"admin", "hr"} else []
    return {"version": ver, "acknowledged": bool(mine), "items": rows}


# ---------- Inbox ----------
@router.get("/inbox")
async def inbox(member: dict = Depends(current_member)):
    out = await build_inbox(member)
    u = await db.users.find_one({"user_id": member["user_id"]}, {"_id": 0, "digest_opt_out": 1})
    return {**out, "digest": not (u or {}).get("digest_opt_out")}


@router.put("/me/digest")
async def set_digest(body: dict = Body(...), member: dict = Depends(current_member)):
    await db.users.update_one({"user_id": member["user_id"]}, {"$set": {"digest_opt_out": not bool(body.get("enabled"))}})
    return {"digest": bool(body.get("enabled"))}


async def build_inbox(member):
    t, uid, email, role = tenant(), member["user_id"], (member.get("email") or "").lower(), member["role"]
    out, td = [], today()

    def add(kind, title, link, due=None, detail="", urgent=False):
        out.append({"kind": kind, "title": title, "link": link, "due": due, "detail": detail, "overdue": bool(due and due[:10] < td), "urgent": urgent})

    for x in await db.tasks.find({"tenant_id": t, "status": {"$ne": "done"}, "$or": [{"assignee_id": uid}, *([{"escalated": True}] if role == "admin" else [])]},
                                 {"_id": 0}).sort("due_date", 1).to_list(200):
        add("task", x["title"], f"/app/tasks/{x['id']}", x.get("due_date"), x.get("project_name") or x["status"], x.get("escalated", False))
    roles = await acting_roles(member)
    aflt = {"tenant_id": t, "status": "pending", "requested_by": {"$ne": uid}}
    if role != "admin":
        aflt["approver_role"] = {"$in": list(roles)}
    for a in await db.approvals.find(aflt, {"_id": 0}).to_list(200):
        add("approval", a["title"], f"/app/{a['entity']}/{a['record_id']}", (a.get("escalate_at") or "")[:10], f"Level {a.get('level', 0) + 1} · {a['approver_role']}", a.get("escalated", False))
    if email:
        for x in await db.leave_requests.find({"tenant_id": t, "status": "pending", "manager_email": email}, {"_id": 0}).to_list(100):
            add("leave", f"Leave: {x['employee_name']} ({x['days']} d)", f"/app/leave_requests/{x['id']}", x["from_date"], x["leave_type"])
        for x in await db.appraisals.find({"tenant_id": t, "status": "manager_review", "manager_email": email}, {"_id": 0}).to_list(100):
            add("appraisal", f"Appraisal: {x['employee_name']}", f"/app/appraisals/{x['id']}", None, x["cycle"])
    if role in {"admin", "operations"}:
        for x in await db.timesheets.find({"tenant_id": t, "status": "submitted"}, {"_id": 0}).to_list(100):
            add("timesheet", f"Timesheet: {x.get('user_name')} · {x['hours']} h", f"/app/timesheets/{x['id']}", x["date"], x.get("project_name", ""))
    if role in {"admin", "support"}:
        for x in await db.tickets.find({"tenant_id": t, "status": {"$in": ["open", "pending"]}, "$or": [{"assignee_id": uid}, {"assignee_id": {"$in": [None, ""]}}]},
                                       {"_id": 0}).limit(50).to_list(50):
            add("ticket", f"{x['number']} {x['subject']}", f"/app/tickets/{x['id']}", (x.get("resolution_due") or "")[:10],
                x["priority"] + (f" · SLA {x['sla_breach'].replace('_', ' ')} breached" if x.get("sla_breach") else ""), bool(x.get("escalated")))
    for x in await db.library_documents.find({"tenant_id": t, "status": {"$ne": "archived"}, "published.file_id": {"$exists": True}, "requires_ack": True}, {"_id": 0}).to_list(200):
        v = x["published"]["doc_version"]
        if not await db.doc_acks.find_one({"_id": f"{x['id']}:{v}:{uid}"}):
            add("acknowledgement", f"Read & acknowledge: {x['title']}", f"/app/library_documents/{x['id']}", x.get("ack_due"), f"v{v}")
    for x in await db.alerts.find({"tenant_id": t, "user_id": uid, "read": False}, {"_id": 0}).sort("at", -1).to_list(30):
        add("alert", x["title"], x["link"], None, x.get("detail", ""), x["kind"] in {"visitor_arrival", "sla_breach"})
        out[-1]["alert_id"] = x["id"]
    out.sort(key=lambda i: (not i["urgent"], not i["overdue"], i["due"] or "9999"))
    return {"items": out, "counts": {k: sum(1 for i in out if i["kind"] == k) for k in {i["kind"] for i in out}}, "overdue": sum(i["overdue"] for i in out)}


# ---------- Branding & SSO ----------
@router.get("/public/logo/{fid}")
async def public_logo(fid: str):
    org = await db.organizations.find_one({"logo_file_id": fid}, {"_id": 0, "tenant_id": 1})
    f = await db.files.find_one({"id": fid, "tenant_id": (org or {}).get("tenant_id"), "is_deleted": False}, {"_id": 0}) if org else None
    if not f:
        raise HTTPException(404, "Not found")
    data, ctype = await run_in_threadpool(storage.get_object, f["storage_path"])
    return Response(content=data, media_type=f.get("content_type") or ctype, headers={"Cache-Control": "public, max-age=300"})


def _domains(raw) -> list:
    items = raw if isinstance(raw, list) else str(raw or "").split(",")
    out = [d.strip().lower().lstrip("@") for d in items if d.strip()]
    if any(not re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", d) for d in out):
        fail(422, "Enter company email domains like tistl.in")
    return out


def _public_sso(sso: dict) -> dict:
    out = {k: v for k, v in sso.items() if k != "client_secret"}
    out["has_client_secret"] = bool(sso.get("client_secret"))
    out["has_idp_cert"] = bool(sso.get("idp_cert"))
    out.pop("idp_cert", None)
    return out


@router.get("/sso")
async def sso_get(request: Request, member: dict = Depends(require_role("admin"))):
    from billing import app_url
    sso = (await get_org()).get("sso") or {"enabled": False, "provider": "google", "domains": [], "auto_provision": True, "default_role": "member"}
    from sso_saml import sp_urls
    return {**_public_sso(sso), "redirect_uri": f"{app_url(request)}/api/sso/oidc/callback", "saml_sp": sp_urls(app_url(request))}


@router.put("/sso")
async def sso_put(body: dict = Body(...), member: dict = Depends(require_role("admin"))):
    if member["read_only"]:
        raise HTTPException(403, "Your subscription has expired. The workspace is read-only until the plan is renewed.")
    if body.get("provider") not in SSO_PROVIDERS:
        fail(422, "Provider must be google, microsoft, okta or saml")
    if body.get("default_role", "member") not in ROLES or body.get("default_role") == "admin":
        fail(422, "Default role must be a non-admin role")
    domains = _domains(body.get("domains"))
    if set(domains) & PUBLIC_DOMAINS:
        fail(422, "Public email domains like gmail.com cannot be used for company SSO")
    own = (member.get("email") or "").lower().rsplit("@", 1)[-1]
    if not member.get("is_super") and any(d != own and not d.endswith("." + own) for d in domains):
        fail(403, f"You can only claim your own company domain ({own}). Ask the platform administrator to add other domains.")
    if body.get("enabled") and not domains:
        fail(422, "Add at least one company email domain")
    prev = (await get_org()).get("sso") or {}
    secret = (body.get("client_secret") or "").strip() or (prev.get("client_secret") if prev.get("provider") == body["provider"] else "")
    if body["provider"] not in {"microsoft", "okta"}:
        secret = ""
    cert = prev.get("idp_cert") if prev.get("provider") == "saml" else ""
    if body["provider"] == "saml":
        from sso_saml import normalize_cert
        if (body.get("idp_cert") or "").strip():
            try:
                cert = normalize_cert(body["idp_cert"])
            except ValueError:
                fail(422, "Paste a valid, unexpired IdP token-signing certificate (Base64 / PEM)")
        if body.get("enabled") and (not str(body.get("idp_sso_url", "")).strip().startswith("https://") or not (body.get("idp_entity_id") or "").strip() or not cert):
            fail(422, "Enter the IdP sign-on URL (https://…), IdP entity ID and token-signing certificate")
    elif body["provider"] != "google" and body.get("enabled"):
        if not (body.get("issuer_url") or "").strip().startswith("https://") or not (body.get("client_id") or "").strip() or not secret:
            fail(422, "Enter the issuer URL (https://…), client ID and client secret from your identity provider")
    if body["provider"] == "microsoft" and (body.get("issuer_url") or "").strip() and not re.fullmatch(
            r"https://login\.microsoftonline\.com/[0-9a-fA-F-]{36}/v2\.0/?", body["issuer_url"].strip()):
        fail(422, "Use your own tenant's issuer: https://login.microsoftonline.com/<directory (tenant) ID>/v2.0 — 'common' or 'organizations' is not allowed")
    clash = await db.organizations.find_one({"tenant_id": {"$ne": tenant()}, "sso.enabled": True, "sso.domains": {"$in": domains}}, {"_id": 0, "name": 1})
    if clash and domains:
        fail(409, "One of these domains is already claimed by another organisation")
    sso = {"enabled": bool(body.get("enabled")), "provider": body["provider"], "domains": domains, "auto_provision": bool(body.get("auto_provision", True)),
           "default_role": body.get("default_role", "member"), "issuer_url": (body.get("issuer_url") or "").strip(),
           "client_id": (body.get("client_id") or "").strip(), "client_secret": secret if body["provider"] in {"microsoft", "okta"} else "",
           "idp_sso_url": (body.get("idp_sso_url") or "").strip(), "idp_entity_id": (body.get("idp_entity_id") or "").strip(), "idp_cert": cert,
           "status": "live" if body["provider"] == "google" or (body["provider"] == "saml" and cert and str(body.get("idp_sso_url", "")).startswith("https://")
                                                               and (body.get("idp_entity_id") or "").strip()) or (body["provider"] != "saml" and secret) else "setup_pending",
           "updated_at": now()}
    await db.organizations.update_one({"tenant_id": tenant()}, {"$set": {"sso": sso}})
    await audit(member, "configure_sso", "organizations", tenant(), f"{sso['provider']} · {', '.join(domains)} · {'on' if sso['enabled'] else 'off'}")
    return _public_sso(sso)


@router.post("/public/sso/discover")
async def sso_discover(body: dict = Body(...)):
    email = str(body.get("email") or "").strip().lower()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        fail(422, "Enter your work email")
    org = await db.organizations.find_one({"sso.enabled": True, "sso.domains": email.split("@")[1], "status": {"$ne": "suspended"}},
                                          {"_id": 0, "name": 1, "sso": 1, "logo_file_id": 1, "theme_primary": 1})
    if not org:
        return {"found": False}
    return {"found": True, "organization": org["name"], "provider": org["sso"]["provider"], "status": org["sso"].get("status", "live"),
            "logo_file_id": org.get("logo_file_id"), "theme_primary": org.get("theme_primary")}


async def sso_provision(uid: str, verified: set, cu: dict):
    for email in verified:
        org = await db.organizations.find_one({"sso.enabled": True, "sso.auto_provision": True, "sso.provider": "google",
                                               "sso.domains": email.split("@")[1], "status": {"$ne": "suspended"}}, {"_id": 0})
        if not org:
            continue
        if not any(a.get("provider") in {"google", "oauth_google"} and (a.get("email_address") or "").lower() == email for a in cu.get("external_accounts", [])):
            continue
        return org["tenant_id"], org["sso"].get("default_role", "member")
    return None


# ---------- Daily operations (cron) ----------
async def run_daily(run_id: str):
    n = {"approvals": 0, "tasks": 0, "contracts": 0}
    stamp = now()
    for a in await db.approvals.find({"status": "pending", "escalated": False, "escalate_at": {"$lte": stamp}, "approver_role": {"$ne": "admin"}}, {"_id": 0}).to_list(5000):
        set_tenant(a["tenant_id"])
        await db.approvals.update_one({"id": a["id"], "status": "pending"}, {"$set": {"escalated": True, "approver_role": "admin", "escalated_from": a["approver_role"]},
                                                                           "$push": {"steps": {"decision": "escalated", "role": a["approver_role"], "at": stamp}}})
        await audit({"user_id": "system", "name": "System"}, "approval_escalated", a["entity"], a["record_id"], f"{a['approver_role']} → admin")
        n["approvals"] += 1
    for t in await db.tasks.find({"status": {"$ne": "done"}, "escalated": {"$ne": True}, "due_date": {"$lt": today(), "$nin": [None, ""]}}, {"_id": 0}).to_list(5000):
        set_tenant(t["tenant_id"])
        await db.tasks.update_one({"id": t["id"]}, {"$set": {"escalated": True, "escalated_at": stamp}})
        await audit({"user_id": "system", "name": "System"}, "task_escalated", "tasks", t["id"], "overdue")
        n["tasks"] += 1
    from compliance import compliance_daily
    try:
        n["compliance"] = await compliance_daily()
    except Exception as exc:
        log.exception("compliance failed: %s", exc)
    from facilities import facilities_daily
    try:
        n["facilities"] = await facilities_daily()
    except Exception as exc:
        log.exception("facilities daily failed: %s", exc)
    from modules import contract_reminders
    try:
        n["contracts"] = await contract_reminders()
    except Exception as exc:
        log.exception("contract reminders failed: %s", exc)
        n["contracts_error"] = str(exc)
    await db.cron_runs.update_one({"_id": run_id}, {"$set": {"result": n}})
    log.info("daily ops %s: %s", run_id, n)


@router.post("/cron/daily-ops")
async def cron_daily(request: Request, tasks: BackgroundTasks, authorization: str = Header("")):
    # Cron endpoints must ack 2xx immediately; enqueue/background the actual work.
    secret = os.environ.get("WEBHOOK_CRON_SECRET", "")
    token = authorization[7:] if authorization.lower().startswith("bearer ") else ""
    if not secret or not token or not hmac.compare_digest(token, secret):
        raise HTTPException(401, "Unauthorized")
    run_id = request.headers.get("x-webhook-id") or new_id()
    try:
        await db.cron_runs.insert_one({"_id": run_id, "name": "daily-ops", "at": now()})
    except Exception:
        return {"ok": True, "duplicate": True}
    tasks.add_task(run_daily, run_id)
    return {"ok": True}


__all__ = ["datetime", "timezone"]
