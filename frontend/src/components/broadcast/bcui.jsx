import React from "react";
import { BellSimple } from "@phosphor-icons/react";

export const inp = "w-full h-10 rounded-md border border-[#E5E2D9] bg-white px-3 text-sm focus:outline-none focus:border-[#DC2626] transition-colors";

export const Field = ({ label, children }) => (
  <label className="block text-xs font-semibold text-[#5C5A55] space-y-1"><span>{label}</span>{children}</label>
);

export const Chips = ({ items, value, onChange, testid }) => (
  <div className="flex flex-wrap gap-1.5 max-h-32 overflow-y-auto mt-1" data-testid={testid}>
    {items.length === 0 && <span className="text-[11px] text-[#8A8780] font-normal">None set up</span>}
    {items.map((i) => {
      const on = value.includes(i.id);
      return (
        <button type="button" key={i.id} onClick={() => onChange(on ? value.filter((x) => x !== i.id) : [...value, i.id])}
          className={`px-2.5 py-1 rounded-full text-xs border font-normal transition-colors ${on ? "bg-[#0B1340] text-white border-[#0B1340]" : "bg-white border-[#E5E2D9] hover:border-[#0B1340]"}`}>{i.name}</button>
      );
    })}
  </div>
);

export const PhonePreview = ({ title, body, image }) => (
  <div className="lg:sticky lg:top-4 self-start" data-testid="bc-phone-preview">
    <div className="text-[11px] uppercase tracking-[0.2em] text-[#8A8780] mb-2">Lock-screen preview</div>
    <div className="rounded-[36px] bg-[#0B1340] p-3 shadow-xl">
      <div className="rounded-[28px] bg-gradient-to-b from-[#1E2A6B] to-[#0B1340] min-h-[420px] p-4 pt-10">
        <div className="text-center text-white/90 text-5xl font-light">09:41</div>
        <div className="mt-8 rounded-2xl bg-white/90 backdrop-blur-xl p-3 shadow-lg">
          <div className="flex items-center gap-2 text-[11px] text-[#5C5A55]">
            <span className="w-5 h-5 rounded-md bg-[#DC2626] text-white grid place-items-center"><BellSimple size={12} weight="fill"/></span>Rescigo · now
          </div>
          <div className="mt-1.5 text-[13px] font-bold text-[#111827] leading-tight">{title || "Your title"}</div>
          <div className="text-[12px] text-[#374151] leading-snug">{body || "Your message appears here."}</div>
          {image && image.startsWith("https://") && <img src={image} alt="" className="mt-2 rounded-lg w-full max-h-36 object-cover"/>}
        </div>
      </div>
    </div>
  </div>
);
