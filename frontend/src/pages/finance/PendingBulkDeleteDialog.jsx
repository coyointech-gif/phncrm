import React, { useState } from "react";
import { toast } from "sonner";
import { Trash, EnvelopeSimple, X } from "@phosphor-icons/react";
import { api, formatApiError } from "../../lib/api";

const WHAT = { drafts: "field-staff draft invoice", sr_pending: "service request" };
const EFFECT = {
  drafts: "The drafts will be deleted and their service requests closed for billing (they will not come back to SR-pending).",
  sr_pending: "The service requests themselves will be deleted and removed from all lists.",
};

export default function PendingBulkDeleteDialog({ kind, ids, onClose, onDone }) {
  const [step, setStep] = useState(1);
  const [reason, setReason] = useState("");
  const [otp, setOtp] = useState(null);
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const noun = `${WHAT[kind]}${ids.length === 1 ? "" : "s"}`;

  const sendCode = async () => {
    setBusy(true);
    try {
      const r = await api.post("/finance/pending/bulk-delete/request-code", { kind, ids, reason: reason.trim() });
      setOtp(r.data); setStep(2);
      toast.success(`Code sent to ${r.data.sent_to}`);
    } catch (e) { toast.error(formatApiError(e)); } finally { setBusy(false); }
  };

  const confirm = async () => {
    setBusy(true);
    try {
      const r = await api.post("/finance/pending/bulk-delete/confirm", { otp_id: otp.otp_id, code: code.trim() });
      toast.success(`Deleted ${r.data.deleted}${r.data.skipped ? ` · ${r.data.skipped} skipped (already handled)` : ""}`);
      onDone();
    } catch (e) { toast.error(formatApiError(e)); } finally { setBusy(false); }
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4" data-testid="ip-bulk-delete-modal">
      <div className="bg-white w-full max-w-md rounded-lg p-5 max-h-[85vh] overflow-y-auto">
        <div className="flex items-start justify-between mb-3">
          <div>
            <div className="text-[10px] uppercase tracking-[0.2em] text-[#C25D38]">Step {step} of 2</div>
            <div className="font-heading text-lg">Delete {otp?.count ?? ids.length} {noun}</div>
          </div>
          <button onClick={onClose} className="p-1.5 rounded hover:bg-[#F7F6F2]" data-testid="ip-bulk-delete-close"><X size={14}/></button>
        </div>
        {step === 1 ? (
          <>
            <p className="text-sm text-[#5C5A55] mb-3">{EFFECT[kind]} This cannot be undone from this screen.</p>
            <label className="text-[10px] uppercase tracking-[0.2em] text-[#5C5A55]">Reason (required)</label>
            <textarea value={reason} onChange={e => setReason(e.target.value)} rows={3} data-testid="ip-bulk-delete-reason"
                      className="w-full mt-1 border border-[#E5E2D9] rounded-md p-2 text-sm" placeholder="e.g. duplicate / test entries"/>
            <button onClick={sendCode} disabled={busy || reason.trim().length < 3} data-testid="ip-bulk-delete-send-code"
                    className="mt-4 w-full h-10 inline-flex items-center justify-center gap-2 bg-[#C25D38] hover:bg-[#A84D2D] disabled:opacity-50 text-white rounded-md text-sm">
              <EnvelopeSimple size={14}/>{busy ? "Sending…" : "Email me a confirmation code"}
            </button>
          </>
        ) : (
          <>
            <p className="text-sm text-[#5C5A55] mb-2">Enter the 6-digit code sent to <strong>{otp.sent_to}</strong> (valid {otp.expires_in_min} min).</p>
            <ul className="text-[11px] text-[#5C5A55] bg-[#F7F6F2] rounded p-2 mb-3 max-h-32 overflow-y-auto font-mono" data-testid="ip-bulk-delete-items">
              {otp.items.map((t, i) => <li key={i}>{t}</li>)}
            </ul>
            <input value={code} onChange={e => setCode(e.target.value.replace(/\D/g, "").slice(0, 6))} inputMode="numeric"
                   data-testid="ip-bulk-delete-code" placeholder="••••••"
                   className="w-full h-12 text-center tracking-[0.5em] text-xl font-mono border border-[#E5E2D9] rounded-md"/>
            <button onClick={confirm} disabled={busy || code.length !== 6} data-testid="ip-bulk-delete-confirm"
                    className="mt-4 w-full h-10 inline-flex items-center justify-center gap-2 bg-[#C25D38] hover:bg-[#A84D2D] disabled:opacity-50 text-white rounded-md text-sm">
              <Trash size={14}/>{busy ? "Deleting…" : "Delete permanently"}
            </button>
            <button onClick={sendCode} disabled={busy} data-testid="ip-bulk-delete-resend"
                    className="mt-2 w-full text-[11px] text-[#5C5A55] underline">Resend code</button>
          </>
        )}
      </div>
    </div>
  );
}
