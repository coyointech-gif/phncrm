# Retest of iteration-364 membership fixes: regex escape, dashboard method filter on payments,
# pending_payment replacement (autopay cancel + hidden rows), renew/autopay blocked after cancel_at_period_end.
# No live Razorpay objects are created (fake sub id only; renew/autopay must 400 before any gateway call).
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
C = {"customers": [], "plans": []}
S = {}


def _admin():
    r = requests.post(f"{API}/auth/login", json={"email": "hello.reactdm@gmail.com", "password": "Devalokam@1"}, timeout=30).json()
    if r.get("requires_otp"):
        mdb.login_otps.update_one({"id": r["challenge_id"]}, {"$set": {"otp_hash": bcrypt.hashpw(b"12345678", bcrypt.gensalt()).decode(), "attempts": 0, "consumed": False}})
        r = requests.post(f"{API}/auth/login/verify-otp", json={"challenge_id": r["challenge_id"], "otp": "12345678"}, timeout=30).json()
    return {"Authorization": f"Bearer {r['access_token']}"}


def _cust(tag):
    cid, phone = str(uuid.uuid4()), "72" + str(uuid.uuid4().int)[:8]
    mdb.customers.insert_one({"id": cid, "tenant_id": TID, "name": f"TEST_HC365_{tag}_{RUN}", "phone": phone, "phone_normalized": phone,
                              "customer_type": "residential", "status": "active", "primary_waste_types": [],
                              "customer_code": f"TESTHC365{RUN}{tag}", "created_at": "2026-01-01T00:00:00+00:00", "deleted_at": None})
    C["customers"].append(cid)
    return cid, phone


def _cust_token(phone):
    r = requests.post(f"{API}/public/customer/login/otp", json={"phone": phone}, timeout=30).json()
    otp = r.get("dev_otp") or mdb.otps.find_one({"tenant_id": TID, "phone": phone})["otp"]
    r = requests.post(f"{API}/public/customer/login/verify", json={"phone": phone, "otp": otp}, timeout=30)
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _plan(name, fee):
    body = {"name": name, "fee": fee, "tier": 1, "duration_days": 30, "short_desc": "TEST", "terms": "TEST terms",
            "targeting": {"mode": "rules", "only_selected": True, "include_customer_ids": C["customers"]},
            "benefits": [{"kind": "percent", "label": "10% off", "value": 10}]}
    r = requests.post(f"{API}/membership/plans", json=body, headers=S["h"], timeout=30)
    assert r.status_code in (200, 201), r.text
    pid = r.json()["id"]
    C["plans"].append(pid)
    assert requests.post(f"{API}/membership/plans/{pid}/status", json={"status": "active"}, headers=S["h"], timeout=30).status_code == 200
    return pid


def _act(cid, **body):
    return requests.post(f"{API}/membership/customers/{cid}/action", json=body, headers=S["h"], timeout=30)


@pytest.fixture(scope="module", autouse=True)
def ctx():
    S["h"] = _admin()
    S["a"], S["a_phone"] = _cust("A")
    S["b"], S["b_phone"] = _cust("B")
    S["p1"] = _plan(f"TEST_HC365_P1_{RUN}", 50)
    S["p2"] = _plan(f"TEST_HC365_P2_{RUN}", 70)
    yield
    for pid in C["plans"]:
        requests.post(f"{API}/membership/plans/{pid}/status", json={"status": "archived"}, headers=S["h"], timeout=30)
    ids = C["customers"]
    for coll in ("customer_memberships", "membership_payments", "membership_benefit_usage", "membership_orders",
                 "membership_eligibility_overrides", "membership_popup_views", "payment_mandates"):
        mdb[coll].delete_many({"customer_id": {"$in": ids}})
    mdb.customers.delete_many({"id": {"$in": ids}})


# Regex special characters no longer 500
@pytest.mark.parametrize("q", ["(", "[", "*", "a+(", "\\"])
def test_regex_escape(q):
    for path in ("membership/members", "membership/schedule-customers"):
        r = requests.get(f"{API}/{path}", params={"q": q}, headers=S["h"], timeout=30)
        assert r.status_code == 200, (path, q, r.text[:200])


# Replacement of a pending_payment row with fake autopay sub → autopay cancelled + row hidden from members
def test_replace_pending_cancels_autopay_and_hides():
    mid, sub = str(uuid.uuid4()), f"sub_TESTFAKE{RUN}"
    mdb.customer_memberships.insert_one({"id": mid, "tenant_id": TID, "member_no": f"TESTHCM{RUN}", "customer_id": S["a"],
                                         "customer_name": f"TEST_HC365_A_{RUN}", "customer_phone": S["a_phone"], "plan_id": S["p1"],
                                         "plan_snapshot": {"name": "x", "duration_days": 30, "benefits": []}, "standard_fee": 50, "fee": 50,
                                         "status": "pending_payment", "payment_method": "razorpay_autopay", "auto_renew": False,
                                         "autopay": {"rzp_subscription_id": sub, "status": "created"}, "history": [],
                                         "created_at": "2026-12-01T00:00:00+00:00"})
    mdb.payment_mandates.insert_one({"id": str(uuid.uuid4()), "tenant_id": TID, "membership_id": mid, "customer_id": S["a"],
                                     "gateway": "razorpay", "rzp_subscription_id": sub, "status": "created", "created_at": "2026-12-01"})
    r = _act(S["a"], action="assign", plan_id=S["p2"])
    assert r.status_code == 200, r.text
    new = r.json()
    assert new["status"] == "pending_payment" and new["plan_id"] == S["p2"]
    old = mdb.customer_memberships.find_one({"id": mid})
    assert old["status"] == "cancelled" and old["note"] == "replaced before payment"
    assert old["autopay"]["status"] == "cancelled"
    assert mdb.payment_mandates.find_one({"rzp_subscription_id": sub})["status"] == "cancelled"
    # replace again with complimentary → second replacement also hidden
    r = _act(S["a"], action="complimentary", plan_id=S["p1"])
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "active"
    rows = requests.get(f"{API}/membership/members", params={"q": f"TEST_HC365_A_{RUN}"}, headers=S["h"], timeout=30).json()
    ids = [x["id"] for x in rows["items"]]
    assert mid not in ids and new["id"] not in ids
    assert ids == [r.json()["id"]] and rows["total"] == 1


# Dashboard: method filter applies to payments too
def test_dashboard_method_filters_payments():
    r = _act(S["b"], action="assign", plan_id=S["p1"], method="cash", amount=50)
    assert r.status_code == 200 and r.json()["status"] == "active", r.text
    d_all = requests.get(f"{API}/membership/dashboard", headers=S["h"], timeout=60).json()
    d_auto = requests.get(f"{API}/membership/dashboard", params={"method": "razorpay_autopay"}, headers=S["h"], timeout=60).json()
    d_off = requests.get(f"{API}/membership/dashboard", params={"method": "offline"}, headers=S["h"], timeout=60).json()
    rng = d_all["range"]
    pays = list(mdb.membership_payments.find({"tenant_id": TID, "status": "paid",
                                              "created_at": {"$gte": rng["start"], "$lte": rng["end"] + "T23:59:59"}}))
    exp_auto = round(sum(p["amount"] for p in pays if p["method"] == "razorpay_autopay"), 2)
    exp_off = round(sum(p["amount"] for p in pays if p["method"] not in ("razorpay", "razorpay_autopay", "complimentary")), 2)
    print("revenue all/auto/off", d_all["revenue"], d_auto["revenue"], d_off["revenue"], exp_auto, exp_off)
    assert d_auto["revenue"] == exp_auto
    assert d_off["revenue"] == exp_off
    assert d_off["revenue"] >= 50
    assert d_all["revenue"] >= d_off["revenue"]


# Customer cancel → renew/autopay setup blocked with 400 (no gateway calls)
def test_renew_autopay_blocked_after_cancel():
    tok = _cust_token(S["b_phone"])
    r = requests.post(f"{API}/me/membership/cancel", json={"reason": "TEST"}, headers=tok, timeout=30)
    assert r.status_code == 200 and r.json()["status"] == "active", r.text
    r = requests.post(f"{API}/me/membership/renew", headers=tok, timeout=30)
    assert r.status_code == 400 and "end at expiry" in r.text, r.text
    r = requests.post(f"{API}/me/membership/autopay", json={"action": "setup"}, headers=tok, timeout=30)
    assert r.status_code == 400 and "end at expiry" in r.text, r.text
    assert mdb.membership_orders.count_documents({"customer_id": S["b"]}) == 0
    me = requests.get(f"{API}/me/membership", headers=tok, timeout=30).json()
    print("me keys", list(me.keys()))
