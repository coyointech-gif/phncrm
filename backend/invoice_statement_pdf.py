"""Detailed-invoice appendix: payment audit trail, QR bags (this invoice + remaining stock) and total dues."""
import io

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from pdf_service import fmt_dmy, fmt_dmy_hm

RED = colors.HexColor("#B91C1C")
_ss = getSampleStyleSheet()
H = _ss["Heading3"]
H.textColor = RED
SMALL = _ss["BodyText"].clone("small", fontSize=7.2, leading=9)
NOTE = _ss["BodyText"].clone("note", fontSize=8, leading=10, textColor=colors.HexColor("#555555"))


def _rs(v) -> str:
    try:
        return f"Rs. {float(v or 0):,.2f}"
    except (TypeError, ValueError):
        return "—"


def _p(v) -> Paragraph:
    return Paragraph(str(v) if v not in (None, "", []) else "—", SMALL)


def _table(head, rows, widths):
    t = Table([[_p(h) for h in head]] + [[_p(c) for c in r] for r in rows], colWidths=widths, repeatRows=1)
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#FDECEC")),
        ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#DDDDDD")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    return t


def build_statement_pdf(inv: dict, tenant: dict) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=1.4 * cm, rightMargin=1.4 * cm, topMargin=1.4 * cm, bottomMargin=1.4 * cm,
                            title=f"{inv.get('invoice_no')} payment & bags statement")
    el = [Paragraph(f"PAYMENT, BAGS & DUES STATEMENT — {inv.get('invoice_no')}", _ss["Heading2"]),
          Paragraph(f"{tenant.get('name', 'Rescigo Health')} · Customer: {(inv.get('customer') or {}).get('name', '—')} · "
                    f"Invoice total {_rs(inv.get('total'))} · Status: {str(inv.get('payment_status') or '—').upper()}", NOTE),
          Spacer(1, 8)]

    # Payments
    el.append(Paragraph("Payment details", H))
    pays = inv.get("_payments") or []
    if pays:
        el.append(_table(
            ["Date / time", "Amount", "Method", "Transaction type", "Transaction ID", "Verification", "Verified by", "Login", "Device / IP"],
            [[fmt_dmy_hm(p.get("paid_at") or p.get("created_at")), _rs(p.get("amount")), p.get("method"), p.get("txn_type"),
              p.get("txn_id"), p.get("verify_mode"), p.get("verified_by"), p.get("login"), p.get("device")] for p in pays],
            [2.1 * cm, 1.8 * cm, 1.6 * cm, 2.0 * cm, 2.6 * cm, 1.7 * cm, 2.2 * cm, 2.4 * cm, 1.8 * cm]))
        el.append(Paragraph("Verification: <b>System</b> = confirmed automatically by the payment gateway / wallet; "
                            "<b>Manual</b> = marked paid by the named staff member. Browsers do not expose hardware MAC addresses, "
                            "so the app's registered device ID and network IP are recorded instead.", NOTE))
    else:
        el.append(Paragraph("No payment has been recorded against this invoice yet.", NOTE))
    el.append(Spacer(1, 10))

    # QR bags on this invoice
    bags = inv.get("_qr_bags") or []
    el.append(Paragraph(f"QR-coded bags on this invoice ({len(bags)})", H))
    if bags:
        el.append(_table(["#", "QR code", "Category", "Waste", "Weight (kg)", "Status", "Collected at"],
                         [[i + 1, b.get("qr_code"), b.get("waste_category"), b.get("waste_name"), b.get("weight_kg") or b.get("weight"),
                           b.get("status"), fmt_dmy_hm(b.get("collected_at"))] for i, b in enumerate(bags)],
                         [0.8 * cm, 3.4 * cm, 2.2 * cm, 3.4 * cm, 2 * cm, 2.2 * cm, 4.2 * cm]))
    else:
        el.append(Paragraph("No QR bags are linked to this invoice.", NOTE))
    el.append(Spacer(1, 10))

    # Remaining bag stock with the customer
    rem = inv.get("_remaining_bags") or []
    el.append(Paragraph(f"Remaining bags with customer ({len(rem)})", H))
    if rem:
        by_cat = {}
        for b in rem:
            by_cat[b.get("waste_category") or "—"] = by_cat.get(b.get("waste_category") or "—", 0) + 1
        el.append(Paragraph(" · ".join(f"{k}: {v}" for k, v in by_cat.items()), NOTE))
        el.append(_table(["#", "QR code", "Category", "Status", "Issued on"],
                         [[i + 1, b.get("qr_code"), b.get("waste_category"), b.get("status"),
                           fmt_dmy(b.get("assigned_at") or b.get("delivered_at") or b.get("created_at"))] for i, b in enumerate(rem)],
                         [0.8 * cm, 5 * cm, 3.5 * cm, 3.5 * cm, 5.4 * cm]))
    else:
        el.append(Paragraph("No unused bags are currently issued to this customer.", NOTE))
    el.append(Spacer(1, 10))

    # Dues
    d = inv.get("_dues") or {}
    el.append(Paragraph("Total dues", H))
    rows = [[x.get("invoice_no"), fmt_dmy(x.get("date")), fmt_dmy(x.get("due_date")), _rs(x.get("total")), _rs(x.get("due"))] for x in d.get("invoices", [])]
    if rows:
        el.append(_table(["Invoice", "Date", "Due date", "Total", "Outstanding"], rows, [4 * cm, 3 * cm, 3 * cm, 4 * cm, 4.2 * cm]))
    t = Table([["This invoice outstanding", _rs(d.get("this_invoice"))], ["Other unpaid invoices", _rs(d.get("others"))],
               ["Wallet balance", _rs(d.get("wallet"))], ["TOTAL DUES", _rs(d.get("total"))]], colWidths=[9 * cm, 9.2 * cm])
    t.setStyle(TableStyle([("FONTNAME", (0, 3), (-1, 3), "Helvetica-Bold"), ("TEXTCOLOR", (0, 3), (-1, 3), RED),
                           ("LINEABOVE", (0, 3), (-1, 3), 0.8, RED), ("ALIGN", (1, 0), (1, -1), "RIGHT")]))
    el += [Spacer(1, 4), t]
    doc.build(el)
    return buf.getvalue()
