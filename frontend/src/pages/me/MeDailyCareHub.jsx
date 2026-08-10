import React from "react";
import { Link } from "react-router-dom";
import { MePageTitle, MeSection, MeStagger } from "./MeUI";
import {
  Baby, PersonSimple, UserCircle, User, PawPrint, HandSoap,
  BellRinging, Pill, Syringe, HandHeart, ClipboardText, HouseSimple,
  CaretRight, Egg, Drop, Sparkle,
} from "@phosphor-icons/react";

/**
 * /me/care — Daily Care hub
 *   • Baby Care
 *   • Elder Care
 *   • Women Care
 *   • Kids Care
 *   • Pet Care
 *   • Care Reminders (vaccines, pills, home inventory)
 */

const CARE_AREAS = [
  { to: "/me/health/baby",     icon: Baby,        title: "Baby care",  desc: "Kicks, feeds, growth charts", tone: "pink" },
  { to: "/me/health/elder",    icon: UserCircle,  title: "Elder care", desc: "Vitals, meds, safety", tone: "amber" },
  { to: "/me/health/cycle",    icon: Drop,        title: "Women care", desc: "Cycle, PMS, ovulation", tone: "red" },
  { to: "/me/health/pregnancy",icon: Egg,         title: "Pregnancy",  desc: "Week-by-week guide", tone: "rose" },
  { to: "/me/health/kids",     icon: PersonSimple,title: "Kids care",  desc: "Habits, milestones", tone: "blue" },
  { to: "/me/health/pet",      icon: PawPrint,    title: "Pet care",   desc: "Vaccines, food, walks", tone: "green" },
];

const REMINDERS = [
  { to: "/me/health/vaccines",  icon: Syringe,      title: "Vaccine reminders", desc: "Auto-scheduled IAP calendar" },
  { to: "/me/health/pills",     icon: Pill,         title: "Pill reminders",    desc: "Never miss a dose" },
  { to: "/me/health/vitals",    icon: HandHeart,    title: "Vitals tracker",    desc: "BP, sugar, weight, SpO₂" },
  { to: "/me/health/growth",    icon: ClipboardText,title: "Growth charts",     desc: "WHO percentiles" },
  { to: "/me/health/inventory", icon: HouseSimple,  title: "Home inventory",    desc: "Medicines & essentials" },
  { to: "/me/health/circle",    icon: HandSoap,     title: "Care circle",       desc: "Loved ones you look after" },
];

export default function MeDailyCareHub() {
  return (
    <div className="font-body pb-6" data-testid="me-daily-care">
      <MePageTitle
        eyebrow="Daily Care"
        title={<>Care for everyone,<br/><span className="text-[#DC2626]">every day</span></>}
        subtitle="Track loved ones and get gentle reminders that never miss a dose."
      />

      <MeStagger stagger={40}>
        {/* Care areas */}
        <MeSection className="mt-2">
          <SectionHead icon={HandHeart} title="Care areas" note="Tap a profile to open its dashboard" />
          <div className="grid grid-cols-2 gap-3 mt-3">
            {CARE_AREAS.map(a => <AreaTile key={a.to} {...a} />)}
          </div>
        </MeSection>

        {/* Reminders */}
        <MeSection className="mt-6">
          <SectionHead icon={BellRinging} title="Care reminders" note="Everything you can automate" />
          <div className="mt-3 space-y-2">
            {REMINDERS.map(r => <ReminderRow key={r.to} {...r} />)}
          </div>
        </MeSection>

        {/* Motivational strip */}
        <MeSection className="mt-6">
          <div className="rounded-2xl bg-gradient-to-br from-[#FEF7F6] to-[#FDECEA] border border-[#F4C7B9] p-4 flex items-start gap-3">
            <div className="w-10 h-10 rounded-full bg-white shrink-0 flex items-center justify-center">
              <Sparkle size={20} weight="fill" className="text-[#DC2626]"/>
            </div>
            <div className="min-w-0">
              <div className="text-[13px] font-bold text-[#111827]">Small habits, big lives</div>
              <div className="text-[11px] text-[#5C5A55] leading-snug mt-0.5">
                We remind you gently, so caring for your family feels effortless.
              </div>
            </div>
          </div>
        </MeSection>
      </MeStagger>
    </div>
  );
}

// ─── locally shared bits ──────────────────────────────────
const SectionHead = ({ icon: Icon, title, note }) => (
  <div className="flex items-center gap-2">
    <div className="w-9 h-9 rounded-xl bg-[#FEE2E2] text-[#DC2626] flex items-center justify-center shrink-0">
      <Icon size={18} weight="fill"/>
    </div>
    <div className="min-w-0">
      <div className="font-display font-black text-[16px] text-[#111827] leading-none">{title}</div>
      <div className="text-[11px] text-gray-500 mt-0.5">{note}</div>
    </div>
  </div>
);

const TONE = {
  red:   "from-[#DC2626] to-[#B91C1C]",
  rose:  "from-[#E11D48] to-[#9F1239]",
  pink:  "from-[#DB2777] to-[#9D174D]",
  blue:  "from-[#1E3A8A] to-[#1E40AF]",
  amber: "from-[#B45309] to-[#92400E]",
  green: "from-[#15803D] to-[#166534]",
};
const AreaTile = ({ to, icon: Icon, title, desc, tone }) => (
  <Link
    to={to}
    data-testid={`care-area-${title.toLowerCase().replace(/\s+/g,"-")}`}
    className="relative rounded-2xl overflow-hidden bg-white border border-gray-100 shadow-[0_6px_20px_rgba(0,0,0,0.04)] p-3 active:scale-[0.98] transition"
  >
    <div className={`w-11 h-11 rounded-xl bg-gradient-to-br ${TONE[tone] || TONE.red} text-white flex items-center justify-center`}>
      <Icon size={20} weight="fill"/>
    </div>
    <div className="mt-3 text-[14px] font-bold text-[#111827] leading-tight">{title}</div>
    <div className="text-[11px] text-gray-500 mt-0.5">{desc}</div>
  </Link>
);

const ReminderRow = ({ to, icon: Icon, title, desc }) => (
  <Link
    to={to}
    data-testid={`care-rem-${title.toLowerCase().replace(/\s+/g,"-")}`}
    className="flex items-center gap-3 rounded-2xl bg-white border border-gray-100 shadow-[0_4px_14px_rgba(0,0,0,0.03)] px-3 py-3 active:scale-[0.995] transition"
  >
    <div className="w-11 h-11 rounded-xl bg-[#FEE2E2] text-[#DC2626] flex items-center justify-center shrink-0">
      <Icon size={20} weight="fill"/>
    </div>
    <div className="min-w-0 flex-1">
      <div className="text-[14px] font-bold text-[#111827] leading-tight">{title}</div>
      <div className="text-[11px] text-gray-500 mt-0.5 truncate">{desc}</div>
    </div>
    <CaretRight size={14} className="text-gray-400 shrink-0"/>
  </Link>
);
