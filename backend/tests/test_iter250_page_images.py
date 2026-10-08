"""Iter 250 · Page Images CMS + /partner-bmw enquiries."""
import os, datetime, uuid, jwt, httpx

API = os.environ.get("BACKEND_URL") or "http://localhost:8001"
BASE = f"{API}/api"
TENANT = "tenant_rescigo_default"
JWT_SECRET = os.environ.get("JWT_SECRET") or (
    "a7f3c9e1d4b58f62739e0a4c6b8d5fe2c1a9e7b4d6f3058271e4c9b7d5a3f812"
)
SUPER = "ae261b3a-cbc7-4e5b-aee9-cb953598d3e2"


def _hdrs():
    tok = jwt.encode({"sub": SUPER, "email": "x@x", "role": "superadmin",
                      "tenant_id": TENANT, "type": "access",
                      "exp": datetime.datetime.utcnow() + datetime.timedelta(hours=1)},
                     JWT_SECRET, algorithm="HS256")
    return {"Authorization": f"Bearer {tok}"}


def _put(page, section, slot, url):
    return httpx.put(f"{BASE}/admin/page-images", headers=_hdrs(), timeout=10,
                     json={"page": page, "section": section, "slot": slot, "url": url})


def test_public_get_all_pages():
    for slug in ["services", "partner", "partner-hygiene", "partner-bmw"]:
        r = httpx.get(f"{BASE}/public/page-images/{slug}", timeout=10)
        assert r.status_code == 200, r.text
        imgs = r.json()["images"]
        assert "hero.main" in imgs and imgs["hero.main"].startswith("http")


def test_public_unknown_page_404():
    assert httpx.get(f"{BASE}/public/page-images/nope", timeout=10).status_code == 404


def test_admin_requires_auth():
    assert httpx.get(f"{BASE}/admin/page-images", timeout=10).status_code in (401, 403)


def test_admin_list_registry():
    r = httpx.get(f"{BASE}/admin/page-images", headers=_hdrs(), timeout=10)
    assert r.status_code == 200
    slugs = [p["slug"] for p in r.json()["pages"]]
    assert {"services", "partner", "partner-hygiene", "partner-bmw"} <= set(slugs)
    bmw = next(p for p in r.json()["pages"] if p["slug"] == "partner-bmw")
    assert len(next(s for s in bmw["sections"] if s["key"] == "opportunities")["slots"]) == 4


def test_override_and_reset_bmw_slot():
    url = f"https://example.com/{uuid.uuid4().hex}.jpg"
    r = _put("partner-bmw", "opportunities", "logistics", url)
    assert r.status_code == 200, r.text
    assert r.json()["url"] == url and r.json()["overridden"] is True
    pub = httpx.get(f"{BASE}/public/page-images/partner-bmw", timeout=10).json()["images"]
    assert pub["opportunities.logistics"] == url
    r = _put("partner-bmw", "opportunities", "logistics", "")
    assert r.json()["overridden"] is False
    pub = httpx.get(f"{BASE}/public/page-images/partner-bmw", timeout=10).json()["images"]
    assert pub["opportunities.logistics"] != url


def test_services_slot_syncs_legacy_cms():
    before = httpx.get(f"{BASE}/admin/services-page", headers=_hdrs(), timeout=10).json()
    url = f"https://example.com/{uuid.uuid4().hex}.jpg"
    assert _put("services", "pillars", "bmw", url).status_code == 200
    after = httpx.get(f"{BASE}/public/services-page", timeout=10).json()
    assert after["pillar_bmw_image_url"] == url
    _put("services", "pillars", "bmw", before.get("pillar_bmw_image_url"))


def test_rejects_bad_url_and_unknown_slot():
    assert _put("partner", "hero", "main", "javascript:alert(1)").status_code == 400
    assert _put("partner", "hero", "nope", "https://x.com/a.jpg").status_code == 404
    assert _put("ghost", "hero", "main", "https://x.com/a.jpg").status_code == 404


def test_bmw_enquiry_category_accepted():
    r = httpx.post(f"{BASE}/public/partner-enquiry", timeout=10, json={
        "name": "BMW Co", "email": "bmw@example.com", "phone": "9876543210",
        "company": "Green Waste", "category": "biomedical_waste", "city": "Kochi",
        "message": "[BMW partner registration] Interested in partnering.",
    })
    assert r.status_code == 200 and r.json()["ok"]
    from pymongo import MongoClient
    MongoClient("mongodb://localhost:27017")["test_database"].partner_enquiries.delete_one({"id": r.json()["id"]})
