import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  User, Phone, Envelope, MapPin, PencilSimple, WhatsappLogo, ChatCircleText, Ticket, Truck, CurrencyInr,
  Receipt, Leaf, Crown, Warning, CheckCircle, Clock, XCircle, CalendarBlank, Buildings, ShieldCheck, CaretRight,
} from "@phosphor-icons/react";
import { api } from "../../lib/api";

const NAVY = "#0B2B66";
const RED = "#DC2626";
const STATUS = {
  approved: ["Active", "bg-[#E8F5EE] text-[#0E6B43]", CheckCircle],
  pending: ["Pending verification", "bg-[#FEF4DC] text-[#7A5A11]", Clock],
  pending_verification: ["Pending verification", "bg-[#FEF4DC] text-[#7A5A11]", Clock],
  rejected: ["Rejected", "bg-[#FDECEC] text-[#B4141F]", XCircle],
};
const d = (v) => (v ? new Date(v).toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric" }) : "—");
const inr = (v) => `₹${Number(v || 0).toLocaleString("en-IN")}`;

const Fact = ({ icon: I, label, value, testid }) => (
  <div className="flex items-start gap-3 min-w-0" data-testid={testid}>
    <span className="w-10 h-10 rounded-xl bg-[#EEF2FA] grid place-items-center shrink-0" style={{ color: NAVY }}><I size={19} weight="duotone" /></span>
    <div className="min-w-0"><div className="text-xs text-[#6B6A66]">{label}</div><div className="text-[15px] font-semibold text-[#1A1A1A] truncate">{value || "—"}</div></div>
  </div>
);

const Act = ({ to, href, onClick, icon: I, label, tone = NAVY, testid }) => {
  const cls = "h-11 px-4 rounded-xl border border-[#E3E6EE] bg-white text-sm font-semibold inline-flex items-center gap-2 hover:bg-[#F6F8FC] transition-colors";
  const inner = <><I size={17} weight="duotone" style={{ color: tone }} />{label}</>;
  if (to) return <Link to={to} className={cls} data-testid={testid}>{inner}</Link>;
  if (href) return <a href={href} className={cls} data-testid={testid} target={href.startsWith("http") ? "_blank" : undefined} rel="noreferrer">{inner}</a>;
  return <button onClick={onClick} className={cls} data-testid={testid}>{inner}</button>;
};

const Stat = ({ icon: I, label, value, sub, tone, testid }) => (
  <div className="rounded-2xl border border-[#E3E6EE] bg-white p-5" data-testid={testid}>
    <div className="flex items-center gap-3"><span className="w-11 h-11 rounded-xl grid place-items-center" style={{ background: `${tone}14`, color: tone }}><I size={22} weight="duotone" /></span>
      <div className="text-sm text-[#5C5A55]">{label}</div></div>
    <div className="font-heading text-3xl mt-3" style={{ color: tone }}>{value}</div>
    <div className="text-xs text-[#6B6A66] mt-1">{sub}</div>
  </div>
);

/** Customer Details header: identity, quick facts, actions and headline stats. */
export const CustomerHero = ({ c, data, onEdit, onPay }) => {
  const [lbl, cls, SIcon] = STATUS[c.status] || STATUS.pending;
  const phone = (c.phone || "").replace(/\D/g, "");
  const counts = data.services?.counts || {};
  return (
    <div className="space-y-5 mb-6" data-testid="customer-hero">
      <div className="rounded-2xl border border-[#E3E6EE] bg-white p-6">
        <div className="flex flex-wrap items-start gap-5">
          <div className="w-20 h-20 rounded-2xl grid place-items-center shrink-0" style={{ background: "#EEF2FA" }}><User size={38} color={NAVY} weight="fill" /></div>
          <div className="flex-1 min-w-[240px]">
            <div className="flex flex-wrap items-center gap-3">
              <h2 className="font-heading text-3xl text-[#0B1B3A]" data-testid="cd-name">{c.name}</h2>
              <span className={`inline-flex items-center gap-1 px-3 py-1 rounded-full text-xs font-semibold ${cls}`} data-testid="cd-status"><SIcon size={13} weight="fill" />{lbl}</span>
            </div>
            <div className="flex flex-wrap gap-x-5 gap-y-1 mt-2 text-[15px] text-[#3A3936]">
              {c.customer_code && <span className="font-mono text-sm" style={{ color: RED }} data-testid="cd-code">{c.customer_code}</span>}
              <span className="inline-flex items-center gap-1.5"><Phone size={15} />{c.phone}</span>
              {c.email && <span className="inline-flex items-center gap-1.5"><Envelope size={15} />{c.email}</span>}
              <span className="inline-flex items-center gap-1.5 min-w-0"><MapPin size={15} /><span className="truncate max-w-[420px]">{[c.house_no, c.house_name, c.landmark, c.address].filter(Boolean).join(", ") || "—"}</span></span>
            </div>
          </div>
        </div>
        <div className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-6 gap-4 mt-6 pt-5 border-t border-[#EEF0F4]">
          <Fact icon={User} label="Customer type" value={(c.customer_type || "").replace(/_/g, " ")} testid="cd-fact-type" />
          <Fact icon={CalendarBlank} label="Registered on" value={d(c.registered_at || c.created_at)} testid="cd-fact-registered" />
          <Fact icon={Buildings} label="Ward" value={c.ward_name} testid="cd-ward-line" />
          <Fact icon={Buildings} label="LSGD" value={c.lsgd_name} testid="cd-lsgd-line" />
          <Fact icon={ShieldCheck} label="Health zone" value={c.zone_name} testid="cd-fact-zone" />
          <Fact icon={Truck} label="Service status" value={c.service_status || (c.status === "approved" ? "Active" : lbl)} testid="cd-fact-service" />
        </div>
      </div>
      <div className="flex flex-wrap gap-2" data-testid="cd-actions">
        <Act onClick={onEdit} icon={PencilSimple} label="Edit" testid="btn-edit-customer" />
        <Act href={`tel:${c.phone}`} icon={Phone} label="Call" testid="btn-call-customer" />
        <Act href={`https://wa.me/${phone.length === 10 ? "91" + phone : phone}`} icon={WhatsappLogo} label="WhatsApp" tone="#128C7E" testid="btn-wa-customer" />
        <Act to={`/crm/chats?start=${c.id}`} icon={ChatCircleText} label="Message" tone={RED} testid="btn-message-customer" />
        <Act to={`/crm/tickets?new_phone=${encodeURIComponent(c.phone || "")}`} icon={Ticket} label="Create ticket" testid="btn-ticket-customer" />
        <Act to={`/operations/service-requests/new?customer_id=${c.id}`} icon={Truck} label="Create service request" testid="btn-sr-customer" />
        <Act onClick={onPay} icon={CurrencyInr} label="Collect payment" tone="#0E6B43" testid="btn-pay-customer" />
      </div>
      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
        <Stat icon={Receipt} label="Total paid" value={inr(data.payments?.total_paid)} sub={`${data.payments?.paid_count || 0} invoices paid`} tone="#0E6B43" testid="cd-stat-paid" />
        <Stat icon={Warning} label="Outstanding dues" value={inr(data.payments?.total_due)} sub={`${data.payments?.unpaid_count || 0} unpaid`} tone={data.payments?.total_due > 0 ? RED : "#5C5A55"} testid="cd-stat-due" />
        <Stat icon={Truck} label="Service activity" value={counts.completed || 0} sub={`${counts.pending || 0} pending · ${counts.missed || 0} missed`} tone={NAVY} testid="cd-stat-services" />
        <Stat icon={Leaf} label="Waste collected" value={`${data.waste?.total_kg || 0} kg`} sub={`${data.waste?.total_co2_kg || 0} kg CO₂ saved`} tone="#2D5A27" testid="cd-stat-waste" />
      </div>
    </div>
  );
};

const Alert = ({ icon: I, tone, title, sub, onClick, testid }) => (
  <button onClick={onClick} className="w-full text-left rounded-xl border p-3 flex items-center gap-3 hover:bg-[#FAFBFD]" style={{ borderColor: `${tone}33` }} data-testid={testid}>
    <span className="w-10 h-10 rounded-lg grid place-items-center shrink-0" style={{ background: `${tone}14`, color: tone }}><I size={19} weight="duotone" /></span>
    <span className="flex-1 min-w-0"><span className="block text-sm font-semibold text-[#1A1A1A]">{title}</span><span className="block text-xs text-[#6B6A66] truncate">{sub}</span></span>
    <CaretRight size={14} className="text-[#8A8780]" />
  </button>
);

/** Right-rail action centre: what needs attention for this customer right now. */
export const ActionCentre = ({ c, data, setTab, children }) => {
  const [mem, setMem] = useState(null);
  useEffect(() => {
    const f = () => api.get(`/membership/customers/${c.id}`).then((r) => setMem(r.data.live)).catch(() => {});
    f(); window.addEventListener("hc-membership-changed", f);
    return () => window.removeEventListener("hc-membership-changed", f);
  }, [c.id]);
  const due = data.payments?.total_due || 0;
  const pend = data.services?.counts?.pending || 0;
  const openT = (data.complaints || []).filter((t) => !["closed", "resolved"].includes((t.status || "").toLowerCase())).length;
  const days = mem?.expiry_at ? Math.ceil((new Date(mem.expiry_at) - new Date()) / 86400000) : null;
  return (
    <aside className="space-y-4" data-testid="cd-action-centre">
      <div className="rounded-2xl border border-[#E3E6EE] bg-white p-5 space-y-3">
        <div className="font-heading text-lg text-[#0B1B3A]">Customer action centre</div>
        {due > 0 && <Alert icon={Warning} tone={RED} title={`Outstanding ${inr(due)}`} sub={`${data.payments.unpaid_count} unpaid invoice(s)`} onClick={() => setTab("payments")} testid="ac-due" />}
        <Alert icon={Crown} tone="#B8901A" title={mem ? `${mem.plan_snapshot?.name} · ${mem.status}` : "No membership"}
          sub={mem ? (days != null ? (days >= 0 ? `Renews / expires in ${days} day(s)` : "Expired") : "") : "Offer a Happiness Club plan"} onClick={() => setTab("membership")} testid="ac-membership" />
        {pend > 0 && <Alert icon={Truck} tone={NAVY} title={`${pend} pending service request(s)`} sub="Review service history" onClick={() => setTab("services")} testid="ac-sr" />}
        {openT > 0 && <Alert icon={Ticket} tone="#C2410C" title={`${openT} open complaint(s)`} sub="Resolve customer issues" onClick={() => setTab("complaints")} testid="ac-complaints" />}
        {due <= 0 && !pend && !openT && <div className="text-sm text-[#0E6B43] flex items-center gap-2" data-testid="ac-clear"><CheckCircle size={16} weight="fill" />Nothing pending — all clear.</div>}
      </div>
      {children}
    </aside>
  );
};
