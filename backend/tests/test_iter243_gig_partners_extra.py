"""Iter 243 · Gig Partner Marketplace — EXTRA COVERAGE.

Adds missing coverage beyond test_iter243_gig_partners.py:
  * Invalid dispatch_mode PATCH rejected.
  * Decline cooldown trigger (3 declines in 30 min).
  * Daily auto-suspend (10 declines in 24 h).
  * Concurrent accept — two eligible partners, only one wins; other gets 409.
  * Prepaid-first sort — explicit seed of prepaid + non-prepaid NEW SRs,
    assert ordering with both toggles.
  * ServiceRequestIn now accepts allow_partners + is_urgent without 422.
  * Mark-paid reference length validation (len >= 2 rules).
"""
import os
import sys
import datetime
import uuid
import threading
import jwt
import httpx
import pytest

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
def hdrs():
    return _admin_hdrs()


def _mongo():
    from pymongo import MongoClient
    return MongoClient("mongodb://localhost:27017")["test_database"]


def _partner_token(partner):
    tok = jwt.encode({
        "sub": partner["id"], "scope": "gig_partner",
        "phone": partner["phone"], "tenant_id": TENANT,
        "exp": datetime.datetime.utcnow() + datetime.timedelta(hours=1),
    }, JWT_SECRET, algorithm="HS256")
    return {"Authorization": f"Bearer {tok}"}


def _mk_partner(hdrs, drop="DROP_A"):
    phone = f"9{uuid.uuid4().int % (10**9):09d}"
    r = httpx.post(f"{BASE}/gig-partners", headers=hdrs, timeout=10, json={
        "name": "Extra Partner", "phone": phone,
        "assigned_lsgds": ["TVM-Ward-1"],
        "assigned_drop_locations": [drop],
        "service_radius_km": 10, "vehicle_type": "bike",
    })
    assert r.status_code == 200, r.text
    return r.json()


def _onduty_near(partner_id, lat=9.9320, lng=76.2670, drop="DROP_A"):
    dbm = _mongo()
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    dbm.gig_partners.update_one(
        {"id": partner_id},
        {"$set": {"duty_status": "on",
                  "active_drop_locations": [drop],
                  "last_location": {"lat": lat, "lng": lng,
                                    "accuracy_m": 10, "ts": now}}},
    )


# ============================================================
# Settings — invalid dispatch_mode rejected
# ============================================================
def test_patch_settings_invalid_dispatch_mode(hdrs):
    r = httpx.patch(f"{BASE}/gig-partners/settings",
                    headers=hdrs, timeout=10,
                    json={"dispatch_mode": "lottery"})
    assert r.status_code == 422, r.text


# ============================================================
# Decline cooldown (3 declines in 30 min → decline_cooldown_until set)
# ============================================================
def test_decline_cooldown_triggers_after_threshold(hdrs):
    dbm = _mongo()
    partner = _mk_partner(hdrs)
    try:
        # Seed 2 prior declined offers within the last 30 min.
        now = datetime.datetime.now(datetime.timezone.utc)
        for _ in range(2):
            dbm.gig_dispatch_offers.insert_one({
                "id": uuid.uuid4().hex,
                "tenant_id": TENANT,
                "dispatch_id": uuid.uuid4().hex,
                "sr_id": uuid.uuid4().hex,
                "partner_id": partner["id"],
                "status": "declined",
                "declined_at": (now - datetime.timedelta(minutes=5)).isoformat(),
                "expires_at": (now + datetime.timedelta(minutes=5)).isoformat(),
            })
        # One PENDING offer we will decline — pushes count to 3.
        offer_id = uuid.uuid4().hex
        dbm.gig_dispatch_offers.insert_one({
            "id": offer_id,
            "tenant_id": TENANT,
            "dispatch_id": uuid.uuid4().hex,
            "sr_id": uuid.uuid4().hex,
            "partner_id": partner["id"],
            "status": "pending",
            "expires_at": (now + datetime.timedelta(minutes=5)).isoformat(),
            "created_at": now.isoformat(),
        })
        ptok = _partner_token(partner)
        r = httpx.post(f"{BASE}/gig-partner-app/offers/decline",
                       headers=ptok, timeout=10,
                       json={"offer_id": offer_id, "reason": "traffic"})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body.get("cooldown") is True
        row = dbm.gig_partners.find_one({"id": partner["id"]})
        assert row.get("decline_cooldown_until")
    finally:
        dbm.gig_dispatch_offers.delete_many({"partner_id": partner["id"]})
        dbm.gig_partners.delete_one({"id": partner["id"]})


# ============================================================
# Auto-suspend: 10 declines in 24 h → partner status=suspended
# ============================================================
def test_auto_suspend_after_daily_decline_threshold(hdrs):
    dbm = _mongo()
    partner = _mk_partner(hdrs)
    try:
        now = datetime.datetime.now(datetime.timezone.utc)
        # 9 prior declined offers in the past 24h (so this decline = 10th).
        # Space them >30min apart so cooldown-count resets, but still inside 24h.
        for i in range(9):
            dbm.gig_dispatch_offers.insert_one({
                "id": uuid.uuid4().hex,
                "tenant_id": TENANT,
                "dispatch_id": uuid.uuid4().hex,
                "sr_id": uuid.uuid4().hex,
                "partner_id": partner["id"],
                "status": "declined",
                "declined_at":
                    (now - datetime.timedelta(hours=1, minutes=i)).isoformat(),
                "expires_at":
                    (now + datetime.timedelta(minutes=5)).isoformat(),
            })
        offer_id = uuid.uuid4().hex
        dbm.gig_dispatch_offers.insert_one({
            "id": offer_id,
            "tenant_id": TENANT,
            "dispatch_id": uuid.uuid4().hex,
            "sr_id": uuid.uuid4().hex,
            "partner_id": partner["id"],
            "status": "pending",
            "expires_at": (now + datetime.timedelta(minutes=5)).isoformat(),
            "created_at": now.isoformat(),
        })
        ptok = _partner_token(partner)
        r = httpx.post(f"{BASE}/gig-partner-app/offers/decline",
                       headers=ptok, timeout=10,
                       json={"offer_id": offer_id, "reason": "break"})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body.get("suspended") is True
        row = dbm.gig_partners.find_one({"id": partner["id"]})
        assert row["status"] == "suspended"
        assert row["duty_status"] == "off"
        strike = dbm.gig_strikes.find_one(
            {"partner_id": partner["id"], "kind": "auto_suspend_decline"}
        )
        assert strike is not None
    finally:
        dbm.gig_dispatch_offers.delete_many({"partner_id": partner["id"]})
        dbm.gig_strikes.delete_many({"partner_id": partner["id"]})
        dbm.gig_partners.delete_one({"id": partner["id"]})


# ============================================================
# Concurrent accept — only one of two partners can win
# ============================================================
def test_concurrent_accept_single_winner(hdrs):
    dbm = _mongo()
    p1 = _mk_partner(hdrs)
    p2 = _mk_partner(hdrs)
    sr_id = uuid.uuid4().hex
    dbm.service_requests.insert_one({
        "id": sr_id, "tenant_id": TENANT,
        "request_no": f"CON{sr_id[:5]}",
        "status": "NEW", "priority": "NORMAL", "prepaid": True,
        "customer_id": "test-cust",
        "latitude": 9.9312, "longitude": 76.2673,
        "created_at": datetime.datetime.now(
            datetime.timezone.utc).isoformat(),
    })
    try:
        _onduty_near(p1["id"], lat=9.9320, lng=76.2670)
        _onduty_near(p2["id"], lat=9.9315, lng=76.2672)
        r = httpx.post(f"{BASE}/gig-dispatch/start", headers=hdrs, timeout=10,
                       json={"sr_id": sr_id,
                             "pickup_lat": 9.9312, "pickup_lng": 76.2673})
        assert r.status_code == 200, r.text
        assert r.json().get("offer_count") == 2

        tok1 = _partner_token(p1)
        tok2 = _partner_token(p2)
        o1 = httpx.get(f"{BASE}/gig-partner-app/offers",
                       headers=tok1, timeout=10).json()
        o2 = httpx.get(f"{BASE}/gig-partner-app/offers",
                       headers=tok2, timeout=10).json()
        assert o1 and o2
        oid1, oid2 = o1[0]["id"], o2[0]["id"]
        assert oid1 != oid2

        results = {}

        def _accept(tag, tok, oid):
            try:
                r = httpx.post(f"{BASE}/gig-partner-app/offers/accept",
                               headers=tok, timeout=10,
                               json={"offer_id": oid})
                results[tag] = r.status_code
            except Exception as e:
                results[tag] = f"err:{e}"

        t1 = threading.Thread(target=_accept, args=("p1", tok1, oid1))
        t2 = threading.Thread(target=_accept, args=("p2", tok2, oid2))
        t1.start(); t2.start()
        t1.join(); t2.join()

        statuses = sorted(results.values())
        assert 200 in statuses, results
        # The loser must receive a 409 (SR already taken) — never a 200.
        assert statuses.count(200) == 1, results
        assert 409 in statuses, results

        # Dispatch is in accepted state with ONE accepted_partner_id.
        disp = dbm.gig_dispatches.find_one({"sr_id": sr_id})
        assert disp["state"] == "accepted"
        assert disp["accepted_partner_id"] in (p1["id"], p2["id"])

        # Only one offer is accepted; the other is expired.
        offs = list(dbm.gig_dispatch_offers.find(
            {"sr_id": sr_id}, {"_id": 0, "status": 1}))
        statuses_of_offers = [o["status"] for o in offs]
        assert statuses_of_offers.count("accepted") == 1
        assert statuses_of_offers.count("expired") == 1
    finally:
        dbm.gig_dispatch_offers.delete_many({"sr_id": sr_id})
        dbm.gig_dispatches.delete_many({"sr_id": sr_id})
        dbm.service_requests.delete_one({"id": sr_id})
        dbm.gig_partners.delete_one({"id": p1["id"]})
        dbm.gig_partners.delete_one({"id": p2["id"]})


# ============================================================
# Prepaid-first sort — strict ordering with explicit seed
# ============================================================
def test_prepaid_first_strict_ordering(hdrs):
    """Seed one prepaid NEW SR + one non-prepaid NEW SR;
    assert prepaid appears before non-prepaid with ?prepaid_first=true,
    and ordering flips (or at least is not forced) with ?prepaid_first=false.
    """
    dbm = _mongo()
    now = datetime.datetime.now(datetime.timezone.utc)
    # Non-prepaid created LATER (newer) — if default sort is created_at desc,
    # the non-prepaid row would come first; prepaid_first must override.
    prepaid_id = uuid.uuid4().hex
    nonprepaid_id = uuid.uuid4().hex
    dbm.service_requests.insert_one({
        "id": prepaid_id, "tenant_id": TENANT,
        "request_no": f"PP{prepaid_id[:5]}",
        "status": "NEW", "priority": "NORMAL", "prepaid": True,
        "customer_id": "pp-cust",
        "latitude": 9.9312, "longitude": 76.2673,
        "created_at": (now - datetime.timedelta(hours=1)).isoformat(),
    })
    dbm.service_requests.insert_one({
        "id": nonprepaid_id, "tenant_id": TENANT,
        "request_no": f"NP{nonprepaid_id[:5]}",
        "status": "NEW", "priority": "NORMAL", "prepaid": False,
        "customer_id": "np-cust",
        "latitude": 9.9312, "longitude": 76.2673,
        "created_at": now.isoformat(),  # newer
    })
    try:
        r = httpx.get(f"{BASE}/service-requests?prepaid_first=true",
                      headers=hdrs, timeout=15)
        assert r.status_code == 200
        rows = r.json()
        pp_idx = next((i for i, x in enumerate(rows)
                       if x.get("id") == prepaid_id), None)
        np_idx = next((i for i, x in enumerate(rows)
                       if x.get("id") == nonprepaid_id), None)
        assert pp_idx is not None, "seeded prepaid SR not returned"
        assert np_idx is not None, "seeded non-prepaid SR not returned"
        assert pp_idx < np_idx, (
            f"Expected prepaid (idx {pp_idx}) BEFORE non-prepaid "
            f"(idx {np_idx}) with prepaid_first=true"
        )

        # With prepaid_first=false, the newer non-prepaid should come first
        # (legacy created_at desc) — this is the explicit "flip".
        r2 = httpx.get(f"{BASE}/service-requests?prepaid_first=false",
                       headers=hdrs, timeout=15)
        assert r2.status_code == 200
        rows2 = r2.json()
        pp_idx2 = next((i for i, x in enumerate(rows2)
                        if x.get("id") == prepaid_id), None)
        np_idx2 = next((i for i, x in enumerate(rows2)
                        if x.get("id") == nonprepaid_id), None)
        assert pp_idx2 is not None and np_idx2 is not None
        assert np_idx2 < pp_idx2, (
            f"Expected non-prepaid (newer) BEFORE prepaid with "
            f"prepaid_first=false; got np={np_idx2} pp={pp_idx2}"
        )
    finally:
        dbm.service_requests.delete_one({"id": prepaid_id})
        dbm.service_requests.delete_one({"id": nonprepaid_id})


# ============================================================
# ServiceRequestIn — allow_partners + is_urgent accepted
# ============================================================
def test_sr_schema_accepts_allow_partners_and_is_urgent():
    """ServiceRequestIn now has allow_partners (nullable) + is_urgent (bool).
    Validate the schema directly — the fields are present and typed correctly,
    and extra fields do NOT break construction. Verified via pydantic model.
    """
    from service_requests_routes import ServiceRequestIn
    m = ServiceRequestIn(
        customer_id="c1",
        service_category="bulk_pickup",
        package_id="pkg1",
        allow_partners=True,
        is_urgent=True,
    )
    assert m.allow_partners is True
    assert m.is_urgent is True
    # Omit — must still be constructible (defaults applied).
    m2 = ServiceRequestIn(
        customer_id="c1",
        service_category="bulk_pickup",
        package_id="pkg1",
    )
    assert m2.allow_partners is None   # nullable default
    assert m2.is_urgent is False       # bool default


# ============================================================
# Mark-paid: short reference rejected, valid reference accepted
# ============================================================
def test_mark_paid_short_reference_rejected(hdrs):
    r = httpx.post(f"{BASE}/gig-partners/payouts/mark-paid",
                   headers=hdrs, timeout=10,
                   json={"earning_ids": ["none-x"], "reference": "A"})
    assert r.status_code == 422, r.text


def test_mark_paid_valid_reference_accepted(hdrs):
    # Even if no matching ids, a valid reference should be accepted (200)
    # and simply match 0 docs.
    r = httpx.post(f"{BASE}/gig-partners/payouts/mark-paid",
                   headers=hdrs, timeout=10,
                   json={"earning_ids": ["nonexistent-xyz"],
                         "reference": "UPI-TXN-1234"})
    assert r.status_code == 200, r.text
