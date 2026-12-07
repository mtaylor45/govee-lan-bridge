/* Lightwright — service worker (PWA draft)
 *
 * Cache-first for the app shell (UI + icons + manifest), network-only for
 * /api/* so live device state is NEVER served stale. Bump SHELL_CACHE when
 * index.html changes.
 */
const SHELL_CACHE = "govee-hue-shell-v8";

const SHELL_ASSETS = [
  "/",
  "/index.html",
  "/manifest.webmanifest",
  "/segments.js",
  "/favicon.svg",
  "/favicon.ico",
  "/favicon.png",
  "/favicon-32.png",
  "/apple-touch-icon.png",
  "static/guest.html"
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(SHELL_CACHE).then((cache) => cache.addAll(SHELL_ASSETS))
  );
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(
        keys
          .filter((k) => k !== SHELL_CACHE)
          .map((k) => caches.delete(k))
      )
    )
  );
  self.clients.claim();
});

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);

  // API calls always go to the network: device state must never be cached.
  if (url.pathname.startsWith("/api/")) {
    event.respondWith(fetch(event.request));
    return;
  }

  // App shell: serve from cache first, refresh the cache in the background.
  event.respondWith(
    caches.match(event.request, { ignoreSearch: false }).then((cached) => {
      const network = fetch(event.request).then((response) => {
        if (response && response.status === 200) {
          const copy = response.clone();
          caches.open(SHELL_CACHE).then((cache) => cache.put(event.request, copy));
        }
        return response;
      }).catch(() => cached);
      return cached || network;
    })
  );
});
