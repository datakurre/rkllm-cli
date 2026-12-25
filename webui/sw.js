const CACHE_NAME = "rkllm-pwa-v2";
const STATIC_ASSETS = [
  "/",
  "/index.html",
  "/sandbox.html",
  "/elm.js",
  "/manifest.webmanifest",
  "/icon.svg",
  "/vendor/quickjs/quickjs.js",
  "/vendor/quickjs/emscripten-module.wasm"
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.addAll(STATIC_ASSETS)).then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k)))
    ).then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  // Always bypass API and health endpoints so SSE streams are never buffered.
  if (
    event.request.method !== "GET" ||
    url.pathname.startsWith("/v1/") ||
    url.pathname === "/health"
  ) {
    return;
  }

  // Immutable vendor assets (QuickJS & Pyodide): cache-first for fast offline reuse.
  if (url.pathname.startsWith("/vendor/")) {
    event.respondWith(
      caches.match(event.request).then((cached) => {
        if (cached) return cached;
        return fetch(event.request).then((response) => {
          if (response.ok && url.origin === self.location.origin) {
            const copy = response.clone();
            caches.open(CACHE_NAME).then((cache) => cache.put(event.request, copy));
          }
          return response;
        });
      })
    );
    return;
  }

  event.respondWith(
    fetch(event.request)
      .then((response) => {
        if (response.ok && url.origin === self.location.origin) {
          const copy = response.clone();
          caches.open(CACHE_NAME).then((cache) => cache.put(event.request, copy));
        }
        return response;
      })
      .catch(() => caches.match(event.request))
  );
});
