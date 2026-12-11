import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Recycle, X, ArrowRight } from "@phosphor-icons/react";
import { custApi } from "../../lib/customerApi";

/** Pop-up for quick health sign-ups: every 3 days (max 5) until they complete their profile. */
export default function ProfileReminderPopup() {
  const [info, setInfo] = useState(null);
  useEffect(() => {
    custApi.get("/me/profile-reminder").then((r) => { if (r.data.show) setInfo(r.data); }).catch(() => {});
  }, []);
  if (!info) return null;
  const close = () => { custApi.post("/me/profile-reminder/seen").catch(() => {}); setInfo(null); };
  return (
    <div className="fixed inset-0 z-[1500] bg-black/40 flex items-end sm:items-center justify-center p-0 sm:p-4" data-testid="profile-reminder-popup">
      <div className="w-full max-w-[460px] bg-white rounded-t-3xl sm:rounded-3xl overflow-hidden shadow-2xl animate-[fadeIn_.25s_ease-out]">
        <div className="relative bg-gradient-to-br from-[#E11D2E] to-[#9F1239] text-white px-5 pt-6 pb-7">
          <button onClick={close} className="absolute right-3 top-3 p-1.5 rounded-full bg-white/15" data-testid="profile-reminder-close" aria-label="Close"><X size={18}/></button>
          <div className="w-14 h-14 rounded-2xl bg-white/15 ring-1 ring-white/25 flex items-center justify-center"><Recycle size={28} weight="fill"/></div>
          <div className="mt-4 font-display font-black text-[22px] leading-tight">Unlock waste-management services</div>
          <div className="mt-1 text-[13px] text-white/85">Biomedical waste pickups, bags and hygiene services are one step away.</div>
        </div>
        <div className="p-5 space-y-3">
          <p className="text-[14px] text-[#4B5563]">Complete your profile once — address, ward and waste details. Our office verifies it and pickups unlock.</p>
          <Link to="/register?complete=1" onClick={close} data-testid="profile-reminder-complete"
                className="w-full h-12 rounded-full bg-[#E11D2E] text-white font-bold inline-flex items-center justify-center gap-2">
            Complete profile <ArrowRight size={18} weight="bold"/></Link>
          <button onClick={close} className="w-full text-[13px] font-semibold text-[#6B7280]" data-testid="profile-reminder-later">Remind me later</button>
        </div>
      </div>
    </div>
  );
}
