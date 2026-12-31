from pathlib import Path
from rkllm.RKLLM import RKLLM
from rkllm.types import LLMCallState
from rkllm.types import LLMResultCallback
from rkllm.types import RKLLMCheckpointParam
from typing import Annotated
import ctypes
import os
import re
import sys
import typer


cli = typer.Typer(help="RKLLM Runtime v2.0.0 CLI")


def parse_cpu_order(value: str | None) -> list[int] | None:
    if value is None or not value.strip():
        return None
    try:
        cpus = [int(part.strip()) for part in value.split(",") if part.strip()]
    except ValueError as exc:
        raise typer.BadParameter(
            "CPU order must be a comma-separated list of integers, e.g. '4,5,6,7'"
        ) from exc
    if not cpus or len(cpus) > 8:
        raise typer.BadParameter("CPU order must contain between 1 and 8 CPU IDs")
    if len(set(cpus)) != len(cpus):
        raise typer.BadParameter("CPU order must not contain duplicate CPU IDs")
    if any(cpu < 0 or cpu > 31 for cpu in cpus):
        raise typer.BadParameter("CPU IDs must be between 0 and 31")
    return cpus


def _parse_kv_mappings(
    items: list[str] | None,
    *,
    option_name: str,
    lowercase_keys: bool = False,
) -> dict[str, str]:
    out: dict[str, str] = {}
    if not items:
        return out
    for raw in items:
        s = str(raw or "").strip()
        if not s:
            continue
        if "=" not in s:
            raise typer.BadParameter(
                f"{option_name} entries must use KEY=VALUE format (got '{s}')."
            )
        key, val = s.split("=", 1)
        key = key.strip().lower() if lowercase_keys else key.strip()
        val = val.strip()
        if not key or not val:
            raise typer.BadParameter(
                f"{option_name} entries must have non-empty key and value (got '{s}')."
            )
        out[key] = val
    return out


def resolve_model_path(
    model: str, model_file: str | None = None, *, offline: bool = False
) -> tuple[str, bool]:
    local_path = Path(model)
    if local_path.is_file():
        return str(local_path), True

    if offline:
        from rkllm.config import enable_hf_offline_env

        enable_hf_offline_env()

    from huggingface_hub import hf_hub_download
    from huggingface_hub import list_repo_files
    from huggingface_hub import snapshot_download

    selected = model_file
    if selected is None:
        if offline:
            snap_dir = Path(snapshot_download(model, local_files_only=True))
            candidates = sorted(snap_dir.rglob("*.rkllm"))
            for p in candidates:
                selected = str(p.relative_to(snap_dir))
                if "opt-1" in selected:
                    break
            if selected:
                return str(snap_dir / selected), False
        else:
            for file in list_repo_files(model):
                if file.endswith(".rkllm"):
                    selected = file
                    if "opt-1" in file:
                        break
    if not selected:
        raise typer.BadParameter(f"No .rkllm model found in repository '{model}'.")
    return hf_hub_download(model, selected, local_files_only=offline), False


def make_stream_callback(show_perf: bool = False):
    split_byte_data = bytearray()
    chunks: list[str] = []

    def callback_impl(result, userdata, state) -> int:
        nonlocal split_byte_data
        if state == LLMCallState.RKLLM_RUN_FINISH:
            if split_byte_data:
                tail = split_byte_data.decode("utf-8", errors="replace")
                chunks.append(tail)
                print(tail, end="")
                split_byte_data.clear()
            print()
            if show_perf and bool(result):
                perf = result.contents.perf
                prefill_tps = (
                    (perf.prefill_tokens / (perf.prefill_time_ms / 1000.0))
                    if perf.prefill_time_ms > 0
                    else 0.0
                )
                gen_tps = (
                    (perf.generate_tokens / (perf.generate_time_ms / 1000.0))
                    if perf.generate_time_ms > 0
                    else 0.0
                )
                print(
                    f"[perf] prefill: {perf.prefill_tokens} tok / {perf.prefill_time_ms:.1f} ms ({prefill_tps:.2f} tok/s) | "
                    f"generate: {perf.generate_tokens} tok / {perf.generate_time_ms:.1f} ms ({gen_tps:.2f} tok/s) | "
                    f"mem: {perf.memory_usage_mb:.1f} MB",
                    file=sys.stderr,
                )
            sys.stdout.flush()
            return 0
        if state == LLMCallState.RKLLM_RUN_ERROR:
            split_byte_data.clear()
            print("\n[error] RKLLM inference failed", file=sys.stderr)
            sys.stderr.flush()
            return 0
        if state == LLMCallState.RKLLM_RUN_NORMAL and bool(result):
            res = result.contents
            if (
                res.last_hidden_layer.hidden_states
                and res.last_hidden_layer.embd_size > 0
                and res.last_hidden_layer.num_tokens > 0
            ):
                data_size = (
                    res.last_hidden_layer.embd_size
                    * res.last_hidden_layer.num_tokens
                    * ctypes.sizeof(ctypes.c_float)
                )
                output_path = os.path.join(os.getcwd(), "last_hidden_layer.bin")
                data = ctypes.cast(
                    res.last_hidden_layer.hidden_states,
                    ctypes.POINTER(ctypes.c_float),
                )
                float_array_type = ctypes.c_float * (
                    data_size // ctypes.sizeof(ctypes.c_float)
                )
                float_array = float_array_type.from_address(
                    ctypes.addressof(data.contents)
                )
                with open(output_path, "wb") as out_file:
                    out_file.write(bytearray(float_array))
                print(f"\nData saved to {output_path} ({data_size} bytes)")
            if res.text:
                split_byte_data.extend(res.text)
                try:
                    decoded = split_byte_data.decode("utf-8")
                    split_byte_data.clear()
                    chunks.append(decoded)
                    print(decoded, end="")
                except UnicodeDecodeError:
                    pass
            sys.stdout.flush()
        return 0

    return LLMResultCallback(callback_impl), chunks


@cli.command(name="repl", no_args_is_help=True)
def repl(
    model: Annotated[
        str,
        typer.Argument(
            help="Local path to a .rkllm file or a Hugging Face repository ID."
        ),
    ],
    model_file: Annotated[
        str | None,
        typer.Option(
            help="Specific .rkllm filename when loading from a Hugging Face repo."
        ),
    ] = None,
    max_context_len: Annotated[
        int,
        typer.Option(
            help="Runtime KV context length limit (RKLLM v2.0.0 dynamic setting)."
        ),
    ] = 4096,
    max_new_tokens: Annotated[
        int,
        typer.Option(help="Max new tokens per turn (-1 uses up to max_context_len)."),
    ] = -1,
    top_k: Annotated[int, typer.Option(help="Top-K sampling parameter.")] = 20,
    top_p: Annotated[
        float, typer.Option(help="Top-P nucleus sampling parameter.")
    ] = 0.95,
    temperature: Annotated[float, typer.Option(help="Sampling temperature.")] = 0.7,
    repeat_penalty: Annotated[float, typer.Option(help="Repetition penalty.")] = 1.0,
    frequency_penalty: Annotated[float, typer.Option(help="Frequency penalty.")] = 0.0,
    presence_penalty: Annotated[float, typer.Option(help="Presence penalty.")] = 0.0,
    cpu_order: Annotated[
        str | None,
        typer.Option(
            help="Comma-separated logical CPU IDs in worker order (e.g. '4,5,6,7' on RK3588)."
        ),
    ] = None,
    embed_flash: Annotated[
        bool,
        typer.Option(
            "--embed-flash/--no-embed-flash",
            help="Query word embedding vectors from flash storage instead of RAM.",
        ),
    ] = True,
    thinking: Annotated[
        bool,
        typer.Option(
            "--thinking/--no-thinking",
            help="Enable thinking mode for models that support it (e.g. Qwen3/Qwen3.5).",
        ),
    ] = False,
    keep_history: Annotated[
        bool,
        typer.Option(
            "--keep-history/--no-keep-history",
            help="Retain multi-turn conversation history in KV cache.",
        ),
    ] = True,
    checkpoint: Annotated[
        bool,
        typer.Option(
            "--checkpoint/--no-checkpoint",
            help="Enable in-memory prefix checkpointing (for linear-attention models with --no-keep-history).",
        ),
    ] = False,
    checkpoint_start_pos: Annotated[
        int,
        typer.Option(
            help="Token start offset for prefix checkpoints (aligned to 128)."
        ),
    ] = 0,
    checkpoint_interval: Annotated[
        int,
        typer.Option(help="Token interval for prefix checkpoints (multiple of 128)."),
    ] = 128,
    checkpoint_max_count: Annotated[
        int,
        typer.Option(help="Maximum number of in-memory prefix checkpoints to keep."),
    ] = 4,
    checkpoint_tail_overwrite: Annotated[
        bool,
        typer.Option(
            "--checkpoint-tail-overwrite/--no-checkpoint-tail-overwrite",
            help="Roll the last checkpoint slot forward when all slots are full.",
        ),
    ] = True,
    use_hf_tokenizer: Annotated[
        bool,
        typer.Option(
            "--use-hf-tokenizer/--no-use-hf-tokenizer",
            help="Tokenize with Hugging Face AutoTokenizer instead of RKLLM's built-in tokenizer.",
        ),
    ] = False,
    trust_remote_code: Annotated[
        bool,
        typer.Option(
            "--trust-remote-code/--no-trust-remote-code",
            envvar="RKLLM_TRUST_REMOTE_CODE",
            help="Allow Hugging Face tokenizer repos to execute custom Python code (disabled by default for security).",
        ),
    ] = False,
    perf: Annotated[
        bool,
        typer.Option(
            "--perf/--no-perf",
            help="Print prefill/generation speed and memory stats after each response.",
        ),
    ] = False,
    lora_model_path: Annotated[
        str | None,
        typer.Option(help="Optional path to a LoRA adapter file."),
    ] = None,
    prompt_cache_path: Annotated[
        str | None,
        typer.Option(help="Optional path to a saved prompt cache file to load."),
    ] = None,
    offline: Annotated[
        bool,
        typer.Option(
            "--offline/--no-offline",
            envvar="RKLLM_OFFLINE",
            help="Force offline mode (HF_HUB_OFFLINE/TRANSFORMERS_OFFLINE and local_files_only).",
        ),
    ] = False,
):
    if offline:
        from rkllm.config import enable_hf_offline_env

        enable_hf_offline_env()
    enabled_cpus_order = parse_cpu_order(cpu_order)
    model_path, is_local = resolve_model_path(
        model, model_file=model_file, offline=offline
    )

    tokenizer = None
    if use_hf_tokenizer:
        if is_local:
            raise typer.BadParameter(
                "--use-hf-tokenizer requires a Hugging Face repository ID or directory."
            )
        from transformers import AutoTokenizer

        tokenizer = AutoTokenizer.from_pretrained(
            model, trust_remote_code=trust_remote_code, local_files_only=offline
        )

    checkpoint_params = None
    if checkpoint:
        checkpoint_params = RKLLMCheckpointParam(
            checkpoint_start_pos=max(0, checkpoint_start_pos),
            checkpoint_interval=max(128, checkpoint_interval),
            max_checkpoint_count=checkpoint_max_count,
            checkpoint_tail_overwrite=checkpoint_tail_overwrite,
        )

    callback, response_chunks = make_stream_callback(show_perf=perf)
    with RKLLM(
        model_path,
        lora_model_path=lora_model_path,
        prompt_cache_path=prompt_cache_path,
        callback=callback,
        max_context_len=max_context_len,
        max_new_tokens=max_new_tokens,
        top_k=top_k,
        top_p=top_p,
        temperature=temperature,
        repeat_penalty=repeat_penalty,
        frequency_penalty=frequency_penalty,
        presence_penalty=presence_penalty,
        thinking_top_k=thinking_top_k,
        thinking_top_p=thinking_top_p,
        thinking_temperature=thinking_temperature,
        thinking_presence_penalty=thinking_presence_penalty,
        embed_flash=1 if embed_flash else 0,
        enabled_cpus_order=enabled_cpus_order,
    ) as rkllm_model:
        messages = [
            {"role": "system", "content": "You are a helpful assistant."},
        ]
        while True:
            try:
                user_input = input(">>> ")
            except (EOFError, KeyboardInterrupt):
                break
            if user_input.strip().lower() in {"exit", "quit"}:
                break
            if user_input.strip().lower() in {"clear", "/clear"}:
                rkllm_model.clear_kv_cache(keep_system_prompt=True)
                messages = messages[:1]
                print("KV cache cleared.")
                continue
            if not user_input.strip():
                continue

            response_chunks.clear()
            if tokenizer is not None:
                turn_messages = (
                    messages + [{"role": "user", "content": user_input}]
                    if keep_history
                    else [messages[0], {"role": "user", "content": user_input}]
                )
                tokens = tokenizer.apply_chat_template(
                    turn_messages, tokenize=True, add_generation_prompt=True
                )
                rkllm_model.run(
                    tokens,
                    enable_thinking=thinking,
                    keep_history=False,
                    checkpoint_params=checkpoint_params,
                )
                if keep_history:
                    messages.append({"role": "user", "content": user_input})
                    messages.append(
                        {"role": "assistant", "content": "".join(response_chunks)}
                    )
            else:
                rkllm_model.run(
                    user_input,
                    role="user",
                    enable_thinking=thinking,
                    keep_history=keep_history,
                    checkpoint_params=checkpoint_params,
                )
    sys.stdout.flush()
    print("Done.")


def derive_model_name(model: str, model_path: str, is_local: bool) -> str:
    if not is_local:
        return model
    return Path(model_path).stem


@cli.command(name="serve", no_args_is_help=True)
def serve(
    ctx: typer.Context,
    model: Annotated[
        str | None,
        typer.Argument(
            help="Local path to a .rkllm file or a Hugging Face repository ID (omit when using --config)."
        ),
    ] = None,
    config: Annotated[
        str | None,
        typer.Option(
            "-c",
            "--config",
            envvar="RKLLM_CONFIG",
            help="TOML or JSON config file defining server defaults and multiple switchable models.",
        ),
    ] = None,
    models_dir: Annotated[
        str | None,
        typer.Option(
            envvar="RKLLM_MODELS_DIR",
            help="Directory of .rkllm (and optional matching *-vision*.rknn) models to auto-discover.",
        ),
    ] = None,
    model_file: Annotated[
        str | None,
        typer.Option(
            help="Specific .rkllm filename when loading from a Hugging Face repo."
        ),
    ] = None,
    model_name: Annotated[
        str | None,
        typer.Option(
            help="Model ID advertised by /v1/models (defaults to repo ID or filename stem)."
        ),
    ] = None,
    host: Annotated[
        str,
        typer.Option(
            help="Interface to bind (use 127.0.0.1 with Tailscale Serve or 0.0.0.0 for direct LAN/Tailnet access)."
        ),
    ] = "127.0.0.1",
    port: Annotated[
        int,
        typer.Option(help="TCP port to listen on."),
    ] = 8080,
    chat_template: Annotated[
        str,
        typer.Option(help="Prompt template: auto, chatml, gemma4, hf, or runtime."),
    ] = "auto",
    tokenizer: Annotated[
        str | None,
        typer.Option(
            help="Optional Hugging Face repo ID or local directory for AutoTokenizer.apply_chat_template."
        ),
    ] = None,
    trust_remote_code: Annotated[
        bool,
        typer.Option(
            "--trust-remote-code/--no-trust-remote-code",
            envvar="RKLLM_TRUST_REMOTE_CODE",
            help="Allow Hugging Face tokenizer repos to execute custom Python code (disabled by default for security).",
        ),
    ] = False,
    max_context_len: Annotated[
        int,
        typer.Option(
            help="Runtime KV context length limit (RKLLM v2.0.0 dynamic setting)."
        ),
    ] = 8192,
    max_new_tokens: Annotated[
        int,
        typer.Option(help="Default max new tokens (-1 uses up to max_context_len)."),
    ] = -1,
    top_k: Annotated[int, typer.Option(help="Default Top-K sampling parameter.")] = 20,
    top_p: Annotated[
        float, typer.Option(help="Default Top-P nucleus sampling parameter.")
    ] = 0.95,
    temperature: Annotated[
        float, typer.Option(help="Default sampling temperature.")
    ] = 0.7,
    repeat_penalty: Annotated[
        float, typer.Option(help="Default repetition penalty.")
    ] = 1.0,
    frequency_penalty: Annotated[
        float, typer.Option(help="Default frequency penalty.")
    ] = 0.0,
    presence_penalty: Annotated[
        float, typer.Option(help="Default presence penalty.")
    ] = 0.0,
    thinking_temperature: Annotated[
        float | None,
        typer.Option(
            help="Optional sampling temperature used when thinking mode is enabled."
        ),
    ] = None,
    thinking_top_p: Annotated[
        float | None,
        typer.Option(help="Optional Top-P used when thinking mode is enabled."),
    ] = None,
    thinking_top_k: Annotated[
        int | None,
        typer.Option(help="Optional Top-K used when thinking mode is enabled."),
    ] = None,
    thinking_presence_penalty: Annotated[
        float | None,
        typer.Option(
            help="Optional presence penalty used when thinking mode is enabled (keeps non-thinking coding at 0.0)."
        ),
    ] = None,
    cpu_order: Annotated[
        str | None,
        typer.Option(
            help="Comma-separated logical CPU IDs in worker order (e.g. '4,5,6,7' on RK3588)."
        ),
    ] = None,
    embed_flash: Annotated[
        bool,
        typer.Option(
            "--embed-flash/--no-embed-flash",
            help="Query word embedding vectors from flash storage instead of RAM.",
        ),
    ] = True,
    thinking: Annotated[
        bool,
        typer.Option(
            "--thinking/--no-thinking",
            help="Default thinking mode for models that support it (can be overridden per request).",
        ),
    ] = False,
    prefix_cache: Annotated[
        bool,
        typer.Option(
            "--prefix-cache/--no-prefix-cache",
            help="Preserve in-memory KV cache between text requests for automatic prefix reuse.",
        ),
    ] = True,
    checkpoint: Annotated[
        bool | None,
        typer.Option(
            "--checkpoint/--no-checkpoint",
            help="Enable v2.0.0 in-memory prefix checkpointing (defaults to auto: enabled for Qwen3.5 / Ornith models).",
        ),
    ] = None,
    checkpoint_start_pos: Annotated[
        int,
        typer.Option(
            help="Token start offset for prefix checkpoints (aligned to 128)."
        ),
    ] = 0,
    checkpoint_interval: Annotated[
        int,
        typer.Option(help="Token interval for prefix checkpoints (multiple of 128)."),
    ] = 128,
    checkpoint_max_count: Annotated[
        int,
        typer.Option(help="Maximum number of in-memory prefix checkpoints to keep."),
    ] = 4,
    checkpoint_tail_overwrite: Annotated[
        bool,
        typer.Option(
            "--checkpoint-tail-overwrite/--no-checkpoint-tail-overwrite",
            help="Roll the last checkpoint slot forward when all slots are full.",
        ),
    ] = True,
    lora_model_path: Annotated[
        str | None,
        typer.Option(help="Optional path to a LoRA adapter file."),
    ] = None,
    prompt_cache_path: Annotated[
        str | None,
        typer.Option(
            help="Optional path to a static saved prompt cache file to reuse."
        ),
    ] = None,
    auto_prompt_cache: Annotated[
        bool,
        typer.Option(
            "--auto-prompt-cache/--no-auto-prompt-cache",
            envvar="RKLLM_AUTO_PROMPT_CACHE",
            help="Automatically save and reuse matching prompt prefixes in the managed disk cache directory.",
        ),
    ] = True,
    prompt_cache_dir: Annotated[
        str | None,
        typer.Option(
            envvar="RKLLM_PROMPT_CACHE_DIR",
            help="Directory for managed disk prompt caches (defaults to ~/.cache/rkllm/prompt_cache).",
        ),
    ] = None,
    prompt_cache_max_mb: Annotated[
        int,
        typer.Option(
            help="Maximum disk quota (MiB) for the managed prompt cache directory.",
        ),
    ] = 1024,
    prompt_cache_min_chars: Annotated[
        int,
        typer.Option(
            help="Minimum prompt character length before auto-saving a disk prompt cache.",
        ),
    ] = 1024,
    vision_model: Annotated[
        list[str] | None,
        typer.Option(
            "--vision-model",
            envvar="RKLLM_VISION_MODEL",
            help="Path(s) to .rknn vision encoder model(s) (repeatable for multi-resolution best-fit selection).",
        ),
    ] = None,
    vision_mode: Annotated[
        str,
        typer.Option(
            help="Vision/LLM memory mode: auto, coexist, or exclusive (unloads LLM during RKNN vision encoding).",
        ),
    ] = "auto",
    vision_core_num: Annotated[
        int,
        typer.Option(
            help="Number of NPU cores (1-3) for the .rknn vision encoder (default 3 on RK3588).",
        ),
    ] = 3,
    vision_keep_loaded: Annotated[
        bool,
        typer.Option(
            "--vision-keep-loaded/--no-vision-keep-loaded",
            help="Keep .rknn vision encoder(s) resident during vision processing (use --no-vision-keep-loaded to unload after each image).",
        ),
    ] = True,
    vision_preload: Annotated[
        bool | None,
        typer.Option(
            "--vision-preload/--no-vision-preload",
            help="Preload .rknn vision encoder(s) at startup (default: preload single encoder, lazy-load multi-encoder pool).",
        ),
    ] = None,
    vision_batch_max_mb: Annotated[
        int,
        typer.Option(
            help="Max MiB of pre-encoded batch image embeddings kept in RAM per exclusive vision phase (0 = unlimited).",
        ),
    ] = 256,
    memory_reserve_mb: Annotated[
        int,
        typer.Option(
            envvar="RKLLM_MEMORY_RESERVE_MB",
            help="Minimum system MemAvailable headroom (MiB) preserved when keeping multiple models or vision encoders resident (0 = disable reserve).",
        ),
    ] = 1536,
    resident_models: Annotated[
        str,
        typer.Option(
            envvar="RKLLM_RESIDENT_MODELS",
            help="Multi-model RAM residency policy: single, auto, or max resident model count (e.g. 2).",
        ),
    ] = "single",
    image_start: Annotated[
        str | None,
        typer.Option(
            help="Override multimodal image start tag (defaults to <|vision_start|> for Qwen or <|image> for Gemma 4).",
        ),
    ] = None,
    image_end: Annotated[
        str | None,
        typer.Option(
            help="Override multimodal image end tag (defaults to <|vision_end|> for Qwen or <image|> for Gemma 4).",
        ),
    ] = None,
    image_content: Annotated[
        str | None,
        typer.Option(
            help="Override multimodal image pad tag (defaults to <|image_pad|> for Qwen or <|image|> for Gemma 4).",
        ),
    ] = None,
    api_key: Annotated[
        str | None,
        typer.Option(
            envvar="RKLLM_API_KEY",
            help="Optional Bearer API key required on /v1/* endpoints.",
        ),
    ] = None,
    trusted_proxy: Annotated[
        list[str] | None,
        typer.Option(
            "--trusted-proxy",
            envvar="RKLLM_TRUSTED_PROXIES",
            help="Trusted reverse-proxy IP or CIDR allowed to supply X-Forwarded-Host/Proto (repeatable or comma-separated).",
        ),
    ] = None,
    cors_origin: Annotated[
        list[str] | None,
        typer.Option(
            "--cors-origin",
            envvar="RKLLM_CORS_ORIGINS",
            help="Allowed CORS origin(s) ('*', 'none'/'' to disable, or explicit http(s)://origin; repeatable or comma-separated).",
        ),
    ] = None,
    cors_allow_credentials: Annotated[
        bool,
        typer.Option(
            "--cors-allow-credentials/--no-cors-allow-credentials",
            envvar="RKLLM_CORS_ALLOW_CREDENTIALS",
            help="Include Access-Control-Allow-Credentials: true for explicit --cors-origin frontends (disallowed with '*').",
        ),
    ] = False,
    cors_allow_method: Annotated[
        list[str] | None,
        typer.Option(
            "--cors-allow-method",
            help="Allowed CORS HTTP methods (repeatable or comma-separated).",
        ),
    ] = None,
    cors_allow_header: Annotated[
        list[str] | None,
        typer.Option(
            "--cors-allow-header",
            help="Allowed CORS request headers (repeatable or comma-separated).",
        ),
    ] = None,
    cors_max_age: Annotated[
        int,
        typer.Option(
            "--cors-max-age",
            help="Preflight Access-Control-Max-Age cache duration in seconds.",
        ),
    ] = 600,
    webui: Annotated[
        bool,
        typer.Option(
            "--webui/--no-webui",
            help="Serve the built-in Elm PWA web UI at / when --webui-dir (or RKLLM_WEBUI_DIR) is available.",
        ),
    ] = True,
    webui_dir: Annotated[
        str | None,
        typer.Option(
            envvar="RKLLM_WEBUI_DIR",
            help="Directory containing compiled Elm PWA assets (index.html, elm.js, etc.).",
        ),
    ] = None,
    webui_title: Annotated[
        str | None,
        typer.Option(
            envvar="RKLLM_WEBUI_TITLE",
            help="Custom visible title/name for the WebUI and PWA manifest.",
        ),
    ] = None,
    web_fetch: Annotated[
        bool,
        typer.Option(
            "--web-fetch/--no-web-fetch",
            help="Enable SSRF-hardened POST /v1/tools/fetch endpoint for WebUI web_fetch tool.",
        ),
    ] = True,
    web_fetch_backend: Annotated[
        str,
        typer.Option(
            envvar="RKLLM_WEB_FETCH_BACKEND",
            help="web_fetch backend mode: auto (fast HTTP + headless Chromium fallback), http, or browser.",
        ),
    ] = "auto",
    web_search: Annotated[
        bool,
        typer.Option(
            "--web-search/--no-web-search",
            help="Enable POST /v1/tools/search endpoint for WebUI web_search tool.",
        ),
    ] = True,
    web_search_backend: Annotated[
        str,
        typer.Option(
            envvar="RKLLM_WEB_SEARCH_BACKEND",
            help="web_search backend: auto (searxng/brave/browser if available, else ddg), browser, ddg, searxng, or brave.",
        ),
    ] = "auto",
    web_search_browser_engines: Annotated[
        str | None,
        typer.Option(
            envvar="RKLLM_WEB_SEARCH_BROWSER_ENGINES",
            help="Comma-separated browser web_search engines in priority order (bing_web,brave_web,ddg_web,google_web).",
        ),
    ] = None,
    web_search_region: Annotated[
        str | None,
        typer.Option(
            envvar="RKLLM_WEB_SEARCH_REGION",
            help="Optional default region/language code (e.g. fi-fi) for web_search.",
        ),
    ] = None,
    web_search_searxng_url: Annotated[
        str | None,
        typer.Option(
            envvar="RKLLM_WEB_SEARCH_SEARXNG_URL",
            help="Optional operator-configured SearXNG base URL (e.g. http://127.0.0.1:8888) for web_search.",
        ),
    ] = None,
    web_search_brave_api_key: Annotated[
        str | None,
        typer.Option(
            envvar="RKLLM_BRAVE_API_KEY",
            help="Optional Brave Search API subscription key for web_search.",
        ),
    ] = None,
    pdf_extract: Annotated[
        bool,
        typer.Option(
            "--pdf-extract/--no-pdf-extract",
            help="Enable POST /v1/tools/pdf endpoint for server-side PDF text extraction.",
        ),
    ] = True,
    pyodide_cache: Annotated[
        bool,
        typer.Option(
            "--pyodide-cache/--no-pyodide-cache",
            help="Enable SHA-256 verified /vendor/pyodide/* pull-through cache for browser Python WASM sandbox.",
        ),
    ] = True,
    pyodide_cache_dir: Annotated[
        str | None,
        typer.Option(
            envvar="RKLLM_PYODIDE_CACHE_DIR",
            help="Disk cache directory for verified Pyodide assets/wheels (defaults to ~/.cache/rkllm/pyodide/<ver>).",
        ),
    ] = None,
    pyodide_max_cache_mb: Annotated[
        int,
        typer.Option(
            help="Maximum disk quota (MiB) for the Pyodide pull-through cache.",
        ),
    ] = 500,
    server_pyodide: Annotated[
        bool,
        typer.Option(
            "--server-pyodide/--no-server-pyodide",
            envvar="RKLLM_SERVER_PYODIDE",
            help="Allow server-side air-gapped Playwright Chromium execution of Pyodide/document tools when browsers disconnect or headless API callers omit tools.",
        ),
    ] = True,
    chromium_idle_timeout_s: Annotated[
        int,
        typer.Option(
            "--chromium-idle-timeout",
            envvar="RKLLM_CHROMIUM_IDLE_TIMEOUT",
            help="Idle timeout in seconds before warm Chromium worker processes exit to free RAM (0 disables idle exit).",
        ),
    ] = 300,
    jobs_dir: Annotated[
        str | None,
        typer.Option(
            envvar="RKLLM_JOBS_DIR",
            help="Disk directory for persisted async chat job results (defaults to ~/.cache/rkllm/jobs).",
        ),
    ] = None,
    jobs_max_count: Annotated[
        int,
        typer.Option(
            help="Maximum number of retained async chat job records on disk/memory.",
        ),
    ] = 100,
    jobs_ttl_seconds: Annotated[
        int,
        typer.Option(
            help="Retention TTL in seconds for completed async chat jobs (default 86400 = 24h).",
        ),
    ] = 86400,
    max_queued_jobs: Annotated[
        int,
        typer.Option(
            help="Maximum number of concurrent queued/active async chat jobs.",
        ),
    ] = 16,
    batches_dir: Annotated[
        str | None,
        typer.Option(
            envvar="RKLLM_BATCHES_DIR",
            help="NVMe/disk directory for offline server-side batch queues (defaults to ~/.cache/rkllm/batches).",
        ),
    ] = None,
    bookmarks_dir: Annotated[
        str | None,
        typer.Option(
            envvar="RKLLM_BOOKMARKS_DIR",
            help="Directory for shared server-side web service bookmarks SQLite store (defaults to ~/.local/share/rkllm/bookmarks).",
        ),
    ] = None,
    shortcuts_dir: Annotated[
        str | None,
        typer.Option(
            envvar="RKLLM_SHORTCUTS_DIR",
            help="Directory for shared server-side prompt shortcuts catalog SQLite store (defaults to ~/.local/share/rkllm/shortcuts).",
        ),
    ] = None,
    batches_max_gb: Annotated[
        float,
        typer.Option(
            envvar="RKLLM_BATCHES_MAX_GB",
            help="Maximum disk quota in GiB for server-side batch queues (default 128; e.g. 512 on NVMe).",
        ),
    ] = 128.0,
    batches_ttl_hours: Annotated[
        float,
        typer.Option(
            envvar="RKLLM_BATCHES_TTL_HOURS",
            help="Auto-cleanup retention TTL in hours for completed/failed/cancelled batches (default 72h).",
        ),
    ] = 72.0,
    batches_upload_ttl_hours: Annotated[
        float,
        typer.Option(
            help="Auto-cleanup TTL in hours for abandoned uploading batches (default 2h).",
        ),
    ] = 2.0,
    audio_model: Annotated[
        str | None,
        typer.Option(
            help="Optional RKNN audio encoder .rknn path for native RKLLM multimodal ASR (e.g. Gemma 4 / Qwen3-ASR).",
        ),
    ] = None,
    audio_core_num: Annotated[
        int,
        typer.Option(
            help="Number of RKNN NPU cores for the audio encoder (1, 2, or 3)."
        ),
    ] = 3,
    audio_keep_loaded: Annotated[
        bool,
        typer.Option(
            "--audio-keep-loaded/--no-audio-keep-loaded",
            help="Keep RKNN audio encoder loaded in RAM (use --no-audio-keep-loaded to load on demand).",
        ),
    ] = True,
    asr_backend: Annotated[
        str,
        typer.Option(
            envvar="RKLLM_ASR_BACKEND",
            help="ASR transcription backend: auto, parakeet, rkllm, command, or none.",
        ),
    ] = "auto",
    asr_model_dir: Annotated[
        str | None,
        typer.Option(
            envvar="RKLLM_ASR_MODEL_DIR",
            help="Path to Parakeet TDT 0.6B v3 sherpa-onnx model directory (encoder.int8.onnx, decoder.int8.onnx, joiner.int8.onnx, tokens.txt).",
        ),
    ] = None,
    asr_vad_model: Annotated[
        str | None,
        typer.Option(
            envvar="RKLLM_ASR_VAD_MODEL",
            help="Path to silero_vad.onnx for long-audio VAD chunking and /v1/audio/stream (auto-detected next to --asr-model-dir if omitted).",
        ),
    ] = None,
    asr_num_threads: Annotated[
        int,
        typer.Option(
            envvar="RKLLM_ASR_NUM_THREADS",
            help="CPU thread count for Parakeet sherpa-onnx recognizer (4 recommended on RK3588 Cortex-A76 cores).",
        ),
    ] = 4,
    asr_max_concurrent: Annotated[
        int,
        typer.Option(
            envvar="RKLLM_ASR_MAX_CONCURRENT",
            help="Maximum concurrent Parakeet CPU decode operations (1 recommended).",
        ),
    ] = 1,
    asr_max_upload_mb: Annotated[
        int,
        typer.Option(
            envvar="RKLLM_ASR_MAX_UPLOAD_MB",
            help="Maximum upload size in MiB for /v1/audio/transcriptions.",
        ),
    ] = 50,
    asr_max_duration_sec: Annotated[
        float,
        typer.Option(
            envvar="RKLLM_ASR_MAX_DURATION_SEC",
            help="Maximum audio duration in seconds accepted for transcription.",
        ),
    ] = 1800.0,
    asr_command: Annotated[
        str | None,
        typer.Option(
            envvar="RKLLM_ASR_COMMAND",
            help="External ASR CLI template (e.g. 'whisper-cli -m /models/ggml-base.bin -f {input_wav} -l {language} -nt').",
        ),
    ] = None,
    asr_model: Annotated[
        str | None,
        typer.Option(
            envvar="RKLLM_ASR_MODEL",
            help="Preferred RKLLM audio model ID (or label for external ASR backend).",
        ),
    ] = None,
    asr_timeout_seconds: Annotated[
        int,
        typer.Option(help="Timeout in seconds for external ASR commands."),
    ] = 600,
    tts_backend: Annotated[
        str,
        typer.Option(
            envvar="RKLLM_TTS_BACKEND",
            help="Text-to-speech backend: auto, phonon, or none.",
        ),
    ] = "auto",
    tts_model: Annotated[
        list[str] | None,
        typer.Option(
            "--tts-model",
            envvar="RKLLM_TTS_MODEL",
            help="Phonon TTS model mapping LANG=SOURCE (repeatable, e.g. 'en=hf://gradium/phonon-40m-en').",
        ),
    ] = None,
    tts_default_lang: Annotated[
        str,
        typer.Option(
            envvar="RKLLM_TTS_DEFAULT_LANG",
            help="Default Phonon TTS language key when auto-detection falls back.",
        ),
    ] = "auto",
    tts_quant: Annotated[
        str,
        typer.Option(
            envvar="RKLLM_TTS_QUANT",
            help="Phonon weight quantization: q8 or f16.",
        ),
    ] = "q8",
    tts_default_voice: Annotated[
        str | None,
        typer.Option(
            envvar="RKLLM_TTS_DEFAULT_VOICE",
            help="Optional default Phonon voice name (defaults to each model's built-in voice).",
        ),
    ] = None,
    tts_voice: Annotated[
        list[str] | None,
        typer.Option(
            "--tts-voice",
            help="Custom Phonon voice mapping NAME=PATH (repeatable, .safetensors files).",
        ),
    ] = None,
    tts_max_concurrent: Annotated[
        int,
        typer.Option(
            envvar="RKLLM_TTS_MAX_CONCURRENT",
            help="Maximum concurrent CPU TTS/radio synthesis operations.",
        ),
    ] = 1,
    tts_max_chars: Annotated[
        int,
        typer.Option(
            envvar="RKLLM_TTS_MAX_CHARS",
            help="Maximum text length per /v1/audio/speech request.",
        ),
    ] = 4096,
    preload_asr: Annotated[
        bool,
        typer.Option(
            "--preload-asr/--no-preload-asr",
            help="Preload CPU ASR model (Parakeet TDT) at server startup.",
        ),
    ] = True,
    preload_tts: Annotated[
        bool,
        typer.Option(
            "--preload-tts/--no-preload-tts",
            help="Preload CPU TTS models (Gradium Phonon) at server startup.",
        ),
    ] = True,
    offline: Annotated[
        bool,
        typer.Option(
            "--offline/--no-offline",
            envvar="RKLLM_OFFLINE",
            help="Enable air-gapped offline mode (disables HF Hub network, web_fetch, and Pyodide CDN pull-through).",
        ),
    ] = False,
    tls_cert: Annotated[
        str | None,
        typer.Option(
            envvar="RKLLM_TLS_CERT",
            help="Path to TLS certificate PEM file for HTTPS (unlocks mobile camera & Service Worker on LAN).",
        ),
    ] = None,
    tls_key: Annotated[
        str | None,
        typer.Option(
            envvar="RKLLM_TLS_KEY",
            help="Path to TLS private key PEM file for HTTPS.",
        ),
    ] = None,
    perf: Annotated[
        bool,
        typer.Option(
            "--perf/--no-perf",
            help="Log prefill/generation speed and memory stats to stderr after each request.",
        ),
    ] = False,
    log_level: Annotated[
        str,
        typer.Option(help="Uvicorn log level (critical, error, warning, info, debug)."),
    ] = "info",
    trace_file: Annotated[
        str | None,
        typer.Option(
            envvar="RKLLM_TRACE_FILE",
            help="Optional JSONL file path to log full request prompts, raw model outputs, sampling params, and stats for debugging.",
        ),
    ] = None,
):
    from click.core import ParameterSource
    from rkllm.chat import resolve_chat_template
    from rkllm.config import ConfigError
    from rkllm.config import discover_models_dir
    from rkllm.config import enable_hf_offline_env
    from rkllm.config import load_serve_config
    from rkllm.config import normalize_cors_headers
    from rkllm.config import normalize_cors_methods
    from rkllm.config import normalize_cors_origins
    from rkllm.config import validate_cors_settings
    from rkllm.server import create_app
    from rkllm.server import RKLLMServerEngine
    from rkllm.server import ServerConfig
    import copy
    import logging
    import uvicorn

    class _HealthAccessLogFilter(logging.Filter):
        def filter(self, record: logging.LogRecord) -> bool:
            # Suppress noisy 200 OK GET /health access log lines unless debug logging is active
            args = record.args
            if isinstance(args, tuple) and len(args) >= 5:
                method, path, status = args[1], args[2], args[4]
                if method == "GET" and path == "/health" and status == 200:
                    return False
            msg = record.getMessage()
            return not ('"GET /health ' in msg and msg.rstrip().endswith(" 200"))

    class _SensitiveQueryScrubFilter(logging.Filter):
        _SECRET_QS_RE = re.compile(r"((?:api_key|ticket)=)[^&\s]+", re.IGNORECASE)

        def filter(self, record: logging.LogRecord) -> bool:
            if isinstance(record.msg, str) and (
                "api_key=" in record.msg or "ticket=" in record.msg
            ):
                record.msg = self._SECRET_QS_RE.sub(r"\1<redacted>", record.msg)
            if isinstance(record.args, tuple) and record.args:
                record.args = tuple(
                    (
                        self._SECRET_QS_RE.sub(r"\1<redacted>", a)
                        if isinstance(a, str)
                        else a
                    )
                    for a in record.args
                )
            elif isinstance(record.args, dict) and record.args:
                record.args = {
                    k: (
                        self._SECRET_QS_RE.sub(r"\1<redacted>", v)
                        if isinstance(v, str)
                        else v
                    )
                    for k, v in record.args.items()
                }
            return True

    def _configure_server_logging(level_name: str) -> None:
        level = getattr(logging, level_name.upper(), logging.INFO)
        rkllm_logger = logging.getLogger("rkllm")
        rkllm_logger.setLevel(level)
        if not rkllm_logger.handlers:
            handler = logging.StreamHandler(sys.stderr)
            handler.setFormatter(
                logging.Formatter(
                    "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
                    datefmt="%Y-%m-%dT%H:%M:%S",
                )
            )
            rkllm_logger.addHandler(handler)
            rkllm_logger.propagate = False
        access_logger = logging.getLogger("uvicorn.access")
        if not any(
            isinstance(f, _SensitiveQueryScrubFilter) for f in access_logger.filters
        ):
            access_logger.addFilter(_SensitiveQueryScrubFilter())
        if level > logging.DEBUG:
            if not any(
                isinstance(f, _HealthAccessLogFilter) for f in access_logger.filters
            ):
                access_logger.addFilter(_HealthAccessLogFilter())

    def _build_uvicorn_log_config() -> dict[str, object]:
        log_cfg = copy.deepcopy(uvicorn.config.LOGGING_CONFIG)
        formatters = log_cfg.get("formatters", {})
        for key in ("default", "access"):
            if key in formatters:
                fmt = formatters[key].get("fmt", "%(levelprefix)s %(message)s")
                if "%(asctime)s" not in fmt:
                    formatters[key]["fmt"] = f"%(asctime)s {fmt}"
                formatters[key]["datefmt"] = "%Y-%m-%dT%H:%M:%S"
        return log_cfg

    def _from_cli(param_name: str) -> bool:
        return ctx.get_parameter_source(param_name) in (
            ParameterSource.COMMANDLINE,
            ParameterSource.ENVIRONMENT,
        )

    def _parse_trusted_proxies(values: list[str] | None) -> list[str]:
        out: list[str] = []
        for item in values or []:
            for part in str(item).split(","):
                cleaned = part.strip()
                if cleaned and cleaned not in out:
                    out.append(cleaned)
        return out

    def _parse_cors_origins_cli(values: list[str] | None) -> list[str] | None:
        if values is None:
            return None
        flat: list[str] = []
        for item in values:
            for part in str(item).split(","):
                cleaned = part.strip()
                if cleaned and cleaned.lower() != "none":
                    flat.append(cleaned)
        try:
            return normalize_cors_origins(flat)
        except ConfigError as exc:
            raise typer.BadParameter(str(exc)) from exc

    def _parse_cors_methods_cli(values: list[str] | None) -> list[str] | None:
        if values is None:
            return None
        try:
            return normalize_cors_methods([p for item in values for p in str(item).split(",")])
        except ConfigError as exc:
            raise typer.BadParameter(str(exc)) from exc

    def _parse_cors_headers_cli(values: list[str] | None) -> list[str] | None:
        if values is None:
            return None
        try:
            return normalize_cors_headers([p for item in values for p in str(item).split(",")])
        except ConfigError as exc:
            raise typer.BadParameter(str(exc)) from exc

    def _warn_insecure_config_perms(file_cfg_obj) -> None:
        if not (file_cfg_obj.api_key or file_cfg_obj.web_search_brave_api_key):
            return
        try:
            mode = file_cfg_obj.config_path.stat().st_mode
            if mode & 0o077:
                print(
                    f"[warn] Config file '{file_cfg_obj.config_path}' contains API secrets and is "
                    f"readable/writable by group or others (mode {oct(mode & 0o777)}); run chmod 600.",
                    file=sys.stderr,
                )
        except OSError:
            pass

    def _resolve_tls_files(cert_raw: str | None, key_raw: str | None) -> dict[str, str]:
        if not cert_raw and not key_raw:
            return {}
        if not cert_raw or not key_raw:
            raise typer.BadParameter(
                "Both --tls-cert and --tls-key must be provided together."
            )
        cert_path = Path(os.path.expanduser(cert_raw)).resolve()
        key_path = Path(os.path.expanduser(key_raw)).resolve()
        if not cert_path.is_file():
            raise typer.BadParameter(f"TLS certificate file not found: '{cert_path}'")
        if not key_path.is_file():
            raise typer.BadParameter(f"TLS private key file not found: '{key_path}'")
        return {"ssl_certfile": str(cert_path), "ssl_keyfile": str(key_path)}

    if config:
        try:
            file_cfg = load_serve_config(config)
        except ConfigError as exc:
            raise typer.BadParameter(str(exc)) from exc
        _warn_insecure_config_perms(file_cfg)

        eff_host = (
            host if (_from_cli("host") or file_cfg.host is None) else file_cfg.host
        )
        eff_port = (
            port if (_from_cli("port") or file_cfg.port is None) else file_cfg.port
        )
        eff_api_key = (
            api_key
            if (_from_cli("api_key") or file_cfg.api_key is None)
            else file_cfg.api_key
        )
        eff_trusted_proxies = (
            _parse_trusted_proxies(trusted_proxy)
            if (_from_cli("trusted_proxy") or not file_cfg.trusted_proxies)
            else list(file_cfg.trusted_proxies)
        )
        eff_cors_origins = (
            _parse_cors_origins_cli(cors_origin)
            if _from_cli("cors_origin")
            else (
                list(file_cfg.cors_origins)
                if file_cfg.cors_origins is not None
                else None
            )
        )
        eff_cors_allow_credentials = (
            cors_allow_credentials
            if (
                _from_cli("cors_allow_credentials")
                or file_cfg.cors_allow_credentials is None
            )
            else bool(file_cfg.cors_allow_credentials)
        )
        eff_cors_allow_methods = (
            _parse_cors_methods_cli(cors_allow_method)
            if _from_cli("cors_allow_method")
            else (
                list(file_cfg.cors_allow_methods)
                if file_cfg.cors_allow_methods is not None
                else None
            )
        )
        eff_cors_allow_headers = (
            _parse_cors_headers_cli(cors_allow_header)
            if _from_cli("cors_allow_header")
            else (
                list(file_cfg.cors_allow_headers)
                if file_cfg.cors_allow_headers is not None
                else None
            )
        )
        eff_cors_max_age = (
            max(0, int(cors_max_age))
            if (_from_cli("cors_max_age") or file_cfg.cors_max_age is None)
            else max(0, int(file_cfg.cors_max_age))
        )
        try:
            validate_cors_settings(
                eff_cors_origins, allow_credentials=eff_cors_allow_credentials
            )
        except ConfigError as exc:
            raise typer.BadParameter(str(exc)) from exc
        eff_trust_remote_code = (
            trust_remote_code
            if (_from_cli("trust_remote_code") or file_cfg.trust_remote_code is None)
            else bool(file_cfg.trust_remote_code)
        )
        eff_webui = (
            webui if (_from_cli("webui") or file_cfg.webui is None) else file_cfg.webui
        )
        eff_webui_dir = (
            webui_dir
            if (_from_cli("webui_dir") or file_cfg.webui_dir is None)
            else file_cfg.webui_dir
        )
        eff_webui_title = (
            webui_title
            if (_from_cli("webui_title") or file_cfg.webui_title is None)
            else file_cfg.webui_title
        )
        eff_web_fetch = (
            web_fetch
            if (_from_cli("web_fetch") or file_cfg.web_fetch is None)
            else file_cfg.web_fetch
        )
        eff_web_fetch_backend = (
            web_fetch_backend
            if (_from_cli("web_fetch_backend") or file_cfg.web_fetch_backend is None)
            else file_cfg.web_fetch_backend
        )
        eff_web_search = (
            web_search
            if (_from_cli("web_search") or file_cfg.web_search is None)
            else file_cfg.web_search
        )
        eff_web_search_backend = (
            web_search_backend
            if (_from_cli("web_search_backend") or file_cfg.web_search_backend is None)
            else file_cfg.web_search_backend
        )
        eff_web_search_searxng_url = (
            web_search_searxng_url
            if (
                _from_cli("web_search_searxng_url")
                or file_cfg.web_search_searxng_url is None
            )
            else file_cfg.web_search_searxng_url
        )
        eff_web_search_brave_api_key = (
            web_search_brave_api_key
            if (
                _from_cli("web_search_brave_api_key")
                or file_cfg.web_search_brave_api_key is None
            )
            else file_cfg.web_search_brave_api_key
        )
        from rkllm.web_fetch import normalize_web_fetch_backend
        from rkllm.web_fetch import normalize_web_search_backend
        from rkllm.web_fetch import normalize_web_search_browser_engines
        from rkllm.web_fetch import normalize_web_search_region
        from rkllm.web_fetch import WebFetchError

        try:
            eff_web_fetch_backend = normalize_web_fetch_backend(eff_web_fetch_backend)
            eff_web_search_backend = normalize_web_search_backend(
                eff_web_search_backend
            )
            eff_web_search_browser_engines = (
                normalize_web_search_browser_engines(web_search_browser_engines)
                if (
                    _from_cli("web_search_browser_engines")
                    or file_cfg.web_search_browser_engines is None
                )
                else file_cfg.web_search_browser_engines
            )
            raw_region = (
                web_search_region
                if (
                    _from_cli("web_search_region") or file_cfg.web_search_region is None
                )
                else file_cfg.web_search_region
            )
            eff_web_search_region = normalize_web_search_region(raw_region)
        except WebFetchError as exc:
            raise typer.BadParameter(exc.message) from exc
        eff_pdf_extract = (
            pdf_extract
            if (_from_cli("pdf_extract") or file_cfg.pdf_extract is None)
            else file_cfg.pdf_extract
        )
        eff_pyodide_cache = (
            pyodide_cache
            if (_from_cli("pyodide_cache") or file_cfg.pyodide_cache is None)
            else file_cfg.pyodide_cache
        )
        eff_pyodide_cache_dir = (
            pyodide_cache_dir
            if (_from_cli("pyodide_cache_dir") or file_cfg.pyodide_cache_dir is None)
            else file_cfg.pyodide_cache_dir
        )
        eff_pyodide_max_cache_mb = (
            pyodide_max_cache_mb
            if (
                _from_cli("pyodide_max_cache_mb")
                or file_cfg.pyodide_max_cache_mb is None
            )
            else file_cfg.pyodide_max_cache_mb
        )
        eff_server_pyodide = (
            server_pyodide
            if (_from_cli("server_pyodide") or file_cfg.server_pyodide is None)
            else file_cfg.server_pyodide
        )
        eff_chromium_idle_timeout_s = (
            chromium_idle_timeout_s
            if (
                _from_cli("chromium_idle_timeout_s")
                or file_cfg.chromium_idle_timeout_s is None
            )
            else file_cfg.chromium_idle_timeout_s
        )
        eff_auto_prompt_cache = (
            auto_prompt_cache
            if (_from_cli("auto_prompt_cache") or file_cfg.auto_prompt_cache is None)
            else file_cfg.auto_prompt_cache
        )
        eff_prompt_cache_dir = (
            prompt_cache_dir
            if (_from_cli("prompt_cache_dir") or file_cfg.prompt_cache_dir is None)
            else file_cfg.prompt_cache_dir
        )
        eff_prompt_cache_max_mb = (
            prompt_cache_max_mb
            if (
                _from_cli("prompt_cache_max_mb") or file_cfg.prompt_cache_max_mb is None
            )
            else file_cfg.prompt_cache_max_mb
        )
        eff_prompt_cache_min_chars = (
            prompt_cache_min_chars
            if (
                _from_cli("prompt_cache_min_chars")
                or file_cfg.prompt_cache_min_chars is None
            )
            else file_cfg.prompt_cache_min_chars
        )
        eff_jobs_dir = (
            jobs_dir
            if (_from_cli("jobs_dir") or file_cfg.jobs_dir is None)
            else file_cfg.jobs_dir
        )
        eff_jobs_max_count = (
            jobs_max_count
            if (_from_cli("jobs_max_count") or file_cfg.jobs_max_count is None)
            else file_cfg.jobs_max_count
        )
        eff_jobs_ttl_seconds = (
            jobs_ttl_seconds
            if (_from_cli("jobs_ttl_seconds") or file_cfg.jobs_ttl_seconds is None)
            else file_cfg.jobs_ttl_seconds
        )
        eff_max_queued_jobs = (
            max_queued_jobs
            if (_from_cli("max_queued_jobs") or file_cfg.max_queued_jobs is None)
            else file_cfg.max_queued_jobs
        )
        eff_batches_dir = (
            batches_dir
            if (_from_cli("batches_dir") or file_cfg.batches_dir is None)
            else file_cfg.batches_dir
        )
        eff_batches_max_gb = (
            batches_max_gb
            if (_from_cli("batches_max_gb") or file_cfg.batches_max_gb is None)
            else file_cfg.batches_max_gb
        )
        eff_batches_ttl_hours = (
            batches_ttl_hours
            if (_from_cli("batches_ttl_hours") or file_cfg.batches_ttl_hours is None)
            else file_cfg.batches_ttl_hours
        )
        eff_batches_upload_ttl_hours = (
            batches_upload_ttl_hours
            if (
                _from_cli("batches_upload_ttl_hours")
                or file_cfg.batches_upload_ttl_hours is None
            )
            else file_cfg.batches_upload_ttl_hours
        )
        eff_bookmarks_dir = (
            bookmarks_dir
            if (_from_cli("bookmarks_dir") or file_cfg.bookmarks_dir is None)
            else file_cfg.bookmarks_dir
        )
        eff_shortcuts_dir = (
            shortcuts_dir
            if (_from_cli("shortcuts_dir") or file_cfg.shortcuts_dir is None)
            else file_cfg.shortcuts_dir
        )
        eff_asr_backend = (
            asr_backend
            if (_from_cli("asr_backend") or file_cfg.asr_backend is None)
            else file_cfg.asr_backend
        )
        eff_asr_model_dir = (
            asr_model_dir
            if (_from_cli("asr_model_dir") or file_cfg.asr_model_dir is None)
            else file_cfg.asr_model_dir
        )
        eff_asr_vad_model = (
            asr_vad_model
            if (_from_cli("asr_vad_model") or file_cfg.asr_vad_model is None)
            else file_cfg.asr_vad_model
        )
        eff_asr_num_threads = (
            asr_num_threads
            if (_from_cli("asr_num_threads") or file_cfg.asr_num_threads is None)
            else file_cfg.asr_num_threads
        )
        eff_asr_max_concurrent = (
            asr_max_concurrent
            if (_from_cli("asr_max_concurrent") or file_cfg.asr_max_concurrent is None)
            else file_cfg.asr_max_concurrent
        )
        eff_asr_max_upload_mb = (
            asr_max_upload_mb
            if (_from_cli("asr_max_upload_mb") or file_cfg.asr_max_upload_mb is None)
            else file_cfg.asr_max_upload_mb
        )
        eff_asr_max_duration_sec = (
            asr_max_duration_sec
            if (
                _from_cli("asr_max_duration_sec")
                or file_cfg.asr_max_duration_sec is None
            )
            else file_cfg.asr_max_duration_sec
        )
        eff_asr_command = (
            asr_command
            if (_from_cli("asr_command") or file_cfg.asr_command is None)
            else file_cfg.asr_command
        )
        eff_asr_model = (
            asr_model
            if (_from_cli("asr_model") or file_cfg.asr_model is None)
            else file_cfg.asr_model
        )
        eff_asr_timeout_seconds = (
            asr_timeout_seconds
            if (
                _from_cli("asr_timeout_seconds") or file_cfg.asr_timeout_seconds is None
            )
            else file_cfg.asr_timeout_seconds
        )
        eff_tts_backend = (
            tts_backend
            if (_from_cli("tts_backend") or file_cfg.tts_backend is None)
            else file_cfg.tts_backend
        )
        eff_tts_models = dict(file_cfg.tts_models)
        eff_tts_models.update(
            _parse_kv_mappings(
                tts_model, option_name="--tts-model", lowercase_keys=True
            )
        )
        eff_tts_default_lang = (
            tts_default_lang
            if (_from_cli("tts_default_lang") or file_cfg.tts_default_lang is None)
            else file_cfg.tts_default_lang
        )
        eff_tts_quant = (
            tts_quant
            if (_from_cli("tts_quant") or file_cfg.tts_quant is None)
            else file_cfg.tts_quant
        )
        eff_tts_default_voice = (
            tts_default_voice
            if (_from_cli("tts_default_voice") or file_cfg.tts_default_voice is None)
            else file_cfg.tts_default_voice
        )
        eff_tts_voices = dict(file_cfg.tts_voices)
        eff_tts_voices.update(
            _parse_kv_mappings(
                tts_voice, option_name="--tts-voice", lowercase_keys=False
            )
        )
        eff_tts_max_concurrent = (
            tts_max_concurrent
            if (_from_cli("tts_max_concurrent") or file_cfg.tts_max_concurrent is None)
            else file_cfg.tts_max_concurrent
        )
        eff_tts_max_chars = (
            tts_max_chars
            if (_from_cli("tts_max_chars") or file_cfg.tts_max_chars is None)
            else file_cfg.tts_max_chars
        )
        eff_offline = (
            offline
            if (_from_cli("offline") or file_cfg.offline is None)
            else file_cfg.offline
        )
        if eff_offline:
            enable_hf_offline_env()
            eff_web_fetch = False
            eff_web_search = False
        eff_tls_cert = (
            tls_cert
            if (_from_cli("tls_cert") or file_cfg.tls_cert is None)
            else file_cfg.tls_cert
        )
        eff_tls_key = (
            tls_key
            if (_from_cli("tls_key") or file_cfg.tls_key is None)
            else file_cfg.tls_key
        )
        ssl_kwargs = _resolve_tls_files(eff_tls_cert, eff_tls_key)
        eff_perf = (
            perf if (_from_cli("perf") or file_cfg.perf is None) else file_cfg.perf
        )
        eff_log_level = (
            log_level
            if (_from_cli("log_level") or file_cfg.log_level is None)
            else file_cfg.log_level
        )
        eff_trace_file = (
            trace_file
            if (_from_cli("trace_file") or file_cfg.trace_file is None)
            else file_cfg.trace_file
        )
        eff_vision_batch_max_mb = (
            vision_batch_max_mb
            if (
                _from_cli("vision_batch_max_mb") or file_cfg.vision_batch_max_mb is None
            )
            else file_cfg.vision_batch_max_mb
        )
        cli_vision_models: list[str] = []
        if vision_model:
            for item in vision_model:
                for part in str(item).split(","):
                    cleaned = part.strip()
                    if cleaned:
                        cli_vision_models.append(cleaned)
        if _from_cli("vision_model") and cli_vision_models:
            for prof in file_cfg.models.values():
                prof.vision_model_paths = list(cli_vision_models)
                prof.vision_model_path = cli_vision_models[0]
                prof.vision_separated = True
        if _from_cli("vision_mode"):
            from rkllm.config import normalize_vision_mode

            norm_mode = normalize_vision_mode(vision_mode)
            for prof in file_cfg.models.values():
                prof.vision_mode = norm_mode
        if _from_cli("vision_core_num"):
            for prof in file_cfg.models.values():
                prof.vision_core_num = vision_core_num
        if _from_cli("vision_keep_loaded"):
            for prof in file_cfg.models.values():
                prof.vision_keep_loaded = vision_keep_loaded
        if _from_cli("vision_preload") and vision_preload is not None:
            for prof in file_cfg.models.values():
                prof.vision_preload = vision_preload
        eff_memory_reserve_mb = (
            memory_reserve_mb
            if (_from_cli("memory_reserve_mb") or file_cfg.memory_reserve_mb is None)
            else file_cfg.memory_reserve_mb
        )
        eff_resident_models = (
            resident_models
            if (_from_cli("resident_models") or file_cfg.resident_models is None)
            else file_cfg.resident_models
        )
        try:
            from rkllm.config import normalize_resident_models

            res_mode, res_cap = normalize_resident_models(eff_resident_models)
            eff_resident_models = (
                "single"
                if res_mode == "single"
                else ("auto" if res_cap == 0 else str(res_cap))
            )
        except ConfigError as exc:
            raise typer.BadParameter(str(exc)) from exc
        eff_preload_asr = (
            preload_asr
            if (_from_cli("preload_asr") or file_cfg.preload_asr is None)
            else file_cfg.preload_asr
        )
        eff_preload_tts = (
            preload_tts
            if (_from_cli("preload_tts") or file_cfg.preload_tts is None)
            else file_cfg.preload_tts
        )
        _configure_server_logging(eff_log_level)

        selected_name = model_name or model or file_cfg.default_model
        assert selected_name is not None
        if selected_name not in file_cfg.models:
            raise typer.BadParameter(
                f"Model '{selected_name}' not found in '{config}'. "
                f"Available: {', '.join(file_cfg.models.keys())}"
            )
        selected_profile = file_cfg.models[selected_name]
        server_cfg = ServerConfig(
            model_path=selected_profile.model_path,
            model_name=selected_name,
            bind_host=eff_host,
            chat_template=selected_profile.chat_template,
            tokenizer=selected_profile.tokenizer,
            max_context_len=selected_profile.max_context_len,
            max_new_tokens=selected_profile.max_new_tokens,
            top_k=selected_profile.top_k,
            top_p=selected_profile.top_p,
            temperature=selected_profile.temperature,
            repeat_penalty=selected_profile.repeat_penalty,
            frequency_penalty=selected_profile.frequency_penalty,
            presence_penalty=selected_profile.presence_penalty,
            thinking_top_k=selected_profile.thinking_top_k,
            thinking_top_p=selected_profile.thinking_top_p,
            thinking_temperature=selected_profile.thinking_temperature,
            thinking_presence_penalty=selected_profile.thinking_presence_penalty,
            embed_flash=selected_profile.embed_flash,
            enabled_cpus_order=selected_profile.enabled_cpus_order,
            enable_thinking=selected_profile.enable_thinking,
            prefix_cache=selected_profile.prefix_cache,
            checkpoint=selected_profile.checkpoint,
            checkpoint_start_pos=selected_profile.checkpoint_start_pos,
            checkpoint_interval=selected_profile.checkpoint_interval,
            checkpoint_max_count=selected_profile.checkpoint_max_count,
            checkpoint_tail_overwrite=selected_profile.checkpoint_tail_overwrite,
            lora_model_path=selected_profile.lora_model_path,
            prompt_cache_path=selected_profile.prompt_cache_path,
            auto_prompt_cache=eff_auto_prompt_cache,
            prompt_cache_dir=eff_prompt_cache_dir,
            prompt_cache_max_mb=eff_prompt_cache_max_mb,
            prompt_cache_min_chars=eff_prompt_cache_min_chars,
            vision_model_path=selected_profile.vision_model_path,
            vision_model_paths=list(selected_profile.vision_model_paths),
            vision_model_specs=list(selected_profile.vision_model_specs),
            vision_mode=selected_profile.vision_mode,
            vision_core_num=selected_profile.vision_core_num,
            vision_keep_loaded=selected_profile.vision_keep_loaded,
            vision_preload=selected_profile.vision_preload,
            vision_separated=selected_profile.vision_separated,
            vision_batch_max_mb=eff_vision_batch_max_mb,
            audio_model_path=selected_profile.audio_model_path,
            audio_core_num=selected_profile.audio_core_num,
            audio_keep_loaded=selected_profile.audio_keep_loaded,
            keep_loaded=selected_profile.keep_loaded,
            estimated_mem_mb=selected_profile.estimated_mem_mb,
            memory_reserve_mb=max(0, int(eff_memory_reserve_mb)),
            resident_models=eff_resident_models,
            preload_models=list(file_cfg.preload_models),
            preload_asr=eff_preload_asr,
            preload_tts=eff_preload_tts,
            interactive=selected_profile.interactive,
            base_domain_id=selected_profile.base_domain_id,
            image_start=selected_profile.image_start,
            image_end=selected_profile.image_end,
            image_content=selected_profile.image_content,
            audio_start=selected_profile.audio_start,
            audio_end=selected_profile.audio_end,
            audio_content=selected_profile.audio_content,
            asr_backend=eff_asr_backend,
            asr_model_dir=eff_asr_model_dir,
            asr_vad_model=eff_asr_vad_model,
            asr_num_threads=eff_asr_num_threads,
            asr_max_concurrent=eff_asr_max_concurrent,
            asr_max_upload_mb=eff_asr_max_upload_mb,
            asr_max_duration_sec=eff_asr_max_duration_sec,
            asr_command=eff_asr_command,
            asr_model=eff_asr_model,
            asr_timeout_seconds=eff_asr_timeout_seconds,
            tts_backend=eff_tts_backend,
            tts_models=eff_tts_models,
            tts_default_lang=eff_tts_default_lang,
            tts_quant=eff_tts_quant,
            tts_default_voice=eff_tts_default_voice,
            tts_voices=eff_tts_voices,
            tts_max_concurrent=eff_tts_max_concurrent,
            tts_max_chars=eff_tts_max_chars,
            api_key=eff_api_key,
            trusted_proxies=eff_trusted_proxies,
            trust_remote_code=eff_trust_remote_code
            or selected_profile.trust_remote_code,
            cors_origins=eff_cors_origins,
            cors_allow_credentials=eff_cors_allow_credentials,
            cors_allow_methods=eff_cors_allow_methods,
            cors_allow_headers=eff_cors_allow_headers,
            cors_max_age=eff_cors_max_age,
            webui_dir=eff_webui_dir if eff_webui else None,
            webui_title=eff_webui_title,
            enable_web_fetch=eff_web_fetch,
            web_fetch_backend=eff_web_fetch_backend,
            enable_web_search=eff_web_search,
            web_search_backend=eff_web_search_backend,
            web_search_browser_engines=eff_web_search_browser_engines,
            web_search_region=eff_web_search_region,
            web_search_searxng_url=eff_web_search_searxng_url,
            web_search_brave_api_key=eff_web_search_brave_api_key,
            enable_pdf_extract=eff_pdf_extract,
            enable_pyodide_cache=eff_pyodide_cache,
            pyodide_cache_dir=eff_pyodide_cache_dir,
            pyodide_max_cache_mb=eff_pyodide_max_cache_mb,
            enable_server_pyodide=eff_server_pyodide,
            chromium_idle_timeout_s=eff_chromium_idle_timeout_s,
            jobs_dir=eff_jobs_dir,
            jobs_max_count=eff_jobs_max_count,
            jobs_ttl_seconds=eff_jobs_ttl_seconds,
            max_queued_jobs=eff_max_queued_jobs,
            batches_dir=eff_batches_dir,
            batches_max_gb=eff_batches_max_gb,
            batches_ttl_hours=eff_batches_ttl_hours,
            batches_upload_ttl_hours=eff_batches_upload_ttl_hours,
            bookmarks_dir=eff_bookmarks_dir,
            shortcuts_dir=eff_shortcuts_dir,
            offline=eff_offline,
            show_perf=eff_perf,
            trace_file=eff_trace_file,
            models=file_cfg.models,
        )
        engine = RKLLMServerEngine(server_cfg)
        app = create_app(engine)
        uvicorn.run(
            app,
            host=eff_host,
            port=eff_port,
            log_level=eff_log_level,
            log_config=_build_uvicorn_log_config(),
            proxy_headers=False,
            **ssl_kwargs,
        )
        return

    if offline:
        enable_hf_offline_env()

    from rkllm.web_fetch import normalize_web_fetch_backend
    from rkllm.web_fetch import normalize_web_search_backend
    from rkllm.web_fetch import normalize_web_search_browser_engines
    from rkllm.web_fetch import normalize_web_search_region
    from rkllm.web_fetch import WebFetchError

    try:
        eff_cli_web_fetch_backend = normalize_web_fetch_backend(web_fetch_backend)
        eff_cli_web_search_backend = normalize_web_search_backend(web_search_backend)
        eff_cli_web_search_browser_engines = normalize_web_search_browser_engines(
            web_search_browser_engines
        )
        eff_cli_web_search_region = normalize_web_search_region(web_search_region)
    except WebFetchError as exc:
        raise typer.BadParameter(exc.message) from exc

    cli_vision_models: list[str] = []
    if vision_model:
        for item in vision_model:
            for part in str(item).split(","):
                cleaned = part.strip()
                if cleaned:
                    cli_vision_models.append(cleaned)

    from rkllm.config import normalize_resident_models
    from rkllm.config import normalize_vision_mode

    try:
        eff_cli_vision_mode = normalize_vision_mode(vision_mode)
        res_mode, res_cap = normalize_resident_models(resident_models)
        eff_cli_resident_models = (
            "single"
            if res_mode == "single"
            else ("auto" if res_cap == 0 else str(res_cap))
        )
    except ConfigError as exc:
        raise typer.BadParameter(str(exc)) from exc

    cli_tts_models = _parse_kv_mappings(
        tts_model, option_name="--tts-model", lowercase_keys=True
    )
    cli_tts_voices = _parse_kv_mappings(
        tts_voice, option_name="--tts-voice", lowercase_keys=False
    )
    cli_cors_origins = _parse_cors_origins_cli(cors_origin)
    cli_cors_methods = _parse_cors_methods_cli(cors_allow_method)
    cli_cors_headers = _parse_cors_headers_cli(cors_allow_header)
    cli_cors_max_age = max(0, int(cors_max_age))
    try:
        validate_cors_settings(
            cli_cors_origins, allow_credentials=bool(cors_allow_credentials)
        )
    except ConfigError as exc:
        raise typer.BadParameter(str(exc)) from exc

    if not model and models_dir:
        try:
            discovered = discover_models_dir(models_dir)
        except ConfigError as exc:
            raise typer.BadParameter(str(exc)) from exc
        selected_name = model_name or next(iter(discovered.keys()))
        if selected_name not in discovered:
            raise typer.BadParameter(
                f"Model '{selected_name}' not found in '{models_dir}'. "
                f"Available: {', '.join(discovered.keys())}"
            )
        selected_profile = discovered[selected_name]
        enabled_cpus_order = parse_cpu_order(cpu_order)
        server_cfg = ServerConfig(
            model_path=selected_profile.model_path,
            model_name=selected_name,
            bind_host=host,
            chat_template=chat_template,
            tokenizer=tokenizer,
            max_context_len=max_context_len,
            max_new_tokens=max_new_tokens,
            top_k=top_k,
            top_p=top_p,
            temperature=temperature,
            repeat_penalty=repeat_penalty,
            frequency_penalty=frequency_penalty,
            presence_penalty=presence_penalty,
            thinking_top_k=thinking_top_k,
            thinking_top_p=thinking_top_p,
            thinking_temperature=thinking_temperature,
            thinking_presence_penalty=thinking_presence_penalty,
            embed_flash=1 if embed_flash else 0,
            enabled_cpus_order=enabled_cpus_order,
            enable_thinking=thinking,
            prefix_cache=prefix_cache,
            checkpoint=checkpoint,
            checkpoint_start_pos=checkpoint_start_pos,
            checkpoint_interval=checkpoint_interval,
            checkpoint_max_count=checkpoint_max_count,
            checkpoint_tail_overwrite=checkpoint_tail_overwrite,
            lora_model_path=lora_model_path,
            prompt_cache_path=prompt_cache_path,
            auto_prompt_cache=auto_prompt_cache,
            prompt_cache_dir=prompt_cache_dir,
            prompt_cache_max_mb=prompt_cache_max_mb,
            prompt_cache_min_chars=prompt_cache_min_chars,
            vision_model_path=(
                cli_vision_models[0]
                if cli_vision_models
                else selected_profile.vision_model_path
            ),
            vision_model_paths=(
                cli_vision_models
                if cli_vision_models
                else list(selected_profile.vision_model_paths)
            ),
            vision_mode=eff_cli_vision_mode,
            vision_core_num=vision_core_num,
            vision_keep_loaded=vision_keep_loaded,
            vision_preload=vision_preload,
            vision_separated=bool(cli_vision_models),
            vision_batch_max_mb=vision_batch_max_mb,
            audio_model_path=audio_model,
            audio_core_num=audio_core_num,
            audio_keep_loaded=audio_keep_loaded,
            memory_reserve_mb=max(0, int(memory_reserve_mb)),
            resident_models=eff_cli_resident_models,
            preload_asr=preload_asr,
            preload_tts=preload_tts,
            asr_backend=asr_backend,
            asr_model_dir=asr_model_dir,
            asr_vad_model=asr_vad_model,
            asr_num_threads=asr_num_threads,
            asr_max_concurrent=asr_max_concurrent,
            asr_max_upload_mb=asr_max_upload_mb,
            asr_max_duration_sec=asr_max_duration_sec,
            asr_command=asr_command,
            asr_model=asr_model,
            asr_timeout_seconds=asr_timeout_seconds,
            tts_backend=tts_backend,
            tts_models=cli_tts_models,
            tts_default_lang=tts_default_lang,
            tts_quant=tts_quant,
            tts_default_voice=tts_default_voice,
            tts_voices=cli_tts_voices,
            tts_max_concurrent=tts_max_concurrent,
            tts_max_chars=tts_max_chars,
            image_start=image_start,
            image_end=image_end,
            image_content=image_content,
            api_key=api_key,
            trusted_proxies=_parse_trusted_proxies(trusted_proxy),
            trust_remote_code=trust_remote_code,
            cors_origins=cli_cors_origins,
            cors_allow_credentials=cors_allow_credentials,
            cors_allow_methods=cli_cors_methods,
            cors_allow_headers=cli_cors_headers,
            cors_max_age=cli_cors_max_age,
            webui_dir=webui_dir if webui else None,
            webui_title=webui_title,
            enable_web_fetch=False if offline else web_fetch,
            web_fetch_backend=eff_cli_web_fetch_backend,
            enable_web_search=False if offline else web_search,
            web_search_backend=eff_cli_web_search_backend,
            web_search_browser_engines=eff_cli_web_search_browser_engines,
            web_search_region=eff_cli_web_search_region,
            web_search_searxng_url=web_search_searxng_url,
            web_search_brave_api_key=web_search_brave_api_key,
            enable_pdf_extract=pdf_extract,
            enable_pyodide_cache=pyodide_cache,
            pyodide_cache_dir=pyodide_cache_dir,
            pyodide_max_cache_mb=pyodide_max_cache_mb,
            enable_server_pyodide=server_pyodide,
            chromium_idle_timeout_s=chromium_idle_timeout_s,
            jobs_dir=jobs_dir,
            jobs_max_count=jobs_max_count,
            jobs_ttl_seconds=jobs_ttl_seconds,
            max_queued_jobs=max_queued_jobs,
            batches_dir=batches_dir,
            batches_max_gb=batches_max_gb,
            batches_ttl_hours=batches_ttl_hours,
            batches_upload_ttl_hours=batches_upload_ttl_hours,
            bookmarks_dir=bookmarks_dir,
            shortcuts_dir=shortcuts_dir,
            offline=offline,
            show_perf=perf,
            trace_file=trace_file,
            models=discovered,
        )
        _configure_server_logging(log_level)
        ssl_kwargs = _resolve_tls_files(tls_cert, tls_key)
        engine = RKLLMServerEngine(server_cfg)
        app = create_app(engine)
        uvicorn.run(
            app,
            host=host,
            port=port,
            log_level=log_level,
            log_config=_build_uvicorn_log_config(),
            proxy_headers=False,
            **ssl_kwargs,
        )
        return

    if not model:
        raise typer.BadParameter(
            "Provide a MODEL path/repo, --models-dir, or pass --config <rkllm.toml>."
        )

    enabled_cpus_order = parse_cpu_order(cpu_order)
    model_path, is_local = resolve_model_path(
        model, model_file=model_file, offline=offline
    )
    advertised_name = model_name or derive_model_name(model, model_path, is_local)

    try:
        resolve_chat_template(
            chat_template,
            advertised_name,
            has_hf_tokenizer=(tokenizer is not None),
        )
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc

    server_cfg = ServerConfig(
        model_path=model_path,
        model_name=advertised_name,
        bind_host=host,
        chat_template=chat_template,
        tokenizer=tokenizer,
        max_context_len=max_context_len,
        max_new_tokens=max_new_tokens,
        top_k=top_k,
        top_p=top_p,
        temperature=temperature,
        repeat_penalty=repeat_penalty,
        frequency_penalty=frequency_penalty,
        presence_penalty=presence_penalty,
        thinking_top_k=thinking_top_k,
        thinking_top_p=thinking_top_p,
        thinking_temperature=thinking_temperature,
        thinking_presence_penalty=thinking_presence_penalty,
        embed_flash=1 if embed_flash else 0,
        enabled_cpus_order=enabled_cpus_order,
        enable_thinking=thinking,
        prefix_cache=prefix_cache,
        checkpoint=checkpoint,
        checkpoint_start_pos=checkpoint_start_pos,
        checkpoint_interval=checkpoint_interval,
        checkpoint_max_count=checkpoint_max_count,
        checkpoint_tail_overwrite=checkpoint_tail_overwrite,
        lora_model_path=lora_model_path,
        prompt_cache_path=prompt_cache_path,
        auto_prompt_cache=auto_prompt_cache,
        prompt_cache_dir=prompt_cache_dir,
        prompt_cache_max_mb=prompt_cache_max_mb,
        prompt_cache_min_chars=prompt_cache_min_chars,
        vision_model_path=cli_vision_models[0] if cli_vision_models else None,
        vision_model_paths=cli_vision_models,
        vision_mode=eff_cli_vision_mode,
        vision_core_num=vision_core_num,
        vision_keep_loaded=vision_keep_loaded,
        vision_preload=vision_preload,
        vision_separated=bool(cli_vision_models),
        vision_batch_max_mb=vision_batch_max_mb,
        audio_model_path=audio_model,
        audio_core_num=audio_core_num,
        audio_keep_loaded=audio_keep_loaded,
        memory_reserve_mb=max(0, int(memory_reserve_mb)),
        resident_models=eff_cli_resident_models,
        preload_asr=preload_asr,
        preload_tts=preload_tts,
        asr_backend=asr_backend,
        asr_model_dir=asr_model_dir,
        asr_vad_model=asr_vad_model,
        asr_num_threads=asr_num_threads,
        asr_max_concurrent=asr_max_concurrent,
        asr_max_upload_mb=asr_max_upload_mb,
        asr_max_duration_sec=asr_max_duration_sec,
        asr_command=asr_command,
        asr_model=asr_model,
        asr_timeout_seconds=asr_timeout_seconds,
        tts_backend=tts_backend,
        tts_models=cli_tts_models,
        tts_default_lang=tts_default_lang,
        tts_quant=tts_quant,
        tts_default_voice=tts_default_voice,
        tts_voices=cli_tts_voices,
        tts_max_concurrent=tts_max_concurrent,
        tts_max_chars=tts_max_chars,
        image_start=image_start,
        image_end=image_end,
        image_content=image_content,
        api_key=api_key,
        trusted_proxies=_parse_trusted_proxies(trusted_proxy),
        cors_origins=cli_cors_origins,
        cors_allow_credentials=cors_allow_credentials,
        cors_allow_methods=cli_cors_methods,
        cors_allow_headers=cli_cors_headers,
        cors_max_age=cli_cors_max_age,
        webui_dir=webui_dir if webui else None,
        webui_title=webui_title,
        enable_web_fetch=False if offline else web_fetch,
        web_fetch_backend=eff_cli_web_fetch_backend,
        enable_web_search=False if offline else web_search,
        web_search_backend=eff_cli_web_search_backend,
        web_search_browser_engines=eff_cli_web_search_browser_engines,
        web_search_region=eff_cli_web_search_region,
        web_search_searxng_url=web_search_searxng_url,
        web_search_brave_api_key=web_search_brave_api_key,
        enable_pdf_extract=pdf_extract,
        enable_pyodide_cache=pyodide_cache,
        pyodide_cache_dir=pyodide_cache_dir,
        pyodide_max_cache_mb=pyodide_max_cache_mb,
        enable_server_pyodide=server_pyodide,
        chromium_idle_timeout_s=chromium_idle_timeout_s,
        jobs_dir=jobs_dir,
        jobs_max_count=jobs_max_count,
        jobs_ttl_seconds=jobs_ttl_seconds,
        max_queued_jobs=max_queued_jobs,
        batches_dir=batches_dir,
        batches_max_gb=batches_max_gb,
        batches_ttl_hours=batches_ttl_hours,
        batches_upload_ttl_hours=batches_upload_ttl_hours,
        bookmarks_dir=bookmarks_dir,
        shortcuts_dir=shortcuts_dir,
        offline=offline,
        show_perf=perf,
        trace_file=trace_file,
    )
    _configure_server_logging(log_level)
    ssl_kwargs = _resolve_tls_files(tls_cert, tls_key)
    engine = RKLLMServerEngine(server_cfg)
    app = create_app(engine)
    uvicorn.run(
        app,
        host=host,
        port=port,
        log_level=log_level,
        log_config=_build_uvicorn_log_config(),
        proxy_headers=False,
        **ssl_kwargs,
    )


@cli.command(name="top")
def top(
    interval: Annotated[
        float,
        typer.Option(
            "-n",
            "--interval",
            help="Refresh interval in seconds.",
        ),
    ] = 1.0,
    url: Annotated[
        str | None,
        typer.Option(
            help="RKLLM server /health URL to poll (pass empty string to disable).",
        ),
    ] = "http://127.0.0.1:8080/health",
    health_interval: Annotated[
        float,
        typer.Option(
            help="Minimum seconds between /health HTTP polls when idle (speeds up to --interval while busy; default 5.0s).",
        ),
    ] = 5.0,
    once: Annotated[
        bool,
        typer.Option(
            "--once",
            help="Print a single snapshot and exit.",
        ),
    ] = False,
):
    """Live auto-refreshing dashboard for Mind2 / RK3588 RAM, NPU, thermals, and RKLLM status."""
    from rkllm.monitor import run_monitor

    run_monitor(
        interval=interval,
        health_url=url if (url and url.strip()) else None,
        health_interval=health_interval,
        once=once,
    )


cache_cli = typer.Typer(
    help="Build, inspect, and manage RKLLM disk prompt caches.",
    no_args_is_help=True,
)
cli.add_typer(cache_cli, name="cache")


def _fmt_cache_bytes(num_bytes: int) -> str:
    if num_bytes >= 1024 * 1024 * 1024:
        return f"{num_bytes / (1024 * 1024 * 1024):.2f} GiB"
    if num_bytes >= 1024 * 1024:
        return f"{num_bytes / (1024 * 1024):.1f} MiB"
    if num_bytes >= 1024:
        return f"{num_bytes / 1024:.1f} KiB"
    return f"{num_bytes} B"


def build_prompt_cache_file(
    *,
    model_path: str,
    model_name: str,
    chat_template: str = "auto",
    tokenizer: str | None = None,
    max_context_len: int = 8192,
    embed_flash: int = 1,
    enabled_cpus_order: list[int] | None = None,
    enable_thinking: bool = False,
    lora_model_path: str | None = None,
    prompt: str | None = None,
    system: str | None = None,
    messages: list[dict] | None = None,
    tools: list[dict] | None = None,
    add_generation_prompt: bool = False,
    output_path: str | None = None,
    cache_dir: str | None = None,
    max_cache_mb: int = 1024,
    label: str | None = None,
    prompt_cache_key: str | None = None,
    pinned: bool = True,
    offline: bool = False,
    trust_remote_code: bool = False,
    rkllm_lib=None,
) -> dict:
    """Prefill a prompt prefix with RKLLM and write a standalone or managed `.bin` cache."""
    from rkllm.chat import prepare_prompt_prefix
    from rkllm.chat import resolve_chat_template
    from rkllm.config import enable_hf_offline_env
    from rkllm.prompt_cache import compute_model_cache_key
    from rkllm.prompt_cache import PromptCacheManager

    hf_tokenizer = None
    if tokenizer:
        if offline:
            enable_hf_offline_env()
        from transformers import AutoTokenizer

        hf_tokenizer = AutoTokenizer.from_pretrained(
            tokenizer, trust_remote_code=trust_remote_code, local_files_only=offline
        )

    model_hint = f"{model_name} {model_path}"
    resolved_tpl = resolve_chat_template(
        chat_template,
        model_hint,
        has_hf_tokenizer=(hf_tokenizer is not None),
    )
    prepared = prepare_prompt_prefix(
        prompt=prompt,
        system=system,
        messages=messages,
        template=resolved_tpl,
        model_name=model_hint,
        enable_thinking=enable_thinking,
        tools=tools,
        hf_tokenizer=hf_tokenizer,
        add_generation_prompt=add_generation_prompt,
    )

    manager: PromptCacheManager | None = None
    if output_path:
        final_out = Path(os.path.expanduser(output_path)).resolve()
        final_out.parent.mkdir(parents=True, exist_ok=True)
        temp_path = final_out.parent / f".{final_out.name}.{os.getpid()}.tmp"
    else:
        if not isinstance(prepared.prompt_or_tokens, str):
            raise ValueError(
                "Managed cache entries require a string chat template (use --output for pre-tokenized HF prompts)."
            )
        manager = PromptCacheManager(
            cache_dir=cache_dir,
            max_cache_bytes=max(1, max_cache_mb) * 1024 * 1024,
        )
        temp_path = manager.make_temp_save_path()
        if temp_path is None:
            raise RuntimeError(
                f"Prompt cache directory '{manager.cache_dir}' is not writable."
            )
        final_out = None

    prefill_tokens = 0
    prefill_time_ms = 0.0
    sampled_tokens = 0
    run_error: str | None = None

    def on_result(result, userdata, state) -> int:
        nonlocal prefill_tokens, prefill_time_ms, sampled_tokens, run_error
        if state == LLMCallState.RKLLM_RUN_ERROR:
            run_error = "RKLLM prompt-cache prefill failed"
            return 0
        if state == LLMCallState.RKLLM_RUN_FINISH and bool(result):
            perf = result.contents.perf
            prefill_tokens = int(perf.prefill_tokens)
            prefill_time_ms = float(perf.prefill_time_ms)
            return 0
        if state in (
            LLMCallState.RKLLM_RUN_NORMAL,
            LLMCallState.RKLLM_RUN_WAITING,
        ) and bool(result):
            if result.contents.token_id >= 0:
                sampled_tokens += 1
        return 0

    with RKLLM(
        model_path,
        lora_model_path=lora_model_path,
        callback=LLMResultCallback(on_result),
        max_context_len=max_context_len,
        max_new_tokens=1,
        embed_flash=embed_flash,
        enabled_cpus_order=enabled_cpus_order,
        rkllm_lib=rkllm_lib,
    ) as rkllm_model:
        if resolved_tpl in ("chatml", "gemma4"):
            rkllm_model.set_chat_template("", "", "")
        tools_configured = False
        try:
            if prepared.runtime_tools_json is not None:
                rkllm_model.set_function_tools(
                    prepared.system_prompt,
                    prepared.runtime_tools_json,
                    "tool_response",
                )
                tools_configured = True
            rkllm_model.run(
                prepared.prompt_or_tokens,
                role=prepared.role,
                enable_thinking=enable_thinking,
                keep_history=False,
                max_new_tokens=1,
                save_prompt_cache_path=str(temp_path),
            )
            kv_sizes = rkllm_model.get_kv_cache_size()
            cache_pos = kv_sizes[0] if kv_sizes else 0
        finally:
            if tools_configured:
                try:
                    rkllm_model.set_function_tools("", "[]", "tool_response")
                except Exception:
                    pass

    if run_error is not None:
        temp_path.unlink(missing_ok=True)
        raise RuntimeError(run_error)

    prompt_tokens = (
        max(prefill_tokens, cache_pos - max(0, sampled_tokens - 1))
        if cache_pos > 0
        else prefill_tokens
    )

    if final_out is not None:
        if not temp_path.is_file() or temp_path.stat().st_size <= 0:
            temp_path.unlink(missing_ok=True)
            raise RuntimeError(
                "RKLLM did not produce a prompt cache file for this prefix "
                "(linear-attention models require at least 128 tokens)."
            )
        os.replace(temp_path, final_out)
        return {
            "status": "saved",
            "path": str(final_out),
            "size_bytes": final_out.stat().st_size,
            "model": model_name,
            "chat_template": resolved_tpl,
            "prefill_tokens": prefill_tokens,
            "prompt_tokens": prompt_tokens,
            "prefill_time_ms": round(prefill_time_ms, 1),
        }

    assert manager is not None
    assert isinstance(prepared.prompt_or_tokens, str)
    model_key = compute_model_cache_key(
        model_path=model_path,
        model_name=model_name,
        chat_template=resolved_tpl,
        max_context_len=max_context_len,
        lora_model_path=lora_model_path,
    )
    entry = manager.commit_saved_file(
        temp_path,
        model_key=model_key,
        model_name=model_name,
        chat_template=resolved_tpl,
        max_context_len=max_context_len,
        prompt=prepared.prompt_or_tokens,
        label=label,
        prompt_cache_key=prompt_cache_key,
        pinned=pinned,
        prompt_tokens=prompt_tokens,
    )
    if entry is None:
        raise RuntimeError(
            "RKLLM did not produce a prompt cache file for this prefix "
            "(linear-attention models require at least 128 tokens)."
        )
    return {
        "status": "saved",
        "entry": entry.to_public_dict(manager.cache_dir, include_paths=True),
        "prefill_tokens": prefill_tokens,
        "prompt_tokens": prompt_tokens,
        "prefill_time_ms": round(prefill_time_ms, 1),
    }


@cache_cli.command(name="save", no_args_is_help=True)
def cache_save(
    model: Annotated[
        str | None,
        typer.Argument(
            help="Local path to a .rkllm file or Hugging Face repo ID (omit when using --config)."
        ),
    ] = None,
    config: Annotated[
        str | None,
        typer.Option(
            "-c",
            "--config",
            envvar="RKLLM_CONFIG",
            help="TOML/JSON serve config file to load model settings from.",
        ),
    ] = None,
    model_name: Annotated[
        str | None,
        typer.Option(
            help="Model ID (selects entry from --config or sets cache metadata)."
        ),
    ] = None,
    model_file: Annotated[
        str | None,
        typer.Option(help="Specific .rkllm filename when loading from Hugging Face."),
    ] = None,
    output: Annotated[
        str | None,
        typer.Option(
            "-o",
            "--output",
            help="Write standalone prompt cache file to this path instead of the managed cache directory.",
        ),
    ] = None,
    cache_dir: Annotated[
        str | None,
        typer.Option(
            envvar="RKLLM_PROMPT_CACHE_DIR",
            help="Managed prompt cache directory (defaults to ~/.cache/rkllm/prompt_cache).",
        ),
    ] = None,
    prompt: Annotated[
        str | None,
        typer.Option(help="Raw prompt prefix text to cache."),
    ] = None,
    prompt_file: Annotated[
        str | None,
        typer.Option(help="Path to a text file containing a raw prompt prefix."),
    ] = None,
    system: Annotated[
        str | None,
        typer.Option(
            help="System prompt text to format with the model's chat template."
        ),
    ] = None,
    system_file: Annotated[
        str | None,
        typer.Option(help="Path to a text file containing a system prompt."),
    ] = None,
    messages_file: Annotated[
        str | None,
        typer.Option(help="Path to a JSON file containing an OpenAI messages array."),
    ] = None,
    tools_file: Annotated[
        str | None,
        typer.Option(help="Path to a JSON file containing an OpenAI tools array."),
    ] = None,
    add_generation_prompt: Annotated[
        bool,
        typer.Option(
            "--add-generation-prompt/--no-add-generation-prompt",
            help="Append the assistant turn prefix when formatting chat messages.",
        ),
    ] = False,
    label: Annotated[
        str | None,
        typer.Option(
            help="Optional human-readable label for this managed cache entry."
        ),
    ] = None,
    prompt_cache_key: Annotated[
        str | None,
        typer.Option(
            help="Optional prompt_cache_key tag for this managed cache entry."
        ),
    ] = None,
    pinned: Annotated[
        bool,
        typer.Option(
            "--pinned/--no-pinned",
            help="Pin the managed cache entry so LRU eviction preserves it.",
        ),
    ] = True,
    chat_template: Annotated[
        str,
        typer.Option(help="Prompt template: auto, chatml, gemma4, hf, or runtime."),
    ] = "auto",
    tokenizer: Annotated[
        str | None,
        typer.Option(help="Optional Hugging Face tokenizer repo/directory."),
    ] = None,
    max_context_len: Annotated[
        int,
        typer.Option(help="Runtime KV context length limit."),
    ] = 8192,
    cpu_order: Annotated[
        str | None,
        typer.Option(help="Comma-separated logical CPU IDs in worker order."),
    ] = None,
    embed_flash: Annotated[
        bool,
        typer.Option("--embed-flash/--no-embed-flash"),
    ] = True,
    thinking: Annotated[
        bool,
        typer.Option("--thinking/--no-thinking"),
    ] = False,
    lora_model_path: Annotated[
        str | None,
        typer.Option(help="Optional path to a LoRA adapter file."),
    ] = None,
    offline: Annotated[
        bool,
        typer.Option(
            "--offline/--no-offline",
            envvar="RKLLM_OFFLINE",
            help="Force offline mode (HF_HUB_OFFLINE/TRANSFORMERS_OFFLINE and local_files_only).",
        ),
    ] = False,
    json_output: Annotated[
        bool,
        typer.Option("--json", help="Print machine-readable JSON output."),
    ] = False,
):
    """Prefill a prompt or system+tools prefix and save it to a `.bin` prompt cache."""
    from rkllm.config import ConfigError
    from rkllm.config import enable_hf_offline_env
    from rkllm.config import load_serve_config
    import json

    if offline:
        enable_hf_offline_env()

    raw_prompt = prompt
    if prompt_file:
        raw_prompt = Path(os.path.expanduser(prompt_file)).read_text(encoding="utf-8")
    raw_system = system
    if system_file:
        raw_system = Path(os.path.expanduser(system_file)).read_text(encoding="utf-8")
    messages = None
    if messages_file:
        parsed_msgs = json.loads(
            Path(os.path.expanduser(messages_file)).read_text(encoding="utf-8")
        )
        if not isinstance(parsed_msgs, list):
            raise typer.BadParameter("--messages-file must contain a JSON array.")
        messages = parsed_msgs
    tools = None
    if tools_file:
        parsed_tools = json.loads(
            Path(os.path.expanduser(tools_file)).read_text(encoding="utf-8")
        )
        if not isinstance(parsed_tools, list):
            raise typer.BadParameter("--tools-file must contain a JSON array.")
        tools = parsed_tools

    eff_cache_dir = cache_dir
    eff_max_cache_mb = 1024
    if config:
        try:
            file_cfg = load_serve_config(config)
        except ConfigError as exc:
            raise typer.BadParameter(str(exc)) from exc
        _warn_insecure_config_perms(file_cfg)
        selected_name = model_name or model or file_cfg.default_model
        assert selected_name is not None
        if selected_name not in file_cfg.models:
            raise typer.BadParameter(
                f"Model '{selected_name}' not found in '{config}'. "
                f"Available: {', '.join(file_cfg.models.keys())}"
            )
        prof = file_cfg.models[selected_name]
        resolved_path, _ = resolve_model_path(
            prof.model_path, model_file=prof.model_file, offline=offline
        )
        eff_model_name = selected_name
        eff_tpl = prof.chat_template
        eff_tok = prof.tokenizer
        eff_ctx = prof.max_context_len
        eff_embed = prof.embed_flash
        eff_cpus = prof.enabled_cpus_order
        eff_thinking = prof.enable_thinking
        eff_lora = prof.lora_model_path
        if eff_cache_dir is None:
            eff_cache_dir = file_cfg.prompt_cache_dir
        if file_cfg.prompt_cache_max_mb is not None:
            eff_max_cache_mb = file_cfg.prompt_cache_max_mb
    else:
        if not model:
            raise typer.BadParameter(
                "Provide a MODEL path/repo or pass --config <rkllm.toml>."
            )
        resolved_path, is_local = resolve_model_path(
            model, model_file=model_file, offline=offline
        )
        eff_model_name = model_name or derive_model_name(model, resolved_path, is_local)
        eff_tpl = chat_template
        eff_tok = tokenizer
        eff_ctx = max_context_len
        eff_embed = 1 if embed_flash else 0
        eff_cpus = parse_cpu_order(cpu_order)
        eff_thinking = thinking
        eff_lora = lora_model_path

    try:
        result = build_prompt_cache_file(
            model_path=resolved_path,
            model_name=eff_model_name,
            chat_template=eff_tpl,
            tokenizer=eff_tok,
            max_context_len=eff_ctx,
            embed_flash=eff_embed,
            enabled_cpus_order=eff_cpus,
            enable_thinking=eff_thinking,
            lora_model_path=eff_lora,
            prompt=raw_prompt,
            system=raw_system,
            messages=messages,
            tools=tools,
            add_generation_prompt=add_generation_prompt,
            output_path=output,
            cache_dir=eff_cache_dir,
            max_cache_mb=eff_max_cache_mb,
            label=label,
            prompt_cache_key=prompt_cache_key,
            pinned=pinned,
            offline=offline,
        )
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc

    if json_output:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return

    if "entry" in result:
        entry = result["entry"]
        print(
            f"Saved prompt cache {entry['cache_id'][:12]} "
            f"({_fmt_cache_bytes(entry['size_bytes'])}, "
            f"{result['prompt_tokens']} tok, {result['prefill_time_ms']:.1f} ms)"
        )
        print(f"  path:  {entry['path']}")
        print(f"  model: {entry['model_name']} ({entry['chat_template']})")
        if entry.get("label"):
            print(f"  label: {entry['label']}")
    else:
        print(
            f"Saved prompt cache to {result['path']} "
            f"({_fmt_cache_bytes(result['size_bytes'])}, "
            f"{result['prompt_tokens']} tok, {result['prefill_time_ms']:.1f} ms)"
        )


@cache_cli.command(name="list")
def cache_list(
    cache_dir: Annotated[
        str | None,
        typer.Option(
            envvar="RKLLM_PROMPT_CACHE_DIR",
            help="Managed prompt cache directory (defaults to ~/.cache/rkllm/prompt_cache).",
        ),
    ] = None,
    model: Annotated[
        str | None,
        typer.Option(help="Filter entries by model ID."),
    ] = None,
    json_output: Annotated[
        bool,
        typer.Option("--json", help="Print machine-readable JSON output."),
    ] = False,
):
    """List cached prompt prefixes stored in the managed disk cache."""
    from rkllm.prompt_cache import PromptCacheManager
    import json

    mgr = PromptCacheManager(cache_dir=cache_dir)
    entries = mgr.list_entries(model_name=model)
    summary = mgr.stats_summary(include_paths=True)

    if json_output:
        print(
            json.dumps(
                {
                    "summary": summary,
                    "entries": [
                        e.to_public_dict(mgr.cache_dir, include_paths=True)
                        for e in entries
                    ],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return

    print(
        f"Prompt cache: {mgr.cache_dir} "
        f"({len(entries)} entries, {_fmt_cache_bytes(summary['size_bytes'])})"
    )
    if not entries:
        print("  (empty)")
        return
    for e in entries:
        flags = "pinned" if e.pinned else "auto"
        tag = f" label={e.label}" if e.label else ""
        key_tag = f" key={e.prompt_cache_key}" if e.prompt_cache_key else ""
        print(
            f"  {e.cache_id[:12]}  [{flags:<6}]  {_fmt_cache_bytes(e.size_bytes):>9}  "
            f"hits={e.hits:<3}  chars={e.prefix_chars:<6}  {e.model_name}{tag}{key_tag}"
        )


@cache_cli.command(name="inspect", no_args_is_help=True)
def cache_inspect(
    target: Annotated[
        str,
        typer.Argument(
            help="Managed cache ID (or prefix/label) or path to a standalone .bin cache file."
        ),
    ],
    cache_dir: Annotated[
        str | None,
        typer.Option(
            envvar="RKLLM_PROMPT_CACHE_DIR",
            help="Managed prompt cache directory (defaults to ~/.cache/rkllm/prompt_cache).",
        ),
    ] = None,
    json_output: Annotated[
        bool,
        typer.Option("--json", help="Print machine-readable JSON output."),
    ] = False,
):
    """Inspect metadata for a managed cache entry or standalone `.bin` cache file."""
    from rkllm.prompt_cache import PromptCacheManager
    import json

    mgr = PromptCacheManager(cache_dir=cache_dir)
    entry = mgr.get(target)
    if entry is not None:
        info = entry.to_public_dict(mgr.cache_dir, include_paths=True)
        if json_output:
            print(json.dumps(info, ensure_ascii=False, indent=2))
            return
        for k, v in info.items():
            print(f"{k}: {v}")
        return

    file_path = Path(os.path.expanduser(target))
    if file_path.is_file():
        st = file_path.stat()
        info = {
            "path": str(file_path.resolve()),
            "size_bytes": st.st_size,
            "mtime": round(st.st_mtime, 3),
            "managed": False,
        }
        if json_output:
            print(json.dumps(info, ensure_ascii=False, indent=2))
            return
        print(f"path: {info['path']}")
        print(f"size: {_fmt_cache_bytes(st.st_size)} ({st.st_size} bytes)")
        print("managed: false")
        return

    raise typer.BadParameter(f"Prompt cache entry or file not found: {target}")


@cache_cli.command(name="delete", no_args_is_help=True)
def cache_delete(
    cache_id: Annotated[
        str,
        typer.Argument(help="Managed cache ID, unambiguous ID prefix, or label."),
    ],
    cache_dir: Annotated[
        str | None,
        typer.Option(
            envvar="RKLLM_PROMPT_CACHE_DIR",
            help="Managed prompt cache directory (defaults to ~/.cache/rkllm/prompt_cache).",
        ),
    ] = None,
):
    """Delete a single entry from the managed disk prompt cache."""
    from rkllm.prompt_cache import PromptCacheManager

    mgr = PromptCacheManager(cache_dir=cache_dir)
    removed = mgr.remove(cache_id)
    if removed is None:
        raise typer.BadParameter(f"Prompt cache entry '{cache_id}' not found.")
    print(
        f"Deleted prompt cache {removed.cache_id[:12]} "
        f"({_fmt_cache_bytes(removed.size_bytes)})"
    )


@cache_cli.command(name="clear")
def cache_clear(
    cache_dir: Annotated[
        str | None,
        typer.Option(
            envvar="RKLLM_PROMPT_CACHE_DIR",
            help="Managed prompt cache directory (defaults to ~/.cache/rkllm/prompt_cache).",
        ),
    ] = None,
    include_pinned: Annotated[
        bool,
        typer.Option(
            "--all",
            "--include-pinned",
            help="Also remove pinned cache entries.",
        ),
    ] = False,
    model: Annotated[
        str | None,
        typer.Option(help="Only clear entries belonging to this model ID."),
    ] = None,
):
    """Clear auto-saved (or all with --all) entries from the managed disk prompt cache."""
    from rkllm.prompt_cache import PromptCacheManager

    mgr = PromptCacheManager(cache_dir=cache_dir)
    removed = mgr.clear(include_pinned=include_pinned, model_name=model)
    print(f"Cleared {removed} prompt cache {'entry' if removed == 1 else 'entries'}.")


@cli.command(name="describe", no_args_is_help=True)
def describe(
    images: Annotated[
        list[str],
        typer.Argument(
            help="One or more image paths to describe (pass '-' to read newline-separated paths from stdin)."
        ),
    ],
    url: Annotated[
        str,
        typer.Option(
            "-u",
            "--url",
            envvar="RKLLM_URL",
            help="RKLLM server base URL (or /v1/chat/completions endpoint).",
        ),
    ] = "http://127.0.0.1:8080",
    api_key: Annotated[
        str | None,
        typer.Option(
            envvar="RKLLM_API_KEY",
            help="Optional Bearer API key for the RKLLM server.",
        ),
    ] = None,
    model: Annotated[
        str | None,
        typer.Option(
            "-m",
            "--model",
            envvar="RKLLM_MODEL",
            help="Model ID to request (defaults to the server's active model).",
        ),
    ] = None,
    prompt: Annotated[
        str | None,
        typer.Option(
            "-p",
            "--prompt",
            help="Prompt sent with each image (defaults to a concise description prompt, or JSON schema prompt with --structured).",
        ),
    ] = None,
    prompt_file: Annotated[
        str | None,
        typer.Option(
            help="Read the prompt text from a file.",
        ),
    ] = None,
    system: Annotated[
        str | None,
        typer.Option(
            help="Optional system prompt.",
        ),
    ] = None,
    structured: Annotated[
        bool,
        typer.Option(
            "--structured",
            help="Request structured JSON metadata (title, description, keywords) from the vision model.",
        ),
    ] = False,
    output_format: Annotated[
        str,
        typer.Option(
            "-f",
            "--format",
            help="Output format: text, json, jsonl, csv, tsv, markdown (md), or xmp.",
        ),
    ] = "text",
    output: Annotated[
        str | None,
        typer.Option(
            "-o",
            "--output",
            help="Write combined formatted output to this file instead of stdout.",
        ),
    ] = None,
    sidecar: Annotated[
        bool,
        typer.Option(
            "--sidecar",
            help="Write a per-image sidecar file next to each image (e.g. photo.jpg.txt, photo.jpg.json, photo.jpg.xmp).",
        ),
    ] = False,
    write_exif: Annotated[
        bool,
        typer.Option(
            "--write-exif",
            help="Write description (and title/keywords with --structured) losslessly into each image's EXIF metadata.",
        ),
    ] = False,
    exif_tag: Annotated[
        list[str] | None,
        typer.Option(
            "--exif-tag",
            help="EXIF/XMP/IPTC tag(s) to write (repeatable or comma-separated; defaults to ImageDescription,UserComment).",
        ),
    ] = None,
    exif_backend: Annotated[
        str,
        typer.Option(
            help="EXIF writer backend: auto (prefers exiftool, falls back to lossless builtin), exiftool, or builtin.",
        ),
    ] = "auto",
    skip_existing_exif: Annotated[
        bool,
        typer.Option(
            "--skip-existing-exif",
            help="Skip calling the API for images that already have an EXIF description.",
        ),
    ] = False,
    backup: Annotated[
        bool,
        typer.Option(
            "--backup",
            help="Save a <image>_original backup before modifying EXIF metadata.",
        ),
    ] = False,
    max_size: Annotated[
        int,
        typer.Option(
            help="Max image dimension (px) when resizing before upload (0 sends original bytes when supported).",
        ),
    ] = 896,
    jpeg_quality: Annotated[
        int,
        typer.Option(
            help="JPEG quality (1-95) used when resizing/converting images for upload.",
        ),
    ] = 85,
    max_tokens: Annotated[
        int | None,
        typer.Option(
            help="Maximum tokens to generate per image (defaults to server setting).",
        ),
    ] = None,
    temperature: Annotated[
        float | None,
        typer.Option(
            help="Sampling temperature override.",
        ),
    ] = None,
    top_p: Annotated[
        float | None,
        typer.Option(
            help="Sampling top-p override.",
        ),
    ] = None,
    thinking: Annotated[
        bool | None,
        typer.Option(
            "--thinking/--no-thinking",
            help="Override model thinking mode per request (defaults to server setting).",
        ),
    ] = None,
    timeout: Annotated[
        float,
        typer.Option(
            help="HTTP timeout in seconds per image request.",
        ),
    ] = 300.0,
    continue_on_error: Annotated[
        bool,
        typer.Option(
            "--continue-on-error",
            help="Continue processing remaining images if one fails (still exits non-zero).",
        ),
    ] = False,
    quiet: Annotated[
        bool,
        typer.Option(
            "-q",
            "--quiet",
            help="Suppress formatted stdout output and informational stderr logs.",
        ),
    ] = False,
):
    """Describe one or more images via a running `rkllm serve` API, with multi-format and lossless EXIF output."""
    from rkllm.describe import _csv_headers
    from rkllm.describe import _csv_row
    from rkllm.describe import _sanitize_tsv_cell
    from rkllm.describe import describe_image
    from rkllm.describe import DescribeError
    from rkllm.describe import format_markdown_entry
    from rkllm.describe import format_results
    from rkllm.describe import format_text_entry
    from rkllm.describe import format_xmp
    from rkllm.describe import ImageDescriptionResult
    from rkllm.describe import normalize_chat_completions_url
    from rkllm.describe import normalize_format
    from rkllm.describe import read_existing_exif_description
    from rkllm.describe import resolve_exif_backend
    from rkllm.describe import write_exif_metadata
    from rkllm.describe import write_sidecar_file
    import csv
    import json

    try:
        canonical_fmt = normalize_format(output_format)
        normalize_chat_completions_url(url)
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc

    if write_exif:
        try:
            resolve_exif_backend(exif_backend)
        except (ValueError, DescribeError) as exc:
            raise typer.BadParameter(str(exc)) from exc

    eff_prompt = prompt
    if prompt_file:
        try:
            eff_prompt = Path(os.path.expanduser(prompt_file)).read_text(
                encoding="utf-8"
            )
        except OSError as exc:
            raise typer.BadParameter(
                f"Could not read --prompt-file '{prompt_file}': {exc}"
            ) from exc

    parsed_exif_tags: list[str] | None = None
    if exif_tag:
        parsed_exif_tags = []
        for raw in exif_tag:
            for part in raw.split(","):
                cleaned = part.strip()
                if cleaned:
                    parsed_exif_tags.append(cleaned)

    resolved_paths: list[Path] = []
    for item in images:
        if item == "-":
            for line in sys.stdin:
                stripped = line.strip()
                if stripped:
                    resolved_paths.append(Path(os.path.expanduser(stripped)))
        else:
            resolved_paths.append(Path(os.path.expanduser(item)))

    if not resolved_paths:
        raise typer.BadParameter("No image paths provided.")

    emit_stream = (output is not None) or (not quiet)
    out_handle = None
    csv_writer = None
    if emit_stream:
        if output is not None:
            out_path = Path(os.path.expanduser(output))
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_handle = out_path.open("w", encoding="utf-8", newline="")
        else:
            out_handle = sys.stdout

        if canonical_fmt == "csv":
            csv_writer = csv.writer(out_handle, lineterminator="\n")
            csv_writer.writerow(_csv_headers(structured))
            out_handle.flush()
        elif canonical_fmt == "tsv":
            out_handle.write("\t".join(_csv_headers(structured)) + "\n")
            out_handle.flush()

    results: list[ImageDescriptionResult] = []
    multiple = len(resolved_paths) > 1
    had_error = False

    def _emit_incremental(res: ImageDescriptionResult, index: int) -> None:
        if not emit_stream or out_handle is None:
            return
        if canonical_fmt == "json":
            return  # Emitted as complete JSON object/array at end
        if canonical_fmt == "jsonl":
            out_handle.write(
                json.dumps(res.to_dict(structured=structured), ensure_ascii=False)
                + "\n"
            )
        elif canonical_fmt == "csv":
            assert csv_writer is not None
            csv_writer.writerow(_csv_row(res, structured=structured))
        elif canonical_fmt == "tsv":
            row = _csv_row(res, structured=structured)
            out_handle.write("\t".join(_sanitize_tsv_cell(c) for c in row) + "\n")
        elif canonical_fmt == "text":
            if index > 0 and multiple:
                out_handle.write("\n")
            out_handle.write(
                format_text_entry(res, multiple=multiple, structured=structured)
            )
        elif canonical_fmt == "markdown":
            if index > 0:
                out_handle.write("\n")
            out_handle.write(format_markdown_entry(res, structured=structured))
        elif canonical_fmt == "xmp":
            if index > 0:
                out_handle.write("\n")
            out_handle.write(format_xmp(res))
        out_handle.flush()

    try:
        for idx, img_path in enumerate(resolved_paths):
            try:
                if skip_existing_exif and img_path.is_file():
                    existing = read_existing_exif_description(img_path)
                    if existing:
                        res = ImageDescriptionResult(
                            file=str(img_path),
                            description=existing,
                            skipped=True,
                            skip_reason="existing_exif",
                        )
                        if sidecar:
                            sc = write_sidecar_file(
                                img_path, res, canonical_fmt, structured=structured
                            )
                            res.sidecar_path = str(sc)
                        if not quiet:
                            print(
                                f"[skip] {img_path}: existing EXIF description",
                                file=sys.stderr,
                            )
                        results.append(res)
                        _emit_incremental(res, idx)
                        continue

                res = describe_image(
                    img_path,
                    api_url=url,
                    api_key=api_key,
                    model=model,
                    prompt=eff_prompt,
                    system=system,
                    structured=structured,
                    max_size=max_size,
                    jpeg_quality=jpeg_quality,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    top_p=top_p,
                    thinking=thinking,
                    timeout=timeout,
                )

                if write_exif:
                    used_backend, written_fields = write_exif_metadata(
                        img_path,
                        res,
                        fields=parsed_exif_tags,
                        backend=exif_backend,
                        structured=structured,
                        backup=backup,
                    )
                    res.exif_written = bool(written_fields)
                    res.exif_backend = used_backend
                    res.exif_fields = written_fields

                if sidecar:
                    sc = write_sidecar_file(
                        img_path, res, canonical_fmt, structured=structured
                    )
                    res.sidecar_path = str(sc)

                results.append(res)
                _emit_incremental(res, idx)
            except (DescribeError, OSError, ValueError) as exc:
                had_error = True
                print(f"[error] {img_path}: {exc}", file=sys.stderr)
                if not continue_on_error:
                    break
                err_res = ImageDescriptionResult(file=str(img_path), error=str(exc))
                results.append(err_res)
                _emit_incremental(err_res, idx)

        if (
            emit_stream
            and out_handle is not None
            and canonical_fmt == "json"
            and results
        ):
            out_handle.write(format_results(results, "json", structured=structured))
            out_handle.flush()
    finally:
        if output is not None and out_handle is not None:
            out_handle.close()

    if had_error:
        raise typer.Exit(code=1)


@cli.command(name="prefetch")
def prefetch(
    model: Annotated[
        str | None,
        typer.Argument(
            help="Optional local .rkllm path or Hugging Face repo ID to prefetch."
        ),
    ] = None,
    config: Annotated[
        str | None,
        typer.Option(
            "-c",
            "--config",
            envvar="RKLLM_CONFIG",
            help="TOML or JSON serve config file whose models, tokenizers, and caches to prefetch.",
        ),
    ] = None,
    models_dir: Annotated[
        str | None,
        typer.Option(
            envvar="RKLLM_MODELS_DIR",
            help="Directory of .rkllm models to inspect when --config is not provided.",
        ),
    ] = None,
    model_file: Annotated[
        str | None,
        typer.Option(
            help="Specific .rkllm filename when prefetching a Hugging Face repo."
        ),
    ] = None,
    tokenizer: Annotated[
        str | None,
        typer.Option(
            help="Optional Hugging Face tokenizer repo ID or path to prefetch."
        ),
    ] = None,
    vision_model: Annotated[
        str | None,
        typer.Option(help="Optional .rknn vision encoder path to verify."),
    ] = None,
    pyodide: Annotated[
        bool,
        typer.Option(
            "--pyodide/--no-pyodide",
            help="Prefetch Pyodide core runtime and wheels for offline browser Python WASM.",
        ),
    ] = True,
    pyodide_cache_dir: Annotated[
        str | None,
        typer.Option(
            envvar="RKLLM_PYODIDE_CACHE_DIR",
            help="Disk cache directory for Pyodide assets/wheels.",
        ),
    ] = None,
    pyodide_wheels: Annotated[
        str,
        typer.Option(
            help="Pyodide wheel preset ('basic', 'none') or comma-separated package names.",
        ),
    ] = "basic",
    pyodide_max_cache_mb: Annotated[
        int,
        typer.Option(help="Maximum disk quota (MiB) for the Pyodide cache."),
    ] = 500,
    tts_model: Annotated[
        list[str] | None,
        typer.Option(
            "--tts-model",
            envvar="RKLLM_TTS_MODEL",
            help="Phonon TTS model mapping LANG=SOURCE (repeatable) to prefetch into Hugging Face cache.",
        ),
    ] = None,
    tts_quant: Annotated[
        str,
        typer.Option(
            envvar="RKLLM_TTS_QUANT",
            help="Phonon weight quantization to prefetch (q8 or f16).",
        ),
    ] = "q8",
    trust_remote_code: Annotated[
        bool,
        typer.Option(
            "--trust-remote-code/--no-trust-remote-code",
            envvar="RKLLM_TRUST_REMOTE_CODE",
            help="Allow Hugging Face tokenizer repos to execute custom Python code (disabled by default).",
        ),
    ] = False,
    json_output: Annotated[
        bool,
        typer.Option("--json", help="Print machine-readable JSON summary."),
    ] = False,
):
    """Prefetch models, tokenizers, and Pyodide WASM assets for air-gapped offline use."""
    from rkllm.config import ConfigError
    from rkllm.config import discover_models_dir
    from rkllm.config import load_serve_config
    from rkllm.pyodide_cache import BASIC_PYODIDE_PACKAGES
    from rkllm.pyodide_cache import PyodideAssetCache
    from rkllm.pyodide_cache import PyodideCacheError
    import json

    if not config and not model and not models_dir and not pyodide and not tts_model:
        raise typer.BadParameter(
            "Provide --config, MODEL, --models-dir, --pyodide, or --tts-model."
        )

    eff_pyodide_dir = pyodide_cache_dir
    eff_pyodide_max_mb = pyodide_max_cache_mb
    eff_tts_models: dict[str, str] = {}
    eff_tts_quant = tts_quant
    profiles = []

    if config:
        try:
            file_cfg = load_serve_config(config)
        except ConfigError as exc:
            raise typer.BadParameter(str(exc)) from exc
        _warn_insecure_config_perms(file_cfg)
        profiles.extend(file_cfg.models.values())
        if eff_pyodide_dir is None and file_cfg.pyodide_cache_dir:
            eff_pyodide_dir = file_cfg.pyodide_cache_dir
        if file_cfg.pyodide_max_cache_mb is not None:
            eff_pyodide_max_mb = file_cfg.pyodide_max_cache_mb
        eff_tts_models.update(file_cfg.tts_models)
        if file_cfg.tts_quant:
            eff_tts_quant = file_cfg.tts_quant
    elif models_dir:
        try:
            profiles.extend(discover_models_dir(models_dir).values())
        except ConfigError as exc:
            raise typer.BadParameter(str(exc)) from exc

    if model:
        from rkllm.config import ModelProfile

        profiles.append(
            ModelProfile(
                model_name=model,
                model_path=model,
                model_file=model_file,
                tokenizer=tokenizer,
                vision_model_path=vision_model,
            )
        )

    prefetched_models: list[dict] = []
    prefetched_tokenizers: list[str] = []

    for prof in profiles:
        resolved_model, is_local = resolve_model_path(
            prof.model_path, model_file=prof.model_file, offline=False
        )
        entry: dict[str, object] = {
            "model": prof.model_name,
            "model_path": resolved_model,
            "source": "local" if is_local else "huggingface",
        }
        if prof.vision_model_path:
            vp = Path(os.path.expanduser(prof.vision_model_path))
            if not vp.is_file():
                raise typer.BadParameter(
                    f"Vision model not found for '{prof.model_name}': '{vp}'"
                )
            entry["vision_model_path"] = str(vp)
        prefetched_models.append(entry)

        if prof.tokenizer and prof.tokenizer not in prefetched_tokenizers:
            from transformers import AutoTokenizer

            AutoTokenizer.from_pretrained(
                prof.tokenizer,
                trust_remote_code=bool(trust_remote_code or prof.trust_remote_code),
            )
            prefetched_tokenizers.append(prof.tokenizer)

    pyodide_summary: dict | None = None
    if pyodide:
        raw_wheels = (pyodide_wheels or "").strip()
        if not raw_wheels or raw_wheels.lower() == "none":
            wheel_list: list[str] = []
        elif raw_wheels.lower() == "basic":
            wheel_list = list(BASIC_PYODIDE_PACKAGES)
        else:
            wheel_list = [w.strip() for w in raw_wheels.split(",") if w.strip()]

        cache = PyodideAssetCache(
            cache_dir=eff_pyodide_dir,
            max_cache_bytes=max(1, eff_pyodide_max_mb) * 1024 * 1024,
            offline=False,
        )
        try:
            pyodide_summary = cache.prefetch(wheels=wheel_list, include_core=True)
        except PyodideCacheError as exc:
            print(f"[error] Pyodide prefetch failed: {exc.message}", file=sys.stderr)
            raise typer.Exit(code=1) from exc

    if tts_model:
        for idx, item in enumerate(tts_model):
            raw = str(item or "").strip()
            if not raw:
                continue
            if "=" in raw:
                k, v = raw.split("=", 1)
                eff_tts_models[k.strip().lower() or f"tts{idx}"] = v.strip()
            else:
                eff_tts_models[f"tts{idx}"] = raw

    tts_summary: dict | None = None
    if eff_tts_models:
        from rkllm.tts import PhononTTSBackend
        from rkllm.tts import TTSError

        tts_backend_obj = PhononTTSBackend(
            models=eff_tts_models,
            quant=eff_tts_quant,
            offline=False,
        )
        try:
            tts_backend_obj.load_all()
            tts_summary = {
                "languages": tts_backend_obj.configured_languages,
                "quant": tts_backend_obj.quant,
                "voices": tts_backend_obj.list_voices(),
            }
        except TTSError as exc:
            print(f"[error] TTS prefetch failed: {exc.message}", file=sys.stderr)
            raise typer.Exit(code=1) from exc

    summary = {
        "models": prefetched_models,
        "tokenizers": prefetched_tokenizers,
        "pyodide": pyodide_summary,
        "tts": tts_summary,
    }
    if json_output:
        print(json.dumps(summary, indent=2))
    else:
        print(
            f"Prefetched {len(prefetched_models)} model(s), {len(prefetched_tokenizers)} tokenizer(s)."
        )
        if pyodide_summary is not None:
            print(
                f"Pyodide {pyodide_summary['version']} cached in {pyodide_summary['cache_dir']}: "
                f"{len(pyodide_summary['core_files'])} core files, "
                f"{len(pyodide_summary['packages'])} packages."
            )
            if pyodide_summary.get("missing"):
                print(
                    f"[warn] Packages not in pyodide-lock.json: {', '.join(pyodide_summary['missing'])}",
                    file=sys.stderr,
                )
        if tts_summary is not None:
            print(
                f"Phonon TTS ({tts_summary['quant']}) prefetched for: "
                f"{', '.join(tts_summary['languages'])} "
                f"({len(tts_summary['voices'])} voices)."
            )


@cli.command(name="radio", no_args_is_help=True)
def radio(
    text: Annotated[
        str | None,
        typer.Argument(
            help="Text to broadcast, or '-' to read stdin (omit when using --input-file or --topic)."
        ),
    ] = None,
    input_file: Annotated[
        str | None,
        typer.Option(
            "-i",
            "--input-file",
            help="Read broadcast source text from a UTF-8 file.",
        ),
    ] = None,
    topic: Annotated[
        str | None,
        typer.Option(
            "-t",
            "--topic",
            help="Generate a short radio program from a topic prompt (requires --rewrite).",
        ),
    ] = None,
    output: Annotated[
        str | None,
        typer.Option(
            "-o",
            "--output",
            help="Output audio file path (defaults to broadcast.<format>, or '-' for stdout).",
        ),
    ] = None,
    preset: Annotated[
        str,
        typer.Option(
            "-p",
            "--preset",
            help="AM broadcast preset: am_day (1950s local 5 kHz) or am_night (1960s 3.5 kHz DX fade + QRN).",
        ),
    ] = "am_night",
    output_format: Annotated[
        str,
        typer.Option(
            "-f",
            "--format",
            help="Output format: ogg, mp3, or wav.",
        ),
    ] = "ogg",
    language: Annotated[
        str,
        typer.Option(
            "-l",
            "--language",
            help="Language hint ('auto', 'en', 'fi', ...).",
        ),
    ] = "auto",
    style: Annotated[
        str,
        typer.Option(
            help="Broadcast style hint (e.g. news_bulletin, fireside, maritime, bulletin).",
        ),
    ] = "news_bulletin",
    title: Annotated[
        str | None,
        typer.Option(help="Program title for the opening announcement."),
    ] = None,
    station_name: Annotated[
        str | None,
        typer.Option(help="Station ID label (e.g. 'WKLLM Medium Wave')."),
    ] = None,
    voice: Annotated[
        str | None,
        typer.Option(help="Announcer voice override."),
    ] = None,
    cohost_voice: Annotated[
        str | None,
        typer.Option(help="Optional co-host voice override for dialogue lines."),
    ] = None,
    rewrite: Annotated[
        bool,
        typer.Option(
            "--rewrite/--no-rewrite",
            help="Let the active LLM rewrite input into a broadcast script before synthesis.",
        ),
    ] = True,
    pips: Annotated[
        bool,
        typer.Option(
            "--pips/--no-pips",
            help="Include Greenwich-style 1 kHz time pips before the broadcast.",
        ),
    ] = True,
    tuning: Annotated[
        bool,
        typer.Option(
            "--tuning/--no-tuning",
            help="Include a brief AM dial tuning sweep intro.",
        ),
    ] = True,
    model: Annotated[
        str | None,
        typer.Option(
            "-m",
            "--model",
            envvar="RKLLM_MODEL",
            help="Model ID to use for script rewriting.",
        ),
    ] = None,
    url: Annotated[
        str,
        typer.Option(
            "-u",
            "--url",
            envvar="RKLLM_URL",
            help="RKLLM server base URL.",
        ),
    ] = "http://127.0.0.1:8080",
    api_key: Annotated[
        str | None,
        typer.Option(
            envvar="RKLLM_API_KEY",
            help="Optional Bearer API key for the RKLLM server.",
        ),
    ] = None,
    background: Annotated[
        bool | None,
        typer.Option(
            "--background/--no-background",
            help="Use async job queue & polling (defaults to auto for inputs > 3000 chars).",
        ),
    ] = None,
    timeout: Annotated[
        float,
        typer.Option(help="HTTP request timeout in seconds."),
    ] = 600.0,
):
    """Render text or a topic as a 1950s-60s AM medium-wave radio broadcast via rkllm serve."""
    from urllib.parse import urlparse
    import json
    import time
    import urllib.error
    import urllib.request

    source_text = ""
    if text is not None:
        if text == "-":
            source_text = sys.stdin.read()
        else:
            source_text = text
    elif input_file is not None:
        p = Path(os.path.expanduser(input_file))
        if not p.is_file():
            raise typer.BadParameter(f"Input file not found: '{p}'")
        source_text = p.read_text(encoding="utf-8", errors="replace")

    source_text = source_text.strip()
    topic_str = (topic or "").strip()
    if not source_text and not topic_str:
        raise typer.BadParameter("Provide TEXT, '-', --input-file, or --topic.")

    base = url.rstrip("/")
    parsed_url = urlparse(base)
    if parsed_url.scheme not in ("http", "https") or not parsed_url.netloc:
        raise typer.BadParameter(f"Invalid server URL: {url!r}")

    fmt_clean = output_format.strip().lower()
    if fmt_clean not in ("ogg", "mp3", "wav"):
        raise typer.BadParameter("Format must be one of: ogg, mp3, wav.")

    use_bg = background if background is not None else (len(source_text) > 3000)

    headers: dict[str, str] = {"Content-Type": "application/json"}
    if api_key and api_key.strip():
        headers["Authorization"] = f"Bearer {api_key.strip()}"
        host = (parsed_url.hostname or "").lower()
        if parsed_url.scheme == "http" and host not in (
            "127.0.0.1",
            "localhost",
            "::1",
        ):
            print(
                f"[warn] Sending API credentials over unencrypted HTTP to '{parsed_url.netloc}'.",
                file=sys.stderr,
            )

    class _SafeRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, hdrs, newurl):
            old_p = urlparse(req.full_url)
            new_p = urlparse(newurl)
            if (
                new_p.scheme not in ("http", "https")
                or (old_p.scheme == "https" and new_p.scheme == "http")
                or old_p.scheme != new_p.scheme
                or old_p.netloc.lower() != new_p.netloc.lower()
            ):
                raise urllib.error.HTTPError(
                    newurl,
                    code,
                    "Blocked cross-origin or insecure HTTP redirect.",
                    hdrs,
                    fp,
                )
            new_req = super().redirect_request(req, fp, code, msg, hdrs, newurl)
            if new_req is not None:
                for hmap in (new_req.headers, new_req.unredirected_hdrs):
                    for k in list(hmap.keys()):
                        if k.lower() in ("authorization", "x-rkllm-harness-token"):
                            del hmap[k]
            return new_req

    opener = urllib.request.build_opener(_SafeRedirect())

    def _call(
        method: str,
        endpoint: str,
        payload_obj: dict | None = None,
    ) -> tuple[int, bytes]:
        body = (
            json.dumps(payload_obj, ensure_ascii=False).encode("utf-8")
            if payload_obj is not None
            else None
        )
        req_headers = dict(headers)
        if body is None:
            req_headers.pop("Content-Type", None)
        req = urllib.request.Request(
            f"{base}{endpoint}",
            data=body,
            headers=req_headers,
            method=method,
        )
        try:
            with opener.open(req, timeout=timeout) as resp:
                data = resp.read(128 * 1024 * 1024)
                return int(resp.status), data
        except urllib.error.HTTPError as exc:
            return int(exc.code), exc.read(1024 * 1024)

    payload = {
        "input": source_text or None,
        "topic": topic_str or None,
        "style": style,
        "preset": preset,
        "response_format": fmt_clean,
        "language": language,
        "title": title,
        "station_name": station_name,
        "announcer_voice": voice,
        "cohost_voice": cohost_voice,
        "use_llm_rewrite": rewrite,
        "model": model,
        "include_pips": pips,
        "include_tuning": tuning,
        "background": use_bg,
    }

    try:
        status, resp_bytes = _call("POST", "/v1/audio/radio", payload)
    except Exception as exc:
        print(f"[error] Failed to connect to {base}: {exc}", file=sys.stderr)
        raise typer.Exit(code=1) from exc

    if status == 202:
        try:
            job_info = json.loads(resp_bytes.decode("utf-8"))
            job_id = str(job_info["job_id"])
        except Exception as exc:
            print(f"[error] Invalid 202 job response: {exc}", file=sys.stderr)
            raise typer.Exit(code=1) from exc

        print(f"Queued radio job {job_id}...", file=sys.stderr)
        deadline = time.monotonic() + max(10.0, float(timeout))
        while True:
            st_code, st_bytes = _call("GET", f"/v1/audio/radio/jobs/{job_id}")
            if st_code != 200:
                print(
                    f"[error] Job poll failed ({st_code}): {st_bytes.decode('utf-8', errors='replace')}",
                    file=sys.stderr,
                )
                raise typer.Exit(code=1)
            job_state = json.loads(st_bytes.decode("utf-8"))
            j_status = str(job_state.get("status") or "")
            if j_status == "completed":
                break
            if j_status in ("failed", "cancelled"):
                print(
                    f"[error] Radio job {job_id} {j_status}: {job_state.get('error') or 'unknown error'}",
                    file=sys.stderr,
                )
                raise typer.Exit(code=1)
            if time.monotonic() >= deadline:
                print(
                    f"[error] Timed out waiting for radio job {job_id}.",
                    file=sys.stderr,
                )
                raise typer.Exit(code=1)
            time.sleep(1.5)

        au_code, resp_bytes = _call("GET", f"/v1/audio/radio/jobs/{job_id}/audio")
        if au_code != 200:
            print(
                f"[error] Failed to download job audio ({au_code}): {resp_bytes.decode('utf-8', errors='replace')}",
                file=sys.stderr,
            )
            raise typer.Exit(code=1)
    elif status != 200:
        print(
            f"[error] Radio synthesis failed ({status}): {resp_bytes.decode('utf-8', errors='replace')}",
            file=sys.stderr,
        )
        raise typer.Exit(code=1)

    if output == "-":
        sys.stdout.buffer.write(resp_bytes)
        sys.stdout.buffer.flush()
    else:
        out_path = Path(os.path.expanduser(output or f"broadcast.{fmt_clean}"))
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(resp_bytes)
        print(f"Wrote {out_path} ({len(resp_bytes)} bytes)")


def main():
    cli()
