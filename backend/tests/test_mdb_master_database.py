# Master Database (Phase 1) regression: catalogs, 2nd approval, partner suggest, stock, sale block, recall, equipment, compliance, imports, RBAC
import io
import os
import json
import uuid
import datetime as dt
import pytest
import requests

BASE_URL = os.environ.get('REACT_APP_BACKEND_URL', '').rstrip('/')
if not BASE_URL:
    for ln in open('/app/frontend/.env'):
        if ln.startswith('REACT_APP_BACKEND_URL='):
            BASE_URL = ln.split('=', 1)[1].strip().rstrip('/')
API = f"{BASE_URL}/api"
TOK = {k: open(f"/root/{k}_tok.txt").read().strip() for k in ("sa", "co", "ph", "eq", "doc", "lab", "ad", "cu")}
CREATED = {"medicines": [], "equipment": [], "stock": [], "units": [], "imports": [], "orders": [], "products": [], "docs": [], "specialities": [], "changes": []}
RUN = uuid.uuid4().hex[:6].upper()
TODAY = dt.date.today()


def H(k):
    return {"Authorization": f"Bearer {TOK[k]}"}


def get(k, path, **kw):
    return requests.get(f"{API}{path}", headers=H(k), timeout=60, **kw)


def post(k, path, body=None, **kw):
    return requests.post(f"{API}{path}", headers=H(k), json=body, timeout=60, **kw)


def put(k, path, body=None):
    return requests.put(f"{API}{path}", headers=H(k), json=body, timeout=60)


@pytest.fixture(scope="session", autouse=True)
def dump_created():
    yield
    json.dump(CREATED, open("/tmp/mdb_created.json", "w"))


@pytest.fixture(scope="module")
def generic_id():
    r = get("sa", "/mdb/c/generics/options")
    assert r.status_code == 200 and r.json()
    return r.json()[0]["id"]


@pytest.fixture(scope="module")
def active_med(generic_id):
    """TEST medicine created by superadmin and activated"""
    r = post("sa", "/mdb/c/medicines", {"name": f"TEST_Med{RUN}", "generic_ids": [generic_id], "manufacturer": "TEST Pharma", "form": "tablet", "strength": "500 mg", "schedule": "OTC", "rx_required": False})
    assert r.status_code == 200, r.text
    m = r.json()
    CREATED["medicines"].append(m["id"])
    assert m["status"] == "draft" and m["version"] == 1
    r = post("sa", f"/mdb/c/medicines/{m['id']}/status", {"status": "active", "verify": True})
    assert r.status_code == 200
    return m


# ---- Dashboard / settings / RBAC ----
class TestDashboard:
    def test_dashboard(self):
        r = get("sa", "/mdb/dashboard")
        assert r.status_code == 200
        d = r.json()
        keys = {c["key"] for c in d["cards"]}
        assert {"medicines", "specialities", "equipment", "doc_types"} <= keys
        assert "medicines_without_schedule" in d["missing"]
        assert d["pending_changes"] >= 1

    def test_settings_superadmin_only(self):
        assert put("co", "/mdb/settings", {"suspend_on_licence_expiry": False}).status_code == 403
        assert put("ad", "/mdb/settings", {"suspend_on_licence_expiry": False}).status_code == 403
        cur = get("sa", "/mdb/settings").json()
        r = put("sa", "/mdb/settings", {"expiry_alert_days": cur["expiry_alert_days"]})
        assert r.status_code == 200 and r.json()["expiry_alert_days"] == cur["expiry_alert_days"]

    def test_co_cannot_write_catalog(self, generic_id):
        assert post("co", "/mdb/c/specialities", {"name": "TEST_x"}).status_code == 403
        assert get("co", "/mdb/c/medicines").status_code == 200

    def test_partner_cannot_admin(self):
        assert get("ph", "/mdb/dashboard").status_code in (401, 403)


# ---- Catalog CRUD, history, delete rules ----
class TestCatalog:
    def test_create_search_delete_draft(self):
        deps = get("sa", "/mdb/c/departments/options").json()
        r = post("sa", "/mdb/c/specialities", {"name": f"TEST_Spec{RUN}", "department_ids": [deps[0]["id"]]})
        assert r.status_code == 200, r.text
        sid = r.json()["id"]
        CREATED["specialities"].append(sid)
        assert post("sa", "/mdb/c/specialities", {"name": f"test_spec{RUN}", "department_ids": [deps[0]["id"]]}).status_code == 409
        lst = get("sa", "/mdb/c/specialities", params={"q": f"TEST_Spec{RUN}"}).json()
        assert lst["total"] == 1
        assert put("sa", f"/mdb/c/specialities/{sid}", {"description": "edited"}).json().get("version") == 2
        h = get("sa", f"/mdb/c/specialities/{sid}/history").json()
        assert [x["action"] for x in h][:2] == ["update", "create"]
        assert h[0]["before"] == {"description": None}
        assert requests.delete(f"{API}/mdb/c/specialities/{sid}", headers=H("sa"), timeout=30).status_code == 200
        assert get("sa", "/mdb/c/specialities", params={"q": f"TEST_Spec{RUN}"}).json()["total"] == 0
        CREATED["specialities"].remove(sid)

    def test_required_fields_and_enum(self):
        assert post("sa", "/mdb/c/medicines", {"name": "TEST_bad"}).status_code == 400
        assert post("sa", "/mdb/c/departments", {"name": "TEST_bad", "system": "zzz"}).status_code == 400

    def test_delete_active_409(self, active_med):
        assert requests.delete(f"{API}/mdb/c/medicines/{active_med['id']}", headers=H("sa"), timeout=30).status_code == 409


# ---- Regulatory 2nd approval ----
class TestSecondApproval:
    def test_flow(self, active_med):
        r = put("sa", f"/mdb/c/medicines/{active_med['id']}", {"schedule": "H", "pack": "10 tabs"})
        assert r.status_code == 200, r.text
        cid = r.json().get("change_request_id")
        assert cid
        CREATED["changes"].append(cid)
        rec = get("sa", "/mdb/c/medicines", params={"q": f"TEST_Med{RUN}"}).json()["items"][0]
        assert rec["schedule"] == "OTC" and rec["pack"] == "10 tabs"
        assert post("sa", f"/mdb/changes/{cid}/decide", {"approve": True}).status_code == 403
        assert post("co", f"/mdb/changes/{cid}/decide", {"approve": True}).status_code == 403
        v_before = rec["version"]
        r = post("ad", f"/mdb/changes/{cid}/decide", {"approve": True})
        assert r.status_code == 200, r.text
        rec = get("sa", "/mdb/c/medicines", params={"q": f"TEST_Med{RUN}"}).json()["items"][0]
        assert rec["schedule"] == "H" and rec["version"] == v_before + 1
        # revert to OTC so later order tests do not need Rx
        cid2 = put("sa", f"/mdb/c/medicines/{active_med['id']}", {"schedule": "OTC"}).json()["change_request_id"]
        assert post("ad", f"/mdb/changes/{cid2}/decide", {"approve": True}).status_code == 200

    def test_existing_dolo_change_listed(self):
        ch = get("sa", "/mdb/changes").json()
        assert any(c["record_name"] == "Dolo 650" for c in ch)


# ---- Partner suggestions ----
class TestSuggest:
    def test_suggest_and_approve(self, generic_id):
        body = {"name": f"TEST_Sug{RUN}", "generic_ids": [generic_id], "manufacturer": "TEST", "form": "syrup", "strength": "5 ml"}
        r = post("ph", "/service-partners/me/mdb/c/medicines/suggest", body)
        assert r.status_code == 200, r.text
        m = r.json()
        CREATED["medicines"].append(m["id"])
        assert m["status"] == "pending" and m["submitted_by_partner"]
        assert post("ph", "/service-partners/me/mdb/c/medicines/suggest", body).status_code == 409
        assert post("ph", "/service-partners/me/mdb/c/specialities/suggest", {"name": "x"}).status_code == 403
        found = get("ph", "/service-partners/me/mdb/c/medicines", params={"q": f"TEST_Sug{RUN}"}).json()
        assert len(found) == 1
        assert post("sa", f"/mdb/c/medicines/{m['id']}/status", {"status": "active"}).status_code == 200
        al = get("ph", "/service-partners/me/mdb/alerts").json()
        assert any(a["ref_id"] == m["id"] and "approved" in a["text"] for a in al)

    def test_pending_not_stockable(self, generic_id):
        r = post("ph", "/service-partners/me/mdb/c/medicines/suggest", {"name": f"TEST_Pend{RUN}", "generic_ids": [generic_id], "manufacturer": "T", "form": "tablet", "strength": "1 mg"})
        mid = r.json()["id"]
        CREATED["medicines"].append(mid)
        exp = (TODAY + dt.timedelta(days=400)).isoformat()
        r = post("ph", "/service-partners/me/mdb/stock", {"medicine_id": mid, "batch": "TB0", "exp_date": exp, "qty": 5, "selling_rate": 1, "mrp": 2})
        assert r.status_code == 400


# ---- Pharmacy stock, sale-block, recall ----
class TestStock:
    def test_validations_and_listing(self, active_med):
        mid = active_med["id"]
        exp = (TODAY + dt.timedelta(days=400)).isoformat()
        base = {"medicine_id": mid, "batch": f"T{RUN}A", "exp_date": exp, "qty": 10, "selling_rate": 20, "mrp": 25, "mfg_date": (TODAY - dt.timedelta(days=30)).isoformat()}
        assert post("ph", "/service-partners/me/mdb/stock", {**base, "exp_date": (TODAY - dt.timedelta(days=1)).isoformat()}).status_code == 400
        assert post("ph", "/service-partners/me/mdb/stock", {**base, "mfg_date": (TODAY + dt.timedelta(days=500)).isoformat()}).status_code == 400
        assert post("ph", "/service-partners/me/mdb/stock", {**base, "selling_rate": 30}).status_code == 400
        r = post("ph", "/service-partners/me/mdb/stock", base)
        assert r.status_code == 200, r.text
        CREATED["stock"].append(r.json()["id"])
        assert r.json()["saleable"] is True
        assert post("ph", "/service-partners/me/mdb/stock", {**base, "batch": f"t{RUN}a"}).status_code == 409
        r2 = post("ph", "/service-partners/me/mdb/stock", {**base, "batch": f"T{RUN}B", "exp_date": (TODAY + dt.timedelta(days=100)).isoformat(), "qty": 3})
        CREATED["stock"].append(r2.json()["id"])
        assert post("eq", "/service-partners/me/mdb/stock", base).status_code == 403
        assert get("lab", "/service-partners/me/mdb/stock").status_code == 403

    def test_order_fefo_cancel(self, active_med):
        mid = active_med["id"]
        prods = get("ph", "/service-partners/me/products").json() if get("ph", "/service-partners/me/products").status_code == 200 else []
        items = prods if isinstance(prods, list) else prods.get("products", [])
        prod = next((p for p in items if p.get("mdb_medicine_id") == mid), None)
        assert prod, "listing not auto-created"
        CREATED["products"].append(prod["id"])
        assert prod["stock"] == 13
        pid = get("ph", "/service-partners/me/mdb/stock").json()[0]["partner_id"]
        r = post("cu", "/me/orders", {"partner_id": pid, "items": [{"product_id": prod["id"], "qty": 99}], "delivery_address": "TEST addr 1", "payment_method": "cod"})
        assert r.status_code == 409, r.text
        r = post("cu", "/me/orders", {"partner_id": pid, "items": [{"product_id": prod["id"], "qty": 4}], "delivery_address": "TEST addr 1", "payment_method": "cod"})
        assert r.status_code == 200, r.text
        oid = r.json().get("id") or r.json().get("order", {}).get("id")
        CREATED["orders"].append(oid)
        st = {b["batch"]: b["qty"] for b in get("ph", "/service-partners/me/mdb/stock", params={"q": f"T{RUN}"}).json()}
        assert st == {f"T{RUN}B": 0, f"T{RUN}A": 9}, st  # FEFO: earlier expiry first
        r = post("cu", f"/me/orders/{oid}/cancel", {})
        assert r.status_code == 200, r.text
        st = {b["batch"]: b["qty"] for b in get("ph", "/service-partners/me/mdb/stock", params={"q": f"T{RUN}"}).json()}
        assert st == {f"T{RUN}B": 3, f"T{RUN}A": 10}, st

    def test_dispense_quarantine(self):
        sid = CREATED["stock"][1]
        assert post("ph", f"/service-partners/me/mdb/stock/{sid}/dispense", {"qty": 1}).json()["qty"] == 2
        assert post("ph", f"/service-partners/me/mdb/stock/{sid}/quarantine", {"action": "quarantine"}).status_code == 400
        assert post("ph", f"/service-partners/me/mdb/stock/{sid}/quarantine", {"action": "quarantine", "reason": "TEST damaged"}).status_code == 200
        assert post("ph", f"/service-partners/me/mdb/stock/{sid}/dispense", {"qty": 1}).status_code == 409
        assert post("ph", f"/service-partners/me/mdb/stock/{sid}/quarantine", {"action": "release"}).json()["status"] == "active"

    def test_report_csv(self):
        r = get("ph", "/service-partners/me/mdb/stock/report")
        assert r.status_code == 200 and "summary" in r.json()
        c = get("ph", "/service-partners/me/mdb/stock/report", params={"fmt": "csv"})
        assert c.status_code == 200 and "text/csv" in c.headers["content-type"] and "Batch" in c.text

    def test_recall_batch_blocks(self, active_med):
        mid = active_med["id"]
        r = post("sa", "/mdb/recalls", {"medicine_id": mid, "reason": "TEST recall", "batches": [f"t{RUN}b"]})
        assert r.status_code == 200 and r.json()["batches_blocked"] == 1
        sid = CREATED["stock"][1]
        assert post("ph", f"/service-partners/me/mdb/stock/{sid}/dispense", {"qty": 1}).status_code == 409
        assert post("ph", f"/service-partners/me/mdb/stock/{sid}/quarantine", {"action": "release"}).status_code == 409
        al = get("ph", "/service-partners/me/mdb/alerts").json()
        assert any(a["kind"] == "recall" and a["ref_id"] == mid for a in al)
        assert post("co", "/mdb/recalls", {"medicine_id": mid, "reason": "TEST"}).status_code == 403

    def test_full_recall_zero_listing(self, active_med):
        mid = active_med["id"]
        assert post("sa", "/mdb/recalls", {"medicine_id": mid, "reason": "TEST full recall"}).status_code == 200
        items = get("ph", "/service-partners/me/products").json()
        items = items if isinstance(items, list) else items.get("products", [])
        prod = next(p for p in items if p.get("mdb_medicine_id") == mid)
        assert prod["stock"] == 0
        st = get("ph", "/service-partners/me/mdb/stock", params={"q": f"T{RUN}"}).json()
        assert all(b["status"] == "recalled" for b in st)


# ---- Equipment ----
class TestEquipment:
    def test_model_and_units(self):
        cats = get("sa", "/mdb/c/equipment_categories", params={"q": "Wheelchair", "size": 5}).json()["items"]
        assert cats
        r = post("sa", "/mdb/c/equipment", {"name": f"TEST_Chair{RUN}", "category_id": cats[0]["id"], "calibration_required": True, "risk_class": "A"})
        assert r.status_code == 200, r.text
        m = r.json()
        CREATED["equipment"].append(m["id"])
        u = {"model_id": m["id"], "serial_no": f"tsn{RUN}", "mode": "rent", "rent_day": 100, "calibration_due": (TODAY + dt.timedelta(days=90)).isoformat()}
        assert post("eq", "/service-partners/me/mdb/equipment", u).status_code == 400  # not active yet
        post("sa", f"/mdb/c/equipment/{m['id']}/status", {"status": "active"})
        assert post("eq", "/service-partners/me/mdb/equipment", {**u, "rent_day": None}).status_code == 400
        assert post("eq", "/service-partners/me/mdb/equipment", {**u, "calibration_due": None}).status_code == 400
        assert post("eq", "/service-partners/me/mdb/equipment", {**u, "mode": "both"}).status_code == 400
        r = post("eq", "/service-partners/me/mdb/equipment", u)
        assert r.status_code == 200, r.text
        CREATED["units"].append(r.json()["id"])
        assert r.json()["serial_no"] == f"TSN{RUN}"
        assert post("eq", "/service-partners/me/mdb/equipment", u).status_code == 409
        r = put("eq", f"/service-partners/me/mdb/equipment/{r.json()['id']}", {"availability": "rented"})
        assert r.status_code == 200 and r.json()["availability"] == "rented"
        assert put("eq", f"/service-partners/me/mdb/equipment/{CREATED['units'][0]}", {"availability": "lost"}).status_code == 400
        assert get("ph", "/service-partners/me/mdb/equipment").status_code == 403


# ---- Compliance ----
PNG = bytes.fromhex("89504E470D0A1A0A0000000D49484452000000010000000108060000001F15C4890000000D49444154789C6360000002000154A24F5D0000000049454E44AE426082")


class TestCompliance:
    def test_registry_validation(self):
        r = get("lab", "/service-partners/me/mdb/registry")
        assert r.status_code == 200 and "checklist" in r.json()
        assert put("lab", "/service-partners/me/mdb/registry", {"pan": "BAD"}).status_code == 400
        assert put("lab", "/service-partners/me/mdb/registry", {"gstin": "12"}).status_code == 400
        assert put("lab", "/service-partners/me/mdb/registry", {"bank": {"ifsc": "XX"}}).status_code == 400
        assert put("lab", "/service-partners/me/mdb/registry", {"district_id": "nope"}).status_code == 400

    def test_upload_and_review(self):
        reg = get("lab", "/service-partners/me/mdb/registry").json()
        dts = reg["doc_types"]
        assert dts
        t = next((d for d in dts if d.get("has_expiry")), dts[0])
        past = (TODAY - dt.timedelta(days=5)).isoformat()
        fut = (TODAY + dt.timedelta(days=700)).isoformat()
        f = {"file": ("t.png", PNG, "image/png")}
        r = requests.post(f"{API}/service-partners/me/mdb/documents", headers=H("lab"), data={"doc_type_id": t["id"], "expiry_date": past}, files=f, timeout=60)
        assert r.status_code == 400
        r = requests.post(f"{API}/service-partners/me/mdb/documents", headers=H("lab"), data={"doc_type_id": t["id"], "expiry_date": fut, "licence_no": "TEST-1"}, files={"file": ("t.png", PNG, "image/png")}, timeout=60)
        assert r.status_code == 200, r.text
        d = r.json()
        CREATED["docs"].append(d["id"])
        assert "path" not in d and d["status"] == "under_review"
        assert requests.post(f"{API}/service-partners/me/mdb/documents", headers=H("lab"), data={"doc_type_id": t["id"], "expiry_date": fut}, files={"file": ("t.exe", b"MZ", "application/x-msdownload")}, timeout=60).status_code == 400
        own = get("lab", f"/service-partners/me/mdb/documents/{d['id']}/file")
        assert own.status_code == 200 and own.content == PNG
        assert get("eq", f"/service-partners/me/mdb/documents/{d['id']}/file").status_code == 404
        co = get("co", f"/mdb/docs/{d['id']}/file")
        assert co.status_code == 200 and co.content == PNG
        if t.get("sensitive"):
            assert get("ad", f"/mdb/docs/{d['id']}/file").status_code == 403
        assert post("co", f"/mdb/docs/{d['id']}/decide", {"status": "verified"}).status_code == 400
        assert post("co", f"/mdb/docs/{d['id']}/decide", {"status": "rejected"}).status_code == 400
        assert post("ad", f"/mdb/docs/{d['id']}/decide", {"status": "verified", "source_checked": "x"}).status_code == 403
        assert post("co", f"/mdb/docs/{d['id']}/decide", {"status": "rejected", "reason": "TEST blurry"}).status_code == 200

    def test_sensitive_masking_and_decide(self):
        sh = get("co", "/mdb/stakeholders").json()
        withpan = next((s for s in sh if s.get("pan")), None)
        if withpan:
            a = get("ad", f"/mdb/stakeholders/{withpan['id']}").json()["stakeholder"]
            assert a["pan"].startswith("•") and a.get("sensitive_masked")
            c = get("co", f"/mdb/stakeholders/{withpan['id']}").json()["stakeholder"]
            assert not c["pan"].startswith("•")
        lab = next(s for s in sh if s.get("partner_id") and s.get("legal_name", "").startswith("Trivandrum Diagnostics"))
        r = post("co", f"/mdb/stakeholders/{lab['id']}/decide", {"decision": "verified"})
        assert r.status_code == 400
        assert post("co", f"/mdb/stakeholders/{lab['id']}/decide", {"decision": "more_info"}).status_code == 400
        assert post("ad", f"/mdb/stakeholders/{lab['id']}/decide", {"decision": "more_info", "note": "x"}).status_code == 403
        assert get("co", "/mdb/compliance/queue").status_code == 200

    def test_submit_blocked(self):
        r = post("lab", "/service-partners/me/mdb/submit")
        assert r.status_code == 400 and "Complete these first" in r.json()["detail"]

    def test_partners_linked(self):
        assert len(get("sa", "/mdb/stakeholders").json()) >= 55


# ---- CSV import ----
class TestImport:
    def test_templates(self):
        t = get("sa", "/mdb/import/templates/specialities.csv")
        assert t.status_code == 200 and t.text.splitlines()[0].startswith("code,name")
        z = get("sa", "/mdb/import/template-pack.zip")
        assert z.status_code == 200 and z.content[:2] == b"PK"
        assert get("co", "/mdb/import/templates/specialities.csv").status_code == 403

    def _up(self, cat, text, mode="insert", tok="sa"):
        return requests.post(f"{API}/mdb/import/{cat}", params={"mode": mode}, headers=H(tok), files={"file": (f"TEST_{cat}.csv", text.encode(), "text/csv")}, timeout=60)

    def test_header_mismatch_phase2(self):
        assert self._up("specialities", "foo,bar\n1,2\n").status_code == 400
        tmpl = get("sa", "/mdb/import/templates/hospitals.csv").text
        assert self._up("hospitals", tmpl).status_code == 400

    def test_preview_and_approve(self):
        hdr = get("sa", "/mdb/import/templates/qualifications.csv").text.splitlines()[0]
        cols = hdr.split(",")

        def row(**kw):
            return ",".join(kw.get(c, "") for c in cols)
        ex = get("sa", "/mdb/c/qualifications", params={"size": 1}).json()["items"][0]
        lines = [hdr, row(code=f"TQ{RUN}", name=f"TEST_Qual{RUN}", level="diploma"), row(code=f"TQ{RUN}", name=f"TEST_Qual{RUN}", level="diploma"),
                 row(code="MOCK-Z", name="MOCK Q"), row(code=ex["code"], name=ex["name"]), row(code=f"TQ2{RUN}", name="TEST bad", level="nope")]
        r = self._up("qualifications", "\n".join(lines) + "\n")
        assert r.status_code == 200, r.text
        iid = r.json()["id"]
        CREATED["imports"].append(iid)
        s = r.json()["summary"]
        assert s["rows"] == 5 and s["accepted"] == 1 and s["rejected"] == 4, s
        assert post("ad", f"/mdb/import/{iid}/approve").status_code == 403
        assert post("co", f"/mdb/import/{iid}/approve").status_code == 403
        r = post("sa", f"/mdb/import/{iid}/approve")
        assert r.status_code == 200 and r.json()["summary"]["saved"] == 1
        assert post("sa", f"/mdb/import/{iid}/approve").status_code == 409
        q = get("sa", "/mdb/c/qualifications", params={"q": f"TQ{RUN}"}).json()["items"]
        assert len(q) == 1 and q[0]["status"] == "active" and q[0]["source"] == "import"
        rep = get("sa", f"/mdb/import/{iid}/report.csv")
        assert rep.status_code == 200
        assert any(i["id"] == iid for i in get("sa", "/mdb/imports").json())

    def test_medicine_import_pending_and_discard(self, generic_id):
        g = get("sa", "/mdb/c/generics", params={"size": 1}).json()["items"][0]
        hdr = get("sa", "/mdb/import/templates/medicines.csv").text.splitlines()[0]
        cols = hdr.split(",")
        vals = {"name": f"TEST_ImpMed{RUN}", "generic_ids": g["code"], "manufacturer": "TEST", "form": "tablet", "strength": "9 mg"}
        r = self._up("medicines", hdr + "\n" + ",".join(vals.get(c, "") for c in cols) + "\n")
        assert r.status_code == 200, r.text
        iid = r.json()["id"]
        CREATED["imports"].append(iid)
        assert r.json()["summary"]["accepted"] == 1
        r2 = self._up("medicines", hdr + "\n" + ",".join(vals.get(c, "") for c in cols) + "\n")
        iid2 = r2.json()["id"]
        CREATED["imports"].append(iid2)
        assert post("sa", f"/mdb/import/{iid2}/discard").status_code == 200
        assert post("sa", f"/mdb/import/{iid}/approve").json()["summary"]["saved"] == 1
        m = get("sa", "/mdb/c/medicines", params={"q": f"TEST_ImpMed{RUN}"}).json()["items"]
        assert m and m[0]["status"] == "pending"
        CREATED["medicines"].append(m[0]["id"])


# ---- Privileged role assignment ----
class TestRoles:
    def test_admin_cannot_assign_co(self):
        r = post("ad", "/office-staff", {"name": "TEST CO", "email": f"test_co_{RUN.lower()}@example.com", "role": "compliance_officer", "password": "Passw0rd!x", "phone": "9000000099"})
        assert r.status_code in (403, 404, 422), r.text
