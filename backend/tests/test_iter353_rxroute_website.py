"""Iter353: doctor profile legacy-null load, Rx documents (medicine Rx / lab order PDFs + routing), partner Rx inbox,
doctor website builder (theme/sections/publish), health articles, public doctor site."""
import io
import os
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
SRC_BK = 'bc24bdfa-a8b8-4bf2-b78d-b52476207c10'
DOLO = 'dc209104-893e-4af3-b94c-b581daf244d7'
SLUG = 'dr-vikram-iyer'
IST = timezone(timedelta(hours=5, minutes=30))
TODAY = datetime.now(IST).date().isoformat()
T = 90
C = {"bookings": [], "erx": [], "articles": [], "orig": None}
S = {}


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


def cust_h():
    from core import create_customer_token
    return {"Authorization": f"Bearer {create_customer_token(CID, '9000000002', 'tenant_rescigo_default')}"}


def opdesk_h():
    from service_partners_routes import create_service_partner_token

    async def f(db):
        return await db.service_partner_users.find_one({"role": "op_desk", "partner_id": DOC_PID, "is_active": {"$ne": False}}, {"_id": 0})
    u = run(f)
    if not u:
        pytest.skip("no op_desk user")
    return {"Authorization": f"Bearer {create_service_partner_token(u['id'], DOC_PID, u['email'], 'tenant_rescigo_default')}"}


def pdf_text(b):
    from pypdf import PdfReader
    r = PdfReader(io.BytesIO(b))
    return "\n".join(p.extract_text() or "" for p in r.pages)


def new_booking():
    async def f(db):
        src = await db.health_bookings.find_one({"id": SRC_BK}, {"_id": 0})
        d = {**src["details"], "patient_name": "TEST_353 Patient", "erx_id": None, "rx_draft": None, "rx_versions": [], "slot_date": TODAY}
        d.pop("vitals", None)
        b = {**src, "id": str(uuid.uuid4()), "no": f"TEST-DOC-353-{uuid.uuid4().hex[:4]}", "partner_id": DOC_PID, "customer_id": CID,
             "status": "confirmed", "payment_status": "pending", "details": d, "created_at": datetime.now(timezone.utc).isoformat()}
        await db.health_bookings.insert_one(b)
        return b["id"]
    bid = run(f)
    C["bookings"].append(bid)
    return bid


def finalise(bid, meds=True, tests=True):
    body = {"diagnosis": "TEST_353 Fever", "advice": "Rest"}
    if meds:
        body["medicines"] = [{"name": "Dolo 650", "strength": "650 mg", "dose": "1-0-1", "food": "after", "days": 2, "qty": 4, "route": "oral", "medicine_id": DOLO}]
    if tests:
        body["tests"] = ["Complete Blood Count (CBC)", "Lipid Profile"]
    r = requests.post(f"{BASE}/service-partners/me/care/consults/{bid}/prescription", json=body, headers=H("doc"), timeout=T)
    assert r.status_code == 200, r.text
    e = r.json()
    C["erx"].append(e["id"])
    return e


@pytest.fixture(scope="module", autouse=True)
def cleanup():
    async def snap(db):
        return await db.doctor_profiles.find_one({"partner_id": DOC_PID}, {"_id": 0, "website": 1, "public": 1})
    C["orig"] = run(snap)
    yield

    async def clean(db):
        o = C["orig"] or {}
        st = {"public": o.get("public", True)}
        if "website" in o:
            st["website"] = o["website"]
            await db.doctor_profiles.update_one({"partner_id": DOC_PID}, {"$set": st})
        else:
            await db.doctor_profiles.update_one({"partner_id": DOC_PID}, {"$set": st, "$unset": {"website": ""}})
        if C["articles"]:
            await db.doctor_articles.delete_many({"id": {"$in": C["articles"]}})
        if C["erx"]:
            await db.customer_alerts.delete_many({"customer_id": CID, "ref_id": {"$in": C["erx"]}})
            await db.mdb_partner_alerts.delete_many({"dedupe": {"$in": [f"rxsent:{e}:{k}:{p}" for e in C["erx"] for k in ("pharmacy", "lab") for p in (PH_PID, LAB_PID)]}})
            await db.prescriptions.delete_many({"erx_id": {"$in": C["erx"]}})
            await db.care_followups.delete_many({"erx_id": {"$in": C["erx"]}})
            await db.e_prescriptions.delete_many({"id": {"$in": C["erx"]}})
        if C["bookings"]:
            await db.health_bookings.delete_many({"id": {"$in": C["bookings"]}})
    run(clean)


# ---------------- Rx PDFs (medicine Rx / lab order) ----------------
class TestRxPdf:
    def test_split_pdfs(self):
        e = finalise(new_booking())
        S["erx"] = e["id"]
        S["rx_no"] = e["rx_no"]
        r = requests.get(f"{BASE}/service-partners/me/care/rx/{e['id']}/pdf?part=medicines", headers=H("doc"), timeout=T)
        assert r.status_code == 200 and r.headers["content-type"].startswith("application/pdf")
        t = pdf_text(r.content)
        assert "MEDICINE PRESCRIPTION" in t.upper() and "Dolo" in t and "Lipid" not in t, t[:600]
        r = requests.get(f"{BASE}/service-partners/me/care/rx/{e['id']}/pdf?part=tests", headers=H("doc"), timeout=T)
        assert r.status_code == 200
        t = pdf_text(r.content)
        assert "LAB TEST ORDER" in t.upper() and "Lipid" in t and "Dolo" not in t, t[:600]
        # full PDF contains both
        t = pdf_text(requests.get(f"{BASE}/service-partners/me/care/rx/{e['id']}/pdf", headers=H("doc"), timeout=T).content)
        assert "Dolo" in t and "Lipid" in t

    def test_customer_split_pdfs(self):
        for part, want, no in (("medicines", "Dolo", "Lipid"), ("tests", "Lipid", "Dolo")):
            r = requests.get(f"{BASE}/me/care/rx/{S['erx']}/pdf?part={part}", headers=cust_h(), timeout=T)
            assert r.status_code == 200, r.text
            t = pdf_text(r.content)
            assert want in t and no not in t


# ---------------- Rx routing ----------------
class TestRxRoute:
    def test_partners_list(self):
        r = requests.get(f"{BASE}/service-partners/me/care/rx-partners?kind=pharmacy", headers=H("doc"), timeout=T)
        assert r.status_code == 200
        ps = r.json()["partners"]
        assert any(p["id"] == PH_PID for p in ps) and all("km" in p for p in ps)
        r = requests.get(f"{BASE}/service-partners/me/care/rx-partners?kind=lab&q=Trivandrum", headers=H("doc"), timeout=T)
        assert r.status_code == 200 and any(p["id"] == LAB_PID for p in r.json()["partners"])
        assert requests.get(f"{BASE}/service-partners/me/care/rx-partners?kind=xyz", headers=H("doc"), timeout=T).status_code == 400

    def test_access_denied(self):
        b = {"kind": "pharmacy", "mode": "patient"}
        assert requests.post(f"{BASE}/service-partners/me/care/rx/{S['erx']}/route", json=b, headers=opdesk_h(), timeout=T).status_code == 403
        assert requests.post(f"{BASE}/service-partners/me/care/rx/{S['erx']}/route", json=b, headers=H("ph"), timeout=T).status_code == 403
        assert requests.get(f"{BASE}/service-partners/me/care/rx-partners?kind=lab", headers=H("lab"), timeout=T).status_code == 403
        assert requests.post(f"{BASE}/service-partners/me/care/rx/nonexistent-x/route", json=b, headers=H("doc"), timeout=T).status_code == 404

    def test_others_rx_404(self):
        async def f(db):
            e = await db.e_prescriptions.find_one({"doctor_id": {"$ne": DOC_PID}}, {"_id": 0, "id": 1})
            if e:
                return e["id"]
            i = f"TEST_353_other_{uuid.uuid4().hex[:6]}"
            await db.e_prescriptions.insert_one({"id": i, "doctor_id": "TEST_other_doc", "rx_no": "TEST-353", "medicines": [{"name": "x"}], "tests": []})
            C["erx"].append(i)
            return i
        oid = run(f)
        assert requests.post(f"{BASE}/service-partners/me/care/rx/{oid}/route", json={"kind": "pharmacy", "mode": "patient"}, headers=H("doc"), timeout=T).status_code == 404

    def test_validation(self):
        e = finalise(new_booking(), meds=True, tests=False)
        S["meds_only"] = e["id"]
        r = requests.post(f"{BASE}/service-partners/me/care/rx/{e['id']}/route", json={"kind": "lab", "mode": "patient"}, headers=H("doc"), timeout=T)
        assert r.status_code == 400
        r = requests.post(f"{BASE}/service-partners/me/care/rx/{S['erx']}/route", json={"kind": "pharmacy", "mode": "partner", "partner_id": "bogus"}, headers=H("doc"), timeout=T)
        assert r.status_code == 404
        # lab partner id used as pharmacy → 404
        r = requests.post(f"{BASE}/service-partners/me/care/rx/{S['erx']}/route", json={"kind": "pharmacy", "mode": "partner", "partner_id": LAB_PID}, headers=H("doc"), timeout=T)
        assert r.status_code == 404
        r = requests.post(f"{BASE}/service-partners/me/care/rx/{S['erx']}/route", json={"kind": "other", "mode": "patient"}, headers=H("doc"), timeout=T)
        assert r.status_code == 422

    def test_route_patient(self):
        r = requests.post(f"{BASE}/service-partners/me/care/rx/{S['erx']}/route", json={"kind": "pharmacy", "mode": "patient"}, headers=H("doc"), timeout=T)
        assert r.status_code == 200 and r.json()["pharmacy_route"]["mode"] == "patient"

    def test_route_pharmacy_partner(self):
        r = requests.post(f"{BASE}/service-partners/me/care/rx/{S['erx']}/route", json={"kind": "pharmacy", "mode": "partner", "partner_id": PH_PID}, headers=H("doc"), timeout=T)
        assert r.status_code == 200, r.text
        assert r.json()["pharmacy_route"]["partner_id"] == PH_PID

        async def f(db):
            rx = await db.prescriptions.find_one({"erx_id": S["erx"], "reorder_of": None}, {"_id": 0})
            al = await db.mdb_partner_alerts.find_one({"partner_id": PH_PID, "kind": "rx_sent_pharmacy", "dedupe": f"rxsent:{S['erx']}:pharmacy:{PH_PID}"}, {"_id": 0})
            ca = await db.customer_alerts.find_one({"customer_id": CID, "ref_id": S["erx"]}, {"_id": 0})
            return rx, al, ca
        rx, al, ca = run(f)
        assert rx and rx["partner_id"] == PH_PID and rx["status"] == "submitted"
        assert al, "partner alert missing"
        assert ca and ca.get("link") == f"/me/care/rx/{S['erx']}", ca

    def test_route_lab_partner(self):
        r = requests.post(f"{BASE}/service-partners/me/care/rx/{S['erx']}/route", json={"kind": "lab", "mode": "partner", "partner_id": LAB_PID}, headers=H("doc"), timeout=T)
        assert r.status_code == 200, r.text

        async def f(db):
            return await db.mdb_partner_alerts.find_one({"partner_id": LAB_PID, "kind": "rx_sent_lab"}, {"_id": 0, "text": 1})
        assert run(f)

    def test_inbox(self):
        for n, kind in (("ph", "pharmacy"), ("lab", "lab")):
            r = requests.get(f"{BASE}/service-partners/me/rx-inbox", headers=H(n), timeout=T)
            assert r.status_code == 200, r.text
            d = r.json()
            assert d["kind"] == kind
            row = next((x for x in d["prescriptions"] if x["id"] == S["erx"]), None)
            assert row and row["sent_to_you"] and row["patient_name"] == "TEST_353 Patient", row
            assert "mr_no" in row
        assert requests.get(f"{BASE}/service-partners/me/rx-inbox", headers=H("doc"), timeout=T).status_code == 403

    def test_conflicts_409(self):
        async def f(db):
            await db.prescriptions.update_one({"erx_id": S["erx"], "reorder_of": None}, {"$set": {"status": "quoted"}})
            await db.e_prescriptions.update_one({"id": S["erx"]}, {"$set": {"lab_booking_id": "TEST_fake_lab_bk"}})
        run(f)
        r = requests.post(f"{BASE}/service-partners/me/care/rx/{S['erx']}/route", json={"kind": "pharmacy", "mode": "partner", "partner_id": PH_PID}, headers=H("doc"), timeout=T)
        assert r.status_code == 409
        r = requests.post(f"{BASE}/service-partners/me/care/rx/{S['erx']}/route", json={"kind": "lab", "mode": "partner", "partner_id": LAB_PID}, headers=H("doc"), timeout=T)
        assert r.status_code == 200  # stale/missing lab booking no longer blocks routing

        async def g(db):
            await db.e_prescriptions.update_one({"id": S["erx"]}, {"$unset": {"lab_booking_id": ""}})
        run(g)


# ---------------- Website builder ----------------
def site_body(**kw):
    b = {"theme": "medical_green", "colors": {"primary": "#0F766E", "secondary": "#14B8A6", "button": "#0F766E", "background": "#F4FBF9", "text": "#1F2937", "header": "#0F766E"},
         "sections": [{"key": "about", "visible": True}, {"key": "hero", "visible": True}, {"key": "socials", "visible": False}, {"key": "bogus", "visible": True}],
         "tagline": "TEST_353 tagline", "services": ["ECG", "  ", "Echo"], "published": True}
    b.update(kw)
    return b


class TestWebsite:
    def test_get(self):
        r = requests.get(f"{BASE}/service-partners/me/care/website", headers=H("doc"), timeout=T)
        assert r.status_code == 200
        d = r.json()
        assert set(d["presets"]) == {"professional_blue", "medical_green", "premium_violet", "rescigo_classic"} and d["slug"] == SLUG
        assert len(d["website"]["sections"]) == 9

    def test_access(self):
        assert requests.get(f"{BASE}/service-partners/me/care/website", headers=opdesk_h(), timeout=T).status_code == 403
        assert requests.get(f"{BASE}/service-partners/me/care/website", headers=H("ph"), timeout=T).status_code == 403
        assert requests.get(f"{BASE}/service-partners/me/care/articles", headers=H("lab"), timeout=T).status_code == 403

    def test_hex_422(self):
        b = site_body()
        b["colors"]["primary"] = "red"
        assert requests.put(f"{BASE}/service-partners/me/care/website", json=b, headers=H("doc"), timeout=T).status_code == 422

    def test_put_persist(self):
        r = requests.put(f"{BASE}/service-partners/me/care/website", json=site_body(), headers=H("doc"), timeout=T)
        assert r.status_code == 200, r.text
        w = requests.get(f"{BASE}/service-partners/me/care/website", headers=H("doc"), timeout=T).json()["website"]
        keys = [s["key"] for s in w["sections"]]
        assert keys[:3] == ["about", "hero", "socials"] and "bogus" not in keys and len(keys) == 9
        assert w["sections"][2]["visible"] is False
        assert w["services"] == ["ECG", "Echo"] and w["tagline"] == "TEST_353 tagline" and w["theme"] == "medical_green"
        p = requests.get(f"{BASE}/public/doctors/{SLUG}/site", timeout=T)
        assert p.status_code == 200
        pd = p.json()
        assert pd["website"]["colors"]["primary"] == "#0F766E" and len(pd["timings"]) == 7
        pv = requests.get(f"{BASE}/service-partners/me/care/website/preview", headers=H("doc"), timeout=T)
        assert pv.status_code == 200 and pv.json()["website"]["tagline"] == "TEST_353 tagline"

    def test_unpublish(self):
        r = requests.put(f"{BASE}/service-partners/me/care/website", json=site_body(published=False), headers=H("doc"), timeout=T)
        assert r.status_code == 200 and r.json()["website"]["published"] is False
        assert requests.get(f"{BASE}/public/doctors/{SLUG}/site", timeout=T).status_code == 404
        assert requests.get(f"{BASE}/public/doctors/{SLUG}", timeout=T).status_code == 404
        r = requests.put(f"{BASE}/service-partners/me/care/website", json=site_body(published=True), headers=H("doc"), timeout=T)
        assert r.json()["website"]["published"] is True
        assert requests.get(f"{BASE}/public/doctors/{SLUG}", timeout=T).status_code == 200


# ---------------- Health articles ----------------
class TestArticles:
    def test_crud(self):
        r = requests.post(f"{BASE}/service-partners/me/care/articles", json={"title": "TEST_353 Heart health", "body": "Walk thirty minutes a day for your heart.", "tags": ["heart", " "], "status": "draft"}, headers=H("doc"), timeout=T)
        assert r.status_code == 200, r.text
        a = r.json()
        C["articles"].append(a["id"])
        assert a["tags"] == ["heart"] and a["published_at"] is None
        site = requests.get(f"{BASE}/public/doctors/{SLUG}/site", timeout=T).json()
        assert all(x["id"] != a["id"] for x in site["articles"]), "draft leaked to public site"
        r = requests.put(f"{BASE}/service-partners/me/care/articles/{a['id']}", json={"title": "TEST_353 Heart health v2", "body": "Walk thirty minutes a day for your heart.", "status": "published"}, headers=H("doc"), timeout=T)
        assert r.status_code == 200 and r.json()["published_at"]
        site = requests.get(f"{BASE}/public/doctors/{SLUG}/site", timeout=T).json()
        assert any(x["id"] == a["id"] and x["title"].endswith("v2") for x in site["articles"])
        assert requests.post(f"{BASE}/service-partners/me/care/articles", json={"title": "x", "body": "short"}, headers=H("doc"), timeout=T).status_code == 422
        assert requests.delete(f"{BASE}/service-partners/me/care/articles/{a['id']}", headers=H("doc"), timeout=T).status_code == 200
        assert requests.delete(f"{BASE}/service-partners/me/care/articles/{a['id']}", headers=H("doc"), timeout=T).status_code == 404
        lst = requests.get(f"{BASE}/service-partners/me/care/articles", headers=H("doc"), timeout=T).json()["articles"]
        assert all(x["id"] != a["id"] for x in lst)
        site = requests.get(f"{BASE}/public/doctors/{SLUG}/site", timeout=T).json()
        assert all(x["id"] != a["id"] for x in site["articles"])

        async def f(db):
            return await db.doctor_articles.find_one({"id": a["id"]}, {"_id": 0, "status": 1})
        assert run(f)["status"] == "deleted"
