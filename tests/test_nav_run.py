"""Запуск навигации целиком на фикстурах: чтение канала, публикация, состояние, правки.

Сети нет: страницы канала отдаёт подмена `SESSION.get` (в модуле channel), а
Telegram Bot API — подмена `post_request` (в модуле nav_publish), которая
помнит отправленные сообщения и отвечает как настоящий Telegram.
"""

import datetime as dt
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from digest import channel, nav_publish, nav_run, navigation  # noqa: E402
from digest.channel import PREV_RE, parse_any_page, parse_any_post  # noqa: E402

PAGES_DIR = ROOT / "tests" / "fixtures" / "nav" / "pages"
CONFIG = navigation.load_config(ROOT / "nav_config.json")
CHANNEL_URL = "https://t.me/s/vestnikkino"
# «Сейчас» для тестов: фикстуры сняты 13 ноября 2026, от настоящих часов результат зависеть не должен
NOW = dt.datetime(2026, 11, 13, 12, 0, tzinfo=dt.timezone.utc)


def new_post_block(message_id, text, date="2026-11-13T10:00:00+00:00"):
    return (
        '<div class="tgme_widget_message_wrap js-widget_message_wrap">'
        f'<div class="tgme_widget_message" data-post="vestnikkino/{message_id}">'
        f'<div class="tgme_widget_message_text js-message_text" dir="auto">{text}</div>'
        f'<a class="tgme_widget_message_date" href="https://t.me/vestnikkino/{message_id}">'
        f'<time datetime="{date}" class="time">13:00</time></a></div></div>'
    )


class FakeChannel:
    """Страницы t.me/s/vestnikkino из фикстур; можно добавить пост или убрать пост."""

    def __init__(self):
        self.pages = {}
        url = CHANNEL_URL
        for path in sorted(PAGES_DIR.glob("page_*.html")):
            html_text = path.read_text(encoding="utf-8")
            self.pages[url] = html_text
            prev = PREV_RE.search(html_text)
            url = f"{CHANNEL_URL}?before={prev.group(1)}" if prev else None
        self.requests = []
        self.fail = False

    def add_post(self, message_id, text):
        self.pages[CHANNEL_URL] += new_post_block(message_id, text)

    def remove_post(self, message_id):
        for url, html_text in self.pages.items():
            blocks = html_text.split("tgme_widget_message_wrap")
            kept = [block for block in blocks if f'data-post="vestnikkino/{message_id}"' not in block]
            if len(kept) != len(blocks):
                self.pages[url] = "tgme_widget_message_wrap".join(kept)

    def get(self, url, timeout=0):
        self.requests.append(url)
        if self.fail:
            raise ConnectionError("нет сети")
        text = self.pages[url]
        return SimpleNamespace(text=text, raise_for_status=lambda: None)


class FakeTelegram:
    """Bot API: помнит тексты сообщений, отвечает «message is not modified» и 429."""

    def __init__(self):
        self.messages = {}
        self.calls = []
        self.next_id = 1000
        self.rate_limit_once = False

    def count(self, method, chat_id=None):
        return sum(1 for m, data in self.calls if m == method and (chat_id is None or data.get("chat_id") == chat_id))

    def __call__(self, url, **kwargs):
        method = url.rsplit("/", 1)[1]
        data = kwargs.get("data", {})
        self.calls.append((method, data))
        if self.rate_limit_once and method == "editMessageText":
            self.rate_limit_once = False
            return self.reply(429, {"ok": False, "description": "Too Many Requests", "parameters": {"retry_after": 3}})
        if method == "sendMessage":
            self.next_id += 1
            self.messages[self.next_id] = data["text"]
            return self.reply(200, {"ok": True, "result": {"message_id": self.next_id}})
        if method == "editMessageText":
            message_id = int(data["message_id"])
            if message_id not in self.messages:
                return self.reply(400, {"ok": False, "description": "Bad Request: message to edit not found"})
            if self.messages[message_id] == data["text"]:
                return self.reply(400, {"ok": False, "description": "Bad Request: message is not modified"})
            self.messages[message_id] = data["text"]
            return self.reply(200, {"ok": True, "result": {"message_id": message_id}})
        if method == "pinChatMessage":
            return self.reply(200, {"ok": True, "result": True})
        return self.reply(404, {"ok": False, "description": "unknown method"})

    @staticmethod
    def reply(status, body):
        return SimpleNamespace(status_code=status, json=lambda: body, text=json.dumps(body))


class NavRunTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state_file = Path(self.tmp.name) / "nav_state.json"
        self.channel = FakeChannel()
        self.telegram = FakeTelegram()
        patches = [
            mock.patch.object(channel.SESSION, "get", self.channel.get),
            mock.patch.object(nav_publish, "post_request", self.telegram),
            mock.patch.object(nav_publish.time, "sleep"),
            mock.patch.object(channel.time, "sleep"),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        self.sleeps = nav_publish.time.sleep
        self.config = CONFIG

    def settings(self, **kwargs):
        defaults = dict(
            channel="vestnikkino",
            token="TEST-TOKEN",
            admin_chat_id=None,
            state_file=self.state_file,
            dry_run=False,
            full_scan=False,
            pause=0,
        )
        defaults.update(kwargs)
        return nav_run.NavSettings(**defaults)

    def run_nav(self, config=None, **kwargs):
        kwargs.setdefault("initialize", not self.state_file.exists() and not kwargs.get("dry_run"))
        with self.assertLogs("cinema-digest", "INFO") as logs:
            result = nav_run.run_navigation(self.settings(**kwargs), config or self.config, now=NOW)
        self.logs = logs.output
        return result

    def state(self):
        return json.loads(self.state_file.read_text(encoding="utf-8"))["channels"]["vestnikkino"]


class FirstRunTests(NavRunTestCase):
    def test_first_run_creates_five_indexes_and_a_pinned_post(self):
        result = self.run_nav()
        self.assertEqual(self.telegram.count("sendMessage"), 6)
        self.assertEqual(self.telegram.count("pinChatMessage"), 1)
        self.assertEqual(self.telegram.count("editMessageText"), 0)
        self.assertEqual(result.errors, 0)
        self.assertEqual(result.in_nav, 78)
        for method, data in self.telegram.calls:
            if method == "sendMessage":
                self.assertEqual(data["chat_id"], "@vestnikkino")
                self.assertEqual(data["parse_mode"], "HTML")
                self.assertEqual(json.loads(data["link_preview_options"]), {"is_disabled": True})
                self.assertIn(str(data["disable_notification"]).lower(), ("true", "1"))
            if method == "pinChatMessage":
                self.assertIn(str(data["disable_notification"]).lower(), ("true", "1"))

    def test_pin_is_sent_last_and_links_to_created_indexes(self):
        self.run_nav()
        sent = [data for method, data in self.telegram.calls if method == "sendMessage"]
        pin = sent[-1]["text"]
        self.assertTrue(pin.startswith("<b>Киновестник</b>"))
        index_ids = [int(i) for ids in self.state()["messages"]["indexes"].values() for i in ids]
        self.assertEqual(len(index_ids), 5)
        for message_id in index_ids:
            self.assertIn(f'href="https://t.me/vestnikkino/{message_id}"', pin)
        self.assertEqual(self.state()["messages"]["pin"], max(self.telegram.messages))

    def test_state_has_all_posts_and_no_token(self):
        self.run_nav()
        raw = self.state_file.read_text(encoding="utf-8")
        self.assertNotIn("TEST-TOKEN", raw)
        self.assertGreater(len(self.state()["posts"]), 300)

    def test_log_explains_every_decision_and_ends_with_summary(self):
        self.run_nav()
        joined = "\n".join(self.logs)
        self.assertIn("Навигация: пост №292 новый, рубрика «Кино на вечер», строка «Грешники»", joined)
        self.assertIn("в навигацию не идёт: трейлер", joined)
        self.assertRegex(self.logs[-1], r"^INFO:cinema-digest:Навигация: итог — в навигации 78")

    def test_texts_are_the_approved_ones_after_overrides(self):
        self.run_nav()
        expected = json.loads((ROOT / "tests" / "fixtures" / "nav" / "expected_texts.json").read_text(encoding="utf-8"))
        sent = [data["text"] for method, data in self.telegram.calls if method == "sendMessage"]
        for title in ("Кино на вечер", "Сериал на выходные", "Киноэссе", "Премьеры недели", "Остальные рубрики"):
            self.assertIn(expected[title], sent, title)


class SecondRunTests(NavRunTestCase):
    def test_nothing_changed_means_no_telegram_calls(self):
        self.run_nav()
        self.telegram.calls.clear()
        self.channel.requests.clear()
        result = self.run_nav()
        self.assertEqual(self.telegram.calls, [])
        self.assertEqual(result.edited, 0)
        # неполный проход: две свежие страницы, глубже не листает
        self.assertEqual(len(self.channel.requests), 2)

    def test_new_post_edits_only_its_index(self):
        self.run_nav()
        self.telegram.calls.clear()
        self.channel.add_post(794, "Кино на вечер: «Тест»<br/><br/>Текст обзора")
        result = self.run_nav()
        edits = [data for method, data in self.telegram.calls if method == "editMessageText"]
        self.assertEqual(len(edits), 1)
        self.assertIn("«Тест»", edits[0]["text"])
        self.assertIn('href="https://t.me/vestnikkino/794"', edits[0]["text"])
        self.assertEqual(self.telegram.count("sendMessage"), 0)
        self.assertEqual(result.edited, 1)
        self.assertEqual(result.in_nav, 79)

    def test_edited_post_moves_its_line_to_another_index(self):
        self.channel.add_post(794, "Кино на вечер: «Тест»")
        self.run_nav()
        self.telegram.calls.clear()
        self.channel.pages[CHANNEL_URL] = self.channel.pages[CHANNEL_URL].replace(
            "Кино на вечер: «Тест»", "Сериал на выходные: «Тест»"
        )
        self.run_nav()
        edits = [data for method, data in self.telegram.calls if method == "editMessageText"]
        self.assertEqual(len(edits), 2)
        titles = sorted(re.match(r"<b>(.+?)</b>", data["text"]).group(1) for data in edits)
        self.assertEqual(titles, ["Кино на вечер", "Сериал на выходные"])

    def test_full_scan_removes_deleted_post(self):
        self.run_nav()
        self.telegram.calls.clear()
        self.channel.remove_post(292)
        self.run_nav(full_scan=True)
        edits = [data["text"] for method, data in self.telegram.calls if method == "editMessageText"]
        self.assertEqual(len(edits), 1)
        self.assertNotIn("Грешники", edits[0])
        self.assertTrue(any("удалён из канала" in line for line in self.logs))

    def test_incremental_scan_does_not_remove_posts(self):
        self.run_nav()
        self.telegram.calls.clear()
        self.channel.remove_post(292)
        self.run_nav()
        self.assertEqual(self.telegram.calls, [])

    def test_unmodified_message_is_not_an_error(self):
        publisher = nav_publish.Publisher("TEST-TOKEN", "@vestnikkino", pause=0)
        message_id = publisher.send("текст")
        self.assertEqual(publisher.edit(message_id, "текст"), "same")
        self.assertEqual(publisher.edit(message_id, "другой"), "edited")

    def test_rate_limit_waits_retry_after(self):
        publisher = nav_publish.Publisher("TEST-TOKEN", "@vestnikkino", pause=0)
        message_id = publisher.send("текст")
        self.telegram.rate_limit_once = True
        self.assertEqual(publisher.edit(message_id, "другой"), "edited")
        self.assertTrue(any(call.args and call.args[0] >= 3 for call in nav_publish.time.sleep.call_args_list))

    def test_deleted_index_message_is_sent_again(self):
        self.run_nav()
        title = "Киноэссе"
        old_id = self.state()["messages"]["indexes"][title][0]
        del self.telegram.messages[old_id]
        self.channel.add_post(794, "Киноэссе: Почему всё так?")
        self.telegram.calls.clear()
        self.run_nav()
        new_id = self.state()["messages"]["indexes"][title][0]
        self.assertNotEqual(new_id, old_id)
        self.assertTrue(any("отправляю заново" in line for line in self.logs))
        # закреп получил новую ссылку
        self.assertIn(f"https://t.me/vestnikkino/{new_id}", self.telegram.messages[self.state()["messages"]["pin"]])

    def test_long_index_gets_second_part_and_pin_links_it(self):
        config = {**self.config, "limits": {"max_links": 10, "max_chars": 3800}}
        self.run_nav(config=config)
        self.assertEqual(len(self.state()["messages"]["indexes"]["Кино на вечер"]), 3)
        pin = self.telegram.messages[self.state()["messages"]["pin"]]
        self.assertIn("часть 2</a>", pin)
        self.assertIn("часть 3</a>", pin)


class DryRunTests(NavRunTestCase):
    def test_dry_run_publishes_nothing_and_writes_no_state(self):
        result = self.run_nav(dry_run=True, token=None)
        self.assertEqual(self.telegram.calls, [])
        self.assertFalse(self.state_file.exists())
        self.assertEqual(result.in_nav, 78)
        joined = "\n".join(self.logs)
        self.assertIn("DRY RUN", joined)
        self.assertIn("<b>Кино на вечер</b>", joined)
        self.assertIn("<b>Киновестник</b>", joined)
        self.assertIn("Остальные рубрики", joined)


class UnreadablePostTests(NavRunTestCase):
    def test_unreadable_posts_are_reported_to_admin_once(self):
        config = {**self.config, "overrides": {}}
        self.run_nav(config=config, admin_chat_id="777")
        admin = [data for method, data in self.telegram.calls if method == "sendMessage" and data["chat_id"] == "777"]
        self.assertEqual(len(admin), 1)
        self.assertIn("Пост №766 без читаемого текста", admin[0]["text"])
        self.assertIn("Пост №767 без читаемого текста", admin[0]["text"])
        self.assertIn("overrides", admin[0]["text"])
        self.assertTrue(any("Навигация: пост №766 требует внимания" in line and "не читается" in line for line in self.logs))

        self.telegram.calls.clear()
        self.run_nav(config=config, admin_chat_id="777")
        self.assertEqual(self.telegram.count("sendMessage", "777"), 0)

    def test_old_unreadable_posts_are_not_sent_to_admin(self):
        config = {**self.config, "overrides": {}}
        self.run_nav(config=config, admin_chat_id="777")
        text = next(data["text"] for method, data in self.telegram.calls if data.get("chat_id") == "777")
        self.assertNotIn("№183", text)  # май 2025
        self.assertNotIn("№761", text)  # июль 2026, старше 45 дней
        self.assertTrue(any("№183" in line and "требует внимания" in line for line in self.logs))

    def test_overridden_posts_are_not_reported(self):
        self.run_nav(admin_chat_id="777")
        for method, data in self.telegram.calls:
            if method == "sendMessage" and data["chat_id"] == "777":
                self.assertNotIn("№766", data["text"])
                self.assertNotIn("№767", data["text"])

    def test_essay_candidates_are_reported_but_not_added(self):
        long_text = "Почему всё так, а не иначе?<br/><br/>" + "Длинное рассуждение. " * 80
        self.channel.add_post(795, long_text)
        result = self.run_nav(admin_chat_id="777")
        admin = [data["text"] for method, data in self.telegram.calls if method == "sendMessage" and data["chat_id"] == "777"]
        self.assertTrue(any("№795" in text and "эссе" in text for text in admin))
        self.assertEqual(result.in_nav, 78)

    def test_admin_without_chat_id_is_only_logged(self):
        config = {**self.config, "overrides": {}}
        self.run_nav(config=config, admin_chat_id=None)
        self.assertEqual(self.telegram.count("sendMessage", "777"), 0)


class BrokenChannelTests(NavRunTestCase):
    def test_unreadable_channel_is_a_warning_not_a_crash(self):
        self.run_nav()
        self.telegram.calls.clear()
        self.channel.fail = True
        with self.assertLogs("cinema-digest", "WARNING") as logs:
            result = nav_run.run_navigation(self.settings(), self.config, now=NOW)
        self.assertEqual(self.telegram.calls, [])
        self.assertTrue(any(line.startswith("WARNING:cinema-digest:Навигация:") for line in logs.output))
        self.assertFalse(result.channel_ok)
        self.assertEqual(self.state()["failures"], 1)
        # состояние не потеряно
        self.assertGreater(len(self.state()["posts"]), 300)

    def test_markup_change_is_noticed(self):
        self.channel.pages[CHANNEL_URL] = "<html>страница без постов</html>"
        with self.assertLogs("cinema-digest", "WARNING") as logs:
            result = nav_run.run_navigation(self.settings(dry_run=True), self.config, now=NOW)
        self.assertFalse(result.channel_ok)
        self.assertTrue(any("вёрстка" in line for line in logs.output))


class ChannelStateTests(NavRunTestCase):
    def test_live_run_without_state_refuses_before_telegram(self):
        with self.assertRaisesRegex(SystemExit, "nav_state"):
            nav_run.run_navigation(self.settings(), self.config, now=NOW)
        self.assertFalse(self.state_file.exists())
        self.assertEqual(self.telegram.calls, [])

    def test_bad_state_never_recreates_live_navigation(self):
        self.run_nav()
        original = self.state()
        self.telegram.calls.clear()
        for damage in ("empty", "json", "version", "channel", "indexes", "pin", "duplicate"):
            with self.subTest(damage=damage):
                chan = json.loads(json.dumps(original))
                data = {"version": 1, "channels": {"vestnikkino": chan}}
                messages = chan["messages"]
                if damage == "version":
                    data["version"] = 999
                elif damage == "channel":
                    data["channels"] = {"other": chan}
                elif damage == "indexes":
                    messages["indexes"].popitem()
                elif damage == "pin":
                    messages["pin"] = None
                elif damage == "duplicate":
                    messages["pin"] = next(iter(messages["indexes"].values()))[0]
                raw = {"empty": "", "json": "{"}.get(damage, json.dumps(data))
                self.state_file.write_text(raw, encoding="utf-8")
                with self.assertRaisesRegex(SystemExit, "nav_state"):
                    nav_run.run_navigation(self.settings(), self.config, now=NOW)
                self.assertEqual(self.telegram.calls, [])
                self.assertEqual(self.state_file.read_text(encoding="utf-8"), raw)

    def test_state_of_another_channel_is_separate(self):
        self.run_nav()
        raw = json.loads(self.state_file.read_text(encoding="utf-8"))
        self.assertEqual(list(raw["channels"]), ["vestnikkino"])
        self.assertEqual(raw["version"], 1)


class OwnPostsTests(NavRunTestCase):
    """Найдено на тестовом канале: бот принимал свои оглавления и закреп за посты рубрик."""

    def publish_own_posts_to_channel(self):
        state = self.state()["messages"]
        own = [message_id for ids in state["indexes"].values() for message_id in ids] + [state["pin"]]
        for message_id in own:
            text = self.telegram.messages[message_id].replace("<b>", "").replace("</b>", "")
            self.channel.add_post(message_id, text)
        return own

    def test_own_indexes_and_pin_are_not_posts(self):
        self.run_nav()
        before = {key: record for key, record in self.state()["posts"].items()}
        own = self.publish_own_posts_to_channel()
        self.telegram.calls.clear()
        self.run_nav(full_scan=True)
        posts = self.state()["posts"]
        for message_id in own:
            self.assertNotIn(str(message_id), posts)
        self.assertEqual(posts, before)
        self.assertEqual(self.telegram.count("editMessageText"), 0)
        self.assertEqual(self.telegram.count("sendMessage"), 0)

    def test_own_posts_are_not_unparsed(self):
        baseline = self.run_nav().unparsed
        self.publish_own_posts_to_channel()
        result = self.run_nav(full_scan=True)
        self.assertEqual(result.unparsed, baseline)


class ReviewFixTests(NavRunTestCase):
    """Правки после проверки кода: закреп до успеха, массовое «удаление», счётчик правок."""

    def test_failed_pin_is_retried_next_run(self):
        real_call = self.telegram.__call__

        def pin_fails(url, **kwargs):
            if url.endswith("/pinChatMessage"):
                return FakeTelegram.reply(400, {"ok": False, "description": "Bad Request: not enough rights"})
            return real_call(url, **kwargs)

        with mock.patch.object(nav_publish, "post_request", pin_fails):
            result = self.run_nav()
        self.assertEqual(result.errors, 1)
        self.assertFalse(self.state()["messages"]["pinned"])
        pin_id = self.state()["messages"]["pin"]
        self.telegram.calls.clear()
        result = self.run_nav()
        self.assertEqual(result.errors, 0)
        self.assertEqual(self.telegram.count("pinChatMessage"), 1)
        self.assertEqual(self.telegram.count("sendMessage"), 0)  # закреп не создаётся заново
        self.assertEqual(self.state()["messages"]["pin"], pin_id)
        self.assertTrue(self.state()["messages"]["pinned"])

    def test_mass_disappearance_does_not_delete_posts(self):
        self.run_nav()
        before = self.state()["posts"]
        self.telegram.calls.clear()
        # «пропала» пятая часть постов сразу — так выглядит поломка разбора, а не удаление руками
        for key in sorted(before, key=int)[: len(before) // 5]:
            self.channel.remove_post(int(key))
        self.run_nav(full_scan=True)
        self.assertEqual(set(self.state()["posts"]), set(before))
        self.assertTrue(any("похоже на сбой разбора" in line for line in self.logs))
        self.assertEqual(self.telegram.count("editMessageText"), 0)

    def test_unchanged_text_is_not_counted_as_edit(self):
        self.run_nav()
        title = "Киноэссе"
        # хеш устарел, а текст в Telegram тот же: Telegram ответит «message is not modified»
        state = json.loads(self.state_file.read_text(encoding="utf-8"))
        state["channels"]["vestnikkino"]["hashes"]["indexes"][title][0] = "устарел"
        self.state_file.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
        result = self.run_nav()
        self.assertEqual(result.edited, 0)
        self.assertEqual(result.errors, 0)


class ParseAnyPostTests(unittest.TestCase):
    def test_reply_preview_is_not_taken_as_post_text(self):
        block = (
            '<div class="tgme_widget_message" data-post="vestnikkino/672">'
            '<a class="tgme_widget_message_reply"><div class="tgme_widget_message_text js-message_reply_text">🚀</div></a>'
            '<div class="tgme_widget_message_text js-message_text" dir="auto">Кино на вечер: «Человек на Луне»</div>'
            '<time datetime="2025-10-29T10:00:00+00:00"></time></div>'
        )
        post = parse_any_post(block)
        self.assertIn("Человек на Луне", post["text_html"])
        self.assertNotIn("🚀", post["text_html"])

    def test_album_text_is_unwrapped_and_flagged(self):
        block = (
            '<div class="tgme_widget_message" data-post="vestnikkino/724">'
            '<div class="tgme_widget_message_grouped_wrap"><a href="https://t.me/vestnikkino/725?single"></a></div>'
            '<div class="tgme_widget_message_text js-message_text" dir="auto">'
            '<div class="tgme_widget_message_text js-message_text" dir="auto"><b>Промежуточные итоги года</b></div></div>'
            '<time datetime="2026-03-07T10:00:00+00:00"></time></div>'
        )
        post = parse_any_post(block)
        self.assertTrue(post["album"])
        self.assertEqual(post["message_id"], 724)
        self.assertEqual(post["text_html"], "<b>Промежуточные итоги года</b>")

    def test_unsupported_format_has_no_text_but_is_not_lost(self):
        block = (
            '<div class="tgme_widget_message text_not_supported_wrap" data-post="vestnikkino/766">'
            '<div class="message_media_not_supported_wrap"><div class="message_media_not_supported">'
            "Please open Telegram to view this post</div></div>"
            '<time datetime="2026-10-19T10:00:00+00:00"></time></div>'
        )
        post = parse_any_post(block)
        self.assertFalse(post["has_text"])
        self.assertTrue(post["unsupported"])
        self.assertEqual(post["url"], "https://t.me/vestnikkino/766")
        self.assertEqual(post["date"], "2026-10-19")

    def test_service_message_is_flagged(self):
        block = (
            '<div class="tgme_widget_message service_message" data-post="vestnikkino/1">'
            '<div class="tgme_widget_message_text js-message_text" dir="auto">Channel created</div>'
            '<time datetime="2025-03-12T20:57:06+00:00"></time></div>'
        )
        self.assertTrue(parse_any_post(block)["service"])

    def test_old_parse_post_still_only_returns_digests(self):
        page = (PAGES_DIR / "page_01.html").read_text(encoding="utf-8")
        digests, _ = channel.parse_page(page)
        everything, _ = parse_any_page(page)
        self.assertLess(len(digests), len(everything))
        self.assertTrue(all("кинодень" in d["text"].lower() or "дайджест" in d["text"].lower() for d in digests))


if __name__ == "__main__":
    unittest.main()
