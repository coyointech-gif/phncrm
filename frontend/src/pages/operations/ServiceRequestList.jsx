import React, { useEffect, useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import AppShell from "../../components/layout/AppShell";
import { api, formatApiError } from "../../lib/api";
import { toast } from "sonner";
import {
  Plus, Warning, Clock, CheckCircle, XCircle, Eye, Trash,
  CaretLeft, CaretRight, CalendarBlank, Package, X,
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
  // Iter 63 — pending bag deliveries indexed by customer_id
  const [pendingByCust, setPendingByCust] = useState({});
  const [attachSr, setAttachSr] = useState(null);  // SR row to open attach modal for
  // Week strip state
  const [weekStart, setWeekStart] = useState(() => startOfWeek(new Date()));
  const [weekItems, setWeekItems] = useState([]);
  const [weekLoading, setWeekLoading] = useState(false);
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
      // Iter 63 — fetch pending-delivery counts per unique customer so we
      // can render the "+bags to hand over" chip. Doing this in one shot
      // vs. per-row prevents an O(N) API storm.
      const uniqueCids = Array.from(new Set(
        (r.data || []).map(x => x.customer_id).filter(Boolean),
      ));
      const map = {};
      await Promise.all(uniqueCids.map(async (cid) => {
        try {
          const rr = await api.get(`/customers/${cid}/pending-deliveries`);
          if ((rr.data || []).length > 0) map[cid] = rr.data;
        } catch { /* silent — chip just won't render */ }
      }));
      setPendingByCust(map);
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
                    <div className="text-[10px] text-[#8A8780] italic px-1">
                      + {list.length - 6} more
                    </div>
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
                  {/* Iter 63 — clubbing chip */}
                  {pendingByCust[r.customer_id]?.length > 0
                    && !["COMPLETED","CANCELLED","REJECTED","DELETED"].includes(r.status) && (
                    <button type="button"
                            onClick={() => setAttachSr(r)}
                            data-testid={`sr-club-chip-${r.id}`}
                            className="mt-1 inline-flex items-center gap-1 text-[10px] font-semibold px-2 py-0.5 rounded-full bg-[#FFF7D6] border border-[#F5C518]/60 text-[#7A5A11] hover:bg-[#F5C518]/25 transition-colors">
                      <Package size={10} weight="fill"/>
                      +{pendingByCust[r.customer_id].length} bag delivery
                      {pendingByCust[r.customer_id].length > 1 ? "s" : ""} pending
                    </button>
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
      {attachSr && (
        <AttachDeliveryModal sr={attachSr}
                             deliveries={pendingByCust[attachSr.customer_id] || []}
                             onClose={() => setAttachSr(null)}
                             onDone={() => { setAttachSr(null); load(); }}/>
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

// Iter 63 — attach pending bag deliveries to an SR visit (clubbing).
// Each row lists a challan (draft or already-assigned to another day).
// Clicking "Attach" calls the backend which inherits the SR's date+staff.
function AttachDeliveryModal({ sr, deliveries, onClose, onDone }) {
  const [busy, setBusy] = useState(null);
  const colourSwatch = (v) => ({
    yellow: "#F5C518", blue: "#1E5FA0", red: "#C0392B", white: "#F4F4F4",
    black: "#1A1A1A", grey: "#7A7A7A",
  }[v] || "#7A7A7A");
  const attach = async (cid) => {
    setBusy(cid);
    try {
      const r = await api.post(`/service-requests/${sr.id}/attach-delivery/${cid}`);
      const missing = !r.data?.delivery_date || !r.data?.assigned_staff_id;
      toast.success(
        missing
          ? "Attached — SR needs a staff+date before it can be delivered."
          : "Attached — bags will ride along with this visit."
      );
      onDone();
    } catch (e) {
      toast.error(formatApiError(e));
    }
    setBusy(null);
  };
  return (
    <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4">
      <div className="bg-white rounded-md w-full max-w-lg" data-testid="sr-attach-modal">
        <div className="flex items-center justify-between p-4 border-b border-[#E5E2D9]">
          <div>
            <div className="font-heading text-lg">Attach bag delivery</div>
            <div className="text-[11px] text-[#5C5A55]">
              {sr.customer_name} · SR <span className="font-mono">{sr.request_no}</span> · {sr.preferred_date || "no date yet"}
            </div>
          </div>
          <button onClick={onClose} className="p-1 hover:bg-[#F7F6F2] rounded" data-testid="sr-attach-close">
            <X size={16}/>
          </button>
        </div>
        <div className="p-4 space-y-2 max-h-[60vh] overflow-y-auto">
          {deliveries.length === 0 && (
            <div className="text-sm text-[#5C5A55] text-center py-6">No pending deliveries for this customer.</div>
          )}
          {deliveries.map(d => {
            const already = d.clubbed_with_sr_id === sr.id;
            return (
              <div key={d.id}
                   className={`border rounded p-3 flex items-center justify-between gap-3 ${
                     already ? "bg-[#EFF3EE] border-[#D4E0D1]" : "border-[#E5E2D9]"
                   }`}
                   data-testid={`sr-attach-row-${d.id}`}>
                <div className="min-w-0">
                  <div className="text-sm font-semibold">
                    {d.challan_no}
                    <span className="ml-2 text-[10px] font-normal text-[#5C5A55]">{d.status}</span>
                  </div>
                  <div className="text-[11px] text-[#5C5A55] flex items-center gap-1.5">
                    {d.colour_code && (
                      <span className="w-3 h-3 rounded-full border border-[#00000020]"
                            style={{ background: colourSwatch(d.colour_code) }}/>
                    )}
                    {d.waste_category}
                    {d.colour_code ? ` · ${d.colour_code.toUpperCase()}` : ""}
                    {" · "}{d.count} bags{" · "}₹{(d.total_cost || 0).toFixed(2)}
                  </div>
                  <div className="text-[10px] text-[#5C5A55] font-mono">{d.first_code} → {d.last_code}</div>
                </div>
                {already ? (
                  <span className="text-[10px] font-semibold text-[#2D5A27] px-2 py-1 rounded-full bg-[#D4E0D1]">Attached</span>
                ) : (
                  <button onClick={() => attach(d.id)} disabled={busy === d.id}
                          data-testid={`sr-attach-do-${d.id}`}
                          className="h-9 px-3 bg-[#2D5A27] hover:bg-[#3A7033] disabled:opacity-50 text-white text-xs rounded font-medium">
                    {busy === d.id ? "Attaching…" : "Attach"}
                  </button>
                )}
              </div>
            );
          })}
        </div>
        <div className="p-4 border-t border-[#E5E2D9] text-[11px] text-[#5C5A55]">
          Attached deliveries inherit this SR's staff + date. Field staff sees a "+bags to hand over" chip on the pickup card.
        </div>
      </div>
    </div>
  );
}
