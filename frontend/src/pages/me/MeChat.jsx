/**
 * Customer App · Chat with Rigo (Iter 90)
 * -----------------------------------------
 * Rule-based bot + escalation to office staff. HTTP polling every
 * 4 seconds while the tab is visible; pauses when hidden.
 */
import React, { useEffect, useRef, useState, useCallback } from "react";
import { toast } from "sonner";
import {
  PaperPlaneRight, ChatCircle, User, Warning, Copy, ArrowLeft, Sparkle, Truck, Receipt, Headset, CaretRight, Checks,
} from "@phosphor-icons/react";
import { Link, useNavigate } from "react-router-dom";
import { custApi } from "../../lib/customerApi";
import { TranslateDraftButton, TranslateMessage } from "../../components/crm/ChatAssist";
import { RigoAvatar } from "../../components/rigo";
import { linkify } from "../../lib/linkify";

const POLL_MS = 2500;   // Iter 138 — faster live-refresh (was 4000)

export default function MeChat() {
  const [meta, setMeta] = useState(null);
  const [msgs, setMsgs] = useState([]);
  const [draft, setDraft] = useState("");
  const [trOn, setTrOn] = useState(false);
  useEffect(() => { custApi.get("/me/chat/translation-enabled").then(r => setTrOn(!!r.data?.enabled)).catch(() => {}); }, []);
  const [sending, setSending] = useState(false);
  const [showRetention, setShowRetention] = useState(true);
  const scrollRef = useRef(null);
  const endRef = useRef(null);
  const lastAtRef = useRef(null);
  const inputRef = useRef(null);
  const boxRef = useRef(null);
  const [topPx, setTopPx] = useState(64);
  useEffect(() => {
    const fit = () => { if (boxRef.current) setTopPx(Math.max(0, Math.round(boxRef.current.getBoundingClientRect().top + window.scrollY))); };
    fit();
    const ro = new ResizeObserver(fit);
    ro.observe(document.body);
    window.addEventListener("resize", fit);
    return () => { ro.disconnect(); window.removeEventListener("resize", fit); };
  }, []);

  const loadInitial = useCallback(async () => {
    const [conv, m] = await Promise.all([
      custApi.get("/me/chat/conversation"),
      custApi.get("/me/chat/messages"),
    ]);
    setMeta(conv.data);
    setMsgs(m.data);
    lastAtRef.current = m.data.length ? m.data[m.data.length - 1].created_at : null;
  }, []);

  const poll = useCallback(async () => {
    if (document.hidden) return;
    try {
      const url = lastAtRef.current
        ? `/me/chat/messages?since=${encodeURIComponent(lastAtRef.current)}`
        : "/me/chat/messages";
      const r = await custApi.get(url);
      if (r.data.length) {
        setMsgs(prev => {
          const seen = new Set(prev.map(m => m.id));
          const fresh = r.data.filter(m => !seen.has(m.id));
          // Drop optimistic bubbles the server has already saved (POST may still be waiting on the AI reply).
          const savedTexts = new Set(fresh.filter(m => m.sender === "customer").map(m => (m.text || m.body || "").trim()));
          const kept = prev.filter(m => !(String(m.id).startsWith("opt-") && savedTexts.has((m.text || m.body || "").trim())));
          return [...kept, ...fresh];
        });
        lastAtRef.current = r.data[r.data.length - 1].created_at;
      }
    } catch (_) { /* ignore transient polling errors */ }
  }, []);

  // Iter 138 — Typing indicator. `staffTyping` shown when staff on the
  // other end is composing. We also POST our own typing state whenever
  // the customer types, throttled to once per 3s.
  const [staffTyping, setStaffTyping] = useState({ active: false, name: "" });
  const typingLastPostRef = useRef(0);
  const pollTyping = useCallback(async () => {
    if (document.hidden) return;
    try {
      const r = await custApi.get("/me/chat/typing");
      setStaffTyping({ active: !!r.data?.staff_typing, name: r.data?.staff_name || "" });
    } catch { /* ignore */ }
  }, []);
  const notifyTyping = useCallback(() => {
    const now = Date.now();
    if (now - typingLastPostRef.current < 3000) return;
    typingLastPostRef.current = now;
    custApi.post("/me/chat/typing").catch(() => {});
  }, []);

  useEffect(() => { loadInitial(); }, [loadInitial]);
  useEffect(() => {
    const t = setInterval(poll, POLL_MS);
    const tt = setInterval(pollTyping, POLL_MS);
    return () => { clearInterval(t); clearInterval(tt); };
  }, [poll, pollTyping]);

  // Iter 112 — Auto-scroll to bottom on new messages. Uses a bottom-anchor
  // sentinel with scrollIntoView so it also works when bubbles have images
  // or wrap onto multiple lines that resize after paint. requestAnimationFrame
  // waits for the browser to commit the layout before we scroll.
  useEffect(() => {
    const jump = () => {
      if (endRef.current) {
        endRef.current.scrollIntoView({ block: "end", behavior: "smooth" });
      } else if (scrollRef.current) {
        scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
      }
    };
    requestAnimationFrame(jump);
    // Second RAF handles late-arriving fonts/images
    requestAnimationFrame(() => requestAnimationFrame(jump));
  }, [msgs]);

  const nav = useNavigate();
  const send = async (preset) => {
    const t = (typeof preset === "string" ? preset : draft).trim();
    if (!t || sending) return;
    setSending(true);
    // Optimistic push
    const optId = `opt-${Date.now()}`;
    setMsgs(prev => [...prev, {
      id: optId, sender: "customer", sender_name: "You",
      text: t, created_at: new Date().toISOString(),
    }]);
    setDraft("");
    try {
      const r = await custApi.post("/me/chat/messages", { text: t });
      // Iter 158 — swap the optimistic message for the persisted one
      // BEFORE polling for the bot reply. Prevents the double-bubble
      // that happened when the poll fetched the real message under a
      // different id and both rows stayed on-screen.
      const real = r.data?.message;
      setMsgs(prev => {
        const withoutOpt = prev.filter(m => m.id !== optId);
        if (real && !withoutOpt.some(m => m.id === real.id)) {
          return [...withoutOpt, real];
        }
        return withoutOpt;
      });
      if (real?.created_at) lastAtRef.current = real.created_at;
      // Poll immediately to grab the bot / staff reply
      await poll();
    } catch (e) {
      toast.error("Message failed. Try again.");
      setMsgs(prev => prev.filter(m => m.id !== optId));
    } finally {
      setSending(false);
      // Iter 95 — keep composer visible and re-focus for continuous chatting.
      requestAnimationFrame(() => inputRef.current?.focus());
    }
  };

  return (
    <div className="flex flex-col bg-white overflow-hidden" ref={boxRef}
         style={{
           /* Subtract whatever sits above (topbar + optional location banner)
              and the fixed bottom nav so the composer stays tappable. */
           height: `calc(100dvh - ${topPx}px - 72px - env(safe-area-inset-bottom))`,
           minHeight: "300px",
         }}
         data-testid="me-chat">
      {/* Header */}
      <div className="px-4 py-3 border-b border-[#F3F4F6] bg-white shrink-0">
        <div className="flex items-center gap-3">
          <button type="button" onClick={() => nav(-1)} aria-label="Back" data-testid="me-chat-back"
                  className="w-9 h-9 -ml-1 rounded-full flex items-center justify-center text-[#0B1340] active:bg-[#F3F4F6]"><ArrowLeft size={22}/></button>
          <span className="rounded-full shadow-[0_6px_16px_rgba(17,24,39,0.12)]"><RigoAvatar size={46} /></span>
          <div className="flex-1 min-w-0">
            <div className="flex items-center gap-2 flex-wrap">
              <span className="font-display font-black text-[19px] text-[#0B1340] leading-tight">{meta?.bot_name || "Rigo"}</span>
              <span className="inline-flex items-center gap-1 rounded-full bg-[#EEF2FF] px-2 py-0.5 text-[11px] font-semibold text-[#4F46E5]"><Sparkle size={11} weight="fill"/>AI Assistant</span>
              <span className="inline-flex items-center gap-1 text-[12px] font-semibold text-[#0B1340]" data-testid="me-chat-live-dot"
                    title="Chat auto-refreshes — new replies appear on their own">
                <span className="w-2 h-2 rounded-full bg-[#22C55E] chat-live-dot"/>Live</span>
            </div>
            <div className="text-[12px] text-[#6B7280] truncate">
              {meta && !meta.in_office_hours ? `Your Rescigo assistant · office ${meta.office_start}–${meta.office_end}` : "Your Rescigo assistant"}
            </div>
          </div>
        </div>
      </div>

      {/* Retention notice */}
      {showRetention && meta && (
        <div className="mx-4 mt-3 rounded-lg bg-[#DDE7F1] border border-[#B4CDEB] p-3 text-xs text-[#1F3A57] flex items-start gap-2 shrink-0"
             data-testid="me-chat-retention">
          <Warning size={14} weight="fill" className="mt-0.5 shrink-0"/>
          <div className="flex-1">{meta.retention_notice}</div>
          <button onClick={() => setShowRetention(false)}
                  className="text-[10px] uppercase tracking-[0.14em] font-semibold text-[#1F3A57] px-1.5">
            Got it
          </button>
        </div>
      )}

      {/* Message list — takes all remaining space above composer */}
      <div ref={scrollRef}
           className="flex-1 min-h-0 overflow-y-auto px-4 py-4 space-y-3"
           data-testid="me-chat-scroll">
        {msgs.length === 0 && (
          <div className="text-center text-[#8A8780] text-sm mt-8">
            <ChatCircle size={30} weight="regular" className="inline-block mb-2 opacity-40"/>
            <div>Ask me anything about your pickups, invoices or bag orders.</div>
          </div>
        )}
        {msgs.map(m => <Bubble key={m.id} m={m} trOn={trOn}/>)}
        {/* Iter 138 — Staff typing indicator */}
        {staffTyping.active && (
          <div className="flex items-center gap-2 text-[11px] text-[#5C5A55] italic"
               data-testid="me-staff-typing">
            <span className="typing-dot-pulse inline-flex gap-0.5">
              <span/><span/><span/>
            </span>
            {staffTyping.name || "Rescigo team"} is typing…
          </div>
        )}
        {/* Bottom sentinel for auto-scroll (Iter 112) */}
        <div ref={endRef} data-testid="me-chat-end"/>
      </div>

      {/* Quick actions (design: 2×2 cards above the composer) */}
      {!draft && msgs.filter(m => m.sender === "customer").length < 4 && (
        <div className="px-4 pb-2 grid grid-cols-2 gap-2 shrink-0" data-testid="me-chat-quick">
          {[{ to: "/me/tracking", icon: Truck, l: "Track Pickup", id: "track" },
            { to: "/me/dues", icon: Receipt, l: "Invoices", id: "invoices" },
            { to: "/me/hygiene", icon: ChatCircle, l: "Bag Delivery Status", id: "bags", bag: true },
            { msg: "I would like to talk to the office team", icon: Headset, l: "Talk to Office Team", id: "office" }].map((q) => {
            const inner = (<>
              {q.bag ? <span className="w-7 h-7 flex items-center justify-center"><img src="/app-art/bag_red.webp" alt="" className="h-7 object-contain"/></span>
                : <q.icon size={26} className="text-[#0B1340] shrink-0"/>}
              <span className="flex-1 text-[13px] font-semibold text-[#0B1340] leading-tight text-left">{q.l}</span>
              <CaretRight size={14} className="text-[#6B7280] shrink-0"/>
            </>);
            const cls = "flex items-center gap-2.5 rounded-2xl bg-white border border-[#F3F4F6] shadow-[0_4px_14px_rgba(17,24,39,0.06)] px-3 h-[56px] active:scale-[0.98] transition-transform";
            return q.to
              ? <Link key={q.id} to={q.to} className={cls} data-testid={`me-chat-quick-${q.id}`}>{inner}</Link>
              : <button key={q.id} type="button" onClick={() => send(q.msg)} className={cls} data-testid={`me-chat-quick-${q.id}`}>{inner}</button>;
          })}
        </div>
      )}

      {/* Composer — glued above the message area. shrink-0 stops the
          message list from squishing it; the parent height reserves
          space above the fixed bottom nav. */}
      <div className="mx-3 mb-2 rounded-[26px] border border-[#E5E7EB] shadow-[0_6px_20px_rgba(17,24,39,0.07)] pl-4 pr-1.5 py-1.5 flex items-end gap-2 bg-white shrink-0"
           data-testid="me-chat-composer">
        <textarea
          ref={inputRef}
          value={draft}
          onChange={e => { setDraft(e.target.value); if (e.target.value) notifyTyping(); }}
          onKeyDown={e => {
            if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); }
          }}
          placeholder="Type a message…"
          rows={1}
          autoFocus
          data-testid="me-chat-input"
          className="flex-1 min-h-[44px] max-h-[140px] py-2.5 bg-transparent text-[14px] resize-none outline-none placeholder:text-[#9CA3AF]"
        />
        {trOn && <TranslateDraftButton draft={draft} setDraft={setDraft} client={custApi} path="/me/chat/translate" />}
        <button onClick={() => send()} disabled={sending || !draft.trim()}
                data-testid="me-chat-send"
                className="h-11 w-11 rounded-full bg-gradient-to-b from-[#F0283A] to-[#D7102A] disabled:opacity-60 text-white flex items-center justify-center shrink-0 shadow-[0_6px_14px_rgba(225,29,46,0.35)] active:scale-95 transition-transform">
          <PaperPlaneRight size={20} weight="regular"/>
        </button>
      </div>
    </div>
  );
}

function Bubble({ m, trOn }) {
  if (m.kind === "system" || m.sender === "system") {
    return (
      <div className="flex justify-center" data-testid={`me-chat-msg-${m.id}`}>
        <div className="text-[11px] italic text-[#8A8780] text-center max-w-[80%]">
          {linkify(m.text)}
        </div>
      </div>
    );
  }
  const mine = m.sender === "customer";
  const sid = String(m.sender_id || "");
  const bot  = m.sender === "bot" || sid === "ai" || sid.startsWith("auto_ai");
  const copyText = async () => {
    try {
      await navigator.clipboard.writeText(m.text || "");
      toast.success("Copied");
    } catch { toast.error("Copy blocked by browser"); }
  };
  return (
    <div className={`flex group ${mine ? "justify-end" : "justify-start"}`}
         data-testid={`me-chat-msg-${m.id}`}>
      {!mine && (
        bot ? (
          <span className="mr-2 shrink-0 self-start rounded-full bg-white shadow-[0_4px_10px_rgba(17,24,39,0.1)]"><RigoAvatar size={32} ring={false}/></span>
        ) : (
          <div className="w-7 h-7 rounded-full flex items-center justify-center mr-2 bg-[#DDE7F1] text-[#1F3A57]">
            <User size={14} weight="fill"/>
          </div>
        )
      )}
      <div className={`relative max-w-[78%] rounded-[22px] px-4 py-2.5 text-[15px] ${
        mine
          ? "bg-[#E11D2E] text-white shadow-[0_6px_14px_rgba(225,29,46,0.22)]"
          : bot
            ? "bg-[#F3F4F6] text-[#111827]"
            : "bg-[#EFF6FF] text-[#15283B]"
      }`}>
        <button type="button"
                onClick={copyText}
                data-testid={`me-chat-copy-${m.id}`}
                title="Copy message"
                className={`absolute -top-2 ${mine ? "-left-2" : "-right-2"} opacity-0 group-hover:opacity-100 transition-opacity h-6 w-6 rounded-full border shadow-sm inline-flex items-center justify-center ${
                  mine
                    ? "bg-white text-[#DC2626] border-[#FEE2E2] hover:bg-[#FEE2E2]"
                    : "bg-white text-[#5C5A55] border-[#E5E2D9] hover:bg-[#F7F6F2]"
                }`}>
          <Copy size={12} weight="bold"/>
        </button>
        {!mine && !bot && (
          <div className={`text-[10px] uppercase tracking-[0.12em] mb-0.5 ${
            bot ? "text-[#DC2626]" : "text-[#1F3A57]"
          }`}>
            {m.sender_name}
          </div>
        )}
        <div className="whitespace-pre-wrap leading-snug">{linkify(m.text)}</div>
        {trOn && !mine && m.text && !String(m.id).startsWith("opt") && <TranslateMessage m={m} targets={["ml"]} client={custApi} path="/me/chat/translate"
          tone={bot ? "text-[#7F1D1D]" : "text-[#1F3A57]"} />}
        <div className={`text-[11px] mt-1 inline-flex items-center gap-1 ${mine ? "text-white/85" : "text-[#6B7280]"}`}>
          {new Date(m.created_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
          {mine && <Checks size={13} weight="bold"/>}
        </div>
      </div>
    </div>
  );
}
