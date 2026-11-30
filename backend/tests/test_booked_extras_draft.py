# Iter 303 · SR booked extras (auto HIGH priority charge) carried into field-staff draft invoices,
# booking_warning on /finance/draft-invoices, and draft editor context merge.
import os
import uuid
import bcrypt
import pytest
import requests
from pymongo import MongoClient

API = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
TID = "tenant_rescigo_default"
mdb = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
RUN = uuid.uuid4().hex[:6]
STAFF_PHONE = "91" + str(uuid.uuid4().int)[:8]
PKG = "30072fe4-af87-4e6b-bd92-802d347bfdeb"  # RED STAR ₹380
CREATED = {"customers": [], "field_staff": [], "service_requests": [], "tasks": [], "invoices": []}


def _admin_headers():
    r = requests.post(f"{API}/auth/login", json={"email": "hello.reactdm@gmail.com", "password": "Devalokam@1"}, timeout=20)
    assert r.status_code == 200, r.text
    d = r.json()
    if d.get("requires_otp"):
        mdb.login_otps.update_one({"id": d["challenge_id"]}, {"$set": {
            "otp_hash": bcrypt.hashpw(b"12345678", bcrypt.gensalt()).decode(), "attempts": 0, "consumed": False}})
        r = requests.post(f"{API}/auth/login/verify-otp", json={"challenge_id": d["challenge_id"], "otp": "12345678"}, timeout=20)
        assert r.status_code == 200, r.text
        d = r.json()
    return {"Authorization": f"Bearer {d['access_token']}"}


@pytest.fixture(scope="module")
def ctx():
    high = mdb.extra_charges.find_one({"tenant_id": TID, "priority": "HIGH"}, {"_id": 0})
    assert high, "No HIGH priority extra charge configured"
    cid, sid = f"TEST_cust_{RUN}", f"TEST_staff_{RUN}"
    mdb.customers.insert_one({"id": cid, "tenant_id": TID, "name": f"TEST_Booked {RUN}", "phone": "9000000" + RUN[:3].replace("a", "1"),
                              "status": "active", "package_id": PKG, "address": "TEST addr", "customer_code": f"TEST{RUN}"})
    mdb.field_staff.insert_one({"id": sid, "tenant_id": TID, "name": f"TEST_Staff {RUN}", "phone": STAFF_PHONE, "status": "active", "role": "field_staff"})
    CREATED["customers"].append(cid)
    CREATED["field_staff"].append(sid)

    def mk(tag, extras, **sr_extra):
        srid, tkid = f"TEST_sr_{RUN}_{tag}", f"TEST_task_{RUN}_{tag}"
        mdb.service_requests.insert_one({"id": srid, "tenant_id": TID, "request_no": f"TESTSR{RUN}{tag}", "customer_id": cid,
                                         "customer_name": f"TEST_Booked {RUN}", "status": "SCHEDULED", "priority": "HIGH",
                                         "package_id": PKG, "extra_charge_ids": extras, "assigned_staff_id": sid,
                                         "created_at": "2026-11-30T00:00:00+00:00", **sr_extra})
        mdb.tasks.insert_one({"id": tkid, "tenant_id": TID, "customer_id": cid, "customer_name": f"TEST_Booked {RUN}",
                              "status": "pending", "assigned_staff_id": sid, "service_request_id": srid,
                              "service_request_no": f"TESTSR{RUN}{tag}", "priority": "HIGH", "date": "2026-11-30",
                              "created_at": "2026-11-30T00:00:00+00:00"})
        CREATED["service_requests"].append(srid)
        CREATED["tasks"].append(tkid)
        return tkid

    tasks = {"none": mk("none", [high["id"]]), "once": mk("once", [high["id"]]), "twice": mk("twice", [high["id"]]),
             "prepaid": mk("prepaid", [high["id"]], paid_upfront=True, prepaid_amount=380.0, paid_at="2026-11-30T00:00:00+00:00")}
    r = requests.post(f"{API}/public/staff/login/otp", json={"phone": STAFF_PHONE})
    assert r.status_code == 200, r.text
    r = requests.post(f"{API}/public/staff/login/verify", json={"phone": STAFF_PHONE, "otp": r.json()["dev_otp"]})
    assert r.status_code == 200, r.text
    sh = {"Authorization": f"Bearer {r.json()['token']}"}
    r = requests.post(f"{API}/staff-app/start-duty", headers=sh, json={"latitude": 8.5, "longitude": 76.9})
    assert r.status_code == 200, r.text
    yield {"high": high, "tasks": tasks, "sh": sh, "ah": _admin_headers(), "inv": {}}
    # cleanup only what we created
    mdb.invoices.delete_many({"id": {"$in": CREATED["invoices"]}})
    mdb.tasks.delete_many({"id": {"$in": CREATED["tasks"]}})
    mdb.task_logs.delete_many({"task_id": {"$in": CREATED["tasks"]}})
    mdb.service_requests.delete_many({"id": {"$in": CREATED["service_requests"]}})
    mdb.customers.delete_many({"id": {"$in": CREATED["customers"]}})
    for coll in ("attendance", "staff_duty_sessions", "staff_tracking"):
        mdb[coll].delete_many({"staff_id": {"$in": CREATED["field_staff"]}})
    mdb.field_staff.delete_many({"id": {"$in": CREATED["field_staff"]}})


def _draft(ctx, key, extras):
    r = requests.post(f"{API}/staff-app/tasks/{ctx['tasks'][key]}/draft-invoice", headers=ctx["sh"],
                      json={"bag_type": "non_qr", "primary": {"package_id": PKG, "waste_lines": []}, "extra_charge_ids": extras})
    assert r.status_code == 200, r.text
    d = r.json()
    iid = d.get("invoice_id") or (d.get("invoice") or {}).get("id") or d.get("id")
    assert iid, d
    CREATED["invoices"].append(iid)
    inv = mdb.invoices.find_one({"id": iid}, {"_id": 0})
    ctx["inv"][key] = inv
    return inv


def _extra_line(inv, high):
    return [i for i in inv["items"] if i.get("label") == f"Extra: {high['type']}"]


# collection-context exposes SR booked extras
def test_collection_context_has_booked_extras(ctx):
    r = requests.get(f"{API}/staff-app/tasks/{ctx['tasks']['none']}/collection-context", headers=ctx["sh"])
    assert r.status_code == 200, r.text
    assert r.json()["service_request"]["extra_charge_ids"] == [ctx["high"]["id"]]


# draft with [] still includes booked HIGH charge
def test_draft_empty_extras_includes_booked(ctx):
    inv = _draft(ctx, "none", [])
    h = ctx["high"]
    assert inv["extra_charge_ids"] == [h["id"]]
    ln = _extra_line(inv, h)
    assert len(ln) == 1 and ln[0]["qty"] == 1 and float(ln[0]["amount"]) == float(h["amount"])
    assert inv["sr_booked_extra_charge_ids"] == [h["id"]]
    assert "sr_prepaid_amount" in inv and inv["sr_prepaid_amount"] is None
    assert inv["subtotal"] >= 380 + float(h["amount"]) - 0.01
    print("total", inv["total"], "subtotal", inv["subtotal"], "gst", inv["gst_amount"])


def test_draft_once_not_doubled(ctx):
    inv = _draft(ctx, "once", [ctx["high"]["id"]])
    assert inv["extra_charge_ids"] == [ctx["high"]["id"]]
    assert _extra_line(inv, ctx["high"])[0]["qty"] == 1


def test_draft_twice_keeps_two(ctx):
    inv = _draft(ctx, "twice", [ctx["high"]["id"]] * 2)
    assert inv["extra_charge_ids"] == [ctx["high"]["id"]] * 2
    assert _extra_line(inv, ctx["high"])[0]["qty"] == 2


def test_draft_prepaid_amount_stamped(ctx):
    inv = _draft(ctx, "prepaid", [])
    assert inv["sr_prepaid_amount"] == 380.0


# list_draft_invoices booking_warning
def test_booking_warnings(ctx):
    assert ctx["inv"]["none"]["status"] == "draft", "verification off — drafts not draft"
    # strip extras directly in DB on 'once' draft to simulate legacy bug
    mdb.invoices.update_one({"id": ctx["inv"]["once"]["id"]}, {"$set": {"extra_charge_ids": []}})
    r = requests.get(f"{API}/finance/draft-invoices", headers=ctx["ah"])
    assert r.status_code == 200, r.text
    rows = {x["id"]: x for x in r.json()}
    assert rows[ctx["inv"]["none"]["id"]]["booking_warning"] is None
    assert rows[ctx["inv"]["twice"]["id"]]["booking_warning"] is None
    w = rows[ctx["inv"]["once"]["id"]]["booking_warning"]
    assert w and w.startswith("Booked charge missing:") and ctx["high"]["description"] in w, w
    pw = rows[ctx["inv"]["prepaid"]["id"]]["booking_warning"]
    total = ctx["inv"]["prepaid"]["total"]
    assert pw == f"Prepaid ₹380.00 ≠ bill ₹{total:.2f}", pw


# draft editor context merges booked extras
def test_editor_context_merge(ctx):
    r = requests.get(f"{API}/finance/draft-invoices/{ctx['inv']['once']['id']}", headers=ctx["ah"])
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["current_extra_charge_ids"] == [ctx["high"]["id"]]
    assert d["booked_extra_charge_ids"] == [ctx["high"]["id"]]
    assert d["prepaid_amount"] is None
    r = requests.get(f"{API}/finance/draft-invoices/{ctx['inv']['twice']['id']}", headers=ctx["ah"])
    assert r.json()["current_extra_charge_ids"] == [ctx["high"]["id"]] * 2
    r = requests.get(f"{API}/finance/draft-invoices/{ctx['inv']['prepaid']['id']}", headers=ctx["ah"])
    assert r.json()["prepaid_amount"] == 380.0
