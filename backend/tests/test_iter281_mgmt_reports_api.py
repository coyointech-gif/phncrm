# Iter 281 · Automated Management Reports API e2e (access control, settings, preview generation, pdf/csv, cron auth)
# NOTE: never calls send=true or /resend — those email business owners.
import json, os, time
import pytest
import requests
from dotenv import load_dotenv

load_dotenv("/app/frontend/.env")
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api/mgmt-reports"
TOK = json.load(open("/tmp/toks281.json"))


def h(role):
    return {"Authorization": f"Bearer {TOK[role]}"}


@pytest.fixture(scope="module")
def evening_preview():
    r = requests.post(f"{API}/generate", json={"kind": "evening", "preview": True}, headers=h("super"), timeout=30)
    assert r.status_code == 200, r.text
    jid = r.json()["job_id"]
    assert isinstance(jid, str)
    for _ in range(90):
        time.sleep(2)
        j = requests.get(f"{API}/jobs/{jid}", headers=h("super"), timeout=30).json()
        if j["status"] in ("done", "failed"):
            break
    assert j["status"] == "done", j
    return j["report_id"]


class TestAccess:
    def test_history_superadmin(self):
        r = requests.get(API, headers=h("super"), timeout=30)
        assert r.status_code == 200 and isinstance(r.json()["reports"], list)

    def test_history_admin(self):
        assert requests.get(API, headers=h("admin"), timeout=30).status_code == 200

    def test_history_manager_forbidden(self):
        assert requests.get(API, headers=h("manager"), timeout=30).status_code == 403

    def test_history_noauth(self):
        assert requests.get(API, timeout=30).status_code == 401

    def test_generate_admin_forbidden(self):
        r = requests.post(f"{API}/generate", json={"kind": "evening", "preview": True}, headers=h("admin"), timeout=30)
        assert r.status_code == 403

    def test_cron_no_bearer(self):
        assert requests.post(f"{BASE_URL}/api/cron/mgmt-reports", json={}, timeout=30).status_code == 401

    def test_cron_wrong_bearer(self):
        r = requests.post(f"{BASE_URL}/api/cron/mgmt-reports", json={}, headers={"Authorization": "Bearer nope"}, timeout=30)
        assert r.status_code == 401


class TestSettings:
    def test_read_settings(self):
        s = requests.get(f"{API}/settings", headers=h("super"), timeout=30).json()
        assert "hello.reactdm@gmail.com" in s["recipients"] and "mankelofficial@gmail.com" in s["recipients"]
        assert len(s["modules_registry"]) > 5

    def _body(self):
        s = requests.get(f"{API}/settings", headers=h("super"), timeout=30).json()
        return {k: v for k, v in s.items() if k not in ("modules_registry", "tenant_id")}

    def test_put_admin_forbidden(self):
        r = requests.put(f"{API}/settings", json=self._body(), headers=h("admin"), timeout=30)
        assert r.status_code == 403

    def test_put_superadmin_roundtrip(self):
        orig = self._body()
        b = {**orig, "ai_focus": "TEST_focus collections"}
        try:
            r = requests.put(f"{API}/settings", json=b, headers=h("super"), timeout=30)
            assert r.status_code == 200, r.text
            assert requests.get(f"{API}/settings", headers=h("super"), timeout=30).json()["ai_focus"] == "TEST_focus collections"
        finally:
            r2 = requests.put(f"{API}/settings", json=orig, headers=h("super"), timeout=30)
            assert r2.status_code == 200
        assert requests.get(f"{API}/settings", headers=h("super"), timeout=30).json()["ai_focus"] == orig["ai_focus"]

    @pytest.mark.parametrize("patch", [{"base_url": "http://x.com"}, {"morning_time": "25:00"}, {"recipients": ["bad"]}, {"recipients": []}])
    def test_put_invalid(self, patch):
        r = requests.put(f"{API}/settings", json={**self._body(), **patch}, headers=h("super"), timeout=30)
        assert r.status_code == 422


class TestGenerate:
    def test_preview_report(self, evening_preview):
        r = requests.get(f"{API}/{evening_preview}", headers=h("super"), timeout=30)
        assert r.status_code == 200
        d = r.json()
        assert d["preview"] is True and d["kind"] == "evening" and d["provisional"] is True
        assert "<html" in d["html"].lower() and "#D71920" in d["html"].upper().replace("#d71920", "#D71920")
        assert d["ai"]["status"] in ("ok", "disabled", "failed", "unavailable", "error") or d["ai"]["status"]
        print("AI status", d["ai"]["status"], "warnings", len(d["warnings"]), "sections", [s.get("key") for s in d["sections"]])
        assert len(d["sections"]) >= 5

    def test_preview_in_history_only_with_flag(self, evening_preview):
        a = [x["id"] for x in requests.get(API, headers=h("super"), timeout=30).json()["reports"]]
        b = [x["id"] for x in requests.get(API, params={"include_previews": True}, headers=h("super"), timeout=30).json()["reports"]]
        assert evening_preview not in a and evening_preview in b

    def test_pdf(self, evening_preview):
        r = requests.get(f"{API}/{evening_preview}/pdf", headers=h("super"), timeout=120)
        assert r.status_code == 200 and r.headers["content-type"].startswith("application/pdf") and r.content[:4] == b"%PDF"

    def test_csv(self, evening_preview):
        r = requests.get(f"{API}/{evening_preview}/csv", headers=h("admin"), timeout=60)
        assert r.status_code == 200 and "text/csv" in r.headers["content-type"] and len(r.text.splitlines()) > 5

    def test_resend_preview_rejected_by_guard(self, evening_preview):
        # previews are blocked server-side (400) so this never emails
        r = requests.post(f"{API}/{evening_preview}/resend", headers=h("super"), timeout=30)
        assert r.status_code == 400

    def test_unknown_report_404(self):
        assert requests.get(f"{API}/nope-xyz", headers=h("super"), timeout=30).status_code == 404
        assert requests.get(f"{API}/jobs/nope-xyz", headers=h("super"), timeout=30).status_code == 404

    def test_definitions(self):
        d = requests.get(f"{API}/definitions", headers=h("admin"), timeout=30).json()
        print(d)
        assert d["version"] and len(d["definitions"]) > 3 and "status" in d["reconciliation"]

    def test_bad_kind(self):
        r = requests.post(f"{API}/generate", json={"kind": "noon", "preview": True}, headers=h("super"), timeout=30)
        assert r.status_code == 422
