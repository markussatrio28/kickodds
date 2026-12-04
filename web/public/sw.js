const CACHE_NAME = "kickodds-v3";
const SHELL_URLS = ["/", "/track-record", "/about", "/manifest.json", "/icon.svg"];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.addAll(SHELL_URLS).catch(() => {}))
  );
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((key) => key.startsWith("kickodds-") && key !== CACHE_NAME).map((key) => caches.delete(key)))
    )
  );
  self.clients.claim();
});

self.addEventListener("fetch", (event) => {
  const request = event.request;
  const url = new URL(request.url);
  if (request.method !== "GET" || url.origin !== self.location.origin) return;
  // Only five shell URLs are cached at install; dynamic data stays network-only.
  if (request.headers.has("RSC") || url.searchParams.has("_rsc")) return;
  if (request.mode !== "navigate" && (!["/manifest.json", "/icon.svg"].includes(url.pathname) || url.search)) return;

  event.respondWith(
    fetch(request).catch(async () => {
      const cache = await caches.open(CACHE_NAME);
      const cached = await cache.match(request.mode === "navigate" ? url.pathname : request);
      if (cached) return cached;
      if (request.mode === "navigate") return cache.match("/");
      throw new TypeError("Offline resource unavailable");
    })
  );
});
