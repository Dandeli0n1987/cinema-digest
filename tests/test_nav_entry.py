"""Точка входа nav.py: имя канала и защита от случайной публикации."""

import os
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import nav  # noqa: E402


class ChannelNameTests(unittest.TestCase):
    def test_accepts_common_spellings(self):
        for raw in ("@vestnikkino", "vestnikkino", "https://t.me/vestnikkino", "t.me/s/vestnikkino/", "@vestnikkino "):
            self.assertEqual(nav.channel_name(raw), "vestnikkino", raw)

    def test_rejects_junk(self):
        for raw in ("", "@", "a b", "-1001234567890"):
            with self.assertRaises(SystemExit, msg=raw):
                nav.channel_name(raw)


class PublishGuardTests(unittest.TestCase):
    def test_no_channel_variable_means_no_publishing(self):
        env = {"NAV_CHANNEL": "", "DRY_RUN": "", "TELEGRAM_BOT_TOKEN": "x"}
        with mock.patch.dict(os.environ, env), mock.patch.object(nav, "run_navigation") as run:
            with self.assertRaises(SystemExit) as caught:
                nav.main([])
        self.assertIn("NAV_CHANNEL не задан", str(caught.exception))
        run.assert_not_called()

    def test_dry_run_works_without_channel_variable(self):
        env = {"NAV_CHANNEL": "", "TELEGRAM_BOT_TOKEN": ""}
        result = mock.Mock(errors=0)
        with mock.patch.dict(os.environ, env), mock.patch.object(nav, "run_navigation", return_value=result) as run:
            self.assertEqual(nav.main(["--dry-run"]), 0)
        self.assertEqual(run.call_args.args[0].channel, "vestnikkino")
        self.assertTrue(run.call_args.args[0].dry_run)

    def test_errors_give_nonzero_exit(self):
        env = {"NAV_CHANNEL": "@vestnikkino"}
        with mock.patch.dict(os.environ, env), mock.patch.object(nav, "run_navigation", return_value=mock.Mock(errors=2)):
            self.assertEqual(nav.main([]), 1)


if __name__ == "__main__":
    unittest.main()
