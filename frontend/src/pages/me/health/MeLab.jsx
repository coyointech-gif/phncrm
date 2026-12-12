/* eslint-disable react-hooks/exhaustive-deps */
import React, { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { toast } from "sonner";
import {
  Flask, MapPin, Phone, House, MagnifyingGlass, SquaresFour, Star, PersonSimple, Drop, Syringe, Butterfly, Heart,
  Pill, Virus, GenderFemale, TestTube, DotsThree, ShoppingCartSimple, ArrowRight, Trash, Clock, CaretRight, Heartbeat,
} from "@phosphor-icons/react";
import { custApi, formatErr } from "../../../lib/customerApi";
import { payHealthBooking, PayMethodPicker } from "../../../components/payments/HealthPay";
import AddressPicker from "../../../components/AddressPicker";
import LovedOnePicker from "../../../components/LovedOnePicker";
import { BackButton } from "../../../components/BackButton";

const GROUP_ICON = {
  "Full Body Checkup": [PersonSimple, "#E11D2E", "#FFF1F2"], Diabetes: [Syringe, "#2563EB", "#EFF6FF"], Liver: [Flask, "#16A34A", "#ECFDF3"],
  Kidney: [TestTube, "#7C3AED", "#F5F3FF"], Thyroid: [Butterfly, "#D97706", "#FFFBEB"], Heart: [Heart, "#E11D2E", "#FFF1F2"],
  Blood: [Drop, "#E11D2E", "#FFF1F2"], Vitamins: [Pill, "#0891B2", "#ECFEFF"], Infection: [Virus, "#65A30D", "#F7FEE7"],
  "Urine & Stool": [TestTube, "#CA8A04", "#FEFCE8"], "Women's Health": [GenderFemale, "#DB2777", "#FDF2F8"],
};
const iconFor = (t) => GROUP_ICON[(t.groups || [])[0]] || [Heartbeat, "#E11D2E", "#FFF1F2"];
const CART = "rescigo:labcart";
const readCart = () => { try { return JSON.parse(localStorage.getItem(CART)) || { pid: null, ids: [] }; } catch { return { pid: null, ids: [] }; } };
const inr = (n) => `₹${Number(n || 0).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
const card = "bg-white rounded-[20px] border border-[#F1EFEC] shadow-[0_6px_22px_rgba(17,24,39,0.05)]";

function useLabCart(pid) {
  const [cart, setCart] = useState(readCart);
  const save = (c) => { localStorage.setItem(CART, JSON.stringify(c)); setCart(c); };
  const ids = cart.pid === pid ? cart.ids : [];
  const toggle = (id) => {
    if (cart.pid && cart.pid !== pid && cart.ids.length && !window.confirm("Your cart has tests from another lab. Start a new cart for this lab?")) return;
    const cur = cart.pid === pid ? cart.ids : [];
    save({ pid, ids: cur.includes(id) ? cur.filter((x) => x !== id) : [...cur, id] });
  };
  return { ids, toggle, clear: () => save({ pid: null, ids: [] }) };
}

function usePartnerTests(pid) {
  const nav = useNavigate();
  const [partner, setPartner] = useState(null);
  const [data, setData] = useState({ tests: [], groups: [] });
  useEffect(() => {
    Promise.all([custApi.get(`/me/partners/${pid}`), custApi.get(`/me/health/lab-partners/${pid}/tests`)])
      .then(([p, t]) => { setPartner(p.data); setData({ tests: t.data.tests || [], groups: t.data.groups || [] }); })
      .catch((e) => { toast.error(formatErr(e)); nav("/me/health/labs"); });
  }, [pid]);
  return { partner, ...data };
}

const homeOk = (p) => ["home", "both", "home_service"].includes(p?.service_mode);

// ─────────────────────────────── Lab list: /me/health/labs
export function LabPartners() {
  const [rows, setRows] = useState(null);
  useEffect(() => { custApi.get("/me/health/lab-partners").then((r) => setRows(r.data.partners || [])).catch(() => setRows([])); }, []);
  return (
    <div className="px-4 pt-2 pb-6 space-y-3" data-testid="lab-list">
      <BackButton testid="lab-list-back"/>
      <h1 className="font-display font-black text-[26px] text-[#0B1340]">Lab partners</h1>
      <p className="text-[13px] text-[#4B5563] -mt-2">Pick a lab to browse tests and book home sample collection.</p>
      {rows === null && <div className="h-24 rounded-[20px] bg-[#F3F4F6] animate-pulse"/>}
      {rows?.map((p) => (
        <Link key={p.id} to={`/me/health/labs/${p.id}`} data-testid={`lab-card-${p.id}`} className={`${card} p-3.5 flex items-center gap-3 active:scale-[0.99] transition-transform`}>
          <span className="w-14 h-14 rounded-2xl bg-[#1E3A8A] text-white grid place-items-center shrink-0"><Flask size={28} weight="duotone"/></span>
          <span className="flex-1 min-w-0">
            <span className="block font-display font-bold text-[16px] text-[#0B1340] truncate">{p.name}</span>
            <span className="flex items-center gap-1 text-[12px] text-[#6B7280] truncate"><MapPin size={12}/>{p.address || "—"}</span>
            <span className="flex items-center gap-2 mt-1 text-[11px]">
              <span className="text-[#15803D] font-semibold">{p.tests_count} tests</span>
              {homeOk(p) && <span className="px-2 py-0.5 rounded-full bg-[#ECFDF3] text-[#15803D] font-semibold">Home sample</span>}
            </span>
          </span>
          <CaretRight size={16} className="text-[#9CA3AF]"/>
        </Link>
      ))}
      {rows?.length === 0 && <div className={`${card} p-8 text-center text-[13px] text-[#6B7280]`} data-testid="lab-list-empty">No labs are available in your area yet.</div>}
    </div>
  );
}

// ─────────────────────────────── Lab tests: /me/health/labs/:pid
export function LabTests() {
  const { pid } = useParams();
  const nav = useNavigate();
  const { partner, tests, groups } = usePartnerTests(pid);
  const { ids, toggle } = useLabCart(pid);
  const [q, setQ] = useState("");
  const [qApplied, setQApplied] = useState("");
  const [chip, setChip] = useState("all");
  const [showAll, setShowAll] = useState(false);
  const [moreOpen, setMoreOpen] = useState(false);
  const chips = [["all", "All Tests", SquaresFour], ["popular", "Popular", Star], ...groups.map((g) => [g, g, (GROUP_ICON[g] || [TestTube])[0]])];
  const mainChips = chips.slice(0, 6);
  const list = useMemo(() => {
    const s = qApplied.trim().toLowerCase();
    let r = tests.filter((t) => !s || `${t.name} ${t.code || ""} ${t.description || ""}`.toLowerCase().includes(s));
    if (chip === "popular") r = [...r].sort((a, b) => (b.booked_count || 0) - (a.booked_count || 0)).filter((t, i) => t.booked_count > 0 || i < 5);
    else if (chip !== "all") r = r.filter((t) => (t.groups || []).includes(chip));
    return r;
  }, [tests, qApplied, chip]);
  const shown = showAll || qApplied || chip !== "all" ? list : list.slice(0, 6);
  const sel = tests.filter((t) => ids.includes(t.id));
  const total = sel.reduce((a, t) => a + Number(t.price || 0), 0);
  if (!partner) return <div className="p-4"><div className="h-32 rounded-[20px] bg-[#F3F4F6] animate-pulse"/></div>;
  const hours = partner.open_time && partner.close_time ? `${partner.open_time} – ${partner.close_time}` : partner.working_hours || null;
  return (
    <div className={`px-4 pt-2 space-y-3.5 ${sel.length ? "pb-28" : "pb-6"}`} data-testid="lab-detail">
      <BackButton testid="lab-detail-back" label="Back to lab partners"/>
      <section className={`${card} p-3.5`} data-testid="lab-header">
        <div className="flex items-start gap-3">
          <span className="w-16 h-16 rounded-2xl bg-[#1E3A8A] text-white grid place-items-center shrink-0"><Flask size={32} weight="duotone"/></span>
          <div className="flex-1 min-w-0">
            <div className="text-[10px] uppercase tracking-[0.22em] text-[#6B7280] font-semibold">Diagnostic lab</div>
            <div className="font-display font-black text-[20px] text-[#0B1340] leading-tight truncate" data-testid="lab-name">{partner.name}</div>
            <div className="flex items-center gap-1 text-[12px] text-[#6B7280] truncate"><MapPin size={13}/>{partner.address || "—"}</div>
          </div>
        </div>
        <div className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-2 text-[12px]">
          {hours && <span className="inline-flex items-center gap-1 text-[#15803D] font-semibold"><Clock size={14}/>{hours}</span>}
          {partner.phone && <a href={`tel:${partner.phone}`} className="inline-flex items-center gap-1 text-[#374151]" data-testid="lab-phone"><Phone size={14}/>{partner.phone}</a>}
          {homeOk(partner) && <span className="ml-auto inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-[#ECFDF3] text-[#15803D] font-semibold" data-testid="lab-home-sample"><House size={14}/>Home sample available</span>}
        </div>
      </section>

      <form onSubmit={(e) => { e.preventDefault(); setQApplied(q); }} className="flex gap-2" data-testid="lab-search">
        <label className="flex-1 h-12 px-3 rounded-2xl border border-[#E5E7EB] bg-white flex items-center gap-2">
          <MagnifyingGlass size={18} className="text-[#6B7280]"/>
          <input value={q} onChange={(e) => { setQ(e.target.value); if (!e.target.value) setQApplied(""); }} placeholder="Search tests (e.g. CBC, HbA1c, Vitamin D)"
                 className="flex-1 bg-transparent text-[14px] outline-none" data-testid="lab-search-input"/>
        </label>
        <button type="submit" className="h-12 px-5 rounded-2xl bg-[#E11D2E] text-white font-semibold text-[15px]" data-testid="lab-search-btn">Search</button>
      </form>

      <div className="flex gap-2 overflow-x-auto no-scrollbar -mx-4 px-4" data-testid="lab-chips">
        {mainChips.map(([k, l, I]) => <Chip key={k} on={chip === k} I={I} l={l} onClick={() => setChip(k)} testid={`lab-chip-${k}`}/>)}
        {chips.length > 6 && <Chip on={!mainChips.some(([k]) => k === chip)} I={DotsThree} l="More" onClick={() => setMoreOpen((v) => !v)} testid="lab-chip-more"/>}
      </div>
      {moreOpen && (
        <div className="flex flex-wrap gap-2" data-testid="lab-more-chips">
          {chips.slice(6).map(([k, l]) => (
            <button key={k} type="button" onClick={() => { setChip(k); setMoreOpen(false); }} data-testid={`lab-chip-${k}`}
                    className={`h-8 px-3 rounded-full border text-[12px] ${chip === k ? "border-[#E11D2E] bg-[#FFF1F2] text-[#E11D2E]" : "border-[#E5E7EB] text-[#374151]"}`}>{l}</button>
          ))}
        </div>
      )}

      <div className="flex items-center">
        <h2 className="flex-1 font-display font-black text-[20px] text-[#0B1340]">{chip === "all" ? (qApplied ? "Search results" : "Popular Tests") : chips.find(([k]) => k === chip)?.[1]}</h2>
        {!showAll && chip === "all" && !qApplied && list.length > 6 && (
          <button type="button" onClick={() => setShowAll(true)} className="text-[14px] font-semibold text-[#E11D2E] inline-flex items-center gap-1" data-testid="lab-view-all">View all <ArrowRight size={14}/></button>
        )}
      </div>
      <div className="space-y-2.5" data-testid="lab-tests">
        {shown.map((t) => <TestCard key={t.id} t={t} added={ids.includes(t.id)} onToggle={() => toggle(t.id)}/>)}
        {!shown.length && <div className={`${card} p-6 text-center text-[13px] text-[#6B7280]`} data-testid="lab-tests-empty">No tests match. Try another search or category.</div>}
      </div>

      {sel.length > 0 && (
        <div className="fixed z-30 bottom-[84px] left-1/2 -translate-x-1/2 w-full max-w-[460px] px-3" data-testid="lab-cart-bar">
          <div className="rounded-[22px] bg-gradient-to-b from-[#F0283A] to-[#D7102A] text-white p-3 flex items-center gap-3 shadow-[0_12px_28px_rgba(225,29,46,0.4)]">
            <span className="relative"><ShoppingCartSimple size={30}/><span className="absolute -top-2 -right-2 min-w-[20px] h-5 px-1 rounded-full bg-white text-[#E11D2E] text-[11px] font-bold grid place-items-center">{sel.length}</span></span>
            <span className="flex-1 border-r border-white/30 pr-3">
              <span className="block font-display font-black text-[19px]" data-testid="lab-cart-total">{inr(total)}</span>
              <span className="block text-[12px] opacity-90">{sel.length} test{sel.length > 1 ? "s" : ""}</span>
            </span>
            <button type="button" onClick={() => nav(`/me/health/labs/${pid}/cart`)} className="h-11 px-5 rounded-xl bg-white text-[#E11D2E] font-bold text-[15px] inline-flex items-center gap-1.5" data-testid="lab-view-cart">View Cart <ArrowRight size={16}/></button>
          </div>
        </div>
      )}
    </div>
  );
}

const Chip = ({ on, I, l, onClick, testid }) => (
  <button type="button" onClick={onClick} data-testid={testid}
          className={`shrink-0 w-[82px] h-[78px] rounded-2xl border flex flex-col items-center justify-center gap-1.5 px-1 transition-colors ${on ? "border-[#E11D2E] bg-[#FFF1F2] text-[#E11D2E]" : "border-[#F1EFEC] bg-white text-[#374151]"}`}>
    <I size={26}/><span className="text-[11px] font-medium leading-tight text-center line-clamp-2">{l}</span>
  </button>
);

function TestCard({ t, added, onToggle }) {
  const [I, color, bg] = iconFor(t);
  const tag = (t.groups || [])[0];
  return (
    <div className={`${card} p-3 flex items-center gap-3`} data-testid={`lab-test-${t.id}`}>
      <span className="w-16 h-16 rounded-2xl grid place-items-center shrink-0" style={{ background: bg, color }}><I size={32}/></span>
      <div className="flex-1 min-w-0">
        <div className="font-display font-bold text-[15px] text-[#0B1340] leading-tight">{t.name}</div>
        <div className="text-[12px] text-[#6B7280] truncate">{[t.sample_type && `${t.sample_type} sample`, t.report_tat_hours && `report in ${t.report_tat_hours}h`].filter(Boolean).join(" · ")}</div>
        <div className="flex flex-wrap gap-1 mt-1">
          {t.most_booked && <span className="px-2 py-0.5 rounded-md bg-[#FFF1F2] text-[#E11D2E] text-[10.5px] font-semibold" data-testid={`lab-most-booked-${t.id}`}>Most booked</span>}
          {tag && <span className="px-2 py-0.5 rounded-md bg-[#F3F4F6] text-[#4B5563] text-[10.5px]">{tag}</span>}
          {t.prep_notes && <span className="px-2 py-0.5 rounded-md bg-[#FFFBEB] text-[#92400E] text-[10.5px] truncate max-w-[150px]">{t.prep_notes}</span>}
        </div>
        <div className="font-display font-black text-[16px] text-[#0B1340] mt-1">{inr(t.price)}</div>
      </div>
      <button type="button" onClick={onToggle} data-testid={`lab-add-${t.id}`}
              className={`shrink-0 w-[88px] h-10 rounded-xl font-bold text-[14px] transition-colors active:scale-95 ${added ? "bg-[#E11D2E] text-white" : "bg-[#FFF1F2] text-[#E11D2E] border border-[#FECACA]"}`}>
        {added ? "Added ✓" : "Add"}
      </button>
    </div>
  );
}

// ─────────────────────────────── Lab cart & booking: /me/health/labs/:pid/cart
const ymd = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const nextDays = () => Array.from({ length: 7 }, (_, i) => { const d = new Date(); d.setDate(d.getDate() + i); return ymd(d); });
const SLOTS = ["07:00", "08:00", "09:00", "10:00", "11:00", "12:00", "14:00", "15:00", "16:00", "17:00", "18:00"];

export function LabCart() {
  const { pid } = useParams();
  const nav = useNavigate();
  const { partner, tests } = usePartnerTests(pid);
  const { ids, toggle, clear } = useLabCart(pid);
  const [visit, setVisit] = useState("home");
  const [date, setDate] = useState(nextDays()[0]);
  const [time, setTime] = useState("");
  const [f, setF] = useState({ patient_name: "", patient_age: "", patient_gender: "", phone: "", address: "", latitude: null, longitude: null, loved_one_id: null });
  const [pay, setPay] = useState("razorpay");
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (partner && !homeOk(partner)) setVisit("walk_in"); }, [partner]);
  const sel = tests.filter((t) => ids.includes(t.id));
  const sub = sel.reduce((a, t) => a + Number(t.price || 0), 0);
  const fee = visit === "home" ? Math.max(0, ...sel.map((t) => Number(t.home_collection_fee || 0))) : 0;
  const nowH = new Date().getHours();
  const slots = SLOTS.filter((s) => date !== nextDays()[0] || Number(s.slice(0, 2)) > nowH);
  const book = async () => {
    if (!sel.length) return toast.error("Your cart is empty");
    if (!time) return toast.error("Pick a time slot");
    if (visit === "home" && !f.address) return toast.error("Add the address for home sample collection");
    setBusy(true);
    try {
      const r = await custApi.post("/me/health/lab/book", {
        partner_id: pid, test_ids: sel.map((t) => t.id), visit_type: visit, slot_date: date, slot_time: time,
        patient_name: f.patient_name || null, patient_age: f.patient_age ? Number(f.patient_age) : null,
        patient_gender: f.patient_gender || null, phone: f.phone || null, address: visit === "home" ? f.address : null,
      });
      toast.success(`Lab test booked · ${r.data.no}`);
      clear();
      if (pay === "wallet" || pay === "razorpay") {
        const ok = await payHealthBooking(r.data, pay).catch(() => false);
        if (!ok) toast.message("Booking saved — you can finish the payment from My bookings");
      }
      nav("/me/health/bookings");
    } catch (e) { toast.error(formatErr(e)); }
    setBusy(false);
  };
  if (!partner) return <div className="p-4"><div className="h-32 rounded-[20px] bg-[#F3F4F6] animate-pulse"/></div>;
  return (
    <div className="px-4 pt-2 pb-6 space-y-3.5" data-testid="lab-cart">
      <BackButton testid="lab-cart-back"/>
      <h1 className="font-display font-black text-[24px] text-[#0B1340]">Your lab cart</h1>
      <div className="text-[13px] text-[#6B7280] -mt-2">{partner.name}</div>
      <section className={`${card} divide-y divide-[#F3F4F6]`} data-testid="lab-cart-items">
        {sel.map((t) => (
          <div key={t.id} className="flex items-center gap-3 p-3" data-testid={`lab-cart-item-${t.id}`}>
            <span className="flex-1 min-w-0"><span className="block text-[14px] font-semibold text-[#111827]">{t.name}</span>
              {t.prep_notes && <span className="block text-[11px] text-[#92400E]">{t.prep_notes}</span>}</span>
            <span className="font-semibold text-[14px]">{inr(t.price)}</span>
            <button type="button" onClick={() => toggle(t.id)} className="text-[#B42318]" data-testid={`lab-cart-remove-${t.id}`} aria-label="Remove"><Trash size={17}/></button>
          </div>
        ))}
        {!sel.length && <div className="p-6 text-center text-[13px] text-[#6B7280]">Cart is empty. <Link to={`/me/health/labs/${pid}`} className="text-[#E11D2E] font-semibold">Add tests</Link></div>}
      </section>

      <div className="grid grid-cols-2 gap-2.5" data-testid="lab-visit">
        {[["home", "Home collection", "Sample taken at your address", House], ["walk_in", "Visit the lab", "Walk in at your slot", Flask]].map(([v, l, n, I]) => {
          const disabled = v === "home" && !homeOk(partner);
          return (
            <button key={v} type="button" disabled={disabled} onClick={() => setVisit(v)} data-testid={`lab-visit-${v}`}
                    className={`text-left p-3 rounded-[18px] border-2 disabled:opacity-40 ${visit === v ? "border-[#E11D2E] bg-[#FFF5F5]" : "border-[#F1EFEC] bg-white"}`}>
              <I size={24} className="text-[#E11D2E]"/><div className="font-display font-bold text-[14px] text-[#0B1340] mt-1">{l}</div><div className="text-[11px] text-[#6B7280]">{n}</div>
            </button>
          );
        })}
      </div>

      <section className={`${card} p-3`}>
        <div className="text-[14px] font-semibold text-[#0B1340] mb-2">Date</div>
        <div className="flex gap-2 overflow-x-auto no-scrollbar" data-testid="lab-dates">
          {nextDays().map((d) => (
            <button key={d} type="button" onClick={() => { setDate(d); setTime(""); }} data-testid={`lab-date-${d}`}
                    className={`shrink-0 w-14 h-16 rounded-xl border-2 flex flex-col items-center justify-center ${date === d ? "border-[#E11D2E] bg-[#FFF1F2] text-[#E11D2E]" : "border-[#E5E7EB] text-[#111827]"}`}>
              <span className="text-[11px]">{new Date(`${d}T00:00`).toLocaleDateString("en-IN", { weekday: "short" })}</span>
              <span className="font-display font-black text-[18px]">{new Date(`${d}T00:00`).getDate()}</span>
            </button>
          ))}
        </div>
        <div className="text-[14px] font-semibold text-[#0B1340] mt-3 mb-2">Time</div>
        <div className="grid grid-cols-4 gap-2" data-testid="lab-slots">
          {slots.map((s) => (
            <button key={s} type="button" onClick={() => setTime(s)} data-testid={`lab-slot-${s}`}
                    className={`h-10 rounded-xl border-2 text-[13px] ${time === s ? "border-[#E11D2E] bg-[#FFF1F2] text-[#E11D2E] font-semibold" : "border-[#E5E7EB] text-[#111827]"}`}>{s}</button>
          ))}
          {!slots.length && <div className="col-span-4 text-[12px] text-[#6B7280]">No more slots today — pick another date.</div>}
        </div>
      </section>

      <section className={`${card} p-3 space-y-2`} data-testid="lab-patient">
        <div className="text-[14px] font-semibold text-[#0B1340]">Patient</div>
        <LovedOnePicker selectedId={f.loved_one_id} testidPrefix="lab-lop"
                        onSelect={(pr) => setF((x) => ({ ...x, loved_one_id: pr.loved_one_id, patient_name: pr.name || x.patient_name, patient_age: pr.age ? String(pr.age) : x.patient_age, patient_gender: pr.gender || x.patient_gender, phone: pr.phone || x.phone }))}/>
        <div className="grid grid-cols-2 gap-2">
          {[["patient_name", "Name", "text"], ["patient_age", "Age", "number"], ["phone", "Phone", "tel"]].map(([k, l, t]) => (
            <input key={k} type={t} placeholder={l} value={f[k]} onChange={(e) => setF((x) => ({ ...x, [k]: e.target.value }))} data-testid={`lab-patient-${k}`}
                   className={`h-11 px-3 border border-[#E5E7EB] rounded-xl text-[14px] ${k === "patient_name" ? "col-span-2" : ""}`}/>
          ))}
        </div>
        {visit === "home" && (
          <AddressPicker value={{ address: f.address, latitude: f.latitude, longitude: f.longitude }} onChange={(p) => setF((x) => ({ ...x, ...p }))}
                         partnerId={pid} orderAmount={sub} label="Home collection address" testidPrefix="lab-addr"/>
        )}
      </section>

      <section className={`${card} p-3 space-y-1.5 text-[14px]`} data-testid="lab-bill">
        <div className="flex"><span className="flex-1 text-[#4B5563]">Tests ({sel.length})</span><span>{inr(sub)}</span></div>
        {visit === "home" && <div className="flex"><span className="flex-1 text-[#4B5563]">Home collection fee</span><span>{inr(fee)}</span></div>}
        <div className="flex border-t border-[#F3F4F6] pt-2 font-display font-black text-[18px]"><span className="flex-1">Total</span><span className="text-[#E11D2E]" data-testid="lab-bill-total">{inr(sub + fee)}</span></div>
      </section>
      {sel.length > 0 && <PayMethodPicker value={pay} onChange={setPay} testPrefix="lab"/>}
      <button type="button" onClick={book} disabled={busy || !sel.length} data-testid="book-lab"
              className="w-full h-14 rounded-2xl bg-gradient-to-b from-[#F0283A] to-[#D7102A] text-white font-display font-black text-[17px] inline-flex items-center justify-center gap-2 shadow-[0_10px_24px_rgba(225,29,46,0.35)] disabled:opacity-40">
        {busy ? "Booking…" : <>Book lab test · {inr(sub + fee)} <ArrowRight size={18}/></>}
      </button>
    </div>
  );
}
