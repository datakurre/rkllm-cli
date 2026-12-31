#!/usr/bin/env node
// Warm air-gapped headless Chromium sandbox RPC daemon (chromium-sandbox role).
// Reads NDJSON requests from stdin and writes NDJSON responses to stdout.
// Runs ONLY inside fail-closed OS sandboxing (bubblewrap/firejail) on the host.

import fs from "node:fs";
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

async function launchAirgappedChromium(chromium, timeoutMs) {
  const baseArgs = [
    "--proxy-server=http://127.0.0.1:9",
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
  const launchOpts = {
    headless: true,
    handleSIGINT: false,
    handleSIGTERM: false,
    handleSIGHUP: false,
    args: forceNoSandbox ? [...baseArgs, "--no-sandbox"] : baseArgs,
    timeout: timeoutMs,
  };

  try {
    return await chromium.launch(launchOpts);
  } catch (err) {
    if (!forceNoSandbox && isSandboxLaunchError(err)) {
      throw new Error(
        "Chromium sandbox failed to initialize inside chromium-sandbox."
      );
    }
    throw err;
  }
}

const SAFE_PYODIDE_NAME_RE = /^[A-Za-z0-9._+-]{1,160}$/;

function resolveSafeFile(baseDir, rawName) {
  if (!baseDir) return null;
  const clean = String(rawName || "").trim();
  if (
    !SAFE_PYODIDE_NAME_RE.test(clean) ||
    clean === "." ||
    clean === ".." ||
    clean.includes("/") ||
    clean.includes("\\")
  ) {
    return null;
  }
  const root = path.resolve(baseDir);
  const full = path.resolve(root, clean);
  if (!full.startsWith(root + path.sep)) return null;
  if (!fs.existsSync(full) || !fs.statSync(full).isFile()) return null;
  return full;
}

function contentTypeFor(name) {
  const lower = String(name || "").toLowerCase();
  if (lower.endsWith(".js") || lower.endsWith(".mjs")) {
    return "application/javascript; charset=utf-8";
  }
  if (lower.endsWith(".wasm")) return "application/wasm";
  if (lower.endsWith(".json")) return "application/json; charset=utf-8";
  if (lower.endsWith(".html")) return "text/html; charset=utf-8";
  return "application/octet-stream";
}

const RUNNER_HTML = `<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8" /><title>RKLLM Host Sandbox Runner</title></head>
<body>
<iframe id="sb" sandbox="allow-scripts" src="https://sandbox.local/sandbox.html"></iframe>
<script>
(function () {
  "use strict";
  const frame = document.getElementById("sb");
  let ready = false;
  const waitReady = [];
  let cachedPyCore = null;
  let cachedDocs = null;

  window.addEventListener("message", async (ev) => {
    const data = ev.data;
    if (!data) return;
    if (data.type === "sandbox-ready") {
      ready = true;
      while (waitReady.length) waitReady.shift()();
      return;
    }
    if (data.type === "sandbox-pyodide-asset-request") {
      try {
        const resp = await fetch("https://sandbox.local/pyodide/" + encodeURIComponent(data.filename));
        if (!resp.ok) throw new Error("HTTP " + resp.status);
        const buf = await resp.arrayBuffer();
        frame.contentWindow.postMessage({
          type: "sandbox-pyodide-asset-response",
          proxyId: data.proxyId,
          ok: true,
          bytes: buf
        }, "*", [buf]);
      } catch (err) {
        frame.contentWindow.postMessage({
          type: "sandbox-pyodide-asset-response",
          proxyId: data.proxyId,
          ok: false,
          error: (err && err.message) ? err.message : String(err)
        }, "*");
      }
      return;
    }
    if (data.type === "sandbox-result" && window.__rkllmResolve) {
      const fn = window.__rkllmResolve;
      window.__rkllmResolve = null;
      fn(data);
    }
  });

  async function ensureReady() {
    if (ready) return;
    frame.contentWindow.postMessage({ type: "sandbox-ping" }, "*");
    await new Promise((resolve) => waitReady.push(resolve));
  }

  async function loadPyCore() {
    if (cachedPyCore) return cachedPyCore;
    const names = ["pyodide.js", "pyodide.asm.mjs", "pyodide.asm.wasm", "python_stdlib.zip", "pyodide-lock.json"];
    const pairs = await Promise.all(names.map(async (n) => {
      const r = await fetch("https://sandbox.local/pyodide/" + n);
      if (!r.ok) throw new Error("Missing cached Pyodide core asset: " + n);
      return [n, await r.arrayBuffer()];
    }));
    cachedPyCore = Object.fromEntries(pairs);
    return cachedPyCore;
  }

  async function loadDocsBundle() {
    if (cachedDocs !== null) return cachedDocs;
    const r = await fetch("https://sandbox.local/vendor/docs/docs-parser.js");
    if (!r.ok) throw new Error("Missing docs-parser.js asset");
    cachedDocs = await r.text();
    return cachedDocs;
  }

  function b64ToBuf(b64) {
    const bin = atob(b64 || "");
    const u8 = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) u8[i] = bin.charCodeAt(i);
    return u8.buffer;
  }

  window.rkllmExecPython = async function (req) {
    await ensureReady();
    const core = await loadPyCore();
    const assets = {};
    const transfer = [];
    for (const [k, buf] of Object.entries(core)) {
      const copy = buf.slice(0);
      assets[k] = copy;
      transfer.push(copy);
    }
    const binaryFiles = {};
    for (const [name, b64] of Object.entries(req.binary_files_b64 || {})) {
      const buf = b64ToBuf(b64);
      binaryFiles[name] = buf;
      transfer.push(buf);
    }
    return await new Promise((resolve) => {
      window.__rkllmResolve = resolve;
      frame.contentWindow.postMessage({
        type: "run-python",
        id: 1,
        code: String(req.code || ""),
        files: req.files || {},
        binaryFiles,
        packages: req.packages || [],
        optionalPackages: [],
        timeoutMs: Number(req.timeout_ms) || 45000,
        maxOutputChars: Number(req.max_output_chars) || 24576,
        assets
      }, "*", transfer);
    });
  };

  window.rkllmParseDoc = async function (req) {
    await ensureReady();
    const bundleText = await loadDocsBundle();
    const bytes = b64ToBuf(req.bytes_b64 || "");
    return await new Promise((resolve) => {
      window.__rkllmResolve = resolve;
      frame.contentWindow.postMessage({
        type: "parse-doc",
        id: 2,
        filename: String(req.filename || "document"),
        bytes,
        timeoutMs: Number(req.timeout_ms) || 20000,
        bundleText
      }, "*", [bytes]);
    });
  };
})();
</script>
</body>
</html>`;

async function createSandboxContext(browser, webuiDir, pyodideDir) {
  const context = await browser.newContext({
    offline: true,
    serviceWorkers: "block",
    javaScriptEnabled: true,
    bypassCSP: false,
    ignoreHTTPSErrors: false,
    acceptDownloads: false,
    viewport: { width: 1280, height: 800 },
  });

  if (typeof context.routeWebSocket === "function") {
    await context.routeWebSocket("**/*", (ws) => {
      try { ws.close(); } catch {}
    });
  }

  await context.route("**/*", async (route) => {
    const reqUrl = route.request().url();
    if (reqUrl === "https://sandbox.local/runner.html") {
      await route.fulfill({
        status: 200,
        contentType: "text/html; charset=utf-8",
        body: RUNNER_HTML,
      });
      return;
    }
    if (reqUrl === "https://sandbox.local/sandbox.html") {
      const p = path.resolve(webuiDir || "", "sandbox.html");
      if (!webuiDir || !fs.existsSync(p)) {
        await route.abort("failed");
        return;
      }
      await route.fulfill({
        status: 200,
        contentType: "text/html; charset=utf-8",
        headers: {
          "Content-Security-Policy":
            "default-src 'none'; script-src 'unsafe-inline' 'wasm-unsafe-eval' blob:; worker-src blob:; connect-src 'none';",
        },
        body: fs.readFileSync(p),
      });
      return;
    }
    if (reqUrl === "https://sandbox.local/vendor/docs/docs-parser.js") {
      const p = path.resolve(webuiDir || "", "vendor", "docs", "docs-parser.js");
      if (!webuiDir || !fs.existsSync(p)) {
        await route.abort("failed");
        return;
      }
      await route.fulfill({
        status: 200,
        contentType: "application/javascript; charset=utf-8",
        body: fs.readFileSync(p),
      });
      return;
    }
    if (reqUrl.startsWith("https://sandbox.local/pyodide/")) {
      const rawName = decodeURIComponent(reqUrl.slice("https://sandbox.local/pyodide/".length));
      const fpath = resolveSafeFile(pyodideDir, rawName);
      if (!fpath) {
        await route.fulfill({ status: 404, body: "Not cached" });
        return;
      }
      await route.fulfill({
        status: 200,
        contentType: contentTypeFor(rawName),
        body: fs.readFileSync(fpath),
      });
      return;
    }
    await route.abort("blockedbyclient");
  });

  return context;
}

async function handleOp(browser, msg) {
  const op = String(msg.op || "").trim();
  const webuiDir = String(msg.webui_dir || process.env.RKLLM_WEBUI_DIR || "").trim();
  const pyodideDir = String(msg.pyodide_dir || process.env.RKLLM_PYODIDE_CACHE_DIR || "").trim();
  const timeoutMs = Math.max(2000, Math.min(180000, Number(msg.timeout_ms) || 45000));

  if (op === "ping") {
    return { ok: true, pong: true };
  }

  if (op === "run_python" || op === "parse_doc") {
    if (!webuiDir) {
      return { ok: false, status_code: 503, error: "RKLLM_WEBUI_DIR not configured for chromium-sandbox." };
    }
    if (op === "run_python" && !pyodideDir) {
      return { ok: false, status_code: 503, error: "Pyodide cache directory not configured for chromium-sandbox." };
    }
    let context = null;
    try {
      context = await createSandboxContext(browser, webuiDir, pyodideDir);
      const page = await context.newPage();
      await page.goto("https://sandbox.local/runner.html", { waitUntil: "load", timeout: 10000 });
      if (op === "run_python") {
        const res = await page.evaluate(
          (arg) => window.rkllmExecPython(arg),
          {
            code: msg.code || "",
            files: msg.files || {},
            binary_files_b64: msg.binary_files_b64 || {},
            packages: msg.packages || [],
            timeout_ms: timeoutMs,
            max_output_chars: msg.max_output_chars || 24576,
          }
        );
        return {
          ok: Boolean(res && res.ok),
          stdout: (res && res.stdout) || "",
          stderr: (res && res.stderr) || "",
          result: (res && res.result) || "",
          error: (res && res.error) || "",
          images: Array.isArray(res && res.images) ? res.images : [],
          files: Array.isArray(res && res.files) ? res.files : [],
        };
      }
      const docRes = await page.evaluate(
        (arg) => window.rkllmParseDoc(arg),
        {
          filename: msg.filename || "document",
          bytes_b64: msg.bytes_b64 || "",
          timeout_ms: timeoutMs,
        }
      );
      return {
        ok: Boolean(docRes && docRes.ok),
        doc: (docRes && docRes.doc) || null,
        error: (docRes && docRes.error) || "",
      };
    } finally {
      if (context) {
        await context.close().catch(() => {});
      }
    }
  }

  if (op === "render_pdf") {
    let context = null;
    try {
      context = await browser.newContext({
        offline: true,
        serviceWorkers: "block",
        javaScriptEnabled: false,
        bypassCSP: false,
        acceptDownloads: false,
        viewport: { width: 1280, height: 800 },
      });
      await context.route("**/*", async (route) => {
        await route.abort("blockedbyclient");
      });
      const page = await context.newPage();
      await page.setContent(String(msg.html || ""), {
        waitUntil: "load",
        timeout: Math.min(20000, timeoutMs),
      });
      const pdfBuf = await page.pdf({
        format: "A4",
        printBackground: true,
        margin: { top: "14mm", right: "14mm", bottom: "14mm", left: "14mm" },
      });
      return {
        ok: true,
        pdf_base64: Buffer.from(pdfBuf).toString("base64"),
      };
    } finally {
      if (context) {
        await context.close().catch(() => {});
      }
    }
  }

  return { ok: false, status_code: 400, error: `Unknown sandbox op '${op}'.` };
}

async function main() {
  const { chromium } = loadPlaywrightCore();
  const browser = await launchAirgappedChromium(chromium, 15000);
  const idleMs = Math.max(0, Number(process.env.RKLLM_SANDBOX_IDLE_MS ?? 300000) || 0);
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
    } catch (err) {
      process.stdout.write(`${JSON.stringify({ id: null, ok: false, error: "Invalid JSON request" })}\n`);
      continue;
    }
    const reqId = msg.id ?? null;
    if (msg.op === "shutdown") {
      process.stdout.write(`${JSON.stringify({ id: reqId, ok: true })}\n`);
      await shutdownAndExit(0);
      return;
    }
    try {
      const res = await handleOp(browser, msg);
      process.stdout.write(`${JSON.stringify({ id: reqId, ...res })}\n`);
    } catch (err) {
      process.stdout.write(
        `${JSON.stringify({
          id: reqId,
          ok: false,
          status_code: 500,
          error: (err && err.message) ? err.message : String(err),
        })}\n`
      );
    }
    resetIdleTimer();
  }
  await shutdownAndExit(0);
}

main().catch((err) => {
  process.stderr.write(`[rkllm-playwright-sandbox] fatal: ${err && err.message ? err.message : String(err)}\n`);
  process.exit(1);
});
