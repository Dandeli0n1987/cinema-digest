"""Фильмы и роли актёра: франшизы, заметность по титрам, звёздность, `pick_films`."""

from __future__ import annotations

import math
import re
from ..constants import FAME_WEIGHTS, KNOWN_FOR_MIN_VOTES, LOG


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


# Крупные вселенные называются по-разному, и по названию их не сгруппировать:
# «Мстители», «Первый мститель: Противостояние», «Железный человек 2» — это один
# Marvel. 22.11 у Скарлетт Йоханссон в пост шли «Мстители» и «Первый мститель»
# (одна франшиза), поэтому у франшиз свой словарь.
FILM_FRANCHISE_PATTERNS = (
    (
        "Marvel",
        re.compile(
            r"мстител|марвел|\bmarvel\b|\bmcu\b|железн\w* человек|человек-паук|"
            r"\bтор\b|\bтор:|доктор стрэндж|чёрная вдова|черная вдова|капитан америка|"
            r"стражи галактики|дэдпул|шан-чи|капитан марвел|человек-муравей|"
            r"соколин\w* глаз|вечные\b|муравей и оса|легенды студии marvel",
            re.IGNORECASE,
        ),
    ),
    (
        "DC",
        re.compile(
            r"бэтмен|супермен|аквамен|чудо-женщин|флэш|отряд самоубийц|шазам|"
            r"зелён\w* фонар|зелен\w* фонар|джокер|чёрный адамов|мир дикого запада dc",
            re.IGNORECASE,
        ),
    ),
    (
        "Звёздные войны",
        re.compile(
            r"звёздн\w* войн|звездн\w* войн|изгой-один|хан соло|мандалор|скайуокер|"
            r"пробуждение силы|последн\w* джедай|ситх",
            re.IGNORECASE,
        ),
    ),
    (
        "Гарри Поттер",
        re.compile(r"гарри поттер|фантастическ\w* твари|хогвартс|дары смерти", re.IGNORECASE),
    ),
    ("Хэллоуин", re.compile(r"хэллоуин", re.IGNORECASE)),
    ("Сумерки", re.compile(r"сумерк", re.IGNORECASE)),
    ("Форсаж", re.compile(r"форсаж|fast & furious", re.IGNORECASE)),
    ("Дюна", re.compile(r"\bдюн[аеуы]\b", re.IGNORECASE)),
    ("Аватар", re.compile(r"\bаватар\b", re.IGNORECASE)),
    ("Голодные игры", re.compile(r"голодн\w* игр", re.IGNORECASE)),
    ("Властелин колец", re.compile(r"властелин\w* колец|хоббит", re.IGNORECASE)),
    ("Матрица", re.compile(r"\bматриц", re.IGNORECASE)),
    ("Терминатор", re.compile(r"терминатор", re.IGNORECASE)),
    ("Бонд", re.compile(r"\bбонд\w*|\b007\b|казино рояль|скайфолл|спектр\b|не время умирать", re.IGNORECASE)),
    ("Пираты Карибского моря", re.compile(r"пират\w* карибск", re.IGNORECASE)),
    ("Миссия невыполнима", re.compile(r"миссия невыполнима", re.IGNORECASE)),
    ("Индиана Джонс", re.compile(r"индиан\w* джонс", re.IGNORECASE)),
    ("Джон Уик", re.compile(r"джон уик", re.IGNORECASE)),
)


def film_franchise(title: str) -> str | None:
    """Франшиза фильма по названию: «Мстители» и «Первый мститель» — Marvel."""
    for name, pattern in FILM_FRANCHISE_PATTERNS:
        if pattern.search(title or ""):
            return name
    return None


# Заметность роли по месту в титрах TMDB (0 — главная роль). 22.11 у Мадса
# Миккельсена в пост шли «Доктор Стрэндж» (4-я строка) и «Изгой-один» (9-я):
# фильмы знаменитые, а роли — второстепенные злодеи. «007: Казино Рояль»
# (2-я строка, Ле Шиффр) — как раз та роль, по которой его знают.
ROLE_ORDER_BIG = 2


ROLE_ORDER_MIDDLE = 5


ROLE_ORDER_SMALL = 8


ROLE_WEIGHT_BIG = 1.0


ROLE_WEIGHT_MIDDLE = 0.7


ROLE_WEIGHT_SMALL = 0.45


ROLE_WEIGHT_EPISODE = 0.25


def role_weight(order) -> float:
    """Вес роли по месту в титрах: главная, заметная, эпизод."""
    order = 0 if order is None else int(order)
    if order <= ROLE_ORDER_BIG:
        return ROLE_WEIGHT_BIG
    if order <= ROLE_ORDER_MIDDLE:
        return ROLE_WEIGHT_MIDDLE
    if order <= ROLE_ORDER_SMALL:
        return ROLE_WEIGHT_SMALL
    return ROLE_WEIGHT_EPISODE


def role_score(votes: int, order) -> float:
    """Знаменитость фильма × заметность роли."""
    return int(votes) * role_weight(order)


def best_role_score(credits: dict) -> float:
    """Кино-вес лучшей роли актёра — по той же формуле, что и выбор фильмов.

    Озвучки и камео не считаются: у Майли Сайрус (23.11) кино-вес иначе
    набирала голосовая роль, хотя в фильмы такие работы не идут. Роли дальше
    10-й строки — тоже не в счёт: у Франко Неро так набирался вес камео
    «Джанго освобождённого» (29 019 голосов, 18-я строка), которого в посту
    нет, зато есть «Джон Уик 2» восьмой строкой.
    """
    return max(
        (
            role_score(int(movie.get("vote_count") or 0), movie.get("order"))
            for movie in (credits.get("cast") or [])
            if not _is_voice(movie)
            and not _is_cameo(movie)
            and int(movie.get("order") or 0) <= ROLE_ORDER_LIMIT
        ),
        default=0.0,
    )


# Озвучка в TMDB помечается в character как «Имя (voice)» или «Имя (голос)».
# Голосовые роли в блокбастерах («Король Лев», «Планета обезьян») набирают
# огромную popularity, но подбора актёра по ним не описывают.
VOICE_RE = re.compile(r"\((?:voice|голос\w*)\)", re.IGNORECASE)


# Uncredited и камео: TMDB пишет это в character («Jedediah Smith (uncredited)»
# у Оуэна Уилсона в «Ночь в Музее») — по такой роли актёра не знают.
CAMEO_RE = re.compile(r"uncredited|\bcameo\b|\(deleted", re.IGNORECASE)


# Роль не дальше 10-го места в титрах — ещё заметная. Дальше эпизоды.
ROLE_ORDER_LIMIT = 10


def _is_voice(movie: dict) -> bool:
    return bool(VOICE_RE.search(movie.get("character") or ""))


def _is_cameo(movie: dict) -> bool:
    return bool(CAMEO_RE.search(movie.get("character") or ""))


def pick_films(credits: dict, known_for, actor_name: str, limit: int = 2) -> str:
    """Выбирает фильмы, по которым актёра знают: знаменитость, но с ролью.

    Решение автора 18.11: фильм важнее места в титрах, но роль должна быть
    заметной — не дальше 10-го места, без озвучек и камео. Раньше первым шёл
    known_for TMDB, а второй фильм добирался по billing order: у Оуэна Уилсона
    так вышло «Марли и я» (1-я строка титров, 4929 оценок) вместо «Армагеддона»
    (8975) и «Чуда» (8474), а «Полночь в Париже» заслоняла более известное кино.
    """
    picked: list[tuple[str, int, int]] = []
    used: set = set()

    def keys_for(movie: dict, title: str, media_type: str = "movie") -> set[str]:
        # В реальном ответе TMDB у movie_credits нет belongs_to_collection,
        # поэтому франшизу определяем ещё и по названию.
        keys = {f"franchise:{franchise_key(title)}"}
        brand = film_franchise(title)
        if brand:
            keys.add(f"brand:{brand}")
        collection = (movie.get("belongs_to_collection") or {}).get("id")
        if collection:
            keys.add(f"collection:{collection}")
        if movie.get("id"):
            keys.add(f"{media_type}:{movie['id']}")
        return keys

    # В known_for нет order, а он нужен для гейта «заметная роль»: подтягиваем
    # запись из credits по id или названию.
    cast_index: dict = {}
    for movie in credits.get("cast", []):
        if movie.get("id"):
            cast_index[("id", movie["id"])] = movie
        for title in (movie.get("title"), movie.get("original_title")):
            if title:
                cast_index[("title", title)] = movie

    pool: list[tuple] = []

    def offer(movie: dict, title: str, order, media_type: str = "movie") -> None:
        votes = int(movie.get("vote_count") or 0)
        if votes < KNOWN_FOR_MIN_VOTES:
            return
        if order is not None and int(order) > ROLE_ORDER_LIMIT:
            return
        if _is_voice(movie) or _is_cameo(movie):
            return
        pool.append(
            (
                -votes,
                -float(movie.get("popularity") or 0),
                title,
                0 if order is None else int(order),
                votes,
                keys_for(movie, title, media_type),
            )
        )

    for movie in credits.get("cast", []):
        title = movie.get("title") or movie.get("original_title")
        if title:
            offer(movie, title, movie.get("order"))

    tv_index: dict = {}
    for show in credits.get("tv_cast", []):
        title = show.get("name") or show.get("original_name")
        if title:
            if show.get("id"):
                tv_index[("id", show["id"])] = show
            for name in (show.get("name"), show.get("original_name")):
                if name:
                    tv_index[("title", name)] = show
            offer(show, title, show.get("order"), "tv")

    # Сериал в known_for (у актёра-сериального это главная работа) в
    # movie_credits не лежит — предлагаем его без гейта по титрам.
    for movie in known_for:
        title = movie.get("title") or movie.get("name")
        if not title:
            continue
        media_type = "tv" if movie.get("media_type") == "tv" else "movie"
        index = tv_index if media_type == "tv" else cast_index
        meta = index.get(("id", movie.get("id"))) or index.get(("title", title))
        offer(meta or movie, title, (meta or {}).get("order"), media_type)

    pool.sort()
    picked: list[tuple[str, int, int]] = []
    used: set = set()

    # Оба фильма — по одной формуле «голоса фильма × заметность роли» (23.11).
    # До этого первый брался по чистым голосам: у Франко Неро так выходил
    # «Джон Уик 2» 8-й строкой титров (14 865 голосов) впереди «Джанго»,
    # а эпизод в блокбастере снова изображал из актёра кинозвезду.
    by_role = sorted(
        pool, key=lambda entry: (-role_score(entry[4], entry[3]), entry[0], entry[1])
    )
    while len(picked) < limit:
        entry = next((item for item in by_role if not (item[5] & used)), None)
        if entry is None:
            break
        used.update(entry[5])
        picked.append((entry[2], entry[3], entry[4]))

    if len(picked) < limit:
        crew = sorted(
            (
                movie
                for movie in credits.get("crew", [])
                if movie.get("job") == "Director"
                and int(movie.get("vote_count") or 0) >= KNOWN_FOR_MIN_VOTES
            ),
            key=lambda movie: int(movie.get("vote_count") or 0),
            reverse=True,
        )
        for movie in crew:
            title = movie.get("title") or movie.get("original_title")
            if not title:
                continue
            keys = keys_for(movie, title)
            if keys & used:
                continue
            used.update(keys)
            picked.append((title, 0, int(movie.get("vote_count") or 0)))
            if len(picked) >= limit:
                break

    # 2. Совсем ничего не нашлось — тогда даже озвучка лучше «Кино»:
    #    берём known_for без порогов.
    if not picked:
        for movie in known_for:
            title = movie.get("title") or movie.get("name")
            if not title:
                continue
            meta = cast_index.get(("id", movie.get("id"))) or cast_index.get(("title", title))
            movie = meta or movie
            keys = keys_for(movie, title)
            if keys & used:
                continue
            used.update(keys)
            order = movie.get("order")
            picked.append((title, 0 if order is None else int(order), int(movie.get("vote_count") or 0)))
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


# Кинозвёздность к fame: масса лучшего фильма. 22.11 Марк Руффало (fame 2.66,
# «Мстители» 40 443 голосов) проиграл Джейми Кэмпбеллу Бауэру (2.68, «Очень
# странные дела» 21 087) и в четвёрку именинников не попал — хотя читатель
# ждал Халка, а не актёра сериала. fame считается по ru-wiki и TMDB, кино
# в нём не учтено вовсе.
FILM_FAME_WEIGHT = 0.2


def star_score(person: dict) -> float:
    """Звёздность именинника: fame плюс вес его лучшей кинороли.

    Берём `top_role_votes` (голоса фильма × заметность роли), а не максимум
    голосов среди фильмов: эпизод в блокбастере кинозвездой не делает.
    """
    votes = max(
        0,
        int(
            person.get("top_role_votes")
            if person.get("top_role_votes") is not None
            else person.get("max_movie_votes") or 0
        ),
    )
    return person.get("fame", 0.0) + FILM_FAME_WEIGHT * math.log10(1 + votes)


def rank_by_star(people: list[dict]) -> list[dict]:
    """Топ именинников: кино важнее просмотров ru-wiki."""
    return sorted(people, key=star_score, reverse=True)
