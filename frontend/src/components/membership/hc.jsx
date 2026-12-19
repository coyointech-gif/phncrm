import React from "react";
import { Crown, Gift, CalendarStar, Diamond, Lightning, Cake, MonitorPlay, UsersThree, Confetti, SealPercent, Truck, FirstAid, Heart, Star, ShieldCheck, MusicNotes, Leaf, Sparkle } from "@phosphor-icons/react";

export const HC = { green: "#0E6B43", deep: "#0A4D31", soft: "#E8F5EE", gold: "#C9A227", goldSoft: "#FBF3DC" };
export const inr = (n) => `₹${Number(n || 0).toLocaleString("en-IN", { maximumFractionDigits: 2 })}`;
export const dmy = (iso) => (iso ? new Date(iso).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" }) : "—");
export const inp = "w-full h-10 px-3 rounded-lg border border-[#DCE3DE] text-sm bg-white focus:outline-none focus:border-[#0E6B43]";
export const STATUS_TONE = {
  active: ["Active", "#E8F5EE", "#0E6B43"], grace: ["Grace period", "#FFF4D6", "#8A5A00"], pending_payment: ["Awaiting payment", "#FFF4D6", "#8A5A00"],
  suspended: ["Suspended", "#FDECEC", "#B4141F"], cancelled: ["Cancelled", "#F1F0EC", "#5C5A55"], expired: ["Expired", "#F1F0EC", "#5C5A55"],
  upgraded: ["Upgraded", "#EEF3FB", "#0B2B66"], draft: ["Draft", "#F1F0EC", "#5C5A55"], paused: ["Paused", "#FFF4D6", "#8A5A00"], archived: ["Archived", "#F1F0EC", "#8A8780"],
};

export const StatusPill = ({ s, testid }) => {
  const [l, bg, fg] = STATUS_TONE[s] || [s, "#F1F0EC", "#5C5A55"];
  return <span data-testid={testid} className="text-[11px] font-semibold px-2 py-0.5 rounded-full whitespace-nowrap" style={{ background: bg, color: fg }}>{l}</span>;
};

export const BENEFIT_KINDS = {
  percent: "% discount", fixed: "₹ off", member_price: "Member price", free: "Free service", free_pickup: "Free pickup / delivery",
  priority: "Priority booking", member_only: "Member-only access", limited: "Limited monthly redemptions", custom: "Custom benefit",
};

export const benefitText = (b) => {
  if (b.kind === "percent") return `${b.value}% off · ${b.label}`;
  if (b.kind === "fixed") return `${inr(b.value)} off · ${b.label}`;
  if (b.kind === "member_price") return `${b.label} at ${inr(b.value)}`;
  return b.label + (b.monthly_limit ? ` · ${b.monthly_limit}/month` : "");
};

/** Premium green/gold membership card used in admin + customer app. */
export const MemberCard = ({ name, memberNo, status, expiry, fee, testid = "member-card" }) => (
  <div data-testid={testid} className="relative overflow-hidden rounded-2xl p-5 text-white shadow-[0_14px_30px_rgba(10,77,49,0.3)]"
    style={{ background: `linear-gradient(135deg, ${HC.deep}, ${HC.green} 60%, #12885A)` }}>
    <div className="absolute -right-10 -top-10 w-40 h-40 rounded-full border-[18px] border-white/10" />
    <div className="flex items-center gap-2 text-[11px] uppercase tracking-[0.2em] text-[#F4DE97]"><Crown size={16} weight="fill" />Rescigo Happiness Club</div>
    <div className="font-heading text-2xl mt-2">{name}</div>
    <div className="mt-4 flex items-end justify-between gap-3 text-sm">
      <div><div className="text-white/60 text-[11px]">Member ID</div><div className="font-mono">{memberNo || "—"}</div></div>
      <div><div className="text-white/60 text-[11px]">Valid till</div><div>{dmy(expiry)}</div></div>
      {fee != null && <div className="text-right"><div className="text-white/60 text-[11px]">Monthly</div><div className="font-semibold text-[#F4DE97]">{inr(fee)}</div></div>}
    </div>
    {status && <div className="absolute top-4 right-4"><StatusPill s={status} /></div>}
  </div>
);

export const GIFT_ART = "https://static.prod-images.emergentagent.com/jobs/de359dc7-b870-46d7-8cc8-eee50ec58aa9/images/966c31abaf38cdc82673d47e9f83a2b6dd88d7eec73ce65baa4d28fd9a18ff96.jpeg";

export const BENEFIT_ICONS = {
  gift: Gift, calendar: CalendarStar, diamond: Diamond, lightning: Lightning, cake: Cake, play: MonitorPlay, family: UsersThree,
  confetti: Confetti, percent: SealPercent, truck: Truck, health: FirstAid, heart: Heart, star: Star, shield: ShieldCheck,
  music: MusicNotes, leaf: Leaf, sparkle: Sparkle,
};
const KIND_ICON = { percent: "percent", fixed: "percent", member_price: "diamond", free: "gift", free_pickup: "truck", priority: "lightning",
  member_only: "star", limited: "calendar", custom: "sparkle" };
export const benefitIcon = (b) => BENEFIT_ICONS[b.icon] || BENEFIT_ICONS[KIND_ICON[b.kind]] || Gift;
export const benefitTitle = (b) => (["percent", "fixed", "member_price"].includes(b.kind) ? benefitText(b) : b.label);

/** Credit-card style plan art: green card, Rescigo mark, gold swoosh. */
export const PlanArt = ({ label, className = "", testid }) => {
  const txt = (label || "MEMBER").toUpperCase();
  return (
    <div className={`relative aspect-[1.6/1] rounded-2xl overflow-hidden shadow-[0_12px_28px_-10px_rgba(10,77,49,0.6)] [container-type:inline-size] ${className}`}
      style={{ background: `linear-gradient(135deg, #0B5E3B 0%, ${HC.deep} 55%, #06361F 100%)` }} data-testid={testid}>
      <svg viewBox="0 0 320 200" className="absolute inset-0 w-full h-full" preserveAspectRatio="none" aria-hidden>
        <defs><linearGradient id="hcg" x1="0" x2="1"><stop offset="0" stopColor="#8A6A12" /><stop offset=".5" stopColor="#F4DE97" /><stop offset="1" stopColor="#B8901A" /></linearGradient></defs>
        <path d="M0 175 C 90 150, 190 205, 320 120 L 320 145 C 200 215, 100 175, 0 200 Z" fill="url(#hcg)" opacity=".95" />
        <path d="M40 200 C 140 170, 230 200, 320 160 L 320 200 Z" fill="url(#hcg)" opacity=".45" />
      </svg>
      <div className="absolute left-[7%] top-[10%] flex items-center gap-[2cqw]">
        <img src="/brand/pwa-192.png" alt="" className="w-[11cqw] h-[11cqw] rounded-[2cqw] bg-white/95 p-[0.6cqw]" />
        <span className="text-white font-bold tracking-tight" style={{ fontSize: "7.5cqw" }}>rescigo</span>
      </div>
      <div className="absolute right-[7%] top-[33%] text-right">
        <div className="font-semibold" style={{ color: HC.goldSoft, fontSize: "4.2cqw", letterSpacing: "0.22em" }}>HAPPINESS CLUB</div>
      </div>
      <div className="absolute left-[7%] top-[50%] w-[14cqw] h-[10.5cqw] rounded-[1.6cqw]" style={{ background: "linear-gradient(135deg,#F7E3A1,#C9A227)" }}>
        <div className="absolute inset-[1cqw] border border-[#8A6A12]/40 rounded-sm" />
      </div>
      <div className="absolute right-[7%] left-[26%] top-[49%] text-right font-extrabold leading-none whitespace-nowrap"
        style={{ color: "#F1CB5A", fontSize: `min(10cqw, ${Math.round(100 / Math.max(txt.length, 1) * 0.95 * 10) / 10}cqw)`, letterSpacing: "0.03em" }}>{txt}</div>
    </div>
  );
};
