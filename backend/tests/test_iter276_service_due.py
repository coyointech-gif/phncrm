# Iter 276 · Service Due / Delayed list: GET /api/operations/service-due + bulk create-srs
import json
import os
from datetime import date, timedelta

import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
TOK = json.load(open("/tmp/toks276.json"))
VALID_CUST = "8769131f-db26-4a8c-b8e3-564634ef5e17"
NOPKG_CUST = "89b3ec47-abb4-4ba3-9bfc-2e2c29887e00"
BADPKG_CUST = "81e1d715-4def-4387-af4b-2415cce6cfe3"
STAFF = "5fd3b84b-9504-48f7-be68-e2d3c930521e"  # Meera Nair (field_staff)
PRIO = {"EMERGENCY": 0, "URGENT": 1, "HIGH": 2, "NORMAL": 3}
CREATED = []


def H(k):
    return {"Authorization": f"Bearer {TOK[k]}"}


def get(params, who="super"):
    return requests.get(f"{BASE_URL}/api/operations/service-due", params=params, headers=H(who), timeout=90)


# --- list / analysis
class TestServiceDueList:
    def test_due_30(self):
        r = get({"mode": "due", "days": 30})
        assert r.status_code == 200, r.text
        d = r.json()
        assert "rows" in d and "analysis" in d and "rule" in d
        a = d["analysis"]
        assert {b["label"] for b in a["buckets"]} == {"0-30", "31-60", "61-90", "91-180", "180+", "Never"}
        assert sum(b["count"] for b in a["buckets"]) == a["total_customers"]
        for row in d["rows"]:
            assert "_id" not in row
            assert row["days_since_service"] is None or row["days_since_service"] >= 30
            ls = row["last_service"]
            cands = [x for x in (row["last_sr_completed"], row["last_invoice"]) if x]
            assert ls == (max(cands) if cands else None)
        assert len(d["rows"]) <= 300
        assert a["matched"] >= len(d["rows"])

    def test_days_changes_results(self):
        a = get({"mode": "due", "days": 0}).json()["analysis"]["matched"]
        b = get({"mode": "due", "days": 180}).json()["analysis"]["matched"]
        assert a >= b
        print("days0", a, "days180", b)

    def test_open_delayed(self):
        d = get({"mode": "open_delayed", "open_days": 3}).json()
        for row in d["rows"]:
            assert row["open_sr"] and row["open_age"] >= 3
        ages = [r["open_age"] for r in d["rows"]]
        assert ages == sorted(ages, reverse=True)
        d2 = get({"mode": "open_delayed", "open_days": 60}).json()
        assert d2["analysis"]["matched"] <= d["analysis"]["matched"]

    def test_customer_requested_sorted(self):
        d = get({"mode": "customer_requested"}).json()
        ranks = [PRIO.get(r["open_sr"].get("priority") or "NORMAL", 3) for r in d["rows"]]
        assert ranks == sorted(ranks)
        assert all(r["open_sr"]["source"] == "customer_app" for r in d["rows"])
        print("cust_requested", len(d["rows"]), ranks)

    def test_has_open_filters(self):
        y = get({"mode": "due", "days": 0, "has_open": "yes", "limit": 1000}).json()["rows"]
        n = get({"mode": "due", "days": 0, "has_open": "no", "limit": 1000}).json()["rows"]
        assert all(r["open_sr"] for r in y)
        assert all(not r["open_sr"] for r in n)

    def test_staff_district_package_filter(self):
        rows = get({"mode": "due", "days": 0, "limit": 1000}).json()["rows"]
        for key, field in (("staff_id", "responsible_field_staff_id"), ("district_id", "district_id"),
                           ("package_id", "package_id"), ("zone_id", "zone_id"), ("lsgd_id", "lsgd_id")):
            r0 = next((r for r in rows if r.get(field)), None)
            if not r0:
                print("no row with", field)
                continue
            out = get({"mode": "due", "days": 0, key: r0[field], "limit": 1000}).json()["rows"]
            assert out and all(x[field] == r0[field] for x in out), key
            print(key, len(out))

    def test_invalid_mode_422(self):
        assert get({"mode": "bogus"}).status_code == 422

    def test_office_can_view(self):
        r = get({"mode": "due", "days": 30}, "office")
        assert r.status_code == 200

    def test_unauth_401(self):
        r = requests.get(f"{BASE_URL}/api/operations/service-due", timeout=30)
        assert r.status_code in (401, 403)


# --- bulk create
class TestBulkCreate:
    def test_office_forbidden(self):
        r = requests.post(f"{BASE_URL}/api/operations/service-due/create-srs", headers=H("office"),
                          json={"customer_ids": [NOPKG_CUST], "date": date.today().isoformat()}, timeout=30)
        assert r.status_code == 403

    def test_bad_date_422(self):
        r = requests.post(f"{BASE_URL}/api/operations/service-due/create-srs", headers=H("super"),
                          json={"customer_ids": [NOPKG_CUST], "date": "31-12-2026"}, timeout=30)
        assert r.status_code == 422

    def test_empty_ids_422(self):
        r = requests.post(f"{BASE_URL}/api/operations/service-due/create-srs", headers=H("super"),
                          json={"customer_ids": [], "date": date.today().isoformat()}, timeout=30)
        assert r.status_code == 422

    def test_bulk_create_mixed(self):
        d = (date.today() + timedelta(days=2)).isoformat()
        r = requests.post(f"{BASE_URL}/api/operations/service-due/create-srs", headers=H("super"), timeout=120,
                          json={"customer_ids": [VALID_CUST, NOPKG_CUST, BADPKG_CUST, "nope-xyz"], "staff_id": STAFF,
                                "date": d, "priority": "HIGH", "note": "TEST_iter276"})
        assert r.status_code == 200, r.text
        body = r.json()
        print(json.dumps(body, indent=1))
        CREATED.extend(c["sr_id"] for c in body["created"])
        assert [c["customer_id"] for c in body["created"]] == [VALID_CUST]
        errs = {f["customer_id"]: f["error"] for f in body["failed"]}
        assert errs[NOPKG_CUST] == "No package on customer"
        assert errs["nope-xyz"] == "Customer not found or inactive"
        assert BADPKG_CUST in errs
        sr = requests.get(f"{BASE_URL}/api/service-requests/{CREATED[0]}", headers=H("super"), timeout=30).json()
        print({k: sr.get(k) for k in ("status", "assigned_staff_id", "scheduled_date", "priority", "source", "request_no")})
        assert sr["status"] == "SCHEDULED"
        assert sr["assigned_staff_id"] == STAFF
        assert str(sr["scheduled_date"])[:10] == d
        assert sr["priority"] == "HIGH"
        assert sr["source"] == "service_due"
        # cache cleared -> row now shows open SR
        rows = get({"mode": "due", "days": 0, "has_open": "yes", "limit": 1000}).json()["rows"]
        row = next((x for x in rows if x["id"] == VALID_CUST), None)
        assert row is not None and row["last_sr_created"] == date.today().isoformat()
