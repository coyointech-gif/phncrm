"""Iter 223 · Green Corridor + Triage + Insurance + Fairness tests."""
import os, sys, datetime, jwt, httpx, pytest, time
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

API = os.environ.get("BACKEND_URL") or "http://localhost:8001"
BASE = f"{API}/api"


def _token():
    secret = os.environ.get("JWT_SECRET") or "a7f3c9e1d4b58f62739e0a4c6b8d5fe2c1a9e7b4d6f3058271e4c9b7d5a3f812"
    return jwt.encode({
        "sub": "ae261b3a-cbc7-4e5b-aee9-cb953598d3e2", "email":"x@x",
        "role": "superadmin", "tenant_id": "tenant_rescigo_default",
        "type": "access",
        "exp": datetime.datetime.utcnow() + datetime.timedelta(hours=1),
    }, secret, algorithm="HS256")


@pytest.fixture
def hdrs(): return {"Authorization": f"Bearer {_token()}"}


# ---- Green Corridor ------------------------------------------------
def test_corridor_subscriber_crud(hdrs):
    r = httpx.post(f"{BASE}/health-extras/corridor/subscribers", headers=hdrs,
                     json={"kind":"traffic_police","name":"Test Sub",
                            "endpoint_url":"https://httpbin.org/post"}, timeout=10)
    assert r.status_code == 200
    sid = r.json()["id"]
    l = httpx.get(f"{BASE}/health-extras/corridor/subscribers", headers=hdrs, timeout=10)
    assert any(s["id"] == sid for s in l.json()["subscribers"])
    d = httpx.delete(f"{BASE}/health-extras/corridor/subscribers/{sid}", headers=hdrs, timeout=10)
    assert d.status_code == 200


def test_corridor_broadcast_on_advance(hdrs):
    # Create SOS + dispatch + advance to en_route_pickup — should broadcast
    r = httpx.post(f"{BASE}/ambulance/admin/missions/sos", headers=hdrs,
                     json={"caller_name":"CorridorTest","caller_phone":"9990009991",
                            "pickup_lat":8.5241,"pickup_lng":76.9366,
                            "urgency":"emergency","amb_type_pref":"bls"}, timeout=10)
    mid = r.json()["id"]
    n = httpx.get(f"{BASE}/ambulance/admin/missions/{mid}/nearest", headers=hdrs, timeout=10)
    amb = n.json()["candidates"][0]["id"]
    httpx.post(f"{BASE}/ambulance/admin/missions/{mid}/dispatch", headers=hdrs,
                 json={"ambulance_id": amb}, timeout=10)
    # Advance to en_route_hospital — this should fire a corridor broadcast
    httpx.post(f"{BASE}/ambulance/admin/missions/{mid}/advance", headers=hdrs,
                 json={"status":"en_route_hospital"}, timeout=10)
    # Verify a corridor event was recorded
    time.sleep(0.5)
    e = httpx.get(f"{BASE}/health-extras/corridor/events", headers=hdrs, timeout=10)
    assert e.status_code == 200
    events = e.json()["events"]
    assert any(ev.get("mission_no") for ev in events)


# ---- AI Symptom Triage --------------------------------------------
def test_triage_ambulance_escalation():
    # Red-flag symptoms MUST escalate to ambulance
    r = httpx.post(f"{BASE}/me/triage/chat", timeout=30, json={
        "symptoms": "Sudden severe chest pain radiating to left arm with cold sweat and shortness of breath",
        "age": 58, "sex": "male", "duration_hours": 0.5})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["outcome"] in {"ambulance", "er"}
    assert d["disclaimer"]


def test_triage_selfcare_mild():
    r = httpx.post(f"{BASE}/me/triage/chat", timeout=30, json={
        "symptoms": "Mild runny nose since this morning, no fever, feeling ok",
        "age": 30, "duration_hours": 4})
    assert r.status_code == 200
    d = r.json()
    assert d["outcome"] in {"self_care", "consult"}


def test_triage_log_written(hdrs):
    # After the two triage calls above, logs should exist
    r = httpx.get(f"{BASE}/health-extras/triage/logs", headers=hdrs, timeout=10)
    assert r.status_code == 200
    assert r.json()["count"] >= 2
    assert "by_outcome" in r.json()


# ---- Insurance Bridge ---------------------------------------------
def test_insurance_preauth_flow(hdrs):
    r = httpx.post(f"{BASE}/insurance/preauth", headers=hdrs, timeout=10, json={
        "insurer_code":"STAR","policy_no":"P-002","patient_name":"Test",
        "estimated_cost": 15000, "diagnosis":"Fever workup"})
    assert r.status_code == 200
    pid = r.json()["id"]
    assert r.json()["status"] == "submitted"
    d = httpx.post(f"{BASE}/insurance/preauth/{pid}/decision", headers=hdrs, timeout=10,
                     json={"decision":"approved","approved_amount":12000})
    assert d.status_code == 200
    assert d.json()["status"] == "approved"
    assert d.json()["approved_amount"] == 12000


def test_insurance_claim_flow(hdrs):
    r = httpx.post(f"{BASE}/insurance/claims", headers=hdrs, timeout=10, json={
        "insurer_code":"STAR","policy_no":"P-002",
        "invoice_no":"INV-HL-1001","invoice_amount": 15000})
    assert r.status_code == 200
    cid = r.json()["id"]
    assert r.json()["claim_no"].startswith("CLM")
    s = httpx.post(f"{BASE}/insurance/claims/{cid}/status", headers=hdrs, timeout=10,
                     json={"status":"paid","approved_amount":14000,"payment_ref":"UTR-9911"})
    assert s.status_code == 200
    assert s.json()["status"] == "paid"


def test_insurer_scorecard(hdrs):
    r = httpx.get(f"{BASE}/insurance/scorecard", headers=hdrs, timeout=10)
    assert r.status_code == 200
    assert "scorecard" in r.json()


# ---- Fairness Watchdog --------------------------------------------
def test_fairness_dashboard(hdrs):
    r = httpx.get(f"{BASE}/health-extras/fairness/dashboard", headers=hdrs, timeout=10)
    assert r.status_code == 200
    d = r.json()
    for k in ("snapshot", "recent_events", "paused_providers", "generated_at"):
        assert k in d


def test_fairness_run_now(hdrs):
    r = httpx.post(f"{BASE}/health-extras/fairness/run-now", headers=hdrs, timeout=10)
    assert r.status_code == 200
    assert "paused_now" in r.json()


def test_fairness_auto_pause_and_unpause(hdrs):
    """Seed a synthetic partner with high free/priority ratio, run the
    watchdog, verify it was paused, then unpause it."""
    from pymongo import MongoClient
    c = MongoClient(os.environ.get("MONGO_URL") or "mongodb://localhost:27017")
    db = c["test_database"]
    pid = "iter223-partner-test"
    db.service_partners.update_one(
        {"id": pid},
        {"$set": {"id": pid, "tenant_id": "tenant_rescigo_default",
                    "name":"Fairness test", "instabook_paused": False}},
        upsert=True)
    # Seed 10 free-tier bookings with 30-min waits, 5 priority with 5-min waits
    now = datetime.datetime.utcnow().isoformat()
    ops = []
    for i in range(10):
        ops.append({"id": f"free-{i}", "provider_id": pid,
                     "is_instabook": False, "wait_seconds": 1800,
                     "created_at": now, "tenant_id":"tenant_rescigo_default"})
    for i in range(5):
        ops.append({"id": f"pri-{i}", "provider_id": pid,
                     "is_instabook": True, "wait_seconds": 300,
                     "created_at": now, "tenant_id":"tenant_rescigo_default"})
    db.instabook_bookings.delete_many({"provider_id": pid})
    db.instabook_bookings.insert_many(ops)
    # Run watchdog
    r = httpx.post(f"{BASE}/health-extras/fairness/run-now", headers=hdrs, timeout=10)
    assert r.status_code == 200
    # Should have paused this partner (ratio 1800/300 = 6.0)
    fresh = db.service_partners.find_one({"id": pid})
    assert fresh.get("instabook_paused") is True
    # Unpause
    u = httpx.post(f"{BASE}/health-extras/fairness/unpause/{pid}", headers=hdrs, timeout=10)
    assert u.status_code == 200
    fresh2 = db.service_partners.find_one({"id": pid})
    assert fresh2.get("instabook_paused") is False
    # Cleanup
    db.service_partners.delete_one({"id": pid})
    db.instabook_bookings.delete_many({"provider_id": pid})
