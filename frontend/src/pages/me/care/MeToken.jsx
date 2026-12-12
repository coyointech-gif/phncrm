import React, { useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import { custApi } from "../../../lib/customerApi";
import { BackButton } from "../../../components/BackButton";

/** /me/care/token/:bid — live clinic token tracking. */
export default function MeToken() {
  const { bid } = useParams();
  const [t, setT] = useState(null);
  useEffect(() => {
    const tick = () => custApi.get(`/me/care/token/${bid}`).then((r) => setT(r.data)).catch(() => {});
    tick();
    const id = setInterval(tick, 10000);
    return () => clearInterval(id);
  }, [bid]);
  if (!t) return <div className="p-6 text-sm" data-testid="token-loading">Loading token…</div>;
  const late = t.queue_status === "break";
  const pct = t.token_no ? Math.min(100, Math.round((t.now_serving / t.token_no) * 100)) : 0;
  const C = 2 * Math.PI * 54;
  const label = { booked: "Booked", checked_in: "Checked in", in_consult: "Doctor is calling you", done: "Done", no_show: "Marked no-show", skipped: "Skipped — please meet the desk" }[t.my_status] || t.my_status;
  return (
    <div className="px-4 py-5 font-body pb-24" data-testid="token-page">
      <BackButton fallback="/me/care/consults" />
      <div className="mt-4 rounded-3xl bg-white border p-6 text-center">
        <div className="text-xs uppercase tracking-widest text-[#999]">{t.doctor} · {t.date}</div>
        <div className="relative w-40 h-40 mx-auto mt-4">
          <svg viewBox="0 0 120 120" className="w-full h-full -rotate-90">
            <circle cx="60" cy="60" r="54" stroke="#F4F4F5" strokeWidth="10" fill="none" />
            <circle cx="60" cy="60" r="54" stroke={late ? "#F59E0B" : "#16A34A"} strokeWidth="10" fill="none" strokeDasharray={C} strokeDashoffset={C - (C * pct) / 100} strokeLinecap="round" />
          </svg>
          <div className="absolute inset-0 flex flex-col items-center justify-center">
            <div className="text-[10px] text-[#999]">YOUR TOKEN</div>
            <div className="text-5xl font-bold" data-testid="token-number">#{t.token_no}</div>
          </div>
        </div>
        <div className="mt-4 text-sm" data-testid="token-summary">
          Now serving <b data-testid="token-now-serving">#{t.now_serving || "—"}</b> · You are #{t.token_no} · {t.ahead > 0 ? `~${t.eta_min} min` : "Your turn is next"}
        </div>
        <div className={`mt-2 inline-block text-xs px-3 py-1 rounded-full ${t.my_status === "in_consult" ? "bg-[#DC2626] text-white" : "bg-[#F4F4F5]"}`} data-testid="token-status">{label}</div>
        <div className="text-[11px] text-[#999] mt-3">{t.queue_status === "not_started" || !t.queue_status ? "Session hasn't started yet. " : late ? "Doctor is on a short break. " : ""}Times are approximate and update live.</div>
      </div>
    </div>
  );
}
