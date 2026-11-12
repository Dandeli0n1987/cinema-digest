"""Здоровье бота и снимки запусков. Сеть не нужна."""

import datetime as dt
import json
import logging
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import main as m  # noqa: E402
from digest import health  # noqa: E402
from digest.recorder import SourceRecorder  # noqa: E402
from test_digest import make_cfg  # noqa: E402

LOG = logging.getLogger("cinema-digest")


class CollectorTest(unittest.TestCase):
    def collect(self, *messages):
        collector = health.HealthCollector()
        LOG.addHandler(collector)
        old_level = LOG.level
        LOG.setLevel(logging.INFO)
        try:
            for level, text in messages:
                LOG.log(level, text)
        finally:
            LOG.removeHandler(collector)
            LOG.setLevel(old_level)
        return collector

    def test_sources_and_writer(self):
        c = self.collect(
            (logging.WARNING, "RSS kinonews.ru: не удалось прочитать: ConnectionError"),
            (logging.WARNING, "Wikidata query.wikidata.org: ConnectionError"),
            (logging.WARNING, "Gemini gemini-3.8-flash: HTTP 429"),
            (logging.WARNING, "Канал @qewbsnews: не удалось прочитать: Timeout"),
            (logging.INFO, "Новости переписаны через Gemini и прошли проверку"),
        )
        record = c.record(dt.date(2026, 11, 12), news=3, people=3, premieres=0)
        self.assertEqual(record["writer"], "Gemini")
        self.assertEqual(
            record["problems"],
            sorted(["RSS kinonews.ru", "Wikidata", "Gemini gemini-3.8-flash", "канал @qewbsnews"]),
        )

    def test_fallback_writer(self):
        c = self.collect((logging.WARNING, "Все модели недоступны или отбракованы, собираю текст локально"))
        self.assertEqual(c.writer, "без модели")

    def test_info_is_not_a_problem(self):
        c = self.collect((logging.INFO, "RSS kinonews.ru: не удалось прочитать"))
        self.assertEqual(c.problems, set())


class SummaryTest(unittest.TestCase):
    def week(self):
        today = dt.date(2026, 11, 16)  # понедельник
        records = []
        for back in range(7):
            day = today - dt.timedelta(days=back)
            records.append({
                "date": day.isoformat(), "news": 3 if back else 2, "people": 3,
                "premieres": 0, "writer": "без модели" if back in (1, 2) else "Gemini",
                "problems": ["RSS kinonews.ru"] + (["Wikidata"] if back < 3 else []),
            })
        return today, records

    def test_summary_content(self):
        today, records = self.week()
        text = health.weekly_summary(records, today)
        self.assertIn("10 ноября – 16 ноября", text)
        self.assertIn("Постов: 7", text)
        self.assertIn("RSS kinonews.ru — 7", text)
        self.assertIn("Wikidata — 3", text)
        self.assertIn("Дней без премьер: 7", text)
        self.assertIn("без модели — 2", text)
        self.assertIn("каждый день падает: RSS kinonews.ru", text)
        self.assertIn("собран без модели", text)

    def test_old_records_ignored(self):
        today = dt.date(2026, 11, 16)
        self.assertIsNone(health.weekly_summary([{"date": "2026-11-01"}], today))

    def test_monday_once(self):
        monday = dt.date(2026, 11, 16)
        self.assertTrue(health.should_send_weekly({}, monday))
        self.assertFalse(health.should_send_weekly({"health_report_date": "2026-11-16"}, monday))
        self.assertFalse(health.should_send_weekly({}, monday + dt.timedelta(days=1)))

    def test_history_is_capped_and_deduplicated(self):
        state = {}
        for day in range(40):
            health.add_record(state, {"date": f"2026-10-{day:02d}"})
        health.add_record(state, {"date": "2026-10-39", "news": 1})
        self.assertEqual(len(state["health"]), health.KEEP_RECORDS)
        self.assertEqual(state["health"][-1], {"date": "2026-10-39", "news": 1})

    def test_no_admin_chat_no_request(self):
        with mock.patch.object(health, "post_request") as post:
            self.assertFalse(health.send_admin_message(make_cfg(admin_chat_id=None), "x"))
        post.assert_not_called()


class RecorderTest(unittest.TestCase):
    def test_records_only_sources_and_restores_session(self):
        cfg = make_cfg(channel_urls=("https://t.me/s/a",), rss_urls=("https://x.ru/rss",))
        now = dt.datetime(2026, 11, 12, 7, 0, tzinfo=dt.timezone.utc)

        def fake_get(url, *args, **kwargs):
            response = mock.Mock(status_code=200, content=f"<p>{url}</p>".encode(), encoding="utf-8")
            return response

        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(m.SESSION, "get", side_effect=fake_get):
            patched_get = m.SESSION.get
            directory = Path(tmp) / "snap"
            with SourceRecorder(cfg, directory, now) as recorder:
                m.SESSION.get("https://t.me/s/a")
                m.SESSION.get("https://x.ru/rss")
                m.SESSION.get("https://api.themoviedb.org/3/x")  # не источник новостей
                recorder.save(previous_news=["вчера"], user_news=[], channel_news=["новость"])
            self.assertIs(m.SESSION.get, patched_get)
            meta = json.loads((directory / "meta.json").read_text(encoding="utf-8"))
            expected = json.loads((directory / "expected.json").read_text(encoding="utf-8"))
            self.assertEqual(set(meta["pages"]), {"https://t.me/s/a", "https://x.ru/rss"})
            self.assertTrue(meta["pages"]["https://x.ru/rss"]["file"].endswith(".xml"))
            self.assertEqual(meta["captured_at"], "2026-11-12T07:00:00+00:00")
            self.assertEqual(meta["previous_news"], ["вчера"])
            self.assertEqual(expected["selected"], ["новость"])
            self.assertTrue(expected["unverified"])


if __name__ == "__main__":
    unittest.main()
