"""WhatsApp alerts through the superadmin's own 2Factor account (approved template, VAR1..VAR3)."""
import logging
import re
from typing import Literal, Optional

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from core import db, require_roles, now_iso, audit
from sms_gateway import _dec, _fernet, mask_phone

logger = logging.getLogger("whatsapp_gateway")
router = APIRouter(prefix="/admin/whatsapp-gateway", tags=["whatsapp-gateway"])
SUPER = require_roles("superadmin")
SEND_URL = "https://2factor.in/API/V1/{key}/ADDON_SERVICES/SEND/WHATSAPP"  # 2Factor's published path; editable per account


async def _cfg(tid: str) -> dict:
    return await db.whatsapp_gateway.find_one({"tenant_id": tid}, {"_id": 0}) or {}


async def _key(tid: str, cfg: dict) -> str:
    if cfg.get("use_sms_key"):
        sms = await db.sms_gateway.find_one({"tenant_id": tid}, {"_id": 0, "twofactor": 1}) or {}
        return _dec((sms.get("twofactor") or {}).get("secret_enc"))
    return _dec(cfg.get("secret_enc"))


def _to(phone: str) -> str:
    d = re.sub(r"\D", "", phone or "")
    return "91" + d[-10:] if len(d) >= 10 else ""


async def _send(tid: str, cfg: dict, phone: str, variables: list) -> str:
    """Returns 2Factor's reference. Raises RuntimeError with a plain reason."""
    key, to = await _key(tid, cfg), _to(phone)
    if not key:
        raise RuntimeError("2Factor key is missing — save it again")
    if not to:
        raise RuntimeError("Customer has no valid phone number")
    payload = {"From": re.sub(r"\D", "", cfg.get("sender") or ""), "To": to, "TemplateName": cfg.get("template_name")}
    payload.update({f"VAR{i}": str(v)[:500] for i, v in enumerate(variables, 1)})
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(15.0, connect=6.0)) as hx:
            r = await hx.post((cfg.get("endpoint") or SEND_URL).replace("{key}", key), json=payload)
    except httpx.HTTPError:
        raise RuntimeError("2Factor: service unreachable") from None
    try:
        data = r.json() if r.content else {}
    except ValueError:
        raise RuntimeError(f"2Factor: HTTP {r.status_code} — check the WhatsApp API address with 2Factor") from None
    if not r.is_success or data.get("Status") != "Success":
        raise RuntimeError(f"2Factor: {data.get('Details') or r.status_code}")
    return str(data.get("Details") or "")


async def send_alert_whatsapp(alert: dict) -> None:
    """Called after each customer alert is stored; sends only when switched on and in scope."""
    tid = alert.get("tenant_id")
    cfg = await _cfg(tid)
    if not cfg.get("enabled"):
        return
    if cfg.get("scope", "important") == "important" and not (alert.get("important") or alert.get("action_required")):
        return
    cust = await db.customers.find_one({"id": alert["customer_id"]}, {"_id": 0, "name": 1, "phone": 1}) or {}
    name = (cust.get("name") or "there").split(" ")[0]
    body = f"{alert['body']} {alert.get('next_step') or ''}".strip()
    try:
        ref = await _send(tid, cfg, cust.get("phone"), [name, alert["title"], body])
        res = {"status": "sent", "ref": ref, "at": now_iso()}
    except Exception as e:  # noqa: BLE001
        res = {"status": "failed", "error": str(e)[:200], "at": now_iso()}
        logger.warning("WhatsApp alert failed: %s", res["error"])
    await db.customer_alerts.update_one({"id": alert["id"]}, {"$set": {"whatsapp": res}})


async def _public(tid: str, cfg: dict) -> dict:
    sec = _dec(cfg.get("secret_enc"))
    sms = await db.sms_gateway.find_one({"tenant_id": tid}, {"_id": 0, "twofactor": 1}) or {}
    return {"enabled": bool(cfg.get("enabled")), "scope": cfg.get("scope", "important"),
            "use_sms_key": bool(cfg.get("use_sms_key")), "sms_key_available": bool(_dec((sms.get("twofactor") or {}).get("secret_enc"))),
            "sender": cfg.get("sender") or "", "template_name": cfg.get("template_name") or "",
            "endpoint": cfg.get("endpoint") or SEND_URL, "default_endpoint": SEND_URL,
            "secret_set": bool(sec), "secret_hint": f"••••{sec[-4:]}" if len(sec) > 6 else "",
            "last_test": cfg.get("last_test"), "updated_at": cfg.get("updated_at")}


class WaIn(BaseModel):
    enabled: Optional[bool] = None
    scope: Optional[Literal["important", "all"]] = None
    use_sms_key: Optional[bool] = None
    secret: Optional[str] = Field(None, max_length=300)
    sender: Optional[str] = Field(None, max_length=20)
    template_name: Optional[str] = Field(None, pattern=r"^[A-Za-z0-9_\-.]{0,100}$")
    endpoint: Optional[str] = Field(None, max_length=300, pattern=r"^(https://2factor\.in/[A-Za-z0-9_\-./{}]*\{key\}[A-Za-z0-9_\-./]*)?$")
    clear_secret: Optional[bool] = None


@router.get("")
async def get_wa(user: dict = Depends(SUPER)):
    tid = user["tenant_id"]
    return await _public(tid, await _cfg(tid))


@router.put("")
async def save_wa(body: WaIn, user: dict = Depends(SUPER)):
    tid = user["tenant_id"]
    cfg = await _cfg(tid)
    patch = {"tenant_id": tid, "updated_at": now_iso(), "updated_by": user["id"]}
    for f in ("scope", "use_sms_key", "sender", "template_name", "endpoint"):
        v = getattr(body, f)
        if v is not None:
            patch[f] = v.strip() if isinstance(v, str) else v
    if body.clear_secret:
        patch["secret_enc"] = None
    if body.secret and body.secret.strip():
        patch["secret_enc"] = _fernet().encrypt(body.secret.strip().encode()).decode()
    if body.enabled:
        merged = {**cfg, **patch}
        if not (merged.get("sender") and merged.get("template_name") and await _key(tid, merged)):
            raise HTTPException(400, "Add the 2Factor key, WhatsApp sender number and template name before turning WhatsApp on")
    if body.enabled is not None:
        patch["enabled"] = body.enabled
    await db.whatsapp_gateway.update_one({"tenant_id": tid}, {"$set": patch}, upsert=True)
    await audit(tid, user["id"], "whatsapp_gateway.update", target="whatsapp_gateway",
                meta={"enabled": patch.get("enabled"), "key_changed": bool(body.secret)})
    return await _public(tid, await _cfg(tid))


class WaTestIn(BaseModel):
    phone: str = Field(min_length=10, max_length=20)


@router.post("/test")
async def test_wa(body: WaTestIn, user: dict = Depends(SUPER)):
    tid = user["tenant_id"]
    cfg = await _cfg(tid)
    if not cfg.get("template_name") or not cfg.get("sender"):
        raise HTTPException(400, "Save the sender number and template name first")
    try:
        ref = await _send(tid, cfg, body.phone, ["there", "Test alert", "This is a test WhatsApp alert from Rescigo Health."])
        res = {"ok": True, "message": f"Test WhatsApp sent to {mask_phone(body.phone)}", "ref": ref, "at": now_iso()}
    except Exception as e:  # noqa: BLE001
        res = {"ok": False, "message": str(e)[:200], "at": now_iso()}
    await db.whatsapp_gateway.update_one({"tenant_id": tid}, {"$set": {"last_test": res}}, upsert=True)
    return res
