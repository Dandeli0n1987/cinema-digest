# HANDOFF — где остановились

Обновлено: 13.11.2026.

## Состояние

- `main` актуален; последний содержательный коммит — `aebf2f4` «README: навигация запускается раз в сутки».
- Тесты: **220**, все зелёные. `pyflakes` чистый (`main.py nav.py digest tools tests`).
- Ветка `state`: `state.json`, `archive.jsonl`, `nav_state.json`.
  - `last_post_date` = 13.11, health за 12 и 13 ноября, last_news за 13-е.
  - Архив и рубрики берут опубликованную в канале версию поста (с ручными правками).

## Что уже сделано

- Модульный рефакторинг: логика в `digest/`, `main.py` — обёртка; pyflakes в CI.
- Прошлый кинодень читается из `t.me/s/vestnikkino`; `state.json` — резерв. Новости, записанные сегодня, прошлым днём не считаются.
- Формула вес = рейтинг × тема: мажор 1.6, трейлер 1.4/1.6, кастинг и интервью 0.5, повторный тизер 0.5.
- Кластеры историй, дедуп, одна новость на франшизу, 2–3 новости в посте.
- Архив постов в ветке `state` + «Главное за неделю» с лимитом 2 трейлера.
- Навигация канала: `nav.py`, `digest/navigation.py`, `digest/nav_run.py`, `nav_config.json`, workflow `Navigation` (раз в сутки ~12:17 МСК). Рубрика — только по первой строке, правки через `overrides`.
- Health-сводка по понедельникам, снимки источников, алерт при падении.
- Удалены: ветка `feat/yesterday-context`, скрипт `GIL.py`.

## Дальше

1. **Навигация пока не публикует в канал.** Включить в Settings → Variables: `NAV_CHANNEL=@vestnikkino` и `NAV_SCHEDULE=true`. До этого работает только dry-run и тестовый канал.
2. **Посты 766 и 767** нового редактора Telegram без текста на `t.me/s` — прописать рубрику и название в `nav_config.json` → `overrides`, иначе они навсегда в «не разобрано».
3. **Внешний cron для weekly** (воскресенье 19:00 МСК) не настроен:
   `POST .../actions/workflows/daily_post.yml/dispatches` с телом `{"ref":"main","inputs":{"weekly":"true"}}`, без `force`.
4. **Мусорные локальные ветки**: `fix/dedup-role`, `test/dry-run-fixes`, `test/fame-floor`, `test/fix-namesakes`, `test/yandex-deepseek` — upstream удалён.

## Полезные факты

- Контекст: `opencode-lean-context/` в репозитории — исходник плагинов. На машине стоит только
  `~/.config/opencode/plugins/lean-context.js`; пакет `ponytail/` распакован рядом, но загрузчик
  не скопирован (включается одной командой, см. README папки). Слой «что переносить» — `AGENTS.md` + этот файл.

- Dispatch и логи: токен через `git credential fill` (host `github.com`), запросы — `curl.exe`.
- Для dry-run дневного поста нужен `force=true`, иначе запуск выйдет на проверке «сегодня уже публиковали».
- Dry-run не пишет state и архив.
- Обязательные секреты: `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `GEMINI_API_KEY`, `TMDB_API_KEY`; `YANDEX_*` — резерв, `TELEGRAM_ADMIN_CHAT_ID` — алерты и сводка.
- Переводы строк: `.gitattributes` держит `* text=auto eol=lf`, снимки `tests/regression/**` — `-text` (байт в байт). Если после checkout файл всё же с CRLF — `git rm`+`git checkout -- <файл>`: `checkout-index -a -f` уже существующие файлы не перезаписывает.

## Как продолжить

Прочитай `AGENTS.md` и этот файл, детали поведения — в `README.md`. Перед изменениями кода — тесты, перед push в `main` — dry-run на ветке.
