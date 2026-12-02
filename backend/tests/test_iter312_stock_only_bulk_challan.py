# Iter 312: stock_only QR batches (customer vs stock channel) + bulk challan assign
import json
import os
import random
import uuid

import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
TOK = json.load(open("/tmp/iter312_tokens.json"))
SA = {"Authorization": f"Bearer {TOK['superadmin']}"}
MG = {"Authorization": f"Bearer {TOK['manager']}"}
OF = {"Authorization": f"Bearer {TOK['office_staff']}"}
TID = "tenant_rescigo_default"


def _env(k):
    for line in open("/app/backend/.env"):
        if line.startswith(k + "="):
            return line.split("=", 1)[1].strip().strip('"')


mdb = MongoClient(_env("MONGO_URL"))[_env("DB_NAME")]
CREATED = {"batch": [], "cust": [], "challans": [], "packets": [], "invoices": []}
S = {}
PFX = "ZT" + "".join(random.choice("ABCDEFGHJK") for _ in range(3))


@pytest.fixture(scope="module", autouse=True)
def setup_and_cleanup():
    cid = str(uuid.uuid4())
    mdb.customers.insert_one({"id": cid, "tenant_id": TID, "name": "TEST_Iter312 Cust", "phone": "9000000312",
                              "customer_code": "TEST312", "status": "active", "address": "TEST addr"})
    CREATED["cust"].append(cid)
    S["cid"] = cid
    fs = mdb.field_staff.find_one({"tenant_id": TID, "status": "active", "deleted_at": {"$in": [None, ""]}},
                                  {"_id": 0, "id": 1, "name": 1})
    S["fs"] = fs
    pds = mdb.partner_delivery_staff.find_one({"tenant_id": TID, "is_active": {"$ne": False}}, {"_id": 0, "id": 1, "name": 1})
    S["pds"] = pds
    yield
    ch_ids = CREATED["challans"] + [c["id"] for c in mdb.delivery_challans.find({"customer_id": cid}, {"id": 1})]
    inv = [c.get("invoice_id") for c in mdb.delivery_challans.find({"id": {"$in": ch_ids}}, {"invoice_id": 1})]
    mdb.invoices.delete_many({"id": {"$in": [i for i in inv if i]}})
    mdb.delivery_challans.delete_many({"id": {"$in": ch_ids}})
    mdb.qr_packets.delete_many({"batch_id": {"$in": CREATED["batch"]}})
    mdb.qr_bags.delete_many({"batch_id": {"$in": CREATED["batch"]}})
    mdb.qr_batches.delete_many({"id": {"$in": CREATED["batch"]}})
    mdb.customers.delete_many({"id": {"$in": CREATED["cust"]}})


def _mk_batch(stock_only, start, price=11.0, hdr=SA):
    r = requests.post(f"{API}/qr-batches", headers=hdr, json={
        "waste_category": "BMW", "colour_code": "yellow", "prefix": PFX, "start_number": start, "count": 10,
        "price_per_bag": price, "batch_label": f"TEST_{PFX}_{start}", "stock_only": stock_only})
    assert r.status_code == 200, r.text
    b = r.json().get("batch", r.json())
    CREATED["batch"].append(b["id"])
    return b


# --- batch channel ---
def test_create_batches_store_stock_only():
    S["cust_b"] = _mk_batch(False, 1)
    S["stock_b"] = _mk_batch(True, 101, price=99.0)
    lst = requests.get(f"{API}/qr-batches", headers=SA).json()
    lst = lst if isinstance(lst, list) else lst.get("items", [])
    m = {b["id"]: b for b in lst}
    assert m[S["cust_b"]["id"]]["stock_only"] is False
    assert m[S["stock_b"]["id"]]["stock_only"] is True


def test_default_stock_only_false():
    r = requests.post(f"{API}/qr-batches", headers=SA, json={
        "waste_category": "BMW", "colour_code": "yellow", "prefix": PFX, "start_number": 201, "count": 2,
        "price_per_bag": 5})
    assert r.status_code == 200, r.text
    b = r.json().get("batch", r.json())
    CREATED["batch"].append(b["id"])
    assert mdb.qr_batches.find_one({"id": b["id"]})["stock_only"] is False


def test_channel_toggle_superadmin_and_manager():
    bid = S["cust_b"]["id"]
    r = requests.patch(f"{API}/qr-batches/{bid}/channel", headers=SA, json={"stock_only": True})
    assert r.status_code == 200 and r.json()["stock_only"] is True
    assert mdb.qr_batches.find_one({"id": bid})["stock_only"] is True
    r = requests.patch(f"{API}/qr-batches/{bid}/channel", headers=MG, json={"stock_only": False})
    assert r.status_code == 200, r.text
    assert mdb.qr_batches.find_one({"id": bid})["stock_only"] is False


def test_channel_toggle_office_forbidden_and_404():
    r = requests.patch(f"{API}/qr-batches/{S['cust_b']['id']}/channel", headers=OF, json={"stock_only": True})
    assert r.status_code in (401, 403)
    r = requests.patch(f"{API}/qr-batches/nope-{uuid.uuid4()}/channel", headers=SA, json={"stock_only": True})
    assert r.status_code == 404


# --- assign-range ---
def test_assign_range_stock_only_blocked():
    r = requests.post(f"{API}/qr-bags/assign-range", headers=SA, json={
        "customer_id": S["cid"], "batch_id": S["stock_b"]["id"], "start_number": 101, "count": 2})
    assert r.status_code == 400
    assert "Assign Stock" in r.text


def test_assign_range_customer_batch_ok():
    r = requests.post(f"{API}/qr-bags/assign-range", headers=SA, json={
        "customer_id": S["cid"], "batch_id": S["cust_b"]["id"], "start_number": 1, "count": 3})
    assert r.status_code == 200, r.text
    d = r.json()
    if d.get("challan", {}).get("id"):
        CREATED["challans"].append(d["challan"]["id"])
    assert mdb.qr_bags.count_documents({"batch_id": S["cust_b"]["id"], "customer_id": S["cid"]}) == 3


# --- pricing ignores stock_only ---
def test_pricing_ignores_stock_only():
    import sys
    for k in ("MONGO_URL", "DB_NAME", "JWT_SECRET", "JWT_SECRET_KEY"):
        v = _env(k)
        if v:
            os.environ.setdefault(k, v)
    for line in open("/app/backend/.env"):
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"'))
    sys.path.insert(0, "/app/backend")
    from core import create_customer_token
    tok = create_customer_token(S["cid"], "9000000312", TID)
    r = requests.get(f"{API}/me/bag-requests/pricing", headers={"Authorization": f"Bearer {tok}"},
                     params={"waste_category": "BMW", "colour_code": "yellow", "quantity": 10})
    assert r.status_code == 200, r.text
    d = r.json()
    print("pricing", d)
    unit = d.get("unit_price", d.get("price_per_bag"))
    assert unit != 99.0  # newest stock_only batch (99) must be ignored
    assert unit == 5.0   # newest customer batch


# --- allocate ---
def test_allocate_non_stock_only_blocked():
    fs = S["fs"]
    r = requests.post(f"{API}/qr-stock/allocate", headers=SA, json={
        "holder_kind": "field_staff", "holder_id": fs["id"], "batch_id": S["cust_b"]["id"], "count": 2, "pack_size": 10})
    assert r.status_code == 400
    assert "Stock only" in r.text


def test_allocate_stock_only_ok():
    fs = S["fs"]
    r = requests.post(f"{API}/qr-stock/allocate", headers=SA, json={
        "holder_kind": "field_staff", "holder_id": fs["id"], "batch_id": S["stock_b"]["id"], "count": 10, "pack_size": 10})
    assert r.status_code == 200, r.text
    assert mdb.qr_bags.count_documents({"batch_id": S["stock_b"]["id"], "status": "stocked"}) == 10
    av = {b["id"]: b for b in requests.get(f"{API}/qr-stock/batch-availability", headers=SA).json()}
    assert av[S["stock_b"]["id"]]["stock_only"] is True and av[S["stock_b"]["id"]]["available"] == 0


# --- bulk challan assign ---
def _mk_challans():
    ids = []
    for i, st in enumerate(["assigned", "out_for_delivery", "delivered"]):
        cid = str(uuid.uuid4())
        mdb.delivery_challans.insert_one({"id": cid, "tenant_id": TID, "challan_no": f"TEST-312-{PFX}-{i}",
                                          "customer_id": S["cid"], "customer_name": "TEST_Iter312 Cust",
                                          "count": 0, "bag_ids": [], "total_cost": 0, "status": st,
                                          "delivery_date": "2026-01-01", "created_at": "2026-12-01T00:00:00+00:00"})
        CREATED["challans"].append(cid)
        ids.append(cid)
    return ids


def test_bulk_assign_field_staff():
    ids = _mk_challans()
    S["bulk_ids"] = ids
    fs = S["fs"]
    r = requests.post(f"{API}/delivery-challans/bulk-assign", headers=SA, json={
        "challan_ids": ids, "assignee_kind": "field_staff", "assignee_id": fs["id"], "delivery_date": "2026-12-20"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["assigned"] == 2
    assert d["skipped_delivered"] == [f"TEST-312-{PFX}-2"]
    assert d["assignee_name"] == fs["name"]
    for cid in ids[:2]:
        c = mdb.delivery_challans.find_one({"id": cid})
        assert c["assigned_staff_id"] == fs["id"] and c["status"] == "out_for_delivery"
        assert c["delivery_date"] == "2026-12-20" and c["assignee_name"] == fs["name"]
    dl = mdb.delivery_challans.find_one({"id": ids[2]})
    assert dl["status"] == "delivered" and dl["delivery_date"] == "2026-01-01"


def test_bulk_assign_unknown_assignee_404():
    r = requests.post(f"{API}/delivery-challans/bulk-assign", headers=SA, json={
        "challan_ids": S["bulk_ids"], "assignee_kind": "field_staff", "assignee_id": "nope", "delivery_date": "2026-12-20"})
    assert r.status_code == 404


def test_bulk_assign_bad_date_422():
    r = requests.post(f"{API}/delivery-challans/bulk-assign", headers=SA, json={
        "challan_ids": S["bulk_ids"], "assignee_kind": "field_staff", "assignee_id": S["fs"]["id"], "delivery_date": "20-12-2026"})
    assert r.status_code == 422


def test_holders_delivery_partner_kind_used_by_ui():
    # BulkChallanAssign UI calls /qr-stock/holders?kind=delivery_partner
    r = requests.get(f"{API}/qr-stock/holders", params={"kind": "delivery_partner"}, headers=SA)
    assert r.status_code == 200, f"UI partner list call fails: {r.status_code} {r.text[:200]}"


def test_bulk_assign_delivery_partner_from_holders_list():
    # partner listed by /qr-stock/holders?kind=delivery must be assignable
    holders = requests.get(f"{API}/qr-stock/holders", params={"kind": "delivery"}, headers=SA).json()
    if not holders:
        pytest.skip("no delivery holders")
    p = holders[0]
    r = requests.post(f"{API}/delivery-challans/bulk-assign", headers=SA, json={
        "challan_ids": S["bulk_ids"][:1], "assignee_kind": "delivery_partner", "assignee_id": p["id"],
        "delivery_date": "2026-12-21"})
    assert r.status_code == 200, f"partner {p['id']} from holders list -> {r.status_code} {r.text}"
    c = mdb.delivery_challans.find_one({"id": S["bulk_ids"][0]})
    assert c["delivery_partner_id"] == p["id"] and c["assigned_staff_id"] is None
