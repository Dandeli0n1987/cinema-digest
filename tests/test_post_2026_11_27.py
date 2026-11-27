"""Пост 27.11: три трейлера подряд — подборка роликов, а не дайджест дня.

Разбор запуска 45954749021 (27.11, 09:53 МСК): все три пункта — ролики.
- «Первый тизер Sonnental» — 4 источника, вес 2.26;
- «Первый тизер нового сезона „Ландышей“» — 3 источника, вес 1.95;
- «Смотрим первый трейлер сериала „Каменская. Перезагрузка“» — один канал,
  вес 1.87.

Потолка роликов в дневном отборе не было: лимит недельного выпуска
(«не больше двух трейлеров») в дневной отбор не переносился.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from digest import constants  # noqa: E402
from digest.ranking import is_trailer_lead, select_top_clusters  # noqa: E402


def cluster(text: str, score: float, sources=("a",), channel: str = "a") -> dict:
    return {
        "text": text,
        "score": score,
        "theme": None,
        "channel": channel,
        "sources": list(sources),
        "posts": [{"text": text, "channel": channel}],
        "age_hours": 1.0,
    }


class TrailerCapTest(unittest.TestCase):
    def trailers(self):
        return [
            cluster("Первый тизер (https://www.youtube.com/watch?v=aaa) сериала Sonnental "
                    "от создателей «Тьмы».", 1.62, sources=("a", "b", "c", "d")),
            cluster("Первый тизер (https://www.youtube.com/watch?v=bbb) нового сезона "
                    "«Ландышей».", 1.40, sources=("a", "b", "c"), channel="b"),
            cluster("Смотрим первый трейлер (https://www.youtube.com/watch?v=ccc) сериала "
                    "«Каменская. Перезагрузка».", 1.34, channel="c"),
        ]

    def test_third_trailer_is_skipped(self):
        major = cluster("Netflix отменил сериал «Ястреб» после первого сезона.", 1.02,
                        channel="d")
        picked = select_top_clusters(self.trailers() + [major], 3, max_trailers=2)
        texts = [item["text"] for item in picked]
        self.assertNotIn(
            "Смотрим первый трейлер сериала «Каменская. Перезагрузка».", texts
        )
        self.assertIn("Netflix отменил сериал «Ястреб» после первого сезона.", texts)
        self.assertEqual(sum(1 for text in texts if is_trailer_lead(text)), 2)

    def test_without_cap_the_third_trailer_wins(self):
        """Без потолка трейлер 1.87 обгоняет мажор 1.64 — как 27.11."""
        major = cluster("Netflix отменил сериал «Ястреб» после первого сезона.", 1.02,
                        channel="d")
        picked = select_top_clusters(self.trailers() + [major], 3)
        self.assertEqual(len(picked), 3)
        self.assertTrue(all(is_trailer_lead(item["text"]) for item in picked))

    def test_only_trailers_stay_at_two(self):
        picked = select_top_clusters(self.trailers(), 3, max_trailers=2)
        self.assertEqual(len(picked), 2)

    def test_constant_is_two(self):
        self.assertEqual(constants.MAX_TRAILERS_PER_POST, 2)


if __name__ == "__main__":
    unittest.main()
