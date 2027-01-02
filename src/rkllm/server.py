from collections import deque
from collections import OrderedDict
from collections.abc import AsyncIterator
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from contextlib import AsyncExitStack
from dataclasses import dataclass
from dataclasses import field
from email.parser import BytesParser
from email.policy import default as email_default_policy
from fastapi import Depends
from fastapi import FastAPI
from fastapi import Header
from fastapi import HTTPException
from fastapi import Query
from fastapi import Request
from fastapi import WebSocket
from fastapi import WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.responses import HTMLResponse
from fastapi.responses import JSONResponse
from fastapi.responses import PlainTextResponse
from fastapi.responses import Response
from fastapi.responses import StreamingResponse
from pathlib import Path
from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field
from pydantic import field_validator
from rkllm.audio import AudioError
from rkllm.audio import chunk_pcm_audio
from rkllm.audio import decode_audio_to_pcm16k
from rkllm.audio import DEFAULT_ASR_MAX_CONCURRENT
from rkllm.audio import DEFAULT_ASR_MAX_DURATION_SECONDS
from rkllm.audio import DEFAULT_ASR_NUM_THREADS
from rkllm.audio import DEFAULT_ASR_SAMPLE_RATE
from rkllm.audio import DEFAULT_ASR_TIMEOUT_SECONDS
from rkllm.audio import default_audio_tags
from rkllm.audio import DEFAULT_PARAKEET_MODEL_ID
from rkllm.audio import ExternalCommandASRBackend
from rkllm.audio import MultimodalAudioPayload
from rkllm.audio import ParakeetASRBackend
from rkllm.audio import RKNNAudioEncoder
from rkllm.audio import TranscriptionResult
from rkllm.audio import TranscriptionSegment
from rkllm.batches import BatchError
from rkllm.batches import BatchQueueManager
from rkllm.batches import BatchWorkUnit
from rkllm.batches import chunk_text_for_summary
from rkllm.batches import DEFAULT_BATCHES_MAX_GB
from rkllm.batches import DEFAULT_BATCHES_TTL_HOURS
from rkllm.batches import DEFAULT_BATCHES_UPLOAD_TTL_HOURS
from rkllm.batches import extract_document_text_from_bytes
from rkllm.batches import parse_json_fields_lenient
from rkllm.bookmarks import BookmarkStore
from rkllm.chat import is_qwen3_5_model
from rkllm.chat import is_qwen3_asr_model
from rkllm.chat import OutputStreamParser
from rkllm.chat import prepare_chat_prompt
from rkllm.chat import prepare_prompt_prefix
from rkllm.chat import resolve_chat_template
from rkllm.chromium_sandbox import ChromiumSandboxError
from rkllm.chromium_sandbox import ChromiumSandboxManager
from rkllm.chromium_sandbox import DEFAULT_CHROMIUM_IDLE_TIMEOUT_S
from rkllm.chromium_sandbox import execute_read_document
from rkllm.chromium_sandbox import execute_search_document
from rkllm.chromium_sandbox import sanitize_sandbox_filename
from rkllm.config import enable_hf_offline_env
from rkllm.config import ModelProfile
from rkllm.config import normalize_cors_headers
from rkllm.config import normalize_cors_methods
from rkllm.config import normalize_cors_origins
from rkllm.config import normalize_resident_models
from rkllm.config import resolve_checkpoint_enabled
from rkllm.config import validate_cors_settings
from rkllm.describe import DescribeError
from rkllm.describe import embed_image_metadata_bytes
from rkllm.describe import ImageDescriptionResult
from rkllm.describe import parse_structured_response
from rkllm.describe import writable_image_metadata_formats
from rkllm.file_convert import is_supported_raster_image
from rkllm.file_convert import sniff_file_format
from rkllm.jobs import ChatJob
from rkllm.jobs import ChatJobManager
from rkllm.jobs import DEFAULT_JOBS_MAX_COUNT
from rkllm.jobs import DEFAULT_JOBS_TTL_SECONDS
from rkllm.jobs import DEFAULT_MAX_QUEUED_JOBS
from rkllm.jobs import JobQueueFullError
from rkllm.jobs import JobSubscriberLimitError
from rkllm.monitor import parse_meminfo
from rkllm.pdf_extract import PdfExtractError
from rkllm.pdf_extract import safe_pdf_extract
from rkllm.prompt_cache import common_prefix_len
from rkllm.prompt_cache import compute_model_cache_key
from rkllm.prompt_cache import DEFAULT_PROMPT_CACHE_MIN_CHARS
from rkllm.prompt_cache import normalize_reusable_prefix
from rkllm.prompt_cache import PromptCacheEntry
from rkllm.prompt_cache import PromptCacheManager
from rkllm.prompt_cache import PromptCacheMatch
from rkllm.prompt_cache import PromptCacheQuotaError
from rkllm.pyodide_cache import PyodideAssetCache
from rkllm.pyodide_cache import PyodideCacheError
from rkllm.radio import build_fallback_radio_script
from rkllm.radio import master_am_broadcast
from rkllm.radio import normalize_radio_format
from rkllm.radio import normalize_radio_preset
from rkllm.radio import parse_radio_script
from rkllm.radio import RADIO_EDITOR_SYSTEM_PROMPT
from rkllm.radio import RADIO_MEDIA_TYPES
from rkllm.radio import RadioConfig
from rkllm.radio import RadioError
from rkllm.radio import stitch_clean_program
from rkllm.RKLLM import RKLLM
from rkllm.shortcuts import ShortcutStore
from rkllm.tts import DEFAULT_TTS_MAX_CHARS
from rkllm.tts import DEFAULT_TTS_MAX_CONCURRENT
from rkllm.tts import DEFAULT_TTS_SAMPLE_RATE
from rkllm.tts import detect_tts_language
from rkllm.tts import normalize_tts_language
from rkllm.tts import PhononTTSBackend
from rkllm.tts import SUPPORTED_TTS_FORMATS
from rkllm.tts import TTS_MEDIA_TYPES
from rkllm.tts import TTSError
from rkllm.types import LLMCallState
from rkllm.types import RKLLMCheckpointParam
from rkllm.types import RKLLMSamplingParam
from rkllm.vision import decode_data_image_url
from rkllm.vision import default_image_tags
from rkllm.vision import DEFAULT_MAX_IMAGES_PER_REQUEST
from rkllm.vision import estimate_rknn_mem_mb
from rkllm.vision import MultiModalImageBatch
from rkllm.vision import RKNNImageEncoder
from rkllm.vision import RKNNVisionModelSpec
from rkllm.voikko import get_voikko_validator
from rkllm.voikko import VoikkoError
from rkllm.voikko import VoikkoValidator
from rkllm.vision import RKNNVisionPool
from rkllm.vision import VisionError
from rkllm.web_fetch import check_allowed_host
from rkllm.web_fetch import configure_warm_web_browser
from rkllm.web_fetch import DEFAULT_MAX_CHARS
from rkllm.web_fetch import DEFAULT_SEARCH_MAX_RESULTS
from rkllm.web_fetch import DEFAULT_WEB_SEARCH_BROWSER_ENGINES
from rkllm.web_fetch import evict_other_chromium_roles
from rkllm.web_fetch import find_playwright_fetch_binary
from rkllm.web_fetch import list_available_web_search_services
from rkllm.web_fetch import merge_bookmark_search_results
from rkllm.web_fetch import normalize_private_mode
from rkllm.web_fetch import normalize_web_fetch_actions
from rkllm.web_fetch import normalize_web_fetch_backend
from rkllm.web_fetch import normalize_web_search_region
from rkllm.web_fetch import normalize_web_search_services
from rkllm.web_fetch import normalize_web_search_time_range
from rkllm.web_fetch import normalize_web_search_topic
from rkllm.web_fetch import resolve_web_search_backend
from rkllm.web_fetch import safe_web_fetch
from rkllm.web_fetch import safe_web_search
from rkllm.web_fetch import sanitize_untrusted_text
from rkllm.web_fetch import shutdown_warm_web_browser
from rkllm.web_fetch import validate_public_url_syntax
from rkllm.web_fetch import WebFetchError
from rkllm.web_fetch import WebSearchItem
from rkllm.web_fetch import WebSearchResult
from starlette.background import BackgroundTask
from typing import Any
from urllib.parse import quote
from urllib.parse import urlparse
import asyncio
import base64
import hashlib
import hmac
import html
import inspect
import ipaddress
import json
import logging
import numpy as np
import os
import re
import secrets
import shutil
import sys
import threading
import time
import uuid


logger = logging.getLogger("rkllm.server")

SSE_KEEPALIVE_INTERVAL_SECONDS = 10.0
SSE_PREFILL_HEADER_WAIT_SECONDS = 5.0


def read_system_available_memory_mb() -> int | None:
    """Read Linux `MemAvailable` in MiB from `/proc/meminfo` (or `None` if unavailable)."""
    try:
        text = Path("/proc/meminfo").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    info = parse_meminfo(text)
    if info.total_kb <= 0:
        return None
    return max(0, info.available_kb // 1024)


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
    vision_model_paths: list[str] = field(default_factory=list)
    vision_model_specs: list[RKNNVisionModelSpec] = field(default_factory=list)
    vision_mode: str = "auto"
    vision_core_num: int = 3
    vision_keep_loaded: bool = True
    vision_preload: bool | None = None
    vision_separated: bool = False
    vision_batch_max_mb: int = 256
    audio_model_path: str | None = None
    audio_core_num: int = 3
    audio_keep_loaded: bool = True
    keep_loaded: bool = False
    estimated_mem_mb: int | None = None
    memory_reserve_mb: int = 1536
    resident_models: str = "single"
    preload_models: list[str] = field(default_factory=list)
    preload_asr: bool = True
    preload_tts: bool = True
    interactive: bool = True
    base_domain_id: int | None = None
    image_start: str | None = None
    image_end: str | None = None
    image_content: str | None = None
    audio_start: str | None = None
    audio_end: str | None = None
    audio_content: str | None = None
    asr_backend: str = "auto"
    asr_model_dir: str | None = None
    asr_vad_model: str | None = None
    asr_num_threads: int = DEFAULT_ASR_NUM_THREADS
    asr_max_concurrent: int = DEFAULT_ASR_MAX_CONCURRENT
    asr_max_upload_mb: int = 50
    asr_max_duration_sec: float = DEFAULT_ASR_MAX_DURATION_SECONDS
    asr_command: str | None = None
    asr_model: str | None = None
    asr_timeout_seconds: int = DEFAULT_ASR_TIMEOUT_SECONDS
    tts_backend: str = "auto"
    tts_models: dict[str, str] = field(default_factory=dict)
    tts_default_lang: str = "auto"
    tts_quant: str = "q8"
    tts_default_voice: str | None = None
    tts_voices: dict[str, str] = field(default_factory=dict)
    tts_max_concurrent: int = DEFAULT_TTS_MAX_CONCURRENT
    tts_max_chars: int = DEFAULT_TTS_MAX_CHARS
    api_key: str | None = None
    bind_host: str = ""
    trusted_proxies: list[str] = field(default_factory=list)
    trust_remote_code: bool = False
    cors_origins: list[str] | None = None
    cors_allow_credentials: bool = False
    cors_allow_methods: list[str] | None = None
    cors_allow_headers: list[str] | None = None
    cors_max_age: int = 600
    webui_dir: str | None = None
    webui_title: str | None = None
    enable_web_fetch: bool = True
    web_fetch_backend: str = "auto"
    enable_web_search: bool = True
    web_search_backend: str = "auto"
    web_search_browser_engines: tuple[str, ...] = DEFAULT_WEB_SEARCH_BROWSER_ENGINES
    web_search_region: str | None = None
    web_search_searxng_url: str | None = None
    web_search_brave_api_key: str | None = None
    enable_pdf_extract: bool = True
    enable_pyodide_cache: bool = True
    pyodide_cache_dir: str | None = None
    pyodide_max_cache_mb: int = 500
    enable_server_pyodide: bool = True
    chromium_idle_timeout_s: int = DEFAULT_CHROMIUM_IDLE_TIMEOUT_S
    jobs_dir: str | None = None
    jobs_max_count: int = DEFAULT_JOBS_MAX_COUNT
    jobs_ttl_seconds: int = DEFAULT_JOBS_TTL_SECONDS
    max_queued_jobs: int = DEFAULT_MAX_QUEUED_JOBS
    persist_jobs: bool = True
    enable_batches: bool = True
    batches_dir: str | None = None
    batches_max_gb: float = DEFAULT_BATCHES_MAX_GB
    batches_ttl_hours: float = DEFAULT_BATCHES_TTL_HOURS
    batches_upload_ttl_hours: float = DEFAULT_BATCHES_UPLOAD_TTL_HOURS
    bookmarks_dir: str | None = None
    persist_bookmarks: bool = True
    shortcuts_dir: str | None = None
    persist_shortcuts: bool = True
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
class _ResidentModel:
    model_name: str
    model: RKLLM
    base_domain_id: int
    hf_tokenizer: Any = None
    audio_encoder: RKNNAudioEncoder | None = None
    last_in_memory_prompt: str | None = None
    estimated_mem_mb: int = 0
    loaded_at: float = field(default_factory=time.time)
    last_used_at: float = field(default_factory=time.time)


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
    priority: bool = False
    raw_images: list[bytes] | None = None
    encoded_batch: MultiModalImageBatch | None = None
    vision_error: Exception | None = None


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
    max_thinking_tokens: int | None = None
    reasoning_effort: str | None = None
    chat_template_kwargs: dict[str, Any] | None = None
    prompt_cache_key: str | None = None
    background: bool = False
    client_request_id: str | None = None
    suspend_on_tool_call: bool = False
    server_auto_tools: bool = False
    confirm_web_tools: bool = False
    max_tool_rounds: int = 5
    tool_max_chars: int = 12000
    prompt_language: str = ""
    web_search_services: list[str] | None = None
    private_mode: bool | str = False
    attachments: list[dict[str, Any]] | None = None
    client_failover_grace_s: float = 5.0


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
    mode: str | None = None
    actions: list[dict[str, Any]] | None = None
    query: str | None = None
    private_mode: bool | str = False


class WebSearchRequest(BaseModel):
    model_config = ConfigDict(extra="allow")

    query: str = Field(..., min_length=1, max_length=400)
    max_results: int = Field(default=DEFAULT_SEARCH_MAX_RESULTS, ge=1, le=10)
    language: str | None = None
    time_range: str | None = None
    topic: str | None = None
    region: str | None = None
    services: list[str] | None = None
    private_mode: bool | str = False


class ShortcutCreateRequest(BaseModel):
    model_config = ConfigDict(extra="allow")

    title: str = Field(..., min_length=1, max_length=200)
    prompt: str = Field(..., min_length=1, max_length=8000)
    requirement: str = Field(default="none", max_length=32)
    capability: str | None = Field(default=None, max_length=32)
    tags: list[str] | str = Field(default_factory=list)

    @field_validator("tags")
    @classmethod
    def _validate_tags(cls, v: list[str] | str) -> list[str] | str:
        if isinstance(v, str):
            if len(v) > 2000:
                raise ValueError("tags string exceeds 2000 characters.")
            return v
        if isinstance(v, list):
            if len(v) > 50:
                raise ValueError("tags list exceeds 50 items.")
            for item in v:
                if len(str(item)) > 128:
                    raise ValueError("tag item exceeds 128 characters.")
            return v
        return v


class ShortcutUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="allow")

    title: str | None = Field(default=None, min_length=1, max_length=200)
    prompt: str | None = Field(default=None, min_length=1, max_length=8000)
    requirement: str | None = Field(default=None, max_length=32)
    capability: str | None = Field(default=None, max_length=32)
    tags: list[str] | str | None = None

    @field_validator("tags")
    @classmethod
    def _validate_tags(cls, v: list[str] | str | None) -> list[str] | str | None:
        if v is None:
            return None
        if isinstance(v, str):
            if len(v) > 2000:
                raise ValueError("tags string exceeds 2000 characters.")
            return v
        if isinstance(v, list):
            if len(v) > 50:
                raise ValueError("tags list exceeds 50 items.")
            for item in v:
                if len(str(item)) > 128:
                    raise ValueError("tag item exceeds 128 characters.")
            return v
        return v


class BookmarkCreateRequest(BaseModel):
    model_config = ConfigDict(extra="allow")

    url: str = Field(..., min_length=1, max_length=2048)
    title: str = Field(default="", max_length=200)
    description: str = Field(default="", max_length=1200)
    tags: list[str] | str = Field(default_factory=list)

    @field_validator("tags")
    @classmethod
    def _validate_tags(cls, v: list[str] | str) -> list[str] | str:
        if isinstance(v, str):
            if len(v) > 2000:
                raise ValueError("tags string exceeds 2000 characters.")
            return v
        if isinstance(v, list):
            if len(v) > 50:
                raise ValueError("tags list exceeds 50 items.")
            for item in v:
                if len(str(item)) > 128:
                    raise ValueError("tag item exceeds 128 characters.")
            return v
        return v


class BookmarkUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="allow")

    url: str | None = Field(default=None, min_length=1, max_length=2048)
    title: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=1200)
    tags: list[str] | str | None = None

    @field_validator("tags")
    @classmethod
    def _validate_tags(cls, v: list[str] | str | None) -> list[str] | str | None:
        if v is None:
            return None
        if isinstance(v, str):
            if len(v) > 2000:
                raise ValueError("tags string exceeds 2000 characters.")
            return v
        if isinstance(v, list):
            if len(v) > 50:
                raise ValueError("tags list exceeds 50 items.")
            for item in v:
                if len(str(item)) > 128:
                    raise ValueError("tag item exceeds 128 characters.")
            return v
        return v


class PdfExtractRequest(BaseModel):
    model_config = ConfigDict(extra="allow")

    data_base64: str | None = None
    url: str | None = Field(default=None, min_length=1, max_length=4096)
    start_page: int | None = Field(default=None, ge=1)
    end_page: int | None = Field(default=None, ge=1)
    max_chars: int = DEFAULT_MAX_CHARS
    backend: str = "auto"
    private_mode: bool | str = False


class RenderPdfRequest(BaseModel):
    model_config = ConfigDict(extra="allow")

    content: str
    title: str = "Document"


class CheckFinnishRequest(BaseModel):
    model_config = ConfigDict(extra="allow")

    text: str
    check_grammar: bool = True
    description_lang: str = "fi"
    max_suggestions: int = 5


class SelectModelRequest(BaseModel):
    model_config = ConfigDict(extra="allow")

    model: str = Field(..., min_length=1, max_length=512)


class CreateBatchRequest(BaseModel):
    model_config = ConfigDict(extra="allow")

    preset: str = "custom"
    model: str | None = None
    asr_model: str | None = None
    title: str | None = None
    language: str | None = None
    prompt: str | None = None
    schema_fields: list[str] | None = None
    reduce_prompt: str | None = None
    enable_thinking: bool = False
    max_tokens: int | None = None
    ttl_hours: float | None = None
    delete_inputs_on_complete: bool = False


class AudioSpeechRequest(BaseModel):
    input: str
    model: str | None = None
    voice: str | None = None
    language: str | None = None
    response_format: str = "wav"
    speed: float = 1.0
    duration_delta: float = 0.0
    strip_reasoning: bool = True


class AudioRadioRequest(BaseModel):
    input: str | None = None
    topic: str | None = None
    style: str = "news_bulletin"
    preset: str = "am_night"
    response_format: str = "ogg"
    language: str = "auto"
    title: str | None = None
    station_name: str | None = None
    announcer_voice: str | None = None
    cohost_voice: str | None = None
    use_llm_rewrite: bool = True
    model: str | None = None
    enable_thinking: bool = False
    max_tokens: int = 1200
    include_pips: bool = True
    include_tuning: bool = True
    background: bool = False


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


def _hit_length_limit(stats: GenerationStats, max_new_tokens: int) -> bool:
    return (
        not stats.stopped_by_seq
        and not stats.hit_eos
        and max_new_tokens > 0
        and stats.completion_tokens >= max_new_tokens
    )


def _finish_reason(
    stats: GenerationStats,
    max_new_tokens: int,
    has_tool_calls: bool,
    *,
    truncated_tool_call: bool = False,
) -> str:
    if truncated_tool_call and _hit_length_limit(stats, max_new_tokens):
        return "length"
    if has_tool_calls:
        return "tool_calls"
    if stats.stopped_by_seq or stats.hit_eos:
        return "stop"
    if max_new_tokens > 0 and stats.completion_tokens >= max_new_tokens:
        return "length"
    return "stop"


def _resolve_max_thinking_tokens(req: ChatCompletionRequest) -> int | None:
    raw = getattr(req, "max_thinking_tokens", None)
    if raw is None:
        return None
    try:
        val = int(raw)
    except (TypeError, ValueError):
        return None
    if val <= 0:
        return None
    return max(32, min(8192, val))


def _sanitize_llm_tool_url(url: str) -> str:
    """Strip stray whitespace immediately after host '/' in LLM-generated URLs."""
    return re.sub(r"^(https?://[^/\s]+/)[ \t]+", r"\1", (url or "").strip())


def _thinking_close_tag(chat_template: str) -> str:
    if (chat_template or "").strip().lower() == "gemma4":
        return "<channel|>\n"
    return "</think>\n"


def _usage_payload(
    stats: GenerationStats, *, queue_wait_ms: float = 0.0
) -> dict[str, Any]:
    return {
        "prompt_tokens": stats.prompt_tokens,
        "completion_tokens": stats.completion_tokens,
        "total_tokens": stats.prompt_tokens + stats.completion_tokens,
        "prompt_tokens_details": {
            "cached_tokens": stats.cached_tokens,
        },
        "timings": {
            "queue_ms": round(max(0.0, float(queue_wait_ms)), 1),
            "prefill_ms": round(max(0.0, float(stats.prefill_time_ms)), 1),
            "decode_ms": round(max(0.0, float(stats.generate_time_ms)), 1),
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
        vision_model_paths=(
            list(config.vision_model_paths)
            if config.vision_model_paths
            else ([config.vision_model_path] if config.vision_model_path else [])
        ),
        vision_model_specs=list(config.vision_model_specs),
        vision_mode=config.vision_mode,
        vision_core_num=config.vision_core_num,
        vision_keep_loaded=config.vision_keep_loaded,
        vision_preload=config.vision_preload,
        vision_separated=config.vision_separated,
        audio_model_path=config.audio_model_path,
        audio_core_num=config.audio_core_num,
        audio_keep_loaded=config.audio_keep_loaded,
        keep_loaded=config.keep_loaded,
        estimated_mem_mb=config.estimated_mem_mb,
        interactive=config.interactive,
        base_domain_id=config.base_domain_id,
        image_start=config.image_start,
        image_end=config.image_end,
        image_content=config.image_content,
        audio_start=config.audio_start,
        audio_end=config.audio_end,
        audio_content=config.audio_content,
        trust_remote_code=config.trust_remote_code,
    )


class RKLLMServerEngine:
    """Owns a single active RKLLM handle behind a strict FIFO asyncio.Lock, with dynamic model switching."""

    def __init__(
        self,
        config: ServerConfig,
        *,
        model: RKLLM | None = None,
        vision_encoder: RKNNImageEncoder | None = None,
        audio_encoder: RKNNAudioEncoder | None = None,
        asr_backend: ExternalCommandASRBackend | None = None,
        parakeet_asr: ParakeetASRBackend | None = None,
        sherpa_module: Any = None,
        phonon_tts: PhononTTSBackend | None = None,
        ptts_module: Any = None,
        hf_tokenizer: Any = None,
        rkllm_lib: Any = None,
        rknn_lib: Any = None,
        model_resolver: Any = None,
        prompt_cache_manager: PromptCacheManager | None = None,
        job_manager: ChatJobManager | None = None,
        batch_manager: BatchQueueManager | None = None,
        bookmark_store: BookmarkStore | None = None,
        shortcut_store: ShortcutStore | None = None,
        chromium_sandbox: ChromiumSandboxManager | None = None,
        voikko: VoikkoValidator | None = None,
        mem_available_mb_fn: Callable[[], int | None] | None = None,
    ):
        self.config = config
        if self.config.offline:
            enable_hf_offline_env()
            self.config.enable_web_fetch = False
            self.config.enable_web_search = False
        self._external_model = model is not None
        self._external_vision = vision_encoder is not None
        self._external_audio = audio_encoder is not None
        self._external_hf_tokenizer = hf_tokenizer is not None
        self._cli_trust_remote_code = bool(config.trust_remote_code)
        self.model: RKLLM | None = model
        self.vision_encoder: RKNNImageEncoder | None = vision_encoder
        self.vision_pool: RKNNVisionPool | None = (
            RKNNVisionPool(encoders=[vision_encoder])
            if vision_encoder is not None
            else None
        )
        self._preencoded_batch_images: dict[tuple[str, str], MultiModalImageBatch] = {}
        self._preencoded_batch_errors: dict[tuple[str, str], Exception] = {}
        self.audio_encoder: RKNNAudioEncoder | None = audio_encoder
        self.external_asr: ExternalCommandASRBackend | None = asr_backend
        if self.external_asr is None and config.asr_command:
            self.external_asr = ExternalCommandASRBackend(
                config.asr_command,
                model_label=config.asr_model or "external-asr",
                timeout_seconds=config.asr_timeout_seconds,
            )
        self.parakeet_asr: ParakeetASRBackend | None = parakeet_asr
        if self.parakeet_asr is None and config.asr_model_dir:
            self.parakeet_asr = ParakeetASRBackend(
                config.asr_model_dir,
                vad_model_path=config.asr_vad_model,
                num_threads=config.asr_num_threads,
                max_upload_bytes=max(1, int(config.asr_max_upload_mb)) * 1024 * 1024,
                max_duration_sec=float(config.asr_max_duration_sec),
                model_label=config.asr_model or DEFAULT_PARAKEET_MODEL_ID,
                sherpa_module=sherpa_module,
            )
        self._asr_semaphore: asyncio.Semaphore | None = None
        self._asr_semaphore_loop: asyncio.AbstractEventLoop | None = None
        self.phonon_tts: PhononTTSBackend | None = phonon_tts
        self.voikko: VoikkoValidator = voikko or get_voikko_validator()
        if self.phonon_tts is None and config.tts_models:
            self.phonon_tts = PhononTTSBackend(
                models=config.tts_models,
                default_lang=config.tts_default_lang,
                quant=config.tts_quant,
                default_voice=config.tts_default_voice,
                custom_voices=config.tts_voices,
                max_chars=config.tts_max_chars,
                offline=config.offline,
                ptts_module=ptts_module,
            )
        self._tts_semaphore: asyncio.Semaphore | None = None
        self._tts_semaphore_loop: asyncio.AbstractEventLoop | None = None
        self._radio_jobs_lock = threading.Lock()
        self._radio_jobs: dict[str, dict[str, Any]] = {}
        self._radio_tasks: dict[str, asyncio.Task[Any]] = {}
        base_jobs = (
            Path(config.jobs_dir)
            if config.jobs_dir
            else (Path.home() / ".cache" / "rkllm" / "jobs")
        )
        self._radio_jobs_dir = base_jobs / "radio"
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
        self.batch_manager: BatchQueueManager | None = (
            batch_manager
            if batch_manager is not None
            else (
                BatchQueueManager(
                    batches_dir=config.batches_dir,
                    max_bytes=int(
                        max(0.01, float(config.batches_max_gb)) * 1024 * 1024 * 1024
                    ),
                    ttl_hours=config.batches_ttl_hours,
                    upload_ttl_hours=config.batches_upload_ttl_hours,
                )
                if config.enable_batches
                else None
            )
        )
        self.bookmark_store: BookmarkStore = bookmark_store or BookmarkStore(
            bookmarks_dir=config.bookmarks_dir,
            persist_to_disk=config.persist_bookmarks,
        )
        self.shortcut_store: ShortcutStore = shortcut_store or ShortcutStore(
            shortcuts_dir=config.shortcuts_dir,
            persist_to_disk=config.persist_shortcuts,
        )
        self.chromium_sandbox: ChromiumSandboxManager = (
            chromium_sandbox
            if chromium_sandbox is not None
            else ChromiumSandboxManager(
                enabled=config.enable_server_pyodide,
                webui_dir=config.webui_dir,
                pyodide_cache_dir=config.pyodide_cache_dir,
                idle_timeout_s=config.chromium_idle_timeout_s,
            )
        )
        self._batch_worker_task: asyncio.Task[Any] | None = None
        self._batch_reaper_task: asyncio.Task[Any] | None = None
        self._active_batch_id: str | None = None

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
        self._mem_available_mb_fn: Callable[[], int | None] = (
            mem_available_mb_fn or read_system_available_memory_mb
        )
        self._resident_models: OrderedDict[str, _ResidentModel] = OrderedDict()
        self._measured_model_mem_mb: dict[str, int] = {}
        self._vision_pools: dict[tuple[tuple[str, int], ...], RKNNVisionPool] = {}
        self._vision_pool_key: tuple[tuple[str, int], ...] | None = None
        self._active_vision_mode: str | None = None
        self._resolved_vision_modes: dict[str, str] = {}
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
        self.config.vision_model_paths = list(profile.vision_model_paths)
        self.config.vision_model_specs = list(profile.vision_model_specs)
        self.config.vision_mode = profile.vision_mode
        self.config.vision_core_num = profile.vision_core_num
        self.config.vision_keep_loaded = profile.vision_keep_loaded
        self.config.vision_preload = profile.vision_preload
        self.config.vision_separated = profile.vision_separated
        self.config.audio_model_path = profile.audio_model_path
        self.config.audio_core_num = profile.audio_core_num
        self.config.audio_keep_loaded = profile.audio_keep_loaded
        self.config.keep_loaded = profile.keep_loaded
        self.config.estimated_mem_mb = profile.estimated_mem_mb
        self.config.interactive = profile.interactive
        self.config.trust_remote_code = bool(
            self._cli_trust_remote_code or profile.trust_remote_code
        )
        self.config.base_domain_id = profile.base_domain_id
        self.config.image_start = profile.image_start
        self.config.image_end = profile.image_end
        self.config.image_content = profile.image_content
        self.config.audio_start = profile.audio_start
        self.config.audio_end = profile.audio_end
        self.config.audio_content = profile.audio_content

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
        def_a_start, def_a_end, def_a_content = default_audio_tags(self._model_hint)
        self.audio_start = (
            profile.audio_start if profile.audio_start is not None else def_a_start
        )
        self.audio_end = (
            profile.audio_end if profile.audio_end is not None else def_a_end
        )
        self.audio_content = (
            profile.audio_content
            if profile.audio_content is not None
            else def_a_content
        )

    def _read_available_memory_mb(self) -> int | None:
        try:
            return self._mem_available_mb_fn()
        except Exception:
            return None

    def _resident_mode_and_cap(self) -> tuple[str, int]:
        try:
            mode, cap = normalize_resident_models(self.config.resident_models)
        except Exception:
            return ("single", 1)
        if mode == "single":
            return ("single", 1)
        return ("auto", cap if cap > 0 else 4)

    def _estimate_rkllm_mem_mb(self, profile: ModelProfile) -> int:
        if profile.estimated_mem_mb is not None and profile.estimated_mem_mb > 0:
            return int(profile.estimated_mem_mb)
        measured = self._measured_model_mem_mb.get(profile.model_name)
        if measured is not None and measured > 0:
            return measured
        try:
            resolved = self._resolve_profile_model_path(profile)
            p = Path(resolved)
            if p.is_file():
                sz = p.stat().st_size
                if sz > 0:
                    return int((sz / (1024 * 1024)) * 1.15) + max(
                        256, int(profile.max_context_len * 0.03)
                    )
        except Exception:
            pass
        return 0

    def _vision_pool_key_for_profile(
        self, profile: ModelProfile | None
    ) -> tuple[tuple[str, int], ...] | None:
        if profile is None:
            return None
        if profile.vision_model_specs:
            return tuple(
                (spec.model_path, int(spec.core_num or profile.vision_core_num or 3))
                for spec in profile.vision_model_specs
            )
        vision_paths = (
            list(profile.vision_model_paths)
            if profile.vision_model_paths
            else ([profile.vision_model_path] if profile.vision_model_path else [])
        )
        if not vision_paths:
            return None
        core_num = int(profile.vision_core_num or 3)
        return tuple((p, core_num) for p in vision_paths)

    def _estimate_min_vision_mem_mb(self, profile: ModelProfile) -> int:
        pool_key = self._vision_pool_key_for_profile(profile)
        if pool_key is not None and pool_key in self._vision_pools:
            return self._vision_pools[pool_key].min_encoder_mem_mb()
        paths = (
            list(profile.vision_model_paths)
            if profile.vision_model_paths
            else ([profile.vision_model_path] if profile.vision_model_path else [])
        )
        if not paths:
            return 0
        return min(estimate_rknn_mem_mb(p) for p in paths)

    def _has_memory_headroom(self, needed_mb: int) -> bool:
        reserve = max(0, int(self.config.memory_reserve_mb or 0))
        if reserve <= 0:
            return True
        avail = self._read_available_memory_mb()
        if avail is None:
            return True
        return (avail - max(0, int(needed_mb))) >= reserve

    def resident_model_names(self) -> list[str]:
        names = list(self._resident_models.keys())
        if (
            self.model is not None
            and self.active_model_name
            and self.active_model_name not in names
        ):
            names.append(self.active_model_name)
        return names

    def _resolve_effective_vision_mode(
        self, profile: ModelProfile, *, post_load: bool = False
    ) -> str:
        mode = (profile.vision_mode or "auto").strip().lower()
        if mode in ("exclusive", "separate", "offload"):
            return "exclusive"
        if mode == "coexist":
            return "coexist"

        avail = self._read_available_memory_mb()
        reserve = max(0, int(self.config.memory_reserve_mb or 0))
        if avail is None or reserve <= 0:
            return (
                "exclusive"
                if (profile.vision_separated or len(profile.vision_model_paths) > 1)
                else "coexist"
            )

        if post_load or (
            self.model is not None and profile.model_name == self.active_model_name
        ):
            pool_key = self._vision_pool_key_for_profile(profile)
            pool = self._vision_pools.get(pool_key) if pool_key is not None else None
            vis_need = (
                0
                if (pool is not None and pool.loaded_paths)
                else self._estimate_min_vision_mem_mb(profile)
            )
            return "coexist" if (avail - vis_need) >= reserve else "exclusive"

        cached = self._resolved_vision_modes.get(profile.model_name)
        if cached is not None:
            return cached
        return (
            "exclusive"
            if (profile.vision_separated or len(profile.vision_model_paths) > 1)
            else "coexist"
        )

    def _vision_mode_for_profile(self, profile: ModelProfile | None) -> str:
        if profile is None:
            return "coexist"
        mode = (profile.vision_mode or "auto").strip().lower()
        if mode in ("exclusive", "separate", "offload"):
            return "exclusive"
        if mode == "coexist":
            return "coexist"
        if (
            profile.model_name == self.active_model_name
            and self._active_vision_mode is not None
        ):
            return self._active_vision_mode
        return self._resolve_effective_vision_mode(profile, post_load=False)

    @property
    def active_vision_mode(self) -> str | None:
        prof = self.model_profiles.get(self.active_model_name)
        if prof is None or not self._profile_has_vision(self.active_model_name):
            return None
        return self._vision_mode_for_profile(prof)

    @property
    def is_exclusive_vision(self) -> bool:
        prof = self.model_profiles.get(self.active_model_name)
        return self._profile_has_vision(self.active_model_name) and (
            self._vision_mode_for_profile(prof) == "exclusive"
        )

    @property
    def has_vision(self) -> bool:
        return (
            self.vision_pool is not None
            or self.vision_encoder is not None
            or bool(self.config.vision_model_path)
            or bool(self.config.vision_model_paths)
        )

    def _profile_has_vision(self, model_id: str) -> bool:
        prof = self.model_profiles.get(model_id)
        if prof is None:
            return False
        if prof.vision_model_path or prof.vision_model_paths:
            return True
        return (
            model_id == self.active_model_name
            and self._external_vision
            and self.vision_encoder is not None
        )

    def resolve_vision_model(
        self,
        preferred: str | None = None,
        *,
        prefer_interactive: bool = True,
    ) -> str | None:
        """Return a configured model ID with vision enabled, preferring `preferred`."""
        if preferred and self._profile_has_vision(preferred):
            return preferred
        if prefer_interactive:
            for mid, prof in self.model_profiles.items():
                if prof.interactive and self._profile_has_vision(mid):
                    return mid
        for mid in self.model_profiles:
            if self._profile_has_vision(mid):
                return mid
        return None

    @property
    def has_audio(self) -> bool:
        return self.audio_encoder is not None or bool(self.config.audio_model_path)

    def _rkllm_audio_profile_ids(self) -> list[str]:
        ids = [
            mid for mid, prof in self.model_profiles.items() if prof.audio_model_path
        ]
        if self.audio_encoder is not None and self.active_model_name not in ids:
            ids.insert(0, self.active_model_name)
        return ids

    @property
    def effective_asr_backend_name(self) -> str:
        req = (self.config.asr_backend or "auto").strip().lower()
        if req == "none":
            return "none"
        if req == "parakeet":
            return "parakeet" if self.parakeet_asr is not None else "none"
        if req == "command":
            return "command" if self.external_asr is not None else "none"
        if req == "rkllm":
            return "rkllm" if self._rkllm_audio_profile_ids() else "none"
        # "auto": prefer CPU Parakeet (leaves NPU 100% free), then command, then RKLLM audio
        if self.parakeet_asr is not None:
            return "parakeet"
        if self.external_asr is not None:
            return "command"
        if self._rkllm_audio_profile_ids():
            return "rkllm"
        return "none"

    @property
    def has_asr(self) -> bool:
        return self.effective_asr_backend_name != "none"

    @property
    def asr_model_name(self) -> str | None:
        backend = self.effective_asr_backend_name
        if backend == "parakeet" and self.parakeet_asr is not None:
            return self.parakeet_asr.model_label
        if backend == "command" and self.external_asr is not None:
            return self.external_asr.model_label
        if backend == "rkllm":
            ids = self._rkllm_audio_profile_ids()
            return ids[0] if ids else None
        return None

    @property
    def asr_stream_available(self) -> bool:
        return (
            self.effective_asr_backend_name == "parakeet"
            and self.parakeet_asr is not None
            and self.parakeet_asr.has_vad
        )

    def _get_asr_semaphore(self) -> asyncio.Semaphore:
        loop = asyncio.get_running_loop()
        if self._asr_semaphore is None or self._asr_semaphore_loop is not loop:
            self._asr_semaphore = asyncio.Semaphore(
                max(1, int(self.config.asr_max_concurrent))
            )
            self._asr_semaphore_loop = loop
        return self._asr_semaphore

    async def start_asr(self) -> None:
        """Eagerly load Parakeet singleton recognizer at startup so first transcription is fast."""
        if not self.config.preload_asr:
            return
        if (
            self.effective_asr_backend_name == "parakeet"
            and self.parakeet_asr is not None
        ):
            try:
                await asyncio.to_thread(self.parakeet_asr.load)
                logger.info(
                    "Parakeet ASR ready: model=%s threads=%d vad=%s",
                    self.parakeet_asr.model_label,
                    self.parakeet_asr.num_threads,
                    bool(self.parakeet_asr.vad_model_path),
                )
            except Exception as exc:
                logger.warning("Parakeet ASR preload failed: %s", exc)

    @property
    def effective_tts_backend_name(self) -> str:
        req = (self.config.tts_backend or "auto").strip().lower()
        if req == "none":
            return "none"
        if self.phonon_tts is not None and self.phonon_tts.configured_languages:
            return "phonon"
        return "none"

    @property
    def has_tts(self) -> bool:
        return self.effective_tts_backend_name != "none"

    @property
    def server_pyodide_available(self) -> bool:
        return bool(self.chromium_sandbox.is_available)

    @property
    def has_voikko(self) -> bool:
        return bool(self.voikko.is_available)

    def _get_tts_semaphore(self) -> asyncio.Semaphore:
        loop = asyncio.get_running_loop()
        if self._tts_semaphore is None or self._tts_semaphore_loop is not loop:
            self._tts_semaphore = asyncio.Semaphore(
                max(1, int(self.config.tts_max_concurrent))
            )
            self._tts_semaphore_loop = loop
        return self._tts_semaphore

    async def start_tts(self) -> None:
        """Optionally preload Phonon TTS weights at server startup."""
        if not self.config.preload_tts:
            return
        if self.effective_tts_backend_name == "phonon" and self.phonon_tts is not None:
            try:
                await asyncio.to_thread(self.phonon_tts.load_all)
                logger.info(
                    "Phonon TTS ready: languages=%s quant=%s",
                    ",".join(self.phonon_tts.configured_languages),
                    self.phonon_tts.quant,
                )
            except Exception as exc:
                logger.warning("Phonon TTS preload failed: %s", exc)

    async def preload_configured_models(self) -> None:
        """Warm `preload_models` into the resident pool while memory reserve permits."""
        res_mode, max_models = self._resident_mode_and_cap()
        if (
            res_mode == "single"
            or not self.config.preload_models
            or self._external_model
        ):
            return
        initial_active = self.active_model_name
        async with self.acquire_slot(kind="preload"):
            loop = asyncio.get_running_loop()
            for mid in self.config.preload_models:
                if mid not in self.model_profiles:
                    continue
                if mid in self._resident_models:
                    continue
                if len(self._resident_models) >= max_models:
                    logger.info(
                        "Stopping model preload at cap (%d resident models)",
                        max_models,
                    )
                    break
                prof = self.model_profiles[mid]
                est_mb = self._estimate_rkllm_mem_mb(prof)
                if not self._has_memory_headroom(est_mb):
                    logger.info(
                        "Skipping preload of '%s': insufficient memory headroom (est=%d MiB, avail=%s MiB, reserve=%d MiB)",
                        mid,
                        est_mb,
                        self._read_available_memory_mb(),
                        self.config.memory_reserve_mb,
                    )
                    continue
                try:
                    await loop.run_in_executor(
                        self._executor, self._load_profile_sync, prof
                    )
                except Exception as exc:
                    logger.warning("Failed to preload model '%s': %s", mid, exc)
            if (
                self.active_model_name != initial_active
                and initial_active in self.model_profiles
            ):
                try:
                    await loop.run_in_executor(
                        self._executor,
                        self._load_profile_sync,
                        self.model_profiles[initial_active],
                    )
                except Exception as exc:
                    logger.warning(
                        "Failed to restore default model '%s' after preload: %s",
                        initial_active,
                        exc,
                    )

    def _require_tts(self) -> PhononTTSBackend:
        if not self.has_tts or self.phonon_tts is None:
            raise TTSError(
                "Text-to-speech is not configured on this server (set --tts-model or server.tts_models).",
                status_code=503,
            )
        return self.phonon_tts

    async def complete_text(
        self,
        *,
        messages: list[dict[str, Any]],
        model: str | None = None,
        enable_thinking: bool = False,
        max_tokens: int = 1024,
        temperature: float = 0.4,
        slot_kind: str = "radio",
    ) -> str:
        """Run a single non-streaming completion turn under the FIFO NPU slot and release it cleanly."""
        target = (model or "").strip() or self.active_model_name
        if target not in self.model_profiles:
            raise RuntimeError(f"Unknown model '{target}'.")
        text, _stats = await self._run_batch_chat_turn(
            model_name=target,
            messages=messages,
            enable_thinking=enable_thinking,
            max_tokens=max_tokens,
            temperature=temperature,
            slot_kind=slot_kind,
        )
        return text

    async def synthesize_speech(
        self,
        text: str,
        *,
        language: str | None = None,
        voice: str | None = None,
        response_format: str = "wav",
        speed: float = 1.0,
        duration_delta: float = 0.0,
        strip_reasoning: bool = True,
    ) -> tuple[bytes, str, int]:
        backend = self._require_tts()
        async with self._get_tts_semaphore():
            return await asyncio.to_thread(
                backend.synthesize_bytes,
                text,
                language=language,
                voice=voice,
                response_format=response_format,
                speed=speed,
                duration_delta=duration_delta,
                strip_reasoning=strip_reasoning,
            )

    async def synthesize_radio_program(
        self,
        req: AudioRadioRequest,
        *,
        slot_kind: str = "radio",
    ) -> tuple[bytes, str, dict[str, Any]]:
        """Generate a 1950s-60s AM broadcast: NPU script rewrite (releases slot) -> CPU TTS & AM mastering."""
        backend = self._require_tts()
        preset = normalize_radio_preset(req.preset)
        fmt = normalize_radio_format(req.response_format)
        source_text = (req.input or "").strip()
        topic = (req.topic or "").strip()
        if not source_text and not topic:
            raise RadioError(
                "Provide non-empty 'input' text or 'topic' for the radio broadcast.",
                status_code=400,
            )
        if len(source_text) > 24000:
            raise RadioError(
                "Input text exceeds maximum 24000 characters for a single radio broadcast.",
                status_code=400,
            )

        req_lang = normalize_tts_language(req.language)
        inferred_lang = (
            req_lang
            if req_lang != "auto"
            else detect_tts_language(
                source_text or topic,
                backend.configured_languages,
                default="en",
            )
        )
        default_station = (
            "Keskiaaltoradio" if inferred_lang == "fi" else "WKLLM Medium Wave"
        )
        default_title = "Lähetys" if inferred_lang == "fi" else "Broadcast"
        station_name = ((req.station_name or "").strip() or default_station)[:80]
        raw_title = (req.title or "").strip()
        fallback_title = raw_title or (topic[:80] if topic else default_title)

        # Stage 1 (optional NPU rewrite; slot released before Stage 2 audio rendering)
        script: dict[str, Any]
        if req.use_llm_rewrite:
            lang_hint = req_lang
            style_hint = (req.style or "news_bulletin").strip() or "news_bulletin"
            body_text = (
                source_text
                or f"Write a short {style_hint} radio broadcast about: {topic}"
            )
            user_prompt = (
                f"Station: {station_name}\n"
                f"Style: {style_hint}\n"
                f"Language: {lang_hint}\n"
                f"Title: {fallback_title}\n\n"
                f"Source material:\n{body_text}"
            )
            try:
                raw_script = await self.complete_text(
                    messages=[
                        {"role": "system", "content": RADIO_EDITOR_SYSTEM_PROMPT},
                        {"role": "user", "content": user_prompt},
                    ],
                    model=req.model,
                    enable_thinking=req.enable_thinking,
                    max_tokens=max(128, min(4096, int(req.max_tokens or 1200))),
                    temperature=0.4,
                    slot_kind=slot_kind,
                )
                script = parse_radio_script(raw_script)
            except RadioError:
                script = build_fallback_radio_script(
                    source_text or topic,
                    language=lang_hint,
                    title=fallback_title,
                )
            except Exception as exc:
                if source_text:
                    logger.warning(
                        "Radio LLM rewrite failed (%s); falling back to verbatim script.",
                        exc,
                    )
                    script = build_fallback_radio_script(
                        source_text,
                        language=lang_hint,
                        title=fallback_title,
                    )
                else:
                    raise RadioError(
                        f"Failed to generate radio script: {exc}", status_code=500
                    ) from exc
        else:
            script = build_fallback_radio_script(
                source_text or topic,
                language=req.language,
                title=fallback_title,
            )

        if raw_title:
            script["title"] = raw_title[:120]

        if not req.include_pips or not req.include_tuning:
            filtered = []
            for seg in script.get("segments") or []:
                st = (
                    str(seg.get("type", "")).strip().lower()
                    if isinstance(seg, dict)
                    else ""
                )
                if st == "pips" and not req.include_pips:
                    continue
                if st == "tuning" and not req.include_tuning:
                    continue
                filtered.append(seg)
            if filtered:
                script["segments"] = filtered

        cfg = RadioConfig(
            preset=preset,
            output_format=fmt,
            language=req_lang,
            announcer_voice=(req.announcer_voice or self.config.tts_default_voice),
            reader_voice=(req.cohost_voice or self.config.tts_default_voice),
        )

        # Stage 2: CPU TTS synthesis + procedural radio sound design + AM ffmpeg mastering
        def _render_sync() -> tuple[bytes, str, float]:
            def _synth(text: str, lang: str, voice: str | None, duration_delta: float):
                eff_lang = normalize_tts_language(lang)
                if (
                    req_lang == "auto"
                    and eff_lang != "auto"
                    and eff_lang not in backend.models
                ):
                    eff_lang = "auto"
                return backend.synth_float32(
                    text,
                    language=eff_lang,
                    voice=voice,
                    duration_delta=duration_delta,
                    strip_reasoning=True,
                )

            clean_audio = stitch_clean_program(script, _synth, cfg)
            audio_bytes, media_type = master_am_broadcast(
                clean_audio,
                preset=preset,
                output_format=fmt,
            )
            dur = round(float(len(clean_audio)) / float(DEFAULT_TTS_SAMPLE_RATE), 2)
            return audio_bytes, media_type, dur

        async with self._get_tts_semaphore():
            audio_bytes, media_type, duration_sec = await asyncio.to_thread(
                _render_sync
            )

        meta = {
            "title": str(script.get("title") or fallback_title),
            "preset": preset,
            "format": fmt,
            "media_type": media_type,
            "duration_sec": duration_sec,
            "segments": len(script.get("segments") or []),
            "script": script,
        }
        return audio_bytes, media_type, meta

    def _cleanup_radio_jobs_locked(self, now: float | None = None) -> None:
        ref = time.time() if now is None else float(now)
        ttl = 3600.0
        for jid in list(self._radio_jobs.keys()):
            job = self._radio_jobs[jid]
            if job.get("status") in ("completed", "failed", "cancelled"):
                fin = float(job.get("finished_at") or job.get("created_at") or ref)
                if ref - fin >= ttl:
                    audio_path = job.get("audio_path")
                    if audio_path:
                        try:
                            Path(audio_path).unlink(missing_ok=True)
                        except OSError:
                            pass
                    self._radio_jobs.pop(jid, None)
        if len(self._radio_jobs) > 16:
            terminal = [
                (float(j.get("created_at") or 0.0), jid)
                for jid, j in self._radio_jobs.items()
                if j.get("status") in ("completed", "failed", "cancelled")
            ]
            terminal.sort()
            while len(self._radio_jobs) > 16 and terminal:
                _ts, old_id = terminal.pop(0)
                old_job = self._radio_jobs.pop(old_id, None)
                if old_job and old_job.get("audio_path"):
                    try:
                        Path(old_job["audio_path"]).unlink(missing_ok=True)
                    except OSError:
                        pass

    def create_radio_job(self, req: AudioRadioRequest) -> dict[str, Any]:
        preset = normalize_radio_preset(req.preset)
        fmt = normalize_radio_format(req.response_format)
        source_text = (req.input or "").strip()
        topic = (req.topic or "").strip()
        if not source_text and not topic:
            raise RadioError(
                "Provide non-empty 'input' text or 'topic' for the radio broadcast.",
                status_code=400,
            )
        if len(source_text) > 24000:
            raise RadioError(
                "Input text exceeds maximum 24000 characters for a single radio broadcast.",
                status_code=400,
            )
        with self._radio_jobs_lock:
            self._cleanup_radio_jobs_locked()
            active_count = sum(
                1
                for j in self._radio_jobs.values()
                if j.get("status") in ("queued", "running")
            )
            if active_count >= 4:
                raise RadioError(
                    "Too many active radio render jobs; retry shortly.",
                    status_code=429,
                )
            job_id = f"radio_{uuid.uuid4().hex[:16]}"
            now = round(time.time(), 3)
            job_obj: dict[str, Any] = {
                "job_id": job_id,
                "status": "queued",
                "preset": preset,
                "format": fmt,
                "media_type": RADIO_MEDIA_TYPES[fmt],
                "title": (req.title or topic[:80] or "Broadcast").strip(),
                "created_at": now,
                "started_at": None,
                "finished_at": None,
                "duration_sec": None,
                "error": None,
                "audio_path": None,
                "audio_bytes": None,
            }
            self._radio_jobs[job_id] = job_obj
            task = asyncio.create_task(self._run_radio_job(job_id, req))
            self._radio_tasks[job_id] = task
            return self._public_radio_job(job_obj)

    def _public_radio_job(self, job: dict[str, Any]) -> dict[str, Any]:
        return {
            "job_id": job["job_id"],
            "status": job["status"],
            "preset": job["preset"],
            "format": job["format"],
            "media_type": job["media_type"],
            "title": job.get("title"),
            "created_at": job.get("created_at"),
            "started_at": job.get("started_at"),
            "finished_at": job.get("finished_at"),
            "duration_sec": job.get("duration_sec"),
            "error": job.get("error"),
            "audio_ready": job["status"] == "completed"
            and (bool(job.get("audio_path")) or job.get("audio_bytes") is not None),
        }

    async def _run_radio_job(self, job_id: str, req: AudioRadioRequest) -> None:
        with self._radio_jobs_lock:
            job = self._radio_jobs.get(job_id)
            if job is None or job.get("status") == "cancelled":
                self._radio_tasks.pop(job_id, None)
                return
            job["status"] = "running"
            job["started_at"] = round(time.time(), 3)
        try:
            audio_bytes, media_type, meta = await self.synthesize_radio_program(
                req, slot_kind="radio"
            )
            audio_path_str: str | None = None
            stored_bytes: bytes | None = None
            if self.config.persist_jobs:
                self._radio_jobs_dir.mkdir(parents=True, exist_ok=True)
                try:
                    os.chmod(self._radio_jobs_dir, 0o700)
                except OSError:
                    pass
                out_path = self._radio_jobs_dir / f"{job_id}.{meta['format']}"
                await asyncio.to_thread(out_path.write_bytes, audio_bytes)
                try:
                    os.chmod(out_path, 0o600)
                except OSError:
                    pass
                audio_path_str = str(out_path)
            else:
                stored_bytes = audio_bytes

            with self._radio_jobs_lock:
                job = self._radio_jobs.get(job_id)
                if job is not None and job.get("status") != "cancelled":
                    job["status"] = "completed"
                    job["finished_at"] = round(time.time(), 3)
                    job["duration_sec"] = meta.get("duration_sec")
                    job["title"] = meta.get("title") or job.get("title")
                    job["media_type"] = media_type
                    job["audio_path"] = audio_path_str
                    job["audio_bytes"] = stored_bytes
                    job["error"] = None
                elif audio_path_str:
                    try:
                        Path(audio_path_str).unlink(missing_ok=True)
                    except OSError:
                        pass
        except asyncio.CancelledError:
            with self._radio_jobs_lock:
                job = self._radio_jobs.get(job_id)
                if job is not None:
                    job["status"] = "cancelled"
                    job["finished_at"] = round(time.time(), 3)
            raise
        except Exception as exc:
            logger.exception("Background radio job %s failed", job_id)
            err_msg = (
                exc.message if isinstance(exc, (RadioError, TTSError)) else str(exc)
            )
            with self._radio_jobs_lock:
                job = self._radio_jobs.get(job_id)
                if job is not None:
                    job["status"] = "failed"
                    job["finished_at"] = round(time.time(), 3)
                    job["error"] = err_msg[:500]
        finally:
            self._radio_tasks.pop(job_id, None)

    def get_radio_job(self, job_id: str) -> dict[str, Any] | None:
        if not re.fullmatch(r"radio_[a-f0-9]{16}", job_id or ""):
            return None
        with self._radio_jobs_lock:
            self._cleanup_radio_jobs_locked()
            job = self._radio_jobs.get(job_id)
            return self._public_radio_job(job) if job is not None else None

    def get_radio_job_audio(
        self, job_id: str
    ) -> tuple[Path | None, bytes | None, str, str]:
        if not re.fullmatch(r"radio_[a-f0-9]{16}", job_id or ""):
            raise RadioError(f"Invalid radio job ID '{job_id}'.", status_code=400)
        with self._radio_jobs_lock:
            job = self._radio_jobs.get(job_id)
            if job is None:
                raise RadioError(f"Radio job '{job_id}' not found.", status_code=404)
            if job.get("status") != "completed":
                raise RadioError(
                    f"Radio job '{job_id}' is not completed (status='{job.get('status')}').",
                    status_code=409,
                )
            audio_path = job.get("audio_path")
            audio_bytes = job.get("audio_bytes")
            fmt = str(job.get("format") or "ogg")
            media_type = str(
                job.get("media_type") or RADIO_MEDIA_TYPES.get(fmt, "audio/ogg")
            )
            p = Path(audio_path) if audio_path else None
            if p is not None and not p.is_file():
                p = None
            if p is None and audio_bytes is None:
                raise RadioError(
                    f"Rendered audio for radio job '{job_id}' is no longer available.",
                    status_code=404,
                )
            return p, audio_bytes, media_type, f"{job_id}.{fmt}"

    def delete_radio_job(self, job_id: str) -> bool:
        if not re.fullmatch(r"radio_[a-f0-9]{16}", job_id or ""):
            raise RadioError(f"Invalid radio job ID '{job_id}'.", status_code=400)
        task: asyncio.Task[Any] | None = None
        with self._radio_jobs_lock:
            job = self._radio_jobs.pop(job_id, None)
            if job is None:
                return False
            job["status"] = "cancelled"
            audio_path = job.get("audio_path")
            if audio_path:
                try:
                    Path(audio_path).unlink(missing_ok=True)
                except OSError:
                    pass
            task = self._radio_tasks.pop(job_id, None)
        if task is not None and not task.done():
            task.cancel()
        return True

    async def shutdown_radio_jobs(self) -> None:
        tasks: list[asyncio.Task[Any]] = []
        with self._radio_jobs_lock:
            for jid, t in list(self._radio_tasks.items()):
                if not t.done():
                    t.cancel()
                    tasks.append(t)
                job = self._radio_jobs.get(jid)
                if job is not None and job.get("status") in ("queued", "running"):
                    job["status"] = "cancelled"
            self._radio_tasks.clear()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    def models_info(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for mid, prof in self.model_profiles.items():
            has_vis = self._profile_has_vision(mid)
            has_aud = bool(prof.audio_model_path) or (
                mid == self.active_model_name and self.audio_encoder is not None
            )
            vis_count = len(prof.vision_model_paths) or (1 if has_vis else 0)
            out.append(
                {
                    "id": mid,
                    "active": mid == self.active_model_name,
                    "resident": mid in self._resident_models
                    or (mid == self.active_model_name and self.model is not None),
                    "interactive": bool(prof.interactive),
                    "vision": has_vis,
                    "vision_mode": (
                        self._vision_mode_for_profile(prof) if has_vis else None
                    ),
                    "vision_models_count": vis_count,
                    "audio": has_aud,
                    "asr": has_aud or is_qwen3_asr_model(mid),
                }
            )
        return out

    def has_interactive_waiters(self) -> bool:
        return any(not w.cancelled and w.kind != "batch" for w in self._waiters)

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
        self.bookmark_store.close()
        self.shortcut_store.close()

    async def _run_batch_chat_turn(
        self,
        *,
        model_name: str,
        messages: list[dict[str, Any]],
        enable_thinking: bool = False,
        max_tokens: int | None = None,
        raw_images: list[bytes] | None = None,
        multimodal_audio: MultimodalAudioPayload | None = None,
        temperature: float | None = None,
        slot_kind: str = "batch",
        batch_id: str | None = None,
        item_id: str | None = None,
    ) -> tuple[str, GenerationStats]:
        """Run a single non-streaming chat turn under the FIFO NPU slot with full cancellation safety."""
        if model_name not in self.model_profiles:
            raise RuntimeError(f"Unknown model '{model_name}'.")
        if raw_images and not self._profile_has_vision(model_name):
            vision_model = self.resolve_vision_model(
                model_name, prefer_interactive=False
            )
            if vision_model is not None:
                logger.info(
                    "Auto-switching batch image turn from non-vision model '%s' to vision model '%s'",
                    model_name,
                    vision_model,
                )
                model_name = vision_model
        async with self.acquire_slot(
            kind=slot_kind,
            model=model_name,
            is_async=True,
            raw_images=raw_images,
        ):
            await self._ensure_active_model_locked(model_name)
            preencoded_image: MultiModalImageBatch | None = None
            if raw_images:
                preencoded_image = await self._prepare_vision_batch_if_exclusive(
                    raw_images,
                    batch_id=batch_id,
                    item_id=item_id,
                )
            prepared = prepare_chat_prompt(
                messages,
                template=self.chat_template,
                model_name=self.active_model_name,
                enable_thinking=enable_thinking,
                hf_tokenizer=self.hf_tokenizer,
            )
            eff_max_tokens = (
                int(max_tokens)
                if (max_tokens is not None and max_tokens > 0)
                else (
                    self.config.max_new_tokens
                    if self.config.max_new_tokens > 0
                    else min(2048, self.config.max_context_len)
                )
            )
            sampling_params = _build_sampling_params(
                self.config,
                enable_thinking=enable_thinking,
                temperature=temperature,
            )
            parser = OutputStreamParser(
                prefilled_thinking=prepared.prefilled_thinking,
                parse_tools=False,
            )
            queue, future = self._start_generation(
                prompt_or_tokens=prepared.prompt_or_tokens,
                role=prepared.role,
                enable_thinking=enable_thinking,
                max_new_tokens=eff_max_tokens,
                sampling_params=sampling_params,
                system_prompt=prepared.system_prompt,
                runtime_tools_json=prepared.runtime_tools_json,
                raw_images=raw_images,
                preencoded_image=preencoded_image,
                multimodal_audio=multimodal_audio,
            )
            stats = GenerationStats()
            try:
                while True:
                    kind, payload = await queue.get()
                    if kind == "text":
                        parser.feed(str(payload))
                    elif kind == "error":
                        stats.error = str(payload)
                    elif kind == "done":
                        prev_err = stats.error
                        stats = payload
                        if prev_err and not stats.error:
                            stats.error = prev_err
                        break
                parser.finish()
            except BaseException:
                self.abort_current()
                raise
            finally:
                try:
                    await asyncio.shield(future)
                except BaseException:
                    pass
            if stats.error:
                raise RuntimeError(stats.error)
            return parser.content_text.strip(), stats

    async def transcribe_audio(
        self,
        raw_bytes: bytes,
        *,
        filename: str | None = None,
        model: str | None = None,
        language: str | None = None,
        prompt: str | None = None,
    ) -> TranscriptionResult:
        """Transcribe audio using either the external ASR CLI backend or an RKLLM audio-capable model."""
        req_backend = (self.config.asr_backend or "auto").strip().lower()
        if req_backend == "none":
            raise AudioError(
                "ASR transcription is disabled on this server (asr_backend='none').",
                status_code=503,
            )

        requested_model = (model or "").strip() or None
        rkllm_audio_ids = self._rkllm_audio_profile_ids()

        use_parakeet = False
        use_external = False
        if req_backend == "parakeet":
            if self.parakeet_asr is None:
                raise AudioError(
                    "asr_backend='parakeet' is set but no asr_model_dir is configured.",
                    status_code=503,
                )
            use_parakeet = True
        elif req_backend == "command":
            if self.external_asr is None:
                raise AudioError(
                    "asr_backend='command' is set but no asr_command is configured.",
                    status_code=503,
                )
            use_external = True
        elif req_backend == "auto":
            if requested_model and requested_model in rkllm_audio_ids:
                pass
            elif self.parakeet_asr is not None:
                use_parakeet = True
            elif self.external_asr is not None:
                use_external = True

        if use_parakeet:
            assert self.parakeet_asr is not None
            async with self._get_asr_semaphore():
                return await asyncio.to_thread(
                    self.parakeet_asr.transcribe,
                    raw_bytes,
                    filename=filename,
                    language=language,
                    prompt=prompt,
                )

        if use_external:
            assert self.external_asr is not None
            async with self._get_asr_semaphore():
                return await asyncio.to_thread(
                    self.external_asr.transcribe,
                    raw_bytes,
                    filename=filename,
                    language=language,
                    prompt=prompt,
                )

        # Native RKLLM + RKNN audio encoder path
        target_model: str | None = None
        if requested_model and requested_model in rkllm_audio_ids:
            target_model = requested_model
        elif self.config.asr_model and self.config.asr_model in rkllm_audio_ids:
            target_model = self.config.asr_model
        elif self.active_model_name in rkllm_audio_ids:
            target_model = self.active_model_name
        elif rkllm_audio_ids:
            target_model = rkllm_audio_ids[0]

        if target_model is None:
            raise AudioError(
                "No ASR backend is configured on this server. Configure `asr_command` "
                "in [server] (e.g. whisper-cli) or an `audio_model` (.rknn) on a model profile.",
                status_code=503,
            )

        pcm, duration = await asyncio.to_thread(
            decode_audio_to_pcm16k,
            raw_bytes,
            filename=filename,
            max_duration_sec=self.config.asr_max_duration_sec,
        )

        # Ensure target audio model is loaded to inspect max_chunk_seconds
        async with self.acquire_slot(kind="asr", model=target_model, is_async=True):
            await self._ensure_active_model_locked(target_model)
            if self.audio_encoder is None:
                raise AudioError(
                    f"Model '{target_model}' does not have a loaded audio encoder.",
                    status_code=500,
                )
            max_chunk_sec = self.audio_encoder.max_chunk_seconds

        chunks = chunk_pcm_audio(pcm, max_seconds=max_chunk_sec, overlap_seconds=0.5)
        segments: list[TranscriptionSegment] = []
        lang_hint = (language or "").strip()
        extra_prompt = (prompt or "").strip()

        for idx, (st_s, en_s, chunk_pcm) in enumerate(chunks):
            async with self.acquire_slot(kind="asr", model=target_model, is_async=True):
                await self._ensure_active_model_locked(target_model)
                assert self.audio_encoder is not None
                encoded = await asyncio.to_thread(
                    self.audio_encoder.encode_pcm16k, chunk_pcm
                )
                mm_audio = MultimodalAudioPayload(
                    embed_bytes=encoded.embed_bytes,
                    n_audio_tokens=encoded.n_audio_tokens,
                    n_audio=1,
                    audio_start=self.audio_start,
                    audio_end=self.audio_end,
                    audio_content=self.audio_content,
                )
                if lang_hint:
                    instruction = (
                        f"Transcribe the speech in this audio accurately in language '{lang_hint}'. "
                        "Output only the transcription with no extra commentary."
                    )
                else:
                    instruction = (
                        "Transcribe the speech in this audio accurately in its original language. "
                        "Output only the transcription with no extra commentary."
                    )
                if extra_prompt:
                    instruction = f"{instruction}\nContext hint: {extra_prompt}"

                user_prompt = f"<audio>\n{instruction}"
                prepared = prepare_chat_prompt(
                    [{"role": "user", "content": user_prompt}],
                    template=self.chat_template,
                    model_name=self.active_model_name,
                    enable_thinking=False,
                    hf_tokenizer=self.hf_tokenizer,
                )
                sampling_params = _build_sampling_params(
                    self.config,
                    enable_thinking=False,
                    temperature=0.0,
                )
                parser = OutputStreamParser(
                    prefilled_thinking=prepared.prefilled_thinking,
                    parse_tools=False,
                )
                queue, future = self._start_generation(
                    prompt_or_tokens=prepared.prompt_or_tokens,
                    role=prepared.role,
                    enable_thinking=False,
                    max_new_tokens=min(1024, self.config.max_context_len),
                    sampling_params=sampling_params,
                    system_prompt=prepared.system_prompt,
                    multimodal_audio=mm_audio,
                )
                stats = GenerationStats()
                try:
                    while True:
                        kind, payload = await queue.get()
                        if kind == "text":
                            parser.feed(str(payload))
                        elif kind == "error":
                            stats.error = str(payload)
                        elif kind == "done":
                            prev_err = stats.error
                            stats = payload
                            if prev_err and not stats.error:
                                stats.error = prev_err
                            break
                    parser.finish()
                except BaseException:
                    self.abort_current()
                    raise
                finally:
                    try:
                        await asyncio.shield(future)
                    except BaseException:
                        pass
                if stats.error:
                    raise AudioError(
                        f"Audio transcription failed on chunk {idx + 1}: {stats.error}",
                        status_code=500,
                    )
                seg_text = parser.content_text.strip()
                if seg_text:
                    segments.append(
                        TranscriptionSegment(
                            id=idx, start=st_s, end=en_s, text=seg_text
                        )
                    )

        full_text = " ".join(s.text for s in segments).strip()
        return TranscriptionResult(
            text=full_text,
            language=lang_hint or None,
            duration=duration,
            segments=segments,
            backend="rkllm",
            model=target_model,
        )

    def start_batch_worker(self) -> None:
        loop = asyncio.get_running_loop()
        if self.batch_manager is not None:
            self.batch_manager.bind_event_loop(loop)
            self.batch_manager.recover_on_startup()
            if self._batch_worker_task is None or self._batch_worker_task.done():
                self._batch_worker_task = loop.create_task(
                    self._batch_worker_loop(), name="rkllm-batch-worker"
                )
            self.batch_manager.notify_worker()
        if self._batch_reaper_task is None or self._batch_reaper_task.done():
            self._batch_reaper_task = loop.create_task(
                self._batch_reaper_loop(), name="rkllm-ttl-reaper"
            )

    async def shutdown_batches(self) -> None:
        tasks: list[asyncio.Task[Any]] = []
        for attr in ("_batch_worker_task", "_batch_reaper_task"):
            t = getattr(self, attr)
            if t is not None and not t.done():
                t.cancel()
                tasks.append(t)
            setattr(self, attr, None)
        if self._slot_holder is not None and self._slot_holder.kind == "batch":
            self.abort_current()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _batch_reaper_loop(self) -> None:
        try:
            while True:
                await asyncio.sleep(900.0)
                if self.batch_manager is not None:
                    await asyncio.to_thread(self.batch_manager.cleanup)
                await asyncio.to_thread(self.job_manager.cleanup)
        except asyncio.CancelledError:
            return

    async def _batch_worker_loop(self) -> None:
        assert self.batch_manager is not None
        loop = asyncio.get_running_loop()
        wakeup = self.batch_manager.bind_event_loop(loop)
        try:
            while True:
                # Always yield to waiting interactive chat/API requests between batch items
                if self.has_interactive_waiters():
                    await asyncio.sleep(0.25)
                    continue

                unit = self.batch_manager.claim_next_work()
                if unit is None:
                    wakeup.clear()
                    try:
                        await asyncio.wait_for(wakeup.wait(), timeout=2.0)
                    except TimeoutError:
                        pass
                    continue

                self._active_batch_id = unit.batch_id
                try:
                    if unit.item_id == "__reduce__":
                        await self._execute_batch_reduce(unit.batch_id)
                    else:
                        await self._execute_batch_item(unit.batch_id, unit.item_id)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    logger.exception(
                        "Batch unit failed: batch=%s item=%s",
                        unit.batch_id,
                        unit.item_id,
                    )
                    if unit.item_id == "__reduce__":
                        self.batch_manager.fail_reduce(unit.batch_id, error=str(exc))
                    else:
                        self.batch_manager.fail_item(
                            unit.batch_id, unit.item_id, error=str(exc)
                        )
                finally:
                    self._active_batch_id = None
        except asyncio.CancelledError:
            return

    async def _execute_batch_item(self, batch_id: str, item_id: str) -> None:
        assert self.batch_manager is not None
        batch = self.batch_manager.get_batch(batch_id, include_results=False)
        preset = str(batch.get("preset") or "custom")
        model_id = str(batch.get("model") or self.active_model_name)
        lang = str(batch.get("language") or "en")
        custom_prompt = str(batch.get("prompt") or "").strip()
        schema_fields = list(batch.get("schema_fields") or [])
        enable_thinking = bool(batch.get("enable_thinking", False))
        max_tokens = batch.get("max_tokens")

        in_path, meta = self.batch_manager.get_item_input_path(batch_id, item_id)
        raw_bytes = await asyncio.to_thread(in_path.read_bytes)
        filename = str(meta.get("filename") or item_id)
        mime_type = str(meta.get("mime_type") or "")
        source_url = meta.get("source_url")

        if preset == "describe_images":
            if len(raw_bytes) > 25 * 1024 * 1024:
                raise BatchError(
                    "Image exceeds maximum allowed size (25 MiB) for vision batching.",
                    status_code=413,
                )
            if not is_supported_raster_image(
                raw_bytes, filename=filename, mime_type=mime_type
            ):
                raise BatchError(
                    f"Unsupported or blocked image file '{filename}' (only raster images are accepted; SVG and non-images are blocked).",
                    status_code=415,
                )
            sys_prompt = (
                f"You are an accurate image cataloger. Respond in language '{lang}'. "
                "Return ONLY a valid JSON object with keys: "
                '"title" (short 3-8 word title), '
                '"description" (clear 1-3 sentence visual description), '
                '"keywords" (array of 4-10 concise tags). '
                "Do not wrap in markdown fences."
            )
            user_prompt = custom_prompt or "Describe this image accurately."
            text, stats = await self._run_batch_chat_turn(
                model_name=model_id,
                messages=[
                    {"role": "system", "content": sys_prompt},
                    {"role": "user", "content": f"<image>\n{user_prompt}"},
                ],
                enable_thinking=enable_thinking,
                max_tokens=max_tokens or 512,
                raw_images=[raw_bytes],
                batch_id=batch_id,
                item_id=item_id,
            )
            title, desc, kws = parse_structured_response(text)
            parsed = {
                "title": title or "",
                "description": desc,
                "keywords": kws,
            }
            self.batch_manager.complete_item(
                batch_id,
                item_id,
                raw_text=text,
                parsed=parsed,
                usage=_usage_payload(stats),
            )
            return

        if preset == "transcribe_audio":
            asr_res = await self.transcribe_audio(
                raw_bytes,
                filename=filename,
                model=batch.get("asr_model") or None,
                language=lang if lang and lang != "auto" else None,
                prompt=custom_prompt or None,
            )
            parsed_audio: dict[str, Any] = {
                "text": asr_res.text,
                "language": asr_res.language or lang,
                "duration": asr_res.duration,
                "backend": asr_res.backend,
                "asr_model": asr_res.model,
                "segments": [s.to_openai_dict() for s in asr_res.segments],
            }
            out_text = asr_res.text
            usage_dict: dict[str, Any] | None = None
            if custom_prompt and asr_res.text:
                wrapped_tr = _wrap_untrusted_batch_text(
                    "untrusted_transcript", asr_res.text, source=filename
                )
                sum_text, stats = await self._run_batch_chat_turn(
                    model_name=model_id,
                    messages=[
                        {
                            "role": "system",
                            "content": f"Respond in language '{lang}'. Be accurate and concise.",
                        },
                        {
                            "role": "user",
                            "content": f"{custom_prompt}\n\n{wrapped_tr}",
                        },
                    ],
                    enable_thinking=enable_thinking,
                    max_tokens=max_tokens or 1024,
                )
                parsed_audio["summary"] = sum_text
                out_text = sum_text
                usage_dict = _usage_payload(stats)
            self.batch_manager.complete_item(
                batch_id,
                item_id,
                raw_text=out_text,
                parsed=parsed_audio,
                usage=usage_dict,
            )
            return

        if preset == "url_digest":
            url_str = str(
                source_url or raw_bytes.decode("utf-8", errors="replace")
            ).strip()
            if not url_str:
                raise BatchError("URL item is empty.")
            if not self.config.enable_web_fetch:
                raise BatchError("web_fetch is disabled on this server (offline mode).")
            batch_fetch_kwargs: dict[str, Any] = {}
            try:
                sig = inspect.signature(safe_web_fetch)
                if "mode" in sig.parameters or any(
                    p.kind == inspect.Parameter.VAR_KEYWORD
                    for p in sig.parameters.values()
                ):
                    batch_fetch_kwargs["mode"] = self.config.web_fetch_backend
            except (TypeError, ValueError):
                pass
            fetched = await asyncio.to_thread(
                safe_web_fetch, url_str, **batch_fetch_kwargs
            )
            if len(fetched.content) > 11500:
                doc_text = _wrap_untrusted_batch_text(
                    "untrusted_web_content",
                    fetched.content[:11500],
                    source=fetched.final_url,
                )
            else:
                doc_text = fetched.wrapped_content
            sys_prompt = (
                f"You summarize web articles accurately in language '{lang}'. "
                "Provide a concise TL;DR and key bullet points."
            )
            instruction = custom_prompt or "Summarize this web page concisely."
            text, stats = await self._run_batch_chat_turn(
                model_name=model_id,
                messages=[
                    {"role": "system", "content": sys_prompt},
                    {
                        "role": "user",
                        "content": f"{instruction}\n\n{doc_text}",
                    },
                ],
                enable_thinking=enable_thinking,
                max_tokens=max_tokens or 768,
            )
            self.batch_manager.complete_item(
                batch_id,
                item_id,
                raw_text=text,
                parsed={
                    "url": fetched.final_url,
                    "title": fetched.title or "",
                    "summary": text,
                },
                usage=_usage_payload(stats),
            )
            return

        if preset == "extract_table":
            fields = schema_fields or [
                "date",
                "vendor",
                "total",
                "currency",
                "category",
                "notes",
            ]
            fields_desc = ", ".join(f'"{f}"' for f in fields)
            sys_prompt = (
                f"Extract structured data accurately in language '{lang}'. "
                f"Return ONLY a valid JSON object with exact keys: {fields_desc}. "
                "Use null or empty string if a field is missing. Do not wrap in markdown fences."
            )
            instruction = (
                custom_prompt or "Extract the requested fields from this item."
            )
            is_image = is_supported_raster_image(
                raw_bytes,
                filename=filename,
                mime_type=mime_type,
            )
            if is_image:
                if len(raw_bytes) > 25 * 1024 * 1024:
                    raise BatchError(
                        "Image exceeds maximum allowed size (25 MiB) for vision batching.",
                        status_code=413,
                    )
                text, stats = await self._run_batch_chat_turn(
                    model_name=model_id,
                    messages=[
                        {"role": "system", "content": sys_prompt},
                        {"role": "user", "content": f"<image>\n{instruction}"},
                    ],
                    enable_thinking=enable_thinking,
                    max_tokens=max_tokens or 512,
                    raw_images=[raw_bytes],
                    batch_id=batch_id,
                    item_id=item_id,
                )
            else:
                doc_text = await asyncio.to_thread(
                    extract_document_text_from_bytes,
                    raw_bytes,
                    filename=filename,
                    mime_type=mime_type,
                )
                wrapped_doc = _wrap_untrusted_batch_text(
                    "untrusted_document_content", doc_text[:12000], source=filename
                )
                text, stats = await self._run_batch_chat_turn(
                    model_name=model_id,
                    messages=[
                        {"role": "system", "content": sys_prompt},
                        {
                            "role": "user",
                            "content": f"{instruction}\n\n{wrapped_doc}",
                        },
                    ],
                    enable_thinking=enable_thinking,
                    max_tokens=max_tokens or 512,
                )
            parsed_fields = parse_json_fields_lenient(text, expected_fields=fields)
            self.batch_manager.complete_item(
                batch_id,
                item_id,
                raw_text=text,
                parsed=parsed_fields,
                usage=_usage_payload(stats),
            )
            return

        if preset == "summarize_docs":
            doc_text = await asyncio.to_thread(
                extract_document_text_from_bytes,
                raw_bytes,
                filename=filename,
                mime_type=mime_type,
            )
            if not doc_text:
                raise BatchError(f"No readable text extracted from '{filename}'.")
            chunks = chunk_text_for_summary(
                doc_text, chunk_chars=8000, overlap_chars=300
            )
            sys_prompt = (
                f"You summarize documents accurately and concisely in language '{lang}'. "
                "Preserve key facts, numbers, dates, and decisions."
            )
            instruction = custom_prompt or "Summarize this document with key takeaways."
            total_prompt_tok = 0
            total_comp_tok = 0
            total_cached_tok = 0

            if len(chunks) == 1:
                wrapped_chunk = _wrap_untrusted_batch_text(
                    "untrusted_document_content", chunks[0], source=filename
                )
                summary_text, stats = await self._run_batch_chat_turn(
                    model_name=model_id,
                    messages=[
                        {"role": "system", "content": sys_prompt},
                        {
                            "role": "user",
                            "content": f"{instruction}\n\n{wrapped_chunk}",
                        },
                    ],
                    enable_thinking=enable_thinking,
                    max_tokens=max_tokens or 1024,
                )
                usage_out = _usage_payload(stats)
            else:
                partials: list[str] = []
                for c_idx, chunk in enumerate(chunks, start=1):
                    wrapped_part = _wrap_untrusted_batch_text(
                        "untrusted_document_content", chunk, source=filename
                    )
                    p_txt, p_stats = await self._run_batch_chat_turn(
                        model_name=model_id,
                        messages=[
                            {"role": "system", "content": sys_prompt},
                            {
                                "role": "user",
                                "content": f"Summarize part {c_idx}/{len(chunks)} concisely:\n\n{wrapped_part}",
                            },
                        ],
                        enable_thinking=enable_thinking,
                        max_tokens=512,
                    )
                    partials.append(f"Part {c_idx}: {p_txt}")
                    total_prompt_tok += p_stats.prompt_tokens
                    total_comp_tok += p_stats.completion_tokens
                    total_cached_tok += p_stats.cached_tokens

                combined_notes = "\n\n".join(partials)
                wrapped_combined = _wrap_untrusted_batch_text(
                    "untrusted_document_content",
                    combined_notes[:12000],
                    source=filename,
                )
                summary_text, f_stats = await self._run_batch_chat_turn(
                    model_name=model_id,
                    messages=[
                        {"role": "system", "content": sys_prompt},
                        {
                            "role": "user",
                            "content": f"{instruction}\n\nCombine these section summaries into one coherent summary:\n\n{wrapped_combined}",
                        },
                    ],
                    enable_thinking=enable_thinking,
                    max_tokens=max_tokens or 1024,
                )
                total_prompt_tok += f_stats.prompt_tokens
                total_comp_tok += f_stats.completion_tokens
                total_cached_tok += f_stats.cached_tokens
                usage_out = {
                    "prompt_tokens": total_prompt_tok,
                    "completion_tokens": total_comp_tok,
                    "total_tokens": total_prompt_tok + total_comp_tok,
                    "prompt_tokens_details": {"cached_tokens": total_cached_tok},
                }

            self.batch_manager.complete_item(
                batch_id,
                item_id,
                raw_text=summary_text,
                parsed={"summary": summary_text, "chunks": len(chunks)},
                usage=usage_out,
            )
            return

        if preset == "radio_program":
            self._require_tts()
            try:
                doc_text = await asyncio.to_thread(
                    extract_document_text_from_bytes,
                    raw_bytes,
                    filename=filename,
                    mime_type=mime_type,
                )
            except Exception:
                doc_text = raw_bytes.decode("utf-8", errors="replace")
            doc_text = (doc_text or "").strip()
            if not doc_text:
                raise BatchError(
                    f"No readable text extracted from '{filename}' for radio broadcast."
                )
            radio_req = AudioRadioRequest(
                input=doc_text[:24000],
                topic=custom_prompt or None,
                preset="am_night",
                response_format="ogg",
                language=lang if lang and lang != "auto" else "auto",
                title=Path(filename).stem or filename,
                use_llm_rewrite=True,
                model=model_id,
                enable_thinking=enable_thinking,
                max_tokens=max_tokens or 1200,
            )
            audio_bytes, media_type, meta = await self.synthesize_radio_program(
                radio_req, slot_kind="batch"
            )
            audio_file = self.batch_manager.save_item_audio(
                batch_id,
                item_id,
                audio_bytes,
                ext=str(meta.get("format") or "ogg"),
            )
            self.batch_manager.complete_item(
                batch_id,
                item_id,
                raw_text=json.dumps(meta.get("script") or {}, ensure_ascii=False),
                parsed={
                    "title": meta.get("title"),
                    "preset": meta.get("preset"),
                    "format": meta.get("format"),
                    "media_type": media_type,
                    "duration_sec": meta.get("duration_sec"),
                    "segments": meta.get("segments"),
                    "audio_file": audio_file,
                },
            )
            return

        # Default: "custom" preset (works on images, docs, or plain text)
        is_image = is_supported_raster_image(
            raw_bytes,
            filename=filename,
            mime_type=mime_type,
        )
        sys_prompt = f"Respond accurately in language '{lang}'."
        if schema_fields:
            fields_desc = ", ".join(f'"{f}"' for f in schema_fields)
            sys_prompt += (
                f" Return ONLY a valid JSON object with keys: {fields_desc}. "
                "Do not wrap in markdown fences."
            )
        instruction = custom_prompt or "Process this input."
        if is_image:
            if len(raw_bytes) > 25 * 1024 * 1024:
                raise BatchError(
                    "Image exceeds maximum allowed size (25 MiB) for vision batching.",
                    status_code=413,
                )
            text, stats = await self._run_batch_chat_turn(
                model_name=model_id,
                messages=[
                    {"role": "system", "content": sys_prompt},
                    {"role": "user", "content": f"<image>\n{instruction}"},
                ],
                enable_thinking=enable_thinking,
                max_tokens=max_tokens or 1024,
                raw_images=[raw_bytes],
                batch_id=batch_id,
                item_id=item_id,
            )
        else:
            doc_text = await asyncio.to_thread(
                extract_document_text_from_bytes,
                raw_bytes,
                filename=filename,
                mime_type=mime_type,
            )
            wrapped_input = _wrap_untrusted_batch_text(
                "untrusted_document_content", doc_text[:12000], source=filename
            )
            text, stats = await self._run_batch_chat_turn(
                model_name=model_id,
                messages=[
                    {"role": "system", "content": sys_prompt},
                    {
                        "role": "user",
                        "content": f"{instruction}\n\n{wrapped_input}",
                    },
                ],
                enable_thinking=enable_thinking,
                max_tokens=max_tokens or 1024,
            )
        parsed_custom = (
            parse_json_fields_lenient(text, expected_fields=schema_fields)
            if schema_fields
            else {"text": text}
        )
        self.batch_manager.complete_item(
            batch_id,
            item_id,
            raw_text=text,
            parsed=parsed_custom,
            usage=_usage_payload(stats),
        )

    async def _execute_batch_reduce(self, batch_id: str) -> None:
        assert self.batch_manager is not None
        batch = self.batch_manager.get_batch(batch_id, include_results=True)
        reduce_prompt = str(batch.get("reduce_prompt") or "").strip()
        if not reduce_prompt:
            self.batch_manager.complete_reduce(batch_id, raw_text="")
            return
        model_id = str(batch.get("model") or self.active_model_name)
        lang = str(batch.get("language") or "en")
        enable_thinking = bool(batch.get("enable_thinking", False))
        max_tokens = batch.get("max_tokens") or 1536

        sections: list[str] = []
        for it in batch.get("items") or []:
            if it.get("status") != "completed":
                continue
            res = it.get("result") or {}
            fname = it.get("filename") or it.get("item_id")
            raw = str(res.get("raw_text") or "").strip()
            if raw:
                sections.append(f"### {fname}\n{raw}")
        if not sections:
            self.batch_manager.complete_reduce(
                batch_id, raw_text="No completed items to synthesize."
            )
            return

        joined = "\n\n".join(sections)[:24000]
        text, stats = await self._run_batch_chat_turn(
            model_name=model_id,
            messages=[
                {
                    "role": "system",
                    "content": f"You synthesize batch outputs accurately in language '{lang}'.",
                },
                {
                    "role": "user",
                    "content": f"{reduce_prompt}\n\nItem outputs:\n\n{joined}",
                },
            ],
            enable_thinking=enable_thinking,
            max_tokens=max_tokens,
        )
        self.batch_manager.complete_reduce(
            batch_id, raw_text=text, usage=_usage_payload(stats)
        )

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

    def _evict_chromium_for_memory(self) -> None:
        try:
            evict_other_chromium_roles("rkllm-memory-reclaim")
        except Exception:
            pass

    def _evict_one_vision_encoder_sync(self) -> bool:
        if self._external_vision:
            return False
        for key, pool in list(self._vision_pools.items()):
            if key != self._vision_pool_key and pool.evict_one_lru():
                return True
        if (
            self._vision_pool_key is not None
            and self._vision_pool_key in self._vision_pools
        ):
            if self._vision_pools[self._vision_pool_key].evict_one_lru():
                return True
        if self.vision_pool is not None and self.vision_pool.evict_one_lru():
            return True
        return False

    def _prune_unused_vision_pools_sync(
        self, keep_key: tuple[tuple[str, int], ...] | None = None
    ) -> None:
        if self._external_vision:
            return
        used_keys: set[tuple[tuple[str, int], ...]] = set()
        for mid in self._resident_models:
            prof = self.model_profiles.get(mid)
            key = self._vision_pool_key_for_profile(prof)
            if key is not None:
                used_keys.add(key)
        if keep_key is not None:
            used_keys.add(keep_key)
        for key in list(self._vision_pools.keys()):
            if key not in used_keys:
                pool = self._vision_pools.pop(key)
                try:
                    pool.stop()
                except Exception:
                    pass
                if self.vision_pool is pool:
                    self.vision_pool = None
                    self.vision_encoder = None
                    self._vision_pool_key = None

    def _evict_model_by_id_sync(self, model_id: str) -> bool:
        rm = self._resident_models.pop(model_id, None)
        if rm is None:
            return False
        if not self._external_model and rm.model is not None:
            try:
                rm.model.release()
            except Exception:
                pass
        if not self._external_audio and rm.audio_encoder is not None:
            try:
                rm.audio_encoder.release()
            except Exception:
                pass
        if model_id == self.active_model_name:
            if not self._external_model:
                self.model = None
            if not self._external_audio:
                self.audio_encoder = None
            if not self._external_hf_tokenizer:
                self.hf_tokenizer = None
            self._last_in_memory_prompt = None
        else:
            if rm.audio_encoder is self.audio_encoder and not self._external_audio:
                self.audio_encoder = None
            if rm.model is self.model and not self._external_model:
                self.model = None
        logger.info("Evicted resident NPU model '%s' from RAM", model_id)
        return True

    def _evict_one_lru_model_sync(
        self, exclude: str | None = None, *, allow_pinned: bool = True
    ) -> bool:
        for mid in list(self._resident_models.keys()):
            if mid == exclude:
                continue
            prof = self.model_profiles.get(mid)
            if prof is not None and prof.keep_loaded:
                continue
            if self._evict_model_by_id_sync(mid):
                return True
        if allow_pinned:
            for mid in list(self._resident_models.keys()):
                if mid == exclude:
                    continue
                if self._evict_model_by_id_sync(mid):
                    return True
        return False

    def _allocate_domain_id_sync(
        self, profile: ModelProfile, *, will_have_rknn: bool
    ) -> int:
        if profile.base_domain_id is not None:
            requested = int(profile.base_domain_id)
            for mid, rm in list(self._resident_models.items()):
                if mid != profile.model_name and rm.base_domain_id == requested:
                    self._evict_model_by_id_sync(mid)
            return requested

        used = {
            rm.base_domain_id
            for mid, rm in self._resident_models.items()
            if mid != profile.model_name
        }
        reserve_domain_zero = (
            will_have_rknn
            or any(bool(p.loaded_paths) for p in self._vision_pools.values())
            or any(
                self._profile_has_vision(mid)
                or bool(self.model_profiles[mid].audio_model_path)
                for mid in self._resident_models
                if mid != profile.model_name and mid in self.model_profiles
            )
        )
        candidate = 1 if reserve_domain_zero else 0
        while candidate in used:
            candidate += 1
        return candidate

    def _make_room_for_profile_sync(
        self,
        profile: ModelProfile,
        *,
        target_pool_key: tuple[tuple[str, int], ...] | None,
    ) -> None:
        res_mode, max_models = self._resident_mode_and_cap()
        if res_mode == "single":
            for mid in list(self._resident_models.keys()):
                if mid != profile.model_name:
                    self._evict_model_by_id_sync(mid)
            self._prune_unused_vision_pools_sync(keep_key=target_pool_key)
            return

        while len(self._resident_models) >= max_models:
            if not self._evict_one_lru_model_sync(
                exclude=profile.model_name, allow_pinned=True
            ):
                break

        needed_mb = self._estimate_rkllm_mem_mb(profile)
        if not self._has_memory_headroom(needed_mb):
            self._evict_chromium_for_memory()
            while not self._has_memory_headroom(needed_mb):
                if not self._evict_one_vision_encoder_sync():
                    break
            while not self._has_memory_headroom(needed_mb):
                if not self._evict_one_lru_model_sync(
                    exclude=profile.model_name, allow_pinned=False
                ):
                    break
            while not self._has_memory_headroom(needed_mb):
                if not self._evict_one_lru_model_sync(
                    exclude=profile.model_name, allow_pinned=True
                ):
                    break
        self._prune_unused_vision_pools_sync(keep_key=target_pool_key)

    def _attach_vision_pool_sync(
        self,
        profile: ModelProfile,
        *,
        eff_vision_mode: str,
    ) -> None:
        if self._external_vision:
            return
        target_pool_key = self._vision_pool_key_for_profile(profile)
        vision_paths = (
            list(profile.vision_model_paths)
            if profile.vision_model_paths
            else ([profile.vision_model_path] if profile.vision_model_path else [])
        )
        if target_pool_key is None or not vision_paths:
            self.vision_pool = None
            self.vision_encoder = None
            self._vision_pool_key = None
            return

        preload_flag = (
            profile.vision_preload
            if profile.vision_preload is not None
            else (len(vision_paths) == 1)
        )
        pool = self._vision_pools.get(target_pool_key)
        if pool is None:
            specs = (
                list(profile.vision_model_specs)
                if profile.vision_model_specs
                else [
                    RKNNVisionModelSpec(model_path=p, core_num=profile.vision_core_num)
                    for p in vision_paths
                ]
            )
            pool = RKNNVisionPool(
                specs,
                core_num=profile.vision_core_num,
                keep_loaded=profile.vision_keep_loaded,
                rknn_lib=self._rknn_lib,
                preload=preload_flag,
                memory_reserve_mb=self.config.memory_reserve_mb,
                mem_available_mb_fn=self._read_available_memory_mb,
            )
            self._vision_pools[target_pool_key] = pool
        else:
            pool.keep_loaded = profile.vision_keep_loaded
            pool.configure_memory_policy(
                memory_reserve_mb=self.config.memory_reserve_mb,
                mem_available_mb_fn=self._read_available_memory_mb,
                preload=preload_flag,
            )

        self.vision_pool = pool
        self.vision_encoder = pool.encoders[0]
        self._vision_pool_key = target_pool_key

        if eff_vision_mode == "exclusive":
            pool.unload_all()
        else:
            pool.start()

    def _unload_all_sync(self) -> None:
        self._last_in_memory_prompt = None
        self._preencoded_batch_images.clear()
        self._preencoded_batch_errors.clear()
        if not self._external_vision:
            for pool in list(self._vision_pools.values()):
                try:
                    pool.stop()
                except Exception:
                    pass
            self._vision_pools.clear()
            if self.vision_pool is not None:
                try:
                    self.vision_pool.stop()
                except Exception:
                    pass
                self.vision_pool = None
                self.vision_encoder = None
            elif self.vision_encoder is not None:
                try:
                    self.vision_encoder.stop()
                except Exception:
                    pass
                self.vision_encoder = None
            self._vision_pool_key = None

        for mid in list(self._resident_models.keys()):
            rm = self._resident_models.pop(mid)
            if not self._external_model and rm.model is not None:
                try:
                    rm.model.release()
                except Exception:
                    pass
            if not self._external_audio and rm.audio_encoder is not None:
                try:
                    rm.audio_encoder.release()
                except Exception:
                    pass

        if self.audio_encoder is not None and not self._external_audio:
            self.audio_encoder.release()
            self.audio_encoder = None
        if self.model is not None and not self._external_model:
            self.model.release()
            self.model = None
        if not self._external_hf_tokenizer:
            self.hf_tokenizer = None
        self._active_vision_mode = None

    def _unload_active_sync(self) -> None:
        self._unload_all_sync()

    def _init_rkllm_handle_sync(
        self,
        profile: ModelProfile,
        *,
        will_have_rknn: bool,
        domain_id: int | None = None,
    ) -> None:
        if self.model is not None:
            return
        resolved_path = self._resolve_profile_model_path(profile)
        effective_domain_id = (
            domain_id
            if domain_id is not None
            else (
                profile.base_domain_id
                if profile.base_domain_id is not None
                else (1 if will_have_rknn else 0)
            )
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
        if self.chat_template in ("chatml", "gemma4"):
            # We render complete role-delimited prompts ourselves; disable
            # RKLLM's built-in wrapper so multi-turn prompts are not wrapped twice.
            self.model.set_chat_template("", "", "")

    def _unload_llm_for_vision_sync(self) -> None:
        for mid in list(self._resident_models.keys()):
            if mid != self.active_model_name:
                self._evict_model_by_id_sync(mid)
        self._last_in_memory_prompt = None
        self._resident_models.pop(self.active_model_name, None)
        if self.model is not None and not self._external_model:
            self.model.release()
            self.model = None

    def _restore_llm_after_vision_sync(self, profile: ModelProfile) -> None:
        if self.vision_pool is not None and not self._external_vision:
            self.vision_pool.unload_all()
        elif self.vision_encoder is not None and not self._external_vision:
            self.vision_encoder.unload_context()
        if self.model is None:
            will_have_rknn = self.audio_encoder is not None or bool(
                profile.audio_model_path
            )
            chosen_domain_id = self._allocate_domain_id_sync(
                profile, will_have_rknn=will_have_rknn
            )
            self._init_rkllm_handle_sync(
                profile,
                will_have_rknn=will_have_rknn,
                domain_id=chosen_domain_id,
            )
            if self.model is not None and not self._external_model:
                self._resident_models[profile.model_name] = _ResidentModel(
                    model_name=profile.model_name,
                    model=self.model,
                    base_domain_id=chosen_domain_id,
                    hf_tokenizer=self.hf_tokenizer,
                    audio_encoder=self.audio_encoder,
                    last_in_memory_prompt=None,
                    estimated_mem_mb=self._estimate_rkllm_mem_mb(profile),
                )
                self._resident_models.move_to_end(profile.model_name)

    def _load_profile_sync(self, profile: ModelProfile) -> None:
        if (
            self.active_model_name
            and self.active_model_name in self._resident_models
        ):
            cur_rm = self._resident_models[self.active_model_name]
            cur_rm.last_in_memory_prompt = self._last_in_memory_prompt
            cur_rm.hf_tokenizer = self.hf_tokenizer
            cur_rm.audio_encoder = self.audio_encoder
            cur_rm.last_used_at = time.time()

        vision_paths = (
            list(profile.vision_model_paths)
            if profile.vision_model_paths
            else ([profile.vision_model_path] if profile.vision_model_path else [])
        )

        # Resident fast path: model is already loaded in RAM
        if profile.model_name in self._resident_models and not self._external_model:
            rm = self._resident_models[profile.model_name]
            self._resident_models.move_to_end(profile.model_name)
            rm.last_used_at = time.time()
            self._apply_profile_metadata(profile)
            self.model = rm.model
            self.hf_tokenizer = rm.hf_tokenizer
            if self.hf_tokenizer is not None:
                self.chat_template = resolve_chat_template(
                    profile.chat_template,
                    self._model_hint,
                    has_hf_tokenizer=True,
                )
            self.audio_encoder = rm.audio_encoder
            self._last_in_memory_prompt = rm.last_in_memory_prompt
            self.active_model_name = profile.model_name

            eff_vision_mode = self._resolve_effective_vision_mode(
                profile, post_load=True
            )
            self._active_vision_mode = eff_vision_mode
            self._resolved_vision_modes[profile.model_name] = eff_vision_mode
            self._attach_vision_pool_sync(profile, eff_vision_mode=eff_vision_mode)
            logger.info(
                "Model ready (resident): id=%s domain=%d resident_count=%d vision=%s",
                profile.model_name,
                rm.base_domain_id,
                len(self._resident_models),
                (
                    f"{eff_vision_mode}({len(vision_paths)})"
                    if self.has_vision
                    else "off"
                ),
            )
            return

        if not self._external_model:
            self.model = None
            if not self._external_hf_tokenizer:
                self.hf_tokenizer = None
            if not self._external_audio:
                self.audio_encoder = None

        self._apply_profile_metadata(profile)

        if self.hf_tokenizer is None and profile.tokenizer:
            if self.config.offline:
                enable_hf_offline_env()
            from transformers import AutoTokenizer

            self.hf_tokenizer = AutoTokenizer.from_pretrained(
                profile.tokenizer,
                trust_remote_code=bool(
                    self._cli_trust_remote_code or profile.trust_remote_code
                ),
                local_files_only=self.config.offline,
            )
            self.chat_template = resolve_chat_template(
                profile.chat_template,
                self._model_hint,
                has_hf_tokenizer=True,
            )

        target_pool_key = self._vision_pool_key_for_profile(profile)
        if not self._external_model:
            self._make_room_for_profile_sync(profile, target_pool_key=target_pool_key)

        raw_vis_mode = (profile.vision_mode or "auto").strip().lower()
        explicit_exclusive = raw_vis_mode in ("exclusive", "separate", "offload")
        # On RK3588/RK3576, running RKNN vision or audio encoders alongside RKLLM requires
        # base_domain_id >= 1 so RKNN and RKLLM do not share NPU domain 0.
        # In explicit exclusive vision mode, RKNN vision is never resident alongside RKLLM.
        will_have_rknn = (
            (
                not explicit_exclusive
                and (
                    (self._external_vision and self.vision_encoder is not None)
                    or bool(vision_paths)
                )
            )
            or (self._external_audio and self.audio_encoder is not None)
            or bool(profile.audio_model_path)
        )

        chosen_domain_id = (
            int(profile.base_domain_id)
            if profile.base_domain_id is not None
            else (1 if will_have_rknn else 0)
        )
        if self.model is None:
            before_avail = self._read_available_memory_mb()
            while True:
                chosen_domain_id = self._allocate_domain_id_sync(
                    profile, will_have_rknn=will_have_rknn
                )
                try:
                    self._init_rkllm_handle_sync(
                        profile,
                        will_have_rknn=will_have_rknn,
                        domain_id=chosen_domain_id,
                    )
                    break
                except RuntimeError as exc:
                    if "rkllm_init failed" not in str(exc):
                        raise
                    self._evict_chromium_for_memory()
                    if self._evict_one_vision_encoder_sync():
                        continue
                    if self._evict_one_lru_model_sync(
                        exclude=profile.model_name, allow_pinned=False
                    ):
                        continue
                    if self._evict_one_lru_model_sync(
                        exclude=profile.model_name, allow_pinned=True
                    ):
                        continue
                    raise
            after_avail = self._read_available_memory_mb()
            if before_avail is not None and after_avail is not None:
                delta = before_avail - after_avail
                if delta > 64:
                    self._measured_model_mem_mb[profile.model_name] = delta

        self.active_model_name = profile.model_name
        eff_vision_mode = self._resolve_effective_vision_mode(profile, post_load=True)
        self._active_vision_mode = eff_vision_mode
        self._resolved_vision_modes[profile.model_name] = eff_vision_mode
        self._attach_vision_pool_sync(profile, eff_vision_mode=eff_vision_mode)

        if self.audio_encoder is None and profile.audio_model_path:
            self.audio_encoder = RKNNAudioEncoder(
                profile.audio_model_path,
                core_num=profile.audio_core_num,
                keep_loaded=profile.audio_keep_loaded,
                rknn_lib=self._rknn_lib,
            )
        if (
            self.audio_encoder is not None
            and not self._external_audio
            and profile.audio_keep_loaded
        ):
            self.audio_encoder.load()

        if self.model is not None and not self._external_model:
            self._resident_models[profile.model_name] = _ResidentModel(
                model_name=profile.model_name,
                model=self.model,
                base_domain_id=chosen_domain_id,
                hf_tokenizer=self.hf_tokenizer,
                audio_encoder=self.audio_encoder,
                last_in_memory_prompt=None,
                estimated_mem_mb=self._estimate_rkllm_mem_mb(profile),
            )
            self._resident_models.move_to_end(profile.model_name)

        self._prune_unused_vision_pools_sync(keep_key=target_pool_key)
        self._last_in_memory_prompt = None
        logger.info(
            "Model ready: id=%s domain=%d template=%s max_ctx=%d prefix_cache=%s checkpoint=%s "
            "auto_disk_cache=%s thinking=%s "
            "sampling=(temp=%.2f top_k=%d top_p=%.2f rep=%.2f freq=%.2f pres=%.2f) vision=%s resident=%d",
            profile.model_name,
            chosen_domain_id,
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
            (
                f"{eff_vision_mode}({len(vision_paths)})"
                if self.has_vision
                else "off"
            ),
            len(self._resident_models),
        )

    def _sweep_stale_radio_files(self) -> int:
        """Remove rendered radio files left behind by prior server runs."""
        if not self.config.persist_jobs or not self._radio_jobs_dir.is_dir():
            return 0
        with self._radio_jobs_lock:
            active_paths = {
                Path(str(j["audio_path"])).resolve()
                for j in self._radio_jobs.values()
                if j.get("audio_path")
            }
        removed = 0
        try:
            entries = list(self._radio_jobs_dir.iterdir())
        except OSError:
            return 0
        for entry in entries:
            try:
                if not entry.is_symlink() and entry.resolve() in active_paths:
                    continue
                if entry.is_dir() and not entry.is_symlink():
                    continue
                entry.unlink(missing_ok=True)
                removed += 1
            except OSError:
                pass
        if removed:
            logger.info("Swept %d stale radio audio file(s) on startup.", removed)
        return removed

    def start(self) -> None:
        if self._started:
            return
        self._sweep_stale_radio_files()
        self._load_profile_sync(self.model_profiles[self.active_model_name])
        self._started = True

    def stop(self) -> None:
        self._executor.shutdown(wait=True)
        self._unload_all_sync()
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
            self._preencoded_batch_images.clear()
            self._preencoded_batch_errors.clear()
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
        if self.vision_pool is not None:
            return self.vision_pool.encode_raw_images(
                raw_images,
                image_start=self.image_start,
                image_end=self.image_end,
                image_content=self.image_content,
            )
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

    async def _encode_queued_waiters_in_vision_phase(
        self, loop: asyncio.AbstractEventLoop
    ) -> None:
        max_bytes = max(0, int(self.config.vision_batch_max_mb)) * 1024 * 1024
        total_bytes = sum(
            len(w.encoded_batch.embed_bytes)
            for w in self._waiters
            if w.encoded_batch is not None
        )
        for w in list(self._waiters):
            if (
                w.cancelled
                or not w.raw_images
                or w.encoded_batch is not None
                or w.vision_error is not None
            ):
                continue
            if max_bytes > 0 and total_bytes >= max_bytes:
                break
            try:
                w.encoded_batch = await loop.run_in_executor(
                    self._executor, self.encode_raw_images, w.raw_images
                )
                total_bytes += len(w.encoded_batch.embed_bytes)
            except Exception as exc:
                w.vision_error = exc

    async def _prepare_vision_batch_if_exclusive(
        self,
        raw_images: list[bytes],
        *,
        batch_id: str | None = None,
        item_id: str | None = None,
    ) -> MultiModalImageBatch | None:
        """In exclusive vision mode, unload LLM, encode all queued vision tasks, unload RKNN, restore LLM."""
        if not raw_images:
            return None

        active_profile = self.model_profiles.get(self.active_model_name)
        if (
            active_profile is not None
            and self._profile_has_vision(self.active_model_name)
            and (active_profile.vision_mode or "auto").strip().lower() == "auto"
        ):
            pool_loaded = (
                self.vision_pool is not None and bool(self.vision_pool.loaded_paths)
            )
            if not pool_loaded:
                vis_need = self._estimate_min_vision_mem_mb(active_profile)
                if not self._has_memory_headroom(vis_need):
                    loop = asyncio.get_running_loop()

                    def _reclaim_for_vision() -> None:
                        self._evict_chromium_for_memory()
                        for allow_pinned in (False, True):
                            while not self._has_memory_headroom(vis_need):
                                if not self._evict_one_lru_model_sync(
                                    exclude=self.active_model_name,
                                    allow_pinned=allow_pinned,
                                ):
                                    break

                    await loop.run_in_executor(self._executor, _reclaim_for_vision)
            eff_mode = self._resolve_effective_vision_mode(
                active_profile, post_load=True
            )
            self._active_vision_mode = eff_mode
            self._resolved_vision_modes[active_profile.model_name] = eff_mode

        if not self.is_exclusive_vision:
            return None

        holder = self._slot_holder
        if holder is not None:
            if holder.vision_error is not None:
                raise holder.vision_error
            if holder.encoded_batch is not None:
                return holder.encoded_batch

        if batch_id is not None and item_id is not None:
            key = (batch_id, item_id)
            if key in self._preencoded_batch_errors:
                raise self._preencoded_batch_errors.pop(key)
            if key in self._preencoded_batch_images:
                return self._preencoded_batch_images.pop(key)

        profile = self.model_profiles[self.active_model_name]
        loop = asyncio.get_running_loop()
        logger.info(
            "Entering exclusive vision phase for model '%s' (queued_waiters=%d)",
            self.active_model_name,
            len(self._waiters),
        )
        await loop.run_in_executor(self._executor, self._unload_llm_for_vision_sync)
        try:
            primary_batch = await loop.run_in_executor(
                self._executor, self.encode_raw_images, raw_images
            )
            await self._encode_queued_waiters_in_vision_phase(loop)

            if self.batch_manager is not None:
                max_bytes = max(0, int(self.config.vision_batch_max_mb)) * 1024 * 1024
                total_bytes = sum(
                    len(b.embed_bytes) for b in self._preencoded_batch_images.values()
                )
                for (
                    q_bid,
                    q_iid,
                    q_preset,
                    q_meta,
                ) in self.batch_manager.list_queued_items():
                    if max_bytes > 0 and total_bytes >= max_bytes:
                        break
                    q_key = (q_bid, q_iid)
                    if (
                        q_key in self._preencoded_batch_images
                        or q_key in self._preencoded_batch_errors
                    ):
                        continue
                    if q_preset not in ("describe_images", "extract_table", "custom"):
                        continue
                    try:
                        q_path, _ = self.batch_manager.get_item_input_path(q_bid, q_iid)
                        q_bytes = await asyncio.to_thread(q_path.read_bytes)
                    except Exception:
                        continue
                    q_fname = str(q_meta.get("filename") or q_iid)
                    q_mime = str(q_meta.get("mime_type") or "")
                    if q_preset != "describe_images" and not is_supported_raster_image(
                        q_bytes, filename=q_fname, mime_type=q_mime
                    ):
                        continue
                    if len(q_bytes) > 25 * 1024 * 1024:
                        self._preencoded_batch_errors[q_key] = BatchError(
                            "Image exceeds maximum allowed size (25 MiB) for vision batching.",
                            status_code=413,
                        )
                        continue
                    if not is_supported_raster_image(
                        q_bytes, filename=q_fname, mime_type=q_mime
                    ):
                        self._preencoded_batch_errors[q_key] = BatchError(
                            f"Unsupported or blocked image file '{q_fname}' (only raster images are accepted; SVG and non-images are blocked).",
                            status_code=415,
                        )
                        continue
                    try:
                        q_batch = await loop.run_in_executor(
                            self._executor, self.encode_raw_images, [q_bytes]
                        )
                        self._preencoded_batch_images[q_key] = q_batch
                        total_bytes += len(q_batch.embed_bytes)
                    except Exception as exc:
                        self._preencoded_batch_errors[q_key] = exc
                    await self._encode_queued_waiters_in_vision_phase(loop)

            await self._encode_queued_waiters_in_vision_phase(loop)
            return primary_batch
        finally:
            await loop.run_in_executor(
                self._executor, self._restore_llm_after_vision_sync, profile
            )
            logger.info(
                "Exited exclusive vision phase; restored LLM '%s' (preencoded_batch_items=%d)",
                self.active_model_name,
                len(self._preencoded_batch_images),
            )

    def _grant_next_waiter(self) -> None:
        while self._waiters and self._waiters[0].cancelled:
            self._waiters.popleft()
        selected: _QueueWaiter | None = None
        for w in self._waiters:
            if not w.cancelled and w.priority:
                selected = w
                break
        if selected is not None:
            self._waiters.remove(selected)
        elif self._waiters:
            selected = self._waiters.popleft()
        if selected is not None:
            selected.granted = True
            self._slot_holder = selected
            selected.event.set()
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
        raw_images: list[bytes] | None = None,
        priority: bool = False,
    ) -> AsyncIterator[None]:
        wid = waiter_id or f"slot_{uuid.uuid4().hex[:16]}"
        waiter = _QueueWaiter(
            waiter_id=wid,
            kind=kind,
            model=model or self.active_model_name,
            is_async=is_async,
            enqueued_at=time.perf_counter(),
            event=asyncio.Event(),
            priority=bool(priority),
            raw_images=list(raw_images) if raw_images else None,
        )
        if self._slot_holder is None and not self._waiters:
            waiter.granted = True
            waiter.event.set()
            self._slot_holder = waiter
            self._notify_queue_change()
        else:
            if (
                not is_async
                and kind in ("chat", "completion")
                and len(self._waiters) >= 32
            ):
                raise HTTPException(
                    status_code=429,
                    detail="Too many queued synchronous requests; retry shortly or use async jobs.",
                )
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
                if self.active_model_name in self._resident_models:
                    self._resident_models[
                        self.active_model_name
                    ].last_in_memory_prompt = None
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
        preencoded_image: MultiModalImageBatch | None = None,
        multimodal_audio: MultimodalAudioPayload | None = None,
        prompt_cache_key: str | None = None,
    ) -> tuple[asyncio.Queue[tuple[str, Any]], asyncio.Future[GenerationStats]]:
        assert self.model is not None
        model = self.model
        loop = asyncio.get_running_loop()
        event_queue: asyncio.Queue[tuple[str, Any]] = asyncio.Queue()
        multimodal_active = (
            bool(raw_images)
            or (preencoded_image is not None)
            or (multimodal_audio is not None)
        )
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
                    preencoded_image
                    if preencoded_image is not None
                    else (self.encode_raw_images(raw_images) if raw_images else None)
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
                    multimodal_audio=multimodal_audio,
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
        "max_thinking_tokens",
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
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        line = json.dumps(record, ensure_ascii=False) + "\n"
        fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
        with os.fdopen(fd, "a", encoding="utf-8") as fh:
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
    """Apply configurable CORS scoped to OpenAI API and /health endpoints (explicit origins
    also cover other /v1/* API routes), never to WebUI HTML/static files or /vendor/* assets."""

    def __init__(
        self,
        app,
        *,
        allow_origins: list[str] | None = None,
        allow_credentials: bool = False,
        allow_methods: list[str] | None = None,
        allow_headers: list[str] | None = None,
        max_age: int = 600,
    ):
        self._app = app
        origins = normalize_cors_origins(allow_origins)
        validate_cors_settings(origins, allow_credentials=bool(allow_credentials))
        self._explicit_mode = (
            origins is not None and len(origins) > 0 and "*" not in origins
        )
        if origins is not None and len(origins) == 0:
            self._cors = None
            return
        eff_origins = ["*"] if origins is None else origins
        eff_methods = (
            normalize_cors_methods(allow_methods)
            or (
                ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
                if self._explicit_mode
                else ["*"]
            )
        )
        eff_headers = normalize_cors_headers(allow_headers) or ["*"]
        self._cors = CORSMiddleware(
            app,
            allow_origins=eff_origins,
            allow_credentials=bool(allow_credentials),
            allow_methods=eff_methods,
            allow_headers=eff_headers,
            max_age=max(0, int(max_age)),
        )

    @staticmethod
    def _allows_wildcard_cors(path: str) -> bool:
        if path in (
            "/health",
            "/v1/chat/completions",
            "/v1/completions",
            "/v1/models",
        ):
            return True
        if path.startswith("/v1/models/") and path != "/v1/models/select":
            return True
        return False

    def _allows_cors(self, path: str) -> bool:
        if self._cors is None:
            return False
        if self._explicit_mode:
            return path == "/health" or path.startswith("/v1/")
        return self._allows_wildcard_cors(path)

    async def __call__(self, scope, receive, send):
        if scope.get("type") == "http" and self._allows_cors(
            scope.get("path", "")
        ):
            await self._cors(scope, receive, send)
            return
        await self._app(scope, receive, send)


def _wrap_untrusted_batch_text(tag: str, content: str, *, source: str = "") -> str:
    safe_source = (
        source.replace("&", "&amp;")
        .replace('"', "&quot;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace("\r", "")
        .replace("\n", "")
    )
    sanitized = sanitize_untrusted_text(content)
    escaped = re.sub(
        rf"<\s*(/?)\s*{re.escape(tag)}\b([^>]*)>",
        rf"&lt;\1{tag}\2&gt;",
        sanitized,
        flags=re.IGNORECASE,
    )
    return f'<{tag} source="{safe_source}">\n{escaped}\n</{tag}>'


async def _read_bounded_request_body(request: Request, max_bytes: int) -> bytes:
    """Read an HTTP request body with upfront Content-Length check and streaming cap."""
    cl_raw = (request.headers.get("content-length") or "").strip()
    if cl_raw:
        try:
            if int(cl_raw) > max_bytes:
                raise HTTPException(
                    status_code=413,
                    detail=f"Request payload exceeds maximum allowed size ({max_bytes} bytes).",
                )
        except ValueError:
            pass
    buf = bytearray()
    async for chunk in request.stream():
        if not chunk:
            continue
        buf.extend(chunk)
        if len(buf) > max_bytes:
            raise HTTPException(
                status_code=413,
                detail=f"Request payload exceeds maximum allowed size ({max_bytes} bytes).",
            )
    return bytes(buf)


def _parse_multipart_form(
    body: bytes, content_type: str
) -> tuple[dict[str, str], dict[str, tuple[str, str, bytes]], dict[str, list[str]]]:
    """Parse multipart/form-data using Python stdlib without requiring python-multipart."""
    raw_msg = (
        f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode("latin-1")
        + body
    )
    msg = BytesParser(policy=email_default_policy).parsebytes(raw_msg)
    if not msg.is_multipart():
        raise ValueError("Request body is not valid multipart/form-data.")
    fields: dict[str, str] = {}
    multi_fields: dict[str, list[str]] = {}
    files: dict[str, tuple[str, str, bytes]] = {}
    for part in msg.iter_parts():
        name = part.get_param("name", header="content-disposition")
        if not name:
            continue
        filename = part.get_param("filename", header="content-disposition")
        payload = part.get_payload(decode=True)
        if payload is None:
            payload = b""
        if filename is not None:
            ctype = part.get_content_type() or "application/octet-stream"
            files[str(name)] = (str(filename), str(ctype), payload)
        else:
            charset = part.get_content_charset() or "utf-8"
            val = payload.decode(charset, errors="replace")
            key = str(name)
            fields[key] = val
            multi_fields.setdefault(key, []).append(val)
    return fields, files, multi_fields


def create_app(
    engine: RKLLMServerEngine,
    *,
    web_fetcher=safe_web_fetch,
    web_searcher=safe_web_search,
    pdf_extractor=safe_pdf_extract,
    pyodide_cache: PyodideAssetCache | None = None,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        engine.start()
        await engine.start_asr()
        await engine.start_tts()
        await engine.preload_configured_models()
        engine.start_batch_worker()
        configure_warm_web_browser(
            enabled=(
                engine.config.enable_web_fetch
                and engine.config.web_fetch_backend != "http"
                and find_playwright_fetch_binary() is not None
            ),
            idle_timeout_s=engine.config.chromium_idle_timeout_s,
        )
        try:
            yield
        finally:
            await engine.shutdown_batches()
            await engine.shutdown_jobs()
            await engine.shutdown_radio_jobs()
            engine.stop()
            engine.chromium_sandbox.shutdown()
            shutdown_warm_web_browser()

    app = FastAPI(
        title="RKLLM OpenAI-Compatible Server",
        version="2.0.0",
        lifespan=lifespan,
    )
    app.state.engine = engine
    harness_token = secrets.token_urlsafe(32)
    app.state.harness_token = harness_token

    _LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1", "[::1]"})

    def _is_loopback_host(host_header: str) -> bool:
        h = host_header.strip().lower()
        if h.startswith("["):
            end = h.find("]")
            bare = h[: end + 1] if end != -1 else h
        else:
            bare = h.rsplit(":", 1)[0]
        return bare in _LOOPBACK_HOSTS

    def _normalize_ip(
        raw_ip: str,
    ) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
        bare = raw_ip.strip().split("%", 1)[0]
        if not bare:
            return None
        try:
            addr = ipaddress.ip_address(bare)
        except ValueError:
            return None
        if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
            return addr.ipv4_mapped
        return addr

    def _is_trusted_proxy(client_host: str | None) -> bool:
        if not client_host:
            return False
        proxies = getattr(engine.config, "trusted_proxies", None) or []
        if not proxies:
            return False
        host_str = client_host.strip()
        if not host_str:
            return False
        client_ip = _normalize_ip(host_str)
        for entry in proxies:
            cand = str(entry).strip()
            if not cand:
                continue
            if cand.lower() == "localhost":
                if host_str.lower() == "localhost" or (
                    client_ip is not None and client_ip.is_loopback
                ):
                    return True
                continue
            if client_ip is None:
                if host_str.lower() == cand.lower():
                    return True
                continue
            try:
                if "/" in cand:
                    if client_ip in ipaddress.ip_network(cand, strict=False):
                        return True
                else:
                    cand_ip = _normalize_ip(cand)
                    if cand_ip is not None and client_ip == cand_ip:
                        return True
            except ValueError:
                continue
        return False

    class _PayloadTooLarge(Exception):
        def __init__(self, max_bytes: int):
            super().__init__(
                f"Request payload exceeds maximum allowed size ({max_bytes} bytes)."
            )
            self.max_bytes = max_bytes

    def _json_body_limit_for_path(path: str, method: str) -> int | None:
        if method not in ("POST", "PUT", "PATCH"):
            return None
        if path.startswith("/v1/chat/") or path in (
            "/v1/completions",
            "/v1/tools/pdf",
            "/v1/prompt_cache/save",
        ):
            return 32 * 1024 * 1024
        if (
            path == "/v1/bookmarks"
            or path.startswith("/v1/bookmarks/")
            or path == "/v1/shortcuts"
            or path.startswith("/v1/shortcuts/")
            or path.startswith("/v1/audio/radio")
            or path
            in (
                "/v1/models/select",
                "/v1/tools/search",
                "/v1/tools/fetch",
                "/v1/tools/render-pdf",
                "/v1/tools/check-finnish",
                "/v1/kv_cache/clear",
                "/v1/prompt_cache/clear",
                "/v1/audio/stream/ticket",
                "/v1/audio/speech",
            )
        ):
            return 1024 * 1024
        return None

    class _SecurityMiddleware:
        """Enforce loopback DNS rebinding across all HTTP/WS routes, JSON body limits, and security headers."""

        def __init__(self, inner_app):
            self._app = inner_app

        @staticmethod
        def _header_value(headers_list: list[tuple[bytes, bytes]], name: bytes) -> str:
            for k, v in headers_list:
                if k.lower() == name:
                    return v.decode("latin-1").strip()
            return ""

        async def __call__(self, scope, receive, send):
            stype = scope.get("type")
            if stype not in ("http", "websocket"):
                await self._app(scope, receive, send)
                return

            raw_headers = list(scope.get("headers") or [])
            client = scope.get("client")
            client_host = (
                client[0] if isinstance(client, (tuple, list)) and client else None
            )
            bind_host = (getattr(engine.config, "bind_host", "") or "").strip().lower()
            raw_host = self._header_value(raw_headers, b"host").split(",", 1)[0].strip()

            if (
                bind_host in _LOOPBACK_HOSTS
                and raw_host
                and not _is_trusted_proxy(client_host)
                and not _is_loopback_host(raw_host)
            ):
                if stype == "websocket":
                    await send({"type": "websocket.close", "code": 1008})
                    return
                resp = _openai_error(
                    403,
                    "Blocked non-loopback Host header on loopback-bound server (DNS rebinding protection).",
                )
                await resp(scope, receive, send)
                return

            if stype == "websocket":
                await self._app(scope, receive, send)
                return

            method = str(scope.get("method") or "GET").upper()
            path = str(scope.get("path") or "")
            max_json_bytes = _json_body_limit_for_path(path, method)
            ctype = self._header_value(raw_headers, b"content-type").lower()
            if max_json_bytes is not None and not ctype.startswith(
                "multipart/form-data"
            ):
                cl_raw = self._header_value(raw_headers, b"content-length")
                if cl_raw:
                    try:
                        if int(cl_raw) > max_json_bytes:
                            resp = _openai_error(
                                413,
                                f"Request payload exceeds maximum allowed size ({max_json_bytes} bytes).",
                            )
                            await resp(scope, receive, send)
                            return
                    except ValueError:
                        pass

                total_read = 0
                orig_receive = receive

                async def bounded_receive():
                    nonlocal total_read
                    msg = await orig_receive()
                    if msg.get("type") == "http.request":
                        chunk = msg.get("body") or b""
                        total_read += len(chunk)
                        if total_read > max_json_bytes:
                            raise _PayloadTooLarge(max_json_bytes)
                    return msg

                receive = bounded_receive

            is_https = scope.get("scheme") == "https" or (
                _is_trusted_proxy(client_host)
                and self._header_value(raw_headers, b"x-forwarded-proto")
                .split(",", 1)[0]
                .strip()
                .lower()
                == "https"
            )
            response_started = False

            async def send_with_headers(message):
                nonlocal response_started
                if message["type"] == "http.response.start":
                    response_started = True
                    hdrs = list(message.get("headers") or [])
                    present = {k.lower() for k, _ in hdrs}
                    if b"x-content-type-options" not in present:
                        hdrs.append((b"x-content-type-options", b"nosniff"))
                    if b"referrer-policy" not in present:
                        hdrs.append((b"referrer-policy", b"no-referrer"))
                    if is_https and b"strict-transport-security" not in present:
                        hdrs.append((b"strict-transport-security", b"max-age=31536000"))
                    message = {**message, "headers": hdrs}
                await send(message)

            try:
                await self._app(scope, receive, send_with_headers)
            except _PayloadTooLarge as exc:
                if response_started:
                    raise
                resp = _openai_error(413, str(exc))
                await resp(scope, receive, send_with_headers)

    app.add_middleware(
        _ScopedCORSMiddleware,
        allow_origins=engine.config.cors_origins,
        allow_credentials=engine.config.cors_allow_credentials,
        allow_methods=engine.config.cors_allow_methods,
        allow_headers=engine.config.cors_allow_headers,
        max_age=engine.config.cors_max_age,
    )
    app.add_middleware(_SecurityMiddleware)

    @app.exception_handler(HTTPException)
    async def _http_exc_handler(_request: Request, exc: HTTPException):
        return _openai_error(exc.status_code, str(exc.detail))

    def _has_valid_api_key(authorization: str | None) -> bool:
        expected = engine.config.api_key
        if not expected:
            return True
        if not authorization or not authorization.startswith("Bearer "):
            return False
        token = authorization[len("Bearer ") :].strip()
        return hmac.compare_digest(token, expected)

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

    _norm_cfg_origins = normalize_cors_origins(getattr(engine.config, "cors_origins", None))
    _explicit_cors_origins: frozenset[str] = (
        frozenset(_norm_cfg_origins)
        if (_norm_cfg_origins is not None and len(_norm_cfg_origins) > 0 and "*" not in _norm_cfg_origins)
        else frozenset()
    )

    def _check_origin_and_host(
        headers,
        *,
        request_scheme: str = "",
        client_host: str | None = None,
    ) -> str | None:
        """Validate Host (loopback DNS rebinding), Sec-Fetch-Site, and Origin. Returns error detail or None."""
        trusted = _is_trusted_proxy(client_host)
        raw_host = (headers.get("host") or "").strip().split(",", 1)[0].strip()
        raw_xfh = (
            (headers.get("x-forwarded-host") or "").strip().split(",", 1)[0].strip()
            if trusted
            else ""
        )
        bind_host = (getattr(engine.config, "bind_host", "") or "").strip().lower()
        if (
            bind_host in _LOOPBACK_HOSTS
            and raw_host
            and not trusted
            and not _is_loopback_host(raw_host)
        ):
            return "Blocked non-loopback Host header on loopback-bound server (DNS rebinding protection)."

        origin = (headers.get("origin") or "").strip()
        if _explicit_cors_origins and origin and origin.lower() != "null":
            parsed_cors_origin = urlparse(origin)
            cors_scheme = parsed_cors_origin.scheme.lower()
            if cors_scheme in ("http", "https") and parsed_cors_origin.netloc:
                norm_cors_origin = (
                    f"{cors_scheme}://{_normalize_netloc(parsed_cors_origin.netloc, cors_scheme)}"
                )
                if norm_cors_origin in _explicit_cors_origins:
                    return None

        sec_fetch_site = (headers.get("sec-fetch-site") or "").strip().lower()
        if sec_fetch_site in ("cross-site", "same-site"):
            return "Cross-origin browser requests are not allowed for this endpoint."

        if not origin:
            return None
        if origin.lower() == "null":
            return "Null-origin requests are not allowed for this endpoint."
        parsed_origin = urlparse(origin)
        if parsed_origin.scheme not in ("http", "https"):
            return "Cross-origin browser requests are not allowed for this endpoint."
        xfp = (
            (headers.get("x-forwarded-proto") or "")
            .strip()
            .split(",", 1)[0]
            .strip()
            .lower()
            if trusted
            else ""
        )
        if xfp in ("http", "https"):
            if parsed_origin.scheme != xfp:
                return "Origin scheme does not match forwarded request scheme."
        elif request_scheme in ("http", "https"):
            if parsed_origin.scheme != request_scheme:
                return "Origin scheme does not match request scheme."
        origin_host = _normalize_netloc(parsed_origin.netloc, parsed_origin.scheme)
        allowed_hosts: set[str] = set()
        for raw in (raw_host, raw_xfh):
            if raw:
                allowed_hosts.add(_normalize_netloc(raw, parsed_origin.scheme))
                allowed_hosts.add(raw.lower())
        if not origin_host or origin_host not in allowed_hosts:
            return "Cross-origin browser requests are not allowed for this endpoint."
        return None

    async def verify_same_origin(request: Request):
        client_host = request.client.host if request.client else None
        err = _check_origin_and_host(
            request.headers,
            request_scheme=request.url.scheme,
            client_host=client_host,
        )
        if err:
            raise HTTPException(status_code=403, detail=err)

    pdf_extract_sem = asyncio.Semaphore(2)
    audio_stream_ws_sem = asyncio.Semaphore(4)
    ws_tickets: dict[str, float] = {}
    ws_tickets_lock = threading.Lock()

    def _require_harness_token(x_rkllm_harness_token: str | None) -> None:
        token = (x_rkllm_harness_token or "").strip()
        if not token or not hmac.compare_digest(token, harness_token):
            raise HTTPException(
                status_code=401,
                detail="Missing or invalid WebUI harness token. Reload the page if the server was restarted.",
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
        _require_harness_token(x_rkllm_harness_token)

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

    docs_available = (
        webui_root is not None
        and (webui_root / "vendor" / "docs" / "docs-parser.js").is_file()
    )
    if (
        resolved_pyodide_cache is not None
        and engine.chromium_sandbox.pyodide_cache_dir is None
    ):
        engine.chromium_sandbox.pyodide_cache_dir = resolved_pyodide_cache.cache_dir
    if webui_root is not None and engine.chromium_sandbox.webui_dir is None:
        engine.chromium_sandbox.webui_dir = webui_root

    def _health_payload() -> dict[str, Any]:
        cache_summary = engine.prompt_cache_manager.stats_summary(include_paths=False)
        cache_summary["auto_save"] = engine._inline_auto_prompt_cache_enabled()
        cache_summary["static_configured"] = bool(engine.config.prompt_cache_path)
        batches_summary = (
            dict(engine.batch_manager.stats_summary())
            if engine.batch_manager is not None
            else None
        )
        if batches_summary is not None:
            batches_summary.pop("dir", None)
        meta_backend, meta_formats = writable_image_metadata_formats()
        vision_loaded_count = (
            len(engine.vision_pool.loaded_paths)
            if engine.vision_pool is not None
            else (
                1
                if engine.vision_encoder is not None and engine.vision_encoder.is_loaded
                else 0
            )
        )
        return {
            "status": "ok",
            "model": engine.active_model_name,
            "models": list(engine.model_profiles.keys()),
            "models_info": engine.models_info(),
            "resident_models": engine.resident_model_names(),
            "memory_reserve_mb": engine.config.memory_reserve_mb,
            "switching_to": engine.switching_to,
            "busy": engine.busy,
            "queued": engine.queued,
            "queue": engine.get_queue_snapshot(),
            "async_jobs": True,
            "batches": batches_summary,
            "image_metadata": {
                "backend": meta_backend,
                "writable_formats": meta_formats,
            },
            "max_context_len": engine.config.max_context_len,
            "chat_template": engine.chat_template,
            "prefix_cache": engine.config.prefix_cache,
            "checkpoint": engine.config.checkpoint,
            "prompt_cache": cache_summary,
            "webui": webui_root is not None,
            "webui_title": ((engine.config.webui_title or "").strip() or "RKLLM Chat"),
            "api_key_required": bool(engine.config.api_key),
            "offline": engine.config.offline,
            "web_fetch": engine.config.enable_web_fetch,
            "web_fetch_backend": engine.config.web_fetch_backend,
            "web_fetch_browser": bool(
                engine.config.enable_web_fetch
                and engine.config.web_fetch_backend != "http"
                and find_playwright_fetch_binary() is not None
            ),
            "web_search": bool(
                engine.config.enable_web_search and not engine.config.offline
            ),
            "web_search_backend": resolve_web_search_backend(
                engine.config.web_search_backend,
                searxng_url=engine.config.web_search_searxng_url,
                brave_api_key=engine.config.web_search_brave_api_key,
                browser_available=bool(
                    engine.config.enable_web_fetch
                    and engine.config.web_fetch_backend != "http"
                    and find_playwright_fetch_binary() is not None
                ),
            ),
            "web_search_services": list_available_web_search_services(
                backend=engine.config.web_search_backend,
                searxng_url=engine.config.web_search_searxng_url,
                brave_api_key=engine.config.web_search_brave_api_key,
                browser_available=bool(
                    engine.config.enable_web_fetch
                    and engine.config.web_fetch_backend != "http"
                    and find_playwright_fetch_binary() is not None
                ),
                browser_engines=engine.config.web_search_browser_engines,
            ),
            "web_search_region": engine.config.web_search_region or "",
            "bookmarks": True,
            "bookmarks_count": engine.bookmark_store.count(),
            "shortcuts": True,
            "shortcuts_count": engine.shortcut_store.count(),
            "pdf_extract": engine.config.enable_pdf_extract,
            "pyodide": resolved_pyodide_cache is not None,
            "pyodide_cache_mode": (
                resolved_pyodide_cache.mode
                if resolved_pyodide_cache is not None
                else "disabled"
            ),
            "server_pyodide": engine.server_pyodide_available,
            "docs": docs_available,
            "server_docs": True,
            "vision": engine.has_vision,
            "vision_mode": engine.active_vision_mode,
            "vision_loaded_count": vision_loaded_count,
            "audio": engine.has_audio,
            "asr": engine.has_asr,
            "asr_backend": engine.effective_asr_backend_name,
            "asr_model": engine.asr_model_name,
            "asr_stream": engine.asr_stream_available,
            "tts": engine.has_tts,
            "tts_backend": engine.effective_tts_backend_name,
            "tts_languages": (
                engine.phonon_tts.configured_languages
                if engine.has_tts and engine.phonon_tts is not None
                else []
            ),
            "tts_voices": (
                engine.phonon_tts.list_voices()
                if engine.has_tts and engine.phonon_tts is not None
                else []
            ),
            "radio": engine.has_tts,
            "voikko": engine.has_voikko,
            "stats": engine.get_stats_snapshot(),
        }

    @app.get("/health")
    async def health(authorization: str | None = Header(default=None)):
        if engine.config.api_key and not _has_valid_api_key(authorization):
            return {
                "status": "ok",
                "api_key_required": True,
                "webui": webui_root is not None,
                "webui_title": (
                    (engine.config.webui_title or "").strip() or "RKLLM Chat"
                ),
            }
        return _health_payload()

    @app.get("/v1/models", dependencies=[Depends(verify_auth)])
    async def list_models():
        data = [
            {
                "id": mid,
                "object": "model",
                "created": engine.config.created,
                "owned_by": "rkllm",
                "active": mid == engine.active_model_name,
                "resident": mid in engine._resident_models
                or (mid == engine.active_model_name and engine.model is not None),
                "interactive": bool(prof.interactive),
                "vision": engine._profile_has_vision(mid),
                "vision_mode": (
                    engine._vision_mode_for_profile(prof)
                    if engine._profile_has_vision(mid)
                    else None
                ),
                "vision_models_count": (
                    len(prof.vision_model_paths)
                    or (1 if engine._profile_has_vision(mid) else 0)
                ),
                "audio": bool(prof.audio_model_path),
                "asr": bool(prof.audio_model_path) or is_qwen3_asr_model(mid),
            }
            for mid, prof in engine.model_profiles.items()
        ]
        if (
            engine.effective_asr_backend_name == "parakeet"
            and engine.parakeet_asr is not None
            and not any(m["id"] == engine.parakeet_asr.model_label for m in data)
        ):
            data.append(
                {
                    "id": engine.parakeet_asr.model_label,
                    "object": "model",
                    "created": engine.config.created,
                    "owned_by": "local",
                    "active": True,
                    "interactive": False,
                    "vision": False,
                    "audio": True,
                    "asr": True,
                }
            )
        return {"object": "list", "data": data}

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
        except Exception:
            logger.exception("Failed to switch to model '%s'", target)
            return _openai_error(500, f"Failed to load model '{target}'.")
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
            "resident": model_id in engine._resident_models
            or (model_id == engine.active_model_name and engine.model is not None),
            "interactive": bool(prof.interactive),
            "vision": engine._profile_has_vision(model_id),
            "vision_mode": (
                engine._vision_mode_for_profile(prof)
                if engine._profile_has_vision(model_id)
                else None
            ),
            "vision_models_count": (
                len(prof.vision_model_paths)
                or (1 if engine._profile_has_vision(model_id) else 0)
            ),
            "audio": bool(prof.audio_model_path),
            "asr": bool(prof.audio_model_path) or is_qwen3_asr_model(model_id),
        }

    @app.post(
        "/v1/audio/transcriptions",
        dependencies=[Depends(verify_same_origin), Depends(verify_auth)],
    )
    async def audio_transcriptions(request: Request):
        ctype = (request.headers.get("content-type") or "").strip()
        max_upload_bytes = max(1, int(engine.config.asr_max_upload_mb)) * 1024 * 1024
        body = await _read_bounded_request_body(
            request, max_upload_bytes + (1024 * 1024)
        )
        filename: str | None = None
        raw_audio: bytes | None = None
        model_id: str | None = None
        language: str | None = None
        prompt: str | None = None
        response_format = "json"
        timestamp_granularities: list[str] | None = None

        if ctype.lower().startswith("multipart/form-data"):
            try:
                fields, files, multi_fields = _parse_multipart_form(body, ctype)
            except Exception as exc:
                return _openai_error(400, f"Invalid multipart upload: {exc}")
            file_entry = files.get("file") or (
                next(iter(files.values())) if files else None
            )
            if file_entry is None:
                return _openai_error(400, "Missing 'file' field in multipart upload.")
            filename, _fctype, raw_audio = file_entry
            model_id = fields.get("model")
            language = fields.get("language")
            prompt = fields.get("prompt")
            response_format = (fields.get("response_format") or "json").strip().lower()
            grans = multi_fields.get("timestamp_granularities[]") or multi_fields.get(
                "timestamp_granularities"
            )
            if grans:
                timestamp_granularities = [
                    g.strip().lower() for g in grans if g.strip()
                ]
        elif ctype.lower().startswith("application/json"):
            try:
                payload = json.loads(body.decode("utf-8"))
            except Exception as exc:
                return _openai_error(400, f"Invalid JSON body: {exc}")
            if not isinstance(payload, dict):
                return _openai_error(400, "JSON body must be an object.")
            b64 = payload.get("audio_base64") or payload.get("data_base64")
            if not isinstance(b64, str) or not b64.strip():
                return _openai_error(400, "Missing 'audio_base64' field.")
            try:
                raw_audio = base64.b64decode(b64.strip(), validate=False)
            except Exception as exc:
                return _openai_error(400, f"Invalid base64 audio data: {exc}")
            filename = payload.get("filename")
            model_id = payload.get("model")
            language = payload.get("language")
            prompt = payload.get("prompt")
            response_format = (
                str(payload.get("response_format") or "json").strip().lower()
            )
            raw_grans = payload.get("timestamp_granularities")
            if isinstance(raw_grans, list):
                timestamp_granularities = [
                    str(g).strip().lower() for g in raw_grans if str(g).strip()
                ]
        else:
            raw_audio = body
            filename = request.headers.get("x-filename") or "audio.wav"
            model_id = request.query_params.get("model")
            language = request.query_params.get("language")
            prompt = request.query_params.get("prompt")
            response_format = (
                (request.query_params.get("response_format") or "json").strip().lower()
            )
            q_grans = request.query_params.getlist(
                "timestamp_granularities[]"
            ) or request.query_params.getlist("timestamp_granularities")
            if q_grans:
                timestamp_granularities = [
                    g.strip().lower() for g in q_grans if g.strip()
                ]

        if response_format not in {"json", "text", "verbose_json", "srt", "vtt"}:
            return _openai_error(400, f"Unsupported response_format: {response_format}")
        if not raw_audio:
            return _openai_error(400, "Audio payload is empty.")
        if len(raw_audio) > max_upload_bytes:
            return _openai_error(413, "Audio file exceeds size limit.")

        try:
            result = await engine.transcribe_audio(
                raw_audio,
                filename=filename,
                model=model_id,
                language=language,
                prompt=prompt,
            )
        except AudioError as exc:
            return _openai_error(exc.status_code, exc.message)
        except Exception:
            logger.exception("Audio transcription failed")
            return _openai_error(500, "Audio transcription failed.")

        if response_format == "text":
            return PlainTextResponse(result.text)
        if response_format == "srt":
            return PlainTextResponse(
                result.to_srt(), media_type="text/plain; charset=utf-8"
            )
        if response_format == "vtt":
            return PlainTextResponse(
                result.to_vtt(), media_type="text/vtt; charset=utf-8"
            )
        if response_format == "verbose_json":
            return JSONResponse(
                result.to_openai_verbose_json(
                    timestamp_granularities=timestamp_granularities
                )
            )
        return JSONResponse(result.to_openai_json())

    @app.post(
        "/v1/audio/stream/ticket",
        dependencies=[Depends(verify_same_origin), Depends(verify_auth)],
    )
    async def create_audio_stream_ticket():
        now = time.monotonic()
        with ws_tickets_lock:
            expired = [k for k, exp in ws_tickets.items() if exp <= now]
            for k in expired:
                ws_tickets.pop(k, None)
            if len(ws_tickets) >= 64:
                return _openai_error(
                    429,
                    "Too many pending audio stream tickets; retry shortly.",
                )
            ticket = secrets.token_urlsafe(32)
            ws_tickets[ticket] = now + 30.0
        return {"ticket": ticket, "expires_in": 30}

    @app.websocket("/v1/audio/stream")
    async def audio_stream_ws(websocket: WebSocket):
        """Near-real-time VAD-gated streaming transcription (asr-parakeet-api.md Section 7).

        Client sends binary 16 kHz mono pcm_s16le frames and optional JSON {"type": "eof"} to flush.
        Server emits JSON {"type": "final", "start": ..., "end": ..., "text": ..., "words": [...]} frames.
        """
        ws_scheme = {"ws": "http", "wss": "https"}.get(
            (websocket.url.scheme or "").lower(), ""
        )
        ws_client_host = websocket.client.host if websocket.client else None
        origin_err = _check_origin_and_host(
            websocket.headers,
            request_scheme=ws_scheme,
            client_host=ws_client_host,
        )
        if origin_err:
            await websocket.close(code=1008, reason=origin_err[:120])
            return

        if websocket.query_params.get("api_key") is not None:
            await websocket.close(
                code=1008,
                reason="Query parameter api_key is not supported",
            )
            return

        expected_key = engine.config.api_key
        ws_authenticated = not bool(expected_key)
        if expected_key:
            auth_hdr = (websocket.headers.get("authorization") or "").strip()
            if auth_hdr.startswith("Bearer "):
                token = auth_hdr[len("Bearer ") :].strip()
                if not token or not hmac.compare_digest(token, expected_key):
                    await websocket.close(code=1008, reason="Unauthorized")
                    return
                ws_authenticated = True
            else:
                ticket = (websocket.query_params.get("ticket") or "").strip()
                if ticket:
                    now = time.monotonic()
                    with ws_tickets_lock:
                        exp = ws_tickets.pop(ticket, None)
                    if exp is None or exp <= now:
                        await websocket.close(code=1008, reason="Unauthorized")
                        return
                    ws_authenticated = True

        if (
            engine.effective_asr_backend_name != "parakeet"
            or engine.parakeet_asr is None
            or not engine.parakeet_asr.has_vad
        ):
            await websocket.close(
                code=1013,
                reason="Streaming ASR requires Parakeet TDT + Silero VAD",
            )
            return

        if audio_stream_ws_sem.locked():
            await websocket.close(
                code=1013,
                reason="Too many concurrent audio streaming sessions",
            )
            return

        async with audio_stream_ws_sem:
            await websocket.accept()
            if expected_key and not ws_authenticated:
                try:
                    auth_msg = await asyncio.wait_for(websocket.receive(), timeout=5.0)
                except asyncio.TimeoutError:
                    try:
                        await websocket.send_json(
                            {"type": "error", "message": "Authentication timeout."}
                        )
                    except Exception:
                        pass
                    await websocket.close(code=1008, reason="Unauthorized")
                    return
                if auth_msg.get("type") == "websocket.disconnect":
                    return
                raw_auth_txt = auth_msg.get("text")
                try:
                    auth_payload = json.loads(raw_auth_txt) if raw_auth_txt else {}
                except Exception:
                    auth_payload = {}
                supplied = (
                    str(auth_payload.get("api_key") or "").strip()
                    if isinstance(auth_payload, dict)
                    and auth_payload.get("type") == "auth"
                    else ""
                )
                if not supplied or not hmac.compare_digest(supplied, expected_key):
                    try:
                        await websocket.send_json(
                            {"type": "error", "message": "Unauthorized"}
                        )
                    except Exception:
                        pass
                    await websocket.close(code=1008, reason="Unauthorized")
                    return
                await websocket.send_json({"type": "auth_ok"})

            parakeet = engine.parakeet_asr
            try:
                min_sil = float(
                    websocket.query_params.get("min_silence_duration") or 0.35
                )
                min_sil = max(0.1, min(3.0, min_sil))
            except ValueError:
                min_sil = 0.35

            try:
                vad = await asyncio.to_thread(
                    parakeet.create_vad,
                    min_silence_duration=min_sil,
                    buffer_size_in_seconds=120.0,
                )
            except Exception:
                logger.exception("Failed to initialize VAD for /v1/audio/stream")
                await websocket.send_json(
                    {"type": "error", "message": "Failed to initialize audio stream."}
                )
                await websocket.close(code=1011)
                return

            seg_id = 0
            total_samples = 0
            max_ws_frame_bytes = 1024 * 1024  # 1 MiB per frame
            max_ws_samples = int(
                max(10.0, float(engine.config.asr_max_duration_sec))
                * DEFAULT_ASR_SAMPLE_RATE
            )

            async def _drain_vad() -> None:
                nonlocal seg_id
                while not vad.empty():
                    seg_obj = vad.front
                    seg_samples = np.asarray(seg_obj.samples, dtype=np.float32)
                    offset_sec = float(seg_obj.start) / float(DEFAULT_ASR_SAMPLE_RATE)
                    vad.pop()
                    async with engine._get_asr_semaphore():
                        decoded = await asyncio.to_thread(
                            parakeet.decode_slice, seg_samples, offset_sec, seg_id
                        )
                    if decoded is not None:
                        seg_id += 1
                        await websocket.send_json(
                            {
                                "type": "final",
                                "id": decoded.id,
                                "start": decoded.start,
                                "end": decoded.end,
                                "text": decoded.text,
                                "words": [w.to_openai_dict() for w in decoded.words],
                            }
                        )

            try:
                while True:
                    try:
                        msg = await asyncio.wait_for(websocket.receive(), timeout=60.0)
                    except asyncio.TimeoutError:
                        await websocket.send_json(
                            {"type": "error", "message": "Audio stream idle timeout."}
                        )
                        break
                    if msg.get("type") == "websocket.disconnect":
                        break
                    raw_bytes = msg.get("bytes")
                    if raw_bytes:
                        if len(raw_bytes) > max_ws_frame_bytes:
                            await websocket.send_json(
                                {
                                    "type": "error",
                                    "message": "Audio frame exceeds 1 MiB limit.",
                                }
                            )
                            break
                        usable = (len(raw_bytes) // 2) * 2
                        if usable > 0:
                            n_samples = usable // 2
                            total_samples += n_samples
                            if total_samples > max_ws_samples:
                                await websocket.send_json(
                                    {
                                        "type": "error",
                                        "message": "Audio stream exceeded maximum duration limit.",
                                    }
                                )
                                break
                            chunk = (
                                np.frombuffer(raw_bytes[:usable], dtype="<i2").astype(
                                    np.float32
                                )
                                / 32768.0
                            )
                            vad.accept_waveform(chunk)
                            await _drain_vad()
                        continue
                    txt = msg.get("text")
                    if txt:
                        try:
                            ctrl = json.loads(txt)
                        except Exception:
                            ctrl = {}
                        if isinstance(ctrl, dict) and ctrl.get("type") == "eof":
                            vad.flush()
                            await _drain_vad()
                            await websocket.send_json({"type": "done"})
                            break
            except WebSocketDisconnect:
                pass
            except Exception:
                logger.exception("WebSocket /v1/audio/stream error")
                try:
                    await websocket.send_json(
                        {"type": "error", "message": "Internal audio stream error."}
                    )
                except Exception:
                    pass
            finally:
                try:
                    await websocket.close()
                except Exception:
                    pass

    @app.post(
        "/v1/audio/speech",
        dependencies=[Depends(verify_same_origin), Depends(verify_auth)],
    )
    async def audio_speech_route(req: AudioSpeechRequest, request: Request):
        if not engine.has_tts or engine.phonon_tts is None:
            return _openai_error(
                503,
                "Text-to-speech is not configured on this server.",
            )
        fmt = (req.response_format or "wav").strip().lower()
        if fmt not in SUPPORTED_TTS_FORMATS:
            return _openai_error(
                400,
                f"Unsupported TTS response_format '{req.response_format}'. "
                f"Expected one of: {', '.join(SUPPORTED_TTS_FORMATS)}.",
            )
        backend = engine.phonon_tts

        if fmt == "pcm":
            try:
                sample_rate, gen = backend.stream_pcm16(
                    req.input,
                    language=req.language,
                    voice=req.voice,
                    speed=req.speed,
                    duration_delta=req.duration_delta,
                    strip_reasoning=req.strip_reasoning,
                )
            except TTSError as exc:
                return _openai_error(exc.status_code, exc.message)
            except Exception:
                logger.exception("TTS stream setup failed")
                return _openai_error(500, "Speech synthesis failed.")

            async def _pcm_stream() -> AsyncIterator[bytes]:
                sentinel = object()
                try:
                    async with engine._get_tts_semaphore():
                        while True:
                            if await request.is_disconnected():
                                break
                            chunk = await asyncio.to_thread(next, gen, sentinel)
                            if chunk is sentinel:
                                break
                            if chunk:
                                yield chunk  # type: ignore[misc]
                finally:
                    try:
                        gen.close()
                    except Exception:
                        pass

            return StreamingResponse(
                _pcm_stream(),
                media_type=TTS_MEDIA_TYPES["pcm"],
                headers={
                    "X-Audio-Sample-Rate": str(sample_rate),
                    "X-Audio-Channels": "1",
                    "X-Audio-Format": "s16le",
                    "Cache-Control": "no-store",
                    "X-Content-Type-Options": "nosniff",
                },
            )

        try:
            audio_bytes, media_type, sample_rate = await engine.synthesize_speech(
                req.input,
                language=req.language,
                voice=req.voice,
                response_format=fmt,
                speed=req.speed,
                duration_delta=req.duration_delta,
                strip_reasoning=req.strip_reasoning,
            )
        except TTSError as exc:
            return _openai_error(exc.status_code, exc.message)
        except Exception:
            logger.exception("TTS synthesis failed")
            return _openai_error(500, "Speech synthesis failed.")

        return Response(
            content=audio_bytes,
            media_type=media_type,
            headers={
                "Content-Disposition": f'attachment; filename="speech.{fmt}"',
                "X-Audio-Sample-Rate": str(sample_rate),
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )

    @app.post(
        "/v1/audio/radio",
        dependencies=[Depends(verify_same_origin), Depends(verify_auth)],
    )
    async def audio_radio_route(req: AudioRadioRequest):
        if not engine.has_tts:
            return _openai_error(
                503,
                "Radio broadcast requires TTS (--tts-model) to be configured.",
            )
        if req.background:
            try:
                job_info = engine.create_radio_job(req)
            except (RadioError, TTSError) as exc:
                return _openai_error(exc.status_code, exc.message)
            except Exception:
                logger.exception("Failed to schedule background radio job")
                return _openai_error(500, "Failed to schedule radio job.")
            return JSONResponse(status_code=202, content=job_info)

        try:
            audio_bytes, media_type, meta = await engine.synthesize_radio_program(
                req, slot_kind="radio"
            )
        except (RadioError, TTSError) as exc:
            return _openai_error(exc.status_code, exc.message)
        except Exception:
            logger.exception("Radio broadcast synthesis failed")
            return _openai_error(500, "Radio broadcast synthesis failed.")

        fmt = str(meta.get("format") or "ogg")
        dl_name = _content_disposition_attachment(
            f"{meta.get('title') or 'broadcast'}.{fmt}",
            f"broadcast.{fmt}",
        )
        return Response(
            content=audio_bytes,
            media_type=media_type,
            headers={
                "Content-Disposition": dl_name,
                "X-Radio-Preset": str(meta.get("preset") or "am_night"),
                "X-Radio-Duration-Sec": str(meta.get("duration_sec") or 0),
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )

    @app.get(
        "/v1/audio/radio/jobs/{job_id}",
        dependencies=[Depends(verify_same_origin), Depends(verify_auth)],
    )
    async def get_audio_radio_job_route(job_id: str):
        job = engine.get_radio_job(job_id)
        if job is None:
            return _openai_error(404, f"Radio job '{job_id}' not found.")
        return job

    @app.get(
        "/v1/audio/radio/jobs/{job_id}/audio",
        dependencies=[Depends(verify_same_origin), Depends(verify_auth)],
    )
    async def get_audio_radio_job_audio_route(job_id: str):
        try:
            audio_path, audio_bytes, media_type, dl_name = engine.get_radio_job_audio(
                job_id
            )
        except RadioError as exc:
            return _openai_error(exc.status_code, exc.message)
        headers = {
            "Content-Disposition": _content_disposition_attachment(
                dl_name, "radio.ogg"
            ),
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; sandbox",
        }
        if audio_path is not None:
            return FileResponse(audio_path, media_type=media_type, headers=headers)
        assert audio_bytes is not None
        return Response(content=audio_bytes, media_type=media_type, headers=headers)

    @app.delete(
        "/v1/audio/radio/jobs/{job_id}",
        dependencies=[Depends(verify_same_origin), Depends(verify_auth)],
    )
    async def delete_audio_radio_job_route(job_id: str):
        try:
            deleted = engine.delete_radio_job(job_id)
        except RadioError as exc:
            return _openai_error(exc.status_code, exc.message)
        if not deleted:
            return _openai_error(404, f"Radio job '{job_id}' not found.")
        return {"deleted": True, "job_id": job_id}

    # --- Server-side NVMe-backed batch queue endpoints ---

    def _require_batch_manager() -> BatchQueueManager:
        if engine.batch_manager is None:
            raise HTTPException(
                status_code=503,
                detail="Batch queue is disabled on this server.",
            )
        return engine.batch_manager

    @app.post(
        "/v1/batches",
        dependencies=[Depends(verify_same_origin), Depends(verify_auth)],
    )
    async def create_batch_route(req: CreateBatchRequest):
        mgr = _require_batch_manager()
        target_model = (req.model or "").strip() or engine.active_model_name
        if target_model not in engine.model_profiles:
            return _openai_error(
                404,
                f"Model '{target_model}' not found. Available: {', '.join(engine.model_profiles.keys())}",
            )
        try:
            manifest = mgr.create_batch(
                preset=req.preset,
                model=target_model,
                asr_model=req.asr_model,
                title=req.title,
                language=req.language,
                prompt=req.prompt,
                schema_fields=req.schema_fields,
                reduce_prompt=req.reduce_prompt,
                enable_thinking=req.enable_thinking,
                max_tokens=req.max_tokens,
                ttl_hours=req.ttl_hours,
                delete_inputs_on_complete=req.delete_inputs_on_complete,
            )
        except BatchError as exc:
            return _openai_error(exc.status_code, exc.message)
        return JSONResponse(status_code=201, content=manifest)

    @app.get(
        "/v1/batches",
        dependencies=[Depends(verify_same_origin), Depends(verify_auth)],
    )
    async def list_batches_route():
        mgr = _require_batch_manager()
        summary = dict(mgr.stats_summary())
        summary.pop("dir", None)
        return {
            "object": "list",
            "summary": summary,
            "data": mgr.list_batches(),
        }

    @app.get(
        "/v1/batches/{batch_id}",
        dependencies=[Depends(verify_same_origin), Depends(verify_auth)],
    )
    async def get_batch_route(batch_id: str, include_results: bool = True):
        mgr = _require_batch_manager()
        try:
            return mgr.get_batch(batch_id, include_results=include_results)
        except BatchError as exc:
            return _openai_error(exc.status_code, exc.message)

    @app.post(
        "/v1/batches/{batch_id}/items",
        dependencies=[Depends(verify_same_origin), Depends(verify_auth)],
    )
    async def add_batch_item_route(batch_id: str, request: Request):
        mgr = _require_batch_manager()
        ctype = (request.headers.get("content-type") or "").strip()
        # Bound incoming body before buffering to prevent single-request RAM exhaustion
        max_body = mgr.max_item_bytes + (2 * 1024 * 1024)
        if ctype.lower().startswith("application/json"):
            max_body = int(mgr.max_item_bytes * 4 // 3) + (2 * 1024 * 1024)
        body = await _read_bounded_request_body(request, max_body)
        filename: str | None = None
        mime_type: str | None = None
        raw_bytes: bytes | None = None
        text_val: str | None = None
        source_url: str | None = None
        client_item_id: str | None = None

        if ctype.lower().startswith("multipart/form-data"):
            try:
                fields, files, _multi = _parse_multipart_form(body, ctype)
            except Exception as exc:
                return _openai_error(400, f"Invalid multipart upload: {exc}")
            file_entry = files.get("file") or (
                next(iter(files.values())) if files else None
            )
            if file_entry is not None:
                filename, mime_type, raw_bytes = file_entry
            if fields.get("filename"):
                filename = fields["filename"]
            if fields.get("mime_type"):
                mime_type = fields["mime_type"]
            text_val = fields.get("text")
            source_url = fields.get("url")
            client_item_id = fields.get("client_item_id")
        elif ctype.lower().startswith("application/json"):
            try:
                payload = json.loads(body.decode("utf-8"))
            except Exception as exc:
                return _openai_error(400, f"Invalid JSON body: {exc}")
            if not isinstance(payload, dict):
                return _openai_error(400, "JSON body must be an object.")
            filename = payload.get("filename")
            mime_type = payload.get("mime_type")
            client_item_id = payload.get("client_item_id")
            source_url = payload.get("url")
            text_val = payload.get("text")
            if isinstance(payload.get("data_base64"), str):
                try:
                    raw_bytes = base64.b64decode(payload["data_base64"], validate=False)
                except Exception as exc:
                    return _openai_error(400, f"Invalid base64 data: {exc}")
        else:
            raw_bytes = body
            filename = request.headers.get("x-filename")
            mime_type = ctype or "application/octet-stream"
            client_item_id = request.headers.get("x-client-item-id")

        try:
            meta = mgr.add_item(
                batch_id,
                filename=filename,
                raw_bytes=raw_bytes,
                text=text_val,
                source_url=source_url,
                mime_type=mime_type,
                client_item_id=client_item_id,
            )
        except BatchError as exc:
            return _openai_error(exc.status_code, exc.message)
        return JSONResponse(status_code=201, content=meta)

    @app.post(
        "/v1/batches/{batch_id}/start",
        dependencies=[Depends(verify_same_origin), Depends(verify_auth)],
    )
    async def start_batch_route(batch_id: str):
        mgr = _require_batch_manager()
        try:
            return mgr.start_batch(batch_id)
        except BatchError as exc:
            return _openai_error(exc.status_code, exc.message)

    @app.post(
        "/v1/batches/{batch_id}/pause",
        dependencies=[Depends(verify_same_origin), Depends(verify_auth)],
    )
    async def pause_batch_route(batch_id: str):
        mgr = _require_batch_manager()
        try:
            return mgr.pause_batch(batch_id)
        except BatchError as exc:
            return _openai_error(exc.status_code, exc.message)

    @app.post(
        "/v1/batches/{batch_id}/resume",
        dependencies=[Depends(verify_same_origin), Depends(verify_auth)],
    )
    async def resume_batch_route(batch_id: str):
        mgr = _require_batch_manager()
        try:
            return mgr.resume_batch(batch_id)
        except BatchError as exc:
            return _openai_error(exc.status_code, exc.message)

    @app.post(
        "/v1/batches/{batch_id}/cancel",
        dependencies=[Depends(verify_same_origin), Depends(verify_auth)],
    )
    async def cancel_batch_route(batch_id: str):
        mgr = _require_batch_manager()
        try:
            manifest = mgr.cancel_batch(batch_id)
        except BatchError as exc:
            return _openai_error(exc.status_code, exc.message)
        if engine._active_batch_id == batch_id:
            engine.abort_current()
        return manifest

    @app.post(
        "/v1/batches/{batch_id}/retry-failed",
        dependencies=[Depends(verify_same_origin), Depends(verify_auth)],
    )
    async def retry_failed_batch_route(batch_id: str):
        mgr = _require_batch_manager()
        try:
            return mgr.retry_failed(batch_id)
        except BatchError as exc:
            return _openai_error(exc.status_code, exc.message)

    @app.get(
        "/v1/batches/{batch_id}/items/{item_id}/input",
        dependencies=[Depends(verify_same_origin), Depends(verify_auth)],
    )
    async def get_batch_item_input_route(batch_id: str, item_id: str):
        mgr = _require_batch_manager()
        try:
            in_path, meta = mgr.get_item_input_path(batch_id, item_id)
        except BatchError as exc:
            return _openai_error(exc.status_code, exc.message)
        # Sniff actual bytes and only serve safe raster images inline; force
        # attachment + octet-stream for everything else to prevent stored XSS.
        with in_path.open("rb") as fp:
            head = fp.read(4096)
        sniffed = sniff_file_format(head)
        safe_inline_mimes = {
            "jpeg": "image/jpeg",
            "png": "image/png",
            "webp": "image/webp",
            "gif": "image/gif",
            "avif": "image/avif",
            "jxl": "image/jxl",
        }
        headers = {
            "Cache-Control": "private, max-age=3600",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; sandbox",
        }
        if sniffed.kind == "image" and sniffed.format in safe_inline_mimes:
            media_type = safe_inline_mimes[sniffed.format]
        else:
            media_type = "application/octet-stream"
            safe_dl_name = (
                re.sub(r"[^A-Za-z0-9._-]+", "_", str(meta.get("filename") or item_id))[
                    :120
                ]
                or item_id
            )
            headers["Content-Disposition"] = f'attachment; filename="{safe_dl_name}"'
        return FileResponse(
            in_path,
            media_type=media_type,
            headers=headers,
        )

    def _content_disposition_attachment(filename: str | None, fallback: str) -> str:
        raw = (filename or "").replace("\\", "/").rsplit("/", 1)[-1]
        raw = re.sub(r"[\x00-\x1f\x7f\"\\]+", "", raw).strip()
        if not raw or raw in (".", ".."):
            raw = fallback
        raw = raw[:180]
        ascii_name = re.sub(r"[^A-Za-z0-9._ -]+", "_", raw).strip(" .") or fallback
        utf8_quoted = quote(raw, safe="")
        return f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{utf8_quoted}"

    def _unlink_quietly(path: Path) -> None:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass

    @app.get(
        "/v1/batches/{batch_id}/items/{item_id}/with-metadata",
        dependencies=[Depends(verify_same_origin), Depends(verify_auth)],
    )
    async def get_batch_item_with_metadata_route(batch_id: str, item_id: str):
        mgr = _require_batch_manager()
        try:
            (
                updated_bytes,
                media_type,
                orig_name,
                used_backend,
                written_fields,
            ) = await asyncio.to_thread(
                mgr.build_item_image_with_metadata, batch_id, item_id
            )
        except BatchError as exc:
            return _openai_error(exc.status_code, exc.message)
        return Response(
            content=updated_bytes,
            media_type=media_type,
            headers={
                "Content-Disposition": _content_disposition_attachment(
                    orig_name, f"{item_id}.jpg"
                ),
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "default-src 'none'; sandbox",
                "X-RKLLM-Metadata-Backend": used_backend,
                "X-RKLLM-Metadata-Fields": ",".join(written_fields),
            },
        )

    @app.get(
        "/v1/batches/{batch_id}/items/{item_id}/audio",
        dependencies=[Depends(verify_same_origin), Depends(verify_auth)],
    )
    async def get_batch_item_audio_route(batch_id: str, item_id: str):
        mgr = _require_batch_manager()
        try:
            audio_path, media_type, dl_name = await asyncio.to_thread(
                mgr.get_item_audio_path, batch_id, item_id
            )
        except BatchError as exc:
            return _openai_error(exc.status_code, exc.message)
        return FileResponse(
            audio_path,
            media_type=media_type,
            headers={
                "Content-Disposition": _content_disposition_attachment(
                    dl_name, f"{item_id}.ogg"
                ),
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "default-src 'none'; sandbox",
            },
        )

    @app.get(
        "/v1/batches/{batch_id}/export",
        dependencies=[Depends(verify_same_origin), Depends(verify_auth)],
    )
    async def export_batch_route(batch_id: str, format: str = "json"):
        mgr = _require_batch_manager()
        norm_fmt = (format or "json").strip().lower()
        if norm_fmt in ("images-zip", "images_zip", "audio-zip", "audio_zip"):
            builder = (
                mgr.export_batch_audio_zip_to_file
                if norm_fmt in ("audio-zip", "audio_zip")
                else mgr.export_batch_images_zip_to_file
            )
            fallback_zip = (
                f"{batch_id}-audio.zip"
                if norm_fmt in ("audio-zip", "audio_zip")
                else f"{batch_id}-images.zip"
            )
            try:
                tmp_path, zip_name = await asyncio.to_thread(builder, batch_id)
            except BatchError as exc:
                return _openai_error(exc.status_code, exc.message)
            return FileResponse(
                tmp_path,
                media_type="application/zip",
                headers={
                    "Content-Disposition": _content_disposition_attachment(
                        zip_name, fallback_zip
                    ),
                    "Cache-Control": "no-store",
                    "X-Content-Type-Options": "nosniff",
                    "Content-Security-Policy": "default-src 'none'; sandbox",
                },
                background=BackgroundTask(_unlink_quietly, tmp_path),
            )
        try:
            content, media_type, fname = await asyncio.to_thread(
                mgr.export_batch, batch_id, format
            )
        except BatchError as exc:
            return _openai_error(exc.status_code, exc.message)
        return Response(
            content=content,
            media_type=media_type,
            headers={
                "Content-Disposition": _content_disposition_attachment(
                    fname, f"{batch_id}.dat"
                ),
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )

    @app.get(
        "/v1/batches/{batch_id}/events",
        dependencies=[Depends(verify_same_origin), Depends(verify_auth)],
    )
    async def stream_batch_events_route(batch_id: str, request: Request):
        mgr = _require_batch_manager()
        try:
            initial = mgr.get_batch(batch_id, include_results=True)
            sub_q = mgr.subscribe(batch_id)
        except BatchError as exc:
            return _openai_error(exc.status_code, exc.message)

        async def event_gen() -> AsyncIterator[str]:
            try:
                yield _sse_line({"type": "snapshot", "batch": initial})
                if initial.get("status") in ("completed", "failed", "cancelled"):
                    yield "data: [DONE]\n\n"
                    return
                while True:
                    if await request.is_disconnected():
                        break
                    try:
                        ev = await asyncio.wait_for(sub_q.get(), timeout=10.0)
                    except TimeoutError:
                        yield ": keepalive\n\n"
                        continue
                    yield _sse_line(ev)
                    ev_type = ev.get("type")
                    if ev_type in ("batch_finished", "batch_deleted") or (
                        ev_type == "batch_status"
                        and (ev.get("batch") or {}).get("status")
                        in ("completed", "failed", "cancelled")
                    ):
                        yield "data: [DONE]\n\n"
                        return
            finally:
                mgr.unsubscribe(batch_id, sub_q)

        return StreamingResponse(
            event_gen(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    @app.delete(
        "/v1/batches/{batch_id}",
        dependencies=[Depends(verify_same_origin), Depends(verify_auth)],
    )
    async def delete_batch_route(batch_id: str):
        mgr = _require_batch_manager()
        if engine._active_batch_id == batch_id:
            engine.abort_current()
        try:
            mgr.delete_batch(batch_id)
        except BatchError as exc:
            return _openai_error(exc.status_code, exc.message)
        return {"status": "deleted", "batch_id": batch_id}

    @app.post(
        "/v1/kv_cache/clear",
        dependencies=[Depends(verify_same_origin), Depends(verify_auth)],
    )
    async def clear_kv_cache(keep_system_prompt: bool = False):
        await engine.clear_kv_cache(keep_system_prompt=keep_system_prompt)
        return {"status": "cleared", "keep_system_prompt": keep_system_prompt}

    @app.get(
        "/v1/prompt_cache",
        dependencies=[Depends(verify_same_origin), Depends(verify_auth)],
    )
    async def list_prompt_cache(model: str | None = None):
        summary = engine.prompt_cache_manager.stats_summary(include_paths=False)
        entries = engine.prompt_cache_manager.list_entries(model_name=model)
        return {
            "object": "list",
            "prefix_cache": engine.config.prefix_cache,
            "checkpoint": engine.config.checkpoint,
            "auto_prompt_cache": engine.config.auto_prompt_cache,
            "static_prompt_cache_configured": bool(engine.config.prompt_cache_path),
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
        except PromptCacheQuotaError as exc:
            return _openai_error(507, str(exc))
        except ValueError as exc:
            return _openai_error(400, str(exc))
        except Exception:
            logger.exception("Failed to save prompt cache")
            return _openai_error(500, "Failed to save prompt cache.")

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

    def _enforce_private_url_allowed(url: str) -> frozenset[str]:
        allowed = engine.bookmark_store.allowed_hosts()
        if not allowed:
            raise WebFetchError(
                "Private mode blocks web requests because no bookmarks are saved on this server.",
                status_code=403,
            )
        canonical = validate_public_url_syntax(url)
        host = urlparse(canonical).hostname or ""
        check_allowed_host(host, allowed)
        return allowed

    @app.post(
        "/v1/tools/fetch",
        dependencies=[Depends(verify_harness_auth)],
    )
    async def tools_web_fetch(req: WebFetchRequest):
        if not engine.config.enable_web_fetch:
            return _openai_error(403, "web_fetch tool is disabled on this server.")
        try:
            eff_private = normalize_private_mode(req.private_mode)
            if eff_private == "no_web":
                return _openai_error(
                    403,
                    "All web actions are disabled in private (no-web) mode.",
                )
            clean_url = _sanitize_llm_tool_url(req.url)
            private_allowed: frozenset[str] | None = None
            if eff_private == "bookmarks":
                private_allowed = _enforce_private_url_allowed(clean_url)
            norm_actions = normalize_web_fetch_actions(req.actions)
            eff_mode = normalize_web_fetch_backend(
                req.mode if req.mode is not None else engine.config.web_fetch_backend
            )
            if engine.config.web_fetch_backend == "http" and (
                eff_mode == "browser" or norm_actions
            ):
                return _openai_error(
                    403,
                    "Headless browser mode is disabled by server configuration (--web-fetch-backend http).",
                )
            fetch_kwargs: dict[str, Any] = {"max_chars": req.max_chars}
            req_query = str(req.query or "").strip()
            try:
                sig = inspect.signature(web_fetcher)
                has_var_kw = any(
                    p.kind == inspect.Parameter.VAR_KEYWORD
                    for p in sig.parameters.values()
                )
                if has_var_kw or "mode" in sig.parameters:
                    fetch_kwargs["mode"] = eff_mode
                if norm_actions and (has_var_kw or "actions" in sig.parameters):
                    fetch_kwargs["actions"] = norm_actions
                if req_query and (has_var_kw or "query" in sig.parameters):
                    fetch_kwargs["query"] = req_query
                if private_allowed is not None and (
                    has_var_kw or "allowed_hosts" in sig.parameters
                ):
                    fetch_kwargs["allowed_hosts"] = private_allowed
            except (TypeError, ValueError):
                pass
            result = await asyncio.to_thread(web_fetcher, clean_url, **fetch_kwargs)
        except WebFetchError as exc:
            return _openai_error(exc.status_code, exc.message)
        return result.to_dict()

    async def _run_web_search_with_bookmarks(
        query: str,
        *,
        max_results: int = DEFAULT_SEARCH_MAX_RESULTS,
        language: str | None = None,
        time_range: str | None = None,
        topic: str | None = None,
        region: str | None = None,
        services: list[str] | None = None,
    ) -> dict[str, Any]:
        clamped_max = max(1, min(10, int(max_results)))
        norm_time_range = normalize_web_search_time_range(time_range)
        norm_topic = normalize_web_search_topic(topic)
        eff_region = normalize_web_search_region(
            region if (region and region.strip()) else engine.config.web_search_region
        )
        norm_services = normalize_web_search_services(services)

        bm_matches = engine.bookmark_store.search(query, limit=min(clamped_max, 5))
        bookmark_items: list[WebSearchItem] = []
        if bm_matches:
            engine.bookmark_store.record_use([m.bookmark.id for m in bm_matches])
            for match in bm_matches:
                bm = match.bookmark
                snippet = bm.description
                if bm.tags:
                    tag_str = f"[tags: {', '.join(bm.tags)}]"
                    snippet = f"{snippet} {tag_str}".strip()
                bookmark_items.append(
                    WebSearchItem(
                        title=bm.title,
                        url=bm.url,
                        snippet=snippet,
                        source="bookmark",
                    )
                )

        if norm_services is not None and len(norm_services) == 0:
            if bookmark_items:
                return merge_bookmark_search_results(
                    query,
                    bookmark_items=bookmark_items,
                    live_result=None,
                    max_results=clamped_max,
                ).to_dict()
            return WebSearchResult(query=query, backend="none", results=[]).to_dict()

        browser_available = bool(
            engine.config.enable_web_fetch
            and engine.config.web_fetch_backend != "http"
            and find_playwright_fetch_binary() is not None
        )
        search_kwargs: dict[str, Any] = {
            "max_results": clamped_max,
            "backend": engine.config.web_search_backend,
            "language": language,
            "time_range": norm_time_range,
            "topic": norm_topic,
            "region": eff_region,
            "services": norm_services,
            "browser_engines": engine.config.web_search_browser_engines,
            "browser_available": browser_available,
            "searxng_url": engine.config.web_search_searxng_url,
            "brave_api_key": engine.config.web_search_brave_api_key,
        }
        try:
            sig = inspect.signature(web_searcher)
            has_var_kw = any(
                p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
            )
            if not has_var_kw:
                search_kwargs = {
                    k: v for k, v in search_kwargs.items() if k in sig.parameters
                }
        except (TypeError, ValueError):
            pass

        live_raw: Any = None
        try:
            live_raw = await asyncio.to_thread(web_searcher, query, **search_kwargs)
        except WebFetchError:
            if bookmark_items:
                return merge_bookmark_search_results(
                    query,
                    bookmark_items=bookmark_items,
                    live_result=None,
                    max_results=clamped_max,
                ).to_dict()
            raise

        if not bookmark_items:
            return live_raw.to_dict()

        if isinstance(live_raw, WebSearchResult):
            live_res = live_raw
        else:
            raw_dict = live_raw.to_dict()
            raw_items = raw_dict.get("results") or []
            live_res = WebSearchResult(
                query=str(raw_dict.get("query") or query),
                backend=str(raw_dict.get("backend") or "ddg"),
                results=[
                    WebSearchItem(
                        title=str(it.get("title") or ""),
                        url=str(it.get("url") or ""),
                        snippet=str(it.get("snippet") or ""),
                        source=str(it.get("source") or ""),
                        published_date=str(it.get("published_date") or ""),
                    )
                    for it in raw_items
                    if isinstance(it, dict)
                ],
                infobox=str(raw_dict.get("infobox") or ""),
            )
        return merge_bookmark_search_results(
            query,
            bookmark_items=bookmark_items,
            live_result=live_res,
            max_results=clamped_max,
        ).to_dict()

    @app.get(
        "/v1/bookmarks",
        dependencies=[Depends(verify_same_origin), Depends(verify_auth)],
    )
    async def list_or_search_bookmarks(
        q: str = Query(default="", max_length=400),
        limit: int = Query(default=100, ge=1, le=2000),
    ):
        clean_q = (q or "").strip()
        if clean_q:
            matches = await asyncio.to_thread(
                engine.bookmark_store.search, clean_q, limit=limit
            )
            return {
                "bookmarks": [m.to_dict() for m in matches],
                "total": engine.bookmark_store.count(),
                "query": clean_q,
            }
        items = engine.bookmark_store.list_all(limit=limit)
        return {
            "bookmarks": [bm.to_dict() for bm in items],
            "total": engine.bookmark_store.count(),
        }

    @app.post(
        "/v1/bookmarks",
        dependencies=[Depends(verify_harness_auth)],
    )
    async def create_or_upsert_bookmark(body: BookmarkCreateRequest):
        try:
            bm, created = engine.bookmark_store.upsert(
                url=body.url,
                title=body.title,
                description=body.description,
                tags=body.tags,
            )
        except WebFetchError as exc:
            return _openai_error(exc.status_code, exc.message)
        except ValueError as exc:
            return _openai_error(409, str(exc))
        return JSONResponse(
            status_code=201 if created else 200,
            content={"bookmark": bm.to_dict(), "created": created},
        )

    @app.put(
        "/v1/bookmarks/{bookmark_id}",
        dependencies=[Depends(verify_harness_auth)],
    )
    async def update_bookmark(bookmark_id: str, body: BookmarkUpdateRequest):
        try:
            bm = engine.bookmark_store.update(
                bookmark_id,
                url=body.url,
                title=body.title,
                description=body.description,
                tags=body.tags,
            )
        except WebFetchError as exc:
            return _openai_error(exc.status_code, exc.message)
        except ValueError as exc:
            return _openai_error(409, str(exc))
        if bm is None:
            return _openai_error(404, f"Bookmark '{bookmark_id}' not found.")
        return {"bookmark": bm.to_dict()}

    @app.delete(
        "/v1/bookmarks/{bookmark_id}",
        dependencies=[Depends(verify_harness_auth)],
    )
    async def delete_bookmark(bookmark_id: str):
        deleted = engine.bookmark_store.delete(bookmark_id)
        if not deleted:
            return _openai_error(404, f"Bookmark '{bookmark_id}' not found.")
        return {"deleted": True, "id": bookmark_id}

    @app.get(
        "/v1/shortcuts",
        dependencies=[Depends(verify_same_origin), Depends(verify_auth)],
    )
    async def list_or_search_shortcuts(
        q: str = Query(default="", max_length=400),
        limit: int = Query(default=200, ge=1, le=2000),
    ):
        clean_q = (q or "").strip()
        if clean_q:
            matches = await asyncio.to_thread(
                engine.shortcut_store.search, clean_q, limit=limit
            )
            return {
                "shortcuts": [m.to_dict() for m in matches],
                "total": engine.shortcut_store.count(),
                "query": clean_q,
            }
        items = engine.shortcut_store.list_all(limit=limit)
        return {
            "shortcuts": [sc.to_dict() for sc in items],
            "total": engine.shortcut_store.count(),
        }

    @app.post(
        "/v1/shortcuts",
        dependencies=[Depends(verify_harness_auth)],
    )
    async def create_shortcut(body: ShortcutCreateRequest):
        try:
            sc = engine.shortcut_store.create(
                title=body.title,
                prompt=body.prompt,
                requirement=body.requirement,
                capability=body.capability,
                tags=body.tags,
            )
        except ValueError as exc:
            return _openai_error(400, str(exc))
        except OverflowError as exc:
            return _openai_error(409, str(exc))
        return JSONResponse(status_code=201, content={"shortcut": sc.to_dict()})

    @app.put(
        "/v1/shortcuts/{shortcut_id}",
        dependencies=[Depends(verify_harness_auth)],
    )
    async def update_shortcut(shortcut_id: str, body: ShortcutUpdateRequest):
        fields_set = body.model_fields_set
        try:
            kwargs: dict[str, Any] = {
                "title": body.title,
                "prompt": body.prompt,
                "requirement": body.requirement,
                "tags": body.tags,
            }
            if "capability" in fields_set:
                kwargs["capability"] = body.capability
            sc = engine.shortcut_store.update(shortcut_id, **kwargs)
        except ValueError as exc:
            return _openai_error(400, str(exc))
        if sc is None:
            return _openai_error(404, f"Shortcut '{shortcut_id}' not found.")
        return {"shortcut": sc.to_dict()}

    @app.delete(
        "/v1/shortcuts/{shortcut_id}",
        dependencies=[Depends(verify_harness_auth)],
    )
    async def delete_shortcut(shortcut_id: str):
        deleted = engine.shortcut_store.delete(shortcut_id)
        if not deleted:
            return _openai_error(404, f"Shortcut '{shortcut_id}' not found.")
        return {"deleted": True, "id": shortcut_id}

    @app.post(
        "/v1/shortcuts/{shortcut_id}/use",
        dependencies=[Depends(verify_harness_auth)],
    )
    async def record_shortcut_use(shortcut_id: str):
        sc = engine.shortcut_store.record_use(shortcut_id)
        if sc is None:
            return _openai_error(404, f"Shortcut '{shortcut_id}' not found.")
        return {"shortcut": sc.to_dict()}

    @app.post(
        "/v1/tools/search",
        dependencies=[Depends(verify_harness_auth)],
    )
    async def tools_web_search(req: WebSearchRequest):
        try:
            eff_private = normalize_private_mode(req.private_mode)
        except WebFetchError as exc:
            return _openai_error(exc.status_code, exc.message)
        if eff_private == "no_web":
            return _openai_error(
                403, "All web actions are disabled in private (no-web) mode."
            )
        if eff_private == "bookmarks":
            return _openai_error(403, "web_search is disabled in private mode.")
        if engine.config.offline or not engine.config.enable_web_search:
            return _openai_error(403, "web_search tool is disabled on this server.")
        try:
            return await _run_web_search_with_bookmarks(
                req.query,
                max_results=req.max_results,
                language=req.language,
                time_range=req.time_range,
                topic=req.topic,
                region=req.region,
                services=req.services,
            )
        except WebFetchError as exc:
            return _openai_error(exc.status_code, exc.message)

    @app.post(
        "/v1/tools/pdf",
        dependencies=[Depends(verify_harness_auth)],
    )
    async def tools_pdf_extract(req: PdfExtractRequest):
        if not engine.config.enable_pdf_extract:
            return _openai_error(403, "pdf_extract tool is disabled on this server.")
        if (req.backend or "auto").strip().lower() == "builtin" and shutil.which(
            "pdftotext"
        ) is not None:
            return _openai_error(
                403,
                "In-process builtin PDF backend is disabled when sandboxed pdftotext is available.",
            )
        try:
            pdf_kwargs: dict[str, Any] = {
                "data_base64": req.data_base64,
                "url": req.url,
                "start_page": req.start_page,
                "end_page": req.end_page,
                "max_chars": req.max_chars,
                "backend": req.backend,
                "offline": engine.config.offline,
            }
            private_allowed: frozenset[str] | None = None
            try:
                eff_private = normalize_private_mode(req.private_mode)
                if eff_private == "no_web" and req.url and req.url.strip():
                    return _openai_error(
                        403,
                        "Remote PDF URL fetching is disabled in private (no-web) mode.",
                    )
                if eff_private == "bookmarks" and req.url and req.url.strip():
                    private_allowed = _enforce_private_url_allowed(
                        _sanitize_llm_tool_url(req.url)
                    )
            except WebFetchError as exc:
                return _openai_error(exc.status_code, exc.message)
            try:
                sig = inspect.signature(pdf_extractor)
                has_var_kw = any(
                    p.kind == inspect.Parameter.VAR_KEYWORD
                    for p in sig.parameters.values()
                )
                if engine.server_pyodide_available and (
                    has_var_kw or "sandbox_extractor" in sig.parameters
                ):
                    pdf_kwargs["sandbox_extractor"] = (
                        engine.chromium_sandbox.extract_pdf_bytes_fallback
                    )
                if private_allowed is not None and (
                    has_var_kw or "allowed_hosts" in sig.parameters
                ):
                    pdf_kwargs["allowed_hosts"] = private_allowed
            except (TypeError, ValueError):
                pass
            async with pdf_extract_sem:
                result = await asyncio.to_thread(pdf_extractor, **pdf_kwargs)
        except PdfExtractError as exc:
            return _openai_error(exc.status_code, exc.message)
        return result.to_dict()

    @app.post(
        "/v1/tools/render-pdf",
        dependencies=[Depends(verify_harness_auth)],
    )
    async def tools_render_pdf(req: RenderPdfRequest):
        if not engine.server_pyodide_available:
            return _openai_error(
                503,
                "Sandboxed Chromium PDF renderer is unavailable on this server.",
            )
        raw_content = str(req.content or "")
        if not raw_content.strip():
            return _openai_error(400, "Provide non-empty HTML or Markdown 'content'.")
        if len(raw_content) > 512_000:
            return _openai_error(
                400, "Content exceeds maximum 512,000 characters for PDF rendering."
            )
        title = (req.title or "Document").strip()[:120] or "Document"
        try:
            pdf_bytes = await asyncio.to_thread(
                engine.chromium_sandbox.render_pdf,
                raw_content,
                title=title,
            )
        except ChromiumSandboxError as exc:
            return _openai_error(exc.status_code, exc.message)
        dl_name = _content_disposition_attachment(f"{title}.pdf", "document.pdf")
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={
                "Content-Disposition": dl_name,
                "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "default-src 'none'; sandbox",
                "Cache-Control": "no-store",
            },
        )

    @app.post(
        "/v1/tools/check-finnish",
        dependencies=[Depends(verify_same_origin), Depends(verify_harness_auth)],
    )
    async def tools_check_finnish(req: CheckFinnishRequest):
        if not engine.has_voikko:
            return _openai_error(
                503,
                "Finnish language validator (libvoikko) is unavailable on this server.",
            )
        try:
            result = await asyncio.to_thread(
                engine.voikko.validate_text,
                req.text,
                check_grammar=bool(req.check_grammar),
                description_lang=req.description_lang,
                max_suggestions=req.max_suggestions,
            )
        except VoikkoError as exc:
            return _openai_error(exc.status_code, exc.message)
        return result

    @app.post(
        "/v1/tools/embed-image-metadata",
        dependencies=[Depends(verify_harness_auth)],
    )
    async def tools_embed_image_metadata(request: Request):
        ctype = (request.headers.get("content-type") or "").strip()
        if not ctype.lower().startswith("multipart/form-data"):
            return _openai_error(
                400, "Expected multipart/form-data with 'file' and 'description'."
            )
        max_image_bytes = 25 * 1024 * 1024
        body = await _read_bounded_request_body(
            request, max_image_bytes + (2 * 1024 * 1024)
        )
        try:
            fields, files, _multi = _parse_multipart_form(body, ctype)
        except Exception as exc:
            return _openai_error(400, f"Invalid multipart upload: {exc}")

        file_entry = files.get("file") or (
            next(iter(files.values())) if files else None
        )
        if file_entry is None:
            return _openai_error(400, "Missing 'file' upload.")
        orig_name, _mime, raw_bytes = file_entry
        if fields.get("filename"):
            orig_name = fields["filename"]
        if len(raw_bytes) > max_image_bytes:
            return _openai_error(413, "Image exceeds maximum allowed size (25 MiB).")

        raw_desc = (fields.get("description") or "").strip()
        raw_title = (fields.get("title") or "").strip() or None
        raw_keywords = (fields.get("keywords") or "").strip()
        keywords: list[str] = []
        if raw_keywords:
            try:
                parsed_kw = json.loads(raw_keywords)
                if isinstance(parsed_kw, list):
                    keywords = [str(k).strip() for k in parsed_kw if str(k).strip()]
                elif isinstance(parsed_kw, str) and parsed_kw.strip():
                    keywords = [
                        k.strip() for k in re.split(r"[,;]+", parsed_kw) if k.strip()
                    ]
            except json.JSONDecodeError:
                keywords = [
                    k.strip() for k in re.split(r"[,;]+", raw_keywords) if k.strip()
                ]

        if not raw_title and not keywords and raw_desc:
            p_title, p_desc, p_kws = parse_structured_response(raw_desc)
            if p_title or p_kws:
                raw_title = p_title
                raw_desc = p_desc or raw_desc
                keywords = p_kws

        if not raw_desc:
            return _openai_error(400, "Non-empty 'description' is required.")

        desc_res = ImageDescriptionResult(
            file=orig_name or "image",
            title=raw_title,
            description=raw_desc,
            keywords=keywords,
        )
        try:
            updated_bytes, used_backend, written_fields, media_type = (
                await asyncio.to_thread(
                    embed_image_metadata_bytes,
                    raw_bytes,
                    filename=orig_name or "image",
                    result=desc_res,
                    structured=bool(raw_title or keywords),
                    isolated=True,
                )
            )
        except DescribeError as exc:
            return _openai_error(exc.status_code, exc.message)

        return Response(
            content=updated_bytes,
            media_type=media_type,
            headers={
                "Content-Disposition": _content_disposition_attachment(
                    orig_name, "image.jpg"
                ),
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "default-src 'none'; sandbox",
                "X-RKLLM-Metadata-Backend": used_backend,
                "X-RKLLM-Metadata-Fields": ",".join(written_fields),
            },
        )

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

        last_user_idx: int | None = None
        for idx, m in enumerate(raw_messages):
            if m.get("role") == "user":
                last_user_idx = idx

        latest_user_images: list[str] = []
        historical_image_indices: list[int] = []
        req_images: list[str] = []
        for idx, m in enumerate(raw_messages):
            if m.get("role") == "user":
                _, imgs = extract_message_parts(m.get("content"))
                if imgs:
                    req_images.extend(imgs)
                    if idx == last_user_idx:
                        latest_user_images.extend(imgs)
                    else:
                        historical_image_indices.append(idx)

        raw_images: list[bytes] = []
        if req_images:
            target_has_vision = engine._profile_has_vision(target_model)
            if not target_has_vision:
                if latest_user_images:
                    vision_fallback = engine.resolve_vision_model(
                        prefer_interactive=True
                    )
                    if vision_fallback is not None:
                        logger.info(
                            "Auto-switching chat request with image(s) from non-vision model '%s' to vision model '%s'",
                            target_model,
                            vision_fallback,
                        )
                        target_model = vision_fallback
                        target_profile = engine.model_profiles[target_model]
                        target_has_vision = True
                elif historical_image_indices:
                    # Earlier image turns were already processed; strip raw image parts
                    # so the conversation can continue on the selected non-vision model.
                    for h_idx in historical_image_indices:
                        txt, _ = extract_message_parts(
                            raw_messages[h_idx].get("content")
                        )
                        cleaned_txt = txt.replace("<image>", "").strip()
                        raw_messages[h_idx]["content"] = (
                            f"[Attached image]\n{cleaned_txt}"
                            if cleaned_txt
                            else "[Attached image]"
                        )
                    req_images = []

            if req_images:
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

    _CLIENT_FAILOVER_TOOLS = frozenset(
        {"run_python", "read_document", "search_document"}
    )
    _SERVER_SIDE_TOOLS = (
        frozenset(
            {"web_search", "web_fetch", "web_browse", "render_pdf", "check_finnish"}
        )
        | _CLIENT_FAILOVER_TOOLS
    )
    _failover_tasks: dict[str, asyncio.Task[Any]] = {}

    def _cancel_failover_task(job_id: str) -> None:
        task = _failover_tasks.pop(job_id, None)
        if task is not None and not task.done():
            task.cancel()

    def _prompt_contains_exact_url(target_url: str, prompt: str) -> bool:
        trimmed = target_url.strip()
        if not trimmed or not prompt:
            return False
        for tok in prompt.split():
            cleaned = tok.lstrip("([<\"'").rstrip(".,;:!?)]>\"'")
            if cleaned == trimmed:
                return True
        return False

    def _latest_user_prompt_text(messages: list[dict[str, Any]]) -> str:
        for msg in reversed(messages):
            if str(msg.get("role") or "") == "user":
                c = msg.get("content")
                if isinstance(c, str):
                    return c
                if isinstance(c, list):
                    parts = [
                        str(p.get("text") or "")
                        for p in c
                        if isinstance(p, dict) and p.get("type") == "text"
                    ]
                    return "\n".join(parts)
                return ""
        return ""

    def _parse_tool_args(raw_args: Any) -> dict[str, Any]:
        if isinstance(raw_args, dict):
            return raw_args
        if isinstance(raw_args, str) and raw_args.strip():
            try:
                parsed = json.loads(raw_args)
                if isinstance(parsed, dict):
                    return parsed
            except Exception:
                pass
        return {}

    def _tool_call_signature(name: str, args: dict[str, Any], raw_args: Any) -> str:
        norm = name.strip().lower()
        if norm == "web_fetch":
            return f"web_fetch:{str(args.get('url') or '').strip()}"
        if norm == "web_browse":
            u = str(args.get("url") or "").strip()
            acts = normalize_web_fetch_actions(args.get("actions")) or []
            act_str = "|".join(
                f"{a.get('type', '')}:{a.get('target', '')}:{a.get('value', '')}:{a.get('key', '')}"
                for a in acts
                if isinstance(a, dict)
            )
            return f"web_browse:{u}::{act_str}"
        if norm == "web_search":
            q = str(args.get("query") or "").strip().lower()
            tr = str(args.get("time_range") or "").strip().lower()
            tp = str(args.get("topic") or "").strip().lower()
            if tr or tp:
                return f"web_search:{q}:{tr}:{tp}"
            return f"web_search:{q}"
        if norm == "run_python":
            code = str(args.get("code") or "")
            pkgs = json.dumps(args.get("packages") or [], sort_keys=True)
            digest = hashlib.sha256(f"{pkgs}\n{code}".encode("utf-8")).hexdigest()[:16]
            return f"run_python:{digest}"
        if norm == "read_document":
            fn = str(args.get("file") or args.get("filename") or "").strip().lower()
            sec = str(
                args.get("section")
                if args.get("section") is not None
                else (
                    args.get("page")
                    if args.get("page") is not None
                    else args.get("sheet") or ""
                )
            ).strip()
            sl = str(args.get("start_line") or 1)
            ml = str(args.get("max_lines") or 160)
            return f"read_document:{fn}:{sec}:{sl}:{ml}"
        if norm == "search_document":
            fn = str(args.get("file") or args.get("filename") or "").strip().lower()
            q = str(args.get("query") or args.get("term") or "").strip().lower()
            return f"search_document:{fn}:{q}"
        if norm == "render_pdf":
            title = str(args.get("title") or "").strip()
            fname = str(args.get("filename") or "").strip()
            content = str(
                args.get("content")
                if args.get("content") is not None
                else (args.get("markdown") or args.get("html") or "")
            )
            digest = hashlib.sha256(
                f"{title}\n{fname}\n{content}".encode("utf-8")
            ).hexdigest()[:16]
            return f"render_pdf:{digest}"
        return f"{norm}:{str(raw_args or '').strip()}"

    def _can_auto_execute_tool_calls(
        tool_calls: list[dict[str, Any]],
        *,
        req: ChatCompletionRequest,
        latest_user_prompt: str,
        job: ChatJob | None = None,
        force_server_client_tools: bool = False,
    ) -> bool:
        if not req.server_auto_tools or not tool_calls:
            return False
        declared_tools = set(_extract_tool_names(req.tools))
        if not declared_tools:
            return False
        forced_fn: str | None = None
        if isinstance(req.tool_choice, dict):
            fn_spec = req.tool_choice.get("function")
            if isinstance(fn_spec, dict) and isinstance(fn_spec.get("name"), str):
                forced_fn = fn_spec["name"].strip()
        client_connected = (
            False
            if (force_server_client_tools or job is None)
            else engine.job_manager.subscriber_count(job) > 0
        )
        for tc in tool_calls:
            fn = tc.get("function") or {}
            name = str(fn.get("name") or "").strip()
            if name not in _SERVER_SIDE_TOOLS or name not in declared_tools:
                return False
            if forced_fn and name != forced_fn:
                return False
            if name == "web_search":
                if (
                    engine.config.offline
                    or not engine.config.enable_web_search
                    or req.confirm_web_tools
                ):
                    return False
            elif name == "web_fetch":
                if not engine.config.enable_web_fetch:
                    return False
                if req.confirm_web_tools:
                    args = _parse_tool_args(fn.get("arguments"))
                    url = str(args.get("url") or "")
                    if not _prompt_contains_exact_url(url, latest_user_prompt):
                        return False
            elif name == "web_browse":
                if (
                    not engine.config.enable_web_fetch
                    or engine.config.web_fetch_backend == "http"
                    or req.confirm_web_tools
                ):
                    return False
            elif name == "run_python":
                if not engine.server_pyodide_available or client_connected:
                    return False
            elif name in ("read_document", "search_document"):
                if client_connected:
                    return False
            elif name == "render_pdf":
                if not engine.server_pyodide_available:
                    return False
        return True

    async def _execute_server_tool_call(
        tc: dict[str, Any],
        *,
        req: ChatCompletionRequest,
        prior_signatures: set[str],
        job_id: str | None = None,
    ) -> tuple[bool, str, str, list[str], list[dict[str, Any]]]:
        fn = tc.get("function") or {}
        name = str(fn.get("name") or "").strip()
        raw_args = fn.get("arguments")
        args = _parse_tool_args(raw_args)
        sig_key = _tool_call_signature(name, args, raw_args)
        if sig_key in prior_signatures:
            if name == "web_fetch":
                return (
                    False,
                    f"Duplicate web_fetch blocked: you already fetched '{args.get('url', '')}' in this turn (see result above). Copy a different URL verbatim from web_search, use web_browse to interact with page elements, or answer with the data you already have.",
                    "",
                    [],
                    [],
                )
            if name == "web_browse":
                return (
                    False,
                    f"Duplicate web_browse blocked: you already browsed '{args.get('url', '')}' with the same actions in this turn (see result above). Add or change 'actions' or answer with the data you already have.",
                    "",
                    [],
                    [],
                )
            if name == "web_search":
                return (
                    False,
                    f"Duplicate web_search blocked: you already searched for \"{args.get('query', '')}\" in this turn (see results above). Refine the query or call web_fetch on one of the returned URLs verbatim.",
                    "",
                    [],
                    [],
                )
            return (
                False,
                f"Duplicate tool call blocked: you already ran '{name}' with identical arguments in this turn.",
                "",
                [],
                [],
            )
        prior_signatures.add(sig_key)

        try:
            eff_private = normalize_private_mode(req.private_mode)
        except WebFetchError:
            eff_private = "no_web"

        if name == "web_search":
            if eff_private == "no_web":
                return (
                    False,
                    "All web actions are disabled in private (no-web) mode.",
                    "",
                    [],
                    [],
                )
            if eff_private == "bookmarks":
                return (
                    False,
                    "web_search is disabled in private mode.",
                    "",
                    [],
                    [],
                )
            query = str(args.get("query") or "")
            try:
                max_results = min(max(1, int(args.get("max_results") or 5)), 10)
            except (TypeError, ValueError):
                max_results = 5
            req_lang = str(args.get("language") or "").strip()
            if not req_lang and req.prompt_language.strip() not in ("", "auto"):
                req_lang = req.prompt_language.strip()
            req_time_range = str(args.get("time_range") or "").strip() or None
            req_topic = str(args.get("topic") or "").strip() or None
            req_region = str(args.get("region") or "").strip() or None
            try:
                data = await _run_web_search_with_bookmarks(
                    query,
                    max_results=max_results,
                    language=req_lang or None,
                    time_range=req_time_range,
                    topic=req_topic,
                    region=req_region,
                    services=req.web_search_services,
                )
                return (
                    True,
                    str(data.get("wrapped_content") or "(no results)"),
                    str(data.get("backend") or ""),
                    [],
                    [],
                )
            except WebFetchError as exc:
                return (False, f"web_search error: {exc.message}", "", [], [])
            except Exception as exc:
                return (False, f"web_search error: {exc}", "", [], [])

        if name in ("web_fetch", "web_browse"):
            is_browse = name == "web_browse"
            url = _sanitize_llm_tool_url(str(args.get("url") or ""))
            out_limit = max(500, min(int(req.tool_max_chars or 12000), 64000))
            try:
                max_chars = min(
                    max(500, int(args.get("max_chars") or out_limit)), out_limit
                )
            except (TypeError, ValueError):
                max_chars = out_limit
            try:
                if eff_private == "no_web":
                    return (
                        False,
                        "All web actions are disabled in private (no-web) mode.",
                        "",
                        [],
                        [],
                    )
                private_allowed: frozenset[str] | None = None
                if eff_private == "bookmarks":
                    private_allowed = _enforce_private_url_allowed(url)
                norm_actions = (
                    normalize_web_fetch_actions(args.get("actions"))
                    if is_browse
                    else None
                )
                eff_mode = (
                    "browser"
                    if is_browse
                    else (
                        "http"
                        if req.confirm_web_tools
                        else normalize_web_fetch_backend(
                            engine.config.web_fetch_backend
                        )
                    )
                )
                fetch_kwargs: dict[str, Any] = {"max_chars": max_chars}
                arg_query = str(args.get("query") or "").strip()
                try:
                    sig = inspect.signature(web_fetcher)
                    has_var_kw = any(
                        p.kind == inspect.Parameter.VAR_KEYWORD
                        for p in sig.parameters.values()
                    )
                    if has_var_kw or "mode" in sig.parameters:
                        fetch_kwargs["mode"] = eff_mode
                    if norm_actions and (has_var_kw or "actions" in sig.parameters):
                        fetch_kwargs["actions"] = norm_actions
                    if arg_query and (has_var_kw or "query" in sig.parameters):
                        fetch_kwargs["query"] = arg_query
                    if private_allowed is not None and (
                        has_var_kw or "allowed_hosts" in sig.parameters
                    ):
                        fetch_kwargs["allowed_hosts"] = private_allowed
                except (TypeError, ValueError):
                    pass
                result = await asyncio.to_thread(web_fetcher, url, **fetch_kwargs)
                data = result.to_dict()
                return (
                    True,
                    str(
                        data.get("wrapped_content")
                        or data.get("content")
                        or "(empty response)"
                    ),
                    str(data.get("rendered_with") or ""),
                    [],
                    [],
                )
            except WebFetchError as exc:
                return (False, f"{name} error: {exc.message}", "", [], [])
            except Exception as exc:
                return (False, f"{name} error: {exc}", "", [], [])

        out_limit = max(500, min(int(req.tool_max_chars or 12000), 64000))
        if name == "run_python":
            if not engine.server_pyodide_available:
                return (
                    False,
                    "run_python is unavailable on this host (chromium-sandbox disabled or missing OS isolation).",
                    "",
                    [],
                    [],
                )
            code = str(args.get("code") or "")
            raw_pkgs = args.get("packages")
            raw_opt_pkgs = args.get("optional_packages")
            pkgs: list[str] = []
            for seq in (raw_pkgs, raw_opt_pkgs):
                if isinstance(seq, list):
                    for p in seq:
                        ps = str(p or "").strip()
                        if ps and ps not in pkgs:
                            pkgs.append(ps)
            text_files, binary_files = (
                engine.job_manager.load_job_attachments(job_id) if job_id else ({}, {})
            )
            try:
                res = await asyncio.to_thread(
                    engine.chromium_sandbox.run_python,
                    code,
                    files=text_files,
                    binary_files=binary_files,
                    packages=pkgs,
                    max_output_chars=out_limit,
                )
                return (
                    bool(res.get("ok")),
                    str(res.get("output") or "(no output)"),
                    "chromium-sandbox",
                    list(res.get("images") or []),
                    list(res.get("files") or []),
                )
            except ChromiumSandboxError as exc:
                return (
                    False,
                    f"run_python error: {exc.message}",
                    "chromium-sandbox",
                    [],
                    [],
                )
            except Exception as exc:
                return (
                    False,
                    f"run_python error: {exc}",
                    "chromium-sandbox",
                    [],
                    [],
                )

        if name in ("read_document", "search_document"):
            text_files, binary_files = (
                engine.job_manager.load_job_attachments(job_id) if job_id else ({}, {})
            )
            sb = engine.chromium_sandbox if engine.server_pyodide_available else None
            rendered = (
                "chromium-sandbox" if (sb is not None and binary_files) else "native"
            )
            try:
                fn_exec = (
                    execute_read_document
                    if name == "read_document"
                    else execute_search_document
                )
                ok, output = await asyncio.to_thread(
                    fn_exec,
                    args,
                    text_files=text_files,
                    binary_files=binary_files,
                    sandbox_manager=sb,
                    max_output_chars=out_limit,
                )
                return (ok, output, rendered, [], [])
            except Exception as exc:
                return (False, f"{name} error: {exc}", rendered, [], [])

        if name == "render_pdf":
            if not engine.server_pyodide_available:
                return (
                    False,
                    "render_pdf is unavailable on this host (chromium-sandbox disabled or missing OS isolation).",
                    "",
                    [],
                    [],
                )
            raw_content = (
                args.get("content")
                if args.get("content") is not None
                else (
                    args.get("html")
                    if args.get("html") is not None
                    else args.get("markdown")
                )
            )
            content = str(raw_content or "")
            if not content.strip():
                return (
                    False,
                    "render_pdf error: provide non-empty HTML or Markdown 'content'.",
                    "chromium-sandbox",
                    [],
                    [],
                )
            if len(content) > 512_000:
                return (
                    False,
                    "render_pdf error: content exceeds maximum 512,000 characters.",
                    "chromium-sandbox",
                    [],
                    [],
                )
            title = str(args.get("title") or "Document").strip()[:120] or "Document"
            raw_fname = str(args.get("filename") or f"{title}.pdf").strip()
            safe_fname = sanitize_sandbox_filename(raw_fname) or "document.pdf"
            if not safe_fname.lower().endswith(".pdf"):
                safe_fname = f"{safe_fname}.pdf"
            try:
                pdf_bytes = await asyncio.to_thread(
                    engine.chromium_sandbox.render_pdf,
                    content,
                    title=title,
                )
                data_url = "data:application/pdf;base64," + base64.b64encode(
                    pdf_bytes
                ).decode("ascii")
                return (
                    True,
                    f"Rendered PDF: {safe_fname} ({len(pdf_bytes)} bytes, engine=chromium-sandbox)",
                    "chromium-sandbox",
                    [],
                    [
                        {
                            "name": safe_fname,
                            "mime": "application/pdf",
                            "size": len(pdf_bytes),
                            "dataUrl": data_url,
                        }
                    ],
                )
            except ChromiumSandboxError as exc:
                return (
                    False,
                    f"render_pdf error: {exc.message}",
                    "chromium-sandbox",
                    [],
                    [],
                )
            except Exception as exc:
                return (
                    False,
                    f"render_pdf error: {exc}",
                    "chromium-sandbox",
                    [],
                    [],
                )

        if name == "check_finnish":
            if not engine.has_voikko:
                return (
                    False,
                    "check_finnish is unavailable on this host (libvoikko not installed).",
                    "voikko",
                    [],
                    [],
                )
            raw_text = str(args.get("text") or "")
            if not raw_text.strip():
                return (
                    False,
                    "check_finnish error: provide non-empty Finnish 'text'.",
                    "voikko",
                    [],
                    [],
                )
            check_gram = args.get("check_grammar", True)
            desc_lang = str(args.get("description_lang") or "fi")
            try:
                res = await asyncio.to_thread(
                    engine.voikko.validate_text,
                    raw_text,
                    check_grammar=bool(check_gram),
                    description_lang=desc_lang,
                )
                return (
                    True,
                    json.dumps(res, ensure_ascii=False),
                    "voikko",
                    [],
                    [],
                )
            except VoikkoError as exc:
                return (False, f"check_finnish error: {exc.message}", "voikko", [], [])
            except Exception as exc:
                return (False, f"check_finnish error: {exc}", "voikko", [], [])

        return (False, f"Tool '{name}' cannot be executed on the server.", "", [], [])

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
            current_messages = list(raw_messages)
            current_images = list(raw_images)
            latest_user_prompt = _latest_user_prompt_text(current_messages)
            max_rounds = max(0, min(int(req.max_tool_rounds), 10))
            tool_round = 0
            force_final_synthesis = False
            eff_max_thinking = _resolve_max_thinking_tokens(req)
            prior_signatures: set[str] = set()
            last_tool_error: tuple[str, str] | None = None
            consecutive_same_err = 0

            while True:
                if job._cancel_requested:
                    engine.job_manager.finish_cancelled(job)
                    return

                round_t0 = time.monotonic()
                should_auto_exec = False
                round_stats = GenerationStats()
                queue_wait_ms = 0.0
                acq_t0 = time.monotonic()

                async with engine.acquire_slot(
                    kind="chat",
                    model=target_model,
                    is_async=True,
                    waiter_id=job.job_id,
                    raw_images=current_images or None,
                    priority=(tool_round > 0),
                ):
                    queue_wait_ms = (time.monotonic() - acq_t0) * 1000.0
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
                            req_log.on_finish(
                                GenerationStats(error=str(exc)),
                                error_code=500,
                                error_message=f"Failed to load model '{target_model}'.",
                            )
                            engine.job_manager.finish_failed(
                                job,
                                message=f"Failed to load model '{target_model}'.",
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
                    round_messages = current_messages
                    round_tools = req.tools
                    round_tool_choice = (
                        None
                        if (force_final_synthesis and req.tool_choice == "required")
                        else req.tool_choice
                    )
                    round_parse_tools = False if force_final_synthesis else parse_tools
                    if force_final_synthesis:
                        round_messages = [dict(m) for m in current_messages]
                        synth_note = (
                            "\n\n[System note: Tool call limit reached. Do not call any more "
                            "tools; provide your best final answer now summarizing what you "
                            "found and noting any missing data or blockers.]"
                        )
                        if round_messages and round_messages[-1].get("role") == "tool":
                            round_messages[-1]["content"] = (
                                str(round_messages[-1].get("content") or "")
                                + synth_note
                            )
                        else:
                            round_messages.append(
                                {"role": "system", "content": synth_note.strip()}
                            )

                    prepared = prepare_chat_prompt(
                        round_messages,
                        template=engine.chat_template,
                        model_name=engine._model_hint,
                        enable_thinking=enable_thinking,
                        tools=round_tools,
                        tool_choice=round_tool_choice,
                        response_format=req.response_format,
                        hf_tokenizer=engine.hf_tokenizer,
                    )
                    if prepared.images and not isinstance(
                        prepared.prompt_or_tokens, str
                    ):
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
                        parse_tools=round_parse_tools,
                        stop_sequences=stop_sequences,
                    )
                    req_log.on_start(
                        prompt_or_tokens=prepared.prompt_or_tokens,
                        chat_template=engine.chat_template,
                        enable_thinking=enable_thinking,
                        checkpoint_on=(
                            bool(engine._checkpoint_params())
                            and not bool(current_images)
                        ),
                        sampling_params=sampling_params,
                        max_new_tokens=max_new_tokens,
                    )
                    engine.job_manager.publish_status(
                        job,
                        "vision" if current_images else "prefill",
                        queue_position=0,
                        queue_depth=engine.queued,
                    )
                    preencoded_image = (
                        await engine._prepare_vision_batch_if_exclusive(current_images)
                        if current_images
                        else None
                    )
                    queue, future = engine._start_generation(
                        prompt_or_tokens=prepared.prompt_or_tokens,
                        role=prepared.role,
                        enable_thinking=enable_thinking,
                        max_new_tokens=max_new_tokens,
                        sampling_params=sampling_params,
                        system_prompt=prepared.system_prompt,
                        runtime_tools_json=prepared.runtime_tools_json,
                        raw_images=current_images or None,
                        preencoded_image=preencoded_image,
                        prompt_cache_key=req.prompt_cache_key,
                    )
                    preencoded_image = None
                    stats = GenerationStats()
                    tool_index = 0
                    aborted_sent = False
                    can_cap_thinking = (
                        eff_max_thinking is not None
                        and enable_thinking
                        and isinstance(prepared.prompt_or_tokens, str)
                        and not current_images
                    )
                    raw_thinking_chunks: list[str] = []
                    thinking_tok_est = 0
                    thinking_capped = False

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
                                    delta_tools.append(
                                        tc.to_openai_dict(index=tool_index)
                                    )
                                    tool_index += 1
                                engine.job_manager.append_delta(
                                    job,
                                    content=delta.content,
                                    reasoning_content=delta.reasoning_content,
                                    tool_calls=delta_tools or None,
                                )
                                if (
                                    can_cap_thinking
                                    and not thinking_capped
                                    and parser.in_thinking
                                    and not parser.content_text
                                    and tool_index == 0
                                ):
                                    raw_thinking_chunks.append(payload)
                                    thinking_tok_est += max(1, len(payload) // 4)
                                    if thinking_tok_est >= eff_max_thinking:
                                        thinking_capped = True
                                        stats.stopped_by_seq = True
                                        engine.abort_current(stopped_by_seq=True)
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

                    if (
                        thinking_capped
                        and not job._cancel_requested
                        and not (stats.error and not stats.stopped_by_seq)
                        and isinstance(prepared.prompt_or_tokens, str)
                    ):
                        close_tag = _thinking_close_tag(engine.chat_template)
                        close_delta = parser.feed(close_tag)
                        if close_delta.reasoning_content or close_delta.content:
                            engine.job_manager.append_delta(
                                job,
                                content=close_delta.content,
                                reasoning_content=close_delta.reasoning_content,
                            )
                        cont_prompt = (
                            prepared.prompt_or_tokens
                            + "".join(raw_thinking_chunks)
                            + close_tag
                        )
                        rem_tokens = (
                            max(64, max_new_tokens - stats.completion_tokens)
                            if max_new_tokens > 0
                            else engine.config.max_context_len
                        )
                        phase1_stats = stats
                        q2, f2 = engine._start_generation(
                            prompt_or_tokens=cont_prompt,
                            role=prepared.role,
                            enable_thinking=False,
                            max_new_tokens=rem_tokens,
                            sampling_params=sampling_params,
                            system_prompt=prepared.system_prompt,
                            runtime_tools_json=prepared.runtime_tools_json,
                            raw_images=None,
                            preencoded_image=None,
                            prompt_cache_key=None,
                        )
                        stats2 = GenerationStats()
                        aborted_sent2 = False
                        try:
                            while True:
                                if job._cancel_requested and not aborted_sent2:
                                    aborted_sent2 = True
                                    engine.abort_current()
                                try:
                                    kind2, payload2 = await asyncio.wait_for(
                                        q2.get(), timeout=0.25
                                    )
                                except TimeoutError:
                                    continue
                                if kind2 == "text":
                                    req_log.on_raw_chunk(payload2)
                                    delta2 = parser.feed(payload2)
                                    delta_tools2: list[dict[str, Any]] = []
                                    for tc in delta2.tool_calls:
                                        if (
                                            not req.parallel_tool_calls
                                            and tool_index >= 1
                                        ):
                                            continue
                                        delta_tools2.append(
                                            tc.to_openai_dict(index=tool_index)
                                        )
                                        tool_index += 1
                                    engine.job_manager.append_delta(
                                        job,
                                        content=delta2.content,
                                        reasoning_content=delta2.reasoning_content,
                                        tool_calls=delta_tools2 or None,
                                    )
                                    if delta2.stopped:
                                        stats2.stopped_by_seq = True
                                        engine.abort_current(stopped_by_seq=True)
                                elif kind2 == "error":
                                    stats2.error = str(payload2)
                                elif kind2 == "done":
                                    stopped2 = stats2.stopped_by_seq
                                    prev_err2 = stats2.error
                                    stats2 = payload2
                                    stats2.stopped_by_seq = stopped2
                                    if prev_err2 and not stats2.error:
                                        stats2.error = prev_err2
                                    break
                        except BaseException:
                            engine.abort_current()
                            raise
                        finally:
                            try:
                                final_stats2 = await asyncio.shield(f2)
                                if (
                                    not stats2.prompt_tokens
                                    and final_stats2.prompt_tokens
                                ):
                                    stats2 = final_stats2
                            except BaseException:
                                pass
                        stats = GenerationStats(
                            prompt_tokens=phase1_stats.prompt_tokens,
                            prefill_tokens=phase1_stats.prefill_tokens,
                            cached_tokens=phase1_stats.cached_tokens,
                            completion_tokens=(
                                phase1_stats.completion_tokens
                                + stats2.completion_tokens
                            ),
                            prefill_time_ms=(
                                phase1_stats.prefill_time_ms + stats2.prefill_time_ms
                            ),
                            generate_time_ms=(
                                phase1_stats.generate_time_ms + stats2.generate_time_ms
                            ),
                            hit_eos=stats2.hit_eos,
                            stopped_by_seq=stats2.stopped_by_seq,
                            aborted=stats2.aborted,
                            error=stats2.error,
                            prompt_cache_hit=phase1_stats.prompt_cache_hit,
                        )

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

                    tail = parser.finish(
                        truncated=_hit_length_limit(stats, max_new_tokens)
                    )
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
                        stats,
                        max_new_tokens,
                        has_tool_calls=(tool_index > 0),
                        truncated_tool_call=parser.truncated_tool_call,
                    )
                    req_log.on_finish(stats, finish_reason=reason, parser=parser)
                    round_stats = stats

                    should_auto_exec = (
                        not force_final_synthesis
                        and tool_index > 0
                        and not parser.truncated_tool_call
                        and tool_round < max_rounds
                        and _can_auto_execute_tool_calls(
                            job.tool_calls,
                            req=req,
                            latest_user_prompt=latest_user_prompt,
                            job=job,
                        )
                    )
                    if not should_auto_exec:
                        final_round_elapsed_ms = max(
                            0, int(round((time.monotonic() - round_t0) * 1000.0))
                        )
                        usage_out = _usage_payload(stats, queue_wait_ms=queue_wait_ms)
                        if (
                            not force_final_synthesis
                            and tool_index > 0
                            and not parser.truncated_tool_call
                            and req.suspend_on_tool_call
                        ):
                            engine.job_manager.suspend_for_tool(
                                job,
                                finish_reason=reason,
                                usage=usage_out,
                            )
                        else:
                            engine.job_manager.finish_completed(
                                job,
                                finish_reason=reason,
                                usage=usage_out,
                                elapsed_ms=final_round_elapsed_ms,
                            )
                        return

                # Execute server-side tools outside the NPU slot so other requests aren't blocked.
                engine.job_manager.publish_status(
                    job,
                    "running_tool",
                    queue_position=0,
                    queue_depth=engine.queued,
                )
                tool_results: list[dict[str, Any]] = []
                assistant_msg: dict[str, Any] = {
                    "role": "assistant",
                    "content": job.content or "",
                }
                if job.tool_calls:
                    assistant_msg["tool_calls"] = list(job.tool_calls)
                current_messages.append(assistant_msg)

                max_calls_per_round = 4
                for tc_idx, tc in enumerate(list(job.tool_calls)):
                    if job._cancel_requested:
                        break
                    fn = tc.get("function") or {}
                    tc_name = str(fn.get("name") or "")
                    tc_id = str(tc.get("id") or "")
                    tool_t0 = time.monotonic()
                    tc_images: list[str] = []
                    tc_files: list[dict[str, Any]] = []
                    if tc_idx >= max_calls_per_round:
                        ok = False
                        output = (
                            f"Tool call skipped: maximum {max_calls_per_round} "
                            "server tool calls per turn."
                        )
                        rendered_with = ""
                    else:
                        ok, output, rendered_with, tc_images, tc_files = (
                            await _execute_server_tool_call(
                                tc,
                                req=req,
                                prior_signatures=prior_signatures,
                                job_id=job.job_id,
                            )
                        )
                    tool_elapsed_ms = max(
                        0, int(round((time.monotonic() - tool_t0) * 1000.0))
                    )
                    if not ok:
                        err_pair = (tc_name, output)
                        if last_tool_error == err_pair:
                            consecutive_same_err += 1
                        else:
                            last_tool_error = err_pair
                            consecutive_same_err = 1
                    else:
                        last_tool_error = None
                        consecutive_same_err = 0

                    tool_result_entry: dict[str, Any] = {
                        "tool_call_id": tc_id,
                        "name": tc_name,
                        "ok": ok,
                        "output": output,
                        "rendered_with": rendered_with,
                        "elapsed_ms": tool_elapsed_ms,
                    }
                    if tc_images:
                        tool_result_entry["images"] = tc_images
                    if tc_files:
                        tool_result_entry["files"] = tc_files
                    tool_results.append(tool_result_entry)
                    tool_msg: dict[str, Any] = {
                        "role": "tool",
                        "content": output,
                    }
                    if tc_id:
                        tool_msg["tool_call_id"] = tc_id
                    if tc_name:
                        tool_msg["name"] = tc_name
                    current_messages.append(tool_msg)

                if isinstance(job.request_payload, dict):
                    job.request_payload["messages"] = list(current_messages)

                round_elapsed_ms = max(
                    0, int(round((time.monotonic() - round_t0) * 1000.0))
                )
                round_usage = _usage_payload(round_stats, queue_wait_ms=queue_wait_ms)
                engine.job_manager.commit_server_tool_turn(
                    job,
                    tool_results=tool_results,
                    usage=round_usage,
                    elapsed_ms=round_elapsed_ms,
                )

                if job._cancel_requested:
                    engine.job_manager.finish_cancelled(job, usage=round_usage)
                    return

                tool_round += 1
                if consecutive_same_err >= 3 or tool_round >= max_rounds:
                    force_final_synthesis = True
        except asyncio.CancelledError:
            if not job.is_terminal:
                engine.job_manager.finish_cancelled(job)
        except Exception:
            logger.exception("Unhandled error in async chat job %s", job.job_id)
            if not job.is_terminal:
                engine.job_manager.finish_failed(
                    job,
                    message="Internal error executing async chat job.",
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
                request_payload=req.model_dump(
                    exclude_none=True, exclude={"attachments"}
                ),
            )
        except JobQueueFullError as exc:
            return _openai_error(
                429, str(exc), error_type="rate_limit_error", code="queue_full"
            )

        if created_new:
            if req.attachments:
                try:
                    engine.job_manager.save_job_attachments(job.job_id, req.attachments)
                except ValueError as exc:
                    engine.job_manager.finish_failed(
                        job,
                        message=str(exc),
                        error_type="invalid_request_error",
                        code=400,
                    )
                    try:
                        engine.job_manager.delete(job.job_id)
                    except ValueError:
                        pass
                    return _openai_error(400, str(exc))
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
    async def create_chat_job(
        req: ChatCompletionRequest,
        x_rkllm_harness_token: str | None = Header(
            default=None, alias="X-RKLLM-Harness-Token"
        ),
    ):
        if req.server_auto_tools and not engine.config.api_key:
            _require_harness_token(x_rkllm_harness_token)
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

    def _schedule_disconnect_failover(job: ChatJob) -> None:
        if (
            job.is_terminal
            or job._cancel_requested
            or job.status != "awaiting_client_tool"
            or engine.job_manager.subscriber_count(job) > 0
            or not isinstance(job.request_payload, dict)
            or not job.request_payload.get("server_auto_tools")
            or not job.tool_calls
        ):
            return
        existing = _failover_tasks.get(job.job_id)
        if existing is not None and not existing.done():
            return

        async def _failover_worker() -> None:
            try:
                payload_snap = dict(job.request_payload or {})
                try:
                    grace = max(
                        0.0,
                        min(
                            float(payload_snap.get("client_failover_grace_s", 5.0)),
                            30.0,
                        ),
                    )
                except (TypeError, ValueError):
                    grace = 5.0
                if grace > 0:
                    await asyncio.sleep(grace)
                if (
                    job.is_terminal
                    or job._cancel_requested
                    or job.status != "awaiting_client_tool"
                    or engine.job_manager.subscriber_count(job) > 0
                    or not isinstance(job.request_payload, dict)
                    or not job.tool_calls
                ):
                    return
                updated_payload = dict(job.request_payload)
                try:
                    cont_req = ChatCompletionRequest.model_validate(updated_payload)
                except Exception:
                    return
                msgs = list(updated_payload.get("messages") or [])
                latest_prompt = _latest_user_prompt_text(msgs)
                pending_tcs = list(job.tool_calls)
                if not _can_auto_execute_tool_calls(
                    pending_tcs,
                    req=cont_req,
                    latest_user_prompt=latest_prompt,
                    job=job,
                    force_server_client_tools=True,
                ):
                    return

                prior_sigs: set[str] = set()
                assistant_msg: dict[str, Any] = {
                    "role": "assistant",
                    "content": job.content or "",
                    "tool_calls": pending_tcs,
                }
                msgs.append(assistant_msg)
                tool_results: list[dict[str, Any]] = []
                for tc in pending_tcs[:4]:
                    if job._cancel_requested:
                        return
                    fn = tc.get("function") or {}
                    tc_name = str(fn.get("name") or "")
                    tc_id = str(tc.get("id") or "")
                    t0 = time.monotonic()
                    ok, output, rendered_with, tc_images, tc_files = (
                        await _execute_server_tool_call(
                            tc,
                            req=cont_req,
                            prior_signatures=prior_sigs,
                            job_id=job.job_id,
                        )
                    )
                    res_entry: dict[str, Any] = {
                        "tool_call_id": tc_id,
                        "name": tc_name,
                        "ok": ok,
                        "output": output,
                        "rendered_with": rendered_with,
                        "elapsed_ms": max(
                            0, int(round((time.monotonic() - t0) * 1000.0))
                        ),
                    }
                    if tc_images:
                        res_entry["images"] = tc_images
                    if tc_files:
                        res_entry["files"] = tc_files
                    tool_results.append(res_entry)
                    tmsg: dict[str, Any] = {"role": "tool", "content": output}
                    if tc_id:
                        tmsg["tool_call_id"] = tc_id
                    if tc_name:
                        tmsg["name"] = tc_name
                    msgs.append(tmsg)

                if (
                    job.is_terminal
                    or job._cancel_requested
                    or job.status != "awaiting_client_tool"
                ):
                    return
                updated_payload["messages"] = msgs
                try:
                    cont_req = ChatCompletionRequest.model_validate(updated_payload)
                except Exception:
                    return
                validated = _validate_chat_request(cont_req)
                if isinstance(validated, JSONResponse):
                    return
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
                engine.job_manager.commit_server_tool_turn(
                    job,
                    tool_results=tool_results,
                    usage=job.usage,
                    elapsed_ms=0,
                )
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
                    name=f"rkllm-{job.job_id}-failover",
                )
            except asyncio.CancelledError:
                return
            except Exception:
                logger.exception("Disconnect failover failed for job %s", job.job_id)
            finally:
                _failover_tasks.pop(job.job_id, None)

        _failover_tasks[job.job_id] = asyncio.create_task(
            _failover_worker(), name=f"rkllm-{job.job_id}-grace"
        )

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
        _cancel_failover_task(job.job_id)
        try:
            sub_q = engine.job_manager.subscribe(job)
        except JobSubscriberLimitError as exc:
            return _openai_error(429, str(exc))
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
                _schedule_disconnect_failover(job)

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
        _cancel_failover_task(job.job_id)
        job._cancel_requested = True
        if job.status == "awaiting_client_tool":
            engine.job_manager.finish_cancelled(job)
        elif engine.cancel_queued_waiter(job.job_id):
            engine.job_manager.finish_cancelled(job)
        elif engine.is_slot_holder(job.job_id):
            engine.abort_current()
        elif (
            job.status == "running_tool"
            and job._task is not None
            and not job._task.done()
        ):
            job._task.cancel()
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
    async def submit_chat_job_tool_result(
        job_id: str,
        body: ToolResultRequest,
        x_rkllm_harness_token: str | None = Header(
            default=None, alias="X-RKLLM-Harness-Token"
        ),
    ):
        job = engine.job_manager.get(job_id)
        if job is None:
            return _openai_error(404, f"Job '{job_id}' not found")
        if job.status != "awaiting_client_tool":
            return _openai_error(
                409,
                f"Job '{job_id}' is '{job.status}', not 'awaiting_client_tool'.",
                code="invalid_job_state",
            )
        _cancel_failover_task(job.job_id)
        if not isinstance(job.request_payload, dict):
            return _openai_error(
                409,
                f"Job '{job_id}' has no saved request payload for continuation.",
                code="missing_request_payload",
            )
        if job.request_payload.get("server_auto_tools") and not engine.config.api_key:
            _require_harness_token(x_rkllm_harness_token)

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
    async def chat_completions(
        req: ChatCompletionRequest,
        request: Request,
        x_rkllm_harness_token: str | None = Header(
            default=None, alias="X-RKLLM-Harness-Token"
        ),
    ):
        if req.background:
            await verify_same_origin(request)
            if req.server_auto_tools and not engine.config.api_key:
                _require_harness_token(x_rkllm_harness_token)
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
                acq_t0 = time.monotonic()
                try:
                    await stack.enter_async_context(
                        engine.acquire_slot(
                            kind="chat",
                            model=target_model,
                            request=request,
                            raw_images=raw_images or None,
                        )
                    )
                except _ClientDisconnectedWhileQueued:
                    await _cleanup_stream()
                    return JSONResponse(status_code=499, content={})
                stream_queue_wait_ms = (time.monotonic() - acq_t0) * 1000.0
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
                    return _openai_error(500, f"Failed to load model '{target_model}'.")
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
                preencoded_image = (
                    await engine._prepare_vision_batch_if_exclusive(raw_images)
                    if raw_images
                    else None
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
                    preencoded_image=preencoded_image,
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

                    tail = parser.finish(
                        truncated=_hit_length_limit(stats, max_new_tokens)
                    )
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
                        truncated_tool_call=parser.truncated_tool_call,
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
                                "usage": _usage_payload(
                                    stats, queue_wait_ms=stream_queue_wait_ms
                                ),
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
            acq_t0 = time.monotonic()
            async with engine.acquire_slot(
                kind="chat",
                model=target_model,
                request=request,
                raw_images=raw_images or None,
            ):
                nonstream_queue_wait_ms = (time.monotonic() - acq_t0) * 1000.0
                try:
                    await engine._ensure_active_model_locked(target_model)
                except Exception as exc:
                    logger.exception("Failed to switch to model '%s'", target_model)
                    req_log.on_finish(
                        GenerationStats(error=str(exc)),
                        error_code=500,
                        error_message=f"Failed to load model '{target_model}'.",
                    )
                    return _openai_error(500, f"Failed to load model '{target_model}'.")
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
                preencoded_image = (
                    await engine._prepare_vision_batch_if_exclusive(raw_images)
                    if raw_images
                    else None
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
                    preencoded_image=preencoded_image,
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

                tail = parser.finish(truncated=_hit_length_limit(stats, max_new_tokens))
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
                    stats,
                    max_new_tokens,
                    has_tool_calls=bool(tool_calls),
                    truncated_tool_call=parser.truncated_tool_call,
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
                    "usage": _usage_payload(
                        stats, queue_wait_ms=nonstream_queue_wait_ms
                    ),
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
                acq_t0 = time.monotonic()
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
                stream_queue_wait_ms = (time.monotonic() - acq_t0) * 1000.0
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
                    return _openai_error(500, f"Failed to load model '{target_model}'.")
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
                                "usage": _usage_payload(
                                    stats, queue_wait_ms=stream_queue_wait_ms
                                ),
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
            acq_t0 = time.monotonic()
            async with engine.acquire_slot(
                kind="completion",
                model=target_model,
                request=request,
            ):
                nonstream_queue_wait_ms = (time.monotonic() - acq_t0) * 1000.0
                try:
                    await engine._ensure_active_model_locked(target_model)
                except Exception as exc:
                    logger.exception("Failed to switch to model '%s'", target_model)
                    req_log.on_finish(
                        GenerationStats(error=str(exc)),
                        error_code=500,
                        error_message=f"Failed to load model '{target_model}'.",
                    )
                    return _openai_error(500, f"Failed to load model '{target_model}'.")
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
                    "usage": _usage_payload(
                        stats, queue_wait_ms=nonstream_queue_wait_ms
                    ),
                }
        except _ClientDisconnectedWhileQueued:
            return JSONResponse(status_code=499, content={})

    if webui_root is not None:
        _index_csp = (
            "default-src 'self'; "
            "script-src 'self'; "
            "style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; "
            "media-src 'self' blob:; "
            "connect-src 'self'; "
            "frame-src 'self'; "
            "object-src 'none'; "
            "base-uri 'self'; "
            "form-action 'self'; "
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
            "app.js": (
                "application/javascript; charset=utf-8",
                {"Cache-Control": "no-cache"},
            ),
            "style.css": (
                "text/css; charset=utf-8",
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

        @app.get("/app.js", include_in_schema=False)
        async def webui_app_js():
            return _serve_asset("app.js")

        @app.get("/style.css", include_in_schema=False)
        async def webui_style_css():
            return _serve_asset("style.css")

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
