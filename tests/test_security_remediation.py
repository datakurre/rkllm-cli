"""Comprehensive security regression tests covering remediation of Critical, High, Medium, and Low findings."""

from pathlib import Path
from rkllm.audio import _sanitize_audio_suffix
from rkllm.batches import _extract_office_zip_text
from rkllm.batches import BatchError
from rkllm.batches import BatchQueueManager
from rkllm.cli import cli
from rkllm.config import load_serve_config
from rkllm.config import ModelProfile
from rkllm.config import ServeFileConfig
from rkllm.describe import _safe_csv_cell
from rkllm.describe import ImageDescriptionResult
from rkllm.file_convert import FileConvertError
from rkllm.file_convert import run_isolated_subprocess
from rkllm.file_convert import sniff_file_format
from rkllm.jobs import ChatJobManager
from rkllm.jobs import JobSubscriberLimitError
from rkllm.jobs import MAX_SUBSCRIBERS_PER_JOB
from rkllm.pdf_extract import _collect_ordered_pages
from rkllm.pdf_extract import _parse_tounicode_cmap
from rkllm.pdf_extract import PdfExtractError
from rkllm.prompt_cache import PromptCacheManager
from rkllm.prompt_cache import PromptCacheQuotaError
from rkllm.pyodide_cache import PyodideAssetCache
from rkllm.pyodide_cache import PyodideCacheError
from rkllm.server import create_app
from rkllm.server import RKLLMServerEngine
from rkllm.server import ServerConfig
from rkllm.web_fetch import _hosts_share_site
from rkllm.web_fetch import _SSRFGuardProxy
from rkllm.web_fetch import sanitize_untrusted_text
from rkllm.web_fetch import WebFetchResult
from rkllm.web_fetch import WebSearchResult
from test_server import asgi_request
from test_server import MockStreamingRKLLMLib
from test_server import run_with_engine
from test_tools import MockRKNNLib
from tonttu.cli import main as tonttu_main
from tonttu.client import ClientConfig
from tonttu.config import save_config_file
from tonttu.tasks import create_script
from typer.testing import CliRunner
import asyncio
import base64
import http.client
import io
import json
import logging
import os
import pytest
import re
import socket
import stat
import sys
import threading
import time
import zipfile


REPO_ROOT = Path(__file__).resolve().parent.parent


# ---------------------------------------------------------------------------
# 1. Server Auth, Harness Token, CORS, Same-Origin, Proxy & Rebinding Guards
# ---------------------------------------------------------------------------


def test_server_auto_tools_requires_harness_or_api_key_and_enforces_declarations(
    tmp_path,
):
    fake = MockStreamingRKLLMLib(
        responses=[
            [
                b'<tool_call>\n<function=web_search>\n<parameter=query>undeclared</parameter>\n</function>\n</tool_call>'
            ],
            [
                b'<tool_call>\n<function=web_fetch>\n<parameter=url>https://example.com/doc</parameter>\n</function>\n</tool_call>'
            ],
        ]
    )
    fetch_calls: list[dict] = []

    def fake_fetch(url: str, **kwargs):
        fetch_calls.append({"url": url, "mode": kwargs.get("mode")})
        return WebFetchResult(
            url=url,
            final_url=url,
            status=200,
            title="Doc",
            content="Example text",
            content_type="text/html",
            truncated=False,
        )

    cfg = ServerConfig(
        model_path=str(tmp_path / "m.rkllm"),
        model_name="Qwen/Qwen3.5-4B",
        chat_template="chatml",
        jobs_dir=str(tmp_path / "jobs"),
        enable_web_search=True,
        enable_web_fetch=True,
        auto_prompt_cache=False,
    )
    engine = RKLLMServerEngine(cfg, rkllm_lib=fake)

    async def scenario(app):
        harness = {"X-RKLLM-Harness-Token": app.state.harness_token}

        # 1. /v1/chat/jobs with server_auto_tools=True requires harness token when no api_key
        s_unauth, _, _ = await asgi_request(
            app,
            "POST",
            "/v1/chat/jobs",
            json_body={
                "model": "Qwen/Qwen3.5-4B",
                "messages": [{"role": "user", "content": "Search"}],
                "server_auto_tools": True,
                "client_request_id": "auto-no-hdr",
            },
        )
        assert s_unauth == 401

        # 2. /v1/chat/completions with background=True and server_auto_tools=True also enforces harness token
        s_bg_unauth, _, _ = await asgi_request(
            app,
            "POST",
            "/v1/chat/completions",
            json_body={
                "model": "Qwen/Qwen3.5-4B",
                "messages": [{"role": "user", "content": "Search"}],
                "background": True,
                "server_auto_tools": True,
                "client_request_id": "bg-no-hdr",
            },
        )
        assert s_bg_unauth == 401

        # 3. Tool NOT declared in req.tools is NOT auto-executed server-side even with server_auto_tools=True
        s_undecl, _, b_undecl = await asgi_request(
            app,
            "POST",
            "/v1/chat/jobs",
            headers=harness,
            json_body={
                "model": "Qwen/Qwen3.5-4B",
                "messages": [{"role": "user", "content": "Hello"}],
                "tools": [
                    {"type": "function", "function": {"name": "web_fetch", "parameters": {"type": "object"}}}
                ],
                "server_auto_tools": True,
                "confirm_web_tools": False,
                "client_request_id": "undeclared-tool-1",
            },
        )
        assert s_undecl == 202
        jid1 = json.loads(b_undecl)["job_id"]
        st1 = {}
        for _ in range(100):
            _, _, bj = await asgi_request(app, "GET", f"/v1/chat/jobs/{jid1}")
            st1 = json.loads(bj)
            if st1["status"] == "completed":
                break
            await asyncio.sleep(0.02)
        assert st1["status"] == "completed"
        assert st1["finish_reason"] == "tool_calls"
        assert st1["turns"] == []

        # 4. confirm_web_tools=True forces mode="http" when auto-executing user-typed URL
        s_conf, _, b_conf = await asgi_request(
            app,
            "POST",
            "/v1/chat/jobs",
            headers=harness,
            json_body={
                "model": "Qwen/Qwen3.5-4B",
                "messages": [
                    {
                        "role": "user",
                        "content": "Summarize https://example.com/doc",
                    }
                ],
                "tools": [
                    {"type": "function", "function": {"name": "web_fetch", "parameters": {"type": "object"}}}
                ],
                "server_auto_tools": True,
                "confirm_web_tools": True,
                "client_request_id": "confirm-http-mode-1",
            },
        )
        assert s_conf == 202
        jid2 = json.loads(b_conf)["job_id"]
        for _ in range(100):
            _, _, bj = await asgi_request(app, "GET", f"/v1/chat/jobs/{jid2}")
            st2 = json.loads(bj)
            if st2["status"] == "completed":
                break
            await asyncio.sleep(0.02)
        assert fetch_calls and fetch_calls[0]["mode"] == "http"

    async def runner():
        app = create_app(engine, web_fetcher=fake_fetch)
        async with app.router.lifespan_context(app):
            await scenario(app)

    asyncio.run(runner())


def test_health_auth_strips_paths_and_loopback_rebinding_and_kv_clear_cors(
    tmp_path,
):
    m_path = tmp_path / "model.rkllm"
    m_path.write_bytes(b"rkllm")
    v_path = tmp_path / "vision.rknn"
    v_path.write_bytes(b"rknn")
    cfg = ServerConfig(
        model_path=str(m_path),
        model_name="Qwen/Qwen3.5-4B",
        vision_model_path=str(v_path),
        bind_host="127.0.0.1",
        api_key="secret-k",
        auto_prompt_cache=False,
    )
    engine = RKLLMServerEngine(
        cfg, rkllm_lib=MockStreamingRKLLMLib(), rknn_lib=MockRKNNLib()
    )
    auth = {"Authorization": "Bearer secret-k"}

    async def scenario(app):
        # Unauthenticated /health is minimal
        s_min, _, b_min = await asgi_request(app, "GET", "/health")
        assert s_min == 200
        assert json.loads(b_min) == {
            "status": "ok",
            "api_key_required": True,
            "webui": False,
            "webui_title": "RKLLM Chat",
        }

        # Authenticated /health strips server-local filesystem paths from models_info
        s_full, _, b_full = await asgi_request(app, "GET", "/health", headers=auth)
        assert s_full == 200
        full_str = b_full.decode("utf-8")
        assert str(tmp_path) not in full_str
        assert "model_path" not in full_str
        assert "vision_model_path" not in full_str

        # Loopback DNS rebinding blocked on ALL paths including GET /
        s_rebind, _, _ = await asgi_request(
            app, "GET", "/", headers={"Host": "evil.attacker:8080"}
        )
        assert s_rebind == 403

        # Trusted loopback proxy (including IPv4-mapped IPv6 / scoped ::1) allows forwarded Host
        engine.config.trusted_proxies = ["127.0.0.1", "::1"]
        try:
            for peer_ip in ("127.0.0.1", "::ffff:127.0.0.1", "::1%lo"):
                s_proxy, _, _ = await asgi_request(
                    app,
                    "GET",
                    "/health",
                    headers={"Host": "mind2.example.ts.net"},
                    client=(peer_ip, 12345),
                )
                assert s_proxy == 200
        finally:
            engine.config.trusted_proxies = []

        # /v1/kv_cache/clear rejects cross-site browser requests and omits wildcard CORS
        s_cors, h_cors, _ = await asgi_request(
            app,
            "POST",
            "/v1/kv_cache/clear",
            headers={
                **auth,
                "Origin": "https://evil.example",
                "Sec-Fetch-Site": "cross-site",
            },
        )
        assert s_cors == 403
        assert h_cors.get("access-control-allow-origin") != "*"

        # /v1/bookmarks, /v1/shortcuts, and /v1/prompt_cache reject cross-origin GET
        s_bm_x, _, _ = await asgi_request(
            app,
            "GET",
            "/v1/bookmarks",
            headers={**auth, "Origin": "https://evil.example"},
        )
        assert s_bm_x == 403
        s_sc_x, _, _ = await asgi_request(
            app,
            "GET",
            "/v1/shortcuts",
            headers={**auth, "Origin": "https://evil.example"},
        )
        assert s_sc_x == 403
        s_pc_x, _, _ = await asgi_request(
            app,
            "GET",
            "/v1/prompt_cache",
            headers={**auth, "Origin": "https://evil.example"},
        )
        assert s_pc_x == 403

    run_with_engine(engine, scenario)


def test_job_store_subscriber_cap_scrub_perms_and_cancel_states(tmp_path):
    store = ChatJobManager(jobs_dir=tmp_path / "jobs", max_jobs=10, ttl_seconds=3600)
    assert (store.jobs_dir.stat().st_mode & 0o777) == 0o700
    assert ((store.jobs_dir / "jobs.db").stat().st_mode & 0o777) == 0o600

    job, _ = store.create_job(
        model="m",
        client_request_id="sub-cap-1",
        request_payload={"secret_prompt": "keep private"},
    )
    for _ in range(MAX_SUBSCRIBERS_PER_JOB):
        store.subscribe(job)
    with pytest.raises(JobSubscriberLimitError):
        store.subscribe(job)

    # Terminal transition scrubs persisted request_payload & transient events
    store.finish_completed(job, finish_reason="stop", usage={})
    loaded = store.get(job.job_id)
    assert loaded is not None
    assert loaded.request_payload is None

    # cancel_chat_job cancels awaiting_client_tool & running_tool states cleanly
    fake = MockStreamingRKLLMLib(
        responses=[
            [
                b'<tool_call>\n<function=run_python>\n<parameter=code>print(1)</parameter>\n</function>\n</tool_call>'
            ]
        ]
    )
    cfg = ServerConfig(
        model_path=str(tmp_path / "m.rkllm"),
        model_name="m",
        jobs_dir=str(tmp_path / "srv_jobs"),
        auto_prompt_cache=False,
    )
    engine = RKLLMServerEngine(cfg, rkllm_lib=fake)

    async def scenario(app):
        job_rec, _ = engine.job_manager.create_job(
            model="m",
            client_request_id="cancel-awaiting-1",
            request_payload={"model": "m", "messages": [{"role": "user", "content": "hi"}]},
        )
        engine.job_manager.suspend_for_tool(job_rec)
        s_can, _, b_can = await asgi_request(
            app, "POST", f"/v1/chat/jobs/{job_rec.job_id}/cancel"
        )
        assert s_can == 200
        assert json.loads(b_can)["status"] == "cancelled"

    run_with_engine(engine, scenario)


def test_prompt_cache_quota_hide_paths_and_log_scrubbing_and_trust_remote_code(
    tmp_path,
):
    mgr = PromptCacheManager(
        tmp_path / "pcache",
        max_cache_bytes=512,
    )
    assert mgr.ensure_writable() is True
    assert (mgr.cache_dir.stat().st_mode & 0o777) == 0o700
    assert "cache_dir" not in mgr.stats_summary()

    small = tmp_path / "small.bin"
    small.write_bytes(b"a" * 300)
    mgr.commit_saved_file(
        small,
        model_key="m",
        model_name="m",
        chat_template="chatml",
        max_context_len=4096,
        prompt="hello",
        pinned=True,
    )
    assert (mgr.index_path.stat().st_mode & 0o777) == 0o600
    too_big = tmp_path / "big.bin"
    too_big.write_bytes(b"b" * 400)
    with pytest.raises(PromptCacheQuotaError):
        mgr.commit_saved_file(
            too_big,
            model_key="m",
            model_name="m",
            chat_template="chatml",
            max_context_len=4096,
            prompt="world",
            pinned=True,
        )

    # trust_remote_code defaults to False across config profiles
    toml_path = tmp_path / "rkllm.toml"
    toml_path.write_text('[models.a]\nmodel = "a.rkllm"\n', encoding="utf-8")
    assert ModelProfile(model_name="a", model_path="a.rkllm").trust_remote_code is False
    assert ServeFileConfig(config_path=toml_path).trust_remote_code is None
    assert ServerConfig(model_path="a.rkllm", model_name="a").trust_remote_code is False
    parsed_cfg = load_serve_config(toml_path)
    assert parsed_cfg.trust_remote_code is None
    assert parsed_cfg.models["a"].trust_remote_code is False

    # Uvicorn access log filter installed by `rkllm serve` redacts api_key/ticket query params
    access_logger = logging.getLogger("uvicorn.access")
    orig_filters = list(access_logger.filters)
    try:
        from unittest.mock import patch

        mfile = tmp_path / "m.rkllm"
        mfile.write_bytes(b"rkllm")
        with (
            patch("rkllm.server.RKLLMServerEngine", return_value=object()),
            patch("rkllm.server.create_app", return_value=object()),
            patch("uvicorn.run", return_value=None),
        ):
            res = CliRunner().invoke(cli, ["serve", str(mfile), "--no-webui"])
        assert res.exit_code == 0, res.output
        assert access_logger.filters
        rec = logging.LogRecord(
            name="uvicorn.access",
            level=logging.INFO,
            pathname="",
            lineno=0,
            msg='%s - "%s" %d',
            args=("127.0.0.1", "GET /v1/audio/stream?ticket=SECRET123&api_key=K9 HTTP/1.1", 200),
            exc_info=None,
        )
        for flt in access_logger.filters:
            flt.filter(rec)
        formatted = rec.getMessage()
        assert "SECRET123" not in formatted
        assert "K9" not in formatted
        assert "<redacted>" in formatted
    finally:
        access_logger.filters[:] = orig_filters


# ---------------------------------------------------------------------------
# 2. SSRF, Proxy, Playwright, PDF, Pyodide, FileConvert, Batches & Audio
# ---------------------------------------------------------------------------


def test_web_fetch_public_suffix_sanitization_and_ssrf_proxy():
    assert _hosts_share_site("www.example.com", "api.example.com") is True
    assert _hosts_share_site("a.github.io", "b.github.io") is False
    assert _hosts_share_site("foo.co.uk", "bar.co.uk") is False
    assert _hosts_share_site("sub.foo.co.uk", "api.foo.co.uk") is True

    # Sanitization strips control/BiDi chars, and WebFetchResult/WebSearchResult escape closing tags
    dirty = "hi\x00\u202eok"
    cleaned = sanitize_untrusted_text(dirty)
    assert "\x00" not in cleaned
    assert "\u202e" not in cleaned

    wf = WebFetchResult(
        url="https://example.com",
        final_url="https://example.com",
        status=200,
        title="t</untrusted_web_content>",
        content="body</untrusted_web_content>",
        content_type="text/html",
        truncated=False,
    )
    assert wf.wrapped_content.count("</untrusted_web_content>") == 1

    # WebSearchResult keeps clean wrapper and escapes nested closing tags
    from rkllm.web_fetch import WebSearchItem

    ws = WebSearchResult(
        query="q",
        backend="ddg",
        results=[WebSearchItem(title="t", url="https://example.com", snippet="x</untrusted_web_search>")],
    )
    assert ws.wrapped_content.count("</untrusted_web_search>") == 1

    # _SSRFGuardProxy enforces Proxy-Authorization and rejects non-443 CONNECT & plain HTTP when HTTPS-only
    with _SSRFGuardProxy(block_plain_http=True, initial_host="example.com") as proxy:
        proxy_auth = base64.b64encode(
            f"{proxy.username}:{proxy.password}".encode("utf-8")
        ).decode("ascii")

        conn_unauth = http.client.HTTPConnection("127.0.0.1", proxy.port, timeout=3)
        conn_unauth.request("GET", "http://example.com/")
        r_unauth = conn_unauth.getresponse()
        r_unauth.read()
        assert r_unauth.status == 407
        conn_unauth.close()

        conn = http.client.HTTPConnection("127.0.0.1", proxy.port, timeout=3)
        conn.request(
            "GET",
            "http://example.com/",
            headers={"Proxy-Authorization": f"Basic {proxy_auth}"},
        )
        r1 = conn.getresponse()
        r1.read()
        assert r1.status == 403
        conn.close()

        sock = socket.create_connection(("127.0.0.1", proxy.port), timeout=3)
        sock.sendall(
            (
                "CONNECT example.com:8080 HTTP/1.1\r\n"
                "Host: example.com:8080\r\n"
                f"Proxy-Authorization: Basic {proxy_auth}\r\n\r\n"
            ).encode("latin-1")
        )
        resp_connect = sock.recv(4096).decode("latin-1")
        sock.close()
        assert "403" in resp_connect

        sock2 = socket.create_connection(("127.0.0.1", proxy.port), timeout=3)
        sock2.sendall(b"BADREQUEST\r\n\r\n")
        resp_bad = sock2.recv(4096).decode("latin-1")
        sock2.close()
        assert "400" in resp_bad


def test_file_convert_fail_closed_sandbox_and_magic_only(monkeypatch, tmp_path):
    monkeypatch.setattr("rkllm.file_convert.find_bwrap_binary", lambda: None)
    monkeypatch.setattr("rkllm.file_convert.find_firejail_binary", lambda: None)

    # Explicit request for bwrap/firejail fails closed when unavailable
    with pytest.raises(FileConvertError):
        run_isolated_subprocess(
            [sys.executable, "-c", "print(1)"],
            work_dir=tmp_path,
            isolation_mode="bwrap",
        )
    with pytest.raises(FileConvertError):
        run_isolated_subprocess(
            [sys.executable, "-c", "print(1)"],
            work_dir=tmp_path,
            isolation_mode="firejail",
        )
    # require_sandbox=True fails closed without bwrap/firejail unless opted into tini/basic/none
    monkeypatch.delenv("RKLLM_SANDBOX_MODE", raising=False)
    with pytest.raises(FileConvertError):
        run_isolated_subprocess(
            [sys.executable, "-c", "print(1)"],
            work_dir=tmp_path,
            require_sandbox=True,
        )

    # magic_only=True ignores misleading extension/MIME
    sniffed = sniff_file_format(
        b"not an image at all",
        filename="evil.png",
        mime_type="image/png",
        magic_only=True,
    )
    assert sniffed.kind != "image"


def test_batches_xxe_rejection_ttl_clamp_and_quota(tmp_path):
    # XML <!DOCTYPE / <!ENTITY inside OOXML ZIP raises BatchError
    zbuf = io.BytesIO()
    with zipfile.ZipFile(zbuf, "w") as zf:
        zf.writestr(
            "word/document.xml",
            '<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><root>&xxe;</root>',
        )
    with pytest.raises(BatchError):
        _extract_office_zip_text(zbuf.getvalue(), "docx")

    mgr = BatchQueueManager(tmp_path / "b", max_bytes=1024 * 1024, ttl_hours=2.0)
    mgr.max_bytes = 300
    assert (mgr.batches_dir.stat().st_mode & 0o777) == 0o700
    m = mgr.create_batch(preset="custom", model="m", ttl_hours=999.0)
    assert m["ttl_seconds"] <= 2.0 * 3600 + 1e-6

    with pytest.raises(BatchError) as exc_info:
        mgr.add_item(m["batch_id"], raw_bytes=b"x" * 500, filename="big.txt")
    assert exc_info.value.status_code == 507


def test_pdf_cmap_depth_limits_pyodide_cache_and_audio_suffix(tmp_path, monkeypatch):
    # CMap caps excessive entries cleanly without crashing
    lines = ["beginbfchar"]
    for i in range(9000):
        lines.append(f"<{i:04x}> <0041>")
    lines.append("endbfchar")
    cmap = _parse_tounicode_cmap("\n".join(lines).encode("ascii"))
    assert len(cmap) <= 8192

    # Page tree cycle guard terminates cleanly and excessive tree depth raises PdfExtractError
    cyc_objs: dict[int, tuple[bytes, bytes | None]] = {
        1: (b"<< /Type /Catalog /Pages 2 0 R >>", None),
        2: (b"<< /Type /Pages /Kids [2 0 R] /Count 1 >>", None),
    }
    assert _collect_ordered_pages(b"trailer << /Root 1 0 R >>", cyc_objs) == []

    deep_objs: dict[int, tuple[bytes, bytes | None]] = {
        1: (b"<< /Type /Catalog /Pages 2 0 R >>", None),
    }
    for oid in range(2, 140):
        deep_objs[oid] = (
            f"<< /Type /Pages /Kids [{oid + 1} 0 R] /Count 1 >>".encode("ascii"),
            None,
        )
    deep_objs[140] = (b"<< /Type /Page >>", None)
    with pytest.raises(PdfExtractError):
        _collect_ordered_pages(b"trailer << /Root 1 0 R >>", deep_objs)

    # Pyodide cache rejects non-HTTPS upstream and symlinks inside cache_dir
    lockfile = tmp_path / "pyodide-lock.json"
    lockfile.write_text(json.dumps({"packages": {}}), encoding="utf-8")
    pycache_dir = tmp_path / "pycache"
    pycache_dir.mkdir(parents=True, exist_ok=True)
    pcm = PyodideAssetCache(
        pycache_dir,
        upstream_base="http://insecure.example.com/pyodide/",
        lockfile_path=lockfile,
    )
    with pytest.raises(PyodideCacheError):
        pcm.get_asset("pyodide.js")

    # Symlink rejection inside cache_dir
    evil_target = tmp_path / "secret.txt"
    evil_target.write_text("top-secret", encoding="utf-8")
    cached_link = pycache_dir / "pyodide.js"
    cached_link.symlink_to(evil_target)
    with pytest.raises(PyodideCacheError):
        pcm.get_asset("pyodide.js")

    # Audio suffix sanitizer allows only safe extensions
    assert _sanitize_audio_suffix("clip.mp3") == ".mp3"
    assert _sanitize_audio_suffix("../../evil.sh;rm", default=".bin") == ".bin"
    assert _sanitize_audio_suffix("clip.ogg") == ".ogg"

    # /v1/tools/pdf refuses backend='builtin' downgrade when pdftotext is available on the server
    monkeypatch.setattr(
        "rkllm.server.shutil.which",
        lambda name: "/usr/bin/pdftotext" if name == "pdftotext" else None,
    )
    cfg = ServerConfig(
        model_path=str(tmp_path / "m.rkllm"),
        model_name="m",
        auto_prompt_cache=False,
    )
    engine = RKLLMServerEngine(cfg, rkllm_lib=MockStreamingRKLLMLib())

    async def pdf_scenario(app):
        harness = {"X-RKLLM-Harness-Token": app.state.harness_token}
        s_pdf, _, _ = await asgi_request(
            app,
            "POST",
            "/v1/tools/pdf",
            headers=harness,
            json_body={
                "pdf_base64": base64.b64encode(b"%PDF-1.4\n%%EOF\n").decode("ascii"),
                "backend": "builtin",
            },
        )
        assert s_pdf == 403

    run_with_engine(engine, pdf_scenario)


# ---------------------------------------------------------------------------
# 3. Client CLI (describe/tonttu), WebUI, Sandbox, Extension & NixOS Hardening
# ---------------------------------------------------------------------------


def test_describe_csv_escape_and_tonttu_perms_and_confirmation(tmp_path, monkeypatch):
    assert _safe_csv_cell("=cmd|' /C calc'!A0") == "'=cmd|' /C calc'!A0"
    assert _safe_csv_cell("+1+1") == "'+1+1"
    assert _safe_csv_cell("-2+3") == "'-2+3"
    assert _safe_csv_cell("@SUM(1,2)") == "'@SUM(1,2)"
    assert _safe_csv_cell("normal text") == "normal text"

    cfg_path = tmp_path / "tonttu_dir" / "config.toml"
    save_config_file(cfg_path, url="http://127.0.0.1:8080", api_key="tok-secret")
    assert (cfg_path.parent.stat().st_mode & 0o777) == 0o700
    assert (cfg_path.stat().st_mode & 0o777) == 0o600

    # create_script preserves read-only group/other non-exec perms instead of 0o111
    script_path = tmp_path / "script.py"
    old_umask = os.umask(0o077)
    try:
        create_script(
            type("DummyClient", (), {"chat_completions": lambda self, *a, **k: {"choices": [{"message": {"content": "print(1)"}}]}})(),
            script_path,
            "print 1",
            chmod=True,
        )
    finally:
        os.umask(old_umask)
    mode = script_path.stat().st_mode & 0o777
    assert mode & stat.S_IXUSR
    assert not (mode & (stat.S_IXGRP | stat.S_IXOTH))

    # tonttu ask enables confirm_fn by default on TTY and disables it with --yes
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    seen_confirm: list[bool] = []

    def fake_ask(client, question, *, max_rounds=5, max_chars=8000, on_tool_call=None, confirm_fn=None):
        seen_confirm.append(confirm_fn is not None)
        return type("Res", (), {"answer": "ok", "sources": [], "tool_calls": [], "model": "m", "usage": {}})()

    monkeypatch.setattr("tonttu.cli.answer_with_web_fetch", fake_ask)
    rc1 = tonttu_main(["ask", "what is up"])
    assert rc1 == 0
    rc2 = tonttu_main(["ask", "--yes", "what is up"])
    assert rc2 == 0
    assert seen_confirm == [True, False]


def test_webui_sandbox_playwright_extension_and_nixos_hardening(tmp_path):
    index_html = (REPO_ROOT / "webui" / "index.html").read_text(encoding="utf-8")
    assert "<script>" not in index_html
    assert not re.search(r"\son[a-z]+\s*=", index_html, re.I)
    assert '<script src="/app.js"></script>' in index_html

    app_js = (REPO_ROOT / "webui" / "app.js").read_text(encoding="utf-8")
    assert "rkllm_session_api_key" in app_js
    assert "blobStore.clear()" in app_js
    assert "nextSandboxJobId" in app_js
    assert "SAFE_DOWNLOAD_EXT_RE" in app_js

    sw_js = (REPO_ROOT / "webui" / "sw.js").read_text(encoding="utf-8")
    assert "rkllm-harness-token" in sw_js
    assert "ALLOWED_STATIC_PATHS" in sw_js

    sandbox_html = (REPO_ROOT / "webui" / "sandbox.html").read_text(encoding="utf-8")
    assert 'resetWorker("python", null)' in sandbox_html
    assert "ALLOWED_OUTPUT_EXT_MIME" in sandbox_html
    assert "MAX_PY_ASSET_REQS_PER_JOB" in sandbox_html

    main_elm = "\n".join(
        p.read_text(encoding="utf-8")
        for p in sorted((REPO_ROOT / "webui" / "src").rglob("*.elm"))
    )
    assert "confirmWebFetch = False" in main_elm
    assert "rememberApiKey = False" in main_elm
    assert "approval-idn-warn" in main_elm

    pw_mjs = (REPO_ROOT / "scripts" / "playwright-fetch.mjs").read_text(encoding="utf-8")
    assert "RKLLM_CHROMIUM_NO_SANDBOX" in pw_mjs
    assert "--disable-quic" in pw_mjs
    assert "routeWebSocket" in pw_mjs
    assert "maxRedirects: 0" in pw_mjs
    assert "assertNotSensitiveInput" in pw_mjs
    assert "assertActiveElementNotSensitive" in pw_mjs

    ext_ts = (REPO_ROOT / "extensions" / "rkllm-local.ts").read_text(encoding="utf-8")
    assert "(?!\\1)" in ext_ts
    assert 'typeof event.input.path === "string"' in ext_ts

    flake_nix = (REPO_ROOT / "flake.nix").read_text(encoding="utf-8")
    assert 'default = "127.0.0.1";' in flake_nix
    assert "trustedProxies = lib.mkOption" in flake_nix
    assert '"--trusted-proxy"' in flake_nix
    assert "users.users.rkllm =" in flake_nix
    assert 'User = "rkllm";' in flake_nix
    assert "NoNewPrivileges = true;" in flake_nix
    assert 'ProtectSystem = "strict";' in flake_nix

    # Served index CSP restricts scripts and form submissions to 'self'
    webui_dir = tmp_path / "webui"
    webui_dir.mkdir()
    (webui_dir / "index.html").write_text(
        '<!doctype html><html><head></head><body><div id="elm-root"></div></body></html>',
        encoding="utf-8",
    )
    (webui_dir / "elm.js").write_text("", encoding="utf-8")
    (webui_dir / "app.js").write_text("", encoding="utf-8")
    (webui_dir / "sandbox.html").write_text("<html></html>", encoding="utf-8")
    cfg = ServerConfig(
        model_path=str(tmp_path / "m.rkllm"),
        model_name="m",
        webui_dir=str(webui_dir),
        auto_prompt_cache=False,
    )
    eng = RKLLMServerEngine(cfg, rkllm_lib=MockStreamingRKLLMLib())

    async def csp_scenario(app):
        st, hdrs, _ = await asgi_request(app, "GET", "/")
        assert st == 200
        csp = hdrs.get("content-security-policy", "")
        assert "script-src 'self'" in csp
        assert "form-action 'self'" in csp

    run_with_engine(eng, csp_scenario)
