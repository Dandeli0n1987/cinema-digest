"""Отчёт «что заходит». Сеть не нужна."""

import datetime as dt
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from digest.report import build_report  # noqa: E402

TODAY = dt.date(2026, 11, 16)  # понедельник


def record(day, views, lead="Вышел трейлер фильма «Тест». Подробности."):
    return {"date": day.isoformat(), "views": {"count": views}, "news": [{"text": lead}]}


class ReportTests(unittest.TestCase):
    def test_too_little_data(self):
        self.assertIsNone(build_report([record(TODAY - dt.timedelta(days=3), 50)], TODAY))

    def test_report_ignores_fresh_posts_and_shows_trend(self):
        records = [record(TODAY - dt.timedelta(days=n), 100 + n) for n in range(2, 16)]
        records.append(record(TODAY - dt.timedelta(days=1), 1))  # свежий — не считается
        text = build_report(records, TODAY)
        self.assertIn("Средние просмотры поста", text)
        self.assertIn("к прошлой неделе", text)
        self.assertNotIn("Слабый: 15.11", text)

    def test_theme_groups(self):
        records = []
        for n in range(2, 30):
            lead = "Умер режиссёр Тест." if n % 2 else "Вышел трейлер фильма «Тест»."
            records.append(record(TODAY - dt.timedelta(days=n), 200 if n % 2 else 100, lead))
        text = build_report(records, TODAY)
        self.assertIn("крупное событие: 200", text)
        self.assertIn("трейлер или оценки критиков: 100", text)


if __name__ == "__main__":
    unittest.main()
