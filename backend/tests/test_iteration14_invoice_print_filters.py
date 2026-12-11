# Iteration 14 over HTTP: invoice PO number + ship-to (create/patch/SO->invoice), org invoice-print & bank settings validation,
# generic list sort + f_ filters + date range, blocked sensitive filters, access scoping with filters.
# Run: pytest tests/test_iteration14_invoice_print_filters.py -n 0 -v
import os
import sys
import uuid
from datetime import date

import pytest
from dotenv import load_dotenv

sys.path.insert(0, os.path.dirname(__file__))
from conftest import BASE  # noqa: E402,F401

load_dotenv("/app/backend/.env")
from pymongo import MongoClient  # noqa: E402

MDB = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
T = "tistl-demo"
U = uuid.uuid4().hex[:6]
S = {}
CREATED = {k: [] for k in ("accounts", "invoices", "sales_orders", "approval_delegations")}
ORG_KEYS = ("bank_account_name", "bank_name", "bank_account_number", "bank_ifsc", "bank_branch", "upi_id", "signatory_name",
            "signatory_designation", "signature_file_id", "invoice_terms", "invoice_show_logo", "invoice_show_ship_to",
            "invoice_show_discount", "invoice_show_bank", "invoice_show_signatory")
LINE = {"description": "TEST_ widget", "hsn": "8471", "qty": 2, "rate": 55000, "discount_pct": 10, "gst_rate": 18}


@pytest.fixture(scope="module", autouse=True)
def cleanup():
    org = MDB.organizations.find_one({"tenant_id": T}) or {}
    saved = {k: org.get(k) for k in ORG_KEYS}
    yield
    for coll, lst in CREATED.items():
        if lst:
            if coll != "accounts":
                MDB[coll].delete_many({"tenant_id": T, "id": {"$in": lst}})
    upd = {"$set": {k: v for k, v in saved.items() if v is not None}, "$unset": {k: "" for k, v in saved.items() if v is None}}
    MDB.organizations.update_one({"tenant_id": T}, {k: v for k, v in upd.items() if v})


def mk(cl, entity, body):
    r = cl.post(f"/v1/{entity}", body)
    assert r.status_code in (200, 201), (entity, r.status_code, r.text)
    CREATED[entity].append(r.json()["id"])
    return r.json()


# ---------- Invoice PO number + ship-to ----------
class TestInvoicePoShip:
    def test_create_invoice_with_po_ship(self, c):
        a = mk(c["admin"], "accounts", {"name": f"TEST_Acc {U}", "state": "Karnataka", "gstin": "29AAACT1234A1Z5", "address": "1 MG Road", "city": "Bengaluru"})
        S["acc"] = a["id"]
        inv = mk(c["finance"], "invoices", {"account_id": a["id"], "place_of_supply": "Karnataka", "date": date.today().isoformat(), "lines": [LINE],
                                            "customer_po_number": f"PO-{U}", "customer_po_date": "2026-12-01", "ship_to_name": "TEST_Warehouse",
                                            "ship_to_address": "Plot 9, Peenya", "ship_to_gstin": "29AAACT1234A1Z5", "ship_to_state": "Karnataka"})
        S["inv"] = inv["id"]
        g = c["finance"].get(f"/v1/invoices/{inv['id']}").json()
        assert g["customer_po_number"] == f"PO-{U}" and g["customer_po_date"] == "2026-12-01"
        assert g["ship_to_name"] == "TEST_Warehouse" and g["ship_to_address"] == "Plot 9, Peenya" and g["ship_to_state"] == "Karnataka"
        assert g["status"] == "draft"
        # 2*55000*0.9=99000 + 18% = 116820
        assert abs(g["total"] - 116820) < 0.01, g["total"]

    def test_patch_draft_po(self, c):
        r = c["finance"].patch(f"/v1/invoices/{S['inv']}", {"customer_po_number": f"PO2-{U}", "ship_to_name": ""})
        assert r.status_code == 200, r.text
        g = c["finance"].get(f"/v1/invoices/{S['inv']}").json()
        assert g["customer_po_number"] == f"PO2-{U}" and g["ship_to_name"] == ""

    def test_so_invoice_copies_po_ship(self, c):
        so = mk(c["admin"], "sales_orders", {"account_id": S["acc"], "place_of_supply": "Karnataka", "date": date.today().isoformat(), "lines": [LINE],
                                             "customer_po_number": f"SOPO-{U}", "customer_po_date": "2026-11-30", "ship_to_name": "TEST_Site",
                                             "ship_to_address": "Whitefield", "ship_to_state": "Karnataka", "ship_to_gstin": "29AAACT1234A1Z5"})
        st = c["admin"].get(f"/v1/sales_orders/{so['id']}").json()["status"]
        r = c["finance"].post(f"/v1/sales_orders/{so['id']}/actions/invoice", {})
        if r.status_code == 403:
            r = c["admin"].post(f"/v1/sales_orders/{so['id']}/actions/invoice", {})
        assert r.status_code == 200, (st, r.text)
        iid = c["admin"].get(f"/v1/sales_orders/{so['id']}").json()["invoice_id"]
        CREATED["invoices"].append(iid)
        inv = c["admin"].get(f"/v1/invoices/{iid}").json()
        assert inv["customer_po_number"] == f"SOPO-{U}" and inv["customer_po_date"] == "2026-11-30"
        assert inv["ship_to_name"] == "TEST_Site" and inv["ship_to_address"] == "Whitefield" and inv["ship_to_gstin"] == "29AAACT1234A1Z5"


# ---------- Org invoice print & bank settings ----------
class TestOrgPrintSettings:
    def test_non_admin_forbidden(self, c):
        assert c["finance"].patch("/organization", {"bank_name": "X"}).status_code == 403
        assert c["member"].patch("/organization", {"invoice_show_bank": False}).status_code == 403

    @pytest.mark.parametrize("ifsc", ["HDFC1234567", "HDF0001234", "hdfc00012345"])
    def test_bad_ifsc(self, c, ifsc):
        assert c["admin"].patch("/organization", {"bank_ifsc": ifsc}).status_code == 422

    @pytest.mark.parametrize("acc", ["12345", "1234567890123456789", "12AB3456"])
    def test_bad_account(self, c, acc):
        assert c["admin"].patch("/organization", {"bank_account_number": acc}).status_code == 422

    def test_valid_save_and_normalise(self, c):
        r = c["admin"].patch("/organization", {"bank_ifsc": " icic0001234 ", "bank_account_number": "123456789012", "signatory_designation": "TEST_Partner"})
        assert r.status_code == 200, r.text
        o = c["admin"].get("/organization").json()
        assert o["bank_ifsc"] == "ICIC0001234" and o["bank_account_number"] == "123456789012" and o["signatory_designation"] == "TEST_Partner"

    def test_signature_must_be_image(self, c):
        assert c["admin"].patch("/organization", {"signature_file_id": "nope-" + U}).status_code == 422

    def test_print_flags_bool(self, c):
        r = c["admin"].patch("/organization", {"invoice_show_discount": False, "invoice_show_bank": 0})
        assert r.status_code == 200
        o = c["admin"].get("/organization").json()
        assert o["invoice_show_discount"] is False and o["invoice_show_bank"] is False
        c["admin"].patch("/organization", {"invoice_show_discount": True, "invoice_show_bank": True})

    def test_print_flag_string_false(self, c):
        # A JSON string "false" should not be coerced to True
        c["admin"].patch("/organization", {"invoice_show_logo": "false"})
        o = c["admin"].get("/organization").json()
        c["admin"].patch("/organization", {"invoice_show_logo": True})
        assert o["invoice_show_logo"] is False, "bool('false') -> True"


# ---------- Generic list sort / filters ----------
class TestListFilters:
    def test_sort_items_name(self, c):
        a = [i["name"] for i in c["admin"].get("/v1/items?sort=name&limit=500").json()["items"]]
        d = [i["name"] for i in c["admin"].get("/v1/items?sort=-name&limit=500").json()["items"]]
        assert a == sorted(a) and d == sorted(d, reverse=True) and len(a) > 1

    def test_invalid_sort(self, c):
        assert c["admin"].get("/v1/items?sort=name;drop").status_code == 422

    def test_filter_accounts_state(self, c):
        d = c["admin"].get("/v1/accounts?f_state=Karnataka&limit=500").json()
        assert d["total"] >= 1 and all(x.get("state") == "Karnataka" for x in d["items"])

    def test_filter_ledger_type(self, c):
        d = c["finance"].get("/v1/ledger_accounts?f_type=asset&limit=500").json()
        assert d["total"] >= 1 and all(x["type"] == "asset" for x in d["items"])

    def test_filter_vendors_combined_with_status(self, c):
        d = c["admin"].get("/v1/vendors?f_state=Karnataka&status=approved&limit=500").json()
        assert all(x.get("state") == "Karnataka" and x["status"] == "approved" for x in d["items"])

    def test_filter_items_gst_rate_numeric(self, c):
        # UI filter-gst_rate on items sends f_gst_rate=18 (string), items store numbers
        all18 = [i for i in c["admin"].get("/v1/items?limit=500").json()["items"] if i.get("gst_rate") == 18]
        d = c["admin"].get("/v1/items?f_gst_rate=18&limit=500").json()
        assert d["total"] == len(all18), f"f_gst_rate=18 returned {d['total']}, expected {len(all18)}"

    def test_boolean_filter(self, c):
        t = c["admin"].get("/v1/tasks?f_billable=true&limit=500").json()
        assert all(x.get("billable") is True for x in t["items"])

    def test_date_range_invoices(self, c):
        today = date.today().isoformat()
        d = c["finance"].get(f"/v1/invoices?date_from={today}&date_to={today}&date_field=date&limit=500").json()
        assert S["inv"] in [x["id"] for x in d["items"]] and all(x["date"] == today for x in d["items"])
        d2 = c["finance"].get("/v1/invoices?date_from=2000-01-01&date_to=2000-01-02&date_field=date").json()
        assert d2["total"] == 0

    def test_date_range_created_at(self, c):
        today = date.today().isoformat()
        d = c["admin"].get(f"/v1/accounts?date_from={today}&date_to={today}&limit=500").json()
        assert S["acc"] in [x["id"] for x in d["items"]]

    @pytest.mark.parametrize("entity,f", [("employees", "salary"), ("employees", "pan"), ("employees", "bank_account_number"), ("tickets", "internal_notes")])
    def test_blocked_filters_ignored(self, c, entity, f):
        base = c["admin"].get(f"/v1/{entity}?limit=1").json()["total"]
        d = c["admin"].get(f"/v1/{entity}?f_{f}=zzz_nomatch&limit=1").json()
        assert d["total"] == base

    def test_member_scope_with_filter(self, c):
        me = c["member"].get("/me").json()["user"]
        d = c["member"].get("/v1/timesheets?f_status=draft&limit=500").json()
        adm = c["admin"].get("/v1/timesheets?f_status=draft&limit=500").json()
        assert d["total"] <= adm["total"]
        uid = me.get("user_id") or me.get("id")
        owners = {x.get("user_id") or x.get("created_by") for x in d["items"]}
        assert not owners or owners <= {uid, None}, owners

    def test_tenant_filter_blocked(self, c):
        base = c["admin"].get("/v1/items?limit=1").json()["total"]
        assert c["admin"].get("/v1/items?f_tenant_id=other&limit=1").json()["total"] == base


# ---------- Iteration 15: regression of iteration-14 fixes + Ship-To "Same as Bill To" ----------
class TestIter15Fixes:
    def test_ship_same_as_bill_empty_fields(self, c):
        # Editor sends "" for all ship_to_* when 'Same as Bill To' is ticked
        inv = mk(c["finance"], "invoices", {"account_id": S["acc"], "place_of_supply": "Karnataka", "date": date.today().isoformat(), "lines": [LINE],
                                            "customer_po_number": f"POS-{U}", "ship_to_name": "", "ship_to_address": "", "ship_to_gstin": "", "ship_to_state": ""})
        g = c["finance"].get(f"/v1/invoices/{inv['id']}").json()
        assert all(not g.get(k) for k in ("ship_to_name", "ship_to_address", "ship_to_gstin", "ship_to_state"))
        # Switch to manual entry then back to same
        r = c["finance"].patch(f"/v1/invoices/{inv['id']}", {"ship_to_name": "TEST_Depot", "ship_to_address": "Hosur Rd", "version": g.get("version")})
        assert r.status_code == 200, r.text
        g2 = c["finance"].get(f"/v1/invoices/{inv['id']}").json()
        assert g2["ship_to_name"] == "TEST_Depot" and g2["ship_to_address"] == "Hosur Rd"
        r = c["finance"].patch(f"/v1/invoices/{inv['id']}", {"ship_to_name": "", "ship_to_address": "", "version": g2.get("version")})
        assert r.status_code == 200, r.text
        g3 = c["finance"].get(f"/v1/invoices/{inv['id']}").json()
        assert g3["ship_to_name"] == "" and g3["ship_to_address"] == ""

    def test_gst_rate_filter_nonzero(self, c):
        d = c["admin"].get("/v1/items?f_gst_rate=18&limit=500").json()
        assert d["total"] >= 1 and all(float(x["gst_rate"]) == 18 for x in d["items"])
        d2 = c["admin"].get("/v1/items?f_gst_rate=18.0&limit=500").json()
        assert d2["total"] == d["total"]

    def test_text_filter_still_exact(self, c):
        d = c["admin"].get("/v1/accounts?f_state=Karnataka&limit=5").json()
        assert d["total"] >= 1

    def test_date_field_until(self, c, tokens):
        mk(c["admin"], "approval_delegations", {"delegate_id": tokens["finance"]["user_id"], "until": "2031-06-15", "reason": "TEST_"})
        hit = c["admin"].get("/v1/approval_delegations?date_field=until&date_from=2031-06-01&date_to=2031-06-30&limit=500").json()
        assert hit["total"] >= 1 and all("2031-06-01" <= x["until"] <= "2031-06-30" for x in hit["items"])
        base = c["admin"].get("/v1/approval_delegations?limit=500").json()["total"]
        d = c["admin"].get("/v1/approval_delegations?date_field=until&date_from=1990-01-01&date_to=1990-01-02&limit=500").json()
        assert d["total"] == 0 and base >= 1
        d2 = c["admin"].get("/v1/approval_delegations?date_field=until&date_from=1990-01-01&date_to=2999-01-01&limit=500").json()
        assert d2["total"] == base

    def test_date_field_unknown_ignored(self, c):
        base = c["admin"].get("/v1/items?limit=1").json()["total"]
        assert c["admin"].get("/v1/items?date_field=name&date_from=2999-01-01&limit=1").json()["total"] == base

    @pytest.mark.parametrize("val", ["false", "0", "False", 0, False])
    def test_print_flag_false_variants(self, c, val):
        r = c["admin"].patch("/organization", {"invoice_show_bank": val})
        assert r.status_code == 200, r.text
        o = c["admin"].get("/organization").json()
        c["admin"].patch("/organization", {"invoice_show_bank": True})
        assert o["invoice_show_bank"] is False

    @pytest.mark.parametrize("val", ["true", "1", 1, True])
    def test_print_flag_true_variants(self, c, val):
        c["admin"].patch("/organization", {"invoice_show_signatory": False})
        c["admin"].patch("/organization", {"invoice_show_signatory": val})
        o = c["admin"].get("/organization").json()
        c["admin"].patch("/organization", {"invoice_show_signatory": True})
        assert o["invoice_show_signatory"] is True

    def test_bank_number_spaces_stripped(self, c):
        r = c["admin"].patch("/organization", {"bank_account_number": "1234 5678 9012"})
        assert r.status_code == 200, r.text
        assert c["admin"].get("/organization").json()["bank_account_number"] == "123456789012"

    def test_bank_number_spaces_still_validated(self, c):
        assert c["admin"].patch("/organization", {"bank_account_number": "12 34"}).status_code == 422
