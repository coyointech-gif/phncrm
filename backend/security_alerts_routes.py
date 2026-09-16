"""Iter 237 · Security Alerts.

Two feeds:

1. **Suspicious URL probes** — bots scanning for /admin, /wp-admin,
   /phpmyadmin, /.env, etc. Captured by an ASGI middleware that
   short-circuits the request with a 404 and logs the hit.
2. **New-device /adentry visits** — first-time device+IP combos hitting
   the admin sign-in surface. Beacon fired by the frontend on mount.

Both feeds share the `security_alerts` collection.
"""
from __future__ import annotations

import hashlib
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.middleware.base import BaseHTTPMiddleware

from core import (
    db, new_id, now_iso, require_roles,
    ROLE_SUPERADMIN, ROLE_ADMIN,
)

logger = logging.getLogger("security")

router = APIRouter(prefix="/security", tags=["security"])
public_router = APIRouter(prefix="/security", tags=["security-public"])

SUPERADMIN_DEP = require_roles(ROLE_SUPERADMIN, ROLE_ADMIN)

# ---------------------------------------------------------------------
# Suspicious URL matcher — bot probes we want to catch and jail.
# ---------------------------------------------------------------------
SUSPICIOUS_PATTERNS = [
    r"^/wp-admin(?:/|$)", r"^/wp-login\.php$", r"^/wpadmin(?:/|$)",
    r"^/wordpress(?:/|$)", r"^/wp/",
    r"^/administrator(?:/|$)", r"^/administrat(?:or|e)/",
    r"^/phpmyadmin(?:/|$)", r"^/pma(?:/|$)", r"^/mysql(?:/|$)",
    r"^/\.env(?:\..*)?$", r"^/\.git(?:/|$)", r"^/\.aws(?:/|$)",
    r"^/config\.(?:php|json|yml|yaml)$",
    r"^/backup(?:/|$|\.sql)", r"^/dump\.sql$",
    r"^/setup\.php$", r"^/install\.php$", r"^/xmlrpc\.php$",
    r"^/manager(?:/|$)",
    r"^/vendor/phpunit/",
    r"^/cgi-bin/",
    r"^/actuator(?:/|$)",
    r"^/HNAP1/",
    r"^/boaform/",
    r"^/superadmin(?:/|$)",
    # Common admin-path guesses (root only — /api/admin/* is legit)
    r"^/admin(?:/|$)",
    r"^/admin\.php$", r"^/admin/login\.php$",
    r"^/adminpanel(?:/|$)", r"^/admincp(?:/|$)",
]
_SUSPICIOUS_RE = re.compile("|".join(SUSPICIOUS_PATTERNS), re.IGNORECASE)

# Legitimate paths that partially match but must never be flagged.
SAFE_PREFIXES = ("/adentry", "/admin-",)

# Backend routes under /api/* are legitimate framework endpoints, but
# probes still guess /api/wp-admin, /api/.env, etc. We strip the /api
# prefix before matching so both /wp-admin AND /api/wp-admin are caught.


def _match_suspicious(path: str) -> Optional[str]:
    """Return the matched pattern if path is suspicious, else None."""
    if not path:
        return None
    check = path[4:] if path.startswith("/api/") else path
    if any(check.startswith(p) for p in SAFE_PREFIXES):
        return None
    # Guard the real admin CRUD endpoints under /api/admin/*
    if path.startswith("/api/admin/") or path.startswith("/api/admins/"):
        return None
    m = _SUSPICIOUS_RE.match(check)
    if m:
        return m.group(0)
    return None


def _client_ip_from_headers(headers) -> str:
    xff = headers.get("x-forwarded-for")
    if xff:
        return xff.split(",")[0].strip()
    xri = headers.get("x-real-ip")
    if xri:
        return xri.strip()
    return "?"


async def _log_probe(*, ip: str, ua: str, path: str, method: str,
                       referer: str, pattern: str) -> None:
    doc = {
        "id": new_id(),
        "kind": "probe",
        "path": path[:200],
        "method": method,
        "pattern": pattern,
        "ip": ip,
        "user_agent": ua[:250],
        "referer": referer[:250],
        "at": now_iso(),
    }
    try:
        await db.security_alerts.insert_one(doc)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"security probe log failed: {e}")


class SecurityMiddleware(BaseHTTPMiddleware):
    """Intercepts requests before routing.

    For suspicious paths: log + return 404 (never reveal that we know it's
    a probe). For legitimate paths: pass through untouched.
    """

    async def dispatch(self, request: Request, call_next):
        try:
            path = request.url.path
            pattern = _match_suspicious(path)
            if pattern:
                ua = request.headers.get("user-agent", "")
                referer = request.headers.get("referer", "")
                ip = _client_ip_from_headers(request.headers)
                await _log_probe(ip=ip, ua=ua, path=path,
                                    method=request.method,
                                    referer=referer, pattern=pattern)
                return JSONResponse(
                    {"detail": "Not Found"}, status_code=404,
                )
        except Exception as e:  # noqa: BLE001
            logger.warning(f"security middleware error: {e}")
        return await call_next(request)


# ---------------------------------------------------------------------
# Adentry visit beacon (public — fired from the sign-in page on mount).
# ---------------------------------------------------------------------
class ProbeBeaconIn(BaseModel):
    path: str
    referrer: Optional[str] = None


@public_router.post("/probe-beacon")
async def probe_beacon(body: ProbeBeaconIn, request: Request):
    """Fired by the React catch-all 404 route. If the visited path
    matches a suspicious pattern we log it (with browser IP + UA).
    Legit typos are silently ignored."""
    pattern = _match_suspicious(body.path or "")
    if not pattern:
        return {"ok": True, "logged": False}
    ip = _client_ip_from_headers(request.headers)
    ua = request.headers.get("user-agent", "")
    await _log_probe(ip=ip, ua=ua, path=body.path,
                       method="GET", referer=body.referrer or "",
                       pattern=pattern)
    return {"ok": True, "logged": True, "pattern": pattern}


# ---------------------------------------------------------------------
# Adentry visit beacon (public — fired from the sign-in page on mount).
# ---------------------------------------------------------------------
class AdentryBeaconIn(BaseModel):
    fingerprint: str    # sha-256-ish client-computed hash
    screen: Optional[str] = None
    tz: Optional[str] = None
    lang: Optional[str] = None
    platform: Optional[str] = None
    referrer: Optional[str] = None


@public_router.post("/adentry-visit")
async def adentry_visit(body: AdentryBeaconIn, request: Request):
    """Log every /adentry mount. First occurrence per (ip + fingerprint)
    counts as a new-device visit; subsequent ones are treated as
    revisits and only bump a counter."""
    ip = _client_ip_from_headers(request.headers)
    ua = request.headers.get("user-agent", "")
    # Combined key so distinct IPs on the same browser aren't merged.
    combo_hash = hashlib.sha256(
        f"{ip}|{body.fingerprint}".encode()).hexdigest()[:16]
    existing = await db.security_alerts.find_one(
        {"kind": "adentry_visit", "combo_hash": combo_hash},
        {"_id": 0, "id": 1, "visits": 1},
    )
    now = now_iso()
    if existing:
        await db.security_alerts.update_one(
            {"id": existing["id"]},
            {"$inc": {"visits": 1},
              "$set": {"last_seen_at": now, "last_ua": ua[:250]}},
        )
        return {"ok": True, "new_device": False,
                 "visits": existing.get("visits", 1) + 1}
    doc = {
        "id": new_id(),
        "kind": "adentry_visit",
        "combo_hash": combo_hash,
        "fingerprint": body.fingerprint[:80],
        "ip": ip,
        "user_agent": ua[:250],
        "screen": (body.screen or "")[:60],
        "tz": (body.tz or "")[:60],
        "lang": (body.lang or "")[:40],
        "platform": (body.platform or "")[:40],
        "referrer": (body.referrer or "")[:200],
        "visits": 1,
        "first_seen_at": now,
        "last_seen_at": now,
        "at": now,
    }
    try:
        await db.security_alerts.insert_one(doc)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"adentry beacon log failed: {e}")
    return {"ok": True, "new_device": True, "visits": 1}


# ---------------------------------------------------------------------
# Admin surface — list alerts for the Security Alerts tab
# ---------------------------------------------------------------------
@router.get("/alerts")
async def list_alerts(
    kind: Optional[str] = None,      # "probe" | "adentry_visit" | None
    days: int = 30,
    limit: int = 300,
    only_new_devices: bool = False,
    user: dict = Depends(SUPERADMIN_DEP),
):
    since = (datetime.now(timezone.utc)
              - timedelta(days=max(1, min(days, 365)))).isoformat()
    q: dict = {"at": {"$gte": since}}
    if kind: q["kind"] = kind
    if only_new_devices and (not kind or kind == "adentry_visit"):
        q["kind"] = "adentry_visit"
        q["visits"] = 1
    rows = await db.security_alerts.find(q, {"_id": 0}) \
        .sort("at", -1).to_list(min(max(limit, 1), 2000))

    # Summary counters
    total_probes = await db.security_alerts.count_documents(
        {"kind": "probe", "at": {"$gte": since}})
    total_visits = await db.security_alerts.count_documents(
        {"kind": "adentry_visit", "at": {"$gte": since}})
    new_devices = await db.security_alerts.count_documents(
        {"kind": "adentry_visit", "at": {"$gte": since}, "visits": 1})

    # Top offending IPs (probes)
    pipe_ip = [
        {"$match": {"kind": "probe", "at": {"$gte": since}}},
        {"$group": {"_id": "$ip", "hits": {"$sum": 1},
                     "last": {"$max": "$at"},
                     "paths": {"$addToSet": "$path"}}},
        {"$sort": {"hits": -1}},
        {"$limit": 10},
    ]
    top_ips = [
        {"ip": r["_id"], "hits": r["hits"], "last": r.get("last"),
          "paths_sample": (r.get("paths") or [])[:5]}
        async for r in db.security_alerts.aggregate(pipe_ip)
    ]

    # Top targeted paths
    pipe_path = [
        {"$match": {"kind": "probe", "at": {"$gte": since}}},
        {"$group": {"_id": "$path", "hits": {"$sum": 1}}},
        {"$sort": {"hits": -1}},
        {"$limit": 10},
    ]
    top_paths = [
        {"path": r["_id"], "hits": r["hits"]}
        async for r in db.security_alerts.aggregate(pipe_path)
    ]

    return {
        "days": days,
        "totals": {
            "probes": total_probes,
            "adentry_visits": total_visits,
            "new_devices": new_devices,
        },
        "top_ips": top_ips,
        "top_paths": top_paths,
        "rows": rows,
        "returned": len(rows),
    }


async def seed_security_indexes() -> None:
    try:
        await db.security_alerts.create_index([("kind", 1), ("at", -1)])
        await db.security_alerts.create_index([("ip", 1), ("at", -1)])
        await db.security_alerts.create_index(
            [("kind", 1), ("combo_hash", 1)])
    except Exception as e:  # noqa: BLE001
        logger.warning(f"security_alerts index setup skipped: {e}")
