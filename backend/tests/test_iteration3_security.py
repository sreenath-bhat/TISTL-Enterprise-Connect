# Iteration 3: SEC-001 (internal ticket notes hidden from members) and SEC-002 (CORS credentials) retest
import pytest
import requests

from conftest import BASE

SECRET = "TEST_INTERNAL_SECRET_NOTE"


@pytest.fixture(scope="module")
def ticket(c):
    r = c["member"].post("/v1/tickets", {"subject": "TEST_sec001 ticket", "priority": "low", "description": "TEST"})
    assert r.status_code == 201, r.text
    t = r.json()
    r = c["support"].post(f"/v1/tickets/{t['id']}/actions/reply", {"message": SECRET, "internal": True})
    assert r.status_code == 200, r.text
    r = c["support"].post(f"/v1/tickets/{t['id']}/actions/reply", {"message": "TEST_public reply"})
    assert r.status_code == 200, r.text
    return t


def _find(items, tid):
    return next(x for x in items if x["id"] == tid)


# SEC-001 list
def test_member_list_hides_internal(c, ticket):
    r = c["member"].get("/v1/tickets", params={"limit": 500})
    assert r.status_code == 200
    t = _find(r.json()["items"], ticket["id"])
    assert all(not e.get("internal") for e in t["thread"])
    assert SECRET not in str(t)
    assert any(e["message"] == "TEST_public reply" for e in t["thread"])


def test_member_list_search_hides_internal(c, ticket):
    r = c["member"].get("/v1/tickets", params={"q": "TEST_sec001"})
    assert r.status_code == 200
    assert SECRET not in r.text


# SEC-001 detail
def test_member_detail_hides_internal(c, ticket):
    r = c["member"].get(f"/v1/tickets/{ticket['id']}")
    assert r.status_code == 200
    assert SECRET not in r.text, "internal note leaked in detail (thread or _history)"


@pytest.mark.parametrize("role", ["support", "admin"])
def test_agents_see_internal(c, ticket, role):
    r = c[role].get("/v1/tickets", params={"limit": 500})
    t = _find(r.json()["items"], ticket["id"])
    assert any(e.get("internal") and e["message"] == SECRET for e in t["thread"])
    d = c[role].get(f"/v1/tickets/{ticket['id']}").json()
    assert any(e.get("internal") and e["message"] == SECRET for e in d["thread"])


def test_member_cannot_add_internal(c, ticket):
    r = c["member"].post(f"/v1/tickets/{ticket['id']}/actions/reply", {"message": "x", "internal": True})
    assert r.status_code == 403


# Other leak paths: action responses returned to the member
def test_member_reply_response_hides_internal(c, ticket):
    r = c["member"].post(f"/v1/tickets/{ticket['id']}/actions/reply", {"message": "TEST_member reply"})
    assert r.status_code == 200, r.text
    assert SECRET not in r.text, "member reply action response leaks internal note"


def test_member_resolve_or_rate_response_hides_internal(c, ticket):
    r = c["support"].post(f"/v1/tickets/{ticket['id']}/actions/resolve")
    assert r.status_code == 200, r.text
    r = c["member"].post(f"/v1/tickets/{ticket['id']}/actions/rate", {"rating": 5, "score": 5, "comment": "TEST"})
    print("rate", r.status_code, r.text[:200])
    r2 = c["member"].post(f"/v1/tickets/{ticket['id']}/actions/reopen")
    print("reopen", r2.status_code, r2.text[:200])
    leaks = [n for n, x in (("rate", r), ("reopen", r2)) if x.status_code == 200 and SECRET in x.text]
    assert not leaks, f"leak in {leaks}"


def test_member_patch_response_hides_internal(c, ticket):
    r = c["member"].patch(f"/v1/tickets/{ticket['id']}", {"description": "TEST_updated"})
    print("patch", r.status_code, r.text[:200])
    if r.status_code == 200:
        assert SECRET not in r.text, "member PATCH response leaks internal note"


# SEC-002 CORS
@pytest.mark.parametrize("method", ["OPTIONS", "GET"])
def test_cors_no_credentials_for_foreign_origin(method):
    h = {"Origin": "https://evil.example", "Access-Control-Request-Method": "GET",
         "Access-Control-Request-Headers": "authorization"}
    r = requests.request(method, BASE + "/", headers=h, timeout=30)
    print(method, r.status_code, {k: v for k, v in r.headers.items() if k.lower().startswith("access-control")})
    assert r.headers.get("access-control-allow-credentials", "").lower() != "true"
    acao = r.headers.get("access-control-allow-origin")
    assert acao in (None, "*") or acao != "https://evil.example" or \
        r.headers.get("access-control-allow-credentials", "").lower() != "true"
