"""Iter 183 — Ops SR inbox: customer fixed assignment names in payload."""
import json
import os
import subprocess

import pytest
import requests
from dotenv import dotenv_values

fe = dotenv_values("/app/frontend/.env")
BASE_URL = (os.environ.get("REACT_APP_BACKEND_URL")
            or fe.get("REACT_APP_BACKEND_URL")).rstrip("/")


@pytest.fixture(scope="module")
def token():
    out = subprocess.run(["python", "/app/test_reports/iter179_seed.py", "token"],
                         capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr[-500:]
    return json.loads(out.stdout)["token"]


@pytest.fixture(scope="module")
def client(token):
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {token}"})
    return s


@pytest.fixture(scope="module")
def inbox(client):
    r = client.get(f"{BASE_URL}/api/operations/sr-inbox?view=week", timeout=120)
    assert r.status_code == 200, f"{r.status_code}: {r.text[:400]}"
    return r.json()


def _rows(payload):
    rows = []
    for d in payload.get("days", []):
        rows.extend(d.get("requests", []))
    return rows


class TestSrInboxAssignment:
    def test_status_and_shape(self, inbox):
        assert isinstance(inbox.get("days"), list)
        # NOTE: must match the JSON key exactly — plain "_id" also
        # matches legitimate keys such as "customer_id"/"tenant_id".
        assert '"_id"' not in json.dumps(inbox)

    def test_new_keys_present_on_every_row(self, inbox):
        rows = _rows(inbox)
        if not rows:
            pytest.skip("no customer-app SRs in current week window")
        for r in rows:
            assert "responsible_field_staff_name" in r, r.get("id")
            assert "responsible_office_staff_name" in r, r.get("id")

    def test_existing_keys_regression(self, inbox):
        rows = _rows(inbox)
        if not rows:
            pytest.skip("no rows")
        for key in ("id", "request_no", "customer_id", "customer_name",
                    "priority", "status", "nearby_agents", "weather",
                    "delay", "is_on_premises", "customer_location"):
            assert key in rows[0], key

    def test_assignment_matches_customer_profile(self, inbox, client):
        """Rows with a name must match the customer doc value."""
        import asyncio
        from motor.motor_asyncio import AsyncIOMotorClient
        from dotenv import dotenv_values as dv
        be = dv("/app/backend/.env")

        async def _check():
            mc = AsyncIOMotorClient(be["MONGO_URL"])
            db = mc[be["DB_NAME"]]
            rows = _rows(inbox)
            checked = 0
            for r in rows:
                c = await db.customers.find_one(
                    {"id": r["customer_id"]},
                    {"_id": 0, "responsible_field_staff_name": 1,
                     "responsible_office_staff_name": 1})
                if not c:
                    continue
                assert r["responsible_field_staff_name"] == c.get(
                    "responsible_field_staff_name"), r["customer_id"]
                assert r["responsible_office_staff_name"] == c.get(
                    "responsible_office_staff_name"), r["customer_id"]
                checked += 1
            mc.close()
            return checked

        checked = asyncio.get_event_loop().run_until_complete(_check()) \
            if False else asyncio.run(_check())
        if checked == 0:
            pytest.skip("no matching customers found")

    def test_seeded_customer_assignment_surfaces(self, client):
        """Seed an SR for a customer with assignment set and verify payload."""
        import asyncio
        from motor.motor_asyncio import AsyncIOMotorClient
        from dotenv import dotenv_values as dv
        from datetime import date, datetime, timezone
        import uuid
        be = dv("/app/backend/.env")
        sr_id = f"TEST-ITER183-{uuid.uuid4().hex[:8]}"

        async def _seed():
            mc = AsyncIOMotorClient(be["MONGO_URL"])
            db = mc[be["DB_NAME"]]
            cust = await db.customers.find_one(
                {"responsible_field_staff_name": {"$nin": [None, ""]}},
                {"_id": 0, "id": 1, "tenant_id": 1, "name": 1, "phone": 1,
                 "responsible_field_staff_name": 1,
                 "responsible_office_staff_name": 1})
            if not cust:
                mc.close()
                return None, None
            await db.service_requests.insert_one({
                "id": sr_id, "request_no": sr_id,
                "tenant_id": cust["tenant_id"], "source": "customer_app",
                "customer_id": cust["id"], "customer_name": cust.get("name"),
                "customer_phone": cust.get("phone"),
                "service_category": "TEST", "description": "iter183 test",
                "priority": "NORMAL", "status": "NEW",
                "preferred_date": date.today().isoformat(),
                "created_at": datetime.now(timezone.utc).isoformat(),
                "deleted_at": None,
            })
            mc.close()
            return cust, sr_id

        async def _cleanup():
            mc = AsyncIOMotorClient(be["MONGO_URL"])
            db = mc[be["DB_NAME"]]
            await db.service_requests.delete_one({"id": sr_id})
            mc.close()

        cust, sid = asyncio.run(_seed())
        if not cust:
            pytest.skip("no customer with responsible_field_staff_name")
        try:
            r = client.get(f"{BASE_URL}/api/operations/sr-inbox?view=today",
                           timeout=180)
            assert r.status_code == 200, r.text[:300]
            row = next((x for x in _rows(r.json()) if x["id"] == sid), None)
            assert row is not None, "seeded SR not returned by inbox"
            assert row["responsible_field_staff_name"] == \
                cust["responsible_field_staff_name"]
            assert row["responsible_office_staff_name"] == \
                cust.get("responsible_office_staff_name")
        finally:
            asyncio.run(_cleanup())

    def test_unauthenticated_rejected(self):
        r = requests.get(f"{BASE_URL}/api/operations/sr-inbox?view=week",
                         timeout=60)
        assert r.status_code in (401, 403), r.status_code
