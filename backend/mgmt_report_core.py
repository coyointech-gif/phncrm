"""Management reports · periods, KPI helpers, metric definitions, module registry."""
from __future__ import annotations

from datetime import datetime, time, timedelta
from typing import Callable, Optional

from payment_summary import IST

DEFINITIONS_VERSION = "2026.06-r1"
REGISTRY: list = []  # [(key, title, fn)] — append via @module to add a new section


def module(key: str, title: str):
    def wrap(fn: Callable):
        REGISTRY.append((key, title, fn))
        return fn
    return wrap


class Period:
    """[start, end) in IST. `lo`/`hi` = inclusive IST day strings for date-only fields."""

    def __init__(self, key: str, start: datetime, end: datetime):
        self.key, self.start, self.end = key, start, end
        self.lo = start.date().isoformat()
        self.hi = (end - timedelta(microseconds=1)).date().isoformat()

    def has_ts(self, v) -> bool:
        t = ts(v)
        return t is not None and self.start <= t < self.end

    def has_day(self, d: Optional[str]) -> bool:
        return bool(d) and self.lo <= d[:10] <= self.hi

    def as_dict(self):
        return {"key": self.key, "start": self.start.isoformat(), "end": self.end.isoformat(), "lo": self.lo, "hi": self.hi}


def ts(v) -> Optional[datetime]:
    if not v:
        return None
    try:
        t = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=IST)


def ist_day(v) -> Optional[str]:
    t = ts(v)
    return t.astimezone(IST).date().isoformat() if t else None


def _midnight(d) -> datetime:
    return datetime.combine(d, time(0), tzinfo=IST)


def _prev_month_span(start: datetime, end: datetime):
    pm_end_day = start.date() - timedelta(days=1)
    pm_start = _midnight(pm_end_day.replace(day=1))
    return pm_start, min(pm_start + (end - start), _midnight(start.date()))


def build_periods(kind: str, now: datetime) -> dict:
    """Morning → yesterday (00:00–24:00); evening → today 00:00 → snapshot. Week starts Monday IST."""
    now = now.astimezone(IST)
    today = now.date()
    if kind == "morning":
        day_start, end = _midnight(today - timedelta(days=1)), _midnight(today)
    else:
        day_start, end = _midnight(today), now
    week_start = _midnight(day_start.date() - timedelta(days=day_start.weekday()))
    month_start = _midnight(day_start.date().replace(day=1))
    pm_s, pm_e = _prev_month_span(month_start, end)
    d1 = timedelta(days=1)
    return {
        "day": Period("day", day_start, end), "day_prev": Period("day_prev", day_start - d1, end - d1),
        "week": Period("week", week_start, end), "week_prev": Period("week_prev", week_start - 7 * d1, end - 7 * d1),
        "mtd": Period("mtd", month_start, end), "mtd_prev": Period("mtd_prev", pm_s, pm_e),
    }


CUR = ("day", "week", "mtd")


def kpi(key: str, label: str, unit: str, fn: Callable, P: dict, better: str = "up") -> dict:
    """fn(period) → number, evaluated for current + comparison periods."""
    out = {"key": key, "label": label, "unit": unit, "better": better}
    for k, p in P.items():
        v = fn(p)
        out[k] = round(v, 2) if isinstance(v, float) else v
    return out


def snap(key: str, label: str, unit: str, value, better: str = "down") -> dict:
    """Point-in-time figure (as of the snapshot), no period comparison."""
    return {"key": key, "label": label, "unit": unit, "now": round(value, 2) if isinstance(value, float) else value,
            "better": better}


def section(key, title, kpis=None, tables=None, notes=None, unavailable=None, warnings=None, alerts=None):
    return {"key": key, "title": title, "kpis": kpis or [], "tables": tables or [], "notes": notes or [],
            "unavailable": unavailable or [], "warnings": warnings or [], "alerts": alerts or []}


def table(title: str, columns: list, rows: list, limit: int = 15) -> dict:
    return {"title": title, "columns": columns, "rows": rows[:limit], "total_rows": len(rows)}


DEFINITIONS = {
    "periods": "Inclusive start, exclusive end, Asia/Kolkata. Morning = yesterday 00:00–24:00; evening = today 00:00 → "
               "snapshot (provisional). Week starts Monday. MTD = 1st of month → period end. Comparisons: previous day "
               "(same span), previous week (same span), previous month (same number of days).",
    "invoice_revenue": "Invoice Analytics definition: non-draft invoices by invoice date (fallback: creation time in IST), "
                       "invoice total. Each invoice counted once regardless of lines.",
    "payments_collected": "Invoice Analytics definition: paid invoice balances by paid date + prepaid SR / health "
                          "payments by paid date. Refunds shown separately. Not the same as invoice revenue.",
    "outstanding": "Sum of balance due on all unpaid non-draft invoices + unpaid health bookings, as of snapshot.",
    "sr_created": "SRs whose creation timestamp falls in the period (all, including later cancelled/deleted).",
    "sr_completed": "SRs with status COMPLETED whose completion timestamp falls in the period.",
    "sr_pending": "Opening/closing pending = SRs created before the boundary and not completed/cancelled/deleted before it.",
    "waste_weight": "Operational weight = QR chain-of-custody weighing records + staff attendance kg. Billed kg comes from "
                    "invoice lines (Waste Reports definition) and is reported separately.",
    "waste_revenue": "Waste Reports definition: per-kg waste lines only. Package fees and invoice totals are separate.",
    "tickets_open": "Current open tickets (snapshot) vs tickets created in the period — reported separately.",
    "chats_unanswered": "Open conversations whose latest message is from the customer.",
    "missed_pickup": "SR scheduled for a past day in the period and not completed by the snapshot.",
}
