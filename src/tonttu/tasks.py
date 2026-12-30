from dataclasses import dataclass
from dataclasses import field
from pathlib import Path
from rkllm.describe import describe_image
from rkllm.describe import format_results
from rkllm.describe import ImageDescriptionResult
from rkllm.describe import write_exif_metadata
from rkllm.describe import write_sidecar_file
from tonttu.client import extract_chat_message
from tonttu.client import RkllmHttpClient
from tonttu.client import TonttuError
from typing import Any
from typing import Callable
import base64
import difflib
import json
import os
import re


SUPPORTED_DESCRIBE_LANGUAGES = ("en", "fi")
SUPPORTED_DESCRIBE_TARGETS = ("exif", "json", "both", "stdout")
SUPPORTED_SUMMARY_STYLES = ("bullets", "paragraph", "tldr", "detailed")

_LANG_ALIASES = {
    "en": "en",
    "eng": "en",
    "english": "en",
    "fi": "fi",
    "fin": "fi",
    "finnish": "fi",
    "suomi": "fi",
}

_FINNISH_PLAIN_PROMPT = "Kuvaile tämä kuva tiiviisti ja tarkasti suomeksi."
_FINNISH_STRUCTURED_PROMPT = (
    "Analysoi tämä kuva ja palauta JSON-objekti avaimilla: "
    '"title" (lyhyt 3-8 sanan otsikko suomeksi), '
    '"description" (tiivis 1-3 virkkeen kuvaus suomeksi) ja '
    '"keywords" (taulukko 5-12 lyhyestä pienellä kirjoitetusta asiasanasta suomeksi).'
)
_FINNISH_STRUCTURED_SYSTEM = (
    "Olet kuvien luettelointiavustaja. Palauta VAIN kelvollinen JSON-objekti "
    'avaimilla "title" (string), "description" (string) ja "keywords" (array of strings) suomeksi.'
)

WEB_FETCH_TOOL: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "web_fetch",
        "description": (
            "Fetch and extract readable Markdown/text from a public HTTP or HTTPS URL. "
            "Use this when you need up-to-date facts or need to read a specific web page."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "url": {
                    "type": "string",
                    "description": "The public http:// or https:// URL to fetch.",
                },
                "max_chars": {
                    "type": "integer",
                    "description": "Optional maximum characters to return.",
                },
            },
            "required": ["url"],
        },
    },
}

PDF_EXTRACT_TOOL: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "pdf_extract",
        "description": (
            "Download and extract text from a public HTTP or HTTPS PDF URL via the server."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "url": {
                    "type": "string",
                    "description": "The public http:// or https:// PDF URL.",
                },
                "start_page": {
                    "type": "integer",
                    "description": "Optional 1-based start page.",
                },
                "end_page": {
                    "type": "integer",
                    "description": "Optional 1-based end page.",
                },
                "max_chars": {
                    "type": "integer",
                    "description": "Optional maximum characters to return.",
                },
            },
            "required": ["url"],
        },
    },
}


@dataclass(frozen=True)
class LanguageSpec:
    name: str
    shebang: str | None = None
    is_script: bool = False


_EXTENSION_LANGUAGES: dict[str, LanguageSpec] = {
    ".py": LanguageSpec("Python", "#!/usr/bin/env python3", True),
    ".pyw": LanguageSpec("Python", "#!/usr/bin/env python3", True),
    ".sh": LanguageSpec("POSIX shell", "#!/usr/bin/env sh", True),
    ".bash": LanguageSpec("Bash", "#!/usr/bin/env bash", True),
    ".zsh": LanguageSpec("Zsh", "#!/usr/bin/env zsh", True),
    ".fish": LanguageSpec("Fish shell", "#!/usr/bin/env fish", True),
    ".js": LanguageSpec("JavaScript", "#!/usr/bin/env node", True),
    ".mjs": LanguageSpec("JavaScript (ESM)", "#!/usr/bin/env node", True),
    ".cjs": LanguageSpec("JavaScript (CommonJS)", "#!/usr/bin/env node", True),
    ".ts": LanguageSpec("TypeScript", "#!/usr/bin/env -S npx tsx", True),
    ".mts": LanguageSpec("TypeScript (ESM)", "#!/usr/bin/env -S npx tsx", True),
    ".rb": LanguageSpec("Ruby", "#!/usr/bin/env ruby", True),
    ".pl": LanguageSpec("Perl", "#!/usr/bin/env perl", True),
    ".lua": LanguageSpec("Lua", "#!/usr/bin/env lua", True),
    ".awk": LanguageSpec("AWK", "#!/usr/bin/awk -f", True),
    ".sed": LanguageSpec("sed", "#!/usr/bin/sed -f", True),
    ".ps1": LanguageSpec("PowerShell", "#!/usr/bin/env pwsh", True),
    ".php": LanguageSpec("PHP", "#!/usr/bin/env php", True),
    ".r": LanguageSpec("R", "#!/usr/bin/env Rscript", True),
    ".tcl": LanguageSpec("Tcl", "#!/usr/bin/env tclsh", True),
    ".nix": LanguageSpec("Nix", None, False),
    ".rs": LanguageSpec("Rust", None, False),
    ".go": LanguageSpec("Go", None, False),
    ".c": LanguageSpec("C", None, False),
    ".h": LanguageSpec("C header", None, False),
    ".cpp": LanguageSpec("C++", None, False),
    ".cc": LanguageSpec("C++", None, False),
    ".cxx": LanguageSpec("C++", None, False),
    ".hpp": LanguageSpec("C++ header", None, False),
    ".java": LanguageSpec("Java", None, False),
    ".kt": LanguageSpec("Kotlin", None, False),
    ".swift": LanguageSpec("Swift", None, False),
    ".elm": LanguageSpec("Elm", None, False),
    ".sql": LanguageSpec("SQL", None, False),
    ".hs": LanguageSpec("Haskell", None, False),
    ".ex": LanguageSpec("Elixir", None, False),
    ".exs": LanguageSpec("Elixir script", "#!/usr/bin/env elixir", True),
    ".jl": LanguageSpec("Julia", "#!/usr/bin/env julia", True),
    ".zig": LanguageSpec("Zig", None, False),
}

_FILENAME_LANGUAGES: dict[str, LanguageSpec] = {
    "makefile": LanguageSpec("Makefile", None, False),
    "gnumakefile": LanguageSpec("Makefile", None, False),
    "dockerfile": LanguageSpec("Dockerfile", None, False),
    "containerfile": LanguageSpec("Containerfile", None, False),
    "justfile": LanguageSpec("Justfile", None, False),
    "rakefile": LanguageSpec("Ruby (Rakefile)", None, False),
}

_CODE_FENCE_OPEN_RE = re.compile(r"^\s*```[A-Za-z0-9_+.\-]*\s*\r?\n")
_CODE_FENCE_CLOSE_RE = re.compile(r"\r?\n```\s*$")


@dataclass
class WebAnswerResult:
    answer: str
    sources: list[str] = field(default_factory=list)
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    model: str | None = None
    reasoning: str | None = None
    usage: dict[str, Any] | None = None


@dataclass
class ScriptResult:
    path: Path
    language: str
    content: str
    written: bool
    executable: bool
    model: str | None = None


@dataclass
class ScriptUpdateResult:
    path: Path
    language: str
    original: str
    updated: str
    diff: str
    written: bool
    changed: bool
    backup_path: Path | None = None
    model: str | None = None


@dataclass
class SummaryResult:
    summary: str
    language: str
    style: str
    chunks: int
    model: str | None = None


def normalize_describe_language(lang: str) -> str:
    """Normalize language code/name for image description ('en' or 'fi')."""
    key = (lang or "en").strip().lower()
    if key in _LANG_ALIASES:
        return _LANG_ALIASES[key]
    raise TonttuError(
        f"Unsupported describe language {lang!r}. Choose 'en' (English) or 'fi' (Finnish)."
    )


def normalize_summary_language(lang: str) -> str:
    """Normalize summary language, preserving custom language names."""
    key = (lang or "en").strip().lower()
    return _LANG_ALIASES.get(key, lang.strip() or "en")


def deduce_language(file_path: Path, lang_override: str | None = None) -> LanguageSpec:
    """Deduce programming/script language from a file path or explicit override."""
    if lang_override and lang_override.strip():
        clean = lang_override.strip()
        ext_key = f".{clean.lower().lstrip('.')}"
        if ext_key in _EXTENSION_LANGUAGES:
            return _EXTENSION_LANGUAGES[ext_key]
        for spec in _EXTENSION_LANGUAGES.values():
            if spec.name.lower() == clean.lower():
                return spec
        return LanguageSpec(clean, None, False)

    lower_name = file_path.name.lower()
    if lower_name in _FILENAME_LANGUAGES:
        return _FILENAME_LANGUAGES[lower_name]

    suffix = file_path.suffix.lower()
    if suffix in _EXTENSION_LANGUAGES:
        return _EXTENSION_LANGUAGES[suffix]

    raise TonttuError(
        f"Could not deduce language from {file_path.name!r}. "
        "Use a known file extension (e.g. .py, .sh, .js) or pass --lang."
    )


def strip_code_fences(text: str) -> str:
    """Strip outer Markdown code fences if the model wrapped its code output."""
    cleaned = text.strip("\ufeff")
    if _CODE_FENCE_OPEN_RE.match(cleaned):
        cleaned = _CODE_FENCE_OPEN_RE.sub("", cleaned, count=1)
        cleaned = _CODE_FENCE_CLOSE_RE.sub("", cleaned, count=1)
    elif cleaned.startswith("```") and cleaned.rstrip().endswith("```"):
        lines = cleaned.rstrip().splitlines()
        if len(lines) >= 2 and lines[0].startswith("```") and lines[-1].strip() == "```":
            cleaned = "\n".join(lines[1:-1])
    return cleaned.strip("\r\n") + "\n" if cleaned.strip() else ""


def describe_images(
    client: RkllmHttpClient,
    image_paths: list[Path],
    *,
    lang: str = "en",
    into: str = "stdout",
    structured: bool = True,
    prompt: str | None = None,
    max_size: int = 896,
    exif_backend: str = "auto",
    backup: bool = False,
    json_output_path: Path | None = None,
) -> list[ImageDescriptionResult]:
    """Describe one or more images in English or Finnish into EXIF, <file>.json, or stdout."""
    norm_lang = normalize_describe_language(lang)
    norm_into = (into or "stdout").strip().lower()
    if norm_into not in SUPPORTED_DESCRIBE_TARGETS:
        raise TonttuError(
            f"Unsupported output target {into!r}. Choose from {', '.join(SUPPORTED_DESCRIBE_TARGETS)}."
        )
    if json_output_path is not None and len(image_paths) > 1:
        raise TonttuError("--output can only be used when describing a single image.")

    eff_prompt = prompt.strip() if (prompt and prompt.strip()) else None
    eff_system: str | None = None
    if norm_lang == "fi":
        if eff_prompt is None:
            eff_prompt = (
                _FINNISH_STRUCTURED_PROMPT if structured else _FINNISH_PLAIN_PROMPT
            )
        else:
            eff_prompt = f"{eff_prompt}\nVastaa suomeksi."
        if structured:
            eff_system = _FINNISH_STRUCTURED_SYSTEM
        else:
            eff_system = "Vastaa aina suomeksi."

    def _http_post_adapter(
        url: str,
        payload: dict[str, Any],
        headers: dict[str, str],
        timeout: float,
    ) -> tuple[int, bytes]:
        return client._http_request("POST", url, payload, headers, timeout)

    results: list[ImageDescriptionResult] = []
    for image_path in image_paths:
        result = describe_image(
            image_path,
            api_url=client.config.base_url,
            api_key=client.config.api_key,
            model=client.config.model,
            prompt=eff_prompt,
            system=eff_system,
            structured=structured,
            max_size=max_size,
            max_tokens=client.config.max_tokens,
            temperature=client.config.temperature,
            thinking=client.config.thinking,
            timeout=client.config.timeout,
            http_post=_http_post_adapter,
        )
        if norm_into in ("exif", "both"):
            exif_ret = write_exif_metadata(
                image_path,
                result,
                backend=exif_backend,
                structured=structured,
                backup=backup,
            )
            if isinstance(exif_ret, tuple) and len(exif_ret) == 2:
                used_backend, written = exif_ret
                result.exif_backend = used_backend
                result.exif_written = bool(written)
        if norm_into in ("json", "both"):
            if json_output_path is not None:
                rendered = format_results([result], "json", structured=structured)
                json_output_path.parent.mkdir(parents=True, exist_ok=True)
                json_output_path.write_text(rendered, encoding="utf-8")
                result.sidecar_path = str(json_output_path)
            else:
                sidecar = write_sidecar_file(
                    image_path,
                    result,
                    "json",
                    structured=structured,
                )
                result.sidecar_path = str(sidecar)
        results.append(result)
    return results


def _parse_tool_arguments(raw_args: Any) -> dict[str, Any]:
    if isinstance(raw_args, dict):
        return raw_args
    if isinstance(raw_args, str):
        text = raw_args.strip()
        if not text:
            return {}
        try:
            parsed = json.loads(text)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass
    return {}


def answer_with_web_fetch(
    client: RkllmHttpClient,
    question: str,
    *,
    max_rounds: int = 5,
    max_chars: int | None = None,
    on_tool_call: Callable[[str, str], None] | None = None,
    confirm_fn: Callable[[str], bool] | None = None,
) -> WebAnswerResult:
    """Answer a question using the server's /v1/tools/fetch tool in a tool-call loop."""
    clean_q = (question or "").strip()
    if not clean_q:
        raise TonttuError("Question cannot be empty.")

    messages: list[dict[str, Any]] = [
        {
            "role": "system",
            "content": (
                "You are a helpful assistant. You have access to the `web_fetch` tool "
                "to retrieve public web pages via the server. When a question references a URL "
                "or requires reading a web page, call `web_fetch` and base your answer on the fetched content. "
                "Cite the URLs you used."
            ),
        },
        {"role": "user", "content": clean_q},
    ]

    sources: list[str] = []
    recorded_calls: list[dict[str, Any]] = []
    last_model: str | None = None
    last_usage: dict[str, Any] | None = None
    last_reasoning: str | None = None

    for _round in range(max(1, max_rounds)):
        resp = client.chat_completions(
            messages, tools=[WEB_FETCH_TOOL, PDF_EXTRACT_TOOL]
        )
        if resp.get("model"):
            last_model = str(resp["model"])
        if isinstance(resp.get("usage"), dict):
            last_usage = resp["usage"]

        msg = extract_chat_message(resp)
        if msg.get("reasoning_content"):
            last_reasoning = str(msg["reasoning_content"])

        tool_calls = msg.get("tool_calls") or []
        if not tool_calls:
            answer = str(msg.get("content") or "").strip()
            return WebAnswerResult(
                answer=answer,
                sources=sources,
                tool_calls=recorded_calls,
                model=last_model,
                reasoning=last_reasoning,
                usage=last_usage,
            )

        messages.append(msg)
        for tc in tool_calls:
            tc_id = str(tc.get("id") or f"call_{len(recorded_calls) + 1}")
            fn = tc.get("function") or {}
            fn_name = str(fn.get("name") or "")
            args = _parse_tool_arguments(fn.get("arguments"))

            if fn_name not in ("web_fetch", "pdf_extract"):
                tool_payload = {
                    "error": f"Unsupported tool {fn_name!r}; only web_fetch and pdf_extract are available."
                }
            else:
                target_url = str(args.get("url") or "").strip()
                if not target_url:
                    tool_payload = {"error": f"{fn_name} requires a non-empty 'url' argument."}
                else:
                    if on_tool_call is not None:
                        on_tool_call(fn_name, target_url)
                    if confirm_fn is not None and not confirm_fn(target_url):
                        tool_payload = {"error": f"User declined {fn_name} for {target_url}"}
                    else:
                        req_max = args.get("max_chars")
                        eff_max = max_chars
                        if isinstance(req_max, int) and req_max > 0:
                            eff_max = min(req_max, max_chars) if max_chars else req_max
                        try:
                            if fn_name == "pdf_extract":
                                sp = args.get("start_page")
                                ep = args.get("end_page")
                                tool_payload = client.pdf_extract(
                                    url=target_url,
                                    start_page=int(sp) if isinstance(sp, int) else None,
                                    end_page=int(ep) if isinstance(ep, int) else None,
                                    max_chars=eff_max,
                                )
                                final_url = str(tool_payload.get("source") or target_url)
                            else:
                                tool_payload = client.web_fetch(
                                    target_url, max_chars=eff_max
                                )
                                final_url = str(tool_payload.get("url") or target_url)
                            if final_url not in sources:
                                sources.append(final_url)
                        except TonttuError as exc:
                            tool_payload = {"error": str(exc)}
                recorded_calls.append({"id": tc_id, "name": fn_name, "arguments": args})

            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tc_id,
                    "content": json.dumps(tool_payload, ensure_ascii=False),
                }
            )

    # Final synthesis turn without tools if max_rounds was reached while still calling tools
    resp = client.chat_completions(messages)
    if resp.get("model"):
        last_model = str(resp["model"])
    if isinstance(resp.get("usage"), dict):
        last_usage = resp["usage"]
    msg = extract_chat_message(resp)
    return WebAnswerResult(
        answer=str(msg.get("content") or "").strip(),
        sources=sources,
        tool_calls=recorded_calls,
        model=last_model,
        reasoning=last_reasoning,
        usage=last_usage,
    )


def create_script(
    client: RkllmHttpClient,
    file_path: Path,
    prompt: str,
    *,
    lang: str | None = None,
    force: bool = False,
    chmod: bool = True,
    dry_run: bool = False,
) -> ScriptResult:
    """Generate a new script for file_path, deducing language from its extension."""
    clean_prompt = (prompt or "").strip()
    if not clean_prompt:
        raise TonttuError("Script description prompt cannot be empty.")
    if file_path.exists() and not force and not dry_run:
        raise TonttuError(
            f"Target file already exists: {file_path}. Pass --force to overwrite or use 'tonttu update'."
        )

    spec = deduce_language(file_path, lang_override=lang)
    shebang_note = (
        f"Start with the shebang `{spec.shebang}` on the first line."
        if spec.shebang
        else "Do not include explanatory prose."
    )
    system_prompt = (
        f"You are an expert {spec.name} developer. "
        f"Write a clean, complete, runnable {spec.name} file for `{file_path.name}`. "
        f"{shebang_note} "
        "Output ONLY the raw source code—no Markdown code fences, no commentary before or after."
    )
    resp = client.chat_completions(
        [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": clean_prompt},
        ]
    )
    msg = extract_chat_message(resp)
    code = strip_code_fences(str(msg.get("content") or ""))
    if not code:
        raise TonttuError("Server returned empty script content.")

    executable = bool(chmod and (spec.is_script or code.startswith("#!")))
    if not dry_run:
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_text(code, encoding="utf-8")
        if executable:
            current_mode = file_path.stat().st_mode
            file_path.chmod(current_mode | ((current_mode & 0o444) >> 2))

    return ScriptResult(
        path=file_path,
        language=spec.name,
        content=code,
        written=not dry_run,
        executable=executable,
        model=str(resp["model"]) if resp.get("model") else None,
    )


def update_script(
    client: RkllmHttpClient,
    file_path: Path,
    instruction: str,
    *,
    lang: str | None = None,
    dry_run: bool = False,
    backup: bool = False,
) -> ScriptUpdateResult:
    """Update an existing script/file according to an instruction."""
    clean_instr = (instruction or "").strip()
    if not clean_instr:
        raise TonttuError("Update instruction cannot be empty.")
    if not file_path.exists():
        raise TonttuError(f"File not found: {file_path}")
    if not file_path.is_file():
        raise TonttuError(f"Path is not a regular file: {file_path}")

    original = file_path.read_text(encoding="utf-8")
    try:
        spec = deduce_language(file_path, lang_override=lang)
        lang_name = spec.name
    except TonttuError:
        lang_name = "text"

    system_prompt = (
        f"You are an expert {lang_name} developer updating `{file_path.name}`. "
        "Apply the requested change while preserving existing working behavior, style, and comments "
        "unless the instruction asks to change them. "
        "Output ONLY the complete updated file contents—no Markdown code fences, no diff markers, no commentary."
    )
    user_prompt = (
        f"Instruction:\n{clean_instr}\n\n"
        f"Current `{file_path.name}` contents:\n{original}"
    )
    resp = client.chat_completions(
        [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]
    )
    msg = extract_chat_message(resp)
    updated = strip_code_fences(str(msg.get("content") or ""))
    if not updated:
        raise TonttuError("Server returned empty updated file content.")

    diff = "".join(
        difflib.unified_diff(
            original.splitlines(keepends=True),
            updated.splitlines(keepends=True),
            fromfile=f"a/{file_path.name}",
            tofile=f"b/{file_path.name}",
        )
    )
    changed = original != updated
    backup_path: Path | None = None

    if not dry_run and changed:
        orig_mode = file_path.stat().st_mode
        if backup:
            backup_path = file_path.with_name(f"{file_path.name}.bak")
            backup_path.write_text(original, encoding="utf-8")
            os.chmod(backup_path, orig_mode)
        file_path.write_text(updated, encoding="utf-8")
        os.chmod(file_path, orig_mode)

    return ScriptUpdateResult(
        path=file_path,
        language=lang_name,
        original=original,
        updated=updated,
        diff=diff,
        written=not dry_run and changed,
        changed=changed,
        backup_path=backup_path,
        model=str(resp["model"]) if resp.get("model") else None,
    )


def _split_text_chunks(text: str, chunk_chars: int) -> list[str]:
    if chunk_chars <= 0 or len(text) <= chunk_chars:
        return [text]
    chunks: list[str] = []
    current: list[str] = []
    current_len = 0
    for line in text.splitlines(keepends=True):
        if len(line) > chunk_chars:
            if current:
                chunks.append("".join(current))
                current = []
                current_len = 0
            for start in range(0, len(line), chunk_chars):
                chunks.append(line[start : start + chunk_chars])
            continue
        if current_len + len(line) > chunk_chars and current:
            chunks.append("".join(current))
            current = []
            current_len = 0
        current.append(line)
        current_len += len(line)
    if current:
        chunks.append("".join(current))
    return chunks


def summarize_text(
    client: RkllmHttpClient,
    text: str,
    *,
    lang: str = "en",
    style: str = "bullets",
    focus: str | None = None,
    chunk_chars: int = 12000,
) -> SummaryResult:
    """Summarize text (using map-reduce chunking for long inputs)."""
    clean_text = (text or "").strip()
    if not clean_text:
        raise TonttuError("Input text is empty; nothing to summarize.")

    norm_style = (style or "bullets").strip().lower()
    if norm_style not in SUPPORTED_SUMMARY_STYLES:
        raise TonttuError(
            f"Unsupported summary style {style!r}. Choose from {', '.join(SUPPORTED_SUMMARY_STYLES)}."
        )
    norm_lang = normalize_summary_language(lang)
    lang_instruction = (
        "Write the summary in Finnish (suomeksi)."
        if norm_lang == "fi"
        else (
            "Write the summary in English."
            if norm_lang == "en"
            else f"Write the summary in {norm_lang}."
        )
    )
    style_instructions = {
        "bullets": "Present the key points as a concise Markdown bullet list.",
        "paragraph": "Write a concise 1-2 paragraph prose summary.",
        "tldr": "Write a very brief 1-2 sentence TL;DR.",
        "detailed": "Write a structured summary with brief headings and key takeaways.",
    }[norm_style]
    focus_clause = f" Focus especially on: {focus.strip()}." if focus and focus.strip() else ""

    chunks = _split_text_chunks(clean_text, chunk_chars)
    last_model: str | None = None

    if len(chunks) == 1:
        resp = client.chat_completions(
            [
                {
                    "role": "system",
                    "content": (
                        "You summarize documents accurately and concisely without inventing facts. "
                        f"{lang_instruction} {style_instructions}{focus_clause}"
                    ),
                },
                {"role": "user", "content": chunks[0]},
            ]
        )
        if resp.get("model"):
            last_model = str(resp["model"])
        summary = str(extract_chat_message(resp).get("content") or "").strip()
        return SummaryResult(
            summary=summary,
            language=norm_lang,
            style=norm_style,
            chunks=1,
            model=last_model,
        )

    partials: list[str] = []
    for idx, chunk in enumerate(chunks, start=1):
        resp = client.chat_completions(
            [
                {
                    "role": "system",
                    "content": (
                        "Extract the key facts and main points from this document excerpt accurately. "
                        f"{lang_instruction}{focus_clause}"
                    ),
                },
                {
                    "role": "user",
                    "content": f"Part {idx}/{len(chunks)}:\n\n{chunk}",
                },
            ]
        )
        if resp.get("model"):
            last_model = str(resp["model"])
        partials.append(str(extract_chat_message(resp).get("content") or "").strip())

    combined = "\n\n".join(
        f"### Part {i}\n{part}" for i, part in enumerate(partials, start=1) if part
    )
    final_resp = client.chat_completions(
        [
            {
                "role": "system",
                "content": (
                    "Combine the section summaries into one cohesive, non-redundant summary. "
                    f"{lang_instruction} {style_instructions}{focus_clause}"
                ),
            },
            {"role": "user", "content": combined},
        ]
    )
    if final_resp.get("model"):
        last_model = str(final_resp["model"])
    summary = str(extract_chat_message(final_resp).get("content") or "").strip()
    return SummaryResult(
        summary=summary,
        language=norm_lang,
        style=norm_style,
        chunks=len(chunks),
        model=last_model,
    )


def extract_pdf(
    client: RkllmHttpClient,
    target: str,
    *,
    start_page: int | None = None,
    end_page: int | None = None,
    max_chars: int | None = None,
    backend: str = "auto",
) -> dict[str, Any]:
    """Extract text from a local PDF file or public HTTP(S) PDF URL using the server."""
    clean = (target or "").strip()
    if not clean:
        raise TonttuError("PDF path or URL cannot be empty.")
    if clean.lower().startswith(("http://", "https://")):
        return client.pdf_extract(
            url=clean,
            start_page=start_page,
            end_page=end_page,
            max_chars=max_chars,
            backend=backend,
        )

    pdf_path = Path(clean)
    if not pdf_path.exists():
        raise TonttuError(f"PDF file not found: {pdf_path}")
    if not pdf_path.is_file():
        raise TonttuError(f"Path is not a regular file: {pdf_path}")
    b64 = base64.b64encode(pdf_path.read_bytes()).decode("ascii")
    return client.pdf_extract(
        data_base64=b64,
        start_page=start_page,
        end_page=end_page,
        max_chars=max_chars,
        backend=backend,
    )
