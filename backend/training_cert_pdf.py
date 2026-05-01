"""Premium institutional-grade certificate PDF generator.

Designed to appear as a nationally credible, court-defensible regulatory
certificate for biomedical waste training, compliance, and partner
accreditation. Landscape A4, royal-blue + gold palette, ornate security
borders, guilloche wave-line background, embossed seal aesthetic.

Uses reportlab + qrcode. No external fonts — ships with reportlab's built-in
Helvetica-family (solid government-document substitute when Times bold is
monochrome). Where premium serif is required we layer size + weight + tracking
to emulate institutional typography credibly without a proprietary font.
"""
from __future__ import annotations

import io
import logging
import math
import urllib.request

import qrcode
from reportlab.lib.colors import HexColor, Color
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

logger = logging.getLogger("training_cert_pdf")

PAGE_W, PAGE_H = landscape(A4)  # 842 x 595 pt  (297x210mm)


def _hex(c: str | None, fallback: str) -> HexColor:
    try:
        return HexColor(c or fallback)
    except Exception:  # noqa: BLE001
        return HexColor(fallback)


def _lighten(c: HexColor, factor: float) -> Color:
    """Lighten toward white by `factor` (0..1)."""
    return Color(
        c.red + (1 - c.red) * factor,
        c.green + (1 - c.green) * factor,
        c.blue + (1 - c.blue) * factor,
    )


def _fetch_image_bytes(url: str) -> bytes | None:
    if not url:
        return None
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=6) as resp:
            return resp.read()
    except Exception:  # noqa: BLE001
        logger.debug("Could not fetch image: %s", url, exc_info=True)
        return None


def _draw_image_from_url_or_placeholder(c: canvas.Canvas, url: str, x: float,
                                          y: float, w: float, h: float,
                                          stroke: HexColor,
                                          label: str = "") -> None:
    if url:
        data = _fetch_image_bytes(url)
        if data:
            try:
                from reportlab.lib.utils import ImageReader
                img = ImageReader(io.BytesIO(data))
                c.drawImage(img, x, y, w, h, preserveAspectRatio=True,
                            anchor="c", mask="auto")
                return
            except Exception:  # noqa: BLE001
                pass
    # Fallback — circular placeholder with label
    c.setStrokeColor(stroke)
    c.setFillColor(_lighten(stroke, 0.92))
    c.setLineWidth(0.8)
    cx, cy = x + w / 2, y + h / 2
    r = min(w, h) / 2
    c.circle(cx, cy, r, stroke=1, fill=1)
    c.setFillColor(stroke)
    c.setFont("Helvetica-Bold", 7)
    c.drawCentredString(cx, cy - 2, label.upper()[:14])


# --------------------------- Decorative draw primitives ---------------------------
def _draw_security_borders(c: canvas.Canvas, blue: HexColor, gold: HexColor):
    """Thick ornate outer border + fine inner decorative line + corner rosettes."""
    margin = 14
    c.setStrokeColor(blue)
    c.setLineWidth(6.5)
    c.rect(margin, margin, PAGE_W - 2 * margin, PAGE_H - 2 * margin)

    # Gold inner line
    g = margin + 7
    c.setStrokeColor(gold)
    c.setLineWidth(1.1)
    c.rect(g, g, PAGE_W - 2 * g, PAGE_H - 2 * g)

    # Fine outer micro-line
    m2 = margin - 4
    c.setStrokeColor(blue)
    c.setLineWidth(0.4)
    c.rect(m2, m2, PAGE_W - 2 * m2, PAGE_H - 2 * m2)

    # Repeating anti-counterfeit geometric pattern along inner border
    c.setStrokeColor(gold)
    c.setLineWidth(0.35)
    step = 6
    inner_top = PAGE_H - g
    inner_bot = g
    for x in range(int(g + step), int(PAGE_W - g), step):
        c.line(x, inner_top, x + 3, inner_top - 3)
        c.line(x, inner_bot, x + 3, inner_bot + 3)
    for y in range(int(g + step), int(PAGE_H - g), step):
        c.line(g, y, g + 3, y - 3)
        c.line(PAGE_W - g, y, PAGE_W - g - 3, y - 3)


def _draw_corner_seals(c: canvas.Canvas, blue: HexColor, gold: HexColor):
    """Symmetrical ornamental corner rosettes — suggest premium seal craftsmanship."""
    corners = [(38, PAGE_H - 38), (PAGE_W - 38, PAGE_H - 38),
               (38, 38), (PAGE_W - 38, 38)]
    for cx, cy in corners:
        c.setStrokeColor(gold)
        c.setLineWidth(0.9)
        for r in (14, 10, 6):
            c.circle(cx, cy, r, stroke=1, fill=0)
        # radial spokes
        for i in range(12):
            a = i * math.pi / 6
            c.line(cx + 6 * math.cos(a), cy + 6 * math.sin(a),
                   cx + 14 * math.cos(a), cy + 14 * math.sin(a))
        c.setFillColor(blue)
        c.circle(cx, cy, 2, stroke=0, fill=1)


def _draw_guilloche_background(c: canvas.Canvas, blue: HexColor):
    """Subtle wave-line security pattern behind the body text."""
    c.saveState()
    pale = Color(blue.red, blue.green, blue.blue, alpha=0.045)
    c.setStrokeColor(pale)
    c.setLineWidth(0.4)
    for i in range(0, 46):
        y = 50 + i * 11
        path = c.beginPath()
        path.moveTo(32, y)
        for x in range(40, int(PAGE_W - 30), 6):
            path.lineTo(x, y + 4 * math.sin((x + i * 30) * 0.08))
        c.drawPath(path)
    c.restoreState()


def _draw_ornamental_divider(c: canvas.Canvas, y: float, gold: HexColor):
    """Gold centerline ornament above/below the main title."""
    cx = PAGE_W / 2
    c.setStrokeColor(gold)
    c.setLineWidth(0.8)
    # Center diamond
    c.lines([(cx - 60, y, cx - 6, y), (cx + 6, y, cx + 60, y)])
    c.setFillColor(gold)
    p = c.beginPath()
    p.moveTo(cx, y + 3.5)
    p.lineTo(cx - 3.5, y)
    p.lineTo(cx, y - 3.5)
    p.lineTo(cx + 3.5, y)
    p.close()
    c.drawPath(p, stroke=0, fill=1)
    # Terminal dots
    c.circle(cx - 66, y, 1.4, stroke=0, fill=1)
    c.circle(cx + 66, y, 1.4, stroke=0, fill=1)


def _draw_qr(c: canvas.Canvas, url: str, x: float, y: float, size: float,
             blue: HexColor):
    if not url:
        return
    q = qrcode.QRCode(version=None, error_correction=qrcode.constants.ERROR_CORRECT_M,
                      box_size=10, border=0)
    q.add_data(url)
    q.make(fit=True)
    matrix = q.modules
    if not matrix:
        return
    n = len(matrix)
    cell = size / n
    c.setFillColor(blue)
    for i, row in enumerate(matrix):
        for j, cell_on in enumerate(row):
            if cell_on:
                c.rect(x + j * cell, y + (n - 1 - i) * cell, cell, cell,
                       stroke=0, fill=1)


# --------------------------- Public API ---------------------------
def generate_certificate_pdf(cert: dict, design: dict) -> bytes:
    """Render the certificate PDF and return raw bytes."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=landscape(A4))
    c.setTitle(f"Certificate {cert.get('certificate_no')}")

    blue = _hex(design.get("primary_color"), "#0B2B66")
    gold = _hex(design.get("gold_accent_color"), "#C9A227")
    ivory = Color(0.985, 0.975, 0.945)

    # Page background — ivory with subtle texture
    c.setFillColor(ivory)
    c.rect(0, 0, PAGE_W, PAGE_H, stroke=0, fill=1)

    _draw_guilloche_background(c, blue)
    _draw_security_borders(c, blue, gold)
    _draw_corner_seals(c, blue, gold)

    cert_no = cert.get("certificate_no", "")

    # Header logos
    logo_y = PAGE_H - 88
    _draw_image_from_url_or_placeholder(
        c, design.get("brand_logo_url") or "", 52, logo_y - 10, 70, 56, blue,
        label=(design.get("issuing_authority") or "Brand"),
    )
    _draw_image_from_url_or_placeholder(
        c, design.get("authority_seal_url") or "",
        PAGE_W / 2 - 35, logo_y - 10, 70, 56, gold,
        label="Authority Seal",
    )
    # Partner logos top-right (smaller)
    _draw_image_from_url_or_placeholder(
        c, design.get("partner_logo_1_url") or "",
        PAGE_W - 150, logo_y + 6, 40, 40, blue, label="Partner 1",
    )
    _draw_image_from_url_or_placeholder(
        c, design.get("partner_logo_2_url") or "",
        PAGE_W - 100, logo_y + 6, 40, 40, blue, label="Partner 2",
    )

    # Issuing authority text under center seal
    auth_name = design.get("issuing_authority") or "RESCIGO HEALTH"
    accred = design.get("accreditation_subtitle") or ""
    c.setFillColor(blue)
    c.setFont("Helvetica-Bold", 9)
    c.drawCentredString(PAGE_W / 2, logo_y - 25, auth_name.upper())
    if accred:
        c.setFillColor(Color(0, 0, 0, alpha=0.7))
        c.setFont("Helvetica", 7.5)
        c.drawCentredString(PAGE_W / 2, logo_y - 36, accred)

    # Main title — large serif feel
    title_by_type = {
        "customer": design.get("title_customer") or "CERTIFICATE OF TRAINING",
        "staff": design.get("title_staff") or "CERTIFICATE OF COMPLIANCE",
        "government": design.get("title_govt") or "CERTIFICATE OF ACCREDITATION",
        "partner": design.get("title_partner") or "CERTIFICATE OF ACCREDITATION",
        "franchise": design.get("title_franchise") or "CERTIFICATE OF AUTHORIZATION",
    }
    title = title_by_type.get(cert.get("cert_type"), "CERTIFICATE")
    title_y = PAGE_H - 210
    _draw_ornamental_divider(c, title_y + 38, gold)
    c.setFillColor(blue)
    c.setFont("Helvetica-Bold", 30)
    c.drawCentredString(PAGE_W / 2, title_y, title)
    _draw_ornamental_divider(c, title_y - 16, gold)

    # "This is to certify that" line
    c.setFillColor(Color(0, 0, 0, alpha=0.75))
    c.setFont("Helvetica-Oblique", 12)
    c.drawCentredString(PAGE_W / 2, title_y - 46, "This is to certify that")

    # Recipient name — the hero text
    recipient = cert.get("recipient_name") or ""
    c.setFillColor(blue)
    c.setFont("Helvetica-Bold", 28)
    c.drawCentredString(PAGE_W / 2, title_y - 82, recipient)
    # Underline (gold)
    c.setStrokeColor(gold)
    c.setLineWidth(0.8)
    w = c.stringWidth(recipient, "Helvetica-Bold", 28)
    c.line(PAGE_W / 2 - max(w, 200) / 2, title_y - 88,
           PAGE_W / 2 + max(w, 200) / 2, title_y - 88)

    # Description paragraph
    course = cert.get("course_name") or ""
    desc_lines = []
    if cert.get("cert_type") in ("customer", "staff", "government"):
        if course:
            desc_lines.append(
                "has successfully completed the programme")
            desc_lines.append(f"\u201C{course}\u201D")
        desc_lines.append(
            "and has demonstrated the requisite competence in biomedical waste")
        desc_lines.append(
            "management, safe handling, segregation, and regulatory compliance.")
    elif cert.get("cert_type") == "partner":
        desc_lines.append(
            "is hereby recognised as an accredited training and compliance")
        desc_lines.append(
            "partner in the national biomedical waste management ecosystem.")
    elif cert.get("cert_type") == "franchise":
        desc_lines.append(
            "is authorised to operate as a franchise partner under the")
        desc_lines.append(
            "regulatory framework of biomedical waste handling and disposal.")

    c.setFillColor(Color(0, 0, 0, alpha=0.82))
    y = title_y - 118
    for i, ln in enumerate(desc_lines):
        if ln.startswith("\u201C"):
            c.setFont("Helvetica-BoldOblique", 13)
        else:
            c.setFont("Helvetica", 11.5)
        c.drawCentredString(PAGE_W / 2, y - i * 15, ln)

    # Certificate number — centered, placed ABOVE the legal statement
    # Layout (bottom-up):
    #   footer (date/sig/QR) at y≈55
    #   legal line 2 at y=82
    #   legal line 1 at y=92
    #   cert number value at y=110
    #   cert "No." label at y=121
    #   gold ornament divider at y=130
    cert_no = cert_no  # from earlier assignment
    if cert_no:
        cx = PAGE_W / 2
        # Tiny gold ornamental divider above the label
        c.setStrokeColor(gold)
        c.setLineWidth(0.6)
        c.line(cx - 40, 130, cx - 6, 130)
        c.line(cx + 6, 130, cx + 40, 130)
        c.setFillColor(gold)
        c.circle(cx, 130, 1.3, stroke=0, fill=1)
        # Label
        c.setFillColor(gold)
        c.setFont("Helvetica", 6.5)
        c.drawCentredString(cx, 121, "CERTIFICATE No.")
        # Number
        c.setFillColor(blue)
        c.setFont("Helvetica-Bold", 10.5)
        c.drawCentredString(cx, 110, cert_no)

    # Legal statement — small italic, 2 lines, narrower column so line wraps cleanly
    legal = (design.get("legal_statement") or "").strip()
    if legal:
        c.setFillColor(Color(0, 0, 0, alpha=0.58))
        c.setFont("Helvetica-Oblique", 7.5)
        # Force 2-line wrap by targeting roughly half the statement width per line.
        # max_width is narrower than before (was PAGE_W-180; now 440pt ≈ 155mm)
        # so long statements wrap earlier into 2 balanced lines.
        max_width = 440.0
        words = legal.split()
        line1, line2 = [], []
        cur = line1
        for w in words:
            trial = (" ".join(cur + [w])) if cur else w
            if cur is line1 and c.stringWidth(trial, "Helvetica-Oblique", 7.5) > max_width:
                cur = line2
            cur.append(w)
        c.drawCentredString(PAGE_W / 2, 92, " ".join(line1))
        if line2:
            c.drawCentredString(PAGE_W / 2, 82, " ".join(line2))

    # Footer row: Issue/valid-until | Signature | QR
    footer_y = 55
    # Issued & valid
    c.setFillColor(blue)
    c.setFont("Helvetica-Bold", 8)
    c.drawString(72, footer_y + 18, "DATE OF ISSUE")
    c.drawString(72, footer_y, "VALID UNTIL")
    c.setFillColor(Color(0, 0, 0, alpha=0.82))
    c.setFont("Helvetica", 9.5)
    issued = (cert.get("issued_at") or "")[:10]
    valid_until = cert.get("valid_until") or ""
    c.drawString(165, footer_y + 18, issued)
    c.drawString(165, footer_y, valid_until)

    # Signature block — center
    sig_x = PAGE_W / 2
    if design.get("signature_image_url"):
        _draw_image_from_url_or_placeholder(
            c, design["signature_image_url"],
            sig_x - 55, footer_y + 8, 110, 32, blue, label="Signature",
        )
    c.setStrokeColor(blue)
    c.setLineWidth(0.7)
    c.line(sig_x - 70, footer_y + 4, sig_x + 70, footer_y + 4)
    c.setFillColor(blue)
    c.setFont("Helvetica-Bold", 9)
    c.drawCentredString(sig_x, footer_y - 8,
                        (design.get("signature_name") or "Authorised Signatory").upper())
    if design.get("signature_title"):
        c.setFillColor(Color(0, 0, 0, alpha=0.65))
        c.setFont("Helvetica", 7.5)
        c.drawCentredString(sig_x, footer_y - 18, design["signature_title"])

    # QR code — bottom-right
    verify_url = cert.get("verify_url") or ""
    qr_size = 64
    qr_x = PAGE_W - 72 - qr_size
    qr_y = footer_y - 6
    _draw_qr(c, verify_url, qr_x, qr_y, qr_size, blue)
    c.setFillColor(blue)
    c.setFont("Helvetica-Bold", 7)
    c.drawRightString(PAGE_W - 72, qr_y - 10, "SCAN TO VERIFY")
    c.setFillColor(Color(0, 0, 0, alpha=0.58))
    c.setFont("Helvetica", 6.5)
    c.drawRightString(PAGE_W - 72, qr_y - 19, verify_url[:72])

    c.showPage()
    c.save()
    return buf.getvalue()
