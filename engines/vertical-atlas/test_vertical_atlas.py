import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import ask
import compiler

HERE = Path(__file__).resolve().parent


class AtlasTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.tables = {
            "entities": [
                {"id": "shop", "name": "Coffee shop", "impact": "high", "fit": "unknown",
                 "observations": ["up", "error", "nxdomain"]},
                {"id": "mill", "name": "Mill", "impact": "low", "fit": "medium"},
            ],
            "edges": [{"id": "supply", "from": "mill", "to": "shop"}],
            "tools": [
                {"id": "till", "name": "Till", "licence": "MIT", "copy_value": "high",
                 "copy_effort": "low", "already_have": "no"},
                {"id": "scale", "name": "Scale", "licence": "GPL-3.0"},
            ],
            "usecases": [
                {"id": "sales", "name": "Take orders", "entity_id": "shop", "tool_ids": ["till"]},
                {"id": "weigh", "name": "Weigh beans", "entity_id": "mill", "tool_ids": ["scale"]},
                {"id": "audit", "name": "Count stock", "entity_id": "shop", "tool_ids": []},
            ],
            "open_questions": [{"id": "q", "entity_id": "shop", "question": "Offline orders?"}],
        }

    def write_tables(self):
        for name, rows in self.tables.items():
            text = "".join(json.dumps(row) + "\n" for row in rows)
            (self.root / f"{name}.jsonl").write_text(text, encoding="utf-8")

    def build(self):
        self.write_tables()
        return compiler.compile_atlas(self.root)

    def test_join_and_queries(self):
        catalog = self.build()
        entity = ask.query(catalog, "entity", "shop")
        self.assertEqual(entity["tools"], [catalog["tools"]["till"]])
        self.assertEqual(entity["edges"], self.tables["edges"])
        self.assertEqual(entity["open_questions"], self.tables["open_questions"])
        self.assertEqual([c["id"] for c in ask.query(catalog, "gaps")], ["audit", "weigh"])
        self.assertEqual(ask.query(catalog, "unknowns")["questions"], self.tables["open_questions"])
        self.assertIn({"table": "entities", "id": "shop", "field": "fit"}, catalog["unknowns"])
        self.assertEqual(ask.query(catalog, "summary")["died"], 1)
        with self.assertRaisesRegex(ValueError, "unknown entity"):
            ask.query(catalog, "entity", "missing")

    def test_all_foreign_keys(self):
        for table, field in (("edges", "from"), ("edges", "to"), ("usecases", "entity_id"),
                             ("usecases", "tool_ids"), ("open_questions", "entity_id")):
            with self.subTest(table=table, field=field):
                row = self.tables[table][0]
                original = row[field]
                row[field] = ["missing"] if field == "tool_ids" else "missing"
                with self.assertRaisesRegex(ValueError, "foreign key"):
                    self.build()
                row[field] = original

    def test_orphans_cycles_duplicates(self):
        for table, row, error in (
            ("entities", {"id": "branch", "name": "Branch"}, "orphan entity"),
            ("tools", {"id": "bin", "name": "Bin"}, "orphan tools"),
            ("edges", {"id": "loop", "from": "shop", "to": "mill"}, "cycle"),
            ("edges", {"id": "self", "from": "mill", "to": "mill"}, "cycle"),
            ("entities", {"id": "shop"}, "duplicate id"),
        ):
            with self.subTest(error=error):
                self.tables[table].append(row)
                with self.assertRaisesRegex(ValueError, error):
                    self.build()
                self.tables[table].pop()

    def test_invalid_inputs(self):
        self.write_tables()
        (self.root / "edges.jsonl").write_text("\n{\n")
        with self.assertRaisesRegex(ValueError, "edges.jsonl:2"):
            compiler.compile_atlas(self.root)
        self.tables["entities"][0]["fit"] = "maybe"
        with self.assertRaisesRegex(ValueError, "invalid fit"):
            self.build()
        with self.assertRaisesRegex(ValueError, "invalid observation"):
            compiler.liveness(["good"])

    def test_unknown_is_midpoint_for_both_rankings(self):
        ranks, scores = [], []
        for value in ("low", "unknown", "high"):
            self.tables["entities"][0]["fit"] = value
            self.tables["tools"][0]["copy_value"] = value
            catalog = self.build()
            ranks.append(catalog["entities"]["shop"]["rank"])
            scores.append(catalog["tools"]["till"]["copy_score"])
        self.assertEqual(ranks, [3, 6, 9])
        self.assertEqual(scores, [3, 6, 9])
        self.tables["tools"][0].pop("copy_value")
        self.assertEqual(self.build()["tools"]["till"]["copy_score"], 6)

    def test_copy_order_and_ownership(self):
        second = self.tables["tools"][1]
        second.update(licence="Apache-2.0", copy_value="high", copy_effort="high", already_have="no")
        self.assertEqual([t["id"] for t in ask.query(self.build(), "top-copy")], ["till", "scale"])
        second["already_have"] = "partial"
        self.assertEqual(self.build()["tools"]["scale"]["copy_score"], 1.5)
        second["already_have"] = "yes"
        self.assertEqual([t["id"] for t in ask.query(self.build(), "top-copy")], ["till"])

    def test_licence_fails_closed(self):
        for licence in ("GPL-3.0", "AGPL-3.0", "MPL-2.0", "none", None, "", "MIT OR GPL-3.0"):
            with self.subTest(licence=licence):
                self.tables["tools"][1]["licence"] = licence
                catalog = self.build()
                self.assertIs(catalog["tools"]["scale"]["reference_only"], True)
                self.assertEqual([t["id"] for t in ask.query(catalog, "top-copy")], ["till"])
        del self.tables["tools"][1]["licence"]
        self.assertTrue(self.build()["tools"]["scale"]["reference_only"])

    def test_liveness_transition_and_recovery(self):
        self.assertIsNone(compiler.liveness([])["alive"])
        history = ["up", "error"]
        self.assertTrue(compiler.liveness(history)["alive"])
        history.append("parked")
        self.assertFalse(compiler.liveness(history)["alive"])
        history.extend(["nxdomain", "walled", "error", "up", "error"])
        state = compiler.liveness(history)
        self.assertTrue(state["alive"])
        self.assertEqual(state["misses"], 1)
        self.assertEqual(state["events"], [{"event": "died", "index": 2}])

    def test_cli_canonical_outputs_and_all_recipes(self):
        out = self.root / "out"

        def run(script, *args):
            return subprocess.check_output([sys.executable, HERE / script, *args], cwd=self.root)

        self.write_tables()
        run("compiler.py", ".", "--out", out)
        original = [(out / name).read_bytes() for name in ("catalog.json", "metrics.json")]
        for rows in self.tables.values():
            rows.reverse()
        self.write_tables()
        run("compiler.py", ".", "--out", out)
        catalog, metrics = map(json.loads, original)
        self.assertEqual(catalog["metrics"], metrics)
        self.assertEqual(original, [(out / name).read_bytes() for name in ("catalog.json", "metrics.json")])
        for recipe in ("summary", "gaps", "unknowns", "top-copy", "entity"):
            args = ["shop"] if recipe == "entity" else []
            output = run("ask.py", "--catalog", out / "catalog.json", recipe, *args)
            self.assertEqual(json.loads(output), ask.query(catalog, recipe, *args))


class VerticalCatalogTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.tmp = Path(temporary.name)

    def _copy_live_inputs(self):
        vdir = self.tmp / "vertical-atlas"
        vdir.mkdir(exist_ok=True)
        for src in compiler.DEFAULT_VERTICAL_DIR.glob("*.json"):
            (vdir / src.name).write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
        graph = self.tmp / "parts-graph.json"
        graph.write_text(compiler.DEFAULT_PARTS_GRAPH.read_text(encoding="utf-8"), encoding="utf-8")
        return vdir, graph

    def test_live_shop_retail_and_agency_catalogs_pass_check_cli(self):
        proc = subprocess.run(
            [sys.executable, str(HERE / "compiler.py"), "--check", "--json"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + "\n" + proc.stderr)
        report = json.loads(proc.stdout)
        self.assertTrue(report["ok"])
        self.assertEqual(report["schema"], "siso.vertical-atlas-check/1")
        self.assertEqual(report["catalogs_count"], 2)
        self.assertEqual(report["capabilities_total"], 23)
        self.assertEqual(report["capabilities_linked"], 23)
        self.assertEqual(report["licence_violations"], 0)
        self.assertEqual(report["gpl_agpl_entries"], 0)
        self.assertEqual(report["forbidden_term_hits"], 0)
        by_id = {c["id"]: c for c in report["catalogs"]}
        self.assertIn("vn-retail-shop", by_id["shop-retail"]["industry_slugs"])
        self.assertIn("agency", by_id["agency"]["industry_slugs"])

    def test_planted_gpl_agpl_mpl_rejected(self):
        for bad_spdx in ("GPL-3.0", "AGPL-3.0", "MPL-2.0", "UNKNOWN"):
            with self.subTest(spdx=bad_spdx):
                vdir, graph = self._copy_live_inputs()
                shop = vdir / "shop-retail.json"
                doc = json.loads(shop.read_text(encoding="utf-8"))
                doc["capabilities"][0]["recommended_packages"][0]["licence"] = bad_spdx
                shop.write_text(json.dumps(doc), encoding="utf-8")

                report = compiler.validate_vertical_catalogs(catalogs_dir=vdir, parts_graph_path=graph)
                self.assertFalse(report["ok"])
                self.assertGreaterEqual(report["licence_violations"], 1)
                self.assertTrue(any(bad_spdx in err for err in report["errors"]), report["errors"])

    def test_missing_job_id_and_domain_mismatch_rejected(self):
        vdir, graph = self._copy_live_inputs()
        agency = vdir / "agency.json"
        doc = json.loads(agency.read_text(encoding="utf-8"))
        doc["capabilities"][0]["job_id"] = "job.agency.nonexistent-capability"
        doc["capabilities"][1]["domain"] = "wrong-domain"
        agency.write_text(json.dumps(doc), encoding="utf-8")

        report = compiler.validate_vertical_catalogs(catalogs_dir=vdir, parts_graph_path=graph)
        self.assertFalse(report["ok"])
        self.assertTrue(any("not found in parts-graph.json" in err for err in report["errors"]), report["errors"])
        self.assertTrue(any("domain mismatch" in err for err in report["errors"]), report["errors"])

    def test_planted_forbidden_brand_word_and_leak_rejected(self):
        vdir, graph = self._copy_live_inputs()
        shop = vdir / "shop-retail.json"
        doc = json.loads(shop.read_text(encoding="utf-8"))
        doc["summary"] = "Custom build for SyntheticClientBrand Corp"
        shop.write_text(json.dumps(doc), encoding="utf-8")

        proc = subprocess.run(
            [
                sys.executable,
                str(HERE / "compiler.py"),
                "--check",
                "--json",
                "--catalogs-dir",
                str(vdir),
                "--parts-graph",
                str(graph),
                "--deny-word",
                "syntheticclientbrand",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 1)
        report = json.loads(proc.stdout)
        self.assertFalse(report["ok"])
        self.assertGreaterEqual(report["forbidden_term_hits"], 1)


if __name__ == "__main__":
    unittest.main()
