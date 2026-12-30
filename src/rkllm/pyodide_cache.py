from pathlib import Path
from urllib.parse import urljoin
import hashlib
import http.client
import json
import os
import re
import socket
import ssl
import tempfile
import threading
import time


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

BASIC_PYODIDE_PACKAGES: tuple[str, ...] = (
    "numpy",
    "scipy",
    "pandas",
    "matplotlib",
    "pillow",
    "pypdf",
    "openpyxl",
    "xlsxwriter",
    "python-docx",
    "python-pptx",
    "fpdf2",
    "tabulate",
    "markdown",
)

# Pinned pure-Python PyPI wheels not present in Pyodide's upstream pyodide-lock.json
# (office, PDF, XML, markdown, and table manipulation).
EXTRA_PYODIDE_PACKAGES: dict[str, dict[str, object]] = {
    "et-xmlfile": {
        "file_name": "et_xmlfile-2.0.0-py3-none-any.whl",
        "sha256": "7a91720bc756843502c3b7504c77b8fe44217c85c537d85037f0f536151b2caa",
        "url": "https://files.pythonhosted.org/packages/c1/8b/5fe2cc11fee489817272089c4203e679c63b570a5aaeb18d852ae3cbba6a/et_xmlfile-2.0.0-py3-none-any.whl",
        "depends": [],
    },
    "openpyxl": {
        "file_name": "openpyxl-3.1.5-py2.py3-none-any.whl",
        "sha256": "5282c12b107bffeef825f4617dc029afaf41d0ea60823bbb665ef3079dc79de2",
        "url": "https://files.pythonhosted.org/packages/c0/da/977ded879c29cbd04de313843e76868e6e13408a94ed6b987245dc7c8506/openpyxl-3.1.5-py2.py3-none-any.whl",
        "depends": ["et-xmlfile"],
    },
    "xlsxwriter": {
        "file_name": "xlsxwriter-3.3.7-py3-none-any.whl",
        "sha256": "84de3a3305e003b4d5a8dfaa48af9b62dc0f3c8a216bda967d032e9e6ec738ae",
        "url": "https://files.pythonhosted.org/packages/ec/ae/fff452ce6310e87e8b94ea9b941123320b0b1567367466afab7c9ef8d60c/xlsxwriter-3.3.7-py3-none-any.whl",
        "depends": [],
    },
    "python-docx": {
        "file_name": "python_docx-1.2.0-py3-none-any.whl",
        "sha256": "3fd478f3250fbbbfd3b94fe1e985955737c145627498896a8a6bf81f4baf66c7",
        "url": "https://files.pythonhosted.org/packages/d0/00/1e03a4989fa5795da308cd774f05b704ace555a70f9bf9d3be057b680bcf/python_docx-1.2.0-py3-none-any.whl",
        "depends": ["lxml", "typing-extensions"],
    },
    "python-pptx": {
        "file_name": "python_pptx-1.0.2-py3-none-any.whl",
        "sha256": "160838e0b8565a8b1f67947675886e9fea18aa5e795db7ae531606d68e785cba",
        "url": "https://files.pythonhosted.org/packages/d9/4f/00be2196329ebbff56ce564aa94efb0fbc828d00de250b1980de1a34ab49/python_pptx-1.0.2-py3-none-any.whl",
        "depends": ["pillow", "xlsxwriter", "lxml", "typing-extensions"],
    },
    "pypdf": {
        "file_name": "pypdf-7.4.2-py3-none-any.whl",
        "sha256": "50c057d2928b337757944aff50d9da4f72666381f9f94f3684f490f1380bd3f7",
        "url": "https://files.pythonhosted.org/packages/22/9e/d1dfa9f3fe72390050fff365c34137aab93f9d46771046fdd33ba0281ada/pypdf-7.4.2-py3-none-any.whl",
        "depends": [],
    },
    "defusedxml": {
        "file_name": "defusedxml-0.7.1-py2.py3-none-any.whl",
        "sha256": "a352e7e428770286cc899e2542b6cdaedb2b4953ff269a210103ec58f6198a61",
        "url": "https://files.pythonhosted.org/packages/07/6c/aa3f2f849e01cb6a001cd8554a88d4c77c5c1a31c95bdf1cf9301e6d9ef4/defusedxml-0.7.1-py2.py3-none-any.whl",
        "depends": [],
    },
    "fpdf2": {
        "file_name": "fpdf2-2.9.0-py3-none-any.whl",
        "sha256": "e57f9eb183a61bbfc1a16ccb3eb68654f9ef3de0d9a78e37015a0df2eb29ab89",
        "url": "https://files.pythonhosted.org/packages/2f/b0/f0e770163d0e635c81e8ba117686e31c6b172715e1185ff00ea2eb0b2f3d/fpdf2-2.9.0-py3-none-any.whl",
        "depends": ["pillow", "fonttools", "defusedxml"],
    },
    "tabulate": {
        "file_name": "tabulate-0.10.0-py3-none-any.whl",
        "sha256": "f0b0622e567335c8fabaaa659f1b33bcb6ddfe2e496071b743aa113f8774f2d3",
        "url": "https://files.pythonhosted.org/packages/99/55/db07de81b5c630da5cbf5c7df646580ca26dfaefa593667fc6f2fe016d2e/tabulate-0.10.0-py3-none-any.whl",
        "depends": [],
    },
    "markdown": {
        "file_name": "markdown-3.11.5-py3-none-any.whl",
        "sha256": "4bf779938bcae68e41a4dafe94d1162e15ceb29ef2812d2507642c82bc608151",
        "url": "https://files.pythonhosted.org/packages/90/c6/a60b9c563fac91489ec9c90b325ae2c375716dc84b84702bfad71c35d85a/markdown-3.11.5-py3-none-any.whl",
        "depends": [],
    },
}

_EXTRA_BY_FILENAME: dict[str, tuple[str, str]] = {
    str(info["file_name"]): (str(info["sha256"]).lower(), str(info["url"]))
    for info in EXTRA_PYODIDE_PACKAGES.values()
}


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
        offline: bool = False,
    ):
        self.cache_dir = Path(cache_dir) if cache_dir else default_pyodide_cache_dir()
        self.lockfile_path = Path(lockfile_path) if lockfile_path else None
        self.upstream_base = upstream_base.rstrip("/") + "/"
        self.max_cache_bytes = max_cache_bytes
        self.core_hashes = dict(core_hashes or PYODIDE_CORE_SHA256)
        self._custom_fetcher = fetcher
        self._fetcher = fetcher or self._default_fetch
        self.offline = bool(offline)
        self._meta_lock = threading.Lock()
        self._fetch_semaphore = threading.Semaphore(3)
        self._file_locks: dict[str, threading.Lock] = {}
        self._verified_stat: dict[Path, tuple[int, int, str]] = {}
        self._wheel_hashes: dict[str, str] | None = None

    @property
    def mode(self) -> str:
        return "cache-only" if self.offline else "pull-through"

    def _lock_for(self, filename: str) -> threading.Lock:
        with self._meta_lock:
            lock = self._file_locks.get(filename)
            if lock is None:
                lock = threading.Lock()
                self._file_locks[filename] = lock
            return lock

    @staticmethod
    def _stream_https_to_file(
        url: str,
        max_bytes: int,
        dest_file,
        *,
        timeout: float = 60.0,
        max_redirects: int = 4,
    ) -> tuple[int, str]:
        from rkllm.web_fetch import _PinnedHTTPSConnection
        from rkllm.web_fetch import validate_url_and_resolve_all
        from rkllm.web_fetch import WebFetchError

        deadline = time.monotonic() + max(5.0, float(timeout))
        current_url = url
        for _hop in range(max_redirects + 1):
            remaining = deadline - time.monotonic()
            if remaining <= 0.0:
                raise PyodideCacheError(
                    f"Timed out fetching Pyodide asset '{current_url}'.",
                    status_code=504,
                )
            try:
                scheme, hostname, port, path_and_query, resolved_ips = (
                    validate_url_and_resolve_all(current_url)
                )
            except WebFetchError as exc:
                raise PyodideCacheError(exc.message, status_code=exc.status_code) from exc
            if scheme != "https":
                raise PyodideCacheError(
                    f"Blocked non-HTTPS Pyodide asset URL '{current_url}'.",
                    status_code=403,
                )

            conn = _PinnedHTTPSConnection(
                hostname,
                port=port,
                resolved_ips=resolved_ips,
                timeout=min(20.0, remaining),
            )
            try:
                conn.request(
                    "GET",
                    path_and_query,
                    headers={
                        "User-Agent": "rkllm-cli/2.0 (+pyodide-cache)",
                        "Connection": "close",
                    },
                )
                resp = conn.getresponse()
                if resp.status in (301, 302, 303, 307, 308):
                    loc = resp.getheader("Location")
                    if not loc:
                        raise PyodideCacheError(
                            f"Redirect missing Location for {current_url}",
                            status_code=502,
                        )
                    current_url = urljoin(current_url, loc)
                    continue
                if resp.status != 200:
                    raise PyodideCacheError(
                        f"Upstream returned HTTP {resp.status} for {current_url}",
                        status_code=502,
                    )
                cl_raw = (resp.getheader("Content-Length") or "").strip()
                if cl_raw:
                    try:
                        if int(cl_raw) > max_bytes:
                            raise PyodideCacheError(
                                f"Asset exceeded cache quota ({max_bytes} bytes).",
                                status_code=502,
                            )
                    except ValueError:
                        pass
                h = hashlib.sha256()
                total = 0
                while True:
                    if time.monotonic() > deadline:
                        raise PyodideCacheError(
                            f"Timed out reading Pyodide asset '{current_url}'.",
                            status_code=504,
                        )
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > max_bytes:
                        raise PyodideCacheError(
                            f"Asset exceeded cache quota ({max_bytes} bytes).",
                            status_code=502,
                        )
                    h.update(chunk)
                    dest_file.write(chunk)
                dest_file.flush()
                return total, h.hexdigest().lower()
            except PyodideCacheError:
                raise
            except (TimeoutError, socket.timeout) as exc:
                raise PyodideCacheError(
                    f"Timed out fetching Pyodide asset '{current_url}': {exc}",
                    status_code=504,
                ) from exc
            except (OSError, http.client.HTTPException, ssl.SSLError) as exc:
                raise PyodideCacheError(
                    f"Failed to fetch Pyodide asset '{current_url}': {exc}",
                    status_code=502,
                ) from exc
            finally:
                try:
                    conn.close()
                except Exception:
                    pass
        raise PyodideCacheError(
            f"Too many redirects fetching Pyodide asset '{url}'.",
            status_code=502,
        )

    @staticmethod
    def _default_fetch(url: str, max_bytes: int) -> bytes:
        with tempfile.NamedTemporaryFile(delete=True) as tmp:
            PyodideAssetCache._stream_https_to_file(url, max_bytes, tmp)
            tmp.seek(0)
            return tmp.read()

    def _verify_file(
        self, path: Path, expected_sha256: str, *, allow_symlink: bool = False
    ) -> bool:
        expected_lower = expected_sha256.lower()
        if not allow_symlink and path.is_symlink():
            return False
        try:
            st = path.stat()
        except OSError:
            return False
        if not path.is_file():
            return False
        with self._meta_lock:
            cached = self._verified_stat.get(path)
        if cached == (st.st_size, st.st_mtime_ns, expected_lower):
            return True
        h = hashlib.sha256()
        with path.open("rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                h.update(chunk)
        ok = h.hexdigest().lower() == expected_lower
        with self._meta_lock:
            if ok:
                self._verified_stat[path] = (
                    st.st_size,
                    st.st_mtime_ns,
                    expected_lower,
                )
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
        if self.lockfile_path and self._verify_file(
            self.lockfile_path, expected, allow_symlink=True
        ):
            return self.lockfile_path
        cached_lock = self.cache_dir / "pyodide-lock.json"
        if self._verify_file(cached_lock, expected):
            return cached_lock
        if self.offline:
            raise PyodideCacheError(
                "Pyodide lockfile 'pyodide-lock.json' is not cached (offline mode).",
                status_code=404,
            )
        with self._lock_for("pyodide-lock.json"):
            return self._fetch_and_store("pyodide-lock.json", expected)

    def expected_sha256(self, filename: str) -> str | None:
        if not _SAFE_FILENAME_RE.match(filename) or ".." in filename:
            return None
        if filename in self.core_hashes:
            return self.core_hashes[filename]
        extra = _EXTRA_BY_FILENAME.get(filename)
        if extra is not None:
            return extra[0]
        wheel_hashes = self._load_wheel_hashes()
        return wheel_hashes.get(filename)

    def _enforce_quota(self, incoming_bytes: int, keep_filename: str) -> None:
        if not self.cache_dir.is_dir():
            return
        entries: list[tuple[float, int, Path]] = []
        total = 0
        for p in self.cache_dir.iterdir():
            if p.is_symlink() or not p.is_file() or p.name.endswith(".tmp"):
                continue
            try:
                st = p.stat()
            except OSError:
                continue
            if p.name == keep_filename:
                continue
            total += st.st_size
            if p.name not in self.core_hashes:
                entries.append((st.st_mtime, st.st_size, p))
        if total + incoming_bytes <= self.max_cache_bytes:
            return
        entries.sort(key=lambda item: item[0])
        for _mtime, size, path in entries:
            try:
                path.unlink()
                self._verified_stat.pop(path, None)
                total -= size
            except OSError:
                pass
            if total + incoming_bytes <= self.max_cache_bytes:
                break
        if total + incoming_bytes > self.max_cache_bytes:
            raise PyodideCacheError(
                f"Pyodide cache quota ({self.max_cache_bytes} bytes) exceeded; cannot store asset.",
                status_code=507,
            )

    def _touch_lru(self, path: Path, expected_sha256: str) -> None:
        try:
            os.utime(path, None)
            st = path.stat()
            with self._meta_lock:
                self._verified_stat[path] = (
                    st.st_size,
                    st.st_mtime_ns,
                    expected_sha256.lower(),
                )
        except OSError:
            pass

    def _fetch_and_store(self, filename: str, expected_sha256: str) -> Path:
        target = self.cache_dir / filename
        if target.is_symlink():
            try:
                target.unlink()
            except OSError:
                pass
        if self._verify_file(target, expected_sha256):
            self._touch_lru(target, expected_sha256)
            return target

        if self.offline:
            raise PyodideCacheError(
                f"Pyodide asset '{filename}' is not cached (offline mode).",
                status_code=404,
            )

        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        except OSError as exc:
            raise PyodideCacheError(
                f"Pyodide cache directory '{self.cache_dir}' is not writable: {exc}",
                status_code=503,
            ) from exc

        extra = _EXTRA_BY_FILENAME.get(filename)
        url = extra[1] if extra is not None else (self.upstream_base + filename)
        max_single_asset = min(self.max_cache_bytes, 100 * 1024 * 1024)
        tmp_path: Path | None = None
        try:
            fd, raw_tmp = tempfile.mkstemp(
                prefix=f".{filename}.", suffix=".tmp", dir=self.cache_dir
            )
            tmp_path = Path(raw_tmp)
            if self._custom_fetcher is not None:
                os.close(fd)
                with self._fetch_semaphore:
                    data = self._custom_fetcher(url, max_single_asset)
                actual = hashlib.sha256(data).hexdigest().lower()
                if actual != expected_sha256.lower():
                    raise PyodideCacheError(
                        f"SHA-256 mismatch for '{filename}': expected {expected_sha256}, got {actual}",
                        status_code=502,
                    )
                size_bytes = len(data)
                tmp_path.write_bytes(data)
            else:
                with os.fdopen(fd, "wb") as tmp_fh:
                    with self._fetch_semaphore:
                        size_bytes, actual = self._stream_https_to_file(
                            url, max_single_asset, tmp_fh
                        )
                if actual != expected_sha256.lower():
                    raise PyodideCacheError(
                        f"SHA-256 mismatch for '{filename}': expected {expected_sha256}, got {actual}",
                        status_code=502,
                    )

            with self._meta_lock:
                self._enforce_quota(size_bytes, keep_filename=filename)
                os.replace(tmp_path, target)
                tmp_path = None
                st = target.stat()
                self._verified_stat[target] = (st.st_size, st.st_mtime_ns, actual)
        except PyodideCacheError:
            raise
        except OSError as exc:
            raise PyodideCacheError(
                f"Pyodide cache directory '{self.cache_dir}' is not writable: {exc}",
                status_code=503,
            ) from exc
        except Exception as exc:
            raise PyodideCacheError(
                f"Failed to fetch Pyodide asset '{filename}': {exc}",
                status_code=502,
            ) from exc
        finally:
            if tmp_path is not None:
                tmp_path.unlink(missing_ok=True)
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
            and self._verify_file(self.lockfile_path, expected, allow_symlink=True)
        ):
            return self.lockfile_path, guess_pyodide_media_type(filename)

        with self._lock_for(filename):
            path = self._fetch_and_store(filename, expected)
            return path, guess_pyodide_media_type(filename)

    def _load_lockfile_packages(self) -> dict[str, dict]:
        lock_file = self._get_lockfile_path()
        try:
            data = json.loads(lock_file.read_text(encoding="utf-8"))
        except Exception as exc:
            raise PyodideCacheError(
                f"Invalid pyodide-lock.json: {exc}", status_code=500
            ) from exc
        raw_pkgs = data.get("packages")
        merged: dict[str, dict] = dict(raw_pkgs) if isinstance(raw_pkgs, dict) else {}
        for k, v in EXTRA_PYODIDE_PACKAGES.items():
            merged.setdefault(k, v)
        return merged

    def resolve_wheel_closure(
        self, package_names: list[str]
    ) -> tuple[list[tuple[str, str, str]], list[str]]:
        """Resolve requested packages and their transitive dependencies from pyodide-lock.json.

        Returns `(resolved, missing)` where `resolved` is a list of `(pkg_name, file_name, sha256)`.
        """
        raw_pkgs = self._load_lockfile_packages()
        by_lower = {
            str(k).lower(): (str(k), v)
            for k, v in raw_pkgs.items()
            if isinstance(v, dict)
        }
        queue: list[str] = [p.strip() for p in package_names if p.strip()]
        seen: set[str] = set()
        resolved: list[tuple[str, str, str]] = []
        missing: list[str] = []

        while queue:
            req = queue.pop(0)
            req_l = req.lower()
            if req_l in seen:
                continue
            seen.add(req_l)
            match = by_lower.get(req_l)
            if match is None:
                missing.append(req)
                continue
            canon_name, info = match
            fname = info.get("file_name")
            sha = info.get("sha256")
            if (
                isinstance(fname, str)
                and isinstance(sha, str)
                and _SAFE_FILENAME_RE.match(fname)
            ):
                resolved.append((canon_name, fname, sha.lower()))
            for dep in info.get("depends") or []:
                if isinstance(dep, str) and dep.lower() not in seen:
                    queue.append(dep)
        return resolved, missing

    def prefetch(
        self,
        wheels: list[str] | None = None,
        *,
        include_core: bool = True,
    ) -> dict[str, object]:
        """Download and verify Pyodide core assets and requested wheel closure into cache_dir."""
        if self.offline:
            raise PyodideCacheError(
                "Cannot prefetch Pyodide assets while offline=True.", status_code=400
            )
        core_files: list[str] = []
        total_bytes = 0
        if include_core:
            for fname, expected in self.core_hashes.items():
                with self._lock_for(fname):
                    p = self._fetch_and_store(fname, expected)
                core_files.append(fname)
                total_bytes += p.stat().st_size

        pkg_names: list[str] = []
        missing: list[str] = []
        if wheels:
            resolved, missing = self.resolve_wheel_closure(wheels)
            for canon_name, fname, expected in resolved:
                with self._lock_for(fname):
                    p = self._fetch_and_store(fname, expected)
                pkg_names.append(canon_name)
                total_bytes += p.stat().st_size

        return {
            "version": PYODIDE_VERSION,
            "cache_dir": str(self.cache_dir),
            "core_files": core_files,
            "packages": sorted(set(pkg_names)),
            "missing": missing,
            "total_bytes": total_bytes,
        }

    def list_available(self) -> dict[str, object]:
        """Return verified cached core files and available Python packages without network I/O."""
        core_files: list[str] = []
        for fname, expected in self.core_hashes.items():
            if fname == "pyodide-lock.json":
                if (
                    self.lockfile_path
                    and self._verify_file(self.lockfile_path, expected)
                ) or self._verify_file(self.cache_dir / fname, expected):
                    core_files.append(fname)
            elif self._verify_file(self.cache_dir / fname, expected):
                core_files.append(fname)

        packages: list[str] = []
        cached_files: list[str] = list(core_files)
        raw_pkgs: dict[str, dict] = {}
        expected_lock = self.core_hashes["pyodide-lock.json"]
        lock_candidate: Path | None = None
        if self.lockfile_path and self._verify_file(self.lockfile_path, expected_lock):
            lock_candidate = self.lockfile_path
        elif self._verify_file(self.cache_dir / "pyodide-lock.json", expected_lock):
            lock_candidate = self.cache_dir / "pyodide-lock.json"
        if lock_candidate is not None:
            try:
                data = json.loads(lock_candidate.read_text(encoding="utf-8"))
                if isinstance(data.get("packages"), dict):
                    raw_pkgs = dict(data["packages"])
            except Exception:
                raw_pkgs = {}
        for k, v in EXTRA_PYODIDE_PACKAGES.items():
            raw_pkgs.setdefault(k, v)

        for pkg_name, info in raw_pkgs.items():
            if not isinstance(info, dict):
                continue
            fname = info.get("file_name")
            sha = info.get("sha256")
            if (
                isinstance(fname, str)
                and isinstance(sha, str)
                and _SAFE_FILENAME_RE.match(fname)
                and self._verify_file(self.cache_dir / fname, sha)
            ):
                packages.append(str(pkg_name))
                cached_files.append(fname)

        return {
            "version": PYODIDE_VERSION,
            "mode": self.mode,
            "core_ready": len(core_files) == len(self.core_hashes),
            "core_files": sorted(core_files),
            "packages": sorted(set(packages)),
            "files": sorted(set(cached_files)),
        }
