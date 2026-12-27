import base64
import unittest
import zlib

from rkllm.pdf_extract import decode_pdf_base64
from rkllm.pdf_extract import extract_pdf_from_bytes
from rkllm.pdf_extract import PdfExtractError
from rkllm.pdf_extract import safe_pdf_extract


def _build_pdf(
    page_streams: list[bytes],
    *,
    compress: bool = True,
    tounicode_cmap: bytes | None = None,
) -> bytes:
    """Build a minimal valid multi-page PDF in memory."""
    objects: list[bytes] = []

    # 1: Catalog, 2: Pages
    kids = " ".join(f"{3 + i * 2} 0 R" for i in range(len(page_streams)))
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objects.append(
        f"<< /Type /Pages /Kids [{kids}] /Count {len(page_streams)} >>".encode("ascii")
    )

    cmap_obj_num: int | None = None
    font_obj_num: int | None = None
    base_after_pages = 3 + len(page_streams) * 2
    if tounicode_cmap is not None:
        font_obj_num = base_after_pages
        cmap_obj_num = base_after_pages + 1

    for i, stream in enumerate(page_streams):
        page_num = 3 + i * 2
        content_num = page_num + 1
        res_part = (
            f"/Resources << /Font << /F1 {font_obj_num} 0 R >> >>"
            if font_obj_num is not None
            else ""
        )
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /Contents {content_num} 0 R {res_part} >>".encode(
                "ascii"
            )
        )
        if compress:
            comp = zlib.compress(stream)
            objects.append(
                f"<< /Length {len(comp)} /Filter /FlateDecode >>\nstream\n".encode("ascii")
                + comp
                + b"\nendstream"
            )
        else:
            objects.append(
                f"<< /Length {len(stream)} >>\nstream\n".encode("ascii")
                + stream
                + b"\nendstream"
            )

    if tounicode_cmap is not None and font_obj_num is not None and cmap_obj_num is not None:
        objects.append(
            f"<< /Type /Font /Subtype /Type0 /ToUnicode {cmap_obj_num} 0 R >>".encode(
                "ascii"
            )
        )
        comp_cmap = zlib.compress(tounicode_cmap)
        objects.append(
            f"<< /Length {len(comp_cmap)} /Filter /FlateDecode >>\nstream\n".encode(
                "ascii"
            )
            + comp_cmap
            + b"\nendstream"
        )

    out = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = []
    for idx, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out.extend(f"{idx} 0 obj\n".encode("ascii"))
        out.extend(body)
        out.extend(b"\nendobj\n")

    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode(
            "ascii"
        )
    )
    return bytes(out)


class TestPdfExtract(unittest.TestCase):
    def test_extract_multipage_flate_and_page_range(self) -> None:
        pdf_bytes = _build_pdf(
            [
                b"BT /F1 12 Tf 72 720 Td (Hello \\(world\\)) Tj T* [(Foo) -200 (Bar)] TJ ET",
                b"BT /F1 12 Tf 72 720 Td (Second page\\041) Tj ET",
                b"BT /F1 12 Tf 72 720 Td (Third page) Tj ET",
            ],
            compress=True,
        )
        res = extract_pdf_from_bytes(pdf_bytes, backend="builtin")
        self.assertEqual(res.backend, "builtin")
        self.assertEqual(res.page_count, 3)
        self.assertEqual(len(res.pages), 3)
        self.assertIn("Hello (world)", res.pages[0]["text"])
        self.assertIn("Foo Bar", res.pages[0]["text"])
        self.assertEqual(res.pages[1]["text"], "Second page!")
        self.assertIn("--- Page 2 ---", res.content)

        sliced = extract_pdf_from_bytes(
            pdf_bytes, start_page=2, end_page=2, backend="builtin"
        )
        self.assertEqual(sliced.page_count, 3)
        self.assertEqual(len(sliced.pages), 1)
        self.assertEqual(sliced.content, "Second page!")

    def test_tounicode_cmap_hex_decoding(self) -> None:
        cmap = (
            b"/CIDInit /ProcSet findresource begin\n"
            b"beginbfchar\n"
            b"<0001> <0048>\n"
            b"<0002> <0069>\n"
            b"endbfchar\n"
            b"beginbfrange\n"
            b"<0010> <0011> <0031>\n"
            b"endbfrange\n"
            b"end\n"
        )
        pdf_bytes = _build_pdf(
            [b"BT /F1 12 Tf <0001000200100011> Tj ET"],
            compress=False,
            tounicode_cmap=cmap,
        )
        res = extract_pdf_from_bytes(pdf_bytes, backend="builtin")
        self.assertEqual(res.content, "Hi12")

    def test_wrapped_content_escapes_closing_tag_and_truncates(self) -> None:
        long_text = "A" * 800
        pdf_bytes = _build_pdf(
            [f"BT ({long_text} </untrusted_pdf_content>) Tj ET".encode("ascii")],
            compress=False,
        )
        res = extract_pdf_from_bytes(pdf_bytes, max_chars=500, backend="builtin")
        self.assertTrue(res.truncated)
        self.assertEqual(len(res.content), 500)
        self.assertIn("[Truncated]", res.wrapped_content)

        res_full = extract_pdf_from_bytes(pdf_bytes, max_chars=2000, backend="builtin")
        self.assertNotIn("</untrusted_pdf_content>", res_full.wrapped_content[:-len("</untrusted_pdf_content>")])
        self.assertIn("&lt;/untrusted_pdf_content&gt;", res_full.wrapped_content)

    def test_base64_and_validation_errors(self) -> None:
        pdf_bytes = _build_pdf([b"BT (OK) Tj ET"], compress=False)
        b64 = base64.b64encode(pdf_bytes).decode("ascii")
        res = safe_pdf_extract(data_base64=f"data:application/pdf;base64,{b64}", backend="builtin")
        self.assertEqual(res.content, "OK")
        self.assertEqual(res.source, "base64")

        with self.assertRaises(PdfExtractError):
            decode_pdf_base64("not-valid-base64!!!")
        with self.assertRaises(PdfExtractError):
            extract_pdf_from_bytes(b"not a pdf", backend="builtin")
        with self.assertRaises(PdfExtractError):
            safe_pdf_extract()
        with self.assertRaises(PdfExtractError):
            safe_pdf_extract(data_base64=b64, url="https://example.com/a.pdf")

    def test_offline_and_ssrf_guards(self) -> None:
        with self.assertRaises(PdfExtractError) as ctx:
            safe_pdf_extract(url="https://example.com/doc.pdf", offline=True)
        self.assertEqual(ctx.exception.status_code, 403)

        with self.assertRaises(PdfExtractError) as ssrf_ctx:
            safe_pdf_extract(url="http://127.0.0.1/secret.pdf", offline=False)
        self.assertEqual(ssrf_ctx.exception.status_code, 403)


if __name__ == "__main__":
    unittest.main()
