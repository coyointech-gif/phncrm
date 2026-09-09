import React, { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import {
  Leaf, CurrencyInr, Package, Certificate, Calendar,
  ArrowRight, Warning, MapPin, ShoppingBag, Plus, X,
  Microphone, Stop, Trash, Play,
  Truck, Recycle, Heartbeat, Stethoscope, TestTube, PersonSimple,
  FirstAidKit, Wheelchair, ClipboardText, HandHeart,
  Bell, MagnifyingGlass, QrCode, User, Wallet, Gift, UsersThree,
  Pill, HouseSimple, DotsNine, Virus, HandSoap, Ambulance, ShareNetwork, Clock,
  CheckCircle, Lock,
} from "@phosphor-icons/react";
import { ISSUE_TAGS } from "../../lib/grievanceTags";
import { custApi } from "../../lib/customerApi";
import { useCustAuth } from "../../lib/customerAuth";
import { toast } from "sonner";
import { RIGO_AVATAR_URL } from "../../components/rigo";
import { MeStagger } from "./MeUI";
import MeHomeBanners from "./MeHomeBanners";
import AmbulanceMiniTracker from "../../components/AmbulanceMiniTracker";
import { useCustomerCms } from "../../lib/useCustomerCms";

const MOODS = [
  { key: "normal",    label: "Fine",       emoji: "🙂" },
  { key: "cool",      label: "Neutral",    emoji: "😐" },
  { key: "angry",     label: "Frustrated", emoji: "😠" },
  { key: "very_bad",  label: "Very upset", emoji: "😡" },
];

const ISSUE_TAGS_LOCAL = ISSUE_TAGS;  // re-alias for existing map calls

const HeroStat = ({ label, value }) => (
  <div className="px-3 py-2.5 text-center">
    <div className="text-[9px] uppercase tracking-[0.16em] text-white/60 font-bold">{label}</div>
    <div className="text-[14px] font-black text-white leading-tight mt-0.5">{value}</div>
  </div>
);

export default function MeDashboard() {
  const [s, setS] = useState(null);
  const [err, setErr] = useState("");
  const [me, setMe] = useState(null);
  const [upcoming, setUpcoming] = useState(null);
  const [specialDates, setSpecialDates] = useState([]);
  const [bagSummary, setBagSummary] = useState(null);
  const [deliveryAlert, setDeliveryAlert] = useState(null);
  const [reqOpen, setReqOpen] = useState(false);
  const cms = useCustomerCms();
  const { customer } = useCustAuth();
  // Iter 220f — mirror the routing gate on the home page so pending /
  // rejected customers can't sneak into hygiene flows via the tiles
  // (Biomedical Waste, Buy Bags, Gloves, Request-a-pickup, Upcoming
  // pickup card, "Buy Bags" CTA at the bottom, etc). Tiles marked
  // `hygiene: true` are routed to `/me/hygiene` instead so the
  // customer sees the friendly verification lock screen with the
  // Chat / Contact-us CTAs.
  const custStatus = (customer?.status || "").toLowerCase();
  const isUnverified = custStatus && custStatus !== "active";
  const hygieneGate = "/me/hygiene";

  const loadBags = () => {
    custApi.get("/me/bags/summary").then(r => setBagSummary(r.data)).catch(() => {});
    custApi.get("/me/bags/delivery-alerts")
      .then(r => setDeliveryAlert(r.data)).catch(() => {});
  };

  useEffect(() => {
    custApi.get("/me/summary")
      .then((r) => setS(r.data))
      .catch((e) => setErr(e?.response?.data?.detail || "Could not load"));
    custApi.get("/me").then(r => setMe(r.data)).catch(() => {});
    custApi.get("/me/next-collection-dates").then(r => setUpcoming(r.data)).catch(() => {});
    custApi.get("/me/special-collection-dates")
      .then(r => setSpecialDates(r.data?.rules || []))
      .catch(() => {});
    loadBags();
  }, []);

  // Iter 153/155 — foreground GPS ping loop. High-accuracy mode, and
  // client-side reject anything worse than 25m so the EagleEye map
  // stays crisp. Ticks every 90s while the tab is visible.
  useEffect(() => {
    if (!("geolocation" in navigator)) return;
    let cancelled = false;
    const push = () => {
      if (document.hidden) return;
      navigator.geolocation.getCurrentPosition(
        (pos) => {
          if (cancelled) return;
          const acc = pos.coords.accuracy;
          if (acc && acc > 25) return;  // skip low-accuracy fixes
          custApi.post("/me/location/ping", {
            lat: pos.coords.latitude,
            lng: pos.coords.longitude,
            accuracy_m: acc || null,
          }).catch(() => { /* silent — best-effort */ });
        },
        () => { /* permission denied or timeout — silent */ },
        { enableHighAccuracy: true, timeout: 15000, maximumAge: 5000 },
      );
    };
    push();
    const iv = setInterval(push, 90_000);
    document.addEventListener("visibilitychange", push);
    return () => {
      cancelled = true;
      clearInterval(iv);
      document.removeEventListener("visibilitychange", push);
    };
  }, []);

  if (err) return <div className="text-sm text-[#C25D38]">{err}</div>;
  if (!s) return <div className="text-sm text-[#8A8780]">Loading…</div>;

  const nextPickup = upcoming?.next || upcoming?.rows?.[0] || null;
  const shortName  = (me?.name || "").split(" ")[0] || "there";
  const now = new Date();
  const timeGreet = now.getHours() < 12 ? "Good morning"
                     : now.getHours() < 17 ? "Good afternoon"
                     : "Good evening";

  const primaryServices = [
    { key: "biomedical-waste", label: "Biomedical\nWaste", icon: Virus,        tone: "red",    to: "/me/requests?new=1",      hygiene: true },
    { key: "medicine-order",   label: "Medicine\nOrder",   icon: Pill,         tone: "green",  to: "/me/services/pharmacy" },
    { key: "health-services",  label: "Health\nServices",  icon: Stethoscope,  tone: "blue",   to: "/me/health" },
    { key: "rent-equipments",  label: "Rent\nEquipments",  icon: Wheelchair,   tone: "purple", to: "/me/services/rentals" },
    { key: "buy-bags",         label: "Buy Biohazard\nBags", icon: ShoppingBag, tone: "orange", to: "/me/services?s=bags",     hygiene: true },
    { key: "gloves-supply",    label: "Gloves\nSupply",    icon: HandSoap,     tone: "mint",   to: "/me/services?s=gloves",   hygiene: true },
    { key: "order-supplies",   label: "Order\nSupplies",   icon: Package,      tone: "amber",  to: "/me/orders" },
    { key: "more",             label: "More\nServices",    icon: DotsNine,     tone: "slate",  to: "/me/services" },
  ];
  const svcTones = {
    red:    "bg-[#FEE2E2] text-[#DC2626]",
    green:  "bg-[#DCFCE7] text-[#15803D]",
    blue:   "bg-[#DBEAFE] text-[#1D4ED8]",
    purple: "bg-[#EDE9FE] text-[#7C3AED]",
    orange: "bg-[#FFEDD5] text-[#EA580C]",
    mint:   "bg-[#CCFBF1] text-[#0F766E]",
    amber:  "bg-[#FEF3C7] text-[#B45309]",
    slate:  "bg-[#F1F5F9] text-[#334155]",
  };

  return (
    <div className="font-body bg-white" data-testid="me-dashboard">
      {/* Global top bar is rendered by MeLayout; MeDashboard focuses on hero + tiles. */}

      {/* ═══════════════════════════════════════════════════════
          HERO · immersive gradient stage with layered depth,
          Rigo mascot, live status ring, and personalized greeting
          ═══════════════════════════════════════════════════════ */}
      <section className="px-5 pt-3 pb-2 relative overflow-visible" data-testid="me-hero">
        <div className="relative rounded-[28px] overflow-hidden bg-gradient-to-br from-[#DC2626] via-[#B91C1C] to-[#7F1D1D] shadow-[0_20px_50px_-20px_rgba(220,38,38,0.55)]">
          {/* Decorative radial glows */}
          <div className="absolute -top-16 -left-16 w-64 h-64 rounded-full bg-white/10 blur-3xl pointer-events-none"/>
          <div className="absolute -bottom-20 -right-16 w-72 h-72 rounded-full bg-[#F5C518]/20 blur-3xl pointer-events-none"/>
          {/* Sparkle noise */}
          <svg aria-hidden="true" className="absolute inset-0 w-full h-full opacity-[0.08] pointer-events-none">
            <defs>
              <pattern id="dot" x="0" y="0" width="24" height="24" patternUnits="userSpaceOnUse">
                <circle cx="1" cy="1" r="1" fill="white"/>
              </pattern>
            </defs>
            <rect width="100%" height="100%" fill="url(#dot)"/>
          </svg>

          <div className="relative px-5 pt-5 pb-5 min-h-[210px]">
            {/* Greeting pill */}
            <div className="inline-flex items-center gap-1.5 text-[10px] uppercase tracking-[0.22em] font-bold bg-white/15 backdrop-blur-md text-white/90 rounded-full px-3 py-1 border border-white/20" data-testid="me-hero-greeting">
              <span className="inline-block w-1.5 h-1.5 rounded-full bg-[#86D67D] animate-pulse"/>
              {timeGreet}
            </div>

            {/* Name */}
            <div className="mt-3 font-display font-black text-[22px] leading-[1.1] tracking-tight text-white">
              Hi <span className="text-[#F5C518]">{shortName}</span> 
            </div>
            <p className="text-[12px] text-white/80 mt-1 leading-snug max-w-[210px]">
              We care for health. You focus on life.
            </p>

            {/* Live status ring — next pickup / active bookings.
                Iter 220f — for unverified customers we route both the
                "Next pickup" chip and the "Request a pickup" CTA to
                the Hygiene gate so they cannot enter waste-management
                flows before verification. */}
            {nextPickup && !isUnverified ? (
              <button
                type="button"
                onClick={() => window.location.href = "/me/tracking"}
                data-testid="me-hero-pickup"
                className="mt-3 inline-flex items-center gap-3 bg-white/15 hover:bg-white/25 backdrop-blur-md text-white rounded-2xl border border-white/25 pl-3 pr-4 py-2 active:scale-[0.98] transition-transform text-left"
              >
                <div className="relative w-9 h-9">
                  <span className="absolute inset-0 rounded-full bg-white/20 animate-ping"/>
                  <div className="relative w-9 h-9 rounded-full bg-white text-[#DC2626] flex items-center justify-center shadow-[0_6px_16px_rgba(0,0,0,0.25)]">
                    <Truck size={18} weight="fill"/>
                  </div>
                </div>
                <div>
                  <div className="text-[9px] uppercase tracking-[0.18em] text-white/70 font-bold">Next pickup</div>
                  <div className="text-[12px] font-bold leading-tight text-white">
                    {new Date(nextPickup.date || nextPickup).toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short" })}
                    {nextPickup.slot && <span className="text-[#F5C518]"> · {nextPickup.slot}</span>}
                  </div>
                </div>
              </button>
            ) : (
              <Link
                to={isUnverified ? hygieneGate : "/me/requests?action=new"}
                data-testid={isUnverified ? "me-hero-request-locked" : "me-hero-request"}
                className="mt-3 inline-flex items-center gap-3 bg-white/15 hover:bg-white/25 backdrop-blur-md text-white rounded-2xl border border-white/25 pl-3 pr-4 py-2 active:scale-[0.98] transition-transform"
              >
                <div className="relative w-9 h-9 rounded-full bg-white text-[#DC2626] flex items-center justify-center shadow-[0_6px_16px_rgba(0,0,0,0.25)]">
                  {isUnverified ? <Lock size={16} weight="fill"/> : <Plus size={18} weight="bold"/>}
                </div>
                <div>
                  <div className="text-[9px] uppercase tracking-[0.18em] text-white/70 font-bold">
                    {isUnverified ? "Verification pending" : "Book now"}
                  </div>
                  <div className="text-[12px] font-bold leading-tight">
                    {isUnverified ? "Unlock hygiene pickups" : "Request a pickup"}
                  </div>
                </div>
              </Link>
            )}

            {/* Mascot — floats against the gradient */}
            <img
              src={RIGO_AVATAR_URL}
              alt="Rigo mascot"
              className="absolute -top-2 -right-2 w-[150px] h-[190px] object-contain pointer-events-none select-none rigo-wave"
              style={{ filter: "drop-shadow(0 25px 30px rgba(0,0,0,0.35))" }}
            />
          </div>
        </div>
      </section>

      {/* ═══════════════════════════════════════════════════════
          TODAY · Pill reminders + active health appointments
          ═══════════════════════════════════════════════════════ */}
      <TodaysCareStrip/>

      {/* ═══════════════════════════════════════════════════════
          QUICK ACCESS · vibrant gradient tabs (Hygiene / Health / Care / Wallet)
          ═══════════════════════════════════════════════════════ */}
      <section className="px-5 mt-4" data-testid="me-quick-access">
        <div className="grid grid-cols-4 gap-2.5">
          {[
            { to: "/me/hygiene", label: "Hygiene",  icon: Recycle,   grad: "from-[#DC2626] to-[#B91C1C]" },
            { to: "/me/health",  label: "Health",   icon: Heartbeat, grad: "from-[#1E3A8A] to-[#1E40AF]" },
            { to: "/me/care",    label: "Daily Care", icon: HandHeart, grad: "from-[#DB2777] to-[#9D174D]" },
            { to: "/me/wallet",  label: "Wallet",   icon: Wallet,    grad: "from-[#15803D] to-[#166534]" },
          ].map(q => (
            <Link key={q.to} to={q.to}
                  data-testid={`me-quick-${q.label.toLowerCase().replace(/\s+/g,"-")}`}
                  className="group relative overflow-hidden rounded-2xl border border-gray-100 bg-white shadow-[0_6px_20px_rgba(0,0,0,0.05)] p-2.5 active:scale-[0.97] transition-transform">
              <div className={`w-11 h-11 rounded-xl bg-gradient-to-br ${q.grad} text-white flex items-center justify-center shadow-inner`}>
                <q.icon size={20} weight="fill"/>
              </div>
              <div className="mt-2 text-[11px] font-bold text-[#111827] leading-tight text-center">{q.label}</div>
            </Link>
          ))}
        </div>
      </section>

      {/* ═══════════════════════════════════════════════════════
          PROMOTIONAL BANNERS · geo-targeted from CMS
          ═══════════════════════════════════════════════════════ */}
      {cms.isFeatureVisible("home", "ads") && <MeHomeBanners/>}

      {/* ═══════════════════════════════════════════════════════
          Iter 155 Phase 1 — Health-first daily strip
          Emergency SOS + today's activity + family cards
          ═══════════════════════════════════════════════════════ */}
      <HealthDailyStrip/>
      <FamilyDashboardStrip/>

      {/* ═══════════════════════════════════════════════════════
          PRIMARY SERVICES · 8-tile card
          ═══════════════════════════════════════════════════════ */}
      <section className="px-5 mt-4" data-testid="me-primary-services">
        <div className="bg-white rounded-3xl border border-gray-100 shadow-[0_8px_24px_rgba(0,0,0,0.04)] p-5">
          <div className="flex items-center justify-between mb-4">
            <div className="flex items-center gap-2">
              <div className="w-7 h-7 rounded-lg bg-[#FEE2E2] text-[#DC2626] flex items-center justify-center">
                <DotsNine size={16} weight="bold"/>
              </div>
              <div className="font-display font-bold text-[15px] text-[#111827]">Primary Services</div>
            </div>
            <Link to="/me/services" className="text-[12px] font-bold text-[#DC2626] inline-flex items-center gap-1">
              View all <ArrowRight size={11} weight="bold"/>
            </Link>
          </div>
          <MeStagger stagger={30}>
            <div className="grid grid-cols-4 gap-3">
              {primaryServices.map(s => {
                const locked = isUnverified && s.hygiene;
                const to = locked ? hygieneGate : s.to;
                return (
                <Link key={s.key} to={to}
                      data-testid={`primary-${s.key}`}
                      className="flex flex-col items-center gap-1.5 active:scale-[0.95] transition-transform">
                  <div className={`relative w-16 h-16 rounded-2xl flex items-center justify-center ${svcTones[s.tone]} ${locked ? "opacity-70" : ""}`}>
                    <s.icon size={26} weight="duotone"/>
                    {locked && (
                      <span data-testid={`primary-${s.key}-lock`}
                            className="absolute -top-1 -right-1 w-5 h-5 rounded-full bg-[#F59E0B] text-white flex items-center justify-center ring-2 ring-white shadow-sm">
                        <Lock size={11} weight="fill"/>
                      </span>
                    )}
                  </div>
                  <span className={`text-[11px] font-semibold leading-tight text-center whitespace-pre-line ${locked ? "text-gray-400" : "text-[#374151]"}`}>
                    {s.label}
                  </span>
                </Link>
                );
              })}
            </div>
          </MeStagger>
        </div>
      </section>

      {/* ═══════════════════════════════════════════════════════
          UPCOMING PICKUP
          ═══════════════════════════════════════════════════════ */}
      {nextPickup && (
        <section className="px-5 mt-4" data-testid="me-upcoming-pickup">
          <div className="relative overflow-hidden rounded-3xl bg-gradient-to-br from-[#FEE2E2] via-[#FECACA] to-[#FEE2E2] border border-red-100 p-5">
            <div className="absolute top-0 right-0 opacity-25">
              <Truck size={128} weight="fill" className="text-[#DC2626]"/>
            </div>
            <div className="relative">
              <span className="inline-block text-[10px] uppercase tracking-widest font-bold bg-[#FFE4E6] text-[#DC2626] rounded-full px-3 py-1">
                Upcoming pickup
              </span>
              <div className="font-display font-black text-lg text-[#111827] mt-3 leading-tight" data-testid="me-pickup-when">
                {new Date(nextPickup.date || nextPickup).toLocaleDateString("en-IN", { weekday: "long", day: "numeric", month: "short" })}
                {nextPickup.slot && <span className="text-[#DC2626]">, {nextPickup.slot}</span>}
              </div>
              <div className="mt-1.5 flex items-center gap-1.5 text-[12px] text-gray-700">
                <MapPin size={12} weight="fill" className="text-[#DC2626]"/>
                <span className="truncate">{me?.address || me?.ward || "Your registered address"}</span>
                <span className="inline-block ml-1 text-[9px] uppercase tracking-widest font-bold bg-white/70 text-[#DC2626] rounded-full px-2 py-0.5">
                  {me?.customer_type || "Residential"}
                </span>
              </div>
              {nextPickup.driver_name && (
                <div className="mt-1 flex items-center gap-1.5 text-[12px] text-gray-700">
                  <User size={12} weight="fill" className="text-[#15803D]"/>
                  Driver: <span className="font-semibold text-[#15803D]">{nextPickup.driver_name}</span>
                </div>
              )}
              <div className="mt-4 grid grid-cols-2 gap-2">
                <Link to="/me/bookings" data-testid="me-pickup-reschedule"
                      className="h-11 rounded-full bg-white text-[#111827] text-[13px] font-bold inline-flex items-center justify-center gap-1.5 active:scale-[0.97] transition-transform border border-gray-100">
                  <Calendar size={14} weight="duotone"/>Reschedule
                </Link>
                <Link to="/me/tracking" data-testid="me-pickup-track"
                      className="h-11 rounded-full bg-[#DC2626] hover:bg-[#B91C1C] text-white text-[13px] font-bold inline-flex items-center justify-center gap-1.5 active:scale-[0.97] transition-transform shadow-[0_10px_25px_rgba(220,38,38,0.30)]">
                  <MapPin size={14} weight="fill"/>Track Pickup
                </Link>
              </div>
            </div>
          </div>
        </section>
      )}

      {/* ═══════════════════════════════════════════════════════
          WALLET · REWARDS · REFER
          ═══════════════════════════════════════════════════════ */}
      <section className="px-5 mt-4" data-testid="me-wallet-strip">
        <div className="bg-white rounded-3xl border border-gray-100 shadow-[0_8px_24px_rgba(0,0,0,0.04)] p-4 grid grid-cols-3 gap-3">
          <Link to="/me/wallet" data-testid="me-wallet"
                className="active:scale-[0.98] transition-transform">
            <div className="flex items-center gap-1.5">
              <div className="w-7 h-7 rounded-lg bg-[#FEE2E2] text-[#DC2626] flex items-center justify-center">
                <Wallet size={14} weight="duotone"/>
              </div>
              <div className="text-[11px] font-semibold text-[#374151]">Wallet</div>
            </div>
            <div className="font-display font-black text-lg text-[#111827] mt-1.5" data-testid="me-wallet-balance">₹{Number(s?.wallet ?? 0).toFixed(2)}</div>
            <div className="text-[11px] text-[#DC2626] font-bold mt-1 inline-flex items-center gap-0.5">
              Add money <ArrowRight size={10} weight="bold"/>
            </div>
          </Link>
          <Link to="/me/affiliate" data-testid="me-rewards"
                className="active:scale-[0.98] transition-transform border-l border-gray-100 pl-3">
            <div className="flex items-center gap-1.5">
              <div className="w-7 h-7 rounded-lg bg-[#FEF3C7] text-[#B45309] flex items-center justify-center">
                <Gift size={14} weight="duotone"/>
              </div>
              <div className="text-[11px] font-semibold text-[#374151]">Rewards</div>
            </div>
            <div className="font-display font-black text-lg text-[#111827] mt-1.5" data-testid="me-rewards-balance">₹{Number(s?.rewards ?? 0).toFixed(2)}</div>
            <div className="text-[11px] text-[#DC2626] font-bold mt-1 inline-flex items-center gap-0.5">
              View <ArrowRight size={10} weight="bold"/>
            </div>
          </Link>
          <Link to="/me/affiliate" data-testid="me-refer"
                className="active:scale-[0.98] transition-transform border-l border-gray-100 pl-3">
            <div className="flex items-center gap-1.5">
              <div className="w-7 h-7 rounded-lg bg-[#DCFCE7] text-[#15803D] flex items-center justify-center">
                <UsersThree size={14} weight="duotone"/>
              </div>
              <div className="text-[11px] font-semibold text-[#374151]">Refer</div>
            </div>
            <div className="text-[11px] text-gray-500 mt-1.5 leading-tight">Invite friends, earn rewards.</div>
            <div className="text-[11px] text-[#DC2626] font-bold mt-1 inline-flex items-center gap-0.5">
              Refer now <ArrowRight size={10} weight="bold"/>
            </div>
          </Link>
        </div>
      </section>

      {/* ═══════════════════════════════════════════════════════
          STAY SAFE · biohazard bags red banner
          ═══════════════════════════════════════════════════════ */}
      <section className="px-5 mt-4" data-testid="me-stay-safe">
        <Link to="/me/services?s=bags"
              className="block relative overflow-hidden rounded-3xl bg-gradient-to-br from-[#DC2626] via-[#B91C1C] to-[#7F1D1D] text-white p-5 shadow-[0_20px_50px_rgba(220,38,38,0.25)] active:scale-[0.99] transition-transform">
          <div className="absolute -top-12 -right-8 w-40 h-40 rounded-full bg-white/10 blur-2xl"/>
          <div className="absolute -bottom-16 -left-16 w-48 h-48 rounded-full bg-black/20 blur-2xl"/>
          <div className="relative flex items-center gap-4">
            <div className="flex-1 min-w-0">
              <div className="font-display font-black text-[20px] leading-tight">Stay safe. Stay prepared.</div>
              <div className="text-[12px] text-white/85 mt-1.5 leading-relaxed">
                Get premium biohazard bags, gloves &amp; safety supplies.
              </div>
              <div className="mt-4">
                <span className="inline-flex items-center gap-1.5 h-10 px-5 rounded-full bg-white text-[#DC2626] text-[13px] font-bold shadow-md">
                  Shop Now <ArrowRight size={13} weight="bold"/>
                </span>
              </div>
            </div>
            <div className="flex items-center gap-1 shrink-0">
              <div className="w-14 h-14 rounded-2xl bg-[#FEF3C7] flex items-center justify-center rotate-[-8deg]">
                <Package size={30} weight="duotone" className="text-[#B45309]"/>
              </div>
              <div className="w-14 h-14 rounded-2xl bg-[#DBEAFE] flex items-center justify-center rotate-[8deg]">
                <HandSoap size={30} weight="duotone" className="text-[#1D4ED8]"/>
              </div>
            </div>
          </div>
        </Link>
      </section>

      {/* ── Divider label ── */}
      <div className="px-5 mt-8 mb-3">
        <div className="text-[10px] uppercase tracking-[0.22em] text-gray-400 font-bold">Your account</div>
      </div>

      <div className="space-y-5 px-5">
      {/* Iter 72 — bag-delivery-pending alert kept dormant */}

      {/* Health Zone + upcoming below (existing) */}
      {/* Health Zone + upcoming below (existing) */}

      {/* 2. Your Health Zone + Collection Schedule */}
      {(me || upcoming) && (
        <div className="bg-white rounded-lg border border-[#E5E2D9] p-4" data-testid="me-zone-card">
          <div className="flex items-start gap-3">
            <div className="w-10 h-10 rounded-md bg-[#FEE2E2] flex items-center justify-center shrink-0">
              <MapPin size={18} color="#DC2626" weight="fill" />
            </div>
            <div className="flex-1 min-w-0">
              <div className="text-[11px] uppercase tracking-[0.18em] text-[#8A8780]">Your Health Zone</div>
              <div className="font-heading text-lg text-[#1A1A1A]" data-testid="me-zone-name">
                {me?.zone_name || <span className="text-[#C25D38] text-sm">⚠ Not mapped</span>}
              </div>
              {me?.ward_name && (
                <div className="text-xs text-[#5C5A55]">
                  {me.ward_name}{me.lsgd_name ? ` · ${me.lsgd_name}` : ""}
                </div>
              )}
              {upcoming && (upcoming.schedule_days || []).length > 0 && (
                <div className="mt-3">
                  <div className="text-[10px] uppercase tracking-[0.18em] text-[#8A8780] mb-1.5">Collection days</div>
                  <div className="flex flex-wrap gap-1">
                    {upcoming.schedule_days.map(d => (
                      <span key={d} className="inline-block text-[10px] px-2 py-0.5 bg-[#FEE2E2]/40 text-[#DC2626] rounded-full capitalize">
                        {d.slice(0, 3)}
                      </span>
                    ))}
                  </div>
                </div>
              )}
              {upcoming && (upcoming.dates || []).length > 0 && (
                <div className="mt-3">
                  <div className="text-[10px] uppercase tracking-[0.18em] text-[#8A8780] mb-1.5">Next pickups</div>
                  <div className="flex flex-wrap gap-1">
                    {upcoming.dates.slice(0, 3).map(d => (
                      <span key={d} className="inline-block text-[10px] font-mono px-2 py-0.5 border border-[#E5E2D9] rounded" data-testid={`me-next-${d}`}>
                        {d}
                      </span>
                    ))}
                  </div>
                </div>
              )}
              {upcoming?.warning && (
                <div className="mt-2 text-[11px] text-[#C25D38] inline-flex items-center gap-1">
                  <Warning size={11}/>{upcoming.warning}
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {/* 3. Next pickup */}
      <div className="bg-white rounded-lg border border-[#E5E2D9] p-4" data-testid="me-next-task">
        <div className="flex items-start gap-3">
          <div className="w-10 h-10 rounded-md bg-[#FEE2E2] flex items-center justify-center">
            <Calendar size={18} color="#DC2626" weight="fill" />
          </div>
          <div className="flex-1 min-w-0">
            <div className="text-[11px] uppercase tracking-[0.18em] text-[#8A8780]">Next pickup</div>
            {s.next_task ? (
              <>
                <div className="font-heading text-lg text-[#1A1A1A]">{s.next_task.date}</div>
                <div className="text-xs text-[#5C5A55] capitalize">Status: {s.next_task.status.replace("_", " ")}</div>
                <Link to={`/me/tracking/${s.next_task.id}`}
                      className="inline-flex items-center gap-1.5 mt-2 text-xs text-[#DC2626] font-medium">
                  Track pickup <ArrowRight size={10} weight="bold" />
                </Link>
              </>
            ) : (
              <>
                <div className="font-heading text-lg text-[#1A1A1A]">No scheduled task</div>
                <Link to="/me/requests?new=1"
                      className="inline-flex items-center gap-1.5 mt-2 text-xs text-[#DC2626] font-medium">
                  Request pickup <ArrowRight size={10} weight="bold" />
                </Link>
              </>
            )}
          </div>
        </div>
      </div>

      {/* 4. Book next pickup + My pickups */}
      <div className="grid grid-cols-2 gap-3">
        <Link to="/me/requests?new=1" className="bg-white border border-[#E5E2D9] rounded-lg p-4 hover:border-[#DC2626] transition-colors" data-testid="me-action-book">
          <Calendar size={20} color="#DC2626" weight="duotone" />
          <div className="font-heading text-sm mt-2">Book next pickup</div>
          <div className="text-[11px] text-[#8A8780]">Create a service request</div>
        </Link>
        <Link to="/me/tracking" className="bg-white border border-[#E5E2D9] rounded-lg p-4 hover:border-[#DC2626] transition-colors" data-testid="me-action-pickups">
          <Package size={20} color="#DC2626" weight="duotone" />
          <div className="font-heading text-sm mt-2">My pickups</div>
          <div className="text-[11px] text-[#8A8780]">History & live status</div>
        </Link>
      </div>

      {/* 5. Bag Balance — removed per user request (Feb 2026) */}

      {/* 6. Dues */}
      {s.dues.count > 0 && (
        <Link to="/me/dues" className="block">
          <div className="bg-white border border-[#F4C7B9] rounded-lg p-4 flex items-center gap-3" data-testid="me-dues-alert">
            <div className="w-10 h-10 rounded-md bg-[#C25D38]/10 flex items-center justify-center">
              <Warning size={18} color="#C25D38" weight="fill" />
            </div>
            <div className="flex-1">
              <div className="text-[11px] uppercase tracking-[0.18em] text-[#C25D38]">Outstanding dues</div>
              <div className="font-heading text-lg text-[#1A1A1A]">₹{s.dues.amount.toFixed(2)}</div>
              <div className="text-xs text-[#5C5A55]">{s.dues.count} unpaid invoice{s.dues.count > 1 ? "s" : ""}</div>
            </div>
            <ArrowRight size={16} weight="bold" className="text-[#5C5A55]" />
          </div>
        </Link>
      )}

      {/* 7. Completed · 8. Open tickets  (Certificates removed per user request Feb 2026) */}
      <div className="grid grid-cols-2 gap-3" data-testid="me-stats">
        <StatCard icon={Package} label="Completed" value={s.completed_tasks} />
        <StatCard icon={CurrencyInr} label="Open tickets" value={s.open_tickets} />
      </div>

      {/* Grievance quick-launch — customer-scoped ticket flow */}
      <GrievanceLauncher />

      {/* 9b. Special Collection Days — surfaces only when this customer's
              zone has an upcoming ad-hoc drive scheduled by the admin. */}
      {specialDates.length > 0 && (
        <div className="rounded-xl border border-[#DC2626]/25 bg-[#EDF7EA] p-4"
             data-testid="me-special-dates">
          <div className="flex items-center gap-2 mb-3">
            <Calendar size={16} weight="fill" className="text-[#DC2626]" />
            <div className="text-[11px] uppercase tracking-[0.18em] text-[#7F1D1D] font-semibold">
              Special collection days for your area
            </div>
          </div>
          <div className="space-y-3">
            {specialDates.map(r => (
              <div key={r.id} className="bg-white rounded-md border border-[#DC2626]/15 p-3">
                <div className="font-semibold text-sm text-[#1A1A1A]">{r.title}</div>
                {r.notes && (
                  <div className="text-xs text-[#5C5A55] mt-0.5 whitespace-pre-wrap">{r.notes}</div>
                )}
                <div className="flex flex-wrap gap-1.5 mt-2">
                  {r.dates.slice(0, 6).map(d => (
                    <span key={d} className="text-[11px] font-mono bg-[#DC2626] text-white px-2 py-0.5 rounded">
                      {formatSpecialDate(d)}
                    </span>
                  ))}
                  {r.dates.length > 6 && (
                    <span className="text-[11px] text-[#5C5A55] self-center">+{r.dates.length - 6} more</span>
                  )}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* 10. Your Green Impact — removed per user request (Feb 2026) */}

      {reqOpen && <BagRequestModal onClose={() => setReqOpen(false)} onCreated={() => { setReqOpen(false); loadBags(); }}/>}
      </div>
    </div>
  );
}

const Tile = ({ label, value }) => (
  <div className="bg-[#F7F6F2] rounded px-2 py-1.5">
    <div className="text-[9px] uppercase tracking-[0.18em] text-[#8A8780]">{label}</div>
    <div className="font-mono font-semibold text-sm">{value ?? 0}</div>
  </div>
);

function formatSpecialDate(iso) {
  try {
    const d = new Date(iso + "T00:00:00");
    const day = d.getDate().toString().padStart(2, "0");
    const mon = d.toLocaleString("en-US", { month: "short" });
    const wd = d.toLocaleString("en-US", { weekday: "short" });
    return `${wd} · ${day} ${mon}`;
  } catch { return iso; }
}

const BAG_REQUEST_ACK_VERSION = "2026-07-11-v1";
const BMW_PALETTE = [
  { v: "yellow", label: "Yellow", swatch: "#F5C518" },
  { v: "blue",   label: "Blue",   swatch: "#1E5FA0" },
  { v: "red",    label: "Red",    swatch: "#C0392B" },
  { v: "white",  label: "White",  swatch: "#F4F4F4" },
];
const GEN_PALETTE = [
  { v: "black",  label: "Black",  swatch: "#1A1A1A" },
  { v: "grey",   label: "Grey",   swatch: "#7A7A7A" },
];
const QTY_OPTIONS = [10, 20, 50, 100];

export function BagRequestModal({ onClose, onCreated }) {
  const [f, setF] = useState({
    waste_category: "BMW", colour_code: "yellow",
    quantity: 10, notes: "",
    acknowledged: true,
    payment_mode: "cod",
  });
  const [busy, setBusy] = useState(false);
  const [showFull, setShowFull] = useState(false);
  const [pricing, setPricing] = useState(null);       // {unit_price,total}
  const [result, setResult] = useState(null);         // post-submit result
  const [checking, setChecking] = useState(false);
  const palette = f.waste_category === "BMW" ? BMW_PALETTE : GEN_PALETTE;
  useEffect(() => {
    if (!palette.some(c => c.v === f.colour_code)) {
      setF(s => ({ ...s, colour_code: palette[0].v }));
    }
  }, [f.waste_category, palette, f.colour_code]);
  // Live bill preview — hits the backend whenever inputs change.
  useEffect(() => {
    let cancelled = false;
    if (result) return; // frozen after submit
    (async () => {
      try {
        const r = await custApi.get("/me/bag-requests/pricing", {
          params: {
            waste_category: f.waste_category,
            colour_code: f.colour_code,
            quantity: f.quantity,
          },
        });
        if (!cancelled) setPricing(r.data);
      } catch { /* silent — form still works with unknown total */ }
    })();
    return () => { cancelled = true; };
  }, [f.waste_category, f.colour_code, f.quantity, result]);
  const submit = async (e) => {
    e.preventDefault();
    if (!f.acknowledged) {
      toast.error("Please accept the acknowledgement to continue.");
      return;
    }
    setBusy(true);
    try {
      const r = await custApi.post("/me/bag-requests", {
        ...f,
        acknowledgement_version: BAG_REQUEST_ACK_VERSION,
      });
      setResult(r.data);
      if (f.payment_mode === "online" && r.data.payment_link_url) {
        window.open(r.data.payment_link_url, "_blank", "noopener,noreferrer");
        toast.success("Opened payment page — complete payment to finish.");
      } else {
        toast.success(`Request ${r.data.request_no || "submitted"} — cash on delivery.`);
      }
    } catch (err) {
      toast.error(err?.response?.data?.detail || "Could not submit");
    }
    setBusy(false);
  };
  const refreshPayment = async () => {
    if (!result?.id) return;
    setChecking(true);
    try {
      const r = await custApi.post(`/me/bag-requests/${result.id}/refresh-payment`);
      if (r.data.payment_status === "paid") {
        toast.success("Payment confirmed ✓");
        setResult(s => ({ ...s, payment_status: "paid" }));
        // Let the parent refresh the request list, then close.
        setTimeout(() => { onCreated(); }, 900);
      } else {
        toast.info("Not paid yet — try again in a moment.");
      }
    } catch (err) {
      toast.error(err?.response?.data?.detail || "Could not refresh");
    }
    setChecking(false);
  };
  if (result && f.payment_mode === "online") {
    const paid = result.payment_status === "paid";
    return (
      <div className="fixed inset-0 bg-black/40 z-50 flex items-end md:items-center justify-center p-3 overflow-y-auto">
        <div className="bg-white rounded-t-md md:rounded-md w-full max-w-md my-auto" data-testid="me-bag-req-payment">
          <div className="p-4 border-b border-[#E5E2D9]">
            <div className="font-heading text-lg">
              {paid ? "Payment received" : "Complete your payment"}
            </div>
            <div className="text-[11px] text-[#5C5A55]">
              {paid ? "Your bag request is confirmed. Admin will approve and schedule delivery." : "Pay via UPI · Cards · Netbanking · Wallets on the Razorpay page."}
            </div>
          </div>
          <div className="p-4 space-y-3">
            {result.request_no && <div className="flex items-center justify-between bg-[#F7F6F2] rounded px-3 py-2" data-testid="me-bag-req-no-block">
              <div>
                <div className="text-[10px] uppercase tracking-[0.18em] text-[#8A8780]">Request no.</div>
                <div className="font-mono text-sm text-[#DC2626]"
                      data-testid="me-bag-req-no">{result.request_no}</div>
              </div>
              <div className="text-[10px] text-[#5C5A55] text-right">
                Track this ID<br/>for your bag delivery.
              </div>
            </div>}
            <div className="bg-[#F7F6F2] rounded p-3 text-sm">
              <div className="flex justify-between"><span className="text-[#5C5A55]">Total</span><span className="font-mono font-semibold">₹{result.total_amount?.toFixed(2)}</span></div>
              <div className="flex justify-between"><span className="text-[#5C5A55]">Status</span>
                <span className={`text-[10px] font-semibold uppercase tracking-wider ${paid ? "text-[#1B5E20]" : "text-[#7A5A11]"}`}>
                  {paid ? "PAID" : "UNPAID"}
                </span>
              </div>
            </div>
            {result.delivery_pin && <div className="bg-[#F9F0D6] border border-[#F5C518]/60 rounded p-3" data-testid="me-bag-req-pin-block">
              <div className="text-[10px] uppercase tracking-[0.2em] text-[#7A5A11] font-semibold">
                Delivery PIN
              </div>
              <div className="mt-1 flex items-baseline justify-between gap-3">
                <div className="font-mono text-2xl font-bold text-[#1A1A1A] tracking-[0.35em]"
                      data-testid="me-bag-req-pin">
                  {result.delivery_pin}
                </div>
                <div className="text-[10px] text-[#7A5A11] text-right leading-tight">
                  Share this PIN with the delivery<br/>staff to complete handover.
                </div>
              </div>
            </div>}
            {!paid && result.payment_link_url && (
              <a href={result.payment_link_url} target="_blank" rel="noopener noreferrer"
                 data-testid="me-bag-req-open-pay"
                 className="h-10 flex items-center justify-center bg-[#DC2626] hover:bg-[#B91C1C] text-white rounded text-sm font-medium">
                Open Razorpay payment page →
              </a>
            )}
          </div>
          <div className="p-4 border-t border-[#E5E2D9] flex justify-end gap-2">
            <button type="button" onClick={onCreated} className="h-10 px-4 border border-[#E5E2D9] rounded text-sm">Close</button>
            {!paid && (
              <button type="button" onClick={refreshPayment} disabled={checking}
                      data-testid="me-bag-req-refresh-pay"
                      className="h-10 px-5 bg-[#DC2626] hover:bg-[#B91C1C] disabled:opacity-50 text-white rounded text-sm font-medium">
                {checking ? "Checking…" : "I've paid — refresh"}
              </button>
            )}
          </div>
        </div>
      </div>
    );
  }

  // COD submitted — dedicated confirmation screen (previously the form
  // just closed with a toast).
  if (result && f.payment_mode === "cod") {
    return (
      <div className="fixed inset-0 bg-black/40 z-50 flex items-end md:items-center justify-center p-3 overflow-y-auto">
        <div className="bg-white rounded-t-md md:rounded-md w-full max-w-md my-auto" data-testid="me-bag-req-cod">
          <div className="p-4 border-b border-[#E5E2D9]">
            <div className="font-heading text-lg">Request submitted ✓</div>
            <div className="text-[11px] text-[#5C5A55]">
              Cash on delivery — pay the field staff when your bags arrive.
            </div>
          </div>
          <div className="p-4 space-y-3">
            {result.request_no && <div className="flex items-center justify-between bg-[#F7F6F2] rounded px-3 py-2" data-testid="me-bag-req-no-block">
              <div>
                <div className="text-[10px] uppercase tracking-[0.18em] text-[#8A8780]">Request no.</div>
                <div className="font-mono text-sm text-[#DC2626]"
                      data-testid="me-bag-req-no">{result.request_no}</div>
              </div>
              <div className="text-[10px] text-[#5C5A55] text-right">
                Track this ID<br/>for your bag delivery.
              </div>
            </div>}
            <div className="bg-[#F7F6F2] rounded p-3 text-sm">
              <div className="flex justify-between">
                <span className="text-[#5C5A55]">Amount due on delivery</span>
                <span className="font-mono font-semibold">₹{result.total_amount?.toFixed(2)}</span>
              </div>
            </div>
            {result.delivery_pin && <div className="bg-[#F9F0D6] border border-[#F5C518]/60 rounded p-3" data-testid="me-bag-req-pin-block">
              <div className="text-[10px] uppercase tracking-[0.2em] text-[#7A5A11] font-semibold">
                Delivery PIN
              </div>
              <div className="mt-1 flex items-baseline justify-between gap-3">
                <div className="font-mono text-2xl font-bold text-[#1A1A1A] tracking-[0.35em]"
                      data-testid="me-bag-req-pin">
                  {result.delivery_pin}
                </div>
                <div className="text-[10px] text-[#7A5A11] text-right leading-tight">
                  Share this PIN with the delivery<br/>staff to complete handover.
                </div>
              </div>
            </div>}
          </div>
          <div className="p-4 border-t border-[#E5E2D9] flex justify-end">
            <button type="button" onClick={onCreated}
                    data-testid="me-bag-req-cod-done"
                    className="h-10 px-5 bg-[#DC2626] hover:bg-[#B91C1C] text-white rounded text-sm font-medium">
              Done
            </button>
          </div>
        </div>
      </div>
    );
  }
  return (
    <div className="fixed inset-0 bg-black/40 z-50 flex items-end md:items-center justify-center p-3 overflow-y-auto">
      <form onSubmit={submit} className="bg-white rounded-t-md md:rounded-md w-full max-w-md my-auto" data-testid="me-bag-req-modal">
        <div className="p-4 border-b border-[#E5E2D9]">
          <div className="font-heading text-lg">Request New Bags</div>
          <div className="text-[11px] text-[#5C5A55]">Admin will approve and assign QR-coded bags.</div>
        </div>
        <div className="p-4 space-y-4">
          <div>
            <label className="text-[10px] uppercase tracking-[0.18em] text-[#5C5A55]">Waste Category</label>
            <div className="grid grid-cols-2 gap-2 mt-1">
              {[{v:"BMW",l:"Biomedical (BMW)"},{v:"GENERAL",l:"General"}].map(o => (
                <button key={o.v} type="button" onClick={() => setF(s => ({...s, waste_category: o.v}))}
                        data-testid={`me-bag-req-cat-${o.v.toLowerCase()}`}
                        className={`h-10 px-3 border rounded text-sm transition-colors ${
                          f.waste_category === o.v
                            ? "bg-[#DC2626] text-white border-[#DC2626]"
                            : "bg-white text-[#1A1A1A] border-[#E5E2D9] hover:bg-[#F7F6F2]"}`}>
                  {o.l}
                </button>
              ))}
            </div>
          </div>
          <div>
            <label className="text-[10px] uppercase tracking-[0.18em] text-[#5C5A55]">Bag Colour · CPCB coding</label>
            <div className="flex flex-wrap gap-2 mt-1">
              {palette.map(c => (
                <button key={c.v} type="button" onClick={() => setF(s => ({...s, colour_code: c.v}))}
                        data-testid={`me-bag-req-colour-${c.v}`}
                        className={`h-10 px-3 pr-3.5 inline-flex items-center gap-2 border rounded text-sm transition-colors ${
                          f.colour_code === c.v
                            ? "border-[#DC2626] ring-2 ring-[#DC2626]/30"
                            : "border-[#E5E2D9] hover:bg-[#F7F6F2]"}`}>
                  <span className="w-4 h-4 rounded-full border border-[#00000020]" style={{ background: c.swatch }}/>
                  {c.label}
                </button>
              ))}
            </div>
          </div>
          <div>
            <label className="text-[10px] uppercase tracking-[0.18em] text-[#5C5A55]">Quantity</label>
            <div className="grid grid-cols-4 gap-2 mt-1">
              {QTY_OPTIONS.map(q => (
                <button key={q} type="button" onClick={() => setF(s => ({...s, quantity: q}))}
                        data-testid={`me-bag-req-qty-${q}`}
                        className={`h-10 border rounded text-sm font-mono transition-colors ${
                          f.quantity === q
                            ? "bg-[#DC2626] text-white border-[#DC2626]"
                            : "bg-white text-[#1A1A1A] border-[#E5E2D9] hover:bg-[#F7F6F2]"}`}>
                  {q}
                </button>
              ))}
            </div>
          </div>
          <div>
            <label className="text-[10px] uppercase tracking-[0.18em] text-[#5C5A55]">Notes (optional)</label>
            <textarea rows={2} value={f.notes} onChange={e => setF(s => ({...s, notes: e.target.value}))}
                      data-testid="me-bag-req-notes"
                      className="w-full px-3 py-2 border border-[#E5E2D9] rounded mt-1 text-sm"/>
          </div>
          {/* Live bill preview */}
          <div className="border border-[#DC2626]/30 rounded p-3 bg-[#EFF3EE]" data-testid="me-bag-req-bill">
            <div className="text-[10px] uppercase tracking-[0.18em] text-[#5C5A55]">Bill preview</div>
            <div className="flex justify-between mt-1 text-sm">
              <span className="text-[#3A3A3A]">
                {pricing ? `${pricing.quantity} bags × ₹${pricing.unit_price.toFixed(2)}` : "Calculating…"}
              </span>
              <span className="font-mono font-semibold text-[#DC2626]">
                ₹{pricing ? pricing.total.toFixed(2) : "—"}
              </span>
            </div>
          </div>
          {/* Payment mode */}
          <div>
            <label className="text-[10px] uppercase tracking-[0.18em] text-[#5C5A55]">Payment</label>
            <div className="grid grid-cols-2 gap-2 mt-1">
              {[
                {v:"online", l:"Pay online", h:"UPI · Cards · Wallets"},
                {v:"cod",    l:"Cash on delivery", h:"Pay to staff on handover"},
              ].map(o => (
                <button key={o.v} type="button" onClick={() => setF(s => ({...s, payment_mode: o.v}))}
                        data-testid={`me-bag-req-pay-${o.v}`}
                        className={`text-left p-2 border rounded transition-colors ${
                          f.payment_mode === o.v
                            ? "border-[#DC2626] ring-2 ring-[#DC2626]/30"
                            : "border-[#E5E2D9] hover:bg-[#F7F6F2]"}`}>
                  <div className="text-sm font-medium">{o.l}</div>
                  <div className="text-[10px] text-[#5C5A55]">{o.h}</div>
                </button>
              ))}
            </div>
          </div>
          <div className="bg-[#F7F6F2] border border-[#E5E2D9] rounded p-3">
            <label className="flex items-start gap-2 cursor-pointer">
              <input type="checkbox"
                     checked={f.acknowledged}
                     onChange={e => setF(s => ({...s, acknowledged: e.target.checked}))}
                     data-testid="me-bag-req-ack"
                     className="mt-1 accent-[#DC2626]"/>
              <span className="text-[12px] leading-snug text-[#1A1A1A]">
                I accept the <span className="font-semibold">QR-Coded Bag Request &amp; Delivery Acknowledgement</span>.
                <button type="button" onClick={() => setShowFull(v => !v)}
                        data-testid="me-bag-req-readmore"
                        className="ml-1 underline text-[#DC2626]">
                  {showFull ? "Hide" : "Read more"}
                </button>
              </span>
            </label>
            {showFull && (
              <div className="mt-3 max-h-56 overflow-y-auto text-[11px] leading-relaxed text-[#3A3A3A] space-y-2 pr-1"
                   data-testid="me-bag-req-declaration">
                <p className="font-semibold text-[12px] text-[#1A1A1A]">QR-Coded Bag Issue Declaration</p>
                <p>I acknowledge receipt of the QR-coded waste collection bags issued by Rescigo Health. I understand and agree that:</p>
                <ul className="list-disc pl-4 space-y-0.5">
                  <li>Each QR-coded bag carries a unique identity assigned to my customer account.</li>
                  <li>The QR-coded bags remain assigned exclusively to my registered account until officially collected by Rescigo Health.</li>
                  <li>I shall store all issued bags securely.</li>
                  <li>I shall not exchange, transfer, lend, sell, or hand over the QR-coded bags to any unauthorized person, organization, or waste collector.</li>
                  <li>I shall not tamper with, alter, remove, or damage the QR labels.</li>
                </ul>
                <p className="font-semibold text-[12px] text-[#1A1A1A] pt-1">Customer Responsibility Before Collection</p>
                <p>Until the QR-coded bag is scanned and officially accepted by an authorized Rescigo Health collection staff, the custody and security of the bag and its contents remain entirely my responsibility.</p>
                <p className="font-semibold text-[12px] text-[#1A1A1A] pt-1">Unauthorized Transfer</p>
                <p>I understand that handing over Rescigo-issued QR-coded bags to unauthorized individuals, agencies, or waste handlers may:</p>
                <ul className="list-disc pl-4 space-y-0.5">
                  <li>break the digital Chain of Custody,</li>
                  <li>compromise waste traceability,</li>
                  <li>affect regulatory compliance,</li>
                  <li>result in suspension of my registration.</li>
                </ul>
                <p className="font-semibold text-[12px] text-[#1A1A1A] pt-1">Company&rsquo;s Responsibility</p>
                <p>Rescigo Health assumes responsibility for the waste only after:</p>
                <ul className="list-disc pl-4 space-y-0.5">
                  <li>successful QR verification,</li>
                  <li>official collection by authorized staff,</li>
                  <li>digital acceptance into the Rescigo system.</li>
                </ul>
                <p>Any loss, misuse, theft, damage, substitution, or unauthorized transfer before official collection remains the responsibility of the customer.</p>
                <p className="font-semibold text-[12px] text-[#1A1A1A] pt-1">3. Chain of Custody Declaration</p>
                <p>I understand that the integrity of the QR-based Chain of Custody depends upon maintaining the assigned QR-coded bags without alteration. I agree that:</p>
                <ul className="list-disc pl-4 space-y-0.5">
                  <li>only the original assigned QR bags shall be used,</li>
                  <li>no duplicate QR labels shall be created,</li>
                  <li>no QR labels shall be removed or replaced,</li>
                  <li>every collection shall be completed only through the official Rescigo platform.</li>
                </ul>
                <p>Failure to comply may result in suspension or cancellation of services.</p>
                <p className="font-semibold text-[12px] text-[#1A1A1A] pt-1">4. Digital Consent</p>
                <p>I consent to Rescigo Health:</p>
                <ul className="list-disc pl-4 space-y-0.5">
                  <li>storing my registration information,</li>
                  <li>maintaining digital waste collection records,</li>
                  <li>generating electronic certificates,</li>
                  <li>generating electronic invoices,</li>
                  <li>using QR-based tracking,</li>
                  <li>capturing GPS coordinates during collection,</li>
                  <li>recording collection timestamps,</li>
                  <li>maintaining disposal records for regulatory compliance.</li>
                </ul>
              </div>
            )}
          </div>
        </div>
        <div className="p-4 border-t border-[#E5E2D9] flex justify-end gap-2">
          <button type="button" onClick={onClose} className="h-10 px-4 border border-[#E5E2D9] rounded text-sm">Cancel</button>
          <button type="submit" disabled={busy || !f.acknowledged} data-testid="me-bag-req-submit"
                  className="h-10 px-5 bg-[#DC2626] hover:bg-[#B91C1C] disabled:opacity-50 text-white rounded text-sm font-medium">
            {busy ? "Submitting…" : (f.payment_mode === "online"
              ? `Pay ₹${pricing ? pricing.total.toFixed(2) : "—"} & submit`
              : "Submit — pay on delivery")}
          </button>
        </div>
      </form>
    </div>
  );
}

const StatCard = ({ icon: Icon, label, value }) => (
  <div className="bg-white border border-[#E5E2D9] rounded-lg p-3">
    <Icon size={16} color="#5C5A55" weight="duotone" />
    <div className="font-heading text-2xl mt-1.5">{value}</div>
    <div className="text-[10px] uppercase tracking-[0.16em] text-[#8A8780] leading-tight">{label}</div>
  </div>
);

export function GrievanceLauncher({ triggerText, initialOpen = false, hideButton = false, onSubmitted }) {
  const [open, setOpen] = useState(initialOpen);
  const [mood, setMood] = useState("normal");
  const [tags, setTags] = useState([]);
  const [issue, setIssue] = useState("");
  const [busy, setBusy] = useState(false);
  // Iter 115 — voice grievance state
  const [voiceBlob, setVoiceBlob] = useState(null);
  const [voiceId, setVoiceId] = useState(null);
  const [voiceUploading, setVoiceUploading] = useState(false);

  const toggleTag = (t) =>
    setTags(cur => cur.includes(t) ? cur.filter(x => x !== t) : [...cur, t]);

  const reset = () => {
    setMood("normal"); setTags([]); setIssue("");
    setVoiceBlob(null); setVoiceId(null); setVoiceUploading(false);
  };
  const submit = async () => {
    if (!issue.trim() || issue.trim().length < 3) {
      toast.error("Please describe your grievance"); return;
    }
    setBusy(true);
    try {
      // If a voice blob is captured but not yet uploaded, upload now.
      let vid = voiceId;
      if (voiceBlob && !vid) {
        setVoiceUploading(true);
        const fd = new FormData();
        fd.append("file", voiceBlob, "grievance-voice.webm");
        // Let axios set the multipart boundary automatically —
        // manually setting Content-Type strips the boundary and
        // FastAPI rejects the upload.
        const up = await custApi.post("/me/grievance/voice", fd);
        vid = up.data.voice_id;
        setVoiceId(vid);
        setVoiceUploading(false);
      }
      const r = await custApi.post("/me/grievance", {
        issue: issue.trim(), mood, tags,
        voice_id: vid || null,
      });
      toast.success(`Grievance submitted · ${r.data.ticket_no || "Thanks"}`);
      reset(); setOpen(false);
      if (typeof onSubmitted === "function") onSubmitted();
    } catch (e) {
      toast.error(e?.response?.data?.detail || "Failed to submit");
      setVoiceUploading(false);
    }
    setBusy(false);
  };

  return (
    <>
      {!hideButton && (
        <button data-testid="me-grievance-btn" onClick={() => setOpen(true)}
                className="w-full rounded-xl border-2 border-dashed border-[#C25D38]/40 bg-[#FFF6F2] hover:bg-[#FEE7DC] p-4 text-left transition-colors">
          <div className="flex items-center gap-3">
            <div className="w-11 h-11 rounded-full bg-[#C25D38]/15 text-[#C25D38] flex items-center justify-center text-xl">
              <Warning size={22} weight="fill" />
            </div>
            <div className="flex-1 min-w-0">
              <div className="text-sm font-semibold text-[#1A1A1A]">{triggerText || "Submit a grievance"}</div>
              <div className="text-[11px] text-[#5C5A55]">Tell us what went wrong — we&apos;ll open a ticket right away.</div>
            </div>
            <ArrowRight size={16} className="text-[#C25D38]" />
          </div>
        </button>
      )}

      {open && (
        <div className="fixed inset-0 z-50 bg-black/40 flex items-end sm:items-center justify-center p-2 sm:p-4"
             onClick={() => setOpen(false)}>
          <div onClick={e => e.stopPropagation()}
               className="bg-white w-full sm:max-w-lg rounded-t-2xl sm:rounded-2xl shadow-xl max-h-[90vh] overflow-y-auto"
               data-testid="me-grievance-drawer">
            <div className="px-5 py-4 border-b border-[#E5E2D9] flex items-center justify-between">
              <div>
                <div className="text-[11px] uppercase tracking-[0.2em] text-[#8A8780]">Rescigo Support</div>
                <div className="font-heading text-lg text-[#1A1A1A]">Submit a grievance</div>
              </div>
              <button onClick={() => setOpen(false)}
                      data-testid="me-grievance-close"
                      className="text-[#8A8780] hover:text-[#1A1A1A]"><X size={22} /></button>
            </div>

            <div className="p-5 space-y-5">
              {/* Mood — labelled 'How you feel?' only in the customer app */}
              <div>
                <div className="text-[11px] uppercase tracking-[0.18em] text-[#5C5A55] mb-2">
                  How you feel?
                </div>
                <div className="grid grid-cols-4 gap-2">
                  {MOODS.map(m => (
                    <button key={m.key}
                            data-testid={`gm-mood-${m.key}`}
                            onClick={() => setMood(m.key)}
                            className={`p-2.5 rounded-md border text-center transition-colors ${mood === m.key ? "bg-[#DC2626] text-white border-[#DC2626]" : "border-[#E5E2D9] hover:bg-[#F7F6F2]"}`}>
                      <div className="text-2xl leading-none">{m.emoji}</div>
                      <div className="text-[10px] mt-1">{m.label}</div>
                    </button>
                  ))}
                </div>
              </div>

              <div>
                <div className="text-[11px] uppercase tracking-[0.18em] text-[#5C5A55] mb-2">
                  What&apos;s the issue about? (tap any that apply)
                </div>
                <div className="flex flex-wrap gap-1.5" data-testid="gm-tags">
                  {ISSUE_TAGS_LOCAL.map(t => (
                    <button key={t} onClick={() => toggleTag(t)}
                            data-testid={`gm-tag-${t.replace(/\s+/g,"-").toLowerCase()}`}
                            className={`text-xs px-2.5 h-8 rounded-full border transition-colors ${tags.includes(t) ? "bg-[#3B2C7F] text-white border-[#3B2C7F]" : "bg-white border-[#E5E2D9] text-[#5C5A55] hover:bg-[#F7F6F2]"}`}>
                      {t}
                    </button>
                  ))}
                </div>
              </div>

              <div>
                <label className="text-[11px] uppercase tracking-[0.18em] text-[#5C5A55] block mb-1.5">
                  Describe the issue *
                </label>
                <textarea data-testid="gm-issue"
                          value={issue} onChange={e => setIssue(e.target.value)}
                          rows={5} maxLength={2000}
                          placeholder="Please share what happened — date, location, what you'd like resolved…"
                          className="w-full px-3 py-2 border border-[#E5E2D9] rounded-md bg-white text-sm" />
                <div className="text-[10px] text-[#8A8780] mt-1 text-right">{issue.length}/2000</div>
              </div>

              {/* Iter 115 — Voice grievance */}
              <div>
                <label className="text-[11px] uppercase tracking-[0.18em] text-[#5C5A55] block mb-1.5">
                  Add a voice note <span className="text-[9px] normal-case text-[#8A8780]">optional · auto-deletes in 7 days</span>
                </label>
                <VoiceRecorder
                  blob={voiceBlob}
                  onCapture={setVoiceBlob}
                  onClear={() => { setVoiceBlob(null); setVoiceId(null); }}
                  uploading={voiceUploading}
                />
              </div>
            </div>

            <div className="px-5 py-4 border-t border-[#E5E2D9] flex gap-2 justify-end">
              <button onClick={() => setOpen(false)}
                      className="h-10 px-4 border border-[#E5E2D9] rounded-md text-sm hover:bg-[#F7F6F2]">
                Cancel
              </button>
              <button data-testid="gm-submit" disabled={busy} onClick={submit}
                      className="h-10 px-5 bg-[#C25D38] hover:bg-[#A54C2C] text-white rounded-md text-sm font-medium disabled:opacity-50">
                {busy ? "Submitting…" : "Submit grievance"}
              </button>
            </div>
          </div>
        </div>
      )}
    </>
  );
}



// -------- Voice Recorder (Iter 115) --------
// Wraps browser MediaRecorder API. Enforces a 90-second cap so customers
// don't accidentally record a saga; the timer flashes when close to
// the ceiling. Emits a captured Blob upward for the parent to upload.
const MAX_VOICE_SECS = 90;
function VoiceRecorder({ blob, onCapture, onClear, uploading }) {
  const [recording, setRecording] = useState(false);
  const [seconds, setSeconds] = useState(0);
  const [error, setError] = useState(null);
  const recRef = useRef(null);
  const chunksRef = useRef([]);
  const timerRef = useRef(null);
  const streamRef = useRef(null);

  useEffect(() => () => {
    // Cleanup on unmount — close the mic stream if the user closed the
    // drawer mid-recording.
    if (recRef.current && recRef.current.state !== "inactive") {
      try { recRef.current.stop(); } catch { /* noop */ }
    }
    if (streamRef.current) {
      streamRef.current.getTracks().forEach(t => t.stop());
    }
    if (timerRef.current) clearInterval(timerRef.current);
  }, []);

  const start = async () => {
    setError(null);
    if (typeof navigator === "undefined" || !navigator.mediaDevices?.getUserMedia) {
      setError("Voice recording is not supported on this browser."); return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      streamRef.current = stream;
      const mime = MediaRecorder.isTypeSupported("audio/webm;codecs=opus")
        ? "audio/webm;codecs=opus"
        : (MediaRecorder.isTypeSupported("audio/webm") ? "audio/webm" : "");
      const rec = mime ? new MediaRecorder(stream, { mimeType: mime })
                        : new MediaRecorder(stream);
      chunksRef.current = [];
      rec.ondataavailable = (e) => { if (e.data.size > 0) chunksRef.current.push(e.data); };
      rec.onstop = () => {
        const b = new Blob(chunksRef.current, { type: rec.mimeType || "audio/webm" });
        onCapture(b);
        stream.getTracks().forEach(t => t.stop());
        streamRef.current = null;
      };
      rec.start();
      recRef.current = rec;
      setRecording(true);
      setSeconds(0);
      timerRef.current = setInterval(() => {
        setSeconds(s => {
          const next = s + 1;
          if (next >= MAX_VOICE_SECS) stop();
          return next;
        });
      }, 1000);
    } catch (e) {
      setError("Microphone permission was denied. Enable it in your browser settings.");
    }
  };

  const stop = () => {
    if (recRef.current && recRef.current.state !== "inactive") {
      try { recRef.current.stop(); } catch { /* noop */ }
    }
    if (timerRef.current) { clearInterval(timerRef.current); timerRef.current = null; }
    setRecording(false);
  };

  const clearRec = () => { onClear(); setSeconds(0); setError(null); };

  const blobUrl = blob && !recording ? URL.createObjectURL(blob) : null;
  useEffect(() => () => { if (blobUrl) URL.revokeObjectURL(blobUrl); }, [blobUrl]);

  return (
    <div className="border border-[#E5E2D9] rounded-lg p-3 bg-[#FAFAF7]"
         data-testid="gm-voice-recorder">
      {!blob && !recording && (
        <button type="button" onClick={start}
                data-testid="gm-voice-start"
                className="w-full h-11 rounded-md bg-white border-2 border-dashed border-[#C25D38]/50 text-[#C25D38] hover:bg-[#FFF6F2] inline-flex items-center justify-center gap-2 text-sm font-medium">
          <Microphone size={16} weight="fill"/>Record voice note
        </button>
      )}
      {recording && (
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2 text-[#C25D38]">
            <span className="relative flex h-3 w-3">
              <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-[#C25D38] opacity-75"/>
              <span className="relative inline-flex rounded-full h-3 w-3 bg-[#C25D38]"/>
            </span>
            <span className="text-sm font-mono">
              {String(Math.floor(seconds/60)).padStart(2,"0")}:{String(seconds%60).padStart(2,"0")}
              <span className="text-[10px] text-[#8A8780] ml-1">/ {String(Math.floor(MAX_VOICE_SECS/60))}:{String(MAX_VOICE_SECS%60).padStart(2,"0")}</span>
            </span>
          </div>
          <button type="button" onClick={stop}
                  data-testid="gm-voice-stop"
                  className="h-9 px-3 rounded-md bg-[#C25D38] hover:bg-[#A54C2C] text-white text-sm font-medium inline-flex items-center gap-1.5">
            <Stop size={13} weight="fill"/>Stop
          </button>
        </div>
      )}
      {blob && !recording && (
        <div className="flex items-center gap-2">
          <audio controls src={blobUrl} data-testid="gm-voice-playback"
                  className="flex-1 min-w-0 h-10"/>
          <button type="button" onClick={clearRec} disabled={uploading}
                  data-testid="gm-voice-clear"
                  title="Discard and re-record"
                  className="h-9 w-9 rounded-md border border-[#E5E2D9] hover:bg-[#F7F6F2] text-[#7A2E18] flex items-center justify-center disabled:opacity-50">
            <Trash size={14} weight="bold"/>
          </button>
        </div>
      )}
      {error && (
        <div className="mt-2 text-[11px] text-[#7A2E18]" data-testid="gm-voice-error">
          {error}
        </div>
      )}
      {uploading && (
        <div className="mt-2 text-[11px] text-[#5C5A55]">Uploading voice note…</div>
      )}
    </div>
  );
}

// ══════════════════════════════════════════════════════════════════
// Iter 155 Phase 1 — Health-first daily strip
// Shows today's meds count, next vaccine, one-touch SOS
// ══════════════════════════════════════════════════════════════════
function TodaysCareStrip() {
  const [d, setD] = useState(null);
  const load = () => custApi.get("/me/home-dashboard").then(r => setD(r.data)).catch(() => {});
  useEffect(() => { load(); }, []);
  if (!d) return null;

  const pills = d.active_pills || [];
  const bookings = d.active_bookings || [];
  if (pills.length === 0 && bookings.length === 0) return null;

  const typeMeta = {
    doctor:    { Icon: Stethoscope,  color: "text-[#1D4ED8]", bg: "bg-[#DBEAFE]", label: "Doctor" },
    lab:       { Icon: TestTube,     color: "text-[#7C3AED]", bg: "bg-[#EDE9FE]", label: "Lab test" },
    ambulance: { Icon: Ambulance,    color: "text-[#DC2626]", bg: "bg-[#FEE2E2]", label: "Ambulance" },
  };

  const fmtTime = (iso) => {
    if (!iso) return "Any time";
    try {
      const dt = new Date(iso);
      return dt.toLocaleString("en-IN", {
        weekday: "short", day: "numeric", month: "short",
        hour: "numeric", minute: "2-digit",
      });
    } catch { return iso; }
  };

  const toggleDose = async (p) => {
    try {
      if (p.taken) {
        await custApi.delete(`/me/pill-reminders/${p.reminder_id}/log`,
                              { params: { time_slot: p.time } });
        toast.message(`Un-marked ${p.medicine_name} · ${p.time}`);
      } else {
        await custApi.post(`/me/pill-reminders/${p.reminder_id}/log`,
                            { time_slot: p.time });
        toast.success(`${p.medicine_name} · ${p.time} logged`);
      }
      load();
    } catch (e) { toast.error(e?.response?.data?.detail || "Could not update"); }
  };

  const activeAmbulance = bookings.filter(b => b.type === "ambulance"
    && ["confirmed", "dispatched", "arriving", "in_progress", "pending"].includes(b.status));

  return (
    <section className="px-5 mt-4 space-y-3" data-testid="me-today-care">
      {pills.length > 0 && (
        <div className="rounded-2xl border border-[#FCA5A5]/60 bg-gradient-to-br from-[#FEF2F2] to-white shadow-[0_8px_20px_rgba(220,38,38,0.06)] overflow-hidden">
          <Link to="/me/health/pills"
                data-testid="today-pills-header"
                className="flex items-center gap-2 px-4 py-2.5 border-b border-red-100/70">
            <div className="w-8 h-8 rounded-lg bg-[#DC2626] text-white flex items-center justify-center shrink-0">
              <Pill size={16} weight="fill"/>
            </div>
            <div className="flex-1 min-w-0">
              <div className="text-[10px] uppercase tracking-[0.2em] text-[#7F1D1D] font-bold">
                Today · Medications
              </div>
              <div className="text-[12px] font-semibold text-[#111827]">
                {pills.filter(p => p.taken).length}/{pills.length} doses taken
              </div>
            </div>
            <ArrowRight size={14} className="text-[#DC2626]"/>
          </Link>
          <ul className="divide-y divide-red-50">
            {pills.slice(0, 4).map(p => (
              <li key={p.id}
                  data-testid={`today-pill-${p.reminder_id}-${p.time}`}
                  className={`flex items-center gap-3 px-4 py-2.5 ${p.taken ? "bg-emerald-50/60" : ""}`}>
                <div className="w-[54px] shrink-0 text-center">
                  <div className="text-[9px] uppercase tracking-widest text-[#8A8780] font-bold">Dose</div>
                  <div className={`font-mono text-[13px] font-bold leading-tight ${p.taken ? "text-emerald-700 line-through" : "text-[#DC2626]"}`}
                        data-testid={`today-pill-time-${p.reminder_id}-${p.time}`}>
                    {p.time || "—"}
                  </div>
                </div>
                <div className="flex-1 min-w-0">
                  <div className={`text-sm font-semibold truncate ${p.taken ? "text-[#374151]" : "text-[#111827]"}`}>
                    {p.medicine_name}
                  </div>
                  <div className="text-[11px] text-[#5C5A55] truncate">
                    {[p.dosage, p.loved_one_name].filter(Boolean).join(" · ") || "You"}
                    {p.taken && p.taken_at && (
                      <span className="ml-2 text-emerald-700 font-semibold">
                        · Taken at {new Date(p.taken_at).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" })}
                      </span>
                    )}
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => toggleDose(p)}
                  data-testid={`today-pill-check-${p.reminder_id}-${p.time}`}
                  aria-label={p.taken ? "Un-mark dose" : "Mark dose as taken"}
                  className={`w-9 h-9 rounded-full flex items-center justify-center border-2 transition ${
                    p.taken
                      ? "bg-emerald-600 border-emerald-600 text-white shadow-sm"
                      : "border-[#DC2626] text-[#DC2626] hover:bg-[#FEE2E2]"
                  }`}>
                  {p.taken ? <CheckCircle size={18} weight="fill"/> : <Clock size={16} weight="bold"/>}
                </button>
              </li>
            ))}
          </ul>
          {pills.length > 4 && (
            <Link to="/me/health/pills"
                  className="block text-center text-[11px] font-bold text-[#DC2626] py-2 border-t border-red-50 hover:bg-[#FEF2F2]">
              +{pills.length - 4} more doses today →
            </Link>
          )}
        </div>
      )}

      {bookings.length > 0 && (
        <div className="rounded-2xl border border-[#DBEAFE] bg-gradient-to-br from-[#EFF6FF] to-white shadow-[0_8px_20px_rgba(29,78,216,0.06)] overflow-hidden">
          <Link to="/me/health/bookings"
                data-testid="today-bookings-header"
                className="flex items-center gap-2 px-4 py-2.5 border-b border-blue-100/70">
            <div className="w-8 h-8 rounded-lg bg-[#1D4ED8] text-white flex items-center justify-center shrink-0">
              <Calendar size={16} weight="fill"/>
            </div>
            <div className="flex-1 min-w-0">
              <div className="text-[10px] uppercase tracking-[0.2em] text-[#1E3A8A] font-bold">
                Active health service requests
              </div>
              <div className="text-[12px] font-semibold text-[#111827]">
                {bookings.length} appointment{bookings.length !== 1 ? "s" : ""} in progress
              </div>
            </div>
            <ArrowRight size={14} className="text-[#1D4ED8]"/>
          </Link>
          <ul className="divide-y divide-blue-50">
            {bookings.slice(0, 3).map(b => {
              const meta = typeMeta[b.type] || typeMeta.doctor;
              const Icon = meta.Icon;
              return (
                <Link
                  key={b.id}
                  to={`/me/health/bookings/${b.id}`}
                  data-testid={`today-booking-${b.id}`}
                  className="flex items-center gap-3 px-4 py-2.5 hover:bg-[#EFF6FF]"
                >
                  <div className={`w-10 h-10 rounded-xl ${meta.bg} ${meta.color} flex items-center justify-center shrink-0`}>
                    <Icon size={16} weight="duotone"/>
                  </div>
                  <div className="flex-1 min-w-0">
                    <div className="text-sm font-semibold text-[#111827] truncate">
                      {b.provider_name || meta.label}
                    </div>
                    <div className="text-[11px] text-[#5C5A55] truncate">
                      {meta.label} · {b.no}
                    </div>
                    <div className="text-[10px] text-[#1D4ED8] font-mono mt-0.5">
                      {fmtTime(b.scheduled_at)}
                    </div>
                  </div>
                  <span className={`text-[9px] uppercase tracking-widest font-bold px-2 py-1 rounded ${
                    b.status === "in_progress" || b.status === "arriving" ? "bg-emerald-100 text-emerald-700"
                    : b.status === "dispatched" ? "bg-amber-100 text-amber-700"
                    : "bg-slate-100 text-slate-600"
                  }`}>{(b.status || "").replace("_", " ")}</span>
                </Link>
              );
            })}
          </ul>

          {/* Live ambulance tracker(s) — only for in-flight ambulances */}
          {activeAmbulance.slice(0, 2).map(b => (
            <AmbulanceMiniTracker key={`trk-${b.id}`} bookingId={b.id}/>
          ))}
        </div>
      )}
    </section>
  );
}


function HealthDailyStrip() {
  const [d, setD] = useState(null);
  useEffect(() => {
    custApi.get("/me/home-dashboard").then(r => setD(r.data)).catch(() => {});
  }, []);
  if (!d) return null;

  const familyCount = (d.family || []).length;
  const medsCount = d.active_pill_count || 0;
  const nextVac = (d.upcoming_vaccines || [])[0];
  const primaryEmg = (d.emergency_contacts || []).find(c => c.is_primary) || (d.emergency_contacts || [])[0];

  return (
    <section className="px-5 mt-4" data-testid="me-health-strip">
      <div className="flex items-center justify-between mb-2">
        <div className="text-[10px] uppercase tracking-[0.22em] text-gray-400 font-bold">
          Today · Care
        </div>
        <Link to="/me/health" className="text-[11px] font-bold text-[#DC2626]">
          Open Health →
        </Link>
      </div>
      <div className="grid grid-cols-4 gap-2">
        {/* SOS — one-touch ambulance */}
        <a href={`tel:${primaryEmg?.phone || "108"}`}
           data-testid="hs-sos"
           className="rounded-2xl p-3 bg-gradient-to-br from-[#DC2626] to-[#7F1D1D] text-white shadow-[0_10px_25px_rgba(220,38,38,0.30)] active:scale-[0.97] transition-transform">
          <FirstAidKit size={18} weight="fill" className="mb-1"/>
          <div className="text-[11px] font-bold leading-tight">SOS</div>
          <div className="text-[9px] uppercase tracking-widest opacity-90 mt-0.5">{primaryEmg?.phone || "108"}</div>
        </a>
        {/* Family count */}
        <Link to="/me/profile#health-profile" data-testid="hs-family"
              className="rounded-2xl p-3 bg-[#EDE9FE] border border-[#DDD6FE] active:scale-[0.97] transition-transform">
          <UsersThree size={18} weight="duotone" className="text-[#7C3AED] mb-1"/>
          <div className="font-display font-black text-lg text-[#7C3AED] leading-none">{familyCount}</div>
          <div className="text-[9px] uppercase tracking-widest font-bold text-[#7C3AED] mt-0.5">Family</div>
        </Link>
        {/* Meds today */}
        <Link to="/me/health/pills" data-testid="hs-meds"
              className="rounded-2xl p-3 bg-[#FEE2E2] border border-red-100 active:scale-[0.97] transition-transform">
          <Pill size={18} weight="duotone" className="text-[#DC2626] mb-1"/>
          <div className="font-display font-black text-lg text-[#DC2626] leading-none">{medsCount}</div>
          <div className="text-[9px] uppercase tracking-widest font-bold text-[#DC2626] mt-0.5">Meds on</div>
        </Link>
        {/* Next vaccine */}
        <Link to="/me/health/vaccines" data-testid="hs-vac"
              className="rounded-2xl p-3 bg-[#DBEAFE] border border-blue-100 active:scale-[0.97] transition-transform">
          <Certificate size={18} weight="duotone" className="text-[#1D4ED8] mb-1"/>
          <div className="font-display font-black text-lg text-[#1D4ED8] leading-none">
            {nextVac ? "1+" : "0"}
          </div>
          <div className="text-[9px] uppercase tracking-widest font-bold text-[#1D4ED8] mt-0.5">Vaccines</div>
        </Link>
      </div>
      {nextVac && (
        <Link to="/me/health/vaccines" data-testid="hs-next-vac-banner"
              className="mt-2 block rounded-xl p-3 bg-white border border-blue-100 hover:border-[#1D4ED8]">
          <div className="flex items-center gap-2">
            <Certificate size={14} className="text-[#1D4ED8]" weight="fill"/>
            <div className="flex-1 min-w-0">
              <div className="text-[12px] font-semibold text-[#111827] truncate">
                Next vaccine: <span className="text-[#1D4ED8]">{nextVac.vaccine_name}</span>
              </div>
              <div className="text-[10px] text-gray-500">Due {nextVac.due_date}</div>
            </div>
            <ArrowRight size={12} className="text-gray-400"/>
          </div>
        </Link>
      )}
    </section>
  );
}

// ══════════════════════════════════════════════════════════════════
// Iter 155 Phase 1 — Family dashboard strip
// Per-loved-one card with next action, vitals summary, quick log
// ══════════════════════════════════════════════════════════════════
function FamilyDashboardStrip() {
  const [d, setD] = useState(null);
  useEffect(() => {
    custApi.get("/me/home-dashboard").then(r => setD(r.data)).catch(() => {});
  }, []);
  if (!d || !d.family || d.family.length === 0) {
    return (
      <section className="px-5 mt-4" data-testid="me-family-empty">
        <Link to="/me/profile#health-profile"
              className="block rounded-2xl p-4 bg-white border-2 border-dashed border-[#DC2626] text-center">
          <UsersThree size={22} className="mx-auto text-[#DC2626] mb-1" weight="duotone"/>
          <div className="text-sm font-semibold text-[#111827]">Add your family</div>
          <div className="text-[11px] text-gray-500 mt-0.5">
            Track health for parents, kids &amp; pets — all in one place
          </div>
        </Link>
      </section>
    );
  }

  const KIND_META = {
    baby:     { color: "#2563EB", label: "Baby",     go: "/me/health/growth",     action: "Growth" },
    elder:    { color: "#DC2626", label: "Elder",    go: "/me/health/elder",      action: "Care hub" },
    kid:      { color: "#7C3AED", label: "Kid",      go: "/me/health/kids",       action: "Habits" },
    woman:    { color: "#EC4899", label: "Woman",    go: "/me/health/cycle",      action: "Log cycle" },
    pregnant: { color: "#DB2777", label: "Pregnant", go: "/me/health/pregnancy",  action: "Kick log" },
    pet:      { color: "#0F766E", label: "Pet",      go: "/me/health/pet",        action: "Care" },
    self:     { color: "#7C3AED", label: "Self",     go: "/me/health/vitals",  action: "Log vitals" },
  };

  return (
    <section className="px-5 mt-4" data-testid="me-family-strip">
      <div className="flex items-center justify-between mb-2">
        <div className="text-[10px] uppercase tracking-[0.22em] text-gray-400 font-bold">
          My Family · {d.family.length}
        </div>
        <Link to="/me/profile#health-profile" className="text-[11px] font-bold text-[#DC2626]">
          Manage →
        </Link>
      </div>
      <div className="flex gap-2 overflow-x-auto pb-1 -mx-5 px-5" data-testid="me-family-scroll">
        {d.family.map(lo => {
          const meta = KIND_META[lo.kind || "self"] || KIND_META.self;
          const bp = lo.vitals_latest?.bp;
          const babyToday = lo.baby_today;
          return (
            <Link key={lo.id} to={meta.go}
                  data-testid={`fam-card-${lo.id}`}
                  className="shrink-0 w-[160px] bg-white rounded-2xl border border-gray-100 p-3 shadow-[0_4px_12px_rgba(0,0,0,0.04)] active:scale-[0.97] transition-transform">
              <div className="w-10 h-10 rounded-full text-white font-bold text-sm inline-flex items-center justify-center"
                   style={{ backgroundColor: meta.color }}>
                {lo.name?.[0]?.toUpperCase() || "?"}
              </div>
              <div className="mt-2 font-semibold text-[13px] text-[#111827] truncate">{lo.name}</div>
              <div className="text-[10px] uppercase tracking-widest font-bold" style={{ color: meta.color }}>
                {meta.label}{lo.age != null ? ` · ${lo.age}y` : ""}
              </div>
              {/* Kind-specific stat */}
              {lo.kind === "elder" && bp && (
                <div className="mt-1.5 text-[11px] text-gray-700">
                  BP <span className="font-mono font-bold">{bp.value_systolic}/{bp.value_diastolic}</span>
                </div>
              )}
              {lo.kind === "baby" && babyToday && (
                <div className="mt-1.5 text-[11px] text-gray-700">
                  {babyToday.feed || 0} feeds · {babyToday.diaper || 0} diapers
                </div>
              )}
              {lo.active_pill_count > 0 && (
                <div className="mt-1 text-[10px] text-[#DC2626] font-bold">
                  {lo.active_pill_count} med{lo.active_pill_count > 1 ? "s" : ""} active
                </div>
              )}
              {lo.next_vaccine && (
                <div className="mt-1 text-[10px] text-[#1D4ED8] truncate">
                  💉 {lo.next_vaccine.vaccine_name}
                </div>
              )}
              <div className="mt-2 text-[10px] font-bold uppercase tracking-widest inline-flex items-center gap-1" style={{ color: meta.color }}>
                {meta.action} <ArrowRight size={10} weight="bold"/>
              </div>
            </Link>
          );
        })}
        {/* Add card */}
        <Link to="/me/profile#health-profile"
              data-testid="fam-add"
              className="shrink-0 w-[120px] bg-white rounded-2xl border-2 border-dashed border-[#DC2626] p-3 flex flex-col items-center justify-center text-center">
          <Plus size={20} weight="bold" className="text-[#DC2626]"/>
          <div className="mt-1 text-[11px] font-semibold text-[#DC2626]">Add family</div>
        </Link>
      </div>
    </section>
  );
}
