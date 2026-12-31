from rkllm.chat import OutputStreamParser
from rkllm.chat import prepare_chat_prompt
from rkllm.chat import resolve_chat_template
from rkllm.cli import cli
from rkllm.server import create_app
from rkllm.server import RKLLMServerEngine
from rkllm.server import ServerConfig
from rkllm.types import LLMCallState
from rkllm.types import RKLLMInputType
from rkllm.types import RKLLMParam
from rkllm.types import RKLLMPerfStat
from rkllm.types import RKLLMResult
from typer.testing import CliRunner
from typing import Any
import asyncio
import ctypes
import json
import pytest
import threading
import time


class _FnStub:
    def __init__(self, impl):
        self._impl = impl
        self.argtypes = None
        self.restype = None

    def __call__(self, *args):
        return self._impl(*args)


class MockStreamingRKLLMLib:
    """Thread-safe fake librkllmrt.so v2.0.0 that emits scripted chunks & checks single-stream safety."""

    def __init__(
        self,
        responses: list[list[bytes]] | None = None,
        *,
        chunk_delay: float = 0.0,
        error_on_run: bool = False,
        error_after_chunks: int | None = None,
        emit_eos: bool = True,
    ):
        self.responses = list(responses or [[b"Hello ", b"world!"]])
        self.chunk_delay = chunk_delay
        self.error_on_run = error_on_run
        self.error_after_chunks = error_after_chunks
        self.emit_eos = emit_eos

        self.init_param = None
        self.init_callback = None
        self.runs: list[dict] = []
        self.cleared_kv: list[int] = []
        self.chat_templates: list[tuple[bytes, bytes, bytes]] = []
        self.function_tools: list[tuple[bytes, bytes, bytes]] = []
        self.loaded_caches: list[bytes] = []
        self.aborted = 0
        self.destroyed = 0

        self._active = 0
        self.max_concurrent_runs = 0
        self._run_order: list[str] = []
        self._abort_flag = threading.Event()
        self._state_lock = threading.Lock()
        self._call_index = 0

        self.rkllm_createDefaultParam = _FnStub(self._create_default_param)
        self.rkllm_init = _FnStub(self._init)
        self.rkllm_load_lora = _FnStub(lambda h, p: 0)
        self.rkllm_load_prompt_cache = _FnStub(self._load_prompt_cache)
        self.rkllm_release_prompt_cache = _FnStub(lambda h: 0)
        self.rkllm_destroy = _FnStub(self._destroy)
        self.rkllm_run = _FnStub(self._run)
        self.rkllm_run_async = _FnStub(self._run)
        self.rkllm_abort = _FnStub(self._abort)
        self.rkllm_is_running = _FnStub(lambda h: 1 if self._active > 0 else 0)
        self.rkllm_clear_kv_cache = _FnStub(self._clear_kv_cache)
        self.rkllm_get_kv_cache_size = _FnStub(self._get_kv_cache_size)
        self.rkllm_set_chat_template = _FnStub(self._set_chat_template)
        self.rkllm_set_function_tools = _FnStub(self._set_function_tools)
        self.rkllm_set_cross_attn_params = _FnStub(lambda h, p: 0)

    def _create_default_param(self):
        p = RKLLMParam()
        p.max_context_len = 4096
        p.max_new_tokens = 1024
        p.n_keep = -1
        p.extend_param.n_batch = 1
        return p

    def _init(self, handle_ptr, param_ptr, cb_ptr):
        handle_ptr._obj.value = 0x5678
        self.init_param = param_ptr._obj
        self.init_callback = cb_ptr._obj
        return 0

    def _load_prompt_cache(self, handle, path):
        self.loaded_caches.append(path)
        return 0

    def _destroy(self, handle):
        self.destroyed += 1
        return 0

    def _clear_kv_cache(self, handle, keep_system_prompt, start_pos, end_pos):
        self.cleared_kv.append(keep_system_prompt)
        return 0

    def _get_kv_cache_size(self, handle, sizes_array):
        sizes_array[0] = 25
        return 0

    def _set_chat_template(self, handle, sys_p, prefix, postfix):
        self.chat_templates.append((sys_p, prefix, postfix))
        return 0

    def _set_function_tools(self, handle, sys_p, tools, resp):
        self.function_tools.append((sys_p, tools, resp))
        return 0

    def _abort(self, handle):
        self.aborted += 1
        self._abort_flag.set()
        return 0

    def _run(self, handle, inp_ptr, infer_ptr, userdata):
        self._abort_flag.clear()
        with self._state_lock:
            self._active += 1
            self.max_concurrent_runs = max(self.max_concurrent_runs, self._active)
            idx = self._call_index
            self._call_index += 1
            chunks = (
                self.responses[idx] if idx < len(self.responses) else self.responses[-1]
            )

        inp = inp_ptr._obj
        infer = infer_ptr._obj
        record = {
            "role": inp.role,
            "enable_thinking": inp.enable_thinking,
            "input_type": inp.input_type,
            "keep_history": infer.keep_history,
            "max_new_tokens": infer.max_new_tokens,
            "has_checkpoint": bool(infer.save_checkpoint),
            "top_k": (
                infer.sampling_params.contents.top_k
                if bool(infer.sampling_params)
                else None
            ),
            "top_p": (
                infer.sampling_params.contents.top_p
                if bool(infer.sampling_params)
                else None
            ),
            "temperature": (
                infer.sampling_params.contents.temperature
                if bool(infer.sampling_params)
                else None
            ),
            "repeat_penalty": (
                infer.sampling_params.contents.repeat_penalty
                if bool(infer.sampling_params)
                else None
            ),
            "frequency_penalty": (
                infer.sampling_params.contents.frequency_penalty
                if bool(infer.sampling_params)
                else None
            ),
            "presence_penalty": (
                infer.sampling_params.contents.presence_penalty
                if bool(infer.sampling_params)
                else None
            ),
        }
        if inp.input_type == RKLLMInputType.RKLLM_INPUT_PROMPT:
            record["prompt"] = inp.prompt_input.decode("utf-8")
        elif inp.input_type == RKLLMInputType.RKLLM_INPUT_TOKEN:
            n = inp.token_input.n_tokens
            record["tokens"] = [inp.token_input.input_ids[i] for i in range(n)]
        elif inp.input_type == RKLLMInputType.RKLLM_INPUT_MULTIMODAL:
            mm = inp.multimodal_input
            record["prompt"] = mm.prompt.decode("utf-8")
            record["n_image"] = mm.image.n_image
            record["n_image_tokens"] = mm.image.n_image_tokens
            record["image_width"] = mm.image.image_width
            record["image_height"] = mm.image.image_height
            record["image_start"] = (
                mm.image.image_start.decode("utf-8") if mm.image.image_start else ""
            )
            record["image_end"] = (
                mm.image.image_end.decode("utf-8") if mm.image.image_end else ""
            )
            record["image_content"] = (
                mm.image.image_content.decode("utf-8") if mm.image.image_content else ""
            )
            if bool(mm.image.image_embed) and mm.image.n_image_tokens > 0:
                record["embed_first4"] = [mm.image.image_embed[i] for i in range(4)]
        self.runs.append(record)
        self._run_order.append(record.get("prompt", ""))

        cb = self.init_callback.result_callback
        try:
            if self.error_on_run:
                cb(ctypes.POINTER(RKLLMResult)(), None, LLMCallState.RKLLM_RUN_ERROR)
                return -1

            emitted = 0
            for token_idx, raw_bytes in enumerate(chunks, start=1):
                if self._abort_flag.is_set():
                    break
                if self.chunk_delay > 0:
                    time.sleep(self.chunk_delay)
                if self._abort_flag.is_set():
                    break
                res = RKLLMResult(text=raw_bytes, token_id=token_idx)
                cb(ctypes.pointer(res), None, LLMCallState.RKLLM_RUN_NORMAL)
                emitted += 1
                if (
                    self.error_after_chunks is not None
                    and emitted >= self.error_after_chunks
                ):
                    cb(
                        ctypes.POINTER(RKLLMResult)(),
                        None,
                        LLMCallState.RKLLM_RUN_ERROR,
                    )
                    return -1

            if self.emit_eos and not self._abort_flag.is_set():
                eos_res = RKLLMResult(text=b"", token_id=999)
                cb(ctypes.pointer(eos_res), None, LLMCallState.RKLLM_RUN_NORMAL)

            fin_res = RKLLMResult(
                perf=RKLLMPerfStat(
                    prefill_time_ms=100.0,
                    prefill_tokens=20,
                    generate_time_ms=200.0,
                    generate_tokens=emitted,
                    memory_usage_mb=4096.0,
                )
            )
            cb(ctypes.pointer(fin_res), None, LLMCallState.RKLLM_RUN_FINISH)
            return 0
        finally:
            with self._state_lock:
                self._active -= 1


async def asgi_request(
    app,
    method: str,
    path: str,
    *,
    json_body: dict | None = None,
    headers: dict[str, str] | None = None,
    disconnect_after_chunks: int | None = None,
    client: tuple[str, int] = ("127.0.0.1", 12345),
) -> tuple[int, dict[str, str], bytes]:
    raw_headers: list[tuple[bytes, bytes]] = []
    body = b""
    if json_body is not None:
        body = json.dumps(json_body).encode("utf-8")
        raw_headers.append((b"content-type", b"application/json"))
    for k, v in (headers or {}).items():
        raw_headers.append((k.lower().encode("latin-1"), v.encode("latin-1")))

    path_only, _, query = path.partition("?")
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method.upper(),
        "scheme": "http",
        "path": path_only,
        "raw_path": path_only.encode("ascii"),
        "query_string": query.encode("ascii"),
        "headers": raw_headers,
        "client": client,
        "server": ("127.0.0.1", 8080),
    }

    sent_body = False
    disconnect_event = asyncio.Event()

    async def receive():
        nonlocal sent_body
        if not sent_body:
            sent_body = True
            return {"type": "http.request", "body": body, "more_body": False}
        await disconnect_event.wait()
        return {"type": "http.disconnect"}

    status_code = 0
    resp_headers: dict[str, str] = {}
    chunks: list[bytes] = []

    async def send(message):
        nonlocal status_code
        if message["type"] == "http.response.start":
            status_code = message["status"]
            for k, v in message.get("headers", []):
                resp_headers[k.decode("latin-1").lower()] = v.decode("latin-1")
        elif message["type"] == "http.response.body":
            chunk = message.get("body", b"")
            if chunk:
                chunks.append(chunk)
                if (
                    disconnect_after_chunks is not None
                    and len(chunks) >= disconnect_after_chunks
                ):
                    disconnect_event.set()
            if not message.get("more_body", False):
                disconnect_event.set()

    await app(scope, receive, send)
    return status_code, resp_headers, b"".join(chunks)


def run_with_engine(engine: RKLLMServerEngine, coro_fn):
    app = create_app(engine)

    async def runner():
        engine.start()
        try:
            return await coro_fn(app)
        finally:
            engine.stop()

    return asyncio.run(runner())


# --- Chat template & parser unit tests ---


def test_resolve_chat_template():
    assert resolve_chat_template("auto", "Qwen/Qwen3.5-9B") == "chatml"
    assert resolve_chat_template("auto", "ornith-ai/Ornith-1.5-9B") == "chatml"
    assert resolve_chat_template("auto", "google/gemma-4-12B-it") == "gemma4"
    assert resolve_chat_template("auto", "custom-model", has_hf_tokenizer=True) == "hf"
    assert resolve_chat_template("auto", "llama-3-8b") == "runtime"
    assert resolve_chat_template("chatml", "llama-3-8b") == "chatml"
    with pytest.raises(ValueError):
        resolve_chat_template("unknown", "qwen")


def test_prepare_chatml_qwen3_thinking_and_tools():
    tools = [
        {
            "type": "function",
            "function": {
                "name": "read_file",
                "description": "Read a file",
                "parameters": {
                    "type": "object",
                    "properties": {"path": {"type": "string"}},
                    "required": ["path"],
                },
            },
        }
    ]
    messages = [
        {"role": "system", "content": "You are a coding assistant."},
        {"role": "user", "content": [{"type": "text", "text": "Inspect main.py"}]},
        {
            "role": "assistant",
            "content": None,
            "reasoning_content": "Let me inspect main.py first.",
            "tool_calls": [
                {
                    "id": "call_1",
                    "type": "function",
                    "function": {
                        "name": "read_file",
                        "arguments": '{"path":"main.py"}',
                    },
                }
            ],
        },
        {"role": "tool", "tool_call_id": "call_1", "content": "print('hi')"},
        {"role": "tool", "tool_call_id": "call_2", "content": "ok"},
    ]

    p_no_think = prepare_chat_prompt(
        messages,
        template="chatml",
        model_name="Qwen/Qwen3.5-9B",
        enable_thinking=False,
        tools=tools,
        tool_choice="required",
    )
    assert isinstance(p_no_think.prompt_or_tokens, str)
    assert not p_no_think.prefilled_thinking
    # Qwen3.5 official template places # Tools + <IMPORTANT> before the system prompt
    assert p_no_think.prompt_or_tokens.startswith("<|im_start|>system\n# Tools\n")
    assert "You are a coding assistant." in p_no_think.prompt_or_tokens
    assert "<tools>" in p_no_think.prompt_or_tokens
    assert "<IMPORTANT>" in p_no_think.prompt_or_tokens
    assert '"type": "function"' in p_no_think.prompt_or_tokens
    assert (
        "<think>\nLet me inspect main.py first.\n</think>"
        in p_no_think.prompt_or_tokens
    )
    assert "<function=example_function_name>" in p_no_think.prompt_or_tokens
    assert (
        "<function=read_file>\n<parameter=path>\nmain.py\n</parameter>"
        in p_no_think.prompt_or_tokens
    )
    assert "MUST invoke at least one" in p_no_think.prompt_or_tokens
    assert p_no_think.prompt_or_tokens.count("<|im_start|>user\n<tool_response>") == 1
    assert p_no_think.prompt_or_tokens.count("<tool_response>") == 2
    assert p_no_think.prompt_or_tokens.endswith(
        "<|im_start|>assistant\n<think>\n\n</think>\n\n"
    )

    p_think = prepare_chat_prompt(
        messages,
        template="chatml",
        model_name="Qwen/Qwen3.5-9B",
        enable_thinking=True,
        tools=tools,
        tool_choice="none",
    )
    assert p_think.prefilled_thinking
    assert "<tools>" not in p_think.prompt_or_tokens
    assert p_think.prompt_or_tokens.endswith("<|im_start|>assistant\n<think>\n")

    # Whitespace-only assistant content alongside tool_calls must not inject extra blank lines
    ws_messages = [
        {"role": "user", "content": "Inspect main.py"},
        {
            "role": "assistant",
            "content": "\n\n",
            "reasoning_content": "Checking file.",
            "tool_calls": [
                {
                    "id": "call_ws",
                    "type": "function",
                    "function": {"name": "read_file", "arguments": '{"path":"a.py"}'},
                }
            ],
        },
        {"role": "tool", "tool_call_id": "call_ws", "content": "ok"},
    ]
    p_ws = prepare_chat_prompt(
        ws_messages,
        template="chatml",
        model_name="Qwen/Qwen3.5-9B",
        enable_thinking=True,
        tools=tools,
    )
    assert "<think>\nChecking file.\n</think>\n\n<tool_call>" in p_ws.prompt_or_tokens
    assert "</think>\n\n\n" not in p_ws.prompt_or_tokens

    # Ornith-1.5-9B (Qwen3.5-derived) uses ChatML, XML tool calls before system prompt,
    # <think> prefill/suppression, and preserves multi-turn reasoning_content
    p_ornith = prepare_chat_prompt(
        ws_messages,
        template="chatml",
        model_name="ornith-ai/Ornith-1.5-9B",
        enable_thinking=True,
        tools=tools,
    )
    assert p_ornith.prefilled_thinking is True
    assert "<function=read_file>" in p_ornith.prompt_or_tokens
    assert (
        "<think>\nChecking file.\n</think>\n\n<tool_call>" in p_ornith.prompt_or_tokens
    )
    assert p_ornith.prompt_or_tokens.endswith("<|im_start|>assistant\n<think>\n")

    p_ornith_nothink = prepare_chat_prompt(
        [{"role": "user", "content": "ping"}],
        template="chatml",
        model_name="ornith-ai/Ornith-1.5-9B",
        enable_thinking=False,
    )
    assert p_ornith_nothink.prefilled_thinking is False
    assert p_ornith_nothink.prompt_or_tokens.endswith(
        "<|im_start|>assistant\n<think>\n\n</think>\n\n"
    )


def test_prepare_gemma4_and_hf_templates():
    messages = [
        {"role": "system", "content": "Be concise."},
        {"role": "user", "content": "Hi"},
    ]
    gemma = prepare_chat_prompt(
        messages,
        template="gemma4",
        model_name="google/gemma-4-12B-it",
        enable_thinking=True,
    )
    assert "<|turn>system\n<|think|>\nBe concise.<turn|>\n" in gemma.prompt_or_tokens
    assert gemma.prompt_or_tokens.endswith("<|turn>user\nHi<turn|>\n<|turn>model\n")

    class FakeTokenizer:
        def apply_chat_template(
            self,
            msgs,
            tokenize=True,
            add_generation_prompt=True,
            enable_thinking=False,
            **kw,
        ):
            return [10, 20, 30 if enable_thinking else 40]

    hf_res = prepare_chat_prompt(
        messages,
        template="hf",
        model_name="Qwen/Qwen3.5-9B",
        enable_thinking=True,
        hf_tokenizer=FakeTokenizer(),
    )
    assert hf_res.prompt_or_tokens == [10, 20, 30]


def test_stream_parser_chunked_thinking_tools_and_stop():
    raw = (
        "Let me check.</think>\n"
        "Sure!\n"
        '<tool_call>\n{"name": "bash", "arguments": {"cmd": "ls -la"}}\n</tool_call>\n'
        "<tool_call><function=read><parameter=path>a.py</parameter></function></tool_call>"
    )
    parser = OutputStreamParser(prefilled_thinking=True, parse_tools=True)
    reasoning_parts: list[str] = []
    content_parts: list[str] = []
    streamed_tools = []
    for i in range(0, len(raw), 2):
        d = parser.feed(raw[i : i + 2])
        if d.reasoning_content:
            reasoning_parts.append(d.reasoning_content)
        if d.content:
            content_parts.append(d.content)
        streamed_tools.extend(d.tool_calls)
    tail = parser.finish()
    if tail.reasoning_content:
        reasoning_parts.append(tail.reasoning_content)
    if tail.content:
        content_parts.append(tail.content)
    streamed_tools.extend(tail.tool_calls)

    assert "".join(reasoning_parts) == "Let me check."
    assert "".join(content_parts).strip() == "Sure!"
    assert "<tool_call>" not in "".join(content_parts)
    assert len(streamed_tools) == 2
    assert streamed_tools[0].name == "bash"
    assert json.loads(streamed_tools[0].arguments) == {"cmd": "ls -la"}
    assert streamed_tools[1].name == "read"
    assert json.loads(streamed_tools[1].arguments) == {"path": "a.py"}

    stop_parser = OutputStreamParser(parse_tools=False, stop_sequences=["STOP_HERE"])
    out = ""
    stopped = False
    for ch in ["Hello ", "wor", "ld ST", "OP_HE", "RE ignored"]:
        d = stop_parser.feed(ch)
        out += d.content
        if d.stopped:
            stopped = True
    out += stop_parser.finish().content
    assert stopped
    assert out == "Hello world "

    # Chunk boundary between </think> and \n\n before <tool_call> must not emit whitespace content
    boundary_parser = OutputStreamParser(prefilled_thinking=True, parse_tools=True)
    b_reasoning: list[str] = []
    b_content: list[str] = []
    b_tools = []
    for chunk in [
        "Plan step 1.",
        "</think>",
        "\n\n",
        "<tool_call>\n<function=bash>\n<parameter=command>\nls -la\n</parameter>\n</function>\n</tool_call>",
    ]:
        d = boundary_parser.feed(chunk)
        if d.reasoning_content:
            b_reasoning.append(d.reasoning_content)
        if d.content:
            b_content.append(d.content)
        b_tools.extend(d.tool_calls)
    bt = boundary_parser.finish()
    if bt.content:
        b_content.append(bt.content)
    b_tools.extend(bt.tool_calls)
    assert "".join(b_reasoning) == "Plan step 1."
    assert b_content == []
    assert len(b_tools) == 1
    assert b_tools[0].name == "bash"
    assert json.loads(b_tools[0].arguments) == {"command": "ls -la"}


def test_tool_call_parser_repairs_missing_brace_and_preserves_xml_indentation():
    # Exact truncated-brace JSON emitted by Qwen3.5-9B W4A8
    missing_brace = (
        "Let me explore:\n"
        "<tool_call>\n"
        '{"name":  "bash",  "arguments":  {"command":  "find /workspace/ -type f -o -name \\"*.json\\" | head -20"}\n'
        "</tool_call>"
    )
    parser = OutputStreamParser(parse_tools=True)
    parser.feed(missing_brace)
    parser.finish()
    assert len(parser.tool_calls) == 1
    assert parser.tool_calls[0].name == "bash"
    assert json.loads(parser.tool_calls[0].arguments) == {
        "command": 'find /workspace/ -type f -o -name "*.json" | head -20'
    }

    # Native Qwen3.5 XML format preserves leading indentation for write/edit tools
    xml_code = (
        "<tool_call>\n"
        "<function=write>\n"
        "<parameter=path>\n"
        "app.py\n"
        "</parameter>\n"
        "<parameter=content>\n"
        "    def indented():\n"
        "        return True\n"
        "</parameter>\n"
        "</function>\n"
        "</tool_call>"
    )
    xml_parser = OutputStreamParser(parse_tools=True)
    xml_parser.feed(xml_code)
    xml_parser.finish()
    assert len(xml_parser.tool_calls) == 1
    assert xml_parser.tool_calls[0].name == "write"
    assert json.loads(xml_parser.tool_calls[0].arguments) == {
        "path": "app.py",
        "content": "    def indented():\n        return True",
    }


def test_tool_call_parser_hardened_xml_and_hybrid_variants():
    # 1. Attribute-style <parameter name="...">
    p1 = OutputStreamParser(parse_tools=True)
    p1.feed(
        '<tool_call>\n<function name="skill">\n'
        '<parameter name="id">pinball</parameter>\n'
        "</function>\n</tool_call>"
    )
    p1.finish()
    assert len(p1.tool_calls) == 1
    assert p1.tool_calls[0].name == "skill"
    assert json.loads(p1.tool_calls[0].arguments) == {"id": "pinball"}

    # 2. Unclosed </parameter> before next parameter and before </function>
    p2 = OutputStreamParser(parse_tools=True)
    p2.feed(
        "<tool_call>\n<function=write>\n"
        "<parameter=path>\nindex.html\n"
        "<parameter=content>\n<h1>Pinball</h1>\n"
        "</function>\n</tool_call>"
    )
    p2.finish()
    assert len(p2.tool_calls) == 1
    assert p2.tool_calls[0].name == "write"
    assert json.loads(p2.tool_calls[0].arguments) == {
        "path": "index.html",
        "content": "<h1>Pinball</h1>",
    }

    # 3. Hybrid XML + <function-arguments> JSON or bare JSON inside <function=...>
    p3 = OutputStreamParser(parse_tools=True)
    p3.feed(
        "<tool_call>\n<function=skill>\n"
        '<function-arguments>\n{"id": "pinball"}\n</function-arguments>\n'
        "</function>\n</tool_call>\n"
        '<tool_call>\n<function=read>\n{"path": "main.py"}\n</function>\n</tool_call>'
    )
    p3.finish()
    assert len(p3.tool_calls) == 2
    assert p3.tool_calls[0].name == "skill"
    assert json.loads(p3.tool_calls[0].arguments) == {"id": "pinball"}
    assert p3.tool_calls[1].name == "read"
    assert json.loads(p3.tool_calls[1].arguments) == {"path": "main.py"}

    # 4. Multiple <function=...> blocks inside a single <tool_call> stay separated
    p4 = OutputStreamParser(parse_tools=True)
    p4.feed(
        "<tool_call>\n"
        "<function=read><parameter=path>a.py</parameter></function>\n"
        "<function=read><parameter=path>b.py</parameter></function>\n"
        "</tool_call>"
    )
    p4.finish()
    assert len(p4.tool_calls) == 2
    assert [tc.name for tc in p4.tool_calls] == ["read", "read"]
    assert [json.loads(tc.arguments) for tc in p4.tool_calls] == [
        {"path": "a.py"},
        {"path": "b.py"},
    ]

    # 5. <function-name> + <function-arguments> XML variant
    p5 = OutputStreamParser(parse_tools=True)
    p5.feed(
        "<tool_call>\n"
        "<function-name>skill</function-name>\n"
        '<function-arguments>{"id": "pinball"}</function-arguments>\n'
        "</tool_call>"
    )
    p5.finish()
    assert len(p5.tool_calls) == 1
    assert p5.tool_calls[0].name == "skill"
    assert json.loads(p5.tool_calls[0].arguments) == {"id": "pinball"}

    # 6. Nameless <function-arguments> block must NOT fabricate a tool call
    p6 = OutputStreamParser(parse_tools=True)
    raw_nameless = (
        '<tool_call>\n<function-arguments>\n{"id": "skill"}\n'
        "</function-arguments>\n</tool_call>"
    )
    p6.feed(raw_nameless)
    p6.finish()
    assert p6.tool_calls == []
    assert p6.content_text == raw_nameless

    # 7. JSON array of tool calls & "parameters" alias
    p7 = OutputStreamParser(parse_tools=True)
    p7.feed(
        '<tool_call>[{"name": "a", "parameters": {"x": 1}}, '
        '{"name": "b", "arguments": {"y": 2}}]</tool_call>'
    )
    p7.finish()
    assert len(p7.tool_calls) == 2
    assert [(tc.name, json.loads(tc.arguments)) for tc in p7.tool_calls] == [
        ("a", {"x": 1}),
        ("b", {"y": 2}),
    ]


# --- FastAPI OpenAI server integration tests ---


def test_models_health_and_auth():
    fake = MockStreamingRKLLMLib()
    cfg = ServerConfig(
        model_path="/models/Qwen3.5-9B-w4a8.rkllm",
        model_name="Qwen/Qwen3.5-9B",
        max_context_len=16384,
        api_key="secret-token",
    )
    engine = RKLLMServerEngine(cfg, rkllm_lib=fake)

    async def scenario(app):
        assert fake.chat_templates == [(b"", b"", b"")]

        status, _, body = await asgi_request(app, "GET", "/health")
        assert status == 200
        h_min = json.loads(body)
        assert h_min == {
            "status": "ok",
            "api_key_required": True,
            "webui": False,
            "webui_title": "RKLLM Chat",
        }

        headers = {"Authorization": "Bearer secret-token"}
        status_auth, _, body_auth = await asgi_request(
            app, "GET", "/health", headers=headers
        )
        assert status_auth == 200
        h = json.loads(body_auth)
        assert h["status"] == "ok"
        assert h["model"] == "Qwen/Qwen3.5-9B"
        assert h["chat_template"] == "chatml"
        assert h["max_context_len"] == 16384
        assert h["api_key_required"] is True

        s1, _, _ = await asgi_request(app, "GET", "/v1/models")
        assert s1 == 401
        s2, _, _ = await asgi_request(
            app, "GET", "/v1/models", headers={"Authorization": "Bearer wrong"}
        )
        assert s2 == 401

        s3, _, b3 = await asgi_request(app, "GET", "/v1/models", headers=headers)
        assert s3 == 200
        assert json.loads(b3)["data"][0]["id"] == "Qwen/Qwen3.5-9B"

        s4, _, b4 = await asgi_request(
            app, "GET", "/v1/models/Qwen/Qwen3.5-9B", headers=headers
        )
        assert s4 == 200
        assert json.loads(b4)["id"] == "Qwen/Qwen3.5-9B"

        s5, _, _ = await asgi_request(app, "GET", "/v1/models/other", headers=headers)
        assert s5 == 404

    run_with_engine(engine, scenario)
    assert fake.destroyed == 1


def test_chat_completions_non_streaming_thinking_and_parallel_tool_limit():
    fake = MockStreamingRKLLMLib(
        responses=[
            [
                b"Need to read file.</think>\n",
                b'<tool_call>\n{"name": "read", "arguments": {"path": "x.py"}}\n</tool_call>',
                b'<tool_call>\n{"name": "read", "arguments": {"path": "y.py"}}\n</tool_call>',
            ]
        ]
    )
    cfg = ServerConfig(
        model_path="/models/Qwen3.5-9B-w4a8.rkllm",
        model_name="Qwen/Qwen3.5-9B",
        prefix_cache=False,
        checkpoint=False,
    )
    engine = RKLLMServerEngine(cfg, rkllm_lib=fake)

    async def scenario(app):
        status, _, body = await asgi_request(
            app,
            "POST",
            "/v1/chat/completions",
            json_body={
                "model": "Qwen/Qwen3.5-9B",
                "messages": [{"role": "user", "content": "Read x.py"}],
                "temperature": 0.0,
                "parallel_tool_calls": False,
                "chat_template_kwargs": {"enable_thinking": True},
                "tools": [
                    {
                        "type": "function",
                        "function": {
                            "name": "read",
                            "parameters": {
                                "type": "object",
                                "properties": {"path": {"type": "string"}},
                            },
                        },
                    }
                ],
            },
        )
        assert status == 200
        data = json.loads(body)
        choice = data["choices"][0]
        assert choice["finish_reason"] == "tool_calls"
        assert choice["message"]["content"] is None
        assert choice["message"]["reasoning_content"] == "Need to read file."
        # parallel_tool_calls=False retains only the first tool call
        assert len(choice["message"]["tool_calls"]) == 1
        assert choice["message"]["tool_calls"][0]["function"]["name"] == "read"
        assert json.loads(
            choice["message"]["tool_calls"][0]["function"]["arguments"]
        ) == {"path": "x.py"}
        assert data["usage"]["prompt_tokens"] >= 20
        assert "prompt_tokens_details" in data["usage"]
        assert isinstance(data["usage"]["prompt_tokens_details"]["cached_tokens"], int)
        assert data["usage"]["completion_tokens"] >= 3

        assert fake.cleared_kv == [0]
        assert fake.runs[0]["top_k"] == 1
        assert fake.runs[0]["repeat_penalty"] == pytest.approx(1.0)
        assert fake.runs[0]["keep_history"] == 0
        assert fake.runs[0]["has_checkpoint"] is False

        # Pi default reasoning_effort toggle also controls enable_thinking
        # Omitting temperature/top_k uses non-greedy defaults (top_k=20, repeat_penalty=1.0)
        s2, _, _ = await asgi_request(
            app,
            "POST",
            "/v1/chat/completions",
            json_body={
                "model": "Qwen/Qwen3.5-9B",
                "messages": [{"role": "user", "content": "Hi"}],
                "reasoning_effort": "medium",
            },
        )
        assert s2 == 200
        assert fake.runs[1]["enable_thinking"] is True
        assert fake.runs[1]["top_k"] == 20
        assert fake.runs[1]["top_p"] == pytest.approx(0.95)
        assert fake.runs[1]["temperature"] == pytest.approx(0.7)
        assert fake.runs[1]["repeat_penalty"] == pytest.approx(1.0)

        s3, _, _ = await asgi_request(
            app,
            "POST",
            "/v1/chat/completions",
            json_body={
                "model": "Qwen/Qwen3.5-9B",
                "messages": [{"role": "user", "content": "Hi"}],
                "reasoning_effort": "none",
            },
        )
        assert s3 == 200
        assert fake.runs[2]["enable_thinking"] is False

    run_with_engine(engine, scenario)


def test_chat_completions_streaming_sse_utf8_and_tool_calls():
    fake = MockStreamingRKLLMLib(
        responses=[
            [
                b"Price is ",
                b"\xe2\x82",
                b"\xac5",
            ],
            [
                b"Thinking...</think>\n",
                b'<tool_call>{"name": "bash", "arguments": {"cmd": "pwd"}}</tool_call>',
            ],
        ]
    )
    cfg = ServerConfig(
        model_path="/models/Qwen3.5-4B-w8a8.rkllm",
        model_name="Qwen/Qwen3.5-4B",
        checkpoint=True,
        checkpoint_interval=256,
        checkpoint_max_count=3,
    )
    engine = RKLLMServerEngine(cfg, rkllm_lib=fake)

    async def scenario(app):
        status, headers, body = await asgi_request(
            app,
            "POST",
            "/v1/chat/completions",
            json_body={
                "model": "Qwen/Qwen3.5-4B",
                "messages": [{"role": "user", "content": "Cost?"}],
                "stream": True,
                "stream_options": {"include_usage": True},
            },
        )
        assert status == 200
        assert "text/event-stream" in headers["content-type"]
        lines = [
            line
            for line in body.decode("utf-8").splitlines()
            if line.startswith("data: ")
        ]
        assert lines[-1] == "data: [DONE]"
        events = [json.loads(line[len("data: ") :]) for line in lines[:-1]]
        assert events[0]["choices"][0]["delta"]["role"] == "assistant"
        content = "".join(
            ev["choices"][0]["delta"].get("content", "")
            for ev in events
            if ev["choices"]
        )
        assert content == "Price is €5"
        assert events[-2]["choices"][0]["finish_reason"] == "stop"
        assert events[-1]["choices"] == []
        assert events[-1]["usage"]["total_tokens"] > 0

        # Second streaming request: reasoning + tool_call delta
        s2, _, b2 = await asgi_request(
            app,
            "POST",
            "/v1/chat/completions",
            json_body={
                "model": "Qwen/Qwen3.5-4B",
                "messages": [{"role": "user", "content": "Where am I?"}],
                "stream": True,
                "enable_thinking": True,
                "tools": [
                    {
                        "type": "function",
                        "function": {"name": "bash", "parameters": {"type": "object"}},
                    }
                ],
            },
        )
        assert s2 == 200
        l2 = [
            line
            for line in b2.decode("utf-8").splitlines()
            if line.startswith("data: ")
        ]
        ev2 = [json.loads(line[len("data: ") :]) for line in l2[:-1]]
        reasoning = "".join(
            ev["choices"][0]["delta"].get("reasoning_content", "")
            for ev in ev2
            if ev["choices"]
        )
        tool_deltas = [
            tc
            for ev in ev2
            if ev["choices"]
            for tc in ev["choices"][0]["delta"].get("tool_calls", [])
        ]
        assert reasoning == "Thinking..."
        assert len(tool_deltas) == 1
        assert tool_deltas[0]["index"] == 0
        assert tool_deltas[0]["function"]["name"] == "bash"
        assert ev2[-1]["choices"][0]["finish_reason"] == "tool_calls"

        # Checkpoint mode preserves KV cache across turns
        assert fake.cleared_kv == []
        assert fake.runs[0]["has_checkpoint"] is True
        assert fake.runs[1]["has_checkpoint"] is True

        s3, _, _ = await asgi_request(app, "POST", "/v1/kv_cache/clear")
        assert s3 == 200
        assert fake.cleared_kv == [0]

    run_with_engine(engine, scenario)


def test_runtime_template_tools_prompt_cache_and_error():
    fake = MockStreamingRKLLMLib(responses=[[b"ok"]])
    cfg = ServerConfig(
        model_path="/models/custom.rkllm",
        model_name="custom",
        chat_template="runtime",
        prompt_cache_path="/tmp/prefix.cache",
    )
    engine = RKLLMServerEngine(cfg, rkllm_lib=fake)

    async def scenario(app):
        status, _, _ = await asgi_request(
            app,
            "POST",
            "/v1/chat/completions",
            json_body={
                "model": "custom",
                "messages": [{"role": "user", "content": "Hi"}],
                "tools": [
                    {
                        "type": "function",
                        "function": {"name": "ping", "parameters": {"type": "object"}},
                    }
                ],
            },
        )
        assert status == 200
        # Prompt cache loaded at init + re-armed before request
        assert len(fake.loaded_caches) == 2
        # Runtime function tools set and then reset to []
        assert len(fake.function_tools) == 2
        assert b"ping" in fake.function_tools[0][1]
        assert fake.function_tools[1][1] == b"[]"

    run_with_engine(engine, scenario)

    # Error propagation -> OpenAI 500 JSON error
    err_fake = MockStreamingRKLLMLib(error_on_run=True)
    err_engine = RKLLMServerEngine(
        ServerConfig(
            model_path="/models/Qwen3.5-4B.rkllm", model_name="Qwen/Qwen3.5-4B"
        ),
        rkllm_lib=err_fake,
    )

    async def err_scenario(app):
        status, _, body = await asgi_request(
            app,
            "POST",
            "/v1/chat/completions",
            json_body={
                "model": "Qwen/Qwen3.5-4B",
                "messages": [{"role": "user", "content": "Boom"}],
            },
        )
        assert status == 500
        err_json = json.loads(body)
        assert err_json["error"]["type"] == "server_error"
        assert err_json["error"]["code"] == 500

    run_with_engine(err_engine, err_scenario)


def test_completions_endpoint_and_stop_sequence():
    fake = MockStreamingRKLLMLib(
        responses=[[b"def add(a, b):\n    return a + b\nEND", b"\nmore stuff"]]
    )
    cfg = ServerConfig(
        model_path="/models/Qwen3.5-4B.rkllm",
        model_name="Qwen/Qwen3.5-4B",
    )
    engine = RKLLMServerEngine(cfg, rkllm_lib=fake)

    async def scenario(app):
        status, _, body = await asgi_request(
            app,
            "POST",
            "/v1/completions",
            json_body={
                "model": "Qwen/Qwen3.5-4B",
                "prompt": "Write add:",
                "stop": ["\nEND"],
            },
        )
        assert status == 200
        data = json.loads(body)
        assert data["object"] == "text_completion"
        assert data["choices"][0]["text"] == "def add(a, b):\n    return a + b"
        assert data["choices"][0]["finish_reason"] == "stop"
        assert fake.aborted >= 1

    run_with_engine(engine, scenario)


def test_fifo_queuing_serializes_concurrent_requests():
    fake = MockStreamingRKLLMLib(
        responses=[[b"resp-1"], [b"resp-2"], [b"resp-3"]],
        chunk_delay=0.05,
    )
    cfg = ServerConfig(
        model_path="/models/Qwen3.5-9B.rkllm",
        model_name="Qwen/Qwen3.5-9B",
    )
    engine = RKLLMServerEngine(cfg, rkllm_lib=fake)

    async def scenario(app):
        async def call(label: str, stream: bool):
            status, _, body = await asgi_request(
                app,
                "POST",
                "/v1/chat/completions",
                json_body={
                    "model": "Qwen/Qwen3.5-9B",
                    "messages": [{"role": "user", "content": label}],
                    "stream": stream,
                },
            )
            assert status == 200
            if stream:
                return body.decode("utf-8")
            return json.loads(body)["choices"][0]["message"]["content"]

        t1 = asyncio.create_task(call("REQ-1", False))
        await asyncio.sleep(0.01)
        t2 = asyncio.create_task(call("REQ-2", True))
        await asyncio.sleep(0.01)
        t3 = asyncio.create_task(call("REQ-3", False))
        return await asyncio.gather(t1, t2, t3)

    r1, r2, r3 = run_with_engine(engine, scenario)
    assert r1 == "resp-1"
    assert "resp-2" in r2
    assert r3 == "resp-3"
    assert fake.max_concurrent_runs == 1
    assert "REQ-1" in fake._run_order[0]
    assert "REQ-2" in fake._run_order[1]
    assert "REQ-3" in fake._run_order[2]


def test_stream_cancellation_aborts_npu_before_releasing_lock():
    fake = MockStreamingRKLLMLib(
        responses=[[b"a", b"b", b"c", b"d", b"e", b"f"], [b"after-cancel"]],
        chunk_delay=0.04,
    )
    cfg = ServerConfig(
        model_path="/models/Qwen3.5-9B.rkllm",
        model_name="Qwen/Qwen3.5-9B",
    )
    engine = RKLLMServerEngine(cfg, rkllm_lib=fake)

    async def scenario(app):
        t1 = asyncio.create_task(
            asgi_request(
                app,
                "POST",
                "/v1/chat/completions",
                json_body={
                    "model": "Qwen/Qwen3.5-9B",
                    "messages": [{"role": "user", "content": "slow stream"}],
                    "stream": True,
                },
            )
        )
        await asyncio.sleep(0.05)
        t1.cancel()
        with pytest.raises(asyncio.CancelledError):
            await t1

        # Next request must run cleanly without colliding on the NPU
        status, _, body = await asgi_request(
            app,
            "POST",
            "/v1/chat/completions",
            json_body={
                "model": "Qwen/Qwen3.5-9B",
                "messages": [{"role": "user", "content": "next"}],
            },
        )
        assert status == 200
        assert json.loads(body)["choices"][0]["message"]["content"] == "after-cancel"

    run_with_engine(engine, scenario)
    assert fake.aborted >= 1
    assert fake.max_concurrent_runs == 1


def test_webui_static_serving(tmp_path):
    (tmp_path / "index.html").write_text("<html>RKLLM PWA</html>", encoding="utf-8")
    (tmp_path / "style.css").write_text("body { margin: 0; }", encoding="utf-8")
    (tmp_path / "elm.js").write_text("console.log('elm');", encoding="utf-8")
    (tmp_path / "manifest.webmanifest").write_text('{"name":"RKLLM"}', encoding="utf-8")
    (tmp_path / "sw.js").write_text("// sw", encoding="utf-8")
    (tmp_path / "icon.svg").write_text("<svg></svg>", encoding="utf-8")
    (tmp_path / "icon-maskable.svg").write_text("<svg>mask</svg>", encoding="utf-8")
    (tmp_path / "favicon.ico").write_bytes(b"\x00\x00\x01\x00ICO")
    (tmp_path / "apple-touch-icon.png").write_bytes(b"\x89PNGAPPLE")
    (tmp_path / "icon-192.png").write_bytes(b"\x89PNG192")
    (tmp_path / "icon-512.png").write_bytes(b"\x89PNG512")
    (tmp_path / "icon-maskable-512.png").write_bytes(b"\x89PNGMASK512")

    fake = MockStreamingRKLLMLib()
    cfg = ServerConfig(
        model_path="/models/Qwen3.5-9B.rkllm",
        model_name="Qwen/Qwen3.5-9B",
        webui_dir=str(tmp_path),
    )
    engine = RKLLMServerEngine(cfg, rkllm_lib=fake)

    async def scenario(app):
        s_h, _, b_h = await asgi_request(app, "GET", "/health")
        assert s_h == 200
        h = json.loads(b_h)
        assert h["webui"] is True
        assert h["api_key_required"] is False

        for path, expected_ct, snippet in [
            ("/", "text/html", b"RKLLM PWA"),
            ("/index.html", "text/html", b"RKLLM PWA"),
            ("/style.css", "text/css", b"body"),
            ("/elm.js", "application/javascript", b"elm"),
            ("/manifest.webmanifest", "application/manifest+json", b"RKLLM"),
            ("/sw.js", "application/javascript", b"// sw"),
            ("/icon.svg", "image/svg+xml", b"<svg>"),
            ("/icon-maskable.svg", "image/svg+xml", b"<svg>mask</svg>"),
            ("/favicon.ico", "image/x-icon", b"ICO"),
            ("/apple-touch-icon.png", "image/png", b"PNGAPPLE"),
            ("/icon-192.png", "image/png", b"PNG192"),
            ("/icon-512.png", "image/png", b"PNG512"),
            ("/icon-maskable-512.png", "image/png", b"PNGMASK512"),
        ]:
            status, headers, body = await asgi_request(app, "GET", path)
            assert status == 200, path
            assert expected_ct in headers["content-type"]
            assert snippet in body

        # API routes still work alongside WebUI
        s_m, _, b_m = await asgi_request(app, "GET", "/v1/models")
        assert s_m == 200
        assert json.loads(b_m)["data"][0]["id"] == "Qwen/Qwen3.5-9B"

    run_with_engine(engine, scenario)


def test_webui_custom_title_injection_and_manifest(tmp_path):
    (tmp_path / "index.html").write_text(
        '<html><head><meta name="apple-mobile-web-app-title" content="RKLLM" />'
        "<title>RKLLM Chat</title></head><body></body></html>",
        encoding="utf-8",
    )
    (tmp_path / "manifest.webmanifest").write_text(
        '{"name":"RKLLM Chat","short_name":"RKLLM","display":"standalone"}',
        encoding="utf-8",
    )

    fake = MockStreamingRKLLMLib()
    cfg = ServerConfig(
        model_path="/models/Qwen3.5-9B.rkllm",
        model_name="Qwen/Qwen3.5-9B",
        webui_dir=str(tmp_path),
        webui_title='Mind2 "Local" <AI>',
    )
    engine = RKLLMServerEngine(cfg, rkllm_lib=fake)

    async def scenario(app):
        s_h, _, b_h = await asgi_request(app, "GET", "/health")
        assert s_h == 200
        assert json.loads(b_h)["webui_title"] == 'Mind2 "Local" <AI>'

        s_idx, _, b_idx = await asgi_request(app, "GET", "/")
        assert s_idx == 200
        html_out = b_idx.decode("utf-8")
        assert '<title>Mind2 "Local" &lt;AI&gt;</title>' in html_out
        assert 'content="Mind2 &quot;Local&quot; &lt;AI&gt;"' in html_out

        s_man, h_man, b_man = await asgi_request(app, "GET", "/manifest.webmanifest")
        assert s_man == 200
        assert "application/manifest+json" in h_man["content-type"]
        manifest = json.loads(b_man)
        assert manifest["name"] == 'Mind2 "Local" <AI>'
        assert manifest["short_name"] == 'Mind2 "Local" <AI>'
        assert manifest["display"] == "standalone"

    run_with_engine(engine, scenario)


def test_streaming_errors_and_context_length_exceeded():
    # 1. Pre-stream error with oversized prompt returns HTTP 400 context_length_exceeded
    #    (not HTTP 200 with silent empty finish_reason="stop" and [DONE])
    overflow_fake = MockStreamingRKLLMLib(error_on_run=True)
    overflow_engine = RKLLMServerEngine(
        ServerConfig(
            model_path="/models/Qwen3.5-9B.rkllm",
            model_name="Qwen/Qwen3.5-9B",
            max_context_len=1024,
            checkpoint=True,
        ),
        rkllm_lib=overflow_fake,
    )

    async def overflow_scenario(app):
        huge_tool_output = "x" * 3000
        status, _, body = await asgi_request(
            app,
            "POST",
            "/v1/chat/completions",
            json_body={
                "model": "Qwen/Qwen3.5-9B",
                "messages": [
                    {"role": "user", "content": "Build game"},
                    {
                        "role": "tool",
                        "tool_call_id": "call_1",
                        "content": huge_tool_output,
                    },
                ],
                "stream": True,
            },
        )
        assert status == 400
        err_json = json.loads(body)
        assert err_json["error"]["code"] == "context_length_exceeded"
        assert err_json["error"]["type"] == "invalid_request_error"
        assert "maximum context length" in err_json["error"]["message"]
        # KV cache cleared on error even when checkpoint=True
        assert overflow_fake.cleared_kv == [0]

        # Short prompt pre-stream error returns HTTP 500 server_error
        s500, _, b500 = await asgi_request(
            app,
            "POST",
            "/v1/chat/completions",
            json_body={
                "model": "Qwen/Qwen3.5-9B",
                "messages": [{"role": "user", "content": "Hi"}],
                "stream": True,
            },
        )
        assert s500 == 500
        assert json.loads(b500)["error"]["type"] == "server_error"

        # /v1/completions streaming pre-stream overflow also returns HTTP 400
        sc, _, bc = await asgi_request(
            app,
            "POST",
            "/v1/completions",
            json_body={
                "model": "Qwen/Qwen3.5-9B",
                "prompt": huge_tool_output,
                "stream": True,
            },
        )
        assert sc == 400
        assert json.loads(bc)["error"]["code"] == "context_length_exceeded"

    run_with_engine(overflow_engine, overflow_scenario)

    # 2. Mid-stream error after first chunk emits SSE error frame without [DONE]
    mid_fake = MockStreamingRKLLMLib(
        responses=[[b"partial ", b"more"], [b"recovered"]],
        error_after_chunks=1,
    )
    mid_engine = RKLLMServerEngine(
        ServerConfig(
            model_path="/models/Qwen3.5-9B.rkllm",
            model_name="Qwen/Qwen3.5-9B",
            checkpoint=True,
        ),
        rkllm_lib=mid_fake,
    )

    async def mid_scenario(app):
        status, _, body = await asgi_request(
            app,
            "POST",
            "/v1/chat/completions",
            json_body={
                "model": "Qwen/Qwen3.5-9B",
                "messages": [{"role": "user", "content": "Hi"}],
                "stream": True,
            },
        )
        assert status == 200
        raw_text = body.decode("utf-8")
        assert "data: [DONE]" not in raw_text
        lines = [
            line[len("data: ") :]
            for line in raw_text.splitlines()
            if line.startswith("data: ")
        ]
        events = [json.loads(line) for line in lines]
        assert any("error" in ev for ev in events)
        assert not any(
            ev.get("choices") and ev["choices"][0].get("finish_reason") == "stop"
            for ev in events
        )
        assert mid_fake.cleared_kv == [0]

        # Lock was cleanly released; subsequent request runs normally
        mid_fake.error_after_chunks = None
        s2, _, b2 = await asgi_request(
            app,
            "POST",
            "/v1/chat/completions",
            json_body={
                "model": "Qwen/Qwen3.5-9B",
                "messages": [{"role": "user", "content": "Next"}],
                "repetition_penalty": 1.05,
            },
        )
        assert s2 == 200
        assert json.loads(b2)["choices"][0]["message"]["content"] == "recovered"
        assert mid_fake.runs[1]["repeat_penalty"] == pytest.approx(1.05)

    run_with_engine(mid_engine, mid_scenario)


def test_request_trace_file_logs_prompt_raw_output_sampling_and_errors(tmp_path):
    trace_path = tmp_path / "logs" / "trace.jsonl"
    fake = MockStreamingRKLLMLib(
        responses=[
            [
                b"Need weather</think>\n",
                b"<tool_call>\n<function=web_fetch>\n<parameter=url>\nhttps://fmi.fi\n</parameter>\n</function>\n</tool_call>",
            ]
        ]
    )
    engine = RKLLMServerEngine(
        ServerConfig(
            model_path="/models/Qwen3.5-9B.rkllm",
            model_name="Qwen/Qwen3.5-9B",
            max_context_len=1024,
            checkpoint=True,
            trace_file=str(trace_path),
        ),
        rkllm_lib=fake,
    )

    async def scenario(app):
        s1, _, _ = await asgi_request(
            app,
            "POST",
            "/v1/chat/completions",
            json_body={
                "model": "Qwen/Qwen3.5-9B",
                "messages": [{"role": "user", "content": "Weather?"}],
                "stream": True,
                "enable_thinking": True,
                "temperature": 0.6,
                "tools": [
                    {
                        "type": "function",
                        "function": {
                            "name": "web_fetch",
                            "parameters": {"type": "object"},
                        },
                    }
                ],
            },
        )
        assert s1 == 200

        fake.error_on_run = True
        s2, _, _ = await asgi_request(
            app,
            "POST",
            "/v1/chat/completions",
            json_body={
                "model": "Qwen/Qwen3.5-9B",
                "messages": [{"role": "user", "content": "y" * 3000}],
                "stream": True,
            },
        )
        assert s2 == 400

    run_with_engine(engine, scenario)

    lines = trace_path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2

    rec1 = json.loads(lines[0])
    assert rec1["status"] == "ok"
    assert rec1["finish_reason"] == "tool_calls"
    assert rec1["enable_thinking"] is True
    assert rec1["checkpoint"] is True
    assert rec1["tool_names"] == ["web_fetch"]
    assert rec1["client_overrides"]["temperature"] == pytest.approx(0.6)
    assert rec1["effective_sampling"]["temperature"] == pytest.approx(0.6)
    assert rec1["effective_sampling"]["top_k"] == 20
    assert rec1["effective_sampling"]["repeat_penalty"] == pytest.approx(1.0)
    assert "<|im_start|>user\nWeather?<|im_end|>" in rec1["rendered_prompt"]
    assert "<function=web_fetch>" in rec1["raw_output"]
    assert rec1["parsed_reasoning"] == "Need weather"
    assert rec1["parsed_tool_calls"][0]["function"]["name"] == "web_fetch"

    rec2 = json.loads(lines[1])
    assert rec2["status"] == "error"
    assert rec2["error"]["code"] == "context_length_exceeded"
    assert "maximum context length" in rec2["error"]["message"]


def test_health_token_stats_live_last_and_totals():
    fake = MockStreamingRKLLMLib(
        responses=[
            [b"One ", b"two ", b"three ", b"four"],
            [b"answer\nEND", b" trailing"],
        ],
        chunk_delay=0.04,
    )
    cfg = ServerConfig(
        model_path="/models/Qwen3.5-9B.rkllm",
        model_name="Qwen/Qwen3.5-9B",
        max_context_len=16384,
    )
    engine = RKLLMServerEngine(cfg, rkllm_lib=fake)

    async def scenario(app):
        # 1. Idle before first request
        s0, _, b0 = await asgi_request(app, "GET", "/health")
        assert s0 == 200
        h0 = json.loads(b0)
        assert h0["stats"]["active"] is None
        assert h0["stats"]["last"] is None
        assert h0["stats"]["totals"]["requests"] == 0
        assert h0["stats"]["totals"]["prompt_tokens"] == 0
        assert h0["stats"]["totals"]["completion_tokens"] == 0

        # 2. Poll /health while a streaming request is actively generating
        req_task = asyncio.create_task(
            asgi_request(
                app,
                "POST",
                "/v1/chat/completions",
                json_body={
                    "model": "Qwen/Qwen3.5-9B",
                    "messages": [{"role": "user", "content": "Count to four"}],
                    "stream": True,
                },
            )
        )
        seen_active = None
        for _ in range(30):
            await asyncio.sleep(0.015)
            _, _, bh = await asgi_request(app, "GET", "/health")
            hh = json.loads(bh)
            act = hh["stats"]["active"]
            if act is not None and act["completion_tokens"] >= 1:
                seen_active = act
                break
        st1, _, _ = await req_task
        assert st1 == 200
        assert seen_active is not None
        assert seen_active["model"] == "Qwen/Qwen3.5-9B"
        assert seen_active["phase"] == "generate"
        assert seen_active["prompt_chars"] > 0
        assert seen_active["completion_tokens"] >= 1
        assert seen_active["elapsed_ms"] >= 0.0
        assert seen_active["ttft_ms"] is not None

        # 3. Completed stats in last & totals
        s1, _, b1 = await asgi_request(app, "GET", "/health")
        assert s1 == 200
        h1 = json.loads(b1)
        assert h1["stats"]["active"] is None
        last1 = h1["stats"]["last"]
        assert last1["status"] == "ok"
        assert last1["model"] == "Qwen/Qwen3.5-9B"
        assert last1["prompt_tokens"] >= 20
        assert last1["completion_tokens"] == 4
        assert last1["prefill_time_ms"] == pytest.approx(100.0)
        assert last1["prefill_tokens_per_sec"] > 0.0
        assert last1["generate_time_ms"] == pytest.approx(200.0)
        assert last1["generate_tokens_per_sec"] == pytest.approx(20.0)
        assert last1["kv_cache_size"] == 25
        assert last1["memory_usage_mb"] == pytest.approx(4096.0)

        # 4. Stop-sequence completion counts as "ok", not "aborted"
        fake.chunk_delay = 0.0
        st2, _, _ = await asgi_request(
            app,
            "POST",
            "/v1/completions",
            json_body={
                "model": "Qwen/Qwen3.5-9B",
                "prompt": "Say answer:",
                "stop": ["\nEND"],
            },
        )
        assert st2 == 200
        _, _, b2 = await asgi_request(app, "GET", "/health")
        h2 = json.loads(b2)
        assert h2["stats"]["last"]["status"] == "ok"
        assert h2["stats"]["totals"]["requests"] == 2
        assert h2["stats"]["totals"]["aborted"] == 0

        # 5. Errored request increments errors and sets last.status="error"
        fake.error_on_run = True
        st3, _, _ = await asgi_request(
            app,
            "POST",
            "/v1/chat/completions",
            json_body={
                "model": "Qwen/Qwen3.5-9B",
                "messages": [{"role": "user", "content": "Fail"}],
            },
        )
        assert st3 == 500
        _, _, b3 = await asgi_request(app, "GET", "/health")
        h3 = json.loads(b3)
        assert h3["stats"]["last"]["status"] == "error"
        totals = h3["stats"]["totals"]
        assert totals["requests"] == 3
        assert totals["errors"] == 1
        assert totals["prompt_tokens"] >= 40
        assert totals["completion_tokens"] >= 5
        assert totals["avg_prefill_tokens_per_sec"] > 0.0
        assert totals["avg_generate_tokens_per_sec"] > 0.0

    run_with_engine(engine, scenario)


def test_stream_parser_incremental_xml_tool_calls():
    tools = [
        {
            "type": "function",
            "function": {
                "name": "write",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string"},
                        "content": {"type": "string"},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "read",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string"},
                        "offset": {"type": "integer"},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "edit",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string"},
                        "edits": {"type": "array"},
                    },
                },
            },
        },
    ]

    # 1. String params stream token-by-token BEFORE </tool_call> arrives,
    #    preserving quotes, newlines, HTML tags, and stripping boundary newlines.
    p = OutputStreamParser(
        parse_tools=True,
        tool_schemas=tools,
        stream_xml_tool_calls=True,
    )
    chunks = [
        "<tool_call>\n<fun",
        "ction=write>\n<para",
        "meter=path>\njs/game.js\n</para",
        "meter>\n<parameter=content>\n",
        'const title = "Pinball";\n',
        "<h1>Score</h1>\n",
        "console.log(title);\n\n",
        "</parameter>\n</function>\n</tool_call>",
    ]
    deltas_by_idx: dict[int, dict[str, str]] = {}
    saw_midstream_delta = False
    for i, ch in enumerate(chunks):
        d = p.feed(ch)
        for td in d.tool_call_deltas:
            entry = deltas_by_idx.setdefault(
                td.index, {"id": "", "name": "", "args": ""}
            )
            if td.id:
                entry["id"] = td.id
            if td.name:
                entry["name"] = td.name
            entry["args"] += td.arguments_delta
            if i < len(chunks) - 1:
                saw_midstream_delta = True
    tail = p.finish()
    for td in tail.tool_call_deltas:
        deltas_by_idx[td.index]["args"] += td.arguments_delta

    assert saw_midstream_delta is True
    assert len(p.tool_calls) == 1
    assert deltas_by_idx[0]["name"] == "write"
    expected = {
        "path": "js/game.js",
        "content": 'const title = "Pinball";\n<h1>Score</h1>\nconsole.log(title);\n',
    }
    assert json.loads(deltas_by_idx[0]["args"]) == expected
    assert json.loads(p.tool_calls[0].arguments) == expected

    # 2. Mixed string + integer/array params + multiple <function> blocks + missing </parameter>
    p2 = OutputStreamParser(
        parse_tools=True,
        tool_schemas=tools,
        stream_xml_tool_calls=True,
    )
    stream2 = (
        "<tool_call>\n"
        "<function=read>\n"
        "<parameter=path>a.js\n"
        "<parameter=offset>\n42\n</parameter>\n"
        "</function>\n"
        "<function=edit>\n"
        "<parameter=path>\na.js\n</parameter>\n"
        '<parameter=edits>\n[{"oldText": "x", "newText": "y"}]\n</parameter>\n'
        "</function>\n"
        "</tool_call>"
    )
    rebuilt: dict[int, dict[str, str]] = {}
    # Feed 3 chars at a time to stress tag/newline boundary splitting
    for pos in range(0, len(stream2), 3):
        d = p2.feed(stream2[pos : pos + 3])
        for td in d.tool_call_deltas:
            e = rebuilt.setdefault(td.index, {"name": "", "args": ""})
            if td.name:
                e["name"] = td.name
            e["args"] += td.arguments_delta
    for td in p2.finish().tool_call_deltas:
        rebuilt[td.index]["args"] += td.arguments_delta

    assert len(p2.tool_calls) == 2
    assert rebuilt[0]["name"] == "read"
    assert json.loads(rebuilt[0]["args"]) == {"path": "a.js", "offset": 42}
    assert rebuilt[1]["name"] == "edit"
    assert json.loads(rebuilt[1]["args"]) == {
        "path": "a.js",
        "edits": [{"oldText": "x", "newText": "y"}],
    }

    # 3. Hybrid JSON inside <function=read> and unterminated <tool_call> at EOF
    p3 = OutputStreamParser(
        parse_tools=True,
        tool_schemas=tools,
        stream_xml_tool_calls=True,
    )
    acc3: dict[int, str] = {}
    for ch in (
        '<tool_call>\n<function=read>\n{"path": "m.py"}\n</function>\n</tool_call>',
        "<tool_call><function=write><parameter=path>cut.js</parameter><parameter=content>const a = 1;",
    ):
        for td in p3.feed(ch).tool_call_deltas:
            acc3[td.index] = acc3.get(td.index, "") + td.arguments_delta
    for td in p3.finish().tool_call_deltas:
        acc3[td.index] = acc3.get(td.index, "") + td.arguments_delta
    assert json.loads(acc3[0]) == {"path": "m.py"}
    assert json.loads(acc3[1]) == {"path": "cut.js", "content": "const a = 1;"}


def test_stream_parser_incremental_xml_tag_boundary_splits():
    tools = [
        {
            "type": "function",
            "function": {
                "name": "bash",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "command": {"type": "string"},
                        "timeout": {"type": "number"},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "read",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string"},
                        "offset": {"type": "integer"},
                    },
                },
            },
        },
    ]

    # 1. Exact Qwen3.5 BPE split where `</parameter` / `</function` arrive without `>`
    p = OutputStreamParser(
        parse_tools=True,
        tool_schemas=tools,
        stream_xml_tool_calls=True,
    )
    bpe_chunks = [
        "<tool_call>",
        "\n",
        "<function",
        "=bash",
        ">\n",
        "<parameter",
        "=command",
        ">\n",
        "ls -la /workspace/mind2-demo/",
        "\n",
        "</parameter",
        ">\n",
        "</function",
        ">\n",
        "</tool_call>",
    ]
    args_stream = ""
    for ch in bpe_chunks:
        for td in p.feed(ch).tool_call_deltas:
            args_stream += td.arguments_delta
    for td in p.finish().tool_call_deltas:
        args_stream += td.arguments_delta
    assert len(p.tool_calls) == 1
    assert p.tool_calls[0].name == "bash"
    assert json.loads(args_stream) == {"command": "ls -la /workspace/mind2-demo/"}
    assert json.loads(p.tool_calls[0].arguments) == {
        "command": "ls -la /workspace/mind2-demo/"
    }

    # 2. 1-character-at-a-time split across string params, buffered params,
    #    whitespace inside closing tags, unclosed parameter before `<parameter name=...>`,
    #    stray text between functions, hybrid JSON fallback, and literal `<` / `<parameters>`.
    corpus = (
        "<tool_call>\n"
        "<function=bash>\n"
        "<parameter=command>\n"
        "echo '<parameters> 1 < 2'\n"
        "</parameter >\n"
        '<parameter name="timeout">\n30\n</parameter>\n'
        "</function >\n"
        "ignored stray text "
        "<function=read>\n"
        "<parameter=path>\na.py\n"
        '<parameter name="offset">\n12\n</parameter>\n'
        "</function>\n"
        "<function=read>\n"
        '{"path": "b.py"}\n'
        "</function>\n"
        "</tool_call>"
    )
    p_char = OutputStreamParser(
        parse_tools=True,
        tool_schemas=tools,
        stream_xml_tool_calls=True,
    )
    rebuilt: dict[int, dict[str, str]] = {}
    for ch in corpus:
        for td in p_char.feed(ch).tool_call_deltas:
            entry = rebuilt.setdefault(td.index, {"name": "", "args": ""})
            if td.name:
                entry["name"] = td.name
            entry["args"] += td.arguments_delta
    for td in p_char.finish().tool_call_deltas:
        rebuilt[td.index]["args"] += td.arguments_delta

    assert len(p_char.tool_calls) == 3
    assert rebuilt[0]["name"] == "bash"
    assert json.loads(rebuilt[0]["args"]) == {
        "command": "echo '<parameters> 1 < 2'",
        "timeout": 30,
    }
    assert rebuilt[1]["name"] == "read"
    assert json.loads(rebuilt[1]["args"]) == {"path": "a.py", "offset": 12}
    assert rebuilt[2]["name"] == "read"
    assert json.loads(rebuilt[2]["args"]) == {"path": "b.py"}

    # 3. Dropped leading `<` on `function=...>` / `parameter=...>` (observed on W4A8 9B),
    #    both buffered and streamed 1-char-at-a-time, without corrupting literal content.
    dropped_lt = (
        "<tool_call>\n"
        "function=bash>\n"
        "<parameter=command>\n"
        "pwd\n"
        "</parameter>\n"
        "</function>\n"
        "function=read>\n"
        "parameter=path>\n"
        "notes.txt\n"
        "</parameter>\n"
        "parameter=offset>\n"
        "5\n"
        "</parameter>\n"
        "</function>\n"
        "</tool_call>"
    )
    for stream_mode in (False, True):
        p_drop = OutputStreamParser(
            parse_tools=True,
            tool_schemas=tools,
            stream_xml_tool_calls=stream_mode,
        )
        rebuilt_drop: dict[int, dict[str, str]] = {}
        for ch in dropped_lt:
            for td in p_drop.feed(ch).tool_call_deltas:
                entry = rebuilt_drop.setdefault(td.index, {"name": "", "args": ""})
                if td.name:
                    entry["name"] = td.name
                entry["args"] += td.arguments_delta
        for td in p_drop.finish().tool_call_deltas:
            entry = rebuilt_drop.setdefault(td.index, {"name": "", "args": ""})
            if td.name:
                entry["name"] = td.name
            entry["args"] += td.arguments_delta

        assert len(p_drop.tool_calls) == 2
        assert p_drop.tool_calls[0].name == "bash"
        assert json.loads(p_drop.tool_calls[0].arguments) == {"command": "pwd"}
        assert json.loads(rebuilt_drop[0]["args"]) == {"command": "pwd"}
        assert p_drop.tool_calls[1].name == "read"
        assert json.loads(p_drop.tool_calls[1].arguments) == {
            "path": "notes.txt",
            "offset": 5,
        }
        assert json.loads(rebuilt_drop[1]["args"]) == {
            "path": "notes.txt",
            "offset": 5,
        }

    # Literal `function=fake>` / `parameter=fake>` inside parameter content must stay untouched
    literal_inside = (
        "<tool_call>\n"
        "<function=bash>\n"
        "<parameter=command>\n"
        "printf 'function=fake>\\nparameter=fake>'\n"
        "</parameter>\n"
        "</function>\n"
        "</tool_call>"
    )
    for stream_mode in (False, True):
        p_lit = OutputStreamParser(
            parse_tools=True,
            tool_schemas=tools,
            stream_xml_tool_calls=stream_mode,
        )
        for ch in literal_inside:
            p_lit.feed(ch)
        p_lit.finish()
        assert len(p_lit.tool_calls) == 1
        assert p_lit.tool_calls[0].name == "bash"
        assert json.loads(p_lit.tool_calls[0].arguments) == {
            "command": "printf 'function=fake>\\nparameter=fake>'"
        }


def test_chat_completions_streaming_incremental_xml_tool_calls_and_parallel_limit():
    fake = MockStreamingRKLLMLib(
        responses=[
            [
                b"<tool_call>\n<function=write>\n",
                b"<parameter=path>\njs/game.js\n</parameter",
                b">\n<parameter=content>\nconst x = 1;\n",
                b"const y = 2;\n</parameter",
                b">\n</function",
                b">\n",
                b"<function=write>\n<parameter=path>extra.js</parameter><parameter=content>hi</parameter></function>\n",
                b"</tool_call>",
            ]
        ]
    )
    cfg = ServerConfig(
        model_path="/models/Qwen3.5-4B.rkllm",
        model_name="Qwen/Qwen3.5-4B",
    )
    engine = RKLLMServerEngine(cfg, rkllm_lib=fake)

    async def scenario(app):
        status, _, body = await asgi_request(
            app,
            "POST",
            "/v1/chat/completions",
            json_body={
                "model": "Qwen/Qwen3.5-4B",
                "messages": [{"role": "user", "content": "Write game.js"}],
                "stream": True,
                "parallel_tool_calls": False,
                "tools": [
                    {
                        "type": "function",
                        "function": {
                            "name": "write",
                            "parameters": {
                                "type": "object",
                                "properties": {
                                    "path": {"type": "string"},
                                    "content": {"type": "string"},
                                },
                            },
                        },
                    }
                ],
            },
        )
        assert status == 200
        lines = [
            line
            for line in body.decode("utf-8").splitlines()
            if line.startswith("data: ")
        ]
        assert lines[-1] == "data: [DONE]"
        events = [json.loads(line[len("data: ") :]) for line in lines[:-1]]
        tc_deltas = [
            tc
            for ev in events
            if ev["choices"]
            for tc in ev["choices"][0]["delta"].get("tool_calls", [])
        ]
        # Streamed across multiple incremental chunks, and parallel_tool_calls=False drops index >= 1
        assert len(tc_deltas) > 2
        assert {tc["index"] for tc in tc_deltas} == {0}
        assert tc_deltas[0]["id"].startswith("call_")
        assert tc_deltas[0]["function"]["name"] == "write"
        assembled_args = "".join(
            tc["function"].get("arguments", "") for tc in tc_deltas
        )
        assert json.loads(assembled_args) == {
            "path": "js/game.js",
            "content": "const x = 1;\nconst y = 2;",
        }
        assert events[-1]["choices"][0]["finish_reason"] == "tool_calls"

    run_with_engine(engine, scenario)


def test_streaming_sse_keepalives_and_bounded_prefill_header_wait(monkeypatch):
    import rkllm.server as server_mod

    monkeypatch.setattr(server_mod, "SSE_PREFILL_HEADER_WAIT_SECONDS", 0.04)
    monkeypatch.setattr(server_mod, "SSE_KEEPALIVE_INTERVAL_SECONDS", 0.03)

    # 1. Slow prefill / generation emits `: keepalive` comments and still delivers full stream
    slow_fake = MockStreamingRKLLMLib(
        responses=[[b"hello ", b"world"], [b"completed text"]],
        chunk_delay=0.10,
    )
    engine = RKLLMServerEngine(
        ServerConfig(
            model_path="/models/Qwen3.5-4B.rkllm",
            model_name="Qwen/Qwen3.5-4B",
        ),
        rkllm_lib=slow_fake,
    )

    async def scenario(app):
        s1, headers1, b1 = await asgi_request(
            app,
            "POST",
            "/v1/chat/completions",
            json_body={
                "model": "Qwen/Qwen3.5-4B",
                "messages": [{"role": "user", "content": "Slow prefill"}],
                "stream": True,
            },
        )
        assert s1 == 200
        assert "text/event-stream" in headers1["content-type"]
        raw1 = b1.decode("utf-8")
        assert ": keepalive" in raw1
        data_lines = [
            line[len("data: ") :]
            for line in raw1.splitlines()
            if line.startswith("data: ")
        ]
        assert data_lines[-1] == "[DONE]"
        evs = [json.loads(line) for line in data_lines[:-1]]
        content = "".join(
            ev["choices"][0]["delta"].get("content", "") for ev in evs if ev["choices"]
        )
        assert content == "hello world"
        assert evs[-1]["choices"][0]["finish_reason"] == "stop"

        # /v1/completions streaming also emits keepalives on slow prefill
        s2, _, b2 = await asgi_request(
            app,
            "POST",
            "/v1/completions",
            json_body={
                "model": "Qwen/Qwen3.5-4B",
                "prompt": "Slow completion",
                "stream": True,
            },
        )
        assert s2 == 200
        raw2 = b2.decode("utf-8")
        assert ": keepalive" in raw2
        assert "completed text" in raw2

    run_with_engine(engine, scenario)

    # 2. Late prefill error AFTER SSE headers were committed emits SSE error frame without [DONE]
    late_err_fake = MockStreamingRKLLMLib(error_on_run=True)
    orig_run = late_err_fake.rkllm_run._impl

    def delayed_err_run(*args, **kwargs):
        import time as _time

        _time.sleep(0.10)
        return orig_run(*args, **kwargs)

    late_err_fake.rkllm_run._impl = delayed_err_run
    late_engine = RKLLMServerEngine(
        ServerConfig(
            model_path="/models/Qwen3.5-4B.rkllm",
            model_name="Qwen/Qwen3.5-4B",
        ),
        rkllm_lib=late_err_fake,
    )

    async def err_scenario(app):
        st, _, body = await asgi_request(
            app,
            "POST",
            "/v1/chat/completions",
            json_body={
                "model": "Qwen/Qwen3.5-4B",
                "messages": [{"role": "user", "content": "Boom later"}],
                "stream": True,
            },
        )
        assert st == 200
        raw = body.decode("utf-8")
        assert ": keepalive" in raw
        assert "data: [DONE]" not in raw
        evs = [
            json.loads(line[len("data: ") :])
            for line in raw.splitlines()
            if line.startswith("data: ")
        ]
        assert any("error" in ev for ev in evs)
        assert not any(ev.get("choices") for ev in evs)

    run_with_engine(late_engine, err_scenario)


def test_thinking_aware_sampling_and_auto_checkpoint():
    # 1. Qwen3.5 auto-enables checkpointing when checkpoint=None, and applies
    #    thinking_* sampling overrides only when enable_thinking=True
    qwen_fake = MockStreamingRKLLMLib(
        responses=[[b"code"], [b"thought</think>\nanswer"], [b"custom"]]
    )
    qwen_engine = RKLLMServerEngine(
        ServerConfig(
            model_path="/models/Qwen3.5-4B.rkllm",
            model_name="Qwen/Qwen3.5-4B",
            temperature=0.4,
            presence_penalty=0.0,
            thinking_temperature=0.75,
            thinking_top_p=0.9,
            thinking_top_k=40,
            thinking_presence_penalty=1.5,
        ),
        rkllm_lib=qwen_fake,
    )

    async def qwen_scenario(app):
        s_h, _, b_h = await asgi_request(app, "GET", "/health")
        assert s_h == 200
        assert json.loads(b_h)["checkpoint"] is True

        # Thinking off -> uses base coding sampling (presence_penalty=0.0, temp=0.4)
        s1, _, _ = await asgi_request(
            app,
            "POST",
            "/v1/chat/completions",
            json_body={
                "model": "Qwen/Qwen3.5-4B",
                "messages": [{"role": "user", "content": "Write css"}],
                "enable_thinking": False,
            },
        )
        assert s1 == 200
        assert qwen_fake.runs[0]["has_checkpoint"] is True
        assert qwen_fake.runs[0]["temperature"] == pytest.approx(0.4)
        assert qwen_fake.runs[0]["presence_penalty"] == pytest.approx(0.0)
        assert qwen_fake.runs[0]["top_k"] == 20

        # Thinking on -> switches to thinking_* sampling overrides automatically
        s2, _, _ = await asgi_request(
            app,
            "POST",
            "/v1/chat/completions",
            json_body={
                "model": "Qwen/Qwen3.5-4B",
                "messages": [{"role": "user", "content": "Reason"}],
                "enable_thinking": True,
            },
        )
        assert s2 == 200
        assert qwen_fake.runs[1]["temperature"] == pytest.approx(0.75)
        assert qwen_fake.runs[1]["top_p"] == pytest.approx(0.9)
        assert qwen_fake.runs[1]["top_k"] == 40
        assert qwen_fake.runs[1]["presence_penalty"] == pytest.approx(1.5)

        # Explicit per-request sampling still overrides thinking_* defaults
        s3, _, _ = await asgi_request(
            app,
            "POST",
            "/v1/chat/completions",
            json_body={
                "model": "Qwen/Qwen3.5-4B",
                "messages": [{"role": "user", "content": "Override"}],
                "enable_thinking": True,
                "temperature": 0.2,
                "presence_penalty": 0.25,
            },
        )
        assert s3 == 200
        assert qwen_fake.runs[2]["temperature"] == pytest.approx(0.2)
        assert qwen_fake.runs[2]["presence_penalty"] == pytest.approx(0.25)

    run_with_engine(qwen_engine, qwen_scenario)

    # 2. Non-Qwen3.5 models (e.g. Gemma 4) keep checkpoint=False by default
    gemma_fake = MockStreamingRKLLMLib(responses=[[b"hi"]])
    gemma_engine = RKLLMServerEngine(
        ServerConfig(
            model_path="/models/gemma-4-12b.rkllm",
            model_name="google/gemma-4-12B-it",
        ),
        rkllm_lib=gemma_fake,
    )

    async def gemma_scenario(app):
        s_h, _, b_h = await asgi_request(app, "GET", "/health")
        assert s_h == 200
        assert json.loads(b_h)["checkpoint"] is False

    run_with_engine(gemma_engine, gemma_scenario)


def test_serve_cli_help_does_not_require_librkllmrt():
    runner = CliRunner()
    res = runner.invoke(cli, ["serve", "--help"], env={"COLUMNS": "140"})
    assert res.exit_code == 0
    assert "--host" in res.output
    assert "--port" in res.output
    assert "--chat-template" in res.output
    assert "--prefix-cache" in res.output
    assert "--checkpoint" in res.output
    assert "--checkpoint-start-pos" in res.output
    assert "--thinking-presence-penalty" in res.output
    assert "--thinking-temperature" in res.output
    assert "--auto-prompt-cache" in res.output
    assert "--prompt-cache-dir" in res.output
    assert "--max-context-len" in res.output
    assert "--api-key" in res.output
    assert "--webui-dir" in res.output
    assert "--no-webui" in res.output
    assert "--trace-file" in res.output


def test_sqlite_job_manager_wal_persistence_events_and_restart(tmp_path):
    from rkllm.jobs import ChatJobManager
    import sqlite3

    jobs_dir = tmp_path / "jobs-sqlite"
    mgr1 = ChatJobManager(jobs_dir=jobs_dir, max_jobs=10)
    db_path = jobs_dir / "jobs.db"
    assert db_path.is_file()

    job, created = mgr1.create_job(
        model="qwen3.5-4b",
        client_request_id="req-sqlite-1",
        request_payload={
            "model": "qwen3.5-4b",
            "messages": [{"role": "user", "content": "hi"}],
        },
    )
    assert created is True
    mgr1.publish_status(job, "generating", persist=True)
    mgr1.append_delta(job, content="Hello")
    mgr1.append_delta(job, content=" world")
    assert job.seq == 2

    # Verify SQLite WAL + persisted job_events replay even if in-memory deque is cleared
    job._events.clear()
    needs_snap, replay = mgr1.get_replay_plan(job, 1)
    assert needs_snap is False
    assert len(replay) == 1
    assert replay[0]["seq"] == 2
    assert replay[0]["delta"]["content"] == " world"

    conn = sqlite3.connect(str(db_path))
    mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
    conn.close()
    assert str(mode).lower() == "wal"
    mgr1.close()

    # Simulate server restart: orphaned non-terminal job transitions to failed
    mgr2 = ChatJobManager(jobs_dir=jobs_dir, max_jobs=10)
    reloaded = mgr2.get(job.job_id)
    assert reloaded is not None
    assert reloaded.status == "failed"
    assert reloaded.error["code"] == "server_restarted"
    mgr2.close()


def test_async_job_tool_suspension_releases_npu_and_resumes(tmp_path):
    fake = MockStreamingRKLLMLib(
        responses=[
            [
                b"Running Python...",
                b"<tool_call><function=run_python><parameter=code>print(6*7)</parameter></function></tool_call>",
            ],
            [b"Other job answer."],
            [b"The result is 42."],
        ]
    )
    cfg = ServerConfig(
        model_path="/models/Qwen3.5-4B.rkllm",
        model_name="qwen3.5-4b",
        chat_template="chatml",
        jobs_dir=str(tmp_path / "jobs"),
        auto_prompt_cache=False,
    )
    engine = RKLLMServerEngine(cfg, rkllm_lib=fake)

    async def scenario(app):
        # 1. Submit job #1 with suspend_on_tool_call=True
        s1, _, b1 = await asgi_request(
            app,
            "POST",
            "/v1/chat/jobs",
            json_body={
                "model": "qwen3.5-4b",
                "messages": [{"role": "user", "content": "Compute 6*7"}],
                "tools": [
                    {
                        "type": "function",
                        "function": {
                            "name": "run_python",
                            "parameters": {"type": "object"},
                        },
                    }
                ],
                "suspend_on_tool_call": True,
                "client_request_id": "suspend-job-1",
            },
        )
        assert s1 == 202
        job1_id = json.loads(b1)["job_id"]

        # Wait for job #1 to reach awaiting_client_tool
        deadline = time.monotonic() + 3.0
        j1_state = None
        while time.monotonic() < deadline:
            _, _, bj = await asgi_request(app, "GET", f"/v1/chat/jobs/{job1_id}")
            j1_state = json.loads(bj)
            if j1_state["status"] == "awaiting_client_tool":
                break
            await asyncio.sleep(0.02)
        assert j1_state is not None
        assert j1_state["status"] == "awaiting_client_tool"
        assert len(j1_state["tool_calls"]) == 1
        assert j1_state["tool_calls"][0]["function"]["name"] == "run_python"

        # 2. While job #1 is suspended, NPU is free: job #2 executes and completes
        s2, _, b2 = await asgi_request(
            app,
            "POST",
            "/v1/chat/jobs",
            json_body={
                "model": "qwen3.5-4b",
                "messages": [{"role": "user", "content": "Quick question"}],
                "client_request_id": "other-job-2",
            },
        )
        assert s2 == 202
        job2_id = json.loads(b2)["job_id"]
        deadline = time.monotonic() + 3.0
        j2_state = None
        while time.monotonic() < deadline:
            _, _, bj2 = await asgi_request(app, "GET", f"/v1/chat/jobs/{job2_id}")
            j2_state = json.loads(bj2)
            if j2_state["status"] == "completed":
                break
            await asyncio.sleep(0.02)
        assert j2_state is not None
        assert j2_state["status"] == "completed"
        assert j2_state["content"] == "Other job answer."

        # 3. Submit client tool result to resume job #1
        sr, _, br = await asgi_request(
            app,
            "POST",
            f"/v1/chat/jobs/{job1_id}/tool_result",
            json_body={"output": "42"},
        )
        assert sr == 202
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            _, _, bj = await asgi_request(app, "GET", f"/v1/chat/jobs/{job1_id}")
            j1_state = json.loads(bj)
            if j1_state["status"] == "completed":
                break
            await asyncio.sleep(0.02)
        assert j1_state["status"] == "completed"
        assert "The result is 42." in j1_state["content"]

        # 4. SSE stream emits id: <seq> lines
        s_ev, _, b_ev = await asgi_request(
            app, "GET", f"/v1/chat/jobs/{job2_id}/events"
        )
        assert s_ev == 200
        assert "id: " in b_ev.decode("utf-8")

    run_with_engine(engine, scenario)


def test_truncated_tool_call_reports_length_not_tool_calls(tmp_path):
    tools = [
        {
            "type": "function",
            "function": {
                "name": "write",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string"},
                        "content": {"type": "string"},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "edit",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string"},
                        "edits": {"type": "array"},
                    },
                },
            },
        },
    ]

    # 1. Parser unit checks: truncated=True never synthetically closes a half-written call
    p_str = OutputStreamParser(
        parse_tools=True, tool_schemas=tools, stream_xml_tool_calls=True
    )
    acc = ""
    for ch in (
        "<tool_call>\n<function=write>\n<parameter=path>\ngame.js\n</parameter>\n",
        "<parameter=content>\nconst x = 1;\n// cut off mid-file",
    ):
        for td in p_str.feed(ch).tool_call_deltas:
            acc += td.arguments_delta
    tail_str = p_str.finish(truncated=True)
    assert p_str.truncated_tool_call is True
    assert p_str.tool_calls == []
    assert tail_str.tool_call_deltas == []
    assert not acc.endswith("}")

    p_buf = OutputStreamParser(
        parse_tools=True, tool_schemas=tools, stream_xml_tool_calls=True
    )
    acc_edit = ""
    for ch in (
        "<tool_call>\n<function=edit>\n<parameter=path>\ngame.js\n</parameter>\n",
        '<parameter=edits>\n[{"oldText": "const x = 1;',
    ):
        for td in p_buf.feed(ch).tool_call_deltas:
            acc_edit += td.arguments_delta
    tail_buf = p_buf.finish(truncated=True)
    assert p_buf.truncated_tool_call is True
    assert p_buf.tool_calls == []
    assert tail_buf.tool_call_deltas == []
    assert '"oldText"' not in acc_edit

    p_nonstream = OutputStreamParser(
        parse_tools=True, tool_schemas=tools, stream_xml_tool_calls=False
    )
    p_nonstream.feed(
        "<tool_call>\n<function=write>\n<parameter=path>game.js</parameter>\n<parameter=content>partial"
    )
    p_nonstream.finish(truncated=True)
    assert p_nonstream.truncated_tool_call is True
    assert p_nonstream.tool_calls == []
    assert "<tool_call>" in p_nonstream.content_text

    # 2. HTTP streaming, non-streaming, and background job when max_tokens cuts off a tool call
    fake_trunc = MockStreamingRKLLMLib(
        responses=[
            # Call 1 (stream=True, write truncated mid-content at 3 tokens)
            [
                b"<tool_call>\n<function=write>\n<parameter=path>\ngame.js\n</parameter>\n",
                b"<parameter=content>\nconst x = 1;\n",
                b"floatingTexts.splice(i, 1",
            ],
            # Call 2 (stream=True, edit truncated mid-edits array at 3 tokens)
            [
                b"<tool_call>\n<function=edit>\n<parameter=path>\ngame.js\n</parameter>\n",
                b'<parameter=edits>\n[{"oldText": "foo',
                b" // Spawn",
            ],
            # Call 3 (stream=False, write truncated at 2 tokens)
            [
                b"<tool_call>\n<function=write>\n<parameter=path>\ngame.js\n</parameter>\n",
                b"<parameter=content>\nconst a = 1;",
            ],
            # Call 4 (background job with suspend_on_tool_call=True, truncated at 2 tokens)
            [
                b"<tool_call>\n<function=write>\n<parameter=path>\ngame.js\n</parameter>\n",
                b"<parameter=content>\nconst a = 1;",
            ],
        ],
        emit_eos=False,
    )
    engine_trunc = RKLLMServerEngine(
        ServerConfig(
            model_path="/models/Qwen3.5-4B.rkllm",
            model_name="Qwen/Qwen3.5-4B",
            chat_template="chatml",
            jobs_dir=str(tmp_path / "trunc_jobs"),
            auto_prompt_cache=False,
        ),
        rkllm_lib=fake_trunc,
    )

    async def scenario_trunc(app):
        # 2a. Streaming write truncated at max_tokens=3 -> finish_reason="length"
        s1, _, b1 = await asgi_request(
            app,
            "POST",
            "/v1/chat/completions",
            json_body={
                "model": "Qwen/Qwen3.5-4B",
                "messages": [{"role": "user", "content": "Write game.js"}],
                "tools": tools,
                "max_tokens": 3,
                "stream": True,
            },
        )
        assert s1 == 200
        evs1 = [
            json.loads(line[6:])
            for line in b1.decode("utf-8").splitlines()
            if line.startswith("data: ") and line != "data: [DONE]"
        ]
        assert evs1[-1]["choices"][0]["finish_reason"] == "length"
        assembled1 = "".join(
            tc["function"].get("arguments", "")
            for ev in evs1
            if ev["choices"]
            for tc in ev["choices"][0]["delta"].get("tool_calls", [])
        )
        # Must NOT have been synthetically closed into valid JSON
        with pytest.raises(json.JSONDecodeError):
            json.loads(assembled1)

        # 2b. Streaming edit truncated mid-array at max_tokens=3 -> finish_reason="length"
        s2, _, b2 = await asgi_request(
            app,
            "POST",
            "/v1/chat/completions",
            json_body={
                "model": "Qwen/Qwen3.5-4B",
                "messages": [{"role": "user", "content": "Edit game.js"}],
                "tools": tools,
                "max_tokens": 3,
                "stream": True,
            },
        )
        assert s2 == 200
        evs2 = [
            json.loads(line[6:])
            for line in b2.decode("utf-8").splitlines()
            if line.startswith("data: ") and line != "data: [DONE]"
        ]
        assert evs2[-1]["choices"][0]["finish_reason"] == "length"

        # 2c. Non-streaming write truncated at max_tokens=2 -> finish_reason="length", no tool_calls
        s3, _, b3 = await asgi_request(
            app,
            "POST",
            "/v1/chat/completions",
            json_body={
                "model": "Qwen/Qwen3.5-4B",
                "messages": [{"role": "user", "content": "Write game.js"}],
                "tools": tools,
                "max_tokens": 2,
                "stream": False,
            },
        )
        assert s3 == 200
        data3 = json.loads(b3)
        assert data3["choices"][0]["finish_reason"] == "length"
        assert "tool_calls" not in data3["choices"][0]["message"]

        # 2d. Background chat job with suspend_on_tool_call=True completes with "length"
        s4, _, b4 = await asgi_request(
            app,
            "POST",
            "/v1/chat/jobs",
            json_body={
                "model": "Qwen/Qwen3.5-4B",
                "messages": [{"role": "user", "content": "Write game.js"}],
                "tools": tools,
                "max_tokens": 2,
                "suspend_on_tool_call": True,
                "client_request_id": "trunc-job-1",
            },
        )
        assert s4 == 202
        job_id = json.loads(b4)["job_id"]
        deadline = time.monotonic() + 3.0
        j_state = None
        while time.monotonic() < deadline:
            _, _, bj = await asgi_request(app, "GET", f"/v1/chat/jobs/{job_id}")
            j_state = json.loads(bj)
            if j_state["status"] in ("completed", "awaiting_client_tool", "failed"):
                break
            await asyncio.sleep(0.02)
        assert j_state is not None
        assert j_state["status"] == "completed"
        assert j_state["finish_reason"] == "length"
        assert j_state["tool_calls"] == []

    run_with_engine(engine_trunc, scenario_trunc)

    # 3. Natural EOS (emit_eos=True) with omitted closing </tool_call> still recovers as tool_calls
    fake_eos = MockStreamingRKLLMLib(
        responses=[
            [
                b"<tool_call>\n<function=write>\n<parameter=path>\nok.js\n</parameter>\n",
                b"<parameter=content>\nconst ok = true;\n</parameter>",
            ]
        ],
        emit_eos=True,
    )
    engine_eos = RKLLMServerEngine(
        ServerConfig(
            model_path="/models/Qwen3.5-4B.rkllm",
            model_name="Qwen/Qwen3.5-4B",
            chat_template="chatml",
            auto_prompt_cache=False,
        ),
        rkllm_lib=fake_eos,
    )

    async def scenario_eos(app):
        s, _, b = await asgi_request(
            app,
            "POST",
            "/v1/chat/completions",
            json_body={
                "model": "Qwen/Qwen3.5-4B",
                "messages": [{"role": "user", "content": "Write ok.js"}],
                "tools": tools,
                "max_tokens": 100,
                "stream": True,
            },
        )
        assert s == 200
        evs = [
            json.loads(line[6:])
            for line in b.decode("utf-8").splitlines()
            if line.startswith("data: ") and line != "data: [DONE]"
        ]
        assert evs[-1]["choices"][0]["finish_reason"] == "tool_calls"
        assembled = "".join(
            tc["function"].get("arguments", "")
            for ev in evs
            if ev["choices"]
            for tc in ev["choices"][0]["delta"].get("tool_calls", [])
        )
        assert json.loads(assembled) == {"path": "ok.js", "content": "const ok = true;"}

    run_with_engine(engine_eos, scenario_eos)


def test_chat_job_auto_progresses_server_tools_until_user_or_browser_tool(tmp_path):
    class _FakeToolResult:
        def __init__(self, payload: dict[str, Any]):
            self._payload = payload

        def to_dict(self) -> dict[str, Any]:
            return dict(self._payload)

    search_calls: list[str] = []
    fetch_calls: list[str] = []

    def fake_search(query: str, **kwargs):
        search_calls.append(query)
        return _FakeToolResult(
            {
                "wrapped_content": f"<untrusted_web_search>Result for {query}: https://example.com/a</untrusted_web_search>",
                "backend": "ddg",
            }
        )

    def fake_fetch(url: str, **kwargs):
        fetch_calls.append(url)
        return _FakeToolResult(
            {
                "wrapped_content": f'<untrusted_web_content url="{url}">Page body</untrusted_web_content>',
                "rendered_with": "http",
            }
        )

    tools = [
        {
            "type": "function",
            "function": {"name": "web_search", "parameters": {"type": "object"}},
        },
        {
            "type": "function",
            "function": {"name": "web_fetch", "parameters": {"type": "object"}},
        },
        {
            "type": "function",
            "function": {"name": "run_python", "parameters": {"type": "object"}},
        },
    ]

    # 1. Server auto-progresses web_search -> web_fetch -> final answer (user input required)
    fake_auto = MockStreamingRKLLMLib(
        responses=[
            [
                b"<tool_call>\n<function=web_search>\n<parameter=query>rk3588</parameter>\n</function>\n</tool_call>"
            ],
            [
                b"<tool_call>\n<function=web_fetch>\n<parameter=url>https://example.com/a</parameter>\n</function>\n</tool_call>"
            ],
            [b"Here is the summary."],
        ]
    )
    cfg = ServerConfig(
        model_path="/models/Qwen3.5-4B.rkllm",
        model_name="Qwen/Qwen3.5-4B",
        chat_template="chatml",
        jobs_dir=str(tmp_path / "jobs1"),
        enable_web_search=True,
        enable_web_fetch=True,
        auto_prompt_cache=False,
    )
    engine = RKLLMServerEngine(cfg, rkllm_lib=fake_auto)

    async def scenario_auto(app):
        s_unauth, _, _ = await asgi_request(
            app,
            "POST",
            "/v1/chat/jobs",
            json_body={
                "model": "Qwen/Qwen3.5-4B",
                "messages": [{"role": "user", "content": "Tell me about rk3588"}],
                "tools": tools,
                "server_auto_tools": True,
                "confirm_web_tools": False,
                "client_request_id": "auto-prog-unauth",
            },
        )
        assert s_unauth == 401

        s, _, b = await asgi_request(
            app,
            "POST",
            "/v1/chat/jobs",
            headers={"X-RKLLM-Harness-Token": app.state.harness_token},
            json_body={
                "model": "Qwen/Qwen3.5-4B",
                "messages": [{"role": "user", "content": "Tell me about rk3588"}],
                "tools": tools,
                "server_auto_tools": True,
                "confirm_web_tools": False,
                "client_request_id": "auto-prog-1",
            },
        )
        assert s == 202
        job_id = json.loads(b)["job_id"]
        deadline = time.monotonic() + 3.0
        state = None
        while time.monotonic() < deadline:
            _, _, bj = await asgi_request(app, "GET", f"/v1/chat/jobs/{job_id}")
            state = json.loads(bj)
            if state["status"] == "completed":
                break
            await asyncio.sleep(0.02)
        assert state is not None
        assert state["status"] == "completed"
        assert state["finish_reason"] == "stop"
        assert state["content"] == "Here is the summary."
        assert len(state["turns"]) == 2
        assert state["turns"][0]["tool_results"][0]["name"] == "web_search"
        assert state["turns"][1]["tool_results"][0]["name"] == "web_fetch"
        assert search_calls == ["rk3588"]
        assert fetch_calls == ["https://example.com/a"]

    async def run_with_fakes(eng, fn):
        app = create_app(eng, web_fetcher=fake_fetch, web_searcher=fake_search)
        async with app.router.lifespan_context(app):
            await fn(app)

    asyncio.run(run_with_fakes(engine, scenario_auto))

    # 2. Server auto-progresses web_search, then stops when in-browser run_python is called
    fake_browser_stop = MockStreamingRKLLMLib(
        responses=[
            [
                b"<tool_call>\n<function=web_search>\n<parameter=query>pi</parameter>\n</function>\n</tool_call>"
            ],
            [
                b"<tool_call>\n<function=run_python>\n<parameter=code>print(3.14)</parameter>\n</function>\n</tool_call>"
            ],
        ]
    )
    engine2 = RKLLMServerEngine(
        ServerConfig(
            model_path="/models/Qwen3.5-4B.rkllm",
            model_name="Qwen/Qwen3.5-4B",
            chat_template="chatml",
            jobs_dir=str(tmp_path / "jobs2"),
            enable_web_search=True,
            enable_web_fetch=True,
            auto_prompt_cache=False,
        ),
        rkllm_lib=fake_browser_stop,
    )

    async def scenario_browser_stop(app):
        s, _, b = await asgi_request(
            app,
            "POST",
            "/v1/chat/jobs",
            headers={"X-RKLLM-Harness-Token": app.state.harness_token},
            json_body={
                "model": "Qwen/Qwen3.5-4B",
                "messages": [{"role": "user", "content": "Search pi and run python"}],
                "tools": tools,
                "server_auto_tools": True,
                "confirm_web_tools": False,
                "client_request_id": "auto-prog-2",
            },
        )
        assert s == 202
        job_id = json.loads(b)["job_id"]
        deadline = time.monotonic() + 3.0
        state = None
        while time.monotonic() < deadline:
            _, _, bj = await asgi_request(app, "GET", f"/v1/chat/jobs/{job_id}")
            state = json.loads(bj)
            if state["status"] == "completed":
                break
            await asyncio.sleep(0.02)
        assert state is not None
        assert state["status"] == "completed"
        assert state["finish_reason"] == "tool_calls"
        assert len(state["turns"]) == 1
        assert state["turns"][0]["tool_results"][0]["name"] == "web_search"
        assert len(state["tool_calls"]) == 1
        assert state["tool_calls"][0]["function"]["name"] == "run_python"

    asyncio.run(run_with_fakes(engine2, scenario_browser_stop))

    # 3. Server stops immediately when confirm_web_tools=True (user input required)
    search_calls.clear()
    fake_confirm = MockStreamingRKLLMLib(
        responses=[
            [
                b"<tool_call>\n<function=web_search>\n<parameter=query>blocked</parameter>\n</function>\n</tool_call>"
            ],
        ]
    )
    engine3 = RKLLMServerEngine(
        ServerConfig(
            model_path="/models/Qwen3.5-4B.rkllm",
            model_name="Qwen/Qwen3.5-4B",
            chat_template="chatml",
            jobs_dir=str(tmp_path / "jobs3"),
            enable_web_search=True,
            enable_web_fetch=True,
            auto_prompt_cache=False,
        ),
        rkllm_lib=fake_confirm,
    )

    async def scenario_confirm_stop(app):
        s, _, b = await asgi_request(
            app,
            "POST",
            "/v1/chat/jobs",
            headers={"X-RKLLM-Harness-Token": app.state.harness_token},
            json_body={
                "model": "Qwen/Qwen3.5-4B",
                "messages": [{"role": "user", "content": "Search blocked"}],
                "tools": tools,
                "server_auto_tools": True,
                "confirm_web_tools": True,
                "client_request_id": "auto-prog-3",
            },
        )
        assert s == 202
        job_id = json.loads(b)["job_id"]
        deadline = time.monotonic() + 3.0
        state = None
        while time.monotonic() < deadline:
            _, _, bj = await asgi_request(app, "GET", f"/v1/chat/jobs/{job_id}")
            state = json.loads(bj)
            if state["status"] == "completed":
                break
            await asyncio.sleep(0.02)
        assert state is not None
        assert state["status"] == "completed"
        assert state["finish_reason"] == "tool_calls"
        assert state["turns"] == []
        assert state["tool_calls"][0]["function"]["name"] == "web_search"
        assert search_calls == []

    asyncio.run(run_with_fakes(engine3, scenario_confirm_stop))


def test_chat_job_max_tool_rounds_runs_final_synthesis_and_thinking_cap(tmp_path):
    class _FakeToolResult:
        def __init__(self, payload: dict[str, Any]):
            self._payload = payload

        def to_dict(self) -> dict[str, Any]:
            return dict(self._payload)

    def fake_search(query: str, **kwargs):
        return _FakeToolResult(
            {
                "wrapped_content": f"<untrusted_web_search>Result for {query}</untrusted_web_search>",
                "backend": "ddg",
            }
        )

    tools = [
        {
            "type": "function",
            "function": {"name": "web_search", "parameters": {"type": "object"}},
        },
    ]

    # 1. Hitting max_tool_rounds=1 executes 1 tool round then runs 1 synthesis pass with tools=None
    fake_synth = MockStreamingRKLLMLib(
        responses=[
            [
                b"<tool_call>\n<function=web_search>\n<parameter=query>rkllm</parameter>\n</function>\n</tool_call>"
            ],
            [b"Final synthesized answer based on search."],
        ]
    )
    cfg = ServerConfig(
        model_path="/models/Qwen3.5-4B.rkllm",
        model_name="Qwen/Qwen3.5-4B",
        chat_template="chatml",
        jobs_dir=str(tmp_path / "jobs_synth"),
        enable_web_search=True,
        auto_prompt_cache=False,
    )
    engine = RKLLMServerEngine(cfg, rkllm_lib=fake_synth)

    async def scenario_synth(app):
        s, _, b = await asgi_request(
            app,
            "POST",
            "/v1/chat/jobs",
            headers={"X-RKLLM-Harness-Token": app.state.harness_token},
            json_body={
                "model": "Qwen/Qwen3.5-4B",
                "messages": [{"role": "user", "content": "Find rkllm info"}],
                "tools": tools,
                "server_auto_tools": True,
                "confirm_web_tools": False,
                "max_tool_rounds": 1,
                "client_request_id": "synth-1",
            },
        )
        assert s == 202
        job_id = json.loads(b)["job_id"]
        deadline = time.monotonic() + 3.0
        state = None
        while time.monotonic() < deadline:
            _, _, bj = await asgi_request(app, "GET", f"/v1/chat/jobs/{job_id}")
            state = json.loads(bj)
            if state["status"] == "completed":
                break
            await asyncio.sleep(0.02)
        assert state is not None
        assert state["status"] == "completed"
        assert state["finish_reason"] == "stop"
        assert state["content"] == "Final synthesized answer based on search."
        assert len(state["turns"]) == 1
        assert "<tools>" in fake_synth.runs[1]["prompt"]
        assert state["turns"][0]["tool_results"][0]["elapsed_ms"] >= 0
        assert "timings" in state["usage"]
        assert "queue_ms" in state["usage"]["timings"]
        assert "prefill_ms" in state["usage"]["timings"]
        assert "decode_ms" in state["usage"]["timings"]

    async def run_with_fakes(eng, fn):
        app = create_app(eng, web_searcher=fake_search)
        async with app.router.lifespan_context(app):
            await fn(app)

    asyncio.run(run_with_fakes(engine, scenario_synth))

    # 2. max_thinking_tokens caps phase 1 thinking and continues into phase 2 answer
    long_thought = b"<think>\n" + (b"reasoning step about the problem " * 12)
    fake_cap = MockStreamingRKLLMLib(
        responses=[
            [long_thought],
            [b"Capped final answer."],
        ]
    )
    cfg2 = ServerConfig(
        model_path="/models/Qwen3.5-4B.rkllm",
        model_name="Qwen/Qwen3.5-4B",
        chat_template="chatml",
        jobs_dir=str(tmp_path / "jobs_think_cap"),
        auto_prompt_cache=False,
    )
    engine2 = RKLLMServerEngine(cfg2, rkllm_lib=fake_cap)

    async def scenario_think_cap(app):
        s, _, b = await asgi_request(
            app,
            "POST",
            "/v1/chat/jobs",
            json_body={
                "model": "Qwen/Qwen3.5-4B",
                "messages": [{"role": "user", "content": "Think briefly and answer"}],
                "enable_thinking": True,
                "max_thinking_tokens": 32,
                "client_request_id": "think-cap-1",
            },
        )
        assert s == 202
        job_id = json.loads(b)["job_id"]
        deadline = time.monotonic() + 3.0
        state = None
        while time.monotonic() < deadline:
            _, _, bj = await asgi_request(app, "GET", f"/v1/chat/jobs/{job_id}")
            state = json.loads(bj)
            if state["status"] == "completed":
                break
            await asyncio.sleep(0.02)
        assert state is not None
        assert state["status"] == "completed"
        assert state["content"] == "Capped final answer."
        assert "reasoning step" in state["reasoning_content"]
        assert len(fake_cap.runs) == 2

    asyncio.run(run_with_fakes(engine2, scenario_think_cap))


def test_sticky_slot_affinity_and_llm_url_sanitization(tmp_path):
    from rkllm.server import _sanitize_llm_tool_url

    assert (
        _sanitize_llm_tool_url("https://junalahdot.fi/ turku")
        == "https://junalahdot.fi/turku"
    )
    assert (
        _sanitize_llm_tool_url("  https://junajuoksu.fi/asema/Turku satama  ")
        == "https://junajuoksu.fi/asema/Turku satama"
    )

    cfg = ServerConfig(
        model_path="/models/Qwen3.5-4B.rkllm",
        model_name="Qwen/Qwen3.5-4B",
        chat_template="chatml",
        auto_prompt_cache=False,
    )
    engine = RKLLMServerEngine(cfg, rkllm_lib=MockStreamingRKLLMLib())

    async def scenario():
        order: list[str] = []
        gate = asyncio.Event()

        async def holder():
            async with engine.acquire_slot(kind="chat", waiter_id="holder"):
                order.append("holder_start")
                await gate.wait()
                order.append("holder_end")

        async def normal_w(label: str):
            async with engine.acquire_slot(kind="chat", waiter_id=label):
                order.append(label)

        async def priority_w(label: str):
            async with engine.acquire_slot(kind="chat", waiter_id=label, priority=True):
                order.append(label)

        t_holder = asyncio.create_task(holder())
        await asyncio.sleep(0.01)
        t_n1 = asyncio.create_task(normal_w("normal_1"))
        await asyncio.sleep(0.005)
        t_n2 = asyncio.create_task(normal_w("normal_2"))
        await asyncio.sleep(0.005)
        t_p1 = asyncio.create_task(priority_w("priority_1"))
        await asyncio.sleep(0.01)
        gate.set()
        await asyncio.gather(t_holder, t_n1, t_n2, t_p1)
        assert order == [
            "holder_start",
            "holder_end",
            "priority_1",
            "normal_1",
            "normal_2",
        ]

    asyncio.run(scenario())
