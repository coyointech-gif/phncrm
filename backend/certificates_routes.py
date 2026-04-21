"""Module 14: Certificates — CO₂ savings certificates with QR verification."""
import io
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from typing import Optional
from datetime import datetime, timezone
from reportlab.lib.pagesizes import A4
from reportlab.lib.colors import HexColor, black, white
from reportlab.lib.units import cm
from reportlab.pdfgen import canvas
from core import (
    db, get_current_user, audit, new_id, now_iso, require_roles,
    ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER,
)
from pdf_service import _draw_qr

router = APIRouter(tags=["certificates"])

PRIMARY = HexColor("#2D5A27")
ACCENT = HexColor("#C25D38")
BG = HexColor("#F7F6F2")
BORDER = HexColor("#E5E2D9")
MUTED = HexColor("#5C5A55")


class GenerateIn(BaseModel):
    customer_id: str
    period_start: str  # YYYY-MM-DD
    period_end: str    # YYYY-MM-DD


async def _next_cert_no(tenant_id: str) -> str:
    seq_doc = await db.cert_sequence.find_one_and_update(
        {"tenant_id": tenant_id},
        {"$inc": {"seq": 1}},
        upsert=True, return_document=True,
    )
    seq = seq_doc.get("seq", 1)
    yr = datetime.now(timezone.utc).strftime("%Y")
    return f"RSG-CERT-{yr}-{seq:06d}"


async def _compute_waste_for_customer(tenant_id: str, customer_id: str,
                                       start: str, end: str) -> dict:
    """Aggregate waste from customer's QR bags within period."""
    start_iso = f"{start}T00:00:00+00:00"
    end_iso = f"{end}T23:59:59+00:00"
    pipeline = [
        {"$match": {
            "tenant_id": tenant_id, "customer_id": customer_id,
            "status": {"$in": ["received", "processed"]},
            "received_at": {"$gte": start_iso, "$lte": end_iso},
        }},
        {"$group": {"_id": "$waste_type_id",
                    "kg": {"$sum": "$received_weight_kg"},
                    "bags": {"$sum": 1}}},
    ]
    rows = await db.qr_bags.aggregate(pipeline).to_list(200)
    wt_ids = [r["_id"] for r in rows if r["_id"]]
    wts = await db.waste_types.find(
        {"tenant_id": tenant_id, "id": {"$in": wt_ids}}, {"_id": 0}
    ).to_list(200)
    wmap = {w["id"]: w for w in wts}
    total_kg = 0.0
    total_co2 = 0.0
    total_bags = 0
    breakdown = []
    for r in rows:
        wt = wmap.get(r["_id"])
        name = wt["waste_name"] if wt else "Unclassified"
        kg = float(r["kg"] or 0)
        co2 = kg * float(wt.get("co2_factor", 0) if wt else 0)
        total_kg += kg
        total_co2 += co2
        total_bags += r["bags"]
        breakdown.append({"waste_name": name, "kg": round(kg, 2),
                          "co2_kg": round(co2, 2), "bags": r["bags"]})
    return {"total_kg": round(total_kg, 2), "total_co2_kg": round(total_co2, 2),
            "total_bags": total_bags, "breakdown": breakdown}


def _render_cert_pdf(cert: dict, customer: dict, tenant: dict, verify_url: str) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    W, H = A4

    # Outer green border
    c.setStrokeColor(PRIMARY)
    c.setLineWidth(3)
    c.rect(1 * cm, 1 * cm, W - 2 * cm, H - 2 * cm, fill=0, stroke=1)

    # Decorative header band
    c.setFillColor(PRIMARY)
    c.rect(1 * cm, H - 5 * cm, W - 2 * cm, 4 * cm, fill=1, stroke=0)
    c.setFillColor(white)
    c.setFont("Helvetica-Bold", 26)
    c.drawCentredString(W / 2, H - 2.7 * cm, "CERTIFICATE OF CONTRIBUTION")
    c.setFont("Helvetica", 11)
    c.drawCentredString(W / 2, H - 3.5 * cm, "Sustainable Waste Management · Rescigo Health")
    c.setFont("Helvetica-Oblique", 9)
    c.drawCentredString(W / 2, H - 4.4 * cm, f"Certificate No. {cert['cert_no']}")

    # Body
    c.setFillColor(black)
    c.setFont("Helvetica", 11)
    c.drawCentredString(W / 2, H - 6.5 * cm, "This certificate is proudly awarded to")

    c.setFillColor(PRIMARY)
    c.setFont("Helvetica-Bold", 22)
    c.drawCentredString(W / 2, H - 8 * cm, customer.get("name", "—"))

    c.setFillColor(black)
    c.setFont("Helvetica", 10)
    c.drawCentredString(W / 2, H - 8.8 * cm,
                        f"for responsible waste segregation and collection "
                        f"from {cert['period_start']} to {cert['period_end']}")

    # Metrics row
    y = H - 11 * cm
    box_w = (W - 4 * cm) / 3
    for i, (label, value) in enumerate([
        ("WASTE PROCESSED", f"{cert['total_kg']} kg"),
        ("CO\u2082 SAVED", f"{cert['total_co2_kg']} kg"),
        ("BAGS COLLECTED", str(cert["total_bags"])),
    ]):
        x = 2 * cm + i * box_w
        c.setStrokeColor(BORDER)
        c.setFillColor(BG)
        c.rect(x, y, box_w - 0.3 * cm, 2.6 * cm, fill=1, stroke=1)
        c.setFillColor(MUTED)
        c.setFont("Helvetica", 7)
        c.drawCentredString(x + box_w / 2, y + 1.85 * cm, label)
        c.setFillColor(PRIMARY)
        c.setFont("Helvetica-Bold", 22)
        c.drawCentredString(x + box_w / 2, y + 0.85 * cm, value)

    # Breakdown table
    y -= 1 * cm
    c.setFillColor(MUTED)
    c.setFont("Helvetica-Bold", 8)
    c.drawString(2 * cm, y - 0.5 * cm, "WASTE BREAKDOWN")
    y -= 0.9 * cm
    c.setFillColor(black)
    c.setFont("Helvetica", 10)
    for b in cert.get("breakdown", [])[:6]:
        c.drawString(2 * cm, y, str(b["waste_name"])[:40])
        c.drawRightString(W - 8 * cm, y, f"{b['bags']} bags")
        c.drawRightString(W - 5 * cm, y, f"{b['kg']} kg")
        c.drawRightString(W - 2 * cm, y, f"{b['co2_kg']} kg CO\u2082")
        y -= 0.55 * cm
        if y < 5 * cm:
            break

    # QR + verification
    _draw_qr(c, verify_url, 2 * cm, 2 * cm, 2.8 * cm)
    c.setFillColor(MUTED)
    c.setFont("Helvetica", 8)
    c.drawString(5.2 * cm, 4.1 * cm, "Verify authenticity at:")
    c.setFillColor(black)
    c.setFont("Helvetica-Bold", 9)
    c.drawString(5.2 * cm, 3.7 * cm, verify_url[:60])

    c.setFillColor(MUTED)
    c.setFont("Helvetica", 7)
    c.drawRightString(W - 2.5 * cm, 3.7 * cm,
                      f"Issued by {tenant.get('name', 'Rescigo Health')}")
    c.drawRightString(W - 2.5 * cm, 3.3 * cm,
                      f"on {cert.get('issued_at', now_iso())[:10]}")

    # Authorised signatory
    c.setStrokeColor(black)
    c.line(W - 7 * cm, 2.5 * cm, W - 2.5 * cm, 2.5 * cm)
    c.setFillColor(MUTED)
    c.setFont("Helvetica", 8)
    c.drawCentredString(W - 4.75 * cm, 2.2 * cm, "Authorised Signatory")

    c.showPage()
    c.save()
    return buf.getvalue()


# ============= Endpoints =============
@router.post("/certificates/generate")
async def generate(body: GenerateIn,
                    user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    tid = user["tenant_id"]
    customer = await db.customers.find_one({"id": body.customer_id, "tenant_id": tid}, {"_id": 0})
    if not customer:
        raise HTTPException(404, "Customer not found")
    if body.period_start > body.period_end:
        raise HTTPException(400, "period_start must be <= period_end")
    # idempotency-ish: one certificate per customer per period
    existing = await db.certificates.find_one(
        {"tenant_id": tid, "customer_id": body.customer_id,
         "period_start": body.period_start, "period_end": body.period_end},
        {"_id": 0},
    )
    if existing:
        raise HTTPException(400, f"Certificate already exists: {existing['cert_no']}")
    waste = await _compute_waste_for_customer(tid, body.customer_id,
                                               body.period_start, body.period_end)
    cert = {
        "id": new_id(),
        "tenant_id": tid,
        "cert_no": await _next_cert_no(tid),
        "customer_id": body.customer_id,
        "customer_snapshot": {"id": customer["id"], "name": customer["name"],
                              "phone": customer.get("phone")},
        "period_start": body.period_start,
        "period_end": body.period_end,
        **waste,
        "issued_by": user["id"],
        "issued_at": now_iso(),
    }
    await db.certificates.insert_one(cert)
    await audit(tid, user["id"], "cert.generate", cert["cert_no"],
                meta={"customer_id": body.customer_id, "total_kg": waste["total_kg"]})
    cert.pop("_id", None)
    return cert


@router.get("/certificates")
async def list_certificates(customer_id: Optional[str] = None,
                             user: dict = Depends(get_current_user)):
    q = {"tenant_id": user["tenant_id"]}
    if customer_id:
        q["customer_id"] = customer_id
    return await db.certificates.find(q, {"_id": 0}).sort("issued_at", -1).to_list(500)


@router.get("/certificates/{cid}")
async def get_certificate(cid: str, user: dict = Depends(get_current_user)):
    cert = await db.certificates.find_one({"id": cid, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not cert:
        raise HTTPException(404, "Not found")
    return cert


@router.get("/certificates/{cid}/pdf")
async def certificate_pdf(cid: str, user: dict = Depends(get_current_user)):
    cert = await db.certificates.find_one({"id": cid, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not cert:
        raise HTTPException(404, "Not found")
    tenant = await db.tenants.find_one({"id": user["tenant_id"]}, {"_id": 0}) or {}
    verify_url = f"/verify/cert/{cert['cert_no']}"
    pdf = _render_cert_pdf(cert, cert["customer_snapshot"], tenant, verify_url)
    return StreamingResponse(
        io.BytesIO(pdf), media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{cert["cert_no"]}.pdf"'},
    )


@router.get("/certificates/verify/{cert_no}")
async def verify(cert_no: str):
    """Public — no auth. Minimal payload for QR / portal verification."""
    cert = await db.certificates.find_one({"cert_no": cert_no}, {"_id": 0})
    if not cert:
        raise HTTPException(404, "Certificate not found")
    return {
        "cert_no": cert["cert_no"],
        "customer_name": cert["customer_snapshot"].get("name"),
        "period_start": cert["period_start"],
        "period_end": cert["period_end"],
        "total_kg": cert["total_kg"],
        "total_co2_kg": cert["total_co2_kg"],
        "issued_at": cert["issued_at"],
        "verified": True,
    }
