"""Архив опубликованных постов. Сеть не нужна."""

import datetime as dt
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from digest import archive, publish  # noqa: E402
from test_digest import make_cfg  # noqa: E402


class ArchiveTest(unittest.TestCase):
    def record(self, day="2026-11-12", message_id=321):
        return archive.build_record(
            make_cfg(),
            day=dt.date.fromisoformat(day),
            published_at=dt.datetime(2026, 11, 12, 7, 0, 0, 123, tzinfo=dt.timezone.utc),
            message_id=message_id,
            text="🗓 Кинодень",
            writer="Gemini",
            user_news=["прислали боту"],
            news_details=[{"text": "Тизер «Эмили»", "sources": ["kp", "qw"], "score": 1.991,
                           "theme": 1.4, "weight": 2.7874, "permalink": "https://t.me/kp/42"}],
            celebrities=[{"name": "Энн Хэтэуэй", "age": 44, "movies": "«Интерстеллар»", "photo_url": "x"}],
            premieres=[{"title": "Фильм", "kind": "фильм", "popularity": 40}],
        )

    def test_record_fields(self):
        rec = self.record()
        # бот пишет в чат «1», а не в канал — номер сообщения к каналу не относится
        self.assertIsNone(rec["url"])
        self.assertEqual(rec["message_id"], 321)
        self.assertEqual(rec["published_at"], "2026-11-12T07:00:00+00:00")
        self.assertEqual(rec["news"][0], {"from": "бот", "text": "прислали боту"})
        self.assertEqual(rec["news"][1]["sources"], ["kp", "qw"])
        self.assertEqual(rec["news"][1]["weight"], 2.787)
        self.assertEqual(rec["news"][1]["permalink"], "https://t.me/kp/42")
        self.assertEqual(rec["celebrities"], [{"name": "Энн Хэтэуэй", "age": 44, "movies": "«Интерстеллар»"}])
        self.assertEqual(rec["premieres"], [{"title": "Фильм", "kind": "фильм"}])

    def test_url_when_posting_to_channel(self):
        cfg = make_cfg(tg_chat_id="@VestnikKino")
        self.assertEqual(archive.channel_post_url(cfg, 789), "https://t.me/vestnikkino/789")
        self.assertIsNone(archive.channel_post_url(make_cfg(tg_chat_id="-100123"), 789))

    def test_no_message_id_no_url(self):
        self.assertIsNone(self.record(message_id=None)["url"])

    def test_append_and_load(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "archive.jsonl"
            self.assertTrue(archive.append_post(self.record("2026-11-10"), path))
            self.assertTrue(archive.append_post(self.record("2026-11-12"), path))
            with path.open("a", encoding="utf-8") as handle:
                handle.write("не json\n")
            self.assertEqual(len(archive.load_archive(path)), 2)
            recent = archive.load_archive(path, since=dt.date(2026, 11, 11))
            self.assertEqual([post["date"] for post in recent], ["2026-11-12"])

    def test_rerun_same_day_replaces_record(self):
        """12.11: повторный запуск с force записал второй пост за день."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "archive.jsonl"
            archive.append_post(self.record("2026-11-12", message_id=53), path)
            archive.append_post(self.record("2026-11-12", message_id=54), path)
            posts = archive.load_archive(path)
            self.assertEqual([p["message_id"] for p in posts], [54])

    def test_missing_archive_is_empty(self):
        self.assertEqual(archive.load_archive(Path("нет-такого-файла.jsonl")), [])

    def test_send_returns_message_id(self):
        response = mock.Mock(status_code=200)
        response.json.return_value = {"ok": True, "result": {"message_id": 777}}
        with mock.patch.object(publish, "post_request", return_value=response):
            self.assertEqual(publish.send_to_telegram(make_cfg(), "Пост", None), 777)


if __name__ == "__main__":
    unittest.main()
