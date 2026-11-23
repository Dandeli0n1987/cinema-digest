"""Пост 23.11: подбор актёров и именинники-неактёры повторно попали в пост.

Разбор запуска 45127171894 (23.11, 09:53 МСК):
- «В фильме „Мстители: Доктор Дум“ появится Кейт Бишоп в исполнении Хейли
  Стайнфелд» — кастинг, который лексикон не узнал («в исполнении»), получил
  тему 1.0 и занял первое место;
- Франко Неро шёл по «Джону Уику 2» (8-я строка титров): первый фильм
  выбирался по чистым голосам TMDB, а не по заметности роли;
- в блок именинников попала Келли Брук (модель, «Пираньи 3D» 4-й строкой):
  порог fame проверял известность в Википедии, а не кинороль;
- «Голодные игры: 225 млн» отбрасывались как дубль сборов документалки A24:
  слова «доллар, миров, сбор» считались общим сюжетом.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from digest import people  # noqa: E402
from digest.ranking import MINOR_THEME, significance_factor  # noqa: E402
from digest.text import duplicate_reason  # noqa: E402


class CastingPhraseTest(unittest.TestCase):
    def test_performed_by_is_casting(self):
        """23.11: «Кейт Бишоп в исполнении Хейли Стайнфелд» — не событие."""
        text = (
            "В фильме «Мстители: Доктор Дум» появится Кейт Бишоп в исполнении "
            "Хейли Стайнфелд, а Соколиного глаза не будет, и блокбастер выйдет "
            "18 декабря."
        )
        self.assertEqual(significance_factor(text), MINOR_THEME)

    def test_returns_in_the_role_is_casting(self):
        for text in (
            "Хейли Стайнфелд вернётся в роли Кейт Бишоп в новых «Мстителях».",
            "Актриса появится в роли Кейт Бишоп в новых «Мстителях».",
        ):
            with self.subTest(text=text):
                self.assertEqual(significance_factor(text), MINOR_THEME)

    def test_casting_in_the_second_sentence(self):
        """Настоящий текст kinopoisk_soon: актёр назван во втором предложении."""
        text = (
            "В фильме «Мстители: Доктор Дум» (https://variety.com/2026/film/news/hailee-"
            "steinfeld-avengers-doomsday-kate-bishop-1236955585/) появится Кейт Бишоп. "
            "Героиню вновь сыграла Хейли Стайнфелд. Соколиного глаза в исполнении "
            "Джереми Реннера в кино не будет, по словам актера."
        )
        self.assertEqual(significance_factor(text), MINOR_THEME)

    def test_reviews_with_the_same_phrase_stay_events(self):
        """«В исполнении роли» в рецензии — оборот, а не подбор актёра."""
        text = (
            "«Новые похождения Клиффа Бута» получили 84% положительных рецензий "
            "от критиков. Том Харди в исполнении роли вышел убедительным."
        )
        self.assertGreater(significance_factor(text), MINOR_THEME)

    def test_confirmed_iconic_role_is_still_an_event(self):
        """Исключение 18.11 не сломали: подтверждённый новый Бонд — 1.4."""
        text = "Роберт Паттинсон утверждён на роль Джеймса Бонда в новом фильме."
        self.assertGreater(significance_factor(text), MINOR_THEME)


class BoxOfficeDuplicateTest(unittest.TestCase):
    def test_two_films_with_box_office_are_not_duplicates(self):
        """23.11: сборы документалки A24 и «Голодных игр» — разные новости."""
        a24 = (
            "Мировые сборы документального фильма A24 «Увидеть все» (https://www.indiewire.com/"
            "news/box-office/box-office-you-can-see-everything-crosses-100-million-globally-1235229888/) "
            "превысили 100 млн долларов."
        )
        hunger_games = (
            "Мировые сборы фильма «Голодные игры: Рассвет жатвы» достигли 225 млн долларов "
            "за первый уикенд."
        )
        self.assertIsNone(duplicate_reason(hunger_games, [a24]))

    def test_same_box_office_story_is_still_a_duplicate(self):
        """Те же имена и тот же сюжет по-прежнему ловятся."""
        first = "«Голодные игры: Рассвет жатвы» собрали 120 млн долларов в первый уикенд в США."
        second = "«Голодные игры: Рассвет жатвы» собрали 120 млн долларов в домашнем прокате."
        self.assertIsNotNone(duplicate_reason(second, [first]))


class FilmChoiceProminenceTest(unittest.TestCase):
    def test_bit_part_in_a_blockbuster_loses_first_slot(self):
        """Франко Неро 23.11: «Джон Уик 2» 8-й строкой титров — не его кино."""
        credits = {"cast": [
            {"id": 1, "title": "Джон Уик 2", "vote_count": 14865, "order": 8},
            {"id": 2, "title": "Крепкий орешек 2", "vote_count": 6732, "order": 4},
            {"id": 3, "title": "Джанго", "vote_count": 7254, "order": 0},
        ]}
        self.assertEqual(
            people.pick_films(credits, [], "Франко Неро"), "«Джанго», «Джон Уик 2»"
        )

    def test_one_franchise_per_actor_kept(self):
        """Правило «два фильма из разных франшиз» в новой сортировке живо."""
        credits = {"cast": [
            {"id": 1, "title": "Мстители", "vote_count": 40444, "order": 2},
            {"id": 2, "title": "Мстители: Финал", "vote_count": 29481, "order": 2},
            {"id": 3, "title": "Люси", "vote_count": 17590, "order": 0},
        ]}
        self.assertEqual(
            people.pick_films(credits, [], "Скарлетт Йоханссон"), "«Мстители», «Люси»"
        )


class CinemaWeightTest(unittest.TestCase):
    def test_best_role_ignores_voice_and_cameo(self):
        """Кино-вес не набирается озвучкой: у Майли Сайрус так выходило 6748."""
        credits = {"cast": [
            {"id": 1, "title": "Блокбастер", "vote_count": 20000, "order": 0,
             "character": "Герой (voice)"},
            {"id": 2, "title": "Камео", "vote_count": 15000, "order": 0,
             "character": "Себя (cameo)"},
            {"id": 3, "title": "Последняя песня", "vote_count": 3432, "order": 0},
        ]}
        self.assertEqual(people.best_role_score(credits), 3432)

    def test_far_cameo_is_not_a_cinema_role(self):
        """Неро 23.11: камео в «Джанго освобождённом» (18-я строка) — не кино."""
        credits = {"cast": [
            {"id": 1, "title": "Джанго освобождённый", "vote_count": 29019, "order": 18,
             "character": "Amerigo Vessepi"},
            {"id": 2, "title": "Джон Уик 2", "vote_count": 14865, "order": 8,
             "character": "Julius"},
        ]}
        self.assertAlmostEqual(people.best_role_score(credits), 14865 * 0.45)

    def test_model_without_prominent_role_is_dropped(self):
        """Келли Брук 23.11: кино-вес 1752 — модель в блоке звёзд кино не нужна."""
        people_list = [
            {"id": 1, "name": "Звезда", "fame": 3.0, "top_role_votes": 16000},
            {"id": 2, "name": "Модель", "fame": 2.4, "top_role_votes": 1752},
            {"id": 3, "name": "Актриса", "fame": 2.6, "top_role_votes": 6748},
        ]
        kept = people.limit_to_cinema_actors(people_list, 2500, 2)
        self.assertEqual([p["id"] for p in kept], [1, 3])

    def test_single_star_stays(self):
        """Если заметная кинороль есть у одного — показываем одного."""
        people_list = [
            {"id": 1, "name": "Звезда", "fame": 3.0, "top_role_votes": 16000},
            {"id": 2, "name": "Не актёр", "fame": 2.9, "top_role_votes": 10},
        ]
        kept = people.limit_to_cinema_actors(people_list, 2500, 2)
        self.assertEqual([p["id"] for p in kept], [1])

    def test_no_cinema_at_all_falls_back_to_top(self):
        people_list = [
            {"id": 1, "name": "Ведущий", "fame": 2.6, "top_role_votes": 10},
            {"id": 2, "name": "Модель", "fame": 2.5, "top_role_votes": 5},
        ]
        kept = people.limit_to_cinema_actors(people_list, 2500, 2)
        self.assertEqual([p["id"] for p in kept], [1, 2])


if __name__ == "__main__":
    unittest.main()
