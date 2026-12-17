import React, { useMemo } from "react";
import { CaretDown, MapPin } from "@phosphor-icons/react";
import { Popover, PopoverContent, PopoverTrigger } from "../ui/popover";

const LEVELS = [
  ["state", "State"], ["district", "District"], ["lsgd", "LSGD"], ["zone", "Health zone"], ["ward", "Wards"],
];

const MultiPick = ({ level, label, options, value, onChange }) => {
  const all = value.length === 0;
  const toggle = (id) => onChange(value.includes(id) ? value.filter((x) => x !== id) : [...value, id]);
  return (
    <Popover>
      <PopoverTrigger asChild>
        <button type="button" data-testid={`area-${level}-trigger`}
          className="w-full h-10 px-3 rounded-md border border-[#E5E2D9] bg-white text-left text-sm flex items-center justify-between hover:border-[#0B2B66] transition-colors">
          <span className="truncate"><span className="text-[11px] uppercase tracking-wider text-[#8A8780] mr-2">{label}</span>
            {all ? `All (${options.length})` : `${value.length} selected`}</span>
          <CaretDown size={13} className="text-[#8A8780]" />
        </button>
      </PopoverTrigger>
      <PopoverContent className="w-72 p-0" align="start">
        <label className="flex items-center gap-2 px-3 py-2 border-b border-[#F0EEE6] text-sm font-semibold cursor-pointer" data-testid={`area-${level}-all`}>
          <input type="checkbox" checked={all} onChange={() => onChange([])} className="accent-[#E11D2A]" />Select all
        </label>
        <div className="max-h-64 overflow-y-auto py-1">
          {options.length === 0 && <div className="px-3 py-2 text-xs text-[#8A8780]">Nothing here yet</div>}
          {options.map((o) => (
            <label key={o.id} className="flex items-center gap-2 px-3 py-1.5 text-sm hover:bg-[#F7F6F2] cursor-pointer" data-testid={`area-${level}-opt-${o.id}`}>
              <input type="checkbox" checked={value.includes(o.id)} onChange={() => toggle(o.id)} className="accent-[#E11D2A]" />
              <span className="truncate">{o.name}{o.ward_no ? ` · ${o.ward_no}` : ""}</span>
            </label>
          ))}
        </div>
      </PopoverContent>
    </Popover>
  );
};

/** State → District → LSGD → Health zone → Wards. Empty list at a level = all. */
export const AreaPicker = ({ value, onChange, locations, zones }) => {
  const ids = (lv) => value[`${lv}_ids`] || [];
  const opts = useMemo(() => {
    const by = (t) => locations.filter((x) => x.type === t);
    const within = (rows, parents) => (parents.length ? rows.filter((r) => parents.includes(r.parent_id)) : rows);
    const states = by("state");
    const districts = within(by("district"), ids("state"));
    const lsgds = within(by("lsgd"), ids("district").length ? ids("district") : ids("state").length ? districts.map((d) => d.id) : []);
    const lsgdSet = ids("lsgd").length ? ids("lsgd") : (ids("district").length || ids("state").length) ? lsgds.map((l) => l.id) : null;
    const zs = lsgdSet ? zones.filter((z) => lsgdSet.includes(z.lsgd_id)) : zones;
    const wards = lsgdSet ? by("ward").filter((w) => lsgdSet.includes(w.parent_id)) : by("ward");
    return { state: states, district: districts, lsgd: lsgds, zone: zs, ward: wards };
  }, [locations, zones, value]); // eslint-disable-line react-hooks/exhaustive-deps
  const set = (lv, v) => {
    const i = LEVELS.findIndex(([k]) => k === lv);
    const next = { ...value, [`${lv}_ids`]: v };
    LEVELS.slice(i + 1).forEach(([k]) => { next[`${k}_ids`] = []; });
    onChange(next);
  };
  return (
    <div className="space-y-2" data-testid="area-picker">
      <div className="text-xs font-semibold text-[#5C5A55] flex items-center gap-1"><MapPin size={13} weight="fill" className="text-[#E11D2A]" />Area</div>
      <div className="grid sm:grid-cols-2 gap-2">
        {LEVELS.map(([lv, label]) => <MultiPick key={lv} level={lv} label={label} options={opts[lv]} value={ids(lv)} onChange={(v) => set(lv, v)} />)}
      </div>
    </div>
  );
};

export const areaSummary = (scope, locations, zones) => {
  const name = (id) => (locations.find((l) => l.id === id) || zones.find((z) => z.id === id) || {}).name || "—";
  for (const [lv, label] of [...LEVELS].reverse()) {
    const v = scope?.[`${lv}_ids`] || [];
    if (v.length) return `${label}: ${v.slice(0, 3).map(name).join(", ")}${v.length > 3 ? ` +${v.length - 3}` : ""}`;
  }
  return "All areas";
};
