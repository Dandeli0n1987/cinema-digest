"""Кандидаты-именинники: Wikidata SPARQL, Wikipedia, просмотры ru-wiki, дедуп и стратификация."""

from __future__ import annotations

import datetime as dt
import re
import urllib.parse
from ..constants import LOG, MONTHS_EN, QLEVER_URL, RUWIKI_PAGEVIEWS_DAYS, RUWIKI_URL, RU_COUNTRY_IDS, WDQS_URL, WIKIDATA_API
from ..http import WDQS_ONCE, describe_error, get_json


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
