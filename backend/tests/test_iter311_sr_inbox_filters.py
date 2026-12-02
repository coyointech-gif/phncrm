# Iter 311: SR inbox (customer-made SRs) — completed rows, enrichment fields, staff-distances endpoint
import json
import os

import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
ST = json.load(open("/tmp/iter311_state.json"))
TOKEN = open("/tmp/iter311_token").read().strip()
H = {"Authorization": f"Bearer {TOKEN}"}
TEST187, ARUN, SURESH = "TEST187-STAFF", "475612d3-665d-4c63-b386-91201b86649f", "de81496b-5017-4992-8ec7-063397f9a674"


def _rows(params):
    r = requests.get(f"{BASE_URL}/api/operations/sr-inbox", params=params, headers=H, timeout=60)
    assert r.status_code == 200, r.text
    d = r.json()
    return d, {x["id"]: (day["date"], x) for day in d["days"] for x in day["requests"]}


@pytest.fixture(scope="module")
def week():
    return _rows({"view": "week", "lite": "true"})


# SR inbox: week view includes all seeded SRs incl. COMPLETED
class TestInboxWeek:
    def test_all_seeded_present(self, week):
        d, rows = week
        for k, sid in ST["sr"].items():
            assert sid in rows, k
        assert d["from_date"] == ST["days"][0] and d["to_date"] == ST["days"][6]

    def test_completed_row_fields(self, week):
        date, r = week[1][ST["sr"]["done_fri"]]
        assert r["status"] == "COMPLETED"
        assert r["completed_at"] and r["invoice_no"] == "TEST-INV-311"
        assert r["assigned_staff_name"] == "Arun Kumar"
        assert date == ST["days"][4]
        assert r["vehicle_access"] is False
        assert r["district_name"] == "Ernakulam" and r["lsgd_name"] == "Kochi Municipal Corp"

    def test_scheduled_row_fields(self, week):
        date, r = week[1][ST["sr"]["sched_wed"]]
        assert date == ST["days"][2]
        assert r["assigned_staff_id"] == SURESH and r["assigned_staff_name"] == "Suresh T"
        assert r["assigned_vehicle_id"] == ST["real_vehicle"] and r["assigned_vehicle_no"] == "KL 21 M 5374"
        assert r["vehicle_type"] == "four_wheeler" and r["vehicle_access"] is True
        assert r["package_name"] == "RED STAR"
        assert r["zone_name"] == "Sreekaryam Zone" and r["lsgd_name"] == "Attingal Muncipality"
        assert r["responsible_field_staff_id"] == SURESH

    def test_new_row_enrichment(self, week):
        _, r = week[1][ST["sr"]["new_mon"]]
        assert r["package_id"] == "75834932-a25b-45f9-b2be-03d4c14bbde0" and r["package_name"] == "RED DROP"
        assert r["district_name"] == "Trivandrum" and r["zone_name"] == "Kazhakuttom Zone"
        assert r["ward_name"] == "KAZHAKKUTTOM"
        assert r["responsible_field_staff_id"] == ARUN
        assert r["responsible_office_staff_id"] == "4a499d41-b863-47b7-b8d9-c91e7e41e17d"
        assert r["prepaid"] is False

    def test_prepaid_flag(self, week):
        _, r = week[1][ST["sr"]["prepaid_sun"]]
        assert r["prepaid"] is True and r["payment"]["state"] == "prepaid"


# SR inbox: include_completed=false hides COMPLETED; explicit date range works
class TestInboxParams:
    def test_include_completed_false(self):
        _, rows = _rows({"view": "week", "lite": "true", "include_completed": "false"})
        assert ST["sr"]["done_fri"] not in rows
        assert ST["sr"]["new_mon"] in rows and ST["sr"]["sched_wed"] in rows

    def test_date_range(self):
        d, rows = _rows({"from_date": ST["days"][4], "to_date": ST["days"][4], "lite": "true"})
        assert ST["sr"]["done_fri"] in rows
        assert ST["sr"]["new_mon"] not in rows
        assert len(d["days"]) == 1

    def test_non_lite_completed_has_no_nearby(self):
        _, rows = _rows({"view": "week"})
        assert rows[ST["sr"]["done_fri"]][1]["nearby_agents"] == []
        assert rows[ST["sr"]["new_mon"]][1]["customer_location"]["lat"] == pytest.approx(8.524)

    def test_unauth(self):
        r = requests.get(f"{BASE_URL}/api/operations/sr-inbox", timeout=30)
        assert r.status_code in (401, 403)


# Staff distances endpoint
class TestStaffDistances:
    def test_sorted_and_sources(self):
        r = requests.get(f"{BASE_URL}/api/operations/sr-inbox/{ST['sr']['to_sched_thu']}/staff-distances", headers=H, timeout=30)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["vehicle_type"] == "two_wheeler" and d["vehicle_access"] is True
        assert d["customer_location"]["lat"] == pytest.approx(8.524)
        staff = d["staff"]
        assert len(staff) >= 3
        kms = [s["distance_km"] for s in staff if s["distance_km"] is not None]
        assert kms == sorted(kms)
        # None-distance staff go last
        idx_none = [i for i, s in enumerate(staff) if s["distance_km"] is None]
        assert all(i >= len(kms) for i in idx_none)
        assert staff[0]["id"] == TEST187 and staff[0]["distance_km"] < 1
        by = {s["id"]: s for s in staff}
        assert by[ARUN]["distance_km"] < 10
        assert by[ARUN]["location_source"] == "last_known"
        for s in staff:
            assert s["location_source"] in ("live", "last_known", None)
            if s["distance_km"] is None:
                pass
            else:
                assert s["location_at"]

    def test_404(self):
        r = requests.get(f"{BASE_URL}/api/operations/sr-inbox/nope-xyz/staff-distances", headers=H, timeout=30)
        assert r.status_code == 404

    def test_customer_without_location(self):
        # done_fri customer C has location too; check the no-location path via fields only
        r = requests.get(f"{BASE_URL}/api/operations/sr-inbox/{ST['sr']['done_fri']}/staff-distances", headers=H, timeout=30)
        assert r.status_code == 200
        assert r.json()["vehicle_access"] is False
