"""Partner billing counter (POS invoices), monthly payout statements and the 9 PM end-of-day takings alert."""
import asyncio
import io
import re
from calendar import monthrange
from datetime import datetime
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from core import db, new_id, now_iso
from service_partners_routes import get_current_partner
from care5_routes import IST, KINDS, compute_takings
from brand_pdf import HEADER_SPACE, get_brand, page_cb

router = APIRouter(tags=["care"])


def _owner(ctx):
    p = ctx["partner"]
    if p.get("subcategory") not in KINDS:
        raise HTTPException(403, "Billing is available for doctors, labs and pharmacies")
    if (ctx["user"].get("role") or "") == "op_desk":
        raise HTTPException(403, "Only the owner can do this")
    return p


# ---------------- POS billing counter ----------------
class BillLine(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    medicine_id: Optional[str] = None
    test_id: Optional[str] = None
    hsn: Optional[str] = Field(None, max_length=12)
    batch: Optional[str] = Field(None, max_length=30)
    qty: float = Field(gt=0, le=10000)
    unit_price: float = Field(ge=0, le=500000)
    discount_pct: float = Field(0, ge=0, le=100)
    gst_pct: float = Field(0, ge=0, le=28)


class BillIn(BaseModel):
    customer_name: Optional[str] = Field(None, max_length=80)
    customer_phone: Optional[str] = Field(None, max_length=15)
    doctor_name: Optional[str] = Field(None, max_length=80)
    items: List[BillLine] = Field(min_length=1, max_length=80)
    payment_method: str = Field(pattern="^(cash|upi|card)$")
    notes: Optional[str] = Field(None, max_length=300)


def _calc(items: List[BillLine]):
    rows, gst_by = [], {}
    for i in items:
        gross = i.qty * i.unit_price
        disc = round(gross * i.discount_pct / 100, 2)
        amt = round(gross - disc, 2)
        taxable = round(amt / (1 + i.gst_pct / 100), 2)
        tax = round(amt - taxable, 2)
        gst_by[i.gst_pct] = gst_by.get(i.gst_pct, 0) + tax
        rows.append({**i.model_dump(), "gross": round(gross, 2), "discount": disc, "taxable": taxable, "gst": tax, "amount": amt})
    total = round(sum(r["amount"] for r in rows), 2)
    return rows, {"gross": round(sum(r["gross"] for r in rows), 2), "discount": round(sum(r["discount"] for r in rows), 2),
                  "taxable": round(sum(r["taxable"] for r in rows), 2), "gst": round(sum(r["gst"] for r in rows), 2),
                  "gst_split": [{"rate": k, "cgst": round(v / 2, 2), "sgst": round(v / 2, 2)} for k, v in sorted(gst_by.items()) if v],
                  "round_off": round(round(total) - total, 2), "total": float(round(total))}


@router.post("/service-partners/me/pos/bills")
async def create_bill(body: BillIn, ctx=Depends(get_current_partner)):
    from mdb_stock import consume_fefo, saleable_qty
    p = _owner(ctx)
    need: dict = {}
    for i in body.items:
        if i.medicine_id:
            if i.qty != int(i.qty):
                raise HTTPException(400, f"Use whole units for {i.name}")
            need[i.medicine_id] = (need.get(i.medicine_id, (0, i.name))[0] + int(i.qty), i.name)
    for mid, (q, name) in need.items():
        if (have := await saleable_qty(p["id"], mid)) < q:
            raise HTTPException(400, f"Only {have} of {name} in stock")
    rows, t = _calc(body.items)
    now = datetime.now(IST)
    seq = await db.counters.find_one_and_update({"_id": f"pos:{p['id']}:{now:%y%m}"}, {"$inc": {"n": 1}}, upsert=True, return_document=True)
    prefix = re.sub(r"[^A-Z]", "", (p.get("business_name") or p["name"]).upper())[:3] or "INV"
    phone = re.sub(r"\D", "", body.customer_phone or "")[-10:] or None
    cust = phone and await db.customers.find_one({"tenant_id": p["tenant_id"], "phone": {"$regex": phone + "$"}}, {"_id": 0, "id": 1})
    doc = {"id": new_id(), "bill_no": f"{prefix}-{now:%y%m}-{seq['n']:04d}", "tenant_id": p["tenant_id"], "partner_id": p["id"], "partner_kind": p.get("subcategory"),
           "customer_name": (body.customer_name or "").strip() or "Walk-in customer", "customer_phone": phone, "customer_id": (cust or {}).get("id"),
           "doctor_name": body.doctor_name, "items": rows, **t, "payment_method": body.payment_method, "notes": body.notes, "status": "paid",
           "created_by": ctx["user"].get("name") or ctx["user"].get("email"), "created_at": now_iso()}
    await db.pos_bills.insert_one(doc)
    doc.pop("_id", None)
    for i in body.items:
        if i.medicine_id:
            await consume_fefo(p["id"], i.medicine_id, int(round(i.qty)), doc["id"])
    return doc


@router.get("/service-partners/me/pos/bills")
async def list_bills(day: Optional[str] = None, q: str = "", ctx=Depends(get_current_partner)):
    from care5_routes import _day_range
    p = _owner(ctx)
    day = day or datetime.now(IST).date().isoformat()
    try:
        lo, hi = _day_range(day, 1)
    except ValueError:
        raise HTTPException(400, "Use a YYYY-MM-DD date")
    flt = {"partner_id": p["id"], "created_at": {"$gte": lo, "$lt": hi}}
    if q.strip():
        rq = re.escape(q.strip())
        flt["$or"] = [{"bill_no": {"$regex": rq, "$options": "i"}}, {"customer_name": {"$regex": rq, "$options": "i"}}, {"customer_phone": {"$regex": rq}}]
    rows = await db.pos_bills.find(flt, {"_id": 0}).sort("created_at", -1).to_list(500)
    day_rows = rows if not q.strip() else await db.pos_bills.find({"partner_id": p["id"], "created_at": {"$gte": lo, "$lt": hi}}, {"_id": 0, "status": 1, "total": 1, "gst": 1, "discount": 1, "payment_method": 1}).to_list(2000)
    paid = [r for r in day_rows if r["status"] == "paid"]
    by = {m: round(sum(r["total"] for r in paid if r["payment_method"] == m), 2) for m in ("cash", "upi", "card")}
    return {"day": day, "bills": rows, "summary": {"count": len(paid), "total": round(sum(r["total"] for r in paid), 2), "gst": round(sum(r["gst"] for r in paid), 2),
                                                    "discount": round(sum(r["discount"] for r in paid), 2), "voided": len(day_rows) - len(paid), **by}}


class VoidIn(BaseModel):
    reason: str = Field(min_length=3, max_length=200)


@router.post("/service-partners/me/pos/bills/{bid}/void")
async def void_bill(bid: str, body: VoidIn, ctx=Depends(get_current_partner)):
    from mdb_stock import restore_order
    p = _owner(ctx)
    r = await db.pos_bills.update_one({"id": bid, "partner_id": p["id"], "status": "paid"},
                                      {"$set": {"status": "void", "void_reason": body.reason, "voided_at": now_iso(), "voided_by": ctx["user"].get("name")}})
    if not r.modified_count:
        raise HTTPException(404, "Bill not found or already void")
    await restore_order(bid)
    return {"ok": True}


def _e(v) -> str:
    from xml.sax.saxutils import escape
    return escape(str(v or ""))


def _bill_pdf(b: dict, brand: dict) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import cm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    sm = getSampleStyleSheet()["BodyText"].clone("sm", fontSize=9, leading=12)
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=1.6 * cm, rightMargin=1.6 * cm, topMargin=HEADER_SPACE, bottomMargin=1.8 * cm, title=b["bill_no"])
    head = Table([[Paragraph(f"<b>{_e(brand['name'])}</b><br/>{_e(brand.get('address'))}<br/>{_e(brand.get('phone'))}"
                             + (f"<br/>GSTIN: {_e(brand['gst_no'])}" if brand.get("gst_no") else ""), sm),
                   Paragraph(f"<para alignment='right'><b><font size=12>{'VOID · ' if b['status'] == 'void' else ''}TAX INVOICE</font></b><br/>{b['bill_no']}<br/>"
                             f"{datetime.fromisoformat(b['created_at']).astimezone(IST):%d %b %Y, %I:%M %p}</para>", sm)]], colWidths=[10 * cm, 7.8 * cm])
    el = [head, Spacer(1, 6), Paragraph(f"Bill to: <b>{_e(b['customer_name'])}</b>{(' · ' + _e(b['customer_phone'])) if b.get('customer_phone') else ''}"
                                        + (f" &nbsp; Doctor: {_e(b['doctor_name'])}" if b.get("doctor_name") else ""), sm), Spacer(1, 6)]
    rows = [["#", "Item", "Batch", "Qty", "Rate", "Disc", "GST", "Amount"]]
    for n, i in enumerate(b["items"], 1):
        rows.append([n, Paragraph(_e(i["name"]), sm), i.get("batch") or "", f"{i['qty']:g}", f"{i['unit_price']:.2f}", f"{i['discount']:.2f}", f"{i['gst_pct']:g}%", f"{i['amount']:.2f}"])
    t = Table(rows, colWidths=[0.8 * cm, 6.6 * cm, 2 * cm, 1.2 * cm, 1.8 * cm, 1.6 * cm, 1.4 * cm, 2.4 * cm], repeatRows=1)
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#FDECEC")), ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#DDDDDD")),
                           ("FONTSIZE", (0, 0), (-1, -1), 8.5), ("ALIGN", (3, 0), (-1, -1), "RIGHT"), ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
    el += [t, Spacer(1, 8)]
    tot = [["Gross", f"{b['gross']:.2f}"], ["Discount", f"- {b['discount']:.2f}"], ["Taxable value", f"{b['taxable']:.2f}"]]
    tot += [[f"CGST {g['rate'] / 2:g}% + SGST {g['rate'] / 2:g}%", f"{g['cgst'] + g['sgst']:.2f}"] for g in b["gst_split"]]
    tot += [["Round off", f"{b['round_off']:.2f}"], ["TOTAL (Rs)", f"{b['total']:.2f}"], ["Paid by", b["payment_method"].upper()]]
    tt = Table(tot, colWidths=[5 * cm, 3 * cm], hAlign="RIGHT")
    tt.setStyle(TableStyle([("FONTSIZE", (0, 0), (-1, -1), 9), ("ALIGN", (1, 0), (1, -1), "RIGHT"), ("FONTNAME", (0, -2), (-1, -2), "Helvetica-Bold"),
                            ("LINEABOVE", (0, -2), (-1, -2), 0.8, colors.black)]))
    el += [tt, Spacer(1, 14), Paragraph("Prices are inclusive of GST. Thank you!" + (f"<br/>{_e(b['notes'])}" if b.get("notes") else ""), sm)]
    doc.build(el, onFirstPage=page_cb(brand), onLaterPages=page_cb(brand))
    return buf.getvalue()


@router.get("/service-partners/me/pos/bills/{bid}/pdf")
async def bill_pdf(bid: str, ctx=Depends(get_current_partner)):
    p = _owner(ctx)
    b = await db.pos_bills.find_one({"id": bid, "partner_id": p["id"]}, {"_id": 0})
    if not b:
        raise HTTPException(404, "Bill not found")
    pdf = await asyncio.to_thread(_bill_pdf, b, await get_brand(p["id"]))
    return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": f'inline; filename="{b["bill_no"]}.pdf"'})


# ---------------- Monthly payout statement ----------------
async def _statement(p: dict, month: str) -> dict:
    if not re.match(r"^\d{4}-(0[1-9]|1[0-2])$", month or ""):
        raise HTTPException(400, "Use a YYYY-MM month")
    y, m = map(int, month.split("-"))
    t = await compute_takings(p, f"{month}-01", monthrange(y, m)[1])
    from care5_routes import _day_range
    lo, hi = _day_range(f"{month}-01", monthrange(y, m)[1])
    pays = await db.care_payouts.find({"partner_id": p["id"], "paid_at": {"$gte": lo, "$lt": hi}}, {"_id": 0}).sort("paid_at", 1).to_list(200)
    settled = round(sum(float(x.get("amount") or 0) for x in pays), 2)
    pos = sum(r["amount"] for r in t["rows"] if r["kind"] == "pos")
    return {"month": month, "partner": {"name": p.get("business_name") or p["name"], "kind": p.get("subcategory"), "gst_no": p.get("gst_no")},
            "count": t["count"], "totals": t["totals"], "counter": t["counter"], "app": t["app"], "by_method": t["by_method"], "rates": t["rates"],
            "own_billing": round(pos, 2), "settlement": t["settlement"], "payouts": pays, "settled": settled, "balance": round(t["settlement"] - settled, 2),
            "rows": sorted(t["rows"], key=lambda r: r["at"])}


@router.get("/service-partners/me/statement")
async def statement(month: str, ctx=Depends(get_current_partner)):
    return await _statement(_owner(ctx), month)


def _statement_pdf(s: dict, brand: dict) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import cm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    sm = getSampleStyleSheet()["BodyText"].clone("sm", fontSize=9, leading=12)
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=1.6 * cm, rightMargin=1.6 * cm, topMargin=HEADER_SPACE, bottomMargin=1.8 * cm, title=f"Statement {s['month']}")
    tt = s["totals"]
    rs = lambda v: f"Rs {v:,.2f}"  # noqa: E731
    grid = TableStyle([("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#DDDDDD")), ("FONTSIZE", (0, 0), (-1, -1), 9), ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
                       ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#FDECEC"))])
    el = [Paragraph(f"<b><font size=13>Payout statement · {datetime.strptime(s['month'], '%Y-%m'):%B %Y}</font></b>", sm),
          Paragraph(f"{_e(s['partner']['name'])} ({s['partner']['kind']}){(' · GSTIN ' + s['partner']['gst_no']) if s['partner'].get('gst_no') else ''}", sm), Spacer(1, 8)]
    coll = [["Collections", "Counter", "App", "Total"]] + [[k.upper(), rs(s["counter"].get(k, 0)), rs(s["app"].get(k, 0)), rs(s["by_method"].get(k, 0))] for k in ("cash", "upi", "card")]
    coll += [["Wallet / other online", "-", rs(s["app"]["wallet"] + s["app"]["netbanking"] + s["app"]["online"]), rs(s["by_method"]["wallet"] + s["by_method"]["other_online"])],
             ["Total", rs(s["counter"]["total"]), rs(s["app"]["total"]), rs(tt["gross"])]]
    t1 = Table(coll, colWidths=[6 * cm, 3.8 * cm, 3.8 * cm, 4.2 * cm])
    t1.setStyle(grid)
    fees = [["Fees & settlement", "Amount"], [f"Rescigo commission ({s['rates']['commission_pct']}%)", rs(tt["commission"])], ["GST on commission", rs(tt["gst"])],
            [f"Payment gateway fee ({s['rates']['gateway_fee_pct']}% on app payments)", rs(tt["gateway_fee"])], ["Your own walk-in billing (no commission)", rs(s["own_billing"])],
            ["Rescigo holds for you (app payments after fees)", rs(tt["owed_to_partner"])], ["You owe Rescigo (commission + GST on counter money)", rs(tt["owed_by_partner"])],
            ["Net settlement for the month", rs(s["settlement"])], ["Settlements made this month", rs(s["settled"])],
            ["Balance " + ("payable to you" if s["balance"] >= 0 else "payable to Rescigo"), rs(abs(s["balance"]))]]
    t2 = Table(fees, colWidths=[13 * cm, 4.8 * cm])
    t2.setStyle(TableStyle(grid.getCommands() + [("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold")]))
    el += [t1, Spacer(1, 10), t2, Spacer(1, 10)]
    if s["payouts"]:
        pr = [["Date", "Direction", "Reference", "Amount"]] + [[x["paid_at"][:10], (x.get("direction") or "paid_to_partner").replace("_", " "), x.get("ref") or "", rs(float(x["amount"]))] for x in s["payouts"]]
        t3 = Table(pr, colWidths=[3 * cm, 6 * cm, 4.8 * cm, 4 * cm])
        t3.setStyle(grid)
        el += [Paragraph("<b>Settlements</b>", sm), t3, Spacer(1, 10)]
    tx = [["Date", "Ref", "Where", "Method", "Amount", "Fees", "Your share"]] + [
        [r["at"][:10], r["ref"], "App" if r["channel"] == "app" else "Counter", r["method"].upper(), rs(r["amount"]), rs(r["commission"] + r["gst"] + r["gateway_fee"]), rs(r["partner_net"])]
        for r in s["rows"]]
    t4 = Table(tx, colWidths=[2.2 * cm, 3.8 * cm, 1.8 * cm, 2 * cm, 2.7 * cm, 2.5 * cm, 2.8 * cm], repeatRows=1)
    t4.setStyle(TableStyle(grid.getCommands() + [("FONTSIZE", (0, 0), (-1, -1), 8)]))
    el += [Paragraph(f"<b>Transactions ({len(s['rows'])})</b>", sm), t4]
    doc.build(el, onFirstPage=page_cb(brand), onLaterPages=page_cb(brand))
    return buf.getvalue()


@router.get("/service-partners/me/statement.pdf")
async def statement_pdf(month: str, ctx=Depends(get_current_partner)):
    p = _owner(ctx)
    s = await _statement(p, month)
    brand = {**await get_brand(p["id"]), "mode": "co_brand"}
    pdf = await asyncio.to_thread(_statement_pdf, s, brand)
    return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="Rescigo-statement-{month}.pdf"'})


# ---------------- 9 PM end-of-day takings alert ----------------
async def eod_sweep(force: bool = False):
    from mdb_compliance import partner_alert
    now = datetime.now(IST)
    day = now.date().isoformat()
    if not force and now.hour < 21:
        return 0
    try:
        await db.cron_runs.insert_one({"_id": f"eod-takings-{day}", "at": now_iso()})
    except Exception:  # noqa: BLE001 — already sent today
        if not force:
            return 0
    n = 0
    async for p in db.service_partners.find({"subcategory": {"$in": list(KINDS)}, "is_active": {"$ne": False}}, {"_id": 0}):
        t = await compute_takings(p, day, 1)
        if not t["count"]:
            continue
        st = t["settlement"]
        due = f"you owe Rescigo ₹{-st:,.2f}" if st < 0 else f"Rescigo owes you ₹{st:,.2f}"
        await partner_alert(p["tenant_id"], p["id"], "eod_takings",
                            f"Today's takings ₹{t['totals']['gross']:,.2f} — counter ₹{t['counter']['total']:,.2f}, app ₹{t['app']['total']:,.2f} "
                            f"({t['count']} payments). Settlement: {due}.", None, dedupe=f"eod:{p['id']}:{day}")
        n += 1
    return n
