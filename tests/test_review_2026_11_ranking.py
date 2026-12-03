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

def make_post(text, channel, relative=1.0, views=1000, age_hours=5.0):
    return {
        "text": text,
        "channel": channel,
        "relative": relative,
        "adjusted": relative,
        "views": views,
        "age_hours": age_hours,
    }


class ClusterPermalinkTest(unittest.TestCase):
    """Пункт 3: пермалинк кластера — первый непустой, а не первого поста."""

    def test_first_nonempty_permalink_wins(self):
        text = "Студия закрыла проект «Икс» без объяснений."
        seed = make_post(text, "rss")
        source = make_post(text, "qw")
        source["permalink"] = "https://t.me/qw/42"
        clusters = m.cluster_stories([seed, source])
        self.assertEqual(len(clusters), 1)
        # Одинаковые ключи — представителем остаётся первый пост без ссылки.
        self.assertEqual(clusters[0]["channel"], "rss")
        self.assertEqual(clusters[0]["permalink"], "https://t.me/qw/42")

class ClusterAllPostsTest(unittest.TestCase):
    """Пункт 12: кластер склеивает пересказ, похожий на любого его члена."""

    def test_retelling_of_second_member_joins_cluster(self):
        posts = [
            make_post("Джеймс Ганн уволен из DC Studios.", "a"),
            make_post("Джеймс Ганн покинул DC Studios после скандала.", "b"),
            make_post("После скандала Ганн покинул DC Studios.", "c"),
        ]
        clusters = m.cluster_stories(posts)
        self.assertEqual(len(clusters), 1)
        # Три канала подтверждают историю: 1.0 + 0.25 × 2 = 1.5,
        # а не сумма трёх (перепечатка не утраивает вес).
        self.assertEqual(clusters[0]["score"], 1.5)

class ThemeRegexTest(unittest.TestCase):
    """Пункт 13: мажорные слова в точных формах, имена режиссёров — с границами."""

    def test_adjectives_are_not_major_events(self):
        # «отменный», «умеренный», «закрытый показ» — не отмена, не смерть и не закрытие.
        for text in (
            "«Дюна 3» — отменный блокбастер, который стоит ждать.",
            "Фильм получил умеренный успех в прокате.",
            "Закрытый показ «Дюны 3» прошёл в Лос-Анджелесе.",
        ):
            with self.subTest(text=text):
                self.assertEqual(m.significance_factor(text), m.NEUTRAL_THEME)

    def test_death_reports_are_not_major_events(self):
        for text in (
            "Майкл Кейн умер.",
            "Майкл Кейн скончался.",
            "Актёр погиб.",
        ):
            with self.subTest(text=text):
                self.assertEqual(m.significance_factor(text), m.NEUTRAL_THEME)

    def test_review_weighs_like_trailer(self):
        self.assertEqual(
            m.significance_factor("Рецензия: провальная игра актёров портит фильм."),
            m.TRAILER_THEME,
        )

    def test_director_names_need_word_boundaries(self):
        # «Бойлер» и «Маликов» — не Бойл и не Малик.
        self.assertEqual(m.significance_factor("Трейлер фильма «Бойлер»."), m.TRAILER_THEME)
        self.assertEqual(m.significance_factor("Вышел трейлер «Маликов»."), m.TRAILER_THEME)
        # Падежные формы известного режиссёра по-прежнему дают 1.6.
        self.assertEqual(
            m.significance_factor("Вышел трейлер «Дюны 3» Дени Вильнёва."),
            m.TRAILER_DIRECTOR_THEME,
        )

class ChannelRelaxTest(unittest.TestCase):
    """M1: второй проход отбора ослабляет лимит канала, а не снимает его."""

    def test_second_pass_keeps_relaxed_channel_limit(self):
        clusters = [
            {
                "text": f"Студия отменила сериал «Икс {index}».",
                "channel": "a",
                "sources": ["a"],
                "score": 3.0,
            }
            for index in range(1, 7)
        ]
        picked = m.select_top_clusters(clusters, 5)
        self.assertEqual(len(picked), m.MAX_NEWS_PER_CHANNEL + 1)
        self.assertEqual(
            [cluster["text"] for cluster in picked],
            [cluster["text"] for cluster in clusters[: m.MAX_NEWS_PER_CHANNEL + 1]],
        )

class FranchiseCaseTest(unittest.TestCase):
    """M2: франшизы ловятся в падежных формах."""

    def test_franchise_cases(self):
        self.assertEqual(m.story_franchise("Сиквел «Аватара» выйдет в 2027."), "Аватар")
        self.assertEqual(m.story_franchise("Новый сериал по «Поттеру»."), "Гарри Поттер")

    def test_nominative_case_still_works(self):
        self.assertEqual(m.story_franchise("«Аватар 3» выйдет в декабре."), "Аватар")
        self.assertEqual(m.story_franchise("«Гарри Поттер» вернётся в кино."), "Гарри Поттер")
