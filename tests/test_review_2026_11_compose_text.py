"""Тесты ревью 2026-11: текст поста и ссылки (compose.py).

Запуск из корня репозитория:
    py -3 -m unittest discover -s tests -p "test_review_2026_11_compose_text.py" -v
Сеть и ключи не нужны.
"""

import datetime as dt
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import main as m  # noqa: E402


class ForeignBareAndMarkdownLinkTest(unittest.TestCase):
    """Пункт 8: чужие голые и Markdown-ссылки не должны проходить проверку."""

    SOURCE = "Вышел трейлер «Дюны» (https://variety.com/x)."

    def test_foreign_bare_url_cut_not_passed(self):
        line, problems = m.check_news_sentence(
            "Вышел трейлер «Дюны», смотреть: https://evil.example/x.", self.SOURCE
        )
        self.assertEqual(problems, [])
        self.assertIsNotNone(line)
        self.assertNotIn("evil.example", line)
        self.assertIn("трейлер", line)

    def test_foreign_markdown_link_cut_not_passed(self):
        line, problems = m.check_news_sentence(
            "Вышел трейлер «Дюны» [тут](https://evil.example/x).", self.SOURCE
        )
        self.assertEqual(problems, [])
        self.assertIsNotNone(line)
        self.assertNotIn("evil.example", line)
        self.assertNotIn("](", line)
        self.assertIn("тут", line)

    def test_source_bare_url_becomes_link(self):
        source = "Вышел трейлер «Дюны». https://variety.com/x"
        line, problems = m.check_news_sentence(
            "Вышел трейлер «Дюны», подробности: https://variety.com/x.", source
        )
        self.assertEqual(problems, [])
        self.assertIn(
            '<a href="https://variety.com/x">https://variety.com/x</a>', line
        )

    def test_source_markdown_link_becomes_anchor(self):
        line, problems = m.check_news_sentence(
            "Вышел трейлер «Дюны» [тут](https://variety.com/x).", self.SOURCE
        )
        self.assertEqual(problems, [])
        self.assertIn('<a href="https://variety.com/x">тут</a>', line)
        self.assertNotIn("](", line)


class FallbackLinkTest(unittest.TestCase):
    """M3: фолбэк нормализует голые и Markdown-ссылки и не плодит вторую."""

    NOW = dt.datetime(2026, 11, 11, 10, 0)

    def test_bare_url_becomes_single_anchor(self):
        line = m.fallback_news_sentence(
            "Вышел трейлер. Подробности https://example.com/x"
        )
        self.assertEqual(line.count("<a href="), 1)
        self.assertIn(
            '<a href="https://example.com/x">https://example.com/x</a>', line
        )

    def test_build_fallback_digest_keeps_one_link(self):
        news = "Вышел трейлер. Подробности https://example.com/x"
        post = m.build_fallback_digest(self.NOW, [], [news])
        line = next(row for row in post.splitlines() if "трейлер" in row)
        self.assertEqual(line.count("<a href="), 1)
        self.assertIn(
            '<a href="https://example.com/x">https://example.com/x</a>', line
        )

    def test_markdown_link_becomes_anchor(self):
        line = m.fallback_news_sentence(
            "Вышел трейлер. Подробности [тут](https://a.example/x)."
        )
        self.assertIn('<a href="https://a.example/x">тут</a>', line)
        self.assertNotIn("](", line)


class RussianProperNounLinkTest(unittest.TestCase):
    """M4: русское имя собственное — якорь ссылки, а не «источник»."""

    SOURCE = "Подробности: https://variety.com/y"

    def test_russian_name_is_anchor(self):
        line = m.ensure_news_link(
            "Режиссёр Иван Петров рассказал о съёмках.", self.SOURCE
        )
        self.assertIn('<a href="https://variety.com/y">Иван</a>', line)
        self.assertNotIn(">источник</a>", line)

    def test_no_proper_noun_still_source(self):
        line = m.ensure_news_link("Съёмки начнутся в январе.", self.SOURCE)
        self.assertIn('<a href="https://variety.com/y">источник</a>', line)


class ShortenNewsTextTest(unittest.TestCase):
    """M7: обрезка не рвёт слово/URL, когда до лимита нет пробела."""

    def test_long_url_does_not_eat_budget(self):
        text = "https://example.com/" + "a" * 200 + " продолжение новости ещё"
        # Адрес не виден читателю, поэтому в бюджет не входит и не режется.
        self.assertEqual(m.shorten_news_text(text, limit=100), text)

    def test_long_word_stays_whole(self):
        text = "а" * 200 + " хвост новости"
        result = m.shorten_news_text(text, limit=100)
        self.assertEqual(result, "а" * 200 + "…")
        self.assertNotIn("…", result[:-1])

    def test_text_without_spaces_returned_as_is(self):
        text = "словобезпробелов" * 10
        result = m.shorten_news_text(text, limit=20)
        self.assertEqual(result, text + "…")

    def test_space_before_limit_still_works(self):
        text = "Вышел трейлер «Дюны», подробности в материале. Второе предложение."
        self.assertEqual(
            m.shorten_news_text(text, limit=60),
            "Вышел трейлер «Дюны», подробности в материале.",
        )
        text2 = "а" * 60 + " " + "б" * 60
        self.assertEqual(m.shorten_news_text(text2, limit=100), "а" * 60 + "…")


if __name__ == "__main__":
    unittest.main()