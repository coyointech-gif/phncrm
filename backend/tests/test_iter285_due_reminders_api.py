"""Iter 285 · Due reminders API + customer popups + service-date filter (public URL). Requires: python /app/test_reports/iter285_seed.py"""
import json
import os
from urllib.parse import unquote

import pytest
import requests

BASE = os.environ.get("REACT_APP_BACKEND_URL") or open("/app/frontend/.env").read().split("REACT_APP_BACKEND_URL=")[1].split()[0]
API = BASE.rstrip("/") + "/api"
TK = json.load(open("/tmp/toks285.json"))
H = lambda k: {"Authorization": "Bearer " + TK[k]}  # noqa: E731
URL = f"{API}/finance/invoices/due-reminders"


# --- Access control / validation
def test_no_auth_401():
    assert requests.post(URL, json={"invoice_ids": ["x"], "channels": ["popup"]}, timeout=30).status_code == 401


@pytest.mark.parametrize("role,ok", [("office_staff", True), ("hr", False)])
def test_roles(role, ok):
    r = requests.post(URL, headers=H(role), json={"invoice_ids": ["does-not-exist"], "channels": ["whatsapp"]}, timeout=30)
    assert (r.status_code == 200) if ok else (r.status_code in (401, 403)), r.text


@pytest.mark.parametrize("body", [{"invoice_ids": [], "channels": ["popup"]}, {"invoice_ids": ["a"], "channels": ["sms"]},
                                  {"invoice_ids": ["a"], "channels": []}, {"invoice_ids": ["a"], "channels": ["popup"], "note": "x" * 301}])
def test_validation_422(body):
    assert requests.post(URL, headers=H("super"), json=body, timeout=30).status_code == 422


def test_unknown_ids_return_empty():
    d = requests.post(URL, headers=H("super"), json={"invoice_ids": ["nope-1"], "channels": ["whatsapp"]}, timeout=30).json()
    assert d["customers"] == 0 and d["invoices"] == 0 and d["results"] == []


# --- WhatsApp + popup grouping (no email to avoid noise)
def test_whatsapp_popup_grouping():
    r = requests.post(URL, headers=H("super"), timeout=60, json={
        "invoice_ids": ["TEST_dr285_i1", "TEST_dr285_i2", "TEST_dr285_i3", "TEST_dr285_i4", "TEST_dr285_i5"],
        "channels": ["whatsapp", "popup"], "note": "TEST note"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["customers"] == 3 and d["invoices"] == 4
    assert d["skipped"] == [{"invoice_no": "TDR285-4", "reason": "paid"}]
    a = next(x for x in d["results"] if x["customer_id"] == "TEST_dr285_c1")
    assert a["due"] == 500 and sorted(a["invoices"]) == ["TDR285-1", "TDR285-2"]
    assert a["whatsapp_url"].startswith("https://wa.me/919000022221?text=")
    txt = unquote(a["whatsapp_url"])
    assert "TDR285-1" in txt and "TDR285-2" in txt and "TEST note" in txt and "/ebill" in txt.lower() or "http" in txt
    assert a["channels"] == {"whatsapp": "ready", "popup": "queued"}
    w = next(x for x in d["results"] if x["customer_id"] is None)
    assert w["customer_name"] == "TEST_DR Walkin" and w["channels"]["popup"] == "no customer account"
    assert d["summary"] == {"whatsapp": 2, "popup": 2}


# --- Customer popups
def test_popups_and_dismiss():
    p = requests.get(f"{API}/me/popups", headers=H("c1"), timeout=30).json()["popups"]
    assert len(p) == 1 and p[0]["amount"] == 500 and len(p[0]["invoices"]) == 2
    assert "created_by" not in p[0] and "_id" not in p[0]
    # other customer cannot dismiss
    assert requests.post(f"{API}/me/popups/{p[0]['id']}/dismiss", headers=H("c2"), json={}, timeout=30).status_code == 404
    assert requests.post(f"{API}/me/popups/{p[0]['id']}/dismiss", headers=H("c1"), json={"action": "later"}, timeout=30).status_code == 200
    assert requests.get(f"{API}/me/popups", headers=H("c1"), timeout=30).json()["popups"] == []
    assert requests.get(f"{API}/me/popups", timeout=30).status_code == 401
    assert requests.post(f"{API}/me/popups/{p[0]['id']}/dismiss", headers=H("c1"), json={"action": "bogus"}, timeout=30).status_code == 422


def test_admin_token_cannot_read_me_popups():
    assert requests.get(f"{API}/me/popups", headers=H("super"), timeout=30).status_code in (401, 403)


# --- Service-date filter
def _nos(q):
    r = requests.get(f"{API}/finance/invoices?{q}&search=TDR285", headers=H("super"), timeout=30)
    assert r.status_code == 200, r.text
    return {i["invoice_no"] for i in r.json()}


def test_service_filter_list():
    assert _nos("service_from=2019-03-10&service_to=2019-03-10") == {"TDR285-1"}
    assert _nos("service_from=2019-03-11&service_to=2019-03-11") == {"TDR285-2"}  # service_completed_at fallback
    assert _nos("service_from=2019-03-12") == {"TDR285-3", "TDR285-4", "TDR285-5"}
    assert _nos("service_to=2019-03-11") == {"TDR285-1", "TDR285-2"}
    assert _nos("service_from=2019-03-10&service_to=2019-03-13&date_from=2019-03-17&date_to=2019-03-17") == {"TDR285-3"}
    assert _nos("service_from=2019-03-10&service_to=2019-03-13&payment_status=paid") == {"TDR285-4"}


def test_service_filter_summary_and_csv():
    s = requests.get(f"{API}/finance/invoices/summary?service_from=2019-03-10&service_to=2019-03-11&search=TDR285", headers=H("super"), timeout=30)
    assert s.status_code == 200 and s.json()["total"] == 2, s.text
    c = requests.get(f"{API}/finance/invoices/export.csv?service_from=2019-03-12&service_to=2019-03-12&search=TDR285", headers=H("super"), timeout=30)
    assert c.status_code == 200 and c.text.count("TDR285-") == 2 and "TDR285-1" not in c.text
