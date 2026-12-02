"""Phase 4 — Delivery module.

Adds a delivery layer on top of commerce orders:
  • Partner manages a roster of delivery staff
  • Confirmed orders auto-create a `delivery_task`
  • Partner assigns a staff member to the task — a 6-digit OTP is minted
  • Customer sees the OTP on the order detail page
  • Delivery rep collects the OTP at the door; partner marks delivered with it

The OTP is the bridge that proves the goods reached the right human even
when the courier is a third-party.

Collections:
  • partner_delivery_staff  — courier roster per partner
  • delivery_tasks          — 1-to-1 with confirmable partner orders
"""
import logging
import secrets
from typing import Optional, List

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from core import db, new_id, now_iso, audit, get_current_customer
from service_partners_routes import get_current_partner

logger = logging.getLogger("delivery")

partner_router = APIRouter(prefix="/service-partners/me",
                            tags=["delivery-partner"])
customer_router = APIRouter(prefix="/me", tags=["delivery-customer"])

STAFF_TYPES = {"pharmacy_runner", "rental_logistics", "transport"}
TASK_STATUSES = ["pending", "assigned", "picked_up", "out_for_delivery",
                 "delivered", "failed"]


# ============================================================
# Models
# ============================================================
class StaffIn(BaseModel):
    name: str = Field(..., min_length=2, max_length=120)
    phone: str = Field(..., min_length=8, max_length=20)
    staff_type: str = "pharmacy_runner"
    vehicle: Optional[str] = None         # "TN-01-AB-1234"
    is_active: bool = True


class StaffUpdate(BaseModel):
    name: Optional[str] = None
    phone: Optional[str] = None
    staff_type: Optional[str] = None
    vehicle: Optional[str] = None
    is_active: Optional[bool] = None


class AssignIn(BaseModel):
    staff_id: str
    note: Optional[str] = None


class GpsIn(BaseModel):
    lat: float
    lng: float
    note: Optional[str] = None


class CompleteIn(BaseModel):
    otp: str
    lat: Optional[float] = None
    lng: Optional[float] = None


class FailIn(BaseModel):
    reason: str
    note: Optional[str] = None


# ============================================================
# Helpers
# ============================================================
def _gen_delivery_otp() -> str:
    """6-digit OTP — easy for a customer to read aloud at the door."""
    return "".join(secrets.choice("0123456789") for _ in range(6))


async def _ensure_task_for_order(order: dict) -> dict:
    """Idempotent: returns the existing delivery_task for this order, or
    creates a `pending` one. Called when an order is confirmed."""
    existing = await db.delivery_tasks.find_one(
        {"order_id": order["id"]}, {"_id": 0},
    )
    if existing:
        return existing
    task = {
        "id": new_id(),
        "tenant_id": order["tenant_id"],
        "partner_id": order["partner_id"],
        "order_id": order["id"],
        "order_no": order["order_no"],
        "customer_id": order["customer_id"],
        "customer_name": order.get("customer_name"),
        "customer_phone": order.get("delivery_phone") or order.get("customer_phone"),
        "delivery_address": order.get("delivery_address"),
        "amount_to_collect": (order["total"]
                                  if order.get("payment_method") == "cod"
                                  and order.get("payment_status") != "paid"
                                  else 0),
        "items_summary": [
            {"name": it["name"], "qty": it["qty"], "type": it["type"]}
            for it in (order.get("items") or [])
        ],
        "has_rental": order.get("has_rental", False),
        "staff_id": None,
        "staff_name": None,
        "staff_phone": None,
        "status": "pending",
        "otp": _gen_delivery_otp(),
        "events": [{"status": "pending", "at": now_iso(),
                     "by_kind": "system", "note": "Delivery task created"}],
        "gps_pings": [],
        "created_at": now_iso(),
        "updated_at": now_iso(),
    }
    await db.delivery_tasks.insert_one(task)
    task.pop("_id", None)
    return task


# ============================================================
# Partner — delivery staff CRUD
# ============================================================
@partner_router.get("/delivery/staff")
async def list_staff(ctx: dict = Depends(get_current_partner)):
    rows = await db.partner_delivery_staff.find(
        {"partner_id": ctx["partner"]["id"]}, {"_id": 0},
    ).sort("created_at", -1).to_list(200)
    return {"staff": rows}


@partner_router.post("/delivery/staff")
async def create_staff(body: StaffIn,
                          ctx: dict = Depends(get_current_partner)):
    if body.staff_type not in STAFF_TYPES:
        raise HTTPException(400, f"staff_type must be one of {sorted(STAFF_TYPES)}")
    doc = {
        "id": new_id(),
        "tenant_id": ctx["partner"]["tenant_id"],
        "partner_id": ctx["partner"]["id"],
        **body.model_dump(),
        "created_at": now_iso(),
        "updated_at": now_iso(),
    }
    await db.partner_delivery_staff.insert_one(doc)
    doc.pop("_id", None)
    await audit(ctx["partner"]["tenant_id"], ctx["user"]["id"],
                "delivery_staff.create", doc["id"],
                meta={"name": body.name})
    return doc


@partner_router.put("/delivery/staff/{sid}")
async def update_staff(sid: str, body: StaffUpdate,
                          ctx: dict = Depends(get_current_partner)):
    existing = await db.partner_delivery_staff.find_one(
        {"id": sid, "partner_id": ctx["partner"]["id"]}, {"_id": 0},
    )
    if not existing:
        raise HTTPException(404, "Staff not found")
    patch = {k: v for k, v in body.model_dump(exclude_unset=True).items()
              if v is not None}
    if "staff_type" in patch and patch["staff_type"] not in STAFF_TYPES:
        raise HTTPException(400, "Invalid staff_type")
    patch["updated_at"] = now_iso()
    await db.partner_delivery_staff.update_one({"id": sid}, {"$set": patch})
    return await db.partner_delivery_staff.find_one({"id": sid}, {"_id": 0})


@partner_router.delete("/delivery/staff/{sid}")
async def delete_staff(sid: str, ctx: dict = Depends(get_current_partner)):
    res = await db.partner_delivery_staff.delete_one(
        {"id": sid, "partner_id": ctx["partner"]["id"]},
    )
    if not res.deleted_count:
        raise HTTPException(404, "Staff not found")
    return {"ok": True}


# ============================================================
# Partner — delivery tasks
# ============================================================
@partner_router.get("/delivery/tasks")
async def list_tasks(status: Optional[str] = None,
                       ctx: dict = Depends(get_current_partner)):
    q = {"partner_id": ctx["partner"]["id"]}
    if status:
        q["status"] = status
    rows = await db.delivery_tasks.find(q, {"_id": 0}).sort(
        "created_at", -1).to_list(500)
    need = list({r["customer_id"] for r in rows if r.get("customer_id") and r.get("delivery_lat") is None})
    if need:
        gps = {c["id"]: c async for c in db.customers.find(
            {"tenant_id": ctx["partner"]["tenant_id"], "id": {"$in": need}},
            {"_id": 0, "id": 1, "latitude": 1, "longitude": 1})}
        for r in rows:
            c = gps.get(r.get("customer_id")) if r.get("delivery_lat") is None else None
            if c and c.get("latitude") is not None:
                r["delivery_lat"], r["delivery_lng"] = c["latitude"], c.get("longitude")
    counts = {s: 0 for s in TASK_STATUSES}
    for r in rows:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    return {"tasks": rows, "counts": counts}


@partner_router.get("/delivery/tasks/{tid}")
async def task_detail(tid: str,
                         ctx: dict = Depends(get_current_partner)):
    t = await db.delivery_tasks.find_one(
        {"id": tid, "partner_id": ctx["partner"]["id"]}, {"_id": 0},
    )
    if not t:
        raise HTTPException(404, "Task not found")
    return t


@partner_router.post("/delivery/tasks/{tid}/assign")
async def assign_task(tid: str, body: AssignIn,
                         ctx: dict = Depends(get_current_partner)):
    t = await db.delivery_tasks.find_one(
        {"id": tid, "partner_id": ctx["partner"]["id"]}, {"_id": 0},
    )
    if not t:
        raise HTTPException(404, "Task not found")
    if t["status"] in ("delivered", "failed"):
        raise HTTPException(409, "Task already closed")
    staff = await db.partner_delivery_staff.find_one(
        {"id": body.staff_id, "partner_id": ctx["partner"]["id"],
          "is_active": True},
        {"_id": 0},
    )
    if not staff:
        raise HTTPException(404, "Active staff not found")
    now = now_iso()
    await db.delivery_tasks.update_one(
        {"id": tid},
        {"$set": {
            "staff_id": staff["id"], "staff_name": staff["name"],
            "staff_phone": staff["phone"],
            "status": "assigned" if t["status"] == "pending" else t["status"],
            "assigned_at": now, "updated_at": now,
        },
          "$push": {"events": {
              "status": "assigned", "at": now,
              "by": ctx["user"]["id"], "by_kind": "partner",
              "note": body.note or f"Assigned to {staff['name']}",
          }}},
    )
    await audit(ctx["partner"]["tenant_id"], ctx["user"]["id"],
                "delivery_task.assign", tid,
                meta={"staff_id": staff["id"]})
    return await db.delivery_tasks.find_one({"id": tid}, {"_id": 0})


@partner_router.post("/delivery/tasks/{tid}/out-for-delivery")
async def task_out_for_delivery(tid: str, body: GpsIn,
                                     ctx: dict = Depends(get_current_partner)):
    t = await db.delivery_tasks.find_one(
        {"id": tid, "partner_id": ctx["partner"]["id"]}, {"_id": 0},
    )
    if not t:
        raise HTTPException(404, "Task not found")
    if not t.get("staff_id"):
        raise HTTPException(400, "Assign a delivery person before dispatch")
    now = now_iso()
    ping = {"lat": body.lat, "lng": body.lng,
             "at": now, "note": body.note}
    await db.delivery_tasks.update_one(
        {"id": tid},
        {"$set": {"status": "out_for_delivery",
                    "dispatched_at": now, "updated_at": now,
                    "current_lat": body.lat, "current_lng": body.lng},
          "$push": {"events": {"status": "out_for_delivery", "at": now,
                                 "by": ctx["user"]["id"],
                                 "by_kind": "partner",
                                 "note": body.note or "Dispatched"},
                     "gps_pings": ping}},
    )
    # Also nudge the partner order forward
    await db.partner_orders.update_one(
        {"id": t["order_id"]},
        {"$set": {"status": "in_progress", "updated_at": now},
          "$push": {"events": {"status": "in_progress", "at": now,
                                 "by": ctx["user"]["id"],
                                 "by_kind": "partner",
                                 "note": "Out for delivery"}}},
    )
    return await db.delivery_tasks.find_one({"id": tid}, {"_id": 0})


@partner_router.post("/delivery/tasks/{tid}/gps")
async def task_gps_ping(tid: str, body: GpsIn,
                            ctx: dict = Depends(get_current_partner)):
    """Append a GPS ping. Cheap, idempotent, non-status-changing."""
    t = await db.delivery_tasks.find_one(
        {"id": tid, "partner_id": ctx["partner"]["id"]}, {"_id": 0, "id": 1},
    )
    if not t:
        raise HTTPException(404, "Task not found")
    now = now_iso()
    await db.delivery_tasks.update_one(
        {"id": tid},
        {"$set": {"current_lat": body.lat, "current_lng": body.lng,
                    "updated_at": now},
          "$push": {"gps_pings": {"lat": body.lat, "lng": body.lng,
                                     "at": now, "note": body.note}}},
    )
    return {"ok": True}


@partner_router.post("/delivery/tasks/{tid}/complete")
async def complete_task(tid: str, body: CompleteIn,
                            ctx: dict = Depends(get_current_partner)):
    """OTP-protected completion. Failing OTP three times locks the task to
    require a customer-support intervention."""
    t = await db.delivery_tasks.find_one(
        {"id": tid, "partner_id": ctx["partner"]["id"]}, {"_id": 0},
    )
    if not t:
        raise HTTPException(404, "Task not found")
    if t["status"] in ("delivered", "failed"):
        raise HTTPException(409, "Task already closed")
    if t.get("otp_attempts", 0) >= 3:
        raise HTTPException(429, "Too many wrong OTPs — contact support")
    if body.otp.strip() != t["otp"]:
        await db.delivery_tasks.update_one(
            {"id": tid}, {"$inc": {"otp_attempts": 1}},
        )
        raise HTTPException(401, "Incorrect OTP")
    now = now_iso()
    await db.delivery_tasks.update_one(
        {"id": tid},
        {"$set": {"status": "delivered", "delivered_at": now,
                    "updated_at": now,
                    "delivery_lat": body.lat,
                    "delivery_lng": body.lng},
          "$push": {"events": {"status": "delivered", "at": now,
                                 "by": ctx["user"]["id"],
                                 "by_kind": "partner",
                                 "note": "OTP verified at door"}}},
    )
    # Roll the order to delivered + mark COD as paid if applicable
    order_patch = {"status": "delivered", "updated_at": now}
    if t.get("amount_to_collect", 0) > 0:
        order_patch["payment_status"] = "paid"
        order_patch["paid_at"] = now
    await db.partner_orders.update_one(
        {"id": t["order_id"]},
        {"$set": order_patch,
          "$push": {"events": {"status": "delivered", "at": now,
                                 "by": ctx["user"]["id"],
                                 "by_kind": "partner",
                                 "note": "Delivered · OTP verified"}}},
    )
    await audit(ctx["partner"]["tenant_id"], ctx["user"]["id"],
                "delivery_task.completed", tid)
    return await db.delivery_tasks.find_one({"id": tid}, {"_id": 0})


@partner_router.post("/delivery/tasks/{tid}/fail")
async def fail_task(tid: str, body: FailIn,
                       ctx: dict = Depends(get_current_partner)):
    """Mark task failed (e.g., customer not reachable). Order goes back to
    `confirmed` so it can be reassigned later."""
    t = await db.delivery_tasks.find_one(
        {"id": tid, "partner_id": ctx["partner"]["id"]}, {"_id": 0},
    )
    if not t:
        raise HTTPException(404, "Task not found")
    if t["status"] in ("delivered", "failed"):
        raise HTTPException(409, "Task already closed")
    now = now_iso()
    await db.delivery_tasks.update_one(
        {"id": tid},
        {"$set": {"status": "failed", "failed_at": now,
                    "failure_reason": body.reason, "updated_at": now},
          "$push": {"events": {"status": "failed", "at": now,
                                 "by": ctx["user"]["id"],
                                 "by_kind": "partner",
                                 "note": body.note or body.reason}}},
    )
    await db.partner_orders.update_one(
        {"id": t["order_id"]},
        {"$set": {"status": "confirmed", "updated_at": now},
          "$push": {"events": {"status": "confirmed", "at": now,
                                 "by": ctx["user"]["id"],
                                 "by_kind": "partner",
                                 "note": f"Delivery failed — {body.reason}. Reassign."}}},
    )
    return await db.delivery_tasks.find_one({"id": tid}, {"_id": 0})


# ============================================================
# Customer — read-only delivery info on their order
# ============================================================
@customer_router.get("/orders/{oid}/delivery")
async def customer_delivery_for_order(oid: str,
                                            cust: dict = Depends(get_current_customer)):
    o = await db.partner_orders.find_one(
        {"id": oid, "customer_id": cust["id"]}, {"_id": 0, "id": 1},
    )
    if not o:
        raise HTTPException(404, "Order not found")
    t = await db.delivery_tasks.find_one(
        {"order_id": oid}, {"_id": 0},
    )
    if not t:
        return {"task": None}
    # Strip GPS history (privacy-sensitive — partner's internal). Customer
    # sees status, assigned staff, OTP, and current coordinates only.
    safe = {k: v for k, v in t.items() if k not in ("gps_pings",)}
    return {"task": safe}
