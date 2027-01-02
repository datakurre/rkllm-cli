from pathlib import Path
from rkllm.config import load_serve_config
from rkllm.server import create_app
from rkllm.server import RKLLMServerEngine
from rkllm.server import ServerConfig
from rkllm.tts import DEFAULT_TTS_SAMPLE_RATE
from rkllm.tts import detect_tts_language
from rkllm.tts import normalize_tts_language
from rkllm.tts import PhononTTSBackend
from rkllm.tts import split_sentences
from rkllm.tts import strip_for_speech
from rkllm.tts import TTSError
from test_server import asgi_request
from test_server import MockStreamingRKLLMLib
import asyncio
import json
import numpy as np
import pytest


class _FakePhononEngine:
    def __init__(self, model_ref: str, *, lang: str, quant: str):
        self.model_ref = model_ref
        self.lang = lang
        self.quant = quant
        self.voices = [f"{lang}-0", f"{lang}-1"]
        self.added_voices: list[tuple[str, str]] = []
        self.calls: list[tuple[str, dict]] = []
        self.conditions_history: list[dict] = []
        self.reject_duration_delta: bool = False
        self.stream_closes: int = 0

    def add_voice(self, name: str, path: str) -> None:
        self.added_voices.append((name, path))
        self.voices.append(name)

    def set_conditions(self, conditions: dict) -> None:
        if self.reject_duration_delta and "duration_delta" in conditions:
            raise ValueError("unknown condition: duration_delta")
        self.conditions_history.append(dict(conditions))

    def stream(
        self,
        text: str,
        *,
        voice: str | None = None,
        temperature: float | None = None,
        seed: int | None = None,
        cfg_coef: float | None = None,
    ):
        self.calls.append(
            (
                text,
                {
                    k: v
                    for k, v in (
                        ("voice", voice),
                        ("temperature", temperature),
                        ("seed", seed),
                        ("cfg_coef", cfg_coef),
                    )
                    if v is not None
                },
            )
        )
        n = max(480, min(4800, len(text) * 80))
        t = np.arange(n, dtype=np.float32) / float(DEFAULT_TTS_SAMPLE_RATE)
        tone = (0.25 * np.sin(2.0 * np.pi * 330.0 * t)).astype(np.float32)
        mid = n // 2
        parent = self

        class _ClosableStream:
            def __init__(self):
                self._chunks = iter((tone[:mid], tone[mid:]))

            def __iter__(self):
                return self._chunks

            def __next__(self):
                return next(self._chunks)

            def close(self) -> None:
                parent.stream_closes += 1

        return _ClosableStream()


class _FakePhononModule:
    def __init__(self):
        self.created: list[_FakePhononEngine] = []

    def TTS(self, model_ref: str, *, lang: str = "en", quant: str = "q8") -> _FakePhononEngine:
        eng = _FakePhononEngine(model_ref, lang=lang, quant=quant)
        self.created.append(eng)
        return eng


def test_strip_for_speech_and_sentences():
    raw = (
        "<think>internal reasoning</think>\n"
        "## Title\n"
        "See [docs](https://example.com) and run `rkllm serve`.\n"
        "```python\nprint(1)\n```\n"
        "First sentence here! Second sentence here? Third."
    )
    cleaned = strip_for_speech(raw, strip_reasoning=True)
    assert "internal reasoning" not in cleaned
    assert "print(1)" not in cleaned
    assert "https://example.com" not in cleaned
    assert "docs" in cleaned
    assert "First sentence here!" in cleaned

    parts = split_sentences("One. Two! Three? " + ("word " * 60), max_chars=80)
    assert len(parts) >= 3
    assert all(len(p) <= 80 for p in parts)


def test_detect_tts_language():
    assert detect_tts_language("Hyvää huomenta ja tervetuloa!", ["en", "fi"]) == "fi"
    assert detect_tts_language("Tervetuloa uutisiin. Suomi voitti kultaa.", ["en", "fi"]) == "fi"
    assert detect_tts_language("Hei, kuka olet?", ["en", "fi"]) == "fi"
    assert detect_tts_language("The quick brown fox jumps over the lazy dog.", ["en", "fi"]) == "en"
    assert detect_tts_language("Come on!", ["en", "fi"]) == "en"
    assert detect_tts_language("Turn on the light.", ["en", "fi"]) == "en"
    assert detect_tts_language("12345", ["fi"], default="en") == "fi"

    assert normalize_tts_language("fi-FI") == "fi"
    assert normalize_tts_language("fi_FI") == "fi"
    assert normalize_tts_language("Finnish") == "fi"
    assert normalize_tts_language("suomi") == "fi"
    assert normalize_tts_language("en-US") == "en"
    assert normalize_tts_language("auto") == "auto"
    assert normalize_tts_language(None) == "auto"


def test_phonon_backend_finnish_and_english_auto_routing(tmp_path):
    fake_mod = _FakePhononModule()
    en_dir = tmp_path / "phonon-40m-en"
    fi_dir = tmp_path / "phonon-40m-fi"
    en_dir.mkdir()
    fi_dir.mkdir()

    be = PhononTTSBackend(
        models={"en": str(en_dir), "fi": str(fi_dir)},
        default_lang="auto",
        quant="q8",
        offline=True,
        ptts_module=fake_mod,
    )

    be.synthesize_bytes("Hyvää iltaa ja tervetuloa lähetykseen!", response_format="wav")
    be.synthesize_bytes("Tervetuloa uutisiin. Suomi voitti kultaa.", language="auto", response_format="wav")
    be.synthesize_bytes("Kello on kaksitoista.", language="fi-FI", response_format="wav")
    be.synthesize_bytes("Hyvää yötä.", language="Finnish", response_format="wav")
    be.synthesize_bytes("Good evening and welcome to the broadcast.", response_format="wav")

    by_lang = {eng.lang: eng for eng in fake_mod.created}
    assert set(by_lang.keys()) == {"en", "fi"}
    assert by_lang["fi"].model_ref == str(fi_dir)
    assert by_lang["en"].model_ref == str(en_dir)
    assert len(by_lang["fi"].calls) == 5
    assert len(by_lang["en"].calls) == 1


def test_phonon_backend_lazy_singleton_custom_voice_and_offline(tmp_path):
    fake_mod = _FakePhononModule()
    en_dir = tmp_path / "phonon-en"
    en_dir.mkdir()
    voice_file = tmp_path / "narrator.safetensors"
    voice_file.write_bytes(b"stub-safetensors")

    be = PhononTTSBackend(
        models={"en": str(en_dir)},
        default_lang="en",
        quant="q8",
        default_voice="en-0",
        custom_voices={"narrator": str(voice_file)},
        max_chars=500,
        offline=True,
        ptts_module=fake_mod,
    )
    assert fake_mod.created == []

    wav_bytes, mtype, sr = be.synthesize_bytes("Hello world!", voice="narrator", speed=1.2, response_format="wav")
    assert sr == DEFAULT_TTS_SAMPLE_RATE
    assert mtype == "audio/wav"
    assert wav_bytes[:4] == b"RIFF"
    assert wav_bytes[8:12] == b"WAVE"
    assert len(fake_mod.created) == 1
    assert fake_mod.created[0].added_voices == [("narrator", str(voice_file))]
    # duration_delta was applied via set_conditions() and reset to {} afterwards
    assert {"duration_delta": -0.08} in fake_mod.created[0].conditions_history
    assert fake_mod.created[0].conditions_history[-1] == {}
    assert fake_mod.created[0].stream_closes >= 1

    # Checkpoints that reject duration_delta condition still synthesize cleanly
    fake_mod.created[0].reject_duration_delta = True
    pcm_delta = be.synth_float32("Slow reading test.", duration_delta=0.16)
    assert len(pcm_delta) > 0
    fake_mod.created[0].reject_duration_delta = False

    # Reuses singleton on subsequent calls
    pcm_bytes, pcm_mtype, _ = be.synthesize_bytes("Another turn.", response_format="pcm")
    assert pcm_mtype.startswith("audio/pcm")
    assert len(pcm_bytes) > 0
    assert len(pcm_bytes) % 2 == 0
    assert len(fake_mod.created) == 1

    # Encode via real Nix ffmpeg-headless
    opus_bytes, opus_mtype, _ = be.synthesize_bytes("Opus test line.", response_format="opus")
    assert opus_mtype == "audio/ogg"
    assert opus_bytes[:4] == b"OggS"

    mp3_bytes, mp3_mtype, _ = be.synthesize_bytes("MP3 test line.", response_format="mp3")
    assert mp3_mtype == "audio/mpeg"
    assert len(mp3_bytes) > 100

    # Validation guards
    with pytest.raises(TTSError) as exc_empty:
        be.synthesize_bytes("<think>only thoughts</think>")
    assert exc_empty.value.status_code == 400

    with pytest.raises(TTSError) as exc_long:
        be.synthesize_bytes("a" * 501)
    assert exc_long.value.status_code == 400

    # Remote hf:// URI blocked in offline mode
    remote_be = PhononTTSBackend(
        models={"en": "hf://Gradium/Phonon-EN-US-0.4"},
        offline=True,
        ptts_module=fake_mod,
    )
    with pytest.raises(TTSError) as exc_off:
        remote_be.load_all()
    assert exc_off.value.status_code == 403


def test_tts_config_toml_parsing(tmp_path):
    voice_path = tmp_path / "voices" / "hero.safetensors"
    voice_path.parent.mkdir(parents=True)
    voice_path.write_bytes(b"v")
    local_tts = tmp_path / "local-fi"
    local_tts.mkdir()
    model_file = tmp_path / "demo.rkllm"
    model_file.write_bytes(b"m")

    cfg_file = tmp_path / "serve.toml"
    cfg_file.write_text(
        f"""
[server]
tts_backend = "phonon"
tts_default_lang = "fi"
tts_quant = "q8"
tts_default_voice = "hero"
tts_max_concurrent = 2
tts_max_chars = 2048

[server.tts_models]
en = "hf://Gradium/Phonon-EN-US-0.4"
fi = "./local-fi"

[server.tts_voices]
hero = "./voices/hero.safetensors"

[models.demo]
model_path = "./demo.rkllm"
chat_template = "chatml"
""",
        encoding="utf-8",
    )
    cfg = load_serve_config(str(cfg_file))
    assert cfg.tts_backend == "phonon"
    assert cfg.tts_default_lang == "fi"
    assert cfg.tts_quant == "q8"
    assert cfg.tts_default_voice == "hero"
    assert cfg.tts_max_concurrent == 2
    assert cfg.tts_max_chars == 2048
    assert cfg.tts_models["en"] == "hf://Gradium/Phonon-EN-US-0.4"
    assert cfg.tts_models["fi"] == str(local_tts.resolve())
    assert cfg.tts_voices["hero"] == str(voice_path.resolve())


def test_tts_server_endpoints(tmp_path):
    fake_mod = _FakePhononModule()
    en_dir = tmp_path / "en"
    en_dir.mkdir()
    cfg = ServerConfig(
        model_path=str(tmp_path / "m.rkllm"),
        model_name="demo",
        tts_backend="phonon",
        tts_models={"en": str(en_dir)},
        tts_quant="q8",
        api_key="secret-key",
        persist_jobs=False,
        persist_bookmarks=False,
        enable_batches=False,
    )
    mock_lib = MockStreamingRKLLMLib([[b"Hello!"]])
    engine = RKLLMServerEngine(
        cfg,
        rkllm_lib=mock_lib,
        model_resolver=lambda p, *_: (p, True),
        ptts_module=fake_mod,
    )
    app = create_app(engine)

    async def _exercise():
        engine.start()
        try:
            st, _hdrs, body = await asgi_request(
                app,
                "GET",
                "/health",
                headers={"authorization": "Bearer secret-key"},
            )
            assert st == 200
            h = json.loads(body)
            assert h["tts"] is True
            assert h["tts_backend"] == "phonon"
            assert h["tts_languages"] == ["en"]
            assert h["radio"] is True

            # Auth enforced
            st, _hdrs, _ = await asgi_request(
                app,
                "POST",
                "/v1/audio/speech",
                json_body={"input": "Hello"},
            )
            assert st == 401

            # Same-origin enforced
            st, _hdrs, _ = await asgi_request(
                app,
                "POST",
                "/v1/audio/speech",
                headers={
                    "authorization": "Bearer secret-key",
                    "sec-fetch-site": "cross-site",
                },
                json_body={"input": "Hello"},
            )
            assert st == 403

            # WAV synthesis
            st, hdrs, wav_body = await asgi_request(
                app,
                "POST",
                "/v1/audio/speech",
                headers={"authorization": "Bearer secret-key"},
                json_body={"input": "<think>hi</think>Good evening!", "response_format": "wav"},
            )
            assert st == 200
            assert wav_body[:4] == b"RIFF"
            assert hdrs.get("x-audio-sample-rate") == str(DEFAULT_TTS_SAMPLE_RATE)

            # PCM streaming
            st, hdrs, pcm_body = await asgi_request(
                app,
                "POST",
                "/v1/audio/speech",
                headers={"authorization": "Bearer secret-key"},
                json_body={"input": "Stream test.", "response_format": "pcm"},
            )
            assert st == 200
            assert len(pcm_body) > 0 and len(pcm_body) % 2 == 0
            assert hdrs.get("x-audio-format") == "s16le"

            # Unsupported format
            st, _hdrs, _ = await asgi_request(
                app,
                "POST",
                "/v1/audio/speech",
                headers={"authorization": "Bearer secret-key"},
                json_body={"input": "Test", "response_format": "aac"},
            )
            assert st == 400
        finally:
            engine.stop()

    asyncio.run(_exercise())


def test_tts_endpoint_returns_503_when_unconfigured(tmp_path):
    cfg = ServerConfig(
        model_path=str(tmp_path / "m.rkllm"),
        model_name="demo",
        persist_jobs=False,
        persist_bookmarks=False,
        enable_batches=False,
    )
    mock_lib = MockStreamingRKLLMLib([[b"ok"]])
    engine = RKLLMServerEngine(
        cfg,
        rkllm_lib=mock_lib,
        model_resolver=lambda p, *_: (p, True),
    )
    app = create_app(engine)

    async def _exercise():
        engine.start()
        try:
            st, _hdrs, _ = await asgi_request(
                app,
                "POST",
                "/v1/audio/speech",
                json_body={"input": "hello"},
            )
            assert st == 503
        finally:
            engine.stop()

    asyncio.run(_exercise())
