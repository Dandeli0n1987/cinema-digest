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
        self.assertEqual(clusters[0]["score"], 3)
