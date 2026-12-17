"""Подтверждение источников: голоса, независимость и рейтинг истории.

Правила продукта:
- один канал — один голос (лучший его пост), общая ссылка — тоже один голос;
- русские перепечатки (intermedia, kinonews, film.ru, kg-portal) — один голос;
- подтверждение с убывающей отдачей: сильнейший голос + четверть от
  остальных, но не больше CONFIRMATION_BONUS_CAP.

Раньше рейтинг был суммой всех источников, и пять перепечаток одного слуха
давали 5× — больше, чем одиночное увольнение (13.11: «Доктора Думу»
перепечатали пять каналов). 18.11 русские перепечатки снова начали добирать
до +1.0 и кастинг обошёл трейлеры — поэтому потолок бонуса опущен до половины.
"""

from __future__ import annotations

from ..constants import REPRINT_SOURCES
from ..text import canonical_url, canonical_urls


CONFIRMATION_BONUS = 0.25
CONFIRMATION_BONUS_CAP = 0.5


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
