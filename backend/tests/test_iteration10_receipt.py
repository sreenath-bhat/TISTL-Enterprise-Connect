# Iteration 10: AI receipt scanning (/api/expenses/scan) — real Claude call via Emergent key; sequential, long timeouts.
import io
import os
import sys

import pytest
import requests
from dotenv import load_dotenv

sys.path.insert(0, os.path.dirname(__file__))
from conftest import BASE  # noqa: E402

load_dotenv("/app/backend/.env")
from pymongo import MongoClient  # noqa: E402

MDB = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
FILES, CLAIMS = [], []


@pytest.fixture(scope="module", autouse=True)
def cleanup():
    yield
    MDB.expense_claims.delete_many({"id": {"$in": CLAIMS}})
    MDB.files.delete_many({"id": {"$in": FILES}})


def upload(c, role, name, data, ctype):
    r = c[role].s.post(BASE + "/files", files={"file": (name, data, ctype)}, timeout=60)
    assert r.status_code == 201, r.text
    FILES.append(r.json()["file_id"])
    return r.json()["file_id"]


def scan(c, role, fid):
    return c[role].s.post(BASE + "/expenses/scan", json={"file_id": fid}, timeout=150)


def test_scan_receipt_creates_draft(c):
    fid = upload(c, "member", "TEST_receipt.jpg", open("/app/backend/tests/fixtures/receipt.jpg", "rb").read(), "image/jpeg")
    r = scan(c, "member", fid)
    assert r.status_code == 201, r.text
    d = r.json()
    CLAIMS.append(d["id"])
    print("SCAN RESULT", {k: d.get(k) for k in ("amount", "date", "category", "merchant", "status", "scan_confidence")})
    assert d["status"] == "draft" and d["kind"] == "claim" and d["scanned"] is True and d["file_id"] == fid
    assert d["amount"] == 378, d["amount"]
    assert d["category"] == "food" and d["date"] == "2026-12-05"
    assert "saravana" in d["merchant"].lower()
    g = c["member"].get(f"/v1/expense_claims/{d['id']}")
    assert g.status_code == 200 and g.json()["amount"] == 378
    p = c["member"].patch(f"/v1/expense_claims/{d['id']}", {"amount": 370, "purpose": "TEST_ team lunch", "version": g.json().get("version")})
    assert p.status_code == 200 and p.json()["amount"] == 370, p.text
    s = c["member"].post(f"/v1/expense_claims/{d['id']}/actions/submit")
    assert s.status_code == 200, s.text
    assert s.json()["status"] in ("submitted", "pending_approval", "approved")


def test_other_users_file_and_pdf_rejected(c):
    fid = upload(c, "hr", "TEST_receipt2.jpg", open("/app/backend/tests/fixtures/receipt.jpg", "rb").read(), "image/jpeg")
    assert scan(c, "member", fid).status_code == 422
    pdf = upload(c, "member", "TEST_doc.pdf", b"%PDF-1.4 test", "application/pdf")
    assert scan(c, "member", pdf).status_code == 422
    assert scan(c, "member", "nope").status_code == 422


def test_non_receipt_photo_422(c):
    from PIL import Image, ImageDraw
    img = Image.new("RGB", (640, 480), (120, 170, 220))
    dr = ImageDraw.Draw(img)
    dr.rectangle([0, 330, 640, 480], fill=(60, 140, 60))
    dr.ellipse([480, 40, 580, 140], fill=(250, 220, 60))
    dr.polygon([(100, 330), (220, 150), (340, 330)], fill=(110, 90, 80))
    dr.rectangle([380, 230, 470, 330], fill=(170, 60, 50))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    fid = upload(c, "member", "TEST_landscape.png", buf.getvalue(), "image/png")
    r = scan(c, "member", fid)
    if r.status_code == 201:
        CLAIMS.append(r.json()["id"])
    assert r.status_code == 422, r.text
