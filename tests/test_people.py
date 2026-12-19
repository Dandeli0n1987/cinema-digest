"""Именинники дня (digest/people.py). Сеть не нужна: ответы TMDB и Wikidata подменены."""

import datetime as dt
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from digest import people  # noqa: E402
from test_digest import make_cfg  # noqa: E402

NOW = dt.datetime(2026, 11, 13, 10, 0, tzinfo=dt.timezone(dt.timedelta(hours=3)))


def person(pid, fame, is_ru=False, ru_views=0, name=None, movie_votes=1000):
    return {"id": pid, "name": name or f"P{pid}", "fame": fame, "is_ru": is_ru, "ru_views": ru_views,
            "max_movie_votes": movie_votes}


class NamesTest(unittest.TestCase):
    """Имена в постах 10–12.11: «Густаф Скашгорд», «Стенли Туччи», «Виктор Иванович Сухоруков»."""

    def test_wikidata_name_wins_over_tmdb_aliases(self):
        name, source = people.choose_display_name(
            "Густаф Скарсгард", "Gustaf Skarsgård", ["Густаф Скашгорд", "Gustaf Skarsgard"]
        )
        self.assertEqual((name, source), ("Густаф Скарсгард", "Wikidata"))
        self.assertEqual(
            people.choose_display_name("Стэнли Туччи", "Стэнли Туччи", ["Стенли Туччи"])[0],
            "Стэнли Туччи",
        )

    def test_patronymic_removed(self):
        self.assertEqual(people.strip_patronymic("Виктор Иванович Сухоруков"), "Виктор Сухоруков")
        self.assertEqual(people.strip_patronymic("Ирина Петровна Купченко"), "Ирина Купченко")
        self.assertEqual(people.strip_patronymic("Хелена Бонем Картер"), "Хелена Бонем Картер")
        self.assertEqual(people.strip_patronymic("Сара Джессика Паркер"), "Сара Джессика Паркер")

    def test_fallbacks(self):
        # В Wikidata нет русского имени — берём русское имя TMDB
        self.assertEqual(people.choose_display_name("Sam Rockwell", "Сэм Рокуэлл", []),
                         ("Сэм Рокуэлл", "TMDB"))
        # Нет и его — первый кириллический псевдоним
        self.assertEqual(people.choose_display_name("Sam Rockwell", "Sam Rockwell", ["Сэм Роквелл"]),
                         ("Сэм Роквелл", "псевдоним TMDB"))
        # Украинский псевдоним не годится — лучше латиница
        self.assertEqual(
            people.choose_display_name("Ivan Ostrochovský", "Ivan Ostrochovský", ["Іван Остроховський"])[0],
            "Ivan Ostrochovský",
        )
        # Совсем нет кириллицы
        self.assertEqual(people.choose_display_name("Sam Rockwell", "Sam Rockwell", [])[0], "Sam Rockwell")


class FilmsTest(unittest.TestCase):
    def test_famous_first_and_one_per_franchise(self):
        known_for = [
            {"id": 1, "title": "Люди Икс", "vote_count": 9000},
            {"id": 2, "title": "Люди Икс 2", "vote_count": 8000},
            {"id": 3, "title": "Голос. Дети", "vote_count": 12},
        ]
        credits = {"cast": [
            {"id": 4, "title": "Роковая женщина", "vote_count": 2500, "order": 0, "popularity": 10},
            {"id": 5, "title": "Случайная роль", "vote_count": 150, "order": 7, "popularity": 1},
        ]}
        self.assertEqual(people.pick_films(credits, known_for, "Ребекка Ромейн"),
                         "«Люди Икс», «Роковая женщина»")

    def test_prominent_role_beats_film_votes(self):
        # 23.11: оба фильма выбираются одной формулой «голоса × заметность
        # роли». У Оуэна Уилсона главные роли («Чудо», «Полночь в Париже»)
        # важнее эпизода в «Армагеддоне» (7-я строка титров).
        credits = {"cast": [
            {"id": 1, "title": "Марли и я", "vote_count": 4929, "order": 0},
            {"id": 2, "title": "Армагеддон", "vote_count": 8975, "order": 7},
            {"id": 3, "title": "Чудо", "vote_count": 8474, "order": 2},
            {"id": 4, "title": "Полночь в Париже", "vote_count": 7991, "order": 0},
        ]}
        self.assertEqual(
            people.pick_films(credits, [], "Оуэн Уилсон"), "«Чудо», «Полночь в Париже»"
        )

    def test_uncredited_and_far_roles_skipped(self):
        # «Ночь в Музее» в TMDB числится uncredited и 42-м в титрах,
        # «Гранд Будапешт» — 16-м: роль есть, но её не видно.
        credits = {"cast": [
            {"id": 1, "title": "Ночь в Музее", "vote_count": 11368, "order": 42,
             "character": "Jedediah Smith (uncredited)"},
            {"id": 2, "title": "Отель «Гранд Будапешт»", "vote_count": 16764, "order": 16,
             "character": "M. Chuck"},
            {"id": 3, "title": "Армагеддон", "vote_count": 8975, "order": 7,
             "character": "Oscar"},
        ]}
        self.assertEqual(people.pick_films(credits, [], "Оуэн Уилсон"), "«Армагеддон»")

    def test_series_from_known_for_is_used(self):
        # Сериал в known_for не лежит в movie_credits — его берём как есть.
        known_for = [{"id": 9, "name": "Притворство", "vote_count": 5221, "media_type": "tv"}]
        self.assertEqual(people.pick_films({"cast": []}, known_for, "X"), "«Притворство»")

    def test_minor_roles_and_few_votes_skipped(self):
        credits = {"cast": [
            {"id": 1, "title": "Эпизод", "vote_count": 5000, "order": 30},
            {"id": 2, "title": "Никто не видел", "vote_count": 20, "order": 0},
            {"id": 3, "title": "Главная роль", "vote_count": 800, "order": 0},
        ]}
        self.assertEqual(people.pick_films(credits, [], "X"), "«Главная роль»")

    def test_director_films_count(self):
        credits = {"cast": [], "crew": [{"id": 9, "title": "Мой фильм", "job": "Director", "vote_count": 3000}]}
        self.assertEqual(people.pick_films(credits, [], "X"), "«Мой фильм»")

    def test_nothing_found(self):
        self.assertEqual(people.pick_films({}, [], "X"), "«Кино»")

    def test_voice_and_far_role_skipped(self):
        known_for = [
            {"id": 1, "title": "Король Лев", "vote_count": 12000},
            {"id": 2, "title": "Сестричка, действуй", "vote_count": 5000},
        ]
        credits = {"cast": [
            {"id": 1, "title": "Король Лев", "character": "Шензи (voice)",
             "vote_count": 12000, "order": 11},
            {"id": 2, "title": "Сестричка, действуй", "character": "Делорис Ван Картье",
             "vote_count": 5000, "order": 0},
        ]}
        self.assertEqual(
            people.pick_films(credits, known_for, "Вупи Голдберг"),
            "«Сестричка, действуй»",
        )

    def test_tv_shows_fill_when_movies_are_cameos(self):
        known_for = [
            {"id": 1, "title": "Джокер", "vote_count": 14000},
            {"id": 2, "title": "Женщина-кошка", "vote_count": 8000},
        ]
        credits = {
            "cast": [
                {"id": 1, "title": "Джокер", "character": "Мать Артура (voice)",
                 "vote_count": 14000, "order": 12},
                {"id": 2, "title": "Женщина-кошка", "character": "Эпизод",
                 "vote_count": 8000, "order": 25},
            ],
            "tv_cast": [
                {"id": 3, "name": "Шестифутовый под небесами", "character": "Рут Фишер",
                 "vote_count": 900, "order": 2},
            ],
        }
        self.assertEqual(
            people.pick_films(credits, known_for, "Фрэнсис Конрой"),
            "«Шестифутовый под небесами»",
        )

    def test_prominent_tv_shows_compete_with_movies(self):
        credits = {
            "cast": [
                {"id": 1, "title": "Фильм A", "vote_count": 4000, "order": 0},
                {"id": 2, "title": "Фильм B", "vote_count": 3500, "order": 0},
            ],
            "tv_cast": [
                {"id": 3, "name": "Во все тяжкие", "vote_count": 20000, "order": 0},
                {"id": 4, "name": "Лучше звоните Солу", "vote_count": 12000, "order": 1},
            ],
        }
        self.assertEqual(
            people.pick_films(credits, [], "Стивен Бауэр"),
            "«Во все тяжкие», «Лучше звоните Солу»",
        )

    def test_franchise_key(self):
        self.assertEqual(people.franchise_key("Люди Икс: Апокалипсис"), people.franchise_key("Люди Икс 2"))
        self.assertNotEqual(people.franchise_key("Начало"), people.franchise_key("Титаник"))


class FameAndQuotaTest(unittest.TestCase):
    def test_fame_grows_with_each_signal(self):
        base = people.fame_score(1000, 20, 5)
        self.assertGreater(people.fame_score(100000, 20, 5), base)
        self.assertGreater(people.fame_score(1000, 80, 5), base)
        self.assertGreater(people.fame_score(1000, 20, 50), base)
        self.assertEqual(people.fame_score(0, 0, 0), 0)

    def test_quota_replaces_weakest_foreigner_with_megastar(self):
        ranked = [person(1, 3.5), person(2, 3.2), person(3, 3.0), person(4, 2.9),
                  person(5, 2.6, is_ru=True, ru_views=50000)]
        final = people.apply_ru_quota(ranked, 4, 1, min_fame=2.4, min_ru_views=15000)
        self.assertEqual([p["id"] for p in final], [1, 2, 3, 5])

    def test_quota_ignores_weak_russians(self):
        ranked = [person(1, 3.5), person(2, 3.2), person(3, 2.1, is_ru=True, ru_views=900)]
        final = people.apply_ru_quota(ranked, 2, 1, min_fame=2.4, min_ru_views=15000)
        self.assertEqual([p["id"] for p in final], [1, 2])

    def test_split_weak_ru(self):
        kept, dropped = people.split_weak_ru(
            [person(1, 2.0), person(2, 2.5, True, 20000),
             person(3, 2.5, True, 100),
             person(4, 2.5, True, 20000, movie_votes=55)], 2.4, 15000
        )
        self.assertEqual(
            ([p["id"] for p in kept], [p["id"] for p in dropped]), ([1, 2], [3, 4])
        )

    def test_quota_ignores_ru_star_without_film_roles(self):
        # Лолита Милявская 14.11: fame и ru-wiki как у мегазвезды,
        # но лучшие роли — 55 и 19 голосов TMDB.
        ranked = [person(1, 3.5), person(2, 3.2),
                  person(3, 2.6, is_ru=True, ru_views=20000, movie_votes=55)]
        final = people.apply_ru_quota(ranked, 2, 1, min_fame=2.4, min_ru_views=15000)
        self.assertEqual([p["id"] for p in final], [1, 2])

    def test_known_actors_floor(self):
        strong = people.limit_to_known_actors([person(1, 3.0), person(2, 2.5), person(3, 1.0)], 2.3, 2)
        self.assertEqual([p["id"] for p in strong], [1, 2])
        # если сильных меньше минимума — верхушка как есть, а не пустой блок
        weak = people.limit_to_known_actors([person(1, 2.0), person(2, 1.0), person(3, 0.5)], 2.3, 2)
        self.assertEqual([p["id"] for p in weak], [1, 2])

    def test_dedupe_merges_world_and_ru(self):
        merged = people.dedupe_candidates([
            {"qid": "Q1", "name": "Виктор Сухоруков", "year": 1951, "is_ru": False},
            {"qid": "Q1", "name": "Виктор Сухоруков", "year": 1951, "is_ru": True, "ru_title": "Сухоруков, Виктор"},
        ])
        self.assertEqual(len(merged), 1)
        self.assertTrue(merged[0]["is_ru"])
        self.assertEqual(merged[0]["ru_title"], "Сухоруков, Виктор")

    def test_stratify_mixes_decades(self):
        cands = [{"name": f"A{i}", "year": 2000 + i} for i in range(5)] + [{"name": "Old", "year": 1950}]
        self.assertIn("Old", [c["name"] for c in people.stratify_candidates(cands, 3)])


def tmdb_router(search_results, details_by_id):
    def fake_get_json(url, **kwargs):
        if url.endswith("/search/person"):
            return {"results": search_results}
        pid = int(url.rsplit("/", 1)[1])
        return details_by_id[pid]
    return fake_get_json


class TmdbActorTest(unittest.TestCase):
    def run_actor(self, results, details, name="Густаф Скарсгард", year=1980):
        with mock.patch.object(people.tmdb, "get_json", side_effect=tmdb_router(results, details)):
            return people.fetch_tmdb_actor(make_cfg(), name, year, 2026, sitelinks=40, ru_views=30000)

    def test_namesake_and_dead_skipped_name_from_wikidata(self):
        results = [
            {"id": 1, "name": "Gustaf Skarsgård", "profile_path": "/a.jpg", "popularity": 20},
            {"id": 2, "name": "Gustaf Skarsgård", "profile_path": "/b.jpg", "popularity": 15},
            {"id": 3, "name": "Gustaf Skarsgård", "profile_path": "/c.jpg", "popularity": 12,
             "known_for": [{"id": 10, "title": "Викинги", "vote_count": 6000}]},
        ]
        details = {
            1: {"birthday": "1955-11-12"},                       # однофамилец
            2: {"birthday": "1980-11-12", "deathday": "2020-01-01"},  # умер
            3: {"birthday": "1980-11-12", "also_known_as": ["Густаф Скашгорд"],
                "known_for_department": "Acting", "movie_credits": {"cast": []}},
        }
        actor = self.run_actor(results, details)
        self.assertEqual(actor["id"], 3)
        self.assertEqual(actor["name"], "Густаф Скарсгард")
        self.assertEqual(actor["age"], 46)
        self.assertEqual(actor["movies"], "«Викинги»")
        self.assertEqual(actor["role"], "")
        self.assertTrue(actor["photo_url"].endswith("/c.jpg"))

    def test_no_photo_no_actor(self):
        self.assertIsNone(self.run_actor([{"id": 1, "name": "X", "popularity": 50}], {}))

    def test_low_popularity_skipped(self):
        results = [{"id": 1, "name": "X", "profile_path": "/x.jpg", "popularity": 0.1}]
        self.assertIsNone(self.run_actor(results, {1: {"birthday": "1980-11-12"}}))


class BirthdayFlowTest(unittest.TestCase):
    def test_full_flow_with_quota_and_failing_candidate(self):
        world = [{"qid": f"Q{i}", "name": f"Актёр {i}", "year": 1970 + i, "sitelinks": 50 - i,
                  "is_ru": False, "ru_title": None} for i in range(10)]
        ru = [{"qid": "Q99", "name": "Виктор Иванович Сухоруков", "year": 1951, "sitelinks": 30,
               "is_ru": True, "ru_title": "Сухоруков, Виктор Иванович"}]

        def fake_actor(cfg, name, year, now_year, sitelinks, ru_views, is_ru):
            if name == "Актёр 9":
                raise RuntimeError("сбой TMDB")
            fame = 3.0 + sitelinks / 100 if not is_ru else 2.6
            return {"id": name, "name": people.strip_patronymic(name), "fame": fame, "is_ru": is_ru,
                    "ru_views": 40000 if is_ru else 1000, "max_movie_votes": 5000,
                    "age": now_year - year, "movies": "«Кино»"}

        cfg = make_cfg(ru_quota=1, ru_quota_min_fame=2.4, min_actor_fame=2.3)
        with mock.patch.object(people.select, "get_wikidata_candidates", return_value=world), \
                mock.patch.object(people.select, "get_wikidata_ru_candidates", return_value=ru), \
                mock.patch.object(people.select, "get_ruwiki_pageviews", return_value={}), \
                mock.patch.object(people.select, "fetch_tmdb_actor", side_effect=fake_actor), \
                self.assertLogs("cinema-digest", level="WARNING") as logs:
            final = people.get_birthday_actors(cfg, NOW)
        names = [p["name"] for p in final]
        self.assertEqual(len(final), 4)
        self.assertIn("Виктор Сухоруков", names)  # квота РФ, без отчества
        self.assertTrue(any("Актёр 9" in line and "сбой TMDB" in line for line in logs.output))


if __name__ == "__main__":
    unittest.main()
