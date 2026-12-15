import React, { useEffect, useState } from "react";
import { NavLink } from "react-router-dom";
import { api } from "../../../lib/api";
import { useAuth } from "../../../lib/auth";

export const IS_SUPER = (u) => u?.role === "superadmin";
export const usable = (t) => !t.status || t.status === "APPROVED";

const TABS = [
  { to: "/crm/whatsapp", label: "Inbox", end: true },
  { to: "/crm/whatsapp/broadcasts", label: "Broadcasts" },
  { to: "/crm/whatsapp/dashboard", label: "Dashboard" },
  { to: "/crm/whatsapp/auto", label: "Auto messages", superOnly: true },
  { to: "/crm/whatsapp/settings", label: "Settings", superOnly: true },
];

export default function WaTabs() {
  const { user } = useAuth();
  const [pending, setPending] = useState(0);
  useEffect(() => {
    if (!IS_SUPER(user)) return;
    api.get("/crm/whatsapp/dashboard").then(r => setPending(r.data?.pending_broadcasts || 0)).catch(() => {});
  }, [user]);
  return (
    <div className="flex gap-1 border-b border-[#E5E2D9] mb-5 overflow-x-auto" data-testid="wa-tabs">
      {TABS.filter(t => !t.superOnly || IS_SUPER(user)).map(t => (
        <NavLink key={t.to} to={t.to} end={t.end}
          data-testid={`wa-tab-${t.label.toLowerCase().replace(/\s+/g, "-")}`}
          className={({ isActive }) => `px-4 py-2.5 text-sm whitespace-nowrap border-b-2 -mb-px transition-colors ${isActive ? "border-[#0B2B66] text-[#0B2B66] font-semibold" : "border-transparent text-[#5C5A55] hover:text-[#1A1A1A]"}`}>
          {t.label}
          {t.label === "Broadcasts" && pending > 0 && (
            <span data-testid="wa-pending-badge" className="ml-1.5 inline-flex items-center justify-center min-w-[18px] h-[18px] px-1 rounded-full bg-[#C8102E] text-white text-[10px] font-bold">{pending}</span>
          )}
        </NavLink>
      ))}
    </div>
  );
}

export const fmtTime = (iso) => iso ? new Date(iso).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" }) : "";
export const fmtDate = (iso) => iso ? new Date(iso).toLocaleString("en-IN", { day: "2-digit", month: "short", hour: "numeric", minute: "2-digit" }) : "—";
export const inr = (n) => `₹${Number(n || 0).toLocaleString("en-IN", { maximumFractionDigits: 2 })}`;

export const STATUS_TONE = {
  sent: "bg-[#E8EEF9] text-[#0B2B66]", delivered: "bg-[#E8EEF9] text-[#0B2B66]", read: "bg-[#DCEFD6] text-[#2D5A27]",
  failed: "bg-[#FBE3E3] text-[#A1121F]", skipped: "bg-[#EEEBE2] text-[#5C5A55]", queued: "bg-[#F9E4B7] text-[#7A5A11]",
  pending_approval: "bg-[#F9E4B7] text-[#7A5A11]", pending: "bg-[#F9E4B7] text-[#7A5A11]", in_appeal: "bg-[#F9E4B7] text-[#7A5A11]",
  approved_tpl: "", paused: "bg-[#EEEBE2] text-[#5C5A55]", disabled: "bg-[#FBE3E3] text-[#A1121F]", approved: "bg-[#E8EEF9] text-[#0B2B66]", scheduled: "bg-[#E8EEF9] text-[#0B2B66]",
  sending: "bg-[#E8EEF9] text-[#0B2B66]", rejected: "bg-[#FBE3E3] text-[#A1121F]", cancelled: "bg-[#EEEBE2] text-[#5C5A55]",
};

export const Pill = ({ status, testid }) => (
  <span data-testid={testid} className={`inline-flex px-2 py-0.5 rounded-full text-[10px] uppercase tracking-wider font-semibold ${STATUS_TONE[status] || "bg-[#EEEBE2] text-[#5C5A55]"}`}>
    {String(status || "").replace(/_/g, " ")}
  </span>
);
