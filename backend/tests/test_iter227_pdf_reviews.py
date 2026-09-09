"""Iter 227 · Payout PDF · Review WhatsApp cron."""
import os, sys, datetime, jwt, httpx, pytest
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


def test_payout_pdf_statement(hdrs):
    """Seed a payout row and download the PDF."""
    from pymongo import MongoClient
    dbm = MongoClient("mongodb://localhost:27017")["test_database"]
    pid = "iter227pdf-po"
    dbm.provider_payouts.update_one(
        {"id": pid},
        {"$set":{"id":pid,"run_id":"iter227pdf-run",
                   "tenant_id":"tenant_rescigo_default",
                   "provider_id":"iter227pdf-prov","provider_name":"PDF Test Clinic",
                   "gross":10000.0,"commission":1200.0,"tds":24.0,"gst":216.0,
                   "net_payable":8776.0,"from_date":"2026-01-01","to_date":"2026-01-31",
                   "hsr_count":12,"status":"queued",
                   "created_at":datetime.datetime.utcnow().isoformat()}},
        upsert=True)
    try:
        r = httpx.get(
            f"{BASE}/health-services/payouts/runs/iter227pdf-run/partner/iter227pdf-prov/pdf",
            headers=hdrs, timeout=10)
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("application/pdf")
        assert r.content.startswith(b"%PDF")
        assert len(r.content) > 1000
        assert "attachment" in r.headers.get("content-disposition","")
    finally:
        dbm.provider_payouts.delete_one({"id": pid})


def test_payout_pdf_404(hdrs):
    r = httpx.get(f"{BASE}/health-services/payouts/runs/nope/partner/nope/pdf",
                    headers=hdrs, timeout=10)
    assert r.status_code == 404


def test_review_prompt_cron_queues_whatsapp(hdrs):
    """Seed an HSR completed 3h ago → run-now → WhatsApp queued + HSR flagged."""
    from pymongo import MongoClient
    dbm = MongoClient("mongodb://localhost:27017")["test_database"]
    hid = "iter227rev-hsr"
    comp = (datetime.datetime.utcnow() - datetime.timedelta(hours=3)).isoformat()
    dbm.health_service_requests.delete_one({"id": hid})
    dbm.outbound_messages.delete_many({"meta.hsr_id": hid})
    dbm.health_service_requests.insert_one({
        "id": hid, "tenant_id":"tenant_rescigo_default",
        "status":"completed","completed_at":comp,
        "customer_phone":"9990001111","customer_name":"Rev Test",
        "service_name":"GP Consult","provider_id":"p1"})
    try:
        r = httpx.post(f"{BASE}/health-services/reviews/prompts/run-now",
                          headers=hdrs, timeout=10)
        assert r.status_code == 200
        # queued >= 1 for our seeded HSR (may be more if others exist)
        assert r.json()["queued"] >= 1
        # WhatsApp message with one-tap URL was written
        m = dbm.outbound_messages.find_one({"meta.hsr_id": hid})
        assert m is not None
        assert m["channel"] == "whatsapp"
        assert m["template"] == "review_prompt"
        assert f"/me/reviews?hsr={hid}" in m["body"]
        # HSR flagged so a second run won't duplicate
        fresh = dbm.health_service_requests.find_one({"id": hid})
        assert fresh.get("review_prompt_sent_at")
        # Second run — no dupe for this HSR
        r2 = httpx.post(f"{BASE}/health-services/reviews/prompts/run-now",
                           headers=hdrs, timeout=10)
        assert r2.status_code == 200
        assert dbm.outbound_messages.count_documents({"meta.hsr_id": hid}) == 1
    finally:
        dbm.health_service_requests.delete_one({"id": hid})
        dbm.outbound_messages.delete_many({"meta.hsr_id": hid})


def test_review_prompt_log_endpoint(hdrs):
    r = httpx.get(f"{BASE}/health-services/reviews/prompts/log?days=3",
                    headers=hdrs, timeout=10)
    assert r.status_code == 200
    assert "log" in r.json() and "count" in r.json()


def test_review_prompt_skips_recent_hsrs(hdrs):
    """HSR completed 30 min ago (too fresh) is NOT prompted yet."""
    from pymongo import MongoClient
    dbm = MongoClient("mongodb://localhost:27017")["test_database"]
    hid = "iter227rev-fresh"
    comp = (datetime.datetime.utcnow() - datetime.timedelta(minutes=30)).isoformat()
    dbm.health_service_requests.insert_one({
        "id": hid, "tenant_id":"tenant_rescigo_default",
        "status":"completed","completed_at":comp,
        "customer_phone":"9990002222"})
    try:
        httpx.post(f"{BASE}/health-services/reviews/prompts/run-now",
                     headers=hdrs, timeout=10)
        m = dbm.outbound_messages.find_one({"meta.hsr_id": hid})
        assert m is None
        fresh = dbm.health_service_requests.find_one({"id": hid})
        assert "review_prompt_sent_at" not in fresh
    finally:
        dbm.health_service_requests.delete_one({"id": hid})
