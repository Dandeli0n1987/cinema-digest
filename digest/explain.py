"""Режим объяснений: почему новость так оценена и почему не попала в пост.

Здесь только сборка машинного следа из готовых правил `digest.policy`:
- `theme_record` — тема новости и цепочка сработавших правил (`RuleHit`);
- `filter_record` — результат фильтров (`FilterHit`: id, причина, группа);
- `explain_text` — офлайн-разбор одной строки для `tools/explain.py`;
- `build_report` / `write_report` — JSON-отчёт запуска с `--explain`
  (кандидаты отбора: вес, тема с правилами, взят ли и почему нет).

След отбора по кандидатам собирает `clusters.selection_report` и
`select_top_clusters(..., explain=[...])`; `news.get_top_channel_news`
пробрасывает список, `pipeline.run_daily` пишет отчёт в файл.
"""

from __future__ import annotations

import json
from pathlib import Path

from .policy import rate_story, screen_text, week_rating


def theme_record(
    text: str,
    *,
    sources=(),
    posts: list[dict] | None = None,
    weekly: bool = False,
) -> dict:
    """Тема новости и её цепочка правил: что сработало и что изменило."""
    verdict = week_rating(text) if weekly else rate_story(text, sources=sources, posts=posts)
    return {
        "theme": verdict.theme,
        "rules": list(verdict.rules),
        "hits": [
            {
                "rule": hit.rule,
                "effect": hit.effect,
                "before": hit.before,
                "after": hit.after,
                "note": hit.note,
            }
            for hit in verdict.hits
        ],
    }


def filter_record(text: str) -> dict:
    """Результат фильтров новости: проходит ли и какое правило сработало."""
    hit = screen_text(text)
    if hit is None:
        return {"passed": True, "rule": "", "reason": "", "group": ""}
    return {
        "passed": False,
        "rule": hit.rule,
        "reason": hit.reason,
        "group": hit.group,
    }


def explain_text(
    text: str,
    *,
    weekly: bool = False,
    sources=(),
    posts: list[dict] | None = None,
) -> dict:
    """Полный офлайн-разбор одной новости: фильтр, тема и правила темы."""
    return {
        "text": text,
        "filter": filter_record(text),
        "theme": theme_record(text, sources=sources, posts=posts, weekly=weekly),
    }


def build_report(day: str, candidates: list[dict], final_news: list[str]) -> dict:
    """Отчёт запуска: дата, что вышло в пост и след по всем кандидатам отбора."""
    return {
        "date": day,
        "final_news": list(final_news),
        "candidates": [dict(candidate) for candidate in candidates],
    }


def write_report(path: str | Path, report: dict) -> Path:
    """Записать отчёт в UTF-8 JSON (LF, без BOM); вернуть путь."""
    target = Path(path)
    target.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return target
