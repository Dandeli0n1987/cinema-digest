"""Тесты шагов 1–2 по issue #4: бюджет длины и подтверждение/порог.

Запуск из корня репозитория:
    python -m unittest discover -s tests -v
Сеть и ключи не нужны.
"""

import datetime as dt
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import main as m  # noqa: E402
from digest import compose as compose_mod  # noqa: E402


NOW = dt.datetime(2026, 11, 11, 10, 0, tzinfo=m.MSK)


def make_cfg(**overrides):
    cfg = m.Config(
        tg_token="t", tg_chat_id="1", gemini_key="g", tmdb_key="k",
        admin_chat_id=None, allowed_user_ids=frozenset(),
        channel_urls=(), rss_urls=(), models=("x",), state_file=Path("state.json"),
        force=False, dry_run=True, min_news_views=0, news_max_age_hours=36,
        min_news_weight=m.DEFAULT_MIN_NEWS_WEIGHT, digest_url=m.DEFAULT_DIGEST_URL,
        ru_quota=0, ru_quota_min_fame=2.4, min_actor_fame=2.3,
        premiere_min_popularity=35, premiere_min_votes=10,
        yandex_key="", yandex_folder="", yandex_models=(), yandex_base_url="",
    )
    return replace(cfg, **overrides)


def story(text, score, channel="a"):
    return {"text": text, "channel": channel, "sources": [channel], "score": score}


class ConfirmationScoreTest(unittest.TestCase):
    def test_secondary_sources_give_diminishing_returns(self):
        posts = [
            {"channel": "a", "relative": 1.0},
            {"channel": "b", "relative": 1.0},
        ]
        self.assertAlmostEqual(m.confirmation_score(posts), 1.25)
        posts.append({"channel": "c", "relative": 1.0})
        self.assertAlmostEqual(m.confirmation_score(posts), 1.5)

    def test_bonus_is_capped_and_channel_not_counted_twice(self):
        many = [{"channel": chr(ord("a") + index), "relative": 1.0} for index in range(6)]
        # Потолок бонуса +0.5 (18.11): при +1.0 перепечатки догоняли трейлеры.
        self.assertAlmostEqual(m.confirmation_score(many), 1.5)
        same = [
            {"channel": "a", "relative": 1.0},
            {"channel": "a", "relative": 5.0},
            {"channel": "b", "relative": 1.0},
        ]
        # Один канал считается по лучшему посту: 5.0 + 0.25 × 1.0.
        self.assertAlmostEqual(m.confirmation_score(same), 5.25)

    def test_one_channel_is_one_voice_even_with_two_links(self):
        posts = [
            {"channel": "a", "relative": 1.0, "text": "Новость (https://example.com/one)."},
            {"channel": "a", "relative": 2.0, "text": "Новость (https://example.com/two)."},
            {"channel": "b", "relative": 1.0, "text": "Новость (https://example.com/three)."},
        ]
        self.assertAlmostEqual(m.confirmation_score(posts), 2.25)

    def test_same_article_is_one_voice(self):
        posts = [
            {"channel": "a", "relative": 1.0, "text": "Новость (https://example.com/x)."},
            {"channel": "b", "relative": 1.0, "text": "Новость (https://example.com/x)."},
        ]
        self.assertAlmostEqual(m.confirmation_score(posts), 1.0)

    def test_cluster_uses_confirmation_score(self):
        posts = [
            {"text": "Студия отменила сериал «Икс».", "channel": "a", "relative": 1.0,
             "views": 1000, "age_hours": 5.0},
            {"text": "Студия отменила сериал «Икс» после скандала.", "channel": "b",
             "relative": 1.0, "views": 1000, "age_hours": 5.0},
        ]
        clusters = m.cluster_stories(posts)
        self.assertEqual(len(clusters), 1)
        self.assertAlmostEqual(clusters[0]["score"], 1.25)


class RumorThemeTest(unittest.TestCase):
    def test_rumor_is_penalized_until_second_source(self):
        text = "По слухам, студию покинул руководитель после скандала."
        base = m.significance_factor(text)
        self.assertTrue(m.is_rumor(text))
        self.assertAlmostEqual(m.theme_for_cluster(text, ["a"]), round(base * 0.7, 3))
        self.assertAlmostEqual(m.theme_for_cluster(text, ["a", "b"]), base)

    def test_reprints_of_one_article_do_not_confirm_rumor(self):
        text = "По слухам, студию покинул руководитель после скандала."
        base = m.significance_factor(text)
        same = [
            {"channel": "a", "relative": 1.0, "text": "Слух (https://example.com/x)."},
            {"channel": "b", "relative": 1.0, "text": "Слух (https://example.com/x)."},
        ]
        self.assertAlmostEqual(
            m.theme_for_cluster(text, ["a", "b"], same), round(base * 0.7, 3)
        )
        different = [
            {"channel": "a", "relative": 1.0, "text": "Слух (https://example.com/x)."},
            {"channel": "b", "relative": 1.0, "text": "Слух (https://example.com/y)."},
        ]
        self.assertAlmostEqual(m.theme_for_cluster(text, ["a", "b"], different), base)

    def test_confirmed_rumor_is_not_a_rumor(self):
        self.assertFalse(m.is_rumor("Слухи о фильме подтвердились."))
        self.assertTrue(m.is_rumor("Слухи о фильме не подтвердились."))

    def test_denial_is_not_a_rumor(self):
        text = "Студия опровергла слухи об отмене сериала."
        self.assertFalse(m.is_rumor(text))
        self.assertEqual(m.theme_for_cluster(text, ["a"]), m.NEUTRAL_THEME)


class OneNewsPerPersonTest(unittest.TestCase):
    def test_second_story_about_same_person_is_skipped(self):
        clusters = [
            story("Джеймс Ганн уволен из студии.", 3.0, "a"),
            story("Джеймс Ганн ответил на увольнение.", 2.5, "b"),
            story("Вышел трейлер «Одиссеи» Кристофера Нолана.", 1.0, "c"),
        ]
        picked = m.select_top_clusters(clusters, 2)
        self.assertEqual([item["text"] for item in picked], [
            "Джеймс Ганн уволен из студии.",
            "Вышел трейлер «Одиссеи» Кристофера Нолана.",
        ])


class OneBoxOfficeStoryTest(unittest.TestCase):
    """Issue #7: две новости про сборы в одном посте недопустимы."""

    def test_second_box_office_story_is_skipped(self):
        clusters = [
            story("«Скрудж» дебютировал в мировом прокате с 42 млн долларов.", 2.0, "a"),
            story("Вышел трейлер «Одиссеи» Кристофера Нолана.", 1.8, "b"),
            story("Два боевика собрали по 5 млн на старте проката.", 1.0, "c"),
        ]
        picked = m.select_top_clusters(clusters, 3)
        texts = [item["text"] for item in picked]
        self.assertIn("«Скрудж» дебютировал в мировом прокате с 42 млн долларов.", texts)
        self.assertNotIn("Два боевика собрали по 5 млн на старте проката.", texts)
        self.assertEqual(len(picked), 2)

    def test_major_failure_is_not_routine_box_office(self):
        self.assertFalse(
            m.is_box_office_news("Фильм провалился в прокате, убытки превысят $120 млн.")
        )
        self.assertTrue(m.is_box_office_news("«Скрудж» дебютировал в мировом прокате с 42 млн."))

    def test_daily_box_office_theme_is_neutral(self):
        self.assertEqual(m.BOX_OFFICE_DAILY_THEME, m.NEUTRAL_THEME)


class NewsBudgetTest(unittest.TestCase):
    def test_budget_by_theme(self):
        cases = {
            "Студия отменила сериал «Икс».": ("мажор", 220),
            "Вышел трейлер «Одиссеи» Кристофера Нолана.": ("трейлер", 160),
            "Для «Оружейного барона 2» выпустили новый тизер.": ("кастинг/мнение", 110),
            "«Как ограбить банк» получил 53% на Rotten Tomatoes.": ("реакция", 160),
            "Актёр хочет ещё один сольный фильм.": ("кастинг/мнение", 110),
            "Съёмки «Зет» стартовали в Праге.": ("обычная", 140),
        }
        for text, (kind, budget) in cases.items():
            with self.subTest(text=text):
                plan = m.plan_news_budgets([text], [], [], NOW)
                self.assertEqual(plan.kinds, [kind])
                self.assertEqual(plan.budgets, [budget])

    def test_third_news_is_dropped_when_no_room(self):
        news = [
            "Студия отменила сериал «Икс».",
            "Студия отменила сериал «Игрек».",
            "Студия отменила сериал «Зет».",
        ]
        plan = m.plan_news_budgets(news, [], [], NOW, limit=560)
        self.assertEqual(len(plan.news), 2)
        self.assertLessEqual(sum(plan.budgets), plan.available)

    def test_prompt_gets_type_and_budget(self):
        prompt = m.build_prompt(["a", "b"], ["мажор", "трейлер"], [220, 160])
        self.assertIn("НОВОСТЬ 1 (мажор, до 220 символов): a", prompt)
        self.assertIn("НОВОСТЬ 2 (трейлер, до 160 символов): b", prompt)
        self.assertIn("одно предложение", prompt)
        self.assertIn("не больше двух", prompt)


class LenientGenerationTest(unittest.TestCase):
    LONG_SOURCE = (
        "Warner Bros. отменила сиквел «Бэтмена» за 200 млн долларов. "
        "Подробности (https://variety.com/x)."
    )
    SHORT_SOURCE = "Вышел трейлер «Одиссеи» Кристофера Нолана."

    def test_overlong_line_falls_back_without_losing_other_lines(self):
        answer = (
            "1. " + ("Очень длинная новость про съёмки фильма. " * 12).strip() + "\n"
            "2. Вышел трейлер «Одиссеи» Кристофера Нолана."
        )
        with mock.patch.object(compose_mod, "call_gemini", return_value=answer):
            post = m.generate_digest_text(
                make_cfg(), NOW, [], [self.LONG_SOURCE, self.SHORT_SOURCE], []
            )
        self.assertIn("Warner Bros. отменила сиквел «Бэтмена»", post)
        self.assertIn("Вышел трейлер «Одиссеи» Кристофера Нолана.", post)

    def test_ordinary_news_allows_only_one_sentence(self):
        source = "Съёмки «Зет» стартовали в Праге. Они продлятся три месяца."
        line, problems = compose_mod.check_news_sentence(
            "Съёмки «Зет» стартовали в Праге. Они продлятся три месяца.",
            source,
            max_sentences=1,
        )
        self.assertIsNone(line)
        self.assertTrue(any("предложений 2" in problem for problem in problems), problems)

    def test_fallback_for_ordinary_news_is_one_sentence(self):
        line = compose_mod.fallback_line(
            "Съёмки «Зет» стартовали в Праге. Они продлятся три месяца.", 140
        )
        self.assertIn("Съёмки «Зет» стартовали в Праге.", line)
        self.assertNotIn("продлятся", line)

    def test_post_over_1024_is_not_rejected(self):
        celebrities = [
            {"name": f"Актёр {index}", "age": 40 + index, "role": "",
             "movies": "«Фильм один», «Фильм два», «Фильм три»"}
            for index in range(5)
        ]
        premieres = [
            {"title": "Разделение", "kind": "сериал"},
            {"title": "Дюна: Часть третья", "kind": "фильм"},
        ]
        line = ("Слово " * 65).strip() + "."
        answer = f"1. {line}\n2. {line}"
        digest, reasons = compose_mod._llm_attempt(
            make_cfg(),
            lambda cfg, prompt: answer,
            "промпт",
            NOW,
            ["Студия отменила сериал «Икс».", "Вышел трейлер «Игрек»."],
            celebrities,
            premieres,
            [400, 400],
        )
        self.assertIsNone(reasons)
        self.assertIsNotNone(digest)
        self.assertGreater(compose_mod.visible_length(digest), compose_mod.POST_LIMIT)


if __name__ == "__main__":
    unittest.main()
