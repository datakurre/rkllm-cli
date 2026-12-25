from rkllm.cli import cli
from rkllm.pyodide_cache import PyodideAssetCache
from rkllm.pyodide_cache import PyodideCacheError
from rkllm.server import create_app
from rkllm.server import RKLLMServerEngine
from rkllm.server import ServerConfig
from rkllm.web_fetch import extract_readable_text
from rkllm.web_fetch import is_public_ip
from rkllm.web_fetch import safe_web_fetch
from rkllm.web_fetch import validate_url_and_resolve
from rkllm.web_fetch import WebFetchError
from test_server import asgi_request
from test_server import MockStreamingRKLLMLib
from test_server import run_with_engine
from typer.testing import CliRunner
import hashlib
import json
import pytest
import socket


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
        "https://mind2.my-tailnet.ts.net/v1/models",
        "http://foo.local/",
        "http://93.184.216.34:8080/",
        "https://93.184.216.34:8443/",
        "http://100.64.0.5/",
        "http://169.254.169.254/latest/meta-data/",
        "http://[::ffff:127.0.0.1]/",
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


# --- FastAPI integration tests for /v1/tools/fetch, /sandbox.html, /vendor/* ---


def test_server_tools_fetch_sandbox_csp_and_vendor_routes(tmp_path):
    (tmp_path / "index.html").write_text("<html>PWA</html>", encoding="utf-8")
    (tmp_path / "sandbox.html").write_text("<html>SANDBOX</html>", encoding="utf-8")
    qjs_dir = tmp_path / "vendor" / "quickjs"
    qjs_dir.mkdir(parents=True)
    (qjs_dir / "quickjs.js").write_text("var QuickJSBundle={};", encoding="utf-8")
    (qjs_dir / "emscripten-module.wasm").write_bytes(b"\x00asm\x01\x00\x00\x00")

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
        fetcher=lambda url, _m: py_wasm,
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

    async def scenario(_unused):
        s_h, _, b_h = await asgi_request(app, "GET", "/health")
        assert s_h == 200
        h = json.loads(b_h)
        assert h["web_fetch"] is True
        assert h["quickjs"] is True
        assert h["pyodide"] is True

        # Sandbox iframe has strict connect-src 'none' CSP
        s_sb, h_sb, _ = await asgi_request(app, "GET", "/sandbox.html")
        assert s_sb == 200
        assert "connect-src 'none'" in h_sb["content-security-policy"]
        assert "default-src 'none'" in h_sb["content-security-policy"]

        # QuickJS vendor assets served with proper MIME types
        s_qj, h_qj, _ = await asgi_request(app, "GET", "/vendor/quickjs/quickjs.js")
        assert s_qj == 200
        assert "application/javascript" in h_qj["content-type"]

        s_qw, h_qw, _ = await asgi_request(
            app, "GET", "/vendor/quickjs/emscripten-module.wasm"
        )
        assert s_qw == 200
        assert "application/wasm" in h_qw["content-type"]

        s_qbad, _, _ = await asgi_request(app, "GET", "/vendor/quickjs/secret.txt")
        assert s_qbad == 404

        # Pyodide verified pull-through cache route
        s_pw, h_pw, b_pw = await asgi_request(
            app, "GET", "/vendor/pyodide/pyodide.asm.wasm"
        )
        assert s_pw == 200
        assert "application/wasm" in h_pw["content-type"]
        assert b_pw == py_wasm

        s_pbad, _, _ = await asgi_request(app, "GET", "/vendor/pyodide/unknown.whl")
        assert s_pbad == 404

        # /v1/tools/fetch requires Bearer auth and enforces SSRF blocklist
        s_noauth, _, _ = await asgi_request(
            app, "POST", "/v1/tools/fetch", json_body={"url": "http://100.64.0.1/"}
        )
        assert s_noauth == 401

        s_ssrf, _, b_ssrf = await asgi_request(
            app,
            "POST",
            "/v1/tools/fetch",
            headers={"Authorization": "Bearer tok-123"},
            json_body={"url": "http://100.64.0.1/secret"},
        )
        assert s_ssrf == 403
        assert "Blocked" in json.loads(b_ssrf)["error"]["message"]

    run_with_engine(engine, scenario)


def test_serve_cli_has_tools_and_pyodide_options():
    runner = CliRunner()
    res = runner.invoke(cli, ["serve", "--help"], env={"COLUMNS": "140"})
    assert res.exit_code == 0
    assert "--web-fetch" in res.output
    assert "--no-web-fetch" in res.output
    assert "--pyodide-cache" in res.output
    assert "--pyodide-cache-dir" in res.output
    assert "--pyodide-max-cache-mb" in res.output
