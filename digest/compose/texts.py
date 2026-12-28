"""Тип новости по теме (`news_kind`) и обрезка текста новости без учёта длины ссылок (`shorten_news_text`)."""

from __future__ import annotations

import re
from ..ranking import MAJOR_THEME, MINOR_THEME, TRAILER_THEME, is_trailer_lead, significance_factor
from ..text import (
    QUOTED_TITLE_RE, TRAILER_WORD_RE, URL_RE, lead_sentence, sentence_ends,
    trailer_views, view_count,
)


def news_kind(text: str) -> str:
    """Тип новости для бюджета длины."""
    theme = significance_factor(text)
    if theme <= MINOR_THEME:
        return "кастинг/мнение"
    if is_trailer_lead(text):
        return "трейлер"
    if theme >= MAJOR_THEME:
        return "мажор"
    if theme >= TRAILER_THEME:
        return "реакция"
    return "обычная"


def _mask_urls(text: str) -> tuple[str, list[int]]:
    """Текст с адресами-заглушками и карта «позиция заглушки → позиция в тексте».

    Ссылка в Telegram не видна (у неё есть подпись), поэтому её длина не
    должна съедать бюджет новости: иначе «Скрудж» с длинным адресом Variety
    обрезался до одного названия.
    """
    parts: list[str] = []
    positions: list[int] = []
    pos = 0
    for match in URL_RE.finditer(text):
        start, end = match.span()
        parts.append(text[pos:start])
        positions.extend(range(pos, start))
        parts.append(" ")
        positions.append(start)
        pos = end
    parts.append(text[pos:])
    positions.extend(range(pos, len(text)))
    return "".join(parts), positions


def view_record_line(text: str, limit: int | None) -> str | None:
    """Короткий запасной текст для рекорда с числом и названием ролика."""
    views = trailer_views(text)
    if not views:
        return None
    lead = lead_sentence(text)
    # Не переносим в запасную строку названия из справки о режиссёре.
    marker = TRAILER_WORD_RE.search(lead)
    title = QUOTED_TITLE_RE.search(lead, marker.end()) if marker else None
    if not title or not re.search(r"\b(?:поставил|установил|побил)\w* рекорд по просмотрам\b", lead, re.I):
        return None
    kind = "Тизер" if marker[0].lower().startswith("тизер") else "Трейлер"
    line = f"{kind} «{title[0][1:-1]}» набрал рекордные {views.number} {views.unit} просмотров"
    line += " за первые сутки." if views.first_day else "."
    return line if limit is None or len(line) <= limit else None


def shorten_news_text(text: str, limit: int = 320) -> str:
    """Обрезает новость по границе предложения, чтобы не рвать слово на полуслове."""
    text = re.sub(r"\s+", " ", text).strip()
    masked, positions = _mask_urls(text)
    if len(masked) <= limit:
        return text

    # В длинном RSS число бывает только в конце. Заменяем предысторию
    # короткой второй фразой и оставляем заголовок с его исходной ссылкой.
    views = trailer_views(text)
    if views and not view_count(lead_sentence(text)):
        first = next(sentence_ends(masked), None)
        detail = f" Ролик набрал {views.number} {views.unit} просмотров"
        detail += " за первые сутки." if views.first_day else "."
        if first and first + len(detail) <= limit:
            return text[:positions[first - 1] + 1].strip() + detail

    min_useful = min(90, limit // 2)
    ends = [end for end in sentence_ends(masked) if min_useful <= end <= limit]
    if ends:
        return text[: positions[ends[-1] - 1] + 1].strip()

    window = masked[:limit]
    cut = window.rfind(" ")
    if cut >= min_useful:
        return text[: positions[cut]].rstrip(" ,;:-—") + "…"

    # До лимита пробела нет: не режем слово или URL на полуслове — берём
    # ближайший пробел после лимита, даже если строка станет чуть длиннее.
    next_space = masked.find(" ", limit)
    if next_space != -1:
        return text[: positions[next_space]].rstrip(" ,;:-—") + "…"
    # Пробелов нет вовсе — резать нечего, отдаём текст как есть.
    return text + "…"
