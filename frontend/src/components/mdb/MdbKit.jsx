import React, { useEffect, useMemo, useRef, useState } from "react";
import { X, MagnifyingGlass } from "@phosphor-icons/react";

const TONE = {
  active: "bg-[#DCFCE7] text-[#166534]", verified: "bg-[#DCFCE7] text-[#166534]", available: "bg-[#DCFCE7] text-[#166534]",
  draft: "bg-[#F3F4F6] text-[#374151]", incomplete: "bg-[#F3F4F6] text-[#374151]", inactive: "bg-[#E5E7EB] text-[#4B5563]", discontinued: "bg-[#E5E7EB] text-[#4B5563]", missing: "bg-[#F3F4F6] text-[#6B7280]",
  pending: "bg-[#FEF3C7] text-[#92400E]", under_review: "bg-[#FEF3C7] text-[#92400E]", quarantine: "bg-[#FEF3C7] text-[#92400E]", preview: "bg-[#FEF3C7] text-[#92400E]", rented: "bg-[#DBEAFE] text-[#1E40AF]",
  rejected: "bg-[#FEE2E2] text-[#B91C1C]", expired: "bg-[#FEE2E2] text-[#B91C1C]", recalled: "bg-[#FEE2E2] text-[#B91C1C]", failed: "bg-[#FEE2E2] text-[#B91C1C]", repair: "bg-[#FEE2E2] text-[#B91C1C]",
  more_info: "bg-[#DBEAFE] text-[#1E40AF]", completed: "bg-[#DCFCE7] text-[#166534]", approved: "bg-[#DCFCE7] text-[#166534]", discarded: "bg-[#E5E7EB] text-[#4B5563]",
};
export const label = (s) => String(s || "").replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
export const StatusBadge = ({ s, testid, text }) => (
  <span className={`inline-flex items-center px-2 py-0.5 rounded-md text-[11px] font-semibold whitespace-nowrap ${TONE[s] || "bg-[#F3F4F6] text-[#374151]"}`} data-testid={testid}>{text || (s === "more_info" ? "More Docs Needed" : label(s))}</span>
);

export const Btn = ({ tone = "red", className = "", ...p }) => {
  const t = { red: "bg-[#E11D2A] text-white hover:bg-[#C81824]", navy: "bg-[#14213D] text-white hover:bg-[#0F1A30]", ghost: "border border-[#E5E7EB] bg-white text-[#111827] hover:bg-[#F9FAFB]",
    green: "bg-[#16A34A] text-white hover:bg-[#15803D]", danger: "border border-[#FCA5A5] text-[#B91C1C] bg-white hover:bg-[#FEF2F2]" }[tone];
  return <button type="button" {...p} className={`h-9 px-3.5 rounded-lg text-[13px] font-semibold inline-flex items-center gap-1.5 whitespace-nowrap transition-colors disabled:opacity-50 ${t} ${className}`} />;
};

export const inputCls = "w-full h-9 px-3 rounded-lg border border-[#E5E7EB] bg-white text-[13px] focus:outline-none focus:ring-2 focus:ring-[#E11D2A]/25 focus:border-[#E11D2A]";
export const Field = ({ label: l, children, hint, required }) => (
  <label className="block"><span className="block text-[11.5px] font-semibold text-[#374151] mb-1">{l}{required && <span className="text-[#E11D2A]"> *</span>}</span>{children}{hint && <span className="block text-[11px] text-[#6B7280] mt-0.5">{hint}</span>}</label>
);

const cache = {};
export function useOptions(cat, fetcher) {
  const [opts, setOpts] = useState(cache[cat] || []);
  useEffect(() => {
    if (!cat) return;
    fetcher(cat).then((r) => { cache[cat] = r.data; setOpts(r.data); }).catch(() => {});
  }, [cat]); // eslint-disable-line react-hooks/exhaustive-deps
  return opts;
}
export const clearOptions = (cat) => { delete cache[cat]; };

export function RefPicker({ cat, value, multi, onChange, fetcher, testid, placeholder }) {
  const opts = useOptions(cat, fetcher);
  const [q, setQ] = useState("");
  const [open, setOpen] = useState(false);
  const ref = useRef(null);
  const vals = multi ? (value || []) : value ? [value] : [];
  const byId = useMemo(() => Object.fromEntries(opts.map((o) => [o.id, o])), [opts]);
  const shown = opts.filter((o) => !vals.includes(o.id) && (!q || `${o.name} ${o.code}`.toLowerCase().includes(q.toLowerCase()))).slice(0, 40);
  useEffect(() => {
    const h = (e) => ref.current && !ref.current.contains(e.target) && setOpen(false);
    document.addEventListener("mousedown", h);
    return () => document.removeEventListener("mousedown", h);
  }, []);
  const pick = (id) => { onChange(multi ? [...vals, id] : id); setQ(""); if (!multi) setOpen(false); };
  return (
    <div ref={ref} className="relative" data-testid={testid}>
      {vals.length > 0 && (
        <div className="flex flex-wrap gap-1 mb-1">
          {vals.map((id) => (
            <span key={id} className="inline-flex items-center gap-1 pl-2 pr-1 py-0.5 rounded-md bg-[#F1F5F9] text-[12px] text-[#14213D]">
              {byId[id]?.name || "…"}
              <button type="button" onClick={() => onChange(multi ? vals.filter((x) => x !== id) : null)} className="p-0.5 hover:text-[#E11D2A]" data-testid={`${testid}-remove-${id}`} aria-label="Remove"><X size={11} /></button>
            </span>
          ))}
        </div>
      )}
      {(multi || !vals.length) && (
        <div className="relative">
          <MagnifyingGlass size={14} className="absolute left-2.5 top-2.5 text-[#9CA3AF]" />
          <input value={q} onChange={(e) => { setQ(e.target.value); setOpen(true); }} onFocus={() => setOpen(true)} placeholder={placeholder || "Search the master…"} className={`${inputCls} pl-8`} data-testid={`${testid}-search`} />
        </div>
      )}
      {open && shown.length > 0 && (
        <div className="absolute z-50 mt-1 w-full max-h-56 overflow-auto bg-white border border-[#E5E7EB] rounded-lg shadow-lg">
          {shown.map((o) => (
            <button type="button" key={o.id} onClick={() => pick(o.id)} className="w-full text-left px-3 py-1.5 text-[13px] hover:bg-[#FEF2F2] flex justify-between gap-2" data-testid={`${testid}-opt-${o.code || o.id}`}>
              <span>{o.name}</span><span className="text-[11px] text-[#9CA3AF] font-mono">{o.code}</span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

export function FieldInput({ f, value, onChange, fetcher, disabled, testid }) {
  const tid = testid || `field-${f.k}`;
  if (disabled) return <div className="min-h-9 px-3 py-2 rounded-lg bg-[#F9FAFB] text-[13px] text-[#374151]" data-testid={tid}>{Array.isArray(value) ? value.join(", ") || "—" : value === true ? "Yes" : value === false ? "No" : value ?? "—"}</div>;
  if (f.type === "ref" || f.type === "refs") return <RefPicker cat={f.ref} value={value} multi={f.type === "refs"} onChange={onChange} fetcher={fetcher} testid={tid} />;
  if (f.type === "bool") return (
    <button type="button" onClick={() => onChange(!value)} className={`h-9 px-3 rounded-lg border text-[13px] font-medium ${value ? "border-[#16A34A] bg-[#F0FDF4] text-[#166534]" : "border-[#E5E7EB] bg-white text-[#6B7280]"}`} data-testid={tid}>{value ? "Yes" : "No"}</button>
  );
  if (f.type === "select") return (
    <select value={value || ""} onChange={(e) => onChange(e.target.value || null)} className={inputCls} data-testid={tid}>
      <option value="">— Select —</option>
      {f.options.map((o) => <option key={o} value={o}>{label(o)}</option>)}
    </select>
  );
  if (f.type === "multiselect") return (
    <div className="flex flex-wrap gap-1.5" data-testid={tid}>
      {f.options.map((o) => {
        const on = (value || []).includes(o);
        return <button type="button" key={o} onClick={() => onChange(on ? value.filter((x) => x !== o) : [...(value || []), o])} data-testid={`${tid}-${o}`}
          className={`px-2.5 py-1 rounded-md border text-[12px] ${on ? "border-[#E11D2A] bg-[#FEF2F2] text-[#B91C1C]" : "border-[#E5E7EB] text-[#374151]"}`}>{label(o)}</button>;
      })}
    </div>
  );
  if (f.type === "tags") return <input value={(value || []).join(", ")} onChange={(e) => onChange(e.target.value.split(",").map((x) => x.trim()).filter(Boolean))} className={inputCls} placeholder="Comma separated" data-testid={tid} />;
  if (f.type === "textarea") return <textarea value={value || ""} onChange={(e) => onChange(e.target.value)} rows={3} className={`${inputCls} h-auto py-2`} data-testid={tid} />;
  return <input type={f.type === "number" ? "number" : f.type === "date" ? "date" : "text"} value={value ?? ""} onChange={(e) => onChange(e.target.value)} className={inputCls} data-testid={tid} />;
}

export async function downloadFile(client, url, filename) {
  const r = await client.get(url, { responseType: "blob" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(r.data);
  a.download = filename;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 4000);
}

export async function openFile(client, url) {
  const r = await client.get(url, { responseType: "blob" });
  window.open(URL.createObjectURL(r.data), "_blank");
}

export const daysLeft = (d) => (d ? Math.ceil((new Date(d) - new Date(new Date().toDateString())) / 86400000) : null);
export const Countdown = ({ date, testid }) => {
  const n = daysLeft(date);
  if (n === null) return <span className="text-[#9CA3AF]">—</span>;
  const c = n < 0 ? "text-[#B91C1C]" : n <= 30 ? "text-[#C2410C]" : n <= 90 ? "text-[#A16207]" : "text-[#166534]";
  return <span className={`text-[12px] font-semibold ${c}`} data-testid={testid}>{n < 0 ? `Expired ${-n}d ago` : `${n}d left`}</span>;
};
