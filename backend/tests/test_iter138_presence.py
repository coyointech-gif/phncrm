"""Iter 138 — Customer presence helpers."""
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def test_pretty_page_exact_match():
    from chat_routes import _pretty_page
    assert _pretty_page("/me/invoices") == "Invoices"
    assert _pretty_page("/me") == "Home"


def test_pretty_page_longest_prefix():
    """Nested routes like /me/requests/xyz should still resolve to the
    parent label ('Requests') rather than fall back to the raw path."""
    from chat_routes import _pretty_page
    assert _pretty_page("/me/requests/req-123") == "Requests"
    assert _pretty_page("/me/orders/detail/42") == "Orders"


def test_pretty_page_unknown_returns_path():
    from chat_routes import _pretty_page
    assert _pretty_page("/random") == "/random"
    assert _pretty_page("") == ""


def test_presence_active_ttl():
    from chat_routes import _presence_active, _presence_active_until_now
    assert _presence_active(_presence_active_until_now(45)) is True
    from datetime import datetime, timezone, timedelta
    stale = (datetime.now(timezone.utc) - timedelta(minutes=2)) \
                .isoformat().replace("+00:00", "Z")
    assert _presence_active(stale) is False
    assert _presence_active(None) is False
