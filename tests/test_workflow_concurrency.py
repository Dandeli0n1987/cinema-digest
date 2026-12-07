import unittest
from pathlib import Path


WORKFLOW = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "daily_post.yml"


class WorkflowConcurrencyTest(unittest.TestCase):
    def test_external_dispatch_has_a_separate_concurrency_group(self):
        workflow = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("group: cinema-digest-${{ github.event_name }}", workflow)


if __name__ == "__main__":
    unittest.main()
