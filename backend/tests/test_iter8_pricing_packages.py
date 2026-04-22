"""Iter 8 — Service Categories, Service Types w/ category_id, Products GST fields, Packages, Drop Locations cascade."""
import os
import uuid
import pytest
import requests

BASE = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE}/api"
TAG = "IT8_" + uuid.uuid4().hex[:6]


@pytest.fixture(scope="module")
def admin_token():
    r = requests.post(f"{API}/auth/login", json={
        "email": "admin@rescigo.health", "password": "Admin@123"
    })
    assert r.status_code == 200, r.text
    return r.json().get("access_token") or r.json().get("token")


@pytest.fixture(scope="module")
def H(admin_token):
    return {"Authorization": f"Bearer {admin_token}", "Content-Type": "application/json"}


# ---------------- Service Categories CRUD ----------------
class TestServiceCategories:
    def test_seeded_defaults_exist(self, H):
        r = requests.get(f"{API}/service-categories", headers=H)
        assert r.status_code == 200
        names = [c["name"] for c in r.json()]
        assert "Drop" in names and "Home Service" in names

    def test_crud_roundtrip(self, H):
        payload = {"name": f"{TAG}_Cat1", "kind": "home_service", "description": "x", "status": "active"}
        r = requests.post(f"{API}/service-categories", json=payload, headers=H)
        assert r.status_code == 200, r.text
        created = r.json()
        assert created["name"] == payload["name"]
        assert created["kind"] == "home_service"
        cid = created["id"]

        # free-text kind accepted
        r = requests.post(f"{API}/service-categories",
                          json={"name": f"{TAG}_CatAny", "kind": "anything", "description": "", "status": "active"},
                          headers=H)
        assert r.status_code == 200, r.text

        # GET verify
        lst = requests.get(f"{API}/service-categories", headers=H).json()
        assert any(c["id"] == cid for c in lst)

        # PUT
        r = requests.put(f"{API}/service-categories/{cid}",
                         json={"name": f"{TAG}_Cat1U", "kind": "drop", "description": "u", "status": "active"},
                         headers=H)
        assert r.status_code == 200, r.text
        lst = requests.get(f"{API}/service-categories", headers=H).json()
        item = next(c for c in lst if c["id"] == cid)
        assert item["name"] == f"{TAG}_Cat1U" and item["kind"] == "drop"

        # DELETE
        r = requests.delete(f"{API}/service-categories/{cid}", headers=H)
        assert r.status_code == 200


# ---------------- Service Types with category_id ----------------
class TestServiceTypes:
    def test_service_with_category_id(self, H):
        cat = requests.post(f"{API}/service-categories",
                            json={"name": f"{TAG}_SvCat", "kind": "home_service", "description": "", "status": "active"},
                            headers=H).json()
        cid = cat["id"]
        r = requests.post(f"{API}/services",
                          json={"name": f"{TAG}_Sv1", "type": "regular", "category_id": cid,
                                "base_charge": 100, "status": "active"},
                          headers=H)
        assert r.status_code == 200, r.text
        sv = r.json()
        assert sv["category_id"] == cid
        sid = sv["id"]

        # PUT updates category_id to None
        r = requests.put(f"{API}/services/{sid}",
                         json={"name": f"{TAG}_Sv1U", "type": "drop", "category_id": None,
                               "base_charge": 150, "status": "active"},
                         headers=H)
        assert r.status_code == 200
        lst = requests.get(f"{API}/services", headers=H).json()
        item = next(s for s in lst if s["id"] == sid)
        assert item["name"] == f"{TAG}_Sv1U"
        assert item["base_charge"] == 150
        assert item.get("category_id") is None


# ---------------- Products with GST ----------------
class TestProducts:
    def test_product_gst_defaults(self, H):
        r = requests.post(f"{API}/products",
                          json={"name": f"{TAG}_Prod1", "price": 200, "stock": 10},
                          headers=H)
        assert r.status_code == 200, r.text
        p = r.json()
        assert p["gst_enabled"] is False
        assert p["gst_inclusive"] is True
        assert p["gst_percent"] == 0

    def test_product_gst_explicit(self, H):
        r = requests.post(f"{API}/products",
                          json={"name": f"{TAG}_Prod2", "price": 500, "stock": 5,
                                "gst_enabled": True, "gst_percent": 18, "gst_inclusive": False},
                          headers=H)
        assert r.status_code == 200, r.text
        p = r.json()
        assert p["gst_enabled"] is True
        assert p["gst_percent"] == 18
        assert p["gst_inclusive"] is False

        # persisted in list
        lst = requests.get(f"{API}/products", headers=H).json()
        found = next(x for x in lst if x["id"] == p["id"])
        assert found["gst_percent"] == 18 and found["gst_enabled"] is True


# ---------------- Packages CRUD ----------------
class TestPackages:
    def test_crud_with_items(self, H):
        payload = {
            "name": f"{TAG}_Pkg1",
            "price": 380,
            "gst_percent": 5,
            "gst_inclusive": True,
            "items": [
                {"kind": "waste", "ref_id": "w-red-1", "name": "General Waste",
                 "allowed_quantity": 5, "excess_rate": 20},
                {"kind": "product", "ref_id": "p-bag-1", "name": "Red Bag",
                 "allowed_quantity": 2, "excess_rate": 0},
            ],
            "description": "RED Prime test",
            "status": "active",
        }
        r = requests.post(f"{API}/packages", json=payload, headers=H)
        assert r.status_code == 200, r.text
        pkg = r.json()
        assert pkg["name"] == payload["name"]
        assert len(pkg["items"]) == 2
        waste = next(i for i in pkg["items"] if i["kind"] == "waste")
        assert waste["allowed_quantity"] == 5 and waste["excess_rate"] == 20
        pid = pkg["id"]

        # empty items also valid
        r = requests.post(f"{API}/packages",
                          json={"name": f"{TAG}_Pkg2", "price": 100, "gst_percent": 0,
                                "gst_inclusive": True, "items": [], "description": "", "status": "active"},
                          headers=H)
        assert r.status_code == 200, r.text

        # GET verify persistence
        lst = requests.get(f"{API}/packages", headers=H).json()
        f1 = next(x for x in lst if x["id"] == pid)
        assert len(f1["items"]) == 2

        # PUT with updated items
        r = requests.put(f"{API}/packages/{pid}",
                         json={"name": f"{TAG}_Pkg1U", "price": 400, "gst_percent": 12,
                               "gst_inclusive": False,
                               "items": [{"kind": "service", "ref_id": "s-1", "name": "Svc",
                                          "allowed_quantity": 1, "excess_rate": 50}],
                               "description": "u", "status": "active"},
                         headers=H)
        assert r.status_code == 200
        lst = requests.get(f"{API}/packages", headers=H).json()
        f1 = next(x for x in lst if x["id"] == pid)
        assert f1["name"] == f"{TAG}_Pkg1U" and f1["price"] == 400
        assert len(f1["items"]) == 1 and f1["items"][0]["kind"] == "service"

        # DELETE
        r = requests.delete(f"{API}/packages/{pid}", headers=H)
        assert r.status_code == 200
        lst = requests.get(f"{API}/packages", headers=H).json()
        assert not any(x["id"] == pid for x in lst)


# ---------------- Drop Locations district/lsgd/zone cascade ----------------
class TestDropLocations:
    def test_drop_roundtrip_all_fields(self, H):
        # Create state -> district -> lsgd
        st = requests.post(f"{API}/locations",
                           json={"name": f"{TAG}_S", "type": "state"}, headers=H).json()
        dst = requests.post(f"{API}/locations",
                            json={"name": f"{TAG}_D", "type": "district", "parent_id": st["id"]},
                            headers=H).json()
        lsgd = requests.post(f"{API}/locations",
                             json={"name": f"{TAG}_L", "type": "lsgd",
                                   "parent_id": dst["id"], "lsgd_type": "corporation"},
                             headers=H).json()
        zone = requests.post(f"{API}/zones",
                             json={"name": f"{TAG}_Z", "district_id": dst["id"],
                                   "lsgd_id": lsgd["id"], "ward_ids": []},
                             headers=H).json()

        r = requests.post(f"{API}/drop-locations",
                          json={"name": f"{TAG}_DP", "latitude": 10.0, "longitude": 76.0,
                                "district_id": dst["id"], "lsgd_id": lsgd["id"], "zone_id": zone["id"],
                                "available_days": ["Mon", "Wed"], "start_time": "07:00", "end_time": "19:00"},
                          headers=H)
        assert r.status_code == 200, r.text
        dp = r.json()
        assert dp["district_id"] == dst["id"]
        assert dp["lsgd_id"] == lsgd["id"]
        assert dp["zone_id"] == zone["id"]
        did = dp["id"]

        # GET verify
        lst = requests.get(f"{API}/drop-locations", headers=H).json()
        f = next(x for x in lst if x["id"] == did)
        assert f["district_id"] == dst["id"] and f["lsgd_id"] == lsgd["id"] and f["zone_id"] == zone["id"]

        # PUT round-trip
        r = requests.put(f"{API}/drop-locations/{did}",
                         json={"name": f"{TAG}_DP_U", "latitude": 11.0, "longitude": 77.0,
                               "district_id": dst["id"], "lsgd_id": lsgd["id"], "zone_id": zone["id"],
                               "available_days": ["Fri"], "start_time": "08:00", "end_time": "20:00"},
                         headers=H)
        assert r.status_code == 200
        lst = requests.get(f"{API}/drop-locations", headers=H).json()
        f = next(x for x in lst if x["id"] == did)
        assert f["name"] == f"{TAG}_DP_U" and f["latitude"] == 11.0
        assert f["zone_id"] == zone["id"]
