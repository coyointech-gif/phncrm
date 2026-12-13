import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Lightning, Buildings, VideoCamera, ClipboardText, Heartbeat } from "@phosphor-icons/react";
import { custApi } from "../../lib/customerApi";

/** Health hub hero: Consult now + clinic/video booking entry points. */
export const CareHero = () => {
  const [meta, setMeta] = useState(null);
  useEffect(() => { custApi.get("/me/care/instant/meta").then((r) => setMeta(r.data)).catch(() => {}); }, []);
  return (
    <div className="px-4 mt-4" data-testid="care-hero">
      {meta?.enabled && (
        <Link to="/me/care/now" className="block rounded-3xl bg-[#DC2626] text-white p-5 shadow-lg active:scale-[0.99] transition-transform" data-testid="consult-now-card">
          <div className="flex items-center gap-2 text-xs uppercase tracking-widest opacity-90"><Lightning size={14} weight="fill" /> Consult now</div>
          <div className="text-2xl font-semibold mt-1 leading-tight">Talk to a doctor in minutes</div>
          <div className="text-sm opacity-90 mt-1" data-testid="consult-now-online-count">
            <span className="inline-block w-2 h-2 rounded-full bg-green-300 mr-1.5 animate-pulse" />{meta.online_total} doctors online
          </div>
          <div className="flex gap-2 mt-3 overflow-x-auto no-scrollbar">
            {meta.specialties.map((s) => (
              <span key={s.name} className="shrink-0 text-xs bg-white/15 px-3 py-1 rounded-full">{s.name}</span>
            ))}
          </div>
        </Link>
      )}
      <div className="grid grid-cols-4 gap-2 mt-3">
        {[["Clinic visit", "/me/health/doctors?mode=clinic", Buildings, "book-clinic-link"],
          ["Video consult", "/me/health/doctors?mode=teleconsult", VideoCamera, "book-video-link"],
          ["My consults", "/me/care/consults", ClipboardText, "my-consults-link"],
          ["Health record", "/me/care/timeline", Heartbeat, "health-record-link"]].map(([l, to, I, t]) => (
          <Link key={t} to={to} data-testid={t} className="rounded-2xl bg-white border border-[#F1E5E5] p-3 text-center active:scale-95 transition-transform">
            <I size={22} className="mx-auto text-[#DC2626]" />
            <div className="text-xs font-medium mt-1">{l}</div>
          </Link>
        ))}
      </div>
    </div>
  );
};
