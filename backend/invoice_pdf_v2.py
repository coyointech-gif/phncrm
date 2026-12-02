"""Iter 172 — Invoice PDF redesign, A4 only.

Inspired by the user-supplied mock: bright red accent, left red edge
stripe, big "TAX INVOICE" wordmark, structured metadata list, rounded
Bill-To card, numbered item table with nested details + red excess
amounts, and a bottom section with Amount-in-Words, UPI QR, totals,
and stamp/attribution badges.

Iter 173 fix — pagination is now iteration-based: rows draw against a
mutable y cursor and, on overflow, we call `c.showPage()` and redraw
just the top chrome (header + meta + table header). The previous
implementation recursed into `draw_invoice_v2()` and stack-overflowed
on invoices with >=27 line items.
"""
from __future__ import annotations

import base64
import io
from datetime import datetime, timezone
from typing import Optional

import qrcode
from reportlab.lib.colors import HexColor, black, white
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import cm
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas


# ── palette ────────────────────────────────────────────────────────────
RED       = HexColor("#E42020")
RED_SOFT  = HexColor("#FCE7E7")
RED_INK   = HexColor("#B31A1A")
INK       = HexColor("#1A1A1A")
MUTED     = HexColor("#6B6963")
BORDER    = HexColor("#E5E2D9")
BG_SOFT   = HexColor("#FAF9F5")
DIVIDER   = HexColor("#F0ECE3")
GREEN_OK  = HexColor("#2D5A27")


# ── date helpers ───────────────────────────────────────────────────────
def _dmy(value) -> str:
    if not value:
        return "—"
    if isinstance(value, datetime):
        return value.strftime("%d-%m-%Y")
    s = str(value)
    try:
        if len(s) >= 10 and s[4] == "-" and s[7] == "-":
            return f"{s[8:10]}-{s[5:7]}-{s[0:4]}"
    except (IndexError, TypeError):
        pass
    return s


def _dmy_hm(value) -> str:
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


def _rupee(n: float) -> str:
    try:
        return f"{float(n):,.2f}"
    except (TypeError, ValueError):
        return "0.00"


def _qr_image(text: str) -> io.BytesIO:
    qr = qrcode.QRCode(version=1, border=1, box_size=6)
    qr.add_data(text); qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    buf = io.BytesIO(); img.save(buf, format="PNG"); buf.seek(0)
    return buf


def _wrap(text: str, max_chars: int) -> list[str]:
    if not text:
        return []
    words = text.split()
    lines: list[str] = []
    cur = ""
    for w in words:
        if len(cur) + len(w) + 1 <= max_chars:
            cur = (cur + " " + w).strip()
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


# ── column coords (constants used across page-frame + row draw) ────────
_W, _H = A4
COL_HASH_X = 1.6 * cm
COL_DESC_X = 2.4 * cm
COL_QTY_X  = _W - 8.5 * cm
COL_RATE_X = _W - 5.4 * cm
COL_AMT_X  = _W - 1.6 * cm
TABLE_TOP_FIRST = _H - 10.2 * cm   # with BILL TO
TABLE_TOP_CONT  = _H - 5.0 * cm    # continuation page (no BILL TO)
BOTTOM_LIMIT    = 5.7 * cm          # rows must not drop below this
BOTTOM_LIMIT_CONT = 1.7 * cm        # on continuation, we don't draw
                                    # amount-in-words / totals; rows
                                    # can flow down to the footer bar.


# ── frame drawing helpers ──────────────────────────────────────────────
def _draw_top_chrome(c: canvas.Canvas, invoice: dict, tenant: dict,
                      customer: dict, pdf_cfg: dict,
                      continuation: bool = False) -> float:
    """Draw left stripe, header wordmark, meta list, (Bill-To on p1
    only), and the item-table header. Returns the initial `y` for
    drawing rows."""
    W, H = A4
    # Left red stripe
    c.setFillColor(RED); c.rect(0, 0, 0.35 * cm, H, fill=1, stroke=0)

    # ── Header (logo · wordmark  |  TAX INVOICE · metadata list) ──────
    header_line1 = (pdf_cfg.get("header_line1") or "").strip() \
        or tenant.get("name") or "Rescigo Health"
    header_line2 = (pdf_cfg.get("header_line2") or "").strip() \
        or "Health & Hygiene Services"
    tile_x, tile_y = 1.6 * cm, H - 3.1 * cm
    tile_w, tile_h = 1.7 * cm, 1.7 * cm
    c.setFillColor(RED)
    c.roundRect(tile_x, tile_y, tile_w, tile_h, 0.35 * cm, fill=1, stroke=0)
    c.setFillColor(white); c.setFont("Helvetica-Bold", 22)
    c.drawCentredString(tile_x + tile_w / 2, tile_y + 0.45 * cm, "R")
    c.setFillColor(INK); c.setFont("Helvetica-Bold", 20)
    c.drawString(tile_x + tile_w + 0.4 * cm, tile_y + 0.95 * cm, header_line1)
    c.setFillColor(MUTED); c.setFont("Helvetica", 8)
    c.drawString(tile_x + tile_w + 0.4 * cm, tile_y + 0.35 * cm,
                  header_line2.upper())

    c.setFillColor(RED); c.setFont("Helvetica-Bold", 28)
    c.drawRightString(W - 1.6 * cm, H - 1.9 * cm, "INVOICE")
    inv_w = c.stringWidth("INVOICE", "Helvetica-Bold", 28)
    c.setFillColor(INK)
    c.drawRightString(W - 1.6 * cm - inv_w - 0.25 * cm, H - 1.9 * cm, "TAX")

    # Metadata list — full on page 1, compact 1-line strip on continuation
    if continuation:
        c.setFillColor(MUTED); c.setFont("Helvetica", 8.5)
        c.drawRightString(W - 1.6 * cm, H - 3.2 * cm,
                           f"Invoice No.:  {invoice.get('invoice_no', '-')}"
                           f"   ·   Date:  {_dmy(invoice.get('date'))}")
        # Continuation table starts higher because meta is 1 line
        table_top = H - 4.0 * cm
        # Table header ─────────────────────────────────────────────
        c.setFillColor(BG_SOFT)
        c.rect(1.6 * cm, table_top - 0.65 * cm, W - 3.2 * cm, 0.65 * cm,
                fill=1, stroke=0)
        c.setStrokeColor(BORDER); c.setLineWidth(0.4)
        c.line(1.6 * cm, table_top - 0.65 * cm,
                W - 1.6 * cm, table_top - 0.65 * cm)
        c.setFillColor(MUTED); c.setFont("Helvetica-Bold", 8)
        c.drawString(COL_HASH_X + 0.2 * cm, table_top - 0.42 * cm, "#")
        c.drawString(COL_DESC_X, table_top - 0.42 * cm,
                      "SERVICE / PACKAGE & DETAILS  (continued)")
        c.drawRightString(COL_QTY_X, table_top - 0.42 * cm, "WEIGHT / QTY")
        c.drawRightString(COL_RATE_X, table_top - 0.42 * cm, "RATE (Rs)")
        c.drawRightString(COL_AMT_X, table_top - 0.42 * cm, "AMOUNT (Rs)")
        return table_top - 0.65 * cm

    # ── Page 1 · full meta list ──────────────────────────────────────
    meta_x = W - 8.6 * cm
    val_x  = W - 4.6 * cm
    meta_y = [H - 3.0 * cm]
    def _meta(label, value, pill=False, pill_bg=RED_SOFT, pill_ink=RED_INK,
               value_color=INK, value_bold=False):
        c.setFillColor(MUTED); c.setFont("Helvetica", 8.5)
        c.drawString(meta_x, meta_y[0], label)
        c.drawString(val_x - 0.5 * cm, meta_y[0], ":")
        if pill:
            pw = c.stringWidth(value, "Helvetica-Bold", 8.5) + 0.5 * cm
            c.setFillColor(pill_bg)
            c.roundRect(val_x - 0.15 * cm, meta_y[0] - 0.15 * cm,
                         pw, 0.55 * cm, 0.28 * cm, fill=1, stroke=0)
            c.setFillColor(pill_ink); c.setFont("Helvetica-Bold", 8.5)
            c.drawString(val_x + 0.1 * cm, meta_y[0], value)
        else:
            c.setFillColor(value_color)
            c.setFont("Helvetica-Bold" if value_bold else "Helvetica", 9)
            c.drawString(val_x, meta_y[0], value)
        meta_y[0] -= 0.55 * cm

    _meta("Invoice No.", invoice.get("invoice_no", "-"),
           value_color=RED, value_bold=True)
    _meta("Invoice Date", _dmy(invoice.get("date")))
    _meta("Service Date",
           _dmy(invoice.get("service_date") or invoice.get("date")))
    _meta("Due Date", _dmy(invoice.get("due_date") or invoice.get("date")))
    is_paid = (invoice.get("payment_status") or "").lower() == "paid"
    _meta("Payment Status", "PAID" if is_paid else "UNPAID", pill=True,
           pill_bg=(HexColor("#DCEEDC") if is_paid else RED_SOFT),
           pill_ink=(GREEN_OK if is_paid else RED_INK))

    # ── Bill-To card (page 1 only) ────────────────────────────────────
    if not continuation:
        bt_y_top = H - 6.5 * cm; bt_h = 3.0 * cm
        c.setStrokeColor(BORDER); c.setLineWidth(0.6); c.setFillColor(BG_SOFT)
        c.roundRect(1.6 * cm, bt_y_top - bt_h, W - 3.2 * cm, bt_h,
                     0.25 * cm, fill=1, stroke=1)
        ic_x, ic_y = 2.1 * cm, bt_y_top - 0.85 * cm
        c.setFillColor(RED)
        c.circle(ic_x + 0.3 * cm, ic_y + 0.05 * cm, 0.28 * cm, fill=1, stroke=0)
        c.setFillColor(white); c.setFont("Helvetica-Bold", 10)
        c.drawCentredString(ic_x + 0.3 * cm, ic_y - 0.03 * cm, "B")
        c.setFillColor(RED); c.setFont("Helvetica-Bold", 9)
        c.drawString(ic_x + 0.9 * cm, ic_y, "BILL TO")
        c.setFillColor(INK); c.setFont("Helvetica-Bold", 15)
        c.drawString(2.1 * cm, bt_y_top - 1.55 * cm,
                      (customer.get("name") or invoice.get("customer", {})
                        .get("name") or "-")[:60])
        ph = customer.get("phone") or ""
        if ph:
            c.setFillColor(RED)
            c.circle(2.25 * cm, bt_y_top - 2.05 * cm, 0.14 * cm,
                     fill=1, stroke=0)
            c.setFillColor(MUTED); c.setFont("Helvetica", 9)
            c.drawString(2.55 * cm, bt_y_top - 2.1 * cm, ph)
        addr = customer.get("address") or ""
        if addr:
            c.setFillColor(RED)
            c.circle(2.25 * cm, bt_y_top - 2.55 * cm, 0.14 * cm,
                     fill=1, stroke=0)
            c.setFillColor(MUTED); c.setFont("Helvetica", 9)
            for i, ln in enumerate(_wrap(addr, 80)[:2]):
                c.drawString(2.55 * cm, bt_y_top - 2.6 * cm - i * 0.4 * cm, ln)

    # ── Table header (page 1 only — continuation already drew its own) ──
    table_top = TABLE_TOP_FIRST
    c.setFillColor(BG_SOFT)
    c.rect(1.6 * cm, table_top - 0.65 * cm, W - 3.2 * cm, 0.65 * cm,
            fill=1, stroke=0)
    c.setStrokeColor(BORDER); c.setLineWidth(0.4)
    c.line(1.6 * cm, table_top - 0.65 * cm,
            W - 1.6 * cm, table_top - 0.65 * cm)
    c.setFillColor(MUTED); c.setFont("Helvetica-Bold", 8)
    c.drawString(COL_HASH_X + 0.2 * cm, table_top - 0.42 * cm, "#")
    c.drawString(COL_DESC_X, table_top - 0.42 * cm,
                  "SERVICE / PACKAGE & DETAILS")
    c.drawRightString(COL_QTY_X, table_top - 0.42 * cm, "WEIGHT / QTY")
    c.drawRightString(COL_RATE_X, table_top - 0.42 * cm, "RATE (Rs)")
    c.drawRightString(COL_AMT_X, table_top - 0.42 * cm, "AMOUNT (Rs)")
    return table_top - 0.65 * cm  # y for the first row


def _draw_row(c: canvas.Canvas, item: dict, row_no: int, y: float) -> float:
    """Draw one charge row; return new y after the row."""
    label = str(item.get("label") or "")
    sub_lines = ["• " + str(s) for s in (item.get("_details") or [])]
    row_h = 0.55 * cm + max(0, len(sub_lines)) * 0.35 * cm

    c.setStrokeColor(DIVIDER); c.setLineWidth(0.3)
    c.line(1.6 * cm, y - row_h, _W - 1.6 * cm, y - row_h)

    c.setFillColor(INK); c.setFont("Helvetica", 9)
    c.drawString(COL_HASH_X + 0.2 * cm, y - 0.4 * cm, str(row_no))
    is_excess = ("excess" in label.lower())
    c.setFillColor(RED if is_excess else INK)
    c.setFont("Helvetica-Bold", 9)
    c.drawString(COL_DESC_X, y - 0.4 * cm, label[:60])
    c.setFillColor(MUTED); c.setFont("Helvetica", 8)
    for i, sub in enumerate(sub_lines):
        c.drawString(COL_DESC_X, y - 0.75 * cm - i * 0.35 * cm, sub[:70])
    qty = item.get("qty") or ""
    rate = item.get("rate")
    amt = float(item.get("amount") or 0)
    c.setFillColor(INK); c.setFont("Helvetica", 9)
    c.drawRightString(COL_QTY_X, y - 0.4 * cm, str(qty))
    c.drawRightString(COL_RATE_X, y - 0.4 * cm,
                       _rupee(rate) if rate is not None else "-")
    c.setFillColor(RED if is_excess and amt > 0 else INK)
    c.setFont("Helvetica-Bold", 10 if is_excess else 9)
    c.drawRightString(COL_AMT_X, y - 0.4 * cm, _rupee(amt))
    return y - row_h


def _draw_pay_row(c: canvas.Canvas, item: dict, row_no: int, y: float) -> float:
    c.setStrokeColor(DIVIDER); c.setLineWidth(0.3)
    c.line(1.6 * cm, y - 0.55 * cm, _W - 1.6 * cm, y - 0.55 * cm)
    # Iter 173 · fix: `lstrip('PAY ')` used a char set; use removeprefix.
    label = str(item.get("label") or "")
    if label.startswith("PAY "):
        label = label[4:]
    c.setFillColor(GREEN_OK); c.setFont("Helvetica-Bold", 9)
    c.drawString(COL_HASH_X + 0.2 * cm, y - 0.4 * cm, str(row_no))
    c.drawString(COL_DESC_X, y - 0.4 * cm, ("REFUND · " + label)[:60])
    rate = item.get("rate")
    amt = abs(float(item.get("amount") or 0))
    c.drawRightString(COL_QTY_X, y - 0.4 * cm, str(item.get("qty") or ""))
    c.drawRightString(COL_RATE_X, y - 0.4 * cm,
                       _rupee(abs(rate)) if rate is not None else "-")
    c.drawRightString(COL_AMT_X, y - 0.4 * cm, "-" + _rupee(amt))
    return y - 0.55 * cm



def gst_groups(invoice: dict) -> list:
    """Group stored per-line GST breakdown by rate → taxable, CGST, SGST, total."""
    groups: dict = {}
    for b in invoice.get("gst_breakdown") or []:
        pct = float(b.get("gst_percent") or 0)
        if pct <= 0:
            continue
        g = groups.setdefault(pct, {"rate": pct, "taxable": 0.0, "gst": 0.0, "modes": set()})
        g["taxable"] += float(b.get("base") or 0)
        g["gst"] += float(b.get("gst") or 0)
        g["modes"].add(b.get("mode") or "exclusive")
    out = []
    for pct in sorted(groups):
        g = groups[pct]
        if round(g["taxable"], 2) == 0 and round(g["gst"], 2) == 0:
            continue
        paise = round(g["gst"] * 100)
        cgst = (paise + 1) // 2
        out.append({"rate": pct, "taxable": round(g["taxable"], 2), "cgst": cgst / 100,
                    "sgst": (paise - cgst) / 100, "gst": paise / 100, "modes": g["modes"]})
    return out


def gst_label(invoice: dict) -> str:
    groups = gst_groups(invoice)
    if not invoice.get("gst_breakdown"):
        return f"GST ({invoice.get('gst_rate', 0)}%)"
    if len(groups) == 1:
        return f"GST ({groups[0]['rate']:g}%)"
    return "GST (total)"


def _gst_table_height(groups: list) -> float:
    return (1.85 + 0.42 * len(groups)) * cm if groups else 0


def _draw_gst_table(c: canvas.Canvas, groups: list, y: float) -> float:
    W = _W
    x0, x1 = 1.6 * cm, W - 1.6 * cm
    cols = [x1 - 9.6 * cm, x1 - 6.6 * cm, x1 - 3.6 * cm, x1]  # right edges: taxable, cgst, sgst, total
    y -= 0.45 * cm
    c.setFillColor(RED); c.setFont("Helvetica-Bold", 8)
    c.drawString(x0, y, "GST SUMMARY")
    y -= 0.2 * cm
    c.setFillColor(BG_SOFT)
    c.rect(x0, y - 0.5 * cm, x1 - x0, 0.5 * cm, fill=1, stroke=0)
    c.setFillColor(MUTED); c.setFont("Helvetica-Bold", 7.5)
    hy = y - 0.33 * cm
    c.drawString(x0 + 0.2 * cm, hy, "GST RATE")
    for x, t in zip(cols, ("TAXABLE VALUE (Rs)", "CGST (Rs)", "SGST (Rs)", "TOTAL GST (Rs)")):
        c.drawRightString(x - 0.1 * cm, hy, t)
    y -= 0.5 * cm
    tot = {"taxable": 0.0, "cgst": 0.0, "sgst": 0.0, "gst": 0.0}
    for g in groups:
        ry = y - 0.3 * cm
        half = g["rate"] / 2
        mode = "incl." if g["modes"] == {"inclusive"} else ("excl." if g["modes"] == {"exclusive"} else "incl./excl.")
        c.setFillColor(INK); c.setFont("Helvetica-Bold", 8.5)
        c.drawString(x0 + 0.2 * cm, ry, f"{g['rate']:g}%")
        c.setFillColor(MUTED); c.setFont("Helvetica", 7)
        c.drawString(x0 + 1.3 * cm, ry, f"({half:g}% + {half:g}%, {mode})")
        c.setFillColor(INK); c.setFont("Helvetica", 8.5)
        for x, k in zip(cols, ("taxable", "cgst", "sgst", "gst")):
            c.drawRightString(x - 0.1 * cm, ry, _rupee(g[k]))
            tot[k] += g[k]
        y -= 0.42 * cm
        c.setStrokeColor(DIVIDER); c.setLineWidth(0.3)
        c.line(x0, y, x1, y)
    ry = y - 0.33 * cm
    c.setFillColor(INK); c.setFont("Helvetica-Bold", 8.5)
    c.drawString(x0 + 0.2 * cm, ry, "Total")
    for x, k in zip(cols, ("taxable", "cgst", "sgst", "gst")):
        c.drawRightString(x - 0.1 * cm, ry, _rupee(tot[k]))
    y -= 0.5 * cm
    c.setFillColor(MUTED); c.setFont("Helvetica-Oblique", 6.5)
    c.drawString(x0, y - 0.15 * cm, "incl. = GST already included in the item price  ·  excl. = GST added on top")
    return y - 0.3 * cm


def _draw_segment_header(c: canvas.Canvas, item: dict, y: float) -> float:
    W = _W
    band_h = 0.55 * cm
    y -= 0.15 * cm
    c.setFillColor(DIVIDER)
    c.rect(1.6 * cm, y - band_h, W - 3.2 * cm, band_h, fill=1, stroke=0)
    sd = _dmy(item.get("service_date"))
    fs = item.get("field_staff_name") or "—"
    c.setFillColor(RED)
    c.circle(2.0 * cm, y - band_h / 2 + 0.05 * cm, 0.15 * cm, fill=1, stroke=0)
    c.setFillColor(INK); c.setFont("Helvetica-Bold", 9)
    c.drawString(2.35 * cm, y - band_h / 2 - 0.05 * cm, sd)
    c.setFillColor(MUTED); c.setFont("Helvetica", 9)
    c.drawString(4.3 * cm, y - band_h / 2 - 0.05 * cm,
                  f"•  Field staff: {fs}")
    return y - band_h - 0.1 * cm


def _draw_bottom_section(c: canvas.Canvas, invoice: dict, customer: dict,
                          verify_url: str, settings: dict,
                          pdf_cfg: dict) -> None:
    """Draw the amount-in-words + QR card + totals card + attribution
    badges + brand footer. Called on the LAST page only."""
    W, H = A4
    settings = settings or {}
    bot_y = 5.8 * cm
    card_h = 3.3 * cm
    card_bottom = bot_y - card_h

    # AMOUNT IN WORDS
    c.setFillColor(MUTED); c.setFont("Helvetica-Bold", 8)
    c.drawString(1.6 * cm, bot_y + 1.6 * cm, "AMOUNT IN WORDS")
    words = ""
    try:
        from num_to_words import amount_in_words
        net_total = float(invoice.get("total", 0) or 0)
        words = amount_in_words(abs(net_total))
    except Exception:
        pass
    c.setFillColor(INK); c.setFont("Helvetica-Bold", 12)
    for i, line in enumerate(_wrap(words, 45)[:2]):
        c.drawString(1.6 * cm, bot_y + 1.1 * cm - i * 0.5 * cm, line)

    # QR card
    qr_card_x = 1.6 * cm; qr_card_y = card_bottom
    qr_card_w = 9.0 * cm; qr_card_h = card_h
    c.setStrokeColor(BORDER); c.setFillColor(BG_SOFT)
    c.roundRect(qr_card_x, qr_card_y, qr_card_w, qr_card_h, 0.25 * cm,
                 fill=1, stroke=1)
    upi_qr = settings.get("upi_qr_image")
    qr_x = qr_card_x + 0.4 * cm; qr_y = qr_card_y + 0.4 * cm
    qr_size = 2.2 * cm
    try:
        if upi_qr:
            data = upi_qr
            if "," in data and data.startswith("data:"):
                data = data.split(",", 1)[1]
            img_bytes = base64.b64decode(data)
            c.drawImage(ImageReader(io.BytesIO(img_bytes)),
                         qr_x, qr_y, qr_size, qr_size,
                         preserveAspectRatio=True, mask='auto')
        else:
            c.drawImage(ImageReader(_qr_image(verify_url)),
                         qr_x, qr_y, qr_size, qr_size)
    except Exception:
        c.drawImage(ImageReader(_qr_image(verify_url)),
                     qr_x, qr_y, qr_size, qr_size)
    c.setFillColor(RED); c.setFont("Helvetica-Bold", 7.5)
    c.drawString(qr_x, qr_y + qr_size + 0.15 * cm, "SCAN TO PAY")

    lb_x = qr_card_x + 3.2 * cm
    c.setFillColor(MUTED); c.setFont("Helvetica", 8)
    c.drawString(lb_x, qr_card_y + qr_card_h - 0.7 * cm, "UPI ID")
    c.setFillColor(INK); c.setFont("Helvetica-Bold", 10)
    c.drawString(lb_x, qr_card_y + qr_card_h - 1.15 * cm,
                  settings.get("upi_id") or "-")
    c.setFillColor(MUTED); c.setFont("Helvetica", 8)
    c.drawString(lb_x, qr_card_y + qr_card_h - 1.75 * cm, "PAYMENT STATUS")
    is_paid = (invoice.get("payment_status") or "").lower() == "paid"
    prepaid_amt = float(invoice.get("prepaid_amount") or 0)
    wallet_amt = float(invoice.get("wallet_paid_amount") or 0)
    pill_txt = "PAID" if is_paid else ("PARTIALLY PAID" if prepaid_amt > 0 or wallet_amt > 0 else "UNPAID")
    pill_w = c.stringWidth(pill_txt, "Helvetica-Bold", 8) + 0.6 * cm
    pill_bg = HexColor("#DCEEDC") if is_paid else RED_SOFT
    pill_ink = GREEN_OK if is_paid else RED_INK
    c.setFillColor(pill_bg)
    c.roundRect(lb_x, qr_card_y + qr_card_h - 2.35 * cm, pill_w, 0.55 * cm,
                 0.28 * cm, fill=1, stroke=0)
    c.setFillColor(pill_ink); c.setFont("Helvetica-Bold", 8)
    c.drawString(lb_x + 0.28 * cm,
                  qr_card_y + qr_card_h - 2.2 * cm, pill_txt)

    # Totals card
    net_total = float(invoice.get("total", 0) or 0)
    pay_total = round(sum(abs(float(it.get("amount") or 0))
                           for it in invoice.get("items", [])
                           if (it.get("transaction_type") or "").upper() == "PAY"), 2)
    tot_x = W - 8.0 * cm; tot_y = card_bottom
    tot_w = 6.4 * cm; tot_h = card_h
    c.setStrokeColor(BORDER); c.setFillColor(BG_SOFT)
    c.roundRect(tot_x, tot_y, tot_w, tot_h, 0.25 * cm, fill=1, stroke=1)
    prepaid_mode = prepaid_amt > 0 or wallet_amt > 0
    step = (0.34 if prepaid_amt > 0 and wallet_amt > 0 else 0.4) * cm if prepaid_mode else 0.5 * cm
    ty = [tot_y + tot_h - (0.5 if prepaid_mode else 0.7) * cm]
    def _row(label, value, val_color=INK, sep=True):
        c.setFillColor(MUTED); c.setFont("Helvetica", 9)
        c.drawString(tot_x + 0.4 * cm, ty[0], label)
        c.setFillColor(val_color); c.setFont("Helvetica-Bold", 10)
        c.drawRightString(tot_x + tot_w - 0.4 * cm, ty[0],
                           f"Rs {_rupee(value)}")
        ty[0] -= step
        if sep:
            c.setStrokeColor(DIVIDER); c.setLineWidth(0.3)
            c.line(tot_x + 0.4 * cm, ty[0] + 0.2 * cm,
                    tot_x + tot_w - 0.4 * cm, ty[0] + 0.2 * cm)
    _row("Subtotal", invoice.get("subtotal", 0))
    if pay_total > 0:
        _row("Refund", -pay_total, val_color=GREEN_OK)
    if prepaid_mode:
        # Iter 258 · prepaid (Pay & Book) settlement · wallet part-payments
        _row(gst_label(invoice), invoice.get("gst_amount", 0))
        _row("Invoice total", net_total)
        if prepaid_amt > 0:
            _row("Prepaid at booking", -prepaid_amt, val_color=GREEN_OK, sep=False)
            c.setFillColor(MUTED); c.setFont("Helvetica", 6.5)
            pid = invoice.get("prepaid_payment_id") or "-"
            c.drawString(tot_x + 0.4 * cm, ty[0] + 0.05 * cm,
                         f"{_dmy(invoice.get('prepaid_paid_at'))} · {pid}"[:48])
            ty[0] -= 0.25 * cm
        if wallet_amt > 0:
            _row("Paid from wallet", -wallet_amt, val_color=GREEN_OK, sep=False)
        bal = 0.0 if is_paid else float(invoice.get("balance_due")
                                        if invoice.get("balance_due") is not None
                                        else max(net_total - prepaid_amt - wallet_amt, 0))
        c.setFillColor(MUTED); c.setFont("Helvetica-Bold", 8)
        c.drawString(tot_x + 0.4 * cm, ty[0], "BALANCE DUE" if bal > 0 else "FULLY PAID")
        ty[0] -= 0.5 * cm
        c.setFillColor(RED if bal > 0 else GREEN_OK); c.setFont("Helvetica-Bold", 15)
        c.drawRightString(tot_x + tot_w - 0.4 * cm, ty[0], f"Rs {_rupee(bal)}")
    else:
        _row(gst_label(invoice),
              invoice.get("gst_amount", 0), sep=False)
        ty[0] -= 0.15 * cm
        c.setFillColor(MUTED); c.setFont("Helvetica-Bold", 8)
        c.drawString(tot_x + 0.4 * cm, ty[0], "TOTAL PAYABLE")
        ty[0] -= 0.75 * cm
        c.setFillColor(RED); c.setFont("Helvetica-Bold", 22)
        c.drawRightString(tot_x + tot_w - 0.4 * cm, ty[0],
                           f"Rs {_rupee(abs(net_total))}")
    if is_paid and invoice.get("paid_at"):
        c.setFillColor(MUTED); c.setFont("Helvetica", 6.5)
        ref = invoice.get("razorpay_payment_id") or invoice.get("payment_txn_no") or invoice.get("upi_txn_id") or ""
        c.drawRightString(tot_x + tot_w - 0.4 * cm, tot_y + 0.2 * cm,
                          f"Paid {_dmy(invoice.get('paid_at'))} · {(invoice.get('payment_method') or '').upper()} {ref}"[:60])

    # Attribution badges
    badge_y = 1.7 * cm; badge_h = 0.7 * cm
    c.setStrokeColor(BORDER); c.setLineWidth(0.4)
    c.line(1.6 * cm, badge_y + badge_h + 0.15 * cm,
            W - 1.6 * cm, badge_y + badge_h + 0.15 * cm)
    def _badge(x_start, label, value):
        c.setFillColor(MUTED); c.setFont("Helvetica", 7)
        c.drawString(x_start + 0.55 * cm, badge_y + badge_h - 0.15 * cm, label)
        c.setFillColor(INK); c.setFont("Helvetica-Bold", 9)
        c.drawString(x_start + 0.55 * cm, badge_y + 0.1 * cm, value[:35])
        c.setFillColor(RED_SOFT)
        c.circle(x_start + 0.2 * cm, badge_y + badge_h / 2, 0.18 * cm,
                 fill=1, stroke=0)
        c.setFillColor(RED); c.setFont("Helvetica-Bold", 8)
        c.drawCentredString(x_start + 0.2 * cm,
                             badge_y + badge_h / 2 - 0.09 * cm, "i")
    creator = invoice.get("created_by_name") or "-"
    role = invoice.get("created_by_role") or ""
    creator_disp = f"{creator}" + (f" ({role})" if role else "")
    fs_name = invoice.get("field_staff_name") or "—"
    gen_at = _dmy_hm(invoice.get("generated_at")
                       or datetime.now(timezone.utc))
    _badge(1.6 * cm, "Generated by", creator_disp)
    _badge(8.0 * cm, "Field Staff", fs_name)
    _badge(13.0 * cm, "Generated on", gen_at)
    if invoice.get("manual_flag"):
        c.setFillColor(RED_SOFT)
        c.roundRect(W - 4.2 * cm, badge_y + 0.05 * cm, 2.6 * cm, 0.6 * cm,
                     0.15 * cm, fill=1, stroke=0)
        c.setStrokeColor(RED); c.setLineWidth(0.6)
        c.roundRect(W - 4.2 * cm, badge_y + 0.05 * cm, 2.6 * cm, 0.6 * cm,
                     0.15 * cm, fill=0, stroke=1)
        c.setFillColor(RED); c.setFont("Helvetica-Bold", 8)
        c.drawCentredString(W - 2.9 * cm, badge_y + 0.28 * cm, "MANUAL INVOICE")

    # Footer bar
    header_line1 = (pdf_cfg.get("header_line1") or "").strip() \
        or "Rescigo Health"
    header_line2 = (pdf_cfg.get("header_line2") or "").strip() \
        or "Health & Hygiene Services"
    c.setStrokeColor(BORDER)
    c.line(1.6 * cm, 1.1 * cm, W - 1.6 * cm, 1.1 * cm)
    c.setFillColor(INK); c.setFont("Helvetica-Bold", 8)
    c.drawString(1.6 * cm, 0.65 * cm, header_line1)
    c.setFillColor(MUTED); c.setFont("Helvetica", 8)
    c.drawString(4.7 * cm, 0.65 * cm, "|  " + header_line2)
    contact_line = (pdf_cfg.get("contact_line") or "").strip()
    if contact_line:
        c.setFillColor(MUTED); c.setFont("Helvetica", 7.5)
        c.drawRightString(W - 1.6 * cm, 0.65 * cm, contact_line[:120])


# ── entrypoint ─────────────────────────────────────────────────────────
def draw_invoice_v2(c: canvas.Canvas,
                     invoice: dict, tenant: dict, customer: dict,
                     verify_url: str,
                     settings: Optional[dict] = None,
                     pdf_cfg: Optional[dict] = None) -> None:
    """Render the invoice onto `c`. Caller is responsible for
    `showPage()` / `save()`. Handles multi-page pagination via
    iteration (no recursion)."""
    pdf_cfg = pdf_cfg or {}
    settings = settings or {}

    y = _draw_top_chrome(c, invoice, tenant, customer, pdf_cfg,
                          continuation=False)
    limit = BOTTOM_LIMIT  # rows can't drop below this on page 1

    all_items = invoice.get("items", [])
    charge_items = [it for it in all_items
                     if (it.get("transaction_type") or "").upper() != "PAY"]
    pay_items = [it for it in all_items
                  if (it.get("transaction_type") or "").upper() == "PAY"]

    def _need_new_page(row_h: float) -> bool:
        return (y - row_h) < limit

    def _new_page():
        nonlocal y, limit
        c.showPage()
        y = _draw_top_chrome(c, invoice, tenant, customer, pdf_cfg,
                              continuation=True)
        limit = BOTTOM_LIMIT_CONT

    row_no = 0
    total_rows = len(charge_items) + len(pay_items)
    drawn_rows = 0

    for item in charge_items:
        if item.get("is_segment_header"):
            if _need_new_page(0.7 * cm):
                _new_page()
            y = _draw_segment_header(c, item, y)
            continue
        row_no += 1
        sub_lines = len(item.get("_details") or [])
        row_h = 0.55 * cm + sub_lines * 0.35 * cm
        # On the LAST charge row (no pay rows), leave enough room for the
        # bottom section on the current page. Otherwise use BOTTOM_LIMIT_CONT.
        if _need_new_page(row_h):
            _new_page()
        y = _draw_row(c, item, row_no, y)
        drawn_rows += 1

    for item in pay_items:
        row_no += 1
        if _need_new_page(0.55 * cm):
            _new_page()
        y = _draw_pay_row(c, item, row_no, y)
        drawn_rows += 1

    if total_rows == 0:
        # No items placeholder so the table doesn't look empty.
        c.setFillColor(MUTED); c.setFont("Helvetica-Oblique", 9)
        c.drawString(COL_DESC_X, y - 0.6 * cm, "No charges recorded.")

    # If the current page can't fit the bottom section, push it to a
    # fresh page — but suppress the compact-meta + table-header chrome
    # so we don't render an empty table on this tail page.
    groups = gst_groups(invoice)
    gst_h = _gst_table_height(groups)
    if y < BOTTOM_LIMIT or (groups and y - gst_h < 8.0 * cm):
        c.showPage()
        # Just the left stripe + header, no meta list / table header.
        W_, H_ = A4
        c.setFillColor(RED); c.rect(0, 0, 0.35 * cm, H_, fill=1, stroke=0)
        header_line1 = (pdf_cfg.get("header_line1") or "").strip() \
            or tenant.get("name") or "Rescigo Health"
        header_line2 = (pdf_cfg.get("header_line2") or "").strip() \
            or "Health & Hygiene Services"
        tile_x, tile_y = 1.6 * cm, H_ - 3.1 * cm
        c.setFillColor(RED)
        c.roundRect(tile_x, tile_y, 1.7 * cm, 1.7 * cm, 0.35 * cm,
                     fill=1, stroke=0)
        c.setFillColor(white); c.setFont("Helvetica-Bold", 22)
        c.drawCentredString(tile_x + 0.85 * cm, tile_y + 0.45 * cm, "R")
        c.setFillColor(INK); c.setFont("Helvetica-Bold", 20)
        c.drawString(3.7 * cm, tile_y + 0.95 * cm, header_line1)
        c.setFillColor(MUTED); c.setFont("Helvetica", 8)
        c.drawString(3.7 * cm, tile_y + 0.35 * cm, header_line2.upper())
        c.setFillColor(RED); c.setFont("Helvetica-Bold", 28)
        c.drawRightString(W_ - 1.6 * cm, H_ - 1.9 * cm, "INVOICE")
        c.setFillColor(INK)
        inv_w = c.stringWidth("INVOICE", "Helvetica-Bold", 28)
        c.drawRightString(W_ - 1.6 * cm - inv_w - 0.25 * cm,
                           H_ - 1.9 * cm, "TAX")
        c.setFillColor(MUTED); c.setFont("Helvetica", 8.5)
        c.drawRightString(W_ - 1.6 * cm, H_ - 3.2 * cm,
                           f"Invoice No.:  {invoice.get('invoice_no', '-')}")
        y = H_ - 3.8 * cm
    if groups:
        _draw_gst_table(c, groups, y)
    _draw_bottom_section(c, invoice, customer, verify_url, settings, pdf_cfg)


def generate_invoice_pdf_v2(invoice: dict, tenant: dict, customer: dict,
                              verify_url: str,
                              settings: Optional[dict] = None,
                              pdf_cfg: Optional[dict] = None) -> bytes:
    if invoice.get("bill_kind") == "qr_bag":
        dd = invoice.get("delivery_date")
        line = f"Delivery date: {_dmy(dd) if dd else 'pending'}"
        invoice = {**invoice, "items": [
            {**it, "_details": [*(it.get("_details") or []), line]} if it.get("kind") == "qr_bag" else it
            for it in invoice.get("items") or []]}
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    draw_invoice_v2(c, invoice, tenant, customer, verify_url, settings, pdf_cfg)
    c.showPage(); c.save()
    return buf.getvalue()
