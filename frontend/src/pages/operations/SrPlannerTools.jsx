import React, { useMemo, useState } from "react";
import { toast } from "sonner";
import { api, formatApiError } from "../../lib/api";
import { dmy } from "../../lib/dates";

const sel = "h-8 px-2 border border-[#E5E2D9] rounded-md text-[11px] bg-white";
const opts = (rows, id, name) => {
  const m = new Map();
  rows.forEach((r) => r[id] && m.set(r[id], r[name] || r[id]));
  return [...m.entries()].sort((a, b) => String(a[1]).localeCompare(String(b[1])));
};

export const EMPTY_PF = { source: "all", staff: "", prepaid: "", districts: [], lsgd: "", zone: "" };

export function applyPlannerFilters(rows, f) {
  return rows.filter((r) => (!f.staff || r.assigned_staff_id === f.staff || r.responsible_field_staff_id === f.staff)
    && (!f.prepaid || (f.prepaid === "yes") === !!r.prepaid)
    && (!f.districts.length || f.districts.includes(r.district_id))
    && (!f.lsgd || r.lsgd_id === f.lsgd)
    && (!f.zone || r.zone_id === f.zone));
}

export function PlannerFilterBar({ rows, staff, f, setF }) {
  const set = (k) => (v) => setF((p) => ({ ...p, [k]: v }));
  const o = useMemo(() => ({
    d: opts(rows, "district_id", "district_name"),
    l: opts(rows.filter((r) => !f.districts.length || f.districts.includes(r.district_id)), "lsgd_id", "lsgd_name"),
    z: opts(rows, "zone_id", "zone_name"),
  }), [rows, f.districts]);
  const toggleD = (id) => set("districts")(f.districts.includes(id) ? f.districts.filter((x) => x !== id) : [...f.districts, id]);
  return (
    <div className="flex flex-wrap items-center gap-1.5 px-4 py-2 border-b border-[#E5E2D9] bg-[#FAFAF7]" data-testid="srp-filter-bar">
      <div className="inline-flex rounded-md border border-[#E5E2D9] overflow-hidden">
        {[["all", "All"], ["customer", "Customer-made"], ["staff", "Staff-created"]].map(([k, l]) => (
          <button key={k} onClick={() => set("source")(k)} data-testid={`srp-source-${k}`}
                  className={`h-8 px-2.5 text-[11px] font-medium ${f.source === k ? "bg-[#7A2E18] text-white" : "bg-white text-[#5C5A55] hover:bg-[#F7F6F2]"}`}>{l}</button>
        ))}
      </div>
      <select value={f.staff} onChange={(e) => set("staff")(e.target.value)} className={sel} data-testid="srp-f-staff">
        <option value="">Any field staff</option>
        {staff.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
      </select>
      <select value={f.prepaid} onChange={(e) => set("prepaid")(e.target.value)} className={sel} data-testid="srp-f-prepaid">
        <option value="">Prepaid: any</option><option value="yes">Prepaid</option><option value="no">Not prepaid</option>
      </select>
      <details className="relative" data-testid="srp-f-districts">
        <summary className={`${sel} list-none inline-flex items-center cursor-pointer`}>
          {f.districts.length ? `${f.districts.length} district${f.districts.length > 1 ? "s" : ""}` : "All districts"}
        </summary>
        <div className="absolute z-[1000] mt-1 bg-white border border-[#E5E2D9] rounded-md shadow-lg p-2 max-h-60 overflow-y-auto min-w-[180px]">
          {o.d.length === 0 && <div className="text-[11px] text-[#8A8780]">No districts</div>}
          {o.d.map(([id, n]) => (
            <label key={id} className="flex items-center gap-1.5 text-[11px] py-0.5">
              <input type="checkbox" checked={f.districts.includes(id)} onChange={() => toggleD(id)} data-testid={`srp-f-district-${id}`}/>{n}
            </label>
          ))}
        </div>
      </details>
      <select value={f.lsgd} onChange={(e) => set("lsgd")(e.target.value)} className={sel} data-testid="srp-f-lsgd">
        <option value="">All LSGDs</option>{o.l.map(([id, n]) => <option key={id} value={id}>{n}</option>)}
      </select>
      <select value={f.zone} onChange={(e) => set("zone")(e.target.value)} className={sel} data-testid="srp-f-zone">
        <option value="">All health zones</option>{o.z.map(([id, n]) => <option key={id} value={id}>{n}</option>)}
      </select>
      <button onClick={() => setF((p) => ({ ...EMPTY_PF, source: p.source }))} data-testid="srp-f-clear"
              className="h-8 px-2 text-[11px] text-[#7A2E18] hover:underline">Clear filters</button>
    </div>
  );
}

export const kmBetween = (a, b) => {
  const R = 6371, rad = Math.PI / 180;
  const dLat = (b.lat - a.lat) * rad, dLng = (b.lng - a.lng) * rad;
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(a.lat * rad) * Math.cos(b.lat * rad) * Math.sin(dLng / 2) ** 2;
  return 2 * R * Math.asin(Math.sqrt(h));
};

export function RadiusPicker({ rows, onApply, radius, setRadius }) {
  const customers = useMemo(() => {
    const m = new Map();
    rows.forEach((r) => r.customer_location && r.customer_id && !m.has(r.customer_id)
      && m.set(r.customer_id, { id: r.customer_id, name: r.customer_name, loc: r.customer_location }));
    return [...m.values()].sort((a, b) => (a.name || "").localeCompare(b.name || ""));
  }, [rows]);
  const [msg, setMsg] = useState("");
  const apply = () => {
    const c = customers.find((x) => x.id === radius.customerId);
    const km = Number(radius.km);
    if (!c || !(km > 0)) return toast.error("Choose a customer and a radius in km");
    const located = rows.filter((r) => r.customer_location);
    const hits = located.filter((r) => kmBetween(c.loc, r.customer_location) <= km);
    const noLoc = rows.length - located.length;
    onApply(hits, { lat: c.loc.lat, lng: c.loc.lng, km });
    setMsg(`${hits.length} request${hits.length === 1 ? "" : "s"} within ${km} km of ${c.name}${noLoc ? ` · ${noLoc} left out (no location)` : ""}`);
  };
  return (
    <div className="space-y-1.5" data-testid="srp-radius">
      <div className="text-[10px] uppercase tracking-[0.16em] text-[#8A8780]">Select by radius</div>
      <div className="flex gap-1">
        <select value={radius.customerId} onChange={(e) => setRadius((r) => ({ ...r, customerId: e.target.value }))}
                className={`${sel} flex-1 min-w-0`} data-testid="srp-radius-customer">
          <option value="">Choose customer</option>
          {customers.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
        </select>
        <input type="number" min="0.1" step="0.1" value={radius.km} onChange={(e) => setRadius((r) => ({ ...r, km: e.target.value }))}
               className={`${sel} w-16`} data-testid="srp-radius-km" placeholder="km"/>
        <button onClick={apply} data-testid="srp-radius-apply"
                className="h-8 px-2 rounded-md bg-[#2D5A27] text-white text-[11px] font-semibold shrink-0">Select</button>
      </div>
      {msg && <div className="text-[11px] text-[#2D5A27] font-medium" data-testid="srp-radius-result">{msg}</div>}
    </div>
  );
}

const ACTIONS = [
  ["schedule", "Schedule", "Set a date (and slot) on requests not yet scheduled."],
  ["reschedule", "Reschedule", "Move already scheduled requests to a new date or slot."],
  ["assign", "Assign field staff", "Set date and field staff in the route's stop order; requests reach the staff app."],
  ["reassign", "Reassign", "Move scheduled requests to another field staff; both staff apps update."],
];

export function BulkActionBar({ ids, etas, staff, onDone }) {
  const [act, setAct] = useState(null);
  const [form, setForm] = useState({ date: "", slot: "", staff_id: "", reason: "" });
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState(null);
  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.value }));
  const needDate = act && act !== "reassign";
  const needStaff = act === "assign" || act === "reassign";
  const needReason = act === "reschedule" || act === "reassign";
  const run = async () => {
    setBusy(true);
    try {
      const r = await api.post("/operations/sr-route/bulk-action", {
        action: act, sr_ids: ids, etas: act === "assign" ? etas : [], date: form.date || null,
        slot: act === "assign" ? null : form.slot || null,
        staff_id: needStaff ? form.staff_id || null : null,
        reason: needReason ? form.reason.trim() || null : null,
      });
      setResult(r.data); setAct(null);
      toast.success(`${r.data.ok_count} done · ${r.data.skipped.length} skipped`);
      onDone?.();
    } catch (e) { toast.error(formatApiError(e)); }
    setBusy(false);
  };
  return (
    <div className="border-t border-[#E5E2D9] bg-white px-3 py-2 space-y-2" data-testid="srp-bulk-bar">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-xs font-semibold text-[#1A1A1A]" data-testid="srp-bulk-count">{ids.length} selected</span>
        {ACTIONS.map(([k, l]) => (
          <button key={k} disabled={!ids.length} onClick={() => {
            if (ids.length > 200) return toast.error("Select up to 200 requests per bulk action");
            setForm({ date: "", slot: "", staff_id: "", reason: "" }); setAct(k); setResult(null);
          }} data-testid={`srp-bulk-${k}`}
                  className="h-8 px-3 rounded-md border border-[#2D5A27] text-[#2D5A27] text-[11px] font-semibold hover:bg-[#F0F7EE] disabled:opacity-40">{l}</button>
        ))}
      </div>
      {result && (
        <div className="text-[11px] rounded-md border border-[#B5D5AC] bg-[#F0F7EE] p-2" data-testid="srp-bulk-result">
          <b>{result.ok_count} done</b> · {result.skipped.length} skipped
          {result.skipped.length > 0 && (
            <ul className="mt-1 max-h-24 overflow-y-auto text-[#7A2E18]">
              {result.skipped.map((s) => <li key={s.id}>{s.request_no || s.id}: {s.reason}</li>)}
            </ul>
          )}
        </div>
      )}
      {act && (
        <div className="fixed inset-0 z-[1100] bg-black/40 flex items-center justify-center" data-testid="srp-bulk-dialog">
          <div className="bg-white rounded-lg w-[420px] p-4 space-y-3 shadow-2xl">
            <div className="font-heading text-base">{ACTIONS.find((a) => a[0] === act)[1]} · {ids.length} request{ids.length === 1 ? "" : "s"}</div>
            <p className="text-[11px] text-[#5C5A55]">{ACTIONS.find((a) => a[0] === act)[2]} Completed and cancelled requests are skipped.</p>
            {needDate && <label className="block text-[10px] uppercase tracking-[0.14em] text-[#8A8780]">Date
              <input type="date" value={form.date} onChange={set("date")} className={`${sel} w-full h-9`} data-testid="srp-bulk-date"/></label>}
            {act === "reassign" && <label className="block text-[10px] uppercase tracking-[0.14em] text-[#8A8780]">New date (optional)
              <input type="date" value={form.date} onChange={set("date")} className={`${sel} w-full h-9`} data-testid="srp-bulk-date"/></label>}
            {act !== "assign" && <label className="block text-[10px] uppercase tracking-[0.14em] text-[#8A8780]">Slot (optional)
              <input value={form.slot} onChange={set("slot")} placeholder="e.g. 09:00-12:00" className={`${sel} w-full h-9`} data-testid="srp-bulk-slot"/></label>}
            {needStaff && <label className="block text-[10px] uppercase tracking-[0.14em] text-[#8A8780]">Field staff
              <select value={form.staff_id} onChange={set("staff_id")} className={`${sel} w-full h-9`} data-testid="srp-bulk-staff">
                <option value="">Choose staff</option>{staff.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
              </select></label>}
            {needReason && <label className="block text-[10px] uppercase tracking-[0.14em] text-[#8A8780]">Reason
              <input value={form.reason} onChange={set("reason")} className={`${sel} w-full h-9`} data-testid="srp-bulk-reason"/></label>}
            {act === "assign" && etas.length > 0 && <p className="text-[11px] text-[#2D5A27]">Using the optimized stop order and ETAs.</p>}
            <div className="flex justify-end gap-2">
              <button onClick={() => setAct(null)} className="h-9 px-3 rounded-md border border-[#E5E2D9] text-xs" data-testid="srp-bulk-cancel">Cancel</button>
              <button onClick={run} disabled={busy || (needDate && !form.date) || (needStaff && !form.staff_id) || (needReason && form.reason.trim().length < 3)}
                      className="h-9 px-4 rounded-md bg-[#2D5A27] text-white text-xs font-semibold disabled:opacity-50" data-testid="srp-bulk-confirm">
                {busy ? "Working…" : `Confirm${form.date ? ` · ${dmy(form.date)}` : ""}`}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
