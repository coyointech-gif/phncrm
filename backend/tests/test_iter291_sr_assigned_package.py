# Iter 291 — SR form: customer's assigned package (autofill + package_change_reason rule)
import os
from datetime import datetime, timedelta, timezone

import jwt
import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")
BASE_URL = open("/app/frontend/.env").read().split("REACT_APP_BACKEND_URL=")[1].split()[0].rstrip("/")
API = f"{BASE_URL}/api"
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
TID = "tenant_rescigo_default"
su = db.users.find_one({"email": "hello.reactdm@gmail.com"}, {"_id": 0, "password_hash": 0})
TOK = jwt.encode({"sub": su["id"], "email": su["email"], "role": su["role"], "tenant_id": su["tenant_id"],
                  "type": "access", "exp": datetime.now(timezone.utc) + timedelta(hours=2)},
                 os.environ["JWT_SECRET"], algorithm="HS256")
H = {"Authorization": f"Bearer {TOK}"}

CUST_WITH = "e95bd51e-f8a2-4f30-88a6-951e731bd838"     # Vignesh Petta -> RED STAR
PKG_ASSIGNED = "30072fe4-af87-4e6b-bd92-802d347bfdeb"  # RED STAR
PKG_OTHER = "8cd167ba-21e7-4c52-aa5f-a5a4657db2d8"     # RED 500
CUST_NONE = "c1feac92-c641-4368-9015-441029f25e9e"     # Pranav Padman (no package)
CUST_DANGLING = "95297490-3122-4a80-add6-83371ac44bb1"  # Raju TV: package_id points to missing package
FUT = "2026-04-1"
CREATED = []


@pytest.fixture(scope="module", autouse=True)
def cleanup():
    yield
    if CREATED:
        db.service_requests.delete_many({"id": {"$in": CREATED}, "tenant_id": TID})


def body(cid, pkg, day, **kw):
    b = {"customer_id": cid, "service_category": "bulk_pickup", "service_category_type": "home_service",
         "waste_category": "D-BMW", "package_id": pkg, "priority": "NORMAL", "preferred_date": f"{FUT}{day}",
         "override_date": True, "description": "TEST_iter291 assigned pkg"}
    b.update(kw)
    return b


def post(b):
    r = requests.post(f"{API}/service-requests", json=b, headers=H, timeout=30)
    if r.status_code == 200:
        CREATED.append(r.json()["id"])
    return r


def test_autofill_assigned_package():
    r = requests.get(f"{API}/service-requests-autofill/{CUST_WITH}", headers=H, timeout=30)
    assert r.status_code == 200
    ap = r.json()["assigned_package"]
    assert ap == {"id": PKG_ASSIGNED, "name": "RED STAR", "price": 380.0, "status": "active",
                  "service_category_type": "home_service", "waste_category": "D-BMW"}


def test_autofill_no_package():
    r = requests.get(f"{API}/service-requests-autofill/{CUST_NONE}", headers=H, timeout=30)
    assert r.status_code == 200
    assert r.json()["assigned_package"] is None


def test_create_with_assigned_package_ok():
    r = post(body(CUST_WITH, PKG_ASSIGNED, "1"))
    assert r.status_code == 200, r.text
    d = db.service_requests.find_one({"id": r.json()["id"]}, {"_id": 0})
    assert d["package_changed"] is False and d["package_change_reason"] is None
    assert d["assigned_package_id"] == PKG_ASSIGNED


def test_create_different_pkg_without_reason_400():
    before = db.service_requests.count_documents({"tenant_id": TID, "customer_id": CUST_WITH})
    r = post(body(CUST_WITH, PKG_OTHER, "2"))
    assert r.status_code == 400
    assert "reason" in r.json()["detail"].lower()
    assert db.service_requests.count_documents({"tenant_id": TID, "customer_id": CUST_WITH}) == before


def test_create_different_pkg_short_reason_400():
    r = post(body(CUST_WITH, PKG_OTHER, "2", package_change_reason="  a "))
    assert r.status_code == 400


def test_create_different_pkg_with_reason_ok():
    r = post(body(CUST_WITH, PKG_OTHER, "3", package_change_reason="TEST_ customer asked upgrade"))
    assert r.status_code == 200, r.text
    rid = r.json()["id"]
    g = requests.get(f"{API}/service-requests/{rid}", headers=H, timeout=30).json()
    assert g["package_changed"] is True
    assert g["package_change_reason"] == "TEST_ customer asked upgrade"
    assert g["assigned_package_id"] == PKG_ASSIGNED
    assert g["package_id"] == PKG_OTHER


def test_customer_without_pkg_no_reason_needed():
    r = post(body(CUST_NONE, PKG_OTHER, "4"))
    assert r.status_code == 200, r.text
    d = db.service_requests.find_one({"id": r.json()["id"]}, {"_id": 0})
    assert d["package_changed"] is False and d["assigned_package_id"] is None


def test_service_due_source_unaffected():
    r = post(body(CUST_WITH, PKG_OTHER, "5", source="service_due"))
    assert r.status_code == 200, r.text


def test_dangling_package_id_consistency():
    """Customer.package_id points to a package that no longer exists: autofill says
    no assigned package (UI won't ask a reason) but create still demands one."""
    a = requests.get(f"{API}/service-requests-autofill/{CUST_DANGLING}", headers=H, timeout=30)
    assert a.status_code == 200
    assert a.json()["assigned_package"] is None
    r = post(body(CUST_DANGLING, PKG_OTHER, "6"))
    assert r.status_code == 200, f"UI cannot satisfy this: {r.status_code} {r.text}"
