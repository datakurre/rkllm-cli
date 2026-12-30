from dataclasses import dataclass
from pathlib import Path
from typing import Any
import ctypes
import io
import logging
import os
import re
import resource
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import zipfile


logger = logging.getLogger("rkllm.file_convert")

DEFAULT_IMAGEMAGICK_TIMEOUT_S = 25.0
DEFAULT_IMAGEMAGICK_MAX_OUTPUT_BYTES = 25 * 1024 * 1024
DEFAULT_LIBREOFFICE_TIMEOUT_S = 60.0
DEFAULT_LIBREOFFICE_MAX_OUTPUT_BYTES = 50 * 1024 * 1024
DEFAULT_RLIMIT_FSIZE_BYTES = 128 * 1024 * 1024  # 128 MiB max file write
DEFAULT_RLIMIT_NOFILE = 1024
DEFAULT_MAX_STDERR_BYTES = 2 * 1024 * 1024

# Strict allowlist of host environment variables safe to inherit into converter subprocesses.
# Explicitly excludes RKLLM_API_KEY, HF_TOKEN, AWS_*, and other server secrets.
_SAFE_ENV_KEYS = (
    "PATH",
    "LANG",
    "LC_ALL",
    "LC_CTYPE",
    "TZ",
    "LD_LIBRARY_PATH",
    "FONTCONFIG_FILE",
    "FONTCONFIG_PATH",
    "XDG_DATA_DIRS",
)

_PR_SET_NO_NEW_PRIVS = 38
_LIBC_PRCTL = None
try:
    if sys.platform.startswith("linux"):
        _libc = ctypes.CDLL(None)
        _prctl = _libc.prctl
        _prctl.argtypes = [
            ctypes.c_int,
            ctypes.c_ulong,
            ctypes.c_ulong,
            ctypes.c_ulong,
            ctypes.c_ulong,
        ]
        _prctl.restype = ctypes.c_int
        _LIBC_PRCTL = _prctl
except Exception:
    _LIBC_PRCTL = None

_LIBREOFFICE_SEMAPHORE = threading.Semaphore(1)
_PROBE_LOCK = threading.Lock()
_CACHED_SANDBOX_BACKEND: str | None = None
_CACHED_BWRAP_OK: bool | None = None
_CACHED_FIREJAIL_OK: bool | None = None

_BWRAP_RO_SYSTEM_PATHS = (
    "/nix/store",
    "/usr",
    "/lib",
    "/lib64",
    "/bin",
    "/sbin",
    "/etc/fonts",
    "/etc/ld.so.cache",
    "/etc/ld.so.conf",
    "/etc/ld.so.conf.d",
    "/etc/alternatives",
    "/etc/localtime",
)

# Safe raster image coders that ImageMagick may decode (must stay in sync with
# the coder allowlist in `_HARDENED_IMAGEMAGICK_POLICY_XML`; camera-RAW coders
# are deliberately excluded because the policy denies them).
# Explicitly excludes SVG/MSVG/RSVG/MVG/MSL/URL/HTTP/HTTPS/FTP/EPHEMERAL/LABEL/CAPTION/TEXT/PDF/PS/EPS/XPS.
_SAFE_IMAGEMAGICK_CODERS = frozenset(
    {
        "jpeg",
        "png",
        "webp",
        "gif",
        "bmp",
        "tiff",
        "ico",
        "jxl",
        "avif",
        "heic",
        "heif",
        "jp2",
        "psd",
        "exr",
        "pnm",
        "ppm",
        "pgm",
        "pbm",
        "tga",
        "dds",
        "qoi",
    }
)

_RASTER_EXTENSIONS_TO_FORMAT: dict[str, tuple[str, str]] = {
    ".jpg": ("jpeg", "jpeg"),
    ".jpeg": ("jpeg", "jpeg"),
    ".jpe": ("jpeg", "jpeg"),
    ".jfif": ("jpeg", "jpeg"),
    ".png": ("png", "png"),
    ".apng": ("png", "png"),
    ".webp": ("webp", "webp"),
    ".gif": ("gif", "gif"),
    ".bmp": ("bmp", "bmp"),
    ".dib": ("bmp", "bmp"),
    ".tif": ("tiff", "tiff"),
    ".tiff": ("tiff", "tiff"),
    ".ico": ("ico", "ico"),
    ".cur": ("ico", "ico"),
    ".jxl": ("jxl", "jxl"),
    ".avif": ("avif", "avif"),
    ".heic": ("heic", "heic"),
    ".heif": ("heic", "heif"),
    ".hif": ("heic", "heic"),
    ".jp2": ("jp2", "jp2"),
    ".j2k": ("jp2", "jp2"),
    ".psd": ("psd", "psd"),
    ".exr": ("exr", "exr"),
    ".dng": ("dng", "dng"),
    ".cr2": ("cr2", "cr2"),
    ".nef": ("nef", "nef"),
    ".arw": ("arw", "arw"),
    ".orf": ("orf", "orf"),
    ".rw2": ("rw2", "rw2"),
    ".raf": ("raf", "raf"),
    ".pef": ("pef", "pef"),
    ".srw": ("srw", "srw"),
    ".tga": ("tga", "tga"),
    ".qoi": ("qoi", "qoi"),
}

_OFFICE_ZIP_EXTENSIONS = frozenset({".docx", ".pptx", ".xlsx", ".odt", ".ods", ".odp"})

_LIBREOFFICE_SPREADSHEET_EXTENSIONS = frozenset(
    {".xls", ".xlsx", ".xlsm", ".xlsb", ".ods", ".fods", ".ots"}
)
_LIBREOFFICE_PRESENTATION_EXTENSIONS = frozenset(
    {".ppt", ".pptx", ".pps", ".ppsx", ".odp", ".fodp", ".otp"}
)
_LIBREOFFICE_DOC_EXTENSIONS = frozenset(
    {
        ".doc",
        ".docx",
        ".rtf",
        ".odt",
        ".fodt",
        ".ott",
        ".wps",
        ".wpd",
        ".odg",
        ".pub",
        ".vsd",
        ".vsdx",
    }
    | _LIBREOFFICE_SPREADSHEET_EXTENSIONS
    | _LIBREOFFICE_PRESENTATION_EXTENSIONS
)

# Default-deny ImageMagick security policy written into each invocation's private
# MAGICK_CONFIGURE_PATH directory. Denies all coders, delegates, modules, filters,
# and @-indirect paths by default, then allowlists only safe raster image coders.
_HARDENED_IMAGEMAGICK_POLICY_XML = """<?xml version="1.0" encoding="UTF-8"?>
<policymap>
  <policy domain="coder" rights="none" pattern="*" />
  <policy domain="delegate" rights="none" pattern="*" />
  <policy domain="module" rights="none" pattern="*" />
  <policy domain="filter" rights="none" pattern="*" />
  <policy domain="path" rights="none" pattern="@*" />
  <policy domain="coder" rights="read" pattern="JPEG" />
  <policy domain="coder" rights="read" pattern="JPG" />
  <policy domain="coder" rights="read" pattern="WEBP" />
  <policy domain="coder" rights="read" pattern="GIF" />
  <policy domain="coder" rights="read" pattern="BMP" />
  <policy domain="coder" rights="read" pattern="TIFF" />
  <policy domain="coder" rights="read" pattern="ICO" />
  <policy domain="coder" rights="read" pattern="JXL" />
  <policy domain="coder" rights="read" pattern="AVIF" />
  <policy domain="coder" rights="read" pattern="HEIC" />
  <policy domain="coder" rights="read" pattern="HEIF" />
  <policy domain="coder" rights="read" pattern="JP2" />
  <policy domain="coder" rights="read" pattern="PSD" />
  <policy domain="coder" rights="read" pattern="EXR" />
  <policy domain="coder" rights="read" pattern="PNM" />
  <policy domain="coder" rights="read" pattern="PPM" />
  <policy domain="coder" rights="read" pattern="PGM" />
  <policy domain="coder" rights="read" pattern="PBM" />
  <policy domain="coder" rights="read" pattern="TGA" />
  <policy domain="coder" rights="read" pattern="DDS" />
  <policy domain="coder" rights="read" pattern="QOI" />
  <policy domain="coder" rights="read|write" pattern="PNG" />
  <policy domain="resource" name="memory" value="256MiB" />
  <policy domain="resource" name="map" value="512MiB" />
  <policy domain="resource" name="disk" value="512MiB" />
  <policy domain="resource" name="area" value="128MP" />
  <policy domain="resource" name="width" value="16384" />
  <policy domain="resource" name="height" value="16384" />
  <policy domain="resource" name="time" value="20" />
  <policy domain="resource" name="thread" value="2" />
  <policy domain="resource" name="list-length" value="16" />
  <policy domain="system" name="max-memory-request" value="128MiB" />
</policymap>
"""

# Locked-down LibreOffice registry disabling macro execution and external links.
_HARDENED_LIBREOFFICE_REGISTRY_XCU = """<?xml version="1.0" encoding="UTF-8"?>
<oor:items xmlns:oor="http://openoffice.org/2001/registry" xmlns:xs="http://www.w3.org/2001/XMLSchema">
  <item oor:path="/org.openoffice.Office.Common/Security/Scripting">
    <prop oor:name="DisableMacrosExecution" oor:op="fuse" oor:finalized="true"><value>true</value></prop>
    <prop oor:name="MacroSecurityLevel" oor:op="fuse" oor:finalized="true"><value>3</value></prop>
  </item>
  <item oor:path="/org.openoffice.Office.Common/Security/Scripting">
    <prop oor:name="BlockUntrustedRefererLinks" oor:op="fuse" oor:finalized="true"><value>true</value></prop>
  </item>
  <item oor:path="/org.openoffice.Office.Calc/Content/Update">
    <prop oor:name="Link" oor:op="fuse" oor:finalized="true"><value>2</value></prop>
  </item>
  <item oor:path="/org.openoffice.Office.Writer/Content/Update">
    <prop oor:name="Link" oor:op="fuse" oor:finalized="true"><value>0</value></prop>
  </item>
  <item oor:path="/org.openoffice.Office.WriterWeb/Content/Update">
    <prop oor:name="Link" oor:op="fuse" oor:finalized="true"><value>0</value></prop>
  </item>
  <item oor:path="/org.openoffice.Office.Java/VirtualMachine">
    <prop oor:name="Enable" oor:op="fuse" oor:finalized="true"><value>false</value></prop>
  </item>
</oor:items>
"""

_XML_COMMENT_RE = re.compile(rb"<!--.*?-->", re.DOTALL)


class FileConvertError(Exception):
    def __init__(self, message: str, *, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


@dataclass(frozen=True)
class SubprocessResult:
    returncode: int
    stdout: bytes
    stderr: bytes
    timed_out: bool = False
    used_tini: bool = False
    isolation_backend: str = "basic"


@dataclass(frozen=True)
class SniffedFile:
    kind: str  # "image", "document", "audio", "text", "binary"
    format: str  # e.g. "jxl", "avif", "jpeg", "svg", "pdf", "ole2", "rtf", "docx", ...
    imagemagick_coder: str | None = None
    mime_hint: str | None = None


def find_bwrap_binary() -> str | None:
    return shutil.which("bwrap")


def find_firejail_binary() -> str | None:
    return shutil.which("firejail")


def find_tini_binary() -> str | None:
    return shutil.which("tini")


def find_imagemagick_binary() -> str | None:
    return shutil.which("magick") or shutil.which("convert")


def find_libreoffice_binary() -> str | None:
    return shutil.which("soffice") or shutil.which("libreoffice")


def reset_isolation_probe_cache() -> None:
    """Clear cached sandbox capability probes (primarily for unit tests)."""
    global _CACHED_SANDBOX_BACKEND, _CACHED_BWRAP_OK, _CACHED_FIREJAIL_OK
    with _PROBE_LOCK:
        _CACHED_SANDBOX_BACKEND = None
        _CACHED_BWRAP_OK = None
        _CACHED_FIREJAIL_OK = None


def _build_sanitized_env(extra_env: dict[str, str] | None = None) -> dict[str, str]:
    """Construct a minimal allowlisted environment free of server secrets (RKLLM_API_KEY, HF_TOKEN, etc.)."""
    clean: dict[str, str] = {}
    for key in _SAFE_ENV_KEYS:
        val = os.environ.get(key)
        if val is not None:
            clean[key] = val
    if extra_env:
        for k, v in extra_env.items():
            clean[str(k)] = str(v)
    return clean


def _format_firejail_timeout(timeout_s: float) -> str:
    secs = max(5, int(round(timeout_s)) + 2)
    h, rem = divmod(secs, 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}"


def _build_bwrap_argv(
    bwrap_bin: str,
    cmd: list[str],
    *,
    work_dir: Path | None = None,
    extra_ro_paths: tuple[Path, ...] = (),
    env: dict[str, str] | None = None,
) -> list[str]:
    argv: list[str] = [
        bwrap_bin,
        "--unshare-all",
        "--die-with-parent",
        "--new-session",
        "--cap-drop",
        "ALL",
        "--clearenv",
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--tmpfs",
        "/tmp",
    ]
    if env:
        for k, v in env.items():
            argv.extend(["--setenv", k, v])
    bound_ro: set[str] = set()
    for sys_path in _BWRAP_RO_SYSTEM_PATHS:
        if os.path.exists(sys_path):
            argv.extend(["--ro-bind", sys_path, sys_path])
            bound_ro.add(sys_path)

    # Ensure executable parent directory is readable if outside standard system/Nix paths
    resolved_exe = shutil.which(cmd[0]) or cmd[0]
    try:
        exe_parent = str(Path(resolved_exe).resolve().parent)
    except OSError:
        exe_parent = ""
    work_str = str(work_dir.resolve()) if work_dir is not None else ""
    if exe_parent and not any(
        exe_parent == p or exe_parent.startswith(p.rstrip("/") + "/")
        for p in bound_ro
    ):
        if not work_str or (
            exe_parent != work_str and not exe_parent.startswith(work_str + "/")
        ):
            if os.path.isdir(exe_parent):
                argv.extend(["--ro-bind", exe_parent, exe_parent])
                bound_ro.add(exe_parent)

    for ro_p in extra_ro_paths:
        ro_str = str(ro_p.resolve())
        if os.path.exists(ro_str) and ro_str not in bound_ro:
            argv.extend(["--ro-bind", ro_str, ro_str])
            bound_ro.add(ro_str)

    if work_str:
        argv.extend(["--bind", work_str, work_str, "--chdir", work_str])

    argv.append("--")
    argv.extend(cmd)
    return argv


def _build_firejail_argv(
    firejail_bin: str,
    cmd: list[str],
    *,
    work_dir: Path | None = None,
    timeout: float = 30.0,
) -> list[str]:
    argv: list[str] = [
        firejail_bin,
        "--quiet",
        "--noprofile",
        "--net=none",
        "--private-dev",
        "--noroot",
        "--nogroups",
        "--nonewprivs",
        "--ipc-namespace",
        "--caps.drop=all",
        "--seccomp",
        f"--timeout={_format_firejail_timeout(timeout)}",
        "--private-etc=fonts,ld.so.cache,ld.so.conf,ld.so.conf.d,alternatives,localtime",
        "--read-only=/",
        "--blacklist=/root",
    ]
    work_str = str(work_dir.resolve()) if work_dir is not None else ""
    # `--private-tmp` mounts an empty tmpfs over /tmp, which would hide a job
    # directory created under /tmp (the default for tempfile). Only enable it when
    # the job directory lives elsewhere (or when probing without a job directory).
    if not work_str or not any(
        work_str == p or work_str.startswith(p + "/") for p in ("/tmp", "/var/tmp")
    ):
        argv.append("--private-tmp")
    if work_str:
        # `--read-only=/` also covers the job directory; re-open it for writing.
        argv.append(f"--read-write={work_str}")
        argv.append(f"--private={work_str}")
    argv.append("--")
    argv.extend(cmd)
    return argv


def _probe_bwrap(bwrap_bin: str | None = None) -> bool:
    global _CACHED_BWRAP_OK
    if bwrap_bin is None and _CACHED_BWRAP_OK is not None:
        return _CACHED_BWRAP_OK
    resolved = bwrap_bin or find_bwrap_binary()
    if not resolved:
        if bwrap_bin is None:
            _CACHED_BWRAP_OK = False
        return False
    probe_exe = shutil.which("true") or sys.executable
    probe_cmd = [probe_exe] if probe_exe != sys.executable else [sys.executable, "-c", ""]
    try:
        argv = _build_bwrap_argv(resolved, probe_cmd)
        proc = subprocess.run(
            argv,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5.0,
            check=False,
        )
        ok = proc.returncode == 0
    except Exception:
        ok = False
    if bwrap_bin is None:
        _CACHED_BWRAP_OK = ok
    return ok


def _probe_firejail(firejail_bin: str | None = None) -> bool:
    global _CACHED_FIREJAIL_OK
    if firejail_bin is None and _CACHED_FIREJAIL_OK is not None:
        return _CACHED_FIREJAIL_OK
    resolved = firejail_bin or find_firejail_binary()
    if not resolved:
        if firejail_bin is None:
            _CACHED_FIREJAIL_OK = False
        return False
    probe_exe = shutil.which("true") or sys.executable
    probe_cmd = [probe_exe] if probe_exe != sys.executable else [sys.executable, "-c", ""]
    try:
        argv = _build_firejail_argv(resolved, probe_cmd)
        proc = subprocess.run(
            argv,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5.0,
            check=False,
        )
        ok = proc.returncode == 0
    except Exception:
        ok = False
    if firejail_bin is None:
        _CACHED_FIREJAIL_OK = ok
    return ok


def detect_sandbox_backend(
    *,
    mode: str | None = None,
    bwrap_bin: str | None = None,
    firejail_bin: str | None = None,
    tini_bin: str | None = None,
) -> str:
    """Detect the strongest working subprocess isolation backend for this host.

    Tier order in 'auto' mode (designed for Sailfish OS + user-space Nix):
      1. 'bwrap'    — bubblewrap (--unshare-all incl. net/pid, --die-with-parent, RO /nix/store, RW job dir)
      2. 'firejail' — Sailfish host setuid firejail (--net=none, --private, --seccomp, --caps.drop=all)
      3. 'tini'     — tini subreaper (-s -g -p SIGTERM) + PR_SET_NO_NEW_PRIVS + rlimits + pgid teardown
      4. 'basic'    — process group + PR_SET_NO_NEW_PRIVS + rlimits + pgid teardown
    """
    global _CACHED_SANDBOX_BACKEND
    eff_mode = (mode or os.environ.get("RKLLM_SANDBOX_MODE") or "auto").strip().lower()
    if eff_mode == "none":
        return "basic"
    if eff_mode in ("bwrap", "firejail", "tini", "basic"):
        return eff_mode

    custom_bins = (bwrap_bin is not None or firejail_bin is not None or tini_bin is not None)
    with _PROBE_LOCK:
        if not custom_bins and _CACHED_SANDBOX_BACKEND is not None:
            return _CACHED_SANDBOX_BACKEND
        if _probe_bwrap(bwrap_bin):
            chosen = "bwrap"
        elif _probe_firejail(firejail_bin):
            chosen = "firejail"
        elif (tini_bin or find_tini_binary()) is not None:
            chosen = "tini"
        else:
            chosen = "basic"
        if not custom_bins:
            _CACHED_SANDBOX_BACKEND = chosen
            logger.info("Subprocess sandbox backend selected: %s", chosen)
        return chosen


def _compute_rlimits(
    *,
    cpu_seconds: int | None,
    max_fsize_bytes: int | None,
    max_nofile: int | None,
    memory_limit_bytes: int | None,
) -> list[tuple[int, tuple[int, int]]]:
    limits: list[tuple[int, tuple[int, int]]] = []

    def _clamp(res_id: int, target: int) -> None:
        if target <= 0:
            return
        try:
            _cur_soft, cur_hard = resource.getrlimit(res_id)
            if cur_hard == resource.RLIM_INFINITY:
                bound = target
            else:
                bound = min(target, cur_hard)
            if bound > 0:
                limits.append((res_id, (bound, bound)))
        except (OSError, ValueError):
            pass

    if cpu_seconds is not None:
        _clamp(resource.RLIMIT_CPU, int(cpu_seconds))
    if max_fsize_bytes is not None:
        _clamp(resource.RLIMIT_FSIZE, int(max_fsize_bytes))
    if max_nofile is not None:
        _clamp(resource.RLIMIT_NOFILE, int(max_nofile))
    if memory_limit_bytes is not None:
        _clamp(resource.RLIMIT_AS, int(memory_limit_bytes))
    return limits


def _make_preexec_fn(
    *,
    rlimits: list[tuple[int, tuple[int, int]]],
    no_new_privs: bool,
):
    prctl_fn = _LIBC_PRCTL if no_new_privs else None
    frozen_limits = tuple(rlimits)
    if not frozen_limits and prctl_fn is None:
        return None

    def _apply_child_hardening() -> None:
        for res_id, pair in frozen_limits:
            try:
                resource.setrlimit(res_id, pair)
            except (OSError, ValueError):
                pass
        if prctl_fn is not None:
            try:
                prctl_fn(_PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0)
            except Exception:
                pass

    return _apply_child_hardening


def _collect_session_and_descendant_pids(root_pid: int) -> list[int]:
    """Return all live PIDs belonging to root_pid's session or descendant tree (Linux /proc)."""
    if root_pid <= 0:
        return []
    self_pid = os.getpid()
    proc_root = Path("/proc")
    if not proc_root.is_dir():
        return [root_pid]

    children_by_ppid: dict[int, list[int]] = {}
    session_pids: set[int] = set()
    try:
        for entry in os.scandir(proc_root):
            if not entry.name.isdigit():
                continue
            pid = int(entry.name)
            if pid == self_pid:
                continue
            try:
                stat_text = (proc_root / entry.name / "stat").read_text(
                    encoding="ascii", errors="ignore"
                )
            except OSError:
                continue
            rparen = stat_text.rfind(")")
            if rparen == -1:
                continue
            fields = stat_text[rparen + 2 :].split()
            if len(fields) < 4:
                continue
            try:
                ppid = int(fields[1])
                sid = int(fields[3])
            except ValueError:
                continue
            children_by_ppid.setdefault(ppid, []).append(pid)
            if sid == root_pid:
                session_pids.add(pid)
    except OSError:
        return [root_pid]

    found: set[int] = set(session_pids)
    queue: list[int] = [root_pid]
    while queue:
        cur = queue.pop()
        if cur != self_pid:
            found.add(cur)
        for child in children_by_ppid.get(cur, ()):
            if child not in found and child != self_pid:
                found.add(child)
                queue.append(child)
    found.discard(self_pid)
    # Order descendants before root_pid so children are killed before a tini subreaper
    descendants = [p for p in found if p != root_pid]
    if root_pid in found:
        descendants.append(root_pid)
    return descendants


def _kill_process_group(pgid: int, sig: int) -> None:
    if pgid <= 0:
        return
    try:
        if pgid == os.getpgrp():
            return
    except OSError:
        pass
    try:
        os.killpg(pgid, sig)
    except (ProcessLookupError, PermissionError, OSError):
        pass


def _terminate_process_tree(root_pid: int, sig: int) -> None:
    """Signal every process and process group in root_pid's session and descendant tree."""
    if root_pid <= 0:
        return
    self_pgrp = 0
    try:
        self_pgrp = os.getpgrp()
    except OSError:
        pass
    pids = _collect_session_and_descendant_pids(root_pid)
    pgids: list[int] = []
    seen_pgids: set[int] = set()
    for pid in pids:
        try:
            pg = os.getpgid(pid)
            if pg > 0 and pg != self_pgrp and pg not in seen_pgids:
                seen_pgids.add(pg)
                pgids.append(pg)
        except OSError:
            pass
    # Signal descendant process groups and PIDs first, then root_pid's own process group
    for pg in pgids:
        if pg != root_pid:
            _kill_process_group(pg, sig)
    for pid in pids:
        if pid != root_pid:
            try:
                os.kill(pid, sig)
            except (ProcessLookupError, PermissionError, OSError):
                pass
    _kill_process_group(root_pid, sig)
    try:
        os.kill(root_pid, sig)
    except (ProcessLookupError, PermissionError, OSError):
        pass


def run_isolated_subprocess(
    cmd: list[str],
    *,
    input_bytes: bytes | None = None,
    timeout: float = 30.0,
    env: dict[str, str] | None = None,
    cwd: str | Path | None = None,
    work_dir: str | Path | None = None,
    extra_ro_paths: tuple[Path, ...] = (),
    isolation_mode: str | None = None,
    use_tini: bool = True,
    bwrap_bin: str | None = None,
    firejail_bin: str | None = None,
    tini_bin: str | None = None,
    max_fsize_bytes: int | None = DEFAULT_RLIMIT_FSIZE_BYTES,
    max_nofile: int | None = DEFAULT_RLIMIT_NOFILE,
    memory_limit_bytes: int | None = None,
    max_stdout_bytes: int | None = None,
    max_stderr_bytes: int | None = DEFAULT_MAX_STDERR_BYTES,
    grace_seconds: float = 1.0,
    kill_pg_on_exit: bool = True,
    require_sandbox: bool = False,
) -> SubprocessResult:
    """Run an external tool inside the strongest available Sailfish/Nix sandbox.

    Tier order (auto):
      1. bubblewrap (`bwrap --unshare-all --die-with-parent --cap-drop ALL --clearenv ...`)
         when user namespaces are supported and `work_dir` is provided.
      2. host `firejail` (`--noprofile --net=none --seccomp --caps.drop=all ...`)
         when user namespaces are unavailable (e.g. hardened Sailfish kernel).
      3. `tini -s -g -p SIGTERM` subreaper wrapper (when `use_tini=True`).
      4. basic process-group isolation.

    In all tiers, scrubs environment variables to a safe allowlist (preventing
    server secret leakage), applies precomputed `resource.setrlimit` caps,
    `PR_SET_NO_NEW_PRIVS` (except on setuid firejail, which sets NO_NEW_PRIVS
    itself), `start_new_session=True`, unlinked temp files for stdin/stdout/stderr
    with bounded output caps, and unconditional session + descendant tree teardown.

    Fail-closed semantics: when `isolation_mode` (or `RKLLM_SANDBOX_MODE`)
    explicitly requests `bwrap` or `firejail`, a missing binary or a missing
    `work_dir` raises `FileConvertError` instead of silently weakening to tini/basic.
    With `require_sandbox=True` the call also refuses to run unless the resolved
    backend is a real sandbox (`bwrap` or `firejail`).
    """
    if not cmd:
        raise FileConvertError("Empty subprocess command.", status_code=500)

    work_path = Path(work_dir) if work_dir is not None else None
    backend = detect_sandbox_backend(
        mode=isolation_mode,
        bwrap_bin=bwrap_bin,
        firejail_bin=firejail_bin,
        tini_bin=tini_bin,
    )

    requested_mode = (
        (isolation_mode or os.environ.get("RKLLM_SANDBOX_MODE") or "auto")
        .strip()
        .lower()
    )
    explicit_sandbox = requested_mode in ("bwrap", "firejail")

    sanitized_env = _build_sanitized_env(env)
    argv = list(cmd)
    used_tini = False
    actual_backend = "basic"
    apply_no_new_privs = True

    if backend == "bwrap":
        resolved_bwrap = bwrap_bin or find_bwrap_binary()
        if work_path is not None and resolved_bwrap:
            argv = _build_bwrap_argv(
                resolved_bwrap,
                cmd,
                work_dir=work_path,
                extra_ro_paths=extra_ro_paths,
                env=sanitized_env,
            )
            actual_backend = "bwrap"
        elif explicit_sandbox:
            raise FileConvertError(
                "Sandbox mode 'bwrap' was requested but "
                + (
                    "the 'bwrap' binary is not available."
                    if not resolved_bwrap
                    else "this call has no job work_dir to bind."
                )
                + " Refusing to run unsandboxed.",
                status_code=503,
            )
    elif backend == "firejail":
        resolved_fj = firejail_bin or find_firejail_binary()
        if work_path is not None and resolved_fj:
            argv = _build_firejail_argv(
                resolved_fj, cmd, work_dir=work_path, timeout=timeout
            )
            actual_backend = "firejail"
            # Host firejail on Sailfish is setuid-root; setting NO_NEW_PRIVS before
            # exec would break its setuid transition (firejail itself drops root and
            # enables NO_NEW_PRIVS before running the target binary).
            apply_no_new_privs = False
        elif explicit_sandbox:
            raise FileConvertError(
                "Sandbox mode 'firejail' was requested but "
                + (
                    "the 'firejail' binary is not available."
                    if not resolved_fj
                    else "this call has no job work_dir to bind."
                )
                + " Refusing to run unsandboxed.",
                status_code=503,
            )

    if actual_backend == "basic" and use_tini:
        resolved_tini = tini_bin if tini_bin is not None else find_tini_binary()
        if resolved_tini:
            argv = [resolved_tini, "-s", "-g", "-p", "SIGTERM", "--", *argv]
            used_tini = True
            actual_backend = "tini"

    if require_sandbox and actual_backend not in ("bwrap", "firejail"):
        raise FileConvertError(
            "This operation requires a real process sandbox (bubblewrap or firejail), "
            f"but only '{actual_backend}' isolation is available. Install/enable "
            "bubblewrap (user namespaces) or, if you accept the risk, opt in "
            "explicitly with RKLLM_SANDBOX_MODE=tini (or basic/none).",
            status_code=503,
        )

    eff_fsize = max_fsize_bytes
    if max_stdout_bytes is not None and max_stdout_bytes > 0:
        cap = max_stdout_bytes + 4096
        eff_fsize = cap if eff_fsize is None else min(eff_fsize, cap)

    rlimits = _compute_rlimits(
        cpu_seconds=max(5, int(timeout) + 5) if timeout and timeout > 0 else None,
        max_fsize_bytes=eff_fsize,
        max_nofile=max_nofile,
        memory_limit_bytes=memory_limit_bytes,
    )
    preexec_fn = _make_preexec_fn(
        rlimits=rlimits,
        no_new_privs=apply_no_new_privs,
    )

    with (
        tempfile.TemporaryFile() as stdout_f,
        tempfile.TemporaryFile() as stderr_f,
    ):
        stdin_f = None
        if input_bytes is not None:
            stdin_f = tempfile.TemporaryFile()
            stdin_f.write(input_bytes)
            stdin_f.flush()
            stdin_f.seek(0)
        try:
            try:
                proc = subprocess.Popen(
                    argv,
                    stdin=stdin_f if stdin_f is not None else subprocess.DEVNULL,
                    stdout=stdout_f,
                    stderr=stderr_f,
                    env=sanitized_env,
                    cwd=str(cwd) if cwd is not None else None,
                    start_new_session=True,
                    preexec_fn=preexec_fn,
                    close_fds=True,
                )
            except FileNotFoundError as exc:
                raise FileConvertError(
                    f"Required external executable not found: {argv[0]}",
                    status_code=500,
                ) from exc
            except OSError as exc:
                raise FileConvertError(
                    f"Failed to spawn external tool '{argv[0]}': {exc}",
                    status_code=500,
                ) from exc

            root_pid = proc.pid
            timed_out = False
            try:
                try:
                    proc.wait(timeout=timeout)
                except subprocess.TimeoutExpired:
                    timed_out = True
                    _terminate_process_tree(root_pid, signal.SIGTERM)
                    try:
                        proc.wait(timeout=max(0.1, grace_seconds))
                    except subprocess.TimeoutExpired:
                        _terminate_process_tree(root_pid, signal.SIGKILL)
                        try:
                            proc.wait(timeout=5.0)
                        except subprocess.TimeoutExpired:
                            proc.kill()
                            proc.wait()
                except BaseException:
                    _terminate_process_tree(root_pid, signal.SIGTERM)
                    try:
                        proc.wait(timeout=max(0.1, min(0.5, grace_seconds)))
                    except subprocess.TimeoutExpired:
                        _terminate_process_tree(root_pid, signal.SIGKILL)
                        proc.wait()
                    raise
            finally:
                if kill_pg_on_exit:
                    _terminate_process_tree(root_pid, signal.SIGKILL)
                if proc.poll() is None:
                    try:
                        proc.kill()
                        proc.wait(timeout=2.0)
                    except Exception:
                        pass

            stdout_f.seek(0)
            if max_stdout_bytes is not None and max_stdout_bytes > 0:
                stdout = stdout_f.read(max_stdout_bytes + 1)
                if len(stdout) > max_stdout_bytes:
                    raise FileConvertError(
                        f"Subprocess stdout exceeded maximum size ({max_stdout_bytes} bytes).",
                        status_code=413,
                    )
            else:
                stdout = stdout_f.read()

            stderr_f.seek(0)
            if max_stderr_bytes is not None and max_stderr_bytes > 0:
                stderr = stderr_f.read(max_stderr_bytes)
            else:
                stderr = stderr_f.read()
        finally:
            if stdin_f is not None:
                stdin_f.close()

    return SubprocessResult(
        returncode=int(proc.returncode if proc.returncode is not None else -1),
        stdout=stdout,
        stderr=stderr,
        timed_out=timed_out,
        used_tini=used_tini,
        isolation_backend=actual_backend,
    )


def _sniff_isobmff_brands(head: bytes) -> set[str]:
    """Extract major + compatible 4-byte brands from an ISO Base Media File Format ftyp box."""
    if len(head) < 12 or head[4:8] != b"ftyp":
        return set()
    box_size = int.from_bytes(head[0:4], "big")
    limit = min(len(head), box_size if box_size >= 12 else 64, 128)
    brands: set[str] = set()
    major = head[8:12].decode("ascii", errors="ignore").lower()
    if major:
        brands.add(major)
    for off in range(16, limit - 3, 4):
        b = head[off : off + 4].decode("ascii", errors="ignore").lower()
        if b:
            brands.add(b)
    return brands


def _sniff_office_zip_format(raw_bytes: bytes, suffix: str) -> str | None:
    """Identify Office / OpenDocument format from ZIP archive contents."""
    if not raw_bytes.startswith((b"PK\x03\x04", b"PK\x05\x06")):
        return None
    if suffix in _OFFICE_ZIP_EXTENSIONS:
        return suffix.lstrip(".")
    try:
        with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
            names = set(zf.namelist()[:200])
    except Exception:
        return None
    if "word/document.xml" in names:
        return "docx"
    if "xl/workbook.xml" in names or any(
        n.startswith("xl/worksheets/sheet") for n in names
    ):
        return "xlsx"
    if "ppt/presentation.xml" in names or any(
        n.startswith("ppt/slides/slide") for n in names
    ):
        return "pptx"
    if "content.xml" in names and "mimetype" in names:
        try:
            with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
                with zf.open("mimetype") as fp:
                    mt = fp.read(256).decode("ascii", errors="ignore").strip().lower()
            if "text" in mt:
                return "odt"
            if "spreadsheet" in mt:
                return "ods"
            if "presentation" in mt:
                return "odp"
        except Exception:
            return "odt"
    return None


def _is_likely_text(raw_bytes: bytes) -> bool:
    sample = raw_bytes[:4096]
    if not sample:
        return True
    if b"\x00" in sample:
        return False
    try:
        sample.decode("utf-8")
        return True
    except UnicodeDecodeError:
        for trim in (1, 2, 3):
            try:
                sample[:-trim].decode("utf-8")
                return True
            except UnicodeDecodeError:
                continue
        return False


def sniff_file_format(
    raw_bytes: bytes,
    *,
    filename: str = "",
    mime_type: str = "",
    magic_only: bool = False,
) -> SniffedFile:
    """Identify true file kind/format by inspecting magic bytes first, then metadata.

    With `magic_only=True` the filename extension and MIME type are never used,
    neither to refine a magic match nor as a fallback (use for security gates).
    """
    head = raw_bytes[:1024]
    if magic_only:
        filename = ""
        mime_type = ""
    suffix = Path(filename).suffix.lower() if filename else ""
    mt = (mime_type or "").split(";", 1)[0].strip().lower()

    if not head:
        return SniffedFile(kind="binary", format="empty")

    # --- Raster image magic bytes (checked before trusting file extensions!) ---
    if head.startswith(b"\xff\xd8\xff"):
        return SniffedFile(
            kind="image", format="jpeg", imagemagick_coder="jpeg", mime_hint="image/jpeg"
        )
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return SniffedFile(
            kind="image", format="png", imagemagick_coder="png", mime_hint="image/png"
        )
    if head.startswith((b"GIF87a", b"GIF89a")):
        return SniffedFile(
            kind="image", format="gif", imagemagick_coder="gif", mime_hint="image/gif"
        )
    if len(head) >= 12 and head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return SniffedFile(
            kind="image", format="webp", imagemagick_coder="webp", mime_hint="image/webp"
        )
    # JPEG XL bare codestream (0xFF 0x0A) or ISOBMFF container
    if head.startswith(b"\xff\x0a") or head.startswith(
        b"\x00\x00\x00\x0cJXL \r\n\x87\n"
    ):
        return SniffedFile(
            kind="image", format="jxl", imagemagick_coder="jxl", mime_hint="image/jxl"
        )
    # ISOBMFF containers: AVIF / HEIC / HEIF / JPEG 2000
    if len(head) >= 12 and head[4:8] == b"ftyp":
        brands = _sniff_isobmff_brands(head)
        if brands & {"avif", "avis"}:
            return SniffedFile(
                kind="image",
                format="avif",
                imagemagick_coder="avif",
                mime_hint="image/avif",
            )
        if brands & {
            "heic",
            "heix",
            "hevc",
            "hevx",
            "mif1",
            "msf1",
            "heim",
            "heis",
            "hevm",
            "hevs",
        }:
            return SniffedFile(
                kind="image",
                format="heic",
                imagemagick_coder="heic",
                mime_hint="image/heic",
            )
        if brands & {"jp2 ", "jpx ", "jpm "}:
            return SniffedFile(
                kind="image",
                format="jp2",
                imagemagick_coder="jp2",
                mime_hint="image/jp2",
            )
    if head.startswith(b"\x00\x00\x00\x0cjP  \r\n\x87\n") or head.startswith(
        b"\xff\x4f\xff\x51"
    ):
        return SniffedFile(
            kind="image", format="jp2", imagemagick_coder="jp2", mime_hint="image/jp2"
        )
    if head.startswith(b"BM") and len(raw_bytes) >= 26:
        return SniffedFile(
            kind="image", format="bmp", imagemagick_coder="bmp", mime_hint="image/bmp"
        )
    if head.startswith((b"II*\x00", b"MM\x00*")):
        # Camera-RAW coders are not allowed by the ImageMagick policy, so TIFF-based
        # containers (DNG/CR2/NEF/...) are always decoded through the TIFF coder.
        return SniffedFile(
            kind="image", format="tiff", imagemagick_coder="tiff", mime_hint="image/tiff"
        )
    if head.startswith((b"\x00\x00\x01\x00", b"\x00\x00\x02\x00")):
        return SniffedFile(
            kind="image",
            format="ico",
            imagemagick_coder="ico",
            mime_hint="image/x-icon",
        )
    if head.startswith(b"8BPS"):
        return SniffedFile(
            kind="image",
            format="psd",
            imagemagick_coder="psd",
            mime_hint="image/vnd.adobe.photoshop",
        )
    if head.startswith(b"\x76\x2f\x31\x01"):
        return SniffedFile(
            kind="image", format="exr", imagemagick_coder="exr", mime_hint="image/x-exr"
        )
    if head.startswith(b"qoif"):
        return SniffedFile(
            kind="image", format="qoi", imagemagick_coder="qoi", mime_hint="image/qoi"
        )

    # --- SVG detection (strictly flagged as blocked for ImageMagick rasterization) ---
    svg_probe = _XML_COMMENT_RE.sub(b"", raw_bytes[:4096]).lstrip(
        b"\xef\xbb\xbf \t\r\n"
    ).lower()
    if (
        svg_probe.startswith(b"<svg")
        or b"<svg" in svg_probe[:2048]
        and (svg_probe.startswith(b"<?xml") or b"<!doctype svg" in svg_probe[:1024])
        or b"<!doctype svg" in svg_probe[:1024]
    ):
        return SniffedFile(
            kind="image",
            format="svg",
            imagemagick_coder=None,
            mime_hint="image/svg+xml",
        )
    stripped_lower = head.lstrip(b"\xef\xbb\xbf \t\r\n").lower()

    # --- Document magic bytes ---
    if b"%PDF-" in head:
        return SniffedFile(
            kind="document", format="pdf", mime_hint="application/pdf"
        )
    if head.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        fmt = (
            suffix.lstrip(".")
            if suffix in (".doc", ".xls", ".ppt", ".pps", ".pub", ".vsd")
            else "ole2"
        )
        return SniffedFile(
            kind="document", format=fmt, mime_hint="application/x-ole-storage"
        )
    if stripped_lower.startswith(b"{\\rtf"):
        return SniffedFile(
            kind="document", format="rtf", mime_hint="application/rtf"
        )
    zip_office = _sniff_office_zip_format(raw_bytes, suffix)
    if zip_office is not None:
        return SniffedFile(kind="document", format=zip_office)
    if (
        stripped_lower.startswith(b"<!doctype html")
        or stripped_lower.startswith(b"<html")
        or suffix in (".html", ".htm")
        or mt == "text/html"
    ):
        return SniffedFile(kind="document", format="html", mime_hint="text/html")

    # --- Fallback to extension / MIME hints ---
    if suffix == ".svg" or mt == "image/svg+xml":
        return SniffedFile(
            kind="image",
            format="svg",
            imagemagick_coder=None,
            mime_hint="image/svg+xml",
        )
    if suffix in _RASTER_EXTENSIONS_TO_FORMAT:
        fmt, coder = _RASTER_EXTENSIONS_TO_FORMAT[suffix]
        return SniffedFile(kind="image", format=fmt, imagemagick_coder=coder)
    if suffix in _LIBREOFFICE_DOC_EXTENSIONS:
        return SniffedFile(kind="document", format=suffix.lstrip("."))
    if mt.startswith("image/"):
        sub = mt.split("/", 1)[1].split("+", 1)[0]
        if sub == "jpg":
            sub = "jpeg"
        coder = sub if sub in _SAFE_IMAGEMAGICK_CODERS else None
        return SniffedFile(
            kind="image", format=sub, imagemagick_coder=coder, mime_hint=mt
        )
    if mt.startswith("audio/"):
        return SniffedFile(kind="audio", format=mt.split("/", 1)[1], mime_hint=mt)
    if _is_likely_text(raw_bytes):
        return SniffedFile(kind="text", format="text", mime_hint="text/plain")
    return SniffedFile(
        kind="binary", format="binary", mime_hint="application/octet-stream"
    )


def is_supported_raster_image(
    raw_bytes: bytes,
    *,
    filename: str = "",
    mime_type: str = "",
    magic_only: bool = False,
) -> bool:
    """Return True when the payload is a supported raster image (blocking SVG and non-images)."""
    sniffed = sniff_file_format(
        raw_bytes, filename=filename, mime_type=mime_type, magic_only=magic_only
    )
    return sniffed.kind == "image" and sniffed.format != "svg"


def convert_image_bytes_to_png(
    image_bytes: bytes,
    *,
    max_dim: int | None = None,
    timeout: float = DEFAULT_IMAGEMAGICK_TIMEOUT_S,
    max_output_bytes: int = DEFAULT_IMAGEMAGICK_MAX_OUTPUT_BYTES,
    magick_bin: str | None = None,
    tini_bin: str | None = None,
) -> bytes:
    """Transcode an image (e.g. JPEG XL, AVIF, HEIC, TIFF, RAW) to PNG via hardened ImageMagick.

    Runs inside a per-job sandboxed temp directory (`bwrap` -> `firejail` -> `tini`)
    with a restrictive policy.xml (blocking SVG/MVG/MSL/URL/HTTP/PDF/PS/@-files and
    bounding memory/pixels/time) and rlimits + process-group teardown.
    """
    if not image_bytes:
        raise FileConvertError("Image payload is empty.", status_code=400)

    sniffed = sniff_file_format(image_bytes)
    if sniffed.format == "svg":
        raise FileConvertError(
            "SVG images are blocked for security reasons.", status_code=400
        )
    if sniffed.kind in ("document", "audio"):
        raise FileConvertError(
            f"Expected an image file, but detected {sniffed.kind} format '{sniffed.format}'.",
            status_code=400,
        )

    coder = (
        sniffed.imagemagick_coder
        if sniffed.imagemagick_coder in _SAFE_IMAGEMAGICK_CODERS
        else None
    )
    if coder is None:
        raise FileConvertError(
            f"Unsupported or unrecognized raster image format '{sniffed.format}'.",
            status_code=415,
        )

    im_bin = magick_bin or find_imagemagick_binary()
    if not im_bin:
        fmt_label = sniffed.format if sniffed.kind == "image" else "unknown"
        raise FileConvertError(
            f"Image format '{fmt_label}' is not natively supported by Pillow and "
            "ImageMagick ('magick'/'convert') is not installed.",
            status_code=415,
        )

    with tempfile.TemporaryDirectory(prefix="rkllm-im-") as tmpdir:
        tmp_path = Path(tmpdir)
        (tmp_path / "policy.xml").write_text(
            _HARDENED_IMAGEMAGICK_POLICY_XML, encoding="utf-8"
        )
        in_path = tmp_path / "input.bin"
        out_path = tmp_path / "output.png"
        in_path.write_bytes(image_bytes)

        # Always select frame [0] and explicit allowlisted coder prefix so animated
        # containers cannot explode memory and ImageMagick never auto-detects unsafe coders.
        input_spec = f"{coder}:{in_path}[0]"
        cmd = [
            im_bin,
            "-limit",
            "memory",
            "256MiB",
            "-limit",
            "map",
            "512MiB",
            "-limit",
            "disk",
            "512MiB",
            "-limit",
            "area",
            "128MP",
            "-limit",
            "width",
            "16384",
            "-limit",
            "height",
            "16384",
            "-limit",
            "time",
            str(max(1, int(timeout))),
            "-limit",
            "thread",
            "2",
            input_spec,
            "-auto-orient",
            "-strip",
        ]
        if max_dim is not None and max_dim > 0:
            dim = int(max_dim)
            cmd.extend(["-resize", f"{dim}x{dim}>"])
        cmd.append(f"PNG:{out_path}")

        env = {
            "MAGICK_CONFIGURE_PATH": tmpdir,
            "MAGICK_TEMPORARY_PATH": tmpdir,
            "TMPDIR": tmpdir,
        }

        res = run_isolated_subprocess(
            cmd,
            timeout=timeout,
            env=env,
            cwd=tmpdir,
            work_dir=tmpdir,
            use_tini=True,
            tini_bin=tini_bin,
            max_fsize_bytes=max(max_output_bytes * 2, 64 * 1024 * 1024),
            kill_pg_on_exit=True,
        )

        if res.timed_out:
            raise FileConvertError(
                f"ImageMagick timed out after {timeout:.0f}s decoding '{sniffed.format}'.",
                status_code=504,
            )
        if res.returncode != 0 or not out_path.is_file():
            err_msg = (
                (res.stderr or res.stdout).decode("utf-8", errors="replace").strip()
            )
            err_msg = (
                err_msg.splitlines()[0] if err_msg else f"exit code {res.returncode}"
            )
            raise FileConvertError(
                f"ImageMagick failed to decode '{sniffed.format}' image: {err_msg}",
                status_code=400,
            )

        out_size = out_path.stat().st_size
        if out_size <= 0:
            raise FileConvertError(
                "ImageMagick produced an empty PNG output.", status_code=400
            )
        if out_size > max_output_bytes:
            raise FileConvertError(
                f"Decoded PNG exceeds safety limit ({max_output_bytes} bytes).",
                status_code=413,
            )
        png_bytes = out_path.read_bytes()
        if not png_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
            raise FileConvertError(
                "ImageMagick output is not a valid PNG.", status_code=500
            )
        return png_bytes


def convert_document_with_libreoffice(
    raw_bytes: bytes,
    *,
    filename: str = "document",
    target_format: str = "txt:Text (encoded):UTF8",
    timeout: float = DEFAULT_LIBREOFFICE_TIMEOUT_S,
    max_output_bytes: int = DEFAULT_LIBREOFFICE_MAX_OUTPUT_BYTES,
    soffice_bin: str | None = None,
    tini_bin: str | None = None,
) -> tuple[bytes, str]:
    """Convert an Office/OpenDocument/RTF file headlessly via LibreOffice.

    Uses a per-invocation isolated UserInstallation profile + HOME/XDG/TMPDIR,
    serializes execution behind a semaphore to protect unified RAM, and runs
    inside the strongest available sandbox (`bwrap` -> `firejail` -> `tini`)
    with unconditional process-group teardown so soffice.bin never becomes a ghost.
    """
    if not raw_bytes:
        raise FileConvertError("Document payload is empty.", status_code=400)

    lo_bin = soffice_bin or find_libreoffice_binary()
    if not lo_bin:
        raise FileConvertError(
            "LibreOffice ('soffice') is not installed to convert this document format.",
            status_code=415,
        )

    sniffed = sniff_file_format(raw_bytes, filename=filename)
    ext = Path(filename).suffix.lower() if filename else ""
    if not ext or not ext.startswith(".") or len(ext) > 12 or not ext[1:].isalnum():
        ext = f".{sniffed.format}" if sniffed.format.isalnum() else ".bin"

    # LibreOffice parses complex untrusted formats; demand a real sandbox unless the
    # operator explicitly opted in to weaker isolation via RKLLM_SANDBOX_MODE.
    env_mode = (os.environ.get("RKLLM_SANDBOX_MODE") or "").strip().lower()
    require_sandbox = env_mode not in ("tini", "none", "basic")

    with _LIBREOFFICE_SEMAPHORE:
        with tempfile.TemporaryDirectory(prefix="rkllm-lo-") as tmpdir:
            root = Path(tmpdir)
            in_dir = root / "in"
            out_dir = root / "out"
            profile_dir = root / "profile"
            home_dir = root / "home"
            xdg_cfg = root / "xdg-config"
            xdg_cache = root / "xdg-cache"
            sub_tmp = root / "tmp"
            for d in (
                in_dir,
                out_dir,
                profile_dir,
                home_dir,
                xdg_cfg,
                xdg_cache,
                sub_tmp,
            ):
                d.mkdir(parents=True, exist_ok=True)

            profile_user_dir = profile_dir / "user"
            profile_user_dir.mkdir(parents=True, exist_ok=True)
            (profile_user_dir / "registrymodifications.xcu").write_text(
                _HARDENED_LIBREOFFICE_REGISTRY_XCU, encoding="utf-8"
            )

            in_file = in_dir / f"input{ext}"
            in_file.write_bytes(raw_bytes)

            cmd = [
                lo_bin,
                "--headless",
                "--nologo",
                "--nodefault",
                "--nofirststartwizard",
                "--norestore",
                "--nolockcheck",
                f"-env:UserInstallation={profile_dir.as_uri()}",
                "--convert-to",
                target_format,
                "--outdir",
                str(out_dir),
                str(in_file),
            ]
            env = {
                "HOME": str(home_dir),
                "XDG_CONFIG_HOME": str(xdg_cfg),
                "XDG_CACHE_HOME": str(xdg_cache),
                "TMPDIR": str(sub_tmp),
                "SAL_USE_VCLPLUGIN": "svp",
                "LC_ALL": os.environ.get("LC_ALL") or "C.UTF-8",
            }

            res = run_isolated_subprocess(
                cmd,
                timeout=timeout,
                env=env,
                cwd=tmpdir,
                work_dir=tmpdir,
                use_tini=True,
                tini_bin=tini_bin,
                max_fsize_bytes=max(max_output_bytes * 2, 128 * 1024 * 1024),
                kill_pg_on_exit=True,
                require_sandbox=require_sandbox,
            )
            if res.timed_out:
                raise FileConvertError(
                    f"LibreOffice timed out after {timeout:.0f}s converting '{filename}'.",
                    status_code=504,
                )

            produced = sorted(
                p
                for p in out_dir.iterdir()
                if p.is_file() and not p.is_symlink() and not p.name.startswith(".")
            )
            if res.returncode != 0 or not produced:
                err_msg = (
                    (res.stderr or res.stdout).decode("utf-8", errors="replace").strip()
                )
                err_msg = (
                    err_msg.splitlines()[0]
                    if err_msg
                    else f"exit code {res.returncode}"
                )
                raise FileConvertError(
                    f"LibreOffice failed to convert '{filename}': {err_msg}",
                    status_code=400,
                )

            out_file = produced[0]
            out_size = out_file.stat().st_size
            if out_size > max_output_bytes:
                raise FileConvertError(
                    f"Converted document exceeds safety limit ({max_output_bytes} bytes).",
                    status_code=413,
                )
            return out_file.read_bytes(), out_file.name


def choose_libreoffice_target_format(filename: str, sniffed: SniffedFile) -> str:
    """Pick the highest-fidelity LibreOffice --convert-to target for text extraction."""
    ext = Path(filename).suffix.lower() if filename else ""
    if ext in _LIBREOFFICE_SPREADSHEET_EXTENSIONS or sniffed.format in (
        "xls",
        "xlsx",
        "ods",
    ):
        return "xlsx"
    if ext in _LIBREOFFICE_PRESENTATION_EXTENSIONS or sniffed.format in (
        "ppt",
        "pptx",
        "odp",
    ):
        return "pptx"
    return "txt:Text (encoded):UTF8"


def is_libreoffice_convertible(filename: str, sniffed: SniffedFile) -> bool:
    ext = Path(filename).suffix.lower() if filename else ""
    if ext in _LIBREOFFICE_DOC_EXTENSIONS:
        return True
    return sniffed.kind == "document" and sniffed.format in (
        "ole2",
        "doc",
        "xls",
        "ppt",
        "pps",
        "rtf",
        "docx",
        "xlsx",
        "pptx",
        "odt",
        "ods",
        "odp",
        "pub",
        "vsd",
        "vsdx",
        "wps",
        "wpd",
        "odg",
    )


def backend_tools_availability() -> dict[str, Any]:
    """Report which backend file-handling and sandboxing CLI tools are available."""
    return {
        "bubblewrap": find_bwrap_binary() is not None,
        "firejail": find_firejail_binary() is not None,
        "tini": find_tini_binary() is not None,
        "active_sandbox_backend": detect_sandbox_backend(),
        "imagemagick": find_imagemagick_binary() is not None,
        "libreoffice": find_libreoffice_binary() is not None,
        "pdftotext": shutil.which("pdftotext") is not None,
        "ffmpeg": shutil.which("ffmpeg") is not None,
        "exiftool": shutil.which("exiftool") is not None,
    }
