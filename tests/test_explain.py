"""Режим объяснений: цепочка правил темы, фильтров и причина отказа отбора.

Проверяем машинный след (`digest.explain`), отчёт `select_top_clusters(explain=...)`
и офлайн-инструмент `tools/explain.py`, которому не нужны сеть и ключи.
"""

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from digest import explain, policy, ranking  # noqa: E402
from digest.policy.selection import SelectionState  # noqa: E402


def make_cluster(text: str, score: float, *, channel: str = "a", sources=None,
                 theme_rules=()) -> dict:
    cluster = {
        "text": text,
        "score": score,
        "channel": channel,
        "sources": list(sources) if sources is not None else [channel],
        "posts": [{"text": text, "channel": channel}],
        "age_hours": 1.0,
    }
    verdict = policy.rate_story(text, sources=cluster["sources"], posts=cluster["posts"])
    cluster["theme"] = verdict.theme
    cluster["theme_rules"] = list(theme_rules) or list(verdict.rules)
    return cluster


class ThemeRecordTest(unittest.TestCase):
    def test_chain_of_rules(self):
        record = explain.theme_record("Российский сериал отменён после скандала.")
        self.assertEqual(record["theme"], policy.NEUTRAL_THEME)
        self.assertEqual(record["rules"], ["theme.major", "cap.russian"])
        first, second = record["hits"]
        self.assertIsNone(first["before"])
        self.assertEqual((first["after"], second["before"], second["after"]), (1.6, 1.6, 1.0))
        self.assertIn("российск", second["note"])

    def test_weekly_theme_uses_weekly_rule(self):
        text = "Критики оценили фильм на 87% на Rotten Tomatoes."
        daily = explain.theme_record(text)
        weekly = explain.theme_record(text, weekly=True)
        self.assertEqual(daily["theme"], policy.TRAILER_THEME)
        self.assertEqual(weekly["theme"], policy.WEEKLY_CRITICS_THEME)
        self.assertEqual(weekly["rules"][-1], "weekly.critics")

    def test_filter_record(self):
        passed = explain.filter_record("Вышел первый трейлер «Дюны 3» Дени Вильнёва.")
        self.assertEqual(passed, {"passed": True, "rule": "", "reason": "", "group": ""})
        blocked = explain.filter_record("POV: смотришь «Мстителей» и видишь, как выходит Паттинсон.")
        self.assertFalse(blocked["passed"])
        self.assertEqual(blocked["rule"], "filter.meme")
        self.assertEqual(blocked["group"], "стоп-слово")

    def test_explain_text_combines_filter_and_theme(self):
        record = explain.explain_text("Вышел трейлер «Дюны 3» Дени Вильнёва.")
        self.assertTrue(record["filter"]["passed"])
        self.assertEqual(record["theme"]["theme"], policy.TRAILER_DIRECTOR_THEME)
        self.assertEqual(record["theme"]["rules"], ["theme.trailer.director"])


class SelectionExplainTest(unittest.TestCase):
    def test_limit_full_marks_unprocessed(self):
        clusters = [
            make_cluster("Netflix отменил сериал «Ястреб» после первого сезона.", 2.0),
            make_cluster("Netflix отменил сериал «Другой» после первого сезона.", 1.5, channel="b"),
            make_cluster("Netflix отменил сериал «Третий» после первого сезона.", 1.2, channel="c"),
        ]
        trace: list[dict] = []
        picked = ranking.select_top_clusters(clusters, 2, min_weight=0.0, explain=trace)
        self.assertEqual(len(picked), 2)
        self.assertEqual(len(trace), 3)
        self.assertTrue(trace[0]["selected"] and trace[1]["selected"])
        third = trace[2]
        self.assertFalse(third["selected"])
        self.assertEqual(third["rule"], "select.limit_full")
        self.assertIn("лимит подборки 2", third["reason"])
        self.assertEqual(third["theme_rules"], ["theme.major"])

    def test_franchise_rejection_is_named(self):
        clusters = [
            make_cluster("Marvel анонсировала новых «Мстителей».", 2.0),
            make_cluster("Студия Marvel уволила режиссёра «Мстителей».", 1.0, channel="b"),
        ]
        trace: list[dict] = []
        picked = ranking.select_top_clusters(clusters, 5, min_weight=0.0, explain=trace)
        self.assertEqual(len(picked), 1)
        rejected = next(item for item in trace if not item["selected"])
        self.assertEqual(rejected["rule"], "select.franchise_duplicate")
        self.assertIn("Marvel", rejected["reason"])
        # Тема с потолком: мажор 1.6 остаётся, а тема-потолок не потерялась.
        self.assertEqual(rejected["theme"], policy.MAJOR_THEME)

    def test_below_threshold_rejection_is_named(self):
        cluster = make_cluster("Кристофер Нолан снимет новый фильм для Universal.", 0.8)
        trace: list[dict] = []
        picked = ranking.select_top_clusters([cluster], 5, min_weight=1.0, explain=trace)
        self.assertEqual(picked, [])
        self.assertEqual(trace[0]["rule"], "select.below_threshold")
        self.assertIn("ниже порога", trace[0]["reason"])
        self.assertFalse(trace[0]["selected"])

    def test_trace_keeps_theme_rules_from_cluster(self):
        cluster = make_cluster(
            "Российский сериал отменён после скандала.", 2.0,
            theme_rules=["theme.major", "cap.russian"],
        )
        trace: list[dict] = []
        ranking.select_top_clusters([cluster], 5, min_weight=0.0, explain=trace)
        self.assertEqual(trace[0]["theme_rules"], ["theme.major", "cap.russian"])
        self.assertEqual(trace[0]["theme"], policy.NEUTRAL_THEME)

    def test_rejections_clear_after_accept(self):
        cluster = make_cluster("Netflix отменил сериал «Ястреб».", 2.0)
        state = SelectionState(limit=5, min_weight=0.0)
        profile = ranking.selection_profile(cluster)
        first = state.try_add(cluster, profile, 0)
        self.assertEqual(first.rule, "select.channel_limit")
        self.assertIn(id(cluster), state.rejections)
        second = state.try_add(cluster, profile, 1)
        self.assertIsNone(second)
        self.assertNotIn(id(cluster), state.rejections)


class ReportFileTest(unittest.TestCase):
    def test_write_report_roundtrip(self):
        trace = [
            {"text": "Netflix отменил сериал «Ястреб».", "selected": True, "rule": ""},
        ]
        report = explain.build_report("2026-12-17", trace, ["Netflix отменил сериал «Ястреб»."])
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "explain-2026-12-17.json"
            written = explain.write_report(target, report)
            self.assertEqual(written, target)
            raw = target.read_text(encoding="utf-8")
            self.assertIn("«Ястреб»", raw)  # без \u-экранирования кириллицы
            self.assertEqual(json.loads(raw), report)
            self.assertEqual(json.loads(raw)["date"], "2026-12-17")


class ToolExplainTest(unittest.TestCase):
    def test_human_output_contains_chain(self):
        import explain as tool_explain  # tools/explain.py

        out = io.StringIO()
        with redirect_stdout(out):
            code = tool_explain.main(["Российский сериал отменён после скандала."])
        text = out.getvalue()
        self.assertEqual(code, 0)
        self.assertIn("cap.russian", text)
        self.assertIn("Тема (день): 1.0", text)

    def test_json_output_is_parseable(self):
        import explain as tool_explain  # tools/explain.py

        out = io.StringIO()
        with redirect_stdout(out):
            code = tool_explain.main(["--json", "--weekly",
                                      "Критики оценили фильм на 87% на Rotten Tomatoes."])
        self.assertEqual(code, 0)
        payload = json.loads(out.getvalue())
        self.assertEqual(payload["theme"]["theme"], policy.WEEKLY_CRITICS_THEME)
        self.assertTrue(payload["filter"]["passed"])


if __name__ == "__main__":
    unittest.main()
