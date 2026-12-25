"""Кластеры историй: склейка пересказов, представитель, вес и отбор в пост.

Механика ранжирования поверх политики (`digest.policy`):
- `cluster_stories` склеивает пересказы одной новости и выбирает представителя
  (`post_value`, `borrow_link`, `is_vague`);
- `cluster_weight` = рейтинг подтверждения × тема (тема уже посчитана `rate_story`);
- `selection_profile` + `select_top_clusters` — тонкий цикл отбора, правила
  которого живут в `policy.selection`.

Сами правила тем, фильтров и ограничений — в `digest/policy/`, ссылки — в
`digest/links.py`. `digest/ranking.py` остаётся совместимым фасадом.
"""

from __future__ import annotations

import re
from functools import lru_cache

from .constants import (
    LOG,
    MAX_NEWS_PER_CHANNEL,
    VIEWS_HALF_AGE_HOURS,
    VIEWS_MIN_AGE_HOURS,
)
from .links import (
    borrow_link,
    cluster_link_rank,
    is_video_lead,
    post_link_rank,
)
from .policy import (
    NEUTRAL_THEME,
    RUSSIAN_NEWS_MIN_WEIGHT,
    SIGNIFICANCE_TRAILER,
    base_rating,
    confirmation_score,
    is_box_office_news,
    is_cancellation_news,
    is_russian_news,
    is_trailer_lead,
    significance_factor,
    theme_lead,
)
from .policy.selection import SelectionState
from .text import (
    QUOTED_TITLE_RE,
    TRAILER_WORD_RE,
    canonical_urls,
    different_titles,
    duplicate_reason,
    lead_sentence,
    lead_titles,
    quote_key,
    story_entities,
    story_entities_ordered,
    without_urls,
)


def age_adjusted_views(views: int, age_hours: float) -> float:
    """Просмотры, пересчитанные на «итоговые»: пост моложе — значит, ещё наберёт.

    Модель простая: к возрасту t пост набрал долю t / (t + 4 ч) своих
    просмотров. Возраст меньше часа считаем за час.
    """
    age = max(VIEWS_MIN_AGE_HOURS, float(age_hours))
    share = age / (age + VIEWS_HALF_AGE_HOURS)
    return max(0, int(views)) / share


# Только проверенные варианты целого названия. По одному слову «Зельда»
# нельзя склеивать разные игры, фильмы и продолжения.
TRAILER_ALIASES = {
    quote_key("The Legend of Zelda"): quote_key("Легенда о Зельде"),
}
PART_RE = re.compile(r"\b(втор|треть)(?:ого|его|ой|ей)\s+(?:части\s+)?$", re.IGNORECASE)
# Для анонса и статистики просмотров одного совпадения названий мало.
TRAILER_CONTEXT_RE = re.compile(
    r"\bжд[её]м\b|\b\d[\d., ]*\s*(?:тыс|млн|млрд)?\.?\s*просмотр\w*", re.IGNORECASE
)
BARE_TITLE_RE = re.compile(
    r"^(?:[Тт]рейлер|[Тт]изер)\s+(?:адаптации\s+)?([А-ЯЁA-Z][^.!?]+)[.!?]?$"
    r"|^([А-ЯЁA-Z][^.!?]+?)\s+получил[аои]?\s+(?:первый\s+)?(?:трейлер|тизер)\b"
)


@lru_cache(maxsize=1024)
def _trailer_titles(text: str) -> frozenset[str]:
    """Главное название рядом со словом «трейлер», без ссылок на другие фильмы."""
    lead = lead_sentence(text)
    marker = TRAILER_WORD_RE.search(lead)
    if not marker or not is_trailer_lead(text) or TRAILER_CONTEXT_RE.search(lead):
        return frozenset()
    quotes = list(QUOTED_TITLE_RE.finditer(lead))
    if quotes:
        title = next((q for q in quotes if q.start() >= marker.end()), quotes[-1])
        key = quote_key(title[0])
        part = PART_RE.search(lead[:title.start()])
        if part and not key[-1:].isdigit():
            key += " 2" if part[1].lower() == "втор" else " 3"
        # «Мстителей». «Доктор Дум» ... → также «Мстители: Доктор Дум».
        if lead[title.end():] == ".":
            subtitle = QUOTED_TITLE_RE.match(without_urls(text)[len(lead):].lstrip())
            if subtitle:
                return frozenset((key, key + " " + quote_key(subtitle[0])))
    else:
        # Не принимаем подзаголовок или номер другой части за базовое название.
        match = BARE_TITLE_RE.match(lead[marker.start():]) or BARE_TITLE_RE.match(lead)
        if not match:
            return frozenset()
        key = quote_key(match[1] or match[2])
    return frozenset((TRAILER_ALIASES.get(key, key),)) if key else frozenset()


def same_title_trailer(text_a: str, text_b: str) -> bool:
    """Два трейлера одного тайтла — одна история.

    «Тизер финального сезона „Эмили в Париже“» и «Тизер финала „Эмили
    в Париже“. Шестой сезон…» почти не совпадают по словам, а имена
    в названии со строчным «в» не ловятся как сущность. Ограничено
    трейлерами: про один фильм в один день может быть и трейлер, и кастинг.
    """
    return bool(_trailer_titles(text_a) & _trailer_titles(text_b))


# Подача вместо факта: «пролезли в самом непредсказуемом месте», «шансы
# подросли». 13.11 такой пересказ kg-portal представлял историю «Джекман и
# Рейнольдс в списке сценаристов «Мстителей»», и в пост ушло «шансы выросли,
# сообщает сайт». Такой пост представителем выбираем в последнюю очередь.
VAGUE_RE = re.compile(
    # Только подача: «загадочный», «неожиданный» бывают в описании сюжета
    # («Загадочный Дмитрий Зорин прибывает в лагерь» — трейлер «Вершины»).
    r"\bшанс\w*|\bнепредсказуем\w*|\bвот (?:почему|что|как)\b|"
    r"\bвы не поверите|\bпролез\w*|\bнамекн\w*|\bнамека\w*|\bподросл\w*|"
    r"\bне точно\b",
    re.IGNORECASE,
)


def is_vague(text: str) -> bool:
    """Первые два предложения — подача без факта (кликбейт, гадание)."""
    head = " ".join(sentence for sentence in re.split(r"(?<=[.!?])\s+", text)[:2])
    return bool(VAGUE_RE.search(head))


def cluster_stories(posts: list[dict]) -> list[dict]:
    """Склеивает пересказы одной новости в кластеры.

    Посты должны быть отсортированы по рейтингу: от этого зависит порядок
    кластеров. Рейтинг кластера — подтверждение с убывающей отдачей:
    сильнейший источник плюс четверть от остальных, но не больше +1.0.
    Так новость, которую подхватили несколько каналов, поднимается выше,
    но перепечатка не удваивает и не утраивает вес. Внутри кластера
    представителем становится самый «центральный» пересказ.
    """
    clusters: list[dict] = []
    for post in posts:
        urls = canonical_urls(post["text"])
        entities = story_entities(post["text"])
        for cluster in clusters:
            same_story = (
                bool(urls & cluster["urls"])
                or duplicate_reason(
                    post["text"], [member["text"] for member in cluster["posts"]]
                )
                is not None
                or (len(entities & cluster["entities"]) >= 2
                    and not different_titles(post["text"], cluster["text"]))
                or same_title_trailer(post["text"], cluster["text"])
            )
            if not same_story:
                continue
            # Один и тот же канал мог написать о сюжете дважды — это не повод
            # удваивать рейтинг, иначе поздравление с юбилеем обгонит новость.
            # Рейтинг кластера считается после склейки, по сильнейшему посту
            # каждого канала (см. confirmation_score).
            if post["channel"] not in cluster["sources"]:
                cluster["sources"].append(post["channel"])
            cluster["urls"] |= urls
            cluster["entities"] |= entities
            cluster["posts"].append(post)
            break
        else:
            clusters.append(
                {
                    "text": post["text"],
                    "channel": post["channel"],
                    "sources": [post["channel"]],
                    "urls": urls,
                    "entities": entities,
                    "posts": [post],
                    "score": 0.0,
                    "age_hours": post["age_hours"],
                }
            )

    # Представитель: сначала тип поста (трейлер > обычный пост > кадр/постер),
    # затем ссылка на первоисточник (текст с ней и пересказывать, и публиковать
    # полезнее), затем факт вместо подачи — пересказ «шансы подросли, сообщает
    # сайт» хуже сухого факта, — потом «центральность»: больше имён, которые
    # встречаются и в других постах кластера. Иначе сага про увольнение Ганна
    # могла бы выйти строкой «Эллисон вёл переговоры», а кадр с длинной
    # подписью — обойти трейлер.
    for cluster in clusters:
        frequency: dict[str, int] = {}
        for post in cluster["posts"]:
            for entity in story_entities(post["text"]):
                frequency[entity] = frequency.get(entity, 0) + 1
        best = max(
            cluster["posts"],
            key=lambda post: (
                post_value(post)[0],
                post_value(post)[1],
                not is_vague(post["text"]),
                sum(frequency[entity] for entity in story_entities(post["text"])),
                post["relative"],
                len(post["text"]),
            ),
        )
        origin: dict = {}
        cluster["text"] = borrow_link(best, cluster["posts"], origin)
        cluster["link_origin"] = origin.get("link", "")
        # Пост-источник — для фото к «Главному за неделю»: в нём лежит
        # то же фото, что видел читатель канала, и не нужно угадывать постер
        # по названию. Представитель мог прийти из RSS, поэтому берём первый
        # пермалинк, который вообще есть в кластере.
        cluster["permalink"] = best.get("permalink") or next(
            (post["permalink"] for post in cluster["posts"] if post.get("permalink")), ""
        )
        cluster["channel"] = best["channel"]
        cluster["age_hours"] = best["age_hours"]
        cluster["score"] = confirmation_score(cluster["posts"])
    return clusters


# Одна подборка не должна состоять из двух новостей об одной вселенной.
FRANCHISE_PATTERNS = (
    (
        "DC",
        re.compile(
            r"\bDC\b|DC Studios|Ганн(?:а|ом|у|е)?\b|Сафран\w*|Супермен|Бэтмен|"
            r"Фонар\w*|Глинолик\w*|Аквамен|Чудо-женщин\w*|\bФлэш\b",
            re.IGNORECASE,
        ),
    ),
    (
        "Marvel",
        re.compile(
            r"Marvel|Марвел|\bMCU\b|Мстител\w*|Человек-паук|Дэдпул|"
            r"\bТор\b|Локи",
            re.IGNORECASE,
        ),
    ),
    (
        "Звёздные войны",
        re.compile(
            r"Звёздн\w* войн|Star Wars|далекую-далекую|Мандалор",
            re.IGNORECASE,
        ),
    ),
    (
        "Гарри Поттер",
        re.compile(r"Гарри Поттер|Хогвартс|\bПоттер\w*\b", re.IGNORECASE),
    ),
    ("Дюна", re.compile(r"\bДюн[аеуы]\b", re.IGNORECASE)),
    ("Аватар", re.compile(r"\bАватар\w*\b", re.IGNORECASE)),
    ("Форсаж", re.compile(r"Форсаж|Fast & Furious", re.IGNORECASE)),
    ("Голодные игры", re.compile(r"Голодн\w* игр", re.IGNORECASE)),
)


# Кадры и постеры в выборе представителя кластера уступают трейлеру и
# обычному тексту (см. post_value). Само слово «трейлер» темой управляет
# policy.themes; здесь только тип поста для выбора лучшего пересказа.
STILL_RE = re.compile(r"\b(?:кадр|постер|фото)\w*", re.IGNORECASE)


def post_value(post: dict) -> tuple[int, int, int, int]:
    """Чем полезнее пост при выборе между дублями.

    Трейлер информативнее кадра или постера; при равном типе поста
    предпочтителен пересказ со ссылкой на первоисточник (иначе дубль без
    ссылки вытеснял пост с YouTube-роликом — так у «Гарри Поттера» пропал
    прямой адрес отрывка), затем решают просмотры и объём текста.
    """
    text = post["text"]
    lead = lead_sentence(text)
    if any(pattern.search(lead) for pattern in SIGNIFICANCE_TRAILER):
        kind = 2
    elif STILL_RE.search(lead):
        kind = 0
    else:
        kind = 1
    rank = post_link_rank(post)
    # Перепечатка у ролика (разряд 4) — ссылка последнего средства: она
    # пригодится в тексте, но выбор представителя не перевешивает.
    link_score = max(0, 3 - rank) if rank is not None else 0
    return kind, link_score, post["views"], len(text)


def story_franchise(text: str) -> str | None:
    """Вселенная новости, чтобы не ставить DC дважды в одну подборку."""
    for name, pattern in FRANCHISE_PATTERNS:
        if pattern.search(text):
            return name
    return None


# Студии, издания и служебные слова, которые не делают новость «про человека».
ORG_WORDS = frozenset(
    """
    студия студии студией компания компании pictures studios studio films film
    entertainment warner bros discovery disney netflix sony paramount universal
    amazon apple lionsgate marvel dc hbo a24 kinopoisk кинопоиск intermedia
    variety deadline hollywood reporter wrap box office rotten tomatoes
    festival фестиваль каннский венецианский оскар премия
    """.split()
)


def story_subject(text: str) -> str | None:
    """Главный человек истории: первое имя в первом предложении.

    Нужен, чтобы одна подборка не состояла из двух новостей про одного
    человека (Ганн уволен / Ганн ответил). Студии, издания и франшизы
    отбрасываем — для них уже есть story_franchise и склейка кластеров.
    """
    for entity in story_entities_ordered(theme_lead(text)):
        if any(word in ORG_WORDS for word in entity.split()):
            continue
        return entity
    return None


def cluster_weight(cluster: dict) -> float:
    """Вес кластера: рейтинг × значимость темы.

    Рейтинг кластера — подтверждение с убывающей отдачей (сильнейший
    источник + четверть от остальных), поэтому отдельный множитель «за
    подтверждение» не нужен: он считал бы источники дважды.

    Если тема уже посчитана (`rate_story` в news.py), вес — чистое
    произведение и никаких повторных поправок: все потолки уже в теме.
    Для кластера без темы (старые вызовы и тесты) считаем базу с российским
    потолком, как раньше.
    """
    theme = cluster.get("theme")
    if theme is None:
        theme = significance_factor(cluster["text"])
        if is_russian_news(cluster["text"]):
            theme = min(theme, NEUTRAL_THEME)
    return cluster["score"] * theme


def selection_profile(cluster: dict) -> dict:
    """Признаки кандидата для policy.selection: что о нём важно правилам отбора.

    Здесь механика (ссылки, сущности, франшизы), сами правила и их порядок —
    в `digest.policy.selection`. Профиль считается один раз на кластер.
    """
    text = cluster["text"]
    sources = cluster.get("sources", ())
    rules = cluster.get("theme_rules") or base_rating(text).rules
    cancellation = is_cancellation_news(text)
    titles = lead_titles(text) if cancellation else set()
    return {
        "weight": cluster_weight(cluster),
        "channel": cluster["channel"],
        "shared": len(sources) > 1,
        "trailer": is_trailer_lead(text),
        "video_without_link": bool(cluster.get("posts"))
        and is_video_lead(text)
        and cluster_link_rank(cluster) is None,
        "russian": is_russian_news(text),
        "opinion": rules[0].startswith("theme.opinion."),
        "cancellation": cancellation,
        "cancellation_title": next(iter(titles)) if len(titles) == 1 else None,
        "franchise": story_franchise(text),
        "subject": story_subject(text),
        "box_office": is_box_office_news(text),
    }


def select_top_clusters(
    clusters: list[dict],
    limit: int,
    min_weight: float = 0.0,
    min_count: int = 0,
    max_trailers: int | None = None,
    explain: list | None = None,
    max_cancellations: int | None = None,
) -> list[dict]:
    """Берёт самые значимые истории с лимитами на канал и франшизу.

    Первые `min_count` историй берутся при любом весе, остальные — только
    с весом не ниже `min_weight`: слабая новость «для количества» хуже,
    чем на пункт короче пост.

    `max_trailers` — потолок роликов в подборке. 27.11 пост целиком состоял
    из трёх трейлеров (Sonnental, «Ландыши», «Каменская. Перезагрузка»):
    подборка роликов — не дайджест дня. Трейлеры выше порога, поэтому
    лишний ролик не добирается, даже если он тяжелее обычной новости.

    `max_cancellations` — дневной потолок отмен, закрытий и снятий с графика.
    Сами правила и их порядок — в `policy.selection.SelectionState`; здесь
    два прохода по весу, логи и возврат. Второй проход (если слотов не
    хватило) ослабляет только лимит канала на один пункт.

    Если передан `explain` (список), в него после отбора добавляется по
    записи на каждый кандидат: вес, тема и её правила, взят ли, id правила
    отказа и причина. Это машинный след для `tools/explain.py`, `--explain`
    и разбора «почему эта новость не попала в пост».
    """
    clusters = sorted(clusters, key=cluster_weight, reverse=True)
    state = SelectionState(
        limit=limit,
        min_weight=min_weight,
        min_count=min_count,
        max_trailers=max_trailers,
        max_cancellations=max_cancellations,
    )
    profiles = {id(cluster): selection_profile(cluster) for cluster in clusters}

    def try_add(cluster: dict, channel_limit: int | None) -> bool:
        rejection = state.try_add(cluster, profiles[id(cluster)], channel_limit)
        if rejection is None:
            return True
        text = cluster["text"][:90]
        if rejection.rule == "select.russian_min_weight":
            LOG.info(
                "Российская новость ниже порога хайпа %.1f: %s",
                RUSSIAN_NEWS_MIN_WEIGHT,
                text,
            )
        elif rejection.rule == "select.video_without_link":
            LOG.info("Пропуск ролика без ссылки: %s", text)
        elif rejection.rule == "select.trailer_cap":
            LOG.info(
                "Роликов уже %s (потолок %s): пропуск %s",
                state.trailers,
                max_trailers,
                text,
            )
        elif rejection.rule == "select.subject_duplicate":
            LOG.info(
                "Пропуск второй новости про «%s»: %s", rejection.detail, text
            )
        elif rejection.rule == "select.box_office_duplicate":
            LOG.info("Пропуск второй новости про сборы: %s", text)
        elif rejection.rule.startswith("select.cancellation_"):
            LOG.info("Пропуск (%s): %s", rejection.reason, text)
        # channel_limit и franchise_duplicate логировались молча — как и раньше.
        return False

    for cluster in clusters:
        if len(state.selected) >= limit:
            break
        try_add(cluster, MAX_NEWS_PER_CHANNEL)

    # Слотов не хватило — ослабляем лимит на канал (на один пункт сверх
    # квоты), но не снимаем его и не трогаем франшизу: две новости об одной
    # вселенной в подборке выглядят как повтор.
    chosen = {id(cluster) for cluster in state.selected}
    for cluster in clusters:
        if len(state.selected) >= limit:
            break
        if id(cluster) in chosen:
            continue
        if try_add(cluster, MAX_NEWS_PER_CHANNEL + 1):
            chosen.add(id(cluster))

    rejected = [cluster for key, cluster in state.below.items() if key not in chosen]
    if len(state.selected) < limit and rejected:
        LOG.info(
            "Порог качества %.2f: не взято %s новост(ей), лучшая из них — вес %.2f: %s",
            min_weight,
            len(rejected),
            profiles[id(rejected[0])]["weight"],
            rejected[0]["text"][:90],
        )
    if explain is not None:
        explain.extend(selection_report(clusters, state, profiles))
    return state.selected


def selection_report(
    clusters: list[dict],
    state: SelectionState,
    profiles: dict[int, dict],
) -> list[dict]:
    """Машинный след отбора: по записи на каждый кандидат в порядке веса."""
    selected_ids = {id(cluster) for cluster in state.selected}
    report: list[dict] = []
    for cluster in clusters:
        key = id(cluster)
        rejection = state.rejections.get(key)
        if key in selected_ids:
            rule, reason = "", ""
        elif rejection is not None:
            rule, reason = rejection.rule, rejection.reason
        else:
            # Кандидат не успели рассмотреть: слоты подборки закончились.
            rule, reason = "select.limit_full", f"лимит подборки {state.limit} заполнен"
        profile = profiles[key]
        report.append(
            {
                "text": cluster["text"],
                "channel": profile["channel"],
                "weight": round(profile["weight"], 4),
                "theme": cluster.get("theme"),
                "theme_rules": list(cluster.get("theme_rules", ())),
                "selected": key in selected_ids,
                "rule": rule,
                "reason": reason,
            }
        )
    return report
