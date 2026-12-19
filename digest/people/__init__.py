"""Именинники дня: Wikidata, Wikipedia, TMDB, известность и квоты.

Пакет разбит по зонам ответственности: `display` (имя, возраст, роль),
`films` (фильмы, роли, звёздность), `tmdb` (карточка актёра в TMDB),
`candidates` (кандидаты из Wikidata и Wikipedia, страницы, дедуп),
`select` (квоты, пороги, итоговый отбор `get_birthday_actors`).
Все прежние имена `digest.people.<имя>` реэкспортируются."""

from __future__ import annotations





from .candidates import _wikidata_actor_query, _wikidata_birthday_candidates, _wikidata_details, dedupe_candidates, get_ruwiki_pageviews, get_wikidata_candidates, get_wikidata_ru_candidates, get_wikipedia_candidates, ruwiki_title_from_url, stratify_candidates
from .display import CYRILLIC_RE, NON_RUSSIAN_CYRILLIC_RE, PATRONYMIC_RE, PERSON_ROLES, age_label, age_word, choose_display_name, name_with_role, person_role, strip_patronymic
from .films import CAMEO_RE, FILM_FAME_WEIGHT, FILM_FRANCHISE_PATTERNS, FRANCHISE_BREAK_RE, FRANCHISE_NUMBER_RE, FRANCHISE_STOPWORDS, ROLE_ORDER_BIG, ROLE_ORDER_LIMIT, ROLE_ORDER_MIDDLE, ROLE_ORDER_SMALL, ROLE_WEIGHT_BIG, ROLE_WEIGHT_EPISODE, ROLE_WEIGHT_MIDDLE, ROLE_WEIGHT_SMALL, VOICE_RE, _is_cameo, _is_voice, best_role_score, fame_score, film_franchise, franchise_key, pick_films, rank_by_star, role_score, role_weight, star_score
from .select import apply_ru_quota, get_birthday_actors, limit_to_cinema_actors, limit_to_known_actors, split_weak_ru
from .tmdb import _year_from_tmdb_date, fetch_tmdb_actor, tmdb_auth

from ..config import Config
from ..constants import FAME_WEIGHTS
from ..constants import KNOWN_FOR_MIN_VOTES
from ..constants import LOG
from ..constants import MIN_ACTORS
from ..constants import MIN_ACTOR_CINEMA_VOTES
from ..constants import MIN_ACTOR_FAME
from ..constants import MIN_POPULARITY
from ..constants import MIN_RU_QUOTA_MOVIE_VOTES
from ..constants import MONTHS_EN
from ..constants import QLEVER_URL
from ..constants import RUWIKI_PAGEVIEWS_DAYS
from ..constants import RUWIKI_URL
from ..constants import RU_COUNTRY_IDS
from ..constants import RU_QUOTA_MIN_FAME
from ..constants import RU_QUOTA_MIN_RU_VIEWS
from ..constants import TMDB_API
from concurrent.futures import ThreadPoolExecutor
from ..http import WDQS_ONCE
from ..constants import WDQS_URL
from ..constants import WIKIDATA_API
from concurrent.futures import as_completed
from ..http import describe_error
import datetime as dt
from ..http import get_json
import math
import re
import urllib.parse

__all__ = [
    "CAMEO_RE",
    "CYRILLIC_RE",
    "Config",
    "FAME_WEIGHTS",
    "FILM_FAME_WEIGHT",
    "FILM_FRANCHISE_PATTERNS",
    "FRANCHISE_BREAK_RE",
    "FRANCHISE_NUMBER_RE",
    "FRANCHISE_STOPWORDS",
    "KNOWN_FOR_MIN_VOTES",
    "LOG",
    "MIN_ACTORS",
    "MIN_ACTOR_CINEMA_VOTES",
    "MIN_ACTOR_FAME",
    "MIN_POPULARITY",
    "MIN_RU_QUOTA_MOVIE_VOTES",
    "MONTHS_EN",
    "NON_RUSSIAN_CYRILLIC_RE",
    "PATRONYMIC_RE",
    "PERSON_ROLES",
    "QLEVER_URL",
    "ROLE_ORDER_BIG",
    "ROLE_ORDER_LIMIT",
    "ROLE_ORDER_MIDDLE",
    "ROLE_ORDER_SMALL",
    "ROLE_WEIGHT_BIG",
    "ROLE_WEIGHT_EPISODE",
    "ROLE_WEIGHT_MIDDLE",
    "ROLE_WEIGHT_SMALL",
    "RUWIKI_PAGEVIEWS_DAYS",
    "RUWIKI_URL",
    "RU_COUNTRY_IDS",
    "RU_QUOTA_MIN_FAME",
    "RU_QUOTA_MIN_RU_VIEWS",
    "TMDB_API",
    "ThreadPoolExecutor",
    "VOICE_RE",
    "WDQS_ONCE",
    "WDQS_URL",
    "WIKIDATA_API",
    "_is_cameo",
    "_is_voice",
    "_wikidata_actor_query",
    "_wikidata_birthday_candidates",
    "_wikidata_details",
    "_year_from_tmdb_date",
    "age_label",
    "age_word",
    "apply_ru_quota",
    "as_completed",
    "best_role_score",
    "candidates",
    "choose_display_name",
    "dedupe_candidates",
    "describe_error",
    "display",
    "dt",
    "fame_score",
    "fetch_tmdb_actor",
    "film_franchise",
    "films",
    "franchise_key",
    "get_birthday_actors",
    "get_json",
    "get_ruwiki_pageviews",
    "get_wikidata_candidates",
    "get_wikidata_ru_candidates",
    "get_wikipedia_candidates",
    "limit_to_cinema_actors",
    "limit_to_known_actors",
    "math",
    "name_with_role",
    "person_role",
    "pick_films",
    "rank_by_star",
    "re",
    "role_score",
    "role_weight",
    "ruwiki_title_from_url",
    "select",
    "split_weak_ru",
    "star_score",
    "stratify_candidates",
    "strip_patronymic",
    "tmdb",
    "tmdb_auth",
    "urllib",
]
