"""Unit and planted-fault tests for engines/library/os_map_audit.py (OS #11 Anti-Stale Gate)."""
from __future__ import annotations

import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import os_map_audit  # noqa: E402

CLI = HERE / "os_map_audit.py"


def _write_json(path: Path, data: object) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def _make_shard(
    shard_id: str,
    *,
    stage: str = "admitted",
    wired_in: list[dict[str, str]] | None = None,
    reasoning: list[str] | None = None,
    target_consumers: list[str] | None = None,
    sources: list[dict[str, str]] | None = None,
) -> dict[str, object]:
    return {
        "schema": "great-library.shard/1",
        "id": shard_id,
        "title": shard_id,
        "pillar": "bedrock",
        "sub_pillar": "security/auth-matrix",
        "kind": "gate",
        "tier": 1,
        "stage": stage,
        "why_10x": "Deterministic test shard.",
        "reasoning": reasoning or ["Test bullet."],
        "success_criteria": "Gate runs offline.",
        "falsifier": "Fails when target is missing.",
        "target_consumers": target_consumers or ["bedrock"],
        "sources": sources or [],
        "wired_in": wired_in or [],
    }


def _make_fixture_root(tmp: Path) -> tuple[Path, Path, Path]:
    """Create a self-contained minimal great-library checkout for planted-fault tests."""
    root = tmp / "gl"
    (root / "engines/library").mkdir(parents=True)
    (root / "engines/library/live_gate.py").write_text("# live\n", encoding="utf-8")
    (root / "catalogs/security-os/shards").mkdir(parents=True)
    (root / "catalogs/observability-sre-os/shards").mkdir(parents=True)
    (root / "catalogs/frontier-patterns/shards").mkdir(parents=True)
    (root / "catalogs/architecture-patterns/shards").mkdir(parents=True)

    _write_json(
        root / "catalogs/security-os/shards/sec-1.shard.json",
        _make_shard("security-os.appsec.sample", stage="admitted"),
    )

    # Copy real os-map and snapshot, then ensure great-library refs exist in fixture?
    # Better: build a clean 13-system synthetic map matching the real schema.
    systems = []
    for num in range(1, 14):
        sid = f"os-{num}"
        subdomains = [
            {
                "id": f"{sid}-code",
                "name": f"Code {num}",
                "owner": sid,
                "evidence": [
                    "great-library:engines/library/live_gate.py",
                    "siso-ecosystem:packages/real/check.ts",
                ],
            },
            {
                "id": f"{sid}-catalog",
                "name": f"Catalog {num}",
                "owner": sid,
                "evidence": ["great-library:catalogs/security-os/shards"],
            },
        ]
        if num == 13:
            # Make OS #13 have runnable code in every subdomain (L4).
            subdomains[1]["evidence"] = ["agent-os:work/runner.py"]
            maturity = {"level": 4, "label": "code in every subdomain", "subdomains": 2, "with_runnable_evidence": 2}
        else:
            maturity = {"level": 3, "label": "partly in code", "subdomains": 2, "with_runnable_evidence": 1}
        systems.append({
            "number": num,
            "id": sid,
            "name": f"OS {num}",
            "owns": "Test",
            "does_not_own": "Other",
            "adr0031_homes": {
                "great-library": ["security-os"],
                "bedrock": "Checks",
                "agency-os": None,
                "agent-os": None,
            },
            "subdomains": subdomains,
            "current_maturity": maturity,
            "blindspots": ["One gap"],
            "zero_token_compilation_targets": [
                {"kind": "check", "home": "bedrock", "what": "c", "status": "proposed", "shard": "security-os.appsec.sample"},
                {"kind": "drill", "home": "bedrock", "what": "d", "status": "proposed"},
                {"kind": "runtime", "home": "bedrock", "what": "r", "status": "proposed"},
            ],
            "next_research_targets": ["One target"],
        })

    doc = {
        "schema": "great-library.os-map/1",
        "reviewed_at": "2026-12-29",
        "evidence_revisions": {
            "siso-ecosystem": "1" * 40,
            "bedrock-machine": "2" * 40,
            "agent-os": "3" * 40,
        },
        "systems": systems,
    }
    snap = {
        "schema": os_map_audit.SCHEMA_SNAPSHOT,
        "repos": {
            "siso-ecosystem": {"revision": "1" * 40, "paths": ["packages/real/check.ts"]},
            "bedrock-machine": {"revision": "2" * 40, "paths": ["core/guard.py"]},
            "agent-os": {"revision": "3" * 40, "paths": ["work/runner.py"]},
        },
    }
    map_path = _write_json(root / "catalogs/os-coverage-map/os-map.json", doc)
    snap_path = _write_json(root / "catalogs/os-coverage-map/evidence-snapshot.json", snap)
    return root, map_path, snap_path


class LiveRepoAuditTest(unittest.TestCase):
    def test_live_os_map_passes_offline_snapshot_cleanly(self):
        report = os_map_audit.run_audit(root=ROOT)
        self.assertEqual(report["schema"], "siso.os-map-audit/1")
        self.assertTrue(report["ok"], report["findings"])
        self.assertEqual(report["exit_code"], 0)
        self.assertEqual(report["mode"], "snapshot")
        self.assertEqual(report["os_map"]["summary"]["systems"], 13)
        self.assertEqual(report["os_map"]["summary"]["subdomains"], 107)
        self.assertEqual(report["os_map"]["summary"]["missing_evidence_refs"], 0)
        self.assertEqual(report["os_map"]["summary"]["maturity_inflation_count"], 0)
        self.assertEqual(report["shard_wiring"]["total_active_shards"], 189)
        self.assertEqual(report["shard_wiring"]["unwired_stage_shards"], 188)

    def test_cli_json_is_byte_deterministic_and_exit_zero(self):
        r1 = subprocess.run([sys.executable, "-B", str(CLI)], capture_output=True, text=True, check=False)
        r2 = subprocess.run([sys.executable, "-B", str(CLI)], capture_output=True, text=True, check=False)
        self.assertEqual(r1.returncode, 0, r1.stderr)
        self.assertEqual(r2.returncode, 0, r2.stderr)
        self.assertEqual(r1.stdout, r2.stdout)
        parsed = json.loads(r1.stdout)
        self.assertEqual(parsed["schema"], "siso.os-map-audit/1")
        self.assertTrue(parsed["ok"])

    def test_cli_markdown_output_renders_summary(self):
        res = subprocess.run(
            [sys.executable, "-B", str(CLI), "--markdown"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("# OS Coverage Map & Shard Wiring Audit", res.stdout)
        self.assertIn("`security-os`", res.stdout)
        self.assertIn("PASS", res.stdout)


class PlantedFaultAuditTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.root, self.map_path, self.snap_path = _make_fixture_root(self.tmp)
        self.doc = json.loads(self.map_path.read_text(encoding="utf-8"))
        self.snap = json.loads(self.snap_path.read_text(encoding="utf-8"))

    def _run_with(self, doc=None, snap=None) -> dict:
        mp = self.map_path if doc is None else _write_json(self.tmp / "map.json", doc)
        sp = self.snap_path if snap is None else _write_json(self.tmp / "snap.json", snap)
        return os_map_audit.run_audit(root=self.root, map_path=mp, snapshot_path=sp)

    def _kinds(self, report: dict) -> set[str]:
        return {f["kind"] for f in report["findings"]}

    def test_synthetic_clean_fixture_passes(self):
        report = self._run_with()
        self.assertTrue(report["ok"], report["findings"])
        self.assertEqual(report["exit_code"], 0)

    def test_planted_inflated_maturity_level_fails_closed(self):
        doc = copy.deepcopy(self.doc)
        doc["systems"][0]["current_maturity"]["level"] = 4
        doc["systems"][0]["current_maturity"]["label"] = "code in every subdomain"
        report = self._run_with(doc=doc)
        self.assertFalse(report["ok"])
        self.assertEqual(report["exit_code"], 1)
        self.assertIn("maturity_inflation", self._kinds(report))

    def test_planted_inflated_runnable_count_fails_closed(self):
        doc = copy.deepcopy(self.doc)
        doc["systems"][0]["current_maturity"]["with_runnable_evidence"] = 2
        report = self._run_with(doc=doc)
        self.assertFalse(report["ok"])
        self.assertIn("maturity_inflation", self._kinds(report))
        self.assertEqual(report["os_map"]["systems"][0]["status"], "inflated")

    def test_planted_level_5_without_drill_receipt_fails_closed(self):
        doc = copy.deepcopy(self.doc)
        doc["systems"][12]["current_maturity"]["level"] = 5
        doc["systems"][12]["current_maturity"]["label"] = "drilled"
        report = self._run_with(doc=doc)
        self.assertFalse(report["ok"])
        self.assertIn("maturity_inflation", self._kinds(report))

    def test_level_5_with_verified_dated_drill_receipts_passes(self):
        (self.root / "docs/receipts").mkdir(parents=True, exist_ok=True)
        (self.root / "docs/receipts/drill-a.json").write_text("{}\n", encoding="utf-8")
        (self.root / "docs/receipts/drill-b.json").write_text("{}\n", encoding="utf-8")
        doc = copy.deepcopy(self.doc)
        doc["systems"][12]["subdomains"][0]["drill_receipt"] = {
            "date": "2026-12-29",
            "path": "great-library:docs/receipts/drill-a.json",
        }
        doc["systems"][12]["subdomains"][1]["drill_receipt"] = {
            "date": "2026-12-29",
            "path": "great-library:docs/receipts/drill-b.json",
        }
        doc["systems"][12]["current_maturity"] = {
            "level": 5,
            "label": "drilled",
            "subdomains": 2,
            "with_runnable_evidence": 2,
        }
        report = self._run_with(doc=doc)
        self.assertTrue(report["ok"], report["findings"])
        self.assertEqual(report["os_map"]["systems"][12]["computed_maturity"]["level"], 5)

    def test_planted_understated_maturity_fails_as_drift(self):
        doc = copy.deepcopy(self.doc)
        doc["systems"][0]["current_maturity"] = {
            "level": 2,
            "label": "sourced",
            "subdomains": 2,
            "with_runnable_evidence": 0,
        }
        report = self._run_with(doc=doc)
        self.assertFalse(report["ok"])
        self.assertIn("maturity_drift", self._kinds(report))

    def test_planted_missing_local_evidence_path_fails_closed(self):
        doc = copy.deepcopy(self.doc)
        doc["systems"][0]["subdomains"][0]["evidence"] = ["great-library:engines/library/ghost.py"]
        report = self._run_with(doc=doc)
        self.assertFalse(report["ok"])
        self.assertIn("missing_evidence_path", self._kinds(report))
        self.assertIn("maturity_inflation", self._kinds(report))
        self.assertEqual(report["os_map"]["systems"][0]["computed_maturity"]["with_runnable_evidence"], 0)

    def test_planted_missing_external_evidence_path_fails_closed(self):
        snap = copy.deepcopy(self.snap)
        snap["repos"]["siso-ecosystem"]["paths"] = []
        doc = copy.deepcopy(self.doc)
        # Drop local runnable path so external path alone was holding runnable status.
        doc["systems"][0]["subdomains"][0]["evidence"] = ["siso-ecosystem:packages/real/check.ts"]
        report = self._run_with(doc=doc, snap=snap)
        self.assertFalse(report["ok"])
        self.assertIn("missing_evidence_path", self._kinds(report))
        self.assertIn("maturity_inflation", self._kinds(report))

    def test_planted_unpinned_repo_fails_closed(self):
        doc = copy.deepcopy(self.doc)
        doc["systems"][0]["subdomains"][0]["evidence"].append("unknown-repo:src/main.py")
        report = self._run_with(doc=doc)
        self.assertFalse(report["ok"])
        self.assertIn("unpinned_repo", self._kinds(report))

    def test_planted_revision_mismatch_fails_closed(self):
        snap = copy.deepcopy(self.snap)
        snap["repos"]["siso-ecosystem"]["revision"] = "9" * 40
        report = self._run_with(snap=snap)
        self.assertFalse(report["ok"])
        self.assertIn("revision_mismatch", self._kinds(report))

    def test_planted_broken_owner_fails_closed(self):
        doc = copy.deepcopy(self.doc)
        doc["systems"][0]["subdomains"][0]["owner"] = "nonexistent-os"
        report = self._run_with(doc=doc)
        self.assertFalse(report["ok"])
        self.assertIn("broken_owner", self._kinds(report))

    def test_planted_duplicate_subdomain_fails_closed(self):
        doc = copy.deepcopy(self.doc)
        dup = copy.deepcopy(doc["systems"][0]["subdomains"][0])
        doc["systems"][1]["subdomains"].append(dup)
        report = self._run_with(doc=doc)
        self.assertFalse(report["ok"])
        self.assertIn("duplicate_subdomain", self._kinds(report))

    def test_planted_missing_target_shard_fails_closed(self):
        doc = copy.deepcopy(self.doc)
        doc["systems"][0]["zero_token_compilation_targets"][0]["shard"] = "missing.shard.id"
        report = self._run_with(doc=doc)
        self.assertFalse(report["ok"])
        self.assertIn("missing_target_shard", self._kinds(report))

    def test_planted_path_traversal_in_evidence_fails_closed(self):
        doc = copy.deepcopy(self.doc)
        doc["systems"][0]["subdomains"][0]["evidence"].append("great-library:../outside.py")
        report = self._run_with(doc=doc)
        self.assertFalse(report["ok"])
        self.assertIn("missing_evidence_path", self._kinds(report))

    def test_shard_wiring_flips_from_unwired_to_partial_to_wired(self):
        _write_json(
            self.root / "catalogs/frontier-patterns/shards/alpha.shard.json",
            _make_shard(
                "bedrock.security.alpha",
                stage="admitted",
                reasoning=[
                    "Implemented at siso-ecosystem:packages/alpha/one.ts and bedrock-machine:core/alpha/two.py.",
                ],
            ),
        )
        # 1. Neither file in snapshot -> unwired
        r0 = self._run_with()
        rec0 = next(s for s in r0["shard_wiring"]["shards"] if s["id"] == "bedrock.security.alpha")
        self.assertEqual(rec0["wiring_status"], "unwired")
        self.assertFalse(rec0["stale_unwired_candidate"])

        # 2. One file present -> partial
        snap1 = copy.deepcopy(self.snap)
        snap1["repos"]["siso-ecosystem"]["paths"].append("packages/alpha/one.ts")
        r1 = self._run_with(snap=snap1)
        rec1 = next(s for s in r1["shard_wiring"]["shards"] if s["id"] == "bedrock.security.alpha")
        self.assertEqual(rec1["wiring_status"], "partial")
        self.assertIn("bedrock.security.alpha", r1["shard_wiring"]["stale_partial_candidates"])

        # 3. Both files present -> wired + stale_unwired_candidate flagged
        snap2 = copy.deepcopy(snap1)
        snap2["repos"]["bedrock-machine"]["paths"].append("core/alpha/two.py")
        r2 = self._run_with(snap=snap2)
        rec2 = next(s for s in r2["shard_wiring"]["shards"] if s["id"] == "bedrock.security.alpha")
        self.assertEqual(rec2["wiring_status"], "wired")
        self.assertTrue(rec2["stale_unwired_candidate"])
        self.assertIn("bedrock.security.alpha", r2["shard_wiring"]["stale_unwired_candidates"])

    def test_broken_declared_shard_wired_in_fails_closed(self):
        _write_json(
            self.root / "catalogs/frontier-patterns/shards/broken.shard.json",
            _make_shard(
                "bedrock.security.broken",
                stage="wired",
                wired_in=[{"repo": "siso-os/siso-ecosystem", "path": "packages/gone/missing.ts"}],
            ),
        )
        report = self._run_with()
        self.assertFalse(report["ok"])
        self.assertEqual(report["exit_code"], 1)
        self.assertIn("broken_shard_wired_in", self._kinds(report))

    def test_generic_readme_and_catalog_do_not_falsely_mark_shard_wired(self):
        _write_json(
            self.root / "catalogs/frontier-patterns/shards/noise.shard.json",
            _make_shard(
                "agent-os.docs.noise",
                stage="found",
                reasoning=[
                    "See agent-os:README.md and great-library:catalogs/security-os/shards.",
                ],
            ),
        )
        snap = copy.deepcopy(self.snap)
        snap["repos"]["agent-os"]["paths"].append("README.md")
        report = self._run_with(snap=snap)
        rec = next(s for s in report["shard_wiring"]["shards"] if s["id"] == "agent-os.docs.noise")
        self.assertEqual(rec["wiring_status"], "unwired")
        self.assertEqual(rec["verified_targets"], [])

    def test_repos_root_mode_verifies_local_checkouts_and_alias(self):
        repos_root = self.tmp / "projects"
        # Use siso-os-ecosystem alias directory name to test fallback resolution.
        eco_file = repos_root / "siso-os-ecosystem/packages/real/check.ts"
        eco_file.parent.mkdir(parents=True)
        eco_file.write_text("export {};\n", encoding="utf-8")
        agt_file = repos_root / "agent-os/work/runner.py"
        agt_file.parent.mkdir(parents=True)
        agt_file.write_text("# runner\n", encoding="utf-8")

        report = os_map_audit.run_audit(root=self.root, map_path=self.map_path, repos_root=repos_root)
        self.assertEqual(report["mode"], "repos-root")
        self.assertTrue(report["ok"], report["findings"])

        # Remove one real file -> fails closed
        agt_file.unlink()
        report_bad = os_map_audit.run_audit(root=self.root, map_path=self.map_path, repos_root=repos_root)
        self.assertFalse(report_bad["ok"])
        self.assertIn("missing_evidence_path", self._kinds(report_bad))

    def test_cli_returns_exit_2_on_invalid_input(self):
        bad_snap = self.tmp / "bad-snap.json"
        bad_snap.write_text('{"schema": "wrong/9", "repos": {}}\n', encoding="utf-8")
        res = subprocess.run(
            [sys.executable, "-B", str(CLI), "--snapshot", str(bad_snap)],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res.returncode, 2)
        self.assertIn("input error", res.stderr)

        res_missing = subprocess.run(
            [sys.executable, "-B", str(CLI), "--repos-root", str(self.tmp / "no-such-dir")],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res_missing.returncode, 2)

    def test_cli_returns_exit_1_on_planted_inflation(self):
        doc = copy.deepcopy(self.doc)
        doc["systems"][2]["current_maturity"]["level"] = 4
        doc["systems"][2]["current_maturity"]["label"] = "code in every subdomain"
        bad_map = _write_json(self.tmp / "inflated.json", doc)
        res = subprocess.run(
            [sys.executable, "-B", str(CLI), "--root", str(self.root), "--map", str(bad_map), "--snapshot", str(self.snap_path)],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res.returncode, 1)
        payload = json.loads(res.stdout)
        self.assertFalse(payload["ok"])
        self.assertTrue(any(f["kind"] == "maturity_inflation" for f in payload["findings"]))


if __name__ == "__main__":
    unittest.main()
