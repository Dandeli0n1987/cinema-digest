"""Навигация «Киновестника»: рубрика по первой строке, названия, overrides, рендер, деление."""

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from digest import navigation as nav  # noqa: E402
from digest.channel import parse_any_page  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures" / "nav"
CONFIG = nav.load_config(ROOT / "nav_config.json")


def make_post(*lines, message_id=1, date="2025-07-01", unsupported=False, pad=0, album=False):
    """Пост в том виде, в каком его отдаёт `parse_any_post`."""
    body = "<br/>".join(lines)
    if pad:
        body += "<br/>" + "слово " * pad
    return {
        "message_id": message_id,
        "url": f"https://t.me/vestnikkino/{message_id}",
        "published_at": f"{date}T10:00:00+00:00",
        "date": date,
        "has_text": bool(lines),
        "text_html": body or None,
        "unsupported": unsupported,
        "album": album,
        "service": False,
        "views": None,
    }


def classify(*lines, **kwargs):
    return nav.classify(make_post(*lines, **kwargs), CONFIG)


def load_fixture_posts() -> dict[int, dict]:
    posts = {}
    for path in sorted((FIXTURES / "pages").glob("page_*.html")):
        for post in parse_any_page(path.read_text(encoding="utf-8"))[0]:
            posts[post["message_id"]] = post
    return posts


class RubricTests(unittest.TestCase):
    def check(self, first_line, rubric):
        result = classify(first_line)
        self.assertEqual(result["rubric"], rubric, first_line)
        self.assertEqual(result["status"], "nav", first_line)

    def test_kino_na_vecher_variants(self):
        for line in (
            "Кино на вечер: «Грешники»",
            "🔪🪓Кино на вечер: О чем на самом деле был «Американский психопат»?",
            "🅰️ Кино на вечер:     «Громовержцы*» или «Новые Мстители»",
            "Кино не на вечер: «Пять ночей с Фредди 2»",
            "Эксклюзивное Кино на вечер: «Ее личный ад»",
            "ЭКСКЛЮЗИВНОЕ Кино на вечер: «Битва моторов»",
            "  кино  на   вечер : «Тест»",
        ):
            self.check(line, "Кино на вечер")

    def test_serial_na_vyhodnye_variants(self):
        for line in (
            "Сериал на выходные: «Фонари»",
            "Сериал НЕ на выходные: обзор «Железного сердца»",
            "🤩 Сериал на выходные: Обзор современной классики",
        ):
            self.check(line, "Сериал на выходные")

    def test_premieres_variants(self):
        for line in ("🍿Новинки кино:", "Сериальные новинки:", "Премьеры недели: Человек из стали"):
            self.check(line, "Премьеры недели")

    def test_reports_and_totals(self):
        for line in (
            "Сентябрьский киноотчёт:",
            "Сентябрьский киноотчет:",
            "Сентябрьский сериальный киноотчет:",
            "Киноотчет на январь:",
            "Февральский киноотчет:",
            "ИТОГИ ГОДА",
            "ИТОГИ ГОДА: Киноразочарования",
            "Промежуточные итоги года",
        ):
            self.check(line, "Киноотчёты и итоги года")

    def test_other_rubrics(self):
        self.check("😈 Киноэссе: сериал «Сорвиголова»", "Киноэссе")
        self.check("Киноэссе: Почему «Сорвиголова» не смог возродиться?", "Киноэссе")
        self.check("🎭Вспоминаем лучшие роли: Анджелина Джоли", "Вспоминаем лучшие роли")
        self.check("💥Обзор франшизы: «Миссия Невыполнима»", "Обзор франшизы")

    def test_rubric_only_at_start_of_first_line(self):
        for line in (
            "Сегодня….. «Сериал на выходные» в 18:00",
            "Вышел трейлер: Кино на вечер",
            "Всем привет! Сегодня Кино на вечер",
        ):
            self.assertNotEqual(classify(line)["status"], "nav", line)

    def test_ignored_kinds_are_not_unparsed(self):
        for line, reason in (
            ("🗓 Кинодень", "кинодень"),
            ("Первый трейлер фильма «Никто 2»", "трейлер"),
            ("ПЕРВЫЙ ТИЗЕР «Мстителей»", "трейлер"),
            ("🥀 Вэл Килмер скончался в возрасте 65 лет", "память"),
            ("Киновикторина: угадай фильм", "викторина"),
        ):
            result = classify(line)
            self.assertEqual(result["status"], "ignored", line)
            self.assertIn(reason, result["reason"].lower(), line)

    def test_unknown_first_line_goes_to_unparsed(self):
        result = classify("А кстати")
        self.assertEqual(result["status"], "unparsed")
        self.assertIn("рубрики", result["reason"])


class TitleTests(unittest.TestCase):
    def title(self, *lines, **kwargs):
        return classify(*lines, **kwargs)["title"]

    def test_title_from_quotes(self):
        self.assertEqual(self.title("Кино на вечер: «Грешники»"), "Грешники")
        self.assertEqual(self.title("Кино на вечер: Обзор фильма \"Стальная хватка\""), "Стальная хватка")
        self.assertEqual(
            self.title("Кино на вечер: Одна из лучших ролей покойного Хита Леджера: обзор «Горбатой горы»"),
            "Горбатой горы",
        )
        self.assertEqual(self.title("Кино на вечер: «Гладиатор»:"), "Гладиатор")

    def test_only_first_quote_is_taken(self):
        self.assertEqual(
            self.title("Сериал на выходные: «Landman»: Новая нефтяная драма от создателя «Йеллоустоуна»."),
            "Landman",
        )

    def test_title_from_second_line_when_first_is_empty(self):
        self.assertEqual(self.title("Сериал на выходные:", "«Андор»", "Длинный текст"), "Андор")
        self.assertEqual(
            self.title("Сериал на выходные: В честь выхода финала 2 сезона:", "🎬 Обзор сериала «Разделение»"),
            "Разделение",
        )

    def test_title_without_quotes_is_rest_of_line(self):
        self.assertEqual(
            self.title("Вспоминаем лучшие роли: Анджелина Джоли"), "Анджелина Джоли"
        )
        self.assertEqual(
            self.title("Киноэссе: Почему «Сорвиголова» не смог возродиться?"),
            "Почему «Сорвиголова» не смог возродиться?",
        )

    def test_reports_keep_the_whole_line(self):
        self.assertEqual(self.title("Сентябрьский киноотчёт:"), "Сентябрьский киноотчёт")
        self.assertEqual(self.title("ИТОГИ ГОДА: Киноразочарования"), "ИТОГИ ГОДА: Киноразочарования")

    def test_premieres_title_from_post_date(self):
        self.assertEqual(self.title("🍿Новинки кино:", date="2025-04-17"), "Неделя до 17 апреля 2025")
        # хвост заголовка («смотрим гонки…») в название строки не идёт
        self.assertEqual(
            self.title("Новинки кино: смотрим гонки, экшен и на динозавров", date="2025-07-05"),
            "Неделя до 5 июля 2025",
        )
        self.assertEqual(self.title("Премьеры недели:", date="2025-07-17"), "Неделя до 17 июля 2025")

    def test_no_title_when_nothing_to_take(self):
        self.assertEqual(classify("Кино на вечер:")["title"], "Кино на вечер")


class NoTextTests(unittest.TestCase):
    def test_unsupported_post_is_unparsed_not_lost(self):
        result = nav.classify(make_post(unsupported=True, message_id=766), CONFIG)
        self.assertEqual(result["status"], "unparsed")
        self.assertIn("не читается", result["reason"])
        self.assertTrue(result["needs_attention"])

    def test_media_only_post_is_listed_without_alarm(self):
        result = nav.classify(make_post(message_id=5), CONFIG)
        self.assertEqual(result["status"], "unparsed")
        self.assertIn("только медиа", result["reason"])
        self.assertFalse(result["needs_attention"])


class EssayCandidateTests(unittest.TestCase):
    def test_question_and_long_text_is_candidate(self):
        result = classify("Почему «Пацаны» не могли закончиться хорошо?", pad=400)
        self.assertEqual(result["status"], "unparsed")
        self.assertTrue(result["essay_candidate"])

    def test_short_question_is_not_candidate(self):
        result = classify("Кто-то смотрел новых Истребителей демонов? Стоит идти?")
        self.assertFalse(result["essay_candidate"])

    def test_long_text_without_question_is_not_candidate(self):
        result = classify("Слив «Человека-паука» бесплатно", pad=400)
        self.assertFalse(result["essay_candidate"])

    def test_candidate_is_never_put_into_navigation_by_itself(self):
        result = classify("Почему «Пацаны» не могли закончиться хорошо?", pad=400)
        self.assertNotEqual(result["status"], "nav")


class OverrideTests(unittest.TestCase):
    def record(self, *lines, message_id=10, **kwargs):
        return nav.make_record(make_post(*lines, message_id=message_id, **kwargs), CONFIG)

    def config(self, overrides):
        return {**CONFIG, "overrides": overrides, "channel": "vestnikkino"}

    def resolve(self, record, overrides):
        return nav.resolve(record, self.config(overrides), "vestnikkino")

    def test_move_to_other_rubric_keeps_auto_title(self):
        record = self.record("Кино на вечер: «Грешники»")
        entry = self.resolve(record, {"10": {"rubric": "Киноэссе"}})
        self.assertEqual((entry["rubric"], entry["title"]), ("Киноэссе", "Грешники"))

    def test_rename(self):
        record = self.record("Кино на вечер: «Грешники»")
        entry = self.resolve(record, {"10": {"title": "Грешники (2025)"}})
        self.assertEqual((entry["rubric"], entry["title"]), ("Кино на вечер", "Грешники (2025)"))

    def test_hide(self):
        record = self.record("Кино на вечер: «Грешники»")
        self.assertIsNone(self.resolve(record, {"10": {"hide": True}}))

    def test_override_puts_unparsed_post_into_navigation(self):
        record = self.record("До «Мстителей» ровно год. Что известно?")
        self.assertEqual(record["status"], "unparsed")
        entry = self.resolve(record, {"10": {"rubric": "Киноэссе", "title": "До «Мстителей» ровно год"}})
        self.assertEqual((entry["rubric"], entry["title"]), ("Киноэссе", "До «Мстителей» ровно год"))

    def test_override_without_title_uses_first_line(self):
        record = self.record("До «Мстителей» ровно год. Что известно?")
        entry = self.resolve(record, {"10": {"rubric": "Киноэссе"}})
        self.assertEqual(entry["title"], "До «Мстителей» ровно год. Что известно?")

    def test_override_for_unreadable_post(self):
        record = nav.make_record(make_post(unsupported=True, message_id=766), CONFIG)
        entry = self.resolve(
            record, {"766": {"rubric": "Сериал на выходные", "title": "Медведь"}}
        )
        self.assertEqual((entry["rubric"], entry["title"]), ("Сериал на выходные", "Медведь"))

    def test_unknown_rubric_in_override_is_rejected(self):
        record = self.record("Кино на вечер: «Грешники»")
        with self.assertLogs("cinema-digest", "WARNING") as logs:
            entry = self.resolve(record, {"10": {"rubric": "Выдуманная"}})
        self.assertEqual(entry["rubric"], "Кино на вечер")
        self.assertIn("Навигация:", logs.output[0])

    def test_overrides_ignored_for_another_channel(self):
        record = self.record("Кино на вечер: «Грешники»")
        with self.assertLogs("cinema-digest", "INFO"):
            entry = nav.resolve(record, self.config({"10": {"hide": True}}), "testchannel")
        self.assertIsNotNone(entry)

    def test_override_for_ignored_post_works(self):
        record = self.record("Первый трейлер «Никто 2»")
        self.assertEqual(record["status"], "ignored")
        entry = self.resolve(record, {"10": {"rubric": "Киноэссе", "title": "Никто 2"}})
        self.assertEqual(entry["rubric"], "Киноэссе")


class EditedPostTests(unittest.TestCase):
    def test_merge_detects_new_changed_and_removed(self):
        first = make_post("Кино на вечер: «Грешники»", message_id=10)
        second = make_post("Сериал на выходные: «Фонари»", message_id=11)
        records = {}
        with self.assertLogs("cinema-digest", "INFO") as logs:
            changed = nav.merge_posts(records, [first, second], CONFIG, full_scan=True)
        self.assertEqual(sorted(changed), [10, 11])
        self.assertTrue(any("новый" in line and "Кино на вечер" in line for line in logs.output))

        # те же посты: ничего не изменилось
        self.assertEqual(nav.merge_posts(records, [first, second], CONFIG, full_scan=False), [])

        # правка: рубрика и название поменялись, строка переезжает
        edited = make_post("Сериал на выходные: «Грешники»", message_id=10)
        with self.assertLogs("cinema-digest", "INFO") as logs:
            changed = nav.merge_posts(records, [edited], CONFIG, full_scan=False)
        self.assertEqual(changed, [10])
        self.assertEqual(records["10"]["rubric"], "Сериал на выходные")
        self.assertTrue(any("изменён" in line for line in logs.output))

        # полный проход без поста №11: он удалён из канала
        with self.assertLogs("cinema-digest", "INFO") as logs:
            changed = nav.merge_posts(records, [edited], CONFIG, full_scan=True)
        self.assertEqual(changed, [11])
        self.assertNotIn("11", records)
        self.assertTrue(any("удалён" in line for line in logs.output))

    def test_incomplete_scan_never_removes_posts(self):
        post = make_post("Кино на вечер: «Грешники»", message_id=10)
        records = {}
        nav.merge_posts(records, [post], CONFIG, full_scan=True)
        nav.merge_posts(records, [], CONFIG, full_scan=False)
        self.assertIn("10", records)


class RenderTests(unittest.TestCase):
    def entries(self, rubric, count, start=1):
        return [
            {"id": start + i, "rubric": rubric, "title": f"Фильм {start + i}", "url": f"https://t.me/vestnikkino/{start + i}"}
            for i in range(count)
        ]

    def index(self, key="Кино на вечер"):
        return next(item for item in CONFIG["indexes"] if item["title"] == key)

    def test_order_newest_first_and_html_escaped(self):
        entries = [
            {"id": 5, "rubric": "Кино на вечер", "title": "Т & Т <b>", "url": "https://t.me/vestnikkino/5"},
            {"id": 9, "rubric": "Кино на вечер", "title": "Новый", "url": "https://t.me/vestnikkino/9"},
        ]
        parts = nav.render_index(self.index(), {"Кино на вечер": entries}, CONFIG)
        self.assertEqual(len(parts), 1)
        text = parts[0]
        self.assertLess(text.index("Новый"), text.index("Т &amp; Т &lt;b&gt;"))
        self.assertTrue(text.startswith("<b>Кино на вечер</b>\n\n• "))
        self.assertIn('<a href="https://t.me/vestnikkino/9">«Новый»</a>', text)

    def test_titles_with_quotes_are_not_wrapped_twice(self):
        entry = {"id": 1, "rubric": "Кино на вечер", "title": "«А» / «Б»", "url": "https://t.me/vestnikkino/1"}
        text = nav.render_index(self.index(), {"Кино на вечер": [entry]}, CONFIG)[0]
        self.assertIn(">«А» / «Б»</a>", text)

    def test_split_by_link_count(self):
        entries = self.entries("Кино на вечер", 200)
        parts = nav.render_index(self.index(), {"Кино на вечер": entries}, CONFIG)
        self.assertEqual(len(parts), 3)
        for part in parts:
            self.assertLessEqual(part.count("<a href"), CONFIG["limits"]["max_links"])
        self.assertTrue(parts[1].startswith("<b>Кино на вечер (часть 2)</b>"))
        self.assertEqual(sum(part.count("<a href") for part in parts), 200)

    def test_split_by_length(self):
        entries = [
            {"id": i, "rubric": "Кино на вечер", "title": "Очень длинное название " * 5, "url": f"https://t.me/vestnikkino/{i}"}
            for i in range(1, 60)
        ]
        parts = nav.render_index(self.index(), {"Кино на вечер": entries}, CONFIG)
        self.assertGreater(len(parts), 1)
        for part in parts:
            self.assertLessEqual(nav.visible_length(part), CONFIG["limits"]["max_chars"])
        self.assertEqual(sum(part.count("<a href") for part in parts), 59)

    def test_grouped_index_has_subheadings_and_continuation(self):
        index = self.index("Остальные рубрики")
        groups = {
            "Вспоминаем лучшие роли": self.entries("Вспоминаем лучшие роли", 5, 100),
            "Обзор франшизы": self.entries("Обзор франшизы", 100, 200),
            "Киноотчёты и итоги года": self.entries("Киноотчёты и итоги года", 3, 400),
        }
        parts = nav.render_index(index, groups, CONFIG)
        self.assertTrue(parts[0].startswith("<b>Остальные рубрики</b>\n\n<b>Вспоминаем лучшие роли</b>\n• "))
        self.assertEqual(len(parts), 2)
        self.assertIn("<b>Обзор франшизы (продолжение)</b>", parts[1])
        self.assertIn("<b>Киноотчёты и итоги года</b>", parts[1])

    def test_empty_groups_are_skipped(self):
        index = self.index("Остальные рубрики")
        parts = nav.render_index(index, {"Обзор франшизы": self.entries("Обзор франшизы", 1)}, CONFIG)
        self.assertNotIn("Вспоминаем", parts[0])

    def test_empty_index_still_renders_a_post(self):
        parts = nav.render_index(self.index(), {}, CONFIG)
        self.assertEqual(len(parts), 1)
        self.assertIn("Кино на вечер", parts[0])

    def test_pin_links_every_part(self):
        links = {item["title"]: [f"https://t.me/vestnikkino/{900 + n}"] for n, item in enumerate(CONFIG["indexes"])}
        links["Кино на вечер"].append("https://t.me/vestnikkino/950")
        text = nav.render_pin(CONFIG, "vestnikkino", links)
        self.assertIn('▎<a href="https://t.me/vestnikkino/900">Кино на вечер</a>', text)
        self.assertIn('<a href="https://t.me/vestnikkino/950">часть 2</a>', text)
        self.assertTrue(text.endswith('📰 <a href="https://t.me/vestnikkino">Киновестник</a>'))
        self.assertLessEqual(nav.visible_length(text), 4096)


class ConfigTests(unittest.TestCase):
    def test_every_index_rubric_exists(self):
        for index in CONFIG["indexes"]:
            for rubric in index["rubrics"]:
                self.assertIn(rubric, CONFIG["rubrics"])

    def test_every_rubric_is_in_exactly_one_index(self):
        used = [rubric for index in CONFIG["indexes"] for rubric in index["rubrics"]]
        self.assertEqual(sorted(used), sorted(CONFIG["rubrics"]))

    def test_broken_config_is_reported_in_russian(self):
        broken = {**CONFIG, "indexes": [{"title": "X", "rubrics": ["Нет такой"]}]}
        with self.assertRaises(ValueError) as caught:
            nav.validate_config(broken)
        self.assertIn("Нет такой", str(caught.exception))


class ArchiveMarkupTests(unittest.TestCase):
    """Бот на сохранённых страницах канала должен дать те же рубрики, что утверждённая разметка."""

    # Посты без рубрики в первой строке или без читаемого текста на t.me/s:
    # их рубрику задаёт запись в overrides. Список назван явно, чтобы любое
    # новое расхождение сразу попадало в тест.
    BY_OVERRIDE = {704, 727, 736, 748, 766, 767}

    @classmethod
    def setUpClass(cls):
        cls.markup = {item["id"]: item for item in json.loads((FIXTURES / "markup.json").read_text(encoding="utf-8"))}
        cls.posts = load_fixture_posts()
        cls.records = {}
        nav.merge_posts(cls.records, list(cls.posts.values()), CONFIG, full_scan=True)

    def test_markup_has_78_posts(self):
        self.assertEqual(len(self.markup), 78)

    def test_all_markup_posts_are_visible_on_channel_pages(self):
        self.assertEqual(sorted(set(self.markup) - set(self.posts)), [])

    def test_automatic_rubric_matches_markup_except_named_posts(self):
        wrong = {
            post_id
            for post_id, item in self.markup.items()
            if self.records[str(post_id)]["status"] != "nav" or self.records[str(post_id)]["rubric"] != item["rubric"]
        }
        self.assertEqual(wrong, self.BY_OVERRIDE)

    def test_named_posts_are_fixed_by_overrides(self):
        for post_id in self.BY_OVERRIDE:
            override = CONFIG["overrides"].get(str(post_id))
            self.assertIsNotNone(override, post_id)
            self.assertEqual(override["rubric"], self.markup[post_id]["rubric"], post_id)

    def test_final_navigation_is_exactly_the_markup(self):
        built = nav.build_navigation(self.records, CONFIG, "vestnikkino")
        in_nav = {entry["id"]: entry["rubric"] for entries in built["entries"].values() for entry in entries}
        expected = {post_id: item["rubric"] for post_id, item in self.markup.items()}
        # посты, вышедшие после экспорта разметки (№787 и позже), в эталоне не учтены
        newer = {post_id for post_id in in_nav if post_id > max(self.markup)}
        self.assertEqual({k: v for k, v in in_nav.items() if k not in newer}, expected)

    def test_trailers_quizzes_kinoden_and_memory_stay_out_of_navigation(self):
        built = nav.build_navigation(self.records, CONFIG, "vestnikkino")
        listed = {entry["id"] for entries in built["entries"].values() for entry in entries}
        overridden = {int(key) for key in CONFIG["overrides"]}
        for post_id, record in self.records.items():
            if record["status"] == "ignored" and int(post_id) not in overridden:
                self.assertNotIn(int(post_id), listed, post_id)
        self.assertGreater(sum(built["ignored"].values()), 200)

    def test_overridden_unreadable_posts_leave_the_unparsed_list(self):
        built = nav.build_navigation(self.records, CONFIG, "vestnikkino")
        unparsed_ids = {item["id"] for item in built["unparsed"]}
        self.assertNotIn(766, unparsed_ids)
        self.assertNotIn(767, unparsed_ids)

    def test_unreadable_posts_without_override_are_flagged(self):
        config = {**CONFIG, "overrides": {}}
        built = nav.build_navigation(self.records, config, "vestnikkino")
        flagged = {item["id"] for item in built["unparsed"] if item["needs_attention"]}
        self.assertTrue({766, 767} <= flagged)

    def test_texts_match_the_approved_texts(self):
        expected = json.loads((FIXTURES / "expected_texts.json").read_text(encoding="utf-8"))
        built = nav.build_navigation(self.records, CONFIG, "vestnikkino")
        links = {}
        for index in CONFIG["indexes"]:
            groups = {rubric: built["entries"].get(rubric, []) for rubric in index["rubrics"]}
            parts = nav.render_index(index, groups, CONFIG)
            self.assertEqual(len(parts), 1, index["title"])
            self.assertEqual(parts[0], expected[index["title"]], index["title"])
            links[index["title"]] = ["ССЫЛКА_НА_ОГЛАВЛЕНИЕ"]
        self.assertEqual(nav.render_pin(CONFIG, "vestnikkino", links), expected["pin"])


class HealthPatternTests(unittest.TestCase):
    def test_navigation_warnings_reach_the_health_summary(self):
        import logging

        from digest.health import HealthCollector

        collector = HealthCollector()
        logger = logging.getLogger("cinema-digest")
        logger.addHandler(collector)
        self.addCleanup(logger.removeHandler, collector)
        logger.warning("Навигация: канал не прочитан (подряд неудачных запусков: 1)")
        logger.info("Навигация: это не предупреждение")
        self.assertEqual(collector.problems, {"навигация"})


if __name__ == "__main__":
    unittest.main()
