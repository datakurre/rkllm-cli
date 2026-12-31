from pathlib import Path
from PIL import Image
from rkllm.config import ConfigError
from rkllm.config import load_serve_config
from rkllm.config import ModelProfile
from rkllm.config import normalize_resident_models
from rkllm.server import create_app
from rkllm.server import RKLLMServerEngine
from rkllm.server import ServerConfig
from rkllm.vision import RKNNVisionModelSpec
from rkllm.vision import RKNNVisionPool
from test_server import asgi_request
from test_server import MockStreamingRKLLMLib
from test_server import run_with_engine
from test_vision_exclusive import LifecycleTrackingRKLLMLib
from test_vision_exclusive import MultiSizeMockRKNNLib
import asyncio
import base64
import ctypes
import io
import json
import pytest


def _make_png_bytes(width: int, height: int, color=(20, 40, 60)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), color).save(buf, format="PNG")
    return buf.getvalue()


def _make_data_image_url(width: int, height: int, color=(20, 40, 60)) -> str:
    return "data:image/png;base64," + base64.b64encode(
        _make_png_bytes(width, height, color)
    ).decode("ascii")


class MultiModelMockRKLLMLib(MockStreamingRKLLMLib):
    """Mock librkllmrt.so tracking per-handle model paths, domain IDs, and memory budget."""

    def __init__(
        self,
        *args,
        mem_cost_by_path: dict[str, int] | None = None,
        max_concurrent_handles: int | None = None,
        **kwargs,
    ):
        self.mem_cost_by_path = dict(mem_cost_by_path or {})
        self.max_concurrent_handles = max_concurrent_handles
        self.available_mem_mb = 15000
        self._next_handle = 0x1000
        self.active_handles: dict[int, tuple[str, int]] = {}
        self.init_history: list[tuple[str, int]] = []
        self.destroy_history: list[tuple[str, int]] = []
        self.handle_runs: list[tuple[int, str, str]] = []
        super().__init__(*args, **kwargs)

    def _init(self, handle_ptr, param_ptr, cb_ptr):
        param = param_ptr._obj
        model_path = (
            param.model_path.decode("utf-8") if param.model_path else ""
        )
        domain_id = int(param.extend_param.base_domain_id)
        if (
            self.max_concurrent_handles is not None
            and len(self.active_handles) >= self.max_concurrent_handles
        ):
            return -1
        self._next_handle += 1
        hid = self._next_handle
        cb_obj = cb_ptr._obj
        self.active_handles[hid] = (model_path, domain_id, cb_obj)
        self.init_history.append((model_path, domain_id))
        self.available_mem_mb -= int(self.mem_cost_by_path.get(model_path, 0))
        handle_ptr._obj.value = hid
        self.init_param = param
        self.init_callback = cb_obj
        return 0

    def _destroy(self, handle):
        hid = (
            handle
            if isinstance(handle, int)
            else int(getattr(handle, "value", handle) or 0)
        )
        info = self.active_handles.pop(hid, None)
        if info is not None:
            self.destroy_history.append(info)
            self.available_mem_mb += int(self.mem_cost_by_path.get(info[0], 0))
        return super()._destroy(handle)

    def _run(self, handle, inp_ptr, infer_ptr, userdata):
        hid = (
            handle
            if isinstance(handle, int)
            else int(getattr(handle, "value", handle) or 0)
        )
        handle_info = self.active_handles.get(hid)
        model_path = handle_info[0] if handle_info else ""
        handle_cb = handle_info[2] if handle_info else self.init_callback
        inp = inp_ptr._obj
        prompt = ""
        if hasattr(inp, "prompt_input") and inp.prompt_input:
            try:
                prompt = inp.prompt_input.decode("utf-8")
            except Exception:
                prompt = ""
        self.handle_runs.append((hid, model_path, prompt))
        prev_cb = self.init_callback
        self.init_callback = handle_cb
        try:
            return super()._run(handle, inp_ptr, infer_ptr, userdata)
        finally:
            self.init_callback = prev_cb


class MemTrackingMockRKNNLib(MultiSizeMockRKNNLib):
    """MultiSizeMockRKNNLib that also updates a shared simulated MemAvailable counter."""

    def __init__(self, size_by_path, mem_cost_by_path, mem_ref, **kwargs):
        self.mem_cost_by_path = dict(mem_cost_by_path)
        self.mem_ref = mem_ref
        super().__init__(size_by_path, **kwargs)

    def rknn_init(self, ctx_ptr, model_path_ptr, size, flag, ext) -> int:
        ret = super().rknn_init(ctx_ptr, model_path_ptr, size, flag, ext)
        if ret == 0:
            path = ctypes.cast(model_path_ptr, ctypes.c_char_p).value.decode("utf-8")
            self.mem_ref["avail"] -= int(self.mem_cost_by_path.get(path, 0))
        return ret

    def rknn_destroy(self, ctx) -> int:
        cid = self._ctx_id(ctx)
        path = self._active_ctxs.get(cid)
        ret = super().rknn_destroy(ctx)
        if path is not None:
            self.mem_ref["avail"] += int(self.mem_cost_by_path.get(path, 0))
        return ret


def test_config_memory_residency_fields_and_repo_rkllm_toml(tmp_path):
    assert normalize_resident_models(None) == ("single", 1)
    assert normalize_resident_models("single") == ("single", 1)
    assert normalize_resident_models(1) == ("single", 1)
    assert normalize_resident_models("auto") == ("auto", 0)
    assert normalize_resident_models(0) == ("auto", 0)
    assert normalize_resident_models(2) == ("auto", 2)
    assert normalize_resident_models("3") == ("auto", 3)
    for bad in (True, -1, "bogus"):
        with pytest.raises(ConfigError):
            normalize_resident_models(bad)

    cfg_path = tmp_path / "residency.toml"
    cfg_path.write_text(
        """
[server]
default_model = "fast"
memory_reserve_mb = 1280
resident_models = "auto"
preload_models = ["fast", "small"]
preload_asr = false
preload_tts = false

[vision]
mode = "auto"
preload = false
models = [
  { path = "./vis-448.rknn", size = 448 },
  { path = "./vis-672.rknn", size = 672 },
]

[models.fast]
model = "./fast.rkllm"
keep_loaded = true
estimated_mem_mb = 6400

[models.small]
model = "./small.rkllm"
vision = false
estimated_mem_mb = 4600
""",
        encoding="utf-8",
    )
    cfg = load_serve_config(cfg_path)
    assert cfg.memory_reserve_mb == 1280
    assert cfg.resident_models == "auto"
    assert cfg.preload_models == ["fast", "small"]
    assert cfg.preload_asr is False
    assert cfg.preload_tts is False
    assert cfg.vision_preload is False
    assert cfg.models["fast"].keep_loaded is True
    assert cfg.models["fast"].estimated_mem_mb == 6400
    assert cfg.models["fast"].vision_preload is False
    assert cfg.models["small"].vision_model_paths == []
    assert cfg.models["small"].estimated_mem_mb == 4600

    # Invalid preload_models reference raises ConfigError
    bad_preload = tmp_path / "bad_preload.toml"
    bad_preload.write_text(
        """
[server]
preload_models = ["missing"]

[models.fast]
model = "./fast.rkllm"
""",
        encoding="utf-8",
    )
    with pytest.raises(ConfigError, match="preload_models"):
        load_serve_config(bad_preload)

    # Validate rkllm.toml if present in the working directory
    repo_toml = Path(__file__).resolve().parent.parent / "rkllm.toml"
    if repo_toml.is_file():
        repo_cfg = load_serve_config(repo_toml)
        assert repo_cfg.memory_reserve_mb == 1280
        assert repo_cfg.resident_models == "auto"
        assert repo_cfg.preload_asr is True
        assert repo_cfg.preload_tts is True
        assert repo_cfg.vision_mode == "auto"
        assert repo_cfg.vision_preload is False
        assert repo_cfg.models["Qwen/Qwen3.5-4B"].vision_model_paths == []
        assert repo_cfg.models["Qwen/Qwen3.5-9B-fast"].keep_loaded is True


def test_memory_aware_vision_auto_coexist_vs_exclusive_and_pool_budget():
    sizes = {
        "/models/vis-448.rknn": 448,
        "/models/vis-672.rknn": 672,
        "/models/vis-768.rknn": 768,
    }
    vis_costs = {
        "/models/vis-448.rknn": 1200,
        "/models/vis-672.rknn": 1200,
        "/models/vis-768.rknn": 1200,
    }

    # 1. High MemAvailable -> vision_mode="auto" resolves to coexist (no LLM unload)
    mem_state = {"avail": 6200}
    rknn_high = MemTrackingMockRKNNLib(sizes, vis_costs, mem_state)
    llm_high = LifecycleTrackingRKLLMLib(responses=[[b"Coexist ok."], [b"Second ok."]])
    specs = [RKNNVisionModelSpec(p, width=w, height=w) for p, w in sizes.items()]
    cfg_high = ServerConfig(
        model_path="/models/9b-fast.rkllm",
        model_name="Qwen/Qwen3.5-9B-fast",
        vision_model_path="/models/vis-448.rknn",
        vision_model_paths=list(sizes.keys()),
        vision_model_specs=specs,
        vision_mode="auto",
        vision_preload=False,
        vision_separated=True,
        memory_reserve_mb=1500,
    )
    engine_high = RKLLMServerEngine(
        cfg_high,
        rkllm_lib=llm_high,
        rknn_lib=rknn_high,
        mem_available_mb_fn=lambda: mem_state["avail"],
    )
    app_high = create_app(engine_high)

    async def scenario_high(_unused):
        assert engine_high.active_vision_mode == "coexist"
        assert llm_high.init_param.extend_param.base_domain_id == 1
        assert rknn_high.inits == []  # vision_preload=False -> lazy load

        s1, _, b1 = await asgi_request(
            app_high,
            "POST",
            "/v1/chat/completions",
            json_body={
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "image_url",
                                "image_url": {"url": _make_data_image_url(300, 200)},
                            },
                            {"type": "text", "text": "Hi"},
                        ],
                    }
                ]
            },
        )
        assert s1 == 200
        assert json.loads(b1)["choices"][0]["message"]["content"] == "Coexist ok."
        assert llm_high.llm_inits == 1
        assert llm_high.llm_destroys == 0
        assert rknn_high.active_count == 1

        # Simulate tight MemAvailable so loading 672 + 768 triggers proactive LRU eviction
        mem_state["avail"] = 2200
        s2, _, _ = await asgi_request(
            app_high,
            "POST",
            "/v1/chat/completions",
            json_body={
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "image_url",
                                "image_url": {"url": _make_data_image_url(600, 500)},
                            },
                            {"type": "text", "text": "Next"},
                        ],
                    }
                ]
            },
        )
        assert s2 == 200
        # 448 was proactively evicted before loading 672 to keep MemAvailable >= reserve
        assert rknn_high.active_count == 1
        assert "/models/vis-448.rknn" in rknn_high.destroys
        assert mem_state["avail"] >= 1500

    run_with_engine(engine_high, scenario_high)

    # 2. Tight MemAvailable (< reserve + min vision cost) -> vision_mode="auto" falls back to exclusive
    mem_low = {"avail": 1800}
    rknn_low = MemTrackingMockRKNNLib(sizes, vis_costs, mem_low)
    llm_low = LifecycleTrackingRKLLMLib(responses=[[b"Exclusive ok."]])
    cfg_low = ServerConfig(
        model_path="/models/9b-w8a8.rkllm",
        model_name="Qwen/Qwen3.5-9B",
        vision_model_path="/models/vis-448.rknn",
        vision_model_paths=list(sizes.keys()),
        vision_model_specs=specs,
        vision_mode="auto",
        vision_preload=False,
        vision_separated=True,
        memory_reserve_mb=1500,
    )
    engine_low = RKLLMServerEngine(
        cfg_low,
        rkllm_lib=llm_low,
        rknn_lib=rknn_low,
        mem_available_mb_fn=lambda: mem_low["avail"],
    )
    app_low = create_app(engine_low)

    async def scenario_low(_unused):
        assert engine_low.active_vision_mode == "exclusive"
        s1, _, b1 = await asgi_request(
            app_low,
            "POST",
            "/v1/chat/completions",
            json_body={
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "image_url",
                                "image_url": {"url": _make_data_image_url(300, 200)},
                            },
                            {"type": "text", "text": "Hi"},
                        ],
                    }
                ]
            },
        )
        assert s1 == 200
        assert json.loads(b1)["choices"][0]["message"]["content"] == "Exclusive ok."
        assert llm_low.llm_destroys == 1
        assert llm_low.llm_inits == 2
        assert rknn_low.active_count == 0

    run_with_engine(engine_low, scenario_low)


def test_shared_vision_pool_preserved_across_model_switches():
    sizes = {"/models/vis-448.rknn": 448, "/models/vis-672.rknn": 672}
    specs = [RKNNVisionModelSpec(p, width=w, height=w) for p, w in sizes.items()]
    mock_rknn = MultiSizeMockRKNNLib(sizes)
    mock_llm = MultiModelMockRKLLMLib(responses=[[b"Q ok"], [b"O ok"]])

    profiles = {
        "qwen-fast": ModelProfile(
            model_name="qwen-fast",
            model_path="/models/qwen-fast.rkllm",
            vision_model_path="/models/vis-448.rknn",
            vision_model_paths=list(sizes.keys()),
            vision_model_specs=specs,
            vision_mode="auto",
            vision_preload=False,
        ),
        "ornith-fast": ModelProfile(
            model_name="ornith-fast",
            model_path="/models/ornith-fast.rkllm",
            vision_model_path="/models/vis-448.rknn",
            vision_model_paths=list(sizes.keys()),
            vision_model_specs=specs,
            vision_mode="auto",
            vision_preload=False,
        ),
    }
    cfg = ServerConfig(
        model_path="/models/qwen-fast.rkllm",
        model_name="qwen-fast",
        models=profiles,
        resident_models="single",
        memory_reserve_mb=1500,
    )
    engine = RKLLMServerEngine(
        cfg,
        rkllm_lib=mock_llm,
        rknn_lib=mock_rknn,
        mem_available_mb_fn=lambda: 6000,
    )
    app = create_app(engine)

    async def scenario(_unused):
        # Load 448 encoder on qwen-fast
        s1, _, _ = await asgi_request(
            app,
            "POST",
            "/v1/chat/completions",
            json_body={
                "model": "qwen-fast",
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "image_url",
                                "image_url": {"url": _make_data_image_url(300, 200)},
                            },
                            {"type": "text", "text": "Look"},
                        ],
                    }
                ],
            },
        )
        assert s1 == 200
        assert mock_rknn.inits == ["/models/vis-448.rknn"]
        assert mock_rknn.destroys == []

        # Switch to ornith-fast (shares same [vision] pool) -> pool stays alive without destroy/re-init
        s2, _, _ = await asgi_request(
            app,
            "POST",
            "/v1/chat/completions",
            json_body={
                "model": "ornith-fast",
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "image_url",
                                "image_url": {"url": _make_data_image_url(250, 250)},
                            },
                            {"type": "text", "text": "Look again"},
                        ],
                    }
                ],
            },
        )
        assert s2 == 200
        assert mock_rknn.inits == ["/models/vis-448.rknn"]
        assert mock_rknn.destroys == []

    run_with_engine(engine, scenario)


def test_multi_llm_residency_instant_switch_and_health():
    costs = {"/models/9b-fast.rkllm": 6500, "/models/4b.rkllm": 4600}
    mock_llm = MultiModelMockRKLLMLib(
        responses=[[b"From 9B-fast"], [b"From 4B"], [b"Back on 9B-fast"]],
        mem_cost_by_path=costs,
    )
    sizes = {"/models/vis-448.rknn": 448}
    specs = [RKNNVisionModelSpec("/models/vis-448.rknn", width=448, height=448)]
    mock_rknn = MultiSizeMockRKNNLib(sizes)

    profiles = {
        "Qwen/Qwen3.5-9B-fast": ModelProfile(
            model_name="Qwen/Qwen3.5-9B-fast",
            model_path="/models/9b-fast.rkllm",
            vision_model_path="/models/vis-448.rknn",
            vision_model_paths=["/models/vis-448.rknn"],
            vision_model_specs=specs,
            vision_mode="auto",
            vision_preload=False,
            keep_loaded=True,
            estimated_mem_mb=6500,
        ),
        "Qwen/Qwen3.5-4B": ModelProfile(
            model_name="Qwen/Qwen3.5-4B",
            model_path="/models/4b.rkllm",
            estimated_mem_mb=4600,
        ),
    }
    cfg = ServerConfig(
        model_path="/models/9b-fast.rkllm",
        model_name="Qwen/Qwen3.5-9B-fast",
        models=profiles,
        resident_models="auto",
        memory_reserve_mb=1280,
    )
    engine = RKLLMServerEngine(
        cfg,
        rkllm_lib=mock_llm,
        rknn_lib=mock_rknn,
        mem_available_mb_fn=lambda: mock_llm.available_mem_mb,
    )
    app = create_app(engine)

    async def scenario(_unused):
        assert len(mock_llm.init_history) == 1
        assert mock_llm.init_history[0] == ("/models/9b-fast.rkllm", 1)

        s1, _, _ = await asgi_request(
            app,
            "POST",
            "/v1/chat/completions",
            json_body={
                "model": "Qwen/Qwen3.5-9B-fast",
                "messages": [{"role": "user", "content": "Hello 9B"}],
            },
        )
        assert s1 == 200
        assert engine._last_in_memory_prompt is not None

        # Switch to 4B: 9B-fast stays resident on domain 1, 4B loads on domain 2
        s2, _, b2 = await asgi_request(
            app,
            "POST",
            "/v1/chat/completions",
            json_body={
                "model": "Qwen/Qwen3.5-4B",
                "messages": [{"role": "user", "content": "Hello 4B"}],
            },
        )
        assert s2 == 200
        assert json.loads(b2)["choices"][0]["message"]["content"] == "From 4B"
        assert len(mock_llm.init_history) == 2
        assert mock_llm.init_history[1] == ("/models/4b.rkllm", 2)
        assert mock_llm.destroyed == 0
        assert engine.has_vision is False

        s_h, _, b_h = await asgi_request(app, "GET", "/health")
        assert s_h == 200
        h = json.loads(b_h)
        assert set(h["resident_models"]) == {
            "Qwen/Qwen3.5-9B-fast",
            "Qwen/Qwen3.5-4B",
        }

        s_m, _, b_m = await asgi_request(app, "GET", "/v1/models")
        assert s_m == 200
        m_by_id = {m["id"]: m for m in json.loads(b_m)["data"]}
        assert m_by_id["Qwen/Qwen3.5-9B-fast"]["resident"] is True
        assert m_by_id["Qwen/Qwen3.5-4B"]["resident"] is True

        # Switch back to 9B-fast -> instant resident switch, 0 new rkllm_init calls, prompt preserved
        await engine.switch_model("Qwen/Qwen3.5-9B-fast")
        assert "Hello 9B" in (engine._last_in_memory_prompt or "")
        s3, _, b3 = await asgi_request(
            app,
            "POST",
            "/v1/chat/completions",
            json_body={
                "model": "Qwen/Qwen3.5-9B-fast",
                "messages": [{"role": "user", "content": "Followup"}],
            },
        )
        assert s3 == 200
        assert json.loads(b3)["choices"][0]["message"]["content"] == "Back on 9B-fast"
        assert len(mock_llm.init_history) == 2
        assert mock_llm.destroyed == 0
        assert engine.has_vision is True

    run_with_engine(engine, scenario)


def test_eviction_priority_pinning_and_vision_reclaim():
    costs = {
        "/models/9b-fast.rkllm": 6500,
        "/models/4b.rkllm": 4600,
        "/models/9b-heavy.rkllm": 10500,
    }
    mock_llm = MultiModelMockRKLLMLib(
        responses=[[b"ok"], [b"ok"], [b"ok"], [b"ok"]],
        mem_cost_by_path=costs,
    )
    sizes = {"/models/vis-448.rknn": 448}
    specs = [RKNNVisionModelSpec("/models/vis-448.rknn", width=448, height=448)]
    mem_extra = {"vis_used": 0}

    class _SplitMemRKNN(MultiSizeMockRKNNLib):
        def rknn_init(self, ctx_ptr, model_path_ptr, size, flag, ext) -> int:
            r = super().rknn_init(ctx_ptr, model_path_ptr, size, flag, ext)
            if r == 0:
                mem_extra["vis_used"] += 1500
            return r

        def rknn_destroy(self, ctx) -> int:
            had = self._ctx_id(ctx) in self._active_ctxs
            r = super().rknn_destroy(ctx)
            if had:
                mem_extra["vis_used"] = max(0, mem_extra["vis_used"] - 1500)
            return r

    mock_rknn = _SplitMemRKNN(sizes)

    def _avail_mb() -> int:
        return mock_llm.available_mem_mb - mem_extra["vis_used"]

    profiles = {
        "9b-fast": ModelProfile(
            model_name="9b-fast",
            model_path="/models/9b-fast.rkllm",
            vision_model_path="/models/vis-448.rknn",
            vision_model_paths=["/models/vis-448.rknn"],
            vision_model_specs=specs,
            vision_mode="auto",
            vision_preload=False,
            keep_loaded=True,
            estimated_mem_mb=6500,
        ),
        "4b": ModelProfile(
            model_name="4b",
            model_path="/models/4b.rkllm",
            estimated_mem_mb=4600,
        ),
        "9b-heavy": ModelProfile(
            model_name="9b-heavy",
            model_path="/models/9b-heavy.rkllm",
            estimated_mem_mb=10500,
        ),
    }
    cfg = ServerConfig(
        model_path="/models/9b-fast.rkllm",
        model_name="9b-fast",
        models=profiles,
        resident_models="auto",
        memory_reserve_mb=1500,
    )
    engine = RKLLMServerEngine(
        cfg,
        rkllm_lib=mock_llm,
        rknn_lib=mock_rknn,
        mem_available_mb_fn=_avail_mb,
    )
    app = create_app(engine)

    async def scenario(_unused):
        # Load 4b alongside pinned 9b-fast (15000 - 6500 - 4600 = 3900 avail)
        await engine.switch_model("4b")
        assert set(engine.resident_model_names()) == {"9b-fast", "4b"}

        # Switch back to 9b-fast and simulate tight headroom (say 2000 avail < 1500 + 1024)
        # by lowering mock_llm.available_mem_mb slightly; vision request on 9b-fast should
        # evict 4b rather than unloading 9b-fast!
        await engine.switch_model("9b-fast")
        mock_llm.available_mem_mb = 2000 + 6500 + 4600 - 11100  # avail == 2000
        # Wait: when 4b is evicted, avail jumps by +4600 -> 6600 >= 1500 + 1024 -> coexist!
        s_img, _, _ = await asgi_request(
            app,
            "POST",
            "/v1/chat/completions",
            json_body={
                "model": "9b-fast",
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "image_url",
                                "image_url": {"url": _make_data_image_url(300, 200)},
                            },
                            {"type": "text", "text": "See"},
                        ],
                    }
                ],
            },
        )
        assert s_img == 200
        assert engine.resident_model_names() == ["9b-fast"]
        assert any(item[0] == "/models/4b.rkllm" for item in mock_llm.destroy_history)
        # 9b-fast was NOT destroyed for exclusive vision
        assert not any(
            item[0] == "/models/9b-fast.rkllm" for item in mock_llm.destroy_history
        )

        # Now load heavy 9b-heavy (needs 10500) -> must evict vision encoder and even pinned 9b-fast
        mock_llm.available_mem_mb = 15000 - 6500
        await engine.switch_model("9b-heavy")
        assert engine.resident_model_names() == ["9b-heavy"]
        assert mock_rknn.active_count == 0
        assert any(
            item[0] == "/models/9b-fast.rkllm" for item in mock_llm.destroy_history
        )

    run_with_engine(engine, scenario)


def test_rkllm_init_failure_evicts_lru_and_retries():
    mock_llm = MultiModelMockRKLLMLib(
        responses=[[b"ok1"], [b"ok2"]],
        max_concurrent_handles=1,
    )
    profiles = {
        "m1": ModelProfile(
            model_name="m1", model_path="/models/m1.rkllm", estimated_mem_mb=2000
        ),
        "m2": ModelProfile(
            model_name="m2", model_path="/models/m2.rkllm", estimated_mem_mb=2000
        ),
    }
    cfg = ServerConfig(
        model_path="/models/m1.rkllm",
        model_name="m1",
        models=profiles,
        resident_models="auto",
        memory_reserve_mb=1000,
    )
    engine = RKLLMServerEngine(
        cfg,
        rkllm_lib=mock_llm,
        mem_available_mb_fn=lambda: 12000,
    )

    async def scenario(_unused):
        assert engine.resident_model_names() == ["m1"]
        await engine.switch_model("m2")
        assert engine.resident_model_names() == ["m2"]
        assert mock_llm.destroyed == 1
        assert len(mock_llm.active_handles) == 1

    run_with_engine(engine, scenario)


def test_preload_models_and_deferred_asr_tts(tmp_path):
    costs = {
        "/models/default.rkllm": 5000,
        "/models/small.rkllm": 4000,
        "/models/huge.rkllm": 9000,
    }
    mock_llm = MultiModelMockRKLLMLib(
        responses=[[b"ok"]],
        mem_cost_by_path=costs,
    )

    class _DummyASR:
        def __init__(self):
            self.load_calls = 0

        def load(self):
            self.load_calls += 1

    class _DummyTTS:
        def __init__(self):
            self.configured_languages = ["en"]
            self.quant = "q8"
            self.load_calls = 0

        def load_all(self):
            self.load_calls += 1

        def list_voices(self):
            return []

    dummy_asr = _DummyASR()
    dummy_tts = _DummyTTS()

    profiles = {
        "default": ModelProfile(
            model_name="default",
            model_path="/models/default.rkllm",
            estimated_mem_mb=5000,
        ),
        "small": ModelProfile(
            model_name="small",
            model_path="/models/small.rkllm",
            estimated_mem_mb=4000,
        ),
        "huge": ModelProfile(
            model_name="huge",
            model_path="/models/huge.rkllm",
            estimated_mem_mb=9000,
        ),
    }
    cfg = ServerConfig(
        model_path="/models/default.rkllm",
        model_name="default",
        models=profiles,
        resident_models="auto",
        memory_reserve_mb=2000,
        preload_models=["small", "huge"],
        preload_asr=False,
        preload_tts=False,
    )
    engine = RKLLMServerEngine(
        cfg,
        rkllm_lib=mock_llm,
        parakeet_asr=dummy_asr,
        phonon_tts=dummy_tts,
        mem_available_mb_fn=lambda: mock_llm.available_mem_mb,
    )
    app = create_app(engine)

    async def scenario(_unused):
        await engine.start_asr()
        await engine.start_tts()
        await engine.preload_configured_models()

        # preload_asr=False & preload_tts=False deferred loading
        assert dummy_asr.load_calls == 0
        assert dummy_tts.load_calls == 0

        # default (5000) + small (4000) fit in 15000 with reserve 2000; huge (9000) skipped!
        assert engine.active_model_name == "default"
        assert set(engine.resident_model_names()) == {"default", "small"}
        assert "huge" not in engine.resident_model_names()

    run_with_engine(engine, scenario)
