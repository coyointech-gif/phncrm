import React, { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { toast } from "sonner";
import { Plus, Check, X } from "@phosphor-icons/react";
import AppShell from "../../../components/layout/AppShell";
import { api, formatApiError } from "../../../lib/api";
import { useAuth } from "../../../lib/auth";
import WaTabs, { IS_SUPER, Pill, fmtDate } from "./WaTabs";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "../../../components/ui/dialog";

const RejectDialog = ({ id, onClose, onDone }) => {
  const [reason, setReason] = useState("");
  const go = async () => {
    try { await api.post(`/crm/whatsapp/broadcasts/${id}/reject`, { reason }); toast.success("Broadcast rejected"); onDone(); onClose(); }
    catch (e) { toast.error(formatApiError(e)); }
  };
  return (
    <Dialog open={!!id} onOpenChange={v => !v && onClose()}>
      <DialogContent className="max-w-md" data-testid="wa-reject-dialog">
        <DialogHeader><DialogTitle>Reject broadcast</DialogTitle></DialogHeader>
        <textarea value={reason} onChange={e => setReason(e.target.value)} rows={3} placeholder="Reason (shown to the creator)" data-testid="wa-reject-reason" className="w-full border border-[#E5E2D9] rounded-md px-3 py-2 text-sm"/>
        <button disabled={reason.trim().length < 2} onClick={go} data-testid="wa-reject-confirm-btn" className="w-full py-2.5 rounded-md bg-[#C8102E] text-white text-sm disabled:opacity-50">Reject</button>
      </DialogContent>
    </Dialog>
  );
};

export function useApproval(reload) {
  const [rejectId, setRejectId] = useState(null);
  const approve = async (id) => {
    try { const r = await api.post(`/crm/whatsapp/broadcasts/${id}/approve`); toast.success(r.data.status === "scheduled" ? "Approved — it will go out at the scheduled time" : "Approved — sending now"); reload(); }
    catch (e) { toast.error(formatApiError(e)); }
  };
  const dialog = <RejectDialog id={rejectId} onClose={() => setRejectId(null)} onDone={reload}/>;
  return { approve, reject: setRejectId, dialog };
}

export default function WaBroadcasts() {
  const { user } = useAuth();
  const nav = useNavigate();
  const [rows, setRows] = useState([]);
  const load = () => api.get("/crm/whatsapp/broadcasts").then(r => setRows(r.data || [])).catch(e => toast.error(formatApiError(e)));
  useEffect(() => { load(); const iv = setInterval(load, 10000); return () => clearInterval(iv); }, []);
  const { approve, reject, dialog } = useApproval(load);
  return (
    <AppShell title="WhatsApp CRM" subtitle="Broadcasts to filtered customers or partners">
      <WaTabs/>
      <div className="flex justify-end mb-3">
        <Link to="/crm/whatsapp/broadcasts/new" data-testid="wa-new-broadcast-btn" className="inline-flex items-center gap-1.5 px-4 py-2 rounded-full bg-[#0B2B66] text-white text-sm hover:bg-[#08214F] transition-colors"><Plus size={14}/>New broadcast</Link>
      </div>
      <div className="bg-white border border-[#E5E2D9] rounded-lg overflow-x-auto" data-testid="wa-broadcast-list">
        <table className="w-full text-sm">
          <thead className="bg-[#F7F6F2] text-[11px] uppercase tracking-wider text-[#8A8780]">
            <tr><th className="text-left p-3">Broadcast</th><th className="text-left p-3">Template</th><th className="text-left p-3">Audience</th><th className="text-left p-3">Status</th><th className="text-left p-3">Created</th><th className="p-3"/></tr>
          </thead>
          <tbody>
            {rows.length === 0 && <tr><td colSpan={6} className="p-8 text-center text-[#8A8780]" data-testid="wa-broadcast-empty">No broadcasts yet.</td></tr>}
            {rows.map(b => (
              <tr key={b.id} className="border-t border-[#F0EEE6] hover:bg-[#F7F6F2] cursor-pointer" onClick={() => nav(`/crm/whatsapp/broadcasts/${b.id}`)} data-testid={`wa-broadcast-row-${b.id}`}>
                <td className="p-3 font-medium">{b.name}{b.reject_reason && <div className="text-[11px] text-[#A1121F]">Rejected: {b.reject_reason}</div>}</td>
                <td className="p-3 text-xs">{b.template_name}</td>
                <td className="p-3 text-xs">{b.audience?.kind} · ~{b.estimated}</td>
                <td className="p-3"><Pill status={b.status} testid={`wa-broadcast-status-${b.id}`}/>{b.schedule_at && <div className="text-[10px] text-[#8A8780] mt-0.5">{fmtDate(b.schedule_at)}</div>}</td>
                <td className="p-3 text-xs text-[#5C5A55]">{b.created_by_name}<div className="text-[10px] text-[#8A8780]">{fmtDate(b.created_at)}</div></td>
                <td className="p-3 text-right whitespace-nowrap" onClick={e => e.stopPropagation()}>
                  {IS_SUPER(user) && b.status === "pending_approval" && <>
                    <button onClick={() => approve(b.id)} data-testid={`wa-approve-${b.id}`} className="inline-flex items-center gap-1 text-xs px-3 py-1.5 rounded-full bg-[#2D5A27] text-white mr-1"><Check size={12}/>Approve</button>
                    <button onClick={() => reject(b.id)} data-testid={`wa-reject-${b.id}`} className="inline-flex items-center gap-1 text-xs px-3 py-1.5 rounded-full border border-[#C8102E] text-[#C8102E]"><X size={12}/>Reject</button>
                  </>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {dialog}
    </AppShell>
  );
}

const Stat = ({ label, value, testid }) => (
  <div className="bg-white border border-[#E5E2D9] rounded-lg p-4"><div className="text-[11px] uppercase tracking-wider text-[#8A8780]">{label}</div><div className="font-heading text-3xl mt-1" data-testid={testid}>{value}</div></div>
);

export function WaBroadcastDetail() {
  const { id } = useParams();
  const { user } = useAuth();
  const [b, setB] = useState(null);
  const load = () => api.get(`/crm/whatsapp/broadcasts/${id}`).then(r => setB(r.data)).catch(e => toast.error(formatApiError(e)));
  useEffect(() => { load(); const iv = setInterval(load, 8000); return () => clearInterval(iv); }, [id]); // eslint-disable-line react-hooks/exhaustive-deps
  const { approve, reject, dialog } = useApproval(load);
  const cancel = async () => { try { await api.post(`/crm/whatsapp/broadcasts/${id}/cancel`); toast.success("Cancelled"); load(); } catch (e) { toast.error(formatApiError(e)); } };
  if (!b) return <AppShell title="WhatsApp CRM"><WaTabs/><div className="text-sm text-[#8A8780]">Loading…</div></AppShell>;
  const r = b.report || {};
  return (
    <AppShell title="WhatsApp CRM" subtitle={`Broadcast · ${b.name}`}>
      <WaTabs/>
      <div className="flex flex-wrap items-center gap-3 mb-4">
        <Link to="/crm/whatsapp/broadcasts" className="text-xs text-[#0B2B66] underline" data-testid="wa-back-broadcasts">← All broadcasts</Link>
        <Pill status={b.status} testid="wa-detail-status"/>
        <span className="text-xs text-[#5C5A55]">By {b.created_by_name}{b.approved_by_name ? ` · approved by ${b.approved_by_name}` : ""}</span>
        {IS_SUPER(user) && b.status === "pending_approval" && <>
          <button onClick={() => approve(b.id)} data-testid="wa-detail-approve" className="text-xs px-3 py-1.5 rounded-full bg-[#2D5A27] text-white">Approve</button>
          <button onClick={() => reject(b.id)} data-testid="wa-detail-reject" className="text-xs px-3 py-1.5 rounded-full border border-[#C8102E] text-[#C8102E]">Reject</button>
        </>}
        {["pending_approval", "scheduled"].includes(b.status) && <button onClick={cancel} data-testid="wa-detail-cancel" className="text-xs px-3 py-1.5 rounded-full border border-[#E5E2D9]">Cancel</button>}
      </div>
      {b.reject_reason && <div className="mb-4 text-sm bg-[#FBE3E3] text-[#A1121F] rounded-md px-3 py-2" data-testid="wa-detail-reject-reason">Rejected: {b.reject_reason}</div>}
      <div className="grid grid-cols-2 md:grid-cols-5 gap-3 mb-5">
        <Stat label="Sent" value={r.sent || 0} testid="wa-report-sent"/><Stat label="Delivered" value={r.delivered || 0} testid="wa-report-delivered"/>
        <Stat label="Read" value={r.read || 0} testid="wa-report-read"/><Stat label="Failed" value={r.failed || 0} testid="wa-report-failed"/>
        <Stat label="Replied" value={r.replied || 0} testid="wa-report-replied"/>
      </div>
      <div className="grid md:grid-cols-[1fr_320px] gap-4">
        <div className="bg-white border border-[#E5E2D9] rounded-lg overflow-x-auto">
          <table className="w-full text-sm" data-testid="wa-recipient-table">
            <thead className="bg-[#F7F6F2] text-[11px] uppercase tracking-wider text-[#8A8780]"><tr><th className="text-left p-3">Recipient</th><th className="text-left p-3">Status</th><th className="text-left p-3">Replied</th></tr></thead>
            <tbody>
              {(b.recipients || []).length === 0 && <tr><td colSpan={3} className="p-6 text-center text-[#8A8780]">{["sent", "sending", "failed"].includes(b.status) ? "No messages" : `About ${b.estimated} people will receive this once it goes out.`}</td></tr>}
              {(b.recipients || []).map(m => (
                <tr key={m.id} className="border-t border-[#F0EEE6]">
                  <td className="p-3">{m.name || "—"}<div className="text-[11px] text-[#8A8780]">+{m.phone}</div></td>
                  <td className="p-3"><Pill status={m.status}/>{m.error && <div className="text-[11px] text-[#A1121F] mt-0.5">{m.error}</div>}</td>
                  <td className="p-3 text-xs">{m.replied ? "Yes" : "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="bg-[#EFEAE2] rounded-lg p-4 h-fit">
          <div className="text-[11px] uppercase tracking-wider text-[#8A8780] mb-2">Message · {b.template_name}</div>
          <div className="bg-[#DCEFD6] rounded-lg p-3 text-sm whitespace-pre-wrap" data-testid="wa-detail-preview">{b.template_body}</div>
          {b.doc_url && <a href={b.doc_url} target="_blank" rel="noreferrer" className="block mt-2 text-xs text-[#0B2B66] underline">Attachment · {b.doc_name}</a>}
          <div className="text-[11px] text-[#5C5A55] mt-3">Blanks: {(b.mapping || []).map(m => m.startsWith("text:") ? `"${m.slice(5)}"` : m).join(", ") || "none"}</div>
        </div>
      </div>
      {dialog}
    </AppShell>
  );
}
