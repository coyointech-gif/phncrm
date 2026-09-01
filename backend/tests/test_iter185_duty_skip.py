"""Iter 185 backend tests.

Covers:
  * GET /api/operations/live-agents duty enrichment (on_task / on_break /
    off_duty / idle, break_minutes, current_task_id, employee_status)
  * POST /api/staff-app/tasks/{id}/skip  (keep vs cancel reasons, snooze)
  * POST /api/staff-app/tasks/{id}/reopen
  * GET  /api/staff-app/tasks includes status='skipped' rows (locked=False)
"""
import os
from datetime import date, datetime, timedelta, timezone

import jwt
import pytest
import requests
from dotenv import dotenv_values
from pymongo import MongoClient

fe = dotenv_values("/app/frontend/.env")
be = dotenv_values("/app/backend/.env")
BASE_URL = (os.environ.get("REACT_APP_BACKEND_URL")
            or fe.get("REACT_APP_BACKEND_URL")).rstrip("/")
API = f"{BASE_URL}/api"
TID = "tenant_rescigo_default"
PFX = "TEST185"
LAT, LNG = 8.5241, 76.9366

ADMIN_EMAIL = "hello.reactdm@gmail.com"

STAFF = {
    "task": f"{PFX}-S-TASK",
    "break": f"{PFX}-S-BREAK",
    "off": f"{PFX}-S-OFF",
    "idle": f"{PFX}-S-IDLE",
    "skip": f"{PFX}-S-SKIP",
}


def _mongo():
    c = MongoClient(be["MONGO_URL"])
    return c, c[be["DB_NAME"]]


def _staff_token(sid):
    payload = {"sub": sid, "phone": "9100000009", "tenant_id": TID,
               "device_id": "", "type": "staff",
               "exp": datetime.now(timezone.utc) + timedelta(days=1)}
    return jwt.encode(payload, be["JWT_SECRET"], algorithm="HS256")


def _cleanup(db):
    db.field_staff.delete_many({"id": {"$regex": f"^{PFX}-S-"}})
    db.staff_tracking.delete_many({"staff_id": {"$regex": f"^{PFX}-S-"}})
    db.attendance.delete_many({"staff_id": {"$regex": f"^{PFX}-S-"}})
    db.tasks.delete_many({"id": {"$regex": f"^{PFX}-T-"}})
    db.service_requests.delete_many({"id": {"$regex": f"^{PFX}-SR-"}})


@pytest.fixture(scope="module")
def seeded():
    client, db = _mongo()
    _cleanup(db)
    now = datetime.now(timezone.utc)
    today = now.strftime("%Y-%m-%d")
    cust = db.customers.find_one({"tenant_id": TID}, {"_id": 0, "id": 1})
    cust_id = cust["id"] if cust else f"{PFX}-CUST"

    for key, sid in STAFF.items():
        db.field_staff.replace_one({"id": sid}, {
            "id": sid, "tenant_id": TID, "name": f"TEST185 {key}",
            "phone": f"910000{abs(hash(sid)) % 10000:04d}",
            "status": "active", "role": "field_staff",
        }, upsert=True)
        db.staff_tracking.replace_one({"staff_id": sid}, {
            "staff_id": sid, "tenant_id": TID,
            "latitude": LAT + 0.003, "longitude": LNG + 0.003,
            "updated_at": (now - timedelta(minutes=2)).isoformat(),
        }, upsert=True)

    # (a) on_task
    db.tasks.insert_one({
        "id": f"{PFX}-T-ONTASK", "tenant_id": TID,
        "assigned_staff_id": STAFF["task"], "customer_id": cust_id,
        "date": today, "status": "in_progress", "sequence": 1,
        "sr_detached_at": None,
        "start_time": now.isoformat(), "created_at": now.isoformat(),
    })
    # (b) on_break — open break event 12 min ago
    db.attendance.insert_one({
        "id": f"{PFX}-ATT-BREAK", "tenant_id": TID,
        "staff_id": STAFF["break"], "date": today,
        "start_at": (now - timedelta(hours=3)).isoformat(),
        "break_events": [
            {"start": (now - timedelta(hours=2)).isoformat(),
             "end": (now - timedelta(hours=1, minutes=40)).isoformat()},
            {"start": (now - timedelta(minutes=12)).isoformat(), "end": None},
        ],
    })
    # (c) off_duty — attendance closed
    db.attendance.insert_one({
        "id": f"{PFX}-ATT-OFF", "tenant_id": TID,
        "staff_id": STAFF["off"], "date": today,
        "start_at": (now - timedelta(hours=6)).isoformat(),
        "end_at": (now - timedelta(minutes=30)).isoformat(),
        "break_events": [],
    })
    # (d) idle — nothing else

    # Skip-flow tasks + SRs
    skip_specs = ["LATER", "WRONG", "NOCUST", "GATE", "NOPICK", "TILL",
                  "BADREASON", "DONE", "FOREIGN"]
    for tag in skip_specs:
        srid = f"{PFX}-SR-{tag}"
        db.service_requests.replace_one({"id": srid}, {
            "id": srid, "request_no": srid, "tenant_id": TID,
            "source": "customer_app", "customer_id": cust_id,
            "customer_name": "TEST185 Customer", "customer_phone": "9111100000",
            "service_category": "TEST185", "description": "iter185 seed",
            "priority": "NORMAL", "status": "SCHEDULED",
            "scheduled_date": today,
            "created_at": now.isoformat(), "deleted_at": None,
        }, upsert=True)
        db.tasks.insert_one({
            "id": f"{PFX}-T-{tag}", "tenant_id": TID,
            "assigned_staff_id": (STAFF["task"] if tag == "FOREIGN"
                                  else STAFF["skip"]),
            "customer_id": cust_id, "service_request_id": srid,
            "date": today, "sequence": 2, "sr_detached_at": None,
            "status": "completed" if tag == "DONE" else "pending",
            "created_at": now.isoformat(),
        })
    yield {"db": db, "today": today, "cust_id": cust_id}
    _cleanup(db)
    client.close()


@pytest.fixture(scope="module")
def admin_token():
    client, db = _mongo()
    u = db.users.find_one({"email": ADMIN_EMAIL}, {"_id": 0, "id": 1, "role": 1})
    client.close()
    if not u:
        pytest.fail("Superadmin user not found in DB")
    payload = {"sub": u["id"], "email": ADMIN_EMAIL, "role": u.get("role", "superadmin"),
               "tenant_id": TID, "type": "access",
               "exp": datetime.now(timezone.utc) + timedelta(hours=2)}
    return jwt.encode(payload, be["JWT_SECRET"], algorithm="HS256")


@pytest.fixture(scope="module")
def skip_hdr():
    return {"Authorization": f"Bearer {_staff_token(STAFF['skip'])}"}


# ── BE: live-agents duty enrichment ────────────────────────────────────
class TestLiveAgentsDuty:
    def _agents(self, admin_token):
        r = requests.get(f"{API}/operations/live-agents",
                         headers={"Authorization": f"Bearer {admin_token}"},
                         timeout=60)
        assert r.status_code == 200, r.text
        body = r.json()
        agents = body.get("agents") if isinstance(body, dict) else body
        assert isinstance(agents, list)
        return {a["id"]: a for a in agents}

    def test_on_task(self, seeded, admin_token):
        a = self._agents(admin_token).get(STAFF["task"])
        assert a, "on_task agent missing from live-agents"
        assert a["duty_status"] == "on_task", a
        assert a["current_task_id"] == f"{PFX}-T-ONTASK"
        assert a["employee_status"] == "active"

    def test_on_break(self, seeded, admin_token):
        a = self._agents(admin_token).get(STAFF["break"])
        assert a, "on_break agent missing"
        assert a["duty_status"] == "on_break", a
        assert 10 <= a["break_minutes"] <= 15, a["break_minutes"]

    def test_off_duty(self, seeded, admin_token):
        a = self._agents(admin_token).get(STAFF["off"])
        assert a, "off_duty agent missing"
        assert a["duty_status"] == "off_duty", a

    def test_idle(self, seeded, admin_token):
        a = self._agents(admin_token).get(STAFF["idle"])
        assert a, "idle agent missing"
        assert a["duty_status"] == "idle", a
        assert a["break_minutes"] is None
        assert a["current_task_id"] is None
        assert isinstance(a["lat"], float) and isinstance(a["lng"], float)


# ── BE: skip flow ─────────────────────────────────────────────────────
class TestSkipFlow:
    def _tasks(self, hdr):
        r = requests.get(f"{API}/staff-app/tasks", headers=hdr, timeout=60)
        assert r.status_code == 200, r.text
        return {t["id"]: t for t in r.json()}

    def test_skip_later_service_keeps_task(self, seeded, skip_hdr):
        tid_ = f"{PFX}-T-LATER"
        r = requests.post(f"{API}/staff-app/tasks/{tid_}/skip", headers=skip_hdr,
                          json={"reason": "later_service", "notes": "come at 6pm"},
                          timeout=60)
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "skipped"
        rows = self._tasks(skip_hdr)
        assert tid_ in rows, "skipped task disappeared from /staff-app/tasks"
        t = rows[tid_]
        assert t["status"] == "skipped"
        assert t["skip_reason"] == "later_service"
        assert t["skip_notes"] == "come at 6pm"
        assert t["locked"] is False
        sr = seeded["db"].service_requests.find_one({"id": f"{PFX}-SR-LATER"})
        assert sr["status"] == "SCHEDULED", "SR must stay untouched for keep reason"

    def test_skip_wrong_address_keeps_task(self, seeded, skip_hdr):
        tid_ = f"{PFX}-T-WRONG"
        r = requests.post(f"{API}/staff-app/tasks/{tid_}/skip", headers=skip_hdr,
                          json={"reason": "wrong_address"}, timeout=60)
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "skipped"
        sr = seeded["db"].service_requests.find_one({"id": f"{PFX}-SR-WRONG"})
        assert sr["status"] == "SCHEDULED"

    @pytest.mark.parametrize("reason,tag", [
        ("no_customer", "NOCUST"), ("gate_closed", "GATE"), ("no_pickup", "NOPICK"),
    ])
    def test_skip_cancel_reasons(self, seeded, skip_hdr, reason, tag):
        tid_ = f"{PFX}-T-{tag}"
        r = requests.post(f"{API}/staff-app/tasks/{tid_}/skip", headers=skip_hdr,
                          json={"reason": reason}, timeout=60)
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "cancelled"
        t = seeded["db"].tasks.find_one({"id": tid_})
        assert t["status"] == "cancelled"
        sr = seeded["db"].service_requests.find_one({"id": f"{PFX}-SR-{tag}"})
        assert sr["status"] == "CANCELLED", sr.get("status")
        assert sr["cancellation_reason"] == reason

    def test_skip_no_service_till_reschedules_sr(self, seeded, skip_hdr):
        tid_ = f"{PFX}-T-TILL"
        r = requests.post(f"{API}/staff-app/tasks/{tid_}/skip", headers=skip_hdr,
                          json={"reason": "no_service_till",
                                "snooze_until": "2026-09-15"}, timeout=60)
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "cancelled"
        t = seeded["db"].tasks.find_one({"id": tid_})
        assert t["status"] == "cancelled"
        sr = seeded["db"].service_requests.find_one({"id": f"{PFX}-SR-TILL"})
        assert sr["scheduled_date"] == "2026-09-15", sr.get("scheduled_date")
        assert sr["status"] == "SCHEDULED"

    def test_invalid_reason_400(self, seeded, skip_hdr):
        r = requests.post(f"{API}/staff-app/tasks/{PFX}-T-BADREASON/skip",
                          headers=skip_hdr, json={"reason": "banana"}, timeout=60)
        assert r.status_code == 400, r.text

    def test_skip_non_active_task_400(self, seeded, skip_hdr):
        r = requests.post(f"{API}/staff-app/tasks/{PFX}-T-DONE/skip",
                          headers=skip_hdr, json={"reason": "no_customer"},
                          timeout=60)
        assert r.status_code == 400, r.text

    def test_skip_foreign_task_404(self, seeded, skip_hdr):
        r = requests.post(f"{API}/staff-app/tasks/{PFX}-T-FOREIGN/skip",
                          headers=skip_hdr, json={"reason": "no_customer"},
                          timeout=60)
        assert r.status_code == 404, r.text

    def test_skip_missing_task_404(self, seeded, skip_hdr):
        r = requests.post(f"{API}/staff-app/tasks/{PFX}-T-NOPE/skip",
                          headers=skip_hdr, json={"reason": "no_customer"},
                          timeout=60)
        assert r.status_code == 404, r.text

    def test_skip_requires_auth(self, seeded):
        r = requests.post(f"{API}/staff-app/tasks/{PFX}-T-LATER/skip",
                          json={"reason": "no_customer"}, timeout=60)
        assert r.status_code in (401, 403), r.status_code


# ── BE: reopen ────────────────────────────────────────────────────────
class TestReopen:
    def test_reopen_skipped_task(self, seeded, skip_hdr):
        tid_ = f"{PFX}-T-WRONG"   # skipped in TestSkipFlow
        pre = seeded["db"].tasks.find_one({"id": tid_})
        assert pre["status"] == "skipped", "precondition: task should be skipped"
        r = requests.post(f"{API}/staff-app/tasks/{tid_}/reopen",
                          headers=skip_hdr, timeout=60)
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "pending"
        t = seeded["db"].tasks.find_one({"id": tid_})
        assert t["status"] == "pending"
        assert t.get("reopened_at")
        assert "skipped_at" not in t
        rows = requests.get(f"{API}/staff-app/tasks", headers=skip_hdr,
                            timeout=60).json()
        row = next(x for x in rows if x["id"] == tid_)
        assert row["status"] == "pending"

    def test_reopen_non_skipped_400(self, seeded, skip_hdr):
        r = requests.post(f"{API}/staff-app/tasks/{PFX}-T-NOCUST/reopen",
                          headers=skip_hdr, timeout=60)
        assert r.status_code == 400, r.text

    def test_reopen_missing_404(self, seeded, skip_hdr):
        r = requests.post(f"{API}/staff-app/tasks/{PFX}-T-NOPE/reopen",
                          headers=skip_hdr, timeout=60)
        assert r.status_code == 404, r.text


# ── BE: skipped rows in backlog / upcoming buckets ────────────────────
class TestSkippedBuckets:
    def test_backlog_and_upcoming_skipped_visible(self, seeded, skip_hdr):
        db = seeded["db"]
        y = (date.today() - timedelta(days=3)).isoformat()
        f = (date.today() + timedelta(days=3)).isoformat()
        for tag, d in (("BACKLOG", y), ("UPCOMING", f)):
            db.tasks.insert_one({
                "id": f"{PFX}-T-SK{tag}", "tenant_id": TID,
                "assigned_staff_id": STAFF["skip"],
                "customer_id": seeded["cust_id"], "date": d,
                "status": "skipped", "skip_reason": "later_service",
                "sr_detached_at": None, "sequence": 9,
                "created_at": datetime.now(timezone.utc).isoformat(),
            })
        rows = requests.get(f"{API}/staff-app/tasks", headers=skip_hdr,
                            timeout=60).json()
        ids = {t["id"]: t for t in rows}
        assert f"{PFX}-T-SKBACKLOG" in ids, "skipped backlog row missing"
        assert f"{PFX}-T-SKUPCOMING" in ids, "skipped upcoming row missing"
        assert ids[f"{PFX}-T-SKBACKLOG"]["locked"] is False
        assert ids[f"{PFX}-T-SKUPCOMING"]["locked"] is False
