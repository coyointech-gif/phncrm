import React, { useState } from "react";
import { Check, Clock, FileText, UserPlus, CalendarCheck, Truck, CheckCircle, CurrencyInr, ChatCircle, XCircle, ArrowsClockwise } from "@phosphor-icons/react";

const fmt = (iso) => (iso ? new Date(iso).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : null);
const evTs = (r, types) => (r.events || []).find((e) => types.includes(e.type))?.ts;

export const Card = ({ title, Icon, action, children, testid, className = "" }) => (
  <section className={`bg-white border border-[#ECE9E1] rounded-2xl p-5 animate-in fade-in slide-in-from-bottom-1 duration-300 ${className}`} data-testid={testid}>
    {title && (
      <div className="flex items-center justify-between mb-4">
        <h3 className="font-heading text-lg text-[#0B2B66] flex items-center gap-2">{Icon && <Icon size={20} weight="duotone" className="text-[#E11D2A]" />}{title}</h3>
        {action}
      </div>
    )}
    {children}
  </section>
);

export const KV = ({ k, v, strong }) => (
  <div className="grid grid-cols-[minmax(84px,40%)_1fr] gap-3 py-1.5 text-[15px]">
    <span className="text-[#6B6A66]">{k}</span>
    <span className={`text-[#1A1A1A] break-words ${strong ? "font-semibold" : "font-medium"}`}>{v ?? "—"}</span>
  </div>
);

export const SrStepper = ({ r }) => {
  const cancelled = ["CANCELLED", "REJECTED"].includes(r.status);
  const steps = [
    ["Request created", fmt(r.created_at), true],
    ["Assigned", fmt(evTs(r, ["accepted_by_agent", "reassigned"]) || (r.assigned_staff_name && evTs(r, ["scheduled"]))), !!r.assigned_staff_name],
    ["Scheduled", r.scheduled_date ? `${new Date(`${r.scheduled_date}T00:00:00`).toLocaleDateString("en-IN", { day: "numeric", month: "short" })}${r.scheduled_slot ? `, ${r.scheduled_slot}` : ""}` : null, !!r.scheduled_date || ["SCHEDULED", "IN_PROGRESS", "COMPLETED"].includes(r.status)],
    ["In progress", fmt(r.task?.started_at), ["IN_PROGRESS", "COMPLETED"].includes(r.status)],
    ["Completed", fmt(r.completed_at), r.status === "COMPLETED"],
  ];
  const cur = steps.findIndex((s) => !s[2]);
  return (
    <div className="bg-white border border-[#ECE9E1] rounded-2xl px-6 py-5" data-testid="sr-stepper">
      {cancelled && <div className="mb-3 text-sm font-semibold text-[#B4141F] inline-flex items-center gap-1.5"><XCircle size={16} weight="fill" />This request was {r.status.toLowerCase()}</div>}
      <div className="grid grid-cols-5">
        {steps.map(([label, when, done], i) => {
          const active = i === cur && !cancelled;
          return (
            <div key={label} className="relative flex flex-col items-center text-center" data-testid={`sr-step-${i}`}>
              {i > 0 && <span className={`absolute top-4 right-1/2 w-full h-1 -z-0 ${done || active ? "bg-[#0B2B66]" : "bg-[#E5E2D9]"}`} />}
              <span className={`relative z-10 w-9 h-9 rounded-full grid place-items-center border-2 transition-colors ${done ? "bg-[#0B2B66] border-[#0B2B66] text-white" : active ? "bg-white border-[#E11D2A] text-[#E11D2A] ring-4 ring-[#FDECEC]" : "bg-white border-[#D6D3CB] text-[#B5B2AB]"}`}>
                {done ? <Check size={16} weight="bold" /> : <span className="w-2.5 h-2.5 rounded-full bg-current" />}
              </span>
              <span className={`mt-2 text-[15px] ${done || active ? "font-semibold text-[#1A1A1A]" : "text-[#6B6A66]"}`}>{label}</span>
              <span className={`text-[13px] mt-0.5 ${active && when ? "px-2 py-0.5 rounded-md bg-[#EEF3FB] text-[#0B2B66] font-medium" : "text-[#6B6A66]"}`}>{when || "—"}</span>
            </div>
          );
        })}
      </div>
    </div>
  );
};

const EV = {
  created: ["Request created", FileText, "#0B2B66", "updates"], quoted: ["Quote sent", CurrencyInr, "#8A5A00", "payment"],
  approved: ["Approved", CheckCircle, "#166534", "updates"], scheduled: ["Scheduled", CalendarCheck, "#0B2B66", "assignment"],
  reassigned: ["Reassigned", UserPlus, "#7C3AED", "assignment"], accepted_by_agent: ["Accepted by staff", UserPlus, "#7C3AED", "assignment"],
  rescheduled: ["Rescheduled", ArrowsClockwise, "#D9480F", "assignment"], completed: ["Completed", CheckCircle, "#166534", "updates"],
  cancelled: ["Cancelled", XCircle, "#B4141F", "updates"], whatsapp_auto_sent: ["WhatsApp sent", ChatCircle, "#16A34A", "updates"],
  paid: ["Payment received", CurrencyInr, "#166534", "payment"], started: ["Collection started", Truck, "#7C3AED", "updates"],
};
const evMeta = (t) => EV[t] || [String(t || "update").replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase()), Clock, "#6B6A66", /pay|quote|invoice/.test(t || "") ? "payment" : /assign|schedul/.test(t || "") ? "assignment" : "updates"];

export const SrTimeline = ({ events = [] }) => {
  const [f, setF] = useState("all");
  const list = events.slice().reverse();
  const count = (k) => list.filter((e) => evMeta(e.type)[3] === k).length;
  const shown = f === "all" ? list : list.filter((e) => evMeta(e.type)[3] === f);
  return (
    <Card title="Activity timeline" Icon={Clock} testid="sr-timeline"
      action={<div className="flex gap-1">{[["all", "All", list.length], ["updates", "Updates", count("updates")], ["assignment", "Assignment", count("assignment")], ["payment", "Payment", count("payment")]].map(([k, l, n]) => (
        <button key={k} onClick={() => setF(k)} data-testid={`sr-timeline-${k}`}
          className={`h-8 px-3 rounded-full text-xs font-semibold transition-colors ${f === k ? "bg-[#0B2B66] text-white" : "bg-[#F4F3EF] text-[#4B4A46] hover:bg-[#ECEAE3]"}`}>{l} ({n})</button>))}</div>}>
      <ol className="relative ml-3 border-l-2 border-[#ECE9E1] space-y-4">
        {shown.length === 0 && <li className="pl-5 text-sm text-[#8A8780]">Nothing here yet.</li>}
        {shown.map((ev, i) => {
          const [label, Icon, color] = evMeta(ev.type);
          return (
            <li key={i} className="pl-6 relative" data-testid={`sr-timeline-item-${i}`}>
              <span className="absolute -left-[11px] top-0.5 w-5 h-5 rounded-full bg-white border-2 grid place-items-center" style={{ borderColor: color }}><span className="w-2 h-2 rounded-full" style={{ background: color }} /></span>
              <div className="flex items-start gap-3">
                <Icon size={20} weight="duotone" style={{ color }} className="shrink-0 mt-0.5" />
                <div className="min-w-0">
                  <div className="text-[15px] font-semibold" style={{ color }}>{label}</div>
                  {ev.reason && <div className="text-sm text-[#B4141F]">Reason: {ev.reason}</div>}
                  {ev.amount != null && <div className="text-sm text-[#4B4A46]">₹{ev.amount}</div>}
                  <div className="text-[13px] text-[#6B6A66]">by {ev.actor_name || "System"} · {fmt(ev.ts)}</div>
                </div>
              </div>
            </li>
          );
        })}
      </ol>
    </Card>
  );
};

export const nextActionText = (r) => ({
  NEW: ["Assign staff & vehicle", "This request is waiting to be assigned."],
  QUOTED: ["Waiting for quote approval", "Approve on the customer's behalf or wait for them."],
  APPROVED: ["Schedule the collection", "Pick a date, slot and staff."],
  SCHEDULED: [`Start collection${r.scheduled_date ? ` on ${new Date(`${r.scheduled_date}T00:00:00`).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric", weekday: "short" })}` : ""}`, r.assigned_staff_name ? "Staff assigned. Collection is scheduled." : "Scheduled — staff not assigned yet."],
  IN_PROGRESS: ["Collection in progress", "Mark it completed once the waste is collected."],
  COMPLETED: ["Service completed", "Create the invoice if it isn't billed yet."],
}[r.status] || ["Request closed", "No further action needed."]);

/** Other service requests of the same customer (open ones first). */
export const CustomerOtherSrs = ({ api, customerId, currentId, Link, dmy, StatusPill }) => {
  const [rows, setRows] = useState(null);
  const [all, setAll] = useState(false);
  React.useEffect(() => {
    if (!customerId) return;
    api.get("/service-requests", { params: { customer_id: customerId, prepaid_first: false } })
      .then((r) => setRows((Array.isArray(r.data) ? r.data : r.data?.items || []).filter((x) => x.id !== currentId)))
      .catch(() => setRows([]));
  }, [customerId, currentId]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!rows || rows.length === 0) return null;
  const open = rows.filter((r) => !["COMPLETED", "CANCELLED", "REJECTED", "DELETED"].includes(r.status));
  const list = [...open, ...rows.filter((r) => !open.includes(r))].slice(0, all ? 200 : 12);
  return (
    <Card title={`This customer's other requests (${rows.length})`} Icon={FileText} testid="sr-customer-other-srs"
      action={open.length > 0 && <span className="text-xs font-semibold px-2 py-1 rounded-md bg-[#FFF4D6] text-[#8A5A00]" data-testid="sr-other-open-count">{open.length} open</span>}>
      <div className="divide-y divide-[#F0EEE8]">
        {list.map((r) => (
          <Link key={r.id} to={`/operations/service-requests/${r.id}`} data-testid={`sr-other-${r.id}`}
            className="flex items-center gap-3 py-2.5 hover:bg-[#FAFAF8] -mx-2 px-2 rounded-lg transition-colors">
            <span className="font-mono text-sm font-semibold text-[#0B2B66] w-28 shrink-0">{r.request_no}</span>
            <span className="flex-1 min-w-0 text-sm truncate">{r.package_name || r.service_category}</span>
            <span className="text-sm text-[#5C5A55] w-24 shrink-0">{dmy(r.scheduled_date || r.preferred_date) || "—"}</span>
            <StatusPill r={r} />
          </Link>
        ))}
      </div>
      {rows.length > 12 && (
        <button onClick={() => setAll((v) => !v)} data-testid="sr-other-toggle-all"
          className="mt-2 text-sm font-semibold text-[#0B2B66] hover:underline">{all ? "Show fewer" : `Show all ${rows.length}`}</button>
      )}
    </Card>
  );
};
