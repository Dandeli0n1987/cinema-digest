"""Часы дневного дайджеста: ждут окно публикации.

GitHub запускает `schedule` с опозданием на часы (наблюдали 12–17 ч), а внешний
cron-job.org после 04.12.2026 перестал присылать `workflow_dispatch`. Поэтому
окно держим сами: запуск приходит когда придёт, ждёт 09:45 МСК и только тогда
зовёт `daily_post.yml`.

Предел одного job — 6 часов. Если до окна больше `--max-wait` (по умолчанию
5 ч 20 мин), часы передают ход следующему запуску себя же (`relay`) и
выходят: у нового запуска свой шестичасовой бюджет.

Код не ходит в сеть, пока не нужно отправить relay, — логику ожидания
проверяют тесты `tests/test_digest_clock.py`.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import time
import urllib.error
import urllib.request

MSK = dt.timezone(dt.timedelta(hours=3))
DEFAULT_TARGET = "09:45"
DEFAULT_MAX_WAIT = 5 * 60 * 60 + 20 * 60  # 5 ч 20 мин при пределе job в 6 ч
SLEEP_CHUNK = 300  # секунд между строками в логе


def parse_target(text: str) -> dt.time:
    """«09:45» → время публикации. Ошибка в формате — понятная, не стектрейс."""
    try:
        hours, minutes = text.strip().split(":")
        return dt.time(int(hours), int(minutes))
    except ValueError as exc:
        raise SystemExit("Время публикации ожидается как ЧЧ:ММ, получено %r" % text) from exc


def plan(now: dt.datetime, target: dt.time, max_wait: int) -> tuple[int, str]:
    """Сколько ждать и что делать: wait / relay / publish.

    - `publish` — окно уже прошло (или наступило): публикуем сразу, опоздание
      лучше пропуска; защита от дубля остаётся в state.json;
    - `relay` — до окна больше одного job: ждём `max_wait` и передаём ход
      следующему запуску этих же часов;
    - `wait` — ждём до окна и публикуем в этом запуске.
    """
    target_dt = dt.datetime.combine(now.date(), target, MSK)
    if now >= target_dt:
        return 0, "publish"
    remaining = int((target_dt - now).total_seconds())
    if remaining > max_wait:
        return max_wait, "relay"
    return remaining, "wait"


def _sleep(seconds: int) -> None:
    left = seconds
    while left > 0:
        step = min(SLEEP_CHUNK, left)
        time.sleep(step)
        left -= step
        print("часы: осталось ждать %s мин" % (left // 60), flush=True)


def _write_output(path: str | None, values: dict[str, str]) -> None:
    if not path:
        print("часы: GITHUB_OUTPUT не задан, выводы не записаны", flush=True)
        return
    with open(path, "a", encoding="utf-8") as handle:
        for key, value in values.items():
            handle.write("%s=%s\n" % (key, value))


def dispatch(repo: str, workflow: str, ref: str, token: str, inputs: dict) -> int:
    """Запустить workflow через REST: relay использует GITHUB_TOKEN.

    `workflow_dispatch` (в отличие от остальных событий) запускает run и от
    GITHUB_TOKEN — потому отдельный PAT для часов не нужен.
    """
    body = json.dumps({"ref": ref, "inputs": inputs}).encode("utf-8")
    request = urllib.request.Request(
        "https://api.github.com/repos/%s/actions/workflows/%s/dispatches" % (repo, workflow),
        data=body,
        method="POST",
        headers={
            "Authorization": "Bearer %s" % token,
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "Content-Type": "application/json",
        },
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.status


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", default=DEFAULT_TARGET, help="время публикации МСК (ЧЧ:ММ)")
    parser.add_argument("--max-wait", type=int, default=DEFAULT_MAX_WAIT, help="sec, ждём за один job")
    parser.add_argument("--relay-workflow", default="", help="workflow для передачи хода")
    parser.add_argument("--dry-plan", action="store_true", help="только показать план")
    parser.add_argument("--now", default="", help="отладка: подставить «сейчас» (ISO, МСК)")
    args = parser.parse_args(argv)

    target = parse_target(args.target)
    if args.now:
        now = dt.datetime.fromisoformat(args.now).replace(tzinfo=MSK)
    else:
        now = dt.datetime.now(MSK)
    wait, mode = plan(now, target, args.max_wait)
    print(
        "часы: сейчас %s МСК, цель %s, режим %s, ждать %s с"
        % (now.strftime("%Y-%m-%d %H:%M:%S"), target.strftime("%H:%M"), mode, wait),
        flush=True,
    )
    if args.dry_plan:
        return 0

    _sleep(wait)

    relay = mode == "relay"
    _write_output(os.environ.get("GITHUB_OUTPUT"), {"relay": "true" if relay else "false"})
    if not relay:
        print("часы: окно публикации наступило, запускаем дайджест", flush=True)
        return 0

    repo = os.environ.get("GITHUB_REPOSITORY", "")
    ref = os.environ.get("GITHUB_REF_NAME", "main")
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN", "")
    workflow = args.relay_workflow or "digest_clock.yml"
    if not repo or not token:
        print(
            "часы: нет GITHUB_REPOSITORY/GH_TOKEN — relay не отправлен, публикую сейчас",
            file=sys.stderr,
        )
        _write_output(os.environ.get("GITHUB_OUTPUT"), {"relay": "false"})
        return 0
    try:
        status = dispatch(repo, workflow, ref, token, {"target": target.strftime("%H:%M")})
    except Exception as exc:  # noqa: BLE001 — упавший relay не должен съесть выпуск
        print(
            "часы: relay не отправлен (%s) — публикую сейчас, лучше рано, чем никак" % exc,
            file=sys.stderr,
        )
        _write_output(os.environ.get("GITHUB_OUTPUT"), {"relay": "false"})
        return 0
    print("часы: передал ход %s (%s, HTTP %s)" % (workflow, ref, status), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
