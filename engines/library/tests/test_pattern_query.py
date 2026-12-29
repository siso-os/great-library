"""Check the offline pattern search against independent shard counts and planted rights failures."""
from collections import Counter
import json
from pathlib import Path
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pattern_query as query  # noqa: E402

ROOT = query.ROOT
CLI = ROOT / "engines/library/bin/siso-library-query"


def run_cli(*args, cli=CLI, check=True):
    return subprocess.run([cli, *args], cwd=cli.parent, text=True, capture_output=True, check=check)


def output(*args, cli=CLI):
    return json.loads(run_cli("--json", *args, cli=cli).stdout)


class Ranking(unittest.TestCase):
    def test_each_term_scores_once_in_its_best_field(self):
        base = dict(title="", id="", tags=[], summary="", reasoning=["probe"] * 10)
        scores = [query.rank({**base, **change}, ["probe"])[0] for change in (
            {"title": "Probe"}, {"tags": ["probe"]}, {"summary": "Probe"}, {},
        )]
        self.assertEqual(scores, [8, 4, 2, 1])
        self.assertIsNone(query.rank(base, ["probe", "absent"]))

    def test_best_bullets_first_and_stable_ties(self):
        row = dict(title="", id="", tags=[], summary="alpha",
                   reasoning=["Beta one", "Beta two", "unrelated", "Alpha BETA"])
        self.assertEqual(query.rank(row, ["alpha", "beta"]), (3, ["Alpha BETA", "Beta one"]))


class Licences(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.cli = root / CLI.relative_to(ROOT)
        for path in (CLI, CLI.parents[1] / "pattern_query.py", ROOT / "schemas/licence-allowlist.json"):
            dest = root / path.relative_to(ROOT)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(path, dest)
        self.frontier = root / "catalogs/frontier-patterns"
        self.architecture = root / "catalogs/architecture-patterns"
        for shelf in (self.frontier, self.architecture):
            (shelf / "shards").mkdir(parents=True)
            (shelf / "manifest.json").write_text('{"licence":"MIT"}')
        (self.architecture / "entries.json").write_text('{"entries":[]}')
        self.row = json.loads((ROOT / "catalogs/architecture-patterns/shards/p12.shard.json").read_text())

    def test_query_ranks_across_fields_and_counts_exclusions_before_limit(self):
        rows = [
            dict(title="Needle", tier=2), dict(why_10x="Needle", tier=1),
            dict(reasoning=["Unrelated"] * 10 + ["Last needle"], tier=0),
            dict(title="Needle", licence="AGPL-3.0"),
        ]
        for i, fields in enumerate(rows):
            row = {**self.row, "id": f"item{i}", **fields}
            (self.frontier / f"shards/item{i}.shard.json").write_text(json.dumps(row))
        report = output("--query", "NEEDLE", "--limit", "3", cli=self.cli)
        self.assertEqual([r["id"] for r in report["results"]], ["item0", "item1", "item2"])
        self.assertEqual(report["results"][-1]["reasoning"], ["Last needle"])
        limited = output("--query", "needle", "--tier", "<=1", "--limit", "1", cli=self.cli)
        self.assertEqual((limited["matched"], limited["results"][0]["id"]), (2, "item1"))
        self.assertEqual(report["excluded_shards"], 1)

    def test_mixed_references_never_inherit_the_shard_licence(self):
        self.row["sources"] = [{"type": "url", "ref": "https://example.org"}]
        for spdx in ("GPL-3.0-only", "AGPL-3.0", "SSPL-1.0", "MPL-2.0", "Unknown", "MIT OR GPL-3.0", "ISC"):
            self.row["sources"].append({"type": "url", "ref": "https://example.org", "licence": spdx})
        (self.frontier / "shards/example.shard.json").write_text(json.dumps(self.row))
        safe = output(cli=self.cli)
        self.assertEqual(safe, output("--permissive-only", cli=self.cli))
        self.assertEqual(safe["excluded_references"], 7)
        self.assertEqual(safe["results"][0]["references"], self.row["sources"][-1:])
        for manifest in ({}, {"licence": "GPL-3.0"}, {"licence": "unknown"}):
            (self.frontier / "manifest.json").write_text(json.dumps(manifest))
            denied = output(cli=self.cli)
            self.assertEqual(denied["excluded_shards"], 1)
            self.assertEqual(denied["results"], [])

    def test_missing_or_disallowed_citations_and_cut_records(self):
        entries = []
        for i, licence in enumerate(["MIT", "GPL-3.0", "AGPL-3.0", "SSPL-1.0", None, "MIT"]):
            name = f"shards/item{i}.shard.json"
            row = dict(self.row, id=f"item{i}", stage="cut" if i == 5 else "reasoned")
            (self.architecture / name).write_text(json.dumps(row))
            citation = {"url": query.SOURCE + "catalogs/architecture-patterns/" + name}
            if licence:
                citation["licence"] = licence
            entries.append(dict(shard=name, citation=citation))
        (self.architecture / "entries.json").write_text(json.dumps({"entries": entries}))
        report = output("--limit", "1", cli=self.cli)
        self.assertEqual((report["matched"], report["excluded_shards"]), (1, 4))
        self.assertEqual(report["results"][0]["id"], "item0")


class CatalogCLI(unittest.TestCase):
    def test_stats_and_ids_match_every_active_shard(self):
        rows = {}
        for shelf in ("frontier-patterns", "architecture-patterns", "security-os", "observability-sre-os"):
            for path in (ROOT / "catalogs" / shelf / "shards").rglob("*.shard.json"):
                row = json.loads(path.read_bytes())
                if row["stage"] != "cut":
                    rows[row["id"]] = row
        counts = Counter((r["pillar"], r["tier"], bool(r["wired_in"])) for r in rows.values())
        report = output("--stats", "--status", "all", "--limit", "1")
        self.assertEqual(report["matched"], len(rows))
        self.assertEqual(report["reasoning_bullets"], sum(len(r["reasoning"]) for r in rows.values()))
        self.assertEqual(report["excluded_shards"], 0)
        self.assertEqual(report["excluded_references"], sum(len(r["sources"]) for r in rows.values()))
        self.assertEqual(len(report["stats"]), 16)
        for group in report["stats"]:
            key = group["pillar"], group["tier"]
            self.assertEqual(group["wired"], counts[(*key, True)])
            self.assertEqual(group["unwired"], counts[(*key, False)])
        results = output("--limit", str(len(rows)))["results"]
        self.assertCountEqual([r["id"] for r in results], rows.keys())
        self.assertEqual(results, sorted(results, key=lambda r: (r["tier"], r["id"])))

    def test_filters_ranking_and_deterministic_json(self):
        args = ("--pillar", "agent-os", "--tier", "<=1", "--status", "unwired", "--query", "PREFIX stability")
        first = run_cli("--json", *args).stdout
        self.assertEqual(first, run_cli("--json", *args).stdout)
        row = json.loads(first)["results"][0]
        self.assertEqual(row["id"], "agent-os.context.quadratic-compaction-and-prefix-stability")
        self.assertTrue(row["reasoning"])
        self.assertEqual(output("--tier", "0", "--query", row["id"])["matched"], 0)
        self.assertEqual(output("--status", "wired", "--query", row["id"])["matched"], 0)
        self.assertEqual(output("--pillar", "agency-os", "--query", row["id"])["matched"], 0)
        self.assertEqual(output("--query", "effective_authority")["results"][0]["id"], "bedrock.code-kernel.p12")
        self.assertEqual(len(output("--tier", "3", "--limit", "1")["results"]), 1)

    def test_markdown_and_wired_contract(self):
        table = run_cli("--markdown", "--status", "wired", "--tier", "2").stdout
        self.assertIn("great-library.catalogs.gq-010 | great-library | 2 | wired", table)
        self.assertIn("[MIT](https://github.com/siso-os/great-library/blob/main/", table)
        self.assertIn("<br>• ", table)
        self.assertIn("| Pillar | Tier | Wired | Unwired |", run_cli("--stats").stdout)

    def test_reject_invalid_options(self):
        for args in (("--tier", "4"), ("--status", "found"), ("--pillar", "other"),
                     ("--limit", "0"), ("--limit", "-1"), ("--json", "--markdown")):
            proc = run_cli(*args, check=False)
            self.assertEqual((proc.returncode, proc.stdout), (2, ""))
            self.assertTrue(proc.stderr)

    def test_fresh_process_latency(self):
        samples = []
        for _ in range(5):
            start = time.perf_counter()
            report = output("--query", "prefix stability")
            samples.append(time.perf_counter() - start)
            self.assertTrue(report["results"])
        self.assertLess(statistics.median(samples), 0.2, samples)


if __name__ == "__main__":
    unittest.main()
