"""Readable column layout for the Google Sheet sync: key columns first, then 'More details'."""
import json
from datetime import datetime, timedelta, timezone

from core import db

IST = timezone(timedelta(hours=5, minutes=30))
MAX_CELL = 4000
DIVIDER = "More details ▸"
SOURCES = {"customer_app": "Customer app", "auto": "Auto-schedule", "auto_schedule": "Auto-schedule",
           "schedule": "Auto-schedule", "scheduler": "Auto-schedule"}


def fdate(v) -> str:
    s = str(v or "")
    if len(s) >= 10 and s[4] == "-" and s[7] == "-":
        if len(s) > 10 and s[10] == "T":
            return fdt(s)
        return f"{s[8:10]}-{s[5:7]}-{s[0:4]}"
    return s


def fdt(v) -> str:
    if not v:
        return ""
    try:
        d = v if isinstance(v, datetime) else datetime.fromisoformat(str(v).replace("Z", "+00:00"))
        if d.tzinfo is None:
            d = d.replace(tzinfo=timezone.utc)
        return d.astimezone(IST).strftime("%d-%m-%Y %H:%M")
    except ValueError:
        return str(v)[:MAX_CELL]


def money(v):
    try:
        return round(float(v), 2) if v not in (None, "") else ""
    except (TypeError, ValueError):
        return ""


def _item_text(x) -> str:
    if not isinstance(x, dict):
        return str(x)
    label = x.get("description") or x.get("label") or x.get("name") or x.get("title") or x.get("type") or ""
    bits = [str(label)] if label else []
    if x.get("qty") not in (None, "", 0):
        bits.append(f"× {x['qty']}")
    if x.get("amount") not in (None, ""):
        bits.append(f"₹{money(x['amount'])}")
    return " ".join(bits) if bits else json.dumps(x, default=str, ensure_ascii=False)


def plain(v):
    """Generic readable value for the 'More details' section."""
    if v is None:
        return ""
    if isinstance(v, bool):
        return "Yes" if v else "No"
    if isinstance(v, (int, float)):
        return v
    if isinstance(v, datetime):
        return fdt(v)
    if isinstance(v, str):
        if len(v) >= 10 and v[4:5] == "-" and v[7:8] == "-" and v[:4].isdigit():
            return fdate(v)
        return v[:MAX_CELL]
    if isinstance(v, list):
        return "; ".join(_item_text(x) if isinstance(x, dict) else str(plain(x)) for x in v)[:MAX_CELL]
    if isinstance(v, dict):
        return ", ".join(f"{k.replace('_', ' ')}: {plain(x)}" for k, x in v.items()
                         if not isinstance(x, (dict, list)))[:MAX_CELL]
    return str(v)[:MAX_CELL]


def yesno(v) -> str:
    return "Yes" if v else "No"


def pay_status(v) -> str:
    return {"paid": "Paid", "unpaid": "Unpaid", "partial": "Partial", "overdue": "Unpaid",
            "draft": "Draft", "refunded": "Refunded", "captured": "Paid"}.get(str(v or "").lower(), str(v or "").title())


class Ctx:
    """Lookup tables: id → readable name / number."""

    async def load(self, tid: str):
        self.names, self.custs, self.inv_no, self.sr_no, self.task_no = {}, {}, {}, {}, {}
        self.vehicle_by_staff = {}
        for coll in ("field_staff", "users", "packages", "locations", "zones", "health_zones",
                     "service_partners", "drop_locations", "service_categories", "waste_types", "qr_batches"):
            async for d in db[coll].find({"tenant_id": tid}, {"_id": 0, "id": 1, "name": 1, "label": 1}):
                if d.get("id"):
                    self.names[d["id"]] = d.get("name") or d.get("label")
        async for v in db.vehicles.find({"tenant_id": tid}, {"_id": 0, "id": 1, "vehicle_no": 1, "assigned_staff_id": 1}):
            self.names[v["id"]] = v.get("vehicle_no")
            if v.get("assigned_staff_id"):
                self.vehicle_by_staff[v["assigned_staff_id"]] = v.get("vehicle_no")
        async for c in db.customers.find({"tenant_id": tid}, {
                "_id": 0, "id": 1, "name": 1, "phone": 1, "customer_code": 1, "address": 1, "package_id": 1,
                "package_name": 1, "district_id": 1, "lsgd_id": 1, "ward_id": 1, "zone_id": 1}):
            self.custs[c["id"]] = c
        self.inv = {}
        async for i in db.invoices.find({"tenant_id": tid}, {"_id": 0, "id": 1, "invoice_no": 1, "total": 1,
                                                            "payment_status": 1, "status": 1}):
            self.inv_no[i["id"]] = i.get("invoice_no")
            self.inv[i["id"]] = i
        async for s in db.service_requests.find({"tenant_id": tid}, {"_id": 0, "id": 1, "request_no": 1}):
            self.sr_no[s["id"]] = s.get("request_no")
        async for t in db.tasks.find({"tenant_id": tid}, {"_id": 0, "id": 1, "task_no": 1}):
            if t.get("task_no"):
                self.task_no[t["id"]] = t["task_no"]
        from service_delay import waste_last_dates, health_last_dates, dues_by_customer, delay_info, due_info
        self._wl, self._hl, self._du = (await waste_last_dates(tid), await health_last_dates(tid),
                                        await dues_by_customer(tid))
        self._delay, self._due = delay_info, due_info
        return self

    def n(self, i):
        return self.names.get(i, "") if i else ""

    def cust(self, d) -> dict:
        return self.custs.get(d.get("customer_id") or d.get("id") or "", {}) if d else {}

    def cname(self, d):
        return d.get("customer_name") or (d.get("customer") or {}).get("name") or self.cust(d).get("name") or ""

    def cphone(self, d):
        return d.get("customer_phone") or (d.get("customer") or {}).get("phone") or self.cust(d).get("phone") or ""

    def ccode(self, d):
        return d.get("customer_code") or (d.get("customer") or {}).get("customer_code") or self.cust(d).get("customer_code") or ""

    def loc(self, d, f):
        return self.n(d.get(f"{f}_id") or self.cust(d).get(f"{f}_id"))

    def delay(self, cid, health=False):
        info = self._delay((self._hl if health else self._wl).get(cid))
        return "Never serviced" if info["days"] is None else info["days"]

    def due(self, cid):
        return money(self._due(self._du.get(cid))["amount"] or 0)


def _staff(d, c, *keys):
    for k in keys:
        v = d.get(k)
        if isinstance(v, list):
            v = ", ".join(c.n(x) or str(x) for x in v)
        if v:
            if k.endswith("_id"):
                if c.names.get(v):
                    return c.names[v]
                continue
            return v
    return ""


def _sr_inv(d, c) -> dict:
    return c.inv.get(d.get("invoice_id") or d.get("draft_invoice_id") or "", {})


# (heading, extractor, kind) kind: text | money | wrap | status
L = lambda h, f, k="text": (h, f, k)  # noqa: E731
COLUMNS = {
    "service_requests": [
        L("Request no", lambda d, c: d.get("request_no") or d.get("sr_no")),
        L("Created on", lambda d, c: fdt(d.get("created_at"))),
        L("Source", lambda d, c: SOURCES.get(d.get("source"), "Office")),
        L("Status", lambda d, c: str(d.get("status") or "").replace("_", " ").title()),
        L("Priority", lambda d, c: str(d.get("priority") or "").title()),
        L("Customer", lambda d, c: c.cname(d)), L("Customer code", lambda d, c: c.ccode(d)),
        L("Phone", lambda d, c: c.cphone(d)),
        L("District", lambda d, c: c.loc(d, "district")), L("LSGD", lambda d, c: c.loc(d, "lsgd")),
        L("Ward", lambda d, c: c.loc(d, "ward")), L("Health zone", lambda d, c: c.loc(d, "zone")),
        L("Package", lambda d, c: d.get("package_name") or c.n(d.get("package_id"))),
        L("Preferred date", lambda d, c: fdate(d.get("preferred_date"))),
        L("Scheduled date", lambda d, c: fdate(d.get("scheduled_date"))),
        L("Slot", lambda d, c: d.get("scheduled_slot") or ""),
        L("Assigned staff", lambda d, c: _staff(d, c, "assigned_staff_name", "assigned_staff_id")),
        L("Vehicle", lambda d, c: d.get("assigned_vehicle_no") or c.n(d.get("assigned_vehicle_id"))),
        L("Completed on", lambda d, c: fdt(d.get("completed_at"))),
        L("Bill no", lambda d, c: d.get("invoice_no") or c.inv_no.get(d.get("invoice_id") or d.get("draft_invoice_id"), "")),
        L("Bill amount", lambda d, c: money(_sr_inv(d, c).get("total")), "money"),
        L("Payment status", lambda d, c: pay_status(_sr_inv(d, c).get("payment_status") or d.get("payment_status")), "status"),
        L("Service delay (days)", lambda d, c: c.delay(d.get("customer_id"))),
        L("Customer due", lambda d, c: c.due(d.get("customer_id")), "money"),
    ],
    "tasks": [
        L("Date", lambda d, c: fdate(d.get("date"))),
        L("Task no", lambda d, c: d.get("task_no") or ""),
        L("Customer", lambda d, c: c.cname(d)), L("Phone", lambda d, c: c.cphone(d)),
        L("Address", lambda d, c: d.get("customer_address") or c.cust(d).get("address") or "", "wrap"),
        L("Staff", lambda d, c: _staff(d, c, "assigned_staff_name", "assigned_staff_id", "started_by_staff_name")),
        L("Vehicle", lambda d, c: d.get("vehicle_no") or c.n(d.get("assigned_vehicle_id"))),
        L("Status", lambda d, c: str(d.get("status") or "").replace("_", " ").title()),
        L("Started at", lambda d, c: fdt(d.get("started_at"))),
        L("Completed at", lambda d, c: fdt(d.get("completed_at"))),
        L("Request no", lambda d, c: d.get("service_request_no") or c.sr_no.get(d.get("service_request_id"), "")),
        L("Bill no", lambda d, c: d.get("invoice_no") or d.get("draft_invoice_no") or c.inv_no.get(d.get("invoice_id"), "")),
    ],
    "crm_tasks": [
        L("Task no", lambda d, c: d.get("task_no") or ""), L("Title", lambda d, c: d.get("title") or "", "wrap"),
        L("Type", lambda d, c: d.get("type") or ""), L("Status", lambda d, c: str(d.get("status") or "").title()),
        L("Priority", lambda d, c: str(d.get("priority") or "").title()),
        L("Assigned to", lambda d, c: _staff(d, c, "assigned_to_name", "assigned_to_id", "assigned_to")),
        L("Due date", lambda d, c: fdate(d.get("due_date"))), L("Customer", lambda d, c: c.cname(d)),
        L("Created on", lambda d, c: fdt(d.get("created_at"))),
    ],
    "invoices": [
        L("Bill no", lambda d, c: d.get("invoice_no")), L("Bill date", lambda d, c: fdate(d.get("date"))),
        L("Service date", lambda d, c: fdate(d.get("service_date"))),
        L("Customer", lambda d, c: c.cname(d)), L("Customer code", lambda d, c: c.ccode(d)),
        L("Phone", lambda d, c: c.cphone(d)),
        L("Package", lambda d, c: d.get("package_name") or c.n(d.get("package_id"))),
        L("Items summary", lambda d, c: plain([i for i in (d.get("items") or []) if isinstance(i, dict)
                                               and not i.get("section_header")]), "wrap"),
        L("Subtotal", lambda d, c: money(d.get("subtotal")), "money"),
        L("GST", lambda d, c: money(d.get("gst_amount") if d.get("gst_amount") is not None else d.get("tax_total")), "money"),
        L("Total", lambda d, c: money(d.get("total")), "money"),
        L("Paid", lambda d, c: money(d.get("total") if d.get("payment_status") == "paid" else d.get("amount_paid") or 0), "money"),
        L("Balance due", lambda d, c: money(0 if d.get("payment_status") == "paid"
                                            else d.get("balance_due") if d.get("balance_due") is not None else d.get("total")), "money"),
        L("Payment status", lambda d, c: "Cancelled" if d.get("status") == "cancelled" else pay_status(d.get("payment_status")), "status"),
        L("Paid on", lambda d, c: fdt(d.get("paid_at"))),
        L("Payment method", lambda d, c: str(d.get("payment_method") or d.get("payment_mode") or "").replace("_", " ").title()),
        L("Razorpay payment ID", lambda d, c: d.get("razorpay_payment_id") or ""),
        L("Served by", lambda d, c: d.get("field_staff_name") or d.get("service_assigned_staff_name") or c.n(d.get("field_staff_id"))),
        L("Request no", lambda d, c: d.get("service_request_no") or c.sr_no.get(d.get("service_request_id"), "")),
    ],
    "payments": [
        L("Date and time", lambda d, c: fdt(d.get("captured_at") or d.get("created_at"))),
        L("Bill no", lambda d, c: d.get("invoice_no") or c.inv_no.get(d.get("invoice_id"), "")),
        L("Customer", lambda d, c: c.cname(d)), L("Phone", lambda d, c: c.cphone(d)),
        L("Amount", lambda d, c: money(d.get("amount")), "money"),
        L("Method", lambda d, c: str(d.get("method") or "razorpay").upper() if d.get("method") else "Razorpay"),
        L("Status", lambda d, c: pay_status(d.get("status")), "status"),
        L("Razorpay payment ID", lambda d, c: d.get("razorpay_payment_id") or ""),
        L("Recorded by / source", lambda d, c: str(d.get("source") or d.get("kind") or "Customer checkout").replace("_", " ")),
    ],
    "transactions": [
        L("Date and time", lambda d, c: fdt(d.get("created_at"))),
        L("Bill no", lambda d, c: d.get("invoice_no") or c.inv_no.get(d.get("invoice_id"), "")),
        L("Customer", lambda d, c: c.cname(d)), L("Phone", lambda d, c: c.cphone(d)),
        L("Amount", lambda d, c: money(d.get("amount")), "money"),
        L("Method", lambda d, c: str(d.get("method") or "").replace("_", " ").title()),
        L("Status", lambda d, c: pay_status(d.get("status")), "status"),
        L("Razorpay payment ID", lambda d, c: d.get("razorpay_payment_id") or ""),
        L("Recorded by / source", lambda d, c: d.get("recorded_by_name") or d.get("created_by_name")
          or str(d.get("type") or "").replace("_", " ")),
    ],
    "customers": [
        L("Name", lambda d, c: d.get("name")), L("Customer code", lambda d, c: d.get("customer_code")),
        L("Phone", lambda d, c: d.get("phone")),
        L("Type", lambda d, c: str(d.get("customer_type") or d.get("type") or "").replace("_", " ").title()),
        L("Status", lambda d, c: str(d.get("status") or "").title()),
        L("Package", lambda d, c: d.get("package_name") or c.n(d.get("package_id"))),
        L("District", lambda d, c: c.n(d.get("district_id"))), L("LSGD", lambda d, c: c.n(d.get("lsgd_id"))),
        L("Ward", lambda d, c: c.n(d.get("ward_id"))), L("Health zone", lambda d, c: c.n(d.get("zone_id"))),
        L("Responsible staff", lambda d, c: d.get("responsible_field_staff_name") or c.n(d.get("responsible_field_staff_id"))),
        L("Waste service delay", lambda d, c: c.delay(d.get("id"))),
        L("Health service delay", lambda d, c: c.delay(d.get("id"), health=True)),
        L("Amount due", lambda d, c: c.due(d.get("id")), "money"),
        L("Joined on", lambda d, c: fdate(d.get("registered_at") or d.get("created_at"))),
    ],
    "field_staff": [
        L("Name", lambda d, c: d.get("name")), L("Role", lambda d, c: str(d.get("role") or "").replace("_", " ").title()),
        L("Phone", lambda d, c: d.get("phone")),
        L("Base location", lambda d, c: d.get("home_base_label") or d.get("base_location") or c.n(d.get("zone_id"))),
        L("Status", lambda d, c: str(d.get("status") or "").replace("_", " ").title()),
        L("Vehicle", lambda d, c: c.vehicle_by_staff.get(d.get("id"), "")),
    ],
    "tickets": [
        L("Ticket no", lambda d, c: d.get("ticket_no")), L("Created on", lambda d, c: fdt(d.get("created_at"))),
        L("Customer", lambda d, c: c.cname(d)), L("Phone", lambda d, c: d.get("phone") or c.cphone(d)),
        L("Issue", lambda d, c: d.get("issue") or d.get("subject") or "", "wrap"),
        L("Priority", lambda d, c: str(d.get("priority") or "").title()),
        L("Status", lambda d, c: str(d.get("status") or "").replace("_", " ").title()),
        L("Assigned to", lambda d, c: _staff(d, c, "assigned_to_names", "assigned_to_name", "assigned_to_id")),
        L("Closed on", lambda d, c: fdt(d.get("closed_at"))),
    ],
    "chat_messages": [
        L("Date and time", lambda d, c: fdt(d.get("created_at"))),
        L("Customer", lambda d, c: c.cname(d)),
        L("From", lambda d, c: d.get("sender_name") or str(d.get("sender_type") or "").title()),
        L("Message", lambda d, c: d.get("text") or d.get("message") or "", "wrap"),
        L("Channel", lambda d, c: d.get("channel") or ""),
    ],
    "duty": [
        L("Staff", lambda d, c: d.get("staff_name") or c.n(d.get("staff_id") or d.get("user_id"))),
        L("Started at", lambda d, c: fdt(d.get("start_time"))), L("Ended at", lambda d, c: fdt(d.get("end_time"))),
        L("Status", lambda d, c: str(d.get("status") or "").title()),
        L("Active hours", lambda d, c: round(d["active_ms"] / 3_600_000, 2) if isinstance(d.get("active_ms"), (int, float)) else ""),
        L("Break hours", lambda d, c: round(d["break_ms"] / 3_600_000, 2) if isinstance(d.get("break_ms"), (int, float)) else ""),
        L("Total hours", lambda d, c: round(d["total_ms"] / 3_600_000, 2) if isinstance(d.get("total_ms"), (int, float)) else ""),
    ],
    "qr_bags": [
        L("QR code", lambda d, c: d.get("qr_code")), L("Status", lambda d, c: str(d.get("status") or "").replace("_", " ").title()),
        L("Batch", lambda d, c: c.n(d.get("batch_id"))), L("Waste category", lambda d, c: d.get("waste_category") or ""),
        L("Colour", lambda d, c: str(d.get("colour_code") or "").title()), L("Customer", lambda d, c: c.cname(d)),
        L("Holder", lambda d, c: d.get("holder_name") or ""), L("Delivered on", lambda d, c: fdt(d.get("delivered_at"))),
    ],
    "qr_packets": [
        L("Packet no", lambda d, c: d.get("packet_no")), L("Holder", lambda d, c: d.get("holder_name") or ""),
        L("Holder type", lambda d, c: str(d.get("holder_kind") or "").replace("_", " ").title()),
        L("Batch", lambda d, c: c.n(d.get("batch_id"))), L("Waste category", lambda d, c: d.get("waste_category") or ""),
        L("First code", lambda d, c: d.get("first_code")), L("Last code", lambda d, c: d.get("last_code")),
        L("Bags", lambda d, c: d.get("count")), L("Status", lambda d, c: str(d.get("status") or "").title()),
    ],
    "delivery_challans": [
        L("Challan no", lambda d, c: d.get("challan_no")), L("Created on", lambda d, c: fdt(d.get("created_at"))),
        L("Customer", lambda d, c: c.cname(d)), L("Phone", lambda d, c: c.cphone(d)),
        L("First code", lambda d, c: d.get("first_code")), L("Last code", lambda d, c: d.get("last_code")),
        L("Bags", lambda d, c: d.get("count")), L("Status", lambda d, c: str(d.get("status") or "").replace("_", " ").title()),
        L("Bill no", lambda d, c: d.get("invoice_no") or c.inv_no.get(d.get("invoice_id"), "")),
        L("Delivered on", lambda d, c: fdt(d.get("delivered_at"))),
    ],
}
COLUMNS["users"] = COLUMNS["field_staff"]
COLUMNS["staff_duty_sessions"] = COLUMNS["user_duty_sessions"] = COLUMNS["duty"]


def humanize(k: str) -> str:
    h = k.replace("_", " ").strip()
    for a, b in (("rzp", "Razorpay"), ("sr ", "SR "), ("gst", "GST"), ("qr", "QR"), (" id", " ID")):
        h = h.replace(a, b)
    return (h[:1].upper() + h[1:]) if h else k


def raw_value(k: str, v, c: Ctx):
    """'More details' cell: show linked numbers/names next to internal ids."""
    if isinstance(v, str) and k.endswith("_id"):
        label = c.inv_no.get(v) or c.sr_no.get(v) or c.task_no.get(v) or c.names.get(v) \
            or (c.custs.get(v) or {}).get("name")
        return f"{label} ({v})" if label else v
    return plain(v)
