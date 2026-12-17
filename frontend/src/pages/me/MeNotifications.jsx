import React, { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { Checks, BellSlash } from "@phosphor-icons/react";
import { custApi } from "../../lib/customerApi";
import { ALERTS_REFRESH, refreshAlerts } from "../../lib/alertsPush";
import { BackButton } from "../../components/BackButton";
import { AlertIcon, timeAgo } from "./alertMeta";
import { PushPromptCard } from "./AlertsPushPrompt";
import { isMuted, setMuted, playAlertSound } from "../../lib/alertSound";
import { SpeakerHigh, SpeakerSlash } from "@phosphor-icons/react";

const SoundToggle = () => {
  const [m, setM] = useState(isMuted());
  const flip = () => { setMuted(!m); setM(!m); if (m) playAlertSound({ slot: "gentle", force: true }); };
  return (
    <button type="button" onClick={flip} data-testid="alerts-sound-toggle"
      className="w-full flex items-center gap-3 rounded-[18px] border border-[#E5E7EB] bg-white px-4 py-3 text-left mb-3">
      {m ? <SpeakerSlash size={20} className="text-[#6B7280]"/> : <SpeakerHigh size={20} weight="fill" className="text-[#E11D2E]"/>}
      <span className="flex-1"><span className="block text-[14px] font-semibold text-[#0B1340]">Alert sounds {m ? "off" : "on"}</span>
        <span className="block text-[12px] text-[#6B7280]">Plays while the app is open. Tap to {m ? "turn on" : "mute"}.</span></span>
    </button>
  );
};

const dayLabel = (iso) => {
  const d = new Date(iso); const t = new Date();
  const y = new Date(); y.setDate(t.getDate() - 1);
  if (d.toDateString() === t.toDateString()) return "Today";
  if (d.toDateString() === y.toDateString()) return "Yesterday";
  return d.toLocaleDateString("en-IN", { weekday: "short", day: "2-digit", month: "short", year: "numeric" });
};

const AlertRow = ({ a, onOpen }) => (
  <button type="button" onClick={() => onOpen(a)} data-testid={`alert-row-${a.id}`}
          className={`w-full text-left flex gap-3 p-3.5 rounded-[20px] border transition-colors active:scale-[0.99] ${a.read_at ? "bg-white border-[#F3F4F6]" : "bg-[#FFF7F7] border-[#FECACA]"}`}>
    <AlertIcon a={a}/>
    <span className="flex-1 min-w-0">
      <span className="flex items-center gap-2">
        <span className={`text-[14px] text-[#0B1340] truncate ${a.read_at ? "font-semibold" : "font-bold"}`}>{a.title}</span>
        {!a.read_at && <span className="w-2 h-2 rounded-full bg-[#E11D2E] shrink-0" data-testid={`alert-unread-${a.id}`}/>}
        {a.action_required && <span className="ml-auto text-[10px] font-bold uppercase tracking-wider text-[#B42318] bg-[#FEE2E2] rounded-full px-2 py-0.5 shrink-0">Action</span>}
      </span>
      <span className="block text-[13px] text-[#374151] leading-snug mt-0.5">{a.body}</span>
      {a.next_step && <span className="block text-[12px] text-[#6B7280] mt-1">Next: {a.next_step}</span>}
      <span className="flex items-center gap-2 mt-1.5 text-[11px] text-[#9CA3AF]">
        <span>{timeAgo(a.created_at)}</span>
        {a.action_label && <span className="text-[#E11D2E] font-semibold">{a.action_label} →</span>}
      </span>
    </span>
  </button>
);

export default function MeNotifications() {
  const [items, setItems] = useState(null);
  const [unread, setUnread] = useState(0);
  const [more, setMore] = useState(false);
  const nav = useNavigate();
  const load = useCallback(() => custApi.get("/me/alerts", { params: { limit: 30 } }).then((r) => {
    setItems(r.data.items); setUnread(r.data.unread); setMore(r.data.has_more);
  }).catch(() => setItems([])), []);
  useEffect(() => {
    load();
    window.addEventListener(ALERTS_REFRESH, load);
    return () => window.removeEventListener(ALERTS_REFRESH, load);
  }, [load]);
  const loadMore = () => custApi.get("/me/alerts", { params: { limit: 30, before: items[items.length - 1].created_at } })
    .then((r) => { setItems((x) => [...x, ...r.data.items]); setMore(r.data.has_more); });
  const open = async (a) => {
    if (!a.read_at) await custApi.post(`/me/alerts/${a.id}/read`).catch(() => {});
    refreshAlerts();
    if (a.link) nav(a.link);
  };
  const readAll = async () => {
    await custApi.post("/me/alerts/read-all");
    toast.success("All marked as read");
    load(); refreshAlerts();
  };
  const groups = [];
  (items || []).forEach((a) => {
    const k = dayLabel(a.created_at);
    if (!groups.length || groups[groups.length - 1].k !== k) groups.push({ k, rows: [] });
    groups[groups.length - 1].rows.push(a);
  });
  return (
    <div className="px-4 py-4 space-y-4" data-testid="me-notifications">
      <div className="flex items-center gap-2">
        <BackButton testid="alerts-back"/>
        <div className="flex-1">
          <h1 className="font-display font-black text-[24px] text-[#0B1340] leading-tight">Notifications</h1>
          <div className="text-[12px] text-[#6B7280]" data-testid="alerts-unread-label">{unread ? `${unread} unread` : "You're all caught up"}</div>
        </div>
        {unread > 0 && (
          <button type="button" onClick={readAll} data-testid="alerts-read-all"
                  className="inline-flex items-center gap-1.5 text-[13px] font-semibold text-[#E11D2E] px-3 py-2 rounded-full bg-[#FFF1F2] active:scale-95 transition-transform">
            <Checks size={16}/> Mark all as read
          </button>
        )}
      </div>
      <PushPromptCard/>
      <SoundToggle/>
      {items === null ? <div className="text-sm text-[#6B7280] py-8 text-center">Loading…</div>
        : items.length === 0 ? (
          <div className="text-center py-14 text-[#6B7280]" data-testid="alerts-empty">
            <BellSlash size={40} className="mx-auto text-[#D1D5DB]"/>
            <div className="mt-2 text-sm">No notifications yet. Booking, partner and payment updates will show up here.</div>
          </div>
        ) : groups.map((g) => (
          <section key={g.k} className="space-y-2" data-testid={`alerts-day-${g.k.replace(/\W+/g, "-").toLowerCase()}`}>
            <div className="text-[11px] uppercase tracking-[0.18em] text-[#9CA3AF] font-semibold px-1">{g.k}</div>
            {g.rows.map((a) => <AlertRow key={a.id} a={a} onOpen={open}/>)}
          </section>
        ))}
      {more && <button type="button" onClick={loadMore} data-testid="alerts-load-more" className="w-full py-3 text-[13px] font-semibold text-[#E11D2E]">Show older</button>}
    </div>
  );
}
