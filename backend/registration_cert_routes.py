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
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from reportlab.lib.pagesizes import A4
from reportlab.lib.colors import HexColor, black, white
from reportlab.lib.units import cm
from reportlab.pdfgen import canvas
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase.pdfmetrics import stringWidth

from core import (
    db, audit, new_id, now_iso, require_roles,
    ROLE_SUPERADMIN, ROLE_ADMIN, get_current_user,
)
from pdf_service import _draw_qr
from email_service import send_email
import httpx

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
                y -= leading
                ln += 1
                line = w
                if ln >= max_lines - 1:
                    return y
            else:
                line = cand
        if line:
            c.drawString(x, y, line)
            y -= leading
            ln += 1
            if ln >= max_lines - 1:
                return y
    return y


def _render_pdf(cert: dict, customer: dict, ca: dict, da: dict,
                 tpl: dict, tenant: dict, verify_url: str,
                 primary_sig: Optional[dict] = None,
                 primary_sig_bytes: Optional[bytes] = None,
                 border_bytes: Optional[bytes] = None,
                 border_opacity: float = 0.6) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    W, H = A4
    accent = HexColor(tpl.get("accent", "#0B2B66"))

    # Full-page decorative border image (draws first so everything else
    # sits on top). Suppresses the plain accent rectangles when present.
    has_border_img = False
    if border_bytes:
        try:
            c.saveState()
            c.setFillAlpha(max(0.0, min(1.0, float(border_opacity))))
            c.drawImage(ImageReader(io.BytesIO(border_bytes)),
                         0, 0, width=W, height=H,
                         mask="auto", preserveAspectRatio=False)
            c.restoreState()
            has_border_img = True
        except Exception:
            has_border_img = False

    if not has_border_img:
        # Default outer + inner borders (only when no custom frame image)
        c.setStrokeColor(accent)
        c.setLineWidth(2.5)
        c.rect(0.9 * cm, 0.9 * cm, W - 1.8 * cm, H - 1.8 * cm, fill=0, stroke=1)
        c.setStrokeColor(HexColor("#E5E2D9"))
        c.setLineWidth(0.5)
        c.rect(1.2 * cm, 1.2 * cm, W - 2.4 * cm, H - 2.4 * cm, fill=0, stroke=1)

    # Top logo band — reserved 3.6cm at the top for main + partner logos
    # (drawn by the overlay pass in `_apply_overrides`). Header sits below.
    header_top = H - 4.8 * cm

    # Header band (title + subtitle + cert number)
    c.setFillColor(accent)
    c.rect(1.2 * cm, header_top - 4.0 * cm, W - 2.4 * cm, 4.0 * cm, fill=1, stroke=0)
    c.setFillColor(white)
    c.setFont("Helvetica-Bold", 17)
    c.drawCentredString(W / 2, header_top - 1.3 * cm, tpl["title"].upper())
    c.setFont("Helvetica", 10)
    c.drawCentredString(W / 2, header_top - 2.1 * cm, tpl["subtitle"])
    c.setFont("Helvetica-Oblique", 9)
    c.drawCentredString(W / 2, header_top - 3.1 * cm,
                        f"Certificate No. {cert['cert_no']}  ·  Issued: {cert['issue_date']}")

    # Awarded-to
    c.setFillColor(black)
    c.setFont("Helvetica", 10)
    c.drawCentredString(W / 2, header_top - 4.7 * cm, "This certificate is issued to")
    c.setFillColor(accent)
    c.setFont("Helvetica-Bold", 20)
    c.drawCentredString(W / 2, header_top - 5.7 * cm, (customer.get("name") or "—")[:60])

    # Address block: street · ward + LSGD · district + state · lat/long
    c.setFillColor(MUTED)
    c.setFont("Helvetica", 9)
    addr_y = header_top - 6.4 * cm
    addr_lines: List[str] = []
    if customer.get("address"):
        addr_lines.append(str(customer["address"]))
    ward_lsgd_bits = []
    if customer.get("ward"):
        ward_lsgd_bits.append(f"Ward {customer['ward']}")
    lsgd = customer.get("lsgd_name") or customer.get("municipality")
    if lsgd:
        ward_lsgd_bits.append(str(lsgd))
    if ward_lsgd_bits:
        addr_lines.append(" · ".join(ward_lsgd_bits))
    dist_state = ", ".join(filter(None, [customer.get("district"), customer.get("state")]))
    if dist_state:
        addr_lines.append(dist_state)
    lat = customer.get("latitude") or customer.get("lat")
    lng = customer.get("longitude") or customer.get("lng") or customer.get("long")
    if lat is not None and lng is not None and str(lat).strip() and str(lng).strip():
        addr_lines.append(f"Lat {lat}, Long {lng}")
    for ln in addr_lines[:4]:
        c.drawCentredString(W / 2, addr_y, str(ln)[:110])
        addr_y -= 0.42 * cm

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
    _wrap(c, statement, 2.5 * cm, header_top - 9.0 * cm, W - 5 * cm, 0.5 * cm,
          max_lines=6)

    # Key metrics block — 3rd tile shows the primary waste stream by name
    y = H - 18.5 * cm
    box_w = (W - 5 * cm) / 3
    primary_stream = cert["waste_types"][0] if cert.get("waste_types") else "—"
    metrics = [
        ("Registration date", cert["registration_date"]),
        ("Valid until", cert["valid_until"]),
        ("Primary waste stream", primary_stream),
    ]
    for i, (label, value) in enumerate(metrics):
        x = 2.5 * cm + i * box_w
        c.setStrokeColor(HexColor("#E5E2D9"))
        c.setFillColor(BG)
        c.rect(x, y, box_w - 0.3 * cm, 2.0 * cm, fill=1, stroke=1)
        c.setFillColor(MUTED)
        c.setFont("Helvetica", 7)
        c.drawCentredString(x + box_w / 2, y + 1.4 * cm, label.upper())
        c.setFillColor(accent)
        val_str = str(value)
        # Auto-shrink font if value is long (e.g. long waste-stream names)
        val_font = 13 if len(val_str) <= 22 else (10 if len(val_str) <= 34 else 8)
        c.setFont("Helvetica-Bold", val_font)
        c.drawCentredString(x + box_w / 2, y + 0.6 * cm, val_str[:44])

    # Waste types list
    yc = y - 1.3 * cm
    c.setFillColor(MUTED)
    c.setFont("Helvetica-Bold", 8)
    c.drawString(2.5 * cm, yc, "REGISTERED WASTE STREAMS")
    yc -= 0.45 * cm
    c.setFillColor(black)
    c.setFont("Helvetica", 9)
    types_line = " · ".join(cert["waste_types"])
    _wrap(c, types_line, 2.5 * cm, yc, W - 5 * cm, 0.4 * cm, max_lines=3)

    # Agency block
    yc -= 2.0 * cm
    c.setFillColor(MUTED)
    c.setFont("Helvetica-Bold", 8)
    c.drawString(2.5 * cm, yc, "COLLECTION AGENCY")
    c.drawString(W / 2, yc, "DISPOSAL FACILITY")
    yc -= 0.5 * cm
    c.setFillColor(black)
    c.setFont("Helvetica", 9)
    c.drawString(2.5 * cm, yc, (ca.get("name") or "—")[:45])
    c.drawString(W / 2, yc, (da.get("name") or "—")[:45])
    yc -= 0.35 * cm
    c.setFillColor(MUTED)
    c.setFont("Helvetica", 8)
    ca_addr = ", ".join(filter(None, [ca.get("district"), ca.get("state")]))
    da_addr = ", ".join(filter(None, [da.get("district"), da.get("state")]))
    c.drawString(2.5 * cm, yc, ca_addr[:45])
    c.drawString(W / 2, yc, da_addr[:45])
    if da.get("license_no"):
        yc -= 0.3 * cm
        c.drawString(W / 2, yc, f"Licence: {da['license_no']}")

    # QR + verification
    _draw_qr(c, verify_url, 2.0 * cm, 1.7 * cm, 2.6 * cm)
    c.setFillColor(MUTED)
    c.setFont("Helvetica", 8)
    c.drawString(5 * cm, 3.7 * cm, "Verify certificate authenticity at:")
    c.setFillColor(black)
    c.setFont("Helvetica-Bold", 8)
    c.drawString(5 * cm, 3.3 * cm, verify_url[:60])
    c.setFillColor(MUTED)
    c.setFont("Helvetica-Oblique", 7)
    c.drawString(5 * cm, 2.9 * cm, f"UUID: {cert['id']}")

    # Signatory box (primary signatory image + name + designation)
    c.setFillColor(MUTED)
    c.setFont("Helvetica", 8)
    c.drawRightString(W - 2.5 * cm, 3.9 * cm,
                      f"Issued by {tenant.get('name', 'Rescigo Health')}")
    if primary_sig_bytes:
        try:
            c.drawImage(ImageReader(io.BytesIO(primary_sig_bytes)),
                        W - 6.5 * cm, 2.4 * cm, width=4 * cm, height=1.4 * cm,
                        mask="auto", preserveAspectRatio=True)
        except Exception:
            pass
    c.setStrokeColor(black)
    c.line(W - 7 * cm, 2.3 * cm, W - 2.5 * cm, 2.3 * cm)
    c.setFillColor(black)
    c.setFont("Helvetica-Bold", 8)
    if primary_sig and primary_sig.get("name"):
        c.drawCentredString(W - 4.75 * cm, 2.0 * cm,
                             primary_sig["name"][:40])
        desig_bits = ", ".join(filter(None, [
            primary_sig.get("designation"), primary_sig.get("department"),
        ]))
        if desig_bits:
            c.setFillColor(MUTED)
            c.setFont("Helvetica", 7)
            c.drawCentredString(W - 4.75 * cm, 1.7 * cm, desig_bits[:60])
    else:
        c.setFillColor(MUTED)
        c.setFont("Helvetica", 8)
        c.drawCentredString(W - 4.75 * cm, 2.0 * cm, "Authorised Signatory")

    # Bottom footer band
    c.setFillColor(HexColor("#EDEBE5"))
    c.rect(1.2 * cm, 1.2 * cm, W - 2.4 * cm, 0.5 * cm, fill=1, stroke=0)
    c.setFillColor(MUTED)
    c.setFont("Helvetica-Oblique", 7)
    c.drawCentredString(W / 2, 1.35 * cm,
                        f"{tpl['footer']}  ·  Generated {cert['issue_date']}  ·  v1.0")

    c.showPage()
    c.save()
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


@router.get("/reg-certs/requests")
async def list_cert_requests(
    include_issued: bool = False,
    user: dict = Depends(ADMIN_DEP),
):
    """Iter 220g — customers who ticked "I need a Rescigo registration
    certificate for my licence" on the public registration form. By
    default (`include_issued=false`) only returns customers who do NOT
    yet have a certificate; setting `include_issued=true` returns the
    full opt-in list so admins can re-issue if needed."""
    tid = user["tenant_id"]
    match: dict = {
        "tenant_id": tid,
        "registration_cert_required": True,
    }
    customers = await db.customers.find(
        match,
        {"_id": 0, "id": 1, "name": 1, "phone": 1, "email": 1,
         "customer_code": 1, "customer_type": 1, "status": 1,
         "state_id": 1, "district_id": 1, "lsgd_id": 1, "ward_id": 1,
         "latitude": 1, "longitude": 1, "haritha_mithram_id": 1,
         "primary_waste_types": 1, "waste_types": 1,
         "registration_source": 1, "created_at": 1, "address": 1},
    ).sort("created_at", -1).to_list(2000)

    # Join the already-issued certs by customer_id so the UI can hide
    # or dim rows that have been fulfilled.
    cust_ids = [c["id"] for c in customers]
    issued = {}
    if cust_ids:
        async for cert in db.registration_certificates.find(
            {"tenant_id": tid, "customer_id": {"$in": cust_ids}},
            {"_id": 0, "id": 1, "cert_no": 1, "customer_id": 1,
             "issued_at": 1, "valid_until": 1, "template_id": 1},
        ):
            issued.setdefault(cert["customer_id"], []).append(cert)

    rows = []
    for c in customers:
        certs = issued.get(c["id"], [])
        if certs and not include_issued:
            continue
        rows.append({**c, "certs": certs, "has_cert": bool(certs)})
    return rows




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
            "latitude": customer.get("latitude") or customer.get("lat"),
            "longitude": customer.get("longitude") or customer.get("lng") or customer.get("long"),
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
    cfg = await db.cert_template_configs.find_one(
        {"tenant_id": tid, "template_id": cert.get("template_id")}, {"_id": 0},
    )
    pdf = await _render_pdf_with_overrides(cert, tenant, tpl, verify_url, cfg)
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


# ═══════════════════════════════════════════════════════════════════
# PHASE 2 — Per-tenant template overrides, real email, watermarks
# ═══════════════════════════════════════════════════════════════════
POSITION_CHOICES = [
    "top-left", "top-center", "top-right",
    "middle-left", "middle-center", "middle-right",
    "bottom-left", "bottom-center", "bottom-right",
]


class PartnerLogo(BaseModel):
    name: str = ""
    logo_url: str
    position: str = "top-center"
    size: str = "medium"          # small | medium | large
    order: int = 0
    enabled: bool = True


class Signatory(BaseModel):
    name: str
    designation: str = ""
    department: str = ""
    signature_url: str = ""
    position: str = "bottom-right"
    size: str = "medium"
    order: int = 0
    enabled: bool = True


class Watermark(BaseModel):
    url: str = ""
    opacity: float = Field(0.08, ge=0.0, le=0.25)
    position: str = "middle-center"  # or "tile"


class BorderImage(BaseModel):
    """Full-A4 decorative border/frame image. Drawn behind all text and
    other images (i.e. as page background). Also suppresses the default
    accent rectangles when set."""
    url: str = ""
    opacity: float = Field(0.6, ge=0.0, le=1.0)


class TemplateConfigIn(BaseModel):
    template_id: str
    main_logo_url: str = ""
    main_logo_position: str = "top-left"
    main_logo_size: str = "medium"
    partner_logos: List[PartnerLogo] = Field(default_factory=list)
    signatories: List[Signatory] = Field(default_factory=list)
    seals: List[PartnerLogo] = Field(default_factory=list)   # reuse shape
    watermark: Watermark = Field(default_factory=Watermark)
    border_image: BorderImage = Field(default_factory=BorderImage)
    custom_title: str = ""
    custom_subtitle: str = ""
    body_text: str = ""       # supports {{customer_name}} etc.
    footer_text: str = ""


DEFAULT_BODY = (
    "This is to certify that {{customer_name}} — resident of "
    "{{ward}}, {{municipality}}, {{district}} ({{state}}) — is duly "
    "registered under the Rescigo waste-management programme for the "
    "period {{registration_date}} to {{valid_until}}. Waste generated "
    "at the premises comprising {{waste_types}} shall be collected by "
    "{{collection_agency}} and disposed at the CPCB-authorised facility "
    "{{disposal_agency}} in accordance with the applicable Solid Waste / "
    "Bio-Medical Waste Rules."
)


def _substitute(text: str, cert: dict) -> str:
    """Replace {{placeholder}} tokens with cert data. Unknown tokens are
    left as-is so the admin can spot typos."""
    cs = cert.get("customer_snapshot") or {}
    ca = cert.get("collection_agency_snapshot") or {}
    da = cert.get("disposal_agency_snapshot") or {}
    mapping = {
        "customer_name": cs.get("name") or "",
        "customer_id": cert.get("customer_id") or "",
        "certificate_no": cert.get("cert_no") or "",
        "certificate_uuid": cert.get("id") or "",
        "registration_date": cert.get("registration_date") or "",
        "issue_date": cert.get("issue_date") or "",
        "valid_until": cert.get("valid_until") or "",
        "waste_types": ", ".join(cert.get("waste_types") or []),
        "collection_agency": ca.get("name") or "",
        "disposal_agency": da.get("name") or "",
        "municipality": cs.get("lsgd_name") or "",
        "ward": cs.get("ward") or "",
        "district": cs.get("district") or "",
        "state": cs.get("state") or "",
        "phone": cs.get("phone") or "",
        "generated_by": cert.get("issued_by") or "",
    }
    out = text or ""
    for k, v in mapping.items():
        out = out.replace("{{" + k + "}}", str(v))
    return out


async def _fetch_bytes(url: str) -> Optional[bytes]:
    if not url or not url.startswith(("http://", "https://")):
        return None
    try:
        async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as cli:
            r = await cli.get(url)
            if r.status_code == 200:
                return r.content
    except Exception:
        return None
    return None


# --------- Overlay renderer ---------
def _pos_coords(pos: str, w: float, h: float, page_w: float, page_h: float):
    """Return (x, y) origin for a rectangle of size w×h given a named
    position string."""
    v, hor = ("middle", "center")
    if "-" in pos:
        v, hor = pos.split("-", 1)
    margin = 1.5 * cm
    if hor == "left":
        x = margin
    elif hor == "right":
        x = page_w - margin - w
    else:
        x = (page_w - w) / 2
    if v == "top":
        y = page_h - margin - h
    elif v == "bottom":
        y = margin + h
    else:
        y = (page_h - h) / 2
    return x, y


def _size_dims(size: str) -> float:
    return {"small": 1.6 * cm, "medium": 2.4 * cm, "large": 3.2 * cm}.get(size, 2.4 * cm)


async def _apply_overrides(c, cert: dict, cfg: dict, page_w: float, page_h: float):
    """Draw partner logos, seals, watermark and extra signatories over the
    existing template PDF."""
    if not cfg:
        return
    # Watermark first (drawn under other content — but since we already drew
    # the certificate body, put it as a subtle top-layer with low alpha).
    wm = cfg.get("watermark") or {}
    if wm.get("url"):
        img = await _fetch_bytes(wm["url"])
        if img:
            try:
                ir = ImageReader(io.BytesIO(img))
                opacity = max(0.0, min(0.25, float(wm.get("opacity", 0.08))))
                c.saveState()
                c.setFillAlpha(opacity)
                if wm.get("position") == "tile":
                    for row in range(3):
                        for col in range(2):
                            x = 2 * cm + col * ((page_w - 4 * cm) / 2)
                            y = 3 * cm + row * ((page_h - 6 * cm) / 3)
                            c.drawImage(ir, x, y, width=8 * cm, height=8 * cm,
                                         mask="auto", preserveAspectRatio=True)
                else:
                    c.drawImage(ir, (page_w - 12 * cm) / 2, (page_h - 12 * cm) / 2,
                                 width=12 * cm, height=12 * cm,
                                 mask="auto", preserveAspectRatio=True)
                c.restoreState()
            except Exception:
                pass

    # Main logo
    if cfg.get("main_logo_url"):
        img = await _fetch_bytes(cfg["main_logo_url"])
        if img:
            try:
                dim = _size_dims(cfg.get("main_logo_size", "medium"))
                x, y = _pos_coords(cfg.get("main_logo_position", "top-left"),
                                     dim, dim, page_w, page_h)
                c.drawImage(ImageReader(io.BytesIO(img)), x, y,
                             width=dim, height=dim, mask="auto",
                             preserveAspectRatio=True)
            except Exception:
                pass

    # Partner logos + seals
    for group in ("partner_logos", "seals"):
        for it in sorted((cfg.get(group) or []),
                          key=lambda x: x.get("order", 0)):
            if not it.get("enabled", True) or not it.get("logo_url"):
                continue
            img = await _fetch_bytes(it["logo_url"])
            if not img:
                continue
            dim = _size_dims(it.get("size", "medium"))
            x, y = _pos_coords(it.get("position", "top-center"),
                                 dim, dim, page_w, page_h)
            try:
                c.drawImage(ImageReader(io.BytesIO(img)), x, y,
                             width=dim, height=dim, mask="auto",
                             preserveAspectRatio=True)
            except Exception:
                pass

    # Extra signatories (in addition to the built-in one — the FIRST enabled
    # signatory is rendered inside the base PDF's Authorised Signatory box,
    # so we skip it here to avoid duplication).
    y_cursor = 3.2 * cm
    enabled_sigs = [s for s in (cfg.get("signatories") or [])
                     if s.get("enabled", True)]
    enabled_sigs_sorted = sorted(enabled_sigs, key=lambda x: x.get("order", 0))
    for sig in enabled_sigs_sorted[1:]:  # skip primary (drawn in base)
        # For simplicity we lay them out left-to-right along the bottom
        img = await _fetch_bytes(sig.get("signature_url", ""))
        if img:
            try:
                c.drawImage(ImageReader(io.BytesIO(img)),
                             2 * cm + sig.get("order", 0) * 5 * cm,
                             y_cursor, width=3 * cm, height=1.2 * cm,
                             mask="auto", preserveAspectRatio=True)
            except Exception:
                pass
        c.setFillColor(black)
        c.setFont("Helvetica-Bold", 8)
        c.drawString(2 * cm + sig.get("order", 0) * 5 * cm,
                      y_cursor - 0.3 * cm, sig.get("name", "")[:30])
        c.setFillColor(HexColor("#5C5A55"))
        c.setFont("Helvetica", 7)
        c.drawString(2 * cm + sig.get("order", 0) * 5 * cm,
                      y_cursor - 0.6 * cm, sig.get("designation", "")[:40])


# --------- Endpoints ---------
@router.get("/reg-certs/template-config/{template_id}")
async def get_template_config(template_id: str,
                                user: dict = Depends(ADMIN_DEP)):
    doc = await db.cert_template_configs.find_one(
        {"tenant_id": user["tenant_id"], "template_id": template_id},
        {"_id": 0},
    )
    if doc:
        return doc
    return {
        "template_id": template_id,
        "main_logo_url": "", "main_logo_position": "top-left", "main_logo_size": "medium",
        "partner_logos": [], "signatories": [], "seals": [],
        "watermark": {"url": "", "opacity": 0.08, "position": "middle-center"},
        "border_image": {"url": "", "opacity": 0.6},
        "custom_title": "", "custom_subtitle": "", "body_text": "", "footer_text": "",
    }


@router.put("/reg-certs/template-config")
async def put_template_config(body: TemplateConfigIn,
                                user: dict = Depends(ADMIN_DEP)):
    if body.template_id not in TEMPLATES:
        raise HTTPException(400, "Unknown template")
    payload = body.model_dump()
    payload["tenant_id"] = user["tenant_id"]
    payload["updated_at"] = now_iso()
    payload["updated_by"] = user["id"]
    await db.cert_template_configs.update_one(
        {"tenant_id": user["tenant_id"], "template_id": body.template_id},
        {"$set": payload}, upsert=True,
    )
    await audit(user["tenant_id"], user["id"],
                "reg_cert.template_config", body.template_id)
    return {"success": True}


class EmailIn(BaseModel):
    to_email: Optional[str] = None
    subject: Optional[str] = None
    body: Optional[str] = None


@router.post("/reg-certs/{cid}/send-email")
async def send_cert_email(cid: str, body: EmailIn,
                           user: dict = Depends(get_current_user)):
    """Real Resend email delivery with the PDF attached."""
    tid = user["tenant_id"]
    cert = await _load_cert(cid, tid)
    to = body.to_email or cert["customer_snapshot"].get("email")
    if not to:
        raise HTTPException(400, "Customer has no email; provide `to_email`.")

    tenant = await db.tenants.find_one({"id": tid}, {"_id": 0}) or {}
    tpl = TEMPLATES.get(cert.get("template_id"), TEMPLATES["standard"])
    base = os.environ.get("PUBLIC_APP_URL", "https://www.rescigo.in").rstrip("/")
    verify_url = f"{base}/verify/registration-cert/{cert['cert_no']}"
    cfg = await db.cert_template_configs.find_one(
        {"tenant_id": tid, "template_id": cert.get("template_id")}, {"_id": 0},
    )
    pdf_bytes = await _render_pdf_with_overrides(
        cert, tenant, tpl, verify_url, cfg,
    )

    subject = body.subject or f"Your Waste Registration Certificate {cert['cert_no']}"
    html = body.body or f"""
      <div style="font-family:Arial,sans-serif;max-width:560px;margin:auto">
        <h2 style="color:#0B2B66">Certificate {cert['cert_no']}</h2>
        <p>Namaste {cert['customer_snapshot'].get('name') or ''},</p>
        <p>Your Waste Disposal Registration Certificate is attached (valid until <b>{cert['valid_until']}</b>).</p>
        <p><a href="{verify_url}" style="color:#2D5A27">Verify online →</a></p>
        <p style="color:#5C5A55;font-size:12px">Regards,<br/>{tenant.get('name', 'Rescigo Health')}</p>
      </div>
    """
    ok = await send_email(
        to=to, subject=subject, html=html,
        template_kind="registration_certificate",
        tenant_id=tid,
        related_id=cert["id"], related_kind="registration_certificate",
        actor=user["id"], actor_name=user.get("name"),
        attachments=[{"filename": f"{cert['cert_no']}.pdf",
                       "content_bytes": pdf_bytes}],
    )
    if ok.get("status") != "sent":
        await audit(tid, user["id"], "reg_cert.email_failed", cert["cert_no"],
                    meta={"to": to, "error": (ok.get("error") or "")[:200]})
        raise HTTPException(502, f"Email delivery failed: {ok.get('error') or 'unknown error'}")
    await db.registration_certificates.update_one(
        {"id": cid, "tenant_id": tid},
        {"$inc": {"email_sent_count": 1},
          "$set": {"last_email_at": now_iso(),
                    "last_email_by": user["id"],
                    "last_email_to": to}},
    )
    await audit(tid, user["id"], "reg_cert.email", cert["cert_no"],
                meta={"to": to})
    return {"success": True, "to": to}


async def _render_pdf_with_overrides(cert, tenant, tpl, verify_url, cfg):
    """Render base PDF, then overlay partner logos / seals / watermark /
    extra signatories from the per-tenant template config. Also substitutes
    the custom body text if the admin set one. The FIRST enabled signatory
    is baked into the base PDF (Authorised Signatory box)."""
    # Extend cert with substituted body if config has custom body_text
    if cfg and cfg.get("body_text"):
        cert = {**cert, "_custom_body": _substitute(cfg["body_text"], cert)}
    if cfg and cfg.get("custom_title"):
        tpl = {**tpl, "title": cfg["custom_title"]}
    if cfg and cfg.get("custom_subtitle"):
        tpl = {**tpl, "subtitle": cfg["custom_subtitle"]}
    if cfg and cfg.get("footer_text"):
        tpl = {**tpl, "footer": cfg["footer_text"]}

    # Prefetch the primary signatory (first enabled) so `_render_pdf` — which
    # is sync — can embed its signature image inside the base signatory box.
    primary_sig = None
    primary_sig_bytes: Optional[bytes] = None
    border_bytes: Optional[bytes] = None
    border_opacity = 0.6
    if cfg:
        enabled_sigs = [s for s in (cfg.get("signatories") or [])
                         if s.get("enabled", True)]
        enabled_sigs_sorted = sorted(enabled_sigs, key=lambda x: x.get("order", 0))
        if enabled_sigs_sorted:
            primary_sig = enabled_sigs_sorted[0]
            if primary_sig.get("signature_url"):
                primary_sig_bytes = await _fetch_bytes(primary_sig["signature_url"])
        # Full-page border image (drawn behind everything in the base PDF)
        bi = cfg.get("border_image") or {}
        if bi.get("url"):
            border_bytes = await _fetch_bytes(bi["url"])
            try:
                border_opacity = float(bi.get("opacity", 0.6))
            except (TypeError, ValueError):
                border_opacity = 0.6

    base_pdf = _render_pdf(
        cert, cert["customer_snapshot"],
        cert["collection_agency_snapshot"],
        cert["disposal_agency_snapshot"],
        tpl, tenant, verify_url,
        primary_sig=primary_sig,
        primary_sig_bytes=primary_sig_bytes,
        border_bytes=border_bytes,
        border_opacity=border_opacity,
    )
    if not cfg:
        return base_pdf
    # Overlay pass: render an overlay canvas with all custom logos/seals/
    # watermarks/extra signatories, then merge on top of the base page via
    # pypdf. If pypdf isn't available we fall back to the base PDF.
    try:
        from pypdf import PdfReader, PdfWriter
    except Exception:
        return base_pdf

    # Render overlay-only canvas
    overlay_buf = io.BytesIO()
    oc = canvas.Canvas(overlay_buf, pagesize=A4)
    W, H = A4
    await _apply_overrides(oc, cert, cfg, W, H)
    oc.showPage()
    oc.save()

    # Merge overlay onto base
    base_r = PdfReader(io.BytesIO(base_pdf))
    over_r = PdfReader(io.BytesIO(overlay_buf.getvalue()))
    writer = PdfWriter()
    page = base_r.pages[0]
    try:
        page.merge_page(over_r.pages[0])
    except Exception:
        pass
    writer.add_page(page)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()
