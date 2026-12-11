import csv
import io
import logging
import os
import re
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, BackgroundTasks, Body, Depends, Header, HTTPException, Request

from core import audit, current_member, db, get_org, new_id, now, r2, require_role, set_tenant, tenant, today
from logic import ACCOUNT_NAMES, ACTIONS, ENTITIES, approval_rule, fail, get_doc, insert, post_journal, request_approval, save

router = APIRouter(prefix="/api")
log = logging.getLogger(__name__)
FIN = {"admin", "finance"}
ACCOUNT_NAMES.update({"5350": "Bank Charges", "4300": "Interest Income"})

ENTITIES.update({
    "credit_notes": dict(module="finance", prefix="CN", required=["invoice_id", "taxable_amount", "reason"], search=["number", "account_name", "invoice_number"],
                         roles=(FIN | {"sales"}, FIN), status="draft", editable={"draft", "rejected"}),
    "bank_lines": dict(module="finance", required=["date", "amount", "description"], search=["description", "reference", "payment_number"],
                       roles=(FIN, FIN), status="unmatched"),
    "bank_rules": dict(module="finance", required=["name", "contains", "account_code"], search=["name", "contains"], roles=(FIN, FIN), status="active",
                       status_editable=True, unique=["name"]),
    "project_milestones": dict(module="projects", required=["project_id", "name", "amount"], search=["name", "project_name"],
                               roles=({"admin", "operations", "finance", "member"}, {"admin", "operations", "finance"}), status="planned"),
})


async def prepare_lifecycle(entity, doc, member, creating):
    if entity == "credit_notes":
        inv = await get_doc("invoices", doc["invoice_id"])
        if inv["status"] not in {"posted", "partially_paid", "paid"}:
            fail(409, "Credit notes can only be raised against a posted invoice")
        doc["taxable_amount"] = r2(doc["taxable_amount"])
        rate = (inv["tax_total"] / inv["subtotal"]) if inv.get("subtotal") else 0
        doc.update(account_id=inv["account_id"], account_name=inv.get("account_name", ""), invoice_number=inv["number"], project_id=inv.get("project_id"),
                   gst_rate=r2(rate * 100), tax_amount=r2(doc["taxable_amount"] * rate))
        doc["total"] = r2(doc["taxable_amount"] + doc["tax_amount"])
        prior = sum(c["total"] for c in await db.credit_notes.find({"tenant_id": tenant(), "invoice_id": inv["id"], "id": {"$ne": doc.get("id")},
                                                                    "status": {"$nin": ["rejected", "draft"]}}, {"_id": 0, "total": 1}).to_list(200))
        if doc["taxable_amount"] <= 0 or r2(prior + doc["total"]) > inv["total"] + 0.01:
            fail(422, f"Credit cannot exceed the invoice value (₹{inv['total'] - prior:,.2f} left to credit)")
    if entity == "bank_lines":
        doc["amount"] = r2(doc["amount"])
        if not doc["amount"]:
            fail(422, "Amount cannot be zero")
    if entity == "bank_rules":
        doc["contains"] = doc["contains"].strip()
        if len(doc["contains"]) < 3:
            fail(422, "Match text must be at least 3 characters")
        if doc["account_code"] not in ACCOUNT_NAMES or doc["account_code"] == "1010":
            fail(422, "Pick a ledger account other than the bank account")
        if doc.get("direction", "any") not in {"in", "out", "any"}:
            fail(422, "Direction must be in, out or any")
        doc["account_name"] = ACCOUNT_NAMES[doc["account_code"]]
        doc["priority"] = int(doc.get("priority") or 100)
        doc.setdefault("hits", 0)
        if doc.get("status") not in {"active", "inactive"}:
            fail(422, "Status must be active or inactive")
    if entity == "project_milestones":
        p = await get_doc("projects", doc["project_id"])
        doc.update(project_name=p["name"], account_id=p.get("account_id"), acceptance_required=bool(p.get("customer_acceptance_required")))
        doc["amount"] = r2(doc["amount"])
        if doc["amount"] <= 0:
            fail(422, "Milestone amount must be more than zero")


# ---------- 3-way match ----------
async def match_bill(bill: dict) -> dict:
    if not bill.get("purchase_order_id"):
        return {"status": "no_po", "issues": []}
    po = await get_doc("purchase_orders", bill["purchase_order_id"])
    tol = float((await get_org()).get("match_tolerance_pct", 2))
    others = await db.bills.find({"tenant_id": tenant(), "purchase_order_id": po["id"], "id": {"$ne": bill["id"]}, "status": {"$in": ["posted", "partially_paid", "paid"]}},
                                 {"_id": 0, "lines": 1}).to_list(100)
    issues = []
    for bl in bill.get("lines", []):
        pl = next((p for p in po["lines"] if (bl.get("item_id") and p.get("item_id") == bl.get("item_id")) or (not bl.get("item_id") and p.get("description") == bl.get("description"))), None)
        name = bl.get("description") or bl.get("sku") or "line"
        if not pl:
            issues.append(f"{name}: not on {po['number']}")
            continue
        billed = sum(float(x["qty"]) for o in others for x in o["lines"] if x.get("item_id") == pl.get("item_id") and x.get("description") == pl.get("description"))
        from logic import accepted_qty
        received = accepted_qty(pl)
        if float(bl["qty"]) + billed > received + 0.001:
            issues.append(f"{name}: billing {bl['qty']} but only {r2(received - billed)} accepted after inspection and unbilled"
                          + (f" ({pl.get('rejected_qty'):g} rejected)" if pl.get("rejected_qty") else ""))
        if pl.get("rate") and abs(float(bl["rate"]) - float(pl["rate"])) / float(pl["rate"]) * 100 > tol:
            issues.append(f"{name}: rate ₹{bl['rate']} differs from PO ₹{pl['rate']} by more than {tol}%")
    return {"status": "exception" if issues else "matched", "issues": issues, "po_number": po["number"], "checked_at": now()}


async def bill_post_matched(d, b, m):
    from logic import bill_post
    res = await match_bill(d)
    if res["status"] == "exception":
        reason = (b.get("override_reason") or "").strip()
        if not reason:
            await db.bills.update_one({"id": d["id"]}, {"$set": {"match": res}})
            fail(409, "3-way match failed: " + "; ".join(res["issues"]) + ". Fix the bill or post with an override reason.")
        if m["role"] not in FIN:
            fail(403, "Only finance can override a match exception")
        res.update(overridden_by=m.get("name", ""), override_reason=reason)
    await db.bills.update_one({"id": d["id"]}, {"$set": {"match": res}})
    d["match"] = res
    out = await bill_post(d, b, m)
    if res.get("override_reason"):
        await audit(m, "match_override", "bills", d["id"], reason)
    return out


async def bill_check_match(d, b, m):
    res = await match_bill(d)
    return await save("bills", d, m, "match_check", {"match": res})


# ---------- Credit notes ----------
async def cn_submit(d, b, m):
    if d["status"] not in {"draft", "rejected"}:
        fail(409, "Only draft credit notes can be submitted")
    rule = await approval_rule("credit_notes", d["total"])
    if rule or d["total"] > float((await get_org()).get("credit_note_approval_threshold", 50000)):
        d = await save("credit_notes", d, m, "submit", {"status": "pending_approval"})
        await request_approval("credit_notes", d, m, f"Credit note {d['number']} on {d['invoice_number']} · {d['account_name']}", d["total"], d["reason"], "admin", rule)
        return d
    return await save("credit_notes", d, m, "submit", {"status": "approved"})


async def cn_post(d, b, m):
    if d["status"] != "approved":
        fail(409, "Only approved credit notes can be posted")
    claimed = await db.credit_notes.find_one_and_update({"id": d["id"], "status": "approved"}, {"$set": {"status": "posting"}})
    if not claimed:
        fail(409, "Credit note is already being posted")
    inv = await get_doc("invoices", d["invoice_id"])
    rev = "4100" if inv.get("project_id") else "4000"
    try:
        j = await post_journal(today(), f"Credit note {d['number']} against {inv['number']}", [(rev, d["taxable_amount"], 0), ("2100", d["tax_amount"], 0), ("1100", 0, d["total"])],
                               d["number"], "credit_note", m)
    except Exception:
        await db.credit_notes.update_one({"id": d["id"]}, {"$set": {"status": "approved"}})
        raise
    applied = min(d["total"], inv["balance"])
    refund = r2(d["total"] - applied)
    bal = r2(inv["balance"] - applied)
    await db.invoices.update_one({"id": inv["id"]}, {"$set": {"balance": bal, "credited": r2(inv.get("credited", 0) + d["total"]),
                                                             **({"status": "paid"} if bal <= 0.001 else {})}, "$inc": {"version": 1}})
    await audit(m, "credit", "invoices", inv["id"], f"{d['number']} ₹{d['total']}")
    return await save("credit_notes", {**d, "status": "posting"}, m, "post", {"status": "posted", "journal_id": j["id"], "applied_to_invoice": applied,
                                                                             "refund_due": refund, "posted_at": now()})


# ---------- Bank reconciliation ----------
def _parse_amount(row):
    if row.get("amount") not in (None, ""):
        return float(str(row["amount"]).replace(",", ""))
    cr = float(str(row.get("credit") or 0).replace(",", "") or 0)
    dr = float(str(row.get("debit") or 0).replace(",", "") or 0)
    return cr - dr


@router.post("/bank/import")
async def bank_import(body: dict = Body(...), member: dict = Depends(require_role("admin", "finance"))):
    if member["read_only"]:
        raise HTTPException(403, "Your subscription has expired. The workspace is read-only until the plan is renewed.")
    text = str(body.get("csv") or "")
    if not text.strip() or len(text) > 2_000_000:
        fail(422, "Paste or upload a CSV statement (max 2 MB)")
    rows = list(csv.DictReader(io.StringIO(text.strip())))
    if not rows or "date" not in {k.strip().lower() for k in rows[0]}:
        fail(422, "CSV needs a header row with date, description and amount (or debit/credit) columns")
    made, skipped = 0, 0
    for raw in rows[:2000]:
        row = {k.strip().lower(): (v or "").strip() for k, v in raw.items() if k}
        try:
            amt, d = r2(_parse_amount(row)), date.fromisoformat(row["date"][:10]).isoformat()
        except (ValueError, KeyError):
            skipped += 1
            continue
        key = f"{tenant()}:{d}:{amt}:{row.get('reference', '')}:{row.get('description', '')[:60]}"
        if not amt or await db.bank_lines.find_one({"tenant_id": tenant(), "dedupe_key": key}):
            skipped += 1
            continue
        await insert("bank_lines", {"date": d, "amount": amt, "description": row.get("description") or row.get("narration") or "", "reference": row.get("reference", ""),
                                    "dedupe_key": key}, member)
        made += 1
    await audit(member, "bank_import", "bank_lines", "", f"{made} lines, {skipped} skipped")
    return {"imported": made, "skipped": skipped, **(await auto_match(member))}


async def _candidates(line):
    lo, hi = (date.fromisoformat(line["date"]) - timedelta(days=5)).isoformat(), (date.fromisoformat(line["date"]) + timedelta(days=5)).isoformat()
    return await db.payments.find({"tenant_id": tenant(), "direction": "in" if line["amount"] > 0 else "out", "amount": abs(line["amount"]),
                                   "reconciled": {"$ne": True}, "date": {"$gte": lo, "$lte": hi}}, {"_id": 0}).to_list(10)


async def _match(line, pay, member, how):
    ok = await db.payments.update_one({"id": pay["id"], "reconciled": {"$ne": True}}, {"$set": {"reconciled": True, "bank_line_id": line["id"]}})
    if not ok.modified_count:
        return False
    await db.bank_lines.update_one({"id": line["id"], "status": "unmatched"}, {"$set": {"status": "matched", "payment_id": pay["id"], "payment_number": pay["number"],
                                                                                    "party_name": pay.get("party_name"), "match_type": how, "matched_at": now()}})
    await audit(member, "reconcile", "bank_lines", line["id"], f"{pay['number']} ({how})")
    return True


@router.post("/bank/auto-match")
async def auto_match_route(member: dict = Depends(require_role("admin", "finance"))):
    if member["read_only"]:
        raise HTTPException(403, "Your subscription has expired. The workspace is read-only until the plan is renewed.")
    return await auto_match(member)


async def auto_match(member):
    n, ruled = 0, 0
    rules = await db.bank_rules.find({"tenant_id": tenant(), "status": "active"}, {"_id": 0}).sort([("priority", 1), ("created_at", 1)]).to_list(200)
    for line in await db.bank_lines.find({"tenant_id": tenant(), "status": "unmatched"}, {"_id": 0}).to_list(5000):
        c = await _candidates(line)
        if len(c) == 1 and await _match(line, c[0], member, "auto"):
            n += 1
            continue
        if c:
            continue
        text = f"{line.get('description', '')} {line.get('reference', '')}".lower()
        rule = next((r for r in rules if r["contains"].lower() in text and (r.get("direction", "any") == "any" or (r["direction"] == "in") == (line["amount"] > 0))), None)
        try:
            booked = bool(rule) and await _book(line, rule["account_code"], f"rule: {rule['name']}", member, rule_id=rule["id"])
        except HTTPException as exc:
            log.info("rule %s skipped line %s: %s", rule["name"], line["id"], exc.detail)
            continue
        if booked:
            await db.bank_rules.update_one({"id": rule["id"]}, {"$inc": {"hits": 1}, "$set": {"last_hit": now()}})
            ruled += 1
    return {"auto_matched": n, "rule_booked": ruled}


async def _book(line, acct, how, member, rule_id=None) -> bool:
    claimed = await db.bank_lines.find_one_and_update({"id": line["id"], "status": "unmatched"}, {"$set": {"status": "booking"}})
    if not claimed:
        return False
    a = abs(line["amount"])
    lines = [(acct, a, 0), ("1010", 0, a)] if line["amount"] < 0 else [("1010", a, 0), (acct, 0, a)]
    try:
        j = await post_journal(line["date"], f"Bank {how}: {line['description']}"[:200], lines, line.get("reference", ""), "bank", member)
    except Exception:
        await db.bank_lines.update_one({"id": line["id"]}, {"$set": {"status": "unmatched"}})
        raise
    await db.bank_lines.update_one({"id": line["id"]}, {"$set": {"status": "matched", "match_type": how, "journal_id": j["id"], "rule_id": rule_id,
                                                                 "account_code": acct, "matched_at": now()}})
    await audit(member, "bank_book", "bank_lines", line["id"], f"{how} → {acct}")
    return True


@router.get("/bank/lines/{lid}/suggestions")
async def suggestions(lid: str, member: dict = Depends(require_role("admin", "finance"))):
    return await _candidates(await get_doc("bank_lines", lid))


@router.post("/bank/lines/{lid}/match")
async def manual_match(lid: str, body: dict = Body(...), member: dict = Depends(require_role("admin", "finance"))):
    if member["read_only"]:
        raise HTTPException(403, "Your subscription has expired. The workspace is read-only until the plan is renewed.")
    line = await get_doc("bank_lines", lid, {"status": "unmatched"})
    pay = await db.payments.find_one({"tenant_id": tenant(), "id": body.get("payment_id")}, {"_id": 0})
    if not pay or abs(pay["amount"]) != abs(line["amount"]) or (pay["direction"] == "in") != (line["amount"] > 0):
        fail(422, "Payment amount and direction must equal the bank line")
    if not await _match(line, pay, member, "manual"):
        fail(409, "Payment is already reconciled")
    return await get_doc("bank_lines", lid)


@router.post("/bank/lines/{lid}/book")
async def book_line(lid: str, body: dict = Body(...), member: dict = Depends(require_role("admin", "finance"))):
    if member["read_only"]:
        raise HTTPException(403, "Your subscription has expired. The workspace is read-only until the plan is renewed.")
    line = await get_doc("bank_lines", lid, {"status": "unmatched"})
    acct = body.get("account_code") or {"bank_charges": "5350", "interest": "4300"}.get(body.get("kind"))
    if acct not in ACCOUNT_NAMES or acct == "1010":
        fail(422, "Pick a ledger account other than the bank account")
    if body.get("kind") and (body["kind"] == "bank_charges") != (line["amount"] < 0):
        fail(422, "Book outflows as bank charges and inflows as interest")
    if not await _book(line, acct, body.get("kind", "manual").replace("_", " "), member):
        fail(409, "Line already handled")
    key = desc_key(line.get("description", ""))
    sugg = next((x for x in await rule_suggestions_list() if x["key"] == key and x["account_code"] == acct), None)
    return {**await get_doc("bank_lines", lid), "rule_suggestion": sugg}


SUGGEST_AFTER = 3
_STOP = {"neft", "imps", "rtgs", "upi", "ach", "nach", "ecs", "txn", "ref", "the", "and", "for", "from", "payment", "transfer", "trf", "inb", "ibk", "mmt",
         "jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "sept", "oct", "nov", "dec", "january", "february", "march", "april", "june", "july",
         "august", "september", "october", "november", "december", "bank", "ltd", "pvt", "via", "chq", "cheque", "debit", "credit"}


def desc_key(text: str) -> str:
    return " ".join([w for w in re.findall(r"[a-z]{3,}", (text or "").lower()) if w not in _STOP][:2])


async def rule_suggestions_list():
    org = await get_org()
    dismissed = set(org.get("bank_rule_dismissed") or [])
    rules = await db.bank_rules.find({"tenant_id": tenant()}, {"_id": 0, "contains": 1, "account_code": 1}).to_list(500)
    groups = {}
    for ln in await db.bank_lines.find({"tenant_id": tenant(), "status": "matched", "account_code": {"$nin": [None, ""]}, "rule_id": {"$in": [None, ""]},
                                        "match_type": {"$nin": ["auto", "manual payment"]}}, {"_id": 0, "description": 1, "amount": 1, "account_code": 1, "date": 1}).to_list(5000):
        key = desc_key(ln.get("description"))
        if not key:
            continue
        g = groups.setdefault((key, ln["account_code"], "out" if ln["amount"] < 0 else "in"), [])
        g.append(ln)
    out = []
    for (key, acct, direction), lines in groups.items():
        if len(lines) < SUGGEST_AFTER or f"{key}|{acct}|{direction}" in dismissed:
            continue
        texts = [(ln.get("description") or "").lower() for ln in lines]
        contains = key if all(key in t for t in texts) else key.split()[0]
        if not all(contains in t for t in texts) or any(r["contains"].lower() in t for r in rules for t in texts[:1]):
            continue
        waiting = await db.bank_lines.count_documents({"tenant_id": tenant(), "status": "unmatched", "description": {"$regex": re.escape(contains), "$options": "i"},
                                                       "amount": {"$lt": 0} if direction == "out" else {"$gt": 0}})
        out.append({"key": key, "contains": contains.upper(), "account_code": acct, "account_name": ACCOUNT_NAMES.get(acct, ""), "direction": direction,
                    "times": len(lines), "examples": [ln["description"] for ln in lines[:3]], "waiting": waiting,
                    "name": f"{contains.upper()} → {ACCOUNT_NAMES.get(acct, acct)}"})
    return sorted(out, key=lambda x: -x["times"])


@router.get("/bank/rule-suggestions")
async def rule_suggestions(member: dict = Depends(require_role("admin", "finance"))):
    return {"items": await rule_suggestions_list(), "threshold": SUGGEST_AFTER}


@router.post("/bank/rule-suggestions/dismiss")
async def dismiss_suggestion(body: dict = Body(...), member: dict = Depends(require_role("admin", "finance"))):
    if member["read_only"]:
        raise HTTPException(403, "Your subscription has expired. The workspace is read-only until the plan is renewed.")
    tag = f"{body.get('key', '')}|{body.get('account_code', '')}|{body.get('direction', '')}"
    if not any(f"{x['key']}|{x['account_code']}|{x['direction']}" == tag for x in await rule_suggestions_list()):
        fail(404, "Suggestion not found")
    await db.organizations.update_one({"tenant_id": tenant()}, [{"$set": {"bank_rule_dismissed": {"$setUnion": [{"$ifNull": ["$bank_rule_dismissed", []]}, [tag]]}}}])
    await audit(member, "rule_suggestion_dismissed", "bank_rules", tenant(), tag)
    return {"ok": True}


@router.get("/bank/accounts")
async def bank_accounts(member: dict = Depends(require_role("admin", "finance"))):
    return [{"code": k, "name": v} for k, v in sorted(ACCOUNT_NAMES.items()) if k != "1010"]


@router.get("/bank/summary")
async def bank_summary(member: dict = Depends(require_role("admin", "finance"))):
    t = tenant()
    stmt = await db.bank_lines.aggregate([{"$match": {"tenant_id": t}}, {"$group": {"_id": "$status", "n": {"$sum": 1}, "amt": {"$sum": "$amount"}}}]).to_list(10)
    book = await db.journals.aggregate([{"$match": {"tenant_id": t, "status": "posted"}}, {"$unwind": "$lines"}, {"$match": {"lines.account_code": "1010"}},
                                        {"$group": {"_id": None, "bal": {"$sum": {"$subtract": ["$lines.debit", "$lines.credit"]}}}}]).to_list(1)
    unrec = await db.payments.count_documents({"tenant_id": t, "reconciled": {"$ne": True}})
    by = {s["_id"]: s for s in stmt}
    return {"book_balance": r2(book[0]["bal"] if book else 0), "statement_net": r2(sum(s["amt"] for s in stmt)),
            "unmatched_lines": by.get("unmatched", {}).get("n", 0), "unmatched_amount": r2(by.get("unmatched", {}).get("amt", 0)),
            "matched_lines": by.get("matched", {}).get("n", 0), "unreconciled_payments": unrec}


# ---------- Project billing ----------
async def ms_complete(d, b, m):
    if d["status"] not in {"planned", "rework"}:
        fail(409, "Milestone already completed")
    return await save("project_milestones", d, m, "complete", {"status": "completed", "completed_on": today()})


async def ms_invoice(d, b, m):
    p = await get_doc("projects", d["project_id"])
    if p.get("customer_acceptance_required") and d["status"] != "accepted":
        fail(409, "The customer must accept this milestone before it is invoiced")
    if d["status"] not in {"completed", "accepted"}:
        fail(409, "Complete the milestone before invoicing")
    if not d.get("account_id"):
        fail(422, "Project has no client account")
    claimed = await db.project_milestones.find_one_and_update({"id": d["id"], "status": d["status"]}, {"$set": {"status": "invoicing"}})
    if not claimed:
        fail(409, "Milestone already invoiced")
    try:
        inv = await insert("invoices", {"account_id": d["account_id"], "project_id": d["project_id"], "reference": d["project_name"],
                                        "lines": [{"description": f"Milestone: {d['name']}", "hsn": "998314", "qty": 1, "rate": d["amount"], "gst_rate": 18}],
                                        "due_date": (date.today() + timedelta(days=30)).isoformat()}, m)
    except Exception:
        await db.project_milestones.update_one({"id": d["id"]}, {"$set": {"status": d["status"]}})
        raise
    return await save("project_milestones", {**d, "status": "invoicing"}, m, "invoice", {"status": "invoiced", "invoice_id": inv["id"], "invoice_number": inv["number"]})


@router.get("/projects/{pid}/financials")
async def project_financials(pid: str, member: dict = Depends(current_member)):
    from logic import can_read
    if not can_read("projects", member):
        raise HTTPException(403, "Not allowed")
    p = await get_doc("projects", pid)
    t = tenant()
    invs = await db.invoices.find({"tenant_id": t, "project_id": pid, "status": {"$ne": "draft"}}, {"_id": 0, "subtotal": 1, "balance": 1, "total": 1}).to_list(500)
    cns = await db.credit_notes.find({"tenant_id": t, "project_id": pid, "status": "posted"}, {"_id": 0, "taxable_amount": 1}).to_list(200)
    ts = await db.timesheets.find({"tenant_id": t, "project_id": pid, "status": {"$in": ["approved", "billed"]}}, {"_id": 0, "hours": 1, "status": 1, "billable": 1}).to_list(5000)
    exp = await db.expense_claims.find({"tenant_id": t, "project_id": pid, "status": "reimbursed"}, {"_id": 0, "amount": 1}).to_list(500)
    ms = await db.project_milestones.find({"tenant_id": t, "project_id": pid}, {"_id": 0}).to_list(200)
    cost_rate = float((await get_org()).get("internal_cost_rate", 1200))
    revenue = r2(sum(i["subtotal"] for i in invs) - sum(c["taxable_amount"] for c in cns))
    labour = r2(sum(x["hours"] for x in ts) * cost_rate)
    expenses = r2(sum(e["amount"] for e in exp))
    unbilled = r2(sum(x["hours"] for x in ts if x["status"] == "approved" and x.get("billable")))
    return {"budget": r2(p.get("budget", 0)), "revenue": revenue, "outstanding": r2(sum(i["balance"] for i in invs)), "labour_cost": labour, "expenses": expenses,
            "margin": r2(revenue - labour - expenses), "margin_pct": r2((revenue - labour - expenses) / revenue * 100) if revenue else 0,
            "unbilled_hours": unbilled, "milestones_pending": r2(sum(x["amount"] for x in ms if x["status"] in {"planned", "completed", "awaiting_acceptance", "accepted", "rework"})), "cost_rate": cost_rate}


# ---------- SLA escalation ----------
async def run_sla(run_id: str):
    stamp, n = now(), 0
    for tk in await db.tickets.find({"status": "open", "sla_paused": {"$ne": True}, "$or": [
            {"sla_level": {"$in": [None, 0]}, "first_response_at": None, "first_response_due": {"$lt": stamp}},
            {"sla_level": {"$in": [None, 0, 1]}, "resolution_due": {"$lt": stamp}}]}, {"_id": 0}).to_list(5000):
        set_tenant(tk["tenant_id"])
        level = 2 if tk.get("resolution_due") and tk["resolution_due"] < stamp else 1
        bump = {"low": "medium", "medium": "high", "high": "urgent"}.get(tk["priority"], tk["priority"]) if level == 2 else tk["priority"]
        res = await db.tickets.update_one({"id": tk["id"], "sla_level": tk.get("sla_level")}, {"$set": {
            "sla_level": level, "escalated": True, "escalated_at": stamp, "priority": bump,
            "sla_breach": "resolution" if level == 2 else "first_response"}, "$inc": {"version": 1}})
        if res.modified_count:
            await audit({"user_id": "system", "name": "SLA monitor"}, "sla_escalated", "tickets", tk["id"],
                        f"level {level}: {'resolution' if level == 2 else 'first response'} overdue; priority {tk['priority']} → {bump}")
            n += 1
            from release_b import escalated
            await escalated(tk, level)
    await db.cron_runs.update_one({"_id": run_id}, {"$set": {"result": {"escalated": n}}})


@router.post("/cron/sla-escalation")
async def cron_sla(request: Request, tasks: BackgroundTasks, authorization: str = Header("")):
    # Cron endpoints must ack 2xx immediately; enqueue/background the actual work.
    import hmac
    secret = os.environ.get("WEBHOOK_CRON_SECRET", "")
    token = authorization[7:] if authorization.lower().startswith("bearer ") else ""
    if not secret or not token or not hmac.compare_digest(token, secret):
        raise HTTPException(401, "Unauthorized")
    run_id = request.headers.get("x-webhook-id") or new_id()
    try:
        await db.cron_runs.insert_one({"_id": run_id, "name": "sla-escalation", "at": now()})
    except Exception:
        return {"ok": True, "duplicate": True}
    tasks.add_task(run_sla, run_id)
    return {"ok": True}


async def rule_toggle(d, b, m):
    return await save("bank_rules", d, m, "toggle", {"status": "inactive" if d["status"] == "active" else "active"})


ACTIONS.update({("bank_rules", "toggle"): rule_toggle, ("bills", "post"): bill_post_matched, ("bills", "post_override"): bill_post_matched, ("bills", "check_match"): bill_check_match,
                ("credit_notes", "submit"): cn_submit, ("credit_notes", "post"): cn_post,
                ("project_milestones", "complete"): ms_complete, ("project_milestones", "invoice"): ms_invoice})

__all__ = ["datetime", "timezone"]
