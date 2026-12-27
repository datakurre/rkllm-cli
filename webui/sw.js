const CACHE_NAME = "rkllm-pwa-v17";
const CORE_STATIC_ASSETS = [
  "/",
  "/index.html",
  "/sandbox.html",
  "/elm.js",
  "/manifest.webmanifest",
  "/icon.svg",
  "/icon-maskable.svg",
  "/favicon.ico",
  "/apple-touch-icon.png",
  "/icon-192.png",
  "/icon-512.png",
  "/icon-maskable-512.png"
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
  // Always bypass API, health, Pyodide cache, no-store, and authenticated requests so SSE streams and server caches are never buffered.
  if (
    event.request.method !== "GET" ||
    event.request.cache === "no-store" ||
    url.pathname.startsWith("/v1/") ||
    url.pathname === "/health" ||
    url.pathname.startsWith("/vendor/pyodide/") ||
    event.request.headers.has("Authorization") ||
    event.request.headers.has("X-RKLLM-Harness-Token")
  ) {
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

self.addEventListener("sync", (event) => {
  if (event.tag === "rkllm-outbox") {
    event.waitUntil(
      self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((clients) => {
        clients.forEach((client) => client.postMessage({ type: "rkllm-outbox-sync" }));
      })
    );
  }
});
