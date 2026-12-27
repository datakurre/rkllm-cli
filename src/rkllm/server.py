from collections import deque
from collections.abc import AsyncIterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from contextlib import AsyncExitStack
from dataclasses import dataclass
from dataclasses import field
from fastapi import Depends
from fastapi import FastAPI
from fastapi import Header
from fastapi import HTTPException
from fastapi import Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.responses import HTMLResponse
from fastapi.responses import JSONResponse
from fastapi.responses import StreamingResponse
from pathlib import Path
from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field
from rkllm.chat import is_qwen3_5_model
from rkllm.chat import OutputStreamParser
from rkllm.chat import prepare_chat_prompt
from rkllm.chat import prepare_prompt_prefix
from rkllm.chat import resolve_chat_template
from rkllm.config import enable_hf_offline_env
from rkllm.config import ModelProfile
from rkllm.config import resolve_checkpoint_enabled
from rkllm.jobs import ChatJob
from rkllm.jobs import ChatJobManager
from rkllm.jobs import DEFAULT_JOBS_MAX_COUNT
from rkllm.jobs import DEFAULT_JOBS_TTL_SECONDS
from rkllm.jobs import DEFAULT_MAX_QUEUED_JOBS
from rkllm.jobs import JobQueueFullError
from rkllm.prompt_cache import common_prefix_len
from rkllm.prompt_cache import compute_model_cache_key
from rkllm.prompt_cache import DEFAULT_PROMPT_CACHE_MIN_CHARS
from rkllm.prompt_cache import normalize_reusable_prefix
from rkllm.prompt_cache import PromptCacheEntry
from rkllm.prompt_cache import PromptCacheManager
from rkllm.prompt_cache import PromptCacheMatch
from rkllm.pyodide_cache import PyodideAssetCache
from rkllm.pyodide_cache import PyodideCacheError
from rkllm.pdf_extract import PdfExtractError
from rkllm.pdf_extract import safe_pdf_extract
from rkllm.RKLLM import RKLLM
from rkllm.types import LLMCallState
from rkllm.types import RKLLMCheckpointParam
from rkllm.types import RKLLMSamplingParam
from rkllm.vision import decode_data_image_url
from rkllm.vision import default_image_tags
from rkllm.vision import DEFAULT_MAX_IMAGES_PER_REQUEST
from rkllm.vision import MultiModalImageBatch
from rkllm.vision import RKNNImageEncoder
from rkllm.vision import VisionError
from rkllm.web_fetch import DEFAULT_MAX_CHARS
from rkllm.web_fetch import safe_web_fetch
from rkllm.web_fetch import WebFetchError
from typing import Any
from urllib.parse import urlparse
import asyncio
import hmac
import html
import json
import logging
import secrets
import sys
import threading
import time
import uuid


logger = logging.getLogger("rkllm.server")

SSE_KEEPALIVE_INTERVAL_SECONDS = 10.0
SSE_PREFILL_HEADER_WAIT_SECONDS = 5.0


@dataclass
class ServerConfig:
    model_path: str
    model_name: str
    chat_template: str = "auto"
    tokenizer: str | None = None
    max_context_len: int = 4096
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
    auto_prompt_cache: bool = True
    prompt_cache_dir: str | None = None
    prompt_cache_max_mb: int = 1024
    prompt_cache_min_chars: int = DEFAULT_PROMPT_CACHE_MIN_CHARS
    vision_model_path: str | None = None
    vision_core_num: int = 3
    vision_keep_loaded: bool = True
    base_domain_id: int | None = None
    image_start: str | None = None
    image_end: str | None = None
    image_content: str | None = None
    api_key: str | None = None
    webui_dir: str | None = None
    webui_title: str | None = None
    enable_web_fetch: bool = True
    enable_pdf_extract: bool = True
    enable_pyodide_cache: bool = True
    pyodide_cache_dir: str | None = None
    pyodide_max_cache_mb: int = 500
    jobs_dir: str | None = None
    jobs_max_count: int = DEFAULT_JOBS_MAX_COUNT
    jobs_ttl_seconds: int = DEFAULT_JOBS_TTL_SECONDS
    max_queued_jobs: int = DEFAULT_MAX_QUEUED_JOBS
    persist_jobs: bool = True
    offline: bool = False
    show_perf: bool = False
    trace_file: str | None = None
    models: dict[str, ModelProfile] | None = None
    created: int = field(default_factory=lambda: int(time.time()))


@dataclass
class GenerationStats:
    prompt_tokens: int = 0
    prefill_tokens: int = 0
    cached_tokens: int = 0
    completion_tokens: int = 0
    prefill_time_ms: float = 0.0
    generate_time_ms: float = 0.0
    memory_usage_mb: float = 0.0
    kv_cache_size: int = 0
    prompt_cache_hit: str | None = None
    hit_eos: bool = False
    stopped_by_seq: bool = False
    aborted: bool = False
    error: str | None = None


@dataclass
class _ActiveGeneration:
    model: str
    started_at: float
    prompt_tokens: int | None = None
    prompt_chars: int | None = None
    phase: str = "prefill"
    first_token_at: float | None = None
    completion_tokens: int = 0


@dataclass
class _QueueWaiter:
    waiter_id: str
    kind: str
    model: str | None
    is_async: bool
    enqueued_at: float
    event: asyncio.Event
    granted: bool = False
    cancelled: bool = False


class _ClientDisconnectedWhileQueued(Exception):
    """Raised when a synchronous HTTP client disconnects before acquiring the NPU slot."""


class ChatMessage(BaseModel):
    model_config = ConfigDict(extra="allow")

    role: str
    content: Any = None
    name: str | None = None
    tool_call_id: str | None = None
    tool_calls: list[dict[str, Any]] | None = None


class StreamOptions(BaseModel):
    model_config = ConfigDict(extra="allow")

    include_usage: bool = False


class ChatCompletionRequest(BaseModel):
    model_config = ConfigDict(extra="allow")

    model: str | None = None
    messages: list[ChatMessage] = Field(..., min_length=1)
    stream: bool = False
    stream_options: StreamOptions | None = None
    max_tokens: int | None = None
    max_completion_tokens: int | None = None
    temperature: float | None = None
    top_p: float | None = None
    top_k: int | None = None
    repeat_penalty: float | None = None
    repetition_penalty: float | None = None
    frequency_penalty: float | None = None
    presence_penalty: float | None = None
    stop: str | list[str] | None = None
    tools: list[dict[str, Any]] | None = None
    tool_choice: Any = None
    parallel_tool_calls: bool = True
    response_format: dict[str, Any] | None = None
    enable_thinking: bool | None = None
    reasoning_effort: str | None = None
    chat_template_kwargs: dict[str, Any] | None = None
    prompt_cache_key: str | None = None
    background: bool = False
    client_request_id: str | None = None
    suspend_on_tool_call: bool = False


class ToolResultItem(BaseModel):
    model_config = ConfigDict(extra="allow")

    tool_call_id: str | None = None
    name: str | None = None
    content: str = ""


class ToolResultRequest(BaseModel):
    model_config = ConfigDict(extra="allow")

    tool_call_id: str | None = None
    name: str | None = None
    output: str = ""
    results: list[ToolResultItem] | None = None


class CompletionRequest(BaseModel):
    model_config = ConfigDict(extra="allow")

    model: str | None = None
    prompt: str | list[str]
    stream: bool = False
    stream_options: StreamOptions | None = None
    max_tokens: int | None = None
    temperature: float | None = None
    top_p: float | None = None
    top_k: int | None = None
    repeat_penalty: float | None = None
    repetition_penalty: float | None = None
    frequency_penalty: float | None = None
    presence_penalty: float | None = None
    stop: str | list[str] | None = None
    prompt_cache_key: str | None = None


class SavePromptCacheRequest(BaseModel):
    model_config = ConfigDict(extra="allow")

    model: str | None = None
    prompt: str | None = None
    system: str | None = None
    messages: list[ChatMessage] | None = None
    tools: list[dict[str, Any]] | None = None
    tool_choice: Any = None
    response_format: dict[str, Any] | None = None
    enable_thinking: bool | None = None
    add_generation_prompt: bool = False
    label: str | None = None
    prompt_cache_key: str | None = None
    pinned: bool = True


class WebFetchRequest(BaseModel):
    model_config = ConfigDict(extra="allow")

    url: str = Field(..., min_length=1, max_length=4096)
    max_chars: int = DEFAULT_MAX_CHARS


class PdfExtractRequest(BaseModel):
    model_config = ConfigDict(extra="allow")

    data_base64: str | None = None
    url: str | None = Field(default=None, min_length=1, max_length=4096)
    start_page: int | None = Field(default=None, ge=1)
    end_page: int | None = Field(default=None, ge=1)
    max_chars: int = DEFAULT_MAX_CHARS
    backend: str = "auto"


class SelectModelRequest(BaseModel):
    model_config = ConfigDict(extra="allow")

    model: str = Field(..., min_length=1, max_length=512)


def _normalize_stop(stop: str | list[str] | None) -> list[str]:
    if stop is None:
        return []
    if isinstance(stop, str):
        return [stop] if stop else []
    return [s for s in stop if isinstance(s, str) and s]


def _resolve_enable_thinking(req: ChatCompletionRequest, default: bool) -> bool:
    if req.enable_thinking is not None:
        return bool(req.enable_thinking)
    if isinstance(req.chat_template_kwargs, dict):
        val = req.chat_template_kwargs.get("enable_thinking")
        if isinstance(val, bool):
            return val
    if isinstance(req.reasoning_effort, str) and req.reasoning_effort.strip():
        return req.reasoning_effort.strip().lower() not in ("none", "off", "false", "0")
    return default


def _build_sampling_params(
    config: ServerConfig,
    *,
    enable_thinking: bool = False,
    temperature: float | None = None,
    top_p: float | None = None,
    top_k: int | None = None,
    repeat_penalty: float | None = None,
    frequency_penalty: float | None = None,
    presence_penalty: float | None = None,
) -> RKLLMSamplingParam:
    # OpenAI clients often pass temperature=0.0 for deterministic decoding.
    # Map temperature <= 0 to greedy top_k=1 with a tiny positive temperature.
    default_temp = (
        config.thinking_temperature
        if (enable_thinking and config.thinking_temperature is not None)
        else config.temperature
    )
    default_top_k = (
        config.thinking_top_k
        if (enable_thinking and config.thinking_top_k is not None)
        else config.top_k
    )
    default_top_p = (
        config.thinking_top_p
        if (enable_thinking and config.thinking_top_p is not None)
        else config.top_p
    )
    default_presence = (
        config.thinking_presence_penalty
        if (enable_thinking and config.thinking_presence_penalty is not None)
        else config.presence_penalty
    )
    eff_temp = default_temp if temperature is None else float(temperature)
    eff_top_k = default_top_k if top_k is None else int(top_k)
    if eff_temp <= 0.0:
        eff_temp = 0.01
        eff_top_k = 1
    return RKLLMSamplingParam(
        top_k=max(1, eff_top_k),
        top_p=float(default_top_p if top_p is None else top_p),
        temperature=eff_temp,
        repeat_penalty=float(
            config.repeat_penalty if repeat_penalty is None else repeat_penalty
        ),
        frequency_penalty=float(
            config.frequency_penalty if frequency_penalty is None else frequency_penalty
        ),
        presence_penalty=float(
            default_presence if presence_penalty is None else presence_penalty
        ),
        mirostat=0,
        mirostat_tau=5.0,
        mirostat_eta=0.1,
    )


def _finish_reason(
    stats: GenerationStats,
    max_new_tokens: int,
    has_tool_calls: bool,
) -> str:
    if has_tool_calls:
        return "tool_calls"
    if stats.stopped_by_seq or stats.hit_eos:
        return "stop"
    if max_new_tokens > 0 and stats.completion_tokens >= max_new_tokens:
        return "length"
    return "stop"


def _usage_payload(stats: GenerationStats) -> dict[str, Any]:
    return {
        "prompt_tokens": stats.prompt_tokens,
        "completion_tokens": stats.completion_tokens,
        "total_tokens": stats.prompt_tokens + stats.completion_tokens,
        "prompt_tokens_details": {
            "cached_tokens": stats.cached_tokens,
        },
    }


def _profile_from_server_config(config: ServerConfig) -> ModelProfile:
    return ModelProfile(
        model_name=config.model_name,
        model_path=config.model_path,
        chat_template=config.chat_template,
        tokenizer=config.tokenizer,
        max_context_len=config.max_context_len,
        max_new_tokens=config.max_new_tokens,
        top_k=config.top_k,
        top_p=config.top_p,
        temperature=config.temperature,
        repeat_penalty=config.repeat_penalty,
        frequency_penalty=config.frequency_penalty,
        presence_penalty=config.presence_penalty,
        thinking_top_k=config.thinking_top_k,
        thinking_top_p=config.thinking_top_p,
        thinking_temperature=config.thinking_temperature,
        thinking_presence_penalty=config.thinking_presence_penalty,
        embed_flash=config.embed_flash,
        enabled_cpus_order=config.enabled_cpus_order,
        enable_thinking=config.enable_thinking,
        prefix_cache=config.prefix_cache,
        checkpoint=config.checkpoint,
        checkpoint_start_pos=config.checkpoint_start_pos,
        checkpoint_interval=config.checkpoint_interval,
        checkpoint_max_count=config.checkpoint_max_count,
        checkpoint_tail_overwrite=config.checkpoint_tail_overwrite,
        lora_model_path=config.lora_model_path,
        prompt_cache_path=config.prompt_cache_path,
        vision_model_path=config.vision_model_path,
        vision_core_num=config.vision_core_num,
        vision_keep_loaded=config.vision_keep_loaded,
        base_domain_id=config.base_domain_id,
        image_start=config.image_start,
        image_end=config.image_end,
        image_content=config.image_content,
    )


class RKLLMServerEngine:
    """Owns a single active RKLLM handle behind a strict FIFO asyncio.Lock, with dynamic model switching."""

    def __init__(
        self,
        config: ServerConfig,
        *,
        model: RKLLM | None = None,
        vision_encoder: RKNNImageEncoder | None = None,
        hf_tokenizer: Any = None,
        rkllm_lib: Any = None,
        rknn_lib: Any = None,
        model_resolver: Any = None,
        prompt_cache_manager: PromptCacheManager | None = None,
        job_manager: ChatJobManager | None = None,
    ):
        self.config = config
        if self.config.offline:
            enable_hf_offline_env()
            self.config.enable_web_fetch = False
        self._external_model = model is not None
        self._external_vision = vision_encoder is not None
        self._external_hf_tokenizer = hf_tokenizer is not None
        self.model: RKLLM | None = model
        self.vision_encoder: RKNNImageEncoder | None = vision_encoder
        self.hf_tokenizer = hf_tokenizer
        self._rkllm_lib = rkllm_lib
        self._rknn_lib = rknn_lib
        self._model_resolver = model_resolver
        self.prompt_cache_manager = prompt_cache_manager or PromptCacheManager(
            cache_dir=config.prompt_cache_dir,
            max_cache_bytes=max(1, config.prompt_cache_max_mb) * 1024 * 1024,
            min_chars=config.prompt_cache_min_chars,
        )
        self.job_manager = job_manager or ChatJobManager(
            jobs_dir=config.jobs_dir,
            max_jobs=config.jobs_max_count,
            ttl_seconds=config.jobs_ttl_seconds,
            max_queued_jobs=config.max_queued_jobs,
            persist_to_disk=config.persist_jobs,
        )

        if config.models:
            self.model_profiles: dict[str, ModelProfile] = dict(config.models)
            if config.model_name not in self.model_profiles:
                raise ValueError(
                    f"Initial model '{config.model_name}' is not in configured models: "
                    f"{', '.join(self.model_profiles.keys())}"
                )
        else:
            self.model_profiles = {
                config.model_name: _profile_from_server_config(config)
            }

        self.active_model_name: str = config.model_name
        self.active_model_cache_key: str = ""
        self._last_in_memory_prompt: str | None = None
        self._apply_profile_metadata(self.model_profiles[self.active_model_name])

        self._slot_holder: _QueueWaiter | None = None
        self._waiters: deque[_QueueWaiter] = deque()
        self._queue_version: int = 0
        self._queue_change_events: set[asyncio.Event] = set()
        self._executor = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="rkllm-npu"
        )
        self._busy = False
        self._switching_to: str | None = None
        self._abort_requested = False
        self._stopped_by_seq = False
        self._started = False

        self._stats_lock = threading.Lock()
        self._active_gen: _ActiveGeneration | None = None
        self._last_gen: dict[str, Any] | None = None
        self._total_requests = 0
        self._total_aborted = 0
        self._total_errors = 0
        self._total_prompt_tokens = 0
        self._total_prefill_tokens = 0
        self._total_cached_tokens = 0
        self._total_cache_hits = 0
        self._total_completion_tokens = 0
        self._total_prefill_tokens_timed = 0
        self._total_prefill_ms = 0.0
        self._total_gen_tokens_timed = 0
        self._total_gen_ms = 0.0

    def _apply_profile_metadata(self, profile: ModelProfile) -> None:
        self.config.model_name = profile.model_name
        self.config.model_path = profile.model_path
        self.config.chat_template = profile.chat_template
        self.config.tokenizer = profile.tokenizer
        self.config.max_context_len = profile.max_context_len
        self.config.max_new_tokens = profile.max_new_tokens
        self.config.top_k = profile.top_k
        self.config.top_p = profile.top_p
        self.config.temperature = profile.temperature
        self.config.repeat_penalty = profile.repeat_penalty
        self.config.frequency_penalty = profile.frequency_penalty
        self.config.presence_penalty = profile.presence_penalty
        self.config.thinking_top_k = profile.thinking_top_k
        self.config.thinking_top_p = profile.thinking_top_p
        self.config.thinking_temperature = profile.thinking_temperature
        self.config.thinking_presence_penalty = profile.thinking_presence_penalty
        self.config.embed_flash = profile.embed_flash
        self.config.enabled_cpus_order = profile.enabled_cpus_order
        self.config.enable_thinking = profile.enable_thinking
        self.config.prefix_cache = profile.prefix_cache
        self._model_hint = f"{profile.model_name} {profile.model_path}"
        self.config.checkpoint = resolve_checkpoint_enabled(
            profile.checkpoint, self._model_hint
        )
        self.config.checkpoint_start_pos = profile.checkpoint_start_pos
        self.config.checkpoint_interval = profile.checkpoint_interval
        self.config.checkpoint_max_count = profile.checkpoint_max_count
        self.config.checkpoint_tail_overwrite = profile.checkpoint_tail_overwrite
        self.config.lora_model_path = profile.lora_model_path
        self.config.prompt_cache_path = profile.prompt_cache_path
        self.config.vision_model_path = profile.vision_model_path
        self.config.vision_core_num = profile.vision_core_num
        self.config.vision_keep_loaded = profile.vision_keep_loaded
        self.config.base_domain_id = profile.base_domain_id
        self.config.image_start = profile.image_start
        self.config.image_end = profile.image_end
        self.config.image_content = profile.image_content

        self.chat_template = resolve_chat_template(
            profile.chat_template,
            self._model_hint,
            has_hf_tokenizer=(
                self._external_hf_tokenizer or profile.tokenizer is not None
            ),
        )
        self.active_model_cache_key = compute_model_cache_key(
            model_path=profile.model_path,
            model_name=profile.model_name,
            chat_template=self.chat_template,
            max_context_len=profile.max_context_len,
            lora_model_path=profile.lora_model_path,
        )
        default_start, default_end, default_content = default_image_tags(
            self._model_hint
        )
        self.image_start = (
            profile.image_start if profile.image_start is not None else default_start
        )
        self.image_end = (
            profile.image_end if profile.image_end is not None else default_end
        )
        self.image_content = (
            profile.image_content
            if profile.image_content is not None
            else default_content
        )

    @property
    def has_vision(self) -> bool:
        return self.vision_encoder is not None or bool(self.config.vision_model_path)

    @property
    def switching_to(self) -> str | None:
        return self._switching_to

    @property
    def busy(self) -> bool:
        return (
            self._slot_holder is not None
            or self._busy
            or self._switching_to is not None
        )

    @property
    def queued(self) -> int:
        return sum(1 for w in self._waiters if not w.cancelled)

    def _notify_queue_change(self) -> None:
        self._queue_version += 1
        for ev in list(self._queue_change_events):
            ev.set()

    async def wait_for_queue_change(
        self, last_version: int, *, timeout: float = 2.0
    ) -> int:
        if self._queue_version != last_version:
            return self._queue_version
        ev = asyncio.Event()
        self._queue_change_events.add(ev)
        try:
            if self._queue_version != last_version:
                return self._queue_version
            try:
                await asyncio.wait_for(ev.wait(), timeout=timeout)
            except TimeoutError:
                pass
            return self._queue_version
        finally:
            self._queue_change_events.discard(ev)

    def get_waiter_position(self, waiter_id: str) -> int | None:
        """Return 0 if currently holding the NPU slot, 1..N if queued, or None."""
        holder = self._slot_holder
        if holder is not None and holder.waiter_id == waiter_id:
            return 0
        pos = 0
        for w in self._waiters:
            if w.cancelled:
                continue
            pos += 1
            if w.waiter_id == waiter_id:
                return pos
        return None

    def cancel_queued_waiter(self, waiter_id: str) -> bool:
        """Remove a queued waiter before it acquires the NPU slot. Returns True if removed."""
        for w in list(self._waiters):
            if w.waiter_id == waiter_id and not w.cancelled and not w.granted:
                w.cancelled = True
                try:
                    self._waiters.remove(w)
                except ValueError:
                    pass
                w.event.set()
                self._notify_queue_change()
                return True
        return False

    def is_slot_holder(self, waiter_id: str) -> bool:
        holder = self._slot_holder
        return holder is not None and holder.waiter_id == waiter_id

    def get_queue_snapshot(self) -> dict[str, Any]:
        """Safe, prompt-free queue snapshot exposed on /health."""
        now = time.perf_counter()
        active_waiters = [w for w in self._waiters if not w.cancelled]
        oldest_wait_ms = (
            round(max(0.0, (now - active_waiters[0].enqueued_at) * 1000.0), 1)
            if active_waiters
            else 0.0
        )
        holder = self._slot_holder
        active_gen_payload: dict[str, Any] | None = None
        with self._stats_lock:
            ag = self._active_gen
            if ag is not None:
                elapsed_ms = max(0.0, (now - ag.started_at) * 1000.0)
                gen_tps: float | None = None
                if ag.first_token_at is not None:
                    gen_ms = max(0.0, (now - ag.first_token_at) * 1000.0)
                    if ag.completion_tokens >= 2 and gen_ms > 1.0:
                        gen_tps = (ag.completion_tokens - 1) / (gen_ms / 1000.0)
                    elif ag.completion_tokens == 1 and gen_ms >= 100.0:
                        gen_tps = 1.0 / (gen_ms / 1000.0)
                active_gen_payload = {
                    "kind": holder.kind if holder is not None else "chat",
                    "model": ag.model,
                    "async": holder.is_async if holder is not None else False,
                    "phase": ag.phase,
                    "elapsed_ms": round(elapsed_ms, 1),
                    "prompt_tokens": ag.prompt_tokens,
                    "prompt_chars": ag.prompt_chars,
                    "completion_tokens": ag.completion_tokens,
                    "generate_tokens_per_sec": (
                        round(gen_tps, 2) if gen_tps is not None else None
                    ),
                }
        if active_gen_payload is None and holder is not None:
            active_gen_payload = {
                "kind": holder.kind,
                "model": self._switching_to or holder.model or self.active_model_name,
                "async": holder.is_async,
                "phase": "switching_model" if self._switching_to else holder.kind,
                "elapsed_ms": round(max(0.0, (now - holder.enqueued_at) * 1000.0), 1),
                "prompt_tokens": None,
                "prompt_chars": None,
                "completion_tokens": 0,
                "generate_tokens_per_sec": None,
            }

        async_active, async_queued = self.job_manager.active_counts()
        return {
            "busy": self.busy,
            "depth": len(active_waiters),
            "oldest_wait_ms": oldest_wait_ms,
            "async_active": async_active,
            "async_queued": async_queued,
            "active": active_gen_payload,
            "items": [
                {
                    "position": idx + 1,
                    "kind": w.kind,
                    "model": w.model or self.active_model_name,
                    "wait_ms": round(max(0.0, (now - w.enqueued_at) * 1000.0), 1),
                    "async": w.is_async,
                }
                for idx, w in enumerate(active_waiters[:16])
            ],
        }

    async def shutdown_jobs(self) -> None:
        tasks = self.job_manager.cancel_all_pending_tasks()
        if self._slot_holder is not None and self._slot_holder.is_async:
            self.abort_current()
        for w in list(self._waiters):
            if w.is_async and not w.cancelled and not w.granted:
                w.cancelled = True
                try:
                    self._waiters.remove(w)
                except ValueError:
                    pass
                w.event.set()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    def get_stats_snapshot(self) -> dict[str, Any]:
        now = time.perf_counter()
        with self._stats_lock:
            active_payload: dict[str, Any] | None = None
            if self._active_gen is not None:
                ag = self._active_gen
                elapsed_ms = max(0.0, (now - ag.started_at) * 1000.0)
                ttft_ms: float | None = None
                gen_ms = 0.0
                gen_tps: float | None = None
                if ag.first_token_at is not None:
                    ttft_ms = max(0.0, (ag.first_token_at - ag.started_at) * 1000.0)
                    gen_ms = max(0.0, (now - ag.first_token_at) * 1000.0)
                    if ag.completion_tokens >= 2 and gen_ms > 1.0:
                        gen_tps = (ag.completion_tokens - 1) / (gen_ms / 1000.0)
                    elif ag.completion_tokens == 1 and gen_ms >= 100.0:
                        gen_tps = 1.0 / (gen_ms / 1000.0)
                active_payload = {
                    "model": ag.model,
                    "phase": ag.phase,
                    "prompt_tokens": ag.prompt_tokens,
                    "prompt_chars": ag.prompt_chars,
                    "completion_tokens": ag.completion_tokens,
                    "elapsed_ms": round(elapsed_ms, 1),
                    "ttft_ms": round(ttft_ms, 1) if ttft_ms is not None else None,
                    "generate_time_ms": round(gen_ms, 1),
                    "generate_tokens_per_sec": (
                        round(gen_tps, 2) if gen_tps is not None else None
                    ),
                }

            last_payload = dict(self._last_gen) if self._last_gen is not None else None
            avg_prefill_tps = (
                self._total_prefill_tokens_timed / (self._total_prefill_ms / 1000.0)
                if self._total_prefill_ms > 0.0
                else 0.0
            )
            avg_gen_tps = (
                self._total_gen_tokens_timed / (self._total_gen_ms / 1000.0)
                if self._total_gen_ms > 0.0
                else 0.0
            )
            totals_payload = {
                "requests": self._total_requests,
                "aborted": self._total_aborted,
                "errors": self._total_errors,
                "prompt_tokens": self._total_prompt_tokens,
                "prefill_tokens": self._total_prefill_tokens,
                "cached_tokens": self._total_cached_tokens,
                "cache_hits": self._total_cache_hits,
                "completion_tokens": self._total_completion_tokens,
                "avg_prefill_tokens_per_sec": round(avg_prefill_tps, 2),
                "avg_generate_tokens_per_sec": round(avg_gen_tps, 2),
            }
        return {
            "active": active_payload,
            "last": last_payload,
            "totals": totals_payload,
        }

    def resolve_requested_model(self, requested: str | None) -> str:
        if not requested or requested == "rkllm" or requested == self.active_model_name:
            return self.active_model_name
        if requested in self.model_profiles:
            return requested
        if len(self.model_profiles) == 1:
            return self.active_model_name
        available = ", ".join(self.model_profiles.keys())
        raise KeyError(f"Model '{requested}' not found. Available models: {available}")

    def _resolve_profile_model_path(self, profile: ModelProfile) -> str:
        if self._model_resolver is not None:
            resolved = self._model_resolver(profile.model_path, profile.model_file)
            return resolved[0] if isinstance(resolved, tuple) else str(resolved)
        if self._rkllm_lib is not None or Path(profile.model_path).is_file():
            return profile.model_path
        # Only attempt Hugging Face download if not a local path pattern
        if not profile.model_path.startswith(
            ("/", "./", "../", "~")
        ) and not profile.model_path.endswith(".rkllm"):
            from rkllm.cli import resolve_model_path

            resolved_path, _is_local = resolve_model_path(
                profile.model_path,
                model_file=profile.model_file,
                offline=self.config.offline,
            )
            return resolved_path
        return profile.model_path

    def _unload_active_sync(self) -> None:
        self._last_in_memory_prompt = None
        if self.vision_encoder is not None and not self._external_vision:
            self.vision_encoder.stop()
            self.vision_encoder = None
        if self.model is not None and not self._external_model:
            self.model.release()
            self.model = None
        if not self._external_hf_tokenizer:
            self.hf_tokenizer = None

    def _load_profile_sync(self, profile: ModelProfile) -> None:
        self._apply_profile_metadata(profile)

        if self.hf_tokenizer is None and profile.tokenizer:
            if self.config.offline:
                enable_hf_offline_env()
            from transformers import AutoTokenizer

            self.hf_tokenizer = AutoTokenizer.from_pretrained(
                profile.tokenizer,
                trust_remote_code=True,
                local_files_only=self.config.offline,
            )
            self.chat_template = resolve_chat_template(
                profile.chat_template,
                self._model_hint,
                has_hf_tokenizer=True,
            )

        if self.model is None:
            resolved_path = self._resolve_profile_model_path(profile)
            # On RK3588/RK3576, running RKNN vision encoder alongside RKLLM requires
            # base_domain_id=1 so RKNN and RKLLM do not share NPU domain 0.
            will_have_vision = self.vision_encoder is not None or bool(
                profile.vision_model_path
            )
            effective_domain_id = (
                profile.base_domain_id
                if profile.base_domain_id is not None
                else (1 if will_have_vision else 0)
            )
            self.model = RKLLM(
                resolved_path,
                lora_model_path=profile.lora_model_path,
                prompt_cache_path=profile.prompt_cache_path,
                callback=None,
                max_context_len=profile.max_context_len,
                max_new_tokens=profile.max_new_tokens,
                top_k=profile.top_k,
                top_p=profile.top_p,
                temperature=profile.temperature,
                repeat_penalty=profile.repeat_penalty,
                frequency_penalty=profile.frequency_penalty,
                presence_penalty=profile.presence_penalty,
                base_domain_id=effective_domain_id,
                embed_flash=profile.embed_flash,
                enabled_cpus_order=profile.enabled_cpus_order,
                rkllm_lib=self._rkllm_lib,
            )

        if self.vision_encoder is None and profile.vision_model_path:
            self.vision_encoder = RKNNImageEncoder(
                profile.vision_model_path,
                core_num=profile.vision_core_num,
                keep_loaded=profile.vision_keep_loaded,
                rknn_lib=self._rknn_lib,
            )
        if self.vision_encoder is not None and not self._external_vision:
            self.vision_encoder.start()

        if self.chat_template in ("chatml", "gemma4"):
            # We render complete role-delimited prompts ourselves; disable
            # RKLLM's built-in wrapper so multi-turn prompts are not wrapped twice.
            self.model.set_chat_template("", "", "")

        self.active_model_name = profile.model_name
        self._last_in_memory_prompt = None
        logger.info(
            "Model ready: id=%s template=%s max_ctx=%d prefix_cache=%s checkpoint=%s "
            "auto_disk_cache=%s thinking=%s "
            "sampling=(temp=%.2f top_k=%d top_p=%.2f rep=%.2f freq=%.2f pres=%.2f) vision=%s",
            profile.model_name,
            self.chat_template,
            profile.max_context_len,
            "on" if profile.prefix_cache else "off",
            (
                f"on(start={profile.checkpoint_start_pos},interval={profile.checkpoint_interval},"
                f"max={profile.checkpoint_max_count},tail_overwrite={profile.checkpoint_tail_overwrite})"
                if self.config.checkpoint
                else "off"
            ),
            (
                "on"
                if self._inline_auto_prompt_cache_enabled()
                else ("pinned-only" if self.config.auto_prompt_cache else "off")
            ),
            "on" if profile.enable_thinking else "off",
            profile.temperature,
            profile.top_k,
            profile.top_p,
            profile.repeat_penalty,
            profile.frequency_penalty,
            profile.presence_penalty,
            "on" if self.has_vision else "off",
        )

    def start(self) -> None:
        if self._started:
            return
        self._load_profile_sync(self.model_profiles[self.active_model_name])
        self._started = True

    def stop(self) -> None:
        self._executor.shutdown(wait=True)
        self._unload_active_sync()
        self._started = False

    async def _ensure_active_model_locked(self, model_name: str) -> None:
        """Switch to `model_name` while the caller already holds `self._lock`."""
        if model_name == self.active_model_name and self.model is not None:
            return
        if self._external_model:
            raise RuntimeError(
                "Model switching is unavailable when using an externally injected RKLLM handle."
            )
        target = self.model_profiles[model_name]
        logger.info("Switching NPU model: %s -> %s", self.active_model_name, model_name)
        self._switching_to = model_name
        loop = asyncio.get_running_loop()

        def _do_switch() -> None:
            self._unload_active_sync()
            self._load_profile_sync(target)

        try:
            await loop.run_in_executor(self._executor, _do_switch)
            logger.info("Loaded NPU model: %s", model_name)
        finally:
            self._switching_to = None

    async def switch_model(self, model_name: str) -> None:
        if model_name not in self.model_profiles:
            available = ", ".join(self.model_profiles.keys())
            raise KeyError(
                f"Model '{model_name}' not found. Available models: {available}"
            )
        if model_name == self.active_model_name and self.model is not None:
            return
        if self._external_model:
            raise RuntimeError(
                "Model switching is unavailable when using an externally injected RKLLM handle."
            )
        async with self.acquire_slot(kind="model_switch", model=model_name):
            await self._ensure_active_model_locked(model_name)

    def encode_raw_images(self, raw_images: list[bytes]) -> MultiModalImageBatch:
        if self.vision_encoder is None:
            raise VisionError(
                "Vision encoder is not loaded on this server.", status_code=400
            )
        encoded_list = [
            self.vision_encoder.encode_image_bytes(raw) for raw in raw_images
        ]
        first = encoded_list[0]
        return MultiModalImageBatch(
            embed_bytes=b"".join(e.embed_bytes for e in encoded_list),
            n_image_tokens=first.n_image_tokens,
            n_image=len(encoded_list),
            image_start=self.image_start,
            image_end=self.image_end,
            image_content=self.image_content,
            image_width=first.width,
            image_height=first.height,
        )

    def _grant_next_waiter(self) -> None:
        while self._waiters:
            nxt = self._waiters.popleft()
            if nxt.cancelled:
                continue
            nxt.granted = True
            self._slot_holder = nxt
            nxt.event.set()
            self._notify_queue_change()
            return
        self._slot_holder = None
        self._notify_queue_change()

    def _release_slot(self, waiter: _QueueWaiter) -> None:
        if self._slot_holder is waiter:
            self._busy = False
            self._grant_next_waiter()

    @asynccontextmanager
    async def acquire_slot(
        self,
        *,
        kind: str = "request",
        model: str | None = None,
        is_async: bool = False,
        request: Request | None = None,
        waiter_id: str | None = None,
    ) -> AsyncIterator[None]:
        wid = waiter_id or f"slot_{uuid.uuid4().hex[:16]}"
        waiter = _QueueWaiter(
            waiter_id=wid,
            kind=kind,
            model=model or self.active_model_name,
            is_async=is_async,
            enqueued_at=time.perf_counter(),
            event=asyncio.Event(),
        )
        if self._slot_holder is None and not self._waiters:
            waiter.granted = True
            waiter.event.set()
            self._slot_holder = waiter
            self._notify_queue_change()
        else:
            self._waiters.append(waiter)
            self._notify_queue_change()
            try:
                while not waiter.event.is_set():
                    if request is None:
                        await waiter.event.wait()
                    else:
                        try:
                            await asyncio.wait_for(waiter.event.wait(), timeout=0.5)
                        except TimeoutError:
                            if waiter.granted or waiter.cancelled:
                                break
                            if await request.is_disconnected():
                                if waiter.granted:
                                    self._release_slot(waiter)
                                else:
                                    waiter.cancelled = True
                                    try:
                                        self._waiters.remove(waiter)
                                    except ValueError:
                                        pass
                                    self._notify_queue_change()
                                raise _ClientDisconnectedWhileQueued()
                if waiter.cancelled and not waiter.granted:
                    raise asyncio.CancelledError("Queued slot request was cancelled")
            except BaseException:
                if waiter.granted:
                    self._release_slot(waiter)
                else:
                    waiter.cancelled = True
                    try:
                        self._waiters.remove(waiter)
                    except ValueError:
                        pass
                    self._notify_queue_change()
                raise

        self._busy = True
        try:
            yield
        finally:
            self._release_slot(waiter)

    async def clear_kv_cache(self, keep_system_prompt: bool = False) -> None:
        if self.model is None:
            return
        async with self.acquire_slot(kind="kv_cache_clear"):
            loop = asyncio.get_running_loop()

            def _do_clear() -> None:
                self._last_in_memory_prompt = None
                self.model.clear_kv_cache(keep_system_prompt)

            await loop.run_in_executor(self._executor, _do_clear)

    def _checkpoint_params(self) -> RKLLMCheckpointParam | None:
        if not self.config.checkpoint or self.config.checkpoint_max_count <= 0:
            return None
        return RKLLMCheckpointParam(
            checkpoint_start_pos=max(0, int(self.config.checkpoint_start_pos)),
            checkpoint_interval=max(128, int(self.config.checkpoint_interval)),
            max_checkpoint_count=int(self.config.checkpoint_max_count),
            checkpoint_tail_overwrite=bool(self.config.checkpoint_tail_overwrite),
        )

    def _allow_partial_disk_prefix(self) -> bool:
        return not (self.config.checkpoint or is_qwen3_5_model(self._model_hint))

    def _inline_auto_prompt_cache_enabled(self) -> bool:
        """Return True when inline disk prompt-cache saves should run on chat turns.

        On RKLLM Runtime v2.0.0, passing `save_prompt_cache=1` alongside
        `save_checkpoint` invalidates live in-memory checkpoints for the next
        turn, causing a full cold re-prefill. Checkpointed models therefore skip
        inline auto-saves and rely on fast in-memory checkpoints while still
        loading explicit/pinned disk caches created via `rkllm cache save` or
        `POST /v1/prompt_cache/save`.
        """
        return bool(self.config.auto_prompt_cache and self._checkpoint_params() is None)

    async def save_prompt_cache_prefix(
        self,
        *,
        model_name: str,
        prompt: str | None = None,
        system: str | None = None,
        messages: list[dict[str, Any]] | None = None,
        tools: list[dict[str, Any]] | None = None,
        tool_choice: Any = None,
        response_format: dict[str, Any] | None = None,
        enable_thinking: bool | None = None,
        add_generation_prompt: bool = False,
        label: str | None = None,
        prompt_cache_key: str | None = None,
        pinned: bool = True,
    ) -> tuple[PromptCacheEntry, GenerationStats]:
        """Prefill a prompt prefix and save it into the managed disk prompt cache."""
        async with self.acquire_slot(kind="prompt_cache_save", model=model_name):
            await self._ensure_active_model_locked(model_name)
            assert self.model is not None
            eff_thinking = (
                self.config.enable_thinking
                if enable_thinking is None
                else bool(enable_thinking)
            )
            prepared = prepare_prompt_prefix(
                prompt=prompt,
                system=system,
                messages=messages,
                template=self.chat_template,
                model_name=self._model_hint,
                enable_thinking=eff_thinking,
                tools=tools,
                tool_choice=tool_choice,
                response_format=response_format,
                hf_tokenizer=self.hf_tokenizer,
                add_generation_prompt=add_generation_prompt,
            )
            if not isinstance(prepared.prompt_or_tokens, str):
                raise ValueError(
                    "Saving managed disk prompt caches currently requires a string chat template "
                    "(chatml, gemma4, runtime, or raw prompt)."
                )
            temp_path = self.prompt_cache_manager.make_temp_save_path()
            if temp_path is None:
                raise RuntimeError(
                    f"Prompt cache directory '{self.prompt_cache_manager.cache_dir}' is not writable."
                )

            model = self.model
            prompt_text = prepared.prompt_or_tokens
            loop = asyncio.get_running_loop()

            def _do_save() -> tuple[PromptCacheEntry | None, GenerationStats]:
                stats = GenerationStats()
                sampled_tokens = 0
                tools_configured = False

                def on_result(result, userdata, state) -> int:
                    nonlocal sampled_tokens
                    if state == LLMCallState.RKLLM_RUN_ERROR:
                        stats.error = "RKLLM prompt-cache prefill failed"
                        return 0
                    if state == LLMCallState.RKLLM_RUN_FINISH and bool(result):
                        perf = result.contents.perf
                        stats.prefill_time_ms = float(perf.prefill_time_ms)
                        stats.prefill_tokens = int(perf.prefill_tokens)
                        stats.prompt_tokens = int(perf.prefill_tokens)
                        stats.generate_time_ms = float(perf.generate_time_ms)
                        stats.completion_tokens = int(perf.generate_tokens)
                        stats.memory_usage_mb = float(perf.memory_usage_mb)
                        return 0
                    if state in (
                        LLMCallState.RKLLM_RUN_NORMAL,
                        LLMCallState.RKLLM_RUN_WAITING,
                    ) and bool(result):
                        if result.contents.token_id >= 0:
                            sampled_tokens += 1
                    return 0

                try:
                    model.clear_kv_cache(keep_system_prompt=False)
                    self._last_in_memory_prompt = None
                    if prepared.runtime_tools_json is not None:
                        model.set_function_tools(
                            prepared.system_prompt,
                            prepared.runtime_tools_json,
                            "tool_response",
                        )
                        tools_configured = True
                    model.run(
                        prompt_text,
                        role=prepared.role,
                        enable_thinking=eff_thinking,
                        keep_history=False,
                        max_new_tokens=1,
                        save_prompt_cache_path=str(temp_path),
                        callback=on_result,
                    )
                except Exception as exc:
                    stats.error = str(exc)
                finally:
                    if tools_configured:
                        try:
                            model.set_function_tools("", "[]", "tool_response")
                        except Exception:
                            logger.exception("Failed to reset RKLLM function tools")
                    try:
                        kv_sizes = model.get_kv_cache_size()
                        cache_pos = kv_sizes[0] if kv_sizes else 0
                    except Exception:
                        cache_pos = 0
                    stats.kv_cache_size = cache_pos
                    if stats.error is None and cache_pos > 0:
                        stats.prompt_tokens = max(
                            stats.prefill_tokens,
                            cache_pos - max(0, sampled_tokens - 1),
                        )

                if stats.error is not None:
                    temp_path.unlink(missing_ok=True)
                    return None, stats

                entry = self.prompt_cache_manager.commit_saved_file(
                    temp_path,
                    model_key=self.active_model_cache_key,
                    model_name=self.active_model_name,
                    chat_template=self.chat_template,
                    max_context_len=self.config.max_context_len,
                    prompt=prompt_text,
                    label=label,
                    prompt_cache_key=prompt_cache_key,
                    pinned=pinned,
                    prompt_tokens=stats.prompt_tokens,
                )
                if (
                    entry is not None
                    and self.config.prefix_cache
                    and self._checkpoint_params() is None
                ):
                    self._last_in_memory_prompt = normalize_reusable_prefix(prompt_text)
                else:
                    # On RKLLM v2.0.0, save_prompt_cache=1 does not leave live
                    # in-memory checkpoints intact; let the next matching request
                    # load the saved .bin file from disk.
                    self._last_in_memory_prompt = None
                return entry, stats

            entry, stats = await loop.run_in_executor(self._executor, _do_save)
            if stats.error is not None:
                raise RuntimeError(stats.error)
            if entry is None:
                raise RuntimeError(
                    "RKLLM did not produce a prompt cache file for this prefix "
                    "(linear-attention models require at least 128 tokens)."
                )
            return entry, stats

    def _start_generation(
        self,
        *,
        prompt_or_tokens: str | list[int],
        role: str,
        enable_thinking: bool,
        max_new_tokens: int,
        sampling_params: RKLLMSamplingParam,
        system_prompt: str = "",
        runtime_tools_json: str | None = None,
        raw_images: list[bytes] | None = None,
        prompt_cache_key: str | None = None,
    ) -> tuple[asyncio.Queue[tuple[str, Any]], asyncio.Future[GenerationStats]]:
        assert self.model is not None
        model = self.model
        loop = asyncio.get_running_loop()
        event_queue: asyncio.Queue[tuple[str, Any]] = asyncio.Queue()
        multimodal_active = bool(raw_images)
        checkpoint_params = None if multimodal_active else self._checkpoint_params()
        self._abort_requested = False
        self._stopped_by_seq = False

        active_gen = _ActiveGeneration(
            model=self.active_model_name,
            started_at=time.perf_counter(),
            prompt_tokens=(
                len(prompt_or_tokens) if isinstance(prompt_or_tokens, list) else None
            ),
            prompt_chars=(
                len(prompt_or_tokens) if isinstance(prompt_or_tokens, str) else None
            ),
            phase="vision" if multimodal_active else "prefill",
        )
        with self._stats_lock:
            self._active_gen = active_gen

        def worker() -> GenerationStats:
            stats = GenerationStats()
            split_bytes = bytearray()
            sampled_tokens = 0
            disk_match: PromptCacheMatch | None = None
            disk_cache_loaded_id: str | None = None
            used_static_cache = False
            temp_save_path: Path | None = None

            def on_result(result, userdata, state) -> int:
                nonlocal sampled_tokens
                if state == LLMCallState.RKLLM_RUN_ERROR:
                    split_bytes.clear()
                    stats.error = "RKLLM inference failed"
                    loop.call_soon_threadsafe(
                        event_queue.put_nowait, ("error", stats.error)
                    )
                    return 0
                if state == LLMCallState.RKLLM_RUN_FINISH:
                    if split_bytes:
                        tail = split_bytes.decode("utf-8", errors="replace")
                        split_bytes.clear()
                        if tail:
                            loop.call_soon_threadsafe(
                                event_queue.put_nowait, ("text", tail)
                            )
                    if bool(result):
                        perf = result.contents.perf
                        stats.prefill_time_ms = float(perf.prefill_time_ms)
                        stats.prefill_tokens = int(perf.prefill_tokens)
                        stats.prompt_tokens = int(perf.prefill_tokens)
                        stats.generate_time_ms = float(perf.generate_time_ms)
                        stats.completion_tokens = int(perf.generate_tokens)
                        stats.memory_usage_mb = float(perf.memory_usage_mb)
                    return 0
                if state in (
                    LLMCallState.RKLLM_RUN_NORMAL,
                    LLMCallState.RKLLM_RUN_WAITING,
                ) and bool(result):
                    res = result.contents
                    if res.token_id >= 0:
                        sampled_tokens += 1
                    if state == LLMCallState.RKLLM_RUN_NORMAL:
                        if res.text is not None and res.text == b"":
                            stats.hit_eos = True
                        elif res.text:
                            stats.hit_eos = False
                            split_bytes.extend(res.text)
                            try:
                                decoded = split_bytes.decode("utf-8")
                                split_bytes.clear()
                                if decoded:
                                    loop.call_soon_threadsafe(
                                        event_queue.put_nowait, ("text", decoded)
                                    )
                            except UnicodeDecodeError:
                                pass
                    live_out = max(0, sampled_tokens - (1 if stats.hit_eos else 0))
                    with self._stats_lock:
                        if live_out > 0 and active_gen.first_token_at is None:
                            active_gen.first_token_at = time.perf_counter()
                            active_gen.phase = "generate"
                        active_gen.completion_tokens = live_out
                return 0

            tools_configured = False
            try:
                if multimodal_active:
                    # Two images can share identical <image> placeholders with
                    # different embeddings; never reuse KV/LA checkpoints across them.
                    model.clear_kv_cache(keep_system_prompt=False)
                    self._last_in_memory_prompt = None
                else:
                    in_mem_match_chars = 0
                    if (
                        isinstance(prompt_or_tokens, str)
                        and self._last_in_memory_prompt
                        and (self.config.prefix_cache or checkpoint_params is not None)
                    ):
                        in_mem_match_chars = common_prefix_len(
                            self._last_in_memory_prompt, prompt_or_tokens
                        )

                    if isinstance(prompt_or_tokens, str):
                        disk_match = self.prompt_cache_manager.find_best_match(
                            model_key=self.active_model_cache_key,
                            prompt=prompt_or_tokens,
                            prompt_cache_key=prompt_cache_key,
                            allow_partial_prefix=self._allow_partial_disk_prefix(),
                        )

                    if disk_match is not None and (
                        in_mem_match_chars == 0
                        or disk_match.matched_chars > in_mem_match_chars + 64
                    ):
                        try:
                            model.load_prompt_cache(str(disk_match.path))
                            disk_cache_loaded_id = disk_match.entry.cache_id
                        except Exception:
                            logger.warning(
                                "Failed to load managed prompt cache '%s'; evicting and falling back.",
                                disk_match.entry.cache_id,
                                exc_info=True,
                            )
                            self.prompt_cache_manager.remove(disk_match.entry.cache_id)
                            disk_match = None
                            model.clear_kv_cache(keep_system_prompt=False)
                            self._last_in_memory_prompt = None
                    elif self.config.prompt_cache_path:
                        model.load_prompt_cache(self.config.prompt_cache_path)
                        used_static_cache = True
                    elif not self.config.prefix_cache and checkpoint_params is None:
                        # Independent stateless requests: clear residual KV cache
                        # when both prefix caching and checkpoint reuse are disabled.
                        model.clear_kv_cache(keep_system_prompt=False)
                        self._last_in_memory_prompt = None

                    if (
                        self._inline_auto_prompt_cache_enabled()
                        and isinstance(prompt_or_tokens, str)
                        and self.prompt_cache_manager.should_auto_save(
                            model_key=self.active_model_cache_key,
                            prompt=prompt_or_tokens,
                            matched=disk_match,
                            prompt_cache_key=prompt_cache_key,
                        )
                    ):
                        temp_save_path = self.prompt_cache_manager.make_temp_save_path()

                if runtime_tools_json is not None:
                    model.set_function_tools(
                        system_prompt, runtime_tools_json, "tool_response"
                    )
                    tools_configured = True

                multimodal_image = (
                    self.encode_raw_images(raw_images) if raw_images else None
                )
                if multimodal_active:
                    with self._stats_lock:
                        active_gen.phase = "prefill"

                model.run(
                    prompt_or_tokens,
                    role=role,
                    enable_thinking=enable_thinking,
                    keep_history=False,
                    max_new_tokens=max_new_tokens,
                    sampling_params=sampling_params,
                    checkpoint_params=checkpoint_params,
                    save_prompt_cache_path=(
                        str(temp_save_path) if temp_save_path is not None else None
                    ),
                    multimodal_image=multimodal_image,
                    callback=on_result,
                )
            except Exception as exc:
                stats.error = str(exc)
                loop.call_soon_threadsafe(
                    event_queue.put_nowait, ("error", stats.error)
                )
            finally:
                finished_mono = time.perf_counter()
                if tools_configured:
                    try:
                        model.set_function_tools("", "[]", "tool_response")
                    except Exception:
                        logger.exception("Failed to reset RKLLM function tools")
                try:
                    kv_sizes = model.get_kv_cache_size()
                    cache_pos = kv_sizes[0] if kv_sizes else 0
                except Exception:
                    cache_pos = 0
                stats.kv_cache_size = cache_pos
                stats.aborted = self._abort_requested
                if stats.error is None and cache_pos > 0:
                    stats.prompt_tokens = max(
                        stats.prefill_tokens,
                        cache_pos - max(0, sampled_tokens - 1),
                    )
                    stats.cached_tokens = max(
                        0, stats.prompt_tokens - stats.prefill_tokens
                    )
                if stats.error is None:
                    if disk_cache_loaded_id is not None:
                        self.prompt_cache_manager.record_hit(disk_cache_loaded_id)
                        stats.prompt_cache_hit = "disk"
                    elif used_static_cache and stats.cached_tokens > 0:
                        stats.prompt_cache_hit = "disk"
                    elif stats.cached_tokens > 0:
                        stats.prompt_cache_hit = "memory"
                    elif (
                        not multimodal_active
                        and isinstance(prompt_or_tokens, str)
                        and self.config.auto_prompt_cache
                    ):
                        self.prompt_cache_manager.record_miss()

                if temp_save_path is not None:
                    if (
                        stats.error is None
                        and not self._abort_requested
                        and isinstance(prompt_or_tokens, str)
                    ):
                        self.prompt_cache_manager.commit_saved_file(
                            temp_save_path,
                            model_key=self.active_model_cache_key,
                            model_name=self.active_model_name,
                            chat_template=self.chat_template,
                            max_context_len=self.config.max_context_len,
                            prompt=prompt_or_tokens,
                            prompt_cache_key=prompt_cache_key,
                            pinned=False,
                            prompt_tokens=stats.prompt_tokens,
                        )
                    else:
                        temp_save_path.unlink(missing_ok=True)

                if sampled_tokens > 0:
                    stats.completion_tokens = max(
                        stats.completion_tokens,
                        sampled_tokens - (1 if stats.hit_eos else 0),
                    )
                eff_prefill_ms = stats.prefill_time_ms
                eff_gen_ms = stats.generate_time_ms
                if eff_prefill_ms <= 0.0 and active_gen.first_token_at is not None:
                    eff_prefill_ms = max(
                        0.0,
                        (active_gen.first_token_at - active_gen.started_at) * 1000.0,
                    )
                if (
                    eff_gen_ms <= 0.0
                    and active_gen.first_token_at is not None
                    and stats.completion_tokens > 0
                ):
                    eff_gen_ms = max(
                        0.0, (finished_mono - active_gen.first_token_at) * 1000.0
                    )
                timed_prefill_tok = (
                    stats.prefill_tokens
                    if stats.prefill_tokens > 0
                    else stats.prompt_tokens
                )
                prefill_tps = (
                    timed_prefill_tok / (eff_prefill_ms / 1000.0)
                    if eff_prefill_ms > 0.0 and timed_prefill_tok > 0
                    else 0.0
                )
                gen_tps = (
                    stats.completion_tokens / (eff_gen_ms / 1000.0)
                    if eff_gen_ms > 0.0 and stats.completion_tokens > 0
                    else 0.0
                )
                status_label = (
                    "error"
                    if stats.error is not None
                    else (
                        "aborted"
                        if (stats.aborted and not self._stopped_by_seq)
                        else "ok"
                    )
                )
                with self._stats_lock:
                    if self._active_gen is active_gen:
                        self._active_gen = None
                    self._last_gen = {
                        "model": active_gen.model,
                        "status": status_label,
                        "prompt_tokens": stats.prompt_tokens,
                        "prefill_tokens": stats.prefill_tokens,
                        "cached_tokens": stats.cached_tokens,
                        "prompt_cache_hit": stats.prompt_cache_hit,
                        "completion_tokens": stats.completion_tokens,
                        "prefill_time_ms": round(eff_prefill_ms, 1),
                        "prefill_tokens_per_sec": round(prefill_tps, 2),
                        "generate_time_ms": round(eff_gen_ms, 1),
                        "generate_tokens_per_sec": round(gen_tps, 2),
                        "kv_cache_size": stats.kv_cache_size,
                        "memory_usage_mb": round(stats.memory_usage_mb, 1),
                        "finished_at": round(time.time(), 3),
                    }
                    self._total_requests += 1
                    if status_label == "error":
                        self._total_errors += 1
                    elif status_label == "aborted":
                        self._total_aborted += 1
                    self._total_prompt_tokens += stats.prompt_tokens
                    self._total_prefill_tokens += stats.prefill_tokens
                    self._total_cached_tokens += stats.cached_tokens
                    if stats.cached_tokens > 0:
                        self._total_cache_hits += 1
                    self._total_completion_tokens += stats.completion_tokens
                    if eff_prefill_ms > 0.0 and timed_prefill_tok > 0:
                        self._total_prefill_tokens_timed += timed_prefill_tok
                        self._total_prefill_ms += eff_prefill_ms
                    if eff_gen_ms > 0.0 and stats.completion_tokens > 0:
                        self._total_gen_tokens_timed += stats.completion_tokens
                        self._total_gen_ms += eff_gen_ms
                if self.config.show_perf and stats.error is None:
                    log_prefill_tps = (
                        timed_prefill_tok / (stats.prefill_time_ms / 1000.0)
                        if stats.prefill_time_ms > 0 and timed_prefill_tok > 0
                        else 0.0
                    )
                    log_gen_tps = (
                        stats.completion_tokens / (stats.generate_time_ms / 1000.0)
                        if stats.generate_time_ms > 0
                        else 0.0
                    )
                    cache_note = (
                        f" ({stats.cached_tokens} cached via {stats.prompt_cache_hit or 'cache'})"
                        if stats.cached_tokens > 0
                        else ""
                    )
                    print(
                        f"[perf] prefill: {stats.prefill_tokens}/{stats.prompt_tokens} tok{cache_note} / "
                        f"{stats.prefill_time_ms:.1f} ms ({log_prefill_tps:.2f} tok/s) | "
                        f"generate: {stats.completion_tokens} tok / {stats.generate_time_ms:.1f} ms ({log_gen_tps:.2f} tok/s) | "
                        f"mem: {stats.memory_usage_mb:.1f} MB | "
                        f"sampling: temp={sampling_params.temperature:.2f} top_k={sampling_params.top_k} "
                        f"top_p={sampling_params.top_p:.2f} rep={sampling_params.repeat_penalty:.2f} "
                        f"freq={sampling_params.frequency_penalty:.2f} pres={sampling_params.presence_penalty:.2f} "
                        f"think={'on' if enable_thinking else 'off'} ckpt={'on' if checkpoint_params is not None else 'off'}",
                        file=sys.stderr,
                        flush=True,
                    )
                if stats.error is not None or self._abort_requested:
                    self._last_in_memory_prompt = None
                    try:
                        model.clear_kv_cache(keep_system_prompt=False)
                    except Exception:
                        logger.debug(
                            "clear_kv_cache after error/abort ignored error",
                            exc_info=True,
                        )
                elif multimodal_active:
                    self._last_in_memory_prompt = None
                elif checkpoint_params is not None and (
                    temp_save_path is not None
                    or disk_cache_loaded_id is not None
                    or used_static_cache
                ):
                    # On RKLLM v2.0.0, neither save_prompt_cache=1 nor
                    # rkllm_load_prompt_cache() leaves live in-memory checkpoints
                    # intact for the following turn.
                    self._last_in_memory_prompt = None
                elif isinstance(prompt_or_tokens, str) and (
                    self.config.prefix_cache or checkpoint_params is not None
                ):
                    self._last_in_memory_prompt = normalize_reusable_prefix(
                        prompt_or_tokens
                    )
                else:
                    self._last_in_memory_prompt = None
                loop.call_soon_threadsafe(event_queue.put_nowait, ("done", stats))
            return stats

        try:
            future = loop.run_in_executor(self._executor, worker)
        except BaseException:
            with self._stats_lock:
                if self._active_gen is active_gen:
                    self._active_gen = None
            raise
        return event_queue, future

    def abort_current(self, *, stopped_by_seq: bool = False) -> None:
        self._abort_requested = True
        if stopped_by_seq:
            self._stopped_by_seq = True
        if self.model is not None:
            try:
                self.model.abort()
            except Exception:
                logger.debug("rkllm_abort ignored error", exc_info=True)


def _openai_error(
    status_code: int,
    message: str,
    error_type: str | None = None,
    code: str | int | None = None,
) -> JSONResponse:
    if error_type is None:
        if status_code == 401:
            error_type = "authentication_error"
        elif status_code == 404:
            error_type = "not_found_error"
        elif status_code >= 500:
            error_type = "server_error"
        else:
            error_type = "invalid_request_error"
    return JSONResponse(
        status_code=status_code,
        content={
            "error": {
                "message": message,
                "type": error_type,
                "code": status_code if code is None else code,
            }
        },
    )


def _classify_generation_error(
    stats: GenerationStats,
    prompt_or_tokens: str | list[int],
    max_context_len: int,
) -> tuple[int, str, str, str | int]:
    """Classify an RKLLM failure, surfacing likely context-length overflows as HTTP 400."""
    base_msg = stats.error or "RKLLM inference failed"
    if (
        stats.completion_tokens == 0
        and stats.prefill_time_ms <= 0.0
        and max_context_len > 0
    ):
        if (
            isinstance(prompt_or_tokens, list)
            and len(prompt_or_tokens) >= max_context_len
        ):
            return (
                400,
                (
                    f"This model's maximum context length is {max_context_len} tokens. "
                    f"Your messages resulted in {len(prompt_or_tokens)} tokens. "
                    "Please reduce the length of the messages."
                ),
                "invalid_request_error",
                "context_length_exceeded",
            )
        if (
            isinstance(prompt_or_tokens, str)
            and len(prompt_or_tokens) >= max_context_len * 2
        ):
            return (
                400,
                (
                    f"This model's maximum context length is {max_context_len} tokens. "
                    f"Your prompt ({len(prompt_or_tokens)} chars) appears to exceed the "
                    f"context limit ({base_msg}). Please reduce the length of the messages."
                ),
                "invalid_request_error",
                "context_length_exceeded",
            )
    return 500, base_msg, "server_error", 500


class _ManagedStreamingResponse(StreamingResponse):
    """StreamingResponse that guarantees async cleanup even if iteration never starts."""

    def __init__(self, content: AsyncIterator[str], cleanup, **kwargs: Any):
        super().__init__(content, **kwargs)
        self._cleanup = cleanup
        self._cleaned = False

    async def __call__(self, scope, receive, send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            if not self._cleaned:
                self._cleaned = True
                await self._cleanup()


def _sampling_dict(sp: RKLLMSamplingParam) -> dict[str, Any]:
    return {
        "temperature": round(float(sp.temperature), 4),
        "top_k": int(sp.top_k),
        "top_p": round(float(sp.top_p), 4),
        "repeat_penalty": round(float(sp.repeat_penalty), 4),
        "frequency_penalty": round(float(sp.frequency_penalty), 4),
        "presence_penalty": round(float(sp.presence_penalty), 4),
    }


def _format_sampling(sp: RKLLMSamplingParam) -> str:
    return (
        f"temp={sp.temperature:.2f} top_k={sp.top_k} top_p={sp.top_p:.2f} "
        f"rep={sp.repeat_penalty:.2f} freq={sp.frequency_penalty:.2f} "
        f"pres={sp.presence_penalty:.2f}"
    )


def _extract_tool_names(tools: list[dict[str, Any]] | None) -> list[str]:
    if not tools:
        return []
    names: list[str] = []
    for t in tools:
        if isinstance(t, dict):
            fn = t.get("function")
            if isinstance(fn, dict) and isinstance(fn.get("name"), str):
                names.append(fn["name"])
            elif isinstance(t.get("name"), str):
                names.append(t["name"])
    return names


def _client_sampling_overrides(req: Any) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key in (
        "temperature",
        "top_p",
        "top_k",
        "repeat_penalty",
        "repetition_penalty",
        "frequency_penalty",
        "presence_penalty",
        "max_tokens",
        "max_completion_tokens",
        "enable_thinking",
        "reasoning_effort",
        "chat_template_kwargs",
    ):
        val = getattr(req, key, None)
        if val is not None:
            out[key] = val
    return out


def _write_trace_record(trace_file: str | None, record: dict[str, Any]) -> None:
    if not trace_file:
        return
    try:
        path = Path(trace_file)
        path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(record, ensure_ascii=False) + "\n"
        with path.open("a", encoding="utf-8") as fh:
            fh.write(line)
    except Exception:
        logger.warning("Failed to append trace record to %s", trace_file, exc_info=True)


class _RequestLogContext:
    """Tracks per-request structured diagnostics and optional JSONL trace output."""

    def __init__(
        self,
        *,
        request_id: str,
        endpoint: str,
        model: str,
        stream: bool,
        messages_count: int,
        tool_names: list[str],
        image_count: int,
        client_overrides: dict[str, Any],
        trace_file: str | None,
    ):
        self.request_id = request_id
        self.endpoint = endpoint
        self.model = model
        self.stream = stream
        self.messages_count = messages_count
        self.tool_names = tool_names
        self.image_count = image_count
        self.client_overrides = client_overrides
        self.trace_file = trace_file
        self._enqueued_at = time.perf_counter()
        self._started_at: float | None = None
        self.queue_wait_ms: float = 0.0
        self.chat_template: str = ""
        self.enable_thinking: bool = False
        self.checkpoint_on: bool = False
        self.max_new_tokens: int = 0
        self.effective_sampling: dict[str, Any] = {}
        self.rendered_prompt: str | None = None
        self.prompt_chars: int = 0
        self.prompt_input_tokens: int | None = None
        self._capture_raw = bool(trace_file) or logger.isEnabledFor(logging.DEBUG)
        self.raw_chunks: list[str] = []
        self._finished = False

    def on_start(
        self,
        *,
        prompt_or_tokens: str | list[int],
        chat_template: str,
        enable_thinking: bool,
        checkpoint_on: bool,
        sampling_params: RKLLMSamplingParam,
        max_new_tokens: int,
    ) -> None:
        now = time.perf_counter()
        self._started_at = now
        self.queue_wait_ms = (now - self._enqueued_at) * 1000.0
        self.chat_template = chat_template
        self.enable_thinking = enable_thinking
        self.checkpoint_on = checkpoint_on
        self.max_new_tokens = max_new_tokens
        self.effective_sampling = _sampling_dict(sampling_params)
        if isinstance(prompt_or_tokens, str):
            self.prompt_chars = len(prompt_or_tokens)
            if self._capture_raw:
                self.rendered_prompt = prompt_or_tokens
        else:
            self.prompt_input_tokens = len(prompt_or_tokens)

        prompt_desc = (
            f"prompt_chars={self.prompt_chars}"
            if self.prompt_input_tokens is None
            else f"prompt_ids={self.prompt_input_tokens}"
        )
        tools_desc = ",".join(self.tool_names) if self.tool_names else "none"
        overrides_desc = (
            json.dumps(self.client_overrides, ensure_ascii=False)
            if self.client_overrides
            else "{}"
        )
        logger.info(
            "[%s] start endpoint=%s model=%s stream=%s template=%s msgs=%d tools=[%s] imgs=%d "
            "%s think=%s ckpt=%s max_new=%d queue_wait_ms=%.1f sampling=(%s) client=%s",
            self.request_id,
            self.endpoint,
            self.model,
            self.stream,
            self.chat_template,
            self.messages_count,
            tools_desc,
            self.image_count,
            prompt_desc,
            "on" if self.enable_thinking else "off",
            "on" if self.checkpoint_on else "off",
            self.max_new_tokens,
            self.queue_wait_ms,
            _format_sampling(sampling_params),
            overrides_desc,
        )
        if logger.isEnabledFor(logging.DEBUG) and self.rendered_prompt is not None:
            logger.debug("[%s] prompt:\n%s", self.request_id, self.rendered_prompt)

    def on_raw_chunk(self, text: str) -> None:
        if self._capture_raw and text:
            self.raw_chunks.append(text)

    def on_finish(
        self,
        stats: GenerationStats,
        *,
        finish_reason: str | None = None,
        parser: OutputStreamParser | None = None,
        error_code: str | int | None = None,
        error_message: str | None = None,
        aborted: bool = False,
    ) -> None:
        if self._finished:
            return
        self._finished = True
        now = time.perf_counter()
        total_ms = (now - self._enqueued_at) * 1000.0
        run_ms = (now - self._started_at) * 1000.0 if self._started_at else 0.0
        eff_aborted = aborted or stats.aborted
        is_error = bool(error_message or (stats.error and not stats.stopped_by_seq))
        status_label = "error" if is_error else ("aborted" if eff_aborted else "ok")

        content_text = parser.content_text if parser is not None else ""
        reasoning_text = parser.reasoning_text if parser is not None else ""
        parsed_tools = (
            [tc.to_openai_dict() for tc in parser.tool_calls]
            if parser is not None
            else []
        )
        parsed_tool_names = [
            tc["function"]["name"] for tc in parsed_tools if "function" in tc
        ]
        gen_tps = (
            stats.completion_tokens / (stats.generate_time_ms / 1000.0)
            if stats.generate_time_ms > 0
            else 0.0
        )

        msg = (
            "[%s] done status=%s finish=%s prompt_tok=%d (cached=%d%s) gen_tok=%d prefill_ms=%.1f "
            "gen_ms=%.1f (%.2f tok/s) run_ms=%.1f total_ms=%.1f kv_pos=%d "
            "content_chars=%d reasoning_chars=%d tool_calls=[%s] mem_mb=%.1f"
        )
        cache_src = f"/{stats.prompt_cache_hit}" if stats.prompt_cache_hit else ""
        args: list[Any] = [
            self.request_id,
            status_label,
            finish_reason or "-",
            stats.prompt_tokens,
            stats.cached_tokens,
            cache_src,
            stats.completion_tokens,
            stats.prefill_time_ms,
            stats.generate_time_ms,
            gen_tps,
            run_ms,
            total_ms,
            stats.kv_cache_size,
            len(content_text),
            len(reasoning_text),
            ",".join(parsed_tool_names),
            stats.memory_usage_mb,
        ]
        if is_error:
            msg += " error_code=%s error=%s"
            args.extend([error_code, error_message or stats.error])
            logger.error(msg, *args)
        elif eff_aborted:
            logger.warning(msg, *args)
        else:
            logger.info(msg, *args)

        raw_output = "".join(self.raw_chunks) if self._capture_raw else None
        if logger.isEnabledFor(logging.DEBUG) and raw_output is not None:
            logger.debug("[%s] raw_output:\n%s", self.request_id, raw_output)

        if self.trace_file:
            record: dict[str, Any] = {
                "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "request_id": self.request_id,
                "endpoint": self.endpoint,
                "model": self.model,
                "stream": self.stream,
                "chat_template": self.chat_template,
                "enable_thinking": self.enable_thinking,
                "checkpoint": self.checkpoint_on,
                "messages_count": self.messages_count,
                "tool_names": self.tool_names,
                "image_count": self.image_count,
                "prompt_chars": self.prompt_chars,
                "prompt_input_tokens": self.prompt_input_tokens,
                "client_overrides": self.client_overrides,
                "effective_sampling": self.effective_sampling,
                "max_new_tokens": self.max_new_tokens,
                "status": status_label,
                "finish_reason": finish_reason,
                "aborted": eff_aborted,
                "error": (
                    {"code": error_code, "message": error_message or stats.error}
                    if is_error
                    else None
                ),
                "usage": {
                    "prompt_tokens": stats.prompt_tokens,
                    "prefill_tokens": stats.prefill_tokens,
                    "cached_tokens": stats.cached_tokens,
                    "prompt_cache_hit": stats.prompt_cache_hit,
                    "completion_tokens": stats.completion_tokens,
                    "total_tokens": stats.prompt_tokens + stats.completion_tokens,
                },
                "timings": {
                    "queue_wait_ms": round(self.queue_wait_ms, 1),
                    "prefill_ms": round(stats.prefill_time_ms, 1),
                    "generate_ms": round(stats.generate_time_ms, 1),
                    "run_ms": round(run_ms, 1),
                    "total_ms": round(total_ms, 1),
                },
                "kv_cache_size": stats.kv_cache_size,
                "memory_usage_mb": round(stats.memory_usage_mb, 1),
                "rendered_prompt": self.rendered_prompt,
                "raw_output": raw_output,
                "parsed_reasoning": reasoning_text,
                "parsed_content": content_text,
                "parsed_tool_calls": parsed_tools,
            }
            _write_trace_record(self.trace_file, record)


def _sse_line(payload: dict[str, Any]) -> str:
    seq = payload.get("seq")
    if seq is None and isinstance(payload.get("job"), dict):
        seq = payload["job"].get("seq")
    prefix = f"id: {seq}\n" if isinstance(seq, int) and seq > 0 else ""
    return f"{prefix}data: {json.dumps(payload, ensure_ascii=False)}\n\n"


_HARNESS_TOKEN_META_PLACEHOLDER = '<meta name="rkllm-harness-token" content="" />'


def _inject_harness_token(html_text: str, token: str) -> str:
    meta_tag = f'<meta name="rkllm-harness-token" content="{token}" />'
    if _HARNESS_TOKEN_META_PLACEHOLDER in html_text:
        return html_text.replace(_HARNESS_TOKEN_META_PLACEHOLDER, meta_tag, 1)
    idx = html_text.lower().find("</head>")
    if idx != -1:
        return html_text[:idx] + f"  {meta_tag}\n" + html_text[idx:]
    return meta_tag + "\n" + html_text


def _inject_webui_title(html_text: str, title: str | None) -> str:
    clean = (title or "").strip()
    if not clean:
        return html_text
    escaped_text = html.escape(clean, quote=False)
    escaped_attr = html.escape(clean, quote=True)
    html_text = html_text.replace(
        "<title>RKLLM Chat</title>", f"<title>{escaped_text}</title>", 1
    )
    html_text = html_text.replace(
        '<meta name="apple-mobile-web-app-title" content="RKLLM" />',
        f'<meta name="apple-mobile-web-app-title" content="{escaped_attr}" />',
        1,
    )
    return html_text


class _ScopedCORSMiddleware:
    """Apply wildcard CORS only to OpenAI-compatible API and /health endpoints,
    never to WebUI HTML/static files or same-origin harness endpoints."""

    def __init__(self, app):
        self._app = app
        self._cors = CORSMiddleware(
            app,
            allow_origins=["*"],
            allow_credentials=False,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    @staticmethod
    def _allows_wildcard_cors(path: str) -> bool:
        if path in (
            "/health",
            "/v1/chat/completions",
            "/v1/completions",
            "/v1/kv_cache/clear",
            "/v1/models",
        ):
            return True
        if path.startswith("/v1/models/") and path != "/v1/models/select":
            return True
        return False

    async def __call__(self, scope, receive, send):
        if scope.get("type") == "http" and self._allows_wildcard_cors(
            scope.get("path", "")
        ):
            await self._cors(scope, receive, send)
            return
        await self._app(scope, receive, send)


def create_app(
    engine: RKLLMServerEngine,
    *,
    web_fetcher=safe_web_fetch,
    pdf_extractor=safe_pdf_extract,
    pyodide_cache: PyodideAssetCache | None = None,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        engine.start()
        try:
            yield
        finally:
            await engine.shutdown_jobs()
            engine.stop()

    app = FastAPI(
        title="RKLLM OpenAI-Compatible Server",
        version="2.0.0",
        lifespan=lifespan,
    )
    app.state.engine = engine
    harness_token = secrets.token_urlsafe(32)
    app.state.harness_token = harness_token

    app.add_middleware(_ScopedCORSMiddleware)

    @app.exception_handler(HTTPException)
    async def _http_exc_handler(_request: Request, exc: HTTPException):
        return _openai_error(exc.status_code, str(exc.detail))

    async def verify_auth(authorization: str | None = Header(default=None)):
        expected = engine.config.api_key
        if not expected:
            return
        if not authorization or not authorization.startswith("Bearer "):
            raise HTTPException(status_code=401, detail="Missing Bearer API key")
        token = authorization[len("Bearer ") :].strip()
        if not hmac.compare_digest(token, expected):
            raise HTTPException(status_code=401, detail="Invalid API key")

    def _normalize_netloc(netloc: str, scheme: str = "") -> str:
        val = netloc.strip().lower()
        if scheme == "http" and val.endswith(":80"):
            return val[:-3]
        if scheme == "https" and val.endswith(":443"):
            return val[:-4]
        return val

    async def verify_same_origin(request: Request):
        sec_fetch_site = (request.headers.get("sec-fetch-site") or "").strip().lower()
        if sec_fetch_site in ("cross-site", "same-site"):
            raise HTTPException(
                status_code=403,
                detail="Cross-origin browser requests are not allowed for this endpoint.",
            )
        origin = (request.headers.get("origin") or "").strip()
        if not origin:
            return
        if origin.lower() == "null":
            raise HTTPException(
                status_code=403,
                detail="Null-origin requests are not allowed for this endpoint.",
            )
        parsed_origin = urlparse(origin)
        origin_host = _normalize_netloc(parsed_origin.netloc, parsed_origin.scheme)
        allowed_hosts: set[str] = set()
        for hdr in ("host", "x-forwarded-host"):
            raw = (request.headers.get(hdr) or "").strip()
            if raw:
                first = raw.split(",", 1)[0].strip()
                allowed_hosts.add(_normalize_netloc(first, parsed_origin.scheme))
                allowed_hosts.add(first.lower())
        if not origin_host or origin_host not in allowed_hosts:
            raise HTTPException(
                status_code=403,
                detail="Cross-origin browser requests are not allowed for this endpoint.",
            )

    async def verify_harness_auth(
        request: Request,
        authorization: str | None = Header(default=None),
        x_rkllm_harness_token: str | None = Header(
            default=None, alias="X-RKLLM-Harness-Token"
        ),
    ):
        await verify_same_origin(request)
        if engine.config.api_key:
            await verify_auth(authorization=authorization)
            return
        token = (x_rkllm_harness_token or "").strip()
        if not token or not hmac.compare_digest(token, harness_token):
            raise HTTPException(
                status_code=401,
                detail="Missing or invalid WebUI harness token. Reload the page if the server was restarted.",
            )

    webui_root: Path | None = None
    if engine.config.webui_dir:
        candidate = Path(engine.config.webui_dir)
        if candidate.is_dir() and (candidate / "index.html").is_file():
            webui_root = candidate.resolve()

    resolved_pyodide_cache = pyodide_cache
    if resolved_pyodide_cache is None and engine.config.enable_pyodide_cache:
        bundled_lock = (
            webui_root / "vendor" / "pyodide" / "pyodide-lock.json"
            if webui_root is not None
            else None
        )
        resolved_pyodide_cache = PyodideAssetCache(
            cache_dir=engine.config.pyodide_cache_dir,
            lockfile_path=(
                bundled_lock if (bundled_lock and bundled_lock.is_file()) else None
            ),
            max_cache_bytes=max(1, engine.config.pyodide_max_cache_mb) * 1024 * 1024,
            offline=engine.config.offline,
        )

    quickjs_available = (
        webui_root is not None
        and (webui_root / "vendor" / "quickjs" / "quickjs.js").is_file()
        and (webui_root / "vendor" / "quickjs" / "emscripten-module.wasm").is_file()
    )
    docs_available = (
        webui_root is not None
        and (webui_root / "vendor" / "docs" / "docs-parser.js").is_file()
    )

    def _health_payload() -> dict[str, Any]:
        cache_summary = engine.prompt_cache_manager.stats_summary()
        cache_summary["auto_save"] = engine._inline_auto_prompt_cache_enabled()
        cache_summary["static_path"] = engine.config.prompt_cache_path
        return {
            "status": "ok",
            "model": engine.active_model_name,
            "models": list(engine.model_profiles.keys()),
            "switching_to": engine.switching_to,
            "busy": engine.busy,
            "queued": engine.queued,
            "queue": engine.get_queue_snapshot(),
            "async_jobs": True,
            "max_context_len": engine.config.max_context_len,
            "chat_template": engine.chat_template,
            "prefix_cache": engine.config.prefix_cache,
            "checkpoint": engine.config.checkpoint,
            "prompt_cache": cache_summary,
            "webui": webui_root is not None,
            "webui_title": ((engine.config.webui_title or "").strip() or "RKLLM Chat"),
            "offline": engine.config.offline,
            "web_fetch": engine.config.enable_web_fetch,
            "pdf_extract": engine.config.enable_pdf_extract,
            "quickjs": quickjs_available,
            "pyodide": resolved_pyodide_cache is not None,
            "pyodide_cache_mode": (
                resolved_pyodide_cache.mode
                if resolved_pyodide_cache is not None
                else "disabled"
            ),
            "docs": docs_available,
            "vision": engine.has_vision,
            "stats": engine.get_stats_snapshot(),
        }

    @app.get("/health")
    async def health():
        return _health_payload()

    @app.get("/v1/models", dependencies=[Depends(verify_auth)])
    async def list_models():
        return {
            "object": "list",
            "data": [
                {
                    "id": mid,
                    "object": "model",
                    "created": engine.config.created,
                    "owned_by": "rkllm",
                    "active": mid == engine.active_model_name,
                    "vision": bool(prof.vision_model_path),
                }
                for mid, prof in engine.model_profiles.items()
            ],
        }

    @app.post(
        "/v1/models/select",
        dependencies=[Depends(verify_same_origin), Depends(verify_auth)],
    )
    async def select_model(req: SelectModelRequest):
        target = req.model.strip()
        if target not in engine.model_profiles:
            raise HTTPException(
                status_code=404,
                detail=f"Model '{target}' not found. Available: {', '.join(engine.model_profiles.keys())}",
            )
        try:
            await engine.switch_model(target)
        except Exception as exc:
            logger.exception("Failed to switch to model '%s'", target)
            return _openai_error(500, f"Failed to load model '{target}': {exc}")
        return _health_payload()

    @app.get("/v1/models/{model_id:path}", dependencies=[Depends(verify_auth)])
    async def get_model(model_id: str):
        prof = engine.model_profiles.get(model_id)
        if prof is None:
            raise HTTPException(status_code=404, detail=f"Model '{model_id}' not found")
        return {
            "id": model_id,
            "object": "model",
            "created": engine.config.created,
            "owned_by": "rkllm",
            "active": model_id == engine.active_model_name,
            "vision": bool(prof.vision_model_path),
        }

    @app.post("/v1/kv_cache/clear", dependencies=[Depends(verify_auth)])
    async def clear_kv_cache(keep_system_prompt: bool = False):
        await engine.clear_kv_cache(keep_system_prompt=keep_system_prompt)
        return {"status": "cleared", "keep_system_prompt": keep_system_prompt}

    @app.get("/v1/prompt_cache", dependencies=[Depends(verify_auth)])
    async def list_prompt_cache(model: str | None = None):
        summary = engine.prompt_cache_manager.stats_summary()
        entries = engine.prompt_cache_manager.list_entries(model_name=model)
        return {
            "object": "list",
            "prefix_cache": engine.config.prefix_cache,
            "checkpoint": engine.config.checkpoint,
            "auto_prompt_cache": engine.config.auto_prompt_cache,
            "static_prompt_cache_path": engine.config.prompt_cache_path,
            "active_model": engine.active_model_name,
            "active_model_cache_key": engine.active_model_cache_key,
            "summary": summary,
            "data": [
                e.to_public_dict(engine.prompt_cache_manager.cache_dir) for e in entries
            ],
        }

    @app.post(
        "/v1/prompt_cache/save",
        dependencies=[Depends(verify_same_origin), Depends(verify_auth)],
    )
    async def save_prompt_cache(req: SavePromptCacheRequest):
        try:
            target_model = engine.resolve_requested_model(req.model)
        except KeyError as exc:
            return _openai_error(404, str(exc.args[0]))

        raw_messages = (
            [m.model_dump(exclude_none=True) for m in req.messages]
            if req.messages is not None
            else None
        )
        try:
            entry, stats = await engine.save_prompt_cache_prefix(
                model_name=target_model,
                prompt=req.prompt,
                system=req.system,
                messages=raw_messages,
                tools=req.tools,
                tool_choice=req.tool_choice,
                response_format=req.response_format,
                enable_thinking=req.enable_thinking,
                add_generation_prompt=req.add_generation_prompt,
                label=req.label,
                prompt_cache_key=req.prompt_cache_key,
                pinned=req.pinned,
            )
        except ValueError as exc:
            return _openai_error(400, str(exc))
        except Exception as exc:
            logger.exception("Failed to save prompt cache")
            return _openai_error(500, f"Failed to save prompt cache: {exc}")

        return {
            "status": "saved",
            "entry": entry.to_public_dict(engine.prompt_cache_manager.cache_dir),
            "prefill_tokens": stats.prefill_tokens,
            "prompt_tokens": stats.prompt_tokens,
            "prefill_time_ms": round(stats.prefill_time_ms, 1),
        }

    @app.delete(
        "/v1/prompt_cache/{cache_id}",
        dependencies=[Depends(verify_same_origin), Depends(verify_auth)],
    )
    async def delete_prompt_cache_entry(cache_id: str):
        removed = engine.prompt_cache_manager.remove(cache_id)
        if removed is None:
            return _openai_error(404, f"Prompt cache entry '{cache_id}' not found")
        return {
            "status": "deleted",
            "cache_id": removed.cache_id,
            "size_bytes": removed.size_bytes,
        }

    @app.post(
        "/v1/prompt_cache/clear",
        dependencies=[Depends(verify_same_origin), Depends(verify_auth)],
    )
    async def clear_prompt_cache(
        include_pinned: bool = False,
        model: str | None = None,
    ):
        removed = engine.prompt_cache_manager.clear(
            include_pinned=include_pinned,
            model_name=model,
        )
        await engine.clear_kv_cache(keep_system_prompt=False)
        return {
            "status": "cleared",
            "removed": removed,
            "include_pinned": include_pinned,
            "model": model,
        }

    @app.post(
        "/v1/tools/fetch",
        dependencies=[Depends(verify_harness_auth)],
    )
    async def tools_web_fetch(req: WebFetchRequest):
        if not engine.config.enable_web_fetch:
            return _openai_error(403, "web_fetch tool is disabled on this server.")
        try:
            result = await asyncio.to_thread(
                web_fetcher, req.url, max_chars=req.max_chars
            )
        except WebFetchError as exc:
            return _openai_error(exc.status_code, exc.message)
        return result.to_dict()

    @app.post(
        "/v1/tools/pdf",
        dependencies=[Depends(verify_harness_auth)],
    )
    async def tools_pdf_extract(req: PdfExtractRequest):
        if not engine.config.enable_pdf_extract:
            return _openai_error(403, "pdf_extract tool is disabled on this server.")
        try:
            result = await asyncio.to_thread(
                pdf_extractor,
                data_base64=req.data_base64,
                url=req.url,
                start_page=req.start_page,
                end_page=req.end_page,
                max_chars=req.max_chars,
                backend=req.backend,
                offline=engine.config.offline,
            )
        except PdfExtractError as exc:
            return _openai_error(exc.status_code, exc.message)
        return result.to_dict()

    @app.get(
        "/vendor/pyodide/available",
        include_in_schema=False,
        dependencies=[Depends(verify_harness_auth)],
    )
    async def vendor_pyodide_available():
        if resolved_pyodide_cache is None:
            raise HTTPException(
                status_code=404, detail="Pyodide asset cache is disabled."
            )
        return await asyncio.to_thread(resolved_pyodide_cache.list_available)

    @app.get(
        "/vendor/pyodide/{filename}",
        include_in_schema=False,
        dependencies=[Depends(verify_harness_auth)],
    )
    async def vendor_pyodide_asset(filename: str):
        if resolved_pyodide_cache is None:
            raise HTTPException(
                status_code=404, detail="Pyodide asset cache is disabled."
            )
        try:
            asset_path, media_type = await asyncio.to_thread(
                resolved_pyodide_cache.get_asset, filename
            )
        except PyodideCacheError as exc:
            return _openai_error(exc.status_code, exc.message)
        # Only versioned wheel filenames are safely immutable across Pyodide upgrades;
        # unversioned core filenames (pyodide.js, pyodide-lock.json, etc.) use ETag revalidation.
        cache_control = (
            "private, max-age=31536000, immutable"
            if filename.lower().endswith(".whl")
            else "no-cache"
        )
        return FileResponse(
            asset_path,
            media_type=media_type,
            headers={"Cache-Control": cache_control},
        )

    def _validate_chat_request(
        req: ChatCompletionRequest,
    ) -> (
        tuple[
            str,
            list[dict[str, Any]],
            list[bytes],
            int,
            list[str],
            bool,
            float | None,
        ]
        | JSONResponse
    ):
        try:
            target_model = engine.resolve_requested_model(req.model)
        except KeyError as exc:
            return _openai_error(404, str(exc.args[0]))

        target_profile = engine.model_profiles[target_model]
        raw_messages = [m.model_dump(exclude_none=True) for m in req.messages]
        # Pre-validate images before acquiring the NPU lock or starting SSE stream
        from rkllm.chat import extract_message_parts

        req_images: list[str] = []
        for m in raw_messages:
            if m.get("role") == "user":
                _, imgs = extract_message_parts(m.get("content"))
                if imgs:
                    req_images.extend(imgs)

        raw_images: list[bytes] = []
        if req_images:
            target_has_vision = bool(target_profile.vision_model_path) or (
                engine._external_vision and engine.vision_encoder is not None
            )
            if not target_has_vision:
                return _openai_error(
                    400,
                    "Multimodal image input requires starting the server with --vision-model <path.rknn>.",
                )
            if len(req_images) > DEFAULT_MAX_IMAGES_PER_REQUEST:
                return _openai_error(
                    400,
                    f"Too many images ({len(req_images)}); maximum is {DEFAULT_MAX_IMAGES_PER_REQUEST} per request.",
                )
            try:
                raw_images = [decode_data_image_url(u) for u in req_images]
            except VisionError as exc:
                return _openai_error(exc.status_code, exc.message)

        max_new_tokens = (
            req.max_completion_tokens
            if req.max_completion_tokens is not None
            else (req.max_tokens if req.max_tokens is not None else 0)
        )
        stop_sequences = _normalize_stop(req.stop)
        parse_tools = bool(req.tools) and req.tool_choice != "none"
        eff_repeat_penalty = (
            req.repeat_penalty
            if req.repeat_penalty is not None
            else req.repetition_penalty
        )
        return (
            target_model,
            raw_messages,
            raw_images,
            max_new_tokens,
            stop_sequences,
            parse_tools,
            eff_repeat_penalty,
        )

    def _job_public_payload(job: ChatJob) -> dict[str, Any]:
        pos = None if job.is_terminal else engine.get_waiter_position(job.job_id)
        return job.to_public_dict(
            queue_position=pos,
            queue_depth=engine.queued,
        )

    async def _run_chat_job(
        job: ChatJob,
        req: ChatCompletionRequest,
        *,
        target_model: str,
        raw_messages: list[dict[str, Any]],
        raw_images: list[bytes],
        max_new_tokens: int,
        stop_sequences: list[str],
        parse_tools: bool,
        eff_repeat_penalty: float | None,
    ) -> None:
        req_log = _RequestLogContext(
            request_id=job.job_id,
            endpoint="/v1/chat/jobs",
            model=target_model,
            stream=True,
            messages_count=len(raw_messages),
            tool_names=_extract_tool_names(req.tools),
            image_count=len(raw_images),
            client_overrides=_client_sampling_overrides(req),
            trace_file=engine.config.trace_file,
        )
        try:
            if job._cancel_requested:
                engine.job_manager.finish_cancelled(job)
                return

            async with engine.acquire_slot(
                kind="chat",
                model=target_model,
                is_async=True,
                waiter_id=job.job_id,
            ):
                if job._cancel_requested:
                    engine.job_manager.finish_cancelled(job)
                    return

                if target_model != engine.active_model_name or engine.model is None:
                    engine.job_manager.publish_status(
                        job,
                        "switching_model",
                        queue_position=0,
                        queue_depth=engine.queued,
                    )
                    try:
                        await engine._ensure_active_model_locked(target_model)
                    except Exception as exc:
                        logger.exception(
                            "Async job %s failed switching to model '%s'",
                            job.job_id,
                            target_model,
                        )
                        err_msg = f"Failed to load model '{target_model}': {exc}"
                        req_log.on_finish(
                            GenerationStats(error=str(exc)),
                            error_code=500,
                            error_message=err_msg,
                        )
                        engine.job_manager.finish_failed(
                            job,
                            message=err_msg,
                            error_type="server_error",
                            code=500,
                        )
                        return

                if job._cancel_requested:
                    engine.job_manager.finish_cancelled(job)
                    return

                enable_thinking = _resolve_enable_thinking(
                    req, engine.config.enable_thinking
                )
                prepared = prepare_chat_prompt(
                    raw_messages,
                    template=engine.chat_template,
                    model_name=engine._model_hint,
                    enable_thinking=enable_thinking,
                    tools=req.tools,
                    tool_choice=req.tool_choice,
                    response_format=req.response_format,
                    hf_tokenizer=engine.hf_tokenizer,
                )
                # Release message list early to avoid retaining large prompts in RAM.
                raw_messages = []
                if prepared.images and not isinstance(prepared.prompt_or_tokens, str):
                    err_msg = (
                        "Multimodal image input requires a string chat template "
                        "(chatml, gemma4, or runtime)."
                    )
                    engine.job_manager.finish_failed(
                        job,
                        message=err_msg,
                        error_type="invalid_request_error",
                        code=400,
                    )
                    return

                sampling_params = _build_sampling_params(
                    engine.config,
                    enable_thinking=enable_thinking,
                    temperature=req.temperature,
                    top_p=req.top_p,
                    top_k=req.top_k,
                    repeat_penalty=eff_repeat_penalty,
                    frequency_penalty=req.frequency_penalty,
                    presence_penalty=req.presence_penalty,
                )
                parser = OutputStreamParser(
                    prefilled_thinking=prepared.prefilled_thinking,
                    parse_tools=parse_tools,
                    stop_sequences=stop_sequences,
                )
                req_log.on_start(
                    prompt_or_tokens=prepared.prompt_or_tokens,
                    chat_template=engine.chat_template,
                    enable_thinking=enable_thinking,
                    checkpoint_on=(
                        bool(engine._checkpoint_params()) and not bool(raw_images)
                    ),
                    sampling_params=sampling_params,
                    max_new_tokens=max_new_tokens,
                )
                engine.job_manager.publish_status(
                    job,
                    "vision" if raw_images else "prefill",
                    queue_position=0,
                    queue_depth=engine.queued,
                )
                queue, future = engine._start_generation(
                    prompt_or_tokens=prepared.prompt_or_tokens,
                    role=prepared.role,
                    enable_thinking=enable_thinking,
                    max_new_tokens=max_new_tokens,
                    sampling_params=sampling_params,
                    system_prompt=prepared.system_prompt,
                    runtime_tools_json=prepared.runtime_tools_json,
                    raw_images=raw_images or None,
                    prompt_cache_key=req.prompt_cache_key,
                )
                # Drop decoded image buffers once passed to worker thread.
                raw_images = []
                stats = GenerationStats()
                tool_index = 0
                aborted_sent = False

                try:
                    while True:
                        if job._cancel_requested and not aborted_sent:
                            aborted_sent = True
                            engine.abort_current()
                        try:
                            kind, payload = await asyncio.wait_for(
                                queue.get(), timeout=0.25
                            )
                        except TimeoutError:
                            continue
                        if kind == "text":
                            req_log.on_raw_chunk(payload)
                            delta = parser.feed(payload)
                            delta_tools: list[dict[str, Any]] = []
                            for tc in delta.tool_calls:
                                if not req.parallel_tool_calls and tool_index >= 1:
                                    continue
                                delta_tools.append(tc.to_openai_dict(index=tool_index))
                                tool_index += 1
                            engine.job_manager.append_delta(
                                job,
                                content=delta.content,
                                reasoning_content=delta.reasoning_content,
                                tool_calls=delta_tools or None,
                            )
                            if delta.stopped:
                                stats.stopped_by_seq = True
                                engine.abort_current(stopped_by_seq=True)
                        elif kind == "error":
                            stats.error = str(payload)
                        elif kind == "done":
                            stopped_flag = stats.stopped_by_seq
                            prev_err = stats.error
                            stats = payload
                            stats.stopped_by_seq = stopped_flag
                            if prev_err and not stats.error:
                                stats.error = prev_err
                            break
                except BaseException:
                    engine.abort_current()
                    raise
                finally:
                    # Always wait for the NPU worker thread to exit before releasing the slot.
                    try:
                        final_stats = await asyncio.shield(future)
                        if not stats.prompt_tokens and final_stats.prompt_tokens:
                            stats = final_stats
                    except BaseException:
                        pass

                if job._cancel_requested and not stats.stopped_by_seq:
                    req_log.on_finish(stats, parser=parser, aborted=True)
                    engine.job_manager.finish_cancelled(
                        job, usage=_usage_payload(stats)
                    )
                    return

                if stats.error and not stats.stopped_by_seq:
                    _err_status, err_msg, err_type, err_code = (
                        _classify_generation_error(
                            stats,
                            prepared.prompt_or_tokens,
                            engine.config.max_context_len,
                        )
                    )
                    req_log.on_finish(
                        stats,
                        parser=parser,
                        error_code=err_code,
                        error_message=err_msg,
                    )
                    engine.job_manager.finish_failed(
                        job,
                        message=err_msg,
                        error_type=err_type,
                        code=err_code,
                    )
                    return

                tail = parser.finish()
                tail_tools: list[dict[str, Any]] = []
                for tc in tail.tool_calls:
                    if not req.parallel_tool_calls and tool_index >= 1:
                        continue
                    tail_tools.append(tc.to_openai_dict(index=tool_index))
                    tool_index += 1
                engine.job_manager.append_delta(
                    job,
                    content=tail.content,
                    reasoning_content=tail.reasoning_content,
                    tool_calls=tail_tools or None,
                )
                if tail.stopped:
                    stats.stopped_by_seq = True

                reason = _finish_reason(
                    stats, max_new_tokens, has_tool_calls=(tool_index > 0)
                )
                req_log.on_finish(stats, finish_reason=reason, parser=parser)
                if tool_index > 0 and req.suspend_on_tool_call:
                    engine.job_manager.suspend_for_tool(
                        job,
                        finish_reason=reason,
                        usage=_usage_payload(stats),
                    )
                else:
                    engine.job_manager.finish_completed(
                        job,
                        finish_reason=reason,
                        usage=_usage_payload(stats),
                    )
        except asyncio.CancelledError:
            if not job.is_terminal:
                engine.job_manager.finish_cancelled(job)
        except Exception as exc:
            logger.exception("Unhandled error in async chat job %s", job.job_id)
            if not job.is_terminal:
                engine.job_manager.finish_failed(
                    job,
                    message=str(exc) or "Internal error executing async chat job",
                    error_type="server_error",
                    code=500,
                )

    async def _submit_chat_job(req: ChatCompletionRequest) -> JSONResponse:
        validated = _validate_chat_request(req)
        if isinstance(validated, JSONResponse):
            return validated
        (
            target_model,
            raw_messages,
            raw_images,
            max_new_tokens,
            stop_sequences,
            parse_tools,
            eff_repeat_penalty,
        ) = validated
        try:
            job, created_new = engine.job_manager.create_job(
                model=target_model,
                client_request_id=req.client_request_id,
                has_images=bool(raw_images),
                request_payload=req.model_dump(exclude_none=True),
            )
        except JobQueueFullError as exc:
            return _openai_error(
                429, str(exc), error_type="rate_limit_error", code="queue_full"
            )

        if created_new:
            job._task = asyncio.create_task(
                _run_chat_job(
                    job,
                    req,
                    target_model=target_model,
                    raw_messages=raw_messages,
                    raw_images=raw_images,
                    max_new_tokens=max_new_tokens,
                    stop_sequences=stop_sequences,
                    parse_tools=parse_tools,
                    eff_repeat_penalty=eff_repeat_penalty,
                ),
                name=f"rkllm-{job.job_id}",
            )
            # Let the task enter acquire_slot() so queue_position reflects its FIFO slot immediately.
            await asyncio.sleep(0)

        payload = _job_public_payload(job)
        status_code = 200 if (not created_new and job.is_terminal) else 202
        return JSONResponse(
            status_code=status_code,
            content=payload,
            headers={"Location": f"/v1/chat/jobs/{job.job_id}"},
        )

    @app.post(
        "/v1/chat/jobs",
        dependencies=[Depends(verify_same_origin), Depends(verify_auth)],
    )
    async def create_chat_job(req: ChatCompletionRequest):
        return await _submit_chat_job(req)

    @app.get(
        "/v1/chat/jobs",
        dependencies=[Depends(verify_same_origin), Depends(verify_auth)],
    )
    async def list_chat_jobs(limit: int = 50):
        jobs = engine.job_manager.list_jobs(limit=limit)
        depth = engine.queued
        return {
            "object": "list",
            "queue": engine.get_queue_snapshot(),
            "data": [
                j.to_summary_dict(
                    queue_position=(
                        None if j.is_terminal else engine.get_waiter_position(j.job_id)
                    ),
                    queue_depth=depth,
                )
                for j in jobs
            ],
        }

    @app.get(
        "/v1/chat/jobs/{job_id}",
        dependencies=[Depends(verify_same_origin), Depends(verify_auth)],
    )
    async def get_chat_job(job_id: str):
        job = engine.job_manager.get(job_id)
        if job is None:
            return _openai_error(404, f"Job '{job_id}' not found")
        return _job_public_payload(job)

    @app.get(
        "/v1/chat/jobs/{job_id}/events",
        dependencies=[Depends(verify_same_origin), Depends(verify_auth)],
    )
    async def stream_chat_job_events(
        job_id: str,
        request: Request,
        after: int = 0,
        last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
    ):
        job = engine.job_manager.get(job_id)
        if job is None:
            return _openai_error(404, f"Job '{job_id}' not found")

        eff_after = max(0, int(after))
        if eff_after == 0 and last_event_id:
            try:
                eff_after = max(0, int(last_event_id.strip()))
            except ValueError:
                eff_after = 0

        # Subscribe BEFORE planning replay so no deltas can slip between snapshot and stream.
        sub_q = engine.job_manager.subscribe(job)
        needs_snapshot, replay_events = engine.job_manager.get_replay_plan(
            job, eff_after
        )

        async def job_event_stream() -> AsyncIterator[str]:
            last_sent_seq = eff_after
            last_q_pos = engine.get_waiter_position(job.job_id)
            last_q_depth = engine.queued
            last_write_at = time.monotonic()
            try:
                if needs_snapshot:
                    snap = _job_public_payload(job)
                    last_sent_seq = max(last_sent_seq, int(snap["seq"]))
                    yield _sse_line({"type": "snapshot", "job": snap})
                    last_write_at = time.monotonic()
                    if job.is_terminal:
                        yield "data: [DONE]\n\n"
                        return
                else:
                    for ev in replay_events:
                        ev_seq = int(ev.get("seq") or 0)
                        if ev_seq > last_sent_seq:
                            last_sent_seq = ev_seq
                            yield _sse_line(ev)
                            last_write_at = time.monotonic()
                    if job.status == "queued":
                        yield _sse_line(
                            {
                                "type": "status",
                                "job_id": job.job_id,
                                "status": job.status,
                                "queue_position": last_q_pos,
                                "queue_depth": last_q_depth,
                                "seq": job.seq,
                                "elapsed_ms": job.elapsed_ms(),
                            }
                        )
                        last_write_at = time.monotonic()

                while True:
                    if await request.is_disconnected():
                        # Detach cleanly without aborting the background job!
                        return
                    try:
                        ev = await asyncio.wait_for(sub_q.get(), timeout=0.5)
                    except TimeoutError:
                        if await request.is_disconnected():
                            return
                        if job.is_terminal:
                            snap = _job_public_payload(job)
                            yield _sse_line({"type": "snapshot", "job": snap})
                            yield "data: [DONE]\n\n"
                            return
                        cur_pos = engine.get_waiter_position(job.job_id)
                        cur_depth = engine.queued
                        if job.status == "queued" and (
                            cur_pos != last_q_pos or cur_depth != last_q_depth
                        ):
                            last_q_pos = cur_pos
                            last_q_depth = cur_depth
                            yield _sse_line(
                                {
                                    "type": "status",
                                    "job_id": job.job_id,
                                    "status": job.status,
                                    "queue_position": cur_pos,
                                    "queue_depth": cur_depth,
                                    "seq": job.seq,
                                    "elapsed_ms": job.elapsed_ms(),
                                }
                            )
                            last_write_at = time.monotonic()
                        elif (
                            SSE_KEEPALIVE_INTERVAL_SECONDS > 0
                            and (time.monotonic() - last_write_at)
                            >= SSE_KEEPALIVE_INTERVAL_SECONDS
                        ):
                            yield ": keepalive\n\n"
                            last_write_at = time.monotonic()
                        continue

                    ev_type = ev.get("type")
                    ev_seq = int(ev.get("seq") or 0)
                    if ev_type == "delta" and ev_seq <= last_sent_seq:
                        continue
                    if ev_seq > last_sent_seq:
                        last_sent_seq = ev_seq
                    yield _sse_line(ev)
                    last_write_at = time.monotonic()
                    if ev_type in ("done", "error", "cancelled"):
                        yield "data: [DONE]\n\n"
                        return
            finally:
                engine.job_manager.unsubscribe(job, sub_q)

        return StreamingResponse(
            job_event_stream(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    @app.post(
        "/v1/chat/jobs/{job_id}/cancel",
        dependencies=[Depends(verify_same_origin), Depends(verify_auth)],
    )
    async def cancel_chat_job(job_id: str):
        job = engine.job_manager.get(job_id)
        if job is None:
            return _openai_error(404, f"Job '{job_id}' not found")
        if job.is_terminal:
            return _job_public_payload(job)
        job._cancel_requested = True
        if engine.cancel_queued_waiter(job.job_id):
            engine.job_manager.finish_cancelled(job)
        elif engine.is_slot_holder(job.job_id):
            engine.abort_current()
        return _job_public_payload(job)

    @app.delete(
        "/v1/chat/jobs/{job_id}",
        dependencies=[Depends(verify_same_origin), Depends(verify_auth)],
    )
    async def delete_chat_job(job_id: str):
        try:
            removed = engine.job_manager.delete(job_id)
        except ValueError as exc:
            return _openai_error(409, str(exc))
        if not removed:
            return _openai_error(404, f"Job '{job_id}' not found")
        return {"status": "deleted", "job_id": job_id}

    @app.post(
        "/v1/chat/jobs/{job_id}/tool_result",
        dependencies=[Depends(verify_same_origin), Depends(verify_auth)],
    )
    async def submit_chat_job_tool_result(job_id: str, body: ToolResultRequest):
        job = engine.job_manager.get(job_id)
        if job is None:
            return _openai_error(404, f"Job '{job_id}' not found")
        if job.status != "awaiting_client_tool":
            return _openai_error(
                409,
                f"Job '{job_id}' is '{job.status}', not 'awaiting_client_tool'.",
                code="invalid_job_state",
            )
        if not isinstance(job.request_payload, dict):
            return _openai_error(
                409,
                f"Job '{job_id}' has no saved request payload for continuation.",
                code="missing_request_payload",
            )

        updated_payload = dict(job.request_payload)
        msgs = list(updated_payload.get("messages") or [])
        assistant_msg: dict[str, Any] = {
            "role": "assistant",
            "content": job.content or "",
        }
        if job.tool_calls:
            assistant_msg["tool_calls"] = list(job.tool_calls)
        msgs.append(assistant_msg)

        if body.results:
            for item in body.results:
                tool_msg: dict[str, Any] = {
                    "role": "tool",
                    "content": item.content,
                }
                if item.tool_call_id:
                    tool_msg["tool_call_id"] = item.tool_call_id
                if item.name:
                    tool_msg["name"] = item.name
                msgs.append(tool_msg)
        else:
            tool_msg = {
                "role": "tool",
                "content": body.output,
            }
            if body.tool_call_id:
                tool_msg["tool_call_id"] = body.tool_call_id
            elif job.tool_calls:
                tc_id = job.tool_calls[0].get("id")
                if isinstance(tc_id, str) and tc_id:
                    tool_msg["tool_call_id"] = tc_id
            if body.name:
                tool_msg["name"] = body.name
            elif job.tool_calls:
                fn = job.tool_calls[0].get("function") or {}
                if isinstance(fn.get("name"), str) and fn["name"]:
                    tool_msg["name"] = fn["name"]
            msgs.append(tool_msg)

        updated_payload["messages"] = msgs
        try:
            cont_req = ChatCompletionRequest.model_validate(updated_payload)
        except Exception as exc:
            return _openai_error(400, f"Invalid continuation request: {exc}")

        validated = _validate_chat_request(cont_req)
        if isinstance(validated, JSONResponse):
            return validated
        (
            target_model,
            raw_messages,
            raw_images,
            max_new_tokens,
            stop_sequences,
            parse_tools,
            eff_repeat_penalty,
        ) = validated

        job.request_payload = updated_payload
        engine.job_manager.resume_from_tool(job)
        job._task = asyncio.create_task(
            _run_chat_job(
                job,
                cont_req,
                target_model=target_model,
                raw_messages=raw_messages,
                raw_images=raw_images,
                max_new_tokens=max_new_tokens,
                stop_sequences=stop_sequences,
                parse_tools=parse_tools,
                eff_repeat_penalty=eff_repeat_penalty,
            ),
            name=f"rkllm-{job.job_id}-cont",
        )
        await asyncio.sleep(0)
        return JSONResponse(
            status_code=202,
            content=_job_public_payload(job),
            headers={"Location": f"/v1/chat/jobs/{job.job_id}"},
        )

    @app.post("/v1/chat/completions", dependencies=[Depends(verify_auth)])
    async def chat_completions(req: ChatCompletionRequest, request: Request):
        if req.background:
            return await _submit_chat_job(req)

        validated = _validate_chat_request(req)
        if isinstance(validated, JSONResponse):
            return validated
        (
            target_model,
            raw_messages,
            raw_images,
            max_new_tokens,
            stop_sequences,
            parse_tools,
            eff_repeat_penalty,
        ) = validated

        completion_id = f"chatcmpl-{uuid.uuid4().hex[:24]}"
        created = int(time.time())
        model_id = target_model
        include_usage = bool(req.stream_options and req.stream_options.include_usage)
        req_log = _RequestLogContext(
            request_id=completion_id,
            endpoint="/v1/chat/completions",
            model=model_id,
            stream=req.stream,
            messages_count=len(raw_messages),
            tool_names=_extract_tool_names(req.tools),
            image_count=len(raw_images),
            client_overrides=_client_sampling_overrides(req),
            trace_file=engine.config.trace_file,
        )

        if req.stream:
            stack = AsyncExitStack()
            future: asyncio.Future[GenerationStats] | None = None
            cleaned = False

            async def _cleanup_stream() -> None:
                nonlocal cleaned
                if cleaned:
                    return
                cleaned = True
                was_aborted = False
                if future is not None and not future.done():
                    was_aborted = True
                    engine.abort_current()
                final_stats = GenerationStats(aborted=was_aborted)
                if future is not None:
                    try:
                        final_stats = await asyncio.shield(future)
                    except BaseException:
                        pass
                if not req_log._finished:
                    req_log.on_finish(final_stats, aborted=True)
                await stack.aclose()

            try:
                try:
                    await stack.enter_async_context(
                        engine.acquire_slot(
                            kind="chat",
                            model=target_model,
                            request=request,
                        )
                    )
                except _ClientDisconnectedWhileQueued:
                    await _cleanup_stream()
                    return JSONResponse(status_code=499, content={})
                try:
                    await engine._ensure_active_model_locked(target_model)
                except Exception as exc:
                    logger.exception("Failed to switch to model '%s'", target_model)
                    req_log.on_finish(
                        GenerationStats(error=str(exc)),
                        error_code=500,
                        error_message=f"Failed to load model '{target_model}': {exc}",
                    )
                    await _cleanup_stream()
                    return _openai_error(
                        500, f"Failed to load model '{target_model}': {exc}"
                    )
                enable_thinking = _resolve_enable_thinking(
                    req, engine.config.enable_thinking
                )
                prepared = prepare_chat_prompt(
                    raw_messages,
                    template=engine.chat_template,
                    model_name=engine._model_hint,
                    enable_thinking=enable_thinking,
                    tools=req.tools,
                    tool_choice=req.tool_choice,
                    response_format=req.response_format,
                    hf_tokenizer=engine.hf_tokenizer,
                )
                if prepared.images and not isinstance(prepared.prompt_or_tokens, str):
                    await _cleanup_stream()
                    return _openai_error(
                        400,
                        "Multimodal image input requires a string chat template (chatml, gemma4, or runtime).",
                    )
                sampling_params = _build_sampling_params(
                    engine.config,
                    enable_thinking=enable_thinking,
                    temperature=req.temperature,
                    top_p=req.top_p,
                    top_k=req.top_k,
                    repeat_penalty=eff_repeat_penalty,
                    frequency_penalty=req.frequency_penalty,
                    presence_penalty=req.presence_penalty,
                )
                parser = OutputStreamParser(
                    prefilled_thinking=prepared.prefilled_thinking,
                    parse_tools=parse_tools,
                    stop_sequences=stop_sequences,
                    tool_schemas=req.tools,
                    stream_xml_tool_calls=True,
                )
                req_log.on_start(
                    prompt_or_tokens=prepared.prompt_or_tokens,
                    chat_template=engine.chat_template,
                    enable_thinking=enable_thinking,
                    checkpoint_on=(
                        bool(engine._checkpoint_params()) and not bool(raw_images)
                    ),
                    sampling_params=sampling_params,
                    max_new_tokens=max_new_tokens,
                )
                queue, future = engine._start_generation(
                    prompt_or_tokens=prepared.prompt_or_tokens,
                    role=prepared.role,
                    enable_thinking=enable_thinking,
                    max_new_tokens=max_new_tokens,
                    sampling_params=sampling_params,
                    system_prompt=prepared.system_prompt,
                    runtime_tools_json=prepared.runtime_tools_json,
                    raw_images=raw_images or None,
                    prompt_cache_key=req.prompt_cache_key,
                )

                # Wait briefly for the first worker event before committing HTTP 200 SSE
                # headers so immediate prefill/context-overflow errors return HTTP 400/500 JSON,
                # while long prefills commit SSE headers and emit keepalives before proxy/client
                # header timeouts fire.
                first_event: tuple[str, Any] | None = None
                prefill_deadline = time.monotonic() + max(
                    0.0, SSE_PREFILL_HEADER_WAIT_SECONDS
                )
                while True:
                    remaining = prefill_deadline - time.monotonic()
                    if remaining <= 0.0:
                        break
                    try:
                        first_event = await asyncio.wait_for(
                            queue.get(), timeout=min(0.5, remaining)
                        )
                        break
                    except TimeoutError:
                        if await request.is_disconnected():
                            await _cleanup_stream()
                            return JSONResponse(status_code=499, content={})
                        continue

                if first_event is not None and first_event[0] == "error":
                    err_text = str(first_event[1])
                    final_stats = GenerationStats(error=err_text)
                    try:
                        final_stats = await asyncio.shield(future)
                    except BaseException:
                        pass
                    if not final_stats.error:
                        final_stats.error = err_text
                    err_status, err_msg, err_type, err_code = (
                        _classify_generation_error(
                            final_stats,
                            prepared.prompt_or_tokens,
                            engine.config.max_context_len,
                        )
                    )
                    req_log.on_finish(
                        final_stats,
                        parser=parser,
                        error_code=err_code,
                        error_message=err_msg,
                    )
                    await _cleanup_stream()
                    return _openai_error(
                        err_status, err_msg, error_type=err_type, code=err_code
                    )

                if first_event is not None and first_event[0] == "done":
                    done_stats: GenerationStats = first_event[1]
                    if done_stats.error:
                        err_status, err_msg, err_type, err_code = (
                            _classify_generation_error(
                                done_stats,
                                prepared.prompt_or_tokens,
                                engine.config.max_context_len,
                            )
                        )
                        req_log.on_finish(
                            done_stats,
                            parser=parser,
                            error_code=err_code,
                            error_message=err_msg,
                        )
                        await _cleanup_stream()
                        return _openai_error(
                            err_status, err_msg, error_type=err_type, code=err_code
                        )
                    empty_reason = _finish_reason(
                        done_stats, max_new_tokens, has_tool_calls=False
                    )
                    req_log.on_finish(
                        done_stats, finish_reason=empty_reason, parser=parser
                    )
                    await _cleanup_stream()

                    async def empty_stream() -> AsyncIterator[str]:
                        yield _sse_line(
                            {
                                "id": completion_id,
                                "object": "chat.completion.chunk",
                                "created": created,
                                "model": model_id,
                                "choices": [
                                    {
                                        "index": 0,
                                        "delta": {"role": "assistant", "content": ""},
                                        "logprobs": None,
                                        "finish_reason": None,
                                    }
                                ],
                            }
                        )
                        yield _sse_line(
                            {
                                "id": completion_id,
                                "object": "chat.completion.chunk",
                                "created": created,
                                "model": model_id,
                                "choices": [
                                    {
                                        "index": 0,
                                        "delta": {},
                                        "logprobs": None,
                                        "finish_reason": empty_reason,
                                    }
                                ],
                            }
                        )
                        if include_usage:
                            yield _sse_line(
                                {
                                    "id": completion_id,
                                    "object": "chat.completion.chunk",
                                    "created": created,
                                    "model": model_id,
                                    "choices": [],
                                    "usage": _usage_payload(done_stats),
                                }
                            )
                        yield "data: [DONE]\n\n"

                    return StreamingResponse(
                        empty_stream(),
                        media_type="text/event-stream",
                        headers={
                            "Cache-Control": "no-cache",
                            "Connection": "keep-alive",
                            "X-Accel-Buffering": "no",
                        },
                    )
            except BaseException:
                await _cleanup_stream()
                raise

            async def event_stream() -> AsyncIterator[str]:
                emitted_tool_indices: set[int] = set()
                stats = GenerationStats()
                pending_event: tuple[str, Any] | None = first_event
                disconnected = False
                role_sent = False
                last_write_at = time.monotonic()

                def make_chunk(
                    delta_obj: dict[str, Any],
                    finish_reason: str | None = None,
                ) -> str:
                    return _sse_line(
                        {
                            "id": completion_id,
                            "object": "chat.completion.chunk",
                            "created": created,
                            "model": model_id,
                            "choices": [
                                {
                                    "index": 0,
                                    "delta": delta_obj,
                                    "logprobs": None,
                                    "finish_reason": finish_reason,
                                }
                            ],
                        }
                    )

                try:
                    if pending_event is not None:
                        yield make_chunk({"role": "assistant", "content": ""})
                        role_sent = True
                        last_write_at = time.monotonic()
                    else:
                        # Prefill is still running past the header grace window;
                        # emit an SSE keepalive comment to flush response headers.
                        yield ": keepalive\n\n"
                        last_write_at = time.monotonic()

                    while True:
                        if pending_event is not None:
                            kind, payload = pending_event
                            pending_event = None
                        else:
                            try:
                                kind, payload = await asyncio.wait_for(
                                    queue.get(), timeout=0.5
                                )
                            except TimeoutError:
                                if await request.is_disconnected():
                                    disconnected = True
                                    engine.abort_current()
                                    break
                                if (
                                    SSE_KEEPALIVE_INTERVAL_SECONDS > 0
                                    and (time.monotonic() - last_write_at)
                                    >= SSE_KEEPALIVE_INTERVAL_SECONDS
                                ):
                                    yield ": keepalive\n\n"
                                    last_write_at = time.monotonic()
                                continue

                        if kind == "text":
                            req_log.on_raw_chunk(payload)
                            delta = parser.feed(payload)
                            wrote_chunk = False
                            if delta.reasoning_content:
                                if not role_sent:
                                    yield make_chunk(
                                        {"role": "assistant", "content": ""}
                                    )
                                    role_sent = True
                                yield make_chunk(
                                    {"reasoning_content": delta.reasoning_content}
                                )
                                wrote_chunk = True
                            if delta.content:
                                if not role_sent:
                                    yield make_chunk(
                                        {"role": "assistant", "content": ""}
                                    )
                                    role_sent = True
                                yield make_chunk({"content": delta.content})
                                wrote_chunk = True
                            for tc_delta in delta.tool_call_deltas:
                                if not req.parallel_tool_calls and tc_delta.index >= 1:
                                    continue
                                if not role_sent:
                                    yield make_chunk(
                                        {"role": "assistant", "content": ""}
                                    )
                                    role_sent = True
                                emitted_tool_indices.add(tc_delta.index)
                                yield make_chunk(
                                    {"tool_calls": [tc_delta.to_openai_dict()]}
                                )
                                wrote_chunk = True
                            if wrote_chunk:
                                last_write_at = time.monotonic()
                            elif (
                                SSE_KEEPALIVE_INTERVAL_SECONDS > 0
                                and (time.monotonic() - last_write_at)
                                >= SSE_KEEPALIVE_INTERVAL_SECONDS
                            ):
                                yield ": keepalive\n\n"
                                last_write_at = time.monotonic()
                            if delta.stopped:
                                stats.stopped_by_seq = True
                                engine.abort_current(stopped_by_seq=True)
                        elif kind == "error":
                            stats.error = str(payload)
                        elif kind == "done":
                            stopped_flag = stats.stopped_by_seq
                            prev_err = stats.error
                            stats = payload
                            stats.stopped_by_seq = stopped_flag
                            if prev_err and not stats.error:
                                stats.error = prev_err
                            break

                    if stats.error and not stats.stopped_by_seq:
                        _err_status, err_msg, err_type, err_code = (
                            _classify_generation_error(
                                stats,
                                prepared.prompt_or_tokens,
                                engine.config.max_context_len,
                            )
                        )
                        req_log.on_finish(
                            stats,
                            parser=parser,
                            error_code=err_code,
                            error_message=err_msg,
                        )
                        yield _sse_line(
                            {
                                "error": {
                                    "message": err_msg,
                                    "type": err_type,
                                    "code": err_code,
                                }
                            }
                        )
                        return

                    tail = parser.finish()
                    if not role_sent:
                        yield make_chunk({"role": "assistant", "content": ""})
                        role_sent = True
                    if tail.reasoning_content:
                        yield make_chunk({"reasoning_content": tail.reasoning_content})
                    if tail.content:
                        yield make_chunk({"content": tail.content})
                    for tc_delta in tail.tool_call_deltas:
                        if not req.parallel_tool_calls and tc_delta.index >= 1:
                            continue
                        emitted_tool_indices.add(tc_delta.index)
                        yield make_chunk({"tool_calls": [tc_delta.to_openai_dict()]})
                    if tail.stopped:
                        stats.stopped_by_seq = True

                    reason = _finish_reason(
                        stats,
                        max_new_tokens,
                        has_tool_calls=bool(emitted_tool_indices),
                    )
                    req_log.on_finish(
                        stats,
                        finish_reason=reason,
                        parser=parser,
                        aborted=disconnected,
                    )
                    yield make_chunk({}, finish_reason=reason)
                    if include_usage:
                        yield _sse_line(
                            {
                                "id": completion_id,
                                "object": "chat.completion.chunk",
                                "created": created,
                                "model": model_id,
                                "choices": [],
                                "usage": _usage_payload(stats),
                            }
                        )
                    yield "data: [DONE]\n\n"
                except BaseException:
                    engine.abort_current()
                    raise
                finally:
                    # Always wait for the NPU worker thread to finish
                    # before releasing the NPU lock.
                    await _cleanup_stream()

            return _ManagedStreamingResponse(
                event_stream(),
                _cleanup_stream,
                media_type="text/event-stream",
                headers={
                    "Cache-Control": "no-cache",
                    "Connection": "keep-alive",
                    "X-Accel-Buffering": "no",
                },
            )

        # Non-streaming chat completion
        try:
            async with engine.acquire_slot(
                kind="chat",
                model=target_model,
                request=request,
            ):
                try:
                    await engine._ensure_active_model_locked(target_model)
                except Exception as exc:
                    logger.exception("Failed to switch to model '%s'", target_model)
                    req_log.on_finish(
                        GenerationStats(error=str(exc)),
                        error_code=500,
                        error_message=f"Failed to load model '{target_model}': {exc}",
                    )
                    return _openai_error(
                        500, f"Failed to load model '{target_model}': {exc}"
                    )
                enable_thinking = _resolve_enable_thinking(
                    req, engine.config.enable_thinking
                )
                prepared = prepare_chat_prompt(
                    raw_messages,
                    template=engine.chat_template,
                    model_name=engine._model_hint,
                    enable_thinking=enable_thinking,
                    tools=req.tools,
                    tool_choice=req.tool_choice,
                    response_format=req.response_format,
                    hf_tokenizer=engine.hf_tokenizer,
                )
                if prepared.images and not isinstance(prepared.prompt_or_tokens, str):
                    return _openai_error(
                        400,
                        "Multimodal image input requires a string chat template (chatml, gemma4, or runtime).",
                    )
                sampling_params = _build_sampling_params(
                    engine.config,
                    enable_thinking=enable_thinking,
                    temperature=req.temperature,
                    top_p=req.top_p,
                    top_k=req.top_k,
                    repeat_penalty=eff_repeat_penalty,
                    frequency_penalty=req.frequency_penalty,
                    presence_penalty=req.presence_penalty,
                )
                parser = OutputStreamParser(
                    prefilled_thinking=prepared.prefilled_thinking,
                    parse_tools=parse_tools,
                    stop_sequences=stop_sequences,
                )
                req_log.on_start(
                    prompt_or_tokens=prepared.prompt_or_tokens,
                    chat_template=engine.chat_template,
                    enable_thinking=enable_thinking,
                    checkpoint_on=(
                        bool(engine._checkpoint_params()) and not bool(raw_images)
                    ),
                    sampling_params=sampling_params,
                    max_new_tokens=max_new_tokens,
                )
                queue, future = engine._start_generation(
                    prompt_or_tokens=prepared.prompt_or_tokens,
                    role=prepared.role,
                    enable_thinking=enable_thinking,
                    max_new_tokens=max_new_tokens,
                    sampling_params=sampling_params,
                    system_prompt=prepared.system_prompt,
                    runtime_tools_json=prepared.runtime_tools_json,
                    raw_images=raw_images or None,
                    prompt_cache_key=req.prompt_cache_key,
                )
                stats = GenerationStats()
                disconnected = False
                try:
                    while True:
                        try:
                            kind, payload = await asyncio.wait_for(
                                queue.get(), timeout=0.5
                            )
                        except TimeoutError:
                            if await request.is_disconnected():
                                disconnected = True
                                engine.abort_current()
                                break
                            continue
                        if kind == "text":
                            req_log.on_raw_chunk(payload)
                            delta = parser.feed(payload)
                            if delta.stopped:
                                stats.stopped_by_seq = True
                                engine.abort_current(stopped_by_seq=True)
                        elif kind == "error":
                            stats.error = str(payload)
                        elif kind == "done":
                            stopped_flag = stats.stopped_by_seq
                            prev_err = stats.error
                            stats = payload
                            stats.stopped_by_seq = stopped_flag
                            if prev_err and not stats.error:
                                stats.error = prev_err
                            break
                finally:
                    try:
                        await asyncio.shield(future)
                    except BaseException:
                        pass

                if stats.error and not stats.stopped_by_seq:
                    err_status, err_msg, err_type, err_code = (
                        _classify_generation_error(
                            stats,
                            prepared.prompt_or_tokens,
                            engine.config.max_context_len,
                        )
                    )
                    req_log.on_finish(
                        stats,
                        parser=parser,
                        error_code=err_code,
                        error_message=err_msg,
                    )
                    return _openai_error(
                        err_status, err_msg, error_type=err_type, code=err_code
                    )

                tail = parser.finish()
                if tail.stopped:
                    stats.stopped_by_seq = True

                tool_calls = parser.tool_calls
                if not req.parallel_tool_calls and len(tool_calls) > 1:
                    tool_calls = tool_calls[:1]

                content_text = parser.content_text
                reasoning_text = parser.reasoning_text
                message: dict[str, Any] = {
                    "role": "assistant",
                    "content": (
                        None if (tool_calls and not content_text) else content_text
                    ),
                }
                if reasoning_text:
                    message["reasoning_content"] = reasoning_text
                if tool_calls:
                    message["tool_calls"] = [tc.to_openai_dict() for tc in tool_calls]

                reason = _finish_reason(
                    stats, max_new_tokens, has_tool_calls=bool(tool_calls)
                )
                req_log.on_finish(
                    stats,
                    finish_reason=reason,
                    parser=parser,
                    aborted=disconnected,
                )
                return {
                    "id": completion_id,
                    "object": "chat.completion",
                    "created": created,
                    "model": model_id,
                    "choices": [
                        {
                            "index": 0,
                            "message": message,
                            "logprobs": None,
                            "finish_reason": reason,
                        }
                    ],
                    "usage": _usage_payload(stats),
                }
        except _ClientDisconnectedWhileQueued:
            return JSONResponse(status_code=499, content={})

    @app.post("/v1/completions", dependencies=[Depends(verify_auth)])
    async def text_completions(req: CompletionRequest, request: Request):
        try:
            target_model = engine.resolve_requested_model(req.model)
        except KeyError as exc:
            return _openai_error(404, str(exc.args[0]))

        prompt_text = (
            req.prompt if isinstance(req.prompt, str) else "\n".join(req.prompt)
        )
        max_new_tokens = req.max_tokens if req.max_tokens is not None else 0
        stop_sequences = _normalize_stop(req.stop)
        completion_id = f"cmpl-{uuid.uuid4().hex[:24]}"
        created = int(time.time())
        model_id = target_model
        include_usage = bool(req.stream_options and req.stream_options.include_usage)

        eff_repeat_penalty = (
            req.repeat_penalty
            if req.repeat_penalty is not None
            else req.repetition_penalty
        )
        req_log = _RequestLogContext(
            request_id=completion_id,
            endpoint="/v1/completions",
            model=model_id,
            stream=req.stream,
            messages_count=1,
            tool_names=[],
            image_count=0,
            client_overrides=_client_sampling_overrides(req),
            trace_file=engine.config.trace_file,
        )

        if req.stream:
            stack = AsyncExitStack()
            future: asyncio.Future[GenerationStats] | None = None
            cleaned = False

            async def _cleanup_cmpl_stream() -> None:
                nonlocal cleaned
                if cleaned:
                    return
                cleaned = True
                was_aborted = False
                if future is not None and not future.done():
                    was_aborted = True
                    engine.abort_current()
                final_stats = GenerationStats(aborted=was_aborted)
                if future is not None:
                    try:
                        final_stats = await asyncio.shield(future)
                    except BaseException:
                        pass
                if not req_log._finished:
                    req_log.on_finish(final_stats, aborted=True)
                await stack.aclose()

            try:
                try:
                    await stack.enter_async_context(
                        engine.acquire_slot(
                            kind="completion",
                            model=target_model,
                            request=request,
                        )
                    )
                except _ClientDisconnectedWhileQueued:
                    await _cleanup_cmpl_stream()
                    return JSONResponse(status_code=499, content={})
                try:
                    await engine._ensure_active_model_locked(target_model)
                except Exception as exc:
                    logger.exception("Failed to switch to model '%s'", target_model)
                    req_log.on_finish(
                        GenerationStats(error=str(exc)),
                        error_code=500,
                        error_message=f"Failed to load model '{target_model}': {exc}",
                    )
                    await _cleanup_cmpl_stream()
                    return _openai_error(
                        500, f"Failed to load model '{target_model}': {exc}"
                    )
                sampling_params = _build_sampling_params(
                    engine.config,
                    enable_thinking=False,
                    temperature=req.temperature,
                    top_p=req.top_p,
                    top_k=req.top_k,
                    repeat_penalty=eff_repeat_penalty,
                    frequency_penalty=req.frequency_penalty,
                    presence_penalty=req.presence_penalty,
                )
                parser = OutputStreamParser(
                    prefilled_thinking=False,
                    parse_tools=False,
                    stop_sequences=stop_sequences,
                )
                req_log.on_start(
                    prompt_or_tokens=prompt_text,
                    chat_template="raw",
                    enable_thinking=False,
                    checkpoint_on=bool(engine._checkpoint_params()),
                    sampling_params=sampling_params,
                    max_new_tokens=max_new_tokens,
                )
                queue, future = engine._start_generation(
                    prompt_or_tokens=prompt_text,
                    role="user",
                    enable_thinking=False,
                    max_new_tokens=max_new_tokens,
                    sampling_params=sampling_params,
                    prompt_cache_key=req.prompt_cache_key,
                )

                first_event: tuple[str, Any] | None = None
                prefill_deadline = time.monotonic() + max(
                    0.0, SSE_PREFILL_HEADER_WAIT_SECONDS
                )
                while True:
                    remaining = prefill_deadline - time.monotonic()
                    if remaining <= 0.0:
                        break
                    try:
                        first_event = await asyncio.wait_for(
                            queue.get(), timeout=min(0.5, remaining)
                        )
                        break
                    except TimeoutError:
                        if await request.is_disconnected():
                            await _cleanup_cmpl_stream()
                            return JSONResponse(status_code=499, content={})
                        continue

                if first_event is not None and first_event[0] == "error":
                    err_text = str(first_event[1])
                    final_stats = GenerationStats(error=err_text)
                    try:
                        final_stats = await asyncio.shield(future)
                    except BaseException:
                        pass
                    if not final_stats.error:
                        final_stats.error = err_text
                    err_status, err_msg, err_type, err_code = (
                        _classify_generation_error(
                            final_stats,
                            prompt_text,
                            engine.config.max_context_len,
                        )
                    )
                    req_log.on_finish(
                        final_stats,
                        parser=parser,
                        error_code=err_code,
                        error_message=err_msg,
                    )
                    await _cleanup_cmpl_stream()
                    return _openai_error(
                        err_status, err_msg, error_type=err_type, code=err_code
                    )

                if first_event is not None and first_event[0] == "done":
                    done_stats: GenerationStats = first_event[1]
                    if done_stats.error:
                        err_status, err_msg, err_type, err_code = (
                            _classify_generation_error(
                                done_stats,
                                prompt_text,
                                engine.config.max_context_len,
                            )
                        )
                        req_log.on_finish(
                            done_stats,
                            parser=parser,
                            error_code=err_code,
                            error_message=err_msg,
                        )
                        await _cleanup_cmpl_stream()
                        return _openai_error(
                            err_status, err_msg, error_type=err_type, code=err_code
                        )
                    empty_reason = _finish_reason(
                        done_stats, max_new_tokens, has_tool_calls=False
                    )
                    req_log.on_finish(
                        done_stats, finish_reason=empty_reason, parser=parser
                    )
                    await _cleanup_cmpl_stream()

                    async def empty_cmpl_stream() -> AsyncIterator[str]:
                        yield _sse_line(
                            {
                                "id": completion_id,
                                "object": "text_completion",
                                "created": created,
                                "model": model_id,
                                "choices": [
                                    {
                                        "index": 0,
                                        "text": "",
                                        "logprobs": None,
                                        "finish_reason": empty_reason,
                                    }
                                ],
                            }
                        )
                        if include_usage:
                            yield _sse_line(
                                {
                                    "id": completion_id,
                                    "object": "text_completion",
                                    "created": created,
                                    "model": model_id,
                                    "choices": [],
                                    "usage": _usage_payload(done_stats),
                                }
                            )
                        yield "data: [DONE]\n\n"

                    return StreamingResponse(
                        empty_cmpl_stream(),
                        media_type="text/event-stream",
                        headers={
                            "Cache-Control": "no-cache",
                            "Connection": "keep-alive",
                            "X-Accel-Buffering": "no",
                        },
                    )
            except BaseException:
                await _cleanup_cmpl_stream()
                raise

            async def event_stream() -> AsyncIterator[str]:
                stats = GenerationStats()
                pending_event: tuple[str, Any] | None = first_event
                disconnected = False
                last_write_at = time.monotonic()
                try:
                    if pending_event is None:
                        yield ": keepalive\n\n"
                        last_write_at = time.monotonic()
                    while True:
                        if pending_event is not None:
                            kind, payload = pending_event
                            pending_event = None
                        else:
                            try:
                                kind, payload = await asyncio.wait_for(
                                    queue.get(), timeout=0.5
                                )
                            except TimeoutError:
                                if await request.is_disconnected():
                                    disconnected = True
                                    engine.abort_current()
                                    break
                                if (
                                    SSE_KEEPALIVE_INTERVAL_SECONDS > 0
                                    and (time.monotonic() - last_write_at)
                                    >= SSE_KEEPALIVE_INTERVAL_SECONDS
                                ):
                                    yield ": keepalive\n\n"
                                    last_write_at = time.monotonic()
                                continue
                        if kind == "text":
                            req_log.on_raw_chunk(payload)
                            delta = parser.feed(payload)
                            if delta.content:
                                yield _sse_line(
                                    {
                                        "id": completion_id,
                                        "object": "text_completion",
                                        "created": created,
                                        "model": model_id,
                                        "choices": [
                                            {
                                                "index": 0,
                                                "text": delta.content,
                                                "logprobs": None,
                                                "finish_reason": None,
                                            }
                                        ],
                                    }
                                )
                                last_write_at = time.monotonic()
                            elif (
                                SSE_KEEPALIVE_INTERVAL_SECONDS > 0
                                and (time.monotonic() - last_write_at)
                                >= SSE_KEEPALIVE_INTERVAL_SECONDS
                            ):
                                yield ": keepalive\n\n"
                                last_write_at = time.monotonic()
                            if delta.stopped:
                                stats.stopped_by_seq = True
                                engine.abort_current(stopped_by_seq=True)
                        elif kind == "error":
                            stats.error = str(payload)
                        elif kind == "done":
                            stopped_flag = stats.stopped_by_seq
                            prev_err = stats.error
                            stats = payload
                            stats.stopped_by_seq = stopped_flag
                            if prev_err and not stats.error:
                                stats.error = prev_err
                            break

                    if stats.error and not stats.stopped_by_seq:
                        _err_status, err_msg, err_type, err_code = (
                            _classify_generation_error(
                                stats,
                                prompt_text,
                                engine.config.max_context_len,
                            )
                        )
                        req_log.on_finish(
                            stats,
                            parser=parser,
                            error_code=err_code,
                            error_message=err_msg,
                        )
                        yield _sse_line(
                            {
                                "error": {
                                    "message": err_msg,
                                    "type": err_type,
                                    "code": err_code,
                                }
                            }
                        )
                        return

                    tail = parser.finish()
                    if tail.content:
                        yield _sse_line(
                            {
                                "id": completion_id,
                                "object": "text_completion",
                                "created": created,
                                "model": model_id,
                                "choices": [
                                    {
                                        "index": 0,
                                        "text": tail.content,
                                        "logprobs": None,
                                        "finish_reason": None,
                                    }
                                ],
                            }
                        )
                    if tail.stopped:
                        stats.stopped_by_seq = True
                    reason = _finish_reason(stats, max_new_tokens, has_tool_calls=False)
                    req_log.on_finish(
                        stats,
                        finish_reason=reason,
                        parser=parser,
                        aborted=disconnected,
                    )
                    yield _sse_line(
                        {
                            "id": completion_id,
                            "object": "text_completion",
                            "created": created,
                            "model": model_id,
                            "choices": [
                                {
                                    "index": 0,
                                    "text": "",
                                    "logprobs": None,
                                    "finish_reason": reason,
                                }
                            ],
                        }
                    )
                    if include_usage:
                        yield _sse_line(
                            {
                                "id": completion_id,
                                "object": "text_completion",
                                "created": created,
                                "model": model_id,
                                "choices": [],
                                "usage": _usage_payload(stats),
                            }
                        )
                    yield "data: [DONE]\n\n"
                except BaseException:
                    engine.abort_current()
                    raise
                finally:
                    await _cleanup_cmpl_stream()

            return _ManagedStreamingResponse(
                event_stream(),
                _cleanup_cmpl_stream,
                media_type="text/event-stream",
                headers={
                    "Cache-Control": "no-cache",
                    "Connection": "keep-alive",
                    "X-Accel-Buffering": "no",
                },
            )

        try:
            async with engine.acquire_slot(
                kind="completion",
                model=target_model,
                request=request,
            ):
                try:
                    await engine._ensure_active_model_locked(target_model)
                except Exception as exc:
                    logger.exception("Failed to switch to model '%s'", target_model)
                    req_log.on_finish(
                        GenerationStats(error=str(exc)),
                        error_code=500,
                        error_message=f"Failed to load model '{target_model}': {exc}",
                    )
                    return _openai_error(
                        500, f"Failed to load model '{target_model}': {exc}"
                    )
                sampling_params = _build_sampling_params(
                    engine.config,
                    enable_thinking=False,
                    temperature=req.temperature,
                    top_p=req.top_p,
                    top_k=req.top_k,
                    repeat_penalty=eff_repeat_penalty,
                    frequency_penalty=req.frequency_penalty,
                    presence_penalty=req.presence_penalty,
                )
                parser = OutputStreamParser(
                    prefilled_thinking=False,
                    parse_tools=False,
                    stop_sequences=stop_sequences,
                )
                req_log.on_start(
                    prompt_or_tokens=prompt_text,
                    chat_template="raw",
                    enable_thinking=False,
                    checkpoint_on=bool(engine._checkpoint_params()),
                    sampling_params=sampling_params,
                    max_new_tokens=max_new_tokens,
                )
                queue, future = engine._start_generation(
                    prompt_or_tokens=prompt_text,
                    role="user",
                    enable_thinking=False,
                    max_new_tokens=max_new_tokens,
                    sampling_params=sampling_params,
                    prompt_cache_key=req.prompt_cache_key,
                )
                stats = GenerationStats()
                disconnected = False
                try:
                    while True:
                        try:
                            kind, payload = await asyncio.wait_for(
                                queue.get(), timeout=0.5
                            )
                        except TimeoutError:
                            if await request.is_disconnected():
                                disconnected = True
                                engine.abort_current()
                                break
                            continue
                        if kind == "text":
                            req_log.on_raw_chunk(payload)
                            delta = parser.feed(payload)
                            if delta.stopped:
                                stats.stopped_by_seq = True
                                engine.abort_current(stopped_by_seq=True)
                        elif kind == "error":
                            stats.error = str(payload)
                        elif kind == "done":
                            stopped_flag = stats.stopped_by_seq
                            prev_err = stats.error
                            stats = payload
                            stats.stopped_by_seq = stopped_flag
                            if prev_err and not stats.error:
                                stats.error = prev_err
                            break
                finally:
                    try:
                        await asyncio.shield(future)
                    except BaseException:
                        pass

                if stats.error and not stats.stopped_by_seq:
                    err_status, err_msg, err_type, err_code = (
                        _classify_generation_error(
                            stats,
                            prompt_text,
                            engine.config.max_context_len,
                        )
                    )
                    req_log.on_finish(
                        stats,
                        parser=parser,
                        error_code=err_code,
                        error_message=err_msg,
                    )
                    return _openai_error(
                        err_status, err_msg, error_type=err_type, code=err_code
                    )

                tail = parser.finish()
                if tail.stopped:
                    stats.stopped_by_seq = True
                reason = _finish_reason(stats, max_new_tokens, has_tool_calls=False)
                req_log.on_finish(
                    stats,
                    finish_reason=reason,
                    parser=parser,
                    aborted=disconnected,
                )
                return {
                    "id": completion_id,
                    "object": "text_completion",
                    "created": created,
                    "model": model_id,
                    "choices": [
                        {
                            "index": 0,
                            "text": parser.content_text,
                            "logprobs": None,
                            "finish_reason": reason,
                        }
                    ],
                    "usage": _usage_payload(stats),
                }
        except _ClientDisconnectedWhileQueued:
            return JSONResponse(status_code=499, content={})

    if webui_root is not None:
        _index_csp = (
            "default-src 'self'; "
            "script-src 'self' 'unsafe-inline'; "
            "style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; "
            "connect-src 'self'; "
            "frame-src 'self'; "
            "object-src 'none'; "
            "base-uri 'self'; "
            "frame-ancestors 'self';"
        )
        _sandbox_csp = (
            "default-src 'none'; "
            "script-src 'unsafe-inline' 'wasm-unsafe-eval' blob:; "
            "worker-src blob:; "
            "connect-src 'none'; "
            "frame-ancestors 'self';"
        )
        _static_assets: dict[str, tuple[str, dict[str, str]]] = {
            "index.html": (
                "text/html; charset=utf-8",
                {
                    "Cache-Control": "no-cache",
                    "Content-Security-Policy": _index_csp,
                },
            ),
            "sandbox.html": (
                "text/html; charset=utf-8",
                {
                    "Cache-Control": "no-cache",
                    "Content-Security-Policy": _sandbox_csp,
                },
            ),
            "elm.js": (
                "application/javascript; charset=utf-8",
                {"Cache-Control": "no-cache"},
            ),
            "manifest.webmanifest": (
                "application/manifest+json; charset=utf-8",
                {"Cache-Control": "no-cache"},
            ),
            "sw.js": (
                "application/javascript; charset=utf-8",
                {"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"},
            ),
            "icon.svg": (
                "image/svg+xml",
                {"Cache-Control": "public, max-age=86400"},
            ),
            "icon-maskable.svg": (
                "image/svg+xml",
                {"Cache-Control": "public, max-age=86400"},
            ),
            "favicon.ico": (
                "image/x-icon",
                {"Cache-Control": "public, max-age=86400"},
            ),
            "apple-touch-icon.png": (
                "image/png",
                {"Cache-Control": "public, max-age=86400"},
            ),
            "icon-192.png": (
                "image/png",
                {"Cache-Control": "public, max-age=86400"},
            ),
            "icon-512.png": (
                "image/png",
                {"Cache-Control": "public, max-age=86400"},
            ),
            "icon-maskable-512.png": (
                "image/png",
                {"Cache-Control": "public, max-age=86400"},
            ),
        }
        _quickjs_assets: dict[str, str] = {
            "quickjs.js": "application/javascript; charset=utf-8",
            "emscripten-module.wasm": "application/wasm",
        }
        _docs_assets: dict[str, str] = {
            "docs-parser.js": "application/javascript; charset=utf-8",
        }

        def _serve_asset(filename: str) -> FileResponse:
            media_type, headers = _static_assets[filename]
            asset_path = webui_root / filename
            if not asset_path.is_file():
                raise HTTPException(
                    status_code=404, detail=f"WebUI asset '{filename}' not found"
                )
            return FileResponse(asset_path, media_type=media_type, headers=headers)

        def _serve_index_html() -> HTMLResponse:
            asset_path = webui_root / "index.html"
            if not asset_path.is_file():
                raise HTTPException(
                    status_code=404, detail="WebUI asset 'index.html' not found"
                )
            raw_html = asset_path.read_text(encoding="utf-8")
            injected = _inject_harness_token(raw_html, harness_token)
            injected = _inject_webui_title(injected, engine.config.webui_title)
            return HTMLResponse(
                content=injected,
                headers={
                    "Cache-Control": "no-store",
                    "Content-Security-Policy": _index_csp,
                },
            )

        @app.get("/", include_in_schema=False)
        async def webui_index():
            return _serve_index_html()

        @app.get("/index.html", include_in_schema=False)
        async def webui_index_html():
            return _serve_index_html()

        @app.get("/sandbox.html", include_in_schema=False)
        async def webui_sandbox_html():
            return _serve_asset("sandbox.html")

        @app.get("/elm.js", include_in_schema=False)
        async def webui_elm_js():
            return _serve_asset("elm.js")

        @app.get("/manifest.webmanifest", include_in_schema=False)
        async def webui_manifest():
            custom_title = (engine.config.webui_title or "").strip()
            if not custom_title:
                return _serve_asset("manifest.webmanifest")
            asset_path = webui_root / "manifest.webmanifest"
            if not asset_path.is_file():
                raise HTTPException(
                    status_code=404,
                    detail="WebUI asset 'manifest.webmanifest' not found",
                )
            try:
                manifest_data = json.loads(asset_path.read_text(encoding="utf-8"))
            except Exception:
                manifest_data = {}
            if not isinstance(manifest_data, dict):
                manifest_data = {}
            manifest_data["name"] = custom_title
            manifest_data["short_name"] = custom_title
            return JSONResponse(
                content=manifest_data,
                media_type="application/manifest+json; charset=utf-8",
                headers={"Cache-Control": "no-cache"},
            )

        @app.get("/sw.js", include_in_schema=False)
        async def webui_sw():
            return _serve_asset("sw.js")

        @app.get("/icon.svg", include_in_schema=False)
        async def webui_icon():
            return _serve_asset("icon.svg")

        @app.get("/icon-maskable.svg", include_in_schema=False)
        async def webui_icon_maskable():
            return _serve_asset("icon-maskable.svg")

        @app.get("/favicon.ico", include_in_schema=False)
        async def webui_favicon():
            return _serve_asset("favicon.ico")

        @app.get("/apple-touch-icon.png", include_in_schema=False)
        async def webui_apple_touch_icon():
            return _serve_asset("apple-touch-icon.png")

        @app.get("/icon-192.png", include_in_schema=False)
        async def webui_icon_192():
            return _serve_asset("icon-192.png")

        @app.get("/icon-512.png", include_in_schema=False)
        async def webui_icon_512():
            return _serve_asset("icon-512.png")

        @app.get("/icon-maskable-512.png", include_in_schema=False)
        async def webui_icon_maskable_512():
            return _serve_asset("icon-maskable-512.png")

        @app.get("/vendor/quickjs/{filename}", include_in_schema=False)
        async def vendor_quickjs_asset(filename: str):
            media_type = _quickjs_assets.get(filename)
            if media_type is None:
                raise HTTPException(
                    status_code=404, detail=f"QuickJS asset '{filename}' not found"
                )
            asset_path = webui_root / "vendor" / "quickjs" / filename
            if not asset_path.is_file():
                raise HTTPException(
                    status_code=404, detail=f"QuickJS asset '{filename}' not found"
                )
            return FileResponse(
                asset_path,
                media_type=media_type,
                headers={"Cache-Control": "no-cache"},
            )

        @app.get("/vendor/docs/{filename}", include_in_schema=False)
        async def vendor_docs_asset(filename: str):
            media_type = _docs_assets.get(filename)
            if media_type is None:
                raise HTTPException(
                    status_code=404, detail=f"Docs asset '{filename}' not found"
                )
            asset_path = webui_root / "vendor" / "docs" / filename
            if not asset_path.is_file():
                raise HTTPException(
                    status_code=404, detail=f"Docs asset '{filename}' not found"
                )
            return FileResponse(
                asset_path,
                media_type=media_type,
                headers={"Cache-Control": "no-cache"},
            )

    return app
