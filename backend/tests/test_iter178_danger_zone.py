"""Iter 178 — Danger-zone 2-step gate (password + email OTP) tests.

Modules under test:
  · danger_zone_routes.py  (POST /api/admin/danger/request-otp, verify_danger_challenge)
  · finance_routes.py      (POST /api/finance/invoices/bulk-delete)
  · data_reset_routes.py   (POST /api/admin/data-reset)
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
    TEST_ADMIN_EMAIL, TEST_TENANT_ID,
)

BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE_URL}/api"

_mc = MongoClient(os.environ["MONGO_URL"])
mdb = _mc[os.environ["DB_NAME"]]

KNOWN_OTP = "123456"


def _bcrypt_hash(plain: str) -> str:
    import bcrypt
    return bcrypt.hashpw(plain.encode(), bcrypt.gensalt()).decode()


def _mint_token(user: dict) -> str:
    payload = {
        "sub": user["id"], "email": user["email"], "role": user["role"],
        "tenant_id": user["tenant_id"], "type": "access",
        "exp": datetime.now(timezone.utc).timestamp() + 3600,
    }
    return jwt.encode(payload, os.environ["JWT_SECRET"], algorithm="HS256")


# ---------- fixtures ----------
@pytest.fixture(scope="module")
def superadmin():
    u = mdb.users.find_one({"email": TEST_SUPERADMIN_EMAIL}, {"_id": 0})
    if not u:
        pytest.fail(f"superadmin {TEST_SUPERADMIN_EMAIL} missing in db.users")
    return u


@pytest.fixture(scope="module")
def admin_user():
    u = mdb.users.find_one({"email": TEST_ADMIN_EMAIL}, {"_id": 0})
    if not u:
        pytest.fail(f"admin {TEST_ADMIN_EMAIL} missing in db.users")
    return u


@pytest.fixture(scope="module")
def sa_headers(superadmin):
    return {"Authorization": f"Bearer {_mint_token(superadmin)}"}


@pytest.fixture(scope="module")
def admin_headers(admin_user):
    return {"Authorization": f"Bearer {_mint_token(admin_user)}"}


@pytest.fixture
def known_challenge(superadmin):
    """Backdoor: insert a danger_zone challenge with a KNOWN otp hash."""
    created = []

    def _make(action: str, user: dict = None, **overrides):
        u = user or superadmin
        cid = f"TEST-DZ-{uuid.uuid4().hex[:12]}"
        doc = {
            "id": cid, "user_id": u["id"], "tenant_id": u["tenant_id"],
            "email": u["email"], "otp_hash": _bcrypt_hash(KNOWN_OTP),
            "expires_at": "2099-01-01T00:00:00+00:00",
            "attempts": 0, "consumed": False, "purpose": "danger_zone",
            "action": action, "created_at": datetime.now(timezone.utc).isoformat(),
        }
        doc.update(overrides)
        mdb.login_otps.insert_one(dict(doc))
        created.append(cid)
        return cid

    yield _make
    mdb.login_otps.delete_many({"id": {"$in": created}})


@pytest.fixture
def test_invoices(superadmin):
    """Create throwaway TEST-DZ- invoices directly in mongo."""
    ids = []

    def _make(n=2):
        out = []
        for i in range(n):
            iid = f"TEST-DZ-INV-{uuid.uuid4().hex[:10]}"
            mdb.invoices.insert_one({
                "id": iid, "tenant_id": superadmin["tenant_id"],
                "invoice_no": f"TEST-DZ-{uuid.uuid4().hex[:6]}",
                "total": 1.0, "status": "draft",
                "created_at": datetime.now(timezone.utc).isoformat(),
            })
            ids.append(iid)
            out.append(iid)
        return out

    yield _make
    mdb.invoices.delete_many({"id": {"$in": ids}})


def _audit_has(action_name, challenge_id):
    return mdb.audit_logs.find_one({"action": action_name,
                                    "meta.challenge_id": challenge_id})


# ---------- request-otp ----------
class TestRequestOtp:
    def test_non_superadmin_forbidden(self, admin_headers):
        r = requests.post(f"{API}/admin/danger/request-otp", headers=admin_headers,
                          json={"password": "whatever", "action": "data_reset"}, timeout=30)
        assert r.status_code == 403, r.text

    def test_wrong_password_400_and_no_otp_row(self, sa_headers, superadmin):
        before = mdb.login_otps.count_documents(
            {"user_id": superadmin["id"], "purpose": "danger_zone"})
        r = requests.post(f"{API}/admin/danger/request-otp", headers=sa_headers,
                          json={"password": "definitely-wrong-pw",
                                "action": "data_reset"}, timeout=30)
        assert r.status_code == 400, r.text
        assert "Password verification failed" in r.text
        after = mdb.login_otps.count_documents(
            {"user_id": superadmin["id"], "purpose": "danger_zone"})
        assert after == before, "OTP row created despite wrong password"
        assert mdb.audit_logs.find_one({"action": "admin.danger.password_reject",
                                        "user_id": superadmin["id"]}) is not None

    def test_unauthenticated_401(self):
        r = requests.post(f"{API}/admin/danger/request-otp",
                          json={"password": "x", "action": "data_reset"}, timeout=30)
        assert r.status_code in (401, 403), r.text

    def test_success_creates_challenge(self, sa_headers, superadmin):
        r = requests.post(f"{API}/admin/danger/request-otp", headers=sa_headers,
                          json={"password": TEST_SUPERADMIN_PASSWORD,
                                "action": "invoices.bulk_delete"}, timeout=60)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["expires_in_seconds"] == 300
        assert d["email"] == TEST_SUPERADMIN_EMAIL
        assert isinstance(d["challenge_id"], str) and d["challenge_id"]
        assert "message" in d
        row = mdb.login_otps.find_one({"id": d["challenge_id"]}, {"_id": 0})
        assert row is not None
        assert row["purpose"] == "danger_zone"
        assert row["consumed"] is False
        assert row["attempts"] == 0
        assert row["action"] == "invoices.bulk_delete"
        assert row["otp_hash"].startswith("$2b$")
        assert row["user_id"] == superadmin["id"]
        assert _audit_has("admin.danger.otp_issued", d["challenge_id"]) is not None
        mdb.login_otps.delete_one({"id": d["challenge_id"]})


# ---------- invoices bulk-delete ----------
class TestInvoiceBulkDelete:
    URL = f"{API}/finance/invoices/bulk-delete"

    def test_non_superadmin_403(self, admin_headers, known_challenge):
        cid = known_challenge("invoices.bulk_delete")
        r = requests.post(self.URL, headers=admin_headers,
                          json={"ids": ["x"], "confirm": "DELETE",
                                "challenge_id": cid, "otp": KNOWN_OTP}, timeout=30)
        assert r.status_code == 403, r.text
        assert mdb.login_otps.find_one({"id": cid})["consumed"] is False

    def test_missing_challenge_fields_422(self, sa_headers):
        r = requests.post(self.URL, headers=sa_headers,
                          json={"ids": ["x"], "confirm": "DELETE"}, timeout=30)
        assert r.status_code == 422, r.text

    def test_fake_challenge_404(self, sa_headers):
        r = requests.post(self.URL, headers=sa_headers,
                          json={"ids": ["x"], "confirm": "DELETE",
                                "challenge_id": "no-such-challenge",
                                "otp": KNOWN_OTP}, timeout=30)
        assert r.status_code == 404, r.text

    def test_action_mismatch_400(self, sa_headers, known_challenge):
        cid = known_challenge("data_reset")
        r = requests.post(self.URL, headers=sa_headers,
                          json={"ids": ["x"], "confirm": "DELETE",
                                "challenge_id": cid, "otp": KNOWN_OTP}, timeout=30)
        assert r.status_code == 400, r.text
        assert "different action" in r.text

    def test_wrong_otp_400_increments_attempts(self, sa_headers, known_challenge,
                                               superadmin):
        cid = known_challenge("invoices.bulk_delete")
        r = requests.post(self.URL, headers=sa_headers,
                          json={"ids": ["x"], "confirm": "DELETE",
                                "challenge_id": cid, "otp": "000000"}, timeout=30)
        assert r.status_code == 400, r.text
        assert mdb.login_otps.find_one({"id": cid})["attempts"] == 1
        assert _audit_has("admin.danger.otp_invalid", cid) is not None

    def test_expired_challenge_400(self, sa_headers, known_challenge):
        cid = known_challenge("invoices.bulk_delete",
                              expires_at="2020-01-01T00:00:00+00:00")
        r = requests.post(self.URL, headers=sa_headers,
                          json={"ids": ["x"], "confirm": "DELETE",
                                "challenge_id": cid, "otp": KNOWN_OTP}, timeout=30)
        assert r.status_code == 400, r.text
        assert "expired" in r.text.lower()

    def test_attempt_cap_429_and_consumed(self, sa_headers, known_challenge):
        cid = known_challenge("invoices.bulk_delete")
        for _ in range(5):
            r = requests.post(self.URL, headers=sa_headers,
                              json={"ids": ["x"], "confirm": "DELETE",
                                    "challenge_id": cid, "otp": "000000"}, timeout=30)
            assert r.status_code == 400, r.text
        r = requests.post(self.URL, headers=sa_headers,
                          json={"ids": ["x"], "confirm": "DELETE",
                                "challenge_id": cid, "otp": KNOWN_OTP}, timeout=30)
        assert r.status_code == 429, r.text
        assert mdb.login_otps.find_one({"id": cid})["consumed"] is True

    def test_challenge_of_other_user_403(self, sa_headers, known_challenge,
                                         admin_user):
        cid = known_challenge("invoices.bulk_delete", user=admin_user)
        r = requests.post(self.URL, headers=sa_headers,
                          json={"ids": ["x"], "confirm": "DELETE",
                                "challenge_id": cid, "otp": KNOWN_OTP}, timeout=30)
        assert r.status_code == 403, r.text

    def test_success_and_no_replay(self, sa_headers, known_challenge,
                                   test_invoices, superadmin):
        ids = test_invoices(2)
        cid = known_challenge("invoices.bulk_delete")
        r = requests.post(self.URL, headers=sa_headers,
                          json={"ids": ids, "confirm": "DELETE",
                                "challenge_id": cid, "otp": KNOWN_OTP}, timeout=60)
        assert r.status_code == 200, r.text
        assert r.json()["deleted"] == 2
        assert mdb.invoices.count_documents({"id": {"$in": ids}}) == 0
        row = mdb.login_otps.find_one({"id": cid})
        assert row["consumed"] is True
        assert _audit_has("admin.danger.otp_verified", cid) is not None
        # replay must fail
        ids2 = test_invoices(1)
        r2 = requests.post(self.URL, headers=sa_headers,
                           json={"ids": ids2, "confirm": "DELETE",
                                 "challenge_id": cid, "otp": KNOWN_OTP}, timeout=30)
        assert r2.status_code == 400, r2.text
        assert "already used" in r2.text
        assert mdb.invoices.count_documents({"id": {"$in": ids2}}) == 1


# ---------- data reset ----------
class TestDataReset:
    URL = f"{API}/admin/data-reset"
    SAFE = ["otps"]

    def test_non_superadmin_403(self, admin_headers, known_challenge):
        cid = known_challenge("data_reset")
        r = requests.post(self.URL, headers=admin_headers,
                          json={"scopes": self.SAFE, "confirm": "RESET",
                                "challenge_id": cid, "otp": KNOWN_OTP}, timeout=30)
        assert r.status_code == 403, r.text

    def test_missing_challenge_fields_422(self, sa_headers):
        r = requests.post(self.URL, headers=sa_headers,
                          json={"scopes": self.SAFE, "confirm": "RESET"}, timeout=30)
        assert r.status_code == 422, r.text

    def test_fake_challenge_404(self, sa_headers):
        r = requests.post(self.URL, headers=sa_headers,
                          json={"scopes": self.SAFE, "confirm": "RESET",
                                "challenge_id": "nope", "otp": KNOWN_OTP}, timeout=30)
        assert r.status_code == 404, r.text

    def test_action_mismatch_400(self, sa_headers, known_challenge):
        cid = known_challenge("invoices.bulk_delete")
        r = requests.post(self.URL, headers=sa_headers,
                          json={"scopes": self.SAFE, "confirm": "RESET",
                                "challenge_id": cid, "otp": KNOWN_OTP}, timeout=30)
        assert r.status_code == 400, r.text
        assert "different action" in r.text

    def test_wrong_otp_400_attempts(self, sa_headers, known_challenge):
        cid = known_challenge("data_reset")
        r = requests.post(self.URL, headers=sa_headers,
                          json={"scopes": self.SAFE, "confirm": "RESET",
                                "challenge_id": cid, "otp": "999999"}, timeout=30)
        assert r.status_code == 400, r.text
        assert mdb.login_otps.find_one({"id": cid})["attempts"] == 1

    def test_success_safe_scope(self, sa_headers, known_challenge):
        cid = known_challenge("data_reset")
        r = requests.post(self.URL, headers=sa_headers,
                          json={"scopes": self.SAFE, "confirm": "RESET",
                                "challenge_id": cid, "otp": KNOWN_OTP}, timeout=60)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["scopes"] == self.SAFE
        assert "deleted" in d
        assert mdb.login_otps.find_one({"id": cid})["consumed"] is True
        assert _audit_has("admin.danger.otp_verified", cid) is not None


# ---------- regression: non-destructive invoice flows ----------
class TestInvoiceRegression:
    def test_list_invoices(self, sa_headers):
        r = requests.get(f"{API}/finance/invoices", headers=sa_headers, timeout=60)
        assert r.status_code == 200, r.text
        body = r.json()
        assert isinstance(body, (list, dict))

    def test_create_and_single_delete(self, sa_headers, superadmin):
        cust = mdb.customers.find_one({"tenant_id": superadmin["tenant_id"]},
                                      {"_id": 0, "id": 1, "name": 1})
        payload = {
            "customer_id": cust["id"] if cust else None,
            "items": [{"description": "TEST-DZ regression item",
                       "qty": 1, "rate": 100}],
            "notes": "TEST-DZ regression",
        }
        r = requests.post(f"{API}/finance/invoices", headers=sa_headers,
                          json=payload, timeout=60)
        assert r.status_code in (200, 201), r.text
        iid = r.json().get("id") or r.json().get("invoice", {}).get("id")
        assert iid, r.text
        g = requests.get(f"{API}/finance/invoices/{iid}", headers=sa_headers, timeout=30)
        assert g.status_code == 200, g.text
        # NOTE: there is no single-invoice DELETE route in the backend
        # (DELETE /finance/invoices/{id} -> 405). Deletion only happens via
        # the gated bulk-delete endpoint. Clean up directly in mongo.
        d = requests.delete(f"{API}/finance/invoices/{iid}", headers=sa_headers,
                            timeout=30)
        assert d.status_code == 405, f"unexpected: {d.status_code} {d.text}"
        mdb.invoices.delete_one({"id": iid})
