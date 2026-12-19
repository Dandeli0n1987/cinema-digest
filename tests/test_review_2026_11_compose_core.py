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
        with mock.patch.object(compose_mod.llm, "post_request", return_value=response):
            text = compose_mod.call_gemini(make_cfg(models=("a",)), "prompt")
        self.assertIsNone(text)

    def test_gemini_non_string_text_returns_none(self):
        response = gemini_response(
            {"candidates": [{"content": {"parts": [{"text": 5}]}}]}
        )
        with mock.patch.object(compose_mod.llm, "post_request", return_value=response):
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
        with mock.patch.object(compose_mod.llm, "post_request", return_value=response):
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
        with mock.patch.object(compose_mod.llm, "post_request", return_value=response):
            text = compose_mod.call_yandex(cfg, "prompt")
        self.assertIsNone(text)



class ModelRotationTest(unittest.TestCase):
    """Пункт 10: после отбраковки ответа пробуется следующая модель."""

    SOURCES = [
        "Warner Bros. отменила сиквел «Бэтмена» за 200 млн долларов."
        " Подробности (https://variety.com/x).",
        "Вышел трейлер «Одиссеи» Кристофера Нолана.",
    ]

    def test_rejected_answer_retries_with_next_model(self):
        answers = {
            "a": "1. Warner Bros. отменила сиквел «Бэтмена» за 200 млн долларов.",
            "b": (
                "1. Warner Bros. отменила сиквел «Бэтмена» за 200 млн долларов."
                " Пишет Variety.\n"
                "2. Кристофер Нолан показал трейлер «Одиссеи»."
            ),
        }
        calls = []

        def fake_post(url, **kwargs):
            model = url.split("/models/")[1].split(":")[0]
            calls.append(model)
            return gemini_response(
                {"candidates": [{"content": {"parts": [{"text": answers[model]}]}}]}
            )

        cfg = make_cfg(models=("a", "b"))
        with mock.patch.object(compose_mod.llm, "post_request", side_effect=fake_post), \
                mock.patch.object(compose_mod.llm.time, "sleep"):
            post = m.generate_digest_text(cfg, NOW, [], self.SOURCES, [])

        self.assertEqual(calls, ["a", "b"])
        self.assertIn("Кристофер Нолан показал трейлер «Одиссеи»", post)
        self.assertNotIn("Вышел трейлер «Одиссеи» Кристофера Нолана.", post)




class YandexStatusTest(unittest.TestCase):
    """М5: 403 — недоступна модель, 401 — ошибка ключа."""

    def response(self, status, text=""):
        response = mock.Mock(status_code=status, headers={})
        response.json.return_value = {"choices": [{"message": {"content": text}}]}
        return response

    def run_models(self, statuses):
        calls = []

        def fake_post(url, **kwargs):
            name = kwargs["json"]["model"].rsplit("/", 1)[-1]
            calls.append(name)
            text = "1. Да." if statuses[name] == 200 else ""
            return self.response(statuses[name], text)

        cfg = make_cfg(
            yandex_key="k",
            yandex_folder="f",
            yandex_models=("a", "b"),
            yandex_base_url="https://yandex.example/v1",
        )
        with mock.patch.object(compose_mod.llm, "post_request", side_effect=fake_post), \
                mock.patch.object(compose_mod.llm.time, "sleep"):
            text = compose_mod.call_yandex(cfg, "prompt")
        return text, calls

    def test_403_tries_next_model(self):
        text, calls = self.run_models({"a": 403, "b": 200})
        self.assertEqual(text, "1. Да.")
        self.assertEqual(calls, ["a", "b"])

    def test_401_stops_models(self):
        text, calls = self.run_models({"a": 401, "b": 200})
        self.assertIsNone(text)
        self.assertEqual(calls, ["a"])




class GeminiNetworkRetryTest(unittest.TestCase):
    """М6: кратковременная сетевая ошибка повторяет модель, таймаут — нет."""

    def run_models(self, responses):
        calls = []

        def fake_post(url, **kwargs):
            calls.append(url.split("/models/")[1].split(":")[0])
            result = responses[len(calls) - 1]
            if isinstance(result, Exception):
                raise result
            return result

        cfg = make_cfg(models=("a", "b"))
        with mock.patch.object(compose_mod.llm, "post_request", side_effect=fake_post), \
                mock.patch.object(compose_mod.llm.time, "sleep"):
            text = compose_mod.call_gemini(cfg, "prompt")
        return text, calls

    def test_network_error_retries_same_model(self):
        text, calls = self.run_models([
            RuntimeError("Сетевая ошибка: Connection reset"),
            RuntimeError("Сетевая ошибка: Connection reset"),
            gemini_response({"candidates": [{"content": {"parts": [{"text": "1. Да."}]}}]}),
        ])
        self.assertEqual(text, "1. Да.")
        self.assertEqual(calls, ["a", "a", "b"])

    def test_timeout_does_not_retry(self):
        text, calls = self.run_models([
            RuntimeError("Сетевая ошибка: ReadTimeout"),
            gemini_response({"candidates": [{"content": {"parts": [{"text": "1. Да."}]}}]}),
        ])
        self.assertEqual(text, "1. Да.")
        self.assertEqual(calls, ["a", "b"])



if __name__ == "__main__":
    unittest.main()