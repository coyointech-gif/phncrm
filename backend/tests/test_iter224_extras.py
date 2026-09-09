"""Iter 224 · Corridor Playback · Triage→HSR bridge · Insurance webhook ·
Fairness SMS nudge · 24h cure window."""
import os, sys, datetime, jwt, httpx, pytest, time
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

API = os.environ.get("BACKEND_URL") or "http://localhost:8001"
BASE = f"{API}/api"


def _token():
    secret = os.environ.get("JWT_SECRET") or "a7f3c9e1d4b58f62739e0a4c6b8d5fe2c1a9e7b4d6f3058271e4c9b7d5a3f812"
    return jwt.encode({
        "sub":"ae261b3a-cbc7-4e5b-aee9-cb953598d3e2","email":"x@x",
        "role":"superadmin","tenant_id":"tenant_rescigo_default","type":"access",
        "exp": datetime.datetime.utcnow()+datetime.timedelta(hours=1),
    }, secret, algorithm="HS256")


@pytest.fixture
def hdrs(): return {"Authorization": f"Bearer {_token()}"}


# ---- Corridor playback --------------------------------------------
def test_corridor_playback_shape(hdrs):
    r = httpx.get(f"{BASE}/health-extras/corridor/playback?minutes=60",
                    headers=hdrs, timeout=10)
    assert r.status_code == 200
    d = r.json()
    for k in ("events", "missions", "window"):
        assert k in d
    assert d["window"]["minutes"] == 60


def test_corridor_playback_populated_after_advance(hdrs):
    # Dispatch + advance a mission → playback should include it
    r = httpx.post(f"{BASE}/ambulance/admin/missions/sos", headers=hdrs, timeout=10,
                     json={"caller_name":"PBTest","caller_phone":"9111111000",
                            "pickup_lat":8.5,"pickup_lng":76.9,"urgency":"emergency","amb_type_pref":"bls"})
    mid = r.json()["id"]
    n = httpx.get(f"{BASE}/ambulance/admin/missions/{mid}/nearest", headers=hdrs, timeout=10)
    amb = n.json()["candidates"][0]["id"]
    httpx.post(f"{BASE}/ambulance/admin/missions/{mid}/dispatch", headers=hdrs,
                 json={"ambulance_id": amb}, timeout=10)
    httpx.post(f"{BASE}/ambulance/admin/missions/{mid}/advance", headers=hdrs,
                 json={"status":"en_route_hospital"}, timeout=10)
    time.sleep(0.4)
    pb = httpx.get(f"{BASE}/health-extras/corridor/playback?minutes=5",
                     headers=hdrs, timeout=10)
    assert pb.status_code == 200
    d = pb.json()
    assert len(d["events"]) >= 1
    assert len(d["missions"]) >= 1
    m = d["missions"][0]
    assert "history" in m
    assert "pickup_lat" in m


# ---- Triage → HSR bridge ------------------------------------------
def test_triage_book_now_bridge(hdrs):
    # Trigger a fresh triage call (expected outcome = ambulance)
    r = httpx.post(f"{BASE}/me/triage/chat", timeout=30, json={
        "symptoms":"Sudden severe chest pain radiating to left arm cold sweat",
        "age":60,"sex":"male","duration_hours":0.3})
    assert r.status_code == 200
    # Fetch the triage log id
    lr = httpx.get(f"{BASE}/health-extras/triage/logs?days=1", headers=hdrs, timeout=10)
    tid = lr.json()["logs"][0]["id"]
    outcome = lr.json()["logs"][0]["outcome"]
    assert outcome != "self_care"
    # Convert to HSR
    br = httpx.post(f"{BASE}/me/triage/book-now", timeout=10,
                      json={"triage_id": tid})
    assert br.status_code == 200
    d = br.json()
    assert d["source"] == "ai_triage"
    assert d["triage_id"] == tid
    assert d["urgency"] in {"routine","priority","urgent","emergency"}
    assert "[AI Triage" in d["notes"]
    # Triage log gets converted flag
    lr2 = httpx.get(f"{BASE}/health-extras/triage/logs?days=1", headers=hdrs, timeout=10)
    row = next(x for x in lr2.json()["logs"] if x["id"] == tid)
    assert row.get("converted_to_hsr") == d["id"]


def test_triage_self_care_rejects_book(hdrs):
    from pymongo import MongoClient
    db = MongoClient("mongodb://localhost:27017")["test_database"]
    tid = "self-care-test-log"
    db.triage_logs.update_one(
        {"id": tid},
        {"$set":{"id":tid,"tenant_id":"tenant_rescigo_default",
                   "outcome":"self_care","symptoms":"mild cough",
                   "raw_response":{"reasoning":"nothing serious"}}},
        upsert=True)
    r = httpx.post(f"{BASE}/me/triage/book-now", timeout=10,
                     json={"triage_id": tid})
    assert r.status_code == 400
    db.triage_logs.delete_one({"id": tid})


# ---- Insurance webhook --------------------------------------------
def test_insurance_webhook_preauth_sync(hdrs):
    code = "IterWH1"
    httpx.post(f"{BASE}/insurance/insurers", headers=hdrs, timeout=10,
                 json={"code":code,"name":"Test WH","webhook_secret":"top_secret_v1"})
    pa = httpx.post(f"{BASE}/insurance/preauth", headers=hdrs, timeout=10,
                      json={"insurer_code":code,"policy_no":"P-WH-1",
                             "patient_name":"WH","estimated_cost":5000})
    pano = pa.json()["preauth_no"]
    # Fire webhook with correct secret → should succeed
    r = httpx.post(f"{BASE}/insurance/webhook/{code}", timeout=10,
                     headers={"x-insurer-signature":"top_secret_v1",
                                "Content-Type":"application/json"},
                     json={"event_type":"preauth.decision","preauth_no":pano,
                             "status":"approved","approved_amount":4500})
    assert r.status_code == 200, r.text
    # Wrong secret → 401
    r2 = httpx.post(f"{BASE}/insurance/webhook/{code}", timeout=10,
                      headers={"x-insurer-signature":"bogus",
                                 "Content-Type":"application/json"},
                      json={"event_type":"preauth.decision","preauth_no":pano,
                              "status":"declined"})
    assert r2.status_code == 401


def test_insurance_webhook_claim_sync(hdrs):
    code = "IterWH2"
    httpx.post(f"{BASE}/insurance/insurers", headers=hdrs, timeout=10,
                 json={"code":code,"name":"Test WH2","webhook_secret":"secret2"})
    cl = httpx.post(f"{BASE}/insurance/claims", headers=hdrs, timeout=10,
                      json={"insurer_code":code,"policy_no":"P-WH-2",
                             "invoice_no":"INV-WH-2","invoice_amount":8000})
    cno = cl.json()["claim_no"]
    r = httpx.post(f"{BASE}/insurance/webhook/{code}", timeout=10,
                     headers={"x-insurer-signature":"secret2",
                                "Content-Type":"application/json"},
                     json={"event_type":"claim.status","claim_no":cno,
                             "status":"paid","approved_amount":7800,
                             "payment_ref":"UTR-XYZ-9"})
    assert r.status_code == 200
    # Webhook log endpoint
    log = httpx.get(f"{BASE}/insurance/webhook-log?days=1",
                       headers=hdrs, timeout=10)
    assert log.status_code == 200
    assert any(x.get("claim_no") == cno for x in log.json()["log"])


def test_insurance_webhook_unknown_insurer():
    r = httpx.post(f"{BASE}/insurance/webhook/UNKNOWN_XY", timeout=10,
                     headers={"Content-Type":"application/json"},
                     json={"event_type":"preauth.decision","preauth_no":"x","status":"y"})
    assert r.status_code == 404


# ---- Fairness SMS nudge · 24h cure window -------------------------
def _seed_unfair(pid, ratio_factor=6):
    from pymongo import MongoClient
    db = MongoClient("mongodb://localhost:27017")["test_database"]
    db.service_partners.update_one(
        {"id": pid},
        {"$set":{"id":pid,"tenant_id":"tenant_rescigo_default",
                   "name":"iter224-test","owner_phone":"9990001111",
                   "instabook_paused": False}},
        upsert=True)
    db.instabook_bookings.delete_many({"provider_id": pid})
    now = datetime.datetime.utcnow().isoformat()
    ops = []
    for i in range(10):
        ops.append({"id":f"free-{i}","provider_id":pid,"is_instabook":False,
                     "wait_seconds":300 * ratio_factor,"created_at":now,
                     "tenant_id":"tenant_rescigo_default"})
    for i in range(5):
        ops.append({"id":f"pri-{i}","provider_id":pid,"is_instabook":True,
                     "wait_seconds":300,"created_at":now,
                     "tenant_id":"tenant_rescigo_default"})
    db.instabook_bookings.insert_many(ops)
    return db


def _cleanup(pid):
    from pymongo import MongoClient
    db = MongoClient("mongodb://localhost:27017")["test_database"]
    db.service_partners.delete_one({"id": pid})
    db.instabook_bookings.delete_many({"provider_id": pid})
    db.fairness_nudges.delete_many({"provider_id": pid})
    db.fairness_events.delete_many({"provider_id": pid})
    db.outbound_messages.delete_many({"meta.provider_id": pid})


def test_fairness_nudge_first_run_sends_notice_not_pause(hdrs):
    pid = "iter224-nudge-1"
    db = _seed_unfair(pid)
    try:
        r = httpx.post(f"{BASE}/health-extras/fairness/run-now-v2?cure_hours=24",
                         headers=hdrs, timeout=10)
        assert r.status_code == 200
        c = r.json()
        assert c["notices_sent"] >= 1
        assert c["paused_after_grace"] == 0
        # Partner is NOT paused (grace window in effect)
        p = db.service_partners.find_one({"id": pid})
        assert p.get("instabook_paused") is False
        # Nudge exists with `notice_sent`
        n = db.fairness_nudges.find_one({"provider_id": pid})
        assert n and n["status"] == "notice_sent"
        # WhatsApp message queued
        o = db.outbound_messages.find_one({"meta.provider_id": pid})
        assert o and o["template"] == "fairness_nudge"
        assert o["channel"] == "whatsapp"
    finally:
        _cleanup(pid)


def test_fairness_nudge_pauses_after_grace_expires(hdrs):
    pid = "iter224-nudge-2"
    db = _seed_unfair(pid)
    try:
        # cure_hours=0 collapses the grace window → notice + pause in
        # the same run (thanks to the round-trip logic in run-now).
        r = httpx.post(f"{BASE}/health-extras/fairness/run-now?cure_hours=0",
                         headers=hdrs, timeout=10)
        assert r.status_code == 200
        # Partner IS paused
        p = db.service_partners.find_one({"id": pid})
        assert p.get("instabook_paused") is True
        # Fairness event has action = pause_after_grace
        ev = db.fairness_events.find_one({"provider_id": pid,
                                             "action":"pause_after_grace"})
        assert ev is not None
    finally:
        _cleanup(pid)


def test_fairness_nudge_cures_when_ratio_drops(hdrs):
    pid = "iter224-nudge-3"
    db = _seed_unfair(pid)
    try:
        # First run — nudge issued
        httpx.post(f"{BASE}/health-extras/fairness/run-now-v2?cure_hours=24",
                     headers=hdrs, timeout=10)
        # Clinic rebalances — remove excess free-tier bookings
        db.instabook_bookings.delete_many({"provider_id": pid,
                                              "is_instabook": False})
        # Second run — should cure, not pause
        r = httpx.post(f"{BASE}/health-extras/fairness/run-now-v2?cure_hours=24",
                         headers=hdrs, timeout=10)
        assert r.status_code == 200
        c = r.json()
        assert c["cured"] >= 1
        n = db.fairness_nudges.find_one({"provider_id": pid})
        assert n["status"] == "cured"
        assert "cured_at" in n
    finally:
        _cleanup(pid)


def test_fairness_nudges_list_endpoint(hdrs):
    r = httpx.get(f"{BASE}/health-extras/fairness/nudges",
                    headers=hdrs, timeout=10)
    assert r.status_code == 200
    assert "nudges" in r.json()
