"""Scoped data-reset utility (TEMP — remove before final production deploy).

Lets a superadmin wipe selected operational data for the current tenant
without nuking auth / tenants / master config. Designed for pre-deployment
QA — the UI surfaces it under Administration → Data Reset.

Hard-protected scopes (NEVER deleted by this endpoint):
  • users (auth accounts)
  • tenants (multi-tenant config)
  • franchises
  • settings / tenant settings
  • locations of type=state|district|lsgd (geographic spine)

Selectable scopes (each one wipes a coherent slice of data):
  • customers      → customers, customer_notes, customer_id_sequences,
                     reward_wallet (embedded), reward_ledger, reward_payouts,
                     referrals, partner_referrals, partner_payouts,
                     partner_ledger, partners
  • invoices       → invoices, transactions, payouts, payment_links
  • service_requests → service_requests + their counters
  • tasks          → tasks, route_jobs, route_job_sequences
  • qr_bags        → qr_bags
  • complaints     → tickets, ticket_sequence
  • staff_sessions → user_duty_sessions, staff_duty_sessions, attendance,
                     activity_logs
  • wards          → locations(type=ward), health_zone_wards mappings
  • health_zones   → health_zones, health_zone_wards
  • audit          → audit
  • otps           → otps
"""
from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from core import (
    db, audit, require_roles, ROLE_SUPERADMIN,
)

router = APIRouter(prefix="/admin/data-reset", tags=["admin-data-reset"])

# Per-scope collection wipe map. Each value is a list of either:
#   - "collection_name" (wipe entire tenant scope)
#   - ("collection_name", extra_filter_dict) (wipe with extra match)
SCOPES: dict[str, list] = {
    "customers": [
        "customers", "customer_notes", "customer_id_sequences",
        "reward_ledger", "reward_payouts", "referrals",
        "partner_referrals", "partner_payouts", "partner_ledger",
        "partners",
    ],
    "invoices": [
        "invoices", "transactions", "payouts", "payment_links",
        "invoice_sequences",
    ],
    "service_requests": ["service_requests", "service_request_sequences",
                          "counters"],
    "tasks": ["tasks", "route_jobs", "route_job_sequences"],
    "qr_bags": [
        # Iter 87 — full QR-lifecycle wipe so a superadmin can restart
        # QR testing from a clean slate without leaving orphan batches,
        # DCs or bag requests lingering.
        "qr_bags", "qr_bag_batches",
        "delivery_challans", "delivery_scans",
        "bag_requests",
        "qr_scans", "qr_batch_audit",
    ],
    "complaints": ["tickets", "ticket_sequence"],
    "staff_sessions": [
        "user_duty_sessions", "staff_duty_sessions",
        "attendance", "activity_logs",
    ],
    "wards": [
        ("locations", {"type": "ward"}),
        "health_zone_wards",
    ],
    "health_zones": ["health_zones", "health_zone_wards",
                      "collection_schedules"],
    "audit": ["audit"],
    "otps": ["otps"],
    "pickup_requests": ["pickup_requests"],
    "alerts": ["alerts"],
    "certificates": ["certificates"],
}

# Scope ordering — within "all", we wipe child data BEFORE wards/zones so we
# don't leave dangling foreign keys briefly visible in the UI.
ALL_ORDER = [
    "audit", "otps", "pickup_requests", "alerts", "certificates",
    "qr_bags", "complaints", "staff_sessions",
    "tasks", "service_requests",
    "invoices", "customers",
    "wards", "health_zones",
]


class DataResetIn(BaseModel):
    """Body for the data-reset endpoint."""
    scopes: List[str] = Field(default_factory=list,
        description="List of scope names to wipe. Use 'all' to wipe every "
                     "selectable scope.")
    confirm: str = Field(...,
        description="Must equal the literal string 'RESET' (uppercase).")
    # Iter 178 — mandatory danger-zone double verification.
    challenge_id: str = Field(min_length=1,
        description="Returned by POST /api/admin/danger/request-otp")
    otp: str = Field(min_length=1,
        description="6-digit code emailed to the superadmin")


class DataResetSummaryOut(BaseModel):
    deleted: dict
    scopes: List[str]


@router.get("/scopes")
async def list_scopes(user: dict = Depends(require_roles(ROLE_SUPERADMIN))):
    """Return the selectable scopes with current document counts so the UI
    can preview what will be wiped."""
    tid = user["tenant_id"]
    out = []
    for scope, targets in SCOPES.items():
        total = 0
        for t in targets:
            if isinstance(t, tuple):
                col, extra = t
                q = {"tenant_id": tid, **extra}
            else:
                col, q = t, {"tenant_id": tid}
            try:
                total += await db[col].count_documents(q)
            except Exception:
                pass
        out.append({"scope": scope, "current_count": total,
                     "collections": [t if isinstance(t, str) else t[0]
                                       for t in targets]})
    return {"scopes": out}


@router.post("")
async def reset_data(body: DataResetIn,
                      user: dict = Depends(require_roles(ROLE_SUPERADMIN))):
    """Wipe selected data scopes for the current tenant. Superadmin-only.
    Requires `confirm == "RESET"`. Returns per-collection deletion counts.
    """
    if body.confirm != "RESET":
        raise HTTPException(400, "Confirm phrase must be exactly 'RESET'.")
    if not body.scopes:
        raise HTTPException(400, "At least one scope required.")
    # Iter 178 — verify the double-factor challenge before any wipe.
    from danger_zone_routes import verify_danger_challenge
    await verify_danger_challenge(body.challenge_id, body.otp, user,
                                   action="data_reset")

    tid = user["tenant_id"]
    if "all" in body.scopes:
        wipe_scopes = ALL_ORDER
    else:
        wipe_scopes = [s for s in body.scopes if s in SCOPES]
        if not wipe_scopes:
            raise HTTPException(
                400, f"No valid scopes. Valid: {sorted(SCOPES.keys())}")

    deleted: dict = {}
    for scope in wipe_scopes:
        targets = SCOPES.get(scope, [])
        for t in targets:
            if isinstance(t, tuple):
                col, extra = t
                q = {"tenant_id": tid, **extra}
            else:
                col, q = t, {"tenant_id": tid}
            try:
                res = await db[col].delete_many(q)
                if res.deleted_count:
                    deleted[col] = deleted.get(col, 0) + res.deleted_count
            except Exception as e:
                deleted[f"{col} (error)"] = str(e)

    # Cleanup: clear `zone_id` / `ward_id` references on any *retained* docs
    # so they don't render dangling badges. (Customers retained = scope NOT
    # in body.scopes; we only need this when wards/zones are wiped but
    # customers are not.)
    if ("wards" in wipe_scopes or "health_zones" in wipe_scopes) \
            and "customers" not in wipe_scopes:
        await db.customers.update_many(
            {"tenant_id": tid},
            {"$set": {"ward_id": None, "zone_id": None}},
        )
        deleted["customers (refs cleared)"] = "ward_id+zone_id nulled"

    await audit(tid, user["id"], "admin.data_reset", "tenant",
                meta={"scopes": wipe_scopes, "deleted": deleted})
    return {"scopes": wipe_scopes, "deleted": deleted}
