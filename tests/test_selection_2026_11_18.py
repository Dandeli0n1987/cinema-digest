"""Отбор новостей 17–18.11: фильтры, дедуп, тема и голоса перепечаток.

Разбор живых запусков:
- 17.11 (run 44034520332): в пост попали мем «POV: смотришь „Мстителей“…»
  и светское фото Кэйли Спэни, а «Паттинсон официально стал Джеймсом Бондом»
  не попало вообще — посты отбросили как «не про кино» (в CINEMA_TOPIC_RE
  не было «роли») и как «повтор прошлого кинодня» (15.11 писали «претендент»).
- 18.11 (dry-run 44186481148): кастинг «снимутся в „Американской эпопее“»
  с четырьмя перепечатками шёл нейтральной темой 1.0 и обошёл трейлеры;
  рецензия film.ru получала тему трейлера 1.4.
"""

import unittest

import main as m
from digest.filters import (
    CINEMA_TOPIC_RE,
    low_value_news_reason,
    social_or_meme_reason,
)
from digest.ranking import (
    CONFIRMATION_BONUS_CAP,
    MINOR_THEME,
    NEUTRAL_THEME,
    TRAILER_THEME,
    confirmation_score,
    independent_voices,
    reprint_theme_cap,
    significance_factor,
    theme_for_cluster,
)
from digest.text import is_escalation, repeat_reason


BOND = "Роберт Паттинсон официально утвержден на роль Джеймса Бонда."
BOND_RUMOR = (
    "Роберт Паттинсон стал главным претендентом на роль Джеймса Бонда. "
    "Студия Amazon MGM рассматривает кандидатуру."
)
MEME = (
    "POV: смотришь «Мстителей: Судный день» и видишь, как в третьем акте "
    "из портала выходит Роберт Паттинсон"
)
SOCIAL = (
    "Прекрасная Кэйли Спэни на прошедшем спецпоказе второго сезона «Грызни» "
    "в Лос-Анджелесе ❤️"
)


class CinemaTopicTest(unittest.TestCase):
    """Фильтр «не про кино» не должен выбрасывать новости про роли и франшизы."""

    def test_bond_casting_is_cinema(self):
        self.assertTrue(CINEMA_TOPIC_RE.search(BOND))

    def test_role_and_banner_are_cinema(self):
        self.assertTrue(
            CINEMA_TOPIC_RE.search("В Лондоне красуется баннер с Паттинсоном в роли Бонда.")
        )

    def test_politics_still_filtered(self):
        self.assertFalse(
            CINEMA_TOPIC_RE.search("Правительство утвердило бюджет на следующий год.")
        )


class MemeAndSocialTest(unittest.TestCase):
    """Мем и светская хроника — не новость, даже если лексика кинематографическая."""

    def test_meme_is_skipped(self):
        self.assertEqual(low_value_news_reason(MEME), "мем вместо новости")

    def test_red_carpet_is_skipped(self):
        self.assertEqual(low_value_news_reason(SOCIAL), "светская хроника вместо новости")

    def test_premiere_with_event_is_news(self):
        self.assertIsNone(
            social_or_meme_reason(
                "В Лос-Анджелесе прошла мировая премьера «Клиффа Бута»: критики "
                "разнесли фильм."
            )
        )

    def test_award_at_festival_is_news(self):
        self.assertIsNone(
            social_or_meme_reason(
                "Актриса посетила Каннский фестиваль и получила приз за роль. "
                "Жюри отметило её работу."
            )
        )


class RepeatEscalationTest(unittest.TestCase):
    """Слух, который подтвердился, — новая новость, а не повтор вчерашней."""

    def test_confirmation_after_rumor_is_not_repeat(self):
        self.assertTrue(is_escalation(BOND, BOND_RUMOR))
        self.assertIsNone(repeat_reason(BOND, [BOND_RUMOR]))

    def test_confirmation_after_rumor_is_not_repeat_by_common_story(self):
        # Тот же путь, но совпадение только по общему сюжету пересказа.
        self.assertIsNone(
            repeat_reason(
                "Роберт Паттинсон официально стал новым Джеймсом Бондом. "
                "Студия Amazon MGM назвала исполнителя.",
                [BOND_RUMOR],
            )
        )

    def test_same_rumor_twice_is_repeat(self):
        self.assertIsNotNone(
            repeat_reason(
                "По слухам, Роберт Паттинсон может стать Джеймсом Бондом.",
                [BOND_RUMOR],
            )
        )

    def test_comments_about_same_event_are_repeat(self):
        self.assertIsNotNone(
            repeat_reason(
                "Джеймс Ганн прокомментировал увольнение из DC Studios.",
                ["Джеймса Ганна уволили из DC Studios."],
            )
        )


class ThemeGapsTest(unittest.TestCase):
    """Тема не должна промахиваться мимо кастинга и кадров из ролика."""

    def test_will_star_forms_are_minor(self):
        for text in (
            "Крис Пайн и Николас Кейдж снимутся в «Американской эпопее».",
            "Актриса снимется в новом фильме Нолана.",
            "Актёр снимается в двух проектах подряд.",
        ):
            self.assertEqual(significance_factor(text), MINOR_THEME, text)

    def test_director_will_shoot_is_not_minor(self):
        self.assertNotEqual(
            significance_factor("Кристофер Нолан снимет новый фильм для Universal."),
            MINOR_THEME,
        )

    def test_stills_from_trailer_are_minor(self):
        self.assertEqual(
            significance_factor("«Третий лишний» возвращается: смотрим кадры из первого трейлера"),
            MINOR_THEME,
        )

    def test_trailer_with_poster_is_still_trailer(self):
        self.assertEqual(
            significance_factor("Вышел трейлер «Дюны 3». Вместе с роликом показали постер."),
            TRAILER_THEME,
        )

    def test_reviews_are_reception(self):
        self.assertEqual(
            significance_factor("Первые отзывы на «Клиффа Бута»."),
            TRAILER_THEME,
        )


class ReprintTest(unittest.TestCase):
    """Перепечатка — один голос: и в слухе, и в теме рецензии."""

    def reprints(self, count, relative=0.8):
        names = ["intermedia.ru", "kinonews.ru", "film.ru", "kg-portal.ru"][:count]
        return [
            {"channel": name, "relative": relative, "text": "Слух (https://%s/x)." % name}
            for name in names
        ]

    def test_reprints_are_one_independent_source(self):
        self.assertEqual(independent_voices(self.reprints(4)), 1)

    def test_rumor_reprinted_by_feeds_is_still_penalized(self):
        text = "По слухам, студию покинул руководитель после скандала."
        base = significance_factor(text)
        self.assertAlmostEqual(
            theme_for_cluster(text, [p["channel"] for p in self.reprints(3)],
                              self.reprints(3)),
            round(base * 0.7, 3),
        )

    def test_bonus_is_capped(self):
        many = [
            {"channel": chr(ord("a") + index), "relative": 1.0}
            for index in range(6)
        ]
        self.assertAlmostEqual(confirmation_score(many), 1.0 + CONFIRMATION_BONUS_CAP)

    def test_reprint_review_does_not_raise_theme(self):
        text = "Рецензия на первые эпизоды сериала «Тяжелый люкс»: не плачет тот, кто не смеется"
        theme = significance_factor(text)
        self.assertEqual(theme, TRAILER_THEME)
        self.assertEqual(reprint_theme_cap(theme, text, ["film.ru"]), NEUTRAL_THEME)

    def test_reprint_trailer_keeps_theme(self):
        text = "Первый трейлер финальной «Эмили в Париже»."
        theme = significance_factor(text)
        self.assertEqual(reprint_theme_cap(theme, text, ["film.ru", "intermedia.ru"]), theme)


class IconicRoleTest(unittest.TestCase):
    """Подтверждённый кастинг ключевой франшизы — событие, а не рядовой кастинг.

    Решение автора 18.11: «конечно Бонд событие». Инвариант «трейлер важнее
    кастинга» держится: тема 1.4, как у трейлера, а не 1.6 мажора.
    """

    def test_confirmed_bond_is_an_event(self):
        for text in (
            BOND,
            "Роберт Паттинсон стал новым Джеймсом Бондом.",
            "Студия утвердила актёра на роль Бэтмена.",
        ):
            self.assertEqual(significance_factor(text), TRAILER_THEME, text)

    def test_routine_casting_stays_minor(self):
        for text in (
            "Крис Пайн и Николас Кейдж снимутся в «Американской эпопее».",
            "К касту «Дюны» присоединился актёр Джейкоб Элорди.",
            "Актриса снимется в «Дюне 3» в эпизоде.",
        ):
            self.assertEqual(significance_factor(text), MINOR_THEME, text)

    def test_official_word_alone_is_not_casting(self):
        # «Официально» рядом с хронометражем — не назначение.
        self.assertEqual(
            significance_factor("Официально: «Мстители: Судный день» будут длиться 2 часа 29 минут."),
            NEUTRAL_THEME,
        )

    def test_new_director_is_not_casting(self):
        self.assertEqual(significance_factor("Утвердили нового директора студии."), NEUTRAL_THEME)

    def test_interview_about_appointment_is_opinion(self):
        """Интервью о назначении — не назначение.

        Выпуск 13:39 (run 44287457880): «Дени Вильнёв припомнил свои эмоции
        перед назначением на пост режиссёра „Джеймса Бонда“» получил 1.4
        как подтверждённый кастинг культовой франшизы и стал первым пунктом.
        """
        for text in (
            "АНАЛИЗ ПРОДОЛЖАЕТСЯ: Дени Вильнёв припомнил свои эмоции перед "
            "назначением на пост режиссёра «Джеймса Бонда».",
            "Дени Вильнёв поделился эмоциями от работы над «Дюной».",
            "Режиссёр вспомнил, как утверждал Паттинсона на роль Бонда.",
        ):
            self.assertEqual(significance_factor(text), MINOR_THEME, text)

    def test_appointment_itself_is_still_event(self):
        for text in (
            "Дени Вильнёв назначен режиссёром «Джеймса Бонда».",
            "Студия официально утвердила Паттинсона на роль Бэтмена под режиссурой Вильнёва.",
        ):
            self.assertEqual(significance_factor(text), TRAILER_THEME, text)


class TriviaAndOpinionTest(unittest.TestCase):
    """18.11, боевой выпуск: пост заполнился справкой вместо трейлеров.

    «Доктор Дум получил PG-13» (1.58), «День инвесторов Disney пройдёт
    в мае 2027» (1.51) и «Брэд Питт объяснил отсутствие ДиКаприо» (1.51)
    обошли три трейлера с темой 1.4.
    """

    def test_rating_and_runtime_are_trivia(self):
        for text in (
            "«Мстители: Доктор Дум» получили возрастной рейтинг PG-13.",
            "Хронометраж фильма «Одиссея» — 2 часа 40 минут.",
            "Длительность сериала — восемь эпизодов.",
        ):
            self.assertEqual(significance_factor(text), MINOR_THEME, text)

    def test_corporate_calendar_is_trivia(self):
        self.assertEqual(
            significance_factor("Первый с 2020 года День инвесторов Disney пройдёт в мае 2027 года."),
            MINOR_THEME,
        )

    def test_explanation_is_opinion(self):
        for text in (
            "Брэд Питт объяснил отсутствие Леонардо ДиКаприо в сиквеле.",
            "Актриса отреагировала на слухи о третьем сезоне.",
        ):
            self.assertEqual(significance_factor(text), MINOR_THEME, text)

    def test_event_news_keeps_theme(self):
        self.assertEqual(
            significance_factor("Вышел трейлер «Останься» с Джейком Джилленхолом."),
            TRAILER_THEME,
        )
        self.assertEqual(
            significance_factor("42 млн собрал Джонни Депп на старте проката."),
            TRAILER_THEME,
        )

    def test_intentions_and_hypothetical_interview_questions_are_opinion(self):
        for text in (
            "Режиссер Дени Вильнев намерен снять 26-й фильм про Джеймса Бонда "
            "в традициях франшизы.",
            "Студия планирует снять новый фильм о Бонде.",
            "Себастиана Стэна спросили, выживет ли Баки в «Мстителях».",
        ):
            with self.subTest(text=text):
                self.assertEqual(significance_factor(text), MINOR_THEME)
        self.assertEqual(
            significance_factor(
                "Сёстры Вачовски уведомили студию о намерении воспользоваться "
                "правом вернуть права на «Матрицу»."
            ),
            NEUTRAL_THEME,
        )

    def test_world_premiere_is_social(self):
        self.assertEqual(
            social_or_meme_reason(
                "Ждём обзоры: Хантер Шефер и Мишель Йео на мировой премьере мини-сериала."
            ),
            "светская хроника вместо новости",
        )


class RussianNewsThresholdTest(unittest.TestCase):
    def cluster(self, text, score):
        return {
            "text": text,
            "score": score,
            "theme": theme_for_cluster(text, ["source"]),
            "channel": "source",
            "sources": ["source"],
            "posts": [{"text": text, "channel": "source"}],
        }

    def test_russian_series_trailer_needs_high_hype(self):
        text = (
            "Смотрим первый трейлер сериала «Каменская. Перезагрузка» с Юлией "
            "Хлыниной, который стартует на PREMIER уже 3 декабря "
            "(https://www.youtube.com/watch?v=abc)."
        )
        self.assertEqual(theme_for_cluster(text, ["source"]), NEUTRAL_THEME)
        self.assertEqual(m.select_top_clusters([self.cluster(text, 1.39)], 1, min_count=1), [])
        self.assertEqual(
            m.select_top_clusters([self.cluster(text, 1.4)], 1, min_count=1)[0]["text"],
            text,
        )

    def test_non_russian_series_trailer_keeps_regular_theme(self):
        text = "Первый тизер нового сериала создателей «Тьмы» выйдет на HBO Max."
        self.assertEqual(theme_for_cluster(text, ["source"]), TRAILER_THEME)

    def test_russian_actor_news_needs_high_hype(self):
        text = "Российский актёр получил главную роль в фильме."
        self.assertEqual(m.select_top_clusters([self.cluster(text, 1.39)], 1, min_count=1), [])
        self.assertEqual(
            m.select_top_clusters([self.cluster(text, 1.4)], 1, min_count=1)[0]["text"],
            text,
        )


class PostShapeTest(unittest.TestCase):
    """Пост 17.11: два пункта из одного канала — монолог."""

    def test_channel_quota_is_two(self):
        self.assertEqual(m.MAX_NEWS_PER_CHANNEL, 2)


if __name__ == "__main__":
    unittest.main()
