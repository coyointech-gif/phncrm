# Iter 363 · Retest of iter-362 fixes: delay-request guard, rating guard, short sound upload, office escalation
# independent of rm_escalation toggle, notify_office active/deleted filter, test-endpoint sample values,
# completed body weight text, concurrent duplicate ratings -> 409.
# Requires: python3 /app/backend/tests/wc_fixture_helper.py setup
import asyncio
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
import requests
from dotenv import load_dotenv

load_dotenv("/app/backend/.env")
BASE_URL = None
for line in open("/app/frontend/.env"):
    if line.startswith("REACT_APP_BACKEND_URL="):
        BASE_URL = line.split("=", 1)[1].strip().rstrip("/")
API = f"{BASE_URL}/api"
CTX = json.load(open("/tmp/wc_ctx.json"))
T = 60
ADM = {"Authorization": f"Bearer {CTX['admin_tok']}"}
CUS = {"Authorization": f"Bearer {CTX['cust_tok']}"}
MP3 = "/usr/lib/code-server/lib/vscode/out/vs/platform/accessibilitySignal/browser/media/break.mp3"


def _db(fn):
    from motor.motor_asyncio import AsyncIOMotorClient

    async def run():
        c = AsyncIOMotorClient(os.environ["MONGO_URL"])
        try:
            return await fn(c[os.environ["DB_NAME"]])
        finally:
            c.close()
    return asyncio.run(run())


def alerts(sr_id, key=None):
    q = {"ref_id": sr_id, "customer_id": CTX["customer_id"], **({"wc_key": key} if key else {})}
    return _db(lambda d: d.customer_alerts.find(q, {"_id": 0}).to_list(100))


@pytest.fixture(scope="module", autouse=True)
def restore_config():
    orig = _db(lambda d: d.wc_notify_config.find_one({"tenant_id": CTX["tenant_id"]}, {"_id": 0}))
    yield
    async def back(d):
        if orig is None:
            await d.wc_notify_config.delete_one({"tenant_id": CTX["tenant_id"]})
        else:
            await d.wc_notify_config.replace_one({"tenant_id": CTX["tenant_id"]}, orig)
    _db(back)


# delay-request / rating guards
class TestGuards:
    def test_delay_request_requires_delayed(self):
        r = requests.post(f"{API}/me/collection/{CTX['srs']['plain']}/delay-request", headers=CUS, json={"choice": "reassign"}, timeout=T)
        assert r.status_code == 400, r.text
        assert "delayed" in r.text.lower()
        sr = _db(lambda d: d.service_requests.find_one({"id": CTX["srs"]["plain"]}, {"_id": 0, "delayed": 1}))
        assert not sr.get("delayed")
        assert _db(lambda d: d.tickets.count_documents({"wc_sr_id": CTX["srs"]["plain"]})) == 0

    def test_rating_not_completed_not_delayed(self):
        r = requests.post(f"{API}/me/collection/{CTX['srs']['plain']}/rating", headers=CUS, json={"stars": 4}, timeout=T)
        assert r.status_code == 400, r.text


# sound upload short files
class TestSoundShort:
    @pytest.mark.parametrize("payload", [b"\xff", b"I", b"ID3", b"", b"\xff\xfb" + b"\0" * 10])
    def test_tiny_file_400(self, payload):
        r = requests.post(f"{API}/admin/wc-notify/sounds/gentle", headers=ADM, files={"file": ("TEST_t.mp3", payload, "audio/mpeg")}, timeout=T)
        assert r.status_code == 400, (payload, r.status_code, r.text)


# office escalation independent of rm_escalation toggle + recipient filter
class TestOffice:
    def test_rm_escalation_off_still_notifies_office(self):
        r = requests.put(f"{API}/admin/wc-notify/config", headers=ADM, json={"events": {"rm_escalation": {"enabled": False}}}, timeout=T)
        assert r.status_code == 200
        sr = CTX["srs"]["delayed2"]
        r = requests.post(f"{API}/me/collection/{sr}/delay-request", headers=CUS, json={"choice": "reschedule", "comment": "TEST_ off"}, timeout=T)
        assert r.status_code == 200, r.text
        tk = r.json()["ticket"]
        time.sleep(2)
        n = _db(lambda d: d.notifications.find({"kind": "wc_ops", "subject": {"$regex": tk["ticket_no"]}}, {"_id": 0, "recipient_id": 1}).to_list(50))
        assert n, "no office notification when rm_escalation off"
        assert not alerts(sr, "rm_escalation"), "customer rm_escalation alert sent although disabled"
        CTX.setdefault("_ticket_recipients", [x["recipient_id"] for x in n])
        requests.put(f"{API}/admin/wc-notify/config", headers=ADM, json={}, timeout=T)

    def test_notify_office_skips_inactive_deleted(self):
        rid = CTX.get("_ticket_recipients") or []
        assert rid
        users = _db(lambda d: d.users.find({"id": {"$in": rid}}, {"_id": 0, "id": 1, "is_active": 1, "deleted_at": 1, "active": 1, "role": 1}).to_list(50))
        bad = [u for u in users if u.get("is_active") is False or u.get("deleted_at") or u.get("active") is False]
        assert not bad, bad
        expected = _db(lambda d: d.users.count_documents({"tenant_id": CTX["tenant_id"], "role": {"$in": ["superadmin", "admin", "manager"]},
                                                          "is_active": {"$ne": False}, "active": {"$ne": False}, "deleted_at": None}))
        assert len(set(rid)) >= expected


# test endpoint sample values
class TestSamples:
    @pytest.mark.parametrize("key", ["skipped", "completed", "rm_escalation", "accepted", "nearby", "reached"])
    def test_test_endpoint_fills_samples(self, key):
        r = requests.post(f"{API}/admin/wc-notify/test", headers=ADM, params={"sr_id": CTX["srs"]["plain"], "key": key}, timeout=T)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["sent"] is True
        b = d["body"]
        for bad in ("Reason: .", "Bags collected: .", "Total weight: .", "Total weight: kg", "()", "ticket .", "{"):
            assert bad not in b, (key, b)
        if key == "completed":
            assert "Total weight: 4.4 kg" in b and "Bags collected: 2" in b, b
        if key == "skipped":
            assert "Reason: Customer unavailable" in b

    def test_on_completed_no_bags_reads_not_recorded(self):
        import subprocess
        code = ("import asyncio,sys;sys.path.insert(0,'/app/backend');from dotenv import load_dotenv;load_dotenv('/app/backend/.env');"
                f"import wc_notify;asyncio.run(wc_notify.on_completed('{CTX['tenant_id']}','{CTX['srs']['completed3']}'))")
        p = subprocess.run(["python3", "-c", code], capture_output=True, text=True, timeout=90)
        assert p.returncode == 0, p.stderr[-800:]
        a = alerts(CTX["srs"]["completed3"], "completed")
        assert a, "no completed alert"
        b = a[-1]["body"]
        assert "Total weight: not recorded" in b and "— kg" not in b and "not recorded kg" not in b, b


# concurrent duplicate ratings
class TestRatingRace:
    def test_concurrent_ratings_one_wins(self):
        sr = CTX["srs"]["completed2"]

        def post(i):
            return requests.post(f"{API}/me/collection/{sr}/rating", headers=CUS, json={"stars": 2, "comment": f"TEST_ race {i}"}, timeout=T).status_code
        with ThreadPoolExecutor(6) as ex:
            codes = list(ex.map(post, range(6)))
        assert codes.count(200) == 1, codes
        assert all(c in (200, 409) for c in codes), codes
        assert _db(lambda d: d.staff_ratings.count_documents({"sr_id": sr})) == 1
        idx = _db(lambda d: d.staff_ratings.index_information())
        assert any(v.get("unique") and [k for k, _ in v["key"]] == ["tenant_id", "sr_id"] for v in idx.values()), idx

    def test_low_rating_office_recipients_active(self):
        time.sleep(2)
        n = _db(lambda d: d.notifications.find({"kind": "wc_ops", "subject": {"$regex": "^Low rating"}, "body": {"$regex": "TEST_ race"}},
                                                {"_id": 0, "recipient_id": 1}).to_list(50))
        assert n
        ids = [x["recipient_id"] for x in n]
        assert len(ids) == len(set(ids)), "duplicate low-rating notifications"
        users = _db(lambda d: d.users.find({"id": {"$in": ids}}, {"_id": 0, "is_active": 1, "deleted_at": 1}).to_list(50))
        assert not [u for u in users if u.get("is_active") is False or u.get("deleted_at")]
