"""Ссылки новости: какой адрес годится в пост и откуда его взять.

Механика ссылок без правил тем и отбора:
- `link_rank` — разряды источников (YouTube / первоисточник / официальный
  сайт / страница тайтла / перепечатка для ролика);
- `borrow_link` — лучшая ссылка кластера, перепечатки вырезаются из текста;
- `post_link_rank`, `cluster_link_rank` — есть ли у поста/истории годная ссылка;
- `is_video_lead`, `is_video_lead` — ролик ли это в первом предложении.
"""

from __future__ import annotations

import re
import urllib.parse

from .constants import (
    OFFICIAL_SOURCE_HOSTS,
    PRIMARY_SOURCE_HOSTS,
    REPRINT_SOURCES,
    TITLE_PAGE_HOSTS,
)
from .text import (
    URL_RE,
    attach_link,
    canonical_url,
    canonical_urls,
    lead_sentence,
    remove_links,
    trim_url_punctuation,
)


# Ролик, а не статья: для такой новости ссылка на YouTube важнее любой статьи.
# «Отрывок» и «фрагмент» — тоже видео, хотя темой остаются нейтральными.
VIDEO_LEAD_RE = re.compile(
    r"\b(?:трейлер|тизер|отрывок|фрагмент|ролик|видео)\w*", re.IGNORECASE
)


def is_video_lead(text: str) -> bool:
    """В первом предложении новости речь о ролике (трейлер, отрывок, тизер)."""
    lead = lead_sentence(text)
    return bool(VIDEO_LEAD_RE.search(lead))


def link_host(url: str) -> str:
    """Домен ссылки без www; пустая строка, если адрес битый."""
    try:
        parsed = urllib.parse.urlsplit(url if "://" in url else "https://" + url)
        host = (parsed.hostname or "").lower()
    except (ValueError, TypeError):
        return ""
    return host[4:] if host.startswith("www.") else host


def _domain_in(host: str, domains) -> bool:
    return any(host == domain or host.endswith("." + domain) for domain in domains)


def link_rank(url: str, video: bool = False) -> int | None:
    """Насколько ссылка годится в пост: меньше — лучше, None — не годится.

    Для ролика первым идёт YouTube, для обычной новости — первоисточник
    (Deadline, THR, Variety): перепечатку из канала или русской новостной
    ленты в пост не ставим. Страница тайтла (Кинопоиск, Иви, Wink) — ссылка
    последнего разряда: не пересказ, но и не первоисточник. У ролика есть ещё
    разряд ниже — статья-перепечатка, где этот ролик и лежит: решение автора
    18.11, «у трейлера ссылка должна быть». Для обычной новости перепечатка
    по-прежнему не годится.
    """
    host = link_host(url)
    if not host:
        return None
    if host == "youtu.be" or host.endswith("youtube.com"):
        return 0 if video else 2
    if _domain_in(host, PRIMARY_SOURCE_HOSTS):
        return 1 if video else 0
    if _domain_in(host, OFFICIAL_SOURCE_HOSTS):
        return 2 if video else 1
    if _domain_in(host, TITLE_PAGE_HOSTS):
        return 3
    if video and _domain_in(host, REPRINT_SOURCES):
        return 4
    return None


def _post_links(post: dict) -> list[tuple[str, str]]:
    """Ссылки поста с пометкой, откуда они: из текста или адрес статьи RSS."""
    links: list[tuple[str, str]] = []
    seen: set[str] = set()
    for raw in URL_RE.findall(post.get("text", "")):
        url = trim_url_punctuation(raw)
        key = canonical_url(url)
        if key and key not in seen:
            seen.add(key)
            links.append((url, "из текста"))
    link = trim_url_punctuation(post.get("link") or "")
    key = canonical_url(link)
    if key and key not in seen:
        links.append((link, "адрес статьи"))
    return links


def post_link_rank(post: dict) -> int | None:
    """Лучшая допустимая ссылка поста (None — только перепечатки и каналы)."""
    video = is_video_lead(post.get("text", ""))
    ranks = [
        rank
        for url, _ in _post_links(post)
        for rank in (link_rank(url, video),)
        if rank is not None
    ]
    return min(ranks) if ranks else None


def cluster_link_rank(cluster: dict) -> int | None:
    """Лучшая ссылка истории целиком (None — ссылки нет ни в одном пересказе).

    Смотрим все пересказы, а не только представителя: ролик мог прийти из
    поста без ссылки, а ссылка на YouTube — в соседнем пересказе.
    """
    video = is_video_lead(cluster.get("text", ""))
    ranks = [
        link_rank(url, video)
        for post in cluster.get("posts") or []
        for url, _ in _post_links(post)
    ]
    ranks = [rank for rank in ranks if rank is not None]
    return min(ranks) if ranks else None


def borrow_link(best: dict, posts: list[dict], origin: dict | None = None) -> str:
    """Текст представителя с лучшей ссылкой на первоисточник.

    Ссылки перепечаток (t.me-каналы, film.ru, kinonews и т.п.) из текста
    вырезаются: автор копирует оттуда новости и не хочет на них ссылаться.
    Из всех пересказов истории выбирается самая достойная ссылка: для ролика
    — YouTube, иначе — первоисточник (Deadline, THR, Variety), затем страница
    тайтла (Кинопоиск, Иви, Wink). У ролика ссылка обязательна: если внешних
    ссылок нет вовсе, ведём на пост-источник, где это видео и лежит.
    """
    origin = origin if origin is not None else {}
    video = is_video_lead(best.get("text", ""))
    candidates: dict[str, tuple[int, str, str]] = {}
    for post in posts:
        channel = post.get("channel", "")
        for url, kind in _post_links(post):
            rank = link_rank(url, video)
            if rank is None:
                continue
            key = canonical_url(url)
            source = f"{kind} {channel}"
            if key not in candidates or rank < candidates[key][0]:
                candidates[key] = (rank, url, source)

    chosen = min(candidates.values(), key=lambda item: item[0]) if candidates else None
    text = remove_links(best["text"])
    if chosen is not None:
        rank, url, source = chosen
        if canonical_url(url) not in canonical_urls(text):
            text = attach_link(text, url)
        if rank == 0 and video:
            label = "youtube"
        elif _domain_in(link_host(url), OFFICIAL_SOURCE_HOSTS):
            label = "официальный источник"
        elif _domain_in(link_host(url), TITLE_PAGE_HOSTS):
            label = "страница тайтла"
        elif video and _domain_in(link_host(url), REPRINT_SOURCES):
            label = "статья с роликом"
        else:
            label = "первоисточник"
        origin["link"] = f"{label}, {source}"
    elif video:
        # Ролик без ссылки не выпускаем (решение автора 18.11): «если что-то
        # важное — ссылка бы нашлась». Поэтому пермалинк канала-перепечатки
        # на место ссылки не ставим, историю отсеет select_top_clusters.
        origin["link"] = "нет ссылки на первоисточник"
    else:
        origin["link"] = "нет ссылки на первоисточник"
    return text
