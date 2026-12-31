from pathlib import Path
from rkllm import chromium_sandbox
from rkllm import web_fetch
from rkllm.chromium_sandbox import ChromiumSandboxError
from rkllm.chromium_sandbox import ChromiumSandboxManager
from rkllm.chromium_sandbox import execute_read_document
from rkllm.chromium_sandbox import execute_search_document
from rkllm.jobs import ChatJobManager
from rkllm.jobs import MAX_ATTACHMENTS_PER_JOB
from rkllm.jobs import MAX_JOB_ATTACHMENTS_TOTAL_BYTES
from rkllm.pdf_extract import extract_pdf_from_bytes
from rkllm.RKLLM import RKLLM
from rkllm.server import create_app
from rkllm.server import RKLLMServerEngine
from rkllm.server import ServerConfig
from test_jobs import _GatedMockRKLLMLib
from test_server import asgi_request
from test_server import MockStreamingRKLLMLib
from test_server import run_with_engine
import asyncio
import base64
import httpx
import io
import json
import os
import pytest
import shutil
import stat
import subprocess
import sys
import time
import zipfile


def _make_docx_bytes(paragraphs: list[str]) -> bytes:
    buf = io.BytesIO()
    body = "".join(f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in paragraphs)
    doc_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{body}</w:body></w:document>"
    )
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", "<Types></Types>")
        zf.writestr("word/document.xml", doc_xml)
    return buf.getvalue()


def _make_xlsx_bytes() -> bytes:
    buf = io.BytesIO()
    workbook_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<sheets><sheet name="Sales" sheetId="1" r:id="rId1"/></sheets>'
        "</workbook>"
    )
    rels_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
        "</Relationships>"
    )
    shared_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" count="2" uniqueCount="2">'
        "<si><t>Product</t></si><si><t>Widget</t></si>"
        "</sst>"
    )
    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        "<sheetData>"
        '<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1"><v>42</v></c></row>'
        '<row r="2"><c r="A2" t="s"><v>1</v></c><c r="B2"><v>99</v></c></row>'
        "</sheetData></worksheet>"
    )
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("xl/workbook.xml", workbook_xml)
        zf.writestr("xl/_rels/workbook.xml.rels", rels_xml)
        zf.writestr("xl/sharedStrings.xml", shared_xml)
        zf.writestr("xl/worksheets/sheet1.xml", sheet_xml)
    return buf.getvalue()


# --- QuickJS removal verification ---


def test_quickjs_removed_from_repo_and_routes(tmp_path):
    repo_root = Path(__file__).resolve().parent.parent
    assert not (repo_root / "webui" / "quickjs-entry.mjs").exists()
    assert not (repo_root / "webui" / "vendor" / "quickjs").exists()

    lib = MockStreamingRKLLMLib(responses=[[b"ok"]])
    model = RKLLM("/fake/model.rkllm", rkllm_lib=lib)
    engine = RKLLMServerEngine(
        ServerConfig(
            model_path="/fake/model.rkllm",
            model_name="Qwen/Qwen3.5-4B",
            jobs_dir=str(tmp_path / "jobs"),
            auto_prompt_cache=False,
        ),
        model=model,
    )

    async def check(app):
        st, _, body = await asgi_request(app, "GET", "/health")
        assert st == 200
        health = json.loads(body)
        assert "quickjs" not in health
        assert health["server_docs"] is True

        st_qjs, _, _ = await asgi_request(
            app, "GET", "/vendor/quickjs/quickjs-worker.js"
        )
        assert st_qjs == 404

    run_with_engine(engine, check)


# --- ChromiumSandboxManager unit tests ---


def test_chromium_sandbox_fail_closed_without_isolation(tmp_path, monkeypatch):
    webui = tmp_path / "webui"
    webui.mkdir()
    (webui / "sandbox.html").write_text("<html></html>", encoding="utf-8")
    pyo_dir = tmp_path / "pyodide"
    pyo_dir.mkdir()
    fake_bin = tmp_path / "rkllm-playwright-sandbox"
    fake_bin.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    fake_bin.chmod(0o755)

    monkeypatch.setattr(chromium_sandbox, "detect_sandbox_backend", lambda **kw: "none")

    mgr = ChromiumSandboxManager(
        enabled=True,
        webui_dir=webui,
        pyodide_cache_dir=pyo_dir,
        sandbox_bin=str(fake_bin),
    )
    assert mgr.is_available is False
    with pytest.raises(ChromiumSandboxError) as exc_info:
        mgr.run_python("print(1)")
    assert exc_info.value.status_code == 503
    assert "bubblewrap or firejail" in exc_info.value.message

    disabled_mgr = ChromiumSandboxManager(enabled=False, runner=lambda p, t: {"ok": True})
    assert disabled_mgr.is_available is False
    with pytest.raises(ChromiumSandboxError) as exc_disabled:
        disabled_mgr.run_python("print(1)")
    assert exc_disabled.value.status_code == 503


def test_chromium_sandbox_run_python_sanitizes_outputs_and_evicts_web_role():
    evicted = []
    web_fetch.register_chromium_evictor("web", lambda: evicted.append("web"))
    try:
        valid_png = "data:image/png;base64," + base64.b64encode(b"PNG").decode("ascii")
        valid_csv = "data:text/csv;base64," + base64.b64encode(b"a,b\n1,2\n").decode(
            "ascii"
        )
        captured_payload = {}

        def fake_runner(payload, timeout_s):
            captured_payload.update(payload)
            return {
                "ok": True,
                "stdout": "hello world",
                "stderr": "",
                "result": "42",
                "error": "",
                "images": [
                    valid_png,
                    "data:image/svg+xml;base64,PHN2Zz4=",  # blocked SVG
                    "https://evil.example/img.png",  # blocked URL
                ],
                "files": [
                    {
                        "name": "report.csv",
                        "mime": "text/csv",
                        "size": 8,
                        "dataUrl": valid_csv,
                    },
                    {
                        "name": "../../evil.html",
                        "mime": "text/html",
                        "size": 10,
                        "dataUrl": "data:text/html;base64,PHNjcmlwdD4=",  # blocked ext
                    },
                    {
                        "name": "fake.csv",
                        "mime": "text/html",
                        "size": 10,
                        "dataUrl": "data:text/html;base64,PHNjcmlwdD4=",  # mime mismatch
                    },
                ],
            }

        mgr = ChromiumSandboxManager(enabled=True, runner=fake_runner)
        assert mgr.is_available is True
        res = mgr.run_python(
            "print('hello world')",
            files={"input.txt": "alpha"},
            binary_files={"data.bin": b"\x00\x01"},
            packages=["numpy"],
        )
        assert evicted == ["web"]
        assert captured_payload["op"] == "run_python"
        assert captured_payload["packages"] == ["numpy"]
        assert captured_payload["files"] == {"input.txt": "alpha"}
        assert base64.b64decode(captured_payload["binary_files_b64"]["data.bin"]) == b"\x00\x01"
        assert res["ok"] is True
        assert res["images"] == [valid_png]
        assert len(res["files"]) == 1
        assert res["files"][0]["name"] == "report.csv"
        assert "stdout:\nhello world" in res["output"]
        assert "[Generated 1 PNG chart image(s)" in res["output"]
        assert "[Generated 1 downloadable file(s): report.csv]" in res["output"]
    finally:
        web_fetch._CHROMIUM_EVICTORS.pop("web", None)


def test_chromium_sandbox_parse_doc_render_pdf_and_idle_reap(tmp_path):
    pdf_bytes = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n%%EOF\n"

    def fake_runner(payload, timeout_s):
        op = payload.get("op")
        if op == "parse_doc":
            return {
                "ok": True,
                "doc": {
                    "kind": "pdf",
                    "summary": "sample.pdf: 2 pages",
                    "sections": [
                        {"title": "Page 1", "text": "Hello page 1"},
                        {"title": "Page 2", "text": "Finnish sauna report"},
                    ],
                },
            }
        if op == "render_pdf":
            return {
                "ok": True,
                "pdf_base64": base64.b64encode(pdf_bytes).decode("ascii"),
            }
        raise AssertionError(f"Unexpected op: {op}")

    mgr = ChromiumSandboxManager(enabled=True, runner=fake_runner, idle_timeout_s=1)
    doc = mgr.parse_document("sample.pdf", b"%PDF-1.4 dummy")
    assert doc["kind"] == "pdf"
    assert len(doc["sections"]) == 2

    pdf_out = mgr.render_pdf("# Monthly Report\n\nAll good.", title="Report")
    assert pdf_out.startswith(b"%PDF-1.4")

    # Test idle_reap shuts down an expired live Popen handle
    fake_proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(10)"])
    try:
        mgr._proc = fake_proc
        mgr._last_used_at = time.monotonic() - 10.0
        mgr.idle_reap()
        assert mgr.is_running is False
    finally:
        if fake_proc.poll() is None:
            fake_proc.kill()
            fake_proc.wait()


# --- Host <-> Browser Document Tools & PDF Fallback ---


def test_execute_read_and_search_document_native_and_sandbox():
    text_files = {
        "notes.csv": "name,score\nalice,10\nbob,20\ncarol,30",
    }
    binary_files = {
        "memo.docx": _make_docx_bytes(["Quarterly Review", "Target revenue met."]),
        "budget.xlsx": _make_xlsx_bytes(),
    }

    ok_csv, out_csv = execute_read_document(
        {"file": "notes.csv", "start_line": 1, "max_lines": 2},
        text_files=text_files,
        binary_files=binary_files,
    )
    assert ok_csv is True
    assert "alice,10" in out_csv
    assert "more line(s)" in out_csv

    ok_docx, out_docx = execute_read_document(
        {"file": "memo.docx", "section": "1"},
        text_files=text_files,
        binary_files=binary_files,
    )
    assert ok_docx is True
    assert "Target revenue met." in out_docx

    ok_xlsx, out_xlsx = execute_search_document(
        {"file": "budget.xlsx", "query": "Widget"},
        text_files=text_files,
        binary_files=binary_files,
    )
    assert ok_xlsx is True
    assert "Widget" in out_xlsx

    ok_missing, out_missing = execute_read_document(
        {"file": "missing.txt"},
        text_files=text_files,
        binary_files=binary_files,
    )
    assert ok_missing is False
    assert "not found" in out_missing

    # Mocked chromium-sandbox path takes precedence for binary docs when available
    sb = ChromiumSandboxManager(
        enabled=True,
        runner=lambda p, t: {
            "ok": True,
            "doc": {
                "kind": "xlsx",
                "summary": "budget.xlsx: 1 sheet",
                "sections": [{"title": "Sales", "text": "Widget\t99\nBonus\t500"}],
            },
        },
    )
    ok_sb, out_sb = execute_read_document(
        {"file": "budget.xlsx", "section": "Sales"},
        text_files={},
        binary_files=binary_files,
        sandbox_manager=sb,
    )
    assert ok_sb is True
    assert "Bonus\t500" in out_sb


def test_pdf_extract_uses_sandbox_fallback_when_pdftotext_missing(monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda name: None)
    called = []

    def fake_sandbox_extractor(raw_bytes, *, start_page=None, end_page=None, max_chars=12000):
        called.append((raw_bytes, start_page, end_page, max_chars))
        return {
            "page_count": 3,
            "pages": [{"page": 2, "text": "Extracted via unpdf inside chromium-sandbox"}],
            "backend": "unpdf",
        }

    res = extract_pdf_from_bytes(
        b"%PDF-1.4\n%%EOF\n",
        start_page=2,
        end_page=2,
        backend="auto",
        sandbox_extractor=fake_sandbox_extractor,
    )
    assert len(called) == 1
    assert res.backend == "unpdf"
    assert res.page_count == 3
    assert res.pages[0]["text"] == "Extracted via unpdf inside chromium-sandbox"


# --- Warm two-role Chromium coordination (`chromium-web` daemon) ---


def test_warm_playwright_web_manager_daemon_and_role_eviction(tmp_path):
    fake_fetch_script = tmp_path / "fake_fetch.py"
    fake_fetch_script.write_text(
        "\n".join(
            [
                "import json, sys",
                "for line in sys.stdin:",
                "    line = line.strip()",
                "    if not line:",
                "        continue",
                "    req = json.loads(line)",
                "    if req.get('op') == 'shutdown':",
                "        sys.exit(0)",
                "    resp = {",
                "        'id': req.get('id'),",
                "        'ok': True,",
                "        'final_url': req.get('url', ''),",
                "        'status': 200,",
                "        'html': '<html><body><h1>Warm Hello</h1></body></html>',",
                "        'title': 'Warm Page',",
                "    }",
                "    sys.stdout.write(json.dumps(resp) + '\\n')",
                "    sys.stdout.flush()",
            ]
        ),
        encoding="utf-8",
    )
    wrapper_bin = tmp_path / "rkllm-playwright-fetch"
    wrapper_bin.write_text(
        f"#!/bin/sh\nexec {sys.executable} {fake_fetch_script} \"$@\"\n",
        encoding="utf-8",
    )
    wrapper_bin.chmod(0o755)

    sandbox_shutdowns = []
    web_fetch.register_chromium_evictor(
        "sandbox", lambda: sandbox_shutdowns.append("sandbox")
    )
    mgr = web_fetch.WarmPlaywrightWebManager(
        idle_timeout_s=30,
        playwright_bin=str(wrapper_bin),
    )
    try:
        out = mgr.request(
            {"url": "https://example.com/", "mode": "browser"},
            timeout=5.0,
        )
        assert sandbox_shutdowns == ["sandbox"]
        assert out["ok"] is True
        assert out["title"] == "Warm Page"
        assert mgr.is_running is True
    finally:
        mgr.shutdown()
        web_fetch._CHROMIUM_EVICTORS.pop("sandbox", None)
    assert mgr.is_running is False


# --- Per-job attachment storage & lifecycle ---


def test_job_manager_attachments_permissions_limits_and_scrub(tmp_path):
    mgr = ChatJobManager(jobs_dir=tmp_path / "jobs", persist_to_disk=True)
    try:
        job, created = mgr.create_job(model="Qwen/Qwen3.5-4B")
        assert created is True

        stored = mgr.save_job_attachments(
            job.job_id,
            [
                {"name": "../../evil/data.csv", "content": "col1,col2\n1,2\n"},
                {
                    "name": "sheet.xlsx",
                    "data_base64": "data:application/octet-stream;base64,"
                    + base64.b64encode(b"PK\x03\x04dummy").decode("ascii"),
                },
            ],
        )
        assert stored == [".._.._evil_data.csv", "sheet.xlsx"]

        att_dir = mgr.jobs_dir / "attachments" / job.job_id
        assert att_dir.is_dir()
        assert stat.S_IMODE(os.stat(att_dir).st_mode) == 0o700
        manifest_path = att_dir / "manifest.json"
        assert stat.S_IMODE(os.stat(manifest_path).st_mode) == 0o600

        text_f, bin_f = mgr.load_job_attachments(job.job_id)
        assert text_f[".._.._evil_data.csv"] == "col1,col2\n1,2\n"
        assert bin_f["sheet.xlsx"].startswith(b"PK\x03\x04")

        # Enforces per-job limits
        too_many = [{"name": f"f{i}.txt", "content": "x"} for i in range(MAX_ATTACHMENTS_PER_JOB + 1)]
        with pytest.raises(ValueError):
            mgr.save_job_attachments(job.job_id, too_many)

        oversized_b64 = base64.b64encode(b"a" * (MAX_JOB_ATTACHMENTS_TOTAL_BYTES + 1)).decode(
            "ascii"
        )
        with pytest.raises(ValueError):
            mgr.save_job_attachments(
                job.job_id, [{"name": "huge.bin", "data_base64": oversized_b64}]
            )

        # Completing the job scrubs persisted attachments immediately
        mgr.finish_completed(
            job,
            finish_reason="stop",
            usage={"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
        )
        assert not att_dir.exists()
        assert mgr.load_job_attachments(job.job_id) == ({}, {})
    finally:
        mgr.close()


def test_job_manager_sweeps_orphan_attachments_on_startup(tmp_path):
    jobs_dir = tmp_path / "jobs"
    mgr = ChatJobManager(jobs_dir=jobs_dir, persist_to_disk=True)
    try:
        # Persisted job with None request_payload (simulating a crash before scrub)
        job, created = mgr.create_job(model="Qwen/Qwen3.5-4B", request_payload=None)
        assert created is True
        mgr.save_job_attachments(job.job_id, [{"name": "secret.txt", "content": "top secret"}])
        crashed_att_dir = jobs_dir / "attachments" / job.job_id
        assert crashed_att_dir.is_dir()
    finally:
        mgr.close()

    # Completely orphaned attachment directory with no DB row
    orphan_dir = jobs_dir / "attachments" / "job_deadbeefcafe1234"
    orphan_dir.mkdir(parents=True, exist_ok=True)
    (orphan_dir / "manifest.json").write_text("{}", encoding="utf-8")

    # Restarting ChatJobManager marks non-terminal job failed and sweeps both dirs
    restarted = ChatJobManager(jobs_dir=jobs_dir, persist_to_disk=True)
    try:
        assert not crashed_att_dir.exists()
        assert not orphan_dir.exists()
        reloaded = restarted.get(job.job_id)
        assert reloaded is not None
        assert reloaded.status == "failed"
    finally:
        restarted.close()


# --- End-to-end FastAPI integration tests ---


def _py_and_doc_tools():
    return [
        {
            "type": "function",
            "function": {"name": "run_python", "parameters": {"type": "object"}},
        },
        {
            "type": "function",
            "function": {"name": "read_document", "parameters": {"type": "object"}},
        },
        {
            "type": "function",
            "function": {"name": "search_document", "parameters": {"type": "object"}},
        },
    ]


def test_server_headless_runs_python_and_docs_and_scrubs_attachments(tmp_path):
    png_url = "data:image/png;base64," + base64.b64encode(b"PNGDATA").decode("ascii")
    csv_url = "data:text/csv;base64," + base64.b64encode(b"x,y\n1,2\n").decode("ascii")
    py_calls = []

    def fake_runner(payload, timeout_s):
        op = payload.get("op")
        if op == "run_python":
            py_calls.append(payload)
            return {
                "ok": True,
                "stdout": "sum=6",
                "stderr": "",
                "result": "",
                "error": "",
                "images": [png_url],
                "files": [
                    {
                        "name": "summary.csv",
                        "mime": "text/csv",
                        "size": 8,
                        "dataUrl": csv_url,
                    }
                ],
            }
        raise AssertionError(f"Unexpected sandbox op {op}")

    sb = ChromiumSandboxManager(enabled=True, runner=fake_runner)
    fake_lib = MockStreamingRKLLMLib(
        responses=[
            [
                b'<tool_call><function=read_document><parameter=file>sales.csv</parameter></function></tool_call>'
            ],
            [
                b'<tool_call><function=run_python><parameter=code>print("sum=6")</parameter></function></tool_call>'
            ],
            [b"The total is 6 and chart + summary.csv are ready."],
        ]
    )
    engine = RKLLMServerEngine(
        ServerConfig(
            model_path="/models/Qwen3.5-4B.rkllm",
            model_name="Qwen/Qwen3.5-4B",
            chat_template="chatml",
            jobs_dir=str(tmp_path / "jobs"),
            auto_prompt_cache=False,
        ),
        rkllm_lib=fake_lib,
        chromium_sandbox=sb,
    )

    async def scenario(app):
        st_h, _, body_h = await asgi_request(app, "GET", "/health")
        assert st_h == 200
        h = json.loads(body_h)
        assert h["server_pyodide"] is True
        assert h["server_docs"] is True
        assert "quickjs" not in h

        s, _, b = await asgi_request(
            app,
            "POST",
            "/v1/chat/jobs",
            headers={"X-RKLLM-Harness-Token": app.state.harness_token},
            json_body={
                "model": "Qwen/Qwen3.5-4B",
                "messages": [{"role": "user", "content": "Analyze sales.csv"}],
                "tools": _py_and_doc_tools(),
                "attachments": [{"name": "sales.csv", "content": "item,qty\nA,2\nB,4\n"}],
                "server_auto_tools": True,
                "client_request_id": "headless-py-1",
            },
        )
        assert s == 202
        job_id = json.loads(b)["job_id"]
        att_dir = engine.job_manager.jobs_dir / "attachments" / job_id

        deadline = time.monotonic() + 3.0
        state = None
        while time.monotonic() < deadline:
            _, _, bj = await asgi_request(app, "GET", f"/v1/chat/jobs/{job_id}")
            state = json.loads(bj)
            if state["status"] == "completed":
                break
            await asyncio.sleep(0.02)

        assert state is not None
        assert state["status"] == "completed"
        assert state["content"] == "The total is 6 and chart + summary.csv are ready."
        assert len(state["turns"]) == 2
        # Turn 0: read_document executed natively from per-job attachment
        t0_res = state["turns"][0]["tool_results"][0]
        assert t0_res["name"] == "read_document"
        assert t0_res["ok"] is True
        assert "B,4" in t0_res["output"]
        # Turn 1: run_python received the mounted file and returned images + files
        t1_res = state["turns"][1]["tool_results"][0]
        assert t1_res["name"] == "run_python"
        assert t1_res["rendered_with"] == "chromium-sandbox"
        assert t1_res["images"] == [png_url]
        assert t1_res["files"][0]["name"] == "summary.csv"
        assert py_calls[0]["files"]["sales.csv"] == "item,qty\nA,2\nB,4\n"
        # Request payload stripped attachments & completion scrubbed attachment dir
        job_obj = engine.job_manager.get(job_id)
        assert job_obj is not None
        assert job_obj.request_payload is None
        assert not att_dir.exists()

    run_with_engine(engine, scenario)


def test_server_defers_python_when_browser_connected_and_fails_over_on_disconnect(
    tmp_path,
):
    png_url = "data:image/png;base64," + base64.b64encode(b"FAILOVERPNG").decode(
        "ascii"
    )
    py_calls = []

    def fake_runner(payload, timeout_s):
        if payload.get("op") == "run_python":
            py_calls.append(payload)
            return {
                "ok": True,
                "stdout": "failover_ok=1",
                "stderr": "",
                "result": "",
                "error": "",
                "images": [png_url],
                "files": [],
            }
        raise AssertionError("unexpected op")

    # Case A: Connected browser + server_auto_tools=True + suspend_on_tool_call=False -> yields tool_calls to browser
    sb = ChromiumSandboxManager(enabled=True, runner=fake_runner)
    fake_browser = _GatedMockRKLLMLib(
        responses=[
            [
                b'<tool_call><function=run_python><parameter=code>print(1)</parameter></function></tool_call>'
            ]
        ],
        gate_on_calls={0},
    )
    engine_a = RKLLMServerEngine(
        ServerConfig(
            model_path="/models/Qwen3.5-4B.rkllm",
            model_name="Qwen/Qwen3.5-4B",
            chat_template="chatml",
            jobs_dir=str(tmp_path / "jobs_a"),
            auto_prompt_cache=False,
        ),
        rkllm_lib=fake_browser,
        chromium_sandbox=sb,
    )

    async def scenario_browser_connected():
        app = create_app(engine_a)
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            async with app.router.lifespan_context(app):
                r_create = await client.post(
                    "/v1/chat/jobs",
                    headers={"X-RKLLM-Harness-Token": app.state.harness_token},
                    json={
                        "model": "Qwen/Qwen3.5-4B",
                        "messages": [{"role": "user", "content": "Run python"}],
                        "tools": _py_and_doc_tools(),
                        "server_auto_tools": True,
                        "suspend_on_tool_call": False,
                    },
                )
                assert r_create.status_code == 202
                j2_id = r_create.json()["job_id"]
                job_a = engine_a.job_manager.get(j2_id)
                assert job_a is not None

                async def _release_when_subscribed():
                    while engine_a.job_manager.subscriber_count(job_a) == 0:
                        await asyncio.sleep(0.01)
                    fake_browser.release_events[0].set()

                rel_task = asyncio.create_task(_release_when_subscribed())
                async with client.stream(
                    "GET", f"/v1/chat/jobs/{j2_id}/events"
                ) as stream_resp:
                    assert stream_resp.status_code == 200
                    async for line in stream_resp.aiter_lines():
                        if line.strip() == "data: [DONE]":
                            break
                await rel_task
                state_a = (await client.get(f"/v1/chat/jobs/{j2_id}")).json()
                assert py_calls == []
                assert state_a["status"] == "completed"
                assert state_a["finish_reason"] == "tool_calls"
                assert state_a["tool_calls"][0]["function"]["name"] == "run_python"

    asyncio.run(scenario_browser_connected())

    # Case B: suspend_on_tool_call=True -> browser disconnects while awaiting_client_tool -> failover executes on host
    py_calls.clear()
    fake_failover = _GatedMockRKLLMLib(
        responses=[
            [
                b'<tool_call><function=run_python><parameter=code>print("failover_ok=1")</parameter></function></tool_call>'
            ],
            [b"Completed after client disconnect failover."],
        ],
        gate_on_calls={0},
    )
    engine_b = RKLLMServerEngine(
        ServerConfig(
            model_path="/models/Qwen3.5-4B.rkllm",
            model_name="Qwen/Qwen3.5-4B",
            chat_template="chatml",
            jobs_dir=str(tmp_path / "jobs_b"),
            auto_prompt_cache=False,
        ),
        rkllm_lib=fake_failover,
        chromium_sandbox=sb,
    )

    async def scenario_disconnect_failover():
        app = create_app(engine_b)
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            async with app.router.lifespan_context(app):
                resp = await client.post(
                    "/v1/chat/jobs",
                    headers={"X-RKLLM-Harness-Token": app.state.harness_token},
                    json={
                        "model": "Qwen/Qwen3.5-4B",
                        "messages": [{"role": "user", "content": "Run python"}],
                        "tools": _py_and_doc_tools(),
                        "server_auto_tools": True,
                        "suspend_on_tool_call": True,
                        "client_failover_grace_s": 0.05,
                    },
                )
                assert resp.status_code == 202
                job_id = resp.json()["job_id"]
                job = engine_b.job_manager.get(job_id)
                assert job is not None

                # Drive ASGI SSE request directly so we can close/disconnect immediately on awaiting_client_tool
                disconnect_ev = asyncio.Event()

                async def _release_failover():
                    while engine_b.job_manager.subscriber_count(job) == 0:
                        await asyncio.sleep(0.01)
                    fake_failover.release_events[0].set()

                rel_task = asyncio.create_task(_release_failover())
                scope = {
                    "type": "http",
                    "asgi": {"version": "3.0"},
                    "http_version": "1.1",
                    "method": "GET",
                    "scheme": "http",
                    "path": f"/v1/chat/jobs/{job_id}/events",
                    "raw_path": f"/v1/chat/jobs/{job_id}/events".encode("ascii"),
                    "query_string": b"",
                    "headers": [(b"host", b"testserver")],
                    "client": ("127.0.0.1", 12345),
                    "server": ("testserver", 80),
                }

                async def receive():
                    await disconnect_ev.wait()
                    return {"type": "http.disconnect"}

                async def send(message):
                    if message.get("type") == "http.response.body":
                        if b'"awaiting_client_tool"' in (message.get("body") or b""):
                            disconnect_ev.set()

                await asyncio.wait_for(app(scope, receive, send), timeout=3.0)
                await rel_task

                # Browser disconnected after awaiting_client_tool; failover triggers after 0.05s
                deadline = time.monotonic() + 3.0
                final_state = None
                while time.monotonic() < deadline:
                    r_poll = await client.get(f"/v1/chat/jobs/{job_id}")
                    final_state = r_poll.json()
                    if final_state["status"] == "completed":
                        break
                    await asyncio.sleep(0.03)

                assert final_state is not None
                assert final_state["status"] == "completed"
                assert final_state["content"] == "Completed after client disconnect failover."
                assert len(py_calls) == 1
                assert len(final_state["turns"]) == 1
                assert final_state["turns"][0]["tool_results"][0]["images"] == [png_url]

    asyncio.run(scenario_disconnect_failover())


def test_server_render_pdf_llm_tool_in_chat_job(tmp_path):
    pdf_bytes = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n%%EOF\n"
    sb = ChromiumSandboxManager(
        enabled=True,
        runner=lambda p, t: {
            "ok": True,
            "pdf_base64": base64.b64encode(pdf_bytes).decode("ascii"),
        },
    )
    fake_lib = MockStreamingRKLLMLib(
        responses=[
            [
                b'<tool_call><function=render_pdf><parameter=content># Quarterly\nHello</parameter><parameter=title>Q1</parameter><parameter=filename>q1.pdf</parameter></function></tool_call>'
            ],
            [b"Your Q1 PDF is ready."],
        ]
    )
    engine = RKLLMServerEngine(
        ServerConfig(
            model_path="/models/Qwen3.5-4B.rkllm",
            model_name="Qwen/Qwen3.5-4B",
            chat_template="chatml",
            jobs_dir=str(tmp_path / "jobs"),
            auto_prompt_cache=False,
        ),
        rkllm_lib=fake_lib,
        chromium_sandbox=sb,
    )

    async def scenario(app):
        s, _, b = await asgi_request(
            app,
            "POST",
            "/v1/chat/jobs",
            headers={"X-RKLLM-Harness-Token": app.state.harness_token},
            json_body={
                "model": "Qwen/Qwen3.5-4B",
                "messages": [{"role": "user", "content": "Create a Q1 PDF"}],
                "tools": [
                    {
                        "type": "function",
                        "function": {"name": "render_pdf", "parameters": {"type": "object"}},
                    }
                ],
                "server_auto_tools": True,
                "client_request_id": "render-pdf-llm-1",
            },
        )
        assert s == 202
        job_id = json.loads(b)["job_id"]
        deadline = time.monotonic() + 3.0
        state = None
        while time.monotonic() < deadline:
            _, _, bj = await asgi_request(app, "GET", f"/v1/chat/jobs/{job_id}")
            state = json.loads(bj)
            if state["status"] == "completed":
                break
            await asyncio.sleep(0.02)

        assert state is not None
        assert state["status"] == "completed"
        assert state["content"] == "Your Q1 PDF is ready."
        res = state["turns"][0]["tool_results"][0]
        assert res["name"] == "render_pdf"
        assert res["rendered_with"] == "chromium-sandbox"
        assert res["files"][0]["name"] == "q1.pdf"
        assert res["files"][0]["dataUrl"].startswith("data:application/pdf;base64,")

    run_with_engine(engine, scenario)


def test_render_pdf_endpoint_auth_and_headers(tmp_path):
    pdf_bytes = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n%%EOF\n"
    sb = ChromiumSandboxManager(
        enabled=True,
        runner=lambda p, t: {
            "ok": True,
            "pdf_base64": base64.b64encode(pdf_bytes).decode("ascii"),
        },
    )
    fake_lib = MockStreamingRKLLMLib(responses=[[b"ok"]])
    engine = RKLLMServerEngine(
        ServerConfig(
            model_path="/models/Qwen3.5-4B.rkllm",
            model_name="Qwen/Qwen3.5-4B",
            jobs_dir=str(tmp_path / "jobs"),
            auto_prompt_cache=False,
        ),
        rkllm_lib=fake_lib,
        chromium_sandbox=sb,
    )

    async def scenario(app):
        st_noauth, _, _ = await asgi_request(
            app,
            "POST",
            "/v1/tools/render-pdf",
            json_body={"content": "# Hello"},
        )
        assert st_noauth == 401

        st_empty, _, _ = await asgi_request(
            app,
            "POST",
            "/v1/tools/render-pdf",
            headers={"X-RKLLM-Harness-Token": app.state.harness_token},
            json_body={"content": "   "},
        )
        assert st_empty == 400

        st_ok, hdrs, body = await asgi_request(
            app,
            "POST",
            "/v1/tools/render-pdf",
            headers={"X-RKLLM-Harness-Token": app.state.harness_token},
            json_body={"content": "# Hello\n\nPDF body", "title": "My Report"},
        )
        assert st_ok == 200
        assert body.startswith(b"%PDF-1.4")
        hdrs_l = {k.lower(): v for k, v in hdrs.items()}
        assert "application/pdf" in hdrs_l.get("content-type", "")
        assert hdrs_l.get("x-content-type-options") == "nosniff"
        assert "default-src 'none'; sandbox" in hdrs_l.get("content-security-policy", "")
        assert hdrs_l.get("cache-control") == "no-store"

    run_with_engine(engine, scenario)
