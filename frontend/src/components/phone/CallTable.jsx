import React, { useEffect, useState } from "react";
import { ChartBar, Eye, CalendarBlank, Clock, PencilSimple, X } from "@phosphor-icons/react";
import { Link } from "react-router-dom";
import { api } from "../../lib/api";
import { Card, G, TYPE_ICON, OUT_TONE, OUTCOMES, CALL_TYPES, label, dur, dt, fmtPhone } from "./pc";

const TABS = [["all", "All"], ["incoming", "Incoming"], ["outgoing", "Outgoing"], ["missed", "Missed"], ["callback", "Callback Due"], ["unmatched", "Unmatched"]];
const RANGES = [[1, "Today"], [7, "Last 7 Days"], [30, "Last 30 Days"], [90, "Last 90 Days"]];

const Detail = ({ id, onClose, onLog }) => {
  const [d, setD] = useState(null);
  useEffect(() => { api.get(`/crm/phone/calls/${encodeURIComponent(id)}/detail`).then((r) => setD(r.data)).catch(() => setD(false)); }, [id]);
  const c = d?.call;
  const rows = c ? [["Call ID", c.call_no || "—"], ["Customer", c.customer_name ? `${c.customer_name} (${c.customer_code || ""})` : "Unknown Caller"], ["Mobile", fmtPhone(c.phone_raw)],
    ["Direction", c.type], ["Started", dt(c.started_at)], ["Answered", dt(c.answered_at)], ["Ended", dt(c.ended_at)], ["Duration", dur(c.duration_sec)],
    ["Call type", label(CALL_TYPES, c.call_type)], ["Purpose", c.purpose || "—"], ["Outcome", label(OUTCOMES, c.outcome)], ["Staff", c.staff_name || "—"],
    ["Logged by", c.logged_by_name ? `${c.logged_by_name} · ${dt(c.logged_at)}` : "Not logged yet"], ["Source", c.source === "app_live" ? "Rescigo Phone (live)" : c.source],
    ["Follow-up", d.callback ? `${dt(d.callback.due_at)} · ${d.callback.priority} · ${d.callback.status}` : "—"]] : [];
  return (
    <div className="fixed inset-0 z-[80] bg-black/40 grid place-items-center p-4" onClick={onClose} data-testid="pc-detail-modal">
      <div className="bg-white rounded-2xl w-full max-w-lg max-h-[85vh] overflow-y-auto" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-center px-5 py-4 border-b"><div className="font-heading text-lg flex-1">Call details</div><button onClick={onClose} data-testid="pc-detail-close"><X size={18} /></button></div>
        {!d ? <div className="p-8 text-center text-[#8A8780]">{d === false ? "Not found" : "Loading…"}</div> : (
          <div className="p-5 space-y-3">
            <dl className="grid grid-cols-[120px_1fr] gap-y-1.5 text-sm">{rows.map(([k, v]) => <React.Fragment key={k}><dt className="text-[#6B6A66]">{k}</dt><dd className="font-medium capitalize-first">{v}</dd></React.Fragment>)}</dl>
            {c.notes && <div className="rounded-lg bg-[#F6F8F7] p-3 text-sm whitespace-pre-line" data-testid="pc-detail-notes">{c.notes}</div>}
            <div className="flex gap-2">
              <button onClick={() => { onLog(c); onClose(); }} className="h-10 px-4 rounded-lg text-white text-sm font-semibold inline-flex items-center gap-1.5" style={{ background: G.green }} data-testid="pc-detail-log"><PencilSimple size={15} />{c.logged_at ? "Update log" : "Log this call"}</button>
              {c.customer_id && <Link to={`/customers/${c.customer_id}`} className="h-10 px-4 rounded-lg border text-sm font-semibold inline-flex items-center" data-testid="pc-detail-customer">Open customer</Link>}
            </div>
          </div>)}
      </div>
    </div>
  );
};

/** Call Logs & Summary table with tabs and range filter. */
export default function CallTable({ refreshKey, onLog }) {
  const [tab, setTab] = useState("all");
  const [days, setDays] = useState(7);
  const [q, setQ] = useState("");
  const [d, setD] = useState(null);
  const [view, setView] = useState(null);
  useEffect(() => {
    const t = setTimeout(() => api.get("/crm/phone/history", { params: { tab, days, q: q || undefined } }).then((r) => setD(r.data)).catch(() => {}), 200);
    return () => clearTimeout(t);
  }, [tab, days, q, refreshKey]);
  return (
    <Card testid="pc-table" className="mt-5">
      <div className="flex flex-wrap items-center gap-3 px-4 pt-4 pb-3">
        <ChartBar size={22} style={{ color: G.green }} /><h3 className="font-heading text-lg">Call Logs & Summary</h3>
        <div className="flex flex-wrap gap-1">{TABS.map(([k, l]) => (
          <button key={k} onClick={() => setTab(k)} className={`h-9 px-3 rounded-full text-sm ${tab === k ? "text-white font-semibold" : "text-[#3A3936] hover:bg-[#F2F5F3]"}`}
            style={tab === k ? { background: G.green } : undefined} data-testid={`pc-tab-${k}`}>{l} ({d?.counts?.[k] ?? 0})</button>))}</div>
        <div className="ml-auto flex gap-2">
          <input className="h-9 px-3 rounded-lg border text-sm w-48" placeholder="Search name, number, call ID" value={q} onChange={(e) => setQ(e.target.value)} data-testid="pc-table-search" />
          <select className="h-9 px-2 rounded-lg border text-sm" value={days} onChange={(e) => setDays(Number(e.target.value))} data-testid="pc-table-range">{RANGES.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
          <Link to="/crm/phone/report" className="h-9 px-3 rounded-lg border text-sm font-semibold inline-flex items-center gap-1.5" data-testid="pc-view-reports"><ChartBar size={14} />View Reports</Link>
        </div>
      </div>
      <div className="overflow-x-auto"><table className="w-full text-sm">
        <thead className="text-xs text-[#3A3936] border-y" style={{ borderColor: G.line }}><tr>{["", "Call ID", "Customer", "Mobile", "Call Type", "Date & Time", "Duration", "Outcome", "Staff", "Follow-up", "Actions"].map((h) => <th key={h} className="px-3 py-2 text-left font-semibold">{h}</th>)}</tr></thead>
        <tbody>{(d?.rows || []).map((c) => {
          const [I, col] = TYPE_ICON[c.type] || TYPE_ICON.incoming;
          const missed = ["missed", "rejected"].includes(c.type);
          return (
            <tr key={c.id} className="border-b hover:bg-[#FAFCFB] cursor-pointer" style={{ borderColor: "#F0F2F1" }} onClick={() => setView(c.id)} data-testid={`pc-row-${c.id}`}>
              <td className="px-3 py-2"><I size={17} color={col} weight="bold" /></td>
              <td className="px-3 py-2 font-mono text-xs">{c.call_no || "—"}</td>
              <td className="px-3 py-2">{c.customer_name ? <span style={{ color: G.green }}>{c.customer_name} <span className="text-[#5C5A55]">({c.customer_code})</span></span> : <span className="text-[#B4141F]">Unknown Caller</span>}</td>
              <td className="px-3 py-2 whitespace-nowrap">{fmtPhone(c.phone_raw)}</td>
              <td className="px-3 py-2">{c.call_type ? label(CALL_TYPES, c.call_type) : "—"}</td>
              <td className="px-3 py-2 whitespace-nowrap">{dt(c.started_at)}</td>
              <td className="px-3 py-2">{c.duration_sec ? dur(c.duration_sec) : "—"}</td>
              <td className="px-3 py-2">{c.outcome || missed ? <span className={`text-xs font-semibold px-2 py-0.5 rounded ${OUT_TONE[c.outcome] || OUT_TONE.missed}`}>{c.outcome ? label(OUTCOMES, c.outcome) : "Missed"}</span> : <span className="text-xs text-[#8A8780]">Not logged</span>}</td>
              <td className="px-3 py-2">{c.staff_name || "—"}</td>
              <td className="px-3 py-2 whitespace-nowrap">{c.callback_due_at ? <span className={`text-xs inline-flex items-center gap-1 ${c.callback_done_at ? "text-[#0E6B43]" : "text-[#7A5A11]"}`}>{c.callback_done_at ? <CalendarBlank size={13} /> : <Clock size={13} />}{c.callback_done_at ? "Done" : dt(c.callback_due_at)}</span> : "—"}</td>
              <td className="px-3 py-2"><span className="inline-flex items-center gap-1 font-semibold" style={{ color: G.green }} data-testid={`pc-row-view-${c.id}`}><Eye size={15} />View</span></td>
            </tr>);
        })}</tbody></table>
        {d && d.rows.length === 0 && <div className="p-8 text-center text-[#8A8780]" data-testid="pc-table-empty">No calls in this view.</div>}
      </div>
      {view && <Detail id={view} onClose={() => setView(null)} onLog={onLog} />}
    </Card>
  );
}
