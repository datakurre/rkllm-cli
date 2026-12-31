#!/usr/bin/env node
// Ephemeral headless Chromium fetcher driven by nixpkgs playwright-driver.
// Reads a JSON request from stdin (keeping proxy credentials off argv) and
// writes a single JSON response to stdout.

import { createRequire } from "node:module";
import path from "node:path";
import readline from "node:readline";

const require = createRequire(import.meta.url);

function loadPlaywrightCore() {
  const corePath = process.env.RKLLM_PLAYWRIGHT_CORE_PATH;
  if (corePath) {
    return require(path.resolve(corePath));
  }
  return require("playwright-core");
}

async function readStdinJson() {
  const chunks = [];
  for await (const chunk of process.stdin) {
    chunks.push(chunk);
  }
  const raw = Buffer.concat(chunks).toString("utf8").trim();
  if (!raw) {
    throw new Error("Empty JSON request on stdin.");
  }
  return JSON.parse(raw);
}

function emit(payload, exitCode = 0) {
  process.stdout.write(`${JSON.stringify(payload)}\n`);
  process.exitCode = exitCode;
}

function isSandboxLaunchError(err) {
  const msg = String(err && (err.message || err));
  return (
    msg.includes("No usable sandbox") ||
    msg.includes("SUID sandbox") ||
    msg.includes("zygote") ||
    msg.includes("clone") ||
    msg.includes("setuid_sandbox_host") ||
    msg.includes("Failed to move to new namespace")
  );
}

async function launchChromium(chromium, opts) {
  const baseArgs = [
    "--proxy-bypass-list=<-loopback>",
    "--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE 127.0.0.1",
    "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
    "--disable-quic",
    "--js-flags=--max-old-space-size=512",
    "--disable-gpu",
    "--disable-dev-shm-usage",
    "--disable-background-networking",
    "--disable-component-update",
    "--disable-default-apps",
    "--disable-extensions",
    "--disable-sync",
    "--disable-translate",
    "--metrics-recording-only",
    "--no-first-run",
    "--mute-audio",
    "--disable-features=WebRtcHideLocalIpsWithMdns,InterestFeedContentSuggestions,Translate",
  ];

  const forceNoSandbox = process.env.RKLLM_CHROMIUM_NO_SANDBOX === "1";
  if (forceNoSandbox) {
    process.stderr.write(
      "[warn] rkllm-playwright-fetch: RKLLM_CHROMIUM_NO_SANDBOX=1 is active; Chromium renderer sandbox is disabled.\n"
    );
  }
  const launchOpts = {
    headless: true,
    handleSIGINT: false,
    handleSIGTERM: false,
    handleSIGHUP: false,
    proxy: opts.proxy_server
      ? {
          server: opts.proxy_server,
          username: opts.proxy_username,
          password: opts.proxy_password,
          bypass: "<-loopback>",
        }
      : {
          server: "http://127.0.0.1:9",
          bypass: "<-loopback>",
        },
    args: forceNoSandbox ? [...baseArgs, "--no-sandbox"] : baseArgs,
    timeout: opts.launchTimeoutMs,
  };

  try {
    return await chromium.launch(launchOpts);
  } catch (err) {
    if (!forceNoSandbox && isSandboxLaunchError(err)) {
      throw new Error(
        "Chromium sandbox failed to initialize (enable unprivileged user namespaces on this host, or explicitly opt in with RKLLM_CHROMIUM_NO_SANDBOX=1)."
      );
    }
    throw err;
  }
}

const MULTI_LABEL_PUBLIC_SUFFIXES = new Set([
  "co.uk",
  "org.uk",
  "ac.uk",
  "gov.uk",
  "com.au",
  "net.au",
  "org.au",
  "co.jp",
  "ne.jp",
  "or.jp",
  "co.nz",
  "com.br",
  "com.cn",
  "co.in",
  "co.kr",
  "com.sg",
  "com.hk",
  "co.za",
  "com.mx",
  "com.tw",
  "github.io",
  "gitlab.io",
  "pages.dev",
  "workers.dev",
  "vercel.app",
  "netlify.app",
  "herokuapp.com",
  "appspot.com",
  "azurewebsites.net",
  "cloudfront.net",
  "amazonaws.com",
  "firebaseapp.com",
  "web.app",
  "fly.dev",
  "onrender.com",
  "railway.app",
  "blogspot.com",
  "wordpress.com",
  "tumblr.com",
  "eu.org",
  "ddns.net",
  "duckdns.org",
  "ngrok.io",
  "ts.net",
]);

function hostsShareSite(hostA, hostB) {
  const a = String(hostA || "").trim().toLowerCase().replace(/\.+$/, "");
  const b = String(hostB || "").trim().toLowerCase().replace(/\.+$/, "");
  if (!a || !b) return false;
  if (a === b) return true;
  const partsA = a.split(".");
  const partsB = b.split(".");
  if (partsA.length < 2 || partsB.length < 2) return false;
  const sufA = partsA.slice(-2).join(".");
  const sufB = partsB.slice(-2).join(".");
  if (MULTI_LABEL_PUBLIC_SUFFIXES.has(sufA) || MULTI_LABEL_PUBLIC_SUFFIXES.has(sufB)) {
    return (
      partsA.length >= 3 &&
      partsB.length >= 3 &&
      partsA[partsA.length - 1] === partsB[partsB.length - 1] &&
      partsA[partsA.length - 2] === partsB[partsB.length - 2] &&
      partsA[partsA.length - 3] === partsB[partsB.length - 3]
    );
  }
  return (
    partsA[partsA.length - 1] === partsB[partsB.length - 1] &&
    partsA[partsA.length - 2] === partsB[partsB.length - 2]
  );
}

function extractTargetQueries(target) {
  const clean = String(target || "").trim();
  if (!clean) return [];
  const queries = [];
  const add = (val) => {
    const v = String(val || "").trim();
    if (v && !queries.includes(v)) queries.push(v);
  };

  const normalized = clean
    .replace(/^-\s+/, "")
    .replace(/^\[\d+\]\s*/, "")
    .trim();

  const phMatch = normalized.match(
    /\(\s*placeholder\s*=\s*["']([^"']+)["']\s*\)\s*$/i
  );
  const placeholderFallback = phMatch ? phMatch[1] : "";

  const strippedSuffix = normalized
    .replace(/\s*\(\s*placeholder\s*=\s*["'][^"']*["']\s*\)\s*$/i, "")
    .replace(/\s*\[\s*options:\s*[^\]]*\]\s*$/i, "")
    .replace(/\s*\(\s*(?:https?:\/\/|\/)[^)]*\)\s*$/i, "")
    .trim();

  const kindMatch = strippedSuffix.match(
    /^(?:input(?:\[[a-z0-9_-]+\])?|textarea|select|button|link|item|combobox|searchbox|textbox|option|tab|menuitem|checkbox|radio|listitem)\s+["'](.+?)["']$/i
  );
  if (kindMatch) {
    add(kindMatch[1]);
  }
  const outerQuoted = strippedSuffix.match(/^["'](.+?)["']$/);
  if (outerQuoted) {
    add(outerQuoted[1]);
  }
  add(strippedSuffix);
  add(normalized);
  add(clean);
  if (placeholderFallback) {
    add(placeholderFallback);
  }
  return queries;
}

async function resolveAccessibleLocator(page, target, kind, timeoutMs) {
  const clean = String(target || "").trim();
  if (!clean) {
    throw new Error(`Empty target for ${kind} action.`);
  }
  const queries = extractTargetQueries(clean);
  const perProbe = Math.max(300, Math.min(1200, Math.floor(timeoutMs / 4)));
  const candidates = [];

  for (const q of queries) {
    if (kind === "fill" || kind === "select") {
      candidates.push(page.getByLabel(q, { exact: false }));
      candidates.push(page.getByPlaceholder(q, { exact: false }));
      candidates.push(page.getByRole("combobox", { name: q, exact: false }));
      candidates.push(page.getByRole("searchbox", { name: q, exact: false }));
      candidates.push(page.getByRole("textbox", { name: q, exact: false }));
      candidates.push(page.getByRole("listbox", { name: q, exact: false }));
    } else {
      candidates.push(page.getByRole("button", { name: q, exact: false }));
      candidates.push(page.getByRole("option", { name: q, exact: false }));
      candidates.push(page.getByRole("link", { name: q, exact: false }));
      candidates.push(page.getByRole("tab", { name: q, exact: false }));
      candidates.push(page.getByRole("menuitem", { name: q, exact: false }));
      candidates.push(page.getByRole("checkbox", { name: q, exact: false }));
      candidates.push(page.getByRole("radio", { name: q, exact: false }));
      candidates.push(page.getByRole("listitem", { name: q, exact: false }));
      candidates.push(page.getByLabel(q, { exact: false }));
      candidates.push(page.getByText(q, { exact: false }));
    }
  }
  const hasDisallowedEnginePrefix = /^(?:xpath|internal|text|role|css|id|data-testid|data-test-id|data-test)=/i.test(
    clean
  ) || clean.includes(">>");
  if (!hasDisallowedEnginePrefix) {
    candidates.push(page.locator(clean));
  }

  for (const loc of candidates) {
    try {
      const first = loc.first();
      const count = await first.count();
      if (count > 0) {
        const visible = await first.isVisible().catch(() => false);
        if (visible) {
          return first;
        }
        await first.waitFor({ state: "visible", timeout: perProbe }).catch(() => {});
        if (await first.isVisible().catch(() => false)) {
          return first;
        }
      }
    } catch {
      // Ignore invalid CSS selector or probe errors and try next strategy.
    }
  }
  throw new Error(
    `Could not find visible element matching '${clean}' for ${kind}. Note: each web_browse call opens a fresh page from url—if this element appeared after a previous fill/click, include that fill/click step first in the same actions array.`
  );
}

async function assertNotSensitiveInput(locator, actionType) {
  const info = await locator.evaluate((el) => {
    const tag = (el.tagName || "").toLowerCase();
    const type = (el.getAttribute("type") || "").toLowerCase();
    return { tag, type };
  });
  if (info.tag === "input" && (info.type === "password" || info.type === "file")) {
    throw new Error(
      `Blocked '${actionType}' on sensitive input[type="${info.type}"].`
    );
  }
}

async function assertActiveElementNotSensitive(page, actionType) {
  const info = await page.evaluate(() => {
    const el = document.activeElement;
    if (!el) return { tag: "", type: "" };
    return {
      tag: (el.tagName || "").toLowerCase(),
      type: (el.getAttribute("type") || "").toLowerCase(),
    };
  });
  if (info.tag === "input" && (info.type === "password" || info.type === "file")) {
    throw new Error(
      `Blocked '${actionType}' on sensitive active input[type="${info.type}"].`
    );
  }
}

function assertPageStillOnAllowedSite(page, allowedSiteHost) {
  let currentHost = "";
  try {
    currentHost = new URL(page.url()).hostname;
  } catch {
    currentHost = "";
  }
  if (!hostsShareSite(currentHost, allowedSiteHost)) {
    throw new Error(
      `Aborted action: page navigated off-site to '${currentHost || "unknown"}' (expected '${allowedSiteHost}').`
    );
  }
}

async function settleAfterAction(page, deadline, maxSettleMs = 1800) {
  const settleMs = Math.min(maxSettleMs, Math.max(0, deadline - Date.now() - 400));
  if (settleMs > 200) {
    await page
      .waitForLoadState("networkidle", { timeout: settleMs })
      .catch(() => {});
  }
  const extraMs = Math.min(250, Math.max(0, deadline - Date.now() - 200));
  if (extraMs > 40) {
    await page.waitForTimeout(extraMs).catch(() => {});
  }
}

async function runDeclarativeActions(page, actions, deadline, allowedSiteHost) {
  const remainingMs = () => Math.max(300, deadline - Date.now());
  for (let i = 0; i < actions.length; i += 1) {
    const step = actions[i];
    if (!step || typeof step !== "object") continue;
    const stepType = String(step.type || "").toLowerCase();
    const stepTimeout = Math.min(5000, remainingMs());

    if (stepType === "wait") {
      const ms = Math.max(100, Math.min(3000, Number(step.ms) || 1000));
      const bounded = Math.min(ms, Math.max(50, deadline - Date.now() - 250));
      if (bounded > 0) {
        await page.waitForTimeout(bounded).catch(() => {});
      }
      continue;
    }

    assertPageStillOnAllowedSite(page, allowedSiteHost);

    if (stepType === "press") {
      const key = String(step.key || "").trim();
      if (!key) continue;
      if (step.target) {
        const loc = await resolveAccessibleLocator(page, step.target, "fill", stepTimeout);
        await assertNotSensitiveInput(loc, "press");
        await loc.press(key, { timeout: stepTimeout });
      } else {
        await assertActiveElementNotSensitive(page, "press");
        await page.keyboard.press(key);
      }
      await settleAfterAction(page, deadline, 1500);
      continue;
    }

    if (stepType === "fill") {
      const loc = await resolveAccessibleLocator(page, step.target, "fill", stepTimeout);
      await assertNotSensitiveInput(loc, "fill");
      await loc.click({ timeout: stepTimeout }).catch(() => {});
      const val = String(step.value ?? "");
      if (val.length > 0 && val.length <= 60) {
        try {
          await loc.fill("", { timeout: stepTimeout });
          await loc.pressSequentially(val, { delay: 20, timeout: stepTimeout });
        } catch {
          await loc.fill(val, { timeout: stepTimeout });
        }
      } else {
        await loc.fill(val, { timeout: stepTimeout });
      }
      await settleAfterAction(page, deadline, 1800);
      continue;
    }

    if (stepType === "select") {
      const loc = await resolveAccessibleLocator(page, step.target, "select", stepTimeout);
      await assertNotSensitiveInput(loc, "select");
      const val = String(step.value ?? "");
      try {
        await loc.selectOption({ label: val }, { timeout: stepTimeout });
      } catch {
        await loc.selectOption({ value: val }, { timeout: stepTimeout });
      }
      await settleAfterAction(page, deadline, 1500);
      continue;
    }

    if (stepType === "click") {
      const loc = await resolveAccessibleLocator(page, step.target, "click", stepTimeout);
      await assertNotSensitiveInput(loc, "click");
      await loc.click({ timeout: stepTimeout });
      await settleAfterAction(page, deadline, 2200);
      continue;
    }
  }
}

async function performFetch(req, sharedBrowser = null) {
  let ownBrowser = null;
  let context = null;
  try {
    const url = String(req.url || "").trim();
    if (!url) {
      return { ok: false, status_code: 400, error: "Missing url." };
    }
    if (!req.proxy_server) {
      return { ok: false, status_code: 500, error: "Missing mandatory proxy_server." };
    }

    const parsedInit = new URL(url);
    if (parsedInit.protocol !== "http:" && parsedInit.protocol !== "https:") {
      return {
        ok: false,
        status_code: 400,
        error: `Blocked URL scheme '${parsedInit.protocol}'.`,
      };
    }

    const totalTimeoutMs = Math.max(
      2000,
      Math.min(60000, Number(req.timeout_ms) || 15000)
    );
    const maxHtmlBytes = Math.max(
      16384,
      Math.min(5_000_000, Number(req.max_html_bytes) || 2_000_000)
    );
    const maxRedirects = Math.max(
      0,
      Math.min(10, Number.isFinite(Number(req.max_redirects)) ? Number(req.max_redirects) : 4)
    );
    const allowSameSitePost = Boolean(req.allow_same_site_post);
    const actions = Array.isArray(req.actions) ? req.actions.slice(0, 6) : [];
    const blockedTypes = new Set(
      Array.isArray(req.block_resource_types)
        ? req.block_resource_types.map((t) => String(t).toLowerCase())
        : [
            "image",
            "media",
            "font",
            "stylesheet",
            "websocket",
            "eventsource",
            "ping",
            "manifest",
          ]
    );
    const userAgent =
      typeof req.user_agent === "string" && req.user_agent.trim()
        ? req.user_agent.trim()
        : undefined;
    const waitSelector =
      typeof req.wait_selector === "string" && req.wait_selector.trim()
        ? req.wait_selector.trim().slice(0, 200)
        : "";
    const rawWaitSelMs = Number(req.wait_selector_timeout_ms);
    const waitSelectorTimeoutMs = Number.isFinite(rawWaitSelMs)
      ? Math.max(500, Math.min(15000, Math.floor(rawWaitSelMs)))
      : 4500;
    const keepRawHtml = Boolean(req.keep_raw_html);
    const extraHTTPHeaders = {};
    if (req.extra_headers && typeof req.extra_headers === "object" && !Array.isArray(req.extra_headers)) {
      for (const [k, v] of Object.entries(req.extra_headers)) {
        const lowerK = String(k || "").trim().toLowerCase();
        if (lowerK === "accept-language" && typeof v === "string") {
          const cleanV = v.replace(/[\r\n]/g, "").trim().slice(0, 120);
          if (cleanV) {
            extraHTTPHeaders["Accept-Language"] = cleanV;
          }
        }
      }
    }

    const deadline = Date.now() + totalTimeoutMs;
    const remainingMs = () => Math.max(250, deadline - Date.now());

    const { chromium } = loadPlaywrightCore();
    let activeBrowser = sharedBrowser;
    if (!activeBrowser) {
      ownBrowser = await launchChromium(chromium, {
        proxy_server: String(req.proxy_server),
        proxy_username: req.proxy_username ? String(req.proxy_username) : undefined,
        proxy_password: req.proxy_password ? String(req.proxy_password) : undefined,
        launchTimeoutMs: Math.min(10000, remainingMs()),
      });
      activeBrowser = ownBrowser;
    }

    context = await activeBrowser.newContext({
      serviceWorkers: "block",
      javaScriptEnabled: true,
      bypassCSP: false,
      ignoreHTTPSErrors: false,
      acceptDownloads: false,
      viewport: { width: 1280, height: 800 },
      ...(sharedBrowser
        ? {
            proxy: {
              server: String(req.proxy_server),
              username: req.proxy_username ? String(req.proxy_username) : undefined,
              password: req.proxy_password ? String(req.proxy_password) : undefined,
              bypass: "<-loopback>",
            },
          }
        : {}),
      ...(userAgent ? { userAgent } : {}),
      ...(Object.keys(extraHTTPHeaders).length > 0 ? { extraHTTPHeaders } : {}),
    });

    const page = await context.newPage();
    let mainNavCount = 0;
    const allowedSiteHost = parsedInit.hostname;
    const blockedRequestsMap = new Map();

    function recordBlockedRequest(host, method, resourceType, reason) {
      const cleanHost = String(host || "").trim().toLowerCase();
      if (!cleanHost) return;
      const key = `${cleanHost}|${method}|${reason}`;
      const existing = blockedRequestsMap.get(key);
      if (existing) {
        existing.count += 1;
        return;
      }
      if (blockedRequestsMap.size >= 6) return;
      blockedRequestsMap.set(key, {
        host: cleanHost,
        method: String(method || "GET").toUpperCase(),
        resource_type: String(resourceType || ""),
        reason: String(reason || "blocked"),
        count: 1,
      });
    }

    await context.addInitScript(() => {
      try {
        Object.defineProperty(globalThis, "WebSocket", {
          configurable: false,
          writable: false,
          value: function BlockedWebSocket() {
            throw new Error("WebSocket is disabled in browser fetch.");
          },
        });
      } catch {}
    });

    if (typeof context.routeWebSocket === "function") {
      await context.routeWebSocket("**/*", (ws) => {
        try {
          const wsUrl = new URL(ws.url());
          recordBlockedRequest(wsUrl.hostname, "WS", "websocket", "websocket_blocked");
        } catch {}
        try {
          ws.close();
        } catch {}
      });
    }

    await context.route("**/*", async (route) => {
      const request = route.request();
      const reqUrl = request.url();
      let parsedReq;
      try {
        parsedReq = new URL(reqUrl);
      } catch {
        await route.abort("blockedbyclient");
        return;
      }
      if (parsedReq.protocol !== "http:" && parsedReq.protocol !== "https:") {
        await route.abort("blockedbyclient");
        return;
      }
      if (
        parsedInit.protocol === "https:" &&
        parsedReq.protocol === "http:"
      ) {
        await route.abort("blockedbyclient");
        return;
      }

      const rtype = String(request.resourceType() || "").toLowerCase();
      const method = String(request.method() || "GET").toUpperCase();
      if (rtype !== "document" && blockedTypes.has(rtype)) {
        if (rtype === "websocket" || rtype === "eventsource") {
          recordBlockedRequest(parsedReq.hostname, method, rtype, "realtime_blocked");
        }
        await route.abort("blockedbyclient");
        return;
      }

      if (method !== "GET" && method !== "HEAD") {
        const isSameSiteHost = hostsShareSite(parsedReq.hostname, allowedSiteHost);
        const sameSite =
          allowSameSitePost && method === "POST" && isSameSiteHost;
        if (!sameSite) {
          recordBlockedRequest(
            parsedReq.hostname,
            method,
            rtype || "xhr",
            method === "POST" && isSameSiteHost
              ? "same_site_post_blocked"
              : "cross_site_or_write_blocked"
          );
          await route.abort("blockedbyclient");
          return;
        }
      }

      const isNav = request.isNavigationRequest();
      if (isNav) {
        if (request.frame() !== page.mainFrame()) {
          recordBlockedRequest(
            parsedReq.hostname,
            method,
            "iframe",
            "subframe_blocked"
          );
          await route.abort("blockedbyclient");
          return;
        }
        mainNavCount += 1;
        // Allow initial navigation + redirects + extra navigations triggered by actions
        const navBudget = maxRedirects + 1 + actions.length * 2;
        if (mainNavCount > navBudget) {
          await route.abort("blockedbyclient");
          return;
        }
      }

      if (method === "POST") {
        try {
          const resp = await route.fetch({ maxRedirects: 0 });
          const st = resp.status();
          if (st >= 300 && st < 400) {
            const locHeader = resp.headers()["location"] || "";
            let locUrl;
            try {
              locUrl = new URL(locHeader, reqUrl);
            } catch {
              await route.abort("blockedbyclient");
              return;
            }
            if (
              (locUrl.protocol !== "http:" && locUrl.protocol !== "https:") ||
              (parsedInit.protocol === "https:" && locUrl.protocol === "http:") ||
              !hostsShareSite(locUrl.hostname, allowedSiteHost)
            ) {
              await route.abort("blockedbyclient");
              return;
            }
          }
          await route.fulfill({ response: resp });
        } catch {
          await route.abort("failed");
        }
        return;
      }

      await route.continue();
    });

    page.on("dialog", (dialog) => {
      dialog.dismiss().catch(() => {});
    });

    const response = await page.goto(url, {
      waitUntil: "domcontentloaded",
      timeout: remainingMs(),
    });

    if (!response) {
      return {
        ok: false,
        status_code: 502,
        error: "Browser navigation returned no HTTP response.",
      };
    }

    const status = response.status();
    const headers = response.headers();
    const contentType = headers["content-type"] || "text/html";
    const mime = contentType.split(";")[0].trim().toLowerCase();

    if (status >= 400) {
      return {
        ok: false,
        status_code: 502,
        upstream_status: status,
        error: `Upstream returned HTTP ${status} for ${page.url() || url}.`,
      };
    }

    // Wait briefly for SPA hydration / XHR bursts without stalling on long-polls.
    let preActionTexts = [];
    let preActionUrl = "";
    let preActionBodySample = "";
    if (mime === "text/html" || mime === "application/xhtml+xml") {
      if (waitSelector) {
        await page
          .waitForSelector(waitSelector, {
            state: "attached",
            timeout: Math.min(waitSelectorTimeoutMs, remainingMs()),
          })
          .catch(() => {});
        await settleAfterAction(page, deadline, 600);
      } else {
        await settleAfterAction(page, deadline, 2500);
      }
      if (actions.length > 0) {
        preActionUrl = page.url() || url;
        const preSnap = await page
          .evaluate(() => {
            const seen = new Set();
            const body = document.body;
            if (!body) return { texts: [], bodySample: "" };
            const nodes = body.querySelectorAll("a,button,li,div,span,p,[role]");
            for (const el of nodes) {
              if (seen.size >= 600) break;
              const txt = String(el.innerText || el.textContent || "")
                .replace(/\s+/g, " ")
                .trim();
              if (txt.length >= 2) {
                seen.add(txt.slice(0, 80));
              }
            }
            const bodySample = String(body.innerText || "")
              .replace(/\s+/g, " ")
              .trim()
              .slice(0, 4000);
            return { texts: Array.from(seen), bodySample };
          })
          .catch(() => ({ texts: [], bodySample: "" }));
        preActionTexts = preSnap.texts || [];
        preActionBodySample = preSnap.bodySample || "";
        await runDeclarativeActions(page, actions, deadline, allowedSiteHost);
      }
    }

    const finalUrl = page.url() || response.url() || url;

    if (mime !== "text/html" && mime !== "application/xhtml+xml") {
      let bodyText = "";
      try {
        bodyText = await response.text();
      } catch {
        bodyText = await page.evaluate(() => document.body?.innerText || "");
      }
      if (Buffer.byteLength(bodyText, "utf8") > maxHtmlBytes) {
        bodyText = bodyText.slice(0, maxHtmlBytes);
      }
      return {
        ok: true,
        final_url: finalUrl,
        status,
        content_type: contentType,
        title: "",
        html: "",
        inner_text: bodyText,
        interactive_elements: [],
      };
    }

    if (keepRawHtml) {
      const rawExtracted = await page.evaluate(
        ({ maxBytes }) => {
          const title = (document.title || "").replace(/\s+/g, " ").trim();
          const body = document.body;
          if (!body) {
            return {
              title,
              html: "",
              innerText: "",
              interactiveElements: [],
              postBodySample: "",
            };
          }
          const clone = body.cloneNode(true);
          if (clone.querySelectorAll) {
            for (const node of clone.querySelectorAll(
              "script,style,noscript,svg,iframe,template,canvas"
            )) {
              node.remove();
            }
          }
          let html = clone.innerHTML || "";
          if (html.length > maxBytes) {
            html = html.slice(0, maxBytes);
          }
          let innerText = (body.innerText || "").trim();
          if (innerText.length > maxBytes) {
            innerText = innerText.slice(0, maxBytes);
          }
          return {
            title,
            html,
            innerText,
            interactiveElements: [],
            postBodySample: "",
          };
        },
        { maxBytes: maxHtmlBytes }
      );
      return {
        ok: true,
        final_url: finalUrl,
        status,
        content_type: contentType,
        title: rawExtracted.title || "",
        html: rawExtracted.html || "",
        inner_text: rawExtracted.innerText || "",
        interactive_elements: [],
        blocked_requests: Array.from(blockedRequestsMap.values()),
      };
    }

    const extracted = await page.evaluate(
      ({ maxBytes, hadActions, baselineTexts }) => {
        const title = (document.title || "").replace(/\s+/g, " ").trim();
        const body = document.body;
        if (!body) {
          return { title, html: "", innerText: "", interactiveElements: [] };
        }

        function normText(s) {
          return String(s || "").replace(/\s+/g, " ").trim();
        }

        function isVisible(el) {
          if (!el || el.hidden || el.getAttribute("aria-hidden") === "true") {
            return false;
          }
          const style = window.getComputedStyle
            ? window.getComputedStyle(el)
            : null;
          if (
            style &&
            (style.display === "none" || style.visibility === "hidden")
          ) {
            return false;
          }
          const rect = el.getBoundingClientRect
            ? el.getBoundingClientRect()
            : null;
          if (rect && rect.width === 0 && rect.height === 0) {
            return false;
          }
          return true;
        }

        function isChrome(el) {
          if (!el || !el.closest) return false;
          if (el.closest('[role="listbox"],[role="menu"],[role="dialog"]')) {
            return false;
          }
          return Boolean(el.closest("nav,footer,aside"));
        }

        function pickRoot() {
          const candidates = [
            document.querySelector("main"),
            document.querySelector("article"),
            document.querySelector("[role='main']"),
          ].filter(Boolean);
          for (const el of candidates) {
            const txt = (el.innerText || "").trim();
            if (txt.length >= 200) {
              return el;
            }
          }
          return body;
        }

        function labelFor(el) {
          const aria = normText(el.getAttribute("aria-label"));
          if (aria) return aria;
          const labelledBy = normText(el.getAttribute("aria-labelledby"));
          if (labelledBy) {
            const parts = labelledBy
              .split(/\s+/)
              .map((id) => {
                const ref = document.getElementById(id);
                return ref ? normText(ref.innerText || ref.textContent) : "";
              })
              .filter(Boolean);
            if (parts.length > 0) return parts.join(" ");
          }
          if (el.id) {
            try {
              const lbl = document.querySelector(
                `label[for="${CSS.escape(el.id)}"]`
              );
              if (lbl) {
                const txt = normText(lbl.innerText || lbl.textContent);
                if (txt) return txt;
              }
            } catch {}
          }
          const wrapLabel = el.closest ? el.closest("label") : null;
          if (wrapLabel) {
            const txt = normText(wrapLabel.innerText || wrapLabel.textContent);
            if (txt && txt.length <= 80) return txt;
          }
          const ph = normText(el.getAttribute("placeholder"));
          if (ph) return ph;
          const titleAttr = normText(el.getAttribute("title"));
          if (titleAttr) return titleAttr;
          const txt = normText(el.innerText || el.textContent);
          if (txt) return txt;
          const val = normText(el.getAttribute("value"));
          if (val && el.tagName.toLowerCase() === "input") return val;
          return normText(el.getAttribute("name"));
        }

        function formatLinkHref(el) {
          const rawHref = normText(el.getAttribute("href"));
          if (
            !rawHref ||
            rawHref === "#" ||
            rawHref.toLowerCase().startsWith("javascript:") ||
            rawHref.toLowerCase().startsWith("mailto:") ||
            rawHref.toLowerCase().startsWith("tel:")
          ) {
            return null;
          }
          try {
            const u = new URL(rawHref, window.location.href);
            if (u.protocol !== "http:" && u.protocol !== "https:") {
              return null;
            }
            if (u.origin === window.location.origin) {
              const rel = `${u.pathname}${u.search}`;
              const cur = `${window.location.pathname}${window.location.search}`;
              if (!rel || rel === cur) return "";
              return rel.slice(0, 80);
            }
            return `${u.origin}${u.pathname}${u.search}`.slice(0, 80);
          } catch {
            return null;
          }
        }

        function elemReadableText(el) {
          if (!el) return "";
          try {
            const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
            const parts = [];
            let node;
            while ((node = walker.nextNode())) {
              const t = normText(node.nodeValue);
              if (t) parts.push(t);
            }
            if (parts.length > 0) return normText(parts.join(" "));
          } catch {}
          return normText(el.innerText || el.textContent);
        }

        const root = pickRoot();
        const MAX_INTERACTIVE = 30;
        const interactiveElements = [];
        const seenControls = new Set();
        const seenNames = new Set();

        function addControlDesc(desc, dedupeKey) {
          if (interactiveElements.length >= MAX_INTERACTIVE) return false;
          if (seenControls.has(desc)) return false;
          if (dedupeKey && seenNames.has(dedupeKey)) return false;
          seenControls.add(desc);
          if (dedupeKey) seenNames.add(dedupeKey);
          interactiveElements.push(desc);
          return true;
        }

        function collectControl(el) {
          if (interactiveElements.length >= MAX_INTERACTIVE) return;
          if (!isVisible(el)) return;
          const tag = (el.tagName || "").toLowerCase();
          const role = normText(el.getAttribute("role")).toLowerCase();
          const itype = normText(el.getAttribute("type")).toLowerCase();
          const name = labelFor(el).slice(0, 80);
          if (!name) return;
          let kind = role || tag;
          if (tag === "input" && (itype === "submit" || itype === "button")) {
            kind = "button";
          } else if (tag === "input" && !role) {
            kind = itype && itype !== "text" ? `input[${itype}]` : "input";
          }
          const ph = normText(el.getAttribute("placeholder")).slice(0, 60);
          let desc = `${kind} "${name}"`;
          if (ph && ph.toLowerCase() !== name.toLowerCase()) {
            desc += ` (placeholder="${ph}")`;
          }
          if (tag === "select") {
            const opts = Array.from(el.options || [])
              .map((o) => normText(o.text))
              .filter(Boolean)
              .slice(0, 6);
            if (opts.length > 0) {
              desc += ` [options: ${opts.join(", ")}]`;
            }
          }
          addControlDesc(desc, `${kind}:${name.toLowerCase()}`);
        }

        // Tier 1: Core form controls, buttons, and explicit ARIA interactive roles
        const controlSelector =
          'input:not([type="hidden"]):not([type="password"]):not([type="file"]),textarea,select,button,[role="button"],[role="combobox"],[role="searchbox"],[role="textbox"],[role="option"],[role="tab"],[role="menuitem"],[role="link"]';
        try {
          const allControls = Array.from(
            document.querySelectorAll(controlSelector)
          );
          for (const el of allControls) {
            if (!isChrome(el)) collectControl(el);
          }
          for (const el of allControls) {
            if (isChrome(el)) collectControl(el);
          }
        } catch {}

        // Tier 2: Dynamic autocomplete / dropdown / suggestion items (incl. newly appeared items after actions)
        const preSet = new Set(
          Array.isArray(baselineTexts) ? baselineTexts : []
        );
        const hintRe =
          /suggest|autocomplete|dropdown|result|option|station|train|search|list|menu|picker|item/i;
        const acceptedItemEls = [];
        function hasOverlappingAcceptedItem(el) {
          return acceptedItemEls.some(
            (prev) => prev.contains(el) || el.contains(prev)
          );
        }
        try {
          // Prioritize explicit dropdown/listbox options first after actions
          if (hadActions && interactiveElements.length < MAX_INTERACTIVE) {
            const priorityOptions = Array.from(
              document.querySelectorAll(
                '[role="listbox"] [role="option"], [role="option"], [aria-selected]'
              )
            );
            for (const el of priorityOptions) {
              if (interactiveElements.length >= MAX_INTERACTIVE) break;
              if (!isVisible(el) || hasOverlappingAcceptedItem(el)) continue;
              const fullText = elemReadableText(el);
              if (fullText.length < 2 || fullText.length > 90) continue;
              const name = fullText.slice(0, 80);
              if (addControlDesc(`option "${name}"`, `click:${name.toLowerCase()}`)) {
                acceptedItemEls.push(el);
              }
            }
          }

          const suggestionSelector =
            '[role="listitem"],[tabindex]:not([tabindex="-1"]),[onclick],ul > li,ol > li,[role="listbox"] > *,[role="menu"] > *,[class*="suggest" i] > *,[class*="autocomplete" i] > *,[class*="dropdown" i] > *,[class*="result" i] > *,[class*="option" i] > *';
          const candidates = Array.from(
            document.querySelectorAll(suggestionSelector)
          );
          for (const el of candidates) {
            if (interactiveElements.length >= MAX_INTERACTIVE) break;
            if (!isVisible(el) || isChrome(el) || hasOverlappingAcceptedItem(el)) continue;
            const tag = (el.tagName || "").toLowerCase();
            if (
              tag === "input" ||
              tag === "button" ||
              tag === "select" ||
              tag === "textarea" ||
              tag === "a" ||
              tag === "nav" ||
              tag === "header" ||
              tag === "footer" ||
              tag === "main" ||
              tag === "form"
            ) {
              continue;
            }
            if (
              el.querySelector &&
              el.querySelector("ul,ol,table,form,article,section,input,select")
            ) {
              continue;
            }
            // If this item directly wraps a single anchor/button, let Tier 1 or Tier 3 represent it cleanly
            const innerInteractive = el.querySelector
              ? el.querySelector("a[href],button,[role='button'],[role='option']")
              : null;
            if (innerInteractive) {
              const innerText = normText(
                innerInteractive.innerText || innerInteractive.textContent
              );
              const ownText = normText(el.innerText || el.textContent);
              if (innerText && innerText === ownText) continue;
            }
            const rawCompact = normText(el.innerText || el.textContent);
            const fullText = elemReadableText(el);
            if (fullText.length < 2 || fullText.length > 90) continue;
            const name = fullText.slice(0, 80);
            const isNew =
              hadActions &&
              !preSet.has(rawCompact.slice(0, 80)) &&
              !preSet.has(name);
            const hasExplicitAttr =
              el.hasAttribute("onclick") ||
              el.hasAttribute("tabindex") ||
              el.getAttribute("role") === "listitem";
            const clsContext = `${el.className || ""} ${
              el.parentElement ? el.parentElement.className || "" : ""
            } ${
              el.parentElement
                ? el.parentElement.getAttribute("role") || ""
                : ""
            }`;
            const style = window.getComputedStyle
              ? window.getComputedStyle(el)
              : null;
            const hasPointer = Boolean(style && style.cursor === "pointer");
            if (
              !isNew &&
              !hasExplicitAttr &&
              !hasPointer &&
              !hintRe.test(clsContext)
            ) {
              continue;
            }
            if (addControlDesc(`item "${name}"`, `click:${name.toLowerCase()}`)) {
              acceptedItemEls.push(el);
            }
          }

          // When actions ran (e.g. fill in an autocomplete input), also surface newly appeared
          // compact leaf/row elements inside root even if the SPA uses plain divs with hashed classes.
          if (hadActions && interactiveElements.length < MAX_INTERACTIVE) {
            const postNodes = Array.from(
              root.querySelectorAll("div,li,a,span")
            );
            for (const el of postNodes) {
              if (interactiveElements.length >= MAX_INTERACTIVE) break;
              if (!isVisible(el) || isChrome(el) || hasOverlappingAcceptedItem(el)) continue;
              const tag = (el.tagName || "").toLowerCase();
              if (
                el.querySelector &&
                el.querySelector("div,ul,ol,li,table,form,input,button,a")
              ) {
                continue;
              }
              const rawCompact = normText(el.innerText || el.textContent);
              const fullText = elemReadableText(el);
              if (fullText.length < 2 || fullText.length > 90) continue;
              const name = fullText.slice(0, 80);
              if (preSet.has(rawCompact.slice(0, 80)) || preSet.has(name)) continue;
              if (tag === "a" && el.getAttribute("href")) {
                const hrefHint = formatLinkHref(el);
                if (hrefHint !== null) {
                  const desc = hrefHint
                    ? `link "${name}" (${hrefHint})`
                    : `link "${name}"`;
                  if (addControlDesc(desc, `click:${name.toLowerCase()}`)) {
                    acceptedItemEls.push(el);
                  }
                  continue;
                }
              }
              if (addControlDesc(`item "${name}"`, `click:${name.toLowerCase()}`)) {
                acceptedItemEls.push(el);
              }
            }
          }
        } catch {}

        // Tier 3: Main-content links (a[href]) outside nav/footer/aside
        try {
          const links = Array.from(root.querySelectorAll("a[href]"));
          for (const el of links) {
            if (interactiveElements.length >= MAX_INTERACTIVE) break;
            if (!isVisible(el) || isChrome(el)) continue;
            const hrefHint = formatLinkHref(el);
            if (hrefHint === null) continue;
            const name = labelFor(el).slice(0, 80);
            if (name.length < 2) continue;
            const desc = hrefHint
              ? `link "${name}" (${hrefHint})`
              : `link "${name}"`;
            addControlDesc(desc, `click:${name.toLowerCase()}`);
          }
        } catch {}

        const skipSelector =
          "script,style,noscript,svg,nav,footer,aside,iframe,template,canvas,form,[hidden],[aria-hidden='true']";

        const clone = root.cloneNode(true);
        if (clone.querySelectorAll) {
          for (const node of clone.querySelectorAll(skipSelector)) {
            node.remove();
          }
        }

        let html = clone.innerHTML || "";
        if (html.length > maxBytes) {
          html = html.slice(0, maxBytes);
        }
        let innerText = (root.innerText || body.innerText || "").trim();
        if (innerText.length > maxBytes) {
          innerText = innerText.slice(0, maxBytes);
        }
        const postBodySample = String(body.innerText || "")
          .replace(/\s+/g, " ")
          .trim()
          .slice(0, 4000);
        return { title, html, innerText, interactiveElements, postBodySample };
      },
      {
        maxBytes: maxHtmlBytes,
        hadActions: actions.length > 0,
        baselineTexts: preActionTexts,
      }
    );

    const actionsChangedPage =
      actions.length > 0
        ? finalUrl !== preActionUrl ||
          (extracted.postBodySample || "") !== preActionBodySample
        : undefined;

    return {
      ok: true,
      final_url: finalUrl,
      status,
      content_type: contentType,
      title: extracted.title || "",
      html: extracted.html || "",
      inner_text: extracted.innerText || "",
      interactive_elements: extracted.interactiveElements || [],
      blocked_requests: Array.from(blockedRequestsMap.values()),
      ...(actionsChangedPage !== undefined
        ? { actions_changed_page: actionsChangedPage }
        : {}),
    };
  } catch (err) {
    const msg = err && err.message ? String(err.message) : String(err);
    const isTimeout =
      err?.name === "TimeoutError" || /timeout/i.test(msg);
    return {
      ok: false,
      status_code: isTimeout ? 504 : 502,
      error: msg,
    };
  } finally {
    if (context) {
      await context.close().catch(() => {});
    }
    if (ownBrowser) {
      await ownBrowser.close().catch(() => {});
    }
  }
}

async function runDaemon() {
  const { chromium } = loadPlaywrightCore();
  const browser = await launchChromium(chromium, { launchTimeoutMs: 15000 });
  const idleMs = Math.max(0, Number(process.env.RKLLM_WEB_IDLE_MS ?? 300000) || 0);
  let idleTimer = null;
  let closing = false;

  async function shutdownAndExit(code = 0) {
    if (closing) return;
    closing = true;
    if (idleTimer) clearTimeout(idleTimer);
    await browser.close().catch(() => {});
    process.exit(code);
  }

  function resetIdleTimer() {
    if (idleTimer) clearTimeout(idleTimer);
    if (idleMs > 0) {
      idleTimer = setTimeout(() => {
        shutdownAndExit(0);
      }, idleMs);
      idleTimer.unref();
    }
  }

  resetIdleTimer();
  const rl = readline.createInterface({ input: process.stdin, crlfDelay: Infinity });
  for await (const line of rl) {
    const trimmed = line.trim();
    if (!trimmed) continue;
    resetIdleTimer();
    let msg;
    try {
      msg = JSON.parse(trimmed);
    } catch {
      process.stdout.write(`${JSON.stringify({ id: null, ok: false, status_code: 400, error: "Invalid JSON request" })}\n`);
      continue;
    }
    const reqId = msg.id ?? null;
    if (msg.op === "ping") {
      process.stdout.write(`${JSON.stringify({ id: reqId, ok: true, pong: true })}\n`);
      resetIdleTimer();
      continue;
    }
    if (msg.op === "shutdown") {
      process.stdout.write(`${JSON.stringify({ id: reqId, ok: true })}\n`);
      await shutdownAndExit(0);
      return;
    }
    const res = await performFetch(msg, browser);
    process.stdout.write(`${JSON.stringify({ id: reqId, ...res })}\n`);
    resetIdleTimer();
  }
  await shutdownAndExit(0);
}

async function runOneShot() {
  try {
    const req = await readStdinJson();
    const res = await performFetch(req, null);
    emit(res, res.ok ? 0 : 1);
  } catch (err) {
    const msg = err && err.message ? String(err.message) : String(err);
    emit({ ok: false, status_code: 502, error: msg }, 1);
  }
}

if (process.argv.includes("--daemon")) {
  runDaemon().catch((err) => {
    const msg = err && err.message ? String(err.message) : String(err);
    process.stderr.write(`[rkllm-playwright-fetch] daemon fatal: ${msg}\n`);
    process.exit(1);
  });
} else {
  runOneShot();
}
