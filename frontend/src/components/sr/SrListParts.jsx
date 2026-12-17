import React from "react";
import { Link } from "react-router-dom";
import {
  CalendarX, Warning, CalendarBlank, UserPlus, CalendarCheck, CheckCircle, User, Phone, MapPin,
  Stack, Eye, Trash, ListBullets, Rows, Truck,
} from "@phosphor-icons/react";
import { PaymentCell } from "../payments/PaymentInfo";
import { DelayChip } from "../ServiceDelay";
import { DueChip } from "../CustomerDue";
import { dmy } from "../../lib/dates";
import { srTone, SrStatusPill, OverdueChip, isOverdue, isHigh, isPendingAssign } from "./SrTone";

const today = () => new Date().toLocaleDateString("en-CA");
const day = (r) => r.scheduled_date || r.preferred_date;
export const SR_TABS = [
  ["all", "All requests", () => true],
  ["overdue", "Overdue", isOverdue],
  ["high", "High priority", (r) => isHigh(r) && !["COMPLETED", "CANCELLED", "REJECTED"].includes(r.status)],
  ["today", "Due today", (r) => day(r) === today() && !["COMPLETED", "CANCELLED", "REJECTED"].includes(r.status)],
  ["pending", "Pending assignment", isPendingAssign],
  ["scheduled", "Scheduled", (r) => r.status === "SCHEDULED"],
  ["progress", "In progress", (r) => r.status === "IN_PROGRESS"],
  ["completed", "Completed", (r) => r.status === "COMPLETED"],
];
export const tabFilter = (k) => (SR_TABS.find((t) => t[0] === k) || SR_TABS[0])[2];

const KPIS = [
  ["overdue", "Overdue", CalendarX, "#E11D2A", "#FFF1F1"],
  ["high", "High priority", Warning, "#D9480F", "#FFF5EC"],
  ["today", "Due today", CalendarBlank, "#0B2B66", "#EEF3FB"],
  ["pending", "Pending assignment", UserPlus, "#8A5A00", "#FFF9E8"],
  ["scheduled", "Scheduled", CalendarCheck, "#0B2B66", "#F2F6FC"],
  ["completedToday", "Completed (today)", CheckCircle, "#166534", "#EEF8F1"],
];

export const SrKpis = ({ items, onPick }) => {
  const c = Object.fromEntries(SR_TABS.map(([k, , f]) => [k, items.filter(f).length]));
  c.completedToday = items.filter((r) => r.status === "COMPLETED" && (r.completed_at || "").slice(0, 10) === today()).length;
  return (
    <div className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-6 gap-3 mb-5" data-testid="sr-kpis">
      {KPIS.map(([k, label, Icon, fg, bg], i) => (
        <button key={k} onClick={() => onPick(k === "completedToday" ? "completed" : k)} data-testid={`sr-kpi-${k}`}
          className="text-left rounded-xl border border-[#ECE9E1] p-4 flex items-center gap-3 hover:-translate-y-0.5 hover:shadow-md transition-[transform,box-shadow] duration-200 animate-in fade-in slide-in-from-bottom-1"
          style={{ background: bg, animationDelay: `${i * 50}ms` }}>
          <span className="w-11 h-11 rounded-lg grid place-items-center bg-white shrink-0" style={{ color: fg }}><Icon size={24} weight="duotone" /></span>
          <span><span className="block text-[13px] text-[#4B4A46] font-medium">{label}</span>
            <span className="block font-heading text-3xl leading-tight" style={{ color: fg }} data-testid={`sr-kpi-${k}-value`}>{c[k]}</span></span>
        </button>
      ))}
    </div>
  );
};

export const SrTabs = ({ items, tab, setTab }) => (
  <div className="flex gap-1 overflow-x-auto border-b border-[#ECE9E1] mb-4" data-testid="sr-tabs">
    {SR_TABS.map(([k, label, f]) => {
      const n = items.filter(f).length;
      const on = tab === k;
      return (
        <button key={k} onClick={() => setTab(k)} data-testid={`sr-tab-${k}`}
          className={`px-4 py-2.5 text-[15px] whitespace-nowrap border-b-2 -mb-px transition-colors ${on ? "border-[#E11D2A] text-[#0B2B66] font-semibold" : "border-transparent text-[#5C5A55] hover:text-[#0B2B66]"}`}>
          {label} <span className={`ml-1 text-xs px-1.5 py-0.5 rounded-md ${k === "overdue" || k === "high" ? "bg-[#FDECEC] text-[#B4141F]" : on ? "bg-[#0B2B66] text-white" : "bg-[#F1F0EC] text-[#4B4A46]"}`}>{n}</span>
        </button>
      );
    })}
  </div>
);

export const ViewToggle = ({ mini, setMini }) => (
  <div className="inline-flex rounded-lg border border-[#E5E2D9] overflow-hidden" data-testid="sr-view-toggle">
    <button onClick={() => setMini(true)} data-testid="sr-view-mini" className={`h-9 px-3 text-sm inline-flex items-center gap-1.5 ${mini ? "bg-[#0B2B66] text-white" : "bg-white text-[#4B4A46]"}`}><ListBullets size={15} />Minimize list</button>
    <button onClick={() => setMini(false)} data-testid="sr-view-full" className={`h-9 px-3 text-sm inline-flex items-center gap-1.5 ${!mini ? "bg-[#0B2B66] text-white" : "bg-white text-[#4B4A46]"}`}><Rows size={15} />Detailed</button>
  </div>
);

const Legend = () => (
  <div className="flex flex-wrap gap-3 text-xs text-[#5C5A55]" data-testid="sr-legend">
    {[["#E11D2A", "Overdue"], ["#F08A24", "High priority"], ["#E8B020", "Pending assignment"], ["#0B2B66", "Scheduled"], ["#7C3AED", "In progress"], ["#22A05B", "Completed"]].map(([c, l]) => (
      <span key={l} className="inline-flex items-center gap-1.5"><span className="w-2.5 h-2.5 rounded-sm" style={{ background: c }} />{l}</span>
    ))}
  </div>
);

const ViewBtn = ({ r }) => (
  <Link to={`/operations/service-requests/${r.id}`} data-testid={`view-${r.id}`}
    className="inline-flex items-center gap-1 h-8 px-3 rounded-md bg-[#0B2B66] text-white text-xs font-semibold hover:bg-[#123A85] transition-colors"><Eye size={13} />View</Link>
);

export const SrMiniList = ({ rows, canDelete, onDelete }) => (
  <div className="space-y-2">
    <Legend />
    <div className="rounded-xl border border-[#ECE9E1] overflow-hidden divide-y divide-[#F0EEE8] bg-white" data-testid="sr-mini-list">
      {rows.length === 0 && <div className="px-6 py-10 text-center text-[#8A8780]">No requests.</div>}
      {rows.map((r) => (
        <div key={r.id} className={`flex items-center gap-3 pl-3 pr-3 py-2.5 border-l-4 text-sm ${srTone(r).row} hover:brightness-[0.98]`} data-testid={`sr-row-${r.id}`}>
          <div className="w-28 shrink-0"><div className="font-mono text-[13px] font-semibold text-[#0B2B66]">{r.request_no}</div><OverdueChip r={r} /></div>
          <div className="flex-1 min-w-0"><div className="font-semibold text-[#1A1A1A] truncate">{r.customer_name}</div>
            <div className="text-xs text-[#6B6A66] truncate">{r.customer_phone} {r.customer_address ? `· ${r.customer_address}` : ""}</div></div>
          <div className="hidden md:block w-32 shrink-0 text-xs"><div className="font-medium">{r.service_category}</div><div className="text-[#6B6A66] truncate">{r.package_name}</div></div>
          <div className="hidden sm:block w-28 shrink-0 text-xs"><div className="font-medium">{dmy(day(r))}</div><div className="text-[#6B6A66]">{r.scheduled_slot || r.preferred_slot || ""}</div></div>
          <div className="hidden lg:block w-32 shrink-0 text-xs truncate">{r.assigned_staff_name || <span className="text-[#8A8780]">Not assigned</span>}</div>
          <div className="w-36 shrink-0"><SrStatusPill r={r} testid={`sr-status-${r.id}`} /></div>
          <ViewBtn r={r} />
          {canDelete && <button onClick={() => onDelete(r)} data-testid={`sr-del-${r.id}`} className="p-1.5 rounded hover:bg-[#FDECEC] text-[#B4141F]" title="Delete"><Trash size={14} /></button>}
        </div>
      ))}
    </div>
  </div>
);

export const SrTable = ({ rows, canDelete, onDelete }) => (
  <div className="space-y-2">
    <Legend />
    <div className="bg-white border border-[#ECE9E1] rounded-xl overflow-x-auto">
      <table className="w-full text-sm" data-testid="sr-table">
        <thead>
          <tr className="bg-[#F7F6F2] text-left text-[12px] font-semibold text-[#4B4A46]">
            {["SR No.", "Customer & location", "Service", "Schedule", "Assignment", "Payment", "Status", ""].map((h) => <th key={h} className="px-4 py-3">{h}</th>)}
          </tr>
        </thead>
        <tbody className="divide-y divide-[#F0EEE8]">
          {rows.length === 0 && <tr><td colSpan={8} className="px-6 py-12 text-center text-[#8A8780]">No requests.</td></tr>}
          {rows.map((r) => (
            <tr key={r.id} className={`border-l-4 ${srTone(r).row}`} data-testid={`sr-row-${r.id}`}>
              <td className="px-4 py-3 align-top"><div className="font-mono font-semibold text-[#0B2B66]">{r.request_no}</div><OverdueChip r={r} /></td>
              <td className="px-4 py-3 align-top min-w-[220px]">
                <div className="font-semibold flex items-center gap-1.5"><User size={14} className="text-[#8A8780]" />{r.customer_name}</div>
                {r.customer_phone && <div className="text-[13px] text-[#4B4A46] flex items-center gap-1.5 mt-0.5"><Phone size={13} className="text-[#8A8780]" />{r.customer_phone}</div>}
                {r.customer_address && <div className="text-xs text-[#6B6A66] flex items-start gap-1.5 mt-0.5"><MapPin size={13} className="text-[#8A8780] mt-0.5 shrink-0" /><span className="line-clamp-1">{r.customer_address}</span></div>}
                <div className="mt-1 flex flex-wrap gap-1"><DelayChip info={r.service_delay} testid={`sr-list-delay-${r.id}`} faded={["COMPLETED", "CANCELLED", "REJECTED"].includes(r.status)} /><DueChip due={r.customer_due} testid={`sr-list-due-${r.id}`} /></div>
              </td>
              <td className="px-4 py-3 align-top"><div className="flex items-center gap-1.5 font-medium"><Stack size={14} className="text-[#8A8780]" />{r.service_category}</div><div className="text-xs text-[#6B6A66] mt-0.5">{r.package_name}</div></td>
              <td className="px-4 py-3 align-top whitespace-nowrap"><div className="flex items-center gap-1.5 font-medium"><CalendarBlank size={14} className="text-[#8A8780]" />{dmy(day(r)) || "—"}</div><div className="text-xs text-[#6B6A66] mt-0.5">{r.scheduled_slot || r.preferred_slot || ""}</div></td>
              <td className="px-4 py-3 align-top">{r.assigned_staff_name
                ? <><div className="flex items-center gap-1.5 font-medium"><User size={14} className="text-[#8A8780]" />{r.assigned_staff_name}</div>{r.vehicle_no && <div className="text-xs text-[#6B6A66] flex items-center gap-1.5 mt-0.5"><Truck size={13} />{r.vehicle_no}</div>}</>
                : <span className="text-[#8A8780]">Not assigned</span>}</td>
              <td className="px-4 py-3 align-top">{r.payable_total != null && <div className="font-semibold">₹{Number(r.payable_total).toFixed(2)}</div>}<PaymentCell payment={r.payment} testid={`sr-payment-${r.id}`} /></td>
              <td className="px-4 py-3 align-top"><SrStatusPill r={r} testid={`sr-status-${r.id}`} /></td>
              <td className="px-4 py-3 align-top text-right whitespace-nowrap"><ViewBtn r={r} />
                {canDelete && <button onClick={() => onDelete(r)} data-testid={`sr-del-${r.id}`} className="ml-1 p-1.5 rounded hover:bg-[#FDECEC] text-[#B4141F] align-middle" title="Delete"><Trash size={14} /></button>}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  </div>
);
