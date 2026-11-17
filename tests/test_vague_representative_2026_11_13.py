"""Отзыв на кинодень 13.11: в пост ушёл кликбейт вместо факта.

kg-portal подал «Рейнольдс и Джекман в сценаристах Мстителей» как «пролезли
в самом непредсказуемом месте… шансы подросли», и это представление стало
текстом новости. Представителем кластера должен становиться пост с фактом.
"""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from digest import ranking  # noqa: E402


def post(channel_name, text, relative=1.0):
    return {"channel": channel_name, "text": text, "relative": relative, "views": 1000, "age_hours": 5}


class VagueRepresentativeTest(unittest.TestCase):
    CLICKBAIT = (
        "Хью Джекман и Райан Рейнольдс пролезли в \"Доктора Дума\" в самом непредсказуемом месте. "
        "Шансы увидеть Райана Рейнольдса и Хью Джекмана в \"Мстителях: Доктор Дум\" подросли."
    )
    FACT = (
        "Рейнольдс и Джекман в сценаристах Мстителей. Звезды «Дэдпула и Росомахи» Райан Рейнольдс "
        "и Хью Джекман оказались в списке сценаристов «Мстителей: Доктор Дум»."
    )

    def test_clickbait_detected(self):
        self.assertTrue(ranking.is_vague(self.CLICKBAIT))
        self.assertFalse(ranking.is_vague(self.FACT))

    def test_plot_words_are_not_clickbait(self):
        self.assertFalse(ranking.is_vague(
            "Трейлер «Вершины» Юрия Быкова. Загадочный Дмитрий Зорин прибывает в лагерь альпинистов."))

    def test_fact_represents_cluster(self):
        clusters = ranking.cluster_stories([
            post("kg-portal.ru", self.CLICKBAIT, 2.0),
            post("film.ru", self.FACT, 1.0),
        ])
        self.assertEqual(len(clusters), 1)
        self.assertTrue(clusters[0]["text"].startswith("Рейнольдс и Джекман в сценаристах"))


if __name__ == "__main__":
    unittest.main()
