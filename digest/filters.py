"""Совместимость: фильтры новостей переехали в `digest/policy/filters.py`.

Правила (регулярки, причины пропуска, именованные `FilterHit`) живут в
`policy.filters`; здесь остаются прежние имена для старых импортов
(`digest.filters.stop_word_reason`, `compose.JUNK_PATTERNS`, `main.<имя>`).
Новый код импортируйте из `digest.policy` (`screen_text`, `FilterHit`).
"""

from .policy.filters import (
    AD_PATTERNS,
    APPEARANCE_RE,
    CINEMA_TOPIC_RE,
    CINEMA_WORD_RE,
    CONTEST_RE,
    EVENT_VERB_RE,
    FACT_MARKER_RE,
    FESTIVAL_RE,
    FILTER_RULES,
    GAME_MONEY_RE,
    GAME_TITLE_RE,
    INTERVIEW_ROUNDUP_RE,
    JUNK_PATTERNS,
    MEME_RE,
    NOT_CINEMA_GROUP,
    ROUNDUP_START_RE,
    SKIP_PATTERNS,
    STOP_GROUP,
    FilterHit,
    game_news_reason,
    low_value_news_reason,
    screen_text,
    social_or_meme_reason,
    stop_word_reason,
)

__all__ = [
    "AD_PATTERNS",
    "APPEARANCE_RE",
    "CINEMA_TOPIC_RE",
    "CINEMA_WORD_RE",
    "CONTEST_RE",
    "EVENT_VERB_RE",
    "FACT_MARKER_RE",
    "FESTIVAL_RE",
    "FILTER_RULES",
    "GAME_MONEY_RE",
    "GAME_TITLE_RE",
    "INTERVIEW_ROUNDUP_RE",
    "JUNK_PATTERNS",
    "MEME_RE",
    "NOT_CINEMA_GROUP",
    "ROUNDUP_START_RE",
    "SKIP_PATTERNS",
    "STOP_GROUP",
    "FilterHit",
    "game_news_reason",
    "low_value_news_reason",
    "screen_text",
    "social_or_meme_reason",
    "stop_word_reason",
]
