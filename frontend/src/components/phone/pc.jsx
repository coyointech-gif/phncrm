import React from "react";
import { Crown, PhoneIncoming, PhoneOutgoing, PhoneX, PhoneSlash } from "@phosphor-icons/react";

export const G = { green: "#146C3C", deep: "#0E4F2B", soft: "#E8F3EC", red: "#DC2626", line: "#E3E8E4" };

export const CALL_TYPES = [["general", "General Inquiry"], ["hygiene", "Hygiene"], ["health", "Health"], ["happiness", "Happiness"],
  ["payment", "Payment"], ["complaint", "Complaint"], ["support", "Support"], ["service_request", "Service Request"], ["other", "Other"]];
export const OUTCOMES = [["resolved", "Resolved"], ["spoke", "Spoke to Customer"], ["no_answer", "No Answer"], ["callback", "Callback Required"],
  ["escalated", "Escalated"], ["wrong_number", "Wrong Number"]];
export const PURPOSES = ["Customer Inquiry", "Pickup Schedule", "Service Booking", "Payment Enquiry", "Membership Enquiry", "Complaint", "Other"];
export const label = (list, k) => (list.find((x) => x[0] === k) || [k, k || "—"])[1];

export const OUT_TONE = {
  resolved: "bg-[#E8F5EE] text-[#0E6B43]", spoke: "bg-[#E8F5EE] text-[#0E6B43]", no_answer: "bg-[#FEF4DC] text-[#7A5A11]",
  callback: "bg-[#FEF4DC] text-[#7A5A11]", escalated: "bg-[#FDECEC] text-[#B4141F]", wrong_number: "bg-[#EEF0F4] text-[#5C5A55]",
  missed: "bg-[#FDECEC] text-[#B4141F]",
};
export const TYPE_ICON = { incoming: [PhoneIncoming, G.green], outgoing: [PhoneOutgoing, "#2563EB"], missed: [PhoneX, G.red], rejected: [PhoneSlash, G.red] };

export const dur = (s) => {
  s = Math.max(0, Math.round(s || 0));
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), x = s % 60;
  return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}:${String(x).padStart(2, "0")}`;
};
export const dt = (iso) => (iso ? new Date(iso).toLocaleString("en-IN", { day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" }) : "—");
export const initials = (n) => (n || "?").split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]).join("").toUpperCase();
export const inr = (v) => `₹${Number(v || 0).toLocaleString("en-IN")}`;
export const fmtPhone = (p) => {
  const d = String(p || "").replace(/\D/g, "").slice(-10);
  return d.length === 10 ? `+91 ${d.slice(0, 5)} ${d.slice(5)}` : p || "—";
};

export const Avatar = ({ name, size = 44 }) => (
  <span className="rounded-full grid place-items-center font-bold shrink-0" style={{ width: size, height: size, background: "#F3EBDD", color: "#7A5A2B", fontSize: size * 0.36 }}>{initials(name)}</span>
);

export const MemberBadge = ({ m, testid }) => (m ? (
  <span className="inline-flex items-center gap-1 text-[11px] font-semibold px-2 py-0.5 rounded-md" style={{ background: "#FFF4D6", color: "#8A6A12" }} data-testid={testid}>
    <Crown size={12} weight="fill" />{m.plan || m.plan_snapshot?.name}</span>
) : <span className="text-[11px] font-semibold px-2 py-0.5 rounded-md bg-[#EEF0F4] text-[#5C5A55]" data-testid={testid}>No Membership</span>);

export const Card = ({ title, right, children, className = "", testid }) => (
  <section className={`rounded-2xl border bg-white ${className}`} style={{ borderColor: G.line }} data-testid={testid}>
    {title && <div className="flex items-center gap-2 px-4 pt-4 pb-2"><h3 className="font-heading text-lg text-[#13241B] flex-1">{title}</h3>{right}</div>}
    {children}
  </section>
);

export const inp = "w-full h-10 px-3 rounded-lg border border-[#DCE3DE] bg-white text-sm focus:outline-none focus:border-[#146C3C]";
