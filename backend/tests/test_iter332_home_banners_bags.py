# Iter 332 — Home Banner Manager API (admin CRUD, upload, public file, customer read) + bag purchase API
import io
import json
import os
import struct
import zlib

import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
A = json.load(open("/tmp/atok.json"))
C = json.load(open("/tmp/ctok.json"))
AH = {"Authorization": f"Bearer {A['token']}"}
CH = {"Authorization": f"Bearer {C['token']}"}
T = 60


def _png():
    raw = b"\x00\xff\x00\x00"
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


# --- Auth guards
class TestGuards:
    def test_admin_list_no_token(self):
        assert requests.get(f"{BASE_URL}/api/crm/cms/home-banners", timeout=T).status_code in (401, 403)

    def test_admin_list_customer_token(self):
        assert requests.get(f"{BASE_URL}/api/crm/cms/home-banners", headers=CH, timeout=T).status_code in (401, 403)

    def test_admin_put_customer_token(self):
        r = requests.put(f"{BASE_URL}/api/crm/cms/home-banners", headers=CH, json={"banners": []}, timeout=T)
        assert r.status_code in (401, 403)

    def test_upload_no_token(self):
        r = requests.post(f"{BASE_URL}/api/crm/cms/home-banners/image", files={"file": ("a.png", _png(), "image/png")}, timeout=T)
        assert r.status_code in (401, 403)

    def test_customer_list_no_token(self):
        assert requests.get(f"{BASE_URL}/api/me/cms/home-banners", timeout=T).status_code in (401, 403)

    def test_customer_list_admin_token(self):
        assert requests.get(f"{BASE_URL}/api/me/cms/home-banners", headers=AH, timeout=T).status_code in (401, 403)

    def test_public_file_unknown_404(self):
        assert requests.get(f"{BASE_URL}/api/public/cms-files/nope-123", timeout=T).status_code == 404


# --- Admin CRUD + customer read flow
class TestBannerFlow:
    def test_defaults(self):
        r = requests.get(f"{BASE_URL}/api/crm/cms/home-banners", headers=AH, timeout=T)
        assert r.status_code == 200
        d = r.json()
        assert len(d["defaults"]) == 4 and d["defaults"][0]["id"] == "default-1"
        c = requests.get(f"{BASE_URL}/api/me/cms/home-banners", headers=CH, timeout=T).json()
        assert isinstance(c["banners"], list)

    def test_invalid_link_422(self):
        r = requests.put(f"{BASE_URL}/api/crm/cms/home-banners", headers=AH,
                         json={"banners": [{"title": "TEST_x", "link": "http://evil.com"}]}, timeout=T)
        assert r.status_code == 422

    def test_invalid_image_422(self):
        r = requests.put(f"{BASE_URL}/api/crm/cms/home-banners", headers=AH,
                         json={"banners": [{"title": "TEST_x", "image_url": "javascript:alert(1)"}]}, timeout=T)
        assert r.status_code == 422

    def test_max_8(self):
        r = requests.put(f"{BASE_URL}/api/crm/cms/home-banners", headers=AH,
                         json={"banners": [{"title": f"TEST_{i}"} for i in range(9)]}, timeout=T)
        assert r.status_code == 422

    def test_empty_title_422(self):
        r = requests.put(f"{BASE_URL}/api/crm/cms/home-banners", headers=AH, json={"banners": [{"title": ""}]}, timeout=T)
        assert r.status_code == 422

    def test_upload_save_read_hidden_order(self):
        png = _png()
        up = requests.post(f"{BASE_URL}/api/crm/cms/home-banners/image", headers=AH,
                           files={"file": ("t.png", png, "image/png")}, timeout=T)
        assert up.status_code == 200, up.text
        u = up.json()
        assert u["url"] == f"/api/public/cms-files/{u['id']}"
        assert "storage" not in json.dumps(u).lower() or "key" not in json.dumps(u).lower()
        g = requests.get(f"{BASE_URL}{u['url']}", timeout=T)
        assert g.status_code == 200 and g.content == png and g.headers["content-type"].startswith("image/png")
        rows = [
            {"title": "TEST_B\nline2", "highlight": "hl", "subtitle": "s", "image_url": u["url"], "link": "https://example.com", "enabled": True},
            {"title": "TEST_hidden", "link": "/me/pharmacy", "enabled": False},
            {"title": "TEST_A", "link": "/me/rentals", "image_url": "/app-art/hero_store.webp", "enabled": True},
        ]
        s = requests.put(f"{BASE_URL}/api/crm/cms/home-banners", headers=AH, json={"banners": rows}, timeout=T)
        assert s.status_code == 200
        assert all(b["id"] for b in s.json()["banners"])
        a = requests.get(f"{BASE_URL}/api/crm/cms/home-banners", headers=AH, timeout=T).json()["banners"]
        assert [b["title"] for b in a] == ["TEST_B\nline2", "TEST_hidden", "TEST_A"]
        c = requests.get(f"{BASE_URL}/api/me/cms/home-banners", headers=CH, timeout=T).json()["banners"]
        assert [b["title"] for b in c] == ["TEST_B\nline2", "TEST_A"]
        # zero banners
        z = requests.put(f"{BASE_URL}/api/crm/cms/home-banners", headers=AH, json={"banners": []}, timeout=T)
        assert z.status_code == 200
        assert requests.get(f"{BASE_URL}/api/me/cms/home-banners", headers=CH, timeout=T).json()["banners"] == []

    def test_upload_bad_type(self):
        r = requests.post(f"{BASE_URL}/api/crm/cms/home-banners/image", headers=AH,
                          files={"file": ("a.pdf", b"%PDF-1.4 x", "application/pdf")}, timeout=T)
        assert r.status_code == 400

    def test_upload_too_big(self):
        r = requests.post(f"{BASE_URL}/api/crm/cms/home-banners/image", headers=AH,
                          files={"file": ("big.png", b"\x00" * (5 * 1024 * 1024 + 10), "image/png")}, timeout=120)
        assert r.status_code == 413


# --- Bag purchase API
class TestBagApi:
    def test_pricing_changes(self):
        p1 = requests.get(f"{BASE_URL}/api/me/bag-requests/pricing", headers=CH,
                          params={"waste_category": "BMW", "colour_code": "yellow", "quantity": 10}, timeout=T).json()
        p2 = requests.get(f"{BASE_URL}/api/me/bag-requests/pricing", headers=CH,
                          params={"waste_category": "BMW", "colour_code": "yellow", "quantity": 50}, timeout=T).json()
        assert p2["total"] > p1["total"] > 0

    def test_cod_payment_mode_rejected(self):
        """Bags are prepaid: the UI offers only online payment and the API rejects payment_mode=cod."""
        r = requests.post(f"{BASE_URL}/api/me/bag-requests", headers=CH,
                          json={"waste_category": "BMW", "colour_code": "yellow", "quantity": 10,
                                "acknowledged": False, "payment_mode": "cod"}, timeout=T)
        # acknowledged=False → should be 400 (ack) if cod were valid; 422 means cod rejected by schema
        assert r.status_code == 422
