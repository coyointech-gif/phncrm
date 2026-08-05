"""Iteration 139 finance invoice reporting/export and CRM Chat AI API tests."""
from __future__ import annotations

import csv
import io
import os
import re
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest
import requests
from pypdf import PdfReader
from pymongo import MongoClient

BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE_URL}/api"


def _admin_credentials() -> tuple[str, str]:
    """Read the required admin credentials without hard-coding secrets."""
    content = Path("/app/memory/test_credentials.md").read_text(encoding="utf-8")
    section = content.split("### Admin", 1)[1].split("###", 1)[0]
    email = re.search(r"Email:\s*`([^`]+)`", section)
    password = re.search(r"Password:\s*`([^`]+)`", section)
    if not email or not password:
        pytest.fail("Admin credentials missing from /app/memory/test_credentials.md")
    return email.group(1), password.group(1)


@pytest.fixture(scope="module")
def mongo_db():
    client = MongoClient(os.environ["MONGO_URL"])
    yield client[os.environ["DB_NAME"]]
    client.close()


@pytest.fixture(scope="module")
def admin_login(mongo_db):
    """Complete real password + email OTP login and return the access token."""
    email, password = _admin_credentials()
    started = datetime.now(timezone.utc).isoformat()
    ip = f"10.139.1.{int(time.time()) % 180 + 20}"
    login = requests.post(
        f"{API}/auth/login",
        json={"email": email, "password": password},
        headers={"X-Forwarded-For": ip},
        timeout=30,
    )
    assert login.status_code == 200, login.text
    challenge = login.json()
    assert challenge["requires_otp"] is True
    assert isinstance(challenge["challenge_id"], str) and challenge["challenge_id"]

    email_row = mongo_db.emails.find_one(
        {"template_kind": "login_otp", "to": email, "created_at": {"$gte": started}},
        sort=[("created_at", -1)],
    )
    assert email_row, "OTP email audit row not persisted"
    match = re.search(r"(\d{4})\s+(\d{4})", email_row.get("subject", ""))
    assert match, email_row.get("subject")
    verify = requests.post(
        f"{API}/auth/login/verify-otp",
        json={"challenge_id": challenge["challenge_id"], "otp": "".join(match.groups())},
        timeout=30,
    )
    assert verify.status_code == 200, verify.text
    data = verify.json()
    assert data["user"]["email"] == email
    assert data["user"]["role"] == "admin"
    assert isinstance(data["access_token"], str) and data["access_token"]
    assert "httponly" in verify.headers.get("set-cookie", "").lower()
    return data


@pytest.fixture(scope="module")
def session(admin_login):
    client = requests.Session()
    client.headers.update({
        "Authorization": f"Bearer {admin_login['access_token']}",
        "Content-Type": "application/json",
    })
    yield client
    client.close()


@pytest.fixture(scope="module")
def seeded_data(mongo_db, admin_login):
    """Seed isolated invoices, customer geography and one chat conversation."""
    run = uuid.uuid4().hex[:10]
    prefix = f"TEST_ITER139_{run}"
    tid = admin_login["user"]["tenant_id"]
    user_id = admin_login["user"]["id"]
    now = datetime.now(timezone.utc).isoformat()

    district_1 = f"{prefix}_district_1"
    district_2 = f"{prefix}_district_2"
    lsgd_1 = f"{prefix}_lsgd_1"
    lsgd_2 = f"{prefix}_lsgd_2"
    ward_1 = f"{prefix}_ward_1"
    ward_2 = f"{prefix}_ward_2"
    customer_1 = f"{prefix}_customer_1"
    customer_2 = f"{prefix}_customer_2"
    invoice_ids = [f"{prefix}_invoice_{i}" for i in range(1, 4)]
    conversation_id = f"{prefix}_conversation"
    message_id = f"{prefix}_message"

    mongo_db.locations.insert_many([
        {"id": district_1, "tenant_id": tid, "type": "district", "name": f"{prefix} District One"},
        {"id": district_2, "tenant_id": tid, "type": "district", "name": f"{prefix} District Two"},
        {"id": lsgd_1, "tenant_id": tid, "type": "lsgd", "name": f"{prefix} LSGD One", "parent_id": district_1},
        {"id": lsgd_2, "tenant_id": tid, "type": "lsgd", "name": f"{prefix} LSGD Two", "parent_id": district_2},
        {"id": ward_1, "tenant_id": tid, "type": "ward", "name": f"{prefix} Ward One", "ward_no": "139", "parent_id": lsgd_1},
        {"id": ward_2, "tenant_id": tid, "type": "ward", "name": f"{prefix} Ward Two", "ward_no": "140", "parent_id": lsgd_2},
    ])
    mongo_db.customers.insert_many([
        {
            "id": customer_1, "tenant_id": tid, "name": f"{prefix} Alice",
            "phone": f"91{run[:8]}", "district_id": district_1,
            "lsgd_id": lsgd_1, "ward_id": ward_1, "status": "approved",
        },
        {
            "id": customer_2, "tenant_id": tid, "name": f"{prefix} Bob",
            "phone": f"92{run[:8]}", "district_id": district_2,
            "lsgd_id": lsgd_2, "ward_id": ward_2, "status": "approved",
        },
    ])
    invoice_specs = [
        (invoice_ids[0], f"{prefix}-INV-001", customer_1, f"{prefix} Alice", f"91{run[:8]}", "2026-07-01", "paid", 100.0),
        (invoice_ids[1], f"{prefix}-INV-002", customer_1, f"{prefix} Alice", f"91{run[:8]}", "2026-07-15", "unpaid", 250.0),
        (invoice_ids[2], f"{prefix}-INV-003", customer_2, f"{prefix} Bob", f"92{run[:8]}", "2026-07-20", "unpaid", 75.0),
    ]
    invoices = []
    for index, (iid, number, cid, name, phone, date, status, total) in enumerate(invoice_specs):
        invoices.append({
            "id": iid, "tenant_id": tid, "invoice_no": number,
            "customer_id": cid, "customer": {"id": cid, "name": name, "phone": phone},
            "date": date, "service_date": date, "due_date": date,
            "items": [{"label": f"{prefix} Service {index + 1}", "qty": 1,
                       "rate": total, "amount": total}],
            "subtotal": total, "gst_rate": 0.0, "gst_amount": 0.0,
            "total": total, "payment_status": status, "status": "issued",
            "payment_method": "upi" if status == "paid" else "",
            "created_by": user_id, "created_at": now,
        })
    mongo_db.invoices.insert_many(invoices)
    mongo_db.chat_conversations.insert_one({
        "id": conversation_id, "tenant_id": tid, "customer_id": customer_1,
        "customer_name": f"{prefix} Alice", "customer_phone": f"91{run[:8]}",
        "status": "human", "auto_ai_enabled": False,
        "last_message_at": now, "last_message_preview": "Please explain my invoice",
        "unread_count_customer": 0, "unread_count_staff": 1,
        "created_at": now,
    })
    mongo_db.chat_messages.insert_one({
        "id": message_id, "tenant_id": tid, "conversation_id": conversation_id,
        "sender": "customer", "sender_id": customer_1,
        "sender_name": f"{prefix} Alice", "text": "Please explain my latest invoice.",
        "kind": "text", "created_at": now,
    })

    yield {
        "prefix": prefix, "tenant_id": tid, "user_id": user_id,
        "district_1": district_1, "district_2": district_2,
        "lsgd_1": lsgd_1, "lsgd_2": lsgd_2,
        "ward_1": ward_1, "ward_2": ward_2,
        "customer_1": customer_1, "customer_2": customer_2,
        "invoice_ids": invoice_ids, "conversation_id": conversation_id,
    }

    mongo_db.audit_logs.delete_many({"tenant_id": tid, "target": conversation_id})
    mongo_db.chat_messages.delete_many({"tenant_id": tid, "conversation_id": conversation_id})
    mongo_db.chat_conversations.delete_one({"id": conversation_id, "tenant_id": tid})
    mongo_db.invoices.delete_many({"id": {"$in": invoice_ids}, "tenant_id": tid})
    mongo_db.customers.delete_many({"id": {"$in": [customer_1, customer_2]}, "tenant_id": tid})
    mongo_db.locations.delete_many({
        "id": {"$in": [district_1, district_2, lsgd_1, lsgd_2, ward_1, ward_2]},
        "tenant_id": tid,
    })


def _pdf_text(content: bytes) -> str:
    reader = PdfReader(io.BytesIO(content))
    return "\n".join(page.extract_text() or "" for page in reader.pages)


class TestInvoiceListAndSummary:
    """Finance invoice list backward compatibility and filter aggregation."""

    def test_auth_is_required(self, seeded_data):
        for path in ("/finance/invoices", "/finance/invoices/summary", "/finance/invoices/export.csv"):
            response = requests.get(f"{API}{path}", timeout=20)
            assert response.status_code in (401, 403), (path, response.text)

    def test_unfiltered_list_and_summary_remain_consistent(self, session, seeded_data):
        listed = session.get(f"{API}/finance/invoices", timeout=30)
        summary = session.get(f"{API}/finance/invoices/summary", timeout=30)
        assert listed.status_code == 200, listed.text
        assert summary.status_code == 200, summary.text
        rows = listed.json()
        data = summary.json()
        assert isinstance(rows, list)
        assert set(seeded_data["invoice_ids"]).issubset({row["id"] for row in rows})
        assert data["total"] == len(rows)
        assert data["paid_count"] == sum(row.get("payment_status") == "paid" for row in rows)
        assert data["unpaid_count"] == sum(row.get("payment_status") == "unpaid" for row in rows)
        assert data["paid_amount"] == round(sum(float(row.get("total") or 0) for row in rows if row.get("payment_status") == "paid"), 2)
        assert data["unpaid_amount"] == round(sum(float(row.get("total") or 0) for row in rows if row.get("payment_status") == "unpaid"), 2)
        assert data["grand_amount"] == round(sum(float(row.get("total") or 0) for row in rows), 2)

    @pytest.mark.parametrize(
        "params, expected_count, expected_paid, expected_unpaid, expected_paid_amt, expected_unpaid_amt",
        [
            ({"date_from": "2026-07-10", "date_to": "2026-07-16"}, 1, 0, 1, 0.0, 250.0),
            ({"payment_status": "paid"}, 1, 1, 0, 100.0, 0.0),
            ({"search_kind": "alice"}, 2, 1, 1, 100.0, 250.0),
            ({"search_kind": "invoice"}, 3, 1, 2, 100.0, 325.0),
        ],
    )
    def test_summary_date_status_and_search_filters(
        self, session, seeded_data, params, expected_count, expected_paid,
        expected_unpaid, expected_paid_amt, expected_unpaid_amt,
    ):
        query = {key: value for key, value in params.items() if key != "search_kind"}
        kind = params.get("search_kind")
        if kind == "alice":
            query["search"] = f"{seeded_data['prefix']} Alice"
        else:
            query["search"] = seeded_data["prefix"]
        response = session.get(f"{API}/finance/invoices/summary", params=query, timeout=30)
        assert response.status_code == 200, response.text
        data = response.json()
        assert data["total"] == expected_count
        assert data["paid_count"] == expected_paid
        assert data["unpaid_count"] == expected_unpaid
        assert data["paid_amount"] == expected_paid_amt
        assert data["unpaid_amount"] == expected_unpaid_amt
        assert data["grand_amount"] == expected_paid_amt + expected_unpaid_amt

    @pytest.mark.parametrize(
        "field, seed_key, expected_ids",
        [
            ("district_id", "district_1", [0, 1]),
            ("lsgd_id", "lsgd_1", [0, 1]),
            ("ward_id", "ward_1", [0, 1]),
            ("district_id", "district_2", [2]),
            ("lsgd_id", "lsgd_2", [2]),
            ("ward_id", "ward_2", [2]),
        ],
    )
    def test_geo_filters_match_list_and_summary(self, session, seeded_data, field, seed_key, expected_ids):
        query = {field: seeded_data[seed_key]}
        listed = session.get(f"{API}/finance/invoices", params=query, timeout=30)
        summary = session.get(f"{API}/finance/invoices/summary", params=query, timeout=30)
        assert listed.status_code == 200, listed.text
        assert summary.status_code == 200, summary.text
        expected = {seeded_data["invoice_ids"][i] for i in expected_ids}
        assert {row["id"] for row in listed.json()} == expected
        assert summary.json()["total"] == len(expected)
        assert summary.json()["grand_amount"] == sum([100.0, 250.0, 75.0][i] for i in expected_ids)


class TestInvoiceExports:
    """CSV, list PDF and consolidated grouped PDF contracts."""

    def test_csv_header_and_filtered_rows(self, session, seeded_data):
        response = session.get(
            f"{API}/finance/invoices/export.csv",
            params={"search": seeded_data["prefix"], "payment_status": "paid"},
            timeout=30,
        )
        assert response.status_code == 200, response.text
        assert response.headers["content-type"].startswith("text/csv")
        rows = list(csv.reader(io.StringIO(response.content.decode("utf-8-sig"))))
        assert rows[0] == [
            "Invoice No", "Date", "Customer", "Phone", "Items", "Subtotal",
            "GST", "Total", "Status", "Payment Method",
        ]
        assert len(rows) == 2
        assert rows[1][0] == f"{seeded_data['prefix']}-INV-001"
        assert rows[1][7:10] == ["100.00", "paid", "upi"]

    def test_list_pdf_has_summary_and_filtered_invoice_list(self, session, seeded_data):
        response = session.get(
            f"{API}/finance/invoices/export.pdf",
            params={"search": seeded_data["prefix"]},
            timeout=60,
        )
        assert response.status_code == 200, response.text
        assert response.headers["content-type"].startswith("application/pdf")
        assert response.content.startswith(b"%PDF-")
        text = _pdf_text(response.content)
        assert "TOTAL BILLS" in text
        assert "PAID" in text and "UNPAID" in text
        for suffix in ("INV-001", "INV-002", "INV-003"):
            assert suffix in text

    @pytest.mark.parametrize("group_by", ["customer", "lsgd", "ward"])
    def test_consolidated_pdf_groupings(self, session, seeded_data, group_by):
        response = session.get(
            f"{API}/finance/invoices/consolidated.pdf",
            params={"search": seeded_data["prefix"], "group_by": group_by},
            timeout=60,
        )
        assert response.status_code == 200, response.text
        assert response.headers["content-type"].startswith("application/pdf")
        assert response.content.startswith(b"%PDF-")
        text = _pdf_text(response.content)
        assert "Consolidated bill" in text
        assert "Service Date" in text
        assert "Amount payable" in text
        assert "INV-001" in text and "INV-003" in text
        assert "GST" not in text

    def test_consolidated_rejects_invalid_group_and_empty_scope(self, session, seeded_data):
        invalid = session.get(
            f"{API}/finance/invoices/consolidated.pdf",
            params={"search": seeded_data["prefix"], "group_by": "district"},
            timeout=30,
        )
        assert invalid.status_code == 400, invalid.text
        assert "group_by" in invalid.json()["detail"]
        empty = session.get(
            f"{API}/finance/invoices/consolidated.pdf",
            params={"search": f"{seeded_data['prefix']}_NO_MATCH", "group_by": "customer"},
            timeout=30,
        )
        assert empty.status_code == 404, empty.text
        assert "No invoices" in empty.json()["detail"]




@pytest.mark.parametrize("group_by", ["lsgd", "ward"])
def test_location_grouped_pdf_keeps_customer_identity(session, seeded_data, group_by):
    """Location grouping must still identify each customer's invoice-styled block."""
    response = session.get(
        f"{API}/finance/invoices/consolidated.pdf",
        params={"search": seeded_data["prefix"], "group_by": group_by},
        timeout=60,
    )
    assert response.status_code == 200, response.text
    text = _pdf_text(response.content)
    # The location-grouped layout intentionally truncates long names to its
    # fixed Customer column width; assert the header and rendered identities.
    assert "Customer" in text
    assert (f"{seeded_data['prefix']} Alice")[:26] in text
    assert (f"{seeded_data['prefix']} Bob")[:26] in text



def test_off_hours_timezone_offset_zero_is_respected(monkeypatch):
    """A configured UTC offset of 0 must not silently fall back to IST (+330)."""
    sys.path.insert(0, "/app/backend")
    import chat_ai_service

    real_datetime = datetime

    class FixedDateTime(real_datetime):
        @classmethod
        def now(cls, tz=None):
            return real_datetime(2026, 7, 1, 12, 0, tzinfo=timezone.utc)

    monkeypatch.setattr(chat_ai_service, "datetime", FixedDateTime)
    cfg = {
        "auto_ai_off_hours_enabled": True,
        "auto_ai_off_hours_start": "11:00",
        "auto_ai_off_hours_end": "13:00",
        "auto_ai_off_hours_tz_offset_min": 0,
    }
    assert chat_ai_service.is_within_off_hours_window(cfg) is True

class TestChatAi:
    """Chat AI suggestion, per-conversation toggle, settings and audit logs."""

    def test_ai_suggest_requires_auth_and_conversation(self, session, seeded_data):
        unauth = requests.post(
            f"{API}/chat/conversations/{seeded_data['conversation_id']}/ai-suggest",
            json={}, timeout=20,
        )
        assert unauth.status_code in (401, 403), unauth.text
        missing = session.post(
            f"{API}/chat/conversations/{seeded_data['prefix']}_missing/ai-suggest",
            json={}, timeout=20,
        )
        assert missing.status_code == 404, missing.text

    def test_ai_suggest_contract_and_success_audit(self, session, mongo_db, seeded_data):
        response = session.post(
            f"{API}/chat/conversations/{seeded_data['conversation_id']}/ai-suggest",
            json={"hint": "Mention that the billing team can review details."},
            timeout=120,
        )
        assert response.status_code in (200, 503), response.text
        if response.status_code == 503:
            assert "AI service unavailable" in response.json()["detail"]
            return
        data = response.json()
        assert set(data) == {"reply"}
        assert isinstance(data["reply"], str) and data["reply"].strip()
        audit = mongo_db.audit_logs.find_one({
            "tenant_id": seeded_data["tenant_id"],
            "target": seeded_data["conversation_id"],
            "action": "chat.ai_suggest",
        })
        assert audit
        assert audit["user_id"] == seeded_data["user_id"]
        assert audit["meta"]["len"] == len(data["reply"])

    def test_auto_ai_toggle_persists_and_audits(self, session, mongo_db, seeded_data):
        cid = seeded_data["conversation_id"]
        enabled = session.put(
            f"{API}/chat/conversations/{cid}/auto-ai", json={"enabled": True}, timeout=30,
        )
        assert enabled.status_code == 200, enabled.text
        assert enabled.json() == {"enabled": True}
        stored = mongo_db.chat_conversations.find_one({"id": cid}, {"_id": 0})
        assert stored["auto_ai_enabled"] is True
        assert stored["auto_ai_updated_by"] == seeded_data["user_id"]
        listed = session.get(f"{API}/chat/conversations", timeout=30)
        assert listed.status_code == 200, listed.text
        row = next(item for item in listed.json() if item["id"] == cid)
        assert row["auto_ai_enabled"] is True
        audit = mongo_db.audit_logs.find_one({
            "tenant_id": seeded_data["tenant_id"], "target": cid,
            "action": "chat.auto_ai.toggle", "meta.enabled": True,
        })
        assert audit and audit["user_id"] == seeded_data["user_id"]

        disabled = session.put(
            f"{API}/chat/conversations/{cid}/auto-ai", json={"enabled": False}, timeout=30,
        )
        assert disabled.status_code == 200, disabled.text
        assert disabled.json() == {"enabled": False}
        assert mongo_db.chat_conversations.find_one({"id": cid})["auto_ai_enabled"] is False

    def test_chat_bot_ai_settings_save_reload_and_restore(self, session):
        original_response = session.get(f"{API}/chat-bot/settings", timeout=30)
        assert original_response.status_code == 200, original_response.text
        original = original_response.json()
        fields = [
            "auto_ai_off_hours_enabled", "auto_ai_off_hours_start",
            "auto_ai_off_hours_end", "auto_ai_off_hours_tz_offset_min",
            "auto_ai_show_as_ai",
        ]
        assert all(field in original for field in fields)
        test_values = {
            "auto_ai_off_hours_enabled": True,
            "auto_ai_off_hours_start": "19:15",
            "auto_ai_off_hours_end": "08:45",
            "auto_ai_off_hours_tz_offset_min": 345,
            "auto_ai_show_as_ai": True,
        }
        try:
            saved = session.put(f"{API}/chat-bot/settings", json=test_values, timeout=30)
            assert saved.status_code == 200, saved.text
            assert {field: saved.json()[field] for field in fields} == test_values
            reloaded = session.get(f"{API}/chat-bot/settings", timeout=30)
            assert reloaded.status_code == 200, reloaded.text
            assert {field: reloaded.json()[field] for field in fields} == test_values
        finally:
            restore = {field: original[field] for field in fields}
            restored = session.put(f"{API}/chat-bot/settings", json=restore, timeout=30)
            assert restored.status_code == 200, restored.text
