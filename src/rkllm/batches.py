from dataclasses import dataclass
from pathlib import Path
from rkllm.describe import check_image_metadata_support
from rkllm.describe import DescribeError
from rkllm.describe import embed_image_metadata_bytes
from rkllm.describe import format_xmp
from rkllm.describe import ImageDescriptionResult
from rkllm.describe import parse_structured_response
from rkllm.file_convert import choose_libreoffice_target_format
from rkllm.file_convert import convert_document_with_libreoffice
from rkllm.file_convert import FileConvertError
from rkllm.file_convert import find_libreoffice_binary
from rkllm.file_convert import is_libreoffice_convertible
from rkllm.file_convert import sniff_file_format
from rkllm.file_convert import SniffedFile
from rkllm.pdf_extract import PdfExtractError
from rkllm.pdf_extract import safe_pdf_extract
from rkllm.web_fetch import extract_readable_text
from typing import Any
import asyncio
import base64
import csv
import io
import json
import logging
import os
import re
import shutil
import tempfile
import threading
import time
import uuid
import xml.etree.ElementTree as ET
import zipfile


logger = logging.getLogger("rkllm.batches")

DEFAULT_BATCHES_MAX_GB = 128.0
DEFAULT_BATCHES_TTL_HOURS = 72.0
DEFAULT_BATCHES_UPLOAD_TTL_HOURS = 2.0
DEFAULT_MAX_BATCH_ITEM_BYTES = 100 * 1024 * 1024  # 100 MiB per item
DEFAULT_MAX_BATCH_ITEMS = 2000

SUPPORTED_BATCH_PRESETS = (
    "describe_images",
    "summarize_docs",
    "extract_table",
    "url_digest",
    "transcribe_audio",
    "radio_program",
    "custom",
)

_SAFE_AUDIO_EXTS = frozenset({"ogg", "mp3", "wav"})
_AUDIO_EXT_MEDIA_TYPES = {
    "ogg": "audio/ogg",
    "mp3": "audio/mpeg",
    "wav": "audio/wav",
}

TERMINAL_BATCH_STATUSES = frozenset({"completed", "failed", "cancelled"})
TERMINAL_ITEM_STATUSES = frozenset({"completed", "failed", "cancelled"})

_SAFE_BATCH_ID_RE = re.compile(r"^batch_[a-f0-9]{12,32}$")
_SAFE_ITEM_ID_RE = re.compile(r"^item_[0-9]{4,8}$")

_MAX_ZIP_ENTRIES = 500
_MAX_ZIP_UNCOMPRESSED_BYTES = 25 * 1024 * 1024
_MAX_SHARED_STRINGS = 100_000
_MAX_SHARED_STRING_CHARS = 10 * 1024 * 1024
_MAX_ACTIVE_BATCHES = 32
_MAX_SUBSCRIBERS_PER_BATCH = 16
_XML_DTD_ENTITY_RE = re.compile(rb"<!(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)


class BatchError(Exception):
    def __init__(self, message: str, *, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _ensure_private_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        os.chmod(path, 0o700)
    except OSError:
        pass


def _chmod_private_file(path: Path) -> None:
    try:
        if path.exists():
            os.chmod(path, 0o600)
    except OSError:
        pass


def default_batches_dir() -> Path:
    xdg = os.environ.get("XDG_CACHE_HOME")
    base = Path(xdg) if xdg else (Path.home() / ".cache")
    return base / "rkllm" / "batches"


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    _ensure_private_dir(path.parent)
    tmp = path.parent / f".{path.name}.{uuid.uuid4().hex[:8]}.tmp"
    payload = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as fp:
        fp.write(payload)
    os.replace(tmp, path)
    _chmod_private_file(path)


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else None
    except Exception:
        return None


def _dir_size_bytes(root: Path) -> int:
    total = 0
    try:
        for entry in root.rglob("*"):
            try:
                if entry.is_file() and not entry.is_symlink():
                    total += entry.stat().st_size
            except OSError:
                continue
    except OSError:
        pass
    return total


def _sanitize_filename(name: str | None, fallback: str) -> str:
    raw = (name or "").strip().replace("\\", "/")
    base = raw.rsplit("/", 1)[-1].strip()
    base = re.sub(r"[\x00-\x1f\x7f]+", "", base)
    if not base or base in (".", ".."):
        return fallback
    return base[:200]


def _extract_office_zip_text(
    raw_bytes: bytes, suffix: str, *, max_chars: int = 200_000
) -> str:
    """Extract readable text from DOCX, PPTX, XLSX, ODT, ODS, ODP safely via stdlib zipfile."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(raw_bytes))
    except zipfile.BadZipFile as exc:
        raise BatchError(f"Invalid Office/OpenDocument archive: {exc}") from exc

    char_budget = max(1, int(max_chars))
    with zf:
        infos = zf.infolist()
        if len(infos) > _MAX_ZIP_ENTRIES:
            raise BatchError("Archive exceeds maximum entry count.", status_code=413)
        total_uncompressed = 0
        total_chars = 0
        sections: list[str] = []

        def _read_xml(member_name: str) -> ET.Element | None:
            nonlocal total_uncompressed
            try:
                info = zf.getinfo(member_name)
            except KeyError:
                return None
            remaining = _MAX_ZIP_UNCOMPRESSED_BYTES - total_uncompressed
            if remaining <= 0:
                raise BatchError(
                    "Archive exceeds maximum uncompressed XML size.",
                    status_code=413,
                )
            with zf.open(info, "r") as fp:
                data = fp.read(remaining + 1)
            if len(data) > remaining:
                raise BatchError(
                    "Archive exceeds maximum uncompressed XML size.",
                    status_code=413,
                )
            if _XML_DTD_ENTITY_RE.search(data):
                raise BatchError(
                    "Blocked XML archive entry containing DTD/ENTITY declaration.",
                    status_code=400,
                )
            total_uncompressed += len(data)
            try:
                return ET.fromstring(data)
            except ET.ParseError:
                return None

        def _collect_text(root: ET.Element, tag_suffix: str) -> str:
            parts: list[str] = []
            for el in root.iter():
                if el.tag.endswith(tag_suffix) and el.text:
                    parts.append(el.text)
            return "".join(parts)

        def _iter_top_level_blocks(
            root: ET.Element, tag_suffixes: tuple[str, ...]
        ):
            stack = list(reversed(list(root)))
            while stack:
                el = stack.pop()
                if any(el.tag.endswith(sfx) for sfx in tag_suffixes):
                    yield el
                else:
                    children = list(el)
                    for child in reversed(children):
                        stack.append(child)

        names = [i.filename for i in infos]
        if suffix == ".docx":
            root = _read_xml("word/document.xml")
            if root is not None:
                for p in _iter_top_level_blocks(root, ("}p",)):
                    line = _collect_text(p, "}t").strip()
                    if line:
                        sections.append(line)
                        total_chars += len(line) + 2
                        if total_chars >= char_budget:
                            break
        elif suffix == ".pptx":
            slides = sorted(
                (n for n in names if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)),
                key=lambda s: int(re.findall(r"\d+", s)[-1]),
            )
            for idx, sname in enumerate(slides, start=1):
                if total_chars >= char_budget:
                    break
                root = _read_xml(sname)
                if root is None:
                    continue
                lines: list[str] = []
                for p in _iter_top_level_blocks(root, ("}p",)):
                    txt = _collect_text(p, "}t").strip()
                    if txt:
                        lines.append(txt)
                        total_chars += len(txt) + 1
                        if total_chars >= char_budget:
                            break
                if lines:
                    sections.append(f"## Slide {idx}\n" + "\n".join(lines))
        elif suffix == ".xlsx":
            shared: list[str] = []
            shared_chars = 0
            ss_root = _read_xml("xl/sharedStrings.xml")
            if ss_root is not None:
                for si in ss_root.iter():
                    if si.tag.endswith("}si"):
                        if len(shared) >= _MAX_SHARED_STRINGS:
                            break
                        sval = _collect_text(si, "}t")
                        shared_chars += len(sval)
                        if shared_chars > _MAX_SHARED_STRING_CHARS:
                            raise BatchError(
                                "Spreadsheet sharedStrings exceeds maximum size.",
                                status_code=413,
                            )
                        shared.append(sval)
            sheets = sorted(
                (n for n in names if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n)),
                key=lambda s: int(re.findall(r"\d+", s)[-1]),
            )
            for idx, sh_name in enumerate(sheets, start=1):
                if total_chars >= char_budget:
                    break
                root = _read_xml(sh_name)
                if root is None:
                    continue
                rows_out: list[str] = []
                for row in root.iter():
                    if not row.tag.endswith("}row"):
                        continue
                    vals: list[str] = []
                    for c in row:
                        if not c.tag.endswith("}c"):
                            continue
                        if len(vals) >= 1024:
                            break
                        ctype = c.attrib.get("t", "")
                        val = ""
                        if ctype == "inlineStr":
                            val = _collect_text(c, "}t")
                        else:
                            for child in c:
                                if child.tag.endswith("}v") and child.text is not None:
                                    if ctype == "s":
                                        try:
                                            val = shared[int(child.text)]
                                        except (ValueError, IndexError):
                                            val = child.text
                                    else:
                                        val = child.text
                                    break
                        vals.append(val.strip())
                    if any(vals):
                        row_line = "\t".join(vals)
                        rows_out.append(row_line)
                        total_chars += len(row_line) + 1
                        if total_chars >= char_budget:
                            break
                if rows_out:
                    sections.append(f"## Sheet {idx}\n" + "\n".join(rows_out))
        elif suffix in (".odt", ".ods", ".odp"):
            root = _read_xml("content.xml")
            if root is not None:
                for p in _iter_top_level_blocks(root, ("}p", "}h")):
                    txt = "".join(p.itertext()).strip()
                    if txt:
                        sections.append(txt)
                        total_chars += len(txt) + 2
                        if total_chars >= char_budget:
                            break
        else:
            raise BatchError(f"Unsupported archive format: {suffix}")

        return "\n\n".join(sections).strip()[:char_budget]


def _extract_document_text_via_libreoffice(
    raw_bytes: bytes,
    *,
    filename: str,
    sniffed: SniffedFile,
    max_chars: int,
) -> str:
    """Convert legacy/complex Office documents via headless LibreOffice and extract text."""
    target = choose_libreoffice_target_format(filename, sniffed)
    try:
        converted_bytes, out_name = convert_document_with_libreoffice(
            raw_bytes,
            filename=filename,
            target_format=target,
        )
    except FileConvertError as exc:
        raise BatchError(exc.message, status_code=exc.status_code) from exc

    out_ext = Path(out_name).suffix.lower()
    if out_ext in (".docx", ".pptx", ".xlsx", ".odt", ".ods", ".odp"):
        text = _extract_office_zip_text(converted_bytes, out_ext)
        if text:
            return text[:max_chars]
    elif out_ext == ".pdf" or converted_bytes[:5] == b"%PDF-":
        try:
            b64 = base64.b64encode(converted_bytes).decode("ascii")
            res = safe_pdf_extract(data_base64=b64, max_chars=max_chars)
            if res.content.strip():
                return res.content.strip()[:max_chars]
        except PdfExtractError as exc:
            raise BatchError(exc.message, status_code=exc.status_code) from exc
    else:
        text = converted_bytes.decode("utf-8", errors="replace").lstrip("\ufeff").strip()
        if text:
            return text[:max_chars]

    # Secondary fallback: convert to PDF and extract via pdftotext/builtin PDF extractor
    if target != "pdf":
        try:
            pdf_bytes, _pdf_name = convert_document_with_libreoffice(
                raw_bytes,
                filename=filename,
                target_format="pdf",
            )
            b64 = base64.b64encode(pdf_bytes).decode("ascii")
            res = safe_pdf_extract(data_base64=b64, max_chars=max_chars)
            return res.content.strip()[:max_chars]
        except (FileConvertError, PdfExtractError):
            pass
    return ""


def extract_document_text_from_bytes(
    raw_bytes: bytes,
    *,
    filename: str,
    mime_type: str | None = None,
    max_chars: int = 200_000,
) -> str:
    """Extract clean text from PDF, Office/OpenDocument (including legacy .doc/.xls/.ppt/.rtf), HTML, or plain text bytes."""
    sniffed = sniff_file_format(
        raw_bytes,
        filename=filename,
        mime_type=mime_type or "",
    )

    if sniffed.format == "pdf":
        try:
            b64 = base64.b64encode(raw_bytes).decode("ascii")
            res = safe_pdf_extract(data_base64=b64, max_chars=max_chars)
            return res.content.strip()
        except PdfExtractError as exc:
            raise BatchError(exc.message, status_code=exc.status_code) from exc

    if sniffed.kind == "document" and sniffed.format in (
        "docx",
        "pptx",
        "xlsx",
        "odt",
        "ods",
        "odp",
    ):
        text = _extract_office_zip_text(
            raw_bytes, f".{sniffed.format}", max_chars=max_chars
        )
        return text[:max_chars]

    if is_libreoffice_convertible(filename, sniffed):
        return _extract_document_text_via_libreoffice(
            raw_bytes,
            filename=filename,
            sniffed=sniffed,
            max_chars=max_chars,
        )

    if sniffed.format == "html":
        _title, readable = extract_readable_text(raw_bytes, content_type="text/html")
        return readable.strip()[:max_chars]

    if sniffed.kind in ("image", "audio", "binary") and sniffed.format != "empty":
        raise BatchError(
            f"Unsupported binary file '{filename}' (detected {sniffed.kind}/{sniffed.format}) for text extraction.",
            status_code=415,
        )

    text = raw_bytes.decode("utf-8", errors="replace")
    return text.strip()[:max_chars]


def chunk_text_for_summary(
    text: str,
    *,
    chunk_chars: int = 8000,
    overlap_chars: int = 300,
) -> list[str]:
    cleaned = text.strip()
    if not cleaned:
        return []
    if len(cleaned) <= chunk_chars:
        return [cleaned]
    chunks: list[str] = []
    pos = 0
    n = len(cleaned)
    while pos < n:
        end = min(n, pos + chunk_chars)
        if end < n:
            # Prefer splitting on a paragraph or newline boundary
            split_at = cleaned.rfind("\n\n", pos + chunk_chars // 2, end)
            if split_at == -1:
                split_at = cleaned.rfind("\n", pos + chunk_chars // 2, end)
            if split_at != -1 and split_at > pos:
                end = split_at
        part = cleaned[pos:end].strip()
        if part:
            chunks.append(part)
        if end >= n:
            break
        pos = max(pos + 1, end - overlap_chars)
    return chunks


def parse_json_fields_lenient(
    raw_text: str,
    *,
    expected_fields: list[str] | None = None,
) -> dict[str, Any]:
    """Parse a JSON object from model output, tolerating markdown code fences and stray prose."""
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if len(lines) >= 2 and lines[-1].strip().startswith("```"):
            cleaned = "\n".join(lines[1:-1]).strip()

    candidates = [cleaned]
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end > start:
        candidates.append(cleaned[start : end + 1])

    for cand in candidates:
        repaired = re.sub(r",\s*([}\]])", r"\1", cand)
        for attempt in (cand, repaired):
            try:
                obj = json.loads(attempt, strict=False)
                if isinstance(obj, dict):
                    return obj
            except json.JSONDecodeError:
                continue

    fallback: dict[str, Any] = {"text": raw_text.strip()}
    if expected_fields:
        for k in expected_fields:
            fallback.setdefault(k, "")
    return fallback


@dataclass
class BatchWorkUnit:
    batch_id: str
    item_id: str  # "item_0001" or "__reduce__"


class BatchQueueManager:
    """NVMe directory-per-batch persistent queue with TTL, quota, and crash recovery."""

    def __init__(
        self,
        batches_dir: Path | str | None = None,
        *,
        max_bytes: int = int(DEFAULT_BATCHES_MAX_GB * 1024 * 1024 * 1024),
        ttl_hours: float = DEFAULT_BATCHES_TTL_HOURS,
        upload_ttl_hours: float = DEFAULT_BATCHES_UPLOAD_TTL_HOURS,
        max_item_bytes: int = DEFAULT_MAX_BATCH_ITEM_BYTES,
        max_items_per_batch: int = DEFAULT_MAX_BATCH_ITEMS,
    ):
        self.batches_dir = (
            Path(os.path.expanduser(str(batches_dir))).resolve()
            if batches_dir
            else default_batches_dir()
        )
        self.max_bytes = max(1024 * 1024, int(max_bytes))
        self.ttl_seconds = max(60.0, float(ttl_hours) * 3600.0)
        self.upload_ttl_seconds = max(60.0, float(upload_ttl_hours) * 3600.0)
        self.max_item_bytes = max(1024, int(max_item_bytes))
        self.max_items_per_batch = max(1, int(max_items_per_batch))

        self._lock = threading.RLock()
        self._subscribers: dict[str, set[asyncio.Queue[dict[str, Any]]]] = {}
        self._loop: asyncio.AbstractEventLoop | None = None
        self._wakeup_event: asyncio.Event | None = None
        self._export_zip_sem = threading.Semaphore(2)
        try:
            _ensure_private_dir(self.batches_dir)
        except OSError:
            pass

    def bind_event_loop(self, loop: asyncio.AbstractEventLoop) -> asyncio.Event:
        self._loop = loop
        if self._wakeup_event is None:
            self._wakeup_event = asyncio.Event()
        return self._wakeup_event

    def notify_worker(self) -> None:
        loop = self._loop
        ev = self._wakeup_event
        if loop is not None and ev is not None and not loop.is_closed():
            loop.call_soon_threadsafe(ev.set)

    def subscribe(self, batch_id: str) -> asyncio.Queue[dict[str, Any]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=256)
        with self._lock:
            subs = self._subscribers.setdefault(batch_id, set())
            if len(subs) >= _MAX_SUBSCRIBERS_PER_BATCH:
                raise BatchError(
                    f"Too many concurrent event streams for batch '{batch_id}' "
                    f"(max {_MAX_SUBSCRIBERS_PER_BATCH}).",
                    status_code=429,
                )
            subs.add(q)
        return q

    def unsubscribe(self, batch_id: str, q: asyncio.Queue[dict[str, Any]]) -> None:
        with self._lock:
            subs = self._subscribers.get(batch_id)
            if subs is not None:
                subs.discard(q)
                if not subs:
                    self._subscribers.pop(batch_id, None)

    def _publish(self, batch_id: str, event: dict[str, Any]) -> None:
        loop = self._loop
        if loop is None or loop.is_closed():
            return
        with self._lock:
            subs = list(self._subscribers.get(batch_id, ()))
        for q in subs:

            def _put(target_q=q, payload=event):
                try:
                    target_q.put_nowait(payload)
                except asyncio.QueueFull:
                    try:
                        target_q.get_nowait()
                    except asyncio.QueueEmpty:
                        pass
                    try:
                        target_q.put_nowait(payload)
                    except asyncio.QueueFull:
                        pass

            loop.call_soon_threadsafe(_put)

    def _batch_dir(self, batch_id: str) -> Path:
        if not _SAFE_BATCH_ID_RE.fullmatch(batch_id):
            raise BatchError(f"Invalid batch ID '{batch_id}'.", status_code=400)
        return self.batches_dir / batch_id

    def _manifest_path(self, batch_id: str) -> Path:
        return self._batch_dir(batch_id) / "manifest.json"

    def _items_dir(self, batch_id: str) -> Path:
        return self._batch_dir(batch_id) / "items"

    def _item_meta_path(self, batch_id: str, item_id: str) -> Path:
        if not _SAFE_ITEM_ID_RE.fullmatch(item_id):
            raise BatchError(f"Invalid item ID '{item_id}'.", status_code=400)
        idx_str = item_id[len("item_") :]
        return self._items_dir(batch_id) / f"{idx_str}_meta.json"

    def _item_input_path(self, batch_id: str, item_id: str) -> Path:
        if not _SAFE_ITEM_ID_RE.fullmatch(item_id):
            raise BatchError(f"Invalid item ID '{item_id}'.", status_code=400)
        idx_str = item_id[len("item_") :]
        return self._items_dir(batch_id) / f"{idx_str}_input.bin"

    def _item_result_path(self, batch_id: str, item_id: str) -> Path:
        if not _SAFE_ITEM_ID_RE.fullmatch(item_id):
            raise BatchError(f"Invalid item ID '{item_id}'.", status_code=400)
        idx_str = item_id[len("item_") :]
        return self._items_dir(batch_id) / f"{idx_str}_result.json"

    def _item_audio_path(
        self, batch_id: str, item_id: str, ext: str = "ogg"
    ) -> Path:
        if not _SAFE_ITEM_ID_RE.fullmatch(item_id):
            raise BatchError(f"Invalid item ID '{item_id}'.", status_code=400)
        norm_ext = ext.strip().lower().lstrip(".")
        if norm_ext not in _SAFE_AUDIO_EXTS:
            raise BatchError(
                f"Unsupported audio extension '{ext}'.", status_code=400
            )
        idx_str = item_id[len("item_") :]
        return self._items_dir(batch_id) / f"{idx_str}_audio.{norm_ext}"

    def save_item_audio(
        self,
        batch_id: str,
        item_id: str,
        audio_bytes: bytes,
        *,
        ext: str,
    ) -> str:
        """Persist rendered radio/audio output for a batch item atomically."""
        norm_ext = ext.strip().lower().lstrip(".")
        if norm_ext not in _SAFE_AUDIO_EXTS:
            raise BatchError(f"Unsupported audio extension '{ext}'.")
        with self._lock:
            self._load_manifest_locked(batch_id)
            if _read_json(self._item_meta_path(batch_id, item_id)) is None:
                raise BatchError(f"Item '{item_id}' not found.", status_code=404)
            target = self._item_audio_path(batch_id, item_id, norm_ext)
            target.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp_name = tempfile.mkstemp(
                dir=target.parent, prefix=f".{target.name}."
            )
            tmp_path = Path(tmp_name)
            try:
                with os.fdopen(fd, "wb") as fp:
                    fp.write(audio_bytes)
                _chmod_private_file(tmp_path)
                os.replace(tmp_path, target)
            except Exception:
                tmp_path.unlink(missing_ok=True)
                raise
            return target.name

    def get_item_audio_path(
        self, batch_id: str, item_id: str
    ) -> tuple[Path, str, str]:
        """Return (audio_path, media_type, download_filename) for a completed radio item."""
        with self._lock:
            self._load_manifest_locked(batch_id)
            meta = _read_json(self._item_meta_path(batch_id, item_id))
            if meta is None:
                raise BatchError(f"Item '{item_id}' not found.", status_code=404)
            if str(meta.get("status") or "") != "completed":
                raise BatchError(
                    f"Item '{item_id}' is not completed (status='{meta.get('status')}').",
                    status_code=409,
                )
            res = _read_json(self._item_result_path(batch_id, item_id))
            parsed = (
                res.get("parsed")
                if isinstance(res, dict) and isinstance(res.get("parsed"), dict)
                else {}
            )
            ext_hint = str(parsed.get("format") or "").strip().lower().lstrip(".")
            candidates = (
                [ext_hint] if ext_hint in _SAFE_AUDIO_EXTS else []
            ) + [e for e in ("ogg", "mp3", "wav") if e != ext_hint]
            found_path: Path | None = None
            found_ext = "ogg"
            for cand_ext in candidates:
                cand_path = self._item_audio_path(batch_id, item_id, cand_ext)
                if cand_path.is_file():
                    found_path = cand_path
                    found_ext = cand_ext
                    break
            if found_path is None:
                raise BatchError(
                    f"Rendered audio for '{item_id}' was not found.",
                    status_code=404,
                )
            base_name = _sanitize_filename(
                str(meta.get("filename") or ""), fallback=item_id
            )
            stem = Path(base_name).stem or item_id
            dl_name = f"{stem}.{found_ext}"
            return found_path, _AUDIO_EXT_MEDIA_TYPES[found_ext], dl_name

    def _reduce_result_path(self, batch_id: str) -> Path:
        return self._batch_dir(batch_id) / "reduce_result.json"

    def _load_manifest_locked(self, batch_id: str) -> dict[str, Any]:
        manifest = _read_json(self._manifest_path(batch_id))
        if manifest is None:
            raise BatchError(f"Batch '{batch_id}' not found.", status_code=404)
        return manifest

    def _exports_tmp_dir(self) -> Path:
        return self.batches_dir / ".exports_tmp"

    def _enrich_item_metadata_support_locked(
        self,
        batch_id: str,
        item: dict[str, Any],
        *,
        exiftool_bin: str | None = None,
    ) -> dict[str, Any]:
        item_id = str(item.get("item_id") or "")
        detected_kind = str(item.get("detected_kind") or "").strip().lower()
        detected_format = str(item.get("detected_format") or "").strip().lower()
        in_path = (
            self._item_input_path(batch_id, item_id)
            if _SAFE_ITEM_ID_RE.fullmatch(item_id)
            else None
        )
        input_exists = (
            in_path is not None
            and not bool(item.get("input_deleted"))
            and in_path.is_file()
        )
        if (not detected_kind or not detected_format) and input_exists and in_path is not None:
            try:
                with in_path.open("rb") as fp:
                    head = fp.read(4096)
                sniffed = sniff_file_format(
                    head,
                    filename=str(item.get("filename") or ""),
                    mime_type=str(item.get("mime_type") or ""),
                )
                detected_kind = sniffed.kind
                detected_format = sniffed.format
            except OSError:
                pass
        item["detected_kind"] = detected_kind or None
        item["detected_format"] = detected_format or None

        if detected_kind != "image":
            item["metadata_download_supported"] = False
            item["metadata_download_reason"] = None
            return item

        if str(item.get("status") or "") != "completed":
            item["metadata_download_supported"] = False
            item["metadata_download_reason"] = "not_completed"
            return item

        if not input_exists:
            item["metadata_download_supported"] = False
            item["metadata_download_reason"] = "input_deleted"
            return item

        res = item.get("result") if isinstance(item.get("result"), dict) else None
        if res is None and _SAFE_ITEM_ID_RE.fullmatch(item_id):
            res = _read_json(self._item_result_path(batch_id, item_id))
        parsed = res.get("parsed") if isinstance(res, dict) and isinstance(res.get("parsed"), dict) else {}
        desc_text = str(
            parsed.get("description") or (res.get("raw_text") if isinstance(res, dict) else "") or ""
        ).strip()
        if not desc_text:
            item["metadata_download_supported"] = False
            item["metadata_download_reason"] = "no_description"
            return item

        support = check_image_metadata_support(
            detected_format,
            detected_kind=detected_kind,
            exiftool_bin=exiftool_bin,
        )
        item["metadata_download_supported"] = support.supported
        item["metadata_download_reason"] = support.reason
        return item

    def _load_all_items_locked(
        self, batch_id: str, *, include_results: bool = False
    ) -> list[dict[str, Any]]:
        items_dir = self._items_dir(batch_id)
        if not items_dir.is_dir():
            return []
        items: list[dict[str, Any]] = []
        for meta_path in sorted(items_dir.glob("*_meta.json")):
            meta = _read_json(meta_path)
            if meta is None:
                continue
            item_copy = dict(meta)
            if include_results:
                item_id = str(meta.get("item_id") or "")
                if _SAFE_ITEM_ID_RE.fullmatch(item_id):
                    res = _read_json(self._item_result_path(batch_id, item_id))
                    if res is not None:
                        item_copy["result"] = res
                self._enrich_item_metadata_support_locked(batch_id, item_copy)
            items.append(item_copy)
        items.sort(key=lambda x: int(x.get("index") or 0))
        return items

    def _refresh_counts_locked(
        self, batch_id: str, manifest: dict[str, Any]
    ) -> dict[str, Any]:
        items = self._load_all_items_locked(batch_id, include_results=False)
        counts = {
            "total": len(items),
            "queued": 0,
            "running": 0,
            "completed": 0,
            "failed": 0,
            "cancelled": 0,
        }
        for it in items:
            st = str(it.get("status") or "queued")
            if st in counts:
                counts[st] += 1
        manifest["counts"] = counts
        manifest["updated_at"] = round(time.time(), 3)
        return manifest

    def recover_on_startup(self) -> dict[str, int]:
        """Recover interrupted batches after a server restart and sweep expired/orphan entries."""
        recovered_batches = 0
        recovered_items = 0
        with self._lock:
            _ensure_private_dir(self.batches_dir)
            for entry in sorted(self.batches_dir.iterdir()):
                if not entry.is_dir() or not _SAFE_BATCH_ID_RE.fullmatch(entry.name):
                    continue
                batch_id = entry.name
                manifest = _read_json(self._manifest_path(batch_id))
                if manifest is None:
                    continue
                changed = False
                if manifest.get("status") == "running":
                    manifest["status"] = "queued"
                    changed = True
                    recovered_batches += 1
                if manifest.get("reduce_status") == "running":
                    manifest["reduce_status"] = "pending"
                    changed = True
                items_dir = self._items_dir(batch_id)
                if items_dir.is_dir():
                    for meta_path in sorted(items_dir.glob("*_meta.json")):
                        meta = _read_json(meta_path)
                        if meta is not None and meta.get("status") == "running":
                            meta["status"] = "queued"
                            meta["started_at"] = None
                            _atomic_write_json(meta_path, meta)
                            recovered_items += 1
                            changed = True
                if changed:
                    self._refresh_counts_locked(batch_id, manifest)
                    _atomic_write_json(self._manifest_path(batch_id), manifest)
        reaped = self.cleanup()
        return {
            "recovered_batches": recovered_batches,
            "recovered_items": recovered_items,
            **reaped,
        }

    def create_batch(
        self,
        *,
        preset: str,
        model: str,
        title: str | None = None,
        language: str | None = None,
        prompt: str | None = None,
        schema_fields: list[str] | None = None,
        reduce_prompt: str | None = None,
        enable_thinking: bool = False,
        max_tokens: int | None = None,
        ttl_hours: float | None = None,
        delete_inputs_on_complete: bool = False,
        asr_model: str | None = None,
    ) -> dict[str, Any]:
        norm_preset = (preset or "custom").strip().lower()
        if norm_preset not in SUPPORTED_BATCH_PRESETS:
            raise BatchError(
                f"Unsupported batch preset '{preset}'. Expected one of: {', '.join(SUPPORTED_BATCH_PRESETS)}."
            )
        if not model or not model.strip():
            raise BatchError("Batch model is required.")

        eff_ttl_seconds = self.ttl_seconds
        if ttl_hours is not None:
            if ttl_hours <= 0:
                raise BatchError("ttl_hours must be > 0.")
            eff_ttl_seconds = min(float(ttl_hours) * 3600.0, self.ttl_seconds)

        fields = [
            f.strip() for f in (schema_fields or []) if isinstance(f, str) and f.strip()
        ]

        batch_id = f"batch_{uuid.uuid4().hex[:16]}"
        now = round(time.time(), 3)
        default_lang = "auto" if norm_preset == "radio_program" else "en"
        manifest: dict[str, Any] = {
            "batch_id": batch_id,
            "title": (title or "").strip()
            or f"{norm_preset.replace('_', ' ').title()}",
            "preset": norm_preset,
            "model": model.strip(),
            "asr_model": (asr_model or "").strip() or None,
            "language": (language or default_lang).strip() or default_lang,
            "prompt": (prompt or "").strip() or None,
            "schema_fields": fields,
            "reduce_prompt": (reduce_prompt or "").strip() or None,
            "reduce_status": "pending" if (reduce_prompt or "").strip() else "none",
            "enable_thinking": bool(enable_thinking),
            "max_tokens": int(max_tokens) if max_tokens and max_tokens > 0 else None,
            "delete_inputs_on_complete": bool(delete_inputs_on_complete),
            "status": "uploading",
            "created_at": now,
            "updated_at": now,
            "started_at": None,
            "finished_at": None,
            "ttl_seconds": eff_ttl_seconds,
            "expires_at": round(now + self.upload_ttl_seconds, 3),
            "next_item_index": 1,
            "counts": {
                "total": 0,
                "queued": 0,
                "running": 0,
                "completed": 0,
                "failed": 0,
                "cancelled": 0,
            },
            "error": None,
        }
        with self._lock:
            active_batches = sum(
                1
                for b in self.list_batches()
                if str(b.get("status") or "") in ("uploading", "queued", "running", "paused")
            )
            if active_batches >= _MAX_ACTIVE_BATCHES:
                self.cleanup()
                active_batches = sum(
                    1
                    for b in self.list_batches()
                    if str(b.get("status") or "") in ("uploading", "queued", "running", "paused")
                )
            if active_batches >= _MAX_ACTIVE_BATCHES:
                raise BatchError(
                    f"Maximum number of active/uploading batches ({_MAX_ACTIVE_BATCHES}) reached.",
                    status_code=429,
                )
            bdir = self._batch_dir(batch_id)
            _ensure_private_dir(bdir)
            _ensure_private_dir(bdir / "items")
            _atomic_write_json(self._manifest_path(batch_id), manifest)
        return dict(manifest)

    def add_item(
        self,
        batch_id: str,
        *,
        filename: str | None = None,
        raw_bytes: bytes | None = None,
        text: str | None = None,
        source_url: str | None = None,
        mime_type: str | None = None,
        client_item_id: str | None = None,
    ) -> dict[str, Any]:
        payload_bytes: bytes
        if raw_bytes is not None:
            payload_bytes = raw_bytes
        elif text is not None:
            payload_bytes = text.encode("utf-8")
        elif source_url is not None:
            payload_bytes = source_url.strip().encode("utf-8")
        else:
            raise BatchError("Item requires file bytes, text, or url.")

        if len(payload_bytes) > self.max_item_bytes:
            raise BatchError(
                f"Item exceeds maximum size ({self.max_item_bytes // (1024 * 1024)} MiB).",
                status_code=413,
            )

        with self._lock:
            manifest = self._load_manifest_locked(batch_id)
            if manifest.get("status") != "uploading":
                raise BatchError(
                    f"Cannot add items to batch in status '{manifest.get('status')}' (must be 'uploading').",
                    status_code=409,
                )

            existing_items = self._load_all_items_locked(
                batch_id, include_results=False
            )
            if client_item_id:
                for it in existing_items:
                    if it.get("client_item_id") == client_item_id:
                        return it

            if len(existing_items) >= self.max_items_per_batch:
                raise BatchError(
                    f"Batch item limit ({self.max_items_per_batch}) reached.",
                    status_code=400,
                )

            used_bytes = _dir_size_bytes(self.batches_dir)
            if used_bytes + len(payload_bytes) > self.max_bytes:
                self.cleanup()
                used_bytes = _dir_size_bytes(self.batches_dir)
            if used_bytes + len(payload_bytes) > self.max_bytes:
                raise BatchError(
                    f"Batch storage quota ({self.max_bytes} bytes) exceeded.",
                    status_code=507,
                )

            idx = int(manifest.get("next_item_index") or (len(existing_items) + 1))
            item_id = f"item_{idx:04d}"
            safe_name = _sanitize_filename(
                filename,
                fallback=(
                    f"url_{idx:04d}.txt" if source_url else f"item_{idx:04d}.txt"
                ),
            )
            now = round(time.time(), 3)

            in_path = self._item_input_path(batch_id, item_id)
            _ensure_private_dir(in_path.parent)
            tmp_in = in_path.parent / f".{in_path.name}.{uuid.uuid4().hex[:8]}.tmp"
            fd_in = os.open(str(tmp_in), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd_in, "wb") as fp_in:
                fp_in.write(payload_bytes)
            os.replace(tmp_in, in_path)
            _chmod_private_file(in_path)

            if source_url:
                detected_kind, detected_format = "text", "url"
            else:
                sniffed = sniff_file_format(
                    payload_bytes[:4096],
                    filename=safe_name,
                    mime_type=(mime_type or "").strip(),
                )
                detected_kind, detected_format = sniffed.kind, sniffed.format

            meta: dict[str, Any] = {
                "item_id": item_id,
                "index": idx,
                "filename": safe_name,
                "mime_type": (mime_type or "application/octet-stream").strip(),
                "detected_kind": detected_kind,
                "detected_format": detected_format,
                "size_bytes": len(payload_bytes),
                "source_url": (source_url or "").strip() or None,
                "client_item_id": (client_item_id or "").strip() or None,
                "status": "queued",
                "attempts": 0,
                "created_at": now,
                "started_at": None,
                "finished_at": None,
                "usage": None,
                "error": None,
                "input_deleted": False,
            }
            _atomic_write_json(self._item_meta_path(batch_id, item_id), meta)

            manifest["next_item_index"] = idx + 1
            manifest["expires_at"] = round(now + self.upload_ttl_seconds, 3)
            self._refresh_counts_locked(batch_id, manifest)
            _atomic_write_json(self._manifest_path(batch_id), manifest)
            return meta

    def start_batch(self, batch_id: str) -> dict[str, Any]:
        with self._lock:
            manifest = self._load_manifest_locked(batch_id)
            st = manifest.get("status")
            if st == "queued" or st == "running":
                return dict(manifest)
            if st != "uploading":
                raise BatchError(
                    f"Cannot start batch in status '{st}'.",
                    status_code=409,
                )
            self._refresh_counts_locked(batch_id, manifest)
            total = int(manifest["counts"]["total"])
            now = round(time.time(), 3)
            if total == 0:
                manifest["status"] = "completed"
                manifest["finished_at"] = now
                manifest["expires_at"] = round(
                    now + float(manifest.get("ttl_seconds") or self.ttl_seconds), 3
                )
            else:
                manifest["status"] = "queued"
                manifest["expires_at"] = None
            manifest["updated_at"] = now
            _atomic_write_json(self._manifest_path(batch_id), manifest)
        self._publish(batch_id, {"type": "batch_status", "batch": manifest})
        self.notify_worker()
        return dict(manifest)

    def pause_batch(self, batch_id: str) -> dict[str, Any]:
        with self._lock:
            manifest = self._load_manifest_locked(batch_id)
            if manifest.get("status") in TERMINAL_BATCH_STATUSES:
                raise BatchError(
                    f"Cannot pause terminal batch '{batch_id}'.", status_code=409
                )
            now = round(time.time(), 3)
            manifest["status"] = "paused"
            manifest["updated_at"] = now
            manifest["expires_at"] = round(
                now + float(manifest.get("ttl_seconds") or self.ttl_seconds), 3
            )
            _atomic_write_json(self._manifest_path(batch_id), manifest)
        self._publish(batch_id, {"type": "batch_status", "batch": manifest})
        return dict(manifest)

    def resume_batch(self, batch_id: str) -> dict[str, Any]:
        with self._lock:
            manifest = self._load_manifest_locked(batch_id)
            if manifest.get("status") != "paused":
                raise BatchError(
                    f"Batch '{batch_id}' is not paused (status='{manifest.get('status')}').",
                    status_code=409,
                )
            manifest["status"] = "queued"
            manifest["expires_at"] = None
            manifest["updated_at"] = round(time.time(), 3)
            _atomic_write_json(self._manifest_path(batch_id), manifest)
        self._publish(batch_id, {"type": "batch_status", "batch": manifest})
        self.notify_worker()
        return dict(manifest)

    def cancel_batch(self, batch_id: str) -> dict[str, Any]:
        with self._lock:
            manifest = self._load_manifest_locked(batch_id)
            now = round(time.time(), 3)
            items_dir = self._items_dir(batch_id)
            if items_dir.is_dir():
                for meta_path in sorted(items_dir.glob("*_meta.json")):
                    meta = _read_json(meta_path)
                    if meta is not None and meta.get("status") == "queued":
                        meta["status"] = "cancelled"
                        meta["finished_at"] = now
                        _atomic_write_json(meta_path, meta)
            manifest["status"] = "cancelled"
            manifest["finished_at"] = now
            manifest["expires_at"] = round(
                now + float(manifest.get("ttl_seconds") or self.ttl_seconds), 3
            )
            if manifest.get("reduce_status") == "pending":
                manifest["reduce_status"] = "cancelled"
            self._refresh_counts_locked(batch_id, manifest)
            _atomic_write_json(self._manifest_path(batch_id), manifest)
        self._publish(batch_id, {"type": "batch_status", "batch": manifest})
        return dict(manifest)

    def retry_failed(self, batch_id: str) -> dict[str, Any]:
        with self._lock:
            manifest = self._load_manifest_locked(batch_id)
            if manifest.get("status") == "running":
                raise BatchError(
                    "Cannot retry while batch is actively running.", status_code=409
                )
            retried = 0
            items_dir = self._items_dir(batch_id)
            if items_dir.is_dir():
                for meta_path in sorted(items_dir.glob("*_meta.json")):
                    meta = _read_json(meta_path)
                    if meta is None:
                        continue
                    if meta.get("status") in ("failed", "cancelled"):
                        item_id = str(meta.get("item_id") or "")
                        if (
                            meta.get("input_deleted")
                            or not self._item_input_path(batch_id, item_id).is_file()
                        ):
                            continue
                        meta["status"] = "queued"
                        meta["error"] = None
                        meta["started_at"] = None
                        meta["finished_at"] = None
                        _atomic_write_json(meta_path, meta)
                        retried += 1
            if manifest.get("reduce_prompt") and manifest.get("reduce_status") in (
                "failed",
                "cancelled",
            ):
                manifest["reduce_status"] = "pending"
                retried += 1
            if retried == 0:
                raise BatchError(
                    "No retryable failed/cancelled items with retained inputs found.",
                    status_code=400,
                )
            manifest["status"] = "queued"
            manifest["finished_at"] = None
            manifest["expires_at"] = None
            manifest["error"] = None
            self._refresh_counts_locked(batch_id, manifest)
            _atomic_write_json(self._manifest_path(batch_id), manifest)
        self._publish(batch_id, {"type": "batch_status", "batch": manifest})
        self.notify_worker()
        return dict(manifest)

    def delete_batch(self, batch_id: str) -> bool:
        with self._lock:
            bdir = self._batch_dir(batch_id)
            if not bdir.exists():
                raise BatchError(f"Batch '{batch_id}' not found.", status_code=404)
            manifest = _read_json(self._manifest_path(batch_id))
            if manifest is not None and manifest.get("status") == "running":
                # Mark cancelled first; worker checks before writing results
                manifest["status"] = "cancelled"
                _atomic_write_json(self._manifest_path(batch_id), manifest)
            shutil.rmtree(bdir, ignore_errors=True)
        self._publish(batch_id, {"type": "batch_deleted", "batch_id": batch_id})
        return True

    def list_batches(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        with self._lock:
            if not self.batches_dir.is_dir():
                return []
            for entry in sorted(self.batches_dir.iterdir()):
                if not entry.is_dir() or not _SAFE_BATCH_ID_RE.fullmatch(entry.name):
                    continue
                manifest = _read_json(self._manifest_path(entry.name))
                if manifest is None:
                    continue
                summary = dict(manifest)
                summary["size_bytes"] = _dir_size_bytes(entry)
                out.append(summary)
        out.sort(key=lambda b: float(b.get("created_at") or 0.0), reverse=True)
        return out

    def get_batch(
        self, batch_id: str, *, include_results: bool = True
    ) -> dict[str, Any]:
        with self._lock:
            manifest = dict(self._load_manifest_locked(batch_id))
            items = self._load_all_items_locked(
                batch_id, include_results=include_results
            )
            reduce_res = _read_json(self._reduce_result_path(batch_id))
            manifest["items"] = items
            manifest["reduce_result"] = reduce_res
            manifest["size_bytes"] = _dir_size_bytes(self._batch_dir(batch_id))
            return manifest

    def get_item_input_path(
        self, batch_id: str, item_id: str
    ) -> tuple[Path, dict[str, Any]]:
        with self._lock:
            self._load_manifest_locked(batch_id)
            meta = _read_json(self._item_meta_path(batch_id, item_id))
            if meta is None:
                raise BatchError(f"Item '{item_id}' not found.", status_code=404)
            in_path = self._item_input_path(batch_id, item_id)
            if not in_path.is_file():
                raise BatchError(
                    f"Input file for '{item_id}' is no longer retained on disk.",
                    status_code=404,
                )
            return in_path, meta

    def list_queued_items(
        self, *, batch_id: str | None = None
    ) -> list[tuple[str, str, str, dict[str, Any]]]:
        """Return (batch_id, item_id, preset, meta) for queued items in FIFO claim order."""
        with self._lock:
            if not self.batches_dir.is_dir():
                return []
            candidates: list[tuple[float, str, dict[str, Any]]] = []
            for entry in self.batches_dir.iterdir():
                if not entry.is_dir() or not _SAFE_BATCH_ID_RE.fullmatch(entry.name):
                    continue
                if batch_id is not None and entry.name != batch_id:
                    continue
                manifest = _read_json(self._manifest_path(entry.name))
                if manifest is None:
                    continue
                if manifest.get("status") in ("queued", "running"):
                    candidates.append(
                        (float(manifest.get("created_at") or 0.0), entry.name, manifest)
                    )
            candidates.sort(
                key=lambda t: (0 if t[2].get("status") == "running" else 1, t[0])
            )
            out: list[tuple[str, str, str, dict[str, Any]]] = []
            for _created, bid, manifest in candidates:
                preset = str(manifest.get("preset") or "custom")
                items = self._load_all_items_locked(bid, include_results=False)
                for meta in items:
                    if meta.get("status") == "queued":
                        out.append((bid, str(meta["item_id"]), preset, dict(meta)))
            return out

    def claim_next_work(self) -> BatchWorkUnit | None:
        """Atomically claim the next queued item (or pending reduce step) FIFO."""
        with self._lock:
            if not self.batches_dir.is_dir():
                return None
            candidates: list[tuple[float, str, dict[str, Any]]] = []
            for entry in self.batches_dir.iterdir():
                if not entry.is_dir() or not _SAFE_BATCH_ID_RE.fullmatch(entry.name):
                    continue
                manifest = _read_json(self._manifest_path(entry.name))
                if manifest is None:
                    continue
                if manifest.get("status") in ("queued", "running"):
                    candidates.append(
                        (float(manifest.get("created_at") or 0.0), entry.name, manifest)
                    )
            candidates.sort(
                key=lambda t: (0 if t[2].get("status") == "running" else 1, t[0])
            )

            now = round(time.time(), 3)
            for _created, batch_id, manifest in candidates:
                items = self._load_all_items_locked(batch_id, include_results=False)
                for meta in items:
                    if meta.get("status") == "queued":
                        item_id = str(meta["item_id"])
                        meta["status"] = "running"
                        meta["attempts"] = int(meta.get("attempts") or 0) + 1
                        meta["started_at"] = now
                        meta["error"] = None
                        _atomic_write_json(
                            self._item_meta_path(batch_id, item_id), meta
                        )
                        manifest["status"] = "running"
                        if manifest.get("started_at") is None:
                            manifest["started_at"] = now
                        self._refresh_counts_locked(batch_id, manifest)
                        _atomic_write_json(self._manifest_path(batch_id), manifest)
                        self._publish(
                            batch_id,
                            {"type": "item_started", "batch": manifest, "item": meta},
                        )
                        return BatchWorkUnit(batch_id=batch_id, item_id=item_id)

                # All items finished -> check if reduce step is pending
                if manifest.get("reduce_status") == "pending":
                    manifest["status"] = "running"
                    manifest["reduce_status"] = "running"
                    manifest["updated_at"] = now
                    _atomic_write_json(self._manifest_path(batch_id), manifest)
                    self._publish(
                        batch_id,
                        {"type": "reduce_started", "batch": manifest},
                    )
                    return BatchWorkUnit(batch_id=batch_id, item_id="__reduce__")

                # Nothing left to run -> finalize batch status
                self._finalize_batch_locked(batch_id, manifest)
            return None

    def _finalize_batch_locked(self, batch_id: str, manifest: dict[str, Any]) -> None:
        self._refresh_counts_locked(batch_id, manifest)
        counts = manifest["counts"]
        now = round(time.time(), 3)
        if counts["queued"] > 0 or counts["running"] > 0:
            return
        if manifest.get("reduce_status") in ("pending", "running"):
            return
        if manifest.get("status") in ("paused", "cancelled"):
            return
        if counts["completed"] == 0 and counts["failed"] > 0:
            manifest["status"] = "failed"
        else:
            manifest["status"] = "completed"
        manifest["finished_at"] = now
        manifest["expires_at"] = round(
            now + float(manifest.get("ttl_seconds") or self.ttl_seconds), 3
        )
        _atomic_write_json(self._manifest_path(batch_id), manifest)
        self._publish(batch_id, {"type": "batch_finished", "batch": manifest})

    def complete_item(
        self,
        batch_id: str,
        item_id: str,
        *,
        raw_text: str,
        parsed: dict[str, Any] | None = None,
        usage: dict[str, Any] | None = None,
    ) -> None:
        with self._lock:
            if not self._manifest_path(batch_id).is_file():
                return
            manifest = self._load_manifest_locked(batch_id)
            meta = _read_json(self._item_meta_path(batch_id, item_id))
            if meta is None:
                return
            now = round(time.time(), 3)
            result_obj = {
                "item_id": item_id,
                "filename": meta.get("filename"),
                "raw_text": raw_text,
                "parsed": parsed if parsed is not None else {},
                "finished_at": now,
            }
            _atomic_write_json(self._item_result_path(batch_id, item_id), result_obj)

            meta["status"] = "completed"
            meta["finished_at"] = now
            meta["usage"] = usage
            meta["error"] = None
            if manifest.get("delete_inputs_on_complete"):
                in_path = self._item_input_path(batch_id, item_id)
                in_path.unlink(missing_ok=True)
                meta["input_deleted"] = True
            _atomic_write_json(self._item_meta_path(batch_id, item_id), meta)

            self._refresh_counts_locked(batch_id, manifest)
            _atomic_write_json(self._manifest_path(batch_id), manifest)
            event_item = self._enrich_item_metadata_support_locked(
                batch_id, {**meta, "result": result_obj}
            )
            self._publish(
                batch_id,
                {
                    "type": "item_completed",
                    "batch": manifest,
                    "item": event_item,
                },
            )
            self._finalize_batch_locked(batch_id, manifest)

    def fail_item(self, batch_id: str, item_id: str, *, error: str) -> None:
        with self._lock:
            if not self._manifest_path(batch_id).is_file():
                return
            manifest = self._load_manifest_locked(batch_id)
            meta = _read_json(self._item_meta_path(batch_id, item_id))
            if meta is None:
                return
            now = round(time.time(), 3)
            meta["status"] = "failed"
            meta["finished_at"] = now
            meta["error"] = str(error)[:1000]
            _atomic_write_json(self._item_meta_path(batch_id, item_id), meta)

            self._refresh_counts_locked(batch_id, manifest)
            _atomic_write_json(self._manifest_path(batch_id), manifest)
            self._publish(
                batch_id,
                {"type": "item_failed", "batch": manifest, "item": meta},
            )
            self._finalize_batch_locked(batch_id, manifest)

    def complete_reduce(
        self,
        batch_id: str,
        *,
        raw_text: str,
        usage: dict[str, Any] | None = None,
    ) -> None:
        with self._lock:
            if not self._manifest_path(batch_id).is_file():
                return
            manifest = self._load_manifest_locked(batch_id)
            now = round(time.time(), 3)
            reduce_obj = {
                "raw_text": raw_text,
                "usage": usage,
                "finished_at": now,
                "error": None,
            }
            _atomic_write_json(self._reduce_result_path(batch_id), reduce_obj)
            manifest["reduce_status"] = "completed"
            self._publish(
                batch_id,
                {
                    "type": "reduce_completed",
                    "batch": manifest,
                    "reduce_result": reduce_obj,
                },
            )
            self._finalize_batch_locked(batch_id, manifest)

    def fail_reduce(self, batch_id: str, *, error: str) -> None:
        with self._lock:
            if not self._manifest_path(batch_id).is_file():
                return
            manifest = self._load_manifest_locked(batch_id)
            now = round(time.time(), 3)
            reduce_obj = {
                "raw_text": "",
                "usage": None,
                "finished_at": now,
                "error": str(error)[:1000],
            }
            _atomic_write_json(self._reduce_result_path(batch_id), reduce_obj)
            manifest["reduce_status"] = "failed"
            manifest["error"] = f"Reduce step failed: {error}"[:1000]
            self._publish(
                batch_id,
                {
                    "type": "reduce_failed",
                    "batch": manifest,
                    "reduce_result": reduce_obj,
                },
            )
            self._finalize_batch_locked(batch_id, manifest)

    def export_batch(self, batch_id: str, fmt: str) -> tuple[bytes, str, str]:
        """Build export bytes and return (content_bytes, media_type, filename)."""
        batch = self.get_batch(batch_id, include_results=True)
        norm_fmt = (fmt or "json").strip().lower()
        items = batch.get("items") or []
        reduce_res = batch.get("reduce_result")
        preset = str(batch.get("preset") or "custom")

        if norm_fmt == "json":
            return (
                json.dumps(batch, ensure_ascii=False, indent=2).encode("utf-8"),
                "application/json; charset=utf-8",
                f"{batch_id}.json",
            )

        if norm_fmt == "jsonl":
            lines = [json.dumps(it, ensure_ascii=False) for it in items]
            if reduce_res is not None:
                lines.append(
                    json.dumps({"type": "reduce", **reduce_res}, ensure_ascii=False)
                )
            return (
                ("\n".join(lines) + ("\n" if lines else "")).encode("utf-8"),
                "application/x-ndjson; charset=utf-8",
                f"{batch_id}.jsonl",
            )

        if norm_fmt == "csv":
            buf = io.StringIO()
            schema_fields: list[str] = list(batch.get("schema_fields") or [])
            extra_keys: list[str] = []
            for k in schema_fields:
                if k not in extra_keys:
                    extra_keys.append(k)
            for it in items:
                parsed = (it.get("result") or {}).get("parsed")
                if isinstance(parsed, dict):
                    for k in parsed.keys():
                        if k not in extra_keys:
                            extra_keys.append(k)
            if not extra_keys:
                extra_keys = ["text"]
            headers = ["item_id", "filename", "status", *extra_keys, "error"]
            writer = csv.writer(buf)
            writer.writerow(headers)

            def _safe_csv_cell(val: str) -> str:
                if not val:
                    return val
                first = val[0]
                if first in ("=", "+", "-", "@", "\t", "\r"):
                    # Keep plain signed numbers (e.g. -42.50, +3.14) unquoted for numeric columns
                    if first in ("+", "-") and re.fullmatch(
                        r"[+-]\d+(?:\.\d+)?", val.strip()
                    ):
                        return val
                    return "'" + val
                return val

            for it in items:
                res = it.get("result") or {}
                parsed = (
                    res.get("parsed") if isinstance(res.get("parsed"), dict) else {}
                )
                row = [
                    _safe_csv_cell(str(it.get("item_id", ""))),
                    _safe_csv_cell(str(it.get("filename", ""))),
                    _safe_csv_cell(str(it.get("status", ""))),
                ]
                for k in extra_keys:
                    val = parsed.get(k)
                    if val is None and k == "text":
                        val = res.get("raw_text", "")
                    if isinstance(val, list):
                        cell = "; ".join(str(v) for v in val)
                    elif isinstance(val, dict):
                        cell = json.dumps(val, ensure_ascii=False)
                    else:
                        cell = "" if val is None else str(val)
                    row.append(_safe_csv_cell(cell))
                row.append(_safe_csv_cell(str(it.get("error") or "")))
                writer.writerow(row)
            return (
                buf.getvalue().encode("utf-8"),
                "text/csv; charset=utf-8",
                f"{batch_id}.csv",
            )

        if norm_fmt in ("md", "markdown"):
            md_lines = [
                f"# {batch.get('title') or batch_id}",
                "",
                f"- **Batch ID:** `{batch_id}`",
                f"- **Preset:** `{preset}`",
                f"- **Model:** `{batch.get('model')}`",
                f"- **Status:** `{batch.get('status')}` ({batch['counts']['completed']}/{batch['counts']['total']} completed)",
                "",
            ]
            if isinstance(reduce_res, dict) and reduce_res.get("raw_text"):
                md_lines.extend(
                    [
                        "## Combined Synthesis",
                        "",
                        str(reduce_res["raw_text"]).strip(),
                        "",
                    ]
                )
            md_lines.append("## Items")
            md_lines.append("")
            for it in items:
                fname = it.get("filename") or it.get("item_id")
                md_lines.append(f"### {fname}")
                if it.get("source_url"):
                    md_lines.append(f"- **URL:** {it['source_url']}")
                if it.get("status") != "completed":
                    md_lines.append(f"- **Status:** `{it.get('status')}`")
                    if it.get("error"):
                        md_lines.append(f"- **Error:** {it['error']}")
                    md_lines.append("")
                    continue
                res = it.get("result") or {}
                parsed = (
                    res.get("parsed") if isinstance(res.get("parsed"), dict) else {}
                )
                if preset == "describe_images" and parsed:
                    if parsed.get("title"):
                        md_lines.append(f"**{parsed['title']}**")
                        md_lines.append("")
                    if parsed.get("description"):
                        md_lines.append(str(parsed["description"]))
                        md_lines.append("")
                    kws = parsed.get("keywords")
                    if isinstance(kws, list) and kws:
                        md_lines.append(
                            "**Keywords:** " + ", ".join(str(k) for k in kws)
                        )
                        md_lines.append("")
                elif parsed and preset == "extract_table":
                    for k, v in parsed.items():
                        md_lines.append(f"- **{k}:** {v}")
                    md_lines.append("")
                else:
                    md_lines.append(str(res.get("raw_text") or "").strip())
                    md_lines.append("")
            return (
                "\n".join(md_lines).encode("utf-8"),
                "text/markdown; charset=utf-8",
                f"{batch_id}.md",
            )

        if norm_fmt in ("xmp-zip", "xmp_zip", "xmp"):
            zbuf = io.BytesIO()
            with zipfile.ZipFile(zbuf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                used_names: set[str] = set()
                for it in items:
                    if it.get("status") != "completed":
                        continue
                    res = it.get("result") or {}
                    parsed = (
                        res.get("parsed") if isinstance(res.get("parsed"), dict) else {}
                    )
                    fname = str(it.get("filename") or f"{it.get('item_id')}.jpg")
                    desc_res = ImageDescriptionResult(
                        file=fname,
                        model=str(batch.get("model") or ""),
                        title=(str(parsed["title"]) if parsed.get("title") else None),
                        description=str(
                            parsed.get("description") or res.get("raw_text") or ""
                        ),
                        keywords=[
                            str(k)
                            for k in (parsed.get("keywords") or [])
                            if str(k).strip()
                        ],
                    )
                    xmp_str = format_xmp(desc_res)
                    sidecar_name = f"{fname}.xmp"
                    if sidecar_name in used_names:
                        sidecar_name = f"{it.get('item_id')}_{fname}.xmp"
                    used_names.add(sidecar_name)
                    zf.writestr(sidecar_name, xmp_str.encode("utf-8"))
            return (
                zbuf.getvalue(),
                "application/zip",
                f"{batch_id}-xmp.zip",
            )

        if norm_fmt in ("images-zip", "images_zip"):
            tmp_path, zip_name = self.export_batch_images_zip_to_file(batch_id)
            try:
                content = tmp_path.read_bytes()
            finally:
                tmp_path.unlink(missing_ok=True)
            return (
                content,
                "application/zip",
                zip_name,
            )

        if norm_fmt in ("audio-zip", "audio_zip"):
            tmp_path, zip_name = self.export_batch_audio_zip_to_file(batch_id)
            try:
                content = tmp_path.read_bytes()
            finally:
                tmp_path.unlink(missing_ok=True)
            return (
                content,
                "application/zip",
                zip_name,
            )

        raise BatchError(
            f"Unsupported export format '{fmt}'. Expected one of: json, jsonl, csv, markdown, xmp-zip, images-zip, audio-zip."
        )

    def _build_image_description_result(
        self,
        *,
        filename: str,
        model: str,
        result_obj: dict[str, Any],
    ) -> ImageDescriptionResult:
        parsed = (
            result_obj.get("parsed")
            if isinstance(result_obj.get("parsed"), dict)
            else {}
        )
        raw_text = str(result_obj.get("raw_text") or "").strip()
        title_val = str(parsed.get("title") or "").strip() or None
        desc_val = str(parsed.get("description") or "").strip()
        raw_kws = parsed.get("keywords")
        keywords: list[str] = []
        if isinstance(raw_kws, list):
            keywords = [str(k).strip() for k in raw_kws if str(k).strip()]
        elif isinstance(raw_kws, str) and raw_kws.strip():
            keywords = [k.strip() for k in re.split(r"[,;]+", raw_kws) if k.strip()]

        if not desc_val and raw_text:
            parsed_t, parsed_d, parsed_k = parse_structured_response(raw_text)
            if not title_val and parsed_t:
                title_val = parsed_t
            desc_val = parsed_d or raw_text
            if not keywords and parsed_k:
                keywords = parsed_k

        return ImageDescriptionResult(
            file=filename,
            model=model,
            title=title_val,
            description=desc_val,
            keywords=keywords,
        )

    def build_item_image_with_metadata(
        self,
        batch_id: str,
        item_id: str,
        *,
        backend: str = "auto",
        exiftool_bin: str | None = None,
    ) -> tuple[bytes, str, str, str, list[str]]:
        """Return (updated_bytes, media_type, original_filename, backend_used, written_fields)."""
        with self._lock:
            manifest = self._load_manifest_locked(batch_id)
            meta = _read_json(self._item_meta_path(batch_id, item_id))
            if meta is None:
                raise BatchError(f"Item '{item_id}' not found.", status_code=404)
            if str(meta.get("status") or "") != "completed":
                raise BatchError(
                    f"Item '{item_id}' is not completed (status='{meta.get('status')}').",
                    status_code=409,
                )
            in_path = self._item_input_path(batch_id, item_id)
            if bool(meta.get("input_deleted")) or not in_path.is_file():
                raise BatchError(
                    f"Original input file for '{item_id}' is no longer retained on disk.",
                    status_code=404,
                )
            res = _read_json(self._item_result_path(batch_id, item_id))
            if res is None:
                raise BatchError(
                    f"Description result for '{item_id}' was not found.",
                    status_code=404,
                )
            filename = str(meta.get("filename") or f"{item_id}.jpg")
            model_name = str(manifest.get("model") or "")
            raw_bytes = in_path.read_bytes()

        desc_res = self._build_image_description_result(
            filename=filename,
            model=model_name,
            result_obj=res,
        )
        if not desc_res.description.strip():
            raise BatchError(
                f"Item '{item_id}' has no description text to write into metadata.",
                status_code=400,
            )

        try:
            updated_bytes, used_backend, written_fields, media_type = (
                embed_image_metadata_bytes(
                    raw_bytes,
                    filename=filename,
                    result=desc_res,
                    backend=backend,
                    structured=True,
                    exiftool_bin=exiftool_bin,
                    isolated=True,
                )
            )
        except DescribeError as exc:
            raise BatchError(exc.message, status_code=exc.status_code) from exc

        return updated_bytes, media_type, filename, used_backend, written_fields

    def export_batch_images_zip_to_file(
        self,
        batch_id: str,
        *,
        backend: str = "auto",
        exiftool_bin: str | None = None,
    ) -> tuple[Path, str]:
        """Build a ZIP_STORED archive of original images with updated metadata on disk."""
        batch = self.get_batch(batch_id, include_results=True)
        items = batch.get("items") or []
        model_name = str(batch.get("model") or "")

        with self._export_zip_sem:
            with self._lock:
                self.cleanup()
                if _dir_size_bytes(self.batches_dir) >= self.max_bytes:
                    raise BatchError(
                        "Batch storage quota exceeded; cannot build image ZIP export.",
                        status_code=507,
                    )

            tmp_dir = self._exports_tmp_dir()
            _ensure_private_dir(tmp_dir)
            tmp_path = tmp_dir / f"{batch_id}-{uuid.uuid4().hex[:8]}-images.zip"

            included_images = 0
            report_lines: list[str] = []
            used_names: set[str] = set()

            def _unique_arcname(candidate: str) -> str:
                if candidate not in used_names:
                    used_names.add(candidate)
                    return candidate
                stem, dot, ext = candidate.rpartition(".")
                if not dot:
                    stem, ext = candidate, ""
                idx = 2
                while True:
                    alt = f"{stem}_{idx}.{ext}" if ext else f"{stem}_{idx}"
                    if alt not in used_names:
                        used_names.add(alt)
                        return alt
                    idx += 1

            try:
                with zipfile.ZipFile(tmp_path, "w", compression=zipfile.ZIP_STORED) as zf:
                    for it in items:
                        if str(it.get("status") or "") != "completed":
                            continue
                        if str(it.get("detected_kind") or "") != "image":
                            continue
                        item_id = str(it.get("item_id") or "")
                        if not _SAFE_ITEM_ID_RE.fullmatch(item_id):
                            continue
                        in_path = self._item_input_path(batch_id, item_id)
                        if bool(it.get("input_deleted")) or not in_path.is_file():
                            report_lines.append(
                                f"{it.get('filename') or item_id}: skipped (original input deleted)"
                            )
                            continue
                        res = it.get("result")
                        if not isinstance(res, dict):
                            continue
                        fname = _sanitize_filename(
                            str(it.get("filename") or ""), fallback=f"{item_id}.jpg"
                        )
                        raw_bytes = in_path.read_bytes()
                        desc_res = self._build_image_description_result(
                            filename=fname,
                            model=model_name,
                            result_obj=res,
                        )
                        if not desc_res.description.strip():
                            continue
                        arc_name = _unique_arcname(fname)
                        try:
                            updated_bytes, _used_be, _fields, _mime = (
                                embed_image_metadata_bytes(
                                    raw_bytes,
                                    filename=fname,
                                    result=desc_res,
                                    backend=backend,
                                    structured=True,
                                    exiftool_bin=exiftool_bin,
                                    isolated=True,
                                )
                            )
                            zf.writestr(arc_name, updated_bytes)
                            included_images += 1
                        except DescribeError as exc:
                            # Format does not allow lossless embedded metadata: preserve original + XMP sidecar
                            zf.writestr(arc_name, raw_bytes)
                            xmp_name = _unique_arcname(f"{arc_name}.xmp")
                            zf.writestr(xmp_name, format_xmp(desc_res).encode("utf-8"))
                            included_images += 1
                            report_lines.append(
                                f"{arc_name}: original preserved + {xmp_name} sidecar ({exc.message})"
                            )

                    if included_images == 0:
                        raise BatchError(
                            "No completed image items with retained inputs available for metadata export.",
                            status_code=400,
                        )
                    if report_lines:
                        report_body = (
                            "Files that could not have embedded metadata written directly:\n"
                            + "\n".join(report_lines)
                            + "\n"
                        )
                        zf.writestr(
                            "_metadata_report.txt",
                            report_body.encode("utf-8"),
                            compress_type=zipfile.ZIP_DEFLATED,
                        )
                _chmod_private_file(tmp_path)
            except Exception:
                tmp_path.unlink(missing_ok=True)
                raise

            return tmp_path, f"{batch_id}-images.zip"

    def export_batch_audio_zip_to_file(self, batch_id: str) -> tuple[Path, str]:
        """Build a ZIP_STORED archive of rendered audio broadcasts from a radio_program batch."""
        batch = self.get_batch(batch_id, include_results=True)
        items = batch.get("items") or []

        with self._export_zip_sem:
            with self._lock:
                self.cleanup()
                if _dir_size_bytes(self.batches_dir) >= self.max_bytes:
                    raise BatchError(
                        "Batch storage quota exceeded; cannot build audio ZIP export.",
                        status_code=507,
                    )

            tmp_dir = self._exports_tmp_dir()
            _ensure_private_dir(tmp_dir)
            tmp_path = tmp_dir / f"{batch_id}-{uuid.uuid4().hex[:8]}-audio.zip"

            included_audio = 0
            used_names: set[str] = set()

            def _unique_arcname(candidate: str) -> str:
                if candidate not in used_names:
                    used_names.add(candidate)
                    return candidate
                stem, dot, ext = candidate.rpartition(".")
                if not dot:
                    stem, ext = candidate, ""
                idx = 2
                while True:
                    alt = f"{stem}_{idx}.{ext}" if ext else f"{stem}_{idx}"
                    if alt not in used_names:
                        used_names.add(alt)
                        return alt
                    idx += 1

            try:
                with zipfile.ZipFile(tmp_path, "w", compression=zipfile.ZIP_STORED) as zf:
                    for it in items:
                        if str(it.get("status") or "") != "completed":
                            continue
                        item_id = str(it.get("item_id") or "")
                        if not _SAFE_ITEM_ID_RE.fullmatch(item_id):
                            continue
                        try:
                            audio_path, _mtype, dl_name = self.get_item_audio_path(
                                batch_id, item_id
                            )
                        except BatchError:
                            continue
                        arc_name = _unique_arcname(dl_name)
                        zf.write(audio_path, arcname=arc_name)
                        included_audio += 1

                    if included_audio == 0:
                        raise BatchError(
                            "No completed audio items available for audio ZIP export.",
                            status_code=400,
                        )
                _chmod_private_file(tmp_path)
            except Exception:
                tmp_path.unlink(missing_ok=True)
                raise

            return tmp_path, f"{batch_id}-audio.zip"

    def cleanup(self, *, now: float | None = None) -> dict[str, int]:
        """Reap expired uploads, expired paused/terminal batches, orphan dirs/exports, and enforce disk quota."""
        ref_now = time.time() if now is None else float(now)
        expired_uploads = 0
        expired_batches = 0
        orphans_removed = 0
        quota_evicted = 0

        with self._lock:
            if not self.batches_dir.is_dir():
                return {
                    "expired_uploads": 0,
                    "expired_batches": 0,
                    "orphans_removed": 0,
                    "quota_evicted": 0,
                }

            surviving: list[tuple[str, dict[str, Any], int]] = []
            for entry in sorted(self.batches_dir.iterdir()):
                if entry.name == ".exports_tmp" and entry.is_dir():
                    export_ttl = min(3600.0, self.upload_ttl_seconds)
                    for tmp_entry in sorted(entry.iterdir()):
                        try:
                            age = ref_now - tmp_entry.stat().st_mtime
                            if age >= export_ttl:
                                if tmp_entry.is_dir():
                                    shutil.rmtree(tmp_entry, ignore_errors=True)
                                else:
                                    tmp_entry.unlink(missing_ok=True)
                                orphans_removed += 1
                        except OSError:
                            pass
                    continue

                # Remove stray temp files or unrecognized orphan directories
                if entry.name.endswith(".tmp") or (
                    not _SAFE_BATCH_ID_RE.fullmatch(entry.name)
                ):
                    try:
                        if entry.is_dir():
                            shutil.rmtree(entry, ignore_errors=True)
                        else:
                            entry.unlink(missing_ok=True)
                        orphans_removed += 1
                    except OSError:
                        pass
                    continue

                if not entry.is_dir():
                    continue

                manifest = _read_json(self._manifest_path(entry.name))
                if manifest is None:
                    # Directory without valid manifest -> orphan (create_batch writes
                    # manifest.json atomically before releasing self._lock)
                    shutil.rmtree(entry, ignore_errors=True)
                    orphans_removed += 1
                    continue

                status = str(manifest.get("status") or "")
                expires_at = manifest.get("expires_at")
                updated_at = float(
                    manifest.get("updated_at") or manifest.get("created_at") or 0.0
                )
                finished_at = float(manifest.get("finished_at") or updated_at)
                ttl_sec = float(manifest.get("ttl_seconds") or self.ttl_seconds)

                if status == "uploading":
                    deadline = (
                        float(expires_at)
                        if expires_at is not None
                        else updated_at + self.upload_ttl_seconds
                    )
                    if ref_now >= deadline:
                        shutil.rmtree(entry, ignore_errors=True)
                        expired_uploads += 1
                        continue
                elif status in TERMINAL_BATCH_STATUSES or status == "paused":
                    base_ts = finished_at if status in TERMINAL_BATCH_STATUSES else updated_at
                    deadline = (
                        float(expires_at)
                        if expires_at is not None
                        else base_ts + ttl_sec
                    )
                    if ref_now >= deadline:
                        shutil.rmtree(entry, ignore_errors=True)
                        expired_batches += 1
                        continue

                surviving.append((entry.name, manifest, _dir_size_bytes(entry)))

            # Enforce global disk quota by evicting oldest terminal (then paused) batches first
            total_bytes = sum(sz for _, _, sz in surviving)
            if total_bytes > self.max_bytes:
                evictable = [
                    (
                        0 if str(m.get("status") or "") in TERMINAL_BATCH_STATUSES else 1,
                        float(m.get("finished_at") or m.get("updated_at") or 0.0),
                        bid,
                        sz,
                    )
                    for bid, m, sz in surviving
                    if str(m.get("status") or "") in TERMINAL_BATCH_STATUSES
                    or str(m.get("status") or "") == "paused"
                ]
                evictable.sort(key=lambda t: (t[0], t[1]))
                for _prio, _ts, bid, sz in evictable:
                    if total_bytes <= self.max_bytes:
                        break
                    shutil.rmtree(self._batch_dir(bid), ignore_errors=True)
                    total_bytes -= sz
                    quota_evicted += 1

        if any((expired_uploads, expired_batches, orphans_removed, quota_evicted)):
            logger.info(
                "Batch cleanup: expired_uploads=%d expired_batches=%d orphans=%d quota_evicted=%d",
                expired_uploads,
                expired_batches,
                orphans_removed,
                quota_evicted,
            )
        return {
            "expired_uploads": expired_uploads,
            "expired_batches": expired_batches,
            "orphans_removed": orphans_removed,
            "quota_evicted": quota_evicted,
        }

    def stats_summary(self) -> dict[str, Any]:
        with self._lock:
            batches = self.list_batches()
            active = sum(1 for b in batches if b.get("status") in ("queued", "running"))
            queued_items = sum(
                int((b.get("counts") or {}).get("queued") or 0)
                for b in batches
                if b.get("status") in ("queued", "running")
            )
            total_bytes = sum(int(b.get("size_bytes") or 0) for b in batches)
            return {
                "dir": str(self.batches_dir),
                "batches": len(batches),
                "active_batches": active,
                "queued_items": queued_items,
                "size_bytes": total_bytes,
                "max_bytes": self.max_bytes,
                "ttl_hours": round(self.ttl_seconds / 3600.0, 2),
                "upload_ttl_hours": round(self.upload_ttl_seconds / 3600.0, 2),
            }
