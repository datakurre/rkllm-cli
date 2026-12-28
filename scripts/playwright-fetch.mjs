#!/usr/bin/env node
// Ephemeral headless Chromium fetcher driven by nixpkgs playwright-driver.
// Reads a JSON request from stdin (keeping proxy credentials off argv) and
// writes a single JSON response to stdout.

import { createRequire } from "node:module";
import path from "node:path";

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
  const launchOpts = {
    headless: true,
    handleSIGINT: false,
    handleSIGTERM: false,
    handleSIGHUP: false,
    proxy: {
      server: opts.proxy_server,
      username: opts.proxy_username,
      password: opts.proxy_password,
      bypass: "<-loopback>",
    },
    args: forceNoSandbox ? [...baseArgs, "--no-sandbox"] : baseArgs,
    timeout: opts.launchTimeoutMs,
  };

  try {
    return await chromium.launch(launchOpts);
  } catch (err) {
    if (!forceNoSandbox && isSandboxLaunchError(err)) {
      return await chromium.launch({
        ...launchOpts,
        args: [...baseArgs, "--no-sandbox"],
      });
    }
    throw err;
  }
}

function hostsShareSite(hostA, hostB) {
  const a = String(hostA || "").trim().toLowerCase().replace(/\.+$/, "");
  const b = String(hostB || "").trim().toLowerCase().replace(/\.+$/, "");
  if (!a || !b) return false;
  if (a === b) return true;
  const partsA = a.split(".");
  const partsB = b.split(".");
  if (partsA.length < 2 || partsB.length < 2) return false;
  return (
    partsA[partsA.length - 1] === partsB[partsB.length - 1] &&
    partsA[partsA.length - 2] === partsB[partsB.length - 2]
  );
}

async function resolveAccessibleLocator(page, target, kind, timeoutMs) {
  const clean = String(target || "").trim();
  if (!clean) {
    throw new Error(`Empty target for ${kind} action.`);
  }
  const perProbe = Math.max(300, Math.min(1200, Math.floor(timeoutMs / 4)));
  const candidates = [];

  if (kind === "fill" || kind === "select") {
    candidates.push(page.getByLabel(clean, { exact: false }));
    candidates.push(page.getByPlaceholder(clean, { exact: false }));
    candidates.push(page.getByRole("combobox", { name: clean, exact: false }));
    candidates.push(page.getByRole("searchbox", { name: clean, exact: false }));
    candidates.push(page.getByRole("textbox", { name: clean, exact: false }));
    candidates.push(page.getByRole("listbox", { name: clean, exact: false }));
  } else {
    candidates.push(page.getByRole("button", { name: clean, exact: false }));
    candidates.push(page.getByRole("option", { name: clean, exact: false }));
    candidates.push(page.getByRole("link", { name: clean, exact: false }));
    candidates.push(page.getByRole("tab", { name: clean, exact: false }));
    candidates.push(page.getByRole("menuitem", { name: clean, exact: false }));
    candidates.push(page.getByRole("checkbox", { name: clean, exact: false }));
    candidates.push(page.getByRole("radio", { name: clean, exact: false }));
    candidates.push(page.getByLabel(clean, { exact: false }));
    candidates.push(page.getByText(clean, { exact: false }));
  }
  candidates.push(page.locator(clean));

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
  throw new Error(`Could not find visible element matching '${clean}' for ${kind}.`);
}

async function assertNotSensitiveInput(locator, actionType) {
  const info = await locator
    .evaluate((el) => {
      const tag = (el.tagName || "").toLowerCase();
      const type = (el.getAttribute("type") || "").toLowerCase();
      return { tag, type };
    })
    .catch(() => ({ tag: "", type: "" }));
  if (info.tag === "input" && (info.type === "password" || info.type === "file")) {
    throw new Error(
      `Blocked '${actionType}' on sensitive input[type="${info.type}"].`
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

async function runDeclarativeActions(page, actions, deadline) {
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

    if (stepType === "press") {
      const key = String(step.key || "").trim();
      if (!key) continue;
      if (step.target) {
        const loc = await resolveAccessibleLocator(page, step.target, "fill", stepTimeout);
        await assertNotSensitiveInput(loc, "press");
        await loc.press(key, { timeout: stepTimeout });
      } else {
        await page.keyboard.press(key);
      }
      await settleAfterAction(page, deadline, 1500);
      continue;
    }

    if (stepType === "fill") {
      const loc = await resolveAccessibleLocator(page, step.target, "fill", stepTimeout);
      await assertNotSensitiveInput(loc, "fill");
      await loc.click({ timeout: stepTimeout }).catch(() => {});
      await loc.fill(String(step.value ?? ""), { timeout: stepTimeout });
      await settleAfterAction(page, deadline, 1500);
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

async function run() {
  let browser = null;
  try {
    const req = await readStdinJson();
    const url = String(req.url || "").trim();
    if (!url) {
      emit({ ok: false, status_code: 400, error: "Missing url." }, 1);
      return;
    }
    if (!req.proxy_server) {
      emit(
        { ok: false, status_code: 500, error: "Missing mandatory proxy_server." },
        1
      );
      return;
    }

    const parsedInit = new URL(url);
    if (parsedInit.protocol !== "http:" && parsedInit.protocol !== "https:") {
      emit(
        {
          ok: false,
          status_code: 400,
          error: `Blocked URL scheme '${parsedInit.protocol}'.`,
        },
        1
      );
      return;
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

    const deadline = Date.now() + totalTimeoutMs;
    const remainingMs = () => Math.max(250, deadline - Date.now());

    const { chromium } = loadPlaywrightCore();
    browser = await launchChromium(chromium, {
      proxy_server: String(req.proxy_server),
      proxy_username: req.proxy_username ? String(req.proxy_username) : undefined,
      proxy_password: req.proxy_password ? String(req.proxy_password) : undefined,
      launchTimeoutMs: Math.min(10000, remainingMs()),
    });

    const context = await browser.newContext({
      serviceWorkers: "block",
      javaScriptEnabled: true,
      bypassCSP: false,
      ignoreHTTPSErrors: false,
      acceptDownloads: false,
      viewport: { width: 1280, height: 800 },
      ...(userAgent ? { userAgent } : {}),
    });

    const page = await context.newPage();
    let mainNavCount = 0;
    let activeSiteHost = parsedInit.hostname;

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

      const method = String(request.method() || "GET").toUpperCase();
      if (method !== "GET" && method !== "HEAD") {
        const sameSite =
          allowSameSitePost &&
          method === "POST" &&
          (hostsShareSite(parsedReq.hostname, activeSiteHost) ||
            hostsShareSite(parsedReq.hostname, parsedInit.hostname));
        if (!sameSite) {
          await route.abort("blockedbyclient");
          return;
        }
      }

      const isNav = request.isNavigationRequest();
      if (isNav) {
        if (request.frame() !== page.mainFrame()) {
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
        activeSiteHost = parsedReq.hostname || activeSiteHost;
      }

      const rtype = String(request.resourceType() || "").toLowerCase();
      if (rtype !== "document" && blockedTypes.has(rtype)) {
        await route.abort("blockedbyclient");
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
      emit(
        {
          ok: false,
          status_code: 502,
          error: "Browser navigation returned no HTTP response.",
        },
        1
      );
      return;
    }

    const status = response.status();
    const headers = response.headers();
    const contentType = headers["content-type"] || "text/html";
    const mime = contentType.split(";")[0].trim().toLowerCase();

    if (status >= 400) {
      emit(
        {
          ok: false,
          status_code: 502,
          upstream_status: status,
          error: `Upstream returned HTTP ${status} for ${page.url() || url}.`,
        },
        1
      );
      return;
    }

    // Wait briefly for SPA hydration / XHR bursts without stalling on long-polls.
    if (mime === "text/html" || mime === "application/xhtml+xml") {
      await settleAfterAction(page, deadline, 2500);
      if (actions.length > 0) {
        await runDeclarativeActions(page, actions, deadline);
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
      emit({
        ok: true,
        final_url: finalUrl,
        status,
        content_type: contentType,
        title: "",
        html: "",
        inner_text: bodyText,
        interactive_elements: [],
      });
      return;
    }

    const extracted = await page.evaluate((maxBytes) => {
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
        const style = window.getComputedStyle ? window.getComputedStyle(el) : null;
        if (style && (style.display === "none" || style.visibility === "hidden")) {
          return false;
        }
        const rect = el.getBoundingClientRect ? el.getBoundingClientRect() : null;
        if (rect && rect.width === 0 && rect.height === 0) {
          return false;
        }
        return true;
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
            const lbl = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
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

      const interactiveElements = [];
      const seenControls = new Set();
      const controlSelector =
        'input:not([type="hidden"]):not([type="password"]):not([type="file"]),textarea,select,button,[role="button"],[role="combobox"],[role="searchbox"],[role="textbox"],[role="option"],[role="tab"]';
      try {
        const nodes = document.querySelectorAll(controlSelector);
        for (const el of nodes) {
          if (interactiveElements.length >= 25) break;
          if (!isVisible(el)) continue;
          const tag = (el.tagName || "").toLowerCase();
          const role = normText(el.getAttribute("role")).toLowerCase();
          const itype = normText(el.getAttribute("type")).toLowerCase();
          const name = labelFor(el).slice(0, 80);
          if (!name) continue;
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
          if (!seenControls.has(desc)) {
            seenControls.add(desc);
            interactiveElements.push(desc);
          }
        }
      } catch {}

      const skipSelector =
        "script,style,noscript,svg,nav,footer,aside,iframe,template,canvas,form,[hidden],[aria-hidden='true']";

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

      const root = pickRoot();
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
      return { title, html, innerText, interactiveElements };
    }, maxHtmlBytes);

    emit({
      ok: true,
      final_url: finalUrl,
      status,
      content_type: contentType,
      title: extracted.title || "",
      html: extracted.html || "",
      inner_text: extracted.innerText || "",
      interactive_elements: extracted.interactiveElements || [],
    });
  } catch (err) {
    const msg = err && err.message ? String(err.message) : String(err);
    const isTimeout =
      err?.name === "TimeoutError" || /timeout/i.test(msg);
    emit(
      {
        ok: false,
        status_code: isTimeout ? 504 : 502,
        error: msg,
      },
      1
    );
  } finally {
    if (browser) {
      await browser.close().catch(() => {});
    }
  }
}

run();
