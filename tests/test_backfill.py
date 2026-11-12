"""Разбор прошлых дайджестов из веб-превью канала (tools/backfill_archive.py)."""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import backfill_archive as bf  # noqa: E402

PAGE = (ROOT / "tests" / "regression" / "2026-11-12" / "t.me_s_vestnikkino.html").read_text(encoding="utf-8")


class BackfillTest(unittest.TestCase):
    def posts(self):
        blocks = PAGE.split("tgme_widget_message_wrap")[1:]
        return [post for post in (bf.parse_post(block, "vestnikkino") for block in blocks) if post]

    def test_digest_posts_parsed(self):
        posts = {post["date"]: post for post in self.posts()}
        post = posts["2026-11-11"]
        self.assertEqual(post["url"], "https://t.me/vestnikkino/788")
        self.assertEqual(len(post["news"]), 3)
        self.assertIn("(https://www.youtube.com/watch?v=", post["news"][0]["text"])
        self.assertEqual(post["celebrities"][0], {"name": "Леонардо ДиКаприо", "age": 52,
                                                  "movies": "«Начало», «Титаник»"})
        self.assertTrue(post["backfilled"])
        self.assertIsInstance(post["views"]["count"], int)

    def test_only_digests(self):
        for post in self.posts():
            self.assertTrue("кинодень" in post["text"].lower() or "новостной дайджест" in post["text"].lower())

    def test_block_after(self):
        lines = ["🗓Кинодень: 4 апреля", "— Именинники дня:", "• Наташа Лионн (46 лет) - «Покерфейс»",
                 "📰 Киновестник"]
        self.assertEqual(bf.block_after(lines, "Именинники дня"), ["• Наташа Лионн (46 лет) - «Покерфейс»"])


if __name__ == "__main__":
    unittest.main()
