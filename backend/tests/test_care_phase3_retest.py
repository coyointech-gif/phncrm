# Rescigo Care phase 3 retest (iteration 347): tri-state partner features, /clinic slug default, walk-in validation, events, docs 413, approvals.
# Rescigo Care phase 3 regression: OP queue engine (walk-in/emergency/priority/transfer/events/eta), desk (patient lookup, cash),
# doctor profile + verification, public doctor page, Super Admin features/approvals, partner site + custom domain
import json
import os
import random
import subprocess
import uuid

import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/frontend/.env")
load_dotenv("/app/backend/.env")
BASE = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/") + "/api"
mdb = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
DOC_PID = "b7f321c1-3c1d-4c91-a21f-7b8e85292b6a"
TEN = "tenant_rescigo_default"
PH_PID = "2954eaef-0159-48e9-a3a6-c9c4f4cb81b4"
LAB_PID = "a634d092-2b96-415b-adc7-f1dfd2618cf8"
LAB = None
T = 60
P = f"{BASE}/service-partners/me/care"
A = f"{BASE}/crm/care"


def _h(t):
    return {"Authorization": f"Bearer {t}"}


DR = _h(open("/root/doc_tok.txt").read().strip())
PH = _h(open("/root/ph_tok.txt").read().strip())
LABH = _h(open("/root/lab_tok.txt").read().strip())
GEN = _h(open("/root/gen_tok.txt").read().strip())
SA = _h(open("/root/sa_tok.txt").read().strip())
CPHONE = json.load(open("/root/ctok2.json"))["user"]["phone"]
DATE = f"2098-{random.randint(1, 12):02d}-{random.randint(1, 28):02d}"
S = {"bookings": [], "approval_ids_before": None, "test_partner": None}


def q(body):
    return requests.post(f"{P}/queue", json={"date": DATE, **body}, headers=DR, timeout=T)


def feats(flags, partner_id=None):
    url = f"{A}/features" + (f"?partner_id={partner_id}" if partner_id else "")
    r = requests.put(url, json={"flags": flags, "reason": "TEST_ toggle"}, headers=SA, timeout=T)
    assert r.status_code == 200, r.text
    return r.json()


def settings(**kw):
    r = requests.put(f"{A}/settings", json=kw, headers=SA, timeout=T)
    assert r.status_code == 200, r.text


@pytest.fixture(scope="module", autouse=True)
def setup_teardown():
    subprocess.run(["python3", "/app/backend/tests/snap_care3.py", "save"], check=True, capture_output=True)
    S["approval_ids_before"] = {a["id"] for a in mdb.care_approvals.find({}, {"_id": 0, "id": 1})}
    tp = {"id": "TEST_" + uuid.uuid4().hex[:8], "tenant_id": TEN, "name": "TEST_ Dr Transfer", "subcategory": "doctor", "category": "health",
          "is_active": True}
    mdb.service_partners.insert_one(dict(tp))
    S["test_partner"] = tp["id"]
    others = {pid: mdb.service_partners.find_one({"id": pid}, {"_id": 0, "site": 1, "feature_flags": 1}) for pid in (PH_PID, LAB_PID)}
    yield
    for pid, o in others.items():
        unset = {k: "" for k in ("site", "feature_flags") if k not in o}
        upd = {"$set": o} if o else {}
        if unset:
            upd["$unset"] = unset
        mdb.service_partners.update_one({"id": pid}, upd)
    mdb.doctor_documents.delete_many({"partner_id": DOC_PID, "name": {"$regex": "^TEST_"}, "id": {"$in": S.get("doc_ids", [])}})
    ids = S["bookings"]
    mdb.health_bookings.delete_many({"id": {"$in": ids}})
    mdb.op_queue_events.delete_many({"partner_id": {"$in": [DOC_PID, tp["id"]]}, "date": DATE})
    mdb.op_queue_state.delete_many({"partner_id": DOC_PID, "date": DATE})
    mdb.service_partners.delete_one({"id": tp["id"]})
    new = [a["id"] for a in mdb.care_approvals.find({}, {"_id": 0, "id": 1}) if a["id"] not in S["approval_ids_before"]]
    mdb.care_approvals.delete_many({"id": {"$in": new}})
    subprocess.run(["python3", "/app/backend/tests/snap_care3.py", "restore"], check=True, capture_output=True)


# ── Queue engine
class TestQueue:
    def test_walkin_cash_paid(self):
        r = q({"action": "walk_in", "kind": "walk_in", "name": "TEST_ Walk Cash", "phone": "9000000001", "pay_method": "cash", "age": 30, "gender": "M"})
        assert r.status_code == 200, r.text
        t = r.json()["ticket"]
        S["bookings"].append(t["booking_id"])
        assert t["payment"] == "paid" and t["method"] == "cash" and t["token_no"] >= 1 and not t["emergency"]
        row = next(x for x in r.json()["tokens"] if x["id"] == t["booking_id"])
        assert row["op_status"] == "checked_in" and row["walk_in"] and row["pay_method"] == "cash"

    @pytest.mark.parametrize("pm", ["upi", "card"])
    def test_walkin_upi_card(self, pm):
        r = q({"action": "walk_in", "kind": "walk_in", "name": f"TEST_ Walk {pm}", "pay_method": pm})
        assert r.status_code == 200, r.text
        S["bookings"].append(r.json()["ticket"]["booking_id"])
        assert r.json()["ticket"]["payment"] == "paid"

    def test_walkin_later_pending(self):
        r = q({"action": "walk_in", "kind": "walk_in", "name": "TEST_ Walk Later", "pay_method": "later"})
        assert r.status_code == 200
        t = r.json()["ticket"]
        S["bookings"].append(t["booking_id"])
        S["later"] = t["booking_id"]
        assert t["payment"] == "pending"

    def test_walkin_name_required(self):
        assert q({"action": "walk_in", "kind": "walk_in", "name": " "}).status_code == 400

    @pytest.mark.parametrize("body", [{"kind": "walk_in", "pay_method": "bitcoin"}, {"kind": "weird", "pay_method": "cash"}, {"kind": "emergency"}])
    def test_walkin_validation_400_and_not_logged(self, body):
        before = mdb.op_queue_events.count_documents({"partner_id": DOC_PID, "date": DATE})
        r = q({"action": "walk_in", "name": "TEST_ Invalid", **body})
        assert r.status_code == 400, r.text
        assert mdb.op_queue_events.count_documents({"partner_id": DOC_PID, "date": DATE}) == before
        assert mdb.health_bookings.count_documents({"details.patient_name": "TEST_ Invalid", "details.slot_date": DATE}) == 0

    def test_status_reject_not_logged(self):
        before = mdb.op_queue_events.count_documents({"partner_id": DOC_PID, "date": DATE})
        assert q({"action": "status", "booking_id": S["bookings"][0], "status": "bogus"}).status_code == 400
        assert mdb.op_queue_events.count_documents({"partner_id": DOC_PID, "date": DATE}) == before

    def test_emergency_priority_first(self):
        r = q({"action": "walk_in", "kind": "emergency", "name": "TEST_ Emerg", "reason": "Chest pain"})
        assert r.status_code == 200, r.text
        j = r.json()
        t = j["ticket"]
        S["bookings"].append(t["booking_id"])
        S["emerg"] = t["booking_id"]
        assert t["emergency"] is True
        print("emergency payment:", t["payment"], t["method"], t["amount"])
        assert t["payment"] == "exempt" and t["method"] == "exempt"
        ev = mdb.op_queue_events.find_one({"partner_id": DOC_PID, "date": DATE, "action": "emergency"})
        assert ev and ev.get("booking_id") == t["booking_id"]
        ev2 = mdb.op_queue_events.find_one({"partner_id": DOC_PID, "date": DATE, "action": "walk_in"})
        assert ev2 and ev2.get("booking_id") in S["bookings"]
        assert j["tokens"][0]["id"] == t["booking_id"] and j["tokens"][0]["op_status"] == "priority" and j["tokens"][0]["emergency"]
        assert isinstance(j["avg_consult_min"], (int, float)) and j["tokens"][0]["eta_min"] == 0
        assert all("eta_min" in x for x in j["tokens"])

    def test_emergency_blocked_by_setting(self):
        settings(emergency_enabled=False)
        try:
            r = q({"action": "walk_in", "kind": "emergency", "name": "TEST_ E blocked", "reason": "x"})
            assert r.status_code == 400 and "switched off" in r.text
        finally:
            settings(emergency_enabled=True)

    def test_emergency_blocked_by_feature(self):
        feats({"emergency_op": False}, DOC_PID)
        try:
            r = q({"action": "walk_in", "kind": "emergency", "name": "TEST_ E blocked2", "reason": "x"})
            assert r.status_code == 400
        finally:
            feats({"emergency_op": True}, DOC_PID)

    def test_walkin_blocked_by_setting(self):
        settings(walkin_enabled=False)
        try:
            assert q({"action": "walk_in", "kind": "walk_in", "name": "TEST_ W blocked"}).status_code == 400
        finally:
            settings(walkin_enabled=True)

    def test_emergency_limit(self):
        settings(emergency_limit=1)
        try:
            r = q({"action": "walk_in", "kind": "emergency", "name": "TEST_ E limit", "reason": "x"})
            assert r.status_code == 400 and "limit" in r.text
        finally:
            settings(emergency_limit=0)

    def test_call_next_emergency_first(self):
        r = q({"action": "call_next"})
        assert r.status_code == 200, r.text
        row = next(x for x in r.json()["tokens"] if x["id"] == S["emerg"])
        assert row["op_status"] == "in_consult"
        r = q({"action": "call_next"})  # next normal token (cash walk-in #first)
        rows = r.json()["tokens"]
        assert next(x for x in rows if x["id"] == S["emerg"])["op_status"] == "done"
        assert next(x for x in rows if x["id"] == S["bookings"][0])["op_status"] == "in_consult"

    @pytest.mark.parametrize("st", ["referred", "cancelled", "priority"])
    def test_status_needs_reason(self, st):
        r = q({"action": "status", "booking_id": S["bookings"][1], "status": st})
        assert r.status_code == 400

    def test_status_called_and_priority(self):
        r = q({"action": "status", "booking_id": S["bookings"][1], "status": "called"})
        assert r.status_code == 200
        r = q({"action": "status", "booking_id": S["bookings"][2], "status": "priority", "reason": "TEST_ breathless"})
        assert r.status_code == 200
        row = next(x for x in r.json()["tokens"] if x["id"] == S["bookings"][2])
        assert row["emergency"] and row["op_status"] == "priority" and r.json()["tokens"][0]["emergency"]

    def test_queue_doctors(self):
        r = requests.get(f"{P}/queue/doctors", headers=DR, timeout=T)
        assert r.status_code == 200
        ids = [d["id"] for d in r.json()["doctors"]]
        assert S["test_partner"] in ids and DOC_PID not in ids

    def test_transfer(self):
        bad = q({"action": "transfer", "booking_id": S["bookings"][1], "to_partner_id": S["test_partner"]})
        assert bad.status_code == 400
        r = q({"action": "transfer", "booking_id": S["bookings"][1], "to_partner_id": S["test_partner"], "reason": "TEST_ specialist"})
        assert r.status_code == 200, r.text
        assert all(x["id"] != S["bookings"][1] for x in r.json()["tokens"])
        b = mdb.health_bookings.find_one({"id": S["bookings"][1]})
        assert b["partner_id"] == S["test_partner"] and b["details"]["token_no"]

    def test_events_logged(self):
        r = requests.get(f"{P}/queue/events?date={DATE}", headers=DR, timeout=T)
        acts = [e["action"] for e in r.json()["events"]]
        for a in ("walk_in", "call_next", "status", "transfer"):
            assert a in acts
        print("events:", len(acts))


# ── Desk
class TestDesk:
    def test_patient_lookup(self):
        r = requests.get(f"{P}/queue/patient", params={"phone": CPHONE}, headers=DR, timeout=T)
        assert r.status_code == 200
        print("lookup:", r.json()["patients"][:3])
        r2 = requests.get(f"{P}/queue/patient", params={"phone": "9000000001"}, headers=DR, timeout=T)
        assert any(p["name"] == "TEST_ Walk Cash" and p["source"] == "Previous visit" for p in r2.json()["patients"])

    def test_collect_and_cash(self):
        r = q({"action": "collect", "booking_id": S["later"], "pay_method": "upi"})
        assert r.status_code == 200, r.text
        assert q({"action": "collect", "booking_id": S["later"], "pay_method": "upi"}).status_code == 400
        b = mdb.health_bookings.find_one({"id": S["later"]})
        print("collected_by:", b["details"].get("collected_by"))
        assert b["payment_status"] == "paid" and b["details"]["payment_method"] == "upi"
        c = requests.get(f"{P}/queue/cash?date={DATE}", headers=DR, timeout=T).json()
        assert c["by_method"].get("cash", 0) > 0 and c["by_method"].get("upi", 0) > 0 and c["by_method"].get("card", 0) > 0
        assert abs(c["total"] - sum(c["by_method"].values())) < 0.01
        assert any(x["by"] for x in c["rows"])

    def test_non_doctor_queue_forbidden(self):
        assert requests.get(f"{P}/queue", headers=PH, timeout=T).status_code == 403


# ── Doctor profile + verification + public
class TestProfile:
    def _cur(self):
        return requests.get(f"{P}/profile", headers=DR, timeout=T).json()

    def _put(self, **kw):
        cur = self._cur()
        keys = ("display_name", "gender", "specialty", "secondary_specialties", "department", "designation", "experience_years", "languages", "bio",
                "previous_institutions", "qualifications", "licence", "socials", "socials_visible", "slug", "seo_title", "seo_description", "public")
        body = {k: cur.get(k) for k in keys if cur.get(k) is not None}
        body.update(kw)
        return requests.put(f"{P}/profile", json=body, headers=DR, timeout=T)

    def test_get_profile(self):
        r = requests.get(f"{P}/profile", headers=DR, timeout=T)
        assert r.status_code == 200 and r.json()["slug"] == "dr-vikram-iyer" and "features" in r.json()
        assert requests.get(f"{P}/profile", headers=PH, timeout=T).status_code == 403

    def test_upload_docs(self):
        png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
        r = requests.post(f"{P}/profile/document", files={"file": ("TEST_cert.png", png, "image/png")}, headers=DR, timeout=T)
        assert r.status_code == 200, r.text
        S["cert"] = r.json()["path"]
        assert S["cert"].startswith(f"rescigo-health/doctor-docs/{DOC_PID}/")
        rec = mdb.doctor_documents.find_one({"path": S["cert"]})
        assert rec and rec["partner_id"] == DOC_PID and rec["size"] == len(png) and rec["content_type"] == "image/png"
        S.setdefault("doc_ids", []).append(rec["id"])
        big = requests.post(f"{P}/profile/document", files={"file": ("TEST_big.pdf", b"0" * (8 * 1024 * 1024 + 10), "application/pdf")}, headers=DR, timeout=120)
        assert big.status_code == 413, big.text
        assert "8 MB" in big.text
        assert requests.get(f"{P}/profile/document", params={"path": S["cert"]}, headers=PH, timeout=T).status_code in (403, 404)
        g = requests.get(f"{P}/profile/document", params={"path": S["cert"]}, headers=DR, timeout=T)
        assert g.status_code == 200 and g.content == png
        print("download ct:", g.headers.get("content-type"))
        pdf = requests.post(f"{P}/profile/document", files={"file": ("TEST_q.pdf", b"%PDF-1.4 test", "application/pdf")}, headers=DR, timeout=T)
        assert pdf.status_code == 200
        S["doc_ids"].append(mdb.doctor_documents.find_one({"path": pdf.json()["path"]})["id"])
        a = requests.get(f"{A}/doctors/{DOC_PID}/document", params={"path": pdf.json()["path"]}, headers=SA, timeout=T)
        assert a.status_code == 200 and a.content == b"%PDF-1.4 test" and "pdf" in a.headers.get("content-type", "")
        bad = requests.post(f"{P}/profile/document", files={"file": ("x.txt", b"hi", "text/plain")}, headers=DR, timeout=T)
        assert bad.status_code == 400
        assert requests.get(f"{P}/profile/document", params={"path": S["cert"]}, timeout=T).status_code in (401, 403)
        # admin can read
        assert requests.get(f"{A}/doctors/{DOC_PID}/document", params={"path": S["cert"]}, headers=SA, timeout=T).status_code == 200

    def test_slug_conflict(self):
        mdb.doctor_profiles.insert_one({"partner_id": "TEST_other", "slug": "test-taken-slug"})
        try:
            assert self._put(slug="test-taken-slug").status_code == 409
        finally:
            mdb.doctor_profiles.delete_one({"partner_id": "TEST_other"})

    def test_submit_requires_cert(self):
        lic = {"council": "Kerala Medical Council", "reg_no": "KMC-12345", "cert_path": None}
        assert self._put(licence=lic).status_code == 200
        assert requests.post(f"{P}/profile/submit", headers=DR, timeout=T).status_code == 400
        lic["cert_path"] = S["cert"]
        assert self._put(licence=lic, qualifications=[{"degree": "MBBS", "institution": "GMC", "year": 2008}, {"degree": "MD", "year": 2012}]).status_code == 200
        r = requests.post(f"{P}/profile/submit", headers=DR, timeout=T)
        assert r.status_code == 200 and self._cur()["verification_status"] == "submitted"
        assert mdb.service_partners.find_one({"id": DOC_PID})["is_verified"] is False

    def test_public_unverified(self):
        r = requests.get(f"{BASE}/public/doctors/dr-vikram-iyer", timeout=T)
        assert r.status_code == 200
        j = r.json()
        assert j["verified"] is False and j["reg_no"] is None and len(j["qualifications"]) == 2
        assert j["fees"]["video"] == 400 and j["modes"]["video"] is True and j["fees"]["clinic"] == 800

    def test_admin_verify_reason_rules(self):
        for st in ("rejected", "suspended", "info_required"):
            assert requests.post(f"{A}/doctors/{DOC_PID}/verify", json={"status": st}, headers=SA, timeout=T).status_code == 400
        assert requests.post(f"{A}/doctors/{DOC_PID}/verify", json={"status": "bogus"}, headers=SA, timeout=T).status_code == 400
        assert requests.post(f"{A}/doctors/{DOC_PID}/verify", json={"status": "verified"}, headers=DR, timeout=T).status_code in (401, 403)
        r = requests.post(f"{A}/doctors/{DOC_PID}/verify", json={"status": "verified"}, headers=SA, timeout=T)
        assert r.status_code == 200
        d = requests.get(f"{A}/doctors", headers=SA, timeout=T).json()["doctors"]
        assert next(x for x in d if x["id"] == DOC_PID)["verification_status"] == "verified"
        ap = requests.get(f"{A}/approvals", headers=SA, timeout=T).json()["approvals"]
        a = next(a for a in ap if a["type"] == "doctor_verification" and a["partner_id"] == DOC_PID and a["after"] == "verified")
        assert a["requested_by"] == "hello.reactdm@gmail.com" and a["decided_by"] == "hello.reactdm@gmail.com"
        # submit on verified doctor flips is_verified false
        assert mdb.service_partners.find_one({"id": DOC_PID})["is_verified"] is True

    def test_public_verified_and_hidden_socials(self):
        assert self._put(socials={"linkedin": "https://linkedin.com/in/x", "instagram": "https://instagram.com/x"},
                         socials_visible={"instagram": False}).status_code == 200
        j = requests.get(f"{BASE}/public/doctors/dr-vikram-iyer", timeout=T).json()
        assert j["verified"] is True and j["reg_no"] == "KMC-12345"
        assert "linkedin" in j["socials"] and "instagram" not in j["socials"]

    def test_credential_edit_resets(self):
        lic = dict(self._cur()["licence"])
        lic["reg_no"] = "KMC-99999"
        assert self._put(licence=lic).status_code == 200
        assert self._cur()["verification_status"] == "submitted"
        assert requests.get(f"{BASE}/public/doctors/dr-vikram-iyer", timeout=T).json()["verified"] is False

    def test_public_404s(self):
        assert self._put(public=False).status_code == 200
        assert requests.get(f"{BASE}/public/doctors/dr-vikram-iyer", timeout=T).status_code == 404
        assert self._put(public=True).status_code == 200
        feats({"doctor_profile": False}, DOC_PID)
        try:
            assert requests.get(f"{BASE}/public/doctors/dr-vikram-iyer", timeout=T).status_code == 404
        finally:
            feats({"doctor_profile": True}, DOC_PID)
        assert requests.get(f"{BASE}/public/doctors/dr-vikram-iyer", timeout=T).status_code == 200

    def test_fast_track_fee_approval(self):
        r = self._put(fast_track_fee=150)
        assert r.status_code == 200
        ap = requests.get(f"{A}/approvals?status=pending", headers=SA, timeout=T).json()["approvals"]
        a = next(x for x in ap if x["type"] == "fast_track_fee" and x["partner_id"] == DOC_PID and x["after"] == 150)
        assert self._cur().get("fast_track_fee") != 150
        assert requests.post(f"{A}/approvals/{a['id']}", json={"approve": False}, headers=SA, timeout=T).status_code == 400
        assert requests.post(f"{A}/approvals/{a['id']}", json={"approve": True}, headers=SA, timeout=T).status_code == 200
        assert self._cur().get("fast_track_fee") == 150
        assert requests.post(f"{A}/approvals/{a['id']}", json={"approve": True}, headers=SA, timeout=T).status_code == 404
        self._put(fast_track_fee=175)
        assert self._cur()["pending_fast_track_fee"] == 175
        ap = requests.get(f"{A}/approvals?status=pending", headers=SA, timeout=T).json()["approvals"]
        b = next(x for x in ap if x["type"] == "fast_track_fee" and x["after"] == 175)
        assert requests.post(f"{A}/approvals/{b['id']}", json={"approve": False, "reason": "TEST_ too high"}, headers=SA, timeout=T).status_code == 200
        assert self._cur().get("fast_track_fee") == 150


# ── Features + site + domain
class TestSite:
    def test_features_global_and_partner(self):
        g = requests.get(f"{A}/features", headers=SA, timeout=T).json()
        assert g["global"]["custom_domain"]["on"] is False and g["global"]["white_label"]["on"] is False
        pp = requests.get(f"{A}/features?partner_id={DOC_PID}", headers=SA, timeout=T).json()
        assert "partner" in pp and pp["partner"]["walk_in"]["on"] is True
        assert requests.get(f"{A}/features?partner_id=nope", headers=SA, timeout=T).status_code == 404
        assert requests.get(f"{A}/features", headers=DR, timeout=T).status_code in (401, 403)

    def test_site_put_and_public(self):
        slug = "test-vikram-site-" + uuid.uuid4().hex[:4]
        r = requests.put(f"{P}/site", json={"slug": slug, "about": "TEST_ about", "brand_color": "#112233", "branding": "co_branded"}, headers=DR, timeout=T)
        assert r.status_code == 200, r.text
        assert r.json()["slug"] == slug
        S["site_slug"] = slug
        wl = requests.put(f"{P}/site", json={"slug": slug, "branding": "white_label"}, headers=DR, timeout=T)
        assert wl.status_code == 400
        pub = requests.get(f"{BASE}/public/partner-site/{slug}", timeout=T)
        assert pub.status_code == 200 and pub.json()["about"] == "TEST_ about" and pub.json()["brand_color"] == "#112233"
        assert any(d.get("slug") == "dr-vikram-iyer" for d in pub.json()["doctors"])
        assert requests.get(f"{BASE}/public/partner-site/no-such-slug-xyz", timeout=T).status_code == 404

    def test_site_other_partner_slug_conflict(self):
        r = requests.get(f"{P}/site", headers=PH, timeout=T)
        assert r.status_code == 200
        c = requests.put(f"{P}/site", json={"slug": S["site_slug"]}, headers=PH, timeout=T)
        assert c.status_code == 409

    def test_white_label_when_enabled(self):
        feats({"white_label": True}, DOC_PID)
        r = requests.put(f"{P}/site", json={"slug": S["site_slug"], "branding": "white_label"}, headers=DR, timeout=T)
        print("white_label partner-on/global-off:", r.status_code, r.text[:150])
        try:
            assert r.status_code == 200, r.text
        finally:
            feats({"white_label": None}, DOC_PID)
        pf = requests.get(f"{A}/features?partner_id={DOC_PID}", headers=SA, timeout=T).json()["partner"]["white_label"]
        assert pf["partner"] is None and pf["on"] is False

    def test_domain_flow(self):
        assert requests.post(f"{P}/site/domain", json={"domain": "booking.testclinic.in"}, headers=DR, timeout=T).status_code == 400
        feats({"custom_domain": True}, DOC_PID)
        try:
            r = requests.post(f"{P}/site/domain", json={"domain": "https://Booking.TestClinic.in/"}, headers=DR, timeout=T)
            assert r.status_code == 200, r.text
            j = r.json()
            assert j["domain"] == "booking.testclinic.in" and j["txt_name"] == "_rescigo.booking.testclinic.in" and j["txt_value"].startswith("rescigo-verify=")
            assert requests.post(f"{P}/site/domain", json={"domain": "booking.other.in"}, headers=PH, timeout=T).status_code == 400  # other partner still off
            g = requests.get(f"{A}/features", headers=SA, timeout=T).json()["global"]["custom_domain"]["on"]
            assert g is False
            assert requests.post(f"{P}/site/domain", json={"domain": "not a domain"}, headers=DR, timeout=T).status_code == 400
            v = requests.post(f"{P}/site/domain/verify", headers=DR, timeout=T)
            assert v.status_code == 200 and v.json()["verified"] is False
        finally:
            feats({"custom_domain": None}, DOC_PID)
        pf = requests.get(f"{A}/features?partner_id={DOC_PID}", headers=SA, timeout=T).json()["partner"]["custom_domain"]
        assert pf["partner"] is None and pf["on"] is False
        assert "custom_domain" not in (mdb.service_partners.find_one({"id": DOC_PID}).get("feature_flags") or {})
        assert requests.post(f"{P}/site/domain", json={"domain": "booking.testclinic.in"}, headers=DR, timeout=T).status_code == 400

    def test_global_off_default_on_overrides_partner(self):
        feats({"walk_in": True}, DOC_PID)
        feats({"walk_in": False})
        try:
            pf = requests.get(f"{A}/features?partner_id={DOC_PID}", headers=SA, timeout=T).json()["partner"]["walk_in"]
            assert pf["partner"] is True and pf["on"] is False
            assert q({"action": "walk_in", "kind": "walk_in", "name": "TEST_ W gl off"}).status_code == 400
        finally:
            feats({"walk_in": True})
            feats({"walk_in": None}, DOC_PID)

    def test_default_slug_persisted(self):
        r = requests.get(f"{P}/site", headers=LABH, timeout=T)
        assert r.status_code == 200
        slug = r.json()["slug"]
        assert slug and mdb.service_partners.find_one({"id": LAB_PID})["site"]["slug"] == slug
        pub = requests.get(f"{BASE}/public/partner-site/{slug}", timeout=T)
        assert pub.status_code == 200 and pub.json()["name"]
        S["lab_slug"] = slug
