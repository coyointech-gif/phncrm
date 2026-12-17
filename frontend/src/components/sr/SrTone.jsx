import React from "react";
import { CalendarCheck, UserPlus, Truck, CheckCircle, XCircle, Clock, Warning, FileText } from "@phosphor-icons/react";

const DONE = ["COMPLETED", "CANCELLED", "REJECTED", "DELETED"];
export const isOverdue = (r) => !DONE.includes(r.status) && (r.is_overdue_response || r.is_overdue_completion);
export const isHigh = (r) => ["HIGH", "URGENT", "EMERGENCY"].includes(r.priority);
export const isPendingAssign = (r) => ["NEW", "QUOTED", "APPROVED"].includes(r.status) && !r.assigned_staff_id;

const STATUS = {
  NEW: { label: "New", cls: "bg-[#FFF4D6] text-[#8A5A00] border-[#F5D48A]", Icon: FileText },
  QUOTED: { label: "Quoted", cls: "bg-[#FFF4D6] text-[#8A5A00] border-[#F5D48A]", Icon: FileText },
  APPROVED: { label: "Approved", cls: "bg-[#E8F1FF] text-[#0B2B66] border-[#BFD3F5]", Icon: CheckCircle },
  SCHEDULED: { label: "Scheduled", cls: "bg-[#E8F1FF] text-[#0B2B66] border-[#BFD3F5]", Icon: CalendarCheck },
  IN_PROGRESS: { label: "In progress", cls: "bg-[#F1EAFE] text-[#5B21B6] border-[#D9C8FB]", Icon: Truck },
  COMPLETED: { label: "Completed", cls: "bg-[#E7F6EC] text-[#166534] border-[#BBE5C8]", Icon: CheckCircle },
  CANCELLED: { label: "Cancelled", cls: "bg-[#F1F0EC] text-[#6B6A66] border-[#DEDCD5]", Icon: XCircle },
  REJECTED: { label: "Rejected", cls: "bg-[#F1F0EC] text-[#6B6A66] border-[#DEDCD5]", Icon: XCircle },
};

/** Row colour by urgency: overdue red, high priority orange, pending amber, scheduled navy, in progress violet, done green/grey. */
export const srTone = (r) => {
  if (isOverdue(r)) return { key: "overdue", row: "border-l-[#E11D2A] bg-[#FFF5F5]" };
  if (DONE.includes(r.status)) return { key: "done", row: r.status === "COMPLETED" ? "border-l-[#22A05B] bg-white" : "border-l-[#C9C6BE] bg-[#FAFAF8]" };
  if (isHigh(r)) return { key: "high", row: "border-l-[#F08A24] bg-[#FFF8F0]" };
  if (isPendingAssign(r)) return { key: "pending", row: "border-l-[#E8B020] bg-[#FFFCF2]" };
  if (r.status === "IN_PROGRESS") return { key: "progress", row: "border-l-[#7C3AED] bg-white" };
  return { key: "scheduled", row: "border-l-[#0B2B66] bg-white" };
};

export const SrStatusPill = ({ r, big = false, testid }) => {
  const pending = isPendingAssign(r) && r.status === "NEW";
  const s = pending ? { label: "Pending assignment", cls: "bg-[#FFF4D6] text-[#8A5A00] border-[#F5D48A]", Icon: UserPlus } : STATUS[r.status] || STATUS.NEW;
  return (
    <span className={`inline-flex items-center gap-1 rounded-md border font-semibold whitespace-nowrap ${big ? "px-3 py-1 text-sm" : "px-2 py-0.5 text-[11px]"} ${s.cls}`} data-testid={testid}>
      <s.Icon size={big ? 15 : 12} weight="bold" />{s.label}
    </span>
  );
};

export const PriorityPill = ({ p, big = false }) => {
  if (!isHigh({ priority: p })) return null;
  return (
    <span className={`inline-flex items-center gap-1 rounded-md border border-[#F5B5B8] bg-[#FDECEC] text-[#B4141F] font-semibold ${big ? "px-3 py-1 text-sm" : "px-2 py-0.5 text-[11px]"}`}>
      <Warning size={big ? 15 : 12} weight="bold" />{p === "URGENT" || p === "EMERGENCY" ? "Urgent" : "High priority"}
    </span>
  );
};

export const OverdueChip = ({ r }) => {
  if (!isOverdue(r)) return null;
  const due = r.is_overdue_completion ? r.completion_due_at : r.response_due_at;
  const days = due ? Math.max(0, Math.floor((Date.now() - new Date(due)) / 86400000)) : 0;
  return <span className="inline-flex items-center gap-1 text-[11px] font-semibold text-[#E11D2A]"><Clock size={12} weight="bold" />Overdue{days ? ` ${days}d` : ""}</span>;
};
