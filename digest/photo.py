"""Постер к «Главному за неделю»: фото поста-источника, иначе поиск по названию.

В `archive.jsonl` фото нет и не будет: у записи хранятся только текст, ссылки и
просмотры, а менять схему архива ради одного снимка незачем. Зато у новости
есть пермалинк поста-источника (`permalink`): снимок берётся прямо из него —
это то же фото, что видел читатель канала, и не нужно угадывать постер по
названию. Старый архив пермалинка не знает, и тогда работает прежний поиск в
канале постеров «Гиковский Вестник» (`https://t.me/s/qewbsnews?q=<термин>`).

Заблюренные снимки (Telegram прячет так кадры «для взрослых» и спойлеры)
пропускаются: в посте это не картинка. Слишком старые тоже не годятся —
поиск отдаёт посты от старых к новым, и первый снимок страницы оказывается
годичной давности.

Нужен ровно один снимок: к самому значимому пункту недели (пункты уже
отсортированы в `weekly.select_weekly`), для которого он нашёлся.
Если не нашлось ничего, пост выходит текстом, как раньше. Поиск
вспомогательный, поэтому любая ошибка сети только пишется в лог.
"""

from __future__ import annotations

import datetime as dt
import html
import re
from urllib.parse import quote_plus

from .constants import LOG
from .http import SESSION, describe_error
from .ranking import story_franchise
from .text import canonical_url

POSTER_CHANNEL_URL = "https://t.me/s/qewbsnews"

POSTER_TIMEOUT = 15

# Больше двух терминов на пункт не нужно: сначала название из текста (самое
# точное), потом франшиза. Остальное — трата запросов.
MAX_SEARCH_TERMS = 2

# Сколько пунктов проверять: постера к третьему-четвёртому пункту не хватает
# редко, а каждый пункт — это ещё пара запросов к каналу.
MAX_POSTER_ITEMS = 3

# Снимок старше месяца к новости недели уже не относится: поиск возвращает
# посты за всю историю канала, начиная со старых.
PHOTO_MAX_AGE_DAYS = 30

PHOTO_RE = re.compile(r"tgme_widget_message_photo_wrap[^>]*background-image:url\('([^']+)'\)")

VIDEO_RE = re.compile(r"tgme_widget_message_video_thumb[^>]*background-image:url\('([^']+)'\)")

# Дата поста в веб-превью: по ней видно, какая картинка свежая.
TIME_RE = re.compile(r'<time datetime="([^"]+)"')

# Пермалинк поста-источника в тексте новости: t.me/<канал>/<номер>.
PERMALINK_RE = re.compile(r"https?://(?:t\.me|telegram\.me)/([A-Za-z0-9_]+)/(\d+)")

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
    """Постер поста: фото, иначе превью ролика; пустая строка — снимка нет.

    Заблюренные снимки (класс `blured`) пропускаются: Telegram прячет так
    кадры «для взрослых» и спойлеры, а для поста это не картинка.
    """
    block = block or ""
    for pattern in (PHOTO_RE, VIDEO_RE):
        for match in pattern.finditer(block):
            if "blured" in match.group(0):
                continue
            return normalize_url(match.group(1))
    return ""


def post_time(block: str) -> dt.datetime | None:
    """Дата поста из блока веб-превью (UTC); None — если её нет."""
    match = TIME_RE.search(block or "")
    if not match:
        return None
    try:
        published = dt.datetime.fromisoformat(match.group(1).replace("Z", "+00:00"))
    except ValueError:
        return None
    if published.tzinfo is None:
        published = published.replace(tzinfo=dt.timezone.utc)
    return published


def post_blocks(page: str) -> list[str]:
    """Куски страницы по постам: веб-превью канала и одиночный пост `?embed=1`.

    Страница режется по маркерам постов: `tgme_widget_message_wrap` в веб-превью
    и `data-post=` как резерв, если разметка поменялась. Если маркеров нет
    вовсе, считаем страницу одним постом — так выглядит ответ Telegram
    на `?embed=1` у некоторых каналов.
    """
    page = page or ""
    blocks = page.split("tgme_widget_message_wrap")[1:]
    if len(blocks) < 2:
        split_by_post = page.split("data-post=")[1:]
        if len(split_by_post) > len(blocks):
            blocks = split_by_post
    if not blocks and page:
        blocks = [page]
    return blocks


def extract_images(page: str, since: dt.datetime | None = None) -> list[str]:
    """Постеры страницы канала по порядку, без дублей.

    `since` отсекает старые посты: у поиска по названию первым идёт самый
    старый результат, а к новости недели он отношения не имеет.
    """
    images: list[str] = []
    for block in post_blocks(page):
        url = post_image(block)
        if not url or url in images:
            continue
        published = post_time(block)
        if since is not None and published is not None and published < since:
            continue
        images.append(url)
    return images


def newest_image(page: str, since: dt.datetime | None = None) -> str:
    """Снимок самого свежего поста страницы; поиск отдаёт посты от старых к новым."""
    latest_url = ""
    latest_time: dt.datetime | None = None
    for block in post_blocks(page):
        url = post_image(block)
        if not url:
            continue
        published = post_time(block)
        if since is not None and published is not None and published < since:
            continue
        if latest_time is None or (published is not None and published >= latest_time):
            latest_url = url
            latest_time = published or latest_time
    return latest_url


def source_permalink(*texts) -> str:
    """Пермалинк поста-источника из текста новости: t.me/<канал>/<номер>."""
    for text in texts:
        for match in PERMALINK_RE.finditer(html.unescape(text or "")):
            url = f"https://t.me/{match.group(1)}/{match.group(2)}"
            if canonical_url(url):
                return url
    return ""


def photo_cutoff(now: dt.datetime | None = None) -> dt.datetime:
    """С какого момента снимок ещё считается свежим."""
    now = now or dt.datetime.now(dt.timezone.utc)
    return now - dt.timedelta(days=PHOTO_MAX_AGE_DAYS)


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
    """Страница поста или поиска канала; None — если канал не ответил."""
    try:
        response = SESSION.get(url, timeout=POSTER_TIMEOUT)
    except Exception as exc:  # noqa: BLE001 — пост без фото лучше упавшего запуска
        LOG.warning("Неделя: запрос фото не удался: %s", describe_error(exc))
        return None
    if response.status_code != 200:
        LOG.warning("Неделя: запрос фото: HTTP %s", response.status_code)
        return None
    return response.text


def fetch_page(fetch, url: str, term: str) -> str:
    """Ответ запроса; ошибку сети только логируем и идём к следующему варианту."""
    try:
        page = fetch(url)
    except Exception as exc:  # noqa: BLE001 — в том числе чужой fetch из тестов
        LOG.warning("Неделя: запрос «%s» не удался: %s", term, describe_error(exc))
        return ""
    return page or ""


def find_weekly_photo(
    items, fetch=None, max_items: int = MAX_POSTER_ITEMS, since: dt.datetime | None = None
) -> str | None:
    """Постер к самому значимому пункту недели, для которого он нашёлся.

    `items` — результат `weekly.select_weekly`, сверху вниз. Сначала снимок
    из поста-источника (по `permalink` новости или по ссылке в её тексте),
    потом прежний поиск по названию. Первый найденный снимок сразу
    возвращается: второй и третий в пост не идут.
    """
    get_page = fetch or default_fetch
    cutoff = since if since is not None else photo_cutoff()
    for index, item in enumerate(list(items or [])[:max_items], 1):
        text = item.get("text") or item.get("line") or ""
        permalink = item.get("permalink") or source_permalink(text, item.get("line") or "")
        if permalink:
            page = fetch_page(get_page, f"{permalink}?embed=1", permalink)
            images = extract_images(page, since=cutoff)
            if images:
                LOG.info("Неделя: постер из поста-источника %s — найден: %s", permalink, images[0])
                return images[0]
            LOG.info("Неделя: в посте-источнике %s подходящего снимка нет", permalink)
        terms = search_terms(text)
        if not terms:
            LOG.info("Неделя: постер №%s — не найден: в тексте нет названия", index)
            continue
        for term in terms:
            page = fetch_page(get_page, f"{POSTER_CHANNEL_URL}?q={quote_plus(term)}", term)
            if not page:
                continue
            url = newest_image(page, since=cutoff)
            if url:
                LOG.info("Неделя: постер по «%s» — найден: %s", term, url)
                return url
        LOG.info("Неделя: постер по «%s» — не найден", terms[0])
    return None
