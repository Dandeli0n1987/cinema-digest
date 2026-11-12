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
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import main as m  # noqa: E402
from digest import archive  # noqa: E402
# Разбор постов канала живёт в digest/channel.py (им пользуется и бот);
# block_after и plain_lines оставлены здесь для обратной совместимости.
from digest.channel import PREV_RE, block_after, parse_post, plain_lines  # noqa: E402

__all__ = ["block_after", "collect", "main", "parse_post", "plain_lines"]


def collect(channel_url: str, pages: int) -> list[dict]:
    found: dict[int, dict] = {}
    url = channel_url
    for page in range(pages):
        response = m.SESSION.get(url, timeout=20)
        response.raise_for_status()
        blocks = response.text.split("tgme_widget_message_wrap")[1:]
        for block in blocks:
            post = parse_post(block)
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
