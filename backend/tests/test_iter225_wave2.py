"""Iter 225 · Wave-2 remaining features:
- OP Appointment booking (schedules · materialise · book · checkin · queue)
- Prescription → pharmacy auto-quote (drug matching + HSR conversion)
- Home nursing / physio scheduling (shift + visit + note)
"""
import os, sys, datetime, jwt, httpx, pytest, base64, io, uuid
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

API  = os.environ.get("BACKEND_URL") or "http://localhost:8001"
BASE = f"{API}/api"


def _token():
    secret = os.environ.get("JWT_SECRET") or "a7f3c9e1d4b58f62739e0a4c6b8d5fe2c1a9e7b4d6f3058271e4c9b7d5a3f812"
    return jwt.encode({
        "sub":"ae261b3a-cbc7-4e5b-aee9-cb953598d3e2","email":"x@x",
        "role":"superadmin","tenant_id":"tenant_rescigo_default","type":"access",
        "exp": datetime.datetime.utcnow() + datetime.timedelta(hours=1),
    }, secret, algorithm="HS256")


@pytest.fixture
def hdrs(): return {"Authorization": f"Bearer {_token()}"}


@pytest.fixture(autouse=True)
def _clean_iter225_data():
    """Wipe transient wave2 collections before each test to avoid
    unique-constraint conflicts from prior test runs."""
    from pymongo import MongoClient
    dbm = MongoClient("mongodb://localhost:27017")["test_database"]
    dbm.op_schedules.delete_many({"doctor_id": {"$regex": "^DR-T"}})
    dbm.op_slots.delete_many({"doctor_id": {"$regex": "^DR-T"}})
    dbm.op_bookings.delete_many({"doctor_id": {"$regex": "^DR-T"}})
    dbm.nurse_shifts.delete_many({"nurse_id": {"$regex": "^N-T"}})
    dbm.nurse_visits.delete_many({"nurse_id": {"$regex": "^N-T"}})
    dbm.instabook_bookings.delete_many({"booking_id": {"$exists": True}})
    yield


def _uid(): return uuid.uuid4().hex[:4].upper()


def _find_health_partner(hdrs):
    r = httpx.get(f"{BASE}/health-services/partners", headers=hdrs, timeout=10)
    return r.json()["partners"][0]["id"]


# ==================================================================
# OP Appointments
# ==================================================================
def test_op_schedule_materialise_book_flow(hdrs):
    pid = _find_health_partner(hdrs)
    tomorrow = datetime.date.today() + datetime.timedelta(days=1)
    doc_id = f"DR-T{_uid()}"
    r = httpx.post(f"{BASE}/health-services/op-schedules", headers=hdrs, timeout=10,
                     json={"partner_id":pid,"doctor_id":doc_id,
                            "doctor_name":"Dr Test",
                            "day_of_week": tomorrow.weekday(),
                            "start_time":"09:00","end_time":"11:00",
                            "slot_minutes":15,"max_concurrent":1})
    assert r.status_code == 200, r.text
    sid = r.json()["id"]
    # Materialise
    m = httpx.post(f"{BASE}/health-services/op-schedules/{sid}/materialise?days_ahead=14",
                     headers=hdrs, timeout=10)
    assert m.status_code == 200
    assert m.json()["generated"] >= 4   # at least a few slots
    # Second materialise is idempotent
    m2 = httpx.post(f"{BASE}/health-services/op-schedules/{sid}/materialise?days_ahead=14",
                      headers=hdrs, timeout=10)
    assert m2.json()["generated"] == 0
    # Public: list slots
    s = httpx.get(f"{BASE}/me/op/partners/{pid}/slots?days_ahead=14", timeout=10)
    assert s.status_code == 200
    days = s.json()["days"]
    assert len(days) >= 1
    # Book with InstaBook priority — pick a slot far into the future
    # window so a prior test run hasn't already claimed it
    slot_id = days[-1]["slots"][-1]["id"]
    b = httpx.post(f"{BASE}/me/op/book", timeout=10, json={
        "slot_id": slot_id, "customer_name":"OP Test",
        "customer_phone":f"999{uuid.uuid4().hex[:7]}",
        "is_instabook": True, "instabook_tier":"priority"})
    assert b.status_code == 200
    d = b.json()
    assert d["is_instabook"] is True
    assert d["fee"] == 149
    assert d["status"] == "booked"
    # Double-book fails
    b2 = httpx.post(f"{BASE}/me/op/book", timeout=10, json={
        "slot_id": slot_id, "customer_name":"OP Test 2",
        "customer_phone":f"999{uuid.uuid4().hex[:7]}"})
    assert b2.status_code == 409
    # Check-in
    bid = d["id"]
    c = httpx.post(f"{BASE}/me/op/{bid}/checkin", timeout=10)
    assert c.status_code == 200
    assert c.json()["status"] == "checked_in"
    # Queue position
    q = httpx.get(f"{BASE}/me/op/{bid}/queue-position", timeout=10)
    assert q.status_code == 200
    assert q.json()["position"] == 1


def test_op_instabook_cap_and_paused(hdrs):
    pid = _find_health_partner(hdrs)
    # Mark partner as InstaBook-paused
    from pymongo import MongoClient
    dbm = MongoClient("mongodb://localhost:27017")["test_database"]
    dbm.service_partners.update_one({"id":pid}, {"$set":{"instabook_paused":True}})
    try:
        # Get any slot from prior tests
        rows = list(dbm.op_slots.find({"partner_id":pid, "booked_count":{"$lt":1}}).limit(1))
        if not rows: pytest.skip("No slots available")
        slot_id = rows[0]["id"]
        r = httpx.post(f"{BASE}/me/op/book", timeout=10, json={
            "slot_id": slot_id, "customer_name":"X","customer_phone":"1",
            "is_instabook":True,"instabook_tier":"swift"})
        assert r.status_code == 403
    finally:
        dbm.service_partners.update_one({"id":pid}, {"$set":{"instabook_paused":False}})


# ==================================================================
# Pharmacy — drug master + quote acceptance
# ==================================================================
def test_drug_master_seeded(hdrs):
    r = httpx.get(f"{BASE}/health-services/pharmacy/drug-master", headers=hdrs, timeout=10)
    assert r.status_code == 200
    assert r.json()["count"] >= 15
    generics = {d["generic"] for d in r.json()["drugs"]}
    for g in ["Paracetamol", "Amoxicillin", "Metformin", "Amlodipine"]:
        assert g in generics


def test_pharmacy_quote_accept_creates_hsr(hdrs):
    """Bypass the LLM OCR: seed a quote directly and accept it."""
    from pymongo import MongoClient
    dbm = MongoClient("mongodb://localhost:27017")["test_database"]
    qid = "iter225-q1"
    now = datetime.datetime.utcnow().isoformat()
    dbm.pharmacy_quotes.update_one(
        {"id": qid},
        {"$set":{
            "id":qid, "quote_no":"PHQ-TEST", "tenant_id":"tenant_rescigo_default",
            "customer_name":"Quote Test", "customer_phone":"9880001111",
            "delivery_address":"Test Rd",
            "drugs_extracted":[{"name":"paracetamol","strength":"500mg","quantity":10}],
            "matched":[{"code":"PARA500","brand":"Crocin","generic":"Paracetamol",
                          "strength":"500mg","unit_price":30,"quantity":10,
                          "line_total":300,"in_stock":True}],
            "unmatched":[], "subtotal":300, "delivery_fee":40, "total":340,
            "status":"quoted", "created_at": now}},
        upsert=True)
    r = httpx.post(f"{BASE}/me/pharmacy/quotes/{qid}/accept", timeout=10)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["hsr"]["service_code"] == "pharmacy_delivery"
    assert d["hsr"]["source"] == "rx_autoquote"
    assert "auto-quote" in d["hsr"]["notes"].lower()
    # Quote flipped to confirmed
    fresh = dbm.pharmacy_quotes.find_one({"id": qid})
    assert fresh["status"] == "confirmed"
    assert fresh["hsr_id"] == d["hsr"]["id"]
    # Cleanup
    dbm.pharmacy_quotes.delete_one({"id": qid})
    dbm.health_service_requests.delete_one({"id": d["hsr"]["id"]})


def test_pharmacy_quote_accept_idempotent(hdrs):
    """Accepting an already-confirmed quote returns 400."""
    from pymongo import MongoClient
    dbm = MongoClient("mongodb://localhost:27017")["test_database"]
    qid = "iter225-q2"
    dbm.pharmacy_quotes.update_one(
        {"id": qid},
        {"$set":{"id":qid,"status":"confirmed","tenant_id":"tenant_rescigo_default"}},
        upsert=True)
    r = httpx.post(f"{BASE}/me/pharmacy/quotes/{qid}/accept", timeout=10)
    assert r.status_code == 400
    dbm.pharmacy_quotes.delete_one({"id": qid})


def test_pharmacy_rx_upload_rejects_bad_base64():
    r = httpx.post(f"{BASE}/me/pharmacy/rx-upload", timeout=15,
                     json={"image_base64":"this-is-not-base64!!!"})
    # Should either 400 (bad base64) or 502 (LLM fail). Not 500.
    assert r.status_code in (400, 502)


# ==================================================================
# Nurse scheduling
# ==================================================================
def test_nurse_shift_visit_complete(hdrs):
    today = datetime.date.today() + datetime.timedelta(days=2)
    nurse = f"N-T{_uid()}"
    sh = httpx.post(f"{BASE}/health-services/nurses/shifts", headers=hdrs, timeout=10,
                      json={"nurse_id":nurse,"nurse_name":"Nurse Test",
                             "date": today.isoformat(),"kind":"nurse",
                             "max_visits":4})
    assert sh.status_code == 200
    shid = sh.json()["id"]
    # Duplicate rejected
    dup = httpx.post(f"{BASE}/health-services/nurses/shifts", headers=hdrs, timeout=10,
                       json={"nurse_id":nurse,"nurse_name":"Nurse Test",
                              "date": today.isoformat(),"kind":"nurse",
                              "max_visits":4})
    assert dup.status_code == 409
    # Assign a visit
    v = httpx.post(f"{BASE}/health-services/nurses/visits", headers=hdrs, timeout=10,
                     json={"shift_id":shid,"customer_name":"Patient V",
                            "customer_phone":"9111000222","address":"MG Rd",
                            "planned_time":"10:00"})
    assert v.status_code == 200
    vid = v.json()["id"]
    assert v.json()["nurse_id"] == nurse
    assert v.json()["status"] == "planned"
    # Start
    st = httpx.post(f"{BASE}/health-services/nurses/visits/{vid}/start", headers=hdrs, timeout=10)
    assert st.status_code == 200
    assert st.json()["status"] == "in_progress"
    # Complete with note
    co = httpx.post(f"{BASE}/health-services/nurses/visits/{vid}/complete",
                      headers=hdrs, timeout=10,
                      json={"notes":"BP normal","vitals":{"bp":"120/80","sugar":110}})
    assert co.status_code == 200
    assert co.json()["status"] == "completed"
    assert co.json()["visit_note"]["vitals"]["bp"] == "120/80"
    # Shift counter incremented
    lst = httpx.get(f"{BASE}/health-services/nurses/shifts?nurse_id={nurse}", headers=hdrs, timeout=10)
    row = next(s for s in lst.json()["shifts"] if s["id"] == shid)
    assert row["visits_planned"] == 1


def test_nurse_visit_cap(hdrs):
    """Shift with max_visits=1 rejects the second visit."""
    today = datetime.date.today() + datetime.timedelta(days=3)
    nurse = f"N-T{_uid()}"
    sh = httpx.post(f"{BASE}/health-services/nurses/shifts", headers=hdrs, timeout=10,
                      json={"nurse_id":nurse,"nurse_name":"NT2",
                             "date": today.isoformat(),"max_visits":1})
    assert sh.status_code == 200, sh.text
    shid = sh.json()["id"]
    v1 = httpx.post(f"{BASE}/health-services/nurses/visits", headers=hdrs, timeout=10,
                      json={"shift_id":shid,"customer_name":"V1",
                             "customer_phone":"9","address":"A","planned_time":"10:00"})
    assert v1.status_code == 200
    v2 = httpx.post(f"{BASE}/health-services/nurses/visits", headers=hdrs, timeout=10,
                      json={"shift_id":shid,"customer_name":"V2",
                             "customer_phone":"9","address":"A","planned_time":"11:00"})
    assert v2.status_code == 409


def test_nurse_visit_completes_linked_hsr(hdrs):
    """When a visit is tied to an HSR, completing the visit auto-closes the HSR."""
    from pymongo import MongoClient
    dbm = MongoClient("mongodb://localhost:27017")["test_database"]
    hsr = httpx.post(f"{BASE}/health-services/hsr", headers=hdrs, timeout=10,
                       json={"customer_name":"Linked","customer_phone":"9",
                              "service_code":"home_nurse_visit","urgency":"routine"})
    hid = hsr.json()["id"]
    today = datetime.date.today() + datetime.timedelta(days=4)
    nurse = f"N-T{_uid()}"
    sh = httpx.post(f"{BASE}/health-services/nurses/shifts", headers=hdrs, timeout=10,
                      json={"nurse_id":nurse,"nurse_name":"NT3","date":today.isoformat()})
    assert sh.status_code == 200, sh.text
    shid = sh.json()["id"]
    v = httpx.post(f"{BASE}/health-services/nurses/visits", headers=hdrs, timeout=10,
                     json={"shift_id":shid,"hsr_id":hid,
                            "customer_name":"Linked","customer_phone":"9",
                            "address":"A","planned_time":"10:00"})
    assert v.status_code == 200
    vid = v.json()["id"]
    httpx.post(f"{BASE}/health-services/nurses/visits/{vid}/complete",
                 headers=hdrs, timeout=10, json={"notes":"Done"})
    fresh_hsr = dbm.health_service_requests.find_one({"id": hid})
    assert fresh_hsr["status"] == "completed"
    assert any(h.get("note") == "Nurse visit closed" for h in fresh_hsr.get("history", []))
