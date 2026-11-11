"""Регрессия отбора новостей на реальных снимках каналов.

Каждый снимок в tests/regression/ проверяет, что на тех же страницах
бот выбирает те же новости, что одобрил человек в expected.json.
Если формулу поменяли намеренно — пересчитайте ожидания:
    python tools/snapshot.py --update
и проверьте глазами, что новый выбор действительно лучше.
"""

import logging
import unittest

from regression_case import case_dirs, load_expected, news_key, run_case


class RegressionTest(unittest.TestCase):
    def test_snapshots(self):
        cases = case_dirs()
        if not cases:
            self.skipTest("снимков ещё нет: python tools/snapshot.py")
        logging.disable(logging.CRITICAL)
        try:
            for case_dir in cases:
                with self.subTest(snapshot=case_dir.name):
                    expected = load_expected(case_dir)["selected"]
                    actual = run_case(case_dir)
                    self.assertEqual(
                        [news_key(item) for item in actual],
                        [news_key(item) for item in expected],
                        f"\nСнимок {case_dir.name}: выбор новостей изменился.\n"
                        f"Было:\n  " + "\n  ".join(expected) +
                        "\nСтало:\n  " + "\n  ".join(actual) +
                        "\nЕсли так и задумано: python tools/snapshot.py --update",
                    )
        finally:
            logging.disable(logging.NOTSET)


if __name__ == "__main__":
    unittest.main()
