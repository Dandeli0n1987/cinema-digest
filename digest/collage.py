"""Коллаж из фото именинников."""

from __future__ import annotations

import io

from PIL import Image, ImageOps

from .constants import (
    LOG,
    MAX_PHOTO_BYTES,
)
from .http import (
    SESSION,
    describe_error,
)


def download_image(url: str):
    try:
        with SESSION.get(url, timeout=10, stream=True) as response:
            response.raise_for_status()
            content_type = response.headers.get("Content-Type", "")
            if not content_type.startswith("image/"):
                return None

            chunks: list[bytes] = []
            total = 0
            for chunk in response.iter_content(64 * 1024):
                total += len(chunk)
                if total > MAX_PHOTO_BYTES:
                    LOG.warning("Фото слишком большое, пропускаю")
                    return None
                chunks.append(chunk)

        with Image.open(io.BytesIO(b"".join(chunks))) as image:
            return image.convert("RGB")
    except Exception as exc:  # noqa: BLE001
        LOG.warning("Не удалось загрузить фото: %s", describe_error(exc))
        return None


def photo_bytes(url: str):
    """Одно фото поста (постер новости) готовым JPEG для sendPhoto."""
    image = download_image(url)
    if image is None:
        LOG.warning("Фото поста не скачалось — пост выйдет текстом")
        return None
    try:
        output = io.BytesIO()
        image.save(output, format="JPEG", quality=90)
        output.seek(0)
        return output
    except Exception as exc:  # noqa: BLE001 — фото не должно ронять пост
        LOG.warning("Не удалось пересохранить фото поста: %s", describe_error(exc))
        return None
    finally:
        image.close()


def create_collage(photo_urls):
    images = [image for image in (download_image(url) for url in photo_urls[:4]) if image]
    if not images:
        return None

    canvas = Image.new("RGB", (900, 900), (20, 20, 20))
    try:
        if len(images) >= 4:
            canvas.paste(ImageOps.fit(images[0], (600, 900), centering=(0.5, 0.3)), (0, 0))
            canvas.paste(ImageOps.fit(images[1], (300, 300), centering=(0.5, 0.3)), (600, 0))
            canvas.paste(ImageOps.fit(images[2], (300, 300), centering=(0.5, 0.3)), (600, 300))
            canvas.paste(ImageOps.fit(images[3], (300, 300), centering=(0.5, 0.3)), (600, 600))
        elif len(images) == 3:
            canvas.paste(ImageOps.fit(images[0], (600, 900), centering=(0.5, 0.3)), (0, 0))
            canvas.paste(ImageOps.fit(images[1], (300, 450), centering=(0.5, 0.3)), (600, 0))
            canvas.paste(ImageOps.fit(images[2], (300, 450), centering=(0.5, 0.3)), (600, 450))
        elif len(images) == 2:
            canvas.paste(ImageOps.fit(images[0], (450, 900), centering=(0.5, 0.3)), (0, 0))
            canvas.paste(ImageOps.fit(images[1], (450, 900), centering=(0.5, 0.3)), (450, 0))
        else:
            canvas.paste(ImageOps.fit(images[0], (900, 900), centering=(0.5, 0.3)), (0, 0))

        output = io.BytesIO()
        canvas.save(output, format="JPEG", quality=90)
        output.seek(0)
        return output
    except Exception as exc:  # noqa: BLE001 — коллаж не должен ронять пост
        LOG.warning("Не удалось собрать коллаж: %s", describe_error(exc))
        return None
    finally:
        canvas.close()
        for image in images:
            image.close()
