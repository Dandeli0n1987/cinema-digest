"""Постер к «Главному за неделю»: разбор канала постеров. Сеть не нужна."""

import datetime as dt
import logging
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from digest import photo  # noqa: E402

SNAPSHOT = ROOT / "tests" / "regression" / "2026-11-12" / "t.me_s_qewbsnews.html"

NOW = dt.datetime(2026, 11, 16, 10, 0, tzinfo=dt.timezone.utc)
FRESH = (NOW - dt.timedelta(days=2)).isoformat()
OLD = (NOW - dt.timedelta(days=400)).isoformat()

PHOTO_BLOCK = (
    '<a class="tgme_widget_message_photo_wrap 1 2" href="https://t.me/QewbsNews/69585" '
    'style="width:800px;background-image:url(\'https://cdn4.telesco.pe/file/poster.jpg\')">'
)

NEW_PHOTO_BLOCK = (
    '<a class="tgme_widget_message_photo_wrap 1 3" href="https://t.me/QewbsNews/70000" '
    'style="width:800px;background-image:url(\'https://cdn4.telesco.pe/file/new.jpg\')">'
)

BLUR_BLOCK = (
    '<a class="tgme_widget_message_photo_wrap grouped_media_wrap blured js-message_photo" '
    'style="background-image:url(\'https://cdn4.telesco.pe/file/blur.jpg\')">'
)

VIDEO_BLOCK = (
    '<a class="tgme_widget_message_video_thumb" '
    'style="background-image:url(\'//cdn4.telesco.pe/file/frame.jpg\')">'
)

PLAIN_BLOCK = '<div class="tgme_widget_message_text">Текст без картинки</div>'


def page(*blocks):
    return '<html>' + "".join(f'<div class="tgme_widget_message_wrap">{b}</div>' for b in blocks) + "</html>"


def timed(block, when):
    return f'{block}<time datetime="{when}"></time>'


def embed(*blocks):
    """Ответ Telegram на ?embed=1: один пост с фото и датой."""
    return page(*blocks)


class PostImageTest(unittest.TestCase):
    def test_photo(self):
        self.assertEqual(photo.post_image(PHOTO_BLOCK), "https://cdn4.telesco.pe/file/poster.jpg")

    def test_video_thumb_as_fallback(self):
        self.assertEqual(photo.post_image(VIDEO_BLOCK), "https://cdn4.telesco.pe/file/frame.jpg")

    def test_photo_wins_over_video(self):
        self.assertEqual(
            photo.post_image(VIDEO_BLOCK + PHOTO_BLOCK),
            "https://cdn4.telesco.pe/file/poster.jpg",
        )

    def test_no_image(self):
        self.assertEqual(photo.post_image(PLAIN_BLOCK), "")

    def test_blurred_photo_skipped(self):
        """Заблюренный кадр — не картинка: Telegram прячет так «для взрослых»."""
        self.assertEqual(photo.post_image(BLUR_BLOCK), "")
        self.assertEqual(photo.post_image(BLUR_BLOCK + VIDEO_BLOCK), "https://cdn4.telesco.pe/file/frame.jpg")

    def test_protocol_relative(self):
        self.assertEqual(photo.normalize_url("//cdn4.telesco.pe/f.jpg"), "https://cdn4.telesco.pe/f.jpg")

    def test_post_time(self):
        self.assertEqual(photo.post_time(timed(PHOTO_BLOCK, "2026-11-14T09:00:00Z")), dt.datetime(
            2026, 11, 14, 9, 0, tzinfo=dt.timezone.utc))
        self.assertIsNone(photo.post_time(PHOTO_BLOCK))


class ExtractImagesTest(unittest.TestCase):
    def test_order_and_dedup(self):
        images = photo.extract_images(page(PHOTO_BLOCK, PLAIN_BLOCK, VIDEO_BLOCK, PHOTO_BLOCK))
        self.assertEqual(
            images,
            ["https://cdn4.telesco.pe/file/poster.jpg", "https://cdn4.telesco.pe/file/frame.jpg"],
        )

    def test_blurred_page_image_skipped(self):
        self.assertEqual(photo.extract_images(page(BLUR_BLOCK, PHOTO_BLOCK)),
                         ["https://cdn4.telesco.pe/file/poster.jpg"])

    def test_old_images_filtered(self):
        old_page = page(timed(PHOTO_BLOCK, OLD), timed(NEW_PHOTO_BLOCK, FRESH))
        self.assertEqual(len(photo.extract_images(old_page)), 2)
        self.assertEqual(
            photo.extract_images(old_page, since=photo.photo_cutoff(NOW)),
            ["https://cdn4.telesco.pe/file/new.jpg"],
        )

    def test_newest_image_wins(self):
        """Поиск отдаёт посты от старых к новым: годичный снимок первым."""
        old_page = page(timed(PHOTO_BLOCK, OLD), timed(NEW_PHOTO_BLOCK, FRESH))
        self.assertEqual(
            photo.newest_image(old_page, since=photo.photo_cutoff(NOW)),
            "https://cdn4.telesco.pe/file/new.jpg",
        )

    def test_newest_image_without_dates(self):
        self.assertEqual(photo.newest_image(page(PHOTO_BLOCK)), "https://cdn4.telesco.pe/file/poster.jpg")

    def test_real_snapshot(self):
        images = photo.extract_images(SNAPSHOT.read_text(encoding="utf-8"))
        self.assertGreater(len(images), 0)
        self.assertTrue(all(url.startswith("https://") for url in images))
        self.assertEqual(len(images), len(set(images)))

    def test_empty_page(self):
        self.assertEqual(photo.extract_images(""), [])


class SourcePermalinkTest(unittest.TestCase):
    def test_permalink_from_text(self):
        text = "Трейлер «Дюны 3» (https://t.me/qewbsnews/69585)."
        self.assertEqual(photo.source_permalink(text), "https://t.me/qewbsnews/69585")

    def test_invite_link_is_not_permalink(self):
        self.assertEqual(photo.source_permalink("Подписаться (https://t.me/+invite)."), "")

    def test_permalink_in_html(self):
        line = 'Трейлер <a href="https://t.me/qw/42?single">вышел</a>.'
        self.assertEqual(photo.source_permalink(line), "https://t.me/qw/42")


class SearchTermsTest(unittest.TestCase):
    def test_quoted_title_first(self):
        terms = photo.search_terms("Вышел трейлер «Дюны 3» с новым составом.")
        self.assertTrue(terms)
        self.assertEqual(terms[0], "Дюны 3")

    def test_html_tags_ignored(self):
        terms = photo.search_terms('Вышел <a href="https://youtu.be/x">трейлер</a> «Икс».')
        self.assertEqual(terms[0], "Икс")

    def test_no_title_no_terms(self):
        self.assertEqual(photo.search_terms("Студия закрылась без объяснений."), [])

    def test_terms_limited(self):
        text = "«Первый» «Второй» «Третий»"
        self.assertLessEqual(len(photo.search_terms(text)), photo.MAX_SEARCH_TERMS)


class FindWeeklyPhotoTest(unittest.TestCase):
    def setUp(self):
        # Ошибки сети здесь ожидаемы: их пишут в лог, а не в консоль тестов.
        logging.disable(logging.CRITICAL)

    def tearDown(self):
        logging.disable(logging.NOTSET)

    def items(self, *texts):
        return [{"text": text} for text in texts]

    def test_first_item_wins(self):
        calls = []

        def fetch(url):
            calls.append(url)
            return page(PHOTO_BLOCK)

        url = photo.find_weekly_photo(self.items("«Дюны 3» вышли в прокат", "«Икс» закрылся"), fetch=fetch)
        self.assertEqual(url, "https://cdn4.telesco.pe/file/poster.jpg")
        self.assertEqual(len(calls), 1)

    def test_falls_back_to_next_item(self):
        def fetch(url):
            return "" if "%D0%94" in url else page(PHOTO_BLOCK)

        url = photo.find_weekly_photo(self.items("«Дюны 3» вышли в прокат", "«Икс» закрылся"), fetch=fetch)
        self.assertEqual(url, "https://cdn4.telesco.pe/file/poster.jpg")

    def test_nothing_found(self):
        self.assertIsNone(photo.find_weekly_photo(self.items("«А» тест", "«Б» тест"), fetch=lambda url: page(PLAIN_BLOCK)))

    def test_network_error_does_not_raise(self):
        def fetch(url):
            raise OSError("offline")

        self.assertIsNone(photo.find_weekly_photo(self.items("«Дюны 3» вышли"), fetch=fetch))

    def test_no_items(self):
        self.assertIsNone(photo.find_weekly_photo([], fetch=lambda url: page(PHOTO_BLOCK)))

    def test_photo_from_source_post(self):
        """Фото берётся из поста-источника, а не поиском по названию."""
        calls = []

        def fetch(url):
            calls.append(url)
            return embed(timed(PHOTO_BLOCK, FRESH))

        url = photo.find_weekly_photo(
            [{"text": "Трейлер «Дюны 3».", "permalink": "https://t.me/qw/42"}],
            fetch=fetch,
            since=photo.photo_cutoff(NOW),
        )
        self.assertEqual(url, "https://cdn4.telesco.pe/file/poster.jpg")
        self.assertEqual(calls, ["https://t.me/qw/42?embed=1"])

    def test_link_in_text_is_source_post(self):
        calls = []

        def fetch(url):
            calls.append(url)
            return embed(timed(PHOTO_BLOCK, FRESH))

        url = photo.find_weekly_photo(
            [{"text": "Трейлер (https://t.me/qw/42) «Дюны 3»."}],
            fetch=fetch,
            since=photo.photo_cutoff(NOW),
        )
        self.assertEqual(url, "https://cdn4.telesco.pe/file/poster.jpg")
        self.assertEqual(calls, ["https://t.me/qw/42?embed=1"])

    def test_source_post_without_photo_falls_back_to_search(self):
        calls = []

        def fetch(url):
            calls.append(url)
            return embed(PLAIN_BLOCK) if "embed=1" in url else page(PHOTO_BLOCK)

        url = photo.find_weekly_photo(
            [{"text": "Трейлер «Дюны 3».", "permalink": "https://t.me/qw/42"}],
            fetch=fetch,
            since=photo.photo_cutoff(NOW),
        )
        self.assertEqual(url, "https://cdn4.telesco.pe/file/poster.jpg")
        self.assertEqual(len(calls), 2)
        self.assertIn("?embed=1", calls[0])
        self.assertIn("qewbsnews", calls[1])

    def test_blurred_images_ignored(self):
        def fetch(url):
            blurred = embed(timed(BLUR_BLOCK, FRESH)) if "embed=1" in url else page(timed(BLUR_BLOCK, FRESH))
            return blurred

        self.assertIsNone(
            photo.find_weekly_photo(
                [{"text": "«Дюны 3» вышли.", "permalink": "https://t.me/qw/42"}],
                fetch=fetch,
                since=photo.photo_cutoff(NOW),
            )
        )

    def test_old_photo_ignored(self):
        def fetch(url):
            return page(timed(PHOTO_BLOCK, OLD))

        self.assertIsNone(
            photo.find_weekly_photo(
                [{"text": "«Дюны 3» вышли."}],
                fetch=fetch,
                since=photo.photo_cutoff(NOW),
            )
        )


if __name__ == "__main__":
    unittest.main()
