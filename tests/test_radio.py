from rkllm.cli import cli
from rkllm.radio import add_qrn_crackle
from rkllm.radio import am_tuning_sweep
from rkllm.radio import build_am_ffmpeg_args
from rkllm.radio import build_fallback_radio_script
from rkllm.radio import interval_chime
from rkllm.radio import master_am_broadcast
from rkllm.radio import MAX_RADIO_SEGMENTS
from rkllm.radio import parse_radio_script
from rkllm.radio import RadioConfig
from rkllm.radio import RadioError
from rkllm.radio import SAMPLE_RATE
from rkllm.radio import stitch_clean_program
from rkllm.radio import time_pips
from rkllm.server import create_app
from rkllm.server import RKLLMServerEngine
from rkllm.server import ServerConfig
from test_server import asgi_request
from test_server import MockStreamingRKLLMLib
from test_tts import _FakePhononModule
from typer.testing import CliRunner
import asyncio
import io
import json
import numpy as np
import pytest
import zipfile


def test_radio_dsp_cues_and_script_parsing():
    pips = time_pips()
    chime = interval_chime()
    sweep = am_tuning_sweep(1.5)
    assert pips.dtype == np.float32 and len(pips) > SAMPLE_RATE
    assert chime.dtype == np.float32 and len(chime) > SAMPLE_RATE
    assert sweep.dtype == np.float32 and len(sweep) == int(1.5 * SAMPLE_RATE)

    crackle = add_qrn_crackle(np.zeros(SAMPLE_RATE * 2, dtype=np.float32), density_per_sec=4.0)
    assert float(np.max(np.abs(crackle))) > 0.0

    fenced = '```json\n{"title": "Evening", "language": "en", "segments": [{"type": "speech", "role": "announcer", "text": "Good evening."}]}\n```'
    parsed = parse_radio_script(fenced)
    assert parsed["title"] == "Evening"
    assert len(parsed["segments"]) == 1

    # Segment cap enforced
    many = [{"type": "pause", "seconds": 0.1} for _ in range(MAX_RADIO_SEGMENTS + 15)]
    capped = parse_radio_script(json.dumps({"segments": many}))
    assert len(capped["segments"]) == MAX_RADIO_SEGMENTS

    fb = build_fallback_radio_script("Test station bulletin for listeners.", language="en", title="Test")
    assert fb["title"] == "Test"
    assert any(s.get("type") == "speech" for s in fb["segments"])

    fb_auto = build_fallback_radio_script("Hyvää iltaa kuuntelijat.", language="auto")
    assert fb_auto["language"] == "auto"


def test_radio_stitch_and_ffmpeg_mastering():
    cfg = RadioConfig(preset="am_night", output_format="ogg", language="en")
    script = {
        "title": "Shipping",
        "language": "en",
        "segments": [
            {"type": "tuning", "seconds": 0.6},
            {"type": "pips"},
            {"type": "speech", "role": "announcer", "duration_delta": 0.15, "text": "North Sea shipping forecast."},
            {"type": "chime"},
        ],
    }

    def _mock_synth(text: str, lang: str, voice: str | None, delta: float) -> np.ndarray:
        t = np.arange(int(0.4 * SAMPLE_RATE), dtype=np.float32) / float(SAMPLE_RATE)
        return (0.2 * np.sin(2.0 * np.pi * 220.0 * t)).astype(np.float32)

    clean = stitch_clean_program(script, _mock_synth, cfg)
    assert len(clean) > SAMPLE_RATE

    args_day = build_am_ffmpeg_args("in.wav", "out.mp3", preset="am_day", output_format="mp3")
    assert "-c:a" in args_day and "libmp3lame" in args_day

    ogg_bytes, ogg_mime = master_am_broadcast(clean, preset="am_night", output_format="ogg")
    assert ogg_mime == "audio/ogg"
    assert ogg_bytes[:4] == b"OggS"

    mp3_bytes, mp3_mime = master_am_broadcast(clean, preset="am_day", output_format="mp3")
    assert mp3_mime == "audio/mpeg"
    assert len(mp3_bytes) > 100

    wav_bytes, wav_mime = master_am_broadcast(clean, preset="am_day", output_format="wav")
    assert wav_mime == "audio/wav"
    assert wav_bytes[:4] == b"RIFF"

    with pytest.raises(RadioError):
        build_am_ffmpeg_args("in.wav", "out.aac", preset="am_day", output_format="aac")


def test_radio_server_sync_and_background_endpoints(tmp_path):
    fake_mod = _FakePhononModule()
    en_dir = tmp_path / "en"
    en_dir.mkdir()
    script_json = json.dumps(
        {
            "title": "Evening Bulletin",
            "language": "en",
            "segments": [
                {"type": "pips"},
                {"type": "speech", "role": "announcer", "duration_delta": 0.14, "text": "Good evening listeners."},
                {"type": "chime"},
            ],
        }
    ).encode("utf-8")
    mock_lib = MockStreamingRKLLMLib([[script_json]])
    cfg = ServerConfig(
        model_path=str(tmp_path / "m.rkllm"),
        model_name="demo",
        tts_backend="phonon",
        tts_models={"en": str(en_dir)},
        api_key="radio-secret",
        jobs_dir=str(tmp_path / "jobs"),
        persist_jobs=True,
        persist_bookmarks=False,
        enable_batches=False,
    )
    engine = RKLLMServerEngine(
        cfg,
        rkllm_lib=mock_lib,
        model_resolver=lambda p, *_: (p, True),
        ptts_module=fake_mod,
    )
    app = create_app(engine)
    auth_hdr = {"content-type": "application/json", "authorization": "Bearer radio-secret"}

    async def _exercise():
        engine.start()
        try:
            # Auth check
            st, _, _ = await asgi_request(
                app,
                "POST",
                "/v1/audio/radio",
                json_body={"input": "Hello"},
            )
            assert st == 401

            # Sync with LLM rewrite
            st, hdrs, ogg_bytes = await asgi_request(
                app,
                "POST",
                "/v1/audio/radio",
                headers=auth_hdr,
                json_body={
                    "input": "Storm warning in the Baltic Sea.",
                    "preset": "am_night",
                    "response_format": "ogg",
                    "use_llm_rewrite": True,
                },
            )
            assert st == 200
            assert ogg_bytes[:4] == b"OggS"
            assert hdrs.get("x-radio-preset") == "am_night"
            assert len(mock_lib.runs) == 1

            # Sync without LLM rewrite (no NPU run added)
            st, _, wav_bytes = await asgi_request(
                app,
                "POST",
                "/v1/audio/radio",
                headers=auth_hdr,
                json_body={
                    "input": "Direct bulletin test.",
                    "preset": "am_day",
                    "response_format": "wav",
                    "use_llm_rewrite": False,
                },
            )
            assert st == 200
            assert wav_bytes[:4] == b"RIFF"
            assert len(mock_lib.runs) == 1

            # Async background radio job -> poll -> fetch audio -> delete
            st, _, job_body = await asgi_request(
                app,
                "POST",
                "/v1/audio/radio",
                headers=auth_hdr,
                json_body={
                    "input": "Background news bulletin.",
                    "preset": "am_night",
                    "response_format": "ogg",
                    "use_llm_rewrite": False,
                    "background": True,
                },
            )
            assert st == 202
            job_id = json.loads(job_body)["job_id"]

            for _ in range(100):
                st, _, poll_body = await asgi_request(
                    app,
                    "GET",
                    f"/v1/audio/radio/jobs/{job_id}",
                    headers={"authorization": "Bearer radio-secret"},
                )
                assert st == 200
                pdata = json.loads(poll_body)
                if pdata["status"] == "completed":
                    break
                assert pdata["status"] in ("queued", "running")
                await asyncio.sleep(0.05)
            else:
                pytest.fail("Background radio job did not complete in time")

            st, _, audio_data = await asgi_request(
                app,
                "GET",
                f"/v1/audio/radio/jobs/{job_id}/audio",
                headers={"authorization": "Bearer radio-secret"},
            )
            assert st == 200
            assert audio_data[:4] == b"OggS"

            st, _, del_body = await asgi_request(
                app,
                "DELETE",
                f"/v1/audio/radio/jobs/{job_id}",
                headers={"authorization": "Bearer radio-secret"},
            )
            assert st == 200
            assert json.loads(del_body)["deleted"] is True
        finally:
            await engine.shutdown_radio_jobs()
            engine.stop()

    asyncio.run(_exercise())


def test_radio_batch_preset_and_audio_zip(tmp_path):
    fake_mod = _FakePhononModule()
    en_dir = tmp_path / "en"
    en_dir.mkdir()
    script_json = json.dumps(
        {
            "title": "Batch Broadcast",
            "language": "en",
            "segments": [
                {"type": "pips"},
                {"type": "speech", "role": "announcer", "text": "Item processed cleanly."},
            ],
        }
    ).encode("utf-8")
    mock_lib = MockStreamingRKLLMLib([[script_json]])
    cfg = ServerConfig(
        model_path=str(tmp_path / "m.rkllm"),
        model_name="demo",
        tts_backend="phonon",
        tts_models={"en": str(en_dir)},
        batches_dir=str(tmp_path / "batches"),
        persist_jobs=False,
        persist_bookmarks=False,
        enable_batches=True,
    )
    engine = RKLLMServerEngine(
        cfg,
        rkllm_lib=mock_lib,
        model_resolver=lambda p, *_: (p, True),
        ptts_module=fake_mod,
    )
    app = create_app(engine)

    async def _exercise():
        engine.start()
        engine.start_batch_worker()
        try:
            st, _, body = await asgi_request(
                app,
                "POST",
                "/v1/batches",
                json_body={
                    "preset": "radio_program",
                    "title": "Evening Programs",
                    "language": "en",
                },
            )
            assert st == 201
            batch_id = json.loads(body)["batch_id"]

            from test_batches_asr import _asgi_raw_request
            from test_batches_asr import _make_multipart

            mp_body, mp_hdrs = _make_multipart(
                {},
                [("files", "bulletin.txt", "text/plain", b"Breaking weather bulletin for tomorrow.")],
            )
            st, _, item_body = await _asgi_raw_request(
                app,
                "POST",
                f"/v1/batches/{batch_id}/items",
                headers=mp_hdrs,
                raw_body=mp_body,
            )
            assert st in (200, 201)
            item_id = json.loads(item_body)["item_id"]

            st, _, _ = await asgi_request(app, "POST", f"/v1/batches/{batch_id}/start")
            assert st in (200, 201, 202)

            for _ in range(120):
                st, _, gbody = await asgi_request(app, "GET", f"/v1/batches/{batch_id}")
                assert st == 200
                bdata = json.loads(gbody)
                if bdata["status"] == "completed":
                    break
                assert bdata["status"] != "failed", bdata
                await asyncio.sleep(0.05)
            else:
                pytest.fail("radio_program batch did not finish in time")

            st, _, item_audio = await asgi_request(
                app,
                "GET",
                f"/v1/batches/{batch_id}/items/{item_id}/audio",
            )
            assert st == 200
            assert item_audio[:4] == b"OggS"

            st, _, zip_bytes = await asgi_request(
                app,
                "GET",
                f"/v1/batches/{batch_id}/export?format=audio-zip",
            )
            assert st == 200
            with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
                names = zf.namelist()
                assert names == ["bulletin.ogg"]
                assert zf.read("bulletin.ogg")[:4] == b"OggS"
        finally:
            await engine.shutdown_batches()
            engine.stop()

    asyncio.run(_exercise())


def test_radio_cli_command(tmp_path, monkeypatch):
    import urllib.request

    calls: list[tuple[str, str]] = []

    class _Resp:
        def __init__(self, status: int, data: bytes):
            self.status = status
            self._data = data

        def read(self, _n: int = -1) -> bytes:
            return self._data

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

    class _FakeOpener:
        def open(self, req, timeout=None):
            calls.append((req.get_method(), req.full_url))
            if req.full_url.endswith("/v1/audio/radio"):
                return _Resp(202, json.dumps({"job_id": "radio_0123456789abcdef"}).encode("utf-8"))
            if req.full_url.endswith("/v1/audio/radio/jobs/radio_0123456789abcdef"):
                return _Resp(200, json.dumps({"status": "completed"}).encode("utf-8"))
            if req.full_url.endswith("/v1/audio/radio/jobs/radio_0123456789abcdef/audio"):
                return _Resp(200, b"OggS-fake-broadcast")
            raise AssertionError(f"Unexpected URL: {req.full_url}")

    monkeypatch.setattr(urllib.request, "build_opener", lambda *_args, **_kw: _FakeOpener())
    out_file = tmp_path / "show.ogg"
    runner = CliRunner()
    res = runner.invoke(
        cli,
        [
            "radio",
            "Hello world",
            "--background",
            "-o",
            str(out_file),
            "--url",
            "http://127.0.0.1:8080",
        ],
    )
    assert res.exit_code == 0, res.output
    assert out_file.read_bytes() == b"OggS-fake-broadcast"
    assert len(calls) == 3


def test_radio_sweeps_stale_files_on_startup(tmp_path):
    fake_mod = _FakePhononModule()
    en_dir = tmp_path / "en"
    en_dir.mkdir()
    jobs_dir = tmp_path / "jobs"
    radio_dir = jobs_dir / "radio"
    radio_dir.mkdir(parents=True, exist_ok=True)
    stale_ogg = radio_dir / "radio_old123.ogg"
    stale_mp3 = radio_dir / "radio_old456.mp3"
    stale_ogg.write_bytes(b"stale-ogg")
    stale_mp3.write_bytes(b"stale-mp3")

    cfg = ServerConfig(
        model_path=str(tmp_path / "m.rkllm"),
        model_name="demo",
        jobs_dir=str(jobs_dir),
        persist_jobs=True,
        persist_bookmarks=False,
        enable_batches=False,
        tts_backend="phonon",
        tts_models={"en": str(en_dir)},
    )
    engine = RKLLMServerEngine(
        cfg,
        rkllm_lib=MockStreamingRKLLMLib([[b"ok"]]),
        model_resolver=lambda p, *_: (p, True),
        ptts_module=fake_mod,
    )
    engine.start()
    try:
        assert not stale_ogg.exists()
        assert not stale_mp3.exists()
    finally:
        engine.stop()


def test_radio_finnish_auto_fallback_and_batch_routing(tmp_path):
    fake_mod = _FakePhononModule()
    en_dir = tmp_path / "phonon-40m-en"
    fi_dir = tmp_path / "phonon-40m-fi"
    en_dir.mkdir()
    fi_dir.mkdir()

    # 1st LLM call: returns non-ISO "Finnish"; 2nd: invalid JSON (triggers fallback); 3rd: batch Finnish script
    fi_script_finnish_label = json.dumps(
        {
            "title": "Iltauutiset",
            "language": "Finnish",
            "segments": [
                {"type": "pips"},
                {"type": "speech", "role": "announcer", "text": "Hyvää iltaa kuuntelijat."},
            ],
        }
    ).encode("utf-8")
    invalid_llm_output = b"not valid json at all"
    batch_fi_script = json.dumps(
        {
            "title": "Säätiedotus",
            "language": "fi-FI",
            "segments": [
                {"type": "speech", "role": "reader", "text": "Huomenna sataa lunta koko maassa."},
            ],
        }
    ).encode("utf-8")

    mock_lib = MockStreamingRKLLMLib(
        [[fi_script_finnish_label], [invalid_llm_output], [batch_fi_script]]
    )
    cfg = ServerConfig(
        model_path=str(tmp_path / "m.rkllm"),
        model_name="demo",
        tts_backend="phonon",
        tts_default_lang="auto",
        tts_models={"en": str(en_dir), "fi": str(fi_dir)},
        batches_dir=str(tmp_path / "batches"),
        persist_jobs=False,
        persist_bookmarks=False,
        enable_batches=True,
    )
    engine = RKLLMServerEngine(
        cfg,
        rkllm_lib=mock_lib,
        model_resolver=lambda p, *_: (p, True),
        ptts_module=fake_mod,
    )
    app = create_app(engine)

    async def _exercise():
        engine.start()
        engine.start_batch_worker()
        try:
            # 1) Direct --no-rewrite with language="auto" on Finnish text -> must use fi engine
            st, _, wav_bytes = await asgi_request(
                app,
                "POST",
                "/v1/audio/radio",
                json_body={
                    "input": "Hyvää huomenta ja tervetuloa uutisiin!",
                    "preset": "am_day",
                    "response_format": "wav",
                    "language": "auto",
                    "use_llm_rewrite": False,
                },
            )
            assert st == 200
            assert wav_bytes[:4] == b"RIFF"

            # 2) LLM rewrite returning "language": "Finnish" -> normalized to "fi"
            st, _, wav_bytes2 = await asgi_request(
                app,
                "POST",
                "/v1/audio/radio",
                json_body={
                    "input": "Myrskyvaroitus Itämerelle.",
                    "preset": "am_night",
                    "response_format": "wav",
                    "language": "auto",
                    "use_llm_rewrite": True,
                },
            )
            assert st == 200
            assert wav_bytes2[:4] == b"RIFF"

            # 3) LLM rewrite returning invalid JSON -> falls back to verbatim Finnish with language="auto" -> fi engine
            st, _, wav_bytes3 = await asgi_request(
                app,
                "POST",
                "/v1/audio/radio",
                json_body={
                    "input": "Tervetuloa uutisiin. Suomi voitti kultaa.",
                    "preset": "am_night",
                    "response_format": "wav",
                    "language": "auto",
                    "use_llm_rewrite": True,
                },
            )
            assert st == 200
            assert wav_bytes3[:4] == b"RIFF"

            # 4) radio_program batch without explicit language defaults to "auto" -> fi engine
            st, _, body = await asgi_request(
                app,
                "POST",
                "/v1/batches",
                json_body={"preset": "radio_program", "title": "Suomalainen lähetys"},
            )
            assert st == 201
            binfo = json.loads(body)
            assert binfo["language"] == "auto"
            batch_id = binfo["batch_id"]

            from test_batches_asr import _asgi_raw_request
            from test_batches_asr import _make_multipart

            mp_body, mp_hdrs = _make_multipart(
                {},
                [("files", "saa.txt", "text/plain", "Huomenna sataa lunta koko maassa.".encode("utf-8"))],
            )
            st, _, _ = await _asgi_raw_request(
                app,
                "POST",
                f"/v1/batches/{batch_id}/items",
                headers=mp_hdrs,
                raw_body=mp_body,
            )
            assert st in (200, 201)
            st, _, _ = await asgi_request(app, "POST", f"/v1/batches/{batch_id}/start")
            assert st in (200, 201, 202)

            for _ in range(120):
                st, _, gbody = await asgi_request(app, "GET", f"/v1/batches/{batch_id}")
                assert st == 200
                bdata = json.loads(gbody)
                if bdata["status"] == "completed":
                    break
                assert bdata["status"] != "failed", bdata
                await asyncio.sleep(0.05)
            else:
                pytest.fail("Finnish radio_program batch did not finish in time")

            by_lang = {eng.lang: eng for eng in fake_mod.created}
            assert set(by_lang.keys()) == {"fi"}, f"Expected only 'fi' engine to be used, got {list(by_lang.keys())}"
            assert len(by_lang["fi"].calls) == 5
        finally:
            await engine.shutdown_batches()
            engine.stop()

    asyncio.run(_exercise())
