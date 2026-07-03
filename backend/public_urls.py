"""Single source of truth for the public-facing login URL we put in
account-creation / welcome emails.

We **never** want the preview emergent domain (or any other internal URL)
ending up in an email a user clicks on. The resolver:

  1. Tenant `branding.public_app_url` — but ONLY if it's not an emergent
     preview URL.
  2. env `PUBLIC_APP_URL` — same filter.
  3. Hard-coded fallback: `https://www.rescigo.in`.

Each role gets its own login path so courier-staff don't land on the
admin page, customers don't see the gov portal, etc.
"""
import os
import logging
from typing import Optional

from core import db

logger = logging.getLogger("public_urls")

# Hard-coded production domain — the ONLY fallback we ever email out.
PRODUCTION_BASE_URL = "https://www.rescigo.in"

# Any URL containing one of these substrings is rejected and the resolver
# moves on to the next tier. Emails must never carry a preview link.
_DISALLOWED_HOST_FRAGMENTS = (
    "preview.emergentagent.com",
    "emergentagent.com",
    "emergent.host",             # emergent hosted preview / staging domain
    "localhost",
    "127.0.0.1",
)

# role → login path on the public app
LOGIN_PATH_BY_ROLE = {
    # Admin console — we route via the /work login and never leak the
    # internal /adentry path in any outbound email.
    "superadmin":          "/work",
    "admin":               "/work",
    "manager":             "/work",
    "office_staff":        "/work",
    "office":              "/work",
    "office_new":          "/work",
    "hr":                  "/work",
    "service_coordinator": "/work",

    # Public portals
    "govt":           "/gov/login",
    "customer":       "/me/login",
    "partner":        "/partner/login",         # training partner-user
    "service_partner": "/service-partner/login",
    "staff":          "/staff-app/login",        # field staff
    "courier":        "/delivery-app/login",
}


def _is_safe(url: Optional[str]) -> bool:
    if not url or not url.strip():
        return False
    low = url.strip().lower()
    return not any(frag in low for frag in _DISALLOWED_HOST_FRAGMENTS)


async def production_base_url(tenant_id: Optional[str] = None) -> str:
    """Resolve the safe public base URL for emails. Never returns a
    preview/internal URL."""
    # 1. Tenant branding
    if tenant_id:
        try:
            b = await db.branding.find_one(
                {"tenant_id": tenant_id},
                {"_id": 0, "public_app_url": 1},
            )
            url = (b or {}).get("public_app_url", "")
            if _is_safe(url):
                return url.rstrip("/")
        except Exception:
            logger.exception("branding lookup failed")
    # 2. Env override
    env_url = os.environ.get("PUBLIC_APP_URL", "")
    if _is_safe(env_url):
        return env_url.rstrip("/")
    # 3. Hard-coded production
    return PRODUCTION_BASE_URL


async def login_url_for_role(role: str, tenant_id: Optional[str] = None) -> str:
    """Returns the absolute login URL on the production domain for the
    given role. Unknown roles fall through to `/work` (public admin
    console login) — we never expose the internal `/adentry` path in
    outbound emails."""
    base = await production_base_url(tenant_id)
    path = LOGIN_PATH_BY_ROLE.get(role, "/work")
    return f"{base}{path}"
