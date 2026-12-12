/* eslint-disable react-hooks/exhaustive-deps */
import React, { useEffect, useMemo, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { toast } from "sonner";
import {
  Siren, Bed, Hospital, CalendarCheck, CaretRight, MapPin, Crosshair, User, Coins, ArrowRight,
  PhoneCall, Info, Path, CurrencyInr, Ambulance as AmbIcon, FlagCheckered, X, CheckCircle,
} from "@phosphor-icons/react";
import { custApi, formatErr } from "../../../lib/customerApi";
import { payHealthBooking, PayMethodPicker } from "../../../components/payments/HealthPay";
import AddressPicker from "../../../components/AddressPicker";
import LovedOnePicker from "../../../components/LovedOnePicker";
import { BackButton } from "../../../components/BackButton";
import AmbMap from "./AmbMap";

export const AMB_CATEGORIES = [
  { key: "emergency", title: "Emergency Ambulance", note: "For urgent medical transportation and emergency assistance.", Icon: Siren, purpose: "emergency_assistance" },
  { key: "transfer", title: "Patient Transfer", note: "Safe transportation for patients travelling between home and hospital.", Icon: Bed, purpose: "hospital_transfer" },
  { key: "hospital", title: "Hospital Pickup & Drop", note: "For hospital appointments, discharge and follow-up visits.", Icon: Hospital, purpose: "opd_visit" },
  { key: "scheduled", title: "Scheduled Ambulance", note: "Pre-book an ambulance for planned medical transportation.", Icon: CalendarCheck, purpose: "other" },
];
export const AMB_PURPOSES = [
  ["emergency_assistance", "Emergency assistance"], ["hospital_transfer", "Hospital transfer"],
  ["opd_visit", "OPD visit"], ["patient_discharge", "Patient discharge"], ["other", "Other medical transportation"],
];
const CLASSES = [
  { v: "BLS", l: "Basic Ambulance", n: "Patient transfer & non-critical support" },
  { v: "ALS", l: "Advanced Ambulance", n: "With monitoring equipment & paramedic" },
  { v: "ICU", l: "ICU Ambulance", n: "For critical care transportation" },
  { v: "NEONATAL", l: "Neonatal Ambulance", n: "For newborn & neonatal transport" },
];
const DRAFT = "rescigo:amb-draft";
const readDraft = () => { try { return JSON.parse(sessionStorage.getItem(DRAFT)) || {}; } catch { return {}; } };
const saveDraft = (d) => sessionStorage.setItem(DRAFT, JSON.stringify(d));
const dist = (a, b) => { const R = 6371, r = Math.PI / 180, dLat = (b[0] - a[0]) * r, dLng = (b[1] - a[1]) * r;
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(a[0] * r) * Math.cos(b[0] * r) * Math.sin(dLng / 2) ** 2; return 2 * R * Math.asin(Math.sqrt(h)); };
const localNow = () => { const d = new Date(); d.setMinutes(d.getMinutes() - d.getTimezoneOffset()); return d.toISOString().slice(0, 16); };
const card = "bg-white rounded-[20px] border border-[#F1EFEC] shadow-[0_6px_22px_rgba(17,24,39,0.06)]";

async function currentPlace() {
  const pos = await new Promise((ok, no) => navigator.geolocation
    ? navigator.geolocation.getCurrentPosition(ok, no, { enableHighAccuracy: true, timeout: 10000 }) : no(new Error("no gps")));
  const { latitude, longitude } = pos.coords;
  let address = `${latitude.toFixed(5)}, ${longitude.toFixed(5)}`;
  try {
    const r = await fetch(`https://nominatim.openstreetmap.org/reverse?format=json&lat=${latitude}&lon=${longitude}&zoom=16`);
    const d = await r.json();
    if (d?.display_name) address = d.display_name.split(",").slice(0, 3).join(",");
  } catch { /* keep coordinates */ }
  return { address, latitude, longitude };
}

async function savedPlace() {
  const d = (await custApi.get("/me")).data || {};
  const sp = (d.saved_places || []).find((x) => x.is_default) || (d.saved_places || [])[0];
  if (sp?.latitude != null) return { address: sp.address || sp.label || "Saved place", latitude: sp.latitude, longitude: sp.longitude };
  if (d.latitude == null) throw new Error("no saved place");
  return { address: d.address || "Saved address", latitude: d.latitude, longitude: d.longitude };
}

const Hero = ({ title, red, sub }) => (
  <section className="relative min-h-[150px] flex items-center" data-testid="amb-hero">
    <div className="w-[58%] relative z-10">
      <h1 className="font-display font-black text-[28px] leading-[1.05] text-[#0B1340]">{title} {red && <span className="text-[#E11D2E]">{red}</span>}</h1>
      {sub && <p className="mt-2 text-[13px] text-[#4B5563] leading-snug">{sub}</p>}
    </div>
    <img src="/app-art/amb_hero.webp" alt="" className="absolute -right-2 top-1 w-[46%] max-w-[240px] object-contain pointer-events-none"/>
  </section>
);

// ─────────────────────────────── Landing: /me/health/ambulance
export function AmbulanceLanding() {
  const nav = useNavigate();
  const [d, setD] = useState(() => ({ category: "emergency", purpose: "emergency_assistance", where: "current", ...readDraft() }));
  const [gpsBusy, setGpsBusy] = useState(false);
  const [addrOpen, setAddrOpen] = useState(false);
  const set = (p) => setD((x) => { const n = { ...x, ...p }; saveDraft(n); return n; });
  const useGps = async () => {
    setGpsBusy(true);
    try { set({ pickup: await currentPlace(), where: "current" }); toast.success("Pickup set to your current location"); }
    catch {
      try { set({ pickup: await savedPlace(), where: "address" }); toast.message("Couldn't read GPS — using your saved address. Tap Enter pickup address to change it."); }
      catch { toast.error("Couldn't read your location — allow location access or enter the address"); setAddrOpen(true); }
    }
    setGpsBusy(false);
  };
  const go = () => {
    if (!d.pickup?.latitude) { toast.error("Set your pickup location first"); return; }
    nav("/me/health/ambulance/book");
  };
  return (
    <div className="px-4 pt-2 pb-6 space-y-4" data-testid="amb-landing">
      <BackButton testid="amb-landing-back"/>
      <Hero title="Ambulance" red="Services" sub="Professional patient transportation and emergency ambulance assistance, when and where you need it."/>

      <section className="rounded-[20px] bg-[#FFF5F5] border border-[#FDE2E2] p-3.5 flex items-center gap-3" data-testid="amb-pickup-card">
        <MapPin size={28} weight="fill" className="text-[#E11D2E] shrink-0"/>
        <div className="flex-1 min-w-0">
          <div className="font-display font-bold text-[16px] text-[#0B1340]">Your pickup location</div>
          <div className="text-[12px] text-[#4B5563] truncate" data-testid="amb-pickup-text">{d.pickup?.address || "Choose your current location or enter a pickup address."}</div>
        </div>
        <button type="button" onClick={useGps} disabled={gpsBusy} data-testid="amb-use-gps"
                className="shrink-0 h-10 px-3 rounded-xl border-2 border-[#E11D2E] bg-white text-[#E11D2E] text-[12px] font-semibold inline-flex items-center gap-1.5 disabled:opacity-50">
          <Crosshair size={16}/>{gpsBusy ? "Locating…" : "Use My Location"}
        </button>
      </section>

      <div>
        <h2 className="font-display font-black text-[20px] text-[#0B1340] mb-2">Ambulance Categories</h2>
        <div className="grid grid-cols-2 gap-2.5">
          {AMB_CATEGORIES.map((c) => {
            const on = d.category === c.key;
            return (
              <button key={c.key} type="button" onClick={() => set({ category: c.key, purpose: c.purpose })} data-testid={`amb-cat-${c.key}`}
                      className={`text-left p-3 rounded-[18px] border-2 transition-all active:scale-[0.98] ${on ? "border-[#E11D2E] bg-[#FFF5F5]" : "border-[#F1EFEC] bg-white"}`}>
                <div className="flex items-start gap-1">
                  <c.Icon size={30} weight="duotone" className="text-[#E11D2E] shrink-0"/>
                  <CaretRight size={14} className="ml-auto text-[#6B7280]"/>
                </div>
                <div className="font-display font-bold text-[14px] text-[#0B1340] mt-1.5 leading-tight">{c.title}</div>
                <div className="text-[11px] text-[#6B7280] mt-0.5 leading-snug">{c.note}</div>
              </button>
            );
          })}
        </div>
      </div>

      <section className={`${card} p-3.5 space-y-2`} data-testid="amb-where">
        <h3 className="font-display font-bold text-[16px] text-[#0B1340]">Where do you need the ambulance?</h3>
        <Opt on={d.where === "current"} Icon={Crosshair} label="Current location" onClick={useGps} testid="amb-where-current"/>
        <Opt on={d.where === "address"} Icon={MapPin} label={d.where === "address" && d.pickup?.address ? d.pickup.address : "Enter pickup address"} onClick={() => setAddrOpen(true)} testid="amb-where-address"/>
        <Opt Icon={Hospital} label={d.drop?.name || d.drop?.address || "Select destination hospital"} arrow onClick={go} testid="amb-where-hospital"/>
        <Opt Icon={User} label={d.patient?.name ? `Patient: ${d.patient.name}` : "Add patient details"} arrow onClick={go} testid="amb-where-patient"/>
      </section>

      <section className={`${card} p-3.5`} data-testid="amb-purpose">
        <h3 className="font-display font-bold text-[16px] text-[#0B1340] mb-1">Choose your service</h3>
        {AMB_PURPOSES.map(([v, l]) => (
          <label key={v} className={`flex items-center gap-3 px-2.5 py-2 rounded-xl cursor-pointer ${d.purpose === v ? "bg-[#FFF1F2]" : ""}`} data-testid={`amb-purpose-${v}`}>
            <input type="radio" name="amb-purpose" checked={d.purpose === v} onChange={() => set({ purpose: v })} className="accent-[#E11D2E] w-4 h-4"/>
            <span className={`text-[14px] ${d.purpose === v ? "font-semibold text-[#0B1340]" : "text-[#374151]"}`}>{l}</span>
          </label>
        ))}
      </section>

      <section className="rounded-[20px] bg-[#FFF5F5] border border-[#FDE2E2] p-3.5 flex gap-3" data-testid="amb-pricing-note">
        <Coins size={36} weight="duotone" className="text-[#E11D2E] shrink-0"/>
        <div>
          <div className="font-display font-black text-[16px] text-[#0B1340]">Transparent pricing. No surprises.</div>
          <div className="text-[12px] text-[#374151]">See the estimated charge before you confirm.</div>
          <div className="text-[11px] text-[#6B7280] mt-0.5">Final pricing depends on ambulance category, distance, availability and additional requirements.</div>
        </div>
      </section>

      <button type="button" onClick={go} data-testid="amb-book-cta"
              className="w-full h-14 rounded-2xl bg-gradient-to-b from-[#F0283A] to-[#D7102A] text-white font-display font-black text-[17px] tracking-wide inline-flex items-center justify-center gap-3 shadow-[0_10px_24px_rgba(225,29,46,0.35)] active:scale-[0.98] transition-transform">
        <AmbIcon size={24} weight="fill"/>BOOK AN AMBULANCE<ArrowRight size={20}/>
      </button>

      <a href="tel:108" className="flex items-center gap-3 rounded-[18px] border border-[#FECACA] bg-white p-3.5" data-testid="amb-call-108">
        <PhoneCall size={26} weight="fill" className="text-[#E11D2E] shrink-0"/>
        <span className="text-[13px] text-[#374151]"><b className="text-[#0B1340]">Need immediate emergency help?</b> Call 108 if a Rescigo ambulance isn't confirmed quickly.</span>
      </a>
      <section className="rounded-[18px] border border-[#E5E7EB] bg-[#F9FAFB] p-3.5 flex gap-3 text-[12px] text-[#374151]" data-testid="amb-info">
        <Info size={22} className="text-[#6B7280] shrink-0"/>
        <ul className="list-disc pl-4 space-y-0.5">
          <li>Service availability depends on your location.</li>
          <li>Booking confirmation is subject to vehicle and crew availability.</li>
          <li>Scheduled bookings can be requested in advance.</li>
        </ul>
      </section>

      {addrOpen && (
        <Sheet title="Pickup address" onClose={() => setAddrOpen(false)} testid="amb-addr-sheet">
          <AddressPicker value={d.pickup || {}} onChange={(p) => set({ pickup: { ...(d.pickup || {}), ...p }, where: "address" })} label="Pickup address" testidPrefix="amb-pick"/>
          <button type="button" onClick={() => setAddrOpen(false)} className="mt-3 w-full h-11 rounded-xl bg-[#E11D2E] text-white font-semibold" data-testid="amb-addr-done">Done</button>
        </Sheet>
      )}
    </div>
  );
}

const Opt = ({ on, Icon, label, onClick, arrow, testid }) => (
  <button type="button" onClick={onClick} data-testid={testid}
          className={`w-full h-11 px-3 rounded-xl border flex items-center gap-2.5 text-left transition-colors ${on ? "border-[#E11D2E] bg-[#FFF5F5]" : "border-[#E5E7EB] bg-white"}`}>
    <Icon size={19} className="text-[#E11D2E] shrink-0"/>
    <span className="flex-1 text-[13px] text-[#111827] truncate">{label}</span>
    {arrow ? <CaretRight size={14} className="text-[#6B7280]"/>
      : <span className={`w-5 h-5 rounded-full border-2 grid place-items-center ${on ? "border-[#E11D2E]" : "border-[#D1D5DB]"}`}>{on && <span className="w-2.5 h-2.5 rounded-full bg-[#E11D2E]"/>}</span>}
  </button>
);

export const Sheet = ({ title, onClose, children, testid }) => (
  <div className="fixed inset-0 z-[70] bg-black/40 flex items-end justify-center" onClick={onClose} data-testid={testid}>
    <div className="w-full max-w-[460px] max-h-[86vh] overflow-y-auto bg-white rounded-t-[26px] p-4 pb-8" onClick={(e) => e.stopPropagation()}>
      <div className="flex items-center mb-3">
        <div className="flex-1 font-display font-bold text-[17px] text-[#0B1340]">{title}</div>
        <button type="button" onClick={onClose} className="w-9 h-9 grid place-items-center rounded-full bg-[#F3F4F6]" data-testid={`${testid}-close`} aria-label="Close"><X size={16}/></button>
      </div>
      {children}
    </div>
  </div>
);

// ─────────────────────────────── Booking map: /me/health/ambulance/book (and /:pid)
export function AmbulanceBookMap() {
  const { pid } = useParams();
  const nav = useNavigate();
  const [d, setD] = useState(() => ({ category: "emergency", purpose: "emergency_assistance", ...readDraft() }));
  const set = (p) => setD((x) => { const n = { ...x, ...p }; saveDraft(n); return n; });
  const [vClass, setVClass] = useState("BLS");
  const [all, setAll] = useState([]);
  const [sel, setSel] = useState(null);
  const [quote, setQuote] = useState(null);
  const [hospitals, setHospitals] = useState([]);
  const [attached, setAttached] = useState([]);
  const [sheet, setSheet] = useState("");
  const [when, setWhen] = useState("");
  const [patient, setPatient] = useState(() => d.patient || { name: "", age: "", phone: "", notes: "", loved_one_id: null });
  const [payMethod, setPayMethod] = useState("razorpay");
  const [busy, setBusy] = useState(false);
  const emergency = d.category === "emergency";
  const me = d.pickup?.latitude != null ? [d.pickup.latitude, d.pickup.longitude] : null;

  useEffect(() => {
    if (me) return;
    currentPlace().catch(() => savedPlace()).then((p) => set({ pickup: p })).catch(() => setSheet("pickup"));
  }, []);
  useEffect(() => {
    if (!me) return;
    custApi.get("/me/health/ambulance/nearby", { params: { lat: me[0], lng: me[1] } }).then((r) => setAll(r.data.vehicles || [])).catch(() => setAll([]));
    custApi.get("/me/hospitals/nearby", { params: { lat: me[0], lng: me[1], radius_km: 25 } }).then((r) => setHospitals(r.data.hospitals || [])).catch(() => setHospitals([]));
  }, [me?.[0], me?.[1]]);
  useEffect(() => {  // open on a type that actually has a free ambulance nearby
    if (all.length && !all.some((v) => v.vehicle_class === vClass && !v.busy)) {
      const c = CLASSES.find((x) => all.some((v) => v.vehicle_class === x.v && !v.busy));
      if (c) setVClass(c.v);
    }
  }, [all]);
  const vehicles = useMemo(() => all.filter((v) => v.vehicle_class === vClass && !v.busy), [all, vClass]);
  useEffect(() => {  // auto-pick the nearest (or the provider opened from a link)
    setSel((cur) => vehicles.find((v) => v.vehicle_id === cur?.vehicle_id) || vehicles.find((v) => pid && v.partner_id === pid) || vehicles[0] || null);
  }, [vehicles]);
  useEffect(() => {
    if (!sel?.partner_id) return;
    custApi.get(`/me/ambulance/${sel.partner_id}/hospitals`).then((r) => {
      const rows = (r.data.hospitals || []).filter((h) => h.lat != null).map((h) => ({ ...h, km: me ? Math.round(dist(me, [h.lat, h.lng]) * 13) / 10 : null }));
      setAttached(rows.filter((h) => h.km == null || h.km <= 40).sort((a, b) => (a.km ?? 0) - (b.km ?? 0)));
    }).catch(() => setAttached([]));
  }, [sel?.partner_id, me?.[0]]);
  useEffect(() => {
    if (!sel || !me) { setQuote(null); return; }
    const t = setTimeout(() => custApi.post("/me/health/ambulance/quote", {
      partner_id: sel.partner_id, vehicle_id: sel.vehicle_id, vehicle_class: vClass, pickup_lat: me[0], pickup_lng: me[1],
      drop_lat: d.drop?.latitude ?? null, drop_lng: d.drop?.longitude ?? null,
    }).then((r) => setQuote(r.data)).catch(() => setQuote(null)), 300);
    return () => clearTimeout(t);
  }, [sel?.vehicle_id, vClass, me?.[0], d.drop?.latitude, d.drop?.longitude]);

  const km = quote?.trip_km ?? null;
  const fare = quote?.total ?? null;
  const eta = sel?.eta_min ?? quote?.dead_head_min;
  const clock = (min) => new Date(Date.now() + min * 60000).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" });

  const book = async () => {
    if (!me) { setSheet("pickup"); return; }
    if (!sel) { toast.error("No ambulance of this type is free nearby — try another type"); return; }
    if (d.category === "scheduled" && !when) { toast.error("Pick the date and time for the scheduled ambulance"); return; }
    setBusy(true);
    try {
      const r = await custApi.post("/me/health/ambulance/book", {
        partner_id: sel.partner_id, vehicle_id: sel.vehicle_id, request_type: emergency ? "emergency" : "scheduled", vehicle_class: vClass,
        pickup_address: d.pickup.address || "Current location", pickup_lat: me[0], pickup_lng: me[1],
        drop_address: d.drop?.address || d.drop?.name || null, drop_lat: d.drop?.latitude ?? null, drop_lng: d.drop?.longitude ?? null,
        drop_hospital_id: d.drop?.hospital_id || null,
        scheduled_at: emergency ? null : (when ? new Date(when) : new Date(Date.now() + 15 * 60000)).toISOString(),
        patient_name: patient.name || null, patient_age: patient.age ? Number(patient.age) : null,
        contact_phone: patient.phone || null, notes: patient.notes || null,
        purpose: d.purpose, category: d.category,
        payment_method: emergency || payMethod === "later" ? "cash" : payMethod, fare_total: fare,
      });
      toast.success(`Ambulance booked · ${r.data.no}`);
      if (!emergency && (payMethod === "wallet" || payMethod === "razorpay")) {
        const ok = await payHealthBooking(r.data, payMethod).catch(() => false);
        if (!ok) toast.message("Booking saved — you can finish the payment from My bookings");
      }
      sessionStorage.removeItem(DRAFT);
      nav("/me/health/bookings");
    } catch (e) { toast.error(formatErr(e)); }
    setBusy(false);
  };

  return (
    <div className="px-4 pt-2 pb-6 space-y-3.5" data-testid="amb-book-map">
      <BackButton testid="amb-book-back"/>
      <Hero title="Ambulance Services" red={<><br/>Book an Ambulance</>}/>
      <AmbMap me={me} vehicles={vehicles} selectedId={sel?.vehicle_id} onPick={setSel} drop={d.drop} path={quote?.path}/>
      {me && !vehicles.length && <div className="text-[12px] text-[#7A2E18] bg-[#FFF1F2] rounded-xl p-2.5" data-testid="amb-none-nearby">No free {CLASSES.find((c) => c.v === vClass)?.l} near you right now. Try another type or call 108.</div>}

      <PlaceRow Icon={MapPin} title="Pickup Location (Your Location)" text={d.pickup?.address || "Set pickup location"} onChange={() => setSheet("pickup")} testid="amb-pickup"/>
      <PlaceRow Icon={Hospital} title="Destination Hospital" text={d.drop?.name || d.drop?.address || "Select destination hospital"} onChange={() => setSheet("drop")} testid="amb-drop"/>

      <section className="rounded-[20px] bg-[#FFF5F5] border border-[#FDE2E2] p-3 grid grid-cols-3 divide-x divide-[#FBCFD3]" data-testid="amb-fare">
        <Stat Icon={Path} label="Total Distance" value={km != null ? `${km} km` : "—"}/>
        <Stat Icon={CurrencyInr} label="Rate" value={sel ? `₹${quote?.per_km_rate ?? sel.per_km_rate}/km` : "—"}/>
        <Stat Icon={Coins} label="Estimated Fare" value={fare != null ? `₹${fare.toFixed(0)}` : "—"}
              sub={quote ? `₹${quote.base_fare} base${km ? ` + ${km} km × ₹${quote.per_km_rate}` : ""}` : ""} testid="amb-fare-total"/>
      </section>
      <div className="grid grid-cols-2 gap-2.5">
        <section className="rounded-[18px] bg-[#ECFDF3] p-3" data-testid="amb-eta">
          <div className="flex items-center gap-1.5 text-[12px] font-semibold text-[#14532D]"><AmbIcon size={18}/>Estimated Arrival</div>
          <div className="font-display font-black text-[22px] text-[#15803D]">{eta != null ? `${Math.round(eta)} min` : "—"}</div>
          {eta != null && <div className="text-[11px] text-[#14532D]/80">by {clock(eta)}</div>}
        </section>
        <section className="rounded-[18px] bg-[#EEF2FF] p-3" data-testid="amb-drop-time">
          <div className="flex items-center gap-1.5 text-[12px] font-semibold text-[#1E3A8A]"><FlagCheckered size={18}/>Estimated Drop</div>
          <div className="font-display font-black text-[22px] text-[#1E3A8A]">{eta != null && quote?.trip_min ? clock(eta + quote.trip_min) : "—"}</div>
          {eta != null && quote?.trip_min && <div className="text-[11px] text-[#1E3A8A]/80">≈ {Math.round(eta + quote.trip_min)} min from now</div>}
        </section>
      </div>

      <div>
        <h2 className="font-display font-black text-[19px] text-[#0B1340] mb-2">Select Ambulance</h2>
        <div className="grid grid-cols-2 gap-2.5">
          {CLASSES.map((c) => {
            const on = vClass === c.v; const n = all.filter((v) => v.vehicle_class === c.v && !v.busy).length;
            return (
              <button key={c.v} type="button" onClick={() => setVClass(c.v)} data-testid={`amb-class-${c.v}`}
                      className={`relative p-2.5 rounded-[18px] border-2 text-center transition-all ${on ? "border-[#E11D2E] bg-[#FFF5F5]" : "border-[#F1EFEC] bg-white"} ${n ? "" : "opacity-60"}`}>
                <span className={`absolute top-2 right-2 w-5 h-5 rounded-full border-2 grid place-items-center ${on ? "border-[#E11D2E]" : "border-[#D1D5DB]"}`}>{on && <span className="w-2.5 h-2.5 rounded-full bg-[#E11D2E]"/>}</span>
                <img src="/app-art/amb_van.webp" alt="" className="h-12 mx-auto object-contain"/>
                <div className="font-display font-bold text-[13px] text-[#0B1340] mt-1">{c.l}</div>
                <div className="text-[10.5px] text-[#6B7280] leading-snug">{c.n}</div>
                <div className={`text-[10.5px] font-semibold mt-0.5 ${n ? "text-[#15803D]" : "text-[#9CA3AF]"}`}>{n ? `${n} nearby` : "None free nearby"}</div>
              </button>
            );
          })}
        </div>
      </div>

      {!emergency && (
        <label className={`${card} block p-3`} data-testid="amb-when">
          <span className="text-[13px] font-semibold text-[#0B1340]">Pickup date & time{d.category !== "scheduled" && <span className="font-normal text-[#6B7280]"> · leave empty for as soon as possible</span>}</span>
          <input type="datetime-local" value={when} onChange={(e) => setWhen(e.target.value)} min={localNow()}
                 className="mt-1.5 w-full h-11 px-3 border border-[#E5E7EB] rounded-xl text-[14px]" data-testid="amb-when-input"/>
        </label>
      )}
      <button type="button" onClick={() => setSheet("patient")} className={`${card} w-full p-3 flex items-center gap-3 text-left`} data-testid="amb-patient">
        <User size={22} className="text-[#E11D2E]"/>
        <span className="flex-1 text-[14px] text-[#111827]">{patient.name ? `${patient.name}${patient.age ? `, ${patient.age} yrs` : ""}` : "Add patient details"}</span>
        <CaretRight size={14}/>
      </button>

      <div className="flex items-start gap-2 text-[12px] text-[#4B5563] bg-[#FFF5F5] rounded-xl p-2.5"><Info size={16} className="shrink-0 mt-0.5"/>Final pricing depends on ambulance category, distance, availability and additional requirements.</div>
      {!emergency && fare > 0 && <PayMethodPicker value={payMethod} onChange={setPayMethod} testPrefix="amb"/>}
      {emergency && <div className="text-[12px] text-[#14532D] bg-[#ECFDF3] rounded-xl p-2.5 flex gap-2" data-testid="amb-emergency-pay-note"><CheckCircle size={16} weight="fill"/>Emergency: we dispatch first — pay after the trip.</div>}
      <button type="button" onClick={book} disabled={busy || !sel} data-testid="amb-pay-book"
              className="w-full h-14 rounded-2xl bg-gradient-to-b from-[#F0283A] to-[#D7102A] text-white font-display font-black text-[17px] inline-flex items-center justify-center gap-2 shadow-[0_10px_24px_rgba(225,29,46,0.35)] disabled:opacity-40 active:scale-[0.98] transition-transform">
        {busy ? "Booking…" : emergency ? <>Book Emergency Ambulance <ArrowRight size={20}/></> : <>Pay and Book Now <ArrowRight size={20}/></>}
      </button>

      {sheet === "pickup" && (
        <Sheet title="Pickup location" onClose={() => setSheet("")} testid="amb-pickup-sheet">
          <AddressPicker value={d.pickup || {}} onChange={(p) => set({ pickup: { ...(d.pickup || {}), ...p } })} label="Pickup address" testidPrefix="amb-pick"/>
          <button type="button" onClick={() => setSheet("")} className="mt-3 w-full h-11 rounded-xl bg-[#E11D2E] text-white font-semibold" data-testid="amb-pickup-done">Done</button>
        </Sheet>
      )}
      {sheet === "drop" && (
        <Sheet title="Destination hospital" onClose={() => setSheet("")} testid="amb-drop-sheet">
          <div className="space-y-2" data-testid="amb-hospital-list">
            {attached.slice(0, 8).map((h) => (
              <button key={`a-${h.id}`} type="button" data-testid={`amb-attached-${h.id}`}
                      onClick={() => { set({ drop: { name: h.name, address: h.address || h.name, latitude: h.lat, longitude: h.lng, hospital_id: h.id } }); setSheet(""); }}
                      className="w-full flex items-center gap-3 p-3 rounded-xl border border-[#FECACA] bg-[#FFF5F5] text-left">
                <Hospital size={22} weight="fill" className="text-[#E11D2E] shrink-0"/>
                <span className="flex-1 min-w-0"><span className="block text-[14px] font-semibold text-[#111827] truncate">{h.name}</span>
                  <span className="block text-[11px] text-[#6B7280] truncate">Partner hospital · alerted when you book{h.has_trauma_care ? " · trauma care" : ""}</span></span>
                {h.km != null && <span className="text-[11px] text-[#6B7280] shrink-0">{h.km} km</span>}
              </button>
            ))}
            {hospitals.length === 0 && !attached.length && <div className="text-[12px] text-[#6B7280]">No hospitals found near the pickup — enter the address below.</div>}
            {hospitals.slice(0, 12).map((h) => (
              <button key={h.id || h.name} type="button" data-testid={`amb-hospital-${h.id}`}
                      onClick={() => { set({ drop: { name: h.name, address: h.address || h.name, latitude: h.lat, longitude: h.lng } }); setSheet(""); }}
                      className="w-full flex items-center gap-3 p-3 rounded-xl border border-[#F1EFEC] text-left">
                <Hospital size={22} className="text-[#E11D2E] shrink-0"/>
                <span className="flex-1 min-w-0"><span className="block text-[14px] font-semibold text-[#111827] truncate">{h.name}</span>
                  <span className="block text-[11px] text-[#6B7280] truncate">{h.address}</span></span>
                {h.distance_km != null && <span className="text-[11px] text-[#6B7280] shrink-0">{h.distance_km} km</span>}
              </button>
            ))}
          </div>
          <div className="mt-4 text-[12px] font-semibold text-[#6B7280]">Or another address</div>
          <AddressPicker value={d.drop || {}} onChange={(p) => set({ drop: { ...(d.drop || {}), ...p, name: null, hospital_id: null } })} label="Drop address" testidPrefix="amb-dropaddr" autoFillDefault={false}/>
          <button type="button" onClick={() => setSheet("")} className="mt-3 w-full h-11 rounded-xl bg-[#E11D2E] text-white font-semibold" data-testid="amb-drop-done">Done</button>
        </Sheet>
      )}
      {sheet === "patient" && (
        <Sheet title="Patient details" onClose={() => setSheet("")} testid="amb-patient-sheet">
          <LovedOnePicker selectedId={patient.loved_one_id} testidPrefix="amb-lop"
                          onSelect={(pr) => setPatient((p) => ({ ...p, loved_one_id: pr.loved_one_id, name: pr.name || p.name, age: pr.age ? String(pr.age) : p.age, phone: pr.phone || p.phone }))}/>
          {[["name", "Patient name", "text"], ["age", "Age", "number"], ["phone", "Contact phone", "tel"], ["notes", "Condition / notes for the crew", "text"]].map(([k, l, t]) => (
            <label key={k} className="block mt-2.5">
              <span className="text-[12px] text-[#6B7280]">{l}</span>
              <input type={t} value={patient[k]} onChange={(e) => setPatient((p) => ({ ...p, [k]: e.target.value }))} data-testid={`amb-patient-${k}`}
                     className="mt-1 w-full h-11 px-3 border border-[#E5E7EB] rounded-xl text-[14px]"/>
            </label>
          ))}
          <button type="button" onClick={() => { set({ patient }); setSheet(""); }} className="mt-4 w-full h-11 rounded-xl bg-[#E11D2E] text-white font-semibold" data-testid="amb-patient-done">Save</button>
        </Sheet>
      )}
    </div>
  );
}

const PlaceRow = ({ Icon, title, text, onChange, testid }) => (
  <section className={`${card} p-3 flex items-center gap-3`} data-testid={testid}>
    <Icon size={26} weight="fill" className="text-[#E11D2E] shrink-0"/>
    <div className="flex-1 min-w-0">
      <div className="font-display font-bold text-[14px] text-[#0B1340]">{title}</div>
      <div className="text-[13px] text-[#374151] truncate" data-testid={`${testid}-text`}>{text}</div>
    </div>
    <button type="button" onClick={onChange} className="text-[13px] font-semibold text-[#E11D2E] underline" data-testid={`${testid}-change`}>Change</button>
  </section>
);

const Stat = ({ Icon, label, value, sub, testid }) => (
  <div className="px-2 first:pl-0 last:pr-0" data-testid={testid}>
    <div className="flex items-center gap-1 text-[11px] font-semibold text-[#374151]"><Icon size={15} className="text-[#E11D2E]"/>{label}</div>
    <div className="font-display font-black text-[19px] text-[#E11D2E] leading-tight mt-0.5">{value}</div>
    {sub && <div className="text-[10px] text-[#6B7280] leading-tight">{sub}</div>}
  </div>
);
