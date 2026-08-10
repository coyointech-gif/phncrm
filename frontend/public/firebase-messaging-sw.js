/* eslint-disable */
/**
 * Firebase Cloud Messaging service worker — background push handler.
 *
 * The Firebase JS SDK requires this file to sit at the origin root
 * (`/firebase-messaging-sw.js`). It plays the alarm sound and shows a
 * notification even when the browser tab is closed.
 */
importScripts("https://www.gstatic.com/firebasejs/10.13.2/firebase-app-compat.js");
importScripts("https://www.gstatic.com/firebasejs/10.13.2/firebase-messaging-compat.js");

/* Firebase config is injected on the fly from /api/me/push/config —
 * this file only handles push events. See src/lib/pushClient.js. */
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
    data: { url },
  });
}

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const url = event.notification?.data?.url || "/me/health/pills";
  event.waitUntil(clients.matchAll({ type: "window", includeUncontrolled: true }).then(list => {
    for (const c of list) {
      if (c.url.includes(url)) return c.focus();
    }
    if (clients.openWindow) return clients.openWindow(url);
  }));
});
