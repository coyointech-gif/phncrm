import React from "react";

export const DELAY_BANDS = [
  { key: "0-7", label: "0–7 days", cls: "bg-[#DCEEDC] text-[#1A5D1A] border-[#B7DAB4]", dot: "#2E8B2E" },
  { key: "8-14", label: "8–14 days", cls: "bg-[#FDF1D6] text-[#8A5A00] border-[#F2D58F]", dot: "#D99A00" },
  { key: "15-24", label: "15–24 days", cls: "bg-[#EEE6FA] text-[#5B2E9E] border-[#D3C2F0]", dot: "#7B4FC9" },
  { key: "25-30", label: "25–30 days", cls: "bg-[#FDE6D4] text-[#A34A0B] border-[#F6C29C]", dot: "#E46F1B" },
  { key: "over_30", label: "Over 30", cls: "bg-[#FDE2E1] text-[#B42318] border-[#F5B5B0]", dot: "#D92D20" },
  { key: "never", label: "Never serviced", cls: "bg-[#E1ECFB] text-[#1E4E9C] border-[#B9D0F3]", dot: "#2F6FD1" },
];
const BAND_MAP = Object.fromEntries(DELAY_BANDS.map((b) => [b.key, b]));

export const fmtDelayDate = (d) => (d ? `${d.slice(8, 10)}-${d.slice(5, 7)}-${d.slice(0, 4)}` : "");
export const delayDays = (info) => (info?.days == null ? "Never serviced" : info.days);
export const delaySortValue = (info) => (info?.days == null ? 1e6 : info.days);

export function sortByDelay(rows, key, dir) {
  if (dir !== "delay_desc" && dir !== "delay_asc") return rows;
  const s = dir === "delay_desc" ? -1 : 1;
  return [...rows].sort((a, b) => s * (delaySortValue(a[key]) - delaySortValue(b[key])));
}

export function DelayChip({ info, testid, faded = false, prefix = "Delay" }) {
  const band = BAND_MAP[info?.band || "never"];
  return (
    <span data-testid={testid}
          className={`inline-flex flex-col leading-tight px-1.5 py-0.5 rounded-md border text-[10px] font-semibold whitespace-nowrap ${band.cls} ${faded ? "opacity-50" : ""}`}>
      <span>{info?.days == null ? "Never serviced" : `${prefix} ${info.days} d`}</span>
      {info?.last_date && <span className="font-normal text-[9px] text-[#5C5A55]">last {fmtDelayDate(info.last_date)}</span>}
    </span>
  );
}

export function DelayFilter({ value, onChange, testid, label = "Any delay" }) {
  return (
    <span className="inline-flex items-center gap-1.5">
      <select value={value} onChange={(e) => onChange(e.target.value)} data-testid={testid}
              className="h-8 px-2 border border-[#E5E2D9] rounded-md text-[11px] bg-white">
        <option value="">{label}</option>
        {DELAY_BANDS.map((b) => <option key={b.key} value={b.key}>{b.label}</option>)}
      </select>
      <DelayLegend/>
    </span>
  );
}

export function DelayLegend() {
  return (
    <span className="inline-flex items-center gap-1" data-testid="delay-legend" title="Delay colour key">
      {DELAY_BANDS.map((b) => (
        <span key={b.key} title={b.label} className="w-2.5 h-2.5 rounded-full" style={{ background: b.dot }}/>
      ))}
    </span>
  );
}
