const CACHE = "ec-card-v2";
self.addEventListener("install", (e) => { self.skipWaiting(); e.waitUntil(caches.open(CACHE).then((c) => c.addAll(["/my-card", "/card-icon-192.png"]).catch(() => {}))); });
self.addEventListener("activate", (e) => e.waitUntil(self.clients.claim()));
self.addEventListener("message", (e) => {
  const urls = (e.data && e.data.cache) || [];
  e.waitUntil(caches.open(CACHE).then((c) => Promise.all(urls.map((u) => fetch(u, { credentials: "same-origin" })
    .then((r) => r.ok && c.put(new URL(u, self.location.origin).pathname.startsWith("/my-card") ? "/my-card" : u, r)).catch(() => {})))));
});
self.addEventListener("fetch", (e) => {
  const req = e.request;
  if (req.method !== "GET" || new URL(req.url).origin !== self.location.origin || req.url.includes("/api/")) return;
  if (req.mode === "navigate") {
    if (!new URL(req.url).pathname.startsWith("/my-card")) return;
    e.respondWith(fetch(req).then((r) => { const copy = r.clone(); caches.open(CACHE).then((c) => c.put("/my-card", copy)); return r; }).catch(() => caches.match("/my-card")));
    return;
  }
  if (req.url.includes("/static/") || req.url.includes("card-icon")) {
    e.respondWith(caches.match(req).then((hit) => hit || fetch(req).then((r) => { const copy = r.clone(); caches.open(CACHE).then((c) => c.put(req, copy)); return r; })));
  }
});
