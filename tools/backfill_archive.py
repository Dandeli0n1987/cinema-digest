"""Заполняет архив прошлыми дайджестами из канала (t.me/s/<канал>), с просмотрами.

    python tools/backfill_archive.py                    # в archive.jsonl
    python tools/backfill_archive.py --pages 30 --out archive.jsonl

Листает веб-превью канала назад (?before=<id>), берёт посты-дайджесты
(«Кинодень» / «Новостной дайджест»), разбирает новости и именинников.
Даты, которые уже есть в архиве, не дублируются. Записи помечены
"backfilled": true — у них нет весов и источников, зато есть просмотры
на момент заполнения.
"""

from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import main as m  # noqa: E402
from digest import archive  # noqa: E402

POST_RE = re.compile(r'data-post="([A-Za-z0-9_]+)/(\d+)"')
VIEWS_RE = re.compile(r'<span class="tgme_widget_message_views">([^<]+)</span>')
TEXT_RE = re.compile(r'<div class="tgme_widget_message_text[^"]*"[^>]*>(.*?)</div>', re.DOTALL)
TIME_RE = re.compile(r'<time datetime="([^"]+)"')
PREV_RE = re.compile(r'rel="prev" href="[^"]*before=(\d+)"')
PERSON_RE = re.compile(r"^[•·-]\s*(.+?)\s*\((\d+)\s*(?:год|года|лет)\)\s*[-—–]\s*(.+)$")


def plain_lines(raw_html: str) -> list[str]:
    text = re.sub(r"<br\s*/?>", "\n", raw_html, flags=re.IGNORECASE)
    text = html.unescape(re.sub(r"<[^>]+>", "", text))
    return [line.strip() for line in text.splitlines() if line.strip()]


def block_after(lines: list[str], header: str) -> list[str]:
    """Строки-пункты после заголовка блока («— Именинники дня:») до следующего блока."""
    out, inside = [], False
    for line in lines:
        if line.lstrip("—– ").lower().startswith(header.lower()):
            inside = True
            continue
        if inside:
            if line.startswith(("—", "–", "📰")):
                break
            out.append(line)
    return out


def parse_post(block: str, channel: str) -> dict | None:
    post = POST_RE.search(block)
    text_match = TEXT_RE.search(block)
    time_match = TIME_RE.search(block)
    if not (post and text_match and time_match):
        return None
    raw = text_match.group(1)
    lowered = raw.lower()
    if "кинодень" not in lowered and "новостной дайджест" not in lowered:
        return None
    published = dt.datetime.fromisoformat(time_match.group(1).replace("Z", "+00:00"))
    message_id = int(post.group(2))
    views_match = VIEWS_RE.search(block)
    lines = plain_lines(raw)

    celebrities = []
    for line in block_after(lines, "Именинники дня"):
        person = PERSON_RE.match(line)
        if person:
            celebrities.append(
                {"name": person.group(1), "age": int(person.group(2)), "movies": person.group(3)}
            )
    premieres = []
    for line in block_after(lines, "Премьеры дня"):
        title, _, kind = line.lstrip("•·- ").partition(" — ")
        premieres.append({"title": title.strip(), "kind": kind.strip() or None})

    return {
        "date": published.astimezone(m.MSK).date().isoformat(),
        "published_at": published.astimezone(dt.timezone.utc).replace(microsecond=0).isoformat(),
        "message_id": message_id,
        "url": f"https://t.me/{post.group(1)}/{message_id}",
        "writer": None,
        "news": [{"from": "канал", "text": item} for item in m.parse_digest_news(raw)],
        "celebrities": celebrities,
        "premieres": premieres,
        "text": raw.strip(),
        "views": {
            "count": m.parse_views(views_match.group(1)) if views_match else None,
            "at": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat(),
        },
        "backfilled": True,
    }


def collect(channel_url: str, pages: int) -> list[dict]:
    channel = channel_url.rstrip("/").rsplit("/", 1)[-1]
    found: dict[int, dict] = {}
    url = channel_url
    for page in range(pages):
        response = m.SESSION.get(url, timeout=20)
        response.raise_for_status()
        blocks = response.text.split("tgme_widget_message_wrap")[1:]
        for block in blocks:
            post = parse_post(block, channel)
            if post:
                found[post["message_id"]] = post
        prev = PREV_RE.search(response.text)
        print(f"  страница {page + 1}: постов {len(blocks)}, дайджестов всего {len(found)}")
        if not prev or not blocks:
            break
        url = f"{channel_url}?before={prev.group(1)}"
        time.sleep(1)
    return sorted(found.values(), key=lambda post: post["published_at"])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--channel", default=m.DEFAULT_DIGEST_URL, help="t.me/s/<канал>")
    parser.add_argument("--pages", type=int, default=50, help="сколько страниц листать назад")
    parser.add_argument("--out", type=Path, default=None, help="файл архива (по умолчанию ARCHIVE_FILE)")
    args = parser.parse_args()

    out = args.out or archive.archive_path()
    existing = archive.load_archive(out)
    known_dates = {post.get("date") for post in existing}
    posts = collect(args.channel, args.pages)

    # Один дайджест в день: если в день вышло несколько (перезапуск), берём последний.
    by_date: dict[str, dict] = {}
    for post in posts:
        by_date[post["date"]] = post
    added = [post for date, post in sorted(by_date.items()) if date not in known_dates]

    merged = sorted(existing + added, key=lambda post: post.get("published_at", ""))
    out.write_text("".join(json.dumps(post, ensure_ascii=False) + "\n" for post in merged), encoding="utf-8")
    print(f"\nДобавлено {len(added)} дайджестов, всего в архиве {len(merged)}: {out}")
    if added:
        print(f"Период: {added[0]['date']} — {added[-1]['date']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
