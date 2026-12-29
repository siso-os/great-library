#!/usr/bin/env python3
"""Unit, live-repo, and planted-fault tests for engines/library/frontier_radar.py."""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
CLI = HERE / "bin" / "siso-frontier-radar"
sys.path.insert(0, str(HERE))

import check  # noqa: E402
import frontier_radar as fr  # noqa: E402
import schema as gl_schema  # noqa: E402

SHARD_SCHEMA = gl_schema.load("shard.schema.json")


def _jsonl(rows: list[dict | str]) -> list[str]:
    out: list[str] = []
    for row in rows:
        out.append(row if isinstance(row, str) else json.dumps(row))
    return out


class TestFrontierRadarClusteringAndDedup(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.catalogs = self.root / "catalogs"
        self.catalogs.mkdir(parents=True)

        # Synthetic shelf with one covered shard and one covered entry
        shards_dir = self.catalogs / "frontier-patterns" / "shards"
        shards_dir.mkdir(parents=True)
        (shards_dir / "opa-policy.shard.json").write_text(
            json.dumps({
                "schema": "siso.shard/1",
                "id": "bedrock.policy.opa-rego-gate",
                "title": "OPA Rego static policy engine",
                "kind": "contract",
                "pillar": "bedrock",
                "sub_pillar": "policy/opa-rego",
                "tier": 0,
                "stage": "admitted",
                "why_10x": "Deterministic Rego policy evaluation for authorization.",
            }),
            encoding="utf-8",
        )
        entries_dir = self.catalogs / "security-os"
        entries_dir.mkdir(parents=True)
        (entries_dir / "entries.json").write_text(
            json.dumps({
                "shelf": "security-os",
                "entries": [
                    {
                        "id": "security-os/anchore/grype",
                        "shelf": "security-os",
                        "title": "anchore/grype",
                        "summary": "Container SBOM vulnerability scanner with KEV and EPSS ranking.",
                        "tags": ["domain:supply-chain", "spdx:apache-2.0"],
                    }
                ],
            }),
            encoding="utf-8",
        )

    def tearDown(self):
        self.tmp.cleanup()

    def test_clusters_overlapping_unmet_queries_and_deduplicates_existing_shelves(self):
        rows = [
            # 3 semantically overlapping unmet queries -> single cluster
            {"ts": "2026-12-29T10:00:00Z", "query": "cross border data residency enforcement", "domain": "bedrock", "repo": "siso-ecosystem", "hits": 0},
            {"ts": "2026-12-29T10:05:00Z", "query": "data residency cross border transfer rules", "domain": "bedrock", "repo": "agency-os", "hits": 0},
            {"ts": "2026-12-29T10:10:00Z", "query": "cross-border transfer residency compliance", "hits": 0},
            # Already-covered queries matching synthetic shard & entry -> deduplicated
            {"ts": "2026-12-29T10:12:00Z", "query": "opa rego static policy engine", "hits": 0},
            {"ts": "2026-12-29T10:13:00Z", "query": "anchore grype", "hits": 0},
            # Met query (hits > 0) -> excluded from unmet
            {"ts": "2026-12-29T10:14:00Z", "query": "quantum teleportation router", "hits": 5},
            # Blank line and malformed line (tolerated cleanly in non-strict mode)
            "",
            "{not valid json",
            # Distinct unmet query with missing optional fields
            {"query": "postgres replication failover split brain drill", "hits": 0},
        ]

        report = fr.run_frontier_radar(
            telemetry_lines=_jsonl(rows),
            os_map_path=fr.DEFAULT_OS_MAP,
            catalogs_dir=self.catalogs,
            strict=False,
        )

        self.assertEqual(report["schema"], "siso.frontier-radar/1")
        tel = report["stats"]["telemetry"]
        self.assertEqual(tel["blank_lines"], 1)
        self.assertEqual(tel["malformed_lines"], 1)
        self.assertEqual(tel["met_queries"], 1)
        self.assertEqual(tel["unmet_queries"], 6)
        self.assertEqual(report["stats"]["deduplicated_count"], 2)
        self.assertEqual(report["stats"]["emitted_briefs"], 2)

        by_sub = {b["target_subdomain"]: b for b in report["briefs"]}
        self.assertIn("residency", by_sub)
        self.assertIn("replication-failover", by_sub)
        self.assertEqual(by_sub["residency"]["query_count"], 3)
        self.assertEqual(by_sub["residency"]["target_os"], "compliance-privacy-sovereignty-os")
        self.assertEqual(by_sub["replication-failover"]["query_count"], 1)
        self.assertEqual(by_sub["replication-failover"]["target_os"], "data-storage-resilience-os")

        # Verify order-invariance: reversing telemetry lines yields identical JSON
        reversed_report = fr.run_frontier_radar(
            telemetry_lines=_jsonl(list(reversed(rows))),
            os_map_path=fr.DEFAULT_OS_MAP,
            catalogs_dir=self.catalogs,
            strict=False,
        )
        self.assertEqual(
            json.dumps(report, sort_keys=True),
            json.dumps(reversed_report, sort_keys=True),
        )

        # Every emitted brief must contain a schema-valid siso.shard/1 object
        for brief in report["briefs"]:
            self.assertEqual(gl_schema.errors(brief["shard"], SHARD_SCHEMA), [])

    def test_min_misses_and_min_hits_thresholds(self):
        rows = [
            {"query": "wcag accessibility conformance audit", "hits": 1},
            {"query": "wcag accessibility conformance checker", "hits": 1},
            {"query": "rare one off miss topic", "hits": 0},
        ]
        # Default min_hits=1 ignores hits=1; only 1 unmet query remains
        r_default = fr.run_frontier_radar(
            telemetry_lines=_jsonl(rows),
            os_map_path=fr.DEFAULT_OS_MAP,
            catalogs_dir=self.catalogs,
        )
        self.assertEqual(r_default["stats"]["emitted_briefs"], 1)

        # With min_hits=2 and min_misses=2, the 2-hit-below-threshold cluster wins and the 1-miss cluster is dropped
        r_tuned = fr.run_frontier_radar(
            telemetry_lines=_jsonl(rows),
            os_map_path=fr.DEFAULT_OS_MAP,
            catalogs_dir=self.catalogs,
            min_hits=2,
            min_misses=2,
        )
        self.assertEqual(r_tuned["stats"]["emitted_briefs"], 1)
        self.assertEqual(r_tuned["stats"]["below_min_misses"], 1)
        self.assertEqual(r_tuned["briefs"][0]["target_subdomain"], "accessibility")
        self.assertEqual(r_tuned["briefs"][0]["query_count"], 2)


class TestPriorityMonotonicityAndCorrelation(unittest.TestCase):
    def test_priority_formula_monotonicity_clamping_and_tie_breaking(self):
        # Monotonic with demand (query_count)
        scores = []
        for count in (1, 3, 8, 20, 60):
            d = fr.compute_demand_score(count, distinct_contexts=1)
            p = fr.compute_priority(d, gap_weight=1.4, reuse_multiplier=1.2)
            self.assertEqual(p, round(min(100.0, max(0.0, d * 1.4 * 1.2)), 2))
            scores.append(p)
        self.assertEqual(scores, sorted(scores))
        self.assertLess(scores[0], scores[1])
        self.assertLess(scores[1], scores[2])
        self.assertLess(scores[2], scores[3])
        self.assertLessEqual(scores[-1], 100.0)

        # Extreme values clamp cleanly to [0.0, 100.0]
        self.assertEqual(fr.compute_priority(999.0, 5.0, 5.0), 100.0)
        self.assertEqual(fr.compute_priority(-5.0, 1.0, 1.0), 0.0)

        # Monotonic with gap weight: empty-evidence L3 subdomain > runnable-evidence L4 subdomain
        os_map = fr.load_os_map(fr.DEFAULT_OS_MAP)
        os_index = fr._index_os_map(os_map)
        empty_sub = next(e for e in os_index if not e["has_any_evidence"])
        runnable_l4 = next(e for e in os_index if e["has_runnable_evidence"] and e["maturity_level"] == 4)

        w_empty = fr.compute_gap_weight(empty_sub, [f"os-map:{empty_sub['os_id']}/{empty_sub['subdomain_id']}"])
        w_runnable = fr.compute_gap_weight(runnable_l4, [f"os-map:{runnable_l4['os_id']}/{runnable_l4['subdomain_id']}"])
        self.assertGreater(w_empty, w_runnable)

        # Exact tie-breaking by canonical slug
        with tempfile.TemporaryDirectory() as td:
            empty_cats = Path(td)
            rows = [
                {"query": "zeta breach notice assessment deadline", "hits": 0},
                {"query": "alpha breach notice assessment deadline", "hits": 0},
            ]
            # Craft two distinct non-overlapping queries in the same OS with identical counts/weights
            rows = [
                {"query": "zeta xylophone observability", "domain": "bedrock", "hits": 0},
                {"query": "alpha quartz observability", "domain": "bedrock", "hits": 0},
            ]
            rep = fr.run_frontier_radar(
                telemetry_lines=_jsonl(rows),
                os_map_path=fr.DEFAULT_OS_MAP,
                catalogs_dir=empty_cats,
            )
            self.assertEqual(len(rep["briefs"]), 2)
            # If scores tie, slug must be sorted ascending
            if rep["briefs"][0]["priority_score"] == rep["briefs"][1]["priority_score"]:
                self.assertLess(rep["briefs"][0]["slug"], rep["briefs"][1]["slug"])

    def test_real_os_map_correlation_and_live_catalog_dedup(self):
        rows = [
            # Genuine unmet gaps in real os-map.json
            {"ts": "2026-12-29T12:00:00Z", "query": "cross-border data residency transfer compliance", "domain": "agency-os", "repo": "agency-os", "hits": 0},
            {"ts": "2026-12-29T12:01:00Z", "query": "cross border residency transfer enforcement", "domain": "agency-os", "repo": "bedrock", "hits": 0},
            {"ts": "2026-12-29T12:02:00Z", "query": "joiner leaver access review offboarding timing", "domain": "bedrock", "hits": 0},
            {"ts": "2026-12-29T12:03:00Z", "query": "postgres replication failover split brain rehearsal", "domain": "bedrock", "hits": 0},
            # Real existing item in catalogs/security-os/entries.json -> should deduplicate!
            {"ts": "2026-12-29T12:04:00Z", "query": "anchore/grype", "hits": 0},
        ]
        rep = fr.run_frontier_radar(
            telemetry_lines=_jsonl(rows),
            os_map_path=fr.DEFAULT_OS_MAP,
            catalogs_dir=fr.DEFAULT_CATALOGS,
            strict=True,
        )
        self.assertEqual(rep["stats"]["os_systems"], 13)
        self.assertEqual(rep["stats"]["os_subdomains"], 107)
        self.assertGreater(rep["stats"]["indexed_catalog_items"], 1000)
        self.assertEqual(rep["stats"]["deduplicated_count"], 1)
        self.assertEqual(rep["deduplicated"][0]["covered_by"]["shelf"], "security-os")

        pairs = {(b["target_os"], b["target_subdomain"]) for b in rep["briefs"]}
        self.assertIn(("compliance-privacy-sovereignty-os", "residency"), pairs)
        self.assertIn(("identity-auth-secrets-os", "joiner-leaver"), pairs)
        self.assertIn(("data-storage-resilience-os", "replication-failover"), pairs)

        for brief in rep["briefs"]:
            self.assertEqual(gl_schema.errors(brief["shard"], SHARD_SCHEMA), [])
            self.assertIn(brief["tier"], ("T0", "T1", "T2"))
            self.assertTrue(brief["existing_gap_refs"][0].startswith("os-map:"))
            self.assertTrue(brief["suggested_search_terms"])


class TestDay0FromOsMap(unittest.TestCase):
    def test_day0_from_os_map_deterministic_valid_and_leak_free(self):
        r1 = fr.run_frontier_radar(from_os_map=True, top=15, strict=True)
        r2 = fr.run_frontier_radar(from_os_map=True, top=15, strict=True)

        self.assertEqual(r1["schema"], "siso.frontier-radar/1")
        self.assertEqual(r1["mode"], "from-os-map")
        self.assertEqual(r1["stats"]["os_systems"], 13)
        self.assertEqual(r1["stats"]["os_subdomains"], 107)
        self.assertEqual(r1["stats"]["emitted_briefs"], 15)
        self.assertEqual(json.dumps(r1, sort_keys=True), json.dumps(r2, sort_keys=True))

        md1 = fr.render_markdown(r1)
        md2 = fr.render_markdown(r2)
        self.assertEqual(md1, md2)
        self.assertIn("# Demand-Driven Frontier Radar", md1)

        # Monotonically non-increasing priority scores
        scores = [b["priority_score"] for b in r1["briefs"]]
        self.assertEqual(scores, sorted(scores, reverse=True))

        # Every emitted brief validates against siso.shard/1 and has zero leaks
        for brief in r1["briefs"]:
            self.assertEqual(gl_schema.errors(brief["shard"], SHARD_SCHEMA), [])
            self.assertEqual(brief["query_count"], 0)
            self.assertEqual(brief["sample_queries"], [])
            self.assertEqual(check.leaks(json.dumps(brief)), [])


class TestScrubberAndFailClosedTelemetry(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.log = Path(self.tmp.name) / "telemetry" / "misses.jsonl"

    def tearDown(self):
        self.tmp.cleanup()

    def test_record_query_miss_scrubs_home_paths_emails_tokens_ips_and_client_names(self):
        # Construct sensitive strings dynamically so neither check.py nor gitleaks flags this test file
        home_mac = "/" + "Users" + "/alice/private/app.ts"
        home_linux = "/" + "home" + "/bob/secrets.env"
        home_win = "C:\\" + "Users" + "\\charlie\\key.pem"
        email = "alice.smith" + "@" + "corp-domain.io"
        gh_tok = "ghp_" + "A" * 36
        aws_tok = "AKIA" + "1" * 16
        api_tok = "sk-" + "live-" + "Z" * 24
        priv_ip = "192.168." + "42.9"
        client_name = "NorthwindHoldings"

        rec1 = fr.record_query_miss(
            self.log,
            f"oauth revocation bug in {home_mac} contact {email} using {gh_tok} for {client_name}",
            hits=0,
            domain="bedrock",
            repo=f"org/{client_name}-portal",
            source=f"cli at {home_linux}",
            ts="2026-12-29T14:00:00Z",
            deny_terms=[client_name],
        )
        rec2 = fr.record_query_miss(
            self.log,
            f"postgres failover on {priv_ip} with {aws_tok} and {api_tok} path {home_win}",
            hits=0,
            ts="2026-12-29T14:01:00Z",
        )

        self.assertTrue(rec1["scrubbed"])
        self.assertTrue(rec2["scrubbed"])

        raw_disk = self.log.read_text(encoding="utf-8")
        lines = raw_disk.splitlines()
        self.assertEqual(len(lines), 2)

        for secret in (home_mac, home_linux, home_win, email, gh_tok, aws_tok, api_tok, priv_ip, client_name, "alice", "bob", "charlie"):
            self.assertNotIn(secret, raw_disk)

        self.assertEqual(check.leaks(raw_disk, deny=[client_name.lower()]), [])
        # Both rows must parse as valid JSON and feed cleanly into strict radar!
        rep = fr.run_frontier_radar(telemetry_lines=lines, strict=True)
        self.assertEqual(rep["stats"]["telemetry"]["unmet_queries"], 2)

    def test_record_query_miss_fails_closed_when_query_is_only_sensitive_or_strict(self):
        gh_tok = "ghp_" + "B" * 36
        home_only = "/" + "home" + "/dave/prod.key"
        email_only = "ceo" + "@" + "privatecorp.com"

        for bad in (gh_tok, home_only, email_only):
            with self.assertRaises(fr.SensitiveDataError):
                fr.record_query_miss(self.log, bad, hits=0)
        self.assertFalse(self.log.exists(), "Fail-closed error must never create telemetry file")

        # fail_on_sensitive=True blocks even mixed sensitive queries before touching disk
        with self.assertRaises(fr.SensitiveDataError):
            fr.record_query_miss(
                self.log,
                f"billing reconciliation for {email_only}",
                hits=0,
                fail_on_sensitive=True,
            )
        self.assertFalse(self.log.exists())

        # Planted fault: if post-scrub check.leaks reports a residual leak, block write before disk touch
        with patch.object(check, "leaks", return_value=[(1, "planted residual secret")]):
            with self.assertRaises(fr.SensitiveDataError):
                fr.record_query_miss(self.log, "completely benign query text", hits=0)
        self.assertFalse(self.log.exists())

        # Invalid inputs rejected
        with self.assertRaises(ValueError):
            fr.record_query_miss(self.log, "   ", hits=0)
        with self.assertRaises(ValueError):
            fr.record_query_miss(self.log, "valid query", hits=-1)
        with self.assertRaises(ValueError):
            fr.record_query_miss(self.log, "valid query", hits=True)  # type: ignore[arg-type]

    def test_strict_mode_fails_closed_on_malformed_json_and_raw_pii(self):
        with self.assertRaises(fr.StrictValidationError):
            fr.run_frontier_radar(telemetry_lines=["{broken json"], strict=True)

        with self.assertRaises(fr.StrictValidationError):
            fr.run_frontier_radar(telemetry_lines=[json.dumps(["not", "an", "object"])], strict=True)

        with self.assertRaises(fr.StrictValidationError):
            fr.run_frontier_radar(telemetry_lines=[json.dumps({"hits": 0})], strict=True)

        with self.assertRaises(fr.StrictValidationError):
            fr.run_frontier_radar(telemetry_lines=[json.dumps({"query": "missing hits"})], strict=True)

        # Raw secret in telemetry must fail closed in --strict mode
        raw_secret = "ghp_" + "C" * 36
        with self.assertRaises(fr.StrictValidationError):
            fr.run_frontier_radar(
                telemetry_lines=[json.dumps({"query": f"auth check {raw_secret}", "hits": 0})],
                strict=True,
            )


class TestCLISubprocessExitCodes(unittest.TestCase):
    def _run(self, *args: str, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [str(CLI), *args],
            input=stdin,
            capture_output=True,
            text=True,
            cwd=str(ROOT),
            check=False,
        )

    def test_cli_exit_0_json_markdown_stdin_and_out_file(self):
        # 1. Day-0 --from-os-map JSON
        p1 = self._run("--from-os-map", "--top", "5", "--json", "--strict")
        self.assertEqual(p1.returncode, 0, p1.stderr)
        data = json.loads(p1.stdout)
        self.assertEqual(data["schema"], "siso.frontier-radar/1")
        self.assertEqual(len(data["briefs"]), 5)

        # 2. Telemetry via stdin '-' with --markdown and --out
        payload = "\n".join([
            json.dumps({"ts": "2026-12-29T15:00:00Z", "query": "cross-border data residency rules", "hits": 0}),
            json.dumps({"ts": "2026-12-29T15:01:00Z", "query": "data residency transfer enforcement", "hits": 0}),
        ]) + "\n"
        with tempfile.TemporaryDirectory() as td:
            out_md = Path(td) / "radar.md"
            p2 = self._run("--telemetry", "-", "--markdown", "--strict", "--out", str(out_md), stdin=payload)
            self.assertEqual(p2.returncode, 0, p2.stderr)
            self.assertEqual(p2.stdout, "")
            md_text = out_md.read_text(encoding="utf-8")
            self.assertIn("# Demand-Driven Frontier Radar", md_text)
            self.assertIn("compliance-privacy-sovereignty-os", md_text)

    def test_cli_exit_1_on_strict_validation_failures(self):
        p_bad_json = self._run("--telemetry", "-", "--strict", stdin="{bad json\n")
        self.assertEqual(p_bad_json.returncode, 1)
        self.assertIn("strict validation error", p_bad_json.stderr)

        secret_line = json.dumps({"query": "debug " + ("ghp_" + "D" * 36), "hits": 0}) + "\n"
        p_secret = self._run("--telemetry", "-", "--strict", stdin=secret_line)
        self.assertEqual(p_secret.returncode, 1)
        self.assertIn("sensitive data", p_secret.stderr)

    def test_cli_exit_2_on_invalid_input_and_cli_errors(self):
        # Missing both --telemetry and --from-os-map
        self.assertEqual(self._run("--json").returncode, 2)
        # Nonexistent telemetry file
        self.assertEqual(self._run("--telemetry", "/nonexistent/does-not-exist.jsonl").returncode, 2)
        # Invalid --top
        self.assertEqual(self._run("--from-os-map", "--top", "0").returncode, 2)
        # Invalid --min-misses
        self.assertEqual(self._run("--from-os-map", "--min-misses", "0").returncode, 2)
        # Conflicting --json and --markdown
        self.assertEqual(self._run("--from-os-map", "--json", "--markdown").returncode, 2)
        # Corrupt os-map JSON
        with tempfile.TemporaryDirectory() as td:
            bad_map = Path(td) / "os-map.json"
            bad_map.write_text("{not json", encoding="utf-8")
            self.assertEqual(self._run("--from-os-map", "--os-map", str(bad_map)).returncode, 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
