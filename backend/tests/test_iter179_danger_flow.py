"""Iter 179 — Danger-zone gate follow-up.

Verifies the two iter-178 fixes:
  1. request_danger_otp re-fetches password_hash -> success path works.
  2. Wrong password / wrong OTP return 400 (not 401) so the global axios
     interceptor no longer logs the superadmin out mid-flow.

Also a regression check that a genuine 401 still comes back from a normal
authenticated endpoint when the token is bad.
"""
import os
import sys
import uuid
from datetime import datetime, timezone

import jwt
import pytest
import requests
from pymongo import MongoClient

sys.path.insert(0, "/app/backend")

from conftest import (  # noqa: E402
    TEST_SUPERADMIN_EMAIL, TEST_SUPERADMIN_PASSWORD,
)

BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE_URL}/api"
_mc = MongoClient(os.environ["MONGO_URL"])
mdb = _mc[os.environ["DB_NAME"]]
KNOWN_OTP = "123456"


def _bcrypt_hash(plain: str) -> str:
    import bcrypt
    return bcrypt.hashpw(plain.encode(), bcrypt.gensalt()).decode()


@pytest.fixture(scope="module")
def superadmin():
    u = mdb.users.find_one({"email": TEST_SUPERADMIN_EMAIL}, {"_id": 0})
    if not u:
        pytest.fail("superadmin missing in db.users")
    return u


@pytest.fixture(scope="module")
def sa_headers(superadmin):
    token = jwt.encode({
        "sub": superadmin["id"], "email": superadmin["email"],
        "role": superadmin["role"], "tenant_id": superadmin["tenant_id"],
        "type": "access",
        "exp": datetime.now(timezone.utc).timestamp() + 3600,
    }, os.environ["JWT_SECRET"], algorithm="HS256")
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def cleanup():
    ids = {"otps": [], "invoices": []}
    yield ids
    if ids["otps"]:
        mdb.login_otps.delete_many({"id": {"$in": ids["otps"]}})
    if ids["invoices"]:
        mdb.invoices.delete_many({"id": {"$in": ids["invoices"]}})


def _request_otp(sa_headers, action, password=TEST_SUPERADMIN_PASSWORD):
    return requests.post(f"{API}/admin/danger/request-otp", headers=sa_headers,
                         json={"password": password, "action": action},
                         timeout=60)


def _seed_known_otp(cid):
    """Backdoor: overwrite the emailed OTP hash with a known code."""
    mdb.login_otps.update_one({"id": cid},
                              {"$set": {"otp_hash": _bcrypt_hash(KNOWN_OTP)}})


# ---------- request-otp (fix #1 + #2) ----------
class TestRequestOtpFixes:
    def test_success_real_password(self, sa_headers, superadmin, cleanup):
        r = _request_otp(sa_headers, "invoices.bulk_delete")
        assert r.status_code == 200, r.text
        d = r.json()
        cleanup["otps"].append(d["challenge_id"])
        assert d["expires_in_seconds"] == 300
        assert d["email"] == TEST_SUPERADMIN_EMAIL
        row = mdb.login_otps.find_one({"id": d["challenge_id"]}, {"_id": 0})
        assert row["purpose"] == "danger_zone"
        assert row["consumed"] is False
        assert row["otp_hash"].startswith("$2b$")
        assert mdb.audit_logs.find_one(
            {"action": "admin.danger.otp_issued",
             "meta.challenge_id": d["challenge_id"]}) is not None

    def test_wrong_password_400_not_401(self, sa_headers):
        r = _request_otp(sa_headers, "data_reset", password="nope-wrong-pw")
        assert r.status_code == 400, r.text
        assert "Password verification failed" in r.text


# ---------- full 2-step happy path: invoices bulk-delete ----------
class TestBulkDeleteEndToEnd:
    URL = f"{API}/finance/invoices/bulk-delete"

    def test_full_flow_and_replay_and_wrong_otp(self, sa_headers, superadmin,
                                                cleanup):
        iid = f"TEST-DZ-INV-{uuid.uuid4().hex[:10]}"
        mdb.invoices.insert_one({
            "id": iid, "tenant_id": superadmin["tenant_id"],
            "invoice_no": f"TEST-DZ-{uuid.uuid4().hex[:6]}",
            "total": 1.0, "status": "draft",
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
        cleanup["invoices"].append(iid)

        r = _request_otp(sa_headers, "invoices.bulk_delete")
        assert r.status_code == 200, r.text
        cid = r.json()["challenge_id"]
        cleanup["otps"].append(cid)
        _seed_known_otp(cid)

        # wrong OTP -> 400 + attempts++
        bad = requests.post(self.URL, headers=sa_headers,
                            json={"ids": [iid], "confirm": "DELETE",
                                  "challenge_id": cid, "otp": "000000"},
                            timeout=30)
        assert bad.status_code == 400, bad.text
        assert mdb.login_otps.find_one({"id": cid})["attempts"] == 1
        assert mdb.invoices.count_documents({"id": iid}) == 1
        assert mdb.audit_logs.find_one({"action": "admin.danger.otp_invalid",
                                        "meta.challenge_id": cid}) is not None

        # correct OTP -> 200 deleted 1
        ok = requests.post(self.URL, headers=sa_headers,
                           json={"ids": [iid], "confirm": "DELETE",
                                 "challenge_id": cid, "otp": KNOWN_OTP},
                           timeout=60)
        assert ok.status_code == 200, ok.text
        assert ok.json()["deleted"] == 1
        assert mdb.invoices.count_documents({"id": iid}) == 0
        assert mdb.login_otps.find_one({"id": cid})["consumed"] is True
        assert mdb.audit_logs.find_one({"action": "admin.danger.otp_verified",
                                        "meta.challenge_id": cid}) is not None

        # replay -> 400 already used
        iid2 = f"TEST-DZ-INV-{uuid.uuid4().hex[:10]}"
        mdb.invoices.insert_one({
            "id": iid2, "tenant_id": superadmin["tenant_id"],
            "invoice_no": f"TEST-DZ-{uuid.uuid4().hex[:6]}",
            "total": 1.0, "status": "draft",
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
        cleanup["invoices"].append(iid2)
        rep = requests.post(self.URL, headers=sa_headers,
                            json={"ids": [iid2], "confirm": "DELETE",
                                  "challenge_id": cid, "otp": KNOWN_OTP},
                            timeout=30)
        assert rep.status_code == 400, rep.text
        assert "already used" in rep.text
        assert mdb.invoices.count_documents({"id": iid2}) == 1


# ---------- full 2-step happy path: data reset ----------
class TestDataResetEndToEnd:
    URL = f"{API}/admin/data-reset"
    SAFE = ["otps"]

    def test_full_flow(self, sa_headers, cleanup):
        r = _request_otp(sa_headers, "data_reset")
        assert r.status_code == 200, r.text
        cid = r.json()["challenge_id"]
        cleanup["otps"].append(cid)
        _seed_known_otp(cid)

        bad = requests.post(self.URL, headers=sa_headers,
                            json={"scopes": self.SAFE, "confirm": "RESET",
                                  "challenge_id": cid, "otp": "111111"},
                            timeout=30)
        assert bad.status_code == 400, bad.text

        ok = requests.post(self.URL, headers=sa_headers,
                           json={"scopes": self.SAFE, "confirm": "RESET",
                                 "challenge_id": cid, "otp": KNOWN_OTP},
                           timeout=60)
        assert ok.status_code == 200, ok.text
        d = ok.json()
        assert d["scopes"] == self.SAFE
        assert isinstance(d["deleted"], (int, dict))


# ---------- regression: normal 401 still returned ----------
class TestAuthRegression:
    def test_bad_token_me_401(self):
        r = requests.get(f"{API}/me",
                         headers={"Authorization": "Bearer not-a-real-token"},
                         timeout=30)
        assert r.status_code == 401, r.text

    def test_expired_token_me_401(self, superadmin):
        expired = jwt.encode({
            "sub": superadmin["id"], "email": superadmin["email"],
            "role": superadmin["role"], "tenant_id": superadmin["tenant_id"],
            "type": "access",
            "exp": datetime.now(timezone.utc).timestamp() - 60,
        }, os.environ["JWT_SECRET"], algorithm="HS256")
        r = requests.get(f"{API}/me",
                         headers={"Authorization": f"Bearer {expired}"},
                         timeout=30)
        assert r.status_code == 401, r.text
