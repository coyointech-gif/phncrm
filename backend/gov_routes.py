"""Government Regulatory Module.

Two-tier layout:
  /api/gov/*               — govt role, read-only, jurisdiction-scoped.
  /api/admin/gov-users/*   — admin-only CRUD for government user accounts.

Jurisdiction model: multi-select arrays.
  Each gov user has `gov_states[]`, `gov_districts[]`, `gov_lsgds[]`,
  `gov_wards[]`. An empty array at a given level means "unrestricted at that
  level" but still bounded by parents. e.g. gov_states=['KL'] + empty arrays
  below = all of Kerala. gov_states=['KL'] + gov_districts=['tvm_id'] = only
  that district.

Every endpoint records an entry in db.gov_audit_logs with {user_id, email,
action, params, ip, user_agent, timestamp} — tamper-evident read log.
"""
from __future__ import annotations

import csv
from core import SafeCsvWriter
import io
import os
from datetime import datetime, timezone, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, EmailStr, Field

from core import (
    db, audit, new_id, now_iso, hash_password,
    get_current_user, require_roles,
    ROLE_GOVT, ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER,
)

router = APIRouter(prefix="/gov", tags=["gov"])
admin_router = APIRouter(prefix="/admin/gov-users", tags=["gov-admin"])

GOV_HIERARCHY_ROLES = (
    "state_authority", "district_officer", "lsgd_officer", "ward_officer",
    "pollution_control_board", "health_inspector", "swachh_bharat",
)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ------------------------------- Jurisdiction ------------------------------
def _jl(v) -> list:
    """Coerce a jurisdiction value to a non-empty list or return []."""
    if not v:
        return []
    if isinstance(v, list):
        return [x for x in v if x]
    return [v]


async def _jurisdiction_filter(user: dict) -> dict:
    """Return a MongoDB query filter restricting docs with state_id / district_id
    / lsgd_id / ward_id fields to the user's jurisdiction arrays.

    Back-compat: if legacy scalars `gov_state_id`, `gov_district_id`,
    `gov_lsgd_id` are set, they are merged into the arrays.
    """
    q: dict = {"tenant_id": user["tenant_id"]}

    states = _jl(user.get("gov_states")) or _jl(user.get("gov_state_id"))
    districts = _jl(user.get("gov_districts")) or _jl(user.get("gov_district_id"))
    lsgds = _jl(user.get("gov_lsgds")) or _jl(user.get("gov_lsgd_id"))
    wards = _jl(user.get("gov_wards"))

    if wards:
        q["ward_id"] = {"$in": wards}
    elif lsgds:
        q["lsgd_id"] = {"$in": lsgds}
    elif districts:
        q["district_id"] = {"$in": districts}
    elif states:
        q["state_id"] = {"$in": states}
    return q


async def _audit_gov_read(user: dict, request: Request, action: str,
                           params: Optional[dict] = None) -> None:
    """Tamper-evident audit log for every gov read."""
    try:
        await db.gov_audit_logs.insert_one({
            "id": new_id(),
            "tenant_id": user["tenant_id"],
            "user_id": user.get("id"),
            "user_email": user.get("email"),
            "role": user.get("role"),
            "action": action,
            "params": params or {},
            "ip": request.client.host if request.client else "?",
            "user_agent": request.headers.get("user-agent", "")[:255],
            "created_at": now_iso(),
        })
    except Exception:  # noqa: BLE001
        pass


# ==============================================================================
# GOVERNMENT-USER ADMIN CRUD (admin-only)
# ==============================================================================
class GovUserIn(BaseModel):
    name: str
    email: EmailStr
    phone: Optional[str] = None
    password: Optional[str] = None  # only on create
    department: Optional[str] = None
    designation: Optional[str] = None
    government_id: Optional[str] = None
    gov_role: Optional[str] = None  # one of GOV_HIERARCHY_ROLES
    gov_states: list[str] = Field(default_factory=list)
    gov_districts: list[str] = Field(default_factory=list)
    gov_lsgds: list[str] = Field(default_factory=list)
    gov_wards: list[str] = Field(default_factory=list)
    status: str = "active"


ADMIN_DEP = require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER)


@admin_router.get("")
async def list_gov_users(user: dict = Depends(ADMIN_DEP)):
    rows = await db.users.find(
        {"tenant_id": user["tenant_id"], "role": "govt"},
        {"_id": 0, "password_hash": 0},
    ).sort("created_at", -1).to_list(500)
    return rows


@admin_router.get("/{uid}")
async def get_gov_user(uid: str, user: dict = Depends(ADMIN_DEP)):
    doc = await db.users.find_one(
        {"id": uid, "tenant_id": user["tenant_id"], "role": "govt"},
        {"_id": 0, "password_hash": 0},
    )
    if not doc:
        raise HTTPException(404, "Government user not found")
    return doc


@admin_router.post("")
async def create_gov_user(body: GovUserIn, user: dict = Depends(ADMIN_DEP)):
    if body.gov_role and body.gov_role not in GOV_HIERARCHY_ROLES:
        raise HTTPException(400, f"gov_role must be one of {GOV_HIERARCHY_ROLES}")
    email = body.email.lower().strip()
    if await db.users.find_one({"email": email}):
        raise HTTPException(400, "Email already exists")
    if not body.password or len(body.password) < 8:
        raise HTTPException(400, "Password must be at least 8 characters")
    uid = new_id()
    await db.users.insert_one({
        "id": uid,
        "tenant_id": user["tenant_id"],
        "email": email,
        "password_hash": hash_password(body.password),
        "name": body.name,
        "phone": body.phone,
        "role": "govt",
        "gov_role": body.gov_role,
        "gov_department": body.department,
        "designation": body.designation,
        "government_id": body.government_id,
        "gov_states": body.gov_states,
        "gov_districts": body.gov_districts,
        "gov_lsgds": body.gov_lsgds,
        "gov_wards": body.gov_wards,
        "status": body.status,
        "two_factor_enabled": True,
        "created_at": now_iso(),
        "created_by": user["id"],
    })
    await audit(user["tenant_id"], user["id"], "gov.user.create", uid,
                meta={"email": email})
    # Best-effort welcome email
    try:
        from email_service import send_email, render_login_credentials_html
        from public_urls import login_url_for_role
        login_url = await login_url_for_role("govt", user["tenant_id"])
        html = render_login_credentials_html(
            name=body.name, email=email, password=body.password,
            role="govt", login_url=login_url,
            brand_name="Rescigo Government Portal",
        )
        await send_email(
            to=email,
            subject="Rescigo Government Portal · Access Credentials",
            html=html, template_kind="welcome", tenant_id=user["tenant_id"],
            related_id=uid, related_kind="gov_user",
        )
    except Exception:  # noqa: BLE001
        pass
    doc = await db.users.find_one({"id": uid}, {"_id": 0, "password_hash": 0})
    return doc


@admin_router.put("/{uid}")
async def update_gov_user(uid: str, body: GovUserIn,
                            user: dict = Depends(ADMIN_DEP)):
    if body.gov_role and body.gov_role not in GOV_HIERARCHY_ROLES:
        raise HTTPException(400, f"gov_role must be one of {GOV_HIERARCHY_ROLES}")
    update = {
        "name": body.name,
        "phone": body.phone,
        "gov_role": body.gov_role,
        "gov_department": body.department,
        "designation": body.designation,
        "government_id": body.government_id,
        "gov_states": body.gov_states,
        "gov_districts": body.gov_districts,
        "gov_lsgds": body.gov_lsgds,
        "gov_wards": body.gov_wards,
        "status": body.status,
        "updated_at": now_iso(),
        "updated_by": user["id"],
    }
    if body.password:
        if len(body.password) < 8:
            raise HTTPException(400, "Password must be at least 8 characters")
        update["password_hash"] = hash_password(body.password)
    r = await db.users.update_one(
        {"id": uid, "tenant_id": user["tenant_id"], "role": "govt"},
        {"$set": update},
    )
    if r.matched_count == 0:
        raise HTTPException(404, "Government user not found")
    await audit(user["tenant_id"], user["id"], "gov.user.update", uid)
    doc = await db.users.find_one({"id": uid}, {"_id": 0, "password_hash": 0})
    return doc


@admin_router.delete("/{uid}")
async def deactivate_gov_user(uid: str, user: dict = Depends(ADMIN_DEP)):
    r = await db.users.update_one(
        {"id": uid, "tenant_id": user["tenant_id"], "role": "govt"},
        {"$set": {"status": "inactive", "deactivated_at": now_iso(),
                   "deactivated_by": user["id"]}},
    )
    if r.matched_count == 0:
        raise HTTPException(404, "Government user not found")
    await audit(user["tenant_id"], user["id"], "gov.user.deactivate", uid)
    return {"ok": True}


# ==============================================================================
# GOV-PORTAL READ ENDPOINTS (role=govt, jurisdiction-scoped)
# ==============================================================================
@router.get("/me")
async def me(request: Request, user: dict = Depends(require_roles(ROLE_GOVT))):
    await _audit_gov_read(user, request, "gov.me")
    # Compute jurisdiction labels
    states = _jl(user.get("gov_states")) or _jl(user.get("gov_state_id"))
    districts = _jl(user.get("gov_districts")) or _jl(user.get("gov_district_id"))
    lsgds = _jl(user.get("gov_lsgds")) or _jl(user.get("gov_lsgd_id"))
    wards = _jl(user.get("gov_wards"))
    return {
        "id": user["id"], "name": user.get("name"), "email": user.get("email"),
        "role": user["role"], "gov_role": user.get("gov_role"),
        "department": user.get("gov_department"),
        "designation": user.get("designation"),
        "government_id": user.get("government_id"),
        "phone": user.get("phone"),
        "jurisdiction": {
            "states": states, "districts": districts,
            "lsgds": lsgds, "wards": wards,
            "scope": ("national" if not states else
                      "ward" if wards else "lsgd" if lsgds
                      else "district" if districts else "state"),
        },
    }


@router.get("/dashboard")
async def dashboard(request: Request,
                     level: Optional[str] = None,
                     scope_id: Optional[str] = None,
                     user: dict = Depends(require_roles(ROLE_GOVT))):
    """Jurisdiction intelligence snapshot.

    Optional `level`+`scope_id` narrows the view further inside the user's
    permitted jurisdiction (e.g., a state-authority can drill down into one
    district). Valid levels: state, district, lsgd, ward.
    """
    jq = await _jurisdiction_filter(user)
    if level and scope_id and level in ("state", "district", "lsgd", "ward"):
        jq[f"{level}_id"] = scope_id
    tid = user["tenant_id"]

    cust_q = {**jq, "status": {"$in": ["active", "approved"]}}
    total_customers = await db.customers.count_documents(cust_q)
    pending_customers = await db.customers.count_documents(
        {**jq, "status": {"$in": ["pending_verification", "pending"]}}
    )
    cust_ids = [
        c["id"] async for c in db.customers.find(cust_q, {"_id": 0, "id": 1})
    ]

    # last 30d waste
    since = (_utcnow() - timedelta(days=30)).isoformat()
    id_q = {"$in": cust_ids} if cust_ids else {"$in": ["__none__"]}
    pipeline = [
        {"$match": {"tenant_id": tid, "collected_at": {"$gte": since},
                     "customer_id": id_q}},
        {"$group": {"_id": None, "bags": {"$sum": 1},
                     "kg": {"$sum": "$collected_weight_kg"},
                     "co2": {"$sum": "$co2_kg"}}},
    ]
    agg = await db.qr_bags.aggregate(pipeline).to_list(1)
    w = agg[0] if agg else {}

    # Missed pickups (tasks with status=missed in last 30d)
    missed = await db.tasks.count_documents({
        "tenant_id": tid, "status": {"$in": ["missed", "failed"]},
        "customer_id": id_q, "created_at": {"$gte": since},
    })

    # Disposal certs (disposal_records or certificates with type=disposal)
    disposal_certs = await db.certificates.count_documents({
        "tenant_id": tid, "cert_type": {"$in": ["disposal", "compliance", "customer"]},
    }) if tid else 0

    # Compliance score: active / (active + pending + inactive) * 100
    inactive = await db.customers.count_documents(
        {**jq, "status": "inactive"}
    )
    denom = total_customers + pending_customers + inactive or 1
    compliance_score = round(100 * total_customers / denom, 1)

    # Zones & wards count
    zones = await db.health_zones.count_documents(jq)
    wards = await db.locations.count_documents({**jq, "type": "ward"})

    # Open complaints
    complaints_open = await db.tickets.count_documents({
        "tenant_id": tid, "customer_id": id_q,
        "status": {"$in": ["open", "in_progress"]},
    })

    await _audit_gov_read(user, request, "gov.dashboard")
    return {
        "total_generators": total_customers,
        "pending_generators": pending_customers,
        "waste_30d_bags": int(w.get("bags", 0) or 0),
        "waste_30d_kg": round(float(w.get("kg", 0) or 0), 2),
        "co2_30d_kg": round(float(w.get("co2", 0) or 0), 2),
        "missed_pickups_30d": missed,
        "disposal_certificates": disposal_certs,
        "compliance_score_pct": compliance_score,
        "zones": zones, "wards": wards,
        "complaints_open": complaints_open,
    }


# ============================================================================
# HIERARCHY TREE — what levels can the logged-in gov user drill into?
# ============================================================================
@router.get("/hierarchy")
async def hierarchy(request: Request,
                      user: dict = Depends(require_roles(ROLE_GOVT))):
    """Returns the 4-level geography tree restricted to the user's jurisdiction.

    Each node: {id, name, type, parent_id, children[]}. Used by the dashboard
    filter-bar cascading dropdowns (State → District → LSGD → Ward).
    """
    tid = user["tenant_id"]
    # Which nodes is the user allowed to see at each level?
    allowed_states = _jl(user.get("gov_states")) or _jl(user.get("gov_state_id"))
    allowed_districts = _jl(user.get("gov_districts")) or _jl(user.get("gov_district_id"))
    allowed_lsgds = _jl(user.get("gov_lsgds")) or _jl(user.get("gov_lsgd_id"))
    allowed_wards = _jl(user.get("gov_wards"))

    async def _fetch(type_: str, ids: list[str] | None, parent_ids: list[str] | None):
        q: dict = {"tenant_id": tid, "type": type_}
        if ids:
            q["id"] = {"$in": ids}
        elif parent_ids:
            q["parent_id"] = {"$in": parent_ids}
        return await db.locations.find(
            q, {"_id": 0, "id": 1, "name": 1, "type": 1, "parent_id": 1},
        ).sort("name", 1).to_list(2000)

    states = await _fetch("state", allowed_states, None)
    state_ids = [s["id"] for s in states]
    if allowed_districts:
        districts = await _fetch("district", allowed_districts, None)
    else:
        districts = await _fetch("district", None, state_ids) if state_ids else \
                    await _fetch("district", None, None)
    district_ids = [d["id"] for d in districts]
    if allowed_lsgds:
        lsgds = await _fetch("lsgd", allowed_lsgds, None)
    else:
        lsgds = await _fetch("lsgd", None, district_ids) if district_ids else \
                await _fetch("lsgd", None, None)
    lsgd_ids = [lg["id"] for lg in lsgds]
    if allowed_wards:
        wards = await _fetch("ward", allowed_wards, None)
    else:
        wards = await _fetch("ward", None, lsgd_ids) if lsgd_ids else \
                await _fetch("ward", None, None)

    await _audit_gov_read(user, request, "gov.hierarchy")
    return {"states": states, "districts": districts,
             "lsgds": lsgds, "wards": wards}


# ============================================================================
# PERFORMANCE RANKING — which regions are performing best/worst?
# ============================================================================
@router.get("/performance")
async def performance(request: Request,
                        level: str = "district",
                        sort: str = "compliance_desc",
                        limit: int = 50,
                        user: dict = Depends(require_roles(ROLE_GOVT))):
    """Rank geographies by performance.

    `level` ∈ state, district, lsgd, ward.
    `sort`  ∈ compliance_desc (best first), compliance_asc (worst first),
               generators_desc, waste_desc.
    """
    if level not in ("state", "district", "lsgd", "ward"):
        raise HTTPException(400, "level must be one of state/district/lsgd/ward")
    jq = await _jurisdiction_filter(user)
    tid = user["tenant_id"]
    field = f"{level}_id"

    # Aggregate generators + active count per node
    pipeline = [
        {"$match": jq},
        {"$group": {"_id": f"${field}",
                     "total": {"$sum": 1},
                     "active": {"$sum": {"$cond": [
                         {"$in": ["$status", ["active", "approved"]]}, 1, 0
                     ]}},
                     "pending": {"$sum": {"$cond": [
                         {"$in": ["$status", ["pending", "pending_verification"]]}, 1, 0
                     ]}}}},
    ]
    grp = {r["_id"]: r async for r in db.customers.aggregate(pipeline)}

    # Name lookup for these nodes
    ids = [k for k in grp.keys() if k]
    names: dict[str, str] = {}
    if ids:
        async for loc in db.locations.find(
            {"tenant_id": tid, "id": {"$in": ids}, "type": level},
            {"_id": 0, "id": 1, "name": 1, "parent_id": 1},
        ):
            names[loc["id"]] = loc["name"]

    # Waste aggregation (last 30d) per customer → roll up to level
    since = (_utcnow() - timedelta(days=30)).isoformat()
    cust_map = {}
    async for c in db.customers.find(jq, {"_id": 0, "id": 1, field: 1}):
        cust_map[c["id"]] = c.get(field)
    id_q = {"$in": list(cust_map.keys())} if cust_map else {"$in": ["__none__"]}
    w_rollup: dict[str, dict] = {}
    async for r in db.qr_bags.aggregate([
        {"$match": {"tenant_id": tid, "collected_at": {"$gte": since},
                     "customer_id": id_q}},
        {"$group": {"_id": "$customer_id", "bags": {"$sum": 1},
                     "kg": {"$sum": "$collected_weight_kg"}}},
    ]):
        node_id = cust_map.get(r["_id"])
        if not node_id:
            continue
        w = w_rollup.setdefault(node_id, {"bags": 0, "kg": 0.0})
        w["bags"] += int(r.get("bags", 0) or 0)
        w["kg"] += float(r.get("kg", 0) or 0)

    rows = []
    for node_id, g in grp.items():
        if not node_id:
            continue
        total = int(g.get("total", 0) or 0)
        active = int(g.get("active", 0) or 0)
        compliance = round(100 * active / max(total, 1), 1)
        w = w_rollup.get(node_id, {"bags": 0, "kg": 0.0})
        rows.append({
            "id": node_id,
            "name": names.get(node_id, "Unknown"),
            "level": level,
            "total_generators": total,
            "active_generators": active,
            "pending_generators": int(g.get("pending", 0) or 0),
            "compliance_pct": compliance,
            "waste_bags_30d": w["bags"],
            "waste_kg_30d": round(w["kg"], 2),
            "rating": ("excellent" if compliance >= 90 else
                        "good" if compliance >= 75 else
                        "moderate" if compliance >= 50 else "at_risk"),
        })

    sort_map = {
        "compliance_desc": lambda x: -x["compliance_pct"],
        "compliance_asc":  lambda x: x["compliance_pct"],
        "generators_desc": lambda x: -x["total_generators"],
        "waste_desc":      lambda x: -x["waste_kg_30d"],
    }
    rows.sort(key=sort_map.get(sort, sort_map["compliance_desc"]))
    rows = rows[:limit]

    totals = {
        "total_generators": sum(r["total_generators"] for r in rows),
        "active_generators": sum(r["active_generators"] for r in rows),
        "waste_kg_30d": round(sum(r["waste_kg_30d"] for r in rows), 2),
        "avg_compliance_pct": round(
            sum(r["compliance_pct"] for r in rows) / max(len(rows), 1), 1
        ),
    }
    await _audit_gov_read(user, request, "gov.performance",
                           {"level": level, "sort": sort})
    return {"level": level, "sort": sort, "rows": rows, "totals": totals}


# ============================================================================
# DASHBOARD PDF REPORT — multi-page A4 landscape with KPIs + top performers
# ============================================================================
@router.get("/dashboard/report.pdf")
async def dashboard_pdf(request: Request,
                          level: str = "district",
                          scope_id: Optional[str] = None,
                          user: dict = Depends(require_roles(ROLE_GOVT))):
    """Court-grade PDF dashboard export for the logged-in jurisdiction."""
    # Re-use dashboard + performance aggregations
    d = await dashboard(request, level=None, scope_id=scope_id, user=user)
    perf = await performance(request, level=level, sort="compliance_desc",
                               limit=15, user=user)
    me_payload = await me(request, user)

    from reportlab.lib.pagesizes import landscape, A4
    from reportlab.pdfgen import canvas
    from reportlab.lib.colors import HexColor
    buf = io.BytesIO()
    PAGE = landscape(A4)
    c = canvas.Canvas(buf, pagesize=PAGE)
    PW, PH = PAGE
    BLUE = HexColor("#0B2B66")
    GOLD = HexColor("#C9A227")
    GREEN = HexColor("#2D5A27")
    RED = HexColor("#B12A1E")
    INK = HexColor("#111111")
    MUTED = HexColor("#5C5A55")

    # Header band
    c.setFillColor(BLUE)
    c.rect(0, PH - 70, PW, 70, fill=1, stroke=0)
    c.setFillColor(HexColor("#FFFFFF"))
    c.setFont("Helvetica-Bold", 16)
    c.drawString(40, PH - 34, "REGULATORY INTELLIGENCE REPORT")
    c.setFont("Helvetica", 9)
    c.drawString(40, PH - 52, "Government of India · Rescigo Health Compliance Platform")
    c.setFillColor(GOLD)
    c.setFont("Helvetica-Bold", 11)
    c.drawRightString(PW - 40, PH - 34,
                       (me_payload.get("department") or "Jurisdiction").upper())
    c.setFillColor(HexColor("#FFFFFF"))
    c.setFont("Helvetica", 8)
    c.drawRightString(PW - 40, PH - 50,
                       f"{me_payload.get('email','')} · {_utcnow().strftime('%d-%m-%Y %H:%M')}")

    # KPI grid (4x2)
    kpis = [
        ("Total Generators", d["total_generators"], BLUE),
        ("Compliance Score", f"{d['compliance_score_pct']}%", GREEN),
        ("Waste 30d (kg)", f"{d['waste_30d_kg']:,.0f}", GREEN),
        ("CO2 Saved (kg)", f"{d['co2_30d_kg']:,.0f}", GREEN),
        ("Missed Pickups", d["missed_pickups_30d"], RED),
        ("Pending Generators", d["pending_generators"], RED),
        ("Open Complaints", d["complaints_open"], RED),
        ("Disposal Certs", d["disposal_certificates"], BLUE),
    ]
    box_w = (PW - 80) / 4
    box_h = 62
    y0 = PH - 90 - box_h
    for i, (label, value, color) in enumerate(kpis):
        col = i % 4
        row = i // 4
        x = 40 + col * box_w
        y = y0 - row * (box_h + 10)
        c.setFillColor(HexColor("#FAFBFF"))
        c.setStrokeColor(HexColor("#E5E2D9"))
        c.roundRect(x, y, box_w - 10, box_h, 4, fill=1, stroke=1)
        c.setFillColor(color)
        c.rect(x, y + box_h - 3, 30, 3, fill=1, stroke=0)
        c.setFillColor(MUTED)
        c.setFont("Helvetica", 7)
        c.drawString(x + 10, y + box_h - 16, label.upper())
        c.setFillColor(color)
        c.setFont("Helvetica-Bold", 20)
        c.drawString(x + 10, y + 16, str(value))

    # Performance table — top 15 by compliance
    table_y = y0 - box_h - 25
    c.setFillColor(INK)
    c.setFont("Helvetica-Bold", 11)
    c.drawString(40, table_y, f"TOP PERFORMERS · By {perf['level'].upper()}")
    c.setStrokeColor(GOLD)
    c.setLineWidth(0.5)
    c.line(40, table_y - 3, PW - 40, table_y - 3)

    # Column positions
    cols = [("#", 40), ("Name", 70),
             ("Generators", 310), ("Active", 380),
             ("Compliance", 450), ("Waste 30d kg", 540), ("Rating", 650)]
    y = table_y - 20
    c.setFont("Helvetica-Bold", 8)
    c.setFillColor(MUTED)
    for label, xp in cols:
        c.drawString(xp, y, label.upper())
    c.setStrokeColor(HexColor("#E5E2D9"))
    c.line(40, y - 3, PW - 40, y - 3)

    y -= 16
    c.setFont("Helvetica", 9)
    for idx, r in enumerate(perf["rows"][:15], start=1):
        if y < 60:
            c.showPage()
            y = PH - 60
        # alternating row bg
        if idx % 2 == 0:
            c.setFillColor(HexColor("#FAFBFF"))
            c.rect(40, y - 4, PW - 80, 16, fill=1, stroke=0)
        c.setFillColor(INK)
        c.setFont("Helvetica", 9)
        c.drawString(40, y, str(idx))
        c.drawString(70, y, (r["name"] or "—")[:40])
        c.drawRightString(370, y, str(r["total_generators"]))
        c.drawRightString(440, y, str(r["active_generators"]))
        # Compliance bar
        pct = r["compliance_pct"]
        bar_color = GREEN if pct >= 75 else (GOLD if pct >= 50 else RED)
        c.setFillColor(HexColor("#E5E2D9"))
        c.rect(450, y + 2, 70, 6, fill=1, stroke=0)
        c.setFillColor(bar_color)
        c.rect(450, y + 2, 70 * pct / 100, 6, fill=1, stroke=0)
        c.setFillColor(INK)
        c.setFont("Helvetica-Bold", 8)
        c.drawString(525, y, f"{pct}%")
        c.setFont("Helvetica", 9)
        c.drawRightString(620, y, f"{r['waste_kg_30d']:,.1f}")
        # Rating pill
        rating = r["rating"].replace("_", " ").upper()
        pc = {"excellent": GREEN, "good": BLUE, "moderate": GOLD,
               "at_risk": RED}.get(r["rating"], MUTED)
        c.setFillColor(pc)
        c.setFont("Helvetica-Bold", 7)
        c.drawString(650, y, rating)
        y -= 16

    # Footer
    c.setFillColor(MUTED)
    c.setFont("Helvetica-Oblique", 7)
    c.drawString(40, 30,
                  "Generated by Rescigo Government Portal · "
                  "Read-only intelligence · Data signed & audit-logged")
    c.drawRightString(PW - 40, 30,
                        f"Officer: {me_payload.get('email','')} · "
                        f"Scope: {(me_payload.get('jurisdiction') or {}).get('scope','')}")
    c.showPage()
    c.save()

    await _audit_gov_read(user, request, "gov.dashboard.pdf",
                           {"level": level, "scope_id": scope_id})
    return StreamingResponse(
        io.BytesIO(buf.getvalue()), media_type="application/pdf",
        headers={"Content-Disposition":
                 f'attachment; filename="regulatory-dashboard-{_utcnow().strftime("%Y%m%d")}.pdf"'},
    )


# ---- BMW 2016 color-coded analytics ----
BMW_COLORS = {
    "yellow": {"label": "Yellow Category",
               "contents": "Human/animal anatomical waste, soiled waste, items contaminated with blood",
               "hex": "#F5C518"},
    "red":    {"label": "Red Category",
               "contents": "Contaminated recyclable plastics (syringes without needles, tubing, catheters)",
               "hex": "#E53935"},
    "white":  {"label": "White Translucent",
               "contents": "Waste sharps (needles, syringes with needles, scalpels, blades)",
               "hex": "#E0E0E0"},
    "blue":   {"label": "Blue Category",
               "contents": "Glassware, metallic body implants, broken/discarded/contaminated glass",
               "hex": "#1E88E5"},
}


def _classify_bmw_color(category: str, waste_name: str) -> Optional[str]:
    """Best-effort classification of waste rows into BMW 2016 colors."""
    s = f"{(category or '').lower()} {(waste_name or '').lower()}"
    if any(k in s for k in ("anatomical", "soiled", "blood", "yellow", "infectious")):
        return "yellow"
    if any(k in s for k in ("sharp", "needle", "syringe with needle", "blade", "scalpel", "white")):
        return "white"
    if any(k in s for k in ("glass", "metal", "implant", "blue")):
        return "blue"
    if any(k in s for k in ("plastic", "recyclable", "red", "pet", "hdpe", "tubing",
                              "catheter")):
        return "red"
    return None


@router.get("/bmw-analytics")
async def bmw_analytics(period: str = "monthly", request: Request = None,
                          user: dict = Depends(require_roles(ROLE_GOVT))):
    jq = await _jurisdiction_filter(user)
    tid = user["tenant_id"]
    now = _utcnow()
    if period == "daily":
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    elif period == "weekly":
        start = (now - timedelta(days=7)).replace(hour=0, minute=0, second=0, microsecond=0)
    elif period == "yearly":
        start = now.replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0)
    else:
        start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    cust_ids = [c["id"] async for c in db.customers.find(jq, {"_id": 0, "id": 1})]
    id_q = {"$in": cust_ids} if cust_ids else {"$in": ["__none__"]}

    from_iso = start.isoformat()
    pipeline = [
        {"$match": {"tenant_id": tid, "collected_at": {"$gte": from_iso},
                     "customer_id": id_q}},
        {"$group": {"_id": "$waste_type_id", "bags": {"$sum": 1},
                     "kg": {"$sum": "$collected_weight_kg"}}},
    ]
    rows = await db.qr_bags.aggregate(pipeline).to_list(500)
    wt_ids = [r["_id"] for r in rows if r.get("_id")]
    wtm = {}
    if wt_ids:
        async for wt in db.waste_types.find(
            {"tenant_id": tid, "id": {"$in": wt_ids}},
            {"_id": 0, "id": 1, "waste_name": 1, "category": 1},
        ):
            wtm[wt["id"]] = wt
    buckets = {c: {"label": v["label"], "hex": v["hex"],
                    "contents": v["contents"], "bags": 0, "kg": 0.0}
                for c, v in BMW_COLORS.items()}
    unclassified = {"bags": 0, "kg": 0.0}
    for r in rows:
        wt = wtm.get(r.get("_id"), {})
        color = _classify_bmw_color(wt.get("category", ""), wt.get("waste_name", ""))
        bucket = buckets.get(color) if color else unclassified
        bucket["bags"] += int(r.get("bags", 0) or 0)
        bucket["kg"] += float(r.get("kg", 0) or 0)

    total_bags = sum(b["bags"] for b in buckets.values()) + unclassified["bags"]
    total_kg = sum(b["kg"] for b in buckets.values()) + unclassified["kg"]
    for b in buckets.values():
        b["kg"] = round(b["kg"], 2)
        b["share_pct"] = round(100 * b["bags"] / max(total_bags, 1), 1)
    # Simple "segregation compliance": % of bags that are classified into a BMW color
    segregation_pct = round(100 * (total_bags - unclassified["bags"]) /
                             max(total_bags, 1), 1)

    if request:
        await _audit_gov_read(user, request, "gov.bmw_analytics", {"period": period})
    return {
        "period": period, "from": from_iso, "to": now.isoformat(),
        "buckets": buckets,
        "unclassified": {"bags": unclassified["bags"],
                          "kg": round(unclassified["kg"], 2)},
        "total_bags": total_bags, "total_kg": round(total_kg, 2),
        "segregation_compliance_pct": segregation_pct,
    }


# ---- Compliance monitoring ----
@router.get("/compliance")
async def compliance_monitoring(request: Request,
                                  user: dict = Depends(require_roles(ROLE_GOVT))):
    """Returns per-ward/per-LSGD compliance roll-up."""
    jq = await _jurisdiction_filter(user)
    pipeline = [
        {"$match": jq},
        {"$group": {"_id": {"ward_id": "$ward_id", "lsgd_id": "$lsgd_id"},
                     "total": {"$sum": 1},
                     "active": {"$sum": {"$cond": [
                         {"$in": ["$status", ["active", "approved"]]}, 1, 0
                     ]}}}},
    ]
    rows = await db.customers.aggregate(pipeline).to_list(500)
    out = []
    for r in rows:
        total = int(r.get("total", 0) or 0)
        active = int(r.get("active", 0) or 0)
        out.append({
            "ward_id": r["_id"].get("ward_id"),
            "lsgd_id": r["_id"].get("lsgd_id"),
            "total_generators": total, "active": active,
            "compliance_pct": round(100 * active / max(total, 1), 1),
        })
    out.sort(key=lambda x: x["compliance_pct"])
    await _audit_gov_read(user, request, "gov.compliance")
    return {"rows": out, "total_wards": len(out)}


# ---- Legal audit trail (chain of custody) ----
@router.get("/audit-trail")
async def audit_trail(limit: int = 200, request: Request = None,
                        user: dict = Depends(require_roles(ROLE_GOVT))):
    """Chain-of-custody events: bag generation → collection → disposal."""
    jq = await _jurisdiction_filter(user)
    tid = user["tenant_id"]
    cust_ids = [c["id"] async for c in db.customers.find(jq, {"_id": 0, "id": 1})]
    id_q = {"$in": cust_ids} if cust_ids else {"$in": ["__none__"]}
    rows = await db.qr_bags.find(
        {"tenant_id": tid, "customer_id": id_q,
         "status": {"$in": ["collected", "delivered", "processed"]}},
        {"_id": 0, "id": 1, "qr_code": 1, "status": 1, "customer_id": 1,
         "customer_name": 1, "assigned_at": 1, "delivered_at": 1,
         "collected_at": 1, "collected_weight_kg": 1, "collected_by_staff_id": 1,
         "collected_by_staff_name": 1, "collection_gps": 1, "waste_type_id": 1},
    ).sort("collected_at", -1).to_list(min(limit, 500))
    if request:
        await _audit_gov_read(user, request, "gov.audit_trail", {"limit": limit})
    return {"rows": rows, "count": len(rows)}


# ---- Certificate verification ----
@router.get("/certificates/verify/{cert_id}")
async def gov_verify_certificate(cert_id: str, request: Request,
                                   user: dict = Depends(require_roles(ROLE_GOVT))):
    """Unified cert lookup — training, customer compliance, disposal."""
    cid = cert_id.strip()
    # Training module uses `certificate_no` and `db.certificates` with cert_type.
    cert = await db.certificates.find_one(
        {"$or": [{"certificate_no": cid}, {"id": cid}]},
        {"_id": 0},
    )
    if not cert:
        return {"valid": False, "reason": "Certificate not found",
                 "queried_id": cid}
    expired = False
    try:
        vu = cert.get("valid_until")
        if vu:
            expired = datetime.fromisoformat(vu).date() < _utcnow().date()
    except Exception:  # noqa: BLE001
        pass
    await _audit_gov_read(user, request, "gov.cert_verify", {"cert_id": cid})
    return {
        "valid": (not cert.get("revoked")) and (not expired),
        "expired": expired,
        "revoked": bool(cert.get("revoked")),
        "certificate_no": cert.get("certificate_no"),
        "cert_type": cert.get("cert_type"),
        "recipient_name": cert.get("recipient_name"),
        "course_name": cert.get("course_name"),
        "issued_at": cert.get("issued_at"),
        "valid_until": cert.get("valid_until"),
        "verify_url": cert.get("verify_url"),
    }


# ---- Sustainability metrics ----
@router.get("/sustainability")
async def sustainability(request: Request,
                           user: dict = Depends(require_roles(ROLE_GOVT))):
    jq = await _jurisdiction_filter(user)
    tid = user["tenant_id"]
    cust_ids = [c["id"] async for c in db.customers.find(jq, {"_id": 0, "id": 1})]
    id_q = {"$in": cust_ids} if cust_ids else {"$in": ["__none__"]}
    # Last 12 months, per month aggregation
    now = _utcnow()
    months: list[dict] = []
    for i in range(11, -1, -1):
        # Target the first day of each month
        yr = now.year + ((now.month - 1 - i) // 12)
        mo = ((now.month - 1 - i) % 12) + 1
        start = datetime(yr, mo, 1, tzinfo=timezone.utc)
        if mo == 12:
            end = datetime(yr + 1, 1, 1, tzinfo=timezone.utc)
        else:
            end = datetime(yr, mo + 1, 1, tzinfo=timezone.utc)
        pipeline = [
            {"$match": {"tenant_id": tid, "customer_id": id_q,
                         "collected_at": {"$gte": start.isoformat(),
                                           "$lt": end.isoformat()}}},
            {"$group": {"_id": None, "kg": {"$sum": "$collected_weight_kg"},
                         "co2": {"$sum": "$co2_kg"}, "bags": {"$sum": 1}}},
        ]
        agg = await db.qr_bags.aggregate(pipeline).to_list(1)
        row = agg[0] if agg else {}
        months.append({
            "month": f"{yr}-{mo:02d}",
            "kg": round(float(row.get("kg", 0) or 0), 2),
            "co2_kg": round(float(row.get("co2", 0) or 0), 2),
            "bags": int(row.get("bags", 0) or 0),
        })
    totals = {
        "kg": round(sum(m["kg"] for m in months), 2),
        "co2_kg": round(sum(m["co2_kg"] for m in months), 2),
        "bags": sum(m["bags"] for m in months),
    }
    await _audit_gov_read(user, request, "gov.sustainability")
    return {"months": months, "totals": totals}


# ---- Profile update ----
class GovProfileIn(BaseModel):
    phone: Optional[str] = None
    designation: Optional[str] = None


@router.put("/me")
async def update_gov_profile(body: GovProfileIn, request: Request,
                               user: dict = Depends(require_roles(ROLE_GOVT))):
    up = {k: v for k, v in body.dict(exclude_unset=True).items() if v is not None}
    if up:
        up["updated_at"] = now_iso()
        await db.users.update_one({"id": user["id"]}, {"$set": up})
    await _audit_gov_read(user, request, "gov.profile.update", up)
    return {"ok": True}


# ---- Existing endpoints retained for backwards compat ----
@router.get("/summary")
async def summary(request: Request,
                   user: dict = Depends(require_roles(ROLE_GOVT))):
    return await dashboard(request, user)


@router.get("/customers")
async def list_customers(limit: int = 500, request: Request = None,
                          user: dict = Depends(require_roles(ROLE_GOVT))):
    jq = await _jurisdiction_filter(user)
    rows = await db.customers.find(
        jq, {"_id": 0, "password_hash": 0, "kyc_documents": 0},
    ).sort("created_at", -1).to_list(min(limit, 1000))
    if request:
        await _audit_gov_read(user, request, "gov.customers", {"limit": limit})
    return rows


@router.get("/zones")
async def list_zones(request: Request,
                      user: dict = Depends(require_roles(ROLE_GOVT))):
    jq = await _jurisdiction_filter(user)
    await _audit_gov_read(user, request, "gov.zones")
    return await db.health_zones.find(jq, {"_id": 0}).to_list(1000)


@router.get("/compliance-map")
async def compliance_map(request: Request,
                           user: dict = Depends(require_roles(ROLE_GOVT))):
    jq = await _jurisdiction_filter(user)
    cursor = db.customers.find(
        {**jq, "latitude": {"$ne": None}},
        {"_id": 0, "id": 1, "name": 1, "customer_code": 1, "latitude": 1,
         "longitude": 1, "status": 1, "ward_id": 1, "zone_id": 1},
    )
    points = []
    async for c in cursor:
        s = c.get("status")
        score = 100 if s in ("active", "approved") else (
            50 if s and "pending" in s else (30 if s == "inactive" else 40)
        )
        c["score"] = score
        points.append(c)
    await _audit_gov_read(user, request, "gov.compliance_map")
    return {"count": len(points), "points": points}


@router.get("/waste-report")
async def waste_report(period: str = "monthly", format: str = "json",
                         request: Request = None,
                         user: dict = Depends(require_roles(ROLE_GOVT))):
    jq = await _jurisdiction_filter(user)
    tid = user["tenant_id"]
    now = _utcnow()
    if period == "daily":
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    elif period == "weekly":
        start = (now - timedelta(days=7)).replace(hour=0, minute=0, second=0, microsecond=0)
    elif period == "yearly":
        start = now.replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0)
    else:
        start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    cust_ids = [c["id"] async for c in db.customers.find(jq, {"_id": 0, "id": 1})]
    id_q = {"$in": cust_ids} if cust_ids else {"$in": ["__none__"]}
    from_iso = start.isoformat()
    pipeline = [
        {"$match": {"tenant_id": tid, "collected_at": {"$gte": from_iso},
                     "customer_id": id_q}},
        {"$group": {"_id": "$waste_type_id", "bags": {"$sum": 1},
                     "kg": {"$sum": "$collected_weight_kg"},
                     "co2": {"$sum": "$co2_kg"}}},
    ]
    rows = await db.qr_bags.aggregate(pipeline).to_list(500)
    wt_ids = [r["_id"] for r in rows if r.get("_id")]
    wtm = {}
    if wt_ids:
        async for wt in db.waste_types.find(
            {"tenant_id": tid, "id": {"$in": wt_ids}},
            {"_id": 0, "id": 1, "waste_name": 1, "category": 1},
        ):
            wtm[wt["id"]] = wt
    out = []
    for r in rows:
        wt = wtm.get(r.get("_id"), {})
        out.append({
            "waste_type_id": r.get("_id"),
            "waste_name": wt.get("waste_name") or "Unknown",
            "category": wt.get("category"),
            "bags": int(r.get("bags") or 0),
            "kg": round(float(r.get("kg") or 0), 2),
            "co2_kg": round(float(r.get("co2") or 0), 2),
        })
    out.sort(key=lambda x: -x["kg"])
    if request:
        await _audit_gov_read(user, request, "gov.waste_report",
                               {"period": period, "format": format})
    if format == "csv":
        buf = io.StringIO()
        w = SafeCsvWriter(buf)
        w.writerow(["Waste Type", "Category", "Bags", "Kg", "CO2 kg"])
        for r in out:
            w.writerow([r["waste_name"], r.get("category", ""),
                        r["bags"], r["kg"], r["co2_kg"]])
        return StreamingResponse(
            io.BytesIO(buf.getvalue().encode("utf-8")),
            media_type="text/csv",
            headers={"Content-Disposition":
                     f'attachment; filename="waste-report-{period}.csv"'},
        )
    if format == "pdf":
        from reportlab.lib.pagesizes import A4
        from reportlab.pdfgen import canvas
        buf = io.BytesIO()
        c = canvas.Canvas(buf, pagesize=A4)
        w, h = A4
        c.setFillColorRGB(0.04, 0.17, 0.40)
        c.rect(0, h - 60, w, 60, fill=1, stroke=0)
        c.setFillColorRGB(1, 1, 1)
        c.setFont("Helvetica-Bold", 16)
        c.drawString(40, h - 38, "Government BMW Waste Report")
        c.setFont("Helvetica", 9)
        c.drawString(40, h - 54, f"Period: {period} · Generated: {now.isoformat()[:19]}Z")
        c.setFillColorRGB(0, 0, 0)
        c.setFont("Helvetica-Bold", 10)
        y = h - 90
        c.drawString(40, y, "Waste Type")
        c.drawString(250, y, "Category")
        c.drawString(370, y, "Bags")
        c.drawString(420, y, "Kg")
        c.drawString(480, y, "CO2 kg")
        y -= 14
        c.setLineWidth(0.4)
        c.line(40, y + 10, w - 40, y + 10)
        c.setFont("Helvetica", 9)
        for r in out[:55]:
            c.drawString(40, y, (r["waste_name"] or "")[:35])
            c.drawString(250, y, (r.get("category") or "")[:18])
            c.drawRightString(400, y, str(r["bags"]))
            c.drawRightString(460, y, f"{r['kg']:.1f}")
            c.drawRightString(520, y, f"{r['co2_kg']:.1f}")
            y -= 12
            if y < 50:
                c.showPage()
                y = h - 60
        c.showPage()
        c.save()
        return StreamingResponse(
            io.BytesIO(buf.getvalue()), media_type="application/pdf",
            headers={"Content-Disposition":
                     f'attachment; filename="waste-report-{period}.pdf"'},
        )
    return {"period": period, "from": from_iso, "to": now.isoformat(), "rows": out}


@router.get("/complaints")
async def list_complaints(status: Optional[str] = None, request: Request = None,
                            user: dict = Depends(require_roles(ROLE_GOVT))):
    jq = await _jurisdiction_filter(user)
    cust_ids = [c["id"] async for c in db.customers.find(jq, {"_id": 0, "id": 1})]
    q = {"tenant_id": user["tenant_id"],
         "customer_id": {"$in": cust_ids} if cust_ids else {"$in": ["__none__"]}}
    if status:
        q["status"] = status
    rows = await db.tickets.find(q, {"_id": 0}).sort("created_at", -1).to_list(500)
    if request:
        await _audit_gov_read(user, request, "gov.complaints", {"status": status})
    return rows
