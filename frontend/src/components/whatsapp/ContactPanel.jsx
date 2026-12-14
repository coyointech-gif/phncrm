import React from "react";
import { toast } from "sonner";
import { PaperPlaneTilt, LinkSimple } from "@phosphor-icons/react";
import { api, formatApiError } from "../../lib/api";
import { Switch } from "../ui/switch";
import { inr, fmtDate } from "../../pages/crm/whatsapp/WaTabs";

const Row = ({ label, value, testid }) => (
  <div className="flex justify-between gap-3 text-xs py-1"><span className="text-[#8A8780]">{label}</span><span className="text-right font-medium" data-testid={testid}>{value || "—"}</span></div>
);
const Section = ({ title, children }) => (
  <div className="border-t border-[#F0EEE6] pt-3 mt-3"><div className="text-[10px] uppercase tracking-[0.16em] text-[#8A8780] mb-1.5">{title}</div>{children}</div>
);
const SendBtn = ({ onClick, testid }) => (
  <button onClick={onClick} data-testid={testid} className="shrink-0 inline-flex items-center gap-1 text-[11px] px-2 py-1 rounded-full bg-[#E8EEF9] text-[#0B2B66] hover:bg-[#0B2B66] hover:text-white transition-colors"><PaperPlaneTilt size={11}/>Send</button>
);
const Item = ({ children, onSend, testid }) => (
  <div className="flex items-center justify-between gap-2 py-1.5 text-xs">{<div className="min-w-0">{children}</div>}<SendBtn onClick={onSend} testid={testid}/></div>
);

export const ContactPanel = ({ conv, panel, onAction, onLink, onReload }) => {
  const p = panel || {};
  const toggleAuto = async (off) => {
    try { await api.put(`/crm/whatsapp/customers/${p.id}/auto-optout`, { off }); toast.success(off ? "Automatic WhatsApp stopped for this customer" : "Automatic WhatsApp resumed"); onReload(); }
    catch (e) { toast.error(formatApiError(e)); }
  };
  return (
    <div className="h-full overflow-y-auto bg-white border-l border-[#E5E2D9] p-4" data-testid="wa-contact-panel">
      <div className="font-heading text-lg leading-tight" data-testid="wa-panel-name">{conv.name}</div>
      <div className="text-xs text-[#8A8780]">+{conv.phone}</div>
      {(p.kind === "unknown" || p.kind === "lead") && (
        <button onClick={onLink} data-testid="wa-link-contact-btn" className="mt-3 w-full inline-flex items-center justify-center gap-1.5 py-2 rounded-md border border-[#0B2B66] text-[#0B2B66] text-xs hover:bg-[#E8EEF9]"><LinkSimple size={13}/>{p.kind === "lead" ? "Link to customer / partner" : "Link or save as lead"}</button>
      )}
      {p.kind === "lead" && <Section title="CRM lead"><Row label="Status" value={p.status}/><Row label="Notes" value={p.notes}/></Section>}
      {p.kind === "customer" && <>
        <Section title="Customer">
          <Row label="Customer ID" value={p.customer_code} testid="wa-panel-code"/>
          <Row label="MR number" value={p.mr_no} testid="wa-panel-mr"/>
          <Row label="Plan" value={p.plan} testid="wa-panel-plan"/>
          <Row label="Ward" value={p.ward}/><Row label="Health zone" value={p.health_zone}/>
          <Row label="Address" value={p.address}/>
          <Row label="Due amount" value={<span className={p.due_amount > 0 ? "text-[#C8102E]" : ""}>{inr(p.due_amount)} {p.unpaid_count ? `· ${p.unpaid_count} bills` : ""}</span>} testid="wa-panel-due"/>
          <div className="flex items-center justify-between text-xs pt-2">
            <span className="text-[#5C5A55]">Automatic WhatsApp</span>
            <Switch checked={!p.auto_off} onCheckedChange={v => toggleAuto(!v)} data-testid="wa-panel-auto-toggle"/>
          </div>
        </Section>
        <Section title="Recent invoices">
          {(p.invoices || []).length === 0 && <div className="text-xs text-[#8A8780]">None</div>}
          {(p.invoices || []).map(i => <Item key={i.id} testid={`wa-send-invoice-${i.id}`} onSend={() => onAction({ action: "invoice", ref_id: i.id })}>
            <div className="font-medium truncate">{i.invoice_no}</div><div className="text-[#8A8780]">{inr(i.total)} · {i.payment_status}</div></Item>)}
        </Section>
        <Section title="Upcoming pickups">
          {(p.pickups || []).length === 0 && <div className="text-xs text-[#8A8780]">None scheduled</div>}
          {(p.pickups || []).map(s => <Item key={s.id} testid={`wa-send-pickup-${s.id}`} onSend={() => onAction({ action: "pickup", ref_id: s.id })}>
            <div className="font-medium">{s.scheduled_date} {s.scheduled_slot || ""}</div><div className="text-[#8A8780]">{s.request_no} · {s.assigned_staff_name || "Unassigned"}</div></Item>)}
        </Section>
        <Section title="Prescriptions">
          {(p.prescriptions || []).length === 0 && <div className="text-xs text-[#8A8780]">None</div>}
          {(p.prescriptions || []).map(e => <Item key={e.id} testid={`wa-send-rx-${e.id}`} onSend={() => onAction({ action: "rx", ref_id: e.id })}>
            <div className="font-medium">{e.rx_no}</div><div className="text-[#8A8780]">{e.doctor} · {fmtDate(e.at)}</div></Item>)}
        </Section>
        <Section title="Lab reports">
          {(p.lab_reports || []).length === 0 && <div className="text-xs text-[#8A8780]">None</div>}
          {(p.lab_reports || []).map(l => <Item key={l.report_id} testid={`wa-send-lab-${l.report_id}`} onSend={() => onAction({ action: "lab", ref_id: l.booking_id, ref2: l.report_id })}>
            <div className="font-medium">{l.no}</div><div className="text-[#8A8780]">{l.lab} · {fmtDate(l.at)}</div></Item>)}
        </Section>
      </>}
      {p.kind === "partner" && <>
        <Section title="Partner">
          <Row label="Type" value={p.subcategory}/><Row label="Status" value={p.status}/>
          <Row label="Collections" value={p.settlement ? inr(p.settlement.gross) : "—"}/>
          <Row label="Settlement balance" value={p.settlement ? inr(p.settlement.balance) : "—"} testid="wa-panel-settlement"/>
          <button onClick={() => onAction({ action: "statement" })} data-testid="wa-send-statement-btn" className="mt-2 w-full py-2 rounded-md bg-[#0B2B66] text-white text-xs">Send this month's statement PDF</button>
        </Section>
        <Section title="Recent orders">
          {(p.orders || []).length === 0 && <div className="text-xs text-[#8A8780]">None</div>}
          {(p.orders || []).map((o, i) => <Row key={i} label={o.order_no} value={`${inr(o.total)} · ${o.status}`}/>)}
        </Section>
      </>}
    </div>
  );
};
