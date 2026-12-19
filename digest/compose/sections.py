"""Рубрики поста как секции с общим контрактом.

Пост собирается из упорядоченного списка секций `POST_SECTIONS`: каждая
получает `PostContext(now, news_lines, celebrities, premieres)` и возвращает
список HTML-строк (или пустой список — тогда секции в посте нет). Заголовок
с датой и пустые строки-разделители добавляет `render.build_digest`.

- `news_section` — «Новостной дайджест» (строки уже переписаны моделью);
- `premieres_section` — «Премьеры дня»;
- `celebrities_section` — «Именинники дня»;
- `footer_section` — подпись канала.

Новая рубрика = новая функция-секция (обычно отдельным модулем рядом) и
запись в `POST_SECTIONS` в нужном месте порядка. Секции без новостей входят
в фиксированную часть бюджета поста: `budget.plan_news_budgets` считает её
через `build_digest(now, [], celebrities, premieres)`, так что текст новой
рубрики автоматически учитывается в бюджете новостей.
"""

from __future__ import annotations

import datetime as dt
import html
from dataclasses import dataclass, field
from typing import Callable

from ..constants import MONTHS_RU
from ..people import age_label, name_with_role
from ..text import strip_emoji


@dataclass(frozen=True)
class PostContext:
    """Данные поста, которые видят секции при сборке."""

    now: dt.datetime
    news_lines: list[str] = field(default_factory=list)
    celebrities: list[dict] = field(default_factory=list)
    premieres: list[dict] = field(default_factory=list)


@dataclass(frozen=True)
class PostSection:
    """Именованная секция поста: `name` для логов/тестов, `render` — текст."""

    name: str
    render: Callable[[PostContext], list[str]]


def render_header(now: dt.datetime) -> str:
    """Первая строка поста с датой кинодня."""
    return f"🗓 Кинодень: {now.day} {MONTHS_RU[now.month]} {now.year}"


def news_section(context: PostContext) -> list[str]:
    """«Новостной дайджест»: готовые HTML-строки новостей под жирным шрифтом."""
    if not context.news_lines:
        return []
    lines = ["— Новостной дайджест:"]
    # Эмодзи из источника — украшение канала, не новость: 21.11 в пост
    # ушло «⚡️Маколей Калкин сыграет…». Шапка и подпись ниже собираются
    # кодом, их значки (🗓, 📰) остаются.
    lines.extend(f"• <b>{strip_emoji(line)}</b>" for line in context.news_lines)
    return lines


def premieres_section(context: PostContext) -> list[str]:
    """«Премьеры дня»: название и вид (фильм/сериал) из TMDB."""
    if not context.premieres:
        return []
    lines = ["— Премьеры дня:"]
    lines.extend(
        f"• {html.escape(item['title'])} — {html.escape(item['kind'])}"
        for item in context.premieres
    )
    return lines


def celebrities_section(context: PostContext) -> list[str]:
    """«Именинники дня»: имя с ролью, возраст и известные фильмы."""
    if not context.celebrities:
        return []
    lines = ["— Именинники дня:"]
    for person in context.celebrities:
        lines.append(
            f"• <u>{html.escape(name_with_role(person))} "
            f"(<i>{age_label(person)}</i>)</u> - "
            f"{html.escape(person['movies'])}"
        )
    return lines


def footer_section(context: PostContext) -> list[str]:
    """Подпись канала — всегда последняя строка поста."""
    return ['📰 <a href="https://t.me/vestnikkino">Киновестник</a>']


# Порядок рубрик в посте. Новая рубрика — новая функция-секция и запись здесь.
POST_SECTIONS: tuple[PostSection, ...] = (
    PostSection("news", news_section),
    PostSection("premieres", premieres_section),
    PostSection("celebrities", celebrities_section),
    PostSection("footer", footer_section),
)
