"""Iter352: partner branding/logo, co-branded Rx PDF, lab report upload (+AI read), customer/doctor report access, POS billing, monthly statement, 9 PM EOD alert."""
import io
import json
import os
import subprocess
import sys
import uuid
import asyncio
from datetime import datetime, timedelta, timezone
import pytest
import requests
from dotenv import load_dotenv

load_dotenv('/app/frontend/.env')
load_dotenv('/app/backend/.env')
sys.path.insert(0, '/app/backend')
BASE = os.environ.get('REACT_APP_BACKEND_URL').rstrip('/') + '/api'
DOC_PID = 'b7f321c1-3c1d-4c91-a21f-7b8e85292b6a'
LAB_PID = 'a634d092-2b96-415b-adc7-f1dfd2618cf8'
PH_PID = '2954eaef-0159-48e9-a3a6-c9c4f4cb81b4'
CID = 'b6e7915f-54f5-4356-bfe8-a112dbfc086b'
OTHER_CID = '8769131f-db26-4a8c-b8e3-564634ef5e17'
SRC_LAB = 'd0459ed2-5e04-45eb-8703-9ff350562602'
SRC_REP = '82835dda-a4a9-4a26-8a06-85dcd731f976'
DOC_BK = 'bc24bdfa-a8b8-4bf2-b78d-b52476207c10'
ERX = '34b4a6c7-1cb4-4779-ab11-c7f00267231e'
MED = 'dc209104-893e-4af3-b94c-b581daf244d7'
IST = timezone(timedelta(hours=5, minutes=30))
TODAY = datetime.now(IST).date().isoformat()
T = 90
C = {"bookings": [], "bills": [], "orig": {}}


def H(n):
    return {"Authorization": f"Bearer {open(f'/root/{n}_tok.txt').read().strip()}"}


def run(fn):
    async def w():
        from motor.motor_asyncio import AsyncIOMotorClient
        c = AsyncIOMotorClient(os.environ['MONGO_URL'])
        try:
            return await fn(c[os.environ['DB_NAME']])
        finally:
            c.close()
    return asyncio.run(w())


def cust_h(cid=CID, phone='9000000002'):
    from core import create_customer_token
    return {"Authorization": f"Bearer {create_customer_token(cid, phone, 'tenant_rescigo_default')}"}


def pdf_text(b):
    from pypdf import PdfReader
    r = PdfReader(io.BytesIO(b))
    return len(r.pages), "\n".join(p.extract_text() or "" for p in r.pages)


def lab_pdf():
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    y = 780
    for line in ["TEST Lab Report - Emer Test", "Report date: 2026-12-14", "Fasting Blood Sugar (FBS): 132 mg/dL", "HbA1c: 7.4 %",
                 "Total Cholesterol: 225 mg/dL", "LDL Cholesterol: 145 mg/dL", "HDL Cholesterol: 40 mg/dL", "Triglycerides: 180 mg/dL"]:
        c.drawString(60, y, line)
        y -= 24
    c.save()
    return buf.getvalue()


def png(w=40, h=40):
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (w, h), "white")
    d = ImageDraw.Draw(im)
    d.rectangle([4, 4, w - 4, h - 4], outline="red", width=3)
    d.ellipse([10, 10, w - 10, h - 10], fill="blue")
    b = io.BytesIO()
    im.save(b, "PNG")
    return b.getvalue()


def new_lab_booking():
    async def f(db):
        src = await db.health_bookings.find_one({"id": SRC_LAB}, {"_id": 0})
        b = {**src, "id": str(uuid.uuid4()), "no": f"TEST-LAB-352-{uuid.uuid4().hex[:4]}", "status": "confirmed", "payment_status": "pending", "amount": 0,
             "reports": [], "timeline": [], "money": None, "created_at": datetime.now(timezone.utc).isoformat()}
        b.pop("paid_at", None)
        await db.health_bookings.insert_one(b)
        return b["id"]
    bid = run(f)
    C["bookings"].append(bid)
    return bid


@pytest.fixture(scope="module", autouse=True)
def cleanup():
    async def snap(db):
        p = await db.service_partners.find_one({"id": PH_PID}, {"_id": 0, "logo_path": 1, "logo_url": 1, "branding_mode": 1})
        d = await db.service_partners.find_one({"id": DOC_PID}, {"_id": 0, "branding_mode": 1})
        C["orig"] = {"ph": p, "doc": d, "cron": bool(await db.cron_runs.find_one({"_id": f"eod-takings-{TODAY}"})),
                     "alerts": [a["id"] for a in await db.mdb_partner_alerts.find({"kind": "eod_takings"}, {"_id": 0, "id": 1}).to_list(5000)],
                     "counter": (await db.counters.find_one({"_id": f"pos:{PH_PID}:{datetime.now(IST):%y%m}"}) or {}).get("n")}
    run(snap)
    yield

    async def clean(db):
        o = C["orig"]
        for pid, k in ((PH_PID, "ph"), (DOC_PID, "doc")):
            cur = o[k] or {}
            st = {f: cur[f] for f in ("logo_path", "logo_url", "branding_mode") if f in cur}
            un = {f: "" for f in ("logo_path", "logo_url", "branding_mode") if f not in cur and not (k == "doc" and f != "branding_mode")}
            upd = {}
            if st:
                upd["$set"] = st
            if un:
                upd["$unset"] = un
            if upd:
                await db.service_partners.update_one({"id": pid}, upd)
        bks = C["bookings"]
        await db.health_bookings.delete_many({"id": {"$in": bks}})
        await db.lab_results.delete_many({"booking_id": {"$in": bks}})
        await db.customer_alerts.delete_many({"ref_id": {"$in": bks}})
        for bid in C["bills"]:
            b = await db.pos_bills.find_one({"id": bid}, {"_id": 0, "status": 1})
            if b and b["status"] == "paid":
                from mdb_stock import restore_order  # noqa: F401 — restore via moves below
                for m in await db.mdb_stock_moves.find({"order_id": bid, "kind": "sale"}, {"_id": 0}).to_list(100):
                    await db.mdb_pharmacy_stock.update_one({"id": m["stock_id"]}, {"$inc": {"qty": -m["qty"]}})
            await db.mdb_stock_moves.delete_many({"order_id": bid})
        await db.pos_bills.delete_many({"id": {"$in": C["bills"]}})
        if C["bills"] and o["counter"] is not None:
            await db.counters.update_one({"_id": f"pos:{PH_PID}:{datetime.now(IST):%y%m}"}, {"$set": {"n": o["counter"]}})
        if not o["cron"]:
            await db.cron_runs.delete_one({"_id": f"eod-takings-{TODAY}"})
        await db.mdb_partner_alerts.delete_many({"kind": "eod_takings", "id": {"$nin": o["alerts"]}})
        # resync listing stock
        tot = await db.mdb_pharmacy_stock.aggregate([{"$match": {"partner_id": PH_PID, "medicine_id": MED, "status": "active"}}, {"$group": {"_id": None, "n": {"$sum": "$qty"}}}]).to_list(1)
        await db.partner_products.update_many({"partner_id": PH_PID, "mdb_medicine_id": MED}, {"$set": {"stock": int(tot[0]["n"]) if tot else 0}})
    run(clean)


def stock():
    async def f(db):
        agg = await db.mdb_pharmacy_stock.aggregate([{"$match": {"partner_id": PH_PID, "medicine_id": MED, "status": "active"}}, {"$group": {"_id": None, "n": {"$sum": "$qty"}}}]).to_list(1)
        return agg[0]["n"] if agg else 0
    return run(f)


# ---------------- Branding & logo ----------------
class TestBranding:
    def test_branding_get(self):
        r = requests.get(f"{BASE}/service-partners/me/branding", headers=H("ph"), timeout=T)
        assert r.status_code == 200
        d = r.json()
        assert d["partner_id"] == PH_PID and d["has_logo"] is True and d["mode"] in ("co_brand", "partner_footer")

    def test_public_logo(self):
        r = requests.get(f"{BASE}/public/partner-logo/{PH_PID}", timeout=T)
        assert r.status_code == 200 and r.headers["content-type"].startswith("image/")
        assert requests.get(f"{BASE}/public/partner-logo/{LAB_PID}", timeout=T).status_code == 404

    def test_logo_rejects(self):
        r = requests.post(f"{BASE}/service-partners/me/logo", headers=H("ph"), files={"file": ("x.pdf", b"%PDF-1.4", "application/pdf")}, timeout=T)
        assert r.status_code == 400
        big = png() + b"\0" * (2 * 1024 * 1024 + 10)
        r = requests.post(f"{BASE}/service-partners/me/logo", headers=H("ph"), files={"file": ("x.png", big, "image/png")}, timeout=T)
        assert r.status_code == 400
        assert requests.post(f"{BASE}/service-partners/me/logo", files={"file": ("x.png", png(), "image/png")}, timeout=T).status_code in (401, 403)

    def test_logo_upload_roundtrip(self):
        data = png(64, 48)
        r = requests.post(f"{BASE}/service-partners/me/logo", headers=H("ph"), files={"file": ("logo.png", data, "image/png")}, timeout=T)
        assert r.status_code == 200, r.text
        assert "path" not in json.dumps(r.json()).replace("logo_url", "")
        g = requests.get(f"{BASE}/public/partner-logo/{PH_PID}", timeout=T)
        assert g.status_code == 200 and g.content == data and g.headers["content-type"] == "image/png"

    def test_admin_branding_mode(self):
        h = H("sa")
        r = requests.put(f"{BASE}/admin/service-partners/{DOC_PID}", json={"branding_mode": "bogus"}, headers=h, timeout=T)
        assert r.status_code == 422
        r = requests.put(f"{BASE}/admin/service-partners/{DOC_PID}", json={"branding_mode": "partner_footer"}, headers=h, timeout=T)
        assert r.status_code == 200 and r.json()["branding_mode"] == "partner_footer"
        g = requests.get(f"{BASE}/admin/service-partners/{DOC_PID}", headers=h, timeout=T).json()
        assert (g.get("branding_mode") or (g.get("partner") or {}).get("branding_mode")) == "partner_footer"


# ---------------- Rx PDF branding ----------------
class TestRxPdf:
    def test_rx_pdf_partner_footer(self):
        requests.put(f"{BASE}/admin/service-partners/{DOC_PID}", json={"branding_mode": "partner_footer"}, headers=H("sa"), timeout=T)
        r = requests.get(f"{BASE}/service-partners/me/care/rx/{ERX}/pdf", headers=H("doc"), timeout=T)
        assert r.status_code == 200 and r.content[:4] == b"%PDF"
        _, txt = pdf_text(r.content)
        assert "Powered by Rescigo Health" in txt
        assert "MBBS" in txt and "{'degree'" not in txt and "[{" not in txt

    def test_rx_pdf_co_brand_customer(self):
        requests.put(f"{BASE}/admin/service-partners/{DOC_PID}", json={"branding_mode": "co_brand"}, headers=H("sa"), timeout=T)
        r = requests.get(f"{BASE}/me/care/rx/{ERX}/pdf", headers=cust_h(), timeout=T)
        assert r.status_code == 200
        _, txt = pdf_text(r.content)
        assert "in partnership with Rescigo Health" in txt and "Powered by" not in txt
        assert requests.get(f"{BASE}/me/care/rx/{ERX}/pdf", headers=cust_h(OTHER_CID, '9000000003'), timeout=T).status_code == 404


# ---------------- Lab report upload ----------------
class TestLabReport:
    def test_extract_ai(self):
        r = requests.post(f"{BASE}/service-partners/me/lab-reports/extract", headers=H("lab"), files={"file": ("r.pdf", lab_pdf(), "application/pdf")}, timeout=120)
        assert r.status_code == 200, r.text
        v = r.json()["values"]
        print("AI values", r.json())
        assert v.get("fbs") == 132 and v.get("ldl") == 145 and v.get("total_chol") == 225

    def test_extract_non_lab_403(self):
        r = requests.post(f"{BASE}/service-partners/me/lab-reports/extract", headers=H("ph"), files={"file": ("r.pdf", lab_pdf(), "application/pdf")}, timeout=T)
        assert r.status_code == 403

    def test_upload_validation(self):
        bid = new_lab_booking()
        u = f"{BASE}/service-partners/me/lab-bookings/{bid}/report"
        assert requests.post(u, headers=H("ph"), files={"file": ("r.pdf", lab_pdf(), "application/pdf")}, timeout=T).status_code == 403
        r = requests.post(u, headers=H("lab"), files={"file": ("r.pdf", lab_pdf(), "application/pdf")}, data={"values": json.dumps({"fbs": 5000})}, timeout=T)
        assert r.status_code == 400 and "looks wrong" in r.json()["detail"]
        assert requests.post(u, headers=H("lab"), files={"file": ("r.txt", b"hi", "text/plain")}, timeout=T).status_code == 400
        assert requests.post(u, headers=H("lab"), files={"file": ("r.pdf", lab_pdf(), "application/pdf")}, data={"values": "notjson"}, timeout=T).status_code == 400

    def test_upload_full_flow(self):
        bid = new_lab_booking()
        vals = {"fbs": 132, "hba1c": 7.4, "total_chol": 225, "ldl": 145, "hdl": 40, "tg": 180}
        r = requests.post(f"{BASE}/service-partners/me/lab-bookings/{bid}/report", headers=H("lab"), files={"file": ("TEST_r.pdf", lab_pdf(), "application/pdf")},
                          data={"values": json.dumps(vals), "notes": "TEST_ note", "ai_read": "true"}, timeout=T)
        assert r.status_code == 200, r.text
        rep = r.json()
        assert "path" not in rep and "branded_path" not in rep and rep["values"]["ldl"] == 145 and rep["ai_read"] is True
        rid = rep["id"]
        C["rid"], C["bid"] = rid, bid
        g = requests.get(f"{BASE}/service-partners/me/lab-bookings/{bid}/report/{rid}", headers=H("lab"), timeout=T)
        assert g.status_code == 200 and g.headers["content-type"] == "application/pdf"
        n, txt = pdf_text(g.content)
        assert n == 2 and "Laboratory Report" in txt and "LDL: 145 mg/dL" in txt and "Fasting Blood Sugar (FBS): 132" in txt

        async def f(db):
            b = await db.health_bookings.find_one({"id": bid}, {"_id": 0})
            lr = await db.lab_results.find_one({"booking_id": bid}, {"_id": 0})
            al = await db.customer_alerts.find_one({"ref_id": bid, "event": "lab_report_ready"}, {"_id": 0}) or await db.customer_alerts.find_one({"ref_id": bid}, {"_id": 0})
            return b, lr, al
        b, lr, al = run(f)
        assert b["status"] == "completed" and len(b["reports"]) == 1
        assert lr and lr["values"]["fbs"] == 132 and lr["customer_id"] == CID
        assert al is not None

    def test_customer_download(self):
        bid, rid = C["bid"], C["rid"]
        r = requests.get(f"{BASE}/me/health/bookings/{bid}/reports/{rid}/pdf", headers=cust_h(), timeout=T)
        assert r.status_code == 200 and r.content[:4] == b"%PDF"
        assert requests.get(f"{BASE}/me/health/bookings/{bid}/reports/{rid}/pdf", headers=cust_h(OTHER_CID, '9000000003'), timeout=T).status_code == 404
        assert requests.get(f"{BASE}/me/health/bookings/{bid}/reports/{rid}/pdf", timeout=T).status_code in (401, 403)
        assert requests.get(f"{BASE}/me/health/bookings/{SRC_LAB}/reports/{SRC_REP}/pdf", headers=cust_h(), timeout=T).status_code == 200

    def test_customer_bookings_list(self):
        r = requests.get(f"{BASE}/me/health/bookings", headers=cust_h(), timeout=T)
        assert r.status_code == 200
        rows = r.json() if isinstance(r.json(), list) else r.json().get("items") or r.json().get("bookings") or []
        b = next((x for x in rows if x["id"] == C["bid"]), None)
        assert b and b.get("reports") and "path" not in json.dumps(b["reports"]), "report storage path leaked to customer"

    def test_doctor_history_and_open(self):
        r = requests.get(f"{BASE}/service-partners/me/care/consults/{DOC_BK}/history", headers=H("doc"), timeout=T)
        assert r.status_code == 200
        d = r.json()
        assert d["customer_id"] == CID and d["lab_results"] and any(x["report_id"] == C["rid"] for x in d["lab_reports"])
        assert "path" not in json.dumps(d["lab_reports"])
        u = f"{BASE}/service-partners/me/care/patients/{CID}/lab-report/{C['bid']}/{C['rid']}"
        g = requests.get(u, headers=H("doc"), timeout=T)
        assert g.status_code == 200 and g.content[:4] == b"%PDF"
        assert requests.get(u, headers=H("lab"), timeout=T).status_code == 403
        assert requests.get(f"{BASE}/service-partners/me/care/patients/{OTHER_CID}/lab-report/{C['bid']}/{C['rid']}", headers=H("doc"), timeout=T).status_code == 404


# ---------------- POS billing ----------------
class TestPOS:
    def test_access(self):
        r = requests.post(f"{BASE}/service-partners/me/pos/bills", headers=H("eq"), json={"items": [{"name": "x", "qty": 1, "unit_price": 1}], "payment_method": "cash"}, timeout=T)
        assert r.status_code == 403
        assert requests.get(f"{BASE}/service-partners/me/pos/bills", headers=H("eq"), timeout=T).status_code == 403

    def test_create_bill_math_stock(self):
        before = stock()
        tk0 = requests.get(f"{BASE}/service-partners/me/takings", headers=H("ph"), timeout=T).json()
        body = {"customer_name": "TEST_Walkin", "customer_phone": "9000000099", "items": [
            {"name": "TEST_Med", "medicine_id": MED, "qty": 2, "unit_price": 56, "discount_pct": 10, "gst_pct": 12},
            {"name": "TEST_Service", "qty": 1, "unit_price": 50, "gst_pct": 18}], "payment_method": "upi"}
        r = requests.post(f"{BASE}/service-partners/me/pos/bills", headers=H("ph"), json=body, timeout=T)
        assert r.status_code == 200, r.text
        b = r.json()
        C["bills"].append(b["id"])
        C["bill"] = b
        assert b["bill_no"].startswith(f"APO-{datetime.now(IST):%y%m}-")
        assert b["gross"] == 162 and b["discount"] == 11.2
        assert abs(b["taxable"] - (90.0 + 42.37)) < 0.02 and abs(b["gst"] - (10.8 + 7.63)) < 0.02
        assert b["total"] == 151.0 and abs(b["round_off"] - 0.2) < 0.01
        assert {g["rate"] for g in b["gst_split"]} == {12, 18}
        assert stock() == before - 2
        tk = requests.get(f"{BASE}/service-partners/me/takings", headers=H("ph"), timeout=T).json()
        row = next(x for x in tk["rows"] if x["ref"] == b["bill_no"])
        assert row["kind"] == "pos" and row["commission"] == 0 and row["channel"] == "counter"
        assert tk["totals"]["owed_by_partner"] == tk0["totals"]["owed_by_partner"]
        assert abs(tk["counter"]["upi"] - tk0["counter"]["upi"] - 151) < 0.01

    def test_stock_exceed(self):
        r = requests.post(f"{BASE}/service-partners/me/pos/bills", headers=H("ph"),
                          json={"items": [{"name": "TEST_Med", "medicine_id": MED, "qty": 9999, "unit_price": 1}], "payment_method": "cash"}, timeout=T)
        assert r.status_code == 400 and "in stock" in r.json()["detail"]

    def test_duplicate_lines_oversell(self):
        have = stock()
        half = have // 2 + 1
        r = requests.post(f"{BASE}/service-partners/me/pos/bills", headers=H("ph"),
                          json={"items": [{"name": "TEST_A", "medicine_id": MED, "qty": half, "unit_price": 1}, {"name": "TEST_B", "medicine_id": MED, "qty": half, "unit_price": 1}],
                                "payment_method": "cash"}, timeout=T)
        if r.status_code == 200:
            C["bills"].append(r.json()["id"])
            requests.post(f"{BASE}/service-partners/me/pos/bills/{r.json()['id']}/void", headers=H("ph"), json={"reason": "TEST oversell"}, timeout=T)
        assert r.status_code == 400, f"two lines of same medicine ({half}+{half}) > stock {have} were billed"

    def test_list_summary_search_pdf(self):
        b = C["bill"]
        r = requests.get(f"{BASE}/service-partners/me/pos/bills", headers=H("ph"), params={"q": "TEST_Walk"}, timeout=T)
        assert r.status_code == 200
        d = r.json()
        assert any(x["id"] == b["id"] for x in d["bills"]) and d["summary"]["upi"] >= 151
        assert requests.get(f"{BASE}/service-partners/me/pos/bills", headers=H("ph"), params={"day": "bad"}, timeout=T).status_code == 400
        p = requests.get(f"{BASE}/service-partners/me/pos/bills/{b['id']}/pdf", headers=H("ph"), timeout=T)
        assert p.status_code == 200
        _, txt = pdf_text(p.content)
        assert "TAX INVOICE" in txt and b["bill_no"] in txt and "151.00" in txt

    def test_pdf_with_markup_chars(self):
        r = requests.post(f"{BASE}/service-partners/me/pos/bills", headers=H("ph"),
                          json={"customer_name": "TEST_A & B <x", "items": [{"name": "TEST_Gel <5g> & co", "qty": 1, "unit_price": 10}], "payment_method": "cash"}, timeout=T)
        assert r.status_code == 200
        C["bills"].append(r.json()["id"])
        p = requests.get(f"{BASE}/service-partners/me/pos/bills/{r.json()['id']}/pdf", headers=H("ph"), timeout=T)
        requests.post(f"{BASE}/service-partners/me/pos/bills/{r.json()['id']}/void", headers=H("ph"), json={"reason": "TEST cleanup"}, timeout=T)
        assert p.status_code == 200, f"PDF failed for item names containing < or & ({p.status_code})"

    def test_admin_settlements_excludes_pos(self):
        r = requests.get(f"{BASE}/crm/care/settlements", headers=H("sa"), timeout=T)
        assert r.status_code == 200
        assert C["bill"]["bill_no"] not in r.text

    def test_void_restores(self):
        b = C["bill"]
        before = stock()
        assert requests.post(f"{BASE}/service-partners/me/pos/bills/{b['id']}/void", headers=H("ph"), json={"reason": "x"}, timeout=T).status_code == 422
        r = requests.post(f"{BASE}/service-partners/me/pos/bills/{b['id']}/void", headers=H("ph"), json={"reason": "TEST void"}, timeout=T)
        assert r.status_code == 200
        assert stock() == before + 2
        assert requests.post(f"{BASE}/service-partners/me/pos/bills/{b['id']}/void", headers=H("ph"), json={"reason": "TEST void"}, timeout=T).status_code == 404
        tk = requests.get(f"{BASE}/service-partners/me/takings", headers=H("ph"), timeout=T).json()
        assert not any(x["ref"] == b["bill_no"] for x in tk["rows"])


# ---------------- Monthly statement ----------------
class TestStatement:
    def test_statement(self):
        m = datetime.now(IST).strftime("%Y-%m")
        assert requests.get(f"{BASE}/service-partners/me/statement", params={"month": "2026-13"}, headers=H("ph"), timeout=T).status_code == 400
        r = requests.get(f"{BASE}/service-partners/me/statement", params={"month": m}, headers=H("lab"), timeout=T)
        assert r.status_code == 200
        d = r.json()
        for k in ("totals", "counter", "app", "own_billing", "settlement", "settled", "balance", "rows", "payouts"):
            assert k in d
        assert abs(d["balance"] - (d["settlement"] - d["settled"])) < 0.02
        assert requests.get(f"{BASE}/service-partners/me/statement", params={"month": m}, headers=H("eq"), timeout=T).status_code == 403

    def test_statement_pdf(self):
        m = datetime.now(IST).strftime("%Y-%m")
        r = requests.get(f"{BASE}/service-partners/me/statement.pdf", params={"month": m}, headers=H("ph"), timeout=T)
        assert r.status_code == 200 and "attachment" in r.headers.get("content-disposition", "")
        _, txt = pdf_text(r.content)
        assert "Payout statement" in txt and "APO-" in txt
        assert requests.get(f"{BASE}/service-partners/me/statement.pdf", params={"month": "x"}, headers=H("ph"), timeout=T).status_code == 400


# ---------------- 9 PM EOD alert ----------------
class TestEOD:
    def test_eod_sweep(self):
        code = ("import sys,asyncio;sys.path.insert(0,'/app/backend');from dotenv import load_dotenv;load_dotenv('/app/backend/.env');"
                "from care7_routes import eod_sweep;print(asyncio.run(eod_sweep(force=True)))")
        out1 = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120, cwd="/app/backend")
        assert out1.returncode == 0, out1.stderr[-500:]

        async def f(db):
            return await db.mdb_partner_alerts.find({"kind": "eod_takings", "id": {"$nin": C["orig"]["alerts"]}}, {"_id": 0}).to_list(100)
        rows = run(f)
        assert rows, "no eod alerts created"
        ph = [x for x in rows if x["partner_id"] == PH_PID]
        assert len(ph) == 1 and "Today's takings" in ph[0]["text"] and "Settlement:" in ph[0]["text"]
        out2 = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120, cwd="/app/backend")
        assert out2.returncode == 0
        assert len(run(f)) == len(rows), "dedupe failed"
        a = requests.get(f"{BASE}/service-partners/me/mdb/alerts", headers=H("ph"), timeout=T).json()
        assert any(x["kind"] == "eod_takings" for x in a)

    def test_eod_not_before_9pm(self):
        if datetime.now(IST).hour >= 21:
            pytest.skip("after 9 PM")
        code = ("import sys,asyncio;sys.path.insert(0,'/app/backend');from dotenv import load_dotenv;load_dotenv('/app/backend/.env');"
                "from care7_routes import eod_sweep;print(asyncio.run(eod_sweep()))")
        out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120, cwd="/app/backend")
        assert out.stdout.strip().endswith("0")
