# Iter 315: QR batch GST + cost→expense, QRG bills, PDF, store summary, qr-settings prepay, bulk manual delivery
# Run: cd /app/backend && set -a; . ./.env; set +a; REACT_APP_BACKEND_URL=... PYTHONPATH=. pytest tests/test_iter315_qr_gst_cost_prepay_manual.py -p no:xdist
import asyncio
import os
import random
import uuid
from datetime import date

import pytest
import requests
from pymongo import MongoClient

from core import create_access_token, create_customer_token

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
TID = "tenant_rescigo_default"
STAFF_TOK = open("/app/memory/.staff_tok").read().strip()
STAFF_ID = "de81496b-5017-4992-8ec7-063397f9a674"
mdb = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
ST = {"Authorization": f"Bearer {STAFF_TOK}"}
S: dict = {}
C = {"batch": [], "cust": [], "inv": [], "ch": [], "br": [], "plinks": []}


def _sa():
    u = mdb.users.find_one({"role": "superadmin", "tenant_id": TID, "is_active": {"$ne": False},
                            "deleted_at": {"$in": [None, ""]}})
    return {"Authorization": f"Bearer {create_access_token(u['id'], u['email'], u['role'], u['tenant_id'])}"}


SA = _sa()


@pytest.fixture(scope="module", autouse=True)
def setup_cleanup():
    cid = str(uuid.uuid4())  # no phone/email -> Razorpay will not notify anybody
    mdb.customers.insert_one({"id": cid, "tenant_id": TID, "name": "TEST_ZG Buyer", "phone": "", "email": "",
                              "customer_code": f"TESTZG{random.randint(1000, 9999)}", "status": "approved",
                              "address": "TEST addr"})
    C["cust"].append(cid)
    S["cid"] = cid
    S["ctok"] = {"Authorization": f"Bearer {create_customer_token(cid, '', TID)}"}
    S["orig_settings"] = requests.get(f"{API}/qr-settings", headers=SA).json()
    yield
    requests.put(f"{API}/qr-settings", headers=SA, json={"require_prepaid_bag_request": True})
    for inv in mdb.invoices.find({"id": {"$in": C["inv"]}}, {"rzp_payment_link_id": 1}):
        if inv.get("rzp_payment_link_id"):
            C["plinks"].append(inv["rzp_payment_link_id"])
    for br in mdb.bag_requests.find({"id": {"$in": C["br"]}}, {"rzp_payment_link_id": 1}):
        if br.get("rzp_payment_link_id"):
            C["plinks"].append(br["rzp_payment_link_id"])
    try:
        from payment_providers import _rzp_client
        rzp = _rzp_client()
        for pl in set(C["plinks"]):
            try:
                rzp.payment_link.cancel(pl)
                print("cancelled", pl)
            except Exception as e:  # noqa
                print("cancel fail", pl, e)
    except Exception as e:  # noqa
        print("rzp client err", e)
    mdb.expenses.delete_many({"linked_source": "qr_batch", "linked_source_id": {"$in": C["batch"]}})
    mdb.qr_packets.delete_many({"batch_id": {"$in": C["batch"]}})
    mdb.qr_bags.delete_many({"batch_id": {"$in": C["batch"]}})
    mdb.qr_batches.delete_many({"id": {"$in": C["batch"]}})
    mdb.delivery_challans.delete_many({"customer_id": {"$in": C["cust"]}})
    mdb.invoices.delete_many({"customer_id": {"$in": C["cust"]}})
    mdb.bag_requests.delete_many({"id": {"$in": C["br"]}})
    mdb.customers.delete_many({"id": {"$in": C["cust"]}})


def _mk_batch(count=20, price=18, gst=18, inc=True, cost=5, stock_only=False, colour="yellow"):
    start = random.randint(100000, 899999)
    r = requests.post(f"{API}/qr-batches", headers=SA, json={
        "waste_category": "BMW", "colour_code": colour, "prefix": "ZG", "start_number": start, "count": count,
        "price_per_bag": price, "batch_label": f"TEST_ZG {start}", "gst_rate": gst, "gst_inclusive": inc,
        "cost_per_bag": cost, "stock_only": stock_only})
    assert r.status_code == 200, r.text
    C["batch"].append(r.json()["id"])
    return r.json()["id"], start


# ---- GST + cost on batch create / finance edit ----
def test_create_batch_finance_and_expense():
    bid, start = _mk_batch()
    S["bid"], S["start"] = bid, start
    b = mdb.qr_batches.find_one({"id": bid})
    assert b["gst_rate"] == 18 and b["gst_inclusive"] is True and b["cost_per_bag"] == 5
    ex = list(mdb.expenses.find({"linked_source": "qr_batch", "linked_source_id": bid}))
    assert len(ex) == 1 and ex[0]["amount"] == 100 and ex[0]["expense_type"] == "QR bag purchase"
    assert ex[0]["approval_status"] == "Approved"
    S["exp_id"] = ex[0]["id"]


def test_create_batch_bad_gst_422():
    r = requests.post(f"{API}/qr-batches", headers=SA, json={
        "waste_category": "BMW", "colour_code": "yellow", "prefix": "ZG", "start_number": 1, "count": 1,
        "price_per_bag": 1, "gst_rate": 7})
    assert r.status_code in (400, 422), r.text


def test_finance_patch_updates_same_expense_and_voids():
    bid = S["bid"]
    r = requests.patch(f"{API}/qr-batches/{bid}/finance", headers=SA,
                       json={"gst_rate": 12, "gst_inclusive": False, "cost_per_bag": 7})
    assert r.status_code == 200, r.text
    assert r.json()["gst_rate"] == 12 and r.json()["gst_inclusive"] is False and "_id" not in r.json()
    ex = list(mdb.expenses.find({"linked_source": "qr_batch", "linked_source_id": bid}))
    assert len(ex) == 1 and ex[0]["id"] == S["exp_id"] and ex[0]["amount"] == 140
    r = requests.patch(f"{API}/qr-batches/{bid}/finance", headers=SA,
                       json={"gst_rate": 18, "gst_inclusive": True, "cost_per_bag": 0})
    assert r.status_code == 200
    ex = mdb.expenses.find_one({"id": S["exp_id"]})
    assert ex["approval_status"] == "Rejected"
    # restore cost -> same row re-approved
    requests.patch(f"{API}/qr-batches/{bid}/finance", headers=SA,
                   json={"gst_rate": 18, "gst_inclusive": True, "cost_per_bag": 5})
    ex = list(mdb.expenses.find({"linked_source": "qr_batch", "linked_source_id": bid}))
    assert len(ex) == 1 and ex[0]["approval_status"] == "Approved" and ex[0]["amount"] == 100


def test_finance_patch_rbac_and_validation():
    r = requests.patch(f"{API}/qr-batches/{S['bid']}/finance", headers=ST,
                       json={"gst_rate": 18, "gst_inclusive": True, "cost_per_bag": 1})
    assert r.status_code in (401, 403)
    r = requests.patch(f"{API}/qr-batches/{S['bid']}/finance", headers=SA,
                       json={"gst_rate": 7, "gst_inclusive": True, "cost_per_bag": 1})
    assert r.status_code == 422
    r = requests.patch(f"{API}/qr-batches/nope/finance", headers=SA,
                       json={"gst_rate": 5, "gst_inclusive": True, "cost_per_bag": 1})
    assert r.status_code == 404


def test_bulk_delete_voids_expense():
    bid, _ = _mk_batch(count=5, cost=3)
    ex = mdb.expenses.find_one({"linked_source_id": bid})
    assert ex and ex["amount"] == 15
    r = requests.post(f"{API}/qr-batches/bulk-delete", headers=SA, json={"batch_ids": [bid]})
    assert r.status_code == 200 and r.json()["deleted_count"] == 1
    ex = mdb.expenses.find_one({"id": ex["id"]})
    assert ex["approval_status"] == "Rejected"


# ---- QRG bill on assign-range ----
def test_assign_range_qrg_inclusive():
    rsg_before = (mdb.invoice_sequence.find_one({"tenant_id": TID}) or {}).get("seq")
    r = requests.post(f"{API}/qr-bags/assign-range", headers=SA, json={
        "customer_id": S["cid"], "batch_id": S["bid"], "start_number": S["start"], "count": 10})
    assert r.status_code == 200, r.text
    d = r.json()
    C["inv"].append(d["invoice_id"]); C["ch"].append(d["challan_id"])
    S["inv1"], S["ch1"] = d["invoice_id"], d["challan_id"]
    assert d["invoice_no"].startswith(f"QRG-{date.today().year}-")
    inv = mdb.invoices.find_one({"id": d["invoice_id"]})
    assert inv["subtotal"] == 152.54 and inv["gst_amount"] == 27.46 and inv["total"] == 180
    assert inv["bill_kind"] == "qr_bag" and inv["delivery_date"] is None
    it = inv["items"][0]
    assert it["batch_label"].startswith("TEST_ZG") and "→" in it["qr_ranges"]
    assert it["gst_rate"] == 18 and it["price_includes_gst"] is True and it["challan_no"] == d["challan_no"]
    ch = mdb.delivery_challans.find_one({"id": d["challan_id"]})
    assert ch["total_cost"] == 180
    rsg_after = (mdb.invoice_sequence.find_one({"tenant_id": TID}) or {}).get("seq")
    assert rsg_before == rsg_after


def test_qrg_invoice_pdf():
    r = requests.get(f"{API}/finance/invoices/{S['inv1']}/pdf", headers=SA)
    assert r.status_code == 200, r.text[:300]
    assert r.content[:4] == b"%PDF"
    r = requests.get(f"{API}/me/invoices/{S['inv1']}/pdf", headers=S["ctok"])
    assert r.status_code == 200, r.text[:300]


# ---- Bulk manual delivery ----
def test_bulk_mark_delivered_validation():
    base = {"challan_ids": [S["ch1"]], "delivery_date": date.today().isoformat(),
            "delivered_by_kind": "field_staff", "delivered_by_id": STAFF_ID}
    r = requests.post(f"{API}/delivery-challans/bulk-mark-delivered", headers=SA, json=base)
    assert r.status_code == 422
    r = requests.post(f"{API}/delivery-challans/bulk-mark-delivered", headers=ST, json={**base, "note": "TEST note"})
    assert r.status_code in (401, 403)
    r = requests.post(f"{API}/delivery-challans/bulk-mark-delivered", headers=SA,
                      json={**base, "delivered_by_id": "nope", "note": "TEST note"})
    assert r.status_code == 404


def test_bulk_mark_delivered_ok_and_skip():
    dd = date.today().isoformat()
    body = {"challan_ids": [S["ch1"]], "delivery_date": dd, "delivered_by_kind": "field_staff",
            "delivered_by_id": STAFF_ID, "note": "TEST delivered by hand"}
    r = requests.post(f"{API}/delivery-challans/bulk-mark-delivered", headers=SA, json=body)
    assert r.status_code == 200, r.text
    assert len(r.json()["delivered"]) == 1 and r.json()["skipped"] == []
    ch = mdb.delivery_challans.find_one({"id": S["ch1"]})
    assert ch["status"] == "delivered" and ch["manual_delivery"]["note"] == "TEST delivered by hand"
    assert any(h.get("event") == "manual_delivered" for h in ch.get("history", []))
    assert mdb.qr_bags.count_documents({"id": {"$in": ch["bag_ids"]}, "status": "delivered"}) == 10
    inv = mdb.invoices.find_one({"id": S["inv1"]})
    assert inv["delivery_date"] == dd
    r = requests.post(f"{API}/delivery-challans/bulk-mark-delivered", headers=SA, json=body)
    assert r.json()["delivered"] == [] and len(r.json()["skipped"]) == 1
    lst = requests.get(f"{API}/delivery-challans", headers=SA).json()
    rows = lst if isinstance(lst, list) else lst.get("items", [])
    row = next((x for x in rows if x["id"] == S["ch1"]), None)
    assert row and row.get("manual_delivery")


# ---- Store (stock-only, exclusive GST) ----
def test_store_summary_and_sale_exclusive():
    bid, start = _mk_batch(count=10, price=18, gst=18, inc=False, cost=0, stock_only=True, colour="red")
    before = requests.get(f"{API}/staff-app/store/summary", headers=ST)
    assert before.status_code == 200, before.text
    b0 = before.json()
    for k in ("in_stock_packets", "in_stock_bags", "sold_packets", "sold_bags", "returned_packets", "returned_bags",
              "recent_sales"):
        assert k in b0
    r = requests.post(f"{API}/qr-stock/allocate", headers=SA, json={
        "holder_kind": "field_staff", "holder_id": STAFF_ID, "batch_id": bid, "count": 10, "pack_size": 10})
    assert r.status_code == 200, r.text
    pk = r.json()["packets"][0]
    mid = requests.get(f"{API}/staff-app/store/summary", headers=ST).json()
    assert mid["in_stock_bags"] == b0["in_stock_bags"] + 10
    hs = requests.get(f"{API}/qr-stock/holder-summary", headers=SA)
    assert hs.status_code == 200
    assert any(h["holder_id"] == STAFF_ID and h["in_stock_bags"] >= 10 for h in hs.json())
    r = requests.post(f"{API}/staff-app/store/sell", headers=ST, json={"customer_id": S["cid"], "packet_ids": [pk["id"]]})
    assert r.status_code == 200, r.text
    d = r.json()
    C["inv"].append(d["invoice_id"])
    assert d["invoice_no"].startswith("QRG-") and d["total"] == 212.4
    inv = mdb.invoices.find_one({"id": d["invoice_id"]})
    assert inv["subtotal"] == 180 and inv["gst_amount"] == 32.4 and inv["items"][0]["price_includes_gst"] is False
    assert inv["delivery_date"] and inv["bill_kind"] == "qr_bag"
    after = requests.get(f"{API}/staff-app/store/summary", headers=ST).json()
    assert after["sold_bags"] == b0["sold_bags"] + 10 and after["in_stock_bags"] == b0["in_stock_bags"]
    assert any(x.get("invoice_no") == d["invoice_no"] for x in after["recent_sales"])
    r = requests.get(f"{API}/finance/invoices/{d['invoice_id']}/pdf", headers=SA)
    assert r.status_code == 200 and r.content[:4] == b"%PDF"


# ---- QR settings + prepaid bag request ----
def test_qr_settings_rbac():
    assert "require_prepaid_bag_request" in S["orig_settings"]
    r = requests.put(f"{API}/qr-settings", headers=ST, json={"require_prepaid_bag_request": False})
    assert r.status_code in (401, 403)
    r = requests.put(f"{API}/qr-settings", headers=SA, json={"require_prepaid_bag_request": True})
    assert r.status_code == 200 and r.json()["require_prepaid_bag_request"] is True


def test_bag_request_prepay_on_then_paid():
    r = requests.post(f"{API}/me/bag-requests", headers=S["ctok"], json={
        "waste_category": "BMW", "colour_code": "yellow", "quantity": 10, "acknowledged": True,
        "payment_mode": "online"})
    assert r.status_code == 200, r.text
    d = r.json()
    C["br"].append(d["id"])
    assert d["status"] == "awaiting_payment" and d["prepay_required"] is True and d["payment_link_url"]
    office = requests.get(f"{API}/bag-requests", headers=SA).json()
    assert not any(x["id"] == d["id"] for x in office)
    br = mdb.bag_requests.find_one({"id": d["id"]})
    from invoice_paylink_routes import handle_payment_link_paid
    ok = asyncio.run(handle_payment_link_paid({"payload": {"payment_link": {"entity": {
        "id": br["rzp_payment_link_id"], "notes": {"kind": "bag_request"}, "amount_paid": 1}}}}))
    assert ok is True
    br = mdb.bag_requests.find_one({"id": d["id"]})
    assert br["status"] == "pending" and br["payment_status"] == "paid"
    office = requests.get(f"{API}/bag-requests", headers=SA).json()
    assert any(x["id"] == d["id"] for x in office)


def test_bag_request_prepay_off_pending():
    r = requests.put(f"{API}/qr-settings", headers=SA, json={"require_prepaid_bag_request": False})
    assert r.json()["require_prepaid_bag_request"] is False
    r = requests.post(f"{API}/me/bag-requests", headers=S["ctok"], json={
        "waste_category": "BMW", "colour_code": "red", "quantity": 10, "acknowledged": True, "payment_mode": "online"})
    assert r.status_code == 200, r.text
    C["br"].append(r.json()["id"])
    assert r.json()["status"] == "pending" and r.json()["prepay_required"] is False
    r = requests.put(f"{API}/qr-settings", headers=SA, json={"require_prepaid_bag_request": True})
    assert r.json()["require_prepaid_bag_request"] is True
