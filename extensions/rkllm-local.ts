/**
 * RKLLM / Mind2 local-model extension for Pi Coding Agent.
 *
 * Tuned for `Qwen/Qwen3.5-4B` (W8A8) running on RK3588 / Jolla Mind2 via
 * `rkllm serve`. Activates only when the active model's provider matches
 * `RKLLM_PI_PROVIDERS` (default: "mind2,rkllm", case-insensitive):
 *
 * 1. Trims Pi's built-in `<docs>` harness reference (~250 tokens) from the
 *    system prompt and appends concise small-model coding rules tuned for
 *    4B NPU models (relative paths, prefer `write` over brittle `edit` on
 *    short files, built-in `assert` over Mocha/Jest, `node --check`).
 * 2. Forces clean coding sampling when thinking is `"off"` (`repeat_penalty: 1.0`,
 *    `presence_penalty: 0.0`, `frequency_penalty: 0.0`, `temperature: 0.6`),
 *    preventing repetition penalties from causing double-space drift, broken
 *    `edit` whitespace matches, or dropped filename extensions (e.g. `test_todo.`).
 * 3. Sends a stable per-session `prompt_cache_key` (used by full-attention
 *    models with inline disk prompt caching; harmless on checkpointed models).
 * 4. Blocks malformed trailing-dot `write` paths (such as `css/style.` or
 *    `test_todo.`) with a content-inferred extension hint, and breaks identical
 *    repeated tool-call loops.
 */

import { type ExtensionAPI, isToolCallEventType } from "@earendil-works/pi-coding-agent";

const DEFAULT_PROVIDERS = ["mind2", "rkllm"];

function getConfiguredProviders(): Set<string> {
	const raw = process.env.RKLLM_PI_PROVIDERS;
	const names = raw
		? raw
				.split(",")
				.map((s) => s.trim().toLowerCase())
				.filter(Boolean)
		: DEFAULT_PROVIDERS;
	return new Set(names.length > 0 ? names : DEFAULT_PROVIDERS);
}

function isRkllmProvider(provider: string | undefined): boolean {
	if (!provider) return false;
	return getConfiguredProviders().has(provider.trim().toLowerCase());
}

function inferExtensionHint(content: string): string | null {
	const sample = content.trimStart().slice(0, 400);
	if (!sample) return null;
	if (/^<!doctype\s+html|^<html[\s>]/i.test(sample)) return ".html";
	if (/^\s*[\[{]/.test(sample)) {
		try {
			JSON.parse(content);
			return ".json";
		} catch {
			// not valid JSON
		}
	}
	if (/^(?:#!\/usr\/bin\/env\s+python|from\s+\S+\s+import\s+|import\s+\w+|def\s+\w+\s*\()/m.test(sample)) {
		return ".py";
	}
	if (/(?:interface\s+\w+|type\s+\w+\s*=|:\s*(?:string|number|boolean|unknown)\b)/.test(sample)) {
		return ".ts";
	}
	if (/(?:require\(|module\.exports|export\s+(?:default|function|const)|const\s+\w+\s*=|function\s+\w+\s*\()/.test(sample)) {
		return ".js";
	}
	if (/^[.#@a-zA-Z][\w\s,.:>#~+-]*\{[^}]*:[^}]+\}/s.test(sample)) {
		return ".css";
	}
	return null;
}

const LOCAL_MODEL_RULES = `
<local-model-rules>
- Use relative file paths inside the current directory unless asked otherwise.
- Keep each \`write\` call focused and under ~120 lines; split larger apps into small modules.
- For files under ~80 lines (or after a failed \`edit\`), rewrite the whole file with \`write\` instead of retrying \`edit\`.
- Always provide the complete \`path\` (including file extension like \`.js\`, \`.css\`, \`.html\`) before \`content\`.
- Do not run \`mkdir -p\` before \`write\` (\`write\` creates parent directories automatically), and do not re-run \`ls\`/\`find\`/\`pwd\` once you already know the directory contents.
- For standalone Node.js test scripts, use Node's built-in \`assert\` module (never Mocha/Jest \`describe\`/\`beforeEach\` unless a test runner is installed), and verify \`.js\` files with \`node --check <file>\`.
</local-model-rules>`.trim();

export default function rkllmLocal(pi: ExtensionAPI) {
	let lastCallKey = "";
	let repeatCount = 0;

	// Reset loop tracker on each new user prompt turn
	pi.on("before_agent_start", (event, ctx) => {
		if (!isRkllmProvider(ctx.model?.provider)) return;
		lastCallKey = "";
		repeatCount = 0;

		const trimmed = event.systemPrompt
			.replace(/<docs>[\s\S]*?<\/docs>\s*/g, "")
			.trimEnd();

		return {
			systemPrompt: `${trimmed}\n\n${LOCAL_MODEL_RULES}`,
		};
	});

	// Attach per-session prompt_cache_key and clean non-thinking coding sampling
	pi.on("before_provider_request", (event, ctx) => {
		if (!isRkllmProvider(ctx.model?.provider)) return;

		const payload = event.payload as Record<string, unknown>;
		const overrides: Record<string, unknown> = {
			prompt_cache_key: ctx.sessionManager.getSessionId(),
		};

		if (ctx.thinkingLevel === "off") {
			overrides.repeat_penalty = 1.0;
			overrides.presence_penalty = 0.0;
			overrides.frequency_penalty = 0.0;
			overrides.temperature = 0.6;
		}

		return { ...payload, ...overrides };
	});

	// Guard against malformed trailing-dot write paths and stuck identical retries
	pi.on("tool_call", (event, ctx) => {
		if (!isRkllmProvider(ctx.model?.provider)) return;

		if (isToolCallEventType("write", event)) {
			const filePath = event.input.path.trim();
			if (/\.$/.test(filePath)) {
				const ext = inferExtensionHint(event.input.content ?? "");
				const suggestion = ext
					? ` Retry with "${filePath.slice(0, -1)}${ext}".`
					: ` Retry with the full filename (e.g. ".js", ".css", ".html").`;
				return {
					block: true,
					reason: `Invalid path "${filePath}": missing file extension after the dot.${suggestion}`,
				};
			}
		}

		const callKey = `${event.toolName}:${JSON.stringify(event.input)}`;
		if (callKey === lastCallKey) {
			repeatCount += 1;
			if (repeatCount >= 2) {
				return {
					block: true,
					reason: `Blocked repeated identical \`${event.toolName}\` call (${repeatCount + 1}x in a row). Change your approach, inspect the error, or summarize what was done instead of repeating the same tool call.`,
				};
			}
		} else {
			lastCallKey = callKey;
			repeatCount = 0;
		}
	});
}
