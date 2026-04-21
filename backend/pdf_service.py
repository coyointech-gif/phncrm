"""PDF invoice generation — Rescigo green-branded template with GST and QR."""
import io
from datetime import datetime, timezone
from reportlab.lib.pagesizes import A4
from reportlab.lib.colors import HexColor, black, white
from reportlab.lib.units import cm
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
                          verify_url: str) -> bytes:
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

    # Items header
    y = H - 7.5 * cm
    c.setFillColor(BG)
    c.rect(2 * cm, y, W - 4 * cm, 0.7 * cm, fill=1, stroke=0)
    c.setFillColor(MUTED)
    c.setFont("Helvetica-Bold", 7)
    c.drawString(2.2 * cm, y + 0.25 * cm, "DESCRIPTION")
    c.drawRightString(W - 8 * cm, y + 0.25 * cm, "QTY")
    c.drawRightString(W - 5 * cm, y + 0.25 * cm, "RATE")
    c.drawRightString(W - 2.2 * cm, y + 0.25 * cm, "AMOUNT")

    # Items
    y -= 0.35 * cm
    c.setFillColor(black)
    c.setFont("Helvetica", 10)
    for item in invoice.get("items", []):
        y -= 0.6 * cm
        if y < 5 * cm:
            c.showPage()
            y = H - 3 * cm
        c.drawString(2.2 * cm, y, str(item.get("label", ""))[:60])
        c.drawRightString(W - 8 * cm, y, str(item.get("qty", "")))
        rate = item.get("rate")
        c.drawRightString(W - 5 * cm, y, f"₹{rate:.2f}" if rate is not None else "—")
        c.drawRightString(W - 2.2 * cm, y, f"₹{item.get('amount', 0):.2f}")

    # Totals box
    y -= 1.5 * cm
    c.setStrokeColor(BORDER)
    c.setFillColor(BG)
    c.rect(W - 9 * cm, y - 2.8 * cm, 7 * cm, 2.8 * cm, fill=1, stroke=1)
    c.setFillColor(MUTED)
    c.setFont("Helvetica", 8)
    c.drawString(W - 8.7 * cm, y - 0.5 * cm, "Subtotal")
    c.drawString(W - 8.7 * cm, y - 1.1 * cm, f"GST ({invoice.get('gst_rate', 0)}%)")
    c.setFillColor(black)
    c.drawRightString(W - 2.3 * cm, y - 0.5 * cm, f"₹{invoice['subtotal']:.2f}")
    c.drawRightString(W - 2.3 * cm, y - 1.1 * cm, f"₹{invoice['gst_amount']:.2f}")
    c.setStrokeColor(BORDER)
    c.line(W - 8.7 * cm, y - 1.5 * cm, W - 2.3 * cm, y - 1.5 * cm)
    c.setFillColor(PRIMARY)
    c.setFont("Helvetica-Bold", 12)
    c.drawString(W - 8.7 * cm, y - 2.2 * cm, "TOTAL")
    c.drawRightString(W - 2.3 * cm, y - 2.2 * cm, f"₹{invoice['total']:.2f}")

    # QR for verification
    _draw_qr(c, verify_url, 2 * cm, 2 * cm, 2.8 * cm)
    c.setFillColor(MUTED)
    c.setFont("Helvetica", 7)
    c.drawString(5.2 * cm, 3.9 * cm, "Scan to verify invoice")
    c.setFont("Helvetica", 7)
    c.drawString(5.2 * cm, 3.5 * cm, verify_url[:60])
    c.setFillColor(MUTED)
    c.drawString(5.2 * cm, 2.2 * cm,
                 f"Payment status: {invoice.get('payment_status', 'unpaid').upper()}  ·  "
                 f"Created by: {invoice.get('created_by_name', '-')}")
    if invoice.get("manual_flag"):
        c.setFillColor(ACCENT)
        c.setFont("Helvetica-Bold", 8)
        c.drawString(5.2 * cm, 1.8 * cm, "MANUAL INVOICE")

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
