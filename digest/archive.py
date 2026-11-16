"""Архив опубликованных постов: по строке JSON на пост (archive.jsonl).

Хранится в ветке state рядом с state.json. Нужен для рубрики «Главное
за неделю», аналитики (какие темы заходят — по message_id можно найти
просмотры поста в канале) и подбора весов формулы по реальным данным.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
from pathlib import Path

from .config import Config
from .constants import LOG, MONTHS_RU


def archive_path() -> Path:
    return Path(os.getenv("ARCHIVE_FILE", "archive.jsonl"))


def channel_post_url(cfg: Config, message_id: int | None) -> str | None:
    """Ссылка на пост в канале — только если бот публикует прямо в этот канал.

    message_id — номер сообщения в чате TELEGRAM_CHAT_ID. Если это не канал
    дайджеста (например, чат, откуда пост потом публикуют вручную), номер
    к каналу отношения не имеет: t.me/vestnikkino/53 вёл бы на чужой пост.
    """
    if not message_id:
        return None
    match = re.search(r"t\.me/(?:s/)?([A-Za-z0-9_]+)", cfg.digest_url or "")
    chat = (cfg.tg_chat_id or "").strip().lstrip("@").lower()
    if not match or chat != match.group(1).lower():
        return None
    return f"https://t.me/{match.group(1)}/{message_id}"


def build_record(
    cfg: Config,
    *,
    day: dt.date,
    published_at: dt.datetime,
    message_id: int | None,
    text: str,
    writer: str,
    user_news,
    news_details,
    celebrities,
    premieres,
) -> dict:
    news = [{"from": "бот", "text": str(item)} for item in user_news]
    for item in news_details:
        entry = {
            "from": "каналы",
            "text": item["text"],
            "sources": list(item.get("sources", [])),
            "score": round(float(item.get("score", 0.0)), 3),
            "theme": item.get("theme"),
            "weight": round(float(item.get("weight", 0.0)), 3),
        }
        # Пост-источник: по нему «Главное за неделю» берёт фото новости.
        # У старых записей его нет — тогда постер ищется по названию.
        if item.get("permalink"):
            entry["permalink"] = item["permalink"]
        news.append(entry)
    return {
        "date": day.isoformat(),
        "published_at": published_at.replace(microsecond=0).isoformat(),
        "message_id": message_id,
        "url": channel_post_url(cfg, message_id),
        "writer": writer,
        "news": news,
        "celebrities": [
            {"name": person.get("name"), "age": person.get("age"), "movies": person.get("movies")}
            for person in celebrities
        ],
        "premieres": [
            {"title": item.get("title"), "kind": item.get("kind")} for item in premieres
        ],
        "text": text,
    }


def append_post(record: dict, path: Path | None = None) -> bool:
    """Записывает пост в архив: один пост бота на день.

    Если за этот день пост уже отправляли (повторный запуск с force),
    прежняя запись заменяется — в канал уходит последняя версия.
    Сбой архива не должен ронять уже вышедший пост.
    """
    path = path or archive_path()
    existing = load_archive(path)
    records = [
        item for item in existing
        if item.get("date") != record.get("date") or item.get("backfilled")
    ]
    replaced = len(existing) - len(records)
    records.append(record)
    if not save_archive(records, path):
        LOG.warning("Архив: не удалось записать пост")
        return False
    if replaced:
        LOG.info("Архив: пост за %s уже был — заменён новой версией", record.get("date"))
    LOG.info("Архив: пост за %s сохранён (%s)", record.get("date"), record.get("url") or "без ссылки")
    return True


def save_archive(records: list[dict], path: Path | None = None) -> bool:
    """Перезаписывает архив целиком (после сверки с каналом)."""
    path = path or archive_path()
    try:
        # Через временный файл: обрыв посреди записи не оставит урезанную строку,
        # которую load_archive молча пропустит.
        temp = path.with_name(path.name + ".tmp")
        temp.write_text(
            "".join(json.dumps(record, ensure_ascii=False) + "\n" for record in records),
            encoding="utf-8",
        )
        os.replace(temp, path)
    except OSError as exc:
        LOG.warning("Архив: не удалось сохранить: %s", exc)
        return False
    return True


def is_digest_post(post: dict) -> bool:
    """Настоящий дайджест канала, а не нав-пост или личная заметка.

    Сверка только по дате ошибочно брала закреп навигации как «версию
    из канала» (13.11), а в дни с личными постами рисковала взять их.
    У дайджеста в тексте заголовок с датой («Кинодень: 13 ноября 2026»)
    и блок «— Новостной дайджест:».
    """
    text = post.get("text") or ""
    try:
        year, month, day = post["date"].split("-")
        header = f"Кинодень: {int(day)} {MONTHS_RU[int(month)]} {year}"
    except (KeyError, ValueError):
        return False
    return header in text and "— Новостной дайджест:" in text


def sync_with_channel(records: list[dict], channel_posts: list[dict]) -> int:
    """Дополняет архив тем, что реально вышло в канале. Возвращает число изменений.

    Бот шлёт пост в чат, а в канал его публикуют вручную, иногда с правками.
    Для записи бота за тот же день сохраняем версию канала в "channel"
    (текст, новости, ссылку, просмотры) и ставим настоящую ссылку в "url".
    У записей, заполненных из канала, обновляем просмотры. Дайджест канала
    за день, которого в архиве нет, добавляем как заполненный из канала.
    """
    by_date: dict[str, dict] = {}
    for post in channel_posts:  # от старых к новым: побеждает последний пост дня
        if not is_digest_post(post):
            continue
        by_date[post["date"]] = post

    changed = 0
    known = set()
    for record in records:
        date = record.get("date")
        post = by_date.get(date)
        if not post:
            continue
        known.add(date)
        if record.get("backfilled"):
            if record.get("message_id") == post["message_id"] and record.get("views") != post["views"]:
                LOG.info(
                    "Архив: %s — просмотры %s → %s",
                    date, (record.get("views") or {}).get("count"), post["views"].get("count"),
                )
                record["views"] = post["views"]
                changed += 1
            continue
        channel = {
            "message_id": post["message_id"],
            "url": post["url"],
            "text": post["text"],
            "news": post["news"],
            "views": post["views"],
        }
        if record.get("channel") != channel or record.get("url") != post["url"]:
            LOG.info(
                "Архив: %s — версия из канала %s (новостей %s, просмотров %s)",
                date, post["url"], len(post["news"]), post["views"].get("count"),
            )
            record["channel"] = channel
            record["url"] = post["url"]
            changed += 1

    for date, post in by_date.items():
        if date not in known:
            LOG.info("Архив: %s — дня не было, добавлен пост канала %s", date, post["url"])
            records.append(post)
            changed += 1
    if changed:
        records.sort(key=lambda record: record.get("published_at", ""))
    return changed


def recent_news(records: list[dict], today: dt.date, days: int = 7) -> list[str]:
    """Тексты новостей архива за последние дни (без сегодняшнего): и версии бота,
    и опубликованные в канале. Нужны, чтобы не повторять историю всю неделю,
    а не только на следующий день."""
    since = (today - dt.timedelta(days=days)).isoformat()
    until = today.isoformat()
    texts: list[str] = []
    for record in records:
        if not (since <= record.get("date", "") < until):
            continue
        items = list(record.get("news") or []) + list((record.get("channel") or {}).get("news") or [])
        for item in items:
            text = str(item.get("text") or "").strip()
            if text and text not in texts:
                texts.append(text)
    return texts


def load_archive(path: Path | None = None, since: dt.date | None = None) -> list[dict]:
    """Все посты архива (битые строки пропускаются), по желанию — начиная с даты."""
    path = path or archive_path()
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    posts = []
    for line in lines:
        try:
            post = json.loads(line)
        except ValueError:
            continue
        if isinstance(post, dict) and (since is None or post.get("date", "") >= since.isoformat()):
            posts.append(post)
    return posts
