"""Тесты ревью 2026-11: текст поста и ссылки (compose.py).

Запуск из корня репозитория:
    py -3 -m unittest discover -s tests -p "test_review_2026_11_compose_text.py" -v
Сеть и ключи не нужны.
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import main as m  # noqa: E402
from digest import compose as compose_mod  # noqa: E402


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


if __name__ == "__main__":
    unittest.main()
