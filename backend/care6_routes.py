"""Partner branding (logo + plan), lab report upload with key values (manual or AI-read), co-branded report PDFs, lab results for doctors."""
import asyncio
import json
import os
import re
import tempfile
from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile
from core import db, new_id, now_iso, get_current_customer
from customer_alerts import EVENTS, notify_customer
from service_partners_routes import get_current_partner
from storage import APP_NAME, get_object, put_object
from brand_pdf import get_brand, stamp_report

router = APIRouter(tags=["care"])
EVENTS.update({
    "lab_report_ready": ("booking", "Lab report ready", "Your report for {ref} from {who} is ready.", True, "View report", "Share it with your doctor at your next visit."),
})
IMG = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}
REPORT = {**IMG, "application/pdf": "pdf"}
VALUE_KEYS = {"fbs": "Fasting sugar", "ppbs": "Post-meal sugar", "rbs": "Random sugar", "hba1c": "HbA1c %", "total_chol": "Total cholesterol",
              "ldl": "LDL", "hdl": "HDL", "tg": "Triglycerides"}
UNITS = {"hba1c": "%"}
RANGES = {"fbs": (20, 800), "ppbs": (20, 900), "rbs": (20, 900), "hba1c": (2, 20), "total_chol": (40, 800), "ldl": (5, 600), "hdl": (5, 200), "tg": (10, 3000)}


def _clean_values(raw: dict) -> dict:
    out = {}
    for k, v in (raw or {}).items():
        if k not in VALUE_KEYS or v in (None, ""):
            continue
        try:
            f = float(v)
        except (TypeError, ValueError):
            raise HTTPException(400, f"{VALUE_KEYS[k]} must be a number")
        lo, hi = RANGES[k]
        if not lo <= f <= hi:
            raise HTTPException(400, f"{VALUE_KEYS[k]} looks wrong ({f}); allowed {lo}–{hi}")
        out[k] = round(f, 1)
    return out


# ---------------- Branding: logo + plan ----------------
@router.get("/service-partners/me/branding")
async def my_branding(ctx=Depends(get_current_partner)):
    p = ctx["partner"]
    return {"partner_id": p["id"], "logo_v": (p.get("logo_path") or "")[-12:], "mode": p.get("branding_mode") or "co_brand", "has_logo": bool(p.get("logo_path")), "name": p.get("business_name") or p.get("name"),
            "gst_no": p.get("gst_no"), "bill_footer": p.get("bill_footer") or ""}


@router.post("/service-partners/me/logo")
async def upload_logo(file: UploadFile = File(...), ctx=Depends(get_current_partner)):
    p = ctx["partner"]
    if file.content_type not in IMG:
        raise HTTPException(400, "Upload a PNG, JPG or WEBP logo")
    data = await file.read()
    if len(data) > 2 * 1024 * 1024:
        raise HTTPException(400, "Logo must be under 2 MB")
    path = f"{APP_NAME}/partner-logos/{p['id']}/{new_id()}.{IMG[file.content_type]}"
    await asyncio.to_thread(put_object, path, data, file.content_type)
    await db.service_partners.update_one({"id": p["id"]}, {"$set": {"logo_path": path, "logo_url": f"/api/public/partner-logo/{p['id']}", "updated_at": now_iso()}})
    return {"ok": True, "logo_url": f"/api/public/partner-logo/{p['id']}"}


@router.get("/public/partner-logo/{pid}")
async def partner_logo(pid: str):
    p = await db.service_partners.find_one({"id": pid}, {"_id": 0, "logo_path": 1})
    if not p or not p.get("logo_path"):
        raise HTTPException(404, "No logo")
    data, ct = await asyncio.to_thread(get_object, p["logo_path"])
    return Response(data, media_type=ct, headers={"Cache-Control": "public, max-age=3600"})


# ---------------- Lab report: AI read + upload ----------------
PROMPT = ("You read Indian lab reports. Return ONLY a JSON object with these numeric keys when present in the report: "
          "fbs (fasting blood sugar mg/dL), ppbs (post-prandial sugar mg/dL), rbs (random sugar mg/dL), hba1c (%), total_chol (mg/dL), "
          "ldl (mg/dL), hdl (mg/dL), tg (triglycerides mg/dL), plus report_date (YYYY-MM-DD) if printed. Omit keys that are not in the report. "
          "Convert mmol/L to mg/dL (glucose x18, cholesterol x38.67, triglycerides x88.57). No prose.")


@router.post("/service-partners/me/lab-reports/extract")
async def extract_values(file: UploadFile = File(...), ctx=Depends(get_current_partner)):
    from emergentintegrations.llm.chat import FileContentWithMimeType, ImageContent, LlmChat, UserMessage
    import base64
    if ctx["partner"].get("subcategory") not in ("lab", "home_diagnosis"):
        raise HTTPException(403, "Only labs can read reports")
    if file.content_type not in REPORT:
        raise HTTPException(400, "Upload a PDF, PNG, JPG or WEBP report")
    data = await file.read()
    if len(data) > 10 * 1024 * 1024:
        raise HTTPException(400, "Report must be under 10 MB")
    chat = LlmChat(api_key=os.environ["EMERGENT_LLM_KEY"], session_id=f"labx-{new_id()}", system_message=PROMPT).with_model("gemini", "gemini-3-flash-preview")
    tmp = None
    try:
        if file.content_type == "application/pdf":
            with tempfile.NamedTemporaryFile(delete=False, suffix=".pdf") as t:
                t.write(data)
                tmp = t.name
            att = FileContentWithMimeType(mime_type="application/pdf", file_path=tmp)
        else:
            att = ImageContent(image_base64=base64.b64encode(data).decode())
        reply = await chat.send_message(UserMessage(text="Extract the values from this lab report.", file_contents=[att]))
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"Couldn't read the report automatically — enter the values by hand ({str(e)[:80]})")
    finally:
        if tmp:
            os.unlink(tmp)
    m = re.search(r"\{.*\}", str(reply), re.S)
    try:
        raw = json.loads(m.group(0)) if m else {}
    except ValueError:
        raw = {}
    vals = {}
    for k in VALUE_KEYS:
        try:
            if raw.get(k) not in (None, ""):
                f = float(raw[k])
                if RANGES[k][0] <= f <= RANGES[k][1]:
                    vals[k] = round(f, 1)
        except (TypeError, ValueError):
            pass
    return {"values": vals, "report_date": raw.get("report_date") if re.match(r"^\d{4}-\d{2}-\d{2}$", str(raw.get("report_date") or "")) else None}


@router.post("/service-partners/me/lab-bookings/{bid}/report")
async def upload_report(bid: str, file: UploadFile = File(...), values: str = Form("{}"), notes: str = Form(""), ai_read: bool = Form(False),
                        ctx=Depends(get_current_partner)):
    p = ctx["partner"]
    if p.get("subcategory") not in ("lab", "home_diagnosis"):
        raise HTTPException(403, "Only labs can upload reports")
    b = await db.health_bookings.find_one({"id": bid, "partner_id": p["id"], "type": "lab"}, {"_id": 0})
    if not b:
        raise HTTPException(404, "Lab booking not found")
    if file.content_type not in REPORT:
        raise HTTPException(400, "Upload a PDF, PNG, JPG or WEBP report")
    data = await file.read()
    if len(data) > 10 * 1024 * 1024:
        raise HTTPException(400, "Report must be under 10 MB")
    try:
        vals = _clean_values(json.loads(values or "{}"))
    except ValueError:
        raise HTTPException(400, "Values must be JSON")
    d = b.get("details") or {}
    from care5_routes import IST
    from datetime import datetime
    today = datetime.now(IST).date().isoformat()
    rid = new_id()
    base = f"{APP_NAME}/lab-reports/{p['id']}/{bid}/{rid}"
    await asyncio.to_thread(put_object, f"{base}.{REPORT[file.content_type]}", data, file.content_type)
    brand = await get_brand(p["id"])
    lines = [("Laboratory Report", True), (f"Patient: {d.get('patient_name') or '—'}{(' · ' + str(d['patient_age']) + 'y') if d.get('patient_age') else ''}", False),
             (f"Booking: {b['no']}   ·   Date: {today}", False), (f"Tests: {', '.join(t.get('name', '') for t in d.get('tests') or [])}", False), ("", False)]
    lines += [(f"{VALUE_KEYS[k].replace(' %', '')}: {v:g} {UNITS.get(k, 'mg/dL')}", True) for k, v in vals.items()]
    if notes.strip():
        lines += [("", False), (f"Notes: {notes.strip()[:300]}", False)]
    lines += [("", False), (f"Issued by {brand['name']}" + (f" · GSTIN {brand['gst_no']}" if brand.get("gst_no") else ""), False)]
    try:
        branded = await asyncio.to_thread(stamp_report, data, file.content_type, brand, lines)
    except Exception:  # noqa: BLE001 — unreadable PDF: keep the original only
        branded = None
    if branded:
        await asyncio.to_thread(put_object, f"{base}-branded.pdf", branded, "application/pdf")
    rep = {"id": rid, "file_name": file.filename or "report", "mime": file.content_type, "path": f"{base}.{REPORT[file.content_type]}",
           "branded_path": f"{base}-branded.pdf" if branded else None, "values": vals, "notes": notes.strip()[:1000], "ai_read": ai_read,
           "uploaded_at": now_iso(), "uploaded_by": ctx["user"]["id"]}
    await db.health_bookings.update_one({"id": bid}, {"$push": {"reports": rep, "timeline": {"at": now_iso(), "status": "completed", "by": "partner", "note": f"Report uploaded: {rep['file_name']}"}},
                                                      "$set": {"status": "completed", "updated_at": now_iso()}})
    if b.get("customer_id"):
        if vals:
            await db.lab_results.insert_one({"id": new_id(), "tenant_id": b["tenant_id"], "customer_id": b["customer_id"], "booking_id": bid, "report_id": rid,
                                             "lab_id": p["id"], "lab_name": brand["name"], "date": d.get("slot_date") or today, "values": vals, "created_at": now_iso()})
        from whatsapp_core import on_lab_report
        on_lab_report(bid, rid)
        await notify_customer(tenant_id=b["tenant_id"], customer_id=b["customer_id"], event="lab_report_ready", dedupe_key=f"labrep:{rid}",
                              link="/me/health/bookings", ref_type="health_booking", ref_id=bid, ref_no=b["no"], who=brand["name"])
    return {k: v for k, v in rep.items() if not k.endswith("path")}


async def _report_pdf(b: dict, rid: str) -> Response:
    rep = next((r for r in b.get("reports") or [] if r["id"] == rid), None)
    if not rep or not rep.get("path"):
        raise HTTPException(404, "Report not found")
    path = rep.get("branded_path") or rep["path"]
    data, ct = await asyncio.to_thread(get_object, path)
    name = re.sub(r"[^A-Za-z0-9_.-]", "_", f"{b['no']}-report.pdf" if rep.get("branded_path") else rep["file_name"])
    return Response(data, media_type=ct, headers={"Content-Disposition": f'inline; filename="{name}"'})


@router.get("/service-partners/me/lab-bookings/{bid}/report/{rid}")
async def lab_get_report(bid: str, rid: str, ctx=Depends(get_current_partner)):
    b = await db.health_bookings.find_one({"id": bid, "partner_id": ctx["partner"]["id"], "type": "lab"}, {"_id": 0})
    if not b:
        raise HTTPException(404, "Lab booking not found")
    return await _report_pdf(b, rid)


@router.get("/me/health/bookings/{bid}/reports/{rid}/pdf")
async def cust_get_report(bid: str, rid: str, cust: dict = Depends(get_current_customer)):
    b = await db.health_bookings.find_one({"id": bid, "customer_id": cust["id"], "type": "lab"}, {"_id": 0})
    if not b:
        raise HTTPException(404, "Booking not found")
    return await _report_pdf(b, rid)


async def _doctor_patient(ctx, cid):
    if ctx["partner"].get("subcategory") != "doctor" or (ctx["user"].get("role") or "") == "op_desk":
        raise HTTPException(403, "Only doctors can open patient reports")
    if not cid or not await db.health_bookings.find_one({"partner_id": ctx["partner"]["id"], "customer_id": cid, "type": "doctor"}, {"_id": 1}):
        raise HTTPException(404, "Patient not found")


async def lab_history(customer_id: str, tenant_id: str) -> dict:
    res = await db.lab_results.find({"customer_id": customer_id, "tenant_id": tenant_id}, {"_id": 0}).sort("date", -1).to_list(30)
    reps = []
    async for b in db.health_bookings.find({"customer_id": customer_id, "tenant_id": tenant_id, "type": "lab", "reports.0": {"$exists": True}},
                                          {"_id": 0, "id": 1, "no": 1, "partner_name": 1, "details.slot_date": 1, "details.tests": 1, "reports": 1}).sort("created_at", -1).limit(15):
        for r in b["reports"]:
            if r.get("path"):
                reps.append({"booking_id": b["id"], "report_id": r["id"], "no": b["no"], "lab": b.get("partner_name"), "date": (b.get("details") or {}).get("slot_date") or r["uploaded_at"][:10],
                             "tests": [t.get("name") for t in (b.get("details") or {}).get("tests") or []], "values": r.get("values") or {}})
    return {"lab_results": res, "lab_reports": reps}


@router.get("/service-partners/me/care/patients/{cid}/lab-report/{bid}/{rid}")
async def doc_get_report(cid: str, bid: str, rid: str, ctx=Depends(get_current_partner)):
    await _doctor_patient(ctx, cid)
    b = await db.health_bookings.find_one({"id": bid, "customer_id": cid, "type": "lab"}, {"_id": 0})
    if not b:
        raise HTTPException(404, "Report not found")
    return await _report_pdf(b, rid)

