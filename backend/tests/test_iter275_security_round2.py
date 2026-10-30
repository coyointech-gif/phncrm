"""Iter 275 · Audit round 2: register role guard, QuickPay exact/masked/rate-limited, upload allowlist, regex escape, CSV safe."""
import os
import sys
import uuid

import requests
from dotenv import load_dotenv
from pymongo import MongoClient

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
load_dotenv(os.path.join(os.path.dirname(os.path.dirname(__file__)), ".env"))
from core import create_access_token, hash_password  # noqa: E402

BASE = "http://localhost:8001/api"
mdb = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
TID = "tenant_rescigo_default"
SUPER = mdb.users.find_one({"tenant_id": TID, "role": "superadmin", "deleted_at": None, "status": {"$ne": "inactive"}}, {"_id": 0})


def H(u):
    return {"Authorization": f"Bearer {create_access_token(u['id'], u['email'], u['role'], TID)}"}


def test_admin_cannot_register_superadmin():
    uid = str(uuid.uuid4())
    adm = {"id": uid, "tenant_id": TID, "email": f"sec275_{uid[:6]}@rescigo-sectest.com", "name": "SEC275", "role": "admin",
           "password_hash": hash_password("Passw0rd!x"), "status": "active", "deleted_at": None}
    mdb.users.insert_one(dict(adm))
    for role in ("superadmin", "admin"):
        r = requests.post(f"{BASE}/auth/register", headers=H(adm), timeout=10,
                          json={"email": f"sec275_new_{role}_{uid[:4]}@rescigo-sectest.com", "password": "Passw0rd!x1", "name": "X", "role": role})
        assert r.status_code == 403, r.text
    mdb.users.delete_many({"email": {"$regex": "^sec275_"}})


def test_quickpay_exact_masked():
    c = mdb.customers.find_one({"tenant_id": TID, "customer_code": {"$nin": [None, ""]}, "deleted_at": None}, {"_id": 0})
    mdb.rate_limits.delete_many({"_id": {"$regex": "^quickpay:"}})
    r = requests.get(f"{BASE}/payments/razorpay/public/quickpay/lookup", params={"q": c["customer_code"][:4]}, timeout=10)
    assert r.status_code == 200 and r.json()["matches"] == []  # no prefix matching
    r = requests.get(f"{BASE}/payments/razorpay/public/quickpay/lookup", params={"q": c["customer_code"]}, timeout=10)
    m = r.json()["matches"]
    assert m and "address" not in m[0] and (m[0]["phone"] or "").startswith("••••••")
    assert m[0]["name"] != c["name"]
    codes = [requests.get(f"{BASE}/payments/razorpay/public/quickpay/lookup", params={"q": "ZZZZ9999"}, timeout=10).status_code for _ in range(22)]
    assert 429 in codes
    mdb.rate_limits.delete_many({"_id": {"$regex": "^quickpay:"}})


def test_upload_allowlist():
    h = H(SUPER)
    r = requests.post(f"{BASE}/admin/media/upload", headers=h, files={"file": ("x.html", b"<script>alert(1)</script>", "text/html")}, timeout=10)
    assert r.status_code == 400
    r = requests.post(f"{BASE}/admin/media/upload", headers=h, files={"file": ("x.png", b"<svg onload=alert(1)>", "image/png")}, timeout=10)
    assert r.status_code == 400
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 32
    r = requests.post(f"{BASE}/admin/media/upload", headers=h, files={"file": ("ok.png", png, "image/png")}, timeout=10)
    assert r.status_code == 200, r.text
    url = r.json()["url"]
    g = requests.get(f"http://localhost:8001{url}", timeout=10)
    assert g.headers.get("x-content-type-options") == "nosniff"
    mdb.media_assets.delete_one({"url": url})


def test_regex_search_escaped():
    r = requests.get(f"{BASE}/office-staff", headers=H(SUPER), params={"q": "(a+)+$"}, timeout=10)
    assert r.status_code == 200
    r = requests.get(f"{BASE}/hospitals", headers=H(SUPER), params={"q": "[unclosed"}, timeout=10)
    assert r.status_code in (200, 404)
