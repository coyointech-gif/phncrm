import React from "react";
import {
  CalendarCheck, UserCircleCheck, CreditCard, Wallet, Receipt, Truck, Bell,
} from "@phosphor-icons/react";

export const ALERT_META = {
  booking:  { icon: CalendarCheck,   tone: "bg-[#FFF1F2] text-[#E11D2E]" },
  schedule: { icon: CalendarCheck,   tone: "bg-[#EFF6FF] text-[#2563EB]" },
  partner:  { icon: Truck,           tone: "bg-[#ECFDF5] text-[#059669]" },
  payment:  { icon: CreditCard,      tone: "bg-[#F5F3FF] text-[#7C3AED]" },
  wallet:   { icon: Wallet,          tone: "bg-[#FFF7ED] text-[#EA580C]" },
  invoice:  { icon: Receipt,         tone: "bg-[#FEF3C7] text-[#B45309]" },
  default:  { icon: Bell,            tone: "bg-[#F3F4F6] text-[#374151]" },
};
export const metaOf = (a) => ALERT_META[a?.category] || (a?.event === "partner_assigned" ? { icon: UserCircleCheck, tone: ALERT_META.partner.tone } : ALERT_META.default);

export const timeAgo = (iso) => {
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  return new Date(iso).toLocaleString("en-IN", { day: "2-digit", month: "short", hour: "numeric", minute: "2-digit" });
};

export const AlertIcon = ({ a, size = 20 }) => {
  const m = metaOf(a);
  const I = m.icon;
  return <span className={`w-11 h-11 rounded-2xl grid place-items-center shrink-0 ${m.tone}`}><I size={size} weight="duotone"/></span>;
};
