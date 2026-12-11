"""Customer Management: list, create, verify, detail, register (public).

Iter-15 — Duplicate Detection + Verification Queue.
 - All new customers land in `status = "pending_verification"`.
 - Hard duplicate (phone) is blocked at the DB level (unique index on
   tenant_id + phone_normalized) and defensively at API layer.
 - Soft duplicate (email match / name similarity in same ward) is flagged
   via `duplicate_flag` on the customer doc but does NOT block.
 - Activation only through `POST /customers/{id}/verify` → status "active".
 - Merge endpoint absorbs duplicate into target and marks source "rejected".
"""
from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile, File, Body
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, EmailStr
from typing import Optional, List, Literal
import re
import csv
from core import SafeCsvWriter
import io
import logging
import secrets
from datetime import datetime, timezone, timedelta

logger = logging.getLogger("customer")
from core import (
    db, get_current_user, audit, new_id, now_iso, require_roles,
    ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_OFFICE, ROLE_COORDINATOR,
)
from customer_id_service import generate_customer_code
from customer_normalize import normalize_phone, normalize_email, normalize_name
from customer_duplicate import detect_duplicates

# Back-compat: some older docs have status in {"pending", "approved"}.
# Canonical values going forward: "pending_verification" | "active" | "rejected".
LEGACY_STATUS_MAP = {"pending": "pending_verification", "approved": "active"}


def _canon_status(s: Optional[str]) -> str:
    return LEGACY_STATUS_MAP.get(s or "", s or "pending_verification")

router = APIRouter(tags=["customer"])


class CustomerIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    phone: str = Field(min_length=6, max_length=20)
    alternate_phone: Optional[str] = None
    email: Optional[str] = None
    latitude: float
    longitude: float
    address: str = ""
    landmark: str = ""
    house_no: str = ""
    house_name: str = ""
    ward_id: Optional[str] = None
    lsgd_id: Optional[str] = None
    district_id: Optional[str] = None
    state_id: Optional[str] = None
    zone_id: Optional[str] = None
    # Haritha Mithram is now MANDATORY (iter 38 — user request). Existing
    # customers without one are flagged "NEED TO FILL" in the UI; the admin
    # updates them via the edit form.
    haritha_mithram_id: str = Field(min_length=1, max_length=64)
    # Property ownership disclosure (iter 38). Determines certain licence
    # and consent flows downstream.
    property_ownership: Literal["owner", "rented"] = "owner"
    # Does this customer require a Rescigo registration certificate for
    # their own trade / municipal licence? None = admin must ask & fill.
    registration_cert_required: Optional[bool] = None
    vehicle_access: bool = True
    vehicle_type: Optional[str] = None
    waste_types: List[str] = []
    # Iter 73 — customer's declared primary waste (from D-BMW category).
    # Multi-select at registration; editable afterwards. Stores
    # `waste_types.id` values (not names) so admin renames don't
    # invalidate historical picks.
    primary_waste_types: List[str] = []
    # Iter 78 — admin-editable pickup schedule preference. Same enum
    # as the customer's `PUT /me` — validated in the endpoint below.
    auto_schedule_frequency: Optional[str] = None
    auto_schedule_package_id: Optional[str] = None
    service_frequency: Literal["weekly", "bi-weekly", "monthly", "on_demand"] = "weekly"
    customer_type: Literal["residential", "commercial"] = "residential"
    # Iter 157 — priority tier is a staff-only tag surfaced on chat +
    # dashboards; customer-facing UI never sees it. Default: "regular".
    priority_tier: Literal["regular", "priority", "vip", "vvip"] = "regular"
    # New (iter 10)
    preferred_service_category: Optional[Literal["drop", "home_service", "both"]] = None
    package_id: Optional[str] = None
    service_status: Literal["active", "inactive", "temporarily_unavailable", "stopped"] = "active"
    # Referral / Partner tracking (iter 26) — optional at creation, tracked once set
    referred_by_code: Optional[str] = None  # = source customer's id
    partner_id: Optional[str] = None


class VerifyIn(BaseModel):
    decision: str  # approved / rejected
    note: Optional[str] = None
    # Iter 160 — Rejection reason picklist. Optional for approvals;
    # frontend forces staff to pick one before rejecting.
    reason_code: Optional[Literal[
        "bad_photos", "wrong_ward", "duplicate", "incomplete_address",
        "invalid_phone", "outside_service_area", "spam_or_fake",
        "customer_request", "other",
    ]] = None


# Iter 160 — Canonical rejection reasons + labels. Exposed via
# `/customers/rejection-reasons` so the picker stays in sync.
REJECTION_REASONS = [
    {"code": "bad_photos",           "label": "Bad / unclear photos"},
    {"code": "wrong_ward",           "label": "Wrong ward or LSGD"},
    {"code": "duplicate",            "label": "Duplicate registration"},
    {"code": "incomplete_address",   "label": "Incomplete address"},
    {"code": "invalid_phone",        "label": "Invalid phone number"},
    {"code": "outside_service_area", "label": "Outside service area"},
    {"code": "spam_or_fake",         "label": "Spam / fake profile"},
    {"code": "customer_request",     "label": "Customer requested cancellation"},
    {"code": "other",                "label": "Other (see note)"},
]


class OTPRequestIn(BaseModel):
    phone: str
    email: Optional[str] = None    # required when email or dual OTP is enabled


class OTPVerifyIn(BaseModel):
    phone: str
    otp: str


class PublicRegisterIn(CustomerIn):
    otp: str  # must be verified
    # Iter 138 — 6-digit passcode set at registration time. Real SMS
    # OTP is used ONLY for registration + password reset; every
    # subsequent /me/login uses this PIN.
    pin: Optional[str] = None
    # Iter 220 — Haritha Mithram ID is OPTIONAL for public self-signup.
    # Admin fills it during verification if the customer hasn't obtained
    # it yet. The main `CustomerIn` schema (admin form) still requires it.
    haritha_mithram_id: Optional[str] = None


async def _ensure_unique_phone(tenant_id: str, phone_normalized: Optional[str],
                                 exclude_id: Optional[str] = None):
    """Enforce hard-duplicate rule. Uses normalized phone."""
    if not phone_normalized:
        raise HTTPException(400, "Phone is required")
    q: dict = {"tenant_id": tenant_id, "phone_normalized": phone_normalized}
    if exclude_id:
        q["id"] = {"$ne": exclude_id}
    ex = await db.customers.find_one(q, {"_id": 0, "id": 1, "name": 1})
    if ex:
        raise HTTPException(
            409,
            f"Phone already registered (customer: {ex.get('name', '')} / {ex.get('id')})",
        )


async def _resolve_zone(tenant_id: str, zone_id: str) -> Optional[dict]:
    """Return the zone doc from `health_zones` — the single source of truth
    written by Master Control. Referenced by `health_zone_wards`."""
    return await db.health_zones.find_one(
        {"id": zone_id, "tenant_id": tenant_id},
        {"_id": 0, "id": 1, "name": 1},
    )


async def _auto_map_zone(tenant_id: str, ward_id: Optional[str]) -> Optional[str]:
    if not ward_id:
        return None
    link = await db.health_zone_wards.find_one(
        {"tenant_id": tenant_id, "ward_id": ward_id}, {"_id": 0}
    )
    return link["zone_id"] if link else None


async def _require_ward_zone(tenant_id: str, ward_id: Optional[str],
                              lsgd_id: Optional[str]) -> str:
    """Strict registration gate — every customer MUST end up with a Health Zone.
    Validates that:
      - lsgd_id is present
      - ward_id is present
      - that ward has a Health Zone mapping in `health_zone_wards`
    Returns the resolved zone_id. Raises 400 with a precise message otherwise."""
    if not lsgd_id:
        raise HTTPException(400, "LSGD must be selected")
    if not ward_id:
        raise HTTPException(400, "Ward must be selected")
    zone_id = await _auto_map_zone(tenant_id, ward_id)
    if not zone_id:
        # Resolve ward name for a friendlier message.
        w = await db.locations.find_one(
            {"id": ward_id, "tenant_id": tenant_id, "type": "ward"},
            {"_id": 0, "name": 1},
        )
        ward_label = (w or {}).get("name") or ward_id
        raise HTTPException(
            400,
            f"Selected ward '{ward_label}' is not mapped to any Health Zone. "
            f"Please ask admin to map it under Master Control → Operational Zones.",
        )
    return zone_id


async def _resolve_lsgd_name(tenant_id: str, lsgd_id: Optional[str]) -> str:
    if not lsgd_id:
        raise HTTPException(400, "lsgd_id is required to generate customer ID")
    lsgd = await db.locations.find_one(
        {"id": lsgd_id, "tenant_id": tenant_id, "type": "lsgd"},
        {"_id": 0, "name": 1},
    )
    if not lsgd or not lsgd.get("name"):
        raise HTTPException(400, "LSGD not found for the given lsgd_id")
    return lsgd["name"]


async def _build_normalized_and_detect(
    tenant_id: str, body: "CustomerIn", exclude_id: Optional[str] = None,
) -> tuple[dict, dict, dict]:
    """Returns (norm_fields, hard, soft). Raises 409 on hard duplicate."""
    phone_n = normalize_phone(body.phone)
    email_n = normalize_email(body.email)
    name_n = normalize_name(body.name)
    await _ensure_unique_phone(tenant_id, phone_n, exclude_id=exclude_id)
    hard, soft = await detect_duplicates(
        tenant_id, phone_n, email_n, name_n, body.ward_id, exclude_id=exclude_id,
    )
    # Hard is normally caught by _ensure_unique_phone; keep defensive return.
    if hard["matched"]:
        raise HTTPException(409, "Phone already registered")
    norm = {
        "phone_normalized": phone_n,
        "email_normalized": email_n,
        "name_normalized": name_n,
    }
    return norm, hard, soft


# ============= Admin-side =============
@router.post("/customers")
async def admin_create_customer(body: CustomerIn,
                                user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_OFFICE, ROLE_COORDINATOR))):
    if not (-90 <= body.latitude <= 90) or not (-180 <= body.longitude <= 180):
        raise HTTPException(400, "Invalid GPS")
    norm, hard, soft = await _build_normalized_and_detect(user["tenant_id"], body)
    lsgd_name = await _resolve_lsgd_name(user["tenant_id"], body.lsgd_id)
    customer_code = await generate_customer_code(user["tenant_id"], lsgd_name)
    # Strict gate — every customer must end up with a Health Zone.
    # Admin can override an explicit `body.zone_id` only if it is provided AND valid.
    if body.zone_id:
        # Verify it exists for this tenant (in either zones or health_zones)
        z = await _resolve_zone(user["tenant_id"], body.zone_id)
        if not z:
            raise HTTPException(400, "zone_id not found")
        zone_id = body.zone_id
    else:
        zone_id = await _require_ward_zone(
            user["tenant_id"], body.ward_id, body.lsgd_id)
    duplicate_flag = {
        "hard": False,
        "soft": soft["matched"],
        "soft_matches": [
            {"id": m["id"], "name": m.get("name"),
             "customer_code": m.get("customer_code"),
             "reasons": m.get("reasons", []),
             "similarity": m.get("similarity")}
            for m in soft.get("matches", [])
        ],
    }
    doc = {
        "id": new_id(),
        "tenant_id": user["tenant_id"],
        **body.model_dump(),
        **norm,
        "customer_code": customer_code,
        "zone_id": zone_id,
        # Iter-15: no direct activation — all entries go through the queue.
        "status": "pending_verification",
        "source": "admin",
        "created_at": now_iso(),
        "registered_at": now_iso(),
        "registered_by_type": user["role"],
        "registered_by_id": user["id"],
        "registered_by_name": user.get("name") or user.get("email"),
        "created_by": user["id"],
        "duplicate_flag": duplicate_flag,
    }
    # Strip the body-only referral fields from doc (we'll re-attach properly)
    ref_code = doc.pop("referred_by_code", None)
    partner_id = doc.pop("partner_id", None)
    from referral_routes import attach_referral_meta
    await attach_referral_meta(user["tenant_id"], doc, ref_code, partner_id)
    await db.customers.insert_one(doc)
    await audit(user["tenant_id"], user["id"], "customer.create", doc["id"],
                meta={"source": "admin", "soft_dup": soft["matched"],
                       "referred_by": doc.get("referred_by_customer_id"),
                       "partner_id": doc.get("partner_id")})
    doc.pop("_id", None)
    return doc


@router.get("/customers")
async def list_customers(status: Optional[str] = None,
                          q: Optional[str] = None,
                          ward_id: Optional[str] = None,
                          zone_id: Optional[str] = None,
                          lsgd_id: Optional[str] = None,
                          district_id: Optional[str] = None,
                          customer_type: Optional[str] = None,
                          sort_by: str = "updated_at",   # updated_at | created_at | name | last_serviced
                          # Iter 139 · new filters
                          registered_from: Optional[str] = None,  # YYYY-MM-DD
                          registered_to: Optional[str] = None,
                          registration_source: Optional[str] = None,  # affiliate | partner | direct
                          partner_id: Optional[str] = None,
                          referred_only: Optional[bool] = False,  # any referred_by set
                          vehicle_type: Optional[str] = None,  # 2/3/4/6-wheeler
                          missing_gps: Optional[bool] = False,
                          missing_package: Optional[bool] = False,
                          service_frequency: Optional[str] = None,  # weekly|bi-weekly|monthly|on_demand
                          service_status: Optional[str] = None,     # active|inactive|…
                          delayed_days: Optional[int] = None,  # >7/10/15/30/60
                          waste_delay: Optional[str] = None,   # band from service_delay.BANDS
                          health_delay: Optional[str] = None,
                          limit: int = 5000,
                          page: Optional[int] = None,
                          page_size: int = 50,
                          view: Optional[str] = None,  # "map" → light rows for the map
                          user: dict = Depends(get_current_user)):
    tid = user["tenant_id"]
    limit = max(1, min(int(limit or 5000), 5000))

    def _out(rows: list):
        if view == "map":
            keep = ("id", "name", "phone", "customer_code", "status", "latitude", "longitude",
                    "vehicle_type", "vehicle_access", "customer_due")
            return [{k: r.get(k) for k in keep} for r in rows]
        if page is None:
            return rows
        size = max(1, min(int(page_size or 50), 200))
        pg = max(1, int(page))
        return {"items": rows[(pg - 1) * size: pg * size], "total": len(rows), "page": pg, "page_size": size,
                "pages": max(1, -(-len(rows) // size))}
    query: dict = {"tenant_id": tid}
    if status:
        # Allow the caller to use canonical or legacy values interchangeably.
        wanted = {status}
        if status == "pending_verification":
            wanted.add("pending")
        elif status == "active":
            wanted.add("approved")
        elif status == "pending":
            wanted.add("pending_verification")
        elif status == "approved":
            wanted.add("active")
        query["status"] = {"$in": list(wanted)}
    else:
        query["status"] = {"$ne": "health_only"}  # quick health sign-ups appear only when filtered
    if ward_id:
        query["ward_id"] = ward_id
    if zone_id:
        query["zone_id"] = zone_id
    if lsgd_id:
        query["lsgd_id"] = lsgd_id
    if district_id:
        query["district_id"] = district_id
    if customer_type:
        query["customer_type"] = customer_type
    if registration_source in ("affiliate", "partner", "direct"):
        query["registration_source"] = registration_source
    if partner_id:
        query["partner_id"] = partner_id
    if referred_only:
        query["referred_by_customer_id"] = {"$exists": True, "$nin": [None, ""]}
    if vehicle_type:
        query["vehicle_type"] = vehicle_type
    if service_frequency:
        query.setdefault("$and", []).append({"$or": [
            {"service_frequency": service_frequency},
            {"auto_schedule_frequency": service_frequency},
        ]})
    if service_status:
        query["service_status"] = service_status
    if missing_gps:
        query.setdefault("$and", []).append({"$or": [
            {"latitude": {"$in": [None, 0]}},
            {"latitude": {"$exists": False}},
            {"longitude": {"$in": [None, 0]}},
            {"longitude": {"$exists": False}},
        ]})
    if missing_package:
        query.setdefault("$and", []).append({"$or": [
            {"package_id": {"$in": [None, ""]}},
            {"package_id": {"$exists": False}},
        ]})
    if registered_from or registered_to:
        rng: dict = {}
        if registered_from:
            rng["$gte"] = registered_from
        if registered_to:
            # inclusive end of day
            rng["$lte"] = registered_to + "T23:59:59"
        query["created_at"] = rng
    if q and q.strip():
        import re as _re
        qe = _re.escape(q.strip())
        q_or = [
            {"name": {"$regex": qe, "$options": "i"}},
            {"phone": {"$regex": qe, "$options": "i"}},
            {"customer_code": {"$regex": qe, "$options": "i"}},
            {"legacy_codes": {"$regex": qe, "$options": "i"}},
            {"id": q.strip()},
        ]
        _digits = _re.sub(r"\D", "", q)
        if len(_digits) >= 3 and _re.fullmatch(r"[\d\s+\-()]+", q.strip()):
            q_or.append({"phone": {"$regex": r"[\s\-()]*".join(_digits)}})
            q_or.append({"phone_normalized": {"$regex": _digits}})
        query.setdefault("$and", []).append({"$or": q_or})

    projection = {
        "_id": 0, "id": 1, "name": 1, "phone": 1, "email": 1,
        "customer_code": 1, "customer_type": 1, "status": 1,
        "ward_id": 1, "lsgd_id": 1, "district_id": 1, "zone_id": 1,
        "latitude": 1, "longitude": 1,
        "primary_waste_types": 1, "auto_schedule_frequency": 1,
        "service_frequency": 1, "service_status": 1,
        "created_at": 1, "updated_at": 1, "verified_at": 1,
        "haritha_mithram_id": 1, "source": 1, "duplicate_flag": 1,
        "reward_wallet": 1, "hierarchy": 1,
        "package_id": 1, "preferred_service_category": 1,
        "service_category_id": 1, "assigned_field_staff_id": 1,
        "registration_source": 1, "referred_by_customer_id": 1,
        "partner_id": 1, "vehicle_type": 1, "vehicle_access": 1,
        # Iter 160 — surface priority_tier so the list can render VIP
        # pills and the sort pins tiered customers to the top.
        "priority_tier": 1, "wallet_balance": 1, "responsible_field_staff_id": 1,
        "rejected_reason_code": 1, "rejected_reason": 1,
    }

    _delay_sorts = {"waste_delay_desc", "waste_delay_asc", "health_delay_desc", "health_delay_asc",
                    "due_desc", "due_newest", "customers_new", "customers_old", "vip_first", "wallet_desc"}
    sort_field = sort_by if sort_by in {"updated_at", "created_at", "name",
                                          "last_serviced"} | _delay_sorts else "updated_at"
    if sort_field == "updated_at":
        sort_spec = [("updated_at", -1), ("created_at", -1)]
    elif sort_field == "created_at":
        sort_spec = [("created_at", -1)]
    elif sort_field == "last_serviced":
        sort_spec = [("_last_serviced_sort", -1), ("updated_at", -1)]
    else:
        sort_spec = [("name", 1)]

    # Iter 182 · Production RCA — the previous unlimited `.to_list(100000)`
    # + in-memory sort was fine for 2 K customers but starves the pool
    # once the tenant grows. Cap at 5000 and sort at the DB (uses the
    # new (tenant_id, updated_at) index). Callers who need more can
    # pass ?limit=. Server-side pagination is a separate roadmap item.
    from pymongo import ASCENDING as _ASC, DESCENDING as _DESC
    _sort_map = {
        "updated_at": [("updated_at", _DESC), ("created_at", _DESC)],
        "created_at": [("created_at", _DESC)],
        "name": [("name", _ASC)],
        "last_serviced": [("updated_at", _DESC)],  # DB-side proxy; final sort in-memory below
    }
    _db_sort = _sort_map.get(sort_field, _sort_map["updated_at"])
    rows = await db.customers.find(query, projection).sort(_db_sort).limit(limit).to_list(limit)
    for r in rows:
        r["status"] = _canon_status(r.get("status"))

    # ── Enrich with last-serviced date, package name, waste-type names ──
    all_pw_ids = {pw for r in rows for pw in (r.get("primary_waste_types") or [])}
    pw_names: dict = {}
    if all_pw_ids:
        async for wt in db.waste_types.find(
            {"status": {"$ne": "inactive"}, "tenant_id": tid, "id": {"$in": list(all_pw_ids)}},
            {"_id": 0, "id": 1, "waste_name": 1, "name": 1, "subcategory": 1},
        ):
            pw_names[wt["id"]] = (wt.get("waste_name") or wt.get("name")
                                    or wt.get("subcategory"))
    pkg_ids = {r["package_id"] for r in rows if r.get("package_id")}
    pkg_names: dict = {}
    if pkg_ids:
        async for p in db.packages.find(
            {"tenant_id": tid, "id": {"$in": list(pkg_ids)}},
            {"_id": 0, "id": 1, "name": 1},
        ):
            pkg_names[p["id"]] = p.get("name")

    # Last serviced: last completed / scheduled SR date per customer.
    # Iter 182 · Production RCA — this full-scans service_requests on
    # every /api/customers call (no index existed). Now that the index
    # is in place, still SKIP the aggregation unless the caller
    # actually needs it (sorting by last_serviced or filtering by
    # delayed_days). Saves a round-trip on every list load.
    from datetime import date as _date
    cust_ids = [r["id"] for r in rows]
    last_serviced: dict = {}
    _needs_last_serviced = (sort_field == "last_serviced"
                             or delayed_days is not None)
    if cust_ids and _needs_last_serviced:
        pipeline = [
            {"$match": {"tenant_id": tid,
                         "customer_id": {"$in": cust_ids},
                         "status": {"$in": ["COMPLETED", "completed",
                                              "IN_PROGRESS", "SCHEDULED"]}}},
            {"$group": {
                "_id": "$customer_id",
                "last_completed_at": {"$max": "$completed_at"},
                "last_scheduled_date": {"$max": "$scheduled_date"},
            }},
        ]
        async for g in db.service_requests.aggregate(pipeline):
            last_serviced[g["_id"]] = (
                g.get("last_completed_at") or g.get("last_scheduled_date")
            )

    today = _date.today()
    for r in rows:
        r["primary_waste_names"] = [
            pw_names[pw] for pw in (r.get("primary_waste_types") or [])
            if pw in pw_names
        ]
        r["auto_schedule_frequency"] = r.get("auto_schedule_frequency") or "on_demand"
        if r.get("package_id"):
            pn = pkg_names.get(r["package_id"])
            if pn:
                r["package_name"] = pn
        ls = last_serviced.get(r["id"])
        r["last_serviced_at"] = ls
        # days since last service — None = never serviced
        days_since = None
        if ls:
            try:
                dstr = str(ls)[:10]
                y, m, dd = dstr.split("-")
                delta = today - _date(int(y), int(m), int(dd))
                days_since = delta.days
            except Exception:
                days_since = None
        r["days_since_service"] = days_since

    # `delayed_days`: keep only customers whose last service is >= N days
    # ago (or who have never been serviced). Applied AFTER enrichment
    # because the metric is derived from SRs.
    if delayed_days is not None:
        try:
            n = int(delayed_days)
        except Exception:
            n = 0
        rows = [r for r in rows
                if r.get("days_since_service") is None
                or (r.get("days_since_service") or 0) >= n]

    from service_delay import waste_last_dates, health_last_dates, delay_info, sort_value, BANDS
    if (waste_delay and waste_delay not in BANDS) or (health_delay and health_delay not in BANDS):
        raise HTTPException(400, f"delay filter must be one of {BANDS}")
    _wl = await waste_last_dates(tid, cust_ids)
    _hl = await health_last_dates(tid, cust_ids)
    from service_delay import dues_by_customer, due_info
    _du = await dues_by_customer(tid)
    for r in rows:
        r["customer_due"] = due_info(_du.get(r["id"]))
        r["waste_delay"] = delay_info(_wl.get(r["id"]))
        r["health_delay"] = delay_info(_hl.get(r["id"]))
    if waste_delay:
        rows = [r for r in rows if r["waste_delay"]["band"] == waste_delay]
    if health_delay:
        rows = [r for r in rows if r["health_delay"]["band"] == health_delay]
    if sort_field in _delay_sorts:
        _tiers = {"vvip": 3, "vip": 2, "priority": 1}
        _keys = {
            "due_desc": (lambda r: r["customer_due"]["amount"], True),
            "due_newest": (lambda r: (r["customer_due"]["amount"] > 0, r["customer_due"].get("latest_date") or ""), True),
            "customers_new": (lambda r: str(r.get("created_at") or ""), True),
            "customers_old": (lambda r: str(r.get("created_at") or "9999"), False),
            "vip_first": (lambda r: (_tiers.get(str(r.get("priority_tier") or "").lower(), 0), str(r.get("updated_at") or "")), True),
            "wallet_desc": (lambda r: float(r.get("wallet_balance") or 0), True),
        }
        if sort_field in _keys:
            fn, rev = _keys[sort_field]
            rows.sort(key=fn, reverse=rev)
            return _out(rows)
        _k = "waste_delay" if sort_field.startswith("waste") else "health_delay"
        rows.sort(key=lambda r: sort_value(r[_k]), reverse=sort_field.endswith("desc"))
        return _out(rows)

    # Iter 160 — VIP pinning. VVIP → 3, VIP → 2, Priority → 1, Regular → 0.
    # Prepended to whatever sort key is in play so tiered customers
    # always float to the top while the requested tie-breaker still
    # orders the rest of the list.
    _tier_weight = {"vvip": 3, "vip": 2, "priority": 1, "regular": 0}
    def _tw(r):
        return _tier_weight.get((r.get("priority_tier") or "regular").lower(), 0)

    # Sort by last_serviced when requested — most recent first, never-serviced last.
    if sort_field == "last_serviced":
        rows.sort(
            key=lambda r: (_tw(r),
                            str(r.get("last_serviced_at") or "1900-01-01")),
            reverse=True,
        )
    else:
        # Apply the existing sort spec in memory (small collection after filters).
        key_map = {
            "updated_at": ("updated_at", True),
            "created_at": ("created_at", True),
            "name": ("name", False),
        }
        field, desc = key_map.get(sort_field, ("updated_at", True))
        # Descending field sorts: tier desc + value desc.
        # Ascending name sort: tier still desc (VIPs on top), name asc.
        if desc:
            rows.sort(key=lambda r: (_tw(r), (r.get(field) or "")),
                        reverse=True)
        else:
            rows.sort(key=lambda r: (-_tw(r), (r.get(field) or "")))

    return _out(rows)


@router.get("/customers/summary")
async def customer_list_summary(
    status: Optional[str] = None,
    ward_id: Optional[str] = None,
    lsgd_id: Optional[str] = None,
    district_id: Optional[str] = None,
    zone_id: Optional[str] = None,
    user: dict = Depends(get_current_user),
):
    """Lightweight counts for the customer-list summary strip: total,
    with_gps, without_gps, without_package, delayed_30d+."""
    tid = user["tenant_id"]
    q: dict = {"tenant_id": tid}
    if status:
        q["status"] = status
    if ward_id: q["ward_id"] = ward_id
    if lsgd_id: q["lsgd_id"] = lsgd_id
    if district_id: q["district_id"] = district_id
    if zone_id: q["zone_id"] = zone_id

    total = await db.customers.count_documents(q)
    no_gps = await db.customers.count_documents({**q, "$or": [
        {"latitude": {"$in": [None, 0]}},
        {"latitude": {"$exists": False}},
        {"longitude": {"$in": [None, 0]}},
        {"longitude": {"$exists": False}},
    ]})
    no_pkg = await db.customers.count_documents({**q, "$or": [
        {"package_id": {"$in": [None, ""]}},
        {"package_id": {"$exists": False}},
    ]})

    # Delayed 30d+ — count customers whose LAST SR is >30d old OR have no SR.
    from datetime import date as _date, timedelta
    cutoff = (_date.today() - timedelta(days=30)).isoformat()
    cust_ids = [c["id"] async for c in db.customers.find(q, {"_id": 0, "id": 1})]
    if cust_ids:
        recent = set()
        async for g in db.service_requests.aggregate([
            {"$match": {"tenant_id": tid,
                         "customer_id": {"$in": cust_ids},
                         "status": {"$in": ["COMPLETED", "completed",
                                              "SCHEDULED", "IN_PROGRESS"]}}},
            {"$group": {"_id": "$customer_id",
                         "last": {"$max": {"$ifNull": ["$completed_at",
                                                          "$scheduled_date"]}}}},
        ]):
            if g.get("last") and str(g["last"])[:10] >= cutoff:
                recent.add(g["_id"])
        delayed_30 = len(cust_ids) - len(recent)
    else:
        delayed_30 = 0

    return {
        "total": total,
        "with_gps": total - no_gps,
        "without_gps": no_gps,
        "without_package": no_pkg,
        "delayed_30d": delayed_30,
    }


# -------- Duplicate validation (runs the same checks as create, no persist) --------
# NOTE: Must be declared BEFORE /customers/{cid} so FastAPI's matcher doesn't
# treat "validate" / "verification-queue" as a cid.
class ValidateIn(BaseModel):
    name: str
    phone: str
    email: Optional[str] = None
    ward_id: Optional[str] = None
    exclude_id: Optional[str] = None  # useful when editing an existing customer


@router.post("/customers/validate")
async def validate_customer_inputs(body: ValidateIn,
                                     user: dict = Depends(get_current_user)):
    phone_n = normalize_phone(body.phone)
    email_n = normalize_email(body.email)
    name_n = normalize_name(body.name)
    hard, soft = await detect_duplicates(
        user["tenant_id"], phone_n, email_n, name_n, body.ward_id, body.exclude_id,
    )
    return {
        "normalized": {
            "phone_normalized": phone_n,
            "email_normalized": email_n,
            "name_normalized": name_n,
        },
        "hard": hard,
        "soft": soft,
        "block": hard["matched"],
        "warn": soft["matched"],
    }


@router.get("/customers/verification-queue")
async def verification_queue(
    include_rejected: bool = False,
    user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_OFFICE, ROLE_COORDINATOR)),
):
    statuses = ["pending_verification", "pending"]  # pending = legacy alias
    if include_rejected:
        statuses.append("rejected")
    rows = await db.customers.find(
        {"tenant_id": user["tenant_id"], "status": {"$in": statuses}},
        {"_id": 0},
    ).sort("created_at", -1).to_list(500)
    for r in rows:
        r["status"] = _canon_status(r.get("status"))
    return rows


# ============= CSV Template + Bulk Import =============
_CSV_COLUMNS = [
    # Mandatory (first 2)
    "name", "phone",
    # Optional — leave blank if unknown; office can fill during verification
    "lsgd_name", "ward",
    "email", "alternate_phone", "house_no", "house_name",
    "address", "landmark", "latitude", "longitude",
    "haritha_mithram_id", "service_frequency", "customer_type",
    "vehicle_access", "vehicle_type",
]

_CSV_SAMPLE = [
    # Row 1 — fully populated example
    [
        "Ravi Kumar", "9876543210", "Kazhakkottam", "12",
        "ravi@example.com", "9812345678", "45/A", "Green Villa",
        "Temple Road", "Near Bus Stop", "9.9312", "76.2673",
        "", "weekly", "residential", "Y", "4_wheeler",
    ],
    # Row 2 — partial (name + phone + LSGD + ward only)
    [
        "Priya Nair", "9123456789", "Kazhakkottam", "North Ward",
        "", "", "", "",
        "", "", "", "",
        "", "monthly", "residential", "N", "",
    ],
    # Row 3 — minimal (just name + phone, everything else blank);
    # office will fill lsgd/ward during verification.
    [
        "Meera Sales Lead", "9445678123", "", "",
        "", "", "", "",
        "", "", "", "",
        "", "", "", "", "",
    ],
]


@router.get("/customers/template")
async def customer_template(
    user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER,
                                         ROLE_OFFICE, ROLE_COORDINATOR)),
):
    buf = io.StringIO()
    w = SafeCsvWriter(buf)
    w.writerow(_CSV_COLUMNS)
    for row in _CSV_SAMPLE:
        w.writerow(row)
    buf.seek(0)
    return StreamingResponse(
        io.BytesIO(buf.getvalue().encode("utf-8")),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="customers_template.csv"'},
    )


async def _resolve_lsgd_by_name(tid: str, name: str) -> Optional[dict]:
    """Iter 88 — case-insensitive LSGD name match. CSV imports frequently
    have variants like "kazhakkottam" vs "Kazhakkottam" and we shouldn't
    reject a row over casing."""
    if not name:
        return None
    # Exact match first (fast path via the composite index)
    exact = await db.locations.find_one(
        {"tenant_id": tid, "type": "lsgd", "name": name},
        {"_id": 0, "id": 1, "name": 1, "parent_id": 1},
    )
    if exact:
        return exact
    # Fallback: case-insensitive regex match (anchored, escaped)
    pat = re.compile(f"^{re.escape(name)}$", re.IGNORECASE)
    return await db.locations.find_one(
        {"tenant_id": tid, "type": "lsgd", "name": {"$regex": pat}},
        {"_id": 0, "id": 1, "name": 1, "parent_id": 1},
    )


async def _resolve_ward_in_lsgd(tid: str, lsgd_id: str, ward_ref: str) -> Optional[dict]:
    """Resolve ward by ward_no first, then fall back to case-insensitive
    ward name match. Iter 88 — CSV imports commonly have "north ward"
    vs "North Ward" and we shouldn't reject over casing."""
    ref = (ward_ref or "").strip()
    if not ref:
        return None
    # Try ward_no match first (strings like "12", "12A")
    w = await db.locations.find_one(
        {"tenant_id": tid, "type": "ward", "parent_id": lsgd_id, "ward_no": ref},
        {"_id": 0},
    )
    if w:
        return w
    # Exact name match
    w = await db.locations.find_one(
        {"tenant_id": tid, "type": "ward", "parent_id": lsgd_id, "name": ref},
        {"_id": 0},
    )
    if w:
        return w
    # Case-insensitive fallback
    pat = re.compile(f"^{re.escape(ref)}$", re.IGNORECASE)
    return await db.locations.find_one(
        {"tenant_id": tid, "type": "ward", "parent_id": lsgd_id,
         "name": {"$regex": pat}},
        {"_id": 0},
    )


def _parse_bool(v: str, default: bool = True) -> bool:
    s = (v or "").strip().lower()
    if s in ("y", "yes", "true", "1"):
        return True
    if s in ("n", "no", "false", "0"):
        return False
    return default


def _parse_float(v: str) -> Optional[float]:
    s = (v or "").strip()
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


_FREQ_ALLOWED = {"weekly", "bi-weekly", "monthly", "on_demand"}
_TYPE_ALLOWED = {"residential", "commercial"}
_VT_ALLOWED = {"2_wheeler", "3_wheeler", "4_wheeler", "6_wheeler_truck"}


@router.post("/customers/import")
async def import_customers(
    file: UploadFile = File(...),
    user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER,
                                         ROLE_OFFICE, ROLE_COORDINATOR)),
):
    """Bulk-import customers from CSV.

    Iter 88 — Mandatory columns now: **name, phone**.
    lsgd_name + ward are optional and can be left blank; the office can
    fill them during verification. Rows imported without lsgd/ward land
    in `status = pending_verification` with `needs_geo_fill = True` so
    they can be filtered easily on the Customer Management list.

    Every imported row → `status = pending_verification`, `source = "csv_import"`.
    Duplicate phones are skipped (reported per-row). Unknown lsgd/ward names
    are also skipped (per-row error), NOT fatal for the batch.
    """
    tid = user["tenant_id"]
    raw = (await file.read()).decode("utf-8", errors="replace")
    # Strip BOM if present
    if raw.startswith("\ufeff"):
        raw = raw[1:]
    reader = csv.DictReader(io.StringIO(raw))
    header = reader.fieldnames or []
    required = {"name", "phone"}
    missing_cols = [c for c in required if c not in header]
    if missing_cols:
        raise HTTPException(400,
            f"CSV missing required columns: {missing_cols}. "
            f"Download the template for the expected format.")

    created = 0
    skipped = 0
    errors: list = []
    # Cache lsgds/wards to cut repeated DB lookups
    lsgd_cache: dict = {}
    ward_cache: dict = {}

    for i, row in enumerate(reader, start=2):
        try:
            name = (row.get("name") or "").strip()
            phone = (row.get("phone") or "").strip()
            lsgd_name = (row.get("lsgd_name") or "").strip()
            ward_ref = (row.get("ward") or "").strip()
            if not name:
                raise ValueError("name is required")
            if not phone:
                raise ValueError("phone is required")

            # Iter 88 — lsgd/ward are OPTIONAL. Resolve them if provided;
            # if the name doesn't match anything in the DB we DON'T reject
            # the row — we just leave the fields as None and add a warning
            # to `errors[]`. Office can fix during verification.
            lsgd = None
            ward = None
            if lsgd_name:
                lsgd = lsgd_cache.get(lsgd_name)
                if lsgd is None:
                    lsgd = await _resolve_lsgd_by_name(tid, lsgd_name)
                    lsgd_cache[lsgd_name] = lsgd
                if not lsgd:
                    errors.append({"row": i,
                        "error": f"warning: LSGD '{lsgd_name}' not found in DB — row imported without LSGD/ward"})

            if lsgd and ward_ref:
                cache_key = f"{lsgd['id']}::{ward_ref}"
                ward = ward_cache.get(cache_key)
                if ward is None:
                    ward = await _resolve_ward_in_lsgd(tid, lsgd["id"], ward_ref)
                    ward_cache[cache_key] = ward
                if not ward:
                    errors.append({"row": i,
                        "error": f"warning: ward '{ward_ref}' not found in {lsgd_name} — row imported without ward"})
            elif ward_ref and not lsgd:
                # Ward supplied but LSGD missing/unresolved — flag but don't fail
                errors.append({"row": i,
                    "error": f"warning: ward '{ward_ref}' ignored (no valid LSGD)"})

            # Normalize phone + duplicate check
            phone_n = normalize_phone(phone)
            if not phone_n:
                raise ValueError("invalid phone")
            existing = await db.customers.find_one(
                {"tenant_id": tid, "phone_normalized": phone_n},
                {"_id": 0, "id": 1, "customer_code": 1},
            )
            if existing:
                skipped += 1
                errors.append({"row": i, "error": f"phone already exists ({existing.get('customer_code')})"})
                continue

            # Optional fields with validation
            freq = (row.get("service_frequency") or "weekly").strip().lower()
            if freq not in _FREQ_ALLOWED:
                freq = "weekly"
            ctype = (row.get("customer_type") or "residential").strip().lower()
            if ctype not in _TYPE_ALLOWED:
                ctype = "residential"
            vt = (row.get("vehicle_type") or "").strip().lower()
            if vt and vt not in _VT_ALLOWED:
                vt = None

            lat = _parse_float(row.get("latitude"))
            lng = _parse_float(row.get("longitude"))
            # validate range only when present
            if lat is not None and not (-90 <= lat <= 90):
                raise ValueError("invalid latitude")
            if lng is not None and not (-180 <= lng <= 180):
                raise ValueError("invalid longitude")

            email = (row.get("email") or "").strip() or None
            email_n = normalize_email(email) if email else None
            name_n = normalize_name(name)

            # Derive hierarchy up from lsgd (only when lsgd is set)
            district = None
            state_id = None
            zone_id = None
            if lsgd and lsgd.get("parent_id"):
                district = await db.locations.find_one(
                    {"id": lsgd.get("parent_id"), "tenant_id": tid, "type": "district"},
                    {"_id": 0, "id": 1, "parent_id": 1},
                )
                state_id = district.get("parent_id") if district else None
            if ward:
                zone_id = await _auto_map_zone(tid, ward["id"])

            customer_code = await generate_customer_code(
                tid, (lsgd or {}).get("name") or "",
            )
            doc = {
                "id": new_id(), "tenant_id": tid,
                "name": name, "phone": phone,
                "alternate_phone": (row.get("alternate_phone") or "").strip() or None,
                "email": email,
                "latitude": lat if lat is not None else 0.0,
                "longitude": lng if lng is not None else 0.0,
                "address": (row.get("address") or "").strip(),
                "landmark": (row.get("landmark") or "").strip(),
                "house_no": (row.get("house_no") or "").strip(),
                "house_name": (row.get("house_name") or "").strip(),
                "ward_id": (ward or {}).get("id"),
                "lsgd_id": (lsgd or {}).get("id"),
                "district_id": (district or {}).get("id"),
                "state_id": state_id,
                "zone_id": zone_id,
                "haritha_mithram_id": (row.get("haritha_mithram_id") or "").strip() or None,
                "vehicle_access": _parse_bool(row.get("vehicle_access"), True),
                "vehicle_type": vt or None,
                "waste_types": [],
                "service_frequency": freq,
                "customer_type": ctype,
                "preferred_service_category": None,
                "package_id": None,
                "service_status": "active",
                "phone_normalized": phone_n,
                "email_normalized": email_n,
                "name_normalized": name_n,
                "customer_code": customer_code,
                "status": "pending_verification",
                "source": "csv_import",
                # Iter 88 — flag partial-import rows so verifiers can filter
                # them (`needs_geo_fill=True` when lsgd/ward missing).
                "needs_geo_fill": not (lsgd and ward),
                "gps_set": lat is not None and lng is not None,
                "created_at": now_iso(),
                "registered_at": now_iso(),
                "registered_by_type": user["role"],
                "registered_by_id": user["id"],
                "registered_by_name": user.get("name") or user.get("email"),
                "created_by": user["id"],
                "duplicate_flag": {"hard": False, "soft": False, "soft_matches": []},
            }
            await db.customers.insert_one(doc)
            created += 1
        except Exception as e:
            errors.append({"row": i, "error": str(e)})

    await audit(tid, user["id"], "customer.import",
                meta={"created": created, "skipped": skipped,
                       "errors": len(errors), "filename": file.filename})
    return {"created": created, "skipped": skipped, "errors": errors,
             "total_rows": created + skipped + len(errors)}


@router.get("/customers/rejection-reasons")
async def list_rejection_reasons(user: dict = Depends(get_current_user)):
    """Iter 160 — static picklist consumed by the reject-customer modal."""
    return REJECTION_REASONS


@router.get("/customers/rejection-trends")
async def rejection_trends(
    days: int = 90,
    user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER)),
):
    """Iter 160 — aggregate rejected-customer counts by reason code
    over the last N days (1-365). Powers the trends card in the
    verification queue so managers can spot patterns."""
    tid = user["tenant_id"]
    days = max(1, min(int(days or 90), 365))
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    label_by_code = {r["code"]: r["label"] for r in REJECTION_REASONS}
    counts: dict = {r["code"]: 0 for r in REJECTION_REASONS}
    unlabeled = 0
    total = 0
    async for row in db.customers.aggregate([
        {"$match": {"tenant_id": tid, "status": "rejected",
                     "rejected_at": {"$gte": since}}},
        {"$group": {"_id": "$rejected_reason_code", "n": {"$sum": 1}}},
    ]):
        code = row.get("_id"); n = int(row.get("n") or 0)
        total += n
        if code and code in counts:
            counts[code] = n
        else:
            unlabeled += n
    breakdown = [
        {"code": code, "label": label_by_code[code], "count": counts[code]}
        for code in counts
    ]
    breakdown.sort(key=lambda x: x["count"], reverse=True)
    return {"since": since, "days": days, "total": total,
             "unlabeled": unlabeled, "breakdown": breakdown}


@router.get("/customers/{cid}/dues")
async def customer_dues(cid: str, user: dict = Depends(get_current_user)):
    from service_delay import customer_due
    return await customer_due(user["tenant_id"], cid)


@router.get("/customers/{cid}")
async def get_customer(cid: str, user: dict = Depends(get_current_user)):
    c = await db.customers.find_one({"id": cid, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not c:
        raise HTTPException(404, "Not found")
    c["status"] = _canon_status(c.get("status"))
    # Iter 78 — resolve primary_waste_types → names + default schedule
    # so the detail page can render the read-only chip row.
    pw_ids = c.get("primary_waste_types") or []
    if pw_ids:
        wt_rows = await db.waste_types.find(
            {"status": {"$ne": "inactive"}, "tenant_id": user["tenant_id"], "id": {"$in": pw_ids}},
            {"_id": 0, "id": 1, "waste_name": 1, "name": 1, "subcategory": 1},
        ).to_list(50)
        c["primary_waste_names"] = [
            (r.get("waste_name") or r.get("name") or r.get("subcategory"))
            for r in wt_rows
            if r.get("waste_name") or r.get("name") or r.get("subcategory")
        ]
    else:
        c["primary_waste_names"] = []
    c["auto_schedule_frequency"] = c.get("auto_schedule_frequency") or "on_demand"
    return c


@router.patch("/customers/{cid}")
async def patch_customer(cid: str, body: dict = Body(...),
                          user: dict = Depends(require_roles(
                              ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_COORDINATOR))):
    """Iter 139 — inline quick-edit endpoint for the customer list.
    Only these fields are patchable via this route:
    - latitude, longitude (add GPS from the row)
    - package_id (assign or clear a package)
    - service_status, service_frequency, auto_schedule_frequency
    """
    ALLOWED = {"latitude", "longitude", "package_id", "service_status",
                "service_frequency", "auto_schedule_frequency"}
    keys = set((body or {}).keys())
    unknown = keys - ALLOWED
    if unknown:
        raise HTTPException(400, f"Unsupported fields: {', '.join(sorted(unknown))}")
    patch = {k: v for k, v in (body or {}).items() if k in ALLOWED}
    if not patch:
        raise HTTPException(400, "No patchable fields provided")
    tid = user["tenant_id"]
    existing = await db.customers.find_one(
        {"id": cid, "tenant_id": tid}, {"_id": 0, "id": 1},
    )
    if not existing:
        raise HTTPException(404, "Not found")
    if "package_id" in patch and patch["package_id"]:
        # Validate the package exists in this tenant.
        p = await db.packages.find_one(
            {"id": patch["package_id"], "tenant_id": tid}, {"_id": 0, "id": 1},
        )
        if not p:
            raise HTTPException(400, "Invalid package_id")
    if "latitude" in patch and patch["latitude"] is not None:
        try: patch["latitude"] = float(patch["latitude"])
        except Exception: raise HTTPException(400, "latitude must be a number")
    if "longitude" in patch and patch["longitude"] is not None:
        try: patch["longitude"] = float(patch["longitude"])
        except Exception: raise HTTPException(400, "longitude must be a number")
    patch["updated_at"] = now_iso()
    await db.customers.update_one({"id": cid, "tenant_id": tid}, {"$set": patch})
    await audit(tid, user["id"], "customer.patch", cid,
                 meta={"fields": list(patch.keys())})
    return {"success": True, "patched": list(patch.keys())}


@router.put("/customers/{cid}")
async def update_customer(cid: str, body: CustomerIn,
                          user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_COORDINATOR))):
    existing = await db.customers.find_one({"id": cid, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not existing:
        raise HTTPException(404, "Not found")
    phone_n = normalize_phone(body.phone)
    email_n = normalize_email(body.email)
    name_n = normalize_name(body.name)
    if phone_n != existing.get("phone_normalized"):
        await _ensure_unique_phone(user["tenant_id"], phone_n, exclude_id=cid)
    # Strict gate on update too.
    if body.zone_id:
        z = await _resolve_zone(user["tenant_id"], body.zone_id)
        if not z:
            raise HTTPException(400, "zone_id not found")
        zone_id = body.zone_id
    else:
        zone_id = await _require_ward_zone(
            user["tenant_id"], body.ward_id, body.lsgd_id)
    update_payload = body.model_dump()
    # Never regenerate/overwrite the immutable customer_code
    update_payload.pop("customer_code", None)
    # Iter 78 — normalise + validate the admin-side pickup schedule.
    freq_in = update_payload.get("auto_schedule_frequency")
    if freq_in is not None:
        freq = (freq_in or "").strip().lower() or "on_demand"
        if freq not in ("on_demand", "weekly", "alt_weekly", "monthly"):
            raise HTTPException(
                400,
                "auto_schedule_frequency must be one of: on_demand, "
                "weekly, alt_weekly, monthly.",
            )
        update_payload["auto_schedule_frequency"] = freq
    else:
        # Preserve existing value if not sent
        update_payload.pop("auto_schedule_frequency", None)
    update_payload.update({
        "phone_normalized": phone_n,
        "email_normalized": email_n,
        "name_normalized": name_n,
        "zone_id": zone_id,
        # Iter 102 — stamp so the list can sort by "latest edited"
        "updated_at": now_iso(),
        "updated_by": user["id"],
    })
    await db.customers.update_one(
        {"id": cid, "tenant_id": user["tenant_id"]},
        {"$set": update_payload},
    )
    # Sync location/zone changes onto open service requests + tasks so
    # Operations & routing reflect the new mapping immediately.
    location_changed = (
        existing.get("zone_id") != zone_id
        or existing.get("ward_id") != body.ward_id
        or existing.get("lsgd_id") != body.lsgd_id
        or existing.get("district_id") != body.district_id
        or existing.get("address") != body.address
        or existing.get("latitude") != body.latitude
        or existing.get("longitude") != body.longitude
    )
    if location_changed:
        sr_patch = {
            "zone_id": zone_id,
            "ward_id": body.ward_id,
            "lsgd_id": body.lsgd_id,
            "district_id": body.district_id,
            "customer_address": body.address,
            "customer_latitude": body.latitude,
            "customer_longitude": body.longitude,
            "address_synced_at": now_iso(),
        }
        await db.service_requests.update_many(
            {"tenant_id": user["tenant_id"],
              "customer_id": cid,
              "status": {"$in": ["NEW", "QUOTED", "APPROVED",
                                  "SCHEDULED", "IN_PROGRESS"]}},
            {"$set": sr_patch},
        )
        await db.tasks.update_many(
            {"tenant_id": user["tenant_id"],
              "customer_id": cid,
              "status": {"$in": ["pending", "in_progress"]}},
            {"$set": {"zone_id": zone_id, "ward_id": body.ward_id,
                       "address": body.address}},
        )
    await audit(user["tenant_id"], user["id"], "customer.update", cid,
                meta={"location_synced": location_changed})
    return {"success": True, "location_synced": location_changed}


@router.post("/customers/{cid}/verify")
async def verify_customer(cid: str, body: VerifyIn,
                          user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_OFFICE, ROLE_COORDINATOR))):
    # Accept legacy "approved" for backward compat from older frontends.
    raw = (body.decision or "").lower()
    decision = "active" if raw in ("approved", "active") else raw
    if decision not in ("active", "rejected"):
        raise HTTPException(400, "decision must be active (approved) or rejected")
    now = now_iso()
    update: dict = {
        "status": decision,
        "verified_by": user["id"],
        "verified_at": now,
        "verify_note": body.note,
    }
    if decision == "active":
        update["approved_at"] = now
        update["approved_by_id"] = user["id"]
        update["approved_by_name"] = user.get("name") or user.get("email")
        # Iter 160 — clear rejection metadata when a superadmin (or
        # anyone) approves a previously-rejected row so the audit
        # strip stops showing stale rejection details.
        update["rejected_reason_code"] = None
    else:
        # Iter 160 — rejections MUST carry a canonical reason code so
        # ops can filter and trend-track.
        if not body.reason_code:
            raise HTTPException(
                400,
                "reason_code is required when rejecting. Allowed: "
                + ", ".join(r["code"] for r in REJECTION_REASONS),
            )
        update["rejected_at"] = now
        update["rejected_by_id"] = user["id"]
        update["rejected_by_name"] = user.get("name") or user.get("email")
        update["rejected_reason"] = body.note
        update["rejected_reason_code"] = body.reason_code
    res = await db.customers.update_one(
        {"id": cid, "tenant_id": user["tenant_id"]},
        {"$set": update},
    )
    if res.matched_count == 0:
        raise HTTPException(404, "Not found")
    await audit(user["tenant_id"], user["id"], f"customer.verify.{decision}", cid,
                meta={"note": body.note, "reason_code": body.reason_code})
    return {"success": True, "status": decision}


# -------- Merge duplicate into target --------
class MergeIn(BaseModel):
    target_id: str  # existing customer to absorb into


_PROTECTED_FIELDS = {
    "id", "tenant_id", "customer_code", "created_at", "registered_at",
    "registered_by_type", "registered_by_id", "registered_by_name",
    "phone", "phone_normalized", "created_by",
}


@router.post("/customers/{cid}/merge")
async def merge_customer(cid: str, body: MergeIn,
                         user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_COORDINATOR))):
    if cid == body.target_id:
        raise HTTPException(400, "Cannot merge customer into itself")
    tid = user["tenant_id"]
    source = await db.customers.find_one({"id": cid, "tenant_id": tid}, {"_id": 0})
    target = await db.customers.find_one({"id": body.target_id, "tenant_id": tid}, {"_id": 0})
    if not source:
        raise HTTPException(404, "Source not found")
    if not target:
        raise HTTPException(404, "Target not found")

    # Fill any gaps on the target without overwriting existing truthy values
    updates: dict = {}
    for k, v in source.items():
        if k in _PROTECTED_FIELDS:
            continue
        if v in (None, "", [], {}):
            continue
        if not target.get(k):
            updates[k] = v
    if updates:
        await db.customers.update_one(
            {"id": body.target_id, "tenant_id": tid},
            {"$set": {**updates, "updated_at": now_iso()}},
        )
    # Flag source as merged-into target and rejected
    await db.customers.update_one(
        {"id": cid, "tenant_id": tid},
        {"$set": {
            "status": "rejected",
            "merged_into": body.target_id,
            "rejected_reason": "merged",
            "rejected_at": now_iso(),
            "rejected_by_id": user["id"],
            "rejected_by_name": user.get("name") or user.get("email"),
        }},
    )
    await audit(tid, user["id"], "customer.merge", cid,
                meta={"target_id": body.target_id, "filled_fields": list(updates.keys())})
    return {"success": True, "target_id": body.target_id, "filled_fields": list(updates.keys())}


@router.delete("/customers/{cid}")
async def delete_customer(cid: str,
                          user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN))):
    await db.customers.delete_one({"id": cid, "tenant_id": user["tenant_id"]})
    await audit(user["tenant_id"], user["id"], "customer.delete", cid)
    return {"success": True}


class BulkDeleteIn(BaseModel):
    ids: List[str] = Field(default_factory=list)
    all: bool = False
    confirm: str = Field(min_length=1)  # client must echo "DELETE" to proceed


@router.post("/customers/bulk-delete")
async def bulk_delete_customers(
    body: BulkDeleteIn,
    user: dict = Depends(require_roles(ROLE_SUPERADMIN)),
):
    """SUPERADMIN ONLY — wipe selected or all customers in the tenant.
    Client must pass `confirm='DELETE'`. Use with extreme care — this is
    intended for clearing dummy/test data.
    """
    if body.confirm != "DELETE":
        raise HTTPException(400, "confirm must equal 'DELETE' to proceed")
    if not body.all and not body.ids:
        raise HTTPException(400, "Provide ids[] or set all=true")
    tid = user["tenant_id"]
    q: dict = {"tenant_id": tid}
    if not body.all:
        q["id"] = {"$in": body.ids}
    r = await db.customers.delete_many(q)
    await audit(tid, user["id"], "customer.bulk_delete",
                meta={"deleted": r.deleted_count, "all": body.all,
                       "count_requested": len(body.ids)})
    return {"deleted": r.deleted_count}


# ============= 360° Customer Profile =============
class NoteIn(BaseModel):
    body: str = Field(min_length=1, max_length=2000)
    tag: str = "note"  # note | action | followup


@router.get("/customers/{cid}/profile")
async def customer_profile(cid: str, user: dict = Depends(get_current_user)):
    tid = user["tenant_id"]
    c = await db.customers.find_one({"id": cid, "tenant_id": tid}, {"_id": 0})
    if not c:
        raise HTTPException(404, "Not found")

    if c.get("package_id"):
        pkg = await db.packages.find_one(
            {"id": c["package_id"], "tenant_id": tid},
            {"_id": 0, "id": 1, "name": 1, "price": 1,
             "gst_percent": 1, "gst_inclusive": 1},
        )
        if pkg:
            c["package_snapshot"] = pkg

    # Resolve location + zone names so the UI doesn't need extra round-trips.
    loc_ids = [c.get(k) for k in
                ("state_id", "district_id", "lsgd_id", "ward_id")
                if c.get(k)]
    if loc_ids:
        loc_rows = await db.locations.find(
            {"tenant_id": tid, "id": {"$in": loc_ids}},
            {"_id": 0, "id": 1, "name": 1, "type": 1},
        ).to_list(20)
        by_id = {r["id"]: r for r in loc_rows}
        c["state_name"] = (by_id.get(c.get("state_id")) or {}).get("name")
        c["district_name"] = (by_id.get(c.get("district_id")) or {}).get("name")
        c["lsgd_name"] = (by_id.get(c.get("lsgd_id")) or {}).get("name")
        c["ward_name"] = (by_id.get(c.get("ward_id")) or {}).get("name")
    if c.get("zone_id"):
        z = await _resolve_zone(tid, c["zone_id"])
        if z:
            c["zone_name"] = z.get("name")
    # Collection schedule for the customer's zone (if any) — drives service-date logic
    if c.get("zone_id") or c.get("ward_id"):
        sch_q: dict = {"tenant_id": tid}
        ors = []
        if c.get("zone_id"):
            ors.append({"zone_id": c["zone_id"]})
        if c.get("ward_id"):
            ors.append({"ward_id": c["ward_id"]})
        sch_q["$or"] = ors
        days: set = set()
        async for s in db.collection_schedules.find(sch_q, {"_id": 0, "days": 1}):
            for d in s.get("days", []):
                days.add(str(d).strip().lower())
        if days:
            c["collection_schedule_days"] = sorted(days)

    # Activity (audit logs)
    activity = await db.audit_logs.find(
        {"tenant_id": tid, "$or": [{"target": cid}, {"target_id": cid}]}, {"_id": 0}
    ).sort("timestamp", -1).to_list(200)
    for a in activity:
        a["at"] = a.get("at") or a.get("timestamp")

    # Services / tasks
    services = await db.tasks.find(
        {"tenant_id": tid, "customer_id": cid}, {"_id": 0}
    ).sort("date", -1).to_list(500)
    # Iter 259 — customer service history lives mostly in service_requests.
    sr_rows = await db.service_requests.find(
        {"tenant_id": tid, "customer_id": cid, "status": {"$ne": "DELETED"},
         "deleted_at": {"$in": [None, ""]}},
        {"_id": 0, "id": 1, "request_no": 1, "status": 1, "scheduled_date": 1,
         "preferred_date": 1, "created_at": 1, "completed_at": 1, "assigned_staff_id": 1,
         "assigned_staff_name": 1, "service_category": 1, "package_name": 1,
         "invoice_no": 1, "task_id": 1, "cancel_reason": 1},
    ).to_list(1000)
    sr_status = {"NEW": "pending", "SCHEDULED": "in_progress", "COMPLETED": "completed",
                 "CANCELLED": "cancelled", "REJECTED": "cancelled"}
    sr_task_ids = {r.get("task_id") for r in sr_rows if r.get("task_id")}
    services = [t for t in services if t.get("id") not in sr_task_ids] + [{
        **r, "source": "service_request",
        "date": r.get("scheduled_date") or r.get("preferred_date") or (r.get("created_at") or "")[:10],
        "status": sr_status.get(r.get("status"), (r.get("status") or "pending").lower()),
    } for r in sr_rows]
    staff_ids = list({t["assigned_staff_id"] for t in services
                      if t.get("assigned_staff_id") and not t.get("assigned_staff_name")})
    if staff_ids:
        names = {u["id"]: u.get("name") or u.get("email") async for u in db.users.find(
            {"id": {"$in": staff_ids}}, {"_id": 0, "id": 1, "name": 1, "email": 1})}
        for t in services:
            t.setdefault("assigned_staff_name", names.get(t.get("assigned_staff_id")))
    services.sort(key=lambda t: t.get("date") or "", reverse=True)
    svc_counts = {"pending": 0, "in_progress": 0, "completed": 0, "missed": 0, "cancelled": 0}
    for t in services:
        svc_counts[t.get("status", "pending")] = svc_counts.get(t.get("status", "pending"), 0) + 1

    # Waste (QR bags)
    bags = await db.qr_bags.find(
        {"tenant_id": tid, "customer_id": cid}, {"_id": 0}
    ).sort("collected_at", -1).to_list(500)
    total_kg = sum((b.get("collected_weight_kg") or b.get("weight_kg") or 0) for b in bags)
    total_co2 = sum(b.get("co2_kg", 0) for b in bags)
    by_waste: dict = {}
    for b in bags:
        wt_id = b.get("waste_type_id", "unknown")
        by_waste.setdefault(wt_id, {"kg": 0, "co2": 0, "bags": 0})
        by_waste[wt_id]["kg"] += b.get("collected_weight_kg") or b.get("weight_kg") or 0
        by_waste[wt_id]["co2"] += b.get("co2_kg") or 0
        by_waste[wt_id]["bags"] += 1
    # resolve waste type names
    wt_ids = list(by_waste.keys())
    if wt_ids:
        wts = await db.waste_types.find(
            {"id": {"$in": wt_ids}, "tenant_id": tid}, {"_id": 0, "id": 1, "waste_name": 1, "category": 1}
        ).to_list(100)
        wt_map = {w["id"]: w.get("waste_name") or w.get("category") or "Waste" for w in wts}
        for wid in list(by_waste.keys()):
            by_waste[wt_map.get(wid, wid)] = by_waste.pop(wid)

    # Payments
    invoices = await db.invoices.find(
        {"tenant_id": tid, "customer_id": cid}, {"_id": 0}
    ).sort("created_at", -1).to_list(200)
    paid = [i for i in invoices if i.get("payment_status") == "paid"]
    unpaid = [i for i in invoices if i.get("payment_status") not in ("paid", "draft", "cancelled", "void")]
    total_paid = sum(i.get("total", 0) for i in paid)
    total_due = round(sum(float(i["balance_due"]) if i.get("balance_due") is not None
                          else float(i.get("total") or 0) for i in unpaid), 2)
    payments = await db.payments.find(
        {"tenant_id": tid, "customer_id": cid}, {"_id": 0}
    ).sort("created_at", -1).to_list(200)

    # Complaints
    tickets = await db.tickets.find(
        {"tenant_id": tid, "customer_id": cid}, {"_id": 0}
    ).sort("created_at", -1).to_list(100)

    # Risk — use alerts targeted at this customer or their bags
    bag_ids = [b["id"] for b in bags if b.get("id")]
    alerts_q: dict = {"tenant_id": tid,
                       "$or": [{"customer_id": cid}, {"target_id": cid}]}
    if bag_ids:
        alerts_q["$or"].append({"target_id": {"$in": bag_ids}})
    alerts = await db.alerts.find(alerts_q, {"_id": 0}).sort("created_at", -1).to_list(100)
    open_alerts = [a for a in alerts if a.get("status") != "resolved"]
    # simple compliance score: 100 - (open_alerts * 10) - (missed_services * 5)
    score = 100 - min(60, len(open_alerts) * 10) - min(30, svc_counts.get("missed", 0) * 5)
    score = max(0, score)

    # Communications
    comms = await db.communications.find(
        {"tenant_id": tid, "customer_id": cid}, {"_id": 0}
    ).sort("created_at", -1).to_list(200)

    # Notes
    notes = await db.customer_notes.find(
        {"tenant_id": tid, "customer_id": cid}, {"_id": 0}
    ).sort("created_at", -1).to_list(200)

    return {
        "customer": c,
        "activity": activity,
        "services": {"counts": svc_counts, "items": services[:100]},
        "waste": {
            "total_kg": round(total_kg, 2),
            "total_co2_kg": round(total_co2, 2),
            "total_bags": len(bags),
            "by_waste": by_waste,
        },
        "payments": {
            "invoices": invoices,
            "paid_count": len(paid), "unpaid_count": len(unpaid),
            "total_paid": round(total_paid, 2),
            "total_due": round(total_due, 2),
            "transactions": payments,
        },
        "qr_bags": bags[:100],
        "complaints": tickets,
        "risk": {
            "score": score,
            "open_alerts": len(open_alerts),
            "alerts": alerts,
        },
        "communications": comms,
        "notes": notes,
    }


@router.get("/customers/{cid}/notes")
async def list_notes(cid: str, user: dict = Depends(get_current_user)):
    return await db.customer_notes.find(
        {"tenant_id": user["tenant_id"], "customer_id": cid}, {"_id": 0}
    ).sort("created_at", -1).to_list(200)


@router.get("/customers/{cid}/special-collection-dates")
async def customer_special_collection_dates(cid: str,
                                              user: dict = Depends(get_current_user)):
    """Upcoming special-collection dates that apply to this customer — shown
    in the CRM/office create-SR flow as an info banner."""
    from master_routes import get_customer_special_dates
    rows = await get_customer_special_dates(user["tenant_id"], cid,
                                             upcoming_only=True)
    return {"rules": rows}


@router.get("/customers/{cid}/special-zones")
async def customer_special_zones(cid: str,
                                    user: dict = Depends(get_current_user)):
    """Which named special-health-zone groups this customer belongs to.
    Used for chip display on the customer detail page."""
    from master_routes import get_customer_special_zones
    zones = await get_customer_special_zones(user["tenant_id"], cid)
    return {"zones": zones}




@router.post("/customers/{cid}/notes")
async def create_note(cid: str, body: NoteIn,
                      user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_OFFICE, ROLE_COORDINATOR))):
    c = await db.customers.find_one({"id": cid, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not c:
        raise HTTPException(404, "Customer not found")
    doc = {
        "id": new_id(),
        "tenant_id": user["tenant_id"],
        "customer_id": cid,
        "body": body.body,
        "tag": body.tag,
        "author_id": user["id"],
        "author_name": user.get("name") or user.get("email"),
        "created_at": now_iso(),
    }
    await db.customer_notes.insert_one(doc)
    await audit(user["tenant_id"], user["id"], "customer.note.add", cid,
                meta={"tag": body.tag})
    doc.pop("_id", None)
    return doc



@router.post("/customers/backfill-zones")
async def backfill_zones(
    user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN)),
):
    """Sweep over every customer in the tenant and assign `zone_id` from
    `health_zone_wards` whenever a mapping exists. Returns counts so the admin
    can see exactly how many were fixed and how many wards still need mapping.

    Use this after adding new wards to operational zones."""
    tid = user["tenant_id"]
    fixed = 0
    cleared = 0  # zone_id set but ward no longer mapped
    no_ward = 0
    unmapped_wards: dict[str, int] = {}
    cursor = db.customers.find(
        {"tenant_id": tid},
        {"_id": 0, "id": 1, "ward_id": 1, "zone_id": 1, "ward_name": 1},
    )
    async for c in cursor:
        if not c.get("ward_id"):
            no_ward += 1
            continue
        link = await db.health_zone_wards.find_one(
            {"tenant_id": tid, "ward_id": c["ward_id"]},
            {"_id": 0, "zone_id": 1},
        )
        if link:
            target = link["zone_id"]
            if c.get("zone_id") != target:
                await db.customers.update_one(
                    {"id": c["id"]}, {"$set": {"zone_id": target}})
                fixed += 1
        else:
            if c.get("zone_id"):
                await db.customers.update_one(
                    {"id": c["id"]}, {"$set": {"zone_id": None}})
                cleared += 1
            unmapped_wards[c["ward_id"]] = unmapped_wards.get(c["ward_id"], 0) + 1
    # Resolve names for unmapped wards (top 20 only, for the response)
    top = sorted(unmapped_wards.items(), key=lambda x: -x[1])[:20]
    name_map: dict[str, str] = {}
    if top:
        rows = await db.locations.find(
            {"tenant_id": tid, "id": {"$in": [w for w, _ in top]}},
            {"_id": 0, "id": 1, "name": 1},
        ).to_list(50)
        name_map = {r["id"]: r.get("name") for r in rows}
    await audit(tid, user["id"], "customers.backfill_zones", "tenant",
                meta={"fixed": fixed, "cleared": cleared, "no_ward": no_ward,
                       "unmapped_wards_count": len(unmapped_wards)})
    return {
        "fixed": fixed,
        "cleared": cleared,
        "no_ward": no_ward,
        "unmapped_wards_count": len(unmapped_wards),
        "unmapped_wards_top": [
            {"ward_id": wid, "ward_name": name_map.get(wid, wid),
              "customer_count": cnt}
            for wid, cnt in top
        ],
    }


@router.delete("/customers/{cid}/notes/{nid}")
async def delete_note(cid: str, nid: str,
                       user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_COORDINATOR))):
    await db.customer_notes.delete_one(
        {"id": nid, "tenant_id": user["tenant_id"], "customer_id": cid}
    )
    return {"success": True}


# ============= Public OTP + Register (no auth) =============
@router.get("/public/waste-types")
async def public_waste_types(request: Request, category: str = "D-BMW"):
    """Iter 73 — expose the waste-type catalogue (defaults to D-BMW) so
    the public registration form can render the "Your primary waste"
    multi-select. Returns only id + name for each type; no PII, no
    price. Category defaults to D-BMW per user request but the query
    param stays open for future forms (D-Municipal, C-Rec, etc.)."""
    import os
    tenant_id = request.headers.get("X-Tenant-Id") or os.environ.get(
        "DEFAULT_TENANT_ID", "tenant_rescigo_default",
    )
    rows = await db.waste_types.find(
        {"status": {"$ne": "inactive"}, "tenant_id": tenant_id, "category": category},
        {"_id": 0, "id": 1, "waste_name": 1, "name": 1, "subcategory": 1},
    ).sort("waste_name", 1).to_list(500)
    return [
        {"id": r["id"],
          "name": (r.get("waste_name") or r.get("name")
                    or r.get("subcategory") or category)}
        for r in rows
    ]


@router.get("/public/locations")
async def public_locations(request: Request):
    import os
    tenant_id = request.headers.get("X-Tenant-Id") or os.environ.get(
        "DEFAULT_TENANT_ID", "tenant_rescigo_default"
    )
    return await db.locations.find(
        {"tenant_id": tenant_id},
        {"_id": 0, "id": 1, "name": 1, "type": 1, "parent_id": 1,
         "lsgd_type": 1, "ward_no": 1},
    ).to_list(5000)


@router.get("/public/customer-name/{cid}")
async def public_customer_name(cid: str, request: Request):
    """No-auth lookup so the public registration page can show the
    referrer's name in the welcome banner. Returns first name only for privacy."""
    import os
    tenant_id = request.headers.get("X-Tenant-Id") or os.environ.get(
        "DEFAULT_TENANT_ID", "tenant_rescigo_default")
    c = await db.customers.find_one(
        {"$or": [{"id": cid}, {"customer_code": cid}], "tenant_id": tenant_id}, {"_id": 0, "name": 1, "id": 1})
    if not c:
        raise HTTPException(404, "Not found")
    full = (c.get("name") or "").strip()
    first = full.split()[0] if full else "a Rescigo customer"
    return {"name": first}


@router.get("/public/ward-zone/{ward_id}")
async def public_ward_zone(ward_id: str, request: Request):
    """No-auth resolver — given a ward_id, returns the linked Health Zone name
    (or 404 if not mapped). Drives the auto-filled "Health Zone" field on the
    public registration page and admin Customer form."""
    import os as _os
    tenant_id = request.headers.get("X-Tenant-Id") or _os.environ.get(
        "DEFAULT_TENANT_ID", "tenant_rescigo_default")
    link = await db.health_zone_wards.find_one(
        {"tenant_id": tenant_id, "ward_id": ward_id},
        {"_id": 0, "zone_id": 1},
    )
    if not link:
        raise HTTPException(404, "This ward is not mapped to any Health Zone")
    z = await _resolve_zone(tenant_id, link["zone_id"])
    if not z:
        raise HTTPException(404, "Mapped zone is missing — contact admin")
    return {"zone_id": z["id"], "zone_name": z.get("name")}


@router.post("/public/otp/request")
async def otp_request(body: OTPRequestIn, request: Request):
    tenant_id = request.headers.get("X-Tenant-Id")
    if not tenant_id:
        # fallback default tenant
        import os
        tenant_id = os.environ.get("DEFAULT_TENANT_ID", "tenant_rescigo_default")

    # ── Duplicate-account check ──────────────────────────────────────
    # Per the registration spec: BEFORE sending OTP, reject if an active
    # account already exists for this phone. Returns 409 with a structured
    # body the frontend uses to render the "already exists" modal.
    phone_n = normalize_phone(body.phone)
    if phone_n:
        existing = await db.customers.find_one(
            {"tenant_id": tenant_id, "phone_normalized": phone_n,
             "approval_status": {"$ne": "rejected"}},
            {"_id": 0, "id": 1, "name": 1, "approval_status": 1},
        )
        if existing:
            raise HTTPException(409, {
                "code": "phone_already_registered",
                "message": "An account already exists with this mobile number. "
                            "Please login to continue or register using a "
                            "different mobile number.",
                "login_url": "/me/login",
            })

    # ── OTP settings: decide which channels to dispatch on ──────────
    from otp_settings_routes import get_settings as _get_otp_settings
    settings = await _get_otp_settings(tenant_id)
    send_mobile = bool(settings.get("mobile_enabled") or settings.get("dual_enabled"))
    send_email = bool(settings.get("email_enabled") or settings.get("dual_enabled"))
    if settings.get("dual_enabled") and not body.email:
        raise HTTPException(400,
            "Email is required when dual OTP verification is enabled. "
            "Please provide an email address.")

    otp = "".join(str(secrets.randbelow(10)) for _ in range(6))
    await db.otps.update_one(
        {"tenant_id": tenant_id, "phone": body.phone},
        {"$set": {"tenant_id": tenant_id, "phone": body.phone,
                  "email": (body.email or "").strip().lower() or None,
                  "otp": otp,
                  "channels": {"mobile": send_mobile, "email": send_email},
                  "created_at": now_iso(), "verified": False}},
        upsert=True,
    )

    # Best-effort email dispatch when email channel is on.
    if send_email and body.email:
        try:
            from email_service import send_email as _send_email
            html = f"""
                <div style="font-family:system-ui,sans-serif;max-width:560px;margin:0 auto;padding:24px">
                  <div style="font-size:13px;letter-spacing:.18em;text-transform:uppercase;color:#5C5A55">Rescigo · Sign up</div>
                  <h2 style="font-family:Georgia,serif;font-size:22px;margin:8px 0 16px;color:#1A1A1A">
                    Your verification code
                  </h2>
                  <div style="font-size:32px;letter-spacing:8px;font-weight:700;color:#2D5A27;
                              background:#F4F8F2;border:1px solid #E5E2D9;border-radius:8px;
                              padding:18px;text-align:center;font-family:monospace">{otp}</div>
                  <p style="color:#5C5A55;font-size:13px;line-height:1.55;margin-top:18px">
                    Enter this 6-digit code on the registration page to confirm your account.
                    The code expires in 10 minutes.
                  </p>
                  <p style="color:#8A8780;font-size:11px;margin-top:24px">
                    If you didn't request this, you can safely ignore this email.
                  </p>
                </div>
            """
            await _send_email(
                to=body.email,
                subject=f"Rescigo · {otp} verification code",
                html=html, template_kind="customer_signup_otp",
                tenant_id=tenant_id, tags=[{"name": "kind", "value": "signup_otp"}],
            )
        except Exception:
            logger.exception("signup OTP email failed")

    # Mobile gateway is still mocked; return dev_otp only when the mobile
    # channel was enabled so QA can paste it.
    resp: dict = {"sent": True,
                   "channels": {"mobile": send_mobile, "email": send_email}}
    if send_mobile:
        from sms_gateway import deliver_otp
        sms = await deliver_otp(tenant_id, body.phone, otp, "signup")
        resp.update(sms)
        resp["channels"]["mobile"] = "sms" in sms["sent_via"]
        if send_email and body.email:
            resp.pop("dev_otp", None)
    return resp


@router.post("/public/otp/verify")
async def otp_verify(body: OTPVerifyIn, request: Request):
    tenant_id = request.headers.get("X-Tenant-Id")
    if not tenant_id:
        import os
        tenant_id = os.environ.get("DEFAULT_TENANT_ID", "tenant_rescigo_default")
    doc = await db.otps.find_one({"tenant_id": tenant_id, "phone": body.phone}, {"_id": 0})
    if not doc or doc.get("otp") != body.otp:
        raise HTTPException(400, "Invalid OTP")
    await db.otps.update_one({"tenant_id": tenant_id, "phone": body.phone},
                             {"$set": {"verified": True, "verified_at": now_iso()}})
    return {"verified": True}


@router.post("/public/register")
async def public_register(body: PublicRegisterIn, request: Request):
    import os
    tenant_id = request.headers.get("X-Tenant-Id") or os.environ.get("DEFAULT_TENANT_ID",
                                                                      "tenant_rescigo_default")
    # verify OTP
    otp_doc = await db.otps.find_one({"tenant_id": tenant_id, "phone": body.phone}, {"_id": 0})
    if not otp_doc or not otp_doc.get("verified") or otp_doc.get("otp") != body.otp:
        raise HTTPException(400, "OTP not verified")
    if not (-90 <= body.latitude <= 90) or not (-180 <= body.longitude <= 180):
        raise HTTPException(400, "Invalid GPS")
    norm, hard, soft = await _build_normalized_and_detect(tenant_id, body)
    lsgd_name = await _resolve_lsgd_name(tenant_id, body.lsgd_id)
    customer_code = await generate_customer_code(tenant_id, lsgd_name)
    # Iter 220 — for public self-signup, do NOT hard-fail if the selected
    # ward has no Health Zone mapping yet. The customer lands in
    # `pending_verification` and admin assigns the zone during verification.
    # Hygiene remains locked until verification anyway (see frontend gate).
    zone_id = await _auto_map_zone(tenant_id, body.ward_id) if body.ward_id else None
    payload = body.model_dump(exclude={"otp", "pin"})
    # Pop the referral inputs — `attach_referral_meta` resolves them into
    # `referred_by_customer_id` / `partner_*` / `registration_source`.
    ref_code = payload.pop("referred_by_code", None)
    partner_id_in = payload.pop("partner_id", None)
    # Iter 138 — Hash the customer's chosen 6-digit passcode. Login
    # after registration is PIN-based; OTP is used only for reset flows.
    pin_hash: Optional[str] = None
    if body.pin:
        pin_raw = body.pin.strip()
        if not (pin_raw.isdigit() and len(pin_raw) == 6):
            raise HTTPException(400, "PIN must be exactly 6 digits")
        from core import hash_password
        pin_hash = hash_password(pin_raw)
    duplicate_flag = {
        "hard": False,
        "soft": soft["matched"],
        "soft_matches": [
            {"id": m["id"], "name": m.get("name"),
             "customer_code": m.get("customer_code"),
             "reasons": m.get("reasons", []),
             "similarity": m.get("similarity")}
            for m in soft.get("matches", [])
        ],
    }
    doc = {
        "id": new_id(),
        "tenant_id": tenant_id,
        **payload,
        **norm,
        "customer_code": customer_code,
        "zone_id": zone_id,
        "status": "pending_verification",
        "source": "self",
        "created_at": now_iso(),
        "registered_at": now_iso(),
        "registered_by_type": "self",
        "registered_by_id": None,
        "registered_by_name": body.name,
        "duplicate_flag": duplicate_flag,
        # Iter 138 — customer PIN for post-registration logins.
        "pin_hash": pin_hash,
    }
    # Attribute referral / partner from URL params (sets registration_source).
    from referral_routes import attach_referral_meta
    await attach_referral_meta(tenant_id, doc, ref_code, partner_id_in)
    await db.customers.insert_one(doc)
    await audit(tenant_id, "public", "customer.self_register", doc["id"],
                meta={"phone": body.phone, "soft_dup": soft["matched"],
                       "referred_by": doc.get("referred_by_customer_id"),
                       "partner_id": doc.get("partner_id"),
                       "registration_source": doc.get("registration_source")})
    doc.pop("_id", None)
    # clear OTP
    await db.otps.delete_one({"tenant_id": tenant_id, "phone": body.phone})
    return doc


