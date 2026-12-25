"""Фильтры новостей как именованные правила: что не является новостью.

Здесь только текст поста, без сети и состояния. Каждое сработавшее правило
возвращается как `FilterHit(rule, reason, group)`:

- `group = "стоп-слово"` — реклама, стоп-слово, мем, светская хроника,
  подборка/перечисление (в статистике канала это счётчик «стоп-слово»);
- `group = "не про кино"` — игровая выручка или отсутствие кино-признаков.

`screen_text(text)` прогоняет правила в том же порядке, в каком их раньше
вызывал `news.py`: реклама/стоп-слова → мусорные форматы → игры → «не про
кино». `reason` — прежние человекочитаемые причины (их проверяют тесты и
показывают логи), поэтому поведение и тексты логов не изменились.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from ..text import QUOTED_TITLE_RE, lead_sentence, second_sentence, without_urls
from .themes import has_site_review


@dataclass(frozen=True)
class FilterHit:
    """Сработавшее правило фильтра: id, причина для лога, группа статистики."""

    rule: str
    reason: str
    group: str


# Реестр id правил фильтра: тест сверяет, что screen_text возвращает только их.
FILTER_RULES = (
    "filter.ad",
    "filter.stop_word",
    "filter.contest",
    "filter.meme",
    "filter.social",
    "filter.interview_roundup",
    "filter.roundup",
    "filter.ranking",
    "filter.enumeration",
    "filter.game",
    "filter.not_cinema",
)

STOP_GROUP = "стоп-слово"
NOT_CINEMA_GROUP = "не про кино"


# Слова, по которым пост считаем «не новостью». Ищем их только в первом
# предложении — там главный факт поста. Раньше поиск шёл по всему тексту,
# и «Вышел трейлер… Вместе с роликом показали и постер» или некролог
# со «словами памяти» в третьем предложении улетали в мусор.
# Кадры и постеры здесь не отсекаются: это минорная тема (см.
# SIGNIFICANCE_MINOR), и в кластере трейлер всегда вытесняет кадр.
SKIP_PATTERNS = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"\bфотосесси",
        r"\bобложк",
        r"\bмем\b",
        r"\bрозыгрыш",
        r"\bразыгрыва",
        r"\bпромо\b",
        r"\b(?:новый|новые|первый|первые|свежий|свежие)\s+взгляд",
        r"\bвзгляд на фильм\b",
        r"\bтест\s*:",
        r"\bугадай",
        r"\bвикторин",
        r"\bстикер",
        r"\bобои\b",
        r"\bв этот день\b",
        r"\bлет назад\b",
        r"\bюбилей",
        r"\b(?:умер(?!енн|ённ)\w*|скончал\w*|погиб(?!ел)\w*)",
        r"\b(?:уш[её]л|ушл[аи])\s+из\s+жизни\b",
        r"^некролог\b",
        r"\bгодовщин",
        r"\bпамяти\b",
        r"\bистория дня\b",
        r"\bмерч\b",
        r"\bлего[- ]?набор",
        r"\bнабор\b[^.]{0,30}\b(?:лего|lego)\b",
        r"\bфан-арт",
        # Концепт-арты — подборка картинок, а не событие. 21.11 «новые
        # концепты отменённого сериала по „Зелёным фонарям“» получили тему
        # мажора (слово «отменённого») и вес 1.75 — и заняли третье место
        # в посте. Отменённый сериал тут фон, новость — галерея артов.
        r"\bконцепт[- ]?арт",
        r"\bконцепт(?:ы|ов|ам|ами|ах|е)?\b",
        r"\bпоздравляем\b",
        r"\bс дн[её]м рождения\b",
        r"\bпромежуточные итоги\b",
        r"\bспецпроект\b",
    )
)


# Реклама и призывы — признак не новости, где бы в посте они ни стояли.
# Шаблоны узкие: «рекламная кампания сезона» и «подписал контракт» — новости.
AD_PATTERNS = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"\bреклама\b",
        r"\bчто[- ]то\s+рекламиру(?:ет|ют)\b",
        r"\berid\b",
        r"\bпромокод",
        r"\bподпиш(?:ись|итесь)\b",
    )
)


# Конкурс-розыгрыш — мусор, конкурс фестиваля — новость.
CONTEST_RE = re.compile(r"\bконкурс", re.IGNORECASE)


FESTIVAL_RE = re.compile(
    r"фестивал|канн|венеци|берлинале|санденс|оскар|конкурсн\w* программ"
    r"|основн\w* конкурс",
    re.IGNORECASE,
)


# «Разное из интервью» — это не новость, если в подборке один-два пункта.
# Оставляем только подборки из трёх и более фактов.
INTERVIEW_ROUNDUP_RE = re.compile(r"\bразное из интервью\b", re.IGNORECASE)


FACT_MARKER_RE = re.compile(r"(?:^|[\s.,:;])(?:[-—•*]\s+|[▫▪◦·]\s*)")


# Посты-подборки («Дайджест трейлеров за неделю», «Итоги месяца») набирают
# много просмотров, но новостью не являются: это список, а не событие.
ROUNDUP_START_RE = re.compile(
    r"^(?:дайджест|итоги|подборка|главное за|трейлеры недели|лучшее за)\b",
    re.IGNORECASE,
)

# Рейтинг нескольких работ, а не оценка одной. Слова внутри названий
# пропускаем. «Вошёл в топ-10 по сборам» само по себе остаётся новостью.
RANKED_ITEMS = (
    r"(?:(?:мульт)?фильм(?:ы|ов)|сериал(?:ы|ов)|картин(?:ы)?|телешоу|шоу|"
    r"акт[её]р(?:ы|ов)|актрис(?:ы)?|режисс[её]р(?:ы|ов)|эпизод(?:ы|ов))\b"
)
RANKING_RE = re.compile(
    r"\b(?:анти[- ]?топ|антирейтинг)\b|"
    r"\bтоп(?:[\s‐‑–—-]*\d{1,3})?\b\s+(?:из\s+)?"
    rf"(?:{RANKED_ITEMS}|лучших\b|худших\b|самых\b)|"
    r"\b(?:лучш(?:ие|их)|худш(?:ие|их)|самы[ех]\s+(?:популярн|ожидаем|трендов|кассов)\w*)"
    rf"\s+(?:\w+\s+){{0,2}}{RANKED_ITEMS}|"
    rf"\bрейтинг\s+(?:\d+\s+)?(?:{RANKED_ITEMS}|проект(?:а|ов)\b)|"
    r"\b(?:десятка|пят[её]рка)\s+года\b|"
    r"\b(?:лучшие|худшие)\s+за\s+год\b",
    re.IGNORECASE,
)
RANKING_INTRO_RE = re.compile(
    r"^рейтинг\b|\b(?:самым популярным|лучшим|худшим)\b.{0,60}\b(?:по версии|года)\b",
    re.IGNORECASE,
)
CHART_ENTRY_RE = re.compile(
    r"\b(?:вош[её]л|вошла|попал[ао]?|поднял[ао]?сь|возглавил[ао]?)\b.{0,30}\bтоп\b",
    re.IGNORECASE,
)
# «Стриминги отменили десять сериалов в 2026 году» — годовой обзор.
# Не путать с объявлением одной платформы об одновременной отмене проектов.
YEAR_RECAP_RE = re.compile(
    r"(?:\b(?:стриминги|онлайн-кинотеатры|студии)\b.{0,35}\b(?:отменили|закрыли)\s+"
    r"(?:\d+|десять|пять|двадцать)\s+(?:\w+\s+)?(?:сериалов|фильмов|проектов)\b|"
    r"^\d+\s+(?:сериалов|фильмов|проектов),?\s+которые\b.{0,25}\b(?:закрыли|отменили)\b)"
    r".{0,40}\b(?:за|в)\s+(?:20\d\d|этом|уходящем|прошедшем)\s+году?\b",
    re.IGNORECASE,
)
NUMBERED_ITEM_RE = re.compile(r"(?<!\S)([123])[.)]\s+(?=\S)")


def _is_ranking(text: str) -> bool:
    lead = QUOTED_TITLE_RE.sub("«…»", lead_sentence(text))
    if YEAR_RECAP_RE.search(lead):
        return True
    match = RANKING_RE.search(lead)
    if not match:
        # Короткий заголовок «Рейтинг Marvel». Не проверяем справку
        # после самостоятельных новостей о релизах, трейлерах или кассе.
        if not RANKING_INTRO_RE.search(lead):
            return False
        second = QUOTED_TITLE_RE.sub("«…»", second_sentence(text))
        return bool(RANKING_RE.search(second) or re.search(r"\bитоги 20\d\d года\b", second, re.I))
    if CHART_ENTRY_RE.search(lead) and re.search(r"\b(?:кассов|сбор|просмотр|прокат)\w*", lead, re.I):
        return False
    # «В фильме снимутся лучшие актёры» не является рейтингом.
    return not re.search(r"\b(?:снимутся|сыграют|собрались|снялись)\b", lead[:match.start()], re.I)


# Мем и светская хроника: лексика кинематографическая, а события в посте нет.
# 17.11 в пост попали «POV: смотришь „Мстителей“ и видишь, как выходит
# Паттинсон» и «Прекрасная Кэйли Спэни на прошедшем спецпоказе» — оба набрали
# просмотры и заняли два слота из трёх.
MEME_RE = re.compile(
    r"\bPOV\b|\bржу\b|\bРЖАКА\b|\bшутк\w*|\bшутят\b|\bприкол\w*|\bмем\w*",
    re.IGNORECASE,
)

# «Фильм А»? «Фильм Б»? Нет, я смотрю… — вопросы уже разбили текст
# на предложения. Проверяем начало поста целиком, без привязки к тайтлам.
VIEWING_JOKE_RE = re.compile(
    r'^(?:[«"][^»"\n]{1,80}[»"]\s*\?\s*){2,4}нет,\s+я\s+(?:смотрю|пересматриваю)\b',
    re.IGNORECASE,
)

# Смена поля профиля в рамках промокампании сама по себе не событие.
PROFILE_CHANGE_RE = re.compile(
    r"\b(?:аккаунты?|профил[ьи])\b[^.!?]{0,80}\b(?:сменил|изменил|обновил)[аи]?\s+"
    r"(?:сво[еёюй]\s+)?(?:местоположение|положение|статус|геолокацию|аватарку)\b",
    re.IGNORECASE,
)

# «На премьере», «посетила спецпоказ», «на мировой премьере» — светская хроника.
APPEARANCE_RE = re.compile(
    r"\b(?:на|посетил\w*|посетила|посетили)\s+"
    r"(?:(?:прошедш\w*|миров\w*|перв\w*|финальн\w*|закрыт\w*|премьерн\w*)\s+)?"
    r"(?:спецпоказ\w*|показ\w*|премьер\w*|фестивал\w*|вечеринк\w*|дорожк\w*)",
    re.IGNORECASE,
)

# Событие в первом предложении: то, из-за чего пост — новость. Если его нет,
# а человек просто появился на показе, это хроника, а не новость.
EVENT_VERB_RE = re.compile(
    r"\b(?:объявил\w*|объявлен\w*|вышел|вышла|вышли|выйдет|выпустил\w*|"
    r"снимет|снимут|снимается|отменил\w*|отменён\w*|утвердил\w*|утверждён\w*|"
    r"назначен\w*|показал\w*|показан\w*|представил\w*|представлен\w*|стал\w*|"
    r"собрал\w*|заработал\w*|подписал\w*|опубликовал\w*|раскрыл\w*|"
    r"стартует|дебютировал\w*|получил\w*|пройд[её]т|прошл[аио]\w*|"
    r"провалил\w*|вернётся|вернется|присоединил\w*)",
    re.IGNORECASE,
)


# Игровая индустрия — не кино. 22.11 в пост попала «GTA VI показала крупнейший
# старт… выручка за день 3,79 млрд долларов»: кинорубрике её не оправдывает даже
# сравнение со сборами «Мстителей». Экранизации, трейлеры и кастинг в адаптациях
# игр — по-прежнему кино и проходят.
GAME_TITLE_RE = re.compile(
    r"\bGTA\b|\bвидеоигр\w*|\bигров\w*\s+индустри\w*|\bSteam\b|\bPlayStation\b|"
    r"\bXbox\b|\bгеймпле\w*|\bгеймдев\w*",
    re.IGNORECASE,
)

GAME_MONEY_RE = re.compile(
    # Деньги игры — когда игра в родительном падеже после слова о деньгах
    # («выручка игры», «продажи игры»). Обратный порядок не годится: «Новые
    # „Голодные игры“ заработали 120 млн» — это касса фильма, а не игры.
    r"\b(?:выручка|продажи|продаж\w*|заработ\w*|старт\w*|релиз\w*)\b"
    r"[^.]{0,40}\bигр(?:ы|и|ой|ам|ах)\b",
    re.IGNORECASE,
)

CINEMA_WORD_RE = re.compile(
    r"\bфильм\w*|\bсериал\w*|\bэкранизац\w*|\bкино\b|\bкартин\w*|\bтрейлер\w*|\bтизер\w*",
    re.IGNORECASE,
)


# Признаки того, что пост вообще про кино. Без них в дайджест попадают
# случайные новости канала (заводы, политика, спорт).
CINEMA_TOPIC_RE = re.compile(
    r"\b(?:фильм|кино|сериал|трейлер|тизер|постер|акт[её]р|актрис|режисс|"
    r"сценар|студи|премьер|прокат|сбор|бокс-офис|эпизод|сезон|франшиз|"
    r"экранизац|анимац|мультфильм|фестивал|оскар|канн|венеци|берлинале|"
    r"комикс|супергеро|продолжени|спин-офф|каст|съёмк|съемк|сиквел|"
    r"приквел|ремейк|адаптац|кинокомикс|премьера)\w*"
    r"|\b(?:dc|dcu|marvel|netflix|hbo|disney|pixar|sony|paramount|universal|"
    r"warner|amazon|hulu|a24|lionsgate|кинопоиск|иви|okko|wink|start)\b"
    r"|\b(?:бэтмен|супермен|мстител|человек-паук|джокер|готэм)\w*"
    # 17.11 новость «Роберт Паттинсон официально утвержден на роль Джеймса
    # Бонда» ушла в «не про кино»: в списке не было ни «роли», ни франшизы.
    r"|\bрол(?:ь|и|ей|ью|ям|ях)\b|\bутвержд(?:[её]н[аоы]?|или|ил[аи]?)\b"
    r"|\bперсонаж\w*|\bбонд\w*|\b007\b"
    r"|\bstudios?\b",
    re.IGNORECASE,
)


# Признаки того, что модель «проговорилась»: эхо правил, заглушки шаблона,
# счётчик символов, Markdown вместо HTML. Такой текст в канал не уходит.
JUNK_PATTERNS = tuple(
    re.compile(pattern, re.IGNORECASE | re.MULTILINE)
    for pattern in (
        r"\[\s*новость",
        r"\[\s*имя",
        r"\[\s*возраст",
        r"\[\s*url",
        r"\[\s*фильмы",
        r"\[\s*дата",
        r"check\s*limit",
        r"^\s*\*\s*check",
        r"\(\d+\s*(?:chars?|символ\w*)\)",
        r"^шаблон\s*:",
        r"^правила\s*:",
        r"^дата\s*:",
        r"^новость\s*\d+\s*:",
    )
)


def _social_or_meme_hit(text: str) -> FilterHit | None:
    """Мем или светская хроника вместо новости."""
    lead = lead_sentence(text)
    if MEME_RE.search(lead) or VIEWING_JOKE_RE.match(text):
        return FilterHit("filter.meme", "мем вместо новости", STOP_GROUP)
    if PROFILE_CHANGE_RE.search(lead) and not EVENT_VERB_RE.search(lead):
        return FilterHit("filter.social", "смена данных профиля в соцсетях", STOP_GROUP)
    if APPEARANCE_RE.search(lead) and not EVENT_VERB_RE.search(lead):
        return FilterHit("filter.social", "светская хроника вместо новости", STOP_GROUP)
    return None


def social_or_meme_reason(text: str) -> str | None:
    hit = _social_or_meme_hit(text)
    return hit.reason if hit else None


def _stop_hit(text: str) -> FilterHit | None:
    """Реклама, стоп-слово в первом предложении или конкурс без фестиваля."""
    for pattern in AD_PATTERNS:
        if pattern.search(text):
            return FilterHit("filter.ad", f"реклама {pattern.pattern}", STOP_GROUP)
    lead = lead_sentence(text)
    for pattern in SKIP_PATTERNS:
        if pattern.search(lead):
            return FilterHit("filter.stop_word", f"стоп-слово {pattern.pattern}", STOP_GROUP)
    if CONTEST_RE.search(lead) and not FESTIVAL_RE.search(text):
        return FilterHit("filter.contest", "стоп-слово конкурс", STOP_GROUP)
    return None


def stop_word_reason(text: str) -> str | None:
    hit = _stop_hit(text)
    return hit.reason if hit else None


def _low_value_hit(text: str) -> FilterHit | None:
    """Мем, светская хроника, подборка или перечисление вместо новости."""
    social = _social_or_meme_hit(text)
    if social:
        return social
    match = INTERVIEW_ROUNDUP_RE.search(text)
    if match:
        facts = FACT_MARKER_RE.findall(text[match.end():])
        if len(facts) >= 3:
            return None
        return FilterHit(
            "filter.interview_roundup",
            f"«разное из интервью»: фактов {len(facts)} < 3",
            STOP_GROUP,
        )
    if ROUNDUP_START_RE.match(text.lstrip()):
        return FilterHit(
            "filter.roundup", "подборка/дайджест вместо новости", STOP_GROUP
        )
    if _is_ranking(text):
        return FilterHit(
            "filter.ranking", "рейтинг или итоговая подборка вместо новости", STOP_GROUP
        )
    if "123" in "".join(NUMBERED_ITEM_RE.findall(without_urls(text))):
        return FilterHit(
            "filter.enumeration", "нумерованный список вместо новости", STOP_GROUP
        )
    markers = FACT_MARKER_RE.findall(text)
    if len(markers) >= 3:
        return FilterHit(
            "filter.enumeration",
            f"перечисление вместо новости (пунктов {len(markers)})",
            STOP_GROUP,
        )
    return None


def low_value_news_reason(text: str) -> str | None:
    hit = _low_value_hit(text)
    return hit.reason if hit else None


def _game_hit(text: str) -> FilterHit | None:
    """Новость про игру, а не про кино: выручка, продажи, релиз.

    В рубрике о кино такие посты держатся только за упоминание фильма рядом
    («больше, чем собрал „Мстители“»), поэтому кино-слово в первом
    предложении — повод пропустить проверку: экранизация и ролики игр остаются.
    """
    lead = lead_sentence(text)
    if not (GAME_TITLE_RE.search(lead) or GAME_MONEY_RE.search(lead)):
        return None
    if CINEMA_WORD_RE.search(lead):
        return None
    return FilterHit("filter.game", "игровая новость вместо кино", NOT_CINEMA_GROUP)


def game_news_reason(text: str) -> str | None:
    hit = _game_hit(text)
    return hit.reason if hit else None


def _not_cinema_hit(text: str) -> FilterHit | None:
    """Нет ни одного кино-признака — пост не про кино."""
    if CINEMA_TOPIC_RE.search(text):
        return None
    # Одного Metacritic недостаточно: там также оценивают игры и музыку.
    lead = lead_sentence(text)
    if has_site_review(lead, film_only=True):
        return None
    return FilterHit("filter.not_cinema", "не про кино", NOT_CINEMA_GROUP)


# Порядок проверок — как в news.py до выноса: стоп-слова, мусорные форматы,
# игры, «не про кино». Первое сработавшее правило и есть причина пропуска.
_SCREEN_CHECKS = (_stop_hit, _low_value_hit, _game_hit, _not_cinema_hit)


def screen_text(text: str) -> FilterHit | None:
    """Полный фильтр поста: первое сработавшее правило или None (проходит)."""
    for check in _SCREEN_CHECKS:
        hit = check(text)
        if hit:
            return hit
    return None
