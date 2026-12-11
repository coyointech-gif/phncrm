import React from "react";
import { Link } from "react-router-dom";
import { useCustomerCms } from "../../lib/useCustomerCms";
import {
  Baby, PersonSimple, UserCircle, PawPrint, HandSoap, BellRinging, Pill, Syringe, HandHeart, ClipboardText,
  HouseSimple, CaretRight, Egg, Drop, UsersThree, Plus, CalendarCheck, ArrowRight, CalendarPlus,
} from "@phosphor-icons/react";
import { BackLink, ART } from "./hub/HubUI";

const CARE_AREAS = [
  { key: "area_baby", to: "/me/health/baby", icon: Baby, title: "Baby care", desc: "Kicks, feeds, growth charts", c: ["#EC4899", "#DB2777"], bg: "#FDF2F8" },
  { key: "area_elder", to: "/me/health/elder", icon: UserCircle, title: "Elder care", desc: "Vitals, meds, safety & fall alerts", c: ["#F59E0B", "#D97706"], bg: "#FFFBEB" },
  { key: "area_women", to: "/me/health/cycle", icon: Drop, title: "Women care", desc: "Cycle, PMS, ovulation", c: ["#F43F5E", "#E11D48"], bg: "#FFF1F2" },
  { key: "area_pregnancy", to: "/me/health/pregnancy", icon: Egg, title: "Pregnancy", desc: "Week-by-week guide & reminders", c: ["#8B5CF6", "#7C3AED"], bg: "#F5F3FF" },
  { key: "area_kids", to: "/me/health/kids", icon: PersonSimple, title: "Kids care", desc: "Habits, milestones, vaccines", c: ["#3B82F6", "#2563EB"], bg: "#EFF6FF" },
  { key: "area_pet", to: "/me/health/pet", icon: PawPrint, title: "Pet care", desc: "Vaccines, food, walks & health", c: ["#22C55E", "#16A34A"], bg: "#F0FDF4" },
];

const REMINDERS = [
  { key: "rem_vaccines", to: "/me/health/vaccines", icon: Syringe, title: "Vaccine reminders", desc: "Auto-scheduled IAP calendar" },
  { key: "rem_pills", to: "/me/health/pills", icon: Pill, title: "Pill reminders", desc: "Never miss a dose" },
  { key: "rem_appointments", to: "/me/health/bookings", icon: CalendarCheck, title: "Appointment reminders", desc: "Doctor visits, tests & follow-ups", always: true },
  { key: "rem_vitals", to: "/me/health/vitals", icon: HandHeart, title: "Vitals tracker", desc: "BP, sugar, weight, SpO₂" },
  { key: "rem_growth", to: "/me/health/growth", icon: ClipboardText, title: "Growth charts", desc: "WHO percentiles" },
  { key: "rem_inventory", to: "/me/health/inventory", icon: HouseSimple, title: "Home inventory", desc: "Medicines & essentials" },
  { key: "rem_circle", to: "/me/health/circle", icon: HandSoap, title: "Care circle", desc: "Loved ones you look after" },
];

// Faces cropped from the family picture → each opens a care dashboard.
const PROFILES = [
  { img: "av_grandpa", to: "/me/health/elder", label: "Grandpa" }, { img: "av_grandma", to: "/me/health/elder", label: "Grandma" },
  { img: "av_mom", to: "/me/health/cycle", label: "Mom" }, { img: "av_kid", to: "/me/health/kids", label: "Kid" },
];

/** /me/care — Daily Care hub. */
export default function MeDailyCareHub() {
  const cms = useCustomerCms();
  const areas = cms.orderFeatures("care", CARE_AREAS.filter((a) => cms.isFeatureVisible("care", a.key)), (x) => x.key);
  const rems = REMINDERS.filter((r) => r.always || cms.isFeatureVisible("care", r.key));
  return (
    <div className="font-body pb-6" data-testid="me-daily-care">
      <BackLink to="/me" label="Daily Care" testid="care-back"/>
      <section className="relative px-5 pt-2 min-h-[190px] overflow-hidden" data-testid="care-hero">
        <div className="absolute right-0 top-0 w-[52%] h-[190px]">
          <div className="absolute inset-[6%_0_0_6%] rounded-[46%_40%_0_50%] bg-gradient-to-br from-[#FDE2E7] to-[#FFF1F3]"/>
          <img src={ART("care_family")} alt="A happy family" className="relative w-full h-full object-contain object-bottom animate-[fadeIn_.5s_ease-out]"/>
        </div>
        <div className="relative w-[50%] pt-3">
          <h1 className="font-display font-black text-[26px] leading-[1.08] tracking-tight text-[#0B1340]">Care for everyone, <span className="text-[#E11D2E]">every day</span></h1>
          <p className="mt-2 text-[13px] leading-snug text-[#374151]">Track loved ones and get gentle reminders that never miss a dose.</p>
        </div>
      </section>

      <div className="mx-4 mt-2 rounded-[22px] bg-white shadow-[0_8px_26px_rgba(17,24,39,0.07)] border border-[#F3F4F6] p-3 flex items-center gap-3" data-testid="care-areas-bar">
        <span className="w-11 h-11 rounded-2xl bg-[#FFF1F2] flex items-center justify-center shrink-0"><UsersThree size={24} weight="fill" className="text-[#E11D2E]"/></span>
        <div className="min-w-0 flex-1">
          <div className="font-display font-black text-[16px] text-[#0B1340] leading-tight">Care areas</div>
          <div className="text-[11px] text-[#4B5563] leading-tight">Tap a profile to open its dashboard</div>
        </div>
        <div className="flex -space-x-1.5 shrink-0">
          {PROFILES.map((p, k) => (
            <Link key={k} to={p.to} title={p.label} data-testid={`care-profile-${k}`}
                  className="w-9 h-9 rounded-full ring-2 ring-white overflow-hidden bg-[#FDE2E7] active:scale-95 transition-transform">
              <img src={ART(p.img)} alt={p.label} className="w-full h-full object-cover"/>
            </Link>
          ))}
        </div>
        <Link to="/me/health/circle" data-testid="care-profile-add" aria-label="Add profile"
              className="w-10 h-10 rounded-full border-2 border-[#E11D2E] text-[#E11D2E] flex items-center justify-center shrink-0 active:scale-95 transition-transform"><Plus size={18} weight="bold"/></Link>
      </div>

      {areas.length > 0 && (
        <div className="px-4 mt-4 grid grid-cols-2 gap-3" data-testid="care-areas">
          {areas.map(({ to, icon: Icon, title, desc, c, bg }) => (
            <Link key={to} to={to} data-testid={`care-area-${title.toLowerCase().replace(/\s+/g, "-")}`}
                  className="relative rounded-[22px] p-3 flex items-start gap-3 min-h-[96px] active:scale-[0.98] transition-transform shadow-[0_6px_18px_rgba(17,24,39,0.05)]"
                  style={{ background: `linear-gradient(160deg, ${bg}, #fff)` }}>
              <span className="w-12 h-12 rounded-2xl flex items-center justify-center text-white shrink-0" style={{ background: `linear-gradient(160deg, ${c[0]}, ${c[1]})` }}>
                <Icon size={24} weight="fill"/></span>
              <span className="min-w-0 flex-1 pr-5">
                <span className="block font-display font-black text-[15px] text-[#0B1340] leading-tight">{title}</span>
                <span className="block text-[12px] text-[#4B5563] leading-snug mt-0.5">{desc}</span>
              </span>
              <span className="absolute right-2.5 top-2.5 w-7 h-7 rounded-full bg-white shadow-sm flex items-center justify-center text-[#E11D2E]"><ArrowRight size={13} weight="bold"/></span>
            </Link>
          ))}
        </div>
      )}

      <div className="px-5 mt-6 flex items-center gap-3">
        <span className="w-11 h-11 rounded-2xl bg-[#FFF1F2] flex items-center justify-center"><BellRinging size={22} weight="fill" className="text-[#E11D2E]"/></span>
        <div><div className="font-display font-black text-[18px] text-[#0B1340] leading-tight">Care reminders</div>
          <div className="text-[12px] text-[#4B5563]">Everything you can automate</div></div>
      </div>
      <div className="px-4 mt-3 space-y-2.5" data-testid="care-reminders">
        {rems.map(({ to, icon: Icon, title, desc }) => (
          <Link key={to + title} to={to} data-testid={`care-rem-${title.toLowerCase().replace(/\s+/g, "-")}`}
                className="flex items-center gap-3 rounded-[20px] bg-white border border-[#F3F4F6] shadow-[0_6px_18px_rgba(17,24,39,0.05)] px-3 py-3 active:scale-[0.99] transition-transform">
            <span className="w-11 h-11 rounded-2xl bg-[#FFF1F2] text-[#E11D2E] flex items-center justify-center shrink-0"><Icon size={22} weight="duotone"/></span>
            <span className="min-w-0 flex-1"><span className="block font-display font-black text-[15px] text-[#0B1340] leading-tight">{title}</span>
              <span className="block text-[12px] text-[#4B5563] truncate">{desc}</span></span>
            <CaretRight size={18} className="text-[#0B1340] shrink-0"/>
          </Link>
        ))}
      </div>

      <section className="mx-4 mt-5 relative overflow-hidden rounded-[24px] bg-gradient-to-br from-[#FFF1F2] to-[#FFE4E8] p-4 flex items-center gap-3" data-testid="care-plan">
        <CalendarPlus size={44} className="text-[#E11D2E] shrink-0"/>
        <div className="flex-1 min-w-0">
          <div className="font-display font-black text-[17px] text-[#0B1340] leading-tight">Set up your care plan</div>
          <div className="text-[12px] text-[#4B5563] mt-0.5">Add profiles, reminders and health goals for your family.</div>
        </div>
        <Link to="/me/health/pills" data-testid="care-plan-cta"
              className="shrink-0 h-10 px-4 rounded-full bg-[#E11D2E] text-white text-[13px] font-semibold inline-flex items-center gap-1.5 shadow-[0_6px_14px_rgba(225,29,46,0.3)] active:scale-95 transition-transform">
          Create Plan <ArrowRight size={14} weight="bold"/></Link>
      </section>
    </div>
  );
}
