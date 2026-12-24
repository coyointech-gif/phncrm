import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Phone, Envelope, MapPin, Buildings, ShieldCheck, Crown, Truck, ArrowSquareOut, CheckCircle, Warning, Receipt, Ticket, ChatCircleText, WhatsappLogo, Wrench } from "@phosphor-icons/react";
import { api } from "../../lib/api";
import { Card, Avatar, G, fmtPhone, inr, dt } from "./pc";

const d = (s) => (s ? new Date(s).toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric" }) : "—");
const Stat = ({ icon: I, label, value, tone, testid }) => (
  <div className="rounded-xl border p-3 flex items-center gap-2.5" style={{ borderColor: G.line }} data-testid={testid}>
    <I size={22} style={{ color: tone }} /><div><div className="text-xs text-[#5C5A55]">{label}</div><div className="font-bold" style={{ color: tone }}>{value}</div></div>
  </div>
);
const Act = ({ to, href, icon: I, label, testid }) => {
  const cls = "h-9 px-3 rounded-lg border text-xs font-semibold inline-flex items-center gap-1.5 hover:bg-[#F6FAF7]";
  const inner = <><I size={14} style={{ color: G.green }} />{label}</>;
  return to ? <Link to={to} className={cls} style={{ borderColor: "#BFE0CB" }} data-testid={testid}>{inner}</Link>
    : <a href={href} target="_blank" rel="noreferrer" className={cls} style={{ borderColor: "#BFE0CB" }} data-testid={testid}>{inner}</a>;
};

/** Customer 360 quick profile for the call being handled. */
export default function QuickProfile({ customerId, refreshKey }) {
  const [p, setP] = useState(null);
  useEffect(() => {
    setP(null);
    if (customerId) api.get(`/crm/phone/customer/${customerId}/quick`).then((r) => setP(r.data)).catch(() => setP(false));
  }, [customerId, refreshKey]);
  if (!customerId) return (
    <Card title="Customer 360 – Quick Profile" testid="pc-quick" className="min-h-[420px]">
      <div className="p-10 text-center text-[#6B6A66]" data-testid="pc-quick-empty">Pick a customer on the left to see their profile.</div></Card>);
  if (!p) return <Card title="Customer 360 – Quick Profile" testid="pc-quick"><div className="p-10 text-center text-[#8A8780]">{p === false ? "Couldn't load profile." : "Loading…"}</div></Card>;
  const c = p.customer, m = p.membership;
  const ph = (c.phone || "").replace(/\D/g, "").slice(-10);
  return (
    <Card title="Customer 360 – Quick Profile" testid="pc-quick"
      right={<Link to={`/customers/${c.id}`} className="h-9 px-3 rounded-lg border text-sm font-semibold inline-flex items-center gap-1.5" style={{ borderColor: "#BFE0CB", color: G.deep }} data-testid="pc-open-profile"><ArrowSquareOut size={15} />Open Full Customer Profile</Link>}>
      <div className="px-4 pb-4 space-y-4">
        <div className="flex gap-4">
          <Avatar name={c.name} size={56} />
          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-2 flex-wrap"><span className="font-heading text-2xl text-[#13241B]" data-testid="pc-quick-name">{c.name}</span>
              <span className="text-xs font-semibold px-2 py-0.5 rounded bg-[#E8F5EE] text-[#0E6B43]">{c.status === "approved" ? "Active" : (c.status || "").replace(/_/g, " ")}</span></div>
            <div className="text-sm text-[#3A3936]">{c.customer_code} | Registered Customer{c.customer_type ? ` | ${c.customer_type.replace(/_/g, " ")}` : ""}</div>
            <div className="grid sm:grid-cols-2 gap-x-4 gap-y-1 mt-2 text-sm text-[#3A3936]">
              <span><Phone size={14} className="inline mr-1" />{fmtPhone(c.phone)}</span>
              {c.alternate_phone && <span><Phone size={14} className="inline mr-1" />{fmtPhone(c.alternate_phone)}</span>}
              {c.email && <span className="truncate"><Envelope size={14} className="inline mr-1" />{c.email}</span>}
              <span className="sm:col-span-2 truncate"><MapPin size={14} className="inline mr-1" />{[c.house_name, c.address].filter(Boolean).join(", ") || "—"}</span>
              <span><Buildings size={14} className="inline mr-1" />Ward: {c.ward_name || "—"}</span>
              <span><ShieldCheck size={14} className="inline mr-1" />Health Zone: {c.zone_name || "—"}</span>
            </div>
          </div>
        </div>
        <div className="grid sm:grid-cols-2 gap-3">
          <div className="rounded-xl border p-3 flex gap-3" style={{ borderColor: G.line }} data-testid="pc-quick-membership">
            <Crown size={26} weight="fill" style={{ color: "#C9A227" }} />
            <div className="text-sm"><div className="font-semibold">Membership</div>
              {m ? <><div className="font-semibold" style={{ color: "#8A6A12" }}>{m.plan_snapshot?.name} <span className="ml-1 text-[11px] px-1.5 py-0.5 rounded bg-[#E8F5EE] text-[#0E6B43]">{m.status}</span></div>
                <div className="text-xs text-[#5C5A55]">Valid till {d(m.expiry_at)}</div></> : <div className="text-[#6B6A66]">No membership</div>}</div>
          </div>
          <div className="rounded-xl border p-3 flex gap-3" style={{ borderColor: G.line }} data-testid="pc-quick-plan">
            <Truck size={26} style={{ color: G.green }} />
            <div className="text-sm"><div className="font-semibold">Service Plan</div><div className="text-[#3A3936]">{c.package_name || "No package assigned"}</div>
              <div className="text-xs text-[#5C5A55]">Last: {d(p.last_service?.scheduled_date)} · Next: {d(p.next_pickup?.scheduled_date)}</div></div>
          </div>
        </div>
        <div className="grid grid-cols-2 xl:grid-cols-4 gap-2">
          <Stat icon={Wrench} label="Service Requests" value={`${p.sr_counts.pending} Pending`} tone="#2563EB" testid="pc-quick-sr" />
          <Stat icon={CheckCircle} label="Completed" value={p.sr_counts.completed} tone={G.green} testid="pc-quick-completed" />
          <Stat icon={Ticket} label="Open Tickets" value={p.pending_tickets.length} tone={p.pending_tickets.length ? G.red : "#5C5A55"} testid="pc-quick-tickets" />
          <Stat icon={p.outstanding > 0 ? Warning : Receipt} label="Outstanding" value={inr(p.outstanding)} tone={p.outstanding > 0 ? G.red : G.green} testid="pc-quick-due" />
        </div>
        <div>
          <div className="font-semibold text-sm mb-1">Recent Interactions</div>
          <div className="divide-y text-sm" data-testid="pc-quick-recent">
            {[...p.recent_calls.map((x) => ({ k: `c${x.id}`, t: "Call", tx: x.notes || (x.call_type ? `Call – ${x.call_type.replace(/_/g, " ")}` : `${x.type === "outgoing" ? "Outgoing" : ["missed", "rejected"].includes(x.type) ? "Missed" : "Incoming"} call`), at: x.started_at })),
              ...p.pending_tickets.map((x) => ({ k: `t${x.id}`, t: "Ticket", tx: `${x.ticket_no || ""} – ${x.subject || ""}`, at: x.created_at })),
              ...p.recent_requests.map((x) => ({ k: `s${x.id}`, t: "Service", tx: `${x.request_no} – ${x.service_type || ""} (${(x.status || "").toLowerCase()})`, at: x.scheduled_date }))]
              .sort((a, b) => ((a.at || "") < (b.at || "") ? 1 : -1)).slice(0, 4).map((x) => (
                <div key={x.k} className="py-1.5 flex gap-2 items-center"><span className="flex-1 min-w-0"><span className="block truncate">{x.tx}</span><span className="text-xs text-[#6B6A66]">{dt(x.at)}</span></span>
                  <span className="text-[11px] font-semibold px-2 py-0.5 rounded bg-[#F2F4F3]">{x.t}</span></div>))}
            {!p.recent_calls.length && !p.pending_tickets.length && !p.recent_requests.length && <div className="py-2 text-[#8A8780]">No recent interactions.</div>}
          </div>
        </div>
        <div className="flex flex-wrap gap-1.5" data-testid="pc-quick-actions">
          <Act to={`/operations/service-requests/new?customer_id=${c.id}`} icon={Truck} label="Create Service Request" testid="pc-act-sr" />
          <Act to={`/crm/tickets?new_phone=${encodeURIComponent(c.phone || "")}`} icon={Ticket} label="Create Ticket" testid="pc-act-ticket" />
          <Act to={`/crm/chats?start=${c.id}`} icon={ChatCircleText} label="Start Chat" testid="pc-act-chat" />
          <Act href={`https://wa.me/91${ph}`} icon={WhatsappLogo} label="WhatsApp" testid="pc-act-wa" />
          <Act to={`/customers/${c.id}`} icon={Receipt} label="View Payment History" testid="pc-act-payments" />
        </div>
      </div>
    </Card>
  );
}
