# QR Bag & Inventory: stock allocation (admin) + field-staff Store sale + bag-request online-only
import os
import random
import uuid

import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
SA_TOK = open("/app/memory/.sa_tok").read().strip()
STAFF_TOK = open("/app/memory/.staff_tok").read().strip()
STAFF_ID = "de81496b-5017-4992-8ec7-063397f9a674"
TID = "tenant_rescigo_default"


def _env(k):
    for line in open("/app/backend/.env"):
        if line.startswith(k + "="):
            return line.split("=", 1)[1].strip().strip('"')


mdb = MongoClient(_env("MONGO_URL"))[_env("DB_NAME")]
SA = {"Authorization": f"Bearer {SA_TOK}"}
ST = {"Authorization": f"Bearer {STAFF_TOK}"}
CREATED = {"batch": [], "sp": [], "cust": [], "packets": [], "challans": [], "invoices": []}
STATE = {}


@pytest.fixture(scope="module", autouse=True)
def setup_and_cleanup():
    # TEST_ customer + TEST_ biohazard store partner directly in DB (no messages sent)
    cid, spid = str(uuid.uuid4()), str(uuid.uuid4())
    mdb.customers.insert_one({"id": cid, "tenant_id": TID, "name": "TEST_Store Buyer", "phone": "9000000123",
                              "customer_code": "TESTQS01", "status": "active", "address": "TEST addr"})
    mdb.service_partners.insert_one({"id": spid, "tenant_id": TID, "name": "TEST_Bio Store",
                                     "business_name": "TEST_Bio Store", "subcategory": "biohazard_store",
                                     "phone": "9000000124", "is_active": True})
    CREATED["cust"].append(cid); CREATED["sp"].append(spid)
    STATE["cid"], STATE["spid"] = cid, spid
    yield
    mdb.qr_bags.delete_many({"batch_id": {"$in": CREATED["batch"]}})
    mdb.qr_batches.delete_many({"id": {"$in": CREATED["batch"]}})
    mdb.qr_packets.delete_many({"batch_id": {"$in": CREATED["batch"]}})
    mdb.delivery_challans.delete_many({"id": {"$in": CREATED["challans"]}})
    mdb.invoices.delete_many({"id": {"$in": CREATED["invoices"]}})
    mdb.customers.delete_many({"id": {"$in": CREATED["cust"]}})
    mdb.service_partners.delete_many({"id": {"$in": CREATED["sp"]}})


def test_holders_kinds():
    for k in ("retailer", "field_staff", "delivery"):
        r = requests.get(f"{API}/qr-stock/holders", params={"kind": k}, headers=SA)
        assert r.status_code == 200, r.text
        assert isinstance(r.json(), list)
    rr = requests.get(f"{API}/qr-stock/holders", params={"kind": "retailer"}, headers=SA).json()
    assert any(h["id"] == STATE["spid"] and h["name"] == "TEST_Bio Store" for h in rr)
    fs = requests.get(f"{API}/qr-stock/holders", params={"kind": "field_staff"}, headers=SA).json()
    assert any(h["id"] == STAFF_ID for h in fs)
    assert requests.get(f"{API}/qr-stock/holders", params={"kind": "bogus"}, headers=SA).status_code == 422
    assert requests.get(f"{API}/qr-stock/holders", params={"kind": "retailer"}, headers=ST).status_code in (401, 403)


def test_create_batch_and_availability():
    start = random.randint(100000, 900000)
    r = requests.post(f"{API}/qr-batches", headers=SA, json={
        "waste_category": "BMW", "colour_code": "yellow", "prefix": "TQS", "start_number": start,
        "count": 125, "price_per_bag": 12.5, "batch_label": "TEST_QS batch"})
    assert r.status_code in (200, 201), r.text
    bid = r.json()["id"]; CREATED["batch"].append(bid); STATE["bid"] = bid; STATE["start"] = start
    av = requests.get(f"{API}/qr-stock/batch-availability", headers=SA).json()
    b = next(x for x in av if x["id"] == bid)
    assert b["available"] == 125
    assert b["next_code"] == f"TQS{start:06d}"
    assert b["price_per_bag"] == 12.5


def test_allocate_errors():
    bid = STATE["bid"]
    r = requests.post(f"{API}/qr-stock/allocate", headers=SA, json={"holder_kind": "field_staff", "holder_id": "nope",
                                                                     "batch_id": bid, "count": 10, "pack_size": 10})
    assert r.status_code == 404
    r = requests.post(f"{API}/qr-stock/allocate", headers=SA, json={"holder_kind": "field_staff", "holder_id": STAFF_ID,
                                                                     "batch_id": bid, "count": 999, "pack_size": 10})
    assert r.status_code == 400 and "125" in r.text
    r = requests.post(f"{API}/qr-stock/allocate", headers=SA, json={"holder_kind": "field_staff", "holder_id": STAFF_ID,
                                                                     "batch_id": bid, "count": 10, "pack_size": 15})
    assert r.status_code == 422
    # wrong kind for holder (staff id as retailer)
    r = requests.post(f"{API}/qr-stock/allocate", headers=SA, json={"holder_kind": "retailer", "holder_id": STAFF_ID,
                                                                     "batch_id": bid, "count": 10, "pack_size": 10})
    assert r.status_code == 404


def test_allocate_field_staff_pack10_consecutive():
    s = STATE["start"]
    r = requests.post(f"{API}/qr-stock/allocate", headers=SA, json={"holder_kind": "field_staff", "holder_id": STAFF_ID,
                                                                     "batch_id": STATE["bid"], "count": 25, "pack_size": 10})
    assert r.status_code == 200, r.text
    pk = r.json()["packets"]
    assert [p["count"] for p in pk] == [10, 10, 5]
    assert pk[0]["first_code"] == f"TQS{s:06d}" and pk[0]["last_code"] == f"TQS{s+9:06d}"
    assert pk[1]["first_code"] == f"TQS{s+10:06d}" and pk[2]["last_code"] == f"TQS{s+24:06d}"
    assert all(p["packet_no"].startswith("PK-") and p["status"] == "in_stock" for p in pk)
    assert all("bag_ids" not in p and "_id" not in p for p in pk)
    STATE["pk"] = pk
    bags = list(mdb.qr_bags.find({"batch_id": STATE["bid"], "status": "stocked"}, {"packet_id": 1}))
    assert len(bags) == 25 and all(b.get("packet_id") for b in bags)


def test_allocate_retailer_pack50():
    r = requests.post(f"{API}/qr-stock/allocate", headers=SA, json={"holder_kind": "retailer", "holder_id": STATE["spid"],
                                                                     "batch_id": STATE["bid"], "count": 100, "pack_size": 50})
    assert r.status_code == 200, r.text
    assert [p["count"] for p in r.json()["packets"]] == [50, 50]
    av = next(x for x in requests.get(f"{API}/qr-stock/batch-availability", headers=SA).json() if x["id"] == STATE["bid"])
    assert av["available"] == 0
    r = requests.post(f"{API}/qr-stock/allocate", headers=SA, json={"holder_kind": "field_staff", "holder_id": STAFF_ID,
                                                                     "batch_id": STATE["bid"], "count": 1, "pack_size": 20})
    assert r.status_code == 400


def test_list_packets_filters():
    r = requests.get(f"{API}/qr-stock/packets", headers=SA, params={"holder_kind": "retailer", "holder_id": STATE["spid"]})
    assert r.status_code == 200 and len(r.json()) == 2
    allp = requests.get(f"{API}/qr-stock/packets", headers=SA).json()
    assert all("bag_ids" not in p for p in allp)


def test_staff_my_packets_and_resolve():
    r = requests.get(f"{API}/staff-app/store/packets", headers=ST)
    assert r.status_code == 200, r.text
    ids = {p["id"] for p in r.json()}
    assert {p["id"] for p in STATE["pk"]} <= ids
    assert all(p["holder_id"] == STAFF_ID for p in r.json())
    s = STATE["start"]
    r = requests.get(f"{API}/staff-app/store/resolve", headers=ST, params={"code": f"tqs{s+12:06d}"})
    assert r.status_code == 200 and r.json()["id"] == STATE["pk"][1]["id"]
    # retailer's bag -> 404
    r = requests.get(f"{API}/staff-app/store/resolve", headers=ST, params={"code": f"TQS{s+60:06d}"})
    assert r.status_code == 404
    r = requests.get(f"{API}/staff-app/store/resolve", headers=ST, params={"code": "NOPE000000"})
    assert r.status_code == 404


def test_sell_packets():
    pk = STATE["pk"]
    r = requests.post(f"{API}/staff-app/store/sell", headers=ST,
                      json={"customer_id": STATE["cid"], "packet_ids": [pk[2]["id"], pk[0]["id"]]})
    assert r.status_code == 200, r.text
    d = r.json()
    CREATED["challans"].append(d["challan_id"]); CREATED["invoices"].append(d["invoice_id"])
    assert d["bags"] == 15 and d["packets"] == 2 and d["total"] == 187.5
    assert d["payment_link_url"]
    ch = mdb.delivery_challans.find_one({"id": d["challan_id"]})
    assert ch["source"] == "field_store" and ch["status"] == "delivered" and ch["count"] == 15
    assert ch["total_cost"] == 187.5 and "→" in ch["ranges"] and ch["invoice_id"] == d["invoice_id"]
    inv = mdb.invoices.find_one({"id": d["invoice_id"]})
    assert inv["source"] == "qr_store_sale" and inv["payment_status"] == "unpaid"
    assert len(inv["items"]) == 2 and inv["items"][0]["quantity"] == 10 and inv["items"][0]["rate"] == 12.5
    assert inv["items"][0]["amount"] == 125 and inv["field_staff_name"]
    assert mdb.qr_packets.count_documents({"id": {"$in": [pk[0]["id"], pk[2]["id"]]}, "status": "sold"}) == 2
    assert mdb.qr_bags.count_documents({"packet_id": {"$in": [pk[0]["id"], pk[2]["id"]]}, "status": "delivered",
                                        "customer_id": STATE["cid"]}) == 15
    STATE["sale"] = d


def test_sell_again_rejected():
    pk = STATE["pk"]
    r = requests.post(f"{API}/staff-app/store/sell", headers=ST,
                      json={"customer_id": STATE["cid"], "packet_ids": [pk[0]["id"]]})
    assert r.status_code in (400, 409)
    r = requests.post(f"{API}/staff-app/store/sell", headers=ST, json={"customer_id": "nope", "packet_ids": [pk[1]["id"]]})
    assert r.status_code == 404
    r = requests.post(f"{API}/staff-app/store/sell", headers=ST, json={"customer_id": STATE["cid"], "packet_ids": []})
    assert r.status_code == 422
    # sold packet no longer in own stock
    ids = {p["id"] for p in requests.get(f"{API}/staff-app/store/packets", headers=ST).json()}
    assert pk[0]["id"] not in ids and pk[1]["id"] in ids


def test_challans_list_includes_store_challan():
    r = requests.get(f"{API}/delivery-challans", headers=SA)
    assert r.status_code == 200, r.text[:300]
    rows = r.json()
    ch = next((c for c in rows if c.get("id") == STATE["sale"]["challan_id"]), None)
    assert ch and ch["source"] == "field_store" and "bag_ids" not in ch


def test_bag_request_cod_rejected():
    import sys
    sys.path.insert(0, "/app/backend")
    from core import create_customer_token
    tok = create_customer_token(STATE["cid"], "9000000123", TID)
    h = {"Authorization": f"Bearer {tok}"}
    r = requests.post(f"{API}/me/bag-requests", headers=h,
                      json={"waste_category": "BMW", "colour_code": "yellow", "quantity": 1,
                            "acknowledged": True, "payment_mode": "cod"})
    assert r.status_code == 422, r.text[:300]
