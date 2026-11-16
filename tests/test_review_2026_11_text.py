"""Регрессия по ревью 2026.11: текст, ссылки, короткие названия, длина.

Запуск из корня репозитория:
    py -3 -m unittest discover -s tests
Сеть и ключи не нужны.
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import main as m  # noqa: E402
from digest import compose as compose_mod  # noqa: E402


class UnitAbbreviationTest(unittest.TestCase):
    """Пункт 1: точка после «млн/млрд/тыс/руб/долл» в конце предложения."""

    TEXT = "Сборы «Фильма» составили $30 млн. Актёр рассказал о продолжении."

    def test_lead_sentence_stops_after_unit(self):
        self.assertEqual(m.lead_sentence(self.TEXT), "Сборы «Фильма» составили $30 млн.")

    def test_cash_theme_is_reception_not_opinion(self):
        self.assertEqual(m.significance_factor(self.TEXT), m.TRAILER_THEME)

    def test_three_sentences_with_unit_rejected(self):
        source = "Сборы фильма составили $30 млн. Студия довольна."
        line, problems = m.check_news_sentence(
            "Сборы фильма составили $30 млн. Это первый успех студии. "
            "Продолжение уже обсуждают.",
            source,
        )
        self.assertIsNone(line)
        self.assertTrue(any("предложений 3" in problem for problem in problems), problems)


class UrlPunctuationInLeadTest(unittest.TestCase):
    """Точка после ссылки не переносит во второе предложение чужой факт."""

    TEXT = (
        "Два боевика ударили примерно по одной высоте на старте проката "
        "(https://t.me/greengrassreal/44738). «Призрачный солдат» собрал 5.2 млн."
    )

    def test_lead_sentence_ends_after_link(self):
        lead = m.lead_sentence(self.TEXT)
        self.assertIn("старте проката", lead)
        self.assertNotIn("Призрачный", lead)

    def test_theme_uses_only_first_sentence(self):
        self.assertEqual(m.significance_factor(self.TEXT), m.NEUTRAL_THEME)


class BadUrlTest(unittest.TestCase):
    """Пункт 5: битый URL не роняет кластеризацию."""

    def post(self, text, channel):
        return {"text": text, "channel": channel, "relative": 1.0, "adjusted": 1.0,
                "views": 1000, "age_hours": 5.0}

    def test_invalid_url_gives_empty_key(self):
        self.assertEqual(m.canonical_url("https://[bad/x"), "")

    def test_cluster_stories_survives_bad_url(self):
        posts = [
            self.post("Вышел трейлер «Фильма» (https://[bad/x).", "a"),
            self.post("Студия отменила сиквел «Другого фильма».", "b"),
        ]
        clusters = m.cluster_stories(posts)
        self.assertEqual(len(clusters), 2)


class QueryParamsTest(unittest.TestCase):
    """Пункт 6: query опознаёт статью, трекинг — нет."""

    def post(self, text, channel):
        return {"text": text, "channel": channel, "relative": 1.0, "adjusted": 1.0,
                "views": 1000, "age_hours": 5.0}

    def test_different_ids_are_different_articles(self):
        self.assertNotEqual(
            m.canonical_url("https://site.example/news?id=1"),
            m.canonical_url("https://site.example/news?id=2"),
        )

    def test_utm_stripped_from_key(self):
        self.assertEqual(
            m.canonical_url("https://site.example/news?id=1&utm_source=tg&utm_medium=post"),
            m.canonical_url("https://site.example/news?id=1"),
        )
        self.assertEqual(m.canonical_url("https://site.example/news?utm_source=tg"),
                         "site.example/news")
        for tracking in ("fbclid=1", "gclid=2", "yclid=3"):
            self.assertEqual(
                m.canonical_url(f"https://site.example/news?{tracking}"),
                "site.example/news",
            )

    def test_youtube_still_collapsed(self):
        self.assertEqual(m.canonical_url("https://youtu.be/x"), "youtube:x")
        self.assertEqual(m.canonical_url("https://www.youtube.com/watch?v=x&t=10"), "youtube:x")

    def test_cluster_stories_keeps_query_distinct(self):
        posts = [
            self.post("Вышел трейлер «Первого фильма» (https://site.example/news?id=1).", "a"),
            self.post("Студия показала постер «Второй картины» (https://site.example/news?id=2).", "b"),
        ]
        self.assertEqual(len(m.cluster_stories(posts)), 2)


class UrlBracketsTest(unittest.TestCase):
    """Пункт 7: «)» внутри адреса — часть ссылки, а не пунктуация."""

    WIKI = "https://en.wikipedia.org/wiki/Dune_(2021_film)"

    def test_canonical_url_keeps_paired_bracket(self):
        self.assertEqual(m.canonical_url(self.WIKI), "en.wikipedia.org/wiki/Dune_(2021_film)")

    def test_story_link_keeps_paired_bracket(self):
        self.assertEqual(m.story_link(f"Подробности ({self.WIKI})"), self.WIKI)

    def test_source_link_drops_unpaired_bracket(self):
        links = compose_mod.source_news_links("Подробности: https://example.com/x)")
        self.assertEqual([url for _, url in links], ["https://example.com/x"])

    def test_plain_link_in_parentheses_unchanged(self):
        self.assertEqual(m.story_link("Тизер (https://youtu.be/x)."), "https://youtu.be/x")
        self.assertEqual(m.canonical_url("https://youtu.be/x)"), "youtube:x")


class ShortTitleTest(unittest.TestCase):
    """Пункт 9: «Тор» и «Дюны/Дюна» — одно название."""

    def test_two_letter_title_not_empty(self):
        self.assertNotEqual(m.quote_key("Тор"), "")

    def test_tor_cases_match(self):
        self.assertEqual(m.quote_key("Тора"), m.quote_key("Тор"))

    def test_dune_cases_match(self):
        keys = {m.quote_key(name) for name in ("Дюна", "Дюны", "Дюной")}
        self.assertEqual(len(keys), 1)

    def test_same_title_trailers_merged(self):
        self.assertTrue(m.same_title_trailer("Вышел тизер «Дюны».", "Вышел тизер «Дюна»."))
        self.assertTrue(m.same_title_trailer("Вышел тизер «Тора».", "Вышел тизер «Тор»."))

    def test_phrase_title_survives_stemming(self):
        self.assertEqual(m.quote_key("Эмили в Париже"), m.quote_key("Эмили в Париже"))
        self.assertTrue(m.quote_key("Эмили в Париже"))


class VisibleLengthTest(unittest.TestCase):
    """Пункт 11: Telegram считает видимый текст, а не HTML-сущности."""

    def test_ampersand_entity(self):
        self.assertEqual(m.visible_length("Fast &amp; Furious"), len("Fast & Furious"))
        self.assertEqual(m.visible_length("Fast &amp; Furious"), 14)

    def test_quote_and_apostrophe_entities(self):
        self.assertEqual(m.visible_length("Dune &quot;Part Two&quot;"), len('Dune "Part Two"'))
        self.assertEqual(m.visible_length("Dune&#x27;s"), len("Dune's"))

    def test_tags_and_emoji_still_counted(self):
        self.assertEqual(m.visible_length("<b>кино</b>"), 4)
        self.assertEqual(m.visible_length("🎬"), 2)


if __name__ == "__main__":
    unittest.main()
