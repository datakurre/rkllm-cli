from pathlib import Path
from rkllm.batches import BatchError
from rkllm.batches import extract_document_text_from_bytes
from rkllm.describe import encode_image_for_api
from rkllm.file_convert import convert_document_with_libreoffice
from rkllm.file_convert import convert_image_bytes_to_png
from rkllm.file_convert import FileConvertError
from rkllm.file_convert import find_imagemagick_binary
from rkllm.file_convert import is_supported_raster_image
from rkllm.file_convert import run_isolated_subprocess
from rkllm.file_convert import sniff_file_format
from rkllm.vision import decode_data_image_url
from rkllm.vision import preprocess_image_bytes
from rkllm.vision import VisionError
import base64
import io
import os
import pytest
import stat
import sys
import time
import zipfile


def _make_sample_png(width: int = 16, height: int = 12, color=(40, 120, 200)) -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (width, height), color).save(buf, format="PNG")
    return buf.getvalue()


def _make_minimal_xlsx_bytes(sheet_text: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("xl/workbook.xml", "<workbook/>")
        zf.writestr(
            "xl/sharedStrings.xml",
            f'<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><si><t>{sheet_text}</t></si></sst>',
        )
        zf.writestr(
            "xl/worksheets/sheet1.xml",
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            '<sheetData><row><c t="s"><v>0</v></c></row></sheetData></worksheet>',
        )
    return buf.getvalue()


def _make_minimal_pptx_bytes(slide_text: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("ppt/presentation.xml", "<presentation/>")
        zf.writestr(
            "ppt/slides/slide1.xml",
            '<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
            'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
            f"<p:cSld><p:spTree><p:sp><p:txBody><a:p><a:r><a:t>{slide_text}</a:t></a:r></a:p></p:txBody></p:sp></p:spTree></p:cSld></p:sld>",
        )
    return buf.getvalue()


def test_sniff_file_format_detects_misnamed_images_and_documents():
    # Misnamed JPEG XL bare codestream (like failing-logo.jpg)
    jxl_bare = b"\xff\x0a\x38\x05\x46\x0f\x00\x13"
    s_jxl = sniff_file_format(jxl_bare, filename="failing-logo.jpg", mime_type="image/jpeg")
    assert s_jxl.kind == "image"
    assert s_jxl.format == "jxl"
    assert s_jxl.imagemagick_coder == "jxl"
    assert is_supported_raster_image(jxl_bare, filename="failing-logo.jpg")

    # JPEG XL ISOBMFF container
    jxl_box = b"\x00\x00\x00\x0cJXL \r\n\x87\n\x00\x00\x00\x14ftypjxl "
    assert sniff_file_format(jxl_box, filename="photo.jpg").format == "jxl"

    # Misnamed AVIF (like example.jpg)
    avif_hdr = b"\x00\x00\x00\x1cftypavif\x00\x00\x00\x00avifmif1miaf"
    s_avif = sniff_file_format(avif_hdr, filename="example.jpg", mime_type="image/jpeg")
    assert s_avif.kind == "image"
    assert s_avif.format == "avif"
    assert s_avif.imagemagick_coder == "avif"
    assert is_supported_raster_image(avif_hdr, filename="example.jpg")

    # HEIC
    heic_hdr = b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00mif1heic"
    assert sniff_file_format(heic_hdr, filename="IMG_001.HEIC").format == "heic"

    # SVG is detected as svg with no ImageMagick coder and blocked from raster image path
    svg_bytes = b'<?xml version="1.0"?><svg xmlns="http://www.w3.org/2000/svg"></svg>'
    s_svg = sniff_file_format(svg_bytes, filename="logo.png")
    assert s_svg.kind == "image"
    assert s_svg.format == "svg"
    assert s_svg.imagemagick_coder is None
    assert not is_supported_raster_image(svg_bytes, filename="logo.png")

    # Legacy OLE2 Office and RTF
    ole2 = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 32
    assert sniff_file_format(ole2, filename="report.doc").format == "doc"
    assert sniff_file_format(ole2, filename="budget.xls").format == "xls"
    assert sniff_file_format(b"{\\rtf1\\ansi Hello}", filename="notes.rtf").format == "rtf"

    # Misnamed Office ZIP archive detected by internal zip members
    xlsx_bytes = _make_minimal_xlsx_bytes("Revenue")
    assert sniff_file_format(xlsx_bytes, filename="upload.bin").format == "xlsx"


def _is_process_running(pid: int) -> bool:
    """Return True if pid is alive and NOT a dead zombie waiting to be reaped by PID 1."""
    stat_path = Path(f"/proc/{pid}/stat")
    if stat_path.exists():
        try:
            text = stat_path.read_text(encoding="ascii", errors="ignore")
            rparen = text.rfind(")")
            if rparen != -1:
                state = text[rparen + 2 :].split()[0]
                if state in ("Z", "X", "x"):
                    return False
        except OSError:
            return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def test_run_isolated_subprocess_reaps_grandchildren_on_timeout(tmp_path):
    pid_file = tmp_path / "grandchild.pid"
    script = (
        "import subprocess, sys, time, pathlib\n"
        f"p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
        f"pathlib.Path({str(pid_file)!r}).write_text(str(p.pid))\n"
        "time.sleep(60)\n"
    )
    res = run_isolated_subprocess(
        [sys.executable, "-c", script],
        timeout=0.5,
        grace_seconds=0.2,
        kill_pg_on_exit=True,
    )
    assert res.timed_out is True
    assert pid_file.is_file()
    gc_pid = int(pid_file.read_text().strip())
    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline and _is_process_running(gc_pid):
        time.sleep(0.05)
    assert not _is_process_running(gc_pid), f"Grandchild process {gc_pid} survived timeout cleanup!"


def test_run_isolated_subprocess_kills_detached_background_child_on_exit(tmp_path):
    pid_file = tmp_path / "bg.pid"
    script = (
        "import subprocess, sys, pathlib\n"
        "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
        f"pathlib.Path({str(pid_file)!r}).write_text(str(p.pid))\n"
    )
    res = run_isolated_subprocess(
        [sys.executable, "-c", script],
        timeout=5.0,
        kill_pg_on_exit=True,
    )
    assert res.timed_out is False
    assert res.returncode == 0
    bg_pid = int(pid_file.read_text().strip())
    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline and _is_process_running(bg_pid):
        time.sleep(0.05)
    assert not _is_process_running(bg_pid), f"Background grandchild {bg_pid} survived normal exit cleanup!"


def test_convert_image_blocks_svg_and_documents():
    with pytest.raises(FileConvertError) as exc_svg:
        convert_image_bytes_to_png(b"<svg xmlns='http://www.w3.org/2000/svg'/>")
    assert exc_svg.value.status_code == 400
    assert "SVG" in exc_svg.value.message

    with pytest.raises(FileConvertError) as exc_pdf:
        convert_image_bytes_to_png(b"%PDF-1.7\n1 0 obj\nendobj\n")
    assert exc_pdf.value.status_code == 400


def test_decode_data_image_url_allows_modern_raster_and_still_blocks_svg():
    jxl_bytes = b"\xff\x0a\x38\x05\x46\x0f\x00\x13"
    uri = "data:image/jxl;base64," + base64.b64encode(jxl_bytes).decode("ascii")
    assert decode_data_image_url(uri) == jxl_bytes

    avif_bytes = b"\x00\x00\x00\x1cftypavif\x00\x00\x00\x00avif"
    uri_avif = "data:image/avif;base64," + base64.b64encode(avif_bytes).decode("ascii")
    assert decode_data_image_url(uri_avif) == avif_bytes

    with pytest.raises(VisionError):
        decode_data_image_url("data:image/svg+xml;base64,PHN2Zy8+")


def test_vision_and_describe_fallback_to_imagemagick_mocked(monkeypatch, tmp_path):
    fake_jxl = b"\xff\x0a\x38\x05\x46\x0f\x00\x13"
    sample_png = _make_sample_png(width=24, height=16, color=(10, 200, 30))
    calls: list[bytes] = []

    def _fake_convert(image_bytes: bytes, **kwargs) -> bytes:
        calls.append(image_bytes)
        return sample_png

    monkeypatch.setattr("rkllm.vision.convert_image_bytes_to_png", _fake_convert)
    monkeypatch.setattr("rkllm.describe.convert_image_bytes_to_png", _fake_convert)

    rgb = preprocess_image_bytes(fake_jxl, 32, 32)
    assert len(rgb) == 32 * 32 * 3
    assert len(calls) == 1

    img_path = tmp_path / "failing-logo.jpg"
    img_path.write_bytes(fake_jxl)
    data_uri, orig_w, orig_h = encode_image_for_api(img_path, max_size=896)
    assert data_uri.startswith("data:image/jpeg;base64,")
    assert (orig_w, orig_h) == (24, 16)
    assert len(calls) == 2


@pytest.mark.skipif(
    find_imagemagick_binary() is None,
    reason="ImageMagick (magick/convert) not installed in test environment",
)
def test_real_imagemagick_decodes_failing_jxl_and_avif_samples():
    repo_root = Path(__file__).resolve().parent.parent
    jxl_file = repo_root / "failing-logo.jpg"
    if jxl_file.is_file():
        rgb = preprocess_image_bytes(jxl_file.read_bytes(), 64, 64)
        assert len(rgb) == 64 * 64 * 3
        uri, w, h = encode_image_for_api(jxl_file, max_size=512)
        assert uri.startswith("data:image/jpeg;base64,")
        assert w > 0 and h > 0

    avif_file = repo_root / "example.jpg"
    if avif_file.is_file():
        rgb = preprocess_image_bytes(avif_file.read_bytes(), 64, 64)
        assert len(rgb) == 64 * 64 * 3
        uri, w, h = encode_image_for_api(avif_file, max_size=512)
        assert uri.startswith("data:image/jpeg;base64,")
        assert w > 0 and h > 0


def test_libreoffice_document_conversion_and_batch_extraction(monkeypatch, tmp_path):
    # Create a fake soffice executable that validates isolated flags/env and emits output
    fake_soffice = tmp_path / "soffice"
    xlsx_out = _make_minimal_xlsx_bytes("Legacy Excel Revenue 99000")
    pptx_out = _make_minimal_pptx_bytes("Legacy Deck Slide One")
    xlsx_b64 = base64.b64encode(xlsx_out).decode("ascii")
    pptx_b64 = base64.b64encode(pptx_out).decode("ascii")

    fake_soffice.write_text(
        f"#!{sys.executable}\n"
        "import base64, os, pathlib, sys\n"
        "args = sys.argv[1:]\n"
        "assert '--headless' in args, args\n"
        "assert any(a.startswith('-env:UserInstallation=file://') for a in args), args\n"
        "assert os.environ.get('SAL_USE_VCLPLUGIN') == 'svp'\n"
        "fmt = args[args.index('--convert-to') + 1]\n"
        "outdir = pathlib.Path(args[args.index('--outdir') + 1])\n"
        "if fmt == 'xlsx':\n"
        f"    (outdir / 'input.xlsx').write_bytes(base64.b64decode({xlsx_b64!r}))\n"
        "elif fmt == 'pptx':\n"
        f"    (outdir / 'input.pptx').write_bytes(base64.b64decode({pptx_b64!r}))\n"
        "else:\n"
        "    (outdir / 'input.txt').write_text('Converted legacy Word document body', encoding='utf-8')\n",
        encoding="utf-8",
    )
    fake_soffice.chmod(fake_soffice.stat().st_mode | stat.S_IXUSR)

    monkeypatch.setattr("rkllm.file_convert.find_libreoffice_binary", lambda: str(fake_soffice))
    monkeypatch.setattr("rkllm.batches.find_libreoffice_binary", lambda: str(fake_soffice))
    monkeypatch.setattr("rkllm.file_convert.shutil.which", lambda name: None)

    ole2_header = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 64

    # Without a real bwrap/firejail sandbox or explicit RKLLM_SANDBOX_MODE opt-in, LibreOffice fails closed.
    monkeypatch.delenv("RKLLM_SANDBOX_MODE", raising=False)
    with pytest.raises(BatchError):
        extract_document_text_from_bytes(ole2_header, filename="memo.doc")

    # Explicit RKLLM_SANDBOX_MODE=tini allows running inside tini-isolated subprocess when opted in.
    monkeypatch.setenv("RKLLM_SANDBOX_MODE", "tini")

    # 1. Legacy .doc -> txt
    doc_txt = extract_document_text_from_bytes(ole2_header, filename="memo.doc")
    assert "Converted legacy Word document body" in doc_txt

    # 2. Legacy .rtf -> txt
    rtf_txt = extract_document_text_from_bytes(b"{\\rtf1\\ansi Hello}", filename="letter.rtf")
    assert "Converted legacy Word document body" in rtf_txt

    # 3. Legacy .xls -> xlsx -> tab-separated sheet text
    xls_txt = extract_document_text_from_bytes(ole2_header, filename="budget.xls")
    assert "Legacy Excel Revenue 99000" in xls_txt

    # 4. Legacy .ppt -> pptx -> slide text
    ppt_txt = extract_document_text_from_bytes(ole2_header, filename="pitch.ppt")
    assert "Legacy Deck Slide One" in ppt_txt

    # 5. Direct convert_document_with_libreoffice helper
    out_bytes, out_name = convert_document_with_libreoffice(
        ole2_header,
        filename="memo.doc",
        soffice_bin=str(fake_soffice),
    )
    assert out_name == "input.txt"
    assert b"Converted legacy Word document body" in out_bytes


def test_extract_document_rejects_unrecognized_binary():
    raw_bin = b"\x00\x01\x02\x03\x04\x05\xff\xfe\x00\x00randombinary"
    with pytest.raises(BatchError) as exc:
        extract_document_text_from_bytes(raw_bin, filename="mystery.bin")
    assert exc.value.status_code == 415


def test_tiered_sandbox_builds_bwrap_and_firejail_and_enforces_no_new_privs(tmp_path):
    from rkllm.file_convert import _build_bwrap_argv
    from rkllm.file_convert import _build_firejail_argv
    from rkllm.file_convert import detect_sandbox_backend
    from rkllm.file_convert import reset_isolation_probe_cache

    work = tmp_path / "job"
    work.mkdir()

    # Verify bwrap argv enforces zero-network, PID namespace, cap-drop, RO /nix/store, RW job dir
    bwrap_argv = _build_bwrap_argv("/usr/bin/bwrap", ["/bin/echo", "hi"], work_dir=work)
    assert "--unshare-all" in bwrap_argv
    assert "--die-with-parent" in bwrap_argv
    assert "--cap-drop" in bwrap_argv and "ALL" in bwrap_argv
    assert "--bind" in bwrap_argv and str(work.resolve()) in bwrap_argv
    assert bwrap_argv[-3:] == ["--", "/bin/echo", "hi"]

    # Verify firejail argv enforces --noprofile, --net=none, --seccomp, --caps.drop=all, --private
    fj_argv = _build_firejail_argv("/usr/bin/firejail", ["/bin/echo", "hi"], work_dir=work)
    assert "--noprofile" in fj_argv
    assert "--net=none" in fj_argv
    assert "--seccomp" in fj_argv
    assert "--caps.drop=all" in fj_argv
    assert f"--private={work.resolve()}" in fj_argv
    assert fj_argv[-3:] == ["--", "/bin/echo", "hi"]

    # Verify auto-tier fallback with fake bwrap/firejail binaries
    reset_isolation_probe_cache()
    fake_ok = tmp_path / "fake_bwrap_ok"
    fake_ok.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    fake_ok.chmod(0o755)
    fake_fail = tmp_path / "fake_bwrap_fail"
    fake_fail.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    fake_fail.chmod(0o755)

    assert detect_sandbox_backend(bwrap_bin=str(fake_ok), firejail_bin=str(fake_fail)) == "bwrap"
    assert detect_sandbox_backend(bwrap_bin=str(fake_fail), firejail_bin=str(fake_ok)) == "firejail"
    assert detect_sandbox_backend(bwrap_bin=str(fake_fail), firejail_bin=str(fake_fail), tini_bin=str(fake_ok)) == "tini"
    assert detect_sandbox_backend(mode="none") == "basic"

    # Verify PR_SET_NO_NEW_PRIVS is actually set on Linux child processes
    if sys.platform.startswith("linux"):
        res = run_isolated_subprocess(
            [
                sys.executable,
                "-c",
                "status = open('/proc/self/status').read()\n"
                "line = [l for l in status.splitlines() if l.startswith('NoNewPrivs:')][0]\n"
                "print(line.strip())",
            ],
            isolation_mode="none",
            timeout=5.0,
        )
        assert res.returncode == 0
        assert res.stdout.decode().strip() == "NoNewPrivs:\t1"

