from datetime import date, datetime, timedelta, timezone

from core import SYSTEM, tenant, db, now
from logic import ACTIONS, SLA_HOURS, insert, move_stock, post_journal, record_payment

LEDGER = [("1000", "Cash in Hand", "asset"), ("1010", "HDFC Bank Current A/c", "asset"), ("1100", "Accounts Receivable", "asset"),
          ("1200", "Inventory", "asset"), ("1300", "GST Input Credit", "asset"), ("2000", "Accounts Payable", "liability"),
          ("2100", "GST Output Payable", "liability"), ("2200", "Salaries Payable", "liability"),
          ("2300", "Statutory Dues Payable (PF/ESI/PT/TDS)", "liability"), ("3000", "Owner's Capital", "equity"), ("4000", "Sales Revenue", "income"),
          ("4100", "Service Revenue", "income"), ("5000", "Cost of Goods Sold", "expense"), ("5100", "Purchases & Expenses", "expense"),
          ("5200", "Salaries & Wages", "expense"), ("5300", "Rent & Utilities", "expense")]

ITEMS = [("TIS-LAP-01", "Dell Latitude 5450 Laptop", "8471", 18, 78500, 64000, 10),
         ("TIS-MON-27", "LG 27\" 4K Monitor", "8528", 18, 24500, 19000, 15),
         ("TIS-SRV-R7", "Rack Server R760 (2U)", "8471", 18, 485000, 410000, 2),
         ("TIS-SW-ERP", "ERP Annual Licence (per seat)", "997331", 18, 18000, 0, 0),
         ("TIS-CBL-C6", "Cat6 Network Cable Box 305m", "8544", 12, 9800, 7200, 20),
         ("TIS-UPS-3K", "APC 3kVA Online UPS", "8504", 18, 62000, 51000, 4)]

ACCOUNTS = [("Infosys Ltd", "29AAACI4798L1ZY", "Bengaluru", "Karnataka", "IT Services"),
            ("Reliance Retail Ltd", "27AABCR1718E1ZZ", "Mumbai", "Maharashtra", "Retail"),
            ("Tata Motors Ltd", "27AAACT2727Q1ZW", "Pune", "Maharashtra", "Automotive"),
            ("Wipro Enterprises", "29AAACW0387R1Z5", "Bengaluru", "Karnataka", "IT Services"),
            ("Apollo Hospitals", "33AAACA5443N1ZP", "Chennai", "Tamil Nadu", "Healthcare")]


def d(days):
    return (date.today() - timedelta(days=days)).isoformat()


async def act(entity, doc, action, body=None):
    fresh = await db[entity].find_one({"id": doc["id"]}, {"_id": 0})
    return await ACTIONS[(entity, action)](fresh, body or {}, SYSTEM)


async def seed():
    if await db.organizations.find_one({"tenant_id": tenant()}):
        return
    m = SYSTEM
    await db.organizations.insert_one({
        "tenant_id": tenant(), "name": "Tricube InnoSoft Technologies LLP", "legal_name": "Tricube InnoSoft Technologies LLP", "gstin": "29AAKFT1234M1Z5",
        "pan": "AAKFT1234M", "state": "Karnataka", "city": "Bengaluru", "address": "4th Floor, Prestige Tech Park, Outer Ring Road, Bengaluru 560103",
        "timezone": "Asia/Kolkata", "currency": "INR", "fiscal_start": "04-01", "books_locked_until": "", "discount_approval_threshold": 10,
        "po_approval_threshold": 100000, "brand_color": "#D97706", "branches": ["Bengaluru HQ", "Mumbai Branch"], "plan": "Enterprise", "seat_limit": 50,
        "status": "active", "created_at": now()})
    for code, name, typ in LEDGER:
        await insert("ledger_accounts", {"code": code, "name": name, "type": typ}, m)
    await post_journal(d(170), "Opening balance - capital introduced", [("1010", 2500000, 0), ("3000", 0, 2500000)], "OPENING", "opening", m)
    blr = await insert("warehouses", {"name": "Bengaluru Central Warehouse", "code": "BLR-01", "city": "Bengaluru", "state": "Karnataka"}, m)
    bom = await insert("warehouses", {"name": "Mumbai Bhiwandi Hub", "code": "BOM-01", "city": "Bhiwandi", "state": "Maharashtra"}, m)
    items = []
    for sku, name, hsn, g, price, cost, reorder in ITEMS:
        it = await insert("items", {"sku": sku, "name": name, "hsn": hsn, "gst_rate": g, "price": price, "cost": cost, "reorder_level": reorder,
                                    "unit": "nos", "track_stock": cost > 0}, m)
        items.append(it)
        if cost:
            await move_stock(it["id"], blr["id"], reorder * 3, "opening", "Opening stock", m)
            await move_stock(it["id"], bom["id"], max(reorder, 2), "opening", "Opening stock", m)
    vendors = [await insert("vendors", {"name": n, "gstin": g, "state": s, "email": e}, m, "active") for n, g, s, e in [
        ("Redington India Ltd", "33AABCR0347P1ZD", "Tamil Nadu", "orders@redington.example"),
        ("Ingram Micro India", "27AAACI1195H1Z2", "Maharashtra", "india@ingram.example"),
        ("Karnataka Power Systems", "29AAGCK2211B1Z9", "Karnataka", "sales@kps.example")]]
    accs = []
    for name, gstin, city, state, ind in ACCOUNTS:
        a = await insert("accounts", {"name": name, "gstin": gstin, "city": city, "state": state, "industry": ind, "owner_name": "Rajesh Menon"}, m)
        accs.append(a)
        await insert("contacts", {"name": f"Procurement Head, {name.split()[0]}", "email": f"procurement@{name.split()[0].lower()}.example",
                                  "phone": "+91 98450 00000", "account_id": a["id"], "consent": True}, m)
    for n, comp, src, email, val in [("Anita Desai", "HDFC Life", "web_form", "anita.desai@hdfclife.example", 950000),
                                     ("Karthik Iyer", "Zoho-free Pvt Ltd", "import", "karthik@zfree.example", 240000),
                                     ("Meera Nair", "Mahindra Logistics", "chat", "meera.nair@mahindra.example", 1800000),
                                     ("Sandeep Gupta", "Bajaj Finserv", "referral", "sandeep.g@bajaj.example", 650000),
                                     ("Priya Raman", "Titan Company", "web_form", "priya.r@titan.example", 420000),
                                     ("Arjun Kapoor", "Apollo Hospitals", "event", "arjun.k@apollo.example", 1200000)]:
        await insert("leads", {"name": n, "company": comp, "source": src, "email": email, "phone": "+91 99000 12345", "consent": True,
                               "expected_value": val, "interest": "ERP rollout"}, m)
    deal_specs = [(0, "Infosys - 120 seat ERP licences", 2160000, "negotiation"), (1, "Reliance Retail - Store IT refresh", 4850000, "proposal"),
                  (2, "Tata Motors - Data centre servers", 2910000, "needs_analysis"), (3, "Wipro - Network cabling", 392000, "qualification"),
                  (4, "Apollo - UPS & power backup", 744000, "proposal")]
    deals = [await insert("deals", {"name": n, "account_id": accs[i]["id"], "amount": v, "stage": s, "close_date": d(-30 - i * 7),
                                    "owner_name": "Rajesh Menon"}, m) for i, n, v, s in deal_specs]
    won = await insert("deals", {"name": "Wipro - Laptop fleet FY27", "account_id": accs[3]["id"], "amount": 1570000, "stage": "negotiation",
                                 "close_date": d(20)}, m)
    await act("deals", won, "win")
    lost = await insert("deals", {"name": "Tata Motors - Monitors", "account_id": accs[2]["id"], "amount": 490000, "stage": "proposal", "close_date": d(40)}, m)
    await act("deals", lost, "lose", {"loss_reason": "Lost on price to competitor"})

    def line(it, qty, disc=0):
        return {"item_id": it["id"], "sku": it["sku"], "description": it["name"], "hsn": it["hsn"], "qty": qty, "rate": it["price"],
                "discount_pct": disc, "gst_rate": it["gst_rate"]}
    q1 = await insert("quotes", {"account_id": accs[0]["id"], "deal_id": deals[0]["id"], "lines": [line(items[3], 120, 8)], "valid_until": d(-15)}, m)
    await act("quotes", q1, "submit")
    q2 = await insert("quotes", {"account_id": accs[1]["id"], "deal_id": deals[1]["id"], "place_of_supply": "Maharashtra",
                                 "lines": [line(items[0], 40, 15), line(items[1], 40, 12)], "valid_until": d(-20)}, m)
    await act("quotes", q2, "submit")
    q3 = await insert("quotes", {"account_id": accs[3]["id"], "deal_id": won["id"], "lines": [line(items[0], 12, 5), line(items[4], 4)]}, m)
    await act("quotes", q3, "submit")
    q3 = await act("quotes", q3, "accept", {"warehouse_id": blr["id"]})
    so = await db.sales_orders.find_one({"id": q3["sales_order_id"]}, {"_id": 0})
    await act("sales_orders", so, "fulfill")
    so = await act("sales_orders", so, "invoice")
    inv = await db.invoices.find_one({"id": so["invoice_id"]}, {"_id": 0})
    await db.invoices.update_one({"id": inv["id"]}, {"$set": {"date": d(12), "due_date": d(-18)}})
    inv = await act("invoices", inv, "post")
    await record_payment({"invoice_id": inv["id"], "amount": 500000, "date": d(5), "mode": "neft", "reference": "UTR HDFC000123"}, m)
    for i, (ai, ago, it, qty, pos) in enumerate([(0, 150, 3, 60, None), (4, 120, 5, 3, "Tamil Nadu"), (2, 95, 1, 25, "Maharashtra"),
                                                  (0, 70, 3, 40, None), (1, 45, 0, 10, "Maharashtra"), (4, 20, 4, 12, "Tamil Nadu")]):
        x = await insert("invoices", {"account_id": accs[ai]["id"], "place_of_supply": pos or "Karnataka", "lines": [line(items[it], qty)],
                                      "date": d(ago), "due_date": d(ago - 30)}, m)
        x = await act("invoices", x, "post")
        if i % 2 == 0:
            await record_payment({"invoice_id": x["id"], "amount": x["total"], "date": d(ago - 20), "mode": "neft", "reference": f"UTR{i}9981"}, m)
    po = await insert("purchase_orders", {"vendor_id": vendors[1]["id"], "place_of_supply": "Maharashtra", "warehouse_id": bom["id"],
                                          "lines": [{**line(items[0], 20), "rate": items[0]["cost"]}, {**line(items[1], 30), "rate": items[1]["cost"]}],
                                          "expected_date": d(-7)}, m)
    await act("purchase_orders", po, "submit")
    po2 = await insert("purchase_orders", {"vendor_id": vendors[2]["id"], "warehouse_id": blr["id"],
                                           "lines": [{**line(items[5], 1), "rate": items[5]["cost"]}]}, m)
    await act("purchase_orders", po2, "submit")
    po2 = await act("purchase_orders", po2, "receive", {"quantities": {"0": 1}})
    po2 = await act("purchase_orders", po2, "bill")
    b = await db.bills.find_one({"id": po2["bill_id"]}, {"_id": 0})
    await act("bills", b, "post")
    await post_journal(d(30), "Office rent - November", [("5300", 185000, 0), ("1010", 0, 185000)], "RENT-NOV", "manual", m)
    await post_journal(d(28), "Salaries - November", [("5200", 640000, 0), ("1010", 0, 640000)], "PAYROLL-NOV", "manual", m)
    prj = await db.projects.find_one({"deal_id": won["id"]}, {"_id": 0})
    await db.projects.update_one({"id": prj["id"]}, {"$set": {"rate": 2800}})
    prj2 = await insert("projects", {"name": "Apollo Hospitals - HMS Integration", "account_id": accs[4]["id"], "budget": 1250000, "rate": 3200,
                                     "start_date": d(40), "end_date": d(-50), "manager_name": "Vikram Malhotra"}, m)
    for i, (t, s) in enumerate([("Discovery workshops", "done"), ("HL7 interface build", "in_progress"), ("UAT with clinical staff", "todo"),
                                ("Go-live & hypercare", "todo"), ("Data migration scripts", "review")]):
        await insert("tasks", {"title": t, "project_id": prj2["id"], "order": i, "due_date": d(-10 * i), "priority": "high" if i == 1 else "medium"}, m, s)
    consultant = {"user_id": "demo-consultant", "user_name": "Ananya Rao (Consultant)"}
    for i in range(6):
        ts = await insert("timesheets", {**consultant, "project_id": prj2["id"], "date": d(14 - i), "hours": 7.5, "billable": True, "rate": 3200,
                                         "notes": ["Interface mapping", "HL7 ADT messages", "Lab results feed", "Code review", "Client call", "UAT prep"][i]}, m)
        if i < 5:
            await act("timesheets", ts, "submit")
        if i < 3:
            await act("timesheets", ts, "approve")
    for subj, ai, pr, st, ago in [("Laptop battery swelling - asset TIS-LAP-0442", 3, "high", "open", 0.2),
                                  ("ERP login failing for 12 users after SSO change", 0, "urgent", "open", 0.5),
                                  ("Request: additional UPS maintenance visit", 4, "low", "pending", 1),
                                  ("Invoice INV copy required with corrected PO no.", 1, "medium", "resolved", 3),
                                  ("Monitor flicker on 4 units", 2, "medium", "open", 2)]:
        t = await insert("tickets", {"subject": subj, "account_id": accs[ai]["id"], "priority": pr, "channel": "email",
                                     "description": f"{subj}. Reported by customer procurement team.", "category": "Hardware" if ai != 0 else "Software"}, m)
        created = datetime.now(timezone.utc) - timedelta(days=ago)
        back = created.date().isoformat()
        fr, res = SLA_HOURS[pr]
        await db.tickets.update_one({"id": t["id"]}, {"$set": {"created_at": created.isoformat(), "status": st,
                                                               "first_response_due": (created + timedelta(hours=fr)).isoformat(),
                                                               "resolution_due": (created + timedelta(hours=res)).isoformat()}})
        if st == "resolved":
            await db.tickets.update_one({"id": t["id"]}, {"$set": {"resolved_at": back + "T09:00:00+00:00", "first_response_at": back + "T05:40:00+00:00",
                                                                     "csat": 5, "csat_comment": "Quick turnaround"}})
    for title, cat, body in [("Resetting ERP SSO credentials", "Software", "1. Open Admin > Users. 2. Choose Reset SSO link. 3. Ask the user to sign in again within 24 hours."),
                             ("Laptop battery safety procedure", "Hardware", "Power off the device immediately, do not charge, and raise an urgent RMA with the asset tag."),
                             ("How GST is applied on invoices", "Billing", "Intra-state supplies carry CGST + SGST (half each). Inter-state supplies carry IGST at the full rate.")]:
        await insert("kb_articles", {"title": title, "category": cat, "body": body}, m)
    for subj, di, due in [("Demo ERP to Infosys IT council", 0, -2), ("Send revised pricing to Reliance", 1, -1), ("Site survey at Tata Pune plant", 2, -5)]:
        await insert("activities", {"subject": subj, "deal_id": deals[di]["id"], "account_id": accs[di]["id"], "due_at": d(due), "type": "meeting"}, m)
