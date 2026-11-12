"""Регрессия отбора новостей на реальных снимках каналов.

Каждый снимок в tests/regression/ проверяет, что на тех же страницах
бот выбирает те новости, что одобрил человек в expected.json
(порядок не важен, пункт может перечислять допустимые пересказы).
Если формулу поменяли намеренно — пересчитайте ожидания:
    python tools/snapshot.py --update
и проверьте глазами, что новый выбор действительно лучше.
"""

import logging
import unittest

from regression_case import case_dirs, check_expected, load_expected, run_case


class RegressionTest(unittest.TestCase):
    def test_snapshots(self):
        cases = case_dirs()
        if not cases:
            self.skipTest("снимков ещё нет: python tools/snapshot.py")
        logging.disable(logging.CRITICAL)
        try:
            for case_dir in cases:
                with self.subTest(snapshot=case_dir.name):
                    expected = load_expected(case_dir)
                    actual = run_case(case_dir)
                    missing, extra = check_expected(actual, expected)
                    # known_failure: эталон записан, а формула его пока не даёт.
                    # Такой снимок не блокирует публикацию (тесты идут в CI перед
                    # постом), но виден в выводе как пропущенный с причиной.
                    if expected.get("known_failure"):
                        if missing or extra:
                            self.skipTest(
                                f"{case_dir.name}: известная ошибка отбора — "
                                f"не выбрано {len(missing)}, лишнее {len(extra)}"
                            )
                        self.skipTest(
                            f"{case_dir.name}: эталон уже совпадает — "
                            "уберите known_failure из expected.json"
                        )
                    if missing or extra:
                        self.fail(
                            f"\nСнимок {case_dir.name}: выбор отличается от эталона."
                            + (f"\nЗаметка: {expected['note']}" if expected.get("note") else "")
                            + "\nНе выбрано, а должно:\n  " + ("\n  ".join(missing) or "—")
                            + "\nВыбрано лишнее или запрещённое:\n  " + ("\n  ".join(x[:140] for x in extra) or "—")
                        )
        finally:
            logging.disable(logging.NOTSET)


if __name__ == "__main__":
    unittest.main()
