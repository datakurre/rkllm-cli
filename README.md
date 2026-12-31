# rkllm-cli

CLI, OpenAI-compatible HTTP server, live NPU monitor, and local-first web UI for Rockchip RKLLM Runtime v2.0.0 on `aarch64-linux` devices (such as RK3588 / Jolla Mind2).

## Commands

Both `rkllm repl` and `rkllm serve` accept either a local `.rkllm` file path or a Hugging Face repository ID (optionally narrowed with `--model-file`).

### RK3588 model files

The following RK3588 LLM (`.rkllm`) and matching vision encoder (`.rknn`) files are covered for `rkllm repl` and `rkllm serve`. For `serve`, pass the corresponding `--model-name` and `--vision-model`:

| Server model ID | LLM model file (`.rkllm`) | Vision encoder file (`.rknn`) |
| --- | --- | --- |
| `ornith-ai/Ornith-1.5-9B` *(default)* | `Ornith-1.5-9B-rk3588-w4a8-opt-1-hybrid-ratio-0.0.rkllm` | `Ornith-1.5-9B-vision-rk3588.rknn` |
| `Qwen/Qwen3.5-9B` | `Qwen3.5-9B-rk3588-w4a8-opt-1-hybrid-ratio-0.0.rkllm` | `Qwen3.5-9B-vision-rk3588.rknn` |
| `Qwen/Qwen3.5-4B` | `Qwen3.5-4B-rk3588-w8a8-opt-1-hybrid-ratio-0.0.rkllm` | `Qwen3.5-4B-vision-rk3588.rknn` |

Start the OpenAI-compatible server with a single model (LLM + vision). All three models use the ChatML template, Qwen3.5 XML tool calling, and hybrid linear attention, so `--chat-template chatml` and `--checkpoint` prefix reuse are auto-detected (omit `--vision-model` for text-only serving, or pass `--no-vision-keep-loaded` to load the `.rknn` encoder on demand and save RAM). For `Qwen/Qwen3.5-4B`, a `w4a8` (`opt-1`, keeping `lm_head` at W8A8) build trades minimal precision for ~58% faster decode (~10.2 vs ~6.4 tok/s on RK3588) and ~1.7 GiB lower RAM compared to `w8a8`:

```bash
# Ornith-1.5-9B (default)
rkllm serve ./Ornith-1.5-9B-rk3588-w4a8-opt-1-hybrid-ratio-0.0.rkllm \
  --model-name ornith-ai/Ornith-1.5-9B \
  --vision-model ./Ornith-1.5-9B-vision-rk3588.rknn \
  --host 0.0.0.0 \
  --port 8080 \
  --max-context-len 16384 \
  --cpu-order 4,5,6,7 \
  --chat-template chatml \
  --checkpoint \
  --perf

# Qwen3.5-9B
rkllm serve ./Qwen3.5-9B-rk3588-w4a8-opt-1-hybrid-ratio-0.0.rkllm \
  --model-name Qwen/Qwen3.5-9B \
  --vision-model ./Qwen3.5-9B-vision-rk3588.rknn \
  --host 0.0.0.0 \
  --port 8080 \
  --max-context-len 16384 \
  --cpu-order 4,5,6,7 \
  --chat-template chatml \
  --checkpoint \
  --perf

# Qwen3.5-4B
rkllm serve ./Qwen3.5-4B-rk3588-w8a8-opt-1-hybrid-ratio-0.0.rkllm \
  --model-name Qwen/Qwen3.5-4B \
  --vision-model ./Qwen3.5-4B-vision-rk3588.rknn \
  --host 0.0.0.0 \
  --port 8080 \
  --max-context-len 16384 \
  --cpu-order 4,5,6,7 \
  --chat-template chatml \
  --checkpoint \
  --perf
```

For Nix, replace `rkllm serve` with `nix run github:datakurre/rkllm-cli -- serve` in each command. All three models support up to `262144` native tokens, while RKLLM v2.0.0 allocates KV cache dynamically from `--max-context-len`; `16384` (a multiple of `128` for `--checkpoint` alignment) is a safe limit for 16 GB RK3588 devices with vision enabled—configure clients with the same context limit and an output limit `<= max_context_len`. Binding to `0.0.0.0` makes the server reachable on network interfaces, so restrict access with a firewall or configure `--api-key` on untrusted networks.

### Interactive REPL (`rkllm repl`)

```bash
rkllm repl ./Ornith-1.5-9B-rk3588-w4a8-opt-1-hybrid-ratio-0.0.rkllm \
  --max-context-len 8192 \
  --cpu-order 4,5,6,7 \
  --perf
```

Or run directly via Nix on `aarch64-linux` (bundles the RKLLM/RKNN runtimes and built-in web UI automatically):

```bash
nix run github:datakurre/rkllm-cli -- repl ./Ornith-1.5-9B-rk3588-w4a8-opt-1-hybrid-ratio-0.0.rkllm --max-context-len 8192
```

Useful REPL options and commands:
- `--max-context-len` (default `4096`) and `--max-new-tokens` (default `-1`, resolved to `max_context_len`).
- `--cpu-order 4,5,6,7` — pin worker threads to RK3588 big cores.
- `--thinking / --no-thinking` — toggle thinking mode on models such as Ornith-1.5 / Qwen3.5.
- `--keep-history / --no-keep-history` and `--checkpoint / --no-checkpoint` — control KV-cache history vs v2.0.0 prefix checkpointing.
- `--use-hf-tokenizer` — tokenize with Hugging Face `AutoTokenizer` (when passing a Hugging Face repo ID).
- Interactive commands: `clear` / `/clear` (reset KV cache), `exit` / `quit`.

### OpenAI-Compatible Server (`rkllm serve`)

Serves `/v1/models`, `/v1/chat/completions` (streaming SSE, reasoning, tool calling, multimodal vision, prompt caching), `/v1/chat/jobs/*` (offline-resilient async chat jobs with host failover for Pyodide & document tools), `/v1/completions`, `/v1/audio/transcriptions`, `WS /v1/audio/stream`, `/v1/audio/speech` (Gradium Phonon CPU TTS), `/v1/audio/radio*` (1950s–60s AM retro radio broadcasts), `/v1/batches/*` (offline-resilient NVMe batch queue), `/v1/kv_cache/clear`, `/v1/prompt_cache` (`GET`, `/save`, `/clear`, `DELETE /{id}`), `/v1/tools/fetch`, `/v1/tools/pdf`, `/v1/tools/render-pdf`, `/health`, and the built-in web UI at `/` behind a strict single-worker FIFO NPU queue (while CPU Parakeet ASR and Gradium Phonon TTS run on Cortex-A76 cores without blocking the NPU). The Nix `rkllm-cli` package automatically bundles `librkllmrt.so`, `librknnrt.so`, the Elm web UI, `sherpa-onnx`, `ptts`, warm two-role Chromium helpers (`rkllm-playwright-fetch` and `rkllm-playwright-sandbox`), and runtime CLI tools (`ffmpeg`, `pdftotext`, `exiftool`) on `PATH`.

```bash
rkllm serve ./Ornith-1.5-9B-rk3588-w4a8-opt-1-hybrid-ratio-0.0.rkllm \
  --model-name ornith-ai/Ornith-1.5-9B \
  --vision-model ./Ornith-1.5-9B-vision-rk3588.rknn \
  --host 127.0.0.1 \
  --port 8080 \
  --max-context-len 16384 \
  --cpu-order 4,5,6,7 \
  --chat-template chatml \
  --checkpoint \
  --perf
```

Or via Nix on `aarch64-linux`:

```bash
nix run github:datakurre/rkllm-cli -- serve ./Ornith-1.5-9B-rk3588-w4a8-opt-1-hybrid-ratio-0.0.rkllm \
  --model-name ornith-ai/Ornith-1.5-9B \
  --vision-model ./Ornith-1.5-9B-vision-rk3588.rknn \
  --max-context-len 16384 \
  --cpu-order 4,5,6,7 \
  --chat-template chatml \
  --checkpoint \
  --perf
```

Key options:
- `-c, --config` (`RKLLM_CONFIG`) — TOML or JSON configuration file defining server defaults and multiple switchable models (omit the positional `MODEL` argument when using `--config`).
- `--max-context-len` (default `8192`) and `--max-new-tokens` (default `-1`, resolved to `max_context_len`).
- `--chat-template auto|chatml|hf|runtime` — prompt template (`auto` selects `chatml` for `Qwen*` names or `hf` when `--tokenizer` is set; pass `chatml` explicitly for `ornith-ai/Ornith-1.5-9B`).
- `--prefix-cache / --no-prefix-cache` — keeps the in-memory KV cache across text turns for automatic prefix reuse (enabled by default; multimodal turns still clear KV cache for safety).
- `--checkpoint / --no-checkpoint`, `--checkpoint-start-pos`, `--checkpoint-interval`, `--checkpoint-max-count` (default `4`), `--checkpoint-tail-overwrite / --no-checkpoint-tail-overwrite` — controls RKLLM v2.0.0 in-memory prefix checkpointing (enabled automatically for Ornith-1.5 and Qwen3.5 linear-attention models unless `--no-checkpoint` / `checkpoint = false` is set).
- `--thinking-presence-penalty`, `--thinking-temperature`, `--thinking-top-p`, `--thinking-top-k` — optional sampling overrides applied only when thinking mode is active, so non-thinking coding requests can keep `presence_penalty = 0.0` (avoiding repeated-token corruption in filenames and indentation on smaller models like 4B) while thinking requests still use a higher penalty (e.g. `1.5`) to prevent reasoning loops.
- `--auto-prompt-cache / --no-auto-prompt-cache` (`RKLLM_AUTO_PROMPT_CACHE`), `--prompt-cache-dir` (`RKLLM_PROMPT_CACHE_DIR`), `--prompt-cache-max-mb` (default `1024`), `--prompt-cache-min-chars` (default `1024`) — bounded LRU disk prompt cache that saves qualifying prefixes inline on full-attention models and restores matching disk entries automatically after interleaved requests, images, model switches, or restarts. Checkpointed linear-attention models (Qwen3.5 / Ornith-1.5) skip inline disk saves so in-memory checkpoints stay intact across consecutive turns, while still loading explicit/pinned caches created via `rkllm cache save` or `POST /v1/prompt_cache/save`. OpenAI `prompt_cache_key` hints are supported, and cache hits are reported in `usage.prompt_tokens_details.cached_tokens`, `/health`, `--perf`, WebUI stats, and `rkllm top`.
- `--prompt-cache-path` — optional static `.bin` prompt cache file to reuse on every text request.
- `--thinking / --no-thinking` — default thinking mode (can be overridden per request via `enable_thinking`, `chat_template_kwargs.enable_thinking`, or `reasoning_effort`).
- `--api-key` (or `RKLLM_API_KEY`) — optional Bearer token required on `/v1/*`.
- `--cors-origin` (`RKLLM_CORS_ORIGINS`), `--cors-allow-credentials`, `--cors-allow-method`, `--cors-allow-header`, `--cors-max-age` — configurable CORS policy (defaults to wildcard `*` on OpenAI endpoints + `/health`; pass `"none"` or `cors_origins = []` in `rkllm.toml` to disable CORS completely, or specify explicit `https://...` origin URLs to enable CORS and cross-origin API access for trusted frontends while keeping WebUI `/` CORS-free).
- `--webui / --no-webui`, `--webui-dir` (`RKLLM_WEBUI_DIR`), and `--webui-title` (`RKLLM_WEBUI_TITLE`) — serves the built-in web UI at `/` with an optional custom brand title (pre-wired automatically in the Nix `rkllm-cli` package).
- `--web-fetch / --no-web-fetch`, `--web-fetch-backend auto|http|browser` (`RKLLM_WEB_FETCH_BACKEND`) — enables the SSRF-hardened `POST /v1/tools/fetch` endpoint for the web UI's `web_fetch` tool. In `auto` mode (default), fetches run over the fast DNS-pinned HTTP(S) client first and escalate to a warm headless Chromium daemon (`rkllm-playwright-fetch`, routed through a local DNS-pinned SSRF guard proxy) when an HTML page looks like an unrendered JS/SPA shell or when declarative browser `actions` (`fill`, `click`, `press`, `select`, `wait`) are requested. Browser fetches also return a compact `[Interactive elements]` list for multi-step lookups (such as station/timetable forms). Setting `--web-fetch-backend http` acts as a hard ceiling disabling headless browser execution (`rkllm-cli-offline` omits the browser derivation).
- `--server-pyodide / --no-server-pyodide` (`RKLLM_SERVER_PYODIDE`, default enabled), `--chromium-idle-timeout` (`RKLLM_CHROMIUM_IDLE_TIMEOUT`, default `300` s) — enables the isolated host Chromium WASM sandbox (`rkllm-playwright-sandbox`, `chromium-sandbox` role) for `POST /v1/tools/render-pdf` (also exposed as the `render_pdf` LLM tool in chat), `unpdf` PDF fallback when `pdftotext` is absent, and automatic server-side failover for `run_python` (Pyodide) + `read_document` / `search_document` when async `/v1/chat/jobs` clients disconnect or call headlessly without an active SSE subscriber. Strictly fail-closed inside `bwrap --unshare-all` / `firejail --net=none`, coordinated with `chromium-web` so at most one Chromium process is resident and auto-shut down after idle timeout.
- `--web-search / --no-web-search`, `--web-search-backend auto|ddg|searxng|brave` (`RKLLM_WEB_SEARCH_BACKEND`), `--web-search-searxng-url` (`RKLLM_WEB_SEARCH_SEARXNG_URL`), `--web-search-brave-api-key` (`RKLLM_BRAVE_API_KEY`) — enables `POST /v1/tools/search` for the web UI's `web_search` tool (defaults to zero-config DuckDuckGo HTML/Lite, or uses operator-configured SearXNG / Brave Search API when provided; automatically disabled in `--offline` mode).
- `--pdf-extract / --no-pdf-extract` — enables `POST /v1/tools/pdf` for server-side PDF text extraction (using `pdftotext` when on `PATH`, `unpdf` via `chromium-sandbox` when available, or a pure-Python fallback, with SSRF-checked URL fetching disabled in `--offline` mode).
- `--tts-backend auto|phonon|none` (`RKLLM_TTS_BACKEND`), `--tts-model` (`lang=dir` repeatable), `--tts-default-lang` (`RKLLM_TTS_DEFAULT_LANG`, default `auto`), `--tts-quant` (`f32`/`q8`/`q4`), `--tts-default-voice` (`RKLLM_TTS_DEFAULT_VOICE`) — built-in **Gradium Phonon (`ptts`)** CPU Text-to-Speech backend power-matched to Cortex-A76 cores (`POST /v1/audio/speech` plus `/v1/audio/radio*` procedural 1950s–60s AM retro radio mastering via `ffmpeg`, keeping the NPU free for RKLLM).
- `--pyodide-cache / --no-pyodide-cache`, `--pyodide-cache-dir` (`RKLLM_PYODIDE_CACHE_DIR`), `--pyodide-max-cache-mb` — SHA-256 verified pull-through cache at `/vendor/pyodide/*` for in-browser Python analysis.
- `--vision-model` (`RKLLM_VISION_MODEL`), `--vision-core-num`, `--vision-keep-loaded / --no-vision-keep-loaded`, `--image-start`, `--image-end`, `--image-content` — matching `.rknn` vision encoder for multimodal photo/image input (defaults to `<|vision_start|>`, `<|vision_end|>`, `<|image_pad|>` for Ornith-1.5 and Qwen3.5, enables OpenAI `image_url` base64 data URIs and the web UI **+ Photo** camera button).
- `--audio-model` (`RKLLM_AUDIO_MODEL`), `--audio-core-num`, `--audio-keep-loaded / --no-audio-keep-loaded` — matching `.rknn` audio encoder for native RKLLM v2.0.0 multimodal audio models (e.g. Gemma 4 audio / Qwen3-ASR) via `POST /v1/audio/transcriptions`.
- `--asr-backend auto|parakeet|rkllm|command|none` (`RKLLM_ASR_BACKEND`), `--asr-model-dir` (`RKLLM_ASR_MODEL_DIR`), `--asr-vad-model` (`RKLLM_ASR_VAD_MODEL`), `--asr-num-threads` (default `4`), `--asr-max-concurrent` (default `1`), `--asr-max-upload-mb` (default `50`), `--asr-max-duration-sec` (default `1800`) — built-in **NVIDIA Parakeet TDT 0.6B v3 (`sherpa-onnx`)** CPU ASR backend with per-request **Silero VAD** segmentation and word-level timestamps (25 European languages including Finnish and English with automatic language detection; runs on RK3588 Cortex-A76 CPU cores so the NPU stays 100% free for RKLLM models). Also supports `--asr-command` (`RKLLM_ASR_COMMAND`) for external local CLI runners and `--audio-model` (`.rknn`) for native RKLLM audio models.
- `--batches-dir` (`RKLLM_BATCHES_DIR`, default `~/.cache/rkllm/batches`), `--batches-max-gb` (`RKLLM_BATCHES_MAX_GB`, default `64`, configurable up to e.g. `512` on NVMe), `--batches-ttl-hours` (default `72`), `--batches-upload-ttl-hours` (default `6`) — file-based offline-resilient batch queue with crash recovery, TTL reaping, and disk-quota auto-cleanup.

#### Configuration file & dynamic model switching (`--config`)

Write a TOML (or JSON) config file (e.g. `rkllm.toml`) in your models directory to register all three LLM + vision models once, default interactive Chat to `Qwen/Qwen3.5-4B` (marking the heavier 9B models `interactive = false` so they stay hidden from the Chat dropdown while remaining selectable in Batches and via the API), and enable the NVMe batch queue and Parakeet TDT ASR:

```bash
cat <<'EOF' > rkllm.toml
[server]
host = "127.0.0.1"
port = 8080
# trusted_proxies = ["127.0.0.1", "::1"]  # enable when exposing via Tailscale Serve or a local reverse proxy
# Optional CORS policy (default: wildcard "*" on OpenAI endpoints & /health; [] disables CORS):
# cors_origins = ["https://app.your-tailnet.ts.net", "http://localhost:3000"]
# cors_allow_credentials = false
# cors_max_age = 600
default_model = "Qwen/Qwen3.5-4B"
perf = true
auto_prompt_cache = true
prompt_cache_max_mb = 1024
batches_dir = "/var/cache/rkllm/batches"
batches_max_gb = 512
batches_ttl_hours = 72
batches_upload_ttl_hours = 6
# Built-in Parakeet TDT 0.6B v3 (sherpa-onnx CPU + Silero VAD; Finnish, English & 23 EU languages):
asr_backend = "parakeet"
asr_model_dir = "./parakeet-tdt-0.6b-v3-int8"
asr_vad_model = "./silero_vad.onnx"
asr_num_threads = 4
asr_max_concurrent = 1

[defaults]
max_context_len = 16384
cpu_order = "4,5,6,7"
chat_template = "chatml"
prefix_cache = true
checkpoint = true
checkpoint_max_count = 4
presence_penalty = 0.0            # keep 0.0 for non-thinking coding (avoids corrupted filenames/indentation on 4B)
thinking_presence_penalty = 1.5   # applied automatically only when thinking mode is enabled
vision_core_num = 3
vision_keep_loaded = true         # set to false to load .rknn on demand and save RAM

[models."Qwen/Qwen3.5-4B"]
model = "./Qwen3.5-4B-rk3588-w8a8-opt-1-hybrid-ratio-0.0.rkllm"
vision_model = "./Qwen3.5-4B-vision-rk3588.rknn"
interactive = true                # shown in WebUI interactive Chat model picker
max_new_tokens = 4096             # keeps single-turn replies bounded when clients leave max_tokens=Auto

[models."ornith-ai/Ornith-1.5-9B"]
model = "./Ornith-1.5-9B-rk3588-w4a8-opt-1-hybrid-ratio-0.0.rkllm"
vision_model = "./Ornith-1.5-9B-vision-rk3588.rknn"
interactive = false               # hidden from interactive Chat picker; selectable in Batches / API

[models."Qwen/Qwen3.5-9B"]
model = "./Qwen3.5-9B-rk3588-w4a8-opt-1-hybrid-ratio-0.0.rkllm"
vision_model = "./Qwen3.5-9B-vision-rk3588.rknn"
interactive = false               # hidden from interactive Chat picker; selectable in Batches / API
EOF
```

Start the server with the config file (relative paths are resolved relative to the config file's directory; explicit CLI flags override `[server]` values):

```bash
rkllm serve --config ./rkllm.toml
# Or via Nix on aarch64-linux:
nix run github:datakurre/rkllm-cli -- serve --config ./rkllm.toml
# Or override the initially loaded model:
rkllm serve --config ./rkllm.toml --model-name Qwen/Qwen3.5-4B
```

Because RK3588 shares unified RAM with the NPU, only one model is resident at a time: switching unloads the current `.rkllm` (and `.rknn` vision encoder) under the FIFO NPU lock before loading the requested model.

### Built-in Web UI (PWA)

`rkllm serve` includes a local-first Progressive Web App served at `/` (pre-bundled in the Nix `rkllm-cli` package, or point `--webui-dir` at a built bundle):

| Home & Mutable Shortcuts | In-Browser Python WASM Charts |
| :---: | :---: |
| ![RKLLM WebUI home screen with model capabilities and attachment-gated shortcuts](docs/screenshots/webui-home.png) | ![RKLLM WebUI running Python WASM matplotlib chart inline](docs/screenshots/webui-python-chart.png) |

| Compress Completed Chat into a Shortcut | Drawer Tools, Batches & Settings | Mobile PWA View |
| :---: | :---: | :---: |
| ![RKLLM WebUI Save chat as shortcut LLM compression modal](docs/screenshots/webui-shortcut-compress.png) | ![RKLLM WebUI slide-over drawer with tool toggles and settings](docs/screenshots/webui-sidebar.png) | <img src="docs/screenshots/webui-mobile.png" alt="RKLLM WebUI responsive mobile PWA layout" width="220" /> |

- **Private & local-first:** conversations, system prompt, API key, custom shortcuts, and settings stay in your browser's `localStorage` and IndexedDB with zero backend state or telemetry.
- **Mutable shortcuts & chat compression:** customize per-browser empty-state shortcuts with optional `File` or `Image` attachment requirements (blocking accidental submission until a matching file/image is attached), or click **Save as shortcut** on any completed chat to compress the workflow into a reusable shortcut with the active model.
- **Streaming, reasoning & model switching:** streams responses in real time with pause-on-scroll-up auto-follow, renders collapsible thinking/reasoning blocks and fenced code blocks with copy/download buttons, implicitly merges multiple queued follow-up prompts for the same discussion, displays token/speed stats, and lets you switch configured models from the drawer.
- **Safe everyday tools (opt-in toggles in the composer):**
  - **Web Fetch:** fetches public HTTP/HTTPS pages via your server with strict SSRF protection (blocks loopback, LAN, and Tailscale addresses, enforces a 1.5 MB size limit, extracts readable Markdown) and asks for click-to-approve confirmation before fetching model-generated URLs.
  - **Python WASM:** runs Python (`numpy`, `pandas`, inline `matplotlib` charts) inside an isolated, network-free Pyodide WASM sandbox using packages cached and SHA-256 verified by your server (no direct third-party CDN requests from your browser). When your browser disconnects mid-task (mobile sleep/backgrounding) or for headless API callers, the server automatically fails over `run_python`, `read_document`, and `search_document` to its air-gapped `chromium-sandbox` (`bwrap`/`firejail`) so charts, files, and answers finish cleanly and replay via SSE on reconnect.
  - **Local document & file attachments (`+ File`):** attach **PDF** (`.pdf`), **Office** (`.docx`, `.pptx`, `.xlsx`, `.xls`, `.odt`, `.ods`, `.odp` up to 15 MB), and `.csv`/`.json`/`.txt`/log/code files (up to 2 MB) directly in browser memory so the model can search, read sections/sheets/slides/pages, or analyze them in Python.
  - **Multimodal camera & photo input (`+ Photo`):** automatically enabled when a matching `.rknn` vision encoder is configured—take a photo on mobile, pick images, or paste from the clipboard.
  - **Voice / audio input in Chat (microphone button):** automatically enabled when an ASR backend (`asr_model_dir` for Parakeet TDT 0.6B v3, `audio_model`, or `asr_command`) is configured—record voice directly in the browser (client-side 16 kHz PCM WAV encoding via Web Audio API, with automatic audio file picker fallback if microphone capture is unavailable) and transcribe into the message composer via `POST /v1/audio/transcriptions`.
- **Installable mobile PWA:** install to your phone or desktop home screen over Tailscale Serve HTTPS; offline shell caching never interferes with live streaming or authenticated API calls.
- **Offline-resilient server-side Batch Queue (`Batches` tab & `/v1/batches`):**
  - Upload photos, PDF/Office/text documents, audio files, or URLs once into a file-based NVMe queue (`batches_dir`, configurable up to e.g. `512 GB`), then close the browser or go offline while Mind2 processes the batch in the background.
  - Presets: **Describe Images** (vision → structured JSON/CSV/XMP sidecar ZIP), **Summarize Documents**, **Extract Structured Table** (receipts/forms → CSV/JSON), **URL Digest** (SSRF-safe `web_fetch` + summary), **Transcribe Audio (ASR)**, and **Custom Prompt**, with an optional **Final Reduce synthesis** pass across all completed items.
  - Yields to interactive chat requests between items, recovers cleanly after restarts/power loss, supports Pause / Resume / Cancel / Retry Failed / Delete, and automatically reaps abandoned uploads, expired terminal batches (`batches_ttl_hours`), orphan files, and oldest completed batches when approaching `batches_max_gb`.
  - Setting `interactive = false` on larger/slower models (such as 9B or ASR-only models) in `rkllm.toml` hides them from the interactive Chat model dropdown while keeping them selectable for background Batch jobs.
- **Speech-to-text ASR (`POST /v1/audio/transcriptions` & `WS /v1/audio/stream`):**
  - Built-in **NVIDIA Parakeet TDT 0.6B v3 (`sherpa-onnx`)** CPU backend with per-request **Silero VAD** chunking (`asr_model_dir` + `asr_vad_model`), automatic language detection across 25 European languages (including Finnish and English), SentencePiece word-level timestamps (`timestamp_granularities[]=segment` / `word`), and zero NPU contention with RKLLM.
  - OpenAI-compatible `POST /v1/audio/transcriptions` supporting multipart uploads, JSON `audio_base64`, or raw audio bodies (decoded via built-in WAV reader or `ffmpeg`, bundled on `PATH` by `flake.nix`), and output formats `json`, `verbose_json`, `text`, `srt`, and `vtt`, plus near-real-time VAD-gated streaming over `WS /v1/audio/stream` (16 kHz mono `pcm_s16le` frames).
  - Also supports native RKLLM v2.0.0 + `.rknn` audio encoders (`audio_model`) or an external CLI command (`asr_command`), and powers both the Chat microphone button and the **Transcribe Audio** batch preset.

### Prompt Cache CLI (`rkllm cache`)

Pre-warm, list, inspect, or clear `.bin` disk prompt caches (for example, to cache a heavy agent system prompt + tool definitions once so every new session starts warm):

```bash
# Pre-warm a pinned system+tools prefix into the managed cache directory (~/.cache/rkllm/prompt_cache)
rkllm cache save --config ./rkllm.toml \
  --system-file ./system.txt \
  --tools-file ./tools.json \
  --label coding-agent

# Or write a standalone cache file for --prompt-cache-path
rkllm cache save ./Ornith-1.5-9B-rk3588-w4a8-opt-1-hybrid-ratio-0.0.rkllm \
  --system-file ./system.txt \
  --output ./system_cache.bin

# Inspect, list, delete, or clear managed cache entries
rkllm cache list
rkllm cache inspect coding-agent
rkllm cache delete coding-agent
rkllm cache clear          # removes auto-saved entries, preserves pinned entries
rkllm cache clear --all    # removes all entries including pinned
```

You can also manage caches over HTTP on a running `rkllm serve` instance via `GET /v1/prompt_cache`, `POST /v1/prompt_cache/save`, `DELETE /v1/prompt_cache/{cache_id}`, and `POST /v1/prompt_cache/clear`.

### Image Description CLI (`rkllm describe`)

Calls a running `rkllm serve` vision-enabled API (`/v1/chat/completions`) to describe one or more local images, with script-friendly output formats (`text`, `json`, `jsonl`, `csv`, `tsv`, `markdown`, `xmp`), per-image sidecar files, and pixel-lossless EXIF writing:

```bash
# Plain text output (clean for command substitution in bash)
desc=$(rkllm describe photo.jpg)

# Target a remote Mind2 server over Tailscale
export RKLLM_URL="https://mind2.<your-tailnet>.ts.net"
export RKLLM_API_KEY="your-secret-token"  # if --api-key is enabled

# Batch describe photos and write results losslessly into EXIF (resumable)
rkllm describe photos/*.jpg --write-exif --skip-existing-exif --continue-on-error

# Request structured metadata (title, description, keywords), write EXIF + JSONL log
rkllm describe photos/*.jpg --structured --write-exif --format jsonl -o catalog.jsonl

# Write XMP sidecars (photo.jpg.xmp) without touching the original image files
rkllm describe photos/*.jpg --structured --format xmp --sidecar --quiet

# Pipe paths from find into stdin ('-') and extract fields with jq
find ~/Photos -name '*.jpg' | rkllm describe - --structured -f jsonl | jq -r '[.file, .title, .description] | @tsv'
```

Key options:
- `-u, --url` (`RKLLM_URL`, default `http://127.0.0.1:8080`), `--api-key` (`RKLLM_API_KEY`), `-m, --model` (`RKLLM_MODEL`), `--timeout` (default `300s`).
- `-p, --prompt`, `--prompt-file`, `--system`, `--structured` (requests JSON `title`, `description`, `keywords`).
- `-f, --format text|json|jsonl|csv|tsv|markdown|xmp`, `-o, --output <file>`, `--sidecar` (writes `<image>.<ext>` next to each file), `-q, --quiet`.
- `--write-exif`, `--exif-tag` (repeatable or comma-separated; defaults to `ImageDescription,UserComment` plus title/keywords when `--structured`), `--exif-backend auto|exiftool|builtin` (`auto` uses `exiftool` when installed and falls back to a pixel-lossless built-in writer for JPEG, PNG, and WebP), `--skip-existing-exif`, `--backup` (saves `<image>_original`).
- `--max-size` (default `896` px resize before upload; `0` sends original bytes when supported), `--jpeg-quality` (default `85`), `--max-tokens`, `--temperature`, `--top-p`, `--thinking / --no-thinking`, `--continue-on-error`.

### Speech-to-Text ASR (Parakeet TDT 0.6B v3)

`rkllm serve` includes built-in CPU ASR via **NVIDIA Parakeet TDT 0.6B v3 (`sherpa-onnx`)** + **Silero VAD** (25 European languages including Finnish and English with automatic language detection, running on RK3588 Cortex-A76 cores so the NPU stays free for RKLLM):

```bash
# Download Parakeet TDT 0.6B v3 (int8) and Silero VAD once:
hf download csukuangfj/sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8 \
  --local-dir ./parakeet-tdt-0.6b-v3-int8
curl -L -o ./silero_vad.onnx \
  https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/silero_vad.onnx

# Transcribe via OpenAI-compatible HTTP endpoint (json, verbose_json, text, srt, vtt):
curl -X POST http://127.0.0.1:8080/v1/audio/transcriptions \
  -F "file=@sample.wav" \
  -F "model=parakeet-tdt-0.6b-v3" \
  -F "response_format=verbose_json" \
  -F "timestamp_granularities[]=segment" \
  -F "timestamp_granularities[]=word"
```

Near-real-time VAD-gated streaming is also available over `WS /v1/audio/stream` (send binary 16 kHz mono `pcm_s16le` frames and `{"type": "eof"}` to flush).

### Lightweight Remote Client (`tonttu`)

For laptops/workstations talking to a remote `rkllm serve` instance without pulling in RKLLM/torch dependencies, the flake exposes a lightweight `tonttu` CLI (`x86_64-linux` and `aarch64-linux`) supporting `describe`, `ask`, `create`, `update`, `summarize`, `pdf`, `health`, and `config`:

```bash
nix run github:datakurre/rkllm-cli#tonttu -- health
nix run github:datakurre/rkllm-cli#tonttu -- describe photos/*.jpg --into exif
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

> **Important:** Because `rkllm serve` enforces loopback DNS rebinding protection, you must trust the local Tailscale Serve proxy (`trusted_proxies = ["127.0.0.1", "::1"]` in `rkllm.toml`, or `--trusted-proxy 127.0.0.1 --trusted-proxy ::1`) so it accepts your `*.ts.net` `Host` header.

### 1. Start `rkllm serve` on the RK3588 host

On your Mind2 / RK3588 device, start the server using the `rkllm.toml` configuration file from above (with `trusted_proxies = ["127.0.0.1", "::1"]` uncommented, or pass `--trusted-proxy 127.0.0.1 --trusted-proxy ::1` on the CLI):

```bash
rkllm serve --config ./rkllm.toml --trusted-proxy 127.0.0.1 --trusted-proxy ::1
```

Or run a single model directly without a config file:

```bash
rkllm serve ./Ornith-1.5-9B-rk3588-w4a8-opt-1-hybrid-ratio-0.0.rkllm \
  --model-name ornith-ai/Ornith-1.5-9B \
  --vision-model ./Ornith-1.5-9B-vision-rk3588.rknn \
  --host 127.0.0.1 \
  --port 8080 \
  --trusted-proxy 127.0.0.1 \
  --trusted-proxy ::1 \
  --max-context-len 16384 \
  --cpu-order 4,5,6,7 \
  --chat-template chatml \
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
    "model": "ornith-ai/Ornith-1.5-9B",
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
rkllm serve --config ./rkllm.toml \
  --host "$(tailscale ip -4)" \
  --port 8080
```

Clients then connect to `http://<MIND2_TAILSCALE_IP>:8080/v1` (note: browser PWA installation and service workers require HTTPS via Tailscale Serve).

### 3. Optional: Run as a systemd service

To keep `rkllm serve` running in the background across reboots (adjust paths and `User` as needed; the Nix-built `rkllm` binary already bundles the runtime libraries and built-in web UI):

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
# Pin to RK3588 Cortex-A76 big cores for optimal RKLLM + Parakeet CPU ASR latency
CPUAffinity=4 5 6 7
Environment=OMP_NUM_THREADS=4
Environment=OMP_WAIT_POLICY=PASSIVE
Environment=RKLLM_LOG_LEVEL=1
# Optional: require Bearer authentication on /v1/*
# Environment=RKLLM_API_KEY=your-secret-token
# Optional (if not using the Nix-wrapped binary):
# Environment=RKLLM_WEBUI_DIR=/path/to/webui-dist
ExecStart=/usr/local/bin/rkllm serve --config /home/defaultuser/models/rkllm.toml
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

#### Built-in Web UI (Mobile & Desktop Browser)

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
          "id": "ornith-ai/Ornith-1.5-9B",
          "name": "Ornith 1.5 9B (Mind2 NPU)",
          "reasoning": true,
          "input": ["text", "image"],
          "contextWindow": 16384,
          "maxTokens": 4096
        },
        {
          "id": "Qwen/Qwen3.5-9B",
          "name": "Qwen3.5 9B (Mind2 NPU)",
          "reasoning": true,
          "input": ["text", "image"],
          "contextWindow": 16384,
          "maxTokens": 4096
        },
        {
          "id": "Qwen/Qwen3.5-4B",
          "name": "Qwen3.5 4B (Mind2 NPU)",
          "reasoning": true,
          "input": ["text", "image"],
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
- **`contextWindow` & `maxTokens`**: Match `contextWindow` to `max_context_len` (`16384`, with `maxTokens: 2048` or `4096`, `<= contextWindow`) configured in `rkllm.toml` / `rkllm serve`. Also configure `compaction.reserveTokens` / `keepRecentTokens` below `contextWindow` (see `settings.json` below)—Pi's defaults (`16384` / `20000`) are tuned for 100K+ cloud models and can let a 16K session hit Pi's `max_tokens: 1` clamp cliff without compacting.
- **`input: ["text", "image"]`**: Enables sending images when the matching `.rknn` vision encoder is configured (change to `["text"]` if running text-only).

Select `Qwen/Qwen3.5-4B` (recommended for Pi on Mind2 — W8A8 is significantly more reliable for tool calling than the W4A8 9B models with `--thinking off`), or any other registered model ID:

```bash
pi --provider mind2 --model Qwen/Qwen3.5-4B
```

Or switch interactively inside a running Pi session with `/model`, or set it as your default in `~/.pi/agent/settings.json` (with 16K-safe compaction thresholds and generous timeouts for long RK3588 prefills and multi-minute generations):

```json
{
  "$schema": "https://pi.dev/schemas/settings.schema.json",
  "defaultProvider": "mind2",
  "defaultModel": "Qwen/Qwen3.5-4B",
  "defaultThinkingLevel": "off",
  "httpIdleTimeoutMs": 0,
  "compaction": {
    "enabled": true,
    "reserveTokens": 6144,
    "keepRecentTokens": 4096
  },
  "retry": {
    "enabled": true,
    "maxRetries": 3,
    "baseDelayMs": 2000,
    "provider": {
      "timeoutMs": 1800000,
      "maxRetries": 0,
      "maxRetryDelayMs": 60000
    }
  }
}
```

##### Recommended Pi Extension (`extensions/rkllm-local.ts`)

This repository includes a Pi extension at [`extensions/rkllm-local.ts`](extensions/rkllm-local.ts) tuned for `Qwen/Qwen3.5-4B` on Mind2 / RKLLM:

- Strips Pi's ~250-token `<docs>` harness reference from the system prompt and appends concise 4B coding rules (small modular `write` calls under ~120 lines, relative paths, prefer `write` over brittle `edit` on short files, no `<script>` tags in `.js` files, built-in `assert` over Mocha/Jest, no redundant `mkdir -p`/`ls`/`find`, `node --check` verification) while keeping the prompt deterministic for prefix checkpoint reuse.
- Forces clean non-thinking coding sampling (`repeat_penalty: 1.0`, `presence_penalty: 0.0`, `frequency_penalty: 0.0`, `temperature: 0.6`), preventing repetition penalties from causing double-space/identifier drift (`CANVAS_ WIDTH`, `ball. x`), failed `edit` whitespace matches, or dropped filename extensions.
- Rescues 16K–32K sessions from Pi's `max_tokens: 1` clamping deadlock when real context headroom remains and triggers compaction proactively before hitting the safety-buffer cliff.
- Sends a stable per-session `prompt_cache_key` (used by full-attention models with inline disk prompt caching; harmless on checkpointed models).
- Blocks malformed trailing-dot paths on `write`/`edit`/`read` (such as `game.` or `css/style.`), `<script>`-wrapped `.js`/`.ts` writes, spacing-corrupted code writes, and stuck identical repeated tool calls after 2 retries.

Install it using any of Pi's standard methods:

```bash
# Option 1: Install directly from GitHub as a Pi package
pi install git:github.com/datakurre/rkllm-cli

# Option 2: Install from a local clone of this repository
pi install ./extensions/rkllm-local.ts

# Option 3: Copy into your global Pi extensions directory (hot-reloads with /reload)
mkdir -p ~/.pi/agent/extensions
cp ./extensions/rkllm-local.ts ~/.pi/agent/extensions/rkllm-local.ts

# Or try it for a single session without installing:
pi -e ./extensions/rkllm-local.ts
```

The extension activates only when the active model's provider is `mind2` or `rkllm` (case-insensitive). If you registered your server under a different provider name in `~/.pi/agent/models.json`, set `RKLLM_PI_PROVIDERS` (comma-separated), for example `export RKLLM_PI_PROVIDERS=mind2,rkllm,my-rk3588`.

#### OpenCode (`~/.config/opencode/opencode.json`)

Add your Mind2 / RK3588 server as a custom OpenAI-compatible provider in `~/.config/opencode/opencode.json` (or `opencode.json` in a project root):

```json
{
  "$schema": "https://opencode.ai/config.json",
  "model": "mind2/ornith-ai/Ornith-1.5-9B",
  "small_model": "mind2/ornith-ai/Ornith-1.5-9B",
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
        "ornith-ai/Ornith-1.5-9B": {
          "name": "Ornith 1.5 9B (RK3588 NPU)",
          "capabilities": {
            "tools": true,
            "temperature": true,
            "reasoning": true,
            "input": ["text", "image"],
            "output": ["text"]
          },
          "limit": {
            "context": 16384,
            "output": 4096
          }
        },
        "Qwen/Qwen3.5-9B": {
          "name": "Qwen3.5 9B (RK3588 NPU)",
          "capabilities": {
            "tools": true,
            "temperature": true,
            "reasoning": true,
            "input": ["text", "image"],
            "output": ["text"]
          },
          "limit": {
            "context": 16384,
            "output": 4096
          }
        },
        "Qwen/Qwen3.5-4B": {
          "name": "Qwen3.5 4B (RK3588 NPU)",
          "capabilities": {
            "tools": true,
            "temperature": true,
            "reasoning": true,
            "input": ["text", "image"],
            "output": ["text"]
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
- **Timeouts & `--checkpoint`**: OpenCode sends a large system prompt + tool definitions on every turn. Run `rkllm serve` with `--checkpoint` (enabled automatically for Ornith-1.5 and Qwen3.5) and keep generous `timeout` / `headerTimeout` / `chunkTimeout` values (or `false`) so long RK3588 prefills and FIFO-queued background requests don't time out.
- **`limit.context` & `limit.output`**: Match `limit.context` to `max_context_len` (`16384`, with `output: 4096`, `<= limit.context`) configured in `rkllm.toml` / `rkllm serve` so OpenCode compacts context before hitting the NPU limit.
- **`small_model`**: Pointing `small_model` at the same local model avoids unloading/reloading models on the RK3588 NPU for background title/summary requests; `rkllm serve` serializes concurrent requests cleanly in FIFO order.
- **Older OpenCode versions**: If your OpenCode release uses the older deprecated `provider` key instead of `providers`, rename `providers` → `provider`, `package` → `npm`, and `settings` → `options`.

Launch OpenCode with any registered model (or switch inside OpenCode with `/models`):

```bash
opencode -m mind2/ornith-ai/Ornith-1.5-9B
opencode -m mind2/Qwen/Qwen3.5-9B
opencode -m mind2/Qwen/Qwen3.5-4B
```

#### Other Mobile & Web Clients (Maid, ChatterUI, Chatbox, Hollama, Open WebUI)

1. Connect your phone/device to the same Tailscale tailnet.
2. Add a custom **OpenAI-Compatible** provider:
   - **Base URL:** `https://mind2.<your-tailnet>.ts.net/v1` (omit `/v1` if the client appends it automatically)
   - **API Key:** `-` (or your `RKLLM_API_KEY`)
   - **Model ID:** `ornith-ai/Ornith-1.5-9B` (or `Qwen/Qwen3.5-9B` / `Qwen/Qwen3.5-4B`, matching `/v1/models`)
3. Because RK3588 prompt prefill on long contexts can take several seconds and concurrent requests are queued FIFO on the NPU, configure a generous HTTP timeout (180–300s) if your client exposes one.

### Offline Mode, Prefetch & Local Hotspot HTTPS

For air-gapped travel or local Wi-Fi hotspots without internet access:

1. **Prefetch models, tokenizers, and Pyodide wheels while online:**
   ```bash
   rkllm prefetch --config rkllm.toml --pyodide-wheels basic
   ```
2. **Start in strict `--offline` mode** (`HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1`, `local_files_only=True`, `--no-web-fetch`, and cache-only `/vendor/pyodide/*`):
   ```bash
   rkllm serve --config rkllm.toml --offline
   # or auto-discover *.rkllm + *-vision*.rknn in a directory:
   rkllm serve --models-dir /models --offline
   ```
3. **Local LAN/Hotspot HTTPS + mDNS (`rkllm.local`)** so mobile browsers get a Secure Context (`https://`) for `+ Photo` camera access (`getUserMedia`) and Service Workers offline:
   ```bash
   # Generate a local CA & cert (e.g. with mkcert) and advertise via Avahi/mDNS:
   mkcert -install
   mkcert rkllm.local 192.168.4.1
   rkllm serve --config rkllm.toml --offline --port 8443 \
     --tls-cert ./rkllm.local+1.pem --tls-key ./rkllm.local+1-key.pem
   ```

