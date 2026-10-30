"""Iter 138+ · Finance Invoices export helpers.

Generates CSV, list-PDF, and consolidated (customer-grouped) PDF exports
for the Invoices module. The consolidated PDF is styled to feel like an
invoice per customer (no GST, service dates, invoice_no, amount, status,
totals, and the tenant UPI QR image).
"""
from __future__ import annotations
import io
import csv
from core import SafeCsvWriter
import base64
from datetime import datetime, timezone
from typing import Optional

from reportlab.lib.pagesizes import A4
from reportlab.lib.colors import HexColor, black, white
from reportlab.lib.units import cm
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas
import qrcode


PRIMARY = HexColor("#2D5A27")
ACCENT = HexColor("#C25D38")
BG = HexColor("#F7F6F2")
BORDER = HexColor("#E5E2D9")
MUTED = HexColor("#5C5A55")
PAID_GREEN = HexColor("#1A6E22")
UNPAID_AMBER = HexColor("#7A5A11")


def _fmt_date(v) -> str:
    if not v:
        return "—"
    if isinstance(v, datetime):
        return v.strftime("%d-%m-%Y")
    s = str(v)[:10]
    try:
        y, m, d = s.split("-")
        return f"{d}-{m}-{y}"
    except Exception:
        return s


def _draw_qr(c, text: str, x: float, y: float, size: float):
    img = qrcode.QRCode(border=1, box_size=6)
    img.add_data(text)
    img.make(fit=True)
    pil = img.make_image(fill_color="black", back_color="white")
    buf = io.BytesIO()
    pil.save(buf, format="PNG")
    buf.seek(0)
    c.drawImage(ImageReader(buf), x, y - size, size, size, mask="auto")


def _draw_upi_asset(c, upi_qr_image: str, x: float, y: float, size: float):
    """Draw a stored data-URL or absolute URL QR asset. Falls back to a
    generated QR from the UPI id when the asset is unavailable."""
    if not upi_qr_image:
        return False
    try:
        if upi_qr_image.startswith("data:"):
            _, b64 = upi_qr_image.split(",", 1)
            data = base64.b64decode(b64)
            reader = ImageReader(io.BytesIO(data))
        else:
            # http(s) url — reportlab can fetch directly
            reader = ImageReader(upi_qr_image)
        c.drawImage(reader, x, y - size, size, size, mask="auto")
        return True
    except Exception:
        return False


# ────────────────────────────── CSV ──────────────────────────────

def build_invoices_csv(rows: list[dict]) -> bytes:
    buf = io.StringIO()
    writer = SafeCsvWriter(buf)
    writer.writerow([
        "Invoice No", "Date", "Customer", "Phone", "Items",
        "Subtotal", "GST", "Total", "Status", "Payment Method",
    ])
    for r in rows:
        cust = r.get("customer") or {}
        writer.writerow([
            r.get("invoice_no") or "",
            r.get("date") or "",
            cust.get("name") or r.get("customer_name") or "",
            cust.get("phone") or "",
            len(r.get("items") or []),
            f"{float(r.get('subtotal') or 0):.2f}",
            f"{float(r.get('gst_amount') or 0):.2f}",
            f"{float(r.get('total') or 0):.2f}",
            r.get("payment_status") or "",
            r.get("payment_method") or "",
        ])
    return buf.getvalue().encode("utf-8-sig")


# ────────────────────────────── List PDF ──────────────────────────────

def build_invoices_list_pdf(
    rows: list[dict],
    *,
    tenant_name: str = "Rescigo Health",
    summary: Optional[dict] = None,
    filters_label: str = "",
) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    W, H = A4
    margin = 1.5 * cm
    top = H - margin

    # Header
    c.setFillColor(PRIMARY)
    c.rect(0, H - 1.0 * cm, W, 1.0 * cm, fill=1, stroke=0)
    c.setFillColor(white)
    c.setFont("Helvetica-Bold", 11)
    c.drawString(margin, H - 0.65 * cm, tenant_name.upper())
    c.setFont("Helvetica", 8)
    c.drawRightString(W - margin, H - 0.65 * cm, "Invoices report")

    y = top - 0.6 * cm
    c.setFillColor(black)
    c.setFont("Helvetica-Bold", 14)
    c.drawString(margin, y, "Invoices")
    y -= 0.5 * cm
    if filters_label:
        c.setFont("Helvetica", 8.5)
        c.setFillColor(MUTED)
        c.drawString(margin, y, filters_label)
        y -= 0.45 * cm
    c.setFont("Helvetica", 8)
    c.setFillColor(MUTED)
    c.drawString(margin, y,
                 f"Generated {datetime.now(timezone.utc).strftime('%d-%m-%Y %H:%M UTC')} · {len(rows)} rows")
    y -= 0.6 * cm

    # Summary strip
    if summary:
        c.setFillColor(BG)
        c.rect(margin, y - 1.0 * cm, W - 2 * margin, 1.0 * cm, fill=1, stroke=0)
        c.setFillColor(black)
        c.setFont("Helvetica-Bold", 9)
        strip_y = y - 0.4 * cm
        col_w = (W - 2 * margin) / 5
        chips = [
            ("Total bills", str(summary.get("total") or 0)),
            ("Paid", str(summary.get("paid_count") or 0)),
            ("Unpaid", str(summary.get("unpaid_count") or 0)),
            ("Paid ₹", f"{float(summary.get('paid_amount') or 0):,.2f}"),
            ("Unpaid ₹", f"{float(summary.get('unpaid_amount') or 0):,.2f}"),
        ]
        for i, (label, val) in enumerate(chips):
            x = margin + col_w * i + 0.3 * cm
            c.setFont("Helvetica", 7.5)
            c.setFillColor(MUTED)
            c.drawString(x, strip_y + 0.28 * cm, label.upper())
            c.setFont("Helvetica-Bold", 10)
            c.setFillColor(black)
            c.drawString(x, strip_y - 0.1 * cm, val)
        y -= 1.2 * cm

    # Table header
    cols = [
        ("Invoice No", 3.2 * cm),
        ("Date", 2.0 * cm),
        ("Customer", 5.0 * cm),
        ("Items", 1.2 * cm),
        ("Total ₹", 2.4 * cm),
        ("Status", 2.0 * cm),
    ]
    c.setFillColor(PRIMARY)
    c.rect(margin, y - 0.55 * cm, W - 2 * margin, 0.55 * cm, fill=1, stroke=0)
    c.setFillColor(white)
    c.setFont("Helvetica-Bold", 8.5)
    xh = margin + 0.15 * cm
    for label, w in cols:
        c.drawString(xh, y - 0.38 * cm, label)
        xh += w
    y -= 0.55 * cm

    c.setFillColor(black)
    c.setFont("Helvetica", 8.5)
    total_amount = 0.0
    for i, r in enumerate(rows):
        if y < margin + 2.0 * cm:
            c.showPage()
            y = H - margin - 0.5 * cm
            c.setFont("Helvetica", 8.5)
        # zebra
        if i % 2 == 0:
            c.setFillColor(BG)
            c.rect(margin, y - 0.45 * cm, W - 2 * margin, 0.45 * cm, fill=1, stroke=0)
        c.setFillColor(black)
        xh = margin + 0.15 * cm
        cust = r.get("customer") or {}
        cust_str = (cust.get("name") or r.get("customer_name") or "—")[:36]
        row_vals = [
            r.get("invoice_no") or "—",
            _fmt_date(r.get("date")),
            cust_str,
            str(len(r.get("items") or [])),
            f"{float(r.get('total') or 0):,.2f}",
            (r.get("payment_status") or "").upper(),
        ]
        for j, (label, w) in enumerate(cols):
            val = row_vals[j]
            if j == 5:  # status pill
                st = val.lower()
                pill_color = (PAID_GREEN if st == "paid"
                              else UNPAID_AMBER if st == "unpaid"
                              else MUTED)
                c.setFillColor(pill_color)
                c.roundRect(xh, y - 0.38 * cm, min(1.6 * cm, w - 0.2 * cm),
                            0.32 * cm, 3, fill=1, stroke=0)
                c.setFillColor(white)
                c.setFont("Helvetica-Bold", 7.2)
                c.drawString(xh + 0.12 * cm, y - 0.28 * cm, val)
                c.setFillColor(black)
                c.setFont("Helvetica", 8.5)
            elif j == 4:
                c.drawRightString(xh + w - 0.2 * cm, y - 0.32 * cm, val)
            else:
                c.drawString(xh, y - 0.32 * cm, val)
            xh += w
        total_amount += float(r.get("total") or 0)
        y -= 0.45 * cm

    # Total row
    if y < margin + 1.5 * cm:
        c.showPage()
        y = H - margin - 1.5 * cm
    c.setFillColor(PRIMARY)
    c.rect(margin, y - 0.55 * cm, W - 2 * margin, 0.55 * cm, fill=1, stroke=0)
    c.setFillColor(white)
    c.setFont("Helvetica-Bold", 9.5)
    c.drawString(margin + 0.2 * cm, y - 0.38 * cm, f"TOTAL · {len(rows)} invoice(s)")
    c.drawRightString(W - margin - 0.2 * cm, y - 0.38 * cm, f"₹ {total_amount:,.2f}")

    c.save()
    buf.seek(0)
    return buf.getvalue()


# ────────────────────── Consolidated (customer-grouped) PDF ──────────────────────

def _group_key_for(inv: dict, group_by: str, cust_lookup: dict) -> tuple[str, str]:
    """Return `(group_id, group_display_name)` for the invoice."""
    if group_by == "customer":
        cid = inv.get("customer_id") or "walkin"
        c = cust_lookup.get(cid) or {}
        name = c.get("name") or (inv.get("customer") or {}).get("name") or "Walk-in"
        return cid, name
    if group_by == "lsgd":
        cid = inv.get("customer_id")
        c = cust_lookup.get(cid) or {}
        return c.get("lsgd_id") or "unknown", c.get("lsgd_name") or "— LSGD not set —"
    if group_by == "ward":
        cid = inv.get("customer_id")
        c = cust_lookup.get(cid) or {}
        return c.get("ward_id") or "unknown", c.get("ward_name") or "— Ward not set —"
    return "all", "All"


def build_consolidated_pdf(
    rows: list[dict],
    *,
    tenant_name: str = "Rescigo Health",
    tenant_settings: Optional[dict] = None,
    cust_lookup: Optional[dict] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    group_by: str = "customer",
    location_labels: Optional[dict] = None,
) -> bytes:
    """Build a consolidated demand-note style PDF. When `group_by` is
    `customer` each customer gets one invoice-styled page. When `lsgd`
    or `ward` is passed, invoices are grouped under that LSGD/ward
    heading; every customer inside the group renders as its own
    invoice-styled sub-block.
    """
    cust_lookup = cust_lookup or {}
    tenant_settings = tenant_settings or {}
    location_labels = location_labels or {}
    upi_qr = tenant_settings.get("upi_qr_image") or ""
    upi_id = tenant_settings.get("upi_id") or ""
    upi_name = tenant_settings.get("business_name_for_upi") or tenant_name

    # Group invoices
    grouped: dict[tuple[str, str], list[dict]] = {}
    for inv in rows:
        key = _group_key_for(inv, group_by, cust_lookup)
        grouped.setdefault(key, []).append(inv)

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    W, H = A4
    margin = 1.6 * cm

    period_label = "All time"
    if date_from and date_to:
        period_label = f"{_fmt_date(date_from)} → {_fmt_date(date_to)}"
    elif date_from:
        period_label = f"From {_fmt_date(date_from)}"
    elif date_to:
        period_label = f"Up to {_fmt_date(date_to)}"

    def _page_header(bill_no: int, total_bills: int, heading: str, subtitle: str = ""):
        c.setFillColor(PRIMARY)
        c.rect(0, H - 1.0 * cm, W, 1.0 * cm, fill=1, stroke=0)
        c.setFillColor(white)
        c.setFont("Helvetica-Bold", 12)
        c.drawString(margin, H - 0.68 * cm, tenant_name.upper())
        c.setFont("Helvetica", 8)
        c.drawRightString(W - margin, H - 0.68 * cm,
                          f"Consolidated bill · {bill_no}/{total_bills}")
        c.setFillColor(black)

        y = H - 1.8 * cm
        c.setFont("Helvetica-Bold", 16)
        c.drawString(margin, y, "INVOICE")
        c.setFont("Helvetica", 8.5)
        c.setFillColor(MUTED)
        c.drawRightString(W - margin, y + 0.05 * cm, f"Period · {period_label}")
        y -= 0.55 * cm

        c.setFillColor(black)
        c.setFont("Helvetica-Bold", 12)
        c.drawString(margin, y, heading[:60])
        y -= 0.4 * cm
        if subtitle:
            c.setFont("Helvetica", 8.5)
            c.setFillColor(MUTED)
            c.drawString(margin, y, subtitle)
            y -= 0.4 * cm
        return y

    keys = list(grouped.keys())
    for idx, key in enumerate(keys, start=1):
        invs = grouped[key]
        # Sort by date desc so most recent shows first
        invs = sorted(invs, key=lambda x: x.get("date") or "", reverse=True)
        gid, gname = key

        # Compute subtotals
        total_all = sum(float(i.get("total") or 0) for i in invs)
        paid_amt = sum(float(i.get("total") or 0) for i in invs
                        if (i.get("payment_status") or "").lower() == "paid")
        unpaid_amt = sum(float(i.get("total") or 0) for i in invs
                          if (i.get("payment_status") or "").lower() == "unpaid")
        paid_ct = sum(1 for i in invs
                       if (i.get("payment_status") or "").lower() == "paid")
        unpaid_ct = sum(1 for i in invs
                         if (i.get("payment_status") or "").lower() == "unpaid")

        # Build header block based on group_by
        if group_by == "customer":
            cust = cust_lookup.get(gid) or {}
            phone = cust.get("phone") or (invs[0].get("customer") or {}).get("phone") or "—"
            address = cust.get("address") or (invs[0].get("customer") or {}).get("address") or ""
            subtitle = f"{phone}"
            if address:
                subtitle += f" · {address[:60]}"
            heading = gname
        else:
            heading = f"{'LSGD' if group_by == 'lsgd' else 'Ward'} · {gname}"
            subtitle = f"{len(invs)} invoice(s) · {len({i.get('customer_id') for i in invs})} customer(s)"

        y = _page_header(idx, len(keys), heading, subtitle)

        # Summary chips for the customer/group
        strip_y = y - 0.9 * cm
        c.setFillColor(BG)
        c.rect(margin, strip_y, W - 2 * margin, 1.1 * cm, fill=1, stroke=0)
        col_w = (W - 2 * margin) / 5
        chips = [
            ("Bills", str(len(invs))),
            ("Paid", f"{paid_ct}"),
            ("Unpaid", f"{unpaid_ct}"),
            ("Paid ₹", f"{paid_amt:,.2f}"),
            ("Balance ₹", f"{unpaid_amt:,.2f}"),
        ]
        for i, (label, val) in enumerate(chips):
            x = margin + col_w * i + 0.3 * cm
            c.setFont("Helvetica", 7)
            c.setFillColor(MUTED)
            c.drawString(x, strip_y + 0.72 * cm, label.upper())
            c.setFont("Helvetica-Bold", 11)
            c.setFillColor(PRIMARY if "Balance" not in label else ACCENT)
            c.drawString(x, strip_y + 0.28 * cm, val)
        y = strip_y - 0.4 * cm

        # Invoice line table header
        c.setFillColor(PRIMARY)
        c.rect(margin, y - 0.55 * cm, W - 2 * margin, 0.55 * cm, fill=1, stroke=0)
        c.setFillColor(white)
        c.setFont("Helvetica-Bold", 8.5)
        # When grouped by lsgd/ward we surface the customer name so the
        # payer of each line is visible (otherwise the row is anonymous).
        if group_by == "customer":
            cols_tbl = [
                ("Invoice No", 3.4 * cm),
                ("Service Date", 2.6 * cm),
                ("Items", 4.8 * cm),
                ("Amount ₹", 2.2 * cm),
                ("Status", 2.0 * cm),
            ]
        else:
            cols_tbl = [
                ("Invoice No", 2.8 * cm),
                ("Date", 2.0 * cm),
                ("Customer", 4.0 * cm),
                ("Items", 3.2 * cm),
                ("Amount ₹", 2.0 * cm),
                ("Status", 1.6 * cm),
            ]
        xh = margin + 0.2 * cm
        for label, w in cols_tbl:
            c.drawString(xh, y - 0.38 * cm, label)
            xh += w
        y -= 0.55 * cm

        c.setFillColor(black)
        c.setFont("Helvetica", 8.5)
        for i, inv in enumerate(invs):
            if y < margin + 4.5 * cm:
                # start a continuation page for the same group
                c.showPage()
                y = _page_header(idx, len(keys), heading + " (cont.)", subtitle)
                y -= 0.4 * cm
                c.setFillColor(PRIMARY)
                c.rect(margin, y - 0.55 * cm, W - 2 * margin, 0.55 * cm, fill=1, stroke=0)
                c.setFillColor(white)
                c.setFont("Helvetica-Bold", 8.5)
                xh = margin + 0.2 * cm
                for label, w in cols_tbl:
                    c.drawString(xh, y - 0.38 * cm, label)
                    xh += w
                y -= 0.55 * cm
                c.setFillColor(black)
                c.setFont("Helvetica", 8.5)

            if i % 2 == 0:
                c.setFillColor(BG)
                c.rect(margin, y - 0.45 * cm, W - 2 * margin, 0.45 * cm,
                       fill=1, stroke=0)
            c.setFillColor(black)

            items = inv.get("items") or []
            item_labels = ", ".join(
                (it.get("label") or "").split(":", 1)[-1].strip()
                for it in items[:3]
                if not it.get("package_quota_summary") and not it.get("section_header")
            )
            item_labels = item_labels[:52]
            if not item_labels:
                item_labels = f"{len(items)} line(s)"
            if group_by == "customer":
                row = [
                    inv.get("invoice_no") or "—",
                    _fmt_date(inv.get("date")),
                    item_labels,
                    f"{float(inv.get('total') or 0):,.2f}",
                    (inv.get("payment_status") or "").upper(),
                ]
            else:
                cust = cust_lookup.get(inv.get("customer_id")) or {}
                cust_name = (cust.get("name")
                              or (inv.get("customer") or {}).get("name")
                              or "Walk-in")[:26]
                row = [
                    inv.get("invoice_no") or "—",
                    _fmt_date(inv.get("date")),
                    cust_name,
                    (item_labels[:36] or "—"),
                    f"{float(inv.get('total') or 0):,.2f}",
                    (inv.get("payment_status") or "").upper(),
                ]
            status_col_idx = len(cols_tbl) - 1
            amount_col_idx = len(cols_tbl) - 2
            xh = margin + 0.2 * cm
            for j, (label, w) in enumerate(cols_tbl):
                val = row[j]
                if j == status_col_idx:
                    st = val.lower()
                    pc = (PAID_GREEN if st == "paid"
                          else UNPAID_AMBER if st == "unpaid" else MUTED)
                    c.setFillColor(pc)
                    c.roundRect(xh, y - 0.38 * cm, min(1.55 * cm, w - 0.2 * cm),
                                0.32 * cm, 3, fill=1, stroke=0)
                    c.setFillColor(white)
                    c.setFont("Helvetica-Bold", 7)
                    c.drawString(xh + 0.12 * cm, y - 0.28 * cm, val)
                    c.setFillColor(black)
                    c.setFont("Helvetica", 8.5)
                elif j == amount_col_idx:
                    c.drawRightString(xh + w - 0.2 * cm, y - 0.32 * cm, val)
                else:
                    c.drawString(xh, y - 0.32 * cm, val)
                xh += w
            y -= 0.45 * cm

        # Grand totals + payment block
        c.setFillColor(PRIMARY)
        c.rect(margin, y - 0.6 * cm, W - 2 * margin, 0.6 * cm, fill=1, stroke=0)
        c.setFillColor(white)
        c.setFont("Helvetica-Bold", 10)
        c.drawString(margin + 0.2 * cm, y - 0.42 * cm,
                     f"TOTAL · {len(invs)} invoice(s)")
        c.drawRightString(W - margin - 0.2 * cm, y - 0.42 * cm,
                          f"₹ {total_all:,.2f}")
        y -= 1.0 * cm

        c.setFillColor(black)
        c.setFont("Helvetica-Bold", 9)
        c.drawString(margin, y, f"Amount payable · ₹ {unpaid_amt:,.2f}")
        c.setFont("Helvetica", 8)
        c.setFillColor(MUTED)
        y -= 0.4 * cm
        c.drawString(margin, y, "Please clear all pending balances at your earliest convenience.")

        # UPI QR box on the right — makes it feel like an actual invoice.
        qr_size = 3.2 * cm
        qr_x = W - margin - qr_size
        qr_y = y + qr_size - 0.8 * cm
        c.setStrokeColor(BORDER)
        c.setLineWidth(0.6)
        c.setFillColor(white)
        c.roundRect(qr_x - 0.15 * cm, qr_y - qr_size - 0.15 * cm,
                     qr_size + 0.3 * cm, qr_size + 1.1 * cm,
                     4, fill=1, stroke=1)
        drew = _draw_upi_asset(c, upi_qr, qr_x, qr_y, qr_size)
        if not drew and upi_id:
            # Generate UPI-payment QR from upi_id
            payload = f"upi://pay?pa={upi_id}&pn={upi_name}&am={unpaid_amt:.2f}&cu=INR"
            _draw_qr(c, payload, qr_x, qr_y, qr_size)
            drew = True
        c.setFillColor(black)
        c.setFont("Helvetica-Bold", 7.5)
        c.drawCentredString(qr_x + qr_size / 2,
                              qr_y - qr_size - 0.4 * cm,
                              "Scan to pay via UPI" if drew else "UPI QR unavailable")
        if upi_id:
            c.setFont("Helvetica", 6.5)
            c.setFillColor(MUTED)
            c.drawCentredString(qr_x + qr_size / 2,
                                  qr_y - qr_size - 0.7 * cm, upi_id[:36])

        # Footer note
        c.setFillColor(MUTED)
        c.setFont("Helvetica-Oblique", 7)
        c.drawString(margin, margin + 0.3 * cm,
                     "Generated by Rescigo Health · Consolidated demand note")
        c.drawRightString(W - margin, margin + 0.3 * cm,
                          datetime.now(timezone.utc).strftime("%d-%m-%Y %H:%M UTC"))
        c.showPage()

    c.save()
    buf.seek(0)
    return buf.getvalue()
