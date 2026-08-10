/**
 * Push client — registers the Firebase Messaging service worker, obtains an
 * FCM token and syncs it with the backend. Also exposes a helper to send a
 * test push.
 *
 * Fails soft: if the browser doesn't support notifications, or the tenant
 * hasn't set up Firebase, nothing happens (except a console note).
 */
import { custApi } from "./customerApi";

const SW_PATH = "/firebase-messaging-sw.js";
let _configPromise = null;
let _tokenPromise = null;

async function fetchConfig() {
  if (_configPromise) return _configPromise;
  _configPromise = custApi.get("/me/push/config")
    .then(r => r.data)
    .catch(() => null);
  return _configPromise;
}

async function loadFirebaseSdk() {
  if (window.__rescigoFirebaseLoaded) return;
  await Promise.all([
    loadScript("https://www.gstatic.com/firebasejs/10.13.2/firebase-app-compat.js"),
    loadScript("https://www.gstatic.com/firebasejs/10.13.2/firebase-messaging-compat.js"),
  ]);
  window.__rescigoFirebaseLoaded = true;
}

function loadScript(src) {
  return new Promise((resolve, reject) => {
    if (document.querySelector(`script[src="${src}"]`)) return resolve();
    const s = document.createElement("script");
    s.src = src;
    s.async = true;
    s.onload = resolve;
    s.onerror = () => reject(new Error(`Failed to load ${src}`));
    document.head.appendChild(s);
  });
}

export function isPushSupported() {
  return typeof window !== "undefined"
    && "Notification" in window
    && "serviceWorker" in navigator
    && "PushManager" in window;
}

export async function getPushStatus() {
  if (!isPushSupported()) return { supported: false, permission: "denied", enabled: false };
  const cfg = await fetchConfig();
  return {
    supported: true,
    permission: Notification.permission,
    configured: !!(cfg?.enabled && cfg?.api_key && cfg?.app_id
                    && cfg?.messaging_sender_id && cfg?.vapid_public_key),
    enabled: !!(Notification.permission === "granted"
                 && localStorage.getItem("rescigo:fcm:token")),
    config_missing: !!(cfg?.enabled && (!cfg?.api_key || !cfg?.app_id || !cfg?.messaging_sender_id)),
  };
}

export async function enablePush() {
  if (!isPushSupported()) throw new Error("Push notifications not supported on this browser");
  const cfg = await fetchConfig();
  if (!cfg?.enabled) throw new Error("Push not configured on the server");
  if (!cfg.api_key || !cfg.app_id || !cfg.messaging_sender_id) {
    throw new Error("Firebase web SDK keys missing on server — ask admin to set FIREBASE_WEB_API_KEY, FIREBASE_WEB_APP_ID, FIREBASE_MESSAGING_SENDER_ID");
  }
  if (!cfg.vapid_public_key) throw new Error("VAPID key missing on server");

  const perm = await Notification.requestPermission();
  if (perm !== "granted") throw new Error("Notification permission denied");

  await loadFirebaseSdk();
  const firebaseConfig = {
    apiKey: cfg.api_key,
    projectId: cfg.project_id,
    appId: cfg.app_id,
    messagingSenderId: cfg.messaging_sender_id,
    authDomain: cfg.auth_domain,
  };

  // Register the SW ourselves so we can post the config to it
  const reg = await navigator.serviceWorker.register(SW_PATH);
  reg.active?.postMessage({ type: "FIREBASE_CONFIG", config: firebaseConfig });
  // eslint-disable-next-line no-undef
  if (!window.firebase.apps?.length) window.firebase.initializeApp(firebaseConfig);
  // eslint-disable-next-line no-undef
  const messaging = window.firebase.messaging();
  const token = await messaging.getToken({
    vapidKey: cfg.vapid_public_key,
    serviceWorkerRegistration: reg,
  });
  if (!token) throw new Error("Could not obtain FCM token");
  localStorage.setItem("rescigo:fcm:token", token);
  await custApi.post("/me/push/register", {
    token,
    platform: "web",
    device_name: navigator.userAgent.slice(0, 100),
  });
  // Foreground handler — hand off to service worker so the sound plays there
  try {
    messaging.onMessage(payload => {
      reg.active?.postMessage({ type: "PUSH_FG", payload });
    });
  } catch (e) { /* noop */ }
  return { token };
}

export async function disablePush() {
  const token = localStorage.getItem("rescigo:fcm:token");
  if (token) {
    try { await custApi.post("/me/push/unregister", { token }); } catch { /* noop */ }
  }
  localStorage.removeItem("rescigo:fcm:token");
  try {
    const reg = await navigator.serviceWorker.getRegistration(SW_PATH);
    await reg?.unregister();
  } catch { /* noop */ }
}

export async function sendTestPush() {
  return custApi.post("/me/push/test").then(r => r.data);
}
