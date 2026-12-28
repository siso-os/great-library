"""Plant incomplete records and unconsumed growth, including the actual PR comparison."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import admission_gate as gate  # noqa: E402
import library  # noqa: E402
from test_ci_plan import init_git_repo  # noqa: E402

ROW = {"success_criteria": "Two submissions cause one write.", "falsifier": "The second write succeeds."}


class Admission(unittest.TestCase):
    def test_closed_is_not_admitted(self):
        for field in ROW:
            for value in (None, [], False, "  "):
                row = ROW.copy()
                if value is None:
                    del row[field]
                else:
                    row[field] = value
                receipt = gate.evaluate({"closure_complete": True, "frameworks": [row]})
                self.assertTrue(receipt["closure_complete"])
                self.assertEqual(receipt["admission_status"], "rejected")
                self.assertIn(field, receipt["problems"][0])
        self.assertEqual(gate.evaluate({"patterns": [ROW]})["admission_status"], "admitted")

    def test_growth_boundary_and_stale_declarations(self):
        base = {"entries": [ROW], "answer_release": "old"}
        self.assertEqual(gate.evaluate({"entries": [ROW] * 9}, base)["admission_status"], "admitted")
        for n in (10, 15):
            doc = {"entries": [ROW] * n, "answer_release": "old", "qualified_consumer": " "}
            self.assertEqual(gate.evaluate(doc, base)["admission_status"], "rejected")
            for key in ("qualified_consumer", "answer_release"):
                self.assertEqual(gate.evaluate({**doc, key: "new"}, base)["admission_status"], "admitted")
        self.assertEqual(gate.evaluate({"entries": [{}] * 15, "answer_release": "new"}, base)["admission_status"],
                         "rejected")

    def test_pr_uses_git_baseline_even_for_a_regular_repository_shelf(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = "catalogs/example/entries.json"
            base, _ = init_git_repo(root, [
                {path: json.dumps({"entries": [{}]})},
                {path: json.dumps({"entries": [{}] * 15, "base_rows": 15})},
            ])
            self.assertIn("growth >=10x", next(gate.check_catalogs(root, base)))
            with self.assertRaises(subprocess.CalledProcessError):
                list(gate.check_catalogs(root, "invalid-revision"))

    def test_special_shelf_uses_manifest_count(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = "catalogs/example/manifest.json"
            base, _ = init_git_repo(root, [{path: '{"entries": 2}'}, {path: '{"entries": 20}'}])
            self.assertIn("growth >=10x", next(gate.check_catalogs(root, base)))
            (root / path).write_text('{"entries": 20, "qualified_consumer": "demo"}')
            self.assertEqual(list(gate.check_catalogs(root, base)), [])

    def test_real_patterns_and_ui_sample(self):
        entries = library.all_entries()
        patterns = [row for row in entries if row["shelf"] == gate.SHELF]
        self.assertEqual(len(patterns), 15)
        self.assertEqual({p["pillar"] for p in patterns}, {"bedrock", "agent-os", "agency-os", "great-library"})
        self.assertFalse(gate.evaluate({"entries": patterns})["problems"])
        picked = library.pull_recipe("gq-010")
        self.assertFalse(picked["client_promotable"])
        sample = picked["ui_hub_filter"]
        rates = sample["strict_usable_percent"]
        self.assertEqual(rates, dict(navigation=80, heroes=60, dashboards=60, tables=40, forms=20, pricing=0))
        self.assertEqual(sum(rates.values()) * sample["cases_per_family"] / 100, sample["strict_usable"])
        self.assertEqual(round(100 * sample["strict_usable"] / sample["sample_size"], 1), sample["overall_percent"])
        self.assertEqual(sample["mean_pixel_similarity"], 0.9544)
