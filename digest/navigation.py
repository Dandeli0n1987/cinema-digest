"""Навигация «Киновестника»: рубрика по первой строке, названия строк, оглавления.

Здесь только чистая логика без сети и файлов: по посту решает, в какую рубрику
он идёт, собирает из постов тексты оглавлений и закрепа и делит оглавление на
части. Нейросети нет: одинаковый заголовок всегда даёт одинаковый результат.
Чтение канала лежит в `digest/channel.py`, отправка в Telegram — в
`digest/nav_publish.py`, точка входа — `nav.py`.
"""

from __future__ import annotations

import hashlib
import html
import json
import re
from functools import lru_cache
from pathlib import Path

from .channel import plain_lines
from .constants import LOG, MONTHS_RU
from .text import visible_length

# Эмодзи, ▎, пробелы и прочее перед первым словом первой строки.
LEADING_JUNK_RE = re.compile(r"^[^\w«\"“„(]+")
QUOTED_RE = re.compile(r'«([^»]+)»|"([^"]+)"|“([^”]+)”')
TITLE_EDGE = " \t:;,.–—-"
FIRST_LINE_LIMIT = 200
# Полный проход считает удалёнными посты, которых нет на страницах. Если таких
# вдруг много, это скорее поломка разбора t.me/s (вёрстка, неполная выдача),
# чем удаление руками: строки не трогаем и предупреждаем админа.
MASS_DELETE_MIN = 5
MASS_DELETE_SHARE = 0.1


@lru_cache(maxsize=None)
def _pattern(source: str) -> re.Pattern:
    return re.compile(source, re.IGNORECASE)


def validate_config(config: dict) -> None:
    """Проверяет nav_config.json; ошибка — по-русски и с названием того, что не так."""
    rubrics = config.get("rubrics")
    if not isinstance(rubrics, dict) or not rubrics:
        raise ValueError("В nav_config.json нет раздела «rubrics»")
    for name, spec in rubrics.items():
        if not spec.get("patterns"):
            raise ValueError(f"У рубрики «{name}» нет вариантов написания (patterns)")
        for source in spec["patterns"]:
            try:
                _pattern(source)
            except re.error as exc:
                raise ValueError(f"Рубрика «{name}»: неверное регулярное выражение {source!r}: {exc}") from None
    used: list[str] = []
    for index in config.get("indexes", []):
        for rubric in index.get("rubrics", []):
            if rubric not in rubrics:
                raise ValueError(f"Оглавление «{index.get('title')}»: рубрики «{rubric}» нет в разделе rubrics")
            used.append(rubric)
    for rubric in rubrics:
        if used.count(rubric) != 1:
            raise ValueError(f"Рубрика «{rubric}» должна входить ровно в одно оглавление, сейчас в {used.count(rubric)}")
    for group in config.get("ignore", []):
        for source in group.get("patterns", []):
            try:
                _pattern(source)
            except re.error as exc:
                raise ValueError(f"Раздел ignore «{group.get('reason')}»: неверное выражение {source!r}: {exc}") from None
    limits = config.get("limits", {})
    if int(limits.get("max_links", 0)) < 1 or int(limits.get("max_chars", 0)) < 200:
        raise ValueError("В разделе limits нужны max_links ≥ 1 и max_chars ≥ 200")
    if not isinstance(config.get("overrides", {}), dict):
        raise ValueError("Раздел overrides должен быть объектом «номер поста → правка»")


def load_config(path: Path | str) -> dict:
    config = json.loads(Path(path).read_text(encoding="utf-8"))
    validate_config(config)
    return config


# ── Определение рубрики ─────────────────────────────────────────────────

def _collapse(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _first_quote(text: str) -> str | None:
    match = QUOTED_RE.search(text)
    if not match:
        return None
    return _collapse(next(group for group in match.groups() if group)).strip(TITLE_EDGE) or None


def _extract_title(mode: str, rest: str, clean: str, later_lines: list[str], date: str | None) -> str:
    rest = rest.strip(TITLE_EDGE)
    if mode == "whole_line":
        return clean.rstrip(TITLE_EDGE) or clean
    if mode == "week":
        title = "Неделя до"
        if date:
            year, month, day = (int(part) for part in date.split("-"))
            title = f"Неделя до {day} {MONTHS_RU[month]} {year}"
        return title
    if mode == "quote_first":
        found = _first_quote(rest)
        if found:
            return found
        for line in later_lines[:2]:
            found = _first_quote(line)
            if found:
                return found
    return rest or clean.rstrip(TITLE_EDGE) or clean


def _ignore_reason(raw_first: str, clean: str, config: dict) -> str | None:
    for group in config.get("ignore", []):
        for source in group["patterns"]:
            pattern = _pattern(source)
            if pattern.search(raw_first) or pattern.search(clean):
                return group["reason"]
    return None


def classify(post: dict, config: dict) -> dict:
    """Решение по посту: в навигацию, пропустить или «не разобрано». Всегда с причиной."""
    result = {
        "status": "unparsed",
        "rubric": None,
        "title": None,
        "reason": "",
        "essay_candidate": False,
        "needs_attention": False,
    }
    lines = plain_lines(post["text_html"]) if post.get("text_html") else []
    if not lines:
        if post.get("unsupported"):
            result["reason"] = "формат поста не читается на t.me/s (новый редактор Telegram)"
            result["needs_attention"] = True
        else:
            result["reason"] = "только медиа, подписи нет"
        return result

    raw_first = _collapse(lines[0])
    clean = _collapse(LEADING_JUNK_RE.sub("", raw_first))

    for rubric, spec in config["rubrics"].items():
        for source in spec["patterns"]:
            match = _pattern(source).search(clean)
            if match:
                later = [_collapse(LEADING_JUNK_RE.sub("", line)) for line in lines[1:]]
                title = _extract_title(spec.get("title_mode", "rest"), clean[match.end():], clean, later, post.get("date"))
                result.update(
                    status="nav",
                    rubric=rubric,
                    title=title,
                    reason=f"первая строка начинается с «{match.group(0)}»",
                )
                return result

    text_len = len("\n".join(lines))
    if "?" in raw_first and text_len >= config.get("essay_candidate", {}).get("min_chars", 800):
        result["essay_candidate"] = True
        result["reason"] = f"рубрики нет; похоже на эссе: вопрос в первой строке и {text_len} символов"
        return result

    ignored = _ignore_reason(raw_first, clean, config)
    if ignored:
        result.update(status="ignored", reason=f"в навигацию не идёт: {ignored}")
        return result

    result["reason"] = "в первой строке нет названия рубрики"
    return result


# ── Записи о постах ─────────────────────────────────────────────────────

def text_hash(post: dict) -> str:
    source = (post.get("text_html") or "") + ("|нечитаемый" if post.get("unsupported") else "")
    return hashlib.sha1(source.encode("utf-8")).hexdigest()[:16]


def make_record(post: dict, config: dict) -> dict:
    """Запись о посте для nav_state.json: что бот увидел и что решил."""
    lines = plain_lines(post["text_html"]) if post.get("text_html") else []
    first = _collapse(LEADING_JUNK_RE.sub("", lines[0])) if lines else ""
    return {
        "id": post["message_id"],
        "date": post.get("date"),
        "published_at": post.get("published_at"),
        "url": post["url"],
        "first_line": first[:FIRST_LINE_LIMIT],
        "text_hash": text_hash(post),
        "text_len": len("\n".join(lines)),
        "has_text": bool(lines),
        "unsupported": bool(post.get("unsupported")),
        "album": bool(post.get("album")),
        **classify(post, config),
    }


def _describe(record: dict) -> str:
    if record["status"] == "nav":
        return f"рубрика «{record['rubric']}», строка «{record['title']}» ({record['reason']})"
    if record["status"] == "ignored":
        return f"пропущен: {record['reason']}"
    return f"не разобран: {record['reason']}"


def merge_posts(records: dict, posts: list[dict], config: dict, *, full_scan: bool) -> list[int]:
    """Обновляет записи по прочитанным постам; возвращает номера изменившихся.

    `full_scan` — канал прочитан целиком: посты, которых на страницах нет,
    считаются удалёнными. Неполный проход ничего не удаляет.
    """
    changed: list[int] = []
    seen: set[str] = set()
    for post in posts:
        if post.get("service"):
            continue
        key = str(post["message_id"])
        seen.add(key)
        new = make_record(post, config)
        old = records.get(key)
        if old == new:
            continue
        if old is None:
            LOG.info("Навигация: пост №%s новый, %s", key, _describe(new))
        else:
            LOG.info("Навигация: пост №%s изменён, теперь %s", key, _describe(new))
        records[key] = new
        changed.append(post["message_id"])
    if full_scan:
        missing = sorted(set(records) - seen, key=int)
        limit = max(MASS_DELETE_MIN, int(len(records) * MASS_DELETE_SHARE))
        if len(missing) > limit:
            LOG.warning(
                "Навигация: полный проход не нашёл %s постов из %s (порог %s) — похоже на сбой разбора "
                "t.me/s, а не на удаление; строки не убираю. Первые: №%s",
                len(missing), len(records), limit, ", №".join(missing[:10]),
            )
            return changed
        for key in missing:
            LOG.info("Навигация: пост №%s удалён из канала, строку убираю", key)
            del records[key]
            changed.append(int(key))
    return changed


# ── Ручные правки ───────────────────────────────────────────────────────

def overrides_for(config: dict, channel: str) -> dict:
    """overrides по номерам постов; действуют только для домашнего канала из настроек."""
    overrides = config.get("overrides") or {}
    home = config.get("channel")
    if overrides and home and channel != home:
        LOG.info(
            "Навигация: overrides относятся к каналу @%s, для @%s их не применяю (номера постов другие)",
            home,
            channel,
        )
        return {}
    return overrides


def resolve(record: dict, config: dict, channel: str) -> dict | None:
    """Итог по посту с учётом overrides: строка оглавления или None, если поста в навигации нет."""
    override = overrides_for(config, channel).get(str(record["id"]), {})
    if override.get("hide"):
        return None
    rubric = record["rubric"] if record["status"] == "nav" else None
    wanted = override.get("rubric")
    if wanted:
        if wanted in config["rubrics"]:
            rubric = wanted
        else:
            LOG.warning(
                "Навигация: в overrides у поста №%s неизвестная рубрика «%s», правку рубрики пропускаю",
                record["id"],
                wanted,
            )
    if rubric is None:
        return None
    title = override.get("title") or record["title"] or record["first_line"] or f"Пост №{record['id']}"
    return {"id": record["id"], "rubric": rubric, "title": title, "url": record["url"], "date": record["date"]}


def build_navigation(records: dict, config: dict, channel: str) -> dict:
    """Строки оглавлений по рубрикам (новые сверху), список «не разобрано» и счётчики пропусков."""
    overrides = overrides_for(config, channel)
    for key in overrides:
        if key not in records:
            LOG.warning("Навигация: в overrides указан пост №%s, которого нет среди прочитанных постов канала", key)
    entries: dict[str, list[dict]] = {}
    unparsed: list[dict] = []
    ignored: dict[str, int] = {}
    for record in sorted(records.values(), key=lambda item: item["id"], reverse=True):
        entry = resolve(record, config, channel)
        if entry:
            entries.setdefault(entry["rubric"], []).append(entry)
        elif overrides.get(str(record["id"]), {}).get("hide"):
            continue
        elif record["status"] == "unparsed":
            unparsed.append(
                {
                    key: record[key]
                    for key in ("id", "url", "date", "first_line", "reason", "needs_attention", "essay_candidate")
                }
            )
        elif record["status"] == "ignored":
            ignored[record["reason"]] = ignored.get(record["reason"], 0) + 1
    return {"entries": entries, "unparsed": unparsed, "ignored": ignored}


# ── Тексты постов ───────────────────────────────────────────────────────

def _esc(text: str) -> str:
    return html.escape(text, quote=False)


def _link_line(entry: dict, config: dict) -> str:
    title = entry["title"]
    spec = config["rubrics"].get(entry["rubric"], {})
    if spec.get("quote_title") and "«" not in title:
        title = f"«{title}»"
    return f'• <a href="{entry["url"]}">{_esc(title)}</a>'


def render_index(index: dict, groups: dict[str, list[dict]], config: dict) -> list[str]:
    """Текст оглавления: одна часть или несколько, если не влезли 90 ссылок или 3800 символов."""
    max_links = int(config["limits"]["max_links"])
    max_chars = int(config["limits"]["max_chars"])
    grouped = bool(index.get("grouped"))
    title = index["title"]

    parts: list[str] = []
    lines: list[str] = []
    links = 0

    def header() -> str:
        number = len(parts) + 1
        return f"<b>{_esc(title)}</b>" if number == 1 else f"<b>{_esc(title)} (часть {number})</b>"

    def text(extra: list[str]) -> str:
        return header() + "\n\n" + "\n".join(lines + extra)

    for rubric in index["rubrics"]:
        entries = sorted(groups.get(rubric) or [], key=lambda item: item["id"], reverse=True)
        for position, entry in enumerate(entries):
            line = _link_line(entry, config)
            heading = f"<b>{_esc(rubric)}</b>" if position == 0 else f"<b>{_esc(rubric)} (продолжение)</b>"
            extra: list[str] = []
            if grouped and position == 0:
                extra = ([""] if lines else []) + [heading]
            extra.append(line)
            if links and (links + 1 > max_links or visible_length(text(extra)) > max_chars):
                parts.append(text([]))
                lines, links = [], 0
                extra = ([heading] if grouped else []) + [line]
            lines.extend(extra)
            links += 1
    if links or not parts:
        parts.append(text([]) if links else header() + "\n\nПока здесь пусто.")
    return parts


def render_pin(config: dict, channel: str, links: dict[str, list[str]]) -> str:
    """Закреп: вступление и ссылка на каждое оглавление (и на каждую его часть)."""
    pin = config["pin"]
    out = [f"<b>{_esc(pin['title'])}</b>", "", _esc(pin["intro"]), ""]
    for index in config["indexes"]:
        urls = links.get(index["title"]) or []
        if not urls:
            continue
        line = f'▎<a href="{urls[0]}">{_esc(index["pin_label"])}</a>'
        if len(urls) > 1:
            more = ", ".join(f'<a href="{url}">часть {number}</a>' for number, url in enumerate(urls[1:], start=2))
            line += f" ({more})"
        out.append(line)
    out.append("")
    out.append(f'{pin["footer_emoji"]} <a href="https://t.me/{channel}">{_esc(pin["footer_label"])}</a>')
    return "\n".join(out)


__all__ = [
    "build_navigation",
    "classify",
    "load_config",
    "make_record",
    "merge_posts",
    "overrides_for",
    "render_index",
    "render_pin",
    "resolve",
    "text_hash",
    "validate_config",
    "visible_length",
]
