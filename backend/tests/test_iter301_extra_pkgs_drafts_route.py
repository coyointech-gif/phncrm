# Iter 301 · Manual invoice additional packages, draft extras grouping, route depots + staff
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
TOKEN = open("/app/memory/.sa_tok").read().strip()
RED_DROP = "75834932-a25b-45f9-b2be-03d4c14bbde0"
RED_STAR = "30072fe4-af87-4e6b-bd92-802d347bfdeb"
DIAPERS = "b92d8b4f-47b9-47f5-8379-9510cc28eefd"
DRAFT_ID = "731be0a2-752a-44dd-abbd-d97102c752fe"
CREATED = []


@pytest.fixture(scope="module")
def s():
    x = requests.Session()
    x.headers.update({"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"})
    yield x
    # No invoice DELETE API — remove only the ids this module created
    from pymongo import MongoClient
    from dotenv import dotenv_values
    env = dotenv_values("/app/backend/.env")
    if CREATED:
        MongoClient(env["MONGO_URL"])[env["DB_NAME"]].invoices.delete_many({"id": {"$in": CREATED}})


# --- Manual invoice: additional packages
class TestAdditionalPackages:
    def test_two_packages_total(self, s):
        r = s.post(f"{BASE_URL}/api/finance/invoices", json={
            "walkin_name": "TEST_iter301 walkin", "package_id": RED_DROP,
            "waste_lines": [{"waste_type_id": DIAPERS, "quantity_kg": 1}],
            "additional_packages": [{"package_id": RED_STAR, "waste_lines": [{"waste_type_id": DIAPERS, "quantity_kg": 2}]}]})
        assert r.status_code == 200, r.text
        d = r.json(); CREATED.append(d["id"])
        labels = [i["label"] for i in d["items"]]
        print(labels, d.get("subtotal"), d.get("gst_amount"), d.get("total"))
        assert any("Additional package: RED STAR" in l for l in labels)
        assert any("RED DROP" in l for l in labels)
        assert sum(1 for l in labels if "quota" in l) >= 2
        assert round(float(d["total"]), 2) >= 480
        g = s.get(f"{BASE_URL}/api/finance/invoices/{d['id']}")
        assert g.status_code == 200
        assert g.json()["total"] == d["total"]

    def test_invalid_package_400(self, s):
        r = s.post(f"{BASE_URL}/api/finance/invoices", json={
            "walkin_name": "TEST_iter301 bad", "package_id": RED_DROP,
            "additional_packages": [{"package_id": "nope-xyz", "waste_lines": []}]})
        assert r.status_code == 400, r.text
        if r.status_code == 200:
            CREATED.append(r.json()["id"])

    def test_max_10_packages(self, s):
        r = s.post(f"{BASE_URL}/api/finance/invoices", json={
            "walkin_name": "TEST_iter301 many",
            "additional_packages": [{"package_id": RED_STAR}] * 11})
        assert r.status_code == 422
        if r.status_code == 200:
            CREATED.append(r.json()["id"])


# --- Draft extras grouping (preview is non-mutating)
class TestDraftExtras:
    def test_context_current_extras(self, s):
        r = s.get(f"{BASE_URL}/api/finance/draft-invoices/{DRAFT_ID}")
        assert r.status_code == 200
        assert r.json()["current_extra_charge_ids"].count("TEST187-EX1") == 3

    def test_preview_groups_extras(self, s):
        r = s.post(f"{BASE_URL}/api/finance/draft-invoices/{DRAFT_ID}/preview", json={
            "waste_lines": [{"waste_type_id": DIAPERS, "quantity_kg": 5}],
            "extra_charge_ids": ["TEST187-EX1"] * 5, "distance_km": 0})
        assert r.status_code == 200, r.text
        ex = [i for i in r.json()["items"] if i["label"] == "Extra: TEST187_night_visit"]
        assert len(ex) == 1
        assert ex[0]["qty"] == 5 and ex[0]["amount"] == 250


# --- Route depots + (0,0) customer location
class TestRoute:
    def test_depots_sources(self, s):
        r = s.get(f"{BASE_URL}/api/operations/route-depots")
        assert r.status_code == 200
        d = r.json()
        srcs = {x["source"] for x in d}
        assert "drop" in srcs
        drops = [x for x in d if x["source"] == "drop"]
        assert all(isinstance(x["lat"], float) and isinstance(x["lng"], float) for x in drops)
        assert any(x["name"] == "Thirumala Drop" for x in drops)

    def test_delete_drop_404(self, s):
        r = s.get(f"{BASE_URL}/api/operations/route-depots")
        drop = next(x for x in r.json() if x["source"] == "drop")
        assert s.delete(f"{BASE_URL}/api/operations/route-depots/{drop['id']}").status_code == 404

    def test_extract_zero_location(self):
        import sys; sys.path.insert(0, "/app/backend")
        from sr_inbox_routes import _extract_customer_location as f
        assert f({"location": {"lat": 0, "lng": 0}}) is None
        assert f({"last_location": {"lat": 0, "lng": 0}, "location": {"lat": 8.5, "lng": 76.9}}) == {"lat": 8.5, "lng": 76.9}
        assert f({"location": {"lat": "0", "lng": "0"}}) is None
        assert f({"location": {"lat": 8.5, "lng": 76.9}}) == {"lat": 8.5, "lng": 76.9}

    def test_sr_inbox_no_zero_locations(self, s):
        r = s.get(f"{BASE_URL}/api/operations/sr-inbox?lite=true")
        assert r.status_code == 200
        data = r.json()
        rows = data if isinstance(data, list) else data.get("items") or data.get("requests") or []
        for x in rows:
            loc = x.get("customer_location")
            if loc:
                assert not (abs(loc["lat"]) < 1 and abs(loc["lng"]) < 1)

    def test_staff_list(self, s):
        r = s.get(f"{BASE_URL}/api/staff")
        assert r.status_code == 200
        d = r.json(); rows = d if isinstance(d, list) else d.get("items", [])
        print({x.get("status") for x in rows}, len(rows))
        assert len(rows) >= 9
