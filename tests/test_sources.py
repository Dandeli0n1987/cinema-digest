"""Источники новостей как адаптеры (digest/sources.py + реестр в news.py)."""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from digest import constants, news  # noqa: E402
from digest.sources import Source, build_sources, channel_label, rss_label  # noqa: E402
from test_digest import make_cfg  # noqa: E402


class SourcesTest(unittest.TestCase):
    def test_channels_then_rss_in_configured_order(self):
        cfg = make_cfg(
            channel_urls=("https://t.me/s/first", "https://t.me/s/second"),
            rss_urls=("https://www.deadline.com/feed/", "https://variety.com/rss/"),
        )
        sources = build_sources(cfg)
        self.assertEqual(
            sources,
            [
                Source("channel", "https://t.me/s/first", "first"),
                Source("channel", "https://t.me/s/second", "second"),
                Source("rss", "https://www.deadline.com/feed/", "deadline.com"),
                Source("rss", "https://variety.com/rss/", "variety.com"),
            ],
        )

    def test_default_channel_when_none_configured(self):
        cfg = make_cfg(channel_urls=(), rss_urls=())
        sources = build_sources(cfg)
        self.assertEqual(
            sources,
            [Source("channel", constants.DEFAULT_CHANNEL_URL, "kinopoisk_soon")],
        )

    def test_labels_match_previous_logging_rules(self):
        self.assertEqual(channel_label("https://t.me/s/QewbsNews/"), "QewbsNews")
        self.assertEqual(rss_label("https://www.intermedia.ru/feed"), "intermedia.ru")
        self.assertEqual(rss_label("https://example.com/rss"), "example.com")

    def test_every_source_kind_has_a_fetcher(self):
        cfg = make_cfg(
            channel_urls=("https://t.me/s/a",),
            rss_urls=("https://example.com/rss",),
        )
        kinds = {source.kind for source in build_sources(cfg)}
        self.assertEqual(kinds, {"channel", "rss"})
        self.assertTrue(kinds <= set(news.SOURCE_FETCHERS))
        self.assertIs(news.SOURCE_FETCHERS["channel"], news.fetch_channel_posts)
        self.assertIs(news.SOURCE_FETCHERS["rss"], news.fetch_rss_posts)

    def test_unknown_kind_is_not_registered(self):
        # Новый вид источника обязан появиться в реестре news.SOURCE_FETCHERS.
        self.assertNotIn("atom", news.SOURCE_FETCHERS)


if __name__ == "__main__":
    unittest.main()
