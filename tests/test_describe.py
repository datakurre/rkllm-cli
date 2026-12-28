from pathlib import Path
from PIL import Image
from rkllm.cli import cli
from rkllm.describe import describe_image
from rkllm.describe import DescribeError
from rkllm.describe import encode_image_for_api
from rkllm.describe import format_results
from rkllm.describe import format_xmp
from rkllm.describe import ImageDescriptionResult
from rkllm.describe import normalize_chat_completions_url
from rkllm.describe import normalize_format
from rkllm.describe import parse_structured_response
from rkllm.describe import read_existing_exif_description
from rkllm.describe import TAG_EXIF_IFD_POINTER
from rkllm.describe import TAG_IMAGE_DESCRIPTION
from rkllm.describe import TAG_USER_COMMENT
from rkllm.describe import TAG_XP_KEYWORDS
from rkllm.describe import TAG_XP_TITLE
from rkllm.describe import write_exif_metadata
from rkllm.describe import write_sidecar_file
from rkllm.server import RKLLMServerEngine
from rkllm.server import ServerConfig
from test_server import asgi_request
from test_server import MockStreamingRKLLMLib
from test_server import run_with_engine
from test_tools import MockRKNNLib
from typer.testing import CliRunner
import base64
import csv
import http.server
import io
import json
import pytest
import stat
import threading
import xml.etree.ElementTree as ET


def _make_jpeg(
    path: Path,
    size: tuple[int, int] = (120, 80),
    color: tuple[int, int, int] = (40, 120, 200),
    exif_bytes: bytes | None = None,
) -> Path:
    img = Image.new("RGB", size, color)
    # Add non-uniform pixels so DCT compression is realistic
    for x in range(min(size[0], 30)):
        img.putpixel((x, x % size[1]), ((x * 7) % 256, 255 - (x * 5) % 256, 90))
    kwargs: dict = {"format": "JPEG", "quality": 90}
    if exif_bytes is not None:
        kwargs["exif"] = exif_bytes
    img.save(path, **kwargs)
    return path


def _make_png(
    path: Path,
    size: tuple[int, int] = (64, 48),
    rgba: bool = False,
) -> Path:
    mode = "RGBA" if rgba else "RGB"
    color = (20, 180, 90, 128) if rgba else (20, 180, 90)
    img = Image.new(mode, size, color)
    img.save(path, format="PNG")
    return path


def _make_webp(path: Path, size: tuple[int, int] = (64, 48)) -> Path:
    img = Image.new("RGB", size, (180, 60, 40))
    img.save(path, format="WEBP", lossless=True)
    return path


def _extract_jpeg_scan_data(raw: bytes) -> bytes:
    """Return everything from SOS (0xFFDA) to end-of-file for pixel-losslessness proof."""
    pos = 2
    while pos < len(raw):
        assert raw[pos] == 0xFF
        while pos < len(raw) and raw[pos] == 0xFF:
            pos += 1
        marker = raw[pos]
        pos += 1
        if marker == 0xDA:
            return raw[pos - 2 :]
        if marker in {0x01, 0xD0, 0xD1, 0xD2, 0xD3, 0xD4, 0xD5, 0xD6, 0xD7, 0xD8, 0xD9}:
            continue
        seg_len = int.from_bytes(raw[pos : pos + 2], "big")
        pos += seg_len
    raise AssertionError("No SOS marker found")


# --- URL & format normalization ---


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("http://127.0.0.1:8080", "http://127.0.0.1:8080/v1/chat/completions"),
        ("http://127.0.0.1:8080/", "http://127.0.0.1:8080/v1/chat/completions"),
        ("https://mind2.ts.net/v1", "https://mind2.ts.net/v1/chat/completions"),
        ("https://mind2.ts.net/v1/", "https://mind2.ts.net/v1/chat/completions"),
        (
            "https://mind2.ts.net/v1/chat/completions",
            "https://mind2.ts.net/v1/chat/completions",
        ),
    ],
)
def test_normalize_chat_completions_url(raw, expected):
    assert normalize_chat_completions_url(raw) == expected


def test_normalize_chat_completions_url_rejects_invalid_scheme():
    with pytest.raises(ValueError):
        normalize_chat_completions_url("ftp://example.com")


def test_normalize_format_aliases():
    assert normalize_format("txt") == "text"
    assert normalize_format("md") == "markdown"
    assert normalize_format("ndjson") == "jsonl"
    assert normalize_format("XMP") == "xmp"
    with pytest.raises(ValueError):
        normalize_format("docx")


# --- Image preparation ---


def test_encode_image_for_api_resizes_and_orients(tmp_path):
    # Create a 1600x800 landscape image with EXIF Orientation=6 (90 deg CW -> portrait 800x1600)
    exif = Image.Exif()
    exif[0x0112] = 6
    src = _make_jpeg(
        tmp_path / "rotated.jpg", size=(1600, 800), exif_bytes=exif.tobytes()
    )

    data_url, orig_w, orig_h = encode_image_for_api(src, max_size=400)
    assert data_url.startswith("data:image/jpeg;base64,")
    assert (orig_w, orig_h) == (800, 1600)

    b64_part = data_url.split(",", 1)[1]
    decoded = base64.b64decode(b64_part)
    with Image.open(io.BytesIO(decoded)) as out_img:
        assert out_img.size == (200, 400)


def test_encode_image_for_api_rgba_png_and_raw_passthrough(tmp_path):
    png = _make_png(tmp_path / "alpha.png", size=(64, 48), rgba=True)

    # With max_size > 0, RGBA PNG converts cleanly to JPEG
    data_url, w, h = encode_image_for_api(png, max_size=896)
    assert data_url.startswith("data:image/jpeg;base64,")
    assert (w, h) == (64, 48)

    # With max_size == 0, PNG bytes pass through as data:image/png
    raw_url, w2, h2 = encode_image_for_api(png, max_size=0)
    assert raw_url.startswith("data:image/png;base64,")
    assert (w2, h2) == (64, 48)
    assert base64.b64decode(raw_url.split(",", 1)[1]) == png.read_bytes()


def test_encode_image_for_api_missing_file(tmp_path):
    with pytest.raises(DescribeError, match="not found"):
        encode_image_for_api(tmp_path / "missing.jpg")


# --- Structured response parsing ---


def test_parse_structured_response_variants():
    t, d, k = parse_structured_response(
        '```json\n{"title": "Sunset Pier", "description": "Warm dusk over a wooden pier.", "keywords": ["sunset", "pier", "Sunset", "lake"]}\n```'
    )
    assert t == "Sunset Pier"
    assert d == "Warm dusk over a wooden pier."
    assert k == ["sunset", "pier", "lake"]

    # Comma-separated keywords fallback
    t2, d2, k2 = parse_structured_response(
        '{"headline": "Cat", "caption": "Tabby cat on sofa.", "tags": "cat, sofa, indoor"}'
    )
    assert t2 == "Cat"
    assert d2 == "Tabby cat on sofa."
    assert k2 == ["cat", "sofa", "indoor"]

    # Non-JSON plain text fallback
    t3, d3, k3 = parse_structured_response("A quiet forest trail in autumn.")
    assert t3 is None
    assert d3 == "A quiet forest trail in autumn."
    assert k3 == []


# --- API call & end-to-end integration with RKLLM FastAPI server ---


def test_describe_image_payload_and_error_handling(tmp_path):
    img = _make_jpeg(tmp_path / "sample.jpg")
    captured: dict = {}

    def fake_post(url, payload, headers, timeout):
        captured["url"] = url
        captured["payload"] = payload
        captured["headers"] = headers
        captured["timeout"] = timeout
        body = {
            "id": "chatcmpl-1",
            "model": "Qwen/Qwen3.5-4B",
            "choices": [
                {
                    "index": 0,
                    "message": {
                        "role": "assistant",
                        "content": '{"title": "Blue Square", "description": "A vivid blue graphic.", "keywords": ["blue", "graphic"]}',
                        "reasoning_content": "Checked colors.",
                    },
                    "finish_reason": "stop",
                }
            ],
            "usage": {
                "prompt_tokens": 120,
                "completion_tokens": 24,
                "total_tokens": 144,
            },
        }
        return 200, json.dumps(body).encode("utf-8")

    res = describe_image(
        img,
        api_url="https://mind2.tailnet.ts.net/v1",
        api_key="secret-token",
        model="Qwen/Qwen3.5-4B",
        structured=True,
        max_tokens=256,
        temperature=0.2,
        thinking=False,
        timeout=90.0,
        http_post=fake_post,
    )
    assert captured["url"] == "https://mind2.tailnet.ts.net/v1/chat/completions"
    assert captured["headers"]["Authorization"] == "Bearer secret-token"
    assert captured["payload"]["model"] == "Qwen/Qwen3.5-4B"
    assert captured["payload"]["max_tokens"] == 256
    assert captured["payload"]["temperature"] == 0.2
    assert captured["payload"]["enable_thinking"] is False
    assert captured["payload"]["response_format"] == {"type": "json_object"}
    user_msg = captured["payload"]["messages"][-1]
    assert user_msg["content"][0]["type"] == "image_url"
    assert user_msg["content"][0]["image_url"]["url"].startswith(
        "data:image/jpeg;base64,"
    )

    assert res.title == "Blue Square"
    assert res.description == "A vivid blue graphic."
    assert res.keywords == ["blue", "graphic"]
    assert res.model == "Qwen/Qwen3.5-4B"
    assert res.reasoning == "Checked colors."
    assert res.usage["total_tokens"] == 144

    # HTTP error with OpenAI JSON error body
    def err_post(url, payload, headers, timeout):
        return (
            400,
            json.dumps({"error": {"message": "Vision model not configured"}}).encode(),
        )

    with pytest.raises(DescribeError, match="HTTP 400: Vision model not configured"):
        describe_image(img, http_post=err_post)


def test_describe_image_end_to_end_with_rkllm_serve_vision(tmp_path):
    img = _make_jpeg(tmp_path / "mind2_photo.jpg")
    mock_llm = MockStreamingRKLLMLib(
        responses=[[b"A bright blue rectangle ", b"with a diagonal color accent."]]
    )
    mock_rknn = MockRKNNLib(width=64, height=64, tokens=8, channels=4, n_outputs=1)
    cfg = ServerConfig(
        model_path="Qwen3.5-4B.rkllm",
        model_name="Qwen/Qwen3.5-4B",
        chat_template="chatml",
        vision_model_path="vision.rknn",
        api_key="top-secret",
    )
    engine = RKLLMServerEngine(cfg, rkllm_lib=mock_llm, rknn_lib=mock_rknn)

    async def scenario(app):
        # Exercise exact payload generated by describe_image through FastAPI ASGI
        captured_req: dict = {}

        def capture_post(url, payload, headers, timeout):
            captured_req["payload"] = payload
            captured_req["headers"] = headers
            return (
                200,
                json.dumps(
                    {"choices": [{"message": {"content": "placeholder"}}]}
                ).encode(),
            )

        describe_image(img, api_key="top-secret", http_post=capture_post)
        status, _resp_headers, body = await asgi_request(
            app,
            "POST",
            "/v1/chat/completions",
            headers=captured_req["headers"],
            json_body=captured_req["payload"],
        )
        assert status == 200
        parsed = json.loads(body.decode("utf-8"))
        assert (
            parsed["choices"][0]["message"]["content"]
            == "A bright blue rectangle with a diagonal color accent."
        )
        assert mock_rknn.runs == 1

    run_with_engine(engine, scenario)


def test_describe_image_real_http_loopback(tmp_path):
    img = _make_jpeg(tmp_path / "loopback.jpg")
    seen_auth: list[str | None] = []
    seen_path: list[str] = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            seen_path.append(self.path)
            seen_auth.append(self.headers.get("Authorization"))
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length)
            req_json = json.loads(raw.decode("utf-8"))
            assert req_json["messages"][0]["content"][0]["type"] == "image_url"
            resp = json.dumps(
                {
                    "id": "chatcmpl-loopback",
                    "model": "test-vision",
                    "choices": [
                        {
                            "index": 0,
                            "message": {
                                "role": "assistant",
                                "content": "Loopback test description.",
                            },
                        }
                    ],
                }
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(resp)))
            self.end_headers()
            self.wfile.write(resp)

        def log_message(self, format, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        res = describe_image(
            img,
            api_url=f"http://127.0.0.1:{port}",
            api_key="loop-key",
            timeout=10.0,
        )
        assert res.description == "Loopback test description."
        assert res.model == "test-vision"
        assert seen_path == ["/v1/chat/completions"]
        assert seen_auth == ["Bearer loop-key"]
    finally:
        server.shutdown()
        server.server_close()


# --- Lossless EXIF writing & reading ---


def test_lossless_jpeg_exif_preserves_pixels_and_existing_tags(tmp_path):
    # Create JPEG with existing camera EXIF (Make, Model, DateTimeOriginal, GPS)
    orig_exif = Image.Exif()
    orig_exif[271] = "Fujifilm"
    orig_exif[272] = "X-T5"
    orig_exif.get_ifd(TAG_EXIF_IFD_POINTER)[36867] = "2026:12:25 14:30:00"
    orig_exif.get_ifd(0x8825)[1] = "N"

    jpg = _make_jpeg(tmp_path / "camera.jpg", exif_bytes=orig_exif.tobytes())
    before_bytes = jpg.read_bytes()
    before_scan = _extract_jpeg_scan_data(before_bytes)
    with Image.open(jpg) as im_before:
        before_pixels = im_before.tobytes()

    desc = "Snowy harbour in Helsinki with a warm café glow."
    result = ImageDescriptionResult(
        file=str(jpg),
        title="Helsinki Harbour",
        description=desc,
        keywords=["helsinki", "snow", "harbour"],
    )
    backend, fields = write_exif_metadata(
        jpg,
        result,
        backend="builtin",
        structured=True,
        backup=True,
    )
    assert backend == "builtin"
    assert fields == ["ImageDescription", "UserComment", "XPTitle", "XPKeywords"]

    # Backup was created and matches original byte-for-byte
    backup_path = tmp_path / "camera.jpg_original"
    assert backup_path.is_file()
    assert backup_path.read_bytes() == before_bytes

    # Compressed JPEG scan stream and decoded pixels are 100% bit-for-bit identical
    after_bytes = jpg.read_bytes()
    assert _extract_jpeg_scan_data(after_bytes) == before_scan
    with Image.open(jpg) as im_after:
        assert im_after.tobytes() == before_pixels
        ex = im_after.getexif()
        assert ex.get(271) == "Fujifilm"
        assert ex.get(272) == "X-T5"
        assert ex.get_ifd(TAG_EXIF_IFD_POINTER).get(36867) == "2026:12:25 14:30:00"
        assert ex.get_ifd(0x8825).get(1) == "N"
        assert (
            ex.get(TAG_IMAGE_DESCRIPTION)
            == "Snowy harbour in Helsinki with a warm cafe glow."
        )
        assert TAG_USER_COMMENT in ex.get_ifd(TAG_EXIF_IFD_POINTER)
        assert (
            ex.get(TAG_XP_TITLE) == "Helsinki Harbour".encode("utf-16-le") + b"\x00\x00"
        )
        assert (
            ex.get(TAG_XP_KEYWORDS)
            == "helsinki; snow; harbour".encode("utf-16-le") + b"\x00\x00"
        )

    # Reading back preserves full Unicode via UserComment
    assert read_existing_exif_description(jpg) == desc


def test_lossless_jpeg_exif_without_existing_app1_and_little_endian(tmp_path):
    # JPEG with NO EXIF initially
    jpg = _make_jpeg(tmp_path / "plain.jpg")
    assert read_existing_exif_description(jpg) is None
    before_scan = _extract_jpeg_scan_data(jpg.read_bytes())

    res = ImageDescriptionResult(file=str(jpg), description="Simple ASCII description.")
    backend, fields = write_exif_metadata(jpg, res, backend="builtin")
    assert backend == "builtin"
    assert fields == ["ImageDescription", "UserComment"]
    assert _extract_jpeg_scan_data(jpg.read_bytes()) == before_scan
    assert read_existing_exif_description(jpg) == "Simple ASCII description."

    # Little-endian II EXIF round-trip with Unicode UserComment
    ii_exif = (
        b"Exif\x00\x00II\x2a\x00\x08\x00\x00\x00"
        b"\x01\x00\x0f\x01\x02\x00\x04\x00\x00\x00Cam\x00\x00\x00\x00\x00"
    )
    jpg_le = _make_jpeg(tmp_path / "le.jpg", exif_bytes=ii_exif)
    unicode_desc = "Järvi ja metsä Suomessa"
    write_exif_metadata(
        jpg_le,
        ImageDescriptionResult(file=str(jpg_le), description=unicode_desc),
        backend="builtin",
    )
    assert read_existing_exif_description(jpg_le) == unicode_desc


def test_lossless_png_and_webp_exif_writing(tmp_path):
    png = _make_png(tmp_path / "shot.png")
    with Image.open(png) as im_b:
        png_pixels_before = im_b.tobytes()

    res_png = ImageDescriptionResult(
        file=str(png),
        title="Green Canvas",
        description="A vivid green PNG image with café text.",
        keywords=["green", "test"],
    )
    backend, fields = write_exif_metadata(
        png, res_png, backend="builtin", structured=True
    )
    assert backend == "builtin"
    assert "UserComment" in fields
    with Image.open(png) as im_a:
        assert im_a.tobytes() == png_pixels_before
        assert im_a.info.get("Description") == res_png.description
        assert im_a.info.get("Title") == "Green Canvas"
    assert read_existing_exif_description(png) == res_png.description

    webp = _make_webp(tmp_path / "shot.webp")
    with Image.open(webp) as im_wb:
        webp_pixels_before = im_wb.tobytes()

    res_webp = ImageDescriptionResult(
        file=str(webp),
        description="Warm terracotta square in WebP format.",
    )
    backend_w, fields_w = write_exif_metadata(webp, res_webp, backend="builtin")
    assert backend_w == "builtin"
    assert fields_w == ["ImageDescription", "UserComment"]
    with Image.open(webp) as im_wa:
        assert im_wa.tobytes() == webp_pixels_before
    assert read_existing_exif_description(webp) == res_webp.description


def test_exiftool_backend_invocation(tmp_path):
    jpg = _make_jpeg(tmp_path / "photo.jpg")
    log_file = tmp_path / "exiftool_invoked.json"
    fake_tool = tmp_path / "fake_exiftool.sh"
    fake_tool.write_text(
        f"""#!/usr/bin/env python3
import json, sys
from pathlib import Path
args = sys.argv[1:]
jpayload = None
for a in args:
    if a.startswith("-j="):
        jpayload = json.loads(Path(a[3:]).read_text(encoding="utf-8"))
Path({str(log_file)!r}).write_text(json.dumps({{"args": args, "json": jpayload}}), encoding="utf-8")
""",
        encoding="utf-8",
    )
    fake_tool.chmod(fake_tool.stat().st_mode | stat.S_IEXEC)

    res = ImageDescriptionResult(
        file=str(jpg),
        title="Autumn Leaves",
        description='Line 1\nLine 2 with café & "quotes"',
        keywords=["autumn", "leaves"],
    )
    backend, fields = write_exif_metadata(
        jpg,
        res,
        backend="exiftool",
        structured=True,
        backup=False,
        exiftool_bin=str(fake_tool),
    )
    assert backend == "exiftool"
    assert "XMP:Title" in fields
    assert "XMP:Subject" in fields

    recorded = json.loads(log_file.read_text(encoding="utf-8"))
    assert "-overwrite_original" in recorded["args"]
    assert "--" in recorded["args"]
    assert recorded["args"][-1] == str(jpg)
    entry = recorded["json"][0]
    assert entry["SourceFile"] == str(jpg)
    assert entry["ImageDescription"] == res.description
    assert entry["UserComment"] == res.description
    assert entry["XMP:Title"] == "Autumn Leaves"
    assert entry["XMP:Subject"] == ["autumn", "leaves"]


# --- Output formatters & sidecars ---


def test_output_formats_and_xmp_sidecar(tmp_path):
    r1 = ImageDescriptionResult(
        file="a.jpg",
        title="Pier & Lake",
        description="A pier by a calm lake,\nwith <golden> light.",
        keywords=["pier", "lake"],
        model="Qwen/Qwen3.5-4B",
        exif_written=True,
    )
    r2 = ImageDescriptionResult(
        file="b.jpg",
        title="Forest",
        description="Pine trees\tin mist.",
        keywords=["forest"],
        model="Qwen/Qwen3.5-4B",
    )

    # Single-image plain text has no header clutter (bash $(...) friendly)
    assert (
        format_results([r1], "text") == "A pier by a calm lake,\nwith <golden> light.\n"
    )

    # Multi-image text has headers
    multi_txt = format_results([r1, r2], "text", structured=True)
    assert "=== a.jpg ===" in multi_txt
    assert "Title: Pier & Lake" in multi_txt
    assert "Keywords: pier, lake" in multi_txt

    # JSON: single object vs array
    single_json = json.loads(format_results([r1], "json", structured=True))
    assert isinstance(single_json, dict)
    assert single_json["title"] == "Pier & Lake"
    multi_json = json.loads(format_results([r1, r2], "json", structured=True))
    assert isinstance(multi_json, list) and len(multi_json) == 2

    # JSONL
    jsonl_lines = (
        format_results([r1, r2], "jsonl", structured=True).strip().splitlines()
    )
    assert len(jsonl_lines) == 2
    assert json.loads(jsonl_lines[0])["file"] == "a.jpg"

    # CSV preserves commas/newlines via RFC 4180 quoting
    csv_text = format_results([r1, r2], "csv", structured=True)
    rows = list(csv.reader(io.StringIO(csv_text)))
    assert rows[0] == [
        "file",
        "title",
        "description",
        "keywords",
        "model",
        "exif_written",
    ]
    assert rows[1][2] == r1.description
    assert rows[1][5] == "true"

    # TSV collapses tabs/newlines so awk/cut never break
    tsv_lines = format_results([r1, r2], "tsv").strip().splitlines()
    assert len(tsv_lines) == 3
    assert tsv_lines[2].count("\t") == 3
    assert "Pine trees in mist." in tsv_lines[2]

    # Markdown
    md_text = format_results([r1], "md", structured=True)
    assert "## a.jpg" in md_text
    assert "**Title:** Pier & Lake" in md_text

    # XMP is valid XML and escapes special chars
    xmp_text = format_xmp(r1)
    # Strip xpacket PIs to parse inner XML cleanly
    inner_xml = "\n".join(xmp_text.splitlines()[1:-1])
    root = ET.fromstring(inner_xml)
    assert "xmpmeta" in root.tag
    assert "Pier &amp; Lake" in xmp_text
    assert "&lt;golden&gt;" in xmp_text

    # Sidecar writing
    img = _make_jpeg(tmp_path / "photo.jpg")
    sc = write_sidecar_file(img, r1, "xmp", structured=True)
    assert sc == tmp_path / "photo.jpg.xmp"
    assert sc.read_text(encoding="utf-8") == xmp_text


# --- CLI integration tests ---


def test_cli_describe_help_and_workflows(tmp_path, monkeypatch):
    runner = CliRunner()

    help_res = runner.invoke(cli, ["describe", "--help"])
    assert help_res.exit_code == 0
    assert "--write-exif" in help_res.stdout
    assert "--format" in help_res.stdout

    img1 = _make_jpeg(tmp_path / "one.jpg")
    img2 = _make_jpeg(tmp_path / "two.jpg")

    calls: list[str] = []

    def fake_describe(image_path, **kwargs):
        calls.append(Path(image_path).name)
        return ImageDescriptionResult(
            file=str(image_path),
            title=f"Title for {Path(image_path).stem}",
            description=f"Description of {Path(image_path).name}",
            keywords=["demo", Path(image_path).stem],
            model="Qwen/Qwen3.5-4B",
        )

    monkeypatch.setattr("rkllm.describe.describe_image", fake_describe)

    # 1. Single image default text output (clean for bash substitution)
    res1 = runner.invoke(cli, ["describe", str(img1)])
    assert res1.exit_code == 0, res1.output
    assert res1.stdout == "Description of one.jpg\n"

    # 2. Write EXIF + JSONL output + sidecar
    calls.clear()
    res2 = runner.invoke(
        cli,
        [
            "describe",
            str(img1),
            str(img2),
            "--structured",
            "--format",
            "jsonl",
            "--write-exif",
            "--exif-backend",
            "builtin",
            "--sidecar",
        ],
    )
    assert res2.exit_code == 0, res2.output
    lines = res2.stdout.strip().splitlines()
    assert len(lines) == 2
    rec1 = json.loads(lines[0])
    assert rec1["exif_written"] is True
    assert rec1["exif_backend"] == "builtin"
    assert (tmp_path / "one.jpg.jsonl").is_file()
    assert read_existing_exif_description(img1) == "Description of one.jpg"
    assert read_existing_exif_description(img2) == "Description of two.jpg"

    # 3. --skip-existing-exif skips already-described images without API calls
    img3 = _make_jpeg(tmp_path / "three.jpg")
    calls.clear()
    out_csv = tmp_path / "catalog.csv"
    res3 = runner.invoke(
        cli,
        [
            "describe",
            "-",
            "--skip-existing-exif",
            "--format",
            "csv",
            "-o",
            str(out_csv),
            "--quiet",
        ],
        input=f"{img1}\n{img3}\n",
    )
    assert res3.exit_code == 0, res3.output
    assert res3.stdout == ""
    assert calls == ["three.jpg"]
    csv_rows = list(csv.reader(out_csv.read_text(encoding="utf-8").splitlines()))
    assert len(csv_rows) == 3
    assert csv_rows[1][1] == "Description of one.jpg"
    assert csv_rows[2][1] == "Description of three.jpg"

    # 4. --continue-on-error continues past failures and exits 1
    calls.clear()

    def failing_describe(image_path, **kwargs):
        if Path(image_path).name == "bad.jpg":
            raise DescribeError("boom")
        return fake_describe(image_path, **kwargs)

    monkeypatch.setattr("rkllm.describe.describe_image", failing_describe)
    res4 = runner.invoke(
        cli,
        [
            "describe",
            str(tmp_path / "bad.jpg"),
            str(img3),
            "--format",
            "jsonl",
            "--continue-on-error",
        ],
    )
    assert res4.exit_code == 1
    assert "boom" in res4.output
    out_lines = [
        json.loads(line)
        for line in res4.stdout.strip().splitlines()
        if line.lstrip().startswith("{")
    ]
    assert len(out_lines) == 2
    assert out_lines[0]["error"] == "boom"
    assert out_lines[1]["description"] == "Description of three.jpg"


def test_check_image_metadata_support_and_embed_bytes(tmp_path):
    from PIL import Image
    from rkllm.describe import check_image_metadata_support
    from rkllm.describe import embed_image_metadata_bytes

    # Builtin backend: JPEG, PNG, WebP writable; HEIC/TIFF require exiftool; BMP/DNG/CR2/SVG unsupported
    assert check_image_metadata_support("jpeg", backend="builtin").supported is True
    assert check_image_metadata_support("png", backend="builtin").supported is True
    assert check_image_metadata_support("webp", backend="builtin").supported is True

    heic_builtin = check_image_metadata_support("heic", backend="builtin")
    assert heic_builtin.supported is False
    assert heic_builtin.reason == "exiftool_required"

    bmp_builtin = check_image_metadata_support("bmp", backend="builtin")
    assert bmp_builtin.supported is False
    assert bmp_builtin.reason == "format_unsupported"

    # All camera RAWs (including DNG) stay XMP-sidecar-only even with exiftool
    dng_exiftool = check_image_metadata_support(
        "dng", backend="exiftool", exiftool_bin="/usr/bin/exiftool"
    )
    assert dng_exiftool.supported is False
    assert dng_exiftool.reason == "format_unsupported"
    cr2_exiftool = check_image_metadata_support(
        "cr2", backend="exiftool", exiftool_bin="/usr/bin/exiftool"
    )
    assert cr2_exiftool.supported is False
    assert cr2_exiftool.reason == "format_unsupported"

    # ExifTool backend enables TIFF/HEIC/HEIF/AVIF/JXL/GIF/JP2
    for fmt in ("jpeg", "png", "webp", "tiff", "heic", "heif", "avif", "jxl", "gif", "jp2"):
        sup = check_image_metadata_support(
            fmt, backend="exiftool", exiftool_bin="/usr/bin/exiftool"
        )
        assert sup.supported is True, f"Expected {fmt} supported under exiftool"

    # Non-images rejected
    pdf_sup = check_image_metadata_support("pdf", detected_kind="document", backend="builtin")
    assert pdf_sup.supported is False
    assert pdf_sup.reason == "not_an_image"

    # Lossless JPEG/PNG/WebP bytes embedding preserves pixel bytes exactly
    desc_res = ImageDescriptionResult(
        file="sunset.jpg",
        title="Golden Harbor",
        description="Warm sunset glowing over calm harbor water.",
        keywords=["sunset", "harbor", "water"],
    )
    for fmt, suffix in (("JPEG", ".jpg"), ("PNG", ".png"), ("WEBP", ".webp")):
        img_path = tmp_path / f"sample{suffix}"
        src_img = Image.new("RGB", (24, 18), (64, 128, 192))
        src_img.save(img_path, format=fmt)
        orig_bytes = img_path.read_bytes()
        with Image.open(io.BytesIO(orig_bytes)) as im_before:
            pixels_before = im_before.tobytes()

        patched, used_backend, fields, mime = embed_image_metadata_bytes(
            orig_bytes,
            filename=img_path.name,
            result=desc_res,
            backend="builtin",
            structured=True,
        )
        assert used_backend == "builtin"
        assert "ImageDescription" in fields
        assert "UserComment" in fields
        assert mime.startswith("image/")
        out_path = tmp_path / f"patched{suffix}"
        out_path.write_bytes(patched)
        assert read_existing_exif_description(out_path) == desc_res.description
        with Image.open(io.BytesIO(patched)) as im_after:
            assert im_after.tobytes() == pixels_before

    # BMP raises DescribeError with status_code 415
    bmp_path = tmp_path / "sample.bmp"
    Image.new("RGB", (12, 12), (10, 20, 30)).save(bmp_path, format="BMP")
    with pytest.raises(DescribeError) as exc_info:
        embed_image_metadata_bytes(
            bmp_path.read_bytes(),
            filename="sample.bmp",
            result=desc_res,
            backend="builtin",
        )
    assert exc_info.value.status_code == 415
