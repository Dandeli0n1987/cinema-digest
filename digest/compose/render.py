"""Сборка HTML поста: заголовок, секции-рубрики и локальный fallback.

Тексты рубрик живут в `sections.py` (`POST_SECTIONS`); здесь — только
склейка заголовка, секций с пустой строкой между ними и локальный fallback.
"""

from __future__ import annotations

import datetime as dt

from ..constants import NEWS_MAX_SENTENCES
from .accuracy import source_summary
from .links import ensure_news_link, fallback_news_sentence, report_link_gaps
from .sections import POST_SECTIONS, PostContext, PostSection, render_header
from .texts import news_kind, shorten_news_text, view_record_line


def build_digest(
    now: dt.datetime,
    news_lines,
    celebrities,
    premieres=None,
    sections: tuple[PostSection, ...] | None = None,
) -> str:
    """Собирает пост целиком. Новости — уже готовый HTML одного-двух предложений.

    Именинники, премьеры, заголовок и подпись собираются кодом: модели
    незачем их переписывать, а переврать имя или возраст она может.
    Порядок и состав рубрик — `sections.POST_SECTIONS`; свой набор секций
    можно передать параметром `sections` (например, в тесте новой рубрики).
    """
    context = PostContext(
        now=now,
        news_lines=list(news_lines or []),
        celebrities=list(celebrities or []),
        premieres=list(premieres or []),
    )
    lines = [render_header(now)]
    for section in POST_SECTIONS if sections is None else sections:
        block = section.render(context)
        if block:
            lines.append("")
            lines.extend(block)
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
    text = view_record_line(source, budget) or source_summary(source, budget)
    if not text:
        text = shorten_news_text(source, budget) if budget else source
    return ensure_news_link(
        fallback_news_sentence(text, max_sentences), source
    )
