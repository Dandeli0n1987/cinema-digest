"""Снимок источников запуска: страницы каналов, RSS и канала дайджеста как есть.

Включается переменной SNAPSHOT_DIR. Формат тот же, что у tests/regression/<имя>/,
поэтому снимок любого запуска можно сразу превратить в регрессионный тест:
скачать артефакт и поправить expected.json, если бот выбрал не то.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path

from .config import Config
from .constants import LOG
from .http import SESSION


def _file_name(url: str, suffix: str) -> str:
    name = re.sub(r"^https?://", "", url)
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("_")
    return (name[:80] or "page") + suffix


class SourceRecorder:
    """Подменяет SESSION.get и сохраняет ответы для страниц источников."""

    def __init__(self, cfg: Config, directory: Path, now_utc: dt.datetime) -> None:
        self.cfg = cfg
        self.directory = directory
        self.now_utc = now_utc
        self.rss = set(cfg.rss_urls)
        self.tracked = {*cfg.channel_urls, *cfg.rss_urls, cfg.digest_url}
        self.pages: dict[str, dict] = {}
        self._original_get = SESSION.get

    def __enter__(self) -> "SourceRecorder":
        self.directory.mkdir(parents=True, exist_ok=True)
        # Возвращаем ровно то, что было: свою подмену get мог поставить и кто-то ещё.
        self._had_own_get = "get" in SESSION.__dict__
        SESSION.get = self._get  # type: ignore[method-assign]
        return self

    def __exit__(self, *exc) -> None:
        if self._had_own_get:
            SESSION.get = self._original_get  # type: ignore[method-assign]
        else:
            SESSION.__dict__.pop("get", None)

    def _get(self, url, *args, **kwargs):
        response = self._original_get(url, *args, **kwargs)
        if url in self.tracked and url not in self.pages and response.status_code == 200:
            try:
                name = _file_name(url, ".xml" if url in self.rss else ".html")
                (self.directory / name).write_bytes(response.content)
                self.pages[url] = {"file": name, "encoding": response.encoding}
            except Exception as exc:  # noqa: BLE001 — снимок не должен ронять пост
                LOG.warning("Снимок: не удалось сохранить %s: %s", url, type(exc).__name__)
        return response

    def save(self, *, previous_news, user_news, channel_news, run_label: str = "") -> None:
        meta = {
            "captured_at": self.now_utc.replace(microsecond=0).isoformat(),
            "channels": list(self.cfg.channel_urls),
            "rss": list(self.cfg.rss_urls),
            "digest_url": self.cfg.digest_url,
            "news_max_age_hours": self.cfg.news_max_age_hours,
            "min_news_weight": self.cfg.min_news_weight,
            "min_news_views": self.cfg.min_news_views,
            "previous_news": [str(item) for item in previous_news],
            "user_news": [str(item) for item in user_news],
            "pages": self.pages,
        }
        expected = {
            "note": f"Автоснимок {run_label}: выбор бота, человеком не проверен.".replace("  ", " "),
            "unverified": True,
            "selected": [str(item) for item in channel_news],
        }
        for name, data in (("meta.json", meta), ("expected.json", expected)):
            (self.directory / name).write_text(
                json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        LOG.info("Снимок источников сохранён в %s (%s страниц)", self.directory, len(self.pages))
