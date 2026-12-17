"""Сборка HTML поста: заголовок, новости, именинники, премьеры и локальный fallback."""

from __future__ import annotations

import datetime as dt
import html
from ..constants import MONTHS_RU, NEWS_MAX_SENTENCES
from ..people import age_label, name_with_role
from ..text import strip_emoji
from .links import ensure_news_link, fallback_news_sentence, report_link_gaps
from .texts import news_kind, shorten_news_text


def build_digest(now: dt.datetime, news_lines, celebrities, premieres=None) -> str:
    """Собирает пост целиком. Новости — уже готовый HTML одного-двух предложений.

    Именинники, премьеры, заголовок и подпись собираются кодом: модели
    незачем их переписывать, а переврать имя или возраст она может.
    """
    date_str = f"{now.day} {MONTHS_RU[now.month]} {now.year}"
    lines = [f"🗓 Кинодень: {date_str}", ""]

    if news_lines:
        lines.append("— Новостной дайджест:")
        # Эмодзи из источника — украшение канала, не новость: 21.11 в пост
        # ушло «⚡️Маколей Калкин сыграет…». Шапка и подпись ниже собираются
        # кодом, их значки (🗓, 📰) остаются.
        lines.extend(f"• <b>{strip_emoji(line)}</b>" for line in news_lines)
        lines.append("")

    if premieres:
        lines.append("— Премьеры дня:")
        lines.extend(
            f"• {html.escape(item['title'])} — {html.escape(item['kind'])}"
            for item in premieres
        )
        lines.append("")

    if celebrities:
        lines.append("— Именинники дня:")
        for person in celebrities:
            lines.append(
                f"• <u>{html.escape(name_with_role(person))} "
                f"(<i>{age_label(person)}</i>)</u> - "
                f"{html.escape(person['movies'])}"
            )
        lines.append("")

    lines.append('📰 <a href="https://t.me/vestnikkino">Киновестник</a>')
    return "\n".join(lines)


def build_fallback_digest(
    now: dt.datetime,
    celebrities,
    selected_news,
    premieres=None,
    budgets=None,
) -> str:
    """Пост без модели: из каждой новости берётся первое предложение."""
    lines = [
        fallback_line(
            news,
            budgets[index] if budgets and index < len(budgets) else None,
        )
        for index, news in enumerate(selected_news)
    ]
    report_link_gaps(lines, selected_news)
    return build_digest(now, lines, celebrities, premieres)


def fallback_line(source: str, budget: int | None = None) -> str:
    """Строка из источника: обрезаем по бюджету, ссылку сохраняем.

    Обычная новость и мнение — одно предложение, мажор и трейлер — до двух:
    иначе запасной вариант возвращал в пост длинный мудрёный пересказ.
    """
    kind = news_kind(source)
    max_sentences = NEWS_MAX_SENTENCES.get(kind, 2)
    text = shorten_news_text(source, budget) if budget else source
    return ensure_news_link(
        fallback_news_sentence(text, max_sentences), source
    )
