"""Ограничения отбора в пост как именованные правила (digest/policy/selection.py).

Каждое правило возвращает `SelectionRejection(rule, reason, detail)`; тесты
проверяют, что все id реестра достижимы, и держат два прохода отбора:
второй ослабляет только лимит канала.
"""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from digest import policy, ranking  # noqa: E402
from digest.policy.selection import (  # noqa: E402
    SELECTION_RULES,
    SelectionRejection,
    SelectionState,
)
from digest.policy.themes import OPINION_MIN_WEIGHT, RUSSIAN_NEWS_MIN_WEIGHT  # noqa: E402


def make_cluster(
    text: str,
    score: float = 1.0,
    *,
    channel: str = "a",
    sources=None,
    post_text: str | None = None,
) -> dict:
    """Кластер в том виде, в каком его отдаёт news.py (тема уже посчитана)."""
    cluster = {
        "text": text,
        "score": score,
        "channel": channel,
        "sources": list(sources) if sources is not None else [channel],
        "posts": [{"text": post_text if post_text is not None else text, "channel": channel}],
        "age_hours": 1.0,
    }
    cluster["theme"] = policy.rate_story(
        text, sources=cluster["sources"], posts=cluster["posts"]
    ).theme
    return cluster


def reject(cluster, state=None, channel_limit=None):
    state = state if state is not None else SelectionState(limit=5, min_weight=1.0)
    return state.try_add(cluster, ranking.selection_profile(cluster), channel_limit)


class SelectionRuleTest(unittest.TestCase):
    def test_russian_min_weight(self):
        cluster = make_cluster("Российский сериал «Слово пацана» получил приз.", score=1.0)
        result = reject(cluster)
        self.assertIsInstance(result, SelectionRejection)
        self.assertEqual(result.rule, "select.russian_min_weight")
        # Тот же текст с весом выше порога проходит.
        heavy = make_cluster("Российский сериал «Слово пацана» получил приз.", score=2.0)
        self.assertGreaterEqual(heavy["score"] * heavy["theme"], RUSSIAN_NEWS_MIN_WEIGHT)
        self.assertIsNone(reject(heavy))

    def test_video_without_link(self):
        cluster = make_cluster("Вышел трейлер «Оверлорд» с новыми сценами.", score=1.5)
        result = reject(cluster)
        self.assertEqual(result.rule, "select.video_without_link")
        # Ролик со ссылкой на YouTube проходит.
        linked = make_cluster(
            "Вышел трейлер «Оверлорд» с новыми сценами.",
            score=1.5,
            post_text="Вышел трейлер «Оверлорд» с новыми сценами. (https://youtu.be/x)",
        )
        self.assertIsNone(reject(linked))

    def test_trailer_cap(self):
        state = SelectionState(limit=5, min_weight=0.0, max_trailers=1)
        first = make_cluster(
            "Вышел трейлер «Оверлорд» с новыми сценами.",
            score=1.5,
            post_text="Вышел трейлер «Оверлорд». (https://youtu.be/a)",
        )
        second = make_cluster(
            "Вышел трейлер «Другой фильм» с новыми сценами.",
            score=1.2,
            channel="b",
            post_text="Вышел трейлер «Другой фильм». (https://youtu.be/b)",
        )
        self.assertIsNone(reject(first, state, 2))
        result = reject(second, state, 2)
        self.assertEqual(result.rule, "select.trailer_cap")
        self.assertIn("потолок 1", result.reason)

    def test_channel_limit_and_shared_story(self):
        state = SelectionState(limit=5, min_weight=0.0)
        own = make_cluster("Netflix объявил о переносе релиза фильма «Альфа».", score=2.0)
        self.assertEqual(
            state.rejection(own, ranking.selection_profile(own), 0).rule,
            "select.channel_limit",
        )
        # История, подтверждённая несколькими источниками, квоту канала не тратит.
        shared = make_cluster(
            "Netflix объявил о переносе релиза фильма «Альфа».",
            score=2.0,
            sources=["a", "b"],
        )
        self.assertIsNone(state.rejection(shared, ranking.selection_profile(shared), 0))

    def test_franchise_duplicate(self):
        state = SelectionState(limit=5, min_weight=0.0)
        first = make_cluster("Marvel анонсировала новых «Мстителей».", score=2.0)
        second = make_cluster(
            "Студия Marvel уволила режиссёра «Мстителей».", score=1.0, channel="b"
        )
        self.assertIsNone(reject(first, state))
        self.assertEqual(reject(second, state).rule, "select.franchise_duplicate")

    def test_subject_duplicate(self):
        state = SelectionState(limit=5, min_weight=1.0)
        first = make_cluster("Кристофер Нолан снимет новый фильм для Universal.", score=1.2)
        second = make_cluster(
            "Кристофер Нолан отменил проект после скандала.", score=1.0, channel="b"
        )
        self.assertIsNone(reject(first, state))
        result = reject(second, state)
        self.assertEqual(result.rule, "select.subject_duplicate")
        self.assertIn("кристофер нолан", result.reason)

    def test_below_threshold(self):
        state = SelectionState(limit=5, min_weight=1.0)
        cluster = make_cluster("Кристофер Нолан снимет новый фильм для Universal.", score=0.8)
        result = reject(cluster, state)
        self.assertEqual(result.rule, "select.below_threshold")
        self.assertIn(id(cluster), state.below)
        # Первые min_count историй берутся при любом весе.
        forgiving = SelectionState(limit=5, min_weight=1.0, min_count=2)
        self.assertIsNone(reject(cluster, forgiving))

    def test_opinion_threshold_does_not_fill_min_count(self):
        text = "Фрэнсис Лоуренс обвинил Джеймса Ганна в постоянных заморозках сериала."
        state = SelectionState(limit=5, min_weight=1.0, min_count=5)
        low = make_cluster(text, score=2.4)
        self.assertLess(low["score"] * low["theme"], OPINION_MIN_WEIGHT)
        self.assertEqual(reject(low, state).rule, "select.below_threshold")
        high = make_cluster(text, score=3.0)
        heavy_state = SelectionState(limit=5, min_weight=1.0, min_count=5)
        self.assertIsNone(reject(high, heavy_state))

    def test_interview_after_intro_cannot_fill_minimum(self):
        text = ("Братья Руссо прибыли с новой тактикой защиты «Доктора Дума». "
                "В интервью они сообщили, что фильм был дерзким.")
        state = SelectionState(limit=3, min_count=2)
        self.assertEqual(reject(make_cluster(text, score=1.71), state).rule, "select.below_threshold")

    def test_cancellations_leave_room_for_another_story(self):
        sugar = make_cluster("Сериал «Шугар» закрыт после двух сезонов.", score=1.1)
        city = make_cluster("Спин-офф «Звёздный городок» закрыт после одного сезона.", channel="b")
        film = make_cluster("Warner Bros. отменила комедию с Райаном Рейнольдсом.", channel="c")
        trailer = make_cluster("Трейлер «Мошенника» https://youtu.be/abc", channel="d")
        trace = []
        picked = ranking.select_top_clusters(
            [sugar, city, film, trailer], 3, min_weight=1, max_cancellations=2, explain=trace,
        )
        self.assertEqual(picked, [sugar, city, trailer])
        self.assertEqual(trace[2]["rule"], "select.cancellation_cap")

    def test_second_pass_keeps_cap_and_quality_threshold(self):
        closures = [
            make_cluster("Amazon закрыли сериал «Цитадель»."),
            make_cluster("Сериал «Шугар» не продлили.", channel="b"),
            make_cluster("Студия убрала из расписания комедию «Друзья-животные».", channel="c"),
        ]
        weak = make_cluster("«Маяк» вышел на Netflix.", score=0.7, channel="d")
        picked = ranking.select_top_clusters(
            closures + [weak], 3, min_weight=1, min_count=2, max_cancellations=2,
        )
        self.assertEqual(picked, closures[:2])

    def test_same_cancellation_cannot_use_both_slots(self):
        first = make_cluster("«Шугара» с Колином Фарреллом закрыли после второго сезона.")
        repeat = make_cluster("Сериал «Шугар» закрыт после двух сезонов.", channel="b")
        another = make_cluster("Netflix закрыл сериал «Гнев».", channel="c")
        trace = []
        picked = ranking.select_top_clusters(
            [first, repeat, another], 3, max_cancellations=2, explain=trace,
        )
        self.assertEqual(picked, [first, another])
        self.assertEqual(trace[1]["rule"], "select.cancellation_duplicate")

    def test_other_major_events_do_not_spend_cancellation_slots(self):
        events = [
            make_cluster("Студия уволила директора."),
            make_cluster("Фильм провалился в прокате.", channel="b"),
            make_cluster("Netflix отменил сериал «Гнев».", channel="c"),
        ]
        self.assertEqual(ranking.select_top_clusters(events, 3, max_cancellations=2), events)
        for text in ("Netflix опроверг отмену сериала.", "Сериал могут закрыть.",
                     "Фильм выйдет в мае. Прошлый проект отменили."):
            with self.subTest(text=text):
                self.assertFalse(ranking.selection_profile(make_cluster(text))["cancellation"])

    def test_box_office_duplicate(self):
        state = SelectionState(limit=5, min_weight=1.0)
        first = make_cluster("«Скрудж» собрал 42 млн в мировом прокате.", score=1.5)
        second = make_cluster(
            "«Другой фильм» собрал 12 млн в мировом прокате.", score=1.5, channel="b"
        )
        self.assertIsNone(reject(first, state))
        self.assertEqual(reject(second, state).rule, "select.box_office_duplicate")

    def test_all_rules_are_registered(self):
        self.assertEqual(len(SELECTION_RULES), len(set(SELECTION_RULES)))
        observed = {
            "select.russian_min_weight",
            "select.video_without_link",
            "select.trailer_cap",
            "select.channel_limit",
            "select.franchise_duplicate",
            "select.subject_duplicate",
            "select.below_threshold",
            "select.box_office_duplicate",
            "select.cancellation_duplicate",
            "select.cancellation_cap",
        }
        self.assertEqual(observed, set(SELECTION_RULES))


class SelectTopClustersTest(unittest.TestCase):
    def three_from_one_channel(self):
        return [
            make_cluster("Netflix объявил о переносе релиза фильма «Альфа».", 3.0),
            make_cluster("Netflix объявил о переносе релиза фильма «Бета».", 2.0),
            make_cluster("Netflix объявил о переносе релиза фильма «Гамма».", 1.0),
        ]

    def test_second_pass_relaxes_channel_limit_by_one(self):
        picked = ranking.select_top_clusters(self.three_from_one_channel(), 3, min_weight=0.0)
        self.assertEqual(len(picked), 3)
        titles = ["Альфа", "Бета", "Гамма"]
        for cluster, title in zip(picked, titles):
            self.assertIn(f"«{title}»", cluster["text"])

    def test_limit_and_order_by_weight(self):
        picked = ranking.select_top_clusters(self.three_from_one_channel(), 2, min_weight=0.0)
        self.assertEqual(len(picked), 2)
        self.assertIn("«Альфа»", picked[0]["text"])
        self.assertIn("«Бета»", picked[1]["text"])

    def test_second_pass_does_not_relax_franchise(self):
        clusters = [
            make_cluster("Marvel анонсировала новых «Мстителей».", 4.0),
            make_cluster("Netflix объявил о переносе релиза фильма «Альфа».", 3.0),
            make_cluster("Студия Marvel уволила режиссёра «Мстителей».", 2.0, channel="b"),
        ]
        picked = ranking.select_top_clusters(clusters, 3, min_weight=0.0)
        texts = [c["text"] for c in picked]
        self.assertEqual(len(texts), 2)
        self.assertNotIn("Студия Marvel уволила режиссёра «Мстителей».", texts)


if __name__ == "__main__":
    unittest.main()
