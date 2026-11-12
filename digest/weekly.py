"""Рубрика «Главное за неделю»: лучшие новости дневных дайджестов за 7 дней.

Новости берутся из архива (archive.jsonl) уже в опубликованном виде: строки
дневных постов прошли проверку модели и содержат ссылки, поэтому заново
переписывать их не нужно. Отбор — по весу новости (рейтинг × тема), без
повторов одной истории, не больше одной новости на франшизу и не больше
двух трейлеров: иначе неделя превращается в подборку роликов.
"""

from __future__ import annotations

import datetime as dt
import html
import re

from .constants import LOG, MONTHS_RU
from .ranking import is_trailer_lead, significance_factor, story_franchise
from .text import canonical_urls, repeat_reason

WEEKLY_NEWS = 5
WEEKLY_MIN_NEWS = 3
# Пункты сверх WEEKLY_MIN_NEWS — только с весом не ниже порога: лучше 4
# новости, чем пятая «для количества» (12.11: «LEGO-набор по „Интерстеллару“»,
# вес 1.0). Порог чуть выше обычной новости (1.0) и ниже трейлера (1.4).
WEEKLY_MIN_WEIGHT = 1.2
# Трейлеры — самый частый тип новости, и весят они выше кастинга и интервью.
# Без ограничения «Главное за неделю» становится подборкой роликов: на архиве
# 12.11 из пяти пунктов четыре были трейлерами. Оставляем два лучших,
# остальные места — другим темам недели.
WEEKLY_MAX_TRAILERS = 2
# У записей, заполненных из канала задним числом, веса нет — берём хотя бы
# вес темы из той же формулы (увольнение 1.6, трейлер 1.4, мелочь 0.5),
# а внутри поста первые пункты чуть важнее.

LINK_RE = re.compile(r'<a\s[^>]*href="([^"]+)"[^>]*>(.*?)</a>', re.IGNORECASE | re.DOTALL)
TAG_RE = re.compile(r"<[^>]+>")


def clean_line(raw: str) -> str:
    """Строка новости в безопасный HTML: только ссылки, без эмодзи-тегов и разметки канала."""
    links: list[str] = []

    def stash(match: re.Match) -> str:
        label = TAG_RE.sub("", match.group(2)).strip()
        links.append(f'<a href="{html.escape(html.unescape(match.group(1)), quote=True)}">{label}</a>')
        return f"\x00{len(links) - 1}\x00"

    text = LINK_RE.sub(stash, raw)
    text = TAG_RE.sub("", text)
    text = re.sub(r"\s+", " ", text).strip().lstrip("•·").strip()
    text = re.sub(r"(?<!\.)\.\.$", ".", text)  # «24 декабря..» → «24 декабря.»
    for index, link in enumerate(links):
        text = text.replace(f"\x00{index}\x00", link)
    return text


def extract_news_lines(post_html: str) -> list[str]:
    """Пункты блока «Новостной дайджест» из HTML поста (бота или веб-превью канала)."""
    text = re.sub(r"<br\s*/?>", "\n", post_html or "", flags=re.IGNORECASE)
    lines = text.split("\n")
    out: list[str] = []
    inside = False
    for line in lines:
        plain = html.unescape(TAG_RE.sub("", line)).strip()
        if not inside:
            inside = "новостной дайджест" in plain.lower()
            continue
        if not plain:
            if out:
                break
            continue
        if plain.startswith(("—", "–", "📰")):
            break
        if plain.startswith(("•", "·")):
            cleaned = clean_line(line)
            if cleaned:
                out.append(cleaned)
    return out


def plain_text(line_html: str) -> str:
    return html.unescape(TAG_RE.sub("", line_html)).strip()


def week_range(today: dt.date) -> tuple[dt.date, dt.date]:
    return today - dt.timedelta(days=6), today


def matching_news(line_text: str, news: list[dict]) -> dict:
    """Новость из записи бота, о той же истории, что и строка поста в канале.

    После ручной правки порядок и формулировки могут измениться, поэтому
    сравниваем по ссылкам и сюжету, а не по номеру строки.
    """
    for item in news:
        text = item.get("text") or ""
        if canonical_urls(line_text) & canonical_urls(text) or repeat_reason(line_text, [text]):
            return item
    return {}


def latest_per_day(posts: list[dict]) -> list[dict]:
    """По одному посту на день — последний: повторный запуск заменяет утренний."""
    latest: dict[str, dict] = {}
    for post in sorted(posts, key=lambda item: item.get("published_at", "")):
        latest[post.get("date", "")] = post
    return list(latest.values())


def weekly_candidates(posts: list[dict], today: dt.date) -> list[dict]:
    since, until = week_range(today)
    candidates = []
    for post in latest_per_day(posts):
        date = post.get("date", "")
        if not (since.isoformat() <= date <= until.isoformat()):
            continue
        news = post.get("news") or []
        channel = post.get("channel") or {}
        if channel.get("text"):
            # Пост, опубликованный в канале (с ручными правками), важнее
            # черновика бота. Веса берём у новости бота о той же истории.
            lines = extract_news_lines(channel["text"])
            channel_news = channel.get("news") or []
            pairs = []
            for index, line in enumerate(lines):
                source_text = channel_news[index]["text"] if index < len(channel_news) else plain_text(line)
                pairs.append((line, source_text, matching_news(source_text, news)))
        else:
            lines = extract_news_lines(post.get("text", ""))
            pairs = [
                (line, None, news[index] if index < len(news) and len(news) == len(lines) else {})
                for index, line in enumerate(lines)
            ]
        for index, (line, channel_text, item) in enumerate(pairs):
            weight = item.get("weight")
            text = channel_text or item.get("text") or plain_text(line)
            candidates.append(
                {
                    "line": line,
                    "text": text,
                    "weight": float(weight) if weight else significance_factor(text) - 0.01 * index,
                    "sources": item.get("sources") or [],
                    "date": date,
                    "url": post.get("url"),
                }
            )
    return candidates


def select_weekly(posts: list[dict], today: dt.date, count: int = WEEKLY_NEWS) -> list[dict]:
    """Лучшие новости недели: по весу, без повторов истории и франшизы."""
    candidates = sorted(
        weekly_candidates(posts, today),
        key=lambda item: (item["weight"], len(item["sources"]), item["date"]),
        reverse=True,
    )
    LOG.info("Неделя: кандидатов %s, лучшие по весу:", len(candidates))
    for item in candidates[:10]:
        LOG.info(
            "  %.2f [%s, %s] %s",
            item["weight"], item["date"], ", ".join(item["sources"]) or "без источников",
            item["text"][:90],
        )
    chosen: list[dict] = []
    franchises: set[str] = set()
    trailers = 0
    for item in candidates:
        if len(chosen) >= count:
            break
        if len(chosen) >= WEEKLY_MIN_NEWS and item["weight"] < WEEKLY_MIN_WEIGHT:
            LOG.info(
                "Неделя: дальше слабые новости (вес %.2f < %.2f) — выпуск из %s пунктов; "
                "лучшая из отброшенных: %s",
                item["weight"], WEEKLY_MIN_WEIGHT, len(chosen), item["text"][:80],
            )
            break
        reason = repeat_reason(item["text"], [picked["text"] for picked in chosen])
        if reason:
            LOG.info("Неделя: пропуск повтора (%s): %s", reason, item["text"][:80])
            continue
        trailer = is_trailer_lead(item["text"])
        if trailer and trailers >= WEEKLY_MAX_TRAILERS:
            LOG.info(
                "Неделя: трейлеров уже %s, пропуск: %s",
                trailers,
                item["text"][:80],
            )
            continue
        franchise = story_franchise(item["text"])
        if franchise and franchise in franchises:
            LOG.info("Неделя: вторая новость франшизы %s: %s", franchise, item["text"][:80])
            continue
        if franchise:
            franchises.add(franchise)
        chosen.append(item)
        if trailer:
            trailers += 1
    return chosen


def span_label(since: dt.date, until: dt.date) -> str:
    if since.month == until.month:
        return f"{since.day}–{until.day} {MONTHS_RU[until.month]}"
    return f"{since.day} {MONTHS_RU[since.month]} – {until.day} {MONTHS_RU[until.month]}"


def build_weekly_post(today: dt.date, items: list[dict]) -> str:
    """Текст поста. Без слов «Кинодень» и «Новостной дайджест»: по ним бот
    узнаёт дневной дайджест в канале, недельный пост не должен с ним путаться."""
    since, until = week_range(today)
    lines = [f"📅 Главное за неделю: {span_label(since, until)}", ""]
    lines.extend(f"• <b>{item['line']}</b>" for item in items)
    lines += ["", '📰 <a href="https://t.me/vestnikkino">Киновестник</a>']
    return "\n".join(lines)


def weekly_already_posted(state: dict, today: dt.date) -> bool:
    """Рубрика уже выходила на этой неделе (за последние 6 дней)?

    Сравнение только с сегодняшней датой пропустило бы повтор, если запуск
    пришёл с опозданием на следующий день.
    """
    raw = state.get("weekly_post_date")
    try:
        last = dt.date.fromisoformat(raw) if raw else None
    except ValueError:
        return False
    return last is not None and 0 <= (today - last).days <= 6
