import React, { useState } from "react";
import { toast } from "sonner";
import { api, formatApiError } from "../../lib/api";

const CH = [["whatsapp", "WhatsApp (open chats one by one)"], ["email", "Email with e-bill link"], ["popup", "Customer app popup"]];

export function DueReminderDialog({ ids, onClose, onDone }) {
  const [ch, setCh] = useState(new Set(["whatsapp", "email", "popup"]));
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [res, setRes] = useState(null);
  const [done, setDone] = useState(new Set());
  const send = async () => {
    setBusy(true);
    try {
      const r = await api.post("/finance/invoices/due-reminders", { invoice_ids: ids, channels: [...ch], note }, { timeout: 180000 });
      setRes(r.data); onDone?.();
    } catch (e) { toast.error(formatApiError(e)); } finally { setBusy(false); }
  };
  const wa = (res?.results || []).filter(r => r.whatsapp_url);
  const next = wa.find(r => !done.has(r.customer_name + r.invoices[0]));
  const openWa = (r) => { window.open(r.whatsapp_url, "_blank", "noopener"); setDone(d => new Set(d).add(r.customer_name + r.invoices[0])); };
  return (
    <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4" onClick={() => { if (!res && !busy) onClose(); }} data-testid="due-reminder-dialog">
      <div className="bg-white rounded-xl w-full max-w-2xl max-h-[90vh] overflow-y-auto p-5 space-y-4" onClick={e => e.stopPropagation()}>
        <div className="font-heading text-lg font-semibold">Send due reminders · {ids.length} bill(s)</div>
        {!res ? (
          <>
            <div className="space-y-2">
              {CH.map(([k, l]) => (
                <label key={k} className="flex items-center gap-2 text-sm">
                  <input type="checkbox" checked={ch.has(k)} data-testid={`due-rem-ch-${k}`}
                         onChange={e => setCh(s => { const n = new Set(s); e.target.checked ? n.add(k) : n.delete(k); return n; })} />{l}
                </label>))}
            </div>
            <textarea value={note} onChange={e => setNote(e.target.value)} maxLength={300} rows={2} placeholder="Optional note added to the message"
                      className="w-full border border-[#E5E2D9] rounded-md p-2 text-sm" data-testid="due-rem-note" />
            <p className="text-[11px] text-[#8A8780]">Paid and draft bills are skipped. Bills of the same customer are combined into one reminder.</p>
            <div className="flex gap-2 justify-end">
              <button onClick={onClose} className="h-9 px-4 rounded-md border text-sm" data-testid="due-rem-cancel">Cancel</button>
              <button onClick={send} disabled={busy || !ch.size} className="h-9 px-4 rounded-md bg-[#1A3317] text-white text-sm disabled:opacity-50" data-testid="due-rem-send">
                {busy ? "Sending…" : "Send reminders"}</button>
            </div>
          </>
        ) : (
          <>
            <div className="text-sm" data-testid="due-rem-summary">
              <span className="mr-3">{res.customers} customer(s), {res.invoices} bill(s).</span>
              {Object.entries(res.summary).map(([k, n]) => <span key={k} className="mr-3"><b>{n}</b> {k === "whatsapp" ? "WhatsApp ready" : k === "email" ? "emails sent" : "app popups queued"}</span>)}
              {res.skipped.length > 0 && <div className="text-[11px] text-[#8A8780]">Skipped: {res.skipped.map(s => `${s.invoice_no} (${s.reason})`).join(", ")}</div>}
            </div>
            {wa.length > 0 && (
              <div className="border border-[#E5E2D9] rounded-md p-3 space-y-2" data-testid="due-rem-wa-queue">
                <div className="flex items-center gap-2">
                  <b className="text-sm">WhatsApp queue · {done.size}/{wa.length} opened</b>
                  {next && <button onClick={() => openWa(next)} className="ml-auto h-8 px-3 rounded-md bg-[#25D366] text-white text-xs font-semibold" data-testid="due-rem-wa-next">
                    Open next: {next.customer_name}</button>}
                </div>
                <p className="text-[11px] text-[#8A8780]">Each chat opens pre-filled — press send in WhatsApp, then come back and tap Next.</p>
              </div>
            )}
            <table className="w-full text-xs" data-testid="due-rem-results">
              <thead className="text-[#8A8780]"><tr><th className="text-left p-1">Customer</th><th className="text-left p-1">Bills</th><th className="text-right p-1">Due</th><th className="text-left p-1">Result</th><th /></tr></thead>
              <tbody>{res.results.map((r, i) => (
                <tr key={i} className="border-t border-[#F1F1F1]">
                  <td className="p-1">{r.customer_name}<div className="text-[10px] text-[#8A8780]">{r.customer_code}</div></td>
                  <td className="p-1">{r.invoices.join(", ")}</td>
                  <td className="p-1 text-right">₹{r.due.toLocaleString("en-IN")}</td>
                  <td className="p-1">{Object.entries(r.channels).map(([k, v]) => <div key={k}>{k}: {v}</div>)}</td>
                  <td className="p-1">{r.whatsapp_url && <button onClick={() => openWa(r)} className="underline text-[#1A7F3C]" data-testid={`due-rem-wa-${i}`}>
                    {done.has(r.customer_name + r.invoices[0]) ? "Opened ✓" : "WhatsApp"}</button>}</td>
                </tr>))}</tbody>
            </table>
            <div className="flex justify-end"><button onClick={onClose} className="h-9 px-4 rounded-md bg-[#1A3317] text-white text-sm" data-testid="due-rem-close">Done</button></div>
          </>
        )}
      </div>
    </div>
  );
}
