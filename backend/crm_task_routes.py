"""Iter 268 · CRM Tasks — staff-to-staff tasks with @mention assignment, due dates,
status updates, CSV/PDF export, and superadmin-only purge of exported completed tasks."""
import csv
import io
import re
from datetime import date, datetime, timedelta, timezone
from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from core import audit, db, decode_token, get_current_staff, get_current_user, new_id, now_iso

router = APIRouter(tags=["crm-tasks"])
STATUSES = ("open", "in_progress", "completed", "cancelled")
PURGE_AFTER_DAYS = 30
_IDX = False


async def get_actor(request: Request) -> dict:
    hdr = request.headers.get("Authorization", "")
    tok = hdr[7:] if hdr.startswith("Bearer ") else request.cookies.get("access_token")
    if not tok:
        raise HTTPException(401, "Not authenticated")
    try:
        kind = decode_token(tok).get("type")
    except Exception:  # noqa: BLE001
        raise HTTPException(401, "Invalid token")
    if kind == "staff":
        s = await get_current_staff(request)
        return {"kind": "field_staff", "id": s["id"], "name": s.get("name") or s.get("phone"),
                "tenant_id": s["tenant_id"], "role": "field_staff"}
    u = await get_current_user(request)
    return {"kind": "user", "id": u["id"], "name": u.get("name") or u.get("email"),
            "tenant_id": u["tenant_id"], "role": u.get("role")}


async def _ensure_idx():
    global _IDX
    if not _IDX:
        await db.crm_tasks.create_index([("tenant_id", 1), ("created_at", -1)])
        await db.crm_tasks.create_index([("tenant_id", 1), ("assignee_ids", 1)])
        _IDX = True


async def _people(tid: str) -> List[dict]:
    users = await db.users.find(
        {"tenant_id": tid, "deleted_at": None, "status": {"$ne": "inactive"},
         "role": {"$nin": ["customer", "partner", "govt", "gov"]}},
        {"_id": 0, "id": 1, "name": 1, "email": 1, "role": 1}).to_list(1000)
    staff = await db.field_staff.find({"tenant_id": tid, "status": {"$nin": ["inactive", "deleted"]}, "deleted_at": None},
                                      {"_id": 0, "id": 1, "name": 1, "phone": 1}).to_list(1000)
    return ([{"kind": "user", "id": u["id"], "name": u.get("name") or u["email"], "role": u.get("role")} for u in users]
            + [{"kind": "field_staff", "id": s["id"], "name": s.get("name") or s.get("phone"), "role": "field_staff"} for s in staff])


@router.get("/crm-tasks/people")
async def people(q: str = "", actor: dict = Depends(get_actor)):
    rows = await _people(actor["tenant_id"])
    if q:
        rows = [p for p in rows if q.lower() in (p["name"] or "").lower()]
    return rows[:50]


class TaskIn(BaseModel):
    text: str = Field(min_length=2, max_length=2000)
    assignee_ids: List[str] = Field(default_factory=list, max_length=20)
    due_date: Optional[str] = None
    priority: Literal["low", "normal", "high", "urgent"] = "normal"


def _valid_date(s: Optional[str], name: str = "due_date") -> Optional[str]:
    if not s:
        return None
    try:
        return date.fromisoformat(s[:10]).isoformat()
    except ValueError:
        raise HTTPException(422, f"{name} must be YYYY-MM-DD")


IST = timezone(timedelta(hours=5, minutes=30))


def _ist_start_utc(d: str) -> str:
    return datetime.combine(date.fromisoformat(d), datetime.min.time(), IST).astimezone(timezone.utc).isoformat()


async def _next_no(tid: str) -> str:
    c = await db.counters.find_one_and_update({"_id": f"crm_task:{tid}"}, {"$inc": {"seq": 1}},
                                              upsert=True, return_document=True)
    return f"TSK-{c['seq']:05d}"


async def _notify(tid: str, a: dict, task: dict, actor: dict, verb: str):
    if a["id"] == actor["id"]:
        return
    await db.notifications.insert_one({
        "id": new_id(), "tenant_id": tid, "recipient_type": "user" if a["kind"] == "user" else "staff",
        "recipient_id": a["id"], "kind": "crm_task", "subject": f"{verb} {task['task_no']}",
        "body": f"{actor['name']}: {task['text'][:140]}" + (f" · due {task['due_date']}" if task.get("due_date") else ""),
        "title": f"{verb} {task['task_no']}", "message": task["text"][:140],
        "crm_task_id": task["id"], "link": "/crm/tasks", "created_at": now_iso(), "read_at": None, "dismissed_at": None})


@router.post("/crm-tasks")
async def create_task(body: TaskIn, actor: dict = Depends(get_actor)):
    await _ensure_idx()
    tid = actor["tenant_id"]
    directory = {p["id"]: p for p in await _people(tid)}
    ids = list(dict.fromkeys(body.assignee_ids)) or [actor["id"]]
    bad = [i for i in ids if i not in directory]
    if bad:
        raise HTTPException(400, "One or more assignees are not active staff")
    assignees = [{k: directory[i][k] for k in ("kind", "id", "name")} for i in ids]
    now = now_iso()
    task = {"id": new_id(), "tenant_id": tid, "task_no": await _next_no(tid), "text": body.text.strip(),
            "assignees": assignees, "assignee_ids": ids, "due_date": _valid_date(body.due_date),
            "priority": body.priority, "status": "open",
            "created_by": {k: actor[k] for k in ("kind", "id", "name")}, "created_at": now, "updated_at": now,
            "completed_at": None, "exported_at": None,
            "history": [{"at": now, "by": actor["name"], "action": "created"}]}
    await db.crm_tasks.insert_one(dict(task))
    for a in assignees:
        await _notify(tid, a, task, actor, "New task")
    await audit(tid, actor["id"], "crm_task.create", task["id"], meta={"assignees": ids})
    return task


def _overdue(t: dict) -> bool:
    return bool(t.get("due_date")) and t["status"] in ("open", "in_progress") and t["due_date"] < date.today().isoformat()


def _can_delete(t: dict, actor: dict) -> bool:
    if actor["role"] != "superadmin" or t["status"] != "completed" or not t.get("completed_at") or not t.get("exported_at"):
        return False
    done = datetime.fromisoformat(t["completed_at"])
    return t["exported_at"] >= t["completed_at"] and datetime.now(timezone.utc) - done >= timedelta(days=PURGE_AFTER_DAYS)


def _query(actor: dict, scope: str, status: Optional[str], q: Optional[str], date_from: Optional[str], date_to: Optional[str]) -> dict:
    f: dict = {"tenant_id": actor["tenant_id"]}
    if scope == "mine":
        f["assignee_ids"] = actor["id"]
    elif scope == "created":
        f["created_by.id"] = actor["id"]
    if status == "overdue":
        f["status"] = {"$in": ["open", "in_progress"]}
        f["due_date"] = {"$lt": date.today().isoformat(), "$ne": None}
    elif status:
        f["status"] = status
    if q:
        rx = {"$regex": re.escape(q[:60]), "$options": "i"}
        f["$or"] = [{"text": rx}, {"task_no": rx}, {"assignees.name": rx}, {"created_by.name": rx}]
    if date_from or date_to:
        f["created_at"] = {}
        if date_from:
            f["created_at"]["$gte"] = _ist_start_utc(_valid_date(date_from, "date_from"))
        if date_to:
            nxt = (date.fromisoformat(_valid_date(date_to, "date_to")) + timedelta(days=1)).isoformat()
            f["created_at"]["$lt"] = _ist_start_utc(nxt)
    return f


@router.get("/crm-tasks")
async def list_tasks(scope: Literal["mine", "all", "created"] = "mine", status: Optional[str] = None,
                     q: Optional[str] = None, date_from: Optional[str] = None, date_to: Optional[str] = None,
                     limit: int = 200, actor: dict = Depends(get_actor)):
    await _ensure_idx()
    rows = await db.crm_tasks.find(_query(actor, scope, status, q, date_from, date_to), {"_id": 0}) \
        .sort("created_at", -1).to_list(max(1, min(limit, 500)))
    base = {"tenant_id": actor["tenant_id"], "assignee_ids": actor["id"]}
    counts = {"mine_open": await db.crm_tasks.count_documents({**base, "status": {"$in": ["open", "in_progress"]}}),
              "mine_overdue": await db.crm_tasks.count_documents({**base, "status": {"$in": ["open", "in_progress"]},
                                                                   "due_date": {"$lt": date.today().isoformat(), "$ne": None}})}
    for t in rows:
        t["overdue"] = _overdue(t)
        t["can_delete"] = _can_delete(t, actor)
        t["can_update"] = actor["id"] in t["assignee_ids"] or actor["id"] == t["created_by"]["id"] \
            or actor["role"] in ("superadmin", "admin", "manager")
    return {"tasks": rows, "counts": counts}


@router.get("/crm-tasks/my-tickets")
async def my_tickets(actor: dict = Depends(get_actor)):
    return await db.tickets.find({"tenant_id": actor["tenant_id"], "assigned_to": actor["id"]},
                                 {"_id": 0, "id": 1, "ticket_no": 1, "issue": 1, "status": 1, "priority": 1,
                                  "customer_name": 1, "created_at": 1, "due_date": 1}).sort("created_at", -1).to_list(200)


class TaskPatch(BaseModel):
    status: Optional[Literal["open", "in_progress", "completed", "cancelled"]] = None
    due_date: Optional[str] = None
    note: Optional[str] = Field(default=None, max_length=500)


@router.patch("/crm-tasks/{task_id}")
async def update_task(task_id: str, body: TaskPatch, actor: dict = Depends(get_actor)):
    t = await db.crm_tasks.find_one({"id": task_id, "tenant_id": actor["tenant_id"]}, {"_id": 0})
    if not t:
        raise HTTPException(404, "Task not found")
    if not (actor["id"] in t["assignee_ids"] or actor["id"] == t["created_by"]["id"]
            or actor["role"] in ("superadmin", "admin", "manager")):
        raise HTTPException(403, "Only assignees, the creator or a manager can update this task")
    now = now_iso()
    upd: dict = {"updated_at": now}
    hist = {"at": now, "by": actor["name"]}
    if body.status and body.status != t["status"]:
        upd["status"] = body.status
        upd["completed_at"] = now if body.status == "completed" else None
        hist["action"] = f"status → {body.status}"
    if body.due_date is not None:
        upd["due_date"] = _valid_date(body.due_date)
        hist["action"] = (hist.get("action", "") + f" due → {upd['due_date'] or 'none'}").strip()
    if body.note:
        hist["note"] = body.note
    hist.setdefault("action", "note")
    r = await db.crm_tasks.find_one_and_update({"id": task_id}, {"$set": upd, "$push": {"history": hist}},
                                               return_document=True, projection={"_id": 0})
    if body.status and body.status != t["status"] and t["created_by"]["id"] != actor["id"]:
        await _notify(actor["tenant_id"], t["created_by"], r, actor, f"Task {body.status.replace('_', ' ')}:")
    await audit(actor["tenant_id"], actor["id"], "crm_task.update", task_id, meta={k: v for k, v in upd.items() if k != "updated_at"})
    return r


async def _export_rows(actor, scope, status, q, date_from, date_to):
    rows = await db.crm_tasks.find(_query(actor, scope, status, q, date_from, date_to), {"_id": 0}) \
        .sort("created_at", -1).to_list(5000)
    if rows:
        await db.crm_tasks.update_many({"id": {"$in": [r["id"] for r in rows]}}, {"$set": {"exported_at": now_iso()}})
    return rows


def _row(t: dict) -> list:
    return [t["task_no"], t["created_at"][:10], t["text"], ", ".join(a["name"] or "" for a in t["assignees"]),
            t["created_by"]["name"], t.get("due_date") or "", t["priority"], t["status"] + (" (overdue)" if _overdue(t) else ""),
            (t.get("completed_at") or "")[:10]]


HEAD = ["Task #", "Created", "Task", "Assigned to", "Created by", "Due", "Priority", "Status", "Completed"]


@router.get("/crm-tasks/export.csv")
async def export_csv(scope: Literal["mine", "all", "created"] = "all", status: Optional[str] = None, q: Optional[str] = None,
                     date_from: Optional[str] = None, date_to: Optional[str] = None, actor: dict = Depends(get_actor)):
    rows = await _export_rows(actor, scope, status, q, date_from, date_to)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([f"Rescigo CRM Tasks · {scope} · {status or 'all statuses'} · generated {now_iso()[:16]} by {actor['name']}"])
    w.writerow(HEAD)
    for t in rows:
        w.writerow(_row(t))
    await audit(actor["tenant_id"], actor["id"], "crm_task.export", "", meta={"format": "csv", "count": len(rows)})
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": f'attachment; filename="crm-tasks_{date.today()}.csv"'})


@router.get("/crm-tasks/export.pdf")
async def export_pdf(scope: Literal["mine", "all", "created"] = "all", status: Optional[str] = None, q: Optional[str] = None,
                     date_from: Optional[str] = None, date_to: Optional[str] = None, actor: dict = Depends(get_actor)):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    rows = await _export_rows(actor, scope, status, q, date_from, date_to)
    ss = getSampleStyleSheet()
    cell = ss["BodyText"].clone("c", fontSize=7, leading=9)
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=24, rightMargin=24, topMargin=24, bottomMargin=24)
    by = {s: sum(1 for r in rows if r["status"] == s) for s in STATUSES}
    data = [HEAD] + [[Paragraph(str(c).replace("&", "&amp;").replace("<", "&lt;"), cell) for c in _row(t)] for t in rows]
    tbl = Table(data, colWidths=[50, 50, 250, 110, 80, 55, 45, 70, 55], repeatRows=1)
    tbl.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#DC2626")), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                             ("FONTSIZE", (0, 0), (-1, 0), 8), ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#E5E2D9")),
                             ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    doc.build([Paragraph("Rescigo · CRM Tasks", ss["Title"]),
               Paragraph(f"Scope: {scope} · Status: {status or 'all'} · {len(rows)} tasks · "
                         + " · ".join(f"{k.replace('_', ' ')} {v}" for k, v in by.items())
                         + f" · generated {now_iso()[:16]} UTC by {actor['name']}", ss["Normal"]),
               Spacer(1, 8), tbl])
    await audit(actor["tenant_id"], actor["id"], "crm_task.export", "", meta={"format": "pdf", "count": len(rows)})
    return StreamingResponse(iter([buf.getvalue()]), media_type="application/pdf",
                             headers={"Content-Disposition": f'attachment; filename="crm-tasks_{date.today()}.pdf"'})


@router.delete("/crm-tasks/{task_id}")
async def delete_task(task_id: str, actor: dict = Depends(get_actor)):
    if actor["role"] != "superadmin":
        raise HTTPException(403, "Only superadmin can delete tasks")
    t = await db.crm_tasks.find_one({"id": task_id, "tenant_id": actor["tenant_id"]}, {"_id": 0})
    if not t:
        raise HTTPException(404, "Task not found")
    if not _can_delete(t, actor):
        raise HTTPException(400, f"Only completed tasks older than {PURGE_AFTER_DAYS} days that were downloaded (CSV/PDF) after completion can be deleted")
    await db.crm_tasks.delete_one({"id": task_id})
    await db.notifications.delete_many({"tenant_id": actor["tenant_id"], "crm_task_id": task_id})
    await audit(actor["tenant_id"], actor["id"], "crm_task.delete", task_id, meta={"task_no": t["task_no"]})
    return {"ok": True}
