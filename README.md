# rkllm-cli

CLI, OpenAI-compatible HTTP server, and local-first Elm PWA for Rockchip RKLLM Runtime v2.0.0 (`aarch64-linux`, e.g. RK3588 / Jolla Mind2).

## Commands

Both `rkllm repl` and `rkllm serve` accept either a local `.rkllm` file path or a Hugging Face repository ID (optionally narrowed with `--model-file`).

### RK3588 model files

The following RK3588 model files can be used with `rkllm repl` or `rkllm serve`. For `serve`, pass the corresponding `--model-name`:

| Model file | Server model ID |
| --- | --- |
| `Qwen3.5-4B-rk3588-w8a8-opt-1-hybrid-ratio-0.0.rkllm` | `Qwen/Qwen3.5-4B` |
| `Qwen3.5-9B-rk3588-w4a8-opt-1-hybrid-ratio-0.0.rkllm` | `Qwen/Qwen3.5-9B` |
| `gemma-4-12B-it-rk3588-w4a8-opt-1-hybrid-ratio-0.0.rkllm` | `google/gemma-4-12B-it` |
| `gemma-4-E4B-it-rk3588-w8a8-opt-1-hybrid-ratio-0.0.rkllm` | `google/gemma-4-E4B-it` |

Start the OpenAI-compatible server with the matching command. These examples use the same host, port, context, CPU affinity, and performance options; the chat template is detected automatically from each filename and is specified explicitly here.

```bash
# Qwen3.5: checkpoint prefix reuse is recommended
rkllm serve ./Qwen3.5-4B-rk3588-w8a8-opt-1-hybrid-ratio-0.0.rkllm \
  --model-name Qwen/Qwen3.5-4B \
  --host 0.0.0.0 \
  --port 8080 \
  --max-context-len 16384 \
  --cpu-order 4,5,6,7 \
  --chat-template chatml \
  --checkpoint \
  --perf
rkllm serve ./Qwen3.5-9B-rk3588-w4a8-opt-1-hybrid-ratio-0.0.rkllm \
  --model-name Qwen/Qwen3.5-9B \
  --host 0.0.0.0 \
  --port 8080 \
  --max-context-len 16384 \
  --cpu-order 4,5,6,7 \
  --chat-template chatml \
  --checkpoint \
  --perf

# Gemma 4
rkllm serve ./gemma-4-12B-it-rk3588-w4a8-opt-1-hybrid-ratio-0.0.rkllm \
  --model-name google/gemma-4-12B-it \
  --host 0.0.0.0 \
  --port 8080 \
  --max-context-len 16384 \
  --cpu-order 4,5,6,7 \
  --chat-template gemma4 \
  --perf
rkllm serve ./gemma-4-E4B-it-rk3588-w8a8-opt-1-hybrid-ratio-0.0.rkllm \
  --model-name google/gemma-4-E4B-it \
  --host 0.0.0.0 \
  --port 8080 \
  --max-context-len 16384 \
  --cpu-order 4,5,6,7 \
  --chat-template gemma4 \
  --perf
```

For Nix, replace `rkllm serve` with `nix run github:datakurre/rkllm-cli -- serve` in each command. Use a context length supported by the model and device; configure clients with the same value. Binding to `0.0.0.0` makes the server reachable on network interfaces, so restrict access with a firewall or configure `--api-key` on untrusted networks.

### Interactive REPL (`rkllm repl`)

```bash
rkllm repl ./Qwen3.5-9B-rk3588-w4a8-opt-1-hybrid-ratio-0.0.rkllm \
  --max-context-len 8192 \
  --cpu-order 4,5,6,7 \
  --perf
```

Or run directly via Nix on `aarch64-linux` (automatically wraps `LIBRKLLMRT_PATH` and `RKLLM_WEBUI_DIR`):

```bash
nix run github:datakurre/rkllm-cli -- repl ./Qwen3.5-9B-rk3588-w4a8-opt-1-hybrid-ratio-0.0.rkllm --max-context-len 8192
```

Useful REPL options and commands:
- `--max-context-len` (default `4096`) and `--max-new-tokens` (default `-1`, resolved to `max_context_len`).
- `--cpu-order 4,5,6,7` — pin worker threads to RK3588 big cores.
- `--thinking / --no-thinking` — toggle thinking mode on models such as Qwen3 / Qwen3.5.
- `--keep-history / --no-keep-history` and `--checkpoint / --no-checkpoint` — control KV-cache history vs v2.0.0 prefix checkpointing.
- `--use-hf-tokenizer` — tokenize with Hugging Face `AutoTokenizer` (when passing a Hugging Face repo ID).
- Interactive commands: `clear` / `/clear` (reset KV cache), `exit` / `quit`.

### OpenAI-Compatible Server (`rkllm serve`)

Serves `/v1/models`, `/v1/chat/completions` (streaming SSE, reasoning, tool calling), `/v1/completions`, `/v1/kv_cache/clear`, `/health`, and the built-in Elm PWA at `/` behind a strict single-worker FIFO queue so concurrent client requests never collide on the RK3588 NPU.

```bash
rkllm serve ./Qwen3.5-9B-rk3588-w4a8-opt-1-hybrid-ratio-0.0.rkllm \
  --model-name Qwen/Qwen3.5-9B \
  --host 127.0.0.1 \
  --port 8080 \
  --max-context-len 16384 \
  --cpu-order 4,5,6,7 \
  --checkpoint \
  --perf
```

Or via Nix on `aarch64-linux`:

```bash
nix run github:datakurre/rkllm-cli -- serve ./Qwen3.5-9B-rk3588-w4a8-opt-1-hybrid-ratio-0.0.rkllm \
  --model-name Qwen/Qwen3.5-9B \
  --max-context-len 16384 \
  --cpu-order 4,5,6,7 \
  --checkpoint \
  --perf
```

Key options:
- `-c, --config` (`RKLLM_CONFIG`) — TOML or JSON configuration file defining server defaults and multiple switchable models (omit the positional `MODEL` argument when using `--config`).
- `--max-context-len` (default `8192`) and `--max-new-tokens` (default `-1`, resolved to `max_context_len`).
- `--chat-template auto|chatml|gemma4|hf|runtime` — auto-detects ChatML (Qwen2.5/3/3.5), Gemma 4, Hugging Face (`--tokenizer`), or RKLLM runtime default.
- `--checkpoint / --no-checkpoint` — enables RKLLM v2.0.0 in-memory prefix checkpointing (recommended for Qwen3.5 / linear-attention models). When disabled, the KV cache is cleared between independent requests.
- `--thinking / --no-thinking` — default thinking mode (can be overridden per request via `enable_thinking`, `chat_template_kwargs.enable_thinking`, or `reasoning_effort`).
- `--api-key` (or `RKLLM_API_KEY`) — optional Bearer token required on `/v1/*`.
- `--webui / --no-webui` & `--webui-dir` (or `RKLLM_WEBUI_DIR`) — serves the built-in Elm PWA at `/` (pre-wired automatically in the Nix `rkllm-cli` package).
- `--web-fetch / --no-web-fetch` — enables the SSRF-hardened `POST /v1/tools/fetch` endpoint for the WebUI's `web_fetch` tool.
- `--pyodide-cache / --no-pyodide-cache`, `--pyodide-cache-dir` (`RKLLM_PYODIDE_CACHE_DIR`), `--pyodide-max-cache-mb` — SHA-256 verified pull-through cache at `/vendor/pyodide/*` for browser Python WASM analysis.
- `--vision-model` (`RKLLM_VISION_MODEL`), `--vision-core-num`, `--vision-keep-loaded / --no-vision-keep-loaded`, `--image-start`, `--image-end`, `--image-content` — optional matching `.rknn` vision encoder for multimodal photo/image input (automatically sets `base_domain_id=1` on RK3588 and enables OpenAI `image_url` data URIs + the WebUI **+ Photo** camera button).

#### Configuration file & dynamic model switching (`--config`)

Create a TOML (or JSON) config file (e.g. `rkllm.toml`) to define all your local models once and switch between them at runtime from the WebUI topbar dropdown, `POST /v1/models/select`, or automatically whenever an OpenAI client (`pi`, `opencode`, etc.) requests another configured `"model"` ID:

```toml
[server]
host = "127.0.0.1"
port = 8080
default_model = "Qwen/Qwen3.5-9B"
perf = true

[defaults]
max_context_len = 16384
cpu_order = "4,5,6,7"

[models."Qwen/Qwen3.5-9B"]
model = "./Qwen3.5-9B-rk3588-w4a8-opt-1-hybrid-ratio-0.0.rkllm"
# vision_model = "./qwen3.5_vision_rk3588.rknn"
chat_template = "chatml"
checkpoint = true

[models."Qwen/Qwen3.5-4B"]
model = "./Qwen3.5-4B-rk3588-w8a8-opt-1-hybrid-ratio-0.0.rkllm"
chat_template = "chatml"
checkpoint = true

[models."google/gemma-4-12B-it"]
model = "./gemma-4-12B-it-rk3588-w4a8-opt-1-hybrid-ratio-0.0.rkllm"
chat_template = "gemma4"
checkpoint = false

[models."google/gemma-4-E4B-it"]
model = "./gemma-4-E4B-it-rk3588-w8a8-opt-1-hybrid-ratio-0.0.rkllm"
chat_template = "gemma4"
checkpoint = false
```

Start the server with the config file (relative paths are resolved relative to the config file's directory; explicit CLI flags override `[server]` values):

```bash
rkllm serve --config ./rkllm.toml
# Or override the initially loaded model:
rkllm serve --config ./rkllm.toml --model-name Qwen/Qwen3.5-4B
```

Because RK3588 shares unified RAM with the NPU, only one model is resident at a time: switching unloads the current `.rkllm` (and `.rknn` vision encoder) under the FIFO NPU lock before loading the requested model.

### Built-in Elm PWA Web UI (`webui/`)

`rkllm-cli` includes a local-first Progressive Web App written in Elm 0.19.2 (`webui/src/Main.elm`) and packaged reproducibly with Nix (`pkgs/webui.nix`):

- **Zero backend state or telemetry:** conversations, system prompt, and settings stay in browser `localStorage`.
- **Full streaming & reasoning support:** streams SSE tokens from `/v1/chat/completions`, renders collapsible thinking/reasoning blocks and fenced code blocks with copy buttons, supports aborting generation mid-stream, and shows token/speed stats.
- **Safe everyday tools (opt-in toggles in the composer):**
  - **Web Fetch (`web_fetch`):** runs server-side via `POST /v1/tools/fetch` with strict SSRF protection (ports 80/443 only, `ip.is_global` + IPv4-mapped IPv6 unwrap blocking loopback, LAN, and Tailscale `100.64.0.0/10` / `fc00::/7`, DNS-pinned sockets with TLS hostname verification, manual redirect re-validation, 1.5 MB cap, HTML→Markdown extraction) and click-to-approve URL confirmation in the UI for model-generated URLs.
  - **JS WASM (`run_js`):** QuickJS-WASM bundled via Nix (`/vendor/quickjs/*`, ~540 KB total) executing in a null-origin `<iframe sandbox="allow-scripts">` (`CSP: connect-src 'none'`) + Web Worker with 32 MB memory cap and 10s timeout—0 MB Mind2 RAM.
  - **Python WASM (`run_python`):** Pyodide 314.0.8 executed inside the same null-origin browser sandbox, backed by Mind2's SHA-256 verified `/vendor/pyodide/*` pull-through cache (`numpy`, `pandas`, inline `matplotlib` charts).
  - **Local document & file attachments (`+ File`):** attach **PDF** (`.pdf`), **Office** (`.docx`, `.pptx`, `.xlsx`, `.xls`, `.odt`, `.ods`, `.odp` up to 15 MB), and `.csv`/`.json`/`.txt`/log/code files (up to 2 MB) in browser memory—parsed inside the null-origin sandbox via Nix-bundled `fflate` + `txml` + `unpdf` (`/vendor/docs/docs-parser.js`) and exposed via built-in `read_document` / `search_document` tools (plus `FILES[filename]` and raw binary `/files/<filename>` in Python WASM for `pandas.read_excel(..., engine="calamine")`).
  - **Multimodal camera & photo input (`+ Photo`):** automatically enabled when `rkllm serve` is started with `--vision-model <encoder.rknn>`—supports taking a photo on mobile, picking images, or pasting from clipboard (resized client-side and sent as base64 `image_url` to RKNN + `RKLLM_INPUT_MULTIMODAL`).
- **Mobile PWA ready:** includes `manifest.webmanifest`, `icon.svg`, and an offline-shell service worker (`sw.js`) that caches static/QuickJS assets while bypassing `/v1/*` and `/health` so SSE streams are never buffered.

Build the Elm PWA standalone with Nix (works on both `x86_64-linux` and `aarch64-linux`):

```bash
nix build .#webui
rkllm serve ./Qwen3.5-9B-rk3588-w4a8-opt-1-hybrid-ratio-0.0.rkllm --webui-dir ./result
```

When running the packaged `aarch64-linux` flake output (`nix run github:datakurre/rkllm-cli -- serve ...`), `RKLLM_WEBUI_DIR` is wrapped automatically.

To regenerate Nix Elm dependency metadata after editing `webui/elm.json`:

```bash
cd webui
elm2nix convert > elm-srcs.nix
nixfmt elm-srcs.nix
elm2nix snapshot
```

### Live Monitor Dashboard (`rkllm top`)

Auto-refreshing terminal dashboard for RK3588 / Mind2 RAM, Swap, CPU, 3-core NPU load, NPU clock/governor, SoC/NPU thermals, active `rkllm` process RSS/peak/swap, and live `rkllm serve` `/health` status:

```bash
# Run with root/devel-su so /sys/kernel/debug/rknpu/load is readable
sudo rkllm top
# Custom interval or single snapshot:
rkllm top -n 0.5
rkllm top --once
```

---

## Running on Tailscale (e.g. Jolla Mind2)

The recommended setup keeps `rkllm serve` bound to loopback (`127.0.0.1`) and uses **Tailscale Serve** for automatic HTTPS and MagicDNS access restricted strictly to your tailnet.

### 1. Start `rkllm serve` on the RK3588 host

On your Mind2 / RK3588 device:

```bash
rkllm serve ./Qwen3.5-9B-rk3588-w4a8-opt-1-hybrid-ratio-0.0.rkllm \
  --model-name Qwen/Qwen3.5-9B \
  --host 127.0.0.1 \
  --port 8080 \
  --max-context-len 16384 \
  --cpu-order 4,5,6,7 \
  --checkpoint \
  --perf
```

Verify locally:

```bash
curl http://127.0.0.1:8080/health
curl http://127.0.0.1:8080/v1/models
```

### 2. Expose with Tailscale Serve (HTTPS, recommended)

Enable HTTPS certificates for your tailnet in the Tailscale admin console if not already enabled, then run on the RK3588 host:

```bash
tailscale serve --bg 8080
tailscale serve status
```

`tailscale serve status` prints your tailnet HTTPS URL (for example `https://mind2.<your-tailnet>.ts.net`).

Verify from another machine on the same tailnet:

```bash
curl https://mind2.<your-tailnet>.ts.net/health
curl https://mind2.<your-tailnet>.ts.net/v1/models
```

To test a chat completion over the tailnet:

```bash
curl https://mind2.<your-tailnet>.ts.net/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{
    "model": "Qwen/Qwen3.5-9B",
    "messages": [{"role": "user", "content": "Hello from tailnet!"}]
  }'
```

To stop publishing via Tailscale Serve later:

```bash
tailscale serve --https=443 off
```

#### Plain HTTP alternative (without Tailscale Serve)

If you prefer binding directly to the Tailscale interface without HTTPS certificates:

```bash
rkllm serve ./Qwen3.5-9B-rk3588-w4a8-opt-1-hybrid-ratio-0.0.rkllm \
  --model-name Qwen/Qwen3.5-9B \
  --host "$(tailscale ip -4)" \
  --port 8080 \
  --max-context-len 16384 \
  --cpu-order 4,5,6,7 \
  --checkpoint
```

Clients then connect to `http://<MIND2_TAILSCALE_IP>:8080/v1` (note: browser PWA installation and service workers require HTTPS via Tailscale Serve).

### 3. Optional: Run as a systemd service

To keep `rkllm serve` running in the background across reboots (adjust paths and `User` as needed; the Nix-built `rkllm` binary already sets default `LIBRKLLMRT_PATH` and `RKLLM_WEBUI_DIR`):

```ini
# /etc/systemd/system/rkllm-serve.service
[Unit]
Description=RKLLM OpenAI-Compatible Server
After=network-online.target tailscaled.service
Wants=network-online.target

[Service]
Type=simple
User=defaultuser
WorkingDirectory=/home/defaultuser/models
Environment=RKLLM_LOG_LEVEL=1
# Optional: require Bearer authentication on /v1/*
# Environment=RKLLM_API_KEY=your-secret-token
# Optional (if not using the Nix-wrapped binary):
# Environment=RKLLM_WEBUI_DIR=/path/to/webui-dist
ExecStart=/usr/local/bin/rkllm serve /home/defaultuser/models/Qwen3.5-9B-rk3588-w4a8-opt-1-hybrid-ratio-0.0.rkllm \
  --model-name Qwen/Qwen3.5-9B \
  --host 127.0.0.1 \
  --port 8080 \
  --max-context-len 16384 \
  --cpu-order 4,5,6,7 \
  --checkpoint \
  --perf
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
```

Enable and start it:

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now rkllm-serve
sudo journalctl -u rkllm-serve -f
```

### 4. Connecting Clients over Tailscale

If you did not pass `--api-key` / `RKLLM_API_KEY`, use a placeholder API key such as `-` in clients that require a non-empty key field.

#### Built-in Elm PWA (Mobile & Desktop Browser)

1. Connect your phone or laptop to the same Tailscale tailnet.
2. Open `https://mind2.<your-tailnet>.ts.net/` in Safari, Chrome, or Firefox.
3. On mobile, tap **Share → Add to Home Screen** (iOS) or **Install app** (Android) to use it as a standalone PWA.
4. If you configured `--api-key` / `RKLLM_API_KEY`, enter it in **Settings** inside the web UI (stored only in your browser's `localStorage`).

#### Pi Coding Agent (`~/.pi/agent/models.json`)

Register your Mind2 / RK3588 server as a custom `openai-completions` provider in `~/.pi/agent/models.json`:

```json
{
  "$schema": "https://pi.dev/schemas/models.schema.json",
  "providers": {
    "mind2": {
      "baseUrl": "https://mind2.<your-tailnet>.ts.net/v1",
      "api": "openai-completions",
      "apiKey": "-",
      "compat": {
        "supportsStore": false,
        "supportsDeveloperRole": false,
        "supportsUsageInStreaming": true,
        "maxTokensField": "max_tokens",
        "thinkingFormat": "qwen-chat-template"
      },
      "models": [
        {
          "id": "Qwen/Qwen3.5-9B",
          "name": "Qwen3.5 9B (Mind2 NPU)",
          "reasoning": true,
          "input": ["text"],
          "contextWindow": 16384,
          "maxTokens": 4096
        }
      ]
    }
  }
}
```

Notes for Pi:
- **`apiKey`**: Use `"-"` when `rkllm serve` is running without `--api-key`, or `"$RKLLM_API_KEY"` (env var reference) if you enabled `--api-key` / `RKLLM_API_KEY`.
- **`thinkingFormat: "qwen-chat-template"`**: Lets Pi's thinking-level toggle (`Shift+Tab` / `--thinking`) dynamically switch `chat_template_kwargs.enable_thinking` per request without restarting `rkllm serve`. (If you omit `thinkingFormat`, `rkllm serve` also maps OpenAI `reasoning_effort`.)
- **`contextWindow`**: Match `--max-context-len` passed to `rkllm serve` so Pi triggers auto-compaction before hitting the NPU runtime context limit.
- Add each model you want to use to the provider's `models` array, using its Server model ID from the table above as `id`. The example's `thinkingFormat` is for Qwen; omit it or use a separate provider configuration for Gemma 4.

Select any registered model by its Server model ID:

```bash
pi --provider mind2 --model Qwen/Qwen3.5-9B
pi --provider mind2 --model Qwen/Qwen3.5-4B
pi --provider mind2 --model google/gemma-4-12B-it
pi --provider mind2 --model google/gemma-4-E4B-it
```

Or switch interactively inside a running Pi session with `/model`, or set it as your default in `~/.pi/agent/settings.json`:

```json
{
  "$schema": "https://pi.dev/schemas/settings.schema.json",
  "defaultProvider": "mind2",
  "defaultModel": "Qwen/Qwen3.5-9B",
  "defaultThinkingLevel": "off"
}
```

#### OpenCode (`~/.config/opencode/opencode.json`)

Add your Mind2 / RK3588 server as a custom OpenAI-compatible provider in `~/.config/opencode/opencode.json` (or `opencode.json` in a project root):

```json
{
  "$schema": "https://opencode.ai/config.json",
  "model": "mind2/Qwen/Qwen3.5-9B",
  "small_model": "mind2/Qwen/Qwen3.5-9B",
  "providers": {
    "mind2": {
      "name": "Jolla Mind2 (RKLLM)",
      "package": "@ai-sdk/openai-compatible",
      "settings": {
        "baseURL": "https://mind2.<your-tailnet>.ts.net/v1",
        "apiKey": "-",
        "timeout": 600000,
        "headerTimeout": 300000,
        "chunkTimeout": 300000
      },
      "compatibility": {
        "reasoningField": "reasoning_content",
        "maxTokensField": "max_tokens",
        "streamUsage": true
      },
      "models": {
        "Qwen/Qwen3.5-9B": {
          "name": "Qwen3.5 9B (RK3588 NPU)",
          "capabilities": {
            "tools": true,
            "temperature": true
          },
          "limit": {
            "context": 16384,
            "output": 4096
          }
        }
      }
    }
  }
}
```

Notes for OpenCode:
- **`apiKey`**: Use `"-"` when `rkllm serve` is running without `--api-key`, or `"{env:RKLLM_API_KEY}"` if you enabled `--api-key` / `RKLLM_API_KEY`.
- **Timeouts & `--checkpoint`**: OpenCode sends a large system prompt + tool definitions on every turn. Run `rkllm serve` with `--checkpoint` (for Qwen3.5 prefix reuse) and keep generous `timeout` / `headerTimeout` / `chunkTimeout` values (or `false`) so long RK3588 prefills and FIFO-queued background requests don't time out.
- **`limit.context`**: Match `--max-context-len` passed to `rkllm serve` (e.g. `16384`) so OpenCode compacts context before hitting the NPU limit.
- **`small_model`**: Pointing `small_model` at the same local model keeps title/summary generation on your Mind2; `rkllm serve` serializes any concurrent requests cleanly in FIFO order.
- Add the selected Server model ID from the table above as a key under the provider's `models` object. The OpenCode model name is `mind2/<Server model ID>`.
- **Older OpenCode versions**: If your OpenCode release uses the older deprecated `provider` key instead of `providers`, rename `providers` → `provider`, `package` → `npm`, and `settings` → `options`.

Launch OpenCode with any registered model (or switch inside OpenCode with `/models`):

```bash
opencode -m mind2/Qwen/Qwen3.5-9B
opencode -m mind2/Qwen/Qwen3.5-4B
opencode -m mind2/google/gemma-4-12B-it
opencode -m mind2/google/gemma-4-E4B-it
```

#### Other Mobile & Web Clients (Maid, ChatterUI, Chatbox, Hollama, Open WebUI)

1. Connect your phone/device to the same Tailscale tailnet.
2. Add a custom **OpenAI-Compatible** provider:
   - **Base URL:** `https://mind2.<your-tailnet>.ts.net/v1` (omit `/v1` if the client appends it automatically)
   - **API Key:** `-` (or your `RKLLM_API_KEY`)
   - **Model ID:** `Qwen/Qwen3.5-9B` (must match `/v1/models`)
3. Because RK3588 prompt prefill on long contexts can take several seconds and concurrent requests are queued FIFO on the NPU, configure a generous HTTP timeout (180–300s) if your client exposes one.

---

## Development & Testing

Run the Python unit/integration test suite (uses an in-memory mock `librkllmrt.so`, so it runs on `x86_64-linux` without RK3588 hardware):

```bash
pytest -v
```

Build the Elm PWA with Nix:

```bash
nix build .#webui -L
```
