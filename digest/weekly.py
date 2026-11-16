"""Рубрика «Главное за неделю»: лучшие новости дневных дайджестов за 7 дней.

Новости берутся из архива (archive.jsonl) уже в опубликованном виде: строки
дневных постов прошли проверку модели и содержат ссылки, поэтому заново
переписывать их не нужно. Отбор — по значимости темы, без повторов одной
истории, не больше одной новости на франшизу и не больше двух трейлеров.

Вес дневной новости (просмотры × тема) для недели не годится. Он мерит
популярность поста в конкретный день: пять каналов, переписавших одну
шутку, дают вес 4.96, а отмена фильма без просмотров — 1.59. На архиве
15.11 это дало пост из кастингов, слухов и рецензий. Поэтому здесь главный
ключ — тема, а просмотры лишь разбивают равенство.
"""

from __future__ import annotations

import datetime as dt
import html
import re

from .constants import LOG, MONTHS_RU
from .ranking import (
    TRAILER_THEME,
    is_trailer_lead,
    significance_factor,
    story_franchise,
    theme_lead,
)
from .text import attach_link, canonical_url, canonical_urls, repeat_reason

WEEKLY_NEWS = 5
WEEKLY_MIN_NEWS = 3
# Пункты сверх WEEKLY_MIN_NEWS — только заметные: 4-е и 5-е места отдаём
# трейлерам, мажорам и прокатным вехам. «Ещё одна обычная новость» в хвосте
# хуже, чем выпуск из четырёх пунктов (12.11: LEGO-набор по «Интерстеллару»).
WEEKLY_EXTRA_MIN_THEME = 1.4
# Трейлеры — самый частый тип новости, и весят они выше кастинга и интервью.
# Без ограничения «Главное за неделю» становится подборкой роликов: на архиве
# 12.11 из пяти пунктов четыре были трейлерами. Оставляем два лучших,
# остальные места — другим темам недели.
WEEKLY_MAX_TRAILERS = 2
# Подтверждение источниками в недельном отборе не участвует: у записей,
# восстановленных из канала задним числом, источников нет вовсе, и любая
# такая новость проигрывала бы по формальному признаку. Число источников
# остаётся в логе — по нему видно, какая история была громкой.
# Рецензии и оценки критиков — мнение, а не событие. Дневному посту такая
# новость нужна (1.4, как трейлер), но в недельном итопе «50% на Rotten
# Tomatoes» проигрывает и роликам, и прокатным вехам. Касса остаётся 1.4:
# «собрал 100 млн при бюджете 44» — это факт.
CRITICS_RE = re.compile(
    r"Rotten Tomatoes|Metacritic|\bIMDb\b|свежест\w*|оценк\w* критик|рецензи\w*",
    re.IGNORECASE,
)
WEEKLY_CRITICS_THEME = 1.2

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


def line_with_link(item: dict) -> str:
    """Пункт недели с ссылкой: если её нет, приписывается источник новости.

    Строка берётся из опубликованного дневного поста, а ссылку в него мог
    не поставить ни канал, ни модель: 10–11.11 и 14.11 из четырёх пунктов
    недели три ушли без ссылки вовсе. Обычно источник — пост канала, откуда
    пришла новость (`permalink`), у записей, восстановленных из канала
    задним числом, — сам дневной пост (`url`).
    """
    line = item.get("line") or ""
    if LINK_RE.search(line):
        return line
    url = item.get("permalink") or item.get("url") or ""
    if not canonical_url(url):
        return line
    return html.escape(attach_link(plain_text(line), url), quote=False)


def week_theme(text: str) -> float:
    """Значимость новости для недельного итога.

    Та же тема, что и в дневном отборе, кроме одного случая: рецензии и оценки
    критиков тема считает как трейлер (1.4), а для недели это мнение, а не
    событие. Касса и сборы остаются 1.4 — это факт.
    """
    theme = significance_factor(text)
    if theme == TRAILER_THEME and CRITICS_RE.search(theme_lead(text)):
        return WEEKLY_CRITICS_THEME
    return theme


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
            text = channel_text or item.get("text") or plain_text(line)
            weight = item.get("weight")
            theme = week_theme(text)
            candidates.append(
                {
                    "line": line,
                    "text": text,
                    "theme": theme,
                    "weight": float(weight) if weight else theme,
                    "sources": item.get("sources") or [],
                    "date": date,
                    "order": index,
                    "url": post.get("url"),
                    # Пост-источник из записи бота: фото недельного поста
                    # берётся из него, а не поиском по названию.
                    "permalink": item.get("permalink") or "",
                }
            )
    return candidates


def select_weekly(posts: list[dict], today: dt.date, count: int = WEEKLY_NEWS) -> list[dict]:
    """Лучшие новости недели: по значимости темы, без повторов истории и франшизы.

    Порядок ключей: тема → событие раньше ролика → свежесть → место в дневном
    посте. Просмотры и число источников сюда не входят: в недельном итоге
    важность события, а не популярность поста в день выхода. Трейлер с
    известным режиссёром тоже получает 1.6, поэтому при равной теме вперёд
    идёт увольнение или отмена.
    """
    candidates = sorted(
        weekly_candidates(posts, today),
        key=lambda item: (
            round(item["theme"], 2),
            not is_trailer_lead(item["text"]),
            item["date"],
            -item["order"],
        ),
        reverse=True,
    )
    LOG.info("Неделя: кандидатов %s, лучшие по значимости:", len(candidates))
    for item in candidates[:10]:
        LOG.info(
            "  тема %.1f, источников %s [%s] %s",
            item["theme"], len(item["sources"]), item["date"], item["text"][:90],
        )
    chosen: list[dict] = []
    franchises: set[str] = set()
    trailers = 0
    for item in candidates:
        if len(chosen) >= count:
            break
        if len(chosen) >= WEEKLY_MIN_NEWS and item["theme"] < WEEKLY_EXTRA_MIN_THEME:
            LOG.info(
                "Неделя: дальше слабые новости (тема %.1f < %.1f) — выпуск из %s пунктов; "
                "лучшая из отброшенных: %s",
                item["theme"], WEEKLY_EXTRA_MIN_THEME, len(chosen), item["text"][:80],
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
    lines.extend(f"• <b>{line_with_link(item)}</b>" for item in items)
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
