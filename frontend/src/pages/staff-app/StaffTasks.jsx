import React, { useEffect, useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import {
  MapPin, Phone, Truck, CheckCircle, Package, Lock, Lightning, Clock,
  ArrowRight, House, CalendarBlank, CalendarCheck, MapTrifold, ListBullets,
  SkipForward, X, ArrowClockwise, ClipboardText, ListChecks, Warning, NavigationArrow, Check,
} from "@phosphor-icons/react";
import { toast } from "sonner";
import { staffApi, formatStaffErr } from "../../lib/staffApi";
import TaskMap from "./TaskMap";

const PRIORITY_STYLE = {
  NORMAL: "bg-[#DCE6F7] text-[#081F4D]",
  HIGH: "bg-[#F9E4B7] text-[#7A5A11]",
  URGENT: "bg-[#F4C7B9] text-[#7A2E18]",
  EMERGENCY: "bg-[#F4C7B9] text-[#7A2E18]",
};

// Iter 80 — mirror backend UTC date (staff_app_routes.py:459) so
// tasks scheduled for "today" land in the Today bucket regardless of
// the phone's local timezone offset.
const todayIso = () => new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });

// Human-friendly upcoming date label ("Tomorrow", "Sat 8 Feb", …).
const fmtUpcoming = (d) => {
  if (!d) return "";
  try {
    const [y, m, day] = d.split("-").map(Number);
    const dt = new Date(Date.UTC(y, m - 1, day));
    const t = new Date();
    const tUtc = new Date(Date.UTC(t.getUTCFullYear(), t.getUTCMonth(), t.getUTCDate()));
    const diffDays = Math.round((dt - tUtc) / 86400000);
    if (diffDays === 1) return "Tomorrow";
    if (diffDays > 1 && diffDays < 7) {
      return dt.toLocaleDateString(undefined, { weekday: "short", timeZone: "UTC" });
    }
    return dt.toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short", timeZone: "UTC" });
  } catch (_) { return d; }
};

const Pill = ({ count, tone = "muted" }) => {
  const cls = {
    warn: "bg-[#F4C7B9] text-[#7A2E18]",
    ok: "bg-[#DCE6F7] text-[#081F4D]",
    info: "bg-[#DDE7F1] text-[#1F3A57]",
    muted: "bg-[#EEEBE2] text-[#5C5A55]",
  }[tone];
  return (
    <span className={`ml-1 inline-flex items-center justify-center min-w-[18px] h-[16px] px-1 rounded-full text-[10px] font-bold ${cls}`}>
      {count}
    </span>
  );
};

export default function StaffTasks() {
  const nav = useNavigate();
  const [tasks, setTasks] = useState([]);
  const [loading, setLoading] = useState(true);
  const [skipFor, setSkipFor] = useState(null);   // task being skipped
  // Iter 122 — list ↔ map view toggle. Persist across mounts so a
  // staff who prefers the map doesn't have to re-select every visit.
  const [view, setView] = useState(() =>
    localStorage.getItem("rescigo.staff_tasks_view") || "list"
  );
  const routeKey = `rescigo_task_route_${new Date(Date.now() + 5.5 * 3600e3).toISOString().slice(0, 10)}`;
  const [routeOrder, setRouteOrder] = useState(() => {
    try { return JSON.parse(localStorage.getItem(routeKey) || "null"); } catch { return null; }
  });
  const saveRouteOrder = (ids) => {
    setRouteOrder(ids);
    if (ids) localStorage.setItem(routeKey, JSON.stringify(ids)); else localStorage.removeItem(routeKey);
  };
  const setViewPersist = (v) => {
    setView(v);
    localStorage.setItem("rescigo.staff_tasks_view", v);
  };

  const load = () => {
    setLoading(true);
    staffApi.get("/staff-app/tasks")
      .then((r) => setTasks(r.data))
      .finally(() => setLoading(false));
  };
  useEffect(() => { load(); }, []);

  const reopen = async (t) => {
    try {
      await staffApi.post(`/staff-app/tasks/${t.id}/reopen`);
      toast.success("Task reopened");
      load();
    } catch (e) { toast.error(formatStaffErr(e)); }
  };

  const iso = todayIso();
  const [fType, setFType] = useState("all");
  const [fStatus, setFStatus] = useState("all");
  const [fWhen, setFWhen] = useState("all");
  const allTasks = tasks;
  const pass = (t) => (fType === "all" || (fType === "drop") === (t.sr_service_category_type === "drop"))
    && (fStatus === "all" || (fStatus === "overdue" ? t.is_backlog : fStatus === "skipped" ? t.status === "skipped" : t.status === fStatus))
    && (fWhen === "all" || (fWhen === "today" ? (t.date === iso || t.is_backlog) : (t.date && t.date > iso)));
  const isOpen = (t) => (t.status === "pending" || t.status === "in_progress") && pass(t);
  const isSkipped = (t) => t.status === "skipped";

  // Iter 80 — three time-based buckets so field staff can eyeball
  // what needs clearing today vs later.
  const backlog = tasks.filter((t) => t.is_backlog && isOpen(t));
  const todayTasks = tasks.filter((t) => !t.is_backlog && (t.date === iso) && isOpen(t));
  const upcoming = tasks.filter((t) => !t.is_backlog && t.date && t.date > iso && isOpen(t));
  const current = todayTasks.find((t) => t.is_current);
  const orderIdx = new Map((routeOrder || []).map((id, i) => [id, i]));
  const todayQueue = todayTasks.filter((t) => !current || t.id !== current.id)
    .sort((a, b) => (orderIdx.get(a.id) ?? 1e6) - (orderIdx.get(b.id) ?? 1e6));
  // Iter 185 — skipped bucket (later_service / wrong_address) — tap to reopen.
  const skipped = tasks.filter((t) => isSkipped(t) && (fStatus === "all" || fStatus === "skipped"));
  const done = tasks.filter(
    (t) => !t.is_backlog && (t.status === "completed" || t.status === "missed") && pass(t),
  );
  const kpi = {
    all: allTasks.filter((t) => t.status === "pending" || t.status === "in_progress").length,
    pending: allTasks.filter((t) => t.status === "pending").length,
    in_progress: allTasks.filter((t) => t.status === "in_progress").length,
    overdue: allTasks.filter((t) => t.is_backlog && (t.status === "pending" || t.status === "in_progress")).length,
  };
  // Iter 193 — aggregate pending bag deliveries across all tasks assigned
  // to this staff so we can surface a top banner.
  const pendingDeliveries = useMemo(() => {
    const seen = new Set();
    return tasks
      .filter((t) => t.pending_bag_delivery)
      .filter((t) => {
        const id = t.pending_bag_delivery.id;
        if (seen.has(id)) return false;
        seen.add(id); return true;
      })
      .map((t) => ({
        ...t.pending_bag_delivery,
        customer_name: t.customer?.name || t.customer_name || "Customer",
      }));
  }, [tasks]);

  return (
    <div className="space-y-5" data-testid="staff-tasks">
      <div className="-mx-4 -mt-4 px-4 pt-4 pb-14 bg-[#0B2B66] text-white">
        <h1 className="font-heading text-[22px]">Tasks <span className="text-white/70 text-base font-normal">(Task Management)</span></h1>
        <div className="text-[13px] text-white/75">Manage your assigned work · today {todayTasks.length} stop{todayTasks.length === 1 ? "" : "s"}</div>
      </div>
      <div className="-mt-12 bg-white rounded-2xl shadow-[0_8px_24px_rgba(11,43,102,0.12)] p-3 space-y-3" data-testid="staff-tasks-head">
        <div className="grid grid-cols-4 gap-2" data-testid="staff-task-kpis">
          {[["all", "All", ClipboardText, "#0B2B66", "#EEF3FB"], ["pending", "Assigned", ListChecks, "#0B2B66", "#F2F6FC"],
            ["in_progress", "In Progress", Clock, "#B45309", "#FFF7E6"], ["overdue", "Overdue", Warning, "#E11D2A", "#FDECEC"]].map(([k, l, I, fg, bg]) => (
            <button key={k} onClick={() => setFStatus(k === "all" ? "all" : k)} data-testid={`staff-kpi-${k}`}
              className={`rounded-xl py-2 flex flex-col items-center transition-transform active:scale-95 ${fStatus === k || (k === "all" && fStatus === "all") ? "ring-2 ring-offset-1" : ""}`}
              style={{ background: bg, color: fg, "--tw-ring-color": fg }}>
              <I size={18} weight="duotone"/><span className="text-[11px] text-[#4B4A46] mt-0.5">{l}</span>
              <span className="font-heading text-2xl leading-none" data-testid={`staff-kpi-${k}-value`}>{kpi[k]}</span>
            </button>))}
        </div>
        <div className="grid grid-cols-2 gap-2" data-testid="staff-tasks-view-toggle">
          <button onClick={() => setViewPersist("list")} data-testid="staff-tasks-view-list"
            className={`h-11 rounded-xl inline-flex items-center justify-center gap-2 text-[14px] font-semibold transition-colors ${view === "list" ? "bg-[#E11D2A] text-white" : "border border-[#E5E2D9] text-[#0B2B66]"}`}>
            <ListBullets size={17} weight="bold"/>Task List
          </button>
          <button onClick={() => setViewPersist("map")} data-testid="staff-tasks-view-map"
            className={`h-11 rounded-xl inline-flex items-center justify-center gap-2 text-[14px] font-semibold transition-colors ${view === "map" ? "bg-[#E11D2A] text-white" : "border border-[#E5E2D9] text-[#0B2B66]"}`}>
            <MapTrifold size={17} weight="bold"/>Map View
          </button>
        </div>
        <div className="grid grid-cols-3 gap-2 [&_select]:h-10 [&_select]:rounded-xl [&_select]:border [&_select]:border-[#E5E2D9] [&_select]:px-2 [&_select]:text-[13px] [&_select]:bg-white">
          <select value={fType} onChange={(e) => setFType(e.target.value)} data-testid="staff-filter-type">
            <option value="all">All Types</option><option value="home">Home pickup</option><option value="drop">Drop</option>
          </select>
          <select value={fStatus} onChange={(e) => setFStatus(e.target.value)} data-testid="staff-filter-status">
            <option value="all">All Status</option><option value="pending">Assigned</option><option value="in_progress">In progress</option>
            <option value="overdue">Overdue</option><option value="skipped">Skipped</option><option value="completed">Completed</option>
          </select>
          <select value={fWhen} onChange={(e) => setFWhen(e.target.value)} data-testid="staff-filter-when">
            <option value="all">All dates</option><option value="today">Today</option><option value="upcoming">Upcoming</option>
          </select>
        </div>
      </div>

      {/* Iter 193 — Top banner listing every pending bag delivery for
           this staff+day. Tap to jump to that delivery job. */}
      {pendingDeliveries.length > 0 && (
        <div className="bg-[#F9EDE7] border border-[#C25D38] rounded-md p-3"
              data-testid="staff-tasks-pending-deliveries-banner">
          <div className="flex items-center gap-2 mb-1.5">
            <Package size={14} weight="fill" className="text-[#7A2E18]"/>
            <div className="text-[11px] uppercase tracking-[0.16em] font-semibold text-[#7A2E18]">
              Bag delivery pending — assigned to you
            </div>
            <span className="ml-auto text-[10px] font-mono px-1.5 py-0.5 rounded-full bg-white text-[#7A2E18] border border-[#F4C7B9]">
              {pendingDeliveries.length}
            </span>
          </div>
          <div className="space-y-1">
            {pendingDeliveries.map(d => (
              <Link key={d.id}
                     to={`/staff-app/deliveries?open=${d.id}`}
                     data-testid={`staff-tasks-pending-delivery-${d.id}`}
                     className="flex items-center gap-2 text-[12px] bg-white rounded px-2 py-1.5 border border-[#F4C7B9] hover:border-[#C25D38]">
                <div className="flex-1 min-w-0">
                  <div className="font-semibold text-[#1A1A1A] truncate">
                    {d.customer_name}
                    {d.challan_no && (
                      <span className="ml-2 text-[10px] font-mono text-[#8A8780]">
                        {d.challan_no}
                      </span>
                    )}
                  </div>
                  <div className="text-[10px] text-[#7A2E18]">
                    {d.bag_count != null ? `${d.bag_count} bag${d.bag_count !== 1 ? "s" : ""}` : "—"}
                    {d.status && ` · ${d.status.replace(/_/g, " ")}`}
                  </div>
                </div>
                <span className="text-[11px] font-semibold text-[#7A2E18]">
                  Deliver →
                </span>
              </Link>
            ))}
          </div>
        </div>
      )}

      {view === "map" && !loading && (
        <TaskMap tasks={tasks.filter(pass)} onOpenTask={(t) => nav(`/staff-app/tasks/${t.id}`)}
                 routeOrder={routeOrder} onRouteOrder={saveRouteOrder}/>
      )}

      {view === "list" && loading && <div className="text-xs text-[#8A8780]">Loading…</div>}
      {view === "list" && !loading && tasks.length === 0 && (
        <div className="bg-white border border-[#E5E2D9] rounded-lg p-8 text-center" data-testid="staff-no-tasks">
          <Truck size={30} className="inline-block mb-3 opacity-40" />
          <div className="text-sm text-[#5C5A55]">No tasks assigned today</div>
          <div className="text-xs text-[#8A8780] mt-1">
            Your supervisor will assign your route shortly.
          </div>
        </div>
      )}

      {view === "list" && backlog.length > 0 && (
        <section data-testid="staff-backlog-tasks">
          <div className="text-[11px] uppercase tracking-[0.2em] text-[#7A2E18] font-semibold mb-2 inline-flex items-center gap-1.5">
            <Clock size={12} weight="fill" />
            Backlog
            <Pill count={backlog.length} tone="warn" />
            <span className="ml-1 normal-case tracking-normal text-[10px] text-[#7A2E18]/80 font-normal">
              pending from earlier days
            </span>
          </div>
          <div className="space-y-2">
            {backlog.map((t) => <Card key={t.id} t={t} backlog onSkip={setSkipFor} />)}
          </div>
        </section>
      )}

      {view === "list" && (current || todayQueue.length > 0) && (
        <section data-testid="staff-today-tasks">
          <div className="text-[11px] uppercase tracking-[0.2em] text-[#0B2B66] font-semibold mb-2 inline-flex items-center gap-1.5">
            <CalendarCheck size={12} weight="fill" />
            Today
            <Pill count={todayTasks.length} tone="ok" />
          </div>
          {routeOrder?.length > 0 && (
            <div className="mb-2 flex items-center gap-2 rounded-md bg-[#FFF1E6] border border-[#FCD3B0] px-3 py-1.5 text-[11px] text-[#9A4A0B]" data-testid="staff-route-order-banner">
              Sorted by optimised route
              <button onClick={() => saveRouteOrder(null)} className="ml-auto font-semibold underline" data-testid="staff-route-order-reset">Original order</button>
            </div>
          )}
          {current && (
            <div className="mb-2" data-testid="staff-current-task">
              <div className="text-[10px] uppercase tracking-[0.2em] text-[#0B2B66] mb-1 inline-flex items-center gap-1">
                <Lightning size={10} weight="fill" />Current job
              </div>
              <Card t={current} primary onSkip={setSkipFor} />
            </div>
          )}
          {todayQueue.length > 0 && (
            <div className="space-y-2">
              {todayQueue.map((t) => <Card key={t.id} t={t} locked onSkip={setSkipFor} />)}
            </div>
          )}
        </section>
      )}

      {/* Iter 185 — Skipped bucket. Tap Reopen to move back to pending. */}
      {view === "list" && skipped.length > 0 && (
        <section data-testid="staff-skipped-tasks">
          <div className="text-[11px] uppercase tracking-[0.2em] text-[#7A5A11] font-semibold mb-2 inline-flex items-center gap-1.5">
            <SkipForward size={12} weight="fill" />
            Skipped
            <Pill count={skipped.length} tone="warn" />
            <span className="ml-1 normal-case tracking-normal text-[10px] text-[#7A5A11]/80 font-normal">
              tap "Reopen" to try again
            </span>
          </div>
          <div className="space-y-2">
            {skipped.map((t) => <Card key={t.id} t={t} skipped onReopen={reopen} />)}
          </div>
        </section>
      )}

      {view === "list" && upcoming.length > 0 && (
        <section data-testid="staff-upcoming-tasks">
          <div className="text-[11px] uppercase tracking-[0.2em] text-[#1F3A57] font-semibold mb-2 inline-flex items-center gap-1.5">
            <CalendarBlank size={12} weight="fill" />
            Upcoming
            <Pill count={upcoming.length} tone="info" />
            <span className="ml-1 normal-case tracking-normal text-[10px] text-[#1F3A57]/80 font-normal">
              scheduled for later
            </span>
          </div>
          <div className="space-y-2">
            {upcoming.map((t) => <Card key={t.id} t={t} locked upcoming />)}
          </div>
        </section>
      )}

      {view === "list" && done.length > 0 && (
        <section data-testid="staff-done-tasks">
          <div className="text-[11px] uppercase tracking-[0.2em] text-[#5C5A55] mb-2 inline-flex items-center gap-1.5">
            Completed
            <Pill count={done.length} tone="muted" />
          </div>
          <div className="space-y-2">
            {done.map((t) => <Card key={t.id} t={t} muted />)}
          </div>
        </section>
      )}

      {skipFor && (
        <SkipModal task={skipFor}
                    onClose={() => setSkipFor(null)}
                    onDone={() => { setSkipFor(null); load(); }}/>
      )}
    </div>
  );
}

const STATE = (t, backlog, skipped) => (
  skipped ? ["Skipped", "#B45309", "#FFF7E6", "#F5C518"]
    : backlog ? ["Overdue", "#E11D2A", "#FDECEC", "#E11D2A"]
      : t.status === "in_progress" ? ["In progress", "#6D28D9", "#F1EAFE", "#7C3AED"]
        : t.status === "completed" ? ["Completed", "#166534", "#E7F6EC", "#22A05B"]
          : t.navigation_started_at ? ["On the way", "#0B2B66", "#EEF3FB", "#0B2B66"]
            : ["Assigned", "#0B2B66", "#EEF3FB", "#0B2B66"]);

const Card = ({ t, primary, locked, muted, backlog, upcoming, skipped, onSkip, onReopen }) => {
  const nav = useNavigate();
  const c = t.customer || {};
  const isLocked = locked && t.locked;
  const [label, fg, bg, edge] = STATE(t, backlog, skipped);
  const [going, setGoing] = useState(false);
  const stop = (e) => { e.preventDefault(); e.stopPropagation(); };
  const dest = t.latitude != null ? `${t.latitude},${t.longitude}` : encodeURIComponent(c.address || "");
  const openMaps = () => window.open(`https://www.google.com/maps/dir/?api=1&destination=${dest}`, "_blank");
  const acceptGo = async (e) => {
    stop(e); setGoing(true);
    try { await staffApi.post(`/staff-app/tasks/${t.id}/navigation-started`); toast.success("Accepted — customer notified you're on the way"); nav(`/staff-app/tasks/${t.id}`); }
    catch (err) { toast.error(formatStaffErr(err)); } finally { setGoing(false); }
  };
  const open = t.status === "pending" || t.status === "in_progress";
  const Inner = (
    <div className={`block rounded-2xl p-3.5 border-l-4 transition-shadow ${primary ? "shadow-md" : "shadow-sm"} ${isLocked ? "opacity-80" : ""} ${muted ? "opacity-75" : ""}`}
      style={{ background: backlog ? "#FFF7F7" : "white", borderLeftColor: edge, borderTop: "1px solid #EEEAE2", borderRight: "1px solid #EEEAE2", borderBottom: "1px solid #EEEAE2" }}>
      <div className="flex items-start gap-3">
        <div className="w-12 h-12 rounded-xl grid place-items-center shrink-0" style={{ background: bg, color: fg }}>
          {isLocked ? <Lock size={20} weight="fill"/> : t.status === "completed" ? <CheckCircle size={22} weight="fill"/>
            : t.sr_service_category_type === "drop" ? <Truck size={22} weight="duotone"/> : <Package size={22} weight="duotone"/>}
        </div>
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-1.5 text-[11px] text-[#6B6A66]">
            <span className="font-mono">{t.service_request_no || `#${t.sequence ?? "—"}`}</span>
            <span>·</span><span>{t.sr_service_category_type === "drop" ? "Drop" : "Waste Collection"}</span>
            <span className="ml-auto px-2 py-0.5 rounded-md text-[11px] font-semibold" style={{ background: bg, color: fg }} data-testid={`task-state-${t.id}`}>{label}</span>
          </div>
          <div className={`mt-0.5 truncate font-heading ${primary ? "text-[18px]" : "text-[16px]"} text-[#0B2B66]`}>{c.name || "Unknown"}</div>
          {c.address && <div className="text-[12px] text-[#5C5A55] truncate flex items-center gap-1"><MapPin size={12}/>{c.landmark ? `${c.landmark} · ` : ""}{c.address}</div>}
          {c.phone && !isLocked && <div className="text-[12px] text-[#0B2B66] font-mono flex items-center gap-1 mt-0.5"><Phone size={12} weight="fill"/>{c.phone}</div>}
          <div className="flex flex-wrap gap-1 mt-1">
            {t.sr_priority && t.sr_priority !== "NORMAL" && <span className={`px-1.5 py-0.5 text-[10px] rounded font-semibold ${PRIORITY_STYLE[t.sr_priority] || "bg-[#E5E2D9]"}`}>{t.sr_priority}</span>}
            {t.sr_package_name && <span className="text-[10px] px-1.5 py-0.5 rounded bg-[#F4F3EF] text-[#4B4A46]">{t.sr_package_name}</span>}
            {t.bags_count > 0 && <span className="text-[10px] px-1.5 py-0.5 rounded bg-[#E7F6EC] text-[#166534] font-semibold">{t.bags_count} bag{t.bags_count > 1 ? "s" : ""}</span>}
            {(backlog || upcoming) && t.date && <span className="text-[10px] px-1.5 py-0.5 rounded bg-[#F4F3EF] inline-flex items-center gap-0.5"><CalendarBlank size={10}/>{upcoming ? fmtUpcoming(t.date) : t.date}</span>}
            {(t.primary_waste_names || []).slice(0, 3).map((n) => <span key={n} className="text-[10px] px-1.5 py-0.5 rounded-full bg-[#F9F0D6] text-[#7A5A11]" data-testid={`task-primary-waste-${t.id}`}>{n}</span>)}
          </div>
          {t.pending_bag_delivery && (
            <button type="button" onClick={(e) => { stop(e); nav(`/staff-app/deliveries?open=${t.pending_bag_delivery.id}`); }} data-testid={`task-pending-delivery-${t.id}`}
              className="mt-2 w-full text-left text-[11px] font-semibold text-[#7A2E18] bg-[#F9EDE7] border border-[#C25D38] rounded-lg px-2 py-1.5 inline-flex items-center gap-1.5">
              <Package size={12} weight="fill"/>Bag delivery pending — <span className="underline">Deliver first</span>
            </button>
          )}
          {skipped && t.skip_reason && (
            <div className="mt-2 rounded-lg bg-[#FFF7E6] border border-[#F5C518] px-2 py-1.5 text-[11px]" data-testid={`task-skip-reason-${t.id}`}>
              <span className="font-semibold text-[#7A5A11]">Skipped · {t.skip_reason.replace(/_/g, " ")}</span>
              {t.skip_notes && <span className="text-[#5C5A55] italic"> "{t.skip_notes}"</span>}
              {(c.address || t.latitude != null) && <div className="text-[#5C5A55] mt-0.5 flex items-center gap-1" data-testid={`task-skip-location-${t.id}`}><MapPin size={11}/>{c.address || `${t.latitude?.toFixed(5)}, ${t.longitude?.toFixed(5)}`}</div>}
            </div>
          )}
          {muted && t.completed_at && (
            <div className="text-[11px] text-[#8A8780] mt-1 inline-flex items-center gap-1"><Clock size={11}/>Completed {new Date(t.completed_at).toLocaleTimeString()}
              {t.draft_invoice_no && <span className="text-[#166534] font-mono ml-1">· {t.draft_invoice_no}</span>}</div>
          )}
        </div>
      </div>
      {open && !muted && !skipped && (
        <div className="mt-3 grid grid-cols-[1fr_1fr_1.3fr] gap-2">
          <a href={c.phone && !isLocked ? `tel:${c.phone}` : undefined} onClick={(e) => { e.stopPropagation(); if (!c.phone || isLocked) e.preventDefault(); }} data-testid={`task-call-${t.id}`}
            className="h-10 rounded-xl border border-[#D6D3CB] text-[13px] font-semibold text-[#0B2B66] inline-flex items-center justify-center gap-1.5"><Phone size={15}/>Call</a>
          <button type="button" onClick={(e) => { stop(e); openMaps(); }} data-testid={`task-navigate-${t.id}`}
            className="h-10 rounded-xl border border-[#D6D3CB] text-[13px] font-semibold text-[#0B2B66] inline-flex items-center justify-center gap-1.5"><NavigationArrow size={15}/>Navigate</button>
          {t.navigation_started_at || t.status === "in_progress" ? (
            <button type="button" onClick={(e) => { stop(e); nav(`/staff-app/tasks/${t.id}`); }} data-testid={`task-open-${t.id}`}
              className="h-10 rounded-xl bg-[#0B2B66] text-white text-[13px] font-semibold inline-flex items-center justify-center gap-1.5">Continue<ArrowRight size={14}/></button>
          ) : (
            <button type="button" disabled={isLocked || going || upcoming} onClick={acceptGo} data-testid={`task-accept-${t.id}`}
              className="h-10 rounded-xl bg-[#E11D2A] text-white text-[13px] font-semibold inline-flex items-center justify-center gap-1.5 disabled:opacity-40"><Check size={15} weight="bold"/>{going ? "…" : "Accept & Go"}</button>
          )}
        </div>
      )}
      {(!skipped && !muted && onSkip && !isLocked && open) && (
        <button type="button" onClick={(e) => { stop(e); onSkip(t); }} data-testid={`task-skip-${t.id}`}
          className="mt-2 w-full h-9 rounded-xl text-[12px] font-semibold text-[#7A5A11] border border-[#F5C518] bg-[#FFF7E6] inline-flex items-center justify-center gap-1"><SkipForward size={13} weight="fill"/>Skip this stop</button>
      )}
      {skipped && onReopen && (
        <button type="button" onClick={(e) => { stop(e); onReopen(t); }} data-testid={`task-reopen-${t.id}`}
          className="mt-2 w-full h-9 rounded-xl text-[12px] font-semibold text-[#0B2B66] border border-[#BFD3F5] bg-[#EEF3FB] inline-flex items-center justify-center gap-1"><ArrowClockwise size={13} weight="fill"/>Reopen</button>
      )}
    </div>
  );
  if (isLocked) return <div data-testid={`staff-task-${t.id}`} className="cursor-not-allowed">{Inner}</div>;
  return <Link to={`/staff-app/tasks/${t.id}`} data-testid={`staff-task-${t.id}`}>{Inner}</Link>;
};

// Iter 185 — Skip a task with a reason. `later_service` / `wrong_address`
// keep the task in the list under Skipped (reopen-able); other reasons
// cancel the underlying SR.
const SKIP_OPTIONS = [
  { value: "customer_unavailable", label: "Customer unavailable (keep in list)", cancels: false },
  { value: "customer_reschedule",  label: "Customer requested rescheduling (keep in list)", cancels: false },
  { value: "waste_not_ready",      label: "Waste not ready (keep in list)", cancels: false },
  { value: "wrong_address",        label: "Incorrect address (keep in list)", cancels: false },
  { value: "access_restricted",    label: "Access restricted (keep in list)", cancels: false },
  { value: "customer_refused",     label: "Customer refused collection (keep in list)", cancels: false },
  { value: "vehicle_breakdown",    label: "Vehicle breakdown (keep in list)", cancels: false },
  { value: "operational_issue",    label: "Operational issue (keep in list)", cancels: false },
  { value: "later_service",        label: "Come back later (keep in list)", cancels: false },
  { value: "no_customer",          label: "No customer / no response — cancel SR", cancels: true },
  { value: "gate_closed",          label: "Gate closed / locked — cancel SR", cancels: true },
  { value: "no_pickup",            label: "Nothing to pick up — cancel SR", cancels: true },
  { value: "no_service_till",      label: "No service till date (customer travelling)", cancels: true, needsDate: true },
  { value: "other",                label: "Other (remarks required)", cancels: false, needsNotes: true },
];

const SkipModal = ({ task, onClose, onDone }) => {
  const [reason, setReason] = useState("");
  const [notes, setNotes] = useState("");
  const [snooze, setSnooze] = useState("");
  const [busy, setBusy] = useState(false);
  const opt = SKIP_OPTIONS.find(o => o.value === reason);

  const submit = async () => {
    if (!reason) { toast.error("Pick a reason"); return; }
    if (opt?.needsDate && !snooze) { toast.error("Pick the resume date"); return; }
    if (opt?.needsNotes && notes.trim().length < 3) { toast.error("Please add remarks"); return; }
    setBusy(true);
    try {
      await staffApi.post(`/staff-app/tasks/${task.id}/skip`, {
        reason, notes: notes || null, snooze_until: opt?.needsDate ? snooze : null,
      });
      toast.success(opt?.cancels ? "Task cancelled" : "Task skipped — reopen anytime");
      onDone();
    } catch (e) { toast.error(formatStaffErr(e)); }
    setBusy(false);
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/50 flex items-end sm:items-center justify-center p-3"
         onClick={onClose} data-testid="staff-skip-modal">
      <div className="bg-white rounded-t-xl sm:rounded-xl w-full max-w-md border border-[#E5E2D9] shadow-lg"
           onClick={e => e.stopPropagation()}>
        <div className="flex items-center justify-between px-4 py-3 border-b border-[#F0ECE3]">
          <div>
            <div className="text-[10px] uppercase tracking-[0.18em] text-[#7A5A11] font-semibold">
              Skip task
            </div>
            <div className="font-semibold text-[15px] text-[#1A1A1A] truncate max-w-[240px]">
              {task.customer?.name || task.sr_request_no || task.id}
            </div>
          </div>
          <button onClick={onClose} data-testid="staff-skip-close"
                   className="p-1.5 rounded hover:bg-[#F7F6F2]">
            <X size={14}/>
          </button>
        </div>
        <div className="p-4 space-y-3">
          <div className="space-y-1.5">
            {SKIP_OPTIONS.map(o => (
              <label key={o.value}
                      data-testid={`staff-skip-reason-${o.value}`}
                      className={`flex items-start gap-2 p-2 rounded-md border cursor-pointer ${
                        reason === o.value
                          ? "border-[#7A5A11] bg-[#FFF7E6]"
                          : "border-[#E5E2D9] hover:border-[#B5B2AB]"
                      }`}>
                <input type="radio" name="reason" value={o.value}
                        checked={reason === o.value}
                        onChange={() => setReason(o.value)}
                        className="mt-0.5"/>
                <div className="flex-1">
                  <div className="text-[13px] font-medium text-[#1A1A1A]">{o.label}</div>
                  <div className={`text-[10px] uppercase tracking-[0.14em] mt-0.5 ${o.cancels ? "text-[#7A2E18]" : "text-[#0B2B66]"}`}>
                    {o.cancels ? "cancels service" : "keeps in skipped list"}
                  </div>
                </div>
              </label>
            ))}
          </div>
          {opt?.needsDate && (
            <div>
              <label className="text-[10px] uppercase tracking-[0.14em] text-[#5C5A55] font-semibold">
                Resume service on
              </label>
              <input type="date" value={snooze} onChange={e => setSnooze(e.target.value)}
                     data-testid="staff-skip-snooze-date"
                     min={new Date(Date.now() + 86400000).toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" })}
                     className="w-full mt-1 h-9 px-2 border border-[#E5E2D9] rounded text-[13px]"/>
            </div>
          )}
          <div>
            <label className="text-[10px] uppercase tracking-[0.14em] text-[#5C5A55] font-semibold">
              {opt?.needsNotes ? "Remarks (required)" : "Notes (optional)"}
            </label>
            <textarea value={notes} onChange={e => setNotes(e.target.value)}
                       data-testid="staff-skip-notes"
                       rows={2}
                       placeholder="e.g., gate padlocked, security said family away"
                       className="w-full mt-1 px-2 py-1.5 border border-[#E5E2D9] rounded text-[13px] resize-none"/>
          </div>
        </div>
        <div className="p-3 border-t border-[#F0ECE3] flex gap-2">
          <button onClick={onClose} data-testid="staff-skip-cancel"
                   className="flex-1 h-10 rounded-md border border-[#E5E2D9] text-[13px] font-semibold text-[#5C5A55] hover:bg-[#F7F6F2]">
            Never mind
          </button>
          <button onClick={submit} disabled={busy || !reason}
                   data-testid="staff-skip-confirm"
                   className="flex-1 h-10 rounded-md bg-[#7A5A11] text-white text-[13px] font-semibold hover:bg-[#5A4200] disabled:opacity-50 inline-flex items-center justify-center gap-1">
            <SkipForward size={12} weight="fill"/>{busy ? "Skipping…" : "Confirm skip"}
          </button>
        </div>
      </div>
    </div>
  );
};

