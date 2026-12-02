"""QR bag billing helpers: QRG numbering, GST split, detailed bill items, purchase-cost expense."""
from datetime import datetime, timezone

from core import db, new_id, now_iso

GST_RATES = (0, 5, 12, 18)
DEFAULT_GST = 18.0
DEFAULT_INCLUSIVE = True
HSN = "392321"


async def next_qrg_no(tid: str) -> str:
    yr = datetime.now(timezone.utc).strftime("%Y")
    doc = await db.qrg_sequence.find_one_and_update(
        {"tenant_id": tid, "year": yr}, {"$inc": {"seq": 1}}, upsert=True, return_document=True)
    return f"QRG-{yr}-{doc.get('seq', 1):06d}"


def batch_gst(batch: dict) -> tuple[float, bool]:
    rate = batch.get("gst_rate")
    inc = batch.get("gst_inclusive")
    return (float(DEFAULT_GST if rate is None else rate), DEFAULT_INCLUSIVE if inc is None else bool(inc))


def gst_split(price: float, count: int, rate: float, inclusive: bool) -> dict:
    gross = round(float(price) * int(count), 2)
    if inclusive:
        taxable = round(gross / (1 + rate / 100), 2) if rate else gross
        gst = round(gross - taxable, 2)
        total = gross
    else:
        taxable = gross
        gst = round(gross * rate / 100, 2)
        total = round(gross + gst, 2)
    return {"taxable": taxable, "gst_amount": gst, "total": total, "gst_rate": rate, "gst_inclusive": inclusive}


def bill_item(batch: dict, ranges: str, count: int, split: dict, challan_no: str | None) -> dict:
    colour = (batch.get("colour_code") or "").upper()
    return {
        "description": (f"QR-coded bags · {batch.get('label') or 'Batch'} · {batch.get('waste_category')} · "
                        f"{colour} · {ranges}"),
        "label": f"QR bags {batch.get('waste_category')} {colour}",
        "hsn_sac": HSN, "quantity": count, "qty": count, "unit": "bag",
        "rate": float(batch.get("price_per_bag") or 0),
        "amount": split["taxable"], "gross_amount": split["total"],
        "taxable_value": split["taxable"], "gst_rate": split["gst_rate"],
        "gst_amount": split["gst_amount"], "price_includes_gst": split["gst_inclusive"],
        "batch_id": batch.get("id"), "batch_label": batch.get("label"),
        "waste_category": batch.get("waste_category"), "colour_code": batch.get("colour_code"),
        "qr_ranges": ranges, "challan_no": challan_no, "kind": "qr_bag",
    }


def bill_totals(split: dict) -> dict:
    return {"subtotal": split["taxable"], "gst_rate": split["gst_rate"], "gst_amount": split["gst_amount"],
            "total": split["total"], "price_includes_gst": split["gst_inclusive"],
            "bill_kind": "qr_bag", "number_series": "QRG"}


async def sync_batch_expense(tid: str, batch: dict, user: dict) -> None:
    """One expense per batch = cost_per_bag × count; updated in place, removed when cost cleared."""
    cost = float(batch.get("cost_per_bag") or 0)
    amount = round(cost * int(batch.get("count") or 0), 2)
    existing = await db.expenses.find_one(
        {"tenant_id": tid, "linked_source": "qr_batch", "linked_source_id": batch["id"]}, {"_id": 0, "id": 1})
    if amount <= 0:
        if existing:  # soft-void instead of deleting the ledger row
            await db.expenses.update_one({"id": existing["id"]}, {"$set": {
                "approval_status": "Rejected", "approval_note": "QR batch cost cleared / batch removed",
                "amount_voided": True, "updated_at": now_iso()}})
        return
    desc = (f"QR bag purchase · {batch.get('label')} · {batch.get('count')} bags × ₹{cost:.2f} "
            f"({batch.get('first_code')} → {batch.get('last_code')})")
    if existing:
        await db.expenses.update_one({"id": existing["id"]}, {"$set": {
            "amount": amount, "description": desc, "approval_status": "Approved",
            "amount_voided": False, "updated_at": now_iso()}})
        return
    now = now_iso()
    await db.expenses.insert_one({
        "id": new_id(), "tenant_id": tid, "expense_date": now[:10], "expense_type": "QR bag purchase",
        "department": "Operations", "staff_id": None, "vehicle_id": None, "description": desc,
        "amount": amount, "payment_method": "Bank Transfer", "vendor": None, "remarks": "Auto from QR batch",
        "bill_url": None, "staff_name": None, "vehicle_no": None,
        "approval_status": "Approved", "approval_actor_id": user.get("id"),
        "approval_actor_name": user.get("name") or "System", "approval_at": now, "approval_note": "Auto",
        "linked_source": "qr_batch", "linked_source_id": batch["id"],
        "created_by": user.get("id"), "created_by_name": user.get("name") or user.get("email"),
        "created_at": now, "updated_at": now,
    })
