from pathlib import Path
from rkllm.RKLLM import RKLLM
from rkllm.types import LLMCallState
from rkllm.types import LLMResultCallback
from rkllm.types import RKLLMCheckpointParam
from typing import Annotated
import ctypes
import os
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


def resolve_model_path(model: str, model_file: str | None = None) -> tuple[str, bool]:
    local_path = Path(model)
    if local_path.is_file():
        return str(local_path), True

    from huggingface_hub import hf_hub_download
    from huggingface_hub import list_repo_files

    selected = model_file
    if selected is None:
        for file in list_repo_files(model):
            if file.endswith(".rkllm"):
                selected = file
                if "opt-1" in file:
                    break
    if not selected:
        raise typer.BadParameter(f"No .rkllm model found in repository '{model}'.")
    return hf_hub_download(model, selected), False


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
    checkpoint_interval: Annotated[
        int,
        typer.Option(help="Token interval for prefix checkpoints (multiple of 128)."),
    ] = 128,
    checkpoint_max_count: Annotated[
        int,
        typer.Option(help="Maximum number of in-memory prefix checkpoints to keep."),
    ] = 2,
    use_hf_tokenizer: Annotated[
        bool,
        typer.Option(
            "--use-hf-tokenizer/--no-use-hf-tokenizer",
            help="Tokenize with Hugging Face AutoTokenizer instead of RKLLM's built-in tokenizer.",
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
):
    enabled_cpus_order = parse_cpu_order(cpu_order)
    model_path, is_local = resolve_model_path(model, model_file=model_file)

    tokenizer = None
    if use_hf_tokenizer:
        if is_local:
            raise typer.BadParameter(
                "--use-hf-tokenizer requires a Hugging Face repository ID or directory."
            )
        from transformers import AutoTokenizer

        tokenizer = AutoTokenizer.from_pretrained(model, trust_remote_code=True)

    checkpoint_params = None
    if checkpoint:
        checkpoint_params = RKLLMCheckpointParam(
            checkpoint_start_pos=0,
            checkpoint_interval=checkpoint_interval,
            max_checkpoint_count=checkpoint_max_count,
            checkpoint_tail_overwrite=True,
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
    checkpoint: Annotated[
        bool,
        typer.Option(
            "--checkpoint/--no-checkpoint",
            help="Enable v2.0.0 in-memory prefix checkpointing (recommended for Qwen3.5 / linear-attention models).",
        ),
    ] = False,
    checkpoint_interval: Annotated[
        int,
        typer.Option(help="Token interval for prefix checkpoints (multiple of 128)."),
    ] = 128,
    checkpoint_max_count: Annotated[
        int,
        typer.Option(help="Maximum number of in-memory prefix checkpoints to keep."),
    ] = 2,
    lora_model_path: Annotated[
        str | None,
        typer.Option(help="Optional path to a LoRA adapter file."),
    ] = None,
    prompt_cache_path: Annotated[
        str | None,
        typer.Option(help="Optional path to a saved prompt cache file to reuse."),
    ] = None,
    vision_model: Annotated[
        str | None,
        typer.Option(
            "--vision-model",
            envvar="RKLLM_VISION_MODEL",
            help="Optional path to a matching .rknn vision encoder model for multimodal image/photo input.",
        ),
    ] = None,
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
            help="Keep .rknn vision encoder resident in RAM (use --no-vision-keep-loaded to load on demand and save RAM).",
        ),
    ] = True,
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
    web_fetch: Annotated[
        bool,
        typer.Option(
            "--web-fetch/--no-web-fetch",
            help="Enable SSRF-hardened POST /v1/tools/fetch endpoint for WebUI web_fetch tool.",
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
    from rkllm.config import load_serve_config
    from rkllm.server import create_app
    from rkllm.server import RKLLMServerEngine
    from rkllm.server import ServerConfig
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
        if level > logging.DEBUG:
            access_logger = logging.getLogger("uvicorn.access")
            if not any(
                isinstance(f, _HealthAccessLogFilter) for f in access_logger.filters
            ):
                access_logger.addFilter(_HealthAccessLogFilter())

    def _from_cli(param_name: str) -> bool:
        return ctx.get_parameter_source(param_name) == ParameterSource.COMMANDLINE

    if config:
        try:
            file_cfg = load_serve_config(config)
        except ConfigError as exc:
            raise typer.BadParameter(str(exc)) from exc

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
        eff_webui = (
            webui if (_from_cli("webui") or file_cfg.webui is None) else file_cfg.webui
        )
        eff_webui_dir = (
            webui_dir
            if (_from_cli("webui_dir") or file_cfg.webui_dir is None)
            else file_cfg.webui_dir
        )
        eff_web_fetch = (
            web_fetch
            if (_from_cli("web_fetch") or file_cfg.web_fetch is None)
            else file_cfg.web_fetch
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
            embed_flash=selected_profile.embed_flash,
            enabled_cpus_order=selected_profile.enabled_cpus_order,
            enable_thinking=selected_profile.enable_thinking,
            checkpoint=selected_profile.checkpoint,
            checkpoint_interval=selected_profile.checkpoint_interval,
            checkpoint_max_count=selected_profile.checkpoint_max_count,
            lora_model_path=selected_profile.lora_model_path,
            prompt_cache_path=selected_profile.prompt_cache_path,
            vision_model_path=selected_profile.vision_model_path,
            vision_core_num=selected_profile.vision_core_num,
            vision_keep_loaded=selected_profile.vision_keep_loaded,
            base_domain_id=selected_profile.base_domain_id,
            image_start=selected_profile.image_start,
            image_end=selected_profile.image_end,
            image_content=selected_profile.image_content,
            api_key=eff_api_key,
            webui_dir=eff_webui_dir if eff_webui else None,
            enable_web_fetch=eff_web_fetch,
            enable_pyodide_cache=eff_pyodide_cache,
            pyodide_cache_dir=eff_pyodide_cache_dir,
            pyodide_max_cache_mb=eff_pyodide_max_cache_mb,
            show_perf=eff_perf,
            trace_file=eff_trace_file,
            models=file_cfg.models,
        )
        engine = RKLLMServerEngine(server_cfg)
        app = create_app(engine)
        uvicorn.run(app, host=eff_host, port=eff_port, log_level=eff_log_level)
        return

    if not model:
        raise typer.BadParameter(
            "Provide a MODEL path/repo or pass --config <rkllm.toml>."
        )

    enabled_cpus_order = parse_cpu_order(cpu_order)
    model_path, is_local = resolve_model_path(model, model_file=model_file)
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
        embed_flash=1 if embed_flash else 0,
        enabled_cpus_order=enabled_cpus_order,
        enable_thinking=thinking,
        checkpoint=checkpoint,
        checkpoint_interval=checkpoint_interval,
        checkpoint_max_count=checkpoint_max_count,
        lora_model_path=lora_model_path,
        prompt_cache_path=prompt_cache_path,
        vision_model_path=vision_model,
        vision_core_num=vision_core_num,
        vision_keep_loaded=vision_keep_loaded,
        image_start=image_start,
        image_end=image_end,
        image_content=image_content,
        api_key=api_key,
        webui_dir=webui_dir if webui else None,
        enable_web_fetch=web_fetch,
        enable_pyodide_cache=pyodide_cache,
        pyodide_cache_dir=pyodide_cache_dir,
        pyodide_max_cache_mb=pyodide_max_cache_mb,
        show_perf=perf,
        trace_file=trace_file,
    )
    _configure_server_logging(log_level)
    engine = RKLLMServerEngine(server_cfg)
    app = create_app(engine)
    uvicorn.run(app, host=host, port=port, log_level=log_level)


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


def main():
    cli()
