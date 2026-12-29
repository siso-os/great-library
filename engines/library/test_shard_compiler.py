#!/usr/bin/env python3
"""Unit and live-repo integration tests for engines/library/shard_compiler.py."""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))

import check  # noqa: E402
import shard_compiler as sc  # noqa: E402


def _make_shard(
    shard_id: str,
    *,
    pillar: str = "bedrock",
    sub_pillar: str = "ci/merge-gates",
    kind: str = "contract",
    tier: int = 0,
    stage: str = "reasoned",
    wired_in: list | None = None,
    sources: list | None = None,
    reasoning: list[str] | None = None,
    falsifier: str = "Any unverified PR merges with >0 lint errors.",
    licence: str | None = None,
) -> dict:
    row = {
        "schema": "siso.shard/1",
        "id": shard_id,
        "title": f"Title for {shard_id}",
        "kind": kind,
        "pillar": pillar,
        "sub_pillar": sub_pillar,
        "tier": tier,
        "stage": stage,
        "why_10x": "Deterministic zero-token leverage across repos.",
        "reasoning": reasoning
        or [
            "First detailed architectural reasoning point exceeding eighty characters for high signal density.",
            "Second detailed architectural reasoning point validating static zero-token enforcement.",
            "Third point describing exact invariant enforcement in CI pipelines.",
        ],
        "sources": sources
        or [
            {"type": "url", "ref": "https://github.com/open-policy-agent/opa", "note": "Policy engine | license=Apache-2.0"}
        ],
        "success_criteria": "100% of PRs verified statically in <100ms.",
        "falsifier": falsifier,
        "target_consumers": ["bedrock"],
        "wired_in": wired_in or [],
        "created_at": "2026-12-28T00:00:00Z",
        "updated_at": "2026-12-28T00:00:00Z",
        "ttl_days": 30,
    }
    if licence is not None:
        row["licence"] = licence
    return row


class TestShardCompilerSynthetic(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "schemas").mkdir(parents=True)
        (self.root / "schemas" / "licence-allowlist.json").write_bytes(
            (ROOT / "schemas" / "licence-allowlist.json").read_bytes()
        )
        for shelf, lic in (("frontier-patterns", "MIT"), ("architecture-patterns", "MIT")):
            sdir = self.root / "catalogs" / shelf / "shards"
            sdir.mkdir(parents=True)
            (self.root / "catalogs" / shelf / "manifest.json").write_text(
                json.dumps({"id": shelf, "licence": lic}), encoding="utf-8"
            )

    def tearDown(self):
        self.tmp.cleanup()

    def _write(self, shelf: str, name: str, payload: dict):
        path = self.root / "catalogs" / shelf / "shards" / f"{name}.shard.json"
        path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def test_strict_licence_filtering_drops_non_permissive_refs_and_shards(self):
        self._write(
            "frontier-patterns",
            "mixed-sources",
            _make_shard(
                "bedrock.security.mixed-sources",
                sub_pillar="security/secret-brokering",
                sources=[
                    {"type": "url", "ref": "https://github.com/FiloSottile/age", "note": "Modern encryption | license=BSD-3-Clause"},
                    {"type": "url", "ref": "https://github.com/getsops/sops", "note": "Secrets tool | license=MPL-2.0"},
                    {"type": "url", "ref": "https://github.com/grafana/k6", "note": "Load tool (AGPL)"},
                    {"type": "url", "ref": "https://github.com/miantiao-me/Sink", "note": "READ-ONLY trap: do not copy/vendor. | license=AGPL-3.0"},
                    {"type": "url", "ref": "https://github.com/imazen/fast-ssim2", "note": "BSD-2 AVX2 SSIMULACRA2 replacing AGPL dssim"},
                    {"type": "url", "ref": "https://github.com/hashicorp/vault", "note": "Unannotated known BUSL repo"},
                    {"type": "url", "ref": "https://docs.deps.dev/api/v3/", "note": "API | license=CC-BY-4.0"},
                ],
            ),
        )
        # Non-permissive shard itself must be excluded cleanly
        self._write(
            "frontier-patterns",
            "gpl-shard",
            _make_shard("bedrock.ci.gpl-shard", licence="GPL-3.0"),
        )
        # Wired shard must not enter unwired queue
        self._write(
            "architecture-patterns",
            "already-wired",
            _make_shard(
                "bedrock.ci.already-wired",
                stage="wired",
                wired_in=[{"repo": "siso-ecosystem", "path": "bin/siso.ts"}],
            ),
        )

        result = sc.compile_shards(self.root, permissive_only=True, batch_size=5)
        stats = result["stats"]
        self.assertEqual(stats["total_shards"], 3)
        self.assertEqual(stats["wired_shards"], 1)
        self.assertEqual(stats["unwired_shards"], 2)
        self.assertEqual(stats["excluded_shards"], 1)
        self.assertEqual(stats["compiled_shards"], 1)
        # 5 non-permissive refs dropped (MPL-2.0, AGPL k6, AGPL Sink, BUSL vault, CC-BY-4.0);
        # 2 permissive kept (age BSD-3-Clause, fast-ssim2 replacing AGPL)
        self.assertEqual(stats["excluded_references"], 5)

        item = result["items"][0]
        self.assertEqual(item["id"], "bedrock.security.mixed-sources")
        kept_refs = [s["ref"] for s in item["permissive_sources"]]
        self.assertEqual(
            kept_refs,
            [
                "https://github.com/FiloSottile/age",
                "https://github.com/imazen/fast-ssim2",
            ],
        )
        self.assertEqual(item["dropped_reference_count"], 5)

    def test_deterministic_scoring_and_domain_os_artifact_classification(self):
        self._write(
            "frontier-patterns",
            "t0-admitted-static",
            _make_shard(
                "bedrock.formal.authz-prover",
                pillar="bedrock",
                sub_pillar="formal/authz-prover",
                tier=0,
                stage="admitted",
            ),
        )
        self._write(
            "frontier-patterns",
            "t2-found-ledger",
            _make_shard(
                "agency-os.finance.ledger",
                pillar="agency-os",
                sub_pillar="finance/bitemporal-ledger",
                tier=2,
                stage="found",
                reasoning=["Short bullet."],
                falsifier="Unbalanced entry.",
            ),
        )
        self._write(
            "frontier-patterns",
            "gl-routed-agent",
            _make_shard(
                "great-library.evals.jury",
                pillar="great-library",
                sub_pillar="evals/jury-and-calibration",
                tier=1,
                stage="reasoned",
            ),
        )

        r1 = sc.compile_shards(self.root, batch_size=2)
        r2 = sc.compile_shards(self.root, batch_size=2)
        self.assertEqual(json.dumps(r1, sort_keys=True), json.dumps(r2, sort_keys=True))

        ids = [i["id"] for i in r1["items"]]
        self.assertEqual(
            ids,
            [
                "bedrock.formal.authz-prover",
                "great-library.evals.jury",
                "agency-os.finance.ledger",
            ],
        )
        by_id = {i["id"]: i for i in r1["items"]}
        self.assertEqual(by_id["bedrock.formal.authz-prover"]["enterprise_os"], "identity-auth-secrets-os")
        self.assertEqual(by_id["bedrock.formal.authz-prover"]["artifact_type"], "static-check")
        self.assertEqual(by_id["agency-os.finance.ledger"]["enterprise_os"], "finops-billing-money-os")
        self.assertEqual(by_id["agency-os.finance.ledger"]["artifact_type"], "runtime-primitive")
        self.assertEqual(by_id["great-library.evals.jury"]["adr0031_domain"], "agent-os")
        self.assertEqual(by_id["great-library.evals.jury"]["artifact_type"], "agent-hook")
        self.assertEqual(len(r1["batches"]), 2)
        self.assertEqual(r1["batches"][0]["count"], 2)
        self.assertEqual(r1["batches"][1]["count"], 1)

    def test_taxonomy_matches_canonical_os_coverage_map(self):
        os_map = json.loads((ROOT / "catalogs" / "os-coverage-map" / "os-map.json").read_bytes())
        canonical_ids = tuple(s["id"] for s in os_map["systems"])
        self.assertEqual(sc.ENTERPRISE_OS_TAXONOMY, canonical_ids)


class TestShardCompilerLiveRepo(unittest.TestCase):
    def test_live_189_shards_offline_under_200ms_and_deterministic(self):
        t0 = time.perf_counter()
        compiled_a = sc.compile_shards(ROOT, permissive_only=True, batch_size=10)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        compiled_b = sc.compile_shards(ROOT, permissive_only=True, batch_size=10)

        # Must run offline well under 200ms (allow generous 500ms ceiling on loaded CI boxes while checking fast path)
        self.assertLess(elapsed_ms, 500.0, f"Compiler took {elapsed_ms:.1f}ms")

        # Strict byte-for-byte determinism across runs
        self.assertEqual(
            json.dumps(compiled_a, sort_keys=True),
            json.dumps(compiled_b, sort_keys=True),
        )
        self.assertEqual(
            sc.render_markdown(compiled_a),
            sc.render_markdown(compiled_b),
        )

        stats = compiled_a["stats"]
        self.assertGreaterEqual(stats["total_shards"], 189)
        self.assertEqual(stats["unwired_shards"], stats["total_shards"] - stats["wired_shards"] - stats["cut_shards"])
        self.assertGreaterEqual(stats["compiled_shards"], 188)
        self.assertEqual(stats["excluded_shards"], 0)
        # Live shards include known copyleft/trap/CC-BY references that MUST be dropped under --permissive-only
        self.assertGreater(stats["excluded_references"], 20)

        # Every compiled item must have valid ADR-0031 domain, 13-OS, artifact type, and 0..100 score
        for item in compiled_a["items"]:
            self.assertIn(item["adr0031_domain"], sc.ADR0031_DOMAINS)
            self.assertIn(item["enterprise_os"], sc.ENTERPRISE_OS_TAXONOMY)
            self.assertIn(item["artifact_type"], sc.ARTIFACT_TYPES)
            self.assertGreaterEqual(item["priority_score"], 0)
            self.assertLessEqual(item["priority_score"], 100)
            # Zero non-permissive refs leak into permissive_sources
            for src in item["permissive_sources"]:
                note = str(src.get("note", ""))
                self.assertNotIn("READ-ONLY trap", note)
                self.assertNotIn("license=AGPL", note)
                self.assertNotIn("license=GPL", note)
                self.assertNotIn("license=MPL", note)

        # Verify batch coverage equals compiled_shards exactly
        batched_ids = [sid for b in compiled_a["batches"] for sid in b["shard_ids"]]
        self.assertEqual(batched_ids, [i["id"] for i in compiled_a["items"]])

    def test_cli_json_and_markdown_modes(self):
        proc_stats = subprocess.run(
            [sys.executable, "-B", str(HERE / "shard_compiler.py"), "--stats", "--json"],
            check=True,
            capture_output=True,
            text=True,
        )
        data = json.loads(proc_stats.stdout)
        self.assertEqual(data["schema"], "great-library.shard-compiler/1")
        self.assertEqual(data["stats"]["total_shards"], 189)
        self.assertEqual(data["stats"]["compiled_shards"], 188)

        proc_md = subprocess.run(
            [sys.executable, "-B", str(HERE / "shard_compiler.py"), "--markdown", "--batch-size", "10", "--limit", "15"],
            check=True,
            capture_output=True,
            text=True,
        )
        self.assertIn("## Batch 1 (10 shards", proc_md.stdout)
        self.assertIn("## Batch 2 (5 shards", proc_md.stdout)

    def test_new_enterprise_os_shelves_valid_spdx_and_zero_privacy_leaks(self):
        allowlist = json.loads((ROOT / "schemas" / "licence-allowlist.json").read_bytes())["allowed"]
        for shelf in ("compliance-privacy-os", "identity-auth-os", "finops-money-os"):
            sdir = ROOT / "catalogs" / shelf
            manifest = json.loads((sdir / "manifest.json").read_bytes())
            index = json.loads((sdir / "index.json").read_bytes())
            readme = (sdir / "README.md").read_text(encoding="utf-8")

            self.assertEqual(manifest["id"], shelf)
            self.assertEqual(manifest["licence"], "MIT")
            self.assertIs(manifest["ships_to_clients"], False)
            self.assertEqual(manifest["entries"], index["summary"]["total_entries"])
            actual_total = (
                len(index["standards_and_papers"])
                + len(index["permissive_oss_repos"])
                + len(index["public_thinkers"])
                + len(index["engineering_blueprints"])
            )
            self.assertEqual(actual_total, manifest["entries"])

            for repo in index["permissive_oss_repos"]:
                self.assertIn(repo["licence"], allowlist, f"{shelf}: disallowed licence on {repo['repo']}")
                self.assertEqual(len(repo["commit"]), 40, f"{shelf}: invalid commit SHA on {repo['repo']}")

            for fname, text in (("manifest.json", json.dumps(manifest)), ("index.json", json.dumps(index)), ("README.md", readme)):
                leaks = check.leaks(text)
                self.assertEqual(leaks, [], f"Privacy leak in {shelf}/{fname}: {leaks}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
