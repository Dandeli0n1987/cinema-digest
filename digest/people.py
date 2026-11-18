"""Именинники дня: Wikidata, Wikipedia, TMDB, известность и квоты."""

from __future__ import annotations

import datetime as dt
import math
import re
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed

from .config import (
    Config,
)
from .constants import (
    FAME_WEIGHTS,
    KNOWN_FOR_MIN_VOTES,
    LOG,
    MIN_ACTORS,
    MIN_ACTOR_FAME,
    MIN_RU_QUOTA_MOVIE_VOTES,
    MIN_POPULARITY,
    MONTHS_EN,
    QLEVER_URL,
    RUWIKI_PAGEVIEWS_DAYS,
    RUWIKI_URL,
    RU_COUNTRY_IDS,
    RU_QUOTA_MIN_FAME,
    RU_QUOTA_MIN_RU_VIEWS,
    TMDB_API,
    WDQS_URL,
    WIKIDATA_API,
)
from .http import (
    WDQS_ONCE,
    describe_error,
    get_json,
)


# Профессия именинника по подразделению TMDB. Актёров не подписываем:
# в рубрике «Именинники дня» это и так понятно. Для остальных — обязательно,
# иначе в посте остаётся «Нил Гейман (66 лет)» без объяснения, кто это.
PERSON_ROLES = {
    "Directing": ("режиссёр", "режиссёр"),
    "Writing": ("сценарист", "сценаристка"),
    "Production": ("продюсер", "продюсер"),
    "Sound": ("композитор", "композитор"),
    "Camera": ("оператор", "оператор"),
    "Editing": ("монтажёр", "монтажёр"),
    "Art": ("художник-постановщик", "художница-постановщик"),
    "Costume & Make-Up": ("художник по костюмам", "художница по костюмам"),
    "Visual Effects": ("специалист по спецэффектам", "специалист по спецэффектам"),
    "Lighting": ("осветитель", "осветитель"),
    "Crew": ("кинематографист", "кинематографист"),
}


def age_word(age: int) -> str:
    if 11 <= age % 100 <= 19:
        return "лет"
    last = age % 10
    if last == 1:
        return "год"
    if 2 <= last <= 4:
        return "года"
    return "лет"


def age_label(person: dict) -> str:
    return f"{person['age']} {age_word(person['age'])}"


def name_with_role(person: dict) -> str:
    """«Сценарист Нил Гейман»; у актёров профессии нет — остаётся только имя."""
    name = person["name"]
    role = (person.get("role") or "").strip()
    if not role:
        return name
    return f"{role[0].upper()}{role[1:]} {name}"


def tmdb_auth(cfg: Config) -> tuple[dict, dict]:
    headers: dict = {}
    params: dict = {}
    if cfg.tmdb_key.startswith("eyJ"):
        headers["Authorization"] = f"Bearer {cfg.tmdb_key}"
    else:
        params["api_key"] = cfg.tmdb_key
    return headers, params


FRANCHISE_BREAK_RE = re.compile(r"\s*(?::|—|–|\s-\s|\.\s|\(|\|)")


FRANCHISE_NUMBER_RE = re.compile(
    r"[\s\-–—]*(?:\d{1,2}|[ivx]{1,4}|часть\s+\d{1,2})$", re.IGNORECASE
)


FRANCHISE_STOPWORDS = frozenset("и в во на с со из от до по the of a an and".split())


def franchise_key(title: str) -> str:
    """Группирует «Люди Икс», «Люди Икс 2» и «Люди Икс: ...» в одну франшизу."""
    base = FRANCHISE_BREAK_RE.split(title.strip(), maxsplit=1)[0]
    base = FRANCHISE_NUMBER_RE.sub("", base)
    words = [
        word
        for word in re.findall(r"\w+", base.lower())
        if word not in FRANCHISE_STOPWORDS
    ]
    return " ".join(words[:2]) or base.lower()


# Озвучка в TMDB помечается в character как «Имя (voice)» или «Имя (голос)».
# Голосовые роли в блокбастерах («Король Лев», «Планета обезьян») набирают
# огромную popularity, но подбора актёра по ним не описывают.
VOICE_RE = re.compile(r"\((?:voice|голос\w*)\)", re.IGNORECASE)


def _is_voice(movie: dict) -> bool:
    return bool(VOICE_RE.search(movie.get("character") or ""))


def pick_films(credits: dict, known_for, actor_name: str, limit: int = 2) -> str:
    """Выбирает фильмы: сначала «чем известен» (known_for), потом credits.

    known_for от TMDB — это как раз те работы, по которым актёра знают
    (Ребекка Ромейн → «Люди Икс»). Раньше он учитывался только если credits
    не давал двух фильмов, поэтому известность подменялась случайными ролями.
    """
    picked: list[tuple[str, int, int]] = []
    used: set = set()

    def keys_for(movie: dict, title: str) -> set[str]:
        # В реальном ответе TMDB у movie_credits нет belongs_to_collection,
        # поэтому франшизу определяем ещё и по названию.
        keys = {f"franchise:{franchise_key(title)}"}
        collection = (movie.get("belongs_to_collection") or {}).get("id")
        if collection:
            keys.add(f"collection:{collection}")
        if movie.get("id"):
            keys.add(f"movie:{movie['id']}")
        return keys

    def push(movie: dict, title: str, order: int, votes: int) -> bool:
        """Добавляет фильм; True, если набрали лимит."""
        keys = keys_for(movie, title)
        if keys & used or title in {item[0] for item in picked}:
            return False
        used.update(keys)
        picked.append((title, order, votes))
        return len(picked) >= limit

    # В known_for нет данных о франшизе — подтягиваем их из credits по id/названию.
    cast_index: dict = {}
    for movie in credits.get("cast", []):
        if movie.get("id"):
            cast_index[movie["id"]] = movie
        title = movie.get("title") or movie.get("original_title")
        if title:
            cast_index[title] = movie

    # 1. Чем актёр реально известен. Порог отсекает мусорные «Голос. Дети»,
    #    порядок в титрах и пометка (voice) — озвучки и камео в блокбастерах
    #    (отзыв 13.11: «Король Лев» Голдберг, «Планета обезьян» Зана).
    for movie in known_for:
        title = movie.get("title") or movie.get("name")
        if not title:
            continue
        votes = int(movie.get("vote_count") or 0)
        if votes < KNOWN_FOR_MIN_VOTES:
            continue
        meta = cast_index.get(movie.get("id")) or cast_index.get(title) or movie
        order = meta.get("order")
        if _is_voice(meta) or (order is not None and int(order) > 8):
            continue
        if push(meta, title, -1 if order is None else int(order), votes):
            break

    def collect(movies, default_order: int, multiplier: float):
        result = []
        for movie in movies:
            title = (
                movie.get("title")
                or movie.get("original_title")
                or movie.get("name")
                or movie.get("original_name")
            )
            if not title:
                continue
            votes = int(movie.get("vote_count") or 0)
            raw_order = movie.get("order")
            order = default_order if raw_order is None else int(raw_order)
            popularity = float(movie.get("popularity") or 0)
            if votes < 100 or order > 8 or _is_voice(movie):
                continue
            score = (9 - min(order, 8)) * (math.log10(votes + 10) ** 2) * (
                1 + popularity / 5000
            )
            result.append(
                (score * multiplier, title, order, votes, keys_for(movie, title))
            )
        result.sort(key=lambda item: item[0], reverse=True)
        return result

    def take(scored) -> None:
        for _, title, order, votes, keys in scored:
            if keys & used or title in {item[0] for item in picked}:
                continue
            used.update(keys)
            picked.append((title, order, votes))
            if len(picked) >= limit:
                return

    if len(picked) < limit:
        take(collect(credits.get("cast", []), 99, 1.0))
    if len(picked) < limit:
        directors = [
            movie for movie in credits.get("crew", []) if movie.get("job") == "Director"
        ]
        take(collect(directors, 0, 1.5))

    # 2. ТВ-работы: актёра могут знать в первую очередь по сериалу
    #    («Шестифутовый» Фрэнсис Конрой), а его фильмы — эпизоды.
    if len(picked) < limit:
        take(collect(credits.get("tv_cast", []), 99, 1.0))

    # 3. Совсем ничего не нашлось — тогда даже озвучка лучше «Кино»:
    #    берём known_for без порогов.
    if not picked:
        for movie in known_for:
            title = movie.get("title") or movie.get("name")
            if not title:
                continue
            meta = cast_index.get(movie.get("id")) or cast_index.get(title) or movie
            order = meta.get("order")
            if push(meta, title, -1 if order is None else int(order), int(movie.get("vote_count") or 0)):
                break

    if not picked:
        LOG.info("Фильмы для %s: нет подходящих, ставлю «Кино»", actor_name)
        return "«Кино»"

    LOG.info(
        "Фильмы для %s: %s",
        actor_name,
        "; ".join(
            f"«{title}» (order {order}, {votes} голосов)"
            if order >= 0
            else f"«{title}» (из known_for, {votes} голосов)"
            for title, order, votes in picked
        ),
    )
    return ", ".join(f"«{title}»" for title, _, _ in picked)


def fame_score(ru_views: int, sitelinks: int, popularity: float) -> float:
    """Известность вместо «хайпа»: просмотры ru-wiki, языки, популярность TMDB."""
    w_views, w_links, w_pop = FAME_WEIGHTS
    return (
        w_views * math.log10(1 + max(0, int(ru_views)))
        + w_links * math.log10(1 + max(0, int(sitelinks)))
        + w_pop * math.log10(1 + max(0.0, float(popularity)))
    )


def ruwiki_title_from_url(url: str) -> str | None:
    """https://ru.wikipedia.org/wiki/Тильда_Свинтон -> 'Тильда Свинтон'."""
    match = re.search(r"/wiki/(.+)$", url or "")
    if not match:
        return None
    return urllib.parse.unquote(match.group(1)).replace("_", " ").strip() or None


def get_ruwiki_pageviews(titles) -> dict[str, int]:
    """Суммарные просмотры статей ru-wiki за 30 дней.

    API иногда отдаёт корректные данные только для части пачки: остальные
    статьи приходят с пустым `pageviews` (выглядит как 0 просмотров). Поэтому
    нули перепроверяются по одной статье — такой запрос идёт с другим ключом
    кэша и обычно возвращает реальные числа.
    """
    titles = [title.strip() for title in titles if title and title.strip()]
    if not titles:
        return {}

    result: dict[str, int] = {}
    missing: set[str] = set()

    def request(chunk) -> bool:
        try:
            data = get_json(
                RUWIKI_URL,
                params={
                    "action": "query",
                    "prop": "pageviews",
                    "pvipdays": RUWIKI_PAGEVIEWS_DAYS,
                    "titles": "|".join(chunk),
                    "format": "json",
                    "formatversion": "2",
                    "redirects": "1",
                },
                timeout=15,
            )
        except Exception as exc:  # noqa: BLE001
            LOG.warning("ru-wiki просмотры недоступны: %s", describe_error(exc))
            return False

        query = data.get("query") or {}
        pages: dict[str, int] = {}
        for page in query.get("pages") or []:
            title = (page.get("title") or "").strip().lower()
            if not title:
                continue
            values = page.get("pageviews") or {}
            pages[title] = sum(
                value for value in values.values() if isinstance(value, int)
            )
            if page.get("missing"):
                missing.add(title)

        # API может нормализовать/редиректить название статьи — связываем с исходным.
        mapping: dict[str, str] = {}
        for entry in query.get("normalized") or []:
            mapping[str(entry.get("from", "")).strip().lower()] = str(
                entry.get("to", "")
            ).strip().lower()
        for entry in query.get("redirects") or []:
            mapping[str(entry.get("from", "")).strip().lower()] = str(
                entry.get("to", "")
            ).strip().lower()

        for original in chunk:
            key = original.strip().lower()
            target = key
            for _ in range(5):
                if target not in mapping:
                    break
                target = mapping[target]
            if target in pages:
                result[key] = pages[target]
        return True

    for start in range(0, len(titles), 10):
        request(titles[start : start + 10])

    retry = [
        title
        for title in titles
        if result.get(title.strip().lower(), 0) == 0
        and title.strip().lower() not in missing
    ]
    failures = 0
    for title in retry:
        if request([title]):
            failures = 0
        else:
            failures += 1
            if failures >= 2:
                break

    zero = [
        title
        for title in titles
        if result.get(title.strip().lower(), 0) == 0
        and title.strip().lower() not in missing
    ]
    if zero:
        LOG.info(
            "ru-wiki: нулевые просмотры у %s статей: %s",
            len(zero),
            ", ".join(zero[:8]),
        )
    return result


def _year_from_tmdb_date(value) -> int | None:
    match = re.match(r"^\+?(\d{4})", str(value or ""))
    return int(match.group(1)) if match else None


def person_role(details: dict) -> str:
    """Профессия для подписи именинника. У актёров — пустая строка."""
    department = (details.get("known_for_department") or "").strip()
    if not department or department == "Acting":
        return ""
    male, female = PERSON_ROLES.get(
        department, ("кинематографист", "кинематографист")
    )
    return female if details.get("gender") == 1 else male


CYRILLIC_RE = re.compile(r"[а-яё]", re.IGNORECASE)
# Буквы, которых нет в русском: «Іван Остроховський» — украинский псевдоним TMDB.
NON_RUSSIAN_CYRILLIC_RE = re.compile(r"[іїєґў]", re.IGNORECASE)
PATRONYMIC_RE = re.compile(r"(?:ович|евич|ьич|ич|овна|евна|ична|инична)$", re.IGNORECASE)


def strip_patronymic(name: str) -> str:
    """«Виктор Иванович Сухоруков» → «Виктор Сухоруков»: в посте все без отчества."""
    words = name.split()
    if len(words) == 3 and PATRONYMIC_RE.search(words[1]) and CYRILLIC_RE.search(words[1]):
        return f"{words[0]} {words[2]}"
    return name


def choose_display_name(wikidata_name: str, tmdb_name: str, aliases) -> tuple[str, str]:
    """Имя для поста и откуда оно взято.

    Русское имя из Wikidata — то же, что в заголовке статьи ru-wiki
    («Густаф Скарсгард», «Стэнли Туччи»). Псевдонимы TMDB — сборная солянка
    транслитераций («Густаф Скашгорд», «Стенли Туччи»), раньше бот брал первый
    кириллический из них и портил имена. Теперь порядок: Wikidata → русское
    имя TMDB → первый кириллический псевдоним → что есть.
    """
    if wikidata_name and CYRILLIC_RE.search(wikidata_name):
        return strip_patronymic(wikidata_name), "Wikidata"
    if tmdb_name and CYRILLIC_RE.search(tmdb_name):
        return strip_patronymic(tmdb_name), "TMDB"
    for alias in aliases or []:
        if CYRILLIC_RE.search(alias) and not NON_RUSSIAN_CYRILLIC_RE.search(alias):
            return strip_patronymic(alias.strip()), "псевдоним TMDB"
    return (tmdb_name or wikidata_name).strip(), "TMDB" if tmdb_name else "Wikidata"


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
        fame = fame_score(ru_views, sitelinks, popularity)
        # ВРЕМЕННАЯ диагностика подбора фильмов (снять после разбора).
        if fame >= MIN_ACTOR_FAME:
            by_id = {movie.get("id"): movie for movie in credits["cast"]}
            LOG.info(
                "known_for %s: %s",
                display_name,
                "; ".join(
                    "«%s» (votes %s, media %s, order %s, «%s»)"
                    % (
                        movie.get("title") or movie.get("name"),
                        movie.get("vote_count"),
                        movie.get("media_type"),
                        (by_id.get(movie.get("id")) or {}).get("order"),
                        (by_id.get(movie.get("id")) or {}).get("character"),
                    )
                    for movie in (person.get("known_for") or [])
                ),
            )
            top = sorted(
                credits["cast"],
                key=lambda movie: int(movie.get("vote_count") or 0),
                reverse=True,
            )[:12]
            LOG.info(
                "top_credits %s: %s",
                display_name,
                "; ".join(
                    "«%s» (votes %s, order %s, rating %s, «%s»)"
                    % (
                        movie.get("title"),
                        movie.get("vote_count"),
                        movie.get("order"),
                        movie.get("vote_average"),
                        movie.get("character"),
                    )
                    for movie in top
                ),
            )
        movies = pick_films(
            credits,
            person.get("known_for") or [],
            display_name,
        )
        age = max(0, now_year - birth_year)
        LOG.info(
            "Именинник: %s (id %s), fame=%.2f (ru-wiki %s, языков %s, TMDB %.1f), "
            "ролей %s голосов, %s %s, фильмы: %s",
            display_name,
            person["id"],
            fame,
            ru_views,
            sitelinks,
            popularity,
            max_movie_votes,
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
            "sitelinks": sitelinks,
            "is_ru": is_ru,
            "role": person_role(details),
            "movies": movies,
            "photo_url": f"https://image.tmdb.org/t/p/w780{person['profile_path']}",
        }
    except Exception as exc:  # noqa: BLE001
        LOG.warning("TMDB (%s): %s", name, describe_error(exc))
        return None


def _wikidata_birthday_candidates(
    now: dt.datetime, subject_filter: str, limit: int
) -> list[dict]:
    """Ищет QID-ы родившихся в этот день. Без OPTIONAL и label service — они валят WDQS."""
    query = f"""
PREFIX wd: <http://www.wikidata.org/entity/>
PREFIX wdt: <http://www.wikidata.org/prop/direct/>
PREFIX wikibase: <http://wikiba.se/ontology#>
SELECT DISTINCT ?person ?dob ?sitelinks WHERE {{
  ?person wdt:P31 wd:Q5 ;
          wdt:P569 ?dob ;
          wdt:P106 ?occupation ;
          wikibase:sitelinks ?sitelinks .
  VALUES ?occupation {{ wd:Q33999 wd:Q10800557 wd:Q2526255 }}
  {subject_filter}
  FILTER NOT EXISTS {{ ?person wdt:P570 ?death }}
  FILTER(MONTH(?dob) = {now.month} && DAY(?dob) = {now.day} && YEAR(?dob) >= 1930)
}}
ORDER BY DESC(?sitelinks)
LIMIT {limit}
"""
    data = None
    last_error: Exception | None = None
    # QLever первым: этот запрос (все люди с фильтром по дню рождения) WDQS
    # не успевает за 45 с, а с адресов GitHub рвёт соединение через 2 с.
    # QLever отвечает за ~3 с. WDQS остаётся запасным.
    for endpoint in (QLEVER_URL, WDQS_URL):
        try:
            data = get_json(
                endpoint,
                session=WDQS_ONCE,
                params={"query": query, "format": "json"},
                headers={"Accept": "application/sparql-results+json"},
                timeout=45,
            )
            if endpoint == WDQS_URL:
                LOG.info("Wikidata: QLever не ответил, использую WDQS")
            break
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            LOG.warning("Wikidata %s: %s", endpoint.split("/")[2], describe_error(exc))
    if data is None:
        raise last_error or RuntimeError("Wikidata недоступен")

    result: list[dict] = []
    for row in (data.get("results") or {}).get("bindings", []):
        dob = (row.get("dob") or {}).get("value", "")
        year_match = re.match(r"^\+?(\d{4})", dob)
        qid = ((row.get("person") or {}).get("value") or "").rsplit("/", 1)[-1]
        if not year_match or not re.match(r"^Q\d+$", qid):
            continue
        try:
            sitelinks = int(float((row.get("sitelinks") or {}).get("value", 0)))
        except (TypeError, ValueError):
            sitelinks = 0
        result.append(
            {
                "qid": qid,
                "year": int(year_match.group(1)),
                "sitelinks": sitelinks,
                "is_ru": bool(subject_filter),
            }
        )
    return result


def _wikidata_details(qids) -> dict[str, dict]:
    """Имена и точные названия ru-wiki статей через обычный API, а не WDQS."""
    result: dict[str, dict] = {}
    unique = list(dict.fromkeys(qid for qid in qids if qid))

    for start in range(0, len(unique), 50):
        chunk = unique[start : start + 50]
        try:
            data = get_json(
                WIKIDATA_API,
                params={
                    "action": "wbgetentities",
                    "ids": "|".join(chunk),
                    "props": "labels|sitelinks",
                    "languages": "ru|en",
                    "sitefilter": "ruwiki",
                    "format": "json",
                },
                timeout=20,
            )
        except Exception as exc:  # noqa: BLE001
            LOG.warning("Wikidata API недоступен: %s", describe_error(exc))
            continue

        for qid, entity in (data.get("entities") or {}).items():
            labels = entity.get("labels") or {}
            name = (labels.get("ru") or {}).get("value") or (
                labels.get("en") or {}
            ).get("value")
            if not name:
                continue
            ru_title = ((entity.get("sitelinks") or {}).get("ruwiki") or {}).get("title")
            result[qid] = {"name": name.strip(), "ru_title": ru_title}
    return result


def _wikidata_actor_query(now: dt.datetime, subject_filter: str, limit: int) -> list[dict]:
    base = _wikidata_birthday_candidates(now, subject_filter, limit)
    details = _wikidata_details(item["qid"] for item in base)

    candidates: list[dict] = []
    for item in base:
        info = details.get(item["qid"])
        if not info:
            continue
        candidates.append(
            {
                "name": info["name"],
                "year": item["year"],
                "sitelinks": item["sitelinks"],
                "qid": item["qid"],
                "ru_title": info["ru_title"],
                "is_ru": item["is_ru"],
            }
        )
    return candidates


def get_wikidata_candidates(now: dt.datetime, limit: int = 60) -> list[dict]:
    """Мировая известность: сортировка по числу языковых версий статьи."""
    return _wikidata_actor_query(now, "", limit)


def get_wikidata_ru_candidates(now: dt.datetime, limit: int = 40) -> list[dict]:
    """Актёры с гражданством РФ/СССР: в мировом топе их почти нет, а аудитория их знает."""
    countries = ", ".join(f"wd:{country}" for country in RU_COUNTRY_IDS)
    subject_filter = f"?person wdt:P27 ?country .\n  FILTER(?country IN ({countries}))"
    return _wikidata_actor_query(now, subject_filter, limit)


def get_wikipedia_candidates(now: dt.datetime) -> list[dict]:
    page = f"{MONTHS_EN[now.month]}_{now.day}"
    data = get_json(
        "https://en.wikipedia.org/w/api.php",
        params={
            "action": "parse",
            "page": page,
            "prop": "wikitext",
            "format": "json",
            "formatversion": "2",
        },
        timeout=15,
    )
    wikitext = (data.get("parse") or {}).get("wikitext") or ""
    if not isinstance(wikitext, str):
        return []

    start = re.search(r"^==\s*Births\s*==\s*$", wikitext, re.MULTILINE)
    if start:
        rest = wikitext[start.end():]
        end = re.search(r"^==[^=].*?==\s*$", rest, re.MULTILINE)
        births = rest[: end.start()] if end else rest
    else:
        births = wikitext

    candidates: list[dict] = []
    for line in births.splitlines():
        if not line.startswith("*"):
            continue
        low = line.lower()
        if not any(role in low for role in ("actor", "actress", "director", "filmmaker")):
            continue
        if "died" in low or "(d." in low:
            continue

        year_match = re.match(r"\*\s*(?:c\.\s*)?(\d{4})\b", line) or re.search(
            r"\b(19[3-9]\d|200\d)\b", line
        )
        if not year_match:
            continue

        for target, label in re.findall(r"\[\[([^\]|]+)(?:\|([^\]]+))?\]\]", line):
            target = target.strip()
            low_target = target.lower()
            if target.isdigit():
                continue
            if low_target.startswith(("category:", "file:", "template:", "list of")):
                continue
            if re.match(r"^[A-Z][a-z]+ \d{1,2}$", target):
                continue
            name = (label or target).strip()
            if name and name.lower() not in {"actor", "actress", "director", "filmmaker"}:
                candidates.append(
                    {
                        "name": name,
                        "year": int(year_match.group(1)),
                        "sitelinks": 0,
                        "qid": None,
                        "ru_title": None,
                        "is_ru": False,
                    }
                )
                break

    return candidates


def dedupe_candidates(candidates) -> list[dict]:
    seen: dict = {}
    result: list[dict] = []
    for candidate in candidates:
        name = (candidate.get("name") or "").strip()
        if not name:
            continue
        key = candidate.get("qid") or (
            re.sub(r"\s+", " ", name).lower(),
            candidate.get("year"),
        )
        existing = seen.get(key)
        if existing is not None:
            # Один и тот же человек может прийти из мирового и российского списков.
            if candidate.get("is_ru"):
                existing["is_ru"] = True
            if not existing.get("ru_title") and candidate.get("ru_title"):
                existing["ru_title"] = candidate["ru_title"]
            continue
        seen[key] = candidate
        result.append(candidate)
    return result


def stratify_candidates(candidates, total: int = 60) -> list[dict]:
    """Берём людей из разных десятилетий, а не только самых молодых."""
    buckets: dict[int, list[dict]] = {}
    for candidate in candidates:
        buckets.setdefault(int(candidate["year"]) // 10, []).append(candidate)

    result: list[dict] = []
    decades = sorted(buckets)
    while len(result) < total:
        progressed = False
        for decade in decades:
            bucket = buckets[decade]
            if bucket and len(result) < total:
                result.append(bucket.pop(0))
                progressed = True
        if not progressed:
            break
    return result


def apply_ru_quota(
    people: list[dict],
    limit: int,
    quota: int,
    min_fame: float = RU_QUOTA_MIN_FAME,
    min_ru_views: int = RU_QUOTA_MIN_RU_VIEWS,
) -> list[dict]:
    """Гарантирует `quota` россиян, но только если они реально мегазвёзды."""
    final = list(people[:limit])
    if quota <= 0:
        return final

    # «Супермегазвезда» = высокий fame, заметный интерес в русской википедии
    # и кино-след: иначе квоту забирают суперизвестные певицы и телеведущие
    # (14.11: Лолита Милявская с ролями по 55 и 19 голосов).
    ru_people = [
        person
        for person in people
        if person.get("is_ru")
        and person["fame"] >= min_fame
        and person.get("ru_views", 0) >= min_ru_views
        and person.get("max_movie_votes", 0) >= MIN_RU_QUOTA_MOVIE_VOTES
    ]
    have_ru = sum(1 for person in final if person.get("is_ru"))
    chosen = {person["id"] for person in final}
    changed = False

    for person in ru_people:
        if have_ru >= quota:
            break
        if person["id"] in chosen:
            continue

        if len(final) < limit:
            final.append(person)
        else:
            # Вытесняем наименее известного не-россиянина, а не просто режем список.
            spot = next(
                (
                    index
                    for index in range(len(final) - 1, -1, -1)
                    if not final[index].get("is_ru")
                ),
                None,
            )
            if spot is None:
                break
            chosen.discard(final[spot]["id"])
            final[spot] = person

        chosen.add(person["id"])
        have_ru += 1
        changed = True
        LOG.info("Квота РФ: добавлен %s (fame %.2f)", person["name"], person["fame"])

    if changed:
        final.sort(key=lambda person: person["fame"], reverse=True)

    if have_ru < quota:
        best_ru = max(
            (person for person in people if person.get("is_ru")),
            key=lambda person: person["fame"],
            default=None,
        )
        if best_ru:
            LOG.info(
                "Квота РФ: не применена, лучший кандидат %s — fame %.2f "
                "(порог %.2f), ru-wiki %s (порог %s)",
                best_ru["name"],
                best_ru["fame"],
                min_fame,
                best_ru.get("ru_views", 0),
                min_ru_views,
            )
        else:
            LOG.info("Квота РФ: российских кандидатов нет")
    return final


def split_weak_ru(
    people: list[dict],
    min_fame: float = RU_QUOTA_MIN_FAME,
    min_ru_views: int = RU_QUOTA_MIN_RU_VIEWS,
) -> tuple[list[dict], list[dict]]:
    """Делит список на оставшихся и россиян ниже порога «мегазвезды».

    Порог нужен не только квоте: если мировой запрос к Wikidata упал и остались
    одни россияне, иначе пост заполнят телеведущие и нишевые актёры.
    «Мегазвезда» дополнительно обязана иметь кино-след: роль с голосами
    TMDB не ниже MIN_RU_QUOTA_MOVIE_VOTES.
    """
    kept: list[dict] = []
    dropped: list[dict] = []
    for person in people:
        if not person.get("is_ru"):
            kept.append(person)
        elif (
            person.get("fame", 0) >= min_fame
            and person.get("ru_views", 0) >= min_ru_views
            and person.get("max_movie_votes", 0) >= MIN_RU_QUOTA_MOVIE_VOTES
        ):
            kept.append(person)
        else:
            dropped.append(person)
    return kept, dropped


def limit_to_known_actors(
    people: list[dict],
    min_fame: float = MIN_ACTOR_FAME,
    min_count: int = MIN_ACTORS,
) -> list[dict]:
    """Отбрасывает из топа актёров ниже порога известности.

    Если после отсечения осталось меньше `min_count` человек, возвращаем
    верхушку как есть: пустой блок именинников хуже слабого дня.
    """
    if not people:
        return people
    strong = [person for person in people if person.get("fame", 0) >= min_fame]
    return strong if len(strong) >= min_count else people[:min_count]


def get_birthday_actors(cfg: Config, now: dt.datetime, limit: int = 4) -> list[dict]:
    world: list[dict] = []
    ru: list[dict] = []

    try:
        world = get_wikidata_candidates(now)
    except Exception as exc:  # noqa: BLE001
        LOG.warning("Wikidata недоступен: %s", describe_error(exc))
    try:
        ru = get_wikidata_ru_candidates(now)
    except Exception as exc:  # noqa: BLE001
        LOG.warning("Wikidata (РФ) недоступен: %s", describe_error(exc))

    LOG.info("Wikidata: %s мировых + %s российских кандидатов", len(world), len(ru))

    if world and len(world) + len(ru) >= 10:
        selected = dedupe_candidates(
            sorted(world, key=lambda item: item["sitelinks"], reverse=True)[:24]
            + sorted(ru, key=lambda item: item["sitelinks"], reverse=True)[:16]
        )
    else:
        wiki: list[dict] = []
        try:
            wiki = get_wikipedia_candidates(now)
            LOG.info("Wikipedia: %s кандидатов", len(wiki))
        except Exception as exc:  # noqa: BLE001
            LOG.warning("Wikipedia недоступна: %s", describe_error(exc))
        selected = stratify_candidates(dedupe_candidates(world + ru + wiki), 60)

    LOG.info(
        "Проверяю %s кандидатов: %s",
        len(selected),
        ", ".join(f"{item['name']} ({item['year']})" for item in selected[:30]),
    )

    # Один запрос к ru-wiki на всех кандидатов: это и есть «узнаваемость в РФ».
    pageviews = get_ruwiki_pageviews(
        [item.get("ru_title") or item["name"] for item in selected]
    )
    LOG.info(
        "ru-wiki: просмотры найдены для %s из %s статей",
        len(pageviews),
        len(selected),
    )

    people: list[dict] = []
    with ThreadPoolExecutor(max_workers=6) as executor:
        futures = {}
        for candidate in selected:
            title = (candidate.get("ru_title") or candidate["name"]).strip().lower()
            future = executor.submit(
                fetch_tmdb_actor,
                cfg,
                candidate["name"],
                candidate["year"],
                now.year,
                candidate["sitelinks"],
                pageviews.get(title, 0),
                candidate["is_ru"],
            )
            futures[future] = candidate

        for future in as_completed(futures):
            try:
                person = future.result()
            except Exception as exc:  # noqa: BLE001
                # Раньше это был DEBUG и сбой не попадал в лог: кандидат
                # пропадал молча. WARNING видит и лог, и сводка здоровья.
                LOG.warning(
                    "TMDB: ошибка обработки кандидата %s: %s",
                    futures[future].get("name"),
                    describe_error(exc),
                )
                continue
            if person:
                people.append(person)

    by_id = {person["id"]: person for person in people}
    ranked = sorted(by_id.values(), key=lambda person: person["fame"], reverse=True)

    ranked, weak_ru = split_weak_ru(ranked, cfg.ru_quota_min_fame)
    if weak_ru:
        LOG.info(
            "РФ: отброшено %s кандидатов ниже порога (fame ≥ %.2f и ru-wiki ≥ %s): %s",
            len(weak_ru),
            cfg.ru_quota_min_fame,
            RU_QUOTA_MIN_RU_VIEWS,
            ", ".join(
                f"{person['name']} ({person['fame']:.2f}/{person.get('ru_views', 0)}"
                f", ролей {person.get('max_movie_votes', 0)})"
                for person in weak_ru[:8]
            ),
        )

    final = ranked[:limit]
    if cfg.ru_quota > 0:
        final = apply_ru_quota(ranked, limit, cfg.ru_quota, cfg.ru_quota_min_fame)

    kept = limit_to_known_actors(final, cfg.min_actor_fame)
    kept_ids = {person["id"] for person in kept}
    dropped = [person for person in final if person["id"] not in kept_ids]
    if dropped:
        LOG.info(
            "Ниже порога fame %.2f отброшено: %s",
            cfg.min_actor_fame,
            ", ".join(f"{person['name']} ({person['fame']:.2f})" for person in dropped),
        )
    final = kept

    LOG.info(
        "Топ по fame: %s",
        "; ".join(
            f"{person['name']} — {person['fame']:.2f}"
            + (" [РФ]" if person.get("is_ru") else "")
            for person in final
        )
        or "нет",
    )
    return final
