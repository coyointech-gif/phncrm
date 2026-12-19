import React, { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Crown, X } from "@phosphor-icons/react";
import { custApi } from "../../lib/customerApi";
import { HC } from "../../components/membership/hc";

/** Happiness Club campaign popup — only shown when the backend says this customer is targeted. */
export default function MembershipPopup() {
  const [p, setP] = useState(null);
  const nav = useNavigate();
  useEffect(() => {
    if (window.location.pathname.startsWith("/me/membership")) return undefined;
    let iv;
    const busy = () => document.querySelector('[data-testid="me-loc-prompt"],[data-testid="me-payment-popup"],[role="dialog"]');
    const t = setTimeout(() => custApi.get("/me/membership/popup").then((r) => {
      if (!r.data?.show) return;
      if (!busy()) return setP(r.data);
      iv = setInterval(() => { if (!busy()) { clearInterval(iv); setP(r.data); } }, 1500);
    }).catch(() => {}), 2500);
    return () => { clearTimeout(t); clearInterval(iv); };
  }, []);
  useEffect(() => { if (p) custApi.post("/me/membership/popup/seen", { plan_code: p.plan_code || "" }).catch(() => {}); }, [p]);
  if (!p) return null;
  const close = () => { custApi.post("/me/membership/popup/dismiss").catch(() => {}); setP(null); };
  return (
    <div className="fixed inset-0 z-[85] bg-black/50 flex items-end sm:items-center justify-center p-4" data-testid="hc-popup">
      <div className="bg-white rounded-3xl w-full max-w-sm overflow-hidden shadow-2xl">
        <div className="relative p-6 text-white" style={{ background: `linear-gradient(135deg, ${HC.deep}, ${HC.green})` }}>
          {p.image_url && <img src={p.image_url} alt="" className="absolute inset-0 w-full h-full object-cover opacity-25" />}
          <button onClick={close} className="absolute top-3 right-3 w-8 h-8 rounded-full bg-white/20 grid place-items-center" data-testid="hc-popup-close"><X size={16} /></button>
          <Crown size={34} weight="fill" style={{ color: HC.gold }} className="relative" />
          <div className="relative text-[11px] uppercase tracking-[0.22em] mt-3" style={{ color: HC.goldSoft }}>Rescigo Happiness Club</div>
          <div className="relative text-2xl font-extrabold mt-1" data-testid="hc-popup-title">{p.title}</div>
        </div>
        <div className="p-6 space-y-4">
          <p className="text-[15px] text-[#3A3936]" data-testid="hc-popup-body">{p.body}</p>
          <div className="flex gap-2">
            <button onClick={close} className="flex-1 h-12 rounded-full border border-[#E5E2D9] text-sm font-semibold" data-testid="hc-popup-later">Maybe later</button>
            <button onClick={() => { setP(null); nav(`/me/membership?plan=${p.plan_id}`); }} className="flex-1 h-12 rounded-full text-sm font-bold"
              style={{ background: HC.gold, color: HC.deep }} data-testid="hc-popup-join">Join now</button>
          </div>
        </div>
      </div>
    </div>
  );
}
