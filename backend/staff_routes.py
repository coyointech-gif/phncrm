"""Module 7: Staff (field staff) Management."""
import csv
import io
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field
from core import (
    db, get_current_user, audit, new_id, now_iso, require_roles,
    verify_password,
    ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER,
)
from staff_id_service import generate_staff_code

router = APIRouter(tags=["staff"])


class StaffIn(BaseModel):
    name: str
    phone: str = Field(min_length=6, max_length=20)
    email: Optional[str] = None
    role: str = "field_staff"  # field_staff | supervisor
    zone_id: Optional[str] = None
    device_id: Optional[str] = None
    status: str = "active"  # active, inactive, on_duty
    hourly_rate: float = 0.0
    base_salary: float = 0.0
    daily_hours: Optional[float] = None  # per-staff override; falls back to tenant default
    address: Optional[str] = None
    emergency_contact: Optional[str] = None
    date_of_joining: Optional[str] = None
    staff_code: Optional[str] = None  # auto-generated if empty


@router.post("/staff")
async def create_staff(body: StaffIn,
                       user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    if await db.field_staff.find_one({"tenant_id": user["tenant_id"], "phone": body.phone}):
        raise HTTPException(400, "Phone already exists")
    if body.device_id:
        existing = await db.field_staff.find_one(
            {"tenant_id": user["tenant_id"], "device_id": body.device_id}, {"_id": 0}
        )
        if existing:
            raise HTTPException(400, "Device already bound to another staff")
    payload = body.model_dump()
    if not payload.get("staff_code"):
        payload["staff_code"] = await generate_staff_code(user["tenant_id"], body.role)
    doc = {"id": new_id(), "tenant_id": user["tenant_id"],
           **payload, "created_at": now_iso()}
    await db.field_staff.insert_one(doc)
    await audit(user["tenant_id"], user["id"], "staff.create", doc["id"])
    doc.pop("_id", None)
    return doc


@router.get("/staff")
async def list_staff(status: Optional[str] = None, zone_id: Optional[str] = None,
                     include_deleted: bool = False,
                     user: dict = Depends(get_current_user)):
    q = {"tenant_id": user["tenant_id"]}
    if status:
        q["status"] = status
    if zone_id:
        q["zone_id"] = zone_id
    # Soft-delete filter — deleted staff are hidden by default. Super-admins
    # can opt in via `?include_deleted=true` to review/restore.
    # Iter 87 — treat "missing", null, empty-string and false as "not deleted".
    # Historical records created before the soft-delete column existed have
    # no `deleted_at` field at all — MongoDB's `null` in $in matches missing
    # fields, but being explicit shields against odd legacy values.
    if not include_deleted:
        q["$or"] = [
            {"deleted_at": None},
            {"deleted_at": ""},
            {"deleted_at": {"$exists": False}},
        ]
    staff = await db.field_staff.find(q, {"_id": 0}).sort("created_at", -1).to_list(2000)
    # attach performance stats
    for s in staff:
        s["tasks_completed"] = await db.tasks.count_documents(
            {"tenant_id": user["tenant_id"], "assigned_staff_id": s["id"], "status": "completed"}
        )
        s["tasks_pending"] = await db.tasks.count_documents(
            {"tenant_id": user["tenant_id"], "assigned_staff_id": s["id"], "status": "pending"}
        )
    return staff


@router.put("/staff/{sid}")
async def update_staff(sid: str, body: StaffIn,
                       user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    existing = await db.field_staff.find_one({"id": sid, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not existing:
        raise HTTPException(404, "Not found")
    if body.device_id and body.device_id != existing.get("device_id"):
        clash = await db.field_staff.find_one(
            {"tenant_id": user["tenant_id"], "device_id": body.device_id, "id": {"$ne": sid}},
            {"_id": 0},
        )
        if clash:
            raise HTTPException(400, "Device already bound to another staff")
    payload = body.model_dump()
    # Preserve existing staff_code if none provided
    if not payload.get("staff_code"):
        payload["staff_code"] = existing.get("staff_code") or await generate_staff_code(
            user["tenant_id"], body.role
        )
    await db.field_staff.update_one(
        {"id": sid, "tenant_id": user["tenant_id"]},
        {"$set": payload},
    )
    await audit(user["tenant_id"], user["id"], "staff.update", sid)
    return {"success": True}


@router.delete("/staff/{sid}")
async def delete_staff(sid: str, hard: bool = False,
                       user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN))):
    """Soft-delete a staff record by default (keeps audit / historical
    attendance & task references intact). Super-admins can pass `?hard=true`
    to purge — only allowed when no pending tasks exist."""
    existing = await db.field_staff.find_one({"id": sid, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not existing:
        raise HTTPException(404, "Not found")

    pending_tasks = await db.tasks.count_documents({
        "tenant_id": user["tenant_id"], "assigned_staff_id": sid, "status": "pending",
    })
    if pending_tasks > 0 and hard:
        raise HTTPException(
            400, f"Cannot hard-delete: {pending_tasks} pending task(s) still assigned. Reassign first.",
        )

    if hard:
        if user["role"] != ROLE_SUPERADMIN:
            raise HTTPException(403, "Only super-admin can hard-delete")
        await db.field_staff.delete_one({"id": sid, "tenant_id": user["tenant_id"]})
        await audit(user["tenant_id"], user["id"], "staff.hard_delete", sid)
        return {"success": True, "hard_deleted": True}

    # Soft-delete: mark deleted_at + status inactive
    await db.field_staff.update_one(
        {"id": sid, "tenant_id": user["tenant_id"]},
        {"$set": {
            "deleted_at": now_iso(), "deleted_by": user["id"],
            "status": "inactive",
        }},
    )
    await audit(user["tenant_id"], user["id"], "staff.soft_delete", sid)
    return {"success": True, "soft_deleted": True, "pending_tasks": pending_tasks}


@router.post("/staff/{sid}/restore")
async def restore_staff(sid: str,
                        user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN))):
    """Restore a soft-deleted staff record."""
    res = await db.field_staff.update_one(
        {"id": sid, "tenant_id": user["tenant_id"]},
        {"$set": {"deleted_at": None, "deleted_by": None, "status": "active"}},
    )
    if res.matched_count == 0:
        raise HTTPException(404, "Not found")
    await audit(user["tenant_id"], user["id"], "staff.restore", sid)
    return {"success": True}


class BulkDeleteStaffIn(BaseModel):
    ids: List[str]
    password: str
    hard: bool = False


@router.post("/staff/bulk-delete")
async def bulk_delete_staff(body: BulkDeleteStaffIn,
                              user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN))):
    """Bulk delete field staff. Requires the caller to re-enter their
    password. Soft-delete by default; hard-delete only for superadmin AND
    only when no pending tasks exist on any of the selected staff."""
    if not body.ids:
        raise HTTPException(400, "No staff selected")
    fresh = await db.users.find_one({"id": user["id"]}, {"_id": 0, "password_hash": 1})
    if not fresh or not verify_password(body.password, fresh.get("password_hash", "")):
        raise HTTPException(401, "Incorrect password — please try again.")

    q = {"id": {"$in": body.ids}, "tenant_id": user["tenant_id"]}
    if body.hard:
        if user["role"] != ROLE_SUPERADMIN:
            raise HTTPException(403, "Only super-admin can hard-delete")
        pending = await db.tasks.count_documents({
            "tenant_id": user["tenant_id"],
            "assigned_staff_id": {"$in": body.ids},
            "status": "pending",
        })
        if pending > 0:
            raise HTTPException(400,
                f"Cannot hard-delete: {pending} pending task(s) still assigned across selected staff. Reassign first.")
        res = await db.field_staff.delete_many(q)
        await audit(user["tenant_id"], user["id"], "staff.bulk_hard_delete",
                    ",".join(body.ids), meta={"count": res.deleted_count})
        return {"success": True, "hard_deleted": res.deleted_count}

    res = await db.field_staff.update_many(
        q, {"$set": {"deleted_at": now_iso(), "deleted_by": user["id"],
                       "status": "inactive"}},
    )
    await audit(user["tenant_id"], user["id"], "staff.bulk_soft_delete",
                ",".join(body.ids), meta={"count": res.modified_count})
    return {"success": True, "soft_deleted": res.modified_count}


# ------------------------------------------------------------------
# Staff CSV export / import — for cross-environment sync
# (deployed prod ↔ preview builder). Super-admin only.
# ------------------------------------------------------------------
_CSV_COLUMNS = [
    "name", "phone", "email", "role", "staff_code",
    "zone_id", "device_id", "status", "hourly_rate", "base_salary",
    "daily_hours", "address", "emergency_contact", "date_of_joining",
]


@router.get("/staff/export.csv", response_class=PlainTextResponse)
async def export_staff_csv(user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN))):
    """Download all active staff as CSV. Use to sync between environments."""
    rows = await db.field_staff.find(
        {"tenant_id": user["tenant_id"], "deleted_at": {"$in": [None, ""]}},
        {"_id": 0},
    ).to_list(5000)
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=_CSV_COLUMNS, extrasaction="ignore")
    w.writeheader()
    for r in rows:
        w.writerow(r)
    return PlainTextResponse(
        content=buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="staff-export.csv"'},
    )


@router.post("/staff/import")
async def import_staff_csv(file: UploadFile = File(...),
                           user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN))):
    """Upsert staff records from a CSV. Matches on `phone`. Existing rows
    are updated; new phones create new staff."""
    if not file.filename.lower().endswith(".csv"):
        raise HTTPException(400, "Only .csv files supported")
    raw = (await file.read()).decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(raw))
    created = updated = skipped = 0
    errors: list = []
    for i, row in enumerate(reader, start=2):
        phone = (row.get("phone") or "").strip()
        name = (row.get("name") or "").strip()
        if not phone or not name:
            skipped += 1
            errors.append(f"row {i}: missing name/phone")
            continue
        # normalise numeric fields
        for f in ("hourly_rate", "base_salary", "daily_hours"):
            v = (row.get(f) or "").strip()
            if v:
                row[f] = float(v)
            elif f == "daily_hours":
                row[f] = None
            else:
                row[f] = 0.0
        row.setdefault("role", "field_staff")
        row.setdefault("status", "active")

        existing = await db.field_staff.find_one(
            {"tenant_id": user["tenant_id"], "phone": phone}, {"_id": 0},
        )
        if existing:
            # update in-place, preserve id/tenant_id/created_at
            update_doc = {k: row.get(k) for k in _CSV_COLUMNS if row.get(k) not in (None, "")}
            await db.field_staff.update_one(
                {"id": existing["id"], "tenant_id": user["tenant_id"]},
                {"$set": update_doc},
            )
            updated += 1
        else:
            payload = {k: row.get(k) for k in _CSV_COLUMNS}
            if not payload.get("staff_code"):
                payload["staff_code"] = await generate_staff_code(user["tenant_id"], payload["role"])
            doc = {"id": new_id(), "tenant_id": user["tenant_id"],
                   **payload, "created_at": now_iso()}
            await db.field_staff.insert_one(doc)
            created += 1
    await audit(user["tenant_id"], user["id"], "staff.csv_import",
                target="", meta={"created": created, "updated": updated, "skipped": skipped})
    return {"created": created, "updated": updated, "skipped": skipped, "errors": errors[:20]}


@router.get("/attendance")
async def list_attendance(date: Optional[str] = None, staff_id: Optional[str] = None,
                          user: dict = Depends(get_current_user)):
    q = {"tenant_id": user["tenant_id"]}
    if date:
        q["date"] = date
    if staff_id:
        q["staff_id"] = staff_id
    return await db.attendance.find(q, {"_id": 0}).sort("date", -1).to_list(500)
