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
    const blockedTypes = new Set(
      Array.isArray(req.block_resource_types)
        ? req.block_resource_types.map((t) => String(t).toLowerCase())
        : ["image", "media", "font", "stylesheet"]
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

    await context.route("**/*", async (route) => {
      const request = route.request();
      const reqUrl = request.url();
      let proto = "";
      try {
        proto = new URL(reqUrl).protocol;
      } catch {
        await route.abort("blockedbyclient");
        return;
      }
      if (proto !== "http:" && proto !== "https:") {
        await route.abort("blockedbyclient");
        return;
      }
      const rtype = String(request.resourceType() || "").toLowerCase();
      if (rtype !== "document" && blockedTypes.has(rtype)) {
        await route.abort("blockedbyclient");
        return;
      }
      await route.continue();
    });

    const page = await context.newPage();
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
      const settleMs = Math.min(2500, Math.max(0, deadline - Date.now() - 500));
      if (settleMs > 200) {
        await page
          .waitForLoadState("networkidle", { timeout: settleMs })
          .catch(() => {});
      }
      // Small yield for microtasks / framework commit frames.
      const extraMs = Math.min(250, Math.max(0, deadline - Date.now() - 250));
      if (extraMs > 50) {
        await page.waitForTimeout(extraMs).catch(() => {});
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
      });
      return;
    }

    const extracted = await page.evaluate((maxBytes) => {
      const title = (document.title || "").replace(/\s+/g, " ").trim();
      const body = document.body;
      if (!body) {
        return { title, html: "", innerText: "" };
      }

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
      return { title, html, innerText };
    }, maxHtmlBytes);

    emit({
      ok: true,
      final_url: finalUrl,
      status,
      content_type: contentType,
      title: extracted.title || "",
      html: extracted.html || "",
      inner_text: extracted.innerText || "",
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
