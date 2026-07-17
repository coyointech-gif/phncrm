/**
 * PublicChatWidget — floating chat bubble on the public marketing
 * site for guest / non-logged-in visitors. (Iter 92)
 *
 * - Boots via GET /public/chat/config → hides itself when the
 *   super-admin toggles guest chat off.
 * - Sends questions to POST /public/chat/ask (stateless bot).
 * - On escalation (no trigger match OR user types "human"), the
 *   bot points them to the Register page.
 */
import React, { useEffect, useRef, useState } from "react";
import { X, PaperPlaneRight, ArrowRight } from "@phosphor-icons/react";
import { RIGO_AVATAR_URL, RigoAvatar } from "./rigo";

const API = process.env.REACT_APP_BACKEND_URL + "/api";

export default function PublicChatWidget() {
  const [cfg, setCfg] = useState(null);
  const [open, setOpen] = useState(false);
  const [msgs, setMsgs] = useState([]);      // [{who:"bot"|"user", text, url?}]
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const scrollRef = useRef(null);

  // Bootstrap the config once. If disabled, we render nothing.
  useEffect(() => {
    fetch(`${API}/public/chat/config`)
      .then(r => r.ok ? r.json() : Promise.reject())
      .then(d => {
        if (!d.enabled) { setCfg(null); return; }
        setCfg(d);
        setMsgs([{ who: "bot", text: d.greeting }]);
      })
      .catch(() => setCfg(null));
  }, []);

  useEffect(() => {
    if (scrollRef.current) scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
  }, [msgs, open]);

  if (!cfg) return null;

  const send = async () => {
    const t = draft.trim();
    if (!t || busy) return;
    setMsgs(p => [...p, { who: "user", text: t }]);
    setDraft("");
    setBusy(true);
    try {
      const r = await fetch(`${API}/public/chat/ask`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: t }),
      });
      const d = await r.json();
      setMsgs(p => [...p, {
        who: "bot",
        text: d.reply,
        escalate: d.escalate,
      }]);
    } catch (_) {
      setMsgs(p => [...p, { who: "bot", text: "Sorry, something went wrong." }]);
    } finally { setBusy(false); }
  };

  return (
    <>
      {/* Floating trigger */}
      {!open && (
        <button
          data-testid="public-chat-fab"
          onClick={() => setOpen(true)}
          aria-label="Chat with Rigo"
          className="fixed bottom-5 right-5 z-50 w-16 h-16 rounded-full bg-white ring-2 ring-[#C25D38]/60 shadow-2xl hover:scale-105 transition-transform overflow-hidden group"
        >
          <img src={RIGO_AVATAR_URL} alt="Rigo"
                className="w-full h-full object-cover group-hover:scale-110 transition-transform"/>
          <span className="absolute -top-1 -right-1 w-4 h-4 rounded-full bg-[#C25D38] ring-2 ring-white animate-pulse"/>
        </button>
      )}

      {/* Panel */}
      {open && (
        <div className="fixed inset-x-0 bottom-0 md:inset-auto md:bottom-5 md:right-5 md:w-96 z-50"
             data-testid="public-chat-panel">
          <div className="bg-white rounded-t-2xl md:rounded-2xl shadow-2xl overflow-hidden border border-[#E5E2D9] flex flex-col"
               style={{ maxHeight: "min(600px, 85vh)" }}>
            {/* Header */}
            <div className="p-4 bg-[#C25D38] text-white flex items-center gap-3">
              <RigoAvatar size={44} ring={false}/>
              <div className="flex-1 min-w-0">
                <div className="font-heading text-base leading-tight">{cfg.bot_name || "Rigo"}</div>
                <div className="text-[11px] opacity-90">
                  {cfg.in_office_hours
                    ? "Ask me anything · Office team online"
                    : `Ask me anything · Office ${cfg.office_start}–${cfg.office_end}`}
                </div>
              </div>
              <button onClick={() => setOpen(false)}
                      data-testid="public-chat-close"
                      className="w-8 h-8 rounded-full hover:bg-white/10 flex items-center justify-center">
                <X size={16} weight="bold"/>
              </button>
            </div>

            {/* Messages */}
            <div ref={scrollRef} className="flex-1 overflow-y-auto p-4 space-y-3 bg-[#FAFAF7]">
              {msgs.map((m, i) => <PublicBubble key={i} m={m} cfg={cfg}/>)}
              {busy && (
                <div className="flex items-center gap-2 text-xs text-[#8A8780]">
                  <span className="w-2 h-2 rounded-full bg-[#C25D38] animate-bounce"/>
                  Rigo is typing…
                </div>
              )}
            </div>

            {/* Composer */}
            <div className="border-t border-[#E5E2D9] p-3 flex items-end gap-2 bg-white">
              <input
                value={draft}
                onChange={e => setDraft(e.target.value)}
                onKeyDown={e => { if (e.key === "Enter") { e.preventDefault(); send(); } }}
                placeholder="Type your question…"
                data-testid="public-chat-input"
                className="flex-1 h-10 px-3 border border-[#E5E2D9] rounded-full text-sm outline-none focus:border-[#C25D38]"
              />
              <button onClick={send} disabled={busy || !draft.trim()}
                      data-testid="public-chat-send"
                      className="h-10 w-10 rounded-full bg-[#C25D38] hover:bg-[#A6462A] disabled:opacity-60 text-white flex items-center justify-center shrink-0">
                <PaperPlaneRight size={15} weight="fill"/>
              </button>
            </div>
          </div>
        </div>
      )}
    </>
  );
}

function PublicBubble({ m, cfg }) {
  const bot = m.who === "bot";
  if (bot) {
    return (
      <div className="flex items-end gap-2" data-testid={`public-chat-msg-bot`}>
        <RigoAvatar size={28} ring={false} className="shrink-0"/>
        <div className="max-w-[80%]">
          <div className="rounded-2xl rounded-bl-none bg-white border border-[#E5E2D9] px-3 py-2 text-sm text-[#1A1A1A] whitespace-pre-wrap">
            {m.text}
          </div>
          {m.escalate && cfg?.register_url && (
            <a href={cfg.register_url}
                data-testid="public-chat-register-cta"
                className="mt-2 inline-flex items-center gap-1 h-9 px-4 bg-[#C25D38] hover:bg-[#A6462A] text-white text-xs font-medium rounded-full">
              {cfg.register_cta || "Register on Rescigo"}
              <ArrowRight size={12} weight="bold"/>
            </a>
          )}
        </div>
      </div>
    );
  }
  return (
    <div className="flex justify-end" data-testid="public-chat-msg-user">
      <div className="max-w-[80%] rounded-2xl rounded-br-none bg-[#C25D38] text-white px-3 py-2 text-sm">
        {m.text}
      </div>
    </div>
  );
}
