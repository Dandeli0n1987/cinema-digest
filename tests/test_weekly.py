"""Рубрика «Главное за неделю». Сеть не нужна."""

import datetime as dt
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from digest import weekly  # noqa: E402

SUNDAY = dt.date(2026, 11, 15)


def bot_post(date, lines, weights=None, sources=None):
    """Пост в том виде, в каком бот пишет его в архив."""
    weights = weights or [None] * len(lines)
    body = "\n".join(f"• <b>{line}</b>" for line in lines)
    return {
        "date": date,
        "url": f"https://t.me/vestnikkino/{date[-2:]}",
        "text": f"🗓 Кинодень: {date}\n\n— Новостной дайджест:\n{body}\n\n— Именинники дня:\n• Кто-то (40 лет) - «Фильм»\n",
        "news": [
            {"from": "каналы", "text": line, "weight": weight, "sources": sources or ["a"]}
            for line, weight in zip(lines, weights)
        ],
    }


class ExtractTest(unittest.TestCase):
    def test_bot_html(self):
        post = bot_post("2026-11-12", ['Вышел <a href="https://youtu.be/x">тизер</a> «Икс».', "Студия закрылась."])
        self.assertEqual(
            weekly.extract_news_lines(post["text"]),
            ['Вышел <a href="https://youtu.be/x">тизер</a> «Икс».', "Студия закрылась."],
        )

    def test_channel_html_is_cleaned(self):
        raw = ('<tg-emoji emoji-id="1"><i class="emoji"><b>🗓</b></i></tg-emoji><u>Кинодень</u>: 4 апреля<br/><br/>'
               '— Новостной дайджест:<br/>• <b>Вышел <a href="https://youtu.be/y" target="_blank">трейлер</a> «Игрек»..</b><br/>'
               '<br/>— Именинники дня:<br/>• Кто-то (40 лет) - «Фильм»')
        self.assertEqual(weekly.extract_news_lines(raw), ['Вышел <a href="https://youtu.be/y">трейлер</a> «Игрек».'])

    def test_post_without_news(self):
        self.assertEqual(weekly.extract_news_lines("🗓 Кинодень\n— Именинники дня:\n• Кто-то"), [])

    def test_real_channel_page(self):
        import backfill_archive as bf
        page = (ROOT / "tests" / "regression" / "2026-11-12" / "t.me_s_vestnikkino.html").read_text(encoding="utf-8")
        posts = [p for p in (bf.parse_post(b, "vestnikkino") for b in page.split("tgme_widget_message_wrap")[1:]) if p]
        post = next(p for p in posts if p["date"] == "2026-11-11")
        lines = weekly.extract_news_lines(post["text"])
        self.assertEqual(len(lines), len(post["news"]))
        self.assertIn('<a href="https://www.youtube.com/watch?v=', lines[0])
        self.assertNotIn("emoji", " ".join(lines))


class SelectTest(unittest.TestCase):
    def test_window_weight_and_order(self):
        posts = [
            bot_post("2026-11-08", ["Старая новость вне окна."], [9.0]),
            bot_post("2026-11-10", ["Вышел трейлер «Альфа».", "Актёр рассказал о съёмках «Беты»."], [2.5, 0.6]),
            bot_post("2026-11-14", ["Студия отменила сериал «Гамма»."], [3.1]),
        ]
        items = weekly.select_weekly(posts, SUNDAY)
        self.assertEqual([item["text"] for item in items],
                         ["Студия отменила сериал «Гамма».", "Вышел трейлер «Альфа».",
                          "Актёр рассказал о съёмках «Беты»."])

    def test_repeat_story_and_franchise_skipped(self):
        posts = [
            bot_post("2026-11-10", ["Джеймса Ганна и Питера Сафрана уволили из DC Studios."], [3.0]),
            bot_post("2026-11-11", ["Джеймс Ганн и Питер Сафран прокомментировали увольнение."], [2.9]),
            bot_post("2026-11-12", ["Вышел трейлер «Супермена»."], [2.8]),
            bot_post("2026-11-13", ["Вышел трейлер «Дельты»."], [1.0]),
        ]
        texts = [item["text"] for item in weekly.select_weekly(posts, SUNDAY)]
        self.assertEqual(texts, ["Джеймса Ганна и Питера Сафрана уволили из DC Studios.", "Вышел трейлер «Дельты»."])

    def test_backfilled_posts_use_theme_weight(self):
        posts = [bot_post("2026-11-12", ["LEGO-набор по «Интерстеллару» в разработке.",
                                         "Студия уволила главу DC."])]
        for item in posts[0]["news"]:
            item.pop("weight")
        self.assertEqual(weekly.select_weekly(posts, SUNDAY)[0]["text"], "Студия уволила главу DC.")

    def test_trailers_are_limited(self):
        """Неделя — не подборка роликов: не больше двух трейлеров."""
        posts = [bot_post("2026-11-11", [
            "Вышел трейлер «Первого».",
            "Вышел трейлер «Второго».",
            "Вышел трейлер «Третьего».",
            "Студия уволила главу DC.",
        ], [3.0, 2.9, 2.8, 1.0])]
        texts = [item["text"] for item in weekly.select_weekly(posts, SUNDAY)]
        self.assertEqual(sum("трейлер" in text.lower() for text in texts), 2)
        self.assertIn("Студия уволила главу DC.", texts)

    def test_popular_gossip_loses_to_major_event(self):
        """15.11: перепечатка шутки про «Доктора Думу» (вес 4.96) обогнала отмену фильма (1.59)."""
        posts = [
            bot_post("2026-11-13", [
                'Хью Джекман и Райан Рейнольдс пролезли в "Доктора Дума" в самом непредсказуемом месте.',
                "Брэд Питт возглавит драму «Соединитель».",
            ], [4.96, 3.04]),
            bot_post("2026-11-11", ["Фильм «Кошмар на улице Вязов» от Warner Bros отменён."]),
        ]
        # запись, восстановленная из канала: веса и источников у неё нет
        posts[1]["news"][0].pop("weight")
        posts[1]["news"][0].pop("sources")
        texts = [item["text"] for item in weekly.select_weekly(posts, SUNDAY)]
        self.assertEqual(texts[0], "Фильм «Кошмар на улице Вязов» от Warner Bros отменён.")

    def test_critics_score_is_not_top_news(self):
        """«50% на Rotten Tomatoes» — мнение, а не главное событие недели."""
        posts = [bot_post("2026-11-13", [
            "Критики опубликовали рецензии на «Скрудж»: 50% на Rotten Tomatoes.",
            "Студия Pixar представила дебютный трейлер мультфильма «Девять жизней кота Нерона».",
            "Фильм «Омега» собрал 40 млн долларов в первый уикенд.",
            "Студия отменила сериал «Гамма».",
        ])]
        texts = [item["text"] for item in weekly.select_weekly(posts, SUNDAY)]
        self.assertEqual(texts, [
            "Студия отменила сериал «Гамма».",
            "Фильм «Омега» собрал 40 млн долларов в первый уикенд.",
            "Студия Pixar представила дебютный трейлер мультфильма «Девять жизней кота Нерона».",
        ])

    def test_build_post(self):
        items = [{"line": 'Вышел <a href="https://youtu.be/x">тизер</a>.'}]
        text = weekly.build_weekly_post(SUNDAY, items)
        self.assertTrue(text.startswith("📅 Главное за неделю: 9–15 ноября"))
        self.assertIn('• <b>Вышел <a href="https://youtu.be/x">тизер</a>.</b>', text)
        # по этим словам бот узнаёт дневной дайджест в канале
        self.assertNotIn("Кинодень", text)
        self.assertNotIn("Новостной дайджест", text)

    def test_link_added_when_line_has_none(self):
        """16.11: из четырёх пунктов недели три ушли без ссылки вовсе."""
        items = [
            {"line": "Фильм «Кошмар на улице Вязов» отменён, в работе остаётся Paramount.",
             "permalink": "https://t.me/qewbsnews/69585"},
            {"line": "Джеймса Ганна уволили с должности главы DCU.", "url": "https://t.me/vestnikkino/787"},
        ]
        text = weekly.build_weekly_post(SUNDAY, items)
        self.assertIn("(https://t.me/qewbsnews/69585)", text)
        self.assertIn("(https://t.me/vestnikkino/787)", text)
        # название в «ёлочках» остаётся на месте, ссылка идёт после него
        self.assertIn("«Кошмар на улице Вязов» (https://t.me/qewbsnews/69585) отменён", text)

    def test_existing_link_not_duplicated(self):
        items = [{"line": 'Вышел <a href="https://youtu.be/x">тизер</a>.',
                  "permalink": "https://t.me/qw/1"}]
        text = weekly.build_weekly_post(SUNDAY, items)
        self.assertEqual(text.count("https://"), 2)  # ссылка пункта и подпись канала
        self.assertNotIn("t.me/qw/1", text)

    def test_no_link_and_no_source_left_as_is(self):
        text = weekly.build_weekly_post(SUNDAY, [{"line": "Новость без источника."}])
        self.assertIn("• <b>Новость без источника.</b>", text)

    def test_weak_news_not_used_as_filler(self):
        """12.11: «LEGO-набор по „Интерстеллару“» (вес 1.0) пятым пунктом «для количества»."""
        posts = [bot_post("2026-11-12", [
            "Netflix отменил сериал «Дельта» после второго сезона.",
            "Умер режиссёр Анатолий Петров, автор «Зимнего сада».",
            "Warner Bros. уволила главу DC Studios Джона Смита.",
            "Фильм «Омега» собрал 40 млн долларов в первый уикенд.",
            "LEGO набор по фильму «Интерстеллар» в разработке.",
        ], [3.0, 2.9, 2.8, 1.5, 1.0])]
        texts = [item["text"] for item in weekly.select_weekly(posts, SUNDAY)]
        self.assertEqual(len(texts), 3)
        self.assertNotIn("LEGO набор по фильму «Интерстеллар» в разработке.", texts)
        self.assertNotIn("Умер режиссёр Анатолий Петров, автор «Зимнего сада».", texts)

    def test_first_three_kept_even_if_weak(self):
        posts = [bot_post("2026-11-12", ["Новость «А».", "Новость «Б».", "Новость «В».", "Новость «Г»."],
                          [1.0, 0.9, 0.8, 0.7])]
        self.assertEqual(len(weekly.select_weekly(posts, SUNDAY)), 3)

    def test_span_across_months(self):
        self.assertEqual(weekly.span_label(dt.date(2026, 11, 27), dt.date(2026, 12, 3)), "27 ноября – 3 декабря")

    def test_once_per_week(self):
        self.assertTrue(weekly.weekly_already_posted({"weekly_post_date": "2026-11-15"}, SUNDAY))
        self.assertFalse(weekly.weekly_already_posted({}, SUNDAY))
        # запуск, опоздавший на понедельник, не выпускает рубрику второй раз
        monday = SUNDAY + dt.timedelta(days=1)
        self.assertTrue(weekly.weekly_already_posted({"weekly_post_date": "2026-11-15"}, monday))
        # а через неделю — новый выпуск
        self.assertFalse(weekly.weekly_already_posted({"weekly_post_date": "2026-11-08"}, SUNDAY))
        self.assertFalse(weekly.weekly_already_posted({"weekly_post_date": "мусор"}, SUNDAY))

    def test_candidate_keeps_source_permalink(self):
        """Фото недели берётся из поста-источника, пермалинк должен дойти до сборки."""
        posts = [bot_post("2026-11-12", ["Вышел трейлер «Альфа»."])]
        posts[0]["news"][0]["permalink"] = "https://t.me/qw/42"
        items = weekly.select_weekly(posts, SUNDAY)
        self.assertEqual(items[0]["permalink"], "https://t.me/qw/42")


if __name__ == "__main__":
    unittest.main()
