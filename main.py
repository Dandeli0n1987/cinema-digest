#!/usr/bin/env python3
"""Ежедневный кино-дайджест для Telegram.

Запуск:
    python main.py            # обычный запуск
    python main.py --dry-run  # собрать и показать текст, ничего не публикуя
    python main.py --force    # опубликовать, даже если сегодня уже публиковали
    python main.py --weekly   # рубрика «Главное за неделю» из архива постов

Обязательные переменные окружения:
    TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID, GEMINI_API_KEY, TMDB_API_KEY

Необязательные:
    TELEGRAM_ADMIN_CHAT_ID  — куда присылать алерты (workflow) и сводку здоровья по понедельникам
    SNAPSHOT_DIR            — сохранить сюда снимок источников запуска (для регрессионных тестов)
    WEEKLY                  — 'true' вместо дневного дайджеста публикует «Главное за неделю»
    ALLOWED_USER_IDS        — ID пользователей, чьи сообщения считаются новостями
                              (в чате публикации и в личке боту)
    CHANNEL_URLS            — каналы-источники через запятую (имя, @имя или ссылка)
    CHANNEL_URL             — один канал, если CHANNEL_URLS не задан
    RU_ACTOR_QUOTA          — сколько россиян гарантировать в посте (по умолчанию 1)
    GEMINI_MODELS           — список моделей через запятую
    STATE_FILE              — файл с датой последней публикации (по умолчанию state.json)
    FORCE, DRY_RUN          — 'true'/'1' включают соответствующий режим
"""

from __future__ import annotations

import argparse
import datetime as dt
import importlib
import logging
import os
from pathlib import Path

# Совместимость: всё публичное из пакета доступно как main.<имя> (так им
# пользуются тесты и tools/snapshot.py). Раньше это делали строки
# «from digest.x import *», но pyflakes справедливо считает их неиспользуемыми
# и прячет за ними опечатки. __getattr__ модуля (PEP 562) ищет имя в пакете
# только при обращении. Порядок как у прежних импортов: при совпадении имён
# побеждает модуль, стоящий в списке позже.
_COMPAT_MODULES = (
    "constants", "config", "http", "text", "filters", "ranking", "news", "people",
    "premieres", "collage", "compose", "state", "publish", "archive", "channel", "weekly",
    "health", "recorder",
)


def __getattr__(name: str):
    if not name.startswith("_"):
        for module_name in reversed(_COMPAT_MODULES):
            module = importlib.import_module(f"digest.{module_name}")
            if name in vars(module):
                return vars(module)[name]
    raise AttributeError(f"module 'main' has no attribute {name!r}")

from digest.collage import (
    create_collage,
)
from digest.compose import (
    generate_digest_text,
)
from digest.config import (
    load_config,
)
from digest.constants import (
    LOG,
    MAX_PREMIERES,
    MIN_ACTORS,
    MIN_NEWS,
    RSS_RELATIVE_SCORE,
    RU_QUOTA_MIN_RU_VIEWS,
    get_msk_now,
)
from digest.http import (
    describe_error,
)
from digest.news import (
    ack_updates,
    get_top_channel_news,
    get_user_submitted_news,
)
from digest.people import (
    get_birthday_actors,
)
from digest.premieres import (
    get_daily_premieres,
)
from digest.publish import (
    send_to_telegram,
)
from digest.ranking import (
    MINOR_THEME,
)
from digest.archive import (
    append_post,
    build_record,
    load_archive,
    recent_news,
    save_archive,
    sync_with_channel,
)
from digest.channel import (
    fetch_channel_digests,
)
from digest.weekly import (
    WEEKLY_MIN_NEWS,
    build_weekly_post,
    select_weekly,
    weekly_already_posted,
    weekly_candidates,
)
from digest.health import (
    HealthCollector,
    StageTimer,
    add_record,
    send_admin_message,
    should_send_weekly,
    weekly_summary,
)
from digest.report import (
    build_report,
)
from digest.recorder import (
    SourceRecorder,
)
from digest.state import (
    already_posted,
    load_previous_news,
    load_state,
    mark_posted,
    save_state,
)
from digest.text import (
    is_duplicate,
)


def guarded(failures: list[str], label: str, func):
    """Шаг после публикации: сбой пишется в лог и в `failures`, запуск продолжается."""
    try:
        return func()
    except Exception as exc:  # noqa: BLE001
        LOG.error("После публикации не удалось: %s: %s", label, describe_error(exc))
        failures.append(label)
        return None


def sync_archive_with_channel(cfg) -> None:
    channel_posts = fetch_channel_digests(cfg.digest_url, pages=1)
    if channel_posts:
        posts = load_archive()
        changed = sync_with_channel(posts, channel_posts)
        if changed:
            save_archive(posts)
            LOG.info("Архив: сверка с каналом, изменений %s", changed)


def send_weekly_summary(cfg, state: dict, today: dt.date) -> None:
    summary = weekly_summary(state.get("health", []), today)
    if summary:
        LOG.info("Сводка здоровья за неделю:\n%s", summary)
        if send_admin_message(cfg, summary):
            state["health_report_date"] = today.isoformat()
            save_state(cfg, state)
    report = build_report(load_archive(), today)
    if report:
        LOG.info("Отчёт «что заходит»:\n%s", report)
        send_admin_message(cfg, report)


def log_run_summary(timer, record, news, celebrities, premieres, sent: bool) -> None:
    """Одна строка-итог: что вышло, кто писал, что сломалось и сколько это заняло."""
    LOG.info(
        "Итог запуска: %s; новостей %s, именинников %s (%s), премьер %s; писал %s; "
        "сбои: %s; время: %s",
        "пост отправлен" if sent else "dry_run, пост не отправлен",
        len(news),
        len(celebrities),
        ", ".join(person["name"] for person in celebrities) or "нет",
        len(premieres),
        record["writer"],
        ", ".join(record["problems"]) or "нет",
        timer.summary(),
    )


def run_weekly(cfg, today: dt.date) -> int:
    """«Главное за неделю»: лучшие новости дневных постов за 7 дней из архива."""
    state = load_state(cfg)
    if not cfg.force and weekly_already_posted(state, today):
        LOG.info("«Главное за неделю» за %s уже опубликовано, выходим", today)
        return 0

    posts = load_archive()
    # Строки — из канала: туда пост публикуют вручную, иногда с правками.
    channel_posts = fetch_channel_digests(cfg.digest_url, pages=3)
    if channel_posts is None:
        LOG.warning("Неделя: канал не прочитался — беру черновики бота из архива")
    else:
        changed = sync_with_channel(posts, channel_posts)
        LOG.info("Неделя: сверка архива с каналом, изменений %s", changed)
        if changed and not cfg.dry_run:
            save_archive(posts)
    items = select_weekly(posts, today)
    LOG.info(
        "Неделя: в архиве постов %s, кандидатов за 7 дней %s, выбрано %s",
        len(posts), len(weekly_candidates(posts, today)), len(items),
    )
    for index, item in enumerate(items, 1):
        LOG.info("Неделя №%s [%s, вес %.2f]: %s", index, item["date"], item["weight"], item["text"][:110])
    if len(items) < WEEKLY_MIN_NEWS:
        LOG.warning("Неделя: новостей меньше %s — рубрику не публикуем", WEEKLY_MIN_NEWS)
        return 0

    text = build_weekly_post(today, items)
    if cfg.dry_run:
        LOG.info("DRY RUN, «Главное за неделю» не опубликовано. Текст:\n%s", text)
        return 0

    send_to_telegram(cfg, text, None)
    state = load_state(cfg)
    state["weekly_post_date"] = today.isoformat()
    save_state(cfg, state)
    LOG.info("«Главное за неделю» опубликовано")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Ежедневный кино-дайджест")
    parser.add_argument("--dry-run", action="store_true", help="не публиковать")
    parser.add_argument(
        "--force", action="store_true", help="публиковать, даже если сегодня уже было"
    )
    parser.add_argument(
        "--weekly", action="store_true", help="«Главное за неделю» вместо дневного дайджеста"
    )
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )

    cfg = load_config(force=args.force, dry_run=args.dry_run)
    now = get_msk_now()
    now_utc = now.astimezone(dt.timezone.utc)
    today = now.date()

    if args.weekly or os.getenv("WEEKLY", "").strip().lower() in {"1", "true", "yes", "on"}:
        return run_weekly(cfg, today)

    health = HealthCollector()
    LOG.addHandler(health)

    if not cfg.allowed_user_ids:
        LOG.warning(
            "ALLOWED_USER_IDS не задан: новостью станет любое сообщение из чата длиннее 10 символов"
        )

    if not cfg.force and already_posted(cfg, today):
        LOG.info("Дайджест за %s уже опубликован, выходим", today)
        return 0

    LOG.info("Собираем дайджест за %s", today)
    timer = StageTimer()
    timer.mark("прошлый кинодень и повторы")
    snapshot_dir = os.getenv("SNAPSHOT_DIR", "").strip()
    recorder = SourceRecorder(cfg, Path(snapshot_dir), now_utc) if snapshot_dir else None
    if recorder:
        recorder.__enter__()
    previous_news = load_previous_news(cfg, today)
    # Не только вчерашний пост: история, вышедшая на этой неделе, тоже повтор.
    week_news = [text for text in recent_news(load_archive(), today) if text not in previous_news]
    if week_news:
        LOG.info("Повторы недели: в архиве за 7 дней ещё новостей %s", len(week_news))
        previous_news = list(previous_news) + week_news
    if not previous_news:
        LOG.info("Новостей прошлого кинодня нет — проверять повторы не с чем")
    LOG.info(
        "Критерии: новости — окно %s ч, минимум просмотров %s, "
        "рейтинг = просмотры с поправкой на возраст / медиана страницы канала "
        "(RSS — фиксированный %s), одна история из нескольких источников — один пункт "
        "с суммой рейтингов, вес = рейтинг × тема (мажор 1.6, трейлер 1.4 или 1.6 "
        "с известным режиссёром, кастинг/кадры/интервью %.2f), "
        "не больше одной новости на франшизу, повторы прошлого кинодня исключаются, "
        "новости сверх %s — только с весом ≥ %.2f; "
        "каналы: %s; RSS: %s",
        cfg.news_max_age_hours,
        cfg.min_news_views or "без ограничения",
        RSS_RELATIVE_SCORE,
        MINOR_THEME,
        MIN_NEWS,
        cfg.min_news_weight,
        ", ".join("@" + url.rsplit("/", 1)[-1] for url in cfg.channel_urls),
        ", ".join(cfg.rss_urls) or "нет",
    )
    LOG.info(
        "Критерии: именинники — живые, родились в этот день, "
        "fame = 0.45·ru-wiki + 0.35·языки + 0.20·TMDB, "
        "порог fame ≥ %.2f (минимум %s человек), "
        "квота РФ ≥ %s (fame ≥ %.2f и ru-wiki ≥ %s)",
        cfg.min_actor_fame,
        MIN_ACTORS,
        cfg.ru_quota,
        cfg.ru_quota_min_fame,
        RU_QUOTA_MIN_RU_VIEWS,
    )
    LOG.info(
        "Критерии: премьеры — фильмы и сериалы с датой выхода сегодня, "
        "popularity ≥ %.1f и голосов ≥ %s, максимум %s",
        cfg.premiere_min_popularity,
        cfg.premiere_min_votes,
        MAX_PREMIERES,
    )

    timer.mark("именинники")
    celebrities = get_birthday_actors(cfg, now)
    LOG.info(
        "Итоговые именинники (%s): %s",
        len(celebrities),
        [person["name"] for person in celebrities] or "нет",
    )

    timer.mark("коллаж")
    collage = create_collage(
        [person["photo_url"] for person in celebrities if person.get("photo_url")]
    )

    timer.mark("новости")
    user_news, next_offset = get_user_submitted_news(cfg)
    final_news = list(user_news[:3])
    channel_news: list[str] = []
    picked_details: list[dict] = []
    if len(final_news) < 3:
        want = 3 - len(final_news)
        for post in get_top_channel_news(
            cfg,
            exclude_news=final_news,
            previous_news=previous_news,
            limit=want,
            min_count=max(0, MIN_NEWS - len(final_news)),
            now_utc=now_utc,
            details=picked_details,
        ):
            if not is_duplicate(post, final_news):
                final_news.append(post)
                channel_news.append(post)
            if len(final_news) >= 3:
                break

    if recorder:
        recorder.__exit__()
        run_id = os.getenv("GITHUB_RUN_ID", "")
        recorder.save(
            previous_news=previous_news,
            user_news=user_news[:3],
            channel_news=channel_news,
            run_label=f"запуска {run_id}" if run_id else "",
        )

    LOG.info("Новостей: %s (прислали боту %s, из каналов %s)", len(final_news), len(user_news[:3]), len(channel_news))
    details_by_text = {item["text"]: item for item in picked_details}
    for index, item in enumerate(final_news, 1):
        info = details_by_text.get(item)
        if info:
            LOG.info(
                "Итоговая новость %s [%s; вес %.2f = рейтинг %.2f × тема %.2f; ссылка: %s]: %s",
                index, ", ".join(info["sources"]), info["weight"], info["score"],
                info.get("theme") or 0, info.get("link_origin") or "—", item[:150],
            )
        else:
            LOG.info("Итоговая новость %s [прислали боту]: %s", index, item[:150])

    timer.mark("премьеры")
    premieres = get_daily_premieres(cfg, now)
    LOG.info(
        "Премьеры дня (%s): %s",
        len(premieres),
        [f"{item['title']} ({item['kind']})" for item in premieres] or "нет",
    )

    if not final_news and not celebrities and not premieres:
        raise RuntimeError("Не удалось собрать ни новостей, ни именинников")

    timer.mark("текст поста")
    text = generate_digest_text(cfg, now, celebrities, final_news, premieres)
    record = health.record(
        today, news=len(final_news), people=len(celebrities), premieres=len(premieres)
    )
    LOG.info(
        "Здоровье запуска: писал %s, сбои: %s",
        record["writer"], ", ".join(record["problems"]) or "нет",
    )

    if cfg.dry_run:
        log_run_summary(timer, record, final_news, celebrities, premieres, sent=False)
        LOG.info("DRY RUN, публикация пропущена. Текст:\n%s", text)
        LOG.info(
            "Архив: в dry_run не пишется; в нём уже постов: %s", len(load_archive())
        )
        preview = load_state(cfg)
        add_record(preview, record)
        LOG.info(
            "Сводка здоровья (так она выглядела бы сегодня):\n%s",
            weekly_summary(preview["health"], today),
        )
        return 0

    timer.mark("публикация и архив")
    message_id = send_to_telegram(cfg, text, collage)
    # С этого места пост уже вышел. Любой сбой ниже не должен ронять запуск:
    # красный запуск даёт ложный алерт «не вышел», а запасной запуск
    # (state.json не записан) опубликует дайджест второй раз.
    failures: list[str] = []
    # Сначала дата публикации — это главная защита от дубля.
    state = guarded(failures, "запись state.json", lambda: mark_posted(
        cfg, today, final_news, health_record=record
    )) or {}
    guarded(failures, "подтверждение сообщений боту", lambda: ack_updates(cfg, next_offset))
    guarded(failures, "запись в архив", lambda: append_post(
        build_record(
            cfg,
            day=today,
            published_at=dt.datetime.now(dt.timezone.utc),
            message_id=message_id,
            text=text,
            writer=record["writer"],
            user_news=user_news[:3],
            news_details=[item for item in picked_details if item["text"] in channel_news],
            celebrities=celebrities,
            premieres=premieres,
        )
    ))
    # Вчерашние и более ранние посты уже опубликованы в канале вручную:
    # подтягиваем в архив их настоящие ссылки, текст с правками и просмотры.
    guarded(failures, "сверка архива с каналом", lambda: sync_archive_with_channel(cfg))

    if state and should_send_weekly(state, today):
        guarded(failures, "сводка здоровья", lambda: send_weekly_summary(cfg, state, today))

    if failures:
        send_admin_message(
            cfg,
            "⚠️ Пост вышел, но не удалось: " + ", ".join(failures)
            + ". Лог: " + os.getenv("GITHUB_SERVER_URL", "") + "/"
            + os.getenv("GITHUB_REPOSITORY", "") + "/actions/runs/" + os.getenv("GITHUB_RUN_ID", ""),
        )

    log_run_summary(timer, record, final_news, celebrities, premieres, sent=True)
    LOG.info("Готово")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
