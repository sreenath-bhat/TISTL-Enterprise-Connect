# Iteration 13 over HTTP: day route map, vendor self-onboarding portal, phone ID card, e-invoice/e-way, visitors & gate,
# maintenance work orders, bookings (slot locking), fleet trips, logistics shipments.
# Run: pytest tests/test_iteration13_features.py -n 0 -v  (sequential; module dict S shares state)
import os
import sys
import threading
import uuid
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
import requests
from dotenv import load_dotenv

sys.path.insert(0, os.path.dirname(__file__))
from conftest import BASE  # noqa: E402

load_dotenv("/app/backend/.env")
from pymongo import MongoClient  # noqa: E402

MDB = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
T = "tistl-demo"
U = uuid.uuid4().hex[:6]
IST = ZoneInfo("Asia/Kolkata")
S = {}
CREATED = {k: [] for k in ("visitors", "material_passes", "equipment", "work_orders", "resources", "bookings", "vehicles", "trips", "shipments", "items",
                           "sales_orders", "invoices", "accounts", "maintenance_plans", "vendors", "vendor_documents", "vendor_links", "approvals", "tasks", "files", "journals")}
IMG = open("/app/backend/tests/fixtures/receipt.jpg", "rb").read()


def ist(minutes=0, days=0):
    return (datetime.now(IST) + timedelta(minutes=minutes, days=days)).strftime("%Y-%m-%dT%H:%M")


def act(cl, entity, rid, action, body=None):
    return cl.post(f"/v1/{entity}/{rid}/actions/{action}", body or {})


def mk(cl, entity, body, code=(200, 201)):
    r = cl.post(f"/v1/{entity}", body)
    assert r.status_code in code, (entity, r.status_code, r.text)
    if r.status_code in (200, 201):
        CREATED[entity].append(r.json()["id"])
    return r.json()


def stock(item):
    return sum(m["qty"] for m in MDB.stock_movements.find({"tenant_id": T, "item_id": item, "warehouse_id": S["wh"]}, {"qty": 1}))


@pytest.fixture(scope="module", autouse=True)
def cleanup():
    org = MDB.organizations.find_one({"tenant_id": T}) or {}
    saved = {k: org.get(k) for k in ("einvoice", "id_card")}
    yield
    ids = [i for k in CREATED for i in CREATED[k]]
    CREATED["tasks"] += [t["id"] for t in MDB.tasks.find({"tenant_id": T, "related_id": {"$in": ids}}, {"id": 1})]
    CREATED["approvals"] += [a["id"] for a in MDB.approvals.find({"record_id": {"$in": CREATED["vendors"]}}, {"id": 1})]
    CREATED["vendor_documents"] += [d["id"] for d in MDB.vendor_documents.find({"vendor_id": {"$in": CREATED["vendors"]}}, {"id": 1, "file_id": 1})]
    CREATED["files"] += [d["file_id"] for d in MDB.vendor_documents.find({"vendor_id": {"$in": CREATED["vendors"]}}, {"file_id": 1}) if d.get("file_id")]
    CREATED["vendor_links"] += [d["id"] for d in MDB.vendor_links.find({"vendor_id": {"$in": CREATED["vendors"]}}, {"id": 1})]
    CREATED["journals"] += [i["journal_id"] for i in MDB.invoices.find({"id": {"$in": CREATED["invoices"]}}, {"journal_id": 1}) if i.get("journal_id")]
    MDB.stock_movements.delete_many({"tenant_id": T, "item_id": {"$in": CREATED["items"]}})
    for coll, lst in CREATED.items():
        if lst and coll != "accounts":
            MDB[coll].delete_many({"tenant_id": T, "id": {"$in": list(set(lst))}})
    upd = {"$set": {k: v for k, v in saved.items() if v is not None}, "$unset": {k: "" for k, v in saved.items() if v is None}}
    MDB.organizations.update_one({"tenant_id": T}, {k: v for k, v in upd.items() if v})


# ---------- Technician day map ----------
class TestDayRoute:
    def test_ops_route_today(self, c):
        r = c["operations"].s.get(BASE + "/field/day-route", params={"date": date.today().isoformat()}, timeout=90)
        assert r.status_code == 200, r.text
        d = r.json()
        assert len(d["stops"]) >= 4, d
        assert [s["seq"] for s in d["stops"]] == list(range(1, len(d["stops"]) + 1))
        for s in d["stops"]:
            for k in ("eta", "leg_minutes", "leg_km", "late_minutes", "lat", "lng"):
                assert k in s
        assert d["source"] in ("road", "estimate") and d["finish"] and d["total_km"] > 0 and d["drive_minutes"] > 0
        assert d["depot"] and len(d["line"]) >= 2
        S["route_source"] = d["source"]

    def test_scheduled_order_and_validation(self, c, tokens):
        r = c["operations"].s.get(BASE + "/field/day-route", params={"date": date.today().isoformat(), "order": "scheduled", "onsite": 30}, timeout=90)
        assert r.status_code == 200
        sch = [s["scheduled_at"] for s in r.json()["stops"]]
        assert sch == sorted(sch)
        assert c["operations"].get("/field/day-route", params={"date": "bad"}).status_code == 422

    def test_rbac(self, c, tokens):
        ops = tokens["operations"]["user_id"]
        for role in ("member", "sales"):
            assert c[role].get("/field/day-route", params={"date": date.today().isoformat(), "technician_id": ops}).status_code == 403, role
        r = c["admin"].s.get(BASE + "/field/day-route", params={"date": date.today().isoformat(), "technician_id": ops}, timeout=90)
        assert r.status_code == 200 and any(t["user_id"] == ops for t in r.json()["technicians"])


# ---------- Vendor self-onboarding ----------
class TestVendorPortal:
    def test_create_and_link(self, c):
        v = mk(c["operations"], "vendors", {"name": f"TEST_PortalV {U}", "email": f"test_pv_{U}@example.com", "state": "Karnataka", "gst_registration": "registered"})
        assert v["status"] == "onboarding"
        S["pv"] = v
        assert c["sales"].post(f"/vendors/{v['id']}/onboarding-link", {}).status_code == 403
        r = c["operations"].post(f"/vendors/{v['id']}/onboarding-link", {"send_email": False})
        assert r.status_code == 201, r.text
        d = r.json()
        assert "/vendor-onboarding/" in d["url"] and d["emailed"] is False
        exp = datetime.fromisoformat(d["expires_at"])
        assert 13 <= (exp - datetime.now(exp.tzinfo)).days <= 14
        old = d["url"].rsplit("/", 1)[1]
        r = c["finance"].post(f"/vendors/{v['id']}/onboarding-link", {"send_email": True})
        assert r.status_code == 201, r.text
        S["tok"] = r.json()["url"].rsplit("/", 1)[1]
        assert requests.get(BASE + f"/public/vendor-onboarding/{old}", timeout=30).status_code == 404
        assert requests.get(BASE + "/public/vendor-onboarding/nope-token", timeout=30).status_code == 404

    def test_portal_fill_upload_submit(self, c):
        p = BASE + f"/public/vendor-onboarding/{S['tok']}"
        g = requests.get(p, timeout=30)
        assert g.status_code == 200 and g.json()["editable"] is True
        assert requests.post(p + "/submit", timeout=30).status_code == 422
        bad = requests.put(p, json={"gstin": "27ABCDE1234F1Z5"}, timeout=30)
        assert bad.status_code == 422, bad.text
        body = {"legal_name": f"TEST PortalV Pvt {U}", "contact_person": "TEST Asha", "phone": "9000000001", "address_line1": "2 Test Rd", "city": "Bengaluru",
                "state": "Karnataka", "pincode": "560002", "gstin": "29ABCDE1234F1Z5", "pan": "ABCDE1234F", "bank_account_name": "TEST PortalV",
                "bank_account_number": "123456789012", "bank_ifsc": "HDFC0001234"}
        r = requests.put(p, json=body, timeout=30)
        assert r.status_code == 200, r.text
        assert r.json()["details"]["bank_account_number"].endswith("9012") and "•" in r.json()["details"]["bank_account_number"]
        assert MDB.vendors.find_one({"id": S["pv"]["id"]})["bank_account_number"] == "123456789012"
        # masked value round-trip must not overwrite
        assert requests.put(p, json={"bank_account_number": r.json()["details"]["bank_account_number"]}, timeout=30).status_code == 200
        assert MDB.vendors.find_one({"id": S["pv"]["id"]})["bank_account_number"] == "123456789012"
        bad = requests.post(p + "/documents", data={"doc_type": "pan_card"}, files={"file": ("TEST.exe", b"MZ", "application/octet-stream")}, timeout=30)
        assert bad.status_code == 422
        need = [i["document"] for i in requests.get(p, timeout=30).json()["checklist"]["items"] if i.get("document") and not i["done"]]
        for t in need:
            r = requests.post(p + "/documents", data={"doc_type": t}, files={"file": (f"TEST_{t}.jpg", IMG, "image/jpeg")}, timeout=60)
            assert r.status_code == 201, r.text
        r = requests.post(p + "/submit", timeout=30)
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "pending_approval" and r.json()["editable"] is False
        assert requests.get(p, timeout=30).status_code == 200
        assert requests.put(p, json={"city": "Mysuru"}, timeout=30).status_code == 404
        assert MDB.approvals.find_one({"record_id": S["pv"]["id"], "status": "pending"})
        assert c["operations"].post(f"/vendors/{S['pv']['id']}/onboarding-link", {}).status_code == 409


# ---------- Phone ID card ----------
class TestPhoneCard:
    def test_my_card_and_toggle(self, c):
        c["hr"].post("/hr/id-cards/issue-missing")
        r = c["member"].get("/hr/my-id-card")
        assert r.status_code == 200, r.text
        assert r.json()["card"]["employee_email"] == "ec.member+clerk_test@example.com" and "settings" in r.json()
        put = c["hr"].s.put(BASE + "/hr/id-card/settings", json={"wallet_enabled": False}, timeout=30)
        assert put.status_code == 200, put.text
        assert c["member"].get("/hr/my-id-card").status_code == 403
        assert c["hr"].s.put(BASE + "/hr/id-card/settings", json={"wallet_enabled": True}, timeout=30).status_code == 200
        assert c["member"].get("/hr/my-id-card").status_code == 200
        assert c["anon"].get("/hr/my-id-card").status_code in (401, 403)


# ---------- E-invoice & e-way ----------
class TestEInvoice:
    def test_settings_rbac(self, c):
        assert c["finance"].s.put(BASE + "/einvoice/settings", json={"einvoice_enabled": True}, timeout=30).status_code == 403
        r = c["admin"].s.put(BASE + "/einvoice/settings", json={"einvoice_enabled": False, "eway_enabled": False}, timeout=30)
        assert r.status_code == 200 and r.json()["einvoice_enabled"] is False

    def test_setup_invoice(self, c):
        a = mk(c["admin"], "accounts", {"name": f"TEST_B2B {U}", "gstin": "29AAACT1234A1Z5", "state": "Karnataka", "address": "1 MG Rd, Bengaluru 560001", "city": "Bengaluru"})
        S["acct_gst"] = a["id"]
        b2c = mk(c["admin"], "accounts", {"name": f"TEST_B2C {U}"})
        for key, acc in (("inv", a["id"]), ("inv2", a["id"]), ("inv_b2c", b2c["id"])):
            inv = mk(c["finance"], "invoices", {"account_id": acc, "lines": [{"description": f"TEST_ line {U}", "qty": 1, "rate": 60000, "gst_rate": 18, "hsn": "998314"}]})
            r = act(c["finance"], "invoices", inv["id"], "post")
            assert r.status_code == 200, r.text
            S[key] = inv["id"]
        S["draft"] = mk(c["finance"], "invoices", {"account_id": a["id"], "lines": [{"description": "TEST_d", "qty": 1, "rate": 10, "gst_rate": 18, "hsn": "998314"}]})["id"]

    def test_disabled_409_then_json(self, c):
        assert c["finance"].get(f"/invoices/{S['inv']}/einvoice-json").status_code == 409
        assert c["admin"].s.put(BASE + "/einvoice/settings", json={"einvoice_enabled": True, "eway_enabled": True, "eway_threshold": 50000}, timeout=30).status_code == 200
        r = c["finance"].get(f"/invoices/{S['inv']}/einvoice-json")
        assert r.status_code == 200, r.text
        j = r.json()["json"]
        assert j["BuyerDtls"]["Gstin"] == "29AAACT1234A1Z5" and j["ItemList"][0]["HsnCd"] == "998314" and j["TranDtls"]["SupTyp"] == "B2B"
        assert c["finance"].get(f"/invoices/{S['inv_b2c']}/einvoice-json").status_code == 422
        assert c["finance"].get(f"/invoices/{S['draft']}/einvoice-json").status_code == 409
        assert c["sales"].get(f"/invoices/{S['inv']}/einvoice-json").status_code == 403

    def test_irn_eway_cancel(self, c):
        f = c["finance"]
        irn = uuid.uuid4().hex + uuid.uuid4().hex
        put = lambda iid, b: f.s.put(BASE + f"/invoices/{iid}/einvoice", json=b, timeout=30)  # noqa: E731
        good = {"irn": irn, "ack_no": "112410000012345", "ack_date": date.today().isoformat()}
        assert put(S["inv"], {**good, "irn": "abc"}).status_code == 422
        assert put(S["inv"], {**good, "ack_no": "123"}).status_code == 422
        assert put(S["inv"], {**good, "ack_date": ""}).status_code == 422
        assert c["sales"].s.put(BASE + f"/invoices/{S['inv']}/einvoice", json=good, timeout=30).status_code == 403
        r = put(S["inv"], good)
        assert r.status_code == 200, r.text
        assert f.get(f"/v1/invoices/{S['inv']}").json()["irn"] == irn
        assert put(S["inv2"], good).status_code == 409
        assert put(S["inv"], good).status_code == 409
        ew = lambda iid, b: f.s.put(BASE + f"/invoices/{iid}/eway", json=b, timeout=30)  # noqa: E731
        eb = {"ewb_no": "1" + U.encode().hex()[:11].replace("a", "1").replace("b", "2").replace("c", "3").replace("d", "4").replace("e", "5").replace("f", "6"),
              "valid_until": (date.today() + timedelta(days=2)).isoformat(), "vehicle_no": "KA01AB1234"}
        assert ew(S["inv"], {**eb, "ewb_no": "123"}).status_code == 422
        assert ew(S["inv"], {**eb, "vehicle_no": "XX"}).status_code == 422
        assert ew(S["inv"], {**eb, "valid_until": "2000-01-01"}).status_code == 422
        r = ew(S["inv"], eb)
        assert r.status_code == 200, r.text
        assert r.json()["ewb_no"] == eb["ewb_no"]
        assert ew(S["inv2"], eb).status_code == 409
        assert f.post(f"/invoices/{S['inv']}/einvoice/cancel", {"reason": ""}).status_code == 422
        r = f.post(f"/invoices/{S['inv']}/einvoice/cancel", {"reason": "TEST duplicate"})
        assert r.status_code == 200 and r.json()["irn_cancelled"] is True
        assert f.post(f"/invoices/{S['inv']}/einvoice/cancel", {"reason": "x"}).status_code == 409


# ---------- Visitors & gate ----------
class TestVisitors:
    def test_member_flow(self, c, tokens):
        ops, mem = tokens["operations"]["user_id"], tokens["member"]["user_id"]
        base = {"visitor_name": f"TEST_Visitor {U}", "phone": "9000000002", "purpose": "TEST meeting", "valid_from": ist(-10), "valid_until": ist(120)}
        assert c["member"].post("/v1/visitors", {**base, "host_id": "user_nope"}).status_code == 422
        own = mk(c["member"], "visitors", {**base, "host_id": mem})
        assert own["status"] == "approved"
        assert mk(c["sales"], "visitors", {**base, "host_id": ops})["status"] == "approved"
        assert c["admin"].s.put(BASE + "/reception/settings", json={"host_approval": "all"}, timeout=30).status_code == 200
        try:
            v = mk(c["sales"], "visitors", {**base, "host_id": ops})
        finally:
            c["admin"].s.put(BASE + "/reception/settings", json={"host_approval": "none"}, timeout=30)
        assert v["status"] == "pending_approval"
        assert act(c["member"], "visitors", v["id"], "approve").status_code in (403, 404)
        assert act(c["operations"], "visitors", v["id"], "issue_pass").status_code == 409
        assert act(c["operations"], "visitors", v["id"], "approve").status_code == 200
        assert act(c["member"], "visitors", own["id"], "issue_pass").status_code == 403
        r = act(c["operations"], "visitors", v["id"], "issue_pass")
        assert r.status_code == 200 and len(r.json()["pass_code"]) == 6
        S["vis"], S["code"] = v["id"], r.json()["pass_code"]
        mine = [x["id"] for x in c["member"].get("/v1/visitors", params={"limit": 200}).json()["items"]]
        assert own["id"] in mine and v["id"] not in mine

    def test_gate_checkin_material_checkout(self, c):
        assert c["member"].get(f"/gate/pass/{S['code']}").status_code == 403
        g = c["operations"].get(f"/gate/pass/{S['code'].lower()}")
        assert g.status_code == 200 and g.json()["window_open"] is True and g.json()["id"] == S["vis"]
        assert c["operations"].get("/gate/pass/ZZZZZZ").status_code == 404
        assert act(c["operations"], "visitors", S["vis"], "check_in").status_code == 200
        assert mk(c["operations"], "material_passes", {"item_description": "TEST laptop", "qty": 3, "direction": "out", "returnable": True}, code=(422,))
        mp = mk(c["operations"], "material_passes", {"item_description": "TEST laptop", "qty": 3, "direction": "out", "returnable": True,
                                                     "return_due": (date.today() + timedelta(days=3)).isoformat(), "visitor_id": S["vis"]})
        assert c["member"].post("/v1/material_passes", {"item_description": "x", "qty": 1, "direction": "out"}).status_code == 403
        r = act(c["operations"], "visitors", S["vis"], "check_out")
        assert r.status_code == 200 and r.json()["materials_outstanding"] == 1
        assert act(c["operations"], "material_passes", mp["id"], "record_return", {"qty": 5}).status_code == 422
        r = act(c["operations"], "material_passes", mp["id"], "record_return", {"qty": 1})
        assert r.status_code == 200 and r.json()["status"] == "partially_returned"
        r = act(c["operations"], "material_passes", mp["id"], "record_return", {"qty": 2})
        assert r.status_code == 200 and r.json()["status"] == "closed"

    def test_window_rules(self, c, tokens):
        ops = tokens["operations"]["user_id"]
        past = mk(c["operations"], "visitors", {"visitor_name": f"TEST_Late {U}", "phone": "9", "purpose": "x", "host_id": ops, "valid_from": ist(-240), "valid_until": ist(-120)})
        assert act(c["operations"], "visitors", past["id"], "issue_pass").status_code == 409
        fut = mk(c["operations"], "visitors", {"visitor_name": f"TEST_Fut {U}", "phone": "9", "purpose": "x", "host_id": ops, "valid_from": ist(days=1), "valid_until": ist(60, 1)})
        assert act(c["operations"], "visitors", fut["id"], "issue_pass").status_code == 200
        assert act(c["operations"], "visitors", fut["id"], "check_in").status_code == 409
        MDB.visitors.update_one({"id": fut["id"]}, {"$set": {"valid_from": ist(-120), "valid_until": ist(-5)}})
        assert act(c["operations"], "visitors", fut["id"], "check_in").status_code == 409
        assert MDB.visitors.find_one({"id": fut["id"]})["status"] == "expired"


# ---------- Maintenance ----------
class TestMaintenance:
    def test_work_order_lifecycle(self, c, tokens):
        o = c["operations"]
        r = c["admin"].post("/v1/items", {"sku": f"TEST-SP-{U}", "name": f"TEST_belt {U}", "price": 100, "cost": 60, "hsn": "401010", "gst_rate": 18, "track_stock": True})
        assert r.status_code in (200, 201), r.text
        S["spare"] = r.json()["id"]
        CREATED["items"].append(S["spare"])
        S["wh"] = MDB.warehouses.find_one({"tenant_id": T}, {"_id": 0, "id": 1})["id"]
        assert c["admin"].post("/inventory/adjust", {"item_id": S["spare"], "warehouse_id": S["wh"], "qty": 2, "reason": "TEST stock"}).status_code == 200
        eq = mk(o, "equipment", {"name": f"TEST_Chiller {U}"})
        assert c["member"].post("/v1/work_orders", {"equipment_id": eq["id"], "title": "x", "wo_type": "breakdown"}).status_code == 403
        wo = mk(o, "work_orders", {"equipment_id": eq["id"], "title": f"TEST_ leak {U}", "wo_type": "breakdown", "technician_id": tokens["member"]["user_id"],
                                   "checklist": "Check pressure\nCheck belt"})
        assert wo["status"] == "assigned" and wo["checklist"] == ["Check pressure", "Check belt"]
        assert act(c["member"], "work_orders", wo["id"], "start").status_code == 200
        assert MDB.equipment.find_one({"id": eq["id"]})["status"] == "down"
        assert act(c["member"], "work_orders", wo["id"], "consume_spares", {"item_id": S["spare"], "warehouse_id": S["wh"], "qty": 5}).status_code == 422
        r = act(c["member"], "work_orders", wo["id"], "consume_spares", {"item_id": S["spare"], "warehouse_id": S["wh"], "qty": 1})
        assert r.status_code == 200, r.text
        assert stock(S["spare"]) == 1
        r = act(c["member"], "work_orders", wo["id"], "inspect", {"checks": [{"item": "Check pressure", "ok": True}, {"item": "Check belt", "ok": True}], "safety_ok": False})
        assert r.status_code == 200 and r.json()["status"] == "in_progress"
        assert MDB.tasks.find_one({"related_id": wo["id"]})
        assert act(c["member"], "work_orders", wo["id"], "complete").status_code == 409
        r = act(c["member"], "work_orders", wo["id"], "inspect", {"checks": [{"item": "Check pressure", "ok": True}, {"item": "Check belt", "ok": True}], "safety_ok": True})
        assert r.status_code == 200 and r.json()["status"] == "inspected"
        r = act(c["member"], "work_orders", wo["id"], "complete", {"resolution": "TEST fixed"})
        assert r.status_code == 200 and r.json()["status"] == "completed" and "downtime_hours" in r.json()
        assert MDB.equipment.find_one({"id": eq["id"]})["status"] == "operational"

    def test_plan_validation(self, c):
        eq = CREATED["equipment"][0]
        mk(c["operations"], "maintenance_plans", {"equipment_id": eq, "title": "TEST", "frequency_days": 0, "next_due": date.today().isoformat()}, code=(422,))
        p = mk(c["operations"], "maintenance_plans", {"equipment_id": eq, "title": f"TEST_PM {U}", "frequency_days": 30, "next_due": (date.today() + timedelta(days=40)).isoformat(),
                                                      "checklist": "a\nb"})
        assert p["status"] == "active"


# ---------- Bookings ----------
class TestBookings:
    def test_concurrent_and_overlap(self, c):
        res = mk(c["operations"], "resources", {"name": f"TEST_Room {U}", "resource_type": "room"})
        assert c["member"].post("/v1/resources", {"name": "x", "resource_type": "room"}).status_code == 403
        S["res"] = res["id"]
        day = (date.today() + timedelta(days=3)).isoformat()
        body = {"resource_id": res["id"], "start_at": f"{day}T10:10", "end_at": f"{day}T11:00", "purpose": "TEST"}
        out = []

        def go(role):
            out.append(c[role].post("/v1/bookings", body))
        th = [threading.Thread(target=go, args=(r,)) for r in ("member", "sales")]
        [t.start() for t in th]
        [t.join() for t in th]
        codes = sorted(r.status_code for r in out)
        for r in out:
            if r.status_code == 201:
                CREATED["bookings"].append(r.json()["id"])
                S["bk"] = r.json()
        assert codes == [201, 409], [(r.status_code, r.text[:200]) for r in out]
        assert S["bk"]["start_at"] == f"{day}T10:00" and S["bk"]["status"] == "confirmed"
        assert c["finance"].post("/v1/bookings", {**body, "start_at": f"{day}T10:30", "end_at": f"{day}T12:00"}).status_code == 409
        sch = c["member"].get(f"/resources/{res['id']}/schedule", params={"day": day}).json()
        assert len(sch["busy"]) == 1
        owner = None
        other = "finance"
        assert act(c[other], "bookings", S["bk"]["id"], "cancel").status_code in (403, 404)
        assert act(c["operations"], "bookings", S["bk"]["id"], "check_in").status_code == 409
        assert act(c["operations"], "bookings", S["bk"]["id"], "cancel").status_code == 200
        r = c["finance"].post("/v1/bookings", body)
        assert r.status_code == 201, r.text
        CREATED["bookings"].append(r.json()["id"])
        _ = owner

    def test_past_and_approval(self, c):
        y = (date.today() - timedelta(days=1)).isoformat()
        assert c["member"].post("/v1/bookings", {"resource_id": S["res"], "start_at": f"{y}T10:00", "end_at": f"{y}T11:00", "purpose": "x"}).status_code == 422
        res = mk(c["operations"], "resources", {"name": f"TEST_Van {U}", "resource_type": "vehicle", "requires_approval": True})
        day = (date.today() + timedelta(days=4)).isoformat()
        b = mk(c["member"], "bookings", {"resource_id": res["id"], "start_at": f"{day}T09:00", "end_at": f"{day}T10:00", "purpose": "TEST"})
        assert b["status"] == "pending_approval"
        assert act(c["member"], "bookings", b["id"], "approve").status_code == 403
        r = act(c["operations"], "bookings", b["id"], "approve")
        assert r.status_code == 200 and r.json()["status"] == "confirmed"

    def test_seeded_resources(self, c):
        names = [r["name"] for r in c["member"].get("/v1/resources", params={"limit": 200}).json()["items"]]
        assert any("Board Room" in n for n in names), names


# ---------- Fleet ----------
class TestFleet:
    def test_trip_lifecycle(self, c):
        o = c["operations"]
        fut = (date.today() + timedelta(days=200)).isoformat()
        v = mk(o, "vehicles", {"registration_no": f"KA 05 T {U[:4].upper()}", "vehicle_type": "car", "odometer_km": 1000, "insurance_until": fut, "puc_until": fut})
        assert " " not in v["registration_no"]
        t = mk(c["member"], "trips", {"vehicle_id": v["id"], "purpose": "TEST", "from_place": "A", "to_place": "B", "planned_start": ist(60)})
        assert t["status"] == "requested"
        assert act(c["member"], "trips", t["id"], "approve").status_code == 403
        assert act(o, "trips", t["id"], "start").status_code == 409
        assert act(o, "trips", t["id"], "approve", {"driver_name": "TEST Raju"}).status_code == 200
        assert act(o, "trips", t["id"], "start", {"start_odometer": 900}).status_code == 422
        assert act(o, "trips", t["id"], "start", {"start_odometer": 1010}).status_code == 200
        t2 = mk(c["member"], "trips", {"vehicle_id": v["id"], "purpose": "TEST2", "from_place": "A", "to_place": "B", "planned_start": ist(60)})
        act(o, "trips", t2["id"], "approve", {"driver_name": "x"})
        assert act(o, "trips", t2["id"], "start").status_code == 409
        assert act(o, "trips", t["id"], "end", {"end_odometer": 1000}).status_code == 422
        r = act(o, "trips", t["id"], "end", {"end_odometer": 1085, "fuel_cost": 500, "toll_cost": 100})
        assert r.status_code == 200 and r.json()["distance_km"] == 75 and r.json()["trip_cost"] == 600
        vv = MDB.vehicles.find_one({"id": v["id"]})
        assert vv["status"] == "available" and vv["odometer_km"] == 1085

    def test_expired_insurance_blocks(self, c):
        o = c["operations"]
        v = mk(o, "vehicles", {"registration_no": f"KA06X{U[:4].upper()}", "vehicle_type": "van", "insurance_until": "2020-01-01"})
        t = mk(o, "trips", {"vehicle_id": v["id"], "purpose": "TEST", "from_place": "A", "to_place": "B", "planned_start": ist(60)})
        act(o, "trips", t["id"], "approve", {"driver_name": "x"})
        r = act(o, "trips", t["id"], "start")
        assert r.status_code == 409 and "Insurance" in r.text

    def test_seeded_vehicle(self, c):
        v = MDB.vehicles.find_one({"tenant_id": T, "registration_no": "KA01AB4521"})
        assert v and v.get("insurance_until") and v["insurance_until"] <= (date.today() + timedelta(days=15)).isoformat()


# ---------- Logistics shipments ----------
class TestShipments:
    def test_partial_ship_fail_return_full(self, c):
        o = c["operations"]
        r = c["admin"].post("/v1/items", {"sku": f"TEST-SH-{U}", "name": f"TEST_widget {U}", "price": 100, "hsn": "847130", "gst_rate": 18, "track_stock": True})
        assert r.status_code in (200, 201), r.text
        it = r.json()["id"]
        CREATED["items"].append(it)
        S.setdefault("wh", MDB.warehouses.find_one({"tenant_id": T}, {"_id": 0, "id": 1})["id"])
        assert c["admin"].post("/inventory/adjust", {"item_id": it, "warehouse_id": S["wh"], "qty": 10, "reason": "TEST stock"}).status_code == 200
        acct = CREATED["accounts"][0] if CREATED["accounts"] else MDB.accounts.find_one({"tenant_id": T}, {"id": 1})["id"]
        so = mk(c["admin"], "sales_orders", {"account_id": acct, "lines": [{"item_id": it, "description": "TEST_w", "qty": 5, "rate": 100, "gst_rate": 18}]})
        assert so["status"] == "confirmed"
        assert c["member"].post("/v1/shipments", {"sales_order_id": so["id"], "warehouse_id": S["wh"]}).status_code == 403
        s1 = mk(o, "shipments", {"sales_order_id": so["id"], "warehouse_id": S["wh"], "lines": [{"line_index": 0, "qty": 2}]})
        assert s1["lines"][0]["qty"] == 2
        mk(o, "shipments", {"sales_order_id": so["id"], "warehouse_id": S["wh"], "lines": [{"line_index": 0, "qty": 4}]}, code=(422,))
        assert act(o, "shipments", s1["id"], "dispatch", {}).status_code == 422
        assert act(o, "shipments", s1["id"], "dispatch", {"carrier": "TEST Blue Dart"}).status_code == 200
        assert stock(it) == 8
        sod = c["admin"].get(f"/v1/sales_orders/{so['id']}").json()
        assert sod["lines"][0]["shipped_qty"] == 2 and sod["status"] == "confirmed"
        assert act(c["admin"], "sales_orders", so["id"], "fulfill", {"warehouse_id": S["wh"]}).status_code == 409
        assert act(o, "shipments", s1["id"], "fail_delivery", {"reason": "TEST closed"}).status_code == 200
        assert act(o, "shipments", s1["id"], "redispatch").status_code == 200
        assert act(o, "shipments", s1["id"], "fail_delivery", {"reason": "TEST again"}).status_code == 200
        r = act(o, "shipments", s1["id"], "return", {"reason": "TEST"})
        assert r.status_code == 200 and r.json()["status"] == "returned"
        assert stock(it) == 10
        assert c["admin"].get(f"/v1/sales_orders/{so['id']}").json()["lines"][0]["shipped_qty"] == 0
        s2 = mk(o, "shipments", {"sales_order_id": so["id"], "warehouse_id": S["wh"]})
        assert s2["lines"][0]["qty"] == 5
        assert act(o, "shipments", s2["id"], "dispatch", {"carrier": "TEST DTDC"}).status_code == 200
        assert c["admin"].get(f"/v1/sales_orders/{so['id']}").json()["status"] == "fulfilled"
        assert act(o, "shipments", s2["id"], "deliver", {}).status_code == 422
        r = act(o, "shipments", s2["id"], "deliver", {"receiver_name": "TEST Ravi"})
        assert r.status_code == 200 and r.json()["status"] == "delivered"
        assert stock(it) == 5
