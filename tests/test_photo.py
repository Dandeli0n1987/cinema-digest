"""Постер к «Главному за неделю»: разбор канала постеров. Сеть не нужна."""

import logging
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from digest import photo  # noqa: E402

SNAPSHOT = ROOT / "tests" / "regression" / "2026-11-12" / "t.me_s_qewbsnews.html"

PHOTO_BLOCK = (
    '<a class="tgme_widget_message_photo_wrap 1 2" href="https://t.me/QewbsNews/69585" '
    'style="width:800px;background-image:url(\'https://cdn4.telesco.pe/file/poster.jpg\')">'
)

VIDEO_BLOCK = (
    '<a class="tgme_widget_message_video_thumb" '
    'style="background-image:url(\'//cdn4.telesco.pe/file/frame.jpg\')">'
)

PLAIN_BLOCK = '<div class="tgme_widget_message_text">Текст без картинки</div>'


def page(*blocks):
    return '<html>' + "".join(f'<div class="tgme_widget_message_wrap">{b}</div>' for b in blocks) + "</html>"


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

    def test_protocol_relative(self):
        self.assertEqual(photo.normalize_url("//cdn4.telesco.pe/f.jpg"), "https://cdn4.telesco.pe/f.jpg")


class ExtractImagesTest(unittest.TestCase):
    def test_order_and_dedup(self):
        images = photo.extract_images(page(PHOTO_BLOCK, PLAIN_BLOCK, VIDEO_BLOCK, PHOTO_BLOCK))
        self.assertEqual(
            images,
            ["https://cdn4.telesco.pe/file/poster.jpg", "https://cdn4.telesco.pe/file/frame.jpg"],
        )

    def test_real_snapshot(self):
        images = photo.extract_images(SNAPSHOT.read_text(encoding="utf-8"))
        self.assertGreater(len(images), 0)
        self.assertTrue(all(url.startswith("https://") for url in images))
        self.assertEqual(len(images), len(set(images)))

    def test_empty_page(self):
        self.assertEqual(photo.extract_images(""), [])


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


if __name__ == "__main__":
    unittest.main()
