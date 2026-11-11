"""Iter 284 · Bulk due reminders (WhatsApp queue, email, customer popup) + invoice service-date filter."""
import asyncio
import sys

import pytest
import requests

sys.path.insert(0, "/app/backend")
from dotenv import load_dotenv  # noqa: E402

load_dotenv("/app/backend/.env")
from core import create_access_token, create_customer_token, db  # noqa: E402

API = "http://localhost:8001/api"
T = "tenant_rescigo_default"
loop = asyncio.new_event_loop()
run = loop.run_until_complete
CUS = [{"id": "dr-c1", "tenant_id": T, "name": "DR Test One", "phone": "9000011111", "email": "delivered@resend.dev", "customer_code": "DRT1", "status": "active"},
       {"id": "dr-c2", "tenant_id": T, "name": "DR Test Two", "phone": "", "customer_code": "DRT2", "status": "active"}]
INV = [
    {"id": "dr-i1", "tenant_id": T, "invoice_no": "DR-INV-1", "customer_id": "dr-c1", "customer": {"name": "DR Test One", "phone": "9000011111"},
     "date": "2026-07-01", "service_date": "2026-06-28", "total": 500, "payment_status": "unpaid", "status": "issued", "created_at": "2026-07-01T05:00:00+00:00"},
    {"id": "dr-i2", "tenant_id": T, "invoice_no": "DR-INV-2", "customer_id": "dr-c1", "customer": {"name": "DR Test One"}, "date": "2026-07-02",
     "service_completed_at": "2026-06-29T10:00:00+00:00", "total": 300, "balance_due": 120, "payment_status": "partial", "status": "issued",
     "created_at": "2026-07-02T05:00:00+00:00"},
    {"id": "dr-i3", "tenant_id": T, "invoice_no": "DR-INV-3", "customer_id": "dr-c2", "customer": {"name": "DR Test Two"}, "date": "2026-07-03",
     "total": 200, "payment_status": "unpaid", "status": "issued", "created_at": "2026-07-03T05:00:00+00:00"},
    {"id": "dr-i4", "tenant_id": T, "invoice_no": "DR-INV-4", "customer_id": "dr-c2", "date": "2026-07-03", "total": 90, "payment_status": "paid",
     "status": "issued", "created_at": "2026-07-03T05:00:00+00:00"},
]


async def _clean():
    await db.customers.delete_many({"id": {"$in": [c["id"] for c in CUS]}})
    await db.invoices.delete_many({"id": {"$in": [i["id"] for i in INV]}})
    await db.customer_popups.delete_many({"customer_id": {"$in": [c["id"] for c in CUS]}})


@pytest.fixture(scope="module")
def H():
    run(_clean())
    run(db.customers.insert_many([dict(c) for c in CUS]))
    run(db.invoices.insert_many([dict(i) for i in INV]))
    u = run(db.users.find_one({"email": "hello.reactdm@gmail.com"}, {"_id": 0}))
    yield {"Authorization": "Bearer " + create_access_token(u["id"], u["email"], u["role"], u["tenant_id"])}
    run(_clean())


def test_bulk_reminders_all_channels(H):
    r = requests.post(f"{API}/finance/invoices/due-reminders", headers=H, timeout=120,
                      json={"invoice_ids": ["dr-i1", "dr-i2", "dr-i3", "dr-i4"], "channels": ["whatsapp", "email", "popup"], "note": "Thanks"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["customers"] == 2 and d["invoices"] == 3 and d["skipped"] == [{"invoice_no": "DR-INV-4", "reason": "paid"}]
    one = next(x for x in d["results"] if x["customer_id"] == "dr-c1")
    two = next(x for x in d["results"] if x["customer_id"] == "dr-c2")
    assert one["due"] == 620 and sorted(one["invoices"]) == ["DR-INV-1", "DR-INV-2"]   # partial uses balance_due
    assert one["whatsapp_url"].startswith("https://wa.me/919000011111?text=") and "DR-INV-2" in requests.utils.unquote(one["whatsapp_url"])
    assert one["channels"] == {"whatsapp": "ready", "email": "sent", "popup": "queued"}
    assert two["channels"]["whatsapp"] == "no phone" and two["channels"]["email"] == "no email" and two["channels"]["popup"] == "queued"
    inv = run(db.invoices.find_one({"id": "dr-i1"}))
    assert inv["due_reminder_count"] == 1 and inv["due_reminders"][-1]["channels"] == ["whatsapp", "email", "popup"]


def test_customer_popup_flow(H):
    requests.post(f"{API}/finance/invoices/due-reminders", headers=H, timeout=60, json={"invoice_ids": ["dr-i1"], "channels": ["popup"]})
    C = {"Authorization": "Bearer " + create_customer_token("dr-c1", "9000011111", T)}
    p = requests.get(f"{API}/me/popups", headers=C, timeout=20).json()["popups"]
    assert len(p) == 1 and p[0]["amount"] == 500 and p[0]["invoices"][0]["ebill_url"].startswith("http")   # older popup superseded
    assert requests.post(f"{API}/me/popups/{p[0]['id']}/dismiss", headers=C, json={"action": "pay"}, timeout=20).status_code == 200
    assert requests.get(f"{API}/me/popups", headers=C, timeout=20).json()["popups"] == []
    C2 = {"Authorization": "Bearer " + create_customer_token("dr-c2", "", T)}
    assert requests.post(f"{API}/me/popups/{p[0]['id']}/dismiss", headers=C2, json={}, timeout=20).status_code == 404
    requests.post(f"{API}/finance/invoices/due-reminders", headers=H, timeout=60, json={"invoice_ids": ["dr-i1", "dr-i2"], "channels": ["popup"]})
    run(db.invoices.update_one({"id": "dr-i1"}, {"$set": {"payment_status": "paid"}}))
    p = requests.get(f"{API}/me/popups", headers=C, timeout=20).json()["popups"]
    assert len(p) == 1 and p[0]["amount"] == 120 and [i["invoice_no"] for i in p[0]["invoices"]] == ["DR-INV-2"]
    run(db.invoices.update_one({"id": "dr-i2"}, {"$set": {"payment_status": "paid"}}))
    assert requests.get(f"{API}/me/popups", headers=C, timeout=20).json()["popups"] == []
    run(db.invoices.update_many({"id": {"$in": ["dr-i1", "dr-i2"]}}, {"$set": {"payment_status": "unpaid"}}))


def test_reminder_access_and_validation(H):
    d = requests.post(f"{API}/finance/invoices/due-reminders", headers=H, json={"invoice_ids": ["nope-1"], "channels": ["popup"]}, timeout=20).json()
    assert d["skipped"] == [{"invoice_no": "nope-1", "reason": "not found"}] and d["customers"] == 0
    assert requests.post(f"{API}/finance/invoices/due-reminders", json={"invoice_ids": ["x"], "channels": ["email"]}, timeout=20).status_code == 401
    assert requests.post(f"{API}/finance/invoices/due-reminders", headers=H, json={"invoice_ids": [], "channels": ["email"]}, timeout=20).status_code == 422
    assert requests.post(f"{API}/finance/invoices/due-reminders", headers=H, json={"invoice_ids": ["dr-i1"], "channels": ["sms"]}, timeout=20).status_code == 422


def test_service_date_filter(H):
    g = lambda q: {i["invoice_no"] for i in requests.get(f"{API}/finance/invoices?{q}&search=DR-INV", headers=H, timeout=30).json()}  # noqa: E731
    assert g("service_from=2026-06-28&service_to=2026-06-28") == {"DR-INV-1"}
    assert g("service_from=2026-06-29&service_to=2026-06-29") == {"DR-INV-2"}          # falls back to service_completed_at
    assert g("service_from=2026-06-28&service_to=2026-06-30&date_from=2026-07-02") == {"DR-INV-2"}
    s = requests.get(f"{API}/finance/invoices/summary?service_from=2026-06-28&service_to=2026-06-30&search=DR-INV", headers=H, timeout=30).json()
    assert s["total"] == 2
    assert requests.get(f"{API}/finance/invoices/export.csv?service_from=2026-06-28&search=DR-INV", headers=H, timeout=30).text.count("DR-INV") == 2
