from collections.abc import AsyncIterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from dataclasses import dataclass
from dataclasses import field
from fastapi import Depends
from fastapi import FastAPI
from fastapi import Header
from fastapi import HTTPException
from fastapi import Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.responses import JSONResponse
from fastapi.responses import StreamingResponse
from pathlib import Path
from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field
from rkllm.chat import OutputStreamParser
from rkllm.chat import prepare_chat_prompt
from rkllm.chat import resolve_chat_template
from rkllm.pyodide_cache import PyodideAssetCache
from rkllm.pyodide_cache import PyodideCacheError
from rkllm.RKLLM import RKLLM
from rkllm.types import LLMCallState
from rkllm.types import RKLLMCheckpointParam
from rkllm.types import RKLLMSamplingParam
from rkllm.web_fetch import DEFAULT_MAX_CHARS
from rkllm.web_fetch import safe_web_fetch
from rkllm.web_fetch import WebFetchError
from typing import Any
import asyncio
import json
import logging
import sys
import time
import uuid


logger = logging.getLogger("rkllm.server")


@dataclass
class ServerConfig:
    model_path: str
    model_name: str
    chat_template: str = "auto"
    tokenizer: str | None = None
    max_context_len: int = 4096
    max_new_tokens: int = -1
    top_k: int = 1
    top_p: float = 0.9
    temperature: float = 0.8
    repeat_penalty: float = 1.1
    frequency_penalty: float = 0.0
    presence_penalty: float = 0.0
    embed_flash: int = 1
    enabled_cpus_order: list[int] | None = None
    enable_thinking: bool = False
    checkpoint: bool = False
    checkpoint_interval: int = 128
    checkpoint_max_count: int = 2
    lora_model_path: str | None = None
    prompt_cache_path: str | None = None
    api_key: str | None = None
    webui_dir: str | None = None
    enable_web_fetch: bool = True
    enable_pyodide_cache: bool = True
    pyodide_cache_dir: str | None = None
    pyodide_max_cache_mb: int = 500
    show_perf: bool = False
    created: int = field(default_factory=lambda: int(time.time()))


@dataclass
class GenerationStats:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    prefill_time_ms: float = 0.0
    generate_time_ms: float = 0.0
    memory_usage_mb: float = 0.0
    hit_eos: bool = False
    stopped_by_seq: bool = False
    error: str | None = None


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
    frequency_penalty: float | None = None
    presence_penalty: float | None = None
    stop: str | list[str] | None = None


class WebFetchRequest(BaseModel):
    model_config = ConfigDict(extra="allow")

    url: str = Field(..., min_length=1, max_length=4096)
    max_chars: int = DEFAULT_MAX_CHARS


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
    temperature: float | None = None,
    top_p: float | None = None,
    top_k: int | None = None,
    repeat_penalty: float | None = None,
    frequency_penalty: float | None = None,
    presence_penalty: float | None = None,
) -> RKLLMSamplingParam:
    # OpenAI clients often pass temperature=0.0 for deterministic decoding.
    # Map temperature <= 0 to greedy top_k=1 with a tiny positive temperature.
    eff_temp = config.temperature if temperature is None else float(temperature)
    eff_top_k = config.top_k if top_k is None else int(top_k)
    if eff_temp <= 0.0:
        eff_temp = 0.01
        eff_top_k = 1
    return RKLLMSamplingParam(
        top_k=max(1, eff_top_k),
        top_p=float(config.top_p if top_p is None else top_p),
        temperature=eff_temp,
        repeat_penalty=float(
            config.repeat_penalty if repeat_penalty is None else repeat_penalty
        ),
        frequency_penalty=float(
            config.frequency_penalty if frequency_penalty is None else frequency_penalty
        ),
        presence_penalty=float(
            config.presence_penalty if presence_penalty is None else presence_penalty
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


class RKLLMServerEngine:
    """Owns a single RKLLM handle behind a strict FIFO asyncio.Lock."""

    def __init__(
        self,
        config: ServerConfig,
        *,
        model: RKLLM | None = None,
        hf_tokenizer: Any = None,
        rkllm_lib: Any = None,
    ):
        self.config = config
        self._external_model = model is not None
        self.model: RKLLM | None = model
        self.hf_tokenizer = hf_tokenizer
        self._rkllm_lib = rkllm_lib
        self._model_hint = f"{config.model_name} {config.model_path}"
        self.chat_template = resolve_chat_template(
            config.chat_template,
            self._model_hint,
            has_hf_tokenizer=(hf_tokenizer is not None or config.tokenizer is not None),
        )
        self._lock = asyncio.Lock()
        self._executor = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="rkllm-npu"
        )
        self._busy = False
        self._queued = 0
        self._started = False

    @property
    def busy(self) -> bool:
        return self._busy

    @property
    def queued(self) -> int:
        return self._queued

    def start(self) -> None:
        if self._started:
            return
        if self.hf_tokenizer is None and self.config.tokenizer:
            from transformers import AutoTokenizer

            self.hf_tokenizer = AutoTokenizer.from_pretrained(
                self.config.tokenizer, trust_remote_code=True
            )
            self.chat_template = resolve_chat_template(
                self.config.chat_template,
                self._model_hint,
                has_hf_tokenizer=True,
            )

        if self.model is None:
            self.model = RKLLM(
                self.config.model_path,
                lora_model_path=self.config.lora_model_path,
                prompt_cache_path=self.config.prompt_cache_path,
                callback=None,
                max_context_len=self.config.max_context_len,
                max_new_tokens=self.config.max_new_tokens,
                top_k=self.config.top_k,
                top_p=self.config.top_p,
                temperature=self.config.temperature,
                repeat_penalty=self.config.repeat_penalty,
                frequency_penalty=self.config.frequency_penalty,
                presence_penalty=self.config.presence_penalty,
                embed_flash=self.config.embed_flash,
                enabled_cpus_order=self.config.enabled_cpus_order,
                rkllm_lib=self._rkllm_lib,
            )

        if self.chat_template in ("chatml", "gemma4"):
            # We render complete role-delimited prompts ourselves; disable
            # RKLLM's built-in wrapper so multi-turn prompts are not wrapped twice.
            self.model.set_chat_template("", "", "")

        self._started = True

    def stop(self) -> None:
        self._executor.shutdown(wait=True)
        if self.model is not None and not self._external_model:
            self.model.release()
            self.model = None
        self._started = False

    @asynccontextmanager
    async def acquire_slot(self) -> AsyncIterator[None]:
        self._queued += 1
        try:
            await self._lock.acquire()
        except BaseException:
            self._queued -= 1
            raise
        self._queued -= 1
        self._busy = True
        try:
            yield
        finally:
            self._busy = False
            self._lock.release()

    async def clear_kv_cache(self, keep_system_prompt: bool = False) -> None:
        if self.model is None:
            return
        async with self.acquire_slot():
            loop = asyncio.get_running_loop()
            await loop.run_in_executor(
                self._executor,
                self.model.clear_kv_cache,
                keep_system_prompt,
            )

    def _checkpoint_params(self) -> RKLLMCheckpointParam | None:
        if not self.config.checkpoint or self.config.checkpoint_max_count <= 0:
            return None
        return RKLLMCheckpointParam(
            checkpoint_start_pos=0,
            checkpoint_interval=self.config.checkpoint_interval,
            max_checkpoint_count=self.config.checkpoint_max_count,
            checkpoint_tail_overwrite=True,
        )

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
    ) -> tuple[asyncio.Queue[tuple[str, Any]], asyncio.Future[GenerationStats]]:
        assert self.model is not None
        model = self.model
        loop = asyncio.get_running_loop()
        event_queue: asyncio.Queue[tuple[str, Any]] = asyncio.Queue()
        checkpoint_params = self._checkpoint_params()

        def worker() -> GenerationStats:
            stats = GenerationStats()
            split_bytes = bytearray()
            sampled_tokens = 0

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
                return 0

            tools_configured = False
            try:
                if self.config.prompt_cache_path:
                    model.load_prompt_cache(self.config.prompt_cache_path)
                elif checkpoint_params is None:
                    # Independent stateless requests: clear residual KV cache
                    # when checkpoint prefix reuse is disabled.
                    model.clear_kv_cache(keep_system_prompt=False)

                if runtime_tools_json is not None:
                    model.set_function_tools(
                        system_prompt, runtime_tools_json, "tool_response"
                    )
                    tools_configured = True

                model.run(
                    prompt_or_tokens,
                    role=role,
                    enable_thinking=enable_thinking,
                    keep_history=False,
                    max_new_tokens=max_new_tokens,
                    sampling_params=sampling_params,
                    checkpoint_params=checkpoint_params,
                    callback=on_result,
                )
            except Exception as exc:
                stats.error = str(exc)
                loop.call_soon_threadsafe(
                    event_queue.put_nowait, ("error", stats.error)
                )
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
                if cache_pos > 0:
                    stats.prompt_tokens = max(
                        stats.prompt_tokens,
                        cache_pos - max(0, sampled_tokens - 1),
                    )
                if sampled_tokens > 0:
                    stats.completion_tokens = max(
                        stats.completion_tokens,
                        sampled_tokens - (1 if stats.hit_eos else 0),
                    )
                if self.config.show_perf and stats.error is None:
                    prefill_tps = (
                        stats.prompt_tokens / (stats.prefill_time_ms / 1000.0)
                        if stats.prefill_time_ms > 0
                        else 0.0
                    )
                    gen_tps = (
                        stats.completion_tokens / (stats.generate_time_ms / 1000.0)
                        if stats.generate_time_ms > 0
                        else 0.0
                    )
                    print(
                        f"[perf] prefill: {stats.prompt_tokens} tok / {stats.prefill_time_ms:.1f} ms ({prefill_tps:.2f} tok/s) | "
                        f"generate: {stats.completion_tokens} tok / {stats.generate_time_ms:.1f} ms ({gen_tps:.2f} tok/s) | "
                        f"mem: {stats.memory_usage_mb:.1f} MB",
                        file=sys.stderr,
                        flush=True,
                    )
                loop.call_soon_threadsafe(event_queue.put_nowait, ("done", stats))
            return stats

        future = loop.run_in_executor(self._executor, worker)
        return event_queue, future

    def abort_current(self) -> None:
        if self.model is not None:
            try:
                self.model.abort()
            except Exception:
                logger.debug("rkllm_abort ignored error", exc_info=True)


def _openai_error(
    status_code: int, message: str, error_type: str | None = None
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
                "code": status_code,
            }
        },
    )


def _sse_line(payload: dict[str, Any]) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


def create_app(
    engine: RKLLMServerEngine,
    *,
    web_fetcher=safe_web_fetch,
    pyodide_cache: PyodideAssetCache | None = None,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        engine.start()
        try:
            yield
        finally:
            engine.stop()

    app = FastAPI(
        title="RKLLM OpenAI-Compatible Server",
        version="2.0.0",
        lifespan=lifespan,
    )
    app.state.engine = engine

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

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
        if token != expected:
            raise HTTPException(status_code=401, detail="Invalid API key")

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
        )

    quickjs_available = (
        webui_root is not None
        and (webui_root / "vendor" / "quickjs" / "quickjs.js").is_file()
        and (webui_root / "vendor" / "quickjs" / "emscripten-module.wasm").is_file()
    )

    @app.get("/health")
    async def health():
        return {
            "status": "ok",
            "model": engine.config.model_name,
            "busy": engine.busy,
            "queued": engine.queued,
            "max_context_len": engine.config.max_context_len,
            "chat_template": engine.chat_template,
            "checkpoint": engine.config.checkpoint,
            "webui": webui_root is not None,
            "web_fetch": engine.config.enable_web_fetch,
            "quickjs": quickjs_available,
            "pyodide": resolved_pyodide_cache is not None,
        }

    @app.get("/v1/models", dependencies=[Depends(verify_auth)])
    async def list_models():
        return {
            "object": "list",
            "data": [
                {
                    "id": engine.config.model_name,
                    "object": "model",
                    "created": engine.config.created,
                    "owned_by": "rkllm",
                }
            ],
        }

    @app.get("/v1/models/{model_id:path}", dependencies=[Depends(verify_auth)])
    async def get_model(model_id: str):
        if model_id != engine.config.model_name:
            raise HTTPException(status_code=404, detail=f"Model '{model_id}' not found")
        return {
            "id": engine.config.model_name,
            "object": "model",
            "created": engine.config.created,
            "owned_by": "rkllm",
        }

    @app.post("/v1/kv_cache/clear", dependencies=[Depends(verify_auth)])
    async def clear_kv_cache(keep_system_prompt: bool = False):
        await engine.clear_kv_cache(keep_system_prompt=keep_system_prompt)
        return {"status": "cleared", "keep_system_prompt": keep_system_prompt}

    @app.post("/v1/tools/fetch", dependencies=[Depends(verify_auth)])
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

    @app.get("/vendor/pyodide/{filename}", include_in_schema=False)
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
        return FileResponse(
            asset_path,
            media_type=media_type,
            headers={"Cache-Control": "public, max-age=31536000, immutable"},
        )

    @app.post("/v1/chat/completions", dependencies=[Depends(verify_auth)])
    async def chat_completions(req: ChatCompletionRequest, request: Request):
        enable_thinking = _resolve_enable_thinking(req, engine.config.enable_thinking)
        raw_messages = [m.model_dump(exclude_none=True) for m in req.messages]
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
        max_new_tokens = (
            req.max_completion_tokens
            if req.max_completion_tokens is not None
            else (req.max_tokens if req.max_tokens is not None else 0)
        )
        sampling_params = _build_sampling_params(
            engine.config,
            temperature=req.temperature,
            top_p=req.top_p,
            top_k=req.top_k,
            repeat_penalty=req.repeat_penalty,
            frequency_penalty=req.frequency_penalty,
            presence_penalty=req.presence_penalty,
        )
        stop_sequences = _normalize_stop(req.stop)
        parse_tools = bool(req.tools) and req.tool_choice != "none"
        completion_id = f"chatcmpl-{uuid.uuid4().hex[:24]}"
        created = int(time.time())
        model_id = engine.config.model_name
        include_usage = bool(req.stream_options and req.stream_options.include_usage)

        if req.stream:

            async def event_stream() -> AsyncIterator[str]:
                async with engine.acquire_slot():
                    parser = OutputStreamParser(
                        prefilled_thinking=prepared.prefilled_thinking,
                        parse_tools=parse_tools,
                        stop_sequences=stop_sequences,
                    )
                    queue, future = engine._start_generation(
                        prompt_or_tokens=prepared.prompt_or_tokens,
                        role=prepared.role,
                        enable_thinking=enable_thinking,
                        max_new_tokens=max_new_tokens,
                        sampling_params=sampling_params,
                        system_prompt=prepared.system_prompt,
                        runtime_tools_json=prepared.runtime_tools_json,
                    )
                    tool_index = 0
                    stats = GenerationStats()
                    emitted_role = False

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
                        yield make_chunk({"role": "assistant", "content": ""})
                        emitted_role = True

                        while True:
                            try:
                                kind, payload = await asyncio.wait_for(
                                    queue.get(), timeout=0.5
                                )
                            except TimeoutError:
                                if await request.is_disconnected():
                                    engine.abort_current()
                                    break
                                continue

                            if kind == "text":
                                delta = parser.feed(payload)
                                if delta.reasoning_content:
                                    yield make_chunk(
                                        {"reasoning_content": delta.reasoning_content}
                                    )
                                if delta.content:
                                    yield make_chunk({"content": delta.content})
                                for tc in delta.tool_calls:
                                    if not req.parallel_tool_calls and tool_index >= 1:
                                        continue
                                    yield make_chunk(
                                        {
                                            "tool_calls": [
                                                tc.to_openai_dict(index=tool_index)
                                            ]
                                        }
                                    )
                                    tool_index += 1
                                if delta.stopped:
                                    stats.stopped_by_seq = True
                                    engine.abort_current()
                            elif kind == "error":
                                stats.error = str(payload)
                                logger.error("RKLLM streaming error: %s", stats.error)
                            elif kind == "done":
                                stopped_flag = stats.stopped_by_seq
                                stats = payload
                                stats.stopped_by_seq = stopped_flag
                                break

                        tail = parser.finish()
                        if tail.reasoning_content:
                            yield make_chunk(
                                {"reasoning_content": tail.reasoning_content}
                            )
                        if tail.content:
                            yield make_chunk({"content": tail.content})
                        for tc in tail.tool_calls:
                            if not req.parallel_tool_calls and tool_index >= 1:
                                continue
                            yield make_chunk(
                                {"tool_calls": [tc.to_openai_dict(index=tool_index)]}
                            )
                            tool_index += 1
                        if tail.stopped:
                            stats.stopped_by_seq = True

                        if emitted_role:
                            reason = _finish_reason(
                                stats, max_new_tokens, has_tool_calls=(tool_index > 0)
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
                                        "usage": {
                                            "prompt_tokens": stats.prompt_tokens,
                                            "completion_tokens": stats.completion_tokens,
                                            "total_tokens": stats.prompt_tokens
                                            + stats.completion_tokens,
                                        },
                                    }
                                )
                            yield "data: [DONE]\n\n"
                    except BaseException:
                        engine.abort_current()
                        raise
                    finally:
                        # Always wait for the NPU worker thread to finish
                        # before releasing the NPU lock.
                        try:
                            await asyncio.shield(future)
                        except BaseException:
                            pass

            return StreamingResponse(
                event_stream(),
                media_type="text/event-stream",
                headers={
                    "Cache-Control": "no-cache",
                    "Connection": "keep-alive",
                    "X-Accel-Buffering": "no",
                },
            )

        # Non-streaming chat completion
        async with engine.acquire_slot():
            parser = OutputStreamParser(
                prefilled_thinking=prepared.prefilled_thinking,
                parse_tools=parse_tools,
                stop_sequences=stop_sequences,
            )
            queue, future = engine._start_generation(
                prompt_or_tokens=prepared.prompt_or_tokens,
                role=prepared.role,
                enable_thinking=enable_thinking,
                max_new_tokens=max_new_tokens,
                sampling_params=sampling_params,
                system_prompt=prepared.system_prompt,
                runtime_tools_json=prepared.runtime_tools_json,
            )
            stats = GenerationStats()
            try:
                while True:
                    try:
                        kind, payload = await asyncio.wait_for(queue.get(), timeout=0.5)
                    except TimeoutError:
                        if await request.is_disconnected():
                            engine.abort_current()
                            break
                        continue
                    if kind == "text":
                        delta = parser.feed(payload)
                        if delta.stopped:
                            stats.stopped_by_seq = True
                            engine.abort_current()
                    elif kind == "error":
                        stats.error = str(payload)
                    elif kind == "done":
                        stopped_flag = stats.stopped_by_seq
                        stats = payload
                        stats.stopped_by_seq = stopped_flag
                        break
            finally:
                try:
                    await asyncio.shield(future)
                except BaseException:
                    pass

            if stats.error and not stats.stopped_by_seq:
                return _openai_error(500, stats.error)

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
                "content": None if (tool_calls and not content_text) else content_text,
            }
            if reasoning_text:
                message["reasoning_content"] = reasoning_text
            if tool_calls:
                message["tool_calls"] = [tc.to_openai_dict() for tc in tool_calls]

            reason = _finish_reason(
                stats, max_new_tokens, has_tool_calls=bool(tool_calls)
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
                "usage": {
                    "prompt_tokens": stats.prompt_tokens,
                    "completion_tokens": stats.completion_tokens,
                    "total_tokens": stats.prompt_tokens + stats.completion_tokens,
                },
            }

    @app.post("/v1/completions", dependencies=[Depends(verify_auth)])
    async def text_completions(req: CompletionRequest, request: Request):
        prompt_text = (
            req.prompt if isinstance(req.prompt, str) else "\n".join(req.prompt)
        )
        max_new_tokens = req.max_tokens if req.max_tokens is not None else 0
        sampling_params = _build_sampling_params(
            engine.config,
            temperature=req.temperature,
            top_p=req.top_p,
            top_k=req.top_k,
            repeat_penalty=req.repeat_penalty,
            frequency_penalty=req.frequency_penalty,
            presence_penalty=req.presence_penalty,
        )
        stop_sequences = _normalize_stop(req.stop)
        completion_id = f"cmpl-{uuid.uuid4().hex[:24]}"
        created = int(time.time())
        model_id = engine.config.model_name
        include_usage = bool(req.stream_options and req.stream_options.include_usage)

        if req.stream:

            async def event_stream() -> AsyncIterator[str]:
                async with engine.acquire_slot():
                    parser = OutputStreamParser(
                        prefilled_thinking=False,
                        parse_tools=False,
                        stop_sequences=stop_sequences,
                    )
                    queue, future = engine._start_generation(
                        prompt_or_tokens=prompt_text,
                        role="user",
                        enable_thinking=False,
                        max_new_tokens=max_new_tokens,
                        sampling_params=sampling_params,
                    )
                    stats = GenerationStats()
                    try:
                        while True:
                            try:
                                kind, payload = await asyncio.wait_for(
                                    queue.get(), timeout=0.5
                                )
                            except TimeoutError:
                                if await request.is_disconnected():
                                    engine.abort_current()
                                    break
                                continue
                            if kind == "text":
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
                                if delta.stopped:
                                    stats.stopped_by_seq = True
                                    engine.abort_current()
                            elif kind == "error":
                                stats.error = str(payload)
                                logger.error("RKLLM streaming error: %s", stats.error)
                            elif kind == "done":
                                stopped_flag = stats.stopped_by_seq
                                stats = payload
                                stats.stopped_by_seq = stopped_flag
                                break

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
                        reason = _finish_reason(
                            stats, max_new_tokens, has_tool_calls=False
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
                                    "usage": {
                                        "prompt_tokens": stats.prompt_tokens,
                                        "completion_tokens": stats.completion_tokens,
                                        "total_tokens": stats.prompt_tokens
                                        + stats.completion_tokens,
                                    },
                                }
                            )
                        yield "data: [DONE]\n\n"
                    except BaseException:
                        engine.abort_current()
                        raise
                    finally:
                        try:
                            await asyncio.shield(future)
                        except BaseException:
                            pass

            return StreamingResponse(
                event_stream(),
                media_type="text/event-stream",
                headers={
                    "Cache-Control": "no-cache",
                    "Connection": "keep-alive",
                    "X-Accel-Buffering": "no",
                },
            )

        async with engine.acquire_slot():
            parser = OutputStreamParser(
                prefilled_thinking=False,
                parse_tools=False,
                stop_sequences=stop_sequences,
            )
            queue, future = engine._start_generation(
                prompt_or_tokens=prompt_text,
                role="user",
                enable_thinking=False,
                max_new_tokens=max_new_tokens,
                sampling_params=sampling_params,
            )
            stats = GenerationStats()
            try:
                while True:
                    try:
                        kind, payload = await asyncio.wait_for(queue.get(), timeout=0.5)
                    except TimeoutError:
                        if await request.is_disconnected():
                            engine.abort_current()
                            break
                        continue
                    if kind == "text":
                        delta = parser.feed(payload)
                        if delta.stopped:
                            stats.stopped_by_seq = True
                            engine.abort_current()
                    elif kind == "error":
                        stats.error = str(payload)
                    elif kind == "done":
                        stopped_flag = stats.stopped_by_seq
                        stats = payload
                        stats.stopped_by_seq = stopped_flag
                        break
            finally:
                try:
                    await asyncio.shield(future)
                except BaseException:
                    pass

            if stats.error and not stats.stopped_by_seq:
                return _openai_error(500, stats.error)

            tail = parser.finish()
            if tail.stopped:
                stats.stopped_by_seq = True
            reason = _finish_reason(stats, max_new_tokens, has_tool_calls=False)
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
                "usage": {
                    "prompt_tokens": stats.prompt_tokens,
                    "completion_tokens": stats.completion_tokens,
                    "total_tokens": stats.prompt_tokens + stats.completion_tokens,
                },
            }

    if webui_root is not None:
        _sandbox_csp = (
            "default-src 'none'; "
            "script-src 'unsafe-inline' 'wasm-unsafe-eval' blob:; "
            "worker-src blob:; "
            "connect-src 'none';"
        )
        _static_assets: dict[str, tuple[str, dict[str, str]]] = {
            "index.html": ("text/html; charset=utf-8", {"Cache-Control": "no-cache"}),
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
        }
        _quickjs_assets: dict[str, str] = {
            "quickjs.js": "application/javascript; charset=utf-8",
            "emscripten-module.wasm": "application/wasm",
        }

        def _serve_asset(filename: str) -> FileResponse:
            media_type, headers = _static_assets[filename]
            asset_path = webui_root / filename
            if not asset_path.is_file():
                raise HTTPException(
                    status_code=404, detail=f"WebUI asset '{filename}' not found"
                )
            return FileResponse(asset_path, media_type=media_type, headers=headers)

        @app.get("/", include_in_schema=False)
        async def webui_index():
            return _serve_asset("index.html")

        @app.get("/index.html", include_in_schema=False)
        async def webui_index_html():
            return _serve_asset("index.html")

        @app.get("/sandbox.html", include_in_schema=False)
        async def webui_sandbox_html():
            return _serve_asset("sandbox.html")

        @app.get("/elm.js", include_in_schema=False)
        async def webui_elm_js():
            return _serve_asset("elm.js")

        @app.get("/manifest.webmanifest", include_in_schema=False)
        async def webui_manifest():
            return _serve_asset("manifest.webmanifest")

        @app.get("/sw.js", include_in_schema=False)
        async def webui_sw():
            return _serve_asset("sw.js")

        @app.get("/icon.svg", include_in_schema=False)
        async def webui_icon():
            return _serve_asset("icon.svg")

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
                headers={"Cache-Control": "public, max-age=31536000, immutable"},
            )

    return app
