/* eslint-disable */
/**
 * Firebase Cloud Messaging service worker — background push handler with
 * Take/Snooze action buttons.
 */
importScripts("https://www.gstatic.com/firebasejs/10.13.2/firebase-app-compat.js");
importScripts("https://www.gstatic.com/firebasejs/10.13.2/firebase-messaging-compat.js");

const ACTIONS = [
  { action: "taken", title: "Take" },
  { action: "snooze", title: "Snooze 10m" },
];

self.addEventListener("message", (event) => {
  if (event.data?.type === "FIREBASE_CONFIG" && !self.__initialised) {
    try {
      firebase.initializeApp(event.data.config);
      self.__initialised = true;
      const messaging = firebase.messaging();
      messaging.onBackgroundMessage(handleBackgroundMessage);
    } catch (e) {
      console.error("[SW] Firebase init failed:", e);
    }
  }
});

function handleBackgroundMessage(payload) {
  const title = payload?.notification?.title || payload?.data?.title || "Rigo says";
  const body  = payload?.notification?.body  || payload?.data?.body  || "Time for your medicine";
  const url   = payload?.data?.open_url || "/me/health/pills";

  self.registration.showNotification(title, {
    body,
    icon: "/brand/pwa-192.png",
    badge: "/brand/favicon-32.png",
    tag: "rescigo-alarm",
    renotify: true,
    requireInteraction: true,
    vibrate: [200, 100, 200, 100, 400],
    actions: ACTIONS,
    data: {
      url,
      reminder_id: payload?.data?.reminder_id || null,
      slot: payload?.data?.slot || null,
    },
  });
}

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const d = event.notification?.data || {};
  const action = event.action;

  if (action === "taken" || action === "snooze") {
    event.waitUntil((async () => {
      // Post the action to backend so it's logged. Use the origin of the SW
      // scope — same origin as the app.
      try {
        await fetch(`${self.location.origin}/api/me/pills/alarm-action`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            reminder_id: d.reminder_id,
            slot: d.slot,
            action,
          }),
        });
      } catch (e) { /* ignore */ }
      // If the tab is open, tell it too so the in-app popup dismisses.
      const clientsList = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
      for (const c of clientsList) {
        c.postMessage({ type: "ALARM_ACTION", action, reminder_id: d.reminder_id, slot: d.slot });
      }
    })());
    return;
  }

  // Default click — open / focus the app
  event.waitUntil(self.clients.matchAll({ type: "window", includeUncontrolled: true }).then(list => {
    for (const c of list) {
      if (c.url.includes(d.url || "/me")) return c.focus();
    }
    if (self.clients.openWindow) return self.clients.openWindow(d.url || "/me/health/pills");
  }));
});
