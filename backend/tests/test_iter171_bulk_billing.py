"""Iter 171 — retest of the iter-170 HIGH fixes.

Modules under test (staff_app_routes.py):
  1. POST /staff-app/tasks/{id}/collect-bulk  → waste_type_id fallback + weight
  2. GET  /staff-app/tasks/{id}/collection-context → collected_bags hydration
  3. POST /staff-app/tasks/{id}/draft-invoice → idempotent re-send of an
     already-bulk-collected bag (used to 400 "already collected")
  4. GET  /staff-app/nearby → customer coords prefer registered lat/lng
  5. Regressions: single-bag /collect, /customer-bags authz, nearby shape,
     auto-idle disabled.
"""
import os
from datetime import date, datetime, timedelta, timezone

import pytest
import requests
from dotenv import dotenv_values
from pymongo import MongoClient

frontend_env = dotenv_values("/app/frontend/.env")
backend_env = dotenv_values("/app/backend/.env")
BASE_URL = (os.environ.get("REACT_APP_BACKEND_URL")
            or frontend_env.get("REACT_APP_BACKEND_URL")).rstrip("/")
API = f"{BASE_URL}/api"

SAM_ID = "7a11c9d5-8baa-455b-86d5-d510cfe21ee8"
SAM_PHONE = "9447739059"
TENANT = "tenant_rescigo_default"
PFX = "TEST_ITER171_"
TODAY = date.today().isoformat()
# customer manju nath — registered lat/lng == sam's GPS, last_location is stale/far
NEAR_CUST_ID = "8769131f-db26-4a8c-b8e3-564634ef5e17"
SAM_LAT, SAM_LNG = 8.4668, 77.0022


def now_iso():
    return datetime.now(timezone.utc).isoformat()


@pytest.fixture(scope="session")
def mongo():
    return MongoClient(backend_env["MONGO_URL"])[backend_env["DB_NAME"]]


@pytest.fixture(scope="session")
def staff_client():
    s = requests.Session()
    r = requests.post(f"{API}/public/staff/login/otp", json={"phone": SAM_PHONE}, timeout=30)
    if r.status_code != 200:
        pytest.fail(f"staff otp request failed {r.status_code}: {r.text[:300]}")
    otp = r.json().get("dev_otp")
    v = requests.post(f"{API}/public/staff/login/verify",
                      json={"phone": SAM_PHONE, "otp": otp}, timeout=30)
    if v.status_code != 200:
        pytest.fail(f"staff otp verify failed {v.status_code}: {v.text[:300]}")
    body = v.json()
    assert body["staff"]["id"] == SAM_ID
    s.headers.update({"Authorization": f"Bearer {body['token']}",
                      "Content-Type": "application/json"})
    return s


@pytest.fixture(scope="session", autouse=True)
def on_duty(staff_client, mongo):
    sess = mongo.staff_duty_sessions.find_one({"staff_id": SAM_ID, "end_time": None})
    if not sess:
        r = staff_client.post(f"{API}/staff-app/start-duty",
                              json={"latitude": SAM_LAT, "longitude": SAM_LNG}, timeout=30)
        assert r.status_code in (200, 201, 400), r.text[:300]
    staff_client.post(f"{API}/workforce/duty/resume", timeout=30)
    yield
    staff_client.post(f"{API}/workforce/duty/resume", timeout=30)


@pytest.fixture(scope="session")
def pkg_category(mongo):
    """First waste category on the near customer's package (bags use it)."""
    cust = mongo.customers.find_one({"id": NEAR_CUST_ID}, {"_id": 0, "package_id": 1})
    pkg = mongo.packages.find_one({"id": cust.get("package_id")}, {"_id": 0})
    cats = [i.get("category") for i in (pkg or {}).get("items") or []
            if i.get("kind") == "waste" and i.get("category")]
    return cats[0] if cats else "yellow"


def _mk_task(mongo, suffix, status="in_progress"):
    tid = PFX + suffix
    mongo.tasks.delete_many({"id": tid})
    mongo.tasks.insert_one({
        "id": tid, "tenant_id": TENANT, "customer_id": NEAR_CUST_ID,
        "customer_name": "manju nath s ", "date": TODAY, "status": status,
        "assigned_staff_id": SAM_ID, "latitude": SAM_LAT, "longitude": SAM_LNG,
        "priority": "NORMAL", "start_time": now_iso(), "created_at": now_iso(),
        "source": PFX,
    })
    return tid


def _mk_bag(mongo, code, category):
    mongo.qr_bags.delete_many({"qr_code": code})
    mongo.qr_bags.insert_one({
        "id": code + "_id", "tenant_id": TENANT, "qr_code": code, "seq": 1,
        "customer_id": NEAR_CUST_ID, "status": "delivered",
        "waste_category": category, "color": "yellow",
        "delivered_at": now_iso(), "chain_of_custody": [],
    })


@pytest.fixture(scope="session", autouse=True)
def cleanup(mongo):
    yield
    mongo.tasks.delete_many({"source": PFX})
    mongo.qr_bags.delete_many({"qr_code": {"$regex": f"^{PFX}"}})
    mongo.invoices.delete_many({"task_id": {"$regex": f"^{PFX}"}})
    mongo.qr_chain_of_custody.delete_many({"qr_code": {"$regex": f"^{PFX}"}})


# ── 1+2+3 · bulk collect → context → idempotent draft invoice ──
class TestBulkCollectBills:
    def test_bulk_collect_sets_weight_and_waste_type(self, staff_client, mongo,
                                                    pkg_category):
        tid = _mk_task(mongo, "task_bill")
        code = PFX + "QRB0"
        _mk_bag(mongo, code, pkg_category)
        r = staff_client.post(f"{API}/staff-app/tasks/{tid}/collect-bulk",
                              json={"items": [{"qr_code": code, "weight_kg": 2.5}],
                                    "latitude": SAM_LAT, "longitude": SAM_LNG},
                              timeout=60)
        assert r.status_code == 200, r.text[:400]
        d = r.json()
        assert d["collected_count"] == 1, d
        assert d["total_weight_kg"] == pytest.approx(2.5)
        bag = mongo.qr_bags.find_one({"qr_code": code}, {"_id": 0})
        assert bag["status"] == "collected"
        assert bag["collected_weight_kg"] == pytest.approx(2.5)
        assert bag["weight_kg"] == pytest.approx(2.5)
        assert bag.get("waste_type_id"), (
            "waste_type_id NOT populated — package.included_types fallback "
            f"failed (bag={ {k: bag.get(k) for k in ('waste_category','waste_type_id','waste_name','co2_kg')} })")

    def test_collection_context_hydrates_collected_bag(self, staff_client, mongo,
                                                       pkg_category):
        tid = PFX + "task_bill"
        code = PFX + "QRB0"
        r = staff_client.get(f"{API}/staff-app/tasks/{tid}/collection-context", timeout=30)
        assert r.status_code == 200, r.text[:400]
        d = r.json()
        row = next((b for b in d["collected_bags"] if b["qr_code"] == code), None)
        assert row, d["collected_bags"]
        assert float(row.get("collected_weight_kg") or 0) == pytest.approx(2.5)
        assert row.get("waste_type_id"), f"waste_type_id missing in context row: {row}"

    def test_draft_invoice_idempotent_for_bulk_collected_bag(self, staff_client, mongo):
        tid = PFX + "task_bill"
        code = PFX + "QRB0"
        ctx = staff_client.get(f"{API}/staff-app/tasks/{tid}/collection-context",
                               timeout=30).json()
        bag = mongo.qr_bags.find_one({"qr_code": code}, {"_id": 0})
        wt_id = bag.get("waste_type_id") or (
            ctx["included_types"][0]["waste_type_id"] if ctx.get("included_types") else None)
        assert wt_id, "no waste type available to bill"
        pkg_id = (ctx.get("package") or {}).get("id")
        assert pkg_id, "customer has no package"
        payload = {
            "bag_type": "qr",
            "primary": {"package_id": pkg_id,
                        "waste_lines": [{"waste_type_id": wt_id, "quantity_kg": 2.5,
                                          "qr_code": code}]},
            "cross_sells": [], "extra_charge_ids": [],
            "distance_km": 0, "latitude": SAM_LAT, "longitude": SAM_LNG,
        }
        r = staff_client.post(f"{API}/staff-app/tasks/{tid}/draft-invoice",
                              json=payload, timeout=90)
        assert r.status_code == 200, f"{r.status_code}: {r.text[:500]}"
        d = r.json()
        inv_id = d.get("invoice_id") or (d.get("invoice") or {}).get("id")
        inv = mongo.invoices.find_one({"task_id": tid}, {"_id": 0})
        assert inv, f"invoice not persisted: {d}"
        assert code in (inv.get("field_bag_codes") or []), inv.get("field_bag_codes")
        # the bag's 2.5 kg must appear somewhere in the billed items
        qtys = " ".join(str(i.get("qty")) for i in inv.get("items") or [])
        assert "2.5" in qtys, f"2.5 kg not in invoice items: {inv.get('items')}"
        assert float(inv["total"]) >= 0
        # bag still collected + weight preserved
        bag2 = mongo.qr_bags.find_one({"qr_code": code}, {"_id": 0})
        assert bag2["status"] == "collected"
        assert bag2["collected_weight_kg"] == pytest.approx(2.5)
        # task completed
        task = mongo.tasks.find_one({"id": tid}, {"_id": 0})
        assert task["status"] == "completed", task["status"]
        assert inv_id or inv["id"]

    def test_draft_invoice_rejects_bag_collected_on_other_task(self, staff_client, mongo,
                                                              pkg_category):
        """Regression guard: cross-task already-collected bag must still 400."""
        other_tid = _mk_task(mongo, "task_other")
        tid = _mk_task(mongo, "task_reject")
        code = PFX + "QRB1"
        _mk_bag(mongo, code, pkg_category)
        mongo.qr_bags.update_one({"qr_code": code},
                                 {"$set": {"status": "collected", "task_id": other_tid,
                                            "collected_weight_kg": 1.0}})
        ctx = staff_client.get(f"{API}/staff-app/tasks/{tid}/collection-context",
                               timeout=30).json()
        wt_id = (ctx.get("included_types") or [{}])[0].get("waste_type_id")
        pkg_id = (ctx.get("package") or {}).get("id")
        if not wt_id or not pkg_id:
            pytest.skip("no waste type / package to build payload")
        r = staff_client.post(f"{API}/staff-app/tasks/{tid}/draft-invoice",
                              json={"bag_type": "qr",
                                    "primary": {"package_id": pkg_id,
                                                "waste_lines": [{"waste_type_id": wt_id,
                                                                  "quantity_kg": 1.0,
                                                                  "qr_code": code}]},
                                    "latitude": SAM_LAT, "longitude": SAM_LNG},
                              timeout=60)
        assert r.status_code == 400, f"{r.status_code}: {r.text[:300]}"
        assert "already" in r.text.lower(), r.text[:200]


# ── 4 · /nearby customer coordinate priority ──
class TestNearbyCustomerCoords:
    def test_registered_coords_preferred(self, staff_client, mongo):
        cust = mongo.customers.find_one({"id": NEAR_CUST_ID},
                                        {"_id": 0, "latitude": 1, "longitude": 1,
                                         "last_location": 1})
        assert cust.get("latitude") and cust.get("last_location"), (
            "fixture customer must have both registered coords and a stale last_location")
        r = staff_client.get(f"{API}/staff-app/nearby",
                             params={"lat": SAM_LAT, "lng": SAM_LNG, "radius_km": 5},
                             timeout=60)
        assert r.status_code == 200, r.text[:400]
        d = r.json()
        row = next((c for c in d["customers"] if c["id"] == NEAR_CUST_ID), None)
        assert row, (f"customer with registered coords at the staff GPS missing at "
                     f"radius 5: {d['customers']}")
        assert round(row["lat"], 4) == round(cust["latitude"], 4), row
        assert round(row["lng"], 4) == round(cust["longitude"], 4), row
        assert row["km"] < 0.5, row

    def test_falls_back_to_last_location(self, staff_client, mongo):
        """Customer without registered lat/lng must still surface via last_location."""
        cid = PFX + "cust_ll"
        mongo.customers.delete_many({"id": cid})
        mongo.customers.insert_one({
            "id": cid, "tenant_id": TENANT, "name": PFX + "LastLoc",
            "phone": "9000090000", "responsible_field_staff_id": SAM_ID,
            "status": "approved", "created_at": now_iso(),
            "last_location": {"lat": SAM_LAT + 0.001, "lng": SAM_LNG + 0.001,
                               "ts": now_iso()},
        })
        try:
            r = staff_client.get(f"{API}/staff-app/nearby",
                                 params={"lat": SAM_LAT, "lng": SAM_LNG, "radius_km": 5},
                                 timeout=60)
            assert r.status_code == 200, r.text[:300]
            ids = [c["id"] for c in r.json()["customers"]]
            assert cid in ids, "last_location fallback broken"
        finally:
            mongo.customers.delete_many({"id": cid})

    def test_nearby_shape_unchanged(self, staff_client):
        r = staff_client.get(f"{API}/staff-app/nearby",
                             params={"lat": SAM_LAT, "lng": SAM_LNG, "radius_km": 10},
                             timeout=60)
        assert r.status_code == 200, r.text[:300]
        d = r.json()
        for k in ("field_staff", "drop_locations", "godowns", "customers"):
            assert isinstance(d.get(k), list), f"missing array {k}"
            for item in d[k]:
                assert {"lat", "lng", "km"} <= set(item), (k, item)
                assert item["km"] <= 10.001, (k, item)


# ── 5 · regressions ──
class TestRegressions:
    def test_single_collect_still_works(self, staff_client, mongo, pkg_category):
        tid = _mk_task(mongo, "task_single")
        code = PFX + "QRS0"
        _mk_bag(mongo, code, pkg_category)
        r = staff_client.post(f"{API}/staff-app/tasks/{tid}/collect",
                              json={"qr_code": code, "weight_kg": 1.75,
                                    "latitude": SAM_LAT, "longitude": SAM_LNG},
                              timeout=60)
        assert r.status_code == 200, f"{r.status_code}: {r.text[:400]}"
        bag = mongo.qr_bags.find_one({"qr_code": code}, {"_id": 0})
        assert bag["status"] == "collected"
        assert float(bag.get("collected_weight_kg") or bag.get("weight_kg")) == pytest.approx(1.75)

    def test_single_collect_requires_weight(self, staff_client, mongo, pkg_category):
        tid = PFX + "task_single"
        code = PFX + "QRS1"
        _mk_bag(mongo, code, pkg_category)
        r = staff_client.post(f"{API}/staff-app/tasks/{tid}/collect",
                              json={"qr_code": code, "latitude": SAM_LAT,
                                    "longitude": SAM_LNG}, timeout=30)
        assert r.status_code in (400, 422), f"{r.status_code}: {r.text[:200]}"

    def test_customer_bags_foreign_task(self, staff_client, mongo):
        other = mongo.field_staff.find_one({"tenant_id": TENANT, "id": {"$ne": SAM_ID}},
                                           {"_id": 0, "id": 1})
        assert other
        fid = PFX + "foreign"
        mongo.tasks.delete_many({"id": fid})
        mongo.tasks.insert_one({"id": fid, "tenant_id": TENANT,
                                 "customer_id": NEAR_CUST_ID, "date": TODAY,
                                 "status": "pending",
                                 "assigned_staff_id": other["id"],
                                 "created_at": now_iso(), "source": PFX})
        r = staff_client.get(f"{API}/staff-app/tasks/{fid}/customer-bags", timeout=30)
        assert r.status_code == 404, f"{r.status_code}: {r.text[:200]}"

    def test_auto_idle_disabled(self, staff_client, mongo):
        sess = mongo.staff_duty_sessions.find_one({"staff_id": SAM_ID, "end_time": None})
        assert sess, "no open duty session"
        old = sess.get("last_activity_ts")
        stale = (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat()
        mongo.staff_duty_sessions.update_one({"id": sess["id"]},
                                             {"$set": {"last_activity_ts": stale}})
        try:
            r = staff_client.get(f"{API}/staff-app/me", timeout=30)
            assert r.status_code == 200, r.text[:300]
            body = r.json()
            assert body.get("on_duty") is True, body.get("on_duty")
            after = mongo.staff_duty_sessions.find_one({"id": sess["id"]}, {"_id": 0})
            assert after["end_time"] is None
        finally:
            mongo.staff_duty_sessions.update_one(
                {"id": sess["id"]}, {"$set": {"last_activity_ts": old or now_iso()}})
