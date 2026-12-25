"""Снимок 51270255576: разные рецензии, один трейлер и развитие истории."""

import itertools
import unittest

from digest.clusters import cluster_stories, same_title_trailer, select_top_clusters
from digest.text import duplicate_reason, repeat_reason


def post(text, channel):
    return dict(text=text, channel=channel, relative=1.0, views=1000, age_hours=2)


class ReviewTests(unittest.TestCase):
    def test_review_platform_is_not_a_story(self):
        old = ("Оценка критиков «Мстителей» на Rotten Tomatoes опустилась до 39% "
               "при зрительском балле 6,9 на IMDB.")
        new = ("Рейтинг «Джуманджи: Великий побег» самый низкий в серии: "
               "у фильма 51% на Rotten Tomatoes и 41 балл на Metacritic.")
        self.assertIsNone(repeat_reason(new, [old]))
        self.assertIsNone(duplicate_reason(old, [new]))
        self.assertEqual(len(cluster_stories([post(old, "a"), post(new, "b")])), 2)

    def test_identical_template_different_titles_and_parts(self):
        first = "Фильм «Дюна 2» получил 80% на Rotten Tomatoes и 70 баллов на Metacritic."
        for title in ('"Дюна 3"', "«Джуманджи»"):
            second = first.replace("«Дюна 2»", title)
            with self.subTest(title=title):
                self.assertIsNone(duplicate_reason(first, [second]))
                self.assertIsNone(repeat_reason(second, [first]))
                self.assertEqual(len(cluster_stories([post(first, "a"), post(second, "b")])), 2)

    def test_same_review_still_repeats(self):
        first = "«Дюна» получила 90% на Rotten Tomatoes."
        second = "У «Дюны» на Rotten Tomatoes 90% положительных рецензий."
        self.assertIsNotNone(repeat_reason(second, [first]))
        self.assertEqual(len(cluster_stories([post(first, "a"), post(second, "b")])), 1)

    def test_shared_title_alone_cannot_confirm_a_review(self):
        review = "Рейтинг «Джуманджи: Великий побег» самый низкий в серии: у фильма 51% на Rotten Tomatoes."
        release = '"Джуманджи: Великий побег" не выйдет в один день с "Мстителями" и "Дюной".'
        self.assertIsNone(duplicate_reason(review, [release]))
        self.assertEqual(len(cluster_stories([post(review, "a"), post(release, "b")])), 2)


class TrailerTests(unittest.TestCase):
    def test_one_trailer_in_three_sources_in_any_order(self):
        posts = [
            post("Первый трейлер адаптации The Legend of Zelda. Режиссером поработал Уэсс Болл.", "tg"),
            post('Вышел первый трейлер (https://www.kinonews.ru/news_144805/) '
                 'игрового фильма "Легенда о Зельде".', "kinonews.ru"),
            post("Легенда о Зельде получила первый трейлер "
                 "(https://www.film.ru/news/legenda-o-zelde-poluchila-pervyy-treyler).", "film.ru"),
        ]
        for order in itertools.permutations(posts):
            with self.subTest(first=order[0]["channel"]):
                clusters = cluster_stories(list(order))
                self.assertEqual(len(clusters), 1)
                self.assertCountEqual(clusters[0]["sources"], ["tg", "kinonews.ru", "film.ru"])
                self.assertIn("https://", clusters[0]["text"])
                self.assertEqual(select_top_clusters(clusters, 3), clusters)

    def test_only_matching_trailers(self):
        self.assertTrue(same_title_trailer('Вышел тизер "Эмили в Париже".', "Трейлер «Эмили в Париже»."))
        self.assertFalse(same_title_trailer("Трейлер «Дюны 2».", "Трейлер «Дюны 3»."))
        for other in (
            "Уэсс Болл снимет фильм «Легенда о Зельде».",
            "Трейлер фильма «Легенда о Зельде 2».",
            "Первый трейлер The Legend of Zelda: Echoes of Wisdom.",
            "Трейлер «Другой картины». У режиссёра в планах The Legend of Zelda.",
        ):
            with self.subTest(other=other):
                self.assertFalse(same_title_trailer("Вышел трейлер The Legend of Zelda.", other))

    def test_title_alone_does_not_turn_views_or_announcement_into_release(self):
        self.assertFalse(same_title_trailer(
            "Финальный трейлер фильма «Мстители: Доктор Дум» собрал 563 млн просмотров за первые 24 часа.",
            '"Ко мне, команда Икс": русский трейлер фильма "Мстители: Доктор Дум".',
        ))
        self.assertFalse(same_title_trailer(
            "Ждем трейлер «Доктора Дума» в 17:00!", "Финальный трейлер Доктора Дума.",
        ))

    def test_sequels_do_not_merge_through_word_overlap(self):
        a = "Студия Sony показала первый трейлер фильма «Дюна 2»."
        b = a.replace("Дюна 2", "Дюна 3")
        self.assertEqual(len(cluster_stories([post(a, "a"), post(b, "b")])), 2)
        self.assertIsNone(repeat_reason(a, [b]))

    def test_reference_in_trailer_lead_is_not_the_title(self):
        self.assertFalse(same_title_trailer(
            'Это было в "Мстителях": тизер мультфильма "Симпсоны в кино".',
            "Речь Тора из «Мстителей» звучала в нескольких трейлерах.",
        ))
        self.assertFalse(same_title_trailer(
            'Трейлер "Полдня" от автора "Собирателя душ".',
            'Тизер "Молодёжи" от автора "Собирателя душ".',
        ))

    def test_split_subtitle_keeps_youtube_link(self):
        posts = [
            post("Финальный трейлер (https://youtu.be/abc) пятых «Мстителей». "
                 "«Доктор Дум» выйдет в декабре.", "a"),
            post("Финальный трейлер фильма «Мстители: Доктор Дум».", "b"),
            post('Для финального трейлера "Мстителей: Доктор Дум" собрали всех.', "c"),
        ]
        clusters = cluster_stories(posts)
        self.assertEqual(len(clusters), 1)
        self.assertIn("https://youtu.be/abc", clusters[0]["text"])

    def test_sequel_with_number_in_words_or_without_quotes(self):
        self.assertTrue(same_title_trailer("Трейлер третьей части «Чебурашки».", 'Тизер "Чебурашки 3".'))
        self.assertTrue(same_title_trailer("Трейлер Как приручить дракона 2.", "Трейлер «Как приручить дракона 2»."))


class ConfirmationTests(unittest.TestCase):
    def test_one_shared_person_does_not_hide_confirmation(self):
        event = "Генри Кавилл сыграет главную роль в новом фильме о Бонде."
        rumor = "По слухам, " + event
        confirmed = "Официально: " + event
        self.assertIsNone(repeat_reason(confirmed, [rumor]))
        self.assertIsNotNone(repeat_reason(confirmed, [rumor, confirmed]))
        self.assertIsNotNone(repeat_reason(rumor, [rumor]))
        url = " https://variety.com/2026/film/news/bond-123/"
        self.assertIn("та же ссылка", repeat_reason(confirmed + url, [rumor + url]))
