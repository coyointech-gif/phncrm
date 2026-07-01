"""Registration Certificate Generator.

Workflow: Select customer → waste type(s) → collection agency → disposal
agency → template → generate PDF (with QR verification).

Templates (Phase 1): standard | municipality | cbwtf | corporate_esg.
Phase 2 will add rich-text overrides, multi-logo drag/drop, watermark
opacity, template versioning, custom templates.
"""
import io
import os
from datetime import datetime, timedelta, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from reportlab.lib.pagesizes import A4
from reportlab.lib.colors import HexColor, black, white
from reportlab.lib.units import cm
from reportlab.pdfgen import canvas
from reportlab.pdfbase.pdfmetrics import stringWidth

from core import (
    db, audit, new_id, now_iso, require_roles,
    ROLE_SUPERADMIN, ROLE_ADMIN, get_current_user,
)
from pdf_service import _draw_qr

router = APIRouter(tags=["reg-certs"])
ADMIN_DEP = require_roles(ROLE_SUPERADMIN, ROLE_ADMIN)

PRIMARY = HexColor("#0B2B66")
ACCENT = HexColor("#D91F1F")
MUTED = HexColor("#5C5A55")
BG = HexColor("#F7F6F2")

# ------------------------------------------------------------------
# Master data — waste types and template metadata
# ------------------------------------------------------------------
WASTE_TYPES = [
    "Domestic Biomedical Waste", "Biomedical Waste", "Food Waste",
    "Plastic Waste", "Dry Waste", "Wet Waste", "Paper Waste", "E-Waste",
    "Hair Waste", "Veterinary Waste", "Hazardous Waste", "Rubber Waste",
    "Metal Waste", "Glass Waste", "Textile Waste", "Organic Waste",
    "Garden Waste", "Construction & Demolition Waste", "Industrial Waste",
    "Commercial Waste", "Institutional Waste", "Healthcare Waste",
    "Sanitary Waste", "Home Healthcare Waste", "Recyclable Waste",
    "Non-Recyclable Waste", "Municipal Solid Waste", "Liquid Waste",
    "Chemical Waste", "Battery Waste", "Tyre Waste", "Used Oil Waste",
]

TEMPLATES = {
    "standard": {
        "id": "standard",
        "title": "Waste Disposal Registration Certificate",
        "subtitle": "Issued in accordance with the Solid Waste & Bio-Medical Waste Management Rules of India",
        "accent": "#0B2B66",
        "footer": "This is a computer-generated certificate. Verify authenticity via the QR code below.",
    },
    "municipality": {
        "id": "municipality",
        "title": "Waste Registration Certificate · LSGD Edition",
        "subtitle": "Government of Kerala · Local Self-Government Department",
        "accent": "#7A2E18",
        "footer": "Recognised under the Kerala Panchayati Raj / Municipality Acts. Verify via QR.",
    },
    "cbwtf": {
        "id": "cbwtf",
        "title": "BMW Disposal Registration Certificate · CBWTF Edition",
        "subtitle": "For Common Bio-Medical Waste Treatment Facility submissions · BMW Rules 2016",
        "accent": "#1B5E20",
        "footer": "Issued jointly with the CBWTF partner. Retain for CPCB / SPCB inspection audits.",
    },
    "corporate_esg": {
        "id": "corporate_esg",
        "title": "Corporate ESG Waste Compliance Certificate",
        "subtitle": "For internal ESG reporting and CSR audit trails",
        "accent": "#0D47A1",
        "footer": "Suitable for inclusion in ESG / CSR annual reports (Companies Act 2013 §135).",
    },
}


# ------------------------------------------------------------------
# Pydantic models
# ------------------------------------------------------------------
class RegCertIn(BaseModel):
    customer_id: str
    waste_types: List[str] = Field(..., min_length=1)
    collection_agency_id: str
    disposal_agency_id: str
    template_id: str = "standard"
    registration_date: str = Field(...,
                                    description="ISO YYYY-MM-DD")
    issue_date: Optional[str] = None
    valid_until: Optional[str] = None
    notes: Optional[str] = ""


# ------------------------------------------------------------------
# Numbering
# ------------------------------------------------------------------
async def _next_cert_no(tenant_id: str) -> str:
    yr = datetime.now(timezone.utc).strftime("%Y")
    doc = await db.reg_cert_sequence.find_one_and_update(
        {"tenant_id": tenant_id, "year": yr},
        {"$inc": {"seq": 1}},
        upsert=True, return_document=True,
    )
    seq = doc.get("seq", 1)
    return f"RH-WRC-{yr}-{seq:06d}"


# ------------------------------------------------------------------
# PDF renderer
# ------------------------------------------------------------------
def _wrap(c, text: str, x: float, y: float, width: float,
          leading: float, max_lines: int = 12, font: str = "Helvetica",
          font_size: int = 10):
    lines = text.split("\n")
    ln = 0
    for para in lines:
        words = para.split()
        line = ""
        for w in words:
            cand = f"{line} {w}".strip()
            if stringWidth(cand, font, font_size) > width:
                c.drawString(x, y, line)
                y -= leading; ln += 1; line = w
                if ln >= max_lines - 1:
                    return y
            else:
                line = cand
        if line:
            c.drawString(x, y, line); y -= leading; ln += 1
            if ln >= max_lines - 1:
                return y
    return y


def _render_pdf(cert: dict, customer: dict, ca: dict, da: dict,
                 tpl: dict, tenant: dict, verify_url: str) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    W, H = A4
    accent = HexColor(tpl.get("accent", "#0B2B66"))

    # Outer border
    c.setStrokeColor(accent); c.setLineWidth(2.5)
    c.rect(0.9 * cm, 0.9 * cm, W - 1.8 * cm, H - 1.8 * cm, fill=0, stroke=1)
    # Inner micro border
    c.setStrokeColor(HexColor("#E5E2D9")); c.setLineWidth(0.5)
    c.rect(1.2 * cm, 1.2 * cm, W - 2.4 * cm, H - 2.4 * cm, fill=0, stroke=1)

    # Header band
    c.setFillColor(accent)
    c.rect(1.2 * cm, H - 5.2 * cm, W - 2.4 * cm, 4.0 * cm, fill=1, stroke=0)
    c.setFillColor(white)
    c.setFont("Helvetica-Bold", 18)
    c.drawCentredString(W / 2, H - 2.6 * cm, tpl["title"].upper())
    c.setFont("Helvetica", 10)
    c.drawCentredString(W / 2, H - 3.35 * cm, tpl["subtitle"])
    c.setFont("Helvetica-Oblique", 9)
    c.drawCentredString(W / 2, H - 4.2 * cm,
                        f"Certificate No. {cert['cert_no']}  ·  Issued: {cert['issue_date']}")

    # Awarded-to
    c.setFillColor(black)
    c.setFont("Helvetica", 10)
    c.drawCentredString(W / 2, H - 6.4 * cm, "This certificate is issued to")
    c.setFillColor(accent)
    c.setFont("Helvetica-Bold", 22)
    c.drawCentredString(W / 2, H - 7.5 * cm, (customer.get("name") or "—")[:60])
    c.setFillColor(MUTED)
    c.setFont("Helvetica", 9)
    addr_bits = [customer.get("address"), customer.get("ward"),
                  customer.get("lsgd_name") or customer.get("municipality"),
                  customer.get("district"), customer.get("state")]
    addr = " · ".join([str(b) for b in addr_bits if b])
    c.drawCentredString(W / 2, H - 8.1 * cm, addr[:110])

    # Registration statement
    c.setFillColor(black)
    c.setFont("Helvetica", 10)
    statement = (
        f"Is hereby registered under the Rescigo Health waste-management "
        f"programme for the period {cert['registration_date']} to "
        f"{cert['valid_until']}. Waste generated at the above premises "
        f"— comprising {', '.join(cert['waste_types'])} — shall be "
        f"collected by {ca.get('name', '—')} and disposed at the "
        f"authorised facility {da.get('name', '—')} in accordance with "
        f"the applicable Solid Waste / Bio-Medical Waste rules."
    )
    _wrap(c, statement, 2.5 * cm, H - 9.3 * cm, W - 5 * cm, 0.5 * cm,
          max_lines=8)

    # Key metrics block
    y = H - 15.5 * cm
    box_w = (W - 5 * cm) / 3
    metrics = [
        ("Registration date", cert["registration_date"]),
        ("Valid until", cert["valid_until"]),
        ("Waste categories", str(len(cert["waste_types"]))),
    ]
    for i, (label, value) in enumerate(metrics):
        x = 2.5 * cm + i * box_w
        c.setStrokeColor(HexColor("#E5E2D9"))
        c.setFillColor(BG)
        c.rect(x, y, box_w - 0.3 * cm, 2.0 * cm, fill=1, stroke=1)
        c.setFillColor(MUTED); c.setFont("Helvetica", 7)
        c.drawCentredString(x + box_w / 2, y + 1.4 * cm, label.upper())
        c.setFillColor(accent); c.setFont("Helvetica-Bold", 14)
        c.drawCentredString(x + box_w / 2, y + 0.6 * cm, str(value)[:22])

    # Waste types list
    yc = y - 1.3 * cm
    c.setFillColor(MUTED); c.setFont("Helvetica-Bold", 8)
    c.drawString(2.5 * cm, yc, "REGISTERED WASTE STREAMS")
    yc -= 0.45 * cm
    c.setFillColor(black); c.setFont("Helvetica", 9)
    types_line = " · ".join(cert["waste_types"])
    _wrap(c, types_line, 2.5 * cm, yc, W - 5 * cm, 0.4 * cm, max_lines=3)

    # Agency block
    yc -= 2.0 * cm
    c.setFillColor(MUTED); c.setFont("Helvetica-Bold", 8)
    c.drawString(2.5 * cm, yc, "COLLECTION AGENCY")
    c.drawString(W / 2, yc, "DISPOSAL FACILITY")
    yc -= 0.5 * cm
    c.setFillColor(black); c.setFont("Helvetica", 9)
    c.drawString(2.5 * cm, yc, (ca.get("name") or "—")[:45])
    c.drawString(W / 2, yc, (da.get("name") or "—")[:45])
    yc -= 0.35 * cm
    c.setFillColor(MUTED); c.setFont("Helvetica", 8)
    ca_addr = ", ".join(filter(None, [ca.get("district"), ca.get("state")]))
    da_addr = ", ".join(filter(None, [da.get("district"), da.get("state")]))
    c.drawString(2.5 * cm, yc, ca_addr[:45])
    c.drawString(W / 2, yc, da_addr[:45])
    if da.get("license_no"):
        yc -= 0.3 * cm
        c.drawString(W / 2, yc, f"Licence: {da['license_no']}")

    # QR + verification
    _draw_qr(c, verify_url, 2.0 * cm, 1.7 * cm, 2.6 * cm)
    c.setFillColor(MUTED); c.setFont("Helvetica", 8)
    c.drawString(5 * cm, 3.7 * cm, "Verify certificate authenticity at:")
    c.setFillColor(black); c.setFont("Helvetica-Bold", 8)
    c.drawString(5 * cm, 3.3 * cm, verify_url[:60])
    c.setFillColor(MUTED); c.setFont("Helvetica-Oblique", 7)
    c.drawString(5 * cm, 2.9 * cm, f"UUID: {cert['id']}")

    # Signatory box
    c.setFillColor(MUTED); c.setFont("Helvetica", 8)
    c.drawRightString(W - 2.5 * cm, 3.6 * cm,
                      f"Issued by {tenant.get('name', 'Rescigo Health')}")
    c.setStrokeColor(black)
    c.line(W - 7 * cm, 2.3 * cm, W - 2.5 * cm, 2.3 * cm)
    c.setFont("Helvetica", 8)
    c.drawCentredString(W - 4.75 * cm, 2.0 * cm, "Authorised Signatory")

    # Bottom footer band
    c.setFillColor(HexColor("#EDEBE5"))
    c.rect(1.2 * cm, 1.2 * cm, W - 2.4 * cm, 0.5 * cm, fill=1, stroke=0)
    c.setFillColor(MUTED); c.setFont("Helvetica-Oblique", 7)
    c.drawCentredString(W / 2, 1.35 * cm,
                        f"{tpl['footer']}  ·  Generated {cert['issue_date']}  ·  v1.0")

    c.showPage(); c.save()
    return buf.getvalue()


# ------------------------------------------------------------------
# Metadata endpoints
# ------------------------------------------------------------------
@router.get("/reg-certs/master-data")
async def master_data(user: dict = Depends(get_current_user)):
    """Everything the cert wizard needs to boot: waste types, templates."""
    return {
        "waste_types": WASTE_TYPES,
        "templates": list(TEMPLATES.values()),
    }


# ------------------------------------------------------------------
# CRUD
# ------------------------------------------------------------------
@router.get("/reg-certs")
async def list_certs(user: dict = Depends(ADMIN_DEP)):
    return await db.registration_certificates.find(
        {"tenant_id": user["tenant_id"]}, {"_id": 0},
    ).sort("issued_at", -1).to_list(500)


@router.get("/reg-certs/{cid}")
async def get_cert(cid: str, user: dict = Depends(ADMIN_DEP)):
    doc = await db.registration_certificates.find_one(
        {"id": cid, "tenant_id": user["tenant_id"]}, {"_id": 0},
    )
    if not doc:
        raise HTTPException(404, "Not found")
    return doc


@router.post("/reg-certs")
async def create_cert(body: RegCertIn, user: dict = Depends(ADMIN_DEP)):
    tid = user["tenant_id"]

    # Validate template
    if body.template_id not in TEMPLATES:
        raise HTTPException(400, f"Unknown template '{body.template_id}'")
    # Validate waste types
    bad = [w for w in body.waste_types if w not in WASTE_TYPES]
    if bad:
        raise HTTPException(400, f"Unknown waste types: {bad}")

    customer = await db.customers.find_one(
        {"id": body.customer_id, "tenant_id": tid}, {"_id": 0},
    )
    if not customer:
        raise HTTPException(404, "Customer not found")
    ca = await db.collection_agencies.find_one(
        {"id": body.collection_agency_id, "tenant_id": tid}, {"_id": 0},
    )
    if not ca:
        raise HTTPException(404, "Collection agency not found")
    da = await db.disposal_agencies.find_one(
        {"id": body.disposal_agency_id, "tenant_id": tid}, {"_id": 0},
    )
    if not da:
        raise HTTPException(404, "Disposal agency not found")

    reg_date = body.registration_date
    issue_date = body.issue_date or datetime.now(timezone.utc).date().isoformat()
    if body.valid_until:
        valid_until = body.valid_until
    else:
        # default = registration + 1 year
        try:
            d = datetime.fromisoformat(reg_date).date()
        except Exception:
            d = datetime.now(timezone.utc).date()
        valid_until = (d + timedelta(days=365)).isoformat()

    cert = {
        "id": new_id(),
        "tenant_id": tid,
        "cert_no": await _next_cert_no(tid),
        "customer_id": body.customer_id,
        "customer_snapshot": {
            "name": customer.get("name"),
            "phone": customer.get("phone"),
            "email": customer.get("email"),
            "address": customer.get("address"),
            "ward": customer.get("ward"),
            "lsgd_name": customer.get("lsgd_name") or customer.get("municipality"),
            "district": customer.get("district"),
            "state": customer.get("state"),
        },
        "waste_types": body.waste_types,
        "collection_agency_id": body.collection_agency_id,
        "collection_agency_snapshot": {
            "name": ca.get("name"), "district": ca.get("district"),
            "state": ca.get("state"),
        },
        "disposal_agency_id": body.disposal_agency_id,
        "disposal_agency_snapshot": {
            "name": da.get("name"), "district": da.get("district"),
            "state": da.get("state"), "license_no": da.get("license_no"),
        },
        "template_id": body.template_id,
        "registration_date": reg_date,
        "issue_date": issue_date,
        "valid_until": valid_until,
        "notes": body.notes,
        "issued_by": user["id"],
        "issued_at": now_iso(),
        "download_count": 0,
        "email_sent_count": 0,
        "whatsapp_sent_count": 0,
        "status": "active",
        "version": 1,
    }
    await db.registration_certificates.insert_one(cert)
    await audit(tid, user["id"], "reg_cert.create", cert["cert_no"],
                meta={"customer_id": body.customer_id,
                       "template": body.template_id})
    cert.pop("_id", None)
    return cert


@router.delete("/reg-certs/{cid}")
async def delete_cert(cid: str, user: dict = Depends(ADMIN_DEP)):
    if user["role"] != ROLE_SUPERADMIN:
        raise HTTPException(403, "Only super-admin can delete a registration certificate")
    res = await db.registration_certificates.delete_one(
        {"id": cid, "tenant_id": user["tenant_id"]},
    )
    if res.deleted_count == 0:
        raise HTTPException(404, "Not found")
    await audit(user["tenant_id"], user["id"], "reg_cert.delete", cid)
    return {"success": True}


# ------------------------------------------------------------------
# PDF + delivery
# ------------------------------------------------------------------
async def _load_cert(cid: str, tenant_id: str):
    doc = await db.registration_certificates.find_one(
        {"id": cid, "tenant_id": tenant_id}, {"_id": 0},
    )
    if not doc:
        raise HTTPException(404, "Not found")
    return doc


@router.get("/reg-certs/{cid}/pdf")
async def cert_pdf(cid: str, user: dict = Depends(get_current_user)):
    tid = user["tenant_id"]
    cert = await _load_cert(cid, tid)
    tenant = await db.tenants.find_one({"id": tid}, {"_id": 0}) or {}
    tpl = TEMPLATES.get(cert.get("template_id"), TEMPLATES["standard"])
    base = os.environ.get("PUBLIC_APP_URL", "https://www.rescigo.in").rstrip("/")
    verify_url = f"{base}/verify/registration-cert/{cert['cert_no']}"
    pdf = _render_pdf(
        cert, cert["customer_snapshot"],
        cert["collection_agency_snapshot"],
        cert["disposal_agency_snapshot"],
        tpl, tenant, verify_url,
    )
    await db.registration_certificates.update_one(
        {"id": cid, "tenant_id": tid},
        {"$inc": {"download_count": 1},
          "$set": {"last_downloaded_at": now_iso(),
                    "last_downloaded_by": user["id"]}},
    )
    return StreamingResponse(
        io.BytesIO(pdf), media_type="application/pdf",
        headers={"Content-Disposition":
                  f'attachment; filename="{cert["cert_no"]}.pdf"'},
    )


class DeliveryIn(BaseModel):
    note: Optional[str] = None


@router.post("/reg-certs/{cid}/log-whatsapp")
async def log_whatsapp(cid: str, body: DeliveryIn,
                        user: dict = Depends(get_current_user)):
    """Frontend calls this after opening the wa.me deep link so we can
    audit that a WhatsApp share was initiated."""
    cert = await _load_cert(cid, user["tenant_id"])
    await db.registration_certificates.update_one(
        {"id": cid, "tenant_id": user["tenant_id"]},
        {"$inc": {"whatsapp_sent_count": 1},
          "$set": {"last_whatsapp_at": now_iso(),
                    "last_whatsapp_by": user["id"]}},
    )
    await audit(user["tenant_id"], user["id"],
                "reg_cert.whatsapp", cert["cert_no"])
    return {"success": True}


@router.post("/reg-certs/{cid}/mark-emailed")
async def mark_emailed(cid: str, body: DeliveryIn,
                        user: dict = Depends(get_current_user)):
    """Mock endpoint until Resend integration is wired — records that an
    email was manually dispatched so the audit log stays complete."""
    cert = await _load_cert(cid, user["tenant_id"])
    await db.registration_certificates.update_one(
        {"id": cid, "tenant_id": user["tenant_id"]},
        {"$inc": {"email_sent_count": 1},
          "$set": {"last_email_at": now_iso(),
                    "last_email_by": user["id"]}},
    )
    await audit(user["tenant_id"], user["id"],
                "reg_cert.email", cert["cert_no"])
    return {"success": True}


# ------------------------------------------------------------------
# Public verify (no auth — for QR code scans)
# ------------------------------------------------------------------
public_router = APIRouter(tags=["reg-certs-public"])


@public_router.get("/reg-cert-verify/{cert_no}")
async def verify_cert(cert_no: str):
    doc = await db.registration_certificates.find_one(
        {"cert_no": cert_no}, {"_id": 0},
    )
    if not doc:
        raise HTTPException(404, "Certificate not found")
    tpl = TEMPLATES.get(doc.get("template_id"), TEMPLATES["standard"])
    return {
        "cert_no": doc["cert_no"],
        "customer_name": doc["customer_snapshot"].get("name"),
        "district": doc["customer_snapshot"].get("district"),
        "waste_types": doc["waste_types"],
        "template": tpl["id"],
        "collection_agency": doc["collection_agency_snapshot"].get("name"),
        "disposal_agency": doc["disposal_agency_snapshot"].get("name"),
        "registration_date": doc["registration_date"],
        "issue_date": doc["issue_date"],
        "valid_until": doc["valid_until"],
        "status": doc.get("status", "active"),
        "verified": True,
    }
