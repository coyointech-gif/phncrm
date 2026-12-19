# Happiness Club membership & subscription system — admin plans, targeting, customer actions,
# reports/export, settings, member schedules, customer app (/me/membership) and authorization.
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
WASTE = "b92d8b4f-47b9-47f5-8379-9510cc28eefd"
CREATED = {"customers": [], "plans": [], "schedules": [], "srs": []}
S = {}


def _staff_login(email, pw):
    r = requests.post(f"{API}/auth/login", json={"email": email, "password": pw}, timeout=30)
    assert r.status_code == 200, r.text
    d = r.json()
    if d.get("requires_otp"):
        mdb.login_otps.update_one({"id": d["challenge_id"]}, {"$set": {
            "otp_hash": bcrypt.hashpw(b"12345678", bcrypt.gensalt()).decode(), "attempts": 0, "consumed": False}})
        r = requests.post(f"{API}/auth/login/verify-otp", json={"challenge_id": d["challenge_id"], "otp": "12345678"}, timeout=30)
        assert r.status_code == 200, r.text
        d = r.json()
    return {"Authorization": f"Bearer {d['access_token']}"}


def _cust_login(phone):
    r = requests.post(f"{API}/public/customer/login/otp", json={"phone": phone}, timeout=30)
    assert r.status_code == 200, r.text
    otp = r.json().get("dev_otp") or mdb.otps.find_one({"tenant_id": TID, "phone": phone})["otp"]
    r = requests.post(f"{API}/public/customer/login/verify", json={"phone": phone, "otp": otp}, timeout=30)
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _mk_customer(tag, waste):
    cid = str(uuid.uuid4())
    phone = "70" + str(uuid.uuid4().int)[:8]
    mdb.customers.insert_one({"id": cid, "tenant_id": TID, "name": f"TEST_HC_{tag}_{RUN}", "phone": phone, "phone_normalized": phone,
                              "customer_type": "residential", "status": "active", "primary_waste_types": waste,
                              "customer_code": f"TESTHC{RUN}{tag}", "created_at": "2026-01-01T00:00:00+00:00", "deleted_at": None})
    CREATED["customers"].append(cid)
    return cid, phone


def _plan_body(name, fee, include=None, waste=None, tier=1):
    t = {"mode": "rules", "only_selected": bool(include) and not waste, "include_customer_ids": include or [],
         "waste_type_ids": waste or []}
    return {"name": name, "fee": fee, "tier": tier, "duration_days": 30, "short_desc": "test plan", "terms": "TEST terms",
            "targeting": t, "benefits": [{"kind": "percent", "label": "10% off pickups", "value": 10, "monthly_limit": 2}]}


@pytest.fixture(scope="module", autouse=True)
def ctx():
    S["admin"] = _staff_login("hello.reactdm@gmail.com", "Devalokam@1")
    S["mgr"] = _staff_login("manager@rescigo.health", "Manager@123")
    S["a_id"], S["a_phone"] = _mk_customer("A", [WASTE])
    S["b_id"], S["b_phone"] = _mk_customer("B", [])
    S["ca"] = _cust_login(S["a_phone"])
    S["cb"] = _cust_login(S["b_phone"])
    yield
    for pid in CREATED["plans"]:
        requests.post(f"{API}/membership/plans/{pid}/status", json={"status": "archived"}, headers=S["admin"], timeout=30)
    for sid in CREATED["schedules"]:
        requests.delete(f"{API}/membership/schedules/{sid}", headers=S["admin"], timeout=30)
    ids = CREATED["customers"]
    srs = [s["id"] for s in mdb.service_requests.find({"customer_id": {"$in": ids}}, {"id": 1})]
    print("cleanup SRs", len(srs))
    mdb.service_requests.delete_many({"id": {"$in": srs}})
    for coll in ("customer_memberships", "membership_payments", "membership_benefit_usage", "membership_orders",
                 "membership_eligibility_overrides", "membership_popup_views", "payment_mandates"):
        mdb[coll].delete_many({"customer_id": {"$in": ids}})
    mdb.customers.delete_many({"id": {"$in": ids}})


# ── auth / authorization ──
def test_authz_roles():
    r = requests.post(f"{API}/membership/plans", json=_plan_body("TEST_x", 10), headers=S["mgr"], timeout=30)
    assert r.status_code == 403
    assert requests.get(f"{API}/membership/plans", headers=S["mgr"], timeout=30).status_code == 200
    assert requests.get(f"{API}/membership/plans", headers=S["ca"], timeout=30).status_code in (401, 403)
    assert requests.get(f"{API}/membership/customers/{S['b_id']}", headers=S["ca"], timeout=30).status_code in (401, 403)
    assert requests.get(f"{API}/membership/plans", timeout=30).status_code in (401, 403)
    r = requests.post(f"{API}/public/staff/login/otp", json={"phone": "9447739059"}, timeout=30)
    if r.status_code == 200 and r.json().get("dev_otp"):
        r = requests.post(f"{API}/public/staff/login/verify", json={"phone": "9447739059", "otp": r.json()["dev_otp"]}, timeout=30)
        tok = r.json().get("token") or r.json().get("access_token")
        h = {"Authorization": f"Bearer {tok}"}
        assert requests.get(f"{API}/membership/plans", headers=h, timeout=30).status_code in (401, 403)
        assert requests.post(f"{API}/membership/plans", json=_plan_body("TEST_x", 10), headers=h, timeout=30).status_code in (401, 403)


def test_catalogue():
    r = requests.get(f"{API}/membership/catalogue", headers=S["admin"], timeout=60)
    assert r.status_code == 200, r.text
    d = r.json()
    for k in ("waste_types", "service_categories", "packages", "wards", "zones"):
        assert isinstance(d[k], list)
    assert len(d["waste_types"]) > 0


# ── plan CRUD ──
def test_plan_create_validate_and_activate():
    bad = _plan_body(f"TEST_HC_bad_{RUN}", 50)
    bad["discounted_fee"] = 80
    assert requests.post(f"{API}/membership/plans", json=bad, headers=S["admin"], timeout=30).status_code == 400
    bad2 = _plan_body(f"TEST_HC_bad_{RUN}", 50)
    bad2["benefits"][0]["value"] = 150
    assert requests.post(f"{API}/membership/plans", json=bad2, headers=S["admin"], timeout=30).status_code == 400
    r = requests.post(f"{API}/membership/plans", json=_plan_body(f"TEST_HC_P1_{RUN}", 99, include=[S["a_id"]]), headers=S["admin"], timeout=30)
    assert r.status_code == 200, r.text
    p = r.json()
    CREATED["plans"].append(p["id"])
    assert p["status"] == "draft" and p["version"] == 1 and p["code"].startswith("HC-")
    S["p1"] = p
    # p2: waste-targeted, higher tier
    r = requests.post(f"{API}/membership/plans", json=_plan_body(f"TEST_HC_P2_{RUN}", 199, waste=[WASTE], tier=2), headers=S["admin"], timeout=30)
    assert r.status_code == 200, r.text
    CREATED["plans"].append(r.json()["id"])
    S["p2"] = r.json()
    # draft plan not visible to customer
    me = requests.get(f"{API}/me/membership", headers=S["ca"], timeout=30).json()
    assert S["p1"]["id"] not in [x["id"] for x in me["plans"]]
    for pid in (S["p1"]["id"], S["p2"]["id"]):
        r = requests.post(f"{API}/membership/plans/{pid}/status", json={"status": "active"}, headers=S["admin"], timeout=30)
        assert r.status_code == 200
    plans = {x["id"]: x for x in requests.get(f"{API}/membership/plans", headers=S["admin"], timeout=30).json()}
    assert plans[S["p1"]["id"]]["status"] == "active"
    assert requests.post(f"{API}/membership/plans/{S['p1']['id']}/status", json={"status": "bogus"}, headers=S["admin"], timeout=30).status_code == 422


def test_eligible_preview():
    r = requests.get(f"{API}/membership/plans/{S['p1']['id']}/eligible", headers=S["admin"], timeout=60)
    assert r.status_code == 200, r.text
    ids = [x["id"] for x in r.json()["sample"]]
    assert S["a_id"] in ids and S["b_id"] not in ids


# ── customer app: eligibility & join ──
def test_me_visibility_and_join_eligibility():
    a = requests.get(f"{API}/me/membership", headers=S["ca"], timeout=30).json()
    b = requests.get(f"{API}/me/membership", headers=S["cb"], timeout=30).json()
    a_ids = [x["id"] for x in a["plans"]]
    b_ids = [x["id"] for x in b["plans"]]
    assert S["p1"]["id"] in a_ids and S["p2"]["id"] in a_ids
    assert S["p1"]["id"] not in b_ids and S["p2"]["id"] not in b_ids
    assert a["membership"] is None
    r = requests.post(f"{API}/me/membership/join", json={"plan_id": S["p1"]["id"], "method": "manual", "accept_terms": True}, headers=S["cb"], timeout=30)
    assert r.status_code == 403, r.text
    r = requests.post(f"{API}/me/membership/join", json={"plan_id": S["p1"]["id"], "method": "manual", "accept_terms": False}, headers=S["ca"], timeout=30)
    assert r.status_code == 400


def test_popup_and_dismiss():
    r = requests.get(f"{API}/me/membership/popup", headers=S["ca"], timeout=30)
    assert r.status_code == 200 and "show" in r.json()
    S["popup"] = r.json()
    r = requests.post(f"{API}/me/membership/popup/dismiss", headers=S["ca"], timeout=30)
    assert r.status_code == 200 and r.json()["ok"]


def test_join_order_and_bad_signature():
    r = requests.post(f"{API}/me/membership/join", json={"plan_id": S["p1"]["id"], "method": "manual", "accept_terms": True}, headers=S["ca"], timeout=60)
    S["join_status"] = r.status_code
    print("JOIN manual", r.status_code, r.text[:300])
    assert r.status_code in (200, 503), r.text
    if r.status_code == 200:
        d = r.json()
        assert d["mode"] == "order" and d["order_id"] and d["amount"] == 9900
        S["mid"] = d["membership_id"]
        v = requests.post(f"{API}/me/membership/verify", json={"membership_id": d["membership_id"], "razorpay_payment_id": "pay_fake",
                                                                "razorpay_order_id": d["order_id"], "razorpay_signature": "bad"},
                          headers=S["ca"], timeout=60)
        print("VERIFY", v.status_code, v.text[:200])
        assert v.status_code == 400
        me = requests.get(f"{API}/me/membership", headers=S["ca"], timeout=30).json()
        assert me["membership"]["status"] == "pending_payment"
    r = requests.post(f"{API}/me/membership/join", json={"plan_id": S["p1"]["id"], "method": "autopay", "accept_terms": True}, headers=S["ca"], timeout=60)
    print("JOIN autopay", r.status_code, r.text[:300])
    assert r.status_code in (200, 503), r.text
    if r.status_code == 200:
        assert r.json()["mode"] == "autopay" and r.json()["subscription_id"].startswith("sub_")


# ── admin actions ──
def _act(cid, **body):
    return requests.post(f"{API}/membership/customers/{cid}/action", json=body, headers=S["admin"], timeout=60)


def test_admin_assign_with_special_fee():
    r = _act(S["a_id"], action="assign", plan_id=S["p1"]["id"], fee=49, method="cash", reference=f"TEST{RUN}")
    assert r.status_code == 200, r.text
    m = r.json()
    assert m["status"] == "active" and m["standard_fee"] == 99 and m["fee"] == 49 and m["member_no"].startswith("HCM")
    S["m"] = m
    r = requests.get(f"{API}/membership/customers/{S['a_id']}", headers=S["admin"], timeout=30)
    d = r.json()
    assert d["live"]["id"] == m["id"]
    assert any(p["amount"] == 49 and p["status"] == "paid" for p in d["payments"])
    assert any(p["id"] == S["p1"]["id"] and p["eligible"] for p in d["plans"])
    # second assign blocked
    assert _act(S["a_id"], action="assign", plan_id=S["p1"]["id"]).status_code == 400


def test_plan_edit_keeps_snapshot():
    body = _plan_body(f"TEST_HC_P1_{RUN}_v2", 149, include=[S["a_id"]])
    r = requests.put(f"{API}/membership/plans/{S['p1']['id']}", json=body, headers=S["admin"], timeout=30)
    assert r.status_code == 200 and r.json()["version"] == 2
    m = mdb.customer_memberships.find_one({"id": S["m"]["id"]})
    assert m["plan_snapshot"]["fee"] == 99 and m["plan_snapshot"]["name"] == f"TEST_HC_P1_{RUN}" and m["fee"] == 49


def test_admin_action_suite():
    a = S["a_id"]
    exp0 = mdb.customer_memberships.find_one({"id": S["m"]["id"]})["expiry_at"]
    r = _act(a, action="extend", days=5)
    assert r.status_code == 200 and r.json()["expiry_at"] > exp0
    r = _act(a, action="special_price", fee=59)
    assert r.status_code == 200 and r.json()["fee"] == 59 and r.json()["standard_fee"] == 99
    r = _act(a, action="record_payment", amount=59, method="upi", reference=f"TESTUPI{RUN}")
    assert r.status_code == 200, r.text
    assert _act(a, action="record_payment", amount=59, method="upi", reference=f"TESTUPI{RUN}").status_code == 400  # duplicate ref
    r = _act(a, action="renew", method="cash", amount=59)
    assert r.status_code == 200, r.text
    bid = r.json()["plan_snapshot"]["benefits"][0]["id"]
    assert _act(a, action="redeem", benefit_id=bid).status_code == 200
    assert _act(a, action="redeem", benefit_id=bid).status_code == 200
    r = _act(a, action="redeem", benefit_id=bid)
    assert r.status_code == 400 and "limit" in r.text.lower()
    assert _act(a, action="suspend", note="TEST").json()["status"] == "suspended"
    assert _act(a, action="resume").json()["status"] == "active"
    r = _act(a, action="change", plan_id=S["p2"]["id"])
    assert r.status_code == 200 and r.json()["plan_id"] == S["p2"]["id"]
    d = requests.get(f"{API}/membership/customers/{a}", headers=S["admin"], timeout=30).json()
    acts = [h["action"] for h in d["live"]["history"]]
    print("HISTORY", acts)
    for x in ("assign", "extended", "special_price", "renewed", "benefit_redeemed", "suspended", "resumed", "changed"):
        assert x in acts, x
    assert len(d["usage"]) == 2


def test_override_eligibility():
    b = S["b_id"]
    r = _act(b, action="override", plan_id=S["p1"]["id"], allow=True)
    assert r.status_code == 200
    me = requests.get(f"{API}/me/membership", headers=S["cb"], timeout=30).json()
    assert S["p1"]["id"] in [x["id"] for x in me["plans"]]
    _act(b, action="override", plan_id=S["p1"]["id"], allow=False)
    me = requests.get(f"{API}/me/membership", headers=S["cb"], timeout=30).json()
    assert S["p1"]["id"] not in [x["id"] for x in me["plans"]]


def test_complimentary_for_b_with_override():
    _act(S["b_id"], action="override", plan_id=S["p1"]["id"], allow=True)
    r = _act(S["b_id"], action="complimentary", plan_id=S["p1"]["id"], note="TEST")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "active" and r.json()["fee"] == 0
    me = requests.get(f"{API}/me/membership", headers=S["cb"], timeout=30).json()
    assert me["membership"]["status"] == "active"


# ── reports ──
def test_members_payments_dashboard_export():
    r = requests.get(f"{API}/membership/members", params={"q": f"TEST_HC_A_{RUN}"}, headers=S["admin"], timeout=30)
    assert r.status_code == 200 and r.json()["total"] >= 1
    assert all(x["customer_id"] == S["a_id"] for x in r.json()["items"])
    r = requests.get(f"{API}/membership/members", params={"status": "active"}, headers=S["admin"], timeout=30)
    assert r.status_code == 200 and all(x["status"] == "active" for x in r.json()["items"])
    r = requests.get(f"{API}/membership/payments", headers=S["admin"], timeout=30)
    assert r.status_code == 200 and any(p["customer_id"] == S["a_id"] for p in r.json())
    r = requests.get(f"{API}/membership/dashboard", params={"start": "2026-01-01", "end": "2026-12-31", "plan_id": S["p2"]["id"], "method": "offline"},
                     headers=S["admin"], timeout=60)
    assert r.status_code == 200, r.text
    d = r.json()
    for k in ("total", "active", "revenue", "mrr", "by_plan", "by_waste", "collections"):
        assert k in d
    assert d["active"] >= 1
    for kind in ("members", "payments"):
        for fmt in ("csv", "xlsx"):
            r = requests.get(f"{API}/membership/export", params={"kind": kind, "fmt": fmt}, headers=S["admin"], timeout=60)
            assert r.status_code == 200 and len(r.content) > 50, (kind, fmt)
            assert "attachment" in r.headers.get("content-disposition", "")


def test_members_search_regex_special_chars():
    r = requests.get(f"{API}/membership/members", params={"q": "("}, headers=S["admin"], timeout=30)
    assert r.status_code == 200, f"{r.status_code} {r.text[:200]}"


# ── settings ──
def test_settings_roundtrip():
    r = requests.get(f"{API}/membership/settings", headers=S["admin"], timeout=30)
    assert r.status_code == 200
    s = r.json()
    for k in ("billing_cycle_days", "popup", "auto_renew_enabled", "manual_renew_enabled"):
        assert k in s
    assert requests.put(f"{API}/membership/settings", json={"billing_cycle_days": 999}, headers=S["admin"], timeout=30).status_code == 400
    assert requests.put(f"{API}/membership/settings", json={"billing_cycle_days": s["billing_cycle_days"]}, headers=S["mgr"], timeout=30).status_code == 403
    r = requests.put(f"{API}/membership/settings", json={"billing_cycle_days": s["billing_cycle_days"]}, headers=S["admin"], timeout=30)
    assert r.status_code == 200


# ── schedules ──
def test_schedule_crud_and_idempotent_run():
    body = {"name": f"TEST_HC_sched_{RUN}", "customer_ids": [S["a_id"]], "frequency": "weekly", "weekdays": [0, 1, 2, 3, 4, 5, 6],
            "effective_from": "2026-01-01"}
    assert requests.post(f"{API}/membership/schedules", json={**body, "customer_ids": []}, headers=S["admin"], timeout=30).status_code == 400
    r = requests.post(f"{API}/membership/schedules", json=body, headers=S["admin"], timeout=30)
    assert r.status_code == 200, r.text
    sid = r.json()["id"]
    CREATED["schedules"].append(sid)
    r = requests.put(f"{API}/membership/schedules/{sid}", json={**body, "weekdays": [1, 3]}, headers=S["admin"], timeout=30)
    assert r.status_code == 200 and r.json()["version"] == 2
    r1 = requests.post(f"{API}/membership/schedules/{sid}/run", params={"days": 7}, headers=S["admin"], timeout=60)
    assert r1.status_code == 200, r1.text
    print("RUN1", r1.json())
    n1 = mdb.service_requests.count_documents({"customer_id": S["a_id"]})
    r2 = requests.post(f"{API}/membership/schedules/{sid}/run", params={"days": 7}, headers=S["admin"], timeout=60)
    print("RUN2", r2.json())
    n2 = mdb.service_requests.count_documents({"customer_id": S["a_id"]})
    assert n1 >= 1 and n1 == n2
    r = requests.get(f"{API}/membership/schedule-customers", headers=S["admin"], timeout=30)
    row = next(x for x in r.json() if x["customer_id"] == S["a_id"])
    assert row["schedule"] == body["name"]
    assert requests.delete(f"{API}/membership/schedules/{sid}", headers=S["admin"], timeout=30).status_code == 200
    assert sid not in [x["id"] for x in requests.get(f"{API}/membership/schedules", headers=S["admin"], timeout=30).json()]
    assert mdb.subscription_collection_schedules.find_one({"id": sid})["is_deleted"] is True


# ── customer self-service ──
def test_customer_renew_autopay_upgrade_cancel():
    r = requests.post(f"{API}/me/membership/renew", headers=S["ca"], timeout=60)
    print("RENEW", r.status_code, r.text[:200])
    assert r.status_code in (200, 503)
    r = requests.post(f"{API}/me/membership/autopay", json={"action": "cancel"}, headers=S["ca"], timeout=60)
    assert r.status_code == 200
    r = requests.post(f"{API}/me/membership/upgrade", json={"plan_id": S["p2"]["id"]}, headers=S["ca"], timeout=60)
    assert r.status_code == 400  # already on p2
    r = requests.post(f"{API}/me/membership/cancel", json={"reason": "TEST"}, headers=S["ca"], timeout=60)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "active"
    me = requests.get(f"{API}/me/membership", headers=S["ca"], timeout=30).json()
    assert me["membership"]["cancel_at_period_end"] is True and me["membership"]["auto_renew"] is False


def test_admin_cancel_and_archive():
    r = _act(S["b_id"], action="cancel", note="TEST")
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    r = requests.post(f"{API}/membership/plans/{S['p1']['id']}/status", json={"status": "archived"}, headers=S["admin"], timeout=30)
    assert r.status_code == 200
    assert mdb.membership_plans.find_one({"id": S["p1"]["id"]})["status"] == "archived"
    me = requests.get(f"{API}/me/membership", headers=S["cb"], timeout=30).json()
    assert S["p1"]["id"] not in [x["id"] for x in me["plans"]]
