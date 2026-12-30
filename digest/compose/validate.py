"""Проверка ответа модели: нумерованные строки, факты, цифры, ссылки, мусор."""

from __future__ import annotations

import html
import re
from ..constants import LOG, MAX_NEWS_SENTENCE_CHARS, NEWS_MAX_SENTENCES
from ..filters import JUNK_PATTERNS
from ..text import (
    TRAILER_STAT_RE, TRAILER_WORD_RE, URL_RE, canonical_url, lead_sentence,
    second_sentence, sentence_ends, trailer_views, view_count, without_urls,
)
from .accuracy import news_sentence_ends, release_wording, summary_problems
from .budget import budget_slack
from .links import MARKDOWN_LINK_RE, ensure_news_link
from .texts import news_kind


NUMBERED_LINE_RE = re.compile(r"^\s*(\d{1,2})\s*[.)]\s*(.+?)\s*$")


LLM_LINK_RE = re.compile(r'<a\s+href="([^"]+)"\s*>(.*?)</a>', re.IGNORECASE | re.DOTALL)


NUMBER_RE = re.compile(r"\d+")


# Цифры, ради которых новость и пишут: сборы, убытки, бюджет, оценки.
KEY_FIGURE_RE = re.compile(
    r"\$\s*(\d+)|(\d+)(?:[.,]\d+)?\s*(?:%|млн|млрд|тыс|балл|долл)", re.IGNORECASE
)


def key_figures(source: str) -> set[str]:
    """Главные цифры из первых двух предложений источника (целая часть)."""
    text = without_urls(source)
    ends = list(sentence_ends(text))
    head = text[: ends[1]] if len(ends) > 1 else text
    return {match.group(1) or match.group(2) for match in KEY_FIGURE_RE.finditer(head)}


def check_news_sentence(
    raw: str,
    source: str,
    max_chars: int = MAX_NEWS_SENTENCE_CHARS,
    max_sentences: int = 2,
    slack: int = 0,
) -> tuple[str | None, list[str]]:
    """Проверяет пересказ одной новости и превращает его в безопасный HTML.

    Отбраковка: эхо промпта, больше `max_sentences` предложений, нет точки
    в конце (ответ оборвался), длиннее лимита, ссылка не из источника,
    число, которого нет в источнике (подменённый год, сумма, номер части).
    `max_chars` — бюджет конкретной новости; по умолчанию общий лимит.
    `slack` — допуск поверх бюджета: бюджет это ориентир для модели, а не
    повод выбросить готовую строку (114 символов при бюджете 110 отправили
    её в запасной вариант, и новость потеряла главный факт).
    """
    problems: list[str] = []
    text = raw.strip().lstrip("•*-–— ").strip()
    text = text.replace("**", "")
    text = re.sub(r"</?(?:b|strong|i|em|u)>", "", text, flags=re.IGNORECASE)

    for pattern in JUNK_PATTERNS:
        if pattern.search(text):
            problems.append(f"эхо промпта ({pattern.pattern})")
            break

    allowed = {canonical_url(url) for url in URL_RE.findall(source)}
    allowed.discard("")
    links: list[str] = []
    dropped: list[str] = []

    def keep(url: str, label: str) -> str:
        links.append(
            f'<a href="{html.escape(url, quote=True)}">{html.escape(label)}</a>'
        )
        return f"\x00{len(links) - 1}\x00"

    def stash(match: re.Match) -> str:
        url = html.unescape(match.group(1)).strip()
        label = re.sub(r"<[^>]+>", "", match.group(2)).strip()
        if canonical_url(url) not in allowed:
            # Ссылка не из источника: вырезаем её, но ответ не отбраковываем.
            # Иначе один неверный адрес выбрасывал весь пересказ, шла
            # перегенерация, и часть дней пост оставался без ссылки вовсе.
            dropped.append(url)
            return label
        return keep(url, label)

    def stash_markdown(match: re.Match) -> str:
        """Markdown-ссылка: свою нормализуем в <a>, чужую вырезаем."""
        label, url = match.group(1).strip(), match.group(2).strip()
        if canonical_url(url) not in allowed:
            dropped.append(url)
            return label
        return keep(url, label)

    def stash_bare(match: re.Match) -> str:
        """Голый адрес: свой делаем кликабельным, чужой вырезаем."""
        raw = match.group(0)
        url = raw.rstrip(".,;:!?»\"'")
        trailing = raw[len(url):]
        if canonical_url(url) not in allowed:
            dropped.append(url)
            return trailing
        return keep(url, url) + trailing

    text = LLM_LINK_RE.sub(stash, text)
    text = MARKDOWN_LINK_RE.sub(stash_markdown, text)
    text = URL_RE.sub(stash_bare, text)
    text = re.sub(r"<[^>]+>", "", text)
    if dropped:
        LOG.info(
            "Ссылки не из источника вырезаны: %s",
            ", ".join(url[:80] for url in dropped[:3]),
        )
        # «смотреть: .» — убираем осиротевший пробел перед пунктуацией.
        text = re.sub(r"[ \t]+([.,;:!?…])", r"\1", text)

    if max_sentences >= 2:
        text = release_wording(text)
    if not text.strip():
        problems.append("пустая строка")
    # Подпись может содержать главную цифру. Сам адрес в факты не входит.
    visible_full = re.sub(
        r"\x00(\d+)\x00",
        lambda m: html.unescape(re.sub(r"<[^>]+>", "", links[int(m[1])])),
        text,
    )
    visible = without_urls(visible_full)
    problems.extend(summary_problems(source, visible))
    if len(visible_full) > max_chars + slack:
        problems.append(f"длинно ({len(visible_full)} > {max_chars})")
    if not re.search(r"[.!?…][»\")]*\s*$", text.strip()):
        problems.append("нет точки в конце — ответ оборван")
    ends = list(news_sentence_ends(text.strip()))
    if len(ends) > max_sentences:
        problems.append(
            f"предложений {len(ends)} (больше {max_sentences})"
        )

    source_numbers = set(NUMBER_RE.findall(without_urls(source)))
    extra = [number for number in NUMBER_RE.findall(visible) if number not in source_numbers]
    # 12.11: «Диггер завершает прокат спустя полтора месяца» — без «убытки
    # свыше $250 млн» новость потеряла смысл. Нужна хотя бы одна главная цифра.
    figures = key_figures(source)
    if figures and not figures & set(NUMBER_RE.findall(visible)):
        problems.append(f"потеряна главная цифра ({', '.join(sorted(figures))})")
    lead = lead_sentence(source)
    if TRAILER_WORD_RE.search(lead) and TRAILER_STAT_RE.search(lead):
        views = trailer_views(source)
        if views and view_count(visible) != views:
            problems.append("потеряны или изменены просмотры ролика либо срок")
        record = re.search(r"\bрекорд\w*", lead, re.I) or re.match(
            r"Это (?:новый )?рекорд\b", second_sentence(source), re.I
        )
        if record and not (
            re.search(r"\bрекорд\w*", visible, re.I) and re.search(r"\bпросмотр\w*", visible, re.I)
        ):
            problems.append("потерян рекорд просмотров ролика")
    if extra:
        problems.append(f"числа не из источника: {', '.join(extra[:3])}")

    if problems:
        return None, problems

    result = html.escape(text.strip())
    for index, link in enumerate(links):
        result = result.replace(f"\x00{index}\x00", link)
    result = re.sub(r'\b([Тт]изер-)(<a href="[^"]+">)(трейлер\w*</a>)', r'\2\1\3', result)
    return result, []


def _numbered_items(text: str, sources: list[str]) -> tuple[dict[int, str], list[str]]:
    """Нумерованные строки ответа модели и ошибки разбора."""
    text = text.replace("```html", "").replace("```", "")
    items: dict[int, str] = {}
    reasons: list[str] = []
    for line in text.splitlines():
        if not line.strip():
            continue
        match = NUMBERED_LINE_RE.match(line)
        if not match:
            LOG.info("Ответ модели: строка без номера пропущена: %s", line.strip()[:80])
            continue
        number = int(match.group(1))
        if number in items:
            reasons.append(f"номер {number} повторяется")
        items[number] = match.group(2)

    expected = set(range(1, len(sources) + 1))
    if set(items) != expected:
        reasons.append(f"номера строк {sorted(items)}, ждали {sorted(expected)}")
    return items, reasons


def parse_llm_news(text: str, sources: list[str]) -> tuple[list[str] | None, list[str]]:
    """Разбирает ответ модели: ровно len(sources) пронумерованных предложений.

    Строгий вариант: любая проблема отбраковывает весь ответ. Оставлен для
    проверок и совместимости; генерация использует мягкий разбор ниже.
    """
    items, reasons = _numbered_items(text, sources)
    if reasons:
        return None, reasons

    result: list[str] = []
    for number, source in enumerate(sources, 1):
        sentence, problems = check_news_sentence(items[number], source)
        if problems:
            reasons.append(f"новость {number}: " + "; ".join(problems))
        else:
            result.append(ensure_news_link(sentence, source))
    return (None, reasons) if reasons else (result, [])


def parse_llm_news_lenient(
    text: str,
    sources: list[str],
    budgets: list[int],
) -> tuple[list[str | None] | None, list[str]]:
    """Мягкий разбор: плохую строку чиним, а не выбрасываем весь пост.

    Нумерация и число строк проверяются строго (иначе ответ не разобрать).
    Каждая строка проверяется со своим бюджетом; не прошедшая строка
    возвращается как None — вызывающий заменит её пересказом источника.
    """
    items, reasons = _numbered_items(text, sources)
    if reasons:
        return None, reasons
    lines: list[str | None] = []
    problems: list[str] = []
    for number, (source, budget) in enumerate(zip(sources, budgets), 1):
        kind = news_kind(source)
        sentence, line_problems = check_news_sentence(
            items[number],
            source,
            max_chars=budget,
            max_sentences=NEWS_MAX_SENTENCES.get(kind, 2),
            slack=budget_slack(budget),
        )
        if line_problems:
            problems.append(f"новость {number}: " + "; ".join(line_problems))
            lines.append(None)
        else:
            lines.append(ensure_news_link(sentence, source))
    return lines, problems
