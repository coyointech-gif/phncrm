"""Customer star reviews for collection staff (after a completed collection)."""
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from core import db, new_id, now_iso, get_current_customer, get_current_staff, get_current_user

router = APIRouter(tags=["staff-reviews"])


class ReviewIn(BaseModel):
    service_request_id: str
    stars: int = Field(ge=1, le=5)
    comment: Optional[str] = Field(default=None, max_length=500)


async def _pending(cust: dict) -> list:
    since = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
    srs = await db.service_requests.find(
        {"tenant_id": cust["tenant_id"], "customer_id": cust["id"], "status": "COMPLETED",
         "completed_at": {"$gte": since}, "review_skipped": {"$ne": True},
         "deleted_at": {"$in": [None, ""]}},
        {"_id": 0, "id": 1, "request_no": 1, "completed_at": 1, "assigned_staff_id": 1, "assigned_staff_name": 1,
         "scheduled_date": 1}).sort("completed_at", -1).to_list(20)
    if not srs:
        return []
    done = set(await db.staff_reviews.distinct("service_request_id", {
        "tenant_id": cust["tenant_id"], "service_request_id": {"$in": [s["id"] for s in srs]}}))
    return [s for s in srs if s["id"] not in done and s.get("assigned_staff_id")][:5]


@router.get("/me/staff-reviews/pending")
async def pending_reviews(cust: dict = Depends(get_current_customer)):
    return {"pending": await _pending(cust)}


@router.post("/me/staff-reviews")
async def add_review(body: ReviewIn, cust: dict = Depends(get_current_customer)):
    sr = await db.service_requests.find_one(
        {"tenant_id": cust["tenant_id"], "id": body.service_request_id, "customer_id": cust["id"]}, {"_id": 0})
    if not sr:
        raise HTTPException(404, "Request not found")
    if sr.get("status") != "COMPLETED":
        raise HTTPException(400, "You can rate only after the collection is completed")
    if not sr.get("assigned_staff_id"):
        raise HTTPException(400, "No collection staff on this request")
    if await db.staff_reviews.find_one({"tenant_id": cust["tenant_id"], "service_request_id": sr["id"]}):
        raise HTTPException(409, "You have already rated this collection")
    staff = await db.field_staff.find_one({"id": sr["assigned_staff_id"]}, {"_id": 0, "name": 1}) or {}
    doc = {"id": new_id(), "tenant_id": cust["tenant_id"], "customer_id": cust["id"],
           "customer_name": cust.get("name"), "service_request_id": sr["id"], "request_no": sr.get("request_no"),
           "task_id": sr.get("task_id"), "staff_id": sr["assigned_staff_id"],
           "staff_name": staff.get("name") or sr.get("assigned_staff_name"), "stars": body.stars,
           "comment": (body.comment or "").strip() or None, "created_at": now_iso()}
    try:
        await db.staff_reviews.insert_one(dict(doc))
    except Exception:  # noqa: BLE001 — unique (tenant_id, service_request_id)
        raise HTTPException(409, "You have already rated this collection")
    doc.pop("_id", None)
    return doc


@router.post("/me/staff-reviews/{rid}/skip")
async def skip_review(rid: str, cust: dict = Depends(get_current_customer)):
    r = await db.service_requests.update_one({"tenant_id": cust["tenant_id"], "id": rid, "customer_id": cust["id"]},
                                             {"$set": {"review_skipped": True}})
    if not r.matched_count:
        raise HTTPException(404, "Request not found")
    return {"ok": True}


async def _summary(tid: str, staff_id: Optional[str] = None) -> list:
    match = {"tenant_id": tid, **({"staff_id": staff_id} if staff_id else {})}
    out = []
    async for g in db.staff_reviews.aggregate([
            {"$match": match},
            {"$group": {"_id": "$staff_id", "name": {"$last": "$staff_name"}, "avg": {"$avg": "$stars"},
                        "count": {"$sum": 1}, **{f"s{i}": {"$sum": {"$cond": [{"$eq": ["$stars", i]}, 1, 0]}}
                                                 for i in range(1, 6)}}}]):
        out.append({"staff_id": g["_id"], "name": g.get("name"), "avg": round(g["avg"], 2), "count": g["count"],
                    "breakdown": {str(i): g[f"s{i}"] for i in range(1, 6)}})
    return sorted(out, key=lambda r: (-r["avg"], -r["count"]))


@router.get("/staff-app/my-rating")
async def my_rating(staff: dict = Depends(get_current_staff)):
    s = await _summary(staff["tenant_id"], staff["id"])
    recent = await db.staff_reviews.find(
        {"tenant_id": staff["tenant_id"], "staff_id": staff["id"]},
        {"_id": 0, "stars": 1, "comment": 1, "created_at": 1, "request_no": 1}).sort("created_at", -1).to_list(30)
    base = s[0] if s else {"avg": None, "count": 0, "breakdown": {}}
    return {"avg": base["avg"], "count": base["count"], "breakdown": base.get("breakdown", {}), "recent": recent}


@router.get("/staff-reviews/summary")
async def reviews_summary(user: dict = Depends(get_current_user)):
    return {"staff": await _summary(user["tenant_id"])}


@router.get("/staff-reviews")
async def list_reviews(staff_id: Optional[str] = None, limit: int = 100, user: dict = Depends(get_current_user)):
    q = {"tenant_id": user["tenant_id"], **({"staff_id": staff_id} if staff_id else {})}
    rows = await db.staff_reviews.find(q, {"_id": 0}).sort("created_at", -1).to_list(max(1, min(limit, 500)))
    return {"reviews": rows, "summary": (await _summary(user["tenant_id"], staff_id)) if staff_id else None}
