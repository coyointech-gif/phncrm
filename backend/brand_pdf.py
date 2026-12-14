"""Co-branded PDFs: Rescigo Health + partner logo header, or partner logo with a Powered-by-Rescigo footer."""
import asyncio
import io
import os
from reportlab.lib import colors
from reportlab.lib.units import cm
from reportlab.lib.utils import ImageReader
from core import db
from storage import get_object

ASSETS = os.path.join(os.path.dirname(__file__), "assets")
RESCIGO_LOGO = os.path.join(ASSETS, "rescigo-logo.png")
RESCIGO_MARK = os.path.join(ASSETS, "rescigo-mark-256.png")
RED = colors.HexColor("#B91C1C")


async def get_brand(partner_id: str) -> dict:
    p = await db.service_partners.find_one({"id": partner_id}, {"_id": 0, "name": 1, "business_name": 1, "logo_path": 1, "branding_mode": 1,
                                                                "address": 1, "phone": 1, "gst_no": 1}) or {}
    logo = None
    if p.get("logo_path"):
        try:
            logo = (await asyncio.to_thread(get_object, p["logo_path"]))[0]
        except Exception:  # noqa: BLE001 — missing logo just falls back to the name
            logo = None
    return {"mode": p.get("branding_mode") or "co_brand", "name": p.get("business_name") or p.get("name") or "", "logo": logo,
            "address": p.get("address"), "phone": p.get("phone"), "gst_no": p.get("gst_no")}


def _fit(img, max_w, max_h):
    iw, ih = img.getSize()
    s = min(max_w / iw, max_h / ih)
    return iw * s, ih * s


def draw_header(c, brand, w, h, top=1.0 * cm):
    """Logos band at the top of a page (used for every branded page)."""
    y = h - top
    x0 = 1.6 * cm
    if brand["logo"]:
        img = ImageReader(io.BytesIO(brand["logo"]))
        bw, bh = _fit(img, 5 * cm, 1.5 * cm)
        c.drawImage(img, x0, y - bh, bw, bh, mask="auto")
    else:
        c.setFont("Helvetica-Bold", 13)
        c.setFillColor(colors.HexColor("#0B2B66"))
        c.drawString(x0, y - 0.9 * cm, brand["name"][:48])
    if brand["mode"] == "co_brand":
        img = ImageReader(RESCIGO_LOGO)
        bw, bh = _fit(img, 4 * cm, 1.5 * cm)
        c.drawImage(img, w - 1.6 * cm - bw, y - bh, bw, bh, mask="auto")
    c.setStrokeColor(RED)
    c.setLineWidth(1.5)
    c.line(1.6 * cm, y - 1.75 * cm, w - 1.6 * cm, y - 1.75 * cm)


def draw_footer(c, brand, w, page=None):
    c.setFillColor(colors.HexColor("#6B7280"))
    c.setFont("Helvetica", 7.5)
    if brand["mode"] == "partner_footer":
        img = ImageReader(RESCIGO_MARK)
        c.drawImage(img, 1.6 * cm, 0.55 * cm, 0.5 * cm, 0.5 * cm, mask="auto")
        c.drawString(2.25 * cm, 0.72 * cm, "Powered by Rescigo Health  ·  Verify at rescigo.health")
    else:
        c.drawString(1.6 * cm, 0.72 * cm, f"{brand['name']} in partnership with Rescigo Health  ·  rescigo.health")
    c.drawRightString(w - 1.6 * cm, 0.72 * cm, f"Page {page or c.getPageNumber()}")


def page_cb(brand):
    def cb(c, doc):
        w, h = doc.pagesize
        c.saveState()
        draw_header(c, brand, w, h)
        draw_footer(c, brand, w)
        c.restoreState()
    return cb


HEADER_SPACE = 3.0 * cm


def stamp_report(src: bytes, mime: str, brand: dict, cover_lines: list) -> bytes:
    """Branded cover page + original report pages with a branded footer strip."""
    from pypdf import PdfReader, PdfWriter
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    w, h = A4
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    draw_header(c, brand, w, h)
    y = h - HEADER_SPACE - 0.6 * cm
    for i, (txt, bold) in enumerate(cover_lines):
        c.setFont("Helvetica-Bold" if bold else "Helvetica", 14 if i == 0 else 10)
        c.setFillColor(colors.HexColor("#111827"))
        c.drawString(1.6 * cm, y, str(txt)[:110])
        y -= 0.75 * cm if i == 0 else 0.55 * cm
        if y < 2.5 * cm:
            break
    draw_footer(c, brand, w)
    c.showPage()
    if mime.startswith("image/"):
        img = ImageReader(io.BytesIO(src))
        bw, bh = _fit(img, w - 3.2 * cm, h - HEADER_SPACE - 2.5 * cm)
        draw_header(c, brand, w, h)
        c.drawImage(img, (w - bw) / 2, h - HEADER_SPACE - bh, bw, bh, mask="auto")
        draw_footer(c, brand, w)
        c.showPage()
    c.save()
    out = PdfWriter()
    for pg in PdfReader(io.BytesIO(buf.getvalue())).pages:
        out.add_page(pg)
    if mime == "application/pdf":
        n = len(out.pages)
        for pg in PdfReader(io.BytesIO(src)).pages:
            n += 1
            pw, ph = float(pg.mediabox.width), float(pg.mediabox.height)
            sb = io.BytesIO()
            sc = canvas.Canvas(sb, pagesize=(pw, ph))
            sc.setFillColor(colors.white)
            sc.rect(0, 0.45 * cm, pw, 0.5 * cm, stroke=0, fill=1)
            draw_footer(sc, brand, pw, n)
            sc.save()
            pg.merge_page(PdfReader(io.BytesIO(sb.getvalue())).pages[0])
            out.add_page(pg)
    res = io.BytesIO()
    out.write(res)
    return res.getvalue()
