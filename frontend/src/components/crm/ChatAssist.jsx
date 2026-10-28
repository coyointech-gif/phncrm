import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { Sparkle, Translate, ArrowCounterClockwise } from "@phosphor-icons/react";
import { api, formatApiError } from "../../lib/api";

// Live AI suggestion shown above the composer while staff type.
export const LiveSuggestion = ({ draft, conversationId, onUse }) => {
  const [sugg, setSugg] = useState("");
  const [loading, setLoading] = useState(false);
  useEffect(() => {
    const t = draft.trim();
    setSugg("");
    if (t.length < 12) return;
    let live = true;
    const h = setTimeout(() => {
      setLoading(true);
      api.post("/chat/assist/complete", { text: t, conversation_id: conversationId })
        .then(r => { if (live && r.data.suggestion && r.data.suggestion.trim() !== t) setSugg(r.data.suggestion); })
        .catch(() => {})
        .finally(() => live && setLoading(false));
    }, 1200);
    return () => { live = false; clearTimeout(h); };
  }, [draft, conversationId]);
  if (!sugg && !loading) return null;
  return (
    <div className="mb-2 flex items-start gap-2 px-3 py-2 rounded-lg bg-[#EEF2FB] border border-[#D3DCF0] text-xs text-[#0B2B66]" data-testid="chat-live-suggestion">
      <Sparkle size={14} weight="fill" className="mt-0.5 shrink-0" />
      <span className="flex-1">{loading && !sugg ? "Thinking…" : sugg}</span>
      {sugg && (
        <button type="button" onClick={() => { onUse(sugg); setSugg(""); }} data-testid="chat-live-suggestion-use"
                className="shrink-0 h-6 px-2 rounded bg-[#0B2B66] text-white font-semibold">Use</button>
      )}
    </div>
  );
};

// English → Malayalam for the outgoing draft, with undo.
export const TranslateDraftButton = ({ draft, setDraft }) => {
  const [busy, setBusy] = useState(false);
  const [prev, setPrev] = useState(null);
  if (prev !== null) {
    return (
      <button type="button" onClick={() => { setDraft(prev); setPrev(null); }} data-testid="chat-translate-undo"
              title="Back to English" className="h-10 w-10 rounded-full border border-[#B45309] text-[#B45309] hover:bg-[#FFFBEB] flex items-center justify-center shrink-0">
        <ArrowCounterClockwise size={16} />
      </button>
    );
  }
  const run = async () => {
    if (!draft.trim()) return;
    setBusy(true);
    try {
      const r = await api.post("/chat/assist/translate", { text: draft, target: "ml" });
      setPrev(draft); setDraft(r.data.text);
    } catch (e) { toast.error(formatApiError(e)); } finally { setBusy(false); }
  };
  return (
    <button type="button" onClick={run} disabled={busy || !draft.trim()} data-testid="chat-translate-ml"
            title="Translate to Malayalam" className="h-10 px-2.5 rounded-full border border-[#B45309] text-[#B45309] hover:bg-[#FFFBEB] disabled:opacity-50 inline-flex items-center gap-1 text-[11px] font-bold shrink-0">
      <Translate size={14} className={busy ? "animate-pulse" : ""} /> മല
    </button>
  );
};

// Malayalam (or any) incoming customer message → English, cached per message.
export const TranslateIncoming = ({ m }) => {
  const [text, setText] = useState(m.translation_en || "");
  const [busy, setBusy] = useState(false);
  const run = async () => {
    setBusy(true);
    try {
      const r = await api.post("/chat/assist/translate", { text: m.text, target: "en", message_id: m.id });
      setText(r.data.text);
    } catch (e) { toast.error(formatApiError(e)); } finally { setBusy(false); }
  };
  if (text) return <div className="mt-1 pt-1 border-t border-[#E5E2D9] text-[12px] italic text-[#0B2B66]" data-testid={`chat-translation-${m.id}`}>EN: {text}</div>;
  return (
    <button type="button" onClick={run} disabled={busy} data-testid={`chat-translate-in-${m.id}`}
            className="mt-1 text-[10px] font-semibold text-[#0B2B66] underline disabled:opacity-50">
      {busy ? "Translating…" : "Translate to English"}
    </button>
  );
};
