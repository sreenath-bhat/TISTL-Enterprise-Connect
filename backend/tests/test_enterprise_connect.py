# Enterprise Connect end-to-end API regression (RBAC, CRM, quotes, SO, invoices, PO, journals, projects, tickets, reports, admin)
import uuid
from datetime import date

import pytest

U = uuid.uuid4().hex[:6]


def items(cl, entity, **params):
    r = cl.get(f"/v1/{entity}", params=params)
    assert r.status_code == 200, r.text
    return r.json()["items"]


def act(cl, entity, rid, action, body=None):
    return cl.post(f"/v1/{entity}/{rid}/actions/{action}", body or {})


# ---------- RBAC ----------
class TestRBAC:
    def test_no_token_401(self, c):
        assert c["anon"].get("/v1/leads").status_code in (401, 403)
        assert c["anon"].get("/me").status_code in (401, 403)

    def test_admin_modules(self, c):
        me = c["admin"].get("/me").json()
        assert set(me["modules"]) >= {"crm", "finance", "inventory", "projects", "support", "admin"}
        assert me["user"]["role"] == "admin"

    @pytest.mark.parametrize("role,ok,denied", [
        ("sales", ["leads", "deals", "quotes", "items"], ["invoices_w", "journals", "tickets", "projects", "bills"]),
        ("finance", ["invoices", "journals", "items", "purchase_orders", "bills"], ["leads", "tickets"]),
        ("member", ["timesheets", "tasks", "projects", "tickets"], ["leads", "invoices", "journals", "purchase_orders"]),
    ])
    def test_role_matrix(self, c, role, ok, denied):
        cl = c[role]
        assert cl.get("/me").json()["user"]["role"] == role
        for e in ok:
            assert cl.get(f"/v1/{e}").status_code == 200, (role, e)
        for e in denied:
            if e.endswith("_w"):
                assert cl.post(f"/v1/{e[:-2]}", {"account_id": "x"}).status_code == 403
            else:
                assert cl.get(f"/v1/{e}").status_code == 403, (role, e)

    def test_sales_cannot_write_items(self, c):
        assert c["sales"].post("/v1/items", {"sku": "X", "name": "X"}).status_code == 403

    def test_member_cannot_create_project(self, c):
        assert c["member"].post("/v1/projects", {"name": "TEST_x"}).status_code == 403

    def test_users_admin_only(self, c):
        assert c["sales"].get("/users").status_code == 403
        assert c["admin"].get("/users").status_code == 200


# ---------- CRM ----------
class TestLeads:
    def test_lead_dup_qualify_convert_conflict(self, c):
        cl = c["sales"]
        email = f"test_{U}@example.com"
        r = cl.post("/v1/leads", {"name": f"TEST_Lead {U}", "source": "web_form", "email": email, "company": "Infosys Ltd"})
        assert r.status_code == 201, r.text
        l1 = r.json()
        assert l1["duplicate_of"] is None and l1["number"].startswith("LD-")
        l2 = cl.post("/v1/leads", {"name": f"TEST_Lead2 {U}", "source": "web_form", "email": email.upper(), "company": "Infosys Ltd"}).json()
        assert l2["duplicate_of"] == l1["number"]
        q = act(cl, "leads", l1["id"], "qualify")
        assert q.status_code == 200 and q.json()["status"] == "qualified"
        conv = act(cl, "leads", l1["id"], "convert")
        assert conv.status_code == 409, conv.text
        conv = act(cl, "leads", l1["id"], "convert", {"use_existing": True})
        assert conv.status_code == 200, conv.text
        d = conv.json()
        assert d["status"] == "converted" and d["account_id"] and d["contact_id"] and d["deal_id"]
        acc = cl.get(f"/v1/accounts/{d['account_id']}").json()
        assert acc["name"] == "Infosys Ltd"
        assert cl.get(f"/v1/deals/{d['deal_id']}").status_code == 200
        assert act(cl, "leads", l1["id"], "convert", {"use_existing": True}).status_code == 409

    def test_lead_required(self, c):
        assert c["sales"].post("/v1/leads", {"name": "TEST_x"}).status_code == 422


class TestDeals:
    def test_stage_win_lose(self, c):
        cl = c["sales"]
        acc = items(cl, "accounts", limit=1)[0]
        d = cl.post("/v1/deals", {"name": f"TEST_Deal {U}", "account_id": acc["id"], "amount": 500000}).json()
        r = cl.patch(f"/v1/deals/{d['id']}", {"stage": "proposal"})
        assert r.status_code == 200 and r.json()["probability"] == 60
        assert cl.patch(f"/v1/deals/{d['id']}", {"stage": "closed_won"}).status_code == 422
        w = act(cl, "deals", d["id"], "win")
        assert w.status_code == 200, w.text
        pid = w.json()["project_id"]
        w2 = act(cl, "deals", d["id"], "win")
        assert w2.status_code == 200 and w2.json()["project_id"] == pid
        prjs = items(c["admin"], "projects", deal_id=d["id"])
        assert len(prjs) == 1
        tasks = items(c["admin"], "tasks", project_id=pid)
        assert len(tasks) == 4
        d2 = cl.post("/v1/deals", {"name": f"TEST_Deal lose {U}", "account_id": acc["id"], "amount": 1000}).json()
        assert act(cl, "deals", d2["id"], "lose").status_code == 422
        r = act(cl, "deals", d2["id"], "lose", {"loss_reason": "Price"})
        assert r.status_code == 200 and r.json()["stage"] == "closed_lost"


# ---------- Quotes / SO / Invoices ----------
@pytest.fixture(scope="module")
def ctx(c):
    a = c["admin"]
    its = [i for i in items(a, "items", limit=100) if i.get("track_stock", True) and i.get("cost", 0) > 0]
    whs = items(a, "warehouses")
    accs = items(a, "accounts", limit=50)
    vendors = items(a, "vendors")
    stock = a.get("/inventory/stock").json()
    return {"item": its[0], "wh": whs[0], "acc": accs[0], "vendor": next(v for v in vendors if v.get("status") == "active"), "stock": stock, "whs": whs}


class TestQuotes:
    def test_gst_intra_inter(self, c, ctx):
        cl = c["sales"]
        line = {"item_id": ctx["item"]["id"], "description": "x", "qty": 2, "rate": 1000, "discount_pct": 5, "gst_rate": 18}
        q = cl.post("/v1/quotes", {"account_id": ctx["acc"]["id"], "place_of_supply": "Karnataka", "lines": [line]}).json()
        assert q["subtotal"] == 1900 and q["cgst"] == 171 and q["sgst"] == 171 and q["igst"] == 0 and q["total"] == 2242
        q2 = cl.post("/v1/quotes", {"account_id": ctx["acc"]["id"], "place_of_supply": "Maharashtra", "lines": [line]}).json()
        assert q2["igst"] == 342 and q2["cgst"] == 0 and q2["supply_type"] == "inter"
        assert cl.post("/v1/quotes", {"account_id": ctx["acc"]["id"], "lines": [{**line, "gst_rate": 7}]}).status_code == 422

    def test_quote_approval_accept_flow(self, c, ctx):
        cl = c["sales"]
        line = {"item_id": ctx["item"]["id"], "description": "x", "qty": 1, "rate": 1000, "discount_pct": 15, "gst_rate": 18}
        q = cl.post("/v1/quotes", {"account_id": ctx["acc"]["id"], "lines": [line]}).json()
        s = act(cl, "quotes", q["id"], "submit")
        assert s.status_code == 200 and s.json()["status"] == "pending_approval"
        aps = [x for x in c["admin"].get("/approvals").json() if x["record_id"] == q["id"]]
        assert len(aps) == 1
        assert c["sales"].post(f"/approvals/{aps[0]['id']}/approve", {"comment": ""}).status_code == 403
        assert c["admin"].post(f"/approvals/{aps[0]['id']}/reject", {"comment": ""}).status_code == 422
        r = c["admin"].post(f"/approvals/{aps[0]['id']}/approve", {"comment": "ok"})
        assert r.status_code == 200, r.text
        assert cl.get(f"/v1/quotes/{q['id']}").json()["status"] == "approved"
        acc = act(cl, "quotes", q["id"], "accept")
        assert acc.status_code == 200 and acc.json()["status"] == "accepted" and acc.json()["sales_order_id"]
        assert cl.patch(f"/v1/quotes/{q['id']}", {"notes": "x"}).status_code == 409
        so = c["admin"].get(f"/v1/sales_orders/{acc.json()['sales_order_id']}").json()
        assert so["quote_id"] == q["id"] and so["total"] == acc.json()["total"]

    def test_low_discount_auto_approved(self, c, ctx):
        line = {"item_id": ctx["item"]["id"], "description": "x", "qty": 1, "rate": 1000, "discount_pct": 5, "gst_rate": 18}
        q = c["sales"].post("/v1/quotes", {"account_id": ctx["acc"]["id"], "lines": [line]}).json()
        assert act(c["sales"], "quotes", q["id"], "submit").json()["status"] == "approved"


class TestOrderToCash:
    def test_so_fulfill_invoice_payment(self, c, ctx):
        a, f = c["admin"], c["finance"]
        it, wh = ctx["item"], ctx["wh"]
        before = next((r for r in ctx["stock"] if r.get("item_id") == it["id"] and r.get("warehouse_id") == wh["id"]), None)
        so = a.post("/v1/sales_orders", {"account_id": ctx["acc"]["id"], "warehouse_id": wh["id"],
                                         "lines": [{"item_id": it["id"], "sku": it["sku"], "qty": 1, "rate": 5000, "gst_rate": 18}]}).json()
        big = a.post("/v1/sales_orders", {"account_id": ctx["acc"]["id"], "warehouse_id": wh["id"],
                                          "lines": [{"item_id": it["id"], "sku": it["sku"], "qty": 999999, "rate": 1, "gst_rate": 18}]}).json()
        r = act(a, "sales_orders", big["id"], "fulfill")
        assert r.status_code == 422 and "Insufficient" in r.text
        r = act(a, "sales_orders", so["id"], "fulfill")
        assert r.status_code == 200, r.text
        after = next((r for r in a.get("/inventory/stock").json() if r.get("item_id") == it["id"] and r.get("warehouse_id") == wh["id"]), None)
        if before and after:
            key = next(k for k in ("on_hand", "qty", "quantity") if k in after)
            assert after[key] == before[key] - 1
        inv = act(a, "sales_orders", so["id"], "invoice")
        assert inv.status_code == 200
        assert act(a, "sales_orders", so["id"], "invoice").status_code == 409
        inv_id = inv.json()["invoice_id"]
        p = act(f, "invoices", inv_id, "post")
        assert p.status_code == 200 and p.json()["journal_id"]
        j = f.get(f"/v1/journals/{p.json()['journal_id']}").json()
        assert j["total_debit"] == j["total_credit"] == p.json()["total"]
        total = p.json()["total"]
        key = f"TEST_{uuid.uuid4().hex}"
        r1 = f.post("/v1/payments", {"invoice_id": inv_id, "amount": 1000}, headers={"Idempotency-Key": key})
        assert r1.status_code == 201, r1.text
        r2 = f.post("/v1/payments", {"invoice_id": inv_id, "amount": 1000}, headers={"Idempotency-Key": key})
        assert r2.json()["id"] == r1.json()["id"]
        iv = f.get(f"/v1/invoices/{inv_id}").json()
        assert iv["status"] == "partially_paid" and iv["balance"] == round(total - 1000, 2)
        assert f.post("/v1/payments", {"invoice_id": inv_id, "amount": total}).status_code == 422
        r3 = f.post("/v1/payments", {"invoice_id": inv_id, "amount": iv["balance"]})
        assert r3.status_code == 201
        assert f.get(f"/v1/invoices/{inv_id}").json()["status"] == "paid"

    def test_sales_cannot_pay(self, c):
        assert c["sales"].post("/v1/payments", {"invoice_id": "x", "amount": 1}).status_code == 403


class TestProcureToPay:
    def test_po_flow(self, c, ctx):
        a, f, o = c["admin"], c["finance"], c["operations"]
        it, wh = ctx["item"], ctx["wh"]
        po = o.post("/v1/purchase_orders", {"vendor_id": ctx["vendor"]["id"], "warehouse_id": wh["id"],
                                            "lines": [{"item_id": it["id"], "sku": it["sku"], "qty": 10, "rate": 20000, "gst_rate": 18}]})
        assert po.status_code == 201, po.text
        po = po.json()
        s = act(o, "purchase_orders", po["id"], "submit")
        assert s.json()["status"] == "pending_approval"
        ap = [x for x in f.get("/approvals").json() if x["record_id"] == po["id"]][0]
        assert c["sales"].post(f"/approvals/{ap['id']}/approve", {"comment": ""}).status_code == 403
        assert f.post(f"/approvals/{ap['id']}/approve", {"comment": ""}).status_code == 200
        assert act(o, "purchase_orders", po["id"], "bill").status_code == 409
        assert act(o, "purchase_orders", po["id"], "receive", {"quantities": {"0": 11}}).status_code == 422
        r = act(o, "purchase_orders", po["id"], "receive", {"quantities": {"0": 4}})
        assert r.status_code == 200 and r.json()["status"] == "partially_received"
        b = act(o, "purchase_orders", po["id"], "bill")
        assert b.status_code == 200, b.text
        bill = f.get(f"/v1/bills/{b.json()['bill_id']}").json()
        assert bill["lines"][0]["qty"] == 4 and bill["subtotal"] == 80000
        bp = act(f, "bills", bill["id"], "post")
        assert bp.status_code == 200 and bp.json()["status"] == "posted"


class TestJournals:
    def test_journal_balance_post_reverse_lock(self, c):
        f, a = c["finance"], c["admin"]
        lines = [{"account_code": "5300", "debit": 1000, "credit": 0}, {"account_code": "1010", "debit": 0, "credit": 900}]
        j = f.post("/v1/journals", {"date": date.today().isoformat(), "memo": f"TEST_jv {U}", "lines": lines}).json()
        assert act(f, "journals", j["id"], "post").status_code == 422
        lines[1]["credit"] = 1000
        assert f.patch(f"/v1/journals/{j['id']}", {"lines": lines}).status_code == 200
        p = act(f, "journals", j["id"], "post")
        assert p.status_code == 200 and p.json()["status"] == "posted"
        rv = act(f, "journals", j["id"], "reverse")
        assert rv.status_code == 200 and rv.json()["reversed_by"]
        assert act(f, "journals", j["id"], "reverse").status_code == 409
        org = a.get("/organization").json()
        old = org.get("books_locked_until", "")
        a.patch("/organization", {"books_locked_until": "2025-12-31"})
        try:
            j2 = f.post("/v1/journals", {"date": "2025-06-01", "memo": f"TEST_locked {U}",
                                         "lines": [{"account_code": "5300", "debit": 10, "credit": 0}, {"account_code": "1010", "debit": 0, "credit": 10}]}).json()
            r = act(f, "journals", j2["id"], "post")
            assert r.status_code == 422 and "locked" in r.text.lower()
        finally:
            a.patch("/organization", {"books_locked_until": old})

    def test_journal_missing_account_code(self, c):
        r = c["finance"].post("/v1/journals", {"date": "2026-01-01", "memo": "TEST_bad", "lines": [{"debit": 1}]})
        assert r.status_code == 422, f"got {r.status_code}"


class TestProjects:
    def test_timesheet_bill(self, c):
        a, m, o = c["admin"], c["member"], c["operations"]
        acc = items(a, "accounts", limit=1)[0]
        prj = o.post("/v1/projects", {"name": f"TEST_Prj {U}", "account_id": acc["id"], "rate": 2000}).json()
        t = o.post("/v1/tasks", {"title": "TEST_task", "project_id": prj["id"]}).json()
        assert m.patch(f"/v1/tasks/{t['id']}", {"status": "in_progress"}).json()["status"] == "in_progress"
        ts = m.post("/v1/timesheets", {"project_id": prj["id"], "date": date.today().isoformat(), "hours": 3, "notes": "TEST"}).json()
        ts2 = m.post("/v1/timesheets", {"project_id": prj["id"], "date": date.today().isoformat(), "hours": 1, "notes": "TEST"}).json()
        assert act(m, "timesheets", ts["id"], "submit").json()["status"] == "submitted"
        act(m, "timesheets", ts2["id"], "submit")
        assert act(m, "timesheets", ts["id"], "approve").status_code == 403
        assert act(o, "timesheets", ts["id"], "approve").json()["status"] == "approved"
        assert act(o, "timesheets", ts2["id"], "reject", {"reason": "x"}).json()["status"] == "rejected"
        inv = act(o, "projects", prj["id"], "bill")
        assert inv.status_code == 200, inv.text
        assert inv.json()["subtotal"] == 6000 and inv.json()["status"] == "draft"
        assert act(o, "projects", prj["id"], "bill").status_code == 422
        assert a.get(f"/v1/timesheets/{ts['id']}").json()["status"] == "billed"


class TestTickets:
    def test_ticket_flow(self, c):
        m, s = c["member"], c["support"]
        t = m.post("/v1/tickets", {"subject": f"TEST_ticket {U}", "priority": "high"}).json()
        assert t["first_response_due"] and t["number"].startswith("TKT")
        assert act(m, "tickets", t["id"], "reply", {"message": "hidden", "internal": True}).status_code == 403
        assert act(s, "tickets", t["id"], "reply", {"message": "internal note", "internal": True}).status_code == 200
        r = act(s, "tickets", t["id"], "reply", {"message": "public reply"})
        assert r.status_code == 200 and r.json()["first_response_at"]
        th = m.get(f"/v1/tickets/{t['id']}").json()["thread"]
        assert all(not x["internal"] for x in th) and len(th) == 1
        assert act(s, "tickets", t["id"], "resolve").json()["status"] == "resolved"
        assert act(m, "tickets", t["id"], "rate", {"rating": 5}).json()["csat"] == 5
        assert act(m, "tickets", t["id"], "reopen").status_code == 422
        assert act(m, "tickets", t["id"], "reopen", {"reason": "still broken"}).json()["status"] == "open"
        others = [x for x in items(m, "tickets") if x["created_by"] != m.get("/me").json()["user"]["user_id"]]
        assert others == []


class TestReports:
    def test_catalog_and_reports(self, c):
        a = c["admin"]
        cat = a.get("/reports").json()
        assert len(cat) >= 25
        for r in cat:
            res = a.get(f"/reports/{r['id']}")
            assert res.status_code == 200, (r["id"], res.text[:200])
        tb = a.get("/reports/R-019").json()
        assert abs(tb["totals"]["debit"] - tb["totals"]["credit"]) < 0.01
        assert abs(tb["totals"]["closing_debit"] - tb["totals"]["closing_credit"]) < 0.01
        assert a.get("/reports/R-019", params={"from": "2026-01-01", "to": "2026-12-31"}).status_code == 200

    def test_report_rbac(self, c):
        assert c["sales"].get("/reports/R-019").status_code == 403
        assert c["member"].get("/reports/R-050").status_code == 403


class TestAdmin:
    def test_last_admin_and_role_change(self, c, tokens):
        a = c["admin"]
        users = a.get("/users").json()["users"]
        admins = [u for u in users if u["role"] == "admin" and u.get("status") != "revoked"]
        if len(admins) == 1:
            assert a.patch(f"/users/{admins[0]['user_id']}/role", {"role": "finance"}).status_code == 409
        assert a.post(f"/users/{tokens['admin']['user_id']}/revoke").status_code == 409

    def test_org_save(self, c):
        a = c["admin"]
        org = a.get("/organization").json()
        r = a.patch("/organization", {"city": org.get("city")})
        assert r.status_code == 200 and r.json()["city"] == org.get("city")
        assert c["finance"].patch("/organization", {"city": "X"}).status_code == 403

    def test_search_dashboard(self, c):
        r = c["admin"].get("/search", params={"q": "Infosys"})
        assert r.status_code == 200 and len(r.json()) > 0
        assert c["member"].get("/search", params={"q": "Infosys"}).status_code == 200
        assert all(x["entity"] not in {"leads", "invoices"} for x in c["member"].get("/search", params={"q": "in"}).json())
        for role in ["admin", "finance", "sales", "member", "support", "operations"]:
            assert c[role].get("/dashboard").status_code == 200, role
