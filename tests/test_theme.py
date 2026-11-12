"""Тема новости и шаги после публикации. Сеть не нужна."""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import main  # noqa: E402
from digest.ranking import MAJOR_THEME, significance_factor  # noqa: E402


class ThemeTests(unittest.TestCase):
    def test_not_major(self):
        for text in (
            "Фильмом закрытия Каннского фестиваля станет новая драма Озона.",
            "Вышел отменный постер «Дюны 3».",
            "«Аватар 4» показал умеренные сборы в Китае.",
            "Закрытый показ «Одиссеи» Нолана прошёл в Лос-Анджелесе.",
            "Режиссёр «Провала» снимет новый триллер.",
        ):
            with self.subTest(text=text):
                self.assertNotEqual(significance_factor(text), MAJOR_THEME)

    def test_still_major(self):
        for text in (
            "Умер режиссёр Дэвид Линч.",
            "Сериал «Очень странные дела» отменён после пятого сезона.",
            "Студия отменила сиквел «Дюны».",
            "Студия закрыла проект о Бэтмене.",
            "Фильм провалился в прокате.",
            "Актриса умерла в возрасте 80 лет.",
            "Из DC уволили сопродюсера.",
        ):
            with self.subTest(text=text):
                self.assertEqual(significance_factor(text), MAJOR_THEME)


class GuardedTests(unittest.TestCase):
    def test_failure_is_recorded_not_raised(self):
        failures = []

        def boom():
            raise OSError("диск полон")

        self.assertIsNone(main.guarded(failures, "запись", boom))
        self.assertEqual(failures, ["запись"])
        self.assertEqual(main.guarded(failures, "ок", lambda: 5), 5)
        self.assertEqual(failures, ["запись"])


if __name__ == "__main__":
    unittest.main()
