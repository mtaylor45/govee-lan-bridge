/* Lightwright — service worker (PWA draft)
 *
 * Network-first for the app shell (UI + icons + manifest) with the cache as
 * the offline fallback; /api/* is never cached, so live device state is NEVER
 * served stale. Every SHELL_ASSETS path must return 200: one failure and the
 * worker does not install (tests/test_service_worker.py). Bump SHELL_CACHE
 * when the list changes.
 */
const SHELL_CACHE = "govee-hue-shell-v10";

const SHELL_ASSETS = [
  "/",
  "/index.html",
  "/manifest.webmanifest",
  "/segments.js",
  "/lightwright.css",
  "/app.css",
  "/lightwright-ui.js",
  "/house.js",
  "/icons.svg",
  "/favicon.svg",
  "/favicon.ico",
  "/favicon.png",
  "/favicon-32.png",
  "/apple-touch-icon.png",
  "/guest"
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

// Network first, cache as the fallback: an upgraded bridge shows its new UI on
// the first load, and the last good copy still opens when it is unreachable.
const NETWORK_TIMEOUT_MS = 3000;

async function networkFirst(request) {
  const cached = await caches.match(request);
  const network = fetch(request).then((response) => {
    if (response.status === 200) {
      const copy = response.clone();
      caches.open(SHELL_CACHE).then((cache) => cache.put(request, copy)).catch(() => {});
    }
    return response;
  });
  if (!cached) return network;
  const timeout = new Promise((resolve) => setTimeout(resolve, NETWORK_TIMEOUT_MS, cached));
  return Promise.race([network.catch(() => cached), timeout]);
}

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);

  // Left to the browser: writes, other hosts (album art), and API calls —
  // device state must never be cached.
  if (event.request.method !== "GET" || url.origin !== self.location.origin ||
      url.pathname.startsWith("/api/")) {
    return;
  }

  event.respondWith(networkFirst(event.request));
});
