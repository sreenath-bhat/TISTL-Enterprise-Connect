# Iteration 2 retest: timesheet ownership/rate hardening, self-approval guard, journal validation, list param validation,
# invoiced SO edit lock, users admin guard, org settings save, inventory adjust
import uuid
from datetime import datetime, timedelta, timezone

U = uuid.uuid4().hex[:6]
TODAY_IST = (datetime.now(timezone.utc) + timedelta(hours=5, minutes=30)).date().isoformat()


def act(cl, entity, rid, action, body=None):
    return cl.post(f"/v1/{entity}/{rid}/actions/{action}", body or {})


def first(cl, entity, **p):
    r = cl.get(f"/v1/{entity}", params={"limit": 1, **p})
    assert r.status_code == 200, r.text
    return r.json()["items"][0]


class TestTimesheetHardening:
    def test_member_cannot_spoof_user_or_rate(self, c, tokens):
        m, o = c["member"], c["operations"]
        acc = first(c["admin"], "accounts")
        prj = o.post("/v1/projects", {"name": f"TEST_Prj2 {U}", "account_id": acc["id"], "rate": 2000}).json()
        r = m.post("/v1/timesheets", {"project_id": prj["id"], "date": TODAY_IST, "hours": 2, "notes": "TEST_spoof",
                                     "user_id": tokens["sales"]["user_id"], "user_name": "Spoofed", "rate": 99999})
        assert r.status_code == 201, r.text
        ts = r.json()
        assert ts["user_id"] == tokens["member"]["user_id"]
        assert ts["user_name"] != "Spoofed"
        assert ts["rate"] == 0

    def test_member_patch_rate_on_own_draft(self, c):
        # PATCH path: 'rate' is not in PROTECTED -> member may set own billing rate
        m, o = c["member"], c["operations"]
        acc = first(c["admin"], "accounts")
        prj = o.post("/v1/projects", {"name": f"TEST_Prj3 {U}", "account_id": acc["id"]}).json()
        ts = m.post("/v1/timesheets", {"project_id": prj["id"], "date": TODAY_IST, "hours": 1, "notes": "TEST_patch"}).json()
        r = m.patch(f"/v1/timesheets/{ts['id']}", {"rate": 77777})
        assert r.status_code == 200
        assert r.json().get("rate") != 77777, "member could set rate via PATCH"

    def test_ops_cannot_approve_own_admin_can(self, c, tokens):
        o, a = c["operations"], c["admin"]
        acc = first(a, "accounts")
        prj = o.post("/v1/projects", {"name": f"TEST_Prj4 {U}", "account_id": acc["id"], "rate": 1500}).json()
        ts = o.post("/v1/timesheets", {"project_id": prj["id"], "date": TODAY_IST, "hours": 2, "notes": "TEST_own"}).json()
        assert ts["user_id"] == tokens["operations"]["user_id"]
        assert act(o, "timesheets", ts["id"], "submit").status_code == 200
        r = act(o, "timesheets", ts["id"], "approve")
        assert r.status_code == 403
        r = act(a, "timesheets", ts["id"], "approve")
        assert r.status_code == 200 and r.json()["status"] == "approved"
        inv = act(o, "projects", prj["id"], "bill")
        assert inv.status_code == 200, inv.text
        assert inv.json()["subtotal"] == 3000
        assert a.get(f"/v1/timesheets/{ts['id']}").json()["status"] == "billed"

    def test_ops_logs_for_member(self, c, tokens):
        o = c["operations"]
        acc = first(c["admin"], "accounts")
        prj = o.post("/v1/projects", {"name": f"TEST_Prj5 {U}", "account_id": acc["id"]}).json()
        r = o.post("/v1/timesheets", {"project_id": prj["id"], "date": TODAY_IST, "hours": 1, "notes": "TEST_for",
                                     "user_id": tokens["member"]["user_id"], "user_name": "Member X", "rate": 1200})
        assert r.status_code == 201 and r.json()["user_id"] == tokens["member"]["user_id"] and r.json()["rate"] == 1200


class TestValidation:
    def test_journal_line_without_account_422(self, c):
        r = c["finance"].post("/v1/journals", {"date": TODAY_IST, "memo": f"TEST_noacct {U}",
                                               "lines": [{"account_code": "5300", "debit": 5, "credit": 0}, {"account_code": "", "debit": 0, "credit": 5}]})
        assert r.status_code == 422

    def test_limit_abc_422_empty_sort_ok(self, c):
        assert c["admin"].get("/v1/leads", params={"limit": "abc"}).status_code == 422
        r = c["admin"].get("/v1/leads", params={"sort": ""})
        assert r.status_code == 200 and "items" in r.json()
        assert c["admin"].get("/v1/leads", params={"sort": "$where"}).status_code == 422

    def test_invoiced_so_not_editable(self, c):
        a = c["admin"]
        acc = first(a, "accounts")
        so = a.post("/v1/sales_orders", {"account_id": acc["id"], "lines": [{"description": "TEST_svc", "qty": 1, "rate": 100, "gst_rate": 18}]}).json()
        assert act(a, "sales_orders", so["id"], "invoice").status_code == 200
        r = a.patch(f"/v1/sales_orders/{so['id']}", {"notes": "TEST_edit"})
        assert r.status_code == 409

    def test_doc_default_date_ist(self, c):
        a = c["admin"]
        acc = first(a, "accounts")
        so = a.post("/v1/sales_orders", {"account_id": acc["id"], "lines": [{"description": "TEST_d", "qty": 1, "rate": 1, "gst_rate": 0}]}).json()
        assert so["date"] == TODAY_IST, f"{so['date']} vs IST {TODAY_IST}"


class TestAdminAndInventory:
    def test_users_role_change_and_revoke_restore(self, c, tokens):
        a = c["admin"]
        d = a.get("/users").json()
        assert "admin" in d["roles"]
        sup = tokens["support"]["user_id"]
        r = a.post(f"/users/{tokens['admin']['user_id']}/revoke")
        assert r.status_code == 409
        # NOTE: do not demote the admin test user - real ADMIN_EMAIL user now exists, so the last-admin guard won't fire
        try:
            assert a.patch(f"/users/{sup}/role", {"role": "member"}).json()["role"] == "member"
            u = next(x for x in a.get("/users").json()["users"] if x["user_id"] == sup)
            assert u["role"] == "member"
            assert a.post(f"/users/{sup}/revoke").status_code == 200
            assert next(x for x in a.get("/users").json()["users"] if x["user_id"] == sup)["status"] == "revoked"
            assert c["support"].get("/me").status_code in (401, 403)
        finally:
            a.post(f"/users/{sup}/restore")
            a.patch(f"/users/{sup}/role", {"role": "support"})
        assert c["support"].get("/me").json()["user"]["role"] == "support"

    def test_org_threshold_save(self, c):
        a = c["admin"]
        old = a.get("/organization").json().get("discount_approval_threshold", 10)
        try:
            r = a.patch("/organization", {"discount_approval_threshold": 12})
            assert r.status_code == 200 and r.json()["discount_approval_threshold"] == 12
            assert c["finance"].patch("/organization", {"discount_approval_threshold": 50}).status_code == 403
        finally:
            a.patch("/organization", {"discount_approval_threshold": old})

    def test_stock_adjust(self, c):
        o = c["operations"]
        rows = o.get("/inventory/stock").json()
        row = next(r for r in rows if r.get("item_id") and r.get("warehouse_id"))
        r = o.post("/inventory/adjust", {"item_id": row["item_id"], "warehouse_id": row["warehouse_id"], "qty": 2, "reason": f"TEST_adj {U}"})
        assert r.status_code == 200
        assert o.post("/inventory/adjust", {"item_id": row["item_id"], "warehouse_id": row["warehouse_id"], "qty": -10**9, "reason": "TEST"}).status_code == 422
        assert o.post("/inventory/adjust", {"item_id": row["item_id"], "warehouse_id": row["warehouse_id"], "qty": 1, "reason": " "}).status_code == 422
        assert c["sales"].post("/inventory/adjust", {"item_id": row["item_id"], "warehouse_id": row["warehouse_id"], "qty": 1, "reason": "x"}).status_code == 403
        r = o.post("/inventory/adjust", {"item_id": row["item_id"], "warehouse_id": row["warehouse_id"], "qty": -2, "reason": f"TEST_adj undo {U}"})
        assert r.status_code == 200
