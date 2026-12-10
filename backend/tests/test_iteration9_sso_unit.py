# Iteration 9: in-process unit test for sso_put domain ownership (non-super tenant admin). Run alone with -n 0.
import asyncio
import os
import sys

import pytest
from fastapi import HTTPException

sys.path.insert(0, "/app/backend")
from dotenv import load_dotenv  # noqa: E402

load_dotenv("/app/backend/.env")
from pymongo import MongoClient  # noqa: E402

import core  # noqa: E402
import workspace  # noqa: E402

MDB = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
TID = "TEST_sso_" + os.urandom(4).hex()
LOOP = asyncio.new_event_loop()
ADMIN = {"user_id": TID + "_a", "name": "TEST_A", "role": "admin", "email": "boss@acme-test9.com", "read_only": False, "is_super": False}


def run(body, member=ADMIN):
    async def go():
        core.set_tenant(TID)
        return await workspace.sso_put(body, member)
    return LOOP.run_until_complete(go())


@pytest.fixture(scope="module", autouse=True)
def setup():
    MDB.organizations.insert_one({"tenant_id": TID, "name": "TEST_SSO Org", "status": "active"})
    yield
    MDB.organizations.delete_one({"tenant_id": TID})
    MDB.audit_logs.delete_many({"tenant_id": TID})


def status(body, member=ADMIN):
    try:
        run(body, member)
        return 200
    except HTTPException as e:
        return e.status_code


def test_own_domain_ok():
    assert status({"enabled": True, "provider": "google", "domains": ["acme-test9.com"]}) == 200


def test_subdomain_ok():
    assert status({"enabled": True, "provider": "google", "domains": ["eu.acme-test9.com"]}) == 200


def test_other_domain_forbidden():
    assert status({"enabled": True, "provider": "google", "domains": ["infosys.com"]}) == 403
    assert status({"enabled": True, "provider": "google", "domains": ["evilacme-test9.com"]}) == 403


def test_public_domain_422():
    assert status({"enabled": True, "provider": "google", "domains": ["gmail.com"]}) == 422


def test_super_admin_any():
    assert status({"enabled": True, "provider": "google", "domains": [f"{TID.lower().replace('_', '-')}.example.org"]}, {**ADMIN, "is_super": True}) == 200
