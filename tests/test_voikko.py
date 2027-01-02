from rkllm.server import create_app
from rkllm.server import RKLLMServerEngine
from rkllm.server import ServerConfig
from rkllm.tts import detect_tts_language
from rkllm.voikko import MAX_VOIKKO_TEXT_CHARS
from rkllm.voikko import reset_voikko_validator
from rkllm.voikko import VoikkoError
from rkllm.voikko import VoikkoValidator
from test_server import asgi_request
from test_server import MockStreamingRKLLMLib
import asyncio
import json
import os
import pytest


class _FakeVoikkoLib:
    """In-memory mock of the libvoikko C API."""

    def __init__(self, valid_words: set[str], suggestions: dict[str, list[str]] | None = None):
        self.valid_words = {w.lower() for w in valid_words}
        self.suggestions = {k.lower(): v for k, v in (suggestions or {}).items()}
        self.terminated = 0
        self.freed_arrays = 0
        self.freed_errors = 0
        self.freed_messages = 0

    def voikkoInit(self, err_ptr, langcode: bytes, dict_path: bytes | None):
        self.init_lang = langcode.decode("utf-8")
        self.init_dict = dict_path.decode("utf-8") if dict_path else None
        return 1001

    def voikkoTerminate(self, handle):
        self.terminated += 1

    def voikkoSpellCstr(self, handle, word_bytes: bytes) -> int:
        w = word_bytes.decode("utf-8").lower()
        return 1 if w in self.valid_words else 0

    def voikkoSuggestCstr(self, handle, word_bytes: bytes):
        w = word_bytes.decode("utf-8").lower()
        sugg = self.suggestions.get(w, [])
        if not sugg:
            return None
        return [s.encode("utf-8") for s in sugg] + [None]

    def voikkoFreeCstrArray(self, arr_ptr):
        self.freed_arrays += 1

    def voikkoNextGrammarErrorCstr(self, handle, text_bytes: bytes, textlen: int, startpos: int, skiperrors: int):
        text = text_bytes.decode("utf-8")
        idx = text.find("  ")
        if idx >= 0 and skiperrors == 0:
            return {
                "code": 2,
                "start": idx,
                "length": 2,
                "suggestions": [b" ", None],
                "description": b"Poista ylim\xc3\xa4\xc3\xa4r\xc3\xa4inen v\xc3\xa4li.",
            }
        return None

    def voikkoGetGrammarErrorCode(self, err):
        return err["code"]

    def voikkoGetGrammarErrorStartPos(self, err):
        return err["start"]

    def voikkoGetGrammarErrorLength(self, err):
        return err["length"]

    def voikkoGetGrammarErrorSuggestions(self, err):
        return err["suggestions"]

    def voikkoGetGrammarErrorShortDescription(self, err, lang: bytes):
        return err["description"]

    def voikkoFreeErrorMessageCstr(self, msg):
        self.freed_messages += 1

    def voikkoFreeGrammarError(self, err):
        self.freed_errors += 1


def test_voikko_validator_mock_spell_grammar_and_code_skipping():
    fake = _FakeVoikkoLib(
        valid_words={"helsinki", "on", "kaunis", "kaupunki", "kissa", "istuu", "matolla"},
        suggestions={"helsinkki": ["Helsinki", "Helasinkki"]},
    )
    v = VoikkoValidator(
        lib_path="fake-libvoikko.so",
        dict_path="/fake/voikko-fi",
        cdll_loader=lambda _p: fake,
    )
    assert v.is_available is True
    assert fake.init_lang == "fi"
    assert fake.init_dict == "/fake/voikko-fi"
    assert v.spell("Helsinki") is True
    assert v.spell("Helsinkki") is False
    assert v.suggest("Helsinkki") == ["Helsinki", "Helasinkki"]

    res = v.validate_text(
        "Helsinkki on  kaunis kaupunki. Katso https://example.com ja `foo_bar`.\n"
        "```python\nnot_finnish_var = 1\n```"
    )
    assert res["available"] is True
    assert res["valid"] is False
    assert res["word_count"] == 6  # Helsinkki, on, kaunis, kaupunki, Katso, ja
    assert [m["word"] for m in res["misspelled"]] == ["Helsinkki", "Katso", "ja"]
    assert res["misspelled"][0]["suggestions"] == ["Helsinki", "Helasinkki"]
    assert len(res["grammar_errors"]) == 1
    assert res["grammar_errors"][0]["code"] == 2
    assert res["grammar_errors"][0]["excerpt"] == "  "
    assert fake.freed_arrays >= 1
    assert fake.freed_errors == 1
    assert fake.freed_messages == 1

    # Validation guards
    with pytest.raises(VoikkoError) as exc_empty:
        v.validate_text("   ")
    assert exc_empty.value.status_code == 400

    with pytest.raises(VoikkoError) as exc_long:
        v.validate_text("a" * (MAX_VOIKKO_TEXT_CHARS + 1))
    assert exc_long.value.status_code == 400

    v.close()
    assert fake.terminated == 1


def test_voikko_enhances_tts_language_detection_without_diacritics():
    fake = _FakeVoikkoLib(valid_words={"kissa", "istuu", "matolla"})
    v = VoikkoValidator(
        lib_path="fake-libvoikko.so",
        cdll_loader=lambda _p: fake,
    )
    reset_voikko_validator(v)
    try:
        # "Kissa istuu matolla." has no ä/ö/å and no regex stopwords — Voikko identifies it as Finnish
        assert detect_tts_language("Kissa istuu matolla.", ["en", "fi"]) == "fi"
        # English sentence scores 0.0 -> routed to English
        assert detect_tts_language("Cats sit quietly indoors.", ["en", "fi"]) == "en"
    finally:
        reset_voikko_validator(None)


def test_voikko_server_endpoint_and_health(tmp_path):
    fake = _FakeVoikkoLib(
        valid_words={"helsinki", "on", "kaunis", "kaupunki"},
        suggestions={"helsinkki": ["Helsinki"]},
    )
    v = VoikkoValidator(
        lib_path="fake-libvoikko.so",
        cdll_loader=lambda _p: fake,
    )
    cfg = ServerConfig(
        model_path=str(tmp_path / "m.rkllm"),
        model_name="demo",
        api_key="voikko-secret",
        persist_jobs=False,
        persist_bookmarks=False,
        enable_batches=False,
    )
    engine = RKLLMServerEngine(
        cfg,
        rkllm_lib=MockStreamingRKLLMLib([[b"ok"]]),
        model_resolver=lambda p, *_: (p, True),
        voikko=v,
    )
    app = create_app(engine)

    async def _exercise():
        engine.start()
        try:
            st, _, body = await asgi_request(
                app,
                "GET",
                "/health",
                headers={"authorization": "Bearer voikko-secret"},
            )
            assert st == 200
            h = json.loads(body)
            assert h["voikko"] is True

            # Auth enforced
            st, _, _ = await asgi_request(
                app,
                "POST",
                "/v1/tools/check-finnish",
                json_body={"text": "Helsinki on kaunis kaupunki."},
            )
            assert st == 401

            # Same-origin enforced
            st, _, _ = await asgi_request(
                app,
                "POST",
                "/v1/tools/check-finnish",
                headers={
                    "authorization": "Bearer voikko-secret",
                    "sec-fetch-site": "cross-site",
                },
                json_body={"text": "Helsinki on kaunis kaupunki."},
            )
            assert st == 403

            # Valid Finnish
            st, _, body = await asgi_request(
                app,
                "POST",
                "/v1/tools/check-finnish",
                headers={"authorization": "Bearer voikko-secret"},
                json_body={"text": "Helsinki on kaunis kaupunki."},
            )
            assert st == 200
            data = json.loads(body)
            assert data["valid"] is True
            assert data["misspelled"] == []
            assert data["grammar_errors"] == []

            # Misspelled Finnish
            st, _, body = await asgi_request(
                app,
                "POST",
                "/v1/tools/check-finnish",
                headers={"authorization": "Bearer voikko-secret"},
                json_body={"text": "Helsinkki on kaunis kaupunki."},
            )
            assert st == 200
            data = json.loads(body)
            assert data["valid"] is False
            assert data["misspelled"] == [{"word": "Helsinkki", "suggestions": ["Helsinki"]}]
        finally:
            engine.stop()

    asyncio.run(_exercise())


def test_voikko_endpoint_returns_503_when_unavailable(tmp_path):
    def _missing(_path: str):
        raise OSError("not found")

    v = VoikkoValidator(lib_path="missing.so", cdll_loader=_missing)
    cfg = ServerConfig(
        model_path=str(tmp_path / "m.rkllm"),
        model_name="demo",
        api_key="voikko-secret",
        persist_jobs=False,
        persist_bookmarks=False,
        enable_batches=False,
    )
    engine = RKLLMServerEngine(
        cfg,
        rkllm_lib=MockStreamingRKLLMLib([[b"ok"]]),
        model_resolver=lambda p, *_: (p, True),
        voikko=v,
    )
    app = create_app(engine)

    async def _exercise():
        engine.start()
        try:
            st, _, body = await asgi_request(
                app,
                "GET",
                "/health",
                headers={"authorization": "Bearer voikko-secret"},
            )
            assert st == 200
            assert json.loads(body)["voikko"] is False

            st, _, _ = await asgi_request(
                app,
                "POST",
                "/v1/tools/check-finnish",
                headers={"authorization": "Bearer voikko-secret"},
                json_body={"text": "Helsinki on kaunis kaupunki."},
            )
            assert st == 503
        finally:
            engine.stop()

    asyncio.run(_exercise())


@pytest.mark.skipif(
    not os.environ.get("LIBVOIKKO_PATH"),
    reason="LIBVOIKKO_PATH not set",
)
def test_voikko_real_library_integration():
    v = VoikkoValidator()
    try:
        assert v.is_available is True
        ok = v.validate_text("Helsinki on kaunis kaupunki.")
        assert ok["valid"] is True
        assert ok["finnish_word_ratio"] == 1.0

        bad = v.validate_text("Helsinkki on  kaunis kaupunki.")
        assert bad["valid"] is False
        assert any(m["word"] == "Helsinkki" and "Helsinki" in m["suggestions"] for m in bad["misspelled"])
        assert len(bad["grammar_errors"]) >= 1
    finally:
        v.close()
