"""Сохраняет страницы t.me/s/<канал> подряд как фикстуры для тестов навигации.

Страницы канала весят по 100 КБ из-за картинок и разметки пузыря. Для разбора
нужны только номер поста, время, текст, просмотры, признаки альбома и
«формат не поддерживается», поэтому лишнее вырезается. Результат разбора до и
после сжатия сверяется: если он разошёлся, фикстура не записывается.

    python tools/save_nav_fixtures.py --out tests/fixtures/nav/pages
    python tools/save_nav_fixtures.py --from-dir snapshot/nav_pages --out tests/fixtures/nav/pages
"""

from __future__ import annotations

import argparse
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from digest.channel import PREV_RE, parse_any_page, plain_lines  # noqa: E402
from digest.http import SESSION  # noqa: E402

WRAP = "tgme_widget_message_wrap"


def shrink_block(block: str) -> str:
    """Оставляет в блоке поста то, что читает разбор, и выбрасывает остальное."""
    block = re.sub(r"<svg.*?</svg>", "", block, flags=re.DOTALL)
    block = re.sub(r'<div class="tgme_widget_message_user">.*?</div>', "", block, flags=re.DOTALL)
    block = re.sub(r'<div class="tgme_widget_message_reactions.*?</div>', "", block, flags=re.DOTALL)
    block = re.sub(r'\s(?:style|data-view)="[^"]*"', "", block)
    block = re.sub(r'<img [^>]*>', "", block)
    return re.sub(r"\n\s*\n+", "\n", block)


def shrink_page(page_html: str) -> str:
    blocks = page_html.split(WRAP)[1:]
    prev = PREV_RE.search(page_html)
    head = f'<link rel="prev" href="/s/vestnikkino?before={prev.group(1)}">\n' if prev else ""
    return head + "".join(WRAP + shrink_block(block) for block in blocks)


def _essence(posts: list[dict]) -> list[dict]:
    """Посты без атрибутов разметки: у текста сравниваются только строки."""
    return [{**post, "text_html": plain_lines(post["text_html"] or "")} for post in posts]


def same_parse(before: str, after: str) -> bool:
    first, first_prev = parse_any_page(before)
    second, second_prev = parse_any_page(after)
    return _essence(first) == _essence(second) and first_prev == second_prev


def pages_from_network(channel: str, pause: float):
    url = f"https://t.me/s/{channel}"
    while url:
        response = SESSION.get(url, timeout=30)
        response.raise_for_status()
        yield response.text
        prev = PREV_RE.search(response.text)
        url = f"https://t.me/s/{channel}?before={prev.group(1)}" if prev else None
        time.sleep(pause)


def pages_from_dir(folder: Path):
    for path in sorted(folder.glob("page_*.html")):
        yield path.read_text(encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--channel", default="vestnikkino")
    parser.add_argument("--out", required=True, help="папка для сжатых страниц")
    parser.add_argument("--from-dir", help="взять уже скачанные страницы page_NN.html")
    parser.add_argument("--pause", type=float, default=1.0)
    args = parser.parse_args()

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    source = pages_from_dir(Path(args.from_dir)) if args.from_dir else pages_from_network(args.channel, args.pause)
    total = 0
    for number, page_html in enumerate(source, start=1):
        small = shrink_page(page_html)
        if not same_parse(page_html, small):
            print(f"Страница {number}: после сжатия разбор разошёлся, фикстура не записана")
            return 1
        (out / f"page_{number:02d}.html").write_text(small, encoding="utf-8")
        total += len(small)
        print(f"Страница {number}: {len(page_html)} → {len(small)} байт")
    print(f"Итого {total} байт")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
