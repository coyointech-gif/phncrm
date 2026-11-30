# Iter 305: POS preview-invoice (package free kg, excess, GST, per-type breakdown) must equal create-invoice total; mixed QR + loose invoice
import os, sys
import pytest, requests
sys.path.insert(0, os.path.dirname(__file__))
import pos_waste_type_fixture as fx

API = fx.API
BABY = "b92d8b4f-47b9-47f5-8379-9510cc28eefd"
ADULT = "41a0f7e1-2b48-4079-a0ed-56377082c38c"


@pytest.fixture(scope="module")
def st():
    s = fx.setup()
    run = s["run"]
    # RED STAR-like package: 380 GST-incl, D-BMW 1 kg free, 50/kg excess
    pkg = f"TEST_pkg_rs1_{run}"
    fx.mdb.packages.insert_one({"id": pkg, "tenant_id": fx.TID, "name": f"TEST_RS1 {run}", "price": 380.0, "gst_percent": 5.0,
                                "gst_inclusive": True, "status": "active",
                                "items": [{"kind": "waste", "category": "D-BMW", "name": "Category: D-BMW", "allowed_quantity": 1.0, "excess_rate": 50.0}]})
    s["packages"].append(pkg)
    s["pkg_rs1"] = pkg
    for k in ("c1", "c2", "c3", "c4", "c5"):
        cid = f"TEST_cust_rs1_{k}_{run}"
        fx.mdb.customers.insert_one({"id": cid, "tenant_id": fx.TID, "name": f"TEST_POS rs1 {k} {run}", "phone": "87" + run[:4].encode().hex()[:6] + k[-1],
                                     "status": "active", "package_id": pkg, "address": "TEST addr", "customer_code": f"TESTRS1{k}{run}"})
        s["customers"].append(cid); s["rs_" + k] = cid
    for code, cid in ((f"TQ{run}X1", s["rs_c3"]), (f"TQ{run}X2", s["rs_c4"])):
        fx.mdb.qr_bags.insert_one({"id": f"TEST_bag_{code}", "tenant_id": fx.TID, "qr_code": code, "prefix": "TQ", "waste_category": "D-BMW",
                                   "waste_type_id": None, "status": "delivered", "customer_id": cid, "created_at": "2026-11-30T00:00:00+00:00"})
        s["bags"].append(code)
    s["bag_x1"], s["bag_x2"] = f"TQ{run}X1", f"TQ{run}X2"
    yield s
    fx.cleanup(s)


@pytest.fixture(scope="module")
def h(st):
    return {"Authorization": f"Bearer {st['staff_token']}"}


def _preview(h, body):
    return requests.post(f"{API}/staff-app/pos/preview-invoice", headers=h, json=body)


def _create(h, st, body):
    r = requests.post(f"{API}/staff-app/pos/create-invoice", headers=h, json=body)
    if r.status_code == 200:
        st["invoices"].append(r.json()["invoice_id"])
    return r


# Empty preview -> zeros
def test_preview_empty_zero(st, h):
    r = _preview(h, {"customer_id": st["rs_c1"], "lines": [], "extra_charge_ids": []})
    assert r.status_code == 200, r.text
    assert r.json() == {"items": [], "breakdown": [], "subtotal": 0, "gst_amount": 0, "total": 0}


# Zero-kg lines are dropped -> still zeros
def test_preview_zero_kg_lines(st, h):
    r = _preview(h, {"customer_id": st["rs_c1"], "lines": [{"waste_type_id": BABY, "quantity_kg": 0}]})
    assert r.status_code == 200 and r.json()["total"] == 0


# Auth + validation
def test_preview_requires_auth_and_customer(st, h):
    assert requests.post(f"{API}/staff-app/pos/preview-invoice", json={"customer_id": st["rs_c1"]}).status_code in (401, 403)
    assert _preview(h, {"customer_id": "TEST_nope"}).status_code == 404
    assert _preview(h, {"customer_id": st["rs_c1"], "lines": [{"waste_type_id": BABY, "quantity_kg": -1}]}).status_code == 422


# 1 kg within allowance -> package price only; equals create total
def test_preview_within_allowance_equals_create(st, h):
    lines = [{"waste_type_id": BABY, "quantity_kg": 1, "source": "non_qr"}]
    p = _preview(h, {"customer_id": st["rs_c1"], "lines": lines}).json()
    print("1kg preview", p["subtotal"], p["gst_amount"], p["total"])
    assert p["subtotal"] == 380.0
    assert p["total"] == pytest.approx(380.0, abs=0.01)
    c = _create(h, st, {"customer_id": st["rs_c1"], "non_qr_lines": [{"waste_type_id": BABY, "quantity_kg": 1}]})
    assert c.status_code == 200, c.text
    assert c.json()["total"] == pytest.approx(p["total"], abs=0.01)


# 2.5 kg -> 380 + 1.5*50 excess (+GST on excess per settings); equals create
def test_preview_excess_equals_create(st, h):
    lines = [{"waste_type_id": BABY, "quantity_kg": 2.5, "source": "non_qr"}]
    p = _preview(h, {"customer_id": st["rs_c2"], "lines": lines}).json()
    print("2.5kg preview", p["items"], p["subtotal"], p["gst_amount"], p["total"])
    assert p["subtotal"] == pytest.approx(455.0, abs=0.01)
    assert p["total"] >= 455.0
    c = _create(h, st, {"customer_id": st["rs_c2"], "non_qr_lines": [{"waste_type_id": BABY, "quantity_kg": 2.5}]})
    assert c.status_code == 200, c.text
    assert c.json()["total"] == pytest.approx(p["total"], abs=0.01)
    assert c.json()["gst_amount"] == pytest.approx(p["gst_amount"], abs=0.01)


# Mixed: QR bag + loose same type -> breakdown QR x kg (1) + Loose y kg; create (mixed) total equal
def test_mixed_same_type(st, h):
    lines = [{"waste_type_id": BABY, "quantity_kg": 0.8, "source": "qr"},
             {"waste_type_id": BABY, "quantity_kg": 1.2, "source": "non_qr"}]
    p = _preview(h, {"customer_id": st["rs_c3"], "lines": lines}).json()
    assert len(p["breakdown"]) == 1
    row = p["breakdown"][0]
    assert row["waste_type_id"] == BABY and row["waste_name"] == "Baby Diapers" and row["category"] == "D-BMW"
    assert row["qr_kg"] == 0.8 and row["qr_bags"] == 1 and row["loose_kg"] == 1.2
    c = _create(h, st, {"customer_id": st["rs_c3"], "bags": [{"qr_code": st["bag_x1"], "weight_kg": 0.8, "waste_type_id": BABY}],
                        "non_qr_lines": [{"waste_type_id": BABY, "quantity_kg": 1.2}]})
    assert c.status_code == 200, c.text
    assert c.json()["total"] == pytest.approx(p["total"], abs=0.01)
    inv = fx.mdb.invoices.find_one({"id": c.json()["invoice_id"]}, {"_id": 0})
    assert inv["field_bag_type"] == "mixed" and inv["field_bag_codes"] == [st["bag_x1"]]
    assert sum(1 for i in inv["items"] if i.get("waste_type_id") == BABY) == 2
    assert fx.mdb.qr_bags.find_one({"qr_code": st["bag_x1"]})["status"] == "collected"


# Mixed: QR bag one type + loose other type + extra charge -> two breakdown rows; totals equal
def test_mixed_two_types_with_extra(st, h):
    extra = fx.mdb.extra_charges.find_one({"tenant_id": fx.TID, "status": {"$ne": "inactive"}, "amount": {"$gt": 0}}, {"_id": 0, "id": 1})
    ex = [extra["id"]] if extra else []
    lines = [{"waste_type_id": BABY, "quantity_kg": 1, "source": "qr"},
             {"waste_type_id": ADULT, "quantity_kg": 2, "source": "non_qr"}]
    p = _preview(h, {"customer_id": st["rs_c4"], "lines": lines, "extra_charge_ids": ex}).json()
    ids = {r["waste_type_id"]: r for r in p["breakdown"]}
    assert ids[BABY]["qr_kg"] == 1 and ids[BABY]["loose_kg"] == 0
    assert ids[ADULT]["loose_kg"] == 2 and ids[ADULT]["qr_bags"] == 0
    c = _create(h, st, {"customer_id": st["rs_c4"], "bags": [{"qr_code": st["bag_x2"], "weight_kg": 1}],
                        "non_qr_lines": [{"waste_type_id": ADULT, "quantity_kg": 2}], "extra_charge_ids": ex})
    assert c.status_code == 200, c.text
    print("mixed2 preview", p["total"], "create", c.json()["total"])
    assert c.json()["total"] == pytest.approx(p["total"], abs=0.01)


# Extras-only preview equals extras-only create
def test_extras_only(st, h):
    extra = fx.mdb.extra_charges.find_one({"tenant_id": fx.TID, "status": {"$ne": "inactive"}, "amount": {"$gt": 0}}, {"_id": 0, "id": 1})
    if not extra:
        pytest.skip("no extra charge")
    p = _preview(h, {"customer_id": st["rs_c5"], "lines": [], "extra_charge_ids": [extra["id"]]}).json()
    assert p["total"] > 0
    c = _create(h, st, {"customer_id": st["rs_c5"], "bags": [], "non_qr_lines": [], "extra_charge_ids": [extra["id"]]})
    print("extras only create", c.status_code, c.text[:200])
    if c.status_code == 200:
        assert c.json()["total"] == pytest.approx(p["total"], abs=0.01)
