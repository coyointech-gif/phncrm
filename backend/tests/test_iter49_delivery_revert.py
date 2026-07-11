"""Iter49: verify clubbing feature reverted.

Covers:
- Removed endpoints return 404
- /staff-app/tasks tasks lack clubbing fields
- /staff-app/deliveries returns enriched challans
- /staff-app/deliveries/{cid}/complete regression (login-only path)
- DB cleanup verified via a stats endpoint (or direct assertion)
"""
import os, requests, pytest

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "https://rescigo-master-panel.preview.emergentagent.com").rstrip("/")
STAFF_PHONE = "9447739059"
STAFF_PW = "Rescigo@123"
DEVICE_ID = "dev-fork-42"


@pytest.fixture(scope="module")
def staff_token():
    r = requests.post(f"{BASE_URL}/api/mobile-auth/password-login", json={
        "user_type": "staff", "identifier": STAFF_PHONE,
        "password": STAFF_PW, "device_id": DEVICE_ID,
    }, timeout=30)
    assert r.status_code == 200, f"login failed: {r.status_code} {r.text}"
    return r.json()["token"]


@pytest.fixture(scope="module")
def s(staff_token):
    ss = requests.Session()
    ss.headers.update({"Authorization": f"Bearer {staff_token}"})
    return ss


# --- Removed clubbing endpoints ------------------------------------------
class TestRemovedEndpoints:
    def _assert_404(self, r):
        assert r.status_code == 404, f"expected 404 got {r.status_code}"

    def test_attach_removed(self, s):
        self._assert_404(s.post(f"{BASE_URL}/api/service-requests/dummy-sr/attach-delivery/dummy-cid"))

    def test_detach_removed(self, s):
        self._assert_404(s.post(f"{BASE_URL}/api/service-requests/dummy-sr/detach-delivery/dummy-cid"))

    def test_clubbing_suggestions_removed(self, s):
        self._assert_404(s.get(f"{BASE_URL}/api/service-requests/dummy-sr/clubbing-suggestions"))

    def test_pending_deliveries_removed(self, s):
        self._assert_404(s.get(f"{BASE_URL}/api/customers/dummy-cid/pending-deliveries"))


# --- staff-app/tasks: no clubbing fields ---------------------------------
class TestTasksNoClubbing:
    def test_tasks_no_attached_delivery_fields(self, s):
        r = s.get(f"{BASE_URL}/api/staff-app/tasks", timeout=30)
        assert r.status_code == 200
        data = r.json()
        # accept either list or {tasks: [..]} envelope
        tasks = data if isinstance(data, list) else data.get("tasks", [])
        for t in tasks:
            assert "attached_delivery_challan_ids" not in t, t
            assert "has_attached_delivery" not in t, t
            assert "attached_deliveries" not in t, t


# --- staff-app/deliveries: assigned challans enriched --------------------
class TestStaffDeliveries:
    def test_deliveries_enriched(self, s):
        r = s.get(f"{BASE_URL}/api/staff-app/deliveries", timeout=30)
        assert r.status_code == 200
        rows = r.json()
        assert isinstance(rows, list)
        assert len(rows) >= 1, "expected at least DC-000004 assigned to sam"
        # Every assigned row should have enrichment keys present (values may be None)
        for row in rows:
            assert row.get("status") == "assigned"
            for k in ("customer_latitude", "customer_longitude",
                      "customer_landmark", "customer_code"):
                assert k in row, f"missing {k} in {row.get('challan_no')}"
        # DC-000004 present
        nums = [r.get("challan_no") for r in rows]
        assert "DC-000004" in nums, f"DC-000004 not found in {nums}"


# --- complete endpoint exists (401/404 without valid data == still routed) -
class TestDeliveryCompleteExists:
    def test_complete_route_exists(self, s):
        # Post to a bogus id -> must be 404 (route exists), not 405 or method-not-allowed
        r = s.post(f"{BASE_URL}/api/staff-app/deliveries/bogus-id/complete", json={})
        assert r.status_code in (400, 404), f"unexpected {r.status_code} {r.text[:200]}"


# --- DB cleanup verification (direct mongo access, in-container) ----------
class TestDBCleanup:
    def test_no_clubbed_non_delivered(self):
        import asyncio
        from motor.motor_asyncio import AsyncIOMotorClient
        from dotenv import load_dotenv
        load_dotenv("/app/backend/.env")

        async def q():
            c = AsyncIOMotorClient(os.environ["MONGO_URL"])
            db = c[os.environ["DB_NAME"]]
            n1 = await db.delivery_challans.count_documents({
                "clubbed_with_sr_id": {"$exists": True, "$ne": None},
                "status": {"$ne": "delivered"},
            })
            n2 = await db.tasks.count_documents({"attached_delivery_challan_ids": {"$exists": True}})
            n3 = await db.tasks.count_documents({"has_attached_delivery": {"$exists": True}})
            return n1, n2, n3
        n1, n2, n3 = asyncio.get_event_loop().run_until_complete(q())
        assert n1 == 0 and n2 == 0 and n3 == 0, (n1, n2, n3)
