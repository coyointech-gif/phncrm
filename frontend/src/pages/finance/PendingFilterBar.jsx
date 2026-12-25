import React, { useMemo, useState } from "react";
import { MagnifyingGlass, X } from "@phosphor-icons/react";

const norm = (s) => String(s || "").toLowerCase();
const digits = (s) => String(s || "").replace(/\D/g, "");

export const EMPTY_PF = { q: "", staff: "", from: "", to: "", sort: "date_desc" };

/** Applies search (name / phone / code / number), field staff, date range and sort to a pending or draft list. */
export function applyPendingFilters(list, f, get) {
  const q = norm(f.q).trim();
  const qd = digits(f.q);
  const out = list.filter((r) => {
    const g = get(r);
    if (q && !(norm(g.name).includes(q) || norm(g.code).includes(q) || norm(g.no).includes(q) || (qd.length >= 3 && digits(g.phone).includes(qd)))) return false;
    if (f.staff && (g.staff || "") !== f.staff) return false;
    const d = (g.date || "").slice(0, 10);
    if (f.from && (!d || d < f.from)) return false;
    if (f.to && (!d || d > f.to)) return false;
    return true;
  });
  const by = {
    date_desc: (a, b) => (get(b).date || "").localeCompare(get(a).date || ""),
    date_asc: (a, b) => (get(a).date || "").localeCompare(get(b).date || ""),
    name: (a, b) => norm(get(a).name).localeCompare(norm(get(b).name)),
    staff: (a, b) => norm(get(a).staff || "~").localeCompare(norm(get(b).staff || "~")),
  }[f.sort];
  return by ? [...out].sort(by) : out;
}

export default function PendingFilterBar({ list, get, value, onChange, testid }) {
  const [open, setOpen] = useState(false);
  const set = (k, v) => onChange({ ...value, [k]: v });
  const staffOpts = useMemo(() => [...new Set(list.map((r) => get(r).staff).filter(Boolean))].sort(), [list, get]);
  const suggestions = useMemo(() => {
    const q = norm(value.q).trim(); const qd = digits(value.q);
    if (q.length < 2) return [];
    const seen = new Set(); const out = [];
    for (const r of list) {
      const g = get(r);
      if (!(norm(g.name).includes(q) || (qd.length >= 3 && digits(g.phone).includes(qd)))) continue;
      const key = `${g.name}|${g.phone}`;
      if (seen.has(key)) continue;
      seen.add(key); out.push(g);
      if (out.length >= 8) break;
    }
    return out;
  }, [list, get, value.q]);
  const active = value.q || value.staff || value.from || value.to || value.sort !== "date_desc";
  const inp = "h-9 rounded-md border border-[#E5E2D9] bg-white px-2.5 text-sm focus:outline-none focus:border-[#2D5A27]";
  return (
    <div className="flex flex-wrap items-end gap-2 mb-3" data-testid={testid}>
      <div className="relative flex-1 min-w-[240px]">
        <MagnifyingGlass size={14} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-[#8A8780]"/>
        <input value={value.q} onChange={(e) => { set("q", e.target.value); setOpen(true); }} onFocus={() => setOpen(true)}
          onBlur={() => setTimeout(() => setOpen(false), 150)} placeholder="Search customer name or phone"
          className={`${inp} w-full pl-8`} data-testid={`${testid}-search`}/>
        {open && suggestions.length > 0 && (
          <div className="absolute z-20 mt-1 w-full bg-white border border-[#E5E2D9] rounded-md shadow-lg max-h-64 overflow-y-auto" data-testid={`${testid}-suggestions`}>
            {suggestions.map((g, i) => (
              <button key={`${g.name}-${g.phone}-${i}`} type="button" onMouseDown={() => { set("q", g.name || g.phone); setOpen(false); }}
                className="w-full text-left px-3 py-2 text-sm hover:bg-[#F7F6F2] flex justify-between gap-2" data-testid={`${testid}-suggestion-${i}`}>
                <span className="truncate">{g.name || "—"}</span><span className="font-mono text-[11px] text-[#8A8780]">{g.phone}</span>
              </button>))}
          </div>)}
      </div>
      <select value={value.staff} onChange={(e) => set("staff", e.target.value)} className={inp} data-testid={`${testid}-staff`}>
        <option value="">All field staff</option>{staffOpts.map((s) => <option key={s} value={s}>{s}</option>)}
      </select>
      <label className="text-[10px] uppercase tracking-wider text-[#8A8780]">From<input type="date" value={value.from} onChange={(e) => set("from", e.target.value)} className={`${inp} block`} data-testid={`${testid}-from`}/></label>
      <label className="text-[10px] uppercase tracking-wider text-[#8A8780]">To<input type="date" value={value.to} onChange={(e) => set("to", e.target.value)} className={`${inp} block`} data-testid={`${testid}-to`}/></label>
      <select value={value.sort} onChange={(e) => set("sort", e.target.value)} className={inp} data-testid={`${testid}-sort`}>
        <option value="date_desc">Newest first</option><option value="date_asc">Oldest first</option>
        <option value="name">Customer A–Z</option><option value="staff">Field staff A–Z</option>
      </select>
      {active && <button type="button" onClick={() => onChange(EMPTY_PF)} className="h-9 px-3 inline-flex items-center gap-1 text-xs border border-[#E5E2D9] rounded-md hover:bg-[#F7F6F2]" data-testid={`${testid}-clear`}><X size={12}/>Clear</button>}
    </div>
  );
}
