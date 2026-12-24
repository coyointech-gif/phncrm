"""Android app signing (Super Admin only) — creates the Rescigo Phone release keystore ONCE,
so the owner never needs Java/keytool. The 4 values are pasted into GitHub repo secrets that
.github/workflows/companion-apk-release.yml already reads. The key can never be replaced from
the API (a new key would force every phone to uninstall/reinstall)."""
from __future__ import annotations

import base64
import secrets
import string
from datetime import datetime, timedelta, timezone

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import NameOID
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response

from core import db, now_iso, audit, require_roles, ROLE_SUPERADMIN

router = APIRouter()
SUPER = require_roles(ROLE_SUPERADMIN)
DOC_ID = "rescigo-phone-release"
ALIAS = "rescigo"


def _password(n: int = 24) -> str:
    alphabet = string.ascii_letters + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(n))


def build_keystore(password: str, alias: str = ALIAS) -> bytes:
    """PKCS#12 keystore (RSA 2048, SHA-256 self-signed, ~27 years) readable by JDK 17 / Android Gradle.
    Legacy 3DES/SHA1 PBE + same store/key password = maximum keytool/AGP compatibility."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Rescigo Health"),
                      x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Rescigo Health"),
                      x509.NameAttribute(NameOID.LOCALITY_NAME, "Kochi"),
                      x509.NameAttribute(NameOID.STATE_OR_PROVINCE_NAME, "Kerala"),
                      x509.NameAttribute(NameOID.COUNTRY_NAME, "IN")])
    now = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(days=1))
            .not_valid_after(now + timedelta(days=10000))
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .sign(key, hashes.SHA256()))
    enc = (serialization.PrivateFormat.PKCS12.encryption_builder().kdf_rounds(50000)
           .key_cert_algorithm(pkcs12.PBES.PBESv1SHA1And3KeyTripleDESCBC).hmac_hash(hashes.SHA1())
           .build(password.encode()))
    return pkcs12.serialize_key_and_certificates(alias.encode(), key, cert, None, enc)


def _values(doc: dict) -> list[dict]:
    return [{"name": "RESCIGO_ANDROID_KEYSTORE_B64", "value": doc["keystore_b64"]},
            {"name": "RESCIGO_KEYSTORE_PASSWORD", "value": doc["store_password"]},
            {"name": "RESCIGO_KEY_ALIAS", "value": doc["alias"]},
            {"name": "RESCIGO_KEY_PASSWORD", "value": doc["key_password"]}]


def _meta(doc: dict) -> dict:
    return {"exists": True, "created_at": doc["created_at"], "created_by_name": doc.get("created_by_name"),
            "alias": doc["alias"], "sha256": doc.get("cert_sha256"), "valid_until": doc.get("valid_until")}


@router.get("/admin/android-signing")
async def get_signing(reveal: bool = False, user: dict = Depends(SUPER)):
    doc = await db.android_signing.find_one({"id": DOC_ID}, {"_id": 0})
    if not doc:
        return {"exists": False}
    out = _meta(doc)
    if reveal:
        await audit(user["tenant_id"], user["id"], "android_signing.viewed", DOC_ID)
        out["values"] = _values(doc)
    return out


@router.post("/admin/android-signing")
async def create_signing(user: dict = Depends(SUPER)):
    if await db.android_signing.find_one({"id": DOC_ID}, {"_id": 0, "id": 1}):
        raise HTTPException(409, "The signing key already exists and can't be replaced from here.")
    pw = _password()
    ks = build_keystore(pw)
    _, cert, _ = pkcs12.load_key_and_certificates(ks, pw.encode())
    doc = {"id": DOC_ID, "alias": ALIAS, "store_password": pw, "key_password": pw,
           "keystore_b64": base64.b64encode(ks).decode(), "cert_sha256": cert.fingerprint(hashes.SHA256()).hex(":").upper(),
           "valid_until": cert.not_valid_after_utc.isoformat(), "created_at": now_iso(), "created_by": user["id"],
           "created_by_name": user.get("name") or user.get("email"), "tenant_id": user["tenant_id"]}
    try:
        await db.android_signing.insert_one(dict(doc))
    except Exception:
        raise HTTPException(409, "The signing key already exists and can't be replaced from here.")
    await audit(user["tenant_id"], user["id"], "android_signing.created", DOC_ID, meta={"sha256": doc["cert_sha256"]})
    return {**_meta(doc), "values": _values(doc)}


@router.get("/admin/android-signing/backup")
async def download_backup(user: dict = Depends(SUPER)):
    doc = await db.android_signing.find_one({"id": DOC_ID}, {"_id": 0})
    if not doc:
        raise HTTPException(404, "Create the signing key first")
    await audit(user["tenant_id"], user["id"], "android_signing.backup_downloaded", DOC_ID)
    return Response(base64.b64decode(doc["keystore_b64"]), media_type="application/x-pkcs12",
                    headers={"Content-Disposition": 'attachment; filename="rescigo-phone-release.jks"', "Cache-Control": "no-store"})


@router.on_event("startup")
async def _idx():
    await db.android_signing.create_index("id", unique=True)
