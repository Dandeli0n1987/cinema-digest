"""Тесты отбора новостей и сборки поста.

Запуск из корня репозитория:
    python -m unittest discover -s tests -v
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
from digest import compose as compose_mod, pipeline, state as state_mod  # noqa: E402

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


def cluster(text, score, channel="a", sources=None):
    return {"text": text, "channel": channel, "sources": sources or [channel], "score": score}


class RepeatedDispatchTests(unittest.TestCase):
    def test_0953_force_cannot_resend_after_clock(self):
        cfg = make_cfg(force=True, dry_run=False)
        with mock.patch.object(state_mod, "load_state", return_value={"last_post_date": NOW.date().isoformat()}), \
                mock.patch.object(pipeline, "load_previous_news", side_effect=AssertionError("повторная сборка")), \
                mock.patch.object(pipeline, "send_to_telegram") as send:
            self.assertEqual(pipeline.run_daily(cfg, NOW), 0)
            send.assert_not_called()

    def test_force_still_allows_preview_of_today(self):
        cfg = make_cfg(force=True, dry_run=True)
        with mock.patch.object(pipeline, "already_posted", return_value=True), \
                mock.patch.object(pipeline, "load_previous_news", side_effect=StopIteration), \
                mock.patch.object(pipeline, "send_to_telegram") as send:
            with self.assertRaises(StopIteration):
                pipeline.run_daily(cfg, NOW)
            send.assert_not_called()

    def test_weekly_force_cannot_resend(self):
        cfg = make_cfg(force=True, dry_run=False)
        with mock.patch.object(pipeline, "load_state", return_value={"weekly_post_date": NOW.date().isoformat()}), \
                mock.patch.object(pipeline, "load_archive", side_effect=AssertionError("повторная сборка")):
            self.assertEqual(pipeline.run_weekly(cfg, NOW.date()), 0)


class StopWordsTest(unittest.TestCase):
    """Пункт 1: стоп-слова смотрят только первое предложение."""

    def test_real_news_pass(self):
        for text in (
            "Вышел первый трейлер «Дюны 3» Дени Вильнёва. Вместе с роликом студия показала и постер.",
            "Фильм получил умеренный успех в прокате.",
            "Погибель героя стала ключевым событием фильма.",
            "Фильм Пола Томаса Андерсона вошёл в основной конкурс Каннского фестиваля.",
            "Сиквел «Гладиатора» собрал в прокате 400 млн долларов. Первый фильм 20 лет назад получил «Оскар».",
            "Netflix запустила рекламную кампанию финального сезона «Очень странных дел».",
            "Warner Bros. объявила о кадровых перестановках: студию покинул глава производства.",
        ):
            with self.subTest(text=text[:40]):
                self.assertIsNone(m.stop_word_reason(text))

    def test_death_reports_are_skipped(self):
        for text in (
            "Майкл Кейн умер.",
            "Майкл Кейн скончался.",
            "Актёр погиб.",
        ):
            with self.subTest(text=text):
                self.assertIsNotNone(m.stop_word_reason(text))
                self.assertEqual(m.significance_factor(text), m.NEUTRAL_THEME)

    def test_junk_still_skipped(self):
        for text in (
            "Конкурс! Разыгрываем билеты на премьеру «Дюны». Условия в комментариях.",
            "Мерч по «Дэдпулу» поступил в продажу.",
            "Кинопоиск подготовил фильмы на выходные. Реклама. ООО Ромашка, erid: 2VtzqvXyz",
            "В этот день вышел «Терминатор 2».",
        ):
            with self.subTest(text=text[:40]):
                self.assertIsNotNone(m.stop_word_reason(text))


class StillsAndTrailersTest(unittest.TestCase):
    """Пункт 2: кадр — минор, а в кластере трейлер вытесняет кадр."""

    def test_still_is_minor_not_skipped(self):
        text = "Первый кадр из «Одиссеи» Кристофера Нолана опубликовал журнал Empire."
        self.assertIsNone(m.stop_word_reason(text))
        self.assertEqual(m.significance_factor(text), m.MINOR_THEME)

    def test_trailer_represents_cluster(self):
        still = {
            "text": "Первый кадр из «Одиссеи» Кристофера Нолана: Мэтт Дэймон, Том Холланд и Энн Хэтэуэй на съёмочной площадке Universal Pictures.",
            "channel": "a", "relative": 3.0, "views": 9000, "age_hours": 2,
        }
        trailer = {
            "text": "Вышел трейлер «Одиссеи» Кристофера Нолана с Мэттом Дэймоном.",
            "channel": "b", "relative": 1.0, "views": 1000, "age_hours": 1,
        }
        clusters = m.cluster_stories([still, trailer])
        self.assertEqual(len(clusters), 1)
        self.assertIn("трейлер", clusters[0]["text"])
        # Подтверждение с убывающей отдачей: 3.0 + 0.25 × 1.0 = 3.25,
        # а не сумма 4.0 (перепечатка не удваивает вес).
        self.assertAlmostEqual(clusters[0]["score"], 3.25)


class ThemeTest(unittest.TestCase):
    """Пункты 3–4: «снимет» не минор, сокращения не рвут предложение."""

    def test_will_shoot_is_not_minor(self):
        self.assertEqual(
            m.significance_factor("Кристофер Нолан снимет новый фильм для Universal."),
            m.NEUTRAL_THEME,
        )
        self.assertEqual(
            m.significance_factor("Опубликованы первые снимки со съёмок «Бэтмена 2»."),
            m.MINOR_THEME,
        )

    def test_abbreviation_keeps_lead(self):
        text = "Warner Bros. Discovery уволила главу DC Studios Джеймса Ганна. Причины не называются."
        self.assertTrue(m.lead_sentence(text).startswith("Warner Bros. Discovery уволила"))
        self.assertEqual(m.significance_factor(text), m.MAJOR_THEME)
        self.assertEqual(
            m.fallback_news_sentence(text),
            "Warner Bros. Discovery уволила главу DC Studios Джеймса Ганна. Причины не называются.",
        )

    def test_lowercase_after_mark_is_not_end(self):
        text = "Фильм «Мама!» снял Даррен Аронофски. Второе предложение."
        self.assertEqual(m.lead_sentence(text), "Фильм «Мама!» снял Даррен Аронофски.")
        self.assertEqual(m.lead_sentence("Майкл Дж. Фокс вернётся в кино. Да."),
                         "Майкл Дж. Фокс вернётся в кино.")


class RankingTest(unittest.TestCase):
    """Пункты 11–16."""

    def test_age_adjustment(self):
        fresh = m.age_adjusted_views(2000, 2)     # 2 ч: набрал треть
        old = m.age_adjusted_views(5000, 20)      # 20 ч: набрал 5/6
        self.assertGreater(fresh, old * 0.9)
        # Моложе часа не раздуваем больше, чем как часовой.
        self.assertEqual(m.age_adjusted_views(100, 0.1), m.age_adjusted_views(100, 1))

    def test_window_default(self):
        self.assertEqual(m.DEFAULT_NEWS_MAX_AGE_HOURS, 36)

    def test_no_double_bonus_for_sources(self):
        one = cluster("Студия отменила сериал «Икс».", 2.0, sources=["a", "b"])
        self.assertAlmostEqual(m.cluster_weight(one), 2.0 * m.MAJOR_THEME)

    def test_strong_minor_beats_weak_neutral(self):
        casting = cluster("Аарон Тейлор-Джонсон сыграет Джеймса Бонда, объявила Amazon.", 6.0,
                          sources=["a", "b"])
        weak = cluster("Онлайн-кинотеатр обновил раздел с подборками фильмов.", 0.2, channel="b")
        picked = m.select_top_clusters([weak, casting], 1)
        self.assertIs(picked[0], casting)

    def test_ordinary_trailer_beats_viral_casting(self):
        casting = cluster("Джейкоб Элорди сыграет Хитклиффа в новой экранизации.", 3.0)
        trailer = cluster("Вышел трейлер фильма «Чернила».", 1.1, channel="b")
        self.assertIs(m.select_top_clusters([casting, trailer], 1)[0], trailer)

    def test_quality_threshold_for_third_slot(self):
        clusters = [
            cluster("Студия отменила сериал «Икс».", 2.0, channel="a"),
            cluster("Вышел трейлер «Игрек».", 0.3, channel="b"),
            cluster("Съёмки «Зет» стартовали в Праге.", 0.5, channel="c"),
        ]
        picked = m.select_top_clusters(clusters, 3, min_weight=0.6, min_count=2)
        self.assertEqual(len(picked), 2)
        picked = m.select_top_clusters(clusters, 3, min_weight=0.1, min_count=2)
        self.assertEqual(len(picked), 3)

    def test_actor_wish_is_opinion(self):
        self.assertEqual(
            m.significance_factor("Энтони Маки хочет ещё один сольный фильм про Капитана Америка."),
            m.MINOR_THEME,
        )

    def test_opinion_needs_trailer_weight_and_fills_no_minimum(self):
        strong = cluster("Студия отменила сериал «Икс».", 2.0, channel="a")
        strong2 = cluster("Вышел трейлер «Игрек».", 3.0, channel="b")
        # 4.1 × 0.5 = 2.05 ≥ OPINION_MIN_WEIGHT — мнение проходит как дополнение.
        hot = cluster("Актёр хочет ещё один сольный фильм.", 4.1, channel="c")
        picked = m.select_top_clusters([strong, strong2, hot], 3, min_weight=0.6, min_count=3)
        self.assertEqual(picked[2]["text"], hot["text"])
        # 2.0 × 0.5 = 1.0 < 1.4 — не заполняет минимум: пост в 2 новости лучше,
        # чем третий пункт «актёр что-то хочет» (отзыв 14.11).
        mild = cluster("Актёр хочет ещё один сольный фильм.", 2.0, channel="c")
        picked = m.select_top_clusters([strong, strong2, mild], 3, min_weight=0.6, min_count=3)
        self.assertEqual(len(picked), 2)

    def test_page_median_used(self):
        html_page = "".join(
            f'<div class="tgme_widget_message_wrap"><div class="tgme_widget_message" data-post="test/{index}">'
            f'<div class="tgme_widget_message_text js">'
            f'{text}</div><span class="tgme_widget_message_views">{views}</span>'
            f'<time datetime="{(dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=age)).isoformat()}"></time>'
            f'</div></div>'
            for index, (text, views, age) in enumerate((
                ("Студия Warner Bros. отменила сериал «Икс» после первого сезона, сообщает Deadline.", "1.2K", 3),
                ("Старый пост про кино, который уже не попадает в окно свежести канала.", "4K", 60),
                ("Ещё один старый пост про кино, который уже не попадает в окно свежести.", "4K", 70),
                ("И третий старый пост про сериал, который тоже давно вне окна свежести.", "4K", 80),
            ), 1)
        )
        response = mock.Mock(text=html_page)
        response.raise_for_status = mock.Mock()
        now = dt.datetime.now(dt.timezone.utc)
        with mock.patch.object(m.SESSION, "get", return_value=response):
            posts, stats = m.fetch_channel_posts(
                make_cfg(), "https://t.me/s/test", now, now - dt.timedelta(hours=36)
            )
        self.assertEqual(len(posts), 1)
        self.assertEqual(stats["_baseline_posts"], 4)
        self.assertGreater(stats["_baseline"], posts[0]["adjusted"] * 0.9)
        # Пермалинк поста-источника: без него новость без внешней ссылки
        # уходила в пост без единой ссылки.
        self.assertEqual(posts[0]["permalink"], "https://t.me/test/1")


class PreviousDigestTest(unittest.TestCase):
    """Прошлый кинодень берётся из канала, с ручными правками и ссылками."""

    PAGE = (
        '<div class="tgme_widget_message_wrap"><time datetime="2026-11-10T07:01:00+00:00"></time>'
        '<div class="tgme_widget_message_text js">🗓 Кинодень: 10 ноября 2026<br/><br/>'
        '— Новостной дайджест:<br/>• <b>Новость, которую поправили руками в канале.</b><br/>'
        '• <b>Вышел <a href="https://youtu.be/abc">трейлер</a> «Одиссеи» Нолана.</b><br/><br/>'
        '— Именинники дня:<br/>• Кто-то<br/>📰 <a href="https://t.me/vestnikkino">Киновестник</a>'
        '</div></div>'
        '<div class="tgme_widget_message_wrap"><time datetime="2026-11-11T07:01:00+00:00"></time>'
        '<div class="tgme_widget_message_text js">— Новостной дайджест:<br/>'
        '• <b>Сегодняшняя новость, её не берём.</b></div></div>'
    )

    def test_channel_first_with_links(self):
        response = mock.Mock(text=self.PAGE)
        response.raise_for_status = mock.Mock()
        with mock.patch.object(m.SESSION, "get", return_value=response), \
                mock.patch.object(state_mod, "load_state", return_value={"last_news": ["из state"]}):
            news = m.load_previous_news(make_cfg(), NOW.date())
        self.assertEqual(news[0], "Новость, которую поправили руками в канале.")
        self.assertIn("(https://youtu.be/abc)", news[1])
        self.assertEqual(len(news), 2)

    def test_state_is_fallback(self):
        with mock.patch.object(m.SESSION, "get", side_effect=OSError("offline")), \
                mock.patch.object(state_mod, "load_state", return_value={"last_news": ["из state"]}):
            self.assertEqual(m.load_previous_news(make_cfg(), NOW.date()), ["из state"])

    def test_today_state_is_not_previous_day(self):
        """last_news от сегодняшнего --force-прогона — не прошлый кинодень."""
        today = NOW.date().isoformat()
        with mock.patch.object(m.SESSION, "get", side_effect=OSError("offline")), \
                mock.patch.object(
                    state_mod,
                    "load_state",
                    return_value={"last_news": ["сегодняшняя"], "last_news_date": today},
                ):
            self.assertEqual(m.load_previous_news(make_cfg(), NOW.date()), [])


class ThemeFeedbackTest(unittest.TestCase):
    """Отзыв автора на пост 12.11 (повторный запуск)."""

    def test_someone_defends_someone_is_minor(self):
        text = "Фрэнк Грилло вступился за Джеймса Ганна и Питера Сафрана после их ухода из DC."
        self.assertEqual(m.significance_factor(text), m.MINOR_THEME)

    def test_critics_reception_weighs_like_trailer(self):
        text = "«Как ограбить банк» Дэвида Литча получил 53% на Rotten Tomatoes и 53 балла на Metacritic."
        self.assertEqual(m.significance_factor(text), m.TRAILER_THEME)

    def test_box_office_weighs_like_trailer(self):
        text = "«Годзилла: Минус ноль» заработала 14,5 млн долларов в первый день проката."
        self.assertEqual(m.significance_factor(text), m.TRAILER_THEME)

    def test_another_trailer_is_minor(self):
        text = "Для «Оружейного барона 2» с Николасом Кейджем выпустили новый тизер."
        self.assertEqual(m.significance_factor(text), m.MINOR_THEME)

    def test_first_and_final_trailers_stay(self):
        self.assertEqual(m.significance_factor("Трейлер «Вершины» — нового фильма Юрия Быкова."), m.TRAILER_THEME)
        self.assertEqual(m.significance_factor("Вышел финальный трейлер «Бегущего по лезвию 2099»."), m.TRAILER_THEME)

    def test_director_trailer_stays_even_if_not_first(self):
        self.assertEqual(m.significance_factor("Вышел новый трейлер «Дюны 3» Дени Вильнёва."), m.TRAILER_THEME)

    def test_accusation_is_opinion_even_with_major_word(self):
        """Вечер 12.11: «Лоуренс обвинил Ганна в заморозках» — «заморозка» давала мажор 1.6."""
        text = ("Режиссер Фрэнсис Лоуренс, который был приписан к сиквелу «Константина» с Киану Ривзом, "
                "обвинил Джеймса Ганна в постоянных заморозках «Константина 2».")
        self.assertEqual(m.significance_factor(text), m.MINOR_THEME)
        # а суд и скандал (мн. ч. «обвинили в») остаются мажором
        self.assertEqual(m.significance_factor("Продюсера обвинили в мошенничестве, против него подан иск."),
                         m.MAJOR_THEME)

    def test_opinion_verbs_cover_common_inflections(self):
        for text in (
            "Энни Хэтэуэй оценила провал нового фильма.",
            "Студия заявила, что сериал отменят.",
            "Актриса считала увольнение режиссёра ошибкой.",
            "Актриса полагала, что фильм провалится.",
            "Актриса думала, что сериал отменят.",
            "Продюсерша просила не увольнять режиссёра.",
            "Актриса надеялась, что сериал не провалится.",
            "Актриса хотела, чтобы сериал отменили.",
            "Актриса мечтала о сиквеле после провала фильма.",
        ):
            with self.subTest(text=text):
                self.assertEqual(m.significance_factor(text), m.MINOR_THEME)

    def test_caps_heading_is_not_a_fact(self):
        text = "ВОТ И НОВЫЙ ПРОВАЛ: новый трейлер фильма «Дети крови и костей» с новым актёрским составом."
        self.assertEqual(m.significance_factor(text), m.MINOR_THEME)
        self.assertEqual(m.significance_factor("ЖДЁМ В СЕТИ: «Диггер» завершает прокат, убытки свыше $250 млн."),
                         m.MAJOR_THEME)

    def test_repeat_trailer_detected_by_any_retelling(self):
        self.assertTrue(m.is_repeat_trailer("Динозавр Кейдж во втором тизере «Оружейного барона 2»."))
        self.assertFalse(m.is_repeat_trailer("Николас Кейдж против Билла Скарсгарда в трейлере «Оружейного барона 2»."))

    def test_small_cartoon_trailer_is_neutral(self):
        """Вечер 12.11: «Три богатыря и гуси-лебеди» весил как трейлер большого фильма."""
        self.assertEqual(m.significance_factor("Трейлер мультфильма «Три богатыря и гуси-лебеди»."),
                         m.NEUTRAL_THEME)
        self.assertEqual(m.significance_factor("Трейлер мультфильма Pixar «Хоппер»."), m.TRAILER_THEME)

    def test_dubbed_trailer_is_not_new(self):
        self.assertEqual(m.significance_factor("Хавьер Бардем и Пенелопа Крус в дублированном трейлере «Бункера»."),
                         m.MINOR_THEME)
        self.assertEqual(m.significance_factor("Трейлер «Бункера» в русском дубляже."), m.MINOR_THEME)

    def test_recent_news_week_window(self):
        records = [
            {"date": "2026-11-04", "news": [{"text": "слишком старая"}]},
            {"date": "2026-11-06", "news": [{"text": "неделю назад"}],
             "channel": {"news": [{"text": "версия канала"}]}},
            {"date": "2026-11-12", "news": [{"text": "сегодняшняя"}]},
        ]
        self.assertEqual(m.recent_news(records, dt.date(2026, 11, 12)), ["неделю назад", "версия канала"])


class ForecastAndMergeTest(unittest.TestCase):
    """Снимок 12.11: прогноз — не провал, подпись канала не склеивает истории."""

    def test_forecast_is_minor(self):
        text = "«Клэйфейс» все-таки не окупится в прокате, пишет Variety."
        self.assertEqual(m.significance_factor(text), m.MINOR_THEME)

    def test_real_flop_stays_major(self):
        text = "«Клэйфейс» провалился в прокате и не окупился, пишет Variety."
        self.assertEqual(m.significance_factor(text), m.MAJOR_THEME)

    def test_denial_is_neutral(self):
        text = "Крис Кантвелл отрицает, что сериал «Фонари» был отменён."
        self.assertEqual(m.significance_factor(text), m.NEUTRAL_THEME)

    def test_signature_stripped(self):
        text = "Тизер финала «Эмили в Париже». 🗞 Подписаться на Новости (https://t.me/+UpSlRMbhCTBkODUy)"
        self.assertEqual(m.strip_channel_signature(text), "Тизер финала «Эмили в Париже».")

    def test_telegram_invite_is_not_story_key(self):
        self.assertEqual(m.canonical_url("https://t.me/+UpSlRMbhCTBkODUy"), "")
        self.assertEqual(m.canonical_url("https://t.me/kinopoisk_soon"), "")
        self.assertEqual(m.canonical_url("https://t.me/kinopoisk_soon/123"), "t.me/kinopoisk_soon/123")

    def post(self, text, channel, relative=1.0):
        return {"text": text, "channel": channel, "relative": relative, "adjusted": relative, "views": 1000,
                "age_hours": 5.0}

    def test_unrelated_posts_with_same_invite_not_merged(self):
        invite = " (https://t.me/+UpSlRMbhCTBkODUy)"
        posts = [
            self.post("Третий сезон сериала «Кольца власти» начал выходить." + invite, "kp"),
            self.post("Сегодня 108-летие отмечает Бенджамин Баттон." + invite, "kp"),
        ]
        self.assertEqual(len(m.cluster_stories(posts)), 2)

    def test_same_title_trailers_merged(self):
        posts = [
            self.post("Тизер (https://youtu.be/x) финала «Эмили в Париже». Шестой сезон стартует 24 декабря.",
                      "kp", 1.1),
            self.post("Тизер финального сезона сериала «Эмили в Париже».", "qw", 1.0),
        ]
        clusters = m.cluster_stories(posts)
        self.assertEqual(len(clusters), 1)
        # 1.1 + 0.25 × 1.0 = 1.35: два канала подтверждают историю,
        # но второй не удваивает рейтинг.
        self.assertAlmostEqual(clusters[0]["score"], 1.35)

    def test_shared_story_does_not_use_channel_quota(self):
        shared = cluster("Вышел тизер финала «Эмили в Париже».", 2.0, channel="a", sources=["a", "b"])
        bank = cluster("«Как ограбить банк» получил 53% на Rotten Tomatoes.", 1.8, channel="a",
                       sources=["a", "b"])
        baron = cluster("Вышел первый трейлер «Гаммы».", 1.0, channel="a")
        other = cluster("Сайт AMC рухнул из-за наплыва зрителей.", 0.9, channel="b")
        picked = m.select_top_clusters([shared, bank, baron, other], 3)
        self.assertIn(baron, picked)


class LinksTest(unittest.TestCase):
    """Ссылки ведут только на первоисточник, а не на перепечатку."""

    def post(self, text, channel, relative=1.0):
        return {"text": text, "channel": channel, "relative": relative, "adjusted": relative,
                "views": 1000, "age_hours": 5.0}

    def test_rss_republisher_link_is_not_used_for_news(self):
        """film.ru и intermedia перепечатывают новости — в обычной новости их нет."""
        a = self.post("Студия закрылась без объяснений.", "film.ru", 1.0)
        a["link"] = "https://www.film.ru/news/closed"
        origin = {}
        text = m.borrow_link(a, [a], origin)
        self.assertNotIn("film.ru", text)
        self.assertEqual(origin["link"], "нет ссылки на первоисточник")

    def test_trailer_from_republisher_gets_article_link(self):
        """У ролика ссылка должна быть: решение автора 18.11.

        «Прайм-тайм» пришёл из film.ru и intermedia — прямого адреса ролика нет,
        поэтому ставим статью, где он лежит, а не оставляем новость без ссылки.
        """
        a = self.post("Русский трейлер «Прайм-тайма» с Робертом Паттинсоном.", "film.ru")
        a["link"] = "https://www.film.ru/news/russkiy-treyler-praym-tayma"
        origin = {}
        text = m.borrow_link(a, [a], origin)
        self.assertIn("film.ru/news/russkiy-treyler-praym-tayma", text)
        self.assertEqual(origin["link"], "статья с роликом, адрес статьи film.ru")

    def test_trailer_prefers_youtube_over_article(self):
        """«Эмили в Париже»: статья film.ru есть, но ролик на YouTube у Кинопоиска важнее."""
        a = self.post("Первый трейлер финальной «Эмили в Париже». Netflix показал тизер.", "film.ru")
        a["link"] = "https://www.film.ru/news/emily"
        b = self.post("Тизер (https://www.youtube.com/watch?v=-t8LxYQrj70) финала «Эмили в Париже».",
                      "kinopoisk_soon")
        self.assertIn("(https://www.youtube.com/watch?v=-t8LxYQrj70)", m.borrow_link(a, [a, b]))

    def test_primary_source_link_kept(self):
        a = self.post("«Скрудж» дебютировал в мировом прокате с 42 млн долларов.", "kp")
        a["link"] = "https://variety.com/x/ebenezer-box-office"
        origin = {}
        self.assertIn("variety.com/x/ebenezer-box-office", m.borrow_link(a, [a], origin))
        self.assertEqual(origin["link"], "первоисточник, адрес статьи kp")

    def test_telegram_link_field_ignored(self):
        a = self.post("Вышел трейлер «Икс».", "rss")
        a["link"] = "https://t.me/+invite"
        self.assertEqual(m.borrow_link(a, [a]), "Вышел трейлер «Икс».")

    def test_permalink_not_used_when_no_article(self):
        """Ссылка на канал-перепечатку в пост не ставится: лучше без ссылки."""
        a = self.post("Студия закрылась без объяснений.", "qw")
        a["permalink"] = "https://t.me/qw/42"
        self.assertEqual(
            m.borrow_link(a, [a]),
            "Студия закрылась без объяснений.",
        )

    def test_title_page_link_used_for_trailer(self):
        """18.11: у тизера «Голицына» в посте была только страница Кинопоиска.

        Ролик ушёл без ссылки, хотя смотреть его можно было по этой ссылке.
        """
        a = self.post(
            "Данила Козловский в тизере (https://www.kinopoisk.ru/series/13159704/) "
            "исторического сериала «Голицын».",
            "kinopoisk_soon",
        )
        origin = {}
        text = m.borrow_link(a, [a], origin)
        self.assertIn("kinopoisk.ru/series/13159704", text)
        self.assertEqual(origin["link"], "страница тайтла, из текста kinopoisk_soon")

    def test_video_without_links_is_not_selected(self):
        """Ролик без ссылки не выпускаем: смотреть негде, а важный нашёл бы ссылку."""
        trailer = {
            "text": "Тизер «Голицына». Данила Козловский в исторической драме.",
            "channel": "kp",
            "sources": ["kp"],
            "score": 3.0,
            "posts": [self.post("Тизер «Голицына». Данила Козловский в исторической драме.", "kp")],
        }
        other = {
            "text": "Студия отменила сериал «Икс».",
            "channel": "a",
            "sources": ["a"],
            "score": 2.0,
        }
        self.assertEqual([c["text"] for c in m.select_top_clusters([trailer, other], 3)], [other["text"]])

    def test_video_with_title_page_link_is_selected(self):
        """Ссылка на страницу тайтла — уже ссылка: тизер в пост идёт."""
        post = self.post(
            "Данила Козловский в тизере (https://www.kinopoisk.ru/series/13159704/) «Голицына».",
            "kp",
        )
        trailer = {
            "text": post["text"],
            "channel": "kp",
            "sources": ["kp"],
            "score": 3.0,
            "posts": [post],
        }
        self.assertEqual(
            [c["text"] for c in m.select_top_clusters([trailer], 3)], [post["text"]]
        )

    def test_news_without_links_stays_unlinked(self):
        """Обычная новость без первоисточника — без ссылки (не на канал)."""
        a = self.post("Сёстры Вачовски хотят вернуть права на «Матрицу».", "qewbsnews")
        a["permalink"] = "https://t.me/qewbsnews/12"
        self.assertNotIn("t.me", m.borrow_link(a, [a]))

    def test_primary_article_beats_telegram_permalink(self):
        a = self.post("Тизер «Эмили».", "deadline")
        a["link"] = "https://deadline.com/x/emily"
        b = self.post("Тизер «Эмили» вышел.", "qw")
        b["permalink"] = "https://t.me/qw/42"
        text = m.borrow_link(a, [a, b])
        self.assertIn("deadline.com/x/emily", text)
        self.assertNotIn("t.me/qw/42", text)

    def test_cluster_keeps_source_permalink(self):
        posts = [
            self.post("Тизер финального сезона «Эмили в Париже».", "qw", 1.2),
            self.post("Тизер (https://youtu.be/abc) финала «Эмили в Париже». Шестой сезон.",
                      "kp", 1.0),
        ]
        posts[0]["permalink"] = "https://t.me/qw/42"
        posts[1]["permalink"] = "https://t.me/kp/7"
        cluster = m.cluster_stories(posts)[0]
        # Представитель — пересказ со ссылкой на ролик: по нему берётся и фото.
        self.assertEqual(cluster["channel"], "kp")
        self.assertEqual(cluster["permalink"], "https://t.me/kp/7")
        self.assertIn("youtu.be/abc", cluster["text"])

    def test_representative_borrows_link(self):
        posts = [
            self.post("Тизер финального сезона сериала «Эмили в Париже».", "qw", 1.2),
            self.post("Сериал «Эмили в Париже» завершится шестым сезоном (https://youtu.be/abc).",
                      "kp", 1.0),
        ]
        cluster = m.cluster_stories(posts)[0]
        self.assertEqual(cluster["channel"], "qw")
        self.assertIn("Тизер (https://youtu.be/abc) финального", cluster["text"])

    def test_duplicate_with_youtube_wins_over_newer_without_link(self):
        """Иначе 16.11 у «Гарри Поттера» пропадал прямой адрес ролика."""
        with_link = self.post("Первый отрывок из «Гарри Поттера» (https://youtu.be/lUNa).", "kp")
        without = self.post("Первый отрывок из «Гарри Поттера» по книгам Роулинг.", "kp")
        without["views"] = 10_000
        self.assertGreater(m.post_value(with_link), m.post_value(without))

    def test_attach_link_after_title_when_no_trailer_word(self):
        text = m.attach_link("Сериал «Фонари» продлили на второй сезон.", "https://variety.com/x")
        self.assertEqual(text, "Сериал «Фонари» (https://variety.com/x) продлили на второй сезон.")

    def test_model_dropped_link_is_restored(self):
        source = "Для «Оружейного барона 2» выпустили новый тизер (https://www.youtube.com/watch?v=3H)."
        line = m.ensure_news_link("Вышел новый тизер «Оружейного барона 2».", source)
        self.assertEqual(
            line, 'Вышел новый <a href="https://www.youtube.com/watch?v=3H">тизер</a> «Оружейного барона 2».'
        )

    def test_link_kept_when_model_set_it(self):
        line = 'Вышел <a href="https://youtu.be/x">тизер</a>.'
        self.assertEqual(m.ensure_news_link(line, "Вышел тизер (https://youtu.be/x)."), line)

    def test_no_link_in_source_no_change(self):
        self.assertEqual(m.ensure_news_link("Вышел тизер.", "Вышел тизер."), "Вышел тизер.")

    def test_two_word_label_kept_whole(self):
        source = "Фильм получил 53% на Rotten Tomatoes (https://rt.com/m/x)."
        self.assertIn('<a href="https://rt.com/m/x">Rotten Tomatoes</a>', m.fallback_news_sentence(source))
        line = m.ensure_news_link("Фильм провалился на Rotten Tomatoes.", source)
        self.assertIn('<a href="https://rt.com/m/x">Rotten Tomatoes</a>', line)

    def test_title_label_matched_in_any_case(self):
        source = "Критики разгромили «Как ограбить банк» (https://rt.com/m/x): 53%."
        line = m.ensure_news_link("Фильм «Как ограбить банк» получил низкие оценки.", source)
        self.assertIn('<a href="https://rt.com/m/x">«Как ограбить банк»</a>', line)

    def test_pixar_trailer_link_restored(self):
        """14.11: пост про Pixar ушёл в канал без ссылки на kg-portal."""
        source = (
            "Итальянского котика постоянно убивают в трейлере "
            "(https://kg-portal.ru/comments/135766-devjat-zhiznej-kota-nerona-trejler/) "
            'мультфильма "Девять жизней кота Нерона". В ролике итальянского котика убивают.'
        )
        line = m.ensure_news_link(
            "Студия Pixar представила дебютный трейлер мультфильма «Девять жизней кота Нерона». "
            "Сюжет анимационной ленты частично раскрыт в ее названии.",
            source,
        )
        self.assertIn(
            '<a href="https://kg-portal.ru/comments/135766-devjat-zhiznej-kota-nerona-trejler/">'
            "трейлер</a>",
            line,
        )

    def test_bare_url_in_source_is_used(self):
        source = "Вышел трейлер «Одиссеи» Кристофера Нолана. https://variety.com/x"
        line = m.ensure_news_link("Вышел трейлер «Одиссеи».", source)
        self.assertIn('<a href="https://variety.com/x">трейлер</a>', line)

    def test_link_appended_when_no_anchor(self):
        line = m.ensure_news_link("Съёмки начнутся в январе.", "Подробности: https://variety.com/y")
        self.assertIn('<a href="https://variety.com/y">источник</a>', line)

    def test_link_matching_sentence_wins(self):
        source = (
            "Кассовые отчёты (https://a.example/x) за выходные. "
            "Трейлер (https://b.example/y) посмотрели 5 млн раз."
        )
        line = m.ensure_news_link("Вышел трейлер фильма.", source)
        self.assertIn('<a href="https://b.example/y">трейлер</a>', line)

    def test_lost_link_is_reported(self):
        self.assertEqual(
            m.news_link_gaps(["Строка без ссылки."], ["Текст (https://a.example/x)."]), [1]
        )
        self.assertEqual(
            m.news_link_gaps(
                ['Текст <a href="https://a.example/x">x</a>.'], ["Текст (https://a.example/x)."]
            ),
            [],
        )


class AlreadyPostedTest(unittest.TestCase):
    """Защита от дубля: state.json, а если он потерялся — сам канал."""

    def page_response(self):
        response = mock.Mock(text=PreviousDigestTest.PAGE)
        response.raise_for_status = mock.Mock()
        return response

    def test_state_is_enough(self):
        with mock.patch.object(state_mod, "load_state", return_value={"last_post_date": "2026-11-11"}), \
                mock.patch.object(m.SESSION, "get", side_effect=AssertionError("сеть не нужна")):
            self.assertTrue(m.already_posted(make_cfg(), NOW.date()))

    def test_channel_when_state_lost(self):
        with mock.patch.object(state_mod, "load_state", return_value={}), \
                mock.patch.object(m.SESSION, "get", return_value=self.page_response()):
            self.assertTrue(m.already_posted(make_cfg(), NOW.date()))

    def test_yesterday_post_is_not_today(self):
        with mock.patch.object(state_mod, "load_state", return_value={}), \
                mock.patch.object(m.SESSION, "get", return_value=self.page_response()):
            self.assertFalse(m.already_posted(make_cfg(), dt.date(2026, 11, 12)))

    def test_channel_offline_means_post(self):
        with mock.patch.object(state_mod, "load_state", return_value={}), \
                mock.patch.object(m.SESSION, "get", side_effect=OSError("offline")):
            self.assertFalse(m.already_posted(make_cfg(), NOW.date()))


class GeminiOrderTest(unittest.TestCase):
    """Медленная или исчерпанная модель — сразу следующая, без повторов."""

    def ok(self, text):
        response = mock.Mock(status_code=200, headers={})
        response.json.return_value = {"candidates": [{"content": {"parts": [{"text": text}]}}]}
        return response

    def run_models(self, responses):
        calls = []

        def fake_post(url, **kwargs):
            calls.append(url.split("/models/")[1].split(":")[0])
            result = responses[len(calls) - 1]
            if isinstance(result, Exception):
                raise result
            return result

        cfg = make_cfg(models=("a", "b", "c"))
        with mock.patch.object(compose_mod.llm, "post_request", side_effect=fake_post), \
                mock.patch.object(compose_mod.llm.time, "sleep"):
            text = compose_mod.call_gemini(cfg, "prompt")
        return text, calls

    def test_timeout_moves_to_next_model(self):
        text, calls = self.run_models([RuntimeError("Сетевая ошибка: ReadTimeout"), self.ok("1. Да.")])
        self.assertEqual(text, "1. Да.")
        self.assertEqual(calls, ["a", "b"])

    def test_quota_moves_to_next_model(self):
        quota = mock.Mock(status_code=429, headers={})
        text, calls = self.run_models([quota, self.ok("1. Да.")])
        self.assertEqual(calls, ["a", "b"])

    def test_lite_models_first_by_default(self):
        self.assertTrue(m.DEFAULT_MODELS[0].endswith("flash-lite"))

    def test_runtime_error_text_in_log(self):
        self.assertEqual(m.describe_error(RuntimeError("Сетевая ошибка: ReadTimeout")),
                         "Сетевая ошибка: ReadTimeout")


class RewriteQualityTest(unittest.TestCase):
    """Отзыв на пересказы 12.11: «Джордан выпустил трейлер», «Диггер завершает прокат»."""

    DIGGER = ("ЖДЁМ В СЕТИ: «Диггер» завершает прокат всего лишь спустя полтора месяца в прокате после "
              "премьеры Мировые сборы фильма составили $50 млн, а убытки составят свыше $250 млн.")

    def test_lost_key_figure_rejected(self):
        line, problems = compose_mod.check_news_sentence(
            "«Диггер» завершает прокат спустя полтора месяца после премьеры.", self.DIGGER)
        self.assertIsNone(line)
        self.assertTrue(any("главная цифра" in p for p in problems))

    def test_key_figure_kept_passes(self):
        line, problems = compose_mod.check_news_sentence(
            "«Диггер» провалился: при сборах $50 млн убытки превысят $250 млн.", self.DIGGER)
        self.assertEqual(problems, [])

    def test_key_figures_only_money_and_scores(self):
        self.assertEqual(compose_mod.key_figures("Ремейк фильма 1999 года выйдет 24 декабря."), set())
        self.assertEqual(compose_mod.key_figures("Фильм получил 53% на Rotten Tomatoes."), {"53"})

    def test_two_sentences_pass_three_rejected(self):
        source = ("«Диггер» провалился: при сборах $50 млн убытки превысят $250 млн."
                  " Студия ищет причины.")
        line, problems = compose_mod.check_news_sentence(
            "«Диггер» провалился: при сборах $50 млн убытки превысят $250 млн."
            " Студия ищет причины.", source)
        self.assertIsNotNone(line)
        self.assertEqual(problems, [])
        line, problems = compose_mod.check_news_sentence(
            "«Диггер» провалился. При сборах $50 млн убытки превысят $250 млн."
            " Студия ищет причины. Обсуждение продолжается.", source)
        self.assertIsNone(line)
        self.assertTrue(any("предложений" in p for p in problems))

    def test_prompt_has_style_rules_and_examples(self):
        prompt = m.build_prompt(["новость"])
        self.assertIn("Трейлеры выпускают студии, а не актёры", prompt)
        self.assertIn("главную цифру оставь", prompt)
        self.assertIn("одно предложение", prompt)
        self.assertIn("ОБРАЗЦЫ", prompt)


class GenerationTest(unittest.TestCase):
    """Пункты 20–21: модель пишет только новости, проверяется каждая строка."""

    SOURCES = [
        "Warner Bros. отменила сиквел «Бэтмена» за 200 млн долларов. Подробности (https://variety.com/x).",
        "Вышел трейлер «Одиссеи» Кристофера Нолана.",
    ]
    PEOPLE = [{"name": "Леонардо ДиКаприо", "age": 52, "role": "", "movies": "«Титаник»"}]

    def test_good_answer(self):
        answer = (
            "Вот пересказ:\n"
            '1. Warner Bros. отменила сиквел «Бэтмена» за 200 млн долларов, <a href="https://variety.com/x">пишет</a> Variety.\n'
            "2. Вышел трейлер «Одиссеи» Кристофера Нолана."
        )
        lines, reasons = m.parse_llm_news(answer, self.SOURCES)
        self.assertEqual(reasons, [])
        post = m.build_digest(NOW, lines, self.PEOPLE)
        self.assertIn('<a href="https://variety.com/x">пишет</a>', post)
        self.assertIn("Леонардо ДиКаприо (<i>52 года</i>)", post)

    def test_rejects(self):
        cases = {
            "оборван": "1. Warner Bros. отменила сиквел «Бэтмена».\n2. Вышел трейлер «Одиссеи» Кристоф",
            "мало строк": "1. Warner Bros. отменила сиквел «Бэтмена».",
            "чужое число": "1. Warner Bros. отменила сиквел «Бэтмена» за 300 млн долларов.\n2. Вышел трейлер «Одиссеи».",
            "два предложения": "1. Warner Bros. отменила сиквел. Причины неизвестны.\n2. Вышел трейлер «Одиссеи».",
        }
        for name, answer in cases.items():
            with self.subTest(name):
                lines, reasons = m.parse_llm_news(answer, self.SOURCES)
                self.assertIsNone(lines)
                self.assertTrue(reasons)

    def test_foreign_link_replaced_not_rejected(self):
        """Один чужой адрес не должен выбрасывать весь ответ: ссылку берём из источника."""
        answer = (
            '1. Warner Bros. <a href="https://evil.example">отменила</a> сиквел «Бэтмена»'
            " за 200 млн долларов.\n"
            "2. Вышел трейлер «Одиссеи» Кристофера Нолана."
        )
        lines, reasons = m.parse_llm_news(answer, self.SOURCES)
        self.assertEqual(reasons, [])
        self.assertNotIn("evil.example", lines[0])
        self.assertIn('<a href="https://variety.com/x">', lines[0])

    def test_html_is_escaped(self):
        lines, reasons = m.parse_llm_news(
            "1. Студия <script>x</script> отменила сиквел «Бэтмена» за 200 млн & всё.\n"
            "2. Вышел трейлер «Одиссеи».",
            self.SOURCES,
        )
        self.assertEqual(reasons, [])
        self.assertNotIn("<script>", lines[0])
        self.assertIn("&amp;", lines[0])

    def test_model_never_sees_people(self):
        prompt = m.build_prompt(self.SOURCES)
        self.assertNotIn("ДиКаприо", prompt)
        self.assertIn("ровно 2", prompt)

    def test_fallback_when_models_fail(self):
        cfg = make_cfg()
        with mock.patch.object(compose_mod, "call_gemini", return_value=None):
            post = m.generate_digest_text(cfg, NOW, self.PEOPLE, self.SOURCES, [])
        self.assertIn("— Новостной дайджест:", post)
        # Ссылка живёт во втором предложении — фолбэк теперь берёт оба
        # предложения, ссылка не теряется.
        self.assertIn(
            "Warner Bros. отменила сиквел «Бэтмена» за 200 млн долларов.",
            post,
        )
        self.assertIn('<a href="https://variety.com/x">Подробности</a>', post)
        self.assertIn("Леонардо ДиКаприо", post)

    def test_repair_then_success(self):
        answers = iter([
            "1. Warner Bros. отменила сиквел «Бэтмена».",
            "1. Warner Bros. отменила сиквел «Бэтмена».\n2. Вышел трейлер «Одиссеи» Кристофера Нолана.",
        ])
        with mock.patch.object(compose_mod, "call_gemini", side_effect=lambda cfg, prompt: next(answers)):
            post = m.generate_digest_text(make_cfg(), NOW, self.PEOPLE, self.SOURCES, [])
        self.assertIn("• <b>Вышел трейлер «Одиссеи» Кристофера Нолана.</b>", post)


if __name__ == "__main__":
    unittest.main()
