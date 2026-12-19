"""Бюджет длины поста и новостей: типы новостей, масштабирование, план бюджетов."""

from __future__ import annotations

import datetime as dt
from ..constants import LOG
from ..text import visible_length
from dataclasses import dataclass
from .render import build_digest
from .texts import news_kind


# Бюджет поста и новостей. 1024 — подпись к фото: если пост длиннее,
# publish отправит его текстом (до 4096). Фиксированная часть (заголовок,
# премьеры, именинники, подпись) считается до выбора длины, остаток делим
# по значимости новости: мажору больше слов, мнению — меньше.
POST_LIMIT = 1024


POST_RESERVE = 80


MIN_THIRD_NEWS_BUDGET = 120


NEWS_BUDGETS = {
    "мажор": 220,
    "трейлер": 160,
    "реакция": 160,
    "обычная": 140,
    "кастинг/мнение": 110,
}


NEWS_MIN_BUDGETS = {
    "мажор": 160,
    "трейлер": 120,
    "реакция": 120,
    "обычная": 110,
    "кастинг/мнение": 90,
}


# Допуск к бюджету строки. 21.11 модель написала 114 символов при бюджете
# 110 — проверка отбросила строку целиком, запасной вариант взял первое
# предложение источника, и из новости про «Один дома» пропало «фильм на
# ранней стадии разработки». Бюджет — ориентир для модели; небольшой перебор
# дешевле потерянного факта (общий лимит поста проверяется отдельно).
NEWS_BUDGET_SLACK_RATIO = 0.1


NEWS_BUDGET_SLACK_MIN = 12


def budget_slack(budget: int) -> int:
    """Насколько строке можно перебрать бюджет без отбраковки."""
    return max(NEWS_BUDGET_SLACK_MIN, int(round(budget * NEWS_BUDGET_SLACK_RATIO)))


@dataclass(frozen=True)
class NewsPlan:
    """Что и с каким бюджетом пойдёт в пост."""

    news: list[str]
    kinds: list[str]
    budgets: list[int]
    fixed_length: int = 0
    available: int = 0


def _scale_budgets(budgets: list[int], kinds: list[str], available: int) -> list[int]:
    """Ужимает бюджеты под остаток, но не ниже минимумов."""
    total = sum(budgets)
    if total <= available:
        return budgets
    mins = [NEWS_MIN_BUDGETS[kind] for kind in kinds]
    minimum = sum(mins)
    if minimum >= available:
        return mins
    factor = (available - minimum) / max(1, total - minimum)
    return [
        minimum_budget + max(0, int(round((base - minimum_budget) * factor)))
        for base, minimum_budget in zip(budgets, mins)
    ]


def plan_news_budgets(
    news,
    celebrities,
    premieres,
    now: dt.datetime,
    limit: int = POST_LIMIT,
) -> NewsPlan:
    """Считает бюджеты новостей от фактического остатка поста.

    Фиксированная часть поста (заголовок, премьеры, именинники, подпись)
    известна до генерации. Остаток делим по типам: мажору больше слов,
    трейлеру и реакции — середина, кастингу и мнению — минимум. Третья
    новость остаётся только если на неё есть хотя бы MIN_THIRD_NEWS_BUDGET;
    иначе лучше две сильные, чем три обрезанные.
    """
    news = [str(item) for item in news]
    premieres = premieres or []
    if not news:
        return NewsPlan([], [], [])
    fixed_length = visible_length(build_digest(now, [], celebrities, premieres))
    available = max(0, limit - fixed_length - POST_RESERVE)
    kinds = [news_kind(item) for item in news]
    budgets = [NEWS_BUDGETS[kind] for kind in kinds]

    while len(news) > 2:
        first_two_min = sum(NEWS_MIN_BUDGETS[kind] for kind in kinds[:2])
        if available >= first_two_min + MIN_THIRD_NEWS_BUDGET:
            break
        dropped = news.pop()
        LOG.info(
            "Бюджет длины: третья новость не влезает (остаток %s), оставляю две: %s",
            available, dropped[:90],
        )
        kinds.pop()
        budgets.pop()

    if len(news) == 3:
        budgets[2] = max(budgets[2], MIN_THIRD_NEWS_BUDGET)
        first_two = _scale_budgets(
            budgets[:2], kinds[:2], max(0, available - budgets[2])
        )
        budgets = first_two + [budgets[2]]
    else:
        budgets = _scale_budgets(budgets, kinds, available)

    if sum(budgets) > available:
        LOG.info(
            "Бюджет длины: минимумы (%s) больше остатка (%s) — пост уйдёт текстом",
            sum(budgets), available,
        )
    LOG.info(
        "Бюджет длины: фиксированная часть %s, на новости %s, бюджеты %s (%s)",
        fixed_length, available,
        ", ".join(f"{kind} {budget}" for kind, budget in zip(kinds, budgets)),
        "с коллажем" if fixed_length + sum(budgets) + POST_RESERVE <= limit
        else "без коллажа",
    )
    return NewsPlan(news, kinds, budgets, fixed_length, available)
