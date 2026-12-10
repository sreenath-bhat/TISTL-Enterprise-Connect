# Iteration 11: in-process compliance_daily runner (scoped to a TEST tenant via db proxy, email mocked) + _periods due-date rules. Run alone: pytest <file> -n 0
import asyncio
import os
import sys
import uuid
from datetime import date, timedelta

import pytest

sys.path.insert(0, "/app/backend")
from dotenv import load_dotenv  # noqa: E402

load_dotenv("/app/backend/.env")
from pymongo import MongoClient  # noqa: E402

import compliance  # noqa: E402
import core  # noqa: E402
import emailer  # noqa: E402

MDB = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
LOOP = asyncio.new_event_loop()
TID = "TEST_it11c_" + uuid.uuid4().hex[:6]
SENT = []


class _Orgs:
    def __init__(self, real):
        self.real = real

    def find(self, q, *a, **k):
        return self.real.find({**q, "tenant_id": TID}, *a, **k)

    def __getattr__(self, n):
        return getattr(self.real, n)


class _DB:
    def __init__(self, real):
        self.real = real

    def __getattr__(self, n):
        return _Orgs(self.real.organizations) if n == "organizations" else getattr(self.real, n)


@pytest.fixture(scope="module", autouse=True)
def setup():
    mp = pytest.MonkeyPatch()
    mp.setattr(compliance, "db", _DB(core.db))

    async def fake_send(**kw):
        SENT.append(kw)
        return True
    mp.setattr(emailer, "send_email", fake_send)
    MDB.organizations.insert_one({"tenant_id": TID, "name": "TEST_it11c org", "status": "active"})
    MDB.users.insert_many([{"user_id": TID + "_fin", "tenant_id": TID, "role": "finance", "email": "fin@it11c.test", "name": "TEST Fin", "status": "active"},
                           {"user_id": TID + "_adm", "tenant_id": TID, "role": "admin", "email": "adm@it11c.test", "name": "TEST Adm", "status": "active"},
                           {"user_id": TID + "_hrx", "tenant_id": TID, "role": "hr", "email": "hr@it11c.test", "name": "TEST HR revoked", "status": "revoked"}])
    yield
    mp.undo()
    for coll in ("organizations", "users", "compliance_items", "tasks", "audit_logs", "counters"):
        MDB[coll].delete_many({"tenant_id": TID})


def run(coro):
    return LOOP.run_until_complete(coro)


def test_daily_creates_tasks_emails_once_and_marks_overdue():
    MDB.compliance_items.insert_one({"id": TID + "_old", "tenant_id": TID, "code": "GSTR1", "law": "GST", "title": "TEST old", "period": "1999-01",
                                     "period_start": "1999-01-01", "due_date": "1999-02-11", "owner_role": "finance", "status": "pending", "task_id": "x-done"})
    n = run(compliance.compliance_daily())
    assert n["created"] > 0 and n["tasks"] > 0, n
    horizon = (date.today() + timedelta(days=7)).isoformat()
    soon = list(MDB.compliance_items.find({"tenant_id": TID, "due_date": {"$lte": horizon}, "id": {"$ne": TID + "_old"}}))
    assert soon and all(i.get("task_id") for i in soon)
    for i in soon:
        t = MDB.tasks.find_one({"id": i["task_id"]})
        assert t["priority"] == "high" and t["team"] == "compliance" and t["due_date"] == i["due_date"]
        exp = TID + ("_fin" if i["owner_role"] == "finance" else "_adm")  # hr user revoked -> admin fallback
        assert t["assignee_id"] == exp, (i["code"], t["assignee_id"])
    later = list(MDB.compliance_items.find({"tenant_id": TID, "due_date": {"$gt": horizon}}))
    assert later and not any(i.get("task_id") for i in later)
    assert len(SENT) == n["tasks"]
    assert MDB.compliance_items.find_one({"id": TID + "_old"})["status"] == "overdue"
    past = list(MDB.compliance_items.find({"tenant_id": TID, "due_date": {"$lt": date.today().isoformat()}}))
    assert all(i["status"] == "overdue" for i in past)
    before = len(SENT)
    n2 = run(compliance.compliance_daily())
    assert n2["created"] == 0 and n2["tasks"] == 0 and len(SENT) == before, n2


def test_periods_rules():
    got = {(lbl, due) for _, lbl, due in compliance._periods("TDS_DEP", date(2027, 4, 1), date(2027, 5, 31))}
    assert ("2027-03", date(2027, 4, 30)) in got and ("2027-04", date(2027, 5, 7)) in got
    q = {(lbl, due) for _, lbl, due in compliance._periods("TDS_24Q", date(2026, 1, 1), date(2027, 12, 31))}
    assert ("Q3 FY2026-27", date(2027, 1, 31)) in q and ("Q4 FY2026-27", date(2027, 5, 31)) in q and ("Q1 FY2026-27", date(2026, 7, 31)) in q
    f16 = list(compliance._periods("FORM16", date(2027, 6, 1), date(2027, 6, 30)))
    assert f16 and f16[0][1] == "FY2026-27" and f16[0][2] == date(2027, 6, 15)


def test_periods_gstr9_far_due():
    g = list(compliance._periods("GSTR9", date(2026, 12, 1), date(2027, 1, 31)))
    assert g and g[0][2] == date(2026, 12, 31) and g[0][1] == "FY2025-26", g


def test_auto_match_rule_in_locked_period_does_not_abort():
    # Statement rules: a rule-matched line dated inside a locked period must not abort auto-match/import (expect skip, not 422)
    import lifecycle
    from fastapi import HTTPException
    MDB.organizations.update_one({"tenant_id": TID}, {"$set": {"books_locked_until": "2026-06-30"}})
    MDB.bank_rules.insert_one({"id": TID + "_r", "tenant_id": TID, "name": "TEST r", "contains": "TESTLOCK", "direction": "any", "account_code": "5350",
                               "status": "active", "priority": 1, "hits": 0, "created_at": "2026-01-01"})
    MDB.bank_lines.insert_many([{"id": TID + "_l1", "tenant_id": TID, "date": "2026-05-01", "amount": -10.0, "description": "TESTLOCK old", "reference": "", "status": "unmatched"},
                                {"id": TID + "_l2", "tenant_id": TID, "date": "2026-12-01", "amount": -11.0, "description": "TESTLOCK new", "reference": "", "status": "unmatched"}])
    m = {"user_id": TID + "_fin", "name": "TEST Fin", "role": "finance", "email": "fin@it11c.test", "plan_modules": ["finance", "work"], "read_only": False}

    async def go():
        core.set_tenant(TID)
        return await lifecycle.auto_match(m)
    try:
        res = run(go())
        err = None
    except HTTPException as e:
        res, err = None, e.detail
    finally:
        jids = [x.get("journal_id") for x in MDB.bank_lines.find({"tenant_id": TID}) if x.get("journal_id")]
        MDB.journals.delete_many({"id": {"$in": jids}})
        MDB.bank_lines.delete_many({"tenant_id": TID})
        MDB.bank_rules.delete_many({"tenant_id": TID})
    assert err is None, f"auto_match aborted: {err}"
    assert res["rule_booked"] == 1
