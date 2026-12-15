# WhatsApp CRM Phase 1: settings, templates, auto, webhook, inbox, panel/actions, broadcasts, dashboard, cron
import os
import time
import uuid
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api/crm/whatsapp"
SUPER_TOK = open("/root/wa_superadmin.tok").read().strip()
OFFICE_TOK = open("/root/wa_office_staff.tok").read().strip()
KNOWN_PHONE = "919019069059"
NOT_CONNECTED = "sender number"  # tests run in legacy mode with no sender so nothing is really sent

S = {"Authorization": f"Bearer {SUPER_TOK}"}
O = {"Authorization": f"Bearer {OFFICE_TOK}"}
CREATED = {"templates": [], "convs": [], "quick": [], "broadcasts": [], "tickets": [], "leads": [], "phones": []}


def token():
    return requests.get(f"{API}/settings", headers=S, timeout=30).json()["verify_token"]


def hook(phone, text, mid=None, name="TEST_Sender"):
    body = {"entry": [{"changes": [{"value": {"contacts": [{"wa_id": phone, "profile": {"name": name}}],
                                                "messages": [{"from": phone, "id": mid or f"wamid.TEST_{uuid.uuid4().hex}",
                                                              "type": "text", "text": {"body": text}}]}}]}]}
    r = requests.post(f"{BASE_URL}/api/public/whatsapp/webhook/{token()}", json=body, timeout=30)
    assert r.status_code == 200
    time.sleep(1.5)
    return body


def conv_for(phone):
    rows = requests.get(f"{API}/conversations", params={"q": phone}, headers=S, timeout=30).json()
    return next((c for c in rows if c["phone"] == phone), None)


@pytest.fixture(scope="module", autouse=True)
def safe_mode():
    # Real 2Factor keys exist: force legacy mode with no sender so no test ever delivers a message.
    requests.put(f"{API}/settings", headers=S, json={"mode": "2factor", "sender": ""}, timeout=30)
    yield
    requests.put(f"{API}/settings", headers=S, json={"mode": "cloud", "cloud_base": "https://api.2factor.in"}, timeout=30)


@pytest.fixture(scope="module")
def tpl():
    r = requests.post(f"{API}/templates", headers=S, json={"name": f"test_tpl_{uuid.uuid4().hex[:6]}",
                                                           "body": "Hi {{1}}, due {{2}}", "category": "utility"}, timeout=30)
    assert r.status_code == 200, r.text
    d = r.json()
    CREATED["templates"].append(d["id"])
    return d


@pytest.fixture(scope="module")
def known_conv():
    hook(KNOWN_PHONE, "TEST_hello from known customer")
    c = conv_for(KNOWN_PHONE)
    assert c, "conversation not created"
    CREATED["convs"].append(c["id"])
    return c


# ---- settings ----
class TestSettings:
    def test_get_settings_super(self):
        d = requests.get(f"{API}/settings", headers=S, timeout=30).json()
        assert d["key_set"] is True and d["mode"] == "2factor" and d["session_supported"] is False
        assert "/api/public/whatsapp/webhook/" in d["webhook_url"] and d["verify_token"]

    def test_office_forbidden(self):
        assert requests.get(f"{API}/settings", headers=O, timeout=30).status_code == 403
        assert requests.put(f"{API}/settings", headers=O, json={"mode": "cloud"}, timeout=30).status_code == 403

    def test_mode_cloud_then_back(self):
        d = requests.put(f"{API}/settings", headers=S, json={"mode": "cloud"}, timeout=30).json()
        assert d["mode"] == "cloud" and d["session_supported"] is True
        d = requests.put(f"{API}/settings", headers=S, json={"mode": "2factor"}, timeout=30).json()
        assert d["mode"] == "2factor" and d["session_supported"] is False

    def test_connection_test_fails_gracefully(self, tpl):
        r = requests.post(f"{API}/settings/test", headers=S, json={"phone": "919999900001", "template_id": tpl["id"]}, timeout=30)
        assert r.status_code == 200 and r.json()["ok"] is False and NOT_CONNECTED in r.json()["message"]
        CREATED["phones"].append("919999900001")


# ---- templates ----
class TestTemplates:
    def test_var_count_and_list(self, tpl):
        assert tpl["var_count"] == 2
        rows = requests.get(f"{API}/templates", headers=O, timeout=30).json()
        assert any(t["id"] == tpl["id"] for t in rows)

    def test_bad_name(self):
        r = requests.post(f"{API}/templates", headers=S, json={"name": "Bad Name", "body": "x"}, timeout=30)
        assert r.status_code == 422

    def test_office_cannot_create(self):
        r = requests.post(f"{API}/templates", headers=O, json={"name": "test_x", "body": "x"}, timeout=30)
        assert r.status_code == 403

    def test_edit_delete(self):
        r = requests.post(f"{API}/templates", headers=S, json={"name": f"test_del_{uuid.uuid4().hex[:6]}", "body": "a {{1}}"}, timeout=30)
        tid = r.json()["id"]
        r = requests.put(f"{API}/templates/{tid}", headers=S, json={"name": r.json()["name"], "body": "a {{1}} {{3}}"}, timeout=30)
        assert r.status_code == 200 and r.json()["var_count"] == 3
        assert requests.delete(f"{API}/templates/{tid}", headers=S, timeout=30).status_code == 200
        assert requests.delete(f"{API}/templates/{tid}", headers=S, timeout=30).status_code == 404


# ---- auto ----
class TestAuto:
    def test_get_and_validation(self, tpl):
        d = requests.get(f"{API}/auto", headers=S, timeout=30).json()
        assert {"invoice", "pickup", "due", "report"} <= set(d["events"].keys())
        bad = {"master": False, "events": {"invoice": {"on": True}}, "due": {"before_days": 3, "after_every_days": 7, "hour": 10}}
        assert requests.put(f"{API}/auto", headers=S, json=bad, timeout=30).status_code == 400
        assert requests.get(f"{API}/auto", headers=O, timeout=30).status_code == 403

    def test_preview_and_test(self, tpl):
        r = requests.post(f"{API}/auto/preview", headers=S, json={"event": "due", "template_id": tpl["id"], "mapping": ["first_name", "due_amount"]}, timeout=30)
        assert r.status_code == 200 and "{{" not in r.json()["text"]
        r = requests.post(f"{API}/auto/test", headers=S, json={"event": "due", "template_id": tpl["id"], "mapping": ["first_name", "due_amount"], "phone": "919999900001"}, timeout=30)
        assert r.status_code == 200 and r.json()["ok"] is False and NOT_CONNECTED in r.json()["message"]


# ---- webhook ----
class TestWebhook:
    def test_verify(self):
        t = token()
        r = requests.get(f"{BASE_URL}/api/public/whatsapp/webhook/{t}", params={"hub.mode": "subscribe", "hub.verify_token": t, "hub.challenge": "123"}, timeout=30)
        assert r.status_code == 200 and r.text == "123"
        assert requests.get(f"{BASE_URL}/api/public/whatsapp/webhook/nope-xyz", timeout=30).status_code == 404
        assert requests.post(f"{BASE_URL}/api/public/whatsapp/webhook/nope-xyz", json={}, timeout=30).status_code == 404

    def test_inbound_linked_and_dedupe(self, known_conv):
        assert known_conv["contact_type"] == "customer", known_conv
        mid = f"wamid.TEST_{uuid.uuid4().hex}"
        before = conv_for(KNOWN_PHONE)["unread"]
        hook(KNOWN_PHONE, "TEST_dup", mid=mid)
        hook(KNOWN_PHONE, "TEST_dup", mid=mid)
        assert conv_for(KNOWN_PHONE)["unread"] == before + 1

    def test_unread_count(self, known_conv):
        assert requests.get(f"{API}/unread-count", headers=O, timeout=30).json()["count"] >= 1

    def test_stop_optout_excluded(self):
        ph = "91999990" + str(uuid.uuid4().int)[:4]
        CREATED["phones"].append(ph)
        hook(ph, "STOP")
        c = conv_for(ph)
        CREATED["convs"].append(c["id"])
        assert c["opted_out"] is True


# ---- inbox ----
class TestInbox:
    def test_filters(self, known_conv):
        un = requests.get(f"{API}/conversations", params={"status": "unread"}, headers=S, timeout=30).json()
        assert any(c["id"] == known_conv["id"] for c in un)
        d = requests.get(f"{API}/conversations/{known_conv['id']}", headers=S, timeout=30).json()
        assert d["conversation"]["unread"] == 0 and len(d["messages"]) >= 1 and d["session_open"] is True
        assert d["session_supported"] is False

    def test_reply_2factor_400(self, known_conv):
        r = requests.post(f"{API}/conversations/{known_conv['id']}/reply", headers=S, json={"text": "hi"}, timeout=30)
        assert r.status_code == 400 and "session" in r.json()["detail"].lower()

    def test_template_send_fails(self, known_conv, tpl):
        r = requests.post(f"{API}/conversations/{known_conv['id']}/template", headers=O, json={"template_id": tpl["id"], "values": ["a", "b"]}, timeout=30)
        assert r.status_code == 400 and NOT_CONNECTED in r.text
        msgs = requests.get(f"{API}/conversations/{known_conv['id']}", headers=S, timeout=30).json()["messages"]
        last = [m for m in msgs if m["direction"] == "out"][-1]
        assert last["status"] == "failed" and NOT_CONNECTED in last["error"] and last["sent_by_name"]
        r = requests.post(f"{API}/conversations/{known_conv['id']}/template", headers=O, json={"template_id": tpl["id"], "values": ["a"]}, timeout=30)
        assert r.status_code == 400 and "blanks" in r.text

    def test_status(self, known_conv):
        for st in ("closed", "open"):
            assert requests.post(f"{API}/conversations/{known_conv['id']}/status", headers=S, json={"status": st}, timeout=30).status_code == 200
            rows = requests.get(f"{API}/conversations", params={"status": st}, headers=S, timeout=30).json()
            assert any(c["id"] == known_conv["id"] for c in rows)

    def test_panel(self, known_conv):
        p = requests.get(f"{API}/conversations/{known_conv['id']}/panel", headers=S, timeout=30).json()
        assert p["kind"] == "customer"
        for k in ("customer_code", "mr_no", "plan", "address", "ward", "health_zone", "due_amount", "invoices", "pickups", "prescriptions", "lab_reports"):
            assert k in p
        assert p["due_amount"] > 0

    def test_action_ownership_and_guidance(self, known_conv):
        p = requests.get(f"{API}/conversations/{known_conv['id']}/panel", headers=S, timeout=30).json()
        r = requests.post(f"{API}/conversations/{known_conv['id']}/action", headers=S, json={"action": "invoice", "ref_id": "not-mine"}, timeout=30)
        assert r.status_code == 404
        if p["invoices"]:
            r = requests.post(f"{API}/conversations/{known_conv['id']}/action", headers=S, json={"action": "invoice", "ref_id": p["invoices"][0]["id"]}, timeout=30)
            assert r.status_code == 400 and "24 hours" in r.json()["detail"], r.text
        r = requests.post(f"{API}/conversations/{known_conv['id']}/action", headers=S, json={"action": "due_link"}, timeout=60)
        assert r.status_code == 400, r.text

    def test_ticket(self, known_conv):
        r = requests.post(f"{API}/conversations/{known_conv['id']}/ticket", headers=O, json={"issue": "TEST_ issue from wa", "priority": "low"}, timeout=30)
        assert r.status_code == 200 and r.json()["ticket_no"].startswith("TKT-")
        CREATED["tickets"].append(r.json()["id"])
        msgs = requests.get(f"{API}/conversations/{known_conv['id']}", headers=S, timeout=30).json()["messages"]
        assert any(m.get("type") == "system" and r.json()["ticket_no"] in m["body"] for m in msgs)

    def test_link_and_lead_unknown(self):
        ph = "91999991" + str(uuid.uuid4().int)[:4]
        CREATED["phones"].append(ph)
        hook(ph, "TEST_unknown hello")
        c = conv_for(ph)
        CREATED["convs"].append(c["id"])
        assert c["contact_type"] == "unknown"
        p = requests.get(f"{API}/conversations/{c['id']}/panel", headers=S, timeout=30).json()
        assert p["kind"] == "unknown"
        found = requests.get(f"{API}/contacts/search", params={"q": "9019069059"}, headers=S, timeout=30).json()
        assert found and found[0]["kind"] == "customer"
        r = requests.post(f"{API}/conversations/{c['id']}/link", headers=S, json={"kind": "customer", "id": "nope"}, timeout=30)
        assert r.status_code == 404
        r = requests.post(f"{API}/conversations/{c['id']}/lead", headers=S, json={"name": "TEST_WA Lead"}, timeout=30)
        assert r.status_code == 200 and r.json()["contact_type"] == "lead"
        CREATED["leads"].append(r.json()["contact_id"])
        r = requests.post(f"{API}/conversations/{c['id']}/link", headers=S, json={"kind": "customer", "id": found[0]["id"]}, timeout=30)
        assert r.status_code == 200 and r.json()["contact_type"] == "customer"

    def test_quick_replies(self):
        r = requests.post(f"{API}/quick-replies", headers=O, json={"title": "TEST_qr", "text": "Thanks!"}, timeout=30)
        assert r.status_code == 200
        qid = r.json()["id"]
        assert any(q["id"] == qid for q in requests.get(f"{API}/quick-replies", headers=O, timeout=30).json())
        requests.delete(f"{API}/quick-replies/{qid}", headers=O, timeout=30)
        assert not any(q["id"] == qid for q in requests.get(f"{API}/quick-replies", headers=O, timeout=30).json())


class TestOptout:
    def test_customer_auto_optout(self, known_conv):
        cid = known_conv["contact_id"]
        orig = requests.get(f"{API}/customers/{cid}/auto-optout", headers=S, timeout=30).json()["off"]
        assert requests.put(f"{API}/customers/{cid}/auto-optout", headers=O, json={"off": not orig}, timeout=30).json()["off"] == (not orig)
        assert requests.get(f"{API}/customers/{cid}/auto-optout", headers=S, timeout=30).json()["off"] == (not orig)
        requests.put(f"{API}/customers/{cid}/auto-optout", headers=S, json={"off": orig}, timeout=30)
        assert requests.get(f"{API}/customers/nope/auto-optout", headers=S, timeout=30).status_code == 404


# ---- broadcasts ----
class TestBroadcasts:
    def test_options_audience(self):
        o = requests.get(f"{API}/broadcasts/options", headers=O, timeout=30).json()
        assert "packages" in o and "health_zones" in o and "partner_types" in o
        a = requests.post(f"{API}/broadcasts/audience", headers=O, json={"kind": "customers", "filters": {}}, timeout=60).json()["count"]
        d = requests.post(f"{API}/broadcasts/audience", headers=O, json={"kind": "customers", "filters": {"has_dues": True}}, timeout=60).json()["count"]
        h = requests.post(f"{API}/broadcasts/audience", headers=O, json={"kind": "customers", "filters": {"due_min": 99999999}}, timeout=60).json()["count"]
        assert a >= d >= h and h == 0
        p = requests.post(f"{API}/broadcasts/audience", headers=O, json={"kind": "partners", "partner_types": ["lab"]}, timeout=60)
        assert p.status_code == 200

    def test_stop_excluded_from_picked(self, known_conv):
        cid = known_conv["contact_id"]
        a = requests.post(f"{API}/broadcasts/audience", headers=S, json={"kind": "picked", "picked": [{"kind": "customer", "id": cid}]}, timeout=30).json()
        assert a["count"] == 1

    def test_office_flow_reject(self, known_conv, tpl):
        aud = {"kind": "picked", "picked": [{"kind": "customer", "id": known_conv["contact_id"]}]}
        r = requests.post(f"{API}/broadcasts", headers=O, json={"name": "TEST_bc short", "audience": aud, "template_id": tpl["id"], "mapping": ["first_name"]}, timeout=30)
        assert r.status_code == 400
        r = requests.post(f"{API}/broadcasts", headers=O, json={"name": "TEST_bc office", "audience": aud, "template_id": tpl["id"], "mapping": ["first_name", "due_amount"]}, timeout=30)
        assert r.status_code == 200 and r.json()["status"] == "pending_approval"
        bid = r.json()["id"]
        CREATED["broadcasts"].append(bid)
        assert requests.post(f"{API}/broadcasts/{bid}/approve", headers=O, timeout=30).status_code == 403
        assert requests.post(f"{API}/broadcasts/{bid}/reject", headers=S, json={}, timeout=30).status_code == 422
        assert requests.post(f"{API}/broadcasts/{bid}/reject", headers=S, json={"reason": "TEST_no"}, timeout=30).json()["status"] == "rejected"
        assert requests.get(f"{API}/broadcasts/{bid}", headers=S, timeout=30).json()["reject_reason"] == "TEST_no"

    def test_office_approve_sends_failed(self, known_conv, tpl):
        aud = {"kind": "picked", "picked": [{"kind": "customer", "id": known_conv["contact_id"]}]}
        bid = requests.post(f"{API}/broadcasts", headers=O, json={"name": "TEST_bc approve", "audience": aud, "template_id": tpl["id"], "mapping": ["first_name", "due_amount"]}, timeout=30).json()["id"]
        CREATED["broadcasts"].append(bid)
        assert requests.post(f"{API}/broadcasts/{bid}/approve", headers=S, timeout=30).json()["status"] == "approved"
        time.sleep(4)
        b = requests.get(f"{API}/broadcasts/{bid}", headers=S, timeout=30).json()
        assert b["status"] == "failed" and b["report"]["failed"] == 1 and b["report"]["sent"] == 0
        assert NOT_CONNECTED in b["recipients"][0]["error"]

    def test_schedule_and_cancel(self, known_conv, tpl):
        aud = {"kind": "picked", "picked": [{"kind": "customer", "id": known_conv["contact_id"]}]}
        bid = requests.post(f"{API}/broadcasts", headers=O, json={"name": "TEST_bc sched", "audience": aud, "template_id": tpl["id"], "mapping": ["first_name", "due_amount"], "schedule_at": "2030-01-01T10:00"}, timeout=30).json()["id"]
        CREATED["broadcasts"].append(bid)
        assert requests.post(f"{API}/broadcasts/{bid}/approve", headers=S, timeout=30).json()["status"] == "scheduled"
        assert requests.post(f"{API}/broadcasts/{bid}/cancel", headers=O, timeout=30).json()["status"] == "cancelled"
        assert requests.post(f"{API}/broadcasts/{bid}/cancel", headers=O, timeout=30).status_code == 400

    def test_super_direct(self, known_conv, tpl):
        aud = {"kind": "picked", "picked": [{"kind": "customer", "id": known_conv["contact_id"]}]}
        r = requests.post(f"{API}/broadcasts", headers=S, json={"name": "TEST_bc super", "audience": aud, "template_id": tpl["id"], "mapping": ["first_name", "due_amount"]}, timeout=30)
        assert r.json()["status"] == "approved"
        CREATED["broadcasts"].append(r.json()["id"])

    def test_upload_pdf(self):
        files = {"file": ("test.pdf", b"%PDF-1.4\n%TEST\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF", "application/pdf")}
        r = requests.post(f"{API}/broadcasts/upload", headers=S, files=files, timeout=60)
        assert r.status_code == 200, f"{r.status_code} {r.text[:200]}"
        url = r.json()["url"]
        assert "/api/public/wa-doc/" in url
        tok = url.split("/api/public/wa-doc/")[1]
        g = requests.get(f"{BASE_URL}/api/public/wa-doc/{tok}", timeout=60)
        assert g.status_code == 200 and g.content.startswith(b"%PDF") and "pdf" in g.headers["content-type"]
        bad = requests.post(f"{API}/broadcasts/upload", headers=S, files={"file": ("a.txt", b"hello", "text/plain")}, timeout=60)
        assert bad.status_code == 400


class TestMisc:
    def test_dashboard(self):
        d = requests.get(f"{API}/dashboard", headers=O, timeout=30).json()
        for k in ("inbound_today", "outbound_today", "unread_chats", "avg_first_reply_min", "per_staff", "auto", "pending_broadcasts"):
            assert k in d
        assert d["inbound_today"] >= 1

    def test_cron_unauth(self):
        assert requests.post(f"{BASE_URL}/api/cron/whatsapp-tick", timeout=30).status_code == 401

    def test_wa_doc_bad(self):
        assert requests.get(f"{BASE_URL}/api/public/wa-doc/bad-token", timeout=30).status_code == 404

    def test_rotate_webhook(self):
        old = token()
        d = requests.post(f"{API}/settings/rotate-webhook", headers=S, timeout=30).json()
        assert d["verify_token"] != old
        assert requests.get(f"{BASE_URL}/api/public/whatsapp/webhook/{old}", timeout=30).status_code == 404

    def test_stop_excluded_after(self, known_conv):
        # STOP from the known customer must exclude them from broadcasts; START restores
        cid = known_conv["contact_id"]
        hook(KNOWN_PHONE, "STOP")
        a = requests.post(f"{API}/broadcasts/audience", headers=S, json={"kind": "picked", "picked": [{"kind": "customer", "id": cid}]}, timeout=30).json()
        hook(KNOWN_PHONE, "START")
        assert a["count"] == 0
