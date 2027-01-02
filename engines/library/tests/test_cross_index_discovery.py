"""Unit, integration, and planted-fault tests for cross-index discovery and ported query primitives."""
from __future__ import annotations

import copy
import io
import json
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

LIB_DIR = Path(__file__).resolve().parents[1]
ROOT = LIB_DIR.parents[1]
GQ_DIR = ROOT / "engines" / "god-questions"
for _p in (str(LIB_DIR), str(GQ_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import gq  # noqa: E402
import library  # noqa: E402
import query_primitives as qp  # noqa: E402


def _run_lib(*argv: str) -> tuple[int, str, str]:
    out = io.StringIO()
    err = io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = library.main(list(argv))
    return code, out.getvalue(), err.getvalue()


class QueryPrimitivesUnitTest(unittest.TestCase):
    def test_stemming_synonyms_and_phrasal_pairing(self) -> None:
        # Stemming equivalence
        self.assertEqual(qp.stem("caching"), qp.stem("cached"))
        self.assertEqual(qp.stem("cached"), qp.stem("cache"))
        self.assertEqual(qp.stem("policies"), qp.stem("policy"))

        # Software synonym equivalence
        self.assertEqual(qp.canon("pg"), qp.canon("postgresql"))
        self.assertEqual(qp.canon("postgres"), qp.canon("postgresql"))
        self.assertEqual(qp.canon("flaky"), qp.canon("intermittent"))
        self.assertEqual(qp.canon("licence"), qp.canon("license"))
        self.assertEqual(qp.canon("verify"), qp.canon("proof"))
        self.assertEqual(qp.canon("agent"), qp.canon("subagent"))

        # Phrasal pairing: 'logged out' -> 'logout', while 'logs in production' keeps 'logs'
        self.assertEqual(qp.spoken("user logged out unexpectedly"), ["user", "logout", "unexpectedly"])
        self.assertIn("logs", qp.spoken("check the logs in production"))
        self.assertNotIn("login", qp.spoken("check the logs in production"))

    def test_idf_coverage_known_vs_gap(self) -> None:
        df = {"postgre": 4, "rls": 2, "tenant": 5, "isolat": 3}
        full_cov = qp.idf_coverage(["postgre", "rls", "tenant"], {"postgre", "rls", "tenant", "extra"}, df, 100)
        partial_cov = qp.idf_coverage(["postgre", "rls", "tenant"], {"postgre"}, df, 100)
        zero_cov = qp.idf_coverage(["postgre", "rls"], {"unrelated"}, df, 100)

        self.assertAlmostEqual(full_cov, 1.0, places=4)
        self.assertGreaterEqual(full_cov, qp.KNOWN_COVERAGE_THRESHOLD)
        self.assertLess(partial_cov, qp.KNOWN_COVERAGE_THRESHOLD)
        self.assertEqual(zero_cov, 0.0)

    def test_superseded_question_chases_live_successor(self) -> None:
        synthetic_doc = {
            "schema": gq.SCHEMA_ID,
            "records": [
                {
                    "id": "GQ-B07-901",
                    "tier": 1,
                    "bundle": "B07-bedrock-verification-physics",
                    "domain": "sql-verification",
                    "pillar": "bedrock",
                    "tags": ["tier-1", "postgres", "sql-verification"],
                    "question": "Can legacy mock SQL validators catch Postgres RLS policy leaks?",
                    "falsifiable_test": "Run 20 tenant-escape SQL queries against mocked validator; falsified if any leak escapes.",
                    "status": "retired",
                    "times_asked": 2,
                    "problems_waiting": 0,
                    "provenance": [{"source_id": "test", "path": "test.json", "locator": "test.json#GQ-B07-901"}],
                    "resolution": {
                        "summary": "Replaced by real-PG18 savepoint RLS verifier",
                        "evidence": "docs/receipts/library-bench.json",
                        "resolved_at": "2027-01-01",
                        "superseded_by": "GQ-B07-902",
                    },
                },
                {
                    "id": "GQ-B07-902",
                    "tier": 1,
                    "bundle": "B07-bedrock-verification-physics",
                    "domain": "sql-verification",
                    "pillar": "bedrock",
                    "tags": ["tier-1", "postgres", "rls", "sql-verification"],
                    "question": "Can savepoint-pooled Postgres RLS gates verify 500 tenant policies in under 2 seconds?",
                    "falsifiable_test": "Run 500 live RLS policy checks on pooled PG; falsified if p95 exceeds 2s or any cross-tenant read succeeds.",
                    "status": "open",
                    "times_asked": 0,
                    "problems_waiting": 1,
                    "provenance": [{"source_id": "test", "path": "test.json", "locator": "test.json#GQ-B07-902"}],
                },
            ],
        }
        hits = qp.rank_cross_index_questions(
            "legacy mock SQL validators Postgres RLS",
            synthetic_doc,
            pillar_hints={"bedrock"},
            limit=2,
            compute_leverage_fn=gq.compute_leverage,
        )
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["id"], "GQ-B07-902")
        self.assertEqual(hits[0]["via"], "successor")
        self.assertEqual(hits[0]["matched_id"], "GQ-B07-901")


class CrossIndexIntegrationTest(unittest.TestCase):
    def test_search_cross_feeds_oss_people_world_and_god_questions(self) -> None:
        code, out, err = _run_lib("search", "people graph", "--limit", "3", "--gq-limit", "2", "--json")
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertEqual(payload["schema"], "great-library.cross-search/1")
        self.assertTrue(payload["known"])
        self.assertTrue(payload["by_index"]["oss_catalogs"], "expected OSS/catalog hits")
        self.assertTrue(payload["by_index"]["people_graph"], "expected People Graph hits")
        self.assertTrue(payload["by_index"]["world_graph"], "expected World Graph hits")
        self.assertTrue(payload["god_questions"], "expected open God Questions hits")
        # Every surfaced GQ must be open (since --include-testing was not set)
        for q in payload["god_questions"]:
            self.assertEqual(q["status"], "open")
            self.assertTrue(q["falsifiable_test"])

    def test_search_synonym_matching_finds_oauth_and_postgres_across_shelves(self) -> None:
        code, out, err = _run_lib("search", "oauth authentication", "--limit", "2", "--gq-limit", "2", "--json")
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertTrue(payload["by_index"]["oss_catalogs"])
        self.assertTrue(payload["by_index"]["people_graph"])
        self.assertTrue(payload["by_index"]["world_graph"])
        self.assertTrue(payload["god_questions"])

        # Human formatting renders all sections cleanly
        code_h, out_h, _ = _run_lib("search", "oauth authentication", "--limit", "2", "--gq-limit", "2")
        self.assertEqual(code_h, 0)
        self.assertIn("[OSS & Catalogs]", out_h)
        self.assertIn("[People Graph]", out_h)
        self.assertIn("[World Graph]", out_h)
        self.assertIn("[Open God Questions]", out_h)

    def test_brief_enforces_strict_token_budget(self) -> None:
        for budget in (120, 250, 400):
            with self.subTest(budget=budget):
                code, out, err = _run_lib("brief", "postgres verification", "--budget", str(budget), "--json")
                self.assertEqual(code, 0, err)
                payload = json.loads(out)
                self.assertEqual(payload["schema"], "great-library.cross-brief/1")
                self.assertLessEqual(payload["estimated_tokens"], budget)
                self.assertLessEqual(qp.estimate_tokens(payload["brief"]), budget)
                self.assertIn("Great Library brief", payload["brief"])

    def test_search_record_ask_persists_telemetry_atomically(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            idx_copy = Path(tmp) / "canonical-index.json"
            shutil.copyfile(gq.DEFAULT_INDEX, idx_copy)

            before_doc = gq.load_index(idx_copy)
            before_by_id = {r["id"]: r for r in before_doc["records"]}

            code, out, err = _run_lib(
                "search",
                "people graph",
                "--gq-limit",
                "2",
                "--record-ask",
                "--waiting",
                "--gq-index",
                str(idx_copy),
                "--json",
            )
            self.assertEqual(code, 0, err)
            payload = json.loads(out)
            recorded = payload["telemetry_recorded"]
            self.assertIsNotNone(recorded)
            qid = recorded["id"]
            self.assertEqual(recorded["times_asked"], before_by_id[qid]["times_asked"] + 1)
            self.assertEqual(recorded["problems_waiting"], before_by_id[qid]["problems_waiting"] + 1)

            after_doc = gq.load_index(idx_copy)
            after_rec = next(r for r in after_doc["records"] if r["id"] == qid)
            self.assertEqual(after_rec["times_asked"], before_by_id[qid]["times_asked"] + 1)
            self.assertEqual(after_rec["problems_waiting"], before_by_id[qid]["problems_waiting"] + 1)
            ok, errs, _ = gq.validate_index_file(idx_copy, root=ROOT, check_sources=True)
            self.assertTrue(ok, errs)


class CrossIndexPlantedFaultTest(unittest.TestCase):
    def test_planted_missing_gq_index_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "does-not-exist.json"
            code, _, err = _run_lib("search", "people graph", "--gq-index", str(missing), "--json")
            self.assertEqual(code, 1)
            self.assertIn("missing", err.lower())

    def test_planted_corrupt_gq_index_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "corrupt.json"
            bad.write_text('{"schema": "wrong/1", "records": "not-a-list"}\n', encoding="utf-8")
            code, _, err = _run_lib("brief", "postgres", "--gq-index", str(bad), "--json")
            self.assertEqual(code, 1)
            self.assertIn("corrupt", err.lower())

    def test_planted_unrelated_query_returns_honest_gap_with_zero_noise(self) -> None:
        code, out, _ = _run_lib("search", "zzzznonexistentquantumwidget9999", "--json")
        self.assertEqual(code, 1)
        payload = json.loads(out)
        self.assertFalse(payload["known"])
        self.assertEqual(payload["top_coverage"], 0.0)
        self.assertEqual(payload["catalog_hits"], [])
        self.assertEqual(payload["god_questions"], [])

    def test_planted_budget_truncation_never_exceeds_limit(self) -> None:
        huge_result = {
            "query": "distributed consensus verification",
            "known": True,
            "top_coverage": 1.0,
            "by_index": {
                "oss_catalogs": [
                    {"title": "Very Long Entry " + ("X" * 200), "where": f"catalogs/formal-verif/entries.json#item-{i}"}
                    for i in range(10)
                ],
                "people_graph": [],
                "world_graph": [],
            },
            "god_questions": [
                {
                    "id": f"GQ-B07-00{i}",
                    "pillar": "bedrock",
                    "domain": "verification",
                    "status": "open",
                    "question": "A deliberately long question " + ("word " * 80),
                    "falsifiable_test": "A deliberately long falsifier " + ("check " * 80),
                    "via": "match",
                }
                for i in range(1, 5)
            ],
            "telemetry_recorded": None,
        }
        brief = qp.format_brief_budgeted(huge_result, budget=80)
        self.assertLessEqual(qp.estimate_tokens(brief), 80)


if __name__ == "__main__":
    unittest.main()
