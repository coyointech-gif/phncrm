import React from "react";
import { SealCheck, CalendarCheck, VideoCamera, ShoppingCart, UploadSimple, Flask, Heartbeat, ShieldCheck, FirstAid, Leaf, Truck, Lightning, House, Headset, Pill, Stethoscope } from "@phosphor-icons/react";

const IMG = {
  pharmacy: "https://images.unsplash.com/photo-1580281657527-47f249e8f4df?crop=entropy&cs=srgb&fm=jpg&q=80&w=1200",
  lab: "https://images.pexels.com/photos/7722535/pexels-photo-7722535.jpeg?auto=compress&cs=tinysrgb&w=1200",
};
export const TEMPLATES = [
  { id: 1, name: "Clean Medical", swatch: ["#EAF2FF", "#E11D2A", "#2563EB"] },
  { id: 2, name: "Minimalist Classic", swatch: ["#FFFFFF", "#14532D", "#E8F3EA"] },
  { id: 3, name: "Modern Gradient", swatch: ["#7C3AED", "#DB2777", "#FFFFFF"] },
  { id: 4, name: "Professional Clinic", swatch: ["#0B2B66", "#E11D2A", "#DBEAFE"] },
  { id: 5, name: "Wellness & Care", swatch: ["#EEF6EC", "#166534", "#FFFFFF"] },
];
const DEFAULTS = {
  doctor: { services: ["General Medicine", "Chronic Care", "Preventive Care", "Lifestyle & Wellness"], buttons: [["Book Clinic OP", CalendarCheck], ["Book Video Consult", VideoCamera]], badge: "Verified Doctor" },
  pharmacy: { services: ["Prescription Medicines", "OTC & Wellness", "Health Supplements", "Home Delivery"], buttons: [["Order Medicines", ShoppingCart], ["Upload Prescription", UploadSimple]], badge: "Genuine Medicines" },
  lab: { services: ["Accurate Results", "Fast Reporting", "Home Collection", "Expert Support"], buttons: [["Book a Test", Flask]], badge: "Trusted · Accurate · Fast" },
};
const ICONS = [Stethoscope, Heartbeat, ShieldCheck, Leaf, Pill, Truck, Lightning, House, Headset, FirstAid];

const STYLE = {
  1: { wrap: "bg-gradient-to-r from-[#EAF2FF] via-[#F5F9FF] to-white", h: "text-[#0F172A] font-extrabold", sub: "text-[#1F2937]", b1: "bg-[#E11D2A] text-white", b2: "bg-[#2563EB] text-white", ring: "", icon: "#2563EB" },
  2: { wrap: "bg-white", h: "text-[#0F172A] font-serif font-semibold", sub: "text-[#374151] font-serif", b1: "bg-[#14532D] text-white", b2: "border-2 border-[#14532D] text-[#14532D] bg-white", ring: "rounded-full bg-[#E8F3EA]", icon: "#14532D" },
  3: { wrap: "bg-gradient-to-r from-[#6D28D9] via-[#8B5CF6] to-[#DB2777]", h: "text-white font-extrabold", sub: "text-white/90", b1: "bg-white text-[#E11D2A]", b2: "bg-white text-[#2563EB]", ring: "", icon: "#7C3AED" },
  4: { wrap: "bg-white", h: "text-[#0B2B66] font-extrabold", sub: "text-[#1F2937]", b1: "bg-[#E11D2A] text-white", b2: "bg-[#2563EB] text-white", ring: "", icon: "#0B2B66", fade: true },
  5: { wrap: "bg-gradient-to-r from-[#F3F8F1] to-[#E7F2E4]", h: "text-[#0F172A] font-serif font-semibold", sub: "text-[#374151]", b1: "bg-[#166534] text-white", b2: "border-2 border-[#166534] text-[#166534] bg-white", ring: "", icon: "#166534" },
};

/** One of 5 hero layouts for doctor, pharmacy and lab public pages. data: {title, lines[], verified, tagline, image, services[]} */
export function TemplateHero({ t = 1, kind = "doctor", data, onAction, wide = true }) {
  const s = STYLE[t] || STYLE[1];
  const def = DEFAULTS[kind] || DEFAULTS.doctor;
  const services = (data.services && data.services.length ? data.services : def.services).slice(0, 5);
  const img = data.image || IMG[kind];
  return (
    <section className="rounded-3xl overflow-hidden border border-black/5 bg-white" data-testid={`tpl-hero-${t}`}>
      <div className={`relative ${s.wrap} ${wide ? "grid grid-cols-[1.1fr_0.9fr] min-h-[340px]" : "flex flex-col"}`}>
        <div className="relative z-10 p-7 lg:p-10 flex flex-col justify-center">
          {(data.verified || kind !== "doctor") && <span className={`self-start inline-flex items-center gap-1 px-3 py-1 rounded-full text-xs font-semibold ${t === 3 ? "bg-white/90 text-[#6D28D9]" : "bg-[#DCFCE7] text-[#15803D]"}`} data-testid="tpl-badge"><SealCheck size={14} weight="fill" />{def.badge}</span>}
          <h1 className={`mt-3 leading-tight ${s.h} ${wide ? "text-5xl" : "text-3xl"}`} data-testid="tpl-title">{data.title}</h1>
          {(data.lines || []).filter(Boolean).map((l, i) => <div key={i} className={`mt-1 ${i === 0 ? "text-lg" : "text-base"} ${s.sub}`}>{l}</div>)}
          {t === 2 && <div className="w-10 h-0.5 bg-[#14532D] my-4" />}
          {data.tagline && <p className={`mt-3 max-w-md ${s.sub}`} data-testid="tpl-tagline">{data.tagline}</p>}
          <div className="flex flex-wrap gap-3 mt-6">
            {def.buttons.map(([label, I], i) => (
              <button key={label} type="button" onClick={() => onAction && onAction(i)} data-testid={`tpl-btn-${i}`}
                className={`inline-flex items-center gap-2 h-12 px-5 rounded-xl font-semibold shadow-sm transition-transform hover:-translate-y-0.5 ${i === 0 ? s.b1 : s.b2}`}><I size={20} />{label}</button>
            ))}
          </div>
        </div>
        <div className={`relative ${wide ? "" : "h-64"}`}>
          {img ? <>
            <div className={`absolute ${s.ring ? `inset-6 ${s.ring}` : "inset-0"} overflow-hidden`}><img src={img} alt={data.title} className="w-full h-full object-cover object-top" data-testid="tpl-image" /></div>
            {s.fade && wide && <div className="absolute inset-y-0 left-0 w-1/3 bg-gradient-to-r from-white to-transparent" />}
          </> : <div className="absolute inset-0 grid place-items-center text-7xl font-bold opacity-30">{(data.title || "?").replace(/^Dr\.?\s*/, "")[0]}</div>}
        </div>
      </div>
      <div className={`grid ${wide ? `grid-cols-${services.length}` : "grid-cols-2"} divide-x divide-[#F1F5F9] bg-white`} style={wide ? { gridTemplateColumns: `repeat(${services.length}, minmax(0, 1fr))` } : undefined} data-testid="tpl-services">
        {services.map((x, i) => { const I = ICONS[i % ICONS.length]; return (
          <div key={x} className="py-5 px-3 flex flex-col items-center gap-2 text-center text-sm font-medium text-[#1F2937]"><I size={30} style={{ color: i % 2 && t !== 2 && t !== 5 ? "#E11D2A" : s.icon }} />{x}</div>); })}
      </div>
    </section>
  );
}

export const TemplatePicker = ({ value, onChange, testid = "tpl-picker" }) => (
  <div className="grid grid-cols-2 sm:grid-cols-5 gap-2" data-testid={testid}>
    {TEMPLATES.map((x) => (
      <button key={x.id} type="button" onClick={() => onChange(x.id)} data-testid={`${testid}-${x.id}`}
        className={`rounded-xl border-2 p-2 text-left transition-colors ${value === x.id ? "border-[#E11D2A] bg-[#FFF1F2]" : "border-[#E5E7EB] hover:border-[#14213D]"}`}>
        <div className="flex h-8 rounded-md overflow-hidden">{x.swatch.map((c) => <span key={c} className="flex-1" style={{ background: c }} />)}</div>
        <div className="text-[11.5px] font-semibold mt-1.5">Template {x.id}</div><div className="text-[11px] text-[#6B7280]">{x.name}</div>
      </button>
    ))}
  </div>
);
