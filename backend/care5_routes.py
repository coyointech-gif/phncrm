"""Partner daily takings (counter vs app, by method, commission & settlement) and lab one-tap booking from a prescription."""
import re
from datetime import datetime, timedelta, timezone
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from core import db, new_id, now_iso
from customer_alerts import EVENTS, notify_customer
from service_partners_routes import get_current_partner
from care_routes import money_split

router = APIRouter(tags=["care"])
IST = timezone(timedelta(hours=5, minutes=30))
KINDS = ("doctor", "lab", "pharmacy")
EVENTS.update({
    "lab_booked": ("booking", "Lab test booked", "{who} booked your tests ({ref}).", True, "Pay & confirm", "Pay in the app to confirm your slot."),
})


def _day_range(day: str, days: int):
    start = datetime.fromisoformat(day).replace(tzinfo=IST)
    return start.astimezone(timezone.utc).isoformat(), (start + timedelta(days=days)).astimezone(timezone.utc).isoformat()


def _app_method(m: Optional[str]) -> str:
    m = (m or "").lower()
    return m if m in ("upi", "card", "wallet", "netbanking") else "online"


def _txn_order(o):
    if o.get("counter_payment"):
        return "counter", o["counter_payment"], o.get("paid_at") or o["created_at"]
    if o.get("payment_method") == "online":
        return "app", _app_method(o.get("rzp_method")), o.get("paid_at") or o["created_at"]
    return "counter", "cash", o.get("paid_at") or o.get("updated_at") or o["created_at"]


def _txn_booking(b):
    d, pay = b.get("details") or {}, b.get("payment") or {}
    if pay.get("source") in ("wallet", "razorpay"):
        return "app", _app_method(pay.get("method") or pay.get("source")), pay.get("paid_at") or b.get("updated_at") or b["created_at"]
    m = d.get("payment_method")
    return "counter", m if m in ("cash", "upi", "card") else "cash", b.get("paid_at") or pay.get("paid_at") or b.get("updated_at") or b["created_at"]


@router.get("/service-partners/me/takings")
async def takings(day: Optional[str] = None, days: int = 1, ctx=Depends(get_current_partner)):
    p = ctx["partner"]
    if p.get("subcategory") not in KINDS:
        raise HTTPException(403, "Takings are available for doctors, labs and pharmacies")
    if (ctx["user"].get("role") or "") == "op_desk":
        raise HTTPException(403, "Only the owner can see takings")
    day = day or datetime.now(IST).date().isoformat()
    try:
        _day_range(day, 1)
    except ValueError:
        raise HTTPException(400, "Use a YYYY-MM-DD date")
    return await compute_takings(p, day, days)


async def compute_takings(p: dict, day: str, days: int = 1) -> dict:
    lo, hi = _day_range(day, max(1, min(days, 31)))
    early = (datetime.fromisoformat(lo) - timedelta(days=60)).isoformat()
    txns = []
    async for o in db.partner_orders.find({"partner_id": p["id"], "payment_status": "paid", "status": {"$nin": ["cancelled", "rejected"]}, "created_at": {"$gte": early}},
                                         {"_id": 0, "order_no": 1, "total": 1, "payment_method": 1, "counter_payment": 1, "rzp_method": 1, "paid_at": 1, "created_at": 1, "updated_at": 1,
                                          "customer_name": 1, "prescription.rx_no": 1}):
        ch, m, at = _txn_order(o)
        txns.append({"ref": o["order_no"], "kind": "order", "who": o.get("customer_name"), "rx_no": (o.get("prescription") or {}).get("rx_no"), "amount": float(o.get("total") or 0), "channel": ch, "method": m, "at": at})
    async for b in db.health_bookings.find({"partner_id": p["id"], "payment_status": "paid", "status": {"$nin": ["cancelled"]}, "created_at": {"$gte": early}},
                                          {"_id": 0, "no": 1, "amount": 1, "details.payment_method": 1, "details.patient_name": 1, "details.erx_no": 1, "payment": 1, "paid_at": 1, "created_at": 1, "updated_at": 1, "type": 1}):
        ch, m, at = _txn_booking(b)
        txns.append({"ref": b["no"], "kind": b.get("type"), "who": (b.get("details") or {}).get("patient_name"), "rx_no": (b.get("details") or {}).get("erx_no"),
                     "amount": float(b.get("amount") or 0), "channel": ch, "method": m, "at": at})
    async for pb in db.pos_bills.find({"partner_id": p["id"], "status": "paid", "created_at": {"$gte": early}}, {"_id": 0, "bill_no": 1, "total": 1, "payment_method": 1, "created_at": 1, "customer_name": 1}):
        txns.append({"ref": pb["bill_no"], "kind": "pos", "who": pb.get("customer_name"), "rx_no": None, "amount": float(pb["total"]), "channel": "counter", "method": pb["payment_method"], "at": pb["created_at"]})
    txns = [t for t in txns if lo <= t["at"] < hi and t["amount"] > 0]
    tot = {"gross": 0.0, "commission": 0.0, "gst": 0.0, "gateway_fee": 0.0, "partner_net": 0.0, "owed_to_partner": 0.0, "owed_by_partner": 0.0}
    by = {"counter": {"cash": 0.0, "upi": 0.0, "card": 0.0}, "app": {"upi": 0.0, "card": 0.0, "wallet": 0.0, "netbanking": 0.0, "online": 0.0}}
    for t in txns:
        m = ({"gross": t["amount"], "commission": 0.0, "gst": 0.0, "gateway_fee": 0.0, "partner_net": t["amount"]} if t["kind"] == "pos"
             else await money_split(p["tenant_id"], p, t["amount"], t["channel"] == "app"))
        t.update(commission=m["commission"], gst=m["gst"], gateway_fee=m["gateway_fee"], partner_net=m["partner_net"])
        for k in ("gross", "commission", "gst", "gateway_fee", "partner_net"):
            tot[k] += m[k]
        if t["channel"] == "app":
            tot["owed_to_partner"] += m["partner_net"]
        elif t["kind"] != "pos":
            tot["owed_by_partner"] += m["commission"] + m["gst"]
        by[t["channel"]][t["method"]] = by[t["channel"]].get(t["method"], 0) + t["amount"]
    merged = {"cash": by["counter"]["cash"], "upi": by["counter"]["upi"] + by["app"]["upi"], "card": by["counter"]["card"] + by["app"]["card"],
              "wallet": by["app"]["wallet"], "other_online": by["app"]["netbanking"] + by["app"]["online"]}
    r2 = lambda d: {k: round(v, 2) for k, v in d.items()}  # noqa: E731
    split = await money_split(p["tenant_id"], p, 100)
    txns.sort(key=lambda t: t["at"], reverse=True)
    return {"day": day, "days": days, "count": len(txns), "totals": r2(tot), "settlement": round(tot["owed_to_partner"] - tot["owed_by_partner"], 2),
            "counter": {**r2(by["counter"]), "total": round(sum(by["counter"].values()), 2)}, "app": {**r2(by["app"]), "total": round(sum(by["app"].values()), 2)},
            "by_method": r2(merged), "rates": {"commission_pct": split["commission_pct"], "gst_on_commission": split["gst"] > 0, "gateway_fee_pct": (await money_split(p["tenant_id"], p, 100, True))["gateway_fee"]},
            "rows": txns[:300]}


# ---------------- Lab one-tap booking from a prescription ----------------
def _norm(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


async def lab_match(pid: str, names: list) -> list:
    tests = await db.lab_tests.find({"partner_id": pid, "is_active": True}, {"_id": 0, "id": 1, "name": 1, "code": 1, "price": 1, "home_collection_fee": 1, "sample_type": 1, "prep_notes": 1, "report_tat_hours": 1}).to_list(1000)
    out = []
    for n in names:
        k = _norm(n.split("(")[0]) or _norm(n)
        hit = next((t for t in tests if _norm(t["name"]) == _norm(n)), None) or next((t for t in tests if k and (k in _norm(t["name"]) or _norm(t["name"]) in _norm(n) or _norm(t.get("code")) == k)), None)
        out.append({"name": n, "test_id": hit and hit["id"], "catalog_name": hit and hit["name"], "price": float((hit or {}).get("price") or 0),
                    "home_fee": float((hit or {}).get("home_collection_fee") or 0), "prep_notes": (hit or {}).get("prep_notes")})
    return out


class LabLine(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    test_id: Optional[str] = None
    price: float = Field(ge=0, le=200000)


class LabBookIn(BaseModel):
    mode: str = Field(pattern="^(app|counter)$")
    tests: List[LabLine] = Field(min_length=1, max_length=40)
    visit_type: str = Field(pattern="^(home|walk_in)$")
    slot_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    slot_time: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    address: Optional[str] = Field(None, max_length=300)
    home_fee: float = Field(0, ge=0, le=5000)
    payment_method: str = Field("cash", pattern="^(cash|upi|card)$")


@router.post("/service-partners/me/lab-book/{eid}")
async def lab_book(eid: str, body: LabBookIn, ctx=Depends(get_current_partner)):
    from health_booking_routes import _next_booking_no
    p = ctx["partner"]
    if p.get("subcategory") not in ("lab", "home_diagnosis"):
        raise HTTPException(403, "Only lab partners can book tests")
    e = await db.e_prescriptions.find_one({"id": eid, "tenant_id": p["tenant_id"]}, {"_id": 0})
    if not e or not e.get("customer_id") or not e.get("tests") or e.get("request_lab") is False:
        raise HTTPException(404, "Prescription not found")
    if e["created_at"] < (datetime.now(timezone.utc) - timedelta(days=180)).isoformat():
        raise HTTPException(400, "This prescription is older than 6 months")
    now = datetime.now(IST)
    if body.slot_date < now.date().isoformat() or (body.slot_date == now.date().isoformat() and body.slot_time < now.strftime("%H:%M")):
        raise HTTPException(400, "Pick a time later than now")
    if body.visit_type == "home" and not (body.address or "").strip():
        raise HTTPException(400, "Add the address for home sample collection")
    if any(t.price <= 0 for t in body.tests):
        raise HTTPException(400, "Set a price for every test")
    bid = new_id()
    free = [None]
    if e.get("lab_booking_id") and await db.health_bookings.find_one({"id": e["lab_booking_id"], "status": {"$in": ["cancelled", "rejected", "no_show"]}}, {"_id": 1}):
        free.append(e["lab_booking_id"])
    r = await db.e_prescriptions.update_one({"id": eid, "lab_booking_id": {"$in": free}}, {"$set": {"lab_booking_id": bid, "lab_partner_id": p["id"]}})
    if not r.modified_count:
        raise HTTPException(409, "Tests on this prescription are already booked")
    cust = await db.customers.find_one({"id": e["customer_id"]}, {"_id": 0, "id": 1, "name": 1, "phone": 1})
    home_fee = body.home_fee if body.visit_type == "home" else 0.0
    amount = round(sum(t.price for t in body.tests) + home_fee, 2)
    no = await _next_booking_no(p["tenant_id"], "LAB")
    counter = body.mode == "counter"
    doc = {"id": bid, "no": no, "tenant_id": p["tenant_id"], "partner_id": p["id"], "partner_name": p["name"], "customer_id": cust["id"], "customer_phone": cust.get("phone"),
           "type": "lab", "status": "confirmed", "amount": amount, "currency": "INR", "payment_status": "paid" if counter else "pending",
           **({"paid_at": now_iso()} if counter else {}),
           "details": {"visit_type": body.visit_type, "slot_date": body.slot_date, "slot_time": body.slot_time, "home_collection_fee": home_fee, "address": body.address,
                       "tests": [{"id": t.test_id, "name": t.name, "price": t.price} for t in body.tests], "phone": cust.get("phone"),
                       "patient_name": e.get("patient_name") or cust.get("name"), "patient_age": e.get("patient_age"), "erx_id": eid, "erx_no": e.get("rx_no"),
                       "booked_by_partner": True, **({"payment_method": body.payment_method, "collected_by": ctx["user"].get("name") or p["name"]} if counter else {})},
           "money": await money_split(p["tenant_id"], p, amount, not counter),
           "timeline": [{"at": now_iso(), "status": "confirmed", "by": "partner", "note": f"Booked from {e.get('rx_no')}" + (f" · paid {body.payment_method.upper()} at lab" if counter else "")}],
           "reports": [], "created_at": now_iso(), "updated_at": now_iso()}
    await db.health_bookings.insert_one(doc)
    doc.pop("_id", None)
    if not counter:
        await notify_customer(tenant_id=p["tenant_id"], customer_id=cust["id"], event="lab_booked", dedupe_key=f"labbk:{bid}", link="/me/health/bookings",
                              ref_type="health_booking", ref_id=bid, ref_no=no, who=p["name"], amount=amount)
    return doc
