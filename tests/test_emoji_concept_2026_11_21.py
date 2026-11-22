"""Регрессия 21.11: концепт-арты в посте, эмодзи из перенесённой новости,
слишком короткая обрезка строки.

Пост 21.11 (run 44877645626) состоял из трёх новостей:
  1. «⚡️Маколей Калкин сыграет в новой части «Один дома»» — прислана боту
     с эмодзи; модель переписала строку в 114 символов при бюджете 110,
     проверка отбросила её целиком, и запасной вариант обрезал новость
     до первого предложения — «фильм на ранней стадии разработки» пропало;
  2. «Проваливная киноадаптация «Клара и солнце»…»;
  3. «В сети появились концепты отменённого сериала по «Зелёным фонарям»» —
     подборка картинок с темой мажора (1.6) и весом 1.75.

Снимок того выпуска — `tests/regression/2026-11-21`, отбор проверяется там.
Здесь — единичные правила: эмодзи в новости, концепт-арты, бюджет строки.
"""

import datetime as dt
import unittest

from digest import compose
from digest import filters
from digest import text


NOW = dt.datetime(2026, 11, 21, 9, 53, tzinfo=dt.timezone.utc)

CONCEPT_LEAD = (
    "Два фаната расстроились: новые концепты отменённого сериала по «Зелёным "
    "фонарям» до прихода Джеймса Ганна на пост главы DC Шоураннером был заявлен "
    "Сет Грэм-Смит («Лего Бэтмен», «Мрачные тени»)."
)

KALKIN_SOURCE = (
    "⚡️Маколей Калкин сыграет в новой части «Один дома». Фильм с повзрослевшим "
    "Кевином находится на ранней стадии разработки. Сценаристами и продюсерами "
    "выступают Сет Роген и Эван Голдберг."
)

# Строка модели из выпуска 21.11: 114 символов при бюджете 110.
KALKIN_LINE = (
    "Маколей Калкин сыграет в новой части «Один дома», фильм находится на "
    "ранней стадии разработки, сообщают источники."
)


class StripEmojiTest(unittest.TestCase):
    def test_channel_emoji_does_not_survive_ingestion(self):
        self.assertEqual(
            text.clean_news_text("⚡️Маколей Калкин сыграет в новой части «Один дома»."),
            "Маколей Калкин сыграет в новой части «Один дома».",
        )

    def test_channel_signature_is_still_removed(self):
        """Значок «📰» держит подпись канала: он снимается после подписи."""
        self.assertEqual(
            text.clean_news_text("Вышел трейлер «Одиссеи» Нолана. 📰 Гиковский Вестник"),
            "Вышел трейлер «Одиссеи» Нолана.",
        )

    def test_emoji_disappears_from_news_without_leftover_spaces(self):
        self.assertEqual(
            text.strip_emoji("⚡️🎬 Новый трейлер 🍿 «Одиссеи» ⭐️"),
            "Новый трейлер «Одиссеи»",
        )

    def test_emoji_is_not_stripped_from_movie_titles(self):
        for title in (
            "«Звёздные войны: Эпизод IV»",
            "Вышел трейлер «Одиссеи» Кристофера Нолана.",
            "Сборы «Аватара» — $20 млн.",
        ):
            with self.subTest(title=title):
                self.assertEqual(text.strip_emoji(title), title)


class ConceptArtTest(unittest.TestCase):
    def test_concept_art_roundup_is_not_a_news_item(self):
        self.assertIsNotNone(filters.stop_word_reason(CONCEPT_LEAD))

    def test_bare_concepts_word_is_a_roundup_too(self):
        self.assertIsNotNone(
            filters.stop_word_reason(
                "В сети появились концепты отменённого сериала о Зелёных Фонарях."
            )
        )
        self.assertIsNotNone(
            filters.stop_word_reason("Утёкшие концепт-арты «Дюны» показали червя.")
        )

    def test_ordinary_cinema_news_is_not_cut_by_this_rule(self):
        for lead in (
            "Вышел трейлер «Одиссеи» Кристофера Нолана.",
            "Warner Bros. отменила сиквел «Бэтмена» за 200 млн долларов.",
            "Джеймс Ганн возглавил DC Studios.",
        ):
            with self.subTest(lead=lead):
                self.assertIsNone(filters.stop_word_reason(lead))


class BudgetSlackTest(unittest.TestCase):
    def test_model_line_slightly_over_budget_is_kept(self):
        """114 при бюджете 110 — не повод терять факт и брать первое предложение."""
        self.assertGreater(len(KALKIN_LINE), 110)
        self.assertLessEqual(len(KALKIN_LINE), 110 + compose.budget_slack(110))
        lines, problems = compose.parse_llm_news_lenient(
            f"1. {KALKIN_LINE}", [KALKIN_SOURCE], [110]
        )
        self.assertEqual(problems, [])
        self.assertEqual(lines, [KALKIN_LINE])

    def test_very_long_model_line_is_still_rejected(self):
        long_line = KALKIN_LINE + " " + "И ещё много подробностей истории." * 3
        lines, problems = compose.parse_llm_news_lenient(
            f"1. {long_line}", [KALKIN_SOURCE], [110]
        )
        self.assertEqual(lines, [None])
        self.assertTrue(any("длинно" in problem for problem in problems))

    def test_strict_check_keeps_the_exact_limit(self):
        """Строгая проверка по-прежнему требует влезть в бюджет без поблажки."""
        line, problems = compose.check_news_sentence(
            KALKIN_LINE, KALKIN_SOURCE, max_chars=110
        )
        self.assertIsNone(line)
        self.assertTrue(any("длинно" in problem for problem in problems))


class PostEmojiTest(unittest.TestCase):
    def test_news_emoji_does_not_reach_the_post(self):
        post = compose.build_digest(
            NOW,
            ["⚡️Маколей Калкин сыграет в новой части «Один дома»."],
            [],
        )
        self.assertNotIn("⚡", post)
        self.assertIn("Маколей Калкин сыграет в новой части «Один дома».", post)

    def test_post_template_emoji_stays(self):
        post = compose.build_digest(
            NOW,
            ["Маколей Калкин сыграет в новой части «Один дома»."],
            [],
        )
        self.assertIn("🗓 Кинодень: 21 ноября 2026", post)
        self.assertIn("📰", post)

    def test_fallback_line_has_no_emoji(self):
        post = compose.build_fallback_digest(NOW, [], [KALKIN_SOURCE], budgets=[110])
        self.assertNotIn("⚡", post)


class BotNewsTruncationTest(unittest.TestCase):
    def test_long_news_is_cut_at_word_boundary(self):
        cut = text.truncate_news("слово " * 100, 80)
        self.assertLessEqual(len(cut), 81)
        self.assertTrue(cut.endswith("…"))
        self.assertNotIn("сло…", cut)
        self.assertTrue(cut[:-1].endswith("слово"))

    def test_short_news_is_left_alone(self):
        news = "⚡️Маколей Калкин сыграет в новой части «Один дома»."
        self.assertEqual(text.truncate_news(news, 300), news)


if __name__ == "__main__":
    unittest.main()
