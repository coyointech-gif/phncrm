/**
 * MeReminderAlarm — customer-app alarm engine.
 *
 * Global component (mounted in MeLayout). Every 30s it evaluates active
 * pill reminders against `times_of_day` and fires an in-app alarm within
 * a ±60s window per HH:MM · date bucket (dedupe via localStorage).
 *
 * On fire:
 *   • Plays the tenant-published sound resolved by `/me/alarm-sound-for/medicine`
 *     (customer preference → tenant default → any active sound).
 *   • Shows a fullscreen modal with medicine name, loved-one, Snooze / Taken.
 *   • Also fires a browser Notification if permission is granted.
 *
 * NOTE: Ring while app closed → Phase 2 (Web Push + Service Worker).
 */
import React, { useCallback, useEffect, useRef, useState } from "react";
import { custApi, CUST_API_BASE } from "../../lib/customerApi";
import { Pill, BellRinging, ClockCounterClockwise, CheckCircle } from "@phosphor-icons/react";

const SNOOZE_MIN = 10;
const CHECK_EVERY_MS = 30_000;
const REFRESH_EVERY_MS = 5 * 60_000;   // reload reminders every 5 min
const FIRE_WINDOW_SEC = 60;            // fire within ±60s of the slot

const parseHM = (s) => {
  const m = (s || "").match(/^(\d{1,2}):(\d{2})/);
  if (!m) return null;
  return { h: Number(m[1]), m: Number(m[2]) };
};

const nowInWindow = (hm) => {
  const now = new Date();
  const target = new Date();
  target.setHours(hm.h, hm.m, 0, 0);
  return Math.abs((now - target) / 1000) <= FIRE_WINDOW_SEC;
};

const dedupeKey = (id, hm) => {
  const d = new Date().toISOString().slice(0, 10);
  const t = `${String(hm.h).padStart(2, "0")}${String(hm.m).padStart(2, "0")}`;
  return `alarm:${id}:${d}:${t}`;
};

// Ask browser notification permission the first time a customer session opens.
async function ensureNotifPermission() {
  if (typeof window === "undefined" || !("Notification" in window)) return;
  if (Notification.permission === "default") {
    try { await Notification.requestPermission(); } catch { /* ignore */ }
  }
}

async function fetchLovedOnes() {
  try {
    const r = await custApi.get("/me/loved-ones");
    const rows = r.data?.loved_ones || r.data || [];
    return Object.fromEntries(rows.map(l => [l.id, l]));
  } catch { return {}; }
}

async function fetchReminders() {
  try {
    const r = await custApi.get("/me/pill-reminders");
    return (r.data?.reminders || []).filter(x => x.active);
  } catch { return []; }
}

async function resolveSoundUrl(lovedOneId) {
  try {
    const suffix = lovedOneId ? `?loved_one_id=${encodeURIComponent(lovedOneId)}` : "";
    const r = await custApi.get(`/me/alarm-sound-for/medicine${suffix}`);
    const s = r.data?.sound;
    if (!s?.url) return null;
    return s.url.startsWith("/")
      ? `${CUST_API_BASE.replace(/\/api$/, "")}${s.url}`
      : s.url;
  } catch { return null; }
}

export default function MeReminderAlarm() {
  const [active, setActive] = useState(null);   // { reminder, loved_one, slot }
  const reminders = useRef([]);
  const lovedOnes = useRef({});
  const audioRef = useRef(null);
  const snoozedUntil = useRef({});               // key → epoch ms

  const load = useCallback(async () => {
    reminders.current = await fetchReminders();
    lovedOnes.current = await fetchLovedOnes();
  }, []);

  useEffect(() => {
    ensureNotifPermission();
    load();
    const refresh = setInterval(load, REFRESH_EVERY_MS);
    return () => clearInterval(refresh);
  }, [load]);

  const fire = useCallback(async (reminder, slot) => {
    const key = dedupeKey(reminder.id, slot);
    const snoozeUntil = snoozedUntil.current[key];
    if (snoozeUntil && Date.now() < snoozeUntil) return;
    if (localStorage.getItem(key) === "done") return;

    setActive({
      reminder,
      loved_one: lovedOnes.current[reminder.loved_one_id] || null,
      slot,
      key,
    });

    // Resolve sound per-loved-one every fire (so per-profile choices apply)
    const url = await resolveSoundUrl(reminder.loved_one_id);
    if (url) {
      try {
        const audio = new Audio(url);
        audio.loop = false;
        let plays = 0;
        audio.addEventListener("ended", () => {
          plays += 1;
          if (plays < 3) audio.play().catch(() => {});
        });
        audio.play().catch(() => {});
        audioRef.current = audio;
      } catch { /* noop */ }
    }

    // Browser notification (mostly for tabs in background)
    try {
      if (Notification.permission === "granted") {
        const n = new Notification("Medicine time", {
          body: `${reminder.medicine_name}${reminder.dosage ? ` · ${reminder.dosage}` : ""}`,
          icon: "/brand/rescigo-mark-128.png",
          tag: `pill-${reminder.id}-${slot.h}-${slot.m}`,
          renotify: true,
        });
        n.onclick = () => { window.focus(); n.close(); };
      }
    } catch { /* noop */ }
  }, []);

  // Ticker
  useEffect(() => {
    const tick = () => {
      if (active) return;   // already firing
      const now = new Date();
      const today = now.toISOString().slice(0, 10);
      for (const r of reminders.current) {
        if (r.start_date && today < r.start_date) continue;
        if (r.end_date && today > r.end_date) continue;
        for (const t of (r.times_of_day || [])) {
          const hm = parseHM(t);
          if (!hm) continue;
          if (!nowInWindow(hm)) continue;
          fire(r, hm);
          return;
        }
      }
    };
    tick(); // run once immediately
    const iv = setInterval(tick, CHECK_EVERY_MS);
    return () => clearInterval(iv);
  }, [active, fire]);

  const stopAudio = () => {
    if (audioRef.current) {
      audioRef.current.pause();
      audioRef.current.currentTime = 0;
      audioRef.current = null;
    }
  };

  const markDone = () => {
    if (active) localStorage.setItem(active.key, "done");
    stopAudio();
    setActive(null);
  };
  const snooze = () => {
    if (active) snoozedUntil.current[active.key] = Date.now() + SNOOZE_MIN * 60_000;
    stopAudio();
    setActive(null);
  };

  if (!active) return null;

  return (
    <div className="fixed inset-0 z-[70] bg-black/70 backdrop-blur-sm flex items-center justify-center p-4"
         data-testid="me-alarm-modal">
      <div className="w-full max-w-sm bg-white rounded-3xl overflow-hidden shadow-2xl animate-alarm-pop">
        <div className="relative bg-gradient-to-br from-[#DC2626] to-[#7F1D1D] text-white px-6 py-6 text-center">
          <div className="absolute inset-0 opacity-20 pointer-events-none">
            <div className="w-full h-full bg-[radial-gradient(circle_at_20%_10%,rgba(255,255,255,0.4),transparent_45%)]"/>
          </div>
          <div className="relative inline-flex items-center justify-center w-16 h-16 rounded-full bg-white/15 ring-2 ring-white/30 animate-ring-shake">
            <BellRinging size={32} weight="fill"/>
          </div>
          <div className="relative mt-3 text-[10px] uppercase tracking-[0.28em] font-bold text-white/80">Medicine time</div>
          <div className="relative mt-1 font-display font-black text-2xl leading-tight" data-testid="me-alarm-med">
            {active.reminder.medicine_name}
          </div>
          {active.reminder.dosage && (
            <div className="relative mt-1 text-sm text-white/90">Dose · {active.reminder.dosage}</div>
          )}
          <div className="relative mt-3 text-[11px] text-white/80">
            {String(active.slot.h).padStart(2,"0")}:{String(active.slot.m).padStart(2,"0")}
            {active.loved_one?.name ? ` · ${active.loved_one.name}` : ""}
          </div>
        </div>

        <div className="p-4 space-y-2">
          <button onClick={markDone} data-testid="me-alarm-taken"
            className="w-full h-12 bg-[#DC2626] hover:bg-[#B91C1C] text-white rounded-2xl font-bold text-sm inline-flex items-center justify-center gap-2">
            <CheckCircle size={16} weight="fill"/> I've taken it
          </button>
          <button onClick={snooze} data-testid="me-alarm-snooze"
            className="w-full h-12 bg-white border border-[#E5E2D9] text-[#111827] rounded-2xl font-bold text-sm inline-flex items-center justify-center gap-2">
            <ClockCounterClockwise size={16} weight="bold"/> Snooze {SNOOZE_MIN} min
          </button>
        </div>
      </div>

      <style>{`
        @keyframes alarmPop {
          0%   { transform: scale(0.9); opacity: 0; }
          60%  { transform: scale(1.04); opacity: 1; }
          100% { transform: scale(1);    opacity: 1; }
        }
        .animate-alarm-pop { animation: alarmPop 0.35s ease-out; }
        @keyframes ringShake {
          0%, 100% { transform: rotate(0); }
          15%      { transform: rotate(-14deg); }
          30%      { transform: rotate(12deg); }
          45%      { transform: rotate(-8deg); }
          60%      { transform: rotate(8deg); }
          75%      { transform: rotate(-3deg); }
        }
        .animate-ring-shake { animation: ringShake 1s ease-in-out infinite; }
      `}</style>
    </div>
  );
}
