"""Iter 97 — Chat exports (customer + staff bulk).

Covers:
  - GET /api/me/chat/export?format=csv|txt (customer auth, 401 otherwise).
  - GET /api/chat/export-bulk range presets (today|week|30d|all|custom), format
    (csv|txt|zip), conversation_ids filter, status filter, invalid range → 400.
  - ZIP archive contains `_report.csv` and at least one `transcripts/*.txt`.
  - Regression: /api/chat/conversations/{cid}/export still returns CSV/TXT.
"""
import csv
import io
import os
import zipfile

import bcrypt
import pytest
import requests
from pymongo import MongoClient

from conftest import TEST_SUPERADMIN_EMAIL, TEST_SUPERADMIN_PASSWORD

BASE = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE}/api"
MONGO_URL = os.environ["MONGO_URL"]
DB_NAME = os.environ.get("DB_NAME", "test_database")

CUST_PHONE = "9019069059"  # manju nath s a — seeded per test_credentials
HANDOFF_PHONE = "8009887797"  # ephemeral handoff for bulk tests
TEST_TAG = "TEST_iter97"


def _mongo():
    return MongoClient(MONGO_URL)[DB_NAME]


def _login_admin():
    r = requests.post(f"{API}/auth/login",
                      json={"email": TEST_SUPERADMIN_EMAIL,
                            "password": TEST_SUPERADMIN_PASSWORD}, timeout=15)
    assert r.status_code == 200, r.text
    j = r.json()
    if not j.get("requires_otp"):
        return j["access_token"]
    cid = j["challenge_id"]
    otp = "12345678"
    hashed = bcrypt.hashpw(otp.encode(), bcrypt.gensalt(rounds=10)).decode()
    _mongo()["login_otps"].update_one(
        {"id": cid}, {"$set": {"otp_hash": hashed, "attempts": 0}}
    )
    r2 = requests.post(f"{API}/auth/login/verify-otp",
                       json={"challenge_id": cid, "otp": otp}, timeout=15)
    assert r2.status_code == 200, r2.text
    return r2.json()["access_token"]


def _login_customer(phone: str):
    r1 = requests.post(f"{API}/public/customer/login/otp",
                       json={"phone": phone}, timeout=15)
    if r1.status_code != 200:
        pytest.skip(f"Customer {phone} not seeded: {r1.text}")
    dev = r1.json().get("dev_otp")
    if not dev:
        pytest.skip("dev_otp not returned; cannot verify customer login")
    r2 = requests.post(f"{API}/public/customer/login/verify",
                       json={"phone": phone, "otp": dev}, timeout=15)
    assert r2.status_code == 200, r2.text
    return r2.json()["token"]


@pytest.fixture(scope="module")
def admin_h():
    return {"Authorization": f"Bearer {_login_admin()}"}


@pytest.fixture(scope="module")
def customer_h():
    return {"Authorization": f"Bearer {_login_customer(CUST_PHONE)}"}


@pytest.fixture(scope="module")
def seeded_conv(admin_h):
    """Kick off a public chat handoff so we have at least one conv/msg."""
    r = requests.post(f"{API}/public/chat/handoff", json={
        "name": f"{TEST_TAG} visitor", "phone": HANDOFF_PHONE, "topic": "billing",
        "initial_message": "iter97 seeding message", "is_existing": False,
    }, timeout=15)
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture(scope="module", autouse=True)
def _cleanup(seeded_conv):
    yield
    db = _mongo()
    db["chat_conversations"].delete_many({"customer_phone": HANDOFF_PHONE})
    db["chat_messages"].delete_many({"customer_phone": HANDOFF_PHONE})


# --------------------------------------------------- 1. customer export
class TestCustomerExport:
    def test_export_requires_customer_auth(self):
        r = requests.get(f"{API}/me/chat/export?format=csv", timeout=15)
        assert r.status_code in (401, 403), r.text

    def test_export_csv_customer(self, customer_h):
        r = requests.get(f"{API}/me/chat/export?format=csv",
                         headers=customer_h, timeout=20)
        assert r.status_code == 200, r.text
        assert "text/csv" in r.headers.get("content-type", "")
        cd = r.headers.get("content-disposition", "")
        assert "attachment" in cd and "rescigo_chat_" in cd and ".csv" in cd
        # Parse header row
        rows = list(csv.reader(io.StringIO(r.text)))
        assert rows and rows[0] == ["Timestamp", "Sender", "Sender Type", "Message"]

    def test_export_txt_customer(self, customer_h):
        r = requests.get(f"{API}/me/chat/export?format=txt",
                         headers=customer_h, timeout=20)
        assert r.status_code == 200, r.text
        assert "text/plain" in r.headers.get("content-type", "")
        cd = r.headers.get("content-disposition", "")
        assert "rescigo_chat_" in cd and ".txt" in cd
        assert "Rescigo Chat" in r.text
        assert "Conversation ID" in r.text

    def test_export_invalid_format(self, customer_h):
        r = requests.get(f"{API}/me/chat/export?format=xls",
                         headers=customer_h, timeout=10)
        assert r.status_code == 422


# --------------------------------------------------- 2. staff bulk export
class TestBulkExport:
    def test_bulk_requires_staff_auth(self):
        r = requests.get(f"{API}/chat/export-bulk?range=today&format=csv", timeout=15)
        assert r.status_code in (401, 403)

    def test_bulk_invalid_range_400(self, admin_h):
        r = requests.get(f"{API}/chat/export-bulk?range=nope&format=csv",
                         headers=admin_h, timeout=15)
        assert r.status_code == 400, r.text

    def test_bulk_invalid_format_422(self, admin_h):
        r = requests.get(f"{API}/chat/export-bulk?range=today&format=xls",
                         headers=admin_h, timeout=15)
        assert r.status_code == 422

    @pytest.mark.parametrize("preset", ["today", "week", "30d", "all"])
    def test_bulk_csv_range_presets(self, admin_h, preset):
        r = requests.get(f"{API}/chat/export-bulk?range={preset}&format=csv",
                         headers=admin_h, timeout=30)
        assert r.status_code == 200, r.text
        assert "text/csv" in r.headers.get("content-type", "")
        cd = r.headers.get("content-disposition", "")
        assert f"rescigo_chats_{preset}_" in cd and ".csv" in cd
        rows = list(csv.reader(io.StringIO(r.text)))
        # Must at least contain header row
        assert rows[0] == ["Customer Name", "Phone", "Conversation ID",
                            "Timestamp", "Sender", "Sender Type", "Message"]

    def test_bulk_custom_range(self, admin_h):
        r = requests.get(
            f"{API}/chat/export-bulk?range=custom&date_from=2024-01-01"
            f"&date_to=2099-12-31&format=csv",
            headers=admin_h, timeout=30,
        )
        assert r.status_code == 200, r.text
        rows = list(csv.reader(io.StringIO(r.text)))
        assert rows[0][0] == "Customer Name"

    def test_bulk_txt(self, admin_h):
        r = requests.get(f"{API}/chat/export-bulk?range=all&format=txt",
                         headers=admin_h, timeout=30)
        assert r.status_code == 200
        assert "text/plain" in r.headers.get("content-type", "")

    def test_bulk_zip_contains_report_and_transcript(self, admin_h, seeded_conv):
        r = requests.get(f"{API}/chat/export-bulk?range=all&format=zip",
                         headers=admin_h, timeout=45)
        assert r.status_code == 200, r.text
        assert "application/zip" in r.headers.get("content-type", "")
        cd = r.headers.get("content-disposition", "")
        assert ".zip" in cd
        zf = zipfile.ZipFile(io.BytesIO(r.content))
        names = zf.namelist()
        assert "_report.csv" in names, names
        transcripts = [n for n in names if n.startswith("transcripts/") and n.endswith(".txt")]
        assert len(transcripts) >= 1, names
        # Sanity check the transcript body
        sample = zf.read(transcripts[0]).decode("utf-8")
        assert "Rescigo Chat" in sample

    def test_bulk_conversation_ids_filter(self, admin_h, seeded_conv):
        cid = seeded_conv["conversation_id"]
        r = requests.get(
            f"{API}/chat/export-bulk?range=all&format=csv&conversation_ids={cid}",
            headers=admin_h, timeout=30,
        )
        assert r.status_code == 200, r.text
        rows = list(csv.reader(io.StringIO(r.text)))
        # Data rows (if any) must all be for this conversation
        data_rows = rows[1:]
        for row in data_rows:
            assert row[2] == cid, f"Unexpected conv id in filtered export: {row}"

    def test_bulk_status_filter(self, admin_h):
        r = requests.get(
            f"{API}/chat/export-bulk?range=all&format=csv&status=pending",
            headers=admin_h, timeout=30,
        )
        assert r.status_code == 200


# --------------------------------------------------- 3. Regression: single-conv
class TestSingleConvExportRegression:
    def test_single_conv_csv_still_works(self, admin_h, seeded_conv):
        cid = seeded_conv["conversation_id"]
        r = requests.get(f"{API}/chat/conversations/{cid}/export?format=csv",
                         headers=admin_h, timeout=15)
        assert r.status_code == 200, r.text
        assert "text/csv" in r.headers.get("content-type", "")

    def test_single_conv_txt_still_works(self, admin_h, seeded_conv):
        cid = seeded_conv["conversation_id"]
        r = requests.get(f"{API}/chat/conversations/{cid}/export?format=txt",
                         headers=admin_h, timeout=15)
        assert r.status_code == 200
