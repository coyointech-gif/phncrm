"""Iter 137 — Per-line GST aggregation for package/excess items.

Ensures the invoice engine taxes each line at its own configured GST
rate/treatment (not the tenant default 18%) when the line carries
`line_gst_percent`/`line_gst_inclusive` metadata.
"""
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from finance_routes import _aggregate_gst


def test_package_inclusive_5pct_no_default_leak():
    """Package base @ 5% inclusive should embed exactly ₹4.76 on ₹100.
    Tenant default (18%) must NOT leak into the calculation."""
    items = [
        {"label": "Package: Test (GST incl.)", "amount": 100.0,
         "line_gst_percent": 5.0, "line_gst_inclusive": True},
    ]
    r = _aggregate_gst(items, default_gst_rate=18.0)
    assert r["subtotal"] == 100.0
    # embedded = 100 - 100*100/105 = 4.7619...
    assert abs(r["gst_embedded"] - 4.76) < 0.01
    assert r["gst_added"] == 0.0
    assert r["total"] == 100.0
    assert r["gst_amount"] == round(r["gst_embedded"], 2)


def test_package_excess_uses_item_gst_not_tenant():
    """Excess line @ 12% exclusive should add 12% GST, NOT the tenant default 18%."""
    items = [
        {"label": "Package: X (GST incl.)", "amount": 500.0,
         "line_gst_percent": 5.0, "line_gst_inclusive": True},
        {"label": "Excess: Organic (2 kg × Rs 50/kg)", "amount": 100.0,
         "line_gst_percent": 12.0, "line_gst_inclusive": False,
         "package_excess": True},
    ]
    r = _aggregate_gst(items, default_gst_rate=18.0)
    assert r["subtotal"] == 600.0
    # Package inclusive @5% → embedded 500 - 500*100/105 = 23.81
    # Excess exclusive @12% → added = 12.0
    assert abs(r["gst_embedded"] - 23.81) < 0.01
    assert r["gst_added"] == 12.0
    # Total = subtotal + gst_added (embedded already in subtotal)
    assert r["total"] == 612.0


def test_legacy_lines_use_tenant_default():
    """A line without per-line metadata (e.g. ad-hoc waste, extra charges,
    products) should fall back to the tenant default rate as exclusive."""
    items = [
        {"label": "PET Bottles", "amount": 200.0},  # no gst meta
        {"label": "Extra: Emergency", "amount": 50.0},  # no gst meta
    ]
    r = _aggregate_gst(items, default_gst_rate=18.0)
    assert r["subtotal"] == 250.0
    # 250 × 18% = 45
    assert r["gst_added"] == 45.0
    assert r["gst_embedded"] == 0.0
    assert r["total"] == 295.0


def test_mixed_lines_per_rate():
    """Mix of package-inclusive, item-excess, and legacy line — each
    line's GST computed with ITS OWN rate."""
    items = [
        # Package 380 inclusive @18%
        {"label": "Package: Prime", "amount": 380.0,
         "line_gst_percent": 18.0, "line_gst_inclusive": True},
        # Excess kitchen waste @5% exclusive
        {"label": "Excess: Kitchen (3 kg × Rs 20/kg)", "amount": 60.0,
         "line_gst_percent": 5.0, "line_gst_inclusive": False},
        # Ad-hoc PET (no meta) — falls back to tenant default 18% exclusive
        {"label": "PET Bottles", "amount": 100.0},
    ]
    r = _aggregate_gst(items, default_gst_rate=18.0)
    assert r["subtotal"] == 540.0
    # Package inclusive: 380 - 380*100/118 = 57.9661 → 57.97
    # Excess: 60 * 0.05 = 3.0
    # PET default 18%: 100 * 0.18 = 18.0
    assert abs(r["gst_embedded"] - 57.97) < 0.01
    assert r["gst_added"] == round(3.0 + 18.0, 2)
    # total = 540 + 21 = 561
    assert r["total"] == 561.0


def test_zero_gst_percent_skips_line():
    """A line with explicit gst_percent=0 should NOT be taxed at tenant
    default — 0 is an explicit override."""
    items = [
        {"label": "Package: Free", "amount": 100.0,
         "line_gst_percent": 0.0, "line_gst_inclusive": True},
    ]
    r = _aggregate_gst(items, default_gst_rate=18.0)
    assert r["subtotal"] == 100.0
    assert r["gst_added"] == 0.0
    assert r["gst_embedded"] == 0.0
    assert r["total"] == 100.0


def test_skips_header_and_quota_lines():
    """Section headers, quota summaries, and package-covered zero lines
    should NOT contribute to subtotal or GST."""
    items = [
        {"label": "━ segment", "amount": 0.0, "is_segment_header": True},
        {"label": "Kitchen quota", "amount": 0.0, "package_quota_summary": True},
        {"label": "  ↳ Kitchen (covered)", "amount": 0.0, "package_covered": True},
        {"label": "Package: X", "amount": 100.0,
         "line_gst_percent": 5.0, "line_gst_inclusive": True},
    ]
    r = _aggregate_gst(items, default_gst_rate=18.0)
    assert r["subtotal"] == 100.0


def test_breakdown_records_each_line():
    items = [
        {"label": "Package: A", "amount": 200.0,
         "line_gst_percent": 12.0, "line_gst_inclusive": True},
        {"label": "Excess: B", "amount": 50.0,
         "line_gst_percent": 5.0, "line_gst_inclusive": False},
    ]
    r = _aggregate_gst(items, default_gst_rate=18.0)
    assert len(r["breakdown"]) == 2
    assert r["breakdown"][0]["mode"] == "inclusive"
    assert r["breakdown"][0]["gst_percent"] == 12.0
    assert r["breakdown"][1]["mode"] == "exclusive"
    assert r["breakdown"][1]["gst_percent"] == 5.0
