// sportpred service worker: offline app shell + push notifications.
// API responses are never cached (they contain personal data and must be fresh).
const CACHE = "sportpred-shell-v1";
const SHELL = ["./", "./index.html", "./styles.css", "./app.js", "./api.js", "./components.js", "./pages.js",
  "./vendor/preact-htm.js", "./manifest.webmanifest", "./icons/icon-192.png", "./icons/badge-96.png"];

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim()));
});

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (event.request.method !== "GET" || url.pathname.startsWith("/api/")) return; // network only
  if (!url.pathname.startsWith("/app/")) return;
  // stale-while-revalidate for the app shell
  event.respondWith(caches.open(CACHE).then(async (cache) => {
    const cached = await cache.match(event.request);
    const fresh = fetch(event.request).then((resp) => {
      if (resp.ok) cache.put(event.request, resp.clone());
      return resp;
    }).catch(() => cached);
    return cached || fresh;
  }));
});

self.addEventListener("push", (event) => {
  let data = {};
  try { data = event.data ? event.data.json() : {}; } catch (e) { data = { title: "sportpred", body: event.data && event.data.text() }; }
  event.waitUntil(self.registration.showNotification(data.title || "sportpred", {
    body: data.body || "",
    icon: "icons/icon-192.png",
    badge: "icons/badge-96.png",
    tag: data.tag || undefined,          // same tag replaces instead of stacking duplicates
    renotify: false,
    data: { url: data.url || "#/" },
  }));
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const target = new URL("/app/" + (event.notification.data && event.notification.data.url || "#/"), self.location.origin).href;
  event.waitUntil(self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((wins) => {
    for (const w of wins) {
      if (w.url.startsWith(self.location.origin + "/app/")) { w.navigate(target); return w.focus(); }
    }
    return self.clients.openWindow(target);
  }));
});
