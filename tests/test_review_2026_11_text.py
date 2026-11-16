"""Регрессия по ревью 2026.11: текст, ссылки, короткие названия, длина.

Запуск из корня репозитория:
    py -3 -m unittest discover -s tests
Сеть и ключи не нужны.
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import main as m  # noqa: E402


class UnitAbbreviationTest(unittest.TestCase):
    """Пункт 1: точка после «млн/млрд/тыс/руб/долл» в конце предложения."""

    TEXT = "Сборы «Фильма» составили $30 млн. Актёр рассказал о продолжении."

    def test_lead_sentence_stops_after_unit(self):
        self.assertEqual(m.lead_sentence(self.TEXT), "Сборы «Фильма» составили $30 млн.")

    def test_cash_theme_is_reception_not_opinion(self):
        self.assertEqual(m.significance_factor(self.TEXT), m.TRAILER_THEME)

    def test_three_sentences_with_unit_rejected(self):
        source = "Сборы фильма составили $30 млн. Студия довольна."
        line, problems = m.check_news_sentence(
            "Сборы фильма составили $30 млн. Это первый успех студии. "
            "Продолжение уже обсуждают.",
            source,
        )
        self.assertIsNone(line)
        self.assertTrue(any("предложений 3" in problem for problem in problems), problems)


if __name__ == "__main__":
    unittest.main()
