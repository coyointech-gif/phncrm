"""SMS gateway for login codes (MSG91 / Fast2SMS / Twilio), configured by the superadmin in settings."""
import base64
import hashlib
import logging
import os
import re
import secrets
from typing import Optional

import httpx
from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from core import db, require_roles, now_iso, audit

logger = logging.getLogger("sms_gateway")
logging.getLogger("httpx").setLevel(logging.WARNING)  # 2Factor puts the key in the URL; keep it out of logs
router = APIRouter(prefix="/admin/sms-gateway", tags=["sms-gateway"])
SUPER = require_roles("superadmin")

PROVIDERS = {
    "twofactor": {"secret": "api_key", "fields": [], "optional": ["template_name"]},
    "msg91": {"secret": "auth_key", "fields": ["template_id"]},
    "fast2sms": {"secret": "api_key", "fields": ["sender_id", "message_id"]},
    "twilio": {"secret": "auth_token", "fields": ["account_sid", "from_number"]},
}


def _fernet() -> Fernet:
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(os.environ["JWT_SECRET"].encode()).digest()))


def _dec(v: Optional[str]) -> str:
    try:
        return _fernet().decrypt(v.encode()).decode() if v else ""
    except InvalidToken:
        return ""


def _digits(phone: str) -> str:
    d = re.sub(r"\D", "", phone or "")
    return d[-10:] if len(d) >= 10 else d


def mask_phone(phone: str) -> str:
    d = _digits(phone)
    return f"••••••{d[-4:]}" if len(d) >= 4 else "your phone"


async def _cfg(tid: str) -> dict:
    return await db.sms_gateway.find_one({"tenant_id": tid}, {"_id": 0}) or {}


async def _send(provider: str, conf: dict, phone: str, code: str) -> None:
    """Raises RuntimeError with a plain message when the provider refuses."""
    d = _digits(phone)
    if len(d) != 10:
        raise RuntimeError("Phone number must have 10 digits")
    secret = _dec(conf.get("secret_enc"))
    if not secret:
        raise RuntimeError("Key is missing — save it again")
    async with httpx.AsyncClient(timeout=httpx.Timeout(12.0, connect=6.0)) as hx:
        if provider == "twofactor":
            from urllib.parse import quote
            parts = [secret, "SMS", d, code] + ([conf["template_name"]] if conf.get("template_name") else [])
            try:
                r = await hx.get("https://2factor.in/API/V1/" + "/".join(quote(p, safe="") for p in parts))
                data = r.json() if r.content else {}
            except (httpx.HTTPError, ValueError):
                raise RuntimeError("2Factor: service unreachable") from None
            if not r.is_success or data.get("Status") != "Success":
                raise RuntimeError(f"2Factor: {data.get('Details') or r.status_code}")
        elif provider == "msg91":
            r = await hx.post("https://control.msg91.com/api/v5/otp", json={},
                              params={"authkey": secret, "template_id": conf.get("template_id"), "mobile": "91" + d,
                                      "otp": code, "otp_length": len(code), "otp_expiry": 10},
                              headers={"Accept": "application/json"})
            data = r.json() if r.content else {}
            if not r.is_success or data.get("type") != "success":
                raise RuntimeError(f"MSG91: {data.get('message') or r.status_code}")
        elif provider == "fast2sms":
            r = await hx.post("https://www.fast2sms.com/dev/bulkV2",
                              headers={"authorization": secret, "Content-Type": "application/json"},
                              json={"route": "dlt", "sender_id": conf.get("sender_id"), "message": conf.get("message_id"),
                                    "variables_values": code, "numbers": d})
            data = r.json() if r.content else {}
            if not r.is_success or data.get("return") is not True:
                raise RuntimeError(f"Fast2SMS: {data.get('message') or r.status_code}")
        elif provider == "twilio":
            sid = conf.get("account_sid")
            r = await hx.post(f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json", auth=(sid, secret),
                              data={"To": "+91" + d, "From": conf.get("from_number"),
                                    "Body": f"{code} is your Rescigo login code. It expires in 10 minutes. Do not share it."})
            data = r.json() if r.content else {}
            if r.status_code not in (200, 201) or not data.get("sid"):
                raise RuntimeError(f"Twilio: {data.get('message') or r.status_code}")
        else:
            raise RuntimeError("No SMS service selected")


async def _email_code(email: str, code: str, tid: str, purpose: str) -> bool:
    try:
        from email_service import send_email
        rec = await send_email(
            to=email, subject=f"Rescigo · {code} is your login code", template_kind=f"{purpose}_otp", tenant_id=tid,
            html=(f'<div style="font-family:system-ui,sans-serif;max-width:520px;margin:0 auto;padding:24px">'
                  f'<p style="color:#5C5A55">Your Rescigo login code</p>'
                  f'<div style="font-size:30px;letter-spacing:8px;font-weight:700;font-family:monospace;'
                  f'background:#F4F8F2;border-radius:8px;padding:16px;text-align:center">{code}</div>'
                  f'<p style="color:#8A8780;font-size:12px">Expires in 10 minutes. Never share this code.</p></div>'))
        return (rec or {}).get("status") == "sent"
    except Exception:  # noqa: BLE001
        logger.exception("login code email failed")
        return False


async def deliver_otp(tenant_id: str, phone: str, code: str, purpose: str = "login",
                      email: Optional[str] = None) -> dict:
    """Send a login code privately. Returns {sent_via, masked_phone[, dev_otp]} — dev_otp only when nothing could
    deliver the code AND the superadmin allows showing it on screen."""
    cfg = await _cfg(tenant_id)
    via, err = [], None
    prov = cfg.get("provider")
    if cfg.get("enabled") and prov in PROVIDERS:
        try:
            await _send(prov, cfg.get(prov) or {}, phone, code)
            via.append("sms")
        except Exception as e:  # noqa: BLE001
            err = str(e)[:200]
            logger.warning("SMS send failed (%s): %s", prov, err)
    if not via and email and "@" in email:
        if await _email_code(email.strip(), code, tenant_id, purpose):
            via.append("email")
    await db.sms_logs.insert_one({"tenant_id": tenant_id, "provider": prov if cfg.get("enabled") else None,
                                  "phone": mask_phone(phone), "purpose": purpose, "sent_via": via, "error": err,
                                  "created_at": now_iso()})
    out = {"sent_via": via, "masked_phone": mask_phone(phone)}
    if not via and cfg.get("show_code_when_undelivered", True):
        out["dev_otp"] = code
    return out


def _public(cfg: dict) -> dict:
    out = {"provider": cfg.get("provider"), "enabled": bool(cfg.get("enabled")),
           "show_code_when_undelivered": cfg.get("show_code_when_undelivered", True),
           "updated_at": cfg.get("updated_at"), "last_test": cfg.get("last_test"), "providers": {}}
    for p, spec in PROVIDERS.items():
        c = cfg.get(p) or {}
        sec = _dec(c.get("secret_enc"))
        out["providers"][p] = {**{f: c.get(f) or "" for f in spec["fields"] + spec.get("optional", [])},
                               "secret_set": bool(sec), "secret_hint": f"••••{sec[-4:]}" if len(sec) > 6 else ""}
    return out


class GatewayIn(BaseModel):
    provider: Optional[str] = None
    enabled: Optional[bool] = None
    show_code_when_undelivered: Optional[bool] = None
    secret: Optional[str] = None
    template_id: Optional[str] = None
    sender_id: Optional[str] = None
    message_id: Optional[str] = None
    account_sid: Optional[str] = None
    from_number: Optional[str] = None
    template_name: Optional[str] = None


class TestIn(BaseModel):
    phone: str


@router.get("")
async def get_gateway(user: dict = Depends(SUPER)):
    return _public(await _cfg(user["tenant_id"]))


@router.put("")
async def save_gateway(body: GatewayIn, user: dict = Depends(SUPER)):
    tid = user["tenant_id"]
    cfg = await _cfg(tid)
    prov = body.provider or cfg.get("provider")
    if prov and prov not in PROVIDERS:
        raise HTTPException(400, "Unknown SMS service")
    patch = {"tenant_id": tid, "updated_at": now_iso(), "updated_by": user["id"]}
    if prov:
        patch["provider"] = prov
        spec = PROVIDERS[prov]
        for f in spec["fields"] + spec.get("optional", []):
            v = getattr(body, f)
            if v is not None:
                patch[f"{prov}.{f}"] = v.strip()
        if body.secret and body.secret.strip():
            patch[f"{prov}.secret_enc"] = _fernet().encrypt(body.secret.strip().encode()).decode()
    if body.enabled is not None:
        if body.enabled:
            merged = {**(cfg.get(prov) or {}), **{k.split(".", 1)[1]: v for k, v in patch.items() if k.startswith(f"{prov}.")}}
            missing = [f for f in PROVIDERS.get(prov, {}).get("fields", []) if not merged.get(f)]
            if not prov or missing or not merged.get("secret_enc"):
                raise HTTPException(400, "Fill in every field and the key before turning SMS on")
            if body.show_code_when_undelivered is None:
                patch["show_code_when_undelivered"] = False
        patch["enabled"] = body.enabled
    if body.show_code_when_undelivered is not None:
        patch["show_code_when_undelivered"] = body.show_code_when_undelivered
    await db.sms_gateway.update_one({"tenant_id": tid}, {"$set": patch}, upsert=True)
    await audit(tid, user["id"], "sms_gateway.update", target="sms_gateway",
                meta={"provider": prov, "enabled": patch.get("enabled"), "key_changed": bool(body.secret)})
    return _public(await _cfg(tid))


@router.post("/test")
async def test_gateway(body: TestIn, user: dict = Depends(SUPER)):
    tid = user["tenant_id"]
    cfg = await _cfg(tid)
    prov = cfg.get("provider")
    if prov not in PROVIDERS:
        raise HTTPException(400, "Choose and save an SMS service first")
    code = f"{secrets.randbelow(1_000_000):06d}"
    try:
        await _send(prov, cfg.get(prov) or {}, body.phone, code)
        res = {"ok": True, "message": f"Test code sent to {mask_phone(body.phone)}", "at": now_iso()}
    except Exception as e:  # noqa: BLE001
        res = {"ok": False, "message": str(e)[:200], "at": now_iso()}
    await db.sms_gateway.update_one({"tenant_id": tid}, {"$set": {"last_test": res}})
    return res


@router.get("/logs")
async def gateway_logs(user: dict = Depends(SUPER)):
    rows = await db.sms_logs.find({"tenant_id": user["tenant_id"]}, {"_id": 0}).sort("created_at", -1).to_list(30)
    return {"logs": rows}
