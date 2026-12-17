# Block Bookings + Booking limits (iter 359): admin CRUD, status evaluation, customer/staff enforcement
import os
import uuid
import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv('/app/frontend/.env')
load_dotenv('/app/backend/.env')
BASE_URL = os.environ.get('REACT_APP_BACKEND_URL').rstrip('/')
TID = "tenant_rescigo_default"
CUST = "8769131f-db26-4a8c-b8e3-564634ef5e17"
OTHER_CUST = "0824338b-1ce3-45f4-8284-b11298d51f92"
PKG = "30072fe4-af87-4e6b-bd92-802d347bfdeb"
D1, D2, D3, D4 = "2027-02-17", "2027-02-18", "2027-02-19", "2027-02-22"

mdb = MongoClient(os.environ['MONGO_URL'])[os.environ['DB_NAME']]
SA = {"Authorization": "Bearer " + open('/root/sa_tok.txt').read().strip()}
CU = {"Authorization": "Bearer " + open('/root/cust_tok.txt').read().strip()}
RULES, SRS, FAKE_SRS = [], [], []


def mk(kind, dates, **kw):
    body = {"kind": kind, "dates": dates, **kw}
    r = requests.post(f"{BASE_URL}/api/booking-rules", json=body, headers=SA, timeout=60)
    assert r.status_code == 200, r.text
    RULES.append(r.json()["id"])
    return r.json()


def rm(rid):
    requests.delete(f"{BASE_URL}/api/booking-rules/{rid}", headers=SA, timeout=60)


def status(d, cid=CUST):
    r = requests.get(f"{BASE_URL}/api/booking-status", params={"customer_id": cid, "date": d}, headers=SA, timeout=60)
    assert r.status_code == 200, r.text
    return r.json()


def fake_srs(d, n, source="admin", cid=CUST, st="NEW"):
    docs = [{"id": "TEST_" + uuid.uuid4().hex, "tenant_id": TID, "customer_id": cid, "preferred_date": d,
             "status": st, "source": source, "request_no": "TEST_BB"} for _ in range(n)]
    mdb.service_requests.insert_many([dict(x) for x in docs])
    FAKE_SRS.extend(x["id"] for x in docs)


@pytest.fixture(scope="module", autouse=True)
def cleanup():
    yield
    for rid in RULES:
        rm(rid)
    if FAKE_SRS:
        mdb.service_requests.delete_many({"id": {"$in": FAKE_SRS}})
    for sid in SRS:
        mdb.service_requests.update_one({"id": sid}, {"$set": {"status": "CANCELLED", "cancel_reason": "TEST cleanup"}})


# --- CRUD + validation
class TestCRUD:
    def test_validation(self):
        r = requests.post(f"{BASE_URL}/api/booking-rules", json={"kind": "block", "dates": []}, headers=SA, timeout=60)
        assert r.status_code == 422
        r = requests.post(f"{BASE_URL}/api/booking-rules", json={"kind": "block", "dates": ["2027-13-45"]}, headers=SA, timeout=60)
        assert r.status_code == 400 and "Invalid date" in r.text
        r = requests.post(f"{BASE_URL}/api/booking-rules", json={"kind": "block", "dates": [D1], "block_pct": 0}, headers=SA, timeout=60)
        assert r.status_code == 422

    def test_create_update_delete(self):
        doc = mk("block", [D4, D4], message="  ")
        assert doc["dates"] == [D4] and doc["message"] == "All slots booked" and doc["block_pct"] == 100
        rows = requests.get(f"{BASE_URL}/api/booking-rules", headers=SA, timeout=60).json()
        row = next(x for x in rows if x["id"] == doc["id"])
        assert D4 in row["counts"] and set(row["counts"][D4]) == {"customer", "staff", "total"}
        r = requests.put(f"{BASE_URL}/api/booking-rules/{doc['id']}", json={"kind": "block", "dates": [D4], "message": "TEST_closed", "active": False}, headers=SA, timeout=60)
        assert r.status_code == 200
        row = next(x for x in requests.get(f"{BASE_URL}/api/booking-rules", headers=SA, timeout=60).json() if x["id"] == doc["id"])
        assert row["message"] == "TEST_closed" and row["active"] is False
        assert status(D4)["state"] == "open"  # inactive rule ignored
        assert requests.delete(f"{BASE_URL}/api/booking-rules/{doc['id']}", headers=SA, timeout=60).status_code == 200
        assert doc["id"] not in [x["id"] for x in requests.get(f"{BASE_URL}/api/booking-rules", headers=SA, timeout=60).json()]
        assert mdb.booking_rules.find_one({"id": doc["id"]})["deleted"] is True  # soft
        assert requests.delete(f"{BASE_URL}/api/booking-rules/{doc['id']}", headers=SA, timeout=60).status_code == 404
        assert mdb.audit_logs.count_documents({"target": doc["id"]}) >= 1 or mdb.audit.count_documents({"target": doc["id"]}) >= 1

    def test_customer_cannot_edit(self):
        r = requests.post(f"{BASE_URL}/api/booking-rules", json={"kind": "block", "dates": [D1]}, headers=CU, timeout=60)
        assert r.status_code in (401, 403)


# --- evaluation / thresholds
class TestEvaluate:
    def test_thresholds(self):
        rule = mk("limit", [D1], max_bookings=10)
        s = status(D1)
        assert s["state"] == "open" and s["message"] is None and s["allowed"] == 10
        fake_srs(D1, 2)  # 20%
        s = status(D1); assert s["message"] == "Slots are filling fast" and s["tone"] == "amber", s
        fake_srs(D1, 3, source="customer_app")  # 50%
        s = status(D1); assert s["message"] == "Only limited slots left" and s["customer"] == 3 and s["staff"] == 2, s
        fake_srs(D1, 2)  # 70%
        s = status(D1); assert s["message"] == "Last few slots left — book soon", s
        fake_srs(D1, 1)  # 8 -> left 2
        s = status(D1); assert s["message"] == "Only 2 slots left" and s["left"] == 2, s
        fake_srs(D1, 1, st="CANCELLED")  # ignored
        s = status(D1); assert s["total"] == 8
        fake_srs(D1, 2)  # 10 -> full
        s = status(D1); assert s["state"] == "full" and s["message"] == "All slots booked for this date" and s["tone"] == "red"
        assert isinstance(s["next_open"], list) and D1 not in s["next_open"]
        rm(rule["id"])

    def test_block_100_custom_message(self):
        rule = mk("block", [D2], message="TEST_Closed for festival")
        s = status(D2)
        assert s["state"] == "blocked" and s["message"] == "TEST_Closed for festival" and s["allowed"] == 0
        assert len(s["next_open"]) == 3 and D2 not in s["next_open"]
        rm(rule["id"])

    def test_block_50_with_limit_4_and_strictest(self):
        a = mk("limit", [D3], max_bookings=4)
        b = mk("block", [D3], block_pct=50, message="TEST_half")
        s = status(D3)
        assert s["allowed"] == 2 and s["rule_id"] == b["id"], s
        rm(b["id"])
        c = mk("limit", [D3], max_bookings=3)
        s = status(D3)
        assert s["allowed"] == 3 and s["rule_id"] == c["id"], s
        for x in (a, c):
            rm(x["id"])

    def test_block_50_default_cap(self):
        b = mk("block", [D3], block_pct=50)
        assert status(D3)["allowed"] == 10
        rm(b["id"])

    def test_scope_not_matching(self):
        other = mdb.customers.find_one({"id": OTHER_CUST}, {"_id": 0, "zone_id": 1, "ward_id": 1})
        r1 = mk("block", [D2], scope={"zone_ids": [other["zone_id"]]})
        r2 = mk("block", [D2], scope={"ward_ids": [other["ward_id"]]})
        assert status(D2)["state"] == "open"
        assert status(D2, OTHER_CUST)["state"] == "blocked"
        rm(r1["id"]); rm(r2["id"])

    def test_deleted_status_srs_not_counted(self):
        rule = mk("limit", [D4], max_bookings=3)
        fake_srs(D4, 3, st="DELETED")
        s = status(D4)
        rm(rule["id"])
        assert s["total"] == 0, f"DELETED SRs counted as bookings: {s}"


# --- enforcement
class TestEnforcement:
    def test_customer_blocked(self):
        rule = mk("block", [D2], message="TEST_No pickups")
        r = requests.get(f"{BASE_URL}/api/me/booking-status", params={"date": D2}, headers=CU, timeout=60)
        assert r.status_code == 200
        j = r.json()
        assert j["state"] == "blocked" and j["message"] == "TEST_No pickups" and len(j["next_open"]) == 3
        assert "total" not in j and "allowed" not in j
        n0 = mdb.service_requests.count_documents({"customer_id": CUST})
        r = requests.post(f"{BASE_URL}/api/me/service-requests", json={"package_id": PKG, "preferred_date": D2, "priority": "NORMAL", "service_category": "bulk_pickup", "address": "Test"}, headers=CU, timeout=60)
        assert r.status_code == 400 and "TEST_No pickups" in r.text, r.text
        assert mdb.service_requests.count_documents({"customer_id": CUST}) == n0
        rm(rule["id"])

    def test_staff_full_and_override(self):
        rule = mk("limit", [D3], max_bookings=1)
        fake_srs(D3, 1, cid=OTHER_CUST)
        body = {"customer_id": CUST, "service_category": "bulk_pickup", "package_id": PKG, "preferred_date": D3,
                "override_date": True, "description": "TEST_ booking override"}
        r = requests.post(f"{BASE_URL}/api/service-requests", json=body, headers=SA, timeout=60)
        assert r.status_code == 409 and r.json()["detail"].startswith("BOOKING_FULL:"), r.text
        r = requests.post(f"{BASE_URL}/api/service-requests", json={**body, "override_booking_limit": True}, headers=SA, timeout=60)
        assert r.status_code == 200, r.text
        sid = r.json()["id"]; SRS.append(sid)
        assert mdb.service_requests.find_one({"id": sid})["booking_override"] is True
        rm(rule["id"])
