// lean-context — OpenCode plugin that keeps long sessions small for models with a short window
// (made for the free DeepSeek V4.1 Flash: 200k context, compaction at ~168k).
//
// Install: put this file in ~/.config/opencode/plugins/ (all projects) or <project>/.opencode/plugins/.
// Restart OpenCode. Tested on OpenCode 1.19.3; it uses the experimental `experimental.chat.messages.transform`
// hook, which other versions may change.
//
// What it does, only in what is sent to the model (the session on disk stays intact):
// 1. Tool outputs from user turns older than the last KEEP_TURNS are sent as OpenCode's own
//    "[Old tool result content cleared]" (what its built-in prune does, but every turn and without keeping 40k).
//    The model's answers, the commands it ran and your messages stay, so it still knows what it found and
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
const MODELS = /deepseek-v4\.1-flash/ // modelIDs to apply to (regex); every other model is left as is
const KEEP_TOOLS = new Set(["skill"]) // instructions, not data: OpenCode's prune keeps them too

export const LeanContext = async () => ({
  "experimental.chat.messages.transform": async (_input, output) => {
    const msgs = output.messages
    const users = []
    for (let i = 0; i < msgs.length; i++) if (msgs[i].info.role === "user") users.push(i)
    const lastUser = users.length ? users[users.length - 1] : -1
    if (lastUser < 0 || !MODELS.test(msgs[lastUser].info.model?.modelID ?? "")) return
    const keepFrom = users.length >= KEEP_TURNS ? users[users.length - KEEP_TURNS] : 0
    for (let i = 0; i < lastUser; i++) {
      const m = msgs[i]
      if (m.info.role !== "assistant") continue
      const parts = m.parts.map((p) => {
        if (p.type === "reasoning" && p.text && !p.metadata?.anthropic?.signature) return { ...p, text: "" }
        if (i < keepFrom && p.type === "tool" && p.state?.status === "completed" && !p.state.time?.compacted && !KEEP_TOOLS.has(p.tool))
          return { ...p, state: { ...p.state, time: { ...p.state.time, compacted: Date.now() } } }
        return p
      })
      if (parts.some((p, j) => p !== m.parts[j])) msgs[i] = { ...m, parts }
    }
  },
})
