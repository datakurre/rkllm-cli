from pathlib import Path
from rkllm.describe import DescribeError
from rkllm.describe import format_results
from tonttu import __version__
from tonttu.client import ClientConfig
from tonttu.client import RkllmHttpClient
from tonttu.client import TonttuError
from tonttu.config import default_config_path
from tonttu.config import load_config_file
from tonttu.config import prompt_and_save_config
from tonttu.config import should_prompt_first_run
from tonttu.tasks import answer_with_web_fetch
from tonttu.tasks import create_script
from tonttu.tasks import describe_images
from tonttu.tasks import extract_pdf
from tonttu.tasks import summarize_text
from tonttu.tasks import SUPPORTED_SUMMARY_STYLES
from tonttu.tasks import update_script
from typing import Sequence
import argparse
import json
import sys


def _add_common_options(parser: argparse.ArgumentParser, *, suppress_defaults: bool) -> None:
    default_none = argparse.SUPPRESS if suppress_defaults else None
    parser.add_argument(
        "-c",
        "--config",
        type=Path,
        default=default_none,
        help="Config file path (default: ~/.config/tonttu/config.toml or TONTTU_CONFIG).",
    )
    parser.add_argument(
        "-u",
        "--url",
        default=default_none,
        help="RKLLM server URL (or RKLLM_URL env var, default: http://127.0.0.1:8080).",
    )
    parser.add_argument(
        "-k",
        "--api-key",
        default=default_none,
        help="Optional Bearer API key (or RKLLM_API_KEY env var).",
    )
    parser.add_argument(
        "-m",
        "--model",
        default=default_none,
        help="Optional model ID to request from the server (or RKLLM_MODEL env var).",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=default_none,
        help="HTTP request timeout in seconds (default: 300).",
    )
    parser.add_argument(
        "--temperature",
        type=float,
        default=default_none,
        help="Sampling temperature override.",
    )
    parser.add_argument(
        "--max-tokens",
        type=int,
        default=default_none,
        help="Maximum tokens to generate.",
    )
    parser.add_argument(
        "--thinking",
        action=argparse.BooleanOptionalAction,
        default=default_none,
        help="Enable or disable model thinking mode.",
    )


def build_parser() -> argparse.ArgumentParser:
    common_sub = argparse.ArgumentParser(add_help=False)
    _add_common_options(common_sub, suppress_defaults=True)

    parser = argparse.ArgumentParser(
        prog="tonttu",
        description="tonttu — helpful client CLI for rkllm serve (vision, web_fetch, scripts, summaries).",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    _add_common_options(parser, suppress_defaults=False)

    sub = parser.add_subparsers(dest="command", required=True)

    # 1. describe
    p_desc = sub.add_parser(
        "describe",
        parents=[common_sub],
        help="Describe image(s) in English or Finnish into EXIF or <filename>.json.",
    )
    p_desc.add_argument("images", nargs="+", type=Path, help="Image file path(s).")
    p_desc.add_argument(
        "-l",
        "--lang",
        default="en",
        help="Output language: 'en' (English, default) or 'fi' (Finnish).",
    )
    p_desc.add_argument(
        "--into",
        choices=("exif", "json", "both", "stdout"),
        default=None,
        help="Where to write descriptions: exif, json (<file>.json), both, or stdout.",
    )
    p_desc.add_argument(
        "--exif",
        action="store_true",
        help="Write description metadata into image EXIF tags.",
    )
    p_desc.add_argument(
        "--json",
        action="store_true",
        help="Write description sidecar to <filename>.json.",
    )
    p_desc.add_argument(
        "-o",
        "--output",
        type=Path,
        default=None,
        help="Explicit JSON output path (single image only; implies --json).",
    )
    p_desc.add_argument(
        "--plain",
        action="store_true",
        help="Request plain description text instead of structured title/description/keywords.",
    )
    p_desc.add_argument(
        "--prompt",
        default=None,
        help="Custom prompt override.",
    )
    p_desc.add_argument(
        "--max-size",
        type=int,
        default=896,
        help="Max image dimension sent to vision encoder (default: 896).",
    )
    p_desc.add_argument(
        "--exif-backend",
        choices=("auto", "exiftool", "builtin"),
        default="auto",
        help="EXIF writer backend (default: auto).",
    )
    p_desc.add_argument(
        "--backup",
        action="store_true",
        help="Keep .bak backup before modifying EXIF.",
    )

    # 2. ask
    p_ask = sub.add_parser(
        "ask",
        parents=[common_sub],
        help="Answer a question using the server's web_fetch tool.",
    )
    p_ask.add_argument("question", nargs="+", help="Question to ask.")
    p_ask.add_argument(
        "--max-rounds",
        type=int,
        default=5,
        help="Maximum tool-call rounds (default: 5).",
    )
    p_ask.add_argument(
        "--max-chars",
        type=int,
        default=None,
        help="Maximum characters per web_fetch response.",
    )
    p_ask.add_argument(
        "--confirm",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Prompt before executing each web_fetch/pdf_extract URL (default: on in interactive TTYs).",
    )
    p_ask.add_argument(
        "-y",
        "--yes",
        action="store_true",
        help="Do not prompt before executing web_fetch/pdf_extract URLs (alias for --no-confirm).",
    )
    p_ask.add_argument(
        "--json",
        action="store_true",
        help="Output JSON with answer, sources, and tool_calls.",
    )
    p_ask.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Log tool calls and sources to stderr.",
    )

    # 3. create
    p_create = sub.add_parser(
        "create",
        parents=[common_sub],
        help="Create a new script, deducing language from its file extension.",
    )
    p_create.add_argument("file", type=Path, help="Target script file path.")
    p_create.add_argument("prompt", nargs="+", help="What the script should do.")
    p_create.add_argument(
        "-l",
        "--lang",
        default=None,
        help="Override language deduction (e.g. python, bash, js).",
    )
    p_create.add_argument(
        "-f",
        "--force",
        action="store_true",
        help="Overwrite target file if it already exists.",
    )
    p_create.add_argument(
        "--no-chmod",
        action="store_true",
        help="Do not mark created script executable.",
    )
    p_create.add_argument(
        "--dry-run",
        action="store_true",
        help="Print generated code to stdout without writing to disk.",
    )

    # 4. update
    p_update = sub.add_parser(
        "update",
        parents=[common_sub],
        help="Update an existing script or file according to an instruction.",
    )
    p_update.add_argument("file", type=Path, help="Existing script/file path.")
    p_update.add_argument("instruction", nargs="+", help="Requested change.")
    p_update.add_argument(
        "-l",
        "--lang",
        default=None,
        help="Override language deduction.",
    )
    p_update.add_argument(
        "--dry-run",
        action="store_true",
        help="Show unified diff without modifying the file.",
    )
    p_update.add_argument(
        "--diff",
        action="store_true",
        help="Print unified diff after updating.",
    )
    p_update.add_argument(
        "--backup",
        action="store_true",
        help="Save a <file>.bak copy before overwriting.",
    )

    # 5. summarize
    p_sum = sub.add_parser(
        "summarize",
        parents=[common_sub],
        help="Summarize text from a file (or '-' for stdin).",
    )
    p_sum.add_argument("file", help="Input text file path, or '-' for stdin.")
    p_sum.add_argument(
        "-l",
        "--lang",
        default="en",
        help="Summary language (default: en; e.g. en, fi).",
    )
    p_sum.add_argument(
        "--style",
        choices=SUPPORTED_SUMMARY_STYLES,
        default="bullets",
        help="Summary style (default: bullets).",
    )
    p_sum.add_argument(
        "--focus",
        default=None,
        help="Optional topic/question to focus the summary on.",
    )
    p_sum.add_argument(
        "--chunk-chars",
        type=int,
        default=12000,
        help="Maximum characters per chunk for long files (default: 12000).",
    )
    p_sum.add_argument(
        "-o",
        "--output",
        type=Path,
        default=None,
        help="Write summary to file instead of stdout.",
    )

    # 6. pdf
    p_pdf = sub.add_parser(
        "pdf",
        parents=[common_sub],
        help="Extract text from a local PDF file or URL using the server.",
    )
    p_pdf.add_argument("target", help="Local PDF file path or public http(s):// PDF URL.")
    p_pdf.add_argument("--start-page", type=int, default=None, help="1-based start page.")
    p_pdf.add_argument("--end-page", type=int, default=None, help="1-based end page.")
    p_pdf.add_argument(
        "--max-chars",
        type=int,
        default=None,
        help="Maximum characters to return.",
    )
    p_pdf.add_argument(
        "--backend",
        choices=("auto", "pdftotext", "builtin"),
        default="auto",
        help="Server PDF extraction backend (default: auto).",
    )
    p_pdf.add_argument("--json", action="store_true", help="Output full JSON response.")
    p_pdf.add_argument("-o", "--output", type=Path, default=None, help="Write output to file.")

    # 7. config
    p_cfg = sub.add_parser(
        "config",
        parents=[common_sub],
        help="Show or interactively initialize tonttu configuration.",
    )
    p_cfg.add_argument(
        "--init",
        action="store_true",
        help="Interactively prompt and save configuration.",
    )
    p_cfg.add_argument(
        "--show",
        action="store_true",
        help="Print resolved configuration as JSON.",
    )

    # 8. health
    sub.add_parser(
        "health",
        parents=[common_sub],
        help="Check server /health and loaded models.",
    )

    return parser


def _resolve_describe_target(args: argparse.Namespace) -> str:
    if args.into is not None:
        return str(args.into)
    if args.exif and (args.json or args.output is not None):
        return "both"
    if args.exif:
        return "exif"
    if args.json or args.output is not None:
        return "json"
    return "stdout"


def _confirm_web_fetch(url: str) -> bool:
    sys.stderr.write(f"[tonttu] Allow web_fetch for {url}? [y/N] ")
    sys.stderr.flush()
    reply = sys.stdin.readline().strip().lower()
    return reply in ("y", "yes")


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        cfg_path = args.config if args.config is not None else default_config_path()
        file_cfg = load_config_file(cfg_path)

        if args.command == "config":
            if args.init or (not args.show and not cfg_path.exists()):
                file_cfg = prompt_and_save_config(cfg_path, existing=file_cfg)
            if args.show or not args.init:
                resolved = ClientConfig.from_env(
                    base_url=args.url,
                    api_key=args.api_key,
                    model=args.model,
                    timeout=args.timeout,
                    temperature=args.temperature,
                    max_tokens=args.max_tokens,
                    thinking=args.thinking,
                    file_config=file_cfg,
                )
                print(
                    json.dumps(
                        {
                            "config_path": str(cfg_path),
                            "exists": cfg_path.exists(),
                            "url": resolved.base_url,
                            "model": resolved.model,
                            "api_key_set": bool(resolved.api_key),
                        },
                        indent=2,
                    )
                )
            return 0

        if should_prompt_first_run(cfg_path, cli_url=args.url):
            file_cfg = prompt_and_save_config(cfg_path, existing=file_cfg)

        config = ClientConfig.from_env(
            base_url=args.url,
            api_key=args.api_key,
            model=args.model,
            timeout=args.timeout,
            temperature=args.temperature,
            max_tokens=args.max_tokens,
            thinking=args.thinking,
            file_config=file_cfg,
        )
        client = RkllmHttpClient(config)

        if args.command == "health":
            health_data = client.health()
            print(json.dumps(health_data, indent=2, ensure_ascii=False))
            return 0

        if args.command == "describe":
            target = _resolve_describe_target(args)
            structured = not args.plain
            results = describe_images(
                client,
                args.images,
                lang=args.lang,
                into=target,
                structured=structured,
                prompt=args.prompt,
                max_size=args.max_size,
                exif_backend=args.exif_backend,
                backup=args.backup,
                json_output_path=args.output,
            )
            if target == "stdout":
                print(format_results(results, "json", structured=structured), end="")
            else:
                for res in results:
                    parts = [res.file]
                    if res.exif_written:
                        parts.append(f"exif({res.exif_backend or 'ok'})")
                    if res.sidecar_path:
                        parts.append(f"json({res.sidecar_path})")
                    print(" -> ".join(parts))
            return 0

        if args.command == "ask":
            question = " ".join(args.question)
            eff_confirm = (
                False
                if args.yes
                else (args.confirm if args.confirm is not None else sys.stdin.isatty())
            )
            on_call = (
                (lambda name, url: sys.stderr.write(f"[tonttu] {name}: {url}\n"))
                if args.verbose or eff_confirm
                else None
            )
            res = answer_with_web_fetch(
                client,
                question,
                max_rounds=args.max_rounds,
                max_chars=args.max_chars,
                on_tool_call=on_call,
                confirm_fn=_confirm_web_fetch if eff_confirm else None,
            )
            if args.json:
                print(
                    json.dumps(
                        {
                            "answer": res.answer,
                            "sources": res.sources,
                            "tool_calls": res.tool_calls,
                            "model": res.model,
                            "usage": res.usage,
                        },
                        indent=2,
                        ensure_ascii=False,
                    )
                )
            else:
                print(res.answer)
                if args.verbose and res.sources:
                    sys.stderr.write(
                        "[tonttu] sources:\n"
                        + "\n".join(f"  - {src}" for src in res.sources)
                        + "\n"
                    )
            return 0

        if args.command == "create":
            prompt = " ".join(args.prompt)
            res = create_script(
                client,
                args.file,
                prompt,
                lang=args.lang,
                force=args.force,
                chmod=not args.no_chmod,
                dry_run=args.dry_run,
            )
            if args.dry_run:
                print(res.content, end="")
            else:
                mode_note = " (executable)" if res.executable else ""
                print(f"Created {res.path} [{res.language}]{mode_note}")
            return 0

        if args.command == "update":
            instruction = " ".join(args.instruction)
            res = update_script(
                client,
                args.file,
                instruction,
                lang=args.lang,
                dry_run=args.dry_run,
                backup=args.backup,
            )
            if args.dry_run or args.diff:
                if res.diff:
                    print(res.diff, end="")
                else:
                    print(f"No changes for {res.path}.")
            if not args.dry_run:
                status = "Updated" if res.changed else "Unchanged"
                msg = f"{status} {res.path} [{res.language}]"
                if res.backup_path is not None:
                    msg += f" (backup: {res.backup_path})"
                print(msg)
            return 0

        if args.command == "pdf":
            pdf_res = extract_pdf(
                client,
                args.target,
                start_page=args.start_page,
                end_page=args.end_page,
                max_chars=args.max_chars,
                backend=args.backend,
            )
            rendered = (
                json.dumps(pdf_res, indent=2, ensure_ascii=False)
                if args.json
                else str(pdf_res.get("content") or "")
            )
            if args.output is not None:
                args.output.parent.mkdir(parents=True, exist_ok=True)
                args.output.write_text(rendered + "\n", encoding="utf-8")
                print(f"Wrote extracted PDF text to {args.output}")
            else:
                print(rendered)
            return 0

        if args.command == "summarize":
            if args.file == "-":
                text = sys.stdin.read()
            else:
                in_path = Path(args.file)
                if not in_path.exists():
                    raise TonttuError(f"File not found: {in_path}")
                if not in_path.is_file():
                    raise TonttuError(f"Path is not a regular file: {in_path}")
                if in_path.suffix.lower() == ".pdf":
                    pdf_res = extract_pdf(client, str(in_path), max_chars=100_000)
                    text = str(pdf_res.get("content") or "")
                else:
                    text = in_path.read_text(encoding="utf-8")

            res = summarize_text(
                client,
                text,
                lang=args.lang,
                style=args.style,
                focus=args.focus,
                chunk_chars=args.chunk_chars,
            )
            if args.output is not None:
                args.output.parent.mkdir(parents=True, exist_ok=True)
                args.output.write_text(res.summary + "\n", encoding="utf-8")
                print(f"Wrote summary to {args.output}")
            else:
                print(res.summary)
            return 0

    except (TonttuError, DescribeError) as exc:
        sys.stderr.write(f"tonttu error: {exc}\n")
        return 1
    except KeyboardInterrupt:
        sys.stderr.write("\nInterrupted.\n")
        return 130

    return 0
