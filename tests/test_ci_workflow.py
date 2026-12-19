"""CI на pull_request: линт и тесты до слияния, без секретов и публикации.

Раньше проверки запускались только внутри боевых daily_post.yml и nav.yml,
поэтому pull_request Copilot-агента проверялся руками. Этот тест держит
.yml от случайного удаления триггера или шага проверки.
"""

from __future__ import annotations

import unittest
from pathlib import Path

WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"
CI = WORKFLOWS / "ci.yml"


class CiWorkflowTest(unittest.TestCase):
    def setUp(self):
        self.ci = CI.read_text(encoding="utf-8")

    def test_runs_on_pull_request_and_push_to_main(self):
        self.assertIn("pull_request:", self.ci)
        self.assertIn("branches:", self.ci)
        self.assertIn("- main", self.ci)
        self.assertIn("workflow_dispatch:", self.ci)

    def test_runs_lint_and_tests(self):
        self.assertIn("python -m pyflakes main.py nav.py digest tools tests", self.ci)
        self.assertIn("python -m unittest discover -s tests -v", self.ci)
        self.assertIn("requirements-dev.txt", self.ci)

    def test_does_not_publish_or_use_secrets(self):
        # Только чтение кода: ни secrets.*, ни записи в state, ни main.py.
        self.assertNotIn("secrets.", self.ci)
        self.assertNotIn("python main.py", self.ci)
        self.assertNotIn("contents: write", self.ci)
        self.assertIn("contents: read", self.ci)

    def test_has_no_schedule(self):
        # Расписание — только у digest_clock.yml, иначе CI будил бы лишнее.
        self.assertNotIn("schedule:", self.ci)


if __name__ == "__main__":
    unittest.main()
