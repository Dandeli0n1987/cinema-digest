"""Источники новостей: Telegram-каналы, RSS и сообщения боту."""

from __future__ import annotations

import datetime as dt
import email.utils
import re
import statistics
import time
import urllib.parse
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed

from .compose import (
    shorten_news_text,
)
from .config import (
    Config,
)
from .constants import (
    DEFAULT_CHANNEL_URL,
    LOG,
    MAX_TRAILERS_PER_POST,
    RSS_RELATIVE_SCORE,
)
from .filters import (
    CINEMA_TOPIC_RE,
    game_news_reason,
    low_value_news_reason,
    stop_word_reason,
)
from .http import (
    SESSION,
    describe_error,
    tg_ok,
    tg_url,
)
from .ranking import (
    BOX_OFFICE_DAILY_THEME,
    age_adjusted_views,
    cluster_stories,
    MINOR_THEME,
    TRAILER_THEME,
    cluster_weight,
    is_box_office_news,
    is_repeat_trailer,
    post_value,
    reprint_theme_cap,
    select_top_clusters,
    significance_factor,
    theme_for_cluster,
)
from .text import (
    clean_news_text,
    duplicate_reason,
    repeat_reason,
    strip_tags,
    truncate_news,
)


# Пермалинк поста в веб-превью канала: `data-post="канал/номер"`.
POST_PERMALINK_RE = re.compile(r'data-post="([A-Za-z0-9_]+/\d+)"')

# Сколько символов присланной боту новости хранить. Режется по границе
# слова: 21.11 текст обрывался на «…Обиженный из-за нех».
MAX_USER_NEWS_CHARS = 300


def parse_views(value: str) -> int:
    text = (
        value.strip()
        .upper()
        .replace("\xa0", "")
        .replace(" ", "")
        .replace(",", ".")
    )
    multiplier = 1
    if any(marker in text for marker in ("K", "К", "ТЫС")):
        multiplier = 1_000
    elif any(marker in text for marker in ("M", "М", "МЛН")):
        multiplier = 1_000_000

    match = re.search(r"\d+(?:\.\d+)?", text)
    if not match:
        return 0
    try:
        return int(float(match.group(0)) * multiplier)
    except ValueError:
        return 0


def get_user_submitted_news(cfg: Config) -> tuple[list[str], int]:
    """Возвращает новости из чата и offset для подтверждения апдейтов.

    Принимаются сообщения из чата публикации и личные сообщения боту от
    пользователей из ALLOWED_USER_IDS — так новость можно прислать в личку,
    не заходя в канал. Offset подтверждаем только после успешной публикации:
    если скрипт упадёт, сообщения не потеряются.
    """
    cutoff = time.time() - 86_400
    highest_update_id = 0
    news: list[str] = []
    stats = {"всего": 0, "чужой чат": 0, "старое": 0, "бот": 0, "не в allowlist": 0,
             "короткое": 0, "дубль": 0, "подборка": 0, "принято": 0}

    try:
        response = SESSION.get(
            tg_url(cfg, "getUpdates"),
            params={"timeout": 0, "allowed_updates": '["message"]'},
            timeout=10,
        )
        if not tg_ok(response):
            LOG.warning("getUpdates: HTTP %s %s", response.status_code, response.text[:150])
            return news, 0
        updates = response.json().get("result", [])
    except Exception as exc:  # noqa: BLE001
        LOG.warning("Не удалось прочитать сообщения из чата: %s", describe_error(exc))
        return news, 0

    stats["всего"] = len(updates)
    for update in updates:
        highest_update_id = max(highest_update_id, int(update.get("update_id", 0)))
        message = update.get("message") or {}
        chat = message.get("chat") or {}
        chat_id = str(chat.get("id", ""))
        sender = message.get("from") or {}
        # Личка боту: только от проверенных авторов, иначе любой желающий
        # мог бы подсунуть новость в канал.
        dm_from_allowed = (
            chat.get("type") == "private"
            and bool(cfg.allowed_user_ids)
            and sender.get("id") in cfg.allowed_user_ids
        )
        if chat_id != str(cfg.tg_chat_id) and not dm_from_allowed:
            stats["чужой чат"] += 1
            continue
        if int(message.get("date", 0)) < cutoff:
            stats["старое"] += 1
            continue

        if sender.get("is_bot"):
            stats["бот"] += 1
            continue
        if cfg.allowed_user_ids and sender.get("id") not in cfg.allowed_user_ids:
            stats["не в allowlist"] += 1
            continue

        text = (message.get("text") or message.get("caption") or "").strip()
        if len(text) <= 10 or text.startswith("/"):
            stats["короткое"] += 1
            continue

        text = clean_news_text(text)
        # Присланное боту — тоже новость, а не индульгенция: нарезку списком
        # («номинанты: ▫ … ▫ …») в пост не тащим, она и так обрывается
        # на середине (08.12 третьим пунктом ушёл обрезанный список).
        reason = low_value_news_reason(text)
        if reason:
            stats["подборка"] += 1
            LOG.info("Сообщение пропущено (прислали боту: %s): %s", reason, text[:80])
            continue
        reason = duplicate_reason(text, news)
        if reason:
            stats["дубль"] += 1
            LOG.info("Сообщение пропущено (дубль: %s): %s", reason, text[:80])
            continue

        stats["принято"] += 1
        LOG.info(
            "Сообщение принято (автор %s, %s симв.): %s",
            sender.get("id"),
            len(text),
            text[:100],
        )
        news.append(truncate_news(text, MAX_USER_NEWS_CHARS))

    LOG.info(
        "Личные сообщения: %s | принято %s, чужой чат %s, старое %s, бот %s, "
        "не в allowlist %s, короткое %s, дубль %s",
        stats["всего"], stats["принято"], stats["чужой чат"], stats["старое"],
        stats["бот"], stats["не в allowlist"], stats["короткое"], stats["дубль"],
    )
    return news, (highest_update_id + 1 if highest_update_id else 0)


def ack_updates(cfg: Config, offset: int) -> None:
    if not offset:
        return
    try:
        SESSION.get(
            tg_url(cfg, "getUpdates"),
            params={"offset": offset, "timeout": 0},
            timeout=10,
        )
    except Exception as exc:  # noqa: BLE001
        LOG.warning("Не удалось подтвердить апдейты: %s", describe_error(exc))


def fetch_channel_posts(cfg: Config, url: str, now_utc, cutoff) -> tuple[list[dict], dict]:
    """Читает один t.me/s/<канал> и возвращает посты вместе со статистикой отбора."""
    username = url.rstrip("/").rsplit("/", 1)[-1]
    stats = {
        "всего": 0, "старое": 0, "короткое": 0, "стоп-слово": 0,
        "не про кино": 0, "дубль": 0, "мало просмотров": 0, "принято": 0,
    }

    try:
        response = SESSION.get(url, timeout=10)
        response.raise_for_status()
        blocks = response.text.split("tgme_widget_message_wrap")
    except Exception as exc:  # noqa: BLE001
        LOG.warning("Канал @%s: не удалось прочитать: %s", username, describe_error(exc))
        return [], stats

    stats["всего"] = max(0, len(blocks) - 1)
    posts: list[dict] = []
    baseline: list[float] = []
    self_link = f"t.me/{username}".lower()

    for block in blocks[1:]:
        text_match = re.search(
            r'<div class="tgme_widget_message_text[^"]*"[^>]*>(.*?)</div>',
            block,
            re.DOTALL,
        )
        time_match = re.search(r'<time datetime="([^"]+)"', block)
        views_match = re.search(
            r'<span class="tgme_widget_message_views">([^<]+)</span>', block
        )
        if not time_match:
            continue

        raw_time = time_match.group(1)
        try:
            published = dt.datetime.fromisoformat(raw_time.replace("Z", "+00:00"))
        except ValueError:
            continue
        if published.tzinfo is None:
            published = published.replace(tzinfo=dt.timezone.utc)

        age_hours = max(0.0, (now_utc - published).total_seconds() / 3600)
        views = parse_views(views_match.group(1)) if views_match else 0
        permalink_match = POST_PERMALINK_RE.search(block)
        permalink = f"https://t.me/{permalink_match.group(1)}" if permalink_match else ""
        # База для рейтинга — все посты страницы, включая старые, рекламу
        # и посты без текста: по двум-трём прошедшим фильтр медиана шумная.
        if views_match:
            baseline.append(age_adjusted_views(views, age_hours))

        if not text_match:
            continue
        if published < cutoff:
            stats["старое"] += 1
            continue

        raw_html = text_match.group(1)
        text = re.sub(r"<br\s*/?>", " ", raw_html)
        text = re.sub(
            r'<a[^>]+href="(https?://[^"]+)"[^>]*>(.*?)</a>',
            lambda m: m.group(2)
            if self_link in m.group(1).lower()
            else f"{m.group(2)} ({m.group(1)})",
            text,
        )
        # Эмодзи канала — украшение поста, а не новость: 21.11 «⚡️Маколей
        # Калкин сыграет…» ушло в пост со значком. Подпись канала вырезается
        # до этого: она держится на значке «📰».
        text = clean_news_text(text)

        if len(text) < 40:
            stats["короткое"] += 1
            continue

        stop = stop_word_reason(text)
        if stop:
            stats["стоп-слово"] += 1
            LOG.info("Пропуск новости [@%s] (%s): %s", username, stop, text[:80])
            continue

        low_value = low_value_news_reason(text)
        if low_value:
            stats["стоп-слово"] += 1
            LOG.info("Пропуск новости [@%s] (%s): %s", username, low_value, text[:80])
            continue

        game = game_news_reason(text)
        if game:
            stats["не про кино"] += 1
            LOG.info("Пропуск новости [@%s] (%s): %s", username, game, text[:80])
            continue

        if not CINEMA_TOPIC_RE.search(text):
            stats["не про кино"] += 1
            LOG.info("Пропуск новости [@%s] (не про кино): %s", username, text[:80])
            continue

        if cfg.min_news_views and views < cfg.min_news_views:
            stats["мало просмотров"] += 1
            LOG.info(
                "Пропуск новости [@%s] (просмотров %s < %s): %s",
                username,
                views,
                cfg.min_news_views,
                text[:80],
            )
            continue

        candidate = {
            "text": shorten_news_text(text, 320),
            "views": views,
            "adjusted": age_adjusted_views(views, age_hours),
            "age_hours": age_hours,
            "channel": username,
            # Пост-источник: если в тексте нет внешней ссылки, новость
            # останется хотя бы со ссылкой на сам пост в канале. По нему же
            # «Главное за неделю» берёт фото, не угадывая постер по названию.
            "permalink": permalink,
        }

        duplicate_index = None
        duplicate = None
        for index, post in enumerate(posts):
            reason = duplicate_reason(text, [post["text"]])
            if reason:
                duplicate_index = index
                duplicate = reason
                break

        if duplicate_index is not None:
            stats["дубль"] += 1
            # Один канал мог дать и кадр, и трейлер одной истории. Оставляем
            # трейлер: он информативнее, даже если кадр вышел раньше.
            if post_value(candidate) > post_value(posts[duplicate_index]):
                posts[duplicate_index] = candidate
                LOG.info(
                    "Замена дубля [@%s] (%s): оставляю более информативный пост",
                    username, duplicate,
                )
            else:
                LOG.info(
                    "Пропуск новости [@%s] (дубль: %s): %s",
                    username, duplicate, text[:80],
                )
            continue

        stats["принято"] += 1
        posts.append(candidate)

    stats["_baseline"] = statistics.median(baseline) if baseline else 0.0
    stats["_baseline_posts"] = len(baseline)
    return posts, stats


def parse_rss_date(raw: str) -> dt.datetime | None:
    """Разбирает дату RSS (RFC-822) или Atom (ISO-8601) в UTC."""
    raw = (raw or "").strip()
    if not raw:
        return None
    parsed = None
    try:
        parsed = email.utils.parsedate_to_datetime(raw)
    except (TypeError, ValueError):
        parsed = None
    if parsed is None:
        try:
            parsed = dt.datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.timezone.utc)
    return parsed.astimezone(dt.timezone.utc)


def parse_rss_items(xml_text: str) -> list[dict]:
    """Достаёт из RSS/Atom-ленты заголовки, ссылки, описания и даты."""
    if not xml_text or not xml_text.strip():
        return []
    try:
        root = ET.fromstring(xml_text.lstrip("\ufeff \t\r\n"))
    except ET.ParseError as exc:
        LOG.warning("RSS: не удалось разобрать XML: %s", exc)
        return []

    items: list[dict] = []
    for node in root.iter():
        tag = node.tag.rsplit("}", 1)[-1].lower()
        if tag not in {"item", "entry"}:
            continue
        fields: dict[str, str] = {}
        for child in node:
            name = child.tag.rsplit("}", 1)[-1].lower()
            value = (child.text or "").strip()
            if name == "link" and not value:
                value = (child.attrib.get("href") or "").strip()
            if name and value and name not in fields:
                fields[name] = value

        title = strip_tags(fields.get("title", ""))
        if not title:
            continue
        link = fields.get("link") or fields.get("guid") or fields.get("id") or ""
        description = strip_tags(
            fields.get("description")
            or fields.get("summary")
            or fields.get("encoded")
            or fields.get("content")
            or ""
        )
        items.append(
            {
                "title": title,
                "link": link,
                "description": description,
                "published": parse_rss_date(
                    fields.get("pubdate")
                    or fields.get("published")
                    or fields.get("updated")
                    or fields.get("date")
                    or ""
                ),
            }
        )
    return items


def decode_rss(raw: bytes, declared: str = "") -> str:
    """Декодирует ленту: кодировка из XML-заголовка важнее HTTP-заголовков."""
    candidates: list[str] = []
    match = re.search(rb'encoding=["\']([A-Za-z0-9_-]+)["\']', raw[:300])
    if match:
        candidates.append(match.group(1).decode("ascii", "ignore"))
    if declared:
        candidates.append(declared)
    candidates.extend(("utf-8", "cp1251"))
    for encoding in candidates:
        try:
            return raw.decode(encoding, errors="strict")
        except (LookupError, UnicodeDecodeError):
            continue
    return raw.decode("utf-8", errors="replace")


def fetch_rss_posts(cfg: Config, url: str, now_utc, cutoff) -> tuple[list[dict], dict]:
    """Читает RSS-ленту и возвращает материалы в том же виде, что и посты каналов."""
    name = (urllib.parse.urlsplit(url).hostname or url).lower()
    if name.startswith("www."):
        name = name[4:]
    stats = {
        "всего": 0, "старое": 0, "без даты": 0, "короткое": 0, "стоп-слово": 0,
        "не про кино": 0, "дубль": 0, "мало просмотров": 0, "принято": 0,
    }

    try:
        response = SESSION.get(url, timeout=15)
        response.raise_for_status()
    except Exception as exc:  # noqa: BLE001
        LOG.warning("RSS %s: не удалось прочитать: %s", name, describe_error(exc))
        return [], stats

    items = parse_rss_items(decode_rss(response.content, response.encoding or ""))
    stats["всего"] = len(items)
    posts: list[dict] = []

    for item in items:
        published = item["published"]
        if published is None:
            stats["без даты"] += 1
            continue
        age_hours = max(0.0, (now_utc - published).total_seconds() / 3600)
        if published < cutoff:
            stats["старое"] += 1
            continue

        text = item["title"]
        description = item["description"]
        if description and description != text:
            if text[:25].lower() in description.lower():
                text = description
            else:
                text = f"{text}. {description}"
        text = clean_news_text(text)

        if len(text) < 30:
            stats["короткое"] += 1
            continue

        stop = stop_word_reason(text)
        if stop:
            stats["стоп-слово"] += 1
            LOG.info("Пропуск новости RSS %s (%s): %s", name, stop, text[:80])
            continue

        low_value = low_value_news_reason(text)
        if low_value:
            stats["стоп-слово"] += 1
            LOG.info("Пропуск новости RSS %s (%s): %s", name, low_value, text[:80])
            continue

        game = game_news_reason(text)
        if game:
            stats["не про кино"] += 1
            LOG.info("Пропуск новости RSS %s (%s): %s", name, game, text[:80])
            continue

        if not CINEMA_TOPIC_RE.search(text):
            stats["не про кино"] += 1
            LOG.info("Пропуск новости RSS %s (не про кино): %s", name, text[:80])
            continue

        candidate = {
            "text": shorten_news_text(text, 320),
            "views": 0,
            "adjusted": 0.0,
            "relative": RSS_RELATIVE_SCORE,
            "age_hours": age_hours,
            "channel": name,
            # Адрес статьи: в тексте RSS-новости ссылки нет, и без него
            # история из одних RSS-пересказов выходила в пост без ссылки.
            "link": item["link"] if item["link"].startswith("http") else "",
        }

        duplicate_index = None
        duplicate = None
        for index, post in enumerate(posts):
            reason = duplicate_reason(text, [post["text"]])
            if reason:
                duplicate_index = index
                duplicate = reason
                break

        if duplicate_index is not None:
            stats["дубль"] += 1
            # В ленте тоже встречается кадр и следом трейлер той же истории:
            # оставляем трейлер, иначе он теряется из-за порядка материалов.
            if post_value(candidate) > post_value(posts[duplicate_index]):
                posts[duplicate_index] = candidate
                LOG.info(
                    "Замена дубля RSS %s (%s): оставляю более информативный пост",
                    name,
                    duplicate,
                )
            else:
                LOG.info(
                    "Пропуск новости RSS %s (дубль: %s): %s", name, duplicate, text[:80]
                )
            continue

        stats["принято"] += 1
        posts.append(candidate)

    return posts, stats


def get_top_channel_news(
    cfg: Config,
    exclude_news,
    previous_news=None,
    limit: int = 6,
    min_count: int = 0,
    now_utc: dt.datetime | None = None,
    details: list | None = None,
) -> list[str]:
    """Собирает новости из каналов и RSS и ранжирует их относительно уровня источника.

    Абсолютные просмотры нельзя сравнивать между каналами: у большого канала
    50 000 — обычный пост, у маленького — вирусный. Поэтому рейтинг считается как
    просмотры / медиана просмотров этого канала. У RSS просмотров нет, поэтому
    им назначается фиксированный средний рейтинг.

    Пересказы одной новости из разных источников склеиваются в кластер (по ссылке,
    общим словам или совпадению имён), а его рейтинг — сумма рейтингов разных
    источников: популярная история поднимается наверх, но в пост попадает одним
    пунктом. Просмотры поправлены на возраст поста, а сверх `min_count` новостей
    берутся только те, что проходят порог качества.
    """
    # now_utc передают регрессионные тесты: снимок канала проверяется
    # на тот момент, когда он был сделан.
    now_utc = now_utc or dt.datetime.now(dt.timezone.utc)
    cutoff = now_utc - dt.timedelta(hours=cfg.news_max_age_hours)
    urls = cfg.channel_urls or (DEFAULT_CHANNEL_URL,)
    rss_urls = cfg.rss_urls
    names = ", ".join("@" + url.rstrip("/").rsplit("/", 1)[-1] for url in urls)

    LOG.info(
        "Каналы: %s | окно %s ч, минимум просмотров %s",
        names,
        cfg.news_max_age_hours,
        cfg.min_news_views or "без ограничения",
    )
    if rss_urls:
        LOG.info("RSS-источники: %s", ", ".join(rss_urls))

    channels: list[tuple[str, list[dict], dict]] = []
    rss_feeds: list[tuple[str, list[dict], dict]] = []
    workers = max(1, min(6, len(urls) + len(rss_urls)))
    with ThreadPoolExecutor(max_workers=workers) as executor:
        channel_futures = {
            executor.submit(fetch_channel_posts, cfg, url, now_utc, cutoff): url
            for url in urls
        }
        rss_futures = {
            executor.submit(fetch_rss_posts, cfg, url, now_utc, cutoff): url
            for url in rss_urls
        }
        for future in as_completed({**channel_futures, **rss_futures}):
            url = channel_futures.get(future) or rss_futures[future]
            is_rss = future in rss_futures
            label = (urllib.parse.urlsplit(url).hostname or url).lower()
            if label.startswith("www."):
                label = label[4:]
            if not is_rss:
                label = url.rstrip("/").rsplit("/", 1)[-1]
            try:
                posts, stats = future.result()
            except Exception as exc:  # noqa: BLE001
                LOG.warning("%s %s: %s", "RSS" if is_rss else "Канал", label, describe_error(exc))
                continue
            if is_rss:
                rss_feeds.append((label, posts, stats))
            else:
                channels.append((label, posts, stats))

    order = {url.rstrip("/").rsplit("/", 1)[-1]: index for index, url in enumerate(urls)}
    channels.sort(key=lambda item: order.get(item[0], 99))
    rss_order = {
        (urllib.parse.urlsplit(url).hostname or url).lower().removeprefix("www."): index
        for index, url in enumerate(rss_urls)
    }
    rss_feeds.sort(key=lambda item: rss_order.get(item[0], 99))

    all_posts: list[dict] = []
    for username, posts, stats in channels:
        LOG.info(
            "Канал @%s: всего %s | принято %s, старое %s, короткое %s, "
            "стоп-слово %s, не про кино %s, дубль %s, мало просмотров %s",
            username, stats["всего"], stats["принято"], stats["старое"],
            stats["короткое"], stats["стоп-слово"], stats["не про кино"],
            stats["дубль"], stats["мало просмотров"],
        )

        median = stats.get("_baseline") or 0.0
        if median <= 0:
            adjusted = [post["adjusted"] for post in posts]
            median = statistics.median(adjusted) if adjusted else 0.0
        denominator = median if median > 0 else 1.0
        LOG.info(
            "Канал @%s: медиана просмотров с поправкой на возраст %.0f (по %s постам страницы)",
            username, median, stats.get("_baseline_posts", 0),
        )

        for post in posts:
            post["relative"] = post["adjusted"] / denominator
            all_posts.append(post)

    for name, posts, stats in rss_feeds:
        LOG.info(
            "RSS %s: всего %s | принято %s, старое %s, без даты %s, короткое %s, "
            "стоп-слово %s, не про кино %s, дубль %s",
            name, stats["всего"], stats["принято"], stats["старое"],
            stats["без даты"], stats["короткое"], stats["стоп-слово"],
            stats["не про кино"], stats["дубль"],
        )
        all_posts.extend(posts)

    all_posts.sort(key=lambda post: (post["relative"], post["adjusted"]), reverse=True)

    # Отсекаем то, что уже было в прошлом дайджесте, и то, что прислал
    # пользователь: повторять вчерашнюю сагу не нужно, даже если она снова
    # набрала просмотры.
    filtered: list[dict] = []
    for post in all_posts:
        reason = repeat_reason(post["text"], previous_news or [])
        if reason:
            LOG.info(
                "Пропуск новости [@%s] (повтор прошлого кинодня: %s): %s",
                post["channel"], reason, post["text"][:80],
            )
            continue
        reason = duplicate_reason(post["text"], list(exclude_news))
        if reason:
            LOG.info(
                "Пропуск новости [@%s] (уже была: %s): %s",
                post["channel"], reason, post["text"][:80],
            )
            continue
        filtered.append(post)

    # Одна история из нескольких источников — один пункт; рейтинг истории
    # растёт от подтверждения, но с убывающей отдачей.
    clusters = cluster_stories(filtered)
    for cluster in clusters:
        base_theme = significance_factor(cluster["text"])
        cluster["theme"] = theme_for_cluster(cluster["text"], cluster["sources"], cluster["posts"])
        if cluster["theme"] != base_theme:
            LOG.info(
                "Слух без подтверждения: тема %.2f → %.2f: %s",
                base_theme, cluster["theme"], cluster["text"][:80],
            )
        # Русская перепечатка пересказывает чужую рецензию: тема 1.4 (уровень
        # трейлера) давала «Рецензии на сериалы» проходной вес.
        capped = reprint_theme_cap(cluster["theme"], cluster["text"], cluster["sources"])
        if capped != cluster["theme"]:
            LOG.info(
                "Перепечатка не поднимает тему: %.2f → %.2f: %s",
                cluster["theme"], capped, cluster["text"][:80],
            )
            cluster["theme"] = capped
        # Сборы в ежедневном посте — рядовая новость, а не «самое интересное
        # за день»: тема 1.0 вместо 1.4. Иначе касса с тремя перепечатками
        # обгоняла трейлеры и крупные события (16.11).
        if is_box_office_news(cluster["text"]) and cluster["theme"] > BOX_OFFICE_DAILY_THEME:
            LOG.info(
                "Сборы в дневном посте: тема %.2f → %.2f: %s",
                cluster["theme"], BOX_OFFICE_DAILY_THEME, cluster["text"][:80],
            )
            cluster["theme"] = BOX_OFFICE_DAILY_THEME
        # Не первый ролик: достаточно, чтобы это сказал хоть один пересказ
        # (12.11: intermedia — «в трейлере», kg-portal — «второй тизер»).
        if cluster["theme"] == TRAILER_THEME and any(
            is_repeat_trailer(post["text"]) for post in cluster.get("posts", [])
        ):
            LOG.info("Не первый трейлер (по одному из пересказов): %s", cluster["text"][:80])
            cluster["theme"] = MINOR_THEME
        cluster["weight"] = cluster_weight(cluster)
    clusters.sort(key=lambda cluster: cluster["weight"], reverse=True)

    for index, cluster in enumerate(clusters[: max(limit * 3, limit)], 1):
        LOG.info(
            "Кластер №%s: %s источник(ов) (%s), рейтинг %.2f × тема %.2f = вес %.2f: %s",
            index, len(cluster["sources"]), ", ".join(cluster["sources"]),
            cluster["score"], cluster["theme"],
            cluster["weight"],
            cluster["text"][:110],
        )

    selected = select_top_clusters(
        clusters,
        limit,
        min_weight=cfg.min_news_weight,
        min_count=min_count,
        max_trailers=MAX_TRAILERS_PER_POST,
    )

    for index, cluster in enumerate(selected, 1):
        LOG.info(
            "Кандидат №%s [%s, вес %.2f, источников %s, возраст=%.1f ч]: %s",
            index,
            cluster["channel"],
            cluster["weight"],
            len(cluster["sources"]),
            cluster["age_hours"],
            cluster["text"][:110],
        )
    if details is not None:
        details.extend(
            {
                "text": cluster["text"],
                "sources": list(cluster["sources"]),
                "score": cluster["score"],
                "theme": cluster.get("theme"),
                "weight": cluster.get("weight", 0.0),
                "link_origin": cluster.get("link_origin", ""),
                "permalink": cluster.get("permalink", ""),
            }
            for cluster in selected
        )
    return [cluster["text"] for cluster in selected]
