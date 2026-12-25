const CACHE_NAME = "rkllm-pwa-v12";
const CORE_STATIC_ASSETS = [
  "/",
  "/index.html",
  "/sandbox.html",
  "/elm.js",
  "/manifest.webmanifest",
  "/icon.svg"
];
const OPTIONAL_VENDOR_ASSETS = [
  "/vendor/quickjs/quickjs.js",
  "/vendor/quickjs/emscripten-module.wasm",
  "/vendor/docs/docs-parser.js"
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then(async (cache) => {
      await cache.addAll(CORE_STATIC_ASSETS);
      await Promise.allSettled(
        OPTIONAL_VENDOR_ASSETS.map((asset) => cache.add(asset))
      );
    }).then(() => self.skipWaiting())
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
  // Always bypass API, health, no-store, and authenticated requests so SSE streams and auth are never cached.
  if (
    event.request.method !== "GET" ||
    event.request.cache === "no-store" ||
    url.pathname.startsWith("/v1/") ||
    url.pathname === "/health" ||
    event.request.headers.has("Authorization") ||
    event.request.headers.has("X-RKLLM-Harness-Token")
  ) {
    return;
  }

  // Only versioned Pyodide wheel filenames are cache-first immutable;
  // unversioned core/QuickJS assets use network-first so upgrades never serve stale code.
  if (url.pathname.startsWith("/vendor/pyodide/") && url.pathname.toLowerCase().endsWith(".whl")) {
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
