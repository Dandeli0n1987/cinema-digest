"""Источники новостей как адаптеры: каналы `t.me/s` и RSS-ленты.

`build_sources(cfg)` превращает настройки (`Config.channel_urls`, `Config.rss_urls`)
в список `Source(kind, url, label)`. Сами загрузчики живут в `digest.news` и
выбираются по `kind` из реестра `news.SOURCE_FETCHERS`:

    SOURCE_FETCHERS = {"channel": fetch_channel_posts, "rss": fetch_rss_posts}

Чтобы добавить новый вид источника (например, Atom-ленту или API издания):
1. написать загрузчик `fetch_x(cfg, url, now_utc, cutoff) -> (posts, stats)`
   в духе `fetch_rss_posts` (словарь поста: text, channel, relative, adjusted,
   age_hours, link/permalink);
2. добавить `kind` в `SOURCE_FETCHERS` в `digest/news.py`;
3. если источник настраивается env-переменной — добавить его в `Config` и в
   `build_sources` здесь.

Остальной конвейер (кластеризация, темы, фильтры, отбор) от вида источника
не зависит.
"""

from __future__ import annotations

import urllib.parse
from dataclasses import dataclass

from .config import Config
from .constants import DEFAULT_CHANNEL_URL


@dataclass(frozen=True)
class Source:
    """Один источник новостей: вид (ключ реестра загрузчиков), адрес, подпись."""

    kind: str
    url: str
    label: str


def channel_label(url: str) -> str:
    """Имя канала из `https://t.me/s/<имя>` — как в прежних логах и статистике."""
    return url.rstrip("/").rsplit("/", 1)[-1]


def rss_label(url: str) -> str:
    """Подпись RSS-ленты — хост без `www.` (или сам адрес, если хост не разобрался)."""
    host = (urllib.parse.urlsplit(url).hostname or url).lower()
    return host.removeprefix("www.")


def build_sources(cfg: Config) -> list[Source]:
    """Все источники запуска: сначала каналы в порядке настройки, потом RSS."""
    urls = cfg.channel_urls or (DEFAULT_CHANNEL_URL,)
    sources = [Source("channel", url, channel_label(url)) for url in urls]
    sources.extend(Source("rss", url, rss_label(url)) for url in cfg.rss_urls)
    return sources
