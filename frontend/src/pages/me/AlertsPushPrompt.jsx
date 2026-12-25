import React, { useState } from "react";
import { toast } from "sonner";
import { BellRinging, X } from "@phosphor-icons/react";
import { enableAlertsPush, alertsPushSupported, alertsPermission, refreshAlerts } from "../../lib/alertsPush";
import { isNativeApp } from "../../lib/nativePush";

/** Soft-ask card that turns on lock-screen alerts. Hidden once allowed. */
export const PushPromptCard = ({ compact = false, onDone }) => {
  const [busy, setBusy] = useState(false);
  const [perm, setPerm] = useState(alertsPermission());
  if (isNativeApp() || (perm === "granted" && localStorage.getItem("rescigo:alerts-push") === "on")) return null;
  const blocked = perm === "denied";
  const turnOn = async () => {
    setBusy(true);
    try {
      await enableAlertsPush();
      localStorage.setItem("rescigo:alerts-push", "on");
      toast.success("Phone alerts are on");
      setPerm("granted");
      refreshAlerts();
      onDone?.();
    } catch (e) { toast.error(e.message || "Couldn't turn on alerts"); setPerm(alertsPermission()); }
    setBusy(false);
  };
  return (
    <div className={`rounded-[20px] border border-[#FECACA] bg-gradient-to-br from-[#FFF1F2] to-white ${compact ? "p-3" : "p-4"} flex items-center gap-3`} data-testid="alerts-push-card">
      <span className="w-11 h-11 rounded-2xl bg-[#E11D2E] text-white grid place-items-center shrink-0"><BellRinging size={22} weight="fill"/></span>
      <div className="flex-1 min-w-0">
        <div className="font-display font-bold text-[15px] text-[#0B1340]">Get alerts on your phone</div>
        <div className="text-[12px] text-[#6B7280] leading-snug">
          {!alertsPushSupported() ? "On iPhone, add Rescigo to your Home Screen, then turn this on."
            : blocked ? "Alerts are blocked. Allow notifications for this site in your browser settings."
            : "See pickup, partner and payment updates on your lock screen."}
        </div>
      </div>
      {alertsPushSupported() && !blocked && (
        <button type="button" onClick={turnOn} disabled={busy} data-testid="alerts-push-enable"
                className="px-3.5 py-2 rounded-full bg-[#E11D2E] text-white text-[13px] font-semibold active:scale-95 transition-transform disabled:opacity-60">
          {busy ? "…" : "Turn on"}
        </button>
      )}
    </div>
  );
};

/** One-time bottom sheet asking to turn on phone alerts (re-asks after 14 days). */
export const PushPromptSheet = () => {
  const key = "rescigo:alerts-ask-at";
  const due = () => {
    if (!alertsPushSupported() || alertsPermission() !== "default") return false;
    const at = Number(localStorage.getItem(key) || 0);
    return Date.now() - at > 14 * 864e5;
  };
  const [open, setOpen] = useState(() => due());
  if (!open) return null;
  const close = () => { localStorage.setItem(key, String(Date.now())); setOpen(false); };
  return (
    <div className="fixed inset-0 z-[55] bg-black/30 flex items-end justify-center" onClick={close} data-testid="alerts-push-sheet">
      <div className="w-full max-w-[460px] bg-white rounded-t-[28px] p-5 pb-8 space-y-3 animate-[slideUp_.25s_ease-out]" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-center justify-between">
          <div className="font-display font-black text-[18px] text-[#0B1340]">Never miss an update</div>
          <button type="button" onClick={close} aria-label="Not now" data-testid="alerts-push-sheet-close" className="p-1.5 text-[#6B7280]"><X size={18}/></button>
        </div>
        <p className="text-[13px] text-[#374151]">We'll tell you when your partner is on the way, when a schedule changes and when a payment goes through, even when the app is closed.</p>
        <PushPromptCard compact onDone={close}/>
        <button type="button" onClick={close} className="w-full text-center text-[13px] text-[#6B7280] py-1" data-testid="alerts-push-sheet-later">Not now</button>
      </div>
      <style>{`@keyframes slideUp{from{transform:translateY(100%)}to{transform:translateY(0)}}`}</style>
    </div>
  );
};
