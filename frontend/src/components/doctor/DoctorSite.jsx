import React, { useEffect, useRef, useState } from "react";
import { SealCheck, Star, VideoCamera, Buildings, House, Translate, Globe, CalendarCheck, ShieldCheck, FileText, ChatCircleDots, Stethoscope, GraduationCap, Briefcase, MapPin, Clock, Article, IdentificationCard } from "@phosphor-icons/react";

import { TemplateHero } from "../site/SiteTemplates";

const DAYS = { mon: "Mon", tue: "Tue", wed: "Wed", thu: "Thu", fri: "Fri", sat: "Sat", sun: "Sun" };
const HIGHLIGHTS = [[CalendarCheck, "Easy online booking"], [ShieldCheck, "Rescigo verified doctor"], [VideoCamera, "Teleconsultation"], [FileText, "Digital prescription"], [ChatCircleDots, "Reports & follow-up"]];

const useWide = () => {
  const ref = useRef(null);
  const [w, setW] = useState(1200);
  useEffect(() => {
    if (!ref.current) return undefined;
    const ro = new ResizeObserver(([e]) => setW(e.contentRect.width));
    ro.observe(ref.current);
    return () => ro.disconnect();
  }, []);
  return [ref, w];
};

const Card = ({ title, icon: I, c, children, id, testid }) => (
  <section id={id} className="bg-white rounded-2xl border p-5" style={{ borderColor: `${c.primary}22` }} data-testid={testid}>
    <h2 className="font-bold text-lg mb-2 flex items-center gap-2" style={{ color: c.primary }}>{I && <I size={20} />}{title}</h2>{children}
  </section>
);

/** Themed doctor website used by the public page and the builder's live preview. */
export function DoctorSite({ d, onBook }) {
  const [ref, width] = useWide();
  const wide = width >= 900, mid = width >= 600;
  const w = d.website || {}, c = w.colors || {};
  const vis = Object.fromEntries((w.sections || []).map((s) => [s.key, s.visible]));
  const order = (w.sections || []).map((s) => s.key);
  const on = (k) => vis[k] !== false;
  const name = d.name || "Doctor";
  const specs = [d.specialty, ...(d.secondary_specialties || []), ...(w.services || [])].filter(Boolean);
  const book = (mode) => (onBook ? onBook(mode) : null);
  const blocks = {
    hero: w.template ? (
      <TemplateHero key="hero" t={w.template} kind="doctor" wide={mid}
        data={{ title: name, verified: d.verified, tagline: w.tagline, image: d.photo_url, services: w.services,
                lines: [(d.qualifications || []).map((q) => q.degree).filter(Boolean).join(", "), d.specialty,
                        [d.experience_years ? `${d.experience_years}+ Years Experience` : "", (d.languages || []).join(", ")].filter(Boolean).join(" · ")] }}
        onAction={(i) => book(i === 0 ? "clinic" : "video")} />
    ) : (
      <section key="hero" className="rounded-3xl overflow-hidden" style={{ background: `linear-gradient(120deg, ${c.background}, #ffffff)` }} data-testid="site-hero">
        <div className={`p-6 gap-6 ${wide ? "grid grid-cols-[220px_1fr_340px] items-center" : "flex flex-col"}`}>
          <div className={`rounded-3xl overflow-hidden bg-white flex items-center justify-center font-bold ${wide ? "w-[220px] h-[240px] text-6xl" : "w-28 h-28 text-4xl"}`} style={{ color: c.primary }}>
            {d.photo_url ? <img src={d.photo_url} alt={name} className="w-full h-full object-cover" /> : name.replace(/^Dr\.?\s*/, "")[0]}
          </div>
          <div>
            {d.verified && <span className="inline-flex items-center gap-1 px-3 py-1 rounded-full bg-[#DCFCE7] text-[#15803D] text-xs font-semibold" data-testid="doctor-verified"><SealCheck size={14} weight="fill" />Verified Doctor</span>}
            <h1 className={`font-extrabold mt-2 ${wide ? "text-5xl" : "text-3xl"}`} style={{ color: c.text }} data-testid="doctor-name">{name}</h1>
            <div className="font-semibold mt-1" style={{ color: c.text }}>{(d.qualifications || []).map((q) => q.degree).filter(Boolean).join(", ")}</div>
            {d.specialty && <div className="text-lg font-semibold mt-1 pl-2 border-l-4" style={{ color: c.button, borderColor: c.button }}>{d.specialty}</div>}
            <div className="flex flex-wrap gap-x-5 gap-y-1 text-sm mt-3" style={{ color: c.text }}>
              {d.experience_years ? <span className="inline-flex items-center gap-1"><Briefcase size={16} style={{ color: c.button }} />{d.experience_years}+ Years Experience</span> : null}
              {(d.languages || []).length > 0 && <span className="inline-flex items-center gap-1"><Translate size={16} style={{ color: c.button }} />{d.languages.join(", ")}</span>}
              {d.reg_no && <span className="inline-flex items-center gap-1"><IdentificationCard size={16} style={{ color: c.button }} />Reg. No: {d.reg_no}</span>}
            </div>
            {w.tagline && <p className="italic mt-3 text-[15px]" style={{ color: c.text }} data-testid="site-tagline">{w.tagline}</p>}
          </div>
          <div className="bg-white rounded-2xl shadow-sm border p-4" data-testid="site-booking">
            <div className="font-bold text-xl mb-3" style={{ color: c.button }}>Book Your Consultation</div>
            <div className="grid grid-cols-2 gap-2">
              {[["clinic", "Clinic OP", "In-person", Buildings, d.fees?.clinic, c.button], ["video", "Video Consult", "Online", VideoCamera, d.fees?.video, c.secondary]].map(([k, l, s, I, fee, col]) => (
                <div key={k} className="rounded-xl p-3 text-center" style={{ background: `${col}12` }} data-testid={`mode-${k}`}>
                  <I size={26} style={{ color: col }} className="mx-auto" /><div className="font-bold text-sm mt-1">{l}</div><div className="text-[11px] text-[#6B7280]">{s}</div>
                  <div className="text-2xl font-extrabold my-1">{d.modes?.[k] ? `₹${fee}` : "—"}</div>
                  <button type="button" disabled={!d.modes?.[k]} onClick={() => book(k)} className="w-full h-9 rounded-lg text-white text-xs font-semibold disabled:opacity-40" style={{ background: col }} data-testid={k === "clinic" ? "book-op" : "book-online"}>{k === "clinic" ? "Book OP Ticket" : "Book Video"}</button>
                </div>))}
            </div>
            {d.modes?.home && <div className="text-xs text-center mt-2 text-[#6B7280] inline-flex items-center gap-1 w-full justify-center"><House size={13} />Home visits ₹{d.fees.home}</div>}
          </div>
        </div>
      </section>
    ),
    highlights: (
      <div key="highlights" className={`bg-white rounded-2xl border p-3 grid gap-2 ${wide ? "grid-cols-5" : mid ? "grid-cols-3" : "grid-cols-2"}`} data-testid="site-highlights">
        {HIGHLIGHTS.map(([I, l]) => <div key={l} className="flex items-center gap-2 text-sm font-medium"><I size={22} style={{ color: c.button }} />{l}</div>)}
      </div>
    ),
    about: d.bio ? <Card key="about" id="about" title={`About ${name}`} c={c} testid="site-about"><p className="text-sm whitespace-pre-line" style={{ color: c.text }}>{d.bio}</p></Card> : null,
    specialities: specs.length ? <Card key="specialities" id="services" title="Specialities & services" icon={Stethoscope} c={c} testid="site-specialities">
      <div className="flex flex-wrap gap-2">{specs.map((s) => <span key={s} className="px-3 py-1 rounded-full text-sm" style={{ background: `${c.secondary}18`, color: c.primary }}>{s}</span>)}</div></Card> : null,
    qualifications: (d.qualifications || []).length ? <Card key="qualifications" title="Qualifications & experience" icon={GraduationCap} c={c} testid="site-qualifications">
      {d.qualifications.map((q, i) => <div key={i} className="text-sm"><b>{q.degree}</b>{q.institution ? ` — ${q.institution}` : ""}{q.year ? ` (${q.year})` : ""}</div>)}
      {d.experience_years ? <div className="text-sm mt-2 text-[#4B5563]">{d.experience_years}+ years of clinical experience · {d.consultations || 0} consultations on Rescigo</div> : null}</Card> : null,
    clinic: <Card key="clinic" id="clinic" title="Clinic details" icon={MapPin} c={c} testid="site-clinic">
      <div className="font-semibold">{d.clinic?.name}</div><div className="text-sm text-[#4B5563]">{[d.clinic?.address, d.clinic?.city].filter(Boolean).join(", ")}</div>
      {d.rating ? <div className="text-sm mt-2 inline-flex items-center gap-1"><Star size={14} weight="fill" className="text-amber-500" />{d.rating}/5 · {d.ratings} verified ratings</div> : null}</Card>,
    timings: (d.timings || []).some((t) => t.slots.length) ? <Card key="timings" title="Clinic timings" icon={Clock} c={c} testid="site-timings">
      <div className={`grid gap-x-6 gap-y-1 text-sm ${mid ? "grid-cols-2" : ""}`}>{d.timings.map((t) => <div key={t.day} className="flex justify-between"><span className="font-semibold">{DAYS[t.day]}</span>
        <span className={t.slots.length ? "" : "text-[#DC2626]"}>{t.slots.length ? t.slots.join(", ") : "Closed"}</span></div>)}</div></Card> : null,
    articles: (d.articles || []).length ? <Card key="articles" id="articles" title="Health articles" icon={Article} c={c} testid="site-articles">
      <div className={`grid gap-3 ${mid ? "grid-cols-2" : ""}`}>{d.articles.map((a) => (
        <details key={a.id} className="rounded-xl border p-3" data-testid={`site-article-${a.id}`}><summary className="font-semibold cursor-pointer">{a.title}</summary>
          {a.summary && <p className="text-sm text-[#4B5563] mt-1">{a.summary}</p>}<p className="text-sm whitespace-pre-line mt-2" style={{ color: c.text }}>{a.body}</p>
          {a.published_at && <div className="text-[11px] text-[#9CA3AF] mt-2">{new Date(a.published_at).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" })}</div>}</details>))}</div></Card> : null,
    socials: Object.keys(d.socials || {}).length ? <div key="socials" className="flex flex-wrap gap-2" data-testid="site-socials">{Object.entries(d.socials).map(([k, v]) => <a key={k} href={v} target="_blank" rel="noreferrer" className="px-3 py-1 rounded-full border text-xs capitalize inline-flex items-center gap-1 bg-white" data-testid={`doctor-social-${k}`}><Globe size={12} />{k.replace("_", " ")}</a>)}</div> : null,
  };
  const twoCol = new Set(["about", "specialities", "qualifications", "clinic", "timings"]);
  const out = [];
  let grid = [];
  order.filter(on).forEach((k) => {
    if (!blocks[k]) return;
    if (twoCol.has(k)) grid.push(blocks[k]);
    else { if (grid.length) { out.push(<div key={`g${out.length}`} className={`grid gap-4 ${wide ? "grid-cols-2" : ""}`}>{grid}</div>); grid = []; } out.push(blocks[k]); }
  });
  if (grid.length) out.push(<div key="glast" className={`grid gap-4 ${wide ? "grid-cols-2" : ""}`}>{grid}</div>);
  return (
    <div ref={ref} className="min-h-full font-body" style={{ background: c.background || "#F7F7F9", color: c.text }} data-testid="public-doctor">
      <header className="bg-white border-b px-5 h-16 flex items-center gap-4" style={{ borderBottom: `3px solid ${c.header}` }}>
        <img src="/brand/rescigo-logo.png" alt="Rescigo Health" className="h-8 w-auto" data-testid="brand-logo" />
        <div className="h-8 w-px bg-[#E5E7EB]" />
        <div className="min-w-0"><div className="font-bold truncate" style={{ color: c.header }}>{name}</div>{d.specialty && <div className="text-xs text-[#6B7280] truncate">{d.specialty}</div>}</div>
        {wide && <nav className="ml-auto flex gap-5 text-sm font-medium">{[["about", "About"], ["services", "Services"], ["clinic", "Clinic"], ["articles", "Health Articles"]].filter(([k]) => on(k === "services" ? "specialities" : k)).map(([k, l]) => <a key={k} href={`#${k}`} className="hover:underline">{l}</a>)}</nav>}
        <button type="button" onClick={() => book("clinic")} className={`${wide ? "" : "ml-auto"} h-10 px-4 rounded-xl text-white text-sm font-semibold inline-flex items-center gap-1`} style={{ background: c.button }} data-testid="site-book-cta"><CalendarCheck size={16} />Book Appointment</button>
      </header>
      <div className="max-w-6xl mx-auto px-4 py-6 space-y-4">{out}
        <div className="text-center text-xs text-[#9CA3AF] pt-4 flex items-center justify-center gap-1.5" data-testid="site-powered"><img src="/brand/rescigo-mark-128.png" alt="" className="h-4" />Powered by Rescigo Health</div>
      </div>
    </div>
  );
}
