import React from "react";
import { Crown } from "@phosphor-icons/react";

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
