"""Премьеры дня из TMDB."""

from __future__ import annotations

import datetime as dt

from .config import (
    Config,
)
from .constants import (
    LOG,
    MAX_PREMIERES,
    TMDB_API,
)
from .http import (
    describe_error,
    get_json,
)
from .people import (
    tmdb_auth,
)


def get_daily_premieres(
    cfg: Config, now: dt.datetime, limit: int = MAX_PREMIERES
) -> list[dict]:
    """Крупные премьеры сегодняшнего дня по TMDB.

    Смотрим только фильмы, у которых сегодня мировая премьера, и сериалы,
    у которых сегодня первый сезон. Мелкие релизы отсекаются по popularity
    и числу голосов — рубрика нужна только для действительно заметных вещей.
    """
    headers, auth_params = tmdb_auth(cfg)
    date = now.date().isoformat()
    sources = (
        (
            "фильм",
            f"{TMDB_API}/discover/movie",
            {
                "primary_release_date.gte": date,
                "primary_release_date.lte": date,
            },
        ),
        (
            "сериал",
            f"{TMDB_API}/discover/tv",
            {
                "first_air_date.gte": date,
                "first_air_date.lte": date,
            },
        ),
    )

    found: list[dict] = []
    for kind, url, extra in sources:
        try:
            data = get_json(
                url,
                params={
                    **auth_params,
                    "language": "ru-RU",
                    "include_adult": "false",
                    "sort_by": "popularity.desc",
                    **extra,
                },
                headers=headers,
                timeout=10,
            )
        except Exception as exc:  # noqa: BLE001
            LOG.warning("TMDB премьеры (%s): %s", kind, describe_error(exc))
            continue

        for item in (data.get("results") or [])[:10]:
            title = (item.get("title") or item.get("name") or "").strip()
            if not title:
                continue
            popularity = float(item.get("popularity", 0) or 0)
            votes = int(item.get("vote_count", 0) or 0)
            if popularity < cfg.premiere_min_popularity or votes < cfg.premiere_min_votes:
                LOG.info(
                    "Премьера отброшена: %s (%s), popularity %.1f < %.1f или голосов %s < %s",
                    title,
                    kind,
                    popularity,
                    cfg.premiere_min_popularity,
                    votes,
                    cfg.premiere_min_votes,
                )
                continue
            found.append({"title": title, "kind": kind, "popularity": popularity})
            LOG.info("Премьера дня: %s (%s), popularity %.1f, голосов %s", title, kind, popularity, votes)

    found.sort(key=lambda item: item["popularity"], reverse=True)
    result: list[dict] = []
    seen: set[str] = set()
    for item in found:
        key = item["title"].lower()
        if key in seen:
            continue
        seen.add(key)
        result.append(item)
        if len(result) >= limit:
            break
    return result
