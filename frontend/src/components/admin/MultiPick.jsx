import React, { useMemo, useState } from "react";
import { Popover, PopoverContent, PopoverTrigger } from "../ui/popover";
import { CaretDown } from "@phosphor-icons/react";

// Multi-select dropdown with search + select all. value: array of ids.
export function MultiPick({ label, options, value, onChange, testid }) {
  const [q, setQ] = useState("");
  const shown = useMemo(() => {
    const k = q.trim().toLowerCase();
    return k ? options.filter(o => (o.name || "").toLowerCase().includes(k)) : options;
  }, [options, q]);
  const sel = new Set(value);
  const allOn = shown.length > 0 && shown.every(o => sel.has(o.id));
  const toggleAll = () => {
    const n = new Set(sel);
    shown.forEach(o => (allOn ? n.delete(o.id) : n.add(o.id)));
    onChange([...n]);
  };
  const toggle = (id) => { const n = new Set(sel); n.has(id) ? n.delete(id) : n.add(id); onChange([...n]); };
  const summary = value.length === 0 ? "All" : value.length === 1
    ? (options.find(o => o.id === value[0])?.name || "1 selected") : `${value.length} selected`;
  return (
    <Popover>
      <PopoverTrigger asChild>
        <button data-testid={testid}
                className={`h-9 px-3 rounded-md border text-xs inline-flex items-center gap-1.5 max-w-[220px] ${value.length ? "border-[#2D5A27] bg-[#F0F7EE] text-[#1A3317]" : "border-[#E5E2D9] text-[#5C5A55] bg-white"}`}>
          <span className="uppercase tracking-[0.14em] text-[10px] text-[#8A8780]">{label}</span>
          <span className="truncate font-medium">{summary}</span>
          <CaretDown size={11}/>
        </button>
      </PopoverTrigger>
      <PopoverContent align="start" className="w-72 p-2">
        <input value={q} onChange={e => setQ(e.target.value)} placeholder={`Search ${label.toLowerCase()}`}
               className="w-full h-8 px-2 mb-2 border border-[#E5E2D9] rounded text-xs" data-testid={`${testid}-search`}/>
        <div className="flex items-center justify-between mb-1 text-[11px]">
          <label className="inline-flex items-center gap-1.5 cursor-pointer font-semibold">
            <input type="checkbox" checked={allOn} onChange={toggleAll} data-testid={`${testid}-all`}/> Select all{q ? " shown" : ""}
          </label>
          {value.length > 0 && <button onClick={() => onChange([])} className="text-[#7A2E18]" data-testid={`${testid}-clear`}>Clear</button>}
        </div>
        <div className="max-h-64 overflow-y-auto divide-y divide-[#F0ECE3]">
          {shown.length === 0 && <div className="py-3 text-center text-[11px] text-[#8A8780]">Nothing to choose.</div>}
          {shown.map(o => (
            <label key={o.id} className="flex items-center gap-2 py-1.5 px-1 text-xs cursor-pointer hover:bg-[#FBFAF7]">
              <input type="checkbox" checked={sel.has(o.id)} onChange={() => toggle(o.id)} data-testid={`${testid}-opt-${o.id}`}/>
              <span className="truncate">{o.name}</span>
            </label>
          ))}
        </div>
      </PopoverContent>
    </Popover>
  );
}
