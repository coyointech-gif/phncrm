"""Iter 280 · Automated management reports — mandatory edge cases (section N)."""
import asyncio
import os
import sys
from datetime import datetime, timezone

import pytest
import requests

sys.path.insert(0, "/app/backend")
from dotenv import load_dotenv  # noqa: E402

load_dotenv("/app/backend/.env")
import mgmt_report_routes as R  # noqa: E402
from mgmt_email import EmailError  # noqa: E402
from mgmt_report_render import all_kpis, render_csv, render_pdf  # noqa: E402
from payment_summary import IST  # noqa: E402

T = "tenant_mr_test"
NOW = datetime(2026, 11, 12, 8, 5, tzinfo=IST)          # morning run → period = 11 Nov (IST)
U = lambda y, mo, d, h, mi=0: datetime(y, mo, d, h, mi, tzinfo=timezone.utc).isoformat()  # noqa: E731
COLLS = ["invoices", "service_requests", "customers", "tickets", "chat_conversations", "chat_messages", "sr_reschedule_history",
         "payments", "mgmt_reports", "mgmt_report_deliveries", "mgmt_report_settings", "field_staff", "attendance", "qr_chain_of_custody"]
loop = asyncio.new_event_loop()
run = loop.run_until_complete


def drain():
    run(R.process_queue())
    while R._BG:
        run(asyncio.gather(*list(R._BG), return_exceptions=True))
SETTINGS = {**R._defaults(T), "ai_enabled": False, "recipients": ["delivered@resend.dev"], "base_url": "https://www.rescigo.in"}


async def _seed():
    db = R.db
    for c in COLLS:
        await db[c].delete_many({"tenant_id": T})
    await db.mgmt_report_runs.delete_many({"_id": {"$regex": f"^{T}:"}})
    await db.mgmt_report_settings.insert_one({**SETTINGS})
    await db.customers.insert_many([{"id": f"c{i}", "tenant_id": T, "name": f"Cust {i}", "phone": f"90000000{i}", "customer_code": f"RC{i}",
                                     "status": "active", "created_at": U(2026, 11, 11, 5), "package_id": "p1" if i == 1 else None} for i in range(1, 4)])
    it = lambda w, kg, amt, **k: {"waste_type_id": w, "qty_kg": kg, "amount": amt, **k}  # noqa: E731
    await db.invoices.insert_many([
        # dated 11 Nov but generated 12 Nov → belongs to 11 Nov; two waste lines → one invoice
        {"id": "i1", "tenant_id": T, "invoice_no": "INV1", "customer_id": "c1", "service_request_id": "s1", "date": "2026-11-11",
         "created_at": U(2026, 11, 12, 1), "total": 500, "gst_amount": 20, "payment_status": "unpaid", "status": "issued",
         "items": [{"label": "Package", "package_id": "p1", "amount": 380}, it("w1", 4, 0), it("w2", 2, 120)]},
        # package-only, no SR, created 18:20 UTC 10 Nov = 23:50 IST 10 Nov (previous day)
        {"id": "i2", "tenant_id": T, "invoice_no": "INV2", "customer_id": "c2", "created_at": U(2026, 11, 10, 18, 20), "total": 380,
         "payment_status": "paid", "paid_at": U(2026, 11, 11, 6), "status": "issued", "items": [{"label": "Package", "package_id": "p1", "amount": 380}]},
        # draft → excluded everywhere
        {"id": "i3", "tenant_id": T, "invoice_no": "INV3", "customer_id": "c3", "date": "2026-11-11", "created_at": U(2026, 11, 11, 4),
         "total": 9999, "payment_status": "draft", "status": "draft", "items": [it("w1", 50, 0)]},
    ])
    await db.service_requests.insert_many([
        # created last month, completed 11 Nov 10:00 IST → completed (historical), not created
        {"id": "s1", "tenant_id": T, "request_no": "SR1", "customer_id": "c1", "status": "COMPLETED", "created_at": U(2026, 10, 20, 5),
         "completed_at": U(2026, 11, 11, 4, 30), "invoice_id": "i1", "assigned_staff_id": "f1", "assigned_staff_name": "Anu"},
        # created 11 Nov 00:00 IST exactly (18:30 UTC 10 Nov) → in period; completed without invoice; reopened event
        {"id": "s2", "tenant_id": T, "request_no": "SR2", "customer_id": "c2", "status": "COMPLETED", "created_at": U(2026, 11, 10, 18, 30),
         "completed_at": U(2026, 11, 11, 9), "events": [{"type": "reopened", "ts": U(2026, 11, 11, 7)}]},
        # created 10 Nov 23:59 IST (18:29 UTC) → previous day; open, overdue, unassigned, rescheduled twice
        {"id": "s3", "tenant_id": T, "request_no": "SR3", "customer_id": "c3", "status": "SCHEDULED", "created_at": U(2026, 11, 10, 18, 29),
         "scheduled_date": "2026-11-11"},
    ])
    await db.sr_reschedule_history.insert_many([{"id": f"r{i}", "tenant_id": T, "service_request_id": "s3", "created_at": U(2026, 11, 11, 3 + i)} for i in range(2)])
    await db.tickets.insert_one({"id": "t1", "tenant_id": T, "ticket_no": "TKT1", "status": "open", "priority": "high", "created_at": U(2026, 10, 1, 5), "customer_id": "c3"})
    await db.chat_conversations.insert_one({"id": "cv1", "tenant_id": T, "status": "open", "unread_count_staff": 3, "customer_id": "c2"})
    await db.chat_messages.insert_many([{"id": f"m{i}", "tenant_id": T, "conversation_id": "cv1", "sender": "customer", "created_at": U(2026, 11, 11, 5, i)} for i in range(3)])


@pytest.fixture(scope="module")
def rep():
    run(_seed())
    r = run(R.generate(T, "morning", "test", now=NOW, settings=SETTINGS))
    yield r
    run(_cleanup())


async def _cleanup():
    for c in COLLS:
        await R.db[c].delete_many({"tenant_id": T})
    await R.db.mgmt_report_runs.delete_many({"_id": {"$regex": f"^{T}:"}})


def K(r):
    return all_kpis(r)


def test_periods_ist_monday_week(rep):
    p = rep["periods"]
    assert p["day"]["start"].startswith("2026-11-11T00:00:00+05:30") and p["day"]["end"].startswith("2026-11-12T00:00:00+05:30")
    assert p["week"]["lo"] == "2026-11-09"  # Monday
    assert p["mtd"]["lo"] == "2026-11-01" and p["mtd_prev"]["lo"] == "2026-10-01" and p["mtd_prev"]["hi"] == "2026-10-11"
    assert rep["scheduled_cutoff"].startswith("2026-11-12T00:00:00") and rep["extracted_at"]


def test_invoice_date_vs_creation_and_draft_and_multiline(rep):
    k = K(rep)
    assert k["inv_count"]["day"] == 1 and k["inv_amount"]["day"] == 500      # i1 only (dated 11th, created 12th); i3 draft excluded
    assert k["inv_count"]["day_prev"] == 1                                    # i2 created 23:50 IST on 10th
    assert k["gst"]["day"] == 20


def test_payment_date_vs_invoice_date(rep):
    k = K(rep)
    assert k["collected"]["day"] == 380 and k["inv_amount"]["day_prev"] == 380


def test_package_only_zero_value_waste_lines(rep):
    k = K(rep)
    assert k["pkg_only"]["day_prev"] == 1 and k["pkg_only"]["day"] == 0
    assert k["w_kg_covered"]["day"] == 4 and k["w_kg_extra"]["day"] == 2 and k["w_pkg_fees"]["day"] == 380
    assert k["w_rev"]["day"] != k["inv_amount"]["day"]                       # waste revenue never equals invoice revenue here


def test_sr_midnight_boundaries_and_history(rep):
    k = K(rep)
    assert k["sr_created"]["day"] == 1          # s2 (00:00 IST) in; s3 (23:59 IST previous day) out
    assert k["sr_created"]["day_prev"] == 1
    assert k["sr_completed"]["day"] == 2        # s1 historical + s2
    assert k["sr_reopened"]["day"] == 1 and k["sr_rescheduled"]["day"] == 2
    assert k["sr_opening"]["day"] == 2 and k["sr_closing"]["day"] == 1
    assert not [w for w in rep["warnings"] if "opening" in w]


def test_invoices_without_sr_and_completed_without_invoice(rep):
    k = K(rep)
    assert k["inv_no_sr"]["day_prev"] == 1 and k["sr_no_invoice"]["day"] == 1


def test_chat_unread_and_tickets_pending_vs_created(rep):
    k = K(rep)
    assert k["ch_unread_msgs"]["now"] == 3 and k["ch_unread_convs"]["now"] == 1 and k["ch_unanswered"]["now"] == 1
    assert k["tk_open"]["now"] == 1 and k["tk_new"]["day"] == 0 and k["tk_overdue"]["now"] == 1


def test_missing_data_marked(rep):
    hc = next(s for s in rep["sections"] if s["key"] == "healthcare")
    assert any("not an active business line" in u for u in hc["unavailable"])
    assert rep["ai"]["status"] == "disabled"


def test_disabled_module():
    s = {**SETTINGS, "modules": {**SETTINGS["modules"], "healthcare": False}}
    r = run(R.generate(T, "morning", "test", now=NOW, settings=s, preview=True))
    assert "healthcare" not in [x["key"] for x in r["sections"]] and "Healthcare services" in r["disabled_modules"]


def test_partial_evening():
    now = datetime(2026, 11, 11, 18, 4, tzinfo=IST)
    r = run(R.generate(T, "evening", "test", now=now, settings=SETTINGS, preview=True))
    assert r["provisional"] and r["periods"]["day"]["end"].startswith("2026-11-11T18:04") and "PROVISIONAL" in r["html"]
    assert K(r)["sr_completed"]["day"] == 2   # 10:00 and 14:30 IST completions are before 18:04


def test_no_sensitive_customer_data(rep):
    assert "90000000" not in rep["html"] and "Cust 1" not in rep["html"] and "90000000" not in render_csv(rep)


def test_pdf_csv_consistency(rep):
    csv = render_csv(rep)
    for key in ("inv_amount", "sr_completed", "collected"):
        line = next(x for x in csv.splitlines() if f",{key}," in x)
        assert str(K(rep)[key]["day"]) in line
    assert render_pdf(rep)[:4] == b"%PDF"


def test_backdated_correction_creates_revision(rep):
    assert run(R.generate(T, "morning", "revision_check", now=NOW, settings=SETTINGS)) is None   # no change → no revision
    run(R.db.invoices.insert_one({"id": "i9", "tenant_id": T, "invoice_no": "INV9", "customer_id": "c3", "date": "2026-11-11",
                                  "created_at": U(2026, 11, 13, 5), "total": 100, "payment_status": "unpaid", "status": "issued", "items": []}))
    r2 = run(R.generate(T, "morning", "revision_check", now=NOW, settings=SETTINGS))
    assert r2 and r2["revision"] == 2 and r2["revised"] and r2["supersedes"] == rep["id"]
    assert {"metric": "inv_amount", "before": 500.0, "after": 600.0} in r2["changes"]
    assert run(R.db.mgmt_reports.find_one({"id": rep["id"]}))["headline"]["inv_amount"] == 500.0   # original untouched


def test_email_failure_retry_then_success(rep, monkeypatch):
    calls = {"n": 0}

    async def flaky(**kw):
        calls["n"] += 1
        if calls["n"] == 1:
            raise EmailError("502: upstream", "502", retry=True)
        return {"id": "msg-1", "attachments_sent": True}
    monkeypatch.setattr(R, "send_email", flaky)
    drain()
    run(R.enqueue(rep, ["ops@example.com"], ":t1"))
    drain()
    d = run(R.db.mgmt_report_deliveries.find_one({"_id": f"{rep['id']}:ops@example.com:t1"}))
    assert d["status"] == "retrying" and d["attempts"] == 1
    run(R.db.mgmt_report_deliveries.update_one({"_id": d["_id"]}, {"$set": {"next_at": R._iso()}}))
    drain()
    d = run(R.db.mgmt_report_deliveries.find_one({"_id": d["_id"]}))
    assert d["status"] == "sent" and d["attempts"] == 2 and d["message_id"] == "msg-1"
    run(R.enqueue(rep, ["ops@example.com"], ":t1"))   # idempotent: same key not re-queued
    assert run(R.db.mgmt_report_deliveries.count_documents({"report_id": rep["id"], "recipient": "ops@example.com"})) == 1


def test_billing_error_not_retried(rep, monkeypatch):
    async def broke(**kw):
        raise EmailError("credits", "insufficient_credits", retry=False)
    monkeypatch.setattr(R, "send_email", broke)
    drain()
    run(R.enqueue(rep, ["fin@example.com"], ":t2"))
    drain()
    assert run(R.db.mgmt_report_deliveries.find_one({"_id": f"{rep['id']}:fin@example.com:t2"}))["status"] == "failed"


def test_duplicate_scheduler_execution(monkeypatch):
    sent = []

    async def ok(**kw):
        sent.append(kw["to"])
        return {"id": "x", "attachments_sent": False}
    drain()
    monkeypatch.setattr(R, "send_email", ok)
    evening = datetime(2026, 11, 11, 18, 2, tzinfo=IST)

    async def both():
        await asyncio.gather(R.run_scheduled(T, "evening", evening), R.run_scheduled(T, "evening", evening))
        await R.run_scheduled(T, "evening", evening)
    run(both())
    drain()
    reps = run(R.db.mgmt_reports.count_documents({"tenant_id": T, "kind": "evening", "trigger": "scheduled"}))
    assert reps == 1 and sent.count("delivered@resend.dev") == 1


API = "http://localhost:8001/api"


def _tok(role):
    from core import create_access_token
    u = run(R.db.users.find_one({"role": role, "tenant_id": "tenant_rescigo_default", "deleted_at": {"$in": [None, ""]},
                                 "status": {"$nin": ["inactive", "disabled", "deleted"]}}, {"_id": 0}, sort=[("id", -1)]))
    if not u:
        pytest.skip(f"no {role} user")
    return {"Authorization": "Bearer " + create_access_token(u["id"], u["email"], u["role"], u["tenant_id"])}


def test_access_controls():
    run(R.db.users.update_one({"id": "mr-test-admin"}, {"$set": {"id": "mr-test-admin", "email": "mr-test-admin@example.com", "name": "MR Admin",
                                                                  "role": "admin", "status": "active", "tenant_id": "tenant_rescigo_default"}}, upsert=True))
    try:
        _access()
    finally:
        run(R.db.users.delete_one({"id": "mr-test-admin"}))


def _access():
    assert requests.get(f"{API}/mgmt-reports", timeout=20).status_code == 401
    assert requests.post(f"{API}/cron/mgmt-reports", json={}, timeout=20).status_code == 401
    adm = _tok("admin")
    assert requests.get(f"{API}/mgmt-reports", headers=adm, timeout=20).status_code == 200
    s = requests.get(f"{API}/mgmt-reports/settings", headers=adm, timeout=20).json()
    body = {k: s[k] for k in ("morning_enabled", "evening_enabled", "morning_time", "evening_time", "recipients", "modules",
                              "ai_enabled", "ai_focus", "attach_pdf", "attach_csv", "base_url")}
    assert requests.put(f"{API}/mgmt-reports/settings", headers=adm, json=body, timeout=20).status_code == 403
    assert requests.post(f"{API}/mgmt-reports/generate", headers=adm, json={"kind": "morning"}, timeout=20).status_code == 403
    sup = _tok("superadmin")
    assert requests.put(f"{API}/mgmt-reports/settings", headers=sup, json={**body, "base_url": "http://evil.example"}, timeout=20).status_code == 422
    assert requests.get(f"{API}/mgmt-reports/definitions", headers=sup, timeout=20).json()["version"]
    mgr = _tok("manager")
    assert requests.get(f"{API}/mgmt-reports", headers=mgr, timeout=20).status_code == 403


def test_cron_ack_and_dedupe():
    h = {"Authorization": "Bearer " + os.environ["WEBHOOK_CRON_SECRET"], "X-Webhook-Id": "mr-test-run-1"}
    run(R.db.mgmt_report_ticks.delete_many({"_id": "mr-test-run-1"}))
    a = requests.post(f"{API}/cron/mgmt-reports", headers=h, json={"event": "schedule.triggered", "data": None}, timeout=10)
    b = requests.post(f"{API}/cron/mgmt-reports", headers=h, json={"event": "schedule.triggered", "data": None}, timeout=10)
    assert a.status_code == 200 and a.json() == {"accepted": True} and b.json().get("duplicate") is True
