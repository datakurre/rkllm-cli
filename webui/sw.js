const CACHE_NAME = "rkllm-pwa-v27";
const CORE_STATIC_ASSETS = [
  "/",
  "/index.html",
  "/app.js",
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
const ALLOWED_STATIC_PATHS = new Set([
  ...CORE_STATIC_ASSETS,
  ...OPTIONAL_VENDOR_ASSETS
]);

function isAppShellPath(pathname) {
  return pathname === "/" || pathname === "/index.html";
}

async function sanitizeShellResponse(response) {
  const ct = (response.headers.get("Content-Type") || "").toLowerCase();
  if (!ct.includes("text/html")) {
    return response;
  }
  const html = await response.text();
  const stripped = html.replace(
    /(<meta\s+name=["']rkllm-harness-token["']\s+content=["'])[^"']*(["'])/gi,
    "$1$2"
  );
  const headers = new Headers(response.headers);
  headers.delete("Content-Length");
  return new Response(stripped, {
    status: response.status,
    statusText: response.statusText,
    headers
  });
}

async function putStaticAsset(cache, cacheKey, response) {
  const pathname = new URL(cacheKey, self.location.origin).pathname;
  if (isAppShellPath(pathname)) {
    const cleanResp = await sanitizeShellResponse(response);
    await cache.put(cacheKey, cleanResp);
    return;
  }
  const cc = (response.headers.get("Cache-Control") || "").toLowerCase();
  if (cc.includes("no-store") || cc.includes("private") || response.headers.has("Set-Cookie")) {
    return;
  }
  await cache.put(cacheKey, response);
}

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then(async (cache) => {
      await Promise.all(
        CORE_STATIC_ASSETS.map(async (asset) => {
          const resp = await fetch(asset, { cache: "no-store" });
          if (resp.ok) {
            await putStaticAsset(cache, asset, resp);
          }
        })
      );
      await Promise.allSettled(
        OPTIONAL_VENDOR_ASSETS.map(async (asset) => {
          const resp = await fetch(asset, { cache: "no-store" });
          if (resp.ok) {
            await putStaticAsset(cache, asset, resp);
          }
        })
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
    url.origin !== self.location.origin ||
    !ALLOWED_STATIC_PATHS.has(url.pathname) ||
    url.pathname.startsWith("/v1/") ||
    url.pathname === "/health" ||
    url.pathname.startsWith("/vendor/pyodide/") ||
    event.request.headers.has("Authorization") ||
    event.request.headers.has("X-RKLLM-Harness-Token")
  ) {
    return;
  }

  const cacheKey = url.pathname;
  event.respondWith(
    fetch(event.request)
      .then((response) => {
        if (response.ok) {
          const copy = response.clone();
          caches.open(CACHE_NAME).then((cache) => putStaticAsset(cache, cacheKey, copy));
        }
        return response;
      })
      .catch(() => caches.match(cacheKey))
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
