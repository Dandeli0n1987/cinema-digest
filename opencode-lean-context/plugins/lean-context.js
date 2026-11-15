// lean-context — OpenCode plugin that keeps long sessions small for models with a short window
// (made for DeepSeek V4.1 Flash: 200k context on the free model, 128k on Yandex).
//
// Install: put this file in ~/.config/opencode/plugins/ (all projects) or <project>/.opencode/plugins/.
// Restart OpenCode. Tested on OpenCode 2.3.0; it uses the V2 `session.hook("context")` hook,
// which other versions may change.//
// What it does, only in what is sent to the model (the session on disk stays intact):
// 1. Tool outputs from user turns older than the last KEEP_TURNS are sent as
//    OpenCode's own "[Old tool result content cleared]" (what its built-in prune does, but every turn
//    and without keeping 40k).
//    The model's answers, the calls it made and your messages stay, so it still knows what it found and
//    re-reads a file when it needs it again.
// 2. Reasoning of finished turns is sent empty. DeepSeek only needs the current turn's (inside its tool loop);
//    OpenCode replays all of it. Signed reasoning (Anthropic) is left alone: changing it breaks the request.
//
// Cost: the prompt cache misses once per new user message (on the tail after the newly cleared turn);
// within a turn it is untouched.
//
// Measured (OpenCode 1.19.3, DeepSeek V4.1 Flash with a 200k window, 12-turn sessions: 10 questions about a
// large Python repo + 2 edits, 2 runs each): no plugin 2/2 sessions compacted, ~80k context per request;
// this plugin alone 0 compactions, ~48k, but ~1.5x more tool calls; this plugin + the Ponytail plugin
// (github.com/DietrichGebert/ponytail) 0 compactions, ~37k, -55% tokens, same number of steps.
// Answers and edits checked equal in all three.

const KEEP_TURNS = 2 // current turn + the previous one keep their tool outputs; 1 = current turn only
// model IDs to apply to (regex); every other model is left as is.
// Matches the official DeepSeek API (deepseek-flash, deepseek-v4-pro) and the same models via Yandex.
const MODELS = /deepseek-(v4\.1-flash|v4-flash|v4-pro|flash)/
const KEEP_TOOLS = new Set(["skill"]) // instructions, not data: OpenCode's prune keeps them too
const CLEARED = "[Old tool result content cleared]"

// Signed reasoning (Anthropic and friends) cannot be edited: providers reject the request.
function signed(part) {
  const meta = part.providerMetadata
  if (!meta || typeof meta !== "object") return false
  for (const value of Object.values(meta)) {
    if (!value || typeof value !== "object") continue
    if (typeof value.signature === "string" || typeof value.reasoningSignature === "string") return true
  }
  return false
}

export default {
  id: "lean-context",

  async setup(ctx) {
    // runs right before each model request of the agent loop; `compaction` has the same event shape,
    // so the summary request gets the same savings.
    const trim = (event) => {
      if (!MODELS.test(event.model?.id ?? "")) return
      const msgs = event.messages
      if (!Array.isArray(msgs)) return

      const users = []
      for (let i = 0; i < msgs.length; i++) if (msgs[i]?.role === "user") users.push(i)
      const lastUser = users.length ? users[users.length - 1] : -1
      if (lastUser < 0) return

      const keepFrom = users.length >= KEEP_TURNS ? users[users.length - KEEP_TURNS] : 0
      for (let i = 0; i < lastUser; i++) {
        const content = msgs[i]?.content
        if (!Array.isArray(content)) continue
        for (let j = 0; j < content.length; j++) {
          const part = content[j]
          if (!part || typeof part !== "object") continue

          if (part.type === "reasoning" && typeof part.text === "string" && part.text && !signed(part)) {
            content[j] = { ...part, text: "" }
            continue
          }

          if (part.type === "tool-result" && i < keepFrom && !KEEP_TOOLS.has(part.name)) {
            const result = part.result
            if (!result || result.type !== "text" || typeof result.value !== "string") continue
            if (result.value === CLEARED) continue
            content[j] = { ...part, result: { ...result, value: CLEARED } }
          }
        }
      }
    }

    await ctx.session.hook("context", trim)
    await ctx.session.hook("compaction", trim)
  },
}
