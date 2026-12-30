/**
 * RKLLM / Mind2 local-model extension for Pi Coding Agent.
 *
 * Tuned for `Qwen/Qwen3.5-4B` (W8A8) running on RK3588 / Jolla Mind2 via
 * `rkllm serve`. Activates only when the active model's provider matches
 * `RKLLM_PI_PROVIDERS` (default: "mind2,rkllm", case-insensitive):
 *
 * 1. Trims Pi's built-in `<docs>` harness reference (~250 tokens) from the
 *    system prompt and appends concise small-model coding rules tuned for
 *    4B NPU models (small focused modules under ~120 lines, relative paths,
 *    prefer `write` over brittle `edit` on short files, no `<script>` tags in
 *    `.js` files, built-in `assert` over Mocha/Jest, `node --check`).
 * 2. Forces clean coding sampling when thinking is `"off"` (`repeat_penalty: 1.0`,
 *    `presence_penalty: 0.0`, `frequency_penalty: 0.0`, `temperature: 0.6`) by
 *    checking `chat_template_kwargs.enable_thinking`, `pi.getThinkingLevel()`,
 *    and `ctx.thinkingLevel`—preventing repetition penalties from causing
 *    double-space/identifier drift (`CANVAS_ WIDTH`, `ball. x`) or dropped
 *    filename extensions.
 * 3. Protects 16K–32K local-model sessions from Pi's `max_tokens: 1` clamping
 *    deadlock by lifting severely clamped `max_tokens` when real context
 *    headroom exists and triggering compaction early once usage approaches the
 *    safety-buffer cliff.
 * 4. Sends a stable per-session `prompt_cache_key` (used by full-attention
 *    models with inline disk prompt caching; harmless on checkpointed models).
 * 5. Blocks malformed trailing-dot paths on `write`/`edit`/`read` (such as
 *    `game.` or `css/style.`), `<script>` wrappers in `.js`/`.ts` files,
 *    spacing-corrupted code writes, and stuck identical repeated tool calls.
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

function isThinkingOff(
	pi: ExtensionAPI,
	ctx: unknown,
	payload: Record<string, unknown>,
): boolean {
	const chatTemplateKwargs = payload.chat_template_kwargs as
		| Record<string, unknown>
		| undefined;
	if (chatTemplateKwargs?.enable_thinking === false) return true;
	if (chatTemplateKwargs?.enable_thinking === true) return false;
	if (payload.enable_thinking === false) return true;
	if (payload.enable_thinking === true) return false;

	const api = pi as unknown as { getThinkingLevel?: () => string | undefined };
	const apiLevel =
		typeof api.getThinkingLevel === "function" ? api.getThinkingLevel() : undefined;
	if (apiLevel !== undefined) return apiLevel === "off";

	const ctxLevel = (ctx as { thinkingLevel?: string } | undefined)?.thinkingLevel;
	if (ctxLevel !== undefined) return ctxLevel === "off";

	return true;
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

function countIdentifierSpacingGlitches(filePath: string, content: string): number {
	if (!/\.(?:m?js|ts|py|css)$/i.test(filePath)) return 0;
	let glitches = 0;
	for (const rawLine of content.split("\n")) {
		const trimmed = rawLine.trim();
		if (
			!trimmed ||
			trimmed.startsWith("//") ||
			trimmed.startsWith("/*") ||
			trimmed.startsWith("*") ||
			trimmed.startsWith("#")
		) {
			continue;
		}
		// Strip inline comments and string literals before scanning identifiers
		const codeOnly = trimmed
			.replace(/(['"`])(?:\\.|(?!\1)[^\\])*\1/g, '""')
			.replace(/\/\/.*$/, "");
		const underscoreSplits = codeOnly.match(/[A-Za-z0-9]_\s+[A-Za-z]/g);
		if (underscoreSplits) glitches += underscoreSplits.length;
		if (/\.(?:m?js|ts|py)$/i.test(filePath)) {
			const dotSplits = codeOnly.match(/\b[A-Za-z_$][\w$]*\.\s+[A-Za-z_$][\w$]*/g);
			if (dotSplits) glitches += dotSplits.length;
		}
	}
	return glitches;
}

function getContextUsageSafe(
	ctx: unknown,
): { tokens: number; contextWindow: number } | null {
	const getter = (
		ctx as {
			getContextUsage?: () =>
				| { tokens?: number | null; contextWindow?: number | null }
				| undefined;
		}
	)?.getContextUsage;
	if (typeof getter !== "function") return null;
	try {
		const usage = getter.call(ctx);
		if (
			usage &&
			typeof usage.tokens === "number" &&
			typeof usage.contextWindow === "number" &&
			usage.tokens > 0 &&
			usage.contextWindow > 0
		) {
			return { tokens: usage.tokens, contextWindow: usage.contextWindow };
		}
	} catch {
		// ignore if unavailable in this hook
	}
	return null;
}

const LOCAL_MODEL_RULES = `
<local-model-rules>
- Use relative file paths inside the current directory unless asked otherwise.
- Keep each \`write\` call focused and under ~120 lines; for multi-part apps/games, split into small modules (e.g. \`index.html\`, \`style.css\`, \`physics.js\`, \`main.js\`) instead of one large monolithic file.
- For files under ~80 lines (or after a failed \`edit\`), rewrite the whole file with \`write\` instead of retrying \`edit\`.
- Always provide the complete \`path\` (including file extension like \`.js\`, \`.css\`, \`.html\`) before \`content\`. Never wrap \`.js\` files in \`<script>\` tags.
- Do not run \`mkdir -p\` before \`write\` (\`write\` creates parent directories automatically), and do not re-run \`ls\`/\`find\`/\`pwd\` once you already know the directory contents.
- For standalone Node.js test scripts, use Node's built-in \`assert\` module (never Mocha/Jest \`describe\`/\`beforeEach\` unless a test runner is installed), and verify \`.js\` files with \`node --check <file>\`.
</local-model-rules>`.trim();

export default function rkllmLocal(pi: ExtensionAPI) {
	let lastCallKey = "";
	let repeatCount = 0;
	let autoCompactRequested = false;

	// Reset loop tracker on each new user prompt turn
	pi.on("before_agent_start", (event, ctx) => {
		if (!isRkllmProvider(ctx.model?.provider)) return;
		lastCallKey = "";
		repeatCount = 0;
		autoCompactRequested = false;

		const trimmed = event.systemPrompt
			.replace(/<docs>[\s\S]*?<\/docs>\s*/g, "")
			.trimEnd();

		return {
			systemPrompt: `${trimmed}\n\n${LOCAL_MODEL_RULES}`,
		};
	});

	// Attach per-session prompt_cache_key, clean non-thinking coding sampling,
	// and rescue 16K–32K sessions from Pi's max_tokens: 1 clamping deadlock.
	pi.on("before_provider_request", (event, ctx) => {
		if (!isRkllmProvider(ctx.model?.provider)) return;

		const payload = event.payload as Record<string, unknown>;
		const overrides: Record<string, unknown> = {
			prompt_cache_key: ctx.sessionManager.getSessionId(),
		};

		if (isThinkingOff(pi, ctx, payload)) {
			overrides.repeat_penalty = 1.0;
			overrides.presence_penalty = 0.0;
			overrides.frequency_penalty = 0.0;
			overrides.temperature = 0.6;
		}

		const usage = getContextUsageSafe(ctx);
		if (usage && usage.contextWindow <= 32768) {
			const maxField =
				typeof payload.max_completion_tokens === "number"
					? "max_completion_tokens"
					: typeof payload.max_tokens === "number"
						? "max_tokens"
						: null;
			const rawMax = maxField ? (payload[maxField] as number) : null;
			// Pi subtracts a 4096-token safety buffer and can clamp max_tokens all the
			// way down to 1 on 16K models even when 2–3K tokens of real headroom remain.
			const actualHeadroom = usage.contextWindow - usage.tokens - 512;
			if (rawMax !== null && rawMax > 0 && rawMax < 512 && actualHeadroom >= 512) {
				const rescued = Math.min(2048, actualHeadroom);
				overrides[maxField!] = rescued;
				const notify = (
					ctx as { ui?: { notify?: (msg: string, level?: string) => void } }
				).ui?.notify;
				if (typeof notify === "function") {
					notify(
						`Context near limit (${usage.tokens}/${usage.contextWindow}); lifted clamped max_tokens ${rawMax}→${rescued}. Run /compact soon.`,
						"warning",
					);
				}
			}
		}

		return { ...payload, ...overrides };
	});

	// Trigger compaction proactively on small-context local models before hitting
	// Pi's 4096-token clamp cliff (e.g. ~11.2K on a 16K window).
	pi.on("agent_end", (_event, ctx) => {
		if (!isRkllmProvider(ctx.model?.provider)) return;
		if (autoCompactRequested) return;
		const usage = getContextUsageSafe(ctx);
		if (!usage || usage.contextWindow > 32768) return;
		const safetyMargin = Math.min(5120, Math.floor(usage.contextWindow * 0.35));
		if (usage.tokens < usage.contextWindow - safetyMargin) return;

		const compact = (ctx as { compact?: () => void }).compact;
		if (typeof compact === "function") {
			autoCompactRequested = true;
			try {
				compact.call(ctx);
			} catch {
				// Fallback to warning below if compact cannot run in this context
			}
		}
	});

	// Guard against malformed trailing-dot paths, <script>-wrapped JS, spacing-corrupted
	// code writes, and stuck identical retries.
	pi.on("tool_call", (event, ctx) => {
		if (!isRkllmProvider(ctx.model?.provider)) return;

		if (isToolCallEventType("write", event)) {
			const filePath = typeof event.input.path === "string" ? event.input.path.trim() : "";
			const content = event.input.content ?? "";
			if (/\.$/.test(filePath)) {
				const ext = inferExtensionHint(content);
				const suggestion = ext
					? ` Retry with "${filePath.slice(0, -1)}${ext}".`
					: ` Retry with the full filename (e.g. ".js", ".css", ".html").`;
				return {
					block: true,
					reason: `Invalid path "${filePath}": missing file extension after the dot.${suggestion}`,
				};
			}
			if (/\.(?:m?js|ts)$/i.test(filePath) && /^\s*<script[\s>]/i.test(content)) {
				return {
					block: true,
					reason: `Invalid content for "${filePath}": do not wrap JavaScript/TypeScript inside <script> tags. Retry with plain code only.`,
				};
			}
			const spacingGlitches = countIdentifierSpacingGlitches(filePath, content);
			if (spacingGlitches >= 6) {
				return {
					block: true,
					reason: `Blocked "${filePath}": detected ${spacingGlitches} broken identifier spaces (e.g. "FOO_ BAR" or "obj. prop"). Rewrite a smaller, clean file (under ~120 lines) with valid syntax.`,
				};
			}
		} else if (
			isToolCallEventType("edit", event) ||
			isToolCallEventType("read", event)
		) {
			const filePath = typeof event.input.path === "string" ? event.input.path.trim() : "";
			if (/\.$/.test(filePath)) {
				return {
					block: true,
					reason: `Invalid path "${filePath}": missing file extension after the dot. Retry with the full filename (e.g. "${filePath.slice(0, -1)}.js").`,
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
