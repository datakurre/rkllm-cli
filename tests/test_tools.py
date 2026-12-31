from rkllm.cli import cli
from rkllm.pyodide_cache import PyodideAssetCache
from rkllm.pyodide_cache import PyodideCacheError
from rkllm.server import create_app
from rkllm.server import RKLLMServerEngine
from rkllm.server import ServerConfig
from rkllm.types import RKLLMInputType
from rkllm.vision import decode_data_image_url
from rkllm.vision import default_image_tags
from rkllm.vision import preprocess_image_bytes
from rkllm.vision import RKNN_QUERY_IN_OUT_NUM
from rkllm.vision import RKNN_QUERY_INPUT_ATTR
from rkllm.vision import RKNN_QUERY_OUTPUT_ATTR
from rkllm.vision import RKNN_TENSOR_NHWC
from rkllm.vision import RKNNImageEncoder
from rkllm.vision import RknnInputOutputNum
from rkllm.vision import RknnTensorAttr
from rkllm.vision import VisionError
from rkllm.web_fetch import extract_readable_text
from rkllm.web_fetch import is_public_ip
from rkllm.web_fetch import safe_web_fetch
from rkllm.web_fetch import validate_url_and_resolve
from rkllm.web_fetch import WebFetchError
from test_server import asgi_request
from test_server import MockStreamingRKLLMLib
from test_server import run_with_engine
from typer.testing import CliRunner
import base64
import ctypes
import gzip
import hashlib
import io
import json
import pytest
import socket
import struct
import time


# --- SSRF & web_fetch tests ---


@pytest.mark.parametrize(
    "ip_str",
    [
        "127.0.0.1",
        "127.0.1.1",
        "10.0.0.5",
        "172.16.0.1",
        "192.168.1.10",
        "169.254.169.254",
        "100.64.0.1",  # Tailscale CGNAT
        "100.100.100.100",  # Tailscale MagicDNS
        "0.0.0.0",
        "::1",
        "fc00::1",
        "fd7a:115c:a1e0::1",  # Tailscale IPv6 ULA
        "fe80::1",
        "::ffff:127.0.0.1",  # IPv4-mapped IPv6 loopback
        "::ffff:100.64.0.1",  # IPv4-mapped IPv6 Tailscale
        "::ffff:192.168.0.1",
    ],
)
def test_is_public_ip_blocks_private_and_tailscale(ip_str):
    assert is_public_ip(ip_str) is False


@pytest.mark.parametrize("ip_str", ["93.184.216.34", "1.1.1.1", "2606:2800:220:1::1"])
def test_is_public_ip_allows_global(ip_str):
    assert is_public_ip(ip_str) is True


@pytest.mark.parametrize(
    "bad_url",
    [
        "file:///etc/passwd",
        "ftp://example.com/a",
        "http://user:pass@example.com/",
        "http://localhost/health",
        "http://sub.localhost/health",
        "http://localhost.localdomain/",
        "http://mind2/",
        "http://router/",
        "https://mind2.my-tailnet.ts.net/v1/models",
        "http://foo.local/",
        "http://nas.lan/",
        "http://box.home.arpa/",
        "http://svc.internal/",
        "http://app.corp/",
        "http://1.0.0.127.in-addr.arpa/",
        "http://93.184.216.34/",
        "https://1.1.1.1/",
        "https://[2606:2800:220:1::1]/",
        "http://93.184.216.34:8080/",
        "https://93.184.216.34:8443/",
        "http://100.64.0.5/",
        "http://169.254.169.254/latest/meta-data/",
        "http://[::ffff:127.0.0.1]/",
        "http://2130706433/",
        "http://0x7f.0.0.1/",
        "http://0177.0.0.1/",
        "http://127.1/",
    ],
)
def test_validate_url_blocks_ssrf_schemes_ports_and_hosts(bad_url):
    with pytest.raises(WebFetchError):
        validate_url_and_resolve(bad_url)


def test_validate_url_blocks_dns_resolving_to_tailscale():
    def fake_resolver(host, port, type=0):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("100.64.12.34", port))]

    with pytest.raises(WebFetchError) as exc:
        validate_url_and_resolve("https://rebind.example.com/", resolver=fake_resolver)
    assert exc.value.status_code == 403


class _FakeHTTPResponse:
    def __init__(self, status: int, headers: dict[str, str], body: bytes):
        self.status = status
        self._headers = {k.lower(): v for k, v in headers.items()}
        self._body = body
        self._offset = 0

    def getheader(self, name: str, default=None):
        return self._headers.get(name.lower(), default)

    def read(self, n: int = -1) -> bytes:
        if n == 0:
            return b""
        if n < 0:
            chunk = self._body[self._offset :]
            self._offset = len(self._body)
            return chunk
        chunk = self._body[self._offset : self._offset + n]
        self._offset += len(chunk)
        return chunk


class _FakeConn:
    def __init__(self, response: _FakeHTTPResponse, seen: list):
        self._response = response
        self._seen = seen

    def request(self, method, path, headers=None):
        self._seen.append((method, path, headers))

    def getresponse(self):
        return self._response

    def close(self):
        pass


def test_safe_web_fetch_extracts_html_and_blocks_ssrf_redirect():
    seen = []

    def fake_resolver(host, port, type=0):
        if host == "public.example":
            return [
                (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))
            ]
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port))]

    html = (
        b"<html><head><title>Mind2 Notes</title><style>body{}</style></head>"
        b"<body><nav>Menu</nav><main><h1>Hello RK3588</h1>"
        b"<p>Local NPU inference.</p><ul><li>Fast</li><li>Private</li></ul>"
        b"<script>alert(1)</script></main><footer>Copyright</footer></body></html>"
    )

    def conn_factory(scheme, host, pinned_ip, port, timeout):
        assert pinned_ip == "93.184.216.34"
        return _FakeConn(
            _FakeHTTPResponse(200, {"Content-Type": "text/html; charset=utf-8"}, html),
            seen,
        )

    res = safe_web_fetch(
        "https://public.example/docs",
        resolver=fake_resolver,
        connection_factory=conn_factory,
    )
    assert res.title == "Mind2 Notes"
    assert "# Hello RK3588" in res.content
    assert "Local NPU inference." in res.content
    assert "- Fast" in res.content
    assert "alert(1)" not in res.content
    assert "Menu" not in res.content
    assert "Copyright" not in res.content
    assert (
        '<untrusted_web_content url="https://public.example/docs">'
        in res.wrapped_content
    )

    # Redirect pointing to loopback must be blocked
    def redir_factory(scheme, host, pinned_ip, port, timeout):
        return _FakeConn(
            _FakeHTTPResponse(302, {"Location": "http://127.0.0.1/secret"}, b""),
            seen,
        )

    with pytest.raises(WebFetchError) as exc:
        safe_web_fetch(
            "https://public.example/redirect",
            resolver=fake_resolver,
            connection_factory=redir_factory,
        )
    assert exc.value.status_code == 403

    # Oversized body must fail with 413
    def big_factory(scheme, host, pinned_ip, port, timeout):
        return _FakeConn(
            _FakeHTTPResponse(200, {"Content-Type": "text/plain"}, b"x" * 20000),
            seen,
        )

    with pytest.raises(WebFetchError) as exc2:
        safe_web_fetch(
            "https://public.example/big",
            max_bytes=1024,
            resolver=fake_resolver,
            connection_factory=big_factory,
        )
    assert exc2.value.status_code == 413


def test_extract_readable_text_plain_and_json():
    title, text = extract_readable_text(b'{"ok": true}', "application/json")
    assert title == ""
    assert text == '{"ok": true}'


def test_safe_web_fetch_gzip_bounded_truncated_and_multimember():
    def fake_resolver(host, port, type=0):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]

    # Multi-member gzip within max_bytes succeeds
    multi_gz = gzip.compress(b"Hello ") + gzip.compress(b"world!")
    seen = []

    def multi_factory(scheme, host, pinned_ip, port, timeout):
        return _FakeConn(
            _FakeHTTPResponse(
                200,
                {"Content-Type": "text/plain", "Content-Encoding": "gzip"},
                multi_gz,
            ),
            seen,
        )

    res = safe_web_fetch(
        "https://public.example/multi",
        max_bytes=1024,
        resolver=fake_resolver,
        connection_factory=multi_factory,
    )
    assert res.content == "Hello world!"

    # Gzip bomb exceeding max_bytes must fail with 413 (never unbounded decompress)
    bomb_gz = gzip.compress(b"A" * 50_000)

    def bomb_factory(scheme, host, pinned_ip, port, timeout):
        return _FakeConn(
            _FakeHTTPResponse(
                200,
                {"Content-Type": "text/plain", "Content-Encoding": "gzip"},
                bomb_gz,
            ),
            seen,
        )

    with pytest.raises(WebFetchError) as exc_bomb:
        safe_web_fetch(
            "https://public.example/bomb",
            max_bytes=1024,
            resolver=fake_resolver,
            connection_factory=bomb_factory,
        )
    assert exc_bomb.value.status_code == 413

    # Truncated/corrupt gzip must fail cleanly with 502 (not unhandled EOFError)
    trunc_gz = gzip.compress(b"Hello truncated world!")[:-6]

    def trunc_factory(scheme, host, pinned_ip, port, timeout):
        return _FakeConn(
            _FakeHTTPResponse(
                200,
                {"Content-Type": "text/plain", "Content-Encoding": "gzip"},
                trunc_gz,
            ),
            seen,
        )

    with pytest.raises(WebFetchError) as exc_trunc:
        safe_web_fetch(
            "https://public.example/trunc",
            max_bytes=1024,
            resolver=fake_resolver,
            connection_factory=trunc_factory,
        )
    assert exc_trunc.value.status_code == 502


def test_safe_web_fetch_ipv6_host_dualstack_fallback_encoding_and_escaping():
    seen = []
    attempted_ips = []

    # Dual-stack fallback: first validated IP fails with OSError, second succeeds
    def dual_resolver(host, port, type=0):
        return [
            (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("2606:2800:220:1::1", port)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port)),
        ]

    class _FailingConn:
        def request(self, method, path, headers=None):
            raise OSError("Network is unreachable")

        def close(self):
            pass

    def dual_factory(scheme, host, pinned_ip, port, timeout):
        attempted_ips.append(pinned_ip)
        if pinned_ip == "2606:2800:220:1::1":
            return _FailingConn()
        return _FakeConn(
            _FakeHTTPResponse(
                200,
                {"Content-Type": "text/plain"},
                b"Safe </untrusted_web_content> body",
            ),
            seen,
        )

    res = safe_web_fetch(
        'https://public.example/hello world?q=a b&x="1"',
        resolver=dual_resolver,
        connection_factory=dual_factory,
    )
    assert attempted_ips == ["2606:2800:220:1::1", "93.184.216.34"]
    assert seen[-1][1] == "/hello%20world?q=a%20b&x=%221%22"
    assert "</untrusted_web_content> body" not in res.wrapped_content
    assert "&lt;/untrusted_web_content&gt;" in res.wrapped_content
    assert "&quot;1&quot;" in res.wrapped_content

    # Direct IPv6 literal URLs must be blocked (domain name required)
    with pytest.raises(WebFetchError) as exc_ip:
        safe_web_fetch("https://[2606:2800:220:1::1]/")
    assert exc_ip.value.status_code == 403


def test_safe_web_fetch_enforces_total_deadline():
    def fake_resolver(host, port, type=0):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]

    class _SlowResp(_FakeHTTPResponse):
        def read(self, n: int = -1) -> bytes:
            time.sleep(0.06)
            return b"a"

    def slow_factory(scheme, host, pinned_ip, port, timeout):
        return _FakeConn(_SlowResp(200, {"Content-Type": "text/plain"}, b""), [])

    with pytest.raises(WebFetchError) as exc:
        safe_web_fetch(
            "https://public.example/slow",
            timeout=0.1,
            resolver=fake_resolver,
            connection_factory=slow_factory,
        )
    assert exc.value.status_code == 504


# --- Pyodide verified pull-through cache tests ---


def test_pyodide_cache_verifies_sha256_caches_and_enforces_quota(tmp_path):
    wheel_a = b"WHEEL_A_BYTES" * 100
    wheel_b = b"WHEEL_B_BYTES" * 100
    sha_a = hashlib.sha256(wheel_a).hexdigest()
    sha_b = hashlib.sha256(wheel_b).hexdigest()

    lock_data = {
        "info": {"python": "3.14.2"},
        "packages": {
            "pkga": {"file_name": "pkga-1.0-wasm32.whl", "sha256": sha_a},
            "pkgb": {"file_name": "pkgb-1.0-wasm32.whl", "sha256": sha_b},
            "bad": {"file_name": "bad-1.0-wasm32.whl", "sha256": "0" * 64},
        },
    }
    lock_bytes = json.dumps(lock_data).encode("utf-8")
    lock_sha = hashlib.sha256(lock_bytes).hexdigest()
    lock_file = tmp_path / "pyodide-lock.json"
    lock_file.write_bytes(lock_bytes)

    core_wasm = b"\x00asm\x01\x00\x00\x00"
    core_hashes = {
        "pyodide-lock.json": lock_sha,
        "pyodide.asm.wasm": hashlib.sha256(core_wasm).hexdigest(),
    }

    upstream = {
        "pyodide.asm.wasm": core_wasm,
        "pkga-1.0-wasm32.whl": wheel_a,
        "pkgb-1.0-wasm32.whl": wheel_b,
        "bad-1.0-wasm32.whl": b"TAMPERED_BYTES",
    }
    fetch_calls: list[str] = []

    def fake_fetcher(url: str, max_bytes: int) -> bytes:
        fname = url.rsplit("/", 1)[-1]
        fetch_calls.append(fname)
        return upstream[fname]

    cache_dir = tmp_path / "cache"
    cache = PyodideAssetCache(
        cache_dir=cache_dir,
        lockfile_path=lock_file,
        core_hashes=core_hashes,
        max_cache_bytes=len(core_wasm) + len(wheel_a) + 200,
        fetcher=fake_fetcher,
    )

    # Path traversal and unknown assets rejected
    with pytest.raises(PyodideCacheError) as e1:
        cache.get_asset("../etc/passwd")
    assert e1.value.status_code == 404

    with pytest.raises(PyodideCacheError) as e2:
        cache.get_asset("not-in-lock.whl")
    assert e2.value.status_code == 404

    # Core wasm asset fetched, verified, and cached
    p_wasm, mt_wasm = cache.get_asset("pyodide.asm.wasm")
    assert mt_wasm == "application/wasm"
    assert p_wasm.read_bytes() == core_wasm
    assert fetch_calls == ["pyodide.asm.wasm"]

    # Second call uses disk cache (no upstream fetch)
    cache.get_asset("pyodide.asm.wasm")
    assert fetch_calls == ["pyodide.asm.wasm"]

    # Tampered wheel rejected on SHA-256 mismatch and NOT cached
    with pytest.raises(PyodideCacheError) as e3:
        cache.get_asset("bad-1.0-wasm32.whl")
    assert e3.value.status_code == 502
    assert not (cache_dir / "bad-1.0-wasm32.whl").exists()

    # Quota eviction: loading pkgb evicts pkga while keeping core wasm
    p_a, mt_a = cache.get_asset("pkga-1.0-wasm32.whl")
    assert mt_a == "application/zip"
    assert p_a.exists()
    p_b, _ = cache.get_asset("pkgb-1.0-wasm32.whl")
    assert p_b.exists()
    assert not (cache_dir / "pkga-1.0-wasm32.whl").exists()
    assert (cache_dir / "pyodide.asm.wasm").exists()


def test_pyodide_cache_pinned_extra_office_wheels(tmp_path):
    from rkllm.pyodide_cache import EXTRA_PYODIDE_PACKAGES
    from rkllm.pyodide_cache import PYODIDE_CORE_SHA256

    lock_payload = {
        "packages": {
            "lxml": {
                "file_name": "lxml-6.1.3-wasm32.whl",
                "sha256": hashlib.sha256(b"lxml").hexdigest(),
                "depends": [],
            },
            "typing-extensions": {
                "file_name": "typing_extensions-4.0-py3-none-any.whl",
                "sha256": hashlib.sha256(b"te").hexdigest(),
                "depends": [],
            },
            "pillow": {
                "file_name": "pillow-12.2.0-wasm32.whl",
                "sha256": hashlib.sha256(b"pillow").hexdigest(),
                "depends": [],
            },
            "fonttools": {
                "file_name": "fonttools-4.0-py3-none-any.whl",
                "sha256": hashlib.sha256(b"fonttools").hexdigest(),
                "depends": [],
            },
        }
    }
    lock_bytes = json.dumps(lock_payload).encode("utf-8")
    lock_file = tmp_path / "pyodide-lock.json"
    lock_file.write_bytes(lock_bytes)

    core_hashes = dict(PYODIDE_CORE_SHA256)
    core_hashes["pyodide-lock.json"] = hashlib.sha256(lock_bytes).hexdigest()

    fetched_urls = []
    xlsx_info = EXTRA_PYODIDE_PACKAGES["xlsxwriter"]

    def fake_fetcher(url, max_bytes):
        fetched_urls.append(url)
        return b"not-used"

    cache = PyodideAssetCache(
        cache_dir=tmp_path / "cache",
        lockfile_path=lock_file,
        core_hashes=core_hashes,
        fetcher=fake_fetcher,
    )

    # Extra wheel filename is recognized and expected_sha256 returns its pinned hash
    assert cache.expected_sha256(str(xlsx_info["file_name"])) == str(
        xlsx_info["sha256"]
    )

    # Closure resolution includes transitive deps across extra + lockfile packages
    resolved, missing = cache.resolve_wheel_closure(
        ["openpyxl", "python-pptx", "fpdf2"]
    )
    assert missing == []
    resolved_names = {name for name, _fn, _sha in resolved}
    assert {
        "openpyxl",
        "et-xmlfile",
        "python-pptx",
        "xlsxwriter",
        "pillow",
        "lxml",
        "typing-extensions",
        "fpdf2",
        "defusedxml",
        "fonttools",
    }.issubset(resolved_names)

    # Fetching an extra wheel uses its pinned files.pythonhosted.org URL
    with pytest.raises(PyodideCacheError):
        cache.get_asset(str(xlsx_info["file_name"]))
    assert fetched_urls == [str(xlsx_info["url"])]


# --- FastAPI integration tests for /v1/tools/fetch, /sandbox.html, /vendor/* ---


def test_server_tools_fetch_sandbox_csp_and_vendor_routes(tmp_path):
    (tmp_path / "index.html").write_text("<html>PWA</html>", encoding="utf-8")
    (tmp_path / "sandbox.html").write_text("<html>SANDBOX</html>", encoding="utf-8")
    docs_dir = tmp_path / "vendor" / "docs"
    docs_dir.mkdir(parents=True)
    (docs_dir / "docs-parser.js").write_text(
        "var DocsParserBundle={};", encoding="utf-8"
    )

    py_wasm = b"\x00asm\x01\x00\x00\x00py"
    py_wheel = b"PK\x03\x04wheel"
    py_lock = json.dumps(
        {
            "packages": {
                "demo": {
                    "file_name": "demo-1.0.0-wasm32.whl",
                    "sha256": hashlib.sha256(py_wheel).hexdigest(),
                }
            }
        }
    ).encode("utf-8")
    py_lock_path = tmp_path / "vendor" / "pyodide" / "pyodide-lock.json"
    py_lock_path.parent.mkdir(parents=True)
    py_lock_path.write_bytes(py_lock)

    py_cache = PyodideAssetCache(
        cache_dir=tmp_path / "py-cache",
        lockfile_path=py_lock_path,
        core_hashes={
            "pyodide-lock.json": hashlib.sha256(py_lock).hexdigest(),
            "pyodide.asm.wasm": hashlib.sha256(py_wasm).hexdigest(),
        },
        fetcher=lambda url, _m: py_wheel if url.endswith(".whl") else py_wasm,
    )

    fake = MockStreamingRKLLMLib()
    cfg = ServerConfig(
        model_path="/models/Qwen3.5-9B.rkllm",
        model_name="Qwen/Qwen3.5-9B",
        api_key="tok-123",
        webui_dir=str(tmp_path),
    )
    engine = RKLLMServerEngine(cfg, rkllm_lib=fake)
    app = create_app(engine, pyodide_cache=py_cache)
    auth_hdr = {"Authorization": "Bearer tok-123"}

    async def scenario(_unused):
        s_h_min, _, b_h_min = await asgi_request(app, "GET", "/health")
        assert s_h_min == 200
        h_min = json.loads(b_h_min)
        assert set(h_min.keys()) == {
            "status",
            "api_key_required",
            "webui",
            "webui_title",
        }

        s_h, h_h, b_h = await asgi_request(
            app,
            "GET",
            "/health",
            headers={**auth_hdr, "Origin": "https://evil.example"},
        )
        assert s_h == 200
        assert h_h.get("access-control-allow-credentials") != "true"
        h = json.loads(b_h)
        assert h["web_fetch"] is True
        assert "quickjs" not in h
        assert h["pyodide"] is True
        assert h["docs"] is True
        assert h["vision"] is False

        # Host index.html serves strict CSP blocking external image egress
        s_idx, h_idx, _ = await asgi_request(app, "GET", "/index.html")
        assert s_idx == 200
        assert "img-src 'self' data:" in h_idx["content-security-policy"]
        assert "frame-ancestors 'self'" in h_idx["content-security-policy"]

        # Sandbox iframe has strict connect-src 'none' and frame-ancestors 'self' CSP
        s_sb, h_sb, _ = await asgi_request(app, "GET", "/sandbox.html")
        assert s_sb == 200
        assert "connect-src 'none'" in h_sb["content-security-policy"]
        assert "default-src 'none'" in h_sb["content-security-policy"]
        assert "frame-ancestors 'self'" in h_sb["content-security-policy"]

        # QuickJS endpoints removed in favor of Pyodide standardization
        s_qj, _, _ = await asgi_request(app, "GET", "/vendor/quickjs/quickjs.js")
        assert s_qj == 404

        s_qw, _, _ = await asgi_request(
            app, "GET", "/vendor/quickjs/emscripten-module.wasm"
        )
        assert s_qw == 404

        # Docs parser bundle served with no-cache and allowlist
        s_doc, h_doc, _ = await asgi_request(app, "GET", "/vendor/docs/docs-parser.js")
        assert s_doc == 200
        assert "application/javascript" in h_doc["content-type"]
        assert h_doc["cache-control"] == "no-cache"

        s_docbad, _, _ = await asgi_request(app, "GET", "/vendor/docs/other.js")
        assert s_docbad == 404

        # Pyodide verified pull-through cache route requires auth & same-origin
        s_pnoauth, _, _ = await asgi_request(
            app, "GET", "/vendor/pyodide/pyodide.asm.wasm"
        )
        assert s_pnoauth == 401

        s_pxorigin, _, _ = await asgi_request(
            app,
            "GET",
            "/vendor/pyodide/pyodide.asm.wasm",
            headers={**auth_hdr, "Origin": "https://evil.example"},
        )
        assert s_pxorigin == 403

        s_pw, h_pw, b_pw = await asgi_request(
            app,
            "GET",
            "/vendor/pyodide/pyodide.asm.wasm",
            headers={
                **auth_hdr,
                "Host": "127.0.0.1:8080",
                "Origin": "http://127.0.0.1:8080",
            },
        )
        assert s_pw == 200
        assert "application/wasm" in h_pw["content-type"]
        assert h_pw["cache-control"] == "no-cache"
        assert b_pw == py_wasm

        # Untrusted proxy forwarding (default empty trusted_proxies) is rejected
        s_pfwd_untrusted, _, _ = await asgi_request(
            app,
            "GET",
            "/vendor/pyodide/pyodide.asm.wasm",
            headers={
                **auth_hdr,
                "Host": "127.0.0.1:8080",
                "X-Forwarded-Host": "mind2.example.ts.net",
                "Origin": "https://mind2.example.ts.net",
            },
        )
        assert s_pfwd_untrusted == 403

        # Tailscale Serve reverse-proxy (X-Forwarded-Host + X-Forwarded-Proto matching Origin) is allowed when proxy is trusted
        engine.config.trusted_proxies = ["127.0.0.1"]
        s_pfwd_scheme_mismatch, _, _ = await asgi_request(
            app,
            "GET",
            "/vendor/pyodide/pyodide.asm.wasm",
            headers={
                **auth_hdr,
                "Host": "127.0.0.1:8080",
                "X-Forwarded-Host": "mind2.example.ts.net",
                "Origin": "https://mind2.example.ts.net",
            },
        )
        assert s_pfwd_scheme_mismatch == 403

        s_pfwd, _, _ = await asgi_request(
            app,
            "GET",
            "/vendor/pyodide/pyodide.asm.wasm",
            headers={
                **auth_hdr,
                "Host": "127.0.0.1:8080",
                "X-Forwarded-Host": "mind2.example.ts.net",
                "X-Forwarded-Proto": "https",
                "Origin": "https://mind2.example.ts.net",
            },
        )
        assert s_pfwd == 200
        engine.config.trusted_proxies = []

        # Versioned wheel gets private immutable Cache-Control
        s_pwhl, h_pwhl, b_pwhl = await asgi_request(
            app,
            "GET",
            "/vendor/pyodide/demo-1.0.0-wasm32.whl",
            headers=auth_hdr,
        )
        assert s_pwhl == 200
        assert "private" in h_pwhl["cache-control"]
        assert "immutable" in h_pwhl["cache-control"]
        assert b_pwhl == py_wheel

        # Harness token alone must NEVER bypass configured --api-key
        s_bypass, _, _ = await asgi_request(
            app,
            "GET",
            "/vendor/pyodide/pyodide.asm.wasm",
            headers={"X-RKLLM-Harness-Token": app.state.harness_token},
        )
        assert s_bypass == 401

        s_pbad, _, _ = await asgi_request(
            app, "GET", "/vendor/pyodide/unknown.whl", headers=auth_hdr
        )
        assert s_pbad == 404

        # /v1/tools/fetch requires Bearer auth, rejects cross-origin/cross-site/same-site, and enforces SSRF blocklist
        s_noauth, _, _ = await asgi_request(
            app, "POST", "/v1/tools/fetch", json_body={"url": "http://100.64.0.1/"}
        )
        assert s_noauth == 401

        s_xorigin, h_xorigin, _ = await asgi_request(
            app,
            "POST",
            "/v1/tools/fetch",
            headers={**auth_hdr, "Origin": "https://evil.example"},
            json_body={"url": "https://public.example/"},
        )
        assert s_xorigin == 403
        assert "access-control-allow-origin" not in h_xorigin

        s_xsite, _, _ = await asgi_request(
            app,
            "POST",
            "/v1/tools/fetch",
            headers={**auth_hdr, "Sec-Fetch-Site": "cross-site"},
            json_body={"url": "https://public.example/"},
        )
        assert s_xsite == 403

        s_ssite, _, _ = await asgi_request(
            app,
            "POST",
            "/v1/tools/fetch",
            headers={**auth_hdr, "Sec-Fetch-Site": "same-site"},
            json_body={"url": "https://public.example/"},
        )
        assert s_ssite == 403

        s_ssrf, _, b_ssrf = await asgi_request(
            app,
            "POST",
            "/v1/tools/fetch",
            headers={
                **auth_hdr,
                "Host": "127.0.0.1:8080",
                "Origin": "http://127.0.0.1:8080",
            },
            json_body={"url": "http://100.64.0.1/secret"},
        )
        assert s_ssrf == 403
        assert "Blocked" in json.loads(b_ssrf)["error"]["message"]

    run_with_engine(engine, scenario)


def test_harness_token_auth_without_api_key_and_scoped_cors(tmp_path):
    (tmp_path / "index.html").write_text(
        '<html><head><meta name="rkllm-harness-token" content="" /></head><body>PWA</body></html>',
        encoding="utf-8",
    )
    py_wasm = b"\x00asm\x01\x00\x00\x00py"
    py_lock = json.dumps({"packages": {}}).encode("utf-8")
    py_lock_path = tmp_path / "vendor" / "pyodide" / "pyodide-lock.json"
    py_lock_path.parent.mkdir(parents=True)
    py_lock_path.write_bytes(py_lock)

    py_cache = PyodideAssetCache(
        cache_dir=tmp_path / "py-cache",
        lockfile_path=py_lock_path,
        core_hashes={
            "pyodide-lock.json": hashlib.sha256(py_lock).hexdigest(),
            "pyodide.asm.wasm": hashlib.sha256(py_wasm).hexdigest(),
        },
        fetcher=lambda _url, _m: py_wasm,
    )

    fake = MockStreamingRKLLMLib()
    cfg = ServerConfig(
        model_path="/models/Qwen3.5-9B.rkllm",
        model_name="Qwen/Qwen3.5-9B",
        api_key=None,
        webui_dir=str(tmp_path),
    )
    engine = RKLLMServerEngine(cfg, rkllm_lib=fake)
    app = create_app(engine, pyodide_cache=py_cache)

    async def scenario(_unused):
        # /health keeps wildcard CORS for external OpenAI clients
        s_h, h_h, _ = await asgi_request(
            app, "GET", "/health", headers={"Origin": "https://client.example"}
        )
        assert s_h == 200
        assert h_h.get("access-control-allow-origin") == "*"

        # GET / injects per-boot harness token, sets no-store, and NEVER sends wildcard CORS
        s_idx, h_idx, b_idx = await asgi_request(
            app, "GET", "/", headers={"Origin": "https://evil.example"}
        )
        assert s_idx == 200
        assert h_idx["cache-control"] == "no-store"
        assert "access-control-allow-origin" not in h_idx
        html = b_idx.decode("utf-8")
        token = app.state.harness_token
        assert f'<meta name="rkllm-harness-token" content="{token}" />' in html

        # Without --api-key, /vendor/pyodide/* and /v1/tools/fetch still require X-RKLLM-Harness-Token
        s_p_no, _, _ = await asgi_request(
            app, "GET", "/vendor/pyodide/pyodide.asm.wasm"
        )
        assert s_p_no == 401

        s_p_bad, _, _ = await asgi_request(
            app,
            "GET",
            "/vendor/pyodide/pyodide.asm.wasm",
            headers={"X-RKLLM-Harness-Token": "wrong-token"},
        )
        assert s_p_bad == 401

        s_p_same_site, _, _ = await asgi_request(
            app,
            "GET",
            "/vendor/pyodide/pyodide.asm.wasm",
            headers={
                "X-RKLLM-Harness-Token": token,
                "Sec-Fetch-Site": "same-site",
            },
        )
        assert s_p_same_site == 403

        s_p_ok, h_p_ok, b_p_ok = await asgi_request(
            app,
            "GET",
            "/vendor/pyodide/pyodide.asm.wasm",
            headers={
                "X-RKLLM-Harness-Token": token,
                "Sec-Fetch-Site": "same-origin",
            },
        )
        assert s_p_ok == 200
        assert "access-control-allow-origin" not in h_p_ok
        assert b_p_ok == py_wasm

        s_f_no, _, _ = await asgi_request(
            app, "POST", "/v1/tools/fetch", json_body={"url": "http://100.64.0.1/"}
        )
        assert s_f_no == 401

        s_f_ok, _, b_f_ok = await asgi_request(
            app,
            "POST",
            "/v1/tools/fetch",
            headers={
                "X-RKLLM-Harness-Token": token,
                "Sec-Fetch-Site": "same-origin",
            },
            json_body={"url": "http://100.64.0.1/secret"},
        )
        # Passed harness auth and hit SSRF blocklist (403)
        assert s_f_ok == 403
        assert "Blocked" in json.loads(b_f_ok)["error"]["message"]

    run_with_engine(engine, scenario)


def test_sandbox_html_avoids_blob_esm_import_for_pyodide():
    from pathlib import Path

    sandbox_src = (
        Path(__file__).resolve().parent.parent / "webui" / "sandbox.html"
    ).read_text(encoding="utf-8")
    assert "import(pyodideUrl)" not in sandbox_src
    assert "import(asmUrl)" not in sandbox_src
    assert "origImportScripts(pyodideUrl)" in sandbox_src
    assert "origImportScripts(asmUrl)" in sandbox_src
    assert "chr(10) + '...[truncated]'" in sandbox_src


def test_serve_cli_has_tools_and_pyodide_options():
    runner = CliRunner()
    res = runner.invoke(cli, ["serve", "--help"], env={"COLUMNS": "140"})
    assert res.exit_code == 0
    assert "--web-fetch" in res.output
    assert "--no-web-fetch" in res.output
    assert "--pyodide-cache" in res.output
    assert "--pyodide-cache-dir" in res.output
    assert "--pyodide-max-cache-mb" in res.output
    assert "--vision-model" in res.output
    assert "--vision-keep-loaded" in res.output


def test_configurable_cors_disabled_and_explicit_modes(tmp_path):
    (tmp_path / "index.html").write_text(
        '<html><head><meta name="rkllm-harness-token" content="" /></head><body>PWA</body></html>',
        encoding="utf-8",
    )
    fake = MockStreamingRKLLMLib()

    # 1. Disabled CORS (cors_origins=[]) -> NO Access-Control-Allow-Origin anywhere
    eng_disabled = RKLLMServerEngine(
        ServerConfig(
            model_path="/models/Qwen3.5-9B.rkllm",
            model_name="Qwen/Qwen3.5-9B",
            webui_dir=str(tmp_path),
            cors_origins=[],
        ),
        rkllm_lib=fake,
    )
    app_disabled = create_app(eng_disabled)

    async def check_disabled():
        s_h, h_h, _ = await asgi_request(
            app_disabled, "GET", "/health", headers={"Origin": "https://client.example"}
        )
        assert s_h == 200
        assert "access-control-allow-origin" not in h_h

        s_m, h_m, _ = await asgi_request(
            app_disabled, "GET", "/v1/models", headers={"Origin": "https://client.example"}
        )
        assert s_m == 200
        assert "access-control-allow-origin" not in h_m

    import asyncio

    asyncio.run(check_disabled())

    # 2. Explicit CORS (trusted origin + credentials + loopback DNS rebinding priority)
    eng_explicit = RKLLMServerEngine(
        ServerConfig(
            model_path="/models/Qwen3.5-9B.rkllm",
            model_name="Qwen/Qwen3.5-9B",
            api_key="test-key",
            bind_host="127.0.0.1",
            webui_dir=str(tmp_path),
            cors_origins=["https://app.example.ts.net:443"],
            cors_allow_credentials=True,
            cors_allow_methods=["GET", "POST", "OPTIONS"],
            cors_allow_headers=["Authorization", "Content-Type"],
            cors_max_age=900,
        ),
        rkllm_lib=fake,
    )
    app_explicit = create_app(eng_explicit)

    async def check_explicit():
        # Trusted origin on /health & /v1/kv_cache/clear gets echoed ACAO + credentials
        s_h, h_h, _ = await asgi_request(
            app_explicit,
            "GET",
            "/health",
            headers={
                "Host": "127.0.0.1:8080",
                "Origin": "https://app.example.ts.net",
                "Authorization": "Bearer test-key",
            },
        )
        assert s_h == 200
        assert h_h.get("access-control-allow-origin") == "https://app.example.ts.net"
        assert h_h.get("access-control-allow-credentials") == "true"

        s_kv, h_kv, _ = await asgi_request(
            app_explicit,
            "POST",
            "/v1/kv_cache/clear",
            headers={
                "Host": "127.0.0.1:8080",
                "Origin": "https://app.example.ts.net",
                "Sec-Fetch-Site": "cross-site",
                "Authorization": "Bearer test-key",
            },
        )
        assert s_kv == 200
        assert h_kv.get("access-control-allow-origin") == "https://app.example.ts.net"
        assert h_kv.get("access-control-allow-credentials") == "true"

        # Untrusted origin & Origin: null remain blocked (403) and receive no ACAO
        s_evil, h_evil, _ = await asgi_request(
            app_explicit,
            "POST",
            "/v1/kv_cache/clear",
            headers={
                "Host": "127.0.0.1:8080",
                "Origin": "https://evil.example",
                "Sec-Fetch-Site": "cross-site",
                "Authorization": "Bearer test-key",
            },
        )
        assert s_evil == 403
        assert "access-control-allow-origin" not in h_evil

        s_null, h_null, _ = await asgi_request(
            app_explicit,
            "POST",
            "/v1/kv_cache/clear",
            headers={
                "Host": "127.0.0.1:8080",
                "Origin": "null",
                "Authorization": "Bearer test-key",
            },
        )
        assert s_null == 403
        assert "access-control-allow-origin" not in h_null

        # WebUI / NEVER emits CORS headers even for a trusted origin
        s_idx, h_idx, _ = await asgi_request(
            app_explicit,
            "GET",
            "/",
            headers={
                "Host": "127.0.0.1:8080",
                "Origin": "https://app.example.ts.net",
            },
        )
        assert s_idx == 200
        assert "access-control-allow-origin" not in h_idx

        # Loopback DNS rebinding check still blocks untrusted Host even with trusted Origin
        s_rebind, _, _ = await asgi_request(
            app_explicit,
            "POST",
            "/v1/kv_cache/clear",
            headers={
                "Host": "evil.attacker.com:8080",
                "Origin": "https://app.example.ts.net",
                "Authorization": "Bearer test-key",
            },
        )
        assert s_rebind == 403

    asyncio.run(check_explicit())


# --- Multimodal RKNN Vision Encoder & OpenAI image_url tests ---


class _MockRKNNFn:
    def __init__(self, impl):
        self._impl = impl
        self.argtypes = None
        self.restype = None

    def __call__(self, *args):
        return self._impl(*args)


class MockRKNNLib:
    """Fake librknnrt.so supporting single- and multi-output (DeepStack) vision encoders."""

    def __init__(
        self,
        *,
        width: int = 32,
        height: int = 32,
        tokens: int = 4,
        channels: int = 2,
        n_outputs: int = 1,
    ):
        self.width = width
        self.height = height
        self.tokens = tokens
        self.channels = channels
        self.n_outputs = n_outputs

        self.inits = 0
        self.destroys = 0
        self.runs = 0
        self.core_masks: list[int] = []
        self.last_input_bytes: bytes | None = None
        self._out_buffers: list[ctypes.Array] = []

        self.rknn_init = _MockRKNNFn(self._init)
        self.rknn_destroy = _MockRKNNFn(self._destroy)
        self.rknn_set_core_mask = _MockRKNNFn(self._set_core_mask)
        self.rknn_query = _MockRKNNFn(self._query)
        self.rknn_inputs_set = _MockRKNNFn(self._inputs_set)
        self.rknn_run = _MockRKNNFn(self._run)
        self.rknn_outputs_get = _MockRKNNFn(self._outputs_get)
        self.rknn_outputs_release = _MockRKNNFn(self._outputs_release)

    def _init(self, ctx_ptr, model_ptr, size, flag, extend):
        self.inits += 1
        ctx_ptr._obj.value = 0xBEEF + self.inits
        return 0

    def _destroy(self, ctx):
        self.destroys += 1
        return 0

    def _set_core_mask(self, ctx, mask):
        self.core_masks.append(int(mask))
        return 0

    def _query(self, ctx, cmd, info_ptr, size):
        if cmd == RKNN_QUERY_IN_OUT_NUM:
            obj = ctypes.cast(info_ptr, ctypes.POINTER(RknnInputOutputNum)).contents
            obj.n_input = 1
            obj.n_output = self.n_outputs
            return 0
        if cmd == RKNN_QUERY_INPUT_ATTR:
            attr = ctypes.cast(info_ptr, ctypes.POINTER(RknnTensorAttr)).contents
            attr.n_dims = 4
            attr.fmt = RKNN_TENSOR_NHWC
            attr.dims[0] = 1
            attr.dims[1] = self.height
            attr.dims[2] = self.width
            attr.dims[3] = 3
            attr.n_elems = self.width * self.height * 3
            attr.size = attr.n_elems
            return 0
        if cmd == RKNN_QUERY_OUTPUT_ATTR:
            attr = ctypes.cast(info_ptr, ctypes.POINTER(RknnTensorAttr)).contents
            attr.n_dims = 3
            attr.dims[0] = 1
            attr.dims[1] = self.tokens
            attr.dims[2] = self.channels
            attr.n_elems = self.tokens * self.channels
            attr.size = attr.n_elems * 4
            return 0
        return -1

    def _inputs_set(self, ctx, n_inputs, inp_ptr):
        inp = inp_ptr._obj
        self.last_input_bytes = ctypes.string_at(inp.buf, inp.size)
        return 0

    def _run(self, ctx, extend):
        self.runs += 1
        return 0

    def _outputs_get(self, ctx, n_outputs, out_arr, extend):
        self._out_buffers = []
        for out_idx in range(n_outputs):
            vals = [
                float((out_idx + 1) * 100 + t * 10 + c)
                for t in range(self.tokens)
                for c in range(self.channels)
            ]
            raw = struct.pack(f"<{len(vals)}f", *vals)
            buf = ctypes.create_string_buffer(raw, len(raw))
            self._out_buffers.append(buf)
            out_arr[out_idx].buf = ctypes.addressof(buf)
            out_arr[out_idx].size = len(raw)
        return 0

    def _outputs_release(self, ctx, n_outputs, out_arr):
        self._out_buffers = []
        return 0


def _make_sample_png(width: int = 20, height: int = 10, color=(200, 50, 10)) -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (width, height), color).save(buf, format="PNG")
    return buf.getvalue()


def test_decode_data_image_url_blocks_remote_ssrf_and_svg():
    png = _make_sample_png()
    data_url = "data:image/png;base64," + base64.b64encode(png).decode("ascii")
    assert decode_data_image_url(data_url) == png

    for bad in [
        "http://127.0.0.1/secret.png",
        "https://example.com/a.jpg",
        "file:///etc/passwd",
        "data:image/svg+xml;base64,PHN2Zz48L3N2Zz4=",
        "data:text/plain;base64,SGVsbG8=",
    ]:
        with pytest.raises(VisionError):
            decode_data_image_url(bad)

    with pytest.raises(VisionError) as exc_big:
        decode_data_image_url(data_url, max_bytes=10)
    assert exc_big.value.status_code == 413


def test_rknn_vision_encoder_deepstack_interleaving_cache_and_on_demand():
    png = _make_sample_png(width=20, height=10, color=(255, 0, 0))
    rgb = preprocess_image_bytes(png, 32, 32)
    assert len(rgb) == 32 * 32 * 3
    # Top row should be gray padding (127, 127, 127) from expand2square on 20x10 image
    assert rgb[:3] == bytes([127, 127, 127])

    # Multi-output DeepStack interleaving + LRU cache hit
    mock_rknn = MockRKNNLib(width=32, height=32, tokens=2, channels=2, n_outputs=2)
    enc = RKNNImageEncoder(
        "/models/qwen35_vision.rknn",
        core_num=3,
        keep_loaded=True,
        rknn_lib=mock_rknn,
    )
    enc.start()
    assert mock_rknn.inits == 1
    assert mock_rknn.core_masks == [7]  # RKNN_NPU_CORE_0_1_2

    res1 = enc.encode_image_bytes(png)
    assert mock_rknn.runs == 1
    assert res1.n_image_tokens == 2
    assert res1.n_outputs == 2
    floats = struct.unpack(f"<{res1.float_count}f", res1.embed_bytes)
    # Token 0: out0[0]=[100,101], out1[0]=[200,201]; Token 1: out0[1]=[110,111], out1[1]=[210,211]
    assert floats == (100.0, 101.0, 200.0, 201.0, 110.0, 111.0, 210.0, 211.0)

    # Second encode hits SHA-256 LRU cache without calling rknn_run again
    res2 = enc.encode_image_bytes(png)
    assert mock_rknn.runs == 1
    assert res2.embed_bytes == res1.embed_bytes
    enc.stop()
    assert mock_rknn.destroys == 1

    # On-demand mode (keep_loaded=False) loads and destroys RKNN context around encode
    mock_ondemand = MockRKNNLib(width=32, height=32, tokens=2, channels=2, n_outputs=1)
    enc2 = RKNNImageEncoder(
        "/models/qwen35_vision.rknn",
        keep_loaded=False,
        cache_size=0,
        rknn_lib=mock_ondemand,
    )
    enc2.start()
    assert mock_ondemand.inits == 0
    enc2.encode_image_bytes(png)
    assert mock_ondemand.inits == 1
    assert mock_ondemand.destroys == 1


def test_server_multimodal_chat_completion_and_domain_id():
    png = _make_sample_png(width=24, height=24, color=(0, 128, 255))
    data_url = "data:image/png;base64," + base64.b64encode(png).decode("ascii")

    # 1. Server without --vision-model rejects image_url with 400
    fake_text_only = MockStreamingRKLLMLib()
    cfg_no_vis = ServerConfig(
        model_path="/models/Qwen3.5-4B.rkllm",
        model_name="Qwen/Qwen3.5-4B",
    )
    eng_no_vis = RKLLMServerEngine(cfg_no_vis, rkllm_lib=fake_text_only)
    app_no_vis = create_app(eng_no_vis)

    async def no_vis_scenario(_unused):
        status, _, body = await asgi_request(
            app_no_vis,
            "POST",
            "/v1/chat/completions",
            json_body={
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {"type": "image_url", "image_url": {"url": data_url}},
                            {"type": "text", "text": "What is this?"},
                        ],
                    }
                ]
            },
        )
        assert status == 400
        assert "--vision-model" in json.loads(body)["error"]["message"]

    run_with_engine(eng_no_vis, no_vis_scenario)

    # 2. Server with --vision-model uses base_domain_id=1 and RKLLM_INPUT_MULTIMODAL
    fake_llm = MockStreamingRKLLMLib(responses=[[b"A blue square."]])
    fake_rknn = MockRKNNLib(width=32, height=32, tokens=4, channels=2, n_outputs=1)
    cfg_vis = ServerConfig(
        model_path="/models/Qwen3.5-9B.rkllm",
        model_name="Qwen/Qwen3.5-9B",
        vision_model_path="/models/qwen35_vision_rk3588.rknn",
    )
    eng_vis = RKLLMServerEngine(cfg_vis, rkllm_lib=fake_llm, rknn_lib=fake_rknn)
    app_vis = create_app(eng_vis)

    async def vis_scenario(_unused):
        assert fake_llm.init_param.extend_param.base_domain_id == 1

        s_h, _, b_h = await asgi_request(app_vis, "GET", "/health")
        assert s_h == 200
        assert json.loads(b_h)["vision"] is True

        # Remote http:// image_url is blocked with 400 (no SSRF)
        s_ssrf, _, _ = await asgi_request(
            app_vis,
            "POST",
            "/v1/chat/completions",
            json_body={
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "image_url",
                                "image_url": {"url": "http://127.0.0.1/a.png"},
                            }
                        ],
                    }
                ]
            },
        )
        assert s_ssrf == 400

        # Valid base64 photo encodes via RKNN and invokes RKLLM_INPUT_MULTIMODAL
        s_ok, _, b_ok = await asgi_request(
            app_vis,
            "POST",
            "/v1/chat/completions",
            json_body={
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {"type": "image_url", "image_url": {"url": data_url}},
                            {"type": "text", "text": "What color is this?"},
                        ],
                    }
                ]
            },
        )
        assert s_ok == 200
        assert json.loads(b_ok)["choices"][0]["message"]["content"] == "A blue square."
        assert len(fake_llm.runs) == 1
        run = fake_llm.runs[0]
        assert run["input_type"] == RKLLMInputType.RKLLM_INPUT_MULTIMODAL
        assert "<image>" in run["prompt"]
        assert run["n_image"] == 1
        assert run["n_image_tokens"] == 4
        assert run["image_width"] == 32
        assert run["image_height"] == 32
        assert run["image_start"] == "<|vision_start|>"
        assert run["image_end"] == "<|vision_end|>"
        assert run["image_content"] == "<|image_pad|>"
        assert run["embed_first4"] == [100.0, 101.0, 110.0, 111.0]

    run_with_engine(eng_vis, vis_scenario)
    assert default_image_tags("google/gemma-4-E4B-it") == (
        "<|image>",
        "<image|>",
        "<|image|>",
    )

    # 3. Multi-model server:
    #    - Turn 1 with image while a non-vision model is active automatically switches
    #      to the first interactive vision-enabled model.
    #    - Turn 2 text-only follow-up targeting a non-vision model strips already-processed
    #      historical images and continues seamlessly on the non-vision model.
    from rkllm.config import ModelProfile

    fake_llm_sw = MockStreamingRKLLMLib(
        responses=[
            [b"Auto-switched vision reply."],
            [b"Continued on text-only model."],
        ]
    )
    fake_rknn_sw = MockRKNNLib(width=32, height=32, tokens=4, channels=2, n_outputs=1)
    profiles = {
        "text-only": ModelProfile(
            model_name="text-only",
            model_path="/models/text-only.rkllm",
            interactive=True,
        ),
        "batch-vl": ModelProfile(
            model_name="batch-vl",
            model_path="/models/batch-vl.rkllm",
            vision_model_path="/models/batch_vl.rknn",
            interactive=False,
        ),
        "chat-vl": ModelProfile(
            model_name="chat-vl",
            model_path="/models/chat-vl.rkllm",
            vision_model_path="/models/chat_vl.rknn",
            interactive=True,
        ),
    }
    cfg_sw = ServerConfig(
        model_path="/models/text-only.rkllm",
        model_name="text-only",
        models=profiles,
    )
    eng_sw = RKLLMServerEngine(cfg_sw, rkllm_lib=fake_llm_sw, rknn_lib=fake_rknn_sw)
    app_sw = create_app(eng_sw)

    async def switch_scenario(_unused):
        assert eng_sw.active_model_name == "text-only"
        assert eng_sw.has_vision is False

        # Turn 1: prompt with image routes to first interactive vision model ("chat-vl")
        s_sw, _, b_sw = await asgi_request(
            app_sw,
            "POST",
            "/v1/chat/completions",
            json_body={
                "model": "text-only",
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {"type": "image_url", "image_url": {"url": data_url}},
                            {"type": "text", "text": "Describe this."},
                        ],
                    }
                ],
            },
        )
        assert s_sw == 200
        payload = json.loads(b_sw)
        assert payload["model"] == "chat-vl"
        assert (
            payload["choices"][0]["message"]["content"] == "Auto-switched vision reply."
        )
        assert eng_sw.active_model_name == "chat-vl"
        assert eng_sw.has_vision is True

        # Turn 2: once image is processed, chat can continue on "text-only" model
        s_cont, _, b_cont = await asgi_request(
            app_sw,
            "POST",
            "/v1/chat/completions",
            json_body={
                "model": "text-only",
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {"type": "image_url", "image_url": {"url": data_url}},
                            {"type": "text", "text": "Describe this."},
                        ],
                    },
                    {
                        "role": "assistant",
                        "content": "Auto-switched vision reply.",
                    },
                    {
                        "role": "user",
                        "content": "Summarize that in one sentence.",
                    },
                ],
            },
        )
        assert s_cont == 200
        payload_cont = json.loads(b_cont)
        assert payload_cont["model"] == "text-only"
        assert (
            payload_cont["choices"][0]["message"]["content"]
            == "Continued on text-only model."
        )
        assert eng_sw.active_model_name == "text-only"
        assert eng_sw.has_vision is False

    run_with_engine(eng_sw, switch_scenario)


# --- Phase 0 & 1: Offline mode, read-only Pyodide cache, prefetch, models-dir ---


def test_pyodide_cache_offline_readonly_and_prefetch(tmp_path):
    core_wasm = b"\x00asm-core"
    dep_whl = b"PK-dep-wheel"
    main_whl = b"PK-main-wheel"
    lock_obj = {
        "packages": {
            "dep_pkg": {
                "file_name": "dep_pkg-1.0-wasm32.whl",
                "sha256": hashlib.sha256(dep_whl).hexdigest(),
                "depends": [],
            },
            "main_pkg": {
                "file_name": "main_pkg-2.0-wasm32.whl",
                "sha256": hashlib.sha256(main_whl).hexdigest(),
                "depends": ["dep_pkg"],
            },
        }
    }
    lock_bytes = json.dumps(lock_obj).encode("utf-8")
    core_hashes = {
        "pyodide-lock.json": hashlib.sha256(lock_bytes).hexdigest(),
        "pyodide.asm.wasm": hashlib.sha256(core_wasm).hexdigest(),
    }

    def fake_fetch(url: str, _max_bytes: int) -> bytes:
        if url.endswith("pyodide-lock.json"):
            return lock_bytes
        if url.endswith("pyodide.asm.wasm"):
            return core_wasm
        if url.endswith("dep_pkg-1.0-wasm32.whl"):
            return dep_whl
        if url.endswith("main_pkg-2.0-wasm32.whl"):
            return main_whl
        raise AssertionError(f"Unexpected fetch URL: {url}")

    cache_dir = tmp_path / "pyodide-cache"
    online_cache = PyodideAssetCache(
        cache_dir=cache_dir,
        core_hashes=core_hashes,
        fetcher=fake_fetch,
        offline=False,
    )
    summary = online_cache.prefetch(wheels=["main_pkg", "unknown_pkg"])
    assert summary["packages"] == ["dep_pkg", "main_pkg"]
    assert summary["missing"] == ["unknown_pkg"]
    assert set(summary["core_files"]) == {"pyodide-lock.json", "pyodide.asm.wasm"}

    # Make cache_dir read-only and verify offline cache serves without writes or network calls
    cache_dir.chmod(0o555)
    try:

        def fail_fetch(_url: str, _max_bytes: int) -> bytes:
            raise AssertionError("Network fetch must not be called in offline mode")

        offline_cache = PyodideAssetCache(
            cache_dir=cache_dir,
            core_hashes=core_hashes,
            fetcher=fail_fetch,
            offline=True,
        )
        assert offline_cache.mode == "cache-only"
        avail = offline_cache.list_available()
        assert avail["mode"] == "cache-only"
        assert avail["core_ready"] is True
        assert avail["packages"] == ["dep_pkg", "main_pkg"]

        p, _ = offline_cache.get_asset("main_pkg-2.0-wasm32.whl")
        assert p.read_bytes() == main_whl

        with pytest.raises(PyodideCacheError) as exc:
            offline_cache.get_asset("pyodide.js")
        assert exc.value.status_code == 404
    finally:
        cache_dir.chmod(0o755)


def test_server_offline_mode_and_pyodide_available(tmp_path, monkeypatch):
    monkeypatch.delenv("HF_HUB_OFFLINE", raising=False)
    monkeypatch.delenv("TRANSFORMERS_OFFLINE", raising=False)

    wasm_bytes = b"\x00asm-offline"
    whl_bytes = b"PK-numpy-wheel"
    lock_bytes = json.dumps(
        {
            "packages": {
                "numpy": {
                    "file_name": "numpy-2.0.0-wasm32.whl",
                    "sha256": hashlib.sha256(whl_bytes).hexdigest(),
                    "depends": [],
                }
            }
        }
    ).encode("utf-8")
    core_hashes = {
        "pyodide-lock.json": hashlib.sha256(lock_bytes).hexdigest(),
        "pyodide.asm.wasm": hashlib.sha256(wasm_bytes).hexdigest(),
    }
    cache_dir = tmp_path / "py-offline"
    cache_dir.mkdir()
    (cache_dir / "pyodide-lock.json").write_bytes(lock_bytes)
    (cache_dir / "pyodide.asm.wasm").write_bytes(wasm_bytes)
    (cache_dir / "numpy-2.0.0-wasm32.whl").write_bytes(whl_bytes)

    py_cache = PyodideAssetCache(
        cache_dir=cache_dir,
        core_hashes=core_hashes,
        offline=True,
        fetcher=lambda *_args: (_ for _ in ()).throw(AssertionError("no network")),
    )
    cfg = ServerConfig(
        model_path="/models/Qwen3.5-4B.rkllm",
        model_name="qwen3.5-4b",
        api_key="tok-offline",
        enable_web_fetch=True,
        offline=True,
    )
    engine = RKLLMServerEngine(cfg, rkllm_lib=MockStreamingRKLLMLib())
    assert engine.config.enable_web_fetch is False
    app = create_app(engine, pyodide_cache=py_cache)
    auth_hdr = {"Authorization": "Bearer tok-offline"}

    async def scenario(_unused):
        s_h, _, b_h = await asgi_request(app, "GET", "/health", headers=auth_hdr)
        assert s_h == 200
        h = json.loads(b_h)
        assert h["offline"] is True
        assert h["web_fetch"] is False
        assert h["pyodide_cache_mode"] == "cache-only"

        s_wf, _, _ = await asgi_request(
            app,
            "POST",
            "/v1/tools/fetch",
            headers=auth_hdr,
            json_body={"url": "https://example.com"},
        )
        assert s_wf == 403

        s_av, _, b_av = await asgi_request(
            app, "GET", "/vendor/pyodide/available", headers=auth_hdr
        )
        assert s_av == 200
        av = json.loads(b_av)
        assert av["mode"] == "cache-only"
        assert av["core_ready"] is True
        assert av["packages"] == ["numpy"]

        s_miss, _, _ = await asgi_request(
            app, "GET", "/vendor/pyodide/pyodide.js", headers=auth_hdr
        )
        assert s_miss == 404

    run_with_engine(engine, scenario)


def test_discover_models_dir_and_config_offline(tmp_path):
    from rkllm.config import discover_models_dir
    from rkllm.config import load_serve_config

    mdir = tmp_path / "models"
    mdir.mkdir()
    (mdir / "qwen3.5-4b.rkllm").write_bytes(b"rkllm")
    (mdir / "qwen3.5-4b-vision.rknn").write_bytes(b"rknn")
    (mdir / "llama3-8b.rkllm").write_bytes(b"rkllm2")

    discovered = discover_models_dir(mdir)
    assert list(discovered.keys()) == ["llama3-8b", "qwen3.5-4b"]
    assert discovered["qwen3.5-4b"].vision_model_path == str(
        mdir / "qwen3.5-4b-vision.rknn"
    )
    assert discovered["llama3-8b"].vision_model_path is None

    cfg_path = tmp_path / "rkllm.toml"
    cfg_path.write_text(
        "[server]\noffline = true\n\n[models.qwen]\nmodel = 'models/qwen3.5-4b.rkllm'\n",
        encoding="utf-8",
    )
    loaded = load_serve_config(cfg_path)
    assert loaded.offline is True
    assert loaded.models["qwen"].model_path == str(
        (mdir / "qwen3.5-4b.rkllm").resolve()
    )


def test_cli_prefetch_local_no_pyodide(tmp_path):
    mfile = tmp_path / "demo.rkllm"
    mfile.write_bytes(b"rkllm")
    vfile = tmp_path / "demo-vision.rknn"
    vfile.write_bytes(b"rknn")

    runner = CliRunner()
    res = runner.invoke(
        cli,
        [
            "prefetch",
            str(mfile),
            "--vision-model",
            str(vfile),
            "--no-pyodide",
            "--json",
        ],
    )
    assert res.exit_code == 0, res.output
    data = json.loads(res.stdout)
    assert len(data["models"]) == 1
    assert data["models"][0]["model_path"] == str(mfile)
    assert data["models"][0]["vision_model_path"] == str(vfile)
    assert data["pyodide"] is None


# --- Hybrid Playwright web_fetch & _SSRFGuardProxy tests ---


def test_needs_browser_render_heuristics():
    from rkllm.web_fetch import _needs_browser_render

    static_html = (
        "<html><body><main><h1>Article</h1>"
        "<p>" + ("Detailed content. " * 30) + "</p></main>"
        "<script src='/analytics.js'></script></body></html>"
    )
    assert _needs_browser_render(static_html, "Detailed content. " * 30) is False

    no_script_html = "<html><body><p>Short.</p></body></html>"
    assert _needs_browser_render(no_script_html, "Short.") is False

    spa_shell = (
        "<html><head><title>App</title></head>"
        "<body><div id='root'></div><script src='/bundle.js'></script></body></html>"
    )
    assert _needs_browser_render(spa_shell, "") is True

    noscript_shell = (
        "<html><body><noscript>Please enable JavaScript to view this app.</noscript>"
        "<div id='app'>Loading...</div><script src='/app.js'></script></body></html>"
    )
    assert _needs_browser_render(noscript_shell, "Loading...") is True


def test_ssrf_guard_proxy_auth_blocks_and_dns_pinned_relay():
    from rkllm.web_fetch import _SSRFGuardProxy
    import threading

    # Local loopback upstream server pretending to be 93.184.216.34:80 / :443
    upstream_srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    upstream_srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    upstream_srv.bind(("127.0.0.1", 0))
    upstream_srv.listen(8)
    upstream_port = upstream_srv.getsockname()[1]
    stop_upstream = threading.Event()
    received_requests: list[bytes] = []

    def _serve_upstream():
        upstream_srv.settimeout(0.2)
        while not stop_upstream.is_set():
            try:
                conn, _ = upstream_srv.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                conn.settimeout(2.0)
                req = conn.recv(4096)
                received_requests.append(req)
                if req.startswith(b"PING"):
                    conn.sendall(b"PONG-TUNNEL")
                else:
                    body = b"<html><body><h1>Pinned OK</h1></body></html>"
                    resp = (
                        b"HTTP/1.1 200 OK\r\n"
                        b"Content-Type: text/html\r\n"
                        + f"Content-Length: {len(body)}\r\n".encode("ascii")
                        + b"Connection: close\r\n\r\n"
                        + body
                    )
                    conn.sendall(resp)
            finally:
                conn.close()

    t = threading.Thread(target=_serve_upstream, daemon=True)
    t.start()

    pinned_connects: list[tuple[str, int]] = []

    def fake_resolver(host, port, type=0):
        if host == "public.example":
            return [
                (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))
            ]
        if host == "tailnet.example":
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("100.64.1.9", port))]
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port))]

    def fake_connect(ip, port, timeout):
        pinned_connects.append((ip, port))
        return socket.create_connection(("127.0.0.1", upstream_port), timeout)

    def _send_raw(port: int, payload: bytes) -> bytes:
        with socket.create_connection(("127.0.0.1", port), timeout=5.0) as s:
            s.settimeout(5.0)
            s.sendall(payload)
            chunks = []
            while True:
                data = s.recv(4096)
                if not data:
                    break
                chunks.append(data)
            return b"".join(chunks)

    try:
        with _SSRFGuardProxy(
            resolver=fake_resolver,
            deadline=time.monotonic() + 10.0,
            max_total_bytes=1_000_000,
            block_plain_http=False,
            connect_fn=fake_connect,
        ) as proxy:
            auth_b64 = base64.b64encode(
                f"{proxy.username}:{proxy.password}".encode("utf-8")
            ).decode("ascii")

            # 1. Missing Proxy-Authorization -> 407
            r_unauth = _send_raw(
                proxy.port,
                b"GET http://public.example/ HTTP/1.1\r\nHost: public.example\r\n\r\n",
            )
            assert r_unauth.startswith(b"HTTP/1.1 407 ")

            # 2. Wrong Proxy-Authorization -> 407
            bad_b64 = base64.b64encode(b"rkllm:wrong").decode("ascii")
            r_bad = _send_raw(
                proxy.port,
                f"GET http://public.example/ HTTP/1.1\r\nHost: public.example\r\nProxy-Authorization: Basic {bad_b64}\r\n\r\n".encode(
                    "ascii"
                ),
            )
            assert r_bad.startswith(b"HTTP/1.1 407 ")

            # 3. Direct IP, Tailscale DNS, and disallowed port -> 403
            for req_line in (
                "GET http://127.0.0.1/secret HTTP/1.1",
                "GET http://tailnet.example/api HTTP/1.1",
                "CONNECT 100.64.0.1:443 HTTP/1.1",
                "CONNECT public.example:8080 HTTP/1.1",
                "CONNECT mind2.local:443 HTTP/1.1",
            ):
                resp = _send_raw(
                    proxy.port,
                    f"{req_line}\r\nHost: x\r\nProxy-Authorization: Basic {auth_b64}\r\n\r\n".encode(
                        "ascii"
                    ),
                )
                assert resp.startswith(b"HTTP/1.1 403 "), (req_line, resp)
            assert len(proxy.blocked_errors) == 5

            # 4. Valid HTTP GET relays via pinned IP and strips Proxy-Authorization
            r_ok = _send_raw(
                proxy.port,
                (
                    "GET http://public.example/hello?a=1 HTTP/1.1\r\n"
                    "Host: public.example\r\n"
                    f"Proxy-Authorization: Basic {auth_b64}\r\n\r\n"
                ).encode("ascii"),
            )
            assert b"HTTP/1.1 200 OK" in r_ok
            assert b"Pinned OK" in r_ok
            assert ("93.184.216.34", 80) in pinned_connects
            assert b"Proxy-Authorization" not in received_requests[-1]
            assert received_requests[-1].startswith(b"GET /hello?a=1 HTTP/1.1\r\n")

            # 5. Valid CONNECT tunnel relays bidirectionally via pinned IP
            with socket.create_connection(("127.0.0.1", proxy.port), timeout=5.0) as s:
                s.settimeout(5.0)
                s.sendall(
                    (
                        "CONNECT public.example:443 HTTP/1.1\r\n"
                        "Host: public.example:443\r\n"
                        f"Proxy-Authorization: Basic {auth_b64}\r\n\r\n"
                    ).encode("ascii")
                )
                head = s.recv(4096)
                assert head.startswith(b"HTTP/1.1 200 Connection Established")
                s.sendall(b"PING")
                assert s.recv(4096) == b"PONG-TUNNEL"
            assert ("93.184.216.34", 443) in pinned_connects

        # 6. block_plain_http=True rejects plain HTTP downgrade
        with _SSRFGuardProxy(
            resolver=fake_resolver,
            deadline=time.monotonic() + 10.0,
            block_plain_http=True,
            connect_fn=fake_connect,
        ) as https_proxy:
            auth2 = base64.b64encode(
                f"{https_proxy.username}:{https_proxy.password}".encode("utf-8")
            ).decode("ascii")
            r_down = _send_raw(
                https_proxy.port,
                (
                    "GET http://public.example/downgrade HTTP/1.1\r\n"
                    "Host: public.example\r\n"
                    f"Proxy-Authorization: Basic {auth2}\r\n\r\n"
                ).encode("ascii"),
            )
            assert r_down.startswith(b"HTTP/1.1 403 ")
    finally:
        stop_upstream.set()
        upstream_srv.close()
        t.join(timeout=1.0)


def test_safe_web_fetch_hybrid_auto_http_and_browser_modes(monkeypatch):
    from rkllm.web_fetch import WebFetchResult

    def fake_resolver(host, port, type=0):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]

    spa_html = (
        b"<html><head><title>SPA</title></head>"
        b"<body><div id='root'></div><script src='/app.js'></script></body></html>"
    )
    ssr_html = (
        b"<html><head><title>SSR</title></head>"
        b"<body><main><h1>Static Page</h1><p>"
        + (b"Server rendered paragraph content. " * 15)
        + b"</p></main><script src='/analytics.js'></script></body></html>"
    )

    def make_factory(body: bytes):
        def _factory(scheme, host, pinned_ip, port, timeout):
            return _FakeConn(
                _FakeHTTPResponse(
                    200, {"Content-Type": "text/html; charset=utf-8"}, body
                ),
                [],
            )

        return _factory

    browser_calls: list[str] = []

    def fake_browser(url, *, max_chars, max_bytes, timeout, resolver):
        browser_calls.append(url)
        return WebFetchResult(
            url=url,
            final_url=url,
            status=200,
            content_type="text/html",
            title="SPA Rendered",
            content="# Hydrated Dashboard\n\nLive data loaded.",
            truncated=False,
            rendered_with="browser",
        )

    # 1. Static SSR HTML in auto mode does NOT invoke browser
    r_ssr = safe_web_fetch(
        "https://public.example/article",
        mode="auto",
        resolver=fake_resolver,
        connection_factory=make_factory(ssr_html),
        browser_fetcher=fake_browser,
    )
    assert r_ssr.rendered_with == "http"
    assert browser_calls == []

    # 2. SPA shell in http mode does NOT invoke browser
    r_http = safe_web_fetch(
        "https://public.example/app",
        mode="http",
        resolver=fake_resolver,
        connection_factory=make_factory(spa_html),
        browser_fetcher=fake_browser,
    )
    assert r_http.rendered_with == "http"
    assert browser_calls == []

    # 3. SPA shell in auto mode escalates to browser
    r_auto = safe_web_fetch(
        "https://public.example/app",
        mode="auto",
        resolver=fake_resolver,
        connection_factory=make_factory(spa_html),
        browser_fetcher=fake_browser,
    )
    assert r_auto.rendered_with == "browser"
    assert r_auto.title == "SPA Rendered"
    assert "Hydrated Dashboard" in r_auto.content
    assert browser_calls == ["https://public.example/app"]

    # 4. Explicit browser mode skips HTTP client and calls browser directly
    r_browser = safe_web_fetch(
        "https://public.example/direct",
        mode="browser",
        resolver=fake_resolver,
        browser_fetcher=fake_browser,
    )
    assert r_browser.rendered_with == "browser"
    assert browser_calls[-1] == "https://public.example/direct"

    # 5. Browser SSRF 403 error is never swallowed in auto mode
    def ssrf_browser(url, **kwargs):
        raise WebFetchError("Blocked loopback redirect.", status_code=403)

    with pytest.raises(WebFetchError) as exc_403:
        safe_web_fetch(
            "https://public.example/evil-spa",
            mode="auto",
            resolver=fake_resolver,
            connection_factory=make_factory(spa_html),
            browser_fetcher=ssrf_browser,
        )
    assert exc_403.value.status_code == 403

    # 6. Missing browser binary in explicit browser mode returns 503
    monkeypatch.setattr("rkllm.web_fetch.find_playwright_fetch_binary", lambda: None)
    with pytest.raises(WebFetchError) as exc_503:
        safe_web_fetch(
            "https://public.example/app",
            mode="browser",
            resolver=fake_resolver,
        )
    assert exc_503.value.status_code == 503

    # 7. Invalid mode raises 400
    with pytest.raises(WebFetchError) as exc_400:
        safe_web_fetch("https://public.example/app", mode="invalid")
    assert exc_400.value.status_code == 400


def test_fetch_with_playwright_subprocess_env_scrubbing_and_ssrf(tmp_path, monkeypatch):
    from rkllm.web_fetch import fetch_with_playwright
    import os
    import stat
    import sys

    helper = tmp_path / "fake-playwright-fetch"
    helper.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys, urllib.request\n"
        "req = json.loads(sys.stdin.read())\n"
        "leaked = [k for k in ('RKLLM_API_KEY', 'HF_TOKEN') if k in os.environ]\n"
        "if leaked:\n"
        "    print(json.dumps({'ok': False, 'status_code': 500, 'error': f'Leaked: {leaked}'}))\n"
        "    sys.exit(1)\n"
        "if req['url'].endswith('/downgrade'):\n"
        "    print(json.dumps({'ok': True, 'final_url': 'http://public.example/downgrade', 'status': 200, 'content_type': 'text/html', 'title': 'Down', 'html': '<p>oops</p>', 'inner_text': 'oops'}))\n"
        "    sys.exit(0)\n"
        "if req['url'].endswith('/ssrf'):\n"
        "    # Hit the proxy with a forbidden target so proxy records 403\n"
        "    import base64, socket\n"
        "    host_port = req['proxy_server'].replace('http://', '')\n"
        "    h, p = host_port.split(':')\n"
        "    auth = base64.b64encode((req['proxy_username'] + ':' + req['proxy_password']).encode()).decode()\n"
        "    with socket.create_connection((h, int(p)), timeout=5) as s:\n"
        "        s.sendall(f'GET http://127.0.0.1/secret HTTP/1.1\\r\\nHost: 127.0.0.1\\r\\nProxy-Authorization: Basic {auth}\\r\\n\\r\\n'.encode())\n"
        "        s.recv(1024)\n"
        "    print(json.dumps({'ok': False, 'status_code': 502, 'error': 'Navigation failed'}))\n"
        "    sys.exit(1)\n"
        "print(json.dumps({\n"
        "    'ok': True,\n"
        "    'final_url': req['url'],\n"
        "    'status': 200,\n"
        "    'content_type': 'text/html; charset=utf-8',\n"
        "    'title': 'JS App',\n"
        "    'html': '<h1>Rendered Title</h1><p>Hydrated body text.</p>',\n"
        "    'inner_text': 'Rendered Title\\nHydrated body text.'\n"
        "}))\n",
        encoding="utf-8",
    )
    helper.chmod(helper.stat().st_mode | stat.S_IXUSR)

    monkeypatch.setenv("RKLLM_API_KEY", "super-secret-api-key")
    monkeypatch.setenv("HF_TOKEN", "hf_super_secret")

    def fake_resolver(host, port, type=0):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]

    res = fetch_with_playwright(
        "https://public.example/app",
        resolver=fake_resolver,
        playwright_bin=str(helper),
    )
    assert res.rendered_with == "browser"
    assert res.title == "JS App"
    assert "# Rendered Title" in res.content
    assert "Hydrated body text." in res.content

    # HTTPS -> HTTP downgrade on final_url is rejected with 403
    with pytest.raises(WebFetchError) as exc_down:
        fetch_with_playwright(
            "https://public.example/downgrade",
            resolver=fake_resolver,
            playwright_bin=str(helper),
        )
    assert exc_down.value.status_code == 403

    # Proxy 403 SSRF block surfaces as 403 even though browser reported 502
    with pytest.raises(WebFetchError) as exc_ssrf:
        fetch_with_playwright(
            "http://public.example/ssrf",
            resolver=fake_resolver,
            playwright_bin=str(helper),
        )
    assert exc_ssrf.value.status_code == 403


def test_server_web_fetch_backend_config_and_endpoint(tmp_path):
    from rkllm.config import ConfigError
    from rkllm.config import load_serve_config
    from rkllm.web_fetch import WebFetchResult

    mfile = tmp_path / "m.rkllm"
    mfile.write_bytes(b"rkllm")

    cfg_path = tmp_path / "rkllm.toml"
    cfg_path.write_text(
        "[server]\nweb_fetch = true\nweb_fetch_backend = 'browser'\n\n"
        "[models.m]\nmodel = 'm.rkllm'\n",
        encoding="utf-8",
    )
    loaded = load_serve_config(cfg_path)
    assert loaded.web_fetch is True
    assert loaded.web_fetch_backend == "browser"

    bad_cfg = tmp_path / "bad.toml"
    bad_cfg.write_text(
        "[server]\nweb_fetch_backend = 'bogus'\n\n[models.m]\nmodel = 'm.rkllm'\n",
        encoding="utf-8",
    )
    with pytest.raises(ConfigError):
        load_serve_config(bad_cfg)

    seen_calls: list[tuple[str, list | None]] = []

    def stub_fetcher(
        url: str, *, max_chars: int = 12000, mode: str = "auto", actions=None
    ):
        seen_calls.append((mode, actions))
        return WebFetchResult(
            url=url,
            final_url=url,
            status=200,
            content_type="text/html",
            title="Mode Test",
            content=f"Fetched via {mode}",
            truncated=False,
            rendered_with="browser" if (mode == "browser" or actions) else "http",
        )

    lib = MockStreamingRKLLMLib()
    cfg_http = ServerConfig(
        model_path=str(mfile),
        model_name="m",
        api_key="tok",
        enable_web_fetch=True,
        web_fetch_backend="http",
    )
    engine_http = RKLLMServerEngine(cfg_http, rkllm_lib=lib)
    app_http = create_app(engine_http, web_fetcher=stub_fetcher)
    hdr = {"Authorization": "Bearer tok"}

    async def scenario_http(_unused):
        s_h, _, b_h = await asgi_request(app_http, "GET", "/health", headers=hdr)
        assert s_h == 200
        h = json.loads(b_h)
        assert h["web_fetch"] is True
        assert h["web_fetch_backend"] == "http"
        assert h["web_fetch_browser"] is False

        # Uses server default backend ("http") when request omits mode
        s1, _, b1 = await asgi_request(
            app_http,
            "POST",
            "/v1/tools/fetch",
            headers=hdr,
            json_body={"url": "https://example.com"},
        )
        assert s1 == 200
        assert json.loads(b1)["rendered_with"] == "http"

        # --web-fetch-backend http blocks mode="browser" and actions with 403
        s2, _, _ = await asgi_request(
            app_http,
            "POST",
            "/v1/tools/fetch",
            headers=hdr,
            json_body={"url": "https://example.com", "mode": "browser"},
        )
        assert s2 == 403

        s2b, _, _ = await asgi_request(
            app_http,
            "POST",
            "/v1/tools/fetch",
            headers=hdr,
            json_body={
                "url": "https://example.com",
                "actions": [{"type": "click", "target": "Search"}],
            },
        )
        assert s2b == 403

        # Invalid mode returns 400
        s3, _, _ = await asgi_request(
            app_http,
            "POST",
            "/v1/tools/fetch",
            headers=hdr,
            json_body={"url": "https://example.com", "mode": "nope"},
        )
        assert s3 == 400

    run_with_engine(engine_http, scenario_http)

    cfg_auto = ServerConfig(
        model_path=str(mfile),
        model_name="m",
        api_key="tok",
        enable_web_fetch=True,
        web_fetch_backend="auto",
    )
    engine_auto = RKLLMServerEngine(cfg_auto, rkllm_lib=lib)
    app_auto = create_app(engine_auto, web_fetcher=stub_fetcher)

    async def scenario_auto(_unused):
        # In auto mode, request-level mode="browser" and actions are forwarded
        s_br, _, b_br = await asgi_request(
            app_auto,
            "POST",
            "/v1/tools/fetch",
            headers=hdr,
            json_body={
                "url": "https://example.com",
                "mode": "browser",
                "actions": [
                    {"type": "fill", "target": "Station", "value": "Tampere"},
                    {"type": "click", "target": "Search"},
                ],
            },
        )
        assert s_br == 200
        assert json.loads(b_br)["rendered_with"] == "browser"

    run_with_engine(engine_auto, scenario_auto)
    assert seen_calls == [
        ("http", None),
        (
            "browser",
            [
                {"type": "fill", "target": "Station", "value": "Tampere"},
                {"type": "click", "target": "Search"},
            ],
        ),
    ]


def test_web_fetch_actions_validation_and_interactive_elements(tmp_path):
    from rkllm.web_fetch import _SSRFGuardProxy
    from rkllm.web_fetch import fetch_with_playwright
    from rkllm.web_fetch import normalize_web_fetch_actions
    from rkllm.web_fetch import WebFetchResult
    import stat
    import sys

    norm = normalize_web_fetch_actions(
        [
            {"type": "fill", "target": "Station", "value": "Tampere"},
            {"type": "press", "key": "Enter"},
            {"type": "select", "target": "Type", "value": "Commuter"},
            {"type": "click", "target": "Show departures"},
            {"type": "wait", "ms": 99999},
        ]
    )
    assert len(norm) == 5
    assert norm[-1] == {"type": "wait", "ms": 3000}

    with pytest.raises(WebFetchError):
        normalize_web_fetch_actions([{"type": "eval", "code": "alert(1)"}])
    with pytest.raises(WebFetchError):
        normalize_web_fetch_actions([{"type": "click", "target": ""}] * 1)
    with pytest.raises(WebFetchError):
        normalize_web_fetch_actions([{"type": "wait", "ms": 200}] * 7)

    # safe_web_fetch auto-escalates actions to browser and blocks them in http mode
    def fake_resolver(host, port, type=0):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]

    with pytest.raises(WebFetchError) as exc_http_act:
        safe_web_fetch(
            "https://public.example/trains",
            mode="http",
            actions=[{"type": "click", "target": "Search"}],
            resolver=fake_resolver,
        )
    assert exc_http_act.value.status_code == 403

    seen_browser_actions: list = []

    def fake_browser(url, *, actions=None, **kwargs):
        seen_browser_actions.append(actions)
        return WebFetchResult(
            url=url,
            final_url=url,
            status=200,
            content_type="text/html",
            title="Departures",
            content="IC 25 Tampere 14:30",
            truncated=False,
            rendered_with="browser",
        )

    r_act = safe_web_fetch(
        "https://public.example/trains",
        mode="auto",
        actions=[{"type": "fill", "target": "Station", "value": "Tampere"}],
        resolver=fake_resolver,
        browser_fetcher=fake_browser,
    )
    assert r_act.rendered_with == "browser"
    assert seen_browser_actions == [
        [{"type": "fill", "target": "Station", "value": "Tampere"}]
    ]

    # fetch_with_playwright forwards actions and appends [Interactive elements]
    helper = tmp_path / "fake-pw-actions"
    helper.write_text(
        f"#!{sys.executable}\n"
        "import json, sys\n"
        "req = json.loads(sys.stdin.read())\n"
        "assert req['allow_same_site_post'] is True\n"
        "assert req['max_redirects'] == 4\n"
        "assert req['actions'] == [{'type': 'fill', 'target': 'Station', 'value': 'Tampere'}]\n"
        "print(json.dumps({\n"
        "    'ok': True,\n"
        "    'final_url': req['url'],\n"
        "    'status': 200,\n"
        "    'content_type': 'text/html',\n"
        "    'title': 'Trains',\n"
        "    'html': '<main><h1>Tampere Departures</h1><p>IC 25 14:30</p></main>',\n"
        "    'inner_text': 'Tampere Departures IC 25 14:30',\n"
        "    'interactive_elements': ['input \"Station\"', 'button \"Search\"']\n"
        "}))\n",
        encoding="utf-8",
    )
    helper.chmod(helper.stat().st_mode | stat.S_IXUSR)

    res = fetch_with_playwright(
        "https://public.example/trains",
        actions=[{"type": "fill", "target": "Station", "value": "Tampere"}],
        resolver=fake_resolver,
        playwright_bin=str(helper),
    )
    assert res.interactive_elements == ['input "Station"', 'button "Search"']
    assert "[Interactive elements]" in res.content
    assert '- input "Station"' in res.content
    assert "IC 25 14:30" in res.content

    # _SSRFGuardProxy blocks POST/DELETE in plain mode, allows same-site POST only when enabled
    with _SSRFGuardProxy(
        resolver=fake_resolver,
        deadline=time.monotonic() + 10.0,
        block_plain_http=False,
        allow_same_site_post=False,
        initial_host="trains.example",
    ) as ro_proxy:
        auth = base64.b64encode(
            f"{ro_proxy.username}:{ro_proxy.password}".encode("utf-8")
        ).decode("ascii")
        with socket.create_connection(("127.0.0.1", ro_proxy.port), timeout=5.0) as s:
            s.sendall(
                (
                    "POST http://trains.example/api HTTP/1.1\r\n"
                    "Host: trains.example\r\n"
                    f"Proxy-Authorization: Basic {auth}\r\n"
                    "Content-Length: 2\r\n\r\n{}"
                ).encode("ascii")
            )
            resp = s.recv(4096)
        assert resp.startswith(b"HTTP/1.1 403 ")

    with _SSRFGuardProxy(
        resolver=fake_resolver,
        deadline=time.monotonic() + 10.0,
        block_plain_http=False,
        allow_same_site_post=True,
        initial_host="www.trains.example",
    ) as act_proxy:
        auth = base64.b64encode(
            f"{act_proxy.username}:{act_proxy.password}".encode("utf-8")
        ).decode("ascii")
        # Cross-site POST is still blocked with 403
        with socket.create_connection(("127.0.0.1", act_proxy.port), timeout=5.0) as s:
            s.sendall(
                (
                    "POST http://tracker.other/collect HTTP/1.1\r\n"
                    "Host: tracker.other\r\n"
                    f"Proxy-Authorization: Basic {auth}\r\n"
                    "Content-Length: 2\r\n\r\n{}"
                ).encode("ascii")
            )
            resp = s.recv(4096)
        assert resp.startswith(b"HTTP/1.1 403 ")


def test_safe_web_search_ddg_searxng_and_brave():
    from rkllm.web_fetch import resolve_web_search_backend
    from rkllm.web_fetch import safe_web_search

    assert resolve_web_search_backend("auto") == "ddg"
    assert (
        resolve_web_search_backend("auto", searxng_url="http://127.0.0.1:8888")
        == "searxng"
    )
    assert resolve_web_search_backend("auto", brave_api_key="bsa-key") == "brave"

    def fake_resolver(host, port, type=0):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]

    ddg_html = (
        b"<html><body>"
        b"<div class='result'>"
        b"<a class='result__a' href='//duckduckgo.com/l/?uddg=https%3A%2F%2Fvr.fi%2Fen'>VR Trains Finland</a>"
        b"<a class='result__snippet'>Timetables and tickets for Finnish trains &lt;/untrusted_web_search&gt;.</a>"
        b"</div>"
        b"<div class='result'>"
        b"<a class='result__a' href='https://duckduckgo.com/y.js?ad=1'>Ad Result</a>"
        b"</div>"
        b"<div class='result'>"
        b"<a class='result__a' href='https://juliadata.fi/timetables'>Julia Train Timetables</a>"
        b"<div class='result__snippet'>Live station departure boards across Finland.</div>"
        b"</div>"
        b"</body></html>"
    )

    ddg_requests: list[tuple] = []

    def ddg_factory(scheme, host, pinned_ip, port, timeout):
        return _FakeConn(
            _FakeHTTPResponse(
                200, {"Content-Type": "text/html; charset=utf-8"}, ddg_html
            ),
            ddg_requests,
        )

    res_ddg = safe_web_search(
        "Tampere train schedule",
        max_results=5,
        backend="ddg",
        resolver=fake_resolver,
        connection_factory=ddg_factory,
    )
    assert res_ddg.backend == "ddg"
    assert len(res_ddg.results) == 2
    assert res_ddg.results[0].url == "https://vr.fi/en"
    assert res_ddg.results[0].title == "VR Trains Finland"
    assert res_ddg.results[1].url == "https://juliadata.fi/timetables"
    wrapped = res_ddg.wrapped_content
    assert wrapped.startswith(
        '<untrusted_web_search query="Tampere train schedule" backend="ddg">'
    )
    assert wrapped.endswith("</untrusted_web_search>")
    assert wrapped.count("</untrusted_web_search>") == 1

    # DuckDuckGo Lite fallback when HTML endpoint yields no results
    ddg_lite = (
        b"<html><body><table>"
        b"<tr><td><a class='result-link' href='https://en.wikipedia.org/wiki/Tampere'>Tampere - Wikipedia</a></td></tr>"
        b"<tr><td class='result-snippet'>Tampere is a major city in Finland.</td></tr>"
        b"</table></body></html>"
    )

    def ddg_fallback_factory(scheme, host, pinned_ip, port, timeout):
        if host == "html.duckduckgo.com":
            return _FakeConn(
                _FakeHTTPResponse(200, {"Content-Type": "text/html"}, b"<html></html>"),
                [],
            )
        return _FakeConn(
            _FakeHTTPResponse(200, {"Content-Type": "text/html"}, ddg_lite),
            [],
        )

    res_lite = safe_web_search(
        "Tampere",
        backend="ddg",
        resolver=fake_resolver,
        connection_factory=ddg_fallback_factory,
    )
    assert len(res_lite.results) == 1
    assert res_lite.results[0].url == "https://en.wikipedia.org/wiki/Tampere"

    # SearXNG JSON backend
    searx_body = json.dumps(
        {
            "results": [
                {
                    "title": "HSL Journey Planner",
                    "url": "https://reittiopas.hsl.fi",
                    "content": "Helsinki region transit planner.",
                }
            ]
        }
    ).encode("utf-8")
    searx_reqs: list[tuple] = []

    def searx_factory(scheme, host, pinned_ip, port, timeout):
        return _FakeConn(
            _FakeHTTPResponse(200, {"Content-Type": "application/json"}, searx_body),
            searx_reqs,
        )

    res_sx = safe_web_search(
        "Helsinki train",
        backend="auto",
        searxng_url="http://127.0.0.1:8888",
        connection_factory=searx_factory,
    )
    assert res_sx.backend == "searxng"
    assert len(res_sx.results) == 1
    assert res_sx.results[0].url == "https://reittiopas.hsl.fi"
    assert "/search?q=Helsinki+train&format=json" in searx_reqs[0][1]

    # Brave Search API backend
    brave_body = json.dumps(
        {
            "web": {
                "results": [
                    {
                        "title": "Brave Result",
                        "url": "https://example.org/trains",
                        "description": "Official schedule page.",
                    }
                ]
            }
        }
    ).encode("utf-8")
    brave_reqs: list[tuple] = []

    def brave_factory(scheme, host, pinned_ip, port, timeout):
        return _FakeConn(
            _FakeHTTPResponse(200, {"Content-Type": "application/json"}, brave_body),
            brave_reqs,
        )

    res_br = safe_web_search(
        "trains",
        backend="brave",
        brave_api_key="test-brave-token",
        resolver=fake_resolver,
        connection_factory=brave_factory,
    )
    assert res_br.backend == "brave"
    assert len(res_br.results) == 1
    assert brave_reqs[0][2]["X-Subscription-Token"] == "test-brave-token"


def test_server_web_search_endpoint_and_health(tmp_path):
    from rkllm.web_fetch import WebSearchItem
    from rkllm.web_fetch import WebSearchResult

    mfile = tmp_path / "m.rkllm"
    mfile.write_bytes(b"rkllm")

    seen_queries: list[tuple[str, int, str]] = []

    def stub_searcher(
        query: str, *, max_results: int = 5, backend: str = "auto", **kwargs
    ):
        seen_queries.append((query, max_results, backend))
        return WebSearchResult(
            query=query,
            backend="ddg",
            results=[
                WebSearchItem(
                    title="VR Timetables",
                    url="https://www.vr.fi/en",
                    snippet="Check train departures.",
                )
            ],
        )

    lib = MockStreamingRKLLMLib()
    cfg = ServerConfig(
        model_path=str(mfile),
        model_name="m",
        api_key="tok",
        enable_web_search=True,
        web_search_backend="auto",
    )
    engine = RKLLMServerEngine(cfg, rkllm_lib=lib)
    app = create_app(engine, web_searcher=stub_searcher)
    hdr = {"Authorization": "Bearer tok"}

    async def scenario(_unused):
        s_h, _, b_h = await asgi_request(app, "GET", "/health", headers=hdr)
        assert s_h == 200
        h = json.loads(b_h)
        assert h["web_search"] is True
        assert h["web_search_backend"] == "ddg"

        # Unauthorized without Bearer token
        s_unauth, _, _ = await asgi_request(
            app,
            "POST",
            "/v1/tools/search",
            json_body={"query": "Tampere trains"},
        )
        assert s_unauth == 401

        # Cross-origin rejected
        s_cors, _, _ = await asgi_request(
            app,
            "POST",
            "/v1/tools/search",
            headers={**hdr, "Sec-Fetch-Site": "cross-site"},
            json_body={"query": "Tampere trains"},
        )
        assert s_cors == 403

        # Authorized search succeeds
        s_ok, _, b_ok = await asgi_request(
            app,
            "POST",
            "/v1/tools/search",
            headers=hdr,
            json_body={"query": "Tampere trains", "max_results": 3},
        )
        assert s_ok == 200
        data = json.loads(b_ok)
        assert data["backend"] == "ddg"
        assert data["count"] == 1
        assert "https://www.vr.fi/en" in data["wrapped_content"]

    run_with_engine(engine, scenario)
    assert seen_queries == [("Tampere trains", 3, "auto")]

    # Offline mode disables web_search
    cfg_off = ServerConfig(
        model_path=str(mfile),
        model_name="m",
        api_key="tok",
        offline=True,
        enable_web_search=True,
    )
    engine_off = RKLLMServerEngine(cfg_off, rkllm_lib=lib)
    app_off = create_app(engine_off, web_searcher=stub_searcher)

    async def scenario_off(_unused):
        s_h, _, b_h = await asgi_request(app_off, "GET", "/health", headers=hdr)
        assert s_h == 200
        assert json.loads(b_h)["web_search"] is False

        s_dis, _, _ = await asgi_request(
            app_off,
            "POST",
            "/v1/tools/search",
            headers=hdr,
            json_body={"query": "Tampere trains"},
        )
        assert s_dis == 403

    run_with_engine(engine_off, scenario_off)


def test_playwright_interactive_elements_and_webui_tool_guards(tmp_path):
    from pathlib import Path
    from rkllm.web_fetch import fetch_with_playwright
    import stat
    import sys

    def fake_resolver(host, port, type=0):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]

    # fetch_with_playwright retains up to 30 interactive elements (including items & links)
    items = [f'item "Train {i}"' for i in range(1, 33)]
    items[0] = 'input "Search station"'
    items[1] = 'link "Tampere Tpe" (/tampere)'
    helper = tmp_path / "fake-pw-many"
    helper.write_text(
        f"#!{sys.executable}\n"
        "import json, sys\n"
        "req = json.loads(sys.stdin.read())\n"
        f"els = {items!r}\n"
        "print(json.dumps({\n"
        "    'ok': True,\n"
        "    'final_url': req['url'],\n"
        "    'status': 200,\n"
        "    'content_type': 'text/html',\n"
        "    'title': 'Trains',\n"
        "    'html': '<main><p>Station results</p></main>',\n"
        "    'inner_text': 'Station results',\n"
        "    'interactive_elements': els,\n"
        "}))\n",
        encoding="utf-8",
    )
    helper.chmod(helper.stat().st_mode | stat.S_IXUSR)

    res = fetch_with_playwright(
        "https://public.example/trains",
        resolver=fake_resolver,
        playwright_bin=str(helper),
    )
    assert len(res.interactive_elements) == 30
    assert res.interactive_elements[0] == 'input "Search station"'
    assert res.interactive_elements[1] == 'link "Tampere Tpe" (/tampere)'
    assert 'link "Tampere Tpe" (/tampere)' in res.content

    repo_root = Path(__file__).resolve().parent.parent
    pw_src = (repo_root / "scripts" / "playwright-fetch.mjs").read_text(
        encoding="utf-8"
    )
    assert 'getByRole("listitem"' in pw_src
    assert "preActionTexts" in pw_src
    assert "formatLinkHref" in pw_src
    assert "extractTargetQueries" in pw_src

    index_html = (repo_root / "webui" / "index.html").read_text(encoding="utf-8")
    assert '<link rel="stylesheet" href="/style.css" />' in index_html
    assert "<style>" not in index_html
    assert '<script src="/app.js"></script>' in index_html
    assert "<script>" not in index_html

    all_css = "\n".join(
        p.read_text(encoding="utf-8")
        for p in sorted((repo_root / "webui" / "styles").glob("*.css"))
    )

    app_js = (repo_root / "webui" / "app.js").read_text(encoding="utf-8")
    assert "!availList.includes(name)" in app_js
    assert 'name === "web_fetch" || name === "web_browse"' in app_js
    assert 'reqBody.mode = "browser"' in app_js
    assert "s.webFetchMode" not in app_js
    # Guard check must appear before dispatching web_search / run_js
    assert app_js.index("!availList.includes(name)") < app_js.index(
        'if (name === "web_search")'
    )

    main_elm = "\n".join(
        p.read_text(encoding="utf-8")
        for p in sorted((repo_root / "webui" / "src").rglob("*.elm"))
    )
    assert "hasDuplicateToolCallInTurn" in main_elm
    assert "isEmptyAbortedAssistant" in main_elm
    assert '"web_browse"' in main_elm
    assert "webFetchMode" not in main_elm
    assert "extractShortcutPlaceholders" in main_elm
    assert "renderShortcutPrompt" in main_elm
    assert "RequireText" in main_elm
    assert "ToggleShortcutVoiceInput" in main_elm
    assert "RetryFromMessage" in main_elm
    assert "resolveJobMessageId" in main_elm
    assert "currentDateLabel" in main_elm
    assert "thinkingBudget" in main_elm

    assert "pressSequentially" in pw_src
    assert "blocked_requests" in pw_src
    assert "actions_changed_page" in pw_src
    assert 'root.querySelectorAll("div,li,a,span")' in pw_src
    assert "getCurrentDateLabel" in app_js
    assert "max_thinking_tokens" in app_js
    assert "usage.timings" in app_js
    assert "printMessage" not in app_js
    assert "print-sheet" not in app_js
    assert "create_pdf" in app_js
    assert "markdown_to_pdf" in app_js
    assert "subframe_blocked" in pw_src
    assert "elemReadableText" in pw_src
    assert "acceptedItemEls" in pw_src
    assert "each web_browse call opens a fresh page" in pw_src
    assert "@media print" not in index_html
    assert "@media print" not in all_css
    assert "msg-cancelled-badge" in all_css
    assert "PrintMessage" not in main_elm
    assert "create_pdf" in main_elm
    assert "markdown_to_pdf" in main_elm
    assert "cancelled : Bool" in main_elm
    assert 'thinkingBudget = ""' in main_elm
    assert 'Attr.id "setting-thinking-budget"' in main_elm
    assert "think-budget-presets" not in main_elm
    assert "think-budget-presets" not in all_css
    assert "ToggleConfirmWebFetch" not in main_elm
    assert "bookmarkCountBadge" not in main_elm
    assert "webSearchServices" in main_elm
    assert "ToggleSearchService" in main_elm
    assert "MoveSearchService" in main_elm
    assert '"time_range"' in main_elm
    assert "webSearchServices" in app_js
    assert "keep_raw_html" in pw_src
    assert "fetchSharedShortcutsCmd" in main_elm
    assert "PinCatalogShortcut" in main_elm
    assert "UnpinShortcut" in main_elm
    assert "shortcut-catalog-search" in main_elm
    assert "empty-hero-head" in main_elm
    assert "privateMode" in main_elm
    assert "TogglePrivateMode" in main_elm
    assert "SetPrivateMode" in main_elm
    assert "private-mode-picker" in main_elm
    assert '"no_web"' in main_elm
    assert "composer-private-toggle" in main_elm
    assert "private_mode" in app_js
    assert '"no_web"' in app_js
    sandbox_html = (repo_root / "webui" / "sandbox.html").read_text(encoding="utf-8")
    assert "markdown_to_pdf" in sandbox_html

    # Mobile swipe-to-delete on chat rows uses unified touch pipeline and is never stolen by drawer swipe-to-close
    assert 'if (ev.pointerType === "touch") return;' in app_js
    assert "findChatSwipeWrap" in app_js
    assert 'inputKind: "touch"' in app_js
    assert 'target.closest(".chat-panel, .chat-list, .chat-item-swipe")' in app_js
    assert "if (ev && ev.cancelable) ev.preventDefault();" in app_js


def test_sandbox_markdown_to_pdf_helper(tmp_path, monkeypatch):
    from pathlib import Path
    from rkllm.pdf_extract import extract_pdf_from_bytes
    import sys

    sandbox_html = (
        Path(__file__).resolve().parent.parent / "webui" / "sandbox.html"
    ).read_text(encoding="utf-8")
    start_marker = "/* RKLLM_PDF_HELPER_START */"
    end_marker = "/* RKLLM_PDF_HELPER_END */"
    assert start_marker in sandbox_html
    assert end_marker in sandbox_html
    raw_json = sandbox_html.split(start_marker, 1)[1].split(end_marker, 1)[0].strip()
    helper_src = "\n".join(json.loads(raw_json))

    ns: dict = {}
    exec(compile(helper_src, "rkllm_pdf_helper.py", "exec"), ns)
    markdown_to_pdf = ns["markdown_to_pdf"]

    # Force built-in pure-Python PDF 1.4 writer (simulates offline cache-only without fpdf2)
    monkeypatch.setitem(sys.modules, "fpdf", None)

    long_rows = "\n".join(
        f"- Kohta {idx}: junayhteys Helsinki – Ylivieska kulkee ajallaan (12 €)."
        for idx in range(1, 55)
    )
    md = (
        "# Matkareitti\n\n"
        "Hyvää päivää! Ääkköset, öljy, ångström — hinta 12 €.\n\n"
        "## Aikataulu\n\n"
        "| Asema | Lähtö | Saapuminen |\n"
        "| --- | --- | --- |\n"
        "| Ylivieska | 08:15 | 08:20 |\n"
        "| Helsinki | 12:30 | 12:35 |\n\n"
        "```python\nprint('ok')\n```\n\n" + long_rows
    )
    out_dir = tmp_path / "out"
    res = markdown_to_pdf(
        md,
        filename="matka-ylivieska.pdf",
        title="Matkareitti",
        output_dir=str(out_dir),
    )
    assert res["engine"] == "builtin"
    assert res["filename"] == "matka-ylivieska.pdf"
    assert res["pages"] >= 2
    pdf_path = out_dir / "matka-ylivieska.pdf"
    pdf_bytes = pdf_path.read_bytes()
    assert pdf_bytes.startswith(b"%PDF-1.4")
    assert b"xref" in pdf_bytes
    assert pdf_bytes.endswith(b"%%EOF\n")

    extracted = extract_pdf_from_bytes(pdf_bytes, backend="builtin")
    text_all = "\n".join(p["text"] for p in extracted.pages)
    assert extracted.page_count >= 2
    assert "Matkareitti" in text_all
    assert "Hyvää päivää!" in text_all
    assert "Ääkköset, öljy, ångström" in text_all
    assert "Ylivieska | 08:15 | 08:20" in text_all

    # Path traversal and non-.pdf extension are safely normalized inside output_dir
    res2 = markdown_to_pdf(
        "Lyhyt testi",
        filename="../../evil/report.txt",
        output_dir=str(out_dir),
    )
    assert res2["filename"] == "report.txt.pdf"
    assert (out_dir / "report.txt.pdf").is_file()
    assert not (tmp_path / "evil").exists()


def test_readable_html_preserves_links_strips_soft_hyphens_and_focuses_query(tmp_path):
    from rkllm.web_fetch import _needs_browser_render
    from rkllm.web_fetch import _ReadableHTMLParser
    from rkllm.web_fetch import fetch_with_playwright
    from rkllm.web_fetch import safe_web_fetch
    import stat
    import sys

    html = (
        "<html><head><title>pikku\u00adVELI</title></head><body>"
        "<nav><a href='/valtakadun-lounasbuffet/'>Lounaslistaan</a>"
        "<a href='https://external.example/ad'>Ad</a></nav>"
        "<main><h1>Val\u00adta\u00adka\u00addun lounas</h1>"
        "<p>Katso <a href='/valtakadun-lounasbuffet/'>Lounas\u00adlistaan</a> "
        "tai <a href='javascript:void(0)'>ignore</a>.</p></main></body></html>"
    )
    parser = _ReadableHTMLParser(base_url="https://www.pikkuveli.fi/")
    parser.feed(html)
    parser.close()
    assert parser.title == "pikkuVELI"
    assert "Valtakadun lounas" in parser.markdown
    assert (
        "[Lounaslistaan](https://www.pikkuveli.fi/valtakadun-lounasbuffet/)"
        in parser.markdown
    )
    assert "javascript:" not in parser.markdown
    assert any(
        href == "https://www.pikkuveli.fi/valtakadun-lounasbuffet/"
        for _lbl, href in parser.nav_links
    )
    assert all("external.example" not in href for _lbl, href in parser.nav_links)

    # Focused query extraction keeps matching blocks and [Navigation links] within max_chars
    long_html = (
        "<html><body><nav><a href='/lunch'>Lunch Menu</a></nav><main>"
        + "<h1>Welcome</h1><p>Intro text.</p>"
        + "".join(
            f"<p>Filler news paragraph {i} " + ("x " * 40) + "</p>" for i in range(15)
        )
        + "<h2>Wednesday 30.12.</h2><p>Mustajuurikeittoa ja paistettuja muikkuja.</p>"
        + "</main></body></html>"
    )

    class _FakeResp:
        def __init__(self, body_bytes: bytes):
            self.status = 200
            self._body = body_bytes
            self._offset = 0

        def getheader(self, name: str, default=None):
            if name.lower() == "content-type":
                return "text/html; charset=utf-8"
            return default

        def read(self, n: int = -1) -> bytes:
            if self._offset >= len(self._body):
                return b""
            chunk = (
                self._body[self._offset : self._offset + n]
                if n > 0
                else self._body[self._offset :]
            )
            self._offset += len(chunk)
            return chunk

    class _FakeConn:
        def __init__(self, *args, **kwargs):
            self.sock = None

        def request(self, *args, **kwargs):
            pass

        def getresponse(self):
            return _FakeResp(long_html.encode("utf-8"))

        def close(self):
            pass

    def fake_resolver(host, port, type=0):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]

    res = safe_web_fetch(
        "https://public.example/",
        max_chars=700,
        mode="http",
        query="Wednesday muikkuja",
        resolver=fake_resolver,
        connection_factory=lambda scheme, host, ip, port, timeout: _FakeConn(),
    )
    assert res.truncated is True
    assert "muikkuja" in res.content
    assert "[Navigation links]" in res.content
    assert "[Lunch Menu](https://public.example/lunch)" in res.content

    # _needs_browser_render detects SPA shell even with ~500 chars of static instructions
    spa_with_text = (
        "<html><body><div id='root'>"
        + ("Syötä hakukenttään aseman nimi. " * 16)
        + "</div><script src='/app.js'></script></body></html>"
    )
    assert (
        _needs_browser_render(spa_with_text, "Syötä hakukenttään aseman nimi. " * 16)
        is True
    )

    # fetch_with_playwright surfaces [Browser notes] for blocked external APIs and unchanged actions
    helper = tmp_path / "fake-pw-notes"
    helper.write_text(
        f"#!{sys.executable}\n"
        "import json, sys\n"
        "req = json.loads(sys.stdin.read())\n"
        "print(json.dumps({\n"
        "    'ok': True,\n"
        "    'final_url': req['url'],\n"
        "    'status': 200,\n"
        "    'content_type': 'text/html',\n"
        "    'title': 'SPA',\n"
        "    'html': '<main><p>Search form</p></main>',\n"
        "    'inner_text': 'Search form',\n"
        "    'interactive_elements': ['input \"Search\"'],\n"
        "    'blocked_requests': [{'host': 'api.example.com', 'method': 'POST', 'resource_type': 'xhr', 'reason': 'cross_site_or_write_blocked', 'count': 2}],\n"
        "    'actions_changed_page': False,\n"
        "}))\n",
        encoding="utf-8",
    )
    helper.chmod(helper.stat().st_mode | stat.S_IXUSR)

    pw_res = fetch_with_playwright(
        "https://public.example/spa",
        actions=[{"type": "fill", "target": "Search", "value": "Turku"}],
        resolver=fake_resolver,
        playwright_bin=str(helper),
    )
    assert "[Browser notes]" in pw_res.content
    assert "api.example.com" in pw_res.content
    assert "without changing URL or visible page content" in pw_res.content
    assert pw_res.wrapped_content.startswith(
        '<untrusted_web_content url="https://public.example/spa">'
    )

    # Empty <li> skeleton bullets are stripped from Markdown
    skel_html = (
        "<html><body><main><h2>Luitko jo?</h2>"
        "<ul><li></li><li>  </li><li>Actual item</li></ul>"
        "</main></body></html>"
    )
    skel_parser = _ReadableHTMLParser(base_url="https://public.example/news")
    skel_parser.feed(skel_html)
    skel_parser.close()
    assert skel_parser.markdown == "## Luitko jo?\n\n- Actual item"

    # Grouped [Browser notes] for subframe_blocked & same_site_post_blocked, and explicit mode="browser" sets allow_same_site_post=True
    helper_grouped = tmp_path / "fake-pw-grouped"
    helper_grouped.write_text(
        f"#!{sys.executable}\n"
        "import json, sys\n"
        "req = json.loads(sys.stdin.read())\n"
        "print(json.dumps({\n"
        "    'ok': True,\n"
        "    'final_url': req['url'],\n"
        "    'status': 200,\n"
        "    'content_type': 'text/html',\n"
        "    'title': 'News',\n"
        "    'html': '<main><p>Article</p></main>',\n"
        "    'inner_text': 'Article',\n"
        "    'blocked_requests': [\n"
        "        {'host': 'cmp.example.com', 'method': 'GET', 'resource_type': 'iframe', 'reason': 'subframe_blocked', 'count': 1},\n"
        "        {'host': 'public.example', 'method': 'POST', 'resource_type': 'xhr', 'reason': 'same_site_post_blocked', 'count': 1},\n"
        "    ],\n"
        "}))\n",
        encoding="utf-8",
    )
    helper_grouped.chmod(helper_grouped.stat().st_mode | stat.S_IXUSR)

    grp_res = fetch_with_playwright(
        "https://public.example/news",
        resolver=fake_resolver,
        playwright_bin=str(helper_grouped),
    )
    assert "Blocked embedded iframe(s): cmp.example.com" in grp_res.content
    assert "Blocked same-site POST XHR to: public.example" in grp_res.content

    seen_allow_post: list[bool] = []

    def fake_browser_fetcher(u: str, **kw):
        seen_allow_post.append(bool(kw.get("allow_same_site_post")))
        return grp_res

    safe_web_fetch(
        "https://public.example/turku",
        mode="browser",
        resolver=fake_resolver,
        browser_fetcher=fake_browser_fetcher,
    )
    assert seen_allow_post == [True]


def test_browser_web_search_parsers_failover_cooldown_and_cache():
    from rkllm.web_fetch import clear_web_search_state
    from rkllm.web_fetch import list_available_web_search_services
    from rkllm.web_fetch import merge_bookmark_search_results
    from rkllm.web_fetch import resolve_web_search_backend
    from rkllm.web_fetch import safe_web_search
    from rkllm.web_fetch import WebSearchItem
    from rkllm.web_fetch import WebSearchResult
    import base64

    clear_web_search_state()
    try:
        assert resolve_web_search_backend("auto", browser_available=True) == "browser"
        svcs = list_available_web_search_services(
            backend="auto",
            searxng_url="http://127.0.0.1:8888",
            brave_api_key="bsa-key",
            browser_available=True,
            browser_engines=("bing_web", "ddg_web"),
        )
        assert [s["id"] for s in svcs] == [
            "searxng",
            "brave_api",
            "bing_web",
            "ddg_web",
            "brave_web",
            "google_web",
            "ddg",
        ]
        assert next(s for s in svcs if s["id"] == "bing_web")["enabled"] is True
        assert next(s for s in svcs if s["id"] == "google_web")["enabled"] is False

        vr_b64 = (
            base64.urlsafe_b64encode(b"https://www.vr.fi/en?utm_source=bing")
            .decode("ascii")
            .rstrip("=")
        )
        bing_html = (
            "<html><body><div id='b_results'>"
            "<div class='b_ans'>VR operates passenger rail services in Finland.</div>"
            "<li class='b_ad'><h2><a href='https://www.bing.com/aclick?u=bad'>Ad</a></h2></li>"
            f"<li class='b_algo'><h2><a href='https://www.bing.com/ck/a?!&u=a1{vr_b64}'>VR Trains</a></h2>"
            "<div class='b_caption'><p class='b_algoSlug'>Live schedules.</p></div>"
            "<span class='news_dt'>2 hours ago</span></li>"
            "<li class='b_algo'><h2><a href='https://www.vr.fi/en/a'>A</a></h2></li>"
            "<li class='b_algo'><h2><a href='https://www.vr.fi/en/b'>B</a></h2></li>"
            "<li class='b_algo'><h2><a href='https://www.vr.fi/en/c'>C</a></h2></li>"
            "</div></body></html>"
        )
        brave_html = (
            "<html><body>"
            "<div id='infobox'>Quick Brave Fact</div>"
            "<div data-type='ads'><a href='https://ad.example.com'>Ad</a></div>"
            "<div data-type='web'><a href='https://yle.fi/uutiset?fbclid=123'><span class='title'>Yle Uutiset</span></a>"
            "<div class='snippet-description'>Finnish news.</div><time>Today</time></div>"
            "</body></html>"
        )
        google_html = (
            "<html><body><div id='search'>"
            "<div id='tads'><a href='https://ad.example.com'><h3>Ad</h3></a></div>"
            "<div class='g'><a href='/url?q=https://hsl.fi/en&sa=U'><h3>HSL Transit</h3></a>"
            "<div class='VwiC3b'>Helsinki transit planner.</div><span class='LEwnzc'>1 day ago</span></div>"
            "</div></body></html>"
        )
        ddg_html = (
            "<html><body>"
            "<div data-testid='about_module'>DDG Quick Info</div>"
            "<article data-testid='ad'><a href='https://duckduckgo.com/y.js?ad=1'>Ad</a></article>"
            "<article data-testid='result'><h2><a data-testid='result-title-a' href='https://tampere.fi/en'>City of Tampere</a></h2>"
            "<div data-result='snippet'>Municipal info.</div><time>2026-12-30</time></article>"
            "</body></html>"
        )

        # 1. Bing parser: ck/a unwrap, tracking strip, ad skip, per-host cap=2, infobox & date
        res_bing = safe_web_search(
            "vr trains",
            max_results=5,
            services=["bing_web"],
            time_range="week",
            region="fi-fi",
            browser_serp_fetcher=lambda sid, url, **kw: (url, bing_html, 200),
        )
        assert res_bing.backend == "bing_web"
        assert res_bing.infobox == "VR operates passenger rail services in Finland."
        assert len(res_bing.results) == 2
        assert res_bing.results[0].url == "https://www.vr.fi/en"
        assert res_bing.results[0].published_date == "2 hours ago"
        assert "Quick Summary:" in res_bing.wrapped_content
        assert "Published: 2 hours ago" in res_bing.wrapped_content

        # site: disables per-host cap
        res_bing_site = safe_web_search(
            "site:vr.fi trains",
            max_results=5,
            services=["bing_web"],
            browser_serp_fetcher=lambda sid, url, **kw: (url, bing_html, 200),
        )
        assert len(res_bing_site.results) == 4

        # 2. Brave, Google, DDG Web parsers & URL query args
        seen_urls: list[tuple[str, str]] = []

        def routing_fetcher(sid, url, **kw):
            seen_urls.append((sid, url))
            if sid == "brave_web":
                return (url, brave_html, 200)
            if sid == "google_web":
                return (url, google_html, 200)
            return (url, ddg_html, 200)

        res_brave = safe_web_search(
            "finland news",
            services=["brave_web"],
            time_range="day",
            topic="news",
            region="fi-fi",
            browser_serp_fetcher=routing_fetcher,
        )
        assert res_brave.results[0].url == "https://yle.fi/uutiset"
        assert res_brave.results[0].published_date == "Today"
        assert res_brave.infobox == "Quick Brave Fact"
        assert "search.brave.com/news" in seen_urls[-1][1]
        assert "tf=pd" in seen_urls[-1][1]

        res_google = safe_web_search(
            "helsinki transit",
            services=["google_web"],
            time_range="month",
            region="fi-fi",
            browser_serp_fetcher=routing_fetcher,
        )
        assert res_google.results[0].url == "https://hsl.fi/en"
        assert res_google.results[0].published_date == "1 day ago"
        assert "udm=14" in seen_urls[-1][1]
        assert "tbs=qdr%3Am" in seen_urls[-1][1]

        res_ddg = safe_web_search(
            "tampere",
            services=["ddg_web"],
            time_range="year",
            topic="news",
            region="fi-fi",
            browser_serp_fetcher=routing_fetcher,
        )
        assert res_ddg.results[0].url == "https://tampere.fi/en"
        assert res_ddg.infobox == "DDG Quick Info"
        assert "df=y" in seen_urls[-1][1]
        assert "kl=fi-fi" in seen_urls[-1][1]

        # 3. Challenge triggers cooldown + immediate failover
        attempts: list[str] = []

        def failover_fetcher(sid, url, **kw):
            attempts.append(sid)
            if sid == "google_web":
                return (
                    "https://www.google.com/sorry/index",
                    "<html>Before you continue to Google</html>",
                    200,
                )
            return (url, bing_html, 200)

        res_fail = safe_web_search(
            "tampere weather",
            backend="browser",
            browser_engines=("google_web", "bing_web"),
            browser_serp_fetcher=failover_fetcher,
        )
        assert res_fail.backend == "bing_web"
        assert attempts == ["google_web", "bing_web"]

        # Subsequent call skips cooled-down google_web
        attempts.clear()
        res_fail2 = safe_web_search(
            "oulu weather",
            backend="browser",
            browser_engines=("google_web", "bing_web"),
            browser_serp_fetcher=failover_fetcher,
        )
        assert res_fail2.backend == "bing_web"
        assert attempts == ["bing_web"]

        # 4. Short-TTL cache returns cached result without calling fetcher again
        attempts.clear()
        res_cached1 = safe_web_search(
            "cached query",
            services=["bing_web"],
            browser_serp_fetcher=failover_fetcher,
            use_cache=True,
        )
        res_cached2 = safe_web_search(
            "cached query",
            services=["bing_web"],
            browser_serp_fetcher=failover_fetcher,
            use_cache=True,
        )
        assert len(attempts) == 1
        assert res_cached1.results[0].url == res_cached2.results[0].url

        # 5. Disabled all live services -> empty backend="none"
        res_none = safe_web_search("anything", services=[])
        assert res_none.backend == "none"
        assert res_none.results == []

        # 6. Bookmark host boosting + infobox preservation in merge_bookmark_search_results
        merged = merge_bookmark_search_results(
            "vr",
            bookmark_items=[
                WebSearchItem(
                    title="VR Timetables",
                    url="https://www.vr.fi/en",
                    source="bookmark",
                )
            ],
            live_result=WebSearchResult(
                query="vr",
                backend="bing_web",
                infobox="Finnish railways",
                results=[
                    WebSearchItem(title="Other", url="https://other.example/a"),
                    WebSearchItem(title="VR Prices", url="https://vr.fi/prices"),
                ],
            ),
            max_results=5,
        )
        assert merged.infobox == "Finnish railways"
        assert [r.url for r in merged.results] == [
            "https://www.vr.fi/en",
            "https://vr.fi/prices",
            "https://other.example/a",
        ]
    finally:
        clear_web_search_state()


def test_server_web_search_services_ordering_and_params(tmp_path):
    from rkllm.web_fetch import WebSearchItem
    from rkllm.web_fetch import WebSearchResult

    mfile = tmp_path / "m.rkllm"
    mfile.write_bytes(b"rkllm")

    captured_calls: list[dict] = []

    def stub_searcher(query: str, **kwargs):
        captured_calls.append({"query": query, **kwargs})
        return WebSearchResult(
            query=query,
            backend="bing_web",
            results=[
                WebSearchItem(
                    title="Tampere News",
                    url="https://tampere.fi/news",
                    published_date="Today",
                )
            ],
            infobox="Tampere city portal",
        )

    lib = MockStreamingRKLLMLib()
    cfg = ServerConfig(
        model_path=str(mfile),
        model_name="m",
        api_key="tok",
        enable_web_search=True,
        web_search_backend="auto",
        web_search_region="fi-fi",
        web_search_browser_engines=("bing_web", "ddg_web"),
    )
    engine = RKLLMServerEngine(cfg, rkllm_lib=lib)
    app = create_app(engine, web_searcher=stub_searcher)
    hdr = {"Authorization": "Bearer tok"}

    async def scenario(_unused):
        s_h, _, b_h = await asgi_request(app, "GET", "/health", headers=hdr)
        assert s_h == 200
        h = json.loads(b_h)
        assert h["web_search_region"] == "fi-fi"
        assert isinstance(h["web_search_services"], list)
        assert any(s["id"] == "ddg" for s in h["web_search_services"])

        s_ok, _, b_ok = await asgi_request(
            app,
            "POST",
            "/v1/tools/search",
            headers=hdr,
            json_body={
                "query": "Tampere news",
                "time_range": "week",
                "topic": "news",
                "services": ["bing_web", "ddg"],
            },
        )
        assert s_ok == 200
        data = json.loads(b_ok)
        assert data["infobox"] == "Tampere city portal"

        # Empty services skips live web_searcher cleanly
        s_empty, _, b_empty = await asgi_request(
            app,
            "POST",
            "/v1/tools/search",
            headers=hdr,
            json_body={"query": "Tampere", "services": []},
        )
        assert s_empty == 200
        empty_data = json.loads(b_empty)
        assert empty_data["backend"] == "none"
        assert empty_data["count"] == 0

    run_with_engine(engine, scenario)
    assert len(captured_calls) == 1
    assert captured_calls[0]["time_range"] == "week"
    assert captured_calls[0]["topic"] == "news"
    assert captured_calls[0]["region"] == "fi-fi"
    assert captured_calls[0]["services"] == ["bing_web", "ddg"]


def test_html_table_cells_link_spacing_and_placeholder_dedup():
    from rkllm.web_fetch import extract_readable_text

    html = (
        "<html><head><title>Aikataulut</title></head><body>"
        "<table>"
        "<tr><th>Aika</th><th>Juna</th><th>Päätepiste</th><th>Raide</th></tr>"
        "<tr><td>09:14</td><td>IC21</td><td>Oulu</td><td>1</td></tr>"
        "<tr><td>12:53</td><td>S33</td><td>Oulu</td><td>1</td></tr>"
        "</table>"
        '<a href="https://example.com/news"><span>Lukijan mielipide</span><span>Asuminen</span><time>10:15</time></a>'
        + "".join("<p>Tietoa ei ole vielä lähdetty hakemaan</p>" for _ in range(20))
        + "</body></html>"
    ).encode("utf-8")
    title, md = extract_readable_text(html, "text/html; charset=utf-8")
    assert title == "Aikataulut"
    assert "Aika | Juna | Päätepiste | Raide" in md
    assert "09:14 | IC21 | Oulu | 1" in md
    assert "12:53 | S33 | Oulu | 1" in md
    assert "[Lukijan mielipide Asuminen 10:15](https://example.com/news)" in md
    assert md.count("Tietoa ei ole vielä lähdetty hakemaan") <= 2


def test_web_browse_action_validation_includes_inspect_hint():
    from rkllm.web_fetch import normalize_web_fetch_actions
    from rkllm.web_fetch import WebFetchError

    with pytest.raises(WebFetchError) as exc_info:
        normalize_web_fetch_actions([{"type": "fill", "target": "", "value": "Ylivieska"}])
    assert "only 'url'" in exc_info.value.message
    assert "[Interactive elements]" in exc_info.value.message


def test_web_fetch_413_auto_falls_back_to_browser():
    from rkllm.web_fetch import safe_web_fetch
    from rkllm.web_fetch import WebFetchResult

    oversized_body = b"<html><body>" + (b"x" * 2048) + b"</body></html>"

    class _HugeResp:
        status = 200

        def __init__(self):
            self._offset = 0

        def getheader(self, name, default=None):
            if name.lower() == "content-type":
                return "text/html; charset=utf-8"
            return default

        def read(self, n=-1):
            if self._offset >= len(oversized_body):
                return b""
            end = len(oversized_body) if n < 0 else self._offset + n
            chunk = oversized_body[self._offset : end]
            self._offset = end
            return chunk

    class _FakeConn:
        sock = None

        def request(self, *args, **kwargs):
            pass

        def getresponse(self):
            return _HugeResp()

        def close(self):
            pass

    browser_calls = []

    def fake_browser(url, **_kwargs):
        browser_calls.append(url)
        return WebFetchResult(
            url=url,
            final_url=url,
            status=200,
            content_type="text/html",
            title="Uusimmat",
            content="Headline 1",
            truncated=False,
            rendered_with="browser",
        )

    res = safe_web_fetch(
        "https://example.com/uusimmat/",
        mode="auto",
        max_bytes=512,
        resolver=lambda host, port, *a, **kw: [(2, 1, 6, "", ("93.184.216.34", port))],
        connection_factory=lambda *a, **kw: _FakeConn(),
        browser_fetcher=fake_browser,
    )
    assert browser_calls == ["https://example.com/uusimmat/"]
    assert res.rendered_with == "browser"
    assert res.content == "Headline 1"
