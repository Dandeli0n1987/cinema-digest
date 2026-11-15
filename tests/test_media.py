"""Премьеры дня и коллаж из фото. Сеть не нужна."""

import datetime as dt
import io
import sys
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from digest import collage, premieres  # noqa: E402
from test_digest import make_cfg  # noqa: E402

NOW = dt.datetime(2026, 12, 18, 10, 0, tzinfo=dt.timezone(dt.timedelta(hours=3)))


class PremieresTest(unittest.TestCase):
    def test_small_releases_dropped_big_kept_and_deduped(self):
        def fake_get_json(url, **kwargs):
            if url.endswith("/discover/movie"):
                return {"results": [
                    {"title": "Аватар 3", "popularity": 300, "vote_count": 500},
                    {"title": "Маленький фестивальный фильм", "popularity": 3, "vote_count": 0},
                    {"title": "Аватар 3", "popularity": 250, "vote_count": 400},
                ]}
            return {"results": [{"name": "Большой сериал", "popularity": 80, "vote_count": 40}]}

        with mock.patch.object(premieres, "get_json", side_effect=fake_get_json):
            found = premieres.get_daily_premieres(make_cfg(), NOW)
        self.assertEqual([(item["title"], item["kind"]) for item in found],
                         [("Аватар 3", "фильм"), ("Большой сериал", "сериал")])

    def test_tmdb_down_gives_empty_list(self):
        with mock.patch.object(premieres, "get_json", side_effect=OSError("offline")):
            self.assertEqual(premieres.get_daily_premieres(make_cfg(), NOW), [])


class CollageTest(unittest.TestCase):
    def image(self, color):
        return Image.new("RGB", (400, 600), color)

    def test_layouts(self):
        for count in (1, 2, 3, 4):
            with self.subTest(photos=count):
                images = [self.image((40 * i, 0, 0)) for i in range(count)]
                with mock.patch.object(collage, "download_image", side_effect=images):
                    output = collage.create_collage([f"u{i}" for i in range(count)])
                with Image.open(output) as result:
                    self.assertEqual(result.size, (900, 900))
                    self.assertEqual(result.format, "JPEG")

    def test_no_photos_no_collage(self):
        with mock.patch.object(collage, "download_image", return_value=None):
            self.assertIsNone(collage.create_collage(["u1", "u2"]))

    def test_photo_bytes_gives_jpeg(self):
        with mock.patch.object(collage, "download_image", return_value=self.image((10, 20, 30))):
            output = collage.photo_bytes("u")
        with Image.open(output) as result:
            self.assertEqual(result.format, "JPEG")
            self.assertEqual(result.mode, "RGB")

    def test_photo_bytes_without_download(self):
        with mock.patch.object(collage, "download_image", return_value=None):
            self.assertIsNone(collage.photo_bytes("u"))

    def test_download_rejects_non_image_and_too_big(self):
        class Response:
            def __init__(self, content_type, body):
                self.headers = {"Content-Type": content_type}
                self.body = body

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def raise_for_status(self):
                pass

            def iter_content(self, size):
                yield self.body

        with mock.patch.object(collage.SESSION, "get", return_value=Response("text/html", b"<html>")):
            self.assertIsNone(collage.download_image("u"))
        huge = b"x" * (collage.MAX_PHOTO_BYTES + 1)
        with mock.patch.object(collage.SESSION, "get", return_value=Response("image/jpeg", huge)):
            self.assertIsNone(collage.download_image("u"))
        buffer = io.BytesIO()
        Image.new("RGB", (10, 10), "red").save(buffer, format="PNG")
        with mock.patch.object(collage.SESSION, "get", return_value=Response("image/png", buffer.getvalue())):
            self.assertEqual(collage.download_image("u").size, (10, 10))


if __name__ == "__main__":
    unittest.main()
