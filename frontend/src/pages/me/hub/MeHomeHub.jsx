import React, { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { toast } from "sonner";
import {
  HandWaving, MapPin, CaretDown, CaretRight, Wallet, Receipt, Plus, Biohazard, Bed, FirstAid, Ambulance, SquaresFour,
  Ticket, Headset, Package, Prescription, ShoppingBag, Star, Check,
} from "@phosphor-icons/react";
import { custApi, formatErr } from "../../../lib/customerApi";
import { useCustAuth } from "../../../lib/customerAuth";
import { useSavedPlaces, AddPlaceSheet } from "../../../components/SavedPlaces";
import { placeIcon } from "../../../components/PlaceMapEditor";
import { SectionHead, ServiceCard, ActionRow, ArtImage, bannerImg } from "./HubUI";
import { useCustomerCms } from "../../../lib/useCustomerCms";
import { soonMenuFor } from "../../../lib/menuIcons";

const inr = (n) => `₹${Math.round(Number(n || 0)).toLocaleString("en-IN")}`;

function LocationPicker() {
  const sp = useSavedPlaces();
  const [open, setOpen] = useState(false);
  const [adding, setAdding] = useState(false);
  const ref = useRef(null);
  useEffect(() => {
    const off = (e) => { if (ref.current && !ref.current.contains(e.target)) setOpen(false); };
    document.addEventListener("pointerdown", off);
    return () => document.removeEventListener("pointerdown", off);
  }, []);
  const def = sp.places.find((p) => p.id === sp.default_place_id);
  const pick = async (p) => {
    setOpen(false);
    if (p.id === sp.default_place_id) return;
    try {
      const r = await custApi.post(`/me/saved-places/${p.id}/default`);
      sp.setData({ ...r.data, ready: true });
      toast.success(`Location set to ${p.name}`);
    } catch (e) { toast.error(formatErr(e)); }
  };
  const short = (a) => (a || "").split(",").slice(0, 2).join(",").trim();
  return (
    <div className="relative shrink-0 max-w-[48%]" ref={ref}>
      <button type="button" onClick={() => (sp.places.length ? setOpen((o) => !o) : setAdding(true))} data-testid="home-location-btn"
              className="w-full flex items-center gap-2 rounded-[18px] bg-white px-3 py-2.5 shadow-[0_6px_20px_rgba(17,24,39,0.08)] border border-[#F3F4F6] text-left active:scale-[0.98] transition-transform">
        <MapPin size={22} weight="fill" className="text-[#E11D2E] shrink-0"/>
        <span className="min-w-0">
          <span className="block text-[10px] text-[#6B7280]">Saved Location</span>
          <span className="block text-[13px] font-bold text-[#0B1340] truncate" data-testid="home-location-name">
            {def ? `${def.name}${def.address ? ` · ${short(def.address)}` : ""}` : sp.ready ? "Add a location" : "…"}</span>
        </span>
        <CaretDown size={16} weight="bold" className={`text-[#E11D2E] shrink-0 transition-transform ${open ? "rotate-180" : ""}`}/>
      </button>
      {open && (
        <div className="absolute right-0 top-[calc(100%+6px)] z-40 w-[250px] rounded-2xl bg-white shadow-[0_18px_40px_rgba(17,24,39,0.18)] border border-[#F3F4F6] p-1.5" data-testid="home-location-menu">
          {sp.places.map((p) => {
            const Icon = placeIcon(p.label);
            const on = p.id === sp.default_place_id;
            return (
              <button key={p.id} type="button" onClick={() => pick(p)} data-testid={`home-location-${p.id}`}
                      className={`w-full flex items-start gap-2 rounded-xl px-2.5 py-2 text-left ${on ? "bg-[#FFF1F2]" : "hover:bg-[#F9FAFB]"}`}>
                <Icon size={18} weight={on ? "fill" : "regular"} className="text-[#E11D2E] mt-0.5 shrink-0"/>
                <span className="flex-1 min-w-0"><span className="block text-[13px] font-semibold text-[#0B1340]">{p.name}</span>
                  <span className="block text-[11px] text-[#6B7280] truncate">{p.address}</span></span>
                {on && <Check size={16} weight="bold" className="text-[#E11D2E] mt-0.5"/>}
              </button>
            );
          })}
          <button type="button" onClick={() => { setOpen(false); setAdding(true); }} data-testid="home-location-add"
                  className="w-full flex items-center gap-2 rounded-xl px-2.5 py-2 text-[13px] font-semibold text-[#E11D2E] hover:bg-[#FFF1F2]">
            <Plus size={16} weight="bold"/> Add new place</button>
          <Link to="/me/profile" className="block px-2.5 py-1.5 text-[11px] text-[#6B7280]" data-testid="home-location-manage">Manage saved places</Link>
        </div>
      )}
      <AddPlaceSheet open={adding} onClose={() => setAdding(false)} onSaved={(d) => { setAdding(false); sp.setData({ ...d, ready: true }); }}/>
    </div>
  );
}

const FALLBACK = [
  { id: "f1", image_url: "/app-art/home_banner.webp", title: "Complete Healthcare\n& Waste Management", highlight: "in One Platform", subtitle: "Safe. Compliant. Reliable.", link: "/me/health" },
];

function HeroCarousel() {
  const [slides, setSlides] = useState(null);
  const [i, setI] = useState(0);
  const touch = useRef(null);
  useEffect(() => { custApi.get("/me/cms/home-banners").then((r) => setSlides(r.data.banners || [])).catch(() => setSlides(FALLBACK)); }, []);
  const n = slides?.length || 0;
  useEffect(() => { if (n < 2) return undefined; const t = setInterval(() => setI((x) => (x + 1) % n), 5000); return () => clearInterval(t); }, [n]);
  if (slides && !n) return null;
  return (
    <section className="mx-4 mt-4 relative overflow-hidden rounded-[26px] bg-gradient-to-br from-white via-[#FFF5F6] to-[#FDE8EB] shadow-[0_10px_30px_rgba(17,24,39,0.07)] border border-[#FCE7EA] h-[190px]"
             data-testid="home-hero"
             onTouchStart={(e) => { touch.current = e.touches[0].clientX; }}
             onTouchEnd={(e) => { const d = e.changedTouches[0].clientX - (touch.current ?? 0); if (n > 1 && Math.abs(d) > 40) setI((x) => (x + (d < 0 ? 1 : n - 1)) % n); }}>
      <svg className="absolute -right-6 -bottom-10 w-[75%] h-[85%] text-[#E11D2E]" viewBox="0 0 300 160" fill="none" aria-hidden>
        <path d="M0 160 C 90 150, 170 110, 300 30 L300 160 Z" fill="currentColor" opacity=".9"/>
      </svg>
      {(slides || []).map((s, k) => {
        const ext = s.link?.startsWith("https://");
        const Cmp = ext ? "a" : Link;
        const linkProps = ext ? { href: s.link, target: "_blank", rel: "noopener noreferrer" } : { to: s.link || "/me" };
        return (
          <Cmp key={s.id || k} {...linkProps} data-testid={`home-hero-slide-${k}`} aria-hidden={k !== i % n}
               className={`absolute inset-0 flex transition-opacity duration-500 ${k === i % n ? "opacity-100" : "opacity-0 pointer-events-none"}`}>
            <div className="relative z-10 w-[58%] pl-5 pt-5">
              <div className="font-display font-black text-[20px] leading-[1.1] text-[#0B1340] whitespace-pre-line">
                {s.title}{s.highlight && <div className="text-[#E11D2E]">{s.highlight}</div>}
              </div>
              {s.subtitle && <div className="mt-2 text-[12px] text-[#374151]">{s.subtitle}</div>}
            </div>
            {s.image_url && <ArtImage src={bannerImg(s.image_url)} className="absolute right-2 top-3 bottom-6 w-[44%]" glow={false}/>}
          </Cmp>
        );
      })}
      {n > 1 && (
        <div className="absolute left-5 bottom-3.5 z-10 flex gap-1.5" data-testid="home-hero-dots">
          {slides.map((s, k) => (
            <button key={s.id || k} type="button" onClick={() => setI(k)} aria-label={`Slide ${k + 1}`} data-testid={`home-hero-dot-${k}`}
                    className={`h-2 rounded-full transition-all duration-300 ${k === i % n ? "w-5 bg-[#E11D2E]" : "w-2 bg-[#D1D5DB]"}`}/>
          ))}
        </div>
      )}
    </section>
  );
}

/** Home screen: greeting + saved location, wallet & dues, banner carousel, featured services, quick actions. */
export default function MeHomeHub({ healthOnly }) {
  const { customer } = useCustAuth();
  const cms = useCustomerCms();
  const [sum, setSum] = useState(null);
  useEffect(() => { custApi.get("/me/summary").then((r) => setSum(r.data)).catch(() => setSum({})); }, []);
  const first = (customer?.name || "there").trim().split(/\s+/)[0];
  const name = first.charAt(0).toUpperCase() + first.slice(1);

  const featured = [
    !healthOnly && { to: "/me/requests?action=new", icon: Biohazard, title: "Biomedical\nWaste Collection", desc: "Compliant, safe and scheduled disposal", tone: "red", color: "#111827", testid: "home-feat-waste" },
    !healthOnly && { to: "/me/hygiene/bags", icon: ShoppingBag, title: "Buy\nBiohazard Bags", desc: "Certified, leak-proof and CPCB compliant", tone: "orange", color: "#E11D2E", testid: "home-feat-bags" },
    { to: "/me/rentals", icon: Bed, title: "Medical\nEquipment Rental", desc: "Beds, wheelchairs, oxygen and more", tone: "purple", color: "#7C3AED", testid: "home-feat-rentals" },
    { to: "/me/pharmacy", icon: FirstAid, title: "Buy\nEmergency Medicine", desc: "Order essential medicines quickly", tone: "green", color: "#16A34A", testid: "home-feat-medicine" },
    { to: "/me/health/ambulance", icon: Ambulance, title: "Book\nAmbulance", desc: "Emergency & patient transportation", tone: "blue", color: "#E11D2E", testid: "home-feat-ambulance" },
    { to: "/me/health", icon: SquaresFour, title: "More Services", desc: "Explore all health and hygiene services", tone: "red", color: "#E11D2E", testid: "home-feat-more" },
  ].filter(Boolean);

  return (
    <div className="font-body pb-4" data-testid="me-home-hub">
      <div className="px-5 pt-4 flex items-start gap-3">
        <div className="flex-1 min-w-0">
          <h1 className="font-display font-black text-[26px] leading-tight text-[#0B1340] flex items-center gap-1.5" data-testid="home-greeting">
            Hello, {name} <HandWaving size={26} weight="fill" className="text-[#F5B70A] origin-bottom-right animate-[wave_1.6s_ease-in-out_1]"/></h1>
          <p className="text-[12px] text-[#374151] mt-1 leading-snug">Manage your healthcare and hygiene services in one place.</p>
        </div>
        <LocationPicker/>
      </div>

      <div className="mx-4 mt-4 rounded-[22px] bg-white shadow-[0_8px_26px_rgba(17,24,39,0.07)] border border-[#F3F4F6] px-3 py-3 flex items-center gap-2" data-testid="home-money">
        <Link to="/me/wallet" className="flex items-center gap-2 flex-1 min-w-0" data-testid="home-wallet">
          <Wallet size={26} className="text-[#E11D2E] shrink-0"/>
          <span className="min-w-0"><span className="block text-[11px] text-[#374151]">Wallet Balance</span>
            <span className="block font-display font-black text-[16px] text-[#0B1340] whitespace-nowrap" data-testid="home-wallet-balance">{sum ? inr(sum.wallet) : "—"}</span></span>
        </Link>
        <span className="w-px h-9 bg-[#E5E7EB]"/>
        <Link to="/me/dues" className="flex items-center gap-2 flex-1 min-w-0 pl-1" data-testid="home-dues">
          <Receipt size={26} className="text-[#E11D2E] shrink-0"/>
          <span className="min-w-0"><span className="block text-[11px] text-[#374151]">Total Due</span>
            <span className="block font-display font-black text-[16px] text-[#E11D2E] whitespace-nowrap" data-testid="home-dues-amount">{sum ? inr(sum.dues?.amount) : "—"}</span></span>
        </Link>
        <Link to="/me/wallet?recharge=1" data-testid="home-add-money"
              className="shrink-0 h-8 px-2.5 rounded-full border-[1.5px] border-[#E11D2E] text-[#E11D2E] text-[12px] font-semibold inline-flex items-center gap-1 active:bg-[#FFF1F2]">
          <Plus size={12} weight="bold"/>Add Money</Link>
      </div>

      <HeroCarousel/>

      <SectionHead title="Featured Services" to="/me/health" testid="home-view-all" linkText="View All Services"/>
      <div className={`px-4 grid grid-cols-2 ${featured.length % 3 === 0 ? "min-[400px]:grid-cols-3" : ""} gap-2.5`} data-testid="home-featured">
        {featured.map((f) => <ServiceCard key={f.testid} {...f} bare soon={!!soonMenuFor(cms.menus, f.to.split("?")[0])}/>)}
      </div>

      <SectionHead title="Quick Actions"/>
      <ActionRow testid="home-quick" items={[
        { to: "/me/customer-care", icon: Ticket, label: "My Tickets\n& Support", testid: "home-qa-tickets" },
        { to: "/me/chat", icon: Headset, label: "Customer Care\n(24 × 7)", testid: "home-qa-care" },
        { to: "/me/my-bookings", icon: Package, label: "My Orders\n& Bookings", testid: "home-qa-orders" },
        { to: "/me/pharmacy", icon: Prescription, label: "My Prescriptions\nUpload / Refill", testid: "home-qa-rx" }]}/>
      <Link to="/me/nearby" className="mx-4 mt-3 flex items-center gap-3 rounded-2xl bg-white border border-[#F3F4F6] px-4 py-3 shadow-[0_6px_20px_rgba(17,24,39,0.06)] active:scale-[0.99] transition-transform" data-testid="home-nearby">
        <MapPin size={22} weight="fill" className="text-[#E11D2E] shrink-0"/>
        <span className="flex-1"><span className="block text-[13.5px] font-bold text-[#0B1340]">Find nearby partners</span><span className="block text-[11.5px] text-[#6B7280]">Verified pharmacies, labs and equipment providers on a map</span></span>
        <CaretRight size={16} weight="bold" className="text-[#E11D2E]"/>
      </Link>
      {sum?.rewards > 0 && (
        <Link to="/me/affiliate" className="mx-4 mt-3 flex items-center gap-2 rounded-2xl bg-[#FFFBEB] px-3 py-2 text-[12px] text-[#92400E]" data-testid="home-rewards">
          <Star size={16} weight="fill" className="text-[#F59E0B]"/>You have {inr(sum.rewards)} in rewards</Link>
      )}
    </div>
  );
}
