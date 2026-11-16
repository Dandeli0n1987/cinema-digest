"""Здоровье бота: что сломалось в запуске и сводка за неделю для админа.

Сбои источников не роняют пост — бот обходит их запасными путями. Поэтому
они видны только в логах, и тихая деградация (лента умерла, Wikidata лежит
неделю, пост собирается без модели) может длиться долго. Здесь каждый
запуск оставляет короткую запись в state.json, а по понедельникам админ
получает сводку за 7 дней.
"""

from __future__ import annotations

import datetime as dt
import logging
import re
import time
from collections import Counter

from .config import Config
from .constants import LOG, MONTHS_RU
from .http import post_request, tg_ok, tg_url

# Какой источник упал — по началу предупреждения в логе.
SOURCE_PATTERNS = (
    (re.compile(r"^Канал @(\S+?): не удалось"), "канал @{}"),
    (re.compile(r"^RSS (\S+?): не удалось"), "RSS {}"),
    (re.compile(r"^RSS: не удалось разобрать"), "RSS: битый XML"),
    (re.compile(r"^Wikidata"), "Wikidata"),
    (re.compile(r"^Wikipedia"), "Wikipedia"),
    (re.compile(r"^ru-wiki"), "просмотры ru-wiki"),
    (re.compile(r"^TMDB премьеры"), "TMDB премьеры"),
    (re.compile(r"^TMDB"), "TMDB"),
    (re.compile(r"^Gemini (\S+?):"), "Gemini {}"),
    (re.compile(r"^Yandex AI Studio \[(.+?)\]"), "Yandex {}"),
    (re.compile(r"^Не удалось загрузить фото"), "фото именинников"),
    (re.compile(r"^Не удалось прочитать сообщения из чата|^getUpdates"), "сообщения боту"),
    (re.compile(r"^Прошлый дайджест: не удалось"), "канал дайджеста"),
    (re.compile(r"^Навигация:"), "навигация"),
    (re.compile(r"^Ссылка новости"), "потерянная ссылка в новости"),
    (re.compile(r"^Дайджест опубликован без разметки"), "пост без разметки"),
)
WRITER_RE = re.compile(r"(?:Новости переписаны|Повторная генерация) через (.+?) (?:и )?прошл")
FALLBACK_MARK = "собираю текст локально"
KEEP_RECORDS = 30


class HealthCollector(logging.Handler):
    """Собирает сбои источников и то, чем написан пост, из логов запуска."""

    def __init__(self) -> None:
        super().__init__(level=logging.INFO)
        self.problems: set[str] = set()
        self.writer: str | None = None

    def emit(self, record: logging.LogRecord) -> None:
        try:
            message = record.getMessage()
        except Exception:  # noqa: BLE001
            return
        match = WRITER_RE.search(message)
        if match:
            self.writer = match.group(1)
        elif FALLBACK_MARK in message:
            self.writer = "без модели"
        if record.levelno < logging.WARNING:
            return
        for pattern, label in SOURCE_PATTERNS:
            found = pattern.search(message)
            if found:
                self.problems.add(label.format(*found.groups()))
                return

    def record(self, day: dt.date, *, news: int, people: int, premieres: int) -> dict:
        return {
            "date": day.isoformat(),
            "news": news,
            "people": people,
            "premieres": premieres,
            "writer": self.writer or "неизвестно",
            "problems": sorted(self.problems),
        }


class StageTimer:
    """Время по этапам запуска: где бот тратит минуты, видно в логе и итоге."""

    def __init__(self) -> None:
        self.started = time.monotonic()
        self.stages: list[tuple[str, float]] = []
        self._current: tuple[str, float] | None = None

    def mark(self, name: str) -> None:
        """Закрывает текущий этап и начинает новый."""
        self.finish()
        LOG.info("── Этап: %s", name)
        self._current = (name, time.monotonic())

    def finish(self) -> None:
        if self._current:
            name, began = self._current
            seconds = time.monotonic() - began
            self.stages.append((name, seconds))
            LOG.info("── Этап «%s» занял %.1f с", name, seconds)
            self._current = None

    def summary(self) -> str:
        self.finish()
        total = time.monotonic() - self.started
        parts = ", ".join(f"{name} {seconds:.1f} с" for name, seconds in self.stages)
        return f"{parts}; всего {total:.1f} с" if parts else f"всего {total:.1f} с"


def add_record(state: dict, record: dict) -> None:
    history = [item for item in state.get("health", []) if item.get("date") != record["date"]]
    history.append(record)
    state["health"] = history[-KEEP_RECORDS:]


def weekly_summary(history: list[dict], today: dt.date) -> str | None:
    """Сводка за 7 дней до сегодняшнего включительно; None, если записей нет."""
    since = today - dt.timedelta(days=6)
    week = [item for item in history if since.isoformat() <= item.get("date", "") <= today.isoformat()]
    if not week:
        return None
    days = len(week)

    def span(day: dt.date) -> str:
        return f"{day.day} {MONTHS_RU[day.month]}"

    lines = [f"🩺 Здоровье дайджеста за {span(since)} – {span(today)}", ""]
    lines.append(f"Постов: {days}")

    writers = Counter(item.get("writer", "неизвестно") for item in week)
    lines.append("Чем написаны новости: " + ", ".join(f"{name} — {count}" for name, count in writers.most_common()))
    no_model = writers.get("без модели", 0)

    short_news = sum(1 for item in week if item.get("news", 0) < 3)
    no_people = sum(1 for item in week if not item.get("people"))
    no_premieres = sum(1 for item in week if not item.get("premieres"))
    lines.append(f"Дней меньше чем с 3 новостями: {short_news}")
    lines.append(f"Дней без именинников: {no_people}")
    lines.append(f"Дней без премьер: {no_premieres}")

    problems = Counter(label for item in week for label in item.get("problems", []))
    lines.append("")
    if problems:
        lines.append("Сбои источников (дней из %s):" % days)
        lines.extend(f"• {label} — {count}" for label, count in problems.most_common())
    else:
        lines.append("Сбоев источников не было ✅")

    alarms = []
    if no_model >= 2:
        alarms.append(f"пост {no_model} раз(а) собран без модели — проверьте ключи и квоты")
    if no_people >= 2:
        alarms.append("несколько дней без именинников — проверьте Wikidata/TMDB")
    dead = [label for label, count in problems.items() if count == days and days >= 3]
    if dead:
        alarms.append("каждый день падает: " + ", ".join(sorted(dead)))
    if alarms:
        lines.append("")
        lines.append("⚠️ Обратить внимание:")
        lines.extend(f"• {item}" for item in alarms)
    return "\n".join(lines)


def should_send_weekly(state: dict, today: dt.date) -> bool:
    """Сводка уходит по понедельникам, один раз."""
    return today.weekday() == 0 and state.get("health_report_date") != today.isoformat()


def send_admin_message(cfg: Config, text: str) -> bool:
    if not cfg.admin_chat_id:
        LOG.info("TELEGRAM_ADMIN_CHAT_ID не задан — сводка только в логе")
        return False
    try:
        response = post_request(
            tg_url(cfg, "sendMessage"),
            data={"chat_id": cfg.admin_chat_id, "text": text, "disable_web_page_preview": True},
            timeout=15,
        )
    except Exception as exc:  # noqa: BLE001
        LOG.warning("Сводка здоровья не отправлена: %s", exc)
        return False
    if not tg_ok(response):
        LOG.warning("Сводка здоровья не отправлена: HTTP %s", response.status_code)
        return False
    return True
