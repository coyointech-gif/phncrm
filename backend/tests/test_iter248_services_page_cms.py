"""Iter 248 · /services page CMS (ServicesPageCms)."""
import os, sys, datetime, uuid, jwt, httpx, pytest
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

API = os.environ.get("BACKEND_URL") or "http://localhost:8001"
BASE = f"{API}/api"
TENANT = "tenant_rescigo_default"
JWT_SECRET = os.environ.get("JWT_SECRET") or (
    "a7f3c9e1d4b58f62739e0a4c6b8d5fe2c1a9e7b4d6f3058271e4c9b7d5a3f812"
)
SUPER = "ae261b3a-cbc7-4e5b-aee9-cb953598d3e2"


def _hdrs(sub=SUPER, role="superadmin"):
    tok = jwt.encode({"sub": sub, "email": "x@x", "role": role,
                       "tenant_id": TENANT, "type": "access",
                       "exp": datetime.datetime.utcnow() + datetime.timedelta(hours=1)},
                       JWT_SECRET, algorithm="HS256")
    return {"Authorization": f"Bearer {tok}"}


def test_public_get_defaults():
    r = httpx.get(f"{BASE}/public/services-page", timeout=10)
    assert r.status_code == 200
    j = r.json()
    for k in ("hero_image_url", "pillar_health_image_url",
              "pillar_hygiene_image_url", "pillar_bmw_image_url",
              "signup_url", "login_url", "partner_logos", "cities"):
        assert k in j
    # Defaults ship with the 3 city chips.
    assert len(j["cities"]) >= 3


def test_admin_get_requires_auth():
    r = httpx.get(f"{BASE}/admin/services-page", timeout=10)
    assert r.status_code == 401


def test_put_persists_images_logos_cities_and_rejects_non_admin():
    # Non-admin blocked
    r = httpx.put(f"{BASE}/admin/services-page",
                     headers=_hdrs(sub="x", role="manager"), timeout=10,
                     json={"hero_image_url": "x"})
    assert r.status_code in (401, 403)

    from pymongo import MongoClient
    col = MongoClient("mongodb://localhost:27017")["test_database"].site_configs
    q = {"tenant_id": "tenant_rescigo_default", "key": "services_page"}
    snapshot = col.find_one(q)
    hdrs = _hdrs()
    new_hero = f"https://cdn.example.com/{uuid.uuid4().hex[:8]}.jpg"
    payload = {
        "hero_image_url": new_hero,
        "hero_image_alt": "A smiling family",
        "pillar_health_image_url":  "https://cdn.example.com/health.jpg",
        "pillar_hygiene_image_url": "https://cdn.example.com/hygiene.jpg",
        "pillar_bmw_image_url":     "https://cdn.example.com/bmw.jpg",
        "signup_url": "/me/signup",
        "login_url":  "/me/login",
        "partner_logos": [
            {"name": "KIMS",   "logo_url": "https://cdn.example.com/kims.svg", "alt": "KIMS logo"},
            {"name": "Apollo", "logo_url": "https://cdn.example.com/apollo.svg"},
        ],
        "cities": [
            {"name": "Trivandrum", "slug": "trivandrum"},
            {"name": "Kochi",      "slug": "kochi"},
        ],
    }
    r = httpx.put(f"{BASE}/admin/services-page", headers=hdrs,
                     timeout=10, json=payload)
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["hero_image_url"] == new_hero
    assert j["signup_url"] == "/me/signup"
    assert len(j["partner_logos"]) == 2
    assert j["partner_logos"][0]["name"] == "KIMS"
    assert len(j["cities"]) == 2

    # Public endpoint reflects the write
    r2 = httpx.get(f"{BASE}/public/services-page", timeout=10)
    assert r2.status_code == 200
    assert r2.json()["hero_image_url"] == new_hero
    if snapshot:
        col.replace_one(q, snapshot)
    else:
        col.delete_one(q)


def test_empty_put_rejected():
    r = httpx.put(f"{BASE}/admin/services-page",
                     headers=_hdrs(), timeout=10, json={})
    assert r.status_code == 400
