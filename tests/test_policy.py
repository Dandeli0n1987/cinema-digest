"""Политика тем: именованные правила и цепочка поправок (digest/policy).

Тесты фиксируют не только числа (их сторожат старые тесты отбора и
регрессионные снимки), но и то, что каждое правило имеет стабильный id и
что итоговая тема собирается из видимой цепочки RuleHit.
"""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from digest import policy, ranking, weekly  # noqa: E402
from digest.policy import (  # noqa: E402
    BASE_RULES,
    CAP_RULES,
    MAJOR_THEME,
    MINOR_THEME,
    NEUTRAL_THEME,
    RULE_IDS,
    TRAILER_DIRECTOR_THEME,
    TRAILER_THEME,
    WEEKLY_CRITICS_THEME,
    WEEKLY_RULES,
    base_rating,
    rate_story,
    week_rating,
)

# Тексты подобраны так, чтобы сработало ровно одно базовое правило.
BASE_CASES = (
    ("theme.opinion.lead", MINOR_THEME,
     "Фрэнсис Лоуренс обвинил Джеймса Ганна в постоянных заморозках сериала."),
    ("theme.opinion.eval", MINOR_THEME,
     "Энн Хэтэуэй оценила подход режиссёра к съёмкам фильма."),
    ("theme.opinion.interview", MINOR_THEME,
     "Братья Руссо прибыли с новой тактикой защиты «Доктора Дума». "
     "Несколько дней назад в интервью они сообщили, что фильм был дерзким."),
    ("theme.trivia", MINOR_THEME,
     "Фильм получил возрастной рейтинг PG-13 без единой сцены насилия."),
    ("theme.major.forecast", MINOR_THEME,
     "Сиквел может не окупиться в прокате."),
    ("theme.major.denial", NEUTRAL_THEME,
     "Студия отрицает, что сериал отменён."),
    ("theme.major", MAJOR_THEME,
     "Netflix отменил сериал «Ястреб» после первого сезона."),
    ("theme.iconic_role", TRAILER_THEME,
     "Роберт Паттинсон официально утвержден на роль Джеймса Бонда."),
    ("theme.trailer.stills", MINOR_THEME,
     "Смотрим кадры из первого трейлера «Дюны 3»."),
    ("theme.trailer.director", TRAILER_DIRECTOR_THEME,
     "Вышел трейлер «Дюны 3» Дени Вильнёва."),
    ("theme.trailer.director.repeat", TRAILER_THEME,
     "Вышел новый трейлер «Дюны 3» Дени Вильнёва."),
    ("theme.trailer.animation", NEUTRAL_THEME,
     "Трейлер мультфильма «Три богатыря и гуси-лебеди»."),
    ("theme.trailer.repeat", MINOR_THEME,
     "Вышел второй тизер «Оружейного барона 2»."),
    ("theme.trailer", TRAILER_THEME,
     "Вышел трейлер «Оверлорд» с новыми сценами."),
    ("theme.minor", MINOR_THEME,
     "Аарон Тейлор-Джонсон сыграет Джеймса Бонда, объявила Amazon."),
    ("theme.casting.hint", MINOR_THEME,
     "В фильме появится Кейт Бишоп. Героиню вновь сыграла Хейли Стайнфелд."),
    ("theme.reception", TRAILER_THEME,
     "Критики оценили фильм на 87% на Rotten Tomatoes."),
    ("theme.reception.critics", TRAILER_THEME,
     "«Вервульф» обернулся самым мрачным фильмом Эггерса, пишут критики. "
     "У фильма 77% на Rotten Tomatoes и 67 баллов на Metacritic."),
    ("theme.neutral", NEUTRAL_THEME,
     "Кристофер Нолан снимет новый фильм для Universal."),
)


class BaseRuleTest(unittest.TestCase):
    def test_review_site_alone_is_not_a_review(self):
        for text in (
            "«Убить Джеки» и «Тринити» вошли в топ-10 худших телешоу согласно Metacritic.",
            "На IMDb появилась страница «Дюны 3».",
            "Rotten Tomatoes опубликовал календарь премьер 2027 года.",
            "Критики приехали на фестиваль. Программу разместили на IMDb.",
            "По данным IMDb, бюджет фильма вырос на 25%.",
            "По данным IMDb, бюджет фильма составил 1,5 млн долларов.",
            "10 самых популярных фильмов 2026 года на портале IMDb: 1. «Маяк» 2. «Дюна»",
            "Посещаемость IMDb выросла на 25%.",
            "Если у «Мстителей» будет 40% на Rotten Tomatoes, зрители удивятся.",
        ):
            with self.subTest(text=text):
                self.assertEqual(base_rating(text).theme, NEUTRAL_THEME)
                self.assertEqual(week_rating(text).theme, NEUTRAL_THEME)
        self.assertEqual(week_rating("Трейлер фильма появился на IMDb.").theme, TRAILER_THEME)
        self.assertEqual(week_rating("«Дюна» собрала 100 млн долларов по данным IMDb.").theme,
                         TRAILER_THEME)

    def test_actual_scores_still_count_as_reviews(self):
        for text in (
            "«Дюна» получила 53% на Rotten Tomatoes.",
            "«Дюна» с бюджетом 100 млн получила 83% на Rotten Tomatoes.",
            "У хоррора на Rotten Tomatoes — 87% положительных оценок.",
            "«Вервульф» получил 67 баллов на Metacritic.",
            "Первые оценки «Маяка» на Metacritic.",
            "Metacritic: 74/100 у фильма «Маяк».",
            "У фильма «Маяк» на Metacritic — 74.",
            "Критики оценили фильм на 87% на Rotten Tomatoes.",
            "Четвёртая серия «Перси Джексона» получила оценку 9,1 на IMDB.",
            "На IMDb у сериала 8.4 из 10.",
            "Критики хвалят новый фильм. У него на Metacritic 75 баллов.",
        ):
            with self.subTest(text=text):
                self.assertEqual(base_rating(text).theme, TRAILER_THEME)
                self.assertEqual(week_rating(text).theme, WEEKLY_CRITICS_THEME)

    def test_second_sentence_only_clarifies_the_lead(self):
        interview = " В интервью режиссёр рассказал, что волновался."
        rating = " У фильма 77% на Rotten Tomatoes."
        for text, expected in (
            ("Вышел трейлер «Маяка»." + interview, TRAILER_THEME),
            ("Netflix закрыл сериал «Гнев»." + interview, MAJOR_THEME),
            ("«Маяк» вышел на Netflix." + interview, NEUTRAL_THEME),
            ("«Маяк» вышел на Netflix." + rating, NEUTRAL_THEME),
            ("Критики собрались в Каннах. Там показали «Маяк»." + rating, NEUTRAL_THEME),
            ("Критики приехали в Канны. Там показали «Маяк»." + rating, NEUTRAL_THEME),
            ("«Маяк» получил дату выхода (https://example.org/x)." + interview, NEUTRAL_THEME),
            ("Что говорят критики (https://example.org/x) о «Маяке»?" + rating, TRAILER_THEME),
            ("О Деппе снимут документальный сериал. Актёр даст создателям интервью.", NEUTRAL_THEME),
            ("Новый фильм Пратта не понравился критикам. Всего 31% положительных рецензий.", TRAILER_THEME),
        ):
            with self.subTest(text=text):
                self.assertEqual(base_rating(text).theme, expected)

    def test_critics_after_intro_keep_weekly_discount(self):
        text = "Что говорят критики про «Доктора Дума»? Вышли первые рецензии критиков."
        self.assertEqual(week_rating(text).theme, WEEKLY_CRITICS_THEME)

    def test_active_closure_needs_a_project(self):
        for text in ("Amazon закрыли сериал «Цитадель».", "Hulu закрыл сериал «Тысяча ударов».",
                     "«Шугара» с Колином Фарреллом закрыли после второго сезона."):
            with self.subTest(text=text):
                self.assertEqual(base_rating(text).theme, MAJOR_THEME)
        for text in ("Фильмом «Шугар» закрыли фестиваль.", "Сериал не закрыли после сезона.",
                     "Netflix не закрыл сериал «Гнев».", "Актёр закрыл дверь в финале сериала."):
            with self.subTest(text=text):
                self.assertNotEqual(base_rating(text).theme, MAJOR_THEME)

    def test_every_base_rule_has_a_case(self):
        self.assertEqual({rule for rule, _, _ in BASE_CASES}, set(BASE_RULES))

    def test_base_cases_return_their_rule_and_theme(self):
        for rule, theme, text in BASE_CASES:
            with self.subTest(rule=rule, text=text):
                verdict = base_rating(text)
                self.assertEqual(verdict.rules, (rule,))
                self.assertEqual(verdict.theme, theme)
                hit = verdict.hits[0]
                self.assertIsNone(hit.before)
                self.assertEqual(hit.after, theme)
                self.assertIn(rule, RULE_IDS)

    def test_registry_is_complete(self):
        self.assertEqual(set(RULE_IDS), set(BASE_RULES) | set(CAP_RULES) | set(WEEKLY_RULES))

    def test_significance_factor_is_base_theme(self):
        for _, theme, text in BASE_CASES:
            with self.subTest(text=text):
                self.assertEqual(policy.significance_factor(text), theme)
                self.assertEqual(ranking.significance_factor(text), theme)


class CapTest(unittest.TestCase):
    def test_russian_cap(self):
        verdict = rate_story("Российский сериал отменён после скандала.")
        self.assertEqual(verdict.theme, NEUTRAL_THEME)
        self.assertEqual(verdict.rules, ("theme.major", "cap.russian"))
        hit = verdict.hits[-1]
        self.assertEqual((hit.before, hit.after), (MAJOR_THEME, NEUTRAL_THEME))

    def test_rumor_cap_without_second_voice(self):
        text = "Инсайдеры говорят, что студия отменила сериал."
        verdict = rate_story(text, sources=["a"])
        self.assertEqual(verdict.rules, ("theme.major", "cap.rumor"))
        self.assertEqual(verdict.theme, round(MAJOR_THEME * policy.RUMOR_THEME, 3))

    def test_rumor_confirmed_by_two_voices_is_not_capped(self):
        text = "Инсайдеры говорят, что студия отменила сериал."
        posts = [{"channel": "a", "relative": 1.0}, {"channel": "b", "relative": 0.5}]
        verdict = rate_story(text, sources=["a", "b"], posts=posts)
        self.assertEqual(verdict.theme, MAJOR_THEME)
        self.assertNotIn("cap.rumor", verdict.rules)

    def test_two_reprints_are_one_voice(self):
        text = "Инсайдеры говорят, что студия отменила сериал."
        posts = [{"channel": "film.ru", "relative": 1.0}, {"channel": "kg-portal.ru", "relative": 1.0}]
        verdict = rate_story(text, sources=["film.ru", "kg-portal.ru"], posts=posts)
        self.assertIn("cap.rumor", verdict.rules)

    def test_reprint_cap(self):
        text = "Критики оценили фильм на 87% на Rotten Tomatoes."
        verdict = rate_story(text, sources=["film.ru"])
        self.assertEqual(verdict.rules, ("theme.reception", "cap.reprint"))
        self.assertEqual(verdict.theme, NEUTRAL_THEME)

    def test_reprint_cap_does_not_touch_original_source(self):
        text = "Критики оценили фильм на 87% на Rotten Tomatoes."
        verdict = rate_story(text, sources=["film.ru", "deadline.com"])
        self.assertEqual(verdict.theme, TRAILER_THEME)
        self.assertNotIn("cap.reprint", verdict.rules)

    def test_reprint_does_not_touch_trailer(self):
        verdict = rate_story("Вышел трейлер «Оверлорд» с новыми сценами.", sources=["film.ru"])
        self.assertEqual(verdict.rules, ("theme.trailer",))

    def test_box_office_daily_cap(self):
        verdict = rate_story("Фильм «Скрудж» собрал 42 млн в мировом прокате.")
        self.assertEqual(verdict.rules, ("theme.reception", "cap.box_office_daily"))
        self.assertEqual(verdict.theme, policy.BOX_OFFICE_DAILY_THEME)

    def test_audience_does_not_spend_box_office_slot(self):
        text = "«Гарри Поттер» на HBO собрал безумные 46,8 млн зрителей за первые три дня."
        verdict = rate_story(text)
        self.assertEqual(verdict.rules, ("theme.reception",))
        self.assertEqual(verdict.theme, 1.4)
        for item in (
            text,
            "Трейлер нового «Соника» собрал 161 млн просмотров за 24 часа.",
            "Сериал «Порт 2» за 3 дня собрал 2,5 миллиона зрителей.",
            "Больше 350 тысяч просмотров собрал тизер «Леса».",
            "В мировом прокате фильм собрал 3 млн зрителей.",
        ):
            with self.subTest(item=item):
                self.assertFalse(policy.is_box_office_news(item))
                self.assertNotIn("cap.box_office_daily", rate_story(item).rules)

    def test_audience_does_not_mask_real_revenue(self):
        for text in (
            "Фильм собрал 42 млн в прокате благодаря зрителям.",
            "Фильм собрал 2 млн зрителей и 90 млн долларов.",
            "Фильм собрал 2 млн зрителей и 90 млн в прокате.",
            "Фильм собрал 2 млн зрителей и заработал 90 млн.",
            "Кассовые сборы выросли после 30 млн просмотров трейлера.",
        ):
            with self.subTest(text=text):
                self.assertTrue(policy.is_box_office_news(text))

    def test_second_trailer_in_cluster_posts_caps_theme(self):
        text = "Вышел трейлер «Оружейного барона 2»."
        posts = [
            {"text": text},
            {"text": "Вышел второй тизер «Оружейного барона 2»."},
        ]
        verdict = rate_story(text, posts=posts)
        self.assertEqual(verdict.rules, ("theme.trailer", "cap.repeat_trailer"))
        self.assertEqual(verdict.theme, MINOR_THEME)

    def test_first_trailer_in_cluster_posts_stays_trailer(self):
        text = "Вышел трейлер «Оружейного барона 2»."
        verdict = rate_story(text, posts=[{"text": text}])
        self.assertEqual(verdict.rules, ("theme.trailer",))

    def test_chain_keeps_order_and_links(self):
        # Слух о российском сериале: мажор → российский потолок → слух ×0.7.
        text = "Инсайдеры говорят, что российский сериал отменили после скандала."
        verdict = rate_story(text, sources=["a"])
        self.assertEqual(verdict.rules, ("theme.major", "cap.russian", "cap.rumor"))
        self.assertEqual(verdict.theme, round(NEUTRAL_THEME * policy.RUMOR_THEME, 3))
        hits = verdict.hits
        self.assertEqual(hits[0].after, hits[1].before)
        self.assertEqual(hits[1].after, hits[2].before)
        self.assertEqual(hits[2].after, verdict.theme)

    def test_verdict_has_no_duplicate_rules(self):
        for _, _, text in BASE_CASES:
            verdict = rate_story(text, sources=["film.ru"])
            self.assertEqual(len(verdict.rules), len(set(verdict.rules)))


class WeeklyRuleTest(unittest.TestCase):
    def test_critics_in_weekly_weigh_less(self):
        text = "Критики оценили фильм на 87% на Rotten Tomatoes."
        verdict = week_rating(text)
        self.assertEqual(verdict.rules, ("theme.reception", "weekly.critics"))
        self.assertEqual(verdict.theme, WEEKLY_CRITICS_THEME)
        self.assertEqual(weekly.week_theme(text), WEEKLY_CRITICS_THEME)

    def test_box_office_is_fact_in_weekly(self):
        text = "Фильм «Скрудж» собрал 42 млн в мировом прокате."
        verdict = week_rating(text)
        self.assertEqual(verdict.rules, ("theme.reception",))
        self.assertEqual(verdict.theme, TRAILER_THEME)
        self.assertEqual(weekly.week_theme(text), TRAILER_THEME)

    def test_weekly_does_not_apply_daily_caps(self):
        # Российский контент и повторный ролик — дневные поправки; недельная
        # тема исторически считает только базу и рецензии.
        text = "Российский сериал отменён после скандала."
        verdict = week_rating(text)
        self.assertEqual(verdict.rules, ("theme.major",))
        self.assertEqual(verdict.theme, MAJOR_THEME)

    def test_weekly_rules_are_registered(self):
        verdict = week_rating("Критики оценили фильм на 87% на Rotten Tomatoes.")
        self.assertTrue(set(verdict.rules) <= set(RULE_IDS))
        self.assertIn("weekly.critics", WEEKLY_RULES)


class WeightTest(unittest.TestCase):
    def test_cluster_weight_trusts_computed_theme(self):
        # Тема уже с учётом всех потолков — вес только умножает и не
        # пересчитывает российский потолок заново.
        cluster = {
            "text": "Российский сериал собрал 100 млн долларов.",
            "score": 2.0,
            "theme": NEUTRAL_THEME,
        }
        self.assertEqual(ranking.cluster_weight(cluster), 2.0 * NEUTRAL_THEME)

    def test_cluster_weight_fallback_for_old_cluster(self):
        cluster = {"text": "Netflix отменил сериал «Ястреб».", "score": 2.0}
        self.assertAlmostEqual(ranking.cluster_weight(cluster), 2.0 * MAJOR_THEME)

    def test_old_names_are_reexported(self):
        self.assertIs(ranking.significance_factor, policy.significance_factor)
        self.assertIs(ranking.theme_for_cluster, policy.theme_for_cluster)
        self.assertIs(ranking.reprint_theme_cap, policy.reprint_theme_cap)
        self.assertIs(ranking.is_trailer_lead, policy.is_trailer_lead)
        self.assertIs(ranking.confirmation_score, policy.confirmation_score)


if __name__ == "__main__":
    unittest.main()
