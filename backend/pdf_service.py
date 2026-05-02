"""PDF invoice generation — Rescigo green-branded template with GST and QR."""
import io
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


def _draw_qr(c, text: str, x: float, y: float, size: float):
    qr = qrcode.QRCode(version=1, border=1, box_size=4)
    qr.add_data(text)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    from reportlab.lib.utils import ImageReader
    c.drawImage(ImageReader(buf), x, y, size, size)


def generate_invoice_pdf(invoice: dict, tenant: dict, customer: dict,
                          verify_url: str, settings: Optional[dict] = None) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    W, H = A4

    # Header band
    c.setFillColor(PRIMARY)
    c.rect(0, H - 3 * cm, W, 3 * cm, fill=1, stroke=0)
    c.setFillColor(white)
    c.setFont("Helvetica-Bold", 20)
    c.drawString(2 * cm, H - 1.7 * cm, tenant.get("name", "Rescigo Health"))
    c.setFont("Helvetica", 9)
    c.drawString(2 * cm, H - 2.35 * cm, "Waste Management & Sustainability Services")
    c.setFont("Helvetica-Bold", 10)
    c.drawRightString(W - 2 * cm, H - 1.7 * cm, "TAX INVOICE")
    c.setFont("Helvetica", 9)
    c.drawRightString(W - 2 * cm, H - 2.35 * cm, f"# {invoice['invoice_no']}")

    # Bill to
    y = H - 4.3 * cm
    c.setFillColor(MUTED)
    c.setFont("Helvetica", 7)
    c.drawString(2 * cm, y, "BILL TO")
    c.drawRightString(W - 2 * cm, y, "INVOICE DATE")
    c.setFillColor(black)
    c.setFont("Helvetica-Bold", 11)
    c.drawString(2 * cm, y - 0.5 * cm, invoice.get("customer", {}).get("name", "") or "")
    c.drawRightString(W - 2 * cm, y - 0.5 * cm, invoice.get("date", datetime.now(timezone.utc).strftime("%Y-%m-%d")))
    c.setFont("Helvetica", 9)
    if customer.get("phone"):
        c.drawString(2 * cm, y - 0.95 * cm, customer["phone"])
    if customer.get("address"):
        c.drawString(2 * cm, y - 1.35 * cm, customer["address"][:60])

    # Split items into charges vs payment sections
    all_items = invoice.get("items", [])
    charge_items = [it for it in all_items if (it.get("transaction_type") or "").upper() != "PAY"]
    pay_items = [it for it in all_items if (it.get("transaction_type") or "").upper() == "PAY"]
    charge_total = round(sum(float(it.get("amount") or 0) for it in charge_items), 2)
    pay_total = round(sum(abs(float(it.get("amount") or 0)) for it in pay_items), 2)

    # ---- Charges section header ----
    y = H - 7.5 * cm
    c.setFillColor(BG)
    c.rect(2 * cm, y, W - 4 * cm, 0.7 * cm, fill=1, stroke=0)
    c.setFillColor(PRIMARY)
    c.setFont("Helvetica-Bold", 8)
    c.drawString(2.2 * cm, y + 0.25 * cm, "CUSTOMER CHARGES")
    c.setFillColor(MUTED)
    c.setFont("Helvetica-Bold", 7)
    c.drawRightString(W - 8 * cm, y + 0.25 * cm, "QTY")
    c.drawRightString(W - 5 * cm, y + 0.25 * cm, "RATE")
    c.drawRightString(W - 2.2 * cm, y + 0.25 * cm, "AMOUNT")

    # Charges rows
    y -= 0.35 * cm
    c.setFillColor(black)
    c.setFont("Helvetica", 10)
    for item in charge_items:
        y -= 0.6 * cm
        if y < 5 * cm:
            c.showPage()
            y = H - 3 * cm
        # Segment header (consolidated multi-bill date separator) — render
        # as a divider-only row showing date + field staff, with NO
        # qty/rate/amount columns.
        if item.get("is_segment_header"):
            sd = item.get("service_date") or ""
            fs_name = item.get("field_staff_name") or ""
            # Fallback: parse "━ DATE · by NAME" style label for older invoices
            if not fs_name:
                lbl = (item.get("label") or "").lstrip("━ ").strip()
                if " · by " in lbl:
                    parts = lbl.split(" · by ", 1)
                    if not sd:
                        sd = parts[0].strip()
                    fs_name = parts[1].strip()
                elif not sd:
                    sd = lbl
            label_txt = sd
            if fs_name:
                label_txt = f"{sd}  ·  Field staff: {fs_name}"
            elif item.get("field_staff_id"):
                label_txt = f"{sd}  ·  Field staff: —"
            # Top hairline divider
            c.setStrokeColor(BORDER)
            c.setLineWidth(0.4)
            c.line(2 * cm, y + 0.32 * cm, W - 2 * cm, y + 0.32 * cm)
            # Date + field staff label
            c.setFillColor(PRIMARY)
            c.setFont("Helvetica-Bold", 9)
            c.drawString(2.2 * cm, y, label_txt[:90])
            # Reset for next normal rows
            c.setFillColor(black)
            c.setFont("Helvetica", 10)
            continue
        c.drawString(2.2 * cm, y, str(item.get("label", ""))[:60])
        c.drawRightString(W - 8 * cm, y, str(item.get("qty", "")))
        rate = item.get("rate")
        c.drawRightString(W - 5 * cm, y, f"Rs {rate:.2f}" if rate is not None else "-")
        c.drawRightString(W - 2.2 * cm, y, f"Rs {float(item.get('amount', 0)):.2f}")
    if not charge_items:
        y -= 0.6 * cm
        c.setFillColor(MUTED)
        c.setFont("Helvetica-Oblique", 9)
        c.drawString(2.2 * cm, y, "No charges")
        c.setFillColor(black)

    # Charges subtotal
    y -= 0.55 * cm
    c.setStrokeColor(BORDER)
    c.line(2 * cm, y, W - 2 * cm, y)
    y -= 0.45 * cm
    c.setFillColor(MUTED)
    c.setFont("Helvetica-Bold", 9)
    c.drawRightString(W - 5 * cm, y, "Charges subtotal")
    c.setFillColor(PRIMARY)
    c.drawRightString(W - 2.2 * cm, y, f"Rs {charge_total:.2f}")

    # ---- Payment section (only if any PAY items) ----
    if pay_items:
        y -= 1.0 * cm
        c.setFillColor(HexColor("#F4C7B9"))
        c.rect(2 * cm, y, W - 4 * cm, 0.7 * cm, fill=1, stroke=0)
        c.setFillColor(HexColor("#7A2E18"))
        c.setFont("Helvetica-Bold", 8)
        c.drawString(2.2 * cm, y + 0.25 * cm, "CUSTOMER PAYMENT  (we pay customer for these items)")
        y -= 0.35 * cm
        c.setFillColor(black)
        c.setFont("Helvetica", 10)
        for item in pay_items:
            y -= 0.6 * cm
            if y < 5 * cm:
                c.showPage()
                y = H - 3 * cm
            label = str(item.get("label", ""))
            if label.startswith("PAY "):
                label = label[4:]
            c.drawString(2.2 * cm, y, label[:60])
            c.drawRightString(W - 8 * cm, y, str(item.get("qty", "")))
            rate = item.get("rate")
            c.drawRightString(W - 5 * cm, y, f"Rs {abs(rate):.2f}" if rate is not None else "-")
            c.setFillColor(HexColor("#7A2E18"))
            c.drawRightString(W - 2.2 * cm, y, f"-Rs {abs(float(item.get('amount', 0))):.2f}")
            c.setFillColor(black)
        # Payment subtotal
        y -= 0.55 * cm
        c.setStrokeColor(BORDER)
        c.line(2 * cm, y, W - 2 * cm, y)
        y -= 0.45 * cm
        c.setFillColor(MUTED)
        c.setFont("Helvetica-Bold", 9)
        c.drawRightString(W - 5 * cm, y, "Payment subtotal")
        c.setFillColor(HexColor("#7A2E18"))
        c.drawRightString(W - 2.2 * cm, y, f"-Rs {pay_total:.2f}")

    # Totals box
    y -= 1.5 * cm
    c.setStrokeColor(BORDER)
    c.setFillColor(BG)
    box_h = 3.6 * cm if pay_items else 2.8 * cm
    c.rect(W - 9 * cm, y - box_h, 7 * cm, box_h, fill=1, stroke=1)
    cy = y - 0.5 * cm
    c.setFillColor(MUTED)
    c.setFont("Helvetica", 8)
    if pay_items:
        c.drawString(W - 8.7 * cm, cy, "Charges")
        c.setFillColor(black)
        c.drawRightString(W - 2.3 * cm, cy, f"Rs {charge_total:.2f}")
        cy -= 0.55 * cm
        c.setFillColor(HexColor("#7A2E18"))
        c.drawString(W - 8.7 * cm, cy, "Payment")
        c.drawRightString(W - 2.3 * cm, cy, f"-Rs {pay_total:.2f}")
        cy -= 0.55 * cm
        c.setFillColor(MUTED)
        c.drawString(W - 8.7 * cm, cy, "Net subtotal")
        c.setFillColor(black)
        c.drawRightString(W - 2.3 * cm, cy, f"Rs {invoice['subtotal']:.2f}")
    else:
        c.drawString(W - 8.7 * cm, cy, "Subtotal")
        c.setFillColor(black)
        c.drawRightString(W - 2.3 * cm, cy, f"Rs {invoice['subtotal']:.2f}")
    cy -= 0.55 * cm
    c.setFillColor(MUTED)
    c.drawString(W - 8.7 * cm, cy, f"GST ({invoice.get('gst_rate', 0)}%)")
    c.setFillColor(black)
    c.drawRightString(W - 2.3 * cm, cy, f"Rs {invoice['gst_amount']:.2f}")
    cy -= 0.3 * cm
    c.setStrokeColor(BORDER)
    c.line(W - 8.7 * cm, cy, W - 2.3 * cm, cy)
    cy -= 0.7 * cm
    net_total = float(invoice.get("total", 0) or 0)
    total_label = "PAY CUSTOMER" if net_total < 0 else "TOTAL"
    c.setFillColor(HexColor("#7A2E18") if net_total < 0 else PRIMARY)
    c.setFont("Helvetica-Bold", 12)
    c.drawString(W - 8.7 * cm, cy, total_label)
    c.drawRightString(W - 2.3 * cm, cy, f"Rs {abs(net_total):.2f}")

    # Total in words (under the totals block)
    try:
        from num_to_words import amount_in_words
        words = amount_in_words(abs(net_total))
        cy -= 0.55 * cm
        c.setFillColor(MUTED)
        c.setFont("Helvetica-Oblique", 8)
        c.drawString(W - 8.7 * cm, cy, "In words:")
        c.setFillColor(black)
        c.setFont("Helvetica", 8)
        # Wrap at ~70 chars
        if len(words) > 60:
            c.drawString(W - 8.7 * cm, cy - 0.4 * cm, words[:60])
            c.drawString(W - 8.7 * cm, cy - 0.75 * cm, words[60:])
        else:
            c.drawString(W - 8.7 * cm, cy - 0.4 * cm, words)
    except Exception:
        pass

    # Bottom-left: UPI QR (from tenant settings) — printed on EVERY bill PDF
    upi_qr = (settings or {}).get("upi_qr_image") if settings else None
    if upi_qr:
        try:
            data = upi_qr
            if "," in data and data.startswith("data:"):
                data = data.split(",", 1)[1]
            img_bytes = base64.b64decode(data)
            img = ImageReader(io.BytesIO(img_bytes))
            c.drawImage(img, 2 * cm, 1.4 * cm, width=2.8 * cm, height=2.8 * cm,
                        preserveAspectRatio=True, mask='auto')
            c.setFillColor(MUTED)
            c.setFont("Helvetica", 7)
            c.drawString(2 * cm, 1.1 * cm, "Scan to pay via UPI")
            if (settings or {}).get("upi_id"):
                c.setFont("Helvetica", 7)
                c.drawString(2 * cm, 0.85 * cm, settings["upi_id"][:30])
        except Exception:
            # Fall back to verify QR if UPI image is unparseable
            _draw_qr(c, verify_url, 2 * cm, 2 * cm, 2.8 * cm)
    else:
        _draw_qr(c, verify_url, 2 * cm, 2 * cm, 2.8 * cm)
        c.setFillColor(MUTED)
        c.setFont("Helvetica", 7)
        c.drawString(5.2 * cm, 3.9 * cm, "Scan to verify invoice")
        c.setFont("Helvetica", 7)
        c.drawString(5.2 * cm, 3.5 * cm, verify_url[:60])

    # Right side: payment trail
    c.setFillColor(MUTED)
    c.setFont("Helvetica", 7)
    pst_y = 3.9 * cm if upi_qr else 2.6 * cm
    pst_x = 5.2 * cm
    c.drawString(pst_x, pst_y,
                 f"Payment status: {invoice.get('payment_status', 'unpaid').upper()}")
    c.drawString(pst_x, pst_y - 0.35 * cm,
                 f"Generated by: {invoice.get('created_by_name', '-')}"
                 f"{(' (' + invoice['created_by_role'] + ')') if invoice.get('created_by_role') else ''}")
    # Field staff (service person) attribution
    fs_name = invoice.get("field_staff_name") or "—"
    c.drawString(pst_x, pst_y - 0.70 * cm,
                 f"Field staff: {fs_name}")
    # Service / due dates
    sd = invoice.get("service_date") or invoice.get("date") or "—"
    dd = invoice.get("due_date") or "—"
    c.drawString(pst_x, pst_y - 1.05 * cm,
                 f"Service date: {sd}  ·  Due: {dd}")
    if invoice.get("payment_status") == "paid":
        verifier = invoice.get("payment_verified_by") or "auto · payment-gateway"
        method = (invoice.get("payment_method") or "—").upper()
        c.drawString(pst_x, pst_y - 1.40 * cm,
                     f"Verified by: {verifier} ({method})")
        if invoice.get("payment_txn_no"):
            c.drawString(pst_x, pst_y - 1.75 * cm,
                         f"Txn #: {invoice['payment_txn_no']}")
    if invoice.get("manual_flag"):
        c.setFillColor(ACCENT)
        c.setFont("Helvetica-Bold", 8)
        c.drawString(pst_x, 1.5 * cm, "MANUAL INVOICE")

    # Footer bar
    c.setFillColor(PRIMARY)
    c.rect(0, 0, W, 0.6 * cm, fill=1, stroke=0)
    c.setFillColor(white)
    c.setFont("Helvetica", 7)
    c.drawString(2 * cm, 0.2 * cm,
                 f"{tenant.get('name', 'Rescigo Health')}  ·  Generated {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}")

    c.showPage()
    c.save()
    return buf.getvalue()


def generate_waste_report_pdf(report: dict, tenant: dict, period: str) -> bytes:
    """A4 landscape-friendly report: header band, totals strip, rows table."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    W, H = A4

    # Header band
    c.setFillColor(PRIMARY)
    c.rect(0, H - 2.4 * cm, W, 2.4 * cm, fill=1, stroke=0)
    c.setFillColor(white)
    c.setFont("Helvetica-Bold", 16)
    c.drawString(2 * cm, H - 1.3 * cm, "Waste Report")
    c.setFont("Helvetica", 9)
    c.drawString(2 * cm, H - 1.9 * cm,
                 f"{tenant.get('name', 'Rescigo Health')}  ·  {period.title()}  ·  "
                 f"{(report.get('from') or '')[:10]} to {(report.get('to') or '')[:10]}")

    # Totals cards
    t = report.get("totals", {})
    y = H - 3.5 * cm
    card_w = (W - 4 * cm) / 4
    cards = [
        ("Billed", f"{t.get('billed_kg', t.get('incoming_kg', 0)):.1f} kg"),
        ("Invoices", f"{int(t.get('invoices', 0))}"),
        ("Revenue", f"Rs {t.get('revenue', 0):,.2f}"),
        ("Profit", f"Rs {t.get('profit', 0):,.2f}"),
    ]
    for i, (label, val) in enumerate(cards):
        x = 2 * cm + i * card_w
        c.setFillColor(BG)
        c.setStrokeColor(BORDER)
        c.rect(x, y - 1.6 * cm, card_w - 0.2 * cm, 1.6 * cm, fill=1, stroke=1)
        c.setFillColor(MUTED)
        c.setFont("Helvetica", 7)
        c.drawString(x + 0.3 * cm, y - 0.4 * cm, label.upper())
        c.setFillColor(black)
        c.setFont("Helvetica-Bold", 12)
        c.drawString(x + 0.3 * cm, y - 1.0 * cm, val)

    # Table header
    y = H - 6 * cm
    c.setFillColor(BG)
    c.rect(2 * cm, y, W - 4 * cm, 0.65 * cm, fill=1, stroke=0)
    c.setFillColor(MUTED)
    c.setFont("Helvetica-Bold", 7)
    cols = [
        ("WASTE", 2.2 * cm),
        ("TXN", 7.0 * cm),
        ("BILLED kg", 8.3 * cm),
        ("INVOICES", 10.0 * cm),
        ("REVENUE", 12.5 * cm),
        ("COST", 15.0 * cm),
        ("PROFIT", 17.0 * cm),
    ]
    for label, x in cols:
        c.drawString(x, y + 0.22 * cm, label)

    c.setFillColor(black)
    c.setFont("Helvetica", 8)
    row_y = y - 0.5 * cm
    for r in report.get("rows", []):
        if row_y < 2.5 * cm:
            c.showPage()
            row_y = H - 3 * cm
        c.drawString(2.2 * cm, row_y, str(r.get("waste_name", ""))[:34])
        c.drawString(7.0 * cm, row_y, str(r.get("transaction_type", "")))
        c.drawRightString(9.2 * cm, row_y, f"{r.get('billed_kg', r.get('incoming_kg', 0)):.1f}")
        c.drawRightString(11.3 * cm, row_y, f"{int(r.get('invoice_count', r.get('incoming_bags', 0)))}")
        c.drawRightString(14.3 * cm, row_y, f"Rs {r.get('revenue', 0):,.2f}")
        c.drawRightString(16.5 * cm, row_y, f"Rs {r.get('cost', 0):,.2f}")
        profit_val = r.get("profit", 0)
        c.setFillColor(PRIMARY if profit_val >= 0 else ACCENT)
        c.drawRightString(19.0 * cm, row_y, f"Rs {profit_val:,.2f}")
        c.setFillColor(black)
        row_y -= 0.5 * cm

    # Footer bar
    c.setFillColor(PRIMARY)
    c.rect(0, 0, W, 0.6 * cm, fill=1, stroke=0)
    c.setFillColor(white)
    c.setFont("Helvetica", 7)
    c.drawString(2 * cm, 0.2 * cm,
                 f"{tenant.get('name', 'Rescigo Health')}  ·  Generated "
                 f"{datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}")

    c.showPage()
    c.save()
    return buf.getvalue()
