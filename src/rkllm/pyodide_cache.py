from pathlib import Path
import hashlib
import json
import os
import re
import threading
import urllib.request

PYODIDE_VERSION = "314.0.8"
PYODIDE_UPSTREAM_BASE = f"https://cdn.jsdelivr.net/pyodide/v{PYODIDE_VERSION}/full/"

# Exact SHA-256 checksums for pinned Pyodide 314.0.8 core assets.
PYODIDE_CORE_SHA256: dict[str, str] = {
    "pyodide.js": "d4e1e0f06c29162eadf0c3f323c746884242b257d1faa94760442a4ac929e9a1",
    "pyodide.mjs": "1bb8cc14f9405aaa7cd4e00c12edd0a8539de9cc026618d6ee5a9663f367dc70",
    "pyodide.asm.mjs": "22514b8be6980e28a02c8b1d6387ce8dfe666fc4edf8d547cff5dce29ff4d972",
    "pyodide.asm.wasm": "e14d49ceca9b4a0e274ea918f3a898de2d3880b6e5573a6cfe1a2267ecc70329",
    "python_stdlib.zip": "2bd3394a145bfbbe5bbc9d9d6ab9136abbb986c6fef6c142b3a2962227aa5c28",
    "pyodide-lock.json": "5dc2fc119108bc148c7457dc86e7675b5c87e1cafd420b9c34c1eaef7b36c010",
}

_SAFE_FILENAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,180}$")

DEFAULT_MAX_CACHE_BYTES = 500 * 1024 * 1024  # 500 MiB


class PyodideCacheError(Exception):
    def __init__(self, message: str, *, status_code: int = 404):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def guess_pyodide_media_type(filename: str) -> str:
    lower = filename.lower()
    if lower.endswith(".wasm"):
        return "application/wasm"
    if lower.endswith(".js") or lower.endswith(".mjs"):
        return "application/javascript; charset=utf-8"
    if lower.endswith(".json"):
        return "application/json; charset=utf-8"
    if lower.endswith(".zip") or lower.endswith(".whl"):
        return "application/zip"
    return "application/octet-stream"


def default_pyodide_cache_dir() -> Path:
    xdg = os.environ.get("XDG_CACHE_HOME")
    base = Path(xdg) if xdg else (Path.home() / ".cache")
    return base / "rkllm" / "pyodide" / PYODIDE_VERSION


class PyodideAssetCache:
    """SHA-256 verified pull-through disk cache for pinned Pyodide assets & wheels."""

    def __init__(
        self,
        cache_dir: Path | str | None = None,
        *,
        lockfile_path: Path | str | None = None,
        upstream_base: str = PYODIDE_UPSTREAM_BASE,
        max_cache_bytes: int = DEFAULT_MAX_CACHE_BYTES,
        core_hashes: dict[str, str] | None = None,
        fetcher=None,
    ):
        self.cache_dir = Path(cache_dir) if cache_dir else default_pyodide_cache_dir()
        self.lockfile_path = Path(lockfile_path) if lockfile_path else None
        self.upstream_base = upstream_base.rstrip("/") + "/"
        self.max_cache_bytes = max_cache_bytes
        self.core_hashes = dict(core_hashes or PYODIDE_CORE_SHA256)
        self._fetcher = fetcher or self._default_fetch
        self._meta_lock = threading.Lock()
        self._file_locks: dict[str, threading.Lock] = {}
        self._verified_stat: dict[Path, tuple[int, int, str]] = {}
        self._wheel_hashes: dict[str, str] | None = None

    def _lock_for(self, filename: str) -> threading.Lock:
        with self._meta_lock:
            lock = self._file_locks.get(filename)
            if lock is None:
                lock = threading.Lock()
                self._file_locks[filename] = lock
            return lock

    @staticmethod
    def _default_fetch(url: str, max_bytes: int) -> bytes:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "rkllm-cli/2.0 (+pyodide-cache)"},
        )
        with urllib.request.urlopen(req, timeout=60) as resp:
            if resp.status != 200:
                raise PyodideCacheError(
                    f"Upstream returned HTTP {resp.status} for {url}",
                    status_code=502,
                )
            chunks: list[bytes] = []
            total = 0
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    raise PyodideCacheError(
                        f"Asset exceeded cache quota ({max_bytes} bytes).",
                        status_code=502,
                    )
                chunks.append(chunk)
            return b"".join(chunks)

    def _verify_file(self, path: Path, expected_sha256: str) -> bool:
        expected_lower = expected_sha256.lower()
        try:
            st = path.stat()
        except OSError:
            return False
        if not path.is_file():
            return False
        cached = self._verified_stat.get(path)
        if cached == (st.st_size, st.st_mtime_ns, expected_lower):
            return True
        h = hashlib.sha256()
        with path.open("rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                h.update(chunk)
        ok = h.hexdigest().lower() == expected_lower
        if ok:
            self._verified_stat[path] = (st.st_size, st.st_mtime_ns, expected_lower)
        else:
            self._verified_stat.pop(path, None)
        return ok

    def _load_wheel_hashes(self) -> dict[str, str]:
        with self._meta_lock:
            if self._wheel_hashes is not None:
                return self._wheel_hashes
        lock_file = self._get_lockfile_path()
        try:
            data = json.loads(lock_file.read_text(encoding="utf-8"))
        except Exception as exc:
            raise PyodideCacheError(
                f"Invalid pyodide-lock.json: {exc}", status_code=500
            ) from exc
        hashes: dict[str, str] = {}
        for pkg in (data.get("packages") or {}).values():
            if not isinstance(pkg, dict):
                continue
            fname = pkg.get("file_name")
            sha = pkg.get("sha256")
            if (
                isinstance(fname, str)
                and isinstance(sha, str)
                and _SAFE_FILENAME_RE.match(fname)
            ):
                hashes[fname] = sha.lower()
        with self._meta_lock:
            self._wheel_hashes = hashes
            return hashes

    def _get_lockfile_path(self) -> Path:
        expected = self.core_hashes["pyodide-lock.json"]
        if self.lockfile_path and self._verify_file(self.lockfile_path, expected):
            return self.lockfile_path
        with self._lock_for("pyodide-lock.json"):
            return self._fetch_and_store("pyodide-lock.json", expected)

    def expected_sha256(self, filename: str) -> str | None:
        if not _SAFE_FILENAME_RE.match(filename) or ".." in filename:
            return None
        if filename in self.core_hashes:
            return self.core_hashes[filename]
        wheel_hashes = self._load_wheel_hashes()
        return wheel_hashes.get(filename)

    def _enforce_quota(self, incoming_bytes: int, keep_filename: str) -> None:
        if not self.cache_dir.is_dir():
            return
        entries: list[tuple[float, int, Path]] = []
        total = 0
        for p in self.cache_dir.iterdir():
            if not p.is_file() or p.name.endswith(".tmp"):
                continue
            try:
                st = p.stat()
            except OSError:
                continue
            total += st.st_size
            if p.name != keep_filename and p.name not in self.core_hashes:
                entries.append((st.st_mtime, st.st_size, p))
        if total + incoming_bytes <= self.max_cache_bytes:
            return
        entries.sort(key=lambda item: item[0])
        for _mtime, size, path in entries:
            try:
                path.unlink()
                total -= size
            except OSError:
                pass
            if total + incoming_bytes <= self.max_cache_bytes:
                break

    def _fetch_and_store(self, filename: str, expected_sha256: str) -> Path:
        target = self.cache_dir / filename
        if self._verify_file(target, expected_sha256):
            return target

        self.cache_dir.mkdir(parents=True, exist_ok=True)
        url = self.upstream_base + filename
        try:
            data = self._fetcher(url, self.max_cache_bytes)
        except PyodideCacheError:
            raise
        except Exception as exc:
            raise PyodideCacheError(
                f"Failed to fetch Pyodide asset '{filename}': {exc}",
                status_code=502,
            ) from exc

        actual = hashlib.sha256(data).hexdigest().lower()
        if actual != expected_sha256.lower():
            raise PyodideCacheError(
                f"SHA-256 mismatch for '{filename}': expected {expected_sha256}, got {actual}",
                status_code=502,
            )

        with self._meta_lock:
            self._enforce_quota(len(data), keep_filename=filename)
            tmp = (
                self.cache_dir
                / f".{filename}.{os.getpid()}.{threading.get_ident()}.tmp"
            )
            try:
                tmp.write_bytes(data)
                os.replace(tmp, target)
            except Exception:
                tmp.unlink(missing_ok=True)
                raise
            st = target.stat()
            self._verified_stat[target] = (st.st_size, st.st_mtime_ns, actual)
        return target

    def get_asset(self, filename: str) -> tuple[Path, str]:
        if not _SAFE_FILENAME_RE.match(filename) or ".." in filename:
            raise PyodideCacheError("Invalid Pyodide asset filename.", status_code=404)

        expected = self.expected_sha256(filename)
        if expected is None:
            raise PyodideCacheError(
                f"Pyodide asset '{filename}' is not in the pinned manifest.",
                status_code=404,
            )
        # Serve bundled Nix lockfile directly if present and verified
        if (
            filename == "pyodide-lock.json"
            and self.lockfile_path
            and self._verify_file(self.lockfile_path, expected)
        ):
            return self.lockfile_path, guess_pyodide_media_type(filename)

        with self._lock_for(filename):
            path = self._fetch_and_store(filename, expected)
            return path, guess_pyodide_media_type(filename)
