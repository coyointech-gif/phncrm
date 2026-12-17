// Built-in notification sounds made with WebAudio (no files) + custom MP3 playback with a user mute switch.
const MUTE_KEY = "rx_alert_sound_muted";
export const isMuted = () => localStorage.getItem(MUTE_KEY) === "1";
export const setMuted = (v) => localStorage.setItem(MUTE_KEY, v ? "1" : "0");

const NOTES = {
  soft_bell: [[880, 0, 0.9]],
  gentle: [[660, 0, 0.35], [880, 0.18, 0.45]],
  double_bell: [[988, 0, 0.5], [988, 0.32, 0.6]],
  success: [[523, 0, 0.25], [659, 0.12, 0.25], [784, 0.24, 0.5]],
  alert: [[740, 0, 0.18], [554, 0.2, 0.18], [740, 0.4, 0.18], [554, 0.6, 0.3]],
};

let ctx;
export function playBuiltin(slot = "gentle", volume = 0.8) {
  try {
    ctx = ctx || new (window.AudioContext || window.webkitAudioContext)();
    const t0 = ctx.currentTime + 0.02;
    (NOTES[slot] || NOTES.gentle).forEach(([f, at, dur]) => {
      const o = ctx.createOscillator();
      const g = ctx.createGain();
      o.type = slot === "alert" ? "triangle" : "sine";
      o.frequency.value = f;
      g.gain.setValueAtTime(0.0001, t0 + at);
      g.gain.exponentialRampToValueAtTime(0.25 * volume, t0 + at + 0.02);
      g.gain.exponentialRampToValueAtTime(0.0001, t0 + at + dur);
      o.connect(g).connect(ctx.destination);
      o.start(t0 + at);
      o.stop(t0 + at + dur + 0.05);
    });
  } catch { /* audio blocked */ }
}

export function playAlertSound({ url, slot, volume = 0.8, maxSec = 8, force = false } = {}) {
  if (!force && (isMuted() || (typeof Notification !== "undefined" && Notification.permission === "denied"))) return;
  if (!url) return playBuiltin(slot, volume);
  const src = url.startsWith("http") ? url : `${process.env.REACT_APP_BACKEND_URL}${url}`;
  const a = new Audio(src);
  a.volume = Math.max(0, Math.min(1, volume));
  a.play().catch(() => playBuiltin(slot, volume));
  setTimeout(() => a.pause(), maxSec * 1000);
}
