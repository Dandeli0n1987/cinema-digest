# HANDOFF — где остановились

Обновлено: 26.12.2026.

## Состояние

- 26.12 фильтр `filter.ranking` отсекает топы и годовые подборки, а
  `filter.enumeration` распознаёт нумерованные списки. Одного упоминания
  IMDb, Rotten Tomatoes или Metacritic для веса рецензии недостаточно.
  Прогон против 784d9c6 на 47 снимках main и вечернем dry-run 51845184599.
  На 46 из 48 снимков состав и порядок совпали полностью. Изменился только третий
  пункт 13.12 (возвращение Ганна на съёмки вместо списка Variety) и в вечернем
  dry-run 25.12 (цифровой релиз «Отечества» вместо антитопа Metacritic).
  Утренний снимок 25.12 без изменений. 593 теста прошли, в том числе 14 эталонных
  снимков без изменений. Pyflakes без замечаний. Веса и пороги прежние.
- 25.12 уточнены значимость и разнообразие дневного выпуска. Рецензии и интервью
  распознаются и по второй фразе после нейтральной вводной. «Закрыли сериал»
  и «сериал закрыт» имеют тему 1.6. Для отмен, закрытий и снятий с графика в сумме
  два места. Повтор закрытия по одному явному названию отсеивается отдельно.
  Формула веса и пороги прежние. По сравнению с 12eaca6 на 47 снимках за 32 даты
  совпали 42 отбора, в одном 16.12 изменился порядок, в четырёх — состав.
  Дважды 16.12 вместо предположения о «Гарри Поттере» прошли рецензии на «Доктора
  Дума». 24.12 вместо интервью Руссо прошла дата релиза фильма Шьямалана, 25.12 —
  закрытия «Цитадели» и «Шугара» плюс трейлер «Мошенника». Длина подборок сохранена.
  588 тестов, включая 14 эталонных снимков без изменений. Pyflakes без замечаний.
- 24 и 25.12 по архиву state и логам отправлено по одному дайджесту в редакционный
  чат в 09:45 МСК. Запуски в 10:01 оба раза завершились без повторной отправки.
- 25.12 исправлена дедупликация оценок разных фильмов и частей, пересказов трейлеров
  и перехода от слуха к подтверждению. Для трейлера The Legend of Zelda добавлено
  явное соответствие «Легенде о Зельде». Формула веса и пороги прежние.
  Проверены 47 снимков main за 32 даты с 23.11 по 25.12 против 2aa923c.
  40 отборов совпали, 24.11 изменился только порядок, в шести изменился состав
  (25.11, 02.12, 03.12, 23.12). На обоих снимках 23.12 восстановлена оценка
  «Джуманджи», три источника трейлера объединились со ссылкой. Эталоны не менялись.
  Примеры в tests/test_dedup_2026_12_23.py.
- 23.12 уточнены фильтры каналов и RSS без изменения формулы, порогов и весов.
  Проверены 45 снимков main за 30 дат с 23.11 по 23.12. На одинаковом входе версии
  be82e29 и 11e80aa отбирают одни и те же новости. После правки изменились только
  два запуска 21.12 (шутка, некролог и реклама) и два 22.12 (смена статуса Marvel).
  Примеры и контрольные случаи в tests/test_policy_filters.py.
- Внешний резерв cron-job.org перенесён владельцем на 10:00 МСК с force=false.
- 23.12 устранена повторная отправка. С 16.12 в 09:53 МСК снова приходил
  dispatch от cron-job.org с force=true (23.12 запуск 51270255576 после часов 51266518935).
  В Actions force без dry_run пропускается, Python при отправке всегда проверяет дату.
  Общая очередь публикатора, восстановление только из state, запись даты до снимка.
- Навигация при потере состояния останавливается. Восстановить nav_state.json из истории
  ветки state. Локальный --initialize только для нового канала, в расписании его нет.
- **Ветка `refactor/policy-modules-explain` влита в `main` 19.12 (PR #18, `5efa3c5`). Этапы 0–4:**
  `81c1b4f` «Рефакторинг: политика правил, модули по швам, объяснение отбора» (этапы 0–3 +
  адаптеры источников) и `892f80a` «Этап 4: рубрики-секции поста и секции Config»
  (рубрики-секции поста, секции `Config`, тесты и docs).
- Тесты: **568**, все зелёные (`py -3 -m unittest discover -s tests`). `pyflakes` чистый
  (`main.py nav.py digest tools tests`). 14 регрессионных снимков зелёные.
- Расписание держат «часы» `digest_clock.yml` (окно **09:45 МСК**, `workflow_call` в
  `daily_post.yml`, relay). У `daily_post.yml` своего `schedule` нет.
- Недельный выпуск пока ручной: `gh workflow run digest_clock.yml -f target=19:00 -f weekly=true`.
- Ветка `state`: `state.json`, `archive.jsonl`, `nav_state.json`.

## Что сделано (17.12)

- **Этап 0.** `.github/workflows/ci.yml`: `pull_request`, push в `main`, ручной запуск;
  Python 3.11, pyflakes + `unittest discover`, только чтение, без секретов и публикации.
  `HANDOFF.md` сжат, `RUNBOOK.md`/`AGENTS.md`/`README.md` актуализированы.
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
  - `digest/ranking.py` → `digest/links.py` (ссылки) + `digest/clusters.py` (кластеры,
    представитель, вес, `selection_profile`, `select_top_clusters`, `selection_report`) +
    фасад `ranking.py` (реэкспорт).
  - `main.py` → CLI (~78 строк); сценарий дня и недели — `digest/pipeline.py`
    (`run_daily`, `run_weekly`).
  - `digest/compose.py` → пакет `digest/compose/`: `sections`, `render`, `texts`, `budget`,
    `links`, `prompt`, `validate`, `llm`, `__init__` (`generate_digest_text` + реэкспорт всех 84 имён).
  - `digest/people.py` → пакет `digest/people/`: `display`, `films`, `tmdb`, `candidates`,
    `select`, `__init__` (87 экспортов).
  - Тесты подменяют функции в подмодулях, где они вызываются: `digest.compose.llm.post_request`
    / `.time.sleep`, `digest.people.tmdb.get_json`, `digest.people.select.*`. Старые точки входа
    (`digest.compose.call_gemini`, `digest.people.get_birthday_actors`, `main.<имя>`) работают.
- **Этап 3 — объяснения.**
  - `digest/explain.py`: `theme_record` (тема + `hits` с `before/after`), `filter_record`,
    `explain_text`, `build_report`, `write_report`.
  - `tools/explain.py`: офлайн-разбор текста без сети и ключей (`--weekly`, `--json`, stdin).
  - `main.py --explain` / `EXPLAIN=true`: dry-run + `explain-<дата>.json` (`EXPLAIN_PATH`),
    по каждому кандидату: `text`, `channel`, `weight`, `theme`, `theme_rules`, `selected`,
    `rule`, `reason`; не рассмотренные из-за лимита — `select.limit_full`.
- **Этап 4 — источники, рубрики-секции, секции конфига.**
  - `digest/sources.py`: `Source(kind, url, label)`, `build_sources(cfg)`, `channel_label`,
    `rss_label`; в `news.py` — реестр `SOURCE_FETCHERS` (`channel`, `rss`), `get_top_channel_news`
    грузит источники через реестр. Новый вид источника = загрузчик `fetch_x(cfg, url, now_utc,
    cutoff) -> (posts, stats)` + запись в `SOURCE_FETCHERS`.
  - `digest/compose/sections.py`: `PostContext`, `PostSection`, `render_header`, `news_section`,
    `premieres_section`, `celebrities_section`, `footer_section`, реестр `POST_SECTIONS`
    (news → premieres → celebrities → footer). `render.build_digest` только склеивает секции;
    текст поста совпадает с прежним побайтово. Новая рубрика = функция-секция + запись в
    `POST_SECTIONS`; `build_digest(..., sections=...)` для тестов/переопределения порядка.
  - `digest/config.py`: секции `TelegramSection`, `LlmSection`, `SourcesSection`,
    `ThresholdsSection`, `RuntimeSection`; загрузчики `_load_telegram/_load_llm/_load_sources/
    _load_thresholds/_load_runtime`; `Config.from_sections(...)`; свойства `cfg.telegram`,
    `cfg.llm`, `cfg.sources`, `cfg.thresholds`, `cfg.runtime`. Плоские поля `Config` и все
    env-переменные сохранены без изменений.
  - Тесты: `test_policy.py` (23), `test_policy_filters.py` (6), `test_policy_selection.py` (13),
    `test_explain.py` (12), `test_ci_workflow.py` (4), `test_sources.py` (5), `test_sections.py` (7),
    `test_config_sections.py` (6).

## Дальше

1. При следующей проверке пересказов оценить, как модель отличает трактовку автора
   от прямого заявления героя (пример с интервью Руссо в архиве за 24.12).
2. **Опциональные улучшения после рефакторинга:**
   - складывать в `explain-<дата>.json` и посты, отсеянные фильтрами/дублями до кластеризации
     (сейчас там кандидаты отбора; отсеянные видны в логах и через `tools/explain.py --json`);
   - «теневой» прогон нового правила на последних снимках архива — что изменилось бы в отборе;
   - единый `run_report.json` на каждый запуск (сейчас есть `explain-*.json` только с флагом);
   - петля обратной связи по правкам канала (issue #4, шаги 3–4);
   - `MAX_TRAILERS_PER_POST` / `DEFAULT_MIN_NEWS_WEIGHT` при желании перенести в `policy` или
     `ThresholdsSection` (сейчас в `constants.py`, значения не дублируются).

### Открытые вопросы продукта (ждут решения автора)

- **Смерти:** не публиковать совсем (сейчас стоп-слово в `policy/filters.py` → `SKIP_PATTERNS`)
  или понижать до 0.5?
- **Российский гейт:** явные признаки российского производства снижают тему до 1.0 и включают
  порог веса 1.4 (`RUSSIAN_NEWS_MIN_WEIGHT`). Делать гейт по производству, а не по слову
  «платформа»?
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
