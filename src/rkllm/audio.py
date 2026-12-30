from collections import OrderedDict
from dataclasses import dataclass
from dataclasses import field
from pathlib import Path
from rkllm.chat import is_gemma4_model
from rkllm.chat import is_qwen3_asr_model
from rkllm.file_convert import FileConvertError
from rkllm.file_convert import run_isolated_subprocess
from rkllm.vision import configure_rknn_lib
from rkllm.vision import get_rknn_lib
from rkllm.vision import RKNN_NPU_CORE_0
from rkllm.vision import RKNN_NPU_CORE_0_1
from rkllm.vision import RKNN_NPU_CORE_0_1_2
from rkllm.vision import RKNN_NPU_CORE_AUTO
from rkllm.vision import RKNN_QUERY_IN_OUT_NUM
from rkllm.vision import RKNN_QUERY_INPUT_ATTR
from rkllm.vision import RKNN_QUERY_OUTPUT_ATTR
from rkllm.vision import RKNN_SUCC
from rkllm.vision import RKNN_TENSOR_FLOAT16
from rkllm.vision import RKNN_TENSOR_FLOAT32
from rkllm.vision import RknnContext
from rkllm.vision import RknnInput
from rkllm.vision import RknnInputOutputNum
from rkllm.vision import RknnOutput
from rkllm.vision import RknnTensorAttr
from typing import Any
import ctypes
import hashlib
import io
import json
import logging
import math
import numpy as np
import os
import re
import shlex
import shutil
import subprocess
import tempfile
import threading
import wave


RKNN_TENSOR_UNDEFINED = 3

DEFAULT_ASR_SAMPLE_RATE = 16000
DEFAULT_MAX_AUDIO_BYTES = (
    50 * 1024 * 1024
)  # 50 MiB upload cap (matches asr-parakeet-api.md)
DEFAULT_ASR_MAX_DURATION_SECONDS = 1800.0
DEFAULT_ASR_NUM_THREADS = 4
DEFAULT_ASR_MAX_CONCURRENT = 1
DEFAULT_ASR_TIMEOUT_SECONDS = 600
DEFAULT_PARAKEET_MODEL_ID = "parakeet-tdt-0.6b-v3"
DEFAULT_PARAKEET_DIRECT_MAX_SEC = 25.0
DEFAULT_ASR_MIN_SAMPLE_RATE = 4000
DEFAULT_ASR_MAX_SAMPLE_RATE = 384000
_ALLOWED_AUDIO_SUFFIXES = frozenset(
    {
        ".wav",
        ".mp3",
        ".m4a",
        ".mp4",
        ".ogg",
        ".opus",
        ".flac",
        ".webm",
        ".aac",
        ".amr",
        ".aiff",
        ".aif",
        ".caf",
        ".mkv",
        ".mov",
        ".wma",
    }
)
_SAFE_ASR_LANG_RE = re.compile(r"^[A-Za-z0-9_-]{1,16}$")
_ASR_PLACEHOLDER_RE = re.compile(r"\{(input|input_wav|output_dir|language|prompt)\}")

logger = logging.getLogger("rkllm.audio")

# Gemma-4 audio preprocessing parameters (mirroring rknn-llm audio_utils.h)
GEMMA4_SAMPLE_RATE = 16000
GEMMA4_HOP_LENGTH = 160
GEMMA4_FRAME_LENGTH = 320
GEMMA4_FFT_LENGTH = 512
GEMMA4_F_MIN = 0.0
GEMMA4_F_MAX = 8000.0
GEMMA4_MEL_FLOOR = 1e-3
GEMMA4_PAD_TO_MULTIPLE = 128
GEMMA4_SEMI_CAUSAL_LEFT = GEMMA4_FRAME_LENGTH // 2  # 160

# Whisper / Qwen3-ASR log-mel preprocessing parameters
WHISPER_SAMPLE_RATE = 16000
WHISPER_N_FFT = 400
WHISPER_HOP_LENGTH = 160


class AudioError(Exception):
    def __init__(self, message: str, *, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


@dataclass(frozen=True)
class EncodedAudio:
    """Float32 audio embedding buffer ready for RKLLMMultiModalAudioInput."""

    embed_bytes: bytes
    n_audio_tokens: int
    embed_size: int
    n_outputs: int


@dataclass(frozen=True)
class MultimodalAudioPayload:
    embed_bytes: bytes
    n_audio_tokens: int
    n_audio: int
    audio_start: str
    audio_end: str
    audio_content: str


@dataclass(frozen=True)
class WordTimestamp:
    word: str
    start: float
    end: float

    def to_openai_dict(self) -> dict[str, Any]:
        return {
            "word": self.word,
            "start": round(self.start, 3),
            "end": round(self.end, 3),
        }


@dataclass(frozen=True)
class TranscriptionSegment:
    id: int
    start: float
    end: float
    text: str
    words: list[WordTimestamp] = field(default_factory=list)

    def to_openai_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "seek": 0,
            "start": round(self.start, 3),
            "end": round(self.end, 3),
            "text": self.text,
        }


def tokens_to_words(
    tokens: list[str],
    timestamps: list[float],
    offset_sec: float,
    segment_end_sec: float,
) -> list[WordTimestamp]:
    """Reconstruct word-level timestamps from SentencePiece subword tokens ('▁'-prefixed)."""
    words: list[WordTimestamp] = []
    cur_word = ""
    cur_start = 0.0

    for tok, ts in zip(tokens, timestamps):
        abs_ts = offset_sec + float(ts)
        is_new_word = tok.startswith("\u2581") or not cur_word
        piece = tok.lstrip("\u2581")

        if is_new_word and cur_word:
            words.append(
                WordTimestamp(
                    word=cur_word,
                    start=round(cur_start, 3),
                    end=round(max(cur_start, abs_ts), 3),
                )
            )
            cur_word = piece
            cur_start = abs_ts
        else:
            if not cur_word:
                cur_start = abs_ts
            cur_word += piece

    if cur_word:
        end_ts = max(cur_start, segment_end_sec)
        words.append(
            WordTimestamp(
                word=cur_word,
                start=round(cur_start, 3),
                end=round(end_ts, 3),
            )
        )

    return words


@dataclass(frozen=True)
class TranscriptionResult:
    text: str
    language: str | None = None
    duration: float | None = None
    segments: list[TranscriptionSegment] = field(default_factory=list)
    backend: str = "rkllm"
    model: str = ""

    def to_openai_json(self) -> dict[str, Any]:
        return {"text": self.text}

    def to_openai_verbose_json(
        self, timestamp_granularities: list[str] | None = None
    ) -> dict[str, Any]:
        granularities = {
            g.strip().lower()
            for g in (timestamp_granularities or ["segment"])
            if isinstance(g, str) and g.strip()
        }
        if not granularities:
            granularities = {"segment"}
        payload: dict[str, Any] = {
            "task": "transcribe",
            "language": self.language or "auto",
            "duration": round(self.duration, 3) if self.duration is not None else 0.0,
            "text": self.text,
        }
        if "segment" in granularities:
            payload["segments"] = [s.to_openai_dict() for s in self.segments]
        if "word" in granularities:
            payload["words"] = [
                w.to_openai_dict() for s in self.segments for w in s.words
            ]
        return payload

    def to_srt(self) -> str:
        segs = self.segments or [
            TranscriptionSegment(
                id=0, start=0.0, end=max(1.0, self.duration or 1.0), text=self.text
            )
        ]
        blocks: list[str] = []
        for idx, seg in enumerate(segs, start=1):
            blocks.append(
                f"{idx}\n{_format_ts_srt(seg.start)} --> {_format_ts_srt(seg.end)}\n{seg.text.strip()}\n"
            )
        return "\n".join(blocks).strip() + "\n"

    def to_vtt(self) -> str:
        segs = self.segments or [
            TranscriptionSegment(
                id=0, start=0.0, end=max(1.0, self.duration or 1.0), text=self.text
            )
        ]
        blocks = ["WEBVTT\n"]
        for seg in segs:
            blocks.append(
                f"{_format_ts_vtt(seg.start)} --> {_format_ts_vtt(seg.end)}\n{seg.text.strip()}\n"
            )
        return "\n".join(blocks).strip() + "\n"


def _format_ts_srt(seconds: float) -> str:
    ms = max(0, int(round(seconds * 1000.0)))
    h, rem = divmod(ms, 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _format_ts_vtt(seconds: float) -> str:
    return _format_ts_srt(seconds).replace(",", ".")


def default_audio_tags(model_name: str) -> tuple[str, str, str]:
    """Return default (audio_start, audio_end, audio_content) tags for RKLLM audio models."""
    if is_gemma4_model(model_name):
        return ("<|audio>", "<audio|>", "<|audio|>")
    if is_qwen3_asr_model(model_name):
        return ("<|audio_start|>", "<|audio_end|>", "<|audio_pad|>")
    return ("<|audio_start|>", "<|audio_end|>", "<|audio_pad|>")


def _sanitize_audio_suffix(filename: str | None, default: str = ".bin") -> str:
    suffix = Path(filename).suffix.lower() if filename else ""
    if suffix in _ALLOWED_AUDIO_SUFFIXES:
        return suffix
    return default


def _resample_linear(
    pcm: np.ndarray,
    src_rate: int,
    dst_rate: int,
    *,
    max_duration_sec: float = DEFAULT_ASR_MAX_DURATION_SECONDS,
) -> np.ndarray:
    if src_rate == dst_rate or pcm.size == 0:
        return pcm.astype(np.float32, copy=False)
    dst_len = max(1, int(round(pcm.size * (dst_rate / float(src_rate)))))
    max_samples = int((max(1.0, float(max_duration_sec)) + 2.0) * dst_rate)
    if dst_len > max_samples:
        raise AudioError(
            f"Resampled audio length ({dst_len} samples) exceeds maximum allowed duration ({max_duration_sec:.0f}s).",
            status_code=413,
        )
    if dst_len == 1 or pcm.size == 1:
        return np.full((dst_len,), float(pcm[0]), dtype=np.float32)

    pcm_f32 = np.asarray(pcm, dtype=np.float32)
    out = np.empty(dst_len, dtype=np.float32)
    scale = float(pcm_f32.size - 1) / float(dst_len - 1)
    chunk_size = 524_288
    for start in range(0, dst_len, chunk_size):
        end = min(dst_len, start + chunk_size)
        pos = np.arange(start, end, dtype=np.float64) * scale
        idx0 = np.floor(pos).astype(np.intp)
        idx1 = np.minimum(idx0 + 1, pcm_f32.size - 1)
        frac = (pos - idx0).astype(np.float32)
        out[start:end] = pcm_f32[idx0] * (1.0 - frac) + pcm_f32[idx1] * frac
    return out


def _decode_wav_bytes(
    raw_bytes: bytes,
    target_rate: int = DEFAULT_ASR_SAMPLE_RATE,
    *,
    max_duration_sec: float = DEFAULT_ASR_MAX_DURATION_SECONDS,
) -> np.ndarray:
    with wave.open(io.BytesIO(raw_bytes), "rb") as wf:
        n_channels = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        framerate = wf.getframerate()
        n_frames = wf.getnframes()
        if n_channels <= 0 or framerate <= 0:
            raise AudioError("Invalid WAV header (channels or sample rate <= 0).")
        if (
            framerate < DEFAULT_ASR_MIN_SAMPLE_RATE
            or framerate > DEFAULT_ASR_MAX_SAMPLE_RATE
        ):
            raise AudioError(
                f"Unsupported WAV sample rate {framerate} Hz "
                f"(expected {DEFAULT_ASR_MIN_SAMPLE_RATE}..{DEFAULT_ASR_MAX_SAMPLE_RATE} Hz)."
            )
        if n_frames > 0 and (float(n_frames) / float(framerate)) > (
            max(1.0, float(max_duration_sec)) + 1.0
        ):
            raise AudioError(
                f"Audio duration exceeds maximum allowed ({max_duration_sec:.0f}s).",
                status_code=413,
            )
        frames = wf.readframes(n_frames)
    if sampwidth == 1:
        arr = (np.frombuffer(frames, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
    elif sampwidth == 2:
        arr = np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0
    elif sampwidth == 3:
        raw = np.frombuffer(frames, dtype=np.uint8).reshape(-1, 3)
        vals = (
            raw[:, 0].astype(np.int32)
            | (raw[:, 1].astype(np.int32) << 8)
            | (raw[:, 2].astype(np.int32) << 16)
        )
        vals = np.where(vals >= 0x800000, vals - 0x1000000, vals)
        arr = vals.astype(np.float32) / 8388608.0
    elif sampwidth == 4:
        arr = np.frombuffer(frames, dtype="<i4").astype(np.float32) / 2147483648.0
    else:
        raise AudioError(f"Unsupported WAV sample width: {sampwidth} bytes.")

    if n_channels > 1:
        usable = (arr.size // n_channels) * n_channels
        arr = arr[:usable].reshape(-1, n_channels).mean(axis=1)
    return _resample_linear(
        arr, framerate, target_rate, max_duration_sec=max_duration_sec
    )


def decode_audio_to_pcm16k(
    raw_bytes: bytes,
    *,
    filename: str | None = None,
    max_bytes: int = DEFAULT_MAX_AUDIO_BYTES,
    max_duration_sec: float = DEFAULT_ASR_MAX_DURATION_SECONDS,
) -> tuple[np.ndarray, float]:
    """Decode audio bytes (WAV natively, or MP3/M4A/OGG/FLAC/WebM via ffmpeg) to mono 16 kHz float32."""
    if not raw_bytes:
        raise AudioError("Audio payload is empty.")
    if len(raw_bytes) > max_bytes:
        raise AudioError(
            f"Audio exceeds maximum allowed size ({max_bytes // (1024 * 1024)} MiB).",
            status_code=413,
        )

    # Reject playlist/concat scripts that could abuse ffmpeg demuxers for SSRF/LFI
    head_stripped = raw_bytes[:256].lstrip(b"\xef\xbb\xbf \t\r\n").lower()
    if head_stripped.startswith((b"#extm3u", b"ffconcat ")):
        raise AudioError(
            "Playlist/concat files are blocked for security reasons.", status_code=400
        )

    is_riff_wav = raw_bytes[:4] == b"RIFF" and raw_bytes[8:12] == b"WAVE"
    if is_riff_wav:
        try:
            pcm = _decode_wav_bytes(
                raw_bytes,
                DEFAULT_ASR_SAMPLE_RATE,
                max_duration_sec=max_duration_sec,
            )
            return pcm, float(pcm.size) / float(DEFAULT_ASR_SAMPLE_RATE)
        except AudioError:
            raise
        except Exception:
            # Fall through to ffmpeg for non-PCM WAV (e.g. IEEE float, ADPCM)
            pass

    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise AudioError(
            "Unsupported audio format for built-in WAV decoder and `ffmpeg` is not installed. "
            "Provide uncompressed PCM WAV or install ffmpeg.",
            status_code=415,
        )

    eff_max_dur = max(1.0, float(max_duration_sec))
    max_pcm_bytes = int((eff_max_dur + 2.0) * DEFAULT_ASR_SAMPLE_RATE * 4)

    # Try pipe:0 first (fast zero-temp-file path per asr-parakeet-api.md),
    # then fall back to a temp file for seekable containers such as M4A/MP4.
    try:
        with tempfile.TemporaryDirectory(prefix="rkllm-ff-") as tmpdir:
            proc = run_isolated_subprocess(
                [
                    ffmpeg_bin,
                    "-nostdin",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-protocol_whitelist",
                    "pipe",
                    "-i",
                    "pipe:0",
                    "-t",
                    f"{eff_max_dur + 1.0:.2f}",
                    "-vn",
                    "-ac",
                    "1",
                    "-ar",
                    str(DEFAULT_ASR_SAMPLE_RATE),
                    "-f",
                    "f32le",
                    "pipe:1",
                ],
                input_bytes=raw_bytes,
                timeout=120.0,
                cwd=tmpdir,
                work_dir=tmpdir,
                use_tini=True,
                max_stdout_bytes=max_pcm_bytes,
                kill_pg_on_exit=True,
            )
            if proc.timed_out:
                raise AudioError(
                    "ffmpeg audio decoding timed out after 120s.", status_code=504
                )
            if proc.returncode != 0 or not proc.stdout:
                suffix = _sanitize_audio_suffix(filename, default=".bin")
                in_path = Path(tmpdir) / f"input{suffix}"
                in_path.write_bytes(raw_bytes)
                proc = run_isolated_subprocess(
                    [
                        ffmpeg_bin,
                        "-nostdin",
                        "-hide_banner",
                        "-loglevel",
                        "error",
                        "-protocol_whitelist",
                        "file,pipe",
                        "-i",
                        str(in_path),
                        "-t",
                        f"{eff_max_dur + 1.0:.2f}",
                        "-vn",
                        "-ac",
                        "1",
                        "-ar",
                        str(DEFAULT_ASR_SAMPLE_RATE),
                        "-f",
                        "f32le",
                        "pipe:1",
                    ],
                    timeout=120.0,
                    cwd=tmpdir,
                    work_dir=tmpdir,
                    use_tini=True,
                    max_stdout_bytes=max_pcm_bytes,
                    kill_pg_on_exit=True,
                )
                if proc.timed_out:
                    raise AudioError(
                        "ffmpeg audio decoding timed out after 120s.", status_code=504
                    )
    except FileConvertError as exc:
        raise AudioError(exc.message, status_code=exc.status_code) from exc
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        logger.warning(
            "ffmpeg audio decoding failed (exit %s): %s",
            proc.returncode,
            err[:400],
        )
        raise AudioError(
            f"Failed to decode audio with ffmpeg (exit {proc.returncode}).",
            status_code=400,
        )
    pcm = np.frombuffer(proc.stdout, dtype="<f4").copy()
    if pcm.size == 0:
        raise AudioError("Decoded audio contains zero samples.")
    duration_sec = float(pcm.size) / float(DEFAULT_ASR_SAMPLE_RATE)
    if duration_sec > eff_max_dur + 0.5:
        raise AudioError(
            f"Audio duration ({duration_sec:.1f}s) exceeds maximum allowed ({eff_max_dur:.0f}s).",
            status_code=413,
        )
    return pcm, duration_sec


def write_pcm16k_wav(pcm: np.ndarray, path: Path) -> None:
    clipped = np.clip(pcm, -1.0, 1.0)
    int16_pcm = np.round(clipped * 32767.0).astype("<i2")
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(DEFAULT_ASR_SAMPLE_RATE)
        wf.writeframes(int16_pcm.tobytes())


def chunk_pcm_audio(
    pcm: np.ndarray,
    *,
    max_seconds: float,
    overlap_seconds: float = 1.0,
    sample_rate: int = DEFAULT_ASR_SAMPLE_RATE,
) -> list[tuple[float, float, np.ndarray]]:
    """Split PCM audio into [(start_sec, end_sec, chunk_pcm), ...] windows."""
    if pcm.size == 0:
        return []
    max_samples = max(sample_rate, int(round(max_seconds * sample_rate)))
    if pcm.size <= max_samples:
        return [(0.0, float(pcm.size) / float(sample_rate), pcm)]
    overlap = max(0, min(int(round(overlap_seconds * sample_rate)), max_samples // 4))
    step = max(1, max_samples - overlap)
    chunks: list[tuple[float, float, np.ndarray]] = []
    pos = 0
    while pos < pcm.size:
        end = min(pcm.size, pos + max_samples)
        chunks.append(
            (pos / float(sample_rate), end / float(sample_rate), pcm[pos:end])
        )
        if end >= pcm.size:
            break
        pos += step
    return chunks


def build_gemma4_mel_filters(
    n_freqs: int,
    n_mels: int,
    *,
    f_min: float = GEMMA4_F_MIN,
    f_max: float = GEMMA4_F_MAX,
    sample_rate: int = GEMMA4_SAMPLE_RATE,
    fft_length: int = GEMMA4_FFT_LENGTH,
) -> np.ndarray:
    """USM-style HTK mel filterbank [n_freqs, n_mels] matching rknn-llm audio_utils.cc."""
    all_freqs = np.arange(n_freqs, dtype=np.float32) * (
        float(sample_rate) / float(fft_length)
    )
    m_min = 2595.0 * math.log10(1.0 + f_min / 700.0)
    m_max = 2595.0 * math.log10(1.0 + f_max / 700.0)
    m_pts = np.linspace(m_min, m_max, n_mels + 2, dtype=np.float64)
    f_pts = (700.0 * (np.power(10.0, m_pts / 2595.0) - 1.0)).astype(np.float32)
    f_diff = np.diff(f_pts)
    f_diff = np.where(f_diff == 0.0, 1e-12, f_diff)

    down = (all_freqs[:, None] - f_pts[None, :-2]) / f_diff[None, :-1]
    up = (f_pts[None, 2:] - all_freqs[:, None]) / f_diff[None, 1:]
    return np.maximum(0.0, np.minimum(down, up)).astype(np.float32)


def gemma4_audio_preprocess(
    pcm: np.ndarray,
    *,
    n_mels: int,
    n_frame: int,
    mel_filters: np.ndarray | None = None,
) -> tuple[np.ndarray, np.ndarray, int]:
    """Compute Gemma-4 log-mel features [n_frame, n_mels] and valid mask [n_frame]."""
    frame_length = GEMMA4_FRAME_LENGTH
    fft_length = GEMMA4_FFT_LENGTH
    hop_length = GEMMA4_HOP_LENGTH
    n_freqs = fft_length // 2 + 1
    pad_left = GEMMA4_SEMI_CAUSAL_LEFT
    pad_multiple = GEMMA4_PAD_TO_MULTIPLE
    mel_floor = GEMMA4_MEL_FLOOR

    if mel_filters is None:
        mel_filters = build_gemma4_mel_filters(n_freqs, n_mels)

    audio_length = int(pcm.size)
    l_pad = ((audio_length + pad_multiple - 1) // pad_multiple) * pad_multiple
    l_total = pad_left + l_pad
    min_buf = ((n_frame - 1) * hop_length + frame_length + 1) if n_frame > 0 else 0
    buf_size = max(l_total, min_buf) + 16
    padded_audio = np.zeros(buf_size, dtype=np.float32)
    if audio_length > 0:
        padded_audio[pad_left : pad_left + audio_length] = pcm.astype(
            np.float32, copy=False
        )

    rhs = audio_length + pad_left - frame_length
    n_valid = int((rhs + hop_length - 1) // hop_length) if rhs > 0 else 0
    actual_len = min(n_frame, max(0, n_valid))

    features = np.zeros((n_frame, n_mels), dtype=np.float32)
    mask = np.zeros((n_frame,), dtype=np.float32)
    if actual_len > 0:
        idx = (
            np.arange(actual_len, dtype=np.int64)[:, None] * hop_length
            + np.arange(frame_length, dtype=np.int64)[None, :]
        )
        frames = padded_audio[idx]
        window = 0.5 * (
            1.0
            - np.cos(
                2.0
                * np.pi
                * np.arange(frame_length, dtype=np.float32)
                / float(frame_length)
            )
        )
        windowed = frames * window[None, :]
        spec = np.fft.rfft(windowed, n=fft_length, axis=1)
        mag = np.abs(spec).astype(np.float32)
        mel = mag @ mel_filters
        features[:actual_len] = np.log(mel + mel_floor)
        mask[:actual_len] = 1.0

    return features, mask, actual_len


def whisper_audio_preprocess(
    pcm: np.ndarray,
    *,
    n_mels: int,
    n_frame: int,
    time_first: bool = False,
) -> np.ndarray:
    """Compute Whisper / Qwen3-ASR log-mel spectrogram."""
    n_fft = WHISPER_N_FFT
    hop = WHISPER_HOP_LENGTH
    n_freqs = n_fft // 2 + 1
    mel_filters = build_gemma4_mel_filters(
        n_freqs,
        n_mels,
        f_min=0.0,
        f_max=8000.0,
        sample_rate=WHISPER_SAMPLE_RATE,
        fft_length=n_fft,
    )
    target_samples = max(n_fft, (n_frame - 1) * hop + n_fft)
    padded = np.zeros(target_samples, dtype=np.float32)
    copy_len = min(int(pcm.size), target_samples)
    if copy_len > 0:
        padded[:copy_len] = pcm[:copy_len]
    idx = (
        np.arange(n_frame, dtype=np.int64)[:, None] * hop
        + np.arange(n_fft, dtype=np.int64)[None, :]
    )
    window = np.hanning(n_fft + 1)[:-1].astype(np.float32)
    frames = padded[idx] * window[None, :]
    power = (np.abs(np.fft.rfft(frames, n=n_fft, axis=1)) ** 2).astype(np.float32)
    mel = np.maximum(power @ mel_filters, 1e-10)
    log_mel = np.log10(mel)
    log_mel = np.maximum(log_mel, log_mel.max() - 8.0)
    log_mel = (log_mel + 4.0) / 4.0
    if time_first:
        return log_mel.astype(np.float32)  # [n_frame, n_mels]
    return log_mel.T.astype(np.float32)  # [n_mels, n_frame]


class RKNNAudioEncoder:
    """Lazy-loaded RKNN v2.0.0 audio encoder wrapper with float16 input support and LRU cache."""

    def __init__(
        self,
        model_path: str,
        *,
        core_num: int = 3,
        keep_loaded: bool = True,
        cache_size: int = 8,
        rknn_lib=None,
    ):
        self.model_path = str(model_path)
        self.core_num = int(core_num)
        self.keep_loaded = bool(keep_loaded)
        self.cache_size = max(0, int(cache_size))
        self._rknn_lib_override = rknn_lib
        self._lib = None
        self._ctx: RknnContext | None = None
        self._lock = threading.Lock()
        self._cache: OrderedDict[str, EncodedAudio] = OrderedDict()

        self.n_input = 0
        self.n_output = 0
        self.max_frames = 0
        self.mel_bins = 0
        self.input0_time_first = True
        self.input0_type = RKNN_TENSOR_FLOAT16
        self.n_audio_tokens = 0
        self.embed_size = 0
        self._mel_filters: np.ndarray | None = None

    @property
    def max_chunk_seconds(self) -> float:
        if self.max_frames > 0:
            # 10 ms hop @ 16 kHz -> max_frames * 0.01s
            return max(
                5.0,
                float(self.max_frames)
                * (GEMMA4_HOP_LENGTH / float(DEFAULT_ASR_SAMPLE_RATE))
                - 0.5,
            )
        return 29.0

    def _get_lib(self):
        if self._lib is None:
            lib = (
                self._rknn_lib_override
                if self._rknn_lib_override is not None
                else get_rknn_lib()
            )
            self._lib = configure_rknn_lib(lib)
        return self._lib

    def load(self) -> None:
        with self._lock:
            self._load_locked()

    def _load_locked(self) -> None:
        if self._ctx is not None:
            return
        if self._rknn_lib_override is None and not Path(self.model_path).is_file():
            raise AudioError(
                f"RKNN audio model file not found: {self.model_path}",
                status_code=500,
            )
        lib = self._get_lib()
        ctx = RknnContext(0)
        path_bytes = self.model_path.encode("utf-8")
        ret = lib.rknn_init(ctypes.byref(ctx), ctypes.c_char_p(path_bytes), 0, 0, None)
        if ret != RKNN_SUCC:
            raise AudioError(
                f"rknn_init failed for audio encoder '{self.model_path}' (code {ret}).",
                status_code=500,
            )
        try:
            mask = (
                RKNN_NPU_CORE_0_1_2
                if self.core_num >= 3
                else (
                    RKNN_NPU_CORE_0_1
                    if self.core_num == 2
                    else (RKNN_NPU_CORE_0 if self.core_num == 1 else RKNN_NPU_CORE_AUTO)
                )
            )
            ret = lib.rknn_set_core_mask(ctx, mask)
            if ret != RKNN_SUCC:
                raise AudioError(
                    f"rknn_set_core_mask failed for audio encoder (code {ret}).",
                    status_code=500,
                )

            io_num = RknnInputOutputNum()
            ret = lib.rknn_query(
                ctx, RKNN_QUERY_IN_OUT_NUM, ctypes.byref(io_num), ctypes.sizeof(io_num)
            )
            if ret != RKNN_SUCC or io_num.n_input < 1 or io_num.n_output < 1:
                raise AudioError(
                    f"Unexpected RKNN audio encoder I/O counts (ret={ret}, in={io_num.n_input}, out={io_num.n_output}).",
                    status_code=500,
                )
            self.n_input = int(io_num.n_input)
            self.n_output = int(io_num.n_output)

            in0 = RknnTensorAttr()
            in0.index = 0
            ret = lib.rknn_query(
                ctx, RKNN_QUERY_INPUT_ATTR, ctypes.byref(in0), ctypes.sizeof(in0)
            )
            if ret != RKNN_SUCC:
                raise AudioError(
                    f"rknn_query(INPUT_ATTR) failed for audio encoder (code {ret}).",
                    status_code=500,
                )
            dims = [int(in0.dims[i]) for i in range(max(1, int(in0.n_dims)))]
            if len(dims) >= 3:
                d1, d2 = dims[1], dims[2]
            elif len(dims) == 2:
                d1, d2 = dims[0], dims[1]
            else:
                d1, d2 = 3000, 128

            # 2-input Gemma4 encoder is always [1, max_frames, mel_bins];
            # for 1-input encoders distinguish [1, mel_bins, max_frames] vs [1, max_frames, mel_bins].
            if self.n_input >= 2 or d1 >= d2:
                self.max_frames = d1
                self.mel_bins = d2
                self.input0_time_first = True
            else:
                self.mel_bins = d1
                self.max_frames = d2
                self.input0_time_first = False
            self.input0_type = (
                int(in0.type)
                if int(in0.type) in (RKNN_TENSOR_FLOAT16, RKNN_TENSOR_FLOAT32)
                else RKNN_TENSOR_FLOAT16
            )

            out0 = RknnTensorAttr()
            out0.index = 0
            ret = lib.rknn_query(
                ctx, RKNN_QUERY_OUTPUT_ATTR, ctypes.byref(out0), ctypes.sizeof(out0)
            )
            if ret != RKNN_SUCC:
                raise AudioError(
                    f"rknn_query(OUTPUT_ATTR) failed for audio encoder (code {ret}).",
                    status_code=500,
                )
            odims = [int(out0.dims[i]) for i in range(max(1, int(out0.n_dims)))]
            if len(odims) >= 3:
                self.n_audio_tokens = odims[1]
                self.embed_size = odims[2]
            elif len(odims) == 2:
                self.n_audio_tokens = odims[0]
                self.embed_size = odims[1]
            else:
                raise AudioError(
                    f"Unsupported audio encoder output dims: {odims}",
                    status_code=500,
                )

            self._mel_filters = build_gemma4_mel_filters(
                GEMMA4_FFT_LENGTH // 2 + 1, self.mel_bins
            )
            self._ctx = ctx
        except Exception:
            try:
                lib.rknn_destroy(ctx)
            except Exception:
                pass
            raise

    def release(self) -> None:
        with self._lock:
            self._release_locked()

    def _release_locked(self) -> None:
        if self._ctx is not None:
            ctx = self._ctx
            self._ctx = None
            try:
                self._get_lib().rknn_destroy(ctx)
            except Exception:
                pass

    def clear_cache(self) -> None:
        with self._lock:
            self._cache.clear()

    def encode_pcm16k(self, pcm: np.ndarray) -> EncodedAudio:
        pcm_f32 = np.ascontiguousarray(pcm, dtype=np.float32)
        digest = hashlib.sha256(pcm_f32.tobytes()).hexdigest()
        with self._lock:
            if self.cache_size > 0 and digest in self._cache:
                self._cache.move_to_end(digest)
                return self._cache[digest]

            loaded_on_demand = False
            if self._ctx is None:
                self._load_locked()
                loaded_on_demand = not self.keep_loaded
            try:
                encoded = self._run_locked(pcm_f32)
            finally:
                if loaded_on_demand:
                    self._release_locked()

            if self.cache_size > 0:
                self._cache[digest] = encoded
                self._cache.move_to_end(digest)
                while len(self._cache) > self.cache_size:
                    self._cache.popitem(last=False)
            return encoded

    def _run_locked(self, pcm: np.ndarray) -> EncodedAudio:
        assert self._ctx is not None
        lib = self._get_lib()

        if self.n_input >= 2:
            feat_f32, mask_f32, _actual = gemma4_audio_preprocess(
                pcm,
                n_mels=self.mel_bins,
                n_frame=self.max_frames,
                mel_filters=self._mel_filters,
            )
            dtype = (
                np.float16 if self.input0_type == RKNN_TENSOR_FLOAT16 else np.float32
            )
            feat_arr = np.ascontiguousarray(feat_f32, dtype=dtype)
            mask_arr = np.ascontiguousarray(mask_f32, dtype=dtype)
            feat_buf = ctypes.create_string_buffer(feat_arr.tobytes(), feat_arr.nbytes)
            mask_buf = ctypes.create_string_buffer(mask_arr.tobytes(), mask_arr.nbytes)

            inputs = (RknnInput * 2)()
            inputs[0].index = 0
            inputs[0].type = self.input0_type
            inputs[0].fmt = RKNN_TENSOR_UNDEFINED
            inputs[0].size = feat_arr.nbytes
            inputs[0].buf = ctypes.cast(feat_buf, ctypes.c_void_p)

            inputs[1].index = 1
            inputs[1].type = self.input0_type
            inputs[1].fmt = RKNN_TENSOR_UNDEFINED
            inputs[1].size = mask_arr.nbytes
            inputs[1].buf = ctypes.cast(mask_buf, ctypes.c_void_p)
            n_in = 2
        else:
            feat_f32 = whisper_audio_preprocess(
                pcm,
                n_mels=self.mel_bins,
                n_frame=self.max_frames,
                time_first=self.input0_time_first,
            )
            dtype = (
                np.float16 if self.input0_type == RKNN_TENSOR_FLOAT16 else np.float32
            )
            feat_arr = np.ascontiguousarray(feat_f32, dtype=dtype)
            feat_buf = ctypes.create_string_buffer(feat_arr.tobytes(), feat_arr.nbytes)
            mask_buf = None

            inputs = (RknnInput * 1)()
            inputs[0].index = 0
            inputs[0].type = self.input0_type
            inputs[0].fmt = RKNN_TENSOR_UNDEFINED
            inputs[0].size = feat_arr.nbytes
            inputs[0].buf = ctypes.cast(feat_buf, ctypes.c_void_p)
            n_in = 1

        ret = lib.rknn_inputs_set(self._ctx, n_in, inputs)
        if ret != RKNN_SUCC:
            raise AudioError(
                f"rknn_inputs_set failed for audio encoder (code {ret}).",
                status_code=500,
            )

        ret = lib.rknn_run(self._ctx, None)
        if ret != RKNN_SUCC:
            raise AudioError(
                f"rknn_run failed for audio encoder (code {ret}).", status_code=500
            )

        outputs = (RknnOutput * self.n_output)()
        for i in range(self.n_output):
            outputs[i].want_float = 1
            outputs[i].is_prealloc = 0
            outputs[i].index = i
        ret = lib.rknn_outputs_get(self._ctx, self.n_output, outputs, None)
        if ret != RKNN_SUCC:
            raise AudioError(
                f"rknn_outputs_get failed for audio encoder (code {ret}).",
                status_code=500,
            )

        try:
            expected_bytes = self.n_audio_tokens * self.embed_size * 4
            per_output_bytes: list[bytes] = []
            for i in range(self.n_output):
                if not outputs[i].buf or int(outputs[i].size) < expected_bytes:
                    raise AudioError(
                        f"Audio encoder output[{i}] buffer too small ({outputs[i].size} < {expected_bytes}).",
                        status_code=500,
                    )
                per_output_bytes.append(
                    ctypes.string_at(outputs[i].buf, expected_bytes)
                )
        finally:
            lib.rknn_outputs_release(self._ctx, self.n_output, outputs)

        if self.n_output == 1:
            combined = per_output_bytes[0]
        else:
            # Interleave multi-output tensors in token order matching read_encoder_outputs()
            token_bytes = self.embed_size * 4
            parts: list[bytes] = []
            for tok in range(self.n_audio_tokens):
                off = tok * token_bytes
                for ob in per_output_bytes:
                    parts.append(ob[off : off + token_bytes])
            combined = b"".join(parts)

        return EncodedAudio(
            embed_bytes=combined,
            n_audio_tokens=self.n_audio_tokens,
            embed_size=self.embed_size,
            n_outputs=self.n_output,
        )


class ExternalCommandASRBackend:
    """Run an external local ASR CLI (e.g. whisper-cli, faster-whisper, RKNN whisper) safely."""

    def __init__(
        self,
        command_template: str,
        *,
        model_label: str = "external-asr",
        timeout_seconds: int = DEFAULT_ASR_TIMEOUT_SECONDS,
    ):
        self.command_template = command_template.strip()
        if not self.command_template:
            raise AudioError("ASR command template cannot be empty.", status_code=500)
        self.model_label = model_label
        self.timeout_seconds = max(10, int(timeout_seconds))

    def transcribe(
        self,
        raw_bytes: bytes,
        *,
        filename: str | None = None,
        language: str | None = None,
        prompt: str | None = None,
    ) -> TranscriptionResult:
        if not raw_bytes:
            raise AudioError("Audio payload is empty.")
        if len(raw_bytes) > DEFAULT_MAX_AUDIO_BYTES:
            raise AudioError("Audio exceeds maximum allowed size.", status_code=413)

        tokens = shlex.split(self.command_template)
        if not tokens:
            raise AudioError(
                "ASR command template parsed to empty argv.", status_code=500
            )

        uses_wav = any("{input_wav}" in t for t in tokens)
        duration: float | None = None

        with tempfile.TemporaryDirectory(prefix="rkllm-asr-") as tmp_dir:
            tmp_root = Path(tmp_dir)
            suffix = _sanitize_audio_suffix(filename, default=".wav")
            in_path = tmp_root / f"input{suffix}"
            in_path.write_bytes(raw_bytes)

            wav_path = tmp_root / "input_16k.wav"
            if uses_wav:
                pcm, duration = decode_audio_to_pcm16k(raw_bytes, filename=filename)
                write_pcm16k_wav(pcm, wav_path)
            elif raw_bytes[:4] == b"RIFF" and raw_bytes[8:12] == b"WAVE":
                try:
                    _pcm, duration = decode_audio_to_pcm16k(
                        raw_bytes, filename=filename
                    )
                except Exception:
                    duration = None

            lang_val = (language or "").strip()
            if lang_val:
                if not _SAFE_ASR_LANG_RE.fullmatch(lang_val) or lang_val.startswith("-"):
                    raise AudioError(
                        f"Invalid ASR language code '{lang_val}'.", status_code=400
                    )
            prompt_val = re.sub(r"[\x00-\x1f\x7f]+", " ", (prompt or "")).strip()[:1000]
            if prompt_val.startswith("-"):
                prompt_val = " " + prompt_val

            out_dir = tmp_root / "out"
            out_dir.mkdir(exist_ok=True)

            # Single-pass placeholder substitution prevents chained re-expansion
            mapping = {
                "input": str(in_path),
                "input_wav": str(wav_path),
                "output_dir": str(out_dir),
                "language": lang_val or "auto",
                "prompt": prompt_val,
            }
            argv = [
                _ASR_PLACEHOLDER_RE.sub(lambda m: mapping[m.group(1)], tok)
                for tok in tokens
            ]

            try:
                proc = run_isolated_subprocess(
                    argv,
                    timeout=float(self.timeout_seconds),
                    cwd=tmp_root,
                    work_dir=tmp_root,
                    use_tini=True,
                    max_stdout_bytes=10 * 1024 * 1024,
                    kill_pg_on_exit=True,
                )
            except FileConvertError as exc:
                raise AudioError(exc.message, status_code=exc.status_code) from exc

            if proc.timed_out:
                raise AudioError(
                    f"ASR command timed out after {self.timeout_seconds}s.",
                    status_code=504,
                )

            if proc.returncode != 0:
                err = (
                    (proc.stderr or proc.stdout)
                    .decode("utf-8", errors="replace")
                    .strip()
                )
                raise AudioError(
                    f"ASR command failed (exit {proc.returncode}): {err[:400]}",
                    status_code=502,
                )

            raw_out = proc.stdout.decode("utf-8", errors="replace").strip()
            # Also check if the CLI wrote a .json or .txt output file into {output_dir}
            if not raw_out:
                for candidate in sorted(out_dir.iterdir()):
                    if (
                        candidate.is_file()
                        and not candidate.is_symlink()
                        and candidate.suffix.lower() in (".json", ".txt")
                    ):
                        if candidate.stat().st_size > 10 * 1024 * 1024:
                            raise AudioError(
                                "ASR output file exceeds maximum size limit.",
                                status_code=413,
                            )
                        raw_out = candidate.read_text(
                            encoding="utf-8", errors="replace"
                        ).strip()
                        if raw_out:
                            break

            text, segments, detected_lang = _parse_external_asr_output(raw_out)
            return TranscriptionResult(
                text=text,
                language=detected_lang or (lang_val or None),
                duration=duration,
                segments=segments,
                backend="command",
                model=self.model_label,
            )


def _parse_external_asr_output(
    raw_out: str,
) -> tuple[str, list[TranscriptionSegment], str | None]:
    if not raw_out:
        return "", [], None
    if raw_out.startswith("{"):
        try:
            obj = json.loads(raw_out)
            if isinstance(obj, dict):
                text = str(obj.get("text") or "").strip()
                lang = str(obj["language"]).strip() if obj.get("language") else None
                segs: list[TranscriptionSegment] = []
                raw_segs = obj.get("segments") or obj.get("transcription") or []
                if isinstance(raw_segs, list):
                    for idx, s in enumerate(raw_segs):
                        if not isinstance(s, dict):
                            continue
                        st = float(s.get("start", 0.0) or 0.0)
                        en = float(s.get("end", st) or st)
                        tx = str(s.get("text") or "").strip()
                        if tx:
                            segs.append(
                                TranscriptionSegment(id=idx, start=st, end=en, text=tx)
                            )
                if not text and segs:
                    text = " ".join(s.text for s in segs).strip()
                return text, segs, lang
        except Exception:
            pass
    return raw_out.strip(), [], None


def _resolve_parakeet_files(model_dir: Path) -> tuple[Path, Path, Path, Path]:
    """Locate encoder, decoder, joiner ONNX models and tokens.txt inside a Parakeet TDT dir."""
    if not model_dir.is_dir():
        raise AudioError(
            f"Parakeet ASR model directory not found: {model_dir}",
            status_code=503,
        )

    def _pick(candidates: list[str]) -> Path:
        for name in candidates:
            p = model_dir / name
            if p.is_file():
                return p
        raise AudioError(
            f"Missing required Parakeet model file in {model_dir} (expected one of: {', '.join(candidates)}).",
            status_code=503,
        )

    encoder = _pick(["encoder.int8.onnx", "encoder.onnx"])
    decoder = _pick(["decoder.int8.onnx", "decoder.onnx"])
    joiner = _pick(["joiner.int8.onnx", "joiner.onnx"])
    tokens = _pick(["tokens.txt"])
    return encoder, decoder, joiner, tokens


def _discover_silero_vad(
    model_dir: Path, explicit_vad_path: str | Path | None
) -> Path | None:
    if explicit_vad_path:
        p = Path(os.path.expanduser(str(explicit_vad_path))).resolve()
        if not p.is_file():
            raise AudioError(
                f"Configured Silero VAD model file not found: {p}",
                status_code=503,
            )
        return p
    for candidate in (
        model_dir / "silero_vad.onnx",
        model_dir.parent / "silero_vad.onnx",
    ):
        if candidate.is_file():
            return candidate
    return None


class ParakeetASRBackend:
    """NVIDIA Parakeet TDT 0.6B v3 (sherpa-onnx) CPU ASR service with per-request Silero VAD.

    Implements the architecture in asr-parakeet-api.md:
    - Runs on Cortex-A76 CPU cores (zero NPU contention with RKLLM).
    - Loads OfflineRecognizer once as a singleton (model_type='nemo_transducer').
    - Creates a fresh Silero VoiceActivityDetector per long-audio request or WebSocket stream.
    - Supports 25 European languages (including Finnish & English) with automatic language detection
      and SentencePiece word-level timestamps.
    """

    def __init__(
        self,
        model_dir: str | Path,
        *,
        vad_model_path: str | Path | None = None,
        num_threads: int = DEFAULT_ASR_NUM_THREADS,
        direct_decode_max_sec: float = DEFAULT_PARAKEET_DIRECT_MAX_SEC,
        max_upload_bytes: int = DEFAULT_MAX_AUDIO_BYTES,
        max_duration_sec: float = DEFAULT_ASR_MAX_DURATION_SECONDS,
        model_label: str = DEFAULT_PARAKEET_MODEL_ID,
        sherpa_module: Any = None,
    ) -> None:
        self.model_dir = Path(os.path.expanduser(str(model_dir))).resolve()
        self.explicit_vad_path = vad_model_path
        self.vad_model_path: Path | None = None
        self.num_threads = max(1, int(num_threads))
        self.direct_decode_max_sec = max(1.0, float(direct_decode_max_sec))
        self.max_upload_bytes = max(1024, int(max_upload_bytes))
        self.max_duration_sec = max(1.0, float(max_duration_sec))
        self.model_label = (model_label or DEFAULT_PARAKEET_MODEL_ID).strip()
        self._sherpa_override = sherpa_module
        self._sherpa: Any = None
        self._recognizer: Any = None
        self._lock = threading.Lock()

    @property
    def is_loaded(self) -> bool:
        return self._recognizer is not None

    @property
    def has_vad(self) -> bool:
        if self.vad_model_path is not None:
            return True
        if self._sherpa_override is not None and self.explicit_vad_path:
            return True
        try:
            return (
                _discover_silero_vad(self.model_dir, self.explicit_vad_path) is not None
            )
        except AudioError:
            return False

    def _get_sherpa(self) -> Any:
        if self._sherpa is None:
            if self._sherpa_override is not None:
                self._sherpa = self._sherpa_override
            else:
                try:
                    import sherpa_onnx  # type: ignore[import-not-found]
                except ImportError as exc:
                    raise AudioError(
                        "sherpa-onnx is not installed. Install `sherpa-onnx` to use the Parakeet ASR backend.",
                        status_code=503,
                    ) from exc
                self._sherpa = sherpa_onnx
        return self._sherpa

    def load(self) -> None:
        """Load the singleton OfflineRecognizer once (safe to call repeatedly)."""
        with self._lock:
            if self._recognizer is not None:
                return
            sherpa = self._get_sherpa()
            if self._sherpa_override is None:
                encoder, decoder, joiner, tokens = _resolve_parakeet_files(
                    self.model_dir
                )
                self.vad_model_path = _discover_silero_vad(
                    self.model_dir, self.explicit_vad_path
                )
            else:
                encoder = self.model_dir / "encoder.int8.onnx"
                decoder = self.model_dir / "decoder.int8.onnx"
                joiner = self.model_dir / "joiner.int8.onnx"
                tokens = self.model_dir / "tokens.txt"
                self.vad_model_path = (
                    Path(os.path.expanduser(str(self.explicit_vad_path))).resolve()
                    if self.explicit_vad_path
                    else None
                )

            self._recognizer = sherpa.OfflineRecognizer.from_transducer(
                encoder=str(encoder),
                decoder=str(decoder),
                joiner=str(joiner),
                tokens=str(tokens),
                model_type="nemo_transducer",
                num_threads=self.num_threads,
                provider="cpu",
                decoding_method="greedy_search",
            )

    def create_vad(
        self,
        *,
        threshold: float = 0.5,
        min_silence_duration: float = 0.5,
        min_speech_duration: float = 0.25,
        max_speech_duration: float = 20.0,
        buffer_size_in_seconds: float = 120.0,
    ) -> Any:
        """Create a fresh per-request / per-WebSocket Silero VoiceActivityDetector."""
        self.load()
        if self.vad_model_path is None:
            raise AudioError(
                "Silero VAD model (`silero_vad.onnx`) is required for VAD segmentation and streaming. "
                "Place `silero_vad.onnx` alongside the Parakeet model directory or set `--asr-vad-model`.",
                status_code=503,
            )
        sherpa = self._get_sherpa()
        vad_cfg = sherpa.VadModelConfig(
            silero_vad=sherpa.SileroVadModelConfig(
                model=str(self.vad_model_path),
                threshold=threshold,
                min_silence_duration=min_silence_duration,
                min_speech_duration=min_speech_duration,
                max_speech_duration=max_speech_duration,
                window_size=512,
            ),
            sample_rate=DEFAULT_ASR_SAMPLE_RATE,
            num_threads=1,
            provider="cpu",
        )
        return sherpa.VoiceActivityDetector(
            vad_cfg,
            buffer_size_in_seconds=buffer_size_in_seconds,
        )

    def decode_slice(
        self,
        samples: np.ndarray,
        offset_sec: float,
        seg_id: int,
    ) -> TranscriptionSegment | None:
        """Decode a single 16 kHz mono float32 PCM slice into a TranscriptionSegment."""
        self.load()
        pcm_f32 = np.ascontiguousarray(samples, dtype=np.float32)
        if pcm_f32.size == 0:
            return None
        stream = self._recognizer.create_stream()
        stream.accept_waveform(DEFAULT_ASR_SAMPLE_RATE, pcm_f32)
        self._recognizer.decode_stream(stream)
        res = stream.result
        text = str(getattr(res, "text", "") or "").strip()
        if not text:
            return None

        duration = float(pcm_f32.size) / float(DEFAULT_ASR_SAMPLE_RATE)
        end_sec = offset_sec + duration
        raw_tokens = list(getattr(res, "tokens", None) or [])
        raw_timestamps = list(getattr(res, "timestamps", None) or [])
        words = (
            tokens_to_words(raw_tokens, raw_timestamps, offset_sec, end_sec)
            if raw_tokens and raw_timestamps
            else []
        )
        return TranscriptionSegment(
            id=seg_id,
            start=round(offset_sec, 3),
            end=round(end_sec, 3),
            text=text,
            words=words,
        )

    def transcribe_pcm(
        self,
        samples: np.ndarray,
        *,
        use_vad: bool | None = None,
    ) -> TranscriptionResult:
        """Transcribe 16 kHz mono float32 PCM (direct <= 25s, Silero VAD for longer audio)."""
        self.load()
        pcm_f32 = np.ascontiguousarray(samples, dtype=np.float32)
        duration_sec = float(pcm_f32.size) / float(DEFAULT_ASR_SAMPLE_RATE)
        if duration_sec > self.max_duration_sec:
            raise AudioError(
                f"Audio duration ({duration_sec:.1f}s) exceeds maximum limit ({self.max_duration_sec:.0f}s).",
                status_code=413,
            )

        should_use_vad = (
            use_vad
            if use_vad is not None
            else (duration_sec > self.direct_decode_max_sec)
        )
        segments: list[TranscriptionSegment] = []

        if not should_use_vad:
            seg = self.decode_slice(pcm_f32, offset_sec=0.0, seg_id=0)
            if seg is not None:
                segments.append(seg)
        elif self.vad_model_path is not None:
            vad = self.create_vad(
                buffer_size_in_seconds=max(60.0, min(duration_sec + 10.0, 600.0))
            )
            window_size = 512
            seg_id = 0
            for start_idx in range(0, len(pcm_f32), window_size):
                chunk = pcm_f32[start_idx : start_idx + window_size]
                vad.accept_waveform(chunk)
                while not vad.empty():
                    seg_obj = vad.front
                    seg_samples = np.asarray(seg_obj.samples, dtype=np.float32)
                    offset_sec = float(seg_obj.start) / float(DEFAULT_ASR_SAMPLE_RATE)
                    vad.pop()
                    decoded = self.decode_slice(seg_samples, offset_sec, seg_id)
                    if decoded is not None:
                        segments.append(decoded)
                        seg_id += 1

            # Always flush trailing speech at end-of-file
            vad.flush()
            while not vad.empty():
                seg_obj = vad.front
                seg_samples = np.asarray(seg_obj.samples, dtype=np.float32)
                offset_sec = float(seg_obj.start) / float(DEFAULT_ASR_SAMPLE_RATE)
                vad.pop()
                decoded = self.decode_slice(seg_samples, offset_sec, seg_id)
                if decoded is not None:
                    segments.append(decoded)
                    seg_id += 1
        else:
            # Fallback if silero_vad.onnx is not present: fixed window chunks
            chunks = chunk_pcm_audio(
                pcm_f32,
                max_seconds=self.direct_decode_max_sec,
                overlap_seconds=0.5,
            )
            seg_id = 0
            for st_s, _en_s, chunk_pcm in chunks:
                decoded = self.decode_slice(chunk_pcm, st_s, seg_id)
                if decoded is not None:
                    segments.append(decoded)
                    seg_id += 1

        full_text = " ".join(s.text for s in segments).strip()
        return TranscriptionResult(
            text=full_text,
            language="auto",
            duration=round(duration_sec, 3),
            segments=segments,
            backend="parakeet",
            model=self.model_label,
        )

    def transcribe(
        self,
        raw_bytes: bytes,
        *,
        filename: str | None = None,
        language: str | None = None,
        prompt: str | None = None,
        use_vad: bool | None = None,
    ) -> TranscriptionResult:
        # language & prompt are accepted as OpenAI-compatible no-ops (Parakeet v3 auto-detects language)
        _ = (language, prompt)
        pcm, _dur = decode_audio_to_pcm16k(
            raw_bytes,
            filename=filename,
            max_bytes=self.max_upload_bytes,
        )
        return self.transcribe_pcm(pcm, use_vad=use_vad)
