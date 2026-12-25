/**
 * RKLLM / Mind2 local-model extension for Pi Coding Agent.
 *
 * Activates only when the active model's provider matches `RKLLM_PI_PROVIDERS`
 * (default: "mind2,rkllm", case-insensitive):
 *
 * 1. Trims Pi's built-in `<docs>` harness reference (~1 KB) from the system
 *    prompt and appends concise coding rules tuned for smaller local NPU models
 *    (small incremental `write` calls, complete paths, `node --check`).
 * 2. Sends a stable per-session `prompt_cache_key` so `rkllm serve`'s managed
 *    disk prompt cache keeps one up-to-date snapshot per Pi session.
 * 3. Overrides `presence_penalty: 0` and `temperature: 0.4` when thinking is
 *    `"off"`, preventing high server-side `presence_penalty` (used for thinking
 *    mode) from corrupting repeated tokens in filenames and indentation.
 * 4. Blocks `write` tool calls whose `path` ends with a trailing dot (e.g.
 *    `css/style.` or `js/sound.`) so the model retries with the full filename.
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

const LOCAL_MODEL_RULES = `
<local-model-rules>
- Keep each \`write\` call small (under ~120 lines). Split larger apps into small modules or build incrementally with \`edit\`.
- Always provide the complete \`path\` (including file extension like \`.js\`, \`.css\`, \`.html\`) before \`content\`.
- Do not run \`mkdir -p\` before \`write\` (\`write\` creates parent directories automatically), and do not run \`find\` after \`ls -la\` already showed an empty directory.
- After writing or editing a \`.js\` file, run \`node --check <file>\` via \`bash\` to catch syntax errors early.
</local-model-rules>`.trim();

export default function rkllmLocal(pi: ExtensionAPI) {
	// 1. Slim system prompt deterministically for prefix-cache stability
	pi.on("before_agent_start", (event, ctx) => {
		if (!isRkllmProvider(ctx.model?.provider)) return;

		const trimmed = event.systemPrompt
			.replace(/<docs>[\s\S]*?<\/docs>\s*/g, "")
			.trimEnd();

		return {
			systemPrompt: `${trimmed}\n\n${LOCAL_MODEL_RULES}`,
		};
	});

	// 2. Attach per-session prompt_cache_key and safe coding sampling when thinking is off
	pi.on("before_provider_request", (event, ctx) => {
		if (!isRkllmProvider(ctx.model?.provider)) return;

		const payload = event.payload as Record<string, unknown>;
		const overrides: Record<string, unknown> = {
			prompt_cache_key: ctx.sessionManager.getSessionId(),
		};

		if (ctx.thinkingLevel === "off") {
			overrides.presence_penalty = 0.0;
			overrides.temperature = 0.4;
		}

		return { ...payload, ...overrides };
	});

	// 3. Reject trailing-dot filenames (e.g. "css/style.", "js/sound.") before writing
	pi.on("tool_call", (event, ctx) => {
		if (!isRkllmProvider(ctx.model?.provider)) return;

		if (isToolCallEventType("write", event)) {
			const filePath = event.input.path.trim();
			if (/\.$/.test(filePath)) {
				return {
					block: true,
					reason: `Invalid path "${filePath}": missing file extension after the dot (e.g. ".css", ".js", ".html"). Retry with the full filename.`,
				};
			}
		}
	});
}
