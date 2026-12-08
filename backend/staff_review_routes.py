"""Customer star reviews for collection staff (after a completed collection)."""
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from core import db, new_id, now_iso, get_current_customer, get_current_staff, get_current_user, require_roles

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
    if body.stars <= 2:
        await _alert_low_rating(doc)
    return doc


OFFICE_ROLES = ["superadmin", "admin", "manager", "service_coordinator", "office_staff", "office"]


async def _alert_low_rating(rv: dict) -> None:
    """1–2 star review → bell notification for every office user + email to admins/managers."""
    tid = rv["tenant_id"]
    users = await db.users.find({"tenant_id": tid, "status": {"$ne": "inactive"}, "role": {"$in": OFFICE_ROLES},
                                 "deleted_at": {"$in": [None, ""]}},
                                {"_id": 0, "id": 1, "email": 1, "role": 1}).to_list(300)
    subj = f"{rv['stars']}★ rating for {rv.get('staff_name') or 'collection staff'} — please follow up today"
    text = (f"{rv.get('customer_name') or 'A customer'} rated {rv.get('request_no') or 'a collection'} "
            f"{rv['stars']} star{'s' if rv['stars'] > 1 else ''}" + (f": “{rv['comment']}”" if rv.get("comment") else "."))
    if users:
        await db.notifications.insert_many([{
            "id": new_id(), "tenant_id": tid, "recipient_type": "user", "recipient_id": u["id"],
            "kind": "low_staff_rating", "subject": subj, "body": text, "service_request_id": rv["service_request_id"],
            "customer_id": rv["customer_id"], "review_id": rv["id"], "created_at": now_iso(), "read_at": None}
            for u in users])
    to = [u["email"] for u in users if u.get("email") and u["role"] in ("superadmin", "admin", "manager")]
    if to:
        try:
            from email_service import send_email
            await send_email(to=to[:20], subject=f"Rescigo · {subj}", template_kind="low_staff_rating", tenant_id=tid,
                             html=f"<p><b>{subj}</b></p><p>{text}</p><p>Open Staff performance → Low ratings to follow up.</p>")
        except Exception:  # noqa: BLE001
            pass


@router.post("/me/staff-reviews/{rid}/skip")
async def skip_review(rid: str, cust: dict = Depends(get_current_customer)):
    r = await db.service_requests.update_one({"tenant_id": cust["tenant_id"], "id": rid, "customer_id": cust["id"],
                                              "status": "COMPLETED"},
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


def _month_range(month: Optional[str]):
    now = datetime.now(timezone.utc)
    try:
        y, m = (int(x) for x in (month or now.strftime("%Y-%m")).split("-"))
        start = datetime(y, m, 1, tzinfo=timezone.utc)
    except Exception:  # noqa: BLE001
        raise HTTPException(400, "Month must look like 2026-12")
    end = datetime(y + (m == 12), m % 12 + 1, 1, tzinfo=timezone.utc)
    return start.strftime("%Y-%m"), start.isoformat(), end.isoformat()


@router.get("/staff-app/rating-leaderboard")
async def rating_leaderboard(month: Optional[str] = None, staff: dict = Depends(get_current_staff)):
    label, start, end = _month_range(month)
    rows = []
    async for g in db.staff_reviews.aggregate([
            {"$match": {"tenant_id": staff["tenant_id"], "created_at": {"$gte": start, "$lt": end}}},
            {"$sort": {"created_at": 1}},
            {"$group": {"_id": "$staff_id", "name": {"$last": "$staff_name"}, "avg": {"$avg": "$stars"},
                        "count": {"$sum": 1}}}]):
        rows.append({"staff_id": g["_id"], "name": g.get("name") or "Staff", "avg": round(g["avg"], 2),
                     "count": g["count"]})
    rows.sort(key=lambda r: (-r["avg"], -r["count"], r["name"]))
    for i, r in enumerate(rows):
        r["rank"] = i + 1
        r["is_me"] = r["staff_id"] == staff["id"]
    me = next((r for r in rows if r["is_me"]), None)
    return {"month": label, "top": [{k: v for k, v in r.items() if k != "staff_id"} for r in rows[:10]],
            "me": {k: v for k, v in me.items() if k != "staff_id"} if me else None, "total_staff": len(rows)}


class FollowUpIn(BaseModel):
    note: Optional[str] = Field(default=None, max_length=500)


@router.get("/staff-reviews/low-alerts")
async def low_alerts(include_done: bool = False, user: dict = Depends(require_roles(*OFFICE_ROLES, "hr"))):
    q = {"tenant_id": user["tenant_id"], "stars": {"$lte": 2},
         **({} if include_done else {"followed_up_at": {"$in": [None, ""]}})}
    rows = await db.staff_reviews.find(q, {"_id": 0}).sort("created_at", -1).to_list(200)
    return {"alerts": rows}


@router.post("/staff-reviews/{rid}/follow-up")
async def follow_up(rid: str, body: FollowUpIn, user: dict = Depends(require_roles(*OFFICE_ROLES, "hr"))):
    r = await db.staff_reviews.update_one(
        {"tenant_id": user["tenant_id"], "id": rid, "stars": {"$lte": 2}},
        {"$set": {"followed_up_at": now_iso(), "followed_up_by": user.get("name") or user.get("email"),
                  "follow_up_note": (body.note or "").strip() or None}})
    if not r.matched_count:
        raise HTTPException(404, "Low rating not found")
    await db.notifications.update_many({"tenant_id": user["tenant_id"], "review_id": rid, "read_at": None},
                                       {"$set": {"read_at": now_iso()}})
    return {"ok": True}


@router.get("/staff-reviews/summary")
async def reviews_summary(user: dict = Depends(get_current_user)):
    return {"staff": await _summary(user["tenant_id"])}


@router.get("/staff-reviews")
async def list_reviews(staff_id: Optional[str] = None, limit: int = 100, user: dict = Depends(get_current_user)):
    q = {"tenant_id": user["tenant_id"], **({"staff_id": staff_id} if staff_id else {})}
    rows = await db.staff_reviews.find(q, {"_id": 0}).sort("created_at", -1).to_list(max(1, min(limit, 500)))
    return {"reviews": rows, "summary": (await _summary(user["tenant_id"], staff_id)) if staff_id else None}
