import { custApi } from "./customerApi";
import { enablePush as enableFirebasePush, isPushSupported } from "./pushClient";

const SW_PATH = "/firebase-messaging-sw.js";
const urlB64 = (s) => {
  const pad = "=".repeat((4 - (s.length % 4)) % 4);
  const raw = atob((s + pad).replace(/-/g, "+").replace(/_/g, "/"));
  return Uint8Array.from([...raw].map((c) => c.charCodeAt(0)));
};

import { isNativeApp } from "./nativePush";

export const alertsPushSupported = () => !isNativeApp() && isPushSupported();
export const alertsPermission = () => (typeof Notification === "undefined" ? "unsupported" : Notification.permission);

/** Turn on phone alerts: Firebase when the office set it up, else standard browser push. */
export async function enableAlertsPush() {
  if (!isPushSupported()) throw new Error("This browser can't show phone alerts. On iPhone, add the app to your Home Screen first.");
  const { data: cfg } = await custApi.get("/me/alerts/push-config");
  if (cfg.mode === "firebase") return enableFirebasePush();
  const perm = await Notification.requestPermission();
  if (perm !== "granted") throw new Error("Notifications are blocked. Allow them in your browser settings.");
  const reg = await navigator.serviceWorker.register(SW_PATH);
  await navigator.serviceWorker.ready;
  let sub = await reg.pushManager.getSubscription();
  if (!sub) sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: urlB64(cfg.vapid_public_key) });
  await custApi.post("/me/alerts/webpush/subscribe", { subscription: sub.toJSON(), device_name: navigator.userAgent.slice(0, 100) });
  return { ok: true };
}

export const ALERTS_REFRESH = "me:alerts-refresh";
export const refreshAlerts = () => window.dispatchEvent(new CustomEvent(ALERTS_REFRESH));
