"""Имя, возраст и профессия именинника: русские формы, отчество, подпись."""

from __future__ import annotations

import re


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
