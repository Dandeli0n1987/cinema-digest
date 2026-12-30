"""Пересказ на материалах 29–30 декабря и близких контрпримерах."""

import re
import unittest

from digest.compose.render import fallback_line
from digest.compose.validate import check_news_sentence, parse_llm_news_lenient
from digest.text import visible_length


VIDEO = (
    "Герой Юры Борисова — настоящее сердце фильма «Искусственный интеллект» "
    "(https://www.kinopoisk.ru/film/8431006/). Именно так об образе ученого Ильи "
    "Суцкевера говорят и актеры, и режиссер Лука Гуаданьино в новом ролике о работе "
    "над картиной. Ждем фильм в российском прокате 21 января."
)
DEAL = (
    "Согласно Puck News, Universal выиграли аукцион среди студий и получили права на "
    "экранизацию книги «Пять декабрей», заплатив 90 млн долларов. Напомним, что "
    "фильм поставил Лука Гуаданьино, а главную роль сыграет Тимоти Шаламе."
)


class SummaryAccuracyTests(unittest.TestCase):
    def test_hero_is_not_evidence_of_lead_role(self):
        for claim in ("исполнил главную роль", "в главной роли", "сыграл главного героя"):
            with self.subTest(claim=claim):
                line = f"В новом ролике Юра Борисов {claim} в фильме «Искусственный интеллект»."
                self.assertIsNone(check_news_sentence(line, VIDEO)[0])

    def test_negative_and_title_are_not_lead_role_claims(self):
        for src in ("Петров сыграл не главную роль.", "Петров появится в фильме «Главная роль»."):
            self.assertIsNone(check_news_sentence("Петров сыграл главную роль.", src)[0])
        src = "Вышел трейлер фильма «Главная роль»."
        self.assertTrue(check_news_sentence(src, src)[0])

    def test_real_lead_role_allowed(self):
        src = "Главную роль в фильме «Остров» сыграет Иван Петров."
        self.assertTrue(check_news_sentence("Иван Петров снимется в главной роли в фильме «Остров».", src)[0])
        self.assertTrue(check_news_sentence("Вышел главный трейлер «Острова».", "Главный трейлер «Острова».")[0])
        self.assertTrue(check_news_sentence("Вышел главный ролик фильма.", "Опубликован ролик фильма.")[0])
        self.assertTrue(check_news_sentence("Изменили главного героя.", "Переработали персонажа.")[0])

    def test_visible_link_is_checked_and_url_is_not_evidence(self):
        line = 'Иван Петров сыграет <a href="https://example.com/1">главную роль</a>.'
        self.assertIsNone(check_news_sentence(line, "Иван Петров в фильме (https://example.com/1).")[0])

    def test_preserves_event_of_behind_the_scenes_video(self):
        self.assertIsNone(check_news_sentence("Фильм с Юрой Борисовым выйдет 21 января.", VIDEO)[0])
        self.assertTrue(check_news_sentence("В новом видео рассказали о герое Юры Борисова.", VIDEO)[0])
        self.assertTrue(check_news_sentence("Вышел трейлер «Леса».", "В ролике показали лес.")[0])

    def test_safe_video_fallback(self):
        line = fallback_line(VIDEO, 120)
        self.assertIn("Юры Борисова", line)
        self.assertIn("ролик", line.lower())
        self.assertIn("Искусственный интеллект", line)
        self.assertIn("сердцем", line)
        self.assertIn('href="https://www.kinopoisk.ru/film/8431006/"', line)
        self.assertNotIn("главн", line)
        self.assertLessEqual(visible_length(line), 120)
        self.assertTrue(check_news_sentence(line, VIDEO)[0])

    def test_does_not_drop_or_change_reported_source_of_deal(self):
        claim = "студия Universal заплатила 90 млн долларов за права на экранизацию книги «Пять декабрей»."
        for prefix in ("", "По данным Variety, "):
            self.assertIsNone(check_news_sentence(prefix + claim, DEAL)[0])
        self.assertTrue(check_news_sentence("По данным Puck News, " + claim, DEAL)[0])
        safe = fallback_line(DEAL, 140)
        for detail in ("Puck News", "Universal", "90 млн долларов", "Пять декабрей", "права"):
            self.assertIn(detail, safe)
        self.assertNotIn("выиграли", safe)
        self.assertLessEqual(visible_length(safe), 140)
        self.assertTrue(check_news_sentence(safe, DEAL)[0])

    def test_month_must_match_day(self):
        src = "Премьера состоится 21 января, а в России — 18 марта."
        self.assertIsNone(check_news_sentence("В России фильм выйдет 18 января.", src)[0])
        self.assertTrue(check_news_sentence("В России фильм выйдет 18 марта.", src)[0])
        self.assertTrue(check_news_sentence("Фильм выйдет в мае.", "Премьера в мае.")[0])

    def test_scale_currency_and_decimal(self):
        src = "Фильм собрал 1,54 млрд долларов."
        for wrong in ("1,54 млн долларов", "1,54 млрд рублей", "1 млрд долларов", "1,54 млрд зрителей"):
            with self.subTest(wrong=wrong):
                self.assertIsNone(check_news_sentence(f"Сборы составили {wrong}.", src)[0])
        for ok in ("$1,54 млрд", "1.54 миллиарда долларов", "1,54 млрд долларов"):
            self.assertTrue(check_news_sentence(f"Сборы составили {ok}.", src)[0])
        self.assertTrue(check_news_sentence("Тизер набрал 76 тысяч просмотров.", "У тизера 76 тыс просмотров.")[0])

    def test_rumour_must_remain_uncertain(self):
        src = "По слухам, студия снимет продолжение «Острова»."
        self.assertIsNone(check_news_sentence("Студия снимет продолжение «Острова».", src)[0])
        self.assertTrue(check_news_sentence("Возможно, студия снимет продолжение «Острова».", src)[0])
        self.assertTrue(check_news_sentence("Студия опровергла слухи.", "Студия опровергла слухи.")[0])

    def test_release_dates_without_repeated_verbs_preserve_links(self):
        for film, kind, place, when in (
            ("Голема", "трейлер", "", "11 февраля"),
            ("Волчьей ямы", "тизер", "российский ", "18 марта 2027-го"),
        ):
            src = f"Первый {kind} (https://example.com/v) «{film}». Фильм выйдет в {place}прокат {when}."
            raw = f'Вышел <a href="https://example.com/v">{kind}</a> «{film}», фильм выйдет в {place}прокат {when}.'
            line, problems = check_news_sentence(raw, src)
            self.assertFalse(problems)
            self.assertIn(f'>{kind}</a>', line)
            self.assertIn(when.split(" 2027")[0], line)
            self.assertNotIn("выйдет", line)
            if place:
                self.assertIn("российском прокате", line)
            self.assertEqual(len(re.findall(r"\.", re.sub(r"<[^>]+>", "", line))), 2)

    def test_keeps_correct_lines_when_adjacent_source_mentions_lead_role(self):
        lines, problems = parse_llm_news_lenient(
            "1. Юра Борисов исполнил главную роль в фильме «Искусственный интеллект».\n"
            "2. По данным Puck News, Universal получила права на экранизацию «Пяти декабрей» за 90 млн долларов.",
            [VIDEO, DEAL], [140, 140],
        )
        self.assertIsNone(lines[0])
        self.assertTrue(lines[1])
        self.assertTrue(problems)

    def test_date_survives_fallback_even_with_dot_in_title(self):
        src = (
            "Первый трейлер (https://example.com/t) байопика «Костомаров. Сильнее судьбы» "
            "с Кириллом Зайцевым в роли фигуриста и олимпийского чемпиона. Фильм Сарика "
            "Андреасяна о карьере Романа Костомарова, от юности до золота на Олимпиаде "
            "в Турине, выйдет в прокат 18 марта. Буду смотреть"
        )
        line = fallback_line(src, 160)
        self.assertIn("18 марта", line)
        self.assertIn("Костомаров. Сильнее судьбы", line)
        self.assertIn('href="https://example.com/t"', line)
        self.assertNotIn("главной роли", line)
        self.assertTrue(check_news_sentence(line, src, max_chars=160, max_sentences=2)[0])

    def test_compound_link_and_clear_premiere(self):
        raw = ('Okko поделился тизер-<a href="https://example.com/t">трейлером</a> второго сезона '
               'сериала «Трасса», премьера которого состоится в 2027 году.')
        src = "Тизер-трейлер (https://example.com/t) сериала «Трасса». Премьера в 2027 году."
        line, issues = check_news_sentence(raw, src)
        self.assertFalse(issues)
        self.assertIn('>тизер-трейлером</a>', line)
        self.assertIn(". Премьера — в 2027 году.", line)

    def test_link_on_first_half_of_compound(self):
        src = "Тизер (https://example.com/t) сериала «Восхитительная»."
        raw = 'START и PREMIER выпустили <a href="https://example.com/t">тизер</a>-трейлер сериала.'
        line, issues = check_news_sentence(raw, src)
        self.assertFalse(issues)
        self.assertIn('>тизер-трейлер</a>', line)
