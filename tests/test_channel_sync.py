"""Архив и «Главное за неделю» берут опубликованную в канале версию поста."""

import datetime as dt
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from digest import archive, channel, weekly  # noqa: E402

PAGE = (ROOT / "tests" / "regression" / "2026-11-12" / "t.me_s_vestnikkino.html").read_text(encoding="utf-8")


def bot_record(date, lines, weights):
    body = "\n".join(f"• <b>{line}</b>" for line in lines)
    return {
        "date": date,
        "published_at": f"{date}T06:53:00+00:00",
        "message_id": 53,
        "url": None,
        "text": f"🗓 Кинодень\n\n— Новостной дайджест:\n{body}\n",
        "news": [{"from": "каналы", "text": line, "weight": w, "sources": ["a", "b"]}
                 for line, w in zip(lines, weights)],
    }


def channel_post(date, message_id, lines, views=60):
    body = "<br/>".join(f"• <b>{line}</b>" for line in lines)
    year, month, day = date.split("-")
    header = f"Кинодень: {int(day)} {archive.MONTHS_RU[int(month)]} {year}"
    return {
        "date": date,
        "published_at": f"{date}T09:30:00+00:00",
        "message_id": message_id,
        "url": f"https://t.me/vestnikkino/{message_id}",
        "text": f"🗓 {header}<br/><br/>— Новостной дайджест:<br/>{body}<br/><br/>📰 Киновестник",
        "news": [{"from": "канал", "text": line} for line in lines],
        "views": {"count": views, "at": "2026-11-13T07:00:00+00:00"},
        "backfilled": True,
    }


class ChannelParseTest(unittest.TestCase):
    def test_page(self):
        posts, before = channel.parse_page(PAGE)
        self.assertTrue(posts)
        self.assertTrue(before and before.isdigit())
        self.assertTrue(all(post["url"].startswith("https://t.me/vestnikkino/") for post in posts))

    def test_fetch_offline(self):
        with mock.patch.object(channel.SESSION, "get", side_effect=OSError("offline")):
            self.assertIsNone(channel.fetch_channel_digests("https://t.me/s/vestnikkino", pages=1))


class SyncTest(unittest.TestCase):
    def test_bot_record_gets_channel_version(self):
        records = [bot_record("2026-11-12", ["Вышел трейлер «Икс»."], [2.8])]
        posts = [channel_post("2026-11-12", 789, ["Вышел новый трейлер «Икс» — смотрим."])]
        self.assertEqual(archive.sync_with_channel(records, posts), 1)
        rec = records[0]
        self.assertEqual(rec["url"], "https://t.me/vestnikkino/789")
        self.assertEqual(rec["message_id"], 53)  # номер в чате бота не трогаем
        self.assertEqual(rec["channel"]["message_id"], 789)
        self.assertEqual(rec["channel"]["views"]["count"], 60)
        # повторная сверка без изменений
        self.assertEqual(archive.sync_with_channel(records, posts), 0)

    def test_views_refreshed_and_missing_day_added(self):
        old = channel_post("2026-11-10", 787, ["Старая новость."], views=20)
        records = [dict(old)]
        posts = [channel_post("2026-11-10", 787, ["Старая новость."], views=95),
                 channel_post("2026-11-11", 788, ["Новость, которой нет в архиве."])]
        self.assertEqual(archive.sync_with_channel(records, posts), 2)
        self.assertEqual(records[0]["views"]["count"], 95)
        self.assertEqual([r["date"] for r in records], ["2026-11-10", "2026-11-11"])

    def test_nav_and_personal_posts_not_used_as_version(self):
        # 13.11: дайджеста в канале не было, а «версией» стал закреп навигации.
        record = bot_record("2026-11-13", ["Вышел трейлер «Икс»."], [2.0])
        nav = {
            "date": "2026-11-13",
            "published_at": "2026-11-13T04:23:00+00:00",
            "message_id": 799,
            "url": "https://t.me/vestnikkino/799",
            "text": ("Киновестник Пишу про то, что меня интересует в гик-индустрии:"
                     " каждый день собираю «Кинодень» с новостями и именинниками."),
            "news": [],
            "views": {"count": 5, "at": "2026-11-13T07:00:00+00:00"},
            "backfilled": True,
        }
        personal = dict(nav, message_id=801, url="https://t.me/vestnikkino/801",
                        text="Мой топ просмотренных фильмов с Райаном Гослингом.")
        self.assertEqual(archive.sync_with_channel([record], [nav, personal]), 0)
        self.assertNotIn("channel", record)
        self.assertIsNone(record["url"])

    def test_last_digest_of_day_wins(self):
        record = bot_record("2026-11-12", ["Вышел трейлер «Альфа»."], [1.5])
        evening = channel_post("2026-11-12", 793, ["Трейлер «Альфы» с правками."])
        morning = channel_post("2026-11-12", 790, ["Вышел трейлер «Альфа»."])
        self.assertEqual(archive.sync_with_channel([record], [morning, evening]), 1)
        self.assertEqual(record["channel"]["message_id"], 793)
        self.assertEqual(record["url"], "https://t.me/vestnikkino/793")


class WeeklyFromChannelTest(unittest.TestCase):
    def test_edited_and_reordered_lines_keep_weights(self):
        record = bot_record(
            "2026-11-12",
            ["Студия отменила сериал «Гамма».", "Вышел трейлер «Альфа» (https://youtu.be/a)."],
            [3.1, 1.2],
        )
        # В канале строки поменяли местами и переписали
        record["channel"] = {
            "text": channel_post("2026-11-12", 789, [
                'Вышел <a href="https://youtu.be/a">трейлер</a> «Альфы».',
                "«Гамму» закрыли после первого сезона: студия отменила сериал.",
            ])["text"],
            "news": [{"text": "Вышел трейлер (https://youtu.be/a) «Альфы»."},
                     {"text": "«Гамму» закрыли после первого сезона: студия отменила сериал."}],
        }
        items = weekly.select_weekly([record], dt.date(2026, 11, 15))
        self.assertEqual(items[0]["line"], "«Гамму» закрыли после первого сезона: студия отменила сериал.")
        self.assertEqual(items[0]["weight"], 3.1)
        self.assertEqual(items[1]["line"], 'Вышел <a href="https://youtu.be/a">трейлер</a> «Альфы».')
        self.assertEqual(items[1]["weight"], 1.2)

    def test_only_latest_post_of_day(self):
        morning = bot_record("2026-11-12", ["Вышел трейлер «Альфа»."], [1.5])
        rerun = bot_record("2026-11-12", ["Студия отменила сериал «Гамма»."], [3.0])
        rerun["published_at"] = "2026-11-12T09:31:00+00:00"
        texts = [item["text"] for item in weekly.select_weekly([morning, rerun], dt.date(2026, 11, 15))]
        self.assertEqual(texts, ["Студия отменила сериал «Гамма»."])

    def test_without_channel_uses_bot_text(self):
        record = bot_record("2026-11-12", ["Вышел трейлер «Альфа»."], [1.5])
        items = weekly.select_weekly([record], dt.date(2026, 11, 15))
        self.assertEqual(items[0]["line"], "Вышел трейлер «Альфа».")


if __name__ == "__main__":
    unittest.main()
