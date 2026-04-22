"""Iter 7 — Hierarchical Location/Zone/Customer tests.

Covers:
- Location creation/edit with type=state|district|lsgd|ward + lsgd_type + ward_no
- Location CSV template + import (district/lsgd/ward)
- Zone create/update with district_id+lsgd_id, zones template + import (pipe split)
- Customer admin-side create w/ new fields + GET persistence
- Public /locations (no auth) + public /register with new fields
"""
import io
import os
import uuid
import pytest
import requests
from pathlib import Path

def _load_env():
    env_file = Path("/app/frontend/.env")
    if env_file.exists():
        for line in env_file.read_text().splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"'))
_load_env()

BASE = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE}/api"
ADMIN = {"email": "admin@rescigo.health", "password": "Admin@123"}

# ---------------- fixtures ----------------
@pytest.fixture(scope="module")
def token():
    r = requests.post(f"{API}/auth/login", json=ADMIN, timeout=20)
    assert r.status_code == 200, f"login failed {r.status_code}: {r.text}"
    t = r.json().get("token") or r.json().get("access_token")
    assert t, r.text
    return t


@pytest.fixture(scope="module")
def hdr(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(scope="module")
def tag():
    # unique suffix so tests are idempotent across runs
    return f"IT7_{uuid.uuid4().hex[:6]}"


# ============ Location hierarchy ============
class TestLocationHierarchy:
    def test_state_ok_no_parent(self, hdr, tag):
        r = requests.post(f"{API}/locations", headers=hdr,
                          json={"name": f"{tag}_State", "type": "state"}, timeout=15)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["type"] == "state" and d["parent_id"] is None
        pytest.state_id = d["id"]

    def test_state_with_parent_rejected(self, hdr, tag):
        r = requests.post(f"{API}/locations", headers=hdr,
                          json={"name": f"{tag}_S2", "type": "state", "parent_id": "xx"},
                          timeout=15)
        assert r.status_code == 400

    def test_district_requires_state_parent(self, hdr, tag):
        r = requests.post(f"{API}/locations", headers=hdr,
                          json={"name": f"{tag}_Dist", "type": "district"}, timeout=15)
        assert r.status_code == 400

    def test_district_wrong_parent_type(self, hdr, tag):
        # use a non-state id (fake)
        r = requests.post(f"{API}/locations", headers=hdr,
                          json={"name": f"{tag}_DistX", "type": "district",
                                "parent_id": "not-a-state"}, timeout=15)
        assert r.status_code == 400

    def test_district_ok(self, hdr, tag):
        r = requests.post(f"{API}/locations", headers=hdr,
                          json={"name": f"{tag}_Dist", "type": "district",
                                "parent_id": pytest.state_id}, timeout=15)
        assert r.status_code == 200, r.text
        pytest.dist_id = r.json()["id"]

    def test_lsgd_invalid_type(self, hdr, tag):
        r = requests.post(f"{API}/locations", headers=hdr,
                          json={"name": f"{tag}_L", "type": "lsgd",
                                "parent_id": pytest.dist_id,
                                "lsgd_type": "city"}, timeout=15)
        assert r.status_code == 400

    def test_lsgd_ok(self, hdr, tag):
        r = requests.post(f"{API}/locations", headers=hdr,
                          json={"name": f"{tag}_LSGD", "type": "lsgd",
                                "parent_id": pytest.dist_id,
                                "lsgd_type": "municipality"}, timeout=15)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["lsgd_type"] == "municipality"
        pytest.lsgd_id = d["id"]

    def test_ward_ok_with_ward_no_str(self, hdr, tag):
        r = requests.post(f"{API}/locations", headers=hdr,
                          json={"name": f"{tag}_Ward", "type": "ward",
                                "parent_id": pytest.lsgd_id,
                                "ward_no": "1A"}, timeout=15)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["ward_no"] == "1A" and d["type"] == "ward"
        pytest.ward_id = d["id"]

    def test_put_update_ward_no(self, hdr, tag):
        r = requests.put(f"{API}/locations/{pytest.ward_id}", headers=hdr,
                         json={"name": f"{tag}_WardRenamed", "type": "ward",
                               "parent_id": pytest.lsgd_id, "ward_no": "2B"}, timeout=15)
        assert r.status_code == 200, r.text
        # verify
        g = requests.get(f"{API}/locations?type=ward&parent_id={pytest.lsgd_id}",
                         headers=hdr, timeout=15).json()
        found = next((x for x in g if x["id"] == pytest.ward_id), None)
        assert found and found["ward_no"] == "2B" and found["name"].endswith("Renamed")

    def test_put_update_lsgd_type(self, hdr, tag):
        r = requests.put(f"{API}/locations/{pytest.lsgd_id}", headers=hdr,
                         json={"name": f"{tag}_LSGD", "type": "lsgd",
                               "parent_id": pytest.dist_id,
                               "lsgd_type": "corporation"}, timeout=15)
        assert r.status_code == 200, r.text
        g = requests.get(f"{API}/locations?type=lsgd&parent_id={pytest.dist_id}",
                         headers=hdr, timeout=15).json()
        found = next((x for x in g if x["id"] == pytest.lsgd_id), None)
        assert found and found["lsgd_type"] == "corporation"


# ============ Location CSV template + import ============
class TestLocationCSV:
    def test_template_district(self, hdr):
        r = requests.get(f"{API}/locations/template?type=district", headers=hdr, timeout=15)
        assert r.status_code == 200
        assert "state_name,district_name" in r.text.splitlines()[0]

    def test_template_lsgd(self, hdr):
        r = requests.get(f"{API}/locations/template?type=lsgd", headers=hdr, timeout=15)
        assert r.status_code == 200
        head = r.text.splitlines()[0]
        for col in ["state_name", "district_name", "lsgd_name", "lsgd_type"]:
            assert col in head

    def test_template_ward(self, hdr):
        r = requests.get(f"{API}/locations/template?type=ward", headers=hdr, timeout=15)
        assert r.status_code == 200
        head = r.text.splitlines()[0]
        for col in ["state_name", "district_name", "lsgd_name", "ward_no", "ward_name"]:
            assert col in head

    def test_template_invalid_type(self, hdr):
        r = requests.get(f"{API}/locations/template?type=country", headers=hdr, timeout=15)
        assert r.status_code == 400

    def test_import_district_missing_col(self, hdr):
        csv_bytes = b"foo,bar\nKerala,Ernakulam\n"
        files = {"file": ("t.csv", csv_bytes, "text/csv")}
        r = requests.post(f"{API}/locations/import?type=district", headers=hdr,
                          files=files, timeout=20)
        assert r.status_code == 400

    def test_import_district_idempotent(self, hdr, tag):
        # Use a fresh state name so first upload creates; second upload skips
        state = f"{tag}_ImpState"
        csv_text = f"state_name,district_name\n{state},{tag}_A\n{state},{tag}_B\n"
        files = {"file": ("t.csv", csv_text.encode(), "text/csv")}
        r1 = requests.post(f"{API}/locations/import?type=district", headers=hdr,
                           files=files, timeout=20)
        assert r1.status_code == 200, r1.text
        d1 = r1.json()
        assert d1["created"] == 2 and d1["skipped"] == 0 and d1["errors"] == []
        # re-upload same → skipped
        files2 = {"file": ("t.csv", csv_text.encode(), "text/csv")}
        r2 = requests.post(f"{API}/locations/import?type=district", headers=hdr,
                           files=files2, timeout=20)
        assert r2.status_code == 200, r2.text
        d2 = r2.json()
        assert d2["created"] == 0 and d2["skipped"] == 2

    def test_import_lsgd_invalid_type_row_error(self, hdr, tag):
        state = f"{tag}_LSt"
        dist = f"{tag}_LDist"
        csv_text = (
            "state_name,district_name,lsgd_name,lsgd_type\n"
            f"{state},{dist},{tag}_L1,municipality\n"
            f"{state},{dist},{tag}_L2,city\n"
        )
        files = {"file": ("t.csv", csv_text.encode(), "text/csv")}
        r = requests.post(f"{API}/locations/import?type=lsgd", headers=hdr,
                          files=files, timeout=20)
        assert r.status_code == 200, r.text
        d = r.json()
        # first row creates, second row errors (invalid lsgd_type)
        assert d["created"] == 1
        assert len(d["errors"]) == 1
        assert "lsgd_type" in d["errors"][0]["error"]

    def test_import_ward_auto_creates_ancestors(self, hdr, tag):
        state = f"{tag}_WSt"
        dist = f"{tag}_WDist"
        lsgd = f"{tag}_WLsgd"
        csv_text = (
            "state_name,district_name,lsgd_name,ward_no,ward_name\n"
            f"{state},{dist},{lsgd},10,{tag}_W10\n"
            f"{state},{dist},{lsgd},11,{tag}_W11\n"
        )
        files = {"file": ("t.csv", csv_text.encode(), "text/csv")}
        r = requests.post(f"{API}/locations/import?type=ward", headers=hdr,
                          files=files, timeout=20)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["created"] == 2, d
        # verify ancestors exist via GET
        all_locs = requests.get(f"{API}/locations", headers=hdr, timeout=15).json()
        names = {x["name"] for x in all_locs}
        assert state in names and dist in names and lsgd in names


# ============ Zone CRUD + CSV ============
class TestZones:
    def test_create_zone_with_district_lsgd(self, hdr, tag):
        # create state/district/lsgd/ward
        s = requests.post(f"{API}/locations", headers=hdr,
                          json={"name": f"{tag}_ZSt", "type": "state"}, timeout=10).json()
        d = requests.post(f"{API}/locations", headers=hdr,
                          json={"name": f"{tag}_ZDist", "type": "district",
                                "parent_id": s["id"]}, timeout=10).json()
        l = requests.post(f"{API}/locations", headers=hdr,
                          json={"name": f"{tag}_ZLsgd", "type": "lsgd",
                                "parent_id": d["id"],
                                "lsgd_type": "grama_panchayat"}, timeout=10).json()
        w = requests.post(f"{API}/locations", headers=hdr,
                          json={"name": f"{tag}_ZW", "type": "ward",
                                "parent_id": l["id"], "ward_no": "5"}, timeout=10).json()
        r = requests.post(f"{API}/zones", headers=hdr,
                          json={"name": f"{tag}_ZONE", "district_id": d["id"],
                                "lsgd_id": l["id"], "ward_ids": [w["id"]]}, timeout=10)
        assert r.status_code == 200, r.text
        z = r.json()
        assert z["district_id"] == d["id"] and z["lsgd_id"] == l["id"]
        pytest.zone_id = z["id"]
        pytest.zone_dist = d["id"]
        pytest.zone_lsgd = l["id"]
        pytest.zone_ward = w["id"]

    def test_list_zones_returns_ids(self, hdr):
        r = requests.get(f"{API}/zones", headers=hdr, timeout=15)
        assert r.status_code == 200
        found = next((x for x in r.json() if x["id"] == pytest.zone_id), None)
        assert found and found["district_id"] == pytest.zone_dist
        assert found["lsgd_id"] == pytest.zone_lsgd
        assert pytest.zone_ward in found.get("ward_ids", [])

    def test_update_zone(self, hdr, tag):
        r = requests.put(f"{API}/zones/{pytest.zone_id}", headers=hdr,
                         json={"name": f"{tag}_ZONE_UP",
                               "district_id": pytest.zone_dist,
                               "lsgd_id": pytest.zone_lsgd,
                               "ward_ids": [pytest.zone_ward]}, timeout=10)
        assert r.status_code == 200, r.text

    def test_zones_template(self, hdr):
        r = requests.get(f"{API}/zones/template", headers=hdr, timeout=15)
        assert r.status_code == 200
        head = r.text.splitlines()[0]
        for col in ["zone_name", "state_name", "district_name", "lsgd_name", "ward_names"]:
            assert col in head

    def test_zones_import_pipe_split(self, hdr, tag):
        # create lsgd + 2 wards
        s = requests.post(f"{API}/locations", headers=hdr,
                          json={"name": f"{tag}_ZISt", "type": "state"}, timeout=10).json()
        d = requests.post(f"{API}/locations", headers=hdr,
                          json={"name": f"{tag}_ZIDist", "type": "district",
                                "parent_id": s["id"]}, timeout=10).json()
        l = requests.post(f"{API}/locations", headers=hdr,
                          json={"name": f"{tag}_ZILsgd", "type": "lsgd",
                                "parent_id": d["id"],
                                "lsgd_type": "municipality"}, timeout=10).json()
        for wn in ["WA", "WB"]:
            requests.post(f"{API}/locations", headers=hdr,
                          json={"name": f"{tag}_{wn}", "type": "ward",
                                "parent_id": l["id"], "ward_no": wn}, timeout=10)
        zname = f"{tag}_ImportedZ"
        csv_text = (
            "zone_name,state_name,district_name,lsgd_name,ward_names\n"
            f"{zname},{tag}_ZISt,{tag}_ZIDist,{tag}_ZILsgd,{tag}_WA|{tag}_WB\n"
        )
        files = {"file": ("z.csv", csv_text.encode(), "text/csv")}
        r = requests.post(f"{API}/zones/import", headers=hdr, files=files, timeout=20)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["created"] == 1 and d["skipped"] == 0
        # verify new zone has 2 ward ids
        zones = requests.get(f"{API}/zones", headers=hdr, timeout=15).json()
        imp = next((z for z in zones if z["name"] == zname), None)
        assert imp and len(imp.get("ward_ids", [])) == 2

        # second import -> skipped by name
        files2 = {"file": ("z.csv", csv_text.encode(), "text/csv")}
        r2 = requests.post(f"{API}/zones/import", headers=hdr, files=files2, timeout=20)
        assert r2.status_code == 200
        assert r2.json()["skipped"] == 1


# ============ Customer new fields + public endpoints ============
class TestCustomer:
    def test_admin_create_customer_with_new_fields(self, hdr, tag):
        phone = f"99{uuid.uuid4().hex[:8]}"
        payload = {
            "name": f"{tag}_Cust",
            "phone": phone,
            "latitude": 10.0, "longitude": 76.3,
            "haritha_mithram_id": "HM-XYZ-1",
            "vehicle_access": True,
            "vehicle_type": "4_wheeler",
            "state_id": pytest.state_id,
            "district_id": pytest.dist_id,
            "lsgd_id": pytest.lsgd_id,
            "ward_id": pytest.ward_id,
        }
        r = requests.post(f"{API}/customers", headers=hdr, json=payload, timeout=15)
        assert r.status_code == 200, r.text
        cid = r.json()["id"]
        pytest.cust_id = cid
        g = requests.get(f"{API}/customers/{cid}", headers=hdr, timeout=15).json()
        assert g["haritha_mithram_id"] == "HM-XYZ-1"
        assert g["vehicle_type"] == "4_wheeler"
        assert g["state_id"] == pytest.state_id
        assert g["district_id"] == pytest.dist_id
        assert g["status"] == "approved"

    def test_admin_create_no_vehicle_access(self, hdr, tag):
        phone = f"98{uuid.uuid4().hex[:8]}"
        payload = {
            "name": f"{tag}_NoVeh", "phone": phone,
            "latitude": 10.1, "longitude": 76.1,
            "vehicle_access": False,
        }
        r = requests.post(f"{API}/customers", headers=hdr, json=payload, timeout=15)
        assert r.status_code == 200, r.text
        assert r.json()["vehicle_access"] is False

    def test_public_locations_no_auth(self, tag):
        r = requests.get(f"{API}/public/locations", timeout=15)
        assert r.status_code == 200
        items = r.json()
        assert isinstance(items, list) and len(items) > 0
        types = {x.get("type") for x in items}
        assert "state" in types
        # must include lsgd_type/ward_no fields where present
        lsgds = [x for x in items if x.get("type") == "lsgd"]
        assert lsgds  # at least one
        wards = [x for x in items if x.get("type") == "ward"]
        assert wards

    def test_public_register_with_new_fields(self, tag):
        phone = f"97{uuid.uuid4().hex[:8]}"
        # request otp
        r1 = requests.post(f"{API}/public/otp/request", json={"phone": phone}, timeout=15)
        assert r1.status_code == 200, r1.text
        otp = r1.json()["dev_otp"]
        r2 = requests.post(f"{API}/public/otp/verify",
                           json={"phone": phone, "otp": otp}, timeout=15)
        assert r2.status_code == 200
        payload = {
            "name": f"{tag}_PubReg",
            "phone": phone,
            "latitude": 10.0, "longitude": 76.0,
            "otp": otp,
            "state_id": pytest.state_id,
            "district_id": pytest.dist_id,
            "lsgd_id": pytest.lsgd_id,
            "ward_id": pytest.ward_id,
            "haritha_mithram_id": "HM-PUB-1",
            "vehicle_access": True,
            "vehicle_type": "3_wheeler",
        }
        r3 = requests.post(f"{API}/public/register", json=payload, timeout=20)
        assert r3.status_code == 200, r3.text
        d = r3.json()
        assert d["status"] == "pending"
        assert d["haritha_mithram_id"] == "HM-PUB-1"
        assert d["vehicle_type"] == "3_wheeler"
        assert d["state_id"] == pytest.state_id


# ============ Regression ============
class TestRegression:
    def test_me_works(self, hdr):
        r = requests.get(f"{API}/auth/me", headers=hdr, timeout=10)
        assert r.status_code == 200
        assert r.json().get("email") == ADMIN["email"]
