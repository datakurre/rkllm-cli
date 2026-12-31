"""Warm air-gapped Playwright Chromium sandbox (`chromium-sandbox` role).

Provides host <-> browser parity for `run_python` (Pyodide 314.0.8 WASM +
mounted `/files/*`), `read_document` / `search_document` (`docs-parser.js` with
native Python extractor fallback), and offline HTML/Markdown -> PDF rendering
inside fail-closed OS isolation (`bubblewrap --unshare-all` or `firejail --net=none`).
"""

from __future__ import annotations

from pathlib import Path
from rkllm.batches import extract_document_text_from_bytes
from rkllm.file_convert import _build_bwrap_argv
from rkllm.file_convert import _build_firejail_argv
from rkllm.file_convert import _build_sanitized_env
from rkllm.file_convert import _terminate_process_tree
from rkllm.file_convert import detect_sandbox_backend
from rkllm.file_convert import find_bwrap_binary
from rkllm.file_convert import find_firejail_binary
from rkllm.pdf_extract import extract_pdf_from_bytes
from rkllm.web_fetch import evict_other_chromium_roles
from rkllm.web_fetch import register_chromium_evictor
from rkllm.web_fetch import sanitize_untrusted_text
from typing import Any
from typing import Callable
import base64
import html as html_lib
import json
import logging
import os
import re
import select
import shutil
import subprocess
import tempfile
import threading
import time
import uuid


logger = logging.getLogger("rkllm.chromium_sandbox")

DEFAULT_CHROMIUM_IDLE_TIMEOUT_S = 300
DEFAULT_SANDBOX_PYTHON_TIMEOUT_S = 45.0
DEFAULT_SANDBOX_DOC_TIMEOUT_S = 20.0
DEFAULT_SANDBOX_PDF_TIMEOUT_S = 30.0
MAX_SANDBOX_OUTPUT_CHARS = 24 * 1024
MAX_SANDBOX_IMAGES = 4
MAX_SANDBOX_IMAGE_CHARS = 2 * 1024 * 1024
MAX_SANDBOX_FILES = 6
MAX_SANDBOX_FILE_DATAURL_CHARS = 14 * 1024 * 1024
_PNG_DATA_URL_RE = re.compile(r"^data:image/png;base64,[A-Za-z0-9+/=]+$")
_DATA_URL_MIME_RE = re.compile(
    r"^data:([a-z0-9.+/-]+)(?:;[a-z0-9.+-]+=[^;,]+)*;base64,[A-Za-z0-9+/=]+$",
    re.IGNORECASE,
)
_ALLOWED_OUTPUT_EXT_MIME: dict[str, str] = {
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".pdf": "application/pdf",
    ".csv": "text/csv",
    ".tsv": "text/tab-separated-values",
    ".json": "application/json",
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".zip": "application/zip",
}
_BIDI_AND_CTL_RE = re.compile(
    r"[\x00-\x1f\x7f\u200e\u200f\u202a-\u202e\u2066-\u2069]+"
)


class ChromiumSandboxError(Exception):
    def __init__(self, message: str, *, status_code: int = 500):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def find_playwright_sandbox_binary() -> str | None:
    override = (os.environ.get("RKLLM_PLAYWRIGHT_SANDBOX_BIN") or "").strip()
    if override:
        if os.path.isfile(override) and os.access(override, os.X_OK):
            return override
        return shutil.which(override)
    return shutil.which("rkllm-playwright-sandbox")


def sanitize_sandbox_filename(raw_name: str | None) -> str:
    cleaned = _BIDI_AND_CTL_RE.sub(
        "", str(raw_name or "").replace("\\", "_").replace("/", "_")
    ).strip()
    if not cleaned or cleaned in (".", ".."):
        return ""
    return cleaned[:180]


def sanitize_sandbox_images(raw_images: Any) -> list[str]:
    if not isinstance(raw_images, list):
        return []
    safe: list[str] = []
    for item in raw_images:
        if len(safe) >= MAX_SANDBOX_IMAGES:
            break
        if (
            isinstance(item, str)
            and len(item) <= MAX_SANDBOX_IMAGE_CHARS
            and _PNG_DATA_URL_RE.fullmatch(item)
        ):
            safe.append(item)
    return safe


def sanitize_sandbox_files(raw_files: Any) -> list[dict[str, Any]]:
    if not isinstance(raw_files, list):
        return []
    safe: list[dict[str, Any]] = []
    for item in raw_files:
        if len(safe) >= MAX_SANDBOX_FILES:
            break
        if not isinstance(item, dict):
            continue
        name = sanitize_sandbox_filename(item.get("name"))
        data_url = str(item.get("dataUrl") or item.get("data_url") or "")
        if not name or "." not in name or len(data_url) > MAX_SANDBOX_FILE_DATAURL_CHARS:
            continue
        ext = "." + name.rsplit(".", 1)[1].lower()
        expected_mime = _ALLOWED_OUTPUT_EXT_MIME.get(ext)
        if not expected_mime:
            continue
        m = _DATA_URL_MIME_RE.fullmatch(data_url)
        if not m:
            continue
        actual_mime = m.group(1).lower()
        if actual_mime not in (expected_mime, "application/octet-stream"):
            continue
        mime = str(item.get("mime") or expected_mime)
        try:
            size = max(0, int(item.get("size") or 0))
        except (TypeError, ValueError):
            size = 0
        safe.append({"name": name, "mime": mime, "size": size, "dataUrl": data_url})
    return safe


def format_sandbox_output(res: dict[str, Any], max_chars: int = 12_000) -> str:
    """Format Pyodide sandbox JSON response identically to webui/app.js formatSandboxOutput."""
    limit = max(500, min(MAX_SANDBOX_OUTPUT_CHARS, int(max_chars or 12_000)))
    parts: list[str] = []
    stdout = str(res.get("stdout") or "").strip()
    stderr = str(res.get("stderr") or "").strip()
    result = str(res.get("result") or "").strip()
    error = str(res.get("error") or "").strip()
    images = res.get("images") or []
    files = res.get("files") or []
    if stdout:
        parts.append(f"stdout:\n{stdout}")
    if result:
        parts.append(f"result:\n{result}")
    if stderr:
        parts.append(f"stderr:\n{stderr}")
    if error:
        parts.append(f"error:\n{error}")
    if images:
        parts.append(f"[Generated {len(images)} PNG chart image(s) displayed to user]")
    if files:
        names = ", ".join(str(f.get("name") or "") for f in files if isinstance(f, dict))
        parts.append(f"[Generated {len(files)} downloadable file(s): {names}]")
    if not parts:
        parts.append("(no output)")
    combined = "\n\n".join(parts)
    if len(combined) > limit:
        return combined[:limit] + "\n...[truncated]"
    return combined


def wrap_markdown_or_html_for_pdf(content: str, *, title: str = "Document") -> str:
    """Wrap plain text / Markdown as safe self-contained HTML for headless Chromium PDF rendering."""
    raw = str(content or "")
    lower = raw.lstrip().lower()
    if lower.startswith("<!doctype") or "<html" in lower[:512]:
        return raw
    escaped_title = html_lib.escape(str(title or "Document"))
    lines = raw.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    body_parts: list[str] = []
    in_pre = False
    pre_buf: list[str] = []
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("```"):
            if in_pre:
                body_parts.append(
                    "<pre><code>" + html_lib.escape("\n".join(pre_buf)) + "</code></pre>"
                )
                pre_buf.clear()
                in_pre = False
            else:
                in_pre = True
            continue
        if in_pre:
            pre_buf.append(line)
            continue
        if not stripped:
            continue
        if stripped.startswith("### "):
            body_parts.append(f"<h3>{html_lib.escape(stripped[4:].strip())}</h3>")
        elif stripped.startswith("## "):
            body_parts.append(f"<h2>{html_lib.escape(stripped[3:].strip())}</h2>")
        elif stripped.startswith("# "):
            body_parts.append(f"<h1>{html_lib.escape(stripped[2:].strip())}</h1>")
        elif stripped.startswith(("- ", "* ")):
            body_parts.append(f"<p>&bull; {html_lib.escape(stripped[2:].strip())}</p>")
        else:
            body_parts.append(f"<p>{html_lib.escape(line)}</p>")
    if pre_buf:
        body_parts.append(
            "<pre><code>" + html_lib.escape("\n".join(pre_buf)) + "</code></pre>"
        )
    return (
        "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8' />"
        f"<title>{escaped_title}</title>"
        "<style>"
        "body{font-family:system-ui,-apple-system,sans-serif;font-size:11pt;line-height:1.45;color:#111;margin:0;}"
        "h1{font-size:18pt;margin:0 0 10pt;}h2{font-size:14pt;margin:14pt 0 6pt;}h3{font-size:12pt;margin:10pt 0 4pt;}"
        "p{margin:0 0 6pt;white-space:pre-wrap;}"
        "pre{background:#f4f4f6;padding:8pt;border-radius:4pt;font-size:9pt;overflow-wrap:anywhere;}"
        "</style></head><body>"
        + "\n".join(body_parts)
        + "</body></html>"
    )


class ChromiumSandboxManager:
    """Manages a fail-closed, idle-expiring warm `rkllm-playwright-sandbox` process."""

    def __init__(
        self,
        *,
        enabled: bool = True,
        webui_dir: str | Path | None = None,
        pyodide_cache_dir: str | Path | None = None,
        sandbox_bin: str | None = None,
        idle_timeout_s: int = DEFAULT_CHROMIUM_IDLE_TIMEOUT_S,
        bwrap_bin: str | None = None,
        firejail_bin: str | None = None,
        runner: Callable[[dict[str, Any], float], dict[str, Any]] | None = None,
    ) -> None:
        self.enabled = bool(enabled)
        self.webui_dir = Path(webui_dir).resolve() if webui_dir else None
        self.pyodide_cache_dir = (
            Path(pyodide_cache_dir).resolve() if pyodide_cache_dir else None
        )
        self._sandbox_bin = sandbox_bin
        self.idle_timeout_s = max(0, int(idle_timeout_s))
        self._bwrap_bin = bwrap_bin
        self._firejail_bin = firejail_bin
        self._runner = runner

        self._lock = threading.Lock()
        self._proc: subprocess.Popen[bytes] | None = None
        self._work_dir: tempfile.TemporaryDirectory[str] | None = None
        self._last_used_at: float = 0.0
        register_chromium_evictor("sandbox", self.shutdown)

    def _effective_bin(self) -> str | None:
        return self._sandbox_bin or find_playwright_sandbox_binary()

    def os_sandbox_backend(self) -> str:
        """Return 'bwrap' or 'firejail' when fail-closed networkless isolation is available."""
        backend = detect_sandbox_backend(
            bwrap_bin=self._bwrap_bin,
            firejail_bin=self._firejail_bin,
        )
        return backend if backend in ("bwrap", "firejail") else "none"

    @property
    def is_available(self) -> bool:
        if not self.enabled:
            return False
        if self._runner is not None:
            return True
        if self._effective_bin() is None:
            return False
        if self.webui_dir is None or not (self.webui_dir / "sandbox.html").is_file():
            return False
        if self.pyodide_cache_dir is None or not self.pyodide_cache_dir.is_dir():
            return False
        return self.os_sandbox_backend() in ("bwrap", "firejail")

    @property
    def is_running(self) -> bool:
        with self._lock:
            return self._proc is not None and self._proc.poll() is None

    def _close_proc_locked(self) -> None:
        proc = self._proc
        self._proc = None
        if proc is not None:
            if proc.poll() is None:
                try:
                    if proc.stdin is not None:
                        proc.stdin.write(b'{"id":"_stop","op":"shutdown"}\n')
                        proc.stdin.flush()
                except Exception:
                    pass
                try:
                    proc.wait(timeout=1.5)
                except Exception:
                    _terminate_process_tree(proc.pid, 15)
                    try:
                        proc.wait(timeout=1.0)
                    except Exception:
                        _terminate_process_tree(proc.pid, 9)
            for pipe in (proc.stdin, proc.stdout, proc.stderr):
                if pipe is not None:
                    try:
                        pipe.close()
                    except Exception:
                        pass
        wdir = self._work_dir
        self._work_dir = None
        if wdir is not None:
            try:
                wdir.cleanup()
            except Exception:
                pass

    def shutdown(self) -> None:
        with self._lock:
            self._close_proc_locked()

    def idle_reap(self) -> None:
        if self.idle_timeout_s <= 0:
            return
        with self._lock:
            if (
                self._proc is not None
                and self._proc.poll() is None
                and self._last_used_at > 0
                and (time.monotonic() - self._last_used_at) >= self.idle_timeout_s
            ):
                self._close_proc_locked()

    def _ensure_proc_locked(self) -> subprocess.Popen[bytes]:
        if self._proc is not None and self._proc.poll() is None:
            return self._proc

        helper_bin = self._effective_bin()
        if not helper_bin:
            raise ChromiumSandboxError(
                "Server-side Playwright sandbox binary ('rkllm-playwright-sandbox') is not available.",
                status_code=503,
            )
        iso_backend = self.os_sandbox_backend()
        if iso_backend not in ("bwrap", "firejail"):
            raise ChromiumSandboxError(
                "Refusing to run host chromium-sandbox without fail-closed bubblewrap or firejail network isolation.",
                status_code=503,
            )

        evict_other_chromium_roles("sandbox")

        wdir_obj = tempfile.TemporaryDirectory(prefix="rkllm-chromium-sb-")
        wdir_path = Path(wdir_obj.name)
        env = _build_sanitized_env(
            {
                "HOME": wdir_obj.name,
                "XDG_CONFIG_HOME": str(wdir_path / "config"),
                "XDG_CACHE_HOME": str(wdir_path / "cache"),
                "TMPDIR": wdir_obj.name,
                "RKLLM_SANDBOX_IDLE_MS": str(self.idle_timeout_s * 1000),
                # Outer bwrap/firejail already enforces unshared namespaces & no network.
                "RKLLM_CHROMIUM_NO_SANDBOX": "1",
            }
        )
        for key in (
            "RKLLM_PLAYWRIGHT_CORE_PATH",
            "PLAYWRIGHT_BROWSERS_PATH",
            "PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD",
        ):
            val = os.environ.get(key)
            if val is not None:
                env[key] = val
        if self.webui_dir is not None:
            env["RKLLM_WEBUI_DIR"] = str(self.webui_dir)
        if self.pyodide_cache_dir is not None:
            env["RKLLM_PYODIDE_CACHE_DIR"] = str(self.pyodide_cache_dir)

        ro_extras: list[Path] = []
        if self.webui_dir is not None and self.webui_dir.exists():
            ro_extras.append(self.webui_dir)
        if self.pyodide_cache_dir is not None and self.pyodide_cache_dir.exists():
            ro_extras.append(self.pyodide_cache_dir)

        if iso_backend == "bwrap":
            bwrap = self._bwrap_bin or find_bwrap_binary()
            assert bwrap is not None
            argv = _build_bwrap_argv(
                bwrap,
                [helper_bin],
                work_dir=wdir_path,
                extra_ro_paths=tuple(ro_extras),
                env=env,
            )
        else:
            firejail = self._firejail_bin or find_firejail_binary()
            assert firejail is not None
            argv = _build_firejail_argv(
                firejail,
                [helper_bin],
                work_dir=wdir_path,
                timeout=max(60.0, float(self.idle_timeout_s or 300) + 60.0),
            )

        try:
            proc = subprocess.Popen(
                argv,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=wdir_obj.name,
                env=env,
                start_new_session=True,
            )
        except Exception as exc:
            wdir_obj.cleanup()
            raise ChromiumSandboxError(
                f"Failed to launch isolated chromium-sandbox: {exc}",
                status_code=503,
            ) from exc

        self._work_dir = wdir_obj
        self._proc = proc
        self._last_used_at = time.monotonic()
        return proc

    def _call_rpc(self, payload: dict[str, Any], *, timeout_s: float) -> dict[str, Any]:
        if not self.enabled:
            raise ChromiumSandboxError(
                "Server-side Playwright sandbox is disabled on this server.",
                status_code=503,
            )
        if self._runner is not None:
            evict_other_chromium_roles("sandbox")
            return self._runner(dict(payload), float(timeout_s))

        req_id = uuid.uuid4().hex[:12]
        wire = json.dumps({"id": req_id, **payload}, ensure_ascii=False).encode("utf-8") + b"\n"
        deadline = time.monotonic() + max(2.0, float(timeout_s) + 5.0)
        with self._lock:
            proc = self._ensure_proc_locked()
            assert proc.stdin is not None and proc.stdout is not None
            try:
                proc.stdin.write(wire)
                proc.stdin.flush()
                while True:
                    rem = deadline - time.monotonic()
                    if rem <= 0:
                        raise ChromiumSandboxError(
                            f"chromium-sandbox timed out after {timeout_s:.1f}s.",
                            status_code=504,
                        )
                    rdy, _, _ = select.select([proc.stdout], [], [], min(1.0, rem))
                    if not rdy:
                        if proc.poll() is not None:
                            err_txt = ""
                            try:
                                if proc.stderr is not None:
                                    err_txt = proc.stderr.read(4096).decode(
                                        "utf-8", errors="replace"
                                    ).strip()
                            except Exception:
                                pass
                            raise ChromiumSandboxError(
                                f"chromium-sandbox exited unexpectedly ({err_txt or proc.returncode}).",
                                status_code=502,
                            )
                        continue
                    line = proc.stdout.readline()
                    if not line:
                        raise ChromiumSandboxError(
                            "chromium-sandbox closed stdout.",
                            status_code=502,
                        )
                    txt = line.decode("utf-8", errors="replace").strip()
                    if not txt:
                        continue
                    parsed = json.loads(txt)
                    if parsed.get("id") == req_id:
                        self._last_used_at = time.monotonic()
                        return parsed
            except Exception as exc:
                self._close_proc_locked()
                if isinstance(exc, ChromiumSandboxError):
                    raise
                raise ChromiumSandboxError(
                    f"chromium-sandbox RPC failed: {exc}",
                    status_code=502,
                ) from exc

    def run_python(
        self,
        code: str,
        *,
        files: dict[str, str] | None = None,
        binary_files: dict[str, bytes] | None = None,
        packages: list[str] | None = None,
        timeout_s: float = DEFAULT_SANDBOX_PYTHON_TIMEOUT_S,
        max_output_chars: int = 12_000,
    ) -> dict[str, Any]:
        binary_b64 = {
            k: base64.b64encode(v).decode("ascii")
            for k, v in (binary_files or {}).items()
            if isinstance(v, (bytes, bytearray))
        }
        payload: dict[str, Any] = {
            "op": "run_python",
            "code": str(code or ""),
            "files": dict(files or {}),
            "binary_files_b64": binary_b64,
            "packages": [str(p).strip() for p in (packages or []) if str(p).strip()],
            "timeout_ms": int(max(2.0, float(timeout_s)) * 1000.0),
            "max_output_chars": int(max(500, min(MAX_SANDBOX_OUTPUT_CHARS, max_output_chars))),
        }
        if self.webui_dir is not None:
            payload["webui_dir"] = str(self.webui_dir)
        if self.pyodide_cache_dir is not None:
            payload["pyodide_dir"] = str(self.pyodide_cache_dir)

        res = self._call_rpc(payload, timeout_s=timeout_s)
        safe_images = sanitize_sandbox_images(res.get("images"))
        safe_files = sanitize_sandbox_files(res.get("files"))
        clean_res = {
            "ok": bool(res.get("ok")),
            "stdout": str(res.get("stdout") or "")[:MAX_SANDBOX_OUTPUT_CHARS],
            "stderr": str(res.get("stderr") or "")[:MAX_SANDBOX_OUTPUT_CHARS],
            "result": str(res.get("result") or "")[:MAX_SANDBOX_OUTPUT_CHARS],
            "error": str(res.get("error") or "")[:MAX_SANDBOX_OUTPUT_CHARS],
            "images": safe_images,
            "files": safe_files,
        }
        clean_res["output"] = format_sandbox_output(clean_res, max_chars=max_output_chars)
        return clean_res

    def parse_document(
        self,
        filename: str,
        raw_bytes: bytes,
        *,
        timeout_s: float = DEFAULT_SANDBOX_DOC_TIMEOUT_S,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "op": "parse_doc",
            "filename": sanitize_sandbox_filename(filename) or "document",
            "bytes_b64": base64.b64encode(raw_bytes).decode("ascii"),
            "timeout_ms": int(max(2.0, float(timeout_s)) * 1000.0),
        }
        if self.webui_dir is not None:
            payload["webui_dir"] = str(self.webui_dir)
        res = self._call_rpc(payload, timeout_s=timeout_s)
        if not res.get("ok") or not isinstance(res.get("doc"), dict):
            raise ChromiumSandboxError(
                str(res.get("error") or f"Failed to parse document '{filename}'."),
                status_code=int(res.get("status_code") or 422),
            )
        return res["doc"]

    def render_pdf(
        self,
        content: str,
        *,
        title: str = "Document",
        timeout_s: float = DEFAULT_SANDBOX_PDF_TIMEOUT_S,
    ) -> bytes:
        html_doc = wrap_markdown_or_html_for_pdf(content, title=title)
        payload = {
            "op": "render_pdf",
            "html": html_doc,
            "timeout_ms": int(max(2.0, float(timeout_s)) * 1000.0),
        }
        res = self._call_rpc(payload, timeout_s=timeout_s)
        if not res.get("ok") or not res.get("pdf_base64"):
            raise ChromiumSandboxError(
                str(res.get("error") or "Failed to render PDF in chromium-sandbox."),
                status_code=int(res.get("status_code") or 500),
            )
        try:
            pdf_bytes = base64.b64decode(str(res["pdf_base64"]), validate=True)
        except Exception as exc:
            raise ChromiumSandboxError(f"Invalid PDF payload from sandbox: {exc}") from exc
        if not pdf_bytes.startswith(b"%PDF"):
            raise ChromiumSandboxError("Sandbox did not return valid PDF bytes.")
        return pdf_bytes

    def extract_pdf_bytes_fallback(
        self,
        raw_bytes: bytes,
        *,
        start_page: int | None = None,
        end_page: int | None = None,
        max_chars: int = 12_000,
    ) -> dict[str, Any] | None:
        if not self.is_available:
            return None
        doc = self.parse_document("document.pdf", raw_bytes)
        sections = doc.get("sections") or []
        if not isinstance(sections, list) or not sections:
            return None
        total_pages = len(sections)
        sp = max(1, int(start_page)) if start_page is not None else 1
        ep = min(total_pages, int(end_page)) if end_page is not None else total_pages
        pages: list[dict[str, Any]] = []
        for idx in range(sp, ep + 1):
            sec = sections[idx - 1]
            txt = str(sec.get("text") or "") if isinstance(sec, dict) else str(sec)
            pages.append({"page": idx, "text": txt[:max_chars]})
        return {"page_count": total_pages, "pages": pages, "backend": "unpdf"}


# ---------------------------------------------------------------------------
# Host <-> Browser Document Tool Parity (`read_document` & `search_document`)
# ---------------------------------------------------------------------------


def _build_native_doc_structure(filename: str, raw_bytes: bytes) -> dict[str, Any]:
    """Build a structured section object compatible with `docs-parser.js` using native Python extractors."""
    ext = Path(filename).suffix.lower()
    sections: list[dict[str, Any]] = []
    kind = ext.lstrip(".") or "text"

    if ext == ".pdf":
        res = extract_pdf_from_bytes(raw_bytes, source=filename, max_chars=100_000)
        for p in res.pages:
            sections.append(
                {
                    "title": f"Page {p['page']}",
                    "text": p["text"],
                }
            )
    else:
        extracted = extract_document_text_from_bytes(raw_bytes, filename=filename)
        # Split on sheet / slide / section markers if present, else chunk cleanly
        chunks = [c.strip() for c in re.split(r"\n(?=(?:#{1,3} |--- (?:Page|Slide|Sheet) ))", extracted) if c.strip()]
        if len(chunks) <= 1 and len(extracted) > 4000:
            step = 4000
            chunks = [extracted[i : i + step] for i in range(0, len(extracted), step)]
        elif not chunks:
            chunks = [extracted] if extracted else []
        for i, chunk in enumerate(chunks, start=1):
            first_line = chunk.splitlines()[0][:80] if chunk.splitlines() else f"Section {i}"
            sections.append({"title": first_line, "text": chunk})

    return {
        "kind": kind,
        "summary": f"{filename}: {len(sections)} section(s) [native]",
        "sections": sections,
    }


def _resolve_doc_for_tool(
    filename_arg: str,
    *,
    text_files: dict[str, str],
    binary_files: dict[str, bytes],
    sandbox_manager: ChromiumSandboxManager | None = None,
) -> tuple[str, dict[str, Any] | None, str | None]:
    target = str(filename_arg or "").strip()
    if not target:
        return ("", None, None)

    all_names = list(dict.fromkeys([*text_files.keys(), *binary_files.keys()]))
    matched_name = ""
    if target in text_files or target in binary_files:
        matched_name = target
    else:
        lower = target.lower()
        for cand in all_names:
            if cand.lower() == lower:
                matched_name = cand
                break
        if not matched_name:
            for cand in all_names:
                if lower in cand.lower():
                    matched_name = cand
                    break
    if not matched_name:
        return (target, None, None)

    if matched_name in binary_files:
        raw_bytes = binary_files[matched_name]
        if sandbox_manager is not None and sandbox_manager.is_available:
            try:
                doc = sandbox_manager.parse_document(matched_name, raw_bytes)
                return (matched_name, doc, None)
            except ChromiumSandboxError as exc:
                logger.debug(
                    "chromium-sandbox parse_document failed for '%s' (%s); falling back to native extractor.",
                    matched_name,
                    exc.message,
                )
        try:
            doc = _build_native_doc_structure(matched_name, raw_bytes)
            return (matched_name, doc, None)
        except Exception as exc:
            raise ChromiumSandboxError(
                f"Failed to read '{matched_name}': {exc}", status_code=422
            ) from exc

    return (matched_name, None, text_files.get(matched_name, ""))


def execute_read_document(
    args: dict[str, Any],
    *,
    text_files: dict[str, str],
    binary_files: dict[str, bytes],
    sandbox_manager: ChromiumSandboxManager | None = None,
    max_output_chars: int = 12_000,
) -> tuple[bool, str]:
    """Execute `read_document` server-side with browser-compatible formatting."""
    limit = max(500, min(MAX_SANDBOX_OUTPUT_CHARS, int(max_output_chars or 12_000)))
    req_file = str(args.get("file") or args.get("filename") or "").strip()
    if not req_file:
        return (False, "read_document requires a 'file' parameter.")

    try:
        matched_name, doc, plain_text = _resolve_doc_for_tool(
            req_file,
            text_files=text_files,
            binary_files=binary_files,
            sandbox_manager=sandbox_manager,
        )
    except ChromiumSandboxError as exc:
        return (False, exc.message)

    if doc is None and plain_text is None:
        avail = list(dict.fromkeys([*text_files.keys(), *binary_files.keys()]))
        return (
            False,
            f"File \"{req_file}\" not found. Attached files: {', '.join(avail) or '(none)'}",
        )

    section_arg = (
        args.get("section")
        if args.get("section") is not None
        else (
            args.get("page")
            if args.get("page") is not None
            else args.get("sheet")
        )
    )

    if doc is not None:
        sections = doc.get("sections") or []
        if not sections:
            return (True, f"{matched_name} ({doc.get('summary') or doc.get('kind')}): no readable sections extracted.")
        target_sec = sections[0]
        target_idx = 0
        if section_arg is not None and str(section_arg).strip():
            sec_str = str(section_arg).strip()
            try:
                num = int(sec_str)
            except ValueError:
                num = 0
            if num >= 1 and num <= len(sections):
                target_idx = num - 1
                target_sec = sections[target_idx]
            else:
                q = sec_str.lower()
                found_idx = next(
                    (
                        i
                        for i, s in enumerate(sections)
                        if q in str(s.get("title") or "").lower()
                    ),
                    -1,
                )
                if found_idx == -1:
                    names = ", ".join(
                        f"[{i + 1}] {s.get('title', '')}" for i, s in enumerate(sections)
                    )
                    return (
                        False,
                        f'Section "{section_arg}" not found in {matched_name}. Available sections: {names}',
                    )
                target_idx = found_idx
                target_sec = sections[target_idx]

        sec_lines = str(target_sec.get("text") or "").split("\n")
        start_line = max(1, int(args.get("start_line") or 1))
        max_lines = max(1, min(400, int(args.get("max_lines") or 160)))
        end_line = min(len(sec_lines), start_line - 1 + max_lines)
        body = sanitize_untrusted_text("\n".join(sec_lines[start_line - 1 : end_line]))
        out = (
            f"=== {matched_name} · Section {target_idx + 1}/{len(sections)}: "
            f"{target_sec.get('title', '')} (lines {start_line}-{end_line} of {len(sec_lines)}) ===\n\n"
            f"{body}"
        )
        if end_line < len(sec_lines):
            out += f"\n\n... [{len(sec_lines) - end_line} more line(s) in this section; call read_document with start_line={end_line + 1}]"
        if len(out) > limit:
            out = out[:limit] + "\n...[truncated]"
        return (True, out)

    text_lines = str(plain_text or "").split("\n")
    start_line = max(1, int(args.get("start_line") or 1))
    max_lines = max(1, min(400, int(args.get("max_lines") or 160)))
    end_line = min(len(text_lines), start_line - 1 + max_lines)
    body = sanitize_untrusted_text("\n".join(text_lines[start_line - 1 : end_line]))
    out = (
        f"=== {matched_name} (lines {start_line}-{end_line} of {len(text_lines)}) ===\n\n"
        f"{body}"
    )
    if end_line < len(text_lines):
        out += f"\n\n... [{len(text_lines) - end_line} more line(s); call read_document with start_line={end_line + 1}]"
    if len(out) > limit:
        out = out[:limit] + "\n...[truncated]"
    return (True, out)


def execute_search_document(
    args: dict[str, Any],
    *,
    text_files: dict[str, str],
    binary_files: dict[str, bytes],
    sandbox_manager: ChromiumSandboxManager | None = None,
    max_output_chars: int = 12_000,
) -> tuple[bool, str]:
    """Execute `search_document` server-side with browser-compatible match formatting."""
    limit = max(500, min(MAX_SANDBOX_OUTPUT_CHARS, int(max_output_chars or 12_000)))
    req_file = str(args.get("file") or args.get("filename") or "").strip()
    query = str(args.get("query") or args.get("term") or "").strip()
    if not req_file or not query:
        return (False, "search_document requires 'file' and 'query' parameters.")

    try:
        matched_name, doc, plain_text = _resolve_doc_for_tool(
            req_file,
            text_files=text_files,
            binary_files=binary_files,
            sandbox_manager=sandbox_manager,
        )
    except ChromiumSandboxError as exc:
        return (False, exc.message)

    if doc is None and plain_text is None:
        avail = list(dict.fromkeys([*text_files.keys(), *binary_files.keys()]))
        return (
            False,
            f"File \"{req_file}\" not found. Attached files: {', '.join(avail) or '(none)'}",
        )

    max_matches = max(1, min(30, int(args.get("max_matches") or 10)))
    q_lower = query.lower()
    hits: list[str] = []

    if doc is not None:
        sections = doc.get("sections") or []
        for s_idx, sec in enumerate(sections, start=1):
            if len(hits) >= max_matches:
                break
            lines = str(sec.get("text") or "").split("\n")
            for l_idx, line in enumerate(lines, start=1):
                if q_lower in line.lower():
                    snippet = "\n".join(lines[max(0, l_idx - 2) : min(len(lines), l_idx + 1)])
                    hits.append(
                        f"[{sec.get('title', f'Section {s_idx}')} · line {l_idx}]\n"
                        + sanitize_untrusted_text(snippet[:400])
                    )
                    if len(hits) >= max_matches:
                        break
    else:
        lines = str(plain_text or "").split("\n")
        for l_idx, line in enumerate(lines, start=1):
            if q_lower in line.lower():
                snippet = "\n".join(lines[max(0, l_idx - 2) : min(len(lines), l_idx + 1)])
                hits.append(f"[line {l_idx}]\n" + sanitize_untrusted_text(snippet[:400]))
                if len(hits) >= max_matches:
                    break

    if not hits:
        return (True, f'No matches found for "{query}" in {matched_name}.')
    out = f'Found {len(hits)} match(es) for "{query}" in {matched_name}:\n\n' + "\n---\n".join(hits)
    if len(out) > limit:
        out = out[:limit] + "\n...[truncated]"
    return (True, out)
