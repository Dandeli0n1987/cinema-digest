"""Пост 22.11: «где снимут Бонда» и «сколько заработала GTA VI» вместо новостей,
именинники без Марка Руффало, две картины одной франшизы у Йоханссон и
эпизодические роли у Миккельсена.

Пост 22.11 (run 44995725245):
  1. «Рокки – это я» заработал А+ от Cinemascore — единственная новость по делу;
  2. «Новый фильм о Джеймсе Бонде… планируют снять на киностудии Pinewood» —
     логистика съёмок, а не событие; читателю не о чем;
  3. «GTA VI показала крупнейший старт…» — игра, а не кино.

Именинники: Скарлетт Йоханссон — «Мстители» и «Первый мститель: Противостояние»
(одна франшиза), Мадс Миккельсен — «Доктор Стрэндж» и «Изгой-один» (знаменитые
фильмы, эпизодические роли), а Марк Руффало (fame 2.66, 40 439 голосов у
«Мстителей») в четвёрку не попал: Джейми Кэмпбелл Бауэр (2.68) обошёл его
на сотые.

Данные о ролях — из ответа TMDB на этот день (проверено вручную).
Снимок отбора — `tests/regression/2026-11-22`.
"""

import datetime as dt
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from digest import filters  # noqa: E402
from digest import people  # noqa: E402
from digest import ranking  # noqa: E402

NOW = dt.datetime(2026, 11, 22, 9, 53, tzinfo=dt.timezone.utc)

GTA = (
    "GTA VI показала крупнейший старт в истории индустрии развлечений. Выручка игры "
    "за день после выхода составила 3,79 млрд долларов. Это больше, чем собрал самый "
    "кассовый фильм в истории, «Мстители: Финал», за весь свой прокат (2,942 млрд)."
)

BOND = (
    "Новый фильм о Джеймсе Бонде с Робертом Паттинсоном планируют снять на британской "
    "киностудии Pinewood. По словам ее представителя Эндрю Смита, переговоры уже "
    "ведутся, но окончательное решение пока не принято."
)

ROCKY = (
    "«Рокки – это я» заработал зрительскую А+ от Cinemascore. В серии такой показатель "
    "был лишь 1 раз в 1982 году. Тогда вышел «Рокки 3»."
)


class GameNewsTest(unittest.TestCase):
    def test_game_revenue_is_not_a_cinema_news(self):
        self.assertIsNotNone(filters.game_news_reason(GTA))

    def test_game_adaptation_is_a_cinema_news(self):
        for lead in (
            "Экранизацию GTA VI снимет режиссёр «Дэдпула».",
            "Вышел первый трейлер сериала по мотивам GTA VI.",
        ):
            with self.subTest(lead=lead):
                self.assertIsNone(filters.game_news_reason(lead))

    def test_ordinary_trailer_and_box_office_pass(self):
        for lead in (ROCKY, "Вышел трейлер «Одиссеи» Кристофера Нолана."):
            with self.subTest(lead=lead):
                self.assertIsNone(filters.game_news_reason(lead))

    def test_film_box_office_is_not_a_game(self):
        """«Голодные игры» — фильм: касса в первый уикенд остаётся новостью."""
        for lead in (
            "Новые «Голодные игры» заработали 120 млн долларов в первый уикенд "
            "в домашнем прокате.",
            "Мировые сборы фильма «Голодные игры: Рассвет жатвы» достигли 225 млн долларов.",
        ):
            with self.subTest(lead=lead):
                self.assertIsNone(filters.game_news_reason(lead))

    def test_game_sales_money_is_filtered(self):
        self.assertIsNotNone(
            filters.game_news_reason(
                "Выручка игры GTA VI за день составила 3,79 млрд долларов."
            )
        )


class ProductionTriviaTest(unittest.TestCase):
    def test_where_the_film_will_be_shot_is_trivia(self):
        self.assertEqual(ranking.significance_factor(BOND), ranking.MINOR_THEME)

    def test_cancelled_sequel_is_still_a_major_event(self):
        self.assertEqual(
            ranking.significance_factor(
                "Warner Bros. отменила сиквел «Бэтмена» за 200 млн долларов."
            ),
            ranking.MAJOR_THEME,
        )

    def test_director_and_studio_news_is_not_trivia(self):
        """«Снимет на студии A24» — это производственная новость, не логистика."""
        self.assertEqual(
            ranking.significance_factor("Нолан снимет новый фильм на студии Warner."),
            ranking.NEUTRAL_THEME,
        )


def person(name, fame, role_votes):
    return {
        "id": name,
        "name": name,
        "fame": fame,
        "top_role_votes": role_votes,
        "is_ru": False,
        "ru_views": 0,
    }


# fame — из лога запуска 22.11, top_role_votes — голоса лучшего фильма ×
# заметность роли (данные TMDB этого дня).
DAY_PEOPLE = [
    person("Скарлетт Йоханссон", 2.99, 28311),
    person("Мадс Миккельсен", 2.82, 16971),
    person("Джейми Ли Кёртис", 2.72, 10393),
    person("Марк Руффало", 2.67, 40443),
    # «Гарри Поттер и Дары Смерти» с 91-й строкой титров: фильм знаменитый,
    # роли нет — 21 090 × 0.25.
    person("Джейми Кэмпбелл Бауэр", 2.69, 5273),
]


class BirthdayRankingTest(unittest.TestCase):
    def test_film_star_puts_ruffalo_into_the_top_four(self):
        ranked = people.rank_by_star(DAY_PEOPLE)
        names = [p["name"] for p in ranked[:4]]
        self.assertEqual(
            names,
            ["Скарлетт Йоханссон", "Мадс Миккельсен", "Марк Руффало", "Джейми Ли Кёртис"],
        )
        self.assertNotIn("Джейми Кэмпбелл Бауэр", names)

    def test_episode_in_a_blockbuster_is_not_film_fame(self):
        episode = {"fame": 2.6, "top_role_votes": 5273}
        lead = {"fame": 2.6, "top_role_votes": 14847}
        self.assertGreater(people.star_score(lead), people.star_score(episode))

    def test_raw_movie_votes_are_enough_without_role_weight(self):
        self.assertGreater(
            people.star_score({"fame": 2.6, "max_movie_votes": 40000}), 0
        )


class FilmFranchiseTest(unittest.TestCase):
    def test_marvel_films_are_one_franchise(self):
        for title in (
            "Мстители",
            "Мстители: Финал",
            "Первый мститель: Противостояние",
            "Первый мститель: Другая война",
            "Железный человек 2",
            "Чёрная вдова",
            "Тор: Рагнарёк",
            "Доктор Стрэндж",
        ):
            with self.subTest(title=title):
                self.assertEqual(people.film_franchise(title), "Marvel")

    def test_other_franchises(self):
        self.assertEqual(people.film_franchise("Изгой-один: Звёздные войны. Истории"), "Звёздные войны")
        self.assertEqual(people.film_franchise("Хэллоуин"), "Хэллоуин")
        self.assertEqual(
            people.film_franchise("Фантастические твари: Тайны Дамблдора"), "Гарри Поттер"
        )

    def test_ordinary_films_have_no_franchise(self):
        for title in ("Престиж", "Люси", "Остров проклятых", "Охота", "Достать ножи"):
            with self.subTest(title=title):
                self.assertIsNone(people.film_franchise(title))


class FilmChoiceTest(unittest.TestCase):
    def test_one_franchise_per_actor(self):
        """Йоханссон 22.11: «Мстители» и «Первый мститель» — одна франшиза."""
        credits = {"cast": [
            {"id": 1, "title": "Мстители", "vote_count": 40444, "order": 4,
             "character": "Natasha Romanoff / Black Widow"},
            {"id": 2, "title": "Мстители: Война бесконечности", "vote_count": 33463, "order": 5},
            {"id": 3, "title": "Мстители: Финал", "vote_count": 29481, "order": 4},
            {"id": 4, "title": "Первый мститель: Противостояние", "vote_count": 24902, "order": 2},
            {"id": 5, "title": "Железный человек 2", "vote_count": 23268, "order": 3},
            {"id": 6, "title": "Престиж", "vote_count": 18512, "order": 5},
            {"id": 7, "title": "Люси", "vote_count": 17590, "order": 0},
            {"id": 8, "title": "Она", "vote_count": 15869, "order": 1, "character": "Samantha (voice)"},
        ]}
        self.assertEqual(
            people.pick_films(credits, [], "Скарлетт Йоханссон"), "«Мстители», «Люси»"
        )

    def test_episodic_blockbuster_loses_to_a_prominent_role(self):
        """Миккельсен 22.11: «Изгой-один» (9-я строка) вместо его ролей."""
        credits = {"cast": [
            {"id": 1, "title": "Доктор Стрэндж", "vote_count": 24244, "order": 4,
             "character": "Kaecilius"},
            {"id": 2, "title": "Изгой-один: Звёздные войны. Истории", "vote_count": 17004, "order": 9,
             "character": "Galen Erso"},
            {"id": 3, "title": "007: Казино Рояль", "vote_count": 12260, "order": 2,
             "character": "Le Chiffre"},
            {"id": 4, "title": "Битва титанов", "vote_count": 6957, "order": 2, "character": "Draco"},
            {"id": 5, "title": "Фантастические твари: Тайны Дамблдора", "vote_count": 5373, "order": 2},
            {"id": 6, "title": "Охота", "vote_count": 5111, "order": 0, "character": "Lucas"},
        ]}
        self.assertEqual(
            people.pick_films(credits, [], "Мадс Миккельсен"),
            "«Доктор Стрэндж», «007: Казино Рояль»",
        )

    def test_episodic_blockbuster_loses_to_a_prominent_role_in_both_slots(self):
        """23.11: и первый, и второй фильм — по формуле «голоса × роль».

        Раньше первый брался по чистым голосам (решение 18.11 про Оуэна
        Уилсона), поэтому эпизод в блокбастере снова обгонял главные роли.
        """
        credits = {"cast": [
            {"id": 1, "title": "Марли и я", "vote_count": 4929, "order": 0},
            {"id": 2, "title": "Армагеддон", "vote_count": 8975, "order": 7},
            {"id": 3, "title": "Чудо", "vote_count": 8474, "order": 2},
            {"id": 4, "title": "Полночь в Париже", "vote_count": 7991, "order": 0},
        ]}
        self.assertEqual(people.pick_films(credits, [], "Оуэн Уилсон"), "«Чудо», «Полночь в Париже»")


if __name__ == "__main__":
    unittest.main()
