# Iter 272 · SR form server-side customer search + AI analytics loop-stall fix (regression)
import os
import time
import threading
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
MANJU = "8769131f-db26-4a8c-b8e3-564634ef5e17"


@pytest.fixture(scope="module")
def s():
    tok = open("/tmp/sa.tok").read().strip()
    x = requests.Session()
    x.headers.update({"Authorization": f"Bearer {tok}", "Content-Type": "application/json"})
    return x


# --- Customer search (used by SR form) ---
@pytest.mark.parametrize("q", ["manju", "9019069059", "TH26D0001", "MANJU"])
def test_customer_search(s, q):
    r = s.get(f"{BASE_URL}/api/customers", params={"q": q, "limit": 30, "sort_by": "name"}, timeout=20)
    assert r.status_code == 200
    data = r.json()
    assert isinstance(data, list) and len(data) <= 30
    assert MANJU in [c["id"] for c in data]
    assert all("_id" not in c for c in data)


def test_customer_search_limit_honoured(s):
    r = s.get(f"{BASE_URL}/api/customers", params={"q": "a", "limit": 30}, timeout=20)
    assert r.status_code == 200
    assert len(r.json()) <= 30


def test_customer_search_no_match(s):
    r = s.get(f"{BASE_URL}/api/customers", params={"q": "zzqqxx_nomatch_TEST", "limit": 30}, timeout=20)
    assert r.status_code == 200 and r.json() == []


def test_customer_search_regex_special_chars(s):
    r = s.get(f"{BASE_URL}/api/customers", params={"q": "(manju", "limit": 30}, timeout=20)
    assert r.status_code in (200,), r.text


# --- SR helper endpoints ---
def test_waste_categories(s):
    r = s.get(f"{BASE_URL}/api/service-request-helpers/waste-categories", timeout=20)
    assert r.status_code == 200 and len(r.json()) > 0


def test_charges_and_packages(s):
    assert s.get(f"{BASE_URL}/api/charges", timeout=20).status_code == 200
    r = s.get(f"{BASE_URL}/api/service-request-helpers/packages", params={"service_category_type": "home_service"}, timeout=20)
    assert r.status_code == 200 and isinstance(r.json(), list)


def test_autofill(s):
    r = s.get(f"{BASE_URL}/api/service-requests-autofill/{MANJU}", timeout=20)
    assert r.status_code == 200


# --- AI analytics ---
@pytest.mark.parametrize("period", ["30d", "90d", "1y", "all"])
def test_ai_analytics_periods(s, period):
    r = s.get(f"{BASE_URL}/api/customers/{MANJU}/ai-analytics", params={"period": period}, timeout=60)
    assert r.status_code == 200, r.text
    d = r.json()
    for k in ("health", "service", "hygiene", "health_services", "spending", "staff", "tickets", "engagement", "upcoming", "records"):
        assert k in d
    for k in ("active_days", "top_screens", "minutes_by_screen", "quality"):
        assert k in d["engagement"]


def test_ai_analytics_custom(s):
    r = s.get(f"{BASE_URL}/api/customers/{MANJU}/ai-analytics",
              params={"period": "custom", "date_from": "2025-01-01", "date_to": "2026-12-31"}, timeout=60)
    assert r.status_code == 200
    assert r.json()["period"]["from"] == "2025-01-01"


def test_ai_analytics_custom_missing_start(s):
    r = s.get(f"{BASE_URL}/api/customers/{MANJU}/ai-analytics", params={"period": "custom"}, timeout=30)
    assert r.status_code == 400


def test_no_loop_stall_parallel_zones(s):
    """While (uncached) AI analytics runs, /api/zones must answer fast."""
    res = {}

    def heavy():
        t = time.time()
        rr = s.get(f"{BASE_URL}/api/customers/{MANJU}/ai-analytics",
                   params={"period": "custom", "date_from": "2020-01-0%d" % (int(time.time()) % 9 + 1)}, timeout=60)
        res["heavy"] = (rr.status_code, time.time() - t)

    th = threading.Thread(target=heavy)
    th.start()
    time.sleep(0.1)
    t0 = time.time()
    z = s.get(f"{BASE_URL}/api/zones", timeout=20)
    zt = time.time() - t0
    th.join()
    print("zones", zt, "heavy", res)
    assert z.status_code == 200
    assert zt < 3.0
    assert res["heavy"][0] == 200
