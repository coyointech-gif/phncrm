"""Iter 46 · Mobile Auth (password/PIN/biometric/device-status/me/logout).

Focus: staff user_type end-to-end, plus generic checks for the shared
endpoints. Camera + WebAuthn assertion can't fire in headless — biometric
tests validate only the challenge-init wiring and the "no biometric"
guard on unlock.
"""

import os
import re
import time
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"

STAFF_PHONE = "9447739059"
STAFF_PW = "Rescigo@123"
DEVICE_ID = "dev-iter46-test"
BAD_DEVICE_ID = "dev-iter46-no-pin"


# ── helpers ──────────────────────────────────────────────────────────
def _reset_device_row():
    """Best effort: nuke any existing pin/biometric for our test device.
    We do this via the pin/set endpoint by first authenticating and
    re-upserting a known pin at the end of each test that needs one.
    (Direct DB writes aren't available from the test-runner.)"""


@pytest.fixture(scope="module")
def staff_token():
    r = requests.post(
        f"{API}/mobile-auth/password-login",
        json={"user_type": "staff", "identifier": STAFF_PHONE,
              "password": STAFF_PW, "device_id": DEVICE_ID},
        timeout=15,
    )
    assert r.status_code == 200, f"login failed: {r.status_code} {r.text}"
    data = r.json()
    assert "token" in data
    assert data["user"]["phone"] == STAFF_PHONE
    assert data["user_type"] == "staff"
    assert "has_pin" in data["device"]
    assert "has_biometric" in data["device"]
    return data["token"]


@pytest.fixture
def auth_headers(staff_token):
    return {"Authorization": f"Bearer {staff_token}"}


# ── password-login ───────────────────────────────────────────────────
class TestPasswordLogin:
    def test_wrong_password(self):
        r = requests.post(f"{API}/mobile-auth/password-login", json={
            "user_type": "staff", "identifier": STAFF_PHONE,
            "password": "wrong-pass-xyz", "device_id": DEVICE_ID,
        }, timeout=10)
        assert r.status_code == 401
        assert "Invalid credentials" in r.text

    def test_unknown_identifier(self):
        r = requests.post(f"{API}/mobile-auth/password-login", json={
            "user_type": "staff", "identifier": "9999999999",
            "password": "whatever", "device_id": DEVICE_ID,
        }, timeout=10)
        assert r.status_code == 401

    def test_invalid_user_type(self):
        r = requests.post(f"{API}/mobile-auth/password-login", json={
            "user_type": "admin", "identifier": STAFF_PHONE,
            "password": STAFF_PW, "device_id": DEVICE_ID,
        }, timeout=10)
        # Pydantic Literal validation → 422
        assert r.status_code in (400, 422)


# ── /me + /logout ────────────────────────────────────────────────────
class TestMeLogout:
    def test_me(self, auth_headers):
        r = requests.get(f"{API}/mobile-auth/me", headers=auth_headers, timeout=10)
        assert r.status_code == 200
        data = r.json()
        assert data["user_type"] == "staff"
        assert data["user"]["phone"] == STAFF_PHONE
        assert "tenant_id" in data["user"]

    def test_me_unauth(self):
        r = requests.get(f"{API}/mobile-auth/me", timeout=10)
        assert r.status_code == 401

    def test_me_bad_token(self):
        r = requests.get(f"{API}/mobile-auth/me",
                          headers={"Authorization": "Bearer not-a-real-jwt"},
                          timeout=10)
        assert r.status_code == 401

    def test_logout(self, auth_headers):
        r = requests.post(f"{API}/mobile-auth/logout",
                            headers=auth_headers, timeout=10)
        assert r.status_code == 200
        assert r.json().get("success") is True

    def test_logout_no_token_still_200(self):
        # Server-side no-op — should still succeed for unauth callers
        r = requests.post(f"{API}/mobile-auth/logout", timeout=10)
        assert r.status_code == 200


# ── device/status ────────────────────────────────────────────────────
class TestDeviceStatus:
    def test_known_user(self):
        r = requests.post(f"{API}/mobile-auth/device/status", json={
            "user_type": "staff", "identifier": STAFF_PHONE,
            "device_id": DEVICE_ID,
        }, timeout=10)
        assert r.status_code == 200
        data = r.json()
        assert data["user_exists"] is True
        assert data["has_password"] is True
        assert "has_pin" in data
        assert "has_biometric" in data

    def test_unknown_user_no_leak(self):
        r = requests.post(f"{API}/mobile-auth/device/status", json={
            "user_type": "staff", "identifier": "9999999999",
            "device_id": DEVICE_ID,
        }, timeout=10)
        assert r.status_code == 200
        data = r.json()
        assert data == {"user_exists": False, "has_password": False,
                        "has_pin": False, "has_biometric": False}


# ── PIN set + unlock ─────────────────────────────────────────────────
class TestPin:
    def test_pin_set_rejects_bad_format(self, auth_headers):
        for bad in ["123", "12345", "abcd", "12a4"]:
            r = requests.post(f"{API}/mobile-auth/pin/set", json={
                "device_id": DEVICE_ID, "pin": bad,
            }, headers=auth_headers, timeout=10)
            assert r.status_code == 400, f"expected 400 for '{bad}', got {r.status_code}"

    def test_pin_set_success(self, auth_headers):
        r = requests.post(f"{API}/mobile-auth/pin/set", json={
            "device_id": DEVICE_ID, "pin": "1122",
        }, headers=auth_headers, timeout=10)
        assert r.status_code == 200
        assert r.json().get("success") is True

    def test_pin_set_unauth(self):
        r = requests.post(f"{API}/mobile-auth/pin/set", json={
            "device_id": DEVICE_ID, "pin": "1122",
        }, timeout=10)
        assert r.status_code == 401

    def test_pin_unlock_success(self, auth_headers):
        # Ensure PIN is 1122
        r = requests.post(f"{API}/mobile-auth/pin/set", json={
            "device_id": DEVICE_ID, "pin": "1122",
        }, headers=auth_headers, timeout=10)
        assert r.status_code == 200

        # Now unlock
        r = requests.post(f"{API}/mobile-auth/pin/unlock", json={
            "user_type": "staff", "identifier": STAFF_PHONE,
            "device_id": DEVICE_ID, "pin": "1122",
        }, timeout=10)
        assert r.status_code == 200, r.text
        data = r.json()
        assert "token" in data
        assert data["user_type"] == "staff"
        assert data["user"]["phone"] == STAFF_PHONE

    def test_pin_unlock_wrong_pin(self, auth_headers):
        # reset PIN
        requests.post(f"{API}/mobile-auth/pin/set", json={
            "device_id": DEVICE_ID, "pin": "1122",
        }, headers=auth_headers, timeout=10)
        r = requests.post(f"{API}/mobile-auth/pin/unlock", json={
            "user_type": "staff", "identifier": STAFF_PHONE,
            "device_id": DEVICE_ID, "pin": "0000",
        }, timeout=10)
        assert r.status_code == 401
        # restore attempts counter by giving a correct unlock
        requests.post(f"{API}/mobile-auth/pin/unlock", json={
            "user_type": "staff", "identifier": STAFF_PHONE,
            "device_id": DEVICE_ID, "pin": "1122",
        }, timeout=10)

    def test_pin_unlock_no_pin_set(self):
        # Try to unlock with a device that has no PIN
        r = requests.post(f"{API}/mobile-auth/pin/unlock", json={
            "user_type": "staff", "identifier": STAFF_PHONE,
            "device_id": BAD_DEVICE_ID, "pin": "1234",
        }, timeout=10)
        assert r.status_code == 400
        # accept either raw or nested error
        assert "PIN" in r.text or "no_pin_set" in r.text

    def test_pin_unlock_bad_format(self):
        r = requests.post(f"{API}/mobile-auth/pin/unlock", json={
            "user_type": "staff", "identifier": STAFF_PHONE,
            "device_id": DEVICE_ID, "pin": "abcd",
        }, timeout=10)
        assert r.status_code == 400

    def test_pin_lockout_after_5_wrong(self, auth_headers):
        # Establish fresh PIN
        LOCK_DEVICE = f"dev-iter46-lockout-{int(time.time()*1000)}"
        requests.post(f"{API}/mobile-auth/pin/set", json={
            "device_id": LOCK_DEVICE, "pin": "1122",
        }, headers=auth_headers, timeout=10)
        # 5 wrong attempts
        for i in range(5):
            r = requests.post(f"{API}/mobile-auth/pin/unlock", json={
                "user_type": "staff", "identifier": STAFF_PHONE,
                "device_id": LOCK_DEVICE, "pin": "0000",
            }, timeout=10)
            assert r.status_code == 401, f"attempt {i}: {r.status_code}"
        # 6th attempt → 429
        r = requests.post(f"{API}/mobile-auth/pin/unlock", json={
            "user_type": "staff", "identifier": STAFF_PHONE,
            "device_id": LOCK_DEVICE, "pin": "1122",  # even correct → still locked
        }, timeout=10)
        assert r.status_code == 429, f"expected 429, got {r.status_code}: {r.text}"

        # Cleanup: re-set PIN so future runs are clean-ish
        requests.post(f"{API}/mobile-auth/pin/set", json={
            "device_id": LOCK_DEVICE, "pin": "1122",
        }, headers=auth_headers, timeout=10)


# ── Biometric (challenge init only — verify needs a real authenticator)
class TestBiometric:
    def test_register_challenge_authenticated(self, auth_headers):
        r = requests.post(f"{API}/mobile-auth/biometric/register/challenge",
                            json={"device_id": DEVICE_ID},
                            headers=auth_headers, timeout=10)
        assert r.status_code == 200, r.text
        data = r.json()
        assert "challenge_id" in data
        assert "options" in data
        # options is a JSON-encoded string per options_to_json()
        assert isinstance(data["options"], str)
        assert "challenge" in data["options"]

    def test_register_challenge_unauth(self):
        r = requests.post(f"{API}/mobile-auth/biometric/register/challenge",
                            json={"device_id": DEVICE_ID}, timeout=10)
        assert r.status_code == 401

    def test_unlock_challenge_no_biometric(self):
        r = requests.post(f"{API}/mobile-auth/biometric/unlock/challenge",
                            json={"user_type": "staff",
                                    "identifier": STAFF_PHONE,
                                    "device_id": BAD_DEVICE_ID}, timeout=10)
        assert r.status_code == 400
        assert "biometric" in r.text.lower() or "no_biometric" in r.text

    def test_unlock_verify_challenge_reuse_rejected(self, auth_headers):
        # Init a register challenge (we can pop it via a bogus verify)
        r = requests.post(f"{API}/mobile-auth/biometric/register/challenge",
                            json={"device_id": DEVICE_ID},
                            headers=auth_headers, timeout=10)
        cid = r.json()["challenge_id"]
        # First verify attempt — will fail attestation but should pop challenge
        r1 = requests.post(f"{API}/mobile-auth/biometric/register/verify",
                            json={"challenge_id": cid, "device_id": DEVICE_ID,
                                    "credential": {"id": "junk", "rawId": "junk",
                                                     "type": "public-key",
                                                     "response": {}}},
                            headers=auth_headers, timeout=10)
        assert r1.status_code == 400  # attestation failure
        # Second call w/ same challenge_id → "Challenge not found or already used"
        r2 = requests.post(f"{API}/mobile-auth/biometric/register/verify",
                            json={"challenge_id": cid, "device_id": DEVICE_ID,
                                    "credential": {"id": "junk", "rawId": "junk",
                                                     "type": "public-key",
                                                     "response": {}}},
                            headers=auth_headers, timeout=10)
        assert r2.status_code == 400
        assert "not found" in r2.text.lower() or "already used" in r2.text.lower()
