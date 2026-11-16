"""Тесты правок ревью 2026-11 по digest/compose.py.

Запуск из корня репозитория:
    py -3 -m unittest discover -s tests -p "test_review_2026_11_compose_core.py" -v
Сеть и ключи не нужны.
"""

import datetime as dt
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import main as m  # noqa: E402
from digest import compose as compose_mod  # noqa: E402

NOW = dt.datetime(2026, 11, 11, 10, 0, tzinfo=m.MSK)


def make_cfg(**overrides):
    cfg = m.Config(
        tg_token="t", tg_chat_id="1", gemini_key="g", tmdb_key="k",
        admin_chat_id=None, allowed_user_ids=frozenset(),
        channel_urls=(), rss_urls=(), models=("x",), state_file=Path("state.json"),
        force=False, dry_run=True, min_news_views=0, news_max_age_hours=36,
        min_news_weight=m.DEFAULT_MIN_NEWS_WEIGHT, digest_url=m.DEFAULT_DIGEST_URL,
        ru_quota=0, ru_quota_min_fame=2.4, min_actor_fame=2.3,
        premiere_min_popularity=35, premiere_min_votes=10,
        yandex_key="", yandex_folder="", yandex_models=(), yandex_base_url="",
    )
    return replace(cfg, **overrides)


def gemini_response(payload):
    response = mock.Mock(status_code=200, headers={})
    response.json.return_value = payload
    return response


class ProviderParsingTest(unittest.TestCase):
    """Пункт 4: неожиданные типы в ответах провайдеров не роняют запуск."""

    def test_gemini_null_text_returns_none(self):
        response = gemini_response(
            {"candidates": [{"content": {"parts": [{"text": None}]}}]}
        )
        with mock.patch.object(compose_mod, "post_request", return_value=response):
            text = compose_mod.call_gemini(make_cfg(models=("a",)), "prompt")
        self.assertIsNone(text)

    def test_gemini_non_string_text_returns_none(self):
        response = gemini_response(
            {"candidates": [{"content": {"parts": [{"text": 5}]}}]}
        )
        with mock.patch.object(compose_mod, "post_request", return_value=response):
            text = compose_mod.call_gemini(make_cfg(models=("a",)), "prompt")
        self.assertIsNone(text)

    def test_yandex_content_list_is_parsed(self):
        response = gemini_response(
            {"choices": [{"message": {"content": [{"type": "text", "text": "1. Да."}]}}]}
        )
        cfg = make_cfg(
            yandex_key="k",
            yandex_folder="f",
            yandex_models=("a",),
            yandex_base_url="https://yandex.example/v1",
        )
        with mock.patch.object(compose_mod, "post_request", return_value=response):
            text = compose_mod.call_yandex(cfg, "prompt")
        self.assertEqual(text, "1. Да.")

    def test_yandex_content_number_returns_none(self):
        response = gemini_response({"choices": [{"message": {"content": 42}}]})
        cfg = make_cfg(
            yandex_key="k",
            yandex_folder="f",
            yandex_models=("a",),
            yandex_base_url="https://yandex.example/v1",
        )
        with mock.patch.object(compose_mod, "post_request", return_value=response):
            text = compose_mod.call_yandex(cfg, "prompt")
        self.assertIsNone(text)


if __name__ == "__main__":
    unittest.main()
