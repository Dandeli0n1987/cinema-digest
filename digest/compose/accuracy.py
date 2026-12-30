"""Проверки, для которых недостаточно сравнить отдельные цифры в пересказе."""

from __future__ import annotations

import re

from ..text import QUOTED_TITLE_RE, sentence_ends, without_urls


LEAD_ROLE = re.compile(
    r"\bглавн\w* рол(?:ь|и|ей|ью|ям|ями|ях)\b|"
    r"\b(?:сыгра\w*|играет|исполн\w* роль|в роли) главн\w* геро\w*\b", re.I,
)
MAKING_OF = re.compile(
    r"\b(?:ролик\w*|видео) о (?:работе над|съ[её]мках|создании)\b|\bфичурет\w*",
    re.I,
)
VIDEO = re.compile(r"\b(?:ролик\w*|видео\w*|фичурет\w*|репортаж\w*)\b", re.I)
RUMOUR = re.compile(r"^(?:по слухам|ходят слухи|предположительно|по неподтвержд[её]нным данным)\b", re.I)
HEDGE = re.compile(r"\b(?:слух\w*|предположительно|якобы|возможно|может|могут|неподтвержд[её]нн\w*)\b", re.I)
OUTLET = re.compile(r"^(?:Согласно|По данным|По информации|Как сообщает) ([A-Z][\w .&-]{1,39}), ")
DEAL = re.compile(r"\b(?:права на|аукцион\w*|сделк\w*|приобрел\w*|купил\w*)\b", re.I)
DATE = re.compile(
    r"\b(\d{1,2})\s+(января|февраля|марта|апреля|мая|июня|июля|августа|"
    r"сентября|октября|ноября|декабря)\b", re.I,
)
AMOUNT = re.compile(
    r"(?<!\d)([$€₽]?)\s*(\d+(?:[.,]\d+)?)\s*"
    r"(млрд|миллиард\w*|млн|миллион\w*|тыс|тысяч\w*)\b"
    r"(?:\s*(доллар\w*|рубл\w*|евро|зрител\w*|просмотр\w*|[$€₽]))?", re.I,
)
SCALES = {"миллиард": "млрд", "миллион": "млн", "тысяч": "тыс"}
UNITS = {"$": "дол", "₽": "руб", "€": "евр"}


def _amounts(text: str):
    """Одна запись для «$1,54 млрд» и «1.54 миллиарда долларов»."""
    for prefix, number, scale, suffix in AMOUNT.findall(text.lower()):
        unit = prefix or suffix[:3]
        for word, short in SCALES.items():
            if scale.startswith(word):
                scale = short
                break
        yield number.replace(",", "."), scale, UNITS.get(unit, unit)


def _claims_lead_role(text: str) -> bool:
    text = QUOTED_TITLE_RE.sub(" ", text)
    for claim in LEAD_ROLE.finditer(text):
        before = text[:claim.start()]
        if not re.search(r"\bне\s+(?:(?:сыгра\w*|играет|исполни\w*)\s+)?$", before, re.I):
            return True
    return False


def summary_problems(source: str, visible: str) -> list[str]:
    """Сверяем с одним исходником, даже если соседняя новость похожа."""
    source = without_urls(source)
    problems = []
    if _claims_lead_role(visible) and not _claims_lead_role(source):
        problems.append("источник не называет роль главной")
    if MAKING_OF.search(source) and not VIDEO.search(visible):
        problems.append("потеряно событие — ролик о создании фильма")
    if RUMOUR.search(source) and not HEDGE.search(visible):
        problems.append("слух выдан за факт")
    outlet = OUTLET.match(source)
    if outlet and DEAL.search(source) and outlet[1].casefold() not in visible.casefold():
        problems.append("потерян источник сведений о сделке")
    dates = {(int(day), month) for day, month in DATE.findall(source.lower())}
    if dates and any((int(day), month) not in dates for day, month in DATE.findall(visible.lower())):
        problems.append("день и месяц не совпадают с датой в источнике")
    amounts = set(_amounts(source))
    for value, scale, unit in _amounts(visible):
        if amounts and not any(
            (value, scale) == (v, s) and (not unit or not u or unit == u)
            for v, s, u in amounts
        ):
            problems.append("изменено число, масштаб или единица измерения")
            break
    return problems


def release_wording(text: str) -> str:
    """В ссылках пока стоят маркеры, меняем только окончание фразы."""
    text = re.sub(
        r", премьера которого состоится в (\d{4}) году\.$",
        r". Премьера — в \1 году.", text,
    )
    if not text.startswith("Вышел "):
        return text
    return re.sub(
        r"(?:, |\. )(фильм|драма|комедия|картина|мультфильм|хоррор|триллер) "
        r"выйдет в (российский )?прокат (?=\d{1,2} [а-я])",
        lambda m: f". {m[1].capitalize()} в {'российском ' if m[2] else ''}прокате с ",
        text, flags=re.I,
    )


def news_sentence_ends(text: str):
    """Точка внутри названия вроде «Костомаров. Сильнее судьбы» не делит новость."""
    masked = QUOTED_TITLE_RE.sub(lambda m: m[0].replace(".", "_"), text)
    return sentence_ends(masked)


def source_summary(source: str, budget: int | None) -> str | None:
    """Короткая замена на основе текста источника при ошибке модели."""
    plain = " ".join(without_urls(source).split())
    if re.match(r"^(?:Первый )?(?:трейлер|тизер) ", plain, re.I):
        end = next(news_sentence_ends(plain), None)
        if end and plain[end - 1] == ".":
            release = re.match(r" [^.?!]+ выйдет в (российский )?прокат (.+?)\.", plain[end:])
            if release and DATE.fullmatch(release[2]):
                where = "российском " if release[1] else ""
                line = f"{plain[:end]} В {where}прокате с {release[2]}."
                if not budget or len(line) <= budget:
                    return line
    if MAKING_OF.search(plain):
        hero = re.match(r"Герой ([^—,.!?]{2,50}) — [^.!?]+?фильма («[^»]+»)", plain)
        if hero:
            intro = f"В ролике о фильме {hero[2]}"
            if ("— настоящее сердце фильма" in plain
                    and re.search(r"и акт[её]ры, и режисс[её]р\b", plain, re.I)):
                quote = f"{intro} актёры и режиссёр назвали героя {hero[1]} сердцем картины."
                if not budget or len(quote) <= budget:
                    return quote
            line = f"{intro} рассказали о герое {hero[1]}."
            if not budget or len(line) <= budget:
                return line
    outlet = OUTLET.match(plain)
    if outlet:
        sale = re.match(
            r"([\w -]+) выиграл\w* аукцион среди студий и получил\w* права на "
            r"(экранизацию [^,!?]+), заплатив (\d+(?:[,.]\d+)? (?:млн|млрд) (?:долларов|рублей|евро))\.",
            plain[outlet.end():],
        )
        if sale:
            line = f"По данным {outlet[1]}, студия {sale[1]} заплатила {sale[3]} за права на {sale[2]}."
            if not budget or len(line) <= budget:
                return line
    return None
