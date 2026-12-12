import React, { useState } from "react";
import { Link, NavLink, useNavigate } from "react-router-dom";
import { toast } from "sonner";
import {
  Heartbeat, Recycle, Wheelchair, ShoppingCartSimple, ArrowLeft, ArrowRight, CaretRight,
  MagnifyingGlass, Microphone, Heart, Package,
} from "@phosphor-icons/react";
import { cart } from "../../../lib/cart";

export const ART = (n) => `/app-art/${n}.webp`;
export const bannerImg = (u) => (u && u.startsWith("/api/") ? `${process.env.REACT_APP_BACKEND_URL}${u}` : u);
export const RED = "#E11D2E";
export const NAVY = "#0B1340";

export const HUB_TABS = [
  { key: "health", to: "/me/health", label: "Health Services", icon: Heartbeat },
  { key: "hygiene", to: "/me/hygiene", label: "Hygiene Services", icon: Recycle },
  { key: "rentals", to: "/me/rentals", label: "Rentals", icon: Wheelchair },
  { key: "store", to: "/me/care-store", label: "Care Store", icon: ShoppingCartSimple },
];

/** The 4 big service tabs under the header; the active one is a red pill. */
export function ServiceTabs({ tabs, forceActive }) {
  return (
    <div className="px-3 pt-2" data-testid="hub-tabs">
      <div className="grid gap-1.5 rounded-[22px] bg-white p-1 shadow-[0_6px_22px_rgba(17,24,39,0.07)] border border-[#F3F4F6]"
           style={{ gridTemplateColumns: `repeat(${tabs.length}, minmax(0,1fr))` }}>
        {tabs.map((t) => (
          <NavLink key={t.key} to={t.to} data-testid={`hub-tab-${t.key}`}
                   className={({ isActive }) => {
                     const on = forceActive ? forceActive === t.key : isActive;
                     return `flex flex-col items-center justify-center gap-1 min-h-[64px] rounded-[18px] px-1 text-center transition-colors duration-200 ${
                       on ? "bg-gradient-to-b from-[#F0283A] to-[#D7102A] text-white shadow-[0_8px_18px_rgba(225,29,46,0.35)]" : "text-[#0B1340] hover:bg-[#FFF5F5]"}`;
                   }}>
            {({ isActive }) => {
              const on = forceActive ? forceActive === t.key : isActive;
              return (<>
                <span className="relative"><t.icon size={24} weight={on ? "fill" : "regular"}/>
                  {t.soon && <span className="absolute -top-2 -right-6 px-1.5 rounded-full bg-[#F59E0B] text-white text-[9px] font-bold ring-2 ring-white" data-testid={`hub-tab-soon-${t.key}`}>Soon</span>}</span>
                <span className="text-[11px] font-semibold leading-tight">{t.label}</span>
              </>);
            }}
          </NavLink>
        ))}
      </div>
    </div>
  );
}

export const BackLink = ({ to, label, testid = "hub-back" }) => {
  const nav = useNavigate();
  return (
    <button type="button" onClick={() => (to ? nav(to) : nav(-1))} data-testid={testid}
            className="mx-4 mt-4 inline-flex items-center gap-2 h-9 px-3 -ml-0 rounded-full bg-[#F9FAFB] text-[14px] font-semibold text-[#0B1340] active:scale-95 transition-transform">
      <ArrowLeft size={18} weight="bold" className="text-[#E11D2E]"/>{label}
    </button>
  );
};

/** Crisp 3D picture with an optional soft pink glow drawn in CSS (no baked-in backdrop). */
export const ArtImage = ({ src, className = "", glow = true, alt = "" }) => (
  <div className={`${glow ? "art-glow" : ""} ${className.includes("absolute") ? "" : "relative"} pointer-events-none select-none ${className}`}>
    <img src={src} alt={alt} decoding="async" className="w-full h-full object-contain drop-shadow-[0_10px_14px_rgba(17,24,39,0.12)] animate-[fadeIn_.5s_ease-out]"/>
  </div>
);

/** Big two-tone title on the left, 3D picture on the right. */
export const Hero = ({ t1, t2, sub, img, testid }) => (
  <section className="relative px-5 pt-3 pb-1 min-h-[176px] overflow-hidden" data-testid={testid}>
    <ArtImage src={img} className="absolute right-3 top-1 w-[38%] max-w-[210px] h-[168px]"/>
    <div className="relative w-[58%]">
      <h1 className="font-display font-black text-[25px] min-[400px]:text-[27px] leading-[1.08] tracking-tight text-[#0B1340]">
        {t1}<br/><span className="text-[#E11D2E]">{t2}</span>
      </h1>
      <p className="mt-2 text-[13px] leading-snug text-[#4B5563]">{sub}</p>
    </div>
  </section>
);

/** White card with icon + two-line labels separated by thin dividers. */
export const FeatureStrip = ({ items, tint, testid }) => (
  <div className={`mx-4 mt-3 rounded-[22px] ${tint ? "bg-[#FFF5F5]" : "bg-white shadow-[0_8px_26px_rgba(17,24,39,0.07)] border border-[#F3F4F6]"} px-2 py-3 flex divide-x divide-[#F1D5D8]`} data-testid={testid}>
    {items.map(({ icon: Icon, label }) => (
      <div key={label} className="flex-1 flex flex-col items-center gap-1.5 px-1 text-center">
        <Icon size={26} className="text-[#E11D2E]"/>
        <span className="text-[11px] font-medium leading-tight text-[#0B1340] whitespace-pre-line">{label}</span>
      </div>
    ))}
  </div>
);

export const SectionHead = ({ title, to, testid, linkText = "View All" }) => (
  <div className="px-5 mt-6 mb-3 flex items-center">
    <h2 className="font-display font-black text-[20px] text-[#0B1340] flex-1">{title}</h2>
    {to && <Link to={to} data-testid={testid} className="text-[13px] font-semibold text-[#E11D2E] inline-flex items-center gap-1">{linkText} <ArrowRight size={14} weight="bold"/></Link>}
  </div>
);

const TINTS = {
  red: ["#FFF1F2", "#F43F5E"], purple: ["#F5F3FF", "#8B5CF6"], green: ["#ECFDF5", "#16A34A"],
  orange: ["#FFF7ED", "#F97316"], blue: ["#EFF6FF", "#3B82F6"], pink: ["#FDF2F8", "#EC4899"],
};

/** Pastel service tile: coloured icon square, arrow chip, title, two-line note. */
export const ServiceCard = ({ to, icon: Icon, title, desc, tone = "red", testid, onClick, bare = false, color, soon = false }) => {
  const [bg, fg] = TINTS[tone] || TINTS.red;
  const Cmp = to ? Link : "button";
  return (
    <Cmp to={to} onClick={onClick} type={to ? undefined : "button"} data-testid={testid}
         className="relative text-left rounded-[22px] p-3.5 min-h-[150px] active:scale-[0.98] transition-transform shadow-[0_6px_18px_rgba(17,24,39,0.05)]"
         style={{ background: `linear-gradient(160deg, ${bg}, #ffffff)` }}>
      {bare ? <Icon size={40} weight="duotone" style={{ color: color || fg }}/> : (
        <span className="w-11 h-11 rounded-2xl flex items-center justify-center text-white shadow-sm" style={{ background: fg }}>
          <Icon size={22} weight="fill"/>
        </span>)}
      {soon && <span className="absolute left-3 top-3 px-2 py-0.5 rounded-full bg-[#F59E0B] text-white text-[10px] font-bold" data-testid={`${testid}-soon`}>Soon</span>}
      <span className="absolute right-3 top-3 w-8 h-8 rounded-full bg-white flex items-center justify-center shadow-sm" style={{ color: fg }}>
        <ArrowRight size={15} weight="bold"/>
      </span>
      <div className="mt-3 font-display font-black text-[15px] leading-tight text-[#0B1340] whitespace-pre-line">{title}</div>
      <div className="mt-1 text-[12px] leading-snug" style={{ color: "#4B5563" }}>{desc}</div>
    </Cmp>
  );
};

/** Photo tile with a 3D picture on top and name + arrow chip at the bottom. */
export const PictureTile = ({ to, img, label, tone = "red", testid }) => {
  const [bg] = TINTS[tone] || TINTS.red;
  return (
    <Link to={to} data-testid={testid}
          className="rounded-[20px] p-2 pb-2.5 flex flex-col active:scale-[0.97] transition-transform shadow-[0_6px_16px_rgba(17,24,39,0.05)]"
          style={{ background: `linear-gradient(170deg, ${bg}, #fff)` }}>
      <img src={img} alt="" loading="lazy" className="h-[70px] w-full object-contain"/>
      <div className="mt-1.5 flex items-end gap-1">
        <span className="flex-1 text-[11px] font-bold leading-tight text-[#0B1340]">{label}</span>
        <span className="w-6 h-6 rounded-full bg-white shadow-sm flex items-center justify-center text-[#E11D2E] shrink-0"><ArrowRight size={11} weight="bold"/></span>
      </div>
    </Link>
  );
};

/** Small square tile: icon on top, label below. */
const LinkOrButton = ({ to, onClick, ...rest }) => (to ? <Link to={to} {...rest}/> : <button type="button" onClick={onClick} {...rest}/>);

export const IconTile = ({ to, onClick, icon: Icon, label, color = RED, bg = "#FFFFFF", testid }) => (
  <LinkOrButton to={to} onClick={onClick} data-testid={testid}
        className="rounded-[18px] min-h-[92px] p-2 flex flex-col items-center justify-center gap-1.5 text-center active:scale-[0.96] transition-transform shadow-[0_4px_14px_rgba(17,24,39,0.06)] border border-[#F3F4F6]"
        style={{ background: bg }}>
    <Icon size={30} weight="duotone" style={{ color }}/>
    <span className="text-[10px] min-[400px]:text-[11px] font-semibold leading-tight text-[#0B1340] whitespace-pre-line">{label}</span>
  </LinkOrButton>
);

/** Pink promo banner: title, text, red pill button; optional picture on the right. */
export const PromoBanner = ({ icon: Icon, title, t2, text, cta, to, onClick, img, testid }) => (
  <section className="mx-4 mt-6 relative overflow-hidden rounded-[24px] bg-gradient-to-br from-[#FFF1F2] to-[#FFE4E8] p-4 min-h-[128px]" data-testid={testid}>
    {img && <ArtImage src={img} glow={false} className="absolute right-2 bottom-2 top-2 w-[38%]"/>}
    <div className={`relative ${img ? "w-[60%]" : ""} flex gap-3`}>
      {Icon && <Icon size={40} className="text-[#E11D2E] shrink-0"/>}
      <div>
        <div className="font-display font-black text-[18px] leading-tight text-[#0B1340]">{title}{t2 && <> <span className="text-[#E11D2E]">{t2}</span></>}</div>
        <div className="mt-1 text-[12px] leading-snug text-[#4B5563]">{text}</div>
        <LinkOrButton to={to} onClick={onClick} data-testid={`${testid}-cta`}
              className="mt-3 inline-flex items-center gap-1.5 h-9 px-4 rounded-full bg-[#E11D2E] text-white text-[13px] font-semibold shadow-[0_6px_14px_rgba(225,29,46,0.3)] active:scale-95 transition-transform">
          {cta} <ArrowRight size={14} weight="bold"/></LinkOrButton>
      </div>
    </div>
  </section>
);

/** Row of evenly split actions inside one white card. */
export const ActionRow = ({ items, testid }) => (
  <div className="mx-4 rounded-[22px] bg-white shadow-[0_8px_26px_rgba(17,24,39,0.07)] border border-[#F3F4F6] py-3 flex divide-x divide-[#F3F4F6]" data-testid={testid}>
    {items.map(({ to, icon: Icon, label, testid: t, onClick }) => {
      const Cmp = to ? Link : "button";
      return (
        <Cmp key={label} to={to} onClick={onClick} type={to ? undefined : "button"} data-testid={t}
             className="flex-1 flex flex-col items-center gap-1.5 px-1 text-center active:scale-95 transition-transform">
          <Icon size={28} className="text-[#E11D2E]"/>
          <span className="text-[12px] font-medium leading-tight text-[#0B1340] whitespace-pre-line">{label}</span>
        </Cmp>
      );
    })}
  </div>
);

/** Full-width list link with tinted icon, title and note. */
export const ListLink = ({ to, icon: Icon, title, note, tone = "red", testid, onClick }) => {
  const [bg, fg] = TINTS[tone] || TINTS.red;
  const Cmp = to ? Link : "button";
  return (
    <Cmp to={to} onClick={onClick} type={to ? undefined : "button"} data-testid={testid}
         className="w-full text-left flex items-center gap-3 rounded-[20px] bg-white border border-[#F3F4F6] shadow-[0_6px_18px_rgba(17,24,39,0.05)] px-3.5 py-3 active:scale-[0.99] transition-transform">
      <span className="w-12 h-12 rounded-2xl flex items-center justify-center shrink-0" style={{ background: bg, color: fg }}>
        <Icon size={24} weight="duotone"/>
      </span>
      <span className="flex-1 min-w-0">
        <span className="block font-display font-black text-[15px] text-[#0B1340] leading-tight">{title}</span>
        <span className="block text-[12px] text-[#4B5563] mt-0.5 truncate">{note}</span>
      </span>
      <CaretRight size={18} className="text-[#6B7280] shrink-0"/>
    </Cmp>
  );
};

export function SearchBar({ placeholder, onSearch, testid }) {
  const [q, setQ] = useState("");
  const voice = () => {
    const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SR) return toast.info("Voice search isn't supported on this browser");
    const r = new SR(); r.lang = "en-IN";
    r.onresult = (e) => { const t = e.results[0][0].transcript; setQ(t); onSearch(t); };
    r.start();
  };
  return (
    <form onSubmit={(e) => { e.preventDefault(); onSearch(q); }}
          className="mx-4 mt-4 h-[52px] rounded-[18px] border-[1.5px] border-[#F87171] bg-white flex items-center gap-2 px-4 focus-within:ring-4 focus-within:ring-[#E11D2E]/10 transition-shadow">
      <MagnifyingGlass size={22} className="text-[#E11D2E]"/>
      <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={placeholder} data-testid={testid}
             className="flex-1 min-w-0 bg-transparent outline-none text-[14px] placeholder:text-[#6B7280]"/>
      <button type="button" onClick={voice} data-testid={`${testid}-voice`} aria-label="Voice search"><Microphone size={22} weight="fill" className="text-[#E11D2E]"/></button>
    </form>
  );
}

const price = (p) => (p.type === "rental"
  ? (p.daily_rate != null ? `₹${p.daily_rate} / day` : p.monthly_rate != null ? `₹${p.monthly_rate} / mo` : "On request")
  : `₹${Number(p.price ?? 0).toLocaleString("en-IN")}${p.unit && p.unit !== "unit" ? ` / ${p.unit}` : ""}`);

/** Product card with photo, name, price chip, wishlist heart and Add to Cart. */
export function ProductCard({ p }) {
  const [fav, setFav] = useState(() => (JSON.parse(localStorage.getItem("rescigo_wish") || "[]")).includes(p.id));
  const toggleFav = () => {
    const w = new Set(JSON.parse(localStorage.getItem("rescigo_wish") || "[]"));
    if (w.has(p.id)) w.delete(p.id); else w.add(p.id);
    localStorage.setItem("rescigo_wish", JSON.stringify([...w])); setFav(w.has(p.id));
  };
  const out = p.stock === 0;
  return (
    <div className="relative w-[46%] min-w-[150px] shrink-0 snap-start rounded-[20px] bg-white border border-[#F3F4F6] shadow-[0_6px_18px_rgba(17,24,39,0.06)] p-3 flex flex-col" data-testid={`shop-product-${p.id}`}>
      <button type="button" onClick={toggleFav} className="absolute right-2.5 top-2.5 z-10" data-testid={`shop-fav-${p.id}`} aria-label="Save">
        <Heart size={20} weight={fav ? "fill" : "regular"} className="text-[#E11D2E]"/>
      </button>
      <Link to={`/me/services/partner/${p.partner_id}`} className="h-[92px] flex items-center justify-center">
        {p.image_url ? <img src={p.image_url} alt={p.name} loading="lazy" className="max-h-full max-w-full object-contain"/>
          : <Package size={44} weight="duotone" className="text-[#FCA5A5]"/>}
      </Link>
      <div className="mt-2 text-[13px] font-bold leading-tight text-[#0B1340] line-clamp-2 min-h-[32px]">{p.name}</div>
      {p.pack_info && <div className="text-[11px] text-[#6B7280]">{p.pack_info}</div>}
      <span className="mt-1.5 self-start rounded-md bg-[#FFF1F2] px-2 py-0.5 text-[12px] font-bold text-[#E11D2E]">{price(p)}</span>
      <button type="button" disabled={out} data-testid={`shop-add-${p.id}`}
              onClick={() => { cart.add(p); toast.success(`${p.name} added to cart`); }}
              className="mt-2.5 h-9 rounded-xl border border-[#E11D2E] text-[#E11D2E] text-[12px] font-semibold inline-flex items-center justify-center gap-1.5 active:bg-[#FFF1F2] disabled:opacity-40 transition-colors">
        <ShoppingCartSimple size={15}/>{out ? "Out of stock" : "Add to Cart"}
      </button>
    </div>
  );
}
