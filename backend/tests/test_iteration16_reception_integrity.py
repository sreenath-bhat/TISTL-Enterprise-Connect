# Iteration 16: Reception (self-registration, photo, verify, pass print/reprint, QR verify, expiry, retention) + integrity fixes
# (task loops/recurrence, attendance overnight, payroll finalize w/ locked period, self-approval, GRN inspection).
# Run: pytest tests/test_iteration16_reception_integrity.py -n 0 -v   (sequential; shares state through S)
import asyncio
import io
import os
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pytest
import requests
from dotenv import load_dotenv

sys.path.insert(0, os.path.dirname(__file__))
from conftest import BASE  # noqa: E402

load_dotenv("/app/backend/.env")
from pymongo import MongoClient  # noqa: E402

MDB = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
TEN = "tistl-demo"
TOK = "TEST_it16_" + uuid.uuid4().hex[:6]
IST = timezone(timedelta(hours=5, minutes=30))
S = {}
CREATED = {k: [] for k in ("visitors", "tasks", "approvals", "purchase_orders", "bills", "payroll_runs", "journals", "attendance")}


def ist(dt=None):
    return (dt or datetime.now(IST)).strftime("%Y-%m-%dT%H:%M")


def img_bytes(color=(200, 60, 40)):
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (320, 240), (240, 230, 210))
    d = ImageDraw.Draw(im)
    d.ellipse((100, 40, 220, 180), fill=color, outline=(0, 0, 0), width=4)
    d.rectangle((20, 190, 300, 230), fill=(30, 90, 160))
    d.line((0, 0, 320, 240), fill=(0, 0, 0), width=3)
    b = io.BytesIO()
    im.save(b, "JPEG", quality=85)
    return b.getvalue()


def act(cl, entity, rid, action, body=None):
    return cl.post(f"/v1/{entity}/{rid}/actions/{action}", body or {})


def anon_get(p):
    return requests.get(BASE + p, timeout=30)


def anon_post(p, json=None, files=None):
    return requests.post(BASE + p, json=json, files=files, timeout=60)


def no_hash(d):
    if isinstance(d, dict):
        assert not any(k.endswith("_hash") for k in d), [k for k in d if k.endswith("_hash")]
        for v in d.values():
            no_hash(v)
    elif isinstance(d, list):
        for v in d:
            no_hash(v)


def parallel(*fns):
    with ThreadPoolExecutor(len(fns)) as ex:
        return [f.result() for f in [ex.submit(fn) for fn in fns]]


def run_cron():
    r = requests.post(BASE + "/cron/daily-ops", headers={"Authorization": f"Bearer {os.environ['WEBHOOK_CRON_SECRET']}", "x-webhook-id": f"{TOK}-{uuid.uuid4().hex}"}, timeout=30)
    assert r.status_code == 200, r.text
    time.sleep(12)


@pytest.fixture(scope="module", autouse=True)
def restore():
    org = MDB.organizations.find_one({"tenant_id": TEN}, {"_id": 0, "reception": 1, "books_locked_until": 1})
    S["orig_reception"] = org.get("reception")
    S["orig_lock"] = org.get("books_locked_until", "")
    yield
    MDB.organizations.update_one({"tenant_id": TEN}, {"$set": {"books_locked_until": S["orig_lock"]}})
    rec = S["orig_reception"] or {}
    fix = {"host_approval": "none", "photo_retention_days": 90, "pass_template": "badge", "kiosk_timeout_seconds": 90, "require_photo": True}
    cur = MDB.organizations.find_one({"tenant_id": TEN}, {"_id": 0, "reception": 1})["reception"]
    cur.update(fix)
    if rec.get("site_token"):
        cur["site_token"] = rec["site_token"]
    if rec:
        cur = {**rec, **{k: rec[k] for k in fix if k in rec}}
    MDB.organizations.update_one({"tenant_id": TEN}, {"$set": {"reception": cur}})
    MDB.files.delete_many({"tenant_id": TEN, "visitor_id": {"$in": CREATED["visitors"]}, "purpose": "visitor_photo"})
    for r in MDB.payroll_runs.find({"id": {"$in": CREATED["payroll_runs"]}}, {"journal_id": 1}):
        if r.get("journal_id"):
            CREATED["journals"].append(r["journal_id"])
    for b in MDB.bills.find({"id": {"$in": CREATED["bills"]}}, {"journal_id": 1}):
        if b.get("journal_id"):
            CREATED["journals"].append(b["journal_id"])
    MDB.payslips.delete_many({"run_id": {"$in": CREATED["payroll_runs"]}})
    for po in MDB.purchase_orders.find({"id": {"$in": CREATED["purchase_orders"]}}, {"number": 1}):
        MDB.stock_movements.delete_many({"tenant_id": TEN, "reference": po["number"], "type": "purchase_receipt"})
    for coll, ids in CREATED.items():
        if ids:
            MDB[coll].delete_many({"id": {"$in": list(set(ids))}})
    for d in S.get("att_backup", []):
        MDB.attendance.replace_one({"id": d["id"]}, d, upsert=True)


@pytest.fixture(scope="module")
def ids(tokens):
    return {r: v["user_id"] for r, v in tokens.items()}


# ---------- Reception settings ----------
class TestSettings:
    def test_permissions(self, c):
        assert c["admin"].get("/reception/settings").status_code == 200
        r = c["operations"].get("/reception/settings")
        assert r.status_code == 200 and r.json()["site_token"]
        S["site"] = r.json()["site_token"]
        for role in ("sales", "member", "hr", "finance"):
            assert c[role].get("/reception/settings").status_code == 403, role
            assert c[role].s.put(BASE + "/reception/settings", json={"host_approval": "all"}).status_code == 403, role

    @pytest.mark.parametrize("body", [{"host_approval": "maybe"}, {"pass_template": "poster"}, {"photo_retention_days": 0}, {"pass_validity_hours": 25},
                                      {"kiosk_timeout_seconds": 10}, {"photo_retention_days": "abc"}])
    def test_validation(self, c, body):
        assert c["admin"].s.put(BASE + "/reception/settings", json=body).status_code == 422

    def test_rotate_token(self, c):
        old = S["site"]
        assert anon_get(f"/public/reception/{old}").status_code == 200
        r = c["admin"].s.put(BASE + "/reception/settings", json={"rotate_site_token": True, "host_approval": "none", "require_photo": True})
        assert r.status_code == 200 and r.json()["site_token"] != old
        assert anon_get(f"/public/reception/{old}").status_code == 404
        S["site"] = r.json()["site_token"]
        assert anon_get(f"/public/reception/{S['site']}").status_code == 200


# ---------- Public registration + photo ----------
class TestRegistration:
    def test_hosts_search(self, ids):
        assert anon_get(f"/public/reception/{S['site']}/hosts?q=M").json() == []
        rows = anon_get(f"/public/reception/{S['site']}/hosts?q=Member Tes").json()
        me = [r for r in rows if r["user_id"] == ids["member"]]
        assert me and set(me[0]) == {"user_id", "name", "department"}, rows
        S["host_dept"] = me[0]["department"]

    def test_host_department_shown(self):
        # member's employee record has department_name=Engineering
        assert S.get("host_dept") == "Engineering", f"host search department is '{S.get('host_dept')}'"

    def test_register_validation(self, ids):
        base = {"visitor_name": f"{TOK} V", "phone": "+91 90000 00000", "company": "TEST Co", "purpose": "Meeting", "host_id": ids["member"]}
        assert anon_post(f"/public/reception/{S['site']}/register", {**base, "phone": "12"}).status_code == 422
        assert anon_post(f"/public/reception/{S['site']}/register", {**base, "host_id": "nope"}).status_code == 422
        assert anon_post(f"/public/reception/{S['site']}/register", {**base, "email": "bad"}).status_code == 422
        assert anon_post("/public/reception/badtoken/register", base).status_code == 404

    def test_register_policy_none(self, ids):
        r = anon_post(f"/public/reception/{S['site']}/register", {"visitor_name": f"{TOK} Alice", "phone": "+91 90000 00001", "company": "TEST Co",
                                                                 "purpose": "Meeting", "host_id": ids["member"], "kiosk": True})
        assert r.status_code == 201, r.text
        d = r.json()
        assert d["status"] == "approved" and d["reference"].startswith("VIS") and d["reg_token"]
        v = MDB.visitors.find_one({"number": d["reference"], "tenant_id": TEN})
        CREATED["visitors"].append(v["id"])
        assert v["channel"] == "kiosk"
        S["a"] = {"id": v["id"], "reg": d["reg_token"], "num": d["reference"]}

    def test_photo_upload_retake(self):
        reg = S["a"]["reg"]
        assert anon_post(f"/public/reception/photo/{reg}", files={"file": ("x.gif", b"GIF89a....", "image/gif")}).status_code == 422
        r1 = anon_post(f"/public/reception/photo/{reg}", files={"file": ("p.jpg", img_bytes(), "image/jpeg")})
        assert r1.status_code == 201 and r1.json()["photo_retakes"] == 0, r1.text
        first = MDB.visitors.find_one({"id": S["a"]["id"]})["photo_file_id"]
        r2 = anon_post(f"/public/reception/photo/{reg}", files={"file": ("p.jpg", img_bytes((20, 160, 60)), "image/jpeg")})
        assert r2.status_code == 201 and r2.json()["photo_retakes"] == 1
        v = MDB.visitors.find_one({"id": S["a"]["id"]})
        assert v["photo_file_id"] != first and MDB.files.find_one({"id": first})["is_deleted"] is True
        big = b"\xff\xd8" + b"0" * (5 * 1024 * 1024 + 10)
        assert anon_post(f"/public/reception/photo/{reg}", files={"file": ("b.jpg", big, "image/jpeg")}).status_code == 422

    def test_photo_access(self, c):
        vid = S["a"]["id"]
        assert c["operations"].get(f"/reception/visitors/{vid}/photo").status_code == 200
        r = c["member"].get(f"/reception/visitors/{vid}/photo")
        assert r.status_code == 200 and r.headers["content-type"].startswith("image/") and "no-store" in r.headers.get("cache-control", "")
        for role in ("sales", "hr", "support"):
            assert c[role].get(f"/reception/visitors/{vid}/photo").status_code in (403, 404), role
        assert MDB.audit_logs.find_one({"record_id": vid, "action": "view_photo"})

    def test_policy_all_and_walk_ins(self, c, ids):
        assert c["admin"].s.put(BASE + "/reception/settings", json={"host_approval": "all"}).status_code == 200
        r = anon_post(f"/public/reception/{S['site']}/register", {"visitor_name": f"{TOK} Bob", "phone": "+91 90000 00002", "purpose": "Delivery", "host_id": ids["member"]})
        assert r.status_code == 201 and r.json()["status"] == "pending_approval"
        v = MDB.visitors.find_one({"number": r.json()["reference"], "tenant_id": TEN})
        CREATED["visitors"].append(v["id"])
        S["b"] = {"id": v["id"], "reg": r.json()["reg_token"]}
        assert c["admin"].s.put(BASE + "/reception/settings", json={"host_approval": "walk_ins"}).status_code == 200
        r = anon_post(f"/public/reception/{S['site']}/register", {"visitor_name": f"{TOK} Wally", "phone": "+91 90000 00012", "purpose": "Walk in", "host_id": ids["member"]})
        assert r.json()["status"] == "pending_approval"
        CREATED["visitors"].append(MDB.visitors.find_one({"number": r.json()["reference"], "tenant_id": TEN})["id"])
        assert c["admin"].s.put(BASE + "/reception/settings", json={"host_approval": "none"}).status_code == 200

    def test_verify_pending_409(self, c):
        r = act(c["operations"], "visitors", S["b"]["id"], "verify_checkin", {"photo_matches": True})
        assert r.status_code == 409, r.text

    def test_skip_photo(self):
        reg = S["b"]["reg"]
        assert anon_post(f"/public/reception/photo/{reg}/skip", {"reason": ""}).status_code == 422
        assert anon_post(f"/public/reception/photo/{reg}/skip", {"reason": "Camera broken"}).status_code == 200


# ---------- Verify / check-in / pass ----------
class TestVerifyAndPass:
    def test_verify_rules(self, c):
        o, vid = c["operations"], S["a"]["id"]
        assert act(c["sales"], "visitors", vid, "verify_checkin", {"photo_matches": True}).status_code in (403, 404)
        assert act(o, "visitors", vid, "verify_checkin", {}).status_code == 422
        assert act(o, "visitors", vid, "verify_checkin", {"photo_matches": True, "id_last4": "123"}).status_code == 422

    def test_concurrent_checkin(self, c):
        o, vid = c["operations"], S["a"]["id"]
        body = {"photo_matches": True, "id_type": "Driving licence", "id_last4": "4321", "permitted_areas": "Lobby, Room 2", "valid_hours": 4}
        rs = parallel(lambda: act(o, "visitors", vid, "verify_checkin", body), lambda: act(c["admin"], "visitors", vid, "verify_checkin", body))
        assert sorted(r.status_code for r in rs) == [200, 409], [r.text for r in rs]
        d = next(r for r in rs if r.status_code == 200).json()
        import re
        assert re.fullmatch(r"VP-\d{6}-\d{4}", d["pass_number"]) and d["qr_token"] and d["status"] == "checked_in"
        no_hash(d)
        S["a"].update(pass_number=d["pass_number"], qr=d["qr_token"])

    def test_reg_token_locked_after_checkin(self):
        r = anon_post(f"/public/reception/photo/{S['a']['reg']}", files={"file": ("p.jpg", img_bytes(), "image/jpeg")})
        assert r.status_code == 409, r.text

    def test_no_photo_requires_reason_and_visual(self, c):
        o = c["operations"]
        vid = act(o, "visitors", S["b"]["id"], "approve").json()
        assert vid["status"] == "approved"
        MDB.visitors.update_one({"id": S["b"]["id"]}, {"$set": {"photo_skipped_reason": None}})
        assert act(o, "visitors", S["b"]["id"], "verify_checkin", {"no_photo_reason": "Camera broken"}).status_code == 422
        assert act(o, "visitors", S["b"]["id"], "verify_checkin", {"visual_id_check": True}).status_code == 422
        r = act(o, "visitors", S["b"]["id"], "verify_checkin", {"no_photo_reason": "Camera broken", "visual_id_check": True})
        assert r.status_code == 200, r.text

    def test_pass_contents(self, c):
        vid = S["a"]["id"]
        assert c["sales"].get(f"/reception/visitors/{vid}/pass").status_code == 403
        p = c["operations"].get(f"/reception/visitors/{vid}/pass").json()
        assert p["pass_number"] == S["a"]["pass_number"] and p["has_photo"] and p["permitted_areas"] == "Lobby, Room 2"
        txt = str(p)
        for bad in ("4321", "90000 00001", "phone", "id_last4", "id_type", "address"):
            assert bad not in txt, bad
        S["dept_on_pass"] = p["host_department"]

    def test_pass_host_department(self):
        assert S.get("dept_on_pass") == "Engineering", f"pass host_department='{S.get('dept_on_pass')}'"

    def test_print_and_reprint(self, c):
        o, vid = c["operations"], S["a"]["id"]
        assert c["sales"].post(f"/reception/visitors/{vid}/print", {}).status_code == 403
        assert o.post(f"/reception/visitors/{vid}/print", {"template": "poster"}).status_code == 422
        r = o.post(f"/reception/visitors/{vid}/print", {"template": "badge"})
        assert r.status_code == 200 and r.json()["print_count"] == 1, r.text
        assert o.post(f"/reception/visitors/{vid}/print", {"template": "badge"}).status_code == 422
        rs = parallel(*[(lambda cl=cl, i=i: cl.post(f"/reception/visitors/{vid}/print", {"template": "thermal", "reason": f"Lost {i}"}))
                        for i, cl in enumerate([o, c["admin"]] * 3)])
        codes = sorted(x.status_code for x in rs)
        ok = codes.count(200)
        print("concurrent reprint codes", codes)
        assert set(codes) <= {200, 409} and ok >= 1, codes
        log = c["operations"].get(f"/reception/visitors/{vid}/pass").json()["print_log"]
        assert len(log) == 1 + ok and log[0]["kind"] == "print" and all(e["kind"] == "reprint" and e["reason"].startswith("Lost") for e in log[1:])
        assert all(e["by"] and e["at"] and e["template"] for e in log)

    def test_print_not_checked_in(self, c, ids):
        r = anon_post(f"/public/reception/{S['site']}/register", {"visitor_name": f"{TOK} Carl", "phone": "+91 90000 00003", "purpose": "Audit", "host_id": ids["member"]})
        v = MDB.visitors.find_one({"number": r.json()["reference"], "tenant_id": TEN})
        CREATED["visitors"].append(v["id"])
        S["c"] = {"id": v["id"]}
        assert c["operations"].post(f"/reception/visitors/{v['id']}/print", {}).status_code == 409

    def test_no_hash_anywhere(self, c):
        o = c["operations"]
        no_hash(o.get(f"/v1/visitors/{S['a']['id']}").json())
        no_hash(o.get("/v1/visitors", params={"q": TOK}).json())
        q = o.get("/reception/queue").json()
        no_hash(q)
        assert any(i["id"] == S["a"]["id"] for i in q["items"])
        assert c["member"].get("/reception/queue").status_code == 403
        for code in (S["a"]["pass_number"], S["a"]["qr"]):
            g = o.get(f"/gate/pass/{code}")
            assert g.status_code == 200 and g.json()["id"] == S["a"]["id"], code
            no_hash(g.json())

    def test_qr_verify_checkout(self, c):
        r = anon_get(f"/public/visitor-pass/{S['a']['qr']}").json()
        assert r["valid"] is True and r["status"] == "checked_in"
        assert "phone" not in r
        assert anon_get("/public/visitor-pass/nope").status_code == 404
        assert act(c["sales"], "visitors", S["a"]["id"], "check_out").status_code in (403, 404)
        assert act(c["operations"], "visitors", S["a"]["id"], "check_out").status_code == 200
        r = anon_get(f"/public/visitor-pass/{S['a']['qr']}").json()
        assert r["valid"] is False and r["status"] == "checked_out"
        assert c["operations"].post(f"/reception/visitors/{S['a']['id']}/print", {"reason": "x"}).status_code == 409

    def test_lazy_expiry_and_checkout_expired(self, c):
        vid = S["b"]["id"]
        qr = MDB.visitors.find_one({"id": vid})["qr_token"]
        MDB.visitors.update_one({"id": vid}, {"$set": {"valid_until": ist(datetime.now(IST) - timedelta(minutes=5))}})
        r = anon_get(f"/public/visitor-pass/{qr}").json()
        assert r["valid"] is False and r["status"] == "expired"
        assert MDB.visitors.find_one({"id": vid})["overstayed"] is True
        r = act(c["operations"], "visitors", vid, "check_out")
        assert r.status_code == 200 and r.json()["status"] == "checked_out", r.text


# ---------- Invite ----------
class TestInvite:
    def test_invite_flow(self, c, ids):
        start = datetime.now(IST)
        r = c["member"].post("/v1/visitors", {"visitor_name": f"{TOK} Ivy", "phone": "+91 90000 00004", "purpose": "Interview", "host_id": ids["member"],
                                              "valid_from": ist(start), "valid_until": ist(start + timedelta(hours=6))})
        assert r.status_code == 201, r.text
        v = r.json()
        CREATED["visitors"].append(v["id"])
        assert v["status"] == "approved"
        assert act(c["sales"], "visitors", v["id"], "send_invite", {"email": "test_it16@example.com", "send_email": False}).status_code in (403, 404)
        inv = act(c["member"], "visitors", v["id"], "send_invite", {"email": "test_it16@example.com", "origin": "https://example.com", "send_email": False})
        assert inv.status_code == 200, inv.text
        url = inv.json()["invite_url"]
        no_hash(inv.json())
        assert url.startswith("https://example.com/visit/invite/")
        tok = url.rsplit("/", 1)[1]
        g = anon_get(f"/public/visitor-invite/{tok}")
        assert g.status_code == 200 and g.json()["details"]["visitor_name"] == f"{TOK} Ivy"
        reg = anon_post(f"/public/visitor-invite/{tok}/register", {"visitor_name": f"{TOK} Ivy", "phone": "+91 90000 00004", "company": "TEST", "purpose": "Interview"})
        assert reg.status_code == 201 and reg.json()["status"] == "approved" and reg.json()["reference"] == v["number"], reg.text
        assert anon_get(f"/public/visitor-invite/{tok}").status_code == 404
        assert anon_post(f"/public/visitor-invite/{tok}/register", {"visitor_name": "x y", "phone": "+91 90000 00004", "purpose": "xx"}).status_code == 404
        assert MDB.visitors.find_one({"id": v["id"]})["channel"] in ("invite", None, "")

    def test_reception_preregistration_policy(self, c, ids):
        # Pre-registered by reception for another host under policy 'none' — record what status it gets
        start = datetime.now(IST)
        r = c["operations"].post("/v1/visitors", {"visitor_name": f"{TOK} Pre", "phone": "+91 90000 00005", "purpose": "Vendor", "host_id": ids["member"],
                                                  "valid_from": ist(start), "valid_until": ist(start + timedelta(hours=6))})
        assert r.status_code == 201
        CREATED["visitors"].append(r.json()["id"])
        S["prereg_status"] = r.json()["status"]
        assert r.json()["status"] == "approved", f"reception pre-registration under policy none is {r.json()['status']}"


# ---------- Cron expiry + retention purge ----------
class TestCron:
    def test_cron_expire_and_purge(self, c):
        o = c["operations"]
        # visitor A is checked out and has a photo -> make it old
        MDB.visitors.update_one({"id": S["a"]["id"]}, {"$set": {"valid_until": ist(datetime.now(IST) - timedelta(days=100))}})
        # visitor C (approved) -> check in without photo then make overdue
        MDB.visitors.update_one({"id": S["c"]["id"]}, {"$set": {"photo_skipped_reason": "TEST"}})
        r = act(o, "visitors", S["c"]["id"], "verify_checkin", {"visual_id_check": True})
        assert r.status_code == 200, r.text
        MDB.visitors.update_one({"id": S["c"]["id"]}, {"$set": {"valid_until": ist(datetime.now(IST) - timedelta(minutes=10))}})
        fid = MDB.visitors.find_one({"id": S["a"]["id"]})["photo_file_id"]
        run_cron()
        a = MDB.visitors.find_one({"id": S["a"]["id"]})
        assert a["photo_file_id"] is None and a.get("photo_purged_at"), a.get("photo_file_id")
        assert MDB.files.find_one({"id": fid})["is_deleted"] is True
        assert o.get(f"/reception/visitors/{S['a']['id']}/photo").status_code == 404
        cv = MDB.visitors.find_one({"id": S["c"]["id"]})
        assert cv["status"] == "expired" and cv.get("overstayed") is True
        r = act(o, "visitors", S["c"]["id"], "check_out")
        assert r.status_code == 200, r.text


# ---------- Tasks ----------
class TestTasks:
    def _t(self, c, **kw):
        r = c["admin"].post("/v1/tasks", {"title": f"{TOK} task", **kw})
        assert r.status_code == 201, r.text
        CREATED["tasks"].append(r.json()["id"])
        return r.json()

    def test_two_cycle(self, c):
        a = self._t(c)
        b = self._t(c, depends_on=[a["id"]])
        r = c["admin"].patch(f"/v1/tasks/{a['id']}", {"depends_on": [b["id"]]})
        assert r.status_code == 422 and "loop" in r.text, r.text
        assert c["admin"].patch(f"/v1/tasks/{a['id']}", {"depends_on": [a["id"]]}).status_code == 422

    def test_three_cycle(self, c):
        a = self._t(c)
        b = self._t(c, depends_on=[a["id"]])
        d = self._t(c, depends_on=[b["id"]])
        assert c["admin"].patch(f"/v1/tasks/{a['id']}", {"depends_on": [d["id"]]}).status_code == 422

    @pytest.mark.parametrize("due,exp", [("2027-01-31", "2027-02-28"), ("2028-01-31", "2028-02-29"), ("2027-03-15", "2027-04-15"), ("2027-12-31", "2028-01-31")])
    def test_monthly(self, c, due, exp):
        t = self._t(c, recurrence="monthly", due_date=due)
        r = c["admin"].patch(f"/v1/tasks/{t['id']}", {"status": "done"})
        assert r.status_code == 200, r.text
        nxt = MDB.tasks.find_one({"recurs_from": t["id"]}, {"_id": 0})
        CREATED["tasks"].append(nxt["id"])
        assert nxt["due_date"] == exp and nxt["occurrence_key"] == f"{t['id']}:{exp}"

    def test_concurrent_and_repeat_completion(self, c):
        t = self._t(c, recurrence="weekly", due_date="2027-05-01")
        rs = parallel(*[lambda: c["admin"].patch(f"/v1/tasks/{t['id']}", {"status": "done"}) for _ in range(3)])
        assert 200 in [r.status_code for r in rs]
        cur = c["admin"].get(f"/v1/tasks/{t['id']}").json()
        c["admin"].patch(f"/v1/tasks/{t['id']}", {"status": "todo"})
        c["admin"].patch(f"/v1/tasks/{t['id']}", {"status": "done"})
        rows = list(MDB.tasks.find({"recurs_from": t["id"]}, {"_id": 0, "id": 1}))
        CREATED["tasks"].extend(r["id"] for r in rows)
        assert len(rows) == 1, f"{len(rows)} next occurrences; statuses={[r.status_code for r in rs]} next={cur.get('next_task_id')}"


# ---------- Attendance ----------
class TestAttendance:
    def test_stale_open_becomes_exception(self, c):
        emp = MDB.employees.find_one({"tenant_id": TEN, "email": "ec.member+clerk_test@example.com"})
        now = datetime.now(IST)
        day, yday = now.date().isoformat(), (now.date() - timedelta(days=1)).isoformat()
        S["att_backup"] = list(MDB.attendance.find({"tenant_id": TEN, "employee_id": emp["id"], "date": {"$in": [day, yday]}}, {"_id": 0}))
        MDB.attendance.delete_many({"id": {"$in": [d["id"] for d in S["att_backup"]]}})
        aid = f"{TOK}-att"
        CREATED["attendance"].append(aid)
        MDB.attendance.insert_one({"id": aid, "tenant_id": TEN, "employee_id": emp["id"], "employee_name": emp.get("name"), "date": yday, "check_in": "00:30",
                                   "check_out": None, "status": "present", "version": 1, "created_at": now.isoformat()})
        r = c["member"].post("/hr/attendance/in")
        if r.ok:
            CREATED["attendance"].append(r.json()["id"])
        assert r.status_code in (200, 201), r.text
        assert MDB.attendance.find_one({"id": aid})["status"] == "exception"
        assert c["member"].post("/hr/attendance/in").status_code == 409
        out = c["member"].post("/hr/attendance/out")
        assert out.status_code == 200 and out.json()["overnight"] is False, out.text

    def test_overnight_unit(self):
        # unit: freeze clock to tomorrow 06:30 IST; open record today 22:00 -> overnight close with 8.5 h
        sys.path.insert(0, "/app/backend")
        import hr
        from core import set_tenant
        real = hr.datetime
        tomorrow = (datetime.now(IST) + timedelta(days=1)).replace(hour=6, minute=30, second=0, microsecond=0)

        class Fake(real):
            @classmethod
            def now(cls, tz=None):
                return tomorrow.astimezone(timezone.utc)

        emp_id, email = f"{TOK}-emp", f"{TOK.lower()}@example.com"
        MDB.employees.insert_one({"id": emp_id, "tenant_id": TEN, "email": email, "name": f"{TOK} Emp", "status": "active"})
        aid = f"{TOK}-att2"
        CREATED["attendance"].append(aid)
        MDB.attendance.insert_one({"id": aid, "tenant_id": TEN, "employee_id": emp_id, "date": datetime.now(IST).date().isoformat(), "check_in": "22:00",
                                   "check_out": None, "status": "present", "version": 1})
        member = {"user_id": f"{TOK}-u", "name": "TEST", "email": email, "role": "admin", "plan_modules": ["hr"], "read_only": False}

        async def go():
            set_tenant(TEN)
            hr.datetime = Fake
            try:
                return await hr.clock(member, "out")
            finally:
                hr.datetime = real
        try:
            out = asyncio.run(go())
        finally:
            MDB.employees.delete_one({"id": emp_id})
        assert out["overnight"] is True and out["hours"] == 8.5 and out["check_out_date"] == tomorrow.date().isoformat(), out


# ---------- Approvals ----------
class TestSelfApproval:
    def test_admin_cannot_approve_own(self, c, ids):
        aid = f"{TOK}-ap"
        CREATED["approvals"].append(aid)
        MDB.approvals.insert_one({"id": aid, "tenant_id": TEN, "entity": "tasks", "record_id": f"{TOK}-rec", "title": f"{TOK} approval", "amount": 1, "reason": "test",
                                  "approver_role": "admin", "levels": ["admin"], "level": 0, "status": "pending", "requested_by": ids["admin"], "requested_by_name": "Admin",
                                  "steps": [], "created_at": datetime.now(timezone.utc).isoformat()})
        items = c["admin"].get("/approvals").json()
        mine = next(a for a in items if a["id"] == aid)
        assert mine["can_decide"] is False
        r = c["admin"].post(f"/approvals/{aid}/approve", {"comment": ""})
        assert r.status_code == 403, r.text
        assert MDB.approvals.find_one({"id": aid})["status"] == "pending"


# ---------- GRN inspection ----------
class TestGRN:
    def test_receive_with_rejects(self, c):
        o, f = c["operations"], c["finance"]
        vendor = next(v for v in c["admin"].get("/v1/vendors").json()["items"] if v.get("status") == "active")
        wh = c["admin"].get("/v1/warehouses").json()["items"][0]
        item = c["admin"].get("/v1/items", params={"limit": 5}).json()["items"][0]
        po = o.post("/v1/purchase_orders", {"vendor_id": vendor["id"], "warehouse_id": wh["id"], "lines": [
            {"item_id": item["id"], "description": f"{TOK} a", "qty": 10, "rate": 100, "gst_rate": 18},
            {"item_id": item["id"], "description": f"{TOK} b", "qty": 5, "rate": 100, "gst_rate": 18}]})
        assert po.status_code == 201, po.text
        po = po.json()
        CREATED["purchase_orders"].append(po["id"])
        assert act(o, "purchase_orders", po["id"], "submit").json()["status"] == "approved"
        # line 1 invalid (rejected > received) -> whole receipt refused, no stock moved for line 0
        r = act(o, "purchase_orders", po["id"], "receive", {"quantities": {"0": 4, "1": 2}, "rejected": {"1": 3}})
        assert r.status_code == 422
        moved = MDB.stock_movements.count_documents({"tenant_id": TEN, "reference": po["number"]})
        S["grn_partial_moves"] = moved
        r = act(o, "purchase_orders", po["id"], "receive", {"quantities": {"0": 10}, "rejected": {"0": 3}, "inspection_note": f"{TOK} 3 dented"})
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["lines"][0]["accepted_qty"] == 7 and d["lines"][0]["rejected_qty"] == 3 and d["status"] == "partially_received"
        assert d["receipts"][-1]["inspection_note"].endswith("dented")
        st = sum(m["qty"] for m in MDB.stock_movements.find({"tenant_id": TEN, "reference": po["number"]}))
        # pending based on accepted: can receive 3 more on line 0, not 4
        assert act(o, "purchase_orders", po["id"], "receive", {"quantities": {"0": 4}}).status_code == 422
        b = act(o, "purchase_orders", po["id"], "bill")
        assert b.status_code == 200, b.text
        bill = f.get(f"/v1/bills/{b.json()['bill_id']}").json()
        CREATED["bills"].append(bill["id"])
        assert [l["qty"] for l in bill["lines"]] == [7], bill["lines"]
        lines = [{**bill["lines"][0], "qty": 9}]
        assert f.patch(f"/v1/bills/{bill['id']}", {"lines": lines}).status_code == 200
        m = act(f, "bills", bill["id"], "check_match").json()["match"]
        assert m["status"] == "exception" and any("rejected" in i for i in m["issues"]), m
        assert moved == 0, f"{moved} stock movements written by a refused receipt; accepted stock total={st}"
        assert st == 7 + moved * 0 or st == 7, st


# ---------- Payroll ----------
class TestPayroll:
    def test_finalize_locked_period_and_concurrency(self, c):
        h = c["hr"]
        month = "2019-0" + str(1 + int(uuid.uuid4().hex, 16) % 9)
        if MDB.payroll_runs.find_one({"tenant_id": TEN, "month": month}):
            pytest.skip("month in use")
        r = h.post("/v1/payroll_runs", {"month": month})
        assert r.status_code == 201, r.text
        run = r.json()
        CREATED["payroll_runs"].append(run["id"])
        if not run.get("employees"):
            pytest.skip("no employees in payroll run")
        assert act(h, "payroll_runs", run["id"], "submit").status_code == 200
        f = c["finance"]
        MDB.organizations.update_one({"tenant_id": TEN}, {"$set": {"books_locked_until": "2019-12-31"}})
        r = act(f, "payroll_runs", run["id"], "finalize")
        assert r.status_code == 422 and "locked" in r.text, r.text
        got = MDB.payroll_runs.find_one({"id": run["id"]})
        assert got["status"] == "submitted" and not got.get("journal_id")
        assert MDB.payslips.count_documents({"run_id": run["id"], "status": "final"}) == 0
        MDB.organizations.update_one({"tenant_id": TEN}, {"$set": {"books_locked_until": S["orig_lock"]}})
        rs = parallel(lambda: act(f, "payroll_runs", run["id"], "finalize"), lambda: act(c["admin"], "payroll_runs", run["id"], "finalize"))
        assert sorted(x.status_code for x in rs) == [200, 409], [x.text for x in rs]
        assert MDB.journals.count_documents({"tenant_id": TEN, "reference": run["number"]}) <= 1
        got = MDB.payroll_runs.find_one({"id": run["id"]})
        assert got["status"] == "finalized" and got["journal_id"]


# ---------- Iteration 17 retest of iteration 16 defects ----------
class TestIt17Retest:
    def _po(self, c):
        o = c["operations"]
        vendor = next(v for v in c["admin"].get("/v1/vendors").json()["items"] if v.get("status") == "active")
        wh = c["admin"].get("/v1/warehouses").json()["items"][0]
        item = c["admin"].get("/v1/items", params={"limit": 5}).json()["items"][0]
        po = o.post("/v1/purchase_orders", {"vendor_id": vendor["id"], "warehouse_id": wh["id"], "lines": [
            {"item_id": item["id"], "description": f"{TOK} a", "qty": 10, "rate": 100, "gst_rate": 18},
            {"item_id": item["id"], "description": f"{TOK} b", "qty": 5, "rate": 100, "gst_rate": 18}]}).json()
        CREATED["purchase_orders"].append(po["id"])
        assert act(o, "purchase_orders", po["id"], "submit").json()["status"] == "approved"
        return po

    # (1) invalid later line -> 422 and no stock moves; concurrent -> [200,409]
    def test_po_atomic_receive(self, c):
        o = c["operations"]
        po = self._po(c)
        r = act(o, "purchase_orders", po["id"], "receive", {"quantities": {"0": 4, "1": 2}, "rejected": {"1": 3}})
        assert r.status_code == 422, r.text
        assert MDB.stock_movements.count_documents({"tenant_id": TEN, "reference": po["number"]}) == 0
        got = MDB.purchase_orders.find_one({"id": po["id"]})
        assert got["status"] == "approved" and not got.get("receipts")
        r = act(o, "purchase_orders", po["id"], "receive", {"quantities": {"0": 4, "1": 99}})
        assert r.status_code == 422 and MDB.stock_movements.count_documents({"tenant_id": TEN, "reference": po["number"]}) == 0
        rs = parallel(lambda: act(o, "purchase_orders", po["id"], "receive", {"quantities": {"0": 2}}),
                      lambda: act(c["admin"], "purchase_orders", po["id"], "receive", {"quantities": {"0": 2}}))
        codes = sorted(x.status_code for x in rs)
        print("concurrent receive codes", codes)
        assert set(codes) <= {200, 409} and 200 in codes, [x.text for x in rs]
        ok = codes.count(200)
        st = sum(m["qty"] for m in MDB.stock_movements.find({"tenant_id": TEN, "reference": po["number"]}))
        assert st == 2 * ok, (st, codes)
        d = c["operations"].get(f"/v1/purchase_orders/{po['id']}").json()
        assert d["lines"][0]["received_qty"] == 2 * ok and len(d["receipts"]) == ok

    # (3) staff pre-registration per policy
    @pytest.mark.parametrize("policy,exp", [("none", "approved"), ("walk_ins", "approved"), ("all", "pending_approval")])
    def test_prereg_policy(self, c, ids, policy, exp):
        assert c["admin"].s.put(BASE + "/reception/settings", json={"host_approval": policy}).status_code == 200
        try:
            start = datetime.now(IST)
            r = c["operations"].post("/v1/visitors", {"visitor_name": f"{TOK} Pre {policy}", "phone": "+91 90000 00021", "purpose": "Vendor", "host_id": ids["member"],
                                                      "valid_from": ist(start), "valid_until": ist(start + timedelta(hours=6))})
            assert r.status_code == 201, r.text
            CREATED["visitors"].append(r.json()["id"])
            assert r.json()["status"] == exp, r.json()["status"]
            if exp == "approved":
                assert r.json().get("approved_by") == "Site policy (pre-registered)", r.json().get("approved_by")
        finally:
            c["admin"].s.put(BASE + "/reception/settings", json={"host_approval": "none"})

    # (4) losing concurrent verify does not consume a pass number
    def test_pass_seq_no_gaps(self, c, ids):
        o = c["operations"]
        start = datetime.now(IST)
        vids = []
        for n in range(2):
            r = o.post("/v1/visitors", {"visitor_name": f"{TOK} Seq{n}", "phone": "+91 90000 00031", "purpose": "Vendor", "host_id": ids["member"],
                                        "valid_from": ist(start), "valid_until": ist(start + timedelta(hours=6))})
            assert r.status_code == 201 and r.json()["status"] == "approved", r.text
            CREATED["visitors"].append(r.json()["id"])
            MDB.visitors.update_one({"id": r.json()["id"]}, {"$set": {"photo_skipped_reason": "TEST"}})
            vids.append(r.json()["id"])
        body = {"visual_id_check": True}
        rs = parallel(*[(lambda cl=cl: act(cl, "visitors", vids[0], "verify_checkin", body)) for cl in (o, c["admin"], o, c["admin"])])
        codes = sorted(x.status_code for x in rs)
        assert codes == [200, 409, 409, 409], codes
        p1 = next(x for x in rs if x.status_code == 200).json()["pass_number"]
        r2_ = act(o, "visitors", vids[1], "verify_checkin", body)
        assert r2_.status_code == 200, r2_.text
        p2 = r2_.json()["pass_number"]
        assert int(p2[-4:]) == int(p1[-4:]) + 1, (p1, p2)
        for v in vids:
            act(o, "visitors", v, "check_out")

    # (5) monthly anchor day kept across chain
    def test_monthly_anchor_chain(self, c):
        r = c["admin"].post("/v1/tasks", {"title": f"{TOK} anchor", "recurrence": "monthly", "due_date": "2027-01-31"})
        t = r.json()
        CREATED["tasks"].append(t["id"])
        dues = []
        for _ in range(3):
            assert c["admin"].patch(f"/v1/tasks/{t['id']}", {"status": "done"}).status_code == 200
            t = MDB.tasks.find_one({"recurs_from": t["id"]}, {"_id": 0})
            CREATED["tasks"].append(t["id"])
            dues.append(t["due_date"])
        assert dues == ["2027-02-28", "2027-03-31", "2027-04-30"], dues

    # (6) attendance: 2-7 day old open -> exception; today exception allows new check-in
    @pytest.mark.parametrize("today_exception", [False, True])
    def test_attendance_old_open_and_today_exception(self, c, today_exception):
        emp = MDB.employees.find_one({"tenant_id": TEN, "email": "ec.member+clerk_test@example.com"})
        now = datetime.now(IST)
        days = [(now.date() - timedelta(days=k)).isoformat() for k in range(0, 9)]
        backup = list(MDB.attendance.find({"tenant_id": TEN, "employee_id": emp["id"], "date": {"$in": days}}, {"_id": 0}))
        MDB.attendance.delete_many({"id": {"$in": [d["id"] for d in backup]}})
        mk = lambda k, status="present", co=None: {"id": f"{TOK}-a{k}-{status}", "tenant_id": TEN, "employee_id": emp["id"], "employee_name": emp.get("name"),
                                                  "date": days[k], "check_in": "09:00", "check_out": co, "status": status, "version": 1, "created_at": now.isoformat()}
        recs = [mk(3), mk(7), mk(8)] + ([mk(0, "exception")] if today_exception else [])
        try:
            MDB.attendance.insert_many([dict(x) for x in recs])
            CREATED["attendance"].extend(x["id"] for x in recs)
            r = c["member"].post("/hr/attendance/in")
            if r.ok:
                CREATED["attendance"].append(r.json()["id"])
            assert r.status_code in (200, 201), r.text
            st = {x["id"]: MDB.attendance.find_one({"id": x["id"]})["status"] for x in recs}
            assert st[recs[0]["id"]] == "exception" and st[recs[1]["id"]] == "exception" and st[recs[2]["id"]] == "present", st
            assert c["member"].post("/hr/attendance/in").status_code == 409
            assert c["member"].post("/hr/attendance/out").status_code == 200
        finally:
            MDB.attendance.delete_many({"employee_id": emp["id"], "date": {"$in": days}, "tenant_id": TEN})
            if backup:
                MDB.attendance.insert_many(backup)
