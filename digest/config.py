"""Настройки из переменных окружения, сгруппированные по секциям.

Секции — `TelegramSection`, `LlmSection`, `SourcesSection`, `ThresholdsSection`,
`RuntimeSection`; `Config` остаётся плоским dataclass'ом с прежними полями
(`cfg.tg_token`, `cfg.min_news_weight`, …), а сгруппированный доступ дают
свойства `cfg.telegram`, `cfg.llm`, `cfg.sources`, `cfg.thresholds`,
`cfg.runtime`. Парсинг каждого блока env-переменных — отдельный загрузчик
`_load_*`; `load_config()` собирает из них `Config.from_sections(...)`.
Так новый порог или источник добавляется в свою секцию, а старый код и тесты
продолжают работать с прежними полями.
"""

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
class TelegramSection:
    """Бот и чаты: токен, чат публикации, админский чат, allowlist авторов."""

    token: str
    chat_id: str
    admin_chat_id: str | None
    allowed_user_ids: frozenset[int]


@dataclass(frozen=True)
class LlmSection:
    """Переписывание новостей: Gemini (основной) и Yandex AI Studio (резерв)."""

    gemini_key: str
    models: tuple[str, ...]
    yandex_key: str
    yandex_folder: str
    yandex_models: tuple[str, ...]
    yandex_base_url: str


@dataclass(frozen=True)
class SourcesSection:
    """Источники новостей и внешние данные: каналы, RSS, канал дайджеста, TMDB."""

    channel_urls: tuple[str, ...]
    rss_urls: tuple[str, ...]
    digest_url: str
    tmdb_key: str


@dataclass(frozen=True)
class ThresholdsSection:
    """Пороги отбора и известности — то, что меняется настройками, а не кодом."""

    min_news_views: int
    news_max_age_hours: int
    min_news_weight: float
    ru_quota: int
    ru_quota_min_fame: float
    min_actor_fame: float
    premiere_min_popularity: float
    premiere_min_votes: int


@dataclass(frozen=True)
class RuntimeSection:
    """Режим запуска: файл состояния, force и dry-run."""

    state_file: Path
    force: bool
    dry_run: bool


@dataclass(frozen=True)
class Config:
    """Плоские поля — прежний публичный контракт; секции — группировка для нового кода."""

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

    @property
    def telegram(self) -> TelegramSection:
        return TelegramSection(
            token=self.tg_token,
            chat_id=self.tg_chat_id,
            admin_chat_id=self.admin_chat_id,
            allowed_user_ids=self.allowed_user_ids,
        )

    @property
    def llm(self) -> LlmSection:
        return LlmSection(
            gemini_key=self.gemini_key,
            models=self.models,
            yandex_key=self.yandex_key,
            yandex_folder=self.yandex_folder,
            yandex_models=self.yandex_models,
            yandex_base_url=self.yandex_base_url,
        )

    @property
    def sources(self) -> SourcesSection:
        return SourcesSection(
            channel_urls=self.channel_urls,
            rss_urls=self.rss_urls,
            digest_url=self.digest_url,
            tmdb_key=self.tmdb_key,
        )

    @property
    def thresholds(self) -> ThresholdsSection:
        return ThresholdsSection(
            min_news_views=self.min_news_views,
            news_max_age_hours=self.news_max_age_hours,
            min_news_weight=self.min_news_weight,
            ru_quota=self.ru_quota,
            ru_quota_min_fame=self.ru_quota_min_fame,
            min_actor_fame=self.min_actor_fame,
            premiere_min_popularity=self.premiere_min_popularity,
            premiere_min_votes=self.premiere_min_votes,
        )

    @property
    def runtime(self) -> RuntimeSection:
        return RuntimeSection(
            state_file=self.state_file,
            force=self.force,
            dry_run=self.dry_run,
        )

    @classmethod
    def from_sections(
        cls,
        *,
        telegram: TelegramSection,
        llm: LlmSection,
        sources: SourcesSection,
        thresholds: ThresholdsSection,
        runtime: RuntimeSection,
    ) -> "Config":
        """Собрать плоский Config из секций (используется `load_config`)."""
        return cls(
            tg_token=telegram.token,
            tg_chat_id=telegram.chat_id,
            admin_chat_id=telegram.admin_chat_id,
            allowed_user_ids=telegram.allowed_user_ids,
            gemini_key=llm.gemini_key,
            models=llm.models,
            yandex_key=llm.yandex_key,
            yandex_folder=llm.yandex_folder,
            yandex_models=llm.yandex_models,
            yandex_base_url=llm.yandex_base_url,
            channel_urls=sources.channel_urls,
            rss_urls=sources.rss_urls,
            digest_url=sources.digest_url,
            tmdb_key=sources.tmdb_key,
            min_news_views=thresholds.min_news_views,
            news_max_age_hours=thresholds.news_max_age_hours,
            min_news_weight=thresholds.min_news_weight,
            ru_quota=thresholds.ru_quota,
            ru_quota_min_fame=thresholds.ru_quota_min_fame,
            min_actor_fame=thresholds.min_actor_fame,
            premiere_min_popularity=thresholds.premiere_min_popularity,
            premiere_min_votes=thresholds.premiere_min_votes,
            state_file=runtime.state_file,
            force=runtime.force,
            dry_run=runtime.dry_run,
        )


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


def _parse_allowed_user_ids() -> frozenset[int]:
    allowed_raw = os.getenv("ALLOWED_USER_IDS", "").replace(" ", "")
    return frozenset(
        int(part) for part in allowed_raw.split(",") if part.lstrip("-").isdigit()
    )


def _parse_gemini_models() -> tuple[str, ...]:
    models_raw = os.getenv("GEMINI_MODELS", "")
    models = tuple(part.strip() for part in models_raw.split(",") if part.strip())
    return models or DEFAULT_MODELS


def _parse_yandex_models() -> tuple[str, ...]:
    yandex_raw = os.getenv("YANDEX_MODELS", "").strip() or os.getenv(
        "YANDEX_MODEL", ""
    ).strip()
    yandex_models = tuple(
        part.strip() for part in yandex_raw.split(",") if part.strip()
    )
    return yandex_models or (YANDEX_DEFAULT_MODEL,)


def _load_telegram() -> TelegramSection:
    return TelegramSection(
        token=_require_env("TELEGRAM_BOT_TOKEN"),
        chat_id=_require_env("TELEGRAM_CHAT_ID"),
        admin_chat_id=os.getenv("TELEGRAM_ADMIN_CHAT_ID", "").strip() or None,
        allowed_user_ids=_parse_allowed_user_ids(),
    )


def _load_llm() -> LlmSection:
    return LlmSection(
        gemini_key=_require_env("GEMINI_API_KEY"),
        models=_parse_gemini_models(),
        yandex_key=os.getenv("YANDEX_API_KEY", "").strip(),
        yandex_folder=os.getenv("YANDEX_FOLDER_ID", "").strip(),
        yandex_models=_parse_yandex_models(),
        yandex_base_url=(
            os.getenv("YANDEX_BASE_URL", "").strip() or YANDEX_BASE_URL
        ).rstrip("/"),
    )


def _load_sources() -> SourcesSection:
    return SourcesSection(
        channel_urls=_parse_channel_urls(),
        rss_urls=_parse_rss_urls(),
        digest_url=normalize_channel_url(
            os.getenv("DIGEST_CHANNEL_URL", "").strip() or DEFAULT_DIGEST_URL
        ),
        tmdb_key=_require_env("TMDB_API_KEY"),
    )


def _load_thresholds() -> ThresholdsSection:
    return ThresholdsSection(
        min_news_views=_env_int("MIN_NEWS_VIEWS", 0),
        news_max_age_hours=_env_int("NEWS_MAX_AGE_HOURS", DEFAULT_NEWS_MAX_AGE_HOURS),
        min_news_weight=_env_float("MIN_NEWS_WEIGHT", DEFAULT_MIN_NEWS_WEIGHT),
        ru_quota=_env_int("RU_ACTOR_QUOTA", 1),
        ru_quota_min_fame=_env_float("RU_QUOTA_MIN_FAME", RU_QUOTA_MIN_FAME),
        min_actor_fame=_env_float("MIN_ACTOR_FAME", MIN_ACTOR_FAME),
        premiere_min_popularity=_env_float(
            "PREMIERE_MIN_POPULARITY", PREMIERE_MIN_POPULARITY
        ),
        premiere_min_votes=_env_int("PREMIERE_MIN_VOTES", PREMIERE_MIN_VOTES),
    )


def _load_runtime(force: bool, dry_run: bool) -> RuntimeSection:
    return RuntimeSection(
        state_file=Path(os.getenv("STATE_FILE", "state.json")),
        force=force or _env_bool("FORCE"),
        dry_run=dry_run or _env_bool("DRY_RUN"),
    )


def load_config(*, force: bool = False, dry_run: bool = False) -> Config:
    """Прочитать окружение по секциям и собрать Config (порядок проверок прежний)."""
    return Config.from_sections(
        telegram=_load_telegram(),
        llm=_load_llm(),
        sources=_load_sources(),
        thresholds=_load_thresholds(),
        runtime=_load_runtime(force, dry_run),
    )
