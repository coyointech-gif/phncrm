import { custApi } from "./customerApi";

const cap = () => window.Capacitor;
export const isNativeApp = () => !!cap()?.isNativePlatform?.();
const plugin = () => (isNativeApp() && cap().isPluginAvailable?.("PushNotifications") ? cap().Plugins.PushNotifications : null);

const CHANNELS = [
  { id: "rescigo_alarms", name: "Bookings & pickups", importance: 5 },
  { id: "rescigo_chat", name: "Chat & care", importance: 4 },
  { id: "rescigo_promo", name: "Offers & news", importance: 3 },
];

let started = false;

/** Rescigo Android app: ask for notification permission, register with Firebase, save the token, open taps in-app. */
export async function startNativePush(navigate) {
  const P = plugin();
  if (!P || started) return false;
  started = true;
  for (const c of CHANNELS) await P.createChannel({ ...c, visibility: 1, vibration: true }).catch(() => {});
  await P.addListener("registration", (t) => {
    custApi.post("/me/push/register", { token: t.value, platform: "android", device_name: "Rescigo Android app" }).catch(() => {});
  });
  await P.addListener("pushNotificationActionPerformed", (a) => {
    const url = a?.notification?.data?.open_url || "/me/notifications";
    if (url.startsWith("https://")) {
      try { const u = new URL(url); if (u.hostname.endsWith("rescigo.in")) return navigate(u.pathname + u.search); } catch { /* ignore */ }
      window.location.href = url;
    } else navigate(url);
  });
  let perm = await P.checkPermissions();
  if (perm.receive === "prompt" || perm.receive === "prompt-with-rationale") perm = await P.requestPermissions();
  if (perm.receive !== "granted") return false;
  await P.register();
  return true;
}
