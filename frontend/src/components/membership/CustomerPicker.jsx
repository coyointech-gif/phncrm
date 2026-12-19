import React, { useEffect, useState } from "react";
import { X } from "@phosphor-icons/react";
import { api } from "../../lib/api";
import { inp } from "./hc";

/** Search-and-pick customers; stores ids, shows names as chips. */
export default function CustomerPicker({ value, onChange, placeholder, testid }) {
  const [q, setQ] = useState("");
  const [res, setRes] = useState([]);
  const [names, setNames] = useState({});
  useEffect(() => {
    if (q.trim().length < 2) { setRes([]); return undefined; }
    const t = setTimeout(() => api.get(`/customers?q=${encodeURIComponent(q.trim())}`)
      .then((r) => setRes((r.data?.items || r.data || []).slice(0, 8))).catch(() => setRes([])), 250);
    return () => clearTimeout(t);
  }, [q]);
  const add = (c) => { setNames((n) => ({ ...n, [c.id]: c.name })); if (!value.includes(c.id)) onChange([...value, c.id]); setQ(""); setRes([]); };
  return (
    <div className="relative" data-testid={testid}>
      {value.length > 0 && <div className="flex flex-wrap gap-1.5 mb-1.5">{value.map((id) => (
        <span key={id} className="inline-flex items-center gap-1 text-xs px-2 py-1 rounded-full bg-[#E8F5EE] text-[#0A4D31]" data-testid={`${testid}-chip-${id}`}>
          {names[id] || id.slice(0, 8)}<button type="button" onClick={() => onChange(value.filter((x) => x !== id))} data-testid={`${testid}-remove-${id}`}><X size={11} /></button></span>))}</div>}
      <input className={inp} placeholder={placeholder} value={q} onChange={(e) => setQ(e.target.value)} data-testid={`${testid}-search`} />
      {res.length > 0 && <div className="absolute z-50 left-0 right-0 mt-1 bg-white border rounded-lg shadow-lg max-h-56 overflow-y-auto">
        {res.map((c) => <button type="button" key={c.id} onClick={() => add(c)} className="w-full text-left px-3 py-2 text-sm hover:bg-[#F4F8F5]" data-testid={`${testid}-opt-${c.id}`}>
          {c.name} <span className="text-xs text-[#8A8780]">{c.phone} {c.customer_code}</span></button>)}</div>}
    </div>
  );
}
