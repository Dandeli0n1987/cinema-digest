"""Сборка текста поста и переписывание новостей моделью (Gemini, Yandex).

Пакет разбит по зонам ответственности: `budget` (бюджет длины поста),
`links` (ссылки в строке новости), `render` (сборка HTML поста и локальный
fallback), `prompt` (промпт модели), `validate` (проверка и разбор ответа),
`llm` (провайдеры Gemini/Yandex, ретраи и перебор моделей).
`generate_digest_text` остаётся здесь: оркестратор Gemini → Yandex → локально.
Все прежние имена `digest.compose.<имя>` реэкспортируются."""

from __future__ import annotations

from ..config import Config
from ..constants import LOG
from dataclasses import replace
from .budget import NewsPlan, plan_news_budgets
from .llm import _llm_attempt, _rotate_models, call_gemini, call_yandex
from .prompt import build_prompt
from .render import build_digest, build_fallback_digest

def generate_digest_text(
    cfg: Config,
    now,
    celebrities,
    selected_news,
    premieres=None,
    plan: NewsPlan | None = None,
):
    """Модель переписывает только новости; остальной пост собирает код."""
    premieres = premieres or []
    plan = plan or plan_news_budgets(selected_news, celebrities, premieres, now)
    selected_news = plan.news
    if not selected_news:
        LOG.info("Новостей нет — модель не нужна, собираю пост локально")
        return build_digest(now, [], celebrities, premieres)

    prompt = build_prompt(selected_news, plan.kinds, plan.budgets)
    providers = [("Gemini", call_gemini)]
    if cfg.yandex_key and cfg.yandex_folder:
        providers.append(("Yandex AI Studio", call_yandex))

    for name, caller in providers:
        generated, reasons = _llm_attempt(
            cfg, caller, prompt, now, selected_news, celebrities, premieres, plan.budgets
        )
        if generated:
            LOG.info("Новости переписаны через %s и прошли проверку", name)
            return generated
        if not reasons:
            LOG.warning("%s недоступен, пробую следующего", name)
            continue

        LOG.warning(
            "Ответ %s отбракован (%s), пробую перегенерацию", name, "; ".join(reasons)
        )
        repair_prompt = (
            prompt
            + "\n\nВАЖНО: твой прошлый ответ был отбракован по причинам: "
            + "; ".join(reasons)
            + f"\nВерни ТОЛЬКО {len(selected_news)} пронумерованных строк(и), не длиннее"
            " бюджета из строки НОВОСТЬ, с точкой в конце. Без пояснений и Markdown."
        )
        # Первая модель уже дала брак: перегенерация начинается со следующей,
        # иначе вторая модель не пробуется вовсе.
        retry_cfg = replace(
            cfg,
            models=_rotate_models(cfg.models, 1),
            yandex_models=_rotate_models(cfg.yandex_models, 1),
        )
        repaired, again = _llm_attempt(
            retry_cfg,
            caller,
            repair_prompt,
            now,
            selected_news,
            celebrities,
            premieres,
            plan.budgets,
        )
        if repaired:
            LOG.info("Повторная генерация через %s прошла проверку", name)
            return repaired
        if again:
            LOG.warning(
                "Повторный ответ %s тоже отбракован (%s)", name, "; ".join(again)
            )

    LOG.warning("Все модели недоступны или отбракованы, собираю текст локально")
    return build_fallback_digest(
        now, celebrities, selected_news, premieres, budgets=plan.budgets
    )

from .budget import MIN_THIRD_NEWS_BUDGET, NEWS_BUDGETS, NEWS_BUDGET_SLACK_MIN, NEWS_BUDGET_SLACK_RATIO, NEWS_MIN_BUDGETS, POST_LIMIT, POST_RESERVE, _scale_budgets, budget_slack
from .links import ANCHOR_WORD_RE, HTML_LINK_RE, INLINE_LINK_RE, MARKDOWN_LINK_RE, PROPER_NOUN_RE, _anchor_for_label, ensure_news_link, fallback_news_sentence, news_link_gaps, report_link_gaps, source_news_links
from .llm import _call_yandex_model, _message_text, yandex_model_uri
from .render import fallback_line
from .texts import _mask_urls, news_kind, shorten_news_text
from .validate import KEY_FIGURE_RE, LLM_LINK_RE, NUMBERED_LINE_RE, NUMBER_RE, _numbered_items, check_news_sentence, key_figures, parse_llm_news, parse_llm_news_lenient

from ..constants import GEMINI_API
from ..filters import JUNK_PATTERNS
from ..ranking import MAJOR_THEME
from ..constants import MAX_NEWS_SENTENCE_CHARS
from ..ranking import MINOR_THEME
from ..constants import MONTHS_RU
from ..constants import NEWS_MAX_SENTENCES
from ..ranking import TRAILER_THEME
from ..text import TRAILER_WORD_RE
from ..text import URL_RE
from ..people import age_label
from ..text import canonical_url
from dataclasses import dataclass
from ..http import describe_error
import datetime as dt
import html
from ..ranking import is_trailer_lead
from ..people import name_with_role
from ..http import post_request
from ..text import quote_key
import re
from ..text import sentence_ends
from ..ranking import significance_factor
from ..text import stem_token
from ..text import strip_emoji
import time
from ..text import trim_url_punctuation
from ..text import visible_length
from ..text import without_urls

__all__ = [
    "ANCHOR_WORD_RE",
    "Config",
    "GEMINI_API",
    "HTML_LINK_RE",
    "INLINE_LINK_RE",
    "JUNK_PATTERNS",
    "KEY_FIGURE_RE",
    "LLM_LINK_RE",
    "LOG",
    "MAJOR_THEME",
    "MARKDOWN_LINK_RE",
    "MAX_NEWS_SENTENCE_CHARS",
    "MINOR_THEME",
    "MIN_THIRD_NEWS_BUDGET",
    "MONTHS_RU",
    "NEWS_BUDGETS",
    "NEWS_BUDGET_SLACK_MIN",
    "NEWS_BUDGET_SLACK_RATIO",
    "NEWS_MAX_SENTENCES",
    "NEWS_MIN_BUDGETS",
    "NUMBERED_LINE_RE",
    "NUMBER_RE",
    "NewsPlan",
    "POST_LIMIT",
    "POST_RESERVE",
    "PROPER_NOUN_RE",
    "TRAILER_THEME",
    "TRAILER_WORD_RE",
    "URL_RE",
    "_anchor_for_label",
    "_call_yandex_model",
    "_llm_attempt",
    "_mask_urls",
    "_message_text",
    "_numbered_items",
    "_rotate_models",
    "_scale_budgets",
    "age_label",
    "budget",
    "budget_slack",
    "build_digest",
    "build_fallback_digest",
    "build_prompt",
    "call_gemini",
    "call_yandex",
    "canonical_url",
    "check_news_sentence",
    "dataclass",
    "describe_error",
    "dt",
    "ensure_news_link",
    "fallback_line",
    "fallback_news_sentence",
    "html",
    "is_trailer_lead",
    "key_figures",
    "links",
    "llm",
    "name_with_role",
    "news_kind",
    "news_link_gaps",
    "parse_llm_news",
    "parse_llm_news_lenient",
    "plan_news_budgets",
    "post_request",
    "prompt",
    "quote_key",
    "re",
    "render",
    "replace",
    "report_link_gaps",
    "sentence_ends",
    "shorten_news_text",
    "significance_factor",
    "source_news_links",
    "stem_token",
    "strip_emoji",
    "texts",
    "time",
    "trim_url_punctuation",
    "validate",
    "visible_length",
    "without_urls",
    "yandex_model_uri",
]
