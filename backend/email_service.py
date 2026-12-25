"""Email service — Resend wrapper with persistence + templating.

Public API:
- async send_email(...) — central send, persists a row in db.emails
- render_login_credentials_html(...) — onboarding/welcome template
- render_invoice_html(...) — invoice notification template

DESIGN
- Resend SDK is sync; we wrap calls in `asyncio.to_thread` to keep FastAPI
  event-loop non-blocking.
- Every send writes a row in `db.emails` with template_kind, status, message_id,
  related_id (e.g. invoice_id, user_id), so the webhook can find and append
  delivery events.
- Failures are caught and stored as `status="failed"` with the error message —
  callers should NOT crash if email infra is down.
- Sender per tenant: branding.sender_email / sender_name override env defaults.
"""
from __future__ import annotations

import asyncio
import base64
import logging
import os
import re
from typing import Any, Optional

import resend

from core import db, new_id, now_iso

logger = logging.getLogger("emails")

# --------------------------- Config ---------------------------
def _api_key() -> str:
    return os.environ.get("RESEND_API_KEY", "")


def _ensure_configured() -> None:
    """Set the global SDK key. Called on every send (cheap, idempotent)."""
    key = _api_key()
    if not key:
        raise RuntimeError("RESEND_API_KEY not configured")
    resend.api_key = key


async def _resolve_sender(tenant_id: Optional[str]) -> tuple[str, str, Optional[str]]:
    """Returns (from_email, from_name, reply_to). Branding override wins."""
    from_email = os.environ.get("RESEND_FROM_EMAIL", "onboarding@resend.dev")
    from_name = os.environ.get("RESEND_FROM_NAME", "Rescigo Health")
    reply_to = os.environ.get("RESEND_REPLY_TO") or None
    if tenant_id:
        b = await db.branding.find_one(
            {"tenant_id": tenant_id},
            {"_id": 0, "sender_email": 1, "sender_name": 1, "reply_to": 1},
        )
        if b:
            from_email = (b.get("sender_email") or "").strip() or from_email
            from_name = (b.get("sender_name") or "").strip() or from_name
            reply_to = (b.get("reply_to") or "").strip() or reply_to
    return from_email, from_name, reply_to


# --------------------------- Send ---------------------------
_PREVIEW_URL_RE = re.compile(
    r"https?://[a-zA-Z0-9.-]*(?:preview\.emergentagent\.com|emergentagent\.com|emergent\.host|localhost|127\.0\.0\.1)(?::\d+)?",
    re.IGNORECASE,
)

# Matches production URLs that still expose /adentry (which we never want
# to appear in outbound emails). We rewrite them to /work. Only match when
# /adentry is a leaf path (end of URL or followed by ? # or whitespace),
# never when a deeper path segment continues after it.
_ADENTRY_URL_RE = re.compile(
    r"(https?://[a-zA-Z0-9.-]+(?::\d+)?)/adentry(?=$|[?#\s\"'<])",
    re.IGNORECASE,
)


def _scrub_preview_urls(content: str, tenant_id: Optional[str] = None) -> str:
    """Replace any preview/internal URLs in outgoing email content with the
    production domain, and also rewrite any /adentry link to /work so we
    never expose the internal admin path in emails. Defence-in-depth —
    templates should already use the correct URL, but this catches any
    regression."""
    if not content:
        return content
    prod = os.environ.get("PUBLIC_APP_URL", "https://www.rescigo.in").rstrip("/")
    content = _PREVIEW_URL_RE.sub(prod, content)
    content = _ADENTRY_URL_RE.sub(r"\1/work", content)
    return content


async def send_email(
    *,
    to: str | list[str],
    subject: str,
    html: str,
    template_kind: str,
    tenant_id: Optional[str] = None,
    related_id: Optional[str] = None,
    related_kind: Optional[str] = None,
    attachments: Optional[list[dict]] = None,
    text: Optional[str] = None,
    reply_to: Optional[str] = None,
    tags: Optional[list[dict]] = None,
    actor: Optional[str] = None,
    actor_name: Optional[str] = None,
) -> dict:
    """Send an email via Resend and persist the record.

    Returns the persisted db.emails row. Never raises on send failure —
    failure is reflected via status='failed'.

    `attachments` items: {"filename": "x.pdf", "content_bytes": b"..."}.
    Resend expects base64 string in `content` field — we encode here.
    """
    if isinstance(to, str):
        to_list = [to.strip()]
    else:
        to_list = [t.strip() for t in to if t and t.strip()]
    to_list = [t for t in to_list if t]
    if not to_list:
        raise ValueError("send_email: at least one recipient required")

    from_email, from_name, default_reply = await _resolve_sender(tenant_id)
    reply_to = reply_to or default_reply
    sender = f"{from_name} <{from_email}>" if from_name else from_email

    # Defence-in-depth: strip any accidentally leaked preview/internal URLs
    # from the outgoing HTML/text and replace them with the production base.
    html = _scrub_preview_urls(html, tenant_id)
    if text:
        text = _scrub_preview_urls(text, tenant_id)

    record_id = new_id()
    record: dict[str, Any] = {
        "id": record_id,
        "tenant_id": tenant_id,
        "template_kind": template_kind,
        "related_id": related_id,
        "related_kind": related_kind,
        "to": to_list,
        "from_email": from_email,
        "from_name": from_name,
        "subject": subject,
        "status": "queued",
        "message_id": None,
        "events": [],
        "tags": tags or [],
        "attachment_count": len(attachments or []),
        "actor": actor,
        "actor_name": actor_name,
        "error": None,
        "created_at": now_iso(),
        "updated_at": now_iso(),
    }
    await db.emails.insert_one(record)

    params: dict[str, Any] = {
        "from": sender,
        "to": to_list,
        "subject": subject,
        "html": html,
        "headers": {
            "X-Rescigo-Email-Id": record_id,
            "X-Rescigo-Template": template_kind,
        },
    }
    if text:
        params["text"] = text
    if reply_to:
        params["reply_to"] = reply_to
    if attachments:
        params["attachments"] = []
        for a in attachments:
            content = a.get("content_bytes")
            if content is None and a.get("path"):
                with open(a["path"], "rb") as f:
                    content = f.read()
            if content is None:
                continue
            params["attachments"].append({
                "filename": a["filename"],
                "content": base64.b64encode(content).decode("ascii"),
            })
    if tags:
        # Resend accepts list[{name,value}] tags
        params["tags"] = [{"name": t.get("name", ""), "value": str(t.get("value", ""))}
                          for t in tags if t.get("name")]

    try:
        _ensure_configured()
        result = await asyncio.to_thread(resend.Emails.send, params)
        message_id = (result or {}).get("id")
        await db.emails.update_one(
            {"id": record_id},
            {"$set": {
                "status": "sent",
                "message_id": message_id,
                "updated_at": now_iso(),
            }, "$push": {"events": {"event": "sent", "at": now_iso()}}},
        )
        record["status"] = "sent"
        record["message_id"] = message_id
    except Exception as e:  # noqa: BLE001 — never raise to caller
        err = str(e)
        logger.exception("send_email failed (kind=%s, to=%s): %s",
                         template_kind, to_list, err)
        if await _managed_fallback(record_id, to_list, subject, html, attachments):
            record["status"] = "sent"
            record.pop("_id", None)
            return record
        await db.emails.update_one(
            {"id": record_id},
            {"$set": {
                "status": "failed", "error": err[:500],
                "updated_at": now_iso(),
            }, "$push": {"events": {"event": "send.failed", "at": now_iso(),
                                     "error": err[:500]}}},
        )
        record["status"] = "failed"
        record["error"] = err
    record.pop("_id", None)
    return record


async def _managed_fallback(record_id: str, to_list: list[str], subject: str, html: str,
                            attachments: Optional[list[dict]]) -> bool:
    """Backup route via Emergent managed email when the own Resend key fails."""
    if not os.environ.get("EMERGENT_EMAIL_KEY"):
        return False
    try:
        from mgmt_email import send_email as managed_send
        files = [(a["filename"], a["content_bytes"]) for a in (attachments or []) if a.get("content_bytes")]
        ids = [(await managed_send(to=t, subject=subject, html=html, attachments=files or None)).get("id")
               for t in to_list]
    except Exception as e:  # noqa: BLE001
        logger.warning("managed email fallback failed: %s", str(e)[:300])
        return False
    await db.emails.update_one({"id": record_id}, {"$set": {
        "status": "sent", "provider": "emergent_managed", "message_id": ids[0], "error": None,
        "updated_at": now_iso()}, "$push": {"events": {"event": "sent.fallback", "at": now_iso()}}})
    return True


# --------------------------- HTML templates ---------------------------
_BRAND_GREEN = "#2D5A27"
_BRAND_DARK = "#1A1A1A"
_BG_CANVAS = "#FAF9F4"
_BG_CARD = "#FFFFFF"
_BORDER = "#E5E2D9"
_MUTED = "#5C5A55"


def _wrap(body_html: str, *, brand_name: str, footer_lines: Optional[list[str]] = None,
           logo_url: Optional[str] = None) -> str:
    footer = "".join(
        f'<p style="margin:0 0 4px 0;color:#8A8780;font-size:11px;line-height:1.5;">{ln}</p>'
        for ln in (footer_lines or [])
    )
    # Resolve logo — fallback to EMAIL_LOGO_URL env, else the app-served logo
    # on the production domain.
    if not logo_url:
        logo_url = os.environ.get("EMAIL_LOGO_URL") or (
            os.environ.get("PUBLIC_APP_URL", "https://www.rescigo.in").rstrip("/")
            + "/brand/rescigo-mark-256.png"
        )
    logo_block = (
        f'<img src="{logo_url}" alt="{brand_name}" height="36" '
        f'style="display:block;height:36px;width:auto;border:0;outline:none;'
        f'text-decoration:none;margin-bottom:12px;" />'
    )
    return f"""<!doctype html>
<html><head><meta charset="utf-8"><title>{brand_name}</title></head>
<body style="margin:0;padding:0;background:{_BG_CANVAS};font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;color:{_BRAND_DARK};">
<table role="presentation" cellspacing="0" cellpadding="0" border="0" width="100%"
       style="background:{_BG_CANVAS};padding:32px 16px;">
  <tr><td align="center">
    <table role="presentation" cellspacing="0" cellpadding="0" border="0" width="600"
           style="max-width:600px;background:{_BG_CARD};border:1px solid {_BORDER};border-radius:8px;overflow:hidden;">
      <tr>
        <td style="padding:24px 32px;border-bottom:1px solid {_BORDER};background:{_BG_CARD};">
          {logo_block}
          <div style="font-size:11px;letter-spacing:0.22em;text-transform:uppercase;color:{_MUTED};margin-bottom:4px;">Rescigo Health</div>
          <div style="font-size:18px;font-weight:600;color:{_BRAND_GREEN};">{brand_name}</div>
        </td>
      </tr>
      {body_html}
      <tr>
        <td style="padding:18px 32px;background:{_BG_CANVAS};border-top:1px solid {_BORDER};">
          {footer}
          <p style="margin:6px 0 0 0;color:#8A8780;font-size:10px;line-height:1.4;">
            This email was sent by Rescigo Health. If you did not expect this message, please ignore it.
          </p>
        </td>
      </tr>
    </table>
  </td></tr>
</table>
</body></html>"""


def render_login_otp_html(
    *, name: str, otp: str, expires_in_minutes: int = 10,
    ip: str = "", user_agent: str = "", brand_name: str = "Rescigo Health",
) -> str:
    """8-digit OTP email for 2-step verification on superadmin login."""
    digits = "".join(
        f'<span style="display:inline-block;width:38px;height:48px;line-height:48px;text-align:center;'
        f'margin:0 3px;background:#FAFAF7;border:1px solid {_BORDER};border-radius:6px;'
        f'font-family:\'SFMono-Regular\',Menlo,Consolas,monospace;font-size:22px;font-weight:600;'
        f'color:{_BRAND_DARK};letter-spacing:0;">{ch}</span>'
        for ch in otp
    )
    src_meta = []
    if ip:
        src_meta.append(f"IP <b style='color:{_BRAND_DARK};'>{ip}</b>")
    if user_agent:
        src_meta.append(f"Device <b style='color:{_BRAND_DARK};'>{user_agent[:60]}</b>")
    src_block = (
        f"<p style='margin:14px 0 0 0;color:{_MUTED};font-size:12px;line-height:1.6;'>"
        f"Login attempt from {' · '.join(src_meta)}.</p>"
    ) if src_meta else ""
    body = f"""
      <tr><td style="padding:32px;">
        <div style="display:inline-block;padding:4px 12px;border-radius:999px;background:#F4C7B9;color:#7A2E18;
                    font-size:11px;letter-spacing:0.16em;text-transform:uppercase;font-weight:600;margin-bottom:16px;">
          🔒 Two-step verification
        </div>
        <h1 style="margin:0 0 8px 0;font-size:22px;font-weight:600;color:{_BRAND_DARK};">Hi {name},</h1>
        <p style="margin:0 0 18px 0;color:{_MUTED};font-size:14px;line-height:1.6;">
          A sign-in attempt to your <b style="color:{_BRAND_DARK};">{brand_name}</b> account requires verification.
          Enter the code below to complete your login.
        </p>
        <div style="text-align:center;margin:24px 0;padding:18px;background:#FAFAF7;border:1px solid {_BORDER};border-radius:8px;">
          <div style="font-size:10px;letter-spacing:0.22em;text-transform:uppercase;color:{_MUTED};margin-bottom:10px;">Your verification code</div>
          {digits}
          <div style="font-size:11px;color:{_MUTED};margin-top:14px;">Valid for {expires_in_minutes} minutes · single use</div>
        </div>
        {src_block}
        <div style="margin-top:20px;padding:12px 14px;background:#FBE9E2;border-left:3px solid #C25D38;border-radius:4px;">
          <p style="margin:0;color:#7A2E18;font-size:12px;line-height:1.6;">
            <b>Didn't request this?</b> Someone may have your password.
            Reset it immediately and contact your security team.
          </p>
        </div>
      </td></tr>
    """
    return _wrap(body, brand_name=brand_name,
                 footer_lines=["Never share this code with anyone — Rescigo Health staff will never ask.",
                               "© Rescigo Health · Operations Control Plane"])


def render_login_credentials_html(
    *, name: str, email: str, password: str, login_url: str,
    role: Optional[str] = None, brand_name: str = "Rescigo Health",
) -> str:
    role_chip = (
        f'<span style="display:inline-block;padding:3px 10px;border-radius:999px;'
        f'background:#D4E0D1;color:{_BRAND_GREEN};font-size:11px;letter-spacing:0.16em;'
        f'text-transform:uppercase;font-weight:600;">{role}</span>'
    ) if role else ""
    body = f"""
      <tr><td style="padding:32px;">
        <h1 style="margin:0 0 8px 0;font-size:22px;font-weight:600;color:{_BRAND_DARK};">Welcome, {name} 👋</h1>
        <p style="margin:0 0 16px 0;color:{_MUTED};font-size:14px;line-height:1.6;">
          Your account has been created on the {brand_name} operations console.
          Use the credentials below to sign in.
        </p>
        {role_chip}
        <table role="presentation" cellspacing="0" cellpadding="0" border="0" width="100%"
               style="margin:20px 0;background:#FAFAF7;border:1px solid {_BORDER};border-radius:6px;">
          <tr>
            <td style="padding:14px 16px;border-bottom:1px solid {_BORDER};">
              <div style="font-size:10px;letter-spacing:0.18em;text-transform:uppercase;color:{_MUTED};">Email</div>
              <div style="font-family:'SFMono-Regular',Menlo,Consolas,monospace;font-size:14px;color:{_BRAND_DARK};margin-top:2px;">{email}</div>
            </td>
          </tr>
          <tr>
            <td style="padding:14px 16px;">
              <div style="font-size:10px;letter-spacing:0.18em;text-transform:uppercase;color:{_MUTED};">Temporary password</div>
              <div style="font-family:'SFMono-Regular',Menlo,Consolas,monospace;font-size:14px;color:{_BRAND_DARK};margin-top:2px;">{password}</div>
            </td>
          </tr>
        </table>
        <a href="{login_url}" target="_blank"
           style="display:inline-block;background:{_BRAND_GREEN};color:#FFFFFF;text-decoration:none;
                  padding:12px 24px;border-radius:6px;font-size:14px;font-weight:600;">
          Sign in to {brand_name} →
        </a>
        <p style="margin:18px 0 0 0;color:{_MUTED};font-size:12px;line-height:1.6;">
          For security, please change your password after the first login.
          If you didn't expect this email, contact your administrator.
        </p>
      </td></tr>
    """
    return _wrap(body, brand_name=brand_name,
                 footer_lines=[f"Login URL: {login_url}",
                               "© Rescigo Health · Smart Waste Infrastructure"])


def render_invoice_html(
    *, customer_name: str, invoice_no: str, invoice_date: str, total: float,
    ebill_url: str, brand_name: str = "Rescigo Health",
    items: Optional[list[dict]] = None,
    is_paid: bool = False,
) -> str:
    rows = ""
    for it in (items or [])[:25]:
        label = it.get("name") or it.get("label") or it.get("description") or "—"
        amount = float(it.get("amount") or 0)
        rows += (
            f'<tr><td style="padding:8px 0;color:{_MUTED};font-size:13px;border-bottom:1px solid {_BORDER};">{label}</td>'
            f'<td style="padding:8px 0;color:{_BRAND_DARK};font-size:13px;font-family:monospace;text-align:right;border-bottom:1px solid {_BORDER};">₹{amount:.2f}</td></tr>'
        )
    status_chip = (
        f'<span style="display:inline-block;padding:4px 12px;border-radius:999px;'
        f'background:{_BRAND_GREEN};color:#FFFFFF;font-size:11px;letter-spacing:0.16em;'
        f'text-transform:uppercase;font-weight:600;">Paid</span>'
        if is_paid else
        '<span style="display:inline-block;padding:4px 12px;border-radius:999px;'
        'background:#FDE7C3;color:#7A5A11;font-size:11px;letter-spacing:0.16em;'
        'text-transform:uppercase;font-weight:600;">Awaiting payment</span>'
    )
    cta = "" if is_paid else f"""
        <a href="{ebill_url}" target="_blank"
           style="display:inline-block;background:{_BRAND_GREEN};color:#FFFFFF;text-decoration:none;
                  padding:12px 24px;border-radius:6px;font-size:14px;font-weight:600;margin-top:8px;">
          Pay now →
        </a>
    """
    body = f"""
      <tr><td style="padding:32px;">
        <div style="display:flex;align-items:flex-start;justify-content:space-between;margin-bottom:8px;">
          <h1 style="margin:0;font-size:22px;font-weight:600;color:{_BRAND_DARK};">Invoice {invoice_no}</h1>
        </div>
        <div style="margin:8px 0 16px 0;">{status_chip}</div>
        <p style="margin:0 0 16px 0;color:{_MUTED};font-size:14px;line-height:1.6;">
          Hi {customer_name}, here's your invoice from {brand_name} dated <b style="color:{_BRAND_DARK};">{invoice_date}</b>.
          The PDF is attached for your records.
        </p>
        <table role="presentation" cellspacing="0" cellpadding="0" border="0" width="100%" style="margin:14px 0;">
          {rows}
          <tr><td style="padding:14px 0 0 0;color:{_BRAND_DARK};font-size:15px;font-weight:600;">Total</td>
              <td style="padding:14px 0 0 0;color:{_BRAND_GREEN};font-size:18px;font-weight:700;font-family:monospace;text-align:right;">₹{total:.2f}</td></tr>
        </table>
        {cta}
        <p style="margin:18px 0 0 0;color:{_MUTED};font-size:12px;line-height:1.6;">
          View / share / download the e-bill anytime: <br>
          <a href="{ebill_url}" style="color:{_BRAND_GREEN};font-family:monospace;font-size:11px;word-break:break-all;">{ebill_url}</a>
        </p>
      </td></tr>
    """
    return _wrap(body, brand_name=brand_name,
                 footer_lines=[f"Invoice #{invoice_no}",
                               "Questions? Reply to this email and our team will help."])
