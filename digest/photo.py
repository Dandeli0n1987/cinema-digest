"""Постер к «Главному за неделю»: фото главной новости из канала постеров.

В `archive.jsonl` фото нет и не будет: у записи хранятся только текст, ссылки и
просмотры, а менять схему архива ради одного снимка незачем. Постер ищется в
момент сборки недельного поста — по поиску веб-превью канала «Гиковский
Вестник» (`https://t.me/s/qewbsnews?q=<термин>`), он же источник постеров в
дневном дайджесте.

Нужен ровно один снимок: к самому значимому пункту недели (пункты уже
отсортированы в `weekly.select_weekly`), для которого поиск что-то нашёл.
Если не нашлось ничего, пост выходит текстом, как раньше. Поиск
вспомогательный, поэтому любая ошибка сети только пишется в лог.
"""

from __future__ import annotations

import html
import re
from urllib.parse import quote_plus

from .constants import LOG
from .http import SESSION, describe_error
from .ranking import story_franchise

POSTER_CHANNEL_URL = "https://t.me/s/qewbsnews"

POSTER_TIMEOUT = 15

# Больше двух терминов на пункт не нужно: сначала название из текста (самое
# точное), потом франшиза. Остальное — трата запросов.
MAX_SEARCH_TERMS = 2

# Сколько пунктов проверять: постера к третьему-четвёртому пункту не хватает
# редко, а каждый пункт — это ещё пара запросов к каналу.
MAX_POSTER_ITEMS = 3

PHOTO_RE = re.compile(r"tgme_widget_message_photo_wrap[^>]*background-image:url\('([^']+)'\)")

VIDEO_RE = re.compile(r"tgme_widget_message_video_thumb[^>]*background-image:url\('([^']+)'\)")

# Названия в кавычках. Вложенные «ёлочки» режем по отсутствию кавычек внутри
# группы, иначе «Вышел трейлер «Дюны 3»» даёт термин вместе с началом фразы.
QUOTED_RE = re.compile(r"«([^«»]{2,80})»|\"([^\"]{2,80})\"|“([^“”]{2,80})”")

TAG_RE = re.compile(r"<[^>]+>")


def normalize_url(url: str) -> str:
    """URL из style: бывает протокол-относительным (`//cdn4.telesco.pe/...`)."""
    url = html.unescape((url or "").strip())
    if url.startswith("//"):
        return "https:" + url
    return url


def post_image(block: str) -> str:
    """Постер поста: фото, иначе превью ролика; пустая строка — снимка нет."""
    block = block or ""
    for pattern in (PHOTO_RE, VIDEO_RE):
        match = pattern.search(block)
        if match:
            return normalize_url(match.group(1))
    return ""


def extract_images(page: str) -> list[str]:
    """Постеры страницы канала по порядку, без дублей.

    Страница режется по маркерам постов: `tgme_widget_message_wrap` в веб-превью
    и `data-post=` как резерв, если разметка поменялась.
    """
    page = page or ""
    blocks = page.split("tgme_widget_message_wrap")[1:]
    if len(blocks) < 2:
        split_by_post = page.split("data-post=")[1:]
        if len(split_by_post) > len(blocks):
            blocks = split_by_post
    images: list[str] = []
    for block in blocks:
        url = post_image(block)
        if url and url not in images:
            images.append(url)
    return images


def add_term(terms: list[str], raw: str) -> None:
    term = re.sub(r"\s+", " ", raw or "").strip(" .,:;!?—–-")
    if len(term) < 3 or "://" in term:
        return
    if term.casefold() in {existing.casefold() for existing in terms}:
        return
    terms.append(term)


def search_terms(text: str) -> list[str]:
    """Термины для поиска постера: название из текста, затем франшиза."""
    plain = html.unescape(TAG_RE.sub(" ", text or ""))
    terms: list[str] = []
    for match in QUOTED_RE.finditer(plain):
        add_term(terms, next((group for group in match.groups() if group), ""))
        if len(terms) >= MAX_SEARCH_TERMS:
            return terms
    add_term(terms, story_franchise(plain) or "")
    return terms[:MAX_SEARCH_TERMS]


def default_fetch(url: str) -> str | None:
    """Страница поиска канала; None — если канал не ответил."""
    try:
        response = SESSION.get(url, timeout=POSTER_TIMEOUT)
    except Exception as exc:  # noqa: BLE001 — пост без фото лучше упавшего запуска
        LOG.warning("Неделя: поиск постера не удался: %s", describe_error(exc))
        return None
    if response.status_code != 200:
        LOG.warning("Неделя: поиск постера: HTTP %s", response.status_code)
        return None
    return response.text


def fetch_page(fetch, url: str, term: str) -> str:
    """Ответ поиска; ошибку сети только логируем и идём к следующему термину."""
    try:
        page = fetch(url)
    except Exception as exc:  # noqa: BLE001 — в том числе чужой fetch из тестов
        LOG.warning("Неделя: поиск постера по «%s» не удался: %s", term, describe_error(exc))
        return ""
    return page or ""


def find_weekly_photo(items, fetch=None, max_items: int = MAX_POSTER_ITEMS) -> str | None:
    """Постер к самому значимому пункту недели, для которого он нашёлся.

    `items` — результат `weekly.select_weekly`, сверху вниз. Первый найденный
    снимок сразу возвращается: второй и третий в пост не идут.
    """
    get_page = fetch or default_fetch
    for index, item in enumerate(list(items or [])[:max_items], 1):
        text = item.get("text") or item.get("line") or ""
        terms = search_terms(text)
        if not terms:
            LOG.info("Неделя: постер №%s — не найден: в тексте нет названия", index)
            continue
        for term in terms:
            page = fetch_page(get_page, f"{POSTER_CHANNEL_URL}?q={quote_plus(term)}", term)
            if not page:
                continue
            images = extract_images(page)
            if images:
                LOG.info("Неделя: постер по «%s» — найден: %s", term, images[0])
                return images[0]
        LOG.info("Неделя: постер по «%s» — не найден", terms[0])
    return None
