"""
Backend regression tests for Modules 5-10 of Rescigo Health Admin:
- Module 5: Operations Engine (ops/plan, tasks, tasks/assign, status, routes)
- Module 6: Live Dashboard (KPIs, staff-locations, ping, alerts)
- Module 7: Staff Management
- Module 8: Fleet Management (vehicles, trips, fuel, maintenance)
- Module 9: QR Bag & Inventory
- Module 10: Disposal Center (checkin, receive, reconcile)
- RBAC & tenant isolation
"""
import os
import uuid
import time
from datetime import datetime, timedelta

import pytest
import requests

BASE_URL = (os.environ.get("REACT_APP_BACKEND_URL")
            or open("/app/frontend/.env").read().split("REACT_APP_BACKEND_URL=")[1].split("\n")[0].strip()
            ).rstrip("/")
API = f"{BASE_URL}/api"

ADMIN = ("admin@rescigo.health", "Admin@123")
MANAGER = ("manager@rescigo.health", "Manager@123")
OFFICE = ("office@rescigo.health", "Office@123")


def _login(email, password):
    r = requests.post(f"{API}/auth/login", json={"email": email, "password": password}, timeout=30)
    assert r.status_code == 200, f"Login failed {email}: {r.text}"
    return r.json()["access_token"]


def H(token):
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}


@pytest.fixture(scope="session")
def admin_token():
    return _login(*ADMIN)


@pytest.fixture(scope="session")
def manager_token():
    return _login(*MANAGER)


@pytest.fixture(scope="session")
def office_token():
    return _login(*OFFICE)


TAG = uuid.uuid4().hex[:6]


# -------------------- Module 7: Staff --------------------
class TestStaff:
    created_id = None
    phone = f"91{int(time.time())%10**8:08d}"
    device = f"DEV-{TAG}"

    def test_create_staff(self, admin_token):
        r = requests.post(f"{API}/staff", headers=H(admin_token), json={
            "name": f"TEST_Staff_{TAG}", "phone": self.phone,
            "role": "collector", "device_id": self.device,
        }, timeout=15)
        assert r.status_code == 200, r.text
        data = r.json()
        assert data["name"].startswith("TEST_Staff_")
        assert "id" in data
        TestStaff.created_id = data["id"]

    def test_duplicate_phone_rejected(self, admin_token):
        r = requests.post(f"{API}/staff", headers=H(admin_token), json={
            "name": "TEST_DupePhone", "phone": self.phone, "role": "collector",
        }, timeout=15)
        assert r.status_code == 400

    def test_duplicate_device_rejected(self, admin_token):
        r = requests.post(f"{API}/staff", headers=H(admin_token), json={
            "name": "TEST_DupeDev",
            "phone": f"92{int(time.time())%10**8:08d}",
            "device_id": self.device,
        }, timeout=15)
        assert r.status_code == 400

    def test_list_has_counts(self, admin_token):
        r = requests.get(f"{API}/staff", headers=H(admin_token), timeout=15)
        assert r.status_code == 200
        staff = r.json()
        assert len(staff) >= 1
        for s in staff[:3]:
            assert "tasks_completed" in s
            assert "tasks_pending" in s

    def test_office_cannot_create(self, office_token):
        r = requests.post(f"{API}/staff", headers=H(office_token), json={
            "name": "RBAC", "phone": "9000000000",
        }, timeout=15)
        assert r.status_code == 403

    def test_manager_cannot_delete(self, admin_token, manager_token):
        assert TestStaff.created_id
        r = requests.delete(f"{API}/staff/{TestStaff.created_id}",
                            headers=H(manager_token), timeout=15)
        assert r.status_code == 403


# -------------------- Module 8: Fleet --------------------
class TestFleet:
    vehicle_id = None
    vehicle_no = f"TEST-KL{TAG[:4].upper()}"
    staff_id_for_vehicle = None

    def test_create_vehicle(self, admin_token):
        r = requests.post(f"{API}/vehicles", headers=H(admin_token), json={
            "vehicle_no": self.vehicle_no, "type": "truck",
            "capacity_kg": 1000, "current_odometer": 100,
        }, timeout=15)
        assert r.status_code == 200, r.text
        TestFleet.vehicle_id = r.json()["id"]

    def test_duplicate_vehicle_no(self, admin_token):
        r = requests.post(f"{API}/vehicles", headers=H(admin_token), json={
            "vehicle_no": self.vehicle_no, "type": "truck",
        }, timeout=15)
        assert r.status_code == 400

    def test_odometer_decrease_rejected(self, admin_token):
        assert TestFleet.vehicle_id
        r = requests.put(f"{API}/vehicles/{TestFleet.vehicle_id}",
                         headers=H(admin_token), json={
                             "vehicle_no": self.vehicle_no, "type": "truck",
                             "current_odometer": 50,
                         }, timeout=15)
        assert r.status_code == 400

    def test_staff_double_assign(self, admin_token):
        # Create 2 vehicles; assign staff to first; try assign to second
        staff_list = requests.get(f"{API}/staff", headers=H(admin_token)).json()
        if not staff_list:
            pytest.skip("no staff")
        sid = staff_list[0]["id"]
        TestFleet.staff_id_for_vehicle = sid
        v1 = requests.post(f"{API}/vehicles", headers=H(admin_token), json={
            "vehicle_no": f"TV1-{TAG}", "assigned_staff_id": sid,
        }, timeout=15)
        assert v1.status_code == 200
        v2 = requests.post(f"{API}/vehicles", headers=H(admin_token), json={
            "vehicle_no": f"TV2-{TAG}", "assigned_staff_id": sid,
        }, timeout=15)
        assert v2.status_code == 400
        # cleanup
        requests.delete(f"{API}/vehicles/{v1.json()['id']}", headers=H(admin_token))

    def test_trip_odometer_start_low(self, admin_token):
        assert TestFleet.vehicle_id
        r = requests.post(f"{API}/trips", headers=H(admin_token), json={
            "vehicle_id": TestFleet.vehicle_id,
            "start_time": now_ts(),
            "odometer_start": 10,  # current is 100
        }, timeout=15)
        assert r.status_code == 400

    def test_trip_end_lt_start(self, admin_token):
        r = requests.post(f"{API}/trips", headers=H(admin_token), json={
            "vehicle_id": TestFleet.vehicle_id,
            "start_time": now_ts(),
            "odometer_start": 100, "odometer_end": 90,
        }, timeout=15)
        assert r.status_code == 400

    def test_trip_success_updates_odometer(self, admin_token):
        r = requests.post(f"{API}/trips", headers=H(admin_token), json={
            "vehicle_id": TestFleet.vehicle_id,
            "start_time": now_ts(),
            "odometer_start": 100, "odometer_end": 150,
        }, timeout=15)
        assert r.status_code == 200, r.text
        # verify vehicle odometer was updated
        v = next(
            x for x in requests.get(f"{API}/vehicles", headers=H(admin_token)).json()
            if x["id"] == TestFleet.vehicle_id
        )
        assert v["current_odometer"] == 150

    def test_fuel_crud(self, admin_token):
        r = requests.post(f"{API}/fuel", headers=H(admin_token), json={
            "vehicle_id": TestFleet.vehicle_id, "date": "2026-01-15",
            "amount": 1000, "liters": 10,
        }, timeout=15)
        assert r.status_code == 200
        fid = r.json()["id"]
        lst = requests.get(f"{API}/fuel?vehicle_id={TestFleet.vehicle_id}",
                           headers=H(admin_token)).json()
        assert any(f["id"] == fid for f in lst)
        dr = requests.delete(f"{API}/fuel/{fid}", headers=H(admin_token))
        assert dr.status_code == 200

    def test_maintenance_crud(self, admin_token):
        r = requests.post(f"{API}/maintenance", headers=H(admin_token), json={
            "vehicle_id": TestFleet.vehicle_id, "service_date": "2026-01-15",
            "cost": 500,
        }, timeout=15)
        assert r.status_code == 200

    def test_office_rbac(self, office_token):
        r = requests.post(f"{API}/vehicles", headers=H(office_token), json={
            "vehicle_no": "RBAC-X",
        }, timeout=15)
        assert r.status_code == 403

    def test_manager_cannot_delete_vehicle(self, manager_token):
        if TestFleet.vehicle_id:
            r = requests.delete(f"{API}/vehicles/{TestFleet.vehicle_id}",
                                headers=H(manager_token), timeout=15)
            assert r.status_code == 403


def now_ts():
    return datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%S")


# -------------------- Module 5: Operations --------------------
class TestOperations:
    ward_id = None
    sched_id = None
    customer_id = None
    task_id = None
    staff_id = None
    date = (datetime.utcnow() + timedelta(days=1)).strftime("%Y-%m-%d")

    @classmethod
    def _weekday(cls, date_str):
        days = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
        return days[datetime.strptime(date_str, "%Y-%m-%d").weekday()]

    def test_setup_ward_schedule_customer(self, admin_token):
        # Find a ward
        wards = requests.get(f"{API}/locations?type=ward",
                             headers=H(admin_token)).json()
        assert wards, "No wards seeded"
        TestOperations.ward_id = wards[0]["id"]

        # Create a schedule covering the test date's weekday
        wd = self._weekday(self.date)
        s = requests.post(f"{API}/schedules", headers=H(admin_token), json={
            "ward_id": TestOperations.ward_id, "days": [wd],
            "start_time": "06:00", "end_time": "10:00",
        }, timeout=15)
        assert s.status_code == 200, s.text
        TestOperations.sched_id = s.json()["id"]

        # Create an approved customer in that ward
        c = requests.post(f"{API}/customers", headers=H(admin_token), json={
            "name": f"TEST_OpsCust_{TAG}",
            "phone": f"95{int(time.time())%10**8:08d}",
            "latitude": 10.0, "longitude": 76.3,
            "ward_id": TestOperations.ward_id,
        }, timeout=15)
        assert c.status_code == 200, c.text
        TestOperations.customer_id = c.json()["id"]

        # Need a staff
        st = requests.get(f"{API}/staff", headers=H(admin_token)).json()
        assert st
        TestOperations.staff_id = st[0]["id"]

    def test_generate_plan(self, admin_token):
        r = requests.post(f"{API}/ops/plan", headers=H(admin_token),
                          json={"date": self.date}, timeout=20)
        assert r.status_code == 200, r.text
        data = r.json()
        assert data["created"] >= 1
        # Idempotent re-run
        r2 = requests.post(f"{API}/ops/plan", headers=H(admin_token),
                           json={"date": self.date}, timeout=20)
        data2 = r2.json()
        assert data2["skipped"] >= data["created"]
        assert data2["created"] == 0

    def test_task_listed_and_assign(self, admin_token):
        tasks = requests.get(f"{API}/tasks?date={self.date}", headers=H(admin_token)).json()
        tt = [t for t in tasks if t["customer_id"] == TestOperations.customer_id]
        assert tt
        TestOperations.task_id = tt[0]["id"]

        r = requests.post(f"{API}/tasks/assign", headers=H(admin_token), json={
            "task_ids": [TestOperations.task_id],
            "staff_id": TestOperations.staff_id,
        }, timeout=15)
        assert r.status_code == 200, r.text
        assert r.json()["assigned"] == 1

    def test_status_transitions(self, admin_token):
        tid = TestOperations.task_id
        # pending -> completed is rejected
        r = requests.post(f"{API}/tasks/{tid}/status", headers=H(admin_token),
                          json={"status": "completed"}, timeout=15)
        assert r.status_code == 400

        # pending -> in_progress
        r = requests.post(f"{API}/tasks/{tid}/status", headers=H(admin_token),
                          json={"status": "in_progress"}, timeout=15)
        assert r.status_code == 200

        # in_progress -> completed
        r = requests.post(f"{API}/tasks/{tid}/status", headers=H(admin_token),
                          json={"status": "completed"}, timeout=15)
        assert r.status_code == 200

        # completed -> anything rejected
        r = requests.post(f"{API}/tasks/{tid}/status", headers=H(admin_token),
                          json={"status": "in_progress"}, timeout=15)
        assert r.status_code == 400

    def test_assign_completed_rejected(self, admin_token):
        # completed task cannot be assigned again
        r = requests.post(f"{API}/tasks/assign", headers=H(admin_token), json={
            "task_ids": [TestOperations.task_id],
            "staff_id": TestOperations.staff_id,
        }, timeout=15)
        assert r.status_code == 400

    def test_route_create_and_lock(self, admin_token):
        r = requests.post(f"{API}/routes", headers=H(admin_token), json={
            "date": self.date, "staff_id": TestOperations.staff_id,
            "task_sequence": [],
        }, timeout=15)
        assert r.status_code == 200
        rid = r.json()["id"]
        lk = requests.post(f"{API}/routes/{rid}/lock",
                           headers=H(admin_token), timeout=15)
        assert lk.status_code == 200


# -------------------- Module 9: QR --------------------
class TestQR:
    batch_id = None
    qr_id = None
    qr_code = None

    def test_generate(self, admin_token):
        r = requests.post(f"{API}/qr/generate", headers=H(admin_token),
                          json={"count": 3, "batch_label": f"T{TAG}"}, timeout=15)
        assert r.status_code == 200, r.text
        data = r.json()
        assert data["count"] == 3
        assert data["first_code"].startswith(f"RSG-T{TAG}-")
        TestQR.batch_id = data["batch_id"]

    def test_list_and_batches(self, admin_token):
        lst = requests.get(f"{API}/qr?batch_id={TestQR.batch_id}",
                          headers=H(admin_token)).json()
        assert len(lst) == 3
        TestQR.qr_id = lst[0]["id"]
        TestQR.qr_code = lst[0]["qr_code"]
        # unique per tenant
        codes = [q["qr_code"] for q in lst]
        assert len(codes) == len(set(codes))

        batches = requests.get(f"{API}/qr/batches", headers=H(admin_token)).json()
        our = next(b for b in batches if b["batch_id"] == TestQR.batch_id)
        assert our["total"] == 3
        assert our["by_status"].get("generated") == 3

    def test_assign(self, admin_token):
        # need an approved customer
        cust = TestOperations.customer_id
        assert cust
        r = requests.post(f"{API}/qr/assign", headers=H(admin_token), json={
            "qr_id": TestQR.qr_id, "customer_id": cust,
        }, timeout=15)
        assert r.status_code == 200, r.text
        # cannot reassign
        r2 = requests.post(f"{API}/qr/assign", headers=H(admin_token), json={
            "qr_id": TestQR.qr_id, "customer_id": cust,
        }, timeout=15)
        assert r2.status_code == 400

    def test_scan_lifecycle_order(self, admin_token):
        # cannot skip: cannot go collected -> assigned backwards
        r = requests.post(f"{API}/qr/scan", headers=H(admin_token), json={
            "qr_code": TestQR.qr_code, "transition": "collected", "weight_kg": 5,
        }, timeout=15)
        assert r.status_code == 200
        # backward
        r_bad = requests.post(f"{API}/qr/scan", headers=H(admin_token), json={
            "qr_code": TestQR.qr_code, "transition": "assigned",
        }, timeout=15)
        assert r_bad.status_code == 400

    def test_scan_manual_creates_alert(self, admin_token):
        # Next bag manual
        lst = requests.get(f"{API}/qr?batch_id={TestQR.batch_id}",
                          headers=H(admin_token)).json()
        second = [q for q in lst if q["status"] == "generated"][0]
        # must assign first (only generated->assigned allowed)
        requests.post(f"{API}/qr/assign", headers=H(admin_token), json={
            "qr_id": second["id"], "customer_id": TestOperations.customer_id,
        }, timeout=15)
        before = requests.get(f"{API}/alerts?status=open", headers=H(admin_token)).json()
        r = requests.post(f"{API}/qr/scan", headers=H(admin_token), json={
            "qr_code": second["qr_code"], "transition": "collected",
            "weight_kg": 4, "manual": True,
        }, timeout=15)
        assert r.status_code == 200
        after = requests.get(f"{API}/alerts?status=open", headers=H(admin_token)).json()
        assert len(after) > len(before)

    def test_inventory(self, admin_token):
        r = requests.get(f"{API}/qr/inventory", headers=H(admin_token))
        assert r.status_code == 200
        data = r.json()
        assert "total" in data and "by_status" in data and "estimated_missing" in data

    def test_office_cannot_generate(self, office_token):
        r = requests.post(f"{API}/qr/generate", headers=H(office_token),
                          json={"count": 1}, timeout=15)
        assert r.status_code == 403


# -------------------- Module 10: Disposal --------------------
class TestDisposal:
    checkin_id = None
    qr_for_mismatch = None

    def test_checkin(self, admin_token):
        v = next(
            x for x in requests.get(f"{API}/vehicles", headers=H(admin_token)).json()
            if x["id"] == TestFleet.vehicle_id
        )
        r = requests.post(f"{API}/disposal/checkin", headers=H(admin_token), json={
            "vehicle_id": v["id"], "collected_weight_kg": 100,
        }, timeout=15)
        assert r.status_code == 200, r.text
        TestDisposal.checkin_id = r.json()["id"]

    def test_second_checkin_same_vehicle_rejected(self, admin_token):
        r = requests.post(f"{API}/disposal/checkin", headers=H(admin_token), json={
            "vehicle_id": TestFleet.vehicle_id, "collected_weight_kg": 10,
        }, timeout=15)
        assert r.status_code == 400

    def test_receive_collected_qr(self, admin_token):
        # QR in 'collected' state from TestQR
        r = requests.post(f"{API}/disposal/receive", headers=H(admin_token), json={
            "checkin_id": TestDisposal.checkin_id,
            "qr_code": TestQR.qr_code, "weight_kg": 5,
        }, timeout=15)
        assert r.status_code == 200
        # QR should now be received
        lst = requests.get(f"{API}/qr?batch_id={TestQR.batch_id}",
                          headers=H(admin_token)).json()
        rec = next(q for q in lst if q["qr_code"] == TestQR.qr_code)
        assert rec["status"] == "received"

        # Receiving same QR again fails (already received)
        r2 = requests.post(f"{API}/disposal/receive", headers=H(admin_token), json={
            "checkin_id": TestDisposal.checkin_id,
            "qr_code": TestQR.qr_code, "weight_kg": 5,
        }, timeout=15)
        assert r2.status_code == 400

    def test_reconcile_mismatch_creates_alert(self, admin_token):
        # collected=100, received=5 -> huge mismatch
        before = requests.get(f"{API}/alerts?status=open",
                              headers=H(admin_token)).json()
        r = requests.post(f"{API}/disposal/reconcile", headers=H(admin_token),
                          json={"checkin_id": TestDisposal.checkin_id}, timeout=15)
        assert r.status_code == 200, r.text
        data = r.json()
        assert data["status"] == "reconciled"
        assert data["mismatch"] is True
        assert abs(data["diff_pct"]) > 3.0
        after = requests.get(f"{API}/alerts?status=open",
                             headers=H(admin_token)).json()
        # disposal.mismatch alert
        new_alerts = [a for a in after if a not in before]
        assert any(a.get("type") == "disposal.mismatch" and a.get("severity") == "high"
                   for a in after)

    def test_receive_on_closed_checkin(self, admin_token):
        lst = requests.get(f"{API}/qr?batch_id={TestQR.batch_id}",
                          headers=H(admin_token)).json()
        any_qr = [q for q in lst if q["status"] == "collected"]
        if not any_qr:
            pytest.skip("no other collected qr")
        r = requests.post(f"{API}/disposal/receive", headers=H(admin_token), json={
            "checkin_id": TestDisposal.checkin_id,
            "qr_code": any_qr[0]["qr_code"], "weight_kg": 5,
        }, timeout=15)
        assert r.status_code == 400


# -------------------- Module 6: Live --------------------
class TestLive:
    alert_id = None

    def test_kpis(self, admin_token):
        r = requests.get(f"{API}/live/kpis", headers=H(admin_token))
        assert r.status_code == 200
        data = r.json()
        for k in ("total_tasks", "completed", "pending", "missed",
                  "on_duty", "active_staff", "alerts_open", "zones"):
            assert k in data

    def test_ping_and_staff_locations(self, admin_token):
        staff = requests.get(f"{API}/staff", headers=H(admin_token)).json()
        if not staff:
            pytest.skip("no staff")
        sid = staff[0]["id"]
        r = requests.post(f"{API}/live/ping", headers=H(admin_token), json={
            "staff_id": sid, "latitude": 9.9312, "longitude": 76.2673,
            "activity": "active",
        }, timeout=15)
        assert r.status_code == 200
        locs = requests.get(f"{API}/live/staff-locations",
                           headers=H(admin_token)).json()
        match = [l for l in locs if l["staff_id"] == sid]
        assert match
        assert "staff_name" in match[0]
        assert match[0]["staff_name"] == staff[0]["name"]

    def test_alerts_list_and_ack(self, admin_token):
        alerts = requests.get(f"{API}/alerts?status=open",
                              headers=H(admin_token)).json()
        assert isinstance(alerts, list)
        if alerts:
            TestLive.alert_id = alerts[0]["id"]
            r = requests.post(f"{API}/alerts/{TestLive.alert_id}/ack",
                              headers=H(admin_token),
                              json={"status": "acknowledged"}, timeout=15)
            assert r.status_code == 200
            check = requests.get(f"{API}/alerts", headers=H(admin_token)).json()
            m = next(a for a in check if a["id"] == TestLive.alert_id)
            assert m["status"] == "acknowledged"


# -------------------- RBAC / Tenant --------------------
class TestRBACNew:
    def test_office_cannot_ops_plan(self, office_token):
        r = requests.post(f"{API}/ops/plan", headers=H(office_token),
                          json={"date": "2026-01-15"}, timeout=15)
        assert r.status_code == 403

    def test_office_cannot_checkin(self, office_token):
        r = requests.post(f"{API}/disposal/checkin", headers=H(office_token),
                          json={"vehicle_id": "x"}, timeout=15)
        assert r.status_code == 403

    def test_manager_cannot_delete_qr(self, manager_token, admin_token):
        # Admin creates; manager deletes — but we don't have a qr delete route, skip
        # Instead: manager cannot delete vehicle (already in TestFleet) nor staff
        # Add a specific check: manager cannot DELETE staff
        r = requests.delete(f"{API}/staff/nonexistent_id",
                            headers=H(manager_token), timeout=15)
        assert r.status_code == 403
