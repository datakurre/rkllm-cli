# AGENTS.md

Workspace instructions and `agent-sandbox` configuration for `rkllm-cli`.

## Sandbox Network Policy

The fenced `toml agent-sandbox` block below is consumed by both `agent-sandbox --proxy` (for Nix/Python/Elm builds and tests) and `agent-sandbox browser` (when attaching a host browser over CDP).

To let the agent verify your **live** `rkllm serve` instance on Jolla Mind2 over Tailscale in the host browser:

1. Either add your Mind2 Tailscale hostname (`"<mind2>.<your-tailnet>.ts.net:443"`) to `allow` below and relaunch, **or** grant it live without restarting:

   ```sh
   # Terminal 1 (on host): start disposable Chromium with CDP on 127.0.0.1:9222
   agent-sandbox browser

   # Terminal 2 (on host): allow only your Mind2 Tailnet URL for the browser (live, no restart)
   agent-sandbox ctl policy allow <mind2>.<your-tailnet>.ts.net:443 --browser

   # Relaunch the sandbox attached to the browser (keeping your usual flags)
   agent-sandbox --browser -- <agent>
   ```

2. If you want the browser to reach a **local mock/dev server running inside the sandbox**, pass `--ports --browser` and bind the server to `0.0.0.0` (not `127.0.0.1`).

```toml agent-sandbox
[network]
allow = [
  # Nix binary caches and flake inputs
  "cache.nixos.org:443",
  "github.com:443",
  "*.githubusercontent.com:443",
  # QuickJS-WASM npm tarballs and Pyodide pull-through cache verification
  "registry.npmjs.org:443",
  "cdn.jsdelivr.net:443",
  # Python tooling / uv wheels for test runs
  "pypi.org:443",
  "files.pythonhosted.org:443",
  # Uncomment and replace with your Jolla Mind2 Tailnet host for live browser verification
  # (relaunch required after editing AGENTS.md, or use `agent-sandbox ctl policy allow <host>:443 --browser` live):
  # "mind2.your-tailnet.ts.net:443",
]
```

## Live Browser Verification Notes

When verifying a live `rkllm serve` WebUI over CDP (`http://127.0.0.1:9222`):

- Attach Playwright `console`, `pageerror`, and `requestfailed` listeners before `page.goto(...)`.
- The Elm PWA emits structured DevTools console logs prefixed with `[rkllm-webui]` and `[rkllm-sandbox]`:
  - `[rkllm-webui] init` / `sandbox iframe ready`
  - `[rkllm-webui] stream start` / `stream done` / `stream aborted` / `stream error`
  - `[rkllm-webui] tool start` / `tool done` / `web_fetch rejected/failed`
  - `[rkllm-webui] quickjs assets loaded` / `pyodide core loaded` / `pyodide asset fetched`
  - `[rkllm-sandbox] ready` / `run-js start|done|timeout` / `run-python start|done|timeout`
- Verify:
  1. `GET /health` shows `webui: true`, `web_fetch: true`, `quickjs: true`, `pyodide: true`.
  2. `GET /sandbox.html` serves `Content-Security-Policy` containing `default-src 'none'` and `connect-src 'none'`.
  3. Attaching a local CSV/JSON file + enabling **JS WASM** executes `run_js` cleanly inside the null-origin iframe with `typeof fetch === "undefined"`.
  4. Enabling **Web Fetch** triggers the click-to-approve URL card for model-generated URLs and blocks SSRF targets (`127.0.0.1`, `100.64.0.1`) with HTTP 403.
  5. Enabling **Python WASM** loads Pyodide core/wheels exclusively via same-origin `/vendor/pyodide/*` (zero third-party CDN requests from the browser).
