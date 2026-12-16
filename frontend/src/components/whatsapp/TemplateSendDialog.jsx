import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { api, formatApiError } from "../../lib/api";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "../ui/dialog";

export const TemplateSendDialog = ({ open, onClose, convId, onSent }) => {
  const [tpls, setTpls] = useState([]);
  const [tid, setTid] = useState("");
  const [vals, setVals] = useState([]);
  const [doc, setDoc] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (open) api.get("/crm/whatsapp/templates").then(r => setTpls((r.data || []).filter(t => !t.status || t.status === "APPROVED"))).catch(() => {}); }, [open]);
  const t = tpls.find(x => x.id === tid);
  useEffect(() => { setVals(Array((t?.var_count || 0) + (t?.extras?.length || 0)).fill("")); }, [tid, t?.var_count, t?.extras?.length]);
  const preview = (t?.body || "").replace(/\{\{\s*(\d+)\s*\}\}/g, (m, n) => vals[n - 1] || m);
  const send = async () => {
    setBusy(true);
    try {
      await api.post(`/crm/whatsapp/conversations/${convId}/template`, { template_id: tid, values: vals, doc_url: doc || null });
      toast.success("Template sent"); onSent(); onClose();
    } catch (e) { toast.error(formatApiError(e)); } finally { setBusy(false); }
  };
  return (
    <Dialog open={open} onOpenChange={v => !v && onClose()}>
      <DialogContent className="max-w-lg" data-testid="wa-template-dialog">
        <DialogHeader><DialogTitle>Send an approved template</DialogTitle></DialogHeader>
        <select value={tid} onChange={e => setTid(e.target.value)} data-testid="wa-template-select" className="w-full border border-[#E5E2D9] rounded-md px-3 py-2 text-sm">
          <option value="">Choose template…</option>
          {tpls.map(x => <option key={x.id} value={x.id}>{x.name} · {x.language}</option>)}
        </select>
        {tpls.length === 0 && <p className="text-xs text-[#8A8780]">No templates yet — the superadmin adds them in WhatsApp Settings.</p>}
        {vals.map((v, i) => (
          <input key={i} value={v} onChange={e => setVals(vals.map((x, j) => j === i ? e.target.value : x))}
            placeholder={i >= (t?.var_count || 0) ? (t?.extras?.[i - (t?.var_count || 0)]?.label || "Extra") : `Blank {{${i + 1}}}`} data-testid={`wa-template-var-${i + 1}`} className="w-full border border-[#E5E2D9] rounded-md px-3 py-2 text-sm"/>
        ))}
        {t && t.header_type !== "none" && (
          <input value={doc} onChange={e => setDoc(e.target.value)} placeholder="File link (https://…)" data-testid="wa-template-doc" className="w-full border border-[#E5E2D9] rounded-md px-3 py-2 text-sm"/>
        )}
        {t && <div className="bg-[#EFEAE2] rounded-md p-3"><div className="bg-[#DCEFD6] rounded-lg p-2.5 text-sm whitespace-pre-wrap" data-testid="wa-template-preview">{preview}</div></div>}
        <button disabled={!tid || busy || vals.some(v => !v.trim())} onClick={send} data-testid="wa-template-send-btn"
          className="w-full py-2.5 rounded-md bg-[#0B2B66] text-white text-sm font-medium disabled:opacity-50 hover:bg-[#08214F] transition-colors">{busy ? "Sending…" : "Send template"}</button>
      </DialogContent>
    </Dialog>
  );
};
