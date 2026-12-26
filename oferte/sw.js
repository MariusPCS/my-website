// TechPicks Oferte service worker.
// The app shell is served from cache (instant start, works offline); data always
// tries the network first, so offline never shows old prices as current: the page
// shows "Updated … ago" and a stale-data banner from meta.json.
const SHELL = "oferte-shell-v2";
const DATA = "oferte-data-v1";
const SHELL_FILES = ["./", "index.html", "manifest.webmanifest", "icon.svg"];

self.addEventListener("install", e => {
  e.waitUntil(caches.open(SHELL).then(c => c.addAll(SHELL_FILES)).then(() => self.skipWaiting()));
});
self.addEventListener("activate", e => {
  e.waitUntil(caches.keys().then(keys => Promise.all(keys.filter(k => k !== SHELL && k !== DATA).map(k => caches.delete(k))))
    .then(() => self.clients.claim()));
});
self.addEventListener("fetch", e => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.origin !== location.origin) return;   // store images: browser default
  const isData = url.pathname.includes("/oferte/data/") || url.pathname.endsWith("/articles.json");
  if (isData) {
    e.respondWith(fetch(e.request).then(r => {
      if (r.ok) { const copy = r.clone(); caches.open(DATA).then(c => c.put(e.request, copy)); }
      return r;
    }).catch(() => caches.match(e.request).then(r => r || Response.error())));
  } else if (url.pathname.includes("/oferte/")) {
    // shell: cache first, refreshed in the background for next time
    e.respondWith(caches.match(e.request, { ignoreSearch: true }).then(hit => {
      const net = fetch(e.request).then(r => { if (r.ok) { const copy = r.clone(); caches.open(SHELL).then(c => c.put(e.request, copy)); } return r; });
      return hit || net;
    }));
  }
});
