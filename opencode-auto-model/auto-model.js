// auto-model — OpenCode V2 plugin: route each prompt to a cheap or a paid model by how heavy it looks,
// and fall back to the paid model when the free one runs out of its usage limit.
//
// Install: ~/.config/opencode/plugins/auto-model.js (all projects) or <project>/.opencode/plugins/.
// Restart OpenCode. Uses `session.hook("prompt")` and `session.hook("retry")`, tested on 2.3.0.
//
// How it decides (edit HEAVY / HEAVY_VERB below to taste):
// - a prompt is HEAVY if it mentions files, code, tests, git, or asks to change something;
// - otherwise it is LIGHT and goes to the free model.
// The decision is per prompt, so a light question does not keep the session on the free model:
// the next heavy prompt switches back to the paid one.
//
// Safety net: if the free model answers `provider.free-limit` (HTTP 429), the request is retried
// once on the paid model in the same turn, so work never stops mid-task. After such a failure the
// free model is not offered again for FREE_COOLDOWN_MS.
//
// Only sessions on the `build` agent are routed; `free`, `think`, `reviewer` and others keep
// whatever model they were given.

const PAID = { providerID: "yandex", id: "deepseek-v4.1-flash" }
const FREE = { providerID: "opencode", id: "deepseek-v4.1-flash-free" }
const ROUTED_AGENT = "build"

// After a free-limit failure we stop offering the free model for a while: retrying a dead limit on
// every prompt only adds a failed request and a second of waiting. The window is re-armed per process.
const FREE_COOLDOWN_MS = 15 * 60 * 1000

// words that mean real work: code, files, git, or an explicit change request
const HEAVY =
  /(код|файл|проект|тест|тесты|модул|функци|класс|скрипт|конфиг|лог|ошибк|баг|git|diff|коммит|пуш|merge|ветк|workflow|action|api|sql|http|json|yaml|python|powershell|bash)/i
const HEAVY_VERB =
  /(исправ|поправ|добав|удал|переимен|перепиш|переписа|рефактор|реализ|напиши|созда|сгенерир|проверь|прогон|запус|установ|настро|почист|оптимиз|проанализ|разбер|review|отревью|найди|прочитай|посмотри|сравн|запуш|закоммит|собери)/i

function isHeavy(text) {
  const t = text.trim()
  if (!t) return false
  if (t.length > 200) return true
  return HEAVY.test(t) || HEAVY_VERB.test(t)
}

const same = (a, b) => a && b && a.providerID === b.providerID && a.id === b.id

export default {
  id: "auto-model",

  async setup(ctx) {
    let freeBlockedUntil = 0

    const current = async (sessionID) => {
      try {
        const info = await ctx.session.get({ sessionID })
        return { agent: info?.agent, model: info?.model }
      } catch {
        return { agent: undefined, model: undefined }
      }
    }

    // per-prompt routing: light -> free, heavy -> paid
    await ctx.session.hook("prompt", async (event) => {
      const sessionID = event?.sessionID
      if (!sessionID) return
      const { agent, model } = await current(sessionID)
      if (agent !== ROUTED_AGENT) return

      const light = !isHeavy(event.prompt?.text ?? "") && Date.now() >= freeBlockedUntil
      const target = light ? FREE : PAID
      if (same(model, target)) return
      try {
        await ctx.session.switchModel({ sessionID, model: target })
      } catch {
        // a failed switch must never block the prompt
      }
    })

    // the free model ran out: retry the same request on the paid one
    await ctx.session.hook("retry", async (event) => {
      const error = event?.error
      const outOfFree =
        error?.type === "provider.free-limit" ||
        (error?.status === 429 && /usage limit/i.test(error?.message ?? ""))
      if (!outOfFree || !event.sessionID) return

      const { agent, model } = await current(event.sessionID)
      if (agent !== ROUTED_AGENT || !same(model, FREE)) return

      freeBlockedUntil = Date.now() + FREE_COOLDOWN_MS
      try {
        await ctx.session.switchModel({ sessionID: event.sessionID, model: PAID })
        event.decision = { retry: true, delay: 0 }
      } catch {
        // leave OpenCode's own decision alone
      }
    })
  },
}
