#!/usr/bin/env python3
"""Ежедневный кино-дайджест для Telegram — точка входа CLI.

Запуск:
    python main.py            # обычный запуск
    python main.py --dry-run  # собрать и показать текст, ничего не публикуя
    python main.py --dry-run --force    # проверить уже отправленный выпуск
    python main.py --weekly   # рубрика «Главное за неделю» из архива постов
    python main.py --explain  # dry-run + JSON-отчёт о каждом кандидате отбора

Сценарий дня и недели — в `digest/pipeline.py`, правила отбора — в
`digest/policy/`. Обязательные переменные окружения:
TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID, GEMINI_API_KEY, TMDB_API_KEY; список
необязательных — в README.md и docstring `digest.config`.
"""

from __future__ import annotations

import argparse
import importlib
import logging
import os

# Совместимость: всё публичное из пакета доступно как main.<имя> (так им
# пользуются тесты и tools/snapshot.py). __getattr__ модуля (PEP 562) ищет имя
# в пакете только при обращении; порядок как у прежних импортов: при совпадении
# имён побеждает модуль, стоящий в списке позже.
_COMPAT_MODULES = (
    "constants", "config", "http", "text", "filters", "policy", "ranking", "links",
    "clusters", "news", "people", "premieres", "collage", "photo", "compose", "state",
    "publish", "archive", "channel", "weekly", "health", "recorder", "explain", "pipeline",
)


def __getattr__(name: str):
    if not name.startswith("_"):
        for module_name in reversed(_COMPAT_MODULES):
            module = importlib.import_module(f"digest.{module_name}")
            if name in vars(module):
                return vars(module)[name]
    raise AttributeError(f"module 'main' has no attribute {name!r}")


from digest.config import load_config  # noqa: E402
from digest.constants import get_msk_now  # noqa: E402
from digest.pipeline import run_daily, run_weekly  # noqa: E402


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Ежедневный кино-дайджест")
    parser.add_argument("--dry-run", action="store_true", help="не публиковать")
    parser.add_argument(
        "--force", action="store_true", help="в dry-run собрать даже уже отправленный выпуск"
    )
    parser.add_argument(
        "--weekly", action="store_true", help="«Главное за неделю» вместо дневного дайджеста"
    )
    parser.add_argument(
        "--explain",
        action="store_true",
        help="записать explain-<дата>.json о каждом кандидате и выйти без публикации (включает --dry-run)",
    )
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )

    cfg = load_config(force=args.force, dry_run=args.dry_run or args.explain)
    now = get_msk_now()
    if args.weekly or os.getenv("WEEKLY", "").strip().lower() in {"1", "true", "yes", "on"}:
        return run_weekly(cfg, now.date())
    return run_daily(cfg, now, explain=args.explain)


if __name__ == "__main__":
    raise SystemExit(main())
