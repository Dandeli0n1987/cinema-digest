"""Состояние между запусками и прошлый дайджест из канала."""

from __future__ import annotations

import datetime as dt
import html
import json
import os
import re

from .config import (
    Config,
)
from .constants import (
    LOG,
    MSK,
)
from .health import add_record
from .http import (
    SESSION,
    describe_error,
)


def load_state(cfg: Config) -> dict:
    """Читает state.json; битый или отсутствующий файл — пустое состояние."""
    try:
        data = json.loads(cfg.state_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def posted_today_in_channel(cfg: Config, day: dt.date) -> bool:
    """Есть ли в канале дайджест за этот день.

    Вторая защита от двойной публикации: state.json может потеряться,
    а канал — это то, что реально вышло. Если канал не прочитался,
    считаем, что поста нет, — лучше риск дубля, чем пропущенный день.
    """
    try:
        response = SESSION.get(cfg.digest_url, timeout=10)
        response.raise_for_status()
    except Exception as exc:  # noqa: BLE001
        LOG.warning(
            "Проверка канала на сегодняшний пост: не удалось прочитать %s: %s",
            cfg.digest_url,
            describe_error(exc),
        )
        return False

    for block in response.text.split("tgme_widget_message_wrap")[1:]:
        raw_time = re.search(r'<time datetime="([^"]+)"', block)
        if not raw_time or message_date_msk(raw_time.group(1)) != day:
            continue
        lowered = block.lower()
        if "кинодень:" in lowered or "новостной дайджест" in lowered:
            return True
    return False


def already_posted(cfg: Config, day: dt.date) -> bool:
    if load_state(cfg).get("last_post_date") == day.isoformat():
        return True
    if posted_today_in_channel(cfg, day):
        LOG.info("state.json не знает о сегодняшнем посте, но он уже есть в канале")
        return True
    return False


def save_state(cfg: Config, state: dict) -> None:
    """Пишет через временный файл, чтобы обрыв не оставил половину состояния."""
    temp = cfg.state_file.with_name(cfg.state_file.name + ".tmp")
    temp.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    os.replace(temp, cfg.state_file)


def mark_posted(cfg: Config, day: dt.date, news=None, health_record=None) -> dict:
    """Запоминает публикацию (и запись о здоровье запуска); возвращает состояние."""
    state = load_state(cfg)
    state["last_post_date"] = day.isoformat()
    if news:
        state["last_news"] = [str(item) for item in list(news)[:3]]
        state["last_news_date"] = day.isoformat()
    if health_record:
        add_record(state, health_record)
    save_state(cfg, state)
    return state


def message_date_msk(raw: str) -> dt.date | None:
    """Дата поста канала по московскому времени."""
    try:
        published = dt.datetime.fromisoformat((raw or "").replace("Z", "+00:00"))
    except ValueError:
        return None
    if published.tzinfo is None:
        published = published.replace(tzinfo=dt.timezone.utc)
    return published.astimezone(MSK).date()


def parse_digest_news(raw_html: str, limit: int = 5) -> list[str]:
    """Достаёт пункты блока «Новостной дайджест» из HTML опубликованного поста.

    Ссылки сохраняются в виде «слово (URL)» — так же выглядят новости
    источников, и повтор ловится в том числе по общей ссылке.
    """
    text = re.sub(r"<br\s*/?>", "\n", raw_html, flags=re.IGNORECASE)
    text = re.sub(
        r'<a[^>]+href="(https?://[^"]+)"[^>]*>(.*?)</a>',
        lambda m: m.group(2)
        if "t.me/vestnikkino" in m.group(1).lower()
        else f"{m.group(2)} ({html.unescape(m.group(1))})",
        text,
        flags=re.DOTALL,
    )
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text)

    header = re.search(r"Новостной дайджест[^\n]*", text, re.IGNORECASE)
    if not header:
        return []
    tail = text[header.end() :]
    end = re.search(
        r"(?:Именинники дня|Премьеры дня|Киновестник)", tail, re.IGNORECASE
    )
    if end:
        tail = tail[: end.start()]

    news: list[str] = []
    for line in tail.splitlines():
        line = re.sub(r"\s+", " ", line).strip().lstrip("•●∙-–— ").strip()
        if len(line) < 20:
            continue
        news.append(line)
        if len(news) >= limit:
            break
    return news


def fetch_previous_digest_news(cfg: Config, day: dt.date) -> list[str] | None:
    """Новости прошлого кинодня из последнего дайджеста в канале.

    Берётся текст поста таким, каким его видят читатели, — со всеми ручными
    правками. Сегодняшний пост пропускаем: он не «прошлый кинодень».
    Возвращает None, если канал прочитать не удалось (тогда нужен резерв),
    и пустой список, если канал прочитан, но дайджеста на странице нет.
    """
    url = cfg.digest_url
    try:
        response = SESSION.get(url, timeout=10)
        response.raise_for_status()
    except Exception as exc:  # noqa: BLE001
        LOG.warning(
            "Прошлый дайджест: не удалось прочитать %s: %s", url, describe_error(exc)
        )
        return None

    blocks = response.text.split("tgme_widget_message_wrap")[1:]
    for block in reversed(blocks):
        raw_time = re.search(r'<time datetime="([^"]+)"', block)
        if raw_time and message_date_msk(raw_time.group(1)) == day:
            continue
        if "новостной дайджест" not in block.lower():
            continue
        text_match = re.search(
            r'<div class="tgme_widget_message_text[^"]*"[^>]*>(.*?)</div>',
            block,
            re.DOTALL,
        )
        if not text_match:
            continue
        news = parse_digest_news(text_match.group(1))
        if news:
            published = message_date_msk(raw_time.group(1)) if raw_time else None
            LOG.info(
                "Прошлый кинодень взят из канала (%s): %s",
                published or "дата неизвестна",
                "; ".join(item[:70] for item in news),
            )
            return news

    LOG.warning("Прошлый дайджест: на странице %s его нет", url)
    return []


def load_previous_news(cfg: Config, day: dt.date) -> list[str]:
    """Новости прошлого кинодня: из канала, а если он недоступен — из state.json.

    Канал важнее state.json: пост могли поправить вручную, и сравнивать
    нужно с тем, что реально вышло.
    """
    from_channel = fetch_previous_digest_news(cfg, day)
    if from_channel:
        return from_channel

    state = load_state(cfg)
    # last_news мог оставить сегодняшний прогон с --force: это не «прошлый
    # кинодень». Сравнение с ним выкинуло бы из поста все сегодняшние новости.
    if state.get("last_news_date") == day.isoformat():
        LOG.info("Прошлый кинодень: в state.json только сегодняшние новости")
        return []
    news = state.get("last_news")
    if isinstance(news, list):
        clean = [str(item).strip() for item in news if str(item).strip()][:5]
        if clean:
            LOG.info(
                "Прошлый кинодень из state.json (%s, канал недоступен): %s",
                state.get("last_news_date") or "дата неизвестна",
                "; ".join(item[:70] for item in clean),
            )
            return clean
    return []
