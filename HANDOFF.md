# HANDOFF — где остановились

Обновлено: 17.12.2026 (вечер).

## Состояние

- `main` = `be82e29` (часы публикации + алерт при падении; 12.12).
- **Поверх `main` в рабочем дереве — этапы 0–3 и начало этапа 4 (17.12, ещё не закоммичено):**
  CI на PR, `digest/policy/` (темы, голоса, фильтры, отбор), разрезанные модули
  (`links`/`clusters`/`pipeline`/`compose/`/`people/`), режим объяснений
  (`digest/explain.py`, `tools/explain.py`, `main.py --explain`), адаптеры источников
  (`digest/sources.py`, `news.SOURCE_FETCHERS`). Поведение отбора не менялось.
- Тесты: **546**, все зелёные (`py -3 -m unittest discover -s tests`). `pyflakes` чистый
  (`main.py nav.py digest tools tests`). 14 регрессионных снимков зелёные.
- Расписание держат «часы» `digest_clock.yml` (окно **09:45 МСК**, `workflow_call` в
  `daily_post.yml`, relay). У `daily_post.yml` своего `schedule` нет; внешний cron не нужен.
- Недельный выпуск пока ручной: `gh workflow run digest_clock.yml -f target=19:00 -f weekly=true`.
- Ветка `state`: `state.json`, `archive.jsonl`, `nav_state.json`.

## Что сделано (17.12)

- **Этап 0.** `.github/workflows/ci.yml`: `pull_request`, push в `main`, ручной запуск;
  Python 3.11, pyflakes + `unittest discover`, только чтение, без секретов. `HANDOFF.md`
  сжат, `RUNBOOK.md`/`AGENTS.md`/`README.md` актуализированы.
- **Этап 1 — политика в `digest/policy/`.**
  - `themes.py`: 17 базовых правил темы, поправки (`cap.russian`, `cap.rumor`, `cap.reprint`,
    `cap.box_office_daily`, `cap.repeat_trailer`), `week_rating` (`weekly.critics`); `RuleHit`,
    `ThemeVerdict`, `rate_story`, реестры `BASE_RULES`/`CAP_RULES`/`WEEKLY_RULES`/`RULE_IDS`.
  - `voices.py`: `story_origin`, `is_reprint`, `voice_map`, `independent_voices`,
    `confirmation_score`.
  - `filters.py`: `screen_text` → `FilterHit(rule, reason, group)`, 10 правил (`FILTER_RULES`);
    `digest/filters.py` — реэкспорт; `news.py` зовёт один `screen_text` в каналах и RSS.
  - `selection.py`: `SelectionState.try_add` → `SelectionRejection`, 8 правил
    (`SELECTION_RULES`), `state.rejections` хранит последний отказ по кандидату.
  - Сверка со старым кодом из git: темы — 1215 строк / 0 расхождений; фильтры — 1217 строк /
    0 расхождений; отбор — 120 случайных наборов кластеров / 0 расхождений.
- **Этап 2 — модули разрезаны (поведение и старые имена сохранены).**
  - `digest/ranking.py` (606) → `digest/links.py` (180: ссылки) + `digest/clusters.py`
    (кластеры, представитель, вес, `selection_profile`, `select_top_clusters`,
    `selection_report`) + фасад `ranking.py` (104).
  - `main.py` (448) → CLI на 72 строки; сценарий дня и недели — `digest/pipeline.py`
    (`run_daily`, `run_weekly`).
  - `digest/compose.py` (1104) → пакет `digest/compose/`: `texts`, `budget`, `links`, `render`,
    `prompt`, `validate`, `llm`, `__init__` (`generate_digest_text` + реэкспорт всех 84 имён).
  - `digest/people.py` (1288) → пакет `digest/people/`: `display`, `films`, `tmdb`,
    `candidates`, `select`, `__init__` (87 экспортов).
  - Тесты подменяют функции в подмодулях, где они вызываются: `digest.compose.llm.post_request`
    / `.time.sleep`, `digest.people.tmdb.get_json`, `digest.people.select.*`. Старые точки входа
    (`digest.compose.call_gemini`, `digest.people.get_birthday_actors`, `main.<имя>`) работают.
- **Этап 3 — объяснения.**
  - `digest/explain.py`: `theme_record` (тема + `hits` with `before/after`), `filter_record`,
    `explain_text`, `build_report`, `write_report`.
  - `tools/explain.py`: офлайн-разбор текста без сети и ключей (`--weekly`, `--json`, stdin).
  - `main.py --explain` / `EXPLAIN=true`: dry-run + `explain-<дата>.json` (`EXPLAIN_PATH`),
    по каждому кандидату: `text`, `channel`, `weight`, `theme`, `theme_rules`, `selected`,
    `rule`, `reason`; не рассмотренные из-за лимита — `select.limit_full`.
  - Тесты: `test_policy.py` (23), `test_policy_filters.py` (6), `test_policy_selection.py` (13),
    `test_explain.py` (12), `test_ci_workflow.py` (4), `test_sources.py` (5).
- **Этап 4 — начало.** `digest/sources.py`: `Source(kind, url, label)`, `build_sources(cfg)`,
  `channel_label`, `rss_label`; в `news.py` — реестр `SOURCE_FETCHERS` (`channel`, `rss`),
  `get_top_channel_news` грузит источники через реестр. Новый вид источника = загрузчик в
  формате `fetch_x(cfg, url, now_utc, cutoff) -> (posts, stats)` + запись в `SOURCE_FETCHERS`;
  конвейер (кластеры, темы, фильтры, отбор) от вида источника не зависит.

## Дальше

1. **Закоммитить и провести через правила:** ветка → dry-run `daily_post.yml` на ветке
   (`{"ref":"<ветка>","inputs":{"dry_run":"true","force":"true"}}`) → push/merge.
   Проверить, что CI на PR стартует зелёным. Правки только документации можно пушить без dry-run.
2. **Этап 4, остаток:**
   - **Рубрики как секции поста:** `compose/render.py` собирает заголовок, новости, именинников,
     премьеры одним `build_digest`. Выделить секции (`news_section`, `people_section`,
     `premieres_section`) с общим контрактом (текст + бюджет), чтобы новая рубрика была новым
     модулем и регистрацией, а не правкой `build_digest`; тексты постов должны совпасть
     побайтово (регрессионные снимки + тесты `compose`).
   - **Группировка `Config`:** сейчас плоский dataclass из 26 полей. Разбить на секции
     (`telegram`, `llm`, `thresholds`, `sources`, `runtime`) с сохранением env-переменных и
     прежнего доступа `cfg.<поле>` (property-алиасы на время перехода).
   - **Пороги рядом с правилами:** `MIN_NEWS_WEIGHT`, `MAX_TRAILERS_PER_POST`, `OPINION_MIN_WEIGHT`
     и т.п. — либо в `policy`, либо в `Config.thresholds`, без дублирования чисел.
   - **Объяснение до отбора:** сейчас `explain-<дата>.json` содержит кандидатов, дошедших до
     отбора (кластеры). Отсеянные фильтрами/дублями посты видны только в логах и через
     `tools/explain.py` по тексту; можно собирать их `FilterHit` в тот же отчёт.
3. **Идеи после этапа 4:** «теневой» прогон нового правила на последних снимках архива
   (что изменилось бы в отборе), петля обратной связи по правкам канала (issue #4, шаги 3–4),
   JSON `run_report.json` на каждый запуск.

### Открытые вопросы продукта (ждут решения автора)

- **Смерти:** не публиковать совсем (сейчас стоп-слово в `policy/filters.py` → `SKIP_PATTERNS`)
  или понижать до 0.5?
- **Российский гейт:** явные признаки российского производства снижают тему до 1.0 и включают
  порог веса 1.4 (`RUSSIAN_NEWS_MIN_WEIGHT`). Делать гейт по производству, а не по слову
  «платформа»?
- **`force=true` в dispatch обходит `already_posted`** → ручные повторы 02.12, 03.12, 07.12,
  08.12. Запретить `force` или завести отдельный input `repost`?
- **Именинники:** голоса TMDB ставят блокбастерные эпизоды впереди культовых ролей (у Франко
  Неро «Джон Уик 2» 8-й строкой обходит «Джанго»). Сортировка по титрам меняет Миккельсена
  и Йоханссон, одобренных 22.11.
- **Недельный автозапуск (вс 19:00):** часы не умеют, внешний cron молчит; пока вручную.
- **Issue #8, «Главное за неделю»:** мем и светская хроника из архива 17.11 отсекаются только
  правилом «4–5-е места от темы 1.4». План: фильтры мема/хроники в `weekly_candidates`,
  `reprint_theme_cap` в недельной теме, регрессия на архиве 9–15.11.
- **Хрупкое место:** `MIN_NEWS_WEIGHT` нельзя поднимать выше 1.0 без пересмотра эталонов —
  на снимке 16.11 третья новость («Оскар» Гленн Клоуз и Ридли Скотту) весит 1.38.

## Полезные факты

- Dry-run дневного поста в Actions требует `force=true`, иначе сработает «сегодня уже
  публиковали». Dry-run не пишет state и архив.
- Обязательные секреты: `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `GEMINI_API_KEY`,
  `TMDB_API_KEY`; `YANDEX_*` — резерв; `TELEGRAM_ADMIN_CHAT_ID` — алерты и сводка здоровья.
- Тестовый канал — @TestArchive1198; посты нового редактора (`rich_message`) могут не иметь
  блока `text` — помечать «не разобрано».
- GitHub-запросы из песочницы — через `gh api`; `t.me` с машины недоступен, канал читается
  снимком запуска (`snapshot-<run>`).
- Файлы — LF, без BOM. Снимки `tests/regression/**` — байт в байт.
- В тестах моки ставятся на модуль, где функция **вызывается** (после разрезания пакетов это
  подмодули `compose.llm`, `people.tmdb`, `people.select`). `main.<имя>` и реэкспорты в
  `__init__.py` пакетов оставлены для совместимости.
- `opencode-lean-context/` — плагины контекста для OpenCode (к дайджесту отношения не имеют).

## Как продолжить

Прочитай `AGENTS.md` и этот файл; детали поведения и настроек — в `README.md`, порядок работы —
в `RUNBOOK.md`. Перед изменениями кода — тесты, перед push в `main` — dry-run на ветке.
