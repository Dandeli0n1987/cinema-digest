"""Тип новости по теме (`news_kind`) и обрезка текста новости без учёта длины ссылок (`shorten_news_text`)."""

from __future__ import annotations

import re
from ..ranking import MAJOR_THEME, MINOR_THEME, TRAILER_THEME, is_trailer_lead, significance_factor
from ..text import URL_RE, sentence_ends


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


def shorten_news_text(text: str, limit: int = 320) -> str:
    """Обрезает новость по границе предложения, чтобы не рвать слово на полуслове."""
    text = re.sub(r"\s+", " ", text).strip()
    masked, positions = _mask_urls(text)
    if len(masked) <= limit:
        return text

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
