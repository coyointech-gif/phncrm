"""Iter 32 — Role-based email URLs, email logo, office+staff-app auto-idle + logout duty end.

Covers:
  1) public_urls.login_url_for_role role→URL matrix (office/admin/hr → /work, staff → /staff-app/login, customer → /me/login, govt → /gov/login, partner → /partner/login).
  2) email_service._scrub_preview_urls rewrites /adentry → /work and emergent preview URLs.
  3) render_login_credentials_html / render_login_otp_html — includes <img> logo, no /adentry.
  4) Office duty auto-stop on idle (patch last_activity_ts back 6+ min → GET /my-duty/current returns null).
  5) Office duty stop on POST /api/auth/logout.
  6) Field staff /api/staff-app/logout closes session + attendance + status.
  7) Field staff auto-idle via GET /api/staff-app/me.
"""
from __future__ import annotations

import asyncio
import os
import sys
import uuid
from datetime import datetime, timezone, timedelta

import bcrypt
import pytest
import requests
from dotenv import load_dotenv
from motor.motor_asyncio import AsyncIOMotorClient

load_dotenv("/app/backend/.env")
load_dotenv("/app/frontend/.env")

BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE_URL}/api"

SUPER_EMAIL = "hello.reactdm@gmail.com"
SUPER_PASS = "Devalokam@1"
OTP_TEST_CODE = "12345678"

sys.path.insert(0, "/app/backend")


def _run(coro):
    try:
        loop = asyncio.get_event_loop()
        if loop.is_closed():
            raise RuntimeError("closed")
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
    return loop.run_until_complete(coro)


async def _patch_otp(challenge_id: str) -> None:
    mongo = AsyncIOMotorClient(os.environ["MONGO_URL"])
    db = mongo[os.environ["DB_NAME"]]
    hashed = bcrypt.hashpw(OTP_TEST_CODE.encode(), bcrypt.gensalt()).decode()
    await db.login_otps.update_one(
        {"id": challenge_id},
        {"$set": {"otp_hash": hashed, "attempts": 0, "consumed": False}},
    )
    mongo.close()


def _login_super() -> tuple[str, dict]:
    """Returns (access_token, cookies_dict) so caller can hit /auth/logout with cookies."""
    s = requests.Session()
    r = s.post(f"{API}/auth/login",
               json={"email": SUPER_EMAIL, "password": SUPER_PASS}, timeout=20)
    assert r.status_code == 200, f"login failed: {r.text}"
    data = r.json()
    if data.get("requires_otp"):
        _run(_patch_otp(data["challenge_id"]))
        r2 = s.post(f"{API}/auth/login/verify-otp",
                    json={"challenge_id": data["challenge_id"], "otp": OTP_TEST_CODE},
                    timeout=20)
        assert r2.status_code == 200, r2.text
        data = r2.json()
    return data["access_token"], s.cookies.get_dict()


@pytest.fixture(scope="module")
def super_token():
    tok, _ = _login_super()
    return tok


@pytest.fixture(scope="module")
def sh(super_token):
    return {"Authorization": f"Bearer {super_token}"}


# ==============================================================
# 1) Role → login URL matrix (unit test, no HTTP)
# ==============================================================
def test_login_url_for_role_matrix():
    from public_urls import login_url_for_role
    # All admin-panel roles must land on /work
    for role in ("office", "manager", "hr", "office_staff", "service_coordinator",
                 "superadmin", "admin"):
        url = _run(login_url_for_role(role))
        assert url.endswith("/work"), f"{role} → {url}"
        assert "/adentry" not in url
    # Public portals
    assert _run(login_url_for_role("staff")).endswith("/staff-app/login")
    assert _run(login_url_for_role("customer")).endswith("/me/login")
    assert _run(login_url_for_role("govt")).endswith("/gov/login")
    assert _run(login_url_for_role("partner")).endswith("/partner/login")
    # Unknown role → /work (never /adentry)
    unk = _run(login_url_for_role("something_else"))
    assert unk.endswith("/work")
    assert "/adentry" not in unk


# ==============================================================
# 2) _scrub_preview_urls — /adentry rewrite + preview URL rewrite
# ==============================================================
def test_scrub_preview_urls_adentry():
    from email_service import _scrub_preview_urls
    os.environ.setdefault("PUBLIC_APP_URL", "https://www.rescigo.in")
    # Bare /adentry at end
    assert _scrub_preview_urls("https://www.rescigo.in/adentry") \
        == "https://www.rescigo.in/work"
    # Inside href
    out = _scrub_preview_urls('<a href="https://www.rescigo.in/adentry">go</a>')
    assert 'href="https://www.rescigo.in/work"' in out
    # With query string
    out2 = _scrub_preview_urls("https://www.rescigo.in/adentry?x=1")
    assert out2 == "https://www.rescigo.in/work?x=1"
    # Deeper /adentry/subpath should be preserved (not a leaf)
    deep = _scrub_preview_urls("https://www.rescigo.in/adentry/subpath")
    assert deep == "https://www.rescigo.in/adentry/subpath"
    # Emergent preview URL rewrite → production, with /adentry rewrite
    prev = _scrub_preview_urls("https://foo.emergentagent.com/adentry")
    assert "emergentagent.com" not in prev
    assert prev.endswith("/work"), prev


# ==============================================================
# 3) Rendered emails contain logo <img> and NO /adentry
# ==============================================================
def test_email_html_has_logo_and_no_adentry():
    from email_service import render_login_credentials_html, render_login_otp_html
    html1 = render_login_credentials_html(
        name="Test", email="t@example.com", password="pw",
        login_url="https://www.rescigo.in/work", role="office",
    )
    assert "<img" in html1
    assert "rescigo-mark-256.png" in html1 or "EMAIL_LOGO_URL" in os.environ
    assert "/adentry" not in html1

    html2 = render_login_otp_html(name="Test", otp="12345678")
    assert "<img" in html2
    assert "/adentry" not in html2


# ==============================================================
# 4) Office duty auto-idle end
# ==============================================================
def _office_user_ctx():
    """Login as superadmin, but superadmin isn't in DUTY_TRACKED_ROLES.
    So we create a fresh 'office' user via /office-staff and log in as them."""
    tok = _login_super()[0]
    sh_hdr = {"Authorization": f"Bearer {tok}"}
    email = f"TEST_office_{uuid.uuid4().hex[:8]}@example.com"
    password = os.environ.get("TEST_OFFICE_STAFF_PASSWORD", "TestPw@123")
    body = {"name": "TEST Office", "email": email, "phone": None,
            "role": "office", "password": password}
    r = requests.post(f"{API}/office-staff", json=body, headers=sh_hdr, timeout=20)
    assert r.status_code == 200, r.text
    staff = r.json()
    # Log in as this user (needs 2FA bypass — this user was created with 2FA on)
    r = requests.post(f"{API}/auth/login", json={"email": email, "password": password}, timeout=20)
    assert r.status_code == 200, r.text
    data = r.json()
    if data.get("requires_otp"):
        _run(_patch_otp(data["challenge_id"]))
        s = requests.Session()
        r2 = s.post(f"{API}/auth/login/verify-otp",
                    json={"challenge_id": data["challenge_id"], "otp": OTP_TEST_CODE},
                    timeout=20)
        assert r2.status_code == 200, r2.text
        access = r2.json()["access_token"]
        return staff, access, s.cookies.get_dict()
    return staff, data["access_token"], {}


async def _patch_office_session_idle(user_id: str) -> str:
    mongo = AsyncIOMotorClient(os.environ["MONGO_URL"])
    db = mongo[os.environ["DB_NAME"]]
    past = (datetime.now(timezone.utc) - timedelta(minutes=6)).isoformat()
    s = await db.user_duty_sessions.find_one({"user_id": user_id, "end_time": None})
    assert s, "no active session found for office user"
    await db.user_duty_sessions.update_one(
        {"id": s["id"]}, {"$set": {"last_activity_ts": past}},
    )
    mongo.close()
    return s["id"]


async def _fetch_office_session(session_id: str) -> dict:
    mongo = AsyncIOMotorClient(os.environ["MONGO_URL"])
    db = mongo[os.environ["DB_NAME"]]
    row = await db.user_duty_sessions.find_one({"id": session_id}, {"_id": 0})
    mongo.close()
    return row


def test_office_duty_auto_idle_end():
    staff, token, _ = _office_user_ctx()
    h = {"Authorization": f"Bearer {token}"}
    # Start duty
    r = requests.post(f"{API}/my-duty/start",
                       json={"latitude": 12.9, "longitude": 77.5},
                       headers=h, timeout=15)
    assert r.status_code == 200, r.text
    # Push last_activity_ts to 6 min ago
    session_id = _run(_patch_office_session_idle(staff["id"]))
    # Now query current → must auto-close and return null
    r = requests.get(f"{API}/my-duty/current", headers=h, timeout=15)
    assert r.status_code == 200
    assert r.json() is None, f"expected null, got {r.json()}"
    row = _run(_fetch_office_session(session_id))
    assert row["status"] == "OFF_DUTY"
    assert row["end_time"] is not None
    types_reasons = [(e.get("type"), e.get("reason")) for e in row.get("events", [])]
    assert ("end_duty", "auto-idle") in types_reasons, types_reasons


# ==============================================================
# 5) Office duty auto-close on /auth/logout
# ==============================================================
async def _fetch_office_active(user_id: str) -> dict | None:
    mongo = AsyncIOMotorClient(os.environ["MONGO_URL"])
    db = mongo[os.environ["DB_NAME"]]
    row = await db.user_duty_sessions.find_one(
        {"user_id": user_id, "end_time": None}, {"_id": 0})
    mongo.close()
    return row


def test_office_duty_end_on_logout():
    staff, token, _ = _office_user_ctx()
    h = {"Authorization": f"Bearer {token}"}
    r = requests.post(f"{API}/my-duty/start",
                       json={"latitude": 12.9, "longitude": 77.5},
                       headers=h, timeout=15)
    assert r.status_code == 200, r.text
    # Ensure active session exists
    assert _run(_fetch_office_active(staff["id"])) is not None
    # Logout
    r = requests.post(f"{API}/auth/logout", headers=h, timeout=15)
    assert r.status_code == 200, r.text
    # Verify closed
    assert _run(_fetch_office_active(staff["id"])) is None
    # Fetch closed row with reason=logout
    mongo = AsyncIOMotorClient(os.environ["MONGO_URL"])
    db = mongo[os.environ["DB_NAME"]]
    row = _run(db.user_duty_sessions.find_one(
        {"user_id": staff["id"]}, {"_id": 0}, sort=[("start_time", -1)]))
    mongo.close()
    assert row and row["end_time"] is not None
    reasons = [e.get("reason") for e in row.get("events", []) if e.get("type") == "end_duty"]
    assert "logout" in reasons, reasons


# ==============================================================
# 6) Field staff login → start duty → logout closes everything
# ==============================================================
def _create_field_staff(sh_hdr: dict) -> dict:
    phone = "999" + uuid.uuid4().hex[:7]
    body = {"name": "TEST FS", "phone": phone, "role": "field_staff",
            "hourly_rate": 0, "base_salary": 0}
    r = requests.post(f"{API}/staff", json=body, headers=sh_hdr, timeout=20)
    assert r.status_code == 200, r.text
    return r.json()


async def _set_staff_otp(phone: str, code: str = "123456") -> None:
    mongo = AsyncIOMotorClient(os.environ["MONGO_URL"])
    db = mongo[os.environ["DB_NAME"]]
    tenant_id = os.environ.get("DEFAULT_TENANT_ID", "tenant_rescigo_default")
    await db.otps.update_one(
        {"tenant_id": tenant_id, "phone": phone},
        {"$set": {"tenant_id": tenant_id, "phone": phone, "otp": code,
                  "purpose": "staff_login", "created_at": datetime.now(timezone.utc).isoformat()}},
        upsert=True,
    )
    mongo.close()


def _staff_login(phone: str) -> str:
    # Trigger the OTP row (start endpoint creates the doc); we then overwrite.
    requests.post(f"{API}/public/staff/login/otp", json={"phone": phone}, timeout=15)
    _run(_set_staff_otp(phone, "123456"))
    r = requests.post(f"{API}/public/staff/login/verify",
                       json={"phone": phone, "otp": "123456"}, timeout=15)
    assert r.status_code == 200, r.text
    return r.json()["token"]


async def _fetch_attendance(staff_id: str) -> dict | None:
    mongo = AsyncIOMotorClient(os.environ["MONGO_URL"])
    db = mongo[os.environ["DB_NAME"]]
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    row = await db.attendance.find_one(
        {"staff_id": staff_id, "date": today}, {"_id": 0})
    mongo.close()
    return row


async def _fetch_staff_state(staff_id: str) -> tuple[dict, dict]:
    mongo = AsyncIOMotorClient(os.environ["MONGO_URL"])
    db = mongo[os.environ["DB_NAME"]]
    fs = await db.field_staff.find_one({"id": staff_id}, {"_id": 0})
    trk = await db.staff_tracking.find_one({"staff_id": staff_id}, {"_id": 0})
    mongo.close()
    return fs, trk


async def _fetch_staff_session(staff_id: str, closed: bool = False) -> dict | None:
    mongo = AsyncIOMotorClient(os.environ["MONGO_URL"])
    db = mongo[os.environ["DB_NAME"]]
    q = {"staff_id": staff_id}
    if not closed:
        q["end_time"] = None
    row = await db.staff_duty_sessions.find_one(q, {"_id": 0},
                                                 sort=[("start_time", -1)])
    mongo.close()
    return row


def test_field_staff_logout_closes_all(sh):
    fs = _create_field_staff(sh)
    token = _staff_login(fs["phone"])
    h = {"Authorization": f"Bearer {token}"}
    # Start duty
    r = requests.post(f"{API}/staff-app/start-duty",
                       json={"latitude": 12.9, "longitude": 77.5},
                       headers=h, timeout=15)
    assert r.status_code == 200, r.text
    # Logout
    r = requests.post(f"{API}/staff-app/logout", headers=h, timeout=15)
    assert r.status_code == 200, r.text
    # Verify session closed with reason=logout
    sess = _run(_fetch_staff_session(fs["id"], closed=True))
    assert sess and sess["end_time"] is not None, sess
    reasons = [e.get("reason") for e in sess.get("events", []) if e.get("type") == "end_duty"]
    assert "logout" in reasons, reasons
    # Attendance closed with auto_ended=true, auto_reason=logout
    att = _run(_fetch_attendance(fs["id"]))
    assert att and att.get("end_at") is not None
    assert att.get("auto_ended") is True
    assert att.get("auto_reason") == "logout"
    # field_staff.status back to 'active'
    fs_state, trk = _run(_fetch_staff_state(fs["id"]))
    assert fs_state["status"] == "active"
    assert trk and trk.get("activity") == "offline"


# ==============================================================
# 7) Field staff auto-idle end (GET /staff-app/me triggers)
# ==============================================================
async def _patch_staff_session_idle(staff_id: str) -> None:
    mongo = AsyncIOMotorClient(os.environ["MONGO_URL"])
    db = mongo[os.environ["DB_NAME"]]
    past = (datetime.now(timezone.utc) - timedelta(minutes=6)).isoformat()
    s = await db.staff_duty_sessions.find_one({"staff_id": staff_id, "end_time": None})
    assert s, "no active field staff session"
    await db.staff_duty_sessions.update_one(
        {"id": s["id"]}, {"$set": {"last_activity_ts": past}})
    mongo.close()


def test_field_staff_auto_idle_end(sh):
    fs = _create_field_staff(sh)
    token = _staff_login(fs["phone"])
    h = {"Authorization": f"Bearer {token}"}
    r = requests.post(f"{API}/staff-app/start-duty",
                       json={"latitude": 12.9, "longitude": 77.5},
                       headers=h, timeout=15)
    assert r.status_code == 200, r.text
    _run(_patch_staff_session_idle(fs["id"]))
    # Any read of the session triggers auto-close. /staff-app/me itself only
    # reads attendance, but a task-related endpoint calls _active_session.
    # Simpler: hit /staff-app/tasks which calls into workforce _active_session
    # via /start; actually the trigger is the workforce _active_session read,
    # which /staff-app/tasks/{id}/start uses. We can trigger via /staff-app/ping
    # which also calls _workforce_active_session.
    r = requests.post(f"{API}/staff-app/ping",
                       json={"latitude": 12.9, "longitude": 77.5, "activity": "active"},
                       headers=h, timeout=15)
    assert r.status_code == 200, r.text
    # Now verify all 4 side effects
    sess = _run(_fetch_staff_session(fs["id"], closed=True))
    assert sess and sess["end_time"] is not None
    reasons = [e.get("reason") for e in sess.get("events", []) if e.get("type") == "end_duty"]
    assert "auto-idle" in reasons, reasons
    att = _run(_fetch_attendance(fs["id"]))
    assert att and att.get("end_at") is not None
    assert att.get("auto_ended") is True
    assert att.get("auto_reason") == "auto-idle"
    fs_state, trk = _run(_fetch_staff_state(fs["id"]))
    assert fs_state["status"] == "active"
    assert trk and trk.get("activity") == "offline"
    # And GET /staff-app/me should show on_duty=false
    r = requests.get(f"{API}/staff-app/me", headers=h, timeout=15)
    assert r.status_code == 200
    me = r.json()
    assert me.get("on_duty") is False
