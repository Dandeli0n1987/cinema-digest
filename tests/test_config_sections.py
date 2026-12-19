"""Секции Config (digest/config.py): сгруппированный доступ и прежние плоские поля."""

import os
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from digest import config as config_mod, constants  # noqa: E402
from digest.config import (  # noqa: E402
    Config,
    LlmSection,
    RuntimeSection,
    SourcesSection,
    TelegramSection,
    ThresholdsSection,
    load_config,
)

REQUIRED = {
    "TELEGRAM_BOT_TOKEN": "bot-token",
    "TELEGRAM_CHAT_ID": "chat-1",
    "GEMINI_API_KEY": "gemini-key",
    "TMDB_API_KEY": "tmdb-key",
}


def load(env: dict, **kwargs):
    with mock.patch.dict(os.environ, env, clear=True):
        return load_config(**kwargs)


class ConfigSectionsTest(unittest.TestCase):
    def test_sections_are_the_same_values_as_flat_fields(self):
        env = {
            **REQUIRED,
            "TELEGRAM_ADMIN_CHAT_ID": "admin-1",
            "ALLOWED_USER_IDS": "1, 2, -3, x",
            "GEMINI_MODELS": "m1, m2",
            "YANDEX_API_KEY": "yk",
            "YANDEX_FOLDER_ID": "folder",
            "YANDEX_MODELS": "y1, y2",
            "YANDEX_BASE_URL": "https://yandex.example/v1/",
            "CHANNEL_URLS": "@First, https://t.me/s/Second/",
            "RSS_URLS": "https://a.ru/rss, bad, https://b.ru/rss",
            "DIGEST_CHANNEL_URL": "@vestnikkino",
            "MIN_NEWS_VIEWS": "50",
            "NEWS_MAX_AGE_HOURS": "24",
            "MIN_NEWS_WEIGHT": "1,5",
            "RU_ACTOR_QUOTA": "2",
            "RU_QUOTA_MIN_FAME": "2.7",
            "MIN_ACTOR_FAME": "2.1",
            "PREMIERE_MIN_POPULARITY": "40",
            "PREMIERE_MIN_VOTES": "7",
            "STATE_FILE": "st.json",
            "FORCE": "true",
            "DRY_RUN": "0",
        }
        cfg = load(env)
        self.assertEqual(
            cfg.telegram,
            TelegramSection(
                token="bot-token",
                chat_id="chat-1",
                admin_chat_id="admin-1",
                allowed_user_ids=frozenset({1, 2, -3}),
            ),
        )
        self.assertEqual(
            cfg.llm,
            LlmSection(
                gemini_key="gemini-key",
                models=("m1", "m2"),
                yandex_key="yk",
                yandex_folder="folder",
                yandex_models=("y1", "y2"),
                yandex_base_url="https://yandex.example/v1",
            ),
        )
        self.assertEqual(
            cfg.sources,
            SourcesSection(
                channel_urls=("https://t.me/s/first", "https://t.me/s/second"),
                rss_urls=("https://a.ru/rss", "https://b.ru/rss"),
                digest_url="https://t.me/s/vestnikkino",
                tmdb_key="tmdb-key",
            ),
        )
        self.assertEqual(
            cfg.thresholds,
            ThresholdsSection(
                min_news_views=50,
                news_max_age_hours=24,
                min_news_weight=1.5,
                ru_quota=2,
                ru_quota_min_fame=2.7,
                min_actor_fame=2.1,
                premiere_min_popularity=40.0,
                premiere_min_votes=7,
            ),
        )
        self.assertEqual(
            cfg.runtime,
            RuntimeSection(state_file=Path("st.json"), force=True, dry_run=False),
        )
        # Плоские поля — те же значения (старый код не ломается).
        self.assertEqual(cfg.tg_token, cfg.telegram.token)
        self.assertEqual(cfg.min_news_weight, cfg.thresholds.min_news_weight)
        self.assertEqual(cfg.channel_urls, cfg.sources.channel_urls)
        self.assertEqual(cfg.gemini_key, cfg.llm.gemini_key)
        self.assertEqual(cfg.state_file, cfg.runtime.state_file)

    def test_defaults(self):
        cfg = load(REQUIRED)
        self.assertEqual(cfg.models, constants.DEFAULT_MODELS)
        self.assertEqual(cfg.yandex_models, (constants.YANDEX_DEFAULT_MODEL,))
        self.assertEqual(
            cfg.yandex_base_url, constants.YANDEX_BASE_URL.rstrip("/")
        )
        self.assertEqual(cfg.admin_chat_id, None)
        self.assertEqual(
            cfg.channel_urls,
            tuple(
                dict.fromkeys(
                    (
                        constants.DEFAULT_CHANNEL_URL,
                        config_mod.normalize_channel_url(constants.DEFAULT_CHANNEL_URLS[-1]),
                    )
                )
            ),
        )
        self.assertEqual(cfg.rss_urls, ())
        self.assertEqual(cfg.digest_url, "https://t.me/s/vestnikkino")
        self.assertEqual(cfg.thresholds.min_news_views, 0)
        self.assertEqual(cfg.thresholds.news_max_age_hours, constants.DEFAULT_NEWS_MAX_AGE_HOURS)
        self.assertEqual(cfg.thresholds.min_news_weight, constants.DEFAULT_MIN_NEWS_WEIGHT)
        self.assertEqual(cfg.thresholds.ru_quota, 1)
        self.assertEqual(cfg.thresholds.premiere_min_popularity, constants.PREMIERE_MIN_POPULARITY)
        self.assertFalse(cfg.runtime.force)
        self.assertFalse(cfg.runtime.dry_run)

    def test_cli_flags_override_runtime(self):
        cfg = load(REQUIRED, force=True, dry_run=True)
        self.assertTrue(cfg.force)
        self.assertTrue(cfg.dry_run)
        self.assertTrue(cfg.runtime.force)
        self.assertTrue(cfg.runtime.dry_run)

    def test_missing_required_variable(self):
        env = {k: v for k, v in REQUIRED.items() if k != "TMDB_API_KEY"}
        with self.assertRaises(SystemExit) as caught:
            load(env)
        self.assertIn("TMDB_API_KEY", str(caught.exception))

    def test_from_sections_roundtrip(self):
        cfg = load({**REQUIRED, "GEMINI_MODELS": "m1", "STATE_FILE": "custom.json"})
        rebuilt = Config.from_sections(
            telegram=cfg.telegram,
            llm=cfg.llm,
            sources=cfg.sources,
            thresholds=cfg.thresholds,
            runtime=cfg.runtime,
        )
        self.assertEqual(rebuilt, cfg)

    def test_invalid_thresholds_fall_back(self):
        cfg = load({**REQUIRED, "MIN_NEWS_WEIGHT": "abc", "MIN_NEWS_VIEWS": "-5"})
        self.assertEqual(cfg.thresholds.min_news_weight, constants.DEFAULT_MIN_NEWS_WEIGHT)
        self.assertEqual(cfg.thresholds.min_news_views, 0)


if __name__ == "__main__":
    unittest.main()
