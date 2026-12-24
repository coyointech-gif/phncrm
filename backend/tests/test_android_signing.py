# Android app signing (Super Admin only) — /api/admin/android-signing (+ /backup)
# NOTE: key is created ONCE in preview DB (iteration 369 created it via UI). These tests never delete it.
import base64
import os
import sys
from datetime import datetime, timezone

import pytest
import requests
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs12
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/frontend/.env")
load_dotenv("/app/backend/.env")
sys.path.insert(0, "/app/backend")
from core import create_access_token  # noqa: E402

API = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
mdb = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
NAMES = ["RESCIGO_ANDROID_KEYSTORE_B64", "RESCIGO_KEYSTORE_PASSWORD", "RESCIGO_KEY_ALIAS", "RESCIGO_KEY_PASSWORD"]
S = {}


def _tok(role):
    u = mdb.users.find_one({"role": role, "deleted_at": None, "is_active": {"$ne": False}}, {"_id": 0})
    if not u:
        return None
    return u, {"Authorization": f"Bearer {create_access_token(u['id'], u['email'], u['role'], u['tenant_id'])}"}


@pytest.fixture(scope="module", autouse=True)
def ctx():
    S["sa_user"], S["sa"] = _tok("superadmin")
    m = _tok("manager")
    S["mgr"] = m[1] if m else None
    yield


def _ensure_exists():
    r = requests.get(f"{API}/admin/android-signing", headers=S["sa"], timeout=60)
    assert r.status_code == 200
    if not r.json().get("exists"):
        r = requests.post(f"{API}/admin/android-signing", headers=S["sa"], timeout=60)
        assert r.status_code == 200, r.text
    return r.json()


def test_get_without_reveal_has_no_values():
    _ensure_exists()
    r = requests.get(f"{API}/admin/android-signing", headers=S["sa"], timeout=60)
    d = r.json()
    assert d["exists"] is True and "values" not in d
    assert d["alias"] == "rescigo" and d["sha256"] and d["created_at"] and d["valid_until"]


def test_second_post_409():
    _ensure_exists()
    r = requests.post(f"{API}/admin/android-signing", headers=S["sa"], timeout=60)
    assert r.status_code == 409
    assert "already exists" in r.json()["detail"]


def test_reveal_values_and_keystore_valid_and_audited():
    _ensure_exists()
    since = datetime.now(timezone.utc).isoformat()
    r = requests.get(f"{API}/admin/android-signing", params={"reveal": "true"}, headers=S["sa"], timeout=60)
    assert r.status_code == 200
    d = r.json()
    vals = d["values"]
    assert [v["name"] for v in vals] == NAMES
    v = {x["name"]: x["value"] for x in vals}
    assert v["RESCIGO_KEY_ALIAS"] == "rescigo"
    assert v["RESCIGO_KEYSTORE_PASSWORD"] == v["RESCIGO_KEY_PASSWORD"]
    assert len(v["RESCIGO_KEYSTORE_PASSWORD"]) == 24 and v["RESCIGO_KEYSTORE_PASSWORD"].isalnum()
    ks = base64.b64decode(v["RESCIGO_ANDROID_KEYSTORE_B64"])
    key, cert, extra = pkcs12.load_key_and_certificates(ks, v["RESCIGO_KEYSTORE_PASSWORD"].encode())
    assert isinstance(key, rsa.RSAPrivateKey) and key.key_size == 2048
    years = (cert.not_valid_after_utc - cert.not_valid_before_utc).days / 365.25
    assert 26.5 < years < 28.5, years
    full = pkcs12.load_pkcs12(ks, v["RESCIGO_KEYSTORE_PASSWORD"].encode())
    assert full.key is not None and full.cert.friendly_name == b"rescigo"
    S["b64"] = v["RESCIGO_ANDROID_KEYSTORE_B64"]
    a = mdb.audit_logs.find_one({"action": "android_signing.viewed", "user_id": S["sa_user"]["id"], "timestamp": {"$gte": since}})
    assert a is not None


def test_backup_bytes_and_audited():
    _ensure_exists()
    since = datetime.now(timezone.utc).isoformat()
    r = requests.get(f"{API}/admin/android-signing/backup", headers=S["sa"], timeout=60)
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/x-pkcs12")
    assert 'filename="rescigo-phone-release.jks"' in r.headers["content-disposition"]
    assert "attachment" in r.headers["content-disposition"]
    rv = requests.get(f"{API}/admin/android-signing", params={"reveal": "true"}, headers=S["sa"], timeout=60).json()
    assert r.content == base64.b64decode(rv["values"][0]["value"])
    assert mdb.audit_logs.find_one({"action": "android_signing.backup_downloaded", "timestamp": {"$gte": since}}) is not None


def test_single_doc_in_db():
    assert mdb.android_signing.count_documents({}) == 1


@pytest.mark.parametrize("method,path,params", [
    ("get", "/admin/android-signing", None),
    ("get", "/admin/android-signing", {"reveal": "true"}),
    ("post", "/admin/android-signing", None),
    ("get", "/admin/android-signing/backup", None),
])
def test_manager_forbidden(method, path, params):
    if not S["mgr"]:
        pytest.skip("no active manager")
    r = getattr(requests, method)(f"{API}{path}", params=params, headers=S["mgr"], timeout=60)
    assert r.status_code == 403
    assert "values" not in r.text


@pytest.mark.parametrize("method,path", [("get", "/admin/android-signing"), ("post", "/admin/android-signing"),
                                         ("get", "/admin/android-signing/backup")])
def test_no_auth_rejected(method, path):
    r = getattr(requests, method)(f"{API}{path}", timeout=60)
    assert r.status_code in (401, 403)


def test_customer_token_rejected():
    from core import create_customer_token
    c = mdb.customers.find_one({"phone": "9019069059"}, {"_id": 0, "id": 1, "tenant_id": 1})
    if not c:
        pytest.skip("no customer")
    h = {"Authorization": f"Bearer {create_customer_token(c['id'], '9019069059', c['tenant_id'])}"}
    r = requests.get(f"{API}/admin/android-signing", params={"reveal": "true"}, headers=h, timeout=60)
    assert r.status_code in (401, 403)
