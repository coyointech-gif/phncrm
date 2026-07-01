"""Institutional certificate generator — 6 preset cert types for
hospitals, LSGDs, corporates, schools and training partners.

Each type has its own template (title, subtitle, body, footer note) and
serial-number prefix. Certificates are stored in `institutional_certs`
collection and are PDF-rendered on demand with QR verification.

Endpoints:
  GET   /api/institutional-cert-types         — list 6 template metadata
  POST  /api/institutional-certs              — create a new cert
  GET   /api/institutional-certs              — list all issued certs
  GET   /api/institutional-certs/{cid}        — fetch one
  GET   /api/institutional-certs/{cid}/pdf    — download PDF
  GET   /api/institutional-cert-verify/{no}   — public verify (no auth)
"""
import io
import os
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from reportlab.lib.pagesizes import A4
from reportlab.lib.colors import HexColor, black, white
from reportlab.lib.units import cm
from reportlab.pdfgen import canvas

from core import (
    db, get_current_user, audit, new_id, now_iso, require_roles,
    ROLE_SUPERADMIN, ROLE_ADMIN,
)
from pdf_service import _draw_qr

router = APIRouter(tags=["institutional-certs"])

PRIMARY = HexColor("#2D5A27")
ACCENT = HexColor("#7A2E18")
BG = HexColor("#F7F6F2")
BORDER = HexColor("#E5E2D9")
MUTED = HexColor("#5C5A55")


# --------------------------------------------------------------------
# 6 preset templates.  `body_template` supports Python format-string
# placeholders that will be substituted from the request payload.
# --------------------------------------------------------------------
CERT_TYPES = {
    "bmw_annual_compliance": {
        "type_id": "bmw_annual_compliance",
        "title": "Biomedical Waste Annual Compliance Certificate",
        "subtitle": "CPCB · BMW Rules 2016 · Kerala State Pollution Control Board",
        "prefix": "RSG-BMW",
        "audience": "Hospitals · Clinics · Diagnostic labs · Nursing homes",
        "body_template": (
            "This is to certify that {institution_name} has engaged Rescigo Health "
            "as its authorised biomedical waste collector for the compliance year "
            "{year}. All BMW generated between {period_start} and {period_end} was "
            "collected in colour-coded packaging, transported in dedicated vehicles "
            "and disposed at a CPCB-authorised Common Bio-Medical Waste Treatment "
            "Facility (CBMWTF) in accordance with the Bio-Medical Waste Management "
            "Rules, 2016."
        ),
        "metrics": [
            ("Total BMW collected", "{total_kg} kg"),
            ("Compliance year", "{year}"),
            ("Facility category", "{facility_category}"),
        ],
        "footer_note": "This certificate is issued for regulatory reporting "
                       "and internal audit. Original PDF verifiable via QR.",
    },
    "sanitation_audit": {
        "type_id": "sanitation_audit",
        "title": "Sanitation & Waste Audit Certificate",
        "subtitle": "Third-party sanitation audit · Healthcare facility",
        "prefix": "RSG-SAN",
        "audience": "Hospitals · IPD wards · OPD blocks · Nursing homes",
        "body_template": (
            "Rescigo Health has audited the sanitation and waste-management "
            "practices of {institution_name} on {audit_date}. The audit covered "
            "waste-segregation adherence, BMW colour-code compliance, sharps "
            "handling, storage conditions and staff hygiene. The facility has "
            "achieved an overall score of {audit_score}/100 and is certified "
            "{rating} for the assessment period."
        ),
        "metrics": [
            ("Audit score", "{audit_score}/100"),
            ("Rating", "{rating}"),
            ("Auditor", "{auditor_name}"),
        ],
        "footer_note": "Audit valid for 12 months from issue date. "
                       "Re-audit recommended annually.",
    },
    "lsgd_ward_clearance": {
        "type_id": "lsgd_ward_clearance",
        "title": "LSGD Ward Clearance Certificate",
        "subtitle": "Local Self-Government Department · Kerala",
        "prefix": "RSG-LSGD",
        "audience": "Kerala LSGDs · Panchayats · Corporations · Municipalities",
        "body_template": (
            "This is to certify that Ward {ward_no} of {lsgd_name} "
            "({lsgd_type}) is under an active doorstep biomedical, diaper and "
            "sanitary-napkin collection arrangement with Rescigo Health as per "
            "the Kerala LSGD framework. Coverage is effective from "
            "{coverage_start} and covers approximately {household_count} "
            "households."
        ),
        "metrics": [
            ("Ward", "{ward_no}"),
            ("Households served", "{household_count}"),
            ("Effective from", "{coverage_start}"),
        ],
        "footer_note": "Issued to the LSGD for civic reporting under Kerala "
                       "Panchayati Raj / Municipality Acts.",
    },
    "doorstep_contract": {
        "type_id": "doorstep_contract",
        "title": "Doorstep Collection Service Contract Certificate",
        "subtitle": "Individual · Society · Corporate subscriber",
        "prefix": "RSG-DSC",
        "audience": "Households · Apartments · Corporate premises",
        "body_template": (
            "This certificate confirms that {institution_name} has entered "
            "into a doorstep waste-collection service agreement with Rescigo "
            "Health for the plan {plan_name}. Service is effective from "
            "{coverage_start} at the address {service_address}. Pickup "
            "frequency: {pickup_frequency}."
        ),
        "metrics": [
            ("Plan", "{plan_name}"),
            ("Frequency", "{pickup_frequency}"),
            ("Start date", "{coverage_start}"),
        ],
        "footer_note": "Present this certificate to your RWA / civic body "
                       "as proof of compliant BMW disposal.",
    },
    "staff_safety_training": {
        "type_id": "staff_safety_training",
        "title": "Biomedical Waste Handling & Safety Training Certificate",
        "subtitle": "Occupational safety · BMW handling · PPE compliance",
        "prefix": "RSG-TRN",
        "audience": "Healthcare workers · Sanitation staff · Waste handlers",
        "body_template": (
            "This is to certify that {trainee_name} has successfully "
            "completed the Rescigo Biomedical Waste Handling & Safety "
            "training programme conducted on {training_date}. The "
            "curriculum included BMW colour-code segregation, sharps "
            "management, spill-response, PPE protocols and reporting "
            "under BMW Rules 2016."
        ),
        "metrics": [
            ("Training date", "{training_date}"),
            ("Score", "{training_score}/100"),
            ("Instructor", "{instructor_name}"),
        ],
        "footer_note": "Certificate valid for two (2) years. "
                       "Refresher training recommended annually.",
    },
    "csr_contribution": {
        "type_id": "csr_contribution",
        "title": "CSR Contribution & Environmental Impact Certificate",
        "subtitle": "Corporate Social Responsibility partnership",
        "prefix": "RSG-CSR",
        "audience": "Corporates · CSR foundations · Institutional donors",
        "body_template": (
            "This certifies that {institution_name} has partnered with Rescigo "
            "Health under its CSR programme for the period {period_start} to "
            "{period_end}. Through this partnership, {kg_diverted} kg of "
            "biomedical / hazardous waste has been diverted from landfill, "
            "avoiding an estimated {co2_saved} kg of CO\u2082 emissions and "
            "benefiting {beneficiaries} households across Kerala."
        ),
        "metrics": [
            ("Waste diverted", "{kg_diverted} kg"),
            ("CO\u2082 saved", "{co2_saved} kg"),
            ("Households served", "{beneficiaries}"),
        ],
        "footer_note": "This document may be included in the corporate CSR "
                       "annual report as per Companies Act 2013 §135.",
    },
}


class InstitutionalCertIn(BaseModel):
    cert_type: str = Field(..., description="One of the 6 CERT_TYPES keys")
    institution_name: str
    contact_email: Optional[str] = None
    # free-form template variables
    fields: dict = Field(default_factory=dict,
                          description="Placeholder values used by the template")


async def _next_serial(tenant_id: str, prefix: str) -> str:
    seq_doc = await db.inst_cert_sequence.find_one_and_update(
        {"tenant_id": tenant_id, "prefix": prefix},
        {"$inc": {"seq": 1}},
        upsert=True, return_document=True,
    )
    seq = seq_doc.get("seq", 1)
    yr = datetime.now(timezone.utc).strftime("%Y")
    return f"{prefix}-{yr}-{seq:05d}"


def _render_body(template: str, fields: dict) -> str:
    class _Safe(dict):
        def __missing__(self, key):
            return "—"
    try:
        return template.format_map(_Safe(fields))
    except Exception:
        return template


def _render_pdf(cert: dict, tenant: dict, verify_url: str) -> bytes:
    tpl = CERT_TYPES[cert["cert_type"]]
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    W, H = A4

    # Border
    c.setStrokeColor(PRIMARY)
    c.setLineWidth(3)
    c.rect(1 * cm, 1 * cm, W - 2 * cm, H - 2 * cm, fill=0, stroke=1)

    # Header band
    c.setFillColor(PRIMARY)
    c.rect(1 * cm, H - 5.2 * cm, W - 2 * cm, 4.2 * cm, fill=1, stroke=0)
    c.setFillColor(white)
    c.setFont("Helvetica-Bold", 20)
    c.drawCentredString(W / 2, H - 2.6 * cm, tpl["title"].upper())
    c.setFont("Helvetica", 10)
    c.drawCentredString(W / 2, H - 3.35 * cm, tpl["subtitle"])
    c.setFont("Helvetica-Oblique", 9)
    c.drawCentredString(W / 2, H - 4.4 * cm, f"Certificate No. {cert['cert_no']}")

    # Awarded-to line
    c.setFillColor(black)
    c.setFont("Helvetica", 11)
    c.drawCentredString(W / 2, H - 6.6 * cm, "This certificate is issued to")
    c.setFillColor(PRIMARY)
    c.setFont("Helvetica-Bold", 20)
    c.drawCentredString(W / 2, H - 7.8 * cm, cert["institution_name"][:55])

    # Body paragraph — soft-wrap
    body = _render_body(tpl["body_template"], cert.get("fields", {}))
    c.setFillColor(black)
    c.setFont("Helvetica", 10)
    _draw_wrapped(c, body, 2.5 * cm, H - 9.4 * cm,
                   W - 5 * cm, leading=0.45 * cm, max_lines=8)

    # Metrics row
    y_metrics = H - 15.5 * cm
    metrics = tpl["metrics"] or [("Issued", "{issued_at}")]
    box_w = (W - 5 * cm) / max(len(metrics), 1)
    for i, (label, value_tpl) in enumerate(metrics):
        val = _render_body(value_tpl, cert.get("fields", {}))
        x = 2.5 * cm + i * box_w
        c.setStrokeColor(BORDER)
        c.setFillColor(BG)
        c.rect(x, y_metrics, box_w - 0.3 * cm, 2.3 * cm, fill=1, stroke=1)
        c.setFillColor(MUTED)
        c.setFont("Helvetica", 7)
        c.drawCentredString(x + box_w / 2, y_metrics + 1.6 * cm, label.upper())
        c.setFillColor(PRIMARY)
        c.setFont("Helvetica-Bold", 15)
        c.drawCentredString(x + box_w / 2, y_metrics + 0.7 * cm, str(val)[:20])

    # Footer note
    c.setFillColor(MUTED)
    c.setFont("Helvetica-Oblique", 8)
    _draw_wrapped(c, tpl["footer_note"], 2.5 * cm, 5.5 * cm,
                   W - 5 * cm, leading=0.4 * cm, max_lines=3)

    # QR + verification block
    _draw_qr(c, verify_url, 2 * cm, 1.7 * cm, 2.6 * cm)
    c.setFillColor(MUTED)
    c.setFont("Helvetica", 8)
    c.drawString(5 * cm, 3.6 * cm, "Verify authenticity at:")
    c.setFillColor(black)
    c.setFont("Helvetica-Bold", 8)
    c.drawString(5 * cm, 3.2 * cm, verify_url[:60])

    # Issuer + signatory
    c.setFillColor(MUTED)
    c.setFont("Helvetica", 8)
    c.drawRightString(W - 2.5 * cm, 3.6 * cm,
                       f"Issued by {tenant.get('name', 'Rescigo Health')}")
    c.drawRightString(W - 2.5 * cm, 3.2 * cm,
                       f"on {cert['issued_at'][:10]}")
    c.setStrokeColor(black)
    c.line(W - 7 * cm, 2.3 * cm, W - 2.5 * cm, 2.3 * cm)
    c.setFont("Helvetica", 8)
    c.drawCentredString(W - 4.75 * cm, 2 * cm, "Authorised Signatory")

    c.showPage()
    c.save()
    return buf.getvalue()


def _draw_wrapped(c, text: str, x: float, y: float, width: float,
                   leading: float, max_lines: int = 6, font_size: int = 10):
    """Naive word-wrap — good enough for A4 certificate copy."""
    from reportlab.pdfbase.pdfmetrics import stringWidth
    words = text.split()
    line = ""
    lines_used = 0
    for w in words:
        candidate = f"{line} {w}".strip()
        if stringWidth(candidate, "Helvetica", font_size) > width:
            c.drawString(x, y, line)
            y -= leading
            lines_used += 1
            line = w
            if lines_used >= max_lines - 1:
                break
        else:
            line = candidate
    if line and lines_used < max_lines:
        c.drawString(x, y, line)


# ============= Endpoints =============
@router.get("/institutional-cert-types")
async def list_types(user: dict = Depends(get_current_user)):
    """List the 6 preset certificate templates + their placeholder fields
    so the frontend can build an appropriate form."""
    out = []
    for k, v in CERT_TYPES.items():
        # infer placeholders used in the body_template
        placeholders = set()
        buf = v["body_template"]
        i = 0
        while i < len(buf):
            if buf[i] == "{":
                j = buf.find("}", i)
                if j > 0:
                    placeholders.add(buf[i + 1:j])
                    i = j
            i += 1
        for _, vtpl in v["metrics"]:
            if "{" in vtpl:
                placeholders.add(vtpl.strip("{}"))
        out.append({
            "type_id": v["type_id"],
            "title": v["title"],
            "subtitle": v["subtitle"],
            "audience": v["audience"],
            "prefix": v["prefix"],
            "placeholders": sorted(placeholders),
        })
    return out


@router.post("/institutional-certs")
async def create_cert(body: InstitutionalCertIn,
                       user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN))):
    if body.cert_type not in CERT_TYPES:
        raise HTTPException(400, f"Unknown cert_type '{body.cert_type}'")
    tpl = CERT_TYPES[body.cert_type]
    cert = {
        "id": new_id(),
        "tenant_id": user["tenant_id"],
        "cert_type": body.cert_type,
        "cert_no": await _next_serial(user["tenant_id"], tpl["prefix"]),
        "institution_name": body.institution_name,
        "contact_email": body.contact_email,
        "fields": body.fields,
        "issued_by": user["id"],
        "issued_at": now_iso(),
    }
    await db.institutional_certs.insert_one(cert)
    await audit(user["tenant_id"], user["id"], "inst_cert.create",
                cert["cert_no"], meta={"type": body.cert_type})
    cert.pop("_id", None)
    return cert


@router.get("/institutional-certs")
async def list_certs(cert_type: Optional[str] = None,
                     user: dict = Depends(get_current_user)):
    q = {"tenant_id": user["tenant_id"]}
    if cert_type:
        q["cert_type"] = cert_type
    return await db.institutional_certs.find(q, {"_id": 0}).sort(
        "issued_at", -1
    ).to_list(1000)


@router.get("/institutional-certs/{cid}")
async def get_cert(cid: str, user: dict = Depends(get_current_user)):
    doc = await db.institutional_certs.find_one(
        {"id": cid, "tenant_id": user["tenant_id"]}, {"_id": 0},
    )
    if not doc:
        raise HTTPException(404, "Not found")
    return doc


@router.get("/institutional-certs/{cid}/pdf")
async def cert_pdf(cid: str, user: dict = Depends(get_current_user)):
    doc = await db.institutional_certs.find_one(
        {"id": cid, "tenant_id": user["tenant_id"]}, {"_id": 0},
    )
    if not doc:
        raise HTTPException(404, "Not found")
    tenant = await db.tenants.find_one({"id": user["tenant_id"]}, {"_id": 0}) or {}
    base = os.environ.get("PUBLIC_APP_URL", "").rstrip("/") or "https://www.rescigo.in"
    verify_url = f"{base}/verify/institutional-cert/{doc['cert_no']}"
    pdf = _render_pdf(doc, tenant, verify_url)
    return StreamingResponse(
        io.BytesIO(pdf), media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{doc["cert_no"]}.pdf"'},
    )


@router.get("/institutional-cert-verify/{cert_no}")
async def verify_cert(cert_no: str):
    """Public — no auth. QR verification endpoint."""
    doc = await db.institutional_certs.find_one({"cert_no": cert_no}, {"_id": 0})
    if not doc:
        raise HTTPException(404, "Certificate not found")
    tpl = CERT_TYPES.get(doc.get("cert_type"), {})
    return {
        "cert_no": doc["cert_no"],
        "type": doc.get("cert_type"),
        "type_title": tpl.get("title"),
        "institution_name": doc.get("institution_name"),
        "issued_at": doc.get("issued_at"),
        "verified": True,
    }


@router.delete("/institutional-certs/{cid}")
async def delete_cert(cid: str,
                      user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN))):
    res = await db.institutional_certs.delete_one(
        {"id": cid, "tenant_id": user["tenant_id"]},
    )
    if res.deleted_count == 0:
        raise HTTPException(404, "Not found")
    await audit(user["tenant_id"], user["id"], "inst_cert.delete", cid)
    return {"success": True}
