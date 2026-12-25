"""Фильтры новостей как именованные правила (digest/policy/filters.py).

Каждое правило фильтра имеет id (`FilterHit.rule`), причину для лога и
группу статистики канала. Тесты держат полноту реестра и порядок правил:
первое сработавшее правило — причина пропуска.
"""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from digest import filters as compat_filters, policy  # noqa: E402
from digest.policy import filters as policy_filters  # noqa: E402
from digest.policy.filters import FILTER_RULES, screen_text  # noqa: E402

# Тексты подобраны так, чтобы сработало ровно одно правило фильтра.
CASES = (
    ("filter.ad",
     "Реклама: скидка на билеты в кино по промокоду KINO.",
     "реклама \\bреклама\\b", "стоп-слово"),
    ("filter.stop_word",
     "В этот день 20 лет назад вышел первый фильм трилогии.",
     "стоп-слово \\bв этот день\\b", "стоп-слово"),
    ("filter.contest",
     "Конкурс на лучший постер фильма объявлен среди читателей.",
     "стоп-слово конкурс", "стоп-слово"),
    ("filter.meme",
     "POV: смотришь «Мстителей» и видишь, как выходит Паттинсон.",
     "мем вместо новости", "стоп-слово"),
    ("filter.social",
     "Прекрасная Кэйли Спэни на прошедшем спецпоказе в Лос-Анджелесе.",
     "светская хроника вместо новости", "стоп-слово"),
    ("filter.interview_roundup",
     "Разное из интервью: актёр рассказал о съёмках фильма.",
     "«разное из интервью»: фактов 0 < 3", "стоп-слово"),
    ("filter.roundup",
     "Дайджест трейлеров за неделю: самые громкие ролики.",
     "подборка/дайджест вместо новости", "стоп-слово"),
    ("filter.enumeration",
     "Номинанты: ▫ Альфа ▫ Бета ▫ Гамма",
     "перечисление вместо новости (пунктов 3)", "стоп-слово"),
    ("filter.game",
     "GTA VI показала крупнейший старт, выручка за день 3,79 млрд долларов.",
     "игровая новость вместо кино", "не про кино"),
    ("filter.not_cinema",
     "Правительство утвердило бюджет на следующий год.",
     "не про кино", "не про кино"),
    ("filter.ranking",
     "«Убить Джеки» и «Тринити» вошли в топ-10 худших телешоу согласно Metacritic.",
     "рейтинг или итоговая подборка вместо новости", "стоп-слово"),
)


class FilterRuleTest(unittest.TestCase):
    def test_editorial_rankings_and_yearly_lists(self):
        for text in (
            "Variety назвал худшие фильмы 2026 года.",
            "Худшие за год Variety. Издание поделилось списком худших картин.",
            "Рейтинг Marvel от Variety. Издание опубликовало рейтинг 61 проекта киновселенной.",
            "«Обсессия» стала самым популярным фильмом по версии IMDb. Портал представил итоги 2026 года.",
            "«Клара и солнце» и «Скотный двор» попали в список худших фильмов.",
            "Названы лучшие актёры 2026 года.",
            "Лучшие фильмы года Sight & Sound.",
            "Самые ожидаемые фильмы и мультфильмы 2027 года.",
            "Топ‑10 сериалов по версии IMDb.",
            "Критики составили топ фильмов года.",
            "10 сериалов, которые закрыли в этом году.",
            "10 самых популярных фильмов 2026 года на портале IMDb.",
            "«Обсессия» возглавила двадцатку самых популярных фильмов года по версии IMDb.",
            "Юлия Снигирь возглавила рейтинг актрис с модельным прошлым.",
            "Стриминги тихо отменили десять популярных сериалов в 2026 году.",
            "Десятка года от Джона Уотерса.",
            "Редакция составила топ-5 фильмов, которые собрали более $100 млн в США.",
        ):
            with self.subTest(text=text):
                self.assertEqual(getattr(screen_text(text), "rule", None), "filter.ranking")

    def test_numbered_lists_with_or_without_line_breaks(self):
        for text in (
            "Выбор редакции: 1. «Альфа» (75/100) 2. Beta 3. «Гамма»",
            "Наш выбор:\n1) Альфа\n2) Бета\n3) Гамма",
        ):
            with self.subTest(text=text):
                self.assertEqual(getattr(screen_text(text), "rule", None), "filter.enumeration")

    def test_distinguish_rankings_from_single_events(self):
        for text in (
            "«Дюна» стала лучшим фильмом года на премии «Оскар».",
            "«Вервульф» получил 77% на Rotten Tomatoes и 67 баллов на Metacritic.",
            "Рейтинг «Джуманджи» самый низкий в серии: у фильма 51% на Rotten Tomatoes.",
            "«Дюна» вошла в топ-10 по сборам в США, заработав 500 млн долларов.",
            "«Дюна» вошла в топ-10 самых кассовых фильмов, собрав 1 млрд долларов.",
            "200 фильмов, сериалов и спортивных трансляций в 2026 году достигли отметки в 1 млн зрителей.",
            "«Маяк» побил рекорд и возглавил топ-10 Netflix по просмотрам.",
            "В новом фильме снимутся лучшие актёры Голливуда.",
            "Вышел трейлер фильма «Икс». Картина вошла в десятку лучших фильмов года.",
            "Netflix отменил сразу три сериала после забастовки.",
            "«Маяк» вышел в прокат. Ранее он попал в топ-10 лучших фильмов года.",
            "Вышел трейлер «Топ Ган 3».",
            "Вышел трейлер «Лучшие фильмы моей жизни».",
            "«Дюна 2» выйдет 01.02.2027. Премьеру перенесли с 03.12.2026.",
        ):
            with self.subTest(text=text):
                self.assertIsNone(screen_text(text))

    def test_december_21_and_22_noise_before_clustering(self):
        # Две ленты могут независимо пересказать одну смену статуса.
        # Проверяем оба текста до того, как они получат бонус за подтверждение.
        for rule, text in (
            ("filter.meme", "«Мстители»? «Дюна»? Нет, я смотрю на Новый год это!"),
            ("filter.stop_word", "Ушёл из жизни актёр. Ему было 86 лет."),
            ("filter.stop_word", "В возрасте 86 лет ушел из жизни актёр театра и кино."),
            ("filter.stop_word", "Ушла из жизни актриса театра и кино."),
            ("filter.stop_word", "Некролог актёра. В возрасте 86 лет скончался актёр."),
            ("filter.ad", "И еще с утра Адрия Архона от Tiffany & Co. Что-то рекламирует. "
                          "В следующем году актрису можно будет увидеть в сериале «Криминал»."),
            ("filter.social", "Аккаунты персонажей киновселенной Marvel сменили местоположение в соцсетях."),
            ("filter.social", "Большая маркетинговая кампания «Мстителей» продолжается: "
                              "после премьерного уикенда аккаунты Marvel сменили своё положение на Мир Битв."),
        ):
            with self.subTest(text=text):
                self.assertEqual(getattr(screen_text(text), "rule", None), rule)

    def test_similar_news_survive_december_filters(self):
        for text in (
            "«Мстители»? «Дюна»? Оба фильма выйдут в один день.",
            "Я смотрю первый трейлер нового фильма «Дюна».",
            "Вышел трейлер фильма «Некролог».",
            "Вышел трейлер фильма «Космос». Исполнитель главной роли ушёл из жизни год назад.",
            "Netflix начала рекламную кампанию нового сезона сериала.",
            "Аккаунт Marvel опубликовал первый трейлер «Мстителей».",
            "Аккаунты Marvel сменили статус и представили трейлер нового фильма.",
            "Тайка Вайтити снимет фильм по циклу фэнтези-романов.",
        ):
            with self.subTest(text=text):
                self.assertIsNone(screen_text(text))

    def test_every_filter_rule_has_a_case(self):
        self.assertEqual({rule for rule, _, _, _ in CASES}, set(FILTER_RULES))

    def test_cases_return_their_rule_reason_and_group(self):
        for rule, text, reason, group in CASES:
            with self.subTest(rule=rule, text=text):
                hit = screen_text(text)
                self.assertIsNotNone(hit)
                self.assertEqual((hit.rule, hit.reason, hit.group), (rule, reason, group))
                self.assertIn(hit.rule, FILTER_RULES)

    def test_normal_news_pass(self):
        for text in (
            "Вышел первый трейлер «Дюны 3» Дени Вильнёва.",
            "Netflix отменил сериал «Ястреб» после первого сезона.",
            "Критики оценили фильм на 87% на Rotten Tomatoes.",
        ):
            with self.subTest(text=text):
                self.assertIsNone(screen_text(text))

    def test_first_rule_wins_in_the_old_order(self):
        # «GTA» — игра и «не про кино» одновременно: сначала правило игры.
        self.assertEqual(screen_text("GTA VI вышла на PlayStation.").rule, "filter.game")
        # Реклама проверяется раньше стоп-слов (и раньше мусорных форматов).
        hit = screen_text("POV: реклама нового фильма по промокоду KINO.")
        self.assertEqual(hit.rule, "filter.ad")
        # Стоп-слово проверяется раньше мусорных форматов (мема).
        hit = screen_text("POV: фотосессия актёра на съёмочной площадке.")
        self.assertEqual(hit.rule, "filter.stop_word")
        # «Разное из интервью» с тремя и более фактами проходит дальше:
        # мусорным форматом не считается.
        roundup = "Разное из интервью: ▫ вышел трейлер ▫ утвердили актёра ▫ назвали дату премьеры фильма."
        self.assertNotEqual(getattr(screen_text(roundup), "rule", None), "filter.interview_roundup")

    def test_old_reason_functions_keep_their_strings(self):
        self.assertEqual(
            policy.low_value_news_reason(CASES[3][1]), "мем вместо новости"
        )
        self.assertEqual(
            policy.game_news_reason(CASES[8][1]), "игровая новость вместо кино"
        )
        self.assertEqual(
            policy.stop_word_reason(CASES[0][1]), CASES[0][2]
        )
        self.assertIsNone(policy.low_value_news_reason("Вышел трейлер «Дюны 3»."))

    def test_compat_module_reexports_policy(self):
        self.assertIs(compat_filters.stop_word_reason, policy_filters.stop_word_reason)
        self.assertIs(compat_filters.low_value_news_reason, policy_filters.low_value_news_reason)
        self.assertIs(compat_filters.game_news_reason, policy_filters.game_news_reason)
        self.assertIs(compat_filters.social_or_meme_reason, policy_filters.social_or_meme_reason)
        self.assertIs(compat_filters.CINEMA_TOPIC_RE, policy_filters.CINEMA_TOPIC_RE)
        self.assertIs(compat_filters.JUNK_PATTERNS, policy_filters.JUNK_PATTERNS)
        self.assertIs(compat_filters.screen_text, screen_text)
        self.assertIs(policy.screen_text, screen_text)


if __name__ == "__main__":
    unittest.main()
