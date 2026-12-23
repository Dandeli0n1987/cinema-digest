"""Расписание дайджеста: часы в репозитории, а не внешний cron (12.12).

Расклад по времени:

- `digest_clock.yml` — единственное расписание. GitHub schedule опаздывает на
  7–17 часов, поэтому запуск приходит заранее, ждёт 09:45 МСК и только тогда
  зовёт `daily_post.yml` через `workflow_call`. Одна очередь (`digest-clock`):
  пересекающиеся запуски не должны публиковать два поста.
- `daily_post.yml` — публикатор: ручной `workflow_dispatch` и `workflow_call`
  из часов. Своего `schedule` у него больше нет: иначе опоздавший запуск
  публиковал бы дайджест в три часа ночи, и утренние часы видели бы
  «уже опубликовано».
- Внешний cron в 09:53 с force=true не должен запускать публикацию.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"
CLOCK = WORKFLOWS / "digest_clock.yml"
DIGEST = WORKFLOWS / "daily_post.yml"


def text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


class ClockTest(unittest.TestCase):
    def setUp(self):
        self.clock = text(CLOCK)

    def test_clock_is_the_only_schedule(self):
        self.assertIn("schedule:", self.clock)
        self.assertNotIn("schedule:", text(DIGEST))

    def test_clock_calls_the_digest_workflow(self):
        self.assertIn("uses: ./.github/workflows/daily_post.yml", self.clock)
        self.assertIn("secrets: inherit", self.clock)

    def test_clock_has_one_queue(self):
        self.assertIn("group: digest-clock", self.clock)
        self.assertIn("cancel-in-progress: false", self.clock)

    def test_clock_waits_for_the_window_and_can_relay(self):
        self.assertIn("tools/digest_clock.py", self.clock)
        self.assertIn("--max-wait", self.clock)
        self.assertIn("--relay-workflow digest_clock.yml", self.clock)
        self.assertIn("actions: write", self.clock)

    def test_clock_target_is_the_morning_window(self):
        self.assertIn("'09:45'", self.clock)

    def test_clock_fits_the_job_timeout(self):
        timeout = int(re.search(r"timeout-minutes:\s*(\d+)", self.clock).group(1))
        self.assertLess(timeout, 360)
        self.assertGreaterEqual(timeout, 320 + 15)


class DigestTriggersTest(unittest.TestCase):
    def setUp(self):
        self.digest = text(DIGEST)

    def test_digest_is_callable(self):
        self.assertIn("workflow_call:", self.digest)
        self.assertIn("workflow_dispatch:", self.digest)

    def test_legacy_forced_dispatch_skips_live_job_and_all_publishers_share_queue(self):
        self.assertIn("if: ${{ !inputs.force || inputs.dry_run }}", self.digest)
        self.assertIn("group: cinema-digest-publish", self.digest)
        self.assertIn("cancel-in-progress: false", self.digest)

    def test_never_publish_with_stale_cache_or_save_after_failed_restore(self):
        self.assertNotIn("uses: actions/cache", self.digest)
        for workflow in (self.digest, text(WORKFLOWS / "nav.yml")):
            self.assertIn("steps.restore.outputs.ready == 'true'", workflow)
            self.assertNotIn("--orphan state", workflow)
        self.assertLess(self.digest.index("Сохранение состояния"), self.digest.index("Снимок источников"))

    def test_digest_reads_inputs_not_event_inputs(self):
        # workflow_call не заполняет github.event.inputs
        self.assertIn("${{ inputs.force || 'false' }}", self.digest)
        self.assertNotIn("github.event.inputs", self.digest)


if __name__ == "__main__":
    unittest.main()
