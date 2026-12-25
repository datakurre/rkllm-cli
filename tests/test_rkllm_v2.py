from rkllm.cli import cli
from rkllm.cli import make_stream_callback
from rkllm.cli import parse_cpu_order
from rkllm.RKLLM import RKLLM
from rkllm.types import LLMCallState
from rkllm.types import RKLLMCallback
from rkllm.types import RKLLMCheckpointParam
from rkllm.types import RKLLMCrossAttnParam
from rkllm.types import RKLLMEmbedInput
from rkllm.types import RKLLMExtendParam
from rkllm.types import RKLLMInferMode
from rkllm.types import RKLLMInferParam
from rkllm.types import RKLLMInput
from rkllm.types import RKLLMInputType
from rkllm.types import RKLLMLoraAdapter
from rkllm.types import RKLLMLoraParam
from rkllm.types import RKLLMMultiModalInput
from rkllm.types import RKLLMParam
from rkllm.types import RKLLMPerfStat
from rkllm.types import RKLLMPromptCacheParam
from rkllm.types import RKLLMResult
from rkllm.types import RKLLMResultLastHiddenLayer
from rkllm.types import RKLLMResultLogits
from rkllm.types import RKLLMSamplingParam
from rkllm.types import RKLLMTokenInput
from typer.testing import CliRunner
import ctypes
import pytest
import typer


class _FnStub:
    def __init__(self, impl):
        self._impl = impl
        self.argtypes = None
        self.restype = None

    def __call__(self, *args):
        return self._impl(*args)


class FakeRKLLMLib:
    """In-memory stand-in for librkllmrt.so v2.0.0."""

    def __init__(self):
        self.init_param = None
        self.init_callback = None
        self.destroyed_handles = []
        self.runs = []
        self.cleared_kv = []
        self.chat_templates = []
        self.function_tools = []
        self.loaded_loras = []
        self.loaded_caches = []
        self.released_caches = 0
        self.aborted = 0
        self.running = 0
        self.kv_sizes = [42]

        self.rkllm_createDefaultParam = _FnStub(self._create_default_param)
        self.rkllm_init = _FnStub(self._init)
        self.rkllm_load_lora = _FnStub(self._load_lora)
        self.rkllm_load_prompt_cache = _FnStub(self._load_prompt_cache)
        self.rkllm_release_prompt_cache = _FnStub(self._release_prompt_cache)
        self.rkllm_destroy = _FnStub(self._destroy)
        self.rkllm_run = _FnStub(self._run)
        self.rkllm_run_async = _FnStub(self._run)
        self.rkllm_abort = _FnStub(self._abort)
        self.rkllm_is_running = _FnStub(self._is_running)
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
        p.extend_param.enabled_cpus_num = 4
        p.extend_param.enabled_cpus_mask = 0xF0
        p.extend_param.n_batch = 1
        return p

    def _init(self, handle_ptr, param_ptr, cb_ptr):
        handle_ptr._obj.value = 0x1234
        self.init_param = param_ptr._obj
        self.init_callback = cb_ptr._obj
        return 0

    def _load_lora(self, handle, lora_ptr):
        lora = lora_ptr._obj
        self.loaded_loras.append(
            (lora.lora_adapter_path, lora.lora_adapter_name, lora.scale)
        )
        return 0

    def _load_prompt_cache(self, handle, path):
        self.loaded_caches.append(path)
        return 0

    def _release_prompt_cache(self, handle):
        self.released_caches += 1
        return 0

    def _destroy(self, handle):
        self.destroyed_handles.append(handle)
        return 0

    def _run(self, handle, inp_ptr, infer_ptr, userdata):
        inp = inp_ptr._obj
        infer = infer_ptr._obj
        record = {
            "role": inp.role,
            "enable_thinking": inp.enable_thinking,
            "input_type": inp.input_type,
            "mode": infer.mode,
            "keep_history": infer.keep_history,
            "max_new_tokens": infer.max_new_tokens,
            "has_checkpoint": bool(infer.save_checkpoint),
        }
        if inp.input_type == RKLLMInputType.RKLLM_INPUT_PROMPT:
            record["prompt"] = inp.prompt_input
        elif inp.input_type == RKLLMInputType.RKLLM_INPUT_TOKEN:
            n = inp.token_input.n_tokens
            record["tokens"] = [inp.token_input.input_ids[i] for i in range(n)]
        self.runs.append(record)
        return 0

    def _abort(self, handle):
        self.aborted += 1
        return 0

    def _is_running(self, handle):
        return self.running

    def _clear_kv_cache(self, handle, keep_system_prompt, start_pos, end_pos):
        self.cleared_kv.append((keep_system_prompt, start_pos, end_pos))
        return 0

    def _get_kv_cache_size(self, handle, sizes_array):
        for i, val in enumerate(self.kv_sizes):
            sizes_array[i] = val
        return 0

    def _set_chat_template(self, handle, sys_p, prefix, postfix):
        self.chat_templates.append((sys_p, prefix, postfix))
        return 0

    def _set_function_tools(self, handle, sys_p, tools, resp):
        self.function_tools.append((sys_p, tools, resp))
        return 0


def test_rkllm_init_and_cpu_order():
    fake = FakeRKLLMLib()
    with RKLLM(
        "/models/qwen3.5-9b.rkllm",
        callback=lambda res, ud, state: 0,
        max_context_len=16384,
        max_new_tokens=2048,
        enabled_cpus_order=[4, 5, 6, 7],
        rkllm_lib=fake,
    ) as model:
        assert model.handle.value == 0x1234
        assert fake.init_param.model_path == b"/models/qwen3.5-9b.rkllm"
        assert fake.init_param.max_context_len == 16384
        assert fake.init_param.max_new_tokens == 2048
        assert fake.init_param.extend_param.enabled_cpus_num == 4
        assert fake.init_param.extend_param.enabled_cpus_mask == (
            (1 << 4) | (1 << 5) | (1 << 6) | (1 << 7)
        )
        assert list(fake.init_param.extend_param.enabled_cpus_order) == [
            4,
            5,
            6,
            7,
            0,
            0,
            0,
            0,
        ]
        assert bool(fake.init_callback.result_callback)

    # Exiting context releases handle once; repeated release is a no-op.
    assert len(fake.destroyed_handles) == 1
    assert fake.released_caches == 0
    model.release()
    assert len(fake.destroyed_handles) == 1

    # When a prompt cache was loaded, release() frees it before rkllm_destroy.
    fake2 = FakeRKLLMLib()
    with RKLLM(
        "/models/qwen3.5-9b.rkllm",
        prompt_cache_path="/tmp/test.bin",
        callback=lambda res, ud, state: 0,
        rkllm_lib=fake2,
    ):
        assert fake2.loaded_caches == [b"/tmp/test.bin"]
    assert fake2.released_caches == 1
    assert len(fake2.destroyed_handles) == 1


def test_rkllm_init_default_max_new_tokens_resolves_to_max_context_len():
    fake = FakeRKLLMLib()
    with RKLLM(
        "/models/qwen3.5-9b.rkllm",
        callback=lambda res, ud, state: 0,
        max_context_len=8192,
        max_new_tokens=-1,
        rkllm_lib=fake,
    ):
        assert fake.init_param.max_new_tokens == 8192


def test_rkllm_run_prompt_and_tokens():
    fake = FakeRKLLMLib()
    with RKLLM(
        "/models/qwen3.5-9b.rkllm",
        callback=lambda res, ud, state: 0,
        rkllm_lib=fake,
    ) as model:
        cp = RKLLMCheckpointParam(
            checkpoint_start_pos=0,
            checkpoint_interval=128,
            max_checkpoint_count=2,
            checkpoint_tail_overwrite=True,
        )
        model.run(
            "Hello world",
            enable_thinking=True,
            keep_history=False,
            checkpoint_params=cp,
        )
        model.run([101, 202, 303], keep_history=True)
        model.clear_kv_cache(keep_system_prompt=True)
        assert model.get_kv_cache_size() == [42]

    assert fake.runs[0] == {
        "role": b"user",
        "enable_thinking": True,
        "input_type": RKLLMInputType.RKLLM_INPUT_PROMPT,
        "mode": RKLLMInferMode.RKLLM_INFER_GENERATE,
        "keep_history": 0,
        "max_new_tokens": 0,
        "has_checkpoint": True,
        "prompt": b"Hello world",
    }
    # Token mode must NOT append a hardcoded Llama-2 token ID 2.
    assert fake.runs[1]["tokens"] == [101, 202, 303]
    assert fake.runs[1]["keep_history"] == 1
    assert fake.cleared_kv == [(1, None, None)]


def test_parse_cpu_order():
    assert parse_cpu_order(None) is None
    assert parse_cpu_order("4,5,6,7") == [4, 5, 6, 7]
    with pytest.raises(typer.BadParameter):
        parse_cpu_order("4,4")
    with pytest.raises(typer.BadParameter):
        parse_cpu_order("0,1,2,3,4,5,6,7,8")
    with pytest.raises(typer.BadParameter):
        parse_cpu_order("abc")


def test_stream_callback_utf8_and_perf(capsys):
    cb, chunks = make_stream_callback(show_perf=True)
    # Split a 3-byte UTF-8 character ("€" = b"\xe2\x82\xac") across two callbacks.
    res1 = RKLLMResult(text=b"\xe2\x82", token_id=1)
    res2 = RKLLMResult(text=b"\xac!", token_id=2)
    res_fin = RKLLMResult(
        perf=RKLLMPerfStat(
            prefill_time_ms=500.0,
            prefill_tokens=100,
            generate_time_ms=1000.0,
            generate_tokens=10,
            memory_usage_mb=5120.5,
        )
    )
    assert cb(ctypes.pointer(res1), None, LLMCallState.RKLLM_RUN_NORMAL) == 0
    assert cb(ctypes.pointer(res2), None, LLMCallState.RKLLM_RUN_NORMAL) == 0
    assert cb(ctypes.pointer(res_fin), None, LLMCallState.RKLLM_RUN_FINISH) == 0
    # Null result on error must not crash.
    assert cb(ctypes.POINTER(RKLLMResult)(), None, LLMCallState.RKLLM_RUN_ERROR) == 0

    captured = capsys.readouterr()
    assert captured.out == "€!\n"
    assert chunks == ["€!"]
    assert "prefill: 100 tok" in captured.err
    assert "10.00 tok/s" in captured.err
    assert "5120.5 MB" in captured.err


def test_cli_help_does_not_require_librkllmrt():
    runner = CliRunner()
    res = runner.invoke(cli, ["repl", "--help"])
    assert res.exit_code == 0
    assert "--max-context-len" in res.output
    assert "--cpu-order" in res.output
    assert "--thinking" in res.output


def test_struct_layout_sanity():
    # Ensure RKLLMExtendParam matches C layout (120 bytes on LP64).
    assert ctypes.sizeof(RKLLMExtendParam) == 120
    # Ensure RKLLMCallback has 6 pointers (48 bytes on LP64).
    assert ctypes.sizeof(RKLLMCallback) == 6 * ctypes.sizeof(ctypes.c_void_p)
    # Ensure all v2.0.0 structs can be instantiated cleanly.
    for cls in (
        RKLLMParam,
        RKLLMLoraAdapter,
        RKLLMEmbedInput,
        RKLLMTokenInput,
        RKLLMMultiModalInput,
        RKLLMInput,
        RKLLMLoraParam,
        RKLLMPromptCacheParam,
        RKLLMCrossAttnParam,
        RKLLMSamplingParam,
        RKLLMCheckpointParam,
        RKLLMInferParam,
        RKLLMResultLastHiddenLayer,
        RKLLMResultLogits,
        RKLLMPerfStat,
        RKLLMResult,
    ):
        assert ctypes.sizeof(cls) > 0
