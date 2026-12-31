from dataclasses import dataclass
from dataclasses import field
from pathlib import Path
from rkllm.chat import is_qwen3_5_model
from rkllm.chat import resolve_chat_template
from rkllm.vision import RKNNVisionModelSpec
from rkllm.web_fetch import ALLOWED_WEB_FETCH_BACKENDS
from rkllm.web_fetch import ALLOWED_WEB_SEARCH_BACKENDS
from rkllm.web_fetch import normalize_web_search_browser_engines
from rkllm.web_fetch import normalize_web_search_region
from rkllm.web_fetch import WebFetchError
from typing import Any
from urllib.parse import urlparse
import json
import os
import re
import tomllib


def enable_hf_offline_env() -> None:
    """Enforce Hugging Face / Transformers offline environment variables."""
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"


def discover_models_dir(models_dir: str | Path) -> dict[str, "ModelProfile"]:
    """Auto-discover `.rkllm` models in a directory and pair matching `*-vision*.rknn` encoders."""
    root = Path(os.path.expanduser(str(models_dir))).resolve()
    if not root.is_dir():
        raise ConfigError(f"Models directory not found: '{root}'")

    rkllm_files = sorted(
        p for p in root.iterdir() if p.is_file() and p.suffix == ".rkllm"
    )
    if not rkllm_files:
        raise ConfigError(f"No .rkllm model files found in '{root}'")

    rknn_files = sorted(
        p for p in root.iterdir() if p.is_file() and p.suffix == ".rknn"
    )

    def _match_vision_all(rkllm_path: Path) -> list[str]:
        stem = rkllm_path.stem.lower()
        exact = [
            str(rknn)
            for rknn in rknn_files
            if rknn.stem.lower().startswith(f"{stem}-vision")
            or rknn.stem.lower().startswith(f"{stem}_vision")
        ]
        if exact:
            return exact
        prefix_match = [
            str(rknn) for rknn in rknn_files if rknn.stem.lower().startswith(stem)
        ]
        if prefix_match:
            return prefix_match
        # Fallback: match shared prefix token (e.g. qwen3.5-4b-w4a16 -> qwen3.5-4b-vision.rknn)
        prefix = stem.split("-")[0]
        if prefix:
            candidates = [
                str(rknn)
                for rknn in rknn_files
                if "vision" in rknn.stem.lower()
                and rknn.stem.lower().startswith(prefix)
            ]
            if candidates:
                return candidates
        return []

    profiles: dict[str, ModelProfile] = {}
    for rkllm_path in rkllm_files:
        model_id = rkllm_path.stem
        if model_id in profiles:
            continue
        matched_visions = _match_vision_all(rkllm_path)
        profiles[model_id] = ModelProfile(
            model_name=model_id,
            model_path=str(rkllm_path),
            vision_model_path=matched_visions[0] if matched_visions else None,
            vision_model_paths=matched_visions,
        )
    return profiles


def resolve_checkpoint_enabled(requested: bool | None, model_hint: str) -> bool:
    """Resolve effective in-memory prefix checkpointing setting.

    When `requested` is None (auto), enables checkpointing for Qwen3.5 / Ornith
    hybrid linear-attention models so multi-turn prompt prefixes are reused.
    """
    if requested is not None:
        return bool(requested)
    return is_qwen3_5_model(model_hint)


class ConfigError(ValueError):
    """Raised when an RKLLM configuration file is missing or invalid."""


def normalize_cpu_order(value: Any) -> list[int] | None:
    if value is None:
        return None
    if isinstance(value, str):
        if not value.strip():
            return None
        try:
            cpus = [int(part.strip()) for part in value.split(",") if part.strip()]
        except ValueError as exc:
            raise ConfigError(
                "cpu_order must be a comma-separated list of integers or list of ints, e.g. '4,5,6,7'"
            ) from exc
    elif isinstance(value, list):
        if not value:
            return None
        cpus = []
        for item in value:
            if isinstance(item, bool) or not isinstance(item, int):
                raise ConfigError("cpu_order list entries must be integers")
            cpus.append(item)
    else:
        raise ConfigError("cpu_order must be a string or list of integers")

    if not cpus or len(cpus) > 8:
        raise ConfigError("cpu_order must contain between 1 and 8 CPU IDs")
    if len(set(cpus)) != len(cpus):
        raise ConfigError("cpu_order must not contain duplicate CPU IDs")
    if any(cpu < 0 or cpu > 31 for cpu in cpus):
        raise ConfigError("CPU IDs in cpu_order must be between 0 and 31")
    return cpus


def _resolve_path_value(
    raw: str | None,
    base_dir: Path,
    *,
    allow_hf_repo: bool = False,
) -> str | None:
    if raw is None:
        return None
    val = str(raw).strip()
    if not val:
        return None
    expanded = Path(os.path.expanduser(val))
    if expanded.is_absolute():
        return str(expanded)
    candidate = (base_dir / expanded).resolve()
    if not allow_hf_repo:
        return str(candidate)
    if candidate.exists() or val.startswith(("./", "../")) or val.endswith(".rkllm"):
        return str(candidate)
    return val


@dataclass
class ModelProfile:
    model_name: str
    model_path: str
    model_file: str | None = None
    chat_template: str = "auto"
    tokenizer: str | None = None
    max_context_len: int = 8192
    max_new_tokens: int = -1
    top_k: int = 20
    top_p: float = 0.95
    temperature: float = 0.7
    repeat_penalty: float = 1.0
    frequency_penalty: float = 0.0
    presence_penalty: float = 0.0
    thinking_top_k: int | None = None
    thinking_top_p: float | None = None
    thinking_temperature: float | None = None
    thinking_presence_penalty: float | None = None
    embed_flash: int = 1
    enabled_cpus_order: list[int] | None = None
    enable_thinking: bool = False
    prefix_cache: bool = True
    checkpoint: bool | None = None
    checkpoint_start_pos: int = 0
    checkpoint_interval: int = 128
    checkpoint_max_count: int = 4
    checkpoint_tail_overwrite: bool = True
    lora_model_path: str | None = None
    prompt_cache_path: str | None = None
    vision_model_path: str | None = None
    vision_model_paths: list[str] = field(default_factory=list)
    vision_model_specs: list[RKNNVisionModelSpec] = field(default_factory=list)
    vision_mode: str = "auto"
    vision_core_num: int = 3
    vision_keep_loaded: bool = True
    vision_preload: bool | None = None
    vision_separated: bool = False
    audio_model_path: str | None = None
    audio_core_num: int = 3
    audio_keep_loaded: bool = True
    keep_loaded: bool = False
    estimated_mem_mb: int | None = None
    interactive: bool = True
    base_domain_id: int | None = None
    image_start: str | None = None
    image_end: str | None = None
    image_content: str | None = None
    audio_start: str | None = None
    audio_end: str | None = None
    audio_content: str | None = None
    trust_remote_code: bool = False


@dataclass
class ServeFileConfig:
    config_path: Path
    models: dict[str, ModelProfile] = field(default_factory=dict)
    default_model: str | None = None
    host: str | None = None
    port: int | None = None
    api_key: str | None = None
    trusted_proxies: list[str] = field(default_factory=list)
    trust_remote_code: bool | None = None
    cors_origins: list[str] | None = None
    cors_allow_credentials: bool | None = None
    cors_allow_methods: list[str] | None = None
    cors_allow_headers: list[str] | None = None
    cors_max_age: int | None = None
    webui: bool | None = None
    webui_dir: str | None = None
    webui_title: str | None = None
    web_fetch: bool | None = None
    web_fetch_backend: str | None = None
    web_search: bool | None = None
    web_search_backend: str | None = None
    web_search_browser_engines: tuple[str, ...] | None = None
    web_search_region: str | None = None
    web_search_searxng_url: str | None = None
    web_search_brave_api_key: str | None = None
    pdf_extract: bool | None = None
    pyodide_cache: bool | None = None
    pyodide_cache_dir: str | None = None
    pyodide_max_cache_mb: int | None = None
    server_pyodide: bool | None = None
    chromium_idle_timeout_s: int | None = None
    auto_prompt_cache: bool | None = None
    prompt_cache_dir: str | None = None
    prompt_cache_max_mb: int | None = None
    prompt_cache_min_chars: int | None = None
    jobs_dir: str | None = None
    jobs_max_count: int | None = None
    jobs_ttl_seconds: int | None = None
    max_queued_jobs: int | None = None
    batches_dir: str | None = None
    batches_max_gb: float | None = None
    batches_ttl_hours: float | None = None
    batches_upload_ttl_hours: float | None = None
    bookmarks_dir: str | None = None
    shortcuts_dir: str | None = None
    asr_backend: str | None = None
    asr_model_dir: str | None = None
    asr_vad_model: str | None = None
    asr_num_threads: int | None = None
    asr_max_concurrent: int | None = None
    asr_max_upload_mb: int | None = None
    asr_max_duration_sec: float | None = None
    asr_command: str | None = None
    asr_model: str | None = None
    asr_timeout_seconds: int | None = None
    tts_backend: str | None = None
    tts_models: dict[str, str] = field(default_factory=dict)
    tts_default_lang: str | None = None
    tts_quant: str | None = None
    tts_default_voice: str | None = None
    tts_voices: dict[str, str] = field(default_factory=dict)
    tts_max_concurrent: int | None = None
    tts_max_chars: int | None = None
    offline: bool | None = None
    tls_cert: str | None = None
    tls_key: str | None = None
    perf: bool | None = None
    log_level: str | None = None
    trace_file: str | None = None
    vision_models: list[str] = field(default_factory=list)
    vision_model_specs: list[RKNNVisionModelSpec] = field(default_factory=list)
    vision_mode: str | None = None
    vision_core_num: int | None = None
    vision_keep_loaded: bool | None = None
    vision_preload: bool | None = None
    vision_batch_max_mb: int | None = None
    memory_reserve_mb: int | None = None
    resident_models: str | None = None
    preload_models: list[str] = field(default_factory=list)
    preload_asr: bool | None = None
    preload_tts: bool | None = None


ALLOWED_VISION_MODES = ("auto", "coexist", "exclusive")

_CORS_METHOD_RE = re.compile(r"^[A-Z0-9-]+$")


def _strip_default_port(netloc: str, scheme: str) -> str:
    val = netloc.strip().lower()
    if scheme == "http" and val.endswith(":80"):
        return val[:-3]
    if scheme == "https" and val.endswith(":443"):
        return val[:-4]
    return val


def normalize_cors_origins(raw: Any) -> list[str] | None:
    """Normalize CORS allow-origins (`None` = default wildcard, `[]` = disabled, else explicit or `['*']`)."""
    if raw is None:
        return None
    if isinstance(raw, str):
        stripped = raw.strip()
        if not stripped or stripped.lower() == "none":
            return []
        raw_items: list[Any] = [part for part in stripped.split(",")]
    elif isinstance(raw, (list, tuple)):
        raw_items = list(raw)
    else:
        raise ConfigError(
            "server.cors_origins must be a list of origins or a comma-separated string."
        )

    cleaned: list[str] = []
    for item in raw_items:
        s = str(item or "").strip().rstrip("/")
        if not s or s.lower() == "none":
            continue
        if s == "*":
            if "*" not in cleaned:
                cleaned.append("*")
            continue
        if s.lower() == "null":
            raise ConfigError(
                "Invalid CORS origin 'null'; specify explicit http(s):// origins."
            )
        parsed = urlparse(s)
        scheme = parsed.scheme.lower()
        if (
            scheme not in ("http", "https")
            or not parsed.netloc
            or parsed.username is not None
            or parsed.password is not None
            or parsed.path
            or parsed.params
            or parsed.query
            or parsed.fragment
        ):
            raise ConfigError(
                f"Invalid CORS origin '{item}'; expected 'http(s)://host[:port]' or '*'."
            )
        try:
            _ = parsed.port
            host = parsed.hostname
        except ValueError as exc:
            raise ConfigError(f"Invalid port in CORS origin '{item}'.") from exc
        if not host:
            raise ConfigError(f"Invalid host in CORS origin '{item}'.")
        norm = f"{scheme}://{_strip_default_port(parsed.netloc, scheme)}"
        if norm not in cleaned:
            cleaned.append(norm)

    if "*" in cleaned and len(cleaned) > 1:
        raise ConfigError(
            "server.cors_origins cannot mix wildcard '*' with explicit origins."
        )
    return cleaned


def normalize_cors_methods(raw: Any) -> list[str] | None:
    """Normalize allowed CORS HTTP methods (`None` = middleware default)."""
    if raw is None:
        return None
    if isinstance(raw, str):
        raw_items: list[Any] = [part for part in raw.split(",")]
    elif isinstance(raw, (list, tuple)):
        raw_items = list(raw)
    else:
        raise ConfigError(
            "server.cors_allow_methods must be a list or comma-separated string."
        )
    out: list[str] = []
    for item in raw_items:
        tok = str(item or "").strip().upper()
        if not tok:
            continue
        if tok != "*" and not _CORS_METHOD_RE.fullmatch(tok):
            raise ConfigError(f"Invalid CORS HTTP method '{item}'.")
        if tok not in out:
            out.append(tok)
    return out or None


def normalize_cors_headers(raw: Any) -> list[str] | None:
    """Normalize allowed CORS request headers (`None` = middleware default)."""
    if raw is None:
        return None
    if isinstance(raw, str):
        raw_items: list[Any] = [part for part in raw.split(",")]
    elif isinstance(raw, (list, tuple)):
        raw_items = list(raw)
    else:
        raise ConfigError(
            "server.cors_allow_headers must be a list or comma-separated string."
        )
    out: list[str] = []
    for item in raw_items:
        tok = str(item or "").strip()
        if not tok:
            continue
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in tok):
            raise ConfigError("CORS header names must not contain control characters.")
        if tok not in out:
            out.append(tok)
    return out or None


def validate_cors_settings(
    origins: list[str] | None,
    *,
    allow_credentials: bool,
) -> None:
    if allow_credentials and (origins is None or "*" in origins):
        raise ConfigError(
            "cors_allow_credentials cannot be enabled with wildcard '*' origins; specify explicit cors_origins."
        )


def normalize_resident_models(value: Any) -> tuple[str, int]:
    """Normalize `resident_models` into `(mode, max_count)`.

    Returns `("single", 1)` for single-model mode, `("auto", 0)` for RAM-bounded
    automatic residency, or `("auto", N)` for an explicit cap `N >= 2`.
    """
    if value is None:
        return ("single", 1)
    if isinstance(value, bool):
        raise ConfigError(
            "Invalid resident_models boolean value; expected 'single', 'auto', or a positive integer."
        )
    if isinstance(value, int):
        if value < 0:
            raise ConfigError("resident_models integer must be >= 0.")
        if value == 0:
            return ("auto", 0)
        if value == 1:
            return ("single", 1)
        return ("auto", value)
    raw = str(value).strip().lower()
    if not raw or raw == "single":
        return ("single", 1)
    if raw == "auto":
        return ("auto", 0)
    try:
        num = int(raw)
    except ValueError as exc:
        raise ConfigError(
            f"Invalid resident_models '{value}'; expected 'single', 'auto', or a positive integer."
        ) from exc
    if num < 0:
        raise ConfigError("resident_models integer must be >= 0.")
    if num == 0:
        return ("auto", 0)
    if num == 1:
        return ("single", 1)
    return ("auto", num)


def normalize_vision_mode(value: Any) -> str:
    if value is None:
        return "auto"
    raw = str(value).strip().lower()
    if not raw:
        return "auto"
    if raw in ("separate", "offload"):
        return "exclusive"
    if raw not in ALLOWED_VISION_MODES:
        raise ConfigError(
            f"Invalid vision_mode '{value}'; expected one of: {', '.join(ALLOWED_VISION_MODES)}."
        )
    return raw


def _parse_vision_models_value(
    raw_value: Any,
    base_dir: Path,
    *,
    default_core_num: int = 3,
) -> tuple[list[str], list[RKNNVisionModelSpec]]:
    if raw_value is None:
        return [], []
    items = raw_value if isinstance(raw_value, list) else [raw_value]
    paths: list[str] = []
    specs: list[RKNNVisionModelSpec] = []
    for item in items:
        if isinstance(item, dict):
            raw_path = item.get("path") or item.get("model") or item.get("model_path")
            resolved = _resolve_path_value(
                str(raw_path) if raw_path is not None else None, base_dir
            )
            if not resolved:
                raise ConfigError("vision_models table entry is missing 'path'.")
            size_val = item.get("size")
            width_val = item.get("width", size_val)
            height_val = item.get("height", size_val)
            core_val = int(item.get("core_num", default_core_num))
            paths.append(resolved)
            specs.append(
                RKNNVisionModelSpec(
                    model_path=resolved,
                    width=int(width_val) if width_val is not None else None,
                    height=int(height_val) if height_val is not None else None,
                    core_num=core_val,
                )
            )
        else:
            resolved = _resolve_path_value(
                str(item) if item is not None else None, base_dir
            )
            if resolved:
                paths.append(resolved)
                specs.append(
                    RKNNVisionModelSpec(
                        model_path=resolved,
                        core_num=default_core_num,
                    )
                )
    return paths, specs


def _pick(
    entry: dict[str, Any], defaults: dict[str, Any], *keys: str, fallback: Any = None
) -> Any:
    for k in keys:
        if k in entry and entry[k] is not None:
            return entry[k]
    for k in keys:
        if k in defaults and defaults[k] is not None:
            return defaults[k]
    return fallback


def _as_embed_flash(val: Any) -> int:
    if isinstance(val, bool):
        return 1 if val else 0
    return 1 if int(val) else 0


def _parse_model_profile(
    model_id: str,
    entry: dict[str, Any],
    defaults: dict[str, Any],
    base_dir: Path,
    *,
    shared_vision_paths: list[str] | None = None,
    shared_vision_specs: list[RKNNVisionModelSpec] | None = None,
    shared_vision_mode: str | None = None,
    shared_vision_core_num: int | None = None,
    shared_vision_keep_loaded: bool | None = None,
    shared_vision_preload: bool | None = None,
) -> ModelProfile:
    raw_model = _pick(entry, defaults, "model", "model_path")
    if not isinstance(raw_model, str) or not raw_model.strip():
        raise ConfigError(
            f"Model '{model_id}' is missing required 'model' (or 'model_path') setting."
        )
    model_path = _resolve_path_value(raw_model, base_dir, allow_hf_repo=True)
    assert model_path is not None

    model_file = _pick(entry, defaults, "model_file")
    chat_template = str(_pick(entry, defaults, "chat_template", fallback="auto"))
    tokenizer_raw = _pick(entry, defaults, "tokenizer")
    tokenizer = (
        _resolve_path_value(str(tokenizer_raw), base_dir, allow_hf_repo=True)
        if tokenizer_raw is not None
        else None
    )

    try:
        resolve_chat_template(
            chat_template,
            f"{model_id} {model_path}",
            has_hf_tokenizer=(tokenizer is not None),
        )
    except ValueError as exc:
        raise ConfigError(f"Model '{model_id}': {exc}") from exc

    max_context_len = int(_pick(entry, defaults, "max_context_len", fallback=8192))
    if max_context_len <= 0:
        raise ConfigError(f"Model '{model_id}': max_context_len must be > 0.")

    raw_cpu = _pick(entry, defaults, "cpu_order", "enabled_cpus_order")
    cpus = normalize_cpu_order(raw_cpu)

    base_domain_raw = _pick(entry, defaults, "base_domain_id")
    base_domain_id = int(base_domain_raw) if base_domain_raw is not None else None

    lora_raw = _pick(entry, defaults, "lora_model_path", "lora_model")
    prompt_cache_raw = _pick(entry, defaults, "prompt_cache_path", "prompt_cache")
    vision_core_num = int(
        _pick(
            entry,
            defaults,
            "vision_core_num",
            fallback=(
                shared_vision_core_num if shared_vision_core_num is not None else 3
            ),
        )
    )
    vision_keep_loaded = bool(
        _pick(
            entry,
            defaults,
            "vision_keep_loaded",
            fallback=(
                shared_vision_keep_loaded
                if shared_vision_keep_loaded is not None
                else True
            ),
        )
    )
    raw_vision_preload = _pick(
        entry,
        defaults,
        "vision_preload",
        fallback=shared_vision_preload,
    )
    vision_preload = (
        bool(raw_vision_preload) if raw_vision_preload is not None else None
    )
    keep_loaded = bool(
        _pick(entry, defaults, "keep_loaded", "pin_in_memory", fallback=False)
    )
    raw_est_mem = _pick(entry, defaults, "estimated_mem_mb")
    estimated_mem_mb: int | None = None
    if raw_est_mem is not None:
        if isinstance(raw_est_mem, bool):
            raise ConfigError(
                f"Model '{model_id}': estimated_mem_mb must be a positive integer."
            )
        estimated_mem_mb = int(raw_est_mem)
        if estimated_mem_mb <= 0:
            raise ConfigError(
                f"Model '{model_id}': estimated_mem_mb must be > 0."
            )
    vision_mode = normalize_vision_mode(
        _pick(
            entry,
            defaults,
            "vision_mode",
            fallback=shared_vision_mode or "auto",
        )
    )
    vision_disabled = entry.get("vision") is False
    profile_vision_raw = _pick(
        entry, defaults, "vision_models", "vision_model", "vision_model_path"
    )
    vision_separated = False
    if vision_disabled:
        vision_model_paths = []
        vision_model_specs = []
    elif profile_vision_raw is not None:
        vision_model_paths, vision_model_specs = _parse_vision_models_value(
            profile_vision_raw,
            base_dir,
            default_core_num=vision_core_num,
        )
    elif shared_vision_paths:
        vision_model_paths = list(shared_vision_paths)
        vision_model_specs = list(shared_vision_specs or [])
        vision_separated = True
    else:
        vision_model_paths = []
        vision_model_specs = []

    vision_model_path = vision_model_paths[0] if vision_model_paths else None
    audio_raw = _pick(entry, defaults, "audio_model", "audio_model_path")

    thinking_top_k_raw = _pick(entry, defaults, "thinking_top_k")
    thinking_top_p_raw = _pick(entry, defaults, "thinking_top_p")
    thinking_temp_raw = _pick(entry, defaults, "thinking_temperature")
    thinking_pres_raw = _pick(entry, defaults, "thinking_presence_penalty")
    raw_checkpoint = _pick(entry, defaults, "checkpoint")
    resolved_checkpoint = resolve_checkpoint_enabled(
        bool(raw_checkpoint) if raw_checkpoint is not None else None,
        f"{model_id} {model_path}",
    )

    return ModelProfile(
        model_name=model_id,
        model_path=model_path,
        model_file=str(model_file) if model_file is not None else None,
        chat_template=chat_template,
        tokenizer=tokenizer,
        max_context_len=max_context_len,
        max_new_tokens=int(_pick(entry, defaults, "max_new_tokens", fallback=-1)),
        top_k=int(_pick(entry, defaults, "top_k", fallback=20)),
        top_p=float(_pick(entry, defaults, "top_p", fallback=0.95)),
        temperature=float(_pick(entry, defaults, "temperature", fallback=0.7)),
        repeat_penalty=float(_pick(entry, defaults, "repeat_penalty", fallback=1.0)),
        frequency_penalty=float(
            _pick(entry, defaults, "frequency_penalty", fallback=0.0)
        ),
        presence_penalty=float(
            _pick(entry, defaults, "presence_penalty", fallback=0.0)
        ),
        thinking_top_k=(
            int(thinking_top_k_raw) if thinking_top_k_raw is not None else None
        ),
        thinking_top_p=(
            float(thinking_top_p_raw) if thinking_top_p_raw is not None else None
        ),
        thinking_temperature=(
            float(thinking_temp_raw) if thinking_temp_raw is not None else None
        ),
        thinking_presence_penalty=(
            float(thinking_pres_raw) if thinking_pres_raw is not None else None
        ),
        embed_flash=_as_embed_flash(_pick(entry, defaults, "embed_flash", fallback=1)),
        enabled_cpus_order=cpus,
        enable_thinking=bool(
            _pick(entry, defaults, "thinking", "enable_thinking", fallback=False)
        ),
        prefix_cache=bool(_pick(entry, defaults, "prefix_cache", fallback=True)),
        checkpoint=resolved_checkpoint,
        checkpoint_start_pos=int(
            _pick(entry, defaults, "checkpoint_start_pos", fallback=0)
        ),
        checkpoint_interval=int(
            _pick(entry, defaults, "checkpoint_interval", fallback=128)
        ),
        checkpoint_max_count=int(
            _pick(entry, defaults, "checkpoint_max_count", fallback=4)
        ),
        checkpoint_tail_overwrite=bool(
            _pick(entry, defaults, "checkpoint_tail_overwrite", fallback=True)
        ),
        lora_model_path=_resolve_path_value(lora_raw, base_dir),
        prompt_cache_path=_resolve_path_value(prompt_cache_raw, base_dir),
        vision_model_path=vision_model_path,
        vision_model_paths=vision_model_paths,
        vision_model_specs=vision_model_specs,
        vision_mode=vision_mode,
        vision_core_num=vision_core_num,
        vision_keep_loaded=vision_keep_loaded,
        vision_preload=vision_preload,
        vision_separated=vision_separated,
        audio_model_path=_resolve_path_value(audio_raw, base_dir),
        audio_core_num=int(_pick(entry, defaults, "audio_core_num", fallback=3)),
        audio_keep_loaded=bool(
            _pick(entry, defaults, "audio_keep_loaded", fallback=True)
        ),
        keep_loaded=keep_loaded,
        estimated_mem_mb=estimated_mem_mb,
        interactive=bool(
            _pick(entry, defaults, "interactive", "interactive_chat", fallback=True)
        ),
        base_domain_id=base_domain_id,
        image_start=_pick(entry, defaults, "image_start"),
        image_end=_pick(entry, defaults, "image_end"),
        image_content=_pick(entry, defaults, "image_content"),
        audio_start=_pick(entry, defaults, "audio_start"),
        audio_end=_pick(entry, defaults, "audio_end"),
        audio_content=_pick(entry, defaults, "audio_content"),
        trust_remote_code=bool(
            _pick(entry, defaults, "trust_remote_code", fallback=False)
        ),
    )


def load_serve_config(path: str | Path) -> ServeFileConfig:
    """Load an RKLLM TOML or JSON server configuration file."""
    cfg_path = Path(os.path.expanduser(str(path))).resolve()
    if not cfg_path.is_file():
        raise ConfigError(f"Configuration file not found: {cfg_path}")

    raw_bytes = cfg_path.read_bytes()
    try:
        if cfg_path.suffix.lower() == ".json":
            data = json.loads(raw_bytes.decode("utf-8"))
        else:
            data = tomllib.loads(raw_bytes.decode("utf-8"))
    except Exception as exc:
        raise ConfigError(f"Failed to parse config file '{cfg_path}': {exc}") from exc

    if not isinstance(data, dict):
        raise ConfigError(
            f"Config file '{cfg_path}' must contain a top-level table/object."
        )

    base_dir = cfg_path.parent
    server_sec = data.get("server") or {}
    defaults_sec = data.get("defaults") or {}
    vision_sec = data.get("vision") or {}
    if not isinstance(server_sec, dict):
        raise ConfigError("[server] section must be a table.")
    if not isinstance(defaults_sec, dict):
        raise ConfigError("[defaults] section must be a table.")
    if not isinstance(vision_sec, dict):
        raise ConfigError("[vision] section must be a table.")

    raw_vision_core = (
        vision_sec.get("core_num")
        if "core_num" in vision_sec
        else (
            vision_sec.get("vision_core_num")
            if "vision_core_num" in vision_sec
            else server_sec.get("vision_core_num")
        )
    )
    eff_vision_core_num = int(raw_vision_core) if raw_vision_core is not None else None

    raw_vision_keep = (
        vision_sec.get("keep_loaded")
        if "keep_loaded" in vision_sec
        else (
            vision_sec.get("vision_keep_loaded")
            if "vision_keep_loaded" in vision_sec
            else server_sec.get("vision_keep_loaded")
        )
    )
    eff_vision_keep_loaded = (
        bool(raw_vision_keep) if raw_vision_keep is not None else None
    )

    raw_vision_preload = (
        vision_sec.get("preload")
        if "preload" in vision_sec
        else (
            vision_sec.get("vision_preload")
            if "vision_preload" in vision_sec
            else server_sec.get("vision_preload")
        )
    )
    eff_vision_preload = (
        bool(raw_vision_preload) if raw_vision_preload is not None else None
    )

    raw_vision_mode = (
        vision_sec.get("mode")
        if "mode" in vision_sec
        else (
            vision_sec.get("vision_mode")
            if "vision_mode" in vision_sec
            else server_sec.get("vision_mode")
        )
    )
    eff_vision_mode = (
        normalize_vision_mode(raw_vision_mode) if raw_vision_mode is not None else None
    )

    raw_vision_batch_mb = (
        vision_sec.get("batch_max_mb")
        if "batch_max_mb" in vision_sec
        else (
            vision_sec.get("vision_batch_max_mb")
            if "vision_batch_max_mb" in vision_sec
            else server_sec.get("vision_batch_max_mb")
        )
    )
    eff_vision_batch_max_mb = (
        int(raw_vision_batch_mb) if raw_vision_batch_mb is not None else None
    )

    raw_shared_vision = None
    for key in (
        "models",
        "vision_models",
        "model",
        "vision_model",
        "vision_model_path",
    ):
        if key in vision_sec and vision_sec[key] is not None:
            raw_shared_vision = vision_sec[key]
            break
    if raw_shared_vision is None:
        for key in ("vision_models", "vision_model", "vision_model_path"):
            if key in server_sec and server_sec[key] is not None:
                raw_shared_vision = server_sec[key]
                break

    shared_vision_paths, shared_vision_specs = _parse_vision_models_value(
        raw_shared_vision,
        base_dir,
        default_core_num=eff_vision_core_num if eff_vision_core_num is not None else 3,
    )

    raw_models = data.get("models")
    models: dict[str, ModelProfile] = {}

    if isinstance(raw_models, dict):
        for model_id, entry in raw_models.items():
            if not isinstance(entry, dict):
                raise ConfigError(f"Model entry '{model_id}' must be a table.")
            mid = str(model_id).strip()
            if not mid:
                raise ConfigError("Model ID cannot be empty.")
            models[mid] = _parse_model_profile(
                mid,
                entry,
                defaults_sec,
                base_dir,
                shared_vision_paths=shared_vision_paths,
                shared_vision_specs=shared_vision_specs,
                shared_vision_mode=eff_vision_mode,
                shared_vision_core_num=eff_vision_core_num,
                shared_vision_keep_loaded=eff_vision_keep_loaded,
                shared_vision_preload=eff_vision_preload,
            )
    elif isinstance(raw_models, list):
        for idx, entry in enumerate(raw_models):
            if not isinstance(entry, dict):
                raise ConfigError(f"models[{idx}] must be a table.")
            mid_raw = entry.get("id") or entry.get("name") or entry.get("model_name")
            if not isinstance(mid_raw, str) or not mid_raw.strip():
                raise ConfigError(
                    f"models[{idx}] is missing required 'id' (or 'name') field."
                )
            mid = mid_raw.strip()
            if mid in models:
                raise ConfigError(f"Duplicate model ID '{mid}' in config.")
            models[mid] = _parse_model_profile(
                mid,
                entry,
                defaults_sec,
                base_dir,
                shared_vision_paths=shared_vision_paths,
                shared_vision_specs=shared_vision_specs,
                shared_vision_mode=eff_vision_mode,
                shared_vision_core_num=eff_vision_core_num,
                shared_vision_keep_loaded=eff_vision_keep_loaded,
                shared_vision_preload=eff_vision_preload,
            )
    else:
        raise ConfigError(
            "Config file must define at least one model under [models.<id>] or [[models]]."
        )

    if not models:
        raise ConfigError("Config file must define at least one model.")

    default_model = server_sec.get("default_model") or data.get("default_model")
    if default_model is not None:
        default_model = str(default_model).strip()
        if default_model not in models:
            raise ConfigError(
                f"default_model '{default_model}' is not defined in [models]. "
                f"Available: {', '.join(models.keys())}"
            )
    else:
        default_model = next(iter(models.keys()))

    raw_web_fetch_backend = server_sec.get("web_fetch_backend")
    eff_web_fetch_backend: str | None = None
    if raw_web_fetch_backend is not None and str(raw_web_fetch_backend).strip():
        eff_web_fetch_backend = str(raw_web_fetch_backend).strip().lower()
        if eff_web_fetch_backend not in ALLOWED_WEB_FETCH_BACKENDS:
            raise ConfigError(
                f"Invalid server.web_fetch_backend '{raw_web_fetch_backend}'; "
                f"expected one of: {', '.join(ALLOWED_WEB_FETCH_BACKENDS)}."
            )

    raw_web_search_backend = server_sec.get("web_search_backend")
    eff_web_search_backend: str | None = None
    if raw_web_search_backend is not None and str(raw_web_search_backend).strip():
        eff_web_search_backend = str(raw_web_search_backend).strip().lower()
        if eff_web_search_backend not in ALLOWED_WEB_SEARCH_BACKENDS:
            raise ConfigError(
                f"Invalid server.web_search_backend '{raw_web_search_backend}'; "
                f"expected one of: {', '.join(ALLOWED_WEB_SEARCH_BACKENDS)}."
            )

    raw_searxng_url = server_sec.get("web_search_searxng_url")
    eff_searxng_url = (
        str(raw_searxng_url).strip()
        if raw_searxng_url is not None and str(raw_searxng_url).strip()
        else None
    )
    raw_brave_key = server_sec.get("web_search_brave_api_key")
    eff_brave_key = (
        str(raw_brave_key).strip()
        if raw_brave_key is not None and str(raw_brave_key).strip()
        else None
    )
    raw_browser_engines = server_sec.get("web_search_browser_engines")
    eff_browser_engines: tuple[str, ...] | None = None
    if raw_browser_engines is not None:
        if isinstance(raw_browser_engines, str) and not raw_browser_engines.strip():
            eff_browser_engines = None
        elif isinstance(raw_browser_engines, list) and not raw_browser_engines:
            eff_browser_engines = None
        else:
            try:
                eff_browser_engines = normalize_web_search_browser_engines(
                    raw_browser_engines
                )
            except WebFetchError as exc:
                raise ConfigError(exc.message) from exc
    raw_search_region = server_sec.get("web_search_region")
    eff_search_region: str | None = None
    if raw_search_region is not None and str(raw_search_region).strip():
        try:
            eff_search_region = normalize_web_search_region(str(raw_search_region))
        except WebFetchError as exc:
            raise ConfigError(exc.message) from exc

    raw_trusted_proxies = server_sec.get("trusted_proxies")
    eff_trusted_proxies: list[str] = []
    if isinstance(raw_trusted_proxies, list):
        eff_trusted_proxies = [
            str(p).strip() for p in raw_trusted_proxies if str(p).strip()
        ]
    elif isinstance(raw_trusted_proxies, str) and raw_trusted_proxies.strip():
        eff_trusted_proxies = [
            p.strip() for p in raw_trusted_proxies.split(",") if p.strip()
        ]

    raw_trust_remote = (
        server_sec.get("trust_remote_code")
        if "trust_remote_code" in server_sec
        else defaults_sec.get("trust_remote_code")
    )
    eff_trust_remote_code = (
        bool(raw_trust_remote) if raw_trust_remote is not None else None
    )

    eff_cors_origins: list[str] | None = None
    if "cors_origins" in server_sec and server_sec["cors_origins"] is not None:
        eff_cors_origins = normalize_cors_origins(server_sec["cors_origins"])

    eff_cors_allow_credentials: bool | None = None
    if (
        "cors_allow_credentials" in server_sec
        and server_sec["cors_allow_credentials"] is not None
    ):
        raw_cred = server_sec["cors_allow_credentials"]
        if not isinstance(raw_cred, bool):
            raise ConfigError("server.cors_allow_credentials must be a boolean.")
        eff_cors_allow_credentials = raw_cred

    eff_cors_allow_methods: list[str] | None = None
    if (
        "cors_allow_methods" in server_sec
        and server_sec["cors_allow_methods"] is not None
    ):
        eff_cors_allow_methods = normalize_cors_methods(
            server_sec["cors_allow_methods"]
        )

    eff_cors_allow_headers: list[str] | None = None
    if (
        "cors_allow_headers" in server_sec
        and server_sec["cors_allow_headers"] is not None
    ):
        eff_cors_allow_headers = normalize_cors_headers(
            server_sec["cors_allow_headers"]
        )

    eff_cors_max_age: int | None = None
    if "cors_max_age" in server_sec and server_sec["cors_max_age"] is not None:
        raw_age = server_sec["cors_max_age"]
        if isinstance(raw_age, bool):
            raise ConfigError("server.cors_max_age must be an integer >= 0.")
        try:
            eff_cors_max_age = int(raw_age)
        except (TypeError, ValueError) as exc:
            raise ConfigError("server.cors_max_age must be an integer >= 0.") from exc
        if eff_cors_max_age < 0:
            raise ConfigError("server.cors_max_age must be >= 0.")

    if eff_cors_allow_credentials:
        validate_cors_settings(eff_cors_origins, allow_credentials=True)

    def _resolve_model_or_hf(raw_val: Any) -> str | None:
        if raw_val is None:
            return None
        s = str(raw_val).strip()
        if not s:
            return None
        if s.startswith("hf://"):
            return s
        return _resolve_path_value(s, base_dir)

    raw_tts_backend = server_sec.get("tts_backend")
    eff_tts_backend: str | None = None
    if raw_tts_backend is not None and str(raw_tts_backend).strip():
        eff_tts_backend = str(raw_tts_backend).strip().lower()
        if eff_tts_backend not in ("auto", "phonon", "none"):
            raise ConfigError(
                f"Invalid server.tts_backend '{raw_tts_backend}'; expected auto, phonon, or none."
            )

    raw_tts_quant = server_sec.get("tts_quant")
    eff_tts_quant: str | None = None
    if raw_tts_quant is not None and str(raw_tts_quant).strip():
        eff_tts_quant = str(raw_tts_quant).strip().lower()
        if eff_tts_quant not in ("q8", "f16"):
            raise ConfigError(
                f"Invalid server.tts_quant '{raw_tts_quant}'; expected q8 or f16."
            )

    eff_tts_models: dict[str, str] = {}
    raw_tts_models = server_sec.get("tts_models")
    if raw_tts_models is not None:
        if not isinstance(raw_tts_models, dict):
            raise ConfigError(
                "server.tts_models must be a mapping of language -> URI/path."
            )
        for k, v in raw_tts_models.items():
            lang_key = str(k).strip().lower()
            resolved_src = _resolve_model_or_hf(v)
            if not lang_key or not resolved_src:
                raise ConfigError(
                    "server.tts_models entries must have non-empty language and model source."
                )
            eff_tts_models[lang_key] = resolved_src

    eff_tts_voices: dict[str, str] = {}
    raw_tts_voices = server_sec.get("tts_voices")
    if raw_tts_voices is not None:
        if not isinstance(raw_tts_voices, dict):
            raise ConfigError(
                "server.tts_voices must be a mapping of voice_name -> path."
            )
        for k, v in raw_tts_voices.items():
            v_key = str(k).strip()
            resolved_voice = _resolve_path_value(v, base_dir)
            if not v_key or not resolved_voice:
                raise ConfigError(
                    "server.tts_voices entries must have non-empty voice name and path."
                )
            eff_tts_voices[v_key] = resolved_voice

    eff_tts_max_concurrent: int | None = None
    if "tts_max_concurrent" in server_sec:
        eff_tts_max_concurrent = int(server_sec["tts_max_concurrent"])
        if eff_tts_max_concurrent < 1:
            raise ConfigError("server.tts_max_concurrent must be >= 1.")

    eff_tts_max_chars: int | None = None
    if "tts_max_chars" in server_sec:
        eff_tts_max_chars = int(server_sec["tts_max_chars"])
        if eff_tts_max_chars < 1:
            raise ConfigError("server.tts_max_chars must be >= 1.")

    eff_memory_reserve_mb: int | None = None
    if "memory_reserve_mb" in server_sec and server_sec["memory_reserve_mb"] is not None:
        raw_reserve = server_sec["memory_reserve_mb"]
        if isinstance(raw_reserve, bool):
            raise ConfigError("server.memory_reserve_mb must be an integer >= 0.")
        eff_memory_reserve_mb = int(raw_reserve)
        if eff_memory_reserve_mb < 0:
            raise ConfigError("server.memory_reserve_mb must be >= 0.")

    eff_resident_models: str | None = None
    if "resident_models" in server_sec and server_sec["resident_models"] is not None:
        res_mode, res_cap = normalize_resident_models(server_sec["resident_models"])
        if res_mode == "single":
            eff_resident_models = "single"
        elif res_cap == 0:
            eff_resident_models = "auto"
        else:
            eff_resident_models = str(res_cap)

    eff_preload_models: list[str] = []
    raw_preload_models = server_sec.get("preload_models")
    if raw_preload_models is not None:
        if isinstance(raw_preload_models, list):
            eff_preload_models = [
                str(m).strip() for m in raw_preload_models if str(m).strip()
            ]
        elif isinstance(raw_preload_models, str):
            eff_preload_models = [
                m.strip() for m in raw_preload_models.split(",") if m.strip()
            ]
        else:
            raise ConfigError(
                "server.preload_models must be a list of model IDs or a comma-separated string."
            )
        for mid in eff_preload_models:
            if mid not in models:
                raise ConfigError(
                    f"server.preload_models entry '{mid}' is not defined in [models]. "
                    f"Available: {', '.join(models.keys())}"
                )

    eff_preload_asr = (
        bool(server_sec["preload_asr"]) if "preload_asr" in server_sec else None
    )
    eff_preload_tts = (
        bool(server_sec["preload_tts"]) if "preload_tts" in server_sec else None
    )

    return ServeFileConfig(
        config_path=cfg_path,
        models=models,
        default_model=default_model,
        host=str(server_sec["host"]) if "host" in server_sec else None,
        port=int(server_sec["port"]) if "port" in server_sec else None,
        api_key=str(server_sec["api_key"]) if server_sec.get("api_key") else None,
        trusted_proxies=eff_trusted_proxies,
        trust_remote_code=eff_trust_remote_code,
        cors_origins=eff_cors_origins,
        cors_allow_credentials=eff_cors_allow_credentials,
        cors_allow_methods=eff_cors_allow_methods,
        cors_allow_headers=eff_cors_allow_headers,
        cors_max_age=eff_cors_max_age,
        webui=bool(server_sec["webui"]) if "webui" in server_sec else None,
        webui_dir=_resolve_path_value(server_sec.get("webui_dir"), base_dir),
        webui_title=(
            str(server_sec["webui_title"]).strip()
            if server_sec.get("webui_title") is not None
            and str(server_sec["webui_title"]).strip()
            else None
        ),
        web_fetch=bool(server_sec["web_fetch"]) if "web_fetch" in server_sec else None,
        web_fetch_backend=eff_web_fetch_backend,
        web_search=(
            bool(server_sec["web_search"]) if "web_search" in server_sec else None
        ),
        web_search_backend=eff_web_search_backend,
        web_search_browser_engines=eff_browser_engines,
        web_search_region=eff_search_region,
        web_search_searxng_url=eff_searxng_url,
        web_search_brave_api_key=eff_brave_key,
        pdf_extract=(
            bool(server_sec["pdf_extract"]) if "pdf_extract" in server_sec else None
        ),
        pyodide_cache=(
            bool(server_sec["pyodide_cache"]) if "pyodide_cache" in server_sec else None
        ),
        pyodide_cache_dir=_resolve_path_value(
            server_sec.get("pyodide_cache_dir"), base_dir
        ),
        pyodide_max_cache_mb=(
            int(server_sec["pyodide_max_cache_mb"])
            if "pyodide_max_cache_mb" in server_sec
            else None
        ),
        server_pyodide=(
            bool(server_sec["server_pyodide"])
            if "server_pyodide" in server_sec
            else None
        ),
        chromium_idle_timeout_s=(
            max(0, int(server_sec["chromium_idle_timeout_s"]))
            if "chromium_idle_timeout_s" in server_sec
            else None
        ),
        auto_prompt_cache=(
            bool(server_sec["auto_prompt_cache"])
            if "auto_prompt_cache" in server_sec
            else (
                bool(server_sec["prompt_cache"])
                if "prompt_cache" in server_sec
                else None
            )
        ),
        prompt_cache_dir=_resolve_path_value(
            server_sec.get("prompt_cache_dir"), base_dir
        ),
        prompt_cache_max_mb=(
            int(server_sec["prompt_cache_max_mb"])
            if "prompt_cache_max_mb" in server_sec
            else None
        ),
        prompt_cache_min_chars=(
            int(server_sec["prompt_cache_min_chars"])
            if "prompt_cache_min_chars" in server_sec
            else None
        ),
        jobs_dir=_resolve_path_value(server_sec.get("jobs_dir"), base_dir),
        jobs_max_count=(
            int(server_sec["jobs_max_count"])
            if "jobs_max_count" in server_sec
            else None
        ),
        jobs_ttl_seconds=(
            int(server_sec["jobs_ttl_seconds"])
            if "jobs_ttl_seconds" in server_sec
            else None
        ),
        max_queued_jobs=(
            int(server_sec["max_queued_jobs"])
            if "max_queued_jobs" in server_sec
            else None
        ),
        batches_dir=_resolve_path_value(server_sec.get("batches_dir"), base_dir),
        batches_max_gb=(
            float(server_sec["batches_max_gb"])
            if "batches_max_gb" in server_sec
            else None
        ),
        batches_ttl_hours=(
            float(server_sec["batches_ttl_hours"])
            if "batches_ttl_hours" in server_sec
            else None
        ),
        batches_upload_ttl_hours=(
            float(server_sec["batches_upload_ttl_hours"])
            if "batches_upload_ttl_hours" in server_sec
            else None
        ),
        bookmarks_dir=_resolve_path_value(server_sec.get("bookmarks_dir"), base_dir),
        shortcuts_dir=_resolve_path_value(server_sec.get("shortcuts_dir"), base_dir),
        asr_backend=(
            str(server_sec["asr_backend"]).strip().lower()
            if server_sec.get("asr_backend") is not None
            else None
        ),
        asr_model_dir=_resolve_path_value(server_sec.get("asr_model_dir"), base_dir),
        asr_vad_model=_resolve_path_value(server_sec.get("asr_vad_model"), base_dir),
        asr_num_threads=(
            int(server_sec["asr_num_threads"])
            if "asr_num_threads" in server_sec
            else None
        ),
        asr_max_concurrent=(
            int(server_sec["asr_max_concurrent"])
            if "asr_max_concurrent" in server_sec
            else None
        ),
        asr_max_upload_mb=(
            int(server_sec["asr_max_upload_mb"])
            if "asr_max_upload_mb" in server_sec
            else None
        ),
        asr_max_duration_sec=(
            float(server_sec["asr_max_duration_sec"])
            if "asr_max_duration_sec" in server_sec
            else None
        ),
        asr_command=(
            str(server_sec["asr_command"]).strip()
            if server_sec.get("asr_command") is not None
            and str(server_sec["asr_command"]).strip()
            else None
        ),
        asr_model=(
            str(server_sec["asr_model"]).strip()
            if server_sec.get("asr_model") is not None
            and str(server_sec["asr_model"]).strip()
            else None
        ),
        asr_timeout_seconds=(
            int(server_sec["asr_timeout_seconds"])
            if "asr_timeout_seconds" in server_sec
            else None
        ),
        tts_backend=eff_tts_backend,
        tts_models=eff_tts_models,
        tts_default_lang=(
            str(server_sec["tts_default_lang"]).strip().lower()
            if server_sec.get("tts_default_lang") is not None
            and str(server_sec["tts_default_lang"]).strip()
            else None
        ),
        tts_quant=eff_tts_quant,
        tts_default_voice=(
            str(server_sec["tts_default_voice"]).strip()
            if server_sec.get("tts_default_voice") is not None
            and str(server_sec["tts_default_voice"]).strip()
            else None
        ),
        tts_voices=eff_tts_voices,
        tts_max_concurrent=eff_tts_max_concurrent,
        tts_max_chars=eff_tts_max_chars,
        offline=bool(server_sec["offline"]) if "offline" in server_sec else None,
        tls_cert=_resolve_path_value(server_sec.get("tls_cert"), base_dir),
        tls_key=_resolve_path_value(server_sec.get("tls_key"), base_dir),
        perf=bool(server_sec["perf"]) if "perf" in server_sec else None,
        log_level=str(server_sec["log_level"]) if "log_level" in server_sec else None,
        trace_file=_resolve_path_value(server_sec.get("trace_file"), base_dir),
        vision_models=shared_vision_paths,
        vision_model_specs=shared_vision_specs,
        vision_mode=eff_vision_mode,
        vision_core_num=eff_vision_core_num,
        vision_keep_loaded=eff_vision_keep_loaded,
        vision_preload=eff_vision_preload,
        vision_batch_max_mb=eff_vision_batch_max_mb,
        memory_reserve_mb=eff_memory_reserve_mb,
        resident_models=eff_resident_models,
        preload_models=eff_preload_models,
        preload_asr=eff_preload_asr,
        preload_tts=eff_preload_tts,
    )
