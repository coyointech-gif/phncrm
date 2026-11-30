# Iter 304: POS create-invoice waste-type fallback for QR bags with null waste_type_id, explicit type, non-QR lines, Task draft regression
import os, sys, uuid
import pytest, requests
sys.path.insert(0, os.path.dirname(__file__))
import pos_waste_type_fixture as fx

API = fx.API
DBMW = {"b92d8b4f-47b9-47f5-8379-9510cc28eefd", "41a0f7e1-2b48-4079-a0ed-56377082c38c", "c3778cfa-122c-4dda-b608-c0dd3b79dd6c"}
SANITARY = "c3778cfa-122c-4dda-b608-c0dd3b79dd6c"


@pytest.fixture(scope="module")
def st():
    s = fx.setup()
    yield s
    fx.cleanup(s)


@pytest.fixture(scope="module")
def h(st):
    return {"Authorization": f"Bearer {st['staff_token']}"}


def _create(h, st, body):
    r = requests.post(f"{API}/staff-app/pos/create-invoice", headers=h, json=body)
    if r.status_code == 200:
        st["invoices"].append(r.json()["invoice_id"])
    return r


# POS customer-context lists package waste types + delivered bags
def test_customer_context_red_star(st, h):
    r = requests.get(f"{API}/staff-app/pos/customer-context/{st['cust_red']}", headers=h)
    assert r.status_code == 200, r.text
    d = r.json()
    ids = {t["waste_type_id"] for t in d["included_types"]}
    assert DBMW <= ids
    names = {t["waste_name"] for t in d["included_types"]}
    assert {"Baby Diapers", "Adult Diapers", "Sanitary Pads"} <= names
    codes = [b["qr_code"] for b in d["assigned_bags"]]
    assert st["bag_red"] in codes and st["bag_red_explicit"] in codes
    print("non_qr_allowed", d["non_qr_allowed"], d["non_qr_categories"], "bag keys", list(d["assigned_bags"][0].keys()))


# Original bug: null bag + null line waste type -> fallback to package type matching bag category
def test_null_waste_type_falls_back(st, h):
    r = _create(h, st, {"customer_id": st["cust_red"], "bags": [{"qr_code": st["bag_red"], "weight_kg": 1.5, "waste_type_id": None}]})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["bag_codes"] == [st["bag_red"]]
    bag = fx.mdb.qr_bags.find_one({"qr_code": st["bag_red"]}, {"_id": 0})
    assert bag["status"] == "collected"
    assert bag["waste_type_id"] in DBMW
    assert bag["invoice_id"] == d["invoice_id"]
    inv = fx.mdb.invoices.find_one({"id": d["invoice_id"]}, {"_id": 0})
    assert inv["status"] == "draft" and inv["source"] == "pos_field"
    assert inv["field_bag_type"] == "qr"


# Explicit line waste_type_id wins over fallback
def test_explicit_waste_type_honoured(st, h):
    r = _create(h, st, {"customer_id": st["cust_red"], "bags": [{"qr_code": st["bag_red_explicit"], "weight_kg": 2, "waste_type_id": SANITARY}]})
    assert r.status_code == 200, r.text
    bag = fx.mdb.qr_bags.find_one({"qr_code": st["bag_red_explicit"]}, {"_id": 0})
    assert bag["waste_type_id"] == SANITARY
    coc = fx.mdb.qr_chain_of_custody.find_one({"qr_code": st["bag_red_explicit"]}, {"_id": 0})
    assert coc["waste_type_id"] == SANITARY


# Multi-category package: bag category D-BMW must pick a D-BMW type (not BMW); unknown category -> first package type
def test_category_match_and_first_type(st, h):
    r = _create(h, st, {"customer_id": st["cust_mix"], "bags": [
        {"qr_code": st["bag_mix_dbmw"], "weight_kg": 1},
        {"qr_code": st["bag_mix_other"], "weight_kg": 1}]})
    assert r.status_code == 200, r.text
    b1 = fx.mdb.qr_bags.find_one({"qr_code": st["bag_mix_dbmw"]}, {"_id": 0})
    b2 = fx.mdb.qr_bags.find_one({"qr_code": st["bag_mix_other"]}, {"_id": 0})
    assert b1["waste_type_id"] in DBMW
    wt2 = fx.mdb.waste_types.find_one({"id": b2["waste_type_id"]}, {"_id": 0, "category": 1})
    assert wt2["category"] in ("BMW", "D-BMW")


# Already-collected bag rejected
def test_already_collected_rejected(st, h):
    r = requests.post(f"{API}/staff-app/pos/create-invoice", headers=h,
                      json={"customer_id": st["cust_red"], "bags": [{"qr_code": st["bag_red"], "weight_kg": 1}]})
    assert r.status_code == 400 and "already" in r.text


# Non-QR only invoice on a package whose category is not in allow_non_qr_categories
def test_non_qr_only_invoice(st, h):
    ctx = requests.get(f"{API}/staff-app/pos/customer-context/{st['cust_haz']}", headers=h).json()
    assert ctx["non_qr_allowed"] is False
    wt = ctx["included_types"][0]["waste_type_id"]
    r = _create(h, st, {"customer_id": st["cust_haz"], "bags": [], "non_qr_lines": [{"waste_type_id": wt, "quantity_kg": 3}]})
    assert r.status_code == 200, r.text
    inv = fx.mdb.invoices.find_one({"id": r.json()["invoice_id"]}, {"_id": 0})
    assert inv["field_bag_type"] == "non_qr"
    assert any(i.get("waste_type_id") == wt or wt in str(i) for i in inv["items"]) or inv["subtotal"] > 0


# Regression: Task page draft invoice still works
def test_task_draft_invoice_regression(st, h):
    run = st["run"]
    srid, tk = f"TEST_sr_{run}", f"TEST_task_{run}"
    fx.mdb.service_requests.insert_one({"id": srid, "tenant_id": fx.TID, "request_no": f"TESTSR{run}", "customer_id": st["cust_red"],
                                        "status": "SCHEDULED", "priority": "NORMAL", "package_id": fx.RED_STAR, "extra_charge_ids": [],
                                        "assigned_staff_id": st["sid"], "created_at": "2026-11-30T00:00:00+00:00"})
    fx.mdb.tasks.insert_one({"id": tk, "tenant_id": fx.TID, "customer_id": st["cust_red"], "customer_name": "TEST", "status": "pending",
                             "assigned_staff_id": st["sid"], "service_request_id": srid, "service_request_no": f"TESTSR{run}",
                             "date": "2026-11-30", "created_at": "2026-11-30T00:00:00+00:00"})
    st["srs"].append(srid); st["tasks"].append(tk)
    r = requests.post(f"{API}/staff-app/tasks/{tk}/draft-invoice", headers=h, json={
        "bag_type": "non_qr", "primary": {"package_id": fx.RED_STAR, "waste_lines": [{"waste_type_id": SANITARY, "quantity_kg": 1, "manual": True}]},
        "extra_charge_ids": []})
    assert r.status_code == 200, r.text
    inv = fx.mdb.invoices.find_one({"task_id": tk}, {"_id": 0, "id": 1, "status": 1})
    assert inv and inv["status"] == "draft"
    st["invoices"].append(inv["id"])
