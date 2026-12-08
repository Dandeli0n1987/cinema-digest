"""Ранжирование: тема новости, кластеры историй, вес и отбор в пост."""

from __future__ import annotations

import re
import urllib.parse

from .constants import (
    LOG,
    MAX_NEWS_PER_CHANNEL,
    OFFICIAL_SOURCE_HOSTS,
    PRIMARY_SOURCE_HOSTS,
    REPRINT_SOURCES,
    TITLE_PAGE_HOSTS,
    VIEWS_HALF_AGE_HOURS,
    VIEWS_MIN_AGE_HOURS,
)
from .text import (
    URL_RE,
    attach_link,
    canonical_url,
    canonical_urls,
    duplicate_reason,
    lead_sentence,
    lead_titles,
    remove_links,
    story_entities,
    story_entities_ordered,
    trim_url_punctuation,
)


# Подтверждение источниками: сильнейший пересказ задаёт рейтинг, остальные
# добавляют по четверти, но не больше +0.5. Раньше рейтинг был суммой всех
# источников, и пять перепечаток одного слуха давали 5× — больше, чем
# одиночное увольнение (13.11: «Доктора Думу» перепечатали пять каналов).
# 18.11 русские перепечатки снова начали добирать до +1.0 и кастинг обошёл
# трейлеры — поэтому потолок бонуса опущен до половины.
CONFIRMATION_BONUS = 0.25


CONFIRMATION_BONUS_CAP = 0.5


def age_adjusted_views(views: int, age_hours: float) -> float:
    """Просмотры, пересчитанные на «итоговые»: пост моложе — значит, ещё наберёт.

    Модель простая: к возрасту t пост набрал долю t / (t + 4 ч) своих
    просмотров. Возраст меньше часа считаем за час.
    """
    age = max(VIEWS_MIN_AGE_HOURS, float(age_hours))
    share = age / (age + VIEWS_HALF_AGE_HOURS)
    return max(0, int(views)) / share


def is_trailer_lead(text: str) -> bool:
    lead = lead_sentence(text)
    return any(pattern.search(lead) for pattern in SIGNIFICANCE_TRAILER)


# Ролик, а не статья: для такой новости ссылка на YouTube важнее любой статьи.
# «Отрывок» и «фрагмент» — тоже видео, хотя темой остаются нейтральными.
VIDEO_LEAD_RE = re.compile(
    r"\b(?:трейлер|тизер|отрывок|фрагмент|ролик|видео)\w*", re.IGNORECASE
)


def is_video_lead(text: str) -> bool:
    """В первом предложении новости речь о ролике (трейлер, отрывок, тизер)."""
    lead = lead_sentence(text)
    return bool(VIDEO_LEAD_RE.search(lead))


def link_host(url: str) -> str:
    """Домен ссылки без www; пустая строка, если адрес битый."""
    try:
        parsed = urllib.parse.urlsplit(url if "://" in url else "https://" + url)
        host = (parsed.hostname or "").lower()
    except (ValueError, TypeError):
        return ""
    return host[4:] if host.startswith("www.") else host


def _domain_in(host: str, domains) -> bool:
    return any(host == domain or host.endswith("." + domain) for domain in domains)


def link_rank(url: str, video: bool = False) -> int | None:
    """Насколько ссылка годится в пост: меньше — лучше, None — не годится.

    Для ролика первым идёт YouTube, для обычной новости — первоисточник
    (Deadline, THR, Variety): перепечатку из канала или русской новостной
    ленты в пост не ставим. Страница тайтла (Кинопоиск, Иви, Wink) — ссылка
    последнего разряда: не пересказ, но и не первоисточник. У ролика есть ещё
    разряд ниже — статья-перепечатка, где этот ролик и лежит: решение автора
    18.11, «у трейлера ссылка должна быть». Для обычной новости перепечатка
    по-прежнему не годится.
    """
    host = link_host(url)
    if not host:
        return None
    if host == "youtu.be" or host.endswith("youtube.com"):
        return 0 if video else 2
    if _domain_in(host, PRIMARY_SOURCE_HOSTS):
        return 1 if video else 0
    if _domain_in(host, OFFICIAL_SOURCE_HOSTS):
        return 2 if video else 1
    if _domain_in(host, TITLE_PAGE_HOSTS):
        return 3
    if video and _domain_in(host, REPRINT_SOURCES):
        return 4
    return None


def _post_links(post: dict) -> list[tuple[str, str]]:
    """Ссылки поста с пометкой, откуда они: из текста или адрес статьи RSS."""
    links: list[tuple[str, str]] = []
    seen: set[str] = set()
    for raw in URL_RE.findall(post.get("text", "")):
        url = trim_url_punctuation(raw)
        key = canonical_url(url)
        if key and key not in seen:
            seen.add(key)
            links.append((url, "из текста"))
    link = trim_url_punctuation(post.get("link") or "")
    key = canonical_url(link)
    if key and key not in seen:
        links.append((link, "адрес статьи"))
    return links


def post_link_rank(post: dict) -> int | None:
    """Лучшая допустимая ссылка поста (None — только перепечатки и каналы)."""
    video = is_video_lead(post.get("text", ""))
    ranks = [
        rank
        for url, _ in _post_links(post)
        for rank in (link_rank(url, video),)
        if rank is not None
    ]
    return min(ranks) if ranks else None


def cluster_link_rank(cluster: dict) -> int | None:
    """Лучшая ссылка истории целиком (None — ссылки нет ни в одном пересказе).

    Смотрим все пересказы, а не только представителя: ролик мог прийти из
    поста без ссылки, а ссылка на YouTube — в соседнем пересказе.
    """
    video = is_video_lead(cluster.get("text", ""))
    ranks = [
        link_rank(url, video)
        for post in cluster.get("posts") or []
        for url, _ in _post_links(post)
    ]
    ranks = [rank for rank in ranks if rank is not None]
    return min(ranks) if ranks else None


def borrow_link(best: dict, posts: list[dict], origin: dict | None = None) -> str:
    """Текст представителя с лучшей ссылкой на первоисточник.

    Ссылки перепечаток (t.me-каналы, film.ru, kinonews и т.п.) из текста
    вырезаются: автор копирует оттуда новости и не хочет на них ссылаться.
    Из всех пересказов истории выбирается самая достойная ссылка: для ролика
    — YouTube, иначе — первоисточник (Deadline, THR, Variety), затем страница
    тайтла (Кинопоиск, Иви, Wink). У ролика ссылка обязательна: если внешних
    ссылок нет вовсе, ведём на пост-источник, где это видео и лежит.
    """
    origin = origin if origin is not None else {}
    video = is_video_lead(best.get("text", ""))
    candidates: dict[str, tuple[int, str, str]] = {}
    for post in posts:
        channel = post.get("channel", "")
        for url, kind in _post_links(post):
            rank = link_rank(url, video)
            if rank is None:
                continue
            key = canonical_url(url)
            source = f"{kind} {channel}"
            if key not in candidates or rank < candidates[key][0]:
                candidates[key] = (rank, url, source)

    chosen = min(candidates.values(), key=lambda item: item[0]) if candidates else None
    text = remove_links(best["text"])
    if chosen is not None:
        rank, url, source = chosen
        if canonical_url(url) not in canonical_urls(text):
            text = attach_link(text, url)
        if rank == 0 and video:
            label = "youtube"
        elif _domain_in(link_host(url), OFFICIAL_SOURCE_HOSTS):
            label = "официальный источник"
        elif _domain_in(link_host(url), TITLE_PAGE_HOSTS):
            label = "страница тайтла"
        elif video and _domain_in(link_host(url), REPRINT_SOURCES):
            label = "статья с роликом"
        else:
            label = "первоисточник"
        origin["link"] = f"{label}, {source}"
    elif video:
        # Ролик без ссылки не выпускаем (решение автора 18.11): «если что-то
        # важное — ссылка бы нашлась». Поэтому пермалинк канала-перепечатки
        # на место ссылки не ставим, историю отсеет select_top_clusters.
        origin["link"] = "нет ссылки на первоисточник"
    else:
        origin["link"] = "нет ссылки на первоисточник"
    return text


def same_title_trailer(text_a: str, text_b: str) -> bool:
    """Два трейлера одного тайтла — одна история.

    «Тизер финального сезона „Эмили в Париже“» и «Тизер финала „Эмили
    в Париже“. Шестой сезон…» почти не совпадают по словам, а имена
    в названии со строчным «в» не ловятся как сущность. Ограничено
    трейлерами: про один фильм в один день может быть и трейлер, и кастинг.
    """
    if not (is_trailer_lead(text_a) and is_trailer_lead(text_b)):
        return False
    return bool(lead_titles(text_a) & lead_titles(text_b))


def story_origin(post: dict) -> str:
    """Что считать «одним голосом» при подтверждении.

    Ссылка на тот же материал из двух каналов — один голос, а не два:
    общая статья важнее числа перепечаток. Если ссылки нет, голос — канал.
    """
    link = post.get("link") or ""
    key = canonical_url(link)
    if key:
        return key
    urls = canonical_urls(post.get("text", ""))
    if urls:
        return sorted(urls)[0]
    return post.get("channel", "")


def is_reprint(post: dict) -> bool:
    """Пост из русской перепечатки (RSS): независимым источником не считается."""
    return str(post.get("channel", "")) in REPRINT_SOURCES


def best_posts_by_channel(posts: list[dict]) -> dict[str, dict]:
    """Лучший пост каждого канала: канал не подтверждает сам себя."""
    best: dict[str, dict] = {}
    for post in posts:
        channel = post.get("channel", "")
        relative = float(post.get("relative", 0.0))
        if channel not in best or relative > float(best[channel].get("relative", 0.0)):
            best[channel] = post
    return best


def voice_map(posts: list[dict]) -> dict[str, float]:
    """Голоса подтверждения: лучший пост канала, общая ссылка — один голос.

    Канал не подтверждает сам себя второй публикацией, а одна и та же статья
    из двух каналов — один голос. Ссылки русских перепечаток разные, поэтому
    здесь они остаются разными голосами: бонус ограничен CONFIRMATION_BONUS_CAP,
    а «независимость» слуха считается отдельно (independent_voices).
    """
    voices: dict[str, float] = {}
    for post in best_posts_by_channel(posts).values():
        origin = story_origin(post)
        relative = float(post.get("relative", 0.0))
        if relative > voices.get(origin, 0.0):
            voices[origin] = relative
    return voices


def independent_voices(posts: list[dict]) -> int:
    """Сколько независимых источников подтверждают историю.

    Русские перепечатки (intermedia, kinonews, film.ru, kg-portal) — один
    голос: у них разные адреса, но это пересказ одного материала. Иначе
    слух, который перепечатали две ленты, терял штраф ×0.7.
    """
    origins = {
        "перепечатка" if is_reprint(post) else story_origin(post)
        for post in best_posts_by_channel(posts).values()
    }
    return len(origins)


def confirmation_score(posts: list[dict]) -> float:
    """Рейтинг истории: сильнейший голос + четверть от остальных.

    Лучший голос задаёт рейтинг, остальные добавляют по четверти, но не
    больше CONFIRMATION_BONUS_CAP: перепечатка не удваивает и не утраивает вес.
    """
    values = sorted(voice_map(posts).values(), reverse=True)
    if not values:
        return 0.0
    bonus = sum(values[1:]) * CONFIRMATION_BONUS
    return values[0] + min(bonus, CONFIRMATION_BONUS_CAP)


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
                or len(entities & cluster["entities"]) >= 2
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


# Насколько событие крупное. Мажор — увольнения, отмены, провалы, скандалы,
# сделки; минор — трейлеры, кастинг, ремейки, интервью. Вес темы умножается
# на популярность кластера, чтобы вирусный кастинг не обгонял смену
# руководства студии.
SIGNIFICANCE_MAJOR = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"\bувол",
        r"\bубрал\w* из руководств",
        r"\bсмен\w* руководств",
        r"\bпокин\w* (?:пост|студи)",
        r"\bназначен\w* (?:глав|руковод)",
        r"\bотмен(?!н)\w*",
        r"\bзакрыт(?:ь|ься|а|о|ы|ие|ия|ию|ием|ии|ий|ил|ила|или|ит|ят|ает|ают|ается)?\b",
        r"\bне продл",
        r"\bпрекрат",
        r"\bзамороз",
        r"\bпровал(?!ьн)\w*",
        r"\bне окуп",
        r"\bубыт",
        r"\bсуд\b",
        r"\bиск\b",
        r"\bскандал",
        r"\bарест",
        r"\bкупил",
        r"\bприобр",
        r"\bпродал",
        r"\bслияни",
    )
)


# Трейлер — не просто «ещё одна новость»: его смотрят, и он приводит
# зрителей в кино. Поэтому он выше кастинга и интервью, но ниже отмен и
# увольнений. Если в тексте назван известный режиссёр, вес ещё выше.
SIGNIFICANCE_TRAILER = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"\bтрейлер",
        r"\bтизер",
    )
)


# Имена — с границами и падежными окончаниями: «Вильнёва» и «Нолана»
# матчатся, а «Бойлер» и «Маликов» — нет.
DIRECTOR_RE = re.compile(
    r"\b(?:Нолан|Спилберг|Тарантино|Скорсезе|Вильнёв|Вильнев|Бойл|Финчер|"
    r"Кэмерон|Гервиг|Лантимос|Аронофски|Коппола|Джармуш|Дель Торо|"
    r"Пак Чхан|Эдгар Райт|Мэттью Вон|Гай Ричи|Уэс Андерсон|Пол Томас|"
    r"Снайдер|Малик|Иньярриту|Миядзаки|Звягинцев|Балагов|Серебренников|"
    r"Бекмамбетов|Бондарчук)(?:а|у|ом|е|ым|ых)?\b",
    re.IGNORECASE,
)


# Реакция критиков и деньги — то, ради чего читают канал: «53% на Rotten
# Tomatoes», «собрал 14,5 млн в первый день». Весят как трейлер (12.11:
# «Как ограбить банк» с весом 1.0 уступил вирусному мнению Грилло).
RECEPTION_RE = re.compile(
    r"Rotten Tomatoes|Metacritic|\bIMDb\b|\bсвежест\w*|оценк\w* критик|рецензи\w*|"
    r"\bотзыв\w*|"
    r"\bкассов\w*|\bсбор(?:ы|ов|ам|ах)\b|\bсобрал\w*|\bзаработал\w*",
    re.IGNORECASE,
)
# Не первый ролик фильма: «выпустили новый тизер», «ещё один трейлер».
# Первый трейлер — событие, очередной — обычная новость (12.11: «новый тизер»
# «Оружейного барона 2», а первый читатели видели неделей раньше).
# «Финальный трейлер» сюда не входит: его ждут.
REPEAT_TRAILER_RE = re.compile(
    r"\b(?:нов\w+|ещё одн\w+|еще одн\w+|очередн\w+|втор\w+|трет\w+|свеж\w+|"
    r"дублированн\w+)\s+(?:\w+\s+)?(?:тизер|трейлер)"
    # «трейлер в дубляже» — перевод уже вышедшего ролика, а не новый
    r"|(?:тизер|трейлер)\w*\s+(?:«[^»]+»\s+)?в\s+(?:русском\s+)?дубляже",
    re.IGNORECASE,
)
# Трейлер мультфильма — событие, только если за ним крупная студия или автор
# (12.11: «Три богатыря и гуси-лебеди» обогнал трейлеры больших фильмов).
ANIMATION_RE = re.compile(r"\bмульт\w*|\bанимаци\w*|\bаниме\b", re.IGNORECASE)
BIG_ANIMATION_RE = re.compile(
    r"Pixar|Пиксар|Disney|Дисне|DreamWorks|Дримворкс|Ghibli|Гибли|Миядзак|Illumination|"
    r"Иллюминейшн|Sony Pictures Animation|Aardman|Бёрд|Берд|Человек-паук|Spider-Verse|Тартаковск",
    re.IGNORECASE,
)
# Чьё-то мнение о событии — не событие, даже если в нём есть «увольнение»
# или «заморозка» (12.11: «Фрэнсис Лоуренс обвинил Джеймса Ганна в постоянных
# заморозках «Константина 2»» получил вес мажора 1.6). Проверяется до мажора.
# «Обвинили в …» (мн. ч., суд/скандал) сюда не входит — только «обвинил(а)».
OPINION_RE = re.compile(
    r"\bвступил\w* за|\bзаступил\w*|\bподдержал\w*|\bпрокомментировал\w*|"
    r"\bраскритиковал\w*|\bвысказал\w*|\bпохвалил\w*|"
    r"\bответил\w* (?:на|критик|хейтер)|"
    r"\bобвинил\b|\bобвинила\b|\bсчита(?:ю|ешь|ет|ем|ете|ют|л|ла|ло|ли)\b|\bуверен\w*|\bполага\w*|"
    r"\bдума(?:ет|ют|л\w*|ть)\b|"
    r"\bнаде(?:ем|ешь|ет|ют|я|ю)\w*|\bхоч\w*|\bхот(?:ел\w*|им|ите|еть|еться)|\bмечта\w*|"
    r"\bнамерен(?:а|о|ы)?\s+(?:\w+\s+)?снять\b|"
    r"\bпланир\w*\s+(?:\w+\s+)?снять\b|\bспросил\w*|"
    r"\bпросит\b|\b(?:по)?просил\w*|"
    r"\bпризнал(?:ся|ась)\b|\bрассказал\w*|\bпорассуждал\w*|"
    r"\bзаявил\w*|\bобъяснил\w*|\bобъясня\w*|\bотреагировал\w*|"
    # Интервью-подача: «поделился эмоциями», «припомнил», «вспомнил».
    # 18.11 выпуск 13:39: «Дени Вильнёв припомнил свои эмоции перед назначением
    # на пост режиссёра „Джеймса Бонда“» — это интервью о назначении, а не
    # назначение; из-за слова «назначением» рядом с «Бондом» новость получала
    # тему события 1.4 и шла первым пунктом.
    r"\bподелил(?:ся|ась|ись)\b|\bприпомнил\w*|\bвспомнил\w*|"
    r"\bразоткровенничал\w*|\bоткровенничал\w*|\bпоностальгировал\w*|"
    r"\bпо (?:его|её|ее|их) (?:словам|мнению)",
    re.IGNORECASE,
)

# «Оценила провал», «оценил подход» — мнение. Но «критики оценили фильм» и
# «оценили на 87% на Rotten Tomatoes» — рецензия, а она весит как событие
# (1.4): 03.12 шаблон мнений (issue #14, «оценила») начал глушить и её.
EVAL_OPINION_RE = re.compile(r"\bоценил(?:а|и)?\b", re.IGNORECASE)
CRITICS_RE = re.compile(r"\bкритик\w*|\bрецензент\w*", re.IGNORECASE)


RUSSIAN_PRODUCTION_RE = re.compile(
    r"\b(?:российск\w*|отечественн\w*|русск\w*)\s+"
    r"(?:фильм\w*|сериал\w*|акт[её]р\w*|актрис\w*|режисс[её]р\w*|"
    r"кинематограф\w*|проект\w*)|"
    r"\b(?:фильм\w*|сериал\w*|проект\w*)[^.]{0,40}\bиз России\b|"
    r"\b(?:акт[её]р\w*|актрис\w*|режисс[её]р\w*)[^.]{0,40}\bиз России\b",
    re.IGNORECASE,
)

RUSSIAN_SERIES_RE = re.compile(
    r"\b(?:сериал\w*|сезон\w*|эпизод\w*)\b", re.IGNORECASE
)

RUSSIAN_PLATFORM_RE = re.compile(
    # «Start» — с заглавной: строчное «start» в английском обороте («production
    # start») делало иностранный сериал-трейлер «российским».
    r"\b(?:PREMIER|Wink|(?-i:Start)|Kion|Иви|Okko|more\.tv)\b|"
    r"\b(?:Первый канал|Россия-1|ТНТ|СТС)\b",
    re.IGNORECASE,
)


def is_russian_news(text: str) -> bool:
    """Опознаёт российский контент по явной атрибуции или локальной платформе."""
    if RUSSIAN_PRODUCTION_RE.search(text):
        return True
    return bool(
        is_trailer_lead(text)
        and RUSSIAN_SERIES_RE.search(text)
        and RUSSIAN_PLATFORM_RE.search(text)
    )


# Не новость, а справка: возрастной рейтинг, хронометраж, корпоративный
# календарь. 18.11 такими пунктами и был заполнен пост — «Доктор Дум получил
# PG-13» (1.58), «День инвесторов Disney пройдёт в мае 2027» (1.51), —
# а три трейлера с темой 1.4 остались за бортом.
TRIVIA_RE = re.compile(
    r"\bвозрастн\w*\s+рейтинг\w*|\bрейтинг\w*\s+(?:PG-?13|PG|NC-17|R)\b|"
    r"\bPG-?13\b|\bNC-17\b|\bхронометраж\w*|"
    r"\bдлительност\w*\s+(?:фильма|ленты|сериала|эпизода)|"
    r"\bдень\s+инвесторов\b|\bинвесторск\w*\s+день\b|\bдне\s+инвесторов\b|"
    # Где будут снимать — логистика, а не событие. 22.11 пункт поста:
    # «Новый фильм о Джеймсе Бонде … планируют снять на британской киностудии
    # Pinewood» — переговоры ведутся, решения нет, читателю это ни о чём.
    r"\b(?:снять|снимать|снимут|съёмк\w*|съемк\w*)\b[^.]{0,60}"
    r"\b(?:киностуди\w*|павильон\w*|локаци\w*|площадк\w*|pinewood|shepperton)\b|"
    r"\bкиностуди\w*\b[^.]{0,40}\b(?:съёмк|съемк)\w*",
    re.IGNORECASE,
)
# Рубрика канала капсом перед двоеточием: «ВОТ И НОВЫЙ ПРОВАЛ:», «ЖДЁМ В СЕТИ:».
# Это подача, а не факт: «провал» в ней не значит провал в прокате.
CAPS_HEADING_RE = re.compile(r"^\s*[A-ZА-ЯЁ0-9 !?.,«»\"'-]{4,}:\s*")


def theme_lead(text: str) -> str:
    """Первое предложение для определения темы — без рубрики капсом."""
    lead = lead_sentence(text)
    stripped = CAPS_HEADING_RE.sub("", lead)
    return stripped if len(stripped) >= 15 else lead


def is_repeat_trailer(text: str) -> bool:
    """«Новый / второй / ещё один тизер» — не первый ролик фильма."""
    lead = theme_lead(text)
    return bool(REPEAT_TRAILER_RE.search(lead)) and any(
        pattern.search(lead) for pattern in SIGNIFICANCE_TRAILER
    )


SIGNIFICANCE_MINOR = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        # Чужое мнение о событии — не событие (12.11: «Фрэнк Грилло вступился
        # за Джеймса Ганна» с четырьмя источниками стал главной новостью).
        r"\bвступил\w* за",
        r"\bзаступил\w*",
        r"\bподдержал\w*",
        r"\bпрокомментировал\w*",
        r"\bраскритиковал\w*",
        r"\bвысказал\w*",
        r"\bпохвалил\w*",
        r"\bответил\w* (?:на|критик|хейтер)",
        r"\bпостер",
        r"\bкадр",
        r"\bфото",
        # «Снимки», но не «снимет»/«снимут»: «Нолан снимет фильм» — не минор.
        r"\bсним(?:ок|ки|ков|ках|ками)\b",
        # «Снимутся/снимается» — это кастинг, а «снимет/снимут» — новость
        # о производстве. 18.11: «Крис Пайн и Николас Кейдж снимутся»
        # с четырьмя перепечатками шло нейтральным весом и обошло трейлеры.
        r"\bсним(?:ется|утся|ается|аются|ешься)\b",
        r"\bсыгра\w*",
        r"\bисполнит роль",
        r"\bсыграет роль",
        r"\bутвержд\w* (?:на|в) роль",
        # Подбор актёров, поданный без «сыграет»: «Кейт Бишоп в исполнении
        # Хейли Стайнфелд» (23.11) получала тему 1.0 и шла первым пунктом.
        r"\bв исполнении\b",
        r"\bверн\w* в роли\b",
        r"\bпояви\w* в роли\b",
        r"\bкастинг",
        r"\bприсоедин\w*",
        r"\bремейк",
        r"\bпереснимут",
        r"\bинтервью",
        r"\bпризнался",
        r"\bрассказал",
        r"\bпорассуждал",
        r"\bмнение",
        r"\bвряд ли",
        r"\bне смотрел",
        r"\bне планирует",
        r"\bне хочет",
        r"\bне собирается",
        r"\bна премьере\b",
        r"\bюбилей",
        r"\bдень рождения",
        r"\bпоздрав",
    )
)


# Прогноз вместо факта: «не окупится», «может провалиться», «по прогнозам».
# Прошедшее время («не окупился», «провалился») остаётся мажором.
FORECAST_RE = re.compile(
    r"\bне окупится|\bне окупятся|\bможет\b|\bмогут\b|\bрискует|\bрискуют|"
    r"\bпрогноз|\bожида\w+|\bвероятно|\bскорее всего|\bпо слухам|\bякобы|"
    r"\bвозможно|\bгрозит|\bсуляще|\bпредсказ",
    re.IGNORECASE,
)


# Опровержение: событие как раз не произошло. Только формы отрицания
# («отрицает», «отрицание»), но не «отрицательные отзывы»: обычная новость
# об отмене или провале — не опровержение.
DENIAL_RE = re.compile(
    r"\bотрица(?:ет|ют|л|ла|ли|ть|я|ющ\w*|вш\w*|ни\w*)\b|"
    r"\bопроверг\w*|\bопровер\w*|\bне был\w* отмен|\bне отмен",
    re.IGNORECASE,
)


STILL_RE = re.compile(r"\b(?:кадр|постер|фото)\w*", re.IGNORECASE)


# «Смотрим кадры из первого трейлера» — это кадры, а не ролик: слово
# «трейлер» в такой строке раньше поднимало тему до 1.4 (18.11).
STILLS_OF_TRAILER_RE = re.compile(
    r"\b(?:кадр|постер|фото|снимк)\w*\s+(?:из|в)\s+(?:\w+\s+){0,3}(?:трейлер|тизер)",
    re.IGNORECASE,
)


# Подбор актёра бывает во втором предложении, а тема считается по первому:
# 23.11 новость «…появится Кейт Бишоп. Героиню вновь сыграла Хейли
# Стайнфелд» получала 1.0 и шла первым пунктом поста. Проверка идёт после
# трейлера и мажора, поэтому ролик с упоминанием актёров не задевает.
CASTING_HINT_RE = re.compile(
    r"\bв исполнении\b|\bверн\w* в роли\b|\bпояви\w* в роли\b|"
    r"\b(?:вновь|снова|опять)\s+сыгра\w*",
    re.IGNORECASE,
)


# Слух без второго источника — не событие, но и не мусор: понижаем тему,
# а не выбрасываем. «Ганн опроверг слухи» — это факт-опровержение, его
# DENIAL_RE исключает из слухов.
RUMOR_RE = re.compile(
    r"\bпо слухам\b|\bслух(?:и|ов|ам|ах|ом|а)?\b|\bякобы\b|"
    r"\bинсайдер\w*\b|\bговорят\b|\bне подтвержд\w*",
    re.IGNORECASE,
)


RUMOR_THEME = 0.7


RUSSIAN_NEWS_MIN_WEIGHT = 1.4


# «Слух подтвердился» — уже факт, а не слух. Но «не подтвердился» — наоборот.
CONFIRMED_RE = re.compile(r"(?<!не )\bподтверд\w*", re.IGNORECASE)


def is_rumor(text: str) -> bool:
    """Новость ссылается на слух, а не сообщает о случившемся."""
    lead = theme_lead(text)
    if DENIAL_RE.search(lead) or CONFIRMED_RE.search(lead):
        return False
    return bool(RUMOR_RE.search(lead))


# Тема как множитель рейтинга: мажор выше трейлера, трейлер выше
# нейтрального, минор (кастинг, интервью, кадры) — заметно ниже. Жёсткого
# «класса минор» больше нет: кастинг, который подхватили все каналы, может
# обойти вялую нейтральную новость, но обычный вирусный кастинг (рейтинг 3.0
# × 0.5 = 1.5) проигрывает рядовому трейлеру (1.1 × 1.4 = 1.54).
MAJOR_THEME = 1.6


TRAILER_THEME = 1.4


TRAILER_DIRECTOR_THEME = 1.6


NEUTRAL_THEME = 1.0


MINOR_THEME = 0.5

# Мнение-новость («актёр хочет ещё один фильм», «считает себя правым») —
# не событие. Она не заполняет минимум поста и проходит только с весом
# уровня трейлера: 14.11 «Маки хочет второй сольник» (2 канала, вес 2.04)
# занял второй пункт и разочаровал читателя.
OPINION_MIN_WEIGHT = 1.4


# Главная роль в культовой франшизе: новый Бонд, новый Бэтмен, новый
# Человек-паук. Подтверждённое назначение — событие уровня трейлера, а не
# рядовой кастинг: инвариант «трейлер важнее кастинга» держится (1.4, не 1.6).
# 17.11 «Паттинсон официально стал Бондом» весило 0.5 и в пост не шло.
ICONIC_ROLE_RE = re.compile(
    r"\b(?:джеймс\w*\s+)?бонд\w*|\b007\b|бэтмен\w*|супермен\w*|человек\w*-паук\w*|"
    r"мстител\w*|джеда\w*|звёздн\w*\s+войн\w*|гарри\s+поттер\w*|хогвартс\w*|"
    r"\bдюн[аеуы]\b|аватар\w*|форсаж\w*|голодн\w*\s+игр\w*|терминатор\w*|"
    r"\bматриц\w*|индиан\w*\s+джонс\w*|властелин\w*\s+колец|хоббит\w*",
    re.IGNORECASE,
)

# Подтверждённое назначение, а не слух и не «может сыграть». Только глаголы
# назначения: «длиться 2 часа» рядом с «официально» событием не становится.
CONFIRMED_CAST_RE = re.compile(
    r"\bутвержд(?:ён|ен)\w*\b|\bутвердил\w*\b|\bназначен\w*\b|"
    r"\bстал[аи]?\s+нов\w+\b|\bподписа\w*\s+контракт\b|\bисполнит\b",
    re.IGNORECASE,
)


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


def significance_factor(text: str) -> float:
    """Вес темы: 1.6 за крупное событие, 1.4/1.6 за трейлер, 0.5 за минор, 1.0 иначе.

    Тему определяет первое предложение: смерть или скандал в подробностях
    не должны превращать кастинг в мажорную новость. Прогноз крупного
    события («не окупится») — это мнение, а не событие: минор.
    Опровержение («отрицает, что сериал отменён») — нейтральная новость.
    """
    lead = theme_lead(text)
    if OPINION_RE.search(lead) or (
        # «Оценил(а) …» — мнение, если это не рецензия: критики оценивают
        # фильм на свежесть и кассу, и это реакция, а не чьё-то мнение.
        EVAL_OPINION_RE.search(lead)
        and not (RECEPTION_RE.search(lead) or CRITICS_RE.search(lead))
    ):
        return MINOR_THEME
    if TRIVIA_RE.search(lead):
        # Возрастной рейтинг, хронометраж, корпоративный календарь — справка.
        return MINOR_THEME
    if any(pattern.search(lead) for pattern in SIGNIFICANCE_MAJOR):
        if FORECAST_RE.search(lead):
            return MINOR_THEME
        if DENIAL_RE.search(lead):
            return NEUTRAL_THEME
        return MAJOR_THEME
    if ICONIC_ROLE_RE.search(lead) and CONFIRMED_CAST_RE.search(lead):
        # Новый Бонд, новый Бэтмен — событие, а не рядовой кастинг.
        return TRAILER_THEME
    if STILLS_OF_TRAILER_RE.search(lead):
        # «Кадры из первого трейлера» — кадры, а не ролик.
        return MINOR_THEME
    if any(pattern.search(lead) for pattern in SIGNIFICANCE_TRAILER):
        if DIRECTOR_RE.search(lead):
            # Ролик известного режиссёра — событие, даже если не первый.
            return TRAILER_DIRECTOR_THEME if not REPEAT_TRAILER_RE.search(lead) else TRAILER_THEME
        if ANIMATION_RE.search(lead) and not BIG_ANIMATION_RE.search(lead):
            return NEUTRAL_THEME
        # Не первый ролик — как кадры и постеры: вечер 12.11 «второй тизер»
        # «Оружейного барона 2» с весом 1.0 и тремя источниками снова обогнал
        # первый трейлер «Вершины».
        return MINOR_THEME if REPEAT_TRAILER_RE.search(lead) else TRAILER_THEME
    if any(pattern.search(lead) for pattern in SIGNIFICANCE_MINOR):
        return MINOR_THEME
    if CASTING_HINT_RE.search(text) and not RECEPTION_RE.search(lead):
        # Актёра назвали не в первом предложении: «…появится Кейт Бишоп.
        # Героиню вновь сыграла Хейли Стайнфелд» — это кастинг, а не событие.
        # Рецензии и кассу не трогаем: там «в исполнении роли» — обычный
        # оборот, а не подбор актёра.
        return MINOR_THEME
    if RECEPTION_RE.search(lead):
        return TRAILER_THEME
    return NEUTRAL_THEME


def theme_for_cluster(text: str, sources, posts=None) -> float:
    """Тема истории с поправкой на слух без подтверждения.

    Слух остаётся в подборке, но до второго независимого источника весит
    меньше: «по слухам, Ганна уволили» — не то же самое, что увольнение.
    Независимость считается по ссылкам: две перепечатки одной статьи —
    один источник. Опровержение слуха — факт, его significance_factor и так
    делает нейтральным, повторно не понижаем.
    """
    theme = significance_factor(text)
    if is_russian_news(text):
        theme = min(theme, NEUTRAL_THEME)
    if not is_rumor(text):
        return theme
    if posts is not None:
        independent = independent_voices(posts)
    else:
        independent = 1 if set(map(str, sources)) & REPRINT_SOURCES else len(sources)
    if independent < 2:
        return round(theme * RUMOR_THEME, 3)
    return theme


def reprint_theme_cap(theme: float, text: str, sources) -> float:
    """Перепечатка не поднимает тему до уровня события.

    Русские ленты пересказывают чужую рецензию, и тема 1.4 (как у трейлера)
    давала «Рецензии на сериалы» проходной вес. Трейлеры и мажор не трогаем:
    «второй тизер» из перепечатки всё равно остаётся тем, чем был.
    """
    if theme <= NEUTRAL_THEME:
        return theme
    if not sources or any(str(name) not in REPRINT_SOURCES for name in sources):
        return theme
    lead = theme_lead(text)
    if any(pattern.search(lead) for pattern in SIGNIFICANCE_TRAILER):
        return theme
    if any(pattern.search(lead) for pattern in SIGNIFICANCE_MAJOR):
        return theme
    return NEUTRAL_THEME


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
    """
    theme = cluster.get("theme")
    if theme is None:
        theme = significance_factor(cluster["text"])
    if is_russian_news(cluster["text"]):
        theme = min(theme, NEUTRAL_THEME)
    return cluster["score"] * theme


# Сборы и касса: в одном посте допустима только одна такая новость.
# 16.11 в пост попали и «два боевика на старте проката», и «Скрудж» —
# автор назвал это недопустимым. Провал/убытки — мажор, его лимит не трогает.
BOX_OFFICE_RE = re.compile(
    r"\bкассов\w*|\bбокс-офис\w*|\bсбор(?:ы|ов|ам|ах|а|у|е)?\b|"
    r"\b(?:собрал|заработал)\w*[^.]{0,30}?(?:\d|млн|млрд|тыс)|"
    r"(?:\d|млн|млрд|тыс)[^.]{0,30}?\b(?:собрал|заработал)\w*|"
    r"\b(?:миров\w*|домашн\w*|стартов\w*|старт\w*)\s+(?:касс\w*|сбор\w*|прокат\w*)|"
    r"\bлидер\w*\s+прокат",
    re.IGNORECASE,
)


def is_box_office_news(text: str) -> bool:
    """Новость о кассе и сборах, а не о крупном событии вокруг проката."""
    lead = theme_lead(text)
    if any(pattern.search(lead) for pattern in SIGNIFICANCE_MAJOR):
        return False
    return bool(BOX_OFFICE_RE.search(lead))


# Дневная тема сборов: в недельном выпуске касса остаётся 1.4 (решение 15.11),
# а в ежедневном это рядовая новость, а не событие уровня трейлера. 16.11
# автор удивился, что сборы — «самое интересное» в подборке.
BOX_OFFICE_DAILY_THEME = 1.0


def select_top_clusters(
    clusters: list[dict],
    limit: int,
    min_weight: float = 0.0,
    min_count: int = 0,
    max_trailers: int | None = None,
) -> list[dict]:
    """Берёт самые значимые истории с лимитами на канал и франшизу.

    Первые `min_count` историй берутся при любом весе, остальные — только
    с весом не ниже `min_weight`: слабая новость «для количества» хуже,
    чем на пункт короче пост.

    `max_trailers` — потолок роликов в подборке. 27.11 пост целиком состоял
    из трёх трейлеров (Sonnental, «Ландыши», «Каменская. Перезагрузка»):
    подборка роликов — не дайджест дня. Трейлеры выше порога, поэтому
    лишний ролик не добирается, даже если он тяжелее обычной новости.
    """
    clusters = sorted(clusters, key=cluster_weight, reverse=True)
    selected: list[dict] = []
    per_channel: dict[str, int] = {}
    used_franchises: set[str] = set()
    used_subjects: set[str] = set()
    used_box_office = False
    trailers = 0
    below: dict[int, dict] = {}

    def good_enough(cluster: dict) -> bool:
        if OPINION_RE.search(theme_lead(cluster["text"])):
            return cluster_weight(cluster) >= OPINION_MIN_WEIGHT
        return len(selected) < min_count or cluster_weight(cluster) >= min_weight

    def try_add(cluster: dict, channel_limit: int | None) -> bool:
        nonlocal used_box_office, trailers
        if (
            is_russian_news(cluster["text"])
            and cluster_weight(cluster) < RUSSIAN_NEWS_MIN_WEIGHT
        ):
            LOG.info(
                "Российская новость ниже порога хайпа %.1f: %s",
                RUSSIAN_NEWS_MIN_WEIGHT,
                cluster["text"][:90],
            )
            return False
        # Ролик без ссылки не выпускаем: смотреть его негде, а «если новость
        # важная — ссылка бы нашлась» (решение автора 18.11). Обычная новость
        # без первоисточника выходит как есть, без ссылки.
        if (
            cluster.get("posts")
            and is_video_lead(cluster["text"])
            and cluster_link_rank(cluster) is None
        ):
            LOG.info("Пропуск ролика без ссылки: %s", cluster["text"][:90])
            return False
        if max_trailers is not None and is_trailer_lead(cluster["text"]):
            if trailers >= max_trailers:
                LOG.info(
                    "Роликов уже %s (потолок %s): пропуск %s",
                    trailers, max_trailers, cluster["text"][:90],
                )
                return False
        # Лимит на канал нужен, чтобы большой канал не занял все слоты.
        # История, которую подтвердили несколько источников, — не его
        # «монополия», поэтому квоту канала она не тратит.
        shared = len(cluster.get("sources", ())) > 1
        if (
            channel_limit is not None
            and not shared
            and per_channel.get(cluster["channel"], 0) >= channel_limit
        ):
            return False
        key = story_franchise(cluster["text"])
        if key and key in used_franchises:
            return False
        subject = story_subject(cluster["text"])
        if subject and subject in used_subjects:
            LOG.info(
                "Пропуск второй новости про «%s»: %s", subject, cluster["text"][:90]
            )
            return False
        if not good_enough(cluster):
            below.setdefault(id(cluster), cluster)
            return False
        box_office = is_box_office_news(cluster["text"])
        if box_office and used_box_office:
            LOG.info(
                "Пропуск второй новости про сборы: %s", cluster["text"][:90]
            )
            return False
        selected.append(cluster)
        if is_trailer_lead(cluster["text"]):
            trailers += 1
        if len(cluster.get("sources", ())) <= 1:
            per_channel[cluster["channel"]] = per_channel.get(cluster["channel"], 0) + 1
        if key:
            used_franchises.add(key)
        if subject:
            used_subjects.add(subject)
        if box_office:
            used_box_office = True
        return True

    for cluster in clusters:
        if len(selected) >= limit:
            return selected
        try_add(cluster, MAX_NEWS_PER_CHANNEL)

    # Слотов не хватило — ослабляем лимит на канал (на один пункт сверх
    # квоты), но не снимаем его и не трогаем франшизу: две новости об одной
    # вселенной в подборке выглядят как повтор.
    chosen = {id(cluster) for cluster in selected}
    for cluster in clusters:
        if len(selected) >= limit:
            break
        if id(cluster) in chosen:
            continue
        if try_add(cluster, MAX_NEWS_PER_CHANNEL + 1):
            chosen.add(id(cluster))

    rejected = [cluster for key, cluster in below.items() if key not in chosen]
    if len(selected) < limit and rejected:
        LOG.info(
            "Порог качества %.2f: не взято %s новост(ей), лучшая из них — вес %.2f: %s",
            min_weight,
            len(rejected),
            cluster_weight(rejected[0]),
            rejected[0]["text"][:90],
        )
    return selected
