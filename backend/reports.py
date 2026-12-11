from datetime import date, datetime, timezone

from fastapi import HTTPException

from core import MODULE_ACCESS, db, has_module, tenant, get_org, now, r2, today

TYPE_OF = {"1": "asset", "2": "liability", "3": "equity", "4": "income", "5": "expense"}


def _rng(q, field):
    f = {}
    if q.get("from"):
        f["$gte"] = q["from"]
    if q.get("to"):
        f["$lte"] = q["to"] + "T99" if field.endswith("_at") else q["to"]
    return {field: f} if f else {}


async def _all(coll, flt=None, proj=None, sort=None):
    cur = db[coll].find({"tenant_id": tenant(), **(flt or {})}, {"_id": 0, **(proj or {})})
    if sort:
        cur = cur.sort(sort, -1)
    return await cur.to_list(5000)


async def _balances(q):
    match = {"tenant_id": tenant(), "status": "posted", **_rng(q, "date")}
    rows = await db.journals.aggregate([
        {"$match": match}, {"$unwind": "$lines"},
        {"$group": {"_id": "$lines.account_code", "name": {"$first": "$lines.account_name"},
                    "dr": {"$sum": "$lines.debit"}, "cr": {"$sum": "$lines.credit"}}}, {"$sort": {"_id": 1}}]).to_list(500)
    return rows


async def r_trial_balance(q):
    rows = await _balances(q)
    out = [{"code": r["_id"], "account": r["name"], "type": TYPE_OF.get(r["_id"][0], ""), "debit": r2(r["dr"]), "credit": r2(r["cr"]),
            "closing_debit": r2(max(r["dr"] - r["cr"], 0)), "closing_credit": r2(max(r["cr"] - r["dr"], 0))} for r in rows]
    return ["code", "account", "type", "debit", "credit", "closing_debit", "closing_credit"], out, ["debit", "credit", "closing_debit", "closing_credit"]


async def r_pnl(q):
    rows = await _balances(q)
    out, net = [], 0
    for r in rows:
        t = TYPE_OF.get(r["_id"][0])
        if t in ("income", "expense"):
            amt = r2(r["cr"] - r["dr"]) if t == "income" else r2(r["dr"] - r["cr"])
            net += amt if t == "income" else -amt
            out.append({"account": f"{r['_id']} {r['name']}", "classification": t, "amount": amt})
    out.append({"account": "Net profit / (loss)", "classification": "result", "amount": r2(net)})
    return ["account", "classification", "amount"], out, []


async def r_balance_sheet(q):
    rows = await _balances({"to": q.get("to")})
    out, earnings = [], 0
    for r in rows:
        t = TYPE_OF.get(r["_id"][0])
        if t == "asset":
            out.append({"account": f"{r['_id']} {r['name']}", "classification": "Assets", "closing": r2(r["dr"] - r["cr"])})
        elif t in ("liability", "equity"):
            out.append({"account": f"{r['_id']} {r['name']}", "classification": t.capitalize(), "closing": r2(r["cr"] - r["dr"])})
        else:
            earnings += (r["cr"] - r["dr"])
    out.append({"account": "Retained earnings (current)", "classification": "Equity", "closing": r2(earnings)})
    return ["account", "classification", "closing"], out, []


async def r_general_ledger(q):
    flt = {"status": "posted", **_rng(q, "date")}
    out = []
    for j in await _all("journals", flt, sort="date"):
        for l in j["lines"]:
            if q.get("account") and l["account_code"] != q["account"]:
                continue
            out.append({"journal": j["number"], "date": j["date"], "account": f"{l['account_code']} {l['account_name']}",
                        "reference": j.get("reference", ""), "debit": l["debit"], "credit": l["credit"]})
    return ["journal", "date", "account", "reference", "debit", "credit"], out, ["debit", "credit"]


def _bucket(due):
    days = (date.today() - date.fromisoformat(due[:10])).days if due else 0
    return "Current" if days <= 0 else "1-30" if days <= 30 else "31-60" if days <= 60 else "61-90" if days <= 90 else "90+"


async def r_ar_aging(q):
    out = [{"customer": i.get("account_name"), "invoice": i["number"], "due_date": i.get("due_date"), "outstanding": i["balance"],
            "bucket": _bucket(i.get("due_date"))}
           for i in await _all("invoices", {"status": {"$in": ["posted", "partially_paid"]}})]
    return ["customer", "invoice", "due_date", "outstanding", "bucket"], out, ["outstanding"]


async def r_ap_aging(q):
    out = [{"vendor": i.get("vendor_name"), "bill": i["number"], "due_date": i.get("due_date"), "outstanding": i["balance"],
            "bucket": _bucket(i.get("due_date"))}
           for i in await _all("bills", {"status": {"$in": ["posted", "partially_paid"]}})]
    return ["vendor", "bill", "due_date", "outstanding", "bucket"], out, ["outstanding"]


async def r_gst(q):
    accts = {a["id"]: a for a in await _all("accounts")}
    out = []
    for i in await _all("invoices", {"status": {"$in": ["posted", "partially_paid", "paid"]}, **_rng(q, "date")}, sort="date"):
        for l in i["lines"]:
            out.append({"gstin": accts.get(i["account_id"], {}).get("gstin", "Unregistered"), "invoice": i["number"], "date": i["date"],
                        "place_of_supply": i.get("place_of_supply"), "hsn_sac": l.get("hsn", ""), "taxable_value": l["taxable"],
                        "cgst": l["cgst"], "sgst": l["sgst"], "igst": l["igst"]})
    return ["gstin", "invoice", "date", "place_of_supply", "hsn_sac", "taxable_value", "cgst", "sgst", "igst"], out, ["taxable_value", "cgst", "sgst", "igst"]


async def r_invoice_register(q):
    out = [{"invoice": i["number"], "customer": i.get("account_name"), "issue_date": i["date"], "due_date": i.get("due_date", ""),
            "net": i["subtotal"], "tax": i["tax_total"], "total": i["total"], "balance": i["balance"], "status": i["status"]}
           for i in await _all("invoices", _rng(q, "date"), sort="date")]
    return ["invoice", "customer", "issue_date", "due_date", "net", "tax", "total", "balance", "status"], out, ["net", "tax", "total", "balance"]


async def r_payments(q):
    out = [{"receipt": p["number"], "direction": p["direction"], "document": p["document_number"], "party": p.get("party_name"),
            "date": p["date"], "mode": p["mode"], "reference": p.get("reference", ""), "amount": p["amount"]}
           for p in await _all("payments", _rng(q, "date"), sort="date")]
    return ["receipt", "direction", "document", "party", "date", "mode", "reference", "amount"], out, ["amount"]


async def r_journal_audit(q):
    out = [{"journal": j["number"], "date": j["date"], "memo": j["memo"], "source": j.get("source", ""), "posted_by": j.get("posted_by", ""),
            "status": j["status"], "amount": j.get("total_debit", 0), "reversal": j.get("reversed_by", "")}
           for j in await _all("journals", _rng(q, "date"), sort="date")]
    return ["journal", "date", "memo", "source", "posted_by", "status", "amount", "reversal"], out, ["amount"]


async def r_leads(q):
    out = [{"lead": l["number"], "name": l["name"], "company": l.get("company", ""), "source": l["source"], "owner": l.get("owner_name", ""),
            "status": l["status"], "score": l.get("score", 0), "created": l["created_at"][:10]}
           for l in await _all("leads", _rng(q, "created_at"), sort="created_at")]
    return ["lead", "name", "company", "source", "owner", "status", "score", "created"], out, []


async def r_lead_conversion(q):
    agg = {}
    for l in await _all("leads", _rng(q, "created_at")):
        a = agg.setdefault(l["source"], {"source": l["source"], "leads": 0, "converted": 0})
        a["leads"] += 1
        a["converted"] += l["status"] == "converted"
    out = [{**a, "conversion_pct": r2(a["converted"] * 100 / a["leads"]) if a["leads"] else "N/A"} for a in agg.values()]
    return ["source", "leads", "converted", "conversion_pct"], out, ["leads", "converted"]


async def r_pipeline(q):
    out = [{"deal": d["number"], "name": d["name"], "account": d.get("account_name"), "stage": d["stage"], "value": d["amount"],
            "probability": d.get("probability", 0), "weighted": r2(d["amount"] * d.get("probability", 0) / 100), "close_date": d.get("close_date", "")}
           for d in await _all("deals", sort="close_date")]
    return ["deal", "name", "account", "stage", "value", "probability", "weighted", "close_date"], out, ["value", "weighted"]


async def r_lost(q):
    out = [{"deal": d["number"], "account": d.get("account_name"), "value": d["amount"], "loss_reason": d.get("loss_reason", ""),
            "closed": d.get("closed_at", "")} for d in await _all("deals", {"stage": "closed_lost"})]
    return ["deal", "account", "value", "loss_reason", "closed"], out, ["value"]


async def r_quotes(q):
    out = [{"quote": x["number"], "revision": x.get("revision", 1), "customer": x.get("account_name"), "net": x["subtotal"], "tax": x["tax_total"],
            "total": x["total"], "status": x["status"]} for x in await _all("quotes", _rng(q, "date"), sort="date")]
    return ["quote", "revision", "customer", "net", "tax", "total", "status"], out, ["net", "tax", "total"]


async def stock_summary():
    rows = await db.stock_movements.aggregate([
        {"$match": {"tenant_id": tenant()}}, {"$group": {"_id": {"i": "$item_id", "w": "$warehouse_id"}, "sku": {"$first": "$sku"}, "item": {"$first": "$item_name"},
                                   "wh": {"$first": "$warehouse_name"}, "q": {"$sum": "$qty"}}}]).to_list(5000)
    reserved = {}
    for so in await _all("sales_orders", {"status": "confirmed"}):
        for l in so["lines"]:
            if l.get("item_id"):
                k = (l["item_id"], so.get("warehouse_id"))
                reserved[k] = reserved.get(k, 0) + l["qty"]
    items = {i["id"]: i for i in await _all("items")}
    out = []
    for r in rows:
        it = items.get(r["_id"]["i"], {})
        res = reserved.get((r["_id"]["i"], r["_id"]["w"]), 0)
        out.append({"item_id": r["_id"]["i"], "warehouse_id": r["_id"]["w"], "sku": r["sku"], "item": r["item"], "warehouse": r["wh"],
                    "on_hand": r2(r["q"]), "reserved": r2(res), "available": r2(r["q"] - res), "reorder_level": it.get("reorder_level", 0),
                    "unit_cost": it.get("cost", 0), "value": r2(r["q"] * float(it.get("cost", 0)))})
    return sorted(out, key=lambda x: (x["sku"] or "", x["warehouse"] or ""))


async def r_stock(q):
    return ["sku", "item", "warehouse", "on_hand", "reserved", "available"], await stock_summary(), ["on_hand", "reserved", "available"]


async def r_valuation(q):
    return ["sku", "item", "warehouse", "on_hand", "unit_cost", "value"], await stock_summary(), ["on_hand", "value"]


async def r_reorder(q):
    out = [{**s, "suggested_qty": r2(max(s["reorder_level"] * 2 - s["available"], 0))} for s in await stock_summary() if s["available"] <= s["reorder_level"]]
    return ["sku", "item", "warehouse", "available", "reorder_level", "suggested_qty"], out, []


async def r_movements(q):
    out = [{"movement": m.get("number", ""), "sku": m.get("sku", ""), "warehouse": m.get("warehouse_name", ""), "date": m["date"], "type": m["type"], "qty": m["qty"],
            "reference": m.get("reference", "")} for m in await _all("stock_movements", _rng(q, "date"), sort="created_at")]
    return ["movement", "sku", "warehouse", "date", "type", "qty", "reference"], out, []


async def r_po(q):
    out = []
    for p in await _all("purchase_orders", _rng(q, "date"), sort="date"):
        o = sum(l["qty"] for l in p["lines"])
        rc = sum(float(l.get("received_qty") or 0) for l in p["lines"])
        out.append({"po": p["number"], "vendor": p.get("vendor_name"), "ordered": o, "received": rc, "outstanding": r2(o - rc), "total": p["total"], "status": p["status"]})
    return ["po", "vendor", "ordered", "received", "outstanding", "total", "status"], out, ["total"]


async def r_so(q):
    out = [{"order": s["number"], "customer": s.get("account_name"), "quantity": sum(l["qty"] for l in s["lines"]), "value": s["total"], "status": s["status"]}
           for s in await _all("sales_orders", _rng(q, "date"), sort="date")]
    return ["order", "customer", "quantity", "value", "status"], out, ["value"]


async def r_projects(q):
    out = []
    for p in await _all("projects", sort="created_at"):
        hrs = sum(t["hours"] for t in await _all("timesheets", {"project_id": p["id"], "status": {"$in": ["approved", "billed"]}}))
        tasks = await _all("tasks", {"project_id": p["id"]})
        done = sum(1 for t in tasks if t["status"] == "done")
        out.append({"project": p["number"], "name": p["name"], "client": p.get("account_name", ""), "manager": p.get("manager_name", ""),
                    "budget": p.get("budget", 0), "approved_hours": hrs, "progress_pct": r2(done * 100 / len(tasks)) if tasks else 0, "status": p["status"]})
    return ["project", "name", "client", "manager", "budget", "approved_hours", "progress_pct", "status"], out, ["budget", "approved_hours"]


async def r_timesheets(q):
    out = [{"person": t.get("user_name"), "project": t.get("project_name"), "date": t["date"], "hours": t["hours"], "billable": t["billable"],
            "status": t["status"], "notes": t.get("notes", "")} for t in await _all("timesheets", _rng(q, "date"), sort="date")]
    return ["person", "project", "date", "hours", "billable", "status", "notes"], out, ["hours"]


async def r_unbilled(q):
    out = [{"person": t.get("user_name"), "project": t.get("project_name"), "date": t["date"], "hours": t["hours"], "rate": t.get("rate", 0),
            "value": r2(t["hours"] * float(t.get("rate", 0)))}
           for t in await _all("timesheets", {"status": "approved", "billable": True, "invoice_id": None})]
    return ["person", "project", "date", "hours", "rate", "value"], out, ["hours", "value"]


def sla_state(t):
    n = datetime.now(timezone.utc).isoformat()
    end = t.get("resolved_at") or n
    return "breached" if end > t["resolution_due"] else "met" if t.get("resolved_at") else "on_track"


async def r_tickets(q):
    out = [{"ticket": t["number"], "subject": t["subject"], "account": t.get("account_name", ""), "queue": t.get("queue"), "priority": t["priority"],
            "status": t["status"], "created": t["created_at"][:16], "resolved": (t.get("resolved_at") or "")[:16]}
           for t in await _all("tickets", _rng(q, "created_at"), sort="created_at")]
    return ["ticket", "subject", "account", "queue", "priority", "status", "created", "resolved"], out, []


async def r_sla(q):
    out = [{"ticket": t["number"], "priority": t["priority"], "target": t["resolution_due"][:16], "resolved": (t.get("resolved_at") or "")[:16],
            "sla": sla_state(t)} for t in await _all("tickets", _rng(q, "created_at"))]
    return ["ticket", "priority", "target", "resolved", "sla"], out, []


async def r_csat(q):
    out = [{"ticket": t["number"], "account": t.get("account_name", ""), "rating": t["csat"], "feedback": t.get("csat_comment", "")}
           for t in await _all("tickets", {"csat": {"$exists": True}})]
    return ["ticket", "account", "rating", "feedback"], out, []


async def r_audit(q):
    out = [{"actor": a["actor"], "action": a["action"], "entity": a["entity"], "reference": a.get("detail", ""), "timestamp": a["at"][:19],
            "result": a["result"]} for a in await db.audit_logs.find({"tenant_id": tenant(), **_rng(q, "at")}, {"_id": 0}).sort("at", -1).to_list(2000)]
    return ["actor", "action", "entity", "reference", "timestamp", "result"], out, []


async def r_headcount(q):
    out = [{"code": e.get("number"), "name": e["name"], "department": e.get("department_name", ""), "designation": e.get("designation", ""),
            "manager": e.get("manager_name", ""), "joined": e.get("date_of_joining", ""), "ctc_annual": e.get("ctc_annual", 0), "rating": e.get("rating", ""),
            "status": e["status"]} for e in await _all("employees", sort="created_at")]
    return ["code", "name", "department", "designation", "manager", "joined", "ctc_annual", "rating", "status"], out, ["ctc_annual"]


async def r_leaves(q):
    out = [{"leave": l["number"], "employee": l["employee_name"], "type": l["leave_type"], "from": l["from_date"], "to": l["to_date"], "days": l["days"],
            "status": l["status"]} for l in await _all("leave_requests", _rng(q, "from_date"), sort="from_date")]
    return ["leave", "employee", "type", "from", "to", "days", "status"], out, ["days"]


async def r_attendance(q):
    out = [{"employee": a["employee_name"], "date": a["date"], "check_in": a.get("check_in", ""), "check_out": a.get("check_out", ""),
            "hours": a.get("hours", 0), "status": a["status"]} for a in await _all("attendance", _rng(q, "date"), sort="date")]
    return ["employee", "date", "check_in", "check_out", "hours", "status"], out, ["hours"]


async def r_payroll(q):
    out = [{"month": p["month"], "employee": p["employee_name"], "code": p.get("employee_code", ""), "gross": p["gross"], "deductions": p["total_deductions"],
            "net_pay": p["net_pay"], "status": p["status"]} for p in await _all("payslips", sort="month")]
    return ["month", "employee", "code", "gross", "deductions", "net_pay", "status"], out, ["gross", "deductions", "net_pay"]


async def r_statutory(q):
    out = [{"month": p["month"], "employee": p["employee_name"], "pan": p.get("pan", ""), "uan": p.get("uan", ""), "pf": p["pf"], "esi": p["esi"],
            "professional_tax": p["professional_tax"], "tds": p["tds"]} for p in await _all("payslips", sort="month")]
    return ["month", "employee", "pan", "uan", "pf", "esi", "professional_tax", "tds"], out, ["pf", "esi", "professional_tax", "tds"]


async def r_appraisals(q):
    out = [{"appraisal": a["number"], "employee": a["employee_name"], "cycle": a["cycle"], "self_rating": a.get("self_rating", ""),
            "manager_rating": a.get("manager_rating", ""), "status": a["status"]} for a in await _all("appraisals", sort="created_at")]
    return ["appraisal", "employee", "cycle", "self_rating", "manager_rating", "status"], out, []


async def r_users(q):
    out = [{"user": u.get("name"), "email": u.get("email"), "role": u.get("role"), "status": u.get("status", "active"), "last_login": (u.get("last_login") or "")[:19]}
           for u in await db.users.find({"tenant_id": tenant()}, {"_id": 0}).to_list(1000)]
    return ["user", "email", "role", "status", "last_login"], out, []


CATALOG = [
    ("R-001", "Lead register", "crm", r_leads), ("R-002", "Lead conversion", "crm", r_lead_conversion),
    ("R-003", "Sales pipeline", "crm", r_pipeline), ("R-004", "Quotation register", "crm", r_quotes), ("R-005", "Lost deals", "crm", r_lost),
    ("R-017", "Balance sheet", "finance", r_balance_sheet), ("R-018", "Profit and loss", "finance", r_pnl),
    ("R-019", "Trial balance", "finance", r_trial_balance), ("R-021", "General ledger", "finance", r_general_ledger),
    ("R-022", "Receivables aging", "finance", r_ar_aging), ("R-023", "Payables aging", "finance", r_ap_aging),
    ("R-024", "GST register", "finance", r_gst), ("R-028", "Journal audit", "finance", r_journal_audit),
    ("R-029", "Stock summary", "inventory", r_stock), ("R-030", "Stock movement", "inventory", r_movements),
    ("R-031", "Stock valuation", "inventory", r_valuation), ("R-033", "Reorder report", "inventory", r_reorder),
    ("R-034", "Purchase order register", "inventory", r_po), ("R-035", "Sales order register", "inventory", r_so),
    ("R-039", "Invoice register", "finance", r_invoice_register), ("R-040", "Payment history", "finance", r_payments),
    ("R-045", "Project status", "projects", r_projects), ("R-047", "Timesheet register", "projects", r_timesheets),
    ("R-050", "Unbilled time", "projects", r_unbilled),
    ("R-052", "Ticket register", "support", r_tickets), ("R-053", "SLA compliance", "support", r_sla), ("R-056", "Customer satisfaction", "support", r_csat),
    ("R-060", "Headcount register", "hr", r_headcount), ("R-061", "Leave register", "hr", r_leaves),
    ("R-062", "Attendance register", "hr", r_attendance), ("R-063", "Payroll register", "hr", r_payroll),
    ("R-064", "Statutory deductions (PF/ESI/PT/TDS)", "hr", r_statutory), ("R-065", "Appraisal ratings", "hr", r_appraisals),
    ("R-074", "User access register", "admin", r_users), ("R-075", "Audit trail", "admin", r_audit),
]
MANAGER_ONLY = {"R-047", "R-050", "R-045"}


def allowed(member, module, rid=""):
    if rid in MANAGER_ONLY and member["role"] == "member":
        return False
    return has_module(member, module)


def catalog_for(member):
    return [{"id": i, "name": n, "module": m} for i, n, m, _ in CATALOG if allowed(member, m, i)]


async def run_report(rid, member, q):
    rep = next((c for c in CATALOG if c[0] == rid), None)
    if not rep:
        raise HTTPException(404, "Report not found")
    if not allowed(member, rep[2], rid):
        raise HTTPException(403, "Not allowed")
    cols, rows, totals = await rep[3](q)
    org = await get_org()
    return {"id": rid, "name": rep[1], "module": rep[2], "columns": cols, "rows": rows,
            "totals": {c: r2(sum(float(r.get(c) or 0) for r in rows)) for c in totals}, "generated_at": now(),
            "currency": org.get("currency", "INR"), "timezone": org.get("timezone", "Asia/Kolkata"), "row_count": len(rows)}


async def dashboard(member):
    role = member["role"]
    out = {"role": role}
    if has_module(member, "crm") or (role == "finance" and "crm" in member["plan_modules"]):
        deals = await _all("deals")
        open_d = [d for d in deals if d["stage"] not in ("closed_won", "closed_lost")]
        out["pipeline_value"] = r2(sum(d["amount"] for d in open_d))
        out["weighted_pipeline"] = r2(sum(d["amount"] * d.get("probability", 0) / 100 for d in open_d))
        out["won_value"] = r2(sum(d["amount"] for d in deals if d["stage"] == "closed_won"))
        stages = ["qualification", "needs_analysis", "proposal", "negotiation", "closed_won"]
        out["deals_by_stage"] = [{"stage": s, "value": r2(sum(d["amount"] for d in deals if d["stage"] == s)),
                                  "count": sum(1 for d in deals if d["stage"] == s)} for s in stages]
        leads = await _all("leads")
        conv = sum(1 for l in leads if l["status"] == "converted")
        out["lead_conversion"] = r2(conv * 100 / len(leads)) if leads else None
        out["open_leads"] = sum(1 for l in leads if l["status"] in ("new", "qualified"))
    if has_module(member, "finance"):
        rows = await _balances({})
        out["revenue"] = r2(sum(r["cr"] - r["dr"] for r in rows if r["_id"].startswith("4")))
        out["expenses"] = r2(sum(r["dr"] - r["cr"] for r in rows if r["_id"].startswith("5")))
        out["bank_balance"] = r2(sum(r["dr"] - r["cr"] for r in rows if r["_id"] == "1010"))
        inv = await _all("invoices", {"status": {"$in": ["posted", "partially_paid", "paid"]}})
        out["receivables"] = r2(sum(i["balance"] for i in inv))
        out["gst_payable"] = r2(sum(r["cr"] - r["dr"] for r in rows if r["_id"] == "2100") - sum(r["dr"] - r["cr"] for r in rows if r["_id"] == "1300"))
        months = {}
        for i in inv:
            k = i["date"][:7]
            months[k] = r2(months.get(k, 0) + i["subtotal"])
        out["revenue_by_month"] = [{"month": k, "revenue": v} for k, v in sorted(months.items())][-6:]
        out["aging"] = {}
        for i in inv:
            if i["balance"] > 0:
                b = _bucket(i.get("due_date"))
                out["aging"][b] = r2(out["aging"].get(b, 0) + i["balance"])
    if has_module(member, "inventory"):
        ss = await stock_summary()
        out["stock_value"] = r2(sum(s["value"] for s in ss))
        out["low_stock"] = sum(1 for s in ss if s["available"] <= s["reorder_level"])
    if has_module(member, "support"):
        tk = await _all("tickets")
        open_t = [t for t in tk if t["status"] in ("open", "pending")]
        out["open_tickets"] = len(open_t)
        out["breached_tickets"] = sum(1 for t in open_t if sla_state(t) == "breached")
        done = [t for t in tk if t.get("resolved_at")]
        out["sla_compliance"] = r2(sum(1 for t in done if sla_state(t) == "met") * 100 / len(done)) if done else None
    if role in {"admin", "operations"} and "projects" in member["plan_modules"]:
        out["active_projects"] = await db.projects.count_documents({"tenant_id": tenant(), "status": "active"})
        out["pending_timesheets"] = await db.timesheets.count_documents({"tenant_id": tenant(), "status": "submitted"})
    if has_module(member, "hr"):
        out["headcount"] = await db.employees.count_documents({"tenant_id": tenant(), "status": "active"})
        out["pending_leaves"] = await db.leave_requests.count_documents({"tenant_id": tenant(), "status": "pending"})
        out["present_today"] = await db.attendance.count_documents({"tenant_id": tenant(), "date": today(), "status": {"$ne": "exception"}})
    out["my_open_tasks"] = await db.tasks.count_documents({"tenant_id": tenant(), "assignee_id": member["user_id"], "status": {"$ne": "done"}})
    flt = {} if role == "admin" else {"approver_role": role}
    out["pending_approvals"] = await db.approvals.count_documents({"tenant_id": tenant(), "status": "pending", **flt})
    out["recent_activity"] = await db.audit_logs.find({"tenant_id": tenant()} if role == "admin" else {"tenant_id": tenant(), "actor_id": member["user_id"]}, {"_id": 0}).sort("at", -1).to_list(8)
    return out
