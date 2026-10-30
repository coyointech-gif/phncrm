"""Hospital directory — used by:
  • Ambulance partners to declare which hospitals they're attached to
  • Ambulance drop-address picker to show attached hospitals to customers
  • Super-admin CMS to maintain the master list

Endpoints:
  /admin/hospitals               CRUD (super-admin)
  /admin/hospitals/lookup        Search dropdown for the service-partner form
  /me/hospitals/attached         Customer — attached to a given ambulance partner
"""
import re
import io
import csv
import uuid
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from core import db, new_id, now_iso, require_roles, audit, get_current_customer
from core import SafeCsvWriter

ADMIN_DEP = require_roles("superadmin", "admin")
CUST_DEP = Depends(get_current_customer)


admin_router = APIRouter(prefix="/admin/hospitals", tags=["admin-hospitals"])
customer_router = APIRouter(tags=["customer-hospitals"])


def _scope(user: dict) -> dict:
    return {"tenant_id": user["tenant_id"]}


# ─────────── Models ───────────
class HospitalIn(BaseModel):
    name: str = Field(..., min_length=2, max_length=160)
    speciality: Optional[str] = None
    is_super_speciality: bool = False
    has_trauma_care: bool = False
    has_road_accident_care: bool = False
    has_air_ambulance: bool = False
    state: Optional[str] = None
    district: Optional[str] = None
    lsgd: Optional[str] = None
    address: Optional[str] = None
    pincode: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    lat: Optional[float] = None
    lng: Optional[float] = None
    is_active: bool = True


class HospitalUpdate(BaseModel):
    name: Optional[str] = None
    speciality: Optional[str] = None
    is_super_speciality: Optional[bool] = None
    has_trauma_care: Optional[bool] = None
    has_road_accident_care: Optional[bool] = None
    has_air_ambulance: Optional[bool] = None
    state: Optional[str] = None
    district: Optional[str] = None
    lsgd: Optional[str] = None
    address: Optional[str] = None
    pincode: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    lat: Optional[float] = None
    lng: Optional[float] = None
    is_active: Optional[bool] = None


# ─────────── Admin CRUD ───────────
@admin_router.get("")
async def list_hospitals(
    q: Optional[str] = None,
    state: Optional[str] = None,
    district: Optional[str] = None,
    is_active: Optional[bool] = None,
    limit: int = 200,
    user: dict = Depends(ADMIN_DEP),
):
    query = _scope(user)
    if q:
        query["$or"] = [
            {"name": {"$regex": re.escape(q), "$options": "i"}},
            {"speciality": {"$regex": re.escape(q), "$options": "i"}},
            {"district": {"$regex": re.escape(q), "$options": "i"}},
        ]
    if state: query["state"] = state
    if district: query["district"] = district
    if is_active is not None: query["is_active"] = is_active
    docs = await db.hospitals.find(query, {"_id": 0}).sort("name", 1).limit(limit).to_list(length=limit)
    return {"hospitals": docs, "count": len(docs)}


@admin_router.get("/lookup")
async def hospital_lookup(q: Optional[str] = None, limit: int = 30,
                           user: dict = Depends(ADMIN_DEP)):
    """Lightweight search — used by the ambulance-partner attach-hospital picker."""
    query = {**_scope(user), "is_active": True}
    if q:
        query["name"] = {"$regex": re.escape(q), "$options": "i"}
    docs = await db.hospitals.find(
        query,
        {"_id": 0, "id": 1, "name": 1, "district": 1, "state": 1,
         "speciality": 1, "is_super_speciality": 1,
         "has_trauma_care": 1, "has_air_ambulance": 1},
    ).sort("name", 1).limit(limit).to_list(length=limit)
    return {"hospitals": docs}


# NOTE: /csv-template and /import-csv MUST be declared before the `/{hid}`
# routes below, otherwise FastAPI's path matcher will treat "csv-template" and
# "import-csv" as a hospital `hid` and return 404.
@admin_router.get("/csv-template")
async def download_csv_template(user: dict = Depends(ADMIN_DEP)):
    """Blank CSV template with all supported columns + 2 sample rows."""
    buf = io.StringIO()
    w = SafeCsvWriter(buf)
    w.writerow(CSV_COLUMNS)
    for row in _SAMPLE_ROWS:
        w.writerow(row)
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="hospitals-template.csv"'},
    )


@admin_router.post("/import-csv")
async def import_hospitals_csv(
    file: UploadFile = File(...), user: dict = Depends(ADMIN_DEP),
):
    """Bulk-upsert hospitals from a CSV. Matches by (tenant_id, name)."""
    if not file.filename.lower().endswith(".csv"):
        raise HTTPException(400, "Please upload a .csv file")
    raw = (await file.read()).decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(raw))
    if not reader.fieldnames or "name" not in reader.fieldnames:
        raise HTTPException(400, "CSV must include a 'name' column")

    created, updated, skipped, errors = 0, 0, 0, []
    for idx, row in enumerate(reader, start=2):  # header = line 1
        name = (row.get("name") or "").strip()
        if len(name) < 2:
            skipped += 1
            errors.append({"row": idx, "error": "Missing or too-short name"})
            continue
        doc = {
            "name": name,
            "speciality": (row.get("speciality") or "").strip() or None,
            "is_super_speciality": _as_bool(row.get("is_super_speciality")),
            "has_trauma_care": _as_bool(row.get("has_trauma_care")),
            "has_road_accident_care": _as_bool(row.get("has_road_accident_care")),
            "has_air_ambulance": _as_bool(row.get("has_air_ambulance")),
            "state": (row.get("state") or "").strip() or None,
            "district": (row.get("district") or "").strip() or None,
            "lsgd": (row.get("lsgd") or "").strip() or None,
            "address": (row.get("address") or "").strip() or None,
            "pincode": (row.get("pincode") or "").strip() or None,
            "phone": (row.get("phone") or "").strip() or None,
            "email": (row.get("email") or "").strip() or None,
            "lat": _as_float(row.get("lat")),
            "lng": _as_float(row.get("lng")),
            "is_active": _as_bool(row.get("is_active")) if row.get("is_active") not in (None, "") else True,
            "updated_at": now_iso(),
            "updated_by_id": user["id"],
        }
        existing = await db.hospitals.find_one(
            {"tenant_id": user["tenant_id"], "name": name}, {"_id": 0, "id": 1},
        )
        if existing:
            await db.hospitals.update_one(
                {"id": existing["id"], **_scope(user)}, {"$set": doc},
            )
            updated += 1
        else:
            doc.update({
                "id": new_id(),
                **_scope(user),
                "created_at": now_iso(),
                "created_by_id": user["id"],
            })
            await db.hospitals.insert_one(doc)
            created += 1

    await audit(user["tenant_id"], user["id"], "hospital.csv-import",
                 f"created={created} updated={updated} skipped={skipped}")
    return {
        "ok": True,
        "created": created,
        "updated": updated,
        "skipped": skipped,
        "errors": errors[:50],
    }


@admin_router.post("")
async def create_hospital(body: HospitalIn, user: dict = Depends(ADMIN_DEP)):
    hid = new_id()
    doc = {
        "id": hid,
        **_scope(user),
        **body.model_dump(),
        "created_at": now_iso(),
        "created_by_id": user["id"],
    }
    await db.hospitals.insert_one(doc)
    doc.pop("_id", None)
    await audit(user["tenant_id"], user["id"], "hospital.create", hid)
    return doc


@admin_router.get("/{hid}")
async def get_hospital(hid: str, user: dict = Depends(ADMIN_DEP)):
    doc = await db.hospitals.find_one({"id": hid, **_scope(user)}, {"_id": 0})
    if not doc:
        raise HTTPException(404, "Hospital not found")
    return doc


@admin_router.put("/{hid}")
async def update_hospital(hid: str, body: HospitalUpdate, user: dict = Depends(ADMIN_DEP)):
    upd = {k: v for k, v in body.model_dump(exclude_none=True).items()}
    if not upd:
        raise HTTPException(400, "Nothing to update")
    upd["updated_at"] = now_iso()
    r = await db.hospitals.update_one(
        {"id": hid, **_scope(user)}, {"$set": upd},
    )
    if r.matched_count == 0:
        raise HTTPException(404, "Hospital not found")
    doc = await db.hospitals.find_one({"id": hid, **_scope(user)}, {"_id": 0})
    await audit(user["tenant_id"], user["id"], "hospital.update", hid)
    return doc


@admin_router.delete("/{hid}")
async def delete_hospital(hid: str, user: dict = Depends(ADMIN_DEP)):
    r = await db.hospitals.delete_one({"id": hid, **_scope(user)})
    if r.deleted_count == 0:
        raise HTTPException(404, "Hospital not found")
    await audit(user["tenant_id"], user["id"], "hospital.delete", hid)
    return {"ok": True}


# ─────────── CSV import / template ───────────
CSV_COLUMNS = [
    "name", "speciality", "is_super_speciality",
    "has_trauma_care", "has_road_accident_care", "has_air_ambulance",
    "state", "district", "lsgd", "address", "pincode",
    "phone", "email", "lat", "lng", "is_active",
]

_SAMPLE_ROWS = [
    ["KIMS Health Trivandrum", "Multi-speciality", "true", "true", "true", "false",
     "Kerala", "Thiruvananthapuram", "Thiruvananthapuram Corporation",
     "Anayara P.O., Trivandrum", "695029", "+914712941400", "info@kims.example",
     "8.5028", "76.9268", "true"],
    ["General Hospital Ernakulam", "General", "false", "false", "true", "false",
     "Kerala", "Ernakulam", "Kochi Corporation",
     "General Hospital Road, Ernakulam", "682011", "+914842361251", "",
     "9.9820", "76.2820", "true"],
]


def _as_bool(v):
    if isinstance(v, bool): return v
    if v is None: return False
    s = str(v).strip().lower()
    return s in ("1", "true", "yes", "y", "t")


def _as_float(v):
    if v in (None, ""): return None
    try: return float(v)
    except (TypeError, ValueError): return None


# ─────────── Customer ───────────
@customer_router.get("/me/ambulance/{pid}/hospitals")
async def attached_hospitals_for_customer(
    pid: str, cust: dict = CUST_DEP,
):
    """Returns hospitals attached to an ambulance partner. When the partner
    has the "any hospital" flag set (or no explicit attachments), the entire
    active hospital directory is returned so the customer can still pick."""
    p = await db.service_partners.find_one(
        {"id": pid, "tenant_id": cust["tenant_id"], "is_active": True},
        {"_id": 0, "attached_hospital_ids": 1, "any_hospital": 1},
    )
    if not p:
        raise HTTPException(404, "Ambulance partner not found")
    if p.get("any_hospital") or not p.get("attached_hospital_ids"):
        query = {"tenant_id": cust["tenant_id"], "is_active": True}
    else:
        query = {"tenant_id": cust["tenant_id"], "is_active": True,
                  "id": {"$in": list(p["attached_hospital_ids"])}}
    docs = await db.hospitals.find(
        query,
        {"_id": 0, "id": 1, "name": 1, "speciality": 1, "is_super_speciality": 1,
         "has_trauma_care": 1, "has_road_accident_care": 1, "has_air_ambulance": 1,
         "district": 1, "state": 1, "address": 1, "phone": 1, "lat": 1, "lng": 1},
    ).sort("name", 1).limit(200).to_list(length=200)
    return {"hospitals": docs, "any_hospital": bool(p.get("any_hospital"))}
