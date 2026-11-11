"""Настройки из переменных окружения."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

from .constants import (
    DEFAULT_CHANNEL_URL,
    DEFAULT_CHANNEL_URLS,
    DEFAULT_DIGEST_URL,
    DEFAULT_MIN_NEWS_WEIGHT,
    DEFAULT_MODELS,
    DEFAULT_NEWS_MAX_AGE_HOURS,
    LOG,
    MIN_ACTOR_FAME,
    PREMIERE_MIN_POPULARITY,
    PREMIERE_MIN_VOTES,
    RU_QUOTA_MIN_FAME,
    YANDEX_BASE_URL,
    YANDEX_DEFAULT_MODEL,
)


try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass


@dataclass(frozen=True)
class Config:
    tg_token: str
    tg_chat_id: str
    gemini_key: str
    tmdb_key: str
    admin_chat_id: str | None
    allowed_user_ids: frozenset[int]
    channel_urls: tuple[str, ...]
    rss_urls: tuple[str, ...]
    models: tuple[str, ...]
    state_file: Path
    force: bool
    dry_run: bool
    min_news_views: int
    news_max_age_hours: int
    min_news_weight: float
    digest_url: str
    ru_quota: int
    ru_quota_min_fame: float
    min_actor_fame: float
    premiere_min_popularity: float
    premiere_min_votes: int
    yandex_key: str
    yandex_folder: str
    yandex_models: tuple[str, ...]
    yandex_base_url: str


def _env_bool(name: str) -> bool:
    return os.getenv(name, "").strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return max(0, int(raw))
    except ValueError:
        LOG.warning("Некорректное значение %s=%r, использую %s", name, raw, default)
        return default


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name, "").strip().replace(",", ".")
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        LOG.warning("Некорректное значение %s=%r, использую %s", name, raw, default)
        return default


def _require_env(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise SystemExit(f"Не задана переменная окружения {name}")
    return value


def normalize_channel_url(raw: str) -> str:
    """Приводит 'QewbsNews', '@qewbsnews' или ссылку к виду https://t.me/s/<name>."""
    raw = (raw or "").strip().rstrip("/")
    if not raw:
        return ""
    if raw.startswith("@"):
        raw = raw[1:]

    match = re.search(r"t\.me/(?:s/)?([A-Za-z0-9_]+)", raw, re.IGNORECASE)
    if not match:
        match = re.match(r"^(?:s/)?([A-Za-z0-9_]+)$", raw, re.IGNORECASE)
    if not match:
        return raw
    return f"https://t.me/s/{match.group(1).lower()}"


def _parse_channel_urls() -> tuple[str, ...]:
    raw = os.getenv("CHANNEL_URLS", "").strip()
    if raw:
        items = [part for part in re.split(r"[,\s]+", raw) if part]
    else:
        single = os.getenv("CHANNEL_URL", "").strip()
        items = [single] if single else [DEFAULT_CHANNEL_URL]
        items.append(DEFAULT_CHANNEL_URLS[-1])

    normalized: list[str] = []
    for item in items:
        url = normalize_channel_url(item)
        if url and url not in normalized:
            normalized.append(url)
    return tuple(normalized) or (DEFAULT_CHANNEL_URL,)


def _parse_rss_urls() -> tuple[str, ...]:
    """RSS_URLS — список лент через запятую или пробел. Пусто — только каналы."""
    raw = os.getenv("RSS_URLS", "").strip()
    if not raw:
        return ()
    urls: list[str] = []
    for part in re.split(r"[,\s]+", raw):
        part = part.strip()
        if not part or "://" not in part:
            continue
        if part not in urls:
            urls.append(part)
    return tuple(urls)


def load_config(*, force: bool = False, dry_run: bool = False) -> Config:
    allowed_raw = os.getenv("ALLOWED_USER_IDS", "").replace(" ", "")
    allowed = frozenset(
        int(part) for part in allowed_raw.split(",") if part.lstrip("-").isdigit()
    )

    models_raw = os.getenv("GEMINI_MODELS", "")
    models = tuple(part.strip() for part in models_raw.split(",") if part.strip())
    if not models:
        models = DEFAULT_MODELS

    yandex_raw = os.getenv("YANDEX_MODELS", "").strip() or os.getenv(
        "YANDEX_MODEL", ""
    ).strip()
    yandex_models = tuple(
        part.strip() for part in yandex_raw.split(",") if part.strip()
    ) or (YANDEX_DEFAULT_MODEL,)

    return Config(
        tg_token=_require_env("TELEGRAM_BOT_TOKEN"),
        tg_chat_id=_require_env("TELEGRAM_CHAT_ID"),
        gemini_key=_require_env("GEMINI_API_KEY"),
        tmdb_key=_require_env("TMDB_API_KEY"),
        admin_chat_id=os.getenv("TELEGRAM_ADMIN_CHAT_ID", "").strip() or None,
        allowed_user_ids=allowed,
        channel_urls=_parse_channel_urls(),
        rss_urls=_parse_rss_urls(),
        models=models,
        state_file=Path(os.getenv("STATE_FILE", "state.json")),
        force=force or _env_bool("FORCE"),
        dry_run=dry_run or _env_bool("DRY_RUN"),
        min_news_views=_env_int("MIN_NEWS_VIEWS", 0),
        news_max_age_hours=_env_int("NEWS_MAX_AGE_HOURS", DEFAULT_NEWS_MAX_AGE_HOURS),
        min_news_weight=_env_float("MIN_NEWS_WEIGHT", DEFAULT_MIN_NEWS_WEIGHT),
        digest_url=normalize_channel_url(
            os.getenv("DIGEST_CHANNEL_URL", "").strip() or DEFAULT_DIGEST_URL
        ),
        ru_quota=_env_int("RU_ACTOR_QUOTA", 1),
        ru_quota_min_fame=_env_float("RU_QUOTA_MIN_FAME", RU_QUOTA_MIN_FAME),
        min_actor_fame=_env_float("MIN_ACTOR_FAME", MIN_ACTOR_FAME),
        premiere_min_popularity=_env_float(
            "PREMIERE_MIN_POPULARITY", PREMIERE_MIN_POPULARITY
        ),
        premiere_min_votes=_env_int("PREMIERE_MIN_VOTES", PREMIERE_MIN_VOTES),
        yandex_key=os.getenv("YANDEX_API_KEY", "").strip(),
        yandex_folder=os.getenv("YANDEX_FOLDER_ID", "").strip(),
        yandex_models=yandex_models,
        yandex_base_url=(
            os.getenv("YANDEX_BASE_URL", "").strip() or YANDEX_BASE_URL
        ).rstrip("/"),
    )
