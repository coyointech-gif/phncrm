import React, { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import {
  MapPin, Phone, Truck, CheckCircle, Package, Lock, Lightning, Clock,
  ArrowRight, House, CalendarBlank, CalendarCheck, MapTrifold, ListBullets,
} from "@phosphor-icons/react";
import { staffApi } from "../../lib/staffApi";
import TaskMap from "./TaskMap";

const PRIORITY_STYLE = {
  NORMAL: "bg-[#D4E0D1] text-[#1A3317]",
  HIGH: "bg-[#F9E4B7] text-[#7A5A11]",
  URGENT: "bg-[#F4C7B9] text-[#7A2E18]",
  EMERGENCY: "bg-[#F4C7B9] text-[#7A2E18]",
};

// Iter 80 — mirror backend UTC date (staff_app_routes.py:459) so
// tasks scheduled for "today" land in the Today bucket regardless of
// the phone's local timezone offset.
const todayIso = () => new Date().toISOString().slice(0, 10);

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
    ok: "bg-[#D4E0D1] text-[#1A3317]",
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
  // Iter 122 — list ↔ map view toggle. Persist across mounts so a
  // staff who prefers the map doesn't have to re-select every visit.
  const [view, setView] = useState(() =>
    localStorage.getItem("rescigo.staff_tasks_view") || "list"
  );
  const setViewPersist = (v) => {
    setView(v);
    localStorage.setItem("rescigo.staff_tasks_view", v);
  };

  useEffect(() => {
    staffApi.get("/staff-app/tasks")
      .then((r) => setTasks(r.data))
      .finally(() => setLoading(false));
  }, []);

  const iso = todayIso();
  const isOpen = (t) => t.status === "pending" || t.status === "in_progress";

  // Iter 80 — three time-based buckets so field staff can eyeball
  // what needs clearing today vs later.
  const backlog = tasks.filter((t) => t.is_backlog && isOpen(t));
  const todayTasks = tasks.filter((t) => !t.is_backlog && (t.date === iso) && isOpen(t));
  const upcoming = tasks.filter((t) => !t.is_backlog && t.date && t.date > iso && isOpen(t));
  const current = todayTasks.find((t) => t.is_current);
  const todayQueue = todayTasks.filter((t) => !current || t.id !== current.id);
  const done = tasks.filter(
    (t) => !t.is_backlog && (t.status === "completed" || t.status === "missed"),
  );

  return (
    <div className="space-y-5" data-testid="staff-tasks">
      <div className="flex items-end justify-between gap-3">
        <div>
          <div className="text-[10px] uppercase tracking-[0.22em] text-[#8A8780]">
            Today · {todayTasks.length} stop{todayTasks.length === 1 ? "" : "s"}
          </div>
          <h1 className="font-heading text-xl text-[#1A1A1A]">My route</h1>
        </div>
        {/* Iter 122 — list ↔ map view toggle */}
        <div className="inline-flex bg-white border border-[#E5E2D9] rounded-md overflow-hidden text-[11px] font-semibold"
             data-testid="staff-tasks-view-toggle">
          <button onClick={() => setViewPersist("list")}
                  data-testid="staff-tasks-view-list"
                  className={`h-9 px-3 inline-flex items-center gap-1.5 transition-colors ${
                    view === "list"
                      ? "bg-[#2D5A27] text-white"
                      : "text-[#5C5A55] hover:bg-[#F7F6F2]"
                  }`}>
            <ListBullets size={13} weight="bold"/>List
          </button>
          <button onClick={() => setViewPersist("map")}
                  data-testid="staff-tasks-view-map"
                  className={`h-9 px-3 inline-flex items-center gap-1.5 transition-colors ${
                    view === "map"
                      ? "bg-[#2D5A27] text-white"
                      : "text-[#5C5A55] hover:bg-[#F7F6F2]"
                  }`}>
            <MapTrifold size={13} weight="bold"/>Map
          </button>
        </div>
      </div>

      {view === "map" && !loading && (
        <TaskMap tasks={tasks} onOpenTask={(t) => nav(`/staff-app/tasks/${t.id}`)}/>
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
            {backlog.map((t) => <Card key={t.id} t={t} backlog />)}
          </div>
        </section>
      )}

      {view === "list" && (current || todayQueue.length > 0) && (
        <section data-testid="staff-today-tasks">
          <div className="text-[11px] uppercase tracking-[0.2em] text-[#2D5A27] font-semibold mb-2 inline-flex items-center gap-1.5">
            <CalendarCheck size={12} weight="fill" />
            Today
            <Pill count={todayTasks.length} tone="ok" />
          </div>
          {current && (
            <div className="mb-2" data-testid="staff-current-task">
              <div className="text-[10px] uppercase tracking-[0.2em] text-[#2D5A27] mb-1 inline-flex items-center gap-1">
                <Lightning size={10} weight="fill" />Current job
              </div>
              <Card t={current} primary />
            </div>
          )}
          {todayQueue.length > 0 && (
            <div className="space-y-2">
              {todayQueue.map((t) => <Card key={t.id} t={t} locked />)}
            </div>
          )}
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
    </div>
  );
}

const Card = ({ t, primary, locked, muted, backlog, upcoming }) => {
  const c = t.customer || {};
  const isLocked = locked && t.locked;
  const cardCls = primary
    ? "bg-white border-2 border-[#2D5A27] shadow-sm hover:shadow-md"
    : backlog
      ? "bg-[#F9EDE7] border border-[#F4C7B9] hover:border-[#C25D38]"
      : upcoming
        ? "bg-[#F1F5FA] border border-[#DDE7F1] hover:border-[#5A7FA6]"
        : isLocked
          ? "bg-[#F7F6F2] border border-dashed border-[#E5E2D9] opacity-80"
          : muted
            ? "bg-white border border-[#E5E2D9] opacity-75"
            : "bg-white border border-[#E5E2D9] hover:border-[#2D5A27]";
  const Inner = (
    <div className={`block rounded-lg p-4 transition-all ${cardCls}`}>
      <div className="flex items-start gap-3">
        <div className={`w-10 h-10 rounded-md flex items-center justify-center shrink-0 ${primary ? "bg-[#2D5A27] text-white" : isLocked ? "bg-[#E5E2D9]" : "bg-[#D4E0D1]"}`}>
          {isLocked ? (
            <Lock size={16} color="#5C5A55" weight="fill" />
          ) : t.status === "completed" ? (
            <CheckCircle size={16} color="#2D5A27" weight="fill" />
          ) : t.status === "in_progress" ? (
            <Truck size={16} color={primary ? "white" : "#2D5A27"} weight="fill" />
          ) : (
            <Package size={16} color={primary ? "white" : "#2D5A27"} weight="fill" />
          )}
        </div>
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-2 flex-wrap">
            <span className="font-mono text-[10px] text-[#8A8780]">
              #{t.sequence ?? "—"}
            </span>
            {t.sr_priority && (
              <span className={`px-2 py-0.5 text-[9px] uppercase tracking-[0.18em] rounded font-semibold ${PRIORITY_STYLE[t.sr_priority] || "bg-[#E5E2D9]"}`}>
                {t.sr_priority}
              </span>
            )}
            {t.sr_service_category_type === "drop" ? (
              <span className="text-[9px] uppercase tracking-[0.16em] text-[#5C5A55] inline-flex items-center gap-0.5">
                <Truck size={9} />Drop
              </span>
            ) : (
              <span className="text-[9px] uppercase tracking-[0.16em] text-[#5C5A55] inline-flex items-center gap-0.5">
                <House size={9} />Home
              </span>
            )}
            {t.bags_count > 0 && (
              <span className="text-[10px] text-[#2D5A27] font-semibold">
                · {t.bags_count} bag{t.bags_count > 1 ? "s" : ""}
              </span>
            )}
            {backlog && t.date && (
              <span className="text-[9px] uppercase tracking-[0.16em] text-[#7A2E18] font-semibold ml-1">
                {t.date}
              </span>
            )}
            {upcoming && t.date && (
              <span className="text-[9px] uppercase tracking-[0.16em] text-[#1F3A57] font-semibold ml-1 inline-flex items-center gap-0.5">
                <CalendarBlank size={9} weight="fill" />{fmtUpcoming(t.date)}
              </span>
            )}
            {isLocked && (
              <span className="ml-auto text-[9px] uppercase tracking-[0.18em] text-[#8A8780] font-semibold inline-flex items-center gap-1">
                <Lock size={9} weight="fill" />Locked
              </span>
            )}
          </div>
          <div className={`mt-1 truncate ${primary ? "font-heading text-lg" : "font-heading text-base"}`}>
            {c.name || "Unknown"}
          </div>
          {c.address && (
            <div className="text-xs text-[#5C5A55] mt-0.5 truncate flex items-center gap-1">
              <MapPin size={10} />
              {c.landmark ? `${c.landmark} · ` : ""}{c.address}
            </div>
          )}
          {c.phone && !isLocked && (
            <div className="text-xs text-[#2D5A27] mt-1 font-mono flex items-center gap-1">
              <Phone size={10} weight="fill" />{c.phone}
            </div>
          )}
          {t.sr_package_name && (
            <div className="text-[10px] text-[#5C5A55] mt-1 inline-flex items-center gap-1">
              <Package size={10} />Package: <strong className="text-[#1A1A1A]">{t.sr_package_name}</strong>
              {t.sr_waste_category && (
                <span className="text-[#8A8780]">· {t.sr_waste_category}</span>
              )}
            </div>
          )}
          {/* Iter 132 — pending bag delivery chip on the task card. */}
          {t.pending_bag_delivery && (
            <div data-testid={`task-pending-delivery-${t.id}`}
                 className="mt-2 inline-flex items-center gap-1.5 text-[10px] font-semibold text-[#7A2E18] bg-[#F4C7B9] border border-[#C25D38] rounded-md px-1.5 py-0.5">
              <Package size={10} weight="fill"/>
              Bag delivery pending
              <span className="font-mono">· {t.pending_bag_delivery.challan_no}</span>
            </div>
          )}
          {/* Iter 74 — customer's declared primary waste (D-BMW). Helps
              staff pack the right bags before knocking. */}
          {(t.primary_waste_names || []).length > 0 && (
            <div className="mt-2 flex flex-wrap gap-1" data-testid={`task-primary-waste-${t.id}`}>
              {t.primary_waste_names.slice(0, 4).map((n) => (
                <span key={n}
                      className="text-[9px] px-1.5 py-0.5 rounded-full bg-[#F9F0D6] border border-[#F5C518]/50 text-[#7A5A11] font-semibold">
                  {n}
                </span>
              ))}
              {t.primary_waste_names.length > 4 && (
                <span className="text-[9px] text-[#8A8780]">+{t.primary_waste_names.length - 4}</span>
              )}
            </div>
          )}
          {primary && (
            <div className="mt-3 inline-flex items-center gap-1 text-[11px] text-[#2D5A27] font-semibold">
              Start collection <ArrowRight size={11} weight="bold" />
            </div>
          )}
          {muted && t.completed_at && (
            <div className="text-[10px] text-[#8A8780] mt-1 inline-flex items-center gap-1">
              <Clock size={9} />Completed {new Date(t.completed_at).toLocaleTimeString()}
              {t.draft_invoice_no && (
                <span className="text-[#2D5A27] font-mono ml-1">· {t.draft_invoice_no}</span>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
  if (isLocked) {
    return (
      <div data-testid={`staff-task-${t.id}`} className="cursor-not-allowed">
        {Inner}
      </div>
    );
  }
  return (
    <Link to={`/staff-app/tasks/${t.id}`} data-testid={`staff-task-${t.id}`}>
      {Inner}
    </Link>
  );
};
