"""Office Staff Management Module — superadmin/admin/HR managed CRUD + time tracking + payroll.

Office staff = admin-panel users with roles in DUTY_TRACKED_ROLES (office, manager, hr).
Unlike field staff (phone OTP, mobile app), these users log in with email+password to
the admin panel and punch their duty via the top-bar widget.

Collection `user_duty_sessions`:
  { id, tenant_id, user_id, start_time, end_time, events[{ts,type,ip?}],
    last_activity_ts, status, break_ms, inactive_ms, active_ms, total_ms,
    inactive_ms_accum }

Rules enforced server-side (no manual edits, auto idle mandatory, one session per user).
"""
from __future__ import annotations

from datetime import datetime, timezone, timedelta
import re
import secrets
import string
from typing import Optional, List

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, EmailStr, Field

from core import (
    db, get_current_user, audit, new_id, now_iso, require_roles, hash_password,
    verify_password,
    ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_HR, ROLE_MANAGER, ROLE_OFFICE,
    ROLE_OFFICE_NEW, DUTY_TRACKED_ROLES,
)
from staff_id_service import generate_staff_code

router = APIRouter(tags=["office-staff"])

IDLE_THRESHOLD_SEC = 5 * 60
# After this many seconds of inactivity, the duty session is automatically
# ended (marked OFF_DUTY with reason='auto-idle'). Same as IDLE_THRESHOLD
# per product requirement — inactive for 5 min ⇒ stop duty.
AUTO_END_IDLE_SEC = 5 * 60
ALLOWED_OFFICE_ROLES = ["office", "office_staff", "manager", "hr"]
WRITE_OFFICE_ROLES = ["office", "manager", "hr"]  # canonical on create/update
# Additional built-in roles that admins should also be able to assign when
# provisioning office/back-office staff. `superadmin` is intentionally
# excluded — only an existing superadmin can promote another (guarded
# separately via /users/{id}/role).
EXTRA_ASSIGNABLE_BUILTIN_ROLES = ["admin", "service_coordinator", "onboarding_manager", "compliance_officer"]
_MANAGE_ROLES = (ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_HR)


async def _assignable_office_roles(tid: str) -> List[str]:
    """Return every role key an admin can assign when creating an office
    staff member: built-in write roles + assignable built-ins + any active
    custom roles configured for this tenant."""
    keys = list(WRITE_OFFICE_ROLES) + list(EXTRA_ASSIGNABLE_BUILTIN_ROLES)
    custom = await db.custom_roles.find(
        {"tenant_id": tid, "is_active": {"$ne": False}},
        {"_id": 0, "key": 1},
    ).to_list(500)
    for c in custom:
        if c.get("key") and c["key"] not in keys:
            keys.append(c["key"])
    return keys


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _parse_iso(v: Optional[str]) -> Optional[datetime]:
    if not v:
        return None
    try:
        return datetime.fromisoformat(v.replace("Z", "+00:00"))
    except Exception:
        return None


# ============================================================
# CRUD — Office Staff (managed by superadmin / admin / HR)
# ============================================================

SCOPE_KEYS = ("scope_state_ids", "scope_district_ids", "scope_lsgd_ids", "scope_zone_ids")


class OfficeStaffIn(BaseModel):
    name: str
    email: EmailStr
    phone: Optional[str] = Field(default=None, max_length=20)
    role: str  # office | manager | hr
    hourly_rate: float = 0.0
    base_salary: float = 0.0
    daily_hours: Optional[float] = None
    address: Optional[str] = None
    emergency_contact: Optional[str] = None
    date_of_joining: Optional[str] = None
    password: Optional[str] = None  # required on create
    scope_state_ids: Optional[List[str]] = None
    scope_district_ids: Optional[List[str]] = None
    scope_lsgd_ids: Optional[List[str]] = None
    scope_zone_ids: Optional[List[str]] = None


class OfficeStaffUpdate(BaseModel):
    name: Optional[str] = None
    phone: Optional[str] = None
    role: Optional[str] = None
    hourly_rate: Optional[float] = None
    base_salary: Optional[float] = None
    daily_hours: Optional[float] = None
    address: Optional[str] = None
    emergency_contact: Optional[str] = None
    date_of_joining: Optional[str] = None
    status: Optional[str] = None  # active | inactive
    password: Optional[str] = None  # optional reset
    scope_state_ids: Optional[List[str]] = None
    scope_district_ids: Optional[List[str]] = None
    scope_lsgd_ids: Optional[List[str]] = None
    scope_zone_ids: Optional[List[str]] = None


def _sanitize(u: dict) -> dict:
    return {k: v for k, v in u.items() if k not in ("_id", "password_hash")}


async def _assert_assignable_role(role: str, tid: str):
    """Accept any WRITE_OFFICE_ROLES / EXTRA_ASSIGNABLE built-in OR any
    active custom role belonging to this tenant."""
    keys = await _assignable_office_roles(tid)
    if role not in keys:
        raise HTTPException(400,
                              f"Role '{role}' is not assignable. "
                              f"Choose one of {keys}.")


# Kept for /list_office_staff filtering — matches the historical set of
# read-only office role keys we've indexed on. Custom roles are considered
# additional office staff as well and included in the list query.
async def _office_role_query(tid: str) -> dict:
    keys = list(ALLOWED_OFFICE_ROLES) + list(EXTRA_ASSIGNABLE_BUILTIN_ROLES)
    custom = await db.custom_roles.find(
        {"tenant_id": tid, "is_active": {"$ne": False}},
        {"_id": 0, "key": 1},
    ).to_list(500)
    for c in custom:
        if c.get("key") and c["key"] not in keys:
            keys.append(c["key"])
    return {"$in": keys}


PRIVILEGED_ROLES = {"admin", "compliance_officer"}


async def _manageable_role_query(user: dict) -> dict:
    """Office roles the actor may modify — only superadmin can touch admin accounts."""
    q = await _office_role_query(user["tenant_id"])
    if user.get("role") != ROLE_SUPERADMIN:
        q = {"$in": [r for r in q["$in"] if r not in PRIVILEGED_ROLES]}
    return q


def _assert_can_assign(user: dict, role: Optional[str]):
    if role in PRIVILEGED_ROLES and user.get("role") != ROLE_SUPERADMIN:
        raise HTTPException(403, "Only superadmin can create or assign admin accounts")


def _assert_role(role: str):
    """Legacy sync guard — kept for backwards compatibility on paths that
    only need to check the historical write set."""
    if role not in WRITE_OFFICE_ROLES:
        raise HTTPException(400, f"role must be one of {WRITE_OFFICE_ROLES}")


@router.post("/office-staff")
async def create_office_staff(body: OfficeStaffIn,
                               request: Request,
                               user: dict = Depends(require_roles(*_MANAGE_ROLES))):
    _assert_can_assign(user, body.role)
    await _assert_assignable_role(body.role, user["tenant_id"])
    if not body.password:
        raise HTTPException(400, "password is required on create")
    email = body.email.lower().strip()
    if await db.users.find_one({"email": email}):
        raise HTTPException(400, "Email already registered")
    if body.phone and await db.users.find_one(
        {"tenant_id": user["tenant_id"], "phone": body.phone}
    ):
        raise HTTPException(400, "Phone already registered")

    staff_code = await generate_staff_code(user["tenant_id"], body.role)
    doc = {
        "id": new_id(),
        "tenant_id": user["tenant_id"],
        "email": email,
        "password_hash": hash_password(body.password),
        "name": body.name,
        "phone": body.phone,
        "role": body.role,
        "staff_code": staff_code,
        "hourly_rate": float(body.hourly_rate or 0),
        "base_salary": float(body.base_salary or 0),
        "daily_hours": body.daily_hours,
        "address": body.address,
        "emergency_contact": body.emergency_contact,
        "date_of_joining": body.date_of_joining,
        **{k: list(dict.fromkeys(getattr(body, k) or [])) for k in SCOPE_KEYS},
        "status": "active",
        "two_factor_enabled": True,  # 2FA on by default for all admin-panel users
        "created_at": now_iso(),
    }
    await db.users.insert_one(doc)
    await audit(user["tenant_id"], user["id"], "office_staff.create", doc["id"],
                meta={"role": body.role, "email": email})

    # Best-effort welcome email with credentials. Never blocks staff creation.
    try:
        from email_service import send_email, render_login_credentials_html
        from public_urls import login_url_for_role
        login_url = await login_url_for_role(body.role, user["tenant_id"])
        html = render_login_credentials_html(
            name=body.name, email=email, password=body.password,
            login_url=login_url, role=body.role,
        )
        await send_email(
            to=email,
            subject=f"Your Rescigo Health {body.role} account is ready",
            html=html, template_kind="login_credentials",
            tenant_id=user["tenant_id"],
            related_id=doc["id"], related_kind="user",
            actor=user["id"], actor_name=user.get("name") or user["email"],
            tags=[{"name": "kind", "value": "welcome"},
                  {"name": "role", "value": body.role}],
        )
    except Exception:  # noqa: BLE001
        pass

    return _sanitize(doc)


@router.get("/office-staff")
async def list_office_staff(role: Optional[str] = None, status: Optional[str] = None,
                             include_deleted: bool = False,
                             user: dict = Depends(require_roles(*_MANAGE_ROLES))):
    tid = user["tenant_id"]
    # Iter 138 — Previously this endpoint filtered to a narrow role
    # allow-list (`_office_role_query`), which meant staff assigned to
    # a custom role that was later deactivated, OR staff with role
    # keys not in the historical set, silently disappeared from the
    # Staff Management UI even though they could still log in with a
    # valid JWT. Now we EXCLUDE only customer/field_staff/public and
    # (unless superadmin) superadmin — so orphaned accounts are always
    # visible and can be audited/deleted.
    hidden_roles = ["customer", "field_staff", "public"]
    if user.get("role") != ROLE_SUPERADMIN:
        hidden_roles.append(ROLE_SUPERADMIN)
    q: dict = {"tenant_id": tid, "role": {"$nin": hidden_roles}}
    if role:
        q["role"] = role
    if status:
        q["status"] = status
    # Soft-delete filter — hide records marked deleted unless explicitly asked.
    if not include_deleted:
        q["$or"] = [
            {"deleted_at": None},
            {"deleted_at": ""},
            {"deleted_at": {"$exists": False}},
        ]
    rows = await db.users.find(q, {"_id": 0, "password_hash": 0}).sort("created_at", -1).to_list(2000)

    # Load active custom-role keys so we can flag any user whose role
    # is a custom role that has since been deactivated (=> hidden from
    # the tabs / role picker but still valid at auth time).
    active_custom = set()
    async for c in db.custom_roles.find(
        {"tenant_id": tid, "is_active": {"$ne": False}},
        {"_id": 0, "key": 1},
    ):
        if c.get("key"):
            active_custom.add(c["key"])
    all_custom = set()
    async for c in db.custom_roles.find(
        {"tenant_id": tid}, {"_id": 0, "key": 1},
    ):
        if c.get("key"):
            all_custom.add(c["key"])

    builtin_office_roles = set(ALLOWED_OFFICE_ROLES) | set(EXTRA_ASSIGNABLE_BUILTIN_ROLES)
    # Attach active-session flag + orphan diagnostics
    for u in rows:
        s = await db.user_duty_sessions.find_one(
            {"tenant_id": tid, "user_id": u["id"], "end_time": None},
            {"_id": 0, "status": 1, "start_time": 1},
        )
        u["current_duty"] = s
        u["is_deleted"] = bool(u.get("deleted_at"))
        role_key = u.get("role") or ""
        if role_key in builtin_office_roles:
            u["role_orphan"] = False
            u["custom_role_deactivated"] = False
        elif role_key in active_custom:
            u["role_orphan"] = False
            u["custom_role_deactivated"] = False
        elif role_key in all_custom:
            # Custom role exists but was deactivated
            u["role_orphan"] = False
            u["custom_role_deactivated"] = True
        else:
            # Role key doesn't map to anything the admin panel knows about
            u["role_orphan"] = True
            u["custom_role_deactivated"] = False
    return rows


@router.get("/office-staff/available-roles")
async def office_staff_available_roles(user: dict = Depends(require_roles(*_MANAGE_ROLES))):
    """List every role key an admin can assign when creating or updating an
    office-staff record.  Includes the shipped built-ins (except
    superadmin) plus any active custom roles for this tenant."""
    keys = await _assignable_office_roles(user["tenant_id"])
    if user.get("role") != ROLE_SUPERADMIN:
        keys = [k for k in keys if k not in PRIVILEGED_ROLES]
    # Build presentation labels — friendly names + a `builtin` flag so the
    # UI can group the two lists visually.
    builtin_labels = {
        "admin":               "Administrator",
        "manager":             "Manager",
        "hr":                  "HR",
        "office":              "Office Staff",
        "office_staff":        "Office Staff",
        "service_coordinator": "Service Coordinator",
        "onboarding_manager":  "Onboarding Manager (Gig Partners)",
        "compliance_officer":  "Compliance Officer (Master Database)",
    }
    custom = await db.custom_roles.find(
        {"tenant_id": user["tenant_id"], "is_active": {"$ne": False}},
        {"_id": 0, "key": 1, "label": 1},
    ).to_list(500)
    custom_map = {c["key"]: c.get("label") or c["key"] for c in custom}
    out = []
    for k in keys:
        if k in custom_map:
            out.append({"key": k, "label": custom_map[k], "builtin": False})
        else:
            out.append({"key": k, "label": builtin_labels.get(k, k), "builtin": True})
    return {"roles": out}


@router.get("/office-staff/{sid}")
async def get_office_staff(sid: str,
                            user: dict = Depends(require_roles(*_MANAGE_ROLES))):
    doc = await db.users.find_one(
        {"id": sid, "tenant_id": user["tenant_id"], "role": await _office_role_query(user["tenant_id"])},
        {"_id": 0, "password_hash": 0},
    )
    if not doc:
        raise HTTPException(404, "Staff not found")
    return doc


@router.put("/office-staff/{sid}")
async def update_office_staff(sid: str, body: OfficeStaffUpdate,
                               user: dict = Depends(require_roles(*_MANAGE_ROLES))):
    existing = await db.users.find_one(
        {"id": sid, "tenant_id": user["tenant_id"], "role": await _manageable_role_query(user)},
        {"_id": 0},
    )
    if not existing:
        raise HTTPException(404, "Staff not found")
    payload = body.model_dump(exclude_none=True)
    for k in SCOPE_KEYS:
        if k in payload:
            payload[k] = list(dict.fromkeys(payload[k] or []))
    if any(k in payload for k in SCOPE_KEYS):
        payload["zone_id"] = payload["district_id"] = None  # superseded by scope lists
    if body.role:
        _assert_can_assign(user, body.role)
        await _assert_assignable_role(body.role, user["tenant_id"])
    if body.phone and body.phone != existing.get("phone"):
        clash = await db.users.find_one(
            {"tenant_id": user["tenant_id"], "phone": body.phone, "id": {"$ne": sid}},
            {"_id": 0},
        )
        if clash:
            raise HTTPException(400, "Phone already registered to another user")
    if body.password:
        payload["password_hash"] = hash_password(body.password)
        del payload["password"]
    payload["updated_at"] = now_iso()
    await db.users.update_one(
        {"id": sid, "tenant_id": user["tenant_id"]}, {"$set": payload}
    )
    await audit(user["tenant_id"], user["id"], "office_staff.update", sid,
                meta={k: v for k, v in payload.items() if k != "password_hash"})
    return {"success": True}


@router.delete("/office-staff/{sid}")
async def delete_office_staff(sid: str, hard: bool = False,
                                user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN))):
    """Soft-delete an office-staff user by default (marks `deleted_at` +
    status inactive, keeping audit / attendance / payroll history intact).
    Super-admin can pass `?hard=true` to purge the row entirely."""
    existing = await db.users.find_one(
        {"id": sid, "tenant_id": user["tenant_id"], "role": await _manageable_role_query(user)},
        {"_id": 0},
    )
    if not existing:
        raise HTTPException(404, "Staff not found")
    if sid == user["id"]:
        raise HTTPException(400, "You cannot delete your own account.")
    # Force-end any active duty session
    await _end_active_session(user["tenant_id"], sid, reason="deleted")
    if hard:
        if user["role"] != ROLE_SUPERADMIN:
            raise HTTPException(403, "Only super-admin can hard-delete")
        await db.users.delete_one({"id": sid, "tenant_id": user["tenant_id"]})
        await audit(user["tenant_id"], user["id"], "office_staff.hard_delete", sid)
        return {"success": True, "hard_deleted": True}
    await db.users.update_one(
        {"id": sid, "tenant_id": user["tenant_id"]},
        {"$set": {"status": "inactive", "deleted_at": now_iso(),
                    "deleted_by": user["id"], "updated_at": now_iso()}},
    )
    await audit(user["tenant_id"], user["id"], "office_staff.soft_delete", sid)
    return {"success": True, "soft_deleted": True}


@router.post("/office-staff/{sid}/restore")
async def restore_office_staff(sid: str,
                                 user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN))):
    """Undo a soft-delete on an office-staff record."""
    res = await db.users.update_one(
        {"id": sid, "tenant_id": user["tenant_id"], "role": await _manageable_role_query(user)},
        {"$set": {"deleted_at": None, "deleted_by": None,
                    "status": "active", "updated_at": now_iso()}},
    )
    if res.matched_count == 0:
        raise HTTPException(404, "Staff not found")
    await audit(user["tenant_id"], user["id"], "office_staff.restore", sid)
    return {"success": True}


@router.post("/office-staff/{sid}/deactivate")
async def deactivate(sid: str,
                      user: dict = Depends(require_roles(*_MANAGE_ROLES))):
    res = await db.users.update_one(
        {"id": sid, "tenant_id": user["tenant_id"], "role": await _manageable_role_query(user)},
        {"$set": {"status": "inactive", "updated_at": now_iso()}},
    )
    if res.matched_count == 0:
        raise HTTPException(404, "Staff not found")
    # Force-end any active session
    await _end_active_session(user["tenant_id"], sid, reason="deactivated")
    await audit(user["tenant_id"], user["id"], "office_staff.deactivate", sid)
    return {"success": True}


@router.post("/office-staff/{sid}/activate")
async def activate(sid: str,
                    user: dict = Depends(require_roles(*_MANAGE_ROLES))):
    res = await db.users.update_one(
        {"id": sid, "tenant_id": user["tenant_id"], "role": await _manageable_role_query(user)},
        {"$set": {"status": "active", "updated_at": now_iso()}},
    )
    if res.matched_count == 0:
        raise HTTPException(404, "Staff not found")
    await audit(user["tenant_id"], user["id"], "office_staff.activate", sid)
    return {"success": True}


# ============================================================
# Bulk delete (superadmin password gate) + email change + password resend
# ============================================================


class HardDeleteIn(BaseModel):
    password: str


@router.post("/office-staff/{sid}/hard-delete")
async def hard_delete_office_staff(sid: str, body: HardDeleteIn,
                                     user: dict = Depends(require_roles(ROLE_SUPERADMIN))):
    """Iter 138 — Permanently purge a single office-staff record.
    Requires the superadmin's password (re-entered from the UI). Unlike
    the DELETE endpoint, this bypasses the historical role allow-list
    so orphaned accounts (custom role deactivated / off-list roles)
    can also be purged."""
    await _verify_superadmin_password(user, body.password)
    if sid == user["id"]:
        raise HTTPException(400, "You cannot delete your own account.")
    existing = await db.users.find_one(
        {"id": sid, "tenant_id": user["tenant_id"]}, {"_id": 0},
    )
    if not existing:
        raise HTTPException(404, "Staff not found")
    # Refuse to purge superadmin / customer / field_staff via this route
    if existing.get("role") in (ROLE_SUPERADMIN, "customer", "field_staff", "public"):
        raise HTTPException(400,
                              f"Cannot hard-delete a {existing.get('role')} via office-staff route.")
    await _end_active_session(user["tenant_id"], sid, reason="hard-deleted")
    await db.users.delete_one({"id": sid, "tenant_id": user["tenant_id"]})
    await audit(user["tenant_id"], user["id"], "office_staff.hard_delete", sid,
                meta={"email": existing.get("email"), "role": existing.get("role"),
                       "was_deleted": bool(existing.get("deleted_at"))})
    return {"success": True, "hard_deleted": True,
            "email": existing.get("email"), "name": existing.get("name")}


@router.get("/office-staff-search")
async def lookup_office_staff(
    q: str,
    user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN)),
):
    """Iter 138 — Superadmin diagnostic lookup. Given a search string
    (email fragment, phone, or user id), returns matching users across
    ALL roles / states within this tenant. Use to trace accounts that
    can log in but don't appear in the normal Staff Management list."""
    if not q or len(q) < 3:
        raise HTTPException(400, "Search query must be at least 3 characters")
    tid = user["tenant_id"]
    needle = q.strip()
    cond = {
        "tenant_id": tid,
        "$or": [
            {"id": needle},
            {"email": {"$regex": re.escape(needle), "$options": "i"}},
            {"phone": {"$regex": re.escape(needle), "$options": "i"}},
            {"name": {"$regex": re.escape(needle), "$options": "i"}},
        ],
    }
    rows = await db.users.find(cond, {"_id": 0, "password_hash": 0}).to_list(50)
    for r in rows:
        r["is_deleted"] = bool(r.get("deleted_at"))
    return {"count": len(rows), "matches": rows}


class BulkDeleteIn(BaseModel):
    ids: List[str]
    password: str
    hard: bool = False


async def _verify_superadmin_password(user: dict, password: str) -> None:
    """Requires superadmin (or admin, if superadmin isn't available) to
    re-enter their password. Raises 401 on mismatch, 403 on wrong role."""
    if user["role"] not in (ROLE_SUPERADMIN, ROLE_ADMIN):
        raise HTTPException(403, "Bulk delete requires superadmin/admin.")
    fresh = await db.users.find_one({"id": user["id"]}, {"_id": 0, "password_hash": 1})
    if not fresh or not verify_password(password, fresh.get("password_hash", "")):
        raise HTTPException(401, "Incorrect password — please try again.")


@router.post("/office-staff/bulk-delete")
async def bulk_delete_office_staff(body: BulkDeleteIn,
                                     user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN))):
    await _verify_superadmin_password(user, body.password)
    if not body.ids:
        raise HTTPException(400, "No staff selected")
    if user["id"] in body.ids:
        raise HTTPException(400, "You cannot delete your own account in a bulk operation.")

    q = {"id": {"$in": body.ids}, "tenant_id": user["tenant_id"],
         "role": await _office_role_query(user["tenant_id"])}
    if body.hard:
        if user["role"] != ROLE_SUPERADMIN:
            raise HTTPException(403, "Only super-admin can hard-delete")
        res = await db.users.delete_many(q)
        await audit(user["tenant_id"], user["id"], "office_staff.bulk_hard_delete",
                    ",".join(body.ids), meta={"count": res.deleted_count})
        for sid in body.ids:
            await _end_active_session(user["tenant_id"], sid, reason="bulk-hard-deleted")
        return {"success": True, "hard_deleted": res.deleted_count}
    # Soft-delete: deactivate + set deleted_at
    res = await db.users.update_many(
        q, {"$set": {"status": "inactive", "deleted_at": now_iso(),
                       "deleted_by": user["id"], "updated_at": now_iso()}},
    )
    for sid in body.ids:
        await _end_active_session(user["tenant_id"], sid, reason="bulk-deleted")
    await audit(user["tenant_id"], user["id"], "office_staff.bulk_soft_delete",
                ",".join(body.ids), meta={"count": res.modified_count})
    return {"success": True, "soft_deleted": res.modified_count}


class ChangeEmailIn(BaseModel):
    email: EmailStr


@router.post("/office-staff/{sid}/change-email")
async def change_office_staff_email(sid: str, body: ChangeEmailIn,
                                      user: dict = Depends(require_roles(*_MANAGE_ROLES))):
    new_email = body.email.lower().strip()
    existing = await db.users.find_one(
        {"id": sid, "tenant_id": user["tenant_id"], "role": await _manageable_role_query(user)},
        {"_id": 0},
    )
    if not existing:
        raise HTTPException(404, "Staff not found")
    if new_email == existing.get("email"):
        return {"success": True, "email": new_email, "unchanged": True}
    clash = await db.users.find_one({"email": new_email, "id": {"$ne": sid}}, {"_id": 0, "id": 1})
    if clash:
        raise HTTPException(400, "Email already registered to another user")
    await db.users.update_one(
        {"id": sid, "tenant_id": user["tenant_id"]},
        {"$set": {"email": new_email, "updated_at": now_iso()}},
    )
    await audit(user["tenant_id"], user["id"], "office_staff.email_change", sid,
                meta={"old": existing.get("email"), "new": new_email})
    return {"success": True, "email": new_email}


def _gen_temp_password(n: int = 12) -> str:
    alphabet = string.ascii_letters + string.digits
    # Guaranteed to include at least one upper, lower, digit
    while True:
        pw = "".join(secrets.choice(alphabet) for _ in range(n))
        if any(c.isupper() for c in pw) and any(c.islower() for c in pw) and any(c.isdigit() for c in pw):
            return pw


@router.post("/office-staff/{sid}/resend-password")
async def resend_password(sid: str, request: Request,
                            user: dict = Depends(require_roles(*_MANAGE_ROLES))):
    """Generate a new temporary password, save its hash, and email it to
    the staff member's registered address. Login URL always resolves to
    the production domain."""
    existing = await db.users.find_one(
        {"id": sid, "tenant_id": user["tenant_id"], "role": await _manageable_role_query(user)},
        {"_id": 0},
    )
    if not existing:
        raise HTTPException(404, "Staff not found")
    if not existing.get("email"):
        raise HTTPException(400, "Staff has no email on file")

    new_pw = _gen_temp_password()
    await db.users.update_one(
        {"id": sid, "tenant_id": user["tenant_id"]},
        {"$set": {
            "password_hash": hash_password(new_pw),
            "must_change_password": True,
            "password_reset_at": now_iso(),
            "updated_at": now_iso(),
        }},
    )
    await audit(user["tenant_id"], user["id"], "office_staff.password_resend", sid,
                meta={"to": existing["email"]})

    # Email new credentials — production URL only.
    try:
        from email_service import send_email, render_login_credentials_html
        from public_urls import login_url_for_role
        login_url = await login_url_for_role(existing["role"], user["tenant_id"])
        html = render_login_credentials_html(
            name=existing.get("name") or existing["email"],
            email=existing["email"], password=new_pw,
            login_url=login_url, role=existing["role"],
        )
        r = await send_email(
            to=existing["email"],
            subject=f"Your Rescigo Health {existing['role']} password has been reset",
            html=html, template_kind="password_resend",
            tenant_id=user["tenant_id"], related_id=sid, related_kind="user",
            actor=user["id"], actor_name=user.get("name") or user["email"],
            tags=[{"name": "kind", "value": "password-resend"},
                  {"name": "role", "value": existing["role"]}],
        )
        return {"success": True, "email_status": r.get("status", "unknown"),
                 "sent_to": existing["email"]}
    except Exception as e:  # noqa: BLE001
        return {"success": True, "email_status": "failed",
                 "error": str(e)[:200],
                 "sent_to": existing["email"]}


# ============================================================
# Time Tracking — /my-duty/* (called by the office user themselves)
# ============================================================

class GpsIn(BaseModel):
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    note: Optional[str] = None


async def _active_session(tenant_id: str, user_id: str) -> Optional[dict]:
    s = await db.user_duty_sessions.find_one(
        {"tenant_id": tenant_id, "user_id": user_id, "end_time": None},
        {"_id": 0},
    )
    if not s:
        return None
    # Auto-end if the session has been idle beyond AUTO_END_IDLE_SEC. This
    # protects against browser crashes, sleeping laptops or missed logouts —
    # the session is closed with reason='auto-idle' and treated as ended.
    last_act = _parse_iso(s.get("last_activity_ts")) or _parse_iso(s.get("start_time"))
    if last_act and s.get("status") != "ON_BREAK":
        gap = (_utcnow() - last_act).total_seconds()
        if gap > AUTO_END_IDLE_SEC:
            now = last_act.isoformat()   # end AT the last activity ts, not now
            s.setdefault("events", []).append(
                {"ts": now, "type": "end_duty", "reason": "auto-idle"},
            )
            s["end_time"] = now
            s = await _recalc(s)
            await db.user_duty_sessions.update_one(
                {"id": s["id"]},
                {"$set": {"end_time": now, "status": "OFF_DUTY",
                           "events": s["events"], "break_ms": s["break_ms"],
                           "inactive_ms": s["inactive_ms"],
                           "active_ms": s["active_ms"],
                           "total_ms": s["total_ms"]}},
            )
            return None
    return s


async def _recalc(session: dict) -> dict:
    start = _parse_iso(session.get("start_time"))
    end = _parse_iso(session.get("end_time")) or _utcnow()
    total_ms = max(0, int((end - start).total_seconds() * 1000)) if start else 0

    break_ms = 0
    cur_break_start: Optional[datetime] = None
    for ev in session.get("events", []):
        ts = _parse_iso(ev.get("ts"))
        if not ts:
            continue
        if ev.get("type") == "break_start":
            cur_break_start = ts
        elif ev.get("type") == "break_end" and cur_break_start:
            break_ms += int((ts - cur_break_start).total_seconds() * 1000)
            cur_break_start = None
    if cur_break_start:
        break_ms += int((end - cur_break_start).total_seconds() * 1000)

    last_act = _parse_iso(session.get("last_activity_ts")) or start
    inactive_ms = int(session.get("inactive_ms_accum", 0) or 0)
    if last_act and session.get("status") == "ON_DUTY_ACTIVE":
        gap = (end - last_act).total_seconds()
        if gap > IDLE_THRESHOLD_SEC:
            inactive_ms += int((gap - IDLE_THRESHOLD_SEC) * 1000)

    active_ms = max(0, total_ms - break_ms - inactive_ms)
    session["break_ms"] = break_ms
    session["inactive_ms"] = inactive_ms
    session["active_ms"] = active_ms
    session["total_ms"] = total_ms
    return session


async def _end_active_session(tenant_id: str, user_id: str, *,
                                reason: str = "manual") -> Optional[dict]:
    s = await _active_session(tenant_id, user_id)
    if not s:
        return None
    now = _utcnow().isoformat()
    s["events"].append({"ts": now, "type": "end_duty", "reason": reason})
    s["end_time"] = now
    s = await _recalc(s)
    await db.user_duty_sessions.update_one(
        {"id": s["id"]},
        {"$set": {"end_time": now, "status": "OFF_DUTY", "events": s["events"],
                   "break_ms": s["break_ms"], "inactive_ms": s["inactive_ms"],
                   "active_ms": s["active_ms"], "total_ms": s["total_ms"]}},
    )
    return s


def _assert_tracked(user: dict):
    if user.get("role") not in DUTY_TRACKED_ROLES:
        raise HTTPException(403, "Your role does not require duty tracking.")
    if user.get("status") == "inactive":
        raise HTTPException(403, "Your account is inactive.")


@router.post("/my-duty/start")
async def start_duty(request: Request, body: Optional[GpsIn] = None,
                      user: dict = Depends(get_current_user)):
    _assert_tracked(user)
    # Rule: ONE session per user
    if await _active_session(user["tenant_id"], user["id"]):
        raise HTTPException(400, "You already have an active duty session.")
    now = _utcnow().isoformat()
    ip = request.client.host if request.client else ""
    doc = {
        "id": new_id(), "tenant_id": user["tenant_id"], "user_id": user["id"],
        "start_time": now, "end_time": None,
        "events": [{"ts": now, "type": "start_duty", "ip": ip,
                     "gps": (body.model_dump(exclude_none=True) if body else None) or None}],
        "last_activity_ts": now,
        "status": "ON_DUTY_ACTIVE",
        "break_ms": 0, "inactive_ms": 0, "active_ms": 0, "total_ms": 0,
        "inactive_ms_accum": 0,
    }
    await db.user_duty_sessions.insert_one(doc)
    await audit(user["tenant_id"], user["id"], "my_duty.start", doc["id"], ip=ip)
    doc.pop("_id", None)
    return doc


@router.post("/my-duty/break")
async def start_break(kind: str = "manual",
                       user: dict = Depends(get_current_user)):
    _assert_tracked(user)
    s = await _active_session(user["tenant_id"], user["id"])
    if not s:
        raise HTTPException(400, "No active session")
    if s["status"] == "ON_BREAK":
        return {"success": True, "status": "ON_BREAK"}
    now = _utcnow().isoformat()
    kind = "auto" if kind == "auto" else "manual"
    events = s["events"] + [{"ts": now, "type": "break_start", "kind": kind}]
    await db.user_duty_sessions.update_one(
        {"id": s["id"]}, {"$set": {"status": "ON_BREAK", "events": events}}
    )
    await audit(user["tenant_id"], user["id"], "my_duty.break", s["id"],
                meta={"kind": kind})
    return {"success": True, "status": "ON_BREAK", "kind": kind}


@router.post("/my-duty/resume")
async def resume(user: dict = Depends(get_current_user)):
    _assert_tracked(user)
    s = await _active_session(user["tenant_id"], user["id"])
    if not s:
        raise HTTPException(400, "No active session")
    if s["status"] not in ("ON_BREAK", "INACTIVE"):
        return {"success": True, "status": s["status"]}
    now = _utcnow().isoformat()
    ev_type = "break_end" if s["status"] == "ON_BREAK" else "activity"
    events = s["events"] + [{"ts": now, "type": ev_type}]
    await db.user_duty_sessions.update_one(
        {"id": s["id"]},
        {"$set": {"status": "ON_DUTY_ACTIVE", "events": events, "last_activity_ts": now}},
    )
    await audit(user["tenant_id"], user["id"], "my_duty.resume", s["id"])
    return {"success": True, "status": "ON_DUTY_ACTIVE"}


@router.post("/my-duty/activity")
async def heartbeat(user: dict = Depends(get_current_user)):
    """Called every ~30 s by the admin panel while the office user is active."""
    if user.get("role") not in DUTY_TRACKED_ROLES:
        # Silently ignore for non-tracked roles (admin/superadmin/coordinator)
        return {"success": True, "status": "NOT_TRACKED"}
    s = await _active_session(user["tenant_id"], user["id"])
    if not s:
        return {"success": True, "status": "OFF_DUTY"}
    now = _utcnow()
    last = _parse_iso(s.get("last_activity_ts")) or now
    gap = (now - last).total_seconds()
    upd = {"last_activity_ts": now.isoformat()}
    if s["status"] == "ON_DUTY_ACTIVE" and gap > IDLE_THRESHOLD_SEC:
        upd["inactive_ms_accum"] = (s.get("inactive_ms_accum", 0) or 0) + int(
            (gap - IDLE_THRESHOLD_SEC) * 1000
        )
    if s["status"] != "ON_BREAK":
        upd["status"] = "ON_DUTY_ACTIVE"
    await db.user_duty_sessions.update_one({"id": s["id"]}, {"$set": upd})
    return {"success": True, "status": upd.get("status", s["status"])}


@router.post("/my-duty/end")
async def end_duty(user: dict = Depends(get_current_user)):
    _assert_tracked(user)
    s = await _end_active_session(user["tenant_id"], user["id"], reason="manual")
    if not s:
        raise HTTPException(400, "No active session")
    await audit(user["tenant_id"], user["id"], "my_duty.end", s["id"],
                meta={"active_ms": s["active_ms"], "total_ms": s["total_ms"]})
    s.pop("_id", None)
    return s


@router.get("/my-duty/current")
async def current_session(user: dict = Depends(get_current_user)):
    s = await _active_session(user["tenant_id"], user["id"])
    if not s:
        return None
    return await _recalc(s)


@router.get("/my-duty/history")
async def my_history(limit: int = 30, user: dict = Depends(get_current_user)):
    rows = await db.user_duty_sessions.find(
        {"tenant_id": user["tenant_id"], "user_id": user["id"]},
        {"_id": 0},
    ).sort("start_time", -1).to_list(min(limit, 200))
    return rows


def _build_daily_report(sessions: list[dict], date_str: str) -> dict:
    """Aggregate per-day totals + a flat list of events (logins, logouts,
    breaks) for the given YYYY-MM-DD. `sessions` may span multiple days."""
    day_start = datetime.fromisoformat(date_str + "T00:00:00+00:00")
    day_end = day_start + timedelta(days=1)
    total_active_ms = 0
    total_break_ms = 0
    total_inactive_ms = 0
    events: list[dict] = []
    first_login: Optional[str] = None
    last_logout: Optional[str] = None
    open_session = False
    breaks: list[dict] = []

    for s in sessions:
        st = _parse_iso(s.get("start_time"))
        et = _parse_iso(s.get("end_time")) or _utcnow()
        if not st or et < day_start or st > day_end:
            continue
        clipped_start = max(st, day_start)
        clipped_end = min(et, day_end)
        seg_ms = int((clipped_end - clipped_start).total_seconds() * 1000)
        total_ms = int((et - st).total_seconds() * 1000) or 1
        weight = seg_ms / total_ms
        total_active_ms += int((s.get("active_ms", 0) or 0) * weight)
        total_break_ms += int((s.get("break_ms", 0) or 0) * weight)
        total_inactive_ms += int((s.get("inactive_ms", 0) or 0) * weight)

        if not first_login or st.isoformat() < first_login:
            first_login = clipped_start.isoformat()
        if not s.get("end_time"):
            open_session = True
        else:
            if not last_logout or et.isoformat() > last_logout:
                last_logout = clipped_end.isoformat()
        events.append({
            "type": "login",
            "ts": clipped_start.isoformat(),
            "session_id": s["id"],
        })
        # Break events from session.events[]
        cur_break_start: Optional[datetime] = None
        cur_break_kind: str = "manual"
        for ev in s.get("events", []) or []:
            ts = _parse_iso(ev.get("ts"))
            if not ts or ts < day_start or ts > day_end:
                continue
            if ev.get("type") == "break_start":
                cur_break_start = ts
                cur_break_kind = ev.get("kind", "manual")
                events.append({
                    "type": "break_start", "ts": ts.isoformat(),
                    "kind": cur_break_kind, "session_id": s["id"],
                })
            elif ev.get("type") == "break_end" and cur_break_start:
                events.append({
                    "type": "break_end", "ts": ts.isoformat(),
                    "kind": cur_break_kind, "session_id": s["id"],
                    "duration_ms": int((ts - cur_break_start).total_seconds() * 1000),
                })
                breaks.append({
                    "started_at": cur_break_start.isoformat(),
                    "ended_at": ts.isoformat(),
                    "kind": cur_break_kind,
                    "duration_ms": int((ts - cur_break_start).total_seconds() * 1000),
                })
                cur_break_start = None
                cur_break_kind = "manual"
        if cur_break_start:  # break still open
            breaks.append({
                "started_at": cur_break_start.isoformat(),
                "ended_at": None,
                "kind": cur_break_kind,
                "duration_ms": int((min(_utcnow(), day_end) - cur_break_start).total_seconds() * 1000),
            })
        if s.get("end_time"):
            events.append({
                "type": "logout", "ts": clipped_end.isoformat(),
                "session_id": s["id"],
            })

    events.sort(key=lambda e: e["ts"])
    return {
        "date": date_str,
        "first_login": first_login,
        "last_logout": last_logout if not open_session else None,
        "session_open": open_session,
        "total_active_ms": total_active_ms,
        "total_break_ms": total_break_ms,
        "total_inactive_ms": total_inactive_ms,
        "session_count": sum(
            1 for s in sessions
            if (st := _parse_iso(s.get("start_time")))
            and st >= day_start and st < day_end
        ),
        "break_count": len(breaks),
        "auto_break_count": sum(1 for b in breaks if b["kind"] == "auto"),
        "manual_break_count": sum(1 for b in breaks if b["kind"] != "auto"),
        "breaks": breaks,
        "events": events,
    }


def _today_iso_date() -> str:
    return _utcnow().date().isoformat()


@router.get("/my-duty/daily-report")
async def my_daily_report(
    date: Optional[str] = None,
    user: dict = Depends(get_current_user),
):
    d = date or _today_iso_date()
    day_start = datetime.fromisoformat(d + "T00:00:00+00:00")
    day_end = day_start + timedelta(days=1)
    sessions = await db.user_duty_sessions.find(
        {"tenant_id": user["tenant_id"], "user_id": user["id"],
          "start_time": {"$lt": day_end.isoformat()},
          "$or": [{"end_time": None},
                   {"end_time": {"$gte": day_start.isoformat()}}]},
        {"_id": 0},
    ).sort("start_time", 1).to_list(50)
    sessions = [await _recalc(s) for s in sessions]
    return _build_daily_report(sessions, d)


@router.get("/office-staff/{sid}/daily-report")
async def staff_daily_report(
    sid: str, date: Optional[str] = None,
    user: dict = Depends(require_roles(*_MANAGE_ROLES)),
):
    d = date or _today_iso_date()
    day_start = datetime.fromisoformat(d + "T00:00:00+00:00")
    day_end = day_start + timedelta(days=1)
    sessions = await db.user_duty_sessions.find(
        {"tenant_id": user["tenant_id"], "user_id": sid,
          "start_time": {"$lt": day_end.isoformat()},
          "$or": [{"end_time": None},
                   {"end_time": {"$gte": day_start.isoformat()}}]},
        {"_id": 0},
    ).sort("start_time", 1).to_list(50)
    sessions = [await _recalc(s) for s in sessions]
    return _build_daily_report(sessions, d)


# ============================================================
# Admin views — attendance, logs, payroll
# ============================================================

@router.get("/office-staff/{sid}/sessions")
async def staff_sessions(sid: str, limit: int = 60,
                          user: dict = Depends(require_roles(*_MANAGE_ROLES))):
    rows = await db.user_duty_sessions.find(
        {"tenant_id": user["tenant_id"], "user_id": sid},
        {"_id": 0},
    ).sort("start_time", -1).to_list(min(limit, 500))
    return rows


@router.get("/office-staff/{sid}/activity-logs")
async def staff_activity_logs(sid: str, limit: int = 200,
                               user: dict = Depends(require_roles(*_MANAGE_ROLES))):
    audits = await db.audit_logs.find(
        {"tenant_id": user["tenant_id"], "user_id": sid},
        {"_id": 0},
    ).sort("timestamp", -1).to_list(min(limit, 1000))
    return audits


@router.get("/attendance/today")
async def attendance_today(date: Optional[str] = None,
                            user: dict = Depends(require_roles(*_MANAGE_ROLES))):
    d = date or _utcnow().strftime("%Y-%m-%d")
    start_iso = f"{d}T00:00:00+00:00"
    end_iso = f"{d}T23:59:59+00:00"
    sessions = await db.user_duty_sessions.find(
        {"tenant_id": user["tenant_id"],
         "start_time": {"$gte": start_iso, "$lte": end_iso}},
        {"_id": 0},
    ).to_list(2000)
    # group by user
    by_user: dict = {}
    for s in sessions:
        s = await _recalc(s) if s.get("end_time") is None else s
        by_user.setdefault(s["user_id"], []).append(s)
    staff = await db.users.find(
        {"tenant_id": user["tenant_id"], "role": await _office_role_query(user["tenant_id"])},
        {"_id": 0, "password_hash": 0},
    ).to_list(2000)
    out = []
    for st in staff:
        sessions_u = by_user.get(st["id"], [])
        active_ms = sum(int(s.get("active_ms") or 0) for s in sessions_u)
        break_ms = sum(int(s.get("break_ms") or 0) for s in sessions_u)
        inactive_ms = sum(int(s.get("inactive_ms") or 0) for s in sessions_u)
        total_ms = sum(int(s.get("total_ms") or 0) for s in sessions_u)
        any_active = any(s.get("end_time") is None for s in sessions_u)
        out.append({
            "user_id": st["id"], "name": st["name"], "staff_code": st.get("staff_code"),
            "role": st["role"], "email": st["email"],
            "status": "ON_DUTY" if any_active else ("PRESENT" if sessions_u else "ABSENT"),
            "sessions": len(sessions_u),
            "active_ms": active_ms, "break_ms": break_ms,
            "inactive_ms": inactive_ms, "total_ms": total_ms,
            "active_hours": round(active_ms / 3_600_000, 2),
        })
    return {"date": d, "rows": out}


@router.get("/office-staff/{sid}/payroll")
async def payroll(sid: str, month: Optional[str] = None,
                   user: dict = Depends(require_roles(*_MANAGE_ROLES))):
    staff = await db.users.find_one(
        {"id": sid, "tenant_id": user["tenant_id"],
         "role": await _office_role_query(user["tenant_id"])},
        {"_id": 0, "password_hash": 0},
    )
    if not staff:
        raise HTTPException(404, "Staff not found")
    now = _utcnow()
    if month:
        y, m = map(int, month.split("-"))
    else:
        y, m = now.year, now.month
    start = datetime(y, m, 1, tzinfo=timezone.utc)
    end = (datetime(y + (m == 12), (m % 12) + 1, 1, tzinfo=timezone.utc)
            if m <= 12 else datetime(y + 1, 1, 1, tzinfo=timezone.utc))
    from_iso, to_iso = start.isoformat(), end.isoformat()
    sessions = await db.user_duty_sessions.find(
        {"tenant_id": user["tenant_id"], "user_id": sid,
         "start_time": {"$gte": from_iso, "$lt": to_iso},
         "end_time": {"$ne": None}},
        {"_id": 0},
    ).to_list(1000)
    active_ms = sum(int(s.get("active_ms") or 0) for s in sessions)
    break_ms = sum(int(s.get("break_ms") or 0) for s in sessions)
    inactive_ms = sum(int(s.get("inactive_ms") or 0) for s in sessions)
    total_ms = sum(int(s.get("total_ms") or 0) for s in sessions)
    active_hours = round(active_ms / 3_600_000, 2)

    tenant = await db.tenants.find_one({"id": user["tenant_id"]}, {"_id": 0}) or {}
    tenant_default = float(tenant.get("default_daily_hours") or 8.0)
    daily_hours = float(staff.get("daily_hours") or tenant_default)

    by_day: dict = {}
    for s in sessions:
        day = (s.get("start_time") or "")[:10]
        by_day[day] = by_day.get(day, 0.0) + int(s.get("active_ms") or 0) / 3_600_000.0
    days_worked = len([h for h in by_day.values() if h > 0])
    ot_hours = round(sum(max(0.0, h - daily_hours) for h in by_day.values()), 2)
    ut_hours = round(sum(max(0.0, daily_hours - h) for h in by_day.values() if h > 0), 2)

    hourly_rate = float(staff.get("hourly_rate") or 0)
    base_salary = float(staff.get("base_salary") or 0)
    # PAYABLE = ACTIVE_TIME only (as per spec: "payable = active_time")
    hours_pay = round(active_hours * hourly_rate, 2)
    ot_bonus = round(ot_hours * hourly_rate * 0.5, 2)
    gross = round(base_salary + hours_pay + ot_bonus, 2)
    return {
        "user_id": sid, "name": staff["name"], "email": staff["email"],
        "staff_code": staff.get("staff_code"), "role": staff["role"],
        "month": f"{y:04d}-{m:02d}",
        "sessions": len(sessions),
        "days_worked": days_worked,
        "daily_hours_expected": daily_hours,
        "active_hours": active_hours,
        "break_hours": round(break_ms / 3_600_000, 2),
        "inactive_hours": round(inactive_ms / 3_600_000, 2),
        "total_hours": round(total_ms / 3_600_000, 2),
        "ot_hours": ot_hours, "ut_hours": ut_hours,
        "hourly_rate": hourly_rate, "base_salary": base_salary,
        "hours_pay": hours_pay, "ot_bonus": ot_bonus,
        "gross": gross,
    }


@router.get("/payroll/office-summary")
async def payroll_summary(month: Optional[str] = None,
                           user: dict = Depends(require_roles(*_MANAGE_ROLES))):
    staff = await db.users.find(
        {"tenant_id": user["tenant_id"], "role": await _office_role_query(user["tenant_id"])},
        {"_id": 0, "id": 1},
    ).to_list(2000)
    out = []
    for st in staff:
        try:
            # Reuse payroll logic by calling directly
            r = await payroll(st["id"], month, user)  # type: ignore
            out.append(r)
        except HTTPException:
            continue
    return {"month": month or _utcnow().strftime("%Y-%m"), "rows": out}


# ============================================================
# Roles & Permissions (read-only matrix)
# ============================================================

PERMISSION_MATRIX = {
    "superadmin": ["*"],
    "admin": ["*"],  # Admin has full access — same as superadmin except
                       # cannot delete other admins/superadmins.
    "manager": ["operations.*", "customers.*", "crm.*", "finance.*",
                 "workforce.*", "reports.*", "master.view", "master.services",
                 "master.waste_types", "certificates.list"],
    "service_coordinator": ["operations.*", "customers.view", "customers.edit",
                              "crm.view", "crm.edit", "workforce.field_staff",
                              "workforce.attendance", "finance.expenses"],
    "hr": ["workforce.*", "reports.analytics"],
    "office_staff": ["customers.view", "customers.edit",
                       "operations.view", "operations.service_requests",
                       "crm.*", "finance.view", "finance.expenses",
                       "tickets.view", "tickets.edit"],
    "office": ["customers.view", "customers.edit",
                "operations.view", "operations.service_requests",
                "crm.*", "finance.view", "finance.expenses",
                "tickets.view", "tickets.edit"],
    "govt": ["gov.*"],
}


class BuiltInPermsIn(BaseModel):
    permissions: List[str] = Field(default_factory=list)


@router.get("/roles/matrix")
async def roles_matrix(user: dict = Depends(require_roles(*_MANAGE_ROLES))):
    # Merge tenant-scoped overrides on top of the static defaults so admins
    # see (and can edit) their current effective permission set.
    overrides = await db.builtin_role_overrides.find(
        {"tenant_id": user["tenant_id"]}, {"_id": 0, "role": 1, "permissions": 1},
    ).to_list(50)
    merged = {**PERMISSION_MATRIX}
    override_map = {o["role"]: o.get("permissions", []) for o in overrides}
    for role, perms in override_map.items():
        merged[role] = perms
    return {"roles": merged,
             "defaults": PERMISSION_MATRIX,   # so UI can show "reset to default"
             "overrides": override_map,
             "tracked_roles": DUTY_TRACKED_ROLES,
             "manage_roles": list(_MANAGE_ROLES),
             "office_roles": ALLOWED_OFFICE_ROLES}


@router.put("/roles/matrix/{role_key}")
async def update_builtin_role(role_key: str, body: BuiltInPermsIn,
                                user: dict = Depends(require_roles(*_MANAGE_ROLES))):
    """Edit an existing BUILT-IN role's permission list. The static defaults
    stay intact — we persist a tenant-scoped override document that GET
    /roles/matrix merges on top."""
    if role_key not in PERMISSION_MATRIX:
        raise HTTPException(404, f"Built-in role '{role_key}' not found")
    if role_key == "superadmin" and user["role"] != ROLE_SUPERADMIN:
        raise HTTPException(403, "Only super-admin can edit the superadmin role")
    # Dedupe + strip empties. Wildcard patterns (customers.*, *) allowed.
    cleaned = list(dict.fromkeys(p.strip() for p in body.permissions if p and p.strip()))
    now = now_iso()
    await db.builtin_role_overrides.update_one(
        {"tenant_id": user["tenant_id"], "role": role_key},
        {"$set": {"permissions": cleaned, "updated_at": now,
                    "updated_by": user["id"]},
         "$setOnInsert": {"tenant_id": user["tenant_id"], "role": role_key,
                            "created_at": now}},
        upsert=True,
    )
    await audit(user["tenant_id"], user["id"], "builtin_role.update", role_key,
                meta={"count": len(cleaned)})
    return {"success": True, "role": role_key, "permissions": cleaned}


@router.delete("/roles/matrix/{role_key}")
async def reset_builtin_role(role_key: str,
                               user: dict = Depends(require_roles(*_MANAGE_ROLES))):
    """Remove any tenant override for this built-in role — reverting it to
    the shipped default set."""
    if role_key not in PERMISSION_MATRIX:
        raise HTTPException(404, f"Built-in role '{role_key}' not found")
    await db.builtin_role_overrides.delete_one(
        {"tenant_id": user["tenant_id"], "role": role_key},
    )
    await audit(user["tenant_id"], user["id"], "builtin_role.reset", role_key)
    return {"success": True, "role": role_key,
             "reverted_to": PERMISSION_MATRIX[role_key]}
