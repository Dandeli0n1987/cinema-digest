"""Регрессии пересказа и повторов в выпусках 26–27 декабря."""
import re
import unittest

from digest.clusters import cluster_stories, same_title_trailer
from digest.compose.links import ensure_news_link
from digest.compose.render import fallback_line
from digest.compose.texts import shorten_news_text
from digest.compose.validate import check_news_sentence, parse_llm_news_lenient
from digest.text import attach_link, repeat_reason


FIRST = ("Первый трейлер (https://www.youtube.com/watch?v=first) «Освальда» — "
         "мини-сериала Джона Фавро о персонаже Уолта Диснея. Премьера 17 февраля.")
NEXT_DAY = ("Трейлер (https://www.film.ru/news/treyler-osvalda-disney) Освальда Disney+. "
            "В Сети стал доступен трейлер трехсерийного проекта «Освальд» стрим-сервиса Disney+.")
RECORD = ('Трейлер потенциального хита "Только не призраки" от режиссёра "Обсессии" '
          'поставил рекорд по просмотрам.')
RSS = (RECORD + ' На этой неделе, 23 декабря, прокатная компания Focus Features представила '
       'первый трейлер комедийного ужастика "Только не призраки". Фильм снял Карри Баркер, '
       'режиссёр кассового хита "Обсессия", и к его новому проекту уже приковано огромное внимание. '
       'На следующий день после выхода трейлера Focus Features объявила, '
       'что за первые сутки ролик набрал 45 миллионов')
URL = "https://deadline.com/2026/film/example"


class TrailerHistoryTest(unittest.TestCase):
    def test_rss_repeat_with_new_link_and_platform(self):
        public = ("Disney+ показал первый трейлер (https://youtu.be/first) "
                  "мини-сериала «Освальд» о персонаже Уолта Диснея.")
        for yesterday in (public, FIRST):
            with self.subTest(yesterday=yesterday):
                self.assertIsNotNone(repeat_reason(NEXT_DAY, [yesterday]))
        self.assertTrue(same_title_trailer(FIRST, NEXT_DAY))

    def test_part_or_new_event_is_not_a_repeat(self):
        old = "Вышел первый трейлер сериала «Темная сторона Луны»."
        for new in (
            "Вышел второй трейлер сериала «Темная сторона Луны».",
            "Вышел первый трейлер второго сезона сериала «Темная сторона Луны».",
            "Первый трейлер сериала «Темная сторона Луны» поставил рекорд по просмотрам.",
            "Первый трейлер сериала «Темная сторона Луны» набрал 45 млн просмотров.",
            "Вышел первый трейлер сериала «Темная сторона Луны 2».",
        ):
            with self.subTest(new=new):
                self.assertIsNone(repeat_reason(new, [old]))
        self.assertIsNone(repeat_reason("Вышел трейлер «Освальда».", ["Завтра выйдет трейлер «Освальда»."]))
        self.assertIsNone(repeat_reason("Вышел трейлер «Освальда».", ["Вышел тизер «Освальда»."]))
        self.assertIsNotNone(repeat_reason(old, [old]))
        self.assertIsNotNone(repeat_reason(RECORD, [RECORD]))

    def test_record_does_not_merge_with_release(self):
        release = "Первый трейлер «Только не призраки»."
        self.assertFalse(same_title_trailer(RECORD, release))
        self.assertIsNone(repeat_reason(RECORD, [release]))

    def test_conflicting_view_counts_do_not_confirm_each_other(self):
        text = "Первый трейлер фильма «Что угодно, кроме призраков» собрал 50 млн просмотров за сутки."
        other = "Трейлер «Всё, кроме призраков» набрал 45 млн просмотров за первые сутки."
        posts = [{"text": t, "channel": ch, "relative": 1.0, "age_hours": 2, "views": 1}
                 for t, ch in [(text, "a"), (other, "b")]]
        self.assertEqual(len(cluster_stories(posts)), 2)

    def test_same_statistics_in_another_translation(self):
        published = "Трейлер «Всё, кроме призраков» набрал 45 млн просмотров за первые сутки."
        self.assertIsNotNone(repeat_reason(shorten_news_text(RSS), [published]))

    def test_same_count_with_an_omitted_period_is_compatible(self):
        a = "Трейлер «Соника» собрал 161 млн просмотров за 24 часа."
        b = "Трейлер «Соника» собрал 161 млн просмотров."
        self.assertTrue(same_title_trailer(a, b))
        self.assertIsNotNone(repeat_reason(a, [b]))

    def test_inflected_trailer_and_season(self):
        self.assertTrue(same_title_trailer(
            "Трейлер финального сезона сериала «Мэр Кингстауна».",
            "Первый трейлер пятого сезона «Мэра Кингстауна», на котором сериал завершится.",
        ))
        self.assertIsNotNone(repeat_reason(
            "Дата выхода в финальном трейлере второго сезона «Маяка».",
            ["Финальный трейлер 2 сезона «Маяка»."],
        ))


class TrailerFactTest(unittest.TestCase):
    def test_long_rss_preserves_late_number_and_period_in_summary_and_fallback(self):
        source = attach_link(shorten_news_text(RSS, 320), URL)
        self.assertIn("45", source)
        self.assertIn("сутки", source)
        line = fallback_line(source, 120)
        visible = re.sub("<[^>]+>", "", line)
        self.assertIn("Только не призраки", visible)
        self.assertIn("рекорд", visible.lower())
        self.assertIn("45 млн просмотров", visible)
        self.assertIn("сутки", visible)
        self.assertLessEqual(len(visible), 120)
        self.assertEqual(line.count(URL), 1)

    def test_validator_rejects_lost_record_even_without_a_number(self):
        weak = "Компания Focus Features представила трейлер ужастика «Только не призраки»."
        self.assertIsNone(check_news_sentence(weak, RECORD)[0])
        self.assertIsNotNone(check_news_sentence(weak, "Вышел трейлер «Только не призраки».")[0])
        source = shorten_news_text(RSS)
        for raw in (
            weak,
            "Трейлер «Только не призраки» установил рекорд просмотров.",
            "Трейлер «Только не призраки» набрал 45 млн просмотров за сутки.",
            "Трейлер «Только не призраки» набрал рекордные 45 млрд просмотров за сутки.",
            "Трейлер «Только не призраки» набрал рекордные 45 млн просмотров за неделю.",
        ):
            with self.subTest(raw=raw):
                self.assertIsNone(check_news_sentence(raw, source)[0])
        good = "Трейлер «Только не призраки» набрал рекордные 45 млн просмотров за первые сутки."
        self.assertEqual(check_news_sentence(good, source), (good, []))

    def test_normal_release_and_box_office_are_unchanged(self):
        text = "Вышел трейлер «Маяка». Предыдущий фильм собрал рекордные 45 млн долларов."
        self.assertEqual(shorten_news_text(text), text)
        self.assertEqual(shorten_news_text(text, 30), "Вышел трейлер «Маяка».")

    def test_record_also_survives_short_rss_and_full_fallback_budget(self):
        source = attach_link(RECORD + " Ролик уже вышел. За сутки ролик набрал 45 млн просмотров.", URL)
        for budget in (120, 160, 220):
            with self.subTest(budget=budget):
                line = fallback_line(source, budget)
                self.assertIn("45 млн просмотров", line)
                self.assertIn("рекорд", line)
                self.assertEqual(line.count(URL), 1)

    def test_link_caption_counts_but_numbers_in_url_do_not(self):
        source = "Трейлер (https://example.com/2026/film-4) собрал 161 млн просмотров за 24 часа."
        good = 'Трейлер набрал <a href="https://example.com/2026/film-4">161 млн просмотров</a> за сутки.'
        self.assertEqual(check_news_sentence(good, source)[1], [])
        wrong = good.replace("Трейлер набрал", "Трейлер фильма «Икс 4» набрал")
        self.assertIsNone(check_news_sentence(wrong, source)[0])

    def test_record_in_second_sentence_is_not_an_ordinary_count(self):
        source = "Трейлер «Соника» набрал 161 млн просмотров за 24 часа. Это рекорд среди экранизаций игр."
        weak = "Трейлер «Соника» набрал 161 млн просмотров за сутки."
        self.assertIsNone(check_news_sentence(weak, source)[0])


class AnchorTest(unittest.TestCase):
    def test_source_query_escaped_once_and_parentheses_balanced(self):
        source = "Вышел трейлер (https://variety.com/x?a=1&b=2) фильма «Маяк»."
        raw = '1. Вышел трейлер «Маяка» (<a href="https://variety.com/x?a=1&amp;b=2">ссылка</a>).'
        lines, errors = parse_llm_news_lenient(raw, [source], [140])
        self.assertFalse(errors)
        self.assertEqual(lines, ['Вышел <a href="https://variety.com/x?a=1&amp;b=2">трейлер</a> «Маяка».'])
        text = f'Новость о «Маяке» (подробности <a href="{URL}">здесь</a>).'
        line = ensure_news_link(text, f"Новость о «Маяке» ({URL}).")
        self.assertEqual(line.count("("), line.count(")"))

    def test_link_placeholder_moves_to_title(self):
        source = f"Первые эпизоды «Гарри Поттера» ({URL}) собрали 2,7 млн зрителей."
        for placeholder in (f'(<a href="{URL}">ссылка</a>)', f'([Ссылка]({URL}))', "(ссылка)"):
            raw = f"1. Первые эпизоды «Гарри Поттера» {placeholder} привлекли 2,7 млн зрителей."
            lines, errors = parse_llm_news_lenient(raw, [source], [160])
            self.assertFalse(errors)
            self.assertEqual(lines, [
                f'Первые эпизоды <a href="{URL}">«Гарри Поттера»</a> привлекли 2,7 млн зрителей.'
            ])

    def test_placeholder_keeps_target_and_escaping(self):
        url = URL + "?a=1&b=2"
        source = f"Вышел трейлер ({url}) «Маяка»."
        raw = f'Вышел трейлер «Маяка» (<a href="{url}">ссылка</a>).'
        lines, problems = parse_llm_news_lenient("1. " + raw, [source], [160])
        self.assertEqual(problems, [])
        self.assertEqual(lines, [f'Вышел <a href="{URL}?a=1&amp;b=2">трейлер</a> «Маяка».'])
        self.assertEqual(ensure_news_link(lines[0], source), lines[0])
