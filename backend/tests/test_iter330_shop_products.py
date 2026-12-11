# Iter 330: customer shop catalogue (GET /api/me/shop/products) + COD order placement used by /me/checkout
import os, sys, json, asyncio
import pytest
import requests
from dotenv import load_dotenv

sys.path.insert(0, "/app/backend")
load_dotenv("/app/frontend/.env")
load_dotenv("/app/backend/.env")
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")

CUST = json.load(open("/tmp/ctok.json"))
PARA_ID = "966ca3cb-f86a-4c34-8257-c799eb08de8d"
APOLLO = "2954eaef-0159-48e9-a3a6-c9c4f4cb81b4"


@pytest.fixture(scope="module")
def cs():
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {CUST['token']}"})
    return s


@pytest.fixture(scope="module")
def created_orders():
    ids = []
    yield ids
    if ids:
        from motor.motor_asyncio import AsyncIOMotorClient
        async def clean():
            db = AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
            for oid in ids:
                o = await db.partner_orders.find_one({"id": oid}, {"_id": 0, "items": 1})
                await db.partner_orders.delete_one({"id": oid})
                # restore stock decremented by the order (if any)
                for it in (o or {}).get("items", []):
                    await db.partner_products.update_one(
                        {"id": it["product_id"], "stock": {"$ne": None}}, {"$inc": {"stock": it["qty"]}})
        asyncio.run(clean())


class TestShopProducts:
    def test_requires_auth(self):
        r = requests.get(f"{BASE_URL}/api/me/shop/products?subcategory=pharmacy")
        assert r.status_code in (401, 403)

    def test_pharmacy_list(self, cs):
        r = cs.get(f"{BASE_URL}/api/me/shop/products", params={"subcategory": "pharmacy"})
        assert r.status_code == 200
        rows = r.json()["products"]
        ids = [p["id"] for p in rows]
        assert PARA_ID in ids
        p = next(x for x in rows if x["id"] == PARA_ID)
        assert p["partner_name"] and isinstance(p["partner_name"], str)
        assert "_id" not in p
        assert all(x.get("is_active") for x in rows)

    def test_search_q(self, cs):
        r = cs.get(f"{BASE_URL}/api/me/shop/products", params={"subcategory": "pharmacy", "q": "paracet"})
        rows = r.json()["products"]
        assert [p["id"] for p in rows] == [PARA_ID]

    def test_search_no_match(self, cs):
        r = cs.get(f"{BASE_URL}/api/me/shop/products", params={"subcategory": "pharmacy", "q": "zzqqxx"})
        assert r.status_code == 200 and r.json()["products"] == []

    def test_regex_injection_safe(self, cs):
        r = cs.get(f"{BASE_URL}/api/me/shop/products", params={"subcategory": "pharmacy", "q": ".*("})
        assert r.status_code == 200 and r.json()["products"] == []

    def test_subcategory_filter(self, cs):
        r = cs.get(f"{BASE_URL}/api/me/shop/products", params={"subcategory": "biohazard_store,equipment_sale"})
        assert r.status_code == 200
        assert PARA_ID not in [p["id"] for p in r.json()["products"]]

    def test_comma_list(self, cs):
        r = cs.get(f"{BASE_URL}/api/me/shop/products", params={"subcategory": "equipment_rental, pharmacy"})
        assert PARA_ID in [p["id"] for p in r.json()["products"]]

    def test_limit(self, cs):
        r = cs.get(f"{BASE_URL}/api/me/shop/products", params={"subcategory": "pharmacy", "limit": 1})
        assert len(r.json()["products"]) == 1
        r = cs.get(f"{BASE_URL}/api/me/shop/products", params={"subcategory": "pharmacy", "limit": 100000})
        assert r.status_code == 200 and len(r.json()["products"]) <= 60
        r = cs.get(f"{BASE_URL}/api/me/shop/products", params={"subcategory": "pharmacy", "limit": -5})
        assert r.status_code == 200 and len(r.json()["products"]) <= 1


class TestCODOrder:
    def test_place_cod_order(self, cs, created_orders):
        r = cs.post(f"{BASE_URL}/api/me/orders", json={
            "partner_id": APOLLO, "items": [{"product_id": PARA_ID, "qty": 1}],
            "delivery_address": "TEST_ 12 MG Road, Bengaluru 560001", "payment_method": "cod",
            "customer_notes": "TEST_iter330"})
        assert r.status_code == 200, r.text
        d = r.json()
        created_orders.append(d["id"])
        assert d["partner_id"] == APOLLO
        assert d.get("payment_method") == "cod"
        g = cs.get(f"{BASE_URL}/api/me/orders")
        assert g.status_code == 200
        body = g.json()
        rows = body.get("orders", body) if isinstance(body, dict) else body
        assert d["id"] in [o["id"] for o in rows]

    def test_wrong_partner_product(self, cs):
        r = cs.post(f"{BASE_URL}/api/me/orders", json={
            "partner_id": "9e705f6a-02c5-4619-a973-56bf5e9cdf90", "items": [{"product_id": PARA_ID, "qty": 1}],
            "delivery_address": "TEST_ addr long", "payment_method": "cod"})
        assert r.status_code in (400, 404)
