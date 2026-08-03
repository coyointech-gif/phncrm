"""Focused authentication playbook verification for iteration 136."""
import os
import re
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE_URL}/api"


def admin_credentials():
    content = Path("/app/memory/test_credentials.md").read_text(encoding="utf-8")
    section = content.split("### Admin", 1)[1].split("###", 1)[0]
    email = re.search(r"Email:\s*`([^`]+)`", section)
    password = re.search(r"Password:\s*`([^`]+)`", section)
    if not email or not password:
        pytest.fail("Admin credentials missing from /app/memory/test_credentials.md")
    return email.group(1), password.group(1)


@pytest.fixture(scope="module")
def mongo_db():
    client = MongoClient(os.environ["MONGO_URL"])
    yield client[os.environ["DB_NAME"]]
    client.close()


def test_admin_bcrypt_hash_uses_2b_format(mongo_db):
    email, _ = admin_credentials()
    user = mongo_db.users.find_one({"email": email}, {"_id": 0, "password_hash": 1})
    assert user and user["password_hash"].startswith("$2b$")


def test_real_password_otp_login_sets_httponly_cookies(mongo_db):
    email, password = admin_credentials()
    started = datetime.now(timezone.utc).isoformat()
    ip = f"10.136.10.{int(time.time()) % 180 + 20}"
    challenge_response = requests.post(
        f"{API}/auth/login",
        json={"email": email, "password": password},
        headers={"X-Forwarded-For": ip},
        timeout=30,
    )
    assert challenge_response.status_code == 200, challenge_response.text
    challenge = challenge_response.json()
    assert challenge["requires_otp"] is True
    email_row = mongo_db.emails.find_one(
        {"template_kind": "login_otp", "to": email, "created_at": {"$gte": started}},
        sort=[("created_at", -1)],
    )
    assert email_row, "OTP email audit row not persisted"
    match = re.search(r"(\d{4})\s+(\d{4})", email_row.get("subject", ""))
    assert match, email_row.get("subject")
    verified = requests.post(
        f"{API}/auth/login/verify-otp",
        json={
            "challenge_id": challenge["challenge_id"],
            "otp": "".join(match.groups()),
        },
        timeout=30,
    )
    assert verified.status_code == 200, verified.text
    data = verified.json()
    assert data["user"]["email"] == email
    assert isinstance(data["access_token"], str) and data["access_token"]
    cookies = verified.headers.get("set-cookie", "").lower()
    assert "httponly" in cookies


def test_cors_uses_explicit_origin_and_allows_credentials():
    origin = "https://rescigo-master-panel.preview.emergentagent.com"
    response = requests.options(
        f"{API}/auth/login",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
        timeout=20,
    )
    assert response.status_code in (200, 204), response.text
    assert response.headers.get("access-control-allow-origin") == origin
    assert response.headers.get("access-control-allow-credentials") == "true"


def test_brute_force_lockout_after_five_failures(mongo_db):
    email = f"TEST_iter136_{uuid.uuid4().hex[:8]}@example.com"
    ip = f"10.136.250.{int(time.time()) % 180 + 20}"
    identifier = f"{ip}:{email}"
    headers = {"X-Forwarded-For": ip}
    try:
        for _ in range(5):
            response = requests.post(
                f"{API}/auth/login",
                json={"email": email, "password": "wrong"},
                headers=headers,
                timeout=20,
            )
            assert response.status_code == 401, response.text
        locked = requests.post(
            f"{API}/auth/login",
            json={"email": email, "password": "wrong"},
            headers=headers,
            timeout=20,
        )
        assert locked.status_code == 429, locked.text
    finally:
        mongo_db.login_attempts.delete_one({"identifier": identifier})


def test_seed_admin_converges_changed_password_hash():
    source = Path("/app/backend/seed.py").read_text(encoding="utf-8")
    assert 'verify_password(admin_password, existing.get("password_hash", ""))' in source
    assert 'update["password_hash"] = hash_password(admin_password)' in source
    assert 'db.users.update_one' in source
