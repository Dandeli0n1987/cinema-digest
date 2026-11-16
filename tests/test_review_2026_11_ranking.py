"""Тесты правок ревью 2026-11 (digest/ranking.py).

Запуск из корня репозитория:
    python -m unittest discover -s tests -v
Сеть и ключи не нужны.
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import main as m  # noqa: E402


class DenialTest(unittest.TestCase):
    """Пункт 2: «отрицательные отзывы» — не опровержение отмены/провала."""

    def test_negative_reviews_do_not_cancel_major(self):
        for text in (
            "Сериал отменили после отрицательных отзывов.",
            "Фильм провалился, получив отрицательные отзывы.",
        ):
            with self.subTest(text=text):
                self.assertEqual(m.significance_factor(text), m.MAJOR_THEME)
