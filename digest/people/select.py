"""Итоговый отбор именинников: квоты РФ, пороги известности и кино-роли, `get_birthday_actors`."""

from __future__ import annotations

import datetime as dt
from ..config import Config
from ..constants import LOG, MIN_ACTORS, MIN_ACTOR_CINEMA_VOTES, MIN_ACTOR_FAME, MIN_RU_QUOTA_MOVIE_VOTES, RU_QUOTA_MIN_FAME, RU_QUOTA_MIN_RU_VIEWS
from ..http import describe_error
from concurrent.futures import ThreadPoolExecutor, as_completed
from .candidates import dedupe_candidates, get_ruwiki_pageviews, get_wikidata_candidates, get_wikidata_ru_candidates, get_wikipedia_candidates, stratify_candidates
from .films import rank_by_star, star_score
from .tmdb import fetch_tmdb_actor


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
        final.sort(key=star_score, reverse=True)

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


def limit_to_cinema_actors(
    people: list[dict],
    min_votes: int = MIN_ACTOR_CINEMA_VOTES,
    min_count: int = MIN_ACTORS,
) -> list[dict]:
    """Оставляет тех, у кого есть заметная кинороль, а не просто слава.

    Кино-вес роли — голоса фильма × место в титрах. 23.11 так отсеялась
    Келли Брук (модель, «Пираньи 3D» 4-й строкой): в блоке звёзд кино
    телеведущей и модельному лицу не место. Если звёзд меньше `min_count`,
    показываем сколько есть: один сильный именинник лучше четырёх слабых.
    """
    if not people:
        return people
    strong = [
        person
        for person in people
        if person.get("top_role_votes") is None
        or int(person.get("top_role_votes") or 0) >= min_votes
    ]
    if not strong:
        return people[:min_count]
    return strong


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
    ranked = rank_by_star(list(by_id.values()))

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

    # Кино-вес роли: знаменитость в Википедии — ещё не кинозвезда. 23.11 так
    # отсеялись модель и телеведущая; из оставшихся и набираем блок.
    without_cinema = [
        person
        for person in ranked
        if person.get("top_role_votes") is not None
        and int(person.get("top_role_votes") or 0) < MIN_ACTOR_CINEMA_VOTES
    ]
    if without_cinema:
        LOG.info(
            "Нет заметной кинороли (кино-вес < %s): %s",
            MIN_ACTOR_CINEMA_VOTES,
            ", ".join(
                f"{person['name']} ({person.get('top_role_votes', 0)})"
                for person in without_cinema[:8]
            ),
        )
    ranked = limit_to_cinema_actors(ranked)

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
        "Топ по звёздности: %s",
        "; ".join(
            f"{person['name']} — {star_score(person):.2f}"
            f" (fame {person['fame']:.2f}, фильм {person.get('max_movie_votes', 0)})"
            + (" [РФ]" if person.get("is_ru") else "")
            for person in final
        )
        or "нет",
    )
    return final
