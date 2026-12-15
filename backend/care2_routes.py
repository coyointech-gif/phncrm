"""Rescigo Care phase 2: partner dashboards, vitals & notes, e-Rx PDF, shareable health timeline,
15-min teleconsult reminders, OP-desk staff, Google Meet links per booking."""
import io
import logging
import os
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, EmailStr, Field

from care_routes import doctor_only, money_split
from core import db, get_current_customer, new_id, now_iso
from customer_alerts import EVENTS, notify_customer
from service_partners_routes import get_current_partner

log = logging.getLogger("rescigo.care2")
partner_router = APIRouter(prefix="/service-partners/me/care", tags=["care2"])
cust_router = APIRouter(prefix="/me/care", tags=["care2"])
public_router = APIRouter(prefix="/public", tags=["care2"])
IST = timezone(timedelta(hours=5, minutes=30))

EVENTS.update({
    "tele_reminder": ("booking", "Your video consult starts soon", "{ref} begins in about 15 minutes.", True, "Open waiting room",
                      "Keep your phone charged and find a quiet spot."),
})


def _today() -> str:
    return datetime.now(IST).strftime("%Y-%m-%d")


def _month_start() -> str:
    return datetime.now(IST).strftime("%Y-%m-01")


async def _earnings(p: dict, coll: str, q: dict, field: str) -> dict:
    gross = 0.0
    async for r in db[coll].find(q, {"_id": 0, field: 1}):
        gross += float(r.get(field) or 0)
    m = await money_split(p["tenant_id"], p, gross)
    return {"gross": round(gross, 2), "commission_pct": m["commission_pct"], "commission": m["commission"], "gst": m["gst"], "net": m["partner_net"]}


def _trend(rows: list, key: str = "created_at", val: Optional[str] = None) -> list:
    days = [(datetime.now(IST) - timedelta(days=i)).strftime("%Y-%m-%d") for i in range(6, -1, -1)]
    agg = {d: 0.0 for d in days}
    for r in rows:
        d = str(r.get(key) or "")[:10]
        if d in agg:
            agg[d] += float(r.get(val) or 0) if val else 1
    return [{"date": d, "value": round(v, 2)} for d, v in agg.items()]


# ───────────────────────── dashboards
@partner_router.get("/dashboard")
async def dashboard(ctx: dict = Depends(get_current_partner)):
    p, sub = ctx["partner"], ctx["partner"].get("subcategory")
    today, ms = _today(), _month_start()
    week = (datetime.now(IST) - timedelta(days=7)).strftime("%Y-%m-%d")
    out = {"kind": sub, "role": ctx["user"].get("role") or "owner", "partner": {"id": p["id"], "name": p["name"], "address": p.get("address"),
           "city": p.get("city"), "verified": p.get("is_verified", True), "op_tv_slug": p.get("op_tv_slug")}, "user": {"name": ctx["user"].get("name"), "email": ctx["user"].get("email")}}
    if sub == "doctor":
        prof = await db.doctor_profiles.find_one({"partner_id": p["id"]}, {"_id": 0}) or {}
        rows = await db.health_bookings.find({"partner_id": p["id"], "type": "doctor", "details.direct_rx": {"$ne": True}, "$or": [{"details.slot_date": today}, {"details.instant": True, "created_at": {"$gte": today}}]},
                                             {"_id": 0}).to_list(500)
        mode = lambda b: "instant" if b["details"].get("instant") else b["details"].get("mode") or "teleconsult"  # noqa: E731
        live = [b for b in rows if b["status"] not in ("cancelled", "expired")]
        fu = await db.e_prescriptions.count_documents({"doctor_id": p["id"], "followup_date": {"$gte": today}})
        chats = await db.care_chat.count_documents({"doctor_id": p["id"], "from": "patient", "read_by_doctor": {"$ne": True}})
        out.update({
            "profile": {"specialty": prof.get("specialty"), "registration_no": prof.get("registration_no"), "photo_url": prof.get("photo_url") or p.get("logo_url"),
                        "instant_online": prof.get("instant_online", False), "schedule": prof.get("schedule") or prof.get("availability") or [],
                        "google_meet": bool(prof.get("google_refresh_token_enc")), "google_email": prof.get("google_email")},
            "stats": {"appointments": len(live), "clinic": sum(mode(b) == "clinic" for b in live), "video": sum(mode(b) == "teleconsult" for b in live),
                      "instant": sum(mode(b) == "instant" for b in live), "completed": sum(b["status"] == "completed" for b in live),
                      "in_consult": sum(b["status"] == "in_progress" or b["details"].get("op_status") == "in_consult" for b in live),
                      "waiting": sum(b["details"].get("op_status") in ("checked_in",) or (mode(b) != "clinic" and b["status"] == "confirmed") for b in live),
                      "followups": fu, "unread_chats": chats},
            "earnings": None if out["role"] == "op_desk" else await _earnings(p, "health_bookings", {"partner_id": p["id"], "payment_status": "paid", "created_at": {"$gte": ms}}, "amount"),
            "today": [{"id": b["id"], "no": b["no"], "mode": mode(b), "status": b["status"], "slot_time": b["details"].get("slot_time"),
                       "patient": b["details"].get("patient_name") or b.get("customer_name"), "age": b["details"].get("patient_age"),
                       "gender": b["details"].get("patient_gender"), "token_no": b["details"].get("token_no"), "op_status": b["details"].get("op_status"),
                       "payment_status": b.get("payment_status"), "reason": None if out["role"] == "op_desk" else b["details"].get("reason") or b["details"].get("symptoms"),
                       "meet_link": b["details"].get("meet_link")} for b in sorted(live, key=lambda x: x["details"].get("slot_time") or "99")],
        })
    elif sub == "pharmacy":
        st = {}
        async for r in db.prescriptions.find({"partner_id": p["id"]}, {"_id": 0, "status": 1}):
            st[r["status"]] = st.get(r["status"], 0) + 1
        ost = {}
        orders = await db.partner_orders.find({"partner_id": p["id"]}, {"_id": 0, "status": 1, "total": 1, "created_at": 1, "payment_status": 1}).to_list(5000)
        for o in orders:
            ost[o["status"]] = ost.get(o["status"], 0) + 1
        out.update({
            "stats": {"new": st.get("submitted", 0) + st.get("reviewing", 0), "quoted": st.get("quoted", 0), "accepted": ost.get("confirmed", 0) + ost.get("accepted", 0),
                      "preparing": ost.get("preparing", 0) + ost.get("packed", 0), "out_for_delivery": ost.get("out_for_delivery", 0) + ost.get("shipped", 0),
                      "completed": ost.get("delivered", 0) + ost.get("completed", 0)},
            "sales_trend": _trend([o for o in orders if o["created_at"][:10] >= week and o["status"] not in ("cancelled", "rejected")], val="total"),
            "earnings": await _earnings(p, "partner_orders", {"partner_id": p["id"], "payment_status": "paid", "created_at": {"$gte": ms}}, "total"),
        })
    elif sub == "lab":
        rows = await db.health_bookings.find({"partner_id": p["id"], "type": "lab"}, {"_id": 0}).sort("created_at", -1).to_list(3000)
        tat = [(datetime.fromisoformat(b["completed_at"]) - datetime.fromisoformat(b["created_at"])).total_seconds() / 3600
               for b in rows if b.get("completed_at") and b["status"] == "completed"][:200]
        tod = [b for b in rows if (b.get("details") or {}).get("slot_date") == today]
        home = lambda b: (b.get("details") or {}).get("collection") in ("home", "home_collection") or (b.get("details") or {}).get("mode") == "home"  # noqa: E731
        out.update({
            "stats": {"new": sum(b["status"] in ("pending", "requested", "booked") for b in rows),
                      "quotes": await db.prescriptions.count_documents({"partner_id": p["id"], "status": {"$in": ["submitted", "quoted"]}}),
                      "collection_today": len(tod), "in_progress": sum(b["status"] in ("confirmed", "in_progress", "sample_collected") for b in rows),
                      "reports_ready": sum(bool(b.get("report") or (b.get("details") or {}).get("report_path")) and b["status"] != "completed" for b in rows),
                      "completed_today": sum(b["status"] == "completed" and str(b.get("completed_at") or "")[:10] == today for b in rows)},
            "collection": {"home": {"total": sum(home(b) for b in tod), "done": sum(home(b) and b["status"] == "completed" for b in tod)},
                           "lab": {"total": sum(not home(b) for b in tod), "done": sum(not home(b) and b["status"] == "completed" for b in tod)}},
            "tat_hours": round(sum(tat) / len(tat), 1) if tat else None,
            "trend": _trend([b for b in rows if b["created_at"][:10] >= week]),
            "recent": [{"id": b["id"], "no": b["no"], "patient": (b.get("details") or {}).get("patient_name") or b.get("customer_name"),
                        "tests": ", ".join(t.get("name", "") for t in (b.get("details") or {}).get("tests", []) if isinstance(t, dict)) or (b.get("details") or {}).get("test_name"),
                        "home": home(b), "created_at": b["created_at"], "status": b["status"]} for b in rows[:8]],
            "earnings": await _earnings(p, "health_bookings", {"partner_id": p["id"], "type": "lab", "payment_status": "paid", "created_at": {"$gte": ms}}, "amount"),
        })
    return out


# ───────────────────────── vitals & clinical notes
class VitalsIn(BaseModel):
    bp: Optional[str] = Field(None, max_length=12)
    pulse: Optional[float] = Field(None, ge=20, le=250)
    temp: Optional[float] = Field(None, ge=90, le=110)
    spo2: Optional[float] = Field(None, ge=50, le=100)
    weight: Optional[float] = Field(None, ge=1, le=300)
    sugar: Optional[float] = Field(None, ge=20, le=800)
    notes: Optional[str] = Field(None, max_length=4000)


@partner_router.get("/consults/{bid}/clinical")
async def get_clinical(bid: str, ctx: dict = Depends(doctor_only)):
    b = await db.health_bookings.find_one({"id": bid, "partner_id": ctx["partner"]["id"]}, {"_id": 0, "details": 1, "customer_id": 1})
    if not b:
        raise HTTPException(404, "Consultation not found")
    last = await db.health_bookings.find_one({"customer_id": b.get("customer_id"), "type": "doctor", "id": {"$ne": bid}, "status": "completed"},
                                             {"_id": 0, "no": 1, "details.slot_date": 1, "details.erx_id": 1, "created_at": 1}, sort=[("created_at", -1)])
    lrx = last and last.get("details", {}).get("erx_id") and await db.e_prescriptions.find_one({"id": last["details"]["erx_id"]}, {"_id": 0, "diagnosis": 1, "id": 1})
    return {"vitals": b["details"].get("vitals") or {}, "notes": b["details"].get("clinical_notes") or "",
            "last": last and {"no": last["no"], "date": last.get("details", {}).get("slot_date") or last["created_at"][:10], "diagnosis": (lrx or {}).get("diagnosis"), "erx_id": (lrx or {}).get("id")}}


@partner_router.put("/consults/{bid}/clinical")
async def save_clinical(bid: str, body: VitalsIn, ctx: dict = Depends(doctor_only)):
    v = body.model_dump(exclude_none=True)
    notes = v.pop("notes", None)
    upd = {"details.vitals": {**v, "at": now_iso()}} if v else {}
    if notes is not None:
        upd["details.clinical_notes"] = notes
    r = await db.health_bookings.update_one({"id": bid, "partner_id": ctx["partner"]["id"]}, {"$set": upd or {"updated_at": now_iso()}})
    if not r.matched_count:
        raise HTTPException(404, "Consultation not found")
    return {"ok": True}


# ───────────────────────── e-Rx PDF
def _rx_pdf(d: dict, brand: dict, part: Optional[str] = None) -> bytes:
    if part == "medicines":
        d = {**d, "tests": [], "rx_title": "MEDICINE PRESCRIPTION"}
    elif part == "tests":
        d = {**d, "medicines": [], "advice": None, "rx_title": "LAB TEST ORDER"}
    from xml.sax.saxutils import escape
    d = {k: (escape(v) if isinstance(v, str) else v) for k, v in d.items()}
    d["clinic"] = {k: escape(v) if isinstance(v, str) else v for k, v in (d.get("clinic") or {}).items()}
    d["medicines"] = [{k: escape(v) if isinstance(v, str) else v for k, v in m.items()} for m in d.get("medicines") or []]
    d["tests"] = [escape(t) for t in d.get("tests") or []]
    from brand_pdf import page_cb, HEADER_SPACE
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import cm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    ss = getSampleStyleSheet()
    sm = ss["BodyText"].clone("sm", fontSize=9, leading=12)
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=1.6 * cm, rightMargin=1.6 * cm, topMargin=HEADER_SPACE, bottomMargin=1.8 * cm, title=d["rx_no"])
    c = d.get("clinic") or {}
    q = d.get("doctor_qualifications") or ""
    if isinstance(q, list):
        q = ", ".join(x.get("degree", "") if isinstance(x, dict) else str(x) for x in q if x)
    head = Table([[Paragraph(f"<b><font size=14>{d.get('doctor_name')}</font></b><br/>{q} {('· ' + d['specialty']) if d.get('specialty') else ''}"
                             f"<br/>Reg. No: {d.get('registration_no') or '—'}", sm),
                   Paragraph(f"<b>{c.get('name') or ''}</b><br/>{c.get('address') or ''}<br/>{c.get('phone') or ''}"
                             + ("<br/><font color='#B91C1C'><b>TELECONSULTATION</b></font>" if d.get("teleconsult") else ""), sm)]],
                 colWidths=[9.5 * cm, 8.3 * cm])
    head.setStyle(TableStyle([("BOTTOMPADDING", (0, 0), (-1, 0), 8), ("LINEBELOW", (0, 0), (-1, 0), 0.6, colors.HexColor("#E5E7EB")), ("VALIGN", (0, 0), (-1, -1), "TOP"), ("ALIGN", (1, 0), (1, 0), "RIGHT")]))
    el = [head, Spacer(1, 8),
          Paragraph(f"Patient: <b>{d.get('patient_name') or '—'}</b>{(', ' + str(d['patient_age']) + 'y') if d.get('patient_age') else ''}"
                    f" &nbsp;&nbsp; Rx: {d['rx_no']} &nbsp;&nbsp; Date: {datetime.fromisoformat(d['created_at']).astimezone(timezone(timedelta(hours=5, minutes=30))):%d %b %Y}", sm), Spacer(1, 6)]
    if d.get("rx_title"):
        el[2:2] = [Paragraph(f"<b><font size=12 color='#B91C1C'>{d['rx_title']}</font></b>", sm), Spacer(1, 4)]
    v = d.get("vitals") or {}
    if v:
        el.append(Paragraph("Vitals: " + " · ".join(f"{k.upper()} {v[k]}" for k in ("bp", "pulse", "temp", "spo2", "weight", "sugar") if v.get(k)), sm))
    for k, l in (("complaints", "Complaints"), ("findings", "Findings"), ("diagnosis", "Diagnosis")):
        if d.get(k):
            el.append(Paragraph(f"<b>{l}:</b> {d[k]}", sm))
    if d.get("medicines"):
        rows = [["Rx", "Dose", "Food", "Days", "Qty"]] + [[m.get("name") if not m.get("strength") or str(m["strength"]).split()[0].lower() in str(m.get("name")).lower() else f"{m.get('name')} {m['strength']}", m.get("dose") or "", m.get("food") or "",
                                                          m.get("days") or "", m.get("qty") or ""] for m in d["medicines"]]
        t = Table(rows, colWidths=[8 * cm, 2.6 * cm, 2.6 * cm, 2.2 * cm, 2.4 * cm])
        t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#FDECEC")), ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#DDDDDD")),
                               ("FONTSIZE", (0, 0), (-1, -1), 9)]))
        el += [Spacer(1, 8), t]
    if d.get("tests"):
        el += [Spacer(1, 6), Paragraph("<b>Lab tests:</b> " + ", ".join(d["tests"]), sm)]
    if d.get("advice"):
        el.append(Paragraph(f"<b>Advice:</b> {d['advice']}", sm))
    if d.get("followup_date"):
        el.append(Paragraph(f"<b>Follow-up:</b> {d['followup_date']}", sm))
    el += [Spacer(1, 40), Paragraph(f"<para alignment='right'>Digitally signed<br/><b>{d.get('doctor_name')}</b></para>", sm)]
    doc.build(el, onFirstPage=page_cb(brand), onLaterPages=page_cb(brand))
    return buf.getvalue()


async def _pdf_resp(d: dict, part: Optional[str] = None) -> Response:
    from brand_pdf import get_brand
    brand = await get_brand(d.get("doctor_id"))
    if not brand["logo"] and (d.get("clinic") or {}).get("name") and d["clinic"]["name"] != d.get("doctor_name"):
        brand["name"] = d["clinic"]["name"]
    elif not brand["logo"]:
        brand["name"] = "Prescription"
    suffix = {"medicines": "-medicines", "tests": "-lab-order"}.get(part or "", "")
    return Response(_rx_pdf(d, brand, part), media_type="application/pdf", headers={"Content-Disposition": f'inline; filename="{d["rx_no"]}{suffix}.pdf"'})


@cust_router.get("/rx/{eid}/pdf")
async def cust_rx_pdf(eid: str, part: Optional[str] = None, cust: dict = Depends(get_current_customer)):
    d = await db.e_prescriptions.find_one({"id": eid, "customer_id": cust["id"]}, {"_id": 0})
    if not d:
        raise HTTPException(404, "Prescription not found")
    return await _pdf_resp(d, part if part in ("medicines", "tests") else None)


@partner_router.get("/rx/{eid}/pdf")
async def doc_rx_pdf(eid: str, part: Optional[str] = None, ctx: dict = Depends(doctor_only)):
    d = await db.e_prescriptions.find_one({"id": eid, "doctor_id": ctx["partner"]["id"]}, {"_id": 0})
    if not d:
        raise HTTPException(404, "Prescription not found")
    return await _pdf_resp(d, part if part in ("medicines", "tests") else None)


# ───────────────────────── health timeline + share
async def _timeline(cust_id: str) -> list:
    ev = []
    async for b in db.health_bookings.find({"customer_id": cust_id, "status": {"$nin": ["cancelled", "expired"]}}, {"_id": 0}).sort("created_at", -1).limit(200):
        d = b.get("details") or {}
        kind = "lab" if b["type"] == "lab" else "visit" if b["type"] == "doctor" else b["type"]
        ev.append({"kind": kind, "date": d.get("slot_date") or b["created_at"][:10], "title": b.get("partner_name") or b["type"].title(),
                   "sub": ("Video consult" if d.get("mode") != "clinic" else "Clinic visit") if b["type"] == "doctor" else (d.get("test_name") or b["no"]),
                   "status": b["status"], "patient": d.get("patient_name"), "vitals": d.get("vitals"), "erx_id": d.get("erx_id"), "ref": b["no"]})
    async for r in db.e_prescriptions.find({"customer_id": cust_id}, {"_id": 0}).sort("created_at", -1).limit(100):
        ev.append({"kind": "prescription", "date": r["created_at"][:10], "title": r.get("diagnosis") or "Prescription", "sub": f"{r['doctor_name']} · {r['rx_no']}",
                   "patient": r.get("patient_name"), "medicines": [f"{m.get('name')} {m.get('strength') or ''} {m.get('dose') or ''}".strip() for m in r.get("medicines", [])],
                   "tests": r.get("tests"), "erx_id": r["id"], "ref": r["rx_no"]})
    async for r in db.prescriptions.find({"customer_id": cust_id, "erx_id": None, "reorder_of": None}, {"_id": 0}).sort("created_at", -1).limit(100):
        ev.append({"kind": "upload", "date": r["created_at"][:10], "title": "Uploaded prescription", "sub": f"Dr. {r.get('doctor_name') or '—'} · {r.get('rx_no')}",
                   "patient": r.get("patient_name"), "ref": r.get("rx_no")})
    return sorted(ev, key=lambda e: e["date"], reverse=True)


@cust_router.get("/timeline")
async def cust_timeline(cust: dict = Depends(get_current_customer)):
    hp = await db.customer_health_profiles.find_one({"customer_id": cust["id"]}, {"_id": 0, "blood_group": 1, "allergies": 1, "conditions": 1, "medications": 1})
    shares = await db.health_shares.find({"customer_id": cust["id"], "expires_at": {"$gt": now_iso()}, "revoked": {"$ne": True}},
                                         {"_id": 0, "token": 1, "expires_at": 1, "created_at": 1}).to_list(20)
    return {"profile": hp or {}, "events": await _timeline(cust["id"]), "shares": shares}


class ShareIn(BaseModel):
    days: int = Field(7, ge=1, le=30)


@cust_router.post("/timeline/share")
async def share_timeline(body: ShareIn, cust: dict = Depends(get_current_customer)):
    tok = secrets.token_urlsafe(16)
    doc = {"token": tok, "customer_id": cust["id"], "tenant_id": cust["tenant_id"], "created_at": now_iso(),
           "expires_at": (datetime.now(timezone.utc) + timedelta(days=body.days)).isoformat()}
    await db.health_shares.insert_one(doc)
    return {"token": tok, "expires_at": doc["expires_at"]}


@cust_router.delete("/timeline/share/{tok}")
async def revoke_share(tok: str, cust: dict = Depends(get_current_customer)):
    r = await db.health_shares.update_one({"token": tok, "customer_id": cust["id"]}, {"$set": {"revoked": True}})
    if not r.matched_count:
        raise HTTPException(404, "Share link not found")
    return {"ok": True}


@public_router.get("/health-share/{tok}")
async def public_share(tok: str):
    s = await db.health_shares.find_one({"token": tok, "revoked": {"$ne": True}, "expires_at": {"$gt": now_iso()}}, {"_id": 0})
    if not s:
        raise HTTPException(404, "This link has expired or was turned off")
    c = await db.customers.find_one({"id": s["customer_id"]}, {"_id": 0, "name": 1})
    hp = await db.customer_health_profiles.find_one({"customer_id": s["customer_id"]}, {"_id": 0, "blood_group": 1, "allergies": 1, "conditions": 1, "medications": 1})
    await db.health_shares.update_one({"token": tok}, {"$inc": {"views": 1}, "$set": {"last_viewed_at": now_iso()}})
    ev = [{k: v for k, v in e.items() if k != "erx_id"} for e in await _timeline(s["customer_id"])]
    return {"name": (c or {}).get("name"), "profile": hp or {}, "events": ev, "expires_at": s["expires_at"]}


# ───────────────────────── 15-minute teleconsult reminders
async def reminder_sweep():
    now = datetime.now(IST)
    for d in {now.strftime("%Y-%m-%d"), (now + timedelta(minutes=20)).strftime("%Y-%m-%d")}:
        async for b in db.health_bookings.find({"type": "doctor", "details.mode": {"$nin": ["clinic", "home"]}, "details.instant": {"$ne": True}, "details.slot_date": d, "status": "confirmed",
                                                "details.reminded_15": {"$ne": True}}, {"_id": 0}):
            try:
                t = datetime.strptime(f"{d} {b['details'].get('slot_time')}", "%Y-%m-%d %H:%M").replace(tzinfo=IST)
            except (TypeError, ValueError):
                continue
            if timedelta(0) <= t - now <= timedelta(minutes=16):
                await db.health_bookings.update_one({"id": b["id"]}, {"$set": {"details.reminded_15": True}})
                await notify_customer(tenant_id=b["tenant_id"], customer_id=b.get("customer_id"), event="tele_reminder", dedupe_key=f"tr15:{b['id']}",
                                      link=f"/me/care/call/{b['id']}", ref_type="health_booking", ref_id=b["id"], ref_no=b["no"])


async def reminder_loop():
    import asyncio
    while True:
        try:
            await reminder_sweep()
        except Exception:  # noqa: BLE001
            log.exception("teleconsult reminder sweep failed")
        await asyncio.sleep(60)


# ───────────────────────── OP desk staff (added by the doctor)
class StaffIn(BaseModel):
    name: str = Field(..., min_length=2, max_length=80)
    email: EmailStr
    phone: Optional[str] = Field(None, max_length=15)
    password: str = Field(..., max_length=72)


def _owner(ctx: dict):
    if (ctx["user"].get("role") or "") == "op_desk" or ctx["partner"].get("subcategory") != "doctor":
        raise HTTPException(403, "Only the doctor can manage OP desk staff")


@partner_router.get("/staff")
async def list_staff(ctx: dict = Depends(get_current_partner)):
    _owner(ctx)
    rows = await db.service_partner_users.find({"partner_id": ctx["partner"]["id"], "role": "op_desk"},
                                               {"_id": 0, "id": 1, "name": 1, "email": 1, "phone": 1, "is_active": 1, "created_at": 1}).to_list(50)
    return {"staff": rows}


@partner_router.post("/staff")
async def add_staff(body: StaffIn, ctx: dict = Depends(get_current_partner)):
    _owner(ctx)
    from core import hash_password
    if len(body.password) < 8:
        raise HTTPException(400, "Password must be at least 8 characters")
    email = body.email.lower()
    old = await db.service_partner_users.find_one({"email": email}, {"_id": 0, "id": 1, "partner_id": 1, "role": 1, "is_active": 1})
    if old and not (old["partner_id"] == ctx["partner"]["id"] and old.get("role") == "op_desk" and old.get("is_active") is False):
        raise HTTPException(409, "This email already has a partner login")
    fields = {"name": body.name.strip(), "phone": body.phone, "password_hash": hash_password(body.password), "is_active": True, "updated_at": now_iso()}
    if old:  # re-adding removed staff → reactivate
        await db.service_partner_users.update_one({"id": old["id"]}, {"$set": fields})
        uid = old["id"]
    else:
        uid = new_id()
        await db.service_partner_users.insert_one({"id": uid, "partner_id": ctx["partner"]["id"], "tenant_id": ctx["partner"]["tenant_id"], "email": email,
                                                   "role": "op_desk", "created_at": now_iso(), "added_by": ctx["user"]["id"], **fields})
    return {"id": uid, "email": email, "name": fields["name"], "phone": body.phone, "role": "op_desk", "is_active": True}


@partner_router.delete("/staff/{uid}")
async def remove_staff(uid: str, ctx: dict = Depends(get_current_partner)):
    _owner(ctx)
    r = await db.service_partner_users.update_one({"id": uid, "partner_id": ctx["partner"]["id"], "role": "op_desk"}, {"$set": {"is_active": False}})
    if not r.matched_count:
        raise HTTPException(404, "Staff not found")
    return {"ok": True}


# ───────────────────────── Google Meet (doctor signs in with Google; a Meet link is made per booking)
G_SCOPES = "openid email https://www.googleapis.com/auth/calendar.events"


def _g_cfg():
    cid, sec = os.environ.get("GOOGLE_OAUTH_CLIENT_ID"), os.environ.get("GOOGLE_OAUTH_CLIENT_SECRET")
    if not cid or not sec:
        raise HTTPException(503, "Google Meet isn't set up yet — Rescigo needs to add its Google sign-in keys")
    return cid, sec


def _g_redirect(request: Request) -> str:
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc
    return f"https://{host.split(',')[0].strip()}/api/public/google-meet/callback"


@partner_router.get("/google/status")
async def g_status(ctx: dict = Depends(doctor_only)):
    prof = await db.doctor_profiles.find_one({"partner_id": ctx["partner"]["id"]}, {"_id": 0, "google_email": 1, "google_refresh_token_enc": 1})
    return {"configured": bool(os.environ.get("GOOGLE_OAUTH_CLIENT_ID") and os.environ.get("GOOGLE_OAUTH_CLIENT_SECRET")),
            "connected": bool((prof or {}).get("google_refresh_token_enc")), "email": (prof or {}).get("google_email")}


@partner_router.post("/google/connect")
async def g_connect(request: Request, ctx: dict = Depends(doctor_only)):
    cid, _ = _g_cfg()
    state = secrets.token_urlsafe(24)
    await db.google_oauth_states.insert_one({"state": state, "partner_id": ctx["partner"]["id"], "created_at": now_iso()})
    from urllib.parse import urlencode
    q = urlencode({"client_id": cid, "redirect_uri": _g_redirect(request), "response_type": "code", "scope": G_SCOPES,
                   "access_type": "offline", "prompt": "consent", "state": state, "include_granted_scopes": "true"})
    return {"url": f"https://accounts.google.com/o/oauth2/v2/auth?{q}"}


@public_router.get("/google-meet/callback")
async def g_callback(request: Request, code: str = "", state: str = "", error: str = ""):
    from sms_gateway import _fernet
    st = await db.google_oauth_states.find_one_and_delete({"state": state})
    if error or not st or not code:
        return RedirectResponse("/service-partner/care?google=failed")
    cid, sec = _g_cfg()
    async with httpx.AsyncClient(timeout=15) as c:
        r = await c.post("https://oauth2.googleapis.com/token", data={"code": code, "client_id": cid, "client_secret": sec,
                                                                       "redirect_uri": _g_redirect(request), "grant_type": "authorization_code"})
        tok = r.json()
        if r.status_code != 200 or not tok.get("refresh_token"):
            log.warning("google token exchange failed: %s", r.status_code)
            return RedirectResponse("/service-partner/care?google=failed")
        ui = (await c.get("https://openidconnect.googleapis.com/v1/userinfo", headers={"Authorization": f"Bearer {tok['access_token']}"})).json()
    await db.doctor_profiles.update_one({"partner_id": st["partner_id"]}, {"$set": {"google_refresh_token_enc": _fernet().encrypt(tok["refresh_token"].encode()).decode(),
                                                                                  "google_email": ui.get("email"), "google_connected_at": now_iso()}})
    return RedirectResponse("/service-partner/care?google=connected")


@partner_router.delete("/google")
async def g_disconnect(ctx: dict = Depends(doctor_only)):
    await db.doctor_profiles.update_one({"partner_id": ctx["partner"]["id"]}, {"$unset": {"google_refresh_token_enc": "", "google_email": ""}})
    return {"ok": True}


async def _g_access(pid: str) -> str:
    from sms_gateway import _fernet
    cid, sec = _g_cfg()
    prof = await db.doctor_profiles.find_one({"partner_id": pid}, {"_id": 0, "google_refresh_token_enc": 1})
    if not (prof or {}).get("google_refresh_token_enc"):
        raise HTTPException(400, "Connect your Google account first")
    async with httpx.AsyncClient(timeout=15) as c:
        r = await c.post("https://oauth2.googleapis.com/token", data={"client_id": cid, "client_secret": sec, "grant_type": "refresh_token",
                                                                       "refresh_token": _fernet().decrypt(prof["google_refresh_token_enc"].encode()).decode()})
    if r.status_code != 200:
        raise HTTPException(400, "Google sign-in expired — please reconnect Google")
    return r.json()["access_token"]


@partner_router.post("/consults/{bid}/meet")
async def make_meet(bid: str, ctx: dict = Depends(doctor_only)):
    b = await db.health_bookings.find_one({"id": bid, "partner_id": ctx["partner"]["id"], "type": "doctor"}, {"_id": 0})
    if not b:
        raise HTTPException(404, "Consultation not found")
    if b["details"].get("meet_link"):
        return {"meet_link": b["details"]["meet_link"]}
    d = b["details"]
    try:
        start = datetime.strptime(f"{d.get('slot_date')} {d.get('slot_time')}", "%Y-%m-%d %H:%M").replace(tzinfo=IST)
    except (TypeError, ValueError):
        start = datetime.now(IST)
    tok = await _g_access(ctx["partner"]["id"])
    ev = {"summary": f"Rescigo consult {b['no']}", "description": "Rescigo Health teleconsultation",
          "start": {"dateTime": start.isoformat()}, "end": {"dateTime": (start + timedelta(minutes=int(d.get("slot_minutes") or 15))).isoformat()},
          "conferenceData": {"createRequest": {"requestId": b["id"], "conferenceSolutionKey": {"type": "hangoutsMeet"}}}}
    async with httpx.AsyncClient(timeout=20) as c:
        r = await c.post("https://www.googleapis.com/calendar/v3/calendars/primary/events?conferenceDataVersion=1",
                         json=ev, headers={"Authorization": f"Bearer {tok}"})
    if r.status_code not in (200, 201) or not r.json().get("hangoutLink"):
        log.warning("meet create failed %s", r.status_code)
        raise HTTPException(502, "Google couldn't create the Meet link — try again")
    link = r.json()["hangoutLink"]
    await db.health_bookings.update_one({"id": bid}, {"$set": {"details.meet_link": link, "details.meet_event_id": r.json().get("id")}})
    if b.get("customer_id"):
        await notify_customer(tenant_id=b["tenant_id"], customer_id=b["customer_id"], event="tele_reminder", dedupe_key=f"meet:{bid}",
                              link=f"/me/care/call/{bid}", ref_type="health_booking", ref_id=bid, ref_no=b["no"])
    return {"meet_link": link}
