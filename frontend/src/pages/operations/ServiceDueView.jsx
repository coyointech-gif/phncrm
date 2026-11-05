import React, { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { toast } from "sonner";
import { api, formatApiError } from "../../lib/api";
import { useAuth } from "../../lib/auth";

const MODES = [["due", "No service for N days"], ["open_delayed", "Open SR delayed"], ["customer_requested", "Customer-requested SRs"]];
const PRIO_CLS = { EMERGENCY: "bg-[#7F1D1D] text-white", URGENT: "bg-[#DC2626] text-white", HIGH: "bg-[#F59E0B] text-white", NORMAL: "bg-[#E5E7EB] text-[#374151]" };
const sel = "h-9 px-2 border border-[#E5E2D9] rounded-md text-xs bg-white";
const today = () => new Date().toISOString().slice(0, 10);

function Analysis({ a, zoneName }) {
  const max = Math.max(1, ...a.buckets.map(b => b.count));
  return (
    <div className="grid md:grid-cols-4 gap-3" data-testid="due-analysis">
      <div className="md:col-span-2 bg-white border border-[#E5E2D9] rounded-lg p-3">
        <div className="text-[10px] uppercase tracking-[0.2em] text-[#5C5A55] mb-2">Days since last service (all active customers)</div>
        {a.buckets.map(b => (
          <div key={b.label} className="flex items-center gap-2 text-xs mb-1" data-testid={`due-bucket-${b.label}`}>
            <span className="w-14 text-[#5C5A55]">{b.label}</span>
            <div className="flex-1 h-3 bg-[#F3F1EA] rounded"><div className="h-3 rounded bg-[#2D5A27]" style={{ width: `${(b.count / max) * 100}%` }} /></div>
            <span className="w-10 text-right font-mono">{b.count}</span>
          </div>))}
      </div>
      <div className="bg-white border border-[#E5E2D9] rounded-lg p-3 text-xs space-y-1">
        <div className="text-[10px] uppercase tracking-[0.2em] text-[#5C5A55] mb-1">This list (filters applied)</div>
        <div><b className="text-lg" data-testid="due-matched">{a.matched}</b> customers · avg {a.avg_days_since} days since service</div>
        <div>Open SRs by priority: {Object.entries(a.open_by_priority).map(([k, v]) => <span key={k} className={`ml-1 px-1.5 rounded ${PRIO_CLS[k] || ""}`}>{k} {v}</span>)}</div>
        <div>Customer-requested open: <b>{a.customer_requested_open}</b></div>
      </div>
      <div className="bg-white border border-[#E5E2D9] rounded-lg p-3 text-xs">
        <div className="text-[10px] uppercase tracking-[0.2em] text-[#5C5A55] mb-1">Top zones / staff in list</div>
        {a.by_zone.slice(0, 4).map(([z, n]) => <div key={z} className="flex justify-between"><span className="truncate">{zoneName(z)}</span><b>{n}</b></div>)}
        <div className="border-t border-[#F0EEE7] my-1" />
        {a.by_staff.slice(0, 4).map(([s, n]) => <div key={s} className="flex justify-between"><span className="truncate">{s}</span><b>{n}</b></div>)}
      </div>
    </div>
  );
}

function BulkBar({ ids, staff, onDone }) {
  const [f, setF] = useState({ staff_id: "", date: today(), priority: "NORMAL" });
  const [busy, setBusy] = useState(false);
  const run = async () => {
    if (!window.confirm(`Create ${ids.length} service request(s) for ${f.date}?`)) return;
    setBusy(true);
    try {
      const r = await api.post("/operations/service-due/create-srs", { customer_ids: ids, ...f, staff_id: f.staff_id || null }, { timeout: 120000 });
      toast.success(`${r.data.created.length} SR(s) created`);
      const warn = r.data.created.filter(x => x.warning);
      if (warn.length) toast.warning(`${warn.length} created but not scheduled — open them to schedule`);
      if (r.data.failed.length) toast.error(`${r.data.failed.length} skipped: ${r.data.failed.slice(0, 3).map(x => `${x.name || x.customer_id} (${x.error})`).join("; ")}`, { duration: 9000 });
      onDone();
    } catch (e) { toast.error(formatApiError(e)); } finally { setBusy(false); }
  };
  return (
    <div className="sticky top-0 z-20 flex flex-wrap items-center gap-2 p-3 rounded-lg bg-[#0F1F0C] text-white" data-testid="due-bulk-bar">
      <b className="text-sm">{ids.length} selected</b>
      <select value={f.staff_id} onChange={e => setF({ ...f, staff_id: e.target.value })} className={`${sel} text-[#1A1A1A]`} data-testid="due-bulk-staff">
        <option value="">Each customer's responsible staff</option>{staff.map(s => <option key={s.id} value={s.id}>{s.name}</option>)}</select>
      <input type="date" value={f.date} min={today()} onChange={e => setF({ ...f, date: e.target.value })} className={`${sel} text-[#1A1A1A]`} data-testid="due-bulk-date" />
      <select value={f.priority} onChange={e => setF({ ...f, priority: e.target.value })} className={`${sel} text-[#1A1A1A]`} data-testid="due-bulk-priority">
        {Object.keys(PRIO_CLS).reverse().map(p => <option key={p}>{p}</option>)}</select>
      <button onClick={run} disabled={busy || !f.date} data-testid="due-bulk-create" className="ml-auto h-9 px-4 rounded-full bg-[#DC2626] text-xs font-semibold disabled:opacity-50">
        {busy ? "Creating…" : "Assign & create SRs"}</button>
    </div>
  );
}

export default function ServiceDueView({ staff, locations }) {
  const [f, setF] = useState({ mode: "due", days: 30, open_days: 3, staff_id: "", district_id: "", lsgd_id: "", zone_id: "", package_id: "", has_open: "any" });
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(false);
  const [picked, setPicked] = useState(new Set());
  const [packages, setPackages] = useState([]);
  const [tick, setTick] = useState(0);
  const { user } = useAuth();
  const canCreate = ["superadmin", "admin", "manager", "service_coordinator"].includes(user?.role);
  useEffect(() => { api.get("/packages").then(r => setPackages(r.data || [])).catch(() => {}); }, []);
  useEffect(() => {
    let live = true; setLoading(true);
    const params = { ...Object.fromEntries(Object.entries(f).filter(([, v]) => v !== "")), ...(tick ? { fresh: true } : {}) };
    const t = setTimeout(() => api.get("/operations/service-due", { params, timeout: 60000 })
      .then(r => { if (live) { setData(r.data); setPicked(new Set()); } }).catch(e => live && toast.error(formatApiError(e)))
      .finally(() => live && setLoading(false)), 300);
    return () => { live = false; clearTimeout(t); };
  }, [f, tick]);
  const zoneName = useMemo(() => { const m = Object.fromEntries((locations.zones || []).map(z => [z.id, z.name])); return id => m[id] || (id === "none" ? "No zone" : "—"); }, [locations.zones]);
  const lsgds = f.district_id ? locations.lsgds.filter(l => l.parent_id === f.district_id) : locations.lsgds;
  const rows = data?.rows || [];
  const staffOpts = useMemo(() => {
    const m = new Map(staff.map(s => [s.id, s.name]));
    rows.forEach(r => r.responsible_field_staff_id && !m.has(r.responsible_field_staff_id) && m.set(r.responsible_field_staff_id, r.responsible_field_staff_name || "Unknown staff"));
    if (f.staff_id && !m.has(f.staff_id)) m.set(f.staff_id, "Selected staff");
    return [...m].map(([id, name]) => ({ id, name }));
  }, [staff, rows, f.staff_id]);
  const toggle = id => setPicked(p => { const n = new Set(p); n.has(id) ? n.delete(id) : n.add(id); return n; });
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value, ...(k === "district_id" ? { lsgd_id: "" } : {}) });
  return (
    <div className="space-y-4" data-testid="service-due-view">
      <div className="flex flex-wrap gap-2">{MODES.map(([k, l]) => (
        <button key={k} onClick={() => setF({ ...f, mode: k })} data-testid={`due-mode-${k}`}
          className={`h-8 px-3 rounded-full text-xs font-semibold border ${f.mode === k ? "bg-[#2D5A27] text-white border-[#2D5A27]" : "bg-white border-[#E5E2D9]"}`}>{l}</button>))}
      </div>
      <div className="flex flex-wrap items-center gap-2">
        {f.mode === "due" && <label className="text-xs">No service for ≥ <input type="number" min="0" value={f.days} onChange={set("days")} className={`${sel} w-16`} data-testid="due-days" /> days</label>}
        {f.mode === "open_delayed" && <label className="text-xs">Open SR older than ≥ <input type="number" min="0" value={f.open_days} onChange={set("open_days")} className={`${sel} w-16`} data-testid="due-open-days" /> days</label>}
        <select value={f.staff_id} onChange={set("staff_id")} className={sel} data-testid="due-staff"><option value="">All staff</option>{staffOpts.map(s => <option key={s.id} value={s.id}>{s.name}</option>)}</select>
        <select value={f.district_id} onChange={set("district_id")} className={sel} data-testid="due-district"><option value="">All districts</option>{locations.districts.map(d => <option key={d.id} value={d.id}>{d.name}</option>)}</select>
        <select value={f.lsgd_id} onChange={set("lsgd_id")} className={`${sel} max-w-[180px]`} data-testid="due-lsgd"><option value="">All LSGDs</option>{lsgds.map(l => <option key={l.id} value={l.id}>{l.name}</option>)}</select>
        <select value={f.zone_id} onChange={set("zone_id")} className={sel} data-testid="due-zone"><option value="">All zones</option>{(locations.zones || []).map(z => <option key={z.id} value={z.id}>{z.name}</option>)}</select>
        <select value={f.package_id} onChange={set("package_id")} className={sel} data-testid="due-package"><option value="">All packages</option>{packages.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}</select>
        {f.mode === "due" && <select value={f.has_open} onChange={set("has_open")} className={sel} data-testid="due-has-open">
          <option value="any">With or without open SR</option><option value="no">No open SR</option><option value="yes">Has open SR</option></select>}
        {loading && <span className="text-[11px] text-[#8A8780] animate-pulse">Loading…</span>}
      </div>
      {data && <Analysis a={data.analysis} zoneName={zoneName} />}
      <p className="text-[10px] text-[#8A8780]">{data?.rule}. Showing up to 300.</p>
      <button onClick={() => setTick(t => t + 1)} className="text-[11px] underline text-[#2D5A27]" data-testid="due-refresh">Refresh now</button>
      {canCreate && picked.size > 0 && <BulkBar ids={[...picked]} staff={staff} onDone={() => setTick(t => t + 1)} />}
      <div className="bg-white border border-[#E5E2D9] rounded-lg overflow-x-auto">
        <table className="w-full text-xs" data-testid="due-table">
          <thead className="bg-[#FAFAF7] text-[10px] uppercase tracking-wider text-[#5C5A55]"><tr>
            <th className="p-2">{canCreate && <input type="checkbox" data-testid="due-select-all" checked={rows.length > 0 && picked.size === rows.length}
              onChange={e => setPicked(e.target.checked ? new Set(rows.map(r => r.id)) : new Set())} />}</th>
            {["Customer", "Zone", "Package", "Staff", "Last SR created", "Last SR completed", "Last invoice", "Days no service", "Open SR"].map(h => <th key={h} className="p-2 text-left">{h}</th>)}
          </tr></thead>
          <tbody>{rows.map(r => (
            <tr key={r.id} className="border-t border-[#F0EEE7] hover:bg-[#FAFAF7]" data-testid={`due-row-${r.id}`}>
              <td className="p-2">{canCreate && <input type="checkbox" checked={picked.has(r.id)} onChange={() => toggle(r.id)} data-testid={`due-check-${r.id}`} />}</td>
              <td className="p-2"><Link to={`/customers/${r.id}`} className="font-medium hover:underline">{r.name}</Link><div className="text-[10px] text-[#8A8780]">{r.customer_code} · {r.phone}</div></td>
              <td className="p-2">{zoneName(r.zone_id)}</td>
              <td className="p-2">{r.package_name || <span className="text-[#B91C1C]">None</span>}</td>
              <td className="p-2">{r.responsible_field_staff_name || "—"}</td>
              <td className="p-2">{r.last_sr_created || "—"}</td>
              <td className="p-2">{r.last_sr_completed || "—"}</td>
              <td className="p-2">{r.last_invoice || "—"}</td>
              <td className="p-2 font-mono font-bold" data-testid={`due-days-${r.id}`}>{r.days_since_service ?? "Never"}</td>
              <td className="p-2">{r.open_sr ? <Link to={`/operations/service-requests/${r.open_sr.id}`} className="inline-flex items-center gap-1 hover:underline">
                <span className={`px-1.5 rounded text-[10px] ${PRIO_CLS[r.open_sr.priority] || PRIO_CLS.NORMAL}`}>{r.open_sr.priority || "NORMAL"}</span>
                {r.open_sr.no} · {r.open_age}d{r.open_sr.source === "customer_app" ? " · by customer" : ""}</Link> : "—"}</td>
            </tr>))}
            {!rows.length && !loading && <tr><td colSpan={10} className="p-6 text-center italic text-[#8A8780]">No customers match.</td></tr>}
          </tbody>
        </table>
      </div>
    </div>
  );
}
