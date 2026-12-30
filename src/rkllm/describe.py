from dataclasses import dataclass
from dataclasses import field
from pathlib import Path
from rkllm.file_convert import convert_image_bytes_to_png
from rkllm.file_convert import FileConvertError
from rkllm.file_convert import run_isolated_subprocess
from rkllm.file_convert import sniff_file_format
from typing import Any
from typing import Callable
from urllib.parse import urlparse
from xml.sax.saxutils import escape as xml_escape
import base64
import csv
import io
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import unicodedata
import urllib.error
import urllib.request
import zlib


DEFAULT_API_URL = "http://127.0.0.1:8080"
DEFAULT_TIMEOUT_SECONDS = 300.0
DEFAULT_MAX_IMAGE_SIZE = 896
DEFAULT_JPEG_QUALITY = 85
DEFAULT_PROMPT = "Describe this image concisely and accurately."
DEFAULT_STRUCTURED_PROMPT = (
    "Analyze this image and return a JSON object with keys: "
    '"title" (short 3-8 word title), '
    '"description" (concise 1-3 sentence visual description), and '
    '"keywords" (array of 5-12 short lowercase descriptive tags).'
)
DEFAULT_STRUCTURED_SYSTEM = (
    "You are an image cataloging assistant. Return ONLY a valid JSON object "
    'with keys "title" (string), "description" (string), and "keywords" (array of strings).'
)

MAX_SERVER_IMAGE_BYTES = 10 * 1024 * 1024  # Matches server vision limit
MAX_JPEG_APP1_PAYLOAD = 65533  # 65535 - 2 length bytes

SUPPORTED_FORMATS = ("text", "json", "jsonl", "csv", "tsv", "markdown", "xmp")
_FORMAT_ALIASES = {
    "text": "text",
    "txt": "text",
    "json": "json",
    "jsonl": "jsonl",
    "ndjson": "jsonl",
    "csv": "csv",
    "tsv": "tsv",
    "markdown": "markdown",
    "md": "markdown",
    "xmp": "xmp",
}
_SIDECAR_EXTENSIONS = {
    "text": ".txt",
    "json": ".json",
    "jsonl": ".jsonl",
    "csv": ".csv",
    "tsv": ".tsv",
    "markdown": ".md",
    "xmp": ".xmp",
}

SUPPORTED_EXIF_BACKENDS = ("auto", "exiftool", "builtin")

# Pixel-lossless metadata writing format allowlists (strictly excludes BMP/ICO/TGA/PNM/QOI/EXR/PSD/SVG
# and all camera RAW formats including DNG/CR2/NEF/ARW which remain XMP-sidecar-only).
BUILTIN_WRITABLE_IMAGE_FORMATS: frozenset[str] = frozenset({"jpeg", "png", "webp"})
EXIFTOOL_WRITABLE_IMAGE_FORMATS: frozenset[str] = frozenset(
    {"jpeg", "png", "webp", "tiff", "heic", "heif", "avif", "jxl", "gif", "jp2"}
)
_IMAGE_FORMAT_EXTENSIONS: dict[str, str] = {
    "jpeg": ".jpg",
    "png": ".png",
    "webp": ".webp",
    "tiff": ".tiff",
    "heic": ".heic",
    "heif": ".heif",
    "avif": ".avif",
    "jxl": ".jxl",
    "gif": ".gif",
    "jp2": ".jp2",
}
_IMAGE_FORMAT_MIMES: dict[str, str] = {
    "jpeg": "image/jpeg",
    "png": "image/png",
    "webp": "image/webp",
    "tiff": "image/tiff",
    "heic": "image/heic",
    "heif": "image/heif",
    "avif": "image/avif",
    "jxl": "image/jxl",
    "gif": "image/gif",
    "jp2": "image/jp2",
}

# EXIF tag IDs
TAG_IMAGE_DESCRIPTION = 0x010E  # 270 (IFD0, ASCII)
TAG_EXIF_IFD_POINTER = 0x8769  # 34665 (Exif Sub-IFD)
TAG_USER_COMMENT = 0x9286  # 37510 (Exif Sub-IFD, UNDEFINED with 8-byte charset)
TAG_XP_TITLE = 0x9C9B  # 40091 (IFD0, UTF-16LE bytes)
TAG_XP_COMMENT = 0x9C9C  # 40092 (IFD0, UTF-16LE bytes)
TAG_XP_KEYWORDS = 0x9C9E  # 40094 (IFD0, UTF-16LE bytes)

_BUILTIN_TAG_CANONICAL = {
    "imagedescription": "ImageDescription",
    "exif:imagedescription": "ImageDescription",
    "description": "ImageDescription",
    "usercomment": "UserComment",
    "exif:usercomment": "UserComment",
    "comment": "UserComment",
    "xptitle": "XPTitle",
    "title": "XPTitle",
    "xpcomment": "XPComment",
    "xpkeywords": "XPKeywords",
    "keywords": "XPKeywords",
}

_RAW_SUPPORTED_PIL_FORMATS = {
    "JPEG": "jpeg",
    "PNG": "png",
    "WEBP": "webp",
    "GIF": "gif",
}

_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_JPEG_STANDALONE_MARKERS = frozenset(
    {0x01, 0xD0, 0xD1, 0xD2, 0xD3, 0xD4, 0xD5, 0xD6, 0xD7, 0xD8, 0xD9}
)


class DescribeError(Exception):
    """Raised when image preparation, API request, or EXIF writing fails."""

    def __init__(self, message: str, *, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


@dataclass(frozen=True)
class ImageMetadataSupport:
    supported: bool
    format: str
    backend: str | None
    reason: str | None = None
    writable_formats: tuple[str, ...] = ()


@dataclass
class ImageDescriptionResult:
    file: str
    description: str = ""
    title: str | None = None
    keywords: list[str] = field(default_factory=list)
    model: str | None = None
    reasoning: str | None = None
    usage: dict[str, Any] | None = None
    elapsed_ms: float = 0.0
    width: int | None = None
    height: int | None = None
    exif_written: bool = False
    exif_backend: str | None = None
    exif_fields: list[str] = field(default_factory=list)
    skipped: bool = False
    skip_reason: str | None = None
    sidecar_path: str | None = None
    error: str | None = None

    def to_dict(self, *, structured: bool = False) -> dict[str, Any]:
        data: dict[str, Any] = {
            "file": self.file,
            "description": self.description,
        }
        if structured or self.title is not None:
            data["title"] = self.title or ""
        if structured or self.keywords:
            data["keywords"] = list(self.keywords)
        if self.model is not None:
            data["model"] = self.model
        if self.width is not None and self.height is not None:
            data["width"] = self.width
            data["height"] = self.height
        if self.reasoning:
            data["reasoning"] = self.reasoning
        if self.usage is not None:
            data["usage"] = self.usage
        if self.elapsed_ms > 0.0:
            data["elapsed_ms"] = round(self.elapsed_ms, 1)
        data["exif_written"] = self.exif_written
        if self.exif_backend:
            data["exif_backend"] = self.exif_backend
        if self.exif_fields:
            data["exif_fields"] = list(self.exif_fields)
        if self.sidecar_path:
            data["sidecar_path"] = self.sidecar_path
        if self.skipped:
            data["skipped"] = True
            if self.skip_reason:
                data["skip_reason"] = self.skip_reason
        if self.error:
            data["error"] = self.error
        return data


def normalize_format(fmt: str) -> str:
    key = (fmt or "text").strip().lower()
    if key not in _FORMAT_ALIASES:
        raise ValueError(
            f"Unsupported format '{fmt}'. Expected one of: {', '.join(SUPPORTED_FORMATS)}."
        )
    return _FORMAT_ALIASES[key]


def sidecar_extension(fmt: str) -> str:
    canonical = normalize_format(fmt)
    return _SIDECAR_EXTENSIONS[canonical]


def normalize_chat_completions_url(url: str) -> str:
    cleaned = (url or "").strip().rstrip("/")
    if not cleaned:
        cleaned = DEFAULT_API_URL
    if not (cleaned.startswith("http://") or cleaned.startswith("https://")):
        raise ValueError(
            f"Invalid API URL '{url}': expected an http:// or https:// URL."
        )
    if cleaned.endswith("/v1/chat/completions"):
        return cleaned
    if cleaned.endswith("/v1"):
        return f"{cleaned}/chat/completions"
    return f"{cleaned}/v1/chat/completions"


def encode_image_for_api(
    image_path: Path,
    *,
    max_size: int = DEFAULT_MAX_IMAGE_SIZE,
    jpeg_quality: int = DEFAULT_JPEG_QUALITY,
) -> tuple[str, int, int]:
    """Read, EXIF-orient, optionally resize, and encode an image as a base64 data URI."""
    from PIL import Image
    from PIL import ImageOps

    if not image_path.is_file():
        raise DescribeError(f"Image file not found: '{image_path}'")

    try:
        raw_file_bytes = image_path.read_bytes()
    except OSError as exc:
        raise DescribeError(f"Failed to read '{image_path}': {exc}") from exc

    if not raw_file_bytes:
        raise DescribeError(f"Image file is empty: '{image_path}'")

    def _open_pil_image(data: bytes):
        try:
            return Image.open(io.BytesIO(data)), data
        except OSError as pil_exc:
            try:
                png_bytes = convert_image_bytes_to_png(
                    data,
                    max_dim=max_size if max_size > 0 else None,
                )
            except FileConvertError as conv_exc:
                raise DescribeError(
                    f"Failed to decode image '{image_path}': {pil_exc} ({conv_exc.message})"
                ) from conv_exc
            return Image.open(io.BytesIO(png_bytes)), png_bytes

    try:
        opened_img, source_bytes = _open_pil_image(raw_file_bytes)
        with opened_img as img:
            orig_format = (img.format or "").upper()
            exif = img.getexif()
            orientation = exif.get(0x0112) if exif else None
            oriented = ImageOps.exif_transpose(img)
            orig_w, orig_h = oriented.size
            if orig_w <= 0 or orig_h <= 0:
                raise DescribeError(f"Invalid image dimensions in '{image_path}'")

            if (
                max_size <= 0
                and orig_format in _RAW_SUPPORTED_PIL_FORMATS
                and len(source_bytes) <= MAX_SERVER_IMAGE_BYTES
                and orientation in (None, 1)
            ):
                mime_sub = _RAW_SUPPORTED_PIL_FORMATS[orig_format]
                b64 = base64.b64encode(source_bytes).decode("ascii")
                return f"data:image/{mime_sub};base64,{b64}", orig_w, orig_h

            work = oriented
            if max_size > 0 and max(orig_w, orig_h) > max_size:
                scale = max_size / float(max(orig_w, orig_h))
                new_w = max(1, int(round(orig_w * scale)))
                new_h = max(1, int(round(orig_h * scale)))
                resample = (
                    Image.Resampling.LANCZOS
                    if hasattr(Image, "Resampling")
                    else Image.LANCZOS
                )
                work = work.resize((new_w, new_h), resample)

            if work.mode in ("RGBA", "LA") or (
                work.mode == "P" and "transparency" in work.info
            ):
                rgba = work.convert("RGBA")
                bg = Image.new("RGB", rgba.size, (255, 255, 255))
                bg.paste(rgba, mask=rgba.getchannel("A"))
                rgb = bg
            elif work.mode != "RGB":
                rgb = work.convert("RGB")
            else:
                rgb = work

            quality = max(1, min(95, int(jpeg_quality)))
            buf = io.BytesIO()
            rgb.save(buf, format="JPEG", quality=quality, optimize=True)
            encoded = buf.getvalue()
            if len(encoded) > MAX_SERVER_IMAGE_BYTES:
                raise DescribeError(
                    f"Encoded image '{image_path}' ({len(encoded)} bytes) exceeds "
                    f"server limit ({MAX_SERVER_IMAGE_BYTES} bytes); pass a smaller --max-size."
                )
            b64 = base64.b64encode(encoded).decode("ascii")
            return f"data:image/jpeg;base64,{b64}", orig_w, orig_h
    except DescribeError:
        raise
    except Exception as exc:
        raise DescribeError(f"Failed to decode image '{image_path}': {exc}") from exc


def parse_structured_response(raw_text: str) -> tuple[str | None, str, list[str]]:
    """Extract (title, description, keywords) from a JSON model response, with safe fallback."""
    cleaned = (raw_text or "").strip()
    if not cleaned:
        return None, "", []

    candidates = [cleaned]
    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned, re.IGNORECASE)
    if fence_match:
        candidates.insert(0, fence_match.group(1).strip())

    brace_start = cleaned.find("{")
    brace_end = cleaned.rfind("}")
    if brace_start != -1 and brace_end > brace_start:
        candidates.append(cleaned[brace_start : brace_end + 1])

    parsed: dict[str, Any] | None = None
    for candidate in candidates:
        try:
            obj = json.loads(candidate)
            if isinstance(obj, dict):
                parsed = obj
                break
        except json.JSONDecodeError:
            continue

    if parsed is None:
        return None, cleaned, []

    raw_title = parsed.get("title") or parsed.get("headline")
    title = (
        str(raw_title).strip()
        if isinstance(raw_title, str) and raw_title.strip()
        else None
    )

    raw_desc = (
        parsed.get("description")
        or parsed.get("caption")
        or parsed.get("summary")
        or parsed.get("alt_text")
        or ""
    )
    description = str(raw_desc).strip() if raw_desc is not None else ""
    if not description:
        description = cleaned

    raw_keywords = parsed.get("keywords")
    if raw_keywords is None:
        raw_keywords = parsed.get("tags")
    keywords: list[str] = []
    if isinstance(raw_keywords, list):
        seen: set[str] = set()
        for item in raw_keywords:
            tag = str(item).strip()
            if tag and tag.lower() not in seen:
                seen.add(tag.lower())
                keywords.append(tag)
    elif isinstance(raw_keywords, str) and raw_keywords.strip():
        seen = set()
        for part in re.split(r"[,;]+", raw_keywords):
            tag = part.strip()
            if tag and tag.lower() not in seen:
                seen.add(tag.lower())
                keywords.append(tag)

    return title, description, keywords


_MAX_HTTP_RESPONSE_BYTES = 32 * 1024 * 1024
_LOOPBACK_HTTP_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


class _SafeNoCrossOriginRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        old_p = urlparse(req.full_url)
        new_p = urlparse(newurl)
        if (
            new_p.scheme not in ("http", "https")
            or (old_p.scheme == "https" and new_p.scheme == "http")
            or old_p.scheme != new_p.scheme
            or old_p.netloc.lower() != new_p.netloc.lower()
        ):
            raise urllib.error.HTTPError(
                newurl,
                code,
                "Blocked cross-origin or insecure HTTP redirect.",
                headers,
                fp,
            )
        new_req = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new_req is not None:
            for hdr_map in (new_req.headers, new_req.unredirected_hdrs):
                for key in list(hdr_map.keys()):
                    if key.lower() in ("authorization", "x-rkllm-harness-token"):
                        del hdr_map[key]
        return new_req


def _warn_insecure_auth_url(url: str, headers: dict[str, str]) -> None:
    has_secret = any(
        k.lower() in ("authorization", "x-rkllm-harness-token") and str(v).strip()
        for k, v in headers.items()
    )
    if not has_secret:
        return
    p = urlparse(url)
    host = (p.hostname or "").lower()
    if p.scheme == "http" and host not in _LOOPBACK_HTTP_HOSTS:
        sys.stderr.write(
            f"[warn] Sending API credentials over unencrypted HTTP to '{p.netloc}'.\n"
        )


def _default_http_post_json(
    endpoint_url: str,
    payload: dict[str, Any],
    headers: dict[str, str],
    timeout: float,
) -> tuple[int, bytes]:
    _warn_insecure_auth_url(endpoint_url, headers)
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        endpoint_url,
        data=body,
        headers=headers,
        method="POST",
    )
    opener = urllib.request.build_opener(_SafeNoCrossOriginRedirectHandler())
    try:
        with opener.open(req, timeout=timeout) as resp:
            data = resp.read(_MAX_HTTP_RESPONSE_BYTES + 1)
            if len(data) > _MAX_HTTP_RESPONSE_BYTES:
                raise DescribeError(
                    f"Response from {endpoint_url} exceeded 32 MiB limit."
                )
            return int(resp.status), data
    except urllib.error.HTTPError as exc:
        err_body = b""
        try:
            err_body = exc.read(1024 * 1024)
        except Exception:
            pass
        return int(exc.code), err_body
    except urllib.error.URLError as exc:
        raise DescribeError(
            f"Could not connect to RKLLM API at {endpoint_url}: {exc.reason}"
        ) from exc
    except TimeoutError as exc:
        raise DescribeError(
            f"Request to {endpoint_url} timed out after {timeout:.0f}s."
        ) from exc
    except OSError as exc:
        raise DescribeError(f"Network error calling {endpoint_url}: {exc}") from exc


HttpPostFn = Callable[[str, dict[str, Any], dict[str, str], float], tuple[int, bytes]]


def describe_image(
    image_path: Path,
    *,
    api_url: str = DEFAULT_API_URL,
    api_key: str | None = None,
    model: str | None = None,
    prompt: str | None = None,
    system: str | None = None,
    structured: bool = False,
    max_size: int = DEFAULT_MAX_IMAGE_SIZE,
    jpeg_quality: int = DEFAULT_JPEG_QUALITY,
    max_tokens: int | None = None,
    temperature: float | None = None,
    top_p: float | None = None,
    thinking: bool | None = None,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    http_post: HttpPostFn | None = None,
) -> ImageDescriptionResult:
    """Encode an image and call the served /v1/chat/completions API to describe it."""
    endpoint = normalize_chat_completions_url(api_url)
    data_url, orig_w, orig_h = encode_image_for_api(
        image_path,
        max_size=max_size,
        jpeg_quality=jpeg_quality,
    )

    if structured:
        eff_prompt = (
            prompt.strip() if (prompt and prompt.strip()) else DEFAULT_STRUCTURED_PROMPT
        )
        eff_system = (
            system.strip() if (system and system.strip()) else DEFAULT_STRUCTURED_SYSTEM
        )
    else:
        eff_prompt = prompt.strip() if (prompt and prompt.strip()) else DEFAULT_PROMPT
        eff_system = system.strip() if (system and system.strip()) else None

    messages: list[dict[str, Any]] = []
    if eff_system:
        messages.append({"role": "system", "content": eff_system})
    messages.append(
        {
            "role": "user",
            "content": [
                {"type": "image_url", "image_url": {"url": data_url}},
                {"type": "text", "text": eff_prompt},
            ],
        }
    )

    payload: dict[str, Any] = {
        "messages": messages,
        "stream": False,
    }
    if model and model.strip():
        payload["model"] = model.strip()
    if max_tokens is not None and max_tokens > 0:
        payload["max_tokens"] = int(max_tokens)
    if temperature is not None:
        payload["temperature"] = float(temperature)
    if top_p is not None:
        payload["top_p"] = float(top_p)
    if thinking is not None:
        payload["enable_thinking"] = bool(thinking)
    if structured:
        payload["response_format"] = {"type": "json_object"}

    headers: dict[str, str] = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "User-Agent": "rkllm-cli/describe",
    }
    if api_key and api_key.strip():
        headers["Authorization"] = f"Bearer {api_key.strip()}"

    post_fn = http_post or _default_http_post_json
    started = time.perf_counter()
    status_code, resp_bytes = post_fn(endpoint, payload, headers, timeout)
    elapsed_ms = (time.perf_counter() - started) * 1000.0

    if status_code < 200 or status_code >= 300:
        detail = ""
        try:
            err_json = json.loads(resp_bytes.decode("utf-8", errors="replace"))
            if isinstance(err_json, dict):
                err_obj = err_json.get("error")
                if isinstance(err_obj, dict) and err_obj.get("message"):
                    detail = str(err_obj["message"])
                elif err_json.get("detail"):
                    detail = str(err_json["detail"])
        except Exception:
            detail = resp_bytes.decode("utf-8", errors="replace").strip()[:300]
        msg = f"API request failed with HTTP {status_code}"
        if detail:
            msg = f"{msg}: {detail}"
        raise DescribeError(msg)

    try:
        resp_data = json.loads(resp_bytes.decode("utf-8"))
    except Exception as exc:
        raise DescribeError(f"Invalid JSON response from API: {exc}") from exc

    choices = resp_data.get("choices")
    if not isinstance(choices, list) or not choices:
        raise DescribeError("API response contained no choices.")

    first = choices[0] if isinstance(choices[0], dict) else {}
    message = first.get("message") if isinstance(first.get("message"), dict) else {}
    raw_content = message.get("content")
    if isinstance(raw_content, list):
        parts = [
            p.get("text", "")
            for p in raw_content
            if isinstance(p, dict) and isinstance(p.get("text"), str)
        ]
        content_text = "\n".join(parts).strip()
    elif isinstance(raw_content, str):
        content_text = raw_content.strip()
    else:
        content_text = ""

    reasoning = message.get("reasoning_content")
    reasoning_text = (
        reasoning.strip() if isinstance(reasoning, str) and reasoning.strip() else None
    )
    resp_model = resp_data.get("model")
    usage = resp_data.get("usage") if isinstance(resp_data.get("usage"), dict) else None

    if structured:
        title, description, keywords = parse_structured_response(content_text)
    else:
        title, description, keywords = None, content_text, []

    return ImageDescriptionResult(
        file=str(image_path),
        description=description,
        title=title,
        keywords=keywords,
        model=str(resp_model) if resp_model else (model or None),
        reasoning=reasoning_text,
        usage=usage,
        elapsed_ms=elapsed_ms,
        width=orig_w,
        height=orig_h,
    )


# --- EXIF reading & lossless writing ---


def _decode_user_comment(raw: Any, *, endian: str | None = None) -> str:
    if isinstance(raw, str):
        return raw.strip("\x00 \t\r\n")
    if not isinstance(raw, (bytes, bytearray)):
        return ""
    data = bytes(raw)
    if len(data) < 8:
        return data.decode("utf-8", errors="replace").strip("\x00 \t\r\n")
    prefix, body = data[:8], data[8:]
    if prefix == b"ASCII\x00\x00\x00":
        return body.decode("ascii", errors="replace").strip("\x00 \t\r\n")
    if prefix == b"UNICODE\x00":
        if body.startswith(b"\xff\xfe") or body.startswith(b"\xfe\xff"):
            return body.decode("utf-16", errors="replace").strip("\x00 \t\r\n")
        enc = "utf-16-le" if endian == "<" else "utf-16-be"
        return body.decode(enc, errors="replace").strip("\x00 \t\r\n")
    if prefix.startswith(b"UTF-8"):
        return body.decode("utf-8", errors="replace").strip("\x00 \t\r\n")
    if prefix == b"\x00" * 8:
        return body.decode("utf-8", errors="replace").strip("\x00 \t\r\n")
    return data.decode("utf-8", errors="replace").strip("\x00 \t\r\n")


def _encode_user_comment(text: str, *, endian: str | None = None) -> bytes:
    try:
        ascii_bytes = text.encode("ascii")
        return b"ASCII\x00\x00\x00" + ascii_bytes
    except UnicodeEncodeError:
        enc = "utf-16-le" if endian == "<" else "utf-16-be"
        return b"UNICODE\x00" + text.encode(enc)


def _encode_xp_string(text: str) -> bytes:
    return text.encode("utf-16-le") + b"\x00\x00"


def _decode_xp_string(raw: Any) -> str:
    if isinstance(raw, str):
        return raw.strip("\x00 \t\r\n")
    if isinstance(raw, (bytes, bytearray)):
        return bytes(raw).decode("utf-16-le", errors="replace").strip("\x00 \t\r\n")
    if isinstance(raw, (list, tuple)) and all(isinstance(x, int) for x in raw):
        return bytes(raw).decode("utf-16-le", errors="replace").strip("\x00 \t\r\n")
    return ""


def _to_exif_ascii(text: str) -> str:
    """Normalize text for EXIF 2.3 ASCII tags like ImageDescription."""
    try:
        text.encode("ascii")
        return text
    except UnicodeEncodeError:
        normalized = unicodedata.normalize("NFKD", text)
        return normalized.encode("ascii", "ignore").decode(
            "ascii"
        ).strip() or text.encode("ascii", "replace").decode("ascii")


def read_existing_exif_description(
    image_path: Path,
    *,
    exiftool_bin: str | None = None,
) -> str | None:
    """Read an existing description from EXIF/PNG metadata if present."""
    from PIL import Image

    try:
        with Image.open(image_path) as img:
            exif = img.getexif()
            if exif:
                exif_ifd = exif.get_ifd(TAG_EXIF_IFD_POINTER)
                if exif_ifd and TAG_USER_COMMENT in exif_ifd:
                    uc = _decode_user_comment(
                        exif_ifd[TAG_USER_COMMENT], endian=exif.endian
                    )
                    if uc:
                        return uc
                desc = exif.get(TAG_IMAGE_DESCRIPTION)
                if isinstance(desc, str) and desc.strip():
                    return desc.strip()
                xp_comment = exif.get(TAG_XP_COMMENT)
                if xp_comment is not None:
                    decoded = _decode_xp_string(xp_comment)
                    if decoded:
                        return decoded
            for key in ("Description", "Comment"):
                val = img.info.get(key)
                if isinstance(val, str) and val.strip():
                    return val.strip()
        return None
    except Exception:
        tool = exiftool_bin or shutil.which("exiftool")
        if not tool:
            return None
        try:
            proc = subprocess.run(
                [
                    tool,
                    "-s3",
                    "-charset",
                    "utf8",
                    "-UserComment",
                    "-ImageDescription",
                    "-XMP:Description",
                    "--",
                    str(image_path),
                ],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            if proc.returncode == 0:
                for line in proc.stdout.splitlines():
                    if line.strip():
                        return line.strip()
        except Exception:
            pass
        return None


def resolve_exif_backend(
    backend: str,
    *,
    exiftool_bin: str | None = None,
) -> tuple[str, str | None]:
    req = (backend or "auto").strip().lower()
    if req not in SUPPORTED_EXIF_BACKENDS:
        raise ValueError(
            f"Unsupported EXIF backend '{backend}'. Expected one of: {', '.join(SUPPORTED_EXIF_BACKENDS)}."
        )
    found_tool = exiftool_bin or shutil.which("exiftool")
    if req == "exiftool":
        if not found_tool:
            raise DescribeError(
                "EXIF backend 'exiftool' requested, but 'exiftool' was not found on PATH."
            )
        return "exiftool", found_tool
    if req == "builtin":
        return "builtin", None
    if found_tool:
        return "exiftool", found_tool
    return "builtin", None


def _default_exif_fields(
    result: ImageDescriptionResult,
    *,
    backend: str,
    structured: bool,
) -> list[str]:
    if backend == "exiftool":
        fields = ["ImageDescription", "UserComment"]
        if structured or result.title or result.keywords:
            fields.append("XMP:Description")
            if result.title:
                fields.append("XMP:Title")
            if result.keywords:
                fields.extend(["XMP:Subject", "IPTC:Keywords"])
        return fields
    fields = ["ImageDescription", "UserComment"]
    if result.title:
        fields.append("XPTitle")
    if result.keywords:
        fields.append("XPKeywords")
    return fields


def _apply_exif_fields_to_pil(
    exif: Any,
    result: ImageDescriptionResult,
    fields: list[str],
) -> list[str]:
    written: list[str] = []
    for raw_field in fields:
        canonical = _BUILTIN_TAG_CANONICAL.get(raw_field.strip().lower())
        if canonical is None:
            raise DescribeError(
                f"EXIF tag '{raw_field}' is not supported by the builtin backend "
                f"(supported: ImageDescription, UserComment, XPTitle, XPComment, XPKeywords; "
                f"install exiftool for arbitrary XMP/IPTC/EXIF tags)."
            )
        if canonical == "ImageDescription":
            exif[TAG_IMAGE_DESCRIPTION] = _to_exif_ascii(result.description)
            written.append("ImageDescription")
        elif canonical == "UserComment":
            exif_ifd = exif.get_ifd(TAG_EXIF_IFD_POINTER)
            exif_ifd[TAG_USER_COMMENT] = _encode_user_comment(
                result.description, endian=exif.endian
            )
            written.append("UserComment")
        elif canonical == "XPComment":
            exif[TAG_XP_COMMENT] = _encode_xp_string(result.description)
            written.append("XPComment")
        elif canonical == "XPTitle":
            title_val = result.title or result.description
            exif[TAG_XP_TITLE] = _encode_xp_string(title_val)
            written.append("XPTitle")
        elif canonical == "XPKeywords":
            kw_val = "; ".join(result.keywords)
            if kw_val:
                exif[TAG_XP_KEYWORDS] = _encode_xp_string(kw_val)
                written.append("XPKeywords")
    return written


def _atomic_write_bytes(path: Path, data: bytes, *, backup: bool = False) -> None:
    if backup:
        backup_path = path.with_name(f"{path.name}_original")
        if not backup_path.exists():
            shutil.copy2(path, backup_path)

    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent)
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            shutil.copymode(path, tmp_path)
        except OSError:
            pass
        os.replace(tmp_path, path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def _write_jpeg_exif_lossless(
    path: Path,
    raw_bytes: bytes,
    result: ImageDescriptionResult,
    fields: list[str],
    *,
    backup: bool = False,
) -> list[str]:
    """Patch only the JPEG APP1 Exif segment without decoding or re-encoding image pixels."""
    from PIL import Image

    if len(raw_bytes) < 4 or raw_bytes[:2] != b"\xff\xd8":
        raise DescribeError(f"Not a valid JPEG file: '{path}'")

    pos = 2
    n = len(raw_bytes)
    exif_seg_span: tuple[int, int, bytes] | None = None
    insert_pos = 2

    while pos < n:
        if raw_bytes[pos] != 0xFF:
            raise DescribeError(
                f"Malformed JPEG marker stream in '{path}' at offset {pos}"
            )
        marker_start = pos
        while pos < n and raw_bytes[pos] == 0xFF:
            pos += 1
        if pos >= n:
            break
        marker = raw_bytes[pos]
        pos += 1

        if marker == 0xDA:  # SOS - Start of Scan (compressed pixel data follows)
            break
        if marker in _JPEG_STANDALONE_MARKERS:
            continue

        if pos + 2 > n:
            raise DescribeError(f"Truncated JPEG segment length in '{path}'")
        seg_len = struct.unpack(">H", raw_bytes[pos : pos + 2])[0]
        if seg_len < 2 or pos + seg_len > n:
            raise DescribeError(f"Invalid JPEG segment length {seg_len} in '{path}'")
        payload = raw_bytes[pos + 2 : pos + seg_len]
        seg_end = pos + seg_len

        if marker == 0xE0 and insert_pos == 2:
            # Keep APP0 (JFIF) immediately after SOI
            insert_pos = seg_end
        elif marker == 0xE1 and payload.startswith(b"Exif\x00\x00"):
            if exif_seg_span is None:
                exif_seg_span = (marker_start, seg_end, payload)
        pos = seg_end

    exif = Image.Exif()
    if exif_seg_span is not None:
        try:
            exif.load(exif_seg_span[2])
        except Exception as exc:
            raise DescribeError(
                f"Malformed EXIF segment in JPEG '{path}': {exc}",
                status_code=400,
            ) from exc

    written = _apply_exif_fields_to_pil(exif, result, fields)
    new_payload = exif.tobytes()
    if len(new_payload) > MAX_JPEG_APP1_PAYLOAD:
        raise DescribeError(
            f"EXIF payload ({len(new_payload)} bytes) exceeds JPEG APP1 64 KiB limit."
        )
    new_segment = b"\xff\xe1" + struct.pack(">H", len(new_payload) + 2) + new_payload

    if exif_seg_span is not None:
        start, end, _old = exif_seg_span
        updated = raw_bytes[:start] + new_segment + raw_bytes[end:]
    else:
        updated = raw_bytes[:insert_pos] + new_segment + raw_bytes[insert_pos:]

    _atomic_write_bytes(path, updated, backup=backup)
    return written


def _make_png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(chunk_type)
    crc = zlib.crc32(data, crc) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)


def _make_png_itxt(keyword: str, text: str) -> bytes:
    # iTXt layout: keyword\0 + compression_flag(0) + compression_method(0) + lang\0 + translated\0 + utf8_text
    payload = (
        keyword.encode("latin-1", errors="ignore")
        + b"\x00\x00\x00\x00\x00"
        + text.encode("utf-8")
    )
    return _make_png_chunk(b"iTXt", payload)


def _write_png_exif_lossless(
    path: Path,
    raw_bytes: bytes,
    result: ImageDescriptionResult,
    fields: list[str],
    *,
    backup: bool = False,
) -> list[str]:
    """Patch PNG eXIf and iTXt chunks without re-encoding IDAT image data."""
    from PIL import Image

    if not raw_bytes.startswith(_PNG_SIGNATURE):
        raise DescribeError(f"Not a valid PNG file: '{path}'")

    pos = len(_PNG_SIGNATURE)
    n = len(raw_bytes)
    chunks: list[tuple[bytes, bytes, bytes]] = []
    existing_exif_tiff: bytes | None = None

    while pos < n:
        if pos + 12 > n:
            raise DescribeError(f"Truncated PNG chunk in '{path}'")
        length = struct.unpack(">I", raw_bytes[pos : pos + 4])[0]
        chunk_type = raw_bytes[pos + 4 : pos + 8]
        data_start = pos + 8
        data_end = data_start + length
        chunk_end = data_end + 4
        if chunk_end > n:
            raise DescribeError(f"Truncated PNG chunk '{chunk_type!r}' in '{path}'")
        data = raw_bytes[data_start:data_end]
        raw_chunk = raw_bytes[pos:chunk_end]
        if chunk_type == b"eXIf" and existing_exif_tiff is None:
            existing_exif_tiff = data
        chunks.append((chunk_type, data, raw_chunk))
        pos = chunk_end

    exif = Image.Exif()
    if existing_exif_tiff is not None:
        try:
            exif.load(b"Exif\x00\x00" + existing_exif_tiff)
        except Exception as exc:
            raise DescribeError(
                f"Malformed EXIF chunk in PNG '{path}': {exc}",
                status_code=400,
            ) from exc

    written = _apply_exif_fields_to_pil(exif, result, fields)
    exif_bytes = exif.tobytes()
    tiff_bytes = (
        exif_bytes[6:] if exif_bytes.startswith(b"Exif\x00\x00") else exif_bytes
    )
    new_exif_chunk = _make_png_chunk(b"eXIf", tiff_bytes)

    itxt_keywords_to_replace = {b"Description"}
    new_itxt_chunks = [_make_png_itxt("Description", result.description)]
    if result.title:
        itxt_keywords_to_replace.add(b"Title")
        new_itxt_chunks.append(_make_png_itxt("Title", result.title))
    if result.keywords:
        itxt_keywords_to_replace.add(b"Keywords")
        new_itxt_chunks.append(_make_png_itxt("Keywords", ", ".join(result.keywords)))

    out = bytearray(_PNG_SIGNATURE)
    inserted = False
    for chunk_type, data, raw_chunk in chunks:
        if chunk_type == b"eXIf":
            continue
        if chunk_type in (b"iTXt", b"tEXt"):
            kw = data.split(b"\x00", 1)[0]
            if kw in itxt_keywords_to_replace:
                continue
        if not inserted and chunk_type == b"IDAT":
            out.extend(new_exif_chunk)
            for c in new_itxt_chunks:
                out.extend(c)
            inserted = True
        out.extend(raw_chunk)

    if not inserted:
        raise DescribeError(f"PNG file '{path}' contains no IDAT chunk.")

    _atomic_write_bytes(path, bytes(out), backup=backup)
    return written


def _write_webp_exif_lossless(
    path: Path,
    raw_bytes: bytes,
    result: ImageDescriptionResult,
    fields: list[str],
    *,
    backup: bool = False,
) -> list[str]:
    """Patch WebP RIFF EXIF chunk without re-encoding VP8/VP8L image bitstream."""
    from PIL import Image

    if len(raw_bytes) < 12 or raw_bytes[:4] != b"RIFF" or raw_bytes[8:12] != b"WEBP":
        raise DescribeError(f"Not a valid WebP file: '{path}'")

    pos = 12
    n = len(raw_bytes)
    chunks: list[tuple[bytes, bytes]] = []
    existing_exif: bytes | None = None
    has_vp8x = False
    has_alpha = False
    has_anim = False
    has_iccp = False
    has_xmp = False

    while pos + 8 <= n:
        fourcc = raw_bytes[pos : pos + 4]
        size = struct.unpack("<I", raw_bytes[pos + 4 : pos + 8])[0]
        data_start = pos + 8
        data_end = data_start + size
        if data_end > n:
            raise DescribeError(f"Truncated WebP chunk '{fourcc!r}' in '{path}'")
        payload = raw_bytes[data_start:data_end]
        if fourcc == b"EXIF" and existing_exif is None:
            existing_exif = payload
        else:
            if fourcc == b"VP8X":
                has_vp8x = True
            elif fourcc == b"ALPH":
                has_alpha = True
            elif fourcc == b"ANIM":
                has_anim = True
            elif fourcc == b"ICCP":
                has_iccp = True
            elif fourcc == b"XMP ":
                has_xmp = True
            chunks.append((fourcc, payload))
        pos = data_end + (size & 1)

    exif = Image.Exif()
    if existing_exif is not None:
        try:
            if existing_exif.startswith(b"Exif\x00\x00"):
                exif.load(existing_exif)
            else:
                exif.load(b"Exif\x00\x00" + existing_exif)
        except Exception as exc:
            raise DescribeError(
                f"Malformed EXIF chunk in WebP '{path}': {exc}",
                status_code=400,
            ) from exc

    written = _apply_exif_fields_to_pil(exif, result, fields)
    exif_bytes = exif.tobytes()
    tiff_bytes = (
        exif_bytes[6:] if exif_bytes.startswith(b"Exif\x00\x00") else exif_bytes
    )

    updated_chunks: list[tuple[bytes, bytes]] = []
    if has_vp8x:
        for fourcc, payload in chunks:
            if fourcc == b"VP8X" and len(payload) >= 10:
                vp8x = bytearray(payload)
                vp8x[0] |= 0x08  # EXIF flag
                updated_chunks.append((fourcc, bytes(vp8x)))
            else:
                updated_chunks.append((fourcc, payload))
    else:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            w, h = img.size
            if img.mode in ("RGBA", "LA") or "transparency" in img.info:
                has_alpha = True
        flags = 0x08  # EXIF
        if has_iccp:
            flags |= 0x20
        if has_alpha:
            flags |= 0x10
        if has_xmp:
            flags |= 0x04
        if has_anim:
            flags |= 0x02
        vp8x_payload = (
            bytes([flags, 0, 0, 0])
            + int(w - 1).to_bytes(3, "little")
            + int(h - 1).to_bytes(3, "little")
        )
        updated_chunks.append((b"VP8X", vp8x_payload))
        updated_chunks.extend(chunks)

    updated_chunks.append((b"EXIF", tiff_bytes))

    body = bytearray(b"WEBP")
    for fourcc, payload in updated_chunks:
        body.extend(fourcc)
        body.extend(struct.pack("<I", len(payload)))
        body.extend(payload)
        if len(payload) & 1:
            body.append(0)

    final_bytes = b"RIFF" + struct.pack("<I", len(body)) + bytes(body)
    _atomic_write_bytes(path, final_bytes, backup=backup)
    return written


def writable_image_metadata_formats(
    *,
    backend: str = "auto",
    exiftool_bin: str | None = None,
) -> tuple[str, list[str]]:
    """Return (resolved_backend, sorted_writable_formats) for lossless image metadata writing."""
    chosen_backend, _tool = resolve_exif_backend(backend, exiftool_bin=exiftool_bin)
    allowed = (
        EXIFTOOL_WRITABLE_IMAGE_FORMATS
        if chosen_backend == "exiftool"
        else BUILTIN_WRITABLE_IMAGE_FORMATS
    )
    return chosen_backend, sorted(allowed)


def check_image_metadata_support(
    detected_format: str,
    *,
    detected_kind: str = "image",
    backend: str = "auto",
    exiftool_bin: str | None = None,
) -> ImageMetadataSupport:
    """Check whether lossless embedded metadata writing is allowed for a sniffed image format."""
    norm_kind = (detected_kind or "").strip().lower()
    norm_fmt = (detected_format or "").strip().lower()
    chosen_backend, writable_list = writable_image_metadata_formats(
        backend=backend, exiftool_bin=exiftool_bin
    )
    writable_tuple = tuple(writable_list)

    if norm_kind != "image":
        return ImageMetadataSupport(
            supported=False,
            format=norm_fmt or "unknown",
            backend=chosen_backend,
            reason="not_an_image",
            writable_formats=writable_tuple,
        )

    if norm_fmt in writable_tuple:
        return ImageMetadataSupport(
            supported=True,
            format=norm_fmt,
            backend=chosen_backend,
            reason=None,
            writable_formats=writable_tuple,
        )

    if norm_fmt in EXIFTOOL_WRITABLE_IMAGE_FORMATS and chosen_backend != "exiftool":
        return ImageMetadataSupport(
            supported=False,
            format=norm_fmt,
            backend=chosen_backend,
            reason="exiftool_required",
            writable_formats=writable_tuple,
        )

    return ImageMetadataSupport(
        supported=False,
        format=norm_fmt or "unknown",
        backend=chosen_backend,
        reason="format_unsupported",
        writable_formats=writable_tuple,
    )


def _write_exif_with_exiftool(
    path: Path,
    result: ImageDescriptionResult,
    fields: list[str],
    *,
    exiftool_bin: str,
    backup: bool = False,
    isolated: bool = False,
) -> list[str]:
    entry: dict[str, Any] = {"SourceFile": str(path)}
    written: list[str] = []
    for tag in fields:
        clean_tag = tag.strip()
        if not clean_tag:
            continue
        lower = clean_tag.lower()
        if lower in (
            "xmp:title",
            "title",
            "xptitle",
            "iptc:objectname",
            "iptc:headline",
        ):
            val: Any = result.title or result.description
        elif lower in (
            "xmp:subject",
            "subject",
            "iptc:keywords",
            "keywords",
            "xpkeywords",
        ):
            if not result.keywords:
                continue
            val = (
                "; ".join(result.keywords)
                if lower == "xpkeywords"
                else list(result.keywords)
            )
        else:
            val = result.description
        entry[clean_tag] = val
        written.append(clean_tag)

    if not written:
        return []

    json_dir = str(path.parent) if isolated else None
    fd, tmp_json_name = tempfile.mkstemp(
        prefix="rkllm-exif-", suffix=".json", dir=json_dir
    )
    tmp_json_path = Path(tmp_json_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump([entry], handle, ensure_ascii=False)
        cmd = [
            exiftool_bin,
            "-charset",
            "utf8",
            "-charset",
            "exif=utf8",
            "-charset",
            "iptc=utf8",
            f"-j={tmp_json_path}",
        ]
        if not backup:
            cmd.append("-overwrite_original")
        cmd.extend(["--", str(path)])
        if isolated:
            try:
                res = run_isolated_subprocess(
                    cmd,
                    timeout=30.0,
                    cwd=path.parent,
                    work_dir=path.parent,
                )
            except FileConvertError as exc:
                raise DescribeError(
                    f"exiftool failed for '{path.name}': {exc.message}",
                    status_code=exc.status_code,
                ) from exc
            if res.returncode != 0:
                err = (
                    (res.stderr or res.stdout or b"")
                    .decode("utf-8", errors="replace")
                    .strip()
                )
                raise DescribeError(
                    f"exiftool failed for '{path.name}' (exit {res.returncode}): {err}"
                )
        else:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            if proc.returncode != 0:
                err = (proc.stderr or proc.stdout or "").strip()
                raise DescribeError(
                    f"exiftool failed for '{path}' (exit {proc.returncode}): {err}"
                )
    finally:
        tmp_json_path.unlink(missing_ok=True)
    return written


def write_exif_metadata(
    path: Path,
    result: ImageDescriptionResult,
    *,
    fields: list[str] | None = None,
    backend: str = "auto",
    structured: bool = False,
    backup: bool = False,
    exiftool_bin: str | None = None,
    isolated: bool = False,
    image_format: str | None = None,
) -> tuple[str, list[str]]:
    """Write description (and optional structured tags) losslessly into an image's EXIF/metadata."""
    chosen_backend, resolved_tool = resolve_exif_backend(
        backend, exiftool_bin=exiftool_bin
    )
    if fields:
        eff_fields = [f.strip() for f in fields if f.strip()]
    elif chosen_backend == "exiftool" and (image_format or "").lower() == "gif":
        eff_fields = ["Comment", "XMP:Description"]
        if result.title:
            eff_fields.append("XMP:Title")
        if result.keywords:
            eff_fields.append("XMP:Subject")
    else:
        eff_fields = _default_exif_fields(
            result, backend=chosen_backend, structured=structured
        )
    if not eff_fields:
        return chosen_backend, []

    if chosen_backend == "exiftool":
        assert resolved_tool is not None
        written = _write_exif_with_exiftool(
            path,
            result,
            eff_fields,
            exiftool_bin=resolved_tool,
            backup=backup,
            isolated=isolated,
        )
        return "exiftool", written

    raw_bytes = path.read_bytes()
    if raw_bytes.startswith(b"\xff\xd8"):
        written = _write_jpeg_exif_lossless(
            path, raw_bytes, result, eff_fields, backup=backup
        )
        return "builtin", written
    if raw_bytes.startswith(_PNG_SIGNATURE):
        written = _write_png_exif_lossless(
            path, raw_bytes, result, eff_fields, backup=backup
        )
        return "builtin", written
    if len(raw_bytes) >= 12 and raw_bytes[:4] == b"RIFF" and raw_bytes[8:12] == b"WEBP":
        written = _write_webp_exif_lossless(
            path, raw_bytes, result, eff_fields, backup=backup
        )
        return "builtin", written

    raise DescribeError(
        f"Builtin EXIF writer supports JPEG, PNG, and WebP losslessly; "
        f"for '{path.name}', install exiftool or use '--format xmp --sidecar'.",
        status_code=415,
    )


def embed_image_metadata_bytes(
    raw_bytes: bytes,
    *,
    filename: str = "image",
    result: ImageDescriptionResult,
    fields: list[str] | None = None,
    backend: str = "auto",
    structured: bool = True,
    exiftool_bin: str | None = None,
    isolated: bool = True,
) -> tuple[bytes, str, list[str], str]:
    """Return a pixel-lossless copy of raw_bytes with updated EXIF/XMP/IPTC metadata.

    Returns (updated_bytes, backend_used, written_fields, media_type).
    Raises DescribeError(status_code=415) when the sniffed format does not permit metadata writing.
    """
    if not raw_bytes:
        raise DescribeError("Image file is empty.", status_code=400)

    sniffed = sniff_file_format(raw_bytes, magic_only=True)
    support = check_image_metadata_support(
        sniffed.format,
        detected_kind=sniffed.kind,
        backend=backend,
        exiftool_bin=exiftool_bin,
    )
    if not support.supported:
        if support.reason == "not_an_image":
            raise DescribeError(
                f"File '{filename}' is not a supported raster image (detected {sniffed.kind}/{sniffed.format}).",
                status_code=415,
            )
        if support.reason == "exiftool_required":
            raise DescribeError(
                f"Updating metadata in '{sniffed.format}' images requires exiftool on the server.",
                status_code=415,
            )
        raise DescribeError(
            f"Image format '{sniffed.format}' does not support lossless embedded metadata writing; use an XMP sidecar instead.",
            status_code=415,
        )

    ext = _IMAGE_FORMAT_EXTENSIONS.get(sniffed.format, ".bin")
    media_type = _IMAGE_FORMAT_MIMES.get(sniffed.format, "application/octet-stream")

    with tempfile.TemporaryDirectory(prefix="rkllm-meta-") as tmp_dir:
        tmp_path = Path(tmp_dir) / f"image{ext}"
        tmp_path.write_bytes(raw_bytes)
        try:
            used_backend, written = write_exif_metadata(
                tmp_path,
                result,
                fields=fields,
                backend=backend,
                structured=structured,
                backup=False,
                exiftool_bin=exiftool_bin,
                isolated=isolated,
                image_format=sniffed.format,
            )
        except DescribeError:
            if (
                backend == "auto"
                and support.backend == "exiftool"
                and sniffed.format in BUILTIN_WRITABLE_IMAGE_FORMATS
            ):
                tmp_path.write_bytes(raw_bytes)
                used_backend, written = write_exif_metadata(
                    tmp_path,
                    result,
                    fields=fields,
                    backend="builtin",
                    structured=structured,
                    backup=False,
                    isolated=False,
                    image_format=sniffed.format,
                )
            else:
                raise
        updated_bytes = tmp_path.read_bytes()
        if not updated_bytes:
            raise DescribeError("Metadata writer produced an empty file.", status_code=500)
        return updated_bytes, used_backend, written, media_type


# --- Output formatters ---


def format_xmp(result: ImageDescriptionResult) -> str:
    """Format a standards-compliant Adobe/Dublin Core XMP sidecar XML document."""
    lines = [
        '<?xpacket begin="\ufeff" id="W5M0MpCehiHzreSzNTczkc9d"?>',
        '<x:xmpmeta xmlns:x="adobe:ns:meta/">',
        '  <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">',
        "    <rdf:Description",
        '      rdf:about=""',
        '      xmlns:dc="http://purl.org/dc/elements/1.1/"',
        '      xmlns:exif="http://ns.adobe.com/exif/1.0/"',
        '      xmlns:xmp="http://ns.adobe.com/xap/1.0/"',
        '      xmp:CreatorTool="rkllm-cli">',
    ]
    if result.title:
        lines.extend(
            [
                "      <dc:title>",
                "        <rdf:Alt>",
                f'          <rdf:li xml:lang="x-default">{xml_escape(result.title)}</rdf:li>',
                "        </rdf:Alt>",
                "      </dc:title>",
            ]
        )
    if result.description:
        escaped_desc = xml_escape(result.description)
        lines.extend(
            [
                "      <dc:description>",
                "        <rdf:Alt>",
                f'          <rdf:li xml:lang="x-default">{escaped_desc}</rdf:li>',
                "        </rdf:Alt>",
                "      </dc:description>",
                "      <exif:UserComment>",
                "        <rdf:Alt>",
                f'          <rdf:li xml:lang="x-default">{escaped_desc}</rdf:li>',
                "        </rdf:Alt>",
                "      </exif:UserComment>",
            ]
        )
    if result.keywords:
        lines.extend(
            [
                "      <dc:subject>",
                "        <rdf:Bag>",
            ]
        )
        for kw in result.keywords:
            lines.append(f"          <rdf:li>{xml_escape(kw)}</rdf:li>")
        lines.extend(
            [
                "        </rdf:Bag>",
                "      </dc:subject>",
            ]
        )
    lines.extend(
        [
            "    </rdf:Description>",
            "  </rdf:RDF>",
            "</x:xmpmeta>",
            '<?xpacket end="w"?>',
        ]
    )
    return "\n".join(lines) + "\n"


def format_markdown_entry(
    result: ImageDescriptionResult,
    *,
    structured: bool = False,
) -> str:
    lines = [f"## {result.file}", ""]
    if result.error:
        lines.append(f"**Error:** {result.error}")
        return "\n".join(lines) + "\n"
    if structured and result.title:
        lines.append(f"**Title:** {result.title}")
        lines.append("")
    lines.append(result.description)
    if structured and result.keywords:
        lines.append("")
        lines.append(f"**Keywords:** {', '.join(result.keywords)}")
    return "\n".join(lines) + "\n"


def format_text_entry(
    result: ImageDescriptionResult,
    *,
    multiple: bool = False,
    structured: bool = False,
) -> str:
    body_lines: list[str] = []
    if result.error:
        body_lines.append(f"[error] {result.error}")
    else:
        if structured and result.title:
            body_lines.append(f"Title: {result.title}")
            body_lines.append(f"Description: {result.description}")
        else:
            body_lines.append(result.description)
        if structured and result.keywords:
            body_lines.append(f"Keywords: {', '.join(result.keywords)}")
    body = "\n".join(body_lines)
    if multiple:
        return f"=== {result.file} ===\n{body}\n"
    return f"{body}\n"


def _csv_headers(structured: bool) -> list[str]:
    if structured:
        return ["file", "title", "description", "keywords", "model", "exif_written"]
    return ["file", "description", "model", "exif_written"]


def _safe_csv_cell(value: str) -> str:
    clean = value or ""
    if clean and clean[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + clean
    return clean


def _csv_row(result: ImageDescriptionResult, *, structured: bool) -> list[str]:
    if structured:
        return [
            _safe_csv_cell(result.file),
            _safe_csv_cell(result.title or ""),
            _safe_csv_cell(result.description),
            _safe_csv_cell("; ".join(result.keywords)),
            _safe_csv_cell(result.model or ""),
            "true" if result.exif_written else "false",
        ]
    return [
        _safe_csv_cell(result.file),
        _safe_csv_cell(result.description),
        _safe_csv_cell(result.model or ""),
        "true" if result.exif_written else "false",
    ]


def _sanitize_tsv_cell(value: str) -> str:
    cleaned = re.sub(r"[\t\r\n]+", " ", value).strip()
    return _safe_csv_cell(cleaned)


def format_results(
    results: list[ImageDescriptionResult],
    fmt: str,
    *,
    structured: bool = False,
) -> str:
    """Format a full list of ImageDescriptionResult objects into a string."""
    canonical = normalize_format(fmt)
    if canonical == "text":
        multiple = len(results) > 1
        sep = "\n" if multiple else ""
        return sep.join(
            format_text_entry(r, multiple=multiple, structured=structured)
            for r in results
        )
    if canonical == "json":
        if len(results) == 1:
            return (
                json.dumps(
                    results[0].to_dict(structured=structured),
                    ensure_ascii=False,
                    indent=2,
                )
                + "\n"
            )
        return (
            json.dumps(
                [r.to_dict(structured=structured) for r in results],
                ensure_ascii=False,
                indent=2,
            )
            + "\n"
        )
    if canonical == "jsonl":
        return "".join(
            json.dumps(r.to_dict(structured=structured), ensure_ascii=False) + "\n"
            for r in results
        )
    if canonical == "csv":
        buf = io.StringIO()
        writer = csv.writer(buf, lineterminator="\n")
        writer.writerow(_csv_headers(structured))
        for r in results:
            writer.writerow(_csv_row(r, structured=structured))
        return buf.getvalue()
    if canonical == "tsv":
        lines = ["\t".join(_csv_headers(structured))]
        for r in results:
            lines.append(
                "\t".join(
                    _sanitize_tsv_cell(cell)
                    for cell in _csv_row(r, structured=structured)
                )
            )
        return "\n".join(lines) + "\n"
    if canonical == "markdown":
        return "\n".join(
            format_markdown_entry(r, structured=structured) for r in results
        )
    if canonical == "xmp":
        return "\n".join(format_xmp(r) for r in results)
    raise ValueError(f"Unsupported format: {fmt}")


def write_sidecar_file(
    image_path: Path,
    result: ImageDescriptionResult,
    fmt: str,
    *,
    structured: bool = False,
) -> Path:
    """Write a per-image sidecar file next to image_path (e.g. photo.jpg.txt or photo.jpg.xmp)."""
    canonical = normalize_format(fmt)
    ext = sidecar_extension(canonical)
    sidecar_path = image_path.with_name(f"{image_path.name}{ext}")
    content = format_results([result], canonical, structured=structured)
    sidecar_path.write_text(content, encoding="utf-8")
    return sidecar_path
