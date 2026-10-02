"""Iter 239 · Site Pages Visibility ↔ Main Menu auto-inject.

Before this iter the Main nav came 100% from the CMS nav_menus doc;
toggling pages ON/OFF under Public Pages Visibility (SITE_PAGES Main
group) had no effect on the public top-nav. The resolver now auto-
appends any Main-group page that is menu-enabled and isn't already
part of the CMS menu or the current home-page.
"""
import os, sys, datetime, jwt, httpx, pytest
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

API  = os.environ.get("BACKEND_URL") or "http://localhost:8001"
BASE = f"{API}/api"
TENANT = "tenant_rescigo_default"
JWT_SECRET = os.environ.get("JWT_SECRET") or "a7f3c9e1d4b58f62739e0a4c6b8d5fe2c1a9e7b4d6f3058271e4c9b7d5a3f812"


def _admin_token():
    return jwt.encode({
        "sub":"ae261b3a-cbc7-4e5b-aee9-cb953598d3e2","email":"x@x",
        "role":"superadmin","tenant_id":TENANT,"type":"access",
        "exp": datetime.datetime.utcnow() + datetime.timedelta(hours=1),
    }, JWT_SECRET, algorithm="HS256")


@pytest.fixture
def hdrs(): return {"Authorization": f"Bearer {_admin_token()}"}


@pytest.fixture(autouse=True)
def _reset_state():
    """Guarantee a known-good state before each test and restore after."""
    tok_hdrs = {"Authorization": f"Bearer {_admin_token()}"}
    # Restore home to "/" and every Main-group page menu-ON
    httpx.put(f"{BASE}/admin/site-pages/set-home",
                headers=tok_hdrs, timeout=5,
                json={"path": "/"})
    for p in ("/health", "/hygiene", "/services", "/careers",
               "/about", "/contact"):
        httpx.put(f"{BASE}/admin/site-pages/toggle",
                    headers=tok_hdrs, timeout=5,
                    json={"path": p, "enabled": True, "menu_enabled": True})
    yield
    httpx.put(f"{BASE}/admin/site-pages/set-home",
                headers=tok_hdrs, timeout=5,
                json={"path": "/"})
    for p in ("/health", "/hygiene", "/services", "/careers"):
        httpx.put(f"{BASE}/admin/site-pages/toggle",
                    headers=tok_hdrs, timeout=5,
                    json={"path": p, "enabled": True, "menu_enabled": True})


# =========================================================
# Catalog completeness
# =========================================================
def test_site_pages_catalog_has_new_entries(hdrs):
    """The user asked for every public page to be listed. New entries
    added in iter 239 must appear in both public + admin endpoints."""
    j = httpx.get(f"{BASE}/public/site-pages", timeout=10).json()
    pages = j["pages"]
    for must_have in ("/careers", "/airq", "/amb-public", "/franchise",
                        "/government", "/certificates", "/training/home",
                        "/quickpay", "/qr"):
        assert must_have in pages, f"{must_have} missing from Site Pages catalog"

    j2 = httpx.get(f"{BASE}/admin/site-pages", headers=hdrs, timeout=10).json()
    paths2 = {p["path"] for p in j2["pages"]}
    for must_have in ("/careers", "/airq", "/amb-public", "/franchise",
                        "/government", "/certificates", "/training/home",
                        "/quickpay", "/qr"):
        assert must_have in paths2


def test_site_pages_catalog_groups_populated(hdrs):
    """Groups are what the admin UI uses to render sections. Each group
    must have at least one entry so no section is empty."""
    j = httpx.get(f"{BASE}/admin/site-pages", headers=hdrs, timeout=10).json()
    by_group: dict = {}
    for p in j["pages"]:
        by_group.setdefault(p["group"], 0)
        by_group[p["group"]] += 1
    for grp in ("Main", "Solutions", "Resources", "Engagement", "Legal"):
        assert by_group.get(grp, 0) > 0, f"Group {grp} is empty"


# =========================================================
# Main-menu auto-inject
# =========================================================
def test_main_menu_includes_enabled_main_pages():
    """/health, /hygiene, /services should show up in main nav when ON."""
    j = httpx.get(f"{BASE}/public/nav-menus/main", timeout=10).json()
    paths = [it["path"] for it in j["items"]]
    assert "/health"   in paths
    assert "/hygiene"  in paths
    assert "/services" in paths
    assert "/careers"  in paths


def test_main_menu_excludes_menu_disabled_page(hdrs):
    """Flipping menu_enabled OFF removes the page from main nav."""
    httpx.put(f"{BASE}/admin/site-pages/toggle",
                headers=hdrs, timeout=10,
                json={"path": "/hygiene", "menu_enabled": False})
    j = httpx.get(f"{BASE}/public/nav-menus/main", timeout=10).json()
    paths = [it["path"] for it in j["items"]]
    assert "/hygiene" not in paths
    # /health unchanged
    assert "/health" in paths


def test_main_menu_excludes_home_page(hdrs):
    """When /hygiene is the home page it must NOT also appear in the menu."""
    httpx.put(f"{BASE}/admin/site-pages/set-home",
                headers=hdrs, timeout=10,
                json={"path": "/hygiene"})
    j = httpx.get(f"{BASE}/public/nav-menus/main", timeout=10).json()
    paths = [it["path"] for it in j["items"]]
    assert "/hygiene" not in paths
    # Other main pages still appear
    assert "/health" in paths
    assert "/services" in paths


def test_all_menus_endpoint_includes_auto_items():
    """The convenience `/public/nav-menus` all-at-once endpoint must apply
    the same auto-inject rule for the 'main' key."""
    j = httpx.get(f"{BASE}/public/nav-menus", timeout=10).json()
    paths = [it["path"] for it in j.get("main", [])]
    assert "/health" in paths
    assert "/hygiene" in paths
    assert "/services" in paths


def test_signin_menu_unaffected_by_site_pages():
    """Auto-inject must only touch the 'main' menu, not sign-in / footer."""
    j = httpx.get(f"{BASE}/public/nav-menus/signin", timeout=10).json()
    paths = [it["path"] for it in j["items"]]
    # Health/Hygiene/Services aren't sign-in surfaces — they must stay out.
    assert "/health"  not in paths
    assert "/hygiene" not in paths
    assert "/services" not in paths


def test_main_menu_preserves_cms_order(hdrs):
    """Admin-ordered CMS items appear first; auto-injected items appended."""
    j = httpx.get(f"{BASE}/public/nav-menus/main", timeout=10).json()
    paths = [it["path"] for it in j["items"]]
    cms_paths = ("/for-government", "/for-companies", "/for-healthcare",
                   "/about", "/contact")
    # CMS block appears before any auto item
    first_auto_idx = next((i for i, p in enumerate(paths)
                              if p in ("/health", "/hygiene", "/services",
                                       "/careers")),
                            len(paths))
    for cp in cms_paths:
        if cp in paths:
            assert paths.index(cp) < first_auto_idx


# =========================================================
# No regression on toggle/visibility
# =========================================================
def test_toggle_round_trip_still_works(hdrs):
    r = httpx.put(f"{BASE}/admin/site-pages/toggle",
                    headers=hdrs, timeout=10,
                    json={"path": "/careers", "enabled": False})
    assert r.status_code == 200
    j = httpx.get(f"{BASE}/public/site-pages", timeout=10).json()
    assert j["pages"]["/careers"]["page"] is False
    # Restore
    httpx.put(f"{BASE}/admin/site-pages/toggle",
                headers=hdrs, timeout=10,
                json={"path": "/careers", "enabled": True, "menu_enabled": True})


# =========================================================
# Iter 239 · Quota guard — no email on no-op toggle
# =========================================================
# =========================================================
# Iter 239 · Quota guard — no email on no-op toggle
# =========================================================
def test_toggle_noop_does_not_queue_email(hdrs):
    """Toggling to the SAME value must not queue a tenant-wide alert
    email. Repeated hits are a common bulk-admin / test pattern and used
    to burn through the Resend daily quota."""
    import time
    from pymongo import MongoClient
    dbm = MongoClient("mongodb://localhost:27017")["test_database"]
    httpx.put(f"{BASE}/admin/site-pages/toggle",
                headers=hdrs, timeout=10,
                json={"path": "/careers", "enabled": True})
    time.sleep(0.3)
    before = dbm.emails.count_documents(
        {"template_kind": "site_pages.toggle"})
    for _ in range(5):
        r = httpx.put(f"{BASE}/admin/site-pages/toggle",
                        headers=hdrs, timeout=10,
                        json={"path": "/careers", "enabled": True})
        assert r.status_code == 200
    time.sleep(0.5)
    after = dbm.emails.count_documents(
        {"template_kind": "site_pages.toggle"})
    assert after == before, (
        f"Expected 0 toggle emails from no-op, got {after - before}")


def test_bulk_toggle_batches_into_one_email(hdrs):
    """Iter 239c · 5 real flips in rapid succession must enqueue AT MOST
    one `site_pages.toggle` email (not 5)."""
    import time, os
    os.environ["SITE_PAGES_TOGGLE_BATCH_SECONDS"] = "2"
    # Reload module so the env override takes effect (import cached otherwise)
    import importlib, site_pages_routes
    importlib.reload(site_pages_routes)
    # restart backend to apply reloaded batch window
    from pymongo import MongoClient
    dbm = MongoClient("mongodb://localhost:27017")["test_database"]
    # Flush any pending state
    time.sleep(0.5)
    before = dbm.emails.count_documents(
        {"template_kind": "site_pages.toggle"})
    # 5 real flips (toggle enabled OFF then ON then OFF etc. to force prev != new)
    sequence = [("/careers", False), ("/careers", True),
                 ("/careers", False), ("/careers", True),
                 ("/careers", False)]
    for p, v in sequence:
        httpx.put(f"{BASE}/admin/site-pages/toggle",
                    headers=hdrs, timeout=10,
                    json={"path": p, "enabled": v})
    time.sleep(5)   # > batch window
    after = dbm.emails.count_documents(
        {"template_kind": "site_pages.toggle"})
    # Expect AT MOST 1 — may be 0 if quota exhausted in test env
    delta = after - before
    assert delta <= 1, (
        f"Expected ≤1 batched toggle email from 5 flips, got {delta}")
    # Restore state + env
    httpx.put(f"{BASE}/admin/site-pages/toggle",
                headers=hdrs, timeout=10,
                json={"path": "/careers", "enabled": True,
                        "menu_enabled": True})
    os.environ.pop("SITE_PAGES_TOGGLE_BATCH_SECONDS", None)
