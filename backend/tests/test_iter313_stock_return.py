# Iter 313: QR stock return — admins reclaim unsold packets back into free stock
import json
import os
import random

import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
TOK = json.load(open("/tmp/iter312_tokens.json"))
STAFF_TOK = open("/app/memory/.staff_tok").read().strip()
STAFF_ID = "de81496b-5017-4992-8ec7-063397f9a674"
TID = "tenant_rescigo_default"


def _env(k):
    for line in open("/app/backend/.env"):
        if line.startswith(k + "="):
            return line.split("=", 1)[1].strip().strip('"')


mdb = MongoClient(_env("MONGO_URL"))[_env("DB_NAME")]
SA = {"Authorization": f"Bearer {TOK['superadmin']}"}
MG = {"Authorization": f"Bearer {TOK['manager']}"}
OF = {"Authorization": f"Bearer {TOK['office_staff']}"}
ST = {"Authorization": f"Bearer {STAFF_TOK}"}
S = {"batch": [], "cust": [], "challans": [], "invoices": []}


@pytest.fixture(scope="module", autouse=True)
def cleanup():
    import uuid
    cid = str(uuid.uuid4())
    mdb.customers.insert_one({"id": cid, "tenant_id": TID, "name": "TEST_ZR Buyer", "phone": "9000000413",
                              "customer_code": "TESTZR01", "status": "active", "address": "TEST"})
    S["cust"].append(cid); S["cid"] = cid
    yield
    mdb.qr_packets.delete_many({"batch_id": {"$in": S["batch"]}})
    mdb.qr_bags.delete_many({"batch_id": {"$in": S["batch"]}})
    mdb.qr_batches.delete_many({"id": {"$in": S["batch"]}})
    mdb.delivery_challans.delete_many({"id": {"$in": S["challans"]}})
    mdb.invoices.delete_many({"id": {"$in": S["invoices"]}})
    mdb.customers.delete_many({"id": {"$in": S["cust"]}})


def _avail(bid):
    return next(x for x in requests.get(f"{API}/qr-stock/batch-availability", headers=SA).json() if x["id"] == bid)["available"]


def test_setup_batch_and_allocate():
    start = random.randint(100000, 900000)
    r = requests.post(f"{API}/qr-batches", headers=SA, json={
        "waste_category": "BMW", "colour_code": "yellow", "prefix": "ZR", "start_number": start, "count": 30,
        "price_per_bag": 10, "batch_label": "TEST_ZR return batch", "stock_only": True})
    assert r.status_code in (200, 201), r.text
    S["bid"] = r.json()["id"]; S["batch"].append(S["bid"])
    r = requests.post(f"{API}/qr-stock/allocate", headers=SA, json={"holder_kind": "field_staff", "holder_id": STAFF_ID,
                                                                     "batch_id": S["bid"], "count": 30, "pack_size": 10})
    assert r.status_code == 200, r.text
    S["pk"] = r.json()["packets"]
    assert len(S["pk"]) == 3 and _avail(S["bid"]) == 0


def test_sell_one_packet():
    r = requests.post(f"{API}/staff-app/store/sell", headers=ST, json={"customer_id": S["cid"], "packet_ids": [S["pk"][2]["id"]]})
    assert r.status_code == 200, r.text
    S["challans"].append(r.json()["challan_id"]); S["invoices"].append(r.json()["invoice_id"])


def test_return_validation_and_roles():
    pid = S["pk"][0]["id"]
    assert requests.post(f"{API}/qr-stock/packets/return", headers=SA, json={"packet_ids": [pid], "reason": "x"}).status_code == 422
    assert requests.post(f"{API}/qr-stock/packets/return", headers=SA, json={"packet_ids": [], "reason": "ok reason"}).status_code == 422
    assert requests.post(f"{API}/qr-stock/packets/return", headers=SA, json={"packet_ids": [pid]}).status_code == 422
    r = requests.post(f"{API}/qr-stock/packets/return", headers=ST, json={"packet_ids": [pid], "reason": "staff try"})
    assert r.status_code in (401, 403), r.status_code
    assert requests.post(f"{API}/qr-stock/packets/return", json={"packet_ids": [pid], "reason": "anon"}).status_code in (401, 403)
    assert mdb.qr_packets.find_one({"id": pid})["status"] == "in_stock"


def test_return_packets_manager():
    p0, p1, p2 = S["pk"]
    r = requests.post(f"{API}/qr-stock/packets/return", headers=MG,
                      json={"packet_ids": [p0["id"], p2["id"], "nonexistent-id"], "reason": "  TEST_ZR staff left  "})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["returned"] == [p0["packet_no"]]
    assert d["bags_returned"] == 10
    assert d["not_found"] == 1
    assert len(d["skipped"]) == 1 and p2["packet_no"] in d["skipped"][0] and "sold" in d["skipped"][0]
    pk = mdb.qr_packets.find_one({"id": p0["id"]})
    assert pk["status"] == "returned" and pk["return_reason"] == "TEST_ZR staff left"
    assert pk["returned_by"] and pk["returned_at"]
    bags = list(mdb.qr_bags.find({"id": {"$in": pk["bag_ids"]}}))
    assert len(bags) == 10 and all(b["status"] == "generated" for b in bags)
    assert all("packet_id" not in b and "holder_id" not in b and "holder_kind" not in b and "stocked_at" not in b for b in bags)
    assert _avail(S["bid"]) == 10
    # sold bags untouched
    assert mdb.qr_bags.count_documents({"packet_id": p2["id"], "status": "delivered"}) == 10


def test_return_again_skipped_and_office_role():
    p0, p1, _ = S["pk"]
    r = requests.post(f"{API}/qr-stock/packets/return", headers=SA, json={"packet_ids": [p0["id"]], "reason": "again"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["returned"] == [] and d["bags_returned"] == 0 and "returned" in d["skipped"][0]


def test_staff_store_after_return():
    p0, p1, _ = S["pk"]
    ids = {p["id"] for p in requests.get(f"{API}/staff-app/store/packets", headers=ST).json()}
    assert p0["id"] not in ids and p1["id"] in ids
    r = requests.post(f"{API}/staff-app/store/sell", headers=ST, json={"customer_id": S["cid"], "packet_ids": [p0["id"]]})
    assert r.status_code in (400, 409), r.text
    code = S["pk"][0]["first_code"]
    assert requests.get(f"{API}/staff-app/store/resolve", headers=ST, params={"code": code}).status_code == 404


def test_reallocate_returned_bags():
    r = requests.post(f"{API}/qr-stock/allocate", headers=SA, json={"holder_kind": "field_staff", "holder_id": STAFF_ID,
                                                                     "batch_id": S["bid"], "count": 10, "pack_size": 10})
    assert r.status_code == 200, r.text
    np = r.json()["packets"][0]
    assert np["first_code"] == S["pk"][0]["first_code"] and np["last_code"] == S["pk"][0]["last_code"]
    assert _avail(S["bid"]) == 0
    # old returned packet record keeps its returned status
    assert mdb.qr_packets.find_one({"id": S["pk"][0]["id"]})["status"] == "returned"
    S["pk_new"] = np


def test_duplicate_ids_not_found_count():
    """Duplicate ids in request should not be counted as not_found."""
    pid = S["pk"][1]["id"]
    r = requests.post(f"{API}/qr-stock/packets/return", headers=SA, json={"packet_ids": [pid, pid], "reason": "dup test"})
    assert r.status_code == 200
    d = r.json()
    assert d["returned"] == [S["pk"][1]["packet_no"]] and d["bags_returned"] == 10
    assert d["not_found"] == 0, f"not_found={d['not_found']} for duplicate ids"
