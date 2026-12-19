"""Рубрики поста как секции (digest/compose/sections.py).

Текст поста должен совпадать с прежним `build_digest` побайтово; новая
рубрика добавляется функцией-секцией и записью в `POST_SECTIONS`.
"""

import datetime as dt
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from digest.compose.render import build_digest  # noqa: E402
from digest.compose.sections import (  # noqa: E402
    POST_SECTIONS,
    PostContext,
    PostSection,
    celebrities_section,
    footer_section,
    news_section,
    premieres_section,
    render_header,
)

NOW = dt.datetime(2026, 12, 17, 10, 0)
NEWS = ["Новость один.", "Новость два."]
PREMIERES = [{"title": "Фильм & Ко", "kind": "фильм"}]
PEOPLE = [{"name": "Тест Актёр", "age": 40, "movies": "«Фильм»"}]


class SectionsTest(unittest.TestCase):
    def test_registry_order(self):
        self.assertEqual(
            [section.name for section in POST_SECTIONS],
            ["news", "premieres", "celebrities", "footer"],
        )
        self.assertEqual(render_header(NOW), "🗓 Кинодень: 17 декабря 2026")

    def test_full_post_matches_legacy_layout(self):
        expected = "\n".join(
            [
                "🗓 Кинодень: 17 декабря 2026",
                "",
                "— Новостной дайджест:",
                "• <b>Новость один.</b>",
                "• <b>Новость два.</b>",
                "",
                "— Премьеры дня:",
                "• Фильм &amp; Ко — фильм",
                "",
                "— Именинники дня:",
                "• <u>Тест Актёр (<i>40 лет</i>)</u> - «Фильм»",
                "",
                "📰 <a href=\"https://t.me/vestnikkino\">Киновестник</a>",
            ]
        )
        self.assertEqual(build_digest(NOW, NEWS, PEOPLE, PREMIERES), expected)

    def test_empty_sections_are_omitted(self):
        expected = (
            "🗓 Кинодень: 17 декабря 2026\n\n"
            "📰 <a href=\"https://t.me/vestnikkino\">Киновестник</a>"
        )
        self.assertEqual(build_digest(NOW, [], [], []), expected)

    def test_only_news(self):
        text = build_digest(NOW, ["Одна новость."], [], [])
        self.assertIn("— Новостной дайджест:\n• <b>Одна новость.</b>\n\n📰", text)
        self.assertNotIn("Премьеры дня", text)
        self.assertNotIn("Именинники дня", text)

    def test_news_emoji_are_stripped(self):
        text = build_digest(NOW, ["⚡️Маколей Калкин сыграет роль."], [], [])
        self.assertIn("• <b>Маколей Калкин сыграет роль.</b>", text)
        self.assertNotIn("⚡️Маколей", text)

    def test_section_functions_return_lines_for_context(self):
        context = PostContext(
            now=NOW, news_lines=NEWS, celebrities=PEOPLE, premieres=PREMIERES
        )
        self.assertEqual(news_section(context)[0], "— Новостной дайджест:")
        self.assertEqual(premieres_section(context)[0], "— Премьеры дня:")
        self.assertEqual(celebrities_section(context)[0], "— Именинники дня:")
        self.assertEqual(
            footer_section(context),
            ['📰 <a href="https://t.me/vestnikkino">Киновестник</a>'],
        )
        self.assertEqual(news_section(PostContext(now=NOW)), [])
        self.assertEqual(premieres_section(PostContext(now=NOW)), [])
        self.assertEqual(celebrities_section(PostContext(now=NOW)), [])

    def test_new_rubric_is_a_section_and_a_registry_entry(self):
        def polls_section(context: PostContext) -> list[str]:
            if not context.news_lines:
                return []
            return ["— Опрос дня:", "• Какой фильм ждёте?"]

        polls = PostSection("polls", polls_section)
        by_name = {section.name: section for section in POST_SECTIONS}
        custom = (
            by_name["news"],
            polls,
            by_name["premieres"],
            by_name["celebrities"],
            by_name["footer"],
        )
        text = build_digest(NOW, ["Новость."], PEOPLE, PREMIERES, sections=custom)
        news_at = text.index("— Новостной дайджест:")
        polls_at = text.index("— Опрос дня:")
        premieres_at = text.index("— Премьеры дня:")
        footer_at = text.index("📰")
        self.assertLess(news_at, polls_at)
        self.assertLess(polls_at, premieres_at)
        self.assertLess(premieres_at, footer_at)
        # Без новостей секция молчит — и пост остаётся прежним.
        silent = build_digest(NOW, [], [], [], sections=custom)
        self.assertNotIn("Опрос дня", silent)


if __name__ == "__main__":
    unittest.main()
