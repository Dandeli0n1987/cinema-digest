"""Недельный отчёт «что заходит»: просмотры постов и темы главной новости.

Считается по архиву (просмотры берутся из канала). Свежие посты не берём:
за два дня они ещё не набрали своё, и сравнение вышло бы нечестным.
"""

from __future__ import annotations

import datetime as dt
import re
import statistics

from .ranking import significance_factor

MATURE_DAYS = 2
WINDOW_DAYS = 56
MIN_GROUP = 3
WEEKDAYS = ("понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье")


def post_views(record: dict) -> int | None:
    views = (record.get("channel") or {}).get("views") or record.get("views") or {}
    count = views.get("count")
    return count if isinstance(count, int) and count > 0 else None


def lead_news(record: dict) -> str:
    """Главная (первая) новость поста в том виде, как её увидели читатели."""
    news = (record.get("channel") or {}).get("news") or record.get("news") or []
    return str(news[0].get("text") or "") if news else ""


def theme_label(text: str) -> str:
    weight = significance_factor(text)
    if weight >= 1.6:
        return "крупное событие"
    if weight >= 1.4:
        return "трейлер или оценки критиков"
    if weight > 0.5:
        return "обычная новость"
    return "мелочь (кадры, мнения, кастинг)"


def rated_posts(records: list[dict], today: dt.date, days: int) -> list[dict]:
    """Посты за последние `days` дней, кроме слишком свежих, с просмотрами."""
    newest = today - dt.timedelta(days=MATURE_DAYS)
    oldest = today - dt.timedelta(days=days)
    out = []
    for record in records:
        try:
            day = dt.date.fromisoformat(record.get("date", ""))
        except ValueError:
            continue
        views = post_views(record)
        if views and oldest <= day <= newest:
            out.append({"date": day, "views": views, "lead": lead_news(record)})
    return out


def _short(text: str, limit: int = 70) -> str:
    text = re.sub(r"\s+", " ", re.sub(r"\(https?://[^)]*\)", "", text)).strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def build_report(records: list[dict], today: dt.date) -> str | None:
    week = rated_posts(records, today, 7 + MATURE_DAYS)
    if len(week) < MIN_GROUP:
        return None
    avg = statistics.mean(post["views"] for post in week)
    lines = [f"📊 Что заходит: неделя до {today.day:02d}.{today.month:02d}", ""]

    before = [
        post for post in rated_posts(records, today, 14 + MATURE_DAYS)
        if post["date"] < min(item["date"] for item in week)
    ]
    trend = ""
    if len(before) >= MIN_GROUP:
        prev = statistics.mean(post["views"] for post in before)
        trend = f" ({(avg - prev) / prev:+.0%} к прошлой неделе)"
    lines.append(f"Средние просмотры поста: {avg:.0f}{trend}, постов {len(week)}")
    best = max(week, key=lambda post: post["views"])
    worst = min(week, key=lambda post: post["views"])
    lines.append(f"Лучший: {best['date']:%d.%m}, {best['views']} — {_short(best['lead'])}")
    if worst is not best:
        lines.append(f"Слабый: {worst['date']:%d.%m}, {worst['views']} — {_short(worst['lead'])}")

    history = rated_posts(records, today, WINDOW_DAYS)
    groups: dict[str, list[int]] = {}
    for post in history:
        if post["lead"]:
            groups.setdefault(theme_label(post["lead"]), []).append(post["views"])
    groups = {name: values for name, values in groups.items() if len(values) >= MIN_GROUP}
    if len(groups) > 1:
        lines += ["", f"Тема главной новости, средние просмотры за {WINDOW_DAYS // 7} недель:"]
        for name, values in sorted(groups.items(), key=lambda item: -statistics.mean(item[1])):
            lines.append(f"• {name}: {statistics.mean(values):.0f} (постов {len(values)})")

    by_day: dict[int, list[int]] = {}
    for post in history:
        by_day.setdefault(post["date"].weekday(), []).append(post["views"])
    by_day = {day: values for day, values in by_day.items() if len(values) >= MIN_GROUP}
    if len(by_day) > 1:
        top = max(by_day, key=lambda day: statistics.mean(by_day[day]))
        low = min(by_day, key=lambda day: statistics.mean(by_day[day]))
        lines += [
            "",
            f"По дням недели: лучший — {WEEKDAYS[top]} ({statistics.mean(by_day[top]):.0f}), "
            f"слабый — {WEEKDAYS[low]} ({statistics.mean(by_day[low]):.0f}).",
        ]
    lines += ["", "Просмотры считаются без последних двух дней: свежие посты ещё добирают."]
    return "\n".join(lines)
