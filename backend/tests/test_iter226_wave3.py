"""Iter 226 · Wave 3 kickoff: ABDM · Payouts · Adverse Events · Reviews & NPS."""
import os, sys, datetime, uuid, jwt, httpx, pytest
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


# ---- ABDM / ABHA -------------------------------------------------
def test_abha_link_and_push(hdrs):
    cid = f"iter226-cust-{uuid.uuid4().hex[:6]}"
    r = httpx.post(f"{BASE}/health-services/abdm/link", headers=hdrs, timeout=10,
                     json={"customer_id":cid,"abha_id":"12-3456-7890-1234"})
    assert r.status_code == 200
    d = r.json()
    assert d["abha_id_norm"] == "12345678901234"
    assert d["status"] == "active"
    # Bad format
    b = httpx.post(f"{BASE}/health-services/abdm/link", headers=hdrs, timeout=10,
                     json={"customer_id":cid,"abha_id":"bad"})
    assert b.status_code == 400
    # Push allowed doc type
    p = httpx.post(f"{BASE}/health-services/abdm/push", headers=hdrs, timeout=10,
                     json={"customer_id":cid,"doc_type":"Prescription",
                            "display":"Test Rx"})
    assert p.status_code == 200
    assert p.json()["status"] == "queued"
    # Push blocked type
    b2 = httpx.post(f"{BASE}/health-services/abdm/push", headers=hdrs, timeout=10,
                      json={"customer_id":cid,"doc_type":"DischargeSummary"})
    assert b2.status_code == 403


def test_abha_push_no_link(hdrs):
    r = httpx.post(f"{BASE}/health-services/abdm/push", headers=hdrs, timeout=10,
                     json={"customer_id":"nonexistent","doc_type":"Prescription"})
    assert r.status_code == 400


# ---- Payouts -----------------------------------------------------
def test_payouts_preview_and_run(hdrs):
    today = datetime.date.today().isoformat()
    week_ago = (datetime.date.today() - datetime.timedelta(days=7)).isoformat()
    r = httpx.post(f"{BASE}/health-services/payouts/preview", headers=hdrs, timeout=10,
                     json={"from_date":week_ago,"to_date":today})
    assert r.status_code == 200
    assert "rows" in r.json()
    # Run
    run = httpx.post(f"{BASE}/health-services/payouts/run", headers=hdrs, timeout=10,
                       json={"from_date":week_ago,"to_date":today})
    assert run.status_code == 200
    run_id = run.json()["run_id"]
    # List runs — includes the new one (only if the run created rows;
    # aggregation groups by run_id from `provider_payouts`, which is
    # empty when no completed HSRs exist).
    if run.json()["rows"] > 0:
        lst = httpx.get(f"{BASE}/health-services/payouts/runs?days=30", headers=hdrs, timeout=10)
        assert any(r["_id"] == run_id for r in lst.json()["runs"])
        one = httpx.get(f"{BASE}/health-services/payouts/runs/{run_id}", headers=hdrs, timeout=10)
        assert one.status_code == 200


def test_payout_mark(hdrs):
    """Mark a manually-created payout row as processed."""
    from pymongo import MongoClient
    db = MongoClient("mongodb://localhost:27017")["test_database"]
    pid = f"iter226-po-{uuid.uuid4().hex[:6]}"
    db.provider_payouts.insert_one({"id":pid,"run_id":"testrun",
        "tenant_id":"tenant_rescigo_default","status":"queued",
        "provider_id":"p1","gross":1000,"net_payable":800,
        "created_at": datetime.datetime.utcnow().isoformat()})
    r = httpx.post(f"{BASE}/health-services/payouts/mark", headers=hdrs, timeout=10,
                     json={"payout_id":pid,"status":"processed",
                            "razorpay_transfer_id":"rtx_test_1","note":"paid"})
    assert r.status_code == 200
    assert r.json()["status"] == "processed"
    assert r.json()["razorpay_transfer_id"] == "rtx_test_1"
    db.provider_payouts.delete_one({"id": pid})


# ---- Adverse events ---------------------------------------------
def test_adverse_event_lifecycle(hdrs):
    r = httpx.post(f"{BASE}/health-services/adverse-events", headers=hdrs, timeout=10,
                     json={"event_at": datetime.datetime.utcnow().isoformat(),
                            "severity":"moderate","description":"Wrong medication given"})
    assert r.status_code == 200
    d = r.json()
    assert d["ae_no"].startswith("AE")
    assert d["status"] == "reported"
    aid = d["id"]
    # Update through the pipeline
    for st, extra in [("under_review", {}),
                        ("rca_done", {"root_cause":"labelling error"}),
                        ("action_taken", {"corrective_action":"double-check protocol"}),
                        ("closed", {"medical_officer_note":"closed by MO"})]:
        u = httpx.patch(f"{BASE}/health-services/adverse-events/{aid}",
                          headers=hdrs, timeout=10,
                          json={"status":st, **extra})
        assert u.status_code == 200
        assert u.json()["status"] == st
    lst = httpx.get(f"{BASE}/health-services/adverse-events?days=1", headers=hdrs, timeout=10)
    assert lst.status_code == 200
    assert lst.json()["by_status"].get("closed", 0) >= 1


# ---- Reviews & NPS ----------------------------------------------
def test_review_low_rating_auto_ticket():
    r = httpx.post(f"{BASE}/me/reviews", timeout=10, json={
        "rating":1,"provider_id":"p_low","customer_name":"Angry",
        "comment":"Service was awful"})
    assert r.status_code == 200
    assert r.json()["auto_ticket_id"] is not None


def test_review_high_no_ticket():
    r = httpx.post(f"{BASE}/me/reviews", timeout=10, json={
        "rating":5,"provider_id":"p_high","nps":10,"comment":"Loved it"})
    assert r.status_code == 200
    assert r.json()["auto_ticket_id"] is None


def test_reviews_list_with_nps(hdrs):
    # Seed a spread
    for rating, nps in [(5,10),(5,9),(4,8),(3,6),(1,2)]:
        httpx.post(f"{BASE}/me/reviews", timeout=10, json={
            "rating":rating,"nps":nps,"provider_id":"p_nps_test"})
    lst = httpx.get(f"{BASE}/health-services/reviews?days=1&provider_id=p_nps_test",
                      headers=hdrs, timeout=10)
    assert lst.status_code == 200
    d = lst.json()
    assert d["count"] >= 5
    assert d["distribution"].get(5) or d["distribution"].get("5")
    assert d["nps"] is not None   # some responses had NPS


def test_reviews_leaderboard(hdrs):
    r = httpx.get(f"{BASE}/health-services/reviews/leaderboard?days=1",
                    headers=hdrs, timeout=10)
    assert r.status_code == 200
    assert "leaderboard" in r.json()


def test_review_tickets_close(hdrs):
    # Create a low-rating review → ticket
    r = httpx.post(f"{BASE}/me/reviews", timeout=10, json={
        "rating":2,"provider_id":"p_close_test","comment":"meh"})
    tid = r.json()["auto_ticket_id"]
    lst = httpx.get(f"{BASE}/health-services/reviews/tickets?status=open",
                      headers=hdrs, timeout=10)
    assert any(t["id"] == tid for t in lst.json()["tickets"])
    # Close
    c = httpx.patch(f"{BASE}/health-services/reviews/tickets/{tid}?note=Resolved",
                      headers=hdrs, timeout=10)
    assert c.status_code == 200
