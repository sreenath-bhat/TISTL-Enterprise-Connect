# Iteration 4: SEC-001 full fix retest - every ticket response to a member is redacted (list/detail/actions/PATCH), _history filtering, KeyError guard
import os

import pytest
from pymongo import MongoClient

SECRET = "TEST_IT4_INTERNAL_SECRET"
CREATED = []


def _db():
    env = dict(l.strip().split("=", 1) for l in open("/app/backend/.env") if "=" in l)
    return MongoClient(env["MONGO_URL"].strip('"'))[env["DB_NAME"].strip('"')]


@pytest.fixture(scope="module", autouse=True)
def cleanup():
    yield
    if CREATED:
        d = _db()
        d.tickets.delete_many({"id": {"$in": CREATED}})
        d.audit_logs.delete_many({"record_id": {"$in": CREATED}})


@pytest.fixture(scope="module")
def ticket(c):
    r = c["member"].post("/v1/tickets", {"subject": "TEST_it4 sec001", "priority": "low", "description": "TEST"})
    assert r.status_code == 201, r.text
    t = r.json()
    CREATED.append(t["id"])
    r = c["support"].post(f"/v1/tickets/{t['id']}/actions/reply", {"message": SECRET, "internal": True})
    assert r.status_code == 200, r.text
    assert any(e.get("internal") and e["message"] == SECRET for e in r.json()["thread"]), "support response must include internal note"
    r = c["support"].post(f"/v1/tickets/{t['id']}/actions/reply", {"message": "TEST_it4 public"})
    assert r.status_code == 200, r.text
    return t


def _clean(r):
    assert r.status_code == 200, r.text
    assert SECRET not in r.text
    body = r.json()
    items = body["items"] if "items" in body else [body]
    for t in items:
        assert all(not e.get("internal") for e in t.get("thread", []))


def test_member_list(c, ticket):
    _clean(c["member"].get("/v1/tickets", params={"limit": 500}))


def test_member_detail_and_history(c, ticket):
    r = c["member"].get(f"/v1/tickets/{ticket['id']}")
    _clean(r)
    acts = [h["action"] for h in r.json()["_history"]]
    assert "internal_note" not in acts
    assert "reply" in acts


def test_support_history_has_internal_note(c, ticket):
    d = c["support"].get(f"/v1/tickets/{ticket['id']}").json()
    acts = [h["action"] for h in d["_history"]]
    assert "internal_note" in acts and "reply" in acts
    assert any(e.get("internal") for e in d["thread"])


def test_member_reply(c, ticket):
    r = c["member"].post(f"/v1/tickets/{ticket['id']}/actions/reply", {"message": "TEST_it4 member reply"})
    _clean(r)
    assert any(e["message"] == "TEST_it4 member reply" for e in r.json()["thread"])


def test_member_patch(c, ticket):
    r = c["member"].patch(f"/v1/tickets/{ticket['id']}", {"description": "TEST_it4 updated"})
    _clean(r)
    assert r.json()["description"] == "TEST_it4 updated"


def test_member_rate_and_reopen(c, ticket):
    assert c["support"].post(f"/v1/tickets/{ticket['id']}/actions/resolve").status_code == 200
    r = c["member"].post(f"/v1/tickets/{ticket['id']}/actions/rate", {"rating": 4, "comment": "TEST"})
    _clean(r)
    assert r.json()["csat"] == 4
    r = c["member"].post(f"/v1/tickets/{ticket['id']}/actions/reopen")
    _clean(r)
    assert r.json()["status"] == "open"


@pytest.mark.parametrize("role", ["support", "admin"])
def test_agents_still_see_internal(c, ticket, role):
    lst = c[role].get("/v1/tickets", params={"limit": 500}).json()["items"]
    t = next(x for x in lst if x["id"] == ticket["id"])
    assert any(e.get("internal") and e["message"] == SECRET for e in t["thread"])
    d = c[role].get(f"/v1/tickets/{ticket['id']}").json()
    assert any(e.get("internal") and e["message"] == SECRET for e in d["thread"])


def test_member_cannot_add_internal(c, ticket):
    assert c["member"].post(f"/v1/tickets/{ticket['id']}/actions/reply", {"message": "x", "internal": True}).status_code == 403


def test_member_cannot_overwrite_thread_via_patch(c, ticket):
    r = c["member"].patch(f"/v1/tickets/{ticket['id']}", {"thread": []})
    assert r.status_code in (200, 409, 422)
    d = c["support"].get(f"/v1/tickets/{ticket['id']}").json()
    assert any(e.get("internal") and e["message"] == SECRET for e in d["thread"]), "member PATCH wiped thread"


def test_legacy_entry_without_internal_key(c, ticket):
    # inject a legacy-style thread entry (no 'internal' key) into our own TEST ticket
    _db().tickets.update_one({"id": ticket["id"]}, {"$push": {"thread": {"id": "TEST_legacy", "author": "legacy", "message": "TEST_legacy msg", "at": "2026-01-01T00:00:00+00:00"}}})
    for role in ("member", "support"):
        r = c[role].get(f"/v1/tickets/{ticket['id']}")
        assert r.status_code == 200, r.text
        assert any(e["message"] == "TEST_legacy msg" for e in r.json()["thread"])
    r = c["member"].get("/v1/tickets", params={"limit": 500})
    assert r.status_code == 200
