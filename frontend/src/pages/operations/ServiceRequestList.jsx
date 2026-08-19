import React, { useEffect, useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import AppShell from "../../components/layout/AppShell";
import { api, formatApiError } from "../../lib/api";
import { toast } from "sonner";
import {
  Plus, Warning, Clock, CheckCircle, XCircle, Eye, Trash,
  CaretLeft, CaretRight, CalendarBlank, MapPin, User, Phone,
  Path, Timer, ThermometerSimple, X as XIcon, UserPlus, Calendar,
} from "@phosphor-icons/react";
import { useAuth } from "../../lib/auth";

const STATE_STYLE = {
  NEW: "bg-[#F9E4B7] text-[#7A5A11]",
  QUOTED: "bg-[#D4E0D1] text-[#1A3317]",
  APPROVED: "bg-[#C8E6C9] text-[#1B5E20]",
  REJECTED: "bg-[#F4C7B9] text-[#7A2E18]",
  SCHEDULED: "bg-[#BBDEFB] text-[#0D47A1]",
  IN_PROGRESS: "bg-[#F9E4B7] text-[#7A5A11]",
  COMPLETED: "bg-[#2D5A27] text-white",
  CANCELLED: "bg-[#E5E2D9] text-[#5C5A55]",
};
const PRIORITY_STYLE = {
  LOW: "bg-[#E5E2D9] text-[#5C5A55]",
  NORMAL: "bg-[#D4E0D1] text-[#1A3317]",
  HIGH: "bg-[#F9E4B7] text-[#7A5A11]",
  URGENT: "bg-[#F4C7B9] text-[#7A2E18]",
};

function fmtDue(iso) {
  if (!iso) return "—";
  const d = new Date(iso);
  const diff = d - new Date();
  const h = Math.floor(Math.abs(diff) / 3_600_000);
  const m = Math.floor((Math.abs(diff) % 3_600_000) / 60_000);
  return (diff < 0 ? "−" : "") + `${h}h ${m}m`;
}

// ---------- Week-strip helpers ----------
const WEEK_LABELS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
                "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

function startOfWeek(d) {
  // ISO week (Mon-first). Returns a fresh Date set to 00:00:00 local.
  const x = new Date(d);
  x.setHours(0, 0, 0, 0);
  const dow = (x.getDay() + 6) % 7;  // 0 = Mon
  x.setDate(x.getDate() - dow);
  return x;
}
function isoDate(d) {
  const x = new Date(d);
  // Use local-date components so calendar matches the operator's wall clock,
  // not a UTC drift that would push 12:30am IST entries onto the wrong day.
  return `${x.getFullYear()}-${String(x.getMonth() + 1).padStart(2, "0")}-${String(x.getDate()).padStart(2, "0")}`;
}
function shiftDays(d, n) {
  const x = new Date(d);
  x.setDate(x.getDate() + n);
  return x;
}
function rangeLabel(start, end) {
  const sameMonth = start.getMonth() === end.getMonth() && start.getFullYear() === end.getFullYear();
  const sameYear = start.getFullYear() === end.getFullYear();
  if (sameMonth) {
    return `${MONTHS[start.getMonth()]} ${start.getDate()} – ${end.getDate()}, ${end.getFullYear()}`;
  }
  if (sameYear) {
    return `${MONTHS[start.getMonth()]} ${start.getDate()} – ${MONTHS[end.getMonth()]} ${end.getDate()}, ${end.getFullYear()}`;
  }
  return `${MONTHS[start.getMonth()]} ${start.getDate()}, ${start.getFullYear()} – ${MONTHS[end.getMonth()]} ${end.getDate()}, ${end.getFullYear()}`;
}

export default function ServiceRequestList() {
  const { user } = useAuth();
  const canDelete = user?.role === "superadmin" || user?.role === "admin";
  const [items, setItems] = useState([]);
  const [stats, setStats] = useState(null);
  const [status, setStatus] = useState("");
  const [priority, setPriority] = useState("");
  const [overdue, setOverdue] = useState(false);
  // Week strip state
  const [weekStart, setWeekStart] = useState(() => startOfWeek(new Date()));
  const [weekItems, setWeekItems] = useState([]);
  const [weekLoading, setWeekLoading] = useState(false);
  // Iter 161 — day-detail modal opened by "+ N more"
  const [dayModal, setDayModal] = useState(null);
  const nav = useNavigate();

  const weekDays = useMemo(() => {
    return Array.from({ length: 7 }, (_, i) => shiftDays(weekStart, i));
  }, [weekStart]);
  const weekEnd = weekDays[6];
  const todayIso = isoDate(new Date());

  const itemsByDay = useMemo(() => {
    const map = {};
    for (const it of weekItems) {
      // Prefer the actually-scheduled date; fall back to preferred when ops
      // hasn't yet locked a slot. Skip rows without any date attached.
      const key = it.scheduled_date || it.preferred_date;
      if (!key) continue;
      (map[key] ||= []).push(it);
    }
    return map;
  }, [weekItems]);

  const load = async () => {
    try {
      const params = new URLSearchParams();
      if (status) params.set("status", status);
      if (priority) params.set("priority", priority);
      if (overdue) params.set("overdue", "true");
      const [r, s] = await Promise.all([
        api.get(`/service-requests?${params}`),
        api.get("/service-requests-stats/summary"),
      ]);
      setItems(r.data);
      setStats(s.data);
    } catch (e) { toast.error(formatApiError(e)); }
  };
  useEffect(() => { load(); /* eslint-disable-next-line */ }, [status, priority, overdue]);

  const delRequest = async (r) => {
    const reason = window.prompt(
      `Soft-delete service request ${r.request_no || r.id}?\n\n` +
      "The request will be hidden from lists but history + linked tasks are preserved.\n\n" +
      "Please enter a reason (minimum 3 chars):",
      "",
    );
    if (!reason) return;
    if (reason.trim().length < 3) {
      toast.error("Reason must be at least 3 characters");
      return;
    }
    try {
      await api.delete(`/service-requests/${r.id}`, {
        data: { reason: reason.trim() },
      });
      toast.success("Service request deleted");
      load();
    } catch (e) { toast.error(formatApiError(e)); }
  };

  const loadWeek = async () => {
    setWeekLoading(true);
    try {
      const from = isoDate(weekStart);
      const to = isoDate(weekEnd);
      const r = await api.get(
        `/service-requests?from_date=${from}&to_date=${to}`,
      );
      setWeekItems(r.data || []);
    } catch (e) { toast.error(formatApiError(e)); }
    setWeekLoading(false);
  };
  useEffect(() => { loadWeek(); /* eslint-disable-next-line */ }, [weekStart]);

  return (
    <AppShell title="Service Requests" subtitle="Operations · Ad-hoc pickup intake"
      actions={
        <button onClick={() => nav("/operations/service-requests/new")} data-testid="btn-new-sr"
                className="inline-flex items-center gap-2 h-10 px-4 bg-[#2D5A27] hover:bg-[#3A7033] text-white rounded-md text-sm font-medium">
          <Plus size={14} weight="bold"/>New request
        </button>
      }>
      {/* Iter 161 — Customer-created SR inbox (with nearby-agent
          intelligence + weather). Sits above the weekly grid. */}
      <CustomerSrInbox onAssign={loadWeek} onReschedule={loadWeek}/>

      {/* ─────────────── Weekly schedule strip ─────────────── */}
      <section className="bg-white border border-[#E5E2D9] rounded-md mb-5"
                data-testid="sr-week-strip">
        <header className="flex items-center justify-between px-4 py-3 border-b border-[#F0ECE3]">
          <div className="flex items-center gap-2">
            <CalendarBlank size={15} weight="duotone" color="#2D5A27"/>
            <div>
              <div className="text-[10px] uppercase tracking-[0.22em] text-[#8A8780] font-semibold">
                Week schedule
              </div>
              <div className="font-heading text-base text-[#1A1A1A]" data-testid="week-range-label">
                {rangeLabel(weekStart, weekEnd)}
                {weekLoading && (
                  <span className="ml-2 text-[10px] text-[#8A8780] font-normal italic">loading…</span>
                )}
              </div>
            </div>
          </div>
          <div className="flex items-center gap-1">
            <button onClick={() => setWeekStart(startOfWeek(shiftDays(weekStart, -7)))}
                    data-testid="week-prev"
                    className="h-8 w-8 grid place-items-center rounded-md hover:bg-[#F7F6F2] text-[#5C5A55]"
                    title="Previous week">
              <CaretLeft size={14} weight="bold"/>
            </button>
            <button onClick={() => setWeekStart(startOfWeek(new Date()))}
                    data-testid="week-today"
                    className="h-8 px-3 rounded-md hover:bg-[#F7F6F2] text-[#2D5A27] text-xs font-medium">
              This week
            </button>
            <button onClick={() => setWeekStart(startOfWeek(shiftDays(weekStart, 7)))}
                    data-testid="week-next"
                    className="h-8 w-8 grid place-items-center rounded-md hover:bg-[#F7F6F2] text-[#5C5A55]"
                    title="Next week">
              <CaretRight size={14} weight="bold"/>
            </button>
          </div>
        </header>
        <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-7 divide-x divide-[#F0ECE3] border-t border-[#F0ECE3]">
          {weekDays.map((d, idx) => {
            const key = isoDate(d);
            const list = itemsByDay[key] || [];
            const isToday = key === todayIso;
            const isWeekend = idx >= 5;
            return (
              <div key={key} data-testid={`week-day-${key}`}
                   className={`min-h-[180px] p-3 flex flex-col gap-2 ${
                     isToday ? "bg-[#F0F7EE]" : isWeekend ? "bg-[#FAFAF7]" : "bg-white"
                   }`}>
                <div className="flex items-baseline justify-between">
                  <div>
                    <div className="text-[10px] uppercase tracking-[0.18em] font-semibold text-[#8A8780]">
                      {WEEK_LABELS[idx]}
                    </div>
                    <div className={`font-heading text-xl ${isToday ? "text-[#2D5A27]" : "text-[#1A1A1A]"}`}>
                      {d.getDate()} <span className="text-[10px] font-sans uppercase tracking-[0.15em] text-[#8A8780] font-normal">{MONTHS[d.getMonth()]}</span>
                    </div>
                  </div>
                  <span className={`text-[10px] px-1.5 py-0.5 rounded font-mono ${
                    list.length === 0 ? "bg-[#F7F6F2] text-[#8A8780]" :
                    list.length >= 5 ? "bg-[#F4C7B9] text-[#7A2E18]" :
                    "bg-[#D4E0D1] text-[#1A3317]"
                  }`} data-testid={`week-day-count-${key}`}>
                    {list.length}
                  </span>
                </div>
                {list.length === 0 && (
                  <div className="text-[11px] text-[#B5B2AB] italic mt-1">No requests</div>
                )}
                <div className="flex flex-col gap-1.5">
                  {list.slice(0, 6).map((r) => (
                    <Link key={r.id} to={`/operations/service-requests/${r.id}`}
                          data-testid={`week-item-${r.id}`}
                          className="block rounded border border-[#F0ECE3] hover:border-[#2D5A27] hover:bg-white px-2 py-1.5 transition group">
                      <div className="flex items-center gap-1.5 mb-0.5">
                        <span className={`w-1.5 h-1.5 rounded-full flex-none ${
                          r.priority === "URGENT" ? "bg-[#C25D38]" :
                          r.priority === "HIGH" ? "bg-[#D4A017]" :
                          "bg-[#2D5A27]"
                        }`}/>
                        <span className="font-mono text-[10px] text-[#8A8780] truncate">
                          {r.request_no}
                        </span>
                        {r.preferred_slot && (
                          <span className="ml-auto text-[10px] text-[#5C5A55] font-mono whitespace-nowrap">
                            {r.preferred_slot}
                          </span>
                        )}
                      </div>
                      <div className="text-[12px] text-[#1A1A1A] font-medium truncate group-hover:text-[#2D5A27]">
                        {r.customer_name}
                      </div>
                      <div className="flex items-center gap-1 mt-1">
                        <span className={`px-1.5 py-0.5 text-[9px] uppercase tracking-[0.15em] rounded ${STATE_STYLE[r.status]}`}>
                          {r.status}
                        </span>
                        {(r.is_overdue_response || r.is_overdue_completion) && (
                          <Warning size={10} className="text-[#C25D38]" weight="fill"/>
                        )}
                      </div>
                    </Link>
                  ))}
                  {list.length > 6 && (
                    <button onClick={() => setDayModal({ date: key, list })}
                            data-testid={`week-more-${key}`}
                            className="text-[10px] text-[#2D5A27] font-semibold hover:underline text-left px-1">
                      + {list.length - 6} more · view all
                    </button>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      </section>

      {stats && (
        <div className="grid grid-cols-5 gap-3 mb-5" data-testid="sr-stats">
          <Stat label="Total" value={stats.total}/>
          <Stat label="New" value={stats.by_status?.NEW || 0} color="#7A5A11"/>
          <Stat label="Scheduled" value={stats.by_status?.SCHEDULED || 0} color="#0D47A1"/>
          <Stat label="Completed" value={stats.by_status?.COMPLETED || 0} color="#2D5A27"/>
          <Stat label="Overdue" value={stats.overdue_response + stats.overdue_completion} color="#C25D38"/>
        </div>
      )}

      <div className="flex gap-2 mb-4 items-center flex-wrap" data-testid="sr-filters">
        <select value={status} onChange={e => setStatus(e.target.value)}
                className="h-9 px-3 border border-[#E5E2D9] rounded-md bg-white text-sm">
          <option value="">All statuses</option>
          {["NEW","QUOTED","APPROVED","REJECTED","SCHEDULED","IN_PROGRESS","COMPLETED","CANCELLED"].map(s =>
            <option key={s} value={s}>{s}</option>)}
        </select>
        <select value={priority} onChange={e => setPriority(e.target.value)}
                className="h-9 px-3 border border-[#E5E2D9] rounded-md bg-white text-sm">
          <option value="">All priorities</option>
          {["LOW","NORMAL","HIGH","URGENT"].map(p => <option key={p} value={p}>{p}</option>)}
        </select>
        <label className="flex items-center gap-2 text-sm cursor-pointer">
          <input type="checkbox" checked={overdue} onChange={e => setOverdue(e.target.checked)} data-testid="filter-overdue"/>
          <span>Only overdue</span>
        </label>
      </div>

      <div className="bg-white border border-[#E5E2D9] rounded-md overflow-x-auto">
        <table className="w-full text-sm" data-testid="sr-table">
          <thead>
            <tr className="bg-[#F7F6F2] text-left text-[11px] uppercase tracking-[0.2em] text-[#5C5A55]">
              <th className="px-4 py-3">No.</th>
              <th className="px-4 py-3">Customer</th>
              <th className="px-4 py-3">Service</th>
              <th className="px-4 py-3">Priority</th>
              <th className="px-4 py-3">Status</th>
              <th className="px-4 py-3">Preferred</th>
              <th className="px-4 py-3">Quote</th>
              <th className="px-4 py-3">Response SLA</th>
              <th className="px-4 py-3">Complete SLA</th>
              <th className="px-4 py-3 text-right"></th>
            </tr>
          </thead>
          <tbody>
            {items.length === 0 && <tr><td colSpan={10} className="px-6 py-12 text-center text-[#8A8780]">No requests.</td></tr>}
            {items.map((r, i) => (
              <tr key={r.id} className={`${i % 2 === 0 ? "bg-white" : "bg-[#FAFAF7]"} ${(r.is_overdue_response || r.is_overdue_completion) ? "border-l-2 border-[#C25D38]" : ""}`}
                  data-testid={`sr-row-${r.id}`}>
                <td className="px-4 py-3 font-mono text-xs">{r.request_no}</td>
                <td className="px-4 py-3">
                  <div className="font-medium">{r.customer_name}</div>
                  <div className="text-[10px] text-[#8A8780] font-mono">{r.customer_code}</div>
                  {/* Iter 74/77 — declared primary-waste + pickup-schedule chips. */}
                  {((r.primary_waste_names || []).length > 0
                     || (r.customer_auto_schedule_frequency
                          && r.customer_auto_schedule_frequency !== "on_demand")) && (
                    <div className="mt-1 flex flex-wrap gap-1" data-testid={`sr-primary-waste-${r.id}`}>
                      {(r.primary_waste_names || []).slice(0, 3).map((n) => (
                        <span key={n}
                              className="text-[9px] px-1.5 py-0.5 rounded-full bg-[#F9F0D6] border border-[#F5C518]/50 text-[#7A5A11] font-semibold">
                          {n}
                        </span>
                      ))}
                      {(r.primary_waste_names || []).length > 3 && (
                        <span className="text-[9px] text-[#8A8780]">+{r.primary_waste_names.length - 3}</span>
                      )}
                      {r.customer_auto_schedule_frequency && r.customer_auto_schedule_frequency !== "on_demand" && (
                        <span className="text-[9px] px-1.5 py-0.5 rounded-full bg-[#DDE9F6] border border-[#BBDEFB] text-[#0D47A1] font-semibold"
                              data-testid={`sr-schedule-${r.id}`}>
                          {({
                            weekly: "Weekly",
                            alt_weekly: "Alt-week",
                            monthly: "Monthly",
                          })[r.customer_auto_schedule_frequency] || r.customer_auto_schedule_frequency} pickup
                        </span>
                      )}
                    </div>
                  )}
                </td>
                <td className="px-4 py-3 text-xs">{r.service_category}</td>
                <td className="px-4 py-3">
                  <span className={`px-2 py-0.5 text-[10px] uppercase tracking-[0.18em] rounded ${PRIORITY_STYLE[r.priority]}`}>{r.priority}</span>
                </td>
                <td className="px-4 py-3">
                  <span className={`px-2 py-0.5 text-[10px] uppercase tracking-[0.18em] rounded ${STATE_STYLE[r.status]}`}>{r.status}</span>
                </td>
                <td className="px-4 py-3 font-mono text-xs">{r.preferred_date}<div className="text-[10px] text-[#8A8780]">{r.preferred_slot || ""}</div></td>
                <td className="px-4 py-3 font-mono text-xs">{r.quote_amount != null ? `₹${r.quote_amount}` : "—"}</td>
                <td className="px-4 py-3 font-mono text-xs">
                  {r.status === "NEW" ? (
                    <span className={r.is_overdue_response ? "text-[#C25D38] font-semibold" : "text-[#5C5A55]"}>
                      {r.is_overdue_response ? <Warning size={10} className="inline mr-1"/> : null}
                      {fmtDue(r.response_due_at)}
                    </span>
                  ) : (
                    r.response_minutes != null ? <span className="text-[#2D5A27]"><CheckCircle size={10} className="inline mr-1"/>{r.response_minutes}m</span> : "—"
                  )}
                </td>
                <td className="px-4 py-3 font-mono text-xs">
                  {["APPROVED","SCHEDULED","IN_PROGRESS"].includes(r.status) ? (
                    <span className={r.is_overdue_completion ? "text-[#C25D38] font-semibold" : "text-[#5C5A55]"}>
                      {r.is_overdue_completion ? <Warning size={10} className="inline mr-1"/> : null}
                      {fmtDue(r.completion_due_at)}
                    </span>
                  ) : r.status === "COMPLETED" ? (
                    <span className="text-[#2D5A27]"><CheckCircle size={10} className="inline mr-1"/>done</span>
                  ) : "—"}
                </td>
                <td className="px-4 py-3 text-right">
                  <Link to={`/operations/service-requests/${r.id}`} data-testid={`view-${r.id}`}
                        className="text-[#2D5A27] text-xs inline-flex items-center gap-1"><Eye size={12}/>Open</Link>
                  {canDelete && (
                    <button data-testid={`sr-del-${r.id}`} onClick={() => delRequest(r)}
                            className="text-[#C25D38] text-xs inline-flex items-center gap-1 ml-3">
                      <Trash size={12}/>Delete
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {dayModal && (
        <DayScheduleModal date={dayModal.date} list={dayModal.list}
                          onClose={() => setDayModal(null)}/>
      )}
    </AppShell>
  );
}

const Stat = ({ label, value, color }) => (
  <div className="bg-white border border-[#E5E2D9] rounded-md p-4">
    <div className="text-[10px] uppercase tracking-[0.2em] text-[#8A8780]">{label}</div>
    <div className="font-heading text-3xl mt-1" style={{ color: color || "#1A1A1A" }}>{value}</div>
  </div>
);

// ============================================================
// Iter 161 · Day-schedule enlargement modal
// Opens when the "+N more" chip on a busy day is clicked. Shows
// the FULL list for that day with a live text filter.
// ============================================================
function DayScheduleModal({ date, list, onClose }) {
  const [q, setQ] = useState("");
  const filtered = useMemo(() => {
    if (!q.trim()) return list;
    const s = q.toLowerCase();
    return list.filter(r =>
      (r.customer_name || "").toLowerCase().includes(s) ||
      (r.request_no || "").toLowerCase().includes(s) ||
      (r.service_category || "").toLowerCase().includes(s)
    );
  }, [list, q]);
  return (
    <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4"
         data-testid="day-schedule-modal" onClick={onClose}>
      <div className="bg-white rounded-lg border border-[#E5E2D9] w-full max-w-2xl max-h-[80vh] flex flex-col"
           onClick={e => e.stopPropagation()}>
        <div className="flex items-center justify-between px-5 py-3 border-b border-[#E5E2D9]">
          <div>
            <div className="text-[10px] uppercase tracking-[0.18em] text-[#8A8780] font-semibold">
              Day schedule
            </div>
            <div className="font-heading text-lg">{new Date(date).toDateString()}</div>
            <div className="text-[11px] text-[#5C5A55]">
              {filtered.length} of {list.length} request{list.length === 1 ? "" : "s"}
            </div>
          </div>
          <button onClick={onClose} data-testid="day-schedule-close"
                  className="h-9 w-9 rounded-md hover:bg-[#F7F6F2] text-[#5C5A55] flex items-center justify-center">
            <XIcon size={16} weight="bold"/>
          </button>
        </div>
        <div className="px-5 py-2 border-b border-[#E5E2D9]">
          <input value={q} onChange={e => setQ(e.target.value)}
                 placeholder="Filter by customer, SR no, or service…"
                 data-testid="day-schedule-search"
                 className="w-full h-9 px-3 border border-[#E5E2D9] rounded-md text-sm focus:border-[#2D5A27] outline-none"/>
        </div>
        <div className="flex-1 overflow-y-auto px-5 py-3 space-y-2">
          {filtered.length === 0 && (
            <div className="text-center text-[#8A8780] py-8 text-sm">No matches.</div>
          )}
          {filtered.map(r => (
            <Link key={r.id} to={`/operations/service-requests/${r.id}`}
                  data-testid={`day-row-${r.id}`}
                  className="block px-3 py-2.5 border border-[#E5E2D9] rounded hover:border-[#2D5A27] hover:bg-[#F0F7EE]">
              <div className="flex items-center gap-2">
                <span className={`w-1.5 h-1.5 rounded-full ${
                  r.priority === "URGENT" ? "bg-[#C25D38]" :
                  r.priority === "HIGH"   ? "bg-[#D4A017]" :
                  "bg-[#2D5A27]"
                }`}/>
                <span className="font-mono text-[10px] text-[#8A8780]">{r.request_no}</span>
                {r.preferred_slot && (
                  <span className="ml-auto text-[10px] text-[#5C5A55] font-mono">{r.preferred_slot}</span>
                )}
              </div>
              <div className="text-sm font-medium mt-0.5">{r.customer_name}</div>
              <div className="text-[11px] text-[#5C5A55] mt-0.5 flex items-center gap-2">
                <span>{r.service_category}</span>
                <span className={`px-1.5 py-0.5 text-[9px] uppercase tracking-[0.14em] rounded ${STATE_STYLE[r.status]}`}>
                  {r.status}
                </span>
              </div>
            </Link>
          ))}
        </div>
      </div>
    </div>
  );
}

// ============================================================
// Iter 161 · Customer-created SR Inbox
// Fetches `/operations/sr-inbox` and renders a day / week / month
// grid of customer-created service requests. Each urgent row has a
// pulsing red border; each row surfaces a mini card of the top
// nearby active agents (with road-distance + ETA), plus the weather
// at the customer's location. "Quick assign" + "Reschedule" buttons
// use the existing /service-requests/{id}/schedule + /reschedule
// endpoints so no extra backend was needed for actions.
// ============================================================
function CustomerSrInbox({ onAssign, onReschedule }) {
  const [view, setView] = useState("week");
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(false);
  const [assignFor, setAssignFor] = useState(null);
  const [rescheduleFor, setRescheduleFor] = useState(null);

  const load = async () => {
    setLoading(true);
    try {
      const r = await api.get(`/operations/sr-inbox?view=${view}`);
      setData(r.data);
    } catch (e) { toast.error(formatApiError(e)); }
    setLoading(false);
  };
  useEffect(() => { load(); /* eslint-disable-next-line */ }, [view]);
  // Auto-refresh every 60s so URGENT SRs surface without a manual reload.
  useEffect(() => {
    const t = setInterval(load, 60000);
    return () => clearInterval(t);
    // eslint-disable-next-line
  }, [view]);

  return (
    <section className="bg-white border border-[#E5E2D9] rounded-md mb-5"
             data-testid="sr-inbox">
      <header className="flex items-center justify-between px-4 py-3 border-b border-[#F0ECE3] flex-wrap gap-2">
        <div className="flex items-center gap-2">
          <User size={15} weight="duotone" color="#7A2E18"/>
          <div>
            <div className="text-[10px] uppercase tracking-[0.22em] text-[#8A8780] font-semibold">
              Customer-made SR requests
            </div>
            <div className="font-heading text-base text-[#1A1A1A]">
              {data
                ? `${data.total_requests} incoming · ${data.active_agents} agents live · ${data.from_date} → ${data.to_date}`
                : "Loading…"}
              {loading && <span className="ml-2 text-[10px] text-[#8A8780] font-normal italic">refreshing…</span>}
            </div>
          </div>
        </div>
        <div className="inline-flex rounded-md border border-[#E5E2D9] overflow-hidden">
          {["day", "week", "month"].map(v => (
            <button key={v} onClick={() => setView(v)}
                    data-testid={`sr-inbox-view-${v}`}
                    className={`px-3 h-9 text-xs font-medium capitalize ${
                      view === v
                        ? "bg-[#7A2E18] text-white"
                        : "bg-white text-[#5C5A55] hover:bg-[#F7F6F2]"
                    }`}>
              {v}
            </button>
          ))}
        </div>
      </header>
      <div className="p-3">
        {!data && loading && <div className="text-sm text-[#8A8780] italic p-6 text-center">Loading customer requests…</div>}
        {data && data.total_requests === 0 && (
          <div className="text-sm text-[#8A8780] italic p-6 text-center">
            No customer-created service requests in this window.
          </div>
        )}
        {data && data.total_requests > 0 && (
          <div className="space-y-3">
            {data.days.filter(d => d.total_count > 0).map(day => (
              <SrInboxDay key={day.date} day={day}
                          onAssign={setAssignFor}
                          onReschedule={setRescheduleFor}/>
            ))}
          </div>
        )}
      </div>

      {assignFor && (
        <SrAssignModal sr={assignFor}
                       onClose={() => setAssignFor(null)}
                       onDone={() => { setAssignFor(null); load(); onAssign?.(); }}/>
      )}
      {rescheduleFor && (
        <SrRescheduleModal sr={rescheduleFor}
                           onClose={() => setRescheduleFor(null)}
                           onDone={() => { setRescheduleFor(null); load(); onReschedule?.(); }}/>
      )}
    </section>
  );
}

function SrInboxDay({ day, onAssign, onReschedule }) {
  return (
    <div className="rounded border border-[#F0ECE3] overflow-hidden"
         data-testid={`sr-inbox-day-${day.date}`}>
      <div className="flex items-center gap-2 px-3 py-1.5 bg-[#F7F6F2] border-b border-[#F0ECE3]">
        <div className="text-[10px] uppercase tracking-[0.18em] font-semibold text-[#5C5A55]">
          {new Date(day.date).toDateString()}
        </div>
        <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-white border border-[#E5E2D9] text-[#5C5A55]">
          {day.total_count}
        </span>
        {day.urgent_count > 0 && (
          <span className="text-[10px] font-semibold uppercase tracking-[0.14em] px-1.5 py-0.5 rounded bg-[#C25D38] text-white sr-urgent-pill">
            {day.urgent_count} URGENT
          </span>
        )}
      </div>
      <div className="divide-y divide-[#F0ECE3]">
        {day.requests.map(r => (
          <SrInboxRow key={r.id} r={r}
                      onAssign={onAssign} onReschedule={onReschedule}/>
        ))}
      </div>
    </div>
  );
}

function SrInboxRow({ r, onAssign, onReschedule }) {
  const urgent = r.is_urgent;
  return (
    <div data-testid={`sr-inbox-row-${r.id}`}
         className={`p-3 grid grid-cols-1 md:grid-cols-12 gap-3 items-start ${
           urgent ? "sr-urgent-blink border-l-4 border-l-[#C25D38] bg-[#FDF3F0]" : "bg-white"
         }`}>
      {/* Left — customer + SR meta */}
      <div className="md:col-span-4 min-w-0">
        <div className="flex items-center gap-1.5 mb-0.5 flex-wrap">
          <span className="font-mono text-[10px] text-[#8A8780]">{r.request_no}</span>
          <span className={`px-1.5 py-0.5 text-[9px] uppercase tracking-[0.14em] rounded font-bold ${
            urgent ? "bg-[#C25D38] text-white"
                    : r.priority === "HIGH" ? "bg-[#F9E4B7] text-[#7A5A11]"
                    : "bg-[#E5E2D9] text-[#5C5A55]"
          }`}>
            {r.priority}
          </span>
          {r.customer_priority_tier && r.customer_priority_tier !== "regular" && (
            <span className={`px-1.5 py-0.5 text-[9px] uppercase font-bold rounded-full ${
              r.customer_priority_tier === "vvip"
                ? "bg-gradient-to-r from-[#FFF3C4] via-[#FFD86E] to-[#F5B400] text-[#5A4600] border border-[#E0AC00]"
                : "bg-gradient-to-r from-[#EEE0F5] to-[#D8B7E8] text-[#4A1976] border border-[#B589D6]"
            }`}>
              ♛ {r.customer_priority_tier.toUpperCase()}
            </span>
          )}
        </div>
        <Link to={`/operations/service-requests/${r.id}`}
              data-testid={`sr-inbox-view-${r.id}`}
              className="text-sm font-medium text-[#1A1A1A] hover:text-[#2D5A27] block truncate">
          {r.customer_name || "—"}
        </Link>
        <div className="text-[11px] text-[#5C5A55] flex items-center gap-2 mt-0.5 flex-wrap">
          {r.customer_phone && <span className="inline-flex items-center gap-0.5"><Phone size={10}/>{r.customer_phone}</span>}
          {r.customer_code && <span className="font-mono">{r.customer_code}</span>}
        </div>
        <div className="text-[11px] text-[#5C5A55] mt-0.5">
          {r.service_category || "—"}
          {r.preferred_slot && <> · {r.preferred_slot}</>}
        </div>
        {r.description && (
          <div className="text-[11px] text-[#8A8780] italic mt-1 line-clamp-2">
            &ldquo;{r.description}&rdquo;
          </div>
        )}
      </div>

      {/* Middle — nearby agents */}
      <div className="md:col-span-5">
        <div className="text-[9px] uppercase tracking-[0.14em] text-[#8A8780] font-semibold mb-1 flex items-center gap-1">
          <MapPin size={10}/> Nearby active agents
          {!r.customer_location && (
            <span className="text-[#C25D38] normal-case tracking-normal font-normal">
              · customer has no saved GPS
            </span>
          )}
        </div>
        {r.customer_location && r.nearby_agents.length === 0 && (
          <div className="text-[11px] text-[#8A8780] italic">
            No active agent within 10 km.
          </div>
        )}
        <div className="space-y-1">
          {r.nearby_agents.slice(0, 3).map(a => (
            <div key={a.id} data-testid={`sr-agent-${r.id}-${a.id}`}
                 className="flex items-center gap-2 text-[11px] bg-[#F7F6F2] rounded px-2 py-1">
              <div className="w-1.5 h-1.5 rounded-full bg-[#2D5A27]"/>
              <div className="flex-1 min-w-0">
                <div className="font-medium text-[#1A1A1A] truncate">{a.name}</div>
                <div className="text-[10px] text-[#5C5A55] flex items-center gap-2 flex-wrap">
                  <span className="inline-flex items-center gap-0.5"><Path size={9}/>{a.road_km} km</span>
                  <span className="inline-flex items-center gap-0.5"><Timer size={9}/>{Math.round(a.eta_min)} min</span>
                  {a.route_source === "fallback"
                    ? <span className="italic text-[#8A8780]">estimate</span>
                    : <span className="text-[#2D5A27]">road</span>}
                </div>
              </div>
            </div>
          ))}
        </div>
      </div>

      {/* Right — weather + actions */}
      <div className="md:col-span-3 flex flex-col gap-2">
        {r.weather && (
          <div className="text-[11px] bg-[#DDE7F1] border border-[#B4CDEB] rounded px-2 py-1 text-[#1F3A57] flex items-center gap-2"
               data-testid={`sr-weather-${r.id}`}>
            <ThermometerSimple size={12} weight="fill"/>
            <div>
              <div className="font-semibold">{Math.round(r.weather.temp_c)}°C · {r.weather.condition}</div>
              {r.weather.wind_kph != null && (
                <div className="text-[9px] opacity-70">wind {Math.round(r.weather.wind_kph)} km/h</div>
              )}
            </div>
          </div>
        )}
        <button onClick={() => onAssign(r)} data-testid={`sr-inbox-assign-${r.id}`}
                className="h-8 px-2 rounded bg-[#2D5A27] hover:bg-[#3A7033] text-white text-[11px] font-semibold inline-flex items-center justify-center gap-1">
          <UserPlus size={11} weight="fill"/>
          {r.assigned_staff_name ? "Reassign" : "Assign agent"}
        </button>
        <button onClick={() => onReschedule(r)} data-testid={`sr-inbox-resch-${r.id}`}
                className="h-8 px-2 rounded border border-[#0B2B66] text-[#0B2B66] hover:bg-[#E4EAF5] text-[11px] font-semibold inline-flex items-center justify-center gap-1">
          <Calendar size={11} weight="fill"/>Re-schedule
        </button>
        <Link to={`/operations/service-requests/${r.id}`}
              data-testid={`sr-inbox-open-${r.id}`}
              className="h-8 px-2 rounded border border-[#E5E2D9] text-[#5C5A55] hover:bg-[#F7F6F2] text-[11px] font-medium inline-flex items-center justify-center gap-1">
          <Eye size={11}/>View SR
        </Link>
      </div>
    </div>
  );
}

function SrAssignModal({ sr, onClose, onDone }) {
  const [busy, setBusy] = useState(false);
  const [selectedId, setSelectedId] = useState(sr.nearby_agents[0]?.id || "");
  const [slot, setSlot] = useState(sr.scheduled_slot || sr.preferred_slot || "");
  const [date, setDate] = useState(sr.scheduled_date || sr.preferred_date || "");
  const assign = async () => {
    if (!selectedId || !date) {
      toast.error("Pick an agent and a date");
      return;
    }
    setBusy(true);
    try {
      await api.post(`/service-requests/${sr.id}/schedule`, {
        assigned_staff_id: selectedId,
        scheduled_date: date,
        scheduled_slot: slot || null,
        auto_create_task: true,
      });
      toast.success("Agent assigned and task queued");
      onDone();
    } catch (e) { toast.error(formatApiError(e)); }
    setBusy(false);
  };
  return (
    <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4"
         onClick={onClose} data-testid="sr-assign-modal">
      <div className="bg-white rounded-lg border border-[#E5E2D9] w-full max-w-lg p-5 space-y-4"
           onClick={e => e.stopPropagation()}>
        <div>
          <div className="text-[11px] uppercase tracking-[0.14em] text-[#2D5A27] font-semibold">
            Assign agent
          </div>
          <div className="font-heading text-lg mt-1">{sr.customer_name}</div>
          <div className="text-[11px] text-[#5C5A55]">
            {sr.request_no} · {sr.service_category}
          </div>
        </div>
        <div className="space-y-2 max-h-52 overflow-y-auto">
          {sr.nearby_agents.length === 0 && (
            <div className="text-sm text-[#8A8780] italic">
              No nearby active agent — go to the SR page for a broader picker.
            </div>
          )}
          {sr.nearby_agents.map(a => (
            <label key={a.id}
                   data-testid={`sr-assign-opt-${a.id}`}
                   className={`flex items-center gap-2 px-3 py-2 rounded border cursor-pointer ${
                     selectedId === a.id
                       ? "border-[#2D5A27] bg-[#F0F7EE]"
                       : "border-[#E5E2D9] hover:bg-[#F7F6F2]"
                   }`}>
              <input type="radio" name="agent" value={a.id}
                     checked={selectedId === a.id}
                     onChange={() => setSelectedId(a.id)}
                     className="accent-[#2D5A27]"/>
              <div className="flex-1 min-w-0">
                <div className="text-sm font-medium">{a.name}</div>
                <div className="text-[11px] text-[#5C5A55]">
                  {a.road_km} km road · {Math.round(a.eta_min)} min ETA
                  {a.route_source === "fallback" && <> · estimate</>}
                </div>
              </div>
            </label>
          ))}
        </div>
        <div className="grid grid-cols-2 gap-2">
          <div>
            <label className="text-[10px] uppercase tracking-[0.14em] text-[#5C5A55] font-semibold">Date</label>
            <input type="date" value={date} onChange={e => setDate(e.target.value)}
                   data-testid="sr-assign-date"
                   className="mt-1 w-full h-9 px-2 border border-[#E5E2D9] rounded text-sm"/>
          </div>
          <div>
            <label className="text-[10px] uppercase tracking-[0.14em] text-[#5C5A55] font-semibold">Slot</label>
            <input type="text" value={slot} onChange={e => setSlot(e.target.value)}
                   placeholder="e.g. 9-11 AM"
                   data-testid="sr-assign-slot"
                   className="mt-1 w-full h-9 px-2 border border-[#E5E2D9] rounded text-sm"/>
          </div>
        </div>
        <div className="flex items-center justify-end gap-2">
          <button onClick={onClose} className="h-9 px-3 rounded border border-[#E5E2D9] text-sm">Cancel</button>
          <button onClick={assign} disabled={busy || !selectedId}
                  data-testid="sr-assign-confirm"
                  className="h-9 px-3 rounded bg-[#2D5A27] hover:bg-[#3A7033] disabled:opacity-60 text-white text-sm font-medium">
            {busy ? "Assigning…" : "Assign"}
          </button>
        </div>
      </div>
    </div>
  );
}

function SrRescheduleModal({ sr, onClose, onDone }) {
  const [busy, setBusy] = useState(false);
  const [date, setDate] = useState(sr.scheduled_date || sr.preferred_date || "");
  const [slot, setSlot] = useState(sr.scheduled_slot || sr.preferred_slot || "");
  const [reason, setReason] = useState("");
  const submit = async () => {
    if (!date) { toast.error("Pick a new date"); return; }
    if (!reason.trim() || reason.trim().length < 3) {
      toast.error("Reason must be at least 3 characters");
      return;
    }
    setBusy(true);
    try {
      await api.post(`/service-requests/${sr.id}/reschedule`, {
        scheduled_date: date,
        scheduled_slot: slot || null,
        reason: reason.trim(),
      });
      toast.success("Rescheduled");
      onDone();
    } catch (e) { toast.error(formatApiError(e)); }
    setBusy(false);
  };
  return (
    <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4"
         onClick={onClose} data-testid="sr-resch-modal">
      <div className="bg-white rounded-lg border border-[#E5E2D9] w-full max-w-md p-5 space-y-3"
           onClick={e => e.stopPropagation()}>
        <div>
          <div className="text-[11px] uppercase tracking-[0.14em] text-[#0B2B66] font-semibold">
            Re-schedule
          </div>
          <div className="font-heading text-lg mt-1">{sr.customer_name}</div>
          <div className="text-[11px] text-[#5C5A55]">{sr.request_no}</div>
        </div>
        <div className="grid grid-cols-2 gap-2">
          <div>
            <label className="text-[10px] uppercase tracking-[0.14em] text-[#5C5A55] font-semibold">New date</label>
            <input type="date" value={date} onChange={e => setDate(e.target.value)}
                   data-testid="sr-resch-date"
                   className="mt-1 w-full h-9 px-2 border border-[#E5E2D9] rounded text-sm"/>
          </div>
          <div>
            <label className="text-[10px] uppercase tracking-[0.14em] text-[#5C5A55] font-semibold">Slot</label>
            <input type="text" value={slot} onChange={e => setSlot(e.target.value)}
                   placeholder="9-11 AM"
                   data-testid="sr-resch-slot"
                   className="mt-1 w-full h-9 px-2 border border-[#E5E2D9] rounded text-sm"/>
          </div>
        </div>
        <div>
          <label className="text-[10px] uppercase tracking-[0.14em] text-[#5C5A55] font-semibold">Reason</label>
          <textarea value={reason} onChange={e => setReason(e.target.value)}
                    rows={2}
                    data-testid="sr-resch-reason"
                    placeholder="Why is this being rescheduled?"
                    className="mt-1 w-full px-2 py-1.5 border border-[#E5E2D9] rounded text-sm resize-none"/>
        </div>
        <div className="flex items-center justify-end gap-2">
          <button onClick={onClose} className="h-9 px-3 rounded border border-[#E5E2D9] text-sm">Cancel</button>
          <button onClick={submit} disabled={busy}
                  data-testid="sr-resch-confirm"
                  className="h-9 px-3 rounded bg-[#0B2B66] hover:bg-[#1F3A57] disabled:opacity-60 text-white text-sm font-medium">
            {busy ? "Saving…" : "Reschedule"}
          </button>
        </div>
      </div>
    </div>
  );
}
