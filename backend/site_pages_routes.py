"""Admin-controlled visibility for public marketing pages + health-check emails.

Single document in `db.site_settings` keyed by tenant_id holds a map:
  { "page_path": bool }

Default (no document): every page is enabled. Disabling a page hides its
nav link AND replaces the page body with a "coming soon" placeholder.

This module also runs a background loop that emails tenant admins:
  • immediately whenever any page is toggled (alert vs. info)
  • a daily 08:00 UTC summary if any pages are still hidden
"""
import asyncio
import logging
import os
from datetime import datetime, timezone
from typing import Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from core import db, require_roles, now_iso, audit

logger = logging.getLogger("site_pages")

public_router = APIRouter(prefix="/public/site-pages", tags=["site-pages-public"])
admin_router = APIRouter(prefix="/admin/site-pages", tags=["site-pages-admin"])

ADMIN_DEP = require_roles("superadmin", "admin")
DEFAULT_TENANT = os.environ.get("DEFAULT_TENANT_ID", "tenant_rescigo_default")

# ─────────────────────────────────────────────────────────────
# Canonical catalog of toggleable pages (display order = render order)
#
# ┌─────────────────── DEV GUIDE — SOURCE OF TRUTH ───────────────────┐
# │ Whenever you add a new PUBLIC / MARKETING page under              │
# │ /app/frontend/src/pages/marketing/ (or any public route in        │
# │ /app/frontend/src/App.js), append one line below. The presence of │
# │ the entry here is what makes the page appear in:                  │
# │   · Admin → Content Management (page visibility toggles)          │
# │   · Sidebar navigation editor (Menu Navigation)                   │
# │   · Public sitemap.xml generation                                 │
# │ Adding a new ADMIN module/submodule instead? Register it in       │
# │ /app/backend/custom_roles_routes.py::MODULES_CATALOG — that       │
# │ drives Staff Roles & Permission Management.                       │
# └───────────────────────────────────────────────────────────────────┘
# ─────────────────────────────────────────────────────────────
SITE_PAGES = [
    # Main
    {"path": "/",                    "label": "Home",                "group": "Main"},
    {"path": "/health",              "label": "Health Services",     "group": "Main"},
    {"path": "/hygiene",             "label": "Hygiene Services",    "group": "Main"},
    {"path": "/services",            "label": "All Services",        "group": "Main"},
    {"path": "/about",               "label": "About Us",            "group": "Main"},
    {"path": "/contact",             "label": "Contact",             "group": "Main"},
    {"path": "/careers",             "label": "Careers",             "group": "Main"},

    # Solutions
    {"path": "/for-government",      "label": "For Government",      "group": "Solutions"},
    {"path": "/for-companies",       "label": "For Companies",       "group": "Solutions"},
    {"path": "/for-healthcare",      "label": "For Healthcare",      "group": "Solutions"},
    {"path": "/training",            "label": "Training & Certification Academy", "group": "Solutions"},
    {"path": "/airq",                "label": "AirQ (Air Ambulance / Helipad)", "group": "Solutions"},
    {"path": "/amb-public",          "label": "Ambulance Public Portal", "group": "Solutions"},
    {"path": "/franchise",           "label": "Franchise Program",   "group": "Solutions"},
    {"path": "/government",          "label": "Government Portal (public)", "group": "Solutions"},

    # Resources
    {"path": "/newsroom",            "label": "Newsroom",            "group": "Resources"},
    {"path": "/white-papers",        "label": "White Papers",        "group": "Resources"},
    {"path": "/csr-sustainability",  "label": "CSR & Sustainability", "group": "Resources"},
    {"path": "/security-compliance", "label": "Security & Compliance", "group": "Resources"},
    {"path": "/investors",           "label": "Investor Relations",  "group": "Resources"},
    {"path": "/certificates",        "label": "Certificates",         "group": "Resources"},
    {"path": "/training/home",       "label": "Training Home",        "group": "Resources"},

    # Engagement
    {"path": "/game",                "label": "Segregation Challenge (Game)", "group": "Engagement"},
    {"path": "/sdg2030",             "label": "SDG 2030 Impact",     "group": "Engagement"},
    {"path": "/training/verify",     "label": "Certificate Verification", "group": "Engagement"},
    {"path": "/register",            "label": "Public Register",     "group": "Engagement"},
    {"path": "/quickpay",            "label": "QuickPay (public pay-link)", "group": "Engagement"},
    {"path": "/qr",                  "label": "QR Scanner (public)",  "group": "Engagement"},

    # Legal
    {"path": "/terms",               "label": "Terms of Service",    "group": "Legal"},
    {"path": "/refund",              "label": "Refund Policy",       "group": "Legal"},
    {"path": "/privacy",             "label": "Privacy Policy",      "group": "Legal"},
]
PATH_TO_LABEL = {p["path"]: p["label"] for p in SITE_PAGES}


async def _get_doc(tenant_id: str) -> dict:
    return await db.site_settings.find_one(
        {"tenant_id": tenant_id}, {"_id": 0},
    ) or {"tenant_id": tenant_id, "pages": {}}


def _resolve(doc_pages: Dict[str, object]) -> Dict[str, dict]:
    """Normalizes the per-page flag map.

    Historically each `pages.{path}` was a bare bool controlling BOTH the
    public route AND the nav-menu link. We've since split that into two
    independent flags:
      • page  — is the public page itself live?
      • menu  — should this page appear in the public nav menu?

    Legacy bool values are treated as "both flags equal this bool" so existing
    tenant docs continue to behave exactly as before until an admin re-toggles.
    """
    out: Dict[str, dict] = {}
    for p in SITE_PAGES:
        raw = doc_pages.get(p["path"])
        if isinstance(raw, bool):
            page_enabled = raw
            menu_enabled = raw
        elif isinstance(raw, dict):
            page_enabled = bool(raw.get("page", True))
            menu_enabled = bool(raw.get("menu", True))
        else:  # missing -> default ON for both
            page_enabled = True
            menu_enabled = True
        out[p["path"]] = {
            **p,
            "enabled": page_enabled,            # legacy alias = page visibility
            "menu_enabled": menu_enabled,
        }
    return out


async def _admin_recipients(tenant_id: str) -> list[str]:
    """Email addresses of all active superadmins/admins in the tenant."""
    rows = await db.users.find(
        {"tenant_id": tenant_id,
          "role": {"$in": ["superadmin", "admin"]},
          "is_active": {"$ne": False}},
        {"_id": 0, "email": 1},
    ).to_list(50)
    return [r["email"] for r in rows if r.get("email")]


def _summary_block(resolved: Dict[str, dict]) -> tuple[list[dict], list[dict]]:
    live = [p for p in resolved.values() if p["enabled"]]
    hidden = [p for p in resolved.values() if not p["enabled"]]
    return live, hidden


def _render_toggle_email(actor: str, label: str, path: str, enabled: bool,
                          live: list[dict], hidden: list[dict]) -> tuple[str, str]:
    from email_service import _wrap  # internal but stable
    color = "#2D5A27" if enabled else "#B12A1E"
    headline = "Page is back online" if enabled else "Page hidden from public site"
    icon = "✓" if enabled else "!"
    hidden_html = ""
    if hidden:
        hidden_html = (
            '<p style="margin:18px 0 6px 0;color:#5C5A55;font-size:12px;'
            'text-transform:uppercase;letter-spacing:0.18em;">'
            f'Currently hidden ({len(hidden)})</p>'
            '<ul style="margin:0;padding-left:18px;color:#1A1A1A;font-size:13px;">'
            + "".join(
                f'<li style="margin:0 0 3px 0;">{p["label"]} <span style="color:#8A8780;font-family:monospace;font-size:11px;">{p["path"]}</span></li>'
                for p in hidden
            )
            + "</ul>"
        )
    body = f"""
      <tr><td style="padding:28px 32px 8px 32px;">
        <div style="display:inline-block;padding:6px 12px;border-radius:999px;
                    background:{color}1A;color:{color};
                    font-size:11px;letter-spacing:0.22em;text-transform:uppercase;
                    font-weight:600;margin-bottom:18px;">
          {icon} Site Pages · {headline}
        </div>
        <h1 style="margin:0;font-size:22px;line-height:1.25;color:#1A1A1A;font-weight:600;">
          {label} <span style="color:{color};">is now {"live" if enabled else "hidden"}.</span>
        </h1>
        <p style="margin:14px 0 0 0;color:#5C5A55;font-size:14px;line-height:1.6;">
          Path: <span style="font-family:monospace;color:#1A1A1A;">{path}</span><br/>
          Toggled by: <strong>{actor}</strong> at {datetime.now(timezone.utc).strftime('%d %b %Y · %H:%M UTC')}.
        </p>
        <p style="margin:20px 0 0 0;color:#5C5A55;font-size:13px;line-height:1.6;">
          <strong>{len(live)}</strong> live · <strong>{len(hidden)}</strong> hidden across {len(live)+len(hidden)} total pages.
        </p>
        {hidden_html}
        <p style="margin:24px 0 0 0;">
          <a href="https://rescigo-master-panel.preview.emergentagent.com/admin/site-pages"
             style="display:inline-block;padding:10px 18px;background:#2D5A27;color:#fff;
                    border-radius:6px;text-decoration:none;font-size:13px;font-weight:600;">
            Open Site Pages Visibility
          </a>
        </p>
      </td></tr>
      <tr><td style="padding:0 32px 24px 32px;"></td></tr>
    """
    html = _wrap(body, brand_name="Site Pages Visibility",
                  footer_lines=[
                      "Automated alert · sent on every page toggle.",
                      "You're receiving this as an admin of this tenant.",
                  ])
    subject = (f"[Rescigo] {label} hidden from public site"
                if not enabled else
                f"[Rescigo] {label} is back online")
    return subject, html


def _render_daily_health_email(live: list[dict], hidden: list[dict]) -> tuple[str, str]:
    from email_service import _wrap
    if not hidden:
        body = f"""
          <tr><td style="padding:28px 32px 24px 32px;">
            <div style="display:inline-block;padding:6px 12px;border-radius:999px;
                        background:#2D5A271A;color:#2D5A27;
                        font-size:11px;letter-spacing:0.22em;text-transform:uppercase;
                        font-weight:600;margin-bottom:18px;">
              ✓ All systems live
            </div>
            <h1 style="margin:0;font-size:22px;color:#1A1A1A;font-weight:600;">
              Site is fully live.
            </h1>
            <p style="margin:14px 0 0 0;color:#5C5A55;font-size:14px;line-height:1.6;">
              All <strong>{len(live)}</strong> public pages are visible to visitors.
              No action needed today.
            </p>
          </td></tr>
        """
        subject = "[Rescigo] Site is fully live · daily health check"
    else:
        rows_html = "".join(
            f'<tr><td style="padding:6px 0;border-bottom:1px solid #F1EFE7;color:#1A1A1A;font-size:13px;">{p["label"]}</td>'
            f'<td style="padding:6px 0;border-bottom:1px solid #F1EFE7;color:#8A8780;font-family:monospace;font-size:11px;text-align:right;">{p["path"]}</td></tr>'
            for p in hidden
        )
        body = f"""
          <tr><td style="padding:28px 32px 24px 32px;">
            <div style="display:inline-block;padding:6px 12px;border-radius:999px;
                        background:#B12A1E1A;color:#B12A1E;
                        font-size:11px;letter-spacing:0.22em;text-transform:uppercase;
                        font-weight:600;margin-bottom:18px;">
              ! {len(hidden)} page{'s' if len(hidden) > 1 else ''} still hidden
            </div>
            <h1 style="margin:0;font-size:22px;color:#1A1A1A;font-weight:600;">
              Daily site health check.
            </h1>
            <p style="margin:14px 0 0 0;color:#5C5A55;font-size:14px;line-height:1.6;">
              <strong>{len(live)}</strong> pages live · <strong style="color:#B12A1E;">{len(hidden)}</strong> hidden.
              Hidden pages serve a "coming soon" placeholder to visitors — review whether that's intentional.
            </p>
            <table cellspacing="0" cellpadding="0" style="margin-top:16px;width:100%;">
              {rows_html}
            </table>
            <p style="margin:22px 0 0 0;">
              <a href="https://rescigo-master-panel.preview.emergentagent.com/admin/site-pages"
                 style="display:inline-block;padding:10px 18px;background:#2D5A27;color:#fff;
                        border-radius:6px;text-decoration:none;font-size:13px;font-weight:600;">
                Review Site Pages Visibility
              </a>
            </p>
          </td></tr>
        """
        subject = (f"[Rescigo] Daily health check · "
                    f"{len(hidden)} page{'s' if len(hidden) > 1 else ''} hidden")
    html = _wrap(body, brand_name="Daily Site Health Check",
                  footer_lines=[
                      "Sent every morning at 08:00 UTC.",
                      "You're receiving this as an admin of this tenant.",
                  ])
    return subject, html


# ============================================================
# Toggle-alert batching (iter 239c)
#
# Previously every PUT /toggle fired one Resend email per path. A bulk
# admin edit of 10 pages → 10 emails × 3 recipients each = 30 Resend
# credits in seconds. We now coalesce toggle alerts: the first flip in
# a tenant starts a 90-second window, additional flips in that window
# get appended to a shared buffer, and the whole batch is sent as ONE
# consolidated email when the window closes.
# ============================================================
_TOGGLE_BATCH_WINDOW_SECONDS = int(
    os.environ.get("SITE_PAGES_TOGGLE_BATCH_SECONDS", "90"))
_toggle_batches: dict[str, dict] = {}       # tenant_id -> {actor, flips, task}


async def _flush_toggle_batch(tenant_id: str) -> None:
    batch = _toggle_batches.pop(tenant_id, None)
    if not batch or not batch.get("flips"):
        return
    try:
        from email_service import send_email
        recipients = await _admin_recipients(tenant_id)
        if not recipients:
            return
        doc = await _get_doc(tenant_id)
        resolved = _resolve(doc.get("pages") or {})
        live, hidden = _summary_block(resolved)
        subject, html = _render_batch_toggle_email(
            batch["actor"], batch["flips"], live, hidden,
        )
        await send_email(
            to=recipients, subject=subject, html=html,
            template_kind="site_pages.toggle",
            tenant_id=tenant_id,
            tags=[{"name": "category", "value": "site-pages"},
                   {"name": "kind",     "value": "toggle-batch"}],
        )
    except Exception as e:  # noqa: BLE001
        logger.warning(f"toggle batch flush failed: {e}")


async def _queue_toggle_alert(tenant_id: str, actor: str,
                                 path: str, enabled: bool):
    """Append this flip to the tenant's batch; schedule a flush if first."""
    label = PATH_TO_LABEL.get(path, path)
    batch = _toggle_batches.get(tenant_id)
    if batch is None:
        batch = {"actor": actor, "flips": [], "task": None}
        _toggle_batches[tenant_id] = batch
    # The last actor to flip "wins" the From line — mirrors Slack bulk ops.
    batch["actor"] = actor
    batch["flips"].append({"path": path, "label": label, "enabled": enabled,
                              "at": now_iso()})
    if batch["task"] is None:
        async def _delayed():
            await asyncio.sleep(_TOGGLE_BATCH_WINDOW_SECONDS)
            await _flush_toggle_batch(tenant_id)
        batch["task"] = asyncio.create_task(_delayed())


def _render_batch_toggle_email(actor: str, flips: list[dict],
                                   live: list[dict], hidden: list[dict]
                                  ) -> tuple[str, str]:
    """One email summarising N page flips. Replaces N × per-flip emails."""
    from email_service import _wrap
    now_hidden = sum(1 for f in flips if not f["enabled"])
    now_live   = sum(1 for f in flips if f["enabled"])
    if len(flips) == 1:  # fall back to single-flip style for N=1
        f = flips[0]
        return _render_toggle_email(actor, f["label"], f["path"],
                                        f["enabled"], live, hidden)
    rows = "".join(
        f'<tr>'
        f'<td style="padding:6px 0;border-bottom:1px solid #F1EFE7;color:#1A1A1A;font-size:13px;">'
        f'  <span style="color:{"#2D5A27" if f["enabled"] else "#B12A1E"};font-weight:600;">'
        f'    {"● live" if f["enabled"] else "○ hidden"}'
        f'  </span>'
        f'  &nbsp; {f["label"]}'
        f'</td>'
        f'<td style="padding:6px 0;border-bottom:1px solid #F1EFE7;color:#8A8780;font-family:monospace;font-size:11px;text-align:right;">{f["path"]}</td>'
        f'</tr>'
        for f in flips
    )
    body = f"""
      <tr><td style="padding:28px 32px 8px 32px;">
        <div style="display:inline-block;padding:6px 12px;border-radius:999px;
                    background:#0A25401A;color:#0A2540;
                    font-size:11px;letter-spacing:0.22em;text-transform:uppercase;
                    font-weight:600;margin-bottom:18px;">
          Site Pages · {len(flips)} changes in {_TOGGLE_BATCH_WINDOW_SECONDS}s
        </div>
        <h1 style="margin:0;font-size:22px;line-height:1.25;color:#1A1A1A;font-weight:600;">
          {now_live} back online · {now_hidden} hidden
        </h1>
        <p style="margin:14px 0 0 0;color:#5C5A55;font-size:14px;line-height:1.6;">
          Toggled by: <strong>{actor}</strong>.
        </p>
        <table cellspacing="0" cellpadding="0" style="margin-top:16px;width:100%;">
          {rows}
        </table>
        <p style="margin:20px 0 0 0;color:#5C5A55;font-size:13px;line-height:1.6;">
          <strong>{len(live)}</strong> live · <strong>{len(hidden)}</strong> hidden across {len(live)+len(hidden)} total pages.
        </p>
      </td></tr>
    """
    html = _wrap(body, brand_name="Site Pages Visibility",
                  footer_lines=[
                      f"Batched update · {len(flips)} toggles merged into one email to protect your email quota.",
                  ])
    subject = f"[Rescigo] {len(flips)} page toggles · {now_live} live / {now_hidden} hidden"
    return subject, html


async def _send_toggle_alert(tenant_id: str, actor: str, path: str,
                                enabled: bool):
    try:
        from email_service import send_email
        recipients = await _admin_recipients(tenant_id)
        if not recipients:
            return
        doc = await _get_doc(tenant_id)
        resolved = _resolve(doc.get("pages") or {})
        live, hidden = _summary_block(resolved)
        label = PATH_TO_LABEL.get(path, path)
        subject, html = _render_toggle_email(
            actor, label, path, enabled, live, hidden,
        )
        await send_email(
            to=recipients, subject=subject, html=html,
            template_kind="site_pages.toggle",
            tenant_id=tenant_id,
            related_kind="site-page", related_id=path,
            tags=[{"name": "category", "value": "site-pages"},
                   {"name": "kind",     "value": "toggle"}],
        )
    except Exception as e:  # noqa: BLE001
        logger.warning(f"site-page toggle alert failed: {e}")


async def _send_daily_health_check(tenant_id: str):
    try:
        from email_service import send_email
        recipients = await _admin_recipients(tenant_id)
        if not recipients:
            return
        doc = await _get_doc(tenant_id)
        resolved = _resolve(doc.get("pages") or {})
        live, hidden = _summary_block(resolved)
        subject, html = _render_daily_health_email(live, hidden)
        await send_email(
            to=recipients, subject=subject, html=html,
            template_kind="site_pages.daily_health",
            tenant_id=tenant_id,
            tags=[{"name": "category", "value": "site-pages"},
                   {"name": "kind",     "value": "daily-health"}],
        )
        await db.site_settings.update_one(
            {"tenant_id": tenant_id},
            {"$set": {"last_health_check_at": now_iso(),
                       "last_health_check_live": len(live),
                       "last_health_check_hidden": len(hidden)}},
            upsert=True,
        )
        logger.info(
            f"site-pages daily health check sent to {len(recipients)} admin(s) "
            f"({len(live)} live · {len(hidden)} hidden) for tenant {tenant_id}"
        )
    except Exception as e:  # noqa: BLE001
        logger.warning(f"site-pages daily health check failed: {e}")


# ----------- Public ----------- (no auth — used by the public nav)
@public_router.get("")
async def public_site_pages():
    doc = await _get_doc(DEFAULT_TENANT)
    pages = _resolve(doc.get("pages") or {})
    home_path = doc.get("home_path") or "/"
    # Guard: home_path must be an enabled Main-group page, else fall back to "/"
    main_paths = {p["path"] for p in SITE_PAGES if p["group"] == "Main"}
    if home_path not in main_paths or not pages.get(home_path, {}).get("enabled", True):
        home_path = "/"
    # Returns {path: {page: bool, menu: bool}} for each configured route.
    return {
        "pages": {p: {"page": v["enabled"], "menu": v["menu_enabled"]}
                   for p, v in pages.items()},
        "home_path": home_path,
    }


# ----------- Admin -----------
@admin_router.get("")
async def admin_list_site_pages(user: dict = Depends(ADMIN_DEP)):
    doc = await _get_doc(user["tenant_id"])
    pages = list(_resolve(doc.get("pages") or {}).values())
    return {
        "pages": pages,
        "last_health_check_at": doc.get("last_health_check_at"),
        "home_path": doc.get("home_path") or "/",
    }


class SetHomeIn(BaseModel):
    path: str


@admin_router.put("/set-home")
async def set_home_page(body: SetHomeIn, user: dict = Depends(ADMIN_DEP)):
    """Choose which Main-group page renders at "/". If any Main page other than
    "/" is picked, unauthenticated visits to "/" get redirected there."""
    main_paths = {p["path"] for p in SITE_PAGES if p["group"] == "Main"}
    if body.path not in main_paths:
        raise HTTPException(400, "Home path must be a Main-group page")
    await db.site_settings.update_one(
        {"tenant_id": user["tenant_id"]},
        {"$set": {"home_path": body.path,
                   "updated_at": now_iso(),
                   "updated_by_id": user["id"]}},
        upsert=True,
    )
    await audit(user["tenant_id"], user["id"], "site-page.set-home", body.path)
    return {"ok": True, "home_path": body.path}


class ToggleIn(BaseModel):
    path: str
    # Either/both may be supplied. Omitted fields keep their current value.
    enabled: Optional[bool] = None        # controls public page visibility
    menu_enabled: Optional[bool] = None   # controls nav-menu link visibility


@admin_router.put("/toggle")
async def toggle_site_page(body: ToggleIn, user: dict = Depends(ADMIN_DEP)):
    if body.path not in {p["path"] for p in SITE_PAGES}:
        raise HTTPException(400, "Unknown page path")
    if body.enabled is None and body.menu_enabled is None:
        raise HTTPException(400, "Provide `enabled` and/or `menu_enabled`")
    # Read current value so we can migrate legacy bool -> {page, menu} dict
    # atomically on first write of either flag.
    doc = await _get_doc(user["tenant_id"])
    raw = (doc.get("pages") or {}).get(body.path)
    if isinstance(raw, bool):
        curr = {"page": raw, "menu": raw}
    elif isinstance(raw, dict):
        curr = {"page": bool(raw.get("page", True)),
                 "menu": bool(raw.get("menu", True))}
    else:
        curr = {"page": True, "menu": True}
    prev_page = curr["page"]
    if body.enabled is not None:
        curr["page"] = body.enabled
    if body.menu_enabled is not None:
        curr["menu"] = body.menu_enabled
    await db.site_settings.update_one(
        {"tenant_id": user["tenant_id"]},
        {"$set": {f"pages.{body.path}": curr,
                   "updated_at": now_iso(),
                   "updated_by_id": user["id"]}},
        upsert=True,
    )
    await audit(user["tenant_id"], user["id"], "site-page.toggle", body.path,
                meta={"page": curr["page"], "menu": curr["menu"],
                       "changed_page": body.enabled is not None,
                       "changed_menu": body.menu_enabled is not None})
    # Toggle-alert email is BATCHED (iter 239c) — the first flip starts a
    # 90-second window; all subsequent flips in that window merge into one
    # consolidated email. Prevents bulk-admin edits from burning Resend
    # credits (previously 10 flips → 30 Resend credits across recipients).
    if body.enabled is not None and prev_page != curr["page"]:
        try:
            actor = user.get("name") or user.get("email") or user.get("id")
            await _queue_toggle_alert(user["tenant_id"], actor,
                                           body.path, body.enabled)
        except Exception as e:  # noqa: BLE001
            logger.warning(f"toggle alert dispatch failed: {e}")
    return {"ok": True, "path": body.path,
             "enabled": curr["page"],
             "menu_enabled": curr["menu"]}


@admin_router.post("/health-check/run")
async def run_health_check_now(user: dict = Depends(ADMIN_DEP)):
    """Manually fire the daily health-check email (useful for testing)."""
    await _send_daily_health_check(user["tenant_id"])
    return {"ok": True}


# ============================================================
# Background loop · daily site-health email at 08:00 UTC
# ============================================================
HEALTH_CHECK_HOUR_UTC = int(os.environ.get("SITE_HEALTH_CHECK_HOUR_UTC", "8"))
_HEALTH_TASK = None


async def _health_loop():
    """Wakes every 30 minutes; once the UTC hour matches HEALTH_CHECK_HOUR_UTC
    AND we haven't sent in the last 23h for a tenant, fire the daily summary."""
    while True:
        try:
            now = datetime.now(timezone.utc)
            if now.hour == HEALTH_CHECK_HOUR_UTC:
                tenants = await db.tenants.find(
                    {}, {"_id": 0, "id": 1}).to_list(500)
                for t in tenants:
                    tid = t["id"]
                    doc = await db.site_settings.find_one(
                        {"tenant_id": tid},
                        {"_id": 0, "last_health_check_at": 1}) or {}
                    last = doc.get("last_health_check_at") or ""
                    skip = False
                    if last:
                        try:
                            last_dt = datetime.fromisoformat(
                                last.replace("Z", "+00:00"))
                            if (now - last_dt).total_seconds() < 23 * 3600:
                                skip = True
                        except Exception:  # noqa: BLE001
                            pass
                    if not skip:
                        await _send_daily_health_check(tid)
        except Exception as e:  # noqa: BLE001
            logger.warning(f"site-pages health loop iteration failed: {e}")
        await asyncio.sleep(30 * 60)  # 30 min


def start_health_loop():
    global _HEALTH_TASK
    if _HEALTH_TASK is None or _HEALTH_TASK.done():
        _HEALTH_TASK = asyncio.create_task(_health_loop())
