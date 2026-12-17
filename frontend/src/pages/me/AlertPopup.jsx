import React, { useCallback, useEffect, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { X } from "@phosphor-icons/react";
import { custApi } from "../../lib/customerApi";
import { ALERTS_REFRESH, refreshAlerts } from "../../lib/alertsPush";
import { AlertIcon } from "./alertMeta";
import { playAlertSound } from "../../lib/alertSound";

const LAST = "rx_last_alert_sound";
// Chime once for each new collection alert while the app is open.
const chimeNew = (items) => {
  const a = items?.[0];
  if (!a || !a.wc_key) return;
  const last = localStorage.getItem(LAST);
  localStorage.setItem(LAST, a.id);
  if (last && last !== a.id && !a.read_at && Date.now() - new Date(a.created_at) < 10 * 60000) {
    playAlertSound({ url: a.sound_url, slot: a.sound_slot, volume: a.sound_volume ?? 0.8 });
  }
};

// Don't interrupt payments, checkout or typing in chat.
const QUIET = ["/me/checkout", "/me/chat", "/me/hygiene/bags", "/me/pay", "/me/requests"];

/** Pop-up for important alerts while the app is open; each alert pops once. */
export default function AlertPopup() {
  const [a, setA] = useState(null);
  const shown = React.useRef(null);
  const hold = React.useRef(0);
  const loc = useLocation();
  const nav = useNavigate();
  const quiet = QUIET.some((p) => loc.pathname.startsWith(p));
  const check = useCallback(() => {
    if (document.hidden) return;
    custApi.get("/me/alerts", { params: { limit: 1 } }).then((r) => chimeNew(r.data.items)).catch(() => {});
    if (quiet || a || Date.now() < hold.current) return;
    custApi.get("/me/alerts/popups").then((r) => {
      const next = r.data.items?.[0];
      if (next) setA(next);
    }).catch(() => {});
  }, [quiet, a]);
  useEffect(() => {
    check();
    const iv = setInterval(check, 20000);
    window.addEventListener(ALERTS_REFRESH, check);
    return () => { clearInterval(iv); window.removeEventListener(ALERTS_REFRESH, check); };
  }, [check]);
  shown.current = a;
  useEffect(() => {
    const cur = shown.current;
    if (cur) { hold.current = Date.now() + 20000; custApi.post(`/me/alerts/${cur.id}/popup-seen`).catch(() => {}); setA(null); }
  }, [loc.pathname]);
  if (!a) return null;
  const close = () => { custApi.post(`/me/alerts/${a.id}/popup-seen`).catch(() => {}); setA(null); };
  const act = async () => {
    await custApi.post(`/me/alerts/${a.id}/read`).catch(() => {});
    refreshAlerts();
    close();
    if (a.link) nav(a.link);
  };
  return (
    <div className="fixed z-[60] top-3 left-1/2 -translate-x-1/2 w-[calc(100%-24px)] max-w-[436px] animate-[popIn_.28s_ease-out]" data-testid="alert-popup" role="alertdialog">
      <div className="bg-white rounded-[22px] border border-[#FECACA] shadow-[0_18px_40px_rgba(17,24,39,0.18)] p-4">
        <div className="flex gap-3">
          <AlertIcon a={a}/>
          <div className="flex-1 min-w-0">
            <div className="font-display font-bold text-[15px] text-[#0B1340]" data-testid="alert-popup-title">{a.title}</div>
            <div className="text-[13px] text-[#374151] leading-snug mt-0.5" data-testid="alert-popup-body">{a.body}</div>
            {a.next_step && <div className="text-[12px] text-[#6B7280] mt-1">Next: {a.next_step}</div>}
          </div>
          <button type="button" onClick={close} aria-label="Dismiss" data-testid="alert-popup-close" className="self-start p-1 text-[#9CA3AF]"><X size={16}/></button>
        </div>
        <div className="flex gap-2 mt-3">
          <button type="button" onClick={close} data-testid="alert-popup-later" className="flex-1 py-2.5 rounded-full bg-[#F3F4F6] text-[13px] font-semibold text-[#374151]">Later</button>
          <button type="button" onClick={act} data-testid="alert-popup-action" className="flex-1 py-2.5 rounded-full bg-[#E11D2E] text-white text-[13px] font-semibold active:scale-95 transition-transform">{a.action_label || "View details"}</button>
        </div>
      </div>
      <style>{`@keyframes popIn{from{opacity:0;transform:translate(-50%,-12px)}to{opacity:1;transform:translate(-50%,0)}}`}</style>
    </div>
  );
}
