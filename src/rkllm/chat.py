from dataclasses import dataclass
from dataclasses import field
from typing import Any
import json
import re
import uuid


SUPPORTED_CHAT_TEMPLATES = ("auto", "chatml", "gemma4", "hf", "runtime")

_THINK_OPEN_TAGS = (
    "<think>",
    "<|thought|>",
    "<|channel>thought\n",
    "<|channel>thought",
)
_THINK_CLOSE_TAGS = ("</think>", "</|thought|>", "<channel|>")
_TOOL_OPEN_TAG = "<tool_call>"
_TOOL_CLOSE_TAGS = ("</tool_call>", "</tool>")

_XML_FUNC_OPEN_RE = re.compile(
    r"<function(?:\s*=\s*|\s+name\s*=\s*)[\"']?([^>\"'\s]+)[\"']?[^>]*>",
    re.IGNORECASE,
)
_XML_FUNC_OPEN_LENIENT_RE = re.compile(
    r"<?function(?:\s*=\s*|\s+name\s*=\s*)[\"']?([^>\"'\s]+)[\"']?[^>]*>",
    re.IGNORECASE,
)
_XML_FUNC_CLOSE_RE = re.compile(r"</function\s*>", re.IGNORECASE)
_XML_PARAM_OPEN_RE = re.compile(
    r"<parameter(?:\s*=\s*|\s+name\s*=\s*)[\"']?([^>\"'\s]+)[\"']?[^>]*>",
    re.IGNORECASE,
)
_XML_PARAM_OPEN_LENIENT_RE = re.compile(
    r"<?parameter(?:\s*=\s*|\s+name\s*=\s*)[\"']?([^>\"'\s]+)[\"']?[^>]*>",
    re.IGNORECASE,
)
_XML_PARAM_CLOSE_RE = re.compile(r"</parameter\s*>", re.IGNORECASE)
_XML_NAME_TAG_RE = re.compile(
    r"<(function[-_]?name|name)\s*>([^<]+)</\1\s*>",
    re.IGNORECASE,
)
_XML_ARGS_WRAPPER_RE = re.compile(
    r"<(function[-_]?arguments|arguments|args|parameters)\s*>([\s\S]*?)(?:</\1\s*>|$)",
    re.IGNORECASE,
)


def is_gemma4_model(name: str) -> bool:
    lower = name.lower()
    return "gemma-4" in lower or "gemma4" in lower or "gemma_4" in lower


def is_ornith_model(name: str) -> bool:
    return "ornith" in name.lower()


def is_qwen3_model(name: str) -> bool:
    lower = name.lower()
    return (
        "qwen3" in lower
        or "qwen-3" in lower
        or "qwen_3" in lower
        or is_ornith_model(name)
    )


def is_qwen3_5_model(name: str) -> bool:
    lower = name.lower()
    return (
        "qwen3.5" in lower
        or "qwen3_5" in lower
        or "qwen3-5" in lower
        or is_ornith_model(name)
    )


def is_qwen3_asr_model(name: str) -> bool:
    lower = name.lower()
    return "qwen3-asr" in lower or "qwen3_asr" in lower or "qwen3asr" in lower


def resolve_chat_template(
    requested: str,
    model_name: str,
    *,
    has_hf_tokenizer: bool = False,
) -> str:
    req = (requested or "auto").strip().lower()
    if req not in SUPPORTED_CHAT_TEMPLATES:
        raise ValueError(
            f"Unsupported chat template '{requested}'. "
            f"Expected one of: {', '.join(SUPPORTED_CHAT_TEMPLATES)}."
        )
    if req != "auto":
        return req
    if has_hf_tokenizer:
        return "hf"
    if is_gemma4_model(model_name):
        return "gemma4"
    if (
        "qwen" in model_name.lower() and not is_qwen3_asr_model(model_name)
    ) or is_ornith_model(model_name):
        return "chatml"
    return "runtime"


def extract_message_parts(content: Any) -> tuple[str, list[str]]:
    """Extract (text_with_image_placeholders, image_urls) from OpenAI message content."""
    if content is None:
        return "", []
    if isinstance(content, str):
        return content, []
    if isinstance(content, list):
        parts: list[str] = []
        images: list[str] = []
        for part in content:
            if isinstance(part, str):
                if part:
                    parts.append(part)
            elif isinstance(part, dict):
                part_type = part.get("type", "")
                if part_type in ("text", "input_text", "output_text"):
                    text = part.get("text")
                    if isinstance(text, str) and text:
                        parts.append(text)
                elif part_type in ("image_url", "input_image"):
                    img_val = part.get("image_url")
                    url = (
                        img_val.get("url")
                        if isinstance(img_val, dict)
                        else (img_val if isinstance(img_val, str) else None)
                    )
                    if isinstance(url, str) and url.strip():
                        images.append(url.strip())
                        parts.append("<image>")
        if images:
            # Sanitize literal "<image>" in non-image text parts so placeholder count == len(images)
            sanitized: list[str] = []
            img_idx = 0
            for p in parts:
                if p == "<image>" and img_idx < len(images):
                    sanitized.append("<image>")
                    img_idx += 1
                else:
                    sanitized.append(p.replace("<image>", "< image >"))
            parts = sanitized
        return "\n".join(parts), images
    return str(content), []


def extract_message_text(content: Any) -> str:
    text, _images = extract_message_parts(content)
    return text


def format_assistant_tool_calls(
    tool_calls: list[dict[str, Any]] | None,
    *,
    xml_format: bool = False,
) -> str:
    if not tool_calls:
        return ""
    blocks: list[str] = []
    for call in tool_calls:
        fn = call.get("function") if isinstance(call, dict) else None
        if not isinstance(fn, dict):
            continue
        name = fn.get("name", "")
        raw_args = fn.get("arguments", {})
        if isinstance(raw_args, str):
            try:
                parsed_args = json.loads(raw_args) if raw_args.strip() else {}
            except json.JSONDecodeError:
                parsed_args = raw_args
        else:
            parsed_args = raw_args if raw_args is not None else {}
        if xml_format and isinstance(parsed_args, dict):
            lines = ["<tool_call>", f"<function={name}>"]
            for key, val in parsed_args.items():
                val_str = (
                    val if isinstance(val, str) else json.dumps(val, ensure_ascii=False)
                )
                lines.append(f"<parameter={key}>\n{val_str}\n</parameter>")
            lines.extend(["</function>", "</tool_call>"])
            blocks.append("\n".join(lines))
        else:
            payload = json.dumps(
                {"name": name, "arguments": parsed_args}, ensure_ascii=False
            )
            blocks.append(f"<tool_call>\n{payload}\n</tool_call>")
    return "\n".join(blocks)


def build_tools_system_instructions(
    tools: list[dict[str, Any]],
    tool_choice: Any = None,
    *,
    xml_format: bool = False,
) -> str:
    if not tools:
        return ""
    if xml_format:
        lines = [
            "# Tools",
            "",
            "You have access to the following functions:",
            "",
            "<tools>",
        ]
        for tool in tools:
            lines.append(json.dumps(tool, ensure_ascii=False))
        lines.extend(
            [
                "</tools>",
                "",
                "If you choose to call a function ONLY reply in the following format with NO suffix:",
                "",
                "<tool_call>",
                "<function=example_function_name>",
                "<parameter=example_parameter_1>",
                "value_1",
                "</parameter>",
                "<parameter=example_parameter_2>",
                "This is the value for the second parameter",
                "that can span",
                "multiple lines",
                "</parameter>",
                "</function>",
                "</tool_call>",
                "",
                "<IMPORTANT>",
                "Reminder:",
                "- Function calls MUST follow the specified format: an inner <function=...></function> block must be nested within <tool_call></tool_call> XML tags",
                "- Required parameters MUST be specified",
                "- You may provide optional reasoning for your function call in natural language BEFORE the function call, but NOT after",
                "- If there is no function call available, answer the question like normal with your current knowledge and do not tell the user about function calls",
                "</IMPORTANT>",
            ]
        )
    else:
        lines = [
            "# Tools",
            "",
            "You may call one or more functions to assist with the user query.",
            "",
            "You are provided with function signatures within <tools></tools> XML tags:",
            "<tools>",
        ]
        for tool in tools:
            fn = tool.get("function") if isinstance(tool, dict) else None
            if isinstance(fn, dict):
                lines.append(json.dumps(fn, ensure_ascii=False))
            else:
                lines.append(json.dumps(tool, ensure_ascii=False))
        lines.extend(
            [
                "</tools>",
                "",
                "For each function call, return a json object with function name and arguments within <tool_call></tool_call> XML tags:",
                "<tool_call>",
                '{"name": <function-name>, "arguments": <args-json-object>}',
                "</tool_call>",
                "Do not wrap tool calls in Markdown code fences.",
            ]
        )
    if tool_choice == "required":
        lines.append(
            "You MUST invoke at least one of the provided tools in your response."
        )
    elif isinstance(tool_choice, dict):
        fn = tool_choice.get("function")
        if isinstance(fn, dict) and fn.get("name"):
            lines.append(f"You MUST invoke the tool '{fn['name']}' in your response.")
    return "\n".join(lines)


def build_response_format_instructions(response_format: dict[str, Any] | None) -> str:
    if not isinstance(response_format, dict):
        return ""
    rf_type = response_format.get("type", "text")
    if rf_type == "json_object":
        return (
            "Return a single valid JSON object and nothing else. "
            "Do not use Markdown fences or extra commentary."
        )
    if rf_type == "json_schema":
        schema_obj = response_format.get("json_schema") or {}
        schema = schema_obj.get("schema", schema_obj)
        return (
            "Return exactly one JSON value and nothing else. "
            "Do not use Markdown fences or commentary. "
            "The JSON value must conform to this JSON Schema:\n"
            f"{json.dumps(schema, indent=2, ensure_ascii=False)}"
        )
    return ""


def effective_tools_for_choice(
    tools: list[dict[str, Any]] | None,
    tool_choice: Any,
) -> list[dict[str, Any]]:
    if not tools or tool_choice == "none":
        return []
    if isinstance(tool_choice, dict) and tool_choice.get("type") == "function":
        fn = tool_choice.get("function") or {}
        target = fn.get("name")
        if target:
            filtered = [
                t
                for t in tools
                if isinstance(t, dict)
                and isinstance(t.get("function"), dict)
                and t["function"].get("name") == target
            ]
            if filtered:
                return filtered
    return list(tools)


@dataclass
class PreparedPrompt:
    prompt_or_tokens: str | list[int]
    role: str = "user"
    system_prompt: str = ""
    runtime_tools_json: str | None = None
    prefilled_thinking: bool = False
    images: list[str] = field(default_factory=list)


def _combine_system_sections(*sections: str) -> str:
    return "\n\n".join(s.strip() for s in sections if s and s.strip())


def prepare_chat_prompt(
    messages: list[dict[str, Any]],
    *,
    template: str,
    model_name: str,
    enable_thinking: bool = False,
    tools: list[dict[str, Any]] | None = None,
    tool_choice: Any = None,
    response_format: dict[str, Any] | None = None,
    hf_tokenizer: Any = None,
    add_generation_prompt: bool = True,
) -> PreparedPrompt:
    active_tools = effective_tools_for_choice(tools, tool_choice)
    use_xml_tools = template == "chatml" and is_qwen3_5_model(model_name)
    tools_instructions = build_tools_system_instructions(
        active_tools, tool_choice, xml_format=use_xml_tools
    )
    format_instructions = build_response_format_instructions(response_format)

    if template == "hf":
        if hf_tokenizer is None:
            raise ValueError(
                "Chat template 'hf' requires a loaded Hugging Face tokenizer."
            )
        hf_messages = _normalize_messages_for_hf(
            messages, format_instructions=format_instructions
        )
        kwargs: dict[str, Any] = {
            "tokenize": True,
            "add_generation_prompt": add_generation_prompt,
        }
        if active_tools:
            kwargs["tools"] = active_tools
        try:
            tokens = hf_tokenizer.apply_chat_template(
                hf_messages, enable_thinking=enable_thinking, **kwargs
            )
        except TypeError:
            kwargs.pop("tools", None)
            if active_tools:
                hf_messages = _prepend_system_instructions(
                    hf_messages, tools_instructions
                )
            tokens = hf_tokenizer.apply_chat_template(hf_messages, **kwargs)
        if not isinstance(tokens, list):
            tokens = list(tokens)
        return PreparedPrompt(prompt_or_tokens=tokens, role="user")

    system_parts: list[str] = []
    dialogue: list[dict[str, Any]] = []
    for msg in messages:
        role = msg.get("role", "user")
        if role in ("system", "developer"):
            text = extract_message_text(msg.get("content"))
            if text:
                system_parts.append(text)
        else:
            dialogue.append(msg)

    if use_xml_tools and template != "runtime":
        # Qwen3.5's official chat_template.jinja places # Tools + <IMPORTANT>
        # BEFORE the user system prompt so large agent prompts do not bury it.
        system_prompt = _combine_system_sections(
            tools_instructions,
            "\n\n".join(system_parts),
            format_instructions,
        )
    else:
        system_prompt = _combine_system_sections(
            "\n\n".join(system_parts),
            tools_instructions if template != "runtime" else "",
            format_instructions,
        )

    if template == "chatml":
        out: list[str] = []
        collected_images: list[str] = []
        if system_prompt:
            out.append(f"<|im_start|>system\n{system_prompt}<|im_end|>\n")
        last_user_idx = -1
        for idx in range(len(dialogue) - 1, -1, -1):
            if dialogue[idx].get("role") == "user":
                last_user_idx = idx
                break
        i = 0
        while i < len(dialogue):
            msg = dialogue[i]
            role = msg.get("role", "user")
            if role == "tool":
                tool_chunks: list[str] = []
                while i < len(dialogue) and dialogue[i].get("role") == "tool":
                    t_content = extract_message_text(dialogue[i].get("content"))
                    tool_chunks.append(
                        f"<tool_response>\n{t_content}\n</tool_response>"
                    )
                    i += 1
                joined_tools = "\n".join(tool_chunks)
                out.append(f"<|im_start|>user\n{joined_tools}<|im_end|>\n")
                continue
            content, msg_images = extract_message_parts(msg.get("content"))
            if role == "assistant":
                tc_text = format_assistant_tool_calls(
                    msg.get("tool_calls"), xml_format=use_xml_tools
                )
                reasoning = msg.get("reasoning_content") or msg.get("reasoning")
                if (
                    use_xml_tools
                    and i > last_user_idx
                    and isinstance(reasoning, str)
                    and reasoning.strip()
                ):
                    prefix = f"<think>\n{reasoning.strip()}\n</think>\n\n"
                else:
                    prefix = ""
                effective_content = content.strip() if tc_text else content
                sep = "\n\n" if use_xml_tools else "\n"
                if effective_content and tc_text:
                    body = f"{prefix}{effective_content}{sep}{tc_text}"
                elif tc_text:
                    body = f"{prefix}{tc_text}"
                elif effective_content:
                    body = f"{prefix}{effective_content}"
                else:
                    body = prefix.strip()
                if body:
                    out.append(f"<|im_start|>assistant\n{body}<|im_end|>\n")
                i += 1
                continue
            if msg_images:
                collected_images.extend(msg_images)
            if content:
                out.append(f"<|im_start|>{role}\n{content}<|im_end|>\n")
            i += 1
        prefilled_thinking = False
        if add_generation_prompt:
            out.append("<|im_start|>assistant\n")
            if is_qwen3_model(model_name):
                if enable_thinking:
                    out.append("<think>\n")
                    prefilled_thinking = True
                else:
                    out.append("<think>\n\n</think>\n\n")
        return PreparedPrompt(
            prompt_or_tokens="".join(out),
            role="user",
            system_prompt=system_prompt,
            prefilled_thinking=prefilled_thinking,
            images=collected_images,
        )

    if template == "gemma4":
        out = []
        collected_images = []
        if enable_thinking or system_prompt:
            think_marker = "<|think|>\n" if enable_thinking else ""
            out.append(f"<|turn>system\n{think_marker}{system_prompt}<turn|>\n")
        for msg in dialogue:
            role = msg.get("role", "user")
            content, msg_images = extract_message_parts(msg.get("content"))
            if role == "assistant":
                tc_text = format_assistant_tool_calls(
                    msg.get("tool_calls"), xml_format=use_xml_tools
                )
                effective_content = content.strip() if tc_text else content
                if effective_content and tc_text:
                    content = f"{effective_content}\n{tc_text}"
                elif tc_text:
                    content = tc_text
                gemma_role = "model"
            elif role == "tool":
                content = f"<tool_response>\n{content}\n</tool_response>"
                gemma_role = "user"
            else:
                if msg_images:
                    collected_images.extend(msg_images)
                gemma_role = "user"
            if content:
                out.append(f"<|turn>{gemma_role}\n{content}<turn|>\n")
        if add_generation_prompt:
            out.append("<|turn>model\n")
        return PreparedPrompt(
            prompt_or_tokens="".join(out),
            role="user",
            system_prompt=system_prompt,
            images=collected_images,
        )

    # Fallback: "runtime" template (uses RKLLM built-in chat template & set_function_tools)
    runtime_tools_json = (
        json.dumps(active_tools, ensure_ascii=False) if active_tools else None
    )
    collected_images = []
    if len(dialogue) == 1 and dialogue[0].get("role") in ("user", "tool"):
        prompt_text, msg_images = extract_message_parts(dialogue[0].get("content"))
        if dialogue[0].get("role") == "user" and msg_images:
            collected_images.extend(msg_images)
        input_role = dialogue[0].get("role", "user")
    else:
        lines: list[str] = []
        for msg in dialogue:
            role = msg.get("role", "user")
            label = role.capitalize()
            content, msg_images = extract_message_parts(msg.get("content"))
            if role == "user" and msg_images:
                collected_images.extend(msg_images)
            if role == "assistant":
                tc_text = format_assistant_tool_calls(msg.get("tool_calls"))
                if tc_text:
                    content = f"{content}\n{tc_text}".strip()
            if content:
                lines.append(f"{label}: {content}")
        prompt_text = "\n".join(lines)
        input_role = (
            "tool" if dialogue and dialogue[-1].get("role") == "tool" else "user"
        )
    if system_prompt and not runtime_tools_json:
        prompt_text = (
            f"System: {system_prompt}\n\n{prompt_text}"
            if prompt_text
            else f"System: {system_prompt}"
        )
    return PreparedPrompt(
        prompt_or_tokens=prompt_text,
        role=input_role,
        system_prompt=system_prompt,
        runtime_tools_json=runtime_tools_json,
        images=collected_images,
    )


def prepare_prompt_prefix(
    *,
    prompt: str | None = None,
    system: str | None = None,
    messages: list[dict[str, Any]] | None = None,
    template: str,
    model_name: str,
    enable_thinking: bool = False,
    tools: list[dict[str, Any]] | None = None,
    tool_choice: Any = None,
    response_format: dict[str, Any] | None = None,
    hf_tokenizer: Any = None,
    add_generation_prompt: bool = False,
) -> PreparedPrompt:
    """Format a prompt prefix suitable for saving to an RKLLM disk prompt cache."""
    if prompt is not None:
        if not prompt:
            raise ValueError("Prompt prefix must not be empty.")
        return PreparedPrompt(prompt_or_tokens=prompt, role="user")

    combined: list[dict[str, Any]] = []
    if system and system.strip():
        combined.append({"role": "system", "content": system})
    if messages:
        combined.extend(messages)
    if not combined and not tools and not response_format:
        raise ValueError(
            "Provide at least one of prompt, system, messages, or tools to build a prompt cache."
        )
    prepared = prepare_chat_prompt(
        combined,
        template=template,
        model_name=model_name,
        enable_thinking=enable_thinking,
        tools=tools,
        tool_choice=tool_choice,
        response_format=response_format,
        hf_tokenizer=hf_tokenizer,
        add_generation_prompt=add_generation_prompt,
    )
    if isinstance(prepared.prompt_or_tokens, str) and not prepared.prompt_or_tokens:
        raise ValueError("Rendered prompt prefix is empty.")
    if isinstance(prepared.prompt_or_tokens, list) and not prepared.prompt_or_tokens:
        raise ValueError("Rendered prompt token prefix is empty.")
    return prepared


def _normalize_messages_for_hf(
    messages: list[dict[str, Any]],
    *,
    format_instructions: str = "",
) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    for msg in messages:
        role = msg.get("role", "user")
        if role == "developer":
            role = "system"
        entry: dict[str, Any] = {
            "role": role,
            "content": extract_message_text(msg.get("content")),
        }
        if msg.get("tool_calls"):
            entry["tool_calls"] = msg["tool_calls"]
        if msg.get("tool_call_id"):
            entry["tool_call_id"] = msg["tool_call_id"]
        if msg.get("name"):
            entry["name"] = msg["name"]
        normalized.append(entry)
    if format_instructions:
        normalized = _prepend_system_instructions(normalized, format_instructions)
    return normalized


def _prepend_system_instructions(
    messages: list[dict[str, Any]],
    instructions: str,
) -> list[dict[str, Any]]:
    if not instructions:
        return messages
    updated = [dict(m) for m in messages]
    if updated and updated[0].get("role") == "system":
        existing = updated[0].get("content", "")
        updated[0]["content"] = _combine_system_sections(existing, instructions)
    else:
        updated.insert(0, {"role": "system", "content": instructions})
    return updated


@dataclass
class ParsedToolCall:
    id: str
    name: str
    arguments: str

    def to_openai_dict(self, index: int | None = None) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "id": self.id,
            "type": "function",
            "function": {
                "name": self.name,
                "arguments": self.arguments,
            },
        }
        if index is not None:
            payload["index"] = index
        return payload


def _make_tool_call_id() -> str:
    return f"call_{uuid.uuid4().hex[:24]}"


def _repair_json_brackets(text: str) -> str:
    """Repair common quantized-model JSON glitches (trailing commas, missing/extra closing braces)."""
    cleaned = re.sub(r",\s*([}\]])", r"\1", text.strip())
    stack: list[str] = []
    out: list[str] = []
    in_string = False
    escaped = False
    for ch in cleaned:
        if in_string:
            out.append(ch)
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
            out.append(ch)
        elif ch == "{":
            stack.append("}")
            out.append(ch)
        elif ch == "[":
            stack.append("]")
            out.append(ch)
        elif ch in ("}", "]"):
            if stack and stack[-1] == ch:
                stack.pop()
                out.append(ch)
            # Drop stray unmatched closing brackets
        else:
            out.append(ch)
    if in_string:
        out.append('"')
    while stack:
        out.append(stack.pop())
    return "".join(out)


def _load_json_object_lenient(text: str) -> dict[str, Any] | None:
    for candidate in (text, _repair_json_brackets(text)):
        try:
            obj = json.loads(candidate, strict=False)
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError:
            continue
    return None


def _strip_single_boundary_newline(value: str) -> str:
    if value.startswith("\r\n"):
        value = value[2:]
    elif value.startswith("\n"):
        value = value[1:]
    if value.endswith("\r\n"):
        value = value[:-2]
    elif value.endswith("\n"):
        value = value[:-1]
    return value


def _parse_xml_param_value(raw_val: str) -> Any:
    value = _strip_single_boundary_newline(raw_val)
    stripped = value.strip()
    if stripped in ("true", "false", "null"):
        return json.loads(stripped)
    if stripped and (
        stripped[0] in ("{", "[")
        or (
            stripped[0] in "-0123456789"
            and re.fullmatch(r"-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?", stripped)
        )
    ):
        try:
            return json.loads(stripped)
        except json.JSONDecodeError:
            return value
    return value


def _strip_code_fence(text: str) -> str:
    stripped = text.strip()
    if stripped.startswith("```"):
        lines = stripped.splitlines()
        if len(lines) >= 2 and lines[-1].strip().startswith("```"):
            return "\n".join(lines[1:-1]).strip()
    return stripped


def _load_json_array_lenient(text: str) -> list[Any] | None:
    if not text.lstrip().startswith("["):
        return None
    for candidate in (text, _repair_json_brackets(text)):
        try:
            val = json.loads(candidate, strict=False)
            if isinstance(val, list):
                return val
        except json.JSONDecodeError:
            continue
    return None


def _parse_json_tool_call_obj(obj: dict[str, Any]) -> ParsedToolCall | None:
    fn = obj.get("function") if isinstance(obj.get("function"), dict) else obj
    name = fn.get("name")
    if not isinstance(name, str) or not name.strip():
        return None
    name = name.strip()
    if "arguments" in fn:
        raw_args = fn["arguments"]
    elif "parameters" in fn:
        raw_args = fn["parameters"]
    else:
        raw_args = {}
    if isinstance(raw_args, str):
        stripped = raw_args.strip()
        if not stripped:
            args_str = "{}"
        else:
            repaired = _load_json_object_lenient(stripped)
            args_str = (
                json.dumps(repaired, ensure_ascii=False)
                if repaired is not None
                else stripped
            )
    else:
        args_str = json.dumps(
            raw_args if raw_args is not None else {}, ensure_ascii=False
        )
    return ParsedToolCall(id=_make_tool_call_id(), name=name, arguments=args_str)


def _find_xml_open_tags(
    text: str,
    strict_re: re.Pattern[str],
    lenient_re: re.Pattern[str],
    close_re: re.Pattern[str],
) -> list[re.Match[str]]:
    """Find XML open tags, also tolerating a dropped leading '<' at block start or after a closing tag."""
    matches = list(strict_re.finditer(text))
    covered = {(m.start(), m.end()) for m in matches}

    probe_positions = [0] + [cm.end() for cm in close_re.finditer(text)]
    for pos in probe_positions:
        while pos < len(text) and text[pos].isspace():
            pos += 1
        m = lenient_re.match(text, pos)
        if m is not None and (m.start(), m.end()) not in covered:
            matches.append(m)
            covered.add((m.start(), m.end()))

    matches.sort(key=lambda m: m.start())
    return matches


def _parse_xml_function_args(inner: str) -> dict[str, Any]:
    param_matches = _find_xml_open_tags(
        inner, _XML_PARAM_OPEN_RE, _XML_PARAM_OPEN_LENIENT_RE, _XML_PARAM_CLOSE_RE
    )
    if param_matches:
        args: dict[str, Any] = {}
        for idx, match in enumerate(param_matches):
            key = match.group(1).strip()
            val_start = match.end()
            val_end = (
                param_matches[idx + 1].start()
                if idx + 1 < len(param_matches)
                else len(inner)
            )
            segment = inner[val_start:val_end]
            close_matches = list(_XML_PARAM_CLOSE_RE.finditer(segment))
            raw_val = segment[: close_matches[-1].start()] if close_matches else segment
            args[key] = _parse_xml_param_value(raw_val)
        return args

    # Fallback: JSON object directly inside <function=...> or wrapped in
    # <function-arguments> / <arguments> / <args> / <parameters>
    candidate = inner.strip()
    if not candidate:
        return {}
    wrapper_match = _XML_ARGS_WRAPPER_RE.search(candidate)
    if wrapper_match:
        candidate = wrapper_match.group(2).strip()
    candidate = _strip_code_fence(candidate)
    obj = _load_json_object_lenient(candidate)
    if isinstance(obj, dict):
        return obj
    return {}


def parse_tool_calls(body: str) -> list[ParsedToolCall]:
    text = _strip_code_fence(body)
    if not text:
        return []

    # 1. JSON tool call(s): {"name": "...", "arguments": {...}}, {"function": {...}}, or [...]
    obj = _load_json_object_lenient(text)
    if isinstance(obj, dict):
        parsed = _parse_json_tool_call_obj(obj)
        if parsed is not None:
            return [parsed]

    arr = _load_json_array_lenient(text)
    if isinstance(arr, list):
        calls = [
            parsed
            for item in arr
            if isinstance(item, dict)
            and (parsed := _parse_json_tool_call_obj(item)) is not None
        ]
        if calls:
            return calls

    # 2. XML tool call(s): one or more <function=name>...</function> blocks
    fn_matches = _find_xml_open_tags(
        text, _XML_FUNC_OPEN_RE, _XML_FUNC_OPEN_LENIENT_RE, _XML_FUNC_CLOSE_RE
    )
    if fn_matches:
        calls: list[ParsedToolCall] = []
        for idx, fn_match in enumerate(fn_matches):
            name = fn_match.group(1).strip()
            if not name:
                continue
            block_start = fn_match.end()
            block_end = (
                fn_matches[idx + 1].start() if idx + 1 < len(fn_matches) else len(text)
            )
            block = text[block_start:block_end]
            close_matches = list(_XML_FUNC_CLOSE_RE.finditer(block))
            inner = block[: close_matches[-1].start()] if close_matches else block
            args = _parse_xml_function_args(inner)
            calls.append(
                ParsedToolCall(
                    id=_make_tool_call_id(),
                    name=name,
                    arguments=json.dumps(args, ensure_ascii=False),
                )
            )
        if calls:
            return calls

    # 3. XML fallback with <name> / <function-name> tag + params or JSON arguments
    name_match = _XML_NAME_TAG_RE.search(text)
    if name_match:
        name = name_match.group(2).strip()
        if name:
            rest = text[: name_match.start()] + text[name_match.end() :]
            args = _parse_xml_function_args(rest)
            return [
                ParsedToolCall(
                    id=_make_tool_call_id(),
                    name=name,
                    arguments=json.dumps(args, ensure_ascii=False),
                )
            ]

    return []


def parse_single_tool_call(body: str) -> ParsedToolCall | None:
    calls = parse_tool_calls(body)
    return calls[0] if calls else None


def extract_string_tool_params(
    tools: list[dict[str, Any]] | None,
) -> dict[str, set[str]]:
    """Return {tool_name: set_of_string_param_names} from OpenAI tool JSON schemas."""
    result: dict[str, set[str]] = {}
    if not tools:
        return result
    for tool in tools:
        if not isinstance(tool, dict):
            continue
        fn = tool.get("function") if isinstance(tool.get("function"), dict) else tool
        name = fn.get("name")
        if not isinstance(name, str) or not name.strip():
            continue
        params = fn.get("parameters")
        if not isinstance(params, dict):
            continue
        props = params.get("properties")
        if not isinstance(props, dict):
            continue
        str_keys: set[str] = set()
        for key, schema in props.items():
            if not isinstance(key, str) or not isinstance(schema, dict):
                continue
            ptype = schema.get("type")
            if ptype == "string":
                str_keys.add(key)
        if str_keys:
            result[name.strip()] = str_keys
    return result


@dataclass
class ToolCallStreamDelta:
    index: int
    id: str | None = None
    name: str | None = None
    arguments_delta: str = ""

    def to_openai_dict(self, *, index: int | None = None) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "index": self.index if index is None else index,
        }
        if self.id is not None:
            payload["id"] = self.id
            payload["type"] = "function"
        fn: dict[str, Any] = {}
        if self.name is not None:
            fn["name"] = self.name
        if self.arguments_delta or self.id is not None:
            fn["arguments"] = self.arguments_delta
        if fn:
            payload["function"] = fn
        return payload


@dataclass
class StreamDelta:
    content: str = ""
    reasoning_content: str = ""
    tool_calls: list[ParsedToolCall] = field(default_factory=list)
    tool_call_deltas: list[ToolCallStreamDelta] = field(default_factory=list)
    stopped: bool = False


def _longest_prefix_suffix_len(text: str, candidates: tuple[str, ...]) -> int:
    """Return length of longest suffix of `text` that is a strict prefix of any candidate."""
    best = 0
    for cand in candidates:
        max_k = min(len(text), len(cand) - 1)
        for k in range(max_k, best, -1):
            if text.endswith(cand[:k]):
                best = k
                break
    return best


_XML_PARAM_STOP_RE = re.compile(
    r"</parameter\s*>|<parameter(?:\s*=|\s+name\s*=)|</function\s*>|</tool_call>|"
    r"</tool>",
    re.IGNORECASE,
)
_XML_PARAM_STOP_LITERAL_PREFIXES = (
    "</parameter>",
    "<parameter=",
    "</function>",
    "</tool_call>",
    "</tool>",
)
_XML_PARAM_STOP_PARTIAL_RE = re.compile(
    r"^(?:"
    r"</parameter\s*"
    r"|<parameter(?:\s+(?:n(?:a(?:m(?:e\s*)?)?)?)?)?"
    r"|</function\s*"
    r")$",
    re.IGNORECASE,
)
_XML_FUNC_CLOSE_OR_END_RE = re.compile(
    r"</function\s*>|</tool_call>|</tool>",
    re.IGNORECASE,
)
_XML_FUNC_CLOSE_LITERAL_PREFIXES = (
    "</function>",
    "</tool_call>",
    "</tool>",
)
_XML_FUNC_CLOSE_PARTIAL_RE = re.compile(r"^</function\s*$", re.IGNORECASE)
_XML_BETWEEN_FUNCS_LITERAL_PREFIXES = (
    "<function=",
    "</tool_call>",
    "</tool>",
)
_XML_BETWEEN_FUNCS_PARTIAL_RE = re.compile(
    r"^<function(?:(?:=|\s)[^<>]*)?$",
    re.IGNORECASE,
)


def _xml_tag_hold_len(
    text: str,
    literal_prefixes: tuple[str, ...],
    partial_re: re.Pattern[str] | None = None,
) -> int:
    """Return length of trailing suffix of `text` that may still complete an XML tag.

    Every watched XML delimiter starts with '<' and contains no other '<', so any
    incomplete trailing delimiter must begin at the final '<' in `text`.
    """
    idx = text.rfind("<")
    if idx == -1:
        return 0
    tail = text[idx:]
    lower = tail.lower()
    if any(cand.startswith(lower) for cand in literal_prefixes):
        return len(tail)
    if partial_re is not None and partial_re.fullmatch(lower):
        return len(tail)
    return 0


def _json_escape_fragment(text: str) -> str:
    if not text:
        return ""
    return json.dumps(text, ensure_ascii=False)[1:-1]


class OutputStreamParser:
    """Incrementally separates reasoning blocks, tool calls, content, and stop sequences."""

    def __init__(
        self,
        *,
        prefilled_thinking: bool = False,
        parse_tools: bool = True,
        stop_sequences: list[str] | None = None,
        tool_schemas: list[dict[str, Any]] | None = None,
        stream_xml_tool_calls: bool = False,
    ):
        self.in_thinking = prefilled_thinking
        self.in_tool_call = False
        self._strip_leading_newlines = False
        self.parse_tools = parse_tools
        self.stop_sequences = [s for s in (stop_sequences or []) if s]
        self.stream_xml_tool_calls = bool(stream_xml_tool_calls)
        self._string_tool_params = extract_string_tool_params(tool_schemas)
        self._buf = ""
        self._tool_buf = ""
        self._stopped = False

        # Incremental XML tool-call streaming state
        self._next_tool_index = 0
        self._xml_state: str | None = None
        self._xml_fn_id: str | None = None
        self._xml_fn_name: str | None = None
        self._xml_fn_index: int = 0
        self._xml_fn_args: list[str] = []
        self._xml_fn_param_count: int = 0
        self._xml_param_key: str = ""
        self._xml_param_leading_nl: bool = False
        self._xml_param_tail: str = ""
        self._xml_param_buf: list[str] = []

        self.full_content: list[str] = []
        self.full_reasoning: list[str] = []
        self.tool_calls: list[ParsedToolCall] = []
        self.truncated_tool_call: bool = False

    def feed(self, chunk: str) -> StreamDelta:
        if self._stopped or not chunk:
            return StreamDelta(stopped=self._stopped)
        self._buf += chunk
        return self._drain(final=False)

    def finish(self, *, truncated: bool = False) -> StreamDelta:
        return self._drain(final=True, truncated=truncated)

    def _emit_buffered_tool_calls(
        self, calls: list[ParsedToolCall], delta: StreamDelta
    ) -> None:
        for tc in calls:
            idx = self._next_tool_index
            self._next_tool_index += 1
            self.tool_calls.append(tc)
            delta.tool_calls.append(tc)
            delta.tool_call_deltas.append(
                ToolCallStreamDelta(
                    index=idx,
                    id=tc.id,
                    name=tc.name,
                    arguments_delta=tc.arguments,
                )
            )

    def _emit_xml_arg_chunk(self, text: str, delta: StreamDelta) -> None:
        if not text:
            return
        self._xml_fn_args.append(text)
        delta.tool_call_deltas.append(
            ToolCallStreamDelta(
                index=self._xml_fn_index,
                arguments_delta=text,
            )
        )

    def _finish_active_xml_function(self, delta: StreamDelta) -> None:
        if self._xml_fn_id is None or self._xml_fn_name is None:
            return
        self._emit_xml_arg_chunk("}", delta)
        tc = ParsedToolCall(
            id=self._xml_fn_id,
            name=self._xml_fn_name,
            arguments="".join(self._xml_fn_args),
        )
        self.tool_calls.append(tc)
        delta.tool_calls.append(tc)
        self._xml_fn_id = None
        self._xml_fn_name = None
        self._xml_fn_args = []
        self._xml_fn_param_count = 0

    def _reset_xml_state(self) -> None:
        self._xml_state = None
        self._xml_fn_id = None
        self._xml_fn_name = None
        self._xml_fn_args = []
        self._xml_fn_param_count = 0
        self._xml_param_key = ""
        self._xml_param_leading_nl = False
        self._xml_param_tail = ""
        self._xml_param_buf = []

    def _flush_xml_string_param_close(
        self, trailing_text: str, delta: StreamDelta
    ) -> None:
        combined = self._xml_param_tail + trailing_text
        self._xml_param_tail = ""
        if self._xml_param_leading_nl:
            if combined.startswith("\r\n"):
                combined = combined[2:]
            elif combined.startswith("\n"):
                combined = combined[1:]
            self._xml_param_leading_nl = False
        if combined.endswith("\r\n"):
            combined = combined[:-2]
        elif combined.endswith("\n"):
            combined = combined[:-1]
        escaped = _json_escape_fragment(combined)
        self._emit_xml_arg_chunk(escaped + '"', delta)
        self._xml_fn_param_count += 1
        self._xml_param_key = ""

    def _flush_xml_buffered_param_close(
        self, trailing_text: str, delta: StreamDelta
    ) -> None:
        if trailing_text:
            self._xml_param_buf.append(trailing_text)
        raw_val = "".join(self._xml_param_buf)
        self._xml_param_buf = []
        parsed_val = _parse_xml_param_value(raw_val)
        encoded = json.dumps(parsed_val, ensure_ascii=False)
        self._emit_xml_arg_chunk(encoded, delta)
        self._xml_fn_param_count += 1
        self._xml_param_key = ""

    def _drain_xml_tool_call(
        self, *, final: bool, truncated: bool, delta: StreamDelta
    ) -> bool:
        """Process `self._buf` while `self.in_tool_call` with incremental XML streaming.

        Returns True if the outer `_drain` loop should `continue` (e.g. tool call closed
        or switched to buffered mode with remaining text), or False to `break` and wait
        for more input.
        """
        while True:
            state = self._xml_state

            if state == "detect":
                stripped = self._buf.lstrip()
                if not stripped:
                    if final:
                        if truncated:
                            self.truncated_tool_call = True
                        raw = f"{_TOOL_OPEN_TAG}{self._buf}"
                        self._buf = ""
                        self.in_tool_call = False
                        self._reset_xml_state()
                        self.full_content.append(raw)
                        delta.content += raw
                        return False
                    return False

                lower = stripped.lower()
                # Check if closed immediately with empty body
                close_pos, close_tag = self._find_first(stripped, _TOOL_CLOSE_TAGS)
                if close_pos == 0:
                    raw = f"{_TOOL_OPEN_TAG}{self._buf[: len(self._buf) - len(stripped) + len(close_tag)]}"
                    self._buf = stripped[len(close_tag) :]
                    self.in_tool_call = False
                    self._reset_xml_state()
                    self.full_content.append(raw)
                    delta.content += raw
                    return True

                # Only stream native <function=...> / <function name=...> blocks
                # (also tolerating a dropped leading '<' like `function=bash>` from W4A8 models).
                # JSON objects/arrays and <function-name> variants fall back to buffered parsing.
                fn_prefix = (
                    "<function"
                    if lower.startswith("<function")
                    else ("function" if lower.startswith("function") else None)
                )
                if fn_prefix is not None:
                    if len(stripped) < len(fn_prefix) + 1:
                        if final:
                            if truncated:
                                self.truncated_tool_call = True
                                raw = f"{_TOOL_OPEN_TAG}{self._buf}"
                                self._buf = ""
                                self.in_tool_call = False
                                self._reset_xml_state()
                                self.full_content.append(raw)
                                delta.content += raw
                                return False
                            self._xml_state = "buffered"
                            return True
                        return False
                    next_ch = lower[len(fn_prefix)]
                    if next_ch not in ("=", " ", "\t", "\n", "\r"):
                        self._xml_state = "buffered"
                        return True
                    gt_pos = stripped.find(">")
                    if gt_pos == -1:
                        if final:
                            if truncated:
                                self.truncated_tool_call = True
                                raw = f"{_TOOL_OPEN_TAG}{self._buf}"
                                self._buf = ""
                                self.in_tool_call = False
                                self._reset_xml_state()
                                self.full_content.append(raw)
                                delta.content += raw
                                return False
                            self._xml_state = "buffered"
                            return True
                        return False
                    m = _XML_FUNC_OPEN_LENIENT_RE.match(stripped)
                    if not m:
                        self._xml_state = "buffered"
                        return True
                    fn_name = m.group(1).strip()
                    if not fn_name:
                        self._xml_state = "buffered"
                        return True
                    self._buf = stripped[m.end() :]
                    self._xml_fn_id = _make_tool_call_id()
                    self._xml_fn_name = fn_name
                    self._xml_fn_index = self._next_tool_index
                    self._next_tool_index += 1
                    self._xml_fn_args = ["{"]
                    self._xml_fn_param_count = 0
                    delta.tool_call_deltas.append(
                        ToolCallStreamDelta(
                            index=self._xml_fn_index,
                            id=self._xml_fn_id,
                            name=fn_name,
                            arguments_delta="{",
                        )
                    )
                    self._xml_state = "in_func"
                    continue

                if (
                    "<function".startswith(lower) or "function".startswith(lower)
                ) and not final:
                    return False

                # Not an XML <function=...> call (e.g. JSON {...} or [...]); buffer normally.
                self._xml_state = "buffered"
                return True

            if state == "in_func":
                stripped = self._buf.lstrip()
                if not stripped:
                    if final:
                        self._buf = ""
                        if truncated:
                            self.truncated_tool_call = True
                        else:
                            self._finish_active_xml_function(delta)
                        self.in_tool_call = False
                        self._reset_xml_state()
                        return False
                    self._buf = ""
                    return False

                lower = stripped.lower()
                # Check </function>
                m_close_fn = _XML_FUNC_CLOSE_RE.match(stripped)
                if m_close_fn:
                    self._buf = stripped[m_close_fn.end() :]
                    self._finish_active_xml_function(delta)
                    self._xml_state = "between_funcs"
                    continue
                if (
                    "</function".startswith(lower)
                    or _XML_FUNC_CLOSE_PARTIAL_RE.fullmatch(lower)
                ) and not final:
                    self._buf = stripped
                    return False

                # Check </tool_call> or </tool> directly (missing </function>)
                tc_close_pos, tc_close_tag = self._find_first(
                    stripped, _TOOL_CLOSE_TAGS
                )
                if tc_close_pos == 0:
                    self._buf = stripped[len(tc_close_tag) :]
                    self._finish_active_xml_function(delta)
                    self.in_tool_call = False
                    self._reset_xml_state()
                    return True
                if any(tag.startswith(lower) for tag in _TOOL_CLOSE_TAGS) and not final:
                    self._buf = stripped
                    return False

                # Check <parameter=...> (also tolerating dropped leading '<' like `parameter=command>`)
                param_prefix = (
                    "<parameter"
                    if lower.startswith("<parameter")
                    else ("parameter" if lower.startswith("parameter") else None)
                )
                if param_prefix is not None:
                    gt_pos = stripped.find(">")
                    if gt_pos == -1:
                        if final:
                            self._buf = ""
                            if truncated:
                                self.truncated_tool_call = True
                            else:
                                self._finish_active_xml_function(delta)
                            self.in_tool_call = False
                            self._reset_xml_state()
                            return False
                        self._buf = stripped
                        return False
                    m_param = _XML_PARAM_OPEN_LENIENT_RE.match(stripped)
                    if m_param:
                        key = m_param.group(1).strip()
                        self._buf = stripped[m_param.end() :]
                        sep = "," if self._xml_fn_param_count > 0 else ""
                        is_str = key in self._string_tool_params.get(
                            self._xml_fn_name or "", ()
                        )
                        prefix = f"{sep}{json.dumps(key, ensure_ascii=False)}:"
                        if is_str:
                            self._emit_xml_arg_chunk(prefix + '"', delta)
                            self._xml_param_key = key
                            self._xml_param_leading_nl = True
                            self._xml_param_tail = ""
                            self._xml_state = "in_str_param"
                        else:
                            self._emit_xml_arg_chunk(prefix, delta)
                            self._xml_param_key = key
                            self._xml_param_buf = []
                            self._xml_state = "in_buf_param"
                        continue
                    # e.g. <parameters>{...}</parameters> wrapper
                    if self._xml_fn_param_count == 0:
                        self._buf = stripped
                        self._xml_param_buf = []
                        self._xml_state = "in_func_fallback"
                        continue
                elif (
                    "<parameter".startswith(lower) or "parameter".startswith(lower)
                ) and not final:
                    self._buf = stripped
                    return False

                # Hybrid JSON body directly inside <function=...> (no <parameter> seen yet)
                if self._xml_fn_param_count == 0:
                    self._buf = stripped
                    self._xml_param_buf = []
                    self._xml_state = "in_func_fallback"
                    continue

                # Stray text after parameters before </function> or </tool_call>: skip to next tag
                m_next = _XML_PARAM_STOP_RE.search(stripped)
                if m_next:
                    self._buf = stripped[m_next.start() :]
                    continue
                if final:
                    self._buf = ""
                    if truncated:
                        self.truncated_tool_call = True
                    else:
                        self._finish_active_xml_function(delta)
                    self.in_tool_call = False
                    self._reset_xml_state()
                    return False
                hold = _xml_tag_hold_len(
                    stripped,
                    _XML_PARAM_STOP_LITERAL_PREFIXES,
                    _XML_PARAM_STOP_PARTIAL_RE,
                )
                self._buf = stripped[len(stripped) - hold :] if hold else ""
                return False

            if state == "in_func_fallback":
                m_end = _XML_FUNC_CLOSE_OR_END_RE.search(self._buf)
                if m_end:
                    self._xml_param_buf.append(self._buf[: m_end.start()])
                    end_text = m_end.group(0)
                    self._buf = self._buf[m_end.end() :]
                    args_dict = _parse_xml_function_args("".join(self._xml_param_buf))
                    self._xml_param_buf = []
                    args_json = json.dumps(args_dict, ensure_ascii=False)
                    # Leading "{" was already emitted on <function=...>.
                    rest = args_json[1:] if args_json.startswith("{") else "}"
                    if rest:
                        self._emit_xml_arg_chunk(rest, delta)
                    tc = ParsedToolCall(
                        id=self._xml_fn_id or _make_tool_call_id(),
                        name=self._xml_fn_name or "",
                        arguments="".join(self._xml_fn_args),
                    )
                    self.tool_calls.append(tc)
                    delta.tool_calls.append(tc)
                    self._xml_fn_id = None
                    self._xml_fn_name = None
                    self._xml_fn_args = []
                    self._xml_fn_param_count = 0
                    if end_text.lower().startswith("</function"):
                        self._xml_state = "between_funcs"
                        continue
                    self.in_tool_call = False
                    self._reset_xml_state()
                    return True
                if final:
                    if truncated:
                        self.truncated_tool_call = True
                        self._buf = ""
                        self.in_tool_call = False
                        self._reset_xml_state()
                        return False
                    self._xml_param_buf.append(self._buf)
                    self._buf = ""
                    args_dict = _parse_xml_function_args("".join(self._xml_param_buf))
                    self._xml_param_buf = []
                    args_json = json.dumps(args_dict, ensure_ascii=False)
                    rest = args_json[1:] if args_json.startswith("{") else "}"
                    if rest:
                        self._emit_xml_arg_chunk(rest, delta)
                    tc = ParsedToolCall(
                        id=self._xml_fn_id or _make_tool_call_id(),
                        name=self._xml_fn_name or "",
                        arguments="".join(self._xml_fn_args),
                    )
                    self.tool_calls.append(tc)
                    delta.tool_calls.append(tc)
                    self.in_tool_call = False
                    self._reset_xml_state()
                    return False
                hold = _xml_tag_hold_len(
                    self._buf,
                    _XML_FUNC_CLOSE_LITERAL_PREFIXES,
                    _XML_FUNC_CLOSE_PARTIAL_RE,
                )
                emit_len = len(self._buf) - hold
                if emit_len > 0:
                    self._xml_param_buf.append(self._buf[:emit_len])
                    self._buf = self._buf[emit_len:]
                return False

            if state == "in_str_param":
                if self._xml_param_leading_nl:
                    if not self._buf:
                        if final:
                            if truncated:
                                self.truncated_tool_call = True
                            else:
                                self._flush_xml_string_param_close("", delta)
                                self._finish_active_xml_function(delta)
                            self.in_tool_call = False
                            self._reset_xml_state()
                        return False
                    if self._buf == "\r" and not final:
                        return False
                    if self._buf.startswith("\r\n"):
                        self._buf = self._buf[2:]
                    elif self._buf.startswith("\n"):
                        self._buf = self._buf[1:]
                    self._xml_param_leading_nl = False

                m_stop = _XML_PARAM_STOP_RE.search(self._buf)
                if m_stop:
                    before = self._buf[: m_stop.start()]
                    tag_text = m_stop.group(0)
                    if tag_text.lower().startswith("</parameter"):
                        self._buf = self._buf[m_stop.end() :]
                    else:
                        # Unclosed parameter before next <parameter>, </function>, or </tool_call>
                        self._buf = self._buf[m_stop.start() :]
                    self._flush_xml_string_param_close(before, delta)
                    self._xml_state = "in_func"
                    continue

                if final:
                    remaining = self._buf
                    self._buf = ""
                    if truncated:
                        self.truncated_tool_call = True
                    else:
                        self._flush_xml_string_param_close(remaining, delta)
                        self._finish_active_xml_function(delta)
                    self.in_tool_call = False
                    self._reset_xml_state()
                    return False

                hold = _xml_tag_hold_len(
                    self._buf,
                    _XML_PARAM_STOP_LITERAL_PREFIXES,
                    _XML_PARAM_STOP_PARTIAL_RE,
                )
                safe_len = len(self._buf) - hold
                if safe_len > 0:
                    combined = self._xml_param_tail + self._buf[:safe_len]
                    self._buf = self._buf[safe_len:]
                    # Hold at most one trailing boundary newline (\r\n or \n) or lone \r
                    # so we strip it cleanly if </parameter> immediately follows.
                    if combined.endswith("\r\n"):
                        emit_part, self._xml_param_tail = combined[:-2], "\r\n"
                    elif combined.endswith("\n") or combined.endswith("\r"):
                        emit_part, self._xml_param_tail = combined[:-1], combined[-1:]
                    else:
                        emit_part, self._xml_param_tail = combined, ""
                    if emit_part:
                        self._emit_xml_arg_chunk(
                            _json_escape_fragment(emit_part), delta
                        )
                return False

            if state == "in_buf_param":
                m_stop = _XML_PARAM_STOP_RE.search(self._buf)
                if m_stop:
                    before = self._buf[: m_stop.start()]
                    tag_text = m_stop.group(0)
                    if tag_text.lower().startswith("</parameter"):
                        self._buf = self._buf[m_stop.end() :]
                    else:
                        self._buf = self._buf[m_stop.start() :]
                    self._flush_xml_buffered_param_close(before, delta)
                    self._xml_state = "in_func"
                    continue

                if final:
                    remaining = self._buf
                    self._buf = ""
                    if truncated:
                        self.truncated_tool_call = True
                    else:
                        self._flush_xml_buffered_param_close(remaining, delta)
                        self._finish_active_xml_function(delta)
                    self.in_tool_call = False
                    self._reset_xml_state()
                    return False

                hold = _xml_tag_hold_len(
                    self._buf,
                    _XML_PARAM_STOP_LITERAL_PREFIXES,
                    _XML_PARAM_STOP_PARTIAL_RE,
                )
                emit_len = len(self._buf) - hold
                if emit_len > 0:
                    self._xml_param_buf.append(self._buf[:emit_len])
                    self._buf = self._buf[emit_len:]
                return False

            if state == "between_funcs":
                stripped = self._buf.lstrip()
                if not stripped:
                    if final:
                        self._buf = ""
                        self.in_tool_call = False
                        self._reset_xml_state()
                        return False
                    self._buf = ""
                    return False

                lower = stripped.lower()
                tc_close_pos, tc_close_tag = self._find_first(
                    stripped, _TOOL_CLOSE_TAGS
                )
                if tc_close_pos == 0:
                    self._buf = stripped[len(tc_close_tag) :]
                    self.in_tool_call = False
                    self._reset_xml_state()
                    return True
                if any(tag.startswith(lower) for tag in _TOOL_CLOSE_TAGS) and not final:
                    self._buf = stripped
                    return False

                # Another <function=...> block inside the same <tool_call>
                # (also tolerating dropped leading '<' like `function=bash>`)
                fn_prefix = (
                    "<function"
                    if lower.startswith("<function")
                    else ("function" if lower.startswith("function") else None)
                )
                if fn_prefix is not None:
                    gt_pos = stripped.find(">")
                    if gt_pos == -1:
                        if final:
                            if truncated:
                                self.truncated_tool_call = True
                            self._buf = ""
                            self.in_tool_call = False
                            self._reset_xml_state()
                            return False
                        self._buf = stripped
                        return False
                    m = _XML_FUNC_OPEN_LENIENT_RE.match(stripped)
                    if m and m.group(1).strip():
                        fn_name = m.group(1).strip()
                        self._buf = stripped[m.end() :]
                        self._xml_fn_id = _make_tool_call_id()
                        self._xml_fn_name = fn_name
                        self._xml_fn_index = self._next_tool_index
                        self._next_tool_index += 1
                        self._xml_fn_args = ["{"]
                        self._xml_fn_param_count = 0
                        delta.tool_call_deltas.append(
                            ToolCallStreamDelta(
                                index=self._xml_fn_index,
                                id=self._xml_fn_id,
                                name=fn_name,
                                arguments_delta="{",
                            )
                        )
                        self._xml_state = "in_func"
                        continue
                elif (
                    "<function".startswith(lower) or "function".startswith(lower)
                ) and not final:
                    self._buf = stripped
                    return False

                # Skip stray text until next </tool_call> or <function
                m_fn = _XML_FUNC_OPEN_RE.search(stripped)
                next_pos: int | None = tc_close_pos
                if m_fn is not None and (next_pos is None or m_fn.start() < next_pos):
                    next_pos = m_fn.start()
                if next_pos is not None:
                    self._buf = stripped[next_pos:]
                    continue
                if final:
                    if truncated and stripped:
                        self.truncated_tool_call = True
                    self._buf = ""
                    self.in_tool_call = False
                    self._reset_xml_state()
                    return False
                hold = _xml_tag_hold_len(
                    stripped,
                    _XML_BETWEEN_FUNCS_LITERAL_PREFIXES,
                    _XML_BETWEEN_FUNCS_PARTIAL_RE,
                )
                self._buf = stripped[len(stripped) - hold :] if hold else ""
                return False

            return True

    def _drain(self, *, final: bool, truncated: bool = False) -> StreamDelta:
        delta = StreamDelta()
        while self._buf or (final and self.in_tool_call):
            # 1. Check stop sequences first (outside tool call buffering or anywhere)
            if self.stop_sequences and not self._stopped and self._buf:
                stop_idx = None
                for seq in self.stop_sequences:
                    pos = self._buf.find(seq)
                    if pos != -1 and (stop_idx is None or pos < stop_idx):
                        stop_idx = pos
                if stop_idx is not None:
                    self._buf = self._buf[:stop_idx]
                    self._stopped = True
                    delta.stopped = True
                    final = True
                    if not self._buf and not self.in_tool_call:
                        break

            if self.in_tool_call:
                if (
                    self.stream_xml_tool_calls
                    and self._xml_state is not None
                    and self._xml_state != "buffered"
                ):
                    should_continue = self._drain_xml_tool_call(
                        final=final, truncated=truncated, delta=delta
                    )
                    if should_continue:
                        continue
                    break

                close_pos, close_tag = self._find_first(self._buf, _TOOL_CLOSE_TAGS)
                if close_pos is not None:
                    self._tool_buf += self._buf[:close_pos]
                    self._buf = self._buf[close_pos + len(close_tag) :]
                    self.in_tool_call = False
                    self._reset_xml_state()
                    parsed_calls = parse_tool_calls(self._tool_buf)
                    if parsed_calls:
                        self._emit_buffered_tool_calls(parsed_calls, delta)
                    else:
                        # Unparseable block: fall back to emitting raw content
                        raw = f"{_TOOL_OPEN_TAG}{self._tool_buf}{close_tag}"
                        self.full_content.append(raw)
                        delta.content += raw
                    self._tool_buf = ""
                    continue
                if final:
                    # Unterminated tool call at end of stream: when cut off by max_tokens
                    # (truncated=True), do not synthetically execute a partial tool call.
                    self._tool_buf += self._buf
                    self._buf = ""
                    self.in_tool_call = False
                    self._reset_xml_state()
                    if truncated:
                        self.truncated_tool_call = True
                        raw = f"{_TOOL_OPEN_TAG}{self._tool_buf}"
                        self.full_content.append(raw)
                        delta.content += raw
                    else:
                        parsed_calls = parse_tool_calls(self._tool_buf)
                        if parsed_calls:
                            self._emit_buffered_tool_calls(parsed_calls, delta)
                        else:
                            raw = f"{_TOOL_OPEN_TAG}{self._tool_buf}"
                            self.full_content.append(raw)
                            delta.content += raw
                    self._tool_buf = ""
                    break
                hold = _longest_prefix_suffix_len(self._buf, _TOOL_CLOSE_TAGS)
                emit_len = len(self._buf) - hold
                if emit_len > 0:
                    self._tool_buf += self._buf[:emit_len]
                    self._buf = self._buf[emit_len:]
                break

            if self.in_thinking:
                close_pos, close_tag = self._find_first(self._buf, _THINK_CLOSE_TAGS)
                if close_pos is not None:
                    part = self._buf[:close_pos]
                    if part:
                        self.full_reasoning.append(part)
                        delta.reasoning_content += part
                    self._buf = self._buf[close_pos + len(close_tag) :]
                    # Strip leading newlines right after </think> (across chunk boundaries too)
                    self._strip_leading_newlines = True
                    self.in_thinking = False
                    continue
                if final:
                    part = self._buf
                    self._buf = ""
                    if part:
                        self.full_reasoning.append(part)
                        delta.reasoning_content += part
                    break
                candidates = _THINK_CLOSE_TAGS + tuple(self.stop_sequences)
                hold = _longest_prefix_suffix_len(self._buf, candidates)
                emit_len = len(self._buf) - hold
                if emit_len > 0:
                    part = self._buf[:emit_len]
                    self.full_reasoning.append(part)
                    delta.reasoning_content += part
                    self._buf = self._buf[emit_len:]
                break

            # Normal content mode: drop leading newlines immediately after </think>
            if self._strip_leading_newlines:
                self._buf = self._buf.lstrip("\r\n")
                if not self._buf:
                    break
                self._strip_leading_newlines = False

            # Watch for <think> or <tool_call>
            watch_tags = _THINK_OPEN_TAGS + (
                (_TOOL_OPEN_TAG,) if self.parse_tools else ()
            )
            tag_pos, matched_tag = self._find_first(self._buf, watch_tags)
            if tag_pos is not None:
                before = self._buf[:tag_pos]
                if before:
                    self.full_content.append(before)
                    delta.content += before
                self._buf = self._buf[tag_pos + len(matched_tag) :]
                if matched_tag == _TOOL_OPEN_TAG:
                    self.in_tool_call = True
                    self._tool_buf = ""
                    self._xml_state = "detect" if self.stream_xml_tool_calls else None
                else:
                    self.in_thinking = True
                continue

            if final:
                part = self._buf
                self._buf = ""
                if part:
                    self.full_content.append(part)
                    delta.content += part
                break

            candidates = watch_tags + tuple(self.stop_sequences)
            hold = _longest_prefix_suffix_len(self._buf, candidates)
            emit_len = len(self._buf) - hold
            if emit_len > 0:
                part = self._buf[:emit_len]
                self.full_content.append(part)
                delta.content += part
                self._buf = self._buf[emit_len:]
            break

        return delta

    @staticmethod
    def _find_first(text: str, tags: tuple[str, ...]) -> tuple[int | None, str]:
        best_pos: int | None = None
        best_tag = ""
        for tag in tags:
            pos = text.find(tag)
            if pos != -1 and (
                best_pos is None
                or pos < best_pos
                or (pos == best_pos and len(tag) > len(best_tag))
            ):
                best_pos = pos
                best_tag = tag
        return best_pos, best_tag

    @property
    def content_text(self) -> str:
        return (
            "".join(self.full_content).strip()
            if self.tool_calls
            else "".join(self.full_content)
        )

    @property
    def reasoning_text(self) -> str:
        return "".join(self.full_reasoning).strip()
