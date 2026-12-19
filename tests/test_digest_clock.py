"""Часы дайджеста: ожидание окна публикации и передача хода (12.12).

Внешний cron (cron-job.org) перестал присылать workflow_dispatch 04.12, а
GitHub schedule опаздывает на 7–17 часов. Окно держат часы
`tools/digest_clock.py`: ждут 09:45 МСК и зовут дайджест; если до окна
больше одного job'а (6 ч), передают ход следующему запуску.

Тесты проверяют только планирование — ни сети, ни сна здесь нет.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import io
import sys
import unittest
import unittest.mock
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import digest_clock  # noqa: E402

MSK = digest_clock.MSK
MAX_WAIT = digest_clock.DEFAULT_MAX_WAIT


def at(text: str) -> dt.datetime:
    return dt.datetime.fromisoformat(text).replace(tzinfo=MSK)


class PlanTest(unittest.TestCase):
    def test_early_run_waits_until_the_window(self):
        wait, mode = digest_clock.plan(at("2026-12-12T07:00:00"), dt.time(9, 45), MAX_WAIT)
        self.assertEqual(mode, "wait")
        self.assertEqual(wait, 2 * 3600 + 45 * 60)

    def test_minute_before_window_waits_a_minute(self):
        wait, mode = digest_clock.plan(at("2026-12-12T09:44:00"), dt.time(9, 45), MAX_WAIT)
        self.assertEqual((wait, mode), (60, "wait"))

    def test_too_long_wait_relays_to_the_next_run(self):
        wait, mode = digest_clock.plan(at("2026-12-12T03:16:00"), dt.time(9, 45), MAX_WAIT)
        self.assertEqual(mode, "relay")
        self.assertEqual(wait, MAX_WAIT)

    def test_after_window_publishes_immediately(self):
        for moment in ("2026-12-12T09:45:00", "2026-12-12T10:00:00", "2026-12-12T23:30:00"):
            with self.subTest(moment=moment):
                wait, mode = digest_clock.plan(at(moment), dt.time(9, 45), MAX_WAIT)
                self.assertEqual((wait, mode), (0, "publish"))

    def test_just_after_midnight_relays(self):
        wait, mode = digest_clock.plan(at("2026-12-12T00:05:00"), dt.time(9, 45), MAX_WAIT)
        self.assertEqual(mode, "relay")
        self.assertEqual(wait, MAX_WAIT)

    def test_max_wait_fits_the_six_hour_job_limit(self):
        self.assertLess(MAX_WAIT, 6 * 3600)
        self.assertGreater(MAX_WAIT, 5 * 3600)


class TargetTest(unittest.TestCase):
    def test_target_is_parsed(self):
        self.assertEqual(digest_clock.parse_target("09:45"), dt.time(9, 45))
        self.assertEqual(digest_clock.parse_target(" 8:05 "), dt.time(8, 5))

    def test_broken_target_is_a_clear_error(self):
        with self.assertRaises(SystemExit):
            digest_clock.parse_target("утром")


class DryPlanTest(unittest.TestCase):
    def test_dry_plan_prints_mode_and_does_not_sleep(self):
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = digest_clock.main(
                ["--dry-plan", "--now", "2026-12-12T03:16:00", "--target", "09:45"]
            )
        self.assertEqual(code, 0)
        self.assertIn("режим relay", buffer.getvalue())

    def test_dry_plan_after_window(self):
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = digest_clock.main(
                ["--dry-plan", "--now", "2026-12-12T12:00:00", "--target", "09:45"]
            )
        self.assertEqual(code, 0)
        self.assertIn("режим publish", buffer.getvalue())


class RelayTest(unittest.TestCase):
    """Передача хода: без ожидания (max-wait 0) и без сети — dispatch подменён."""

    def run_relay(self, dispatch):
        buffer = io.StringIO()
        # GITHUB_REF_NAME в Actions задан (на ветке — её имя), а relay по
        # умолчанию передаёт ход ветке main. Явно фиксируем окружение, иначе
        # тест падает в dry-run на рабочей ветке и в pull_request.
        env = {
            "GITHUB_REPOSITORY": "owner/repo",
            "GH_TOKEN": "token",
            "GITHUB_OUTPUT": "",
            "GITHUB_REF_NAME": "main",
        }
        with contextlib.redirect_stdout(buffer), contextlib.redirect_stderr(buffer):
            with unittest.mock.patch.dict("os.environ", env, clear=False):
                with unittest.mock.patch.object(digest_clock, "dispatch", dispatch):
                    code = digest_clock.main(
                        [
                            "--now", "2026-12-12T03:00:00",
                            "--target", "09:45",
                            "--max-wait", "0",
                            "--relay-workflow", "digest_clock.yml",
                        ]
                    )
        return code, buffer.getvalue()

    def test_relay_dispatches_the_next_run(self):
        calls = []

        def fake_dispatch(repo, workflow, ref, token, inputs):
            calls.append((repo, workflow, ref, inputs))
            return 204

        code, output = self.run_relay(fake_dispatch)
        self.assertEqual(code, 0)
        self.assertEqual(calls, [("owner/repo", "digest_clock.yml", "main", {"target": "09:45"})])
        self.assertIn("передал ход", output)

    def test_broken_relay_publishes_now_instead_of_losing_the_day(self):
        def broken(*args, **kwargs):
            raise OSError("нет сети")

        code, output = self.run_relay(broken)
        self.assertEqual(code, 0)
        self.assertIn("публикую сейчас", output)


if __name__ == "__main__":
    unittest.main()
