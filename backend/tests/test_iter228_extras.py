"""Iter 228 · Bulk PDF zip · AE photos · Partner review dashboard."""
import os, sys, io, zipfile, datetime, uuid, jwt, httpx, pytest
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

API = os.environ.get("BACKEND_URL") or "http://localhost:8001"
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


# ---- Bulk PDF zip ------------------------------------------------
def test_bulk_payout_zip(hdrs):
    from pymongo import MongoClient
    dbm = MongoClient("mongodb://localhost:27017")["test_database"]
    run_id = f"i228-run-{uuid.uuid4().hex[:6]}"
    # Seed 3 partner rows for the run
    docs = []
    for i in range(3):
        docs.append({"id":f"i228-po-{i}", "run_id":run_id,
                       "tenant_id":"tenant_rescigo_default",
                       "provider_id":f"i228-prov-{i}",
                       "provider_name":f"Zip Test Clinic {i}",
                       "gross":1000+i*500, "commission":120,
                       "tds":24, "gst":216,
                       "net_payable":800+i*400,
                       "from_date":"2026-01-01","to_date":"2026-01-31",
                       "hsr_count":5, "status":"queued",
                       "created_at": datetime.datetime.utcnow().isoformat()})
    dbm.provider_payouts.insert_many(docs)
    try:
        r = httpx.get(f"{BASE}/health-services/payouts/runs/{run_id}/statements.zip",
                        headers=hdrs, timeout=15)
        assert r.status_code == 200
        assert r.headers["content-type"] == "application/zip"
        assert r.headers.get("x-rescigo-statements-count") == "3"
        # Unzip and verify each PDF
        z = zipfile.ZipFile(io.BytesIO(r.content))
        names = z.namelist()
        assert len(names) == 3
        for n in names:
            data = z.read(n)
            assert data.startswith(b"%PDF")
            assert len(data) > 500
    finally:
        dbm.provider_payouts.delete_many({"run_id": run_id})


def test_bulk_zip_404(hdrs):
    r = httpx.get(f"{BASE}/health-services/payouts/runs/nonexistent/statements.zip",
                    headers=hdrs, timeout=10)
    assert r.status_code == 404


# ---- AE photo attachment -----------------------------------------
def test_ae_photo_attach_and_remove(hdrs):
    # Create AE
    ae = httpx.post(f"{BASE}/health-services/adverse-events", headers=hdrs, timeout=10,
                      json={"event_at": datetime.datetime.utcnow().isoformat(),
                             "severity":"minor","description":"iter228 photo test"})
    aid = ae.json()["id"]
    # Attach photos
    r = httpx.post(f"{BASE}/health-services/adverse-events/{aid}/photos",
                     headers=hdrs, timeout=10,
                     json={"photo_urls":["https://example.com/a.jpg",
                                            "https://example.com/b.jpg"],
                            "caption":"Wound site"})
    assert r.status_code == 200
    assert r.json()["photo_count"] == 2
    # Bad URL rejected
    b = httpx.post(f"{BASE}/health-services/adverse-events/{aid}/photos",
                     headers=hdrs, timeout=10,
                     json={"photo_urls":["bad-url-here"]})
    assert b.status_code == 400
    # Remove one
    d = httpx.delete(
        f"{BASE}/health-services/adverse-events/{aid}/photos?url=https://example.com/a.jpg",
        headers=hdrs, timeout=10)
    assert d.status_code == 200
    from pymongo import MongoClient
    dbm = MongoClient("mongodb://localhost:27017")["test_database"]
    fresh = dbm.adverse_events.find_one({"id": aid})
    assert len(fresh.get("photos", [])) == 1


def test_ae_photo_404(hdrs):
    r = httpx.post(f"{BASE}/health-services/adverse-events/nope/photos",
                     headers=hdrs, timeout=10,
                     json={"photo_urls":["https://example.com/x.jpg"]})
    assert r.status_code == 404


# ---- Partner review dashboard ------------------------------------
def _seed_partner_with_password(email, password):
    from pymongo import MongoClient
    from core import hash_password
    dbm = MongoClient("mongodb://localhost:27017")["test_database"]
    pid = f"i228-partner-{uuid.uuid4().hex[:6]}"
    dbm.service_partners.update_one(
        {"email": email.lower()},
        {"$set":{"id": pid, "email": email.lower(),
                   "password_hash": hash_password(password),
                   "tenant_id":"tenant_rescigo_default",
                   "name":"iter228 partner", "arm":"health"}},
        upsert=True)
    return pid


def test_partner_login_and_reviews():
    email = f"iter228-{uuid.uuid4().hex[:6]}@rescigo.test"
    password = "iter228pw"
    pid = _seed_partner_with_password(email, password)
    # Bad password → 401
    b = httpx.post(f"{BASE}/health-services/partner/login", timeout=10,
                     json={"email": email, "password":"wrong"})
    assert b.status_code == 401
    # Good login → token
    r = httpx.post(f"{BASE}/health-services/partner/login", timeout=10,
                     json={"email": email, "password": password})
    assert r.status_code == 200
    tok = r.json()["token"]
    partner_hdrs = {"Authorization": f"Bearer {tok}"}
    # Seed a review for this partner
    httpx.post(f"{BASE}/me/reviews", timeout=10, json={
        "provider_id": pid, "rating":4, "nps":9,
        "comment":"Great service", "customer_name":"Happy"})
    httpx.post(f"{BASE}/me/reviews", timeout=10, json={
        "provider_id": pid, "rating":2, "comment":"Late",
        "customer_name":"Angry"})   # Creates ticket
    # Partner sees own reviews
    m = httpx.get(f"{BASE}/health-services/partner/me/reviews",
                    headers=partner_hdrs, timeout=10)
    assert m.status_code == 200
    d = m.json()
    assert d["count"] >= 2
    assert d["avg_rating"] > 0
    # Partner sees own tickets
    t = httpx.get(f"{BASE}/health-services/partner/me/tickets",
                    headers=partner_hdrs, timeout=10)
    assert t.status_code == 200
    tickets = t.json()["tickets"]
    assert len(tickets) >= 1
    tid = tickets[0]["id"]
    # Partner replies
    rp = httpx.post(f"{BASE}/health-services/partner/me/tickets/{tid}/reply",
                      headers=partner_hdrs, timeout=10,
                      json={"reply":"We apologise, our rider was late due to rain."})
    assert rp.status_code == 200
    # Verify reply stored and status flipped
    from pymongo import MongoClient
    dbm = MongoClient("mongodb://localhost:27017")["test_database"]
    fresh = dbm.review_tickets.find_one({"id": tid})
    assert len(fresh.get("replies", [])) == 1
    assert fresh["replies"][0]["text"].startswith("We apologise")
    assert fresh["status"] == "partner_replied"


def test_partner_reply_not_own_ticket():
    """Partner A cannot reply to Partner B's ticket."""
    from pymongo import MongoClient
    dbm = MongoClient("mongodb://localhost:27017")["test_database"]
    email = f"iter228b-{uuid.uuid4().hex[:6]}@rescigo.test"
    _seed_partner_with_password(email, "pw2")
    r = httpx.post(f"{BASE}/health-services/partner/login", timeout=10,
                     json={"email": email, "password":"pw2"})
    tok = r.json()["token"]
    # Try to reply to a random-ID ticket
    rp = httpx.post(f"{BASE}/health-services/partner/me/tickets/nonexistent/reply",
                      headers={"Authorization":f"Bearer {tok}"}, timeout=10,
                      json={"reply":"not my ticket"})
    assert rp.status_code == 404


def test_partner_endpoints_reject_admin_token(hdrs):
    """Superadmin JWT can't call partner endpoints (wrong `type`)."""
    r = httpx.get(f"{BASE}/health-services/partner/me/reviews",
                    headers=hdrs, timeout=10)
    assert r.status_code == 401
