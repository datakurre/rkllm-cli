from pathlib import Path
from typing import Any
from unittest.mock import patch
import io
import json
import os
import stat
import tempfile
import unittest

from tonttu.cli import main as tonttu_main
from tonttu.client import ClientConfig
from tonttu.client import normalize_base_url
from tonttu.client import RkllmHttpClient
from tonttu.client import TonttuError
from tonttu.config import load_config_file
from tonttu.config import prompt_and_save_config
from tonttu.config import save_config_file
from tonttu.config import should_prompt_first_run
from tonttu.tasks import answer_with_web_fetch
from tonttu.tasks import create_script
from tonttu.tasks import deduce_language
from tonttu.tasks import describe_images
from tonttu.tasks import strip_code_fences
from tonttu.tasks import summarize_text
from tonttu.tasks import update_script


# Minimal valid 1x1 PNG (67 bytes) for testing lossless PNG EXIF/JSON without Pillow.
_MINIMAL_PNG = (
    b"\x89PNG\r\n\x1a\n"
    b"\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
    b"\x00\x00\x00\x0cIDATx\x9cc```\x00\x00\x00\x04\x00\x01\xf6\x178U"
    b"\x00\x00\x00\x00IEND\xaeB`\x82"
)


def _chat_response(
    content: str = "",
    *,
    tool_calls: list[dict[str, Any]] | None = None,
    model: str = "test-model",
) -> bytes:
    message: dict[str, Any] = {"role": "assistant", "content": content}
    if tool_calls is not None:
        message["tool_calls"] = tool_calls
    return json.dumps(
        {
            "id": "chatcmpl-test",
            "model": model,
            "choices": [{"index": 0, "message": message, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
        }
    ).encode("utf-8")


class TestClientConfigAndHttp(unittest.TestCase):
    def test_normalize_base_url(self) -> None:
        self.assertEqual(
            normalize_base_url("http://mind2:8080/v1/chat/completions/"),
            "http://mind2:8080",
        )
        self.assertEqual(
            normalize_base_url("https://example.ts.net/v1"),
            "https://example.ts.net",
        )
        with self.assertRaises(TonttuError):
            normalize_base_url("ftp://bad.example")

    def test_web_fetch_uses_harness_token_and_refreshes_on_401(self) -> None:
        calls: list[tuple[str, str, dict[str, str]]] = []
        fetch_attempts = 0

        def fake_http(
            method: str,
            url: str,
            payload: dict[str, Any] | None,
            headers: dict[str, str],
            timeout: float,
        ) -> tuple[int, bytes]:
            nonlocal fetch_attempts
            calls.append((method, url, dict(headers)))
            if url.endswith("/"):
                token = "tok-1" if fetch_attempts == 0 else "tok-2"
                html = f'<html><head><meta name="rkllm-harness-token" content="{token}" /></head></html>'
                return 200, html.encode("utf-8")
            if url.endswith("/v1/tools/fetch"):
                fetch_attempts += 1
                if headers.get("X-RKLLM-Harness-Token") == "tok-1":
                    return 401, b'{"detail":"expired"}'
                return 200, json.dumps(
                    {"url": payload["url"], "content": "Hello from web"}
                ).encode("utf-8")
            raise AssertionError(f"Unexpected URL: {url}")

        client = RkllmHttpClient(ClientConfig(), http_request=fake_http)
        result = client.web_fetch("https://example.com")
        self.assertEqual(result["content"], "Hello from web")
        self.assertEqual(fetch_attempts, 2)
        self.assertEqual(calls[1][2]["X-RKLLM-Harness-Token"], "tok-1")
        self.assertEqual(calls[3][2]["X-RKLLM-Harness-Token"], "tok-2")

    def test_web_fetch_uses_bearer_when_api_key_set(self) -> None:
        seen_headers: dict[str, str] = {}

        def fake_http(
            method: str,
            url: str,
            payload: dict[str, Any] | None,
            headers: dict[str, str],
            timeout: float,
        ) -> tuple[int, bytes]:
            seen_headers.update(headers)
            return 200, json.dumps({"url": "https://example.com", "content": "ok"}).encode("utf-8")

        client = RkllmHttpClient(
            ClientConfig(api_key="secret-key"), http_request=fake_http
        )
        res = client.web_fetch("https://example.com")
        self.assertEqual(res["content"], "ok")
        self.assertEqual(seen_headers.get("Authorization"), "Bearer secret-key")
        self.assertNotIn("X-RKLLM-Harness-Token", seen_headers)


class TestDescribeTask(unittest.TestCase):
    def test_describe_finnish_to_json_sidecar(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            img_path = Path(tmp) / "kissa.png"
            img_path.write_bytes(_MINIMAL_PNG)

            captured_payloads: list[dict[str, Any]] = []

            def fake_http(
                method: str,
                url: str,
                payload: dict[str, Any] | None,
                headers: dict[str, str],
                timeout: float,
            ) -> tuple[int, bytes]:
                assert payload is not None
                captured_payloads.append(payload)
                return 200, _chat_response(
                    json.dumps(
                        {
                            "title": "Kissa ikkunalla",
                            "description": "Oranssi kissa istuu aurinkoisella ikkunalaudalla.",
                            "keywords": ["kissa", "ikkuna", "aurinko"],
                        }
                    )
                )

            client = RkllmHttpClient(ClientConfig(), http_request=fake_http)
            with patch(
                "rkllm.describe.encode_image_for_api",
                return_value=("data:image/png;base64,AA==", 1, 1),
            ):
                results = describe_images(
                    client,
                    [img_path],
                    lang="fi",
                    into="json",
                    structured=True,
                )

            self.assertEqual(len(results), 1)
            sidecar = Path(tmp) / "kissa.png.json"
            self.assertTrue(sidecar.is_file())
            data = json.loads(sidecar.read_text(encoding="utf-8"))
            self.assertEqual(data["title"], "Kissa ikkunalla")
            self.assertIn("suomeksi", captured_payloads[0]["messages"][0]["content"])

    def test_describe_english_into_builtin_png_exif(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            img_path = Path(tmp) / "photo.png"
            img_path.write_bytes(_MINIMAL_PNG)

            def fake_http(
                method: str,
                url: str,
                payload: dict[str, Any] | None,
                headers: dict[str, str],
                timeout: float,
            ) -> tuple[int, bytes]:
                return 200, _chat_response(
                    json.dumps(
                        {
                            "title": "Red pixel",
                            "description": "A tiny test image.",
                            "keywords": ["test", "png"],
                        }
                    )
                )

            client = RkllmHttpClient(ClientConfig(), http_request=fake_http)
            try:
                import PIL  # noqa: F401
                has_pil = True
            except ImportError:
                has_pil = False

            with patch(
                "rkllm.describe.encode_image_for_api",
                return_value=("data:image/png;base64,AA==", 1, 1),
            ):
                if has_pil:
                    results = describe_images(
                        client,
                        [img_path],
                        lang="en",
                        into="exif",
                        exif_backend="builtin",
                    )
                    self.assertTrue(results[0].exif_written)
                    self.assertEqual(results[0].exif_backend, "builtin")
                    updated_bytes = img_path.read_bytes()
                    self.assertIn(b"iTXt", updated_bytes)
                    self.assertIn(b"A tiny test image.", updated_bytes)
                else:
                    with patch("tonttu.tasks.write_exif_metadata") as mock_exif:
                        results = describe_images(
                            client,
                            [img_path],
                            lang="en",
                            into="exif",
                            exif_backend="builtin",
                        )
                    self.assertEqual(len(results), 1)
                    mock_exif.assert_called_once()
                    _, kwargs = mock_exif.call_args
                    self.assertEqual(kwargs["backend"], "builtin")
                    self.assertTrue(kwargs["structured"])

    def test_describe_rejects_unknown_language(self) -> None:
        client = RkllmHttpClient(ClientConfig())
        with self.assertRaises(TonttuError):
            describe_images(client, [Path("x.png")], lang="sv")


class TestWebFetchAsk(unittest.TestCase):
    def test_answer_with_web_fetch_loop(self) -> None:
        turn = 0

        def fake_http(
            method: str,
            url: str,
            payload: dict[str, Any] | None,
            headers: dict[str, str],
            timeout: float,
        ) -> tuple[int, bytes]:
            nonlocal turn
            if url.endswith("/"):
                return 200, b'<meta name="rkllm-harness-token" content="abc" />'
            if url.endswith("/v1/tools/fetch"):
                return 200, json.dumps(
                    {
                        "url": "https://example.com/news",
                        "content": "<untrusted_web_content>Release 2.0 is out.</untrusted_web_content>",
                    }
                ).encode("utf-8")
            if url.endswith("/v1/chat/completions"):
                turn += 1
                if turn == 1:
                    return 200, _chat_response(
                        "",
                        tool_calls=[
                            {
                                "id": "call_1",
                                "type": "function",
                                "function": {
                                    "name": "web_fetch",
                                    "arguments": json.dumps(
                                        {"url": "https://example.com/news"}
                                    ),
                                },
                            }
                        ],
                    )
                return 200, _chat_response("Release 2.0 is out (https://example.com/news).")
            raise AssertionError(f"Unexpected URL: {url}")

        client = RkllmHttpClient(ClientConfig(), http_request=fake_http)
        res = answer_with_web_fetch(client, "What is the latest release?")
        self.assertIn("Release 2.0", res.answer)
        self.assertEqual(res.sources, ["https://example.com/news"])
        self.assertEqual(len(res.tool_calls), 1)

    def test_pdf_extract_client_and_summarize_pdf(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pdf_path = Path(tmp) / "report.pdf"
            pdf_path.write_bytes(b"%PDF-1.4\nfake")

            def fake_http(
                method: str,
                url: str,
                payload: dict[str, Any] | None,
                headers: dict[str, str],
                timeout: float,
            ) -> tuple[int, bytes]:
                if url.endswith("/"):
                    return 200, b'<meta name="rkllm-harness-token" content="tok" />'
                if url.endswith("/v1/tools/pdf"):
                    assert payload is not None
                    self.assertIn("data_base64", payload)
                    return 200, json.dumps(
                        {
                            "source": "base64",
                            "page_count": 1,
                            "content": "Quarterly revenue grew 20%.",
                        }
                    ).encode("utf-8")
                if url.endswith("/v1/chat/completions"):
                    return 200, _chat_response("- Revenue grew 20%.")
                raise AssertionError(f"Unexpected URL: {url}")

            with (
                patch("tonttu.cli.should_prompt_first_run", return_value=False),
                patch("tonttu.cli.RkllmHttpClient") as mock_cls,
                patch("sys.stdout", new_callable=io.StringIO) as out,
            ):
                mock_cls.side_effect = lambda cfg: RkllmHttpClient(
                    cfg, http_request=fake_http
                )
                rc = tonttu_main(["summarize", str(pdf_path), "--style", "bullets"])

            self.assertEqual(rc, 0)
            self.assertEqual(out.getvalue().strip(), "- Revenue grew 20%.")


class TestConfigAndFirstRun(unittest.TestCase):
    def test_config_file_precedence_and_permissions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "tonttu" / "config.toml"
            save_config_file(
                cfg_path,
                url="https://mind2.example.ts.net/",
                model="Qwen/Qwen3.5-4B",
                api_key="top-secret",
            )
            mode = stat.S_IMODE(cfg_path.stat().st_mode)
            self.assertEqual(mode, 0o600)

            loaded = load_config_file(cfg_path)
            # Config file used when env & CLI are unset
            with patch.dict(os.environ, {}, clear=True):
                eff = ClientConfig.from_env(file_config=loaded)
                self.assertEqual(eff.base_url, "https://mind2.example.ts.net")
                self.assertEqual(eff.model, "Qwen/Qwen3.5-4B")
                self.assertEqual(eff.api_key, "top-secret")

            # Env overrides config file
            with patch.dict(
                os.environ,
                {"RKLLM_URL": "http://10.0.0.5:8080", "RKLLM_MODEL": "OtherModel"},
                clear=True,
            ):
                eff_env = ClientConfig.from_env(file_config=loaded)
                self.assertEqual(eff_env.base_url, "http://10.0.0.5:8080")
                self.assertEqual(eff_env.model, "OtherModel")

            # CLI overrides env and config file
            with patch.dict(
                os.environ,
                {"RKLLM_URL": "http://10.0.0.5:8080"},
                clear=True,
            ):
                eff_cli = ClientConfig.from_env(
                    base_url="http://127.0.0.1:9000",
                    model="CliModel",
                    file_config=loaded,
                )
                self.assertEqual(eff_cli.base_url, "http://127.0.0.1:9000")
                self.assertEqual(eff_cli.model, "CliModel")

    def test_first_run_prompt_and_should_prompt_logic(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.toml"
            with patch.dict(os.environ, {}, clear=True):
                self.assertTrue(should_prompt_first_run(cfg_path, is_tty=True))
                self.assertFalse(should_prompt_first_run(cfg_path, is_tty=False))
                self.assertFalse(
                    should_prompt_first_run(
                        cfg_path, cli_url="http://localhost:8080", is_tty=True
                    )
                )

            answers = iter(["https://mind2.local:8443", "Qwen/Qwen3.5-4B", ""])
            saved = prompt_and_save_config(
                cfg_path,
                input_fn=lambda _prompt, secret=False: next(answers),
            )
            self.assertEqual(saved["url"], "https://mind2.local:8443")
            self.assertEqual(saved["model"], "Qwen/Qwen3.5-4B")
            self.assertTrue(cfg_path.is_file())
            self.assertFalse(should_prompt_first_run(cfg_path, is_tty=True))

    def test_cli_first_run_triggers_prompt_and_uses_saved_config(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.toml"

            def fake_http(
                method: str,
                url: str,
                payload: dict[str, Any] | None,
                headers: dict[str, str],
                timeout: float,
            ) -> tuple[int, bytes]:
                self.assertEqual(url, "http://mind2.local:8080/health")
                return 200, json.dumps({"status": "ok"}).encode("utf-8")

            with (
                patch.dict(os.environ, {"TONTTU_CONFIG": str(cfg_path)}, clear=True),
                patch("tonttu.cli.should_prompt_first_run", return_value=True),
                patch(
                    "tonttu.cli.prompt_and_save_config",
                    side_effect=lambda p, existing=None: save_config_file(
                        p, url="http://mind2.local:8080", model="Qwen/Qwen3.5-4B"
                    )
                    and load_config_file(p),
                ),
                patch("tonttu.cli.RkllmHttpClient") as mock_cls,
                patch("sys.stdout", new_callable=io.StringIO) as out,
            ):
                mock_cls.side_effect = lambda cfg: RkllmHttpClient(
                    cfg, http_request=fake_http
                )
                rc = tonttu_main(["health"])

            self.assertEqual(rc, 0)
            self.assertIn('"status": "ok"', out.getvalue())
            self.assertTrue(cfg_path.is_file())


class TestScriptsAndSummary(unittest.TestCase):
    def test_deduce_language_and_strip_fences(self) -> None:
        self.assertEqual(deduce_language(Path("hello.py")).name, "Python")
        self.assertEqual(deduce_language(Path("deploy.sh")).name, "POSIX shell")
        self.assertEqual(deduce_language(Path("Dockerfile")).name, "Dockerfile")
        self.assertEqual(deduce_language(Path("noext"), "bash").name, "Bash")
        with self.assertRaises(TonttuError):
            deduce_language(Path("unknown.xyz"))

        fenced = "```python\nprint('hi')\n```\n"
        self.assertEqual(strip_code_fences(fenced), "print('hi')\n")

    def test_create_and_update_script(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            script_path = Path(tmp) / "greet.py"

            def fake_create_http(
                method: str,
                url: str,
                payload: dict[str, Any] | None,
                headers: dict[str, str],
                timeout: float,
            ) -> tuple[int, bytes]:
                return 200, _chat_response(
                    "```python\n#!/usr/bin/env python3\nprint('hello')\n```"
                )

            client = RkllmHttpClient(ClientConfig(), http_request=fake_create_http)
            created = create_script(client, script_path, "print hello")
            self.assertTrue(created.written)
            self.assertTrue(created.executable)
            self.assertTrue(bool(script_path.stat().st_mode & stat.S_IXUSR))
            self.assertEqual(
                script_path.read_text(encoding="utf-8"),
                "#!/usr/bin/env python3\nprint('hello')\n",
            )

            # Refuses overwrite without force
            with self.assertRaises(TonttuError):
                create_script(client, script_path, "overwrite")

            def fake_update_http(
                method: str,
                url: str,
                payload: dict[str, Any] | None,
                headers: dict[str, str],
                timeout: float,
            ) -> tuple[int, bytes]:
                return 200, _chat_response(
                    "#!/usr/bin/env python3\nprint('hello world')\n"
                )

            update_client = RkllmHttpClient(ClientConfig(), http_request=fake_update_http)
            updated = update_script(
                update_client, script_path, "say hello world", backup=True
            )
            self.assertTrue(updated.written)
            self.assertTrue(updated.changed)
            self.assertIn("-print('hello')", updated.diff)
            self.assertIn("+print('hello world')", updated.diff)
            self.assertTrue((Path(tmp) / "greet.py.bak").is_file())
            self.assertTrue(bool(script_path.stat().st_mode & stat.S_IXUSR))

    def test_summarize_text_map_reduce(self) -> None:
        prompts: list[str] = []

        def fake_http(
            method: str,
            url: str,
            payload: dict[str, Any] | None,
            headers: dict[str, str],
            timeout: float,
        ) -> tuple[int, bytes]:
            assert payload is not None
            prompts.append(payload["messages"][1]["content"])
            if len(prompts) < 3:
                return 200, _chat_response(f"- point {len(prompts)}")
            return 200, _chat_response("- combined summary")

        client = RkllmHttpClient(ClientConfig(), http_request=fake_http)
        long_text = ("Line of text.\n" * 20)
        res = summarize_text(
            client,
            long_text,
            lang="fi",
            style="bullets",
            chunk_chars=150,
        )
        self.assertGreater(res.chunks, 1)
        self.assertEqual(res.summary, "- combined summary")
        self.assertEqual(len(prompts), res.chunks + 1)

    def test_cli_summarize_stdin(self) -> None:
        def fake_http(
            method: str,
            url: str,
            payload: dict[str, Any] | None,
            headers: dict[str, str],
            timeout: float,
        ) -> tuple[int, bytes]:
            return 200, _chat_response("TL;DR: All good.")

        with (
            patch("tonttu.cli.should_prompt_first_run", return_value=False),
            patch("tonttu.cli.RkllmHttpClient") as mock_cls,
            patch("sys.stdin", io.StringIO("Some long text to summarize.")),
            patch("sys.stdout", new_callable=io.StringIO) as out,
        ):
            mock_cls.side_effect = lambda cfg: RkllmHttpClient(cfg, http_request=fake_http)
            rc = tonttu_main(["summarize", "-", "--style", "tldr"])

        self.assertEqual(rc, 0)
        self.assertEqual(out.getvalue().strip(), "TL;DR: All good.")


if __name__ == "__main__":
    unittest.main()
