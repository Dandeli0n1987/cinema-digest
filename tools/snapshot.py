"""Снимки реальных каналов для регрессионных тестов отбора новостей.

Новый снимок (страницы каналов, RSS и канала дайджеста — как есть сейчас):
    python tools/snapshot.py
    python tools/snapshot.py --name 2026-11-12-dc-saga --rss https://www.intermedia.ru/rss.xml

Источники берутся из аргументов, иначе из CHANNEL_URLS / RSS_URLS / DIGEST_CHANNEL_URL
(.env тоже читается), иначе — значения по умолчанию из main.py.

После снимка откройте tests/regression/<имя>/expected.json: там выбор бота.
Если он неверный — поправьте список «selected» руками (например, вставьте
начало той новости, которая должна была попасть). Это и есть «эталон».

Снимок конкретного запуска в GitHub Actions (каждый запуск сохраняет то,
что бот видел, артефактом snapshot-<id> на 30 дней; нужен gh с входом):
    python tools/snapshot.py --from-run 43123712715
    python tools/snapshot.py --from-run 43123712715 --name 2026-11-12-weak-post
Затем поправьте expected.json: впишите правильный выбор и удалите "unverified".

Пересчитать ожидания всех снимков после намеренной правки формулы:
    python tools/snapshot.py --update
Скрипт покажет, где выбор изменился, — проверьте глазами перед коммитом.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))

import regression_case as rc  # noqa: E402

m = rc.m
from digest.config import _parse_channel_urls as parse_channel_urls, _parse_rss_urls as parse_rss_urls  # noqa: E402


def load_dotenv_if_any() -> None:
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    load_dotenv(ROOT / ".env")


def safe_name(url: str) -> str:
    name = re.sub(r"^https?://", "", url)
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("_")
    return name[:80] or "page"


def capture(args) -> Path:
    load_dotenv_if_any()
    channels = [m.normalize_channel_url(u) for u in args.channels] if args.channels \
        else list(parse_channel_urls())
    rss = list(args.rss) if args.rss else list(parse_rss_urls())
    digest_url = args.digest or os.getenv("DIGEST_CHANNEL_URL", "").strip() or m.DEFAULT_DIGEST_URL

    now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    name = args.name or now.astimezone(m.MSK).strftime("%Y-%m-%d")
    case_dir = rc.REGRESSION_DIR / name
    if case_dir.exists() and not args.force:
        sys.exit(f"Снимок {case_dir} уже есть. Другое имя: --name, перезаписать: --force")
    case_dir.mkdir(parents=True, exist_ok=True)

    pages: dict[str, dict] = {}
    for url in [*channels, *rss, digest_url]:
        if url in pages:
            continue
        try:
            response = m.SESSION.get(url, timeout=20)
            response.raise_for_status()
        except Exception as exc:  # noqa: BLE001
            print(f"  ! {url}: {m.describe_error(exc)} — в снимке не будет")
            continue
        suffix = ".xml" if url in rss else ".html"
        file_name = safe_name(url) + suffix
        (case_dir / file_name).write_bytes(response.content)
        pages[url] = {"file": file_name, "encoding": response.encoding}
        print(f"  + {url} → {file_name} ({len(response.content) // 1024} КБ)")

    meta = {
        "captured_at": now.isoformat(),
        "channels": channels,
        "rss": rss,
        "digest_url": digest_url,
        "news_max_age_hours": m.DEFAULT_NEWS_MAX_AGE_HOURS,
        "min_news_weight": m.DEFAULT_MIN_NEWS_WEIGHT,
        "pages": pages,
    }
    (case_dir / "meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    selected = rc.run_case(case_dir)
    write_expected(case_dir, selected, note=args.note)
    print(f"\nСнимок {case_dir.relative_to(ROOT)} готов. Бот выбрал:")
    for index, item in enumerate(selected, 1):
        print(f"  {index}. {item[:140]}")
    print("\nПроверьте выбор и при необходимости поправьте expected.json руками.")
    return case_dir


def write_expected(case_dir: Path, selected: list[str], note: str = "") -> None:
    path = case_dir / "expected.json"
    old = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    data = {
        "note": note or old.get("note", ""),
        "selected": [str(item) for item in selected],
    }
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def from_run(run_id: str, name: str | None, force: bool) -> int:
    """Скачивает артефакт snapshot-<run_id> из GitHub Actions в tests/regression/."""
    gh = shutil.which("gh")
    if not gh:
        sys.exit("Нужен GitHub CLI (gh) с выполненным входом: gh auth login")
    tmp = ROOT / "tests" / "regression" / f".download-{run_id}"
    shutil.rmtree(tmp, ignore_errors=True)
    result = subprocess.run(
        [gh, "run", "download", str(run_id), "-n", f"snapshot-{run_id}", "-D", str(tmp)],
        cwd=ROOT, capture_output=True, text=True,
    )
    if result.returncode != 0:
        shutil.rmtree(tmp, ignore_errors=True)
        sys.exit(f"Не удалось скачать снимок запуска {run_id}: {result.stderr.strip()}")
    meta = json.loads((tmp / "meta.json").read_text(encoding="utf-8"))
    day = dt.datetime.fromisoformat(meta["captured_at"]).astimezone(m.MSK).strftime("%Y-%m-%d")
    case_dir = rc.REGRESSION_DIR / (name or f"{day}-run{run_id}")
    if case_dir.exists():
        if not force:
            shutil.rmtree(tmp, ignore_errors=True)
            sys.exit(f"Снимок {case_dir} уже есть. Другое имя: --name, перезаписать: --force")
        shutil.rmtree(case_dir)
    tmp.rename(case_dir)
    expected = rc.load_expected(case_dir)
    actual = rc.run_case(case_dir)
    missing, extra = rc.check_expected(actual, expected)
    print(f"Снимок {case_dir.relative_to(ROOT)} готов. В тот день бот выбрал:")
    for index, item in enumerate(expected["selected"], 1):
        print(f"  {index}. {str(item)[:140]}")
    if missing or extra:
        print("\nТекущая формула выбрала бы иначе:")
        for item in actual:
            print(f"  · {item[:140]}")
    print("\nВпишите правильный выбор в expected.json и удалите строку \"unverified\".")
    return 0


def update_all() -> int:
    changed = 0
    for case_dir in rc.case_dirs():
        full = rc.load_expected(case_dir)
        if "selected" not in full:
            print(f"= {case_dir.name}: частичный эталон (required/forbidden) — не пересчитываю")
            continue
        expected = full["selected"]
        actual = rc.run_case(case_dir)
        missing, extra = rc.compare(actual, expected)
        if not missing and not extra:
            print(f"= {case_dir.name}: совпадает с эталоном")
            continue
        changed += 1
        print(f"~ {case_dir.name}: выбор изменился")
        print("  было:\n    " + "\n    ".join(
            (" | ".join(item) if isinstance(item, list) else item)[:140] for item in expected
        ))
        print("  стало:\n    " + "\n    ".join(item[:140] for item in actual))
        write_expected(case_dir, actual)
    print(f"\nИзменено снимков: {changed}. Проверьте глазами перед коммитом.")
    return 0


def main() -> int:
    import logging

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--name", help="имя папки снимка (по умолчанию — сегодняшняя дата)")
    parser.add_argument("--channels", nargs="*", help="каналы t.me/s/... или @имя")
    parser.add_argument("--rss", nargs="*", help="RSS-ленты")
    parser.add_argument("--digest", help="канал дайджеста (для повторов прошлого кинодня)")
    parser.add_argument("--note", default="", help="заметка: чем интересен этот снимок")
    parser.add_argument("--force", action="store_true", help="перезаписать снимок с тем же именем")
    parser.add_argument("--update", action="store_true", help="пересчитать expected.json всех снимков")
    parser.add_argument("--from-run", metavar="RUN_ID", help="взять снимок запуска GitHub Actions")
    parser.add_argument("-v", "--verbose", action="store_true", help="показать лог отбора")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO if args.verbose else logging.WARNING,
        format="%(levelname)s %(message)s",
    )
    if args.from_run:
        return from_run(args.from_run, args.name, args.force)
    if args.update:
        return update_all()
    capture(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
