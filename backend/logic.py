from datetime import datetime, timedelta, timezone

from fastapi import HTTPException

from core import ENV, tenant, audit, db, get_org, new_id, next_number, now, r2, today

DOC_ENTITIES = {"quotes", "invoices", "bills", "purchase_orders", "sales_orders"}
LINE_KEYS = ("item_id", "sku", "description", "hsn", "qty", "rate", "discount_pct", "gst_rate", "received_qty", "billed_qty")

ENTITIES = {
    "leads": dict(module="crm", prefix="LD", required=["name", "source"], search=["name", "email", "company", "number"], status="new"),
    "accounts": dict(module="crm", prefix="AC", required=["name"], search=["name", "gstin", "city", "number"], read={"finance", "support"}, status="active"),
    "contacts": dict(module="crm", required=["name", "account_id"], search=["name", "email", "phone"], read={"support"}, status="active"),
    "deals": dict(module="crm", prefix="DL", required=["name", "account_id", "amount"], search=["name", "number", "account_name"], status="open"),
    "activities": dict(module="crm", required=["subject", "due_at"], search=["subject"], status="open"),
    "quotes": dict(module="crm", prefix="QT", required=["account_id"], search=["number", "account_name"], read={"finance"}, status="draft",
                   editable={"draft", "rejected"}),
    "items": dict(module="inventory", prefix="SKU", required=["sku", "name"], search=["sku", "name", "hsn"], read={"sales", "member", "support"}, status="active"),
    "warehouses": dict(module="inventory", required=["name", "code"], search=["name", "code", "city"], read={"sales"}, status="active"),
    "vendors": dict(module="inventory", required=["name"], search=["name", "gstin"], status="active"),
    "sales_orders": dict(module="inventory", prefix="SO", required=["account_id"], search=["number", "account_name"], read={"sales"}, status="confirmed",
                         editable={"confirmed"}),
    "purchase_orders": dict(module="inventory", prefix="PO", required=["vendor_id"], search=["number", "vendor_name"], status="draft",
                            editable={"draft", "rejected"}),
    "stock_movements": dict(module="inventory", search=["sku", "reference", "type"], readonly=True),
    "invoices": dict(module="finance", prefix="INV", required=["account_id"], search=["number", "account_name"], read={"sales"}, status="draft",
                     editable={"draft"}),
    "bills": dict(module="finance", prefix="BILL", required=["vendor_id"], search=["number", "vendor_name", "vendor_ref"], status="draft",
                  editable={"draft"}),
    "payments": dict(module="finance", prefix="RCPT", search=["number", "party_name", "reference"], readonly=True),
    "ledger_accounts": dict(module="finance", required=["code", "name", "type"], search=["code", "name"], status="active"),
    "journals": dict(module="finance", prefix="JV", required=["date", "memo"], search=["number", "memo", "reference"], status="draft",
                     editable={"draft"}),
    "projects": dict(module="projects", prefix="PRJ", required=["name"], search=["name", "number", "account_name"], write={"admin", "operations"}, status="active"),
    "tasks": dict(module="work", prefix="TSK", required=["title"], search=["title", "assignee_name", "project_name", "number"], status="todo",
                  status_editable=True),
    "timesheets": dict(module="projects", required=["project_id", "date", "hours"], search=["user_name", "notes"], write={"admin", "operations", "member"},
                       own={"member"}, status="draft", editable={"draft", "rejected"}),
    "tickets": dict(module="support", prefix="TKT", required=["subject", "priority"], search=["subject", "number", "account_name"], read={"member"},
                    write={"admin", "support", "member"}, own={"member"}, status="open"),
    "kb_articles": dict(module="support", required=["title", "body"], search=["title", "category"], read={"member", "sales"}, status="published"),
}
FILTERS = {"account_id", "project_id", "deal_id", "invoice_id", "item_id", "warehouse_id", "vendor_id", "stage", "type", "priority",
           "category", "user_id", "source", "direction", "billable", "assignee_id", "employee_id", "department_id", "run_id", "leave_type", "doc_type", "month", "cycle", "manager_id", "bill_id", "sales_order_id", "quote_id",
           "parent_id", "requisition_id", "candidate_id", "kind", "entity", "custodian_id", "party_type", "recurrence", "team", "interviewer_id"}
PROTECTED = {"id", "_id", "tenant_id", "number", "status", "version", "created_at", "created_by", "updated_at", "subtotal", "tax_total",
             "total", "cgst", "sgst", "igst", "amount_paid", "balance", "journal_id", "thread", "user_id", "user_name",
             "employee_user_id", "employee_email", "employee_name", "policy_breach", "policy_limit", "advance_balance", "paid_amount", "advance_adjusted",
             "book_value", "movements", "custodian_id", "custodian_name", "custodian_email", "doc_version", "versions", "ack_count", "approved_by",
             "approved_at", "renewals", "comments", "escalated", "next_task_id", "delegator_id", "delegator_name", "delegator_role", "filled",
             "renewal_task_id", "settled_at", "match", "credited", "refund_due", "applied_to_invoice", "sla_level", "sla_breach", "match_type",
             "reconciled", "digest_sent", "fraud_flags", "duplicate_of", "receipt_hash", "duplicate_explanation", "hits", "scan_confidence", "sale_value", "gain_loss", "employee_number", "offer_ctc", "joining_date", "rating", "feedback"}
STAGES = {"qualification": 20, "needs_analysis": 40, "proposal": 60, "negotiation": 80}
SLA_HOURS = {"urgent": (1, 4), "high": (2, 8), "medium": (4, 24), "low": (8, 48)}
ACCOUNT_NAMES = {"1000": "Cash in Hand", "3000": "Owner's Capital", "5000": "Cost of Goods Sold", "5200": "Salaries & Wages",
                 "5300": "Rent & Utilities", "1010": "HDFC Bank Current A/c", "1100": "Accounts Receivable", "1200": "Inventory", "1300": "GST Input Credit",
                 "2000": "Accounts Payable", "2100": "GST Output Payable", "4000": "Sales Revenue", "4100": "Service Revenue",
                 "5100": "Purchases & Expenses"}


def roles_for(entity: str):
    e = ENTITIES[entity]
    if "roles" in e:
        return set(e["roles"][0]) | set(e["roles"][1]), set(e["roles"][1])
    from core import MODULE_ACCESS
    write = set(e.get("write") or MODULE_ACCESS[e["module"]])
    return write | MODULE_ACCESS[e["module"]] | set(e.get("read", set())), write


def fail(code: int, msg: str):
    raise HTTPException(status_code=code, detail=msg)


def compute_doc(doc: dict, org_state: str):
    intra = (doc.get("place_of_supply") or org_state) == org_state
    lines, sub, cg, sg, ig = [], 0.0, 0.0, 0.0, 0.0
    for raw in doc.get("lines") or []:
        l = {k: raw.get(k) for k in LINE_KEYS if k in raw}
        qty, rate = float(l.get("qty") or 0), float(l.get("rate") or 0)
        disc, g = float(l.get("discount_pct") or 0), float(l.get("gst_rate") or 0)
        if qty <= 0 or rate < 0 or not 0 <= disc <= 100 or g not in (0, 5, 12, 18, 28):
            fail(422, "Each line needs qty > 0, rate >= 0, discount 0-100% and GST of 0/5/12/18/28%")
        taxable = r2(qty * rate * (1 - disc / 100))
        tax = r2(taxable * g / 100)
        c = r2(tax / 2) if intra else 0
        s = r2(tax - c) if intra else 0
        i = 0 if intra else tax
        l.update(qty=qty, rate=rate, discount_pct=disc, gst_rate=g, taxable=taxable, cgst=c, sgst=s, igst=i, tax=tax, amount=r2(taxable + tax))
        lines.append(l)
        sub, cg, sg, ig = sub + taxable, cg + c, sg + s, ig + i
    tax_total = r2(cg + sg + ig)
    doc.update(lines=lines, subtotal=r2(sub), cgst=r2(cg), sgst=r2(sg), igst=r2(ig), tax_total=tax_total, total=r2(sub + tax_total),
               supply_type="intra" if intra else "inter", place_of_supply=doc.get("place_of_supply") or org_state)
    doc.setdefault("amount_paid", 0)
    doc["balance"] = r2(doc["total"] - doc["amount_paid"])


async def _name_of(coll: str, rid):
    if not rid:
        return ""
    d = await db[coll].find_one({"id": rid, "tenant_id": tenant()}, {"_id": 0, "name": 1})
    if not d:
        fail(422, f"Linked {coll[:-1]} not found")
    return d["name"]


async def prepare(entity: str, doc: dict, member: dict, creating: bool):
    org = await get_org()
    if "account_id" in doc and entity != "ledger_accounts":
        doc["account_name"] = await _name_of("accounts", doc.get("account_id"))
    if "vendor_id" in doc:
        doc["vendor_name"] = await _name_of("vendors", doc.get("vendor_id"))
    if "project_id" in doc and entity in {"tasks", "timesheets"}:
        doc["project_name"] = await _name_of("projects", doc.get("project_id"))
    if entity in DOC_ENTITIES:
        compute_doc(doc, org.get("state", "Karnataka"))
        doc.setdefault("date", today())
    if entity == "deals":
        stage = doc.setdefault("stage", "qualification")
        if stage not in STAGES and stage not in {"closed_won", "closed_lost"}:
            fail(422, "Unknown stage")
        if stage in STAGES:
            doc["probability"] = int(doc.get("probability") or STAGES[stage]) if creating else STAGES[stage]
        doc["amount"] = r2(doc.get("amount"))
    if entity == "leads" and creating:
        doc.setdefault("score", 10)
        doc["consent"] = bool(doc.get("consent"))
        if doc.get("email"):
            dup = await db.leads.find_one({"tenant_id": tenant(), "email": doc["email"].lower()}, {"_id": 0, "number": 1})
            doc["email"] = doc["email"].lower()
            doc["duplicate_of"] = dup["number"] if dup else None
        if not doc.get("owner_id"):
            doc["owner_id"], doc["owner_name"] = await _round_robin()
    if entity == "tickets" and creating:
        if doc["priority"] not in SLA_HOURS:
            fail(422, "Priority must be urgent, high, medium or low")
        from release_b import ticket_dues
        doc.update(thread=[], first_response_at=None)
        doc.update(await ticket_dues(doc, datetime.now(timezone.utc)))
        doc.setdefault("queue", "General")
    if entity == "projects":
        doc["customer_acceptance_required"] = bool(doc.get("customer_acceptance_required"))
    if entity == "projects" and creating and not doc.get("manager_name"):
        doc["manager_name"] = member.get("name", "")
    if entity == "timesheets":
        h = float(doc.get("hours") or 0)
        if not 0 < h <= 24:
            fail(422, "Hours must be between 0 and 24")
        doc["hours"], doc["billable"] = h, bool(doc.get("billable", True))
        doc.setdefault("rate", 0)
        uid = doc.get("user_id") or member["user_id"]
        rows = await db.timesheets.find({"tenant_id": tenant(), "user_id": uid, "date": doc["date"], "id": {"$ne": doc.get("id")}},
                                        {"_id": 0, "hours": 1}).to_list(100)
        doc["overlap_flag"] = sum(x["hours"] for x in rows) + h > 12
    if entity == "journals":
        if any(not l.get("account_code") for l in doc.get("lines") or []):
            fail(422, "Every journal line needs an account")
        doc["lines"] = [{"account_code": str(l["account_code"]), "account_name": l.get("account_name") or ACCOUNT_NAMES.get(str(l["account_code"]), ""),
                         "debit": r2(l.get("debit")), "credit": r2(l.get("credit"))} for l in doc.get("lines") or []]
        doc["total_debit"] = r2(sum(l["debit"] for l in doc["lines"]))
        doc["total_credit"] = r2(sum(l["credit"] for l in doc["lines"]))
    for f in ENTITIES[entity].get("unique", []):
        if doc.get(f) and await db[entity].find_one({"tenant_id": tenant(), f: {"$regex": f"^{_re(str(doc[f]).strip())}$", "$options": "i"}, "id": {"$ne": doc.get("id")}}):
            fail(409, f"Another record already uses this {f.replace('_', ' ')}")
    if ENTITIES[entity]["module"] == "hr":
        from hr import prepare_hr
        await prepare_hr(entity, doc, member, creating)
    from workspace import prepare_work
    await prepare_work(entity, doc, member, creating)
    from modules import prepare_modules
    await prepare_modules(entity, doc, member, creating)
    from lifecycle import prepare_lifecycle
    await prepare_lifecycle(entity, doc, member, creating)
    from field_service import prepare_field
    await prepare_field(entity, doc, member, creating)
    from vendor_onboarding import prepare_vendor
    await prepare_vendor(entity, doc, member, creating)
    from facilities import prepare_facilities
    await prepare_facilities(entity, doc, member, creating)
    from logistics import prepare_logistics
    await prepare_logistics(entity, doc, member, creating)
    if entity == "employee_exits":
        from release_b import prepare_exit
        await prepare_exit(doc, member, creating)
    if entity == "project_changes":
        from release_b import prepare_change
        await prepare_change(doc, member, creating)


async def _round_robin():
    reps = await db.users.find({"tenant_id": tenant(), "role": "sales", "status": {"$ne": "revoked"}, "env": {"$in": [ENV, None]}},
                               {"_id": 0, "user_id": 1, "name": 1}).to_list(100)
    if not reps:
        return "queue", "Fallback Queue"
    counts = []
    for r in reps:
        counts.append((await db.leads.count_documents({"tenant_id": tenant(), "owner_id": r["user_id"], "status": {"$in": ["new", "qualified"]}}), r))
    best = min(counts, key=lambda x: x[0])[1]
    return best["user_id"], best["name"]


def stamp(doc: dict, member: dict):
    doc["updated_at"] = now()
    doc["updated_by"] = member["user_id"]


async def insert(entity: str, data: dict, member: dict, status: str = None) -> dict:
    e = ENTITIES[entity]
    doc = {k: v for k, v in data.items() if k not in PROTECTED}
    if entity == "timesheets" and data.get("user_id") and member["role"] in {"admin", "operations"}:
        doc["user_id"], doc["user_name"] = data["user_id"], data.get("user_name", "")
    if entity == "timesheets" and member["role"] == "member":
        doc.pop("rate", None)
    for f in e.get("required", []):
        if doc.get(f) in (None, "", []):
            fail(422, f"{f.replace('_', ' ').capitalize()} is required")
    if not status and entity in {"bank_rules", "approval_rules"} and data.get("status") in {"active", "inactive"}:
        status = data["status"]
    doc.update(id=new_id(), tenant_id=tenant(), status=status or e.get("status", "active"), version=1, created_at=now(),
               created_by=member["user_id"], created_by_name=member.get("name", ""))
    if entity == "timesheets" and not doc.get("user_id"):
        doc["user_id"], doc["user_name"] = member["user_id"], member.get("name", "")
    if e.get("prefix"):
        doc["number"] = await next_number(e["prefix"])
    await prepare(entity, doc, member, True)
    stamp(doc, member)
    await db[entity].insert_one(doc)
    doc.pop("_id", None)
    await audit(member, "create", entity, doc["id"], doc.get("number", doc.get("name", "")))
    if entity == "payroll_runs":
        from hr import after_create
        await after_create(entity, doc, member)
    if entity == "employees" and doc.get("status") == "active":
        from idcards import issue_card
        try:
            card = await issue_card(doc, member)
            doc.update(id_card_id=card["id"], id_card_number=card["number"])
        except Exception as exc:
            import logging
            logging.getLogger(__name__).exception("ID card issue failed for %s: %s", doc.get("number"), exc)
    return doc


async def get_doc(entity: str, rid: str, scope: dict = None) -> dict:
    d = await db[entity].find_one({"id": rid, "tenant_id": tenant(), **(scope or {})}, {"_id": 0})
    if not d:
        fail(404, "Record not found")
    return d


async def save(entity: str, doc: dict, member: dict, action: str, fields: dict):
    fields = {**fields, "updated_at": now(), "updated_by": member["user_id"]}
    res = await db[entity].update_one({"id": doc["id"], "version": doc["version"]}, {"$set": fields, "$inc": {"version": 1}})
    if res.modified_count == 0:
        fail(409, "Record was changed by someone else; reload and retry")
    await audit(member, action, entity, doc["id"], doc.get("number", ""))
    doc.update(fields)
    doc["version"] += 1
    return doc


# ---------- Approvals ----------
async def approval_rule(entity: str, amount: float):
    rules = await db.approval_rules.find({"tenant_id": tenant(), "entity": entity, "status": "active", "min_amount": {"$lte": float(amount or 0)}},
                                         {"_id": 0}).sort("min_amount", -1).to_list(1)
    return rules[0] if rules else None


async def request_approval(entity: str, doc: dict, member: dict, title: str, amount: float, reason: str, approver_role: str, rule: dict = None):
    rule = rule or await approval_rule(entity, amount)
    levels = rule["levels"] if rule else [approver_role]
    hours = float((rule or {}).get("escalate_after_hours") or 48)
    await db.approvals.insert_one({
        "id": new_id(), "tenant_id": tenant(), "entity": entity, "record_id": doc["id"], "record_number": doc.get("number", ""),
        "title": title, "amount": amount, "reason": reason + (f" · rule: {rule['name']}" if rule else ""), "approver_role": levels[0], "status": "pending",
        "levels": levels, "level": 0, "steps": [], "rule_id": (rule or {}).get("id"), "escalated": False,
        "escalate_at": (datetime.now(timezone.utc) + timedelta(hours=hours)).isoformat(), "requested_by": member["user_id"],
        "requested_by_name": member.get("name", ""), "created_at": now()})


async def apply_decision(approval: dict, decision: str, member: dict):
    doc = await get_doc(approval["entity"], approval["record_id"])
    if doc["status"] != "pending_approval":
        fail(409, "Record is no longer awaiting approval")
    status = "approved" if decision == "approve" else "rejected"
    extra = {"status": "active", "bank_change_pending": False, "approved_at": now(), "approved_by": member.get("name", "")} if approval["entity"] == "vendors" and status == "approved" else {"status": status}
    await save(approval["entity"], doc, member, f"approval_{decision}", extra)


# ---------- Journals ----------
async def post_journal(date: str, memo: str, lines: list, reference: str, source: str, member: dict) -> dict:
    lines = [{"account_code": c, "account_name": ACCOUNT_NAMES.get(c, c), "debit": r2(d), "credit": r2(cr)} for c, d, cr in lines if r2(d) or r2(cr)]
    return await _post(date, memo, lines, reference, source, member)


async def _post(date, memo, lines, reference, source, member, existing=None):
    dr, cr = r2(sum(l["debit"] for l in lines)), r2(sum(l["credit"] for l in lines))
    if dr <= 0 or abs(dr - cr) > 0.005:
        fail(422, f"Journal is unbalanced (debit {dr} vs credit {cr})")
    org = await get_org()
    if org.get("books_locked_until") and date <= org["books_locked_until"]:
        fail(422, f"Books are locked up to {org['books_locked_until']}; posting to a closed period is not allowed")
    if existing:
        return await save("journals", existing, member, "post", {"status": "posted", "posted_at": now(), "posted_by": member.get("name", "")})
    doc = {"id": new_id(), "tenant_id": tenant(), "number": await next_number("JV"), "date": date, "memo": memo, "lines": lines,
           "reference": reference, "source": source, "status": "posted", "total_debit": dr, "total_credit": cr, "version": 1,
           "created_at": now(), "created_by": member["user_id"], "posted_by": member.get("name", ""), "posted_at": now()}
    await db.journals.insert_one(doc)
    doc.pop("_id", None)
    return doc


# ---------- Actions ----------
async def lead_qualify(d, b, m):
    if d["status"] != "new":
        fail(409, "Only new leads can be qualified")
    return await save("leads", d, m, "qualify", {"status": "qualified", "score": max(d.get("score", 0), 50)})


async def lead_assign(d, b, m):
    owner_id, owner_name = b.get("owner_id"), b.get("owner_name")
    if not owner_id:
        owner_id, owner_name = await _round_robin()
    return await save("leads", d, m, "assign", {"owner_id": owner_id, "owner_name": owner_name})


async def lead_convert(d, b, m):
    if d["status"] == "converted":
        fail(409, "Lead already converted")
    company = d.get("company") or d["name"]
    acc = await db.accounts.find_one({"tenant_id": tenant(), "name": {"$regex": f"^{_re(company)}$", "$options": "i"}}, {"_id": 0})
    if acc and not b.get("use_existing") and not b.get("create_new"):
        fail(409, f"An account named '{acc['name']}' already exists. Confirm to link it or create a new one.")
    if not acc or b.get("create_new"):
        acc = await insert("accounts", {"name": company, "city": d.get("city", ""), "industry": d.get("industry", ""), "owner_name": d.get("owner_name", "")}, m)
    contact = await insert("contacts", {"name": d["name"], "email": d.get("email"), "phone": d.get("phone"), "account_id": acc["id"],
                                        "consent": d.get("consent", False)}, m)
    deal = await insert("deals", {"name": b.get("deal_name") or f"{company} - {d.get('interest') or 'New deal'}", "account_id": acc["id"],
                                  "amount": b.get("amount") or d.get("expected_value") or 0, "close_date": b.get("close_date") or today(),
                                  "lead_id": d["id"], "owner_name": d.get("owner_name", "")}, m)
    await db.activities.update_many({"lead_id": d["id"]}, {"$set": {"deal_id": deal["id"], "account_id": acc["id"]}})
    return await save("leads", d, m, "convert", {"status": "converted", "account_id": acc["id"], "contact_id": contact["id"], "deal_id": deal["id"]})


def _re(s):
    import re
    return re.escape(s)


async def deal_win(d, b, m):
    if d["stage"] == "closed_lost":
        fail(409, "Lost deal cannot be won")
    if d["stage"] == "closed_won":
        return d
    d = await save("deals", d, m, "win", {"stage": "closed_won", "probability": 100, "status": "won", "closed_at": today()})
    fields = {}
    if not d.get("project_id"):
        prj = await insert("projects", {"name": d["name"], "account_id": d["account_id"], "deal_id": d["id"], "budget": d.get("amount", 0),
                                        "start_date": today(), "manager_name": m.get("name", "")}, m)
        for i, t in enumerate(["Kickoff meeting", "Requirements sign-off", "Delivery", "Client acceptance"]):
            await insert("tasks", {"title": t, "project_id": prj["id"], "order": i}, m)
        fields["project_id"] = prj["id"]
        await db.deals.update_one({"id": d["id"]}, {"$set": fields})
        d.update(fields)
    return d


async def deal_lose(d, b, m):
    if not (b.get("loss_reason") or "").strip():
        fail(422, "Loss reason is required")
    if d["stage"] == "closed_won":
        fail(409, "Won deal cannot be lost")
    return await save("deals", d, m, "lose", {"stage": "closed_lost", "probability": 0, "status": "lost", "loss_reason": b["loss_reason"], "closed_at": today()})


async def quote_submit(d, b, m):
    if d["status"] not in {"draft", "rejected"}:
        fail(409, "Only draft quotes can be submitted")
    if not d.get("lines"):
        fail(422, "Add at least one line")
    org = await get_org()
    limit = float(org.get("discount_approval_threshold", 10))
    max_disc = max(l["discount_pct"] for l in d["lines"])
    rule = await approval_rule("quotes", d["total"])
    if max_disc > limit or rule:
        d = await save("quotes", d, m, "submit", {"status": "pending_approval"})
        await request_approval("quotes", d, m, f"Quote {d['number']} for {d.get('account_name')}", d["total"],
                               f"Discount {max_disc}% exceeds {limit}% threshold" if max_disc > limit else "Approval rule", "admin", rule)
        return d
    return await save("quotes", d, m, "submit", {"status": "approved"})


async def quote_revise(d, b, m):
    if d["status"] not in {"rejected", "approved"}:
        fail(409, "Only approved or rejected quotes can be revised")
    return await save("quotes", d, m, "revise", {"status": "draft", "revision": d.get("revision", 1) + 1})


async def quote_accept(d, b, m):
    if d["status"] != "approved":
        fail(409, "Only approved quotes can be accepted")
    so = await db.sales_orders.find_one({"quote_id": d["id"]}, {"_id": 0})
    if not so:
        so = await insert("sales_orders", {k: d.get(k) for k in ("account_id", "place_of_supply", "deal_id")} |
                          {"lines": d["lines"], "quote_id": d["id"], "quote_number": d["number"], "warehouse_id": b.get("warehouse_id")}, m)
    return await save("quotes", d, m, "accept", {"status": "accepted", "accepted_at": now(), "sales_order_id": so["id"]})


async def stock_levels(item_id: str, warehouse_id: str) -> float:
    rows = await db.stock_movements.aggregate([
        {"$match": {"tenant_id": tenant(), "item_id": item_id, "warehouse_id": warehouse_id}},
        {"$group": {"_id": None, "q": {"$sum": "$qty"}}}]).to_list(1)
    return r2(rows[0]["q"]) if rows else 0


async def move_stock(item_id, warehouse_id, qty, mtype, reference, member, unit_cost=0):
    item = await get_doc("items", item_id)
    wh = await get_doc("warehouses", warehouse_id)
    if qty < 0 and await stock_levels(item_id, warehouse_id) + qty < 0:
        fail(422, f"Insufficient stock for {item['sku']} in {wh['name']}")
    await db.stock_movements.insert_one({
        "id": new_id(), "tenant_id": tenant(), "number": await next_number("MV"), "item_id": item_id, "sku": item["sku"], "item_name": item["name"],
        "warehouse_id": warehouse_id, "warehouse_name": wh["name"], "qty": r2(qty), "type": mtype, "reference": reference,
        "unit_cost": r2(unit_cost or item.get("cost", 0)), "date": today(), "created_at": now(), "created_by": member["user_id"], "status": "posted"})


async def so_fulfill(d, b, m):
    if d["status"] != "confirmed":
        fail(409, "Only confirmed orders can be fulfilled")
    if any(l.get("shipped_qty") for l in d["lines"]) or await db.shipments.find_one({"tenant_id": tenant(), "sales_order_id": d["id"], "status": {"$ne": "cancelled"}}, {"_id": 1}):
        fail(409, "This order is being shipped in parts — use Shipments for the rest")
    wh = b.get("warehouse_id") or d.get("warehouse_id")
    if not wh:
        fail(422, "Choose a warehouse")
    tracked = [l for l in d["lines"] if l.get("item_id") and (await get_doc("items", l["item_id"])).get("track_stock", True)]
    for l in tracked:
        if await stock_levels(l["item_id"], wh) < l["qty"]:
            fail(422, f"Insufficient stock for {l.get('sku') or l.get('description')}")
    for l in tracked:
        if True:
            await move_stock(l["item_id"], wh, -l["qty"], "sale_issue", d["number"], m)
    return await save("sales_orders", d, m, "fulfill", {"status": "fulfilled", "warehouse_id": wh, "fulfilled_at": now()})


async def so_cancel(d, b, m):
    if d["status"] != "confirmed" or d.get("invoice_id"):
        fail(409, "Only confirmed, uninvoiced orders can be cancelled")
    return await save("sales_orders", d, m, "cancel", {"status": "cancelled", "cancel_reason": b.get("reason", "")})


async def so_invoice(d, b, m):
    if d.get("invoice_id"):
        fail(409, "Invoice already created for this order")
    inv = await insert("invoices", {k: d.get(k) for k in ("account_id", "place_of_supply", "customer_po_number", "customer_po_date", "ship_to_name",
                                                         "ship_to_address", "ship_to_gstin", "ship_to_state")} |
                       {"lines": d["lines"], "sales_order_id": d["id"], "reference": d["number"], "due_date": _due(30)}, m)
    return await save("sales_orders", d, m, "invoice", {"invoice_id": inv["id"], "status": "invoiced" if d["status"] == "fulfilled" else d["status"]})


def _due(days):
    return (datetime.now(timezone.utc).date() + timedelta(days=days)).isoformat()


async def po_submit(d, b, m):
    if d["status"] not in {"draft", "rejected"}:
        fail(409, "Only draft orders can be submitted")
    if not d.get("lines"):
        fail(422, "Add at least one line")
    org = await get_org()
    rule = await approval_rule("purchase_orders", d["total"])
    if d["total"] > float(org.get("po_approval_threshold", 100000)) or rule:
        d = await save("purchase_orders", d, m, "submit", {"status": "pending_approval"})
        await request_approval("purchase_orders", d, m, f"PO {d['number']} to {d.get('vendor_name')}", d["total"],
                               "PO value exceeds approval threshold", "finance", rule)
        return d
    return await save("purchase_orders", d, m, "submit", {"status": "approved"})


async def po_receive(d, b, m):
    if d["status"] not in {"approved", "partially_received"}:
        fail(409, "Only approved orders can be received")
    wh = b.get("warehouse_id") or d.get("warehouse_id")
    if not wh:
        fail(422, "Choose a warehouse")
    qtys = b.get("quantities") or {}
    rejects = b.get("rejected") or {}
    lines = d["lines"]
    log, plan = [], []
    for i, l in enumerate(lines):
        try:
            q, rej = float(qtys.get(str(i), 0) or 0), float(rejects.get(str(i), 0) or 0)
        except (TypeError, ValueError):
            fail(422, f"Line {i + 1}: quantities must be numbers")
        pending = r2(l["qty"] - accepted_qty(l))
        if q < 0 or q > pending + 1e-9:
            fail(422, f"Line {i + 1}: receive between 0 and {pending:g}")
        if rej < 0 or rej > q + 1e-9:
            fail(422, f"Line {i + 1}: rejected quantity cannot exceed the quantity received now")
        plan.append((q, rej))
    if not any(q > 0 for q, _ in plan):
        fail(422, "Enter a quantity to receive")
    await get_doc("warehouses", wh)
    for l in lines:
        if l.get("item_id"):
            await get_doc("items", l["item_id"])
    moves = []
    for i, (l, (q, rej)) in enumerate(zip(lines, plan)):
        if q - rej > 0 and l.get("item_id"):
            moves.append((l["item_id"], q - rej, l["rate"]))
        l["accepted_qty"] = r2(accepted_qty(l) + q - rej)
        l["received_qty"] = r2(float(l.get("received_qty") or 0) + q)
        l["rejected_qty"] = r2(float(l.get("rejected_qty") or 0) + rej)
        if q:
            log.append({"line": i, "received": q, "accepted": r2(q - rej), "rejected": rej})
    full = all(l["accepted_qty"] >= l["qty"] for l in lines)
    receipts = [*d.get("receipts", []), {"at": now(), "by": m.get("name", ""), "warehouse_id": wh, "lines": log, "inspection_note": (b.get("inspection_note") or "").strip()}]
    out = await save("purchase_orders", d, m, "receive", {"lines": lines, "warehouse_id": wh, "receipts": receipts, "status": "received" if full else "partially_received"})
    for item_id, qty, rate in moves:
        await move_stock(item_id, wh, qty, "purchase_receipt", d["number"], m, rate)
    return out


def accepted_qty(l):
    return float(l["accepted_qty"]) if l.get("accepted_qty") is not None else float(l.get("received_qty") or 0) - float(l.get("rejected_qty") or 0)


async def po_bill(d, b, m):
    if d["status"] not in {"received", "partially_received"}:
        fail(409, "Receive goods before billing")
    lines = [{**l, "qty": r2(accepted_qty(l) - float(l.get("billed_qty") or 0))} for l in d["lines"]]
    lines = [l for l in lines if l["qty"] > 0]
    if not lines:
        fail(409, "All received quantity is already billed")
    d = await save("purchase_orders", d, m, "bill_claim", {"lines": [{**l, "billed_qty": l.get("received_qty", 0)} for l in d["lines"]]})
    bill = await insert("bills", {"vendor_id": d["vendor_id"], "place_of_supply": d.get("place_of_supply"), "lines": lines,
                                  "purchase_order_id": d["id"], "reference": d["number"], "due_date": _due(30)}, m)
    return await save("purchase_orders", d, m, "bill", {"bill_id": bill["id"], "bill_ids": d.get("bill_ids", []) + [bill["id"]]})


async def _claim(coll, d, m):
    return await save(coll, d, m, "post", {"status": "posted", "due_date": d.get("due_date") or _due(30)})


async def _journal_or_revert(coll, d, coro):
    try:
        return await coro
    except HTTPException:
        await db[coll].update_one({"id": d["id"]}, {"$set": {"status": "draft"}, "$inc": {"version": 1}})
        raise


async def _finish_post(coll, d, j):
    await db[coll].update_one({"id": d["id"]}, {"$set": {"journal_id": j["id"]}})
    d["journal_id"] = j["id"]
    return d


async def invoice_post(d, b, m):
    if d["status"] != "draft":
        fail(409, "Invoice already posted")
    if not d.get("lines"):
        fail(422, "Add at least one line")
    rev = "4100" if d.get("project_id") else "4000"
    d = await _claim("invoices", d, m)
    j = await _journal_or_revert("invoices", d, post_journal(d["date"], f"Invoice {d['number']} - {d.get('account_name')}",
                           [("1100", d["total"], 0), (rev, 0, d["subtotal"]), ("2100", 0, d["tax_total"])], d["number"], "invoice", m))
    return await _finish_post("invoices", d, j)


async def bill_post(d, b, m):
    if d["status"] != "draft":
        fail(409, "Bill already posted")
    acct = "1200" if d.get("purchase_order_id") else "5100"
    d = await _claim("bills", d, m)
    j = await _journal_or_revert("bills", d, post_journal(d["date"], f"Bill {d['number']} - {d.get('vendor_name')}",
                           [(acct, d["subtotal"], 0), ("1300", d["tax_total"], 0), ("2000", 0, d["total"])], d["number"], "bill", m))
    return await _finish_post("bills", d, j)


async def record_payment(body: dict, member: dict, idem_key: str = None) -> dict:
    if idem_key:
        prior = await db.payments.find_one({"tenant_id": tenant(), "idempotency_key": idem_key}, {"_id": 0})
        if prior:
            return prior
    coll = "invoices" if body.get("invoice_id") else "bills"
    rid = body.get("invoice_id") or body.get("bill_id")
    if not rid:
        fail(422, "Choose an invoice or bill")
    d = await get_doc(coll, rid)
    amt = r2(body.get("amount"))
    if d["status"] not in {"posted", "partially_paid"}:
        fail(409, "Only posted documents with a balance can be paid")
    if amt <= 0 or amt > d["balance"] + 0.001:
        fail(422, f"Amount must be between 0 and outstanding ₹{d['balance']:,.2f}")
    date = body.get("date") or today()
    lines = [("1010", amt, 0), ("1100", 0, amt)] if coll == "invoices" else [("2000", amt, 0), ("1010", 0, amt)]
    paid = r2(d["amount_paid"] + amt)
    bal = r2(d["total"] - paid)
    prev = {"amount_paid": d["amount_paid"], "balance": d["balance"], "status": d["status"]}
    d = await save(coll, d, member, "payment", {"amount_paid": paid, "balance": bal, "status": "paid" if bal <= 0.001 else "partially_paid"})
    try:
        j = await post_journal(date, f"Payment for {d['number']}", lines, d["number"], "payment", member)
    except HTTPException:
        await db[coll].update_one({"id": d["id"]}, {"$set": prev, "$inc": {"version": 1}})
        raise
    p = {"id": new_id(), "tenant_id": tenant(), "number": await next_number("RCPT" if coll == "invoices" else "PAY"),
         "direction": "in" if coll == "invoices" else "out", "invoice_id": body.get("invoice_id"), "bill_id": body.get("bill_id"),
         "document_number": d["number"], "party_name": d.get("account_name") or d.get("vendor_name"), "amount": amt, "date": date,
         "mode": body.get("mode") or "bank_transfer", "reference": body.get("reference", ""), "journal_id": j["id"], "status": "posted",
         "idempotency_key": idem_key, "created_at": now(), "created_by": member["user_id"], "version": 1}
    await db.payments.insert_one(p)
    p.pop("_id", None)
    await audit(member, "create", "payments", p["id"], p["number"])
    return p


async def journal_post(d, b, m):
    if d["status"] != "draft":
        fail(409, "Journal already posted")
    return await _post(d["date"], d["memo"], d["lines"], d.get("reference", ""), "manual", m, existing=d)


async def journal_reverse(d, b, m):
    if d["status"] != "posted":
        fail(409, "Only posted journals can be reversed")
    if d.get("reversed_by"):
        fail(409, "Journal already reversed")
    lines = [{**l, "debit": l["credit"], "credit": l["debit"]} for l in d["lines"]]
    rv = await _post(b.get("date") or today(), f"Reversal of {d['number']}", lines, d["number"], "reversal", m)
    await db.journals.update_one({"id": rv["id"]}, {"$set": {"reverses": d["id"]}})
    return await save("journals", d, m, "reverse", {"reversed_by": rv["number"]})


async def ts_transition(d, m, frm, to, extra=None):
    if d["status"] not in frm:
        fail(409, f"Cannot move timesheet from {d['status']} to {to}")
    return await save("timesheets", d, m, to, {"status": to, **(extra or {})})


async def ts_submit(d, b, m):
    return await ts_transition(d, m, {"draft", "rejected"}, "submitted")


async def ts_approve(d, b, m):
    if m["role"] not in {"admin", "operations"}:
        fail(403, "Only managers can approve time")
    if d["user_id"] == m["user_id"] and m["role"] != "admin":
        fail(403, "You cannot approve your own time")
    return await ts_transition(d, m, {"submitted"}, "approved", {"approved_by": m.get("name", "")})


async def ts_reject(d, b, m):
    if m["role"] not in {"admin", "operations"}:
        fail(403, "Only managers can reject time")
    return await ts_transition(d, m, {"submitted"}, "rejected", {"reject_reason": b.get("reason", "")})


async def project_bill(d, b, m):
    rows = await db.timesheets.find({"tenant_id": tenant(), "project_id": d["id"], "status": "approved", "billable": True,
                                     "invoice_id": None}, {"_id": 0}).to_list(1000)
    if not rows:
        fail(422, "No approved unbilled time on this project")
    if not d.get("account_id"):
        fail(422, "Project has no client account")
    lines = [{"description": f"{t.get('user_name')} · {t['date']} · {t.get('notes') or 'Services'}", "hsn": "998314", "qty": t["hours"],
              "rate": t.get("rate") or d.get("rate", 2500), "gst_rate": 18} for t in rows]
    inv = await insert("invoices", {"account_id": d["account_id"], "lines": lines, "project_id": d["id"], "reference": d["number"], "due_date": _due(30)}, m)
    res = await db.timesheets.update_many({"id": {"$in": [t["id"] for t in rows]}, "invoice_id": None},
                                          {"$set": {"invoice_id": inv["id"], "status": "billed"}, "$inc": {"version": 1}})
    await audit(m, "bill", "projects", d["id"], f"{res.modified_count} entries → {inv['number']}")
    return inv


async def ticket_reply(d, b, m):
    msg = (b.get("message") or "").strip()
    if not msg:
        fail(422, "Message is required")
    internal = bool(b.get("internal"))
    if internal and m["role"] == "member":
        fail(403, "Only agents can add internal notes")
    entry = {"id": new_id(), "author": m.get("name", ""), "author_id": m["user_id"], "message": msg, "internal": internal, "at": now()}
    fields = {"thread": d.get("thread", []) + [entry]}
    if not internal and m["role"] != "member" and not d.get("first_response_at"):
        fields["first_response_at"] = now()
    if not internal and d["status"] == "pending" and d.get("created_by") == m["user_id"]:
        from release_b import ticket_resume
        fields.update(await ticket_resume(d, {}, m, auto=True))
    return await save("tickets", d, m, "internal_note" if internal else "reply", fields)


async def ticket_resolve(d, b, m):
    if d["status"] in {"resolved", "closed"}:
        fail(409, "Ticket already resolved")
    return await save("tickets", d, m, "resolve", {"status": "resolved", "resolved_at": now()})


async def ticket_reopen(d, b, m):
    if d["status"] not in {"resolved", "closed"}:
        fail(409, "Ticket is not resolved")
    return await save("tickets", d, m, "reopen", {"status": "open", "resolved_at": None, "reopened": d.get("reopened", 0) + 1})


async def ticket_rate(d, b, m):
    if m["role"] != "admin" and d.get("created_by") != m["user_id"] and m["role"] != "member":
        fail(403, "Only the requester can rate this ticket")
    r = int(b.get("rating") or 0)
    if not 1 <= r <= 5:
        fail(422, "Rating must be 1-5")
    return await save("tickets", d, m, "rate", {"csat": r, "csat_comment": b.get("comment", "")})


async def activity_complete(d, b, m):
    return await save("activities", d, m, "complete", {"status": "done", "completed_at": now()})


ACTIONS = {
    ("leads", "qualify"): lead_qualify, ("leads", "assign"): lead_assign, ("leads", "convert"): lead_convert,
    ("deals", "win"): deal_win, ("deals", "lose"): deal_lose,
    ("quotes", "submit"): quote_submit, ("quotes", "accept"): quote_accept, ("quotes", "revise"): quote_revise,
    ("sales_orders", "fulfill"): so_fulfill, ("sales_orders", "invoice"): so_invoice, ("sales_orders", "cancel"): so_cancel,
    ("purchase_orders", "submit"): po_submit, ("purchase_orders", "receive"): po_receive, ("purchase_orders", "bill"): po_bill,
    ("invoices", "post"): invoice_post, ("bills", "post"): bill_post,
    ("journals", "post"): journal_post, ("journals", "reverse"): journal_reverse,
    ("timesheets", "submit"): ts_submit, ("timesheets", "approve"): ts_approve, ("timesheets", "reject"): ts_reject,
    ("projects", "bill"): project_bill,
    ("tickets", "reply"): ticket_reply, ("tickets", "resolve"): ticket_resolve, ("tickets", "reopen"): ticket_reopen, ("tickets", "rate"): ticket_rate,
    ("activities", "complete"): activity_complete,
}


def entity_or_404(entity: str):
    if entity not in ENTITIES:
        raise HTTPException(404, "Unknown resource")
    return ENTITIES[entity]


def access(entity: str, member: dict, write=False, create=False) -> dict:
    e = entity_or_404(entity)
    if e["module"] not in member["plan_modules"]:
        raise HTTPException(403, "This module is not included in your subscription plan")
    read_roles, write_roles = roles_for(entity)
    if member["role"] not in (write_roles if write else read_roles) or (create and e.get("create") and member["role"] not in e["create"]):
        raise HTTPException(403, "You don't have access to this module")
    if write and member["read_only"]:
        raise HTTPException(403, "Your subscription has expired. The workspace is read-only until the plan is renewed.")
    if not write and e.get("reader_filter") and member["role"] not in write_roles:
        return e["reader_filter"]
    if member["role"] not in e.get("own", set()):
        return {}
    own = {e.get("own_field", "created_by"): member.get(e.get("own_value", "user_id")) or "__none__"}
    if e.get("own_alt"):
        own = {"$or": [own, {e["own_alt"]: member.get("user_id") or "__none__"}]}
    if e.get("team_field") and member.get("email"):
        return {"$or": [own, {e["team_field"]: member["email"]}]}
    return own


def can_read(entity: str, member: dict) -> bool:
    return ENTITIES[entity]["module"] in member["plan_modules"] and member["role"] in roles_for(entity)[0]
