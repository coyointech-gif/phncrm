import React from "react";
import { PencilSimple, Trash, CalendarX, ChartBar, MapPin } from "@phosphor-icons/react";
import { Switch } from "../ui/switch";
import { areaSummary } from "./AreaPicker";

const fmt = (d) => new Date(`${d}T00:00:00`).toLocaleDateString("en-GB");
const barColor = (p) => (p >= 100 ? "#E11D2A" : p >= 70 ? "#D9480F" : p >= 50 ? "#EA7A2C" : p >= 20 ? "#E8A317" : "#2D5A27");

export const RuleCard = ({ r, locations, zones, onEdit, onDelete, onToggle }) => {
  const block = r.kind === "block";
  const cap = block ? (r.block_pct >= 100 ? 0 : Math.round(20 * (100 - r.block_pct) / 100)) : r.max_bookings;
  return (
    <div className={`rounded-xl border bg-white p-4 transition-shadow hover:shadow-md ${r.active ? "border-[#E5E2D9]" : "border-dashed border-[#D6D3CB] opacity-70"}`} data-testid={`rule-card-${r.id}`}>
      <div className="flex items-start gap-3">
        <span className={`w-9 h-9 rounded-lg grid place-items-center shrink-0 ${block ? "bg-[#FDECEC] text-[#E11D2A]" : "bg-[#EEF2FA] text-[#0B2B66]"}`}>
          {block ? <CalendarX size={18} weight="fill" /> : <ChartBar size={18} weight="fill" />}</span>
        <div className="flex-1 min-w-0">
          <div className="font-semibold text-sm truncate" data-testid={`rule-card-msg-${r.id}`}>{block ? r.message : `Up to ${r.max_bookings} bookings per date`}</div>
          <div className="text-[11px] text-[#8A8780] flex items-center gap-1 mt-0.5"><MapPin size={11} />{areaSummary(r.scope, locations, zones)}
            {block && <span className="ml-2 px-1.5 rounded bg-[#FDECEC] text-[#B4141F] font-semibold">{r.block_pct}% blocked</span>}</div>
        </div>
        <Switch checked={r.active} onCheckedChange={onToggle} data-testid={`rule-toggle-${r.id}`} />
        <button onClick={onEdit} className="p-1.5 rounded hover:bg-[#F7F6F2]" data-testid={`rule-edit-${r.id}`}><PencilSimple size={15} /></button>
        <button onClick={onDelete} className="p-1.5 rounded hover:bg-[#FDECEC] text-[#B4141F]" data-testid={`rule-delete-${r.id}`}><Trash size={15} /></button>
      </div>
      <div className="mt-3 space-y-1.5">
        {r.dates.slice(0, 8).map((d) => {
          const c = r.counts?.[d] || { customer: 0, staff: 0, total: 0 };
          const p = block && r.block_pct >= 100 ? 0 : cap ? Math.min(100, Math.round((c.total * 100) / cap)) : 100;
          return (
            <div key={d} className="grid grid-cols-[84px_1fr_auto] items-center gap-2 text-[11px]" data-testid={`rule-day-${r.id}-${d}`}>
              <span className="font-mono">{fmt(d)}</span>
              <div className="h-2 rounded-full bg-[#F0EEE6] overflow-hidden"><div className="h-full rounded-full transition-all duration-700" style={{ width: `${p}%`, background: barColor(p) }} /></div>
              <span className="text-[#5C5A55]">Customer {c.customer} · Staff {c.staff} · <b>{block && r.block_pct >= 100 ? `${c.total} · day closed` : `${c.total} of ${cap}`}</b></span>
            </div>
          );
        })}
        {r.dates.length > 8 && <div className="text-[11px] text-[#8A8780]">+{r.dates.length - 8} more dates</div>}
      </div>
    </div>
  );
};
