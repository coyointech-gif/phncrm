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
# Iter 48 — "changed by office" highlight for edited draft lines.
CHANGED_GREEN = HexColor("#1F7A1F")


# Iter 48 — App-wide DD-MM-YYYY date format helpers. Every date printed
# on invoices / detailed PDFs / reports MUST route through these so the
# format is consistent whether the source is an ISO string, a YYYY-MM-DD
# string, or a datetime object.
def fmt_dmy(value) -> str:
    if not value:
        return "—"
    if isinstance(value, datetime):
        return value.strftime("%d-%m-%Y")
    s = str(value)
    # Handle common shapes: 'YYYY-MM-DD', 'YYYY-MM-DDTHH:...' , with/without TZ
    try:
        if len(s) >= 10 and s[4] == "-" and s[7] == "-":
            return f"{s[8:10]}-{s[5:7]}-{s[0:4]}"
    except (IndexError, TypeError):
        pass
    return s


def fmt_dmy_hm(value) -> str:
    """DD-MM-YYYY HH:MM. Used for audit stamps (edited/verified/paid at)."""
    if not value:
        return "—"
    if isinstance(value, datetime):
        return value.strftime("%d-%m-%Y %H:%M")
    s = str(value)
    try:
        if len(s) >= 16 and s[4] == "-" and s[7] == "-" and s[10] in ("T", " "):
            return f"{s[8:10]}-{s[5:7]}-{s[0:4]} {s[11:16]}"
        if len(s) >= 10 and s[4] == "-" and s[7] == "-":
            return f"{s[8:10]}-{s[5:7]}-{s[0:4]}"
    except (IndexError, TypeError):
        pass
    return s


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
                          verify_url: str, settings: Optional[dict] = None,
                          paper: str = "a4",
                          pdf_cfg: Optional[dict] = None) -> bytes:
    """Iter 138 — `paper` selects page size (a4|a5). `pdf_cfg` carries
    tenant-configured header/footer/tax overrides from
    /finance/invoice-pdf-settings; missing keys fall back to sensible
    defaults.

    Iter 172 — A4 renders via the new red-branded layout in
    `invoice_pdf_v2`. Set `pdf_cfg["legacy_layout"] = True` to keep the
    older green layout. A5 always uses the compact original."""
    if str(paper).lower() != "a5" and not (pdf_cfg or {}).get("legacy_layout"):
        from invoice_pdf_v2 import generate_invoice_pdf_v2
        pdf_bytes = generate_invoice_pdf_v2(
            invoice, tenant, customer, verify_url, settings, pdf_cfg,
        )
        if invoice.get("_detailed"):
            # Append the detailed audit page (unchanged from iter39).
            import io as _io
            from reportlab.pdfgen import canvas as _canvas
            from reportlab.lib.pagesizes import A4 as _A4
            from pypdf import PdfWriter, PdfReader
            addl = _io.BytesIO()
            c2 = _canvas.Canvas(addl, pagesize=_A4)
            _draw_detailed_page(c2, invoice, tenant, customer, verify_url)
            c2.showPage(); c2.save(); addl.seek(0)
            writer = PdfWriter()
            for p in PdfReader(_io.BytesIO(pdf_bytes)).pages:
                writer.add_page(p)
            for p in PdfReader(addl).pages:
                writer.add_page(p)
            from invoice_statement_pdf import build_statement_pdf
            for p in PdfReader(_io.BytesIO(build_statement_pdf(invoice, tenant))).pages:
                writer.add_page(p)
            out = _io.BytesIO(); writer.write(out); return out.getvalue()
        return pdf_bytes
    return _generate_invoice_pdf_legacy(
        invoice, tenant, customer, verify_url, settings, paper, pdf_cfg,
    )


def _generate_invoice_pdf_legacy(invoice: dict, tenant: dict, customer: dict,
                          verify_url: str, settings: Optional[dict] = None,
                          paper: str = "a4",
                          pdf_cfg: Optional[dict] = None) -> bytes:
    """Original green-branded layout (kept for A5 + tenants opting into
    the legacy design via `pdf_cfg.legacy_layout=True`)."""
    from reportlab.lib.pagesizes import A4, A5
    page_size = A5 if str(paper).lower() == "a5" else A4
    pdf_cfg = pdf_cfg or {}
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=page_size)
    W, H = page_size

    # Header band
    c.setFillColor(PRIMARY)
    c.rect(0, H - 3 * cm, W, 3 * cm, fill=1, stroke=0)
    c.setFillColor(white)
    c.setFont("Helvetica-Bold", 20)
    # Iter 138 — Tenant-configured header lines take precedence.
    header_line1 = (pdf_cfg.get("header_line1") or "").strip() or tenant.get("name", "Rescigo Health")
    header_line2 = (pdf_cfg.get("header_line2") or "").strip() or "Waste Management & Sustainability Services"
    c.drawString(2 * cm, H - 1.7 * cm, header_line1)
    c.setFont("Helvetica", 9)
    c.drawString(2 * cm, H - 2.35 * cm, header_line2)
    # Optional tax line (GSTIN etc.) — small, right below the tagline.
    tax_line = (pdf_cfg.get("tax_line") or "").strip()
    if tax_line:
        c.setFont("Helvetica", 7)
        c.drawString(2 * cm, H - 2.75 * cm, tax_line)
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
    c.drawRightString(W - 2 * cm, y - 0.5 * cm, fmt_dmy(invoice.get("date") or datetime.now(timezone.utc)))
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
            label_txt = fmt_dmy(sd) if sd else "—"
            if fs_name:
                label_txt = f"{label_txt}  ·  Field staff: {fs_name}"
            elif item.get("field_staff_id"):
                label_txt = f"{label_txt}  ·  Field staff: —"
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
    from invoice_pdf_v2 import gst_label
    c.drawString(W - 8.7 * cm, cy, gst_label(invoice))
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
    # Service / due dates (DD-MM-YYYY)
    sd = fmt_dmy(invoice.get("service_date") or invoice.get("date"))
    dd = fmt_dmy(invoice.get("due_date"))
    if invoice.get("bill_kind") == "qr_bag":
        it0 = (invoice.get("items") or [{}])[0]
        gst_mode = "incl." if invoice.get("price_includes_gst") else "excl."
        c.drawString(pst_x, pst_y - 1.05 * cm,
                     f"Challan: {invoice.get('challan_no') or '-'}  ·  Delivery: "
                     f"{fmt_dmy(invoice.get('delivery_date')) if invoice.get('delivery_date') else 'pending'}")
        c.drawString(pst_x, pst_y - 1.40 * cm,
                     f"Batch: {it0.get('batch_label') or '-'}  ·  {it0.get('waste_category') or ''} "
                     f"{(it0.get('colour_code') or '').upper()}  ·  GST {invoice.get('gst_rate') or 0:g}% {gst_mode}")
        pst_y -= 0.70 * cm
    else:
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
                 f"{tenant.get('name', 'Rescigo Health')}  ·  Generated {fmt_dmy_hm(datetime.now(timezone.utc))}")
    # Iter 138 — Tenant-configured footer line (thank-you / policy note).
    footer_text = (pdf_cfg.get("footer_text") or "").strip()
    if footer_text:
        c.setFont("Helvetica", 7)
        c.drawCentredString(W / 2, 0.65 * cm, footer_text[:180])
    contact_line = (pdf_cfg.get("contact_line") or "").strip()
    if contact_line:
        c.setFont("Helvetica", 7)
        c.drawCentredString(W / 2, 1.0 * cm, contact_line[:180])

    # ─── Iter 39 · Detailed page (opt-in via invoice['_detailed']) ─────────
    if invoice.get("_detailed"):
        c.showPage()
        _draw_detailed_page(c, invoice, tenant, customer, verify_url)

    c.showPage()
    c.save()
    return buf.getvalue()


def _draw_detailed_page(c, invoice: dict, tenant: dict, customer: dict,
                         verify_url: str) -> None:
    """Second-page detailed invoice layout: SR context, assigned staff,
    GPS/address, package breakdown, QR bags, chain of custody, and audit
    trail. Attached to the base invoice PDF when the caller sets
    `invoice['_detailed'] = True` and pre-populates `_sr` and `_qr_bags`.

    All blocks fail gracefully — if the source data isn't present the
    section is skipped rather than throwing.
    """
    W, H = A4

    # ── Header ──
    c.setFillColor(PRIMARY)
    c.rect(0, H - 3 * cm, W, 3 * cm, fill=1, stroke=0)
    c.setFillColor(white)
    c.setFont("Helvetica-Bold", 18)
    c.drawString(2 * cm, H - 1.7 * cm, "DETAILED INVOICE")
    c.setFont("Helvetica", 9)
    c.drawString(2 * cm, H - 2.35 * cm, "Service execution & chain-of-custody log")
    c.setFont("Helvetica-Bold", 10)
    c.drawRightString(W - 2 * cm, H - 1.7 * cm, invoice["invoice_no"])
    c.setFont("Helvetica", 8)
    c.drawRightString(W - 2 * cm, H - 2.35 * cm, f"Page 2 · {tenant.get('name', 'Rescigo Health')}")

    y = H - 4 * cm

    def _section(title: str, y_pos: float) -> float:
        c.setFillColor(MUTED)
        c.setFont("Helvetica-Bold", 8)
        c.drawString(2 * cm, y_pos, title.upper())
        c.setStrokeColor(BORDER)
        c.setLineWidth(0.4)
        c.line(2 * cm, y_pos - 0.15 * cm, W - 2 * cm, y_pos - 0.15 * cm)
        return y_pos - 0.6 * cm

    def _kv(label: str, value, y_pos: float, x_col: float = 2 * cm,
             width: float = 8.5 * cm) -> float:
        c.setFillColor(MUTED)
        c.setFont("Helvetica", 7)
        c.drawString(x_col, y_pos, label.upper())
        c.setFillColor(black)
        c.setFont("Helvetica", 9)
        text = str(value) if value not in (None, "", []) else "—"
        # Truncate to keep rows single-line — detailed columns are wide enough
        max_chars = int(width / 0.14)
        if len(text) > max_chars:
            text = text[:max_chars - 1] + "…"
        c.drawString(x_col, y_pos - 0.35 * cm, text)
        return y_pos - 0.9 * cm

    # ── Customer + SR block (two columns) ──
    y = _section("Customer & service request", y)
    left_y = right_y = y
    left_y = _kv("Customer", customer.get("name", ""), left_y)
    left_y = _kv("Phone", customer.get("phone", ""), left_y)
    left_y = _kv("Address", customer.get("address", "") or invoice.get("customer", {}).get("address", ""), left_y, width=8 * cm)
    left_y = _kv("House / Landmark", " / ".join([str(customer.get("house_no") or "—"), str(customer.get("house_name") or "—"), str(customer.get("landmark") or "—")]), left_y, width=8 * cm)
    left_y = _kv("LSGD / Ward", f"{customer.get('lsgd_name') or customer.get('lsgd_id') or '—'} / {customer.get('ward_name') or customer.get('ward_id') or '—'}", left_y, width=8 * cm)
    left_y = _kv("Haritha Mithram ID", customer.get("haritha_mithram_id"), left_y)
    left_y = _kv("Customer code", customer.get("customer_code"), left_y)

    sr = invoice.get("_sr") or {}
    pkg = invoice.get("_package") or {}
    right_col = W / 2 + 0.5 * cm
    right_y = _kv("Invoice number", invoice.get("invoice_no"), right_y, x_col=right_col)
    right_y = _kv("Invoice date", fmt_dmy(invoice.get("date")), right_y, x_col=right_col)
    right_y = _kv("Due date", fmt_dmy(invoice.get("due_date")), right_y, x_col=right_col)
    right_y = _kv("Service date", fmt_dmy(invoice.get("service_date")), right_y, x_col=right_col)
    right_y = _kv("Service request", sr.get("request_no") or invoice.get("service_request_id") or "— (manual invoice)", right_y, x_col=right_col)
    right_y = _kv("Package", sr.get("package_name") or pkg.get("name") or "—", right_y, x_col=right_col)
    _sched_date = sr.get("scheduled_date")
    right_y = _kv("Scheduled", f"{fmt_dmy(_sched_date) if _sched_date else '—'} {sr.get('scheduled_slot') or ''}".strip(), right_y, x_col=right_col)
    right_y = _kv("Completed at", fmt_dmy_hm(sr.get("completed_at") or invoice.get("service_completed_at")), right_y, x_col=right_col)

    y = min(left_y, right_y) - 0.2 * cm

    # ── Staff & vehicle ──
    y = _section("Service execution", y)
    lc_y = rc_y = y
    lc_y = _kv("Assigned staff", sr.get("assigned_staff_name") or invoice.get("field_staff_name") or "—", lc_y)
    lc_y = _kv("Assigned by (office)", invoice.get("assigned_by_name") or "—", lc_y)
    lc_y = _kv("Completed by (field)", invoice.get("field_staff_name") or sr.get("assigned_staff_name") or "—", lc_y)
    rc_y = _kv("Vehicle", sr.get("assigned_vehicle_no") or invoice.get("field_vehicle_no") or "—", rc_y, x_col=right_col)
    rc_y = _kv("Collection team", sr.get("collection_team_id") or "—", rc_y, x_col=right_col)
    rc_y = _kv("Source", invoice.get("source", "—"), rc_y, x_col=right_col)
    y = min(lc_y, rc_y) - 0.2 * cm

    # ── GPS ──
    # Iter 52 — show BOTH the customer's saved GPS pin and the actual
    # point-of-collection GPS captured by the field staff, plus tap-to-
    # open Google Maps URLs for each so office / govt reviewers can
    # verify locations manually. Also compute the drift between the two
    # so tampering / wrong-house pickups are auditable at a glance.
    gps = invoice.get("field_gps") or (sr.get("field_gps") if sr else {}) or {}
    cust_lat = customer.get("latitude")
    cust_lng = customer.get("longitude")

    def _maps_url(lat, lng):
        try:
            return f"https://www.google.com/maps?q={float(lat)},{float(lng)}"
        except (TypeError, ValueError):
            return None

    def _haversine_m(a_lat, a_lng, b_lat, b_lng):
        try:
            import math
            R = 6371000.0
            p1 = math.radians(float(a_lat)); p2 = math.radians(float(b_lat))
            dp = math.radians(float(b_lat) - float(a_lat))
            dl = math.radians(float(b_lng) - float(a_lng))
            h = (math.sin(dp / 2) ** 2
                 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2)
            return round(2 * R * math.asin(math.sqrt(h)))
        except (TypeError, ValueError):
            return None

    y = _section("GPS verification · customer pin vs. point of collection", y)

    # Sub-header row for column titles
    c.setFillColor(MUTED); c.setFont("Helvetica-Bold", 7)
    c.drawString(2 * cm, y, "CUSTOMER SAVED LOCATION")
    c.drawString(right_col, y, "POINT OF COLLECTION (FIELD-STAFF GPS)")
    y -= 0.55 * cm

    lc_y = rc_y = y

    # ── LEFT column: customer's saved pin ──
    if cust_lat is not None and cust_lng is not None:
        lc_y = _kv("Latitude", cust_lat, lc_y)
        lc_y = _kv("Longitude", cust_lng, lc_y)
        cust_url = _maps_url(cust_lat, cust_lng)
        if cust_url:
            # Underline + link the URL so office staff can click
            c.setFillColor(PRIMARY); c.setFont("Helvetica", 7)
            c.drawString(2 * cm, lc_y, "MAP LINK")
            c.setFillColor(PRIMARY)
            c.setFont("Helvetica-Oblique", 8)
            c.drawString(2 * cm, lc_y - 0.35 * cm, cust_url[:70])
            c.linkURL(cust_url, (2 * cm, lc_y - 0.5 * cm, 2 * cm + 9 * cm, lc_y - 0.05 * cm),
                       relative=0, thickness=0)
            lc_y -= 0.9 * cm
        if customer.get("gps_captured_at"):
            lc_y = _kv("Pin captured", fmt_dmy_hm(customer.get("gps_captured_at")), lc_y)
    else:
        c.setFillColor(MUTED); c.setFont("Helvetica-Oblique", 8)
        c.drawString(2 * cm, lc_y, "No saved GPS pin on file.")
        lc_y -= 0.5 * cm

    # ── RIGHT column: field-staff point-of-collection ──
    if gps.get("latitude") is not None:
        rc_y = _kv("Latitude", gps.get("latitude"), rc_y, x_col=right_col)
        rc_y = _kv("Longitude", gps.get("longitude"), rc_y, x_col=right_col)
        rc_y = _kv("Accuracy", f"±{gps.get('accuracy')} m" if gps.get("accuracy") else "—", rc_y, x_col=right_col)
        coll_url = _maps_url(gps.get("latitude"), gps.get("longitude"))
        if coll_url:
            c.setFillColor(PRIMARY); c.setFont("Helvetica", 7)
            c.drawString(right_col, rc_y, "MAP LINK")
            c.setFillColor(PRIMARY); c.setFont("Helvetica-Oblique", 8)
            c.drawString(right_col, rc_y - 0.35 * cm, coll_url[:70])
            c.linkURL(coll_url,
                       (right_col, rc_y - 0.5 * cm, right_col + 9 * cm, rc_y - 0.05 * cm),
                       relative=0, thickness=0)
            rc_y -= 0.9 * cm
        rc_y = _kv("Captured", fmt_dmy_hm(gps.get("captured_at")), rc_y, x_col=right_col)
    else:
        c.setFillColor(MUTED); c.setFont("Helvetica-Oblique", 8)
        c.drawString(right_col, rc_y,
                     "GPS not captured — invoice created without a field pickup.")
        rc_y -= 0.5 * cm

    y = min(lc_y, rc_y) - 0.2 * cm

    # Reverse-geocoded address (spans full width)
    if gps.get("address"):
        c.setFillColor(black)
        y = _kv("Reverse-geocoded address (collection)", gps["address"], y, width=17 * cm)

    # Drift check + side-by-side Maps link
    if (cust_lat is not None and cust_lng is not None
            and gps.get("latitude") is not None):
        drift = _haversine_m(cust_lat, cust_lng,
                              gps["latitude"], gps["longitude"])
        if drift is not None:
            drift_color = CHANGED_GREEN if drift <= 50 else ACCENT
            c.setFillColor(MUTED); c.setFont("Helvetica-Bold", 7)
            c.drawString(2 * cm, y, "DRIFT (CUSTOMER PIN → COLLECTION)")
            c.setFillColor(drift_color); c.setFont("Helvetica-Bold", 9)
            drift_txt = f"{drift} m" + ("  ✓ within 50 m" if drift <= 50 else "  ⚠ verify")
            c.drawString(2 * cm, y - 0.35 * cm, drift_txt)
            c.setFillColor(black)
            y -= 0.9 * cm
            # Full-width directions URL — text and clickable link both
            # visible so office / govt reviewers can copy-paste the URL
            # into any browser to eyeball both pins on the same map.
            try:
                dir_url = (
                    f"https://www.google.com/maps/dir/?api=1"
                    f"&origin={float(cust_lat)},{float(cust_lng)}"
                    f"&destination={float(gps['latitude'])},{float(gps['longitude'])}"
                )
                c.setFillColor(MUTED); c.setFont("Helvetica-Bold", 7)
                c.drawString(2 * cm, y,
                             "DIRECTIONS URL · CUSTOMER PIN ↔ POINT OF COLLECTION")
                c.setFillColor(PRIMARY); c.setFont("Helvetica-Oblique", 8)
                # Draw the URL text so users can copy it manually
                url_display = dir_url if len(dir_url) <= 105 else dir_url[:104] + "…"
                c.drawString(2 * cm, y - 0.4 * cm, url_display)
                # Overlay clickable hotspot spanning the URL text width
                c.linkURL(dir_url,
                           (2 * cm, y - 0.55 * cm, W - 2 * cm, y - 0.1 * cm),
                           relative=0, thickness=0)
                c.setFillColor(black)
                y -= 1.0 * cm
            except (TypeError, ValueError):
                pass

    # Iter 64 — bag-delivery invoices: render a second directions URL
    # from the customer's saved pin → the actual delivery point (where
    # the field staff handed the bags over). Purely informational; the
    # existing collection-drift block above still fires for regular
    # pickup invoices.
    dgps = invoice.get("delivery_gps") or {}
    if (dgps.get("latitude") is not None and dgps.get("longitude") is not None
            and cust_lat is not None and cust_lng is not None):
        y = _section(
            "Bag delivery · directions from customer pin → drop point", y,
        )
        try:
            dir_url = (
                f"https://www.google.com/maps/dir/?api=1"
                f"&origin={float(cust_lat)},{float(cust_lng)}"
                f"&destination={float(dgps['latitude'])},{float(dgps['longitude'])}"
            )
            drift = _haversine_m(cust_lat, cust_lng,
                                   dgps["latitude"], dgps["longitude"])
            if drift is not None:
                c.setFillColor(MUTED); c.setFont("Helvetica-Bold", 7)
                c.drawString(2 * cm, y, "DRIFT (CUSTOMER PIN → DROP POINT)")
                col = CHANGED_GREEN if drift <= 50 else ACCENT
                c.setFillColor(col); c.setFont("Helvetica-Bold", 9)
                dtxt = f"{drift} m" + ("  ✓ within 50 m" if drift <= 50 else "  ⚠ verify")
                c.drawString(2 * cm, y - 0.35 * cm, dtxt)
                y -= 0.9 * cm
            c.setFillColor(MUTED); c.setFont("Helvetica-Bold", 7)
            c.drawString(2 * cm, y, "DIRECTIONS URL · CUSTOMER PIN → DROP POINT")
            c.setFillColor(PRIMARY); c.setFont("Helvetica-Oblique", 8)
            url_display = dir_url if len(dir_url) <= 105 else dir_url[:104] + "…"
            c.drawString(2 * cm, y - 0.4 * cm, url_display)
            c.linkURL(dir_url,
                       (2 * cm, y - 0.55 * cm, W - 2 * cm, y - 0.1 * cm),
                       relative=0, thickness=0)
            c.setFillColor(black); y -= 0.9 * cm
            if dgps.get("signed_by_name"):
                c.setFillColor(MUTED); c.setFont("Helvetica", 8)
                c.drawString(2 * cm, y,
                              f"Received by: {dgps['signed_by_name']}"
                              f"  ({dgps.get('signed_by_relation') or 'customer'})")
                c.setFillColor(black); y -= 0.5 * cm
        except (TypeError, ValueError):
            pass

    # ── Weight & charges ──
    y = _section("Weight & charges", y)
    items = invoice.get("items") or []
    # Iter 48 — Draft-edit diff. If the invoice was edited by office
    # staff, compare each waste line's qty against the pre-edit snapshot
    # and paint the row in green. Also expose a small footer note that
    # names who edited & verified.
    pre_edit = invoice.get("pre_edit_items") or []
    pre_qty_by_key: dict = {}
    for pi in pre_edit:
        key = pi.get("waste_type_id") or pi.get("label") or pi.get("description")
        if key is not None:
            try:
                pre_qty_by_key[key] = float(pi.get("qty_kg") or pi.get("qty") or 0)
            except (TypeError, ValueError):
                pass
    edited = bool(invoice.get("edited_at"))

    c.setFillColor(BG); c.rect(2 * cm, y - 0.35 * cm, W - 4 * cm, 0.4 * cm, fill=1, stroke=0)
    c.setFillColor(MUTED); c.setFont("Helvetica-Bold", 7)
    c.drawString(2.1 * cm, y - 0.25 * cm, "DESCRIPTION")
    c.drawRightString(W - 6.5 * cm, y - 0.25 * cm, "QTY")
    c.drawRightString(W - 4.2 * cm, y - 0.25 * cm, "RATE")
    c.drawRightString(W - 2.1 * cm, y - 0.25 * cm, "AMOUNT")
    y -= 0.6 * cm
    c.setFont("Helvetica", 8)
    for it in items[:14]:
        label = it.get("label") or it.get("description") or it.get("name") or "Item"
        qty = it.get("qty") if it.get("qty") is not None else it.get("quantity")
        # Detect edit — was this row's qty changed from the field submission?
        key = it.get("waste_type_id") or it.get("label") or it.get("description")
        row_changed = False
        if edited and key is not None and key in pre_qty_by_key:
            try:
                cur_qty = float(it.get("qty_kg") or it.get("qty") or it.get("quantity") or 0)
                if abs(cur_qty - pre_qty_by_key[key]) > 0.001:
                    row_changed = True
            except (TypeError, ValueError):
                pass
        c.setFillColor(CHANGED_GREEN if row_changed else black)
        qty_txt = str(qty) if qty is not None else "—"
        if row_changed and key in pre_qty_by_key:
            qty_txt = f"{qty_txt}  (was {pre_qty_by_key[key]:.2f})"
        c.drawString(2.1 * cm, y, str(label)[:60])
        c.drawRightString(W - 6.5 * cm, y, qty_txt)
        c.drawRightString(W - 4.2 * cm, y, f"Rs.{float(it.get('rate') or 0):.2f}")
        c.drawRightString(W - 2.1 * cm, y, f"Rs.{float(it.get('amount') or 0):.2f}")
        y -= 0.35 * cm
    c.setFillColor(black)
    # Draft-edit stamp line — who edited + who verified.
    if edited or invoice.get("verified_by_name"):
        c.setFillColor(CHANGED_GREEN); c.setFont("Helvetica-Oblique", 7)
        stamp_bits = []
        if invoice.get("edited_by_name"):
            stamp_bits.append(f"Edited by {invoice['edited_by_name']} · {fmt_dmy_hm(invoice.get('edited_at'))}")
        if invoice.get("verified_by_name"):
            stamp_bits.append(f"Verified by {invoice['verified_by_name']} · {fmt_dmy_hm(invoice.get('verified_at'))}")
        c.drawString(2.1 * cm, y, "  ·  ".join(stamp_bits)[:120])
        y -= 0.35 * cm
        c.setFillColor(black)
    y -= 0.3 * cm

    # ── Financial summary — always render, always tallies ──
    y = _section("Financial summary", y)
    lc_y = rc_y = y
    lc_y = _kv("Subtotal", f"Rs.{float(invoice.get('subtotal') or 0):.2f}", lc_y)
    from invoice_pdf_v2 import gst_groups
    _gg = gst_groups(invoice)
    lc_y = _kv("GST rate", (" / ".join(f"{g['rate']:g}%" for g in _gg) if _gg else f"{invoice.get('gst_rate', 0)}%"), lc_y)
    lc_y = _kv("GST amount", f"Rs.{float(invoice.get('gst_amount') or 0):.2f}", lc_y)
    rc_y = _kv("Total", f"Rs.{float(invoice.get('total') or 0):.2f}", rc_y, x_col=right_col)
    if float(invoice.get("prepaid_amount") or 0) > 0:
        rc_y = _kv("Prepaid at booking", f"Rs.{float(invoice['prepaid_amount']):.2f} · "
                   f"{invoice.get('prepaid_payment_id') or '-'}", rc_y, x_col=right_col)
        rc_y = _kv("Balance due", f"Rs.{0 if invoice.get('payment_status') == 'paid' else float(invoice.get('balance_due') or 0):.2f}",
                   rc_y, x_col=right_col)
    rc_y = _kv("Payment status", (invoice.get("payment_status") or "—").upper(), rc_y, x_col=right_col)
    rc_y = _kv("Payment method", (invoice.get("payment_method") or "—"), rc_y, x_col=right_col)
    if invoice.get("payment_txn_no"):
        rc_y = _kv("Transaction #", invoice["payment_txn_no"], rc_y, x_col=right_col)
    if invoice.get("manual_flag") in (True, "True", "true"):
        lc_y = _kv("Manual invoice", "Yes — created without a field pickup", lc_y, width=8 * cm)
    if invoice.get("ebill_url"):
        lc_y = _kv("e-Bill URL", invoice["ebill_url"], lc_y, width=17 * cm)
    y = min(lc_y, rc_y) - 0.2 * cm

    # ── QR bag block · tabular ──
    qr_bags = invoice.get("_qr_bags") or []
    bag_codes = invoice.get("field_bag_codes") or []
    # Iter 51 — force a page break BEFORE the chain-of-custody block so
    # the QR-bag table, chain path and audit trail always render on a
    # fresh page (they were getting clipped by the signature/footer
    # band when page 2 was dense). The continuation page reprints a
    # compact header + footer so it looks like a proper page 3.
    c.showPage()
    c.setFillColor(PRIMARY)
    c.rect(0, H - 3 * cm, W, 3 * cm, fill=1, stroke=0)
    c.setFillColor(white)
    c.setFont("Helvetica-Bold", 18)
    c.drawString(2 * cm, H - 1.7 * cm, "DETAILED INVOICE")
    c.setFont("Helvetica", 9)
    c.drawString(2 * cm, H - 2.35 * cm, "Chain of custody · QR bags · audit trail")
    c.setFont("Helvetica-Bold", 10)
    c.drawRightString(W - 2 * cm, H - 1.7 * cm, invoice["invoice_no"])
    c.setFont("Helvetica", 8)
    c.drawRightString(W - 2 * cm, H - 2.35 * cm,
                       f"Page 3 · {tenant.get('name', 'Rescigo Health')}")
    y = H - 4 * cm
    y = _section("QR-coded bags · chain of custody", y)
    if qr_bags:
        c.setFillColor(black); c.setFont("Helvetica", 8)
        c.drawString(2 * cm, y, f"Bags used: {len(qr_bags)}  ·  Type: {invoice.get('field_bag_type') or '—'}")
        y -= 0.4 * cm
        # Column layout — matches the on-portal table shown to office staff
        cols = [
            ("#",         2.00 * cm, 0.6 * cm),
            ("QR code",   2.60 * cm, 4.4 * cm),
            ("Category",  7.00 * cm, 3.6 * cm),
            ("Waste",    10.60 * cm, 3.4 * cm),
            ("Weight",   14.00 * cm, 2.0 * cm),
            ("Status",   16.00 * cm, 3.0 * cm),
        ]
        # Header row
        c.setFillColor(BG); c.rect(2 * cm, y - 0.32 * cm, 17 * cm, 0.4 * cm, fill=1, stroke=0)
        c.setFillColor(PRIMARY); c.setFont("Helvetica-Bold", 7)
        for label, cx, _cw in cols:
            c.drawString(cx, y - 0.2 * cm, label.upper())
        y -= 0.5 * cm
        c.setFillColor(black); c.setFont("Helvetica", 7)
        MAX_ROWS = 20
        for i, bag in enumerate(qr_bags[:MAX_ROWS]):
            wt = bag.get("collected_weight_kg") or bag.get("weight_kg") or 0
            row = [
                str(i + 1),
                str(bag.get("qr_code", "—")),
                (bag.get("waste_category") or bag.get("color") or "—")[:18],
                (bag.get("waste_name") or bag.get("bag_type") or "—")[:18],
                f"{float(wt):.2f} kg" if wt else "—",
                (bag.get("status") or "—")[:14],
            ]
            for val, (_lbl, cx, _cw) in zip(row, cols):
                c.drawString(cx, y - 0.2 * cm, val)
            c.setStrokeColor(BORDER); c.setLineWidth(0.25)
            c.line(2 * cm, y - 0.32 * cm, 19 * cm, y - 0.32 * cm)
            y -= 0.35 * cm
        if len(qr_bags) > MAX_ROWS:
            c.setFillColor(MUTED); c.setFont("Helvetica-Oblique", 7)
            c.drawString(2 * cm, y, f"+ {len(qr_bags) - MAX_ROWS} more bags (full list in the web portal)")
            y -= 0.35 * cm
    elif bag_codes:
        c.setFillColor(black); c.setFont("Helvetica", 8)
        c.drawString(2 * cm, y, f"Bag codes ({len(bag_codes)}): {', '.join(bag_codes[:12])}")
        y -= 0.4 * cm
    else:
        c.setFillColor(MUTED); c.setFont("Helvetica-Oblique", 8)
        c.drawString(2 * cm, y, "QR bags used: No")
        y -= 0.4 * cm

    # Chain-of-custody path
    y = _section("Chain of custody", y)
    coc = " → ".join([
        "Customer",
        sr.get("assigned_staff_name") or "Field staff",
        f"Vehicle {sr.get('assigned_vehicle_no')}" if sr.get("assigned_vehicle_no") else "Vehicle",
        "Godown",
        "Disposal agency",
    ])
    c.setFillColor(black); c.setFont("Helvetica", 8)
    c.drawString(2 * cm, y, coc[:110])
    y -= 0.6 * cm

    # ── Audit trail ──
    y = _section("Audit trail", y)
    entries = []
    def _add(label, actor_name, when):
        if actor_name or when:
            entries.append((label, actor_name or "—", fmt_dmy_hm(when)))
    _add("Created by",       invoice.get("created_by_name"),       invoice.get("created_at"))
    _add("Field submission", invoice.get("field_staff_name"),      invoice.get("field_submitted_at"))
    # Iter 48 — surface office edit + verification actors explicitly.
    _add("Edited by (office)", invoice.get("edited_by_name"),       invoice.get("edited_at"))
    _add("Verified by (office)", invoice.get("verified_by_name"),   invoice.get("verified_at"))
    _add("Approved (finalised)", invoice.get("finalized_by_name"), invoice.get("finalized_at"))
    _add("Rejected by",      invoice.get("rejected_by_name"),      invoice.get("rejected_at"))
    _add("Payment received", invoice.get("payment_verified_by"),   invoice.get("paid_at"))
    _add("Last edited by",   invoice.get("last_edited_by_name"),   invoice.get("last_edited_at"))
    c.setFillColor(black); c.setFont("Helvetica", 8)
    for label, actor, when in entries[:9]:
        c.drawString(2 * cm, y, f"{label:24s} {actor:30s} {when}"[:110])
        y -= 0.32 * cm
    if not entries:
        c.setFillColor(MUTED); c.setFont("Helvetica-Oblique", 8)
        c.drawString(2 * cm, y, "No audit events recorded yet.")
        y -= 0.32 * cm

    # ── Signature block ──
    y_sig = 3 * cm
    c.setFillColor(MUTED); c.setFont("Helvetica", 7)
    c.line(2 * cm, y_sig, 8 * cm, y_sig)
    c.line(W - 8 * cm, y_sig, W - 2 * cm, y_sig)
    c.drawString(2 * cm, y_sig - 0.35 * cm, "Customer signature")
    c.drawRightString(W - 2 * cm, y_sig - 0.35 * cm, "Field staff signature")

    # Footer bar
    c.setFillColor(PRIMARY)
    c.rect(0, 0, W, 0.6 * cm, fill=1, stroke=0)
    c.setFillColor(white); c.setFont("Helvetica", 7)
    c.drawString(2 * cm, 0.2 * cm,
                 f"Detailed invoice · {tenant.get('name', 'Rescigo Health')} · verify at {verify_url}")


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
                 f"{fmt_dmy_hm(datetime.now(timezone.utc))}")

    c.showPage()
    c.save()
    return buf.getvalue()


# ─────────────────────────────────────────────────────────────
# Iter 138 — Thermal receipt (80mm) renderer
# ─────────────────────────────────────────────────────────────
# 80mm-wide continuous roll — height grows with content up to a cap.
# Used for field-staff hand-outs, retail counter printers etc. Uses
# ReportLab canvas primitives only (no external deps) so it stays
# consistent with the A4/A5 pipeline.

def generate_invoice_thermal_pdf(invoice: dict, tenant: dict, customer: dict,
                                    verify_url: str,
                                    pdf_cfg: Optional[dict] = None) -> bytes:
    pdf_cfg = pdf_cfg or {}
    # Thermal roll: 80mm wide, dynamic height (cap at 400mm to keep it a
    # single PDF page — the printer will feed as needed).
    from reportlab.lib.units import mm as _mm
    W = 80 * _mm
    LM = 3 * _mm         # left margin
    RM = 3 * _mm         # right margin
    inner = W - LM - RM

    # Precompute approximate content height so we don't waste paper.
    charges = [it for it in (invoice.get("items") or [])
               if (it.get("transaction_type") or "").upper() != "PAY"
               and not it.get("section_header")
               and not it.get("package_quota_summary")]
    pays = [it for it in (invoice.get("items") or [])
            if (it.get("transaction_type") or "").upper() == "PAY"]
    line_rows = max(1, len(charges) + len(pays))
    est = 60 * _mm + (line_rows * 5 * _mm)
    H = min(400 * _mm, max(140 * _mm, est))

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(W, H))
    y = H - 4 * _mm

    def line(text, font="Helvetica", size=8, bold=False, right=False, center=False):
        nonlocal y
        c.setFont("Helvetica-Bold" if bold else font, size)
        if center:
            c.drawCentredString(W / 2, y, text)
        elif right:
            c.drawRightString(W - RM, y, text)
        else:
            c.drawString(LM, y, text)
        y -= size * 0.42 * _mm

    def hr(dash=False):
        nonlocal y
        y -= 1 * _mm
        c.setStrokeColorRGB(0.3, 0.3, 0.3)
        c.setLineWidth(0.4)
        if dash:
            c.setDash(1.5, 1.5)
        else:
            c.setDash()
        c.line(LM, y, W - RM, y)
        c.setDash()
        y -= 2.5 * _mm

    def gap(mm_val=1.5):
        nonlocal y
        y -= mm_val * _mm

    # Header ─────────────────────────────────────
    header_line1 = (pdf_cfg.get("header_line1") or "").strip() or tenant.get("name", "Rescigo Health")
    header_line2 = (pdf_cfg.get("header_line2") or "").strip()
    line(header_line1[:32], size=11, bold=True, center=True)
    if header_line2:
        line(header_line2[:40], size=7, center=True)
    tax_line_txt = (pdf_cfg.get("tax_line") or "").strip()
    if tax_line_txt:
        line(tax_line_txt[:40], size=6, center=True)
    address_line = (pdf_cfg.get("address_line") or "").strip()
    if address_line:
        line(address_line[:40], size=6, center=True)
    hr()

    # Invoice meta
    line("TAX INVOICE", size=8, bold=True, center=True)
    gap()
    line(f"No: {invoice.get('invoice_no', '')}", size=7)
    inv_date = invoice.get("date") or datetime.now(timezone.utc)
    line(f"Date: {fmt_dmy(inv_date)}", size=7)
    if invoice.get("customer", {}).get("name"):
        line(f"Bill to: {invoice['customer']['name'][:32]}", size=7)
    if customer.get("phone"):
        line(f"Phone: {customer['phone']}", size=7)
    hr(dash=True)

    # Charges table ─────────────────────────────
    line("Description", size=7, bold=True)
    gap(0.5)
    for it in charges:
        if not it.get("amount"):
            continue
        label = (it.get("label") or "").strip()
        # Wrap long labels across two lines if needed.
        if len(label) > 34:
            line(label[:34], size=7)
            label = label[34:68]
        if label:
            line(label, size=7)
        qty = it.get("qty") or ""
        rate = it.get("rate")
        amt = float(it.get("amount") or 0)
        detail = ""
        if qty and rate:
            detail = f"{qty} × ₹{rate}"
        elif qty:
            detail = f"{qty}"
        c.setFont("Helvetica", 7)
        c.drawString(LM + 2 * _mm, y, detail)
        c.drawRightString(W - RM, y, f"₹{amt:.2f}")
        y -= 7 * 0.42 * _mm
    hr(dash=True)

    # Totals
    subtotal = float(invoice.get("subtotal") or 0)
    gst_amount = float(invoice.get("gst_amount") or 0)
    total = float(invoice.get("total") or 0)
    balance_due = invoice.get("balance_due", total)

    def kv(k, v, bold=False, size=7):
        nonlocal y
        c.setFont("Helvetica-Bold" if bold else "Helvetica", size)
        c.drawString(LM, y, k)
        c.drawRightString(W - RM, y, v)
        y -= size * 0.42 * _mm

    kv("Subtotal", f"₹{subtotal:.2f}")
    if gst_amount:
        kv("GST", f"₹{gst_amount:.2f}")
    if pays:
        pay_total = sum(abs(float(p.get("amount") or 0)) for p in pays)
        kv("Payments", f"−₹{pay_total:.2f}")
    prepaid_amt = float(invoice.get("prepaid_amount") or 0)
    if prepaid_amt:
        kv("Invoice total", f"₹{total:.2f}")
        kv("Prepaid", f"−₹{prepaid_amt:.2f}")
        if invoice.get("prepaid_payment_id"):
            kv("  Ref", str(invoice["prepaid_payment_id"])[:24], size=6)
    hr()
    due_now = 0.0 if invoice.get("payment_status") == "paid" else float(
        balance_due if balance_due is not None else total)
    kv("TOTAL DUE", f"₹{due_now:.2f}", bold=True, size=9)
    gap(2)

    # Footer / QR / thanks ─────────────────────
    if pdf_cfg.get("show_qr", True):
        try:
            qr = qrcode.QRCode(version=1, border=1, box_size=3)
            qr.add_data(verify_url)
            qr.make(fit=True)
            img = qr.make_image(fill_color="black", back_color="white")
            qr_buf = io.BytesIO()
            img.save(qr_buf, format="PNG")
            qr_buf.seek(0)
            from reportlab.lib.utils import ImageReader
            qr_size = 22 * _mm
            c.drawImage(ImageReader(qr_buf), (W - qr_size) / 2, y - qr_size,
                        qr_size, qr_size)
            y -= (qr_size + 2 * _mm)
            c.setFont("Helvetica", 6)
            c.drawCentredString(W / 2, y, "Scan to verify")
            y -= 3 * _mm
        except Exception:  # noqa: BLE001
            pass

    footer_txt = (pdf_cfg.get("footer_text") or "Thank you for your business.").strip()
    if footer_txt:
        line(footer_txt[:44], size=7, bold=True, center=True)
    contact = (pdf_cfg.get("contact_line") or "").strip()
    if contact:
        line(contact[:44], size=6, center=True)

    c.showPage()
    c.save()
    return buf.getvalue()

