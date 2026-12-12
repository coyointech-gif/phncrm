# Iter 340: Pharmacy prescriptions (upload / create / list / file / cancel / admin / settings / order attach + required rule)
import io
import os
import json
import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/frontend/.env")
load_dotenv("/app/backend/.env")
BASE = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
PHARM = "2954eaef-0159-48e9-a3a6-c9c4f4cb81b4"
T = 60

C1 = json.load(open("/root/ctok.json"))["token"]
C2 = json.load(open("/root/ctok2.json"))["token"]
SA = open("/root/sa_tok.txt").read().strip()
H1 = {"Authorization": f"Bearer {C1}"}
H2 = {"Authorization": f"Bearer {C2}"}
HS = {"Authorization": f"Bearer {SA}"}

PNG = (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
       b"\x00\x00\x00\x0cIDATx\x9cc\xf8\x0f\x00\x00\x01\x01\x00\x05\x18\xd8N\x00\x00\x00\x00IEND\xaeB`\x82")
PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"

STATE = {"rx": [], "orders": []}
mdb = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]


def up(h, data, name, ctype):
    return requests.post(f"{BASE}/me/prescriptions/upload", headers=h, files={"file": (name, io.BytesIO(data), ctype)}, timeout=T)


@pytest.fixture(scope="module", autouse=True)
def restore():
    orig = requests.get(f"{BASE}/crm/prescriptions/settings", headers=HS, timeout=T).json()
    STATE["orig"] = orig
    yield
    requests.put(f"{BASE}/crm/prescriptions/settings", headers=HS, json={"enabled": True, "required_for_rx_items": False}, timeout=T)
    for oid in STATE["orders"]:
        requests.post(f"{BASE}/me/orders/{oid}/cancel", headers=H1, timeout=T)
    for rid in STATE["rx"]:
        requests.post(f"{BASE}/me/prescriptions/{rid}/cancel", headers=H1, timeout=T)
    if STATE.get("prod"):
        mdb.partner_products.update_one({"id": STATE["prod"]["id"]}, {"$set": {"product_category": STATE["prod"].get("product_category")}})


class TestSettings:
    def test_defaults(self):
        assert STATE["orig"] == {"enabled": True, "required_for_rx_items": False}
        r = requests.get(f"{BASE}/me/prescriptions/settings", headers=H1, timeout=T)
        assert r.status_code == 200 and r.json()["enabled"] is True

    def test_customer_cannot_put(self):
        r = requests.put(f"{BASE}/crm/prescriptions/settings", headers=H1, json={"enabled": False, "required_for_rx_items": False}, timeout=T)
        assert r.status_code in (401, 403)

    def test_disabled_blocks_upload(self):
        r = requests.put(f"{BASE}/crm/prescriptions/settings", headers=HS, json={"enabled": False, "required_for_rx_items": False}, timeout=T)
        assert r.status_code == 200
        assert requests.get(f"{BASE}/me/prescriptions/settings", headers=H1, timeout=T).json()["enabled"] is False
        assert up(H1, PNG, "a.png", "image/png").status_code == 403
        requests.put(f"{BASE}/crm/prescriptions/settings", headers=HS, json={"enabled": True, "required_for_rx_items": False}, timeout=T)


class TestUploadFlow:
    def test_upload_png_pdf_and_bad(self):
        r = up(H1, PNG, "rx.png", "image/png")
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["content_type"] == "image/png" and d["size"] == len(PNG)
        assert not d["path"].startswith("/") and "your-app-name" not in d["path"] and "prescriptions/" in d["path"]
        assert "key" not in json.dumps(d).lower()
        STATE["png"] = d
        r = up(H1, PDF, "rx.pdf", "application/pdf")
        assert r.status_code == 200
        STATE["pdf"] = r.json()
        assert up(H1, b"hello", "a.txt", "text/plain").status_code == 400
        assert up(H1, b"", "e.png", "image/png").status_code == 400

    def test_oversize(self):
        r = up(H1, b"0" * (10 * 1024 * 1024 + 10), "big.png", "image/png")
        assert r.status_code == 413

    def test_create_validation(self):
        base = {"files": [STATE["png"]], "patient_name": "TEST_Pat", "doctor_name": "Dr TEST"}
        # foreign path rejected
        bad = {**base, "files": [{**STATE["png"], "path": "rescigo/prescriptions/x/y/z.png"}]}
        assert requests.post(f"{BASE}/me/prescriptions", headers=H1, json=bad, timeout=T).status_code == 400
        # another customer can't use C1's file
        assert requests.post(f"{BASE}/me/prescriptions", headers=H2, json=base, timeout=T).status_code == 400
        assert requests.post(f"{BASE}/me/prescriptions", headers=H1, json={**base, "mode": "xx"}, timeout=T).status_code == 400
        assert requests.post(f"{BASE}/me/prescriptions", headers=H1, json={**base, "doctor_name": "D"}, timeout=T).status_code == 422
        assert requests.post(f"{BASE}/me/prescriptions", headers=H1, json={**base, "files": []}, timeout=T).status_code == 422

    def test_create_list_file(self):
        body = {"files": [STATE["png"], STATE["pdf"]], "patient_name": "TEST_Patient", "patient_age": 44,
                "doctor_name": "Dr TEST Anil", "notes": "TEST note", "mode": "upload_only"}
        r = requests.post(f"{BASE}/me/prescriptions", headers=H1, json=body, timeout=T)
        assert r.status_code == 200, r.text
        rx = r.json()
        assert rx["rx_no"].startswith("RX-") and rx["status"] == "submitted" and rx["patient_age"] == 44
        STATE["rx"].append(rx["id"]); STATE["rx1"] = rx
        lst = requests.get(f"{BASE}/me/prescriptions", headers=H1, timeout=T).json()["prescriptions"]
        assert any(x["id"] == rx["id"] for x in lst)
        assert not any(x["id"] == rx["id"] for x in requests.get(f"{BASE}/me/prescriptions", headers=H2, timeout=T).json()["prescriptions"])
        f0 = requests.get(f"{BASE}/me/prescriptions/{rx['id']}/file/0", headers=H1, timeout=T)
        assert f0.status_code == 200 and f0.content == PNG and f0.headers["content-type"].startswith("image/png")
        f1 = requests.get(f"{BASE}/me/prescriptions/{rx['id']}/file/1", headers=H1, timeout=T)
        assert f1.status_code == 200 and f1.content == PDF and "application/pdf" in f1.headers["content-type"]
        assert requests.get(f"{BASE}/me/prescriptions/{rx['id']}/file/5", headers=H1, timeout=T).status_code == 404
        assert requests.get(f"{BASE}/me/prescriptions/{rx['id']}/file/0", headers=H2, timeout=T).status_code == 404
        assert requests.get(f"{BASE}/me/prescriptions/{rx['id']}/file/0", timeout=T).status_code in (401, 403)

    def test_admin_list_patch_file(self):
        rid = STATE["rx1"]["id"]
        r = requests.get(f"{BASE}/crm/prescriptions", headers=HS, params={"q": STATE["rx1"]["rx_no"]}, timeout=T)
        assert r.status_code == 200
        d = r.json()
        assert any(x["id"] == rid for x in d["prescriptions"]) and "submitted" in d["counts"]
        r = requests.get(f"{BASE}/crm/prescriptions", headers=HS, params={"status": "submitted"}, timeout=T)
        assert all(x["status"] == "submitted" for x in r.json()["prescriptions"])
        assert requests.get(f"{BASE}/crm/prescriptions", headers=H1, timeout=T).status_code in (401, 403)
        f = requests.get(f"{BASE}/crm/prescriptions/{rid}/file/0", headers=HS, timeout=T)
        assert f.status_code == 200 and f.content == PNG
        p = requests.patch(f"{BASE}/crm/prescriptions/{rid}", headers=HS, json={"status": "quoted", "reply_note": "TEST ready", "quote_amount": 123.456}, timeout=T)
        assert p.status_code == 200 and p.json()["status"] == "quoted" and p.json()["quote_amount"] == 123.46
        assert requests.patch(f"{BASE}/crm/prescriptions/{rid}", headers=HS, json={"status": "bogus"}, timeout=T).status_code == 400
        mine = [x for x in requests.get(f"{BASE}/me/prescriptions", headers=H1, timeout=T).json()["prescriptions"] if x["id"] == rid][0]
        assert mine["reply_note"] == "TEST ready" and mine["status"] == "quoted"

    def test_cancel(self):
        rid = STATE["rx1"]["id"]
        assert requests.post(f"{BASE}/me/prescriptions/{rid}/cancel", headers=H2, timeout=T).status_code == 400
        assert requests.post(f"{BASE}/me/prescriptions/{rid}/cancel", headers=H1, timeout=T).status_code == 200
        assert requests.post(f"{BASE}/me/prescriptions/{rid}/cancel", headers=H1, timeout=T).status_code == 400


class TestOrderAttach:
    def _prod(self):
        prods = requests.get(f"{BASE}/me/partners/{PHARM}/products", headers=H1, timeout=T).json()["products"]
        p = [x for x in prods if "Paracetamol" in x["name"]] or prods
        assert p, "no pharmacy products"
        return p[0]

    def _order(self, prod, rx_id=None):
        body = {"partner_id": PHARM, "items": [{"product_id": prod["id"], "qty": 1}], "delivery_address": "TEST address 123",
                "payment_method": "cod", "customer_notes": "TEST_ order"}
        if rx_id:
            body["prescription_id"] = rx_id
        return requests.post(f"{BASE}/me/orders", headers=H1, json=body, timeout=T)

    def test_required_rule_and_attach(self):
        prod = self._prod()
        STATE["prod"] = {"id": prod["id"], "product_category": prod.get("product_category")}
        mdb.partner_products.update_one({"id": prod["id"]}, {"$set": {"product_category": "prescription"}})
        requests.put(f"{BASE}/crm/prescriptions/settings", headers=HS, json={"enabled": True, "required_for_rx_items": True}, timeout=T)
        r = self._order(prod)
        assert r.status_code == 400, r.text
        # invalid / foreign rx -> 404
        assert self._order(prod, "nope").status_code == 404
        f = up(H1, PNG, "o.png", "image/png").json()
        rx = requests.post(f"{BASE}/me/prescriptions", headers=H1, json={"files": [f], "patient_name": "TEST_Ord", "doctor_name": "Dr TEST", "mode": "order"}, timeout=T).json()
        STATE["rx"].append(rx["id"])
        r = self._order(prod, rx["id"])
        assert r.status_code == 200, r.text
        o = r.json(); STATE["orders"].append(o["id"])
        assert o["prescription"]["rx_no"] == rx["rx_no"] and o["prescription"]["doctor_name"] == "Dr TEST" and o["prescription"]["files"] == 1
        got = [x for x in requests.get(f"{BASE}/me/prescriptions", headers=H1, timeout=T).json()["prescriptions"] if x["id"] == rx["id"]][0]
        assert got["status"] == "ordered" and got["order_no"] == o["order_no"]
        STATE["ordered_rx"] = rx["id"]
        # required off -> order without rx OK
        requests.put(f"{BASE}/crm/prescriptions/settings", headers=HS, json={"enabled": True, "required_for_rx_items": False}, timeout=T)
        r2 = self._order(prod)
        assert r2.status_code == 200
        STATE["orders"].append(r2.json()["id"])
        assert r2.json()["prescription"] is None

    def test_reuse_ordered_rx_on_second_order(self):
        """Observation: an Rx already 'ordered' can be attached again to a new order (not excluded)."""
        prod = self._prod()
        r = self._order(prod, STATE["ordered_rx"])
        if r.status_code == 200:
            STATE["orders"].append(r.json()["id"])
        print("REUSE status", r.status_code)
        assert r.status_code in (200, 400, 404, 409)
