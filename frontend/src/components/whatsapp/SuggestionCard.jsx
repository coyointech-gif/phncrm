import React, { useState } from "react";
import { toast } from "sonner";
import { Sparkle, ArrowsClockwise, X } from "@phosphor-icons/react";
import { api, formatApiError } from "../../lib/api";

export const SuggestionCard = ({ conv, lastInId, onUse }) => {
  const s = conv.suggestion;
  const [busy, setBusy] = useState(false);
  const [hint, setHint] = useState("");
  const [hidden, setHidden] = useState(null);
  const [local, setLocal] = useState(null);
  const text = !lastInId ? null : local?.for === lastInId ? local.text : (s?.for_msg_id === lastInId ? s.text : null);
  if (!lastInId || hidden === lastInId) return null;
  const regen = async () => {
    setBusy(true);
    try { const r = await api.post(`/crm/whatsapp/conversations/${conv.id}/suggest`, { hint: hint || null }); setLocal({ for: lastInId, text: r.data.text }); }
    catch (e) { toast.error(formatApiError(e)); } finally { setBusy(false); }
  };
  return (
    <div className="rounded-lg border border-[#C9D6EE] bg-[#F3F6FC] p-2.5" data-testid="wa-suggestion-card">
      <div className="flex items-center justify-between mb-1">
        <span className="inline-flex items-center gap-1 text-[11px] font-semibold text-[#0B2B66]"><Sparkle size={12} weight="fill"/>Rigo suggests</span>
        <button onClick={() => setHidden(lastInId)} data-testid="wa-suggestion-dismiss" className="text-[#8A8780] hover:text-[#1A1A1A]"><X size={12}/></button>
      </div>
      {text ? <p className="text-sm whitespace-pre-wrap" data-testid="wa-suggestion-text">{text}</p>
        : <p className="text-xs text-[#5C5A55]">{busy ? "Writing a reply…" : "No suggestion yet for the latest message."}</p>}
      <div className="flex flex-wrap items-center gap-1.5 mt-2">
        {text && <button onClick={() => onUse(text)} data-testid="wa-suggestion-use" className="px-2.5 py-1 rounded-full bg-[#0B2B66] text-white text-xs">Use & edit</button>}
        <input value={hint} onChange={e => setHint(e.target.value)} placeholder="Hint, e.g. offer Friday pickup" data-testid="wa-suggestion-hint" className="flex-1 min-w-[140px] border border-[#E5E2D9] rounded-full px-2.5 py-1 text-xs bg-white"/>
        <button onClick={regen} disabled={busy} data-testid="wa-suggestion-regen" className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full border border-[#0B2B66] text-[#0B2B66] text-xs disabled:opacity-50">
          <ArrowsClockwise size={11} className={busy ? "animate-spin" : ""}/>{text ? "Rewrite" : "Suggest"}</button>
      </div>
    </div>
  );
};
