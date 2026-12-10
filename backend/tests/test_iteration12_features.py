# Iteration 12 over HTTP: GST return drafts, compliance owners, bank rule suggestions, field service visits, ID cards, vendor onboarding.
# Run: pytest tests/test_iteration12_features.py -n 0 -v  (sequential; module dict S shares state)
import os
import sys
import uuid
from datetime import date, timedelta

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
WORD = "QUOKKA" + "".join(chr(97 + int(ch, 16) % 26) for ch in U).upper()  # alphabetic unique word
S = {}
CREATED = {k: [] for k in ("bank_lines", "bank_rules", "journals", "files", "service_visits", "items", "stock_movements", "invoices", "employees",
                           "id_cards", "vendors", "vendor_documents", "approvals", "purchase_orders")}
IMG = open("/app/backend/tests/fixtures/receipt.jpg", "rb").read()
PERIOD = date.today().strftime("%Y-%m")


def act(cl, entity, rid, action, body=None):
    return cl.post(f"/v1/{entity}/{rid}/actions/{action}", body or {})


def upload(cl, name="TEST_img.jpg", data=IMG, ctype="image/jpeg"):
    r = cl.s.post(BASE + "/files", files={"file": (name, data, ctype)}, timeout=60)
    assert r.status_code == 201, r.text
    CREATED["files"].append(r.json()["file_id"])
    return r.json()["file_id"]


@pytest.fixture(scope="module", autouse=True)
def cleanup():
    org = MDB.organizations.find_one({"tenant_id": T}) or {}
    saved = {k: org.get(k) for k in ("compliance_owners", "id_card", "bank_rule_dismissed")}
    yield
    for b in MDB.bank_lines.find({"id": {"$in": CREATED["bank_lines"]}}, {"journal_id": 1}):
        if b.get("journal_id"):
            CREATED["journals"].append(b["journal_id"])
    CREATED["stock_movements"] += [m["id"] for m in MDB.stock_movements.find({"item_id": {"$in": CREATED["items"]}}, {"id": 1}) if m.get("id")]
    MDB.stock_movements.delete_many({"tenant_id": T, "item_id": {"$in": CREATED["items"]}})
    CREATED["id_cards"] += [c["id"] for c in MDB.id_cards.find({"employee_id": {"$in": CREATED["employees"]}}, {"id": 1})]
    CREATED["approvals"] += [a["id"] for a in MDB.approvals.find({"record_id": {"$in": CREATED["vendors"]}}, {"id": 1})]
    for coll, ids in CREATED.items():
        if ids and coll != "stock_movements":
            MDB[coll].delete_many({"id": {"$in": list(set(ids))}})
    upd = {"$set": {k: v for k, v in saved.items() if v is not None}, "$unset": {k: "" for k, v in saved.items() if v is None}}
    MDB.organizations.update_one({"tenant_id": T}, {k: v for k, v in upd.items() if v})


# ---------- GST return drafts ----------
class TestGst:
    def test_roles_and_period(self, c):
        for r in ("member", "sales", "hr"):
            assert c[r].get("/compliance/gst-returns/gstr1", params={"period": PERIOD}).status_code == 403, r
        for p in ("2026-13", "nov-2026", "2026-1"):
            assert c["finance"].get("/compliance/gst-returns/gstr1", params={"period": p}).status_code == 422, p
        assert c["finance"].get("/compliance/gst-returns/gstr9", params={"period": PERIOD}).status_code == 404

    def test_gstr1_structure(self, c):
        r = c["finance"].get("/compliance/gst-returns/gstr1", params={"period": "2026-11"})
        assert r.status_code == 200, r.text
        d = r.json()
        assert set(d["sections"]) == {"b2b", "b2cl", "b2cs", "cdnr", "cdnur", "hsn"}
        j = d["json"]
        assert j["fp"] == "112026" and j["gstin"]
        for blk in j["b2b"]:
            assert len(blk["ctin"]) == 15
            for inv in blk["inv"]:
                assert {"inum", "idt", "val", "pos", "itms"} <= set(inv)
                assert len(inv["idt"]) == 10 and inv["idt"][2] == "-" and inv["idt"][6:] == "2026"
        assert "data" in j["hsn"] and "doc_issue" in j
        # section totals agree with json item totals
        b2b_tx = round(sum(i["itm_det"]["txval"] for b in j["b2b"] for e in b["inv"] for i in e["itms"]), 2)
        assert abs(b2b_tx - d["sections"]["b2b"]["txval"]) < 0.05
        S["g1"] = d
        print("GSTR1", d["invoices"], {k: (v["count"], v["txval"]) for k, v in d["sections"].items()}, d["warnings"][:3])

    def test_gstr3b_structure(self, c):
        r = c["admin"].get("/compliance/gst-returns/gstr3b", params={"period": "2026-11"})
        assert r.status_code == 200, r.text
        d = r.json()
        for k in ("outward", "itc", "cash_payable", "json"):
            assert k in d
        assert "sup_details" in d["json"] and "itc_elg" in d["json"] and d["json"]["ret_period"] == "112026"
        # set-off never makes payable negative, and payable + used credit = outward
        for k in ("iamt", "camt", "samt"):
            assert d["cash_payable"][k] >= 0
        used = sum(d["itc"][k] for k in ("iamt", "camt", "samt")) - sum(d["itc_carry_forward"].values())
        out = sum(d["outward"][k] for k in ("iamt", "camt", "samt"))
        assert abs(out - used - d["cash_total"]) < 0.05, (out, used, d["cash_total"])
        print("GSTR3B", d["outward"], d["itc"], d["cash_payable"], d["warnings"][:3])


# ---------- Compliance owners ----------
class TestOwners:
    def test_validation_and_roles(self, c, tokens):
        fin = tokens["finance"]["user_id"]
        assert c["finance"].s.put(BASE + "/compliance/owners", json={"owners": {"GSTR1": fin}}).status_code == 403
        assert c["admin"].s.put(BASE + "/compliance/owners", json={"owners": {"NOPE": fin}}).status_code == 422
        assert c["admin"].s.put(BASE + "/compliance/owners", json={"owners": {"GSTR1": tokens["sales"]["user_id"]}}).status_code == 422

    def test_assign_reassigns_tasks(self, c, tokens):
        hr = tokens["hr"]["user_id"]
        cur = c["admin"].get("/compliance/calendar").json()
        S["owners_before"] = {k: v["owner_id"] for k, v in cur["obligations"].items() if v["owner_id"]}
        r = c["admin"].s.put(BASE + "/compliance/owners", json={"owners": {**S["owners_before"], "GSTR1": hr}})
        assert r.status_code == 200, r.text
        assert r.json()["owners"]["GSTR1"] == hr and "tasks_reassigned" in r.json()
        cal = c["admin"].get("/compliance/calendar").json()
        g = [i for i in cal["items"] if i["code"] == "GSTR1"]
        assert g and all(i["owner_name"] for i in g)
        assert cal["obligations"]["GSTR1"]["owner_id"] == hr
        open_tasks = [i["task_id"] for i in g if i["status"] in ("pending", "overdue") and i.get("task_id")]
        for tid in open_tasks:
            t = MDB.tasks.find_one({"id": tid})
            if t and t["status"] != "done":
                assert t["assignee_id"] == hr, t
        print("reassigned", r.json()["tasks_reassigned"], "open", len(open_tasks))
        # restore
        r = c["admin"].s.put(BASE + "/compliance/owners", json={"owners": S["owners_before"]})
        assert r.status_code == 200


# ---------- Bank rule suggestions ----------
class TestRuleSuggestions:
    def test_three_bookings_suggest(self, c):
        f = c["finance"]
        d = date.today().isoformat()
        csv = "date,description,amount,reference\n" + "".join(f"{d},NEFT {WORD} WASHING {i}{U},-{100 + i},TEST{U}{i}\n" for i in range(4))
        r = f.post("/bank/import", {"csv": csv})
        assert r.status_code == 200, r.text
        lines = sorted([x for x in f.get("/v1/bank_lines", params={"search": WORD, "limit": 50}).json()["items"] if WORD in x["description"]], key=lambda x: x["reference"])
        CREATED["bank_lines"] += [x["id"] for x in lines]
        assert len(lines) == 4
        for i, ln in enumerate(lines[:3]):
            r = f.post(f"/bank/lines/{ln['id']}/book", {"account_code": "5350"})
            assert r.status_code == 200, r.text
            if i < 2:
                assert r.json()["rule_suggestion"] is None
        s = r.json()["rule_suggestion"]
        assert s and s["times"] == 3 and s["account_code"] == "5350" and s["direction"] == "out" and s["waiting"] == 1, s
        assert WORD in s["contains"]
        items = f.get("/bank/rule-suggestions").json()["items"]
        assert any(x["key"] == s["key"] for x in items)
        S["sugg"] = s
        assert c["sales"].get("/bank/rule-suggestions").status_code == 403

    def test_dismiss(self, c):
        s = S["sugg"]
        f = c["finance"]
        assert f.post("/bank/rule-suggestions/dismiss", {"key": "zzz nothere", "account_code": "5350", "direction": "out"}).status_code == 404
        r = f.post("/bank/rule-suggestions/dismiss", {"key": s["key"], "account_code": s["account_code"], "direction": s["direction"]})
        assert r.status_code == 200, r.text
        assert not any(x["key"] == s["key"] for x in f.get("/bank/rule-suggestions").json()["items"])


# ---------- Field service ----------
class TestField:
    def test_setup_item_stock(self, c):
        r = c["admin"].post("/v1/items", {"sku": f"TEST-FS-{U}", "name": f"TEST_fuse {U}", "price": 250, "hsn": "853610", "gst_rate": 18, "track_stock": True})
        assert r.status_code in (200, 201), r.text
        S["item"] = r.json()["id"]
        CREATED["items"].append(S["item"])
        wh = MDB.warehouses.find_one({"tenant_id": T}, {"_id": 0, "id": 1})
        S["wh"] = wh["id"]
        MDB.stock_movements.insert_one({"id": f"TEST_{U}", "tenant_id": T, "item_id": S["item"], "warehouse_id": wh["id"], "qty": 2, "type": "adjustment",
                                        "reference": "TEST", "created_at": date.today().isoformat()})
        S["acct"] = MDB.accounts.find_one({"tenant_id": T}, {"_id": 0, "id": 1})["id"]

    def test_create_roles(self, c, tokens):
        body = {"account_id": S["acct"], "problem": f"TEST_ AC not cooling {U}", "scheduled_at": date.today().isoformat() + "T10:00",
                "technician_id": tokens["member"]["user_id"], "warehouse_id": S["wh"], "labour_rate": 800, "site_address": "TEST site"}
        for r in ("member", "sales", "finance"):
            assert c[r].post("/v1/service_visits", body).status_code == 403, r
        bad = c["support"].post("/v1/service_visits", {**body, "technician_id": "user_nope"})
        assert bad.status_code == 422, bad.text
        r = c["support"].post("/v1/service_visits", body)
        assert r.status_code in (200, 201), r.text
        v = r.json()
        CREATED["service_visits"].append(v["id"])
        assert v["status"] == "scheduled" and v["technician_name"] and v["number"].startswith("SV")
        S["v"] = v
        r2 = c["support"].post("/v1/service_visits", {**body, "technician_id": tokens["operations"]["user_id"], "problem": f"TEST_ other {U}"})
        CREATED["service_visits"].append(r2.json()["id"])
        S["v_other"] = r2.json()

    def test_member_visibility(self, c):
        mine = c["member"].get("/field/my-visits").json()["items"]
        ids = {x["id"] for x in mine}
        assert S["v"]["id"] in ids and S["v_other"]["id"] not in ids
        lst = {x["id"] for x in c["member"].get("/v1/service_visits", params={"limit": 200}).json()["items"]}
        assert S["v_other"]["id"] not in lst
        assert c["member"].get(f"/v1/service_visits/{S['v_other']['id']}").status_code in (403, 404)
        assert act(c["member"], "service_visits", S["v_other"]["id"], "start").status_code in (403, 404)

    def test_start_complete(self, c):
        m = c["member"]
        vid = S["v"]["id"]
        assert act(m, "service_visits", vid, "complete", {"work_done": "x"}).status_code == 409
        r = act(m, "service_visits", vid, "start", {"location": {"lat": 12.97, "lng": 77.59, "accuracy": 12}})
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "in_progress" and r.json()["start_location"]["lat"] == 12.97
        assert act(m, "service_visits", vid, "start").status_code == 409
        sig = upload(m, "TEST_sig.jpg")
        other_sig = upload(c["support"], "TEST_sig2.jpg")
        txt = upload(m, "TEST_sig.txt", b"hello", "text/plain")
        base = {"work_done": "Replaced fuse", "signer_name": "TEST Customer", "labour_hours": 1.5}
        assert act(m, "service_visits", vid, "complete", {**base, "signature_file_id": ""}).status_code == 422
        assert act(m, "service_visits", vid, "complete", {**base, "signature_file_id": other_sig}).status_code == 422
        assert act(m, "service_visits", vid, "complete", {**base, "signature_file_id": txt}).status_code == 422
        r = act(m, "service_visits", vid, "complete", {**base, "signature_file_id": sig, "parts": [{"item_id": S["item"], "qty": 5}]})
        assert r.status_code == 422 and "Not enough" in r.text, r.text
        r = act(m, "service_visits", vid, "complete", {**base, "signature_file_id": sig, "parts": [{"item_id": S["item"], "qty": 2}], "customer_rating": 5})
        assert r.status_code == 200, r.text
        v = r.json()
        assert v["status"] == "completed" and v["parts"][0]["qty"] == 2 and v["signer_name"] == "TEST Customer"
        lvl = sum(x["qty"] for x in MDB.stock_movements.find({"tenant_id": T, "item_id": S["item"], "warehouse_id": S["wh"]}))
        assert lvl == 0, lvl
        S["sig"] = sig
        # signature file readable by dispatcher, not by an unrelated sales user
        assert c["support"].get(f"/files/{sig}").status_code == 200
        assert c["sales"].get(f"/files/{sig}").status_code == 403

    def test_invoice_and_cancel(self, c):
        vid = S["v"]["id"]
        assert act(c["member"], "service_visits", vid, "invoice").status_code == 403
        r = act(c["finance"], "service_visits", vid, "invoice")
        assert r.status_code == 200, r.text
        v = r.json()
        assert v["status"] == "invoiced" and v["invoice_id"]
        CREATED["invoices"].append(v["invoice_id"])
        inv = c["finance"].get(f"/v1/invoices/{v['invoice_id']}").json()
        assert inv["status"] == "draft" and len(inv["lines"]) == 2
        assert any(ln.get("hsn") == "998719" and ln["qty"] == 1.5 and ln["rate"] == 800 for ln in inv["lines"])
        assert act(c["finance"], "service_visits", vid, "invoice").status_code == 409
        o = S["v_other"]["id"]
        assert act(c["member"], "service_visits", o, "cancel", {"reason": "x"}).status_code in (403, 404)
        assert act(c["support"], "service_visits", o, "cancel", {}).status_code == 422
        r = act(c["support"], "service_visits", o, "cancel", {"reason": "TEST customer away"})
        assert r.status_code == 200 and r.json()["status"] == "cancelled"


# ---------- ID cards ----------
class TestIdCards:
    def test_settings(self, c):
        assert c["member"].s.put(BASE + "/hr/id-card/settings", json={"orientation": "landscape"}).status_code == 403
        assert c["finance"].s.put(BASE + "/hr/id-card/settings", json={"orientation": "landscape"}).status_code == 403
        assert c["hr"].s.put(BASE + "/hr/id-card/settings", json={"text_color": "red"}).status_code == 422
        assert c["hr"].s.put(BASE + "/hr/id-card/settings", json={"validity_years": 20}).status_code == 422
        tpl = upload(c["hr"], "TEST_tpl.jpg")
        r = c["hr"].s.put(BASE + "/hr/id-card/settings", json={"template_file_id": tpl, "accent_color": "#22C55E", "fields": ["designation", "bogus", "blood_group"]})
        assert r.status_code == 200, r.text
        assert r.json()["template_file_id"] == tpl and r.json()["fields"] == ["designation", "blood_group"] and r.json()["accent_color"] == "#22C55E"
        assert c["member"].get("/hr/id-card/settings").status_code == 200

    def test_employee_create_issues_card(self, c):
        r = c["hr"].post("/v1/employees", {"name": f"TEST_Emp {U}", "email": f"test_emp_{U}@example.com", "designation": "Engineer", "status": "active"})
        assert r.status_code in (200, 201), r.text
        e = r.json()
        CREATED["employees"].append(e["id"])
        assert (e.get("id_card_number") or "").startswith("IDC"), e
        card = MDB.id_cards.find_one({"id": e["id_card_id"]})
        assert card["status"] == "active" and card["token"]
        S["emp"], S["card"] = e, card
        pub = c["anon"].get(f"/public/id-cards/{card['token']}")
        assert pub.status_code == 200, pub.text
        p = pub.json()
        assert p["valid"] is True and p["status"] == "active" and p["name"] == e["name"] and p["designation"] == "Engineer" and p["company"]
        assert c["anon"].get("/public/id-cards/nope-token").status_code == 404

    def test_reissue_and_revoke(self, c):
        eid = S["emp"]["id"]
        assert c["member"].post(f"/hr/employees/{eid}/id-card").status_code == 403
        r = c["hr"].post(f"/hr/employees/{eid}/id-card")
        assert r.status_code == 201, r.text
        new = r.json()
        assert MDB.id_cards.find_one({"id": S["card"]["id"]})["status"] == "replaced"
        assert c["anon"].get(f"/public/id-cards/{S['card']['token']}").json()["valid"] is False
        r = act(c["hr"], "id_cards", new["id"], "revoke", {"reason": "TEST lost"})
        assert r.status_code == 200, r.text
        p = c["anon"].get(f"/public/id-cards/{new['token']}").json()
        assert p["status"] == "revoked" and p["valid"] is False

    def test_photo_permissions(self, c, tokens):
        me = MDB.employees.find_one({"tenant_id": T, "email": tokens["member"]["email"]}, {"_id": 0, "id": 1, "photo_file_id": 1})
        S["member_photo_before"] = me.get("photo_file_id")
        fid = upload(c["member"], "TEST_me.jpg")
        assert c["member"].s.put(BASE + f"/hr/employees/{S['emp']['id']}/photo", json={"file_id": fid}).status_code == 403
        r = c["member"].s.put(BASE + f"/hr/employees/{me['id']}/photo", json={"file_id": fid})
        assert r.status_code == 200, r.text
        # HR sets test employee photo; member must not read it
        hp = upload(c["hr"], "TEST_emp.jpg")
        assert c["hr"].s.put(BASE + f"/hr/employees/{S['emp']['id']}/photo", json={"file_id": hp}).status_code == 200
        assert c["member"].get(f"/files/{hp}").status_code == 403
        assert c["sales"].get(f"/files/{fid}").status_code == 403
        MDB.employees.update_one({"id": me["id"]}, {"$set": {"photo_file_id": S["member_photo_before"]}})
        MDB.id_cards.update_many({"employee_id": me["id"], "status": "active"}, {"$set": {"photo_file_id": S["member_photo_before"]}})

    def test_member_sees_own_cards_only(self, c):
        items = c["member"].get("/v1/id_cards", params={"limit": 200}).json()["items"]
        assert all(i["employee_email"] == "ec.member+clerk_test@example.com" for i in items), [i["employee_email"] for i in items]
        assert c["member"].get(f"/v1/id_cards/{S['card']['id']}").status_code in (403, 404)


# ---------- Vendor onboarding ----------
class TestVendors:
    GST = "29TESTV1234F1Z5"

    def test_validation(self, c):
        f = c["finance"]
        base = {"name": f"TEST_Vendor {U}", "state": "Karnataka", "gstin": "29ABCDE1234F1Z5"}
        for bad in ({"gstin": "29ABC"}, {"state": "Maharashtra"}, {"pan": "ZZZZZ9999Z"}, {"bank_ifsc": "HDFC1234"}, {"bank_account_number": "12ab"},
                    {"pincode": "0123"}, {"gstin": "", "gst_registration": "registered"}):
            r = f.post("/v1/vendors", {**base, **bad})
            assert r.status_code == 422, (bad, r.status_code, r.text)
        assert c["sales"].post("/v1/vendors", base).status_code == 403

    def test_onboarding_flow(self, c):
        f = c["operations"]
        body = {"name": f"TEST_Vendor {U}", "legal_name": f"TEST Vendor Pvt {U}", "contact_person": "TEST Ravi", "email": f"test_v_{U}@example.com",
                "phone": "9000000000", "address_line1": "1 Test Rd", "city": "Bengaluru", "state": "Karnataka", "pincode": "560001",
                "gstin": "29ABCDE1234F1Z5", "msme_number": "UDYAM-KR-00-0000001", "tds_section": "194C", "payment_terms_days": 45,
                "bank_account_name": "TEST Vendor", "bank_account_number": "123456789012", "bank_ifsc": "HDFC0001234"}
        r = f.post("/v1/vendors", body)
        assert r.status_code in (200, 201), r.text
        v = r.json()
        CREATED["vendors"].append(v["id"])
        assert v["status"] == "onboarding" and v["pan"] == "ABCDE1234F" and v["payment_terms_days"] == 45
        S["vendor"] = v
        po = c["admin"].post("/v1/purchase_orders", {"vendor_id": v["id"], "lines": [{"description": "x", "qty": 1, "rate": 10}]})
        assert po.status_code == 409, po.text
        bill = c["finance"].post("/v1/bills", {"vendor_id": v["id"], "lines": [{"description": "x", "qty": 1, "rate": 10}]})
        assert bill.status_code == 409, bill.text
        ck = f.get(f"/vendors/{v['id']}/onboarding").json()
        assert ck["ready"] is False
        keys = {i["key"] for i in ck["items"]}
        assert {"gst_certificate", "pan_card", "cancelled_cheque", "msme_certificate"} <= keys
        r = act(f, "vendors", v["id"], "submit")
        assert r.status_code == 422, r.text
        # file uploaded by another user cannot be attached
        other = upload(c["finance"], "TEST_vdoc.jpg")
        assert f.post("/v1/vendor_documents", {"vendor_id": v["id"], "doc_type": "pan_card", "file_id": other}).status_code == 403
        assert f.post("/v1/vendor_documents", {"vendor_id": v["id"], "doc_type": "weird", "file_id": other}).status_code == 422
        for t in ("gst_certificate", "pan_card", "bank_letter"):
            fid = upload(f, f"TEST_{t}.jpg")
            r = f.post("/v1/vendor_documents", {"vendor_id": v["id"], "doc_type": t, "file_id": fid, "title": f"TEST {t}"})
            assert r.status_code in (200, 201), r.text
            CREATED["vendor_documents"].append(r.json()["id"])
        assert act(f, "vendors", v["id"], "submit").status_code == 422  # msme cert still missing
        fid = upload(f, "TEST_msme.jpg")
        r = f.post("/v1/vendor_documents", {"vendor_id": v["id"], "doc_type": "msme_certificate", "file_id": fid})
        CREATED["vendor_documents"].append(r.json()["id"])
        S["vdoc_file"] = fid
        assert f.get(f"/vendors/{v['id']}/onboarding").json()["ready"] is True
        r = act(f, "vendors", v["id"], "submit")
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "pending_approval"
        # vendor doc readable by finance, not by sales
        assert c["finance"].get(f"/files/{fid}").status_code == 200
        assert c["sales"].get(f"/files/{fid}").status_code == 403

    def test_approve_block_bank_change(self, c):
        vid = S["vendor"]["id"]
        raw = c["finance"].get("/approvals").json()
        aps = [a for a in (raw if isinstance(raw, list) else raw.get("items", [])) if a.get("record_id") == vid and a.get("status") == "pending"]
        assert aps, "approval for vendor not visible to finance"
        r = c["finance"].post(f"/approvals/{aps[0]['id']}/approve", {"comment": "ok"})
        assert r.status_code == 200, r.text
        v = c["finance"].get(f"/v1/vendors/{vid}").json()
        assert v["status"] == "active", v["status"]
        assert act(c["operations"], "vendors", vid, "block", {"reason": "x"}).status_code == 403
        assert act(c["finance"], "vendors", vid, "block", {}).status_code == 422
        assert act(c["finance"], "vendors", vid, "block", {"reason": "TEST"}).json()["status"] == "blocked"
        po = c["admin"].post("/v1/purchase_orders", {"vendor_id": vid, "lines": [{"description": "x", "qty": 1, "rate": 10}]})
        assert po.status_code == 409
        assert act(c["finance"], "vendors", vid, "unblock").json()["status"] == "active"
        po = c["admin"].post("/v1/purchase_orders", {"vendor_id": vid, "lines": [{"description": "x", "qty": 1, "rate": 10}]})
        assert po.status_code in (200, 201), po.text
        CREATED["purchase_orders"].append(po.json()["id"])
        v = c["finance"].get(f"/v1/vendors/{vid}").json()
        r = c["finance"].patch(f"/v1/vendors/{vid}", {"bank_account_number": "999988887777", "version": v.get("version")})
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "onboarding" and r.json()["bank_change_pending"] is True

    def test_demo_vendor_onboarding(self, c):
        items = [v for v in c["finance"].get("/v1/vendors", params={"limit": 200}).json()["items"] if v["name"].startswith("Sai Facility")]
        assert items and items[0]["status"] == "onboarding"
