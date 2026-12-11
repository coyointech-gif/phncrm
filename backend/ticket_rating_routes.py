"""Customers rate how a closed support ticket was handled (switchable by admins)."""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from core import db, get_current_user, new_id, now_iso
from customer_app_routes import get_current_customer

router = APIRouter(tags=["ticket-ratings"])
from staff_review_routes import OFFICE_ROLES  # noqa: E402
DONE = ("closed", "resolved")


class RatingIn(BaseModel):
    stars: int = Field(ge=1, le=5)
    comment: Optional[str] = Field(default=None, max_length=500)


class ToggleIn(BaseModel):
    enabled: bool


async def rating_enabled(tid: str) -> bool:
    doc = await db.customer_app_cms.find_one({"tenant_id": tid}, {"_id": 0, "ticket_rating_enabled": 1}) or {}
    return doc.get("ticket_rating_enabled", True)


async def _alert(t: dict, stars: int, comment: Optional[str]) -> None:
    tid = t["tenant_id"]
    users = await db.users.find({"tenant_id": tid, "status": {"$ne": "inactive"}, "role": {"$in": OFFICE_ROLES},
                                 "deleted_at": {"$in": [None, ""]}}, {"_id": 0, "id": 1}).to_list(300)
    if not users:
        return
    subj = f"{stars}★ support rating on {t.get('ticket_no')} — please follow up"
    body = f"{t.get('customer_name') or 'A customer'} rated the handling of {t.get('ticket_no')} {stars} star{'s' if stars > 1 else ''}" \
           + (f": “{comment}”" if comment else ".")
    await db.notifications.insert_many([{
        "id": new_id(), "tenant_id": tid, "recipient_type": "user", "recipient_id": u["id"], "kind": "low_ticket_rating",
        "subject": subj, "body": body, "ticket_id": t["id"], "customer_id": t.get("customer_id"),
        "created_at": now_iso(), "read_at": None} for u in users])


@router.post("/me/tickets/{tid}/rating")
async def rate_ticket(tid: str, body: RatingIn, cust: dict = Depends(get_current_customer)):
    if not await rating_enabled(cust["tenant_id"]):
        raise HTTPException(403, "Ticket rating is turned off")
    t = await db.tickets.find_one({"id": tid, "tenant_id": cust["tenant_id"], "customer_id": cust["id"]}, {"_id": 0})
    if not t:
        raise HTTPException(404, "Ticket not found")
    if t.get("status") not in DONE:
        raise HTTPException(400, "You can rate a ticket once it is closed")
    comment = (body.comment or "").strip() or None
    rating = {"stars": body.stars, "comment": comment, "rated_at": now_iso()}
    r = await db.tickets.update_one({"id": tid, "tenant_id": cust["tenant_id"], "customer_rating": {"$exists": False}},
                                    {"$set": {"customer_rating": rating}})
    if not r.modified_count:
        raise HTTPException(409, "You've already rated this ticket")
    if body.stars <= 2:
        await _alert(t, body.stars, comment)
    return {"customer_rating": rating}


def _office(user: dict):
    if (user.get("role") or "").lower() not in OFFICE_ROLES:
        raise HTTPException(403, "Office staff only")


@router.get("/crm/ticket-ratings/summary")
async def rating_summary(user: dict = Depends(get_current_user)):
    _office(user)
    tid = user["tenant_id"]
    q = {"tenant_id": tid, "customer_rating.stars": {"$gte": 1}}
    rows = await db.tickets.find(q, {"_id": 0, "id": 1, "ticket_no": 1, "customer_name": 1, "customer_rating": 1,
                                      "assigned_to_names": 1, "issue": 1}).sort("customer_rating.rated_at", -1).to_list(2000)
    dist = {str(i): 0 for i in range(1, 6)}
    per: dict = {}
    for r in rows:
        s = r["customer_rating"]["stars"]
        dist[str(s)] += 1
        for name in (r.get("assigned_to_names") or ["Unassigned"]):
            p = per.setdefault(name, {"name": name, "count": 0, "total": 0, "low": 0})
            p["count"] += 1; p["total"] += s; p["low"] += 1 if s <= 2 else 0
    team = sorted(({"name": p["name"], "count": p["count"], "avg": round(p["total"] / p["count"], 2), "low": p["low"]}
                   for p in per.values()), key=lambda x: (x["avg"], -x["count"]))
    n = len(rows)
    return {
        "enabled": await rating_enabled(tid),
        "count": n, "avg": round(sum(r["customer_rating"]["stars"] for r in rows) / n, 2) if n else None,
        "distribution": dist, "by_staff": team,
        "low_count": sum(1 for r in rows if r["customer_rating"]["stars"] <= 2),
        "recent_low": [{"id": r["id"], "ticket_no": r.get("ticket_no"), "customer_name": r.get("customer_name"),
                        "issue": (r.get("issue") or "")[:120], **r["customer_rating"]}
                       for r in rows if r["customer_rating"]["stars"] <= 2][:10],
    }


@router.put("/crm/ticket-ratings/settings")
async def set_rating_enabled(body: ToggleIn, user: dict = Depends(get_current_user)):
    if (user.get("role") or "").lower() not in ("superadmin", "admin"):
        raise HTTPException(403, "Only admins can change this")
    await db.customer_app_cms.update_one({"tenant_id": user["tenant_id"]},
                                         {"$set": {"ticket_rating_enabled": body.enabled}}, upsert=True)
    return {"enabled": body.enabled}
