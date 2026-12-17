import React, { useEffect, useState } from "react";
import { Lightning, Hourglass, Fire, CalendarX, Sparkle, UsersThree, ArrowRight } from "@phosphor-icons/react";
import { api } from "../../lib/api";
import { custApi } from "../../lib/customerApi";

export const TONES = {
  amber: { bg: "#FFF8E6", bd: "#FCD9A0", fg: "#8A5A00", Icon: Sparkle },
  orange: { bg: "#FFF1E6", bd: "#FDC9A0", fg: "#9A3412", Icon: Hourglass },
  deep: { bg: "#FFEDE5", bd: "#FBB59A", fg: "#B4380F", Icon: Fire },
  red: { bg: "#FDECEC", bd: "#F5B5B8", fg: "#B4141F", Icon: CalendarX },
  none: { bg: "#EEF6EE", bd: "#CDE3CB", fg: "#2D5A27", Icon: Lightning },
};

const fmt = (d) => new Date(`${d}T00:00:00`).toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" });

/** The soft message strip shown under a picked date. */
export const NoticeStrip = ({ tone = "none", message, children, testid = "booking-notice" }) => {
  const t = TONES[tone] || TONES.none;
  return (
    <div className="rounded-xl border px-3 py-2.5 text-[13px] animate-in fade-in slide-in-from-top-1 duration-300" style={{ background: t.bg, borderColor: t.bd, color: t.fg }} data-testid={testid}>
      <div className="flex items-center gap-2 font-medium"><t.Icon size={16} weight="fill" className={tone === "deep" ? "animate-pulse" : ""} /><span data-testid={`${testid}-text`}>{message}</span></div>
      {children}
    </div>
  );
};

/** mode="customer" → /me/booking-status with next-date chips; mode="staff" → counts + override hint. */
export const BookingNotice = ({ mode = "customer", date, customerId, onPick }) => {
  const [s, setS] = useState(null);
  useEffect(() => {
    setS(null);
    if (!date || (mode === "staff" && !customerId)) return undefined;
    let live = true;
    const req = mode === "staff" ? api.get("/booking-status", { params: { customer_id: customerId, date } }) : custApi.get("/me/booking-status", { params: { date } });
    req.then((r) => live && setS(r.data)).catch(() => {});
    return () => { live = false; };
  }, [mode, date, customerId]);
  if (!s || (!s.message && mode === "customer")) return null;
  const closed = s.state !== "open";
  return (
    <NoticeStrip tone={s.tone} message={s.message || "Open for bookings"} testid={`booking-notice-${mode}`}>
      {mode === "staff" && s.allowed != null && (
        <div className="mt-1.5 flex items-center gap-1.5 text-[12px] opacity-90" data-testid="booking-notice-counts">
          <UsersThree size={13} />Customer {s.customer} · Staff {s.staff} · <b>{s.state === "blocked" ? `${s.total} · day closed` : `${s.total} of ${s.allowed}`}</b>
          {closed && <span className="ml-1">— you can still book; you'll be asked to confirm an override.</span>}
        </div>
      )}
      {closed && s.next_open?.length > 0 && onPick && (
        <div className="mt-2 flex flex-wrap items-center gap-1.5">
          <span className="text-[12px] opacity-80">Next open dates:</span>
          {s.next_open.map((d) => (
            <button key={d} type="button" onClick={() => onPick(d)} data-testid={`booking-next-${d}`}
              className="inline-flex items-center gap-1 h-7 px-2.5 rounded-full bg-white border text-[12px] font-semibold hover:-translate-y-0.5 transition-transform" style={{ borderColor: "currentColor" }}>
              {fmt(d)}<ArrowRight size={11} />
            </button>
          ))}
        </div>
      )}
    </NoticeStrip>
  );
};
