"""Run the unified Job-ID parts graph, siso-library-query BOM, and Tier-0 shard coverage tests under Python CI."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import schema  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]
NODE_TEST = Path(__file__).resolve().with_name("test_parts_graph.mjs")
BUILD_CLI = ROOT / "engines/library/bin/parts-graph-build.mjs"
PARTS_GRAPH = ROOT / "catalogs/parts-graph.json"


class PartsGraphGate(unittest.TestCase):
    def test_node_parts_graph_bom_latency_and_planted_gpl_suite(self):
        node = shutil.which("node")
        self.assertIsNotNone(node, "node is required to run parts-graph tests")
        proc = subprocess.run(
            [node, "--test", str(NODE_TEST)],
            cwd=ROOT,
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + "\n" + proc.stderr)

    def test_parts_graph_conforms_to_job_id_schema_and_tier0_coverage(self):
        self.assertTrue(PARTS_GRAPH.is_file(), "catalogs/parts-graph.json must exist")
        graph = json.loads(PARTS_GRAPH.read_text(encoding="utf-8"))
        self.assertEqual(graph["schema"], "siso.parts-graph/1")
        self.assertEqual(graph["job_schema"], "siso.job-id/1")
        self.assertEqual(graph["licence_fence"]["gpl_agpl_entries"], 0)

        job_schema = schema.load("job-id.schema.json")
        for idx, job in enumerate(graph["jobs"]):
            errs = schema.errors(job, job_schema)
            self.assertEqual(errs, [], f"jobs[{idx}] ({job.get('id')}) schema errors: {errs}")

        # Verify Tier-0 wiring audit tracks every non-cut Tier-0 shard on disk.
        disk_tier0 = {}
        for shelf in ("frontier-patterns", "architecture-patterns"):
            for path in sorted((ROOT / "catalogs" / shelf / "shards").rglob("*.shard.json")):
                row = json.loads(path.read_text(encoding="utf-8"))
                if row.get("stage") != "cut" and row.get("tier") == 0:
                    disk_tier0[row["id"]] = row

        audit = graph["tier0_wiring_audit"]
        self.assertEqual(audit["total_tier0_shards"], len(disk_tier0))
        self.assertTrue(audit["core_agency_os_coverage_complete"])
        self.assertEqual(audit["core_agency_os_domains_missing"], [])

        expected_agency_t0 = sorted(sid for sid, row in disk_tier0.items() if row["pillar"] == "agency-os")
        recorded_agency_t0 = sorted(item["id"] for item in audit["agency_os_tier0_shards"])
        self.assertEqual(recorded_agency_t0, expected_agency_t0)

        for item in audit["agency_os_tier0_shards"]:
            disk_row = disk_tier0[item["id"]]
            self.assertEqual(item["wired"], bool(disk_row.get("wired_in")))
            self.assertEqual(item["wired_in_count"], len(disk_row.get("wired_in", [])))

    def test_parts_graph_build_check_passes(self):
        node = shutil.which("node")
        self.assertIsNotNone(node)
        proc = subprocess.run(
            [node, str(BUILD_CLI), "--check"],
            cwd=ROOT,
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + "\n" + proc.stderr)
        self.assertIn("ok   catalogs/parts-graph.json", proc.stdout)


if __name__ == "__main__":
    unittest.main()
