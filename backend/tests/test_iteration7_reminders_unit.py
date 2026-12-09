# Iteration 7: in-process unit tests for run_reminders (IST day count, sent/failed status, retry, idempotency). Emailer is mocked; run alone with -n 0.
import asyncio
import os
import sys
from datetime import datetime, timedelta, timezone

import pytest

sys.path.insert(0, "/app/backend")
from dotenv import load_dotenv  # noqa: E402

load_dotenv("/app/backend/.env")
from pymongo import MongoClient  # noqa: E402

import billing  # noqa: E402

MDB = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
TID = "TEST_rem_" + os.urandom(4).hex()
IST_TODAY = (datetime.now(timezone.utc) + timedelta(hours=5, minutes=30)).date()
EXP = (IST_TODAY + timedelta(days=3)).isoformat()
LOOP = asyncio.new_event_loop()
CALLS = []


def run(c):
    return LOOP.run_until_complete(c)


@pytest.fixture(scope="module", autouse=True)
def setup():
    demo = MDB.organizations.find_one({"tenant_id": "tistl-demo"}, {"subscription.expiry_date": 1})
    assert demo["subscription"]["expiry_date"] > (IST_TODAY + timedelta(days=7)).isoformat(), "demo expiry inside window; aborting to avoid emailing"
    MDB.organizations.insert_one({"tenant_id": TID, "name": "TEST_Reminder Org", "status": "active",
                                  "subscription": {"plan_name": "Basic", "expiry_date": EXP}})
    MDB.users.insert_many([{"user_id": TID + "_a1", "tenant_id": TID, "role": "admin", "status": "active", "email": "a1@test.invalid"},
                           {"user_id": TID + "_a2", "tenant_id": TID, "role": "admin", "status": "active", "email": "a2@test.invalid"}])
    yield
    MDB.organizations.delete_one({"tenant_id": TID})
    MDB.users.delete_many({"user_id": {"$in": [TID + "_a1", TID + "_a2"]}})
    MDB.reminders.delete_many({"tenant_id": TID})


def mock(result):
    async def f(base, email, org, plan, exp, days):
        CALLS.append((email, days))
        return result(email) if callable(result) else result
    billing.emailer.send_expiry_reminder = f


def rem():
    return MDB.reminders.find_one({"_id": f"{TID}:{EXP}"})


class TestReminders:
    def test_1_all_fail_marked_failed(self):
        CALLS.clear()
        mock(False)
        run(billing.run_reminders("https://x", "TEST_run1"))
        assert len(CALLS) == 2
        assert all(d == 3 for _, d in CALLS), CALLS  # IST calendar-day diff, same as banner
        assert rem()["status"] == "failed"

    def test_2_failed_retried_and_partial_success_marks_sent(self):
        CALLS.clear()
        mock(lambda e: e.startswith("a1"))
        run(billing.run_reminders("https://x", "TEST_run2"))
        assert len(CALLS) == 2, "failed reminder was not retried"
        assert rem()["status"] == "sent"

    def test_3_sent_is_idempotent(self):
        CALLS.clear()
        mock(True)
        run(billing.run_reminders("https://x", "TEST_run3"))
        assert CALLS == [], "already-sent reminder re-sent"
