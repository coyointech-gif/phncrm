"""Nightly one-way copy of operations data into one Google Sheet."""
import asyncio
import hmac
import json
import logging
import os
import re
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request

from core import ROLE_SUPERADMIN, audit, db, now_iso, require_roles
from sheets_connector import ConnectorError, a1, connection_id, sheets_call

router = APIRouter(tags=["sheets-sync"])
log = logging.getLogger(__name__)
IST = timezone(timedelta(hours=5, minutes=30))
SUMMARY_TAB = "Daily Summary"
SUMMARY_HEAD = ["Date", "SRs created", "SRs completed", "Invoices raised", "Amount billed (₹)",
                "Amount collected (₹)", "Open tickets", "New customers", "Synced at"]
_SECRET = re.compile(r"password|otp|secret|token|_hash$|^pin$|_pin$|signature|webauthn|totp|api_key|"
                     r"card_last4|device_id|^events$|activity_log|^_id$", re.I)
_ISO_DT = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}")
_ISO_D = re.compile(r"^\d{4}-\d{2}-\d{2}$")
ROWS_PER_WRITE = 4000
MAX_CELL = 4000

# (tab, collection, extra filter builder, sort field, preferred first columns)
TABS = [
    ("Service Requests", "service_requests", None, "created_at",
     ["request_no", "sr_no", "source", "status", "priority", "customer_name", "customer_phone",
      "customer_district", "customer_lsgd", "customer_ward", "scheduled_date", "scheduled_slot",
      "assigned_staff_name", "amount", "invoice_no", "created_at", "completed_at"]),
    ("Tasks", "crm_tasks", None, "created_at",
     ["task_no", "title", "type", "status", "priority", "assigned_to_name", "created_by_name", "due_date"]),
    ("Field Tasks", "tasks", None, "date",
     ["date", "status", "customer_name", "service_request_no", "assigned_staff_id", "vehicle_no"]),
    ("Tickets", "tickets", None, "created_at",
     ["ticket_no", "customer_name", "phone", "issue", "priority", "status", "assigned_to_names",
      "created_at", "closed_at"]),
    ("Chats (90 days)", "chat_messages", "chat90", "created_at",
     ["conversation_id", "sender_type", "sender_name", "text", "message", "channel", "created_at"]),
    ("Invoices", "invoices", None, "created_at",
     ["invoice_no", "date", "service_date", "customer_name", "customer_ward", "package_name", "subtotal",
      "gst_amount", "total", "amount_paid", "balance_due", "payment_status", "payment_mode",
      "payment_link_url", "field_staff_name", "created_by_name", "approved_by_name", "status"]),
    ("Payments", "payments", None, "created_at",
     ["created_at", "invoice_no", "customer_name", "amount", "method", "mode", "status", "razorpay_payment_id"]),
    ("Transactions", "transactions", None, "created_at",
     ["created_at", "invoice_no", "customer_id", "amount", "method", "type", "status"]),
    ("Customers", "customers", None, "created_at",
     ["customer_code", "name", "phone", "email", "address", "state_name", "district_name", "lsgd_name",
      "ward_name", "zone_name", "package_name", "status", "outstanding_dues", "reward_wallet", "created_at"]),
    ("Field Staff", "field_staff", None, "name", ["staff_code", "name", "phone", "role", "status"]),
    ("Office Staff", "users", "office", "name", ["staff_code", "name", "email", "role", "status"]),
    ("Staff Duty (30 days)", "staff_duty_sessions", "duty30", "start_time",
     ["staff_name", "start_time", "end_time", "status", "active_hours", "break_hours", "total_hours"]),
    ("Office Duty (30 days)", "user_duty_sessions", "duty30", "start_time",
     ["staff_name", "start_time", "end_time", "status", "active_hours", "break_hours", "total_hours"]),
    ("QR Bags", "qr_bags", None, "qr_code",
     ["qr_code", "status", "waste_category", "colour_code", "batch_id", "customer_name", "holder_name"]),
    ("QR Packets", "qr_packets", None, "created_at",
     ["packet_no", "holder_kind", "holder_name", "waste_category", "first_code", "last_code", "count", "status"]),
    ("Delivery Challans", "delivery_challans", None, "created_at",
     ["challan_no", "customer_name", "first_code", "last_code", "count", "status", "created_at"]),
]
_RUNNING: set = set()
_BG: set = set()


def _fmt(v):
    if v is None:
        return ""
    if isinstance(v, bool):
        return "Yes" if v else "No"
    if isinstance(v, (int, float)):
        return v
    if isinstance(v, datetime):
        v = v.isoformat()
    if isinstance(v, str):
        if _ISO_DT.match(v):
            try:
                d = datetime.fromisoformat(v.replace("Z", "+00:00"))
                if d.tzinfo is None:
                    d = d.replace(tzinfo=timezone.utc)
                return d.astimezone(IST).strftime("%d/%m/%Y %H:%M")
            except ValueError:
                return v[:MAX_CELL]
        if _ISO_D.match(v):
            return f"{v[8:10]}/{v[5:7]}/{v[0:4]}"
        return v[:MAX_CELL]
    if isinstance(v, list) and all(not isinstance(x, (dict, list)) for x in v):
        return ", ".join(str(x) for x in v)[:MAX_CELL]
    return json.dumps(v, default=str, ensure_ascii=False)[:MAX_CELL]


def _clean(doc: dict) -> dict:
    return {k: v for k, v in doc.items() if not _SECRET.search(k)}


async def _query(tid: str, kind):
    q = {"tenant_id": tid}
    if kind == "chat90":
        q["created_at"] = {"$gte": (datetime.now(timezone.utc) - timedelta(days=90)).isoformat()}
    elif kind == "duty30":
        q["start_time"] = {"$gte": (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()}
    elif kind == "office":
        q["deleted_at"] = None
    return q


async def _names(tid: str) -> dict:
    out = {}
    for coll in ("field_staff", "users", "packages", "locations", "zones", "health_zones",
                 "service_partners", "drop_locations"):
        async for d in db[coll].find({"tenant_id": tid}, {"_id": 0, "id": 1, "name": 1}):
            if d.get("id"):
                out[d["id"]] = d.get("name")
    return out


async def _customers(tid: str) -> dict:
    dues = {}
    async for r in db.invoices.aggregate([
        {"$match": {"tenant_id": tid, "payment_status": {"$ne": "paid"},
                    "status": {"$nin": ["draft", "cancelled"]}}},
        {"$group": {"_id": "$customer_id",
                    "due": {"$sum": {"$subtract": [{"$ifNull": ["$total", 0]}, {"$ifNull": ["$amount_paid", 0]}]}}}},
    ]):
        dues[r["_id"]] = round(float(r["due"] or 0), 2)
    out = {}
    async for c in db.customers.find({"tenant_id": tid}, {
            "_id": 0, "id": 1, "name": 1, "phone": 1, "ward_id": 1, "lsgd_id": 1, "district_id": 1,
            "state_id": 1, "zone_id": 1}):
        out[c["id"]] = c | {"due": dues.get(c["id"], 0)}
    return out


def _enrich(coll: str, d: dict, names: dict, custs: dict):
    for k in list(d.keys()):
        v = d.get(k)
        if k.endswith("_id") and isinstance(v, str) and v in names and not d.get(k[:-3] + "_name"):
            d[k[:-3] + "_name"] = names[v]
    cid = d.get("customer_id")
    if coll == "customers":
        d["outstanding_dues"] = (custs.get(d.get("id")) or {}).get("due", 0)
    elif cid and cid in custs:
        c = custs[cid]
        d["customer_name"] = d.get("customer_name") or c.get("name")
        d["customer_phone"] = d.get("customer_phone") or c.get("phone")
        for f in ("state", "district", "lsgd", "ward", "zone"):
            d.setdefault(f"customer_{f}", names.get(c.get(f"{f}_id"), ""))


async def _rows(tid: str, coll: str, kind, sort: str, pref: list, names: dict, custs: dict):
    docs, keys = [], {}
    q = await _query(tid, kind)
    async for d in db[coll].find(q, {"_id": 0}).sort(sort, 1):
        d = _clean(d)
        _enrich(coll, d, names, custs)
        if kind == "duty30":
            d["staff_name"] = names.get(d.get("staff_id") or d.get("user_id"), "")
            for f in ("active_ms", "break_ms", "total_ms"):
                if isinstance(d.get(f), (int, float)):
                    d[f.replace("_ms", "_hours")] = round(d[f] / 3_600_000, 2)
        for k in d:
            keys.setdefault(k, None)
        docs.append(d)
        if len(docs) % 500 == 0:
            await asyncio.sleep(0)
    cols = [c for c in pref if c in keys] + sorted(k for k in keys if k not in pref)
    head = [c.replace("_", " ").strip().capitalize() for c in cols]
    rows = [head]
    for i, d in enumerate(docs):
        rows.append([_fmt(d.get(c)) for c in cols])
        if i % 500 == 0:
            await asyncio.sleep(0)
    return rows


async def _ensure_sheet(cfg: dict) -> dict:
    titles = [t[0] for t in TABS] + [SUMMARY_TAB]
    sid = cfg.get("spreadsheet_id")
    if sid:
        meta = await sheets_call("GET", f"/{sid}", params={"fields": "sheets.properties"})
        have = {s["properties"]["title"]: s["properties"]["sheetId"] for s in meta.get("sheets", [])}
        missing = [t for t in titles if t not in have]
        if missing:
            res = await sheets_call("POST", f"/{sid}:batchUpdate", json={"requests": [
                {"addSheet": {"properties": {"title": t}}} for t in missing]})
            for rep in res.get("replies", []):
                p = rep["addSheet"]["properties"]
                have[p["title"]] = p["sheetId"]
        return have
    title = "Rescigo Daily Operations" + (" (Preview)" if "localhost" in os.environ["MONGO_URL"] else "")
    res = await sheets_call("POST", "", json={
        "properties": {"title": title, "timeZone": "Asia/Kolkata"},
        "sheets": [{"properties": {"title": t, "gridProperties": {"frozenRowCount": 1}}} for t in titles]})
    cfg["spreadsheet_id"] = res["spreadsheetId"]
    cfg["spreadsheet_url"] = res.get("spreadsheetUrl")
    await db.sheets_sync.update_one({"tenant_id": cfg["tenant_id"]}, {"$set": {
        "spreadsheet_id": cfg["spreadsheet_id"], "spreadsheet_url": cfg["spreadsheet_url"]}})
    await sheets_call("POST", f"/{cfg['spreadsheet_id']}/values/{a1(SUMMARY_TAB, 'A1')}:append",
                      params={"valueInputOption": "RAW"}, json={"values": [SUMMARY_HEAD]})
    return {s["properties"]["title"]: s["properties"]["sheetId"] for s in res.get("sheets", [])}


async def _write_tab(sid: str, sheet_id: int, tab: str, rows: list):
    ncols = max(len(r) for r in rows) or 1
    await sheets_call("POST", f"/{sid}:batchUpdate", json={"requests": [
        {"updateSheetProperties": {"properties": {"sheetId": sheet_id, "gridProperties": {
            "rowCount": max(len(rows) + 10, 50), "columnCount": max(ncols, 5), "frozenRowCount": 1}},
            "fields": "gridProperties(rowCount,columnCount,frozenRowCount)"}},
        {"repeatCell": {"range": {"sheetId": sheet_id, "startRowIndex": 0, "endRowIndex": 1},
                        "cell": {"userEnteredFormat": {"textFormat": {"bold": True}}},
                        "fields": "userEnteredFormat.textFormat.bold"}},
    ]})
    await sheets_call("POST", f"/{sid}/values/{a1(tab)}:clear", json={})
    for start in range(0, len(rows), ROWS_PER_WRITE):
        chunk = rows[start:start + ROWS_PER_WRITE]
        await sheets_call("PUT", f"/{sid}/values/{a1(tab, f'A{start + 1}')}",
                          params={"valueInputOption": "RAW"}, json={"values": chunk})


async def _summary_row(tid: str, day: datetime | None = None) -> list:
    now = day or datetime.now(IST)
    day0 = now.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc).isoformat()
    day1 = (now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)).astimezone(timezone.utc).isoformat()
    rng = {"$gte": day0, "$lt": day1}
    sr_new = await db.service_requests.count_documents({"tenant_id": tid, "created_at": rng})
    sr_done = await db.service_requests.count_documents({"tenant_id": tid, "completed_at": rng})
    billed = await db.invoices.aggregate([
        {"$match": {"tenant_id": tid, "created_at": rng, "status": {"$nin": ["draft", "cancelled"]}}},
        {"$group": {"_id": None, "n": {"$sum": 1}, "t": {"$sum": "$total"}}}]).to_list(1)
    paid = await db.payments.aggregate([
        {"$match": {"tenant_id": tid, "created_at": rng, "status": {"$in": ["paid", "captured", "success"]}}},
        {"$group": {"_id": None, "t": {"$sum": "$amount"}}}]).to_list(1)
    manual = await db.transactions.aggregate([
        {"$match": {"tenant_id": tid, "created_at": rng, "status": {"$in": ["paid", "success", "completed"]}}},
        {"$group": {"_id": None, "t": {"$sum": "$amount"}}}]).to_list(1)
    open_t = await db.tickets.count_documents({"tenant_id": tid, "status": {"$nin": ["closed", "resolved"]}})
    new_c = await db.customers.count_documents({"tenant_id": tid, "created_at": rng})
    b = billed[0] if billed else {}
    collected = max(float((paid[0] if paid else {}).get("t") or 0), float((manual[0] if manual else {}).get("t") or 0))
    return [now.strftime("%d/%m/%Y"), sr_new, sr_done, b.get("n", 0), round(float(b.get("t") or 0), 2),
            round(collected, 2), open_t, new_c, now.strftime("%d/%m/%Y %H:%M")]


async def _write_summary(sid: str, tid: str):
    row = await _summary_row(tid)
    col = await sheets_call("GET", f"/{sid}/values/{a1(SUMMARY_TAB, 'A:A')}")
    dates = [r[0] if r else "" for r in col.get("values", [])]
    if not dates:
        await sheets_call("PUT", f"/{sid}/values/{a1(SUMMARY_TAB, 'A1')}",
                          params={"valueInputOption": "RAW"}, json={"values": [SUMMARY_HEAD]})
        dates = [SUMMARY_HEAD[0]]
    if row[0] in dates:
        await sheets_call("PUT", f"/{sid}/values/{a1(SUMMARY_TAB, f'A{dates.index(row[0]) + 1}')}",
                          params={"valueInputOption": "RAW"}, json={"values": [row]})
    else:
        await sheets_call("POST", f"/{sid}/values/{a1(SUMMARY_TAB, 'A1')}:append",
                          params={"valueInputOption": "RAW", "insertDataOption": "INSERT_ROWS"},
                          json={"values": [row]})


async def run_sync(tid: str, trigger: str):
    if tid in _RUNNING:
        return
    _RUNNING.add(tid)
    started = now_iso()
    await db.sheets_sync.update_one({"tenant_id": tid}, {"$set": {
        "running": True, "last_started_at": started, "last_trigger": trigger}}, upsert=True)
    tabs, errors = [], []
    try:
        cfg = await db.sheets_sync.find_one({"tenant_id": tid}, {"_id": 0})
        sheet_ids = await _ensure_sheet(cfg)
        sid = cfg["spreadsheet_id"]
        names = await _names(tid)
        custs = await _customers(tid)
        for tab, coll, kind, sort, pref in TABS:
            try:
                rows = await _rows(tid, coll, kind, sort, pref, names, custs)
                await _write_tab(sid, sheet_ids[tab], tab, rows)
                tabs.append({"tab": tab, "rows": len(rows) - 1, "ok": True})
            except Exception as e:  # noqa: BLE001
                log.warning("sheets sync tab %s failed: %s", tab, e)
                tabs.append({"tab": tab, "rows": 0, "ok": False, "error": str(e)[:300]})
                errors.append(tab)
        try:
            await _write_summary(sid, tid)
            tabs.append({"tab": SUMMARY_TAB, "rows": 1, "ok": True})
        except Exception as e:  # noqa: BLE001
            tabs.append({"tab": SUMMARY_TAB, "rows": 0, "ok": False, "error": str(e)[:300]})
            errors.append(SUMMARY_TAB)
        result = "failed" if len(errors) == len(tabs) else ("partial" if errors else "ok")
        fatal = None
    except ConnectorError as e:
        result, fatal = "failed", (f"Reconnect Google Sheets in the chat ({e.code})"
                                   if e.code in ("connection_expired", "connection_not_found") else str(e)[:300])
    except Exception as e:  # noqa: BLE001
        log.exception("sheets sync failed")
        result, fatal = "failed", str(e)[:300]
    finally:
        _RUNNING.discard(tid)
    await db.sheets_sync.update_one({"tenant_id": tid}, {"$set": {
        "running": False, "last_finished_at": now_iso(), "last_result": result,
        "last_error": fatal, "last_tabs": tabs}})
    await audit(tid, "sheets_sync", "sheets.sync", trigger, meta={"result": result, "errors": errors})


def _spawn(tid: str, trigger: str):
    t = asyncio.create_task(run_sync(tid, trigger))
    _BG.add(t)
    t.add_done_callback(_BG.discard)


@router.get("/admin/sheets-sync")
async def sheets_status(user: dict = Depends(require_roles(ROLE_SUPERADMIN))):
    cfg = await db.sheets_sync.find_one({"tenant_id": user["tenant_id"]}, {"_id": 0}) or {}
    connected = True
    try:
        connection_id()
    except KeyError:
        connected = False
    return {"connected": connected, "enabled": cfg.get("enabled", True),
            "running": user["tenant_id"] in _RUNNING,
            "spreadsheet_url": cfg.get("spreadsheet_url"),
            "last_started_at": cfg.get("last_started_at"), "last_finished_at": cfg.get("last_finished_at"),
            "last_result": cfg.get("last_result"), "last_error": cfg.get("last_error"),
            "last_trigger": cfg.get("last_trigger"), "last_tabs": cfg.get("last_tabs") or [],
            "schedule": "Daily 11:30 PM IST"}


@router.post("/admin/sheets-sync/run")
async def sheets_run(user: dict = Depends(require_roles(ROLE_SUPERADMIN))):
    tid = user["tenant_id"]
    if tid in _RUNNING:
        return {"started": False, "message": "A sync is already running"}
    await db.sheets_sync.update_one({"tenant_id": tid}, {"$setOnInsert": {"enabled": True}}, upsert=True)
    _spawn(tid, f"manual:{user.get('name') or user['id']}")
    return {"started": True}


@router.put("/admin/sheets-sync/enabled")
async def sheets_enable(body: dict, user: dict = Depends(require_roles(ROLE_SUPERADMIN))):
    on = bool(body.get("enabled"))
    await db.sheets_sync.update_one({"tenant_id": user["tenant_id"]}, {"$set": {"enabled": on}}, upsert=True)
    await audit(user["tenant_id"], user["id"], "sheets.sync.toggle", "on" if on else "off")
    return {"enabled": on}


@router.post("/cron/sheets-sync")
async def cron_sheets_sync(request: Request):
    # Cron endpoints must ack 2xx immediately; enqueue/background the actual work.
    secret = os.environ.get("WEBHOOK_CRON_SECRET") or ""
    hdr = request.headers.get("Authorization", "")
    if not secret or not hdr.startswith("Bearer ") or not hmac.compare_digest(hdr[7:], secret):
        raise HTTPException(401, "Unauthorized")
    try:
        env = await request.json()
    except Exception:  # noqa: BLE001
        env = None
    if env is not None and not isinstance(env, dict):
        raise HTTPException(400, "Invalid body")
    run_key = request.headers.get("X-Webhook-Id") or (env or {}).get("run_id") or now_iso()
    if await db.cron_runs.find_one({"key": f"sheets:{run_key}"}):
        return {"accepted": True, "duplicate": True}
    await db.cron_runs.insert_one({"key": f"sheets:{run_key}", "at": now_iso()})
    tids = [c["tenant_id"] async for c in db.sheets_sync.find({"enabled": {"$ne": False}}, {"_id": 0, "tenant_id": 1})]
    if not tids and not await db.sheets_sync.find_one({}, {"_id": 1}):
        tids = [os.environ["DEFAULT_TENANT_ID"]]
        await db.sheets_sync.update_one({"tenant_id": tids[0]}, {"$setOnInsert": {"enabled": True}}, upsert=True)
    for tid in tids:
        _spawn(tid, "nightly")
    return {"accepted": True, "tenants": len(tids)}
