#!/usr/bin/env python3
"""Офлайн-разбор новости: фильтры, тема и цепочка правил. Без сети и ключей.

Примеры:
    py -3 tools/explain.py "Вышел трейлер «Дюны 3» Дени Вильнёва."
    py -3 tools/explain.py --weekly "Критики оценили фильм на 87% на Rotten Tomatoes."
    py -3 tools/explain.py --json "Российский сериал отменён после скандала."
    Get-Content news.txt | py -3 tools/explain.py --json

Строки без аргументов читаются из stdin (по одной новости в строке).
Правила — `digest.policy`; тот же след пишется в `explain-<дата>.json`
при `py -3 main.py --explain` (dry-run с полным прогоном источников).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from digest.explain import explain_text  # noqa: E402


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Показать, какие правила темы и фильтров сработали на тексте новости"
    )
    parser.add_argument("texts", nargs="*", help="текст новости; без аргументов — строки из stdin")
    parser.add_argument("--weekly", action="store_true", help="оценить как «Главное за неделю»")
    parser.add_argument("--json", action="store_true", help="вывести машинный JSON")
    args = parser.parse_args(argv)

    texts = list(args.texts)
    if not texts:
        texts = [line.strip() for line in sys.stdin if line.strip()]
    if not texts:
        parser.error("нужен текст новости аргументом или строками в stdin")

    records = [explain_text(text, weekly=args.weekly) for text in texts]
    if args.json:
        payload = records if len(records) > 1 else records[0]
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    for record in records:
        filt = record["filter"]
        theme = record["theme"]
        print(f"Текст: {record['text']}")
        if filt["passed"]:
            print("Фильтр: проходит")
        else:
            print(
                f"Фильтр: отсеян [{filt['rule']}] {filt['reason']} "
                f"(группа «{filt['group']}»)"
            )
        period = "неделя" if args.weekly else "день"
        print(f"Тема ({period}): {theme['theme']}")
        for hit in theme["hits"]:
            if hit["before"] is None:
                print(f"  {hit['rule']}: {hit['effect']} — {hit['note']}")
            else:
                print(
                    f"  {hit['rule']}: {hit['before']} → {hit['after']} "
                    f"({hit['effect']}) — {hit['note']}"
                )
        print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
