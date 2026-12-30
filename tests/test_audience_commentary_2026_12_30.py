"""Статистика HBO и сообщения о показах с комментариями Руссо, 29–30 декабря."""

import itertools
import unittest

from digest.clusters import cluster_stories, select_top_clusters, selection_profile
from digest.policy import rate_story
from digest.text import duplicate_reason, repeat_reason


DISNEY = (
    "На фоне успеха «Доктора Дума» студия Disney решила выпустить режиссерскую версию фильма. "
    "Специфическую. Эту версию можно будет организовать себе уже в ближайшее время. "
    "Студия анонсировала возможность посмотреть или пересмотреть «Доктора Дума» "
    "с комментариями режиссеров братьев Руссо."
)
MARVEL = (
    "УГАРЕЛ: Marvel Studios анонсировали театральную версию «Мстителей: Судный день» "
    "с комментариями братьев Руссо Зрители смогут использовать приложение TheaterEars, "
    "чтобы слушать комментарий во время просмотра в любом кинотеатре, синхронизировав "
    "начало фильма с аудиодорожкой. Было бы ещё, что комментировать..."
)


def post(text, channel):
    return dict(text=text, channel=channel, relative=1.0, views=1000, age_hours=2)


class AudienceSelectionTests(unittest.TestCase):
    def test_same_three_day_audience_from_another_outlet(self):
        hbo = "«Гарри Поттер» на HBO собрал безумные 46,8 млн зрителей за первые три дня."
        rss = ("Статистика нового Гарри Поттера. Первые серии новой экранизации «Гарри Поттера» "
               "официально посмотрело 46,8 млн человек. Такие цифры приводит пресс-служба HBO. "
               "Статистика учитывалась за три дня с момента релиза.")
        self.assertTrue(repeat_reason(rss, [hbo]))
        self.assertIsNone(repeat_reason(rss.replace("46,8", "54,3"), [hbo]))
        self.assertIsNone(repeat_reason(rss.replace("за три дня", "за неделю"), [hbo]))
        self.assertIsNone(repeat_reason(rss.replace("Гарри Поттера", "Ведьмака"), [hbo]))

    def test_an_audience_and_one_real_box_office_result_fit_together(self):
        texts = [
            "«Гарри Поттер» на HBO собрал 46,8 млн зрителей за первые три дня.",
            "«Дюна» собрала 100 млн долларов в IMAX.",
            "«Джуманджи» заработал 56 млн в прокате.",
        ]
        clusters = cluster_stories([post(t, str(i)) for i, t in enumerate(texts)])
        for c in clusters:
            c["theme"] = rate_story(c["text"]).theme
        self.assertFalse(selection_profile(clusters[0])["box_office"])
        picked = select_top_clusters(clusters, limit=3)
        self.assertEqual([c["text"] for c in picked], texts[:2])


class CommentaryTests(unittest.TestCase):
    def test_one_event_even_when_mentioned_at_the_end(self):
        for a, b in itertools.permutations((DISNEY, MARVEL)):
            with self.subTest(first=a[:20]):
                self.assertTrue(duplicate_reason(a, [b]))
                self.assertTrue(repeat_reason(a, [b]))
                clusters = cluster_stories([post(a, "a"), post(b, "b")])
                self.assertEqual(len(clusters), 1)
                self.assertEqual(set(clusters[0]["sources"]), {"a", "b"})
                self.assertAlmostEqual(clusters[0]["score"], 1.25)
                self.assertIn("TheaterEars", clusters[0]["text"])

    def test_audio_track_and_screening_are_the_same_event(self):
        note = "Братья Руссо записали аудиокомментарий к «Мстителям: Доктор Дум»."
        self.assertTrue(duplicate_reason(note, [MARVEL]))
        self.assertTrue(duplicate_reason(DISNEY, [note]))

    def test_related_news_is_not_confirmation(self):
        for other in (
            "Джо Руссо заявил, что не читает негативные комментарии в соцсетях по поводу «Мстителей».",
            "«Мстители: Судный день» собрали 1,54 млрд долларов.",
            "Disney выпустила трейлер «Доктора Дума».",
            "Вышло интервью о «Докторе Думе» с комментариями зрителей.",
            "Вышло интервью о «Докторе Думе» с комментариями братьев Руссо.",
            "Братья Руссо записали аудиокомментарий к «Мстителям: Финал».",
            "Режиссёры «Мстителей: Доктор Дум» нашли способ отблагодарить фанатов при повторном просмотре.",
        ):
            with self.subTest(other=other):
                self.assertIsNone(duplicate_reason(other, [DISNEY, MARVEL]))
                self.assertEqual(len(cluster_stories([post(DISNEY, "a"), post(other, "b")])), 2)

    def test_same_channel_is_still_one_vote(self):
        groups = cluster_stories([post(DISNEY, "a"), post(MARVEL, "a")])
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0]["score"], 1.0)
