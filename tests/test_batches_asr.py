from rkllm.audio import chunk_pcm_audio
from rkllm.audio import decode_audio_to_pcm16k
from rkllm.audio import ExternalCommandASRBackend
from rkllm.audio import gemma4_audio_preprocess
from rkllm.audio import ParakeetASRBackend
from rkllm.audio import RKNNAudioEncoder
from rkllm.audio import tokens_to_words
from rkllm.audio import whisper_audio_preprocess
from rkllm.audio import write_pcm16k_wav
from rkllm.batches import BatchError
from rkllm.batches import BatchQueueManager
from rkllm.batches import extract_document_text_from_bytes
from rkllm.batches import parse_json_fields_lenient
from rkllm.config import load_serve_config
from rkllm.config import ModelProfile
from rkllm.RKLLM import RKLLM
from rkllm.server import create_app
from rkllm.server import MultimodalAudioPayload
from rkllm.server import RKLLMServerEngine
from rkllm.server import ServerConfig
from rkllm.types import RKLLMInputType
from rkllm.vision import RKNN_QUERY_IN_OUT_NUM
from rkllm.vision import RKNN_QUERY_INPUT_ATTR
from rkllm.vision import RKNN_QUERY_OUTPUT_ATTR
from rkllm.vision import RKNN_TENSOR_NHWC
from rkllm.vision import RknnInputOutputNum
from rkllm.vision import RknnTensorAttr
from test_server import asgi_request
from test_server import MockStreamingRKLLMLib
from test_server import run_with_engine
from test_tools import MockRKNNLib
import asyncio
import base64
import ctypes
import io
import json
import math
import numpy as np
import pytest
import struct
import sys
import time
import wave
import zipfile


def _make_sine_wav(
    duration_sec: float = 0.25,
    sample_rate: int = 16000,
    channels: int = 1,
    freq_hz: float = 440.0,
) -> bytes:
    n_frames = int(duration_sec * sample_rate)
    samples = []
    for i in range(n_frames):
        val = int(12000 * math.sin(2.0 * math.pi * freq_hz * i / sample_rate))
        for _ in range(channels):
            samples.append(val)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(struct.pack(f"<{len(samples)}h", *samples))
    return buf.getvalue()


def _make_sample_png(width: int = 24, height: int = 24, color=(10, 120, 220)) -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (width, height), color).save(buf, format="PNG")
    return buf.getvalue()


def _make_multipart(
    fields: dict[str, str],
    files: list[tuple[str, str, str, bytes]],
    boundary: str = "----rkllmTestBoundary7357",
) -> tuple[bytes, dict[str, str]]:
    parts: list[bytes] = []
    for name, value in fields.items():
        parts.append(
            (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="{name}"\r\n\r\n'
                f"{value}\r\n"
            ).encode("utf-8")
        )
    for field_name, filename, content_type, data in files:
        header = (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{field_name}"; filename="{filename}"\r\n'
            f"Content-Type: {content_type}\r\n\r\n"
        ).encode("utf-8")
        parts.append(header + data + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode("utf-8"))
    body = b"".join(parts)
    headers = {"Content-Type": f"multipart/form-data; boundary={boundary}"}
    return body, headers


async def _asgi_raw_request(
    app,
    method: str,
    path: str,
    *,
    raw_body: bytes = b"",
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, str], bytes]:
    raw_headers = [
        (k.lower().encode("latin-1"), v.encode("latin-1"))
        for k, v in (headers or {}).items()
    ]
    path_only, _, query = path.partition("?")
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method.upper(),
        "scheme": "http",
        "path": path_only,
        "raw_path": path_only.encode("ascii"),
        "query_string": query.encode("latin-1"),
        "headers": raw_headers,
        "client": ("127.0.0.1", 12345),
        "server": ("127.0.0.1", 8080),
    }
    sent = False

    async def receive():
        nonlocal sent
        if not sent:
            sent = True
            return {"type": "http.request", "body": raw_body, "more_body": False}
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
            chunks.append(message.get("body", b""))

    await app(scope, receive, send)
    return status_code, resp_headers, b"".join(chunks)


class _FnStub:
    def __init__(self, impl):
        self._impl = impl
        self.argtypes = None
        self.restype = None

    def __call__(self, *args):
        return self._impl(*args)


class MockAudioRKNNLib:
    """Fake librknnrt.so for both 2-input Gemma4 audio and 1-input Whisper/Qwen3-ASR."""

    def __init__(
        self,
        *,
        n_inputs: int = 2,
        max_frames: int = 256,
        mel_bins: int = 128,
        out_tokens: int = 8,
        out_dim: int = 4,
    ):
        self.n_inputs = n_inputs
        self.max_frames = max_frames
        self.mel_bins = mel_bins
        self.out_tokens = out_tokens
        self.out_dim = out_dim
        self.inits = 0
        self.destroys = 0
        self.runs = 0
        self.core_masks: list[int] = []
        self.last_input_sizes: list[int] = []
        self._out_buffers: list = []

        self.rknn_init = _FnStub(self._init)
        self.rknn_destroy = _FnStub(self._destroy)
        self.rknn_set_core_mask = _FnStub(self._set_core_mask)
        self.rknn_query = _FnStub(self._query)
        self.rknn_inputs_set = _FnStub(self._inputs_set)
        self.rknn_run = _FnStub(self._run)
        self.rknn_outputs_get = _FnStub(self._outputs_get)
        self.rknn_outputs_release = _FnStub(self._outputs_release)

    def _init(self, ctx_ptr, model_path, size, flag, extend):
        ctx_ptr._obj.value = 0xA0D10
        self.inits += 1
        return 0

    def _destroy(self, ctx):
        self.destroys += 1
        return 0

    def _set_core_mask(self, ctx, mask):
        self.core_masks.append(int(mask))
        return 0

    def _query(self, ctx, cmd, info_ptr, size):
        if cmd == RKNN_QUERY_IN_OUT_NUM:
            io_num = ctypes.cast(info_ptr, ctypes.POINTER(RknnInputOutputNum)).contents
            io_num.n_input = self.n_inputs
            io_num.n_output = 1
            return 0
        if cmd == RKNN_QUERY_INPUT_ATTR:
            attr = ctypes.cast(info_ptr, ctypes.POINTER(RknnTensorAttr)).contents
            if attr.index == 0:
                attr.n_dims = 3
                attr.fmt = RKNN_TENSOR_NHWC
                if self.n_inputs >= 2:
                    attr.dims[0] = 1
                    attr.dims[1] = self.max_frames
                    attr.dims[2] = self.mel_bins
                else:
                    attr.dims[0] = 1
                    attr.dims[1] = self.mel_bins
                    attr.dims[2] = self.max_frames
                attr.n_elems = self.max_frames * self.mel_bins
                attr.size = attr.n_elems * 2
            else:
                attr.n_dims = 2
                attr.dims[0] = 1
                attr.dims[1] = self.max_frames
                attr.n_elems = self.max_frames
                attr.size = self.max_frames * 2
            return 0
        if cmd == RKNN_QUERY_OUTPUT_ATTR:
            attr = ctypes.cast(info_ptr, ctypes.POINTER(RknnTensorAttr)).contents
            attr.n_dims = 3
            attr.dims[0] = 1
            attr.dims[1] = self.out_tokens
            attr.dims[2] = self.out_dim
            attr.n_elems = self.out_tokens * self.out_dim
            attr.size = attr.n_elems * 4
            return 0
        return -1

    def _inputs_set(self, ctx, n_inputs, inp_ptr):
        self.last_input_sizes = [int(inp_ptr[i].size) for i in range(n_inputs)]
        return 0

    def _run(self, ctx, extend):
        self.runs += 1
        return 0

    def _outputs_get(self, ctx, n_outputs, out_arr, extend):
        vals = [float(i + 1) * 0.25 for i in range(self.out_tokens * self.out_dim)]
        raw = struct.pack(f"<{len(vals)}f", *vals)
        buf = ctypes.create_string_buffer(raw, len(raw))
        self._out_buffers = [buf]
        out_arr[0].buf = ctypes.addressof(buf)
        out_arr[0].size = len(raw)
        return 0

    def _outputs_release(self, ctx, n_outputs, out_arr):
        self._out_buffers = []
        return 0


# ---------------------------------------------------------------------------
# 1. Config & Interactive Chat Model Gating
# ---------------------------------------------------------------------------


def test_config_interactive_audio_batches_and_asr_fields(tmp_path):
    m_4b = tmp_path / "qwen4b.rkllm"
    m_4b.write_bytes(b"rkllm4")
    m_9b = tmp_path / "qwen9b.rkllm"
    m_9b.write_bytes(b"rkllm9")
    aud = tmp_path / "gemma_audio.rknn"
    aud.write_bytes(b"rknn")

    cfg_path = tmp_path / "rkllm.toml"
    cfg_path.write_text(
        """
[server]
default_model = "Qwen/Qwen3.5-4B"
batches_dir = "./nvme-batches"
batches_max_gb = 512.0
batches_ttl_hours = 168.0
batches_upload_ttl_hours = 4.0
asr_backend = "command"
asr_command = "whisper-cli -f {input_wav} -l {language}"
asr_model = "whisper-large-v3-turbo"
asr_timeout_seconds = 180.0

[models."Qwen/Qwen3.5-4B"]
model = "./qwen4b.rkllm"
interactive = true

[models."Qwen/Qwen3.5-9B"]
model = "./qwen9b.rkllm"
interactive = false
audio_model = "./gemma_audio.rknn"
audio_core_num = 2
audio_keep_loaded = false
audio_start = "<|audio>"
audio_end = "<audio|>"
audio_content = "<|audio|>"
""",
        encoding="utf-8",
    )

    cfg = load_serve_config(cfg_path)
    assert cfg.batches_dir == str((tmp_path / "nvme-batches").resolve())
    assert cfg.batches_max_gb == pytest.approx(512.0)
    assert cfg.batches_ttl_hours == pytest.approx(168.0)
    assert cfg.batches_upload_ttl_hours == pytest.approx(4.0)
    assert cfg.asr_backend == "command"
    assert cfg.asr_command == "whisper-cli -f {input_wav} -l {language}"
    assert cfg.asr_model == "whisper-large-v3-turbo"
    assert cfg.asr_timeout_seconds == pytest.approx(180.0)

    p4 = cfg.models["Qwen/Qwen3.5-4B"]
    assert p4.interactive is True
    assert p4.audio_model_path is None

    p9 = cfg.models["Qwen/Qwen3.5-9B"]
    assert p9.interactive is False
    assert p9.audio_model_path == str(aud.resolve())
    assert p9.audio_core_num == 2
    assert p9.audio_keep_loaded is False
    assert p9.audio_start == "<|audio>"
    assert p9.audio_end == "<audio|>"
    assert p9.audio_content == "<|audio|>"


def test_health_and_v1_models_expose_interactive_and_capabilities(tmp_path):
    fake_llm = MockStreamingRKLLMLib()
    profiles = {
        "Qwen/Qwen3.5-4B": ModelProfile(
            model_name="Qwen/Qwen3.5-4B",
            model_path="/models/4b.rkllm",
            interactive=True,
        ),
        "Qwen/Qwen3.5-9B": ModelProfile(
            model_name="Qwen/Qwen3.5-9B",
            model_path="/models/9b.rkllm",
            vision_model_path="/models/9b_vis.rknn",
            interactive=False,
        ),
    }
    cfg = ServerConfig(
        model_path="/models/4b.rkllm",
        model_name="Qwen/Qwen3.5-4B",
        models=profiles,
        batches_dir=str(tmp_path / "batches"),
        batches_max_gb=512.0,
    )
    engine = RKLLMServerEngine(cfg, rkllm_lib=fake_llm)
    app = create_app(engine)

    async def scenario(_unused):
        s_h, _, b_h = await asgi_request(app, "GET", "/health")
        assert s_h == 200
        h = json.loads(b_h)
        assert h["models"] == ["Qwen/Qwen3.5-4B", "Qwen/Qwen3.5-9B"]
        info_by_id = {m["id"]: m for m in h["models_info"]}
        assert info_by_id["Qwen/Qwen3.5-4B"]["interactive"] is True
        assert info_by_id["Qwen/Qwen3.5-4B"]["active"] is True
        assert info_by_id["Qwen/Qwen3.5-9B"]["interactive"] is False
        assert info_by_id["Qwen/Qwen3.5-9B"]["vision"] is True
        assert h["batches"]["max_bytes"] == int(512.0 * (1024**3))

        s_m, _, b_m = await asgi_request(app, "GET", "/v1/models")
        assert s_m == 200
        m_by_id = {m["id"]: m for m in json.loads(b_m)["data"]}
        assert m_by_id["Qwen/Qwen3.5-4B"]["interactive"] is True
        assert m_by_id["Qwen/Qwen3.5-9B"]["interactive"] is False

    run_with_engine(engine, scenario)


# ---------------------------------------------------------------------------
# 2. ASR Backend (Audio Preprocessing, RKNN Encoder, External Command & API)
# ---------------------------------------------------------------------------


def test_audio_wav_decoding_resampling_and_feature_extraction(tmp_path):
    wav_16k = _make_sine_wav(duration_sec=0.3, sample_rate=16000, channels=1)
    pcm, dur = decode_audio_to_pcm16k(wav_16k, filename="clip.wav")
    assert pcm.dtype == np.float32
    assert 4700 <= len(pcm) <= 4900
    assert dur == pytest.approx(0.3, abs=0.02)
    assert float(np.max(np.abs(pcm))) > 0.2

    # Stereo 44.1 kHz WAV is downmixed and resampled to 16 kHz without ffmpeg
    wav_44k = _make_sine_wav(duration_sec=0.25, sample_rate=44100, channels=2)
    pcm_resamp, dur2 = decode_audio_to_pcm16k(wav_44k, filename="stereo.wav")
    assert 3900 <= len(pcm_resamp) <= 4100
    assert dur2 == pytest.approx(0.25, abs=0.02)

    # Round-trip WAV write
    wav_file = tmp_path / "roundtrip.wav"
    write_pcm16k_wav(pcm, wav_file)
    assert wav_file.read_bytes()[:4] == b"RIFF"

    # Chunking
    long_pcm = np.zeros(16000 * 65, dtype=np.float32)
    chunks = chunk_pcm_audio(long_pcm, max_seconds=30.0, overlap_seconds=1.0)
    assert len(chunks) == 3
    assert chunks[0][0] == pytest.approx(0.0)
    assert chunks[1][0] == pytest.approx(29.0)

    # Gemma 4 USM features + Whisper log-mel
    feats, mask, valid_frames = gemma4_audio_preprocess(pcm, n_frame=256, n_mels=128)
    assert feats.shape == (256, 128)
    assert mask.shape == (256,)
    assert valid_frames > 0
    assert np.all(np.isfinite(feats))
    assert float(mask[0]) == 1.0
    assert float(mask[-1]) == 0.0

    w_mel = whisper_audio_preprocess(pcm, n_mels=80, n_frame=300, time_first=False)
    assert w_mel.shape == (80, 300)
    assert np.all(np.isfinite(w_mel))


def test_rknn_audio_encoder_gemma4_and_single_input_and_rkllm_run():
    wav = _make_sine_wav(duration_sec=0.2, sample_rate=16000)
    pcm, _ = decode_audio_to_pcm16k(wav, filename="test.wav")

    # 2-input Gemma 4 audio encoder + cache hit
    mock_gemma_rknn = MockAudioRKNNLib(
        n_inputs=2, max_frames=256, mel_bins=128, out_tokens=6, out_dim=4
    )
    enc = RKNNAudioEncoder(
        "/models/gemma4_audio.rknn",
        core_num=3,
        keep_loaded=True,
        rknn_lib=mock_gemma_rknn,
    )
    enc.load()
    assert mock_gemma_rknn.inits == 1
    assert mock_gemma_rknn.core_masks == [7]

    e1 = enc.encode_pcm16k(pcm)
    assert mock_gemma_rknn.runs == 1
    assert len(mock_gemma_rknn.last_input_sizes) == 2
    assert e1.n_audio_tokens == 6
    assert e1.embed_size == 4
    assert len(e1.embed_bytes) == 6 * 4 * 4

    # LRU cache hit
    e2 = enc.encode_pcm16k(pcm)
    assert mock_gemma_rknn.runs == 1
    assert e2.embed_bytes == e1.embed_bytes
    enc.release()
    assert mock_gemma_rknn.destroys == 1

    # 1-input encoder with keep_loaded=False
    mock_whisper_rknn = MockAudioRKNNLib(
        n_inputs=1, max_frames=300, mel_bins=80, out_tokens=5, out_dim=4
    )
    enc_w = RKNNAudioEncoder(
        "/models/qwen3_asr_audio.rknn",
        keep_loaded=False,
        cache_size=0,
        rknn_lib=mock_whisper_rknn,
    )
    assert mock_whisper_rknn.inits == 0
    ew = enc_w.encode_pcm16k(pcm)
    assert mock_whisper_rknn.inits == 1
    assert mock_whisper_rknn.destroys == 1
    assert len(mock_whisper_rknn.last_input_sizes) == 1
    assert ew.n_audio_tokens == 5

    # RKLLM.run forwards multimodal_audio into RKLLM_INPUT_MULTIMODAL
    fake_llm = MockStreamingRKLLMLib(responses=[[b"transcribed audio"]])
    m = RKLLM("/models/gemma4.rkllm", rkllm_lib=fake_llm)
    m.run(
        "<audio>Transcribe this.",
        multimodal_audio=MultimodalAudioPayload(
            embed_bytes=e1.embed_bytes,
            n_audio_tokens=e1.n_audio_tokens,
            n_audio=1,
            audio_start="<|audio>",
            audio_end="<audio|>",
            audio_content="<|audio|>",
        ),
    )
    assert len(fake_llm.runs) == 1
    assert fake_llm.runs[0]["input_type"] == RKLLMInputType.RKLLM_INPUT_MULTIMODAL
    m.release()


def test_external_command_asr_backend_and_formats(tmp_path):
    wav = _make_sine_wav(duration_sec=0.2, sample_rate=16000)

    # Script that emits JSON with segments
    script_json = tmp_path / "fake_asr_json.py"
    script_json.write_text(
        """
import json, sys, pathlib
wav_path = pathlib.Path(sys.argv[1])
lang = sys.argv[2]
assert wav_path.is_file() and wav_path.stat().st_size > 44
print(json.dumps({
    "text": "Hello from local ASR.",
    "language": lang,
    "segments": [
        {"id": 0, "start": 0.0, "end": 1.25, "text": "Hello from"},
        {"id": 1, "start": 1.25, "end": 2.5, "text": "local ASR."}
    ]
}))
""",
        encoding="utf-8",
    )

    backend = ExternalCommandASRBackend(
        f"{sys.executable} {script_json} {{input_wav}} {{language}}",
        model_label="fake-whisper",
    )
    res = backend.transcribe(wav, filename="clip.wav", language="fi")
    assert res.text == "Hello from local ASR."
    assert res.language == "fi"
    assert len(res.segments) == 2
    assert res.to_openai_json() == {"text": "Hello from local ASR."}
    verbose = res.to_openai_verbose_json()
    assert verbose["task"] == "transcribe"
    assert len(verbose["segments"]) == 2
    assert "00:00:00,000 --> 00:00:01,250" in res.to_srt()
    assert res.to_vtt().startswith("WEBVTT")

    # Plain-text stdout mode
    script_txt = tmp_path / "fake_asr_txt.py"
    script_txt.write_text('print("Plain transcript line")\n', encoding="utf-8")
    backend_txt = ExternalCommandASRBackend(f"{sys.executable} {script_txt} {{input}}")
    res_txt = backend_txt.transcribe(wav, filename="clip.wav")
    assert res_txt.text == "Plain transcript line"


def test_v1_audio_transcriptions_endpoint_command_and_native_and_security(tmp_path):
    wav = _make_sine_wav(duration_sec=0.2, sample_rate=16000)

    # 1. External command ASR backend
    script = tmp_path / "asr.py"
    script.write_text(
        'import json; print(json.dumps({"text": "Meeting notes ready.", "language": "en", '
        '"segments": [{"id": 0, "start": 0.0, "end": 1.5, "text": "Meeting notes ready."}]}))\n',
        encoding="utf-8",
    )
    fake_llm = MockStreamingRKLLMLib()
    cfg = ServerConfig(
        model_path="/models/4b.rkllm",
        model_name="Qwen/Qwen3.5-4B",
        api_key="secret-asr",
        asr_backend="command",
        asr_command=f"{sys.executable} {script} {{input_wav}}",
        asr_model="whisper-local",
    )
    engine = RKLLMServerEngine(cfg, rkllm_lib=fake_llm)
    app = create_app(engine)
    auth = {"Authorization": "Bearer secret-asr"}

    async def cmd_scenario(_unused):
        # Auth & same-origin enforced
        s_unauth, _, _ = await asgi_request(
            app,
            "POST",
            "/v1/audio/transcriptions",
            json_body={"audio_base64": base64.b64encode(wav).decode()},
        )
        assert s_unauth == 401
        s_xorig, _, _ = await asgi_request(
            app,
            "POST",
            "/v1/audio/transcriptions",
            headers={**auth, "Origin": "https://evil.example"},
            json_body={"audio_base64": base64.b64encode(wav).decode()},
        )
        assert s_xorig == 403

        # Multipart upload -> verbose_json
        mp_body, mp_hdrs = _make_multipart(
            {"response_format": "verbose_json", "language": "en"},
            [("file", "meeting.wav", "audio/wav", wav)],
        )
        s_mp, _, b_mp = await _asgi_raw_request(
            app,
            "POST",
            "/v1/audio/transcriptions",
            headers={**auth, **mp_hdrs},
            raw_body=mp_body,
        )
        assert s_mp == 200
        payload = json.loads(b_mp)
        assert payload["text"] == "Meeting notes ready."
        assert len(payload["segments"]) == 1

        # JSON base64 -> srt
        s_srt, h_srt, b_srt = await asgi_request(
            app,
            "POST",
            "/v1/audio/transcriptions",
            headers=auth,
            json_body={
                "audio_base64": base64.b64encode(wav).decode("ascii"),
                "filename": "note.wav",
                "response_format": "srt",
            },
        )
        assert s_srt == 200, b_srt.decode("utf-8", errors="replace")
        assert "00:00:00,000 --> 00:00:01,500" in b_srt.decode("utf-8")
        assert "text/plain" in h_srt["content-type"]

        # Raw binary audio -> text
        s_raw, _, b_raw = await _asgi_raw_request(
            app,
            "POST",
            "/v1/audio/transcriptions?response_format=text",
            headers={**auth, "Content-Type": "audio/wav"},
            raw_body=wav,
        )
        assert s_raw == 200
        assert b_raw.decode("utf-8").strip() == "Meeting notes ready."

    run_with_engine(engine, cmd_scenario)

    # 2. Native RKLLM + RKNN audio encoder sets base_domain_id=1 and runs multimodal audio
    fake_llm2 = MockStreamingRKLLMLib(responses=[[b"Native NPU transcript."]])
    mock_rknn_audio = MockAudioRKNNLib(n_inputs=2, max_frames=256, mel_bins=128)
    cfg_native = ServerConfig(
        model_path="/models/gemma4.rkllm",
        model_name="google/gemma-4-E2B",
        audio_model_path="/models/gemma4_audio.rknn",
        chat_template="gemma4",
    )
    eng_native = RKLLMServerEngine(
        cfg_native, rkllm_lib=fake_llm2, rknn_lib=mock_rknn_audio
    )
    app_native = create_app(eng_native)

    async def native_scenario(_unused):
        assert fake_llm2.init_param.extend_param.base_domain_id == 1
        s_h, _, b_h = await asgi_request(app_native, "GET", "/health")
        assert s_h == 200
        h = json.loads(b_h)
        assert h["audio"] is True
        assert h["asr"] is True
        assert h["asr_backend"] == "rkllm"

        s_tr, _, b_tr = await asgi_request(
            app_native,
            "POST",
            "/v1/audio/transcriptions",
            json_body={
                "audio_base64": base64.b64encode(wav).decode("ascii"),
                "filename": "voice.wav",
            },
        )
        assert s_tr == 200
        assert json.loads(b_tr)["text"] == "Native NPU transcript."
        assert mock_rknn_audio.runs == 1
        assert fake_llm2.runs[0]["input_type"] == RKLLMInputType.RKLLM_INPUT_MULTIMODAL

    run_with_engine(eng_native, native_scenario)


# ---------------------------------------------------------------------------
# 3. Offline-Resilient File-Based Batch Queue Storage, Recovery, TTL & Exports
# ---------------------------------------------------------------------------


def test_document_extractors_and_lenient_json_parser():
    # Plain text & HTML
    assert "Quarterly revenue" in extract_document_text_from_bytes(
        b"Quarterly revenue rose 15%.", filename="report.txt"
    )
    html_txt = extract_document_text_from_bytes(
        b"<html><body><h1>Title</h1><p>Hello world</p></body></html>",
        filename="page.html",
    )
    assert "Hello world" in html_txt

    # Minimal DOCX zip
    docx_buf = io.BytesIO()
    with zipfile.ZipFile(docx_buf, "w") as zf:
        zf.writestr(
            "word/document.xml",
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            "<w:body><w:p><w:r><w:t>Contract clause one</w:t></w:r></w:p></w:body></w:document>",
        )
    assert "Contract clause one" in extract_document_text_from_bytes(
        docx_buf.getvalue(), filename="contract.docx"
    )

    # Minimal XLSX zip
    xlsx_buf = io.BytesIO()
    with zipfile.ZipFile(xlsx_buf, "w") as zf:
        zf.writestr(
            "xl/sharedStrings.xml",
            '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            "<si><t>Widget</t></si></sst>",
        )
        zf.writestr(
            "xl/worksheets/sheet1.xml",
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            '<sheetData><row><c t="s"><v>0</v></c><c><v>42</v></c></row></sheetData></worksheet>',
        )
    xlsx_txt = extract_document_text_from_bytes(
        xlsx_buf.getvalue(), filename="items.xlsx"
    )
    assert "Widget" in xlsx_txt and "42" in xlsx_txt

    # Lenient JSON parsing from fenced markdown
    parsed = parse_json_fields_lenient(
        'Here you go:\n```json\n{"vendor": "Acme", "total": 19.95,}\n```'
    )
    assert parsed == {"vendor": "Acme", "total": 19.95}


def test_batch_queue_manager_lifecycle_recovery_ttl_quota_and_exports(tmp_path):
    mgr = BatchQueueManager(
        tmp_path / "batches",
        max_bytes=50 * 1024 * 1024,
        ttl_hours=24.0,
        upload_ttl_hours=1.0,
    )

    # Create + idempotent add_item + start
    b = mgr.create_batch(
        preset="describe_images",
        model="Qwen/Qwen3.5-9B",
        title="Holiday",
        delete_inputs_on_complete=True,
    )
    bid = b["batch_id"]
    it1 = mgr.add_item(
        bid,
        filename="photo1.jpg",
        raw_bytes=b"img1-bytes",
        mime_type="image/jpeg",
        client_item_id="c-1",
    )
    # Duplicate client_item_id returns existing item without creating a second one
    it1_dup = mgr.add_item(
        bid,
        filename="photo1.jpg",
        raw_bytes=b"img1-bytes",
        client_item_id="c-1",
    )
    assert it1_dup["item_id"] == it1["item_id"]
    it2 = mgr.add_item(
        bid,
        filename="photo2.jpg",
        raw_bytes=b"img2-bytes",
        mime_type="image/jpeg",
        client_item_id="c-2",
    )
    started = mgr.start_batch(bid)
    assert started["status"] == "queued"
    assert started["counts"]["total"] == 2

    # Claim item 1 and complete it (input should be deleted due to delete_inputs_on_complete=True)
    w1 = mgr.claim_next_work()
    assert w1 is not None and w1.item_id == it1["item_id"]
    mgr.complete_item(
        bid,
        w1.item_id,
        raw_text='{"title": "Sunset", "description": "Orange sky over sea", "keywords": ["sunset", "sea"]}',
        parsed={
            "title": "Sunset",
            "description": "Orange sky over sea",
            "keywords": ["sunset", "sea"],
        },
    )
    with pytest.raises(BatchError):
        mgr.get_item_input_path(bid, w1.item_id)

    # Claim item 2, then simulate server crash before completion
    w2 = mgr.claim_next_work()
    assert w2 is not None and w2.item_id == it2["item_id"]

    # Restart manager: recover_on_startup resets running item 2 to queued, keeps item 1 completed
    mgr2 = BatchQueueManager(
        tmp_path / "batches",
        max_bytes=50 * 1024 * 1024,
        ttl_hours=24.0,
        upload_ttl_hours=1.0,
    )
    rec = mgr2.recover_on_startup()
    assert rec["recovered_batches"] == 1
    assert rec["recovered_items"] == 1
    detail = mgr2.get_batch(bid)
    assert detail["counts"]["completed"] == 1
    assert detail["counts"]["queued"] == 1

    # Pause -> claim returns None -> resume -> fail item 2 -> retry_failed
    mgr2.pause_batch(bid)
    assert mgr2.claim_next_work() is None
    mgr2.resume_batch(bid)
    w2_again = mgr2.claim_next_work()
    assert w2_again is not None and w2_again.item_id == it2["item_id"]
    mgr2.fail_item(bid, w2_again.item_id, error="transient OOM")
    assert mgr2.get_batch(bid)["status"] == "completed"
    assert mgr2.get_batch(bid)["counts"]["failed"] == 1

    # Retry failed item 2 (input was retained because it failed)
    mgr2.retry_failed(bid)
    w2_retry = mgr2.claim_next_work()
    assert w2_retry is not None and w2_retry.item_id == it2["item_id"]
    mgr2.complete_item(
        bid,
        w2_retry.item_id,
        raw_text='{"title": "Pine Forest", "description": "Green trees", "keywords": ["forest"]}',
        parsed={
            "title": "Pine Forest",
            "description": "Green trees",
            "keywords": ["forest"],
        },
    )
    assert mgr2.get_batch(bid)["status"] == "completed"
    assert mgr2.get_batch(bid)["counts"]["completed"] == 2

    # Exports: json, jsonl, csv, markdown, xmp-zip
    d_json, ct_json, _ = mgr2.export_batch(bid, "json")
    assert "application/json" in ct_json
    assert len(json.loads(d_json)["items"]) == 2

    d_jsonl, _, _ = mgr2.export_batch(bid, "jsonl")
    assert len(d_jsonl.decode("utf-8").strip().splitlines()) == 2

    d_csv, _, _ = mgr2.export_batch(bid, "csv")
    csv_text = d_csv.decode("utf-8")
    assert "photo1.jpg" in csv_text and "Sunset" in csv_text

    d_md, _, _ = mgr2.export_batch(bid, "markdown")
    assert "# Holiday" in d_md.decode("utf-8")

    d_zip, ct_zip, _ = mgr2.export_batch(bid, "xmp-zip")
    assert "application/zip" in ct_zip
    with zipfile.ZipFile(io.BytesIO(d_zip), "r") as zf:
        names = set(zf.namelist())
        assert "photo1.jpg.xmp" in names
        assert "photo2.jpg.xmp" in names
        xmp1 = zf.read("photo1.jpg.xmp").decode("utf-8")
        assert "Orange sky over sea" in xmp1 and "sunset" in xmp1

    # Cleanup: expired abandoned upload, expired terminal batch, orphan dir, and disk quota eviction
    orphan_dir = tmp_path / "batches" / "orphan_junk"
    orphan_dir.mkdir(parents=True)
    (orphan_dir / "file.bin").write_bytes(b"junk")

    abandoned = mgr2.create_batch(preset="custom", model="m")
    # Force expires_at into the past
    ab_mpath = tmp_path / "batches" / abandoned["batch_id"] / "manifest.json"
    ab_data = json.loads(ab_mpath.read_text(encoding="utf-8"))
    ab_data["expires_at"] = time.time() - 60
    ab_mpath.write_text(json.dumps(ab_data), encoding="utf-8")

    # Small quota manager evicts oldest terminal batch when over budget
    small_mgr = BatchQueueManager(
        tmp_path / "batches",
        max_bytes=1024 * 1024,
        ttl_hours=24.0,
        upload_ttl_hours=1.0,
    )
    small_mgr.max_bytes = 100  # tiny quota forces eviction of completed Holiday batch
    cleaned = small_mgr.cleanup()
    assert cleaned["orphans_removed"] >= 1
    assert cleaned["expired_uploads"] >= 1
    assert cleaned["quota_evicted"] >= 1
    assert not orphan_dir.exists()
    assert small_mgr.list_batches() == []


# ---------------------------------------------------------------------------
# 4. End-to-End FastAPI /v1/batches + Background Worker Execution
# ---------------------------------------------------------------------------


def test_batches_api_end_to_end_summarize_reduce_images_and_asr(tmp_path, monkeypatch):
    # Fake ASR script for transcribe_audio preset
    asr_script = tmp_path / "batch_asr.py"
    asr_script.write_text('print("Transcribed batch clip")\n', encoding="utf-8")

    # Scripted LLM responses:
    # 1. doc1 summary
    # 2. doc2 summary
    # 3. reduce synthesis
    # 4. describe_images photo1
    # 5. extract_table receipt1
    # 6. url_digest url1
    fake_llm = MockStreamingRKLLMLib(
        responses=[
            [b"Summary of doc one."],
            [b"Summary of doc two."],
            [b"Combined executive brief of both docs."],
            [
                b'{"title": "Blue Square", "description": "A blue test image", "keywords": ["blue", "test"]}'
            ],
            [b'{"vendor": "Nordic Cafe", "total": "14.50", "currency": "EUR"}'],
            [b"Digest of fetched article."],
        ]
    )
    mock_vision = MockRKNNLib(width=32, height=32, tokens=2, channels=2, n_outputs=1)
    cfg = ServerConfig(
        model_path="/models/qwen4b.rkllm",
        model_name="Qwen/Qwen3.5-4B",
        vision_model_path="/models/qwen4b_vis.rknn",
        api_key="batch-key",
        batches_dir=str(tmp_path / "batches"),
        asr_backend="command",
        asr_command=f"{sys.executable} {asr_script} {{input_wav}}",
    )
    engine = RKLLMServerEngine(cfg, rkllm_lib=fake_llm, rknn_lib=mock_vision)
    app = create_app(engine)
    auth = {"Authorization": "Bearer batch-key"}

    # Stub safe_web_fetch for url_digest preset so no external network is needed
    from rkllm.web_fetch import WebFetchResult
    import rkllm.server as srv_mod

    monkeypatch.setattr(
        srv_mod,
        "safe_web_fetch",
        lambda url: WebFetchResult(
            url=url,
            final_url=url,
            status=200,
            content_type="text/html",
            title="NPU Batching",
            content="Article body about NPU batching.",
            truncated=False,
        ),
    )

    async def wait_terminal(batch_id: str, timeout: float = 10.0) -> dict:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            s, _, body = await asgi_request(
                app, "GET", f"/v1/batches/{batch_id}", headers=auth
            )
            assert s == 200
            data = json.loads(body)
            if data["status"] in ("completed", "failed", "cancelled"):
                return data
            await asyncio.sleep(0.05)
        raise AssertionError(f"Batch {batch_id} did not finish in time")

    async def scenario(_unused):
        engine.start_batch_worker()
        try:
            # Security: unauth 401 and cross-origin 403
            s_u, _, _ = await asgi_request(app, "GET", "/v1/batches")
            assert s_u == 401
            s_xo, _, _ = await asgi_request(
                app,
                "GET",
                "/v1/batches",
                headers={**auth, "Origin": "https://evil.example"},
            )
            assert s_xo == 403

            # 1) summarize_docs with Reduce synthesis
            s_c, _, b_c = await asgi_request(
                app,
                "POST",
                "/v1/batches",
                headers=auth,
                json_body={
                    "preset": "summarize_docs",
                    "title": "Q3 Docs",
                    "reduce_prompt": "Combine all summaries into one brief.",
                },
            )
            assert s_c == 201
            bid_docs = json.loads(b_c)["batch_id"]

            for idx, content in enumerate(["Doc one text", "Doc two text"], start=1):
                mp, hdr = _make_multipart(
                    {"client_item_id": f"doc-{idx}"},
                    [("file", f"doc{idx}.txt", "text/plain", content.encode("utf-8"))],
                )
                s_i, _, _ = await _asgi_raw_request(
                    app,
                    "POST",
                    f"/v1/batches/{bid_docs}/items",
                    headers={**auth, **hdr},
                    raw_body=mp,
                )
                assert s_i == 201

            s_st, _, _ = await asgi_request(
                app, "POST", f"/v1/batches/{bid_docs}/start", headers=auth
            )
            assert s_st == 200

            done_docs = await wait_terminal(bid_docs)
            assert done_docs["status"] == "completed"
            assert done_docs["counts"]["completed"] == 2
            assert done_docs["reduce_status"] == "completed"
            assert (
                done_docs["reduce_result"]["raw_text"]
                == "Combined executive brief of both docs."
            )

            # 2) describe_images + XMP ZIP export
            s_ci, _, b_ci = await asgi_request(
                app,
                "POST",
                "/v1/batches",
                headers=auth,
                json_body={"preset": "describe_images", "title": "Photos"},
            )
            assert s_ci == 201
            bid_img = json.loads(b_ci)["batch_id"]
            png = _make_sample_png()
            mp_i, hdr_i = _make_multipart({}, [("file", "sky.png", "image/png", png)])
            assert (
                await _asgi_raw_request(
                    app,
                    "POST",
                    f"/v1/batches/{bid_img}/items",
                    headers={**auth, **hdr_i},
                    raw_body=mp_i,
                )
            )[0] == 201
            assert (
                await asgi_request(
                    app, "POST", f"/v1/batches/{bid_img}/start", headers=auth
                )
            )[0] == 200
            done_img = await wait_terminal(bid_img)
            assert done_img["status"] == "completed"
            assert done_img["items"][0]["result"]["parsed"]["title"] == "Blue Square"
            s_xmp, _, b_xmp = await asgi_request(
                app,
                "GET",
                f"/v1/batches/{bid_img}/export?format=xmp-zip",
                headers=auth,
            )
            assert s_xmp == 200
            with zipfile.ZipFile(io.BytesIO(b_xmp), "r") as zf:
                assert "sky.png.xmp" in zf.namelist()

            # 3) extract_table
            s_ct, _, b_ct = await asgi_request(
                app,
                "POST",
                "/v1/batches",
                headers=auth,
                json_body={
                    "preset": "extract_table",
                    "schema_fields": ["vendor", "total", "currency"],
                },
            )
            assert s_ct == 201
            bid_tbl = json.loads(b_ct)["batch_id"]
            assert (
                await asgi_request(
                    app,
                    "POST",
                    f"/v1/batches/{bid_tbl}/items",
                    headers=auth,
                    json_body={"filename": "r1.txt", "text": "Nordic Cafe 14.50 EUR"},
                )
            )[0] == 201
            assert (
                await asgi_request(
                    app, "POST", f"/v1/batches/{bid_tbl}/start", headers=auth
                )
            )[0] == 200
            done_tbl = await wait_terminal(bid_tbl)
            assert done_tbl["items"][0]["result"]["parsed"]["vendor"] == "Nordic Cafe"

            # 4) url_digest
            s_cu, _, b_cu = await asgi_request(
                app,
                "POST",
                "/v1/batches",
                headers=auth,
                json_body={"preset": "url_digest"},
            )
            assert s_cu == 201
            bid_url = json.loads(b_cu)["batch_id"]
            assert (
                await asgi_request(
                    app,
                    "POST",
                    f"/v1/batches/{bid_url}/items",
                    headers=auth,
                    json_body={"url": "https://example.com/npu-post"},
                )
            )[0] == 201
            assert (
                await asgi_request(
                    app, "POST", f"/v1/batches/{bid_url}/start", headers=auth
                )
            )[0] == 200
            done_url = await wait_terminal(bid_url)
            assert (
                done_url["items"][0]["result"]["raw_text"]
                == "Digest of fetched article."
            )

            # 5) transcribe_audio via external ASR backend
            s_ca, _, b_ca = await asgi_request(
                app,
                "POST",
                "/v1/batches",
                headers=auth,
                json_body={"preset": "transcribe_audio", "language": "en"},
            )
            assert s_ca == 201
            bid_asr = json.loads(b_ca)["batch_id"]
            wav = _make_sine_wav()
            mp_a, hdr_a = _make_multipart({}, [("file", "clip.wav", "audio/wav", wav)])
            assert (
                await _asgi_raw_request(
                    app,
                    "POST",
                    f"/v1/batches/{bid_asr}/items",
                    headers={**auth, **hdr_a},
                    raw_body=mp_a,
                )
            )[0] == 201
            assert (
                await asgi_request(
                    app, "POST", f"/v1/batches/{bid_asr}/start", headers=auth
                )
            )[0] == 200
            done_asr = await wait_terminal(bid_asr)
            assert done_asr["status"] == "completed"
            assert (
                done_asr["items"][0]["result"]["raw_text"] == "Transcribed batch clip"
            )

            # List & delete
            s_ls, _, b_ls = await asgi_request(app, "GET", "/v1/batches", headers=auth)
            assert s_ls == 200
            assert len(json.loads(b_ls)["data"]) == 5

            s_del, _, _ = await asgi_request(
                app, "DELETE", f"/v1/batches/{bid_asr}", headers=auth
            )
            assert s_del == 200
        finally:
            await engine.shutdown_batches()

    run_with_engine(engine, scenario)


# ---------------------------------------------------------------------------
# 5. Parakeet TDT 0.6B v3 (sherpa-onnx) + Silero VAD + Word Timestamps + WS
# ---------------------------------------------------------------------------


class _FakeSherpaResult:
    def __init__(self, text: str, tokens: list[str], timestamps: list[float]):
        self.text = text
        self.tokens = tokens
        self.timestamps = timestamps


class _FakeSherpaStream:
    def __init__(self):
        self.sample_rate = 0
        self.samples = None
        self.result = _FakeSherpaResult("", [], [])

    def accept_waveform(self, sr: int, samples):
        self.sample_rate = sr
        self.samples = np.asarray(samples, dtype=np.float32)


class _FakeSherpaRecognizer:
    def __init__(self, responses: list[tuple[str, list[str], list[float]]]):
        self.responses = list(responses)
        self.decode_calls = 0

    def create_stream(self):
        return _FakeSherpaStream()

    def decode_stream(self, stream: _FakeSherpaStream):
        idx = min(self.decode_calls, len(self.responses) - 1)
        self.decode_calls += 1
        txt, toks, ts = self.responses[idx]
        stream.result = _FakeSherpaResult(txt, toks, ts)


class _FakeSpeechSegment:
    def __init__(self, start: int, samples: np.ndarray):
        self.start = start
        self.samples = samples


class _FakeSileroVAD:
    """Mimics sherpa_onnx.VoiceActivityDetector: front is a PROPERTY, empty/pop/flush are methods."""

    def __init__(self, cfg, buffer_size_in_seconds: float = 120.0):
        self.cfg = cfg
        self.buffer_size_in_seconds = buffer_size_in_seconds
        self._buf: list[np.ndarray] = []
        self._total_samples = 0
        self._segments: list[_FakeSpeechSegment] = []
        self.flushed = False

    def accept_waveform(self, chunk):
        arr = np.asarray(chunk, dtype=np.float32)
        self._buf.append(arr)
        self._total_samples += arr.size
        # Emit a segment whenever accumulated audio reaches 16000 * 10 samples (10s)
        if sum(x.size for x in self._buf) >= 16000 * 10:
            merged = np.concatenate(self._buf)
            seg_start = max(0, self._total_samples - merged.size)
            self._segments.append(_FakeSpeechSegment(seg_start, merged))
            self._buf = []

    def flush(self):
        self.flushed = True
        if self._buf:
            merged = np.concatenate(self._buf)
            if merged.size > 0:
                seg_start = max(0, self._total_samples - merged.size)
                self._segments.append(_FakeSpeechSegment(seg_start, merged))
            self._buf = []

    def empty(self) -> bool:
        return len(self._segments) == 0

    @property
    def front(self) -> _FakeSpeechSegment:
        return self._segments[0]

    def pop(self) -> None:
        self._segments.pop(0)


class _FakeSherpaModule:
    def __init__(self, responses: list[tuple[str, list[str], list[float]]]):
        self.responses = responses
        self.from_transducer_kwargs: list[dict] = []
        self.vad_instances: list[_FakeSileroVAD] = []
        self.recognizers: list[_FakeSherpaRecognizer] = []

        outer = self

        class OfflineRecognizer:
            @staticmethod
            def from_transducer(**kwargs):
                outer.from_transducer_kwargs.append(kwargs)
                rec = _FakeSherpaRecognizer(outer.responses)
                outer.recognizers.append(rec)
                return rec

        class SileroVadModelConfig:
            def __init__(self, **kwargs):
                self.kwargs = kwargs

        class VadModelConfig:
            def __init__(self, **kwargs):
                self.kwargs = kwargs

        def VoiceActivityDetector(cfg, buffer_size_in_seconds=120.0):
            v = _FakeSileroVAD(cfg, buffer_size_in_seconds=buffer_size_in_seconds)
            outer.vad_instances.append(v)
            return v

        self.OfflineRecognizer = OfflineRecognizer
        self.SileroVadModelConfig = SileroVadModelConfig
        self.VadModelConfig = VadModelConfig
        self.VoiceActivityDetector = VoiceActivityDetector


def test_parakeet_tokens_to_words_and_vad_backend(tmp_path):
    # SentencePiece '▁' word reconstruction with Finnish UTF-8 chars & offset
    words = tokens_to_words(
        ["\u2581Ter", "ve,", "\u2581t\u00e4m\u00e4", "\u2581on", "\u2581testi."],
        [0.10, 0.22, 0.50, 0.90, 1.15],
        offset_sec=2.0,
        segment_end_sec=3.6,
    )
    assert [(w.word, w.start, w.end) for w in words] == [
        ("Terve,", 2.1, 2.5),
        ("tämä", 2.5, 2.9),
        ("on", 2.9, 3.15),
        ("testi.", 3.15, 3.6),
    ]

    model_dir = tmp_path / "parakeet-tdt-0.6b-v3-int8"
    model_dir.mkdir()
    vad_path = tmp_path / "silero_vad.onnx"
    vad_path.write_bytes(b"vad")

    fake_sherpa = _FakeSherpaModule(
        responses=[
            (
                "Terve, tämä on testi.",
                [
                    "\u2581Ter",
                    "ve,",
                    "\u2581t\u00e4m\u00e4",
                    "\u2581on",
                    "\u2581testi.",
                ],
                [0.05, 0.12, 0.25, 0.45, 0.60],
            ),
            (
                "Second VAD utterance.",
                ["\u2581Second", "\u2581VAD", "\u2581utterance."],
                [0.10, 0.40, 0.70],
            ),
        ]
    )
    svc = ParakeetASRBackend(
        model_dir,
        vad_model_path=vad_path,
        num_threads=4,
        direct_decode_max_sec=25.0,
        sherpa_module=fake_sherpa,
    )

    # Short audio (<= 25s) decodes directly without creating a VAD instance
    short_wav = _make_sine_wav(duration_sec=0.4, sample_rate=16000)
    res_short = svc.transcribe(short_wav, filename="short.wav", language="fi")
    assert len(fake_sherpa.from_transducer_kwargs) == 1
    assert fake_sherpa.from_transducer_kwargs[0]["model_type"] == "nemo_transducer"
    assert fake_sherpa.from_transducer_kwargs[0]["num_threads"] == 4
    assert fake_sherpa.from_transducer_kwargs[0]["provider"] == "cpu"
    assert len(fake_sherpa.vad_instances) == 0
    assert res_short.text == "Terve, tämä on testi."
    assert res_short.language == "auto"
    assert res_short.backend == "parakeet"
    assert len(res_short.segments) == 1
    assert len(res_short.segments[0].words) == 4

    # Long audio (> 25s) creates a fresh Silero VAD, drains vad.front property, and calls vad.flush()
    long_pcm = np.zeros(16000 * 26, dtype=np.float32)
    res_long = svc.transcribe_pcm(long_pcm)
    assert len(fake_sherpa.vad_instances) == 1
    assert fake_sherpa.vad_instances[0].flushed is True
    assert len(res_long.segments) >= 2
    assert "Second VAD utterance." in res_long.text


def test_parakeet_config_transcriptions_granularities_and_websocket_stream(tmp_path):
    m_path = tmp_path / "qwen4b.rkllm"
    m_path.write_bytes(b"rkllm")
    p_dir = tmp_path / "parakeet-tdt-0.6b-v3-int8"
    p_dir.mkdir()
    vad_path = tmp_path / "silero_vad.onnx"
    vad_path.write_bytes(b"vad")

    cfg_path = tmp_path / "rkllm.toml"
    cfg_path.write_text(
        """
[server]
asr_backend = "parakeet"
asr_model_dir = "./parakeet-tdt-0.6b-v3-int8"
asr_vad_model = "./silero_vad.onnx"
asr_num_threads = 4
asr_max_concurrent = 1
asr_max_upload_mb = 50
asr_max_duration_sec = 1800

[models."Qwen/Qwen3.5-4B"]
model = "./qwen4b.rkllm"
""",
        encoding="utf-8",
    )
    loaded = load_serve_config(cfg_path)
    assert loaded.asr_backend == "parakeet"
    assert loaded.asr_model_dir == str(p_dir.resolve())
    assert loaded.asr_vad_model == str(vad_path.resolve())
    assert loaded.asr_num_threads == 4
    assert loaded.asr_max_concurrent == 1
    assert loaded.asr_max_upload_mb == 50
    assert loaded.asr_max_duration_sec == pytest.approx(1800.0)

    fake_llm = MockStreamingRKLLMLib()
    fake_sherpa = _FakeSherpaModule(
        responses=[
            (
                "Paljonko kello on?",
                ["\u2581Paljonko", "\u2581kello", "\u2581on?"],
                [0.05, 0.35, 0.65],
            )
        ]
    )
    scfg = ServerConfig(
        model_path=str(m_path),
        model_name="Qwen/Qwen3.5-4B",
        api_key="parakeet-key",
        asr_backend="parakeet",
        asr_model_dir=str(p_dir),
        asr_vad_model=str(vad_path),
        asr_num_threads=4,
    )
    engine = RKLLMServerEngine(scfg, rkllm_lib=fake_llm, sherpa_module=fake_sherpa)
    app = create_app(engine)
    auth = {"Authorization": "Bearer parakeet-key"}
    wav = _make_sine_wav(duration_sec=0.3, sample_rate=16000)

    async def http_scenario(_unused):
        await engine.start_asr()
        # Unauthenticated /health hides detailed telemetry when api_key is set
        s_h_min, _, b_h_min = await asgi_request(app, "GET", "/health")
        assert s_h_min == 200
        assert "asr" not in json.loads(b_h_min)

        # Authenticated /health & /v1/models advertise Parakeet TDT
        s_h, _, b_h = await asgi_request(app, "GET", "/health", headers=auth)
        assert s_h == 200
        h = json.loads(b_h)
        assert h["asr"] is True
        assert h["asr_backend"] == "parakeet"
        assert h["asr_model"] == "parakeet-tdt-0.6b-v3"
        assert h["asr_stream"] is True

        s_m, _, b_m = await asgi_request(app, "GET", "/v1/models", headers=auth)
        assert s_m == 200
        model_ids = [m["id"] for m in json.loads(b_m)["data"]]
        assert "parakeet-tdt-0.6b-v3" in model_ids

        # Multipart with repeated timestamp_granularities[]=segment & word
        boundary = "----rkllmParakeetBoundary"
        mp_parts = [
            f'--{boundary}\r\nContent-Disposition: form-data; name="response_format"\r\n\r\nverbose_json\r\n'.encode(),
            f'--{boundary}\r\nContent-Disposition: form-data; name="timestamp_granularities[]"\r\n\r\nsegment\r\n'.encode(),
            f'--{boundary}\r\nContent-Disposition: form-data; name="timestamp_granularities[]"\r\n\r\nword\r\n'.encode(),
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="kello.wav"\r\nContent-Type: audio/wav\r\n\r\n'.encode()
            + wav
            + b"\r\n",
            f"--{boundary}--\r\n".encode(),
        ]
        s_tr, _, b_tr = await _asgi_raw_request(
            app,
            "POST",
            "/v1/audio/transcriptions",
            headers={
                **auth,
                "Content-Type": f"multipart/form-data; boundary={boundary}",
            },
            raw_body=b"".join(mp_parts),
        )
        assert s_tr == 200, b_tr.decode("utf-8", errors="replace")
        data = json.loads(b_tr)
        assert data["text"] == "Paljonko kello on?"
        assert data["language"] == "auto"
        assert len(data["segments"]) == 1
        assert [w["word"] for w in data["words"]] == ["Paljonko", "kello", "on?"]

        # Unsupported response_format returns 400
        s_bad, _, _ = await asgi_request(
            app,
            "POST",
            "/v1/audio/transcriptions",
            headers=auth,
            json_body={
                "audio_base64": base64.b64encode(wav).decode("ascii"),
                "response_format": "xml",
            },
        )
        assert s_bad == 400

    run_with_engine(engine, http_scenario)

    # WebSocket /v1/audio/stream via Starlette TestClient
    from starlette.testclient import TestClient

    engine_ws = RKLLMServerEngine(scfg, rkllm_lib=fake_llm, sherpa_module=fake_sherpa)
    app_ws = create_app(engine_ws)
    with TestClient(app_ws) as client:
        # Missing auth or deprecated ?api_key= query-param auth is rejected
        with pytest.raises(Exception):
            with client.websocket_connect("/v1/audio/stream") as ws:
                ws.send_bytes(b"\x00\x00")
                err_msg = ws.receive_json()
                assert err_msg.get("type") == "error"
                ws.receive_json()
        with pytest.raises(Exception):
            with client.websocket_connect("/v1/audio/stream?api_key=parakeet-key") as ws:
                ws.receive_json()

        # Authorized stream (Bearer header) sends pcm_s16le frames + {"type": "eof"}
        pcm_s16 = struct.pack("<512h", *([1000] * 512))
        with client.websocket_connect("/v1/audio/stream", headers=auth) as ws:
            ws.send_bytes(pcm_s16)
            ws.send_json({"type": "eof"})
            final_msg = ws.receive_json()
            assert final_msg["type"] == "final"
            assert final_msg["text"] == "Paljonko kello on?"
            assert [w["word"] for w in final_msg["words"]] == [
                "Paljonko",
                "kello",
                "on?",
            ]
            done_msg = ws.receive_json()
            assert done_msg["type"] == "done"

        # Single-use ticket auth (POST /v1/audio/stream/ticket -> ?ticket=...)
        t_resp = client.post("/v1/audio/stream/ticket", headers=auth)
        assert t_resp.status_code == 200
        ticket = t_resp.json()["ticket"]
        with client.websocket_connect(f"/v1/audio/stream?ticket={ticket}") as ws:
            ws.send_bytes(pcm_s16)
            ws.send_json({"type": "eof"})
            assert ws.receive_json()["type"] == "final"
            assert ws.receive_json()["type"] == "done"
        with pytest.raises(Exception):
            with client.websocket_connect(f"/v1/audio/stream?ticket={ticket}"):
                pass

        # First-frame auth message {"type": "auth", "api_key": ...}
        with client.websocket_connect("/v1/audio/stream") as ws:
            ws.send_json({"type": "auth", "api_key": "parakeet-key"})
            assert ws.receive_json()["type"] == "auth_ok"
            ws.send_bytes(pcm_s16)
            ws.send_json({"type": "eof"})
            assert ws.receive_json()["type"] == "final"
            assert ws.receive_json()["type"] == "done"


def test_batch_image_metadata_downloads_zip_stateless_embed_and_ttl(tmp_path):
    from PIL import Image
    from rkllm.describe import read_existing_exif_description
    import io
    import zipfile

    m_path = tmp_path / "qwen4b.rkllm"
    m_path.write_bytes(b"rkllm")
    v_path = tmp_path / "qwen4b-vision.rknn"
    v_path.write_bytes(b"rknn")

    fake_llm = MockStreamingRKLLMLib(
        responses=[
            '{"title": "Red Lighthouse", "description": "A red lighthouse on a rocky shore.", "keywords": ["lighthouse", "coast", "sea"]}',
            '{"title": "Blue Boat", "description": "A small blue boat on calm water.", "keywords": ["boat", "water"]}',
        ]
    )

    scfg = ServerConfig(
        model_path=str(m_path),
        model_name="Qwen/Qwen3.5-4B",
        vision_model_path=str(v_path),
        api_key="meta-key",
        enable_batches=True,
        batches_dir=str(tmp_path / "batches"),
        batches_ttl_hours=1.0,
        batches_upload_ttl_hours=0.5,
    )
    engine = RKLLMServerEngine(
        scfg,
        rkllm_lib=fake_llm,
        rknn_lib=MockRKNNLib(width=32, height=32, tokens=2, channels=2, n_outputs=1),
    )
    app = create_app(engine)
    auth = {"Authorization": "Bearer meta-key"}

    jpeg_buf = io.BytesIO()
    Image.new("RGB", (16, 16), (200, 40, 40)).save(jpeg_buf, format="JPEG")
    jpeg_bytes = jpeg_buf.getvalue()

    bmp_buf = io.BytesIO()
    Image.new("RGB", (16, 16), (40, 80, 200)).save(bmp_buf, format="BMP")
    bmp_bytes = bmp_buf.getvalue()

    async def scenario(_unused):
        # Unauthenticated /health hides image_metadata when api_key is set
        s_h_min, _, b_h_min = await asgi_request(app, "GET", "/health")
        assert s_h_min == 200
        assert "image_metadata" not in json.loads(b_h_min)

        # Authenticated /health advertises image_metadata backend and writable_formats
        s_h, _, b_h = await asgi_request(app, "GET", "/health", headers=auth)
        assert s_h == 200
        h = json.loads(b_h)
        assert "image_metadata" in h
        assert "jpeg" in h["image_metadata"]["writable_formats"]
        assert "png" in h["image_metadata"]["writable_formats"]
        assert "webp" in h["image_metadata"]["writable_formats"]
        assert "bmp" not in h["image_metadata"]["writable_formats"]
        assert "dng" not in h["image_metadata"]["writable_formats"]

        # Create a describe_images batch with 1 writable JPEG + 1 non-writable BMP
        mgr = engine.batch_manager
        assert mgr is not None
        manifest = mgr.create_batch(
            preset="describe_images",
            model="Qwen/Qwen3.5-4B",
            title="Harbor Photos",
        )
        bid = manifest["batch_id"]
        it_jpg = mgr.add_item(
            bid, filename="lighthouse.jpg", raw_bytes=jpeg_bytes, mime_type="image/jpeg"
        )
        it_bmp = mgr.add_item(
            bid, filename="boat.bmp", raw_bytes=bmp_bytes, mime_type="image/bmp"
        )
        assert it_jpg["detected_kind"] == "image"
        assert it_jpg["detected_format"] == "jpeg"
        assert it_bmp["detected_kind"] == "image"
        assert it_bmp["detected_format"] == "bmp"

        # Before completion, downloading with metadata returns 409
        s_pre, _, _ = await asgi_request(
            app,
            "GET",
            f"/v1/batches/{bid}/items/{it_jpg['item_id']}/with-metadata",
            headers=auth,
        )
        assert s_pre == 409

        # Mark both completed with structured results
        mgr.complete_item(
            bid,
            it_jpg["item_id"],
            raw_text='{"title":"Red Lighthouse","description":"A red lighthouse on a rocky shore.","keywords":["lighthouse","coast"]}',
            parsed={
                "title": "Red Lighthouse",
                "description": "A red lighthouse on a rocky shore.",
                "keywords": ["lighthouse", "coast"],
            },
        )
        mgr.complete_item(
            bid,
            it_bmp["item_id"],
            raw_text='{"title":"Blue Boat","description":"A small blue boat on calm water.","keywords":["boat","water"]}',
            parsed={
                "title": "Blue Boat",
                "description": "A small blue boat on calm water.",
                "keywords": ["boat", "water"],
            },
        )

        # GET /v1/batches/{bid} reports per-item metadata_download_supported accurately
        s_det, _, b_det = await asgi_request(app, "GET", f"/v1/batches/{bid}", headers=auth)
        assert s_det == 200
        detail = json.loads(b_det)
        items_by_name = {it["filename"]: it for it in detail["items"]}
        assert items_by_name["lighthouse.jpg"]["metadata_download_supported"] is True
        assert items_by_name["lighthouse.jpg"]["metadata_download_reason"] is None
        assert items_by_name["boat.bmp"]["metadata_download_supported"] is False
        assert items_by_name["boat.bmp"]["metadata_download_reason"] == "format_unsupported"

        # Per-item download for JPEG returns pixel-lossless file with updated metadata
        s_dl, h_dl, b_dl = await asgi_request(
            app,
            "GET",
            f"/v1/batches/{bid}/items/{it_jpg['item_id']}/with-metadata",
            headers=auth,
        )
        assert s_dl == 200
        dl_headers = {k.lower(): v for k, v in h_dl.items()}
        assert "attachment" in dl_headers.get("content-disposition", "")
        assert "lighthouse.jpg" in dl_headers.get("content-disposition", "")
        assert dl_headers.get("cache-control") == "no-store"
        assert dl_headers.get("x-content-type-options") == "nosniff"
        assert dl_headers.get("x-rkllm-metadata-backend") in ("builtin", "exiftool")
        out_jpg = tmp_path / "dl_lighthouse.jpg"
        out_jpg.write_bytes(b_dl)
        assert read_existing_exif_description(out_jpg) == "A red lighthouse on a rocky shore."
        with Image.open(io.BytesIO(jpeg_bytes)) as im0, Image.open(io.BytesIO(b_dl)) as im1:
            assert im0.tobytes() == im1.tobytes()

        # Per-item download for BMP returns 415
        s_bmp, _, _ = await asgi_request(
            app,
            "GET",
            f"/v1/batches/{bid}/items/{it_bmp['item_id']}/with-metadata",
            headers=auth,
        )
        assert s_bmp == 415

        # Export format=images-zip returns ZIP_STORED with updated JPEG + original BMP + BMP XMP sidecar + report
        s_zip, h_zip, b_zip = await asgi_request(
            app, "GET", f"/v1/batches/{bid}/export?format=images-zip", headers=auth
        )
        assert s_zip == 200
        with zipfile.ZipFile(io.BytesIO(b_zip), "r") as zf:
            names = set(zf.namelist())
            assert "lighthouse.jpg" in names
            assert "boat.bmp" in names
            assert "boat.bmp.xmp" in names
            assert "_metadata_report.txt" in names
            assert zf.getinfo("lighthouse.jpg").compress_type == zipfile.ZIP_STORED
            zip_jpg = tmp_path / "zip_lighthouse.jpg"
            zip_jpg.write_bytes(zf.read("lighthouse.jpg"))
            assert read_existing_exif_description(zip_jpg) == "A red lighthouse on a rocky shore."

        # Temp export file was cleaned up immediately by BackgroundTask
        exports_tmp = mgr.batches_dir / ".exports_tmp"
        assert not list(exports_tmp.glob("*.zip"))

        # Stateless POST /v1/tools/embed-image-metadata works for JPEG and rejects BMP (415) & missing auth (401)
        boundary = "----rkllmEmbedMetaBoundary"
        mp_jpg = b"".join(
            [
                f'--{boundary}\r\nContent-Disposition: form-data; name="description"\r\n\r\nChat photo caption.\r\n'.encode(),
                f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="chat.jpg"\r\nContent-Type: image/jpeg\r\n\r\n'.encode()
                + jpeg_bytes
                + b"\r\n",
                f"--{boundary}--\r\n".encode(),
            ]
        )
        s_unauth, _, _ = await _asgi_raw_request(
            app,
            "POST",
            "/v1/tools/embed-image-metadata",
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
            raw_body=mp_jpg,
        )
        assert s_unauth == 401

        s_em, h_em, b_em = await _asgi_raw_request(
            app,
            "POST",
            "/v1/tools/embed-image-metadata",
            headers={**auth, "Content-Type": f"multipart/form-data; boundary={boundary}"},
            raw_body=mp_jpg,
        )
        assert s_em == 200
        em_jpg = tmp_path / "em_chat.jpg"
        em_jpg.write_bytes(b_em)
        assert read_existing_exif_description(em_jpg) == "Chat photo caption."

        mp_bmp = b"".join(
            [
                f'--{boundary}\r\nContent-Disposition: form-data; name="description"\r\n\r\nBMP caption.\r\n'.encode(),
                f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="chat.bmp"\r\nContent-Type: image/bmp\r\n\r\n'.encode()
                + bmp_bytes
                + b"\r\n",
                f"--{boundary}--\r\n".encode(),
            ]
        )
        s_em_bmp, _, _ = await _asgi_raw_request(
            app,
            "POST",
            "/v1/tools/embed-image-metadata",
            headers={**auth, "Content-Type": f"multipart/form-data; boundary={boundary}"},
            raw_body=mp_bmp,
        )
        assert s_em_bmp == 415

        # TTL enforcement: paused batches, completed batches, and orphaned .exports_tmp files all expire
        paused_m = mgr.create_batch(
            preset="describe_images",
            model="Qwen/Qwen3.5-4B",
            title="Paused Batch",
        )
        p_bid = paused_m["batch_id"]
        mgr.add_item(p_bid, filename="p.jpg", raw_bytes=jpeg_bytes, mime_type="image/jpeg")
        mgr.start_batch(p_bid)
        paused_after = mgr.pause_batch(p_bid)
        assert paused_after["status"] == "paused"
        assert paused_after["expires_at"] is not None

        # Create a stale orphan file inside .exports_tmp
        exports_tmp.mkdir(parents=True, exist_ok=True)
        stale_export = exports_tmp / "orphan-export.zip"
        stale_export.write_bytes(b"stale")

        future_now = time.time() + 7200.0
        reaped = mgr.cleanup(now=future_now)
        assert reaped["expired_batches"] >= 2  # both completed + paused reaped!
        assert reaped["orphans_removed"] >= 1
        assert not (mgr.batches_dir / bid).exists()
        assert not (mgr.batches_dir / p_bid).exists()
        assert not stale_export.exists()

    run_with_engine(engine, scenario)
