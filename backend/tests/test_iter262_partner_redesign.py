# Iter 262: health service partner redesign — road distance, partner fields, product category, multi-item order
import os, math, json, subprocess
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
APOLLO = "2954eaef-0159-48e9-a3a6-c9c4f4cb81b4"
TOK = json.loads(open("/tmp/tokens.txt").readline())


def hav(a, b, c, d):
    R = 6371.0
    p1, p2 = math.radians(a), math.radians(c)
    dp, dl = math.radians(c - a), math.radians(d - b)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * R * math.asin(math.sqrt(h))


@pytest.fixture(scope="module")
def cust():
    r = requests.post(f"{BASE_URL}/api/public/customer/login/otp", json={"phone": "9019069059"})
    otp = r.json()["dev_otp"]
    r = requests.post(f"{BASE_URL}/api/public/customer/login/verify", json={"phone": "9019069059", "otp": otp})
    assert r.status_code == 200
    s = requests.Session(); s.headers["Authorization"] = f"Bearer {r.json()['token']}"
    return s


@pytest.fixture(scope="module")
def admin():
    s = requests.Session(); s.headers["Authorization"] = f"Bearer {TOK['admin']}"
    return s


@pytest.fixture(scope="module")
def partner():
    s = requests.Session(); s.headers["Authorization"] = f"Bearer {TOK['partner']}"
    return s


# Partner list: new fields + road distance
class TestPartnerList:
    def test_list_fields_and_road(self, cust):
        r = cust.get(f"{BASE_URL}/api/me/partners", params={"subcategory": "pharmacy"}, timeout=40)
        assert r.status_code == 200
        ps = r.json()["partners"]
        assert len(ps) >= 1
        for p in ps:
            for k in ("home_delivery", "delivery_time_text", "offer_text", "highlight_text"):
                assert k in p
            assert isinstance(p["home_delivery"], bool)
        origin = r.json()["origin"]
        assert origin is not None
        withll = [p for p in ps if p.get("lat") is not None]
        assert withll
        for p in withll:
            assert p.get("route_source") in ("osrm", "google"), p
            assert p["road_distance_km"] >= p["distance_km"]
            assert p["travel_min"] > 0

    def test_list_near_override(self, cust):
        r = cust.get(f"{BASE_URL}/api/me/partners", params={"subcategory": "pharmacy", "near_lat": 8.50, "near_lng": 76.95}, timeout=40)
        assert r.status_code == 200
        p = next(x for x in r.json()["partners"] if x["id"] == APOLLO)
        assert p["road_distance_km"] > hav(8.50, 76.95, p["lat"], p["lng"])
        assert r.json()["origin"]["lat"] == 8.50

    def test_detail_road(self, cust):
        r = cust.get(f"{BASE_URL}/api/me/partners/{APOLLO}", timeout=40)
        assert r.status_code == 200
        d = r.json()
        assert d.get("road_distance_km") and d.get("travel_min")
        assert "commission_pct" not in d


# Admin partner fields
class TestAdminFields:
    def test_put_fields_roundtrip(self, admin, cust):
        orig = admin.get(f"{BASE_URL}/api/admin/service-partners/{APOLLO}").json()
        orig = orig.get("partner", orig)
        body = {"home_delivery": True, "delivery_time_text": "TEST_30–45 mins", "offer_text": "TEST_Flat 10% off", "highlight_text": "TEST_Genuine"}
        r = admin.put(f"{BASE_URL}/api/admin/service-partners/{APOLLO}", json=body)
        assert r.status_code == 200, r.text
        p = next(x for x in cust.get(f"{BASE_URL}/api/me/partners", params={"subcategory": "pharmacy"}).json()["partners"] if x["id"] == APOLLO)
        assert p["home_delivery"] is True and p["offer_text"] == "TEST_Flat 10% off"
        assert p["delivery_time_text"] == "TEST_30–45 mins" and p["highlight_text"] == "TEST_Genuine"
        # revert (try with False/empty strings)
        rv = {"home_delivery": bool(orig.get("home_delivery")), "delivery_time_text": orig.get("delivery_time_text") or "",
              "offer_text": orig.get("offer_text") or "", "highlight_text": orig.get("highlight_text") or ""}
        r = admin.put(f"{BASE_URL}/api/admin/service-partners/{APOLLO}", json=rv)
        assert r.status_code == 200
        p = next(x for x in cust.get(f"{BASE_URL}/api/me/partners", params={"subcategory": "pharmacy"}).json()["partners"] if x["id"] == APOLLO)
        assert p["home_delivery"] is False
        assert not p["offer_text"], f"offer_text not cleared: {p['offer_text']!r}"

    def test_offer_too_long(self, admin):
        r = admin.put(f"{BASE_URL}/api/admin/service-partners/{APOLLO}", json={"offer_text": "x" * 120})
        assert r.status_code == 422


# Partner product category + multi-item order
class TestProductsAndOrder:
    def test_product_crud_and_multi_order(self, partner, cust):
        ids = []
        try:
            for cat, price in (("otc", 50), ("baby_care", 120)):
                r = partner.post(f"{BASE_URL}/api/service-partners/me/products", json={
                    "name": f"TEST_{cat}_item", "type": "sale", "price": price, "stock": 10,
                    "product_category": cat, "pack_info": "Strip of 10", "image_url": "https://example.com/x.png"})
                assert r.status_code == 200, r.text
                d = r.json(); ids.append(d["id"])
                assert d["product_category"] == cat and d["pack_info"] == "Strip of 10"
            r = partner.put(f"{BASE_URL}/api/service-partners/me/products/{ids[1]}", json={"product_category": "wellness", "pack_info": "Bottle 200ml"})
            assert r.status_code == 200 and r.json()["product_category"] == "wellness"
            prods = cust.get(f"{BASE_URL}/api/me/partners/{APOLLO}/products").json()["products"]
            mine = {p["id"]: p for p in prods if p["id"] in ids}
            assert mine[ids[1]]["product_category"] == "wellness" and mine[ids[1]]["pack_info"] == "Bottle 200ml"
            r = cust.post(f"{BASE_URL}/api/me/orders", json={"partner_id": APOLLO, "items": [
                {"product_id": ids[0], "qty": 2}, {"product_id": ids[1], "qty": 1}],
                "delivery_address": "TEST_addr", "payment_method": "cod"})
            assert r.status_code == 200, r.text
            o = r.json()
            items = o.get("items") or o.get("line_items")
            assert len(items) == 2
            assert abs(float(o.get("subtotal", o.get("total", 0))) - 220) < 0.01, o
            c = cust.post(f"{BASE_URL}/api/me/orders/{o['id']}/cancel")
            assert c.status_code == 200
        finally:
            for i in ids:
                partner.delete(f"{BASE_URL}/api/service-partners/me/products/{i}")

    def test_invalid_category_accepted(self, partner):
        r = partner.post(f"{BASE_URL}/api/service-partners/me/products", json={
            "name": "TEST_badcat", "type": "sale", "price": 1, "product_category": "zzz_bogus"})
        if r.status_code == 200:
            partner.delete(f"{BASE_URL}/api/service-partners/me/products/{r.json()['id']}")
        assert r.status_code in (400, 422), "product_category not validated against allowed list"
