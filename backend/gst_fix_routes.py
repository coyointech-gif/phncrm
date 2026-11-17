"""Field-staff GST correction: recalc pending drafts + read-only check of issued/paid bills."""
from __future__ import annotations

from fastapi import APIRouter, Depends

from core import ROLE_ADMIN, ROLE_SUPERADMIN, audit, db, now_iso, require_roles
from finance_routes import _aggregate_gst, _get_settings

router = APIRouter(tags=["gst-fix"])
_admin = require_roles(ROLE_SUPERADMIN, ROLE_ADMIN)
FIELD_SOURCES = ["staff_field", "pos_field"]
_DRAFT = {"$or": [{"status": "draft"}, {"payment_status": "draft"}]}
_PROJ = {"_id": 0, "id": 1, "invoice_no": 1, "customer": 1, "items": 1, "subtotal": 1, "gst_amount": 1,
         "total": 1, "discount": 1, "payment_status": 1, "status": 1, "date": 1, "field_staff_name": 1,
         "prepaid_sr_id": 1, "amount_paid": 1, "paid_amount": 1}


def _diff(inv: dict, gst_rate: float) -> dict | None:
    items = inv.get("items") or []
    if not any("line_gst_percent" in it for it in items):
        return None
    if inv.get("discount"):
        return {"skipped_discount": True}
    agg = _aggregate_gst(inv.get("items") or [], gst_rate)
    delta = round(agg["total"] - float(inv.get("total") or 0), 2)
    if abs(delta) < 0.05:
        return None
    return {"id": inv["id"], "invoice_no": inv.get("invoice_no"), "date": inv.get("date"),
            "customer_name": (inv.get("customer") or {}).get("name"), "field_staff_name": inv.get("field_staff_name"),
            "payment_status": inv.get("payment_status"),
            "old_total": float(inv.get("total") or 0), "correct_total": agg["total"],
            "old_gst": float(inv.get("gst_amount") or 0), "correct_gst": agg["gst_amount"],
            "delta": delta, "_agg": agg}


async def _scan(tid: str, extra_q: dict, limit: int) -> tuple[list, int]:
    gst_rate = float((await _get_settings(tid))["gst_rate"])
    out, scanned, skipped = [], 0, 0
    q = {"tenant_id": tid, "source": {"$in": FIELD_SOURCES}, **extra_q}
    async for inv in db.invoices.find(q, _PROJ).sort("created_at", -1).limit(limit):
        scanned += 1
        d = _diff(inv, gst_rate)
        if d and d.get("skipped_discount"):
            skipped += 1
        elif d:
            out.append(d)
    return out, scanned, skipped


def _public(rows: list) -> list:
    return [{k: v for k, v in r.items() if k != "_agg"} for r in rows]


@router.get("/finance/gst-fix/drafts")
async def drafts_preview(user: dict = Depends(_admin)):
    rows, scanned, skipped = await _scan(user["tenant_id"], _DRAFT, 2000)
    return {"scanned": scanned, "skipped_discount": skipped, "rows": _public(rows),
            "total_delta": round(sum(r["delta"] for r in rows), 2)}


@router.post("/finance/gst-fix/drafts/apply")
async def drafts_apply(user: dict = Depends(_admin)):
    from invoice_prepaid import apply_prepaid
    tid = user["tenant_id"]
    rows, _, _ = await _scan(tid, _DRAFT, 2000)
    now = now_iso()
    fixed = 0
    for r in rows:
        agg = r["_agg"]
        res = await db.invoices.update_one({"id": r["id"], "tenant_id": tid, **_DRAFT}, {
            "$set": {"subtotal": round(agg["subtotal"], 2), "gst_amount": agg["gst_amount"],
                     "gst_added": agg["gst_added"], "gst_embedded": agg["gst_embedded"],
                     "gst_breakdown": agg["breakdown"], "total": agg["total"], "updated_at": now},
            "$push": {"gst_recalc_history": {"at": now, "by": user["id"], "by_name": user.get("name"),
                                             "old_total": r["old_total"], "new_total": agg["total"],
                                             "old_gst": r["old_gst"], "new_gst": agg["gst_amount"],
                                             "reason": "Field-staff GST formula fix"}},
        })
        if not res.modified_count:
            continue
        inv = await db.invoices.find_one({"id": r["id"]}, {"_id": 0, "prepaid_sr_id": 1})
        if inv and inv.get("prepaid_sr_id"):
            await apply_prepaid(tid, r["id"])
        await audit(tid, user["id"], "invoice.gst_recalc", r["invoice_no"] or r["id"],
                    meta={"old_total": r["old_total"], "new_total": agg["total"]})
        fixed += 1
    return {"fixed": fixed, "total_delta": round(sum(r["delta"] for r in rows), 2)}


@router.get("/finance/gst-fix/issued-check")
async def issued_check(user: dict = Depends(_admin)):
    """Read-only: issued / paid field-staff bills whose stored total differs from per-line GST."""
    q = {"status": {"$ne": "draft"}, "payment_status": {"$nin": ["draft", "cancelled", "void"]}}
    rows, scanned, skipped = await _scan(user["tenant_id"], q, 5000)
    return {"scanned": scanned, "skipped_discount": skipped, "limited_to_latest": 5000, "rows": _public(rows[:1000]),
            "total_delta": round(sum(r["delta"] for r in rows), 2),
            "paid_count": sum(r["payment_status"] == "paid" for r in rows)}
