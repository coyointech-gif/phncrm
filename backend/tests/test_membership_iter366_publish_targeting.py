# Iter 366: custom-benefit description, new plan card fields, Active/Inactive/Publish status model,
# legacy published fallback, and state/district/lsgd/ward/zone targeting. No payments are created.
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
C = {"customers": [], "plans": [], "raw_plans": []}
S = {}


def _admin():
    r = requests.post(f"{API}/auth/login", json={"email": "hello.reactdm@gmail.com", "password": "Devalokam@1"}, timeout=30).json()
    if r.get("requires_otp"):
        mdb.login_otps.update_one({"id": r["challenge_id"]}, {"$set": {"otp_hash": bcrypt.hashpw(b"12345678", bcrypt.gensalt()).decode(), "attempts": 0, "consumed": False}})
        r = requests.post(f"{API}/auth/login/verify-otp", json={"challenge_id": r["challenge_id"], "otp": "12345678"}, timeout=30).json()
    return {"Authorization": f"Bearer {r['access_token']}"}


def _cust(tag, **loc):
    cid, phone = str(uuid.uuid4()), "73" + str(uuid.uuid4().int)[:8]
    mdb.customers.insert_one({"id": cid, "tenant_id": TID, "name": f"TEST_HC366_{tag}_{RUN}", "phone": phone, "phone_normalized": phone,
                              "customer_type": "residential", "status": "active", "primary_waste_types": [],
                              "customer_code": f"TESTHC366{RUN}{tag}", "created_at": "2026-01-01T00:00:00+00:00", "deleted_at": None, **loc})
    C["customers"].append(cid)
    return cid, phone


def _cust_token(phone):
    r = requests.post(f"{API}/public/customer/login/otp", json={"phone": phone}, timeout=30).json()
    otp = r.get("dev_otp") or mdb.otps.find_one({"tenant_id": TID, "phone": phone})["otp"]
    r = requests.post(f"{API}/public/customer/login/verify", json={"phone": phone, "otp": otp}, timeout=30)
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _body(name, targeting=None, benefits=None, **extra):
    return {"name": name, "fee": 49, "tier": 1, "duration_days": 30, "short_desc": "TEST", "terms": "TEST terms",
            "targeting": targeting or {"mode": "rules", "only_selected": True, "include_customer_ids": C["customers"][:1]},
            "benefits": benefits or [{"kind": "percent", "label": "10% off", "value": 10}], **extra}


def _create(body):
    r = requests.post(f"{API}/membership/plans", json=body, headers=S["h"], timeout=30)
    if r.status_code == 200:
        C["plans"].append(r.json()["id"])
    return r


def _status(pid, **b):
    return requests.post(f"{API}/membership/plans/{pid}/status", json=b, headers=S["h"], timeout=30)


def _plan_doc(pid):
    return next(p for p in requests.get(f"{API}/membership/plans", headers=S["h"], timeout=30).json() if p["id"] == pid)


def _visible(tok):
    return [p["id"] for p in requests.get(f"{API}/me/membership", headers=tok, timeout=30).json()["plans"]]


@pytest.fixture(scope="module", autouse=True)
def ctx():
    S["h"] = _admin()
    S["st"], S["di"], S["ls"], S["wa"], S["zo"] = (f"TESTST{RUN}", f"TESTDI{RUN}", f"TESTLS{RUN}", f"TESTWA{RUN}", f"TESTZO{RUN}")
    S["a"], S["a_phone"] = _cust("A", state_id=S["st"], district_id=S["di"], lsgd_id=S["ls"], ward_id=S["wa"], zone_id=S["zo"])
    S["b"], S["b_phone"] = _cust("B", state_id=f"TESTSTX{RUN}", district_id=f"TESTDIX{RUN}", lsgd_id=f"TESTLSX{RUN}",
                                 ward_id=f"TESTWAX{RUN}", zone_id=f"TESTZOX{RUN}")
    S["ta"], S["tb"] = _cust_token(S["a_phone"]), _cust_token(S["b_phone"])
    yield
    for pid in C["plans"]:
        _status(pid, status="archived")
    mdb.membership_plans.delete_many({"id": {"$in": C["raw_plans"]}})
    ids = C["customers"]
    for coll in ("customer_memberships", "membership_payments", "membership_orders", "membership_popup_views", "customer_notifications", "notifications"):
        mdb[coll].delete_many({"customer_id": {"$in": ids}})
    mdb.customers.delete_many({"id": {"$in": ids}})


# Custom benefit requires description; description/icon persisted
def test_custom_benefit_requires_description():
    r = _create(_body(f"TEST_HC366_C1_{RUN}", benefits=[{"kind": "custom", "label": "Doorstep care"}]))
    assert r.status_code == 400 and "write the benefit description" in r.text, r.text
    r = _create(_body(f"TEST_HC366_C1_{RUN}", benefits=[{"kind": "custom", "label": "Doorstep care", "description": "   "}]))
    assert r.status_code == 400, r.text
    r = _create(_body(f"TEST_HC366_C2_{RUN}", benefits=[{"kind": "custom", "label": "Doorstep care", "description": "TEST visit at home", "icon": "home"}]))
    assert r.status_code == 200, r.text
    b = _plan_doc(r.json()["id"])["benefits"][0]
    assert b["description"] == "TEST visit at home" and b["icon"] == "home"


# New card fields saved and returned; published=false on create
def test_new_fields_and_unpublished_default():
    extra = {"tagline": "Care for you", "card_label": "INDIVIDUAL", "coverage": "1 Person", "badge": "Most Popular",
             "theme": "gold", "transferable": True, "highlights": ["a", "b", "c"]}
    r = _create(_body(f"TEST_HC366_F_{RUN}", **extra))
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["published"] is False and d["status"] == "draft"
    S["pf"] = d["id"]
    got = _plan_doc(d["id"])
    for k, v in extra.items():
        assert got[k] == v, k
    assert _create(_body(f"TEST_HC366_F2_{RUN}", highlights=list("abcdefg"))).status_code == 422
    assert _create(_body(f"TEST_HC366_F3_{RUN}", theme="red")).status_code == 422


# Status / publish transitions + customer visibility + join gate
def test_status_publish_matrix():
    pid = S["pf"]
    r = _status(pid, status="active")
    assert r.status_code == 200 and r.json() == {"ok": True, "status": "active", "published": False}, r.text
    assert pid not in _visible(S["ta"])
    r = requests.post(f"{API}/me/membership/join", json={"plan_id": pid, "method": "manual", "accept_terms": True}, headers=S["ta"], timeout=30)
    assert r.status_code == 400 and "isn't open" in r.text, r.text
    r = _status(pid, published=True)
    assert r.json()["status"] == "active" and r.json()["published"] is True
    vis = requests.get(f"{API}/me/membership", headers=S["ta"], timeout=30).json()["plans"]
    me = next(p for p in vis if p["id"] == pid)
    assert me["theme"] == "gold" and me["card_label"] == "INDIVIDUAL" and me["highlights"] == ["a", "b", "c"] and me["transferable"] is True
    assert pid not in _visible(S["tb"])
    r = _status(pid, published=False)
    assert r.json() == {"ok": True, "status": "active", "published": False}
    assert pid not in _visible(S["ta"])
    _status(pid, published=True)
    r = _status(pid, status="paused")
    assert r.json()["status"] == "paused"
    assert pid not in _visible(S["ta"])
    assert _plan_doc(pid)["status"] == "paused"
    r = _status(pid, status="archived")
    assert r.json()["published"] is False
    r = _status(pid, published=True)
    assert r.status_code == 400 and "Archived" in r.text, r.text
    assert _status(pid).status_code == 400  # nothing to change


# Draft plan published directly → active + published
def test_publish_from_draft():
    r = _create(_body(f"TEST_HC366_D_{RUN}"))
    pid = r.json()["id"]
    r = _status(pid, published=True)
    assert r.json() == {"ok": True, "status": "active", "published": True}
    assert pid in _visible(S["ta"])


# Legacy plan without 'published' key counts as published
def test_legacy_plan_without_published_field():
    pid = str(uuid.uuid4())
    C["raw_plans"].append(pid)
    mdb.membership_plans.insert_one({"id": pid, "tenant_id": TID, "code": f"TESTHC366L{RUN}", "name": f"TEST_HC366_L_{RUN}", "fee": 10,
                                     "tier": 1, "status": "active", "benefits": [], "services": [], "version": 1,
                                     "targeting": {"mode": "rules", "only_selected": True, "include_customer_ids": [S["a"]]}})
    assert pid in _visible(S["ta"])


# Location targeting: state / district / lsgd / ward / zone
@pytest.mark.parametrize("key,skey", [("state_ids", "st"), ("district_ids", "di"), ("lsgd_ids", "ls"), ("ward_ids", "wa"), ("zone_ids", "zo")])
def test_location_targeting(key, skey):
    r = _create(_body(f"TEST_HC366_T_{key}_{RUN}", targeting={"mode": "rules", key: [S[skey]]}))
    assert r.status_code == 200, r.text
    pid = r.json()["id"]
    assert _plan_doc(pid)["targeting"][key] == [S[skey]]
    assert _status(pid, published=True).status_code == 200
    assert pid in _visible(S["ta"]), key
    assert pid not in _visible(S["tb"]), key
    if key != "zone_ids":
        ev = requests.get(f"{API}/membership/plans/{pid}/eligible", headers=S["h"], timeout=30).json()
        print(key, "eligible preview", ev.get("approx_total"))
        assert ev.get("approx_total") == 1
    _status(pid, status="archived")
