# Iter 306 retest: extras-only POS invoice creates (preview == create); scan-bag falls back to bag waste_category; empty create rejected
import os, sys
import pytest, requests
sys.path.insert(0, os.path.dirname(__file__))
import pos_waste_type_fixture as fx

API = fx.API


@pytest.fixture(scope="module")
def st():
    s = fx.setup()
    run = s["run"]
    pkg = f"TEST_pkg_rs1_{run}"
    fx.mdb.packages.insert_one({"id": pkg, "tenant_id": fx.TID, "name": f"TEST_RS1 {run}", "price": 380.0, "gst_percent": 5.0,
                                "gst_inclusive": True, "status": "active",
                                "items": [{"kind": "waste", "category": "D-BMW", "name": "Category: D-BMW", "allowed_quantity": 1.0, "excess_rate": 50.0}]})
    s["packages"].append(pkg)
    for k in ("e1", "e2"):
        cid = f"TEST_cust_rs1_{k}_{run}"
        fx.mdb.customers.insert_one({"id": cid, "tenant_id": fx.TID, "name": f"TEST_POS306 {k} {run}", "phone": "85" + run.encode().hex()[:7] + k[-1],
                                     "status": "active", "package_id": pkg, "address": "TEST addr", "customer_code": f"TEST306{k}{run}"})
        s["customers"].append(cid); s["rs_" + k] = cid
    code = f"TQ{run}N1"
    fx.mdb.qr_bags.insert_one({"id": f"TEST_bag_{code}", "tenant_id": fx.TID, "qr_code": code, "prefix": "TQ", "waste_category": "D-BMW",
                               "waste_type_id": None, "status": "issued", "customer_id": s["rs_e2"], "created_at": "2026-11-30T00:00:00+00:00"})
    s["bags"].append(code); s["bag_n1"] = code
    yield s
    fx.cleanup(s)


@pytest.fixture(scope="module")
def h(st):
    return {"Authorization": f"Bearer {st['staff_token']}"}


def _extra():
    e = fx.mdb.extra_charges.find_one({"tenant_id": fx.TID, "status": {"$ne": "inactive"}, "amount": {"$gt": 0}}, {"_id": 0, "id": 1})
    if not e:
        pytest.skip("no extra charge")
    return e["id"]


# Extras-only create succeeds and equals preview
def test_extras_only_create(st, h):
    ex = _extra()
    p = requests.post(f"{API}/staff-app/pos/preview-invoice", headers=h,
                      json={"customer_id": st["rs_e1"], "lines": [], "extra_charge_ids": [ex]}).json()
    c = requests.post(f"{API}/staff-app/pos/create-invoice", headers=h,
                      json={"customer_id": st["rs_e1"], "bags": [], "non_qr_lines": [], "extra_charge_ids": [ex]})
    print("preview", p.get("total"), "create", c.status_code, c.text[:300])
    assert c.status_code == 200, c.text
    d = c.json(); st["invoices"].append(d["invoice_id"])
    assert d["total"] == pytest.approx(p["total"], abs=0.01)
    inv = fx.mdb.invoices.find_one({"id": d["invoice_id"]}, {"_id": 0})
    assert inv and inv["customer_id"] == st["rs_e1"]
    assert round(float(inv.get("total") or inv.get("grand_total") or 0), 2) == pytest.approx(d["total"], abs=0.01)


# Fully empty create is still rejected
def test_empty_create_rejected(st, h):
    c = requests.post(f"{API}/staff-app/pos/create-invoice", headers=h,
                      json={"customer_id": st["rs_e1"], "bags": [], "non_qr_lines": [], "extra_charge_ids": []})
    assert c.status_code == 400, c.text


# scan-bag returns the bag's own waste_category when waste_type_id is null
def test_scan_bag_category_fallback(st, h):
    r = requests.post(f"{API}/staff-app/pos/scan-bag", headers=h, json={"qr_code": st["bag_n1"]})
    assert r.status_code == 200, r.text
    d = r.json()
    print("waste", d["waste"], "hint", d.get("billing_hint"))
    assert d["waste"]["waste_category"] == "D-BMW"
    assert d["customer"]["id"] == st["rs_e2"]
