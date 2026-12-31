# AGENTS.md

Agent-driven development guide, architecture reference, verification rules, and `agent-sandbox` configuration for `rkllm-cli`.

> Human usage, deployment, and client setup live in `README.md`. This file is strictly for agents developing, testing, building, and verifying the codebase.

## Project Overview

`rkllm-cli` is a Python 3.12 CLI, OpenAI-compatible HTTP server, live NPU monitor, and local-first Elm PWA for **Rockchip RKLLM Runtime v2.0.0** targeting `aarch64-linux` RK3588 devices (such as Jolla Mind2).

- **CLI entry point (`rkllm` → `rkllm.cli:main`)** provides six subcommands:
  - `rkllm repl`: interactive terminal chat over `.rkllm` models (local file or Hugging Face repo).
  - `rkllm serve`: OpenAI-compatible FastAPI/Uvicorn server (`/v1/chat/completions`, `/v1/chat/jobs/*`, `/v1/completions`, `/v1/models`, `/v1/models/select`, `/v1/audio/transcriptions`, `WS /v1/audio/stream`, `/v1/audio/speech`, `/v1/audio/radio*`, `/v1/batches/*`, `/v1/bookmarks/*`, `/v1/shortcuts/*`, `/v1/kv_cache/clear`, `/v1/prompt_cache/*`, `/v1/tools/search`, `/v1/tools/fetch`, `/v1/tools/pdf`, `/v1/tools/render-pdf`, `/health`) plus the built-in Elm PWA at `/`.
  - `rkllm describe`: script-friendly vision client calling `/v1/chat/completions` to describe images in multiple formats (`text`, `json`, `jsonl`, `csv`, `tsv`, `markdown`, `xmp`), sidecars, and pixel-lossless EXIF (`exiftool` or built-in JPEG/PNG/WebP writer).
  - `rkllm cache`: build (`save`), `list`, `inspect`, `delete`, and `clear` RKLLM `.bin` disk prompt caches.
  - `rkllm prefetch`: pre-download Hugging Face models/tokenizers and Pyodide wheels for `--offline` deployment.
  - `rkllm top`: live terminal dashboard for RAM/Swap, CPU, 3-core RK3588 NPU load/clock/governor, SoC thermals, `rkllm` process RSS/HWM, and `/health`.
- **Companion client CLI (`tonttu` → `src/tonttu/`)**: lightweight remote client (`pkgs/tonttu.nix`, `x86_64-linux` + `aarch64-linux`) for `describe`, `ask`, `create`, `update`, `summarize`, `pdf`, `health`, and `config` against a running `rkllm serve` instance.
- **Cross-platform development**: runtime deployment targets `aarch64-linux` with `librkllmrt.so`, `librknnrt.so`, and CPU `sherpa-onnx`, while development, Python tests (using in-memory `ctypes`/Python mocks), and Elm WebUI builds (`nix build .#webui`) run directly on `x86_64-linux` without NPU hardware.

## Repository Layout

```text
src/rkllm/
  cli.py            # Typer CLI (repl, serve, describe, cache, prefetch, top), CLI/config merge, HF model resolution
  describe.py       # Vision API client, image resize/encode, multi-format/XMP formatters, lossless EXIF writer
  types.py          # RKLLM Runtime v2.0.0 ctypes structs, enums, callbacks, CDLL loader
  RKLLM.py          # Safe Python wrapper over librkllmrt.so (lifecycle, run, KV cache, LoRA, multimodal image/audio)
  vision.py         # RKNN v2.0.0 ctypes wrapper (librknnrt.so), image preprocessing, LRU cache
  audio.py          # Parakeet TDT 0.6B v3 (sherpa-onnx + Silero VAD), RKNNAudioEncoder, ExternalCommandASRBackend, WAV/ffmpeg decode
  tts.py            # Gradium Phonon CPU TTS backend (ptts), auto language detection, WAV/OGG/MP3 encoding
  radio.py          # 1950s-60s AM retro radio script planner, procedural audio effects, ffmpeg AM mastering
  batches.py        # Offline-resilient NVMe directory-per-batch queue, crash recovery, TTL/quota reaper, exports, doc extractors
  bookmarks.py      # Server-side SQLite bookmark store & hybrid search merger for web_search
  shortcuts.py      # Server-side SQLite shared shortcuts catalog & hybrid search (/v1/shortcuts/*)
  jobs.py           # Persistent background chat job queue (/v1/chat/jobs/*) with SSE replay, per-job attachments & offline resilience
  chat.py           # Chat templates (chatml, gemma4, hf, runtime) & OutputStreamParser
  config.py         # TOML/JSON multi-model serve config loader (ModelProfile, ServeFileConfig, models-dir discovery)
  prompt_cache.py   # Bounded LRU disk prompt cache manager & longest-prefix matcher
  server.py         # RKLLMServerEngine (FIFO NPU lock, CPU ASR/TTS semaphores, batch worker, model switching) & FastAPI app/routes
  chromium_sandbox.py # Warm fail-closed bwrap/firejail Playwright Chromium sandbox (Pyodide run_python, docs-parser, unpdf, render_pdf)
  web_fetch.py      # Hybrid SSRF-hardened HTTP(S) + warm Playwright Chromium web fetcher (DNS-pinned proxy), web_search, HTML-to-Markdown
  file_convert.py   # Tiered bwrap/firejail/tini/rlimit sandbox runner, magic-byte sniffer, hardened ImageMagick & LibreOffice converters
  pdf_extract.py    # Server-side PDF text extractor (pdftotext, chromium-sandbox unpdf fallback, or pure-Python + SSRF URL fetch)
  pyodide_cache.py  # SHA-256 verified /vendor/pyodide/* pull-through disk cache & offline prefetch
  monitor.py        # rkllm top collectors (/proc, /sys/kernel/debug/rknpu, devfreq, thermal)
scripts/
  playwright-fetch.mjs   # Node Playwright helper (`chromium-web` role: one-shot stdin & warm --daemon NDJSON)
  playwright-sandbox.mjs # Air-gapped Node Playwright daemon (`chromium-sandbox` role: Pyodide + docs-parser + render_pdf)
src/tonttu/         # Lightweight remote client CLI (cli.py, client.py, config.py, tasks.py)
extensions/
  rkllm-local.ts    # Pi coding-agent extension tuned for Qwen3.5-4B on Mind2/RKLLM
webui/
  src/              # Modular Elm 0.19.2 PWA (Main, Ports, Types, Msg, State, Codec, Context, Api, Markdown, Tools, Shortcuts, Update/*, View/*, Icons, I18n/*)
  styles/           # Modular CSS partials (tokens, layout, topbar, messages, composer-settings, batches, responsive, etc.) built into style.css by Vite
  vite.config.mjs, package.json, package-lock.json  # Vite CSS build config & npm lockfile
  index.html        # App shell linking /style.css, /elm.js, and /app.js
  app.js            # Elm JS port bridge, SSE/batch/audio/sandbox/file/photo glue, IndexedDB + localStorage
  sandbox.html      # Null-origin iframe hosting Pyodide and document parser Web Workers
  docs-entry.mjs    # esbuild entry bundling fflate + txml + unpdf (PDF & Office XML parsers)
  sw.js             # Offline-shell service worker (bypasses /v1/*, /health, Authorization)
  elm.json, elm-srcs.nix, registry.dat  # Elm dependencies and Nix lock metadata
pkgs/
  playwright-fetch.nix # Nix-packaged Node + playwright-driver + chromium-headless-shell (`rkllm-playwright-fetch` & `rkllm-playwright-sandbox`)
  webui.nix         # Reproducible Nix build of Elm PWA + Vite CSS + Docs bundle + PWA icons + pyodide-lock.json
  tonttu.nix        # Lightweight client CLI package (x86_64 + aarch64)
  librkllmrt.nix    # Pinned RKLLM Runtime v2.0.0 aarch64 shared library
  librknnrt.nix     # Pinned RKNN Runtime v2.0.0 aarch64 shared library
tests/
  test_rkllm_v2.py           # RKLLM ctypes struct layout, wrapper, CPU affinity, REPL callbacks
  test_server.py             # Chat templates, stream/tool parser, OpenAI endpoints, FIFO lock, abort, static/PWA routes
  test_config.py             # TOML/JSON config parsing, validation, dynamic model switching, TLS & webui_title
  test_prompt_cache.py       # In-memory prefix cache, LRU disk cache, /v1/prompt_cache/*, rkllm cache CLI
  test_jobs.py               # Persistent async chat jobs (/v1/chat/jobs/*) & offline SSE replay
  test_batches_asr.py        # Interactive model gating, Parakeet TDT + Silero VAD, WS /v1/audio/stream, RKNN/CLI ASR, NVMe batches
  test_tts.py                # Gradium Phonon CPU TTS, language routing, /v1/audio/speech
  test_radio.py              # Retro AM radio script planner, procedural audio stitching & /v1/audio/radio*
  test_shortcuts.py          # Shared shortcuts SQLite catalog, hybrid search, /v1/shortcuts/* API & config
  test_chromium_sandbox.py   # QuickJS removal, two-role Chromium isolation/eviction, host Pyodide/docs failover, /v1/tools/render-pdf
  test_tools.py              # SSRF web_fetch, Pyodide SHA-256 cache, offline mode, sandbox CSP, RKNN vision encoder
  test_file_convert.py       # Magic-byte sniffing, tini/process-group cleanup, hardened ImageMagick & LibreOffice conversion
  test_pdf_extract.py        # Server-side PDF text extraction (/v1/tools/pdf) & SSRF URL guards
  test_describe.py           # rkllm describe client, formats, XMP sidecars, lossless JPEG/PNG/WebP EXIF & CLI
  test_tonttu.py             # tonttu client CLI subcommands & config handling
  test_monitor.py            # /proc and /sys parsers and rkllm top dashboard rendering
flake.nix           # Flake outputs: webui, tonttu (x86_64 + aarch64), rkllm-cli / rkllm-cli-offline (aarch64 + runtimeTools PATH), nixosModules.default
devenv.nix          # Dev shell combining uv2nix editable venv + airockchip libs + ffmpeg-headless/poppler-utils/exiftool + nixfmt hook
pyproject.toml      # Python 3.12 dependencies (incl. sherpa-onnx, websockets), hatchling build, isort config
overrides.nix       # uv2nix package build overrides (torch/cuda/hatchling/transformers/sherpa-onnx-core/sherpa-onnx)
```

## Architecture

### 1. Native Runtime & ASR Layer (`types.py`, `RKLLM.py`, `vision.py`, `audio.py`)

- **RKLLM (`librkllmrt.so`)**: loaded lazily via `LIBRKLLMRT_PATH` (default `/lib/librkllmrt.so`). `RKLLM` configures `argtypes`/`restype`, resolves `max_new_tokens <= 0` to `max_context_len`, maps `enabled_cpus_order` to both CPU order array and bitmask, supports `multimodal_image` and `multimodal_audio` in `RKLLM_INPUT_MULTIMODAL`, and keeps all Python/ctypes buffers alive for the duration of `rkllm_run` / `rkllm_run_async`.
- **RKNN Vision (`librknnrt.so`)**: loaded lazily via `LIBRKNNRT_PATH` (default `/lib/librknnrt.so`). `RKNNImageEncoder` decodes only base64 `data:image/(jpeg|png|webp|gif|avif|heic|heif|jxl|bmp|tiff)` URIs (blocking remote URLs and SVG), falls back to hardened ImageMagick transcoding (`file_convert.py`, restrictive `policy.xml` + `tini` subreaper) when Pillow cannot identify modern/misnamed raster formats (e.g. JPEG XL, AVIF, HEIC), applies EXIF orientation, pads to square (`expand2square`, gray `(127, 127, 127)`), resizes bilinearly to the encoder's RGB NHWC uint8 input shape, runs NPU inference, interleaves DeepStack multi-output float32 tensors in token order, and caches embeddings in a SHA-256 LRU cache (default 8 entries). Supports `--no-vision-keep-loaded` to load/unload on demand.
- **Speech-to-Text ASR (`audio.py`)**:
  - **`ParakeetASRBackend` (recommended default when `--asr-model-dir` is configured)**: runs **NVIDIA Parakeet TDT 0.6B v3 (`sherpa-onnx`, `model_type="nemo_transducer"`)** on Cortex-A76 CPU cores (`num_threads=4`) so the RK3588 NPU stays 100% free for RKLLM. Loads `OfflineRecognizer` once as a singleton, creates a **fresh per-request / per-WebSocket `VoiceActivityDetector`** (`silero_vad.onnx`, `vad.front` property, always calls `vad.flush()` at EOF) for audio `> 25s` and `WS /v1/audio/stream`, and reconstructs SentencePiece (`▁`) word-level timestamps (`tokens_to_words`).
  - **`RKNNAudioEncoder`**: lazy-loaded RKNN v2.0.0 audio encoder supporting 2-input Gemma 4 float16+mask and 1-input Whisper/Qwen3-ASR log-mel encoders with SHA-256 LRU cache.
  - **`ExternalCommandASRBackend`**: safe `shlex.split` CLI runner (no shell interpolation) with `{input}`, `{input_wav}`, `{output_dir}`, `{language}`, `{prompt}` placeholders.
  - **`PhononTTSBackend` & Retro AM Radio (`tts.py`, `radio.py`)**: lazy-loaded CPU Text-to-Speech via `ptts` (Gradium Phonon) on Cortex-A76 cores (`POST /v1/audio/speech`), plus 1950s–60s AM retro radio broadcasts (`POST /v1/audio/radio*`) with LLM/fallback script planning, procedural pips/tuning sounds, and `ffmpeg` AM bandpass mastering. Runs behind a dedicated CPU TTS semaphore without blocking the NPU lock.
  - **Audio normalization**: built-in 16 kHz mono WAV reader/resampler + pipe-first `ffmpeg` (`-i pipe:0 -ac 1 -ar 16000 -f f32le pipe:1`, temp-file fallback for seekable containers) run via `run_isolated_subprocess`; `flake.nix` bundles `bubblewrap`, `tini`, `ffmpeg-headless`, `poppler-utils`, `exiftool`, `imagemagick`, and `libreoffice` in `propagatedBuildInputs` and wrapped `PATH`.
- **RK3588 NPU domain isolation**: when a profile includes a `.rknn` vision or audio encoder, `RKLLMServerEngine` automatically sets `base_domain_id = 1` (unless overridden in config) so RKLLM and RKNN do not collide on NPU domain 0.

### 2. Chat Templating & Streaming Output Parser (`chat.py`)

- **Templates**: `resolve_chat_template()` maps `auto` → `hf` (if a HF tokenizer is provided), `gemma4` (Gemma 4 model names), `chatml` (Qwen models except Qwen3-ASR), or `runtime` (RKLLM built-in wrapper). For `chatml` and `gemma4`, the server calls `model.set_chat_template("", "", "")` at load time so RKLLM does not double-wrap pre-formatted multi-turn prompts.
- **Tool formatting**: Qwen3.5 on `chatml` uses XML tool formatting (`<tool_call><function=...><parameter=...>`) placed *before* the user system prompt; other models use JSON inside `<tool_call>...</tool_call>`. `runtime` delegates to `rkllm_set_function_tools` and resets it in a `finally` block.
- **Multimodal placeholders**: `extract_message_parts()` converts OpenAI `image_url` / `input_image` parts to `<image>` placeholders and sanitizes literal `<image>` strings in user text so placeholder count always matches the encoded image batch. Default vision tags are `<|vision_start|>`/`<|vision_end|>`/`<|image_pad|>` (Qwen) and `<|image>`/`<image|>`/`<|image|>` (Gemma 4).
- **Incremental parsing (`OutputStreamParser`)**: separates streamed chunks into `reasoning_content` (`<think>`, `<|thought|>`, `<|channel>thought`), `content`, `tool_calls`, and `stop` sequences while holding back partial tag prefixes across chunk boundaries. `parse_tool_calls()` handles JSON objects/arrays with bracket/trailing-comma repair for quantized models, XML `<function=...><parameter=...>`, and hybrid XML/JSON fallbacks.

### 3. Server Engine, Concurrency, Batches & Model Switching (`server.py`, `config.py`, `jobs.py`, `batches.py`)

- **Strict FIFO NPU serialization**: `RKLLMServerEngine` guards the single active NPU handle behind a fair FIFO waiter queue (`acquire_slot()`) and executes blocking C calls on a single-worker `ThreadPoolExecutor(max_workers=1)`. Concurrent HTTP requests queue cleanly without colliding on the NPU. Parakeet CPU ASR runs behind its own `asyncio.Semaphore(asr_max_concurrent)` so speech transcription never contends with the NPU lock.
- **Streaming & cancellation invariant**: the C result callback pushes UTF-8-assembled `("text", ...)` / `("error", ...)` / `("done", stats)` events into an `asyncio.Queue` via `loop.call_soon_threadsafe`. On client disconnect or stop-sequence match, `engine.abort_current()` invokes `rkllm_abort()`. The `finally` block *always* runs `await asyncio.shield(future)` before releasing the NPU slot so the NPU worker thread has fully exited before the next queued request begins.
- **Async chat jobs (`jobs.py`, `/v1/chat/jobs/*`) & Host ↔ Browser parity**: persists active/recent chat generation events on disk so mobile browsers can disconnect and resume mid-generation via SSE replay (`after_seq`), stores per-job text/binary attachments (`MAX_ATTACHMENTS_PER_JOB = 16`, `25 MiB` cap, scrubbed on job completion/eviction), and automatically executes `run_python`, `read_document`, and `search_document` server-side when `subscriber_count(job) == 0` (headless API callers or mid-task/mid-wait browser disconnects after `client_failover_grace_s`). When a browser SSE stream is connected (`subscriber_count > 0`), client tools run locally in the browser's Pyodide/docs workers.
- **Offline-resilient NVMe batch queue (`batches.py`, `/v1/batches/*`)**: directory-per-batch file storage (`manifest.json`, `items/{idx}_input.bin|meta.json|result.json`, `reduce_result.json`) with two-phase upload → start (`client_item_id` idempotency), startup crash recovery (`recover_on_startup` resets `running` → `queued`), background worker yielding to interactive waiters between items, periodic TTL/orphan/FIFO-quota reaper (`batches_max_gb`, `batches_ttl_hours`, `batches_upload_ttl_hours`), exports (`json`, `jsonl`, `csv`, `markdown`, `xmp-zip`), and 6 presets (`describe_images`, `summarize_docs`, `extract_table`, `url_digest`, `transcribe_audio`, `custom`) with optional final Reduce synthesis.
- **KV cache, prefix reuse, checkpointing & disk prompt cache**: every HTTP request runs statelessly (`keep_history=False`). With `--prefix-cache` (default `True`), live KV cache is preserved across text turns so full-attention models reuse prefixes automatically; with `--checkpoint`, RKLLM v2.0.0 in-memory prefix checkpointing (`checkpoint_start_pos`, `checkpoint_interval`, `checkpoint_max_count`, `checkpoint_tail_overwrite`) reuses prefixes on Qwen3.5 / Ornith-1.5 linear-attention models. `PromptCacheManager` (`prompt_cache.py`) layers a bounded LRU disk `.bin` cache on top: inline saves on qualifying requests (with `prompt_cache_key` deduplication), longest-prefix matching when RAM misses (interleaved requests, images, model switches, restarts), automatic eviction of corrupt/incompatible cache files, and explicit pinning via `rkllm cache save` / `POST /v1/prompt_cache/save`. OpenAI responses report `usage.prompt_tokens_details.cached_tokens`. Multimodal turns always clear KV cache and bypass checkpoints/disk caches.
- **Dynamic model switching & interactive gating**: `--config <rkllm.toml|json>` defines `[server]`, `[defaults]`, and `[models.<id>]` (or `[[models]]`). Relative file paths resolve against the config file's parent directory, and explicit CLI flags override `[server]` keys. Setting `interactive = false` on a model profile advertises `interactive: false` in `/health` (`models_info`) and `/v1/models` so the WebUI hides it from the interactive Chat dropdown while keeping it selectable in Batches / API. Because RK3588 shares unified RAM with the NPU, only one model stays resident: switching (via `POST /v1/models/select` or requesting another configured `"model"` ID) acquires the FIFO lock, destroys the active `.rkllm` + `.rknn` encoders, and loads the target profile.
- **Security boundaries**:
  - When `--api-key` is unset, privileged browser harness endpoints (`/v1/tools/search`, `/v1/tools/fetch`, `/v1/tools/pdf`, `/v1/tools/render-pdf`, `/vendor/pyodide/*`) require the per-boot `X-RKLLM-Harness-Token` injected into `index.html`.
  - `verify_same_origin` rejects `Sec-Fetch-Site: cross-site`/`same-site`, `Origin: null`, and cross-origin `Origin` headers on `/v1/models/select`, `/v1/tools/search`, `/v1/tools/fetch`, `/v1/tools/pdf`, `/v1/tools/render-pdf`, `/v1/audio/transcriptions`, `WS /v1/audio/stream`, `/v1/audio/speech`, `/v1/audio/radio*`, `/v1/batches/*`, `/v1/chat/jobs/*`, `/v1/prompt_cache/*`, and `/vendor/pyodide/*`.
  - Strict `Content-Security-Policy` headers are served on `/` (`index.html`) and `/sandbox.html`.

### 4. Server-Side Tools & Asset Caching (`web_fetch.py`, `pdf_extract.py`, `pyodide_cache.py`)

- **`chromium_sandbox.py` (`chromium-sandbox` role, `POST /v1/tools/render-pdf`) & Warm Two-Role Chromium Coordination**:
  - **`ChromiumSandboxManager`**: drives `rkllm-playwright-sandbox` (`scripts/playwright-sandbox.mjs`) as a persistent warm NDJSON daemon inside fail-closed OS isolation (`bwrap --unshare-all` or `firejail --net=none`, refusing to start if unavailable, disabled on `rkllm-cli-offline` where Playwright is omitted) with idle auto-shutdown (`--chromium-idle-timeout`). Serves host `run_python` (Pyodide 314.0.8 + local wheel cache), `docs-parser.js` structured document extraction (`execute_read_document` / `execute_search_document` with native Python OOXML/PDF/text fallback), `unpdf` PDF extraction fallback, and offline HTML/Markdown → PDF rendering (`POST /v1/tools/render-pdf` + LLM `render_pdf` chat tool).
  - **Mutual exclusion**: `register_chromium_evictor` / `evict_other_chromium_roles` guarantees that launching `chromium-sandbox` shuts down `chromium-web` (`WarmPlaywrightWebManager`) and vice versa so at most one headless Chromium process occupies RAM on Mind2.
- **`web_fetch.py` (`POST /v1/tools/fetch`, `POST /v1/tools/search`, `chromium-web` role)**:
  - **`web_fetch`**: requires a valid public DNS domain name (rejecting direct IPv4/IPv6 literals, decimal/hex/octal/shorthand IPs, single-label hostnames, `localhost`, `.local`, `.lan`, `.home.arpa`, `.internal`, `.corp`, `.arpa`, `.ts.net`, cloud metadata), blocks non-HTTP(S) schemes, embedded credentials, ports other than 80/443, and any resolved non-global IP (unwrapping IPv4-mapped IPv6 and explicitly blocking Tailscale CGNAT `100.64.0.0/10` and ULA `fd7a:115c:a1e0::/48`). Connects via DNS-pinned sockets with TLS SNI hostname verification, re-validates every redirect hop (max 4), enforces a total wall-clock deadline and 1.5 MB wire/decompressed gzip cap, extracts HTML to Markdown, and wraps output in `<untrusted_web_content url="...">` (escaping closing tags). Supports hybrid `auto` (default), `http` (hard ceiling disallowing browser mode/actions), and `browser` modes (`--web-fetch-backend` / per-request `mode`): when rendering JS/SPA shells or running declarative `actions` (`fill`, `click`, `press`, `select`, `wait`, max 6 steps, blocking `password`/`file` inputs) with warm `rkllm-playwright-fetch --daemon` (`scripts/playwright-fetch.mjs` + `pkgs/playwright-fetch.nix`, omitted from `rkllm-cli-offline`), Chromium is serialized behind `_BROWSER_FETCH_SEMAPHORE`, run under `tini` with scrubbed env, returns a compact `[Interactive elements]` summary, blocks WebSockets/beacons/cross-origin iframes and non-GET/HEAD methods (allowing same-site `POST` only when `actions` are active), and routes all traffic through `_SSRFGuardProxy`.
  - **`web_search`**: supports `auto` (operator-configured SearXNG > Brave Search API > headless browser public search engines when `rkllm-playwright-fetch` is available > DuckDuckGo HTML/Lite fallback), `browser` (`bing_web`, `brave_web`, `ddg_web`, `google_web`), `ddg`, `searxng`, and `brave` (`--web-search*` / `RKLLM_WEB_SEARCH_*` / `RKLLM_BRAVE_API_KEY`, disabled in `--offline`), with `time_range`, `topic`, `region`, per-service disabling/reordering (via WebUI Advanced Settings or `services`), per-engine challenge cooldowns, short-TTL LRU caching, tracking-parameter canonicalization, per-host result capping, and bookmark-domain boosting, returning `<untrusted_web_search>`-wrapped ranked titles, URLs, dates, infoboxes, and snippets.
- **`pdf_extract.py` (`POST /v1/tools/pdf`)**: extracts text from base64 PDFs or SSRF-checked public HTTP(S) PDF URLs (via `fetch_public_bytes`, blocked in `--offline` mode) with page range selection using `pdftotext` when available, `unpdf` inside `chromium-sandbox` as an optional fallback, or the built-in pure-Python fallback.
- **`pyodide_cache.py` (`/vendor/pyodide/{filename}`)**: pull-through disk cache for pinned Pyodide `314.0.8` (cache-only in `--offline` mode). Every core asset is checked against hardcoded `PYODIDE_CORE_SHA256`, and every wheel is checked against the verified `pyodide-lock.json` manifest (preferring the Nix-bundled lockfile in `webui/vendor/pyodide/`). Uses per-file locks, atomic temp-file renames, and mtime-based eviction under `--pyodide-max-cache-mb` (default 500 MiB, preserving core files).

### 5. Elm PWA & Null-Origin WASM Sandbox (`webui/`, `pkgs/webui.nix`)

- **Elm ↔ JS architecture**: the modular Elm PWA under `webui/src/` (`Main.elm`, `Types.elm`, `State.elm`, `Codec.elm`, `Update/*`, `View/*`) owns Chat + **Batches** views, interactive model filtering (`models_info`), settings, IndexedDB + `localStorage` persistence, multi-round tool orchestration (`maxToolRounds = 5`), server/browser `tool_turn` rendering (including chart `images` and `generatedFiles`), and click-to-approve confirmation cards for `web_search` queries and `web_fetch` URLs/actions (with one-click `Allow (Browser)` and `rendered_with` backend badges). Side effects (SSE/job/batch streaming, voice recording & WAV encoding, TTS/radio playback, tool execution, file/photo pickers, clipboard, transcript export, sandbox messaging) cross explicit Elm ports (`webui/src/Ports.elm`) wired in `webui/app.js`.
- **Null-origin sandbox (`webui/sandbox.html`)**: loaded in `<iframe sandbox="allow-scripts">` with `CSP: default-src 'none'; script-src 'unsafe-inline' 'wasm-unsafe-eval' blob:; worker-src blob:; connect-src 'none'; frame-ancestors 'self';`. Spawns two isolated Blob-URL Web Workers on demand (QuickJS was removed in favor of Pyodide standardization):
  - **Pyodide (`run_python`)**: overrides `self.fetch` inside the worker to accept only `https://pyodide.local/<safe-filename>` and proxies missing wheels through `postMessage` to the host page's same-origin `/vendor/pyodide/*` endpoint (capped at 64 asset requests per job, zero third-party CDN traffic from the browser). Mounts text and raw binary attachments under `/files/<name>`, runs with `MPLBACKEND=Agg`, and sanitizes up to 4 inline `data:image/png;base64,...` figures.
  - **Document parser (`parse-doc`)**: uses Nix-bundled `fflate` + `txml` + `unpdf` (`/vendor/docs/docs-parser.js`) with zip-entry/size caps (500 entries, 25 MB uncompressed XML) to extract structured sections/sheets/slides/pages from PDF, DOCX, PPTX, XLSX, ODT, ODS, and ODP in browser memory. Exposed to the model via `read_document` and `search_document` (plus raw binary `/files/<name>` for `.xls`/`.xlsx` in Python WASM).
- **Photos (`+ Photo`) & Voice (`Icons.mic`)**: photo input is enabled when `/health` reports `vision: true` (camera/file picker + clipboard paste, max 896px JPEG base64 `image_url`); voice input is enabled when `/health` reports `asr: true` (browser `MediaRecorder` + client-side 16 kHz mono PCM WAV encoding via Web Audio API, file-picker fallback, posting to `POST /v1/audio/transcriptions`).
- **Service Worker (`webui/sw.js`)**: caches core shell + docs assets, serves versioned `.whl` files cache-first, uses network-first for other same-origin GETs, and strictly bypasses `/v1/*`, `/health`, and requests with `Authorization`.

## Agent Development Workflow & Invariants

### Verification Gates

Run the relevant checks before completing any change:

- **Python changes (`src/rkllm/`, `tests/`)**: run the full mocked test suite on `x86_64-linux` (no RK3588 hardware required):
  ```sh
  devenv shell -- pytest -v
  # or, if already inside the dev venv:
  pytest -v
  ```
- **WebUI changes (`webui/`, `pkgs/webui.nix`)**: verify the reproducible Nix build compiles Elm (`--optimize`) and bundles the Docs parser cleanly:
  ```sh
  nix build .#webui -L
  ```
- **Full `aarch64-linux` package build** (wires `LIBRKLLMRT_PATH`, `LIBRKNNRT_PATH`, `RKLLM_WEBUI_DIR`, and `PATH` for `ffmpeg`, `pdftotext`, `exiftool` via `propagatedBuildInputs` + `makeWrapper`):
  ```sh
  nix build .#rkllm-cli -L
  ```
- **Formatting**:
  - Python: `black` and `isort` (single-line alphabetical imports with `from_first = true` and `no_sections = true` — see `[tool.isort]` in `pyproject.toml`).
  - Nix: `nixfmt` (also configured as a `treefmt` git hook in `devenv.nix`).

### Cross-File Sync Points

When modifying one side of these boundaries, update all coupled files together:

- **Adding/changing `rkllm serve` options**: update `src/rkllm/cli.py`, `src/rkllm/config.py` (`ModelProfile` / `ServeFileConfig`), `src/rkllm/server.py` (`ServerConfig`, `_profile_from_server_config`, `_apply_profile_metadata`), and tests (`tests/test_config.py`, `tests/test_server.py`, `tests/test_tools.py`).
- **Changing `/health` or capability flags**: keep `server.py` (`_health_payload`), `webui/src/Types.elm` + `webui/src/Codec.elm` (health decoder) + `webui/src/State.elm` (`serverCaps`), and `src/rkllm/monitor.py` in sync.
- **Changing Elm ports or sandbox messages**: keep `webui/src/Ports.elm` (`port` declarations), `webui/app.js` (JS port bridge), and `webui/sandbox.html` (`postMessage` handlers) in sync.
- **Adding/renaming WebUI static or vendor assets**: update `pkgs/webui.nix`, `server.py` static/vendor routes, and bump `CACHE_NAME` in `webui/sw.js` (including `/style.css` built by Vite).
- **Editing `webui/elm.json`**: regenerate Nix Elm lock metadata:
  ```sh
  cd webui && elm2nix convert > elm-srcs.nix && nixfmt elm-srcs.nix && elm2nix snapshot
  ```
- **Updating Pyodide version**: keep `pyodideLockJson` in `pkgs/webui.nix` and `PYODIDE_VERSION` / `PYODIDE_CORE_SHA256` in `src/rkllm/pyodide_cache.py` in sync.

### Non-Negotiable Engineering Invariants

- **Lazy native library loading**: never load `librkllmrt.so`, `librknnrt.so`, or `sherpa_onnx` at import time or during CLI `--help`. Always keep `rkllm_lib=` / `rknn_lib=` / `sherpa_module=` dependency injection working so all tests run on `x86_64-linux` with in-memory mocks.
- **NPU lock, VAD isolation & cancellation safety**: in `server.py`, never release the NPU slot while the NPU worker thread is still running; always `await asyncio.shield(future)` in `finally` after calling `engine.abort_current()`. Keep Parakeet CPU ASR off the NPU lock (use its dedicated semaphore), and never share a `VoiceActivityDetector` instance across requests or WebSocket connections.
- **Security boundaries**: never weaken SSRF checks/DNS pinning in `web_fetch.py`, `verify_same_origin` / `verify_harness_auth` in `server.py`, `data:image/*`-only decoding in `vision.py`, the null-origin `connect-src 'none'` CSP on `sandbox.html`, or `sw.js` bypassing `/v1/*`, `/health`, and `Authorization`.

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
  - `[rkllm-webui] pyodide core loaded` / `pyodide asset fetched`
  - `[rkllm-sandbox] ready` / `run-python start|done|timeout` / `parse-doc start|done|timeout`
- Verify:
  1. `GET /health` shows `webui: true`, `web_fetch: true`, `pyodide: true`, `docs: true`, `server_docs: true` (and `vision: true` when `--vision-model` is active).
  2. `GET /sandbox.html` serves `Content-Security-Policy` containing `default-src 'none'` and `connect-src 'none'`.
  3. Attaching a local CSV/JSON/Office/PDF file triggers `read_document`/`search_document` cleanly inside the isolated document parser.
  4. Enabling **Web Fetch** triggers the click-to-approve URL card for model-generated URLs and blocks SSRF targets (`127.0.0.1`, `100.64.0.1`) with HTTP 403.
  5. Enabling **Python WASM** loads Pyodide core/wheels exclusively via same-origin `/vendor/pyodide/*` (zero third-party CDN requests from the browser).
