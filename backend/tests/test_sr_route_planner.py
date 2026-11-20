# SR Route Planner (customer-made SR map & route): depots, staff live location, optimize, bulk schedule/reschedule, customer popup
# Requires: python3 tests/srp_seed_helper.py seed  (writes /tmp/srp_seed.json); cleanup: ... cleanup
import json
import os
import re

import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
SEED = json.load(open("/tmp/srp_seed.json"))
DB = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
SRS = SEED["srs"]  # 0,1,2 NEW+GPS ; 3 SCHEDULED (staff_b) +GPS ; 4 NEW no GPS
START = {"lat": 10.52, "lng": 76.21, "label": "TEST start"}
EXTRA = "/tmp/srp_extra.json"


def _track(kind, val):
    d = json.load(open(EXTRA)) if os.path.exists(EXTRA) else {}
    d.setdefault(kind, []).append(val)
    json.dump(d, open(EXTRA, "w"))


@pytest.fixture(scope="module")
def adm():
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {SEED['admin_token']}"})
    return s


@pytest.fixture(scope="module")
def state():
    return {}


# --- saved start points ---
class TestDepots:
    def test_crud_soft_delete(self, adm):
        r = adm.post(f"{BASE_URL}/api/operations/route-depots", json={"name": "TEST_Depot", "lat": 10.6, "lng": 76.3})
        assert r.status_code == 200, r.text
        d = r.json()
        _track("depots", d["id"])
        assert d["name"] == "TEST_Depot" and d["deleted_at"] is None and "_id" not in d
        lst = adm.get(f"{BASE_URL}/api/operations/route-depots").json()
        assert any(x["id"] == d["id"] for x in lst)
        assert adm.delete(f"{BASE_URL}/api/operations/route-depots/{d['id']}").status_code == 200
        lst = adm.get(f"{BASE_URL}/api/operations/route-depots").json()
        assert not any(x["id"] == d["id"] for x in lst)
        assert DB.route_depots.find_one({"id": d["id"]})["deleted_at"]  # soft delete
        assert adm.delete(f"{BASE_URL}/api/operations/route-depots/{d['id']}").status_code == 404

    def test_validation(self, adm):
        assert adm.post(f"{BASE_URL}/api/operations/route-depots", json={"name": "X", "lat": 10, "lng": 76}).status_code == 422
        assert adm.post(f"{BASE_URL}/api/operations/route-depots", json={"name": "TEST_bad", "lat": 99, "lng": 76}).status_code == 422

    def test_requires_auth(self):
        assert requests.get(f"{BASE_URL}/api/operations/route-depots").status_code in (401, 403)


# --- staff live location ---
class TestStaffLocation:
    def test_found(self, adm):
        r = adm.get(f"{BASE_URL}/api/operations/sr-route/staff-location/{SEED['staff_a']}")
        assert r.status_code == 200
        assert r.json()["lat"] == 10.53 and r.json()["lng"] == 76.22

    def test_missing(self, adm):
        r = adm.get(f"{BASE_URL}/api/operations/sr-route/staff-location/{SEED['staff_b']}")
        assert r.status_code == 404
        assert "live location" in r.json()["detail"]


# --- optimize ---
class TestOptimize:
    def test_optimize(self, adm, state):
        r = adm.post(f"{BASE_URL}/api/operations/sr-route/optimize",
                     json={"start": START, "sr_ids": SRS, "start_time": "09:00", "service_min": 10}, timeout=60)
        assert r.status_code == 200, r.text
        p = r.json()
        state["plan"] = p
        print("source", p["source"], "km", p["distance_km"], "finish", p["finish_eta"])
        assert [s["seq"] for s in p["stops"]] == [1, 2, 3, 4]
        assert {s["id"] for s in p["stops"]} == set(SRS[:4])
        assert [s["id"] for s in p["skipped"]] == [SRS[4]]
        assert p["source"] in ("road", "straight_line")
        for s in p["stops"]:
            assert re.match(r"^\d{2}:\d{2}$", s["eta"]) and isinstance(s["leg_km"], (int, float))
            assert "lat" in s and "lng" in s
        assert p["stops"][-1]["id"] == SRS[2]  # farthest point (10.60,76.30) must be last in an open path
        assert p["stops"][0]["eta"] >= "09:00"
        assert abs(sum(s["leg_km"] for s in p["stops"]) - p["distance_km"]) < 0.1
        assert len(p["geometry"]) >= 2 and len(p["geometry"][0]) == 2
        assert p["finish_eta"] >= p["stops"][-1]["eta"]

    def test_no_location(self, adm):
        r = adm.post(f"{BASE_URL}/api/operations/sr-route/optimize", json={"start": START, "sr_ids": [SRS[4]]})
        assert r.status_code == 400

    def test_bad_time(self, adm):
        r = adm.post(f"{BASE_URL}/api/operations/sr-route/optimize", json={"start": START, "sr_ids": SRS, "start_time": "9am"})
        assert r.status_code == 422


# --- bulk schedule / reschedule ---
class TestSchedule:
    def _body(self, state, date, reason=None, extra_ids=()):
        p = state["plan"]
        return {"sr_ids": [s["id"] for s in p["stops"]] + list(extra_ids),
                "etas": [s["eta"] for s in p["stops"]] + [None] * len(extra_ids),
                "date": date, "staff_id": SEED["staff_a"], "start": START,
                "distance_km": p["distance_km"], "duration_min": p["duration_min"], "reason": reason}

    def test_reason_required(self, adm, state):
        r = adm.post(f"{BASE_URL}/api/operations/sr-route/schedule", json=self._body(state, "2026-11-24"))
        assert r.status_code == 400
        assert DB.service_requests.find_one({"id": SRS[0]})["status"] == "NEW"  # nothing applied

    def test_bad_staff(self, adm, state):
        b = self._body(state, "2026-11-24", "TEST reason")
        b["staff_id"] = "nope"
        assert adm.post(f"{BASE_URL}/api/operations/sr-route/schedule", json=b).status_code == 404

    def test_schedule_all(self, adm, state):
        r = adm.post(f"{BASE_URL}/api/operations/sr-route/schedule",
                     json=self._body(state, "2026-11-24", "TEST_ route plan", extra_ids=["TEST_missing_sr"]), timeout=60)
        assert r.status_code == 200, r.text
        d = r.json()
        print(d)
        assert d["ok_count"] == 4
        assert len(d["failed"]) == 1 and d["failed"][0]["id"] == "TEST_missing_sr"
        state["plan_id"] = d["plan_id"]
        acts = {x["id"]: x.get("action") for x in d["results"]}
        assert acts[SRS[3]] == "rescheduled" and acts[SRS[0]] == "scheduled"
        for s in state["plan"]["stops"]:
            sr = DB.service_requests.find_one({"id": s["id"]})
            assert sr["status"] == "SCHEDULED"
            assert sr["scheduled_date"] == "2026-11-24"
            assert sr["scheduled_slot"] == s["eta"]
            assert sr["assigned_staff_id"] == SEED["staff_a"], f"{s['id']} staff {sr['assigned_staff_id']}"
            assert sr["route_plan_id"] == d["plan_id"] and sr["route_seq"] == s["seq"] and sr["route_eta"] == s["eta"]
            pops = list(DB.customer_popups.find({"service_request_id": s["id"], "dismissed_at": None}))
            assert len(pops) == 1 and pops[0]["kind"] == "sr_scheduled" and pops[0]["date"] == "2026-11-24"
        # new SRs get a task with sequence
        for sid in SRS[:3]:
            t = DB.tasks.find_one({"service_request_id": sid})
            assert t, f"no task for {sid}"
            seq = next(s["seq"] for s in state["plan"]["stops"] if s["id"] == sid)
            assert t.get("sequence") == seq, f"task seq {t.get('sequence')} != {seq}"
            assert t.get("assigned_staff_id") == SEED["staff_a"]
        h = DB.sr_reschedule_history.find_one({"service_request_id": SRS[3]})
        assert h and h["reason"] == "TEST_ route plan" and h["prev_date"] == "2026-11-23"
        assert DB.sr_reassign_history.find_one({"service_request_id": SRS[3]})
        plan = DB.sr_route_plans.find_one({"id": d["plan_id"]})
        assert plan and plan["staff_id"] == SEED["staff_a"] and len(plan["sr_ids"]) == 4

    def test_customer_popup(self, state):
        r = requests.get(f"{BASE_URL}/api/me/popups", headers={"Authorization": f"Bearer {SEED['cust_token']}"})
        assert r.status_code == 200
        pops = [p for p in r.json()["popups"] if p["kind"] == "sr_scheduled"]
        assert len(pops) == 1 and pops[0]["service_request_id"] == SRS[0]
        assert pops[0]["title"] == "Pickup scheduled" and "24-11-2026" in pops[0]["body"]

    def test_reschedule_all(self, adm, state):
        b = self._body(state, "2026-11-25", "TEST_ moved")
        r = adm.post(f"{BASE_URL}/api/operations/sr-route/schedule", json=b, timeout=60)
        assert r.status_code == 200, r.text
        assert r.json()["ok_count"] == 4 and not r.json()["failed"]
        for sid in SRS[:4]:
            sr = DB.service_requests.find_one({"id": sid})
            assert sr["scheduled_date"] == "2026-11-25" and sr["status"] == "SCHEDULED"
            live = list(DB.customer_popups.find({"service_request_id": sid, "dismissed_at": None}))
            assert len(live) == 1 and live[0]["title"] == "Pickup rescheduled"
            t = DB.tasks.find_one({"service_request_id": sid, "status": {"$in": ["pending", "in_progress"]}})
            if t:
                assert t["date"] == "2026-11-25"
        assert DB.sr_reschedule_history.count_documents({"service_request_id": SRS[0], "reason": "TEST_ moved"}) == 1
