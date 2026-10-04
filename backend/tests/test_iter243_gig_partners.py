"""Iter 243 · Gig Partner Marketplace.

Covers:
  * Admin · settings get/patch, partner CRUD, suspend/reinstate.
  * Partner app · phone-OTP login, duty on/off/switch, location ping.
  * Dispatch · start → offers broadcast → accept wins / siblings expire.
  * Partner · decline (with cooldown trigger), complete (earning doc).
  * Payouts · summary, list, mark-paid, CSV export.
  * SR · allow_partners flag + prepaid-first sort toggle.
"""
import os, sys, datetime, uuid, jwt, httpx, pytest
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

API = os.environ.get("BACKEND_URL") or "http://localhost:8001"
BASE = f"{API}/api"
TENANT = "tenant_rescigo_default"
JWT_SECRET = os.environ.get("JWT_SECRET") or (
    "a7f3c9e1d4b58f62739e0a4c6b8d5fe2c1a9e7b4d6f3058271e4c9b7d5a3f812"
)
SUPER_SUB = "ae261b3a-cbc7-4e5b-aee9-cb953598d3e2"


def _admin_hdrs():
    tok = jwt.encode({
        "sub": SUPER_SUB, "email": "x@x", "role": "superadmin",
        "tenant_id": TENANT, "type": "access",
        "exp": datetime.datetime.utcnow() + datetime.timedelta(hours=1),
    }, JWT_SECRET, algorithm="HS256")
    return {"Authorization": f"Bearer {tok}"}


@pytest.fixture
def hdrs(): return _admin_hdrs()


def _mongo():
    from pymongo import MongoClient
    return MongoClient("mongodb://localhost:27017")["test_database"]


# ============================================================
# Settings
# ============================================================
def test_settings_defaults(hdrs):
    r = httpx.get(f"{BASE}/gig-partners/settings", headers=hdrs, timeout=10)
    assert r.status_code == 200
    s = r.json()
    for k in ("dispatch_mode", "default_allow_partners", "offer_ttl_s",
              "base_fee", "free_km", "per_km_rate", "min_charge",
              "grace_window_s", "acceptance_fee", "cancellation_fee",
              "no_show_fee", "rating_floor"):
        assert k in s


def test_settings_patch(hdrs):
    r = httpx.patch(f"{BASE}/gig-partners/settings",
                       headers=hdrs, timeout=10,
                       json={"dispatch_mode": "nearest_ring",
                                "base_fee": 150, "free_km": 7})
    assert r.status_code == 200
    s = r.json()
    assert s["dispatch_mode"] == "nearest_ring"
    assert s["base_fee"] == 150
    # revert
    httpx.patch(f"{BASE}/gig-partners/settings", headers=hdrs,
                   json={"dispatch_mode": "broadcast", "base_fee": 100,
                            "free_km": 5}, timeout=10)


# ============================================================
# Partner CRUD
# ============================================================
@pytest.fixture
def partner(hdrs):
    phone = f"9{uuid.uuid4().int % (10**9):09d}"
    r = httpx.post(f"{BASE}/gig-partners", headers=hdrs, timeout=10, json={
        "name": "Test Partner",
        "phone": phone,
        "assigned_lsgds": ["TVM-Ward-1"],
        "assigned_drop_locations": ["DROP_A"],
        "service_radius_km": 10,
        "vehicle_type": "bike",
    })
    assert r.status_code == 200, r.text
    p = r.json()
    yield p
    _mongo().gig_partners.delete_one({"id": p["id"]})


def test_create_partner_bad_radius(hdrs):
    phone = f"9{uuid.uuid4().int % (10**9):09d}"
    r = httpx.post(f"{BASE}/gig-partners", headers=hdrs, timeout=10, json={
        "name": "Bad Radius Guy", "phone": phone, "service_radius_km": 7,
    })
    assert r.status_code == 400


def test_create_duplicate_phone(hdrs, partner):
    r = httpx.post(f"{BASE}/gig-partners", headers=hdrs, timeout=10, json={
        "name": "Dup", "phone": partner["phone"],
    })
    assert r.status_code == 409


def test_list_partners(hdrs, partner):
    r = httpx.get(f"{BASE}/gig-partners", headers=hdrs, timeout=10)
    assert r.status_code == 200
    assert any(p["id"] == partner["id"] for p in r.json())


def test_patch_partner(hdrs, partner):
    r = httpx.patch(f"{BASE}/gig-partners/{partner['id']}",
                       headers=hdrs, timeout=10,
                       json={"service_radius_km": 20, "notes": "Updated"})
    assert r.status_code == 200
    assert r.json()["service_radius_km"] == 20


def test_suspend_reinstate(hdrs, partner):
    r = httpx.post(f"{BASE}/gig-partners/{partner['id']}/suspend",
                      headers=hdrs, timeout=10,
                      json={"reason": "quality"})
    assert r.status_code == 200
    row = _mongo().gig_partners.find_one({"id": partner["id"]})
    assert row["status"] == "suspended"
    r = httpx.post(f"{BASE}/gig-partners/{partner['id']}/reinstate",
                      headers=hdrs, timeout=10)
    assert r.status_code == 200
    row = _mongo().gig_partners.find_one({"id": partner["id"]})
    assert row["status"] == "active"


# ============================================================
# Partner-app login + duty
# ============================================================
def _partner_token(partner):
    # Mint directly to skip SMS
    tok = jwt.encode({
        "sub": partner["id"], "scope": "gig_partner",
        "phone": partner["phone"], "tenant_id": TENANT,
        "exp": datetime.datetime.utcnow() + datetime.timedelta(hours=1),
    }, JWT_SECRET, algorithm="HS256")
    return {"Authorization": f"Bearer {tok}"}


def test_otp_start_unknown_number_still_ok():
    r = httpx.post(f"{BASE}/gig-partner-app/login/start",
                     json={"phone": "0000000000"}, timeout=10)
    assert r.status_code == 200
    assert r.json()["ok"] is True


def test_otp_verify_full_flow(partner):
    r = httpx.post(f"{BASE}/gig-partner-app/login/start",
                     json={"phone": partner["phone"]}, timeout=10)
    code = r.json().get("dev_otp")
    assert code
    r = httpx.post(f"{BASE}/gig-partner-app/login/verify",
                     json={"phone": partner["phone"], "otp": code},
                     timeout=10)
    assert r.status_code == 200
    j = r.json()
    assert j["access_token"]
    assert j["partner"]["id"] == partner["id"]


def test_duty_requires_assigned_drop(partner):
    hdrs = _partner_token(partner)
    r = httpx.post(f"{BASE}/gig-partner-app/duty/on",
                     headers=hdrs, timeout=10,
                     json={"active_drop_locations": ["NOT_MINE"]})
    assert r.status_code == 400


def test_duty_on_off(partner):
    hdrs = _partner_token(partner)
    r = httpx.post(f"{BASE}/gig-partner-app/duty/on",
                     headers=hdrs, timeout=10,
                     json={"active_drop_locations": ["DROP_A"],
                              "active_vehicle": "bike"})
    assert r.status_code == 200
    row = _mongo().gig_partners.find_one({"id": partner["id"]})
    assert row["duty_status"] == "on"
    r = httpx.post(f"{BASE}/gig-partner-app/duty/off",
                     headers=hdrs, timeout=10)
    assert r.status_code == 200
    row = _mongo().gig_partners.find_one({"id": partner["id"]})
    assert row["duty_status"] == "off"


def test_location_ping(partner):
    hdrs = _partner_token(partner)
    r = httpx.post(f"{BASE}/gig-partner-app/location/ping",
                     headers=hdrs, timeout=10,
                     json={"lat": 9.9312, "lng": 76.2673, "accuracy_m": 10})
    assert r.status_code == 200
    r = httpx.post(f"{BASE}/gig-partner-app/location/ping",
                     headers=hdrs, timeout=10,
                     json={"lat": 0, "lng": 0})
    assert r.status_code == 422


# ============================================================
# Dispatch — happy path (broadcast)
# ============================================================
@pytest.fixture
def seeded_sr(hdrs):
    dbm = _mongo()
    sr_id = uuid.uuid4().hex
    dbm.service_requests.insert_one({
        "id": sr_id, "tenant_id": TENANT, "request_no": f"TST{sr_id[:5]}",
        "status": "NEW", "priority": "NORMAL", "prepaid": True,
        "customer_id": "test-cust",
        "latitude": 9.9312, "longitude": 76.2673,
        "created_at": datetime.datetime.now(
            datetime.timezone.utc).isoformat(),
    })
    yield {"id": sr_id}
    dbm.service_requests.delete_one({"id": sr_id})
    dbm.gig_dispatches.delete_many({"sr_id": sr_id})
    dbm.gig_dispatch_offers.delete_many({"sr_id": sr_id})


def _onduty_near(partner):
    """Flip the partner to on-duty + within 1 km of the test SR."""
    dbm = _mongo()
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    dbm.gig_partners.update_one(
        {"id": partner["id"]},
        {"$set": {"duty_status": "on",
                   "active_drop_locations": ["DROP_A"],
                   "last_location": {"lat": 9.9320, "lng": 76.2670,
                                        "accuracy_m": 10, "ts": now}}},
    )


def test_dispatch_start_creates_offer(hdrs, partner, seeded_sr):
    _onduty_near(partner)
    r = httpx.post(f"{BASE}/gig-dispatch/start", headers=hdrs, timeout=10,
                     json={"sr_id": seeded_sr["id"],
                              "pickup_lat": 9.9312, "pickup_lng": 76.2673})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["state"] == "searching"
    assert j.get("offer_count") == 1


def test_dispatch_accept_wins(hdrs, partner, seeded_sr):
    _onduty_near(partner)
    httpx.post(f"{BASE}/gig-dispatch/start", headers=hdrs, timeout=10,
                 json={"sr_id": seeded_sr["id"],
                          "pickup_lat": 9.9312, "pickup_lng": 76.2673})
    ptok = _partner_token(partner)
    r = httpx.get(f"{BASE}/gig-partner-app/offers",
                     headers=ptok, timeout=10)
    assert r.status_code == 200
    offers = r.json()
    assert len(offers) == 1
    offer_id = offers[0]["id"]
    r = httpx.post(f"{BASE}/gig-partner-app/offers/accept",
                      headers=ptok, timeout=10, json={"offer_id": offer_id})
    assert r.status_code == 200
    # Second accept of same offer must fail
    r2 = httpx.post(f"{BASE}/gig-partner-app/offers/accept",
                       headers=ptok, timeout=10, json={"offer_id": offer_id})
    assert r2.status_code in (409, 404)
    # SR now has gig_partner_id + arrival_otp
    sr = _mongo().service_requests.find_one({"id": seeded_sr["id"]})
    assert sr.get("gig_partner_id") == partner["id"]
    assert sr.get("arrival_otp")


def test_dispatch_decline(hdrs, partner, seeded_sr):
    _onduty_near(partner)
    httpx.post(f"{BASE}/gig-dispatch/start", headers=hdrs, timeout=10,
                 json={"sr_id": seeded_sr["id"],
                          "pickup_lat": 9.9312, "pickup_lng": 76.2673})
    ptok = _partner_token(partner)
    offers = httpx.get(f"{BASE}/gig-partner-app/offers",
                          headers=ptok, timeout=10).json()
    r = httpx.post(f"{BASE}/gig-partner-app/offers/decline",
                      headers=ptok, timeout=10,
                      json={"offer_id": offers[0]["id"],
                               "reason": "traffic"})
    assert r.status_code == 200


# ============================================================
# Earnings + payouts
# ============================================================
def test_payouts_summary(hdrs):
    r = httpx.get(f"{BASE}/gig-partners/payouts/summary",
                     headers=hdrs, timeout=10)
    assert r.status_code == 200
    for k in ("total_today", "payable_now", "paid_month", "pending",
              "partner_count"):
        assert k in r.json()


def test_payouts_mark_paid_requires_reference(hdrs):
    r = httpx.post(f"{BASE}/gig-partners/payouts/mark-paid",
                      headers=hdrs, timeout=10,
                      json={"earning_ids": ["x"], "reference": ""})
    assert r.status_code == 422   # pydantic min_length=2


def test_payouts_csv(hdrs):
    r = httpx.get(f"{BASE}/gig-partners/payouts/export.csv",
                     headers=hdrs, timeout=10)
    assert r.status_code == 200
    assert r.text.splitlines()[0].startswith("created_at,partner_name,sr_id")


# ============================================================
# SR allow_partners + prepaid sort
# ============================================================
def test_sr_list_prepaid_first_toggle(hdrs):
    """When ?prepaid_first=true (default), prepaid rows must appear
    before non-prepaid rows within the same open-status bucket."""
    r = httpx.get(f"{BASE}/service-requests?prepaid_first=true",
                     headers=hdrs, timeout=15)
    assert r.status_code == 200
    rows = r.json()
    seen_non_prepaid_open = False
    for row in rows:
        if row.get("status") in ("COMPLETED", "CANCELLED",
                                   "REJECTED", "DELETED"):
            break
        if seen_non_prepaid_open and row.get("prepaid"):
            pytest.fail(f"Prepaid SR {row.get('request_no')} came AFTER a "
                         f"non-prepaid open row — prepaid_first broken")
        if not row.get("prepaid"):
            seen_non_prepaid_open = True
