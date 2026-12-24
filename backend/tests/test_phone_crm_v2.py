# Phone CRM v2 — live call events, identify, quick profile, structured call log save,
# callbacks, history/dashboard, web→phone commands and call-log sync merge.
import os
import uuid
import bcrypt
import pytest
import requests
from datetime import datetime, timedelta, timezone
from pymongo import MongoClient

API = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
TID = "tenant_rescigo_default"
mdb = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
RUN = uuid.uuid4().hex[:6]
CREATED = {"customers": [], "calls": [], "callbacks": []}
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
    return {"Authorization": f"Bearer {d['access_token']}"}, d["user"]


def _mk_customer(tag, alt=None):
    cid = str(uuid.uuid4())
    phone = "71" + str(uuid.uuid4().int)[:8]
    mdb.customers.insert_one({"id": cid, "tenant_id": TID, "name": f"TEST_PC_{tag}_{RUN}", "phone": phone, "phone_normalized": phone, "alternate_phone": alt,
                              "customer_type": "residential", "status": "active", "customer_code": f"TESTPC{RUN}{tag}",
                              "created_at": "2026-01-01T00:00:00+00:00", "deleted_at": None})
    CREATED["customers"].append(cid)
    return cid, phone


def _num():
    return "72" + str(uuid.uuid4().int)[:8]


def _ev(h, key, state, number, direction="incoming", at=None, controls=None, eid=None):
    body = {"event_id": eid or uuid.uuid4().hex, "call_key": key, "number": number, "direction": direction, "state": state,
            "at": at or datetime.now(timezone.utc).isoformat(), "controls": controls or []}
    r = requests.post(f"{API}/crm/phone/events", json=body, headers=h, timeout=30)
    assert r.status_code == 200, r.text
    c = (r.json().get("call") or {})
    if c.get("id"):
        CREATED["calls"].append(c["id"])
    return r.json()


def _save(h, **kw):
    r = requests.post(f"{API}/crm/phone/calls/save", json=kw, headers=h, timeout=30)
    if r.status_code == 200:
        d = r.json()
        CREATED["calls"].append(d["call"]["id"])
        if d.get("callback"):
            CREATED["callbacks"].append(d["callback"]["id"])
    return r


@pytest.fixture(scope="module", autouse=True)
def ctx():
    S["admin"], S["admin_user"] = _staff_login("hello.reactdm@gmail.com", "Devalokam@1")
    S["mgr"], S["mgr_user"] = _staff_login("manager@rescigo.health", "Manager@123")
    try:
        S["office"], S["office_user"] = _staff_login("office@rescigo.health", "Office@123")
    except AssertionError:
        S["office"] = None
    S["c1"], S["p1"] = _mk_customer("ONE")
    S["dup_phone"] = _num()
    S["d1"], _ = _mk_customer("DA", S["dup_phone"])
    S["d2"], _ = _mk_customer("DB", S["dup_phone"])
    yield
    mdb.phone_calls.delete_many({"tenant_id": TID, "id": {"$in": CREATED["calls"]}})
    mdb.phone_callbacks.delete_many({"tenant_id": TID, "$or": [{"id": {"$in": CREATED["callbacks"]}}, {"call_id": {"$in": CREATED["calls"]}}]})
    mdb.phone_call_commands.delete_many({"tenant_id": TID, "call_id": {"$in": CREATED["calls"]}})
    mdb.customers.delete_many({"id": {"$in": CREATED["customers"]}})


# ── live events ──
def test_event_lifecycle_answered():
    h = S["admin"]
    key = "k" + uuid.uuid4().hex[:10]
    t0 = datetime.now(timezone.utc)
    d = _ev(h, key, "ringing", S["p1"], at=t0.isoformat(), controls=["answer", "end", "mute", "hold"])
    c = d["call"]
    assert c["call_no"].startswith("CALL-") and len(c["call_no"].split("-")[2]) == 5
    assert c["customer_id"] == S["c1"] and c["live"] is True
    _ev(h, key, "active", S["p1"], at=(t0 + timedelta(seconds=5)).isoformat())
    live = requests.get(f"{API}/crm/phone/live", headers=h, timeout=30).json()["calls"]
    assert any(x["id"] == c["id"] for x in live)
    S["live_id"] = c["id"]
    # commands while live
    r = requests.post(f"{API}/crm/phone/live/{c['id']}/command", json={"action": "mute"}, headers=h, timeout=30)
    assert r.status_code == 200, r.text
    cmd = r.json()["command"]
    pend = requests.get(f"{API}/crm/phone/commands", headers=h, timeout=30).json()["commands"]
    assert any(x["id"] == cmd["id"] for x in pend)
    assert requests.post(f"{API}/crm/phone/commands/{cmd['id']}/ack", json={"ok": True}, headers=h, timeout=30).status_code == 200
    pend = requests.get(f"{API}/crm/phone/commands", headers=h, timeout=30).json()["commands"]
    assert not any(x["id"] == cmd["id"] for x in pend)
    assert requests.post(f"{API}/crm/phone/live/{c['id']}/command", json={"action": "unhold"}, headers=h, timeout=30).status_code == 200
    # unsupported control → 400 (controls has no 'unmute'? base mute ok) – remove hold
    _ev(h, key, "muted", S["p1"], controls=["end"])
    r = requests.post(f"{API}/crm/phone/live/{c['id']}/command", json={"action": "hold"}, headers=h, timeout=30)
    assert r.status_code == 400, r.text
    # manager (lead) may command
    if S["mgr_user"]["tenant_id"] == TID:
        r = requests.post(f"{API}/crm/phone/live/{c['id']}/command", json={"action": "end"}, headers=S["mgr"], timeout=30)
        assert r.status_code == 200, r.text
        # /live?all=true for manager shows it, without all doesn't
        assert any(x["id"] == c["id"] for x in requests.get(f"{API}/crm/phone/live?all=true", headers=S["mgr"], timeout=30).json()["calls"])
        assert not any(x["id"] == c["id"] for x in requests.get(f"{API}/crm/phone/live", headers=S["mgr"], timeout=30).json()["calls"])
    if S["office"]:
        r = requests.post(f"{API}/crm/phone/live/{c['id']}/command", json={"action": "end"}, headers=S["office"], timeout=30)
        assert r.status_code == 403, r.text
        assert not any(x["id"] == c["id"] for x in requests.get(f"{API}/crm/phone/live?all=true", headers=S["office"], timeout=30).json()["calls"])
    d = _ev(h, key, "ended", S["p1"], at=(t0 + timedelta(seconds=65)).isoformat())
    assert d["call"]["duration_sec"] == 60 and d["call"]["live"] is False and d["call"]["type"] == "incoming"
    r = requests.post(f"{API}/crm/phone/live/{c['id']}/command", json={"action": "end"}, headers=h, timeout=30)
    assert r.status_code == 404
    assert mdb.phone_calls.count_documents({"tenant_id": TID, "call_key": key}) == 1


def test_event_idempotent_and_missed_rejected():
    h = S["admin"]
    key = "k" + uuid.uuid4().hex[:10]
    eid = uuid.uuid4().hex
    n = _num()
    _ev(h, key, "ringing", n, eid=eid)
    d = _ev(h, key, "ringing", n, eid=eid)
    assert d["duplicate"] is True
    d = _ev(h, key, "missed", n)
    assert d["call"]["type"] == "missed" and d["call"]["duration_sec"] == 0 and d["call"]["customer_id"] is None
    key2 = "k" + uuid.uuid4().hex[:10]
    _ev(h, key2, "ringing", n)
    d = _ev(h, key2, "rejected", n)
    assert d["call"]["type"] == "rejected"
    # multiple matches → no auto link
    key3 = "k" + uuid.uuid4().hex[:10]
    d = _ev(h, key3, "ringing", S["dup_phone"])
    assert d["call"]["customer_id"] is None and d["call"]["match_count"] == 2
    _ev(h, key3, "ended", S["dup_phone"])


def test_event_offset_timestamp_normalised():
    """Event 'at' with +05:30 offset should be stored comparably (UTC) so history/merge string ranges work."""
    h = S["admin"]
    key = "k" + uuid.uuid4().hex[:10]
    at = datetime.now(timezone(timedelta(hours=5, minutes=30))).isoformat()
    d = _ev(h, key, "ringing", _num(), at=at)
    _ev(h, key, "ended", "", at=at)
    assert d["call"]["started_at"].endswith("+00:00"), d["call"]["started_at"]


def test_identify_and_quick():
    h = S["admin"]
    d = requests.get(f"{API}/crm/phone/identify", params={"number": "+91 " + S["p1"]}, headers=h, timeout=30).json()
    assert d["status"] == "matched" and d["matches"][0]["id"] == S["c1"] and "membership" in d["matches"][0] and "ward_name" in d["matches"][0]
    d = requests.get(f"{API}/crm/phone/identify", params={"number": S["dup_phone"]}, headers=h, timeout=30).json()
    assert len(d["matches"]) == 2
    d = requests.get(f"{API}/crm/phone/identify", params={"number": _num()}, headers=h, timeout=30).json()
    assert d["status"] == "unknown" and d["matches"] == []
    q = requests.get(f"{API}/crm/phone/customer/{S['c1']}/quick", headers=h, timeout=30)
    assert q.status_code == 200
    for k in ("customer", "membership", "next_pickup", "last_service", "sr_counts", "outstanding", "pending_tickets", "recent_calls"):
        assert k in q.json()
    assert requests.get(f"{API}/crm/phone/customer/nope/quick", headers=h, timeout=30).status_code == 404
    assert requests.get(f"{API}/crm/phone/identify", params={"number": S["p1"]}, timeout=30).status_code in (401, 403)


# ── save call log ──
def test_save_validation():
    h = S["admin"]
    assert _save(h, number=_num(), call_type="bogus", outcome="spoke").status_code == 422
    assert _save(h, number=_num(), call_type="general", outcome="bogus").status_code == 422
    assert _save(h, call_type="general", outcome="spoke").status_code == 400
    assert _save(h, call_id="nonexistent-xyz", call_type="general", outcome="spoke").status_code == 404


def test_save_manual_dedup_and_followup():
    h = S["admin"]
    ref = "ref" + uuid.uuid4().hex
    r = _save(h, client_ref=ref, number=S["p1"], direction="outgoing", call_type="payment", outcome="spoke", notes="TEST_ note",
              follow_up={"date": (datetime.now() + timedelta(days=2)).strftime("%Y-%m-%d"), "time": "11:30", "priority": "high"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["call"]["customer_id"] == S["c1"] and d["call"]["type"] == "outgoing" and d["callback"]["status"] == "open"
    assert d["call"]["callback_due_at"]
    before = mdb.phone_calls.count_documents({"tenant_id": TID, "client_refs": ref})
    r2 = requests.post(f"{API}/crm/phone/calls/save", json={"client_ref": ref, "number": S["p1"], "call_type": "payment", "outcome": "spoke"},
                       headers=h, timeout=30)
    assert r2.json().get("duplicate") is True and r2.json()["call"]["id"] == d["call"]["id"]
    assert mdb.phone_calls.count_documents({"tenant_id": TID, "client_refs": ref}) == before == 1
    det = requests.get(f"{API}/crm/phone/calls/{d['call']['id']}/detail", headers=h, timeout=30).json()
    assert det["call"]["notes"] == "TEST_ note" and det["callback"]["id"] == d["callback"]["id"]
    cbs = requests.get(f"{API}/crm/phone/callbacks", headers=h, timeout=30).json()["rows"]
    assert any(x["id"] == d["callback"]["id"] for x in cbs)
    S["cb_id"], S["cb_call"] = d["callback"]["id"], d["call"]["id"]


def test_save_unmatched_and_callback_outcome():
    h = S["admin"]
    r = _save(h, number=S["p1"], unmatched=True, call_type="general", outcome="callback")
    d = r.json()
    assert r.status_code == 200 and d["call"]["customer_id"] is None and d["callback"] is not None
    n = _num()
    r = _save(h, number=n, call_type="support", outcome="callback")
    cb = r.json()["callback"]
    r = _save(h, number=n, direction="callback", call_type="support", outcome="resolved")
    assert r.status_code == 200
    assert mdb.phone_callbacks.find_one({"id": cb["id"]})["status"] == "done"


def test_save_on_live_row_and_link():
    h = S["admin"]
    key = "k" + uuid.uuid4().hex[:10]
    n = _num()
    c = _ev(h, key, "ringing", n)["call"]
    _ev(h, key, "ended", n)
    r = _save(h, call_id=c["id"], call_type="complaint", outcome="escalated", notes="x")
    assert r.status_code == 200 and r.json()["call"]["id"] == c["id"]
    assert mdb.phone_calls.count_documents({"tenant_id": TID, "call_key": key}) == 1
    r = requests.post(f"{API}/crm/phone/calls/{c['id']}/link", json={"customer_id": S["c1"]}, headers=h, timeout=30)
    assert r.status_code == 200
    det = requests.get(f"{API}/crm/phone/calls/{c['id']}/detail", headers=h, timeout=30).json()["call"]
    assert det["customer_id"] == S["c1"] and det["outcome"] == "escalated"
    assert requests.post(f"{API}/crm/phone/calls/{c['id']}/link", json={"customer_id": "nope"}, headers=h, timeout=30).status_code == 404
    assert requests.post(f"{API}/crm/phone/calls/nope/link", json={"customer_id": S["c1"]}, headers=h, timeout=30).status_code == 404


# ── callbacks ──
def test_callback_actions():
    h = S["admin"]
    cb = S["cb_id"]
    u = requests.get(f"{API}/crm/phone/assignees", headers=h, timeout=30).json()
    assert isinstance(u, list) and u and "id" in u[0]
    d = (datetime.now() + timedelta(days=5)).strftime("%Y-%m-%d")
    r = requests.post(f"{API}/crm/phone/callbacks/{cb}", json={"action": "reschedule", "date": d, "time": "09:00"}, headers=h, timeout=30)
    assert r.status_code == 200
    assert requests.post(f"{API}/crm/phone/callbacks/{cb}", json={"action": "reschedule"}, headers=h, timeout=30).status_code == 400
    r = requests.post(f"{API}/crm/phone/callbacks/{cb}", json={"action": "assign", "assign_to": u[0]["id"]}, headers=h, timeout=30)
    assert r.status_code == 200 and mdb.phone_callbacks.find_one({"id": cb})["assigned_to"] == u[0]["id"]
    r = requests.post(f"{API}/crm/phone/callbacks/{cb}", json={"action": "complete"}, headers=h, timeout=30)
    assert r.status_code == 200 and mdb.phone_callbacks.find_one({"id": cb})["status"] == "done"
    assert mdb.phone_calls.find_one({"id": S["cb_call"]}).get("callback_done_at")
    assert requests.post(f"{API}/crm/phone/callbacks/nope", json={"action": "complete"}, headers=h, timeout=30).status_code == 404


# ── history + dashboard ──
def test_history_and_dashboard():
    h = S["admin"]
    d = requests.get(f"{API}/crm/phone/history", params={"tab": "all", "days": 1, "q": S["p1"]}, headers=h, timeout=30).json()
    assert set(d["counts"]) == {"all", "incoming", "outgoing", "missed", "callback", "unmatched"}
    assert all("dedup_key" not in r and r.get("id") for r in d["rows"])
    assert d["counts"]["all"] >= 3
    m = requests.get(f"{API}/crm/phone/history", params={"tab": "missed", "days": 1}, headers=h, timeout=30).json()
    assert all(r["type"] in ("missed", "rejected") for r in m["rows"])
    u = requests.get(f"{API}/crm/phone/history", params={"tab": "unmatched", "days": 1}, headers=h, timeout=30).json()
    assert all(not r.get("customer_id") for r in u["rows"])
    db_ = requests.get(f"{API}/crm/phone/dashboard", headers=h, timeout=30).json()
    for k in ("today", "incoming", "outgoing", "attended", "missed", "callback_due", "unmatched"):
        assert isinstance(db_[k], int)
    assert db_["today"] >= 5


# ── sync merge ──
def test_sync_merges_into_live_row():
    h = S["admin"]
    key = "k" + uuid.uuid4().hex[:10]
    n = _num()
    t0 = datetime.now(timezone.utc).replace(microsecond=0)
    c = _ev(h, key, "ringing", n, at=t0.isoformat())["call"]
    _ev(h, key, "active", n, at=(t0 + timedelta(seconds=3)).isoformat())
    _ev(h, key, "ended", n, at=(t0 + timedelta(seconds=33)).isoformat())
    _save(h, call_id=c["id"], call_type="general", outcome="resolved")
    payload = {"device_id": "TEST_dev", "calls": [{"number": n, "type": "incoming", "started_at": (t0 + timedelta(seconds=40)).isoformat().replace("+00:00", "Z"),
                                                   "duration_sec": 30, "external_id": "TEST_ext_" + key}]}
    r = requests.post(f"{API}/crm/phone/sync", json=payload, headers=h, timeout=30)
    assert r.status_code == 200, r.text
    j = r.json()
    assert j.get("inserted") == 0 and j.get("updated") == 1, j
    r = requests.post(f"{API}/crm/phone/sync", json=payload, headers=h, timeout=30)
    assert r.json().get("inserted") == 0, r.json()
    assert mdb.phone_calls.count_documents({"tenant_id": TID, "phone_normalized": n}) == 1
    row = mdb.phone_calls.find_one({"id": c["id"]})
    assert row["outcome"] == "resolved"


def test_sync_resync_keeps_outcome_on_plain_row():
    h = S["admin"]
    n = _num()
    st = (datetime.now(timezone.utc) - timedelta(minutes=30)).replace(microsecond=0).isoformat()
    payload = {"device_id": "TEST_dev", "calls": [{"number": n, "type": "outgoing", "started_at": st, "duration_sec": 12, "external_id": "TEST_x" + n}]}
    r = requests.post(f"{API}/crm/phone/sync", json=payload, headers=h, timeout=30)
    assert r.status_code == 200 and r.json().get("inserted") == 1, r.text
    row = mdb.phone_calls.find_one({"tenant_id": TID, "phone_normalized": n})
    CREATED["calls"].append(row["id"])
    assert _save(h, call_id=row["id"], call_type="general", outcome="spoke").status_code == 200
    requests.post(f"{API}/crm/phone/sync", json=payload, headers=h, timeout=30)
    assert mdb.phone_calls.find_one({"id": row["id"]})["outcome"] == "spoke"
    assert mdb.phone_calls.count_documents({"tenant_id": TID, "phone_normalized": n}) == 1


# ── iter 368 retest: fixes from iter 367 ──
def test_save_started_at_offset_normalised():
    h = S["admin"]
    n = _num()
    r = _save(h, number=n, call_type="general", outcome="resolved", notes="TEST_off", started_at="2026-12-01T15:30:00+05:30")
    assert r.status_code == 200, r.text
    st = mdb.phone_calls.find_one({"id": r.json()["call"]["id"]})["started_at"]
    assert st.startswith("2026-12-01T10:00:00") and st.endswith("+00:00"), st


def test_callback_autocomplete_sets_callback_done_at():
    h = S["admin"]
    n = _num()
    r = _save(h, number=n, call_type="support", outcome="callback", notes="TEST_cb")
    orig = r.json()["call"]["id"]
    due = requests.get(f"{API}/crm/phone/history", params={"tab": "callback", "days": 1, "q": n}, headers=h, timeout=30).json()["rows"]
    assert any(x["id"] == orig for x in due)
    r = _save(h, number=n, direction="callback", call_type="support", outcome="resolved", notes="TEST_cb done")
    assert r.status_code == 200
    assert mdb.phone_calls.find_one({"id": orig}).get("callback_done_at")
    due = requests.get(f"{API}/crm/phone/history", params={"tab": "callback", "days": 1, "q": n}, headers=h, timeout=30).json()["rows"]
    assert not any(x["id"] == orig for x in due)


def test_resync_keeps_manual_link():
    h = S["admin"]
    n = _num()  # unmatched number
    st = (datetime.now(timezone.utc) - timedelta(minutes=50)).replace(microsecond=0).isoformat()
    payload = {"device_id": "TEST_dev", "calls": [{"number": n, "type": "incoming", "started_at": st, "duration_sec": 5, "external_id": "TEST_l" + n}]}
    assert requests.post(f"{API}/crm/phone/sync", json=payload, headers=h, timeout=30).json()["inserted"] == 1
    row = mdb.phone_calls.find_one({"tenant_id": TID, "phone_normalized": n})
    CREATED["calls"].append(row["id"])
    assert row.get("customer_id") is None
    assert requests.post(f"{API}/crm/phone/calls/{row['id']}/link", json={"customer_id": S["c1"]}, headers=h, timeout=30).status_code == 200
    requests.post(f"{API}/crm/phone/sync", json=payload, headers=h, timeout=30)
    assert mdb.phone_calls.find_one({"id": row["id"]})["customer_id"] == S["c1"]


def test_verify_otp_user_payload_sanitised():
    r = requests.post(f"{API}/auth/login", json={"email": "hello.reactdm@gmail.com", "password": "Devalokam@1"}, timeout=30).json()
    mdb.login_otps.update_one({"id": r["challenge_id"]}, {"$set": {"otp_hash": bcrypt.hashpw(b"12345678", bcrypt.gensalt()).decode(), "attempts": 0, "consumed": False}})
    u = requests.post(f"{API}/auth/login/verify-otp", json={"challenge_id": r["challenge_id"], "otp": "12345678"}, timeout=30).json()["user"]
    for k in ("password_hash", "phone_crm_passcode_hash", "phone_crm_passcode_failed_attempts", "last_location", "_id"):
        assert k not in u, k
    assert u["email"] == "hello.reactdm@gmail.com"
