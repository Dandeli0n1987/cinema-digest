# Cinema Digest

Ежедневный Telegram-дайджест: новости кино + именинники дня + коллаж из фото.
Текст собирает Gemini, при недоступности — локальный резервный сборщик.

## Что изменилось по сравнению со старой версией

- Время: `07:00 UTC` = **10:00 МСК** (раньше `06:48 UTC` было 09:48).
- Второй запуск в `07:20 UTC` — страховка от потерянных job'ов GitHub.
- `state.json` не даёт опубликовать дайджест дважды за день.
- Отправка в Telegram больше не «молчит»: ошибка роняет job и присылает алерт.
- Секреты не попадают в логи: ключ Gemini идёт в заголовке, URL не печатается.
- Пользовательские новости экранируются (была HTML-инъекция).
- Именинники ищутся через Wikidata (сортировка по известности) с фолбэком на Wikipedia.
- Дедупликация: стоп-слова, Жаккар, поддержка «ё».
- Коллаж: лимит размера фото, защита от decompression bomb.
- Курс на Python 3.11, таймауты и ретраи для GET-запросов.

## Файлы

```
main.py
requirements.txt
.github/workflows/digest.yml
```

## Секреты GitHub

Обязательные (`Settings → Secrets and variables → Actions`):

| Секрет | Что это |
|---|---|
| `TELEGRAM_BOT_TOKEN` | токен бота от @BotFather |
| `TELEGRAM_CHAT_ID` | ID канала/чата, куда публиковать |
| `GEMINI_API_KEY` | ключ Google AI Studio |
| `TMDB_API_KEY` | ключ TMDB (поддерживаются v3 и v4) |

Необязательные:

| Секрет | Что это |
|---|---|
| `TELEGRAM_ADMIN_CHAT_ID` | ваш личный ID — сюда придёт алерт при падении |
| `HEALTHCHECK_URL` | ping-URL с healthchecks.io — ловит случай «job вообще не запустился» |

## Переменные окружения (не секреты)

Задаются в workflow или локально:

| Переменная | По умолчанию | Смысл |
|---|---|---|
| `ALLOWED_USER_IDS` | пусто | ID авторов, чьи сообщения считать новостями |
| `CHANNEL_URL` | `https://t.me/s/kinopoisk_soon` | источник новостей |
| `GEMINI_MODELS` | список из `main.py` | модели через запятую |
| `STATE_FILE` | `state.json` | файл состояния |
| `FORCE` | `false` | опубликовать, даже если сегодня уже было |
| `DRY_RUN` | `false` | собрать текст без публикации |

## Локальный запуск

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt

export TELEGRAM_BOT_TOKEN=...
export TELEGRAM_CHAT_ID=...
export GEMINI_API_KEY=...
export TMDB_API_KEY=...

python main.py --dry-run   # только посмотреть текст
python main.py             # опубликовать
```

Можно положить ключи в `.env` (он в `.gitignore`).

## Важно про приём новостей из чата

Блок `get_user_submitted_news` читает `getUpdates`, то есть события типа `message`.
Он работает, если `TELEGRAM_CHAT_ID` — это **группа или личный чат**, куда пишут люди.

Если `TELEGRAM_CHAT_ID` — канал:

- обычные пользователи туда писать не могут, блок фактически не используется;
- посты канала приходят как `channel_post`, а не `message`;
- если начать читать `channel_post`, бот на следующем запуске может принять
  собственный дайджест за новость. Поэтому этот вариант здесь сознательно не включён.

Для канала надёжнее оставить только `CHANNEL_URL` или настроить webhook.

## Почему 10:00 может сдвигаться

GitHub Actions `schedule` — best effort. Официально: запуск может задержаться
при высокой нагрузке, а часть job'ов может быть выброшена из очереди.
Обычная задержка — 2–15 минут. Если нужна точность до минуты, используйте
внешний cron (cron-job.org, VPS) и вызывайте `workflow_dispatch` через GitHub API.
