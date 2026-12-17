"""Карточка актёра в TMDB: поиск, фильтрация однофамильцев, известность, `fetch_tmdb_actor`."""

from __future__ import annotations

import re
from ..config import Config
from ..constants import LOG, MIN_POPULARITY, TMDB_API
from ..http import describe_error, get_json
from .display import age_word, choose_display_name, person_role
from .films import best_role_score, fame_score, pick_films


def tmdb_auth(cfg: Config) -> tuple[dict, dict]:
    headers: dict = {}
    params: dict = {}
    if cfg.tmdb_key.startswith("eyJ"):
        headers["Authorization"] = f"Bearer {cfg.tmdb_key}"
    else:
        params["api_key"] = cfg.tmdb_key
    return headers, params


def _year_from_tmdb_date(value) -> int | None:
    match = re.match(r"^\+?(\d{4})", str(value or ""))
    return int(match.group(1)) if match else None


def fetch_tmdb_actor(
    cfg: Config,
    query: str,
    birth_year: int,
    now_year: int,
    sitelinks: int = 0,
    ru_views: int = 0,
    is_ru: bool = False,
):
    name = re.sub(r"\s*\([^)]*\)\s*$", "", query).strip()
    if not name:
        return None

    headers, auth_params = tmdb_auth(cfg)
    try:
        data = get_json(
            f"{TMDB_API}/search/person",
            params={**auth_params, "query": name, "language": "ru-RU"},
            headers=headers,
            timeout=6,
        )
        results = [person for person in data.get("results", []) if person.get("profile_path")]
        if not results:
            LOG.info("TMDB: %s — не найден или без фото", name)
            return None

        # По имени TMDB часто отдаёт однофамильца: «Майкл Джексон» — это
        # умерший певец, а не актёр, родившийся в этот день. Сверяем год
        # рождения и deathday, иначе в именинники попадает не тот человек.
        chosen = None
        for person in results[:5]:
            popularity = float(person.get("popularity", 0) or 0)
            if popularity < MIN_POPULARITY:
                LOG.info(
                    "TMDB: %s — popularity %.1f < %.1f, пропускаю",
                    name,
                    popularity,
                    MIN_POPULARITY,
                )
                continue

            try:
                details = get_json(
                    f"{TMDB_API}/person/{person['id']}",
                    params={
                        **auth_params,
                        "language": "ru-RU",
                        "append_to_response": "movie_credits,tv_credits",
                    },
                    headers=headers,
                    timeout=8,
                )
            except Exception as exc:  # noqa: BLE001
                LOG.warning("TMDB credits (%s): %s", name, describe_error(exc))
                continue

            tmdb_year = _year_from_tmdb_date(details.get("birthday"))
            if tmdb_year is not None and tmdb_year != birth_year:
                LOG.info(
                    "TMDB: %s — однофамилец (родился %s, ждали %s), пропускаю",
                    name,
                    tmdb_year,
                    birth_year,
                )
                continue
            if details.get("deathday"):
                LOG.info(
                    "TMDB: %s — умер (%s), пропускаю",
                    name,
                    details["deathday"],
                )
                continue

            chosen = (person, details, popularity)
            break

        if chosen is None:
            LOG.info("TMDB: %s — нет живого человека с подходящим годом рождения", name)
            return None

        person, details, popularity = chosen

        tmdb_name = person.get("name") or ""
        display_name, name_source = choose_display_name(
            name, tmdb_name, details.get("also_known_as") or []
        )
        if display_name != tmdb_name:
            LOG.info(
                "Имя: «%s» (%s), в TMDB «%s»", display_name, name_source, tmdb_name or "—"
            )

        movie_credits = details.get("movie_credits") or {}
        credits = {
            "cast": movie_credits.get("cast") or [],
            "crew": movie_credits.get("crew") or [],
            "tv_cast": (details.get("tv_credits") or {}).get("cast") or [],
        }
        max_movie_votes = max(
            (int(movie.get("vote_count") or 0) for movie in credits["cast"]),
            default=0,
        )
        # Кино-вес роли: голоса фильма × заметность роли. У Джейми Кэмпбелла
        # Бауэра «лучший фильм» — «Гарри Поттер и Дары Смерти» с 91-й строкой
        # титров: 21 090 голосов фильма делали его кинозвездой, которой он не
        # является, и он обходил Джейми Ли Кёртис.
        top_role_votes = best_role_score(credits)
        fame = fame_score(ru_views, sitelinks, popularity)
        movies = pick_films(
            credits,
            person.get("known_for") or [],
            display_name,
        )
        age = max(0, now_year - birth_year)
        LOG.info(
            "Именинник: %s (id %s), fame=%.2f (ru-wiki %s, языков %s, TMDB %.1f), "
            "ролей %s голосов, кино-вес %.0f, %s %s, фильмы: %s",
            display_name,
            person["id"],
            fame,
            ru_views,
            sitelinks,
            popularity,
            max_movie_votes,
            top_role_votes,
            age,
            age_word(age),
            movies,
        )

        return {
            "id": person["id"],
            "name": display_name,
            "age": age,
            "popularity": popularity,
            "fame": fame,
            "ru_views": ru_views,
            "max_movie_votes": max_movie_votes,
            "top_role_votes": int(round(top_role_votes)),
            "sitelinks": sitelinks,
            "is_ru": is_ru,
            "role": person_role(details),
            "movies": movies,
            "photo_url": f"https://image.tmdb.org/t/p/w780{person['profile_path']}",
        }
    except Exception as exc:  # noqa: BLE001
        LOG.warning("TMDB (%s): %s", name, describe_error(exc))
        return None
