import React, { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { toast } from "sonner";
import { jsPDF } from "jspdf";
import autoTable from "jspdf-autotable";
import { Sparkle, ArrowClockwise, DownloadSimple, CaretDown, CheckCircle, XCircle } from "@phosphor-icons/react";
import { api, formatApiError } from "../../lib/api";
import { saveBlob } from "../finance/invoice-analytics/iaUtils";

const PERIODS = [["30d", "30 days"], ["90d", "90 days"], ["1y", "1 year"], ["all", "Lifetime"], ["custom", "Custom"]];
const LABEL = {
  verified: ["Verified", "bg-[#DCFCE7] text-[#15803D]"], billed_only: ["Billed only", "bg-[#FEF3C7] text-[#92400E]"],
  scheduled: ["Scheduled", "bg-[#E0E7FF] text-[#3730A3]"], missed: ["Missed", "bg-[#FEE2E2] text-[#B91C1C]"],
  cancelled: ["Cancelled", "bg-[#F3F4F6] text-[#4B5563]"],
};
const STATUS = { happy: ["Happy", "#15803D"], watch: ["Watch", "#B45309"], at_risk: ["At risk", "#B91C1C"] };
const inr = (n) => `₹${Number(n || 0).toLocaleString("en-IN", { maximumFractionDigits: 2 })}`;
const card = "bg-white border border-[#E5E2D9] rounded-xl";
const linkFor = (src, id, ref) => ({ service_request: `/operations/service-requests/${id}`,
  invoice: `/finance/invoices?search=${encodeURIComponent(ref || "")}` }[src] || null);

const Badge = ({ label }) => { const [t, c] = LABEL[label] || [label, "bg-[#F3F4F6]"]; return <span className={`px-2 py-0.5 rounded text-[10px] font-semibold uppercase tracking-wider ${c}`}>{t}</span>; };
const Quality = ({ q }) => !q ? null : (
  <span title={q.missing?.join("; ") || "Complete"} className={`text-[10px] px-2 py-0.5 rounded-full border ${q.score >= 80 ? "border-[#B5D5AC] text-[#1A3317]" : q.score >= 50 ? "border-[#F5D08A] text-[#7A5A11]" : "border-[#F4C7B9] text-[#7A2E18]"}`} data-testid="ai360-quality">
    Data {q.score}%{q.missing?.length ? ` · ${q.missing[0]}` : ""}
  </span>
);
const Stat = ({ label, value, sub }) => (
  <div className="p-3 rounded-lg bg-[#FAFAF7]"><div className="text-[10px] uppercase tracking-[0.14em] text-[#8A8780]">{label}</div>
    <div className="font-heading text-xl text-[#1A1A1A] mt-0.5">{value ?? "—"}</div>{sub && <div className="text-[10px] text-[#8A8780]">{sub}</div>}</div>
);
const Bars = ({ data, money }) => {
  const e = Object.entries(data || {}); const max = Math.max(1, ...e.map(([, v]) => v));
  if (!e.length) return <div className="text-xs text-[#8A8780] italic">No data in this period.</div>;
  return <div className="space-y-1">{e.slice(-12).map(([k, v]) => (
    <div key={k} className="flex items-center gap-2 text-[11px]"><span className="w-24 truncate text-[#5C5A55]">{k}</span>
      <div className="flex-1 h-2 bg-[#F0EEE7] rounded"><div className="h-2 rounded bg-[#DC2626]" style={{ width: `${(100 * v) / max}%` }} /></div>
      <span className="w-20 text-right font-mono">{money ? inr(v) : v}</span></div>))}</div>;
};

function Section({ id, title, q, children, records }) {
  const [open, setOpen] = useState(true);
  const [showRec, setShowRec] = useState(false);
  return (
    <section id={`ai360-${id}`} className={`${card} p-4 scroll-mt-16`} data-testid={`ai360-section-${id}`}>
      <div className="flex items-center gap-2">
        <button onClick={() => setOpen(o => !o)} className="flex-1 text-left font-heading text-base inline-flex items-center gap-2">
          <CaretDown size={12} className={open ? "" : "-rotate-90"} />{title}</button>
        <Quality q={q} />
      </div>
      {open && <div className="mt-3 space-y-3">{children}
        {records?.length > 0 && <button onClick={() => setShowRec(s => !s)} className="text-xs underline text-[#DC2626]" data-testid={`ai360-records-${id}`}>{showRec ? "Hide" : "View"} records ({records.length})</button>}
        {showRec && <RecordTable rows={records} />}</div>}
    </section>
  );
}

const RecordTable = ({ rows }) => (
  <div className="overflow-x-auto max-h-72 border border-[#F0EEE7] rounded-md"><table className="w-full text-xs">
    <thead className="bg-[#F7F6F2] sticky top-0"><tr>{["Date", "Ref", "Source", "Module", "Label", "Status", "Delay", "Staff", "Amount"].map(h => <th key={h} className="text-left px-2 py-1.5">{h}</th>)}</tr></thead>
    <tbody>{rows.map((r, i) => { const to = linkFor(r.source, r.id, r.ref); return (
      <tr key={`${r.source}-${r.id}-${i}`} className={i % 2 ? "bg-[#FAFAF7]" : ""}>
        <td className="px-2 py-1 font-mono">{r.date}</td>
        <td className="px-2 py-1">{to ? <Link to={to} className="underline text-[#DC2626]">{r.ref}</Link> : r.ref}</td>
        <td className="px-2 py-1">{r.source}</td><td className="px-2 py-1">{r.module}{r.service_name ? ` · ${r.service_name}` : ""}</td>
        <td className="px-2 py-1"><Badge label={r.label} /></td><td className="px-2 py-1">{r.status}</td>
        <td className="px-2 py-1">{r.delay_days ?? ""}</td><td className="px-2 py-1 truncate max-w-[120px]">{r.staff_assigned || ""}</td>
        <td className="px-2 py-1 text-right">{r.amount ? inr(r.amount) : ""}</td></tr>); })}</tbody></table></div>
);

function Summary({ customerId, params, onDone }) {
  const [s, setS] = useState(null);
  const [busy, setBusy] = useState(false);
  const seq = useRef(0);
  const load = useCallback((refresh) => {
    const my = ++seq.current;
    setBusy(true);
    api.post(`/customers/${customerId}/ai-analytics/summary`, null, { params: { ...params, refresh }, timeout: 90000 })
      .then(r => { if (my === seq.current) { setS(r.data); onDone?.(); } })
      .catch(e => my === seq.current && setS({ unavailable: true, message: formatApiError(e) }))
      .finally(() => my === seq.current && setBusy(false));
  }, [customerId, params.period, params.date_from, params.date_to]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (params.period !== "custom" || (params.date_from && params.date_to)) load(false); }, [load]); // eslint-disable-line react-hooks/exhaustive-deps
  const Ev = ({ ev }) => (ev || []).map(e => { const to = linkFor(e.source, e.id, e.ref);
    return to ? <Link key={e.ref} to={to} className="ml-1 text-[10px] underline text-[#DC2626]">{e.ref}</Link> : <span key={e.ref} className="ml-1 text-[10px] text-[#8A8780]">{e.ref}</span>; });
  const List = ({ title, items, tone }) => !items?.length ? null : (
    <div><div className={`text-[10px] uppercase tracking-[0.16em] font-bold ${tone}`}>{title}</div>
      <ul className="mt-1 space-y-1 text-sm">{items.map((it, i) => <li key={i}>• {it.text}<Ev ev={it.evidence} /></li>)}</ul></div>);
  return (
    <section className={`${card} p-4 border-[#DC2626]/40`} data-testid="ai360-summary">
      <div className="flex items-center gap-2">
        <Sparkle size={16} weight="fill" className="text-[#DC2626]" />
        <span className="font-heading text-base flex-1">AI Executive Summary</span>
        {s?.generated_at && <span className="text-[10px] text-[#8A8780]">{s.cached ? "Saved" : "Generated"} {new Date(s.generated_at).toLocaleString()}</span>}
        <button onClick={() => load(true)} disabled={busy || (params.period === "custom" && !(params.date_from && params.date_to))} data-testid="ai360-refresh" className="h-8 px-2 border border-[#E5E2D9] rounded-md text-xs inline-flex items-center gap-1 disabled:opacity-50">
          <ArrowClockwise size={12} className={busy ? "animate-spin" : ""} /> Refresh</button>
      </div>
      {busy && !s ? <div className="mt-3 text-sm text-[#8A8780] animate-pulse">Analysing…</div>
        : s?.unavailable ? <div className="mt-3 text-sm text-[#7A5A11] bg-[#FEF3C7] rounded p-2" data-testid="ai360-ai-unavailable">{s.message}</div>
        : s && <div className="mt-3 space-y-3"><p className="text-sm text-[#1A1A1A]" data-testid="ai360-overview">{s.overview}</p>
          <div className="grid md:grid-cols-3 gap-4"><List title="Key wins" items={s.wins} tone="text-[#15803D]" />
            <List title="Problems" items={s.problems} tone="text-[#B91C1C]" /><List title="How to make them happy" items={s.actions} tone="text-[#0B2B66]" /></div></div>}
    </section>
  );
}

function Actions({ customerId, tick }) {
  const [rows, setRows] = useState([]);
  const [people, setPeople] = useState([]);
  const load = useCallback(() => api.get(`/customers/${customerId}/ai-analytics/actions`).then(r => setRows(r.data)).catch(() => {}), [customerId]);
  useEffect(() => { load(); }, [load, tick]);
  useEffect(() => { api.get(`/customers/${customerId}/ai-analytics/assignees`).then(r => setPeople(r.data)).catch(() => {}); }, [customerId]);
  const send = async (a, body) => {
    try { await api.patch(`/customers/${customerId}/ai-analytics/actions/${a.id}`, body); load(); } catch (e) { toast.error(formatApiError(e)); }
  };
  const patch = (a, status) => {
    const note = window.prompt(`Note for "${status}" (optional)`);
    if (note === null) return;
    send(a, { status, note });
  };
  return (
    <Section id="actions" title="AI Recommendations & Action Tracking">
      {!rows.length ? <div className="text-xs text-[#8A8780] italic">Recommendations appear after the AI summary runs.</div> :
        <div className="divide-y divide-[#F0EEE7]">{rows.map(a => (
          <div key={a.id} className="py-2 flex items-center gap-2 text-sm" data-testid={`ai360-action-${a.id}`}>
            <span className={`flex-1 ${a.status !== "open" ? "line-through text-[#8A8780]" : ""}`}>{a.text}
              {a.assigned_to_name && <span className="ml-2 text-[10px] text-[#0B2B66]" data-testid={`ai360-action-assignee-${a.id}`}>→ {a.assigned_to_name}</span>}
              {a.history?.length > 0 && (() => { const h = a.history.at(-1); return <span className="ml-2 text-[10px] text-[#8A8780]">{h.status ? `marked ${h.status}` : h.assigned_to_name ? `assigned to ${h.assigned_to_name}` : "updated"} by {h.by}{h.note ? ` · ${h.note}` : ""}</span>; })()}</span>
            <select value={a.assigned_to || ""} onChange={e => e.target.value && send(a, { assigned_to: e.target.value })}
              className="h-7 px-1 border border-[#E5E2D9] rounded text-[11px] max-w-[140px]" data-testid={`ai360-action-assign-${a.id}`}>
              <option value="">Assign…</option>{people.map(p => <option key={p.id} value={p.id}>{p.name || p.email} ({p.role})</option>)}</select>
            {a.status === "open" ? <>
              <button onClick={() => patch(a, "done")} data-testid={`ai360-action-done-${a.id}`} className="text-[#15803D]"><CheckCircle size={18} /></button>
              <button onClick={() => patch(a, "dismissed")} data-testid={`ai360-action-dismiss-${a.id}`} className="text-[#8A8780]"><XCircle size={18} /></button>
            </> : <button onClick={() => patch(a, "open")} className="text-[11px] underline" data-testid={`ai360-action-reopen-${a.id}`}>Reopen</button>}
          </div>))}</div>}
    </Section>
  );
}

export default function AiAnalyticsTab({ customerId, customerName }) {
  const [period, setPeriod] = useState("90d");
  const [custom, setCustom] = useState({ from: "", to: "" });
  const [a, setA] = useState(null);
  const [err, setErr] = useState("");
  const [tick, setTick] = useState(0);
  const [loading, setLoading] = useState(false);
  const params = period === "custom" ? { period, date_from: custom.from, date_to: custom.to } : { period };
  useEffect(() => {
    if (period === "custom" && !(custom.from && custom.to)) return;
    let live = true;
    setErr(""); setLoading(true);
    api.get(`/customers/${customerId}/ai-analytics`, { params, timeout: 60000 })
      .then(r => live && setA(r.data)).catch(e => live && setErr(formatApiError(e))).finally(() => live && setLoading(false));
    return () => { live = false; };
  }, [customerId, period, custom.from, custom.to]); // eslint-disable-line react-hooks/exhaustive-deps

  const csv = async () => {
    try { const r = await api.get(`/customers/${customerId}/ai-analytics/export.csv`, { params, responseType: "blob" });
      saveBlob(r.data, `ai-analytics_${a?.customer?.code || customerId}.csv`); } catch (e) { toast.error(formatApiError(e)); }
  };
  const pdf = () => {
    const d = new jsPDF({ orientation: "landscape", unit: "mm", format: "a4" });
    d.setFontSize(14); d.text(`AI Service Analytics · ${customerName} (${a.customer.code || ""})`, 12, 12);
    d.setFontSize(8); d.text(`Period ${a.period.from || "lifetime"} to ${a.period.to} · generated ${new Date(a.generated_at).toLocaleString()} · health ${a.health.score}/100 (${a.health.status}) · ${a.health.formula}`, 12, 18);
    const sv = a.service, sp = a.spending;
    autoTable(d, { startY: 22, head: [["Metric", "Value"]], styles: { fontSize: 8 }, body: [
      ["Services (verified + billed only)", sv.total], ["Labels", JSON.stringify(sv.labels)], ["Last service / invoice", `${sv.last_service || "—"} / ${sv.last_invoice || "—"}`],
      ["Avg gap / avg delay / on-time", `${sv.avg_gap_days ?? "—"} d / ${sv.avg_delay_days ?? "—"} d / ${sv.on_time_pct ?? "—"}%`],
      ["Lifetime spend / outstanding", `${inr(sp.lifetime)} / ${inr(sp.outstanding)}`], ["Ageing", JSON.stringify(sp.ageing)],
      ["Tickets open/closed", `${a.tickets.open}/${a.tickets.closed}`], ["Predicted next service (not a booking)", a.upcoming.predicted_next || "—"],
      ["Sources", "service_requests, tasks, invoices, health_bookings (service names only), partner_orders, qr_bags, tickets, wallet, app events"],
      ["Excluded", "clinical results, prescriptions, clinical notes, phone numbers, addresses"],
      ["Definitions", "Delay = days from scheduled date to completion · On-time = completed on/before scheduled date · Billed only = invoice with no service proof · Predicted = last service + average gap"],
      ["App engagement", a.engagement.note]] });
    autoTable(d, { startY: d.lastAutoTable.finalY + 4, head: [["Date", "Ref", "Source", "Module", "Label", "Status", "Delay", "Staff", "Amount"]], styles: { fontSize: 7 },
      body: a.records.map(r => [r.date, r.ref, r.source, r.module, r.label, r.status, r.delay_days ?? "", r.staff_assigned || "", r.amount || ""]) });
    d.save(`ai-analytics_${a.customer.code || customerId}.pdf`);
    api.post(`/customers/${customerId}/ai-analytics/export-log`).catch(() => {});
  };

  if (err) return <div className="p-4 text-sm text-[#7A2E18]" data-testid="ai360-error">{err}</div>;
  if (!a) return <div className="p-4 text-sm text-[#8A8780] animate-pulse">Loading analytics…</div>;
  const sv = a.service, sp = a.spending, [stLabel, stColor] = STATUS[a.health.status];
  const nav = [["summary", "Summary"], ["service", "Service"], ["hygiene", "Hygiene"], ["health", "Health"], ["spend", "Spending"], ["staff", "Staff"], ["tickets", "Tickets"], ["engage", "App"], ["upcoming", "Upcoming"], ["actions", "Actions"]];
  return (
    <div className="space-y-4" data-testid="ai360-tab">
      <div className="sticky top-0 z-10 bg-[#F7F6F2]/95 backdrop-blur py-2 flex items-center gap-2 flex-wrap">
        {nav.map(([k, l]) => <a key={k} href={`#ai360-${k}`} data-testid={`ai360-nav-${k}`} onClick={e => { e.preventDefault(); document.getElementById(`ai360-${k}`)?.scrollIntoView({ behavior: "smooth", block: "start" }); }} className="text-[11px] px-2 py-1 rounded-full border border-[#E5E2D9] bg-white">{l}</a>)}
        <div className="ml-auto flex items-center gap-2">
          {loading && <span className="text-[11px] text-[#8A8780] animate-pulse" data-testid="ai360-loading">Updating…</span>}
          <select value={period} onChange={e => { setPeriod(e.target.value); if (e.target.value === "custom" && !custom.to) setCustom(c => ({ ...c, to: new Date().toISOString().slice(0, 10) })); }} className="h-8 px-2 border border-[#E5E2D9] rounded-md text-xs" data-testid="ai360-period">
            {PERIODS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
          {period === "custom" && <><input type="date" value={custom.from} onChange={e => setCustom({ ...custom, from: e.target.value })} className="h-8 px-1 border rounded text-xs" data-testid="ai360-from" />
            <input type="date" value={custom.to} onChange={e => setCustom({ ...custom, to: e.target.value })} className="h-8 px-1 border rounded text-xs" data-testid="ai360-to" /></>}
          <button onClick={pdf} data-testid="ai360-pdf" className="h-8 px-2 border border-[#1A1A1A] rounded-md text-xs inline-flex items-center gap-1"><DownloadSimple size={12} />PDF</button>
          <button onClick={csv} data-testid="ai360-csv" className="h-8 px-2 border border-[#1A1A1A] rounded-md text-xs inline-flex items-center gap-1"><DownloadSimple size={12} />CSV</button>
        </div>
      </div>
      <div id="ai360-summary" className="grid md:grid-cols-[180px_1fr] gap-4">
        <div className={`${card} p-4 text-center`} data-testid="ai360-health">
          <div className="text-[10px] uppercase tracking-[0.16em] text-[#8A8780]">Health score</div>
          <div className="font-heading text-5xl mt-1" style={{ color: stColor }}>{a.health.score}</div>
          <div className="text-sm font-bold" style={{ color: stColor }}>{stLabel}</div>
          <div className="text-[9px] text-[#8A8780] mt-2">{a.health.formula}</div>
        </div>
        <Summary customerId={customerId} params={params} onDone={() => setTick(t => t + 1)} />
      </div>
      <Section id="service" title="Service History & Frequency" q={sv.quality} records={a.records}>
        <div className="flex flex-wrap gap-1">{Object.entries(sv.labels).map(([k, n]) => <span key={k} className="inline-flex items-center gap-1"><Badge label={k} /><span className="text-xs">{n}</span></span>)}</div>
        <div className="grid grid-cols-2 md:grid-cols-6 gap-2">
          <Stat label="Services" value={sv.total} sub="verified + billed only" /><Stat label="Last service" value={sv.last_service || "—"} sub={sv.days_since_service != null ? `${sv.days_since_service} days ago` : ""} />
          <Stat label="Last invoice" value={sv.last_invoice || "—"} sub={sv.days_since_invoice != null ? `${sv.days_since_invoice} days ago` : ""} />
          <Stat label="Avg gap" value={sv.avg_gap_days != null ? `${sv.avg_gap_days} d` : "—"} /><Stat label="Avg / max delay" value={sv.avg_delay_days != null ? `${sv.avg_delay_days} / ${sv.max_delay_days} d` : "—"} />
          <Stat label="On-time" value={sv.on_time_pct != null ? `${sv.on_time_pct}%` : "—"} sub={`cancel ${sv.cancel_rate_pct ?? 0}% · resched ${sv.reschedule_rate_pct ?? 0}%`} />
        </div>
        <div className="grid md:grid-cols-2 gap-4"><div><div className="text-[10px] uppercase text-[#8A8780] mb-1">Services per month</div><Bars data={sv.per_month} /></div>
          <div><div className="text-[10px] uppercase text-[#8A8780] mb-1">Per module</div><Bars data={sv.per_module} /></div></div>
      </Section>
      <Section id="hygiene" title="Hygiene Collection" q={a.hygiene.quality}>
        <div className="grid grid-cols-2 md:grid-cols-4 gap-2"><Stat label="QR bags scanned" value={a.hygiene.bags_scanned} /><Stat label="Missed" value={a.hygiene.missed} />
          <Stat label="Package" value={a.hygiene.package || "—"} /><Stat label="Zone days" value={(a.hygiene.service_days || []).join?.(", ") || "—"} /></div>
        <Bars data={a.hygiene.weight_by_type} />{a.hygiene.flags.map(f => <div key={f} className="text-xs text-[#B91C1C]">⚑ {f}</div>)}
      </Section>
      <Section id="health" title="Health Services (service names only — no clinical data)" q={a.health_services.quality} records={a.health_services.items}>
        <div className="grid grid-cols-2 md:grid-cols-4 gap-2">{Object.entries(a.health_services.bookings).map(([k, n]) => <Stat key={k} label={k} value={n} />)}<Stat label="Orders" value={a.health_services.orders} /></div>
      </Section>
      <Section id="spend" title="Invoice, Wallet & Spending" q={sp.quality}>
        <div className="grid grid-cols-2 md:grid-cols-5 gap-2"><Stat label="Spend" value={inr(sp.lifetime)} sub={`${sp.invoices} invoices`} /><Stat label="Avg invoice" value={inr(sp.avg_invoice)} />
          <Stat label="Outstanding" value={inr(sp.outstanding)} /><Stat label="Wallet balance" value={inr(sp.wallet_balance)} /><Stat label="Discounts / prepaid" value={`${inr(sp.discounts)} / ${inr(sp.prepaid)}`} /></div>
        <div className="grid md:grid-cols-3 gap-4"><div><div className="text-[10px] uppercase text-[#8A8780] mb-1">Monthly spend</div><Bars data={sp.per_month} money /></div>
          <div><div className="text-[10px] uppercase text-[#8A8780] mb-1">Dues ageing</div><Bars data={sp.ageing} money /></div>
          <div><div className="text-[10px] uppercase text-[#8A8780] mb-1">Wallet movements</div><Bars data={sp.wallet} money /></div></div>
        <div className="text-[10px] text-[#8A8780]">{sp.note}</div>
      </Section>
      <Section id="staff" title="Staff Interaction" q={a.staff.quality}><Bars data={a.staff.visits_by_staff} /></Section>
      <Section id="tickets" title="Tickets, Complaints & Resolution" q={a.tickets.quality}>
        <div className="grid grid-cols-2 md:grid-cols-5 gap-2"><Stat label="Tickets" value={a.tickets.total} /><Stat label="Open" value={a.tickets.open} /><Stat label="Closed" value={a.tickets.closed} />
          <Stat label="Avg resolve" value={a.tickets.avg_resolution_hours != null ? `${a.tickets.avg_resolution_hours} h` : "—"} /><Stat label="Chats" value={a.tickets.chats} /></div>
        <Bars data={a.tickets.themes} />
      </Section>
      <Section id="engage" title="App Engagement" q={a.engagement.quality}>
        <div className="grid grid-cols-2 md:grid-cols-3 gap-2"><Stat label="Active days" value={a.engagement.active_days} /><Stat label="Last opened" value={a.engagement.last_opened ? new Date(a.engagement.last_opened).toLocaleString() : "—"} />
          <Stat label="Tracking" value={a.engagement.tracked_since ? "On" : "Starting"} sub={a.engagement.note} /></div>
        <div className="grid md:grid-cols-2 gap-4"><Bars data={a.engagement.top_screens} /><Bars data={a.engagement.minutes_by_screen} /></div>
      </Section>
      <Section id="upcoming" title="Upcoming Services & Predictions">
        <div className="grid md:grid-cols-2 gap-4"><div><div className="text-[10px] uppercase text-[#8A8780] mb-1">Confirmed</div>
          {a.upcoming.confirmed.length ? a.upcoming.confirmed.map(r => <div key={r.id} className="text-sm">{r.date} · {r.ref} <Badge label="scheduled" /></div>) : <div className="text-xs italic text-[#8A8780]">None booked.</div>}</div>
          <div data-testid="ai360-predicted"><div className="text-[10px] uppercase text-[#8A8780] mb-1">Predicted next service</div>
            <div className="text-sm">{a.upcoming.predicted_next || "—"} <span className="px-2 py-0.5 rounded text-[10px] font-semibold uppercase bg-[#F5F3FF] text-[#6D28D9]">Predicted</span></div>
            <div className="text-[10px] text-[#8A8780]">{a.upcoming.predicted_note}</div></div></div>
      </Section>
      <Actions customerId={customerId} tick={tick} />
    </div>
  );
}
