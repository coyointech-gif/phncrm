import React, { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import AppShell from "../../components/layout/AppShell";
import { api, formatApiError } from "../../lib/api";
import { toast } from "sonner";
import { Plus, Warning, Clock, CheckCircle, XCircle, Eye } from "@phosphor-icons/react";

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

export default function ServiceRequestList() {
  const [items, setItems] = useState([]);
  const [stats, setStats] = useState(null);
  const [status, setStatus] = useState("");
  const [priority, setPriority] = useState("");
  const [overdue, setOverdue] = useState(false);
  const nav = useNavigate();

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

  return (
    <AppShell title="Service Requests" subtitle="Operations · Ad-hoc pickup intake"
      actions={
        <button onClick={() => nav("/operations/service-requests/new")} data-testid="btn-new-sr"
                className="inline-flex items-center gap-2 h-10 px-4 bg-[#2D5A27] hover:bg-[#3A7033] text-white rounded-md text-sm font-medium">
          <Plus size={14} weight="bold"/>New request
        </button>
      }>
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
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </AppShell>
  );
}

const Stat = ({ label, value, color }) => (
  <div className="bg-white border border-[#E5E2D9] rounded-md p-4">
    <div className="text-[10px] uppercase tracking-[0.2em] text-[#8A8780]">{label}</div>
    <div className="font-heading text-3xl mt-1" style={{ color: color || "#1A1A1A" }}>{value}</div>
  </div>
);
