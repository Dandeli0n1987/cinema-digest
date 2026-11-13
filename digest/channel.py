"""Дайджесты в канале (t.me/s/<канал>) — в том виде, в каком их видят читатели.

Бот шлёт пост в отдельный чат, а в канал его публикуют вручную, иногда
с правками. Поэтому настоящий текст поста, ссылка на него и просмотры есть
только в канале. Отсюда их берут архив и «Главное за неделю».
"""

from __future__ import annotations

import datetime as dt
import html
import re
import time

from .constants import LOG, MSK
from .http import SESSION, describe_error
from .news import parse_views
from .state import parse_digest_news

POST_RE = re.compile(r'data-post="([A-Za-z0-9_]+)/(\d+)"')
VIEWS_RE = re.compile(r'<span class="tgme_widget_message_views">([^<]+)</span>')
TEXT_RE = re.compile(r'<div class="tgme_widget_message_text[^"]*"[^>]*>(.*?)</div>', re.DOTALL)
TIME_RE = re.compile(r'<time datetime="([^"]+)"')
PREV_RE = re.compile(r'rel="prev" href="[^"]*before=(\d+)"')
PERSON_RE = re.compile(r"^[•·-]\s*(.+?)\s*\((\d+)\s*(?:год|года|лет)\)\s*[-—–]\s*(.+)$")


def plain_lines(raw_html: str) -> list[str]:
    text = re.sub(r"<br\s*/?>", "\n", raw_html, flags=re.IGNORECASE)
    text = html.unescape(re.sub(r"<[^>]+>", "", text))
    return [line.strip() for line in text.splitlines() if line.strip()]


def block_after(lines: list[str], header: str) -> list[str]:
    """Строки-пункты после заголовка блока («— Именинники дня:») до следующего блока."""
    out, inside = [], False
    for line in lines:
        if line.lstrip("—– ").lower().startswith(header.lower()):
            inside = True
            continue
        if inside:
            if line.startswith(("—", "–", "📰")):
                break
            out.append(line)
    return out


def parse_post(block: str, channel: str = "") -> dict | None:
    """Пост-дайджест из блока веб-превью канала; None, если это не дайджест."""
    post = POST_RE.search(block)
    text_match = TEXT_RE.search(block)
    time_match = TIME_RE.search(block)
    if not (post and text_match and time_match):
        return None
    raw = text_match.group(1)
    lowered = raw.lower()
    if "кинодень" not in lowered and "новостной дайджест" not in lowered:
        return None
    published = dt.datetime.fromisoformat(time_match.group(1).replace("Z", "+00:00"))
    message_id = int(post.group(2))
    views_match = VIEWS_RE.search(block)
    lines = plain_lines(raw)

    celebrities = []
    for line in block_after(lines, "Именинники дня"):
        person = PERSON_RE.match(line)
        if person:
            celebrities.append(
                {"name": person.group(1), "age": int(person.group(2)), "movies": person.group(3)}
            )
    premieres = []
    for line in block_after(lines, "Премьеры дня"):
        title, _, kind = line.lstrip("•·- ").partition(" — ")
        premieres.append({"title": title.strip(), "kind": kind.strip() or None})

    return {
        "date": published.astimezone(MSK).date().isoformat(),
        "published_at": published.astimezone(dt.timezone.utc).replace(microsecond=0).isoformat(),
        "message_id": message_id,
        "url": f"https://t.me/{post.group(1)}/{message_id}",
        "writer": None,
        "news": [{"from": "канал", "text": item} for item in parse_digest_news(raw)],
        "celebrities": celebrities,
        "premieres": premieres,
        "text": raw.strip(),
        "views": {
            "count": parse_views(views_match.group(1)) if views_match else None,
            "at": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat(),
        },
        "backfilled": True,
    }


# Текст самого поста. У ответа («Кино на вечер» в ответ на 🚀) выше лежит цитата
# с классом js-message_reply_text, её брать нельзя: она чужая.
OWN_TEXT_RE = re.compile(r'<div class="tgme_widget_message_text js-message_text[^"]*"[^>]*>(.*?)</div>', re.DOTALL)
INNER_TEXT_TAG_RE = re.compile(r'^\s*<div class="tgme_widget_message_text[^"]*"[^>]*>', re.DOTALL)


def parse_any_post(block: str) -> dict | None:
    """Любой пост канала из блока веб-превью: и с текстом, и без него.

    В отличие от `parse_post`, не отбирает «Кинодень»: навигации нужны все
    посты, чтобы не терять те, у которых на странице нет текста. Служебные
    сообщения («Channel created», «pinned a photo») помечены `service`.
    """
    post = POST_RE.search(block)
    if not post:
        return None
    channel, message_id = post.group(1), int(post.group(2))
    time_match = TIME_RE.search(block)
    published = None
    if time_match:
        published = dt.datetime.fromisoformat(time_match.group(1).replace("Z", "+00:00"))
    text_match = OWN_TEXT_RE.search(block)
    raw = INNER_TEXT_TAG_RE.sub("", text_match.group(1), count=1).strip() if text_match else ""
    views_match = VIEWS_RE.search(block)
    return {
        "message_id": message_id,
        "url": f"https://t.me/{channel}/{message_id}",
        "published_at": published.astimezone(dt.timezone.utc).replace(microsecond=0).isoformat()
        if published
        else None,
        "date": published.astimezone(MSK).date().isoformat() if published else None,
        "has_text": bool(raw),
        "text_html": raw or None,
        # «Please open Telegram to view this post»: так выглядят посты нового редактора
        "unsupported": "message_media_not_supported" in block and not raw,
        # альбом на странице — один блок с номером первого сообщения
        "album": "tgme_widget_message_grouped_wrap" in block,
        "service": "service_message" in block,
        "views": parse_views(views_match.group(1)) if views_match else None,
    }


def parse_any_page(page_html: str) -> tuple[list[dict], str | None]:
    """Все посты страницы (от старых к новым) и id для перехода на предыдущую (before=)."""
    posts = []
    for block in page_html.split("tgme_widget_message_wrap")[1:]:
        post = parse_any_post(block)
        if post:
            posts.append(post)
    prev = PREV_RE.search(page_html)
    return posts, prev.group(1) if prev else None


def parse_page(page_html: str) -> tuple[list[dict], str | None]:
    """Дайджесты со страницы и id для перехода на предыдущую (before=)."""
    posts = []
    for block in page_html.split("tgme_widget_message_wrap")[1:]:
        post = parse_post(block)
        if post:
            posts.append(post)
    prev = PREV_RE.search(page_html)
    return posts, prev.group(1) if prev else None


def fetch_all_posts(
    channel_url: str,
    *,
    is_known=None,
    min_pages: int = 2,
    max_pages: int = 60,
    pause: float = 1.0,
) -> tuple[list[dict], bool] | None:
    """Все посты канала с t.me/s, от новых страниц к старым.

    Листает назад, пока страница содержит хоть один неизвестный пост
    (`is_known(post)` ложно); минимум `min_pages` страниц читается всегда, чтобы
    увидеть правки свежих постов. Без `is_known` читает канал до конца.
    Возвращает (посты, дошли_до_начала_канала); None — если первая страница не прочиталась.
    """
    found: dict[int, dict] = {}
    url = channel_url
    for page in range(max_pages):
        try:
            response = SESSION.get(url, timeout=20)
            response.raise_for_status()
        except Exception as exc:  # noqa: BLE001
            LOG.warning("Навигация: не удалось прочитать страницу канала: %s", describe_error(exc))
            return (list(found.values()), False) if found else None
        posts, before = parse_any_page(response.text)
        for post in posts:
            found[post["message_id"]] = post
        if not before:
            return list(found.values()), True
        if is_known and page + 1 >= min_pages and all(is_known(post) for post in posts):
            return list(found.values()), False
        url = f"{channel_url}?before={before}"
        if pause:
            time.sleep(pause)
    LOG.warning("Навигация: канал не закончился за %s страниц, остановился", max_pages)
    return list(found.values()), False


def fetch_channel_digests(channel_url: str, pages: int = 3, pause: float = 1.0) -> list[dict] | None:
    """Последние дайджесты канала, от старых к новым. None — если канал не прочитался."""
    found: dict[int, dict] = {}
    url = channel_url
    for page in range(pages):
        try:
            response = SESSION.get(url, timeout=20)
            response.raise_for_status()
        except Exception as exc:  # noqa: BLE001
            LOG.warning("Канал дайджеста: не удалось прочитать %s: %s", url, describe_error(exc))
            return list(found.values()) if found else None
        posts, before = parse_page(response.text)
        for post in posts:
            found[post["message_id"]] = post
        if not before:
            break
        url = f"{channel_url}?before={before}"
        if page + 1 < pages and pause:
            time.sleep(pause)
    return sorted(found.values(), key=lambda post: post["published_at"])
