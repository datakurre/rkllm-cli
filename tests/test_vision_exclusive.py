from pathlib import Path
from PIL import Image
from rkllm.batches import BatchQueueManager
from rkllm.cli import cli
from rkllm.config import discover_models_dir
from rkllm.config import load_serve_config
from rkllm.server import create_app
from rkllm.server import RKLLMServerEngine
from rkllm.server import ServerConfig
from rkllm.types import RKLLMInputType
from rkllm.vision import get_image_dimensions
from rkllm.vision import RKNN_QUERY_IN_OUT_NUM
from rkllm.vision import RKNN_QUERY_INPUT_ATTR
from rkllm.vision import RKNN_QUERY_OUTPUT_ATTR
from rkllm.vision import RKNN_TENSOR_NHWC
from rkllm.vision import RknnInputOutputNum
from rkllm.vision import RknnTensorAttr
from rkllm.vision import RKNNVisionModelSpec
from rkllm.vision import RKNNVisionPool
from rkllm.vision import select_best_fit_dimensions
from test_server import asgi_request
from test_server import MockStreamingRKLLMLib
from test_server import run_with_engine
from typer.testing import CliRunner
import asyncio
import base64
import ctypes
import io
import json
import struct


def _make_png(width: int, height: int, color=(10, 20, 30)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), color).save(buf, format="PNG")
    return buf.getvalue()


class MultiSizeMockRKNNLib:
    """Mock librknnrt.so supporting multiple .rknn model paths with distinct resolutions."""

    def __init__(
        self,
        size_by_path: dict[str, int],
        *,
        max_concurrent_loaded: int | None = None,
        tokens: int = 4,
        channels: int = 2,
    ):
        self.size_by_path = dict(size_by_path)
        self.max_concurrent_loaded = max_concurrent_loaded
        self.tokens = tokens
        self.channels = channels
        self._next_ctx = 100
        self._active_ctxs: dict[int, str] = {}
        self.inits: list[str] = []
        self.destroys: list[str] = []
        self.runs: list[tuple[str, int]] = []
        self._out_bufs: list[ctypes.Array] = []

    @property
    def active_count(self) -> int:
        return len(self._active_ctxs)

    @staticmethod
    def _ctx_id(ctx) -> int:
        if isinstance(ctx, int):
            return ctx
        val = getattr(ctx, "value", None)
        if isinstance(val, int):
            return val
        if isinstance(val, bytes):
            return int.from_bytes(val, "little")
        if isinstance(ctx, (bytes, bytearray)):
            return int.from_bytes(ctx, "little")
        return int(ctx)

    def rknn_init(self, ctx_ptr, model_path_ptr, size, flag, ext) -> int:
        path = ctypes.cast(model_path_ptr, ctypes.c_char_p).value.decode("utf-8")
        if (
            self.max_concurrent_loaded is not None
            and len(self._active_ctxs) >= self.max_concurrent_loaded
        ):
            return -4  # RKNN_ERR_MALLOC_FAIL
        self._next_ctx += 1
        ctx_id = self._next_ctx
        self._active_ctxs[ctx_id] = path
        ctx_ptr._obj.value = ctx_id
        self.inits.append(path)
        return 0

    def rknn_destroy(self, ctx) -> int:
        path = self._active_ctxs.pop(self._ctx_id(ctx), None)
        if path is not None:
            self.destroys.append(path)
        return 0

    def rknn_set_core_mask(self, ctx, core_mask) -> int:
        return 0

    def rknn_query(self, ctx, cmd, info_ptr, size) -> int:
        path = self._active_ctxs[self._ctx_id(ctx)]
        dim = self.size_by_path[path]
        if cmd == RKNN_QUERY_IN_OUT_NUM:
            io_num = ctypes.cast(info_ptr, ctypes.POINTER(RknnInputOutputNum)).contents
            io_num.n_input = 1
            io_num.n_output = 1
            return 0
        if cmd == RKNN_QUERY_INPUT_ATTR:
            attr = ctypes.cast(info_ptr, ctypes.POINTER(RknnTensorAttr)).contents
            attr.n_dims = 4
            attr.fmt = RKNN_TENSOR_NHWC
            attr.dims[0] = 1
            attr.dims[1] = dim
            attr.dims[2] = dim
            attr.dims[3] = 3
            return 0
        if cmd == RKNN_QUERY_OUTPUT_ATTR:
            attr = ctypes.cast(info_ptr, ctypes.POINTER(RknnTensorAttr)).contents
            attr.n_dims = 2
            attr.dims[0] = self.tokens
            attr.dims[1] = self.channels
            attr.n_elems = self.tokens * self.channels
            return 0
        return -1

    def rknn_inputs_set(self, ctx, n_inputs, inputs_ptr) -> int:
        return 0

    def rknn_run(self, ctx, extend) -> int:
        path = self._active_ctxs[self._ctx_id(ctx)]
        dim = self.size_by_path[path]
        self.runs.append((path, dim))
        return 0

    def rknn_outputs_get(self, ctx, n_outputs, outputs_ptr, extend) -> int:
        path = self._active_ctxs[self._ctx_id(ctx)]
        dim = float(self.size_by_path[path])
        floats = [dim + float(j) for j in range(self.tokens * self.channels)]
        packed = struct.pack(f"<{len(floats)}f", *floats)
        buf = ctypes.create_string_buffer(packed, len(packed))
        self._out_bufs.append(buf)
        outputs_ptr[0].buf = ctypes.addressof(buf)
        outputs_ptr[0].size = len(packed)
        return 0

    def rknn_outputs_release(self, ctx, n_outputs, outputs_ptr) -> int:
        return 0


class LifecycleTrackingRKLLMLib(MockStreamingRKLLMLib):
    """Tracks RKLLM init/destroy events alongside RKNN events."""

    def __init__(self, *args, **kwargs):
        self.llm_inits = 0
        self.llm_destroys = 0
        self.llm_currently_loaded = False
        super().__init__(*args, **kwargs)

    def _init(self, handle_ptr, param_ptr, callback_ptr) -> int:
        self.llm_inits += 1
        self.llm_currently_loaded = True
        return super()._init(handle_ptr, param_ptr, callback_ptr)

    def _destroy(self, handle) -> int:
        self.llm_destroys += 1
        self.llm_currently_loaded = False
        return super()._destroy(handle)


def test_select_best_fit_dimensions_and_exif_dimensions():
    targets = [(448, 448), (672, 672), (768, 768), (1024, 1024)]
    assert select_best_fit_dimensions(targets, [(300, 200)]) == 0
    assert select_best_fit_dimensions(targets, [(500, 400)]) == 1
    assert select_best_fit_dimensions(targets, [(700, 700)]) == 2
    assert select_best_fit_dimensions(targets, [(900, 600)]) == 3
    assert select_best_fit_dimensions(targets, [(2400, 1800)]) == 3
    # Multi-image request uses the largest image's dimension
    assert select_best_fit_dimensions(targets, [(200, 200), (700, 500)]) == 2

    # EXIF orientation 6 (90 deg rotation) swaps width & height
    img = Image.new("RGB", (400, 200), (1, 2, 3))
    exif = img.getexif()
    exif[274] = 6
    buf = io.BytesIO()
    img.save(buf, format="JPEG", exif=exif)
    assert get_image_dimensions(buf.getvalue()) == (200, 400)


def test_rknn_vision_pool_multi_size_and_lru_eviction():
    paths = [
        "/models/vis-448.rknn",
        "/models/vis-672.rknn",
        "/models/vis-768.rknn",
        "/models/vis-1024.rknn",
    ]
    sizes = {
        "/models/vis-448.rknn": 448,
        "/models/vis-672.rknn": 672,
        "/models/vis-768.rknn": 768,
        "/models/vis-1024.rknn": 1024,
    }
    mock_rknn = MultiSizeMockRKNNLib(sizes, max_concurrent_loaded=2)
    pool = RKNNVisionPool(paths, keep_loaded=True, rknn_lib=mock_rknn)

    # Encode 300x200 -> 448, 600x500 -> 672, 1200x900 -> 1024
    # Even with max_concurrent_loaded=2, LRU eviction keeps it working cleanly.
    b1 = pool.encode_raw_images(
        [_make_png(300, 200)],
        image_start="<|vision_start|>",
        image_end="<|vision_end|>",
        image_content="<|image_pad|>",
    )
    assert (b1.image_width, b1.image_height) == (448, 448)

    b2 = pool.encode_raw_images(
        [_make_png(600, 500)],
        image_start="<|vision_start|>",
        image_end="<|vision_end|>",
        image_content="<|image_pad|>",
    )
    assert (b2.image_width, b2.image_height) == (672, 672)

    b3 = pool.encode_raw_images(
        [_make_png(1200, 900)],
        image_start="<|vision_start|>",
        image_end="<|vision_end|>",
        image_content="<|image_pad|>",
    )
    assert (b3.image_width, b3.image_height) == (1024, 1024)
    assert mock_rknn.active_count <= 2

    pool.unload_all()
    assert mock_rknn.active_count == 0
    # Discovered dimensions remain cached so next encode only loads the chosen 768 model
    inits_before = len(mock_rknn.inits)
    b4 = pool.encode_raw_images(
        [_make_png(700, 700)],
        image_start="<|vision_start|>",
        image_end="<|vision_end|>",
        image_content="<|image_pad|>",
    )
    assert (b4.image_width, b4.image_height) == (768, 768)
    assert mock_rknn.inits[inits_before:] == ["/models/vis-768.rknn"]
    pool.stop()
    assert mock_rknn.active_count == 0


def test_separated_vision_toml_config_and_discover(tmp_path):
    for name in (
        "qwen3.5-9b.rkllm",
        "qwen3.5-9b-vision-448.rknn",
        "qwen3.5-9b-vision-672.rknn",
        "qwen3.5-9b-vision-1024.rknn",
        "text-only.rkllm",
    ):
        (tmp_path / name).write_bytes(b"")

    discovered = discover_models_dir(tmp_path)
    assert len(discovered["qwen3.5-9b"].vision_model_paths) == 3
    assert discovered["text-only"].vision_model_paths == []

    cfg_path = tmp_path / "rkllm.toml"
    cfg_path.write_text(
        """
[server]
default_model = "Qwen/Qwen3.5-9B"

[vision]
mode = "exclusive"
core_num = 3
keep_loaded = true
batch_max_mb = 128
models = [
  "./qwen3.5-9b-vision-448.rknn",
  "./qwen3.5-9b-vision-672.rknn",
  "./qwen3.5-9b-vision-1024.rknn",
]

[models."Qwen/Qwen3.5-9B"]
model = "./qwen3.5-9b.rkllm"

[models."text-only"]
model = "./text-only.rkllm"
vision = false
""",
        encoding="utf-8",
    )
    cfg = load_serve_config(cfg_path)
    assert cfg.vision_mode == "exclusive"
    assert cfg.vision_batch_max_mb == 128
    assert len(cfg.vision_models) == 3
    qwen = cfg.models["Qwen/Qwen3.5-9B"]
    assert qwen.vision_separated is True
    assert qwen.vision_mode == "exclusive"
    assert len(qwen.vision_model_paths) == 3
    assert cfg.models["text-only"].vision_model_paths == []


def test_exclusive_vision_unloads_llm_encodes_all_queued_and_restores_llm(tmp_path):
    sizes = {
        "/models/vis-448.rknn": 448,
        "/models/vis-672.rknn": 672,
        "/models/vis-768.rknn": 768,
        "/models/vis-1024.rknn": 1024,
    }
    mock_rknn = MultiSizeMockRKNNLib(sizes)
    mock_llm = LifecycleTrackingRKLLMLib(
        responses=[[b"Small img."], [b"Large img."], [b"Queued small."], [b"Queued big."]]
    )
    specs = [
        RKNNVisionModelSpec(p, width=w, height=w) for p, w in sizes.items()
    ]
    cfg = ServerConfig(
        model_path="/models/Qwen3.5-9B.rkllm",
        model_name="Qwen/Qwen3.5-9B",
        vision_model_path="/models/vis-448.rknn",
        vision_model_paths=list(sizes.keys()),
        vision_model_specs=specs,
        vision_mode="exclusive",
        vision_separated=True,
    )
    engine = RKLLMServerEngine(cfg, rkllm_lib=mock_llm, rknn_lib=mock_rknn)
    app = create_app(engine)

    async def scenario(_unused):
        # At startup: LLM is loaded (domain 0), RKNN is NOT loaded
        assert mock_llm.llm_inits == 1
        assert mock_llm.llm_currently_loaded is True
        assert mock_llm.init_param.extend_param.base_domain_id == 0
        assert mock_rknn.inits == []
        assert mock_rknn.active_count == 0

        # 1. Single vision request: unloads LLM, loads 448 RKNN, unloads RKNN, restores LLM
        url_small = "data:image/png;base64," + base64.b64encode(
            _make_png(300, 200)
        ).decode("ascii")
        s1, _, b1 = await asgi_request(
            app,
            "POST",
            "/v1/chat/completions",
            json_body={
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {"type": "image_url", "image_url": {"url": url_small}},
                            {"type": "text", "text": "Describe"},
                        ],
                    }
                ]
            },
        )
        assert s1 == 200
        assert json.loads(b1)["choices"][0]["message"]["content"] == "Small img."
        assert mock_llm.llm_destroys == 1
        assert mock_llm.llm_inits == 2
        assert mock_llm.llm_currently_loaded is True
        assert mock_rknn.active_count == 0
        assert mock_rknn.inits == ["/models/vis-448.rknn"]
        assert mock_rknn.destroys == ["/models/vis-448.rknn"]
        assert mock_llm.runs[-1]["image_width"] == 448

        # 2. Two concurrent queued vision requests (different sizes):
        #    LLM should unload ONCE, encode both, unload RKNNs ONCE, restore LLM ONCE!
        url_large = "data:image/png;base64," + base64.b64encode(
            _make_png(1200, 900, color=(5, 6, 7))
        ).decode("ascii")
        url_med = "data:image/png;base64," + base64.b64encode(
            _make_png(600, 500, color=(8, 9, 10))
        ).decode("ascii")

        r_a, r_b = await asyncio.gather(
            asgi_request(
                app,
                "POST",
                "/v1/chat/completions",
                json_body={
                    "messages": [
                        {
                            "role": "user",
                            "content": [
                                {"type": "image_url", "image_url": {"url": url_large}},
                                {"type": "text", "text": "A"},
                            ],
                        }
                    ]
                },
            ),
            asgi_request(
                app,
                "POST",
                "/v1/chat/completions",
                json_body={
                    "messages": [
                        {
                            "role": "user",
                            "content": [
                                {"type": "image_url", "image_url": {"url": url_med}},
                                {"type": "text", "text": "B"},
                            ],
                        }
                    ]
                },
            ),
        )
        assert r_a[0] == 200 and r_b[0] == 200
        # Only 1 additional LLM unload+reload cycle for BOTH queued requests!
        assert mock_llm.llm_destroys == 2
        assert mock_llm.llm_inits == 3
        assert mock_llm.llm_currently_loaded is True
        assert mock_rknn.active_count == 0
        assert mock_llm.runs[-2]["image_width"] == 1024
        assert mock_llm.runs[-1]["image_width"] == 672

    run_with_engine(engine, scenario)


def test_exclusive_vision_batch_encodes_all_queued_images_in_one_phase(tmp_path):
    sizes = {
        "/models/vis-448.rknn": 448,
        "/models/vis-672.rknn": 672,
        "/models/vis-768.rknn": 768,
        "/models/vis-1024.rknn": 1024,
    }
    mock_rknn = MultiSizeMockRKNNLib(sizes)
    mock_llm = LifecycleTrackingRKLLMLib(
        responses=[
            [b'{"title":"T1","description":"D1","keywords":["a"]}'],
            [b'{"title":"T2","description":"D2","keywords":["b"]}'],
            [b'{"title":"T3","description":"D3","keywords":["c"]}'],
            [b'{"title":"T4","description":"D4","keywords":["d"]}'],
        ]
    )
    specs = [
        RKNNVisionModelSpec(p, width=w, height=w) for p, w in sizes.items()
    ]
    cfg = ServerConfig(
        model_path="/models/Qwen3.5-9B.rkllm",
        model_name="Qwen/Qwen3.5-9B",
        vision_model_path="/models/vis-448.rknn",
        vision_model_paths=list(sizes.keys()),
        vision_model_specs=specs,
        vision_mode="exclusive",
        vision_separated=True,
        batches_dir=str(tmp_path / "batches"),
    )
    bm = BatchQueueManager(tmp_path / "batches")
    engine = RKLLMServerEngine(
        cfg, rkllm_lib=mock_llm, rknn_lib=mock_rknn, batch_manager=bm
    )
    app = create_app(engine)

    async def scenario(_unused):
        engine.start_batch_worker()
        try:
            batch = bm.create_batch(
                preset="describe_images",
                model="Qwen/Qwen3.5-9B",
                language="en",
            )
            bid = batch["batch_id"]
            bm.add_item(bid, filename="a_300.png", raw_bytes=_make_png(300, 200, (1, 1, 1)))
            bm.add_item(bid, filename="b_600.png", raw_bytes=_make_png(600, 500, (2, 2, 2)))
            bm.add_item(bid, filename="c_700.png", raw_bytes=_make_png(700, 700, (3, 3, 3)))
            bm.add_item(bid, filename="d_1600.png", raw_bytes=_make_png(1600, 900, (4, 4, 4)))
            bm.start_batch(bid)

            for _ in range(100):
                cur = bm.get_batch(bid, include_results=False)
                if cur["status"] == "completed":
                    break
                await asyncio.sleep(0.02)

            final = bm.get_batch(bid, include_results=True)
            assert final["status"] == "completed"
            assert final["counts"]["completed"] == 4

            # All 4 batch images were encoded in ONE vision phase (1 LLM unload + 1 LLM restore)!
            assert mock_llm.llm_destroys == 1
            assert mock_llm.llm_inits == 2
            assert mock_llm.llm_currently_loaded is True
            assert mock_rknn.active_count == 0
            assert [r["image_width"] for r in mock_llm.runs] == [448, 672, 768, 1024]
        finally:
            await engine.shutdown_batches()

    run_with_engine(engine, scenario)


def test_cli_repeatable_vision_model_and_mode(monkeypatch):
    captured = {}

    class DummyEngine:
        def __init__(self, cfg):
            captured["cfg"] = cfg

    monkeypatch.setattr("rkllm.server.RKLLMServerEngine", DummyEngine)
    monkeypatch.setattr("rkllm.server.create_app", lambda engine: object())
    monkeypatch.setattr("uvicorn.run", lambda *args, **kwargs: None)
    monkeypatch.setattr("rkllm.cli.resolve_model_path", lambda m, **kw: (m, True))

    runner = CliRunner()
    res = runner.invoke(
        cli,
        [
            "serve",
            "/models/qwen9b.rkllm",
            "--vision-model",
            "/models/v448.rknn",
            "--vision-model",
            "/models/v1024.rknn",
            "--vision-mode",
            "exclusive",
            "--vision-batch-max-mb",
            "64",
        ],
    )
    assert res.exit_code == 0, res.output
    cfg = captured["cfg"]
    assert cfg.vision_model_paths == ["/models/v448.rknn", "/models/v1024.rknn"]
    assert cfg.vision_mode == "exclusive"
    assert cfg.vision_batch_max_mb == 64
