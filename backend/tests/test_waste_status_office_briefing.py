# Regression: waste-type active/inactive status + office staff daily briefing (iter 300)
# Requires: python tests/briefing_fixture.py setup (creates TEST_ office user + data in /tmp/briefing_fixture.json)
import json, os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL") or open("/app/frontend/.env").read().split("REACT_APP_BACKEND_URL=")[1].split()[0]
BASE_URL = BASE_URL.rstrip("/")
WT = "b92d8b4f-47b9-47f5-8379-9510cc28eefd"
S = json.load(open("/tmp/briefing_fixture.json"))


def h(tok):
    return {"Authorization": f"Bearer {tok}"}


@pytest.fixture(scope="module")
def sa():
    return h(open("/app/memory/.sa_tok").read().strip())


@pytest.fixture(scope="module")
def office():
    return h(S["token"])


# ---- Waste type status ----
class TestWasteTypeStatus:
    @pytest.fixture(autouse=True, scope="class")
    def restore(self):
        yield
        tok = h(open("/app/memory/.sa_tok").read().strip())
        requests.patch(f"{BASE_URL}/api/waste-types/{WT}/status", json={"status": "active"}, headers=tok)

    def test_deactivate_and_filters(self, sa, office):
        r = requests.patch(f"{BASE_URL}/api/waste-types/{WT}/status", json={"status": "inactive"}, headers=sa)
        assert r.status_code == 200 and r.json()["status"] == "inactive"
        allw = requests.get(f"{BASE_URL}/api/waste-types", headers=sa).json()
        me = [w for w in allw if w["id"] == WT]
        assert me and me[0]["status"] == "inactive"
        act = requests.get(f"{BASE_URL}/api/waste-types?active_only=true", headers=sa).json()
        assert WT not in [w["id"] for w in act]
        pub = requests.get(f"{BASE_URL}/api/public/waste-types?category=D-BMW").json()
        ids = [w["id"] for w in (pub if isinstance(pub, list) else pub.get("items", pub.get("waste_types", [])))]
        assert WT not in ids
        cats = requests.get(f"{BASE_URL}/api/service-request-helpers/waste-categories", headers=sa)
        assert cats.status_code == 200 and WT not in cats.text

    def test_put_preserves_status(self, sa):
        allw = requests.get(f"{BASE_URL}/api/waste-types", headers=sa).json()
        doc = [w for w in allw if w["id"] == WT][0]
        body = {k: v for k, v in doc.items() if k not in ("id", "tenant_id", "created_at", "_id", "status_changed_at", "status_changed_by", "updated_at")}
        r = requests.put(f"{BASE_URL}/api/waste-types/{WT}", json=body, headers=sa)
        assert r.status_code == 200, r.text
        doc2 = [w for w in requests.get(f"{BASE_URL}/api/waste-types", headers=sa).json() if w["id"] == WT][0]
        assert doc2["status"] == "inactive"
        assert doc2["waste_name"] == doc["waste_name"]

    def test_invalid_status_422(self, sa):
        r = requests.patch(f"{BASE_URL}/api/waste-types/{WT}/status", json={"status": "foo"}, headers=sa)
        assert r.status_code == 422

    def test_unknown_id_404(self, sa):
        r = requests.patch(f"{BASE_URL}/api/waste-types/nope-xyz/status", json={"status": "active"}, headers=sa)
        assert r.status_code == 404

    def test_office_cannot_toggle(self, office):
        r = requests.patch(f"{BASE_URL}/api/waste-types/{WT}/status", json={"status": "inactive"}, headers=office)
        assert r.status_code == 403

    def test_reactivate(self, sa):
        r = requests.patch(f"{BASE_URL}/api/waste-types/{WT}/status", json={"status": "active"}, headers=sa)
        assert r.status_code == 200
        act = requests.get(f"{BASE_URL}/api/waste-types?active_only=true", headers=sa).json()
        assert WT in [w["id"] for w in act]


# ---- Office briefing ----
class TestBriefing:
    def test_briefing_shape(self, office):
        r = requests.get(f"{BASE_URL}/api/my-duty/briefing", headers=office)
        assert r.status_code == 200, r.text
        d = r.json()
        sr1, sr2, sr3 = S["srs"]
        t1, t2, t3 = S["tickets"]
        task_ids = [x["id"] for x in d["tasks"]]
        assert sr1 in task_ids and sr2 in task_ids and sr3 not in task_ids
        tk = [x["id"] for x in d["tickets"]]
        assert t1 in tk and t2 in tk and t3 not in tk
        due_tasks = [x["id"] for x in d["due"]["tasks"]]
        assert sr1 in due_tasks and sr2 in due_tasks
        assert [x["id"] for x in d["due"]["tickets"]] == [t1]
        p = d["due"]["payments"]
        assert p["count"] == 1 and p["customers"] == 1 and p["amount"] == 1200.0
        assert p["top"][0]["customer_id"] == S["customers"][0]
        assert [x["id"] for x in d["todo"]["tasks"]] == [sr1]
        assert [x["id"] for x in d["todo"]["tickets"]] == [t1]
        assert d["counts"] == {"tasks": 2, "tickets": 2, "overdue": 2}
        ld = d["last_duty"]
        assert ld["ok"] is False and ld["ended_properly"] is False and ld["logged_out"] is False
        assert d["duty"] is None and d["day_summary"] is None

    def test_briefing_no_auth(self):
        assert requests.get(f"{BASE_URL}/api/my-duty/briefing").status_code in (401, 403)

    def test_summary_too_short(self, office):
        r = requests.post(f"{BASE_URL}/api/my-duty/day-summary", json={"summary": "abc"}, headers=office)
        assert r.status_code == 422

    def test_summary_bad_status(self, office):
        r = requests.post(f"{BASE_URL}/api/my-duty/day-summary",
                          json={"summary": "TEST_done things", "ticket_updates": [{"id": S["tickets"][0], "status": "closed"}]},
                          headers=office)
        assert r.status_code == 422

    def test_summary_foreign_ticket_404(self, office):
        r = requests.post(f"{BASE_URL}/api/my-duty/day-summary",
                          json={"summary": "TEST_done things", "ticket_updates": [{"id": S["tickets"][2], "status": "resolved"}]},
                          headers=office)
        assert r.status_code == 404

    def test_summary_save_and_upsert(self, office):
        t1 = S["tickets"][0]
        r = requests.post(f"{BASE_URL}/api/my-duty/day-summary",
                          json={"summary": "TEST_closed one ticket", "ticket_updates": [{"id": t1, "status": "resolved"}]},
                          headers=office)
        assert r.status_code == 200 and r.json()["tickets_updated"] == 1
        d = requests.get(f"{BASE_URL}/api/my-duty/briefing", headers=office).json()
        assert d["day_summary"]["summary"] == "TEST_closed one ticket"
        assert t1 not in [x["id"] for x in d["tickets"]]
        r2 = requests.post(f"{BASE_URL}/api/my-duty/day-summary", json={"summary": "TEST_updated summary"}, headers=office)
        assert r2.status_code == 200 and r2.json()["tickets_updated"] == 0
        d2 = requests.get(f"{BASE_URL}/api/my-duty/briefing", headers=office).json()
        assert d2["day_summary"]["summary"] == "TEST_updated summary"
        # restore ticket to open for UI test
        r3 = requests.post(f"{BASE_URL}/api/my-duty/day-summary",
                           json={"summary": "TEST_updated summary", "ticket_updates": [{"id": t1, "status": "open"}]},
                           headers=office)
        assert r3.status_code == 200 and r3.json()["tickets_updated"] == 1
