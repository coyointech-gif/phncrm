import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { api, formatApiError } from "../../lib/api";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "../ui/dialog";

export const LinkContactDialog = ({ open, onClose, conv, onDone }) => {
  const [q, setQ] = useState("");
  const [rows, setRows] = useState([]);
  const [lead, setLead] = useState("");
  useEffect(() => {
    if (q.trim().length < 2) { setRows([]); return; }
    const t = setTimeout(() => api.get("/crm/whatsapp/contacts/search", { params: { q } }).then(r => setRows(r.data || [])).catch(() => {}), 300);
    return () => clearTimeout(t);
  }, [q]);
  const link = async (r) => {
    try { await api.post(`/crm/whatsapp/conversations/${conv.id}/link`, { kind: r.kind, id: r.id }); toast.success("Chat linked"); onDone(); onClose(); }
    catch (e) { toast.error(formatApiError(e)); }
  };
  const saveLead = async () => {
    try { await api.post(`/crm/whatsapp/conversations/${conv.id}/lead`, { name: lead }); toast.success("Saved as a CRM lead"); onDone(); onClose(); }
    catch (e) { toast.error(formatApiError(e)); }
  };
  return (
    <Dialog open={open} onOpenChange={v => !v && onClose()}>
      <DialogContent className="max-w-md" data-testid="wa-link-dialog">
        <DialogHeader><DialogTitle>Link +{conv?.phone}</DialogTitle></DialogHeader>
        <input value={q} onChange={e => setQ(e.target.value)} placeholder="Search customer or partner" data-testid="wa-link-search" className="w-full border border-[#E5E2D9] rounded-md px-3 py-2 text-sm"/>
        <div className="max-h-56 overflow-y-auto divide-y divide-[#F0EEE6]">
          {rows.map(r => (
            <button key={`${r.kind}-${r.id}`} onClick={() => link(r)} data-testid={`wa-link-result-${r.id}`} className="w-full text-left px-2 py-2 hover:bg-[#F7F6F2] text-sm">
              <span className="font-medium">{r.name}</span>
              <span className="text-xs text-[#8A8780] ml-2">{r.kind === "partner" ? `Partner · ${r.subcategory || ""}` : `${r.customer_code || ""} ${r.mr_no || ""}`} · {r.phone}</span>
            </button>
          ))}
        </div>
        <div className="border-t border-[#E5E2D9] pt-3">
          <div className="text-xs text-[#5C5A55] mb-1.5">Not in the system yet? Save as a new lead</div>
          <div className="flex gap-2">
            <input value={lead} onChange={e => setLead(e.target.value)} placeholder="Name" data-testid="wa-lead-name" className="flex-1 border border-[#E5E2D9] rounded-md px-3 py-2 text-sm"/>
            <button disabled={!lead.trim()} onClick={saveLead} data-testid="wa-lead-save-btn" className="px-3 rounded-md bg-[#2D5A27] text-white text-sm disabled:opacity-50">Save lead</button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
};
