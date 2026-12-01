"""Iter 309 — ChatGPT Live Access: admin key CRUD (superadmin only), read-only /gpt/v1/* data API, audit, openapi."""
import os
import sys
import time

import pytest
import requests

sys.path.insert(0, "/app/backend")
from dotenv import load_dotenv  # noqa: E402

load_dotenv("/app/backend/.env")
load_dotenv("/app/frontend/.env")

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
SUPER_ID = "ae261b3a-cbc7-4e5b-aee9-cb953598d3e2"
MANAGER_ID = "a0c632c2-14df-4c83-8eec-261c2bd0019d"
TID = "tenant_rescigo_default"
CUST_CODE = "TH26D0001"
CUST_ID = "8769131f-db26-4a8c-b8e3-564634ef5e17"
CREATED = []


def _tok(uid, email, role):
    from core import create_access_token
    return create_access_token(uid, email, role, TID)


@pytest.fixture(scope="module")
def sa():
    s = requests.Session()
    s.headers["Authorization"] = f"Bearer {_tok(SUPER_ID, 'hello.reactdm@gmail.com', 'superadmin')}"
    yield s
    for kid in CREATED:  # revoke every key we made
        s.delete(f"{API}/admin/gpt-keys/{kid}")


@pytest.fixture(scope="module")
def mgr():
    s = requests.Session()
    s.headers["Authorization"] = f"Bearer {_tok(MANAGER_ID, 'manager@rescigo.health', 'manager')}"
    return s


@pytest.fixture(scope="module")
def key(sa):
    r = sa.post(f"{API}/admin/gpt-keys", json={"name": "TEST_iter309_key"})
    assert r.status_code == 200, r.text
    d = r.json()
    CREATED.append(d["id"])
    return d


def g(raw, path, **params):
    return requests.get(f"{API}/gpt/v1{path}", headers={"Authorization": f"Bearer {raw}"}, params=params)


# ---- Admin key management ----
class TestAdminKeys:
    def test_create_returns_raw_once(self, key):
        assert key["key"].startswith("rsg_gpt_") and len(key["key"]) > 30
        assert "key_hash" not in key and key["name"] == "TEST_iter309_key"
        assert key["use_count"] == 0 and key["revoked_at"] is None
        assert key["prefix"] == key["key"][:14]

    def test_list_hides_key(self, sa, key):
        r = sa.get(f"{API}/admin/gpt-keys")
        assert r.status_code == 200
        rows = r.json()
        row = next(x for x in rows if x["id"] == key["id"])
        assert "key" not in row and "key_hash" not in row and "_id" not in row
        assert all("key_hash" not in x and "key" not in x for x in rows)

    def test_name_validation(self, sa):
        assert sa.post(f"{API}/admin/gpt-keys", json={"name": ""}).status_code == 422
        assert sa.post(f"{API}/admin/gpt-keys", json={"name": "x" * 61}).status_code == 422

    def test_manager_403(self, mgr, key):
        assert mgr.get(f"{API}/admin/gpt-keys").status_code == 403
        assert mgr.post(f"{API}/admin/gpt-keys", json={"name": "TEST_x"}).status_code == 403
        assert mgr.delete(f"{API}/admin/gpt-keys/{key['id']}").status_code == 403

    def test_no_auth(self):
        assert requests.get(f"{API}/admin/gpt-keys").status_code in (401, 403)

    def test_revoke_unknown_404(self, sa):
        assert sa.delete(f"{API}/admin/gpt-keys/does-not-exist").status_code == 404


# ---- GPT auth ----
class TestGptAuth:
    def test_missing_key_401(self):
        assert requests.get(f"{API}/gpt/v1/summary").status_code == 401

    def test_wrong_key_401(self):
        assert g("rsg_gpt_wrong", "/summary").status_code == 401

    def test_admin_jwt_not_accepted(self, sa):
        assert requests.get(f"{API}/gpt/v1/summary", headers=dict(sa.headers)).status_code == 401

    def test_write_methods_405(self, key):
        h = {"Authorization": f"Bearer {key['key']}"}
        for m in ("post", "put", "delete", "patch"):
            for p in ("/summary", "/customers", "/dues", "/tickets", f"/customers/{CUST_CODE}/history"):
                r = getattr(requests, m)(f"{API}/gpt/v1{p}", headers=h, json={})
                assert r.status_code == 405, (m, p, r.status_code)


# ---- Read-only data endpoints ----
class TestGptData:
    def test_summary(self, key):
        r = g(key["key"], "/summary")
        assert r.status_code == 200, r.text
        d = r.json()
        assert "as_of" in d and "srs_pending_now" in d and "drafts_waiting_verification" in d
        r2 = g(key["key"], "/summary", date="2026-12-01")
        assert r2.status_code == 200, r2.text
        assert g(key["key"], "/summary", date="01-12-2026").status_code == 400

    def test_customers(self, key):
        r = g(key["key"], "/customers", q=CUST_CODE)
        assert r.status_code == 200, r.text
        rows = r.json()
        assert any(x["id"] == CUST_ID for x in rows)
        assert all("outstanding" in x and "unpaid_invoices" in x for x in rows)
        assert g(key["key"], "/customers", q="a").status_code == 422
        assert g(key["key"], "/customers", q=".*").status_code == 200  # regex escaped

    def test_history_by_code_and_id(self, key):
        for cid in (CUST_CODE, CUST_ID):
            r = g(key["key"], f"/customers/{cid}/history")
            assert r.status_code == 200, r.text
            d = r.json()
            assert d["customer"]["id"] == CUST_ID
            for k in ("outstanding", "invoices", "service_requests", "payments"):
                assert k in d
        assert g(key["key"], "/customers/NOPE/history").status_code == 404

    def test_dues(self, key):
        r = g(key["key"], "/dues", min_amount=1, limit=5)
        assert r.status_code == 200, r.text
        rows = r.json()
        assert len(rows) <= 5
        outs = [x["outstanding"] for x in rows]
        assert outs == sorted(outs, reverse=True) and all(o >= 1 for o in outs)
        assert g(key["key"], "/dues", limit=51).status_code == 422

    def test_service_requests(self, key):
        r = g(key["key"], "/service-requests", status="new", limit=5)
        assert r.status_code == 200, r.text
        d = r.json()
        assert "total_matching" in d and len(d["items"]) <= 5
        assert all(x["status"] == "NEW" for x in d["items"])
        assert g(key["key"], "/service-requests").json()["items"] is not None
        assert all(x["status"] != "DELETED" for x in g(key["key"], "/service-requests", limit=50).json()["items"])
        assert g(key["key"], "/service-requests", date="2026-12-01").status_code == 200
        assert g(key["key"], "/service-requests", date="bad").status_code == 400
        assert g(key["key"], "/service-requests", limit=51).status_code == 422
        assert g(key["key"], "/service-requests", priority="high").status_code == 200
        assert g(key["key"], "/service-requests", request_no="sr-nope").json()["total_matching"] == 0

    def test_staff_performance(self, key):
        r = g(key["key"], "/staff-performance", date_from="2026-11-01", date_to="2026-12-31")
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["service_date_from"] == "2026-11-01" and d["service_date_to"] == "2026-12-31"
        assert isinstance(d["staff"], list)
        assert g(key["key"], "/staff-performance").status_code == 200
        assert g(key["key"], "/staff-performance", date_from="2026/11/01").status_code == 400

    def test_tickets(self, key):
        r = g(key["key"], "/tickets", older_than_days=0, limit=10)
        assert r.status_code == 200, r.text
        d = r.json()
        assert all(x["status"] not in ("closed", "resolved") for x in d["items"])
        assert g(key["key"], "/tickets", older_than_days=30).status_code == 200
        assert g(key["key"], "/tickets", limit=51).status_code == 422
        assert g(key["key"], "/tickets", older_than_days=-1).status_code == 422


# ---- Usage tracking + audit ----
class TestUsageAudit:
    def test_use_count_and_audit(self, sa, key):
        before = next(x for x in sa.get(f"{API}/admin/gpt-keys").json() if x["id"] == key["id"])
        assert g(key["key"], "/summary").status_code == 200
        assert g(key["key"], "/dues").status_code == 200
        after = next(x for x in sa.get(f"{API}/admin/gpt-keys").json() if x["id"] == key["id"])
        assert after["use_count"] == before["use_count"] + 2
        assert after["last_used_at"]

        import asyncio
        from motor.motor_asyncio import AsyncIOMotorClient
        async def q():
            db = AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
            return await db.audit_logs.count_documents({"action": "gpt.read", "user_id": "gpt:TEST_iter309_key"})
        n = asyncio.run(q())
        assert n >= 2, n


# ---- OpenAPI schema ----
class TestOpenAPI:
    def test_schema_public(self):
        r = requests.get(f"{API}/gpt/v1/openapi.json")
        assert r.status_code == 200
        d = r.json()
        assert d["openapi"] == "3.1.0"
        assert d["servers"][0]["url"].startswith("https://")
        assert len(d["paths"]) == 7
        ops = {v["get"]["operationId"] for v in d["paths"].values()}
        assert ops == {"getDailySummary", "searchCustomers", "getCustomerHistory", "listOutstandingDues",
                       "listServiceRequests", "getStaffPerformance", "listOpenTickets"}
        assert d["components"]["securitySchemes"]["bearerAuth"]["scheme"] == "bearer"
        assert d["security"] == [{"bearerAuth": []}]
        hist = d["paths"]["/api/gpt/v1/customers/{cid}/history"]["get"]["parameters"]
        assert hist[0]["in"] == "path" and hist[0]["required"] is True
        dues = {p["name"]: p for p in d["paths"]["/api/gpt/v1/dues"]["get"]["parameters"]}
        assert dues["limit"]["schema"]["type"] == "integer" and dues["min_amount"]["schema"]["type"] == "number"


# ---- Revocation (run last) ----
class TestZRevoke:
    def test_revoke_cuts_access(self, sa, key):
        r = sa.delete(f"{API}/admin/gpt-keys/{key['id']}")
        assert r.status_code == 200 and r.json()["revoked"] is True
        assert g(key["key"], "/summary").status_code == 401
        row = next(x for x in sa.get(f"{API}/admin/gpt-keys").json() if x["id"] == key["id"])
        assert row["revoked_at"]
        assert sa.delete(f"{API}/admin/gpt-keys/{key['id']}").status_code == 404
