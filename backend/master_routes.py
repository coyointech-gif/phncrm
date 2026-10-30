"""Master Control: Locations, Health Zones, Collection Schedules, Drop Locations."""
import csv
from core import SafeCsvWriter
import io
from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile, File
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from typing import Optional, List
from core import (
    db, get_current_user, get_tenant_id, audit, new_id, now_iso,
    require_roles, ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_OFFICE,
)

router = APIRouter(tags=["master"])

LOC_TYPES = ["state", "district", "lsgd", "ward"]
HIERARCHY = {"state": None, "district": "state", "lsgd": "district", "ward": "lsgd"}
LSGD_TYPES = ["corporation", "municipality", "grama_panchayat"]


# ---------------- Models ----------------
class LocationIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    type: str
    parent_id: Optional[str] = None
    lsgd_type: Optional[str] = None    # corporation | municipality | grama_panchayat
    ward_no: Optional[str] = None       # kept as str so "1A" etc. is supported


class ZoneIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    district_id: Optional[str] = None
    lsgd_id: Optional[str] = None
    ward_ids: List[str] = []


class ScheduleIn(BaseModel):
    zone_id: Optional[str] = None
    ward_id: Optional[str] = None
    days: List[str]
    start_time: str
    end_time: str


class DropLocationIn(BaseModel):
    name: str
    latitude: float
    longitude: float
    district_id: Optional[str] = None
    lsgd_id: Optional[str] = None
    # Multi-zone support (iter-13); legacy zone_id kept for back-compat
    zone_id: Optional[str] = None
    zone_ids: List[str] = []
    # Access — public (open to customers) or private (staff-only godown)
    access: str = "public"  # "public" | "private"
    # Schedule fields (apply only when access == "public")
    available_days: List[str] = []
    start_time: str = "06:00"
    end_time: str = "18:00"
    schedule_type: str = "weekly"  # "weekly" | "alternate_week"
    start_date: Optional[str] = None  # anchor ISO date (YYYY-MM-DD), required for alternate_week
    blocked_dates: List[str] = []     # holiday / temporarily closed dates (YYYY-MM-DD)

    def model_post_init(self, __context) -> None:
        if self.access not in ("public", "private"):
            raise ValueError("access must be public or private")
        if self.schedule_type not in ("weekly", "alternate_week"):
            raise ValueError("schedule_type must be weekly or alternate_week")
        # Normalise: if only legacy zone_id is supplied, mirror into zone_ids
        if self.zone_id and not self.zone_ids:
            object.__setattr__(self, "zone_ids", [self.zone_id])
        # Mirror first multi-select back to legacy zone_id for back-compat readers
        if self.zone_ids and not self.zone_id:
            object.__setattr__(self, "zone_id", self.zone_ids[0])
        # Private godowns don't need schedule payload — clear defaults
        if self.access == "private":
            object.__setattr__(self, "available_days", [])
            object.__setattr__(self, "blocked_dates", [])


# ============= Locations =============
@router.post("/locations")
async def create_location(body: LocationIn, request: Request,
                          user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    if body.type not in LOC_TYPES:
        raise HTTPException(400, "Invalid type")
    if body.type == "lsgd":
        if body.lsgd_type and body.lsgd_type not in LSGD_TYPES:
            raise HTTPException(400, f"lsgd_type must be one of {LSGD_TYPES}")
    expected_parent = HIERARCHY[body.type]
    if expected_parent is None:
        if body.parent_id:
            raise HTTPException(400, "State cannot have parent")
    else:
        if not body.parent_id:
            raise HTTPException(400, f"{body.type} requires a {expected_parent} parent")
        parent = await db.locations.find_one(
            {"id": body.parent_id, "tenant_id": user["tenant_id"], "type": expected_parent}, {"_id": 0}
        )
        if not parent:
            raise HTTPException(400, f"Invalid parent. A {body.type} must be created under a {expected_parent}")
    doc = {
        "id": new_id(),
        "tenant_id": user["tenant_id"],
        "name": body.name,
        "type": body.type,
        "parent_id": body.parent_id,
        "lsgd_type": body.lsgd_type if body.type == "lsgd" else None,
        "ward_no": body.ward_no if body.type == "ward" else None,
        "created_at": now_iso(),
    }
    await db.locations.insert_one(doc)
    await audit(user["tenant_id"], user["id"], "master.location.create", doc["id"],
                meta={"type": body.type, "name": body.name})
    doc.pop("_id", None)
    return doc


@router.get("/locations")
async def list_locations(type: Optional[str] = None, parent_id: Optional[str] = None,
                         user: dict = Depends(get_current_user)):
    q = {"tenant_id": user["tenant_id"]}
    if type:
        q["type"] = type
    if parent_id:
        q["parent_id"] = parent_id
    items = await db.locations.find(q, {"_id": 0}).to_list(5000)
    return items


@router.get("/locations/tree")
async def location_tree(user: dict = Depends(get_current_user)):
    items = await db.locations.find({"tenant_id": user["tenant_id"]}, {"_id": 0}).to_list(10000)
    by_parent = {}
    for it in items:
        by_parent.setdefault(it.get("parent_id"), []).append(it)

    def build(node):
        return {**node, "children": [build(c) for c in by_parent.get(node["id"], [])]}

    roots = [build(r) for r in by_parent.get(None, [])]
    return roots


@router.put("/locations/{loc_id}")
async def update_location(loc_id: str, body: LocationIn,
                          user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    loc = await db.locations.find_one({"id": loc_id, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not loc:
        raise HTTPException(404, "Not found")
    updates = {"name": body.name}
    if loc["type"] == "lsgd":
        if body.lsgd_type and body.lsgd_type not in LSGD_TYPES:
            raise HTTPException(400, f"lsgd_type must be one of {LSGD_TYPES}")
        updates["lsgd_type"] = body.lsgd_type
    if loc["type"] == "ward":
        updates["ward_no"] = body.ward_no
    await db.locations.update_one(
        {"id": loc_id, "tenant_id": user["tenant_id"]},
        {"$set": updates},
    )
    await audit(user["tenant_id"], user["id"], "master.location.update", loc_id)
    return {"success": True}


# ---------------- CSV import/template for Locations ----------------
_LOC_TEMPLATES = {
    "district": ["state_name", "district_name"],
    "lsgd": ["state_name", "district_name", "lsgd_name", "lsgd_type"],
    "ward": ["state_name", "district_name", "lsgd_name", "ward_no", "ward_name"],
}
_LOC_SAMPLE = {
    "district": [["Kerala", "Ernakulam"], ["Kerala", "Thrissur"]],
    "lsgd": [["Kerala", "Ernakulam", "Kochi Corporation", "corporation"],
              ["Kerala", "Thrissur", "Chalakudy Municipality", "municipality"],
              ["Kerala", "Ernakulam", "Edakkattuvayal", "grama_panchayat"]],
    "ward": [["Kerala", "Ernakulam", "Kochi Corporation", "1", "Fort Kochi"],
              ["Kerala", "Ernakulam", "Kochi Corporation", "2", "Mattancherry"]],
}


@router.get("/locations/template")
async def location_template(type: str,
                             user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    if type not in _LOC_TEMPLATES:
        raise HTTPException(400, f"type must be one of {list(_LOC_TEMPLATES.keys())}")
    buf = io.StringIO()
    w = SafeCsvWriter(buf)
    w.writerow(_LOC_TEMPLATES[type])
    for row in _LOC_SAMPLE[type]:
        w.writerow(row)
    buf.seek(0)
    return StreamingResponse(
        io.BytesIO(buf.getvalue().encode("utf-8")),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="locations_{type}_template.csv"'},
    )


async def _find_or_get(tid: str, name: str, type_: str, parent_id: Optional[str]):
    q = {"tenant_id": tid, "type": type_, "name": name}
    if parent_id is not None:
        q["parent_id"] = parent_id
    return await db.locations.find_one(q, {"_id": 0})


async def _find_or_create_location(tid: str, name: str, type_: str,
                                     parent_id: Optional[str], extra: Optional[dict] = None):
    """Find by (tenant, type, name, parent) or create a new location row."""
    found = await _find_or_get(tid, name, type_, parent_id)
    if found:
        return found
    doc = {
        "id": new_id(), "tenant_id": tid, "name": name, "type": type_,
        "parent_id": parent_id, "created_at": now_iso(),
    }
    if extra:
        doc.update(extra)
    await db.locations.insert_one(doc)
    doc.pop("_id", None)
    return doc


@router.post("/locations/import")
async def import_locations(type: str, file: UploadFile = File(...),
                            user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    if type not in _LOC_TEMPLATES:
        raise HTTPException(400, f"type must be one of {list(_LOC_TEMPLATES.keys())}")
    raw = (await file.read()).decode("utf-8", errors="replace")
    reader = csv.DictReader(io.StringIO(raw))
    header = reader.fieldnames or []
    expected = _LOC_TEMPLATES[type]
    missing = [c for c in expected if c not in header]
    if missing:
        raise HTTPException(400, f"CSV missing columns: {missing}")
    tid = user["tenant_id"]
    created = 0
    skipped = 0
    errors: list = []
    for i, row in enumerate(reader, start=2):
        try:
            state = (row.get("state_name") or "").strip()
            if not state:
                raise ValueError("state_name empty")
            st = await _find_or_get(tid, state, "state", None)
            if not st:
                st = {"id": new_id(), "tenant_id": tid, "name": state, "type": "state",
                      "parent_id": None, "created_at": now_iso()}
                await db.locations.insert_one(st)
            if type in ("district", "lsgd", "ward"):
                dname = (row.get("district_name") or "").strip()
                if not dname:
                    raise ValueError("district_name empty")
                dst = await _find_or_get(tid, dname, "district", st["id"])
                if not dst:
                    dst = {"id": new_id(), "tenant_id": tid, "name": dname, "type": "district",
                           "parent_id": st["id"], "created_at": now_iso()}
                    await db.locations.insert_one(dst)
                    if type == "district":
                        created += 1
                        continue
                elif type == "district":
                    skipped += 1
                    continue
            if type in ("lsgd", "ward"):
                lname = (row.get("lsgd_name") or "").strip()
                if not lname:
                    raise ValueError("lsgd_name empty")
                lsgd = await _find_or_get(tid, lname, "lsgd", dst["id"])
                if not lsgd:
                    ltype = (row.get("lsgd_type") or "").strip().lower().replace(" ", "_") or None
                    if ltype and ltype not in LSGD_TYPES:
                        raise ValueError(f"lsgd_type must be one of {LSGD_TYPES}")
                    lsgd = {"id": new_id(), "tenant_id": tid, "name": lname, "type": "lsgd",
                            "parent_id": dst["id"], "lsgd_type": ltype, "created_at": now_iso()}
                    await db.locations.insert_one(lsgd)
                    if type == "lsgd":
                        created += 1
                        continue
                elif type == "lsgd":
                    skipped += 1
                    continue
            if type == "ward":
                wname = (row.get("ward_name") or "").strip()
                wno = (row.get("ward_no") or "").strip()
                if not wname:
                    raise ValueError("ward_name empty")
                existing = await _find_or_get(tid, wname, "ward", lsgd["id"])
                if existing:
                    skipped += 1
                    continue
                await db.locations.insert_one({
                    "id": new_id(), "tenant_id": tid, "name": wname, "type": "ward",
                    "parent_id": lsgd["id"], "ward_no": wno or None,
                    "created_at": now_iso(),
                })
                created += 1
        except Exception as e:
            errors.append({"row": i, "error": str(e)})
    await audit(tid, user["id"], "master.location.import",
                meta={"type": type, "created": created, "skipped": skipped,
                      "errors": len(errors)})
    return {"created": created, "skipped": skipped, "errors": errors}


@router.delete("/locations/{loc_id}")
async def delete_location(loc_id: str,
                          user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN))):
    loc = await db.locations.find_one({"id": loc_id, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not loc:
        raise HTTPException(404, "Not found")
    # check children
    child = await db.locations.find_one({"parent_id": loc_id, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if child:
        raise HTTPException(400, "Cannot delete: has child locations")
    # check linked customers
    cust = await db.customers.find_one(
        {"$or": [{"ward_id": loc_id}, {"lsgd_id": loc_id}], "tenant_id": user["tenant_id"]}, {"_id": 0}
    )
    if cust:
        raise HTTPException(400, "Cannot delete: linked to customers")
    await db.locations.delete_one({"id": loc_id, "tenant_id": user["tenant_id"]})
    await audit(user["tenant_id"], user["id"], "master.location.delete", loc_id)
    return {"success": True}


# ============= Health Zones =============
@router.post("/zones")
async def create_zone(body: ZoneIn,
                      user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    # Ward can only belong to one zone: check
    for wid in body.ward_ids:
        existing = await db.health_zone_wards.find_one(
            {"tenant_id": user["tenant_id"], "ward_id": wid}, {"_id": 0}
        )
        if existing:
            raise HTTPException(400, f"Ward {wid} already in another zone")
    zone = {
        "id": new_id(),
        "tenant_id": user["tenant_id"],
        "name": body.name,
        "district_id": body.district_id,
        "lsgd_id": body.lsgd_id,
        "created_at": now_iso(),
    }
    await db.health_zones.insert_one(zone)
    for wid in body.ward_ids:
        await db.health_zone_wards.insert_one({
            "id": new_id(), "tenant_id": user["tenant_id"],
            "zone_id": zone["id"], "ward_id": wid,
        })
    # Auto-sync: any customer in these wards now inherits the new zone.
    if body.ward_ids:
        await db.customers.update_many(
            {"tenant_id": user["tenant_id"], "ward_id": {"$in": body.ward_ids}},
            {"$set": {"zone_id": zone["id"]}},
        )
    await audit(user["tenant_id"], user["id"], "master.zone.create", zone["id"],
                meta={"name": body.name, "wards": len(body.ward_ids)})
    zone.pop("_id", None)
    return zone


@router.get("/zones")
async def list_zones(user: dict = Depends(get_current_user)):
    zones = await db.health_zones.find({"tenant_id": user["tenant_id"]}, {"_id": 0}).to_list(1000)
    for z in zones:
        links = await db.health_zone_wards.find(
            {"tenant_id": user["tenant_id"], "zone_id": z["id"]}, {"_id": 0}
        ).to_list(1000)
        z["ward_ids"] = [ln["ward_id"] for ln in links]
    return zones


@router.put("/zones/{zone_id}")
async def update_zone(zone_id: str, body: ZoneIn,
                      user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    zone = await db.health_zones.find_one({"id": zone_id, "tenant_id": user["tenant_id"]}, {"_id": 0})
    if not zone:
        raise HTTPException(404, "Not found")
    # validate exclusivity
    for wid in body.ward_ids:
        existing = await db.health_zone_wards.find_one(
            {"tenant_id": user["tenant_id"], "ward_id": wid, "zone_id": {"$ne": zone_id}}, {"_id": 0}
        )
        if existing:
            raise HTTPException(400, f"Ward {wid} already in another zone")
    await db.health_zones.update_one(
        {"id": zone_id, "tenant_id": user["tenant_id"]},
        {"$set": {"name": body.name, "district_id": body.district_id, "lsgd_id": body.lsgd_id}},
    )
    await db.health_zone_wards.delete_many({"tenant_id": user["tenant_id"], "zone_id": zone_id})
    for wid in body.ward_ids:
        await db.health_zone_wards.insert_one({
            "id": new_id(), "tenant_id": user["tenant_id"],
            "zone_id": zone_id, "ward_id": wid,
        })
    # Auto-sync: customers in newly-included wards inherit this zone;
    # customers whose wards were removed have their zone cleared.
    await db.customers.update_many(
        {"tenant_id": user["tenant_id"], "zone_id": zone_id,
          "ward_id": {"$nin": body.ward_ids}},
        {"$set": {"zone_id": None}},
    )
    if body.ward_ids:
        await db.customers.update_many(
            {"tenant_id": user["tenant_id"], "ward_id": {"$in": body.ward_ids}},
            {"$set": {"zone_id": zone_id}},
        )
    await audit(user["tenant_id"], user["id"], "master.zone.update", zone_id)
    return {"success": True}


@router.delete("/zones/{zone_id}")
async def delete_zone(zone_id: str,
                      user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN))):
    await db.health_zone_wards.delete_many({"tenant_id": user["tenant_id"], "zone_id": zone_id})
    await db.health_zones.delete_one({"id": zone_id, "tenant_id": user["tenant_id"]})
    # Clear zone_id on any customer pointing at the deleted zone
    await db.customers.update_many(
        {"tenant_id": user["tenant_id"], "zone_id": zone_id},
        {"$set": {"zone_id": None}},
    )
    await audit(user["tenant_id"], user["id"], "master.zone.delete", zone_id)
    return {"success": True}


@router.get("/zones/template")
async def zones_template(user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    buf = io.StringIO()
    w = SafeCsvWriter(buf)
    w.writerow(["zone_name", "state_name", "district_name", "lsgd_name", "lsgd_type", "ward_names"])
    w.writerow(["North Zone", "Kerala", "Ernakulam", "Kochi Corporation", "corporation", "Fort Kochi|Mattancherry"])
    w.writerow(["South Zone", "Kerala", "Ernakulam", "Kochi Corporation", "corporation", "Willingdon Island"])
    return StreamingResponse(
        io.BytesIO(buf.getvalue().encode("utf-8")),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="zones_template.csv"'},
    )


@router.post("/zones/import")
async def import_zones(file: UploadFile = File(...),
                        user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    raw = (await file.read()).decode("utf-8", errors="replace")
    reader = csv.DictReader(io.StringIO(raw))
    tid = user["tenant_id"]
    created = 0
    updated = 0
    errors: list = []
    for i, row in enumerate(reader, start=2):
        try:
            zname = (row.get("zone_name") or "").strip()
            if not zname:
                raise ValueError("zone_name empty")

            # Resolve / auto-create hierarchy (state -> district -> lsgd -> wards)
            state_name = (row.get("state_name") or "").strip()
            if not state_name:
                raise ValueError("state_name empty")
            state = await _find_or_create_location(tid, state_name, "state", None)

            dname = (row.get("district_name") or "").strip()
            if not dname:
                raise ValueError("district_name empty")
            dst = await _find_or_create_location(tid, dname, "district", state["id"])

            lname = (row.get("lsgd_name") or "").strip()
            if not lname:
                raise ValueError("lsgd_name empty")
            lsgd_type = (row.get("lsgd_type") or "").strip().lower().replace(" ", "_") or None
            if lsgd_type and lsgd_type not in LSGD_TYPES:
                raise ValueError(f"lsgd_type must be one of {LSGD_TYPES}")
            lsgd = await _find_or_create_location(
                tid, lname, "lsgd", dst["id"],
                extra={"lsgd_type": lsgd_type} if lsgd_type else None,
            )

            ward_names = [w.strip() for w in (row.get("ward_names") or "").split("|") if w.strip()]
            ward_ids: list = []
            for wn in ward_names:
                wd = await _find_or_create_location(tid, wn, "ward", lsgd["id"])
                ward_ids.append(wd["id"])

            # Upsert zone — if it exists, update lsgd/district + replace ward links
            existing = await db.health_zones.find_one(
                {"tenant_id": tid, "name": zname}, {"_id": 0}
            )
            if existing:
                zone_id = existing["id"]
                await db.health_zones.update_one(
                    {"id": zone_id, "tenant_id": tid},
                    {"$set": {"district_id": dst["id"], "lsgd_id": lsgd["id"],
                              "updated_at": now_iso()}},
                )
                updated += 1
            else:
                zone_id = new_id()
                await db.health_zones.insert_one({
                    "id": zone_id, "tenant_id": tid, "name": zname,
                    "district_id": dst["id"], "lsgd_id": lsgd["id"],
                    "created_at": now_iso(),
                })
                created += 1

            # Replace ward links for this zone.
            # A ward can only belong to one zone — if it's linked elsewhere, detach first.
            await db.health_zone_wards.delete_many({"tenant_id": tid, "zone_id": zone_id})
            for wid in ward_ids:
                await db.health_zone_wards.delete_many(
                    {"tenant_id": tid, "ward_id": wid}
                )
                await db.health_zone_wards.insert_one({
                    "id": new_id(), "tenant_id": tid,
                    "zone_id": zone_id, "ward_id": wid,
                })
            # Auto-sync customers in any of the imported wards onto this zone
            if ward_ids:
                await db.customers.update_many(
                    {"tenant_id": tid, "ward_id": {"$in": ward_ids}},
                    {"$set": {"zone_id": zone_id}},
                )
        except Exception as e:
            errors.append({"row": i, "error": str(e)})
    await audit(tid, user["id"], "master.zone.import",
                meta={"created": created, "updated": updated, "errors": len(errors)})
    return {"created": created, "updated": updated, "errors": errors}


# ---------- Zone exports (CSV / PDF) ----------
async def _zones_export_rows(tid: str) -> list:
    """Build the [zone, district, lsgd, lsgd_type, ward_no, ward_name] rows
    consumed by both CSV and PDF exporters."""
    zones = await db.health_zones.find(
        {"tenant_id": tid}, {"_id": 0}
    ).sort("name", 1).to_list(2000)
    locs = await db.locations.find(
        {"tenant_id": tid}, {"_id": 0, "id": 1, "name": 1, "type": 1,
                              "parent_id": 1, "lsgd_type": 1, "ward_no": 1},
    ).to_list(20000)
    by_id = {loc["id"]: loc for loc in locs}
    links = await db.health_zone_wards.find(
        {"tenant_id": tid}, {"_id": 0, "zone_id": 1, "ward_id": 1},
    ).to_list(20000)
    wards_by_zone: dict = {}
    for lnk in links:
        wards_by_zone.setdefault(lnk["zone_id"], []).append(lnk["ward_id"])

    rows = []
    for z in zones:
        lsgd = by_id.get(z.get("lsgd_id") or "") or {}
        district = by_id.get(z.get("district_id") or lsgd.get("parent_id") or "") or {}
        ward_ids = wards_by_zone.get(z["id"], [])
        if not ward_ids:
            rows.append({
                "zone_name": z.get("name", ""),
                "district_name": district.get("name", ""),
                "lsgd_name": lsgd.get("name", ""),
                "lsgd_type": lsgd.get("lsgd_type", ""),
                "ward_no": "",
                "ward_name": "",
            })
            continue
        wlist = []
        for wid in ward_ids:
            w = by_id.get(wid) or {}
            wlist.append((
                str(w.get("ward_no") or ""),
                w.get("name") or "",
            ))
        wlist.sort(key=lambda x: (x[0] or "", x[1]))
        for ward_no, ward_name in wlist:
            rows.append({
                "zone_name": z.get("name", ""),
                "district_name": district.get("name", ""),
                "lsgd_name": lsgd.get("name", ""),
                "lsgd_type": lsgd.get("lsgd_type", ""),
                "ward_no": ward_no,
                "ward_name": ward_name,
            })
    return rows


@router.get("/zones/export.csv")
async def zones_export_csv(
    user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_OFFICE)),
):
    """Download all zones with their wards as a flat CSV — one row per ward."""
    rows = await _zones_export_rows(user["tenant_id"])
    buf = io.StringIO()
    w = SafeCsvWriter(buf)
    w.writerow(["zone_name", "district_name", "lsgd_name", "lsgd_type",
                "ward_no", "ward_name"])
    for r in rows:
        w.writerow([r["zone_name"], r["district_name"], r["lsgd_name"],
                    r["lsgd_type"], r["ward_no"], r["ward_name"]])
    fname = f"health_zones_{now_iso()[:10]}.csv"
    return StreamingResponse(
        io.BytesIO(buf.getvalue().encode("utf-8")),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@router.get("/zones/export.pdf")
async def zones_export_pdf(
    user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER, ROLE_OFFICE)),
):
    """Download all zones with their wards as a printable PDF, grouped by zone."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import (
        SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer,
    )
    tid = user["tenant_id"]
    rows = await _zones_export_rows(tid)
    tenant = await db.tenants.find_one({"id": tid}, {"_id": 0}) or {}

    # Group rows per zone
    by_zone: dict = {}
    for r in rows:
        by_zone.setdefault(r["zone_name"], []).append(r)

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=A4,
        leftMargin=14 * mm, rightMargin=14 * mm,
        topMargin=14 * mm, bottomMargin=14 * mm,
        title="Health Zones",
    )
    styles = getSampleStyleSheet()
    h1 = ParagraphStyle("h1", parent=styles["Title"], fontSize=18, leading=22,
                          textColor=colors.HexColor("#2D5A27"))
    h2 = ParagraphStyle("h2", parent=styles["Heading2"], fontSize=12,
                          leading=16, textColor=colors.HexColor("#1A1A1A"),
                          spaceAfter=4)
    sub = ParagraphStyle("sub", parent=styles["Normal"], fontSize=9,
                           textColor=colors.HexColor("#5C5A55"))
    body = ParagraphStyle("body", parent=styles["Normal"], fontSize=10)
    elements = []
    title = (tenant.get("name") or "Rescigo Health") + " — Health Zones"
    elements.append(Paragraph(title, h1))
    elements.append(Paragraph(
        f"Generated {now_iso()[:19].replace('T', ' ')} · {len(by_zone)} zones · {len(rows)} ward rows",
        sub,
    ))
    elements.append(Spacer(1, 8))

    if not by_zone:
        elements.append(Paragraph("No zones configured.", body))
    else:
        for zname in sorted(by_zone):
            grp = by_zone[zname]
            first = grp[0]
            district = first.get("district_name") or "—"
            lsgd = first.get("lsgd_name") or "—"
            lsgd_type = first.get("lsgd_type") or ""
            sub_line = f"{district} · {lsgd}" + (f" ({lsgd_type})" if lsgd_type else "")
            ward_count = sum(1 for x in grp if x.get("ward_name"))
            elements.append(Paragraph(
                f"<b>{zname}</b> &nbsp;<font color='#8A8780' size='9'>"
                f"{ward_count} ward{'s' if ward_count != 1 else ''}</font>",
                h2,
            ))
            elements.append(Paragraph(sub_line, sub))
            data = [["#", "Ward No.", "Ward Name"]]
            for i, r in enumerate(grp, start=1):
                if not r.get("ward_name"):
                    data.append([i, "—", "(no wards mapped)"])
                else:
                    data.append([i, r["ward_no"] or "—", r["ward_name"]])
            tbl = Table(data, colWidths=[12 * mm, 28 * mm, 130 * mm])
            tbl.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F7F6F2")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#5C5A55")),
                ("FONTSIZE", (0, 0), (-1, 0), 8),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 1), (-1, -1), 9),
                ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#E5E2D9")),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]))
            elements.append(tbl)
            elements.append(Spacer(1, 8))

    doc.build(elements)
    buf.seek(0)
    fname = f"health_zones_{now_iso()[:10]}.pdf"
    return StreamingResponse(
        buf, media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


# ============= Collection Schedules =============
@router.post("/schedules")
async def create_schedule(body: ScheduleIn,
                          user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    if not body.days:
        raise HTTPException(400, "At least one day required")
    if not body.zone_id and not body.ward_id:
        raise HTTPException(400, "Either zone_id or ward_id required")
    doc = {
        "id": new_id(),
        "tenant_id": user["tenant_id"],
        "zone_id": body.zone_id,
        "ward_id": body.ward_id,
        "days": body.days,
        "start_time": body.start_time,
        "end_time": body.end_time,
        "created_at": now_iso(),
    }
    await db.collection_schedules.insert_one(doc)
    await audit(user["tenant_id"], user["id"], "master.schedule.create", doc["id"])
    doc.pop("_id", None)
    return doc


@router.get("/schedules")
async def list_schedules(user: dict = Depends(get_current_user)):
    return await db.collection_schedules.find({"tenant_id": user["tenant_id"]}, {"_id": 0}).to_list(1000)


@router.put("/schedules/{sid}")
async def update_schedule(sid: str, body: ScheduleIn,
                          user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    if not body.days:
        raise HTTPException(400, "At least one day required")
    res = await db.collection_schedules.update_one(
        {"id": sid, "tenant_id": user["tenant_id"]},
        {"$set": body.model_dump()},
    )
    if res.matched_count == 0:
        raise HTTPException(404, "Not found")
    await audit(user["tenant_id"], user["id"], "master.schedule.update", sid)
    return {"success": True}


@router.delete("/schedules/{sid}")
async def delete_schedule(sid: str,
                          user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN))):
    await db.collection_schedules.delete_one({"id": sid, "tenant_id": user["tenant_id"]})
    await audit(user["tenant_id"], user["id"], "master.schedule.delete", sid)
    return {"success": True}


# ============= Drop Locations =============
@router.post("/drop-locations")
async def create_drop(body: DropLocationIn,
                      user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    if not (-90 <= body.latitude <= 90) or not (-180 <= body.longitude <= 180):
        raise HTTPException(400, "Invalid GPS coordinates")
    doc = {"id": new_id(), "tenant_id": user["tenant_id"],
           **body.model_dump(), "created_at": now_iso()}
    await db.drop_locations.insert_one(doc)
    await audit(user["tenant_id"], user["id"], "master.drop.create", doc["id"])
    doc.pop("_id", None)
    return doc


@router.get("/drop-locations")
async def list_drops(user: dict = Depends(get_current_user)):
    return await db.drop_locations.find({"tenant_id": user["tenant_id"]}, {"_id": 0}).to_list(1000)


@router.put("/drop-locations/{did}")
async def update_drop(did: str, body: DropLocationIn,
                      user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    if not (-90 <= body.latitude <= 90) or not (-180 <= body.longitude <= 180):
        raise HTTPException(400, "Invalid GPS coordinates")
    res = await db.drop_locations.update_one(
        {"id": did, "tenant_id": user["tenant_id"]},
        {"$set": body.model_dump()},
    )
    if res.matched_count == 0:
        raise HTTPException(404, "Not found")
    await audit(user["tenant_id"], user["id"], "master.drop.update", did)
    return {"success": True}


@router.delete("/drop-locations/{did}")
async def delete_drop(did: str,
                      user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN))):
    await db.drop_locations.delete_one({"id": did, "tenant_id": user["tenant_id"]})
    await audit(user["tenant_id"], user["id"], "master.drop.delete", did)
    return {"success": True}


# ============================================================
# Schedule Holidays — dates on which no service request can be
# raised.  Scope can be tenant-wide OR restricted to specific
# districts / LSGDs / health zones.  Recurring flag makes the
# entry match every subsequent year using only month-day.
# ============================================================
class ScheduleHolidayIn(BaseModel):
    name: str = Field(min_length=1, max_length=140)
    notes: Optional[str] = Field(default="", max_length=500)
    dates: List[str] = []            # ISO YYYY-MM-DD
    all_scope: bool = False          # applies tenant-wide
    district_ids: List[str] = []
    lsgd_ids: List[str] = []
    zone_ids: List[str] = []
    recurring: bool = False          # if True, match m-d every year


def _validate_holiday(body: ScheduleHolidayIn):
    if not body.dates:
        raise HTTPException(400, "Pick at least one holiday date")
    from datetime import date as _date
    for d in body.dates:
        if not isinstance(d, str):
            raise HTTPException(400, f"Invalid date: {d}")
        try:
            _date.fromisoformat(d)
        except ValueError:
            raise HTTPException(400, f"Invalid calendar date: {d} (expected YYYY-MM-DD)")
    has_target = (body.all_scope or body.district_ids or body.lsgd_ids or body.zone_ids)
    if not has_target:
        raise HTTPException(400, "Pick a target scope (all-tenant or districts/LSGDs/zones).")


@router.post("/holidays")
async def create_holiday(body: ScheduleHolidayIn,
                          user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    _validate_holiday(body)
    doc = {
        "id": new_id(),
        "tenant_id": user["tenant_id"],
        "name": body.name.strip(),
        "notes": (body.notes or "").strip(),
        "dates": sorted(set(body.dates)),
        "all_scope": bool(body.all_scope),
        "district_ids": [] if body.all_scope else list(body.district_ids),
        "lsgd_ids":     [] if body.all_scope else list(body.lsgd_ids),
        "zone_ids":     [] if body.all_scope else list(body.zone_ids),
        "recurring": bool(body.recurring),
        "created_by": user["id"],
        "created_at": now_iso(),
    }
    await db.schedule_holidays.insert_one(doc)
    await audit(user["tenant_id"], user["id"], "master.holiday.create", doc["id"])
    doc.pop("_id", None)
    return doc


@router.get("/holidays")
async def list_holidays(user: dict = Depends(get_current_user)):
    rows = await db.schedule_holidays.find(
        {"tenant_id": user["tenant_id"]}, {"_id": 0},
    ).sort("created_at", -1).to_list(2000)
    return rows


@router.put("/holidays/{hid}")
async def update_holiday(hid: str, body: ScheduleHolidayIn,
                          user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    _validate_holiday(body)
    res = await db.schedule_holidays.update_one(
        {"id": hid, "tenant_id": user["tenant_id"]},
        {"$set": {
            "name": body.name.strip(),
            "notes": (body.notes or "").strip(),
            "dates": sorted(set(body.dates)),
            "all_scope": bool(body.all_scope),
            "district_ids": [] if body.all_scope else list(body.district_ids),
            "lsgd_ids":     [] if body.all_scope else list(body.lsgd_ids),
            "zone_ids":     [] if body.all_scope else list(body.zone_ids),
            "recurring": bool(body.recurring),
            "updated_at": now_iso(),
            "updated_by": user["id"],
        }},
    )
    if res.matched_count == 0:
        raise HTTPException(404, "Not found")
    await audit(user["tenant_id"], user["id"], "master.holiday.update", hid)
    return {"success": True}


@router.delete("/holidays/{hid}")
async def delete_holiday(hid: str,
                          user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    res = await db.schedule_holidays.delete_one(
        {"id": hid, "tenant_id": user["tenant_id"]},
    )
    if res.deleted_count == 0:
        raise HTTPException(404, "Not found")
    await audit(user["tenant_id"], user["id"], "master.holiday.delete", hid)
    return {"success": True}


def _holiday_matches_customer(h: dict, customer: dict) -> bool:
    """A holiday applies to this customer when:
      - all_scope=True, OR
      - customer's district_id is in h.district_ids, OR
      - customer's lsgd_id is in h.lsgd_ids, OR
      - customer's zone_id is in h.zone_ids"""
    if h.get("all_scope"):
        return True
    if customer.get("district_id") and customer["district_id"] in (h.get("district_ids") or []):
        return True
    if customer.get("lsgd_id") and customer["lsgd_id"] in (h.get("lsgd_ids") or []):
        return True
    if customer.get("zone_id") and customer["zone_id"] in (h.get("zone_ids") or []):
        return True
    return False


def _iso_matches_holiday_dates(iso_date: str, holiday_dates: List[str],
                                 recurring: bool) -> bool:
    if iso_date in holiday_dates:
        return True
    if recurring and len(iso_date) == 10:
        md = iso_date[5:]  # 'MM-DD'
        for hd in holiday_dates:
            if len(hd) == 10 and hd[5:] == md:
                return True
    return False


async def get_holiday_dates_for_customer(tid: str, customer: dict,
                                            from_iso: Optional[str] = None,
                                            to_iso: Optional[str] = None) -> set:
    """Return the set of ISO dates in [from_iso, to_iso] that are holidays
    for this customer (based on their district/lsgd/zone). If bounds are
    omitted, returns all discrete dates from every matching holiday
    (recurring entries are NOT expanded here — use `is_customer_holiday`
    for that)."""
    holidays = await db.schedule_holidays.find(
        {"tenant_id": tid}, {"_id": 0},
    ).to_list(2000)
    out: set = set()
    from datetime import date, timedelta
    if from_iso and to_iso:
        try:
            start = date.fromisoformat(from_iso)
            end = date.fromisoformat(to_iso)
            cur = start
            while cur <= end:
                iso = cur.isoformat()
                for h in holidays:
                    if not _holiday_matches_customer(h, customer):
                        continue
                    if _iso_matches_holiday_dates(iso, h.get("dates") or [],
                                                    h.get("recurring", False)):
                        out.add(iso)
                        break
                cur += timedelta(days=1)
        except ValueError:
            pass
    else:
        for h in holidays:
            if not _holiday_matches_customer(h, customer):
                continue
            for d in h.get("dates") or []:
                out.add(d)
    return out


async def is_customer_holiday(tid: str, customer_id: str, iso_date: str) -> bool:
    cust = await db.customers.find_one(
        {"id": customer_id, "tenant_id": tid},
        {"_id": 0, "district_id": 1, "lsgd_id": 1, "zone_id": 1},
    )
    if not cust:
        return False
    holidays = await db.schedule_holidays.find(
        {"tenant_id": tid}, {"_id": 0, "dates": 1, "recurring": 1,
                              "all_scope": 1, "district_ids": 1,
                              "lsgd_ids": 1, "zone_ids": 1},
    ).to_list(2000)
    for h in holidays:
        if not _holiday_matches_customer(h, cust):
            continue
        if _iso_matches_holiday_dates(iso_date, h.get("dates") or [],
                                        h.get("recurring", False)):
            return True
    return False


# ============================================================
# Special Health Zones — named groups of health zones that can
# be reused inside Special Collection Dates and shown as chips
# on Customer Detail / SR create surfaces.
# ============================================================
class SpecialHealthZoneIn(BaseModel):
    name: str = Field(min_length=1, max_length=140)
    notes: Optional[str] = Field(default="", max_length=1000)
    zone_ids: List[str] = []


@router.post("/special-health-zones")
async def create_special_health_zone(body: SpecialHealthZoneIn,
                                       user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    if not body.zone_ids:
        raise HTTPException(400, "Pick at least one health zone")
    doc = {
        "id": new_id(),
        "tenant_id": user["tenant_id"],
        "name": body.name.strip(),
        "notes": (body.notes or "").strip(),
        "zone_ids": list(body.zone_ids),
        "created_by": user["id"],
        "created_at": now_iso(),
    }
    await db.special_health_zones.insert_one(doc)
    await audit(user["tenant_id"], user["id"], "master.special_zone.create", doc["id"])
    doc.pop("_id", None)
    return doc


@router.get("/special-health-zones")
async def list_special_health_zones(user: dict = Depends(get_current_user)):
    rows = await db.special_health_zones.find(
        {"tenant_id": user["tenant_id"]}, {"_id": 0},
    ).sort("created_at", -1).to_list(2000)
    return rows


@router.put("/special-health-zones/{szid}")
async def update_special_health_zone(szid: str, body: SpecialHealthZoneIn,
                                       user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    if not body.zone_ids:
        raise HTTPException(400, "Pick at least one health zone")
    res = await db.special_health_zones.update_one(
        {"id": szid, "tenant_id": user["tenant_id"]},
        {"$set": {"name": body.name.strip(), "notes": (body.notes or "").strip(),
                    "zone_ids": list(body.zone_ids),
                    "updated_at": now_iso(), "updated_by": user["id"]}},
    )
    if res.matched_count == 0:
        raise HTTPException(404, "Not found")
    await audit(user["tenant_id"], user["id"], "master.special_zone.update", szid)
    return {"success": True}


@router.delete("/special-health-zones/{szid}")
async def delete_special_health_zone(szid: str,
                                       user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    # Guard: reject if this special zone is referenced by any special date.
    ref = await db.special_collection_dates.count_documents(
        {"tenant_id": user["tenant_id"], "special_zone_ids": szid},
    )
    if ref > 0:
        raise HTTPException(409, f"Special zone is used by {ref} collection date(s). Remove those first.")
    res = await db.special_health_zones.delete_one(
        {"id": szid, "tenant_id": user["tenant_id"]},
    )
    if res.deleted_count == 0:
        raise HTTPException(404, "Not found")
    await audit(user["tenant_id"], user["id"], "master.special_zone.delete", szid)
    return {"success": True}


async def _resolve_special_zone_ids(tid: str, special_zone_ids: List[str]) -> set:
    """Given a list of special-health-zone ids, return the flat set of the
    concrete `zone_ids` they cover."""
    if not special_zone_ids:
        return set()
    docs = await db.special_health_zones.find(
        {"tenant_id": tid, "id": {"$in": special_zone_ids}},
        {"_id": 0, "zone_ids": 1},
    ).to_list(500)
    out: set = set()
    for d in docs:
        for z in d.get("zone_ids", []):
            out.add(z)
    return out


async def get_customer_special_zones(tid: str, customer_id: str) -> List[dict]:
    """Return the special-health-zones this customer belongs to (their
    `zone_id` is in the group's `zone_ids`)."""
    cust = await db.customers.find_one(
        {"id": customer_id, "tenant_id": tid},
        {"_id": 0, "zone_id": 1},
    )
    if not cust or not cust.get("zone_id"):
        return []
    rows = await db.special_health_zones.find(
        {"tenant_id": tid, "zone_ids": cust["zone_id"]},
        {"_id": 0, "id": 1, "name": 1, "notes": 1},
    ).to_list(200)
    return rows


# ============================================================
# Special Collection Dates — ad-hoc / seasonal service drives
# scoped by district, LSGD, health-zone or "all" wildcards.
# Surfaces in customer dashboard + staff SR scheduling flow.
# ============================================================
class SpecialCollectionDateIn(BaseModel):
    title: str = Field(min_length=1, max_length=140)
    notes: Optional[str] = Field(default="", max_length=1000)
    # Targeting — any-of match. Empty list + corresponding `all_*` flag =
    # apply to every entity of that level in the tenant.
    district_ids: List[str] = []
    lsgd_ids: List[str] = []
    zone_ids: List[str] = []
    # New: named Special Health Zone groupings. Server-side they are
    # expanded into their child `zone_ids` at match time so customers
    # sitting in any of the group's zones will match.
    special_zone_ids: List[str] = []
    all_districts: bool = False
    all_lsgds: bool = False
    all_zones: bool = False
    # Discrete dates (ISO YYYY-MM-DD) and/or one contiguous range that is
    # expanded server-side into the same `dates` list on save.
    dates: List[str] = []
    range_start: Optional[str] = None
    range_end: Optional[str] = None
    is_active: bool = True


def _expand_special_dates(body: SpecialCollectionDateIn) -> List[str]:
    from datetime import date, timedelta
    out: set = set()
    for d in body.dates or []:
        d = (d or "").strip()
        if len(d) == 10:
            out.add(d)
    if body.range_start and body.range_end:
        try:
            s = date.fromisoformat(body.range_start)
            e = date.fromisoformat(body.range_end)
            if e < s:
                s, e = e, s
            span = (e - s).days
            if span > 366:
                raise HTTPException(400, "Date range must be <= 366 days")
            cur = s
            while cur <= e:
                out.add(cur.isoformat())
                cur += timedelta(days=1)
        except ValueError:
            raise HTTPException(400, "range_start/range_end must be YYYY-MM-DD")
    return sorted(out)


def _validate_special_targets(body: SpecialCollectionDateIn):
    has_target = (body.all_districts or body.all_lsgds or body.all_zones
                  or body.district_ids or body.lsgd_ids or body.zone_ids
                  or body.special_zone_ids)
    if not has_target:
        raise HTTPException(400, "Pick at least one district / LSGD / zone / special-zone (or tick 'select all').")


@router.post("/special-collection-dates")
async def create_special_date(body: SpecialCollectionDateIn,
                                user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    _validate_special_targets(body)
    dates = _expand_special_dates(body)
    if not dates:
        raise HTTPException(400, "Pick at least one collection date (single or range).")
    doc = {
        "id": new_id(),
        "tenant_id": user["tenant_id"],
        "title": body.title.strip(),
        "notes": (body.notes or "").strip(),
        "district_ids":  [] if body.all_districts else list(body.district_ids),
        "lsgd_ids":      [] if body.all_lsgds     else list(body.lsgd_ids),
        "zone_ids":      [] if body.all_zones     else list(body.zone_ids),
        "special_zone_ids": [] if body.all_zones  else list(body.special_zone_ids),
        "all_districts": bool(body.all_districts),
        "all_lsgds":     bool(body.all_lsgds),
        "all_zones":     bool(body.all_zones),
        "dates": dates,
        "is_active": bool(body.is_active),
        "created_by": user["id"],
        "created_at": now_iso(),
    }
    await db.special_collection_dates.insert_one(doc)
    await audit(user["tenant_id"], user["id"], "master.special_date.create", doc["id"])
    doc.pop("_id", None)
    return doc


@router.get("/special-collection-dates")
async def list_special_dates(upcoming_only: bool = False,
                              user: dict = Depends(get_current_user)):
    q = {"tenant_id": user["tenant_id"]}
    rows = await db.special_collection_dates.find(q, {"_id": 0})\
        .sort("created_at", -1).to_list(2000)
    if upcoming_only:
        from datetime import date
        today = date.today().isoformat()
        for r in rows:
            r["dates"] = [d for d in r.get("dates", []) if d >= today]
        rows = [r for r in rows if r["dates"] and r.get("is_active", True)]
    return rows


@router.put("/special-collection-dates/{sid}")
async def update_special_date(sid: str, body: SpecialCollectionDateIn,
                                user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    _validate_special_targets(body)
    dates = _expand_special_dates(body)
    if not dates:
        raise HTTPException(400, "Pick at least one collection date (single or range).")
    res = await db.special_collection_dates.update_one(
        {"id": sid, "tenant_id": user["tenant_id"]},
        {"$set": {
            "title": body.title.strip(),
            "notes": (body.notes or "").strip(),
            "district_ids":  [] if body.all_districts else list(body.district_ids),
            "lsgd_ids":      [] if body.all_lsgds     else list(body.lsgd_ids),
            "zone_ids":      [] if body.all_zones     else list(body.zone_ids),
            "special_zone_ids": [] if body.all_zones  else list(body.special_zone_ids),
            "all_districts": bool(body.all_districts),
            "all_lsgds":     bool(body.all_lsgds),
            "all_zones":     bool(body.all_zones),
            "dates": dates,
            "is_active": bool(body.is_active),
            "updated_at": now_iso(),
            "updated_by": user["id"],
        }},
    )
    if res.matched_count == 0:
        raise HTTPException(404, "Not found")
    await audit(user["tenant_id"], user["id"], "master.special_date.update", sid)
    return {"success": True}


@router.delete("/special-collection-dates/{sid}")
async def delete_special_date(sid: str,
                                user: dict = Depends(require_roles(ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MANAGER))):
    res = await db.special_collection_dates.delete_one(
        {"id": sid, "tenant_id": user["tenant_id"]},
    )
    if res.deleted_count == 0:
        raise HTTPException(404, "Not found")
    await audit(user["tenant_id"], user["id"], "master.special_date.delete", sid)
    return {"success": True}


# ---------- Shared helper: find rules that match a customer's location ----------
def _matches_customer(rule: dict, customer: dict,
                       special_zone_map: Optional[dict] = None) -> bool:
    """Return True when this special-collection rule applies to the given
    customer.  A rule matches when EVERY targeting axis it has configured
    is satisfied — targeting axes with no selection are ignored, and
    axes with `all_*` flag match automatically.  The Zones axis is the
    UNION of the raw `zone_ids` and every child zone contained in any of
    the rule's `special_zone_ids` (expanded via `special_zone_map`)."""
    ok_d = rule.get("all_districts") or (
        not rule.get("district_ids")
        or customer.get("district_id") in rule.get("district_ids", []))
    ok_l = rule.get("all_lsgds") or (
        not rule.get("lsgd_ids")
        or customer.get("lsgd_id") in rule.get("lsgd_ids", []))
    # Build the effective zone set = raw zones ∪ expanded special zones
    raw_zones = list(rule.get("zone_ids") or [])
    for szid in rule.get("special_zone_ids") or []:
        raw_zones.extend((special_zone_map or {}).get(szid, []))
    ok_z = rule.get("all_zones") or (
        not raw_zones or customer.get("zone_id") in raw_zones)
    return bool(ok_d and ok_l and ok_z)


async def _load_special_zone_map(tid: str) -> dict:
    """Return `{special_zone_id: [zone_id, ...]}` for the tenant.  Used to
    resolve `special_zone_ids` at match-time."""
    docs = await db.special_health_zones.find(
        {"tenant_id": tid}, {"_id": 0, "id": 1, "zone_ids": 1},
    ).to_list(2000)
    return {d["id"]: list(d.get("zone_ids") or []) for d in docs}


async def get_customer_special_dates(tid: str, customer_id: str,
                                      upcoming_only: bool = True) -> List[dict]:
    cust = await db.customers.find_one(
        {"id": customer_id, "tenant_id": tid},
        {"_id": 0, "id": 1, "district_id": 1, "lsgd_id": 1, "zone_id": 1},
    )
    if not cust:
        return []
    rules = await db.special_collection_dates.find(
        {"tenant_id": tid, "is_active": {"$ne": False}}, {"_id": 0},
    ).to_list(2000)
    sz_map = await _load_special_zone_map(tid)
    # Build a lookup for special-zone metadata (name) so we can annotate
    # each returned rule with the group name(s) that caused the match.
    sz_meta = await db.special_health_zones.find(
        {"tenant_id": tid}, {"_id": 0, "id": 1, "name": 1},
    ).to_list(2000)
    sz_name_map = {d["id"]: d.get("name", "") for d in sz_meta}
    from datetime import date
    today = date.today().isoformat()
    out = []
    for r in rules:
        if not _matches_customer(r, cust, sz_map):
            continue
        dates = r.get("dates", [])
        if upcoming_only:
            dates = [d for d in dates if d >= today]
        if not dates:
            continue
        # Which special zones actually matched this customer?
        matched_sz = []
        cust_zone = cust.get("zone_id")
        for szid in r.get("special_zone_ids") or []:
            if cust_zone and cust_zone in (sz_map.get(szid) or []):
                matched_sz.append({"id": szid, "name": sz_name_map.get(szid, "")})
        out.append({
            "id": r["id"], "title": r["title"], "notes": r.get("notes", ""),
            "dates": dates,
            "special_zones": matched_sz,
        })
    out.sort(key=lambda r: r["dates"][0] if r["dates"] else "9999")
    return out
