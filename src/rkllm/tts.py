"""Gradium Phonon CPU Text-to-Speech backend for rkllm-cli.

Keeps the RK3588 NPU 100% free for RKLLM inference by running Phonon TTS
(`ptts`, q8 GGUF) on CPU behind an independent concurrency semaphore.
Lazy-imports `ptts` so tests and non-TTS subcommands run on any host without
native TTS bindings installed.
"""

from __future__ import annotations

from pathlib import Path
from rkllm.file_convert import FileConvertError
from rkllm.file_convert import run_isolated_subprocess
from typing import Any
from typing import Generator
import io
import logging
import numpy as np
import re
import shutil
import tempfile
import threading
import wave


logger = logging.getLogger("rkllm.tts")

DEFAULT_TTS_SAMPLE_RATE = 24000
DEFAULT_TTS_MAX_CHARS = 4096
DEFAULT_TTS_MAX_CONCURRENT = 1
SUPPORTED_TTS_FORMATS = ("wav", "pcm", "opus", "mp3", "flac")
SUPPORTED_TTS_QUANTS = ("q8", "f16")

TTS_MEDIA_TYPES: dict[str, str] = {
    "wav": "audio/wav",
    "pcm": f"audio/pcm;rate={DEFAULT_TTS_SAMPLE_RATE};channels=1",
    "opus": "audio/ogg",
    "mp3": "audio/mpeg",
    "flac": "audio/flac",
}

_THINK_BLOCK_RE = re.compile(
    r"(?:<think>.*?</think>|<\|thought\|>.*?</\|thought\|>|<\|channel>thought.*?<channel\|>)",
    re.DOTALL | re.IGNORECASE,
)
_UNCLOSED_THINK_RE = re.compile(
    r"(?:<think>|<\|thought\|>|<\|channel>thought).*$",
    re.DOTALL | re.IGNORECASE,
)
_FENCED_CODE_RE = re.compile(r"```.*?```", re.DOTALL)
_INLINE_CODE_RE = re.compile(r"`([^`]+)`")
_MD_IMAGE_RE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")
_RAW_URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_MD_DECORATION_RE = re.compile(r"[#>*_~]+")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?…])\s+|\n{2,}")

_FI_CHARS_RE = re.compile(r"[äöåÄÖÅ]")
_FI_WORDS_RE = re.compile(
    r"\b(?:ja|ei|ole|tai|että|kuin|kun|niin|sekä|mutta|myös|hyvää|huomenta|"
    r"kiitos|kiitoksia|tervetuloa|suomi|suomen|suomea|iltaa|päivää|terve|"
    r"hei|moi|oli|ovat|olla|vain|jos|nyt|vielä|miksi|miten|missä|kaikki|"
    r"paljon|kanssa|ilman|ennen|vuonna|uusi|uusia|uutiset|uutisiin|kuka|"
    r"olet|olen|minä|sinä|hän|tämä|tuo|tässä|sataa|lunta|vettä|huomenna|"
    r"tänään|kello|hyvin|menee)\b",
    re.IGNORECASE,
)
_EN_WORDS_RE = re.compile(
    r"\b(?:the|and|is|are|was|were|with|that|this|for|from|have|not|but|"
    r"you|your|hello|welcome|good|evening|morning|please|thanks|what|where|"
    r"when|why|how|will|would|can|could)\b",
    re.IGNORECASE,
)

_TTS_LANG_ALIASES: dict[str, str] = {
    "auto": "auto",
    "fi": "fi",
    "fin": "fi",
    "finnish": "fi",
    "suomi": "fi",
    "en": "en",
    "eng": "en",
    "english": "en",
    "sv": "sv",
    "swe": "sv",
    "swedish": "sv",
    "svenska": "sv",
    "de": "de",
    "deu": "de",
    "ger": "de",
    "german": "de",
    "deutsch": "de",
    "fr": "fr",
    "fra": "fr",
    "fre": "fr",
    "french": "fr",
    "français": "fr",
    "es": "es",
    "spa": "es",
    "spanish": "es",
    "español": "es",
}


def normalize_tts_language(lang: str | None) -> str:
    """Normalize a language hint (e.g. 'fi-FI', 'Finnish', 'suomi') to a short code or 'auto'."""
    raw = str(lang or "").strip().lower()
    if not raw or raw == "auto":
        return "auto"
    if raw in _TTS_LANG_ALIASES:
        return _TTS_LANG_ALIASES[raw]
    primary = re.split(r"[-_\s]+", raw, maxsplit=1)[0]
    if primary in _TTS_LANG_ALIASES:
        return _TTS_LANG_ALIASES[primary]
    return primary or "auto"


class TTSError(Exception):
    """Structured error raised by Phonon TTS helpers."""

    def __init__(self, message: str, *, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def strip_for_speech(text: str, *, strip_reasoning: bool = True) -> str:
    """Clean model output for spoken synthesis (removes reasoning, code, and noisy markdown)."""
    cleaned = str(text or "")
    if strip_reasoning:
        cleaned = _THINK_BLOCK_RE.sub(" ", cleaned)
        cleaned = _UNCLOSED_THINK_RE.sub(" ", cleaned)
    cleaned = _FENCED_CODE_RE.sub(" ", cleaned)
    cleaned = _MD_IMAGE_RE.sub(" ", cleaned)
    cleaned = _MD_LINK_RE.sub(r"\1", cleaned)
    cleaned = _RAW_URL_RE.sub(" ", cleaned)
    cleaned = _INLINE_CODE_RE.sub(r"\1", cleaned)
    cleaned = _HTML_TAG_RE.sub(" ", cleaned)
    cleaned = _MD_DECORATION_RE.sub(" ", cleaned)
    cleaned = cleaned.replace("|", ", ")
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def split_sentences(text: str, *, max_chars: int = 240) -> list[str]:
    """Split text into natural <= max_chars chunks for responsive TTS streaming."""
    clean = re.sub(r"\s+", " ", str(text or "")).strip()
    if not clean:
        return []
    eff_max = max(32, int(max_chars))
    raw_parts = [p.strip() for p in _SENTENCE_SPLIT_RE.split(clean) if p.strip()]
    out: list[str] = []
    for part in raw_parts:
        if len(part) <= eff_max:
            out.append(part)
            continue
        # Sub-split long sentences on punctuation/whitespace boundaries.
        words = part.split(" ")
        cur = ""
        for word in words:
            if not word:
                continue
            if not cur:
                if len(word) <= eff_max:
                    cur = word
                else:
                    for i in range(0, len(word), eff_max):
                        out.append(word[i : i + eff_max])
            elif len(cur) + 1 + len(word) <= eff_max:
                cur = f"{cur} {word}"
            else:
                out.append(cur)
                if len(word) <= eff_max:
                    cur = word
                else:
                    cur = ""
                    for i in range(0, len(word), eff_max):
                        out.append(word[i : i + eff_max])
        if cur:
            out.append(cur)
    return out


def detect_tts_language(
    text: str,
    available: list[str],
    *,
    default: str = "en",
) -> str:
    """Pick a configured TTS language when requested language is 'auto'."""
    if not available:
        return default
    norm_avail = [str(lang).strip().lower() for lang in available if str(lang).strip()]
    if len(norm_avail) == 1:
        return norm_avail[0]
    fallback = default.strip().lower()
    if fallback not in norm_avail:
        fallback = "en" if "en" in norm_avail else norm_avail[0]

    fi_score = len(_FI_CHARS_RE.findall(text)) * 2 + len(_FI_WORDS_RE.findall(text)) * 3
    en_score = len(_EN_WORDS_RE.findall(text)) * 3

    if "fi" in norm_avail:
        try:
            from rkllm.voikko import get_voikko_validator

            voikko_ratio = get_voikko_validator().finnish_word_ratio(text)
        except Exception:
            voikko_ratio = None
        if voikko_ratio is not None:
            if voikko_ratio >= 0.6 and en_score == 0:
                return "fi"
            if voikko_ratio >= 0.75 and fi_score >= en_score:
                return "fi"
            if voikko_ratio <= 0.15 and "en" in norm_avail and fi_score == 0:
                return "en"

    if "fi" in norm_avail and fi_score > en_score and fi_score >= 2:
        return "fi"
    if "en" in norm_avail and en_score > fi_score and en_score >= 2:
        return "en"
    return fallback


def _chunk_to_float32(chunk: Any) -> np.ndarray:
    """Convert raw PCM bytes or float/int arrays from `ptts` into float32 [-1, 1]."""
    if isinstance(chunk, tuple) and chunk:
        chunk = chunk[0]
    if isinstance(chunk, (bytes, bytearray, memoryview)):
        raw = bytes(chunk)
        if not raw:
            return np.zeros(0, dtype=np.float32)
        arr_i16 = np.frombuffer(raw[: len(raw) - (len(raw) % 2)], dtype=np.int16)
        return (arr_i16.astype(np.float32) / 32768.0).ravel()
    arr = np.asarray(chunk)
    if arr.size == 0:
        return np.zeros(0, dtype=np.float32)
    if np.issubdtype(arr.dtype, np.integer):
        return (arr.astype(np.float32) / 32768.0).ravel()
    return np.clip(arr.astype(np.float32), -1.0, 1.0).ravel()


def _float32_to_pcm16_bytes(audio: np.ndarray) -> bytes:
    if audio.size == 0:
        return b""
    clipped = np.clip(audio, -1.0, 1.0)
    return (clipped * 32767.0).astype("<i2").tobytes()


def _build_wav_bytes(pcm16_bytes: bytes, sample_rate: int = DEFAULT_TTS_SAMPLE_RATE) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm16_bytes)
    return buf.getvalue()


class PhononTTSBackend:
    """Manages per-language Gradium Phonon (`ptts`) singletons on CPU."""

    def __init__(
        self,
        *,
        models: dict[str, str] | None = None,
        default_lang: str = "auto",
        quant: str = "q8",
        default_voice: str | None = None,
        custom_voices: dict[str, str] | None = None,
        max_chars: int = DEFAULT_TTS_MAX_CHARS,
        offline: bool = False,
        ptts_module: Any = None,
    ):
        self.models: dict[str, str] = {
            str(k).strip().lower(): str(v).strip()
            for k, v in (models or {}).items()
            if str(k).strip() and str(v).strip()
        }
        self.default_lang = (default_lang or "auto").strip().lower()
        norm_quant = (quant or "q8").strip().lower()
        if norm_quant not in SUPPORTED_TTS_QUANTS:
            raise ValueError(
                f"Unsupported TTS quant '{quant}'. Choose from: {', '.join(SUPPORTED_TTS_QUANTS)}."
            )
        self.quant = norm_quant
        self.default_voice = (
            default_voice.strip() if isinstance(default_voice, str) and default_voice.strip() else None
        )
        self.custom_voices: dict[str, str] = {
            str(k).strip(): str(v).strip()
            for k, v in (custom_voices or {}).items()
            if str(k).strip() and str(v).strip()
        }
        self.max_chars = max(64, int(max_chars))
        self.offline = bool(offline)
        self._ptts_module = ptts_module

        self._lock = threading.Lock()
        self._synth_lock = threading.Lock()
        self._instances: dict[str, Any] = {}

    @property
    def configured_languages(self) -> list[str]:
        return sorted(self.models.keys())

    def _import_ptts(self) -> Any:
        if self._ptts_module is not None:
            return self._ptts_module
        try:
            import ptts  # type: ignore[import-not-found]
        except ImportError as exc:
            raise TTSError(
                "Phonon TTS requires the 'ptts' package (pip/uv install ptts).",
                status_code=503,
            ) from exc
        self._ptts_module = ptts
        return ptts

    def _resolve_model_ref(self, lang: str) -> str:
        ref = self.models.get(lang)
        if not ref:
            raise TTSError(
                f"No Phonon TTS model configured for language '{lang}'.",
                status_code=400,
            )
        if ref.lower().startswith("hf://"):
            if self.offline:
                raise TTSError(
                    f"Remote Phonon model URI '{ref}' is blocked in --offline mode; use a local directory.",
                    status_code=403,
                )
            return ref
        p = Path(ref).expanduser()
        if not p.exists():
            raise TTSError(
                f"Configured Phonon TTS model path for '{lang}' does not exist.",
                status_code=503,
            )
        return str(p)

    def _get_engine(self, lang: str) -> Any:
        with self._lock:
            cached = self._instances.get(lang)
            if cached is not None:
                return cached
            ptts_mod = self._import_ptts()
            ref = self._resolve_model_ref(lang)
            engine_obj = ptts_mod.TTS(ref, lang=lang, quant=self.quant)
            for vname, vpath_str in self.custom_voices.items():
                vpath = Path(vpath_str).expanduser()
                if not vpath.is_file():
                    raise TTSError(
                        f"Configured custom voice '{vname}' file does not exist.",
                        status_code=503,
                    )
                add_fn = getattr(engine_obj, "add_voice", None)
                if callable(add_fn):
                    add_fn(vname, str(vpath))
            self._instances[lang] = engine_obj
            return engine_obj

    def load_all(self) -> None:
        """Pre-load all configured language singletons."""
        for lang in self.configured_languages:
            self._get_engine(lang)

    def list_voices(self) -> dict[str, list[str]]:
        """Return known voices per configured language (without opening missing paths if unloaded)."""
        custom_names = sorted(self.custom_voices.keys())
        out: dict[str, list[str]] = {}
        for lang in self.configured_languages:
            voices: list[str] = []
            inst = self._instances.get(lang)
            if inst is not None:
                vattr = getattr(inst, "voices", None)
                if callable(vattr):
                    try:
                        vattr = vattr()
                    except Exception:
                        vattr = None
                if isinstance(vattr, (list, tuple, set, dict)):
                    voices.extend(str(v) for v in vattr)
            for cname in custom_names:
                if cname not in voices:
                    voices.append(cname)
            out[lang] = voices
        return out

    def _resolve_language(self, text: str, requested_lang: str | None) -> str:
        avail = self.configured_languages
        if not avail:
            raise TTSError("No Phonon TTS models are configured.", status_code=503)
        raw_req = requested_lang if (requested_lang is not None and str(requested_lang).strip()) else self.default_lang
        req = normalize_tts_language(raw_req)
        if req == "auto":
            default_choice = (
                normalize_tts_language(self.default_lang)
                if normalize_tts_language(self.default_lang) != "auto"
                else "en"
            )
            return detect_tts_language(text, avail, default=default_choice)
        if req not in self.models:
            raise TTSError(
                f"TTS language '{req}' is not configured (available: {', '.join(avail)}).",
                status_code=400,
            )
        return req

    def _iter_tts_chunks(
        self,
        engine_obj: Any,
        sentence: str,
        *,
        voice: str | None,
        speed: float,
        duration_delta: float,
    ) -> Generator[np.ndarray, None, None]:
        eff_voice = (
            voice.strip()
            if isinstance(voice, str) and voice.strip()
            else self.default_voice
        )
        kwargs: dict[str, Any] = {}
        if eff_voice:
            kwargs["voice"] = eff_voice
        # Compute effective duration_delta: caller delta + gentle rate adjustment from speed.
        # ptts 0.10.2 does NOT accept duration_delta on stream()/synth(); apply via set_conditions().
        rate_delta = 0.0
        if abs(speed - 1.0) > 1e-3:
            rate_delta = (1.0 - speed) * 0.4
        eff_delta = max(-0.5, min(0.5, float(duration_delta) + rate_delta))

        with self._synth_lock:
            set_cond_fn = getattr(engine_obj, "set_conditions", None)
            applied_delta = False
            if callable(set_cond_fn):
                if abs(eff_delta) > 1e-4:
                    try:
                        set_cond_fn({"duration_delta": round(eff_delta, 4)})
                        applied_delta = True
                    except Exception as exc:
                        logger.debug(
                            "Phonon set_conditions(duration_delta) ignored: %s", exc
                        )
                else:
                    try:
                        set_cond_fn({})
                    except Exception:
                        pass

            try:
                stream_fn = getattr(engine_obj, "stream", None)
                if callable(stream_fn):
                    stream_obj = stream_fn(sentence, **kwargs)
                    try:
                        for chunk in stream_obj:
                            arr = _chunk_to_float32(chunk)
                            if arr.size > 0:
                                yield arr
                    finally:
                        close_fn = getattr(stream_obj, "close", None)
                        if callable(close_fn):
                            try:
                                close_fn()
                            except Exception:
                                pass
                    return

                synth_fn = getattr(engine_obj, "synth", None) or getattr(
                    engine_obj, "synthesize", None
                )
                if callable(synth_fn):
                    arr = _chunk_to_float32(synth_fn(sentence, **kwargs))
                    if arr.size > 0:
                        yield arr
                    return

                raise TTSError(
                    "Loaded Phonon TTS object does not expose stream() or synth().",
                    status_code=500,
                )
            finally:
                if applied_delta and callable(set_cond_fn):
                    try:
                        set_cond_fn({})
                    except Exception:
                        pass

    def _prepare_text_and_engine(
        self,
        text: str,
        *,
        language: str | None,
        strip_reasoning: bool,
    ) -> tuple[str, list[str], Any]:
        if not isinstance(text, str) or not text.strip():
            raise TTSError("TTS input text cannot be empty.", status_code=400)
        if len(text) > self.max_chars:
            raise TTSError(
                f"TTS input exceeds maximum length of {self.max_chars} characters.",
                status_code=400,
            )
        clean_text = strip_for_speech(text, strip_reasoning=strip_reasoning)
        if not clean_text:
            raise TTSError(
                "No speakable text remained after stripping reasoning/markdown.",
                status_code=400,
            )
        eff_lang = self._resolve_language(clean_text, language)
        engine_obj = self._get_engine(eff_lang)
        sentences = split_sentences(clean_text, max_chars=240)
        return eff_lang, sentences, engine_obj

    def stream_pcm16(
        self,
        text: str,
        *,
        language: str | None = None,
        voice: str | None = None,
        speed: float = 1.0,
        duration_delta: float = 0.0,
        strip_reasoning: bool = True,
    ) -> tuple[int, Generator[bytes, None, None]]:
        """Validate input and return `(sample_rate, pcm16_chunk_generator)`."""
        clamped_speed = max(0.5, min(2.0, float(speed)))
        _, sentences, engine_obj = self._prepare_text_and_engine(
            text, language=language, strip_reasoning=strip_reasoning
        )

        def _gen() -> Generator[bytes, None, None]:
            for sentence in sentences:
                for arr in self._iter_tts_chunks(
                    engine_obj,
                    sentence,
                    voice=voice,
                    speed=clamped_speed,
                    duration_delta=duration_delta,
                ):
                    pcm = _float32_to_pcm16_bytes(arr)
                    if pcm:
                        yield pcm

        return DEFAULT_TTS_SAMPLE_RATE, _gen()

    def synth_float32(
        self,
        text: str,
        *,
        language: str | None = None,
        voice: str | None = None,
        speed: float = 1.0,
        duration_delta: float = 0.0,
        strip_reasoning: bool = True,
    ) -> np.ndarray:
        """Synthesize text into a single 24 kHz mono float32 numpy array."""
        clamped_speed = max(0.5, min(2.0, float(speed)))
        _, sentences, engine_obj = self._prepare_text_and_engine(
            text, language=language, strip_reasoning=strip_reasoning
        )
        parts: list[np.ndarray] = []
        for sentence in sentences:
            for arr in self._iter_tts_chunks(
                engine_obj,
                sentence,
                voice=voice,
                speed=clamped_speed,
                duration_delta=duration_delta,
            ):
                parts.append(arr)
        if not parts:
            return np.zeros(0, dtype=np.float32)
        return np.concatenate(parts).astype(np.float32)

    def synthesize_bytes(
        self,
        text: str,
        *,
        language: str | None = None,
        voice: str | None = None,
        speed: float = 1.0,
        duration_delta: float = 0.0,
        response_format: str = "wav",
        strip_reasoning: bool = True,
        ffmpeg_bin: str | None = None,
    ) -> tuple[bytes, str, int]:
        """Synthesize buffered audio in wav/pcm/opus/mp3/flac format."""
        fmt = (response_format or "wav").strip().lower()
        if fmt not in SUPPORTED_TTS_FORMATS:
            raise TTSError(
                f"Unsupported response_format '{response_format}'. Choose from: {', '.join(SUPPORTED_TTS_FORMATS)}.",
                status_code=400,
            )

        sr, gen = self.stream_pcm16(
            text,
            language=language,
            voice=voice,
            speed=speed,
            duration_delta=duration_delta,
            strip_reasoning=strip_reasoning,
        )
        try:
            pcm_bytes = b"".join(gen)
        finally:
            gen.close()

        if fmt == "pcm":
            return pcm_bytes, TTS_MEDIA_TYPES["pcm"], sr

        wav_bytes = _build_wav_bytes(pcm_bytes, sample_rate=sr)
        if fmt == "wav":
            return wav_bytes, TTS_MEDIA_TYPES["wav"], sr

        resolved_ffmpeg = ffmpeg_bin or shutil.which("ffmpeg")
        if not resolved_ffmpeg:
            raise TTSError(
                f"Transcoding TTS output to '{fmt}' requires 'ffmpeg' on PATH.",
                status_code=503,
            )

        codec_flags = {
            "opus": ["-f", "ogg", "-c:a", "libopus", "-b:a", "48k"],
            "mp3": ["-f", "mp3", "-c:a", "libmp3lame", "-b:a", "96k"],
            "flac": ["-f", "flac", "-c:a", "flac"],
        }[fmt]

        with tempfile.TemporaryDirectory(prefix="rkllm-tts-") as tmpdir:
            tmp_path = Path(tmpdir)
            in_wav = tmp_path / "speech.wav"
            out_file = tmp_path / f"speech.{fmt}"
            in_wav.write_bytes(wav_bytes)
            argv = [
                resolved_ffmpeg,
                "-nostdin",
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                "-i",
                str(in_wav),
                "-ac",
                "1",
                "-ar",
                str(sr),
                *codec_flags,
                str(out_file),
            ]
            try:
                proc = run_isolated_subprocess(
                    argv,
                    timeout=120.0,
                    cwd=tmp_path,
                    work_dir=tmp_path,
                    use_tini=True,
                    kill_pg_on_exit=True,
                )
            except FileConvertError as exc:
                raise TTSError(exc.message, status_code=exc.status_code) from exc

            if proc.timed_out:
                raise TTSError("TTS audio transcoding timed out.", status_code=504)
            if proc.returncode != 0 or not out_file.is_file():
                err_txt = (proc.stderr or b"").decode("utf-8", errors="replace").strip()
                logger.warning("ffmpeg TTS transcoding failed (rc=%s): %s", proc.returncode, err_txt[:400])
                raise TTSError("TTS audio transcoding failed.", status_code=500)
            return out_file.read_bytes(), TTS_MEDIA_TYPES[fmt], sr
