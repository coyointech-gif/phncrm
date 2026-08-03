"""Iter 138 — Ticket auto-ack date/time tokens + typing helpers."""
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def test_ticket_time_tokens_ddmmyyyy():
    """Auto-ack must stamp `Ref: TCK-nnn · dd/mm/yyyy hh:mm` on every
    ticket so customers can quote it back."""
    from crm_ai_service import _ticket_time_tokens
    ticket = {
        "ticket_no": "TCK-000123",
        "created_at": "2026-02-03T14:22:00+00:00",  # 19:52 IST
    }
    out = _ticket_time_tokens(ticket)
    assert out["ticket_no_bare"] == "TCK-000123"
    assert out["ticket_date_ddmmyyyy"] == "03/02/2026"
    # 14:22 UTC → 19:52 IST
    assert out["ticket_time_hhmm"] == "19:52"


def test_ticket_time_tokens_missing_created_at():
    """Should not crash when created_at is missing — just return blanks."""
    from crm_ai_service import _ticket_time_tokens
    out = _ticket_time_tokens({"ticket_no": "TCK-X"})
    assert out["ticket_no_bare"] == "TCK-X"
    assert out["ticket_date_ddmmyyyy"] == ""
    assert out["ticket_time_hhmm"] == ""


def test_fallback_ack_has_ref_line():
    """Regression guard so the ref line stays part of the hardcoded
    template even if someone refactors."""
    from crm_ai_service import FALLBACK_ACK
    assert "{ticket_no_bare}" in FALLBACK_ACK
    assert "{ticket_date_ddmmyyyy}" in FALLBACK_ACK
    assert "{ticket_time_hhmm}" in FALLBACK_ACK


def test_typing_active_expires():
    """`_typing_active` must return False for stale timestamps."""
    from chat_routes import _typing_active, _typing_until_now
    # Freshly minted → still active
    assert _typing_active(_typing_until_now(6)) is True
    # 10-minute-old timestamp → expired
    from datetime import datetime, timezone, timedelta
    old = (datetime.now(timezone.utc) - timedelta(minutes=10)) \
              .isoformat().replace("+00:00", "Z")
    assert _typing_active(old) is False
    assert _typing_active(None) is False
    assert _typing_active("") is False
