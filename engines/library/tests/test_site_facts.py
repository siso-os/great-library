"""Tests for emit_site_facts.py zero-drift gate and library.py benchmark receipt sealing."""
import json
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import check  # noqa: E402
import emit_site_facts  # noqa: E402
import library  # noqa: E402
import schema  # noqa: E402


class SiteFactsGate(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "r"
        for p in check.tracked(schema.ROOT):
            if p.startswith(("engines/ui-hub/", "engines/people-graph/", "engines/books/")) and not p.endswith(("README.md", "package.json")):
                continue
            (self.root / p).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(schema.ROOT / p, self.root / p)

    def test_live_repo_passes_under_two_seconds(self):
        t0 = time.perf_counter()
        errors = emit_site_facts.check_facts(schema.ROOT)
        elapsed = time.perf_counter() - t0
        self.assertEqual(errors, [])
        self.assertLess(elapsed, 2.0)

        facts = emit_site_facts.compute_facts(schema.ROOT)
        self.assertEqual(facts["schema"], "siso.site-facts/1")
        self.assertFalse(facts["ships_to_clients"])
        self.assertNotIn("MPL-2.0", facts["licence_fence"]["allowed_spdx"])
        self.assertIn("MPL-2.0", facts["licence_fence"]["reference_only_spdx"])
        self.assertTrue(facts["licence_fence"]["client_promotion_strict_permissive_only"])
        self.assertEqual(facts["catalogs"]["god_questions"]["total_held_here"], 809)
        self.assertEqual(facts["catalogs"]["ui_hub"]["looks_held_here"], 133)
        self.assertEqual(facts["catalogs"]["books"]["published_index_books"], 79071)
        self.assertEqual(facts["catalogs"]["declassified"]["total_entries"], 67)
        self.assertEqual(facts["catalogs"]["people_graph"]["people_held_here"], 0)
        self.assertTrue(facts["benchmark"]["passed_gate"])

    def test_drifted_site_facts_is_rejected(self):
        path = self.root / "site-facts.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["catalogs"]["ui_hub"]["looks_held_here"] = 999999
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        errors = emit_site_facts.check_facts(self.root)
        self.assertTrue(any("out of date" in e for e in errors), errors)

    def test_drifted_catalog_count_is_rejected(self):
        looks_path = self.root / "catalogs/ui-hub/looks.json"
        data = json.loads(looks_path.read_text(encoding="utf-8"))
        data["looks"].pop()
        looks_path.write_text(json.dumps(data), encoding="utf-8")
        errors = emit_site_facts.check_facts(self.root)
        self.assertTrue(any("out of date" in e for e in errors), errors)
        self.assertTrue(any("inputs_sha256 drift" in e for e in errors), errors)

    def test_drifted_benchmark_receipt_is_rejected(self):
        receipt_path = self.root / "docs/receipts/library-bench.json"
        data = json.loads(receipt_path.read_text(encoding="utf-8"))
        data["inputs_sha256"] = "0" * 64
        receipt_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        errors = emit_site_facts.check_facts(self.root)
        self.assertTrue(any("inputs_sha256 drift" in e for e in errors), errors)

    def test_receipt_writer_round_trips_cleanly(self):
        _, _, receipt = library.run_bench_receipt(self.root)
        self.assertEqual(receipt["schema"], "great-library.bench-receipt/1")
        self.assertEqual(receipt["command"], "python3 engines/library/library.py bench")
        self.assertGreaterEqual(receipt["score"]["passed"], receipt["score"]["pass_at"])
        self.assertTrue(receipt["score"]["passed_gate"])
        self.assertGreater(receipt["elapsed_ms"], 0.0)


if __name__ == "__main__":
    unittest.main()
