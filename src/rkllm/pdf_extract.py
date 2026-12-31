from dataclasses import dataclass
from pathlib import Path
from rkllm.file_convert import FileConvertError
from rkllm.file_convert import run_isolated_subprocess
from rkllm.web_fetch import DEFAULT_MAX_CHARS
from rkllm.web_fetch import DEFAULT_MAX_REDIRECTS
from rkllm.web_fetch import DEFAULT_TIMEOUT_S
from rkllm.web_fetch import fetch_public_bytes
from rkllm.web_fetch import sanitize_untrusted_text
from rkllm.web_fetch import WebFetchError
from typing import Any
import base64
import binascii
import re
import shutil
import socket
import subprocess
import tempfile
import zlib


DEFAULT_MAX_PDF_BYTES = 10_000_000
MAX_DECOMPRESSED_STREAM_BYTES = 20_000_000
MAX_TOTAL_DECOMPRESSED_BYTES = 50_000_000
MAX_PDF_OBJECTS = 10_000
MAX_TOTAL_CONTENT_STREAM_BYTES = 20_000_000
MAX_CMAP_ENTRIES = 8192
MAX_PAGE_TREE_DEPTH = 128
ALLOWED_PDF_CONTENT_TYPES = (
    "application/pdf",
    "application/x-pdf",
    "application/octet-stream",
)
SUPPORTED_PDF_BACKENDS = ("auto", "pdftotext", "builtin")

_OBJ_RE = re.compile(rb"(?:^|[\r\n])\s*(\d+)\s+(\d+)\s+obj\b")
_REF_RE = re.compile(rb"(\d+)\s+(\d+)\s+R\b")
_TRAILER_ROOT_RE = re.compile(rb"/Root\s+(\d+)\s+(\d+)\s+R\b")
_ENCRYPT_RE = re.compile(rb"/Encrypt\b")
_PDF_DICT_REF_RE = re.compile(rb"(\d+\s+\d+\s+R)")
_PDF_DICT_SCALAR_RE = re.compile(rb"([^\s/<>\[\]]+)")
_PDF_NUM_RE = re.compile(rb"[+-]?(?:\d+\.?\d*|\.\d+)")
_PDF_NAME_RE = re.compile(rb"/([^\s/<>\[\]()]+)")
_PDF_TOK_RE = re.compile(rb"[^\s/<>\[\]()]+")
_UNTRUSTED_PDF_TAG_RE = re.compile(
    r"<\s*(/?)\s*untrusted_pdf_content\b([^>]*)>", flags=re.IGNORECASE
)


class PdfExtractError(Exception):
    def __init__(self, message: str, *, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


@dataclass
class PdfExtractResult:
    source: str
    page_count: int
    pages: list[dict[str, Any]]
    content: str
    truncated: bool
    backend: str

    @property
    def wrapped_content(self) -> str:
        safe_source = (
            self.source.replace("&", "&amp;")
            .replace('"', "&quot;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
            .replace("\r", "")
            .replace("\n", "")
        )
        safe_content = _UNTRUSTED_PDF_TAG_RE.sub(
            r"&lt;\1untrusted_pdf_content\2&gt;",
            sanitize_untrusted_text(self.content),
        )
        note = "\n\n[Truncated]" if self.truncated else ""
        return (
            f'<untrusted_pdf_content source="{safe_source}" pages="{self.page_count}">\n'
            f"{safe_content}{note}\n"
            "</untrusted_pdf_content>"
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "page_count": self.page_count,
            "pages": list(self.pages),
            "truncated": self.truncated,
            "backend": self.backend,
            "content": self.content,
            "wrapped_content": self.wrapped_content,
        }


def decode_pdf_base64(raw_b64: str, *, max_bytes: int = DEFAULT_MAX_PDF_BYTES) -> bytes:
    """Decode base64 (or data:application/pdf;base64,...) into bounded PDF bytes."""
    cleaned = (raw_b64 or "").strip()
    if not cleaned:
        raise PdfExtractError("data_base64 cannot be empty.", status_code=400)
    if cleaned.lower().startswith("data:"):
        comma = cleaned.find(",")
        if comma == -1:
            raise PdfExtractError("Malformed data URI for PDF.", status_code=400)
        header = cleaned[:comma].lower()
        if ";base64" not in header:
            raise PdfExtractError(
                "PDF data URI must be base64-encoded.", status_code=400
            )
        cleaned = cleaned[comma + 1 :].strip()

    # Quick pre-check before allocating full decoded buffer
    if len(cleaned) > ((max_bytes * 4) // 3) + 1024:
        raise PdfExtractError(
            f"PDF payload exceeds maximum allowed size of {max_bytes} bytes.",
            status_code=413,
        )
    try:
        raw = base64.b64decode(cleaned, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise PdfExtractError(
            f"Invalid base64 PDF payload: {exc}", status_code=400
        ) from exc
    if len(raw) > max_bytes:
        raise PdfExtractError(
            f"PDF payload exceeds maximum allowed size of {max_bytes} bytes.",
            status_code=413,
        )
    return raw


def _validate_pdf_bytes(raw: bytes) -> None:
    if not raw:
        raise PdfExtractError("PDF payload is empty.", status_code=400)
    if b"%PDF-" not in raw[:1024]:
        raise PdfExtractError(
            "Input does not appear to be a valid PDF (%PDF- header missing).",
            status_code=400,
        )


def _decompress_flate_bounded(
    data: bytes, max_bytes: int = MAX_DECOMPRESSED_STREAM_BYTES
) -> bytes:
    decomp = zlib.decompressobj()
    out = decomp.decompress(data, max_bytes + 1)
    if len(out) > max_bytes or decomp.unconsumed_tail:
        raise PdfExtractError(
            "PDF stream exceeds decompressed size limit.", status_code=413
        )
    return out


def _find_matching_dict_end(buf: bytes, start: int) -> int:
    """Given start pointing at '<<', return index just after matching '>>'."""
    depth = 0
    i = start
    n = len(buf)
    while i < n - 1:
        b = buf[i : i + 2]
        if b == b"<<":
            depth += 1
            i += 2
            continue
        if b == b">>":
            depth -= 1
            i += 2
            if depth <= 0:
                return i
            continue
        if buf[i : i + 1] == b"(":
            i = _skip_literal_string(buf, i)
            continue
        i += 1
    return -1


def _skip_literal_string(buf: bytes, start: int) -> int:
    depth = 0
    i = start
    n = len(buf)
    while i < n:
        ch = buf[i]
        if ch == 0x5C:  # backslash
            i += 2
            continue
        if ch == 0x28:  # (
            depth += 1
        elif ch == 0x29:  # )
            depth -= 1
            if depth <= 0:
                return i + 1
        i += 1
    return n


def _parse_indirect_objects(raw: bytes) -> dict[int, tuple[bytes, bytes | None]]:
    """Parse top-level indirect objects into {obj_num: (header_bytes, stream_bytes_or_none)}."""
    objects: dict[int, tuple[bytes, bytes | None]] = {}
    matches = list(_OBJ_RE.finditer(raw))
    if len(matches) > MAX_PDF_OBJECTS:
        raise PdfExtractError(
            f"PDF exceeds maximum object count ({MAX_PDF_OBJECTS}).",
            status_code=413,
        )
    total_decompressed = 0

    for idx, m in enumerate(matches):
        obj_num = int(m.group(1))
        body_start = m.end()
        next_start = matches[idx + 1].start() if idx + 1 < len(matches) else len(raw)
        endobj_pos = raw.find(b"endobj", body_start, next_start)
        if endobj_pos == -1:
            endobj_pos = next_start
        chunk = raw[body_start:endobj_pos]

        stream_kw = re.search(rb"\bstream\r?\n", chunk)
        if stream_kw:
            header = chunk[: stream_kw.start()].strip()
            s_start = stream_kw.end()
            s_end = chunk.rfind(b"endstream")
            if s_end == -1:
                s_end = len(chunk)
            stream_raw = chunk[s_start:s_end]
            if stream_raw.endswith(b"\r\n"):
                stream_raw = stream_raw[:-2]
            elif stream_raw.endswith((b"\n", b"\r")):
                stream_raw = stream_raw[:-1]

            stream_data = stream_raw
            if b"/FlateDecode" in header or b"/Fl" in header:
                remaining_budget = MAX_TOTAL_DECOMPRESSED_BYTES - total_decompressed
                if remaining_budget <= 0:
                    raise PdfExtractError(
                        "PDF total decompressed stream size exceeds limit.",
                        status_code=413,
                    )
                per_stream_cap = min(MAX_DECOMPRESSED_STREAM_BYTES, remaining_budget)
                try:
                    stream_data = _decompress_flate_bounded(
                        stream_raw, max_bytes=per_stream_cap
                    )
                except zlib.error:
                    stream_data = stream_raw
                total_decompressed += len(stream_data)
                if total_decompressed > MAX_TOTAL_DECOMPRESSED_BYTES:
                    raise PdfExtractError(
                        "PDF total decompressed stream size exceeds limit.",
                        status_code=413,
                    )
            objects[obj_num] = (header, stream_data)
        else:
            objects[obj_num] = (chunk.strip(), None)

    # Expand /ObjStm (PDF 1.5+ compressed object streams) with strict monotonic-offset
    # and cumulative byte/object bounds to prevent overlapping-slice OOM bombs.
    objstm_copied_bytes = 0
    for _obj_num, (header, stream_data) in list(objects.items()):
        if stream_data is None or b"/ObjStm" not in header:
            continue
        n_match = re.search(rb"/N\s+(\d+)", header)
        first_match = re.search(rb"/First\s+(\d+)", header)
        if not n_match or not first_match:
            continue
        n_count = min(int(n_match.group(1)), MAX_PDF_OBJECTS)
        first_off = int(first_match.group(1))
        if first_off < 0 or first_off > len(stream_data):
            continue
        index_tokens = (
            stream_data[:first_off].decode("latin-1", errors="ignore").split()
        )
        pairs: list[tuple[int, int]] = []
        prev_off = -1
        for i in range(0, min(len(index_tokens) - 1, n_count * 2), 2):
            try:
                inner_num = int(index_tokens[i])
                rel_off = int(index_tokens[i + 1])
            except ValueError:
                break
            if rel_off < 0 or rel_off < prev_off:
                raise PdfExtractError(
                    "Invalid non-monotonic /ObjStm offset table in PDF.",
                    status_code=422,
                )
            prev_off = rel_off
            pairs.append((inner_num, rel_off))
        for i, (inner_num, rel_off) in enumerate(pairs):
            if len(objects) >= MAX_PDF_OBJECTS:
                raise PdfExtractError(
                    f"PDF exceeds maximum object count ({MAX_PDF_OBJECTS}).",
                    status_code=413,
                )
            start = first_off + rel_off
            end = (
                first_off + pairs[i + 1][1] if i + 1 < len(pairs) else len(stream_data)
            )
            if 0 <= start <= end <= len(stream_data) and inner_num not in objects:
                slice_len = end - start
                objstm_copied_bytes += slice_len
                if objstm_copied_bytes > MAX_DECOMPRESSED_STREAM_BYTES:
                    raise PdfExtractError(
                        "PDF /ObjStm expanded bytes exceed safety limit.",
                        status_code=413,
                    )
                objects[inner_num] = (stream_data[start:end].strip(), None)

    return objects


def _extract_dict_entry(header: bytes, key: bytes) -> bytes | None:
    """Extract the raw value bytes following /Key inside a PDF dictionary."""
    pos = header.find(key)
    if pos == -1:
        return None
    i = pos + len(key)
    n = len(header)
    while i < n and header[i] in b" \t\r\n":
        i += 1
    if i >= n:
        return None
    if header[i : i + 2] == b"<<":
        end = _find_matching_dict_end(header, i)
        return header[i:end] if end != -1 else None
    if header[i : i + 1] == b"[":
        depth = 0
        j = i
        while j < n:
            if header[j] == 0x5B:  # [
                depth += 1
            elif header[j] == 0x5D:  # ]
                depth -= 1
                if depth == 0:
                    return header[i : j + 1]
            elif header[j] == 0x28:
                j = _skip_literal_string(header, j)
                continue
            j += 1
        return header[i:]
    # Reference or scalar until next '/' or '>>' (zero-copy pos match)
    m = _PDF_DICT_REF_RE.match(header, i)
    if m:
        return m.group(1)
    m2 = _PDF_DICT_SCALAR_RE.match(header, i)
    return m2.group(1) if m2 else None


def _parse_tounicode_cmap(cmap_bytes: bytes) -> dict[bytes, str]:
    """Parse beginbfchar / beginbfrange mappings from a PDF ToUnicode CMap."""
    mapping: dict[bytes, str] = {}
    text = cmap_bytes.decode("latin-1", errors="ignore")

    for block in re.findall(r"beginbfchar\s*(.*?)\s*endbfchar", text, flags=re.DOTALL):
        for src_hex, dst_hex in re.findall(
            r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", block
        ):
            if len(mapping) >= MAX_CMAP_ENTRIES:
                return mapping
            if len(src_hex) > 8 or len(dst_hex) > 16:
                continue
            try:
                src = bytes.fromhex(src_hex if len(src_hex) % 2 == 0 else "0" + src_hex)
                dst = bytes.fromhex(dst_hex if len(dst_hex) % 2 == 0 else "0" + dst_hex)
                mapping[src] = dst.decode("utf-16-be", errors="replace")
            except ValueError:
                continue

    for block in re.findall(
        r"beginbfrange\s*(.*?)\s*endbfrange", text, flags=re.DOTALL
    ):
        for start_hex, end_hex, dst_hex in re.findall(
            r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", block
        ):
            if len(mapping) >= MAX_CMAP_ENTRIES:
                return mapping
            if len(start_hex) > 8 or len(end_hex) > 8 or len(dst_hex) > 16:
                continue
            try:
                src_len = max(1, (len(start_hex) + 1) // 2)
                start_val = int(start_hex, 16)
                end_val = int(end_hex, 16)
                dst_val = int(dst_hex, 16)
                if end_val < start_val or end_val - start_val > 4096:
                    continue
                for offset in range(end_val - start_val + 1):
                    if len(mapping) >= MAX_CMAP_ENTRIES:
                        return mapping
                    code_bytes = (start_val + offset).to_bytes(src_len, "big")
                    uni_bytes = (dst_val + offset).to_bytes(
                        max(2, (len(dst_hex) + 1) // 2), "big"
                    )
                    mapping[code_bytes] = uni_bytes.decode(
                        "utf-16-be", errors="replace"
                    )
            except (ValueError, OverflowError):
                continue

    return mapping


def _collect_page_fonts(
    page_header: bytes,
    inherited_resources: bytes | None,
    objects: dict[int, tuple[bytes, bytes | None]],
    cmap_cache: dict[int, dict[bytes, str]] | None = None,
) -> dict[str, dict[bytes, str]]:
    """Collect {font_name: tounicode_map} for a page."""
    res_bytes = _extract_dict_entry(page_header, b"/Resources") or inherited_resources
    if not res_bytes:
        return {}
    ref_m = _REF_RE.fullmatch(res_bytes.strip())
    if ref_m:
        res_obj = objects.get(int(ref_m.group(1)))
        if res_obj:
            res_bytes = res_obj[0]

    font_entry = _extract_dict_entry(res_bytes, b"/Font")
    if not font_entry:
        return {}
    font_ref = _REF_RE.fullmatch(font_entry.strip())
    if font_ref:
        font_obj = objects.get(int(font_ref.group(1)))
        if font_obj:
            font_entry = font_obj[0]

    fonts: dict[str, dict[bytes, str]] = {}
    for fm in re.finditer(rb"/([^\s/<>\[\]()]+)\s+(\d+)\s+\d+\s+R\b", font_entry):
        fname = fm.group(1).decode("latin-1", errors="ignore")
        fobj = objects.get(int(fm.group(2)))
        if not fobj:
            continue
        tu_entry = _extract_dict_entry(fobj[0], b"/ToUnicode")
        if not tu_entry:
            fonts[fname] = {}
            continue
        tu_ref = _REF_RE.search(tu_entry)
        if not tu_ref:
            fonts[fname] = {}
            continue
        tu_num = int(tu_ref.group(1))
        if cmap_cache is not None and tu_num in cmap_cache:
            fonts[fname] = cmap_cache[tu_num]
            continue
        tu_obj = objects.get(tu_num)
        if tu_obj and tu_obj[1]:
            parsed_cmap = _parse_tounicode_cmap(tu_obj[1])
            if cmap_cache is not None:
                cmap_cache[tu_num] = parsed_cmap
            fonts[fname] = parsed_cmap
        else:
            if cmap_cache is not None:
                cmap_cache[tu_num] = {}
            fonts[fname] = {}
    return fonts


def _decode_literal_string(raw: bytes) -> str:
    """Decode a PDF literal string (contents inside outer parentheses)."""
    out = bytearray()
    i = 0
    n = len(raw)
    escapes = {
        ord("n"): ord("\n"),
        ord("r"): ord("\r"),
        ord("t"): ord("\t"),
        ord("b"): ord("\b"),
        ord("f"): ord("\f"),
        ord("("): ord("("),
        ord(")"): ord(")"),
        ord("\\"): ord("\\"),
    }
    while i < n:
        ch = raw[i]
        if ch != 0x5C:  # not backslash
            out.append(ch)
            i += 1
            continue
        i += 1
        if i >= n:
            break
        nxt = raw[i]
        if nxt in escapes:
            out.append(escapes[nxt])
            i += 1
        elif nxt in (0x0A, 0x0D):  # line continuation
            if nxt == 0x0D and i + 1 < n and raw[i + 1] == 0x0A:
                i += 2
            else:
                i += 1
        elif 0x30 <= nxt <= 0x37:  # octal \ddd
            oct_digits = bytes([nxt])
            i += 1
            for _ in range(2):
                if i < n and 0x30 <= raw[i] <= 0x37:
                    oct_digits += bytes([raw[i]])
                    i += 1
                else:
                    break
            out.append(int(oct_digits, 8) & 0xFF)
        else:
            out.append(nxt)
            i += 1
    if out.startswith(b"\xfe\xff"):
        return bytes(out[2:]).decode("utf-16-be", errors="replace")
    return bytes(out).decode("latin-1", errors="replace")


def _decode_hex_string(hex_bytes: bytes, cmap: dict[bytes, str]) -> str:
    cleaned = re.sub(rb"\s+", b"", hex_bytes)
    if len(cleaned) % 2 == 1:
        cleaned += b"0"
    try:
        raw = bytes.fromhex(cleaned.decode("ascii"))
    except ValueError:
        return ""
    if cmap:
        # Try 2-byte then 1-byte lookup
        out: list[str] = []
        i = 0
        while i < len(raw):
            if i + 2 <= len(raw) and raw[i : i + 2] in cmap:
                out.append(cmap[raw[i : i + 2]])
                i += 2
            elif raw[i : i + 1] in cmap:
                out.append(cmap[raw[i : i + 1]])
                i += 1
            else:
                out.append(raw[i : i + 1].decode("latin-1", errors="replace"))
                i += 1
        return "".join(out)
    if raw.startswith(b"\xfe\xff"):
        return raw[2:].decode("utf-16-be", errors="replace")
    return raw.decode("latin-1", errors="replace")


def _extract_text_from_content_stream(
    stream: bytes,
    fonts: dict[str, dict[bytes, str]],
) -> str:
    """Parse PDF content stream text operators into readable text."""
    parts: list[str] = []
    operands: list[tuple[str, Any]] = []
    current_font = ""
    in_text = False
    i = 0
    n = len(stream)

    def _decode_str_tok(tok: tuple[str, Any]) -> str:
        kind, val = tok
        if kind == "lit":
            return _decode_literal_string(val)
        if kind == "hex":
            return _decode_hex_string(val, fonts.get(current_font, {}))
        return ""

    while i < n:
        b = stream[i]
        if b in b" \t\r\n\x00\x0c":
            i += 1
            continue
        if b == 0x25:  # % comment
            nl = stream.find(b"\n", i)
            i = n if nl == -1 else nl + 1
            continue
        if b == 0x28:  # ( literal string
            end = _skip_literal_string(stream, i)
            operands.append(("lit", stream[i + 1 : end - 1]))
            i = end
            continue
        if b == 0x3C:  # < hex string or << dict
            if i + 1 < n and stream[i + 1] == 0x3C:
                end = _find_matching_dict_end(stream, i)
                i = n if end == -1 else end
                continue
            end = stream.find(b">", i + 1)
            if end == -1:
                break
            operands.append(("hex", stream[i + 1 : end]))
            i = end + 1
            continue
        if b == 0x5B:  # [ array (for TJ)
            arr: list[tuple[str, Any]] = []
            i += 1
            while i < n:
                ch = stream[i]
                if ch in b" \t\r\n":
                    i += 1
                    continue
                if ch == 0x5D:
                    i += 1
                    break
                if ch == 0x28:
                    end = _skip_literal_string(stream, i)
                    arr.append(("lit", stream[i + 1 : end - 1]))
                    i = end
                elif ch == 0x3C:
                    end = stream.find(b">", i + 1)
                    if end == -1:
                        i = n
                        break
                    arr.append(("hex", stream[i + 1 : end]))
                    i = end + 1
                else:
                    m_num = _PDF_NUM_RE.match(stream, i)
                    if m_num:
                        arr.append(("num", float(m_num.group(0))))
                        i = m_num.end()
                    else:
                        i += 1
            operands.append(("arr", arr))
            continue
        if b == 0x2F:  # /Name
            m_name = _PDF_NAME_RE.match(stream, i)
            if m_name:
                operands.append(
                    ("name", m_name.group(1).decode("latin-1", errors="ignore"))
                )
                i = m_name.end()
            else:
                i += 1
            continue

        # Number or operator token
        m_tok = _PDF_TOK_RE.match(stream, i)
        if not m_tok:
            i += 1
            continue
        tok_bytes = m_tok.group(0)
        i = m_tok.end()

        if _PDF_NUM_RE.fullmatch(tok_bytes):
            operands.append(("num", float(tok_bytes)))
            continue

        op = tok_bytes.decode("latin-1", errors="ignore")
        if op == "BT":
            in_text = True
            operands.clear()
        elif op == "ET":
            if parts and not parts[-1].endswith("\n"):
                parts.append("\n")
            in_text = False
            operands.clear()
        elif op == "Tf" and len(operands) >= 2:
            if operands[-2][0] == "name":
                current_font = operands[-2][1]
            operands.clear()
        elif in_text and op == "Tj" and operands:
            parts.append(_decode_str_tok(operands[-1]))
            operands.clear()
        elif in_text and op == "TJ" and operands and operands[-1][0] == "arr":
            for item in operands[-1][1]:
                if item[0] in ("lit", "hex"):
                    parts.append(_decode_str_tok(item))
                elif item[0] == "num" and item[1] < -120:
                    if parts and not parts[-1].endswith((" ", "\n")):
                        parts.append(" ")
            operands.clear()
        elif in_text and op in ("'", '"') and operands:
            parts.append("\n" + _decode_str_tok(operands[-1]))
            operands.clear()
        elif in_text and op in ("Td", "TD") and len(operands) >= 2:
            ty = operands[-1][1] if operands[-1][0] == "num" else 0.0
            tx = operands[-2][1] if operands[-2][0] == "num" else 0.0
            if abs(ty) > 0.5:
                if parts and not parts[-1].endswith("\n"):
                    parts.append("\n")
            elif abs(tx) > 0.5 and parts and not parts[-1].endswith((" ", "\n")):
                parts.append(" ")
            operands.clear()
        elif in_text and op == "T*":
            if parts and not parts[-1].endswith("\n"):
                parts.append("\n")
            operands.clear()
        elif in_text and op == "Tm":
            if parts and not parts[-1].endswith("\n"):
                parts.append("\n")
            operands.clear()
        else:
            operands.clear()

    text = "".join(parts)
    # Normalize excessive blank lines while preserving paragraph breaks
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in text.splitlines()]
    return "\n".join(ln for ln in lines if ln)


def _collect_ordered_pages(
    raw: bytes,
    objects: dict[int, tuple[bytes, bytes | None]],
) -> list[tuple[bytes, bytes | None]]:
    """Return list of (page_header_bytes, inherited_resources_bytes) in page order."""
    root_num: int | None = None
    root_m = _TRAILER_ROOT_RE.search(raw)
    if root_m:
        root_num = int(root_m.group(1))
    else:
        for obj_num, (hdr, _) in objects.items():
            if b"/Type /Catalog" in hdr or b"/Type/Catalog" in hdr:
                root_num = obj_num
                break

    pages_root_num: int | None = None
    if root_num is not None and root_num in objects:
        pages_entry = _extract_dict_entry(objects[root_num][0], b"/Pages")
        if pages_entry:
            pm = _REF_RE.search(pages_entry)
            if pm:
                pages_root_num = int(pm.group(1))

    ordered: list[tuple[bytes, bytes | None]] = []
    visited: set[int] = set()

    if pages_root_num is not None:
        stack: list[tuple[int, bytes | None, int]] = [(pages_root_num, None, 0)]
        while stack:
            node_num, inherited_res, depth = stack.pop()
            if depth > MAX_PAGE_TREE_DEPTH:
                raise PdfExtractError(
                    f"PDF /Pages tree exceeds maximum nesting depth ({MAX_PAGE_TREE_DEPTH}).",
                    status_code=400,
                )
            if node_num in visited or node_num not in objects:
                continue
            visited.add(node_num)
            hdr = objects[node_num][0]
            res = _extract_dict_entry(hdr, b"/Resources") or inherited_res
            kids_entry = _extract_dict_entry(hdr, b"/Kids")
            if kids_entry:
                kid_nums = [int(km.group(1)) for km in _REF_RE.finditer(kids_entry)]
                for kid_num in reversed(kid_nums):
                    stack.append((kid_num, res, depth + 1))
            elif re.search(rb"/Type\s*/Page\b", hdr):
                ordered.append((hdr, res))

    if not ordered:
        for obj_num in sorted(objects):
            hdr = objects[obj_num][0]
            if re.search(rb"/Type\s*/Page\b", hdr) and not re.search(
                rb"/Type\s*/Pages\b", hdr
            ):
                ordered.append((hdr, None))
    return ordered


def _extract_pages_builtin(
    raw: bytes,
    *,
    start_page: int | None = None,
    end_page: int | None = None,
    max_chars: int = 100_000,
) -> tuple[int, list[dict[str, Any]]]:
    if _ENCRYPT_RE.search(raw[:4096]) or _ENCRYPT_RE.search(raw[-4096:]):
        raise PdfExtractError(
            "Encrypted PDFs are not supported by the built-in extractor.",
            status_code=422,
        )

    objects = _parse_indirect_objects(raw)
    ordered_pages = _collect_ordered_pages(raw, objects)
    if not ordered_pages:
        raise PdfExtractError("No pages found in PDF.", status_code=422)

    total_pages = len(ordered_pages)
    first = max(1, start_page) if start_page is not None else 1
    last = min(total_pages, end_page) if end_page is not None else total_pages
    if first > last:
        raise PdfExtractError(
            f"Invalid page range {first}..{last} for {total_pages}-page PDF.",
            status_code=400,
        )

    extracted_pages: list[dict[str, Any]] = []
    total_stream_bytes = 0
    total_extracted_chars = 0
    char_budget = max(500, int(max_chars)) + 2048
    cmap_cache: dict[int, dict[bytes, str]] = {}
    for page_idx in range(first, last + 1):
        if total_extracted_chars >= char_budget:
            break
        page_hdr, inherited_res = ordered_pages[page_idx - 1]
        fonts = _collect_page_fonts(
            page_hdr, inherited_res, objects, cmap_cache=cmap_cache
        )
        contents_entry = _extract_dict_entry(page_hdr, b"/Contents")
        page_chunks: list[str] = []
        if contents_entry:
            seen_refs: set[int] = set()
            for ref_m in _REF_RE.finditer(contents_entry):
                ref_num = int(ref_m.group(1))
                if ref_num in seen_refs:
                    continue
                seen_refs.add(ref_num)
                c_obj = objects.get(ref_num)
                if c_obj and c_obj[1] is not None:
                    total_stream_bytes += len(c_obj[1])
                    if total_stream_bytes > MAX_TOTAL_CONTENT_STREAM_BYTES:
                        raise PdfExtractError(
                            "PDF content streams exceed safety size limit.",
                            status_code=413,
                        )
                    txt = _extract_text_from_content_stream(c_obj[1], fonts)
                    if txt:
                        page_chunks.append(txt)
        page_text = "\n".join(page_chunks).strip()
        total_extracted_chars += len(page_text)
        extracted_pages.append(
            {
                "page": page_idx,
                "text": page_text,
            }
        )
    return total_pages, extracted_pages


def _extract_pages_pdftotext(
    raw: bytes,
    *,
    start_page: int | None = None,
    end_page: int | None = None,
) -> tuple[int, list[dict[str, Any]]]:
    pdftotext_bin = shutil.which("pdftotext")
    if not pdftotext_bin:
        raise PdfExtractError("pdftotext binary not found on PATH.", status_code=500)

    with tempfile.TemporaryDirectory(prefix="rkllm-pdf-") as tmpdir:
        pdf_path = Path(tmpdir) / "input.pdf"
        pdf_path.write_bytes(raw)

        cmd = [pdftotext_bin, "-enc", "UTF-8"]
        if start_page is not None:
            cmd.extend(["-f", str(max(1, start_page))])
        if end_page is not None:
            cmd.extend(["-l", str(max(1, end_page))])
        cmd.extend([str(pdf_path), "-"])

        try:
            proc = run_isolated_subprocess(
                cmd,
                timeout=30.0,
                cwd=tmpdir,
                work_dir=tmpdir,
                use_tini=True,
                max_stdout_bytes=10 * 1024 * 1024,
                memory_limit_bytes=1024 * 1024 * 1024,
                kill_pg_on_exit=True,
            )
        except FileConvertError as exc:
            raise PdfExtractError(exc.message, status_code=exc.status_code) from exc
        if proc.timed_out:
            raise PdfExtractError("pdftotext timed out after 30s.", status_code=504)
        if proc.returncode != 0:
            err = proc.stderr.decode("utf-8", errors="replace").strip()
            raise PdfExtractError(
                f"pdftotext failed: {err or f'exit {proc.returncode}'}",
                status_code=422,
            )

        decoded = proc.stdout.decode("utf-8", errors="replace")
        raw_pages = decoded.split("\x0c")
        if raw_pages and not raw_pages[-1].strip():
            raw_pages.pop()
        first = max(1, start_page) if start_page is not None else 1
        pages = [
            {"page": first + idx, "text": page_txt.strip()}
            for idx, page_txt in enumerate(raw_pages)
        ]
        # Obtain total page count via sandboxed pdfinfo when available (never parse
        # untrusted PDF streams in-process on the pdftotext backend).
        total_pages = max(len(pages), (first + len(pages) - 1))
        pdfinfo_bin = shutil.which("pdfinfo")
        if pdfinfo_bin:
            try:
                info_proc = run_isolated_subprocess(
                    [pdfinfo_bin, str(pdf_path)],
                    timeout=10.0,
                    cwd=tmpdir,
                    work_dir=tmpdir,
                    use_tini=True,
                    max_stdout_bytes=256 * 1024,
                    memory_limit_bytes=1024 * 1024 * 1024,
                    kill_pg_on_exit=True,
                )
                if info_proc.returncode == 0 and not info_proc.timed_out:
                    m_pages = re.search(
                        rb"^Pages:\s*(\d+)\b", info_proc.stdout, flags=re.MULTILINE
                    )
                    if m_pages:
                        total_pages = max(total_pages, int(m_pages.group(1)))
            except FileConvertError:
                pass
        return total_pages, pages


def resolve_pdf_backend(backend: str = "auto") -> str:
    norm = (backend or "auto").strip().lower()
    if norm not in SUPPORTED_PDF_BACKENDS:
        raise PdfExtractError(
            f"Unsupported PDF backend {backend!r}. Choose from {', '.join(SUPPORTED_PDF_BACKENDS)}.",
            status_code=400,
        )
    if norm == "auto":
        return "pdftotext" if shutil.which("pdftotext") else "builtin"
    return norm


def extract_pdf_from_bytes(
    raw: bytes,
    *,
    source: str = "base64",
    start_page: int | None = None,
    end_page: int | None = None,
    max_chars: int = DEFAULT_MAX_CHARS,
    backend: str = "auto",
    sandbox_extractor=None,
) -> PdfExtractResult:
    """Extract text from raw PDF bytes with bounded output."""
    _validate_pdf_bytes(raw)
    req_backend = (backend or "auto").strip().lower()
    eff_backend = resolve_pdf_backend(req_backend)
    clamped_chars = max(500, min(100_000, int(max_chars)))

    if eff_backend == "pdftotext":
        total_pages, pages = _extract_pages_pdftotext(
            raw, start_page=start_page, end_page=end_page
        )
    elif (
        req_backend == "auto"
        and eff_backend == "builtin"
        and sandbox_extractor is not None
    ):
        try:
            sb_res = sandbox_extractor(
                raw, start_page=start_page, end_page=end_page, max_chars=clamped_chars
            )
            if isinstance(sb_res, PdfExtractResult):
                return sb_res
            if isinstance(sb_res, dict) and sb_res.get("pages"):
                pages = list(sb_res["pages"])
                total_pages = int(sb_res.get("page_count") or len(pages))
                eff_backend = str(sb_res.get("backend") or "unpdf")
            else:
                total_pages, pages = _extract_pages_builtin(
                    raw,
                    start_page=start_page,
                    end_page=end_page,
                    max_chars=clamped_chars,
                )
        except Exception:
            total_pages, pages = _extract_pages_builtin(
                raw, start_page=start_page, end_page=end_page, max_chars=clamped_chars
            )
    else:
        total_pages, pages = _extract_pages_builtin(
            raw, start_page=start_page, end_page=end_page, max_chars=clamped_chars
        )

    if len(pages) == 1:
        combined = pages[0]["text"]
    else:
        combined = "\n\n".join(
            (
                f"--- Page {p['page']} ---\n{p['text']}"
                if p["text"]
                else f"--- Page {p['page']} ---"
            )
            for p in pages
        )

    truncated = len(combined) > clamped_chars
    if truncated:
        combined = combined[:clamped_chars]

    return PdfExtractResult(
        source=source,
        page_count=total_pages,
        pages=pages,
        content=combined,
        truncated=truncated,
        backend=eff_backend,
    )


def safe_pdf_extract(
    *,
    data_base64: str | None = None,
    url: str | None = None,
    start_page: int | None = None,
    end_page: int | None = None,
    max_chars: int = DEFAULT_MAX_CHARS,
    max_bytes: int = DEFAULT_MAX_PDF_BYTES,
    timeout: float = DEFAULT_TIMEOUT_S,
    max_redirects: int = DEFAULT_MAX_REDIRECTS,
    backend: str = "auto",
    offline: bool = False,
    resolver=socket.getaddrinfo,
    connection_factory=None,
    sandbox_extractor=None,
    allowed_hosts: frozenset[str] | None = None,
) -> PdfExtractResult:
    """Extract text from a base64 PDF payload or an SSRF-checked public PDF URL."""
    has_b64 = bool(data_base64 and data_base64.strip())
    has_url = bool(url and url.strip())
    if has_b64 == has_url:
        raise PdfExtractError(
            "Provide exactly one of 'data_base64' or 'url'.",
            status_code=400,
        )

    if has_b64:
        raw = decode_pdf_base64(data_base64 or "", max_bytes=max_bytes)
        return extract_pdf_from_bytes(
            raw,
            source="base64",
            start_page=start_page,
            end_page=end_page,
            max_chars=max_chars,
            backend=backend,
            sandbox_extractor=sandbox_extractor,
        )

    assert url is not None
    if offline:
        raise PdfExtractError(
            "PDF URL fetching is disabled in --offline mode; pass data_base64 instead.",
            status_code=403,
        )
    try:
        final_url, _status, _content_type, body = fetch_public_bytes(
            url,
            allowed_content_types=ALLOWED_PDF_CONTENT_TYPES,
            accept_header="application/pdf, application/octet-stream;q=0.5",
            max_bytes=max_bytes,
            timeout=timeout,
            max_redirects=max_redirects,
            resolver=resolver,
            connection_factory=connection_factory,
            allowed_hosts=allowed_hosts,
        )
    except WebFetchError as exc:
        raise PdfExtractError(exc.message, status_code=exc.status_code) from exc

    return extract_pdf_from_bytes(
        body,
        source=final_url,
        start_page=start_page,
        end_page=end_page,
        max_chars=max_chars,
        backend=backend,
        sandbox_extractor=sandbox_extractor,
    )
