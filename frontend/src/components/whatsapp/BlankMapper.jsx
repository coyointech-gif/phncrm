import React from "react";
import { FileText } from "@phosphor-icons/react";

// mapping entry: a field key, or "text:<literal>"
export const slotCount = (t) => (t?.var_count || 0) + (t?.extras?.length || 0);

export const BlankMapper = ({ count, extras = [], body = 0, mapping, setMapping, fields, labels, testPrefix = "wa-blank" }) => {
  const set = (i, v) => { const m = [...mapping]; while (m.length < count) m.push(""); m[i] = v; setMapping(m.slice(0, count)); };
  return (
    <div className="space-y-2" data-testid={`${testPrefix}-mapper`}>
      {Array.from({ length: count }).map((_, i) => {
        const v = mapping[i] || "";
        const isText = v.startsWith("text:");
        return (
          <div key={i} className="flex gap-2 items-center">
            <span className={`text-xs shrink-0 text-[#5C5A55] ${i >= body && extras[i - body] ? "w-28" : "w-12 font-mono"}`}>{i >= body && extras[i - body] ? extras[i - body].label : `{{${i + 1}}}`}</span>
            <select value={isText ? "__text" : v} onChange={e => set(i, e.target.value === "__text" ? "text:" : e.target.value)}
              data-testid={`${testPrefix}-select-${i + 1}`} className="flex-1 border border-[#E5E2D9] rounded-md px-2 py-1.5 text-sm bg-white">
              <option value="">Choose app data…</option>
              {fields.map(f => <option key={f} value={f}>{labels[f] || f}</option>)}
              <option value="__text">Type fixed text</option>
            </select>
            {isText && <input value={v.slice(5)} onChange={e => set(i, "text:" + e.target.value)} placeholder="Fixed text"
              data-testid={`${testPrefix}-text-${i + 1}`} className="flex-1 border border-[#E5E2D9] rounded-md px-2 py-1.5 text-sm"/>}
          </div>
        );
      })}
    </div>
  );
};

export const mappingReady = (count, mapping) => Array.from({ length: count }).every((_, i) => {
  const v = mapping[i] || ""; return v && v !== "text:";
});

export const renderPreview = (body, mapping, labels, sample = {}) => (body || "").replace(/\{\{\s*(\d+)\s*\}\}/g, (m, n) => {
  const v = mapping[n - 1];
  if (!v) return m;
  if (v.startsWith("text:")) return v.slice(5) || m;
  return sample[v] || `[${labels[v] || v}]`;
});

export const PhonePreview = ({ text, attachment, testid }) => (
  <div className="mx-auto w-[260px] rounded-[28px] border-[6px] border-[#1A1A1A] bg-[#EFEAE2] p-3 min-h-[300px] shadow-lg" data-testid={testid}>
    <div className="text-[10px] text-center text-[#8A8780] mb-3">Rescigo Health · WhatsApp</div>
    <div className="bg-white rounded-lg rounded-tl-none p-2.5 text-[13px] whitespace-pre-wrap break-words shadow-sm">
      {attachment && <div className="flex items-center gap-1 text-[11px] bg-[#F0EEE6] rounded px-2 py-1.5 mb-1.5"><FileText size={12}/>{attachment}</div>}
      {text || <span className="text-[#8A8780]">Pick a template to see the message</span>}
    </div>
  </div>
);
