"""Точность фильтров 08.12: ложные «мнения» и список, присланный боту.

Разбор 08.12: правки 01.12–07.12 (issue #9, #14) добавили в шаблон мнений
слишком широкие основы слов, и он начал глушить нормальные новости.

- `\\bнаде\\w*` матчил «Новой надежды» и имя «Надежда» → документалка о
  «Звёздных войнах» получала 0.5 и уступала обложке журнала.
- `\\bоценил\\w*` проверялся раньше рецензий: «критики оценили фильм» —
  это реакция (1.4), а не мнение (0.5).
- `\\bсчита\\w*` матчил «считается» — пассив, а не чьё-то мнение.
- `\\bStart\\b` с IGNORECASE ловил английское «start»: иностранный
  сериал-трейлер считался российским.

И отдельно: сообщения, присланные боту, не проходили проверку нарезок —
08.12 третьим пунктом ушёл обрезанный список номинантов «Золотого глобуса».
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from digest.filters import low_value_news_reason  # noqa: E402
from digest.ranking import (  # noqa: E402
    MINOR_THEME,
    NEUTRAL_THEME,
    TRAILER_THEME,
    is_russian_news,
    significance_factor,
)


class OpinionFalsePositiveTest(unittest.TestCase):
    def test_star_wars_title_is_not_an_opinion(self):
        for text in (
            "В честь 50-летия «Новой надежды» на Disney+ выйдет документалка «Пробуждение героя».",
            "Фильм «Надежда» получил гран-при фестиваля в Локарно.",
        ):
            with self.subTest(text=text[:40]):
                self.assertEqual(significance_factor(text), NEUTRAL_THEME)

    def test_active_hope_stays_opinion(self):
        for text in (
            "Актриса надеялась, что сериал не отменят.",
            "Режиссёр надеется на продолжение.",
        ):
            with self.subTest(text=text[:40]):
                self.assertEqual(significance_factor(text), MINOR_THEME)

    def test_critics_evaluation_is_reception(self):
        self.assertEqual(
            significance_factor(
                "Критики высоко оценили новый фильм Кристофера Нолана — "
                "87% на Rotten Tomatoes."
            ),
            TRAILER_THEME,
        )
        # Без свежести и кассы это тоже рецензия, а не мнение: 1.0, не 0.5.
        self.assertEqual(
            significance_factor("Критики оценили фильм на три звезды из пяти."),
            NEUTRAL_THEME,
        )

    def test_personal_evaluation_is_opinion(self):
        self.assertEqual(
            significance_factor(
                "Энни Хэтэуэй оценила подход Тома Круза к съёмкам "
                "перед сиквелом «Дней грома»."
            ),
            MINOR_THEME,
        )

    def test_passive_is_considered_is_not_opinion(self):
        self.assertEqual(
            significance_factor("«Одиссея» Нолана считается главным фаворитом сезона."),
            NEUTRAL_THEME,
        )
        self.assertEqual(
            significance_factor("Актриса считала увольнение режиссёра ошибкой."),
            MINOR_THEME,
        )


class RussianPlatformTest(unittest.TestCase):
    def test_english_start_is_not_a_platform(self):
        text = (
            "Вышел трейлер второго сезона сериала «Разделение». "
            "Создатели обещают production start в январе."
        )
        self.assertFalse(is_russian_news(text))

    def test_start_platform_with_capital_letter_is_russian(self):
        text = (
            "Смотрим первый трейлер сериала «Мосгаз» — он стартует "
            "на Start в декабре."
        )
        self.assertTrue(is_russian_news(text))


class ForwardedListTest(unittest.TestCase):
    def test_forwarded_nominations_list_is_not_news(self):
        text = (
            "Началось объявление номинантов на «Золотой глобус — 2027». "
            "В категории «Лучшая мужская роль в драматическом сериале» на награду "
            "претендуют: ▫Стерлинг К. Браун («Рай») ▫Гари Олдман («Медленные лошади») "
            "▫Том Харди («Гангстерленд») ▫Руфус Сьюэлл («Дипломатка»)"
        )
        reason = low_value_news_reason(text)
        self.assertIsNotNone(reason)
        self.assertIn("перечисление", reason)

    def test_single_news_is_still_news(self):
        text = (
            "Первый тизер «Дома у дороги 2» с Джейком Джилленхолом. "
            "Боевик, который поставил Илья Найшуллер, выйдет на Prime Video 31 марта."
        )
        self.assertIsNone(low_value_news_reason(text))


if __name__ == "__main__":
    unittest.main()
