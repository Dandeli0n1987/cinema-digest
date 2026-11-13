"""Фильтры новостей: стоп-слова, реклама, мусорные посты, «не про кино»."""

from __future__ import annotations

import re

from .text import (
    lead_sentence,
)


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
        r"\bгодовщин",
        r"\bпамяти\b",
        r"\bистория дня\b",
        r"\bмерч\b",
        r"\bлего[- ]?набор",
        r"\bнабор\b[^.]{0,30}\b(?:лего|lego)\b",
        r"\bфан-арт",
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


FACT_MARKER_RE = re.compile(r"(?:^|[\s.,:;])(?:[-—•*]\s+)")


# Посты-подборки («Дайджест трейлеров за неделю», «Итоги месяца») набирают
# много просмотров, но новостью не являются: это список, а не событие.
ROUNDUP_START_RE = re.compile(
    r"^(?:дайджест|итоги|подборка|главное за|трейлеры недели|лучшее за)\b",
    re.IGNORECASE,
)


def low_value_news_reason(text: str) -> str | None:
    """Причина пропуска для постов-«нарезок», которые не тянут на новость."""
    match = INTERVIEW_ROUNDUP_RE.search(text)
    if match:
        facts = FACT_MARKER_RE.findall(text[match.end() :])
        if len(facts) >= 3:
            return None
        return f"«разное из интервью»: фактов {len(facts)} < 3"
    if ROUNDUP_START_RE.match(text.lstrip()):
        return "подборка/дайджест вместо новости"

    markers = FACT_MARKER_RE.findall(text)
    if len(markers) >= 3:
        return f"перечисление вместо новости (пунктов {len(markers)})"
    return None


def stop_word_reason(text: str) -> str | None:
    """Почему пост не новость: стоп-слово в первом предложении или реклама."""
    for pattern in AD_PATTERNS:
        if pattern.search(text):
            return f"реклама {pattern.pattern}"
    lead = lead_sentence(text)
    for pattern in SKIP_PATTERNS:
        if pattern.search(lead):
            return f"стоп-слово {pattern.pattern}"
    if CONTEST_RE.search(lead) and not FESTIVAL_RE.search(text):
        return "стоп-слово конкурс"
    return None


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
