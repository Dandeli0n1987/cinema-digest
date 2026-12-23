"""Запуск навигации: прочитать канал, обновить состояние, пересобрать и выложить оглавления.

Состояние лежит в `nav_state.json` (ветка `state`), по разделу на канал: тестовый
канал и «Киновестник» не мешают друг другу. Ручные правки живут отдельно, в
`nav_config.json`, бот этот файл не пишет.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from .channel import fetch_all_posts
from .constants import LOG
from .nav_publish import NavTelegramError, Publisher, send_admin
from .navigation import (
    build_navigation,
    merge_posts,
    render_index,
    render_pin,
    text_hash,
)

STATE_VERSION = 1
FULL_SCAN_DAYS = 7
FAILURES_BEFORE_ALERT = 3
# Админу сообщаем только о свежих постах: старые видны в логе, а при первом запуске
# лента нечитаемых постов за полтора года завалила бы чат.
NOTIFY_MAX_AGE_DAYS = 45
LINK_PLACEHOLDER = "ССЫЛКА_НА_ОГЛАВЛЕНИЕ"


@dataclass
class NavSettings:
    channel: str  # имя канала без @
    token: str | None
    admin_chat_id: str | None
    state_file: Path
    dry_run: bool = False
    full_scan: bool = False
    pause: float = 1.0
    initialize: bool = False

    @property
    def chat_id(self) -> str:
        return f"@{self.channel}"

    @property
    def scan_url(self) -> str:
        return f"https://t.me/s/{self.channel}"


@dataclass
class NavResult:
    channel_ok: bool = True
    in_nav: int = 0
    unparsed: int = 0
    changed_posts: int = 0
    created: int = 0
    edited: int = 0
    errors: int = 0
    summary: str = ""
    texts: dict = field(default_factory=dict)


# ── Состояние ───────────────────────────────────────────────────────────

def new_channel_state() -> dict:
    return {
        "posts": {},
        "messages": {"pin": None, "pinned": False, "indexes": {}},
        "hashes": {"pin": "", "indexes": {}},
        "last_full_scan": None,
        "notified": [],
        "failures": 0,
    }


def load_state(path: Path) -> dict:
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"version": STATE_VERSION, "channels": {}}
    except (OSError, ValueError) as exc:
        raise SystemExit(f"Навигация: не удалось прочитать nav_state.json ({path})") from exc
    if (not isinstance(state, dict) or state.get("version") != STATE_VERSION
            or not isinstance(state.get("channels"), dict)):
        raise SystemExit("Навигация: неизвестная версия или структура nav_state.json")
    return state


def _check_messages(chan: dict, config: dict) -> None:
    """Перед первой правкой проверяем номера всех оглавлений и закрепа."""
    try:
        messages = chan["messages"]
        ids = [messages["pin"]]
        for index in config["indexes"]:
            title = index["title"]
            parts = messages["indexes"][title]
            hashes = chan["hashes"]["indexes"][title]
            if not isinstance(parts, list) or not parts or not isinstance(hashes, list) or len(parts) != len(hashes):
                raise ValueError(title)
            ids.extend(parts)
        if any(type(i) is not int or i <= 0 for i in ids) or len(ids) != len(set(ids)):
            raise ValueError("неверные номера сообщений")
    except (KeyError, TypeError, ValueError) as exc:
        raise SystemExit("Навигация: повреждены данные оглавлений или закрепа в nav_state.json") from exc


def save_state(path: Path, state: dict) -> None:
    """Пишет через временный файл, чтобы обрыв не оставил половину состояния."""
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(state, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(temp, path)


def _digest(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


def _needs_full_scan(settings: NavSettings, chan: dict, now: dt.datetime) -> tuple[bool, str]:
    if settings.full_scan:
        return True, "запрошен полный проход"
    if not chan["posts"]:
        return True, "состояния ещё нет"
    last = chan.get("last_full_scan")
    if not last:
        return True, "полный проход ещё не делался"
    age = now - dt.datetime.fromisoformat(last)
    if age >= dt.timedelta(days=FULL_SCAN_DAYS):
        return True, f"прошлый полный проход был {age.days} дн. назад"
    return False, ""


# ── Публикация ──────────────────────────────────────────────────────────

class _Run:
    """Один запуск: общие счётчики и сохранение состояния после каждого шага."""

    def __init__(self, settings: NavSettings, config: dict, state: dict, chan: dict, publisher: Publisher | None):
        self.settings = settings
        self.config = config
        self.state = state
        self.chan = chan
        self.publisher = publisher
        self.result = NavResult()

    def save(self) -> None:
        if not self.settings.dry_run:
            save_state(self.settings.state_file, self.state)

    def message_url(self, message_id: int) -> str:
        return f"https://t.me/{self.settings.channel}/{message_id}"

    def publish_index(self, index: dict, parts: list[str]) -> list[int | None]:
        """Выкладывает части оглавления; возвращает номера сообщений по частям (None — не вышло)."""
        title = index["title"]
        ids = self.chan["messages"]["indexes"].setdefault(title, [])
        hashes = self.chan["hashes"]["indexes"].setdefault(title, [])
        out: list[int | None] = []
        for number, text in enumerate(parts, start=1):
            digest = _digest(text)
            slot = number - 1
            label = f"«{title}»" + (f", часть {number}" if len(parts) > 1 else "")
            try:
                if slot < len(ids):
                    if hashes[slot] == digest:
                        out.append(ids[slot])
                        continue
                    outcome = self.publisher.edit(ids[slot], text)
                    if outcome == "missing":
                        LOG.warning(
                            "Навигация: сообщение оглавления %s (№%s) удалено в канале, отправляю заново",
                            label,
                            ids[slot],
                        )
                        ids[slot] = self.publisher.send(text)
                        self.result.created += 1
                    elif outcome == "edited":
                        self.result.edited += 1
                        LOG.info("Навигация: оглавление %s (сообщение №%s) отредактировано: текст изменился", label, ids[slot])
                    else:
                        LOG.info("Навигация: оглавление %s (сообщение №%s) уже актуально", label, ids[slot])
                    hashes[slot] = digest
                else:
                    message_id = self.publisher.send(text)
                    ids.append(message_id)
                    hashes.append(digest)
                    self.result.created += 1
                    LOG.info("Навигация: оглавление %s создано, сообщение №%s", label, message_id)
                out.append(ids[slot])
            except Exception as exc:  # noqa: BLE001
                self.result.errors += 1
                LOG.warning("Навигация: не удалось выложить оглавление %s: %s", label, exc)
                out.append(ids[slot] if slot < len(ids) else None)
            self.save()
        for extra in ids[len(parts):]:
            LOG.warning(
                "Навигация: у оглавления «%s» стало меньше частей, лишнее сообщение №%s оставлено — удалите его вручную",
                title,
                extra,
            )
        return out

    def publish_pin(self, text: str) -> None:
        digest = _digest(text)
        messages = self.chan["messages"]
        pin_id = messages["pin"]
        try:
            if pin_id is None:
                pin_id = self.publisher.send(text)
                messages["pin"] = pin_id
                messages["pinned"] = False
                self.chan["hashes"]["pin"] = digest
                self.result.created += 1
                LOG.info("Навигация: закреп создан, сообщение №%s", pin_id)
                self.save()
            elif self.chan["hashes"]["pin"] != digest:
                outcome = self.publisher.edit(pin_id, text)
                if outcome == "missing":
                    LOG.warning("Навигация: закреп №%s удалён в канале, отправляю заново и закрепляю", pin_id)
                    messages["pin"] = None
                    messages["pinned"] = False
                    self.publish_pin(text)
                    return
                self.chan["hashes"]["pin"] = digest
                if outcome == "edited":
                    self.result.edited += 1
                LOG.info("Навигация: закреп (сообщение №%s) %s", pin_id, "отредактирован" if outcome == "edited" else "уже актуален")
            # Закрепление отдельным шагом и до успеха: раньше при сбое pinChatMessage
            # хеш уже был сохранён, и следующий запуск больше не пытался закрепить.
            # Состояние без флага (старые запуски) считаем закреплённым.
            if not messages.get("pinned", True):
                self.publisher.pin(pin_id)
                messages["pinned"] = True
                LOG.info("Навигация: сообщение №%s закреплено без уведомления", pin_id)
        except Exception as exc:  # noqa: BLE001
            self.result.errors += 1
            LOG.warning("Навигация: не удалось обновить закреп: %s", exc)
        self.save()


def _notify_admin(run: _Run, built: dict, now: dt.datetime) -> None:
    """Одно сообщение админу про новые нечитаемые посты и кандидатов в «Киноэссе»."""
    chan = run.chan
    notified = set(chan["notified"])
    since = (now - dt.timedelta(days=NOTIFY_MAX_AGE_DAYS)).date().isoformat()

    def fresh(item: dict) -> bool:
        return item["id"] not in notified and (item["date"] or "") >= since

    for item in built["unparsed"]:
        if item["needs_attention"] or item["essay_candidate"]:
            LOG.info(
                "Навигация: пост №%s требует внимания: %s%s",
                item["id"],
                item["reason"],
                "" if fresh(item) else " (старый или уже сообщали, админу не пишу)",
            )
    unreadable = [item for item in built["unparsed"] if item["needs_attention"] and fresh(item)]
    candidates = [item for item in built["unparsed"] if item["essay_candidate"] and fresh(item)]
    if not unreadable and not candidates:
        return
    lines = ["📚 Навигация Киновестника"]
    if unreadable:
        lines.append("")
        lines.extend(
            f"Пост №{item['id']} без читаемого текста: добавь рубрику и название в overrides ({item['url']})"
            for item in unreadable
        )
    if candidates:
        lines.append("")
        lines.append("Похоже на эссе (вопрос в заголовке и длинный текст), в навигацию сам не попадёт:")
        lines.extend(f"№{item['id']} «{item['first_line'][:80]}» ({item['url']})" for item in candidates)
        lines.append("Если это эссе, добавь в overrides рубрику «Киноэссе».")
    text = "\n".join(lines)
    if run.settings.dry_run:
        LOG.info("Навигация: DRY RUN, админу ушло бы сообщение:\n%s", text)
        return
    if send_admin(run.settings.token or "", run.settings.admin_chat_id, text):
        chan["notified"] = sorted(notified | {item["id"] for item in unreadable + candidates})
        run.save()


def run_navigation(settings: NavSettings, config: dict, now: dt.datetime | None = None) -> NavResult:
    """Один проход: чтение канала → разбор → оглавления → закреп → состояние."""
    state = load_state(settings.state_file)
    channels = state["channels"]
    if not settings.dry_run:
        if settings.channel in channels:
            _check_messages(channels[settings.channel], config)
        elif not settings.initialize:
            raise SystemExit(f"Навигация: восстановите nav_state.json для @{settings.channel}. "
                             "Только для нового канала укажите --initialize.")
        elif any(name.casefold() == settings.channel.casefold() for name in channels):
            raise SystemExit("Навигация: проверьте регистр имени канала в nav_state.json")
    chan = channels.setdefault(settings.channel, new_channel_state())
    records = chan["posts"]
    now = (now or dt.datetime.now(dt.timezone.utc)).replace(microsecond=0)
    publisher = None if settings.dry_run else Publisher(settings.token or "", settings.chat_id, pause=settings.pause)
    run = _Run(settings, config, state, chan, publisher)
    result = run.result
    if not settings.dry_run and not settings.token:
        raise SystemExit("Не задана переменная окружения TELEGRAM_BOT_TOKEN")

    full, why = _needs_full_scan(settings, chan, now)
    LOG.info(
        "Навигация: канал @%s, %s проход%s%s",
        settings.channel,
        "полный" if full else "быстрый (свежие страницы)",
        f" ({why})" if why else "",
        ", DRY RUN" if settings.dry_run else "",
    )

    def known(post: dict) -> bool:
        record = records.get(str(post["message_id"]))
        return post.get("service") or bool(record and record["text_hash"] == text_hash(post))

    fetched = fetch_all_posts(settings.scan_url, is_known=None if full else known, pause=settings.pause)
    if fetched is None or not fetched[0]:
        if fetched is not None:
            LOG.warning("Навигация: страница канала не разобралась ни в один пост — возможно, изменилась вёрстка t.me/s")
        result.channel_ok = False
        chan["failures"] = int(chan.get("failures", 0)) + 1
        LOG.warning("Навигация: канал не прочитан (подряд неудачных запусков: %s), оглавления не трогаю", chan["failures"])
        run.save()
        if chan["failures"] == FAILURES_BEFORE_ALERT and not settings.dry_run:
            send_admin(
                settings.token or "",
                settings.admin_chat_id,
                f"⚠️ Навигация: канал @{settings.channel} не читается {FAILURES_BEFORE_ALERT} запуска подряд. "
                "Проверь, не изменилась ли вёрстка t.me/s.",
            )
        result.summary = "Навигация: итог — канал не прочитан, оглавления не изменены"
        LOG.info(result.summary)
        return result
    chan["failures"] = 0

    posts, complete = fetched
    LOG.info("Навигация: прочитано постов %s, страницы дошли до начала канала: %s", len(posts), "да" if complete else "нет")
    # Свои оглавления и закреп — тоже посты канала: первая строка «Кино на вечер» подошла бы под рубрику,
    # и оглавление ссылалось бы само на себя. Их номера бот знает из состояния и не считает постами.
    own_ids = {message_id for ids in chan["messages"]["indexes"].values() for message_id in ids}
    if chan["messages"]["pin"] is not None:
        own_ids.add(chan["messages"]["pin"])
    posts = [post for post in posts if post["message_id"] not in own_ids]
    for message_id in own_ids:
        if records.pop(str(message_id), None) is not None:
            LOG.info("Навигация: №%s — моё оглавление или закреп, из постов убираю", message_id)
    changed = merge_posts(records, posts, config, full_scan=complete)
    result.changed_posts = len(changed)
    if complete:
        chan["last_full_scan"] = now.isoformat()
    run.save()

    built = build_navigation(records, config, settings.channel)
    result.in_nav = sum(len(entries) for entries in built["entries"].values())
    result.unparsed = len(built["unparsed"])
    per_rubric = ", ".join(f"{rubric} {len(entries)}" for rubric, entries in built["entries"].items())
    LOG.info("Навигация: в навигации %s постов (%s)", result.in_nav, per_rubric)
    LOG.info("Навигация: пропущено по правилам: %s", ", ".join(f"{k} {v}" for k, v in built["ignored"].items()) or "нет")
    readable = [item for item in built["unparsed"] if item["reason"] != "только медиа, подписи нет"]
    media_only = [item for item in built["unparsed"] if item["reason"] == "только медиа, подписи нет"]
    LOG.info("Навигация: не разобрано %s постов, из них только медиа %s", len(built["unparsed"]), len(media_only))
    for item in readable:
        LOG.info("Навигация: не разобрано №%s %s: %s «%s»", item["id"], item["url"], item["reason"], item["first_line"][:70])
    if media_only:
        LOG.info("Навигация: только медиа без подписи: №%s", ", ".join(str(item["id"]) for item in media_only))

    # Тексты оглавлений
    rendered: dict[str, list[str]] = {}
    for index in config["indexes"]:
        groups = {rubric: built["entries"].get(rubric, []) for rubric in index["rubrics"]}
        rendered[index["title"]] = render_index(index, groups, config)
    result.texts = {"indexes": rendered}

    if settings.dry_run:
        known_ids = chan["messages"]["indexes"]
        links = {}
        for title, parts in rendered.items():
            ids = known_ids.get(title, [])
            links[title] = [
                run.message_url(ids[number]) if number < len(ids) else LINK_PLACEHOLDER for number in range(len(parts))
            ]
        pin_text = render_pin(config, settings.channel, links)
        result.texts["pin"] = pin_text
        for title, parts in rendered.items():
            for number, text in enumerate(parts, start=1):
                LOG.info("Навигация: DRY RUN, оглавление «%s», часть %s из %s:\n%s", title, number, len(parts), text)
        LOG.info("Навигация: DRY RUN, закреп:\n%s", pin_text)
    else:
        links = {}
        complete_links = True
        for index in config["indexes"]:
            title = index["title"]
            ids = run.publish_index(index, rendered[title])
            if any(message_id is None for message_id in ids):
                complete_links = False
            links[title] = [run.message_url(message_id) for message_id in ids if message_id is not None]
        if complete_links:
            run.publish_pin(render_pin(config, settings.channel, links))
        else:
            LOG.warning("Навигация: не все оглавления выложены, закреп в этот раз не обновляю")

    _notify_admin(run, built, now)
    run.save()

    result.summary = (
        f"Навигация: итог — в навигации {result.in_nav}, не разобрано {result.unparsed}, "
        f"изменилось постов {result.changed_posts}, оглавлений создано {result.created}, "
        f"отредактировано {result.edited}, ошибок {result.errors}"
        + (", DRY RUN: в канал ничего не отправлено" if settings.dry_run else "")
    )
    LOG.info(result.summary)
    return result


__all__ = ["NavResult", "NavSettings", "NavTelegramError", "load_state", "run_navigation", "save_state"]
