# Iter 356: partner force-logout/session-refresh, quick-rx, rx-favs, test-suggest, website photo/template, typed public sites
import os
import sys
import asyncio
import jwt
import pytest
import requests
from datetime import datetime, timezone

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/") or open("/app/frontend/.env").read().split("REACT_APP_BACKEND_URL=")[1].split()[0].rstrip("/")
API = f"{BASE_URL}/api"
DOC_PID = "b7f321c1-3c1d-4c91-a21f-7b8e85292b6a"
T = 60


def tok(name):
    return open(f"/root/{name}_tok.txt").read().strip()


def H(name):
    return {"Authorization": f"Bearer {tok(name)}"}


def _exp_days(t):
    p = jwt.decode(t, options={"verify_signature": False})
    return (datetime.fromtimestamp(p["exp"], timezone.utc) - datetime.now(timezone.utc)).total_seconds() / 86400


@pytest.fixture(scope="module")
def doc_partner():
    r = requests.get(f"{API}/admin/service-partners/{DOC_PID}", headers=H("sa"), timeout=T)
    assert r.status_code == 200, r.text
    d = r.json()
    p = d.get("partner", d)
    orig = bool(p.get("force_logout"))
    yield p
    requests.put(f"{API}/admin/service-partners/{DOC_PID}", headers=H("sa"), json={"force_logout": orig}, timeout=T)


# ---- force logout / session refresh
class TestForceLogout:
    def test_off_session_refresh_returns_long_token(self, doc_partner):
        r = requests.put(f"{API}/admin/service-partners/{DOC_PID}", headers=H("sa"), json={"force_logout": False}, timeout=T)
        assert r.status_code == 200, r.text
        g = requests.get(f"{API}/admin/service-partners/{DOC_PID}", headers=H("sa"), timeout=T).json()
        assert bool(g.get("partner", g).get("force_logout")) is False
        r = requests.post(f"{API}/service-partners/me/session-refresh", headers=H("doc"), timeout=T)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["force_logout"] is False and isinstance(d["access_token"], str)
        assert _exp_days(d["access_token"]) > 29
        # new token works
        me = requests.get(f"{API}/service-partners/me", headers={"Authorization": f"Bearer {d['access_token']}"}, timeout=T)
        assert me.status_code == 200

    def test_on_session_refresh_returns_null(self, doc_partner):
        r = requests.put(f"{API}/admin/service-partners/{DOC_PID}", headers=H("sa"), json={"force_logout": True}, timeout=T)
        assert r.status_code == 200, r.text
        g = requests.get(f"{API}/admin/service-partners/{DOC_PID}", headers=H("sa"), timeout=T).json()
        assert g.get("partner", g).get("force_logout") is True
        r = requests.post(f"{API}/service-partners/me/session-refresh", headers=H("doc"), timeout=T)
        assert r.status_code == 200
        assert r.json() == {"access_token": None, "force_logout": True}

    def test_login_token_expiry_follows_flag(self, doc_partner):
        """Real login + verify-otp (OTP hash replaced in DB for the challenge we created)."""
        sys.path.insert(0, "/app/backend")
        from dotenv import load_dotenv
        load_dotenv("/app/backend/.env")
        from core import hash_password
        from pymongo import MongoClient
        sdb = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
        out = {}
        for flag in (True, False):
            requests.put(f"{API}/admin/service-partners/{DOC_PID}", headers=H("sa"), json={"force_logout": flag}, timeout=T)
            r = requests.post(f"{API}/service-partners/login", json={"email": "dr.vikram.test@rescigo.in", "password": "Doctor@123"}, timeout=T)
            assert r.status_code == 200, r.text
            cid = r.json()["challenge_id"]
            sdb.service_partner_login_otps.update_one({"id": cid}, {"$set": {"otp_hash": hash_password("12345678")}})
            v = requests.post(f"{API}/service-partners/login/verify-otp", json={"challenge_id": cid, "otp": "12345678"}, timeout=T)
            assert v.status_code == 200, v.text
            out[flag] = _exp_days(v.json()["access_token"])
        assert out[True] < 1, out
        assert out[False] > 29, out


# ---- quick rx
class TestQuickRx:
    def test_doctor_creates_booking_and_rx_builder_loads(self):
        r = requests.post(f"{API}/service-partners/me/care/quick-rx", headers=H("doc"),
                          json={"phone": "9000000356", "name": "TEST_QuickRx Patient", "age": 34, "gender": "female"}, timeout=T)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["booking_id"] and "DOC" in d["no"] and d["customer_id"]
        pytest.qrx_bid = d["booking_id"]
        # soft-cleanup: cancel the direct-rx booking so it doesn't sit in the doctor's OP queue
        from dotenv import load_dotenv
        from pymongo import MongoClient
        load_dotenv("/app/backend/.env")
        MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]].health_bookings.update_one(
            {"id": d["booking_id"]}, {"$set": {"status": "cancelled", "details.cancel_reason": "TEST cleanup"}})

    @pytest.mark.parametrize("who", ["ph", "lab", "op"])
    def test_non_doctor_forbidden(self, who):
        r = requests.post(f"{API}/service-partners/me/care/quick-rx", headers=H(who),
                          json={"phone": "9000000356", "name": "TEST_x"}, timeout=T)
        assert r.status_code == 403, (who, r.status_code, r.text)

    def test_validation(self):
        r = requests.post(f"{API}/service-partners/me/care/quick-rx", headers=H("doc"), json={"phone": "12345", "name": "TEST"}, timeout=T)
        assert r.status_code in (400, 422)
        r = requests.post(f"{API}/service-partners/me/care/quick-rx", headers=H("doc"), json={"phone": "9000000356", "name": "TEST", "gender": "x"}, timeout=T)
        assert r.status_code == 422


# ---- favourites + test suggest
class TestFavs:
    def test_pin_unpin_medicine_and_test(self):
        r = requests.post(f"{API}/service-partners/me/care/rx-favs", headers=H("doc"),
                          json={"kind": "medicine", "name": "TEST_Paracetamol 650", "data": {"name": "TEST_Paracetamol 650", "dose": "1-0-1", "junk": "x"}}, timeout=T)
        assert r.status_code == 200, r.text
        pins = r.json()["pinned"]
        m = [p for p in pins if p["name"] == "TEST_Paracetamol 650"]
        assert m and m[0]["data"].get("dose") == "1-0-1" and "junk" not in m[0]["data"]
        r = requests.post(f"{API}/service-partners/me/care/rx-favs", headers=H("doc"), json={"kind": "test", "name": "TEST_CBC"}, timeout=T)
        t = [p for p in r.json()["pinned"] if p["name"] == "TEST_CBC" and p["kind"] == "test"]
        assert t
        # idempotent upsert
        r = requests.post(f"{API}/service-partners/me/care/rx-favs", headers=H("doc"), json={"kind": "test", "name": "TEST_CBC"}, timeout=T)
        assert len([p for p in r.json()["pinned"] if p["name"] == "TEST_CBC"]) == 1
        for fid in (m[0]["id"], t[0]["id"]):
            r = requests.delete(f"{API}/service-partners/me/care/rx-favs/{fid}", headers=H("doc"), timeout=T)
            assert r.status_code == 200
            assert not [p for p in r.json()["pinned"] if p["id"] == fid]
        g = requests.get(f"{API}/service-partners/me/care/rx-favs", headers=H("doc"), timeout=T).json()
        assert "frequent" in g and "medicine" in g["frequent"] and "test" in g["frequent"]

    def test_bad_kind(self):
        r = requests.post(f"{API}/service-partners/me/care/rx-favs", headers=H("doc"), json={"kind": "x", "name": "a"}, timeout=T)
        assert r.status_code == 422

    def test_op_desk_forbidden(self):
        assert requests.get(f"{API}/service-partners/me/care/rx-favs", headers=H("op"), timeout=T).status_code == 403
        assert requests.get(f"{API}/service-partners/me/care/test-suggest?q=cb", headers=H("op"), timeout=T).status_code == 403

    def test_test_suggest(self):
        r = requests.get(f"{API}/service-partners/me/care/test-suggest?q=b", headers=H("doc"), timeout=T)
        assert r.status_code == 200 and r.json() == []
        r = requests.get(f"{API}/service-partners/me/care/test-suggest?q=blood", headers=H("doc"), timeout=T)
        assert r.status_code == 200 and isinstance(r.json(), list)
        print("suggest blood:", r.json())
        r = requests.get(f"{API}/service-partners/me/care/test-suggest?q=(", headers=H("doc"), timeout=T)
        assert r.status_code == 200


# ---- doctor website photo + template; partner site
class TestSites:
    def test_photo_url_validation_and_save(self):
        cur = requests.get(f"{API}/service-partners/me/care/website/preview", headers=H("doc"), timeout=T).json().get("photo_url")
        r = requests.put(f"{API}/service-partners/me/care/website/photo", headers=H("doc"), json={"photo_url": "http://x.com/a.jpg"}, timeout=T)
        assert r.status_code == 422
        r = requests.put(f"{API}/service-partners/me/care/website/photo", headers=H("doc"), json={"photo_url": "javascript:alert(1)"}, timeout=T)
        assert r.status_code == 422
        new = "https://images.unsplash.com/photo-1612349317150-e413f6a5b16d?w=800"
        r = requests.put(f"{API}/service-partners/me/care/website/photo", headers=H("doc"), json={"photo_url": new}, timeout=T)
        assert r.status_code == 200 and r.json()["photo_url"] == new
        assert requests.get(f"{API}/service-partners/me/care/website/preview", headers=H("doc"), timeout=T).json().get("photo_url") == new
        requests.put(f"{API}/service-partners/me/care/website/photo", headers=H("doc"), json={"photo_url": cur}, timeout=T)

    def test_site_image_upload_and_public_read(self):
        from PIL import Image
        import io
        img = Image.new("RGB", (64, 64))
        for x in range(64):
            for y in range(64):
                img.putpixel((x, y), (x * 4, y * 4, (x + y) * 2))
        b = io.BytesIO()
        img.save(b, "PNG")
        data = b.getvalue()
        # lab partner hero (doesn't touch doctor photo)
        cur = requests.get(f"{API}/service-partners/me/care/site", headers=H("lab"), timeout=T).json()
        r = requests.post(f"{API}/service-partners/me/site-image?kind=hero", headers=H("lab"), files={"file": ("t.png", data, "image/png")}, timeout=T)
        assert r.status_code == 200, r.text
        url = r.json()["url"]
        assert url.startswith("/api/public/site-image/")
        g = requests.get(f"{BASE_URL}{url}", timeout=T)
        assert g.status_code == 200 and g.content == data and g.headers["content-type"].startswith("image/png")
        r = requests.post(f"{API}/service-partners/me/site-image?kind=hero", headers=H("lab"), files={"file": ("t.txt", b"hello", "text/plain")}, timeout=T)
        assert r.status_code == 400
        r = requests.post(f"{API}/service-partners/me/site-image?kind=hero", headers=H("op"), files={"file": ("t.png", data, "image/png")}, timeout=T)
        assert r.status_code == 403
        assert requests.get(f"{API}/public/site-image/nope", timeout=T).status_code == 404
        pytest.lab_site_before = cur
        # restore lab hero (upload sets site.hero_image_url directly)
        from pymongo import MongoClient as _MC
        from dotenv import load_dotenv
        load_dotenv("/app/backend/.env")
        _sdb = _MC(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
        _sdb.service_partners.update_one({"site.slug": cur["slug"]}, {"$set": {"site.hero_image_url": cur["hero_image_url"]}} if cur.get("hero_image_url") else {"$unset": {"site.hero_image_url": ""}})

    def test_partner_site_template_roundtrip(self):
        cur = requests.get(f"{API}/service-partners/me/care/site", headers=H("ph"), timeout=T).json()
        assert cur["kind"] == "pharmacy" and cur["slug"] == "apollo-pharmacy-mg-road"
        keep = {k: cur.get(k) for k in ("slug", "about", "brand_color", "banner_text", "socials", "branding", "seo_title", "seo_description", "template", "hero_image_url", "tagline", "services") if k in cur}
        body = {**keep, "socials": cur.get("socials") or {}, "branding": cur.get("branding") or "co_branded", "template": 3,
                "tagline": "TEST_Genuine medicines", "services": ["Home Delivery", "OTC"]}
        r = requests.put(f"{API}/service-partners/me/care/site", headers=H("ph"), json=body, timeout=T)
        assert r.status_code == 200, r.text
        pub = requests.get(f"{API}/public/partner-site/apollo-pharmacy-mg-road", timeout=T).json()
        assert pub["template"] == 3 and pub["tagline"] == "TEST_Genuine medicines" and pub["services"] == ["Home Delivery", "OTC"]
        r = requests.put(f"{API}/service-partners/me/care/site", headers=H("ph"), json={**body, "template": 6}, timeout=T)
        assert r.status_code == 422
        r = requests.put(f"{API}/service-partners/me/care/site", headers=H("ph"), json={**body, "hero_image_url": "http://evil"}, timeout=T)
        assert r.status_code == 422
        # restore
        restore = {**keep, "socials": cur.get("socials") or {}, "branding": cur.get("branding") or "co_branded", "template": cur.get("template") or 1, "services": cur.get("services") or []}
        requests.put(f"{API}/service-partners/me/care/site", headers=H("ph"), json=restore, timeout=T)

    def test_lab_site_kind(self):
        cur = requests.get(f"{API}/service-partners/me/care/site", headers=H("lab"), timeout=T).json()
        assert cur["kind"] == "lab" and cur["slug"]
        pub = requests.get(f"{API}/public/partner-site/{cur['slug']}", timeout=T)
        assert pub.status_code == 200 and pub.json()["kind"] == "lab"
        print("lab slug", cur["slug"])

    def test_clinic_redirect_backend_path_used_by_frontend(self):
        # ClinicRedirect.jsx must fetch /api/public/partner-site/{slug} (was /api/partner-site → 404, fixed iter356)
        src = open("/app/frontend/src/pages/public/ClinicRedirect.jsx").read()
        assert "/api/public/partner-site/" in src
        r = requests.get(f"{API}/public/partner-site/apollo-pharmacy-mg-road", timeout=T)
        assert r.status_code == 200 and r.json()["kind"] == "pharmacy"

    def test_doctor_website_template_and_public(self):
        g = requests.get(f"{API}/service-partners/me/care/website", headers=H("doc"), timeout=T).json()
        w = g["website"]
        orig_t = w.get("template")
        body = {k: w[k] for k in ("theme", "colors", "sections", "tagline", "services", "published")}
        r = requests.put(f"{API}/service-partners/me/care/website", headers=H("doc"), json={**body, "template": 4}, timeout=T)
        assert r.status_code == 200, r.text
        pub = requests.get(f"{API}/public/doctors/{g['slug']}/site", timeout=T).json()
        assert pub["website"]["template"] == 4
        requests.put(f"{API}/service-partners/me/care/website", headers=H("doc"), json={**body, "template": orig_t}, timeout=T)
