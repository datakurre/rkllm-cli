from pathlib import Path
from rkllm.cli import build_prompt_cache_file
from rkllm.cli import cli
from rkllm.prompt_cache import common_prefix_len
from rkllm.prompt_cache import compute_model_cache_key
from rkllm.prompt_cache import normalize_reusable_prefix
from rkllm.prompt_cache import PromptCacheManager
from rkllm.server import create_app
from rkllm.server import RKLLMServerEngine
from rkllm.server import ServerConfig
from rkllm.types import LLMCallState
from rkllm.types import RKLLMInputType
from rkllm.types import RKLLMParam
from rkllm.types import RKLLMPerfStat
from rkllm.types import RKLLMResult
from test_server import asgi_request
from test_server import MockStreamingRKLLMLib
from test_server import run_with_engine
from typer.testing import CliRunner
import ctypes
import json
import pytest


class PromptCacheMockRKLLMLib(MockStreamingRKLLMLib):
    """Mock librkllmrt.so that writes fake cache files and simulates prefix cache token savings."""

    def __init__(
        self,
        responses: list[list[bytes]] | None = None,
        *,
        prefill_tokens_seq: list[int] | None = None,
        kv_size_seq: list[int] | None = None,
        cache_file_bytes: bytes = b"RKLLM-CACHE-V2-PAYLOAD",
        fail_load_cache: bool = False,
    ):
        super().__init__(responses=responses)
        self.prefill_tokens_seq = list(prefill_tokens_seq or [20])
        self.kv_size_seq = list(kv_size_seq or [25])
        self.cache_file_bytes = cache_file_bytes
        self.fail_load_cache = fail_load_cache
        self.saved_cache_paths: list[str] = []
        self.released_caches = 0
        self._kv_idx = 0
        self.rkllm_release_prompt_cache = self._wrap(self._release_prompt_cache)

    @staticmethod
    def _wrap(fn):
        class _S:
            def __init__(self, impl):
                self._impl = impl
                self.argtypes = None
                self.restype = None

            def __call__(self, *args):
                return self._impl(*args)

        return _S(fn)

    def _release_prompt_cache(self, handle):
        self.released_caches += 1
        return 0

    def _load_prompt_cache(self, handle, path):
        self.loaded_caches.append(path)
        if self.fail_load_cache:
            return -1
        return 0

    def _get_kv_cache_size(self, handle, sizes_array):
        idx = min(self._kv_idx, len(self.kv_size_seq) - 1)
        sizes_array[0] = self.kv_size_seq[idx]
        self._kv_idx += 1
        return 0

    def _run(self, handle, inp_ptr, infer_ptr, userdata):
        infer = infer_ptr._obj
        ckpt_info = None
        if bool(infer.save_checkpoint):
            cp = infer.save_checkpoint.contents
            ckpt_info = {
                "start_pos": cp.checkpoint_start_pos,
                "interval": cp.checkpoint_interval,
                "max_count": cp.max_checkpoint_count,
                "tail_overwrite": cp.checkpoint_tail_overwrite,
            }
        save_path: str | None = None
        if bool(infer.prompt_cache_params):
            pc = infer.prompt_cache_params.contents
            if pc.save_prompt_cache and pc.prompt_cache_path:
                save_path = pc.prompt_cache_path.decode("utf-8")
                self.saved_cache_paths.append(save_path)

        idx = self._call_index
        pf_tok = (
            self.prefill_tokens_seq[idx]
            if idx < len(self.prefill_tokens_seq)
            else self.prefill_tokens_seq[-1]
        )

        # Call parent run logic but inject custom prefill_tokens and cache file writing
        self._abort_flag.clear()
        with self._state_lock:
            self._active += 1
            self.max_concurrent_runs = max(self.max_concurrent_runs, self._active)
            call_idx = self._call_index
            self._call_index += 1
            chunks = (
                self.responses[call_idx]
                if call_idx < len(self.responses)
                else self.responses[-1]
            )

        inp = inp_ptr._obj
        record = {
            "role": inp.role,
            "enable_thinking": inp.enable_thinking,
            "input_type": inp.input_type,
            "keep_history": infer.keep_history,
            "max_new_tokens": infer.max_new_tokens,
            "has_checkpoint": bool(infer.save_checkpoint),
            "checkpoint": ckpt_info,
            "save_prompt_cache_path": save_path,
        }
        if inp.input_type == RKLLMInputType.RKLLM_INPUT_PROMPT:
            record["prompt"] = inp.prompt_input.decode("utf-8")
        self.runs.append(record)

        cb = self.init_callback.result_callback
        try:
            if self.error_on_run:
                cb(ctypes.POINTER(RKLLMResult)(), None, LLMCallState.RKLLM_RUN_ERROR)
                return -1

            if save_path and self.cache_file_bytes:
                Path(save_path).write_bytes(self.cache_file_bytes)

            emitted = 0
            for token_idx, raw_bytes in enumerate(chunks, start=1):
                res = RKLLMResult(text=raw_bytes, token_id=token_idx)
                cb(ctypes.pointer(res), None, LLMCallState.RKLLM_RUN_NORMAL)
                emitted += 1

            eos_res = RKLLMResult(text=b"", token_id=999)
            cb(ctypes.pointer(eos_res), None, LLMCallState.RKLLM_RUN_NORMAL)

            fin_res = RKLLMResult(
                perf=RKLLMPerfStat(
                    prefill_time_ms=100.0,
                    prefill_tokens=pf_tok,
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


def test_prefix_helpers():
    assert (
        normalize_reusable_prefix("<|im_start|>assistant\n<think>\n\n</think>\n\n")
        == "<|im_start|>assistant\n"
    )
    assert (
        normalize_reusable_prefix("<|im_start|>assistant\n<think>\n")
        == "<|im_start|>assistant\n"
    )
    assert normalize_reusable_prefix("plain prompt") == "plain prompt"
    assert common_prefix_len("abcdef", "abcxyz") == 3
    assert common_prefix_len("abc", "abc") == 3
    assert common_prefix_len("", "abc") == 0
    assert common_prefix_len("xyz", "abc") == 0


def test_prompt_cache_manager_matching_quota_and_persistence(tmp_path):
    cache_dir = tmp_path / "pcache"
    mgr = PromptCacheManager(
        cache_dir=cache_dir,
        max_cache_bytes=100,
        min_chars=20,
        min_delta_chars=20,
    )
    model_key = compute_model_cache_key(
        model_path="/models/qwen35.rkllm",
        model_name="Qwen/Qwen3.5-9B",
        chat_template="chatml",
        max_context_len=16384,
    )
    other_key = compute_model_cache_key(
        model_path="/models/gemma4.rkllm",
        model_name="google/gemma-4-12B-it",
        chat_template="gemma4",
        max_context_len=8192,
    )

    # Commit pinned system prefix (40 bytes)
    t1 = mgr.make_temp_save_path()
    assert t1 is not None
    t1.write_bytes(b"A" * 40)
    sys_prefix = "<|im_start|>system\nYou are a helpful coding assistant.<|im_end|>\n"
    e1 = mgr.commit_saved_file(
        t1,
        model_key=model_key,
        model_name="Qwen/Qwen3.5-9B",
        chat_template="chatml",
        max_context_len=16384,
        prompt=sys_prefix,
        label="coding-sys",
        pinned=True,
        prompt_tokens=128,
    )
    assert e1 is not None
    assert not t1.exists()
    assert (cache_dir / e1.file_name).is_file()

    # Commit auto conversation turn 1 with prompt_cache_key (40 bytes -> total 80 <= 100)
    t2 = mgr.make_temp_save_path()
    assert t2 is not None
    t2.write_bytes(b"B" * 40)
    turn1 = (
        sys_prefix
        + "<|im_start|>user\nInspect main.py<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n"
    )
    e2 = mgr.commit_saved_file(
        t2,
        model_key=model_key,
        model_name="Qwen/Qwen3.5-9B",
        chat_template="chatml",
        max_context_len=16384,
        prompt=turn1,
        prompt_cache_key="conv-1",
        pinned=False,
        prompt_tokens=256,
    )
    assert e2 is not None

    # Turn 2 starts with normalized turn 1 (without <think>\n\n</think>\n\n) -> matches e2 (longest!)
    turn2 = (
        sys_prefix
        + "<|im_start|>user\nInspect main.py<|im_end|>\n"
        + "<|im_start|>assistant\nLooks good.<|im_end|>\n"
        + "<|im_start|>user\nNow add tests.<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n"
    )
    match = mgr.find_best_match(
        model_key=model_key, prompt=turn2, prompt_cache_key="conv-1"
    )
    assert match is not None
    assert match.entry.cache_id == e2.cache_id

    # A brand new conversation with the same system prefix matches e1 (exact prefix)
    other_conv = sys_prefix + "<|im_start|>user\nDifferent question<|im_end|>\n"
    match_sys = mgr.find_best_match(model_key=model_key, prompt=other_conv)
    assert match_sys is not None
    assert match_sys.entry.cache_id == e1.cache_id

    # Model key isolation: different model never matches
    assert mgr.find_best_match(model_key=other_key, prompt=turn2) is None

    # Committing turn 2 for same prompt_cache_key supersedes older auto entry e2!
    t3 = mgr.make_temp_save_path()
    assert t3 is not None
    t3.write_bytes(b"C" * 50)
    e3 = mgr.commit_saved_file(
        t3,
        model_key=model_key,
        model_name="Qwen/Qwen3.5-9B",
        chat_template="chatml",
        max_context_len=16384,
        prompt=turn2,
        prompt_cache_key="conv-1",
        pinned=False,
    )
    assert e3 is not None
    assert mgr.get(e2.cache_id) is None
    assert not (cache_dir / e2.file_name).exists()

    # Quota enforcement: adding 50 bytes pushes total (40 pinned + 50 e3 + 50 e4 = 140 > 100)
    # Must evict unpinned e3, preserving pinned e1 and newly saved e4!
    t4 = mgr.make_temp_save_path()
    assert t4 is not None
    t4.write_bytes(b"D" * 50)
    e4 = mgr.commit_saved_file(
        t4,
        model_key=model_key,
        model_name="Qwen/Qwen3.5-9B",
        chat_template="chatml",
        max_context_len=16384,
        prompt=sys_prefix + "<|im_start|>user\nConversation two<|im_end|>\n",
        prompt_cache_key="conv-2",
        pinned=False,
    )
    assert e4 is not None
    assert mgr.get(e1.cache_id) is not None  # pinned preserved
    assert mgr.get(e3.cache_id) is None  # oldest unpinned evicted
    assert mgr.get(e4.cache_id) is not None
    assert mgr.stats_summary()["evictions"] == 1

    # Reload from disk index.json preserves entries and lookup by label/prefix
    reloaded = PromptCacheManager(cache_dir=cache_dir, max_cache_bytes=100)
    assert reloaded.get("coding-sys") is not None
    assert reloaded.get(e1.cache_id[:10]) is not None
    assert len(reloaded.list_entries()) == 2

    # clear(include_pinned=False) removes only auto entries
    assert reloaded.clear(include_pinned=False) == 1
    assert len(reloaded.list_entries()) == 1
    assert reloaded.clear(include_pinned=True) == 1
    assert len(reloaded.list_entries()) == 0


def test_server_auto_disk_cache_in_memory_reuse_and_openai_cached_tokens(tmp_path):
    cache_dir = tmp_path / "disk_cache"
    # Simulate 4 runs:
    # 1) Turn 1 (cold): prefill=200, kv=202 (2 tokens gen -> prompt=200, cached=0)
    # 2) Turn 2 (immediately after -> in-memory hit!): prefill=40, kv=242 (prompt=240, cached=200)
    # 3) Interleaved short title-gen (miss, clobbers RAM): prefill=30, kv=31 (prompt=30, cached=0)
    # 4) Turn 3 (RAM clobbered -> loads Turn 1/2 from disk!): prefill=50, kv=292 (prompt=290, cached=240)
    fake = PromptCacheMockRKLLMLib(
        responses=[[b"A1 ", b"end"], [b"A2 ", b"end"], [b"Title"], [b"A3 ", b"end"]],
        prefill_tokens_seq=[200, 40, 30, 50],
        kv_size_seq=[202, 242, 31, 292],
        cache_file_bytes=b"CACHE-BIN-DATA" * 8,
    )
    cfg = ServerConfig(
        model_path="/models/gemma-4-12B-it.rkllm",
        model_name="google/gemma-4-12B-it",
        prefix_cache=True,
        checkpoint=False,
        auto_prompt_cache=True,
        prompt_cache_dir=str(cache_dir),
        prompt_cache_min_chars=80,
    )
    engine = RKLLMServerEngine(
        cfg,
        rkllm_lib=fake,
        prompt_cache_manager=PromptCacheManager(
            cache_dir=cache_dir,
            min_chars=80,
            min_delta_chars=40,
        ),
    )

    sys_msg = {
        "role": "system",
        "content": "You are an expert RK3588 coding assistant with detailed guidelines and tools.",
    }
    u1 = {"role": "user", "content": "Explain the NPU architecture in detail."}
    a1 = {"role": "assistant", "content": "A1 end"}
    u2 = {
        "role": "user",
        "content": "Now explain how linear attention checkpoints work in RKLLM v2.0.0.",
    }
    a2 = {"role": "assistant", "content": "A2 end"}
    u3 = {"role": "user", "content": "Summarize both points concisely."}

    async def scenario(app):
        # Turn 1: cold prefill, saves inline to disk cache
        s1, _, b1 = await asgi_request(
            app,
            "POST",
            "/v1/chat/completions",
            json_body={
                "model": "google/gemma-4-12B-it",
                "messages": [sys_msg, u1],
                "prompt_cache_key": "pi-session-1",
            },
        )
        assert s1 == 200
        d1 = json.loads(b1)
        assert d1["usage"]["prompt_tokens"] == 200
        assert d1["usage"]["prompt_tokens_details"]["cached_tokens"] == 0
        assert fake.runs[0]["save_prompt_cache_path"] is not None
        assert fake.runs[0]["has_checkpoint"] is False
        assert len(fake.loaded_caches) == 0

        # Turn 2: immediately follows Turn 1 -> uses in-memory prefix (NO disk load!),
        # and grows by > min_delta_chars so saves updated snapshot replacing Turn 1's snapshot
        s2, _, b2 = await asgi_request(
            app,
            "POST",
            "/v1/chat/completions",
            json_body={
                "model": "google/gemma-4-12B-it",
                "messages": [sys_msg, u1, a1, u2],
                "prompt_cache_key": "pi-session-1",
                "stream": True,
                "stream_options": {"include_usage": True},
            },
        )
        assert s2 == 200
        sse_lines = [
            line[len("data: ") :]
            for line in b2.decode("utf-8").splitlines()
            if line.startswith("data: ") and line != "data: [DONE]"
        ]
        usage_ev = json.loads(sse_lines[-1])
        assert usage_ev["usage"]["prompt_tokens"] == 240
        assert usage_ev["usage"]["prompt_tokens_details"]["cached_tokens"] == 200
        assert len(fake.loaded_caches) == 0  # served from RAM, no disk load!
        assert len(engine.prompt_cache_manager.list_entries()) == 1

        # Request 3: short interleaved title-gen request clobbers RAM, does not save (< min_chars)
        s3, _, _ = await asgi_request(
            app,
            "POST",
            "/v1/chat/completions",
            json_body={
                "model": "google/gemma-4-12B-it",
                "messages": [{"role": "user", "content": "Title?"}],
            },
        )
        assert s3 == 200
        assert fake.runs[2]["save_prompt_cache_path"] is None

        # Turn 3: RAM was clobbered by Title?, so engine restores pi-session-1 from disk!
        s4, _, b4 = await asgi_request(
            app,
            "POST",
            "/v1/chat/completions",
            json_body={
                "model": "google/gemma-4-12B-it",
                "messages": [sys_msg, u1, a1, u2, a2, u3],
                "prompt_cache_key": "pi-session-1",
            },
        )
        assert s4 == 200
        d4 = json.loads(b4)
        assert d4["usage"]["prompt_tokens"] == 290
        assert d4["usage"]["prompt_tokens_details"]["cached_tokens"] == 240
        assert len(fake.loaded_caches) == 1

        # /health reports prefix_cache, prompt_cache summary, and cumulative cached_tokens
        sh, _, bh = await asgi_request(app, "GET", "/health")
        assert sh == 200
        h = json.loads(bh)
        assert h["prefix_cache"] is True
        assert h["prompt_cache"]["entries"] == 1
        assert h["prompt_cache"]["hits"] == 1
        assert h["stats"]["last"]["cached_tokens"] == 240
        assert h["stats"]["last"]["prompt_cache_hit"] == "disk"
        assert h["stats"]["totals"]["cached_tokens"] == 440
        assert h["stats"]["totals"]["cache_hits"] == 2

    run_with_engine(engine, scenario)
    # Prompt cache was loaded so release_prompt_cache must be called before rkllm_destroy
    assert fake.released_caches == 1
    assert fake.destroyed == 1


def test_server_checkpoint_skips_inline_auto_save_and_reloads_pinned_cache(tmp_path):
    cache_dir = tmp_path / "ckpt_cache"
    fake = PromptCacheMockRKLLMLib(
        responses=[[b"A1"], [b"A2"], [b"x"], [b"B1"], [b"B2"]],
        prefill_tokens_seq=[256, 32, 256, 24, 40],
        kv_size_seq=[257, 289, 257, 281, 297],
        cache_file_bytes=b"CKPT-BIN-DATA" * 8,
    )
    cfg = ServerConfig(
        model_path="/models/Qwen3.5-4B.rkllm",
        model_name="Qwen/Qwen3.5-4B",
        prefix_cache=True,
        checkpoint=True,
        checkpoint_start_pos=0,
        checkpoint_interval=128,
        checkpoint_max_count=4,
        checkpoint_tail_overwrite=True,
        auto_prompt_cache=True,
        prompt_cache_dir=str(cache_dir),
        prompt_cache_min_chars=40,
    )
    engine = RKLLMServerEngine(
        cfg,
        rkllm_lib=fake,
        prompt_cache_manager=PromptCacheManager(
            cache_dir=cache_dir,
            min_chars=40,
            min_delta_chars=40,
        ),
    )

    sys_msg = {
        "role": "system",
        "content": "You are a concise RK3588 coding assistant with tools.",
    }
    u1 = {"role": "user", "content": "Inspect the current workspace."}
    a1 = {"role": "assistant", "content": "A1"}
    u2 = {"role": "user", "content": "Now write hello.py and run it."}

    async def scenario(app):
        # /health reports inline auto_save=False when checkpointing is active
        sh, _, bh = await asgi_request(app, "GET", "/health")
        assert sh == 200
        h = json.loads(bh)
        assert h["checkpoint"] is True
        assert h["prompt_cache"]["auto_save"] is False

        # Turn 1 & Turn 2: inline save_prompt_cache_path is NOT passed so RKLLM
        # retains in-memory checkpoints cleanly across Turn 1 -> Turn 2
        s1, _, b1 = await asgi_request(
            app,
            "POST",
            "/v1/chat/completions",
            json_body={"model": "Qwen/Qwen3.5-4B", "messages": [sys_msg, u1]},
        )
        assert s1 == 200
        assert fake.runs[0]["checkpoint"] == {
            "start_pos": 0,
            "interval": 128,
            "max_count": 4,
            "tail_overwrite": True,
        }
        assert fake.runs[0]["save_prompt_cache_path"] is None
        assert len(engine.prompt_cache_manager.list_entries()) == 0

        s2, _, b2 = await asgi_request(
            app,
            "POST",
            "/v1/chat/completions",
            json_body={
                "model": "Qwen/Qwen3.5-4B",
                "messages": [sys_msg, u1, a1, u2],
            },
        )
        assert s2 == 200
        d2 = json.loads(b2)
        assert d2["usage"]["prompt_tokens_details"]["cached_tokens"] == 256
        assert fake.runs[1]["save_prompt_cache_path"] is None
        assert len(fake.loaded_caches) == 0

        # Explicit POST /v1/prompt_cache/save still saves a pinned cache AND
        # clears _last_in_memory_prompt so the immediately following chat request
        # loads the saved .bin file instead of assuming RAM checkpoints survived
        s_save, _, _ = await asgi_request(
            app,
            "POST",
            "/v1/prompt_cache/save",
            json_body={"system": sys_msg["content"], "label": "sys", "pinned": True},
        )
        assert s_save == 200

        s3, _, b3 = await asgi_request(
            app,
            "POST",
            "/v1/chat/completions",
            json_body={"model": "Qwen/Qwen3.5-4B", "messages": [sys_msg, u1]},
        )
        assert s3 == 200
        assert len(fake.loaded_caches) == 1
        assert json.loads(b3)["usage"]["prompt_tokens_details"]["cached_tokens"] == 256

        # Because loading from disk on a checkpointed model does not leave live
        # RAM checkpoints intact, the next matching turn also loads the pinned cache
        s4, _, b4 = await asgi_request(
            app,
            "POST",
            "/v1/chat/completions",
            json_body={
                "model": "Qwen/Qwen3.5-4B",
                "messages": [sys_msg, u1, {"role": "assistant", "content": "B1"}, u2],
            },
        )
        assert s4 == 200
        assert len(fake.loaded_caches) == 2
        assert json.loads(b4)["usage"]["prompt_tokens_details"]["cached_tokens"] == 256

    run_with_engine(engine, scenario)


def test_server_corrupt_disk_cache_falls_back_cleanly(tmp_path):
    cache_dir = tmp_path / "corrupt_cache"
    mgr = PromptCacheManager(cache_dir=cache_dir, min_chars=10, min_delta_chars=10)
    model_key = compute_model_cache_key(
        model_path="/models/qwen.rkllm",
        model_name="Qwen/Qwen3.5-4B",
        chat_template="chatml",
        max_context_len=8192,
    )
    tmp_f = mgr.make_temp_save_path()
    assert tmp_f is not None
    tmp_f.write_bytes(b"STALE-OLD-SDK-FORMAT")
    entry = mgr.commit_saved_file(
        tmp_f,
        model_key=model_key,
        model_name="Qwen/Qwen3.5-4B",
        chat_template="chatml",
        max_context_len=8192,
        prompt="<|im_start|>system\nSystem prompt.<|im_end|>\n",
        pinned=True,
    )
    assert entry is not None

    fake = PromptCacheMockRKLLMLib(responses=[[b"Still works!"]], fail_load_cache=True)
    cfg = ServerConfig(
        model_path="/models/qwen.rkllm",
        model_name="Qwen/Qwen3.5-4B",
        max_context_len=8192,
        auto_prompt_cache=False,
        prompt_cache_dir=str(cache_dir),
    )
    engine = RKLLMServerEngine(cfg, rkllm_lib=fake, prompt_cache_manager=mgr)

    async def scenario(app):
        status, _, body = await asgi_request(
            app,
            "POST",
            "/v1/chat/completions",
            json_body={
                "model": "Qwen/Qwen3.5-4B",
                "messages": [
                    {"role": "system", "content": "System prompt."},
                    {"role": "user", "content": "Hello"},
                ],
            },
        )
        assert status == 200
        assert json.loads(body)["choices"][0]["message"]["content"] == "Still works!"
        # Corrupt entry was evicted automatically
        assert mgr.get(entry.cache_id) is None
        assert fake.cleared_kv == [0]

    run_with_engine(engine, scenario)


def test_server_prompt_cache_http_endpoints_and_security(tmp_path):
    cache_dir = tmp_path / "api_cache"
    fake = PromptCacheMockRKLLMLib(
        responses=[[b"x"], [b"Hello from cached system!"]],
        prefill_tokens_seq=[512, 16],
        kv_size_seq=[513, 529],
        cache_file_bytes=b"PINNED-SYS-CACHE",
    )
    cfg = ServerConfig(
        model_path="/models/Qwen3.5-9B.rkllm",
        model_name="Qwen/Qwen3.5-9B",
        api_key="tok-cache",
        auto_prompt_cache=False,
        prompt_cache_dir=str(cache_dir),
    )
    engine = RKLLMServerEngine(cfg, rkllm_lib=fake)
    auth = {"Authorization": "Bearer tok-cache"}

    async def scenario(app):
        # Auth & same-origin checks
        s_unauth, _, _ = await asgi_request(app, "GET", "/v1/prompt_cache")
        assert s_unauth == 401
        s_xorig, _, _ = await asgi_request(
            app,
            "POST",
            "/v1/prompt_cache/save",
            headers={**auth, "Origin": "https://evil.example"},
            json_body={"system": "You are helpful."},
        )
        assert s_xorig == 403

        # Save a pinned system+tools prefix via POST /v1/prompt_cache/save
        tools = [
            {
                "type": "function",
                "function": {
                    "name": "read_file",
                    "parameters": {
                        "type": "object",
                        "properties": {"path": {"type": "string"}},
                    },
                },
            }
        ]
        s_save, _, b_save = await asgi_request(
            app,
            "POST",
            "/v1/prompt_cache/save",
            headers=auth,
            json_body={
                "system": "You are a Mind2 coding agent.",
                "tools": tools,
                "label": "mind2-agent",
                "pinned": True,
            },
        )
        assert s_save == 200
        saved = json.loads(b_save)
        assert saved["status"] == "saved"
        cid = saved["entry"]["cache_id"]
        assert saved["entry"]["label"] == "mind2-agent"
        assert saved["entry"]["pinned"] is True
        assert saved["prefill_tokens"] == 512

        # List shows the saved entry
        s_list, _, b_list = await asgi_request(
            app, "GET", "/v1/prompt_cache", headers=auth
        )
        assert s_list == 200
        listed = json.loads(b_list)
        assert len(listed["data"]) == 1
        assert listed["data"][0]["cache_id"] == cid

        # Clear in-memory KV cache (simulating restart or interleaved call),
        # then send a normal chat completion with matching system + tools -> disk hit!
        await engine.clear_kv_cache(keep_system_prompt=False)
        s_chat, _, b_chat = await asgi_request(
            app,
            "POST",
            "/v1/chat/completions",
            headers=auth,
            json_body={
                "model": "Qwen/Qwen3.5-9B",
                "messages": [
                    {"role": "system", "content": "You are a Mind2 coding agent."},
                    {"role": "user", "content": "Read pyproject.toml"},
                ],
                "tools": tools,
            },
        )
        assert s_chat == 200
        chat_data = json.loads(b_chat)
        assert chat_data["usage"]["prompt_tokens_details"]["cached_tokens"] == 512
        assert len(fake.loaded_caches) == 1

        # Clear unpinned preserves pinned entry; DELETE removes it
        s_clr, _, b_clr = await asgi_request(
            app, "POST", "/v1/prompt_cache/clear", headers=auth
        )
        assert s_clr == 200
        assert json.loads(b_clr)["removed"] == 0

        s_del, _, b_del = await asgi_request(
            app, "DELETE", f"/v1/prompt_cache/{cid}", headers=auth
        )
        assert s_del == 200
        assert json.loads(b_del)["status"] == "deleted"

        s_del404, _, _ = await asgi_request(
            app, "DELETE", f"/v1/prompt_cache/{cid}", headers=auth
        )
        assert s_del404 == 404

    run_with_engine(engine, scenario)


def test_cli_cache_commands_and_build_helper(tmp_path):
    cache_dir = tmp_path / "cli_cache"
    standalone_out = tmp_path / "standalone.bin"
    fake = PromptCacheMockRKLLMLib(
        responses=[[b"ok"]],
        prefill_tokens_seq=[384],
        kv_size_seq=[384],
        cache_file_bytes=b"STANDALONE-AND-MANAGED",
    )

    # 1. Build standalone .bin file
    res1 = build_prompt_cache_file(
        model_path="/models/Qwen3.5-9B.rkllm",
        model_name="Qwen/Qwen3.5-9B",
        system="You are a concise assistant.",
        output_path=str(standalone_out),
        rkllm_lib=fake,
    )
    assert res1["status"] == "saved"
    assert standalone_out.is_file()
    assert res1["prefill_tokens"] == 384

    # 2. Build managed cache entry
    res2 = build_prompt_cache_file(
        model_path="/models/Qwen3.5-9B.rkllm",
        model_name="Qwen/Qwen3.5-9B",
        system="You are a concise assistant.",
        cache_dir=str(cache_dir),
        label="default-sys",
        pinned=True,
        rkllm_lib=fake,
    )
    assert res2["status"] == "saved"
    cid = res2["entry"]["cache_id"]

    # 3. Exercise CLI commands (help, list, inspect, delete, clear)
    runner = CliRunner()
    assert runner.invoke(cli, ["cache", "--help"]).exit_code == 0
    assert runner.invoke(cli, ["cache", "save", "--help"]).exit_code == 0

    list_res = runner.invoke(
        cli, ["cache", "list", "--cache-dir", str(cache_dir), "--json"]
    )
    assert list_res.exit_code == 0
    listed = json.loads(list_res.output)
    assert len(listed["entries"]) == 1
    assert listed["entries"][0]["label"] == "default-sys"

    insp_res = runner.invoke(
        cli,
        ["cache", "inspect", "default-sys", "--cache-dir", str(cache_dir), "--json"],
    )
    assert insp_res.exit_code == 0
    assert json.loads(insp_res.output)["cache_id"] == cid

    insp_file = runner.invoke(cli, ["cache", "inspect", str(standalone_out), "--json"])
    assert insp_file.exit_code == 0
    assert json.loads(insp_file.output)["managed"] is False

    clr_res = runner.invoke(cli, ["cache", "clear", "--cache-dir", str(cache_dir)])
    assert clr_res.exit_code == 0
    assert "0 prompt cache entries" in clr_res.output  # pinned kept

    del_res = runner.invoke(
        cli, ["cache", "delete", cid[:12], "--cache-dir", str(cache_dir)]
    )
    assert del_res.exit_code == 0
    assert "Deleted prompt cache" in del_res.output
