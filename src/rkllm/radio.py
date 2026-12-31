"""1950s-60s AM / Medium-Wave Retro Radio Broadcast generator for rkllm-cli."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from rkllm.file_convert import FileConvertError
from rkllm.file_convert import run_isolated_subprocess
from rkllm.tts import split_sentences
from rkllm.tts import strip_for_speech
from typing import Any
from typing import Callable
import json
import logging
import numpy as np
import re
import shutil
import tempfile
import wave


logger = logging.getLogger("rkllm.radio")

SAMPLE_RATE = 24000
SUPPORTED_RADIO_PRESETS = ("am_day", "am_night")
SUPPORTED_RADIO_FORMATS = ("ogg", "mp3", "wav")
RADIO_MEDIA_TYPES: dict[str, str] = {
    "ogg": "audio/ogg",
    "mp3": "audio/mpeg",
    "wav": "audio/wav",
}
MAX_RADIO_TEXT_CHARS = 24000
MAX_RADIO_SEGMENTS = 64
MAX_RADIO_CUE_SECONDS = 10.0
MAX_RADIO_TOTAL_SECONDS = 1200.0  # 20 minutes hard memory cap

RADIO_EDITOR_SYSTEM_PROMPT = """\
You are a 1950s-1960s European public radio continuity editor (classic medium-wave AM broadcast style).
Adapt the provided source text(s) into a calm, authoritative, nostalgic spoken radio broadcast script.

Rules:
- Keep the original language of the source text (Finnish or English).
- Rewrite for the ear: break long nested sentences, expand abbreviations and symbols into natural spoken words, remove URLs/markdown/formatting artifacts, and avoid modern internet slang.
- Use a composed, dignified mid-century broadcaster cadence (measured phrasing, clear transitions, brief evening welcome and formal sign-off).
- Preserve the factual meaning of the user's source text; do not invent new facts.
- Output ONLY valid JSON matching this schema (no markdown code fences, no commentary):

{
  "title": "Short broadcast title",
  "language": "fi",
  "segments": [
    {"type": "tuning", "seconds": 2.2},
    {"type": "pips"},
    {"type": "chime"},
    {"type": "pause", "seconds": 1.4},
    {"type": "speech", "role": "announcer", "duration_delta": 0.16, "text": "Hyvää iltaa..."},
    {"type": "pause", "seconds": 1.0},
    {"type": "speech", "role": "reader", "duration_delta": 0.12, "text": "First spoken paragraph..."},
    {"type": "pause", "seconds": 1.2},
    {"type": "chime"},
    {"type": "pause", "seconds": 0.8},
    {"type": "speech", "role": "announcer", "duration_delta": 0.18, "text": "Tähän päättyy tämän illan lähetys. Hyvää yötä."}
  ]
}
"""

_THINK_BLOCK_RE = re.compile(
    r"(?:<think>.*?</think>|<\|thought\|>.*?</\|thought\|>|<\|channel>thought.*?<channel\|>)",
    re.DOTALL | re.IGNORECASE,
)
_JSON_FENCE_RE = re.compile(
    r"^```(?:json)?\s*|\s*```$",
    flags=re.IGNORECASE | re.MULTILINE,
)


class RadioError(Exception):
    """Structured error raised by the AM retro radio generator."""

    def __init__(self, message: str, *, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


@dataclass
class RadioConfig:
    preset: str = "am_night"  # "am_day" | "am_night"
    language: str = "auto"  # "fi" | "en" | "auto"
    announcer_voice: str | None = None
    reader_voice: str | None = None
    qrn_density: float = 1.8  # atmospheric static pops per second
    output_format: str = "ogg"  # "ogg" (Opus) | "mp3" | "wav"
    seed: int = 1958


def normalize_radio_preset(preset: str | None) -> str:
    val = (preset or "am_night").strip().lower()
    if val not in SUPPORTED_RADIO_PRESETS:
        raise RadioError(
            f"Unsupported radio preset '{preset}'. Choose from: {', '.join(SUPPORTED_RADIO_PRESETS)}.",
            status_code=400,
        )
    return val


def normalize_radio_format(output_format: str | None) -> str:
    val = (output_format or "ogg").strip().lower()
    if val not in SUPPORTED_RADIO_FORMATS:
        raise RadioError(
            f"Unsupported radio format '{output_format}'. Choose from: {', '.join(SUPPORTED_RADIO_FORMATS)}.",
            status_code=400,
        )
    return val


# ---------------------------------------------------------------------------
# Procedural 1950s-60s Continuity Audio (24 kHz mono float32)
# ---------------------------------------------------------------------------


def silence(seconds: float) -> np.ndarray:
    dur = max(0.0, min(MAX_RADIO_CUE_SECONDS, float(seconds)))
    return np.zeros(int(SAMPLE_RATE * dur), dtype=np.float32)


def time_pips() -> np.ndarray:
    """Classic 5 short + 1 long 1000 Hz European broadcast time signal."""
    parts: list[np.ndarray] = []
    for idx in range(6):
        dur = 0.50 if idx == 5 else 0.10
        t = np.arange(int(SAMPLE_RATE * dur), dtype=np.float32) / SAMPLE_RATE
        tone = 0.28 * np.sin(2.0 * np.pi * 1000.0 * t)
        fade = int(SAMPLE_RATE * 0.005)
        tone[:fade] *= np.linspace(0.0, 1.0, fade)
        tone[-fade:] *= np.linspace(1.0, 0.0, fade)
        parts.append(tone)
        if idx < 5:
            parts.append(silence(1.0 - dur))
    return np.concatenate(parts).astype(np.float32)


def interval_chime(
    notes_hz: tuple[float, ...] = (523.25, 659.25, 783.99, 659.25),
) -> np.ndarray:
    """Warm 1950s celesta/glockenspiel-style interval signal (C5-E5-G5-E5)."""
    step = int(SAMPLE_RATE * 0.48)
    tail = int(SAMPLE_RATE * 1.40)
    out = np.zeros(step * len(notes_hz) + tail, dtype=np.float32)
    for i, f0 in enumerate(notes_hz):
        dur = step + tail if i == len(notes_hz) - 1 else int(SAMPLE_RATE * 1.2)
        t = np.arange(dur, dtype=np.float32) / SAMPLE_RATE
        sig = (
            1.00 * np.sin(2.0 * np.pi * f0 * t) * np.exp(-3.2 * t)
            + 0.30 * np.sin(2.0 * np.pi * (f0 * 2.002) * t) * np.exp(-6.0 * t)
            + 0.12 * np.sin(2.0 * np.pi * (f0 * 3.98) * t) * np.exp(-11.0 * t)
        )
        attack = int(SAMPLE_RATE * 0.008)
        sig[:attack] *= np.linspace(0.0, 1.0, attack)
        start = i * step
        out[start : start + dur] += 0.24 * sig
    return out


def am_tuning_sweep(seconds: float = 2.2, seed: int = 1958) -> np.ndarray:
    """Medium-wave dial sweep: heterodyne whistle settling onto carrier + static."""
    rng = np.random.default_rng(seed)
    clamped = max(0.05, min(MAX_RADIO_CUE_SECONDS, float(seconds)))
    n = max(1, int(SAMPLE_RATE * clamped))
    t = np.arange(n, dtype=np.float32) / SAMPLE_RATE
    freq = 2400.0 * np.exp(-2.8 * t) + 180.0 * np.sin(2.0 * np.pi * 1.3 * t) * np.exp(-1.5 * t)
    phase = 2.0 * np.pi * np.cumsum(np.maximum(freq, 40.0)) / SAMPLE_RATE
    whistle = 0.12 * np.sin(phase) * np.exp(-1.4 * t)
    static = rng.normal(0.0, 0.08, n).astype(np.float32) * (0.35 + 0.65 * np.exp(-1.8 * t))
    out = whistle + static
    fade = min(int(SAMPLE_RATE * 0.08), n // 2)
    if fade > 0:
        out[:fade] *= np.linspace(0.0, 1.0, fade)
        out[-fade:] *= np.linspace(1.0, 0.0, fade)
    return out.astype(np.float32)


def add_qrn_crackle(
    audio: np.ndarray,
    density_per_sec: float = 1.8,
    seed: int = 1962,
) -> np.ndarray:
    """Layer sparse atmospheric AM static pops (QRN) across the full stitched timeline."""
    if density_per_sec <= 0 or len(audio) < 64:
        return audio
    rng = np.random.default_rng(seed)
    out = audio.copy()
    n_pops = int(min(5000, density_per_sec * len(audio) / SAMPLE_RATE))
    positions = rng.integers(0, len(audio) - 48, size=max(0, n_pops))
    for pos in positions:
        amp = float(rng.uniform(0.015, 0.075)) * float(rng.choice([-1.0, 1.0]))
        decay = np.exp(-np.arange(48, dtype=np.float32) / float(rng.uniform(3.0, 10.0)))
        burst = amp * decay * rng.normal(0.0, 1.0, 48).astype(np.float32)
        out[pos : pos + 48] += burst
    return out


# ---------------------------------------------------------------------------
# Script Parsing, Fallback Script & Timeline Stitching
# ---------------------------------------------------------------------------


def build_fallback_radio_script(text: str, *, language: str = "auto", title: str = "Broadcast") -> dict[str, Any]:
    """Construct a deterministic retro broadcast script without LLM adaptation."""
    clean = strip_for_speech(text)
    if not clean:
        raise RadioError("No speakable text available for radio broadcast.", status_code=400)
    chunks = split_sentences(clean, max_chars=240)
    segments: list[dict[str, Any]] = [
        {"type": "tuning", "seconds": 2.0},
        {"type": "chime"},
        {"type": "pause", "seconds": 0.8},
    ]
    for chunk in chunks[: max(1, MAX_RADIO_SEGMENTS - 6)]:
        segments.append(
            {
                "type": "speech",
                "role": "reader",
                "duration_delta": 0.12,
                "text": chunk,
            }
        )
    segments.extend(
        [
            {"type": "pause", "seconds": 0.8},
            {"type": "chime"},
        ]
    )
    eff_lang = "en" if (language or "auto").strip().lower() == "auto" else language.strip().lower()
    return {"title": title, "language": eff_lang, "segments": segments}


def parse_radio_script(raw_llm_output: str) -> dict[str, Any]:
    """Extract and validate the JSON broadcast script from LLM output."""
    stripped = _THINK_BLOCK_RE.sub("", str(raw_llm_output or "")).strip()
    cleaned = _JSON_FENCE_RE.sub("", stripped).strip()
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise ValueError("LLM output did not contain a valid JSON object.")
    data = json.loads(cleaned[start : end + 1])
    if not isinstance(data, dict):
        raise ValueError("Radio script root must be a JSON object.")
    segments = data.get("segments")
    if not isinstance(segments, list) or not segments:
        raise ValueError("Radio script JSON must contain a non-empty 'segments' list.")
    if len(segments) > MAX_RADIO_SEGMENTS:
        data["segments"] = segments[:MAX_RADIO_SEGMENTS]
    return data


def stitch_clean_program(
    script: dict[str, Any],
    synth_fn: Callable[[str, str, str | None, float], np.ndarray],
    cfg: RadioConfig,
) -> np.ndarray:
    """Render all cues and speech segments into one continuous 24 kHz mono float32 array."""
    normalize_radio_preset(cfg.preset)
    normalize_radio_format(cfg.output_format)

    lang = (cfg.language or "auto").strip().lower()
    if lang == "auto":
        lang = str(script.get("language") or "auto").strip().lower() or "auto"

    segments = script.get("segments") or []
    if len(segments) > MAX_RADIO_SEGMENTS:
        raise RadioError(
            f"Radio script exceeds maximum segment count ({MAX_RADIO_SEGMENTS}).",
            status_code=400,
        )

    max_samples = int(MAX_RADIO_TOTAL_SECONDS * SAMPLE_RATE)
    total_samples = 0
    parts: list[np.ndarray] = []

    def _append(arr: np.ndarray) -> None:
        nonlocal total_samples
        if arr.size == 0 or total_samples >= max_samples:
            return
        remaining = max_samples - total_samples
        if arr.size > remaining:
            arr = arr[:remaining]
        arr32 = arr.astype(np.float32)
        parts.append(arr32)
        total_samples += arr32.size

    for seg in segments:
        if total_samples >= max_samples:
            break
        if not isinstance(seg, dict):
            continue
        seg_type = str(seg.get("type", "")).strip().lower()
        if seg_type == "tuning":
            try:
                sec = float(seg.get("seconds", 2.2))
            except (TypeError, ValueError):
                sec = 2.2
            _append(am_tuning_sweep(sec, seed=cfg.seed))
        elif seg_type == "pips":
            _append(time_pips())
        elif seg_type == "chime":
            _append(interval_chime())
        elif seg_type == "pause":
            try:
                sec = float(seg.get("seconds", 1.0))
            except (TypeError, ValueError):
                sec = 1.0
            _append(silence(sec))
        elif seg_type == "speech":
            text = strip_for_speech(str(seg.get("text", "")), strip_reasoning=True)
            if not text:
                continue
            role = str(seg.get("role", "reader")).strip().lower()
            voice = cfg.announcer_voice if role == "announcer" else cfg.reader_voice
            try:
                raw_delta = float(
                    seg.get("duration_delta", 0.16 if role == "announcer" else 0.12)
                )
            except (TypeError, ValueError):
                raw_delta = 0.12
            delta = max(-0.5, min(0.5, raw_delta))
            pcm_f32 = synth_fn(text, lang, voice, delta)
            if len(pcm_f32) > 0:
                _append(pcm_f32)
                _append(silence(0.40))

    if not parts:
        raise RadioError("No audio segments were produced from the radio script.", status_code=400)

    stitched = np.concatenate(parts)
    return add_qrn_crackle(stitched, density_per_sec=cfg.qrn_density, seed=cfg.seed + 4)


# ---------------------------------------------------------------------------
# FFmpeg AM Mastering (Single-Pass Broadcast Chain)
# ---------------------------------------------------------------------------


def build_am_ffmpeg_args(
    in_wav: str,
    out_path: str,
    preset: str = "am_night",
    output_format: str = "ogg",
) -> list[str]:
    """Build ffmpeg arguments for 1950s-60s AM / Medium-Wave mastering."""
    eff_preset = normalize_radio_preset(preset)
    eff_format = normalize_radio_format(output_format)

    if eff_preset == "am_day":
        inputs = [
            "-i",
            in_wav,
            "-f",
            "lavfi",
            "-i",
            f"anoisesrc=color=pink:sample_rate={SAMPLE_RATE}:amplitude=0.005",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=50:sample_rate={SAMPLE_RATE}",
        ]
        filter_complex = (
            "[0:a]highpass=f=280,highpass=f=280,lowpass=f=3400,lowpass=f=3400,"
            "equalizer=f=1700:t=q:w=1.3:g=4.0,equalizer=f=450:t=q:w=1.0:g=1.5,"
            "acompressor=threshold=0.10:ratio=4.5:attack=8:release=120:makeup=2.2,"
            "asoftclip=type=tanh[voice];"
            "[1:a]highpass=f=250,lowpass=f=3600[hiss];"
            "[2:a]volume=0.0025[hum];"
            "[voice][hiss][hum]amix=inputs=3:duration=first:normalize=0,"
            "alimiter=limit=0.89:attack=5:release=50[out]"
        )
    else:  # "am_night" (late-night skywave reception)
        inputs = [
            "-i",
            in_wav,
            "-f",
            "lavfi",
            "-i",
            f"anoisesrc=color=pink:sample_rate={SAMPLE_RATE}:amplitude=0.009",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=50:sample_rate={SAMPLE_RATE}",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=100:sample_rate={SAMPLE_RATE}",
        ]
        filter_complex = (
            "[0:a]highpass=f=320,highpass=f=320,lowpass=f=2900,lowpass=f=2900,"
            "equalizer=f=1850:t=q:w=1.5:g=4.5,"
            "acompressor=threshold=0.09:ratio=5.5:attack=6:release=140:makeup=2.4,"
            "asoftclip=type=tanh,tremolo=f=0.11:d=0.18[voice];"
            "[1:a]highpass=f=300,lowpass=f=3100,tremolo=f=0.12:d=0.25[hiss];"
            "[2:a]volume=0.0020[hum50];"
            "[3:a]volume=0.0014[hum100];"
            "[voice][hiss][hum50][hum100]amix=inputs=4:duration=first:normalize=0,"
            "alimiter=limit=0.88:attack=5:release=50[out]"
        )

    codec_args = {
        "ogg": ["-f", "ogg", "-c:a", "libopus", "-b:a", "64k"],
        "mp3": ["-f", "mp3", "-c:a", "libmp3lame", "-b:a", "96k"],
        "wav": ["-f", "wav", "-c:a", "pcm_s16le"],
    }[eff_format]

    return [
        "-nostdin",
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        *inputs,
        "-filter_complex",
        filter_complex,
        "-map",
        "[out]",
        "-ac",
        "1",
        "-ar",
        str(SAMPLE_RATE),
        *codec_args,
        out_path,
    ]


def write_wav_float32(path: str | Path, audio: np.ndarray) -> None:
    pcm16 = (np.clip(audio, -1.0, 1.0) * 32767.0).astype("<i2")
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(pcm16.tobytes())


def master_am_broadcast(
    clean_audio: np.ndarray,
    *,
    preset: str = "am_night",
    output_format: str = "ogg",
    ffmpeg_bin: str | None = None,
    timeout: float = 180.0,
) -> tuple[bytes, str]:
    """Run single-pass AM analog mastering via isolated ffmpeg subprocess."""
    eff_preset = normalize_radio_preset(preset)
    eff_format = normalize_radio_format(output_format)
    resolved_ffmpeg = ffmpeg_bin or shutil.which("ffmpeg")
    if not resolved_ffmpeg:
        raise RadioError(
            "AM retro radio mastering requires 'ffmpeg' on PATH.",
            status_code=503,
        )

    with tempfile.TemporaryDirectory(prefix="rkllm-radio-") as tmpdir:
        tmp_path = Path(tmpdir)
        in_wav = tmp_path / "clean.wav"
        out_file = tmp_path / f"broadcast.{eff_format}"
        write_wav_float32(in_wav, clean_audio)
        args = build_am_ffmpeg_args(
            str(in_wav),
            str(out_file),
            preset=eff_preset,
            output_format=eff_format,
        )
        try:
            proc = run_isolated_subprocess(
                [resolved_ffmpeg, *args],
                timeout=float(timeout),
                cwd=tmp_path,
                work_dir=tmp_path,
                use_tini=True,
                kill_pg_on_exit=True,
            )
        except FileConvertError as exc:
            raise RadioError(exc.message, status_code=exc.status_code) from exc

        if proc.timed_out:
            raise RadioError("Retro radio AM mastering timed out.", status_code=504)
        if proc.returncode != 0 or not out_file.is_file():
            err_txt = (proc.stderr or b"").decode("utf-8", errors="replace").strip()
            logger.warning("ffmpeg radio mastering failed (rc=%s): %s", proc.returncode, err_txt[:400])
            raise RadioError("Retro radio AM mastering failed.", status_code=500)
        return out_file.read_bytes(), RADIO_MEDIA_TYPES[eff_format]
