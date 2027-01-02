"""Unit, CLI, and planted-fault tests for the canonical God Questions engine."""
from __future__ import annotations

import copy
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
LIB_DIR = ROOT / "engines" / "library"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import gq  # noqa: E402
import library  # noqa: E402


def _sample_record(
    qid: str = "GQ-B07-901",
    *,
    tier: int = 1,
    bundle: str = "B07-bedrock-verification-physics",
    domain: str = "oracle-verification",
    pillar: str = "bedrock",
    question: str = "Can deterministic mutation checks run in under 500ms on incremental diffs?",
    falsifiable_test: str = "Run 25 planted mutants on incremental commits; falsified if median runtime exceeds 500ms or kill rate drops below 95%.",
    status: str = "open",
    times_asked: int = 0,
    problems_waiting: int = 0,
    compute_regime: str = "1x",
) -> dict:
    return {
        "id": qid,
        "tier": tier,
        "bundle": bundle,
        "domain": domain,
        "pillar": pillar,
        "tags": ["tier-1", domain, pillar],
        "question": question,
        "falsifiable_test": falsifiable_test,
        "status": status,
        "times_asked": times_asked,
        "problems_waiting": problems_waiting,
        "compute_regime": compute_regime,
        "infinite_metric": "verification_latency_ms",
        "provenance": [
            {
                "source_id": "synthetic-fixture",
                "path": "fixture/questions.jsonl",
                "locator": f"fixture/questions.jsonl#{qid}",
            }
        ],
    }


def _run_cli(*argv: str) -> tuple[int, str, str]:
    out = io.StringIO()
    err = io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = gq.main(list(argv))
    return code, out.getvalue(), err.getvalue()


class LiveCanonicalIndexTest(unittest.TestCase):
    def test_live_canonical_index_passes_strict_validation_with_zero_dropped_records(self) -> None:
        ok, errs, count = gq.validate_index_file(gq.DEFAULT_INDEX, root=ROOT, check_sources=True)
        self.assertTrue(ok, f"Live canonical index failed validation: {errs}")
        self.assertEqual(errs, [])
        # 12 Tier-0 + 797 Tier-1 + 5 Tier-2 = 814 canonical records
        self.assertEqual(count, 814)

    def test_live_query_and_next_cli_via_library_subcommand(self) -> None:
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = library.main(["gq", "next", "--pillar", "bedrock", "--json"])
        self.assertEqual(code, 0)
        payload = json.loads(buf.getvalue())
        self.assertEqual(payload["schema"], "great-library.god-questions-next/1")
        self.assertEqual(payload["count"], 1)
        rec = payload["results"][0]["record"]
        self.assertEqual(rec["pillar"], "bedrock")
        self.assertEqual(rec["status"], "open")
        self.assertTrue(rec["falsifiable_test"])

    def test_live_validate_cli_via_library_subcommand(self) -> None:
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = library.main(["gq", "validate", "--check-sources", "--json"])
        self.assertEqual(code, 0)
        payload = json.loads(buf.getvalue())
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["records"], 814)


class QueryNextTelemetryResolveTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.index_path = Path(self.tmp.name) / "canonical-index.json"
        self.doc = {
            "schema": gq.SCHEMA_ID,
            "records": [
                _sample_record(
                    "GQ-B01-001",
                    bundle="B01-architecture",
                    domain="module-boundaries",
                    pillar="architecture",
                    question="What module granularity minimizes cross-package invalidation during autonomous edits?",
                    compute_regime="10x",
                ),
                _sample_record(
                    "GQ-B07-001",
                    bundle="B07-bedrock-verification-physics",
                    domain="oracle-verification",
                    pillar="bedrock",
                    question="Can incremental AST verification prove invariant preservation in under 100ms?",
                    compute_regime="1x",
                    problems_waiting=2,
                ),
                _sample_record(
                    "GQ-B07-002",
                    bundle="B07-bedrock-verification-physics",
                    domain="oracle-verification",
                    pillar="bedrock",
                    question="How do tamper-proof grading harnesses stop reward hacking across 100 retries?",
                    compute_regime="1x",
                    status="testing",
                    problems_waiting=5,
                ),
                _sample_record(
                    "GQ-B07-003",
                    bundle="B07-bedrock-verification-physics",
                    domain="oracle-verification",
                    pillar="bedrock",
                    question="Can deterministic replay eliminate flaky integration failures across CI runners?",
                    compute_regime="100x",
                    status="open",
                    problems_waiting=0,
                ),
            ],
        }
        gq.save_index_atomic(self.doc, self.index_path, root=ROOT)

    def test_next_prioritizes_waiting_and_excludes_testing_by_default(self) -> None:
        code, out, _ = _run_cli("next", "--pillar", "bedrock", "--index", str(self.index_path), "--json")
        self.assertEqual(code, 0)
        top = json.loads(out)["results"][0]["record"]
        self.assertEqual(top["id"], "GQ-B07-001")

        # With --include-testing, GQ-B07-002 (waiting=5) outranks GQ-B07-001 (waiting=2)
        code2, out2, _ = _run_cli(
            "next", "--pillar", "bedrock", "--include-testing", "--index", str(self.index_path), "--json"
        )
        self.assertEqual(code2, 0)
        top2 = json.loads(out2)["results"][0]["record"]
        self.assertEqual(top2["id"], "GQ-B07-002")

    def test_next_record_ask_and_waiting_persists_telemetry(self) -> None:
        code, out, _ = _run_cli(
            "next", "--pillar", "architecture", "--record-ask", "--waiting", "--index", str(self.index_path), "--json"
        )
        self.assertEqual(code, 0)
        top = json.loads(out)["results"][0]["record"]
        self.assertEqual(top["id"], "GQ-B01-001")
        self.assertEqual(top["times_asked"], 1)
        self.assertEqual(top["problems_waiting"], 1)

        reloaded = gq.load_index(self.index_path)
        rec = next(r for r in reloaded["records"] if r["id"] == "GQ-B01-001")
        self.assertEqual(rec["times_asked"], 1)
        self.assertEqual(rec["problems_waiting"], 1)

    def test_record_ask_and_resolve_lifecycle(self) -> None:
        code, out, _ = _run_cli(
            "record-ask",
            "GQ-B07-003",
            "--count",
            "3",
            "--waiting-delta",
            "2",
            "--set-status",
            "testing",
            "--index",
            str(self.index_path),
            "--json",
        )
        self.assertEqual(code, 0)
        rec = json.loads(out)["record"]
        self.assertEqual(rec["times_asked"], 3)
        self.assertEqual(rec["problems_waiting"], 2)
        self.assertEqual(rec["status"], "testing")

        # Negative waiting_delta past zero must fail closed
        bad_code, _, err = _run_cli(
            "record-ask", "GQ-B07-003", "--waiting-delta", "-5", "--index", str(self.index_path)
        )
        self.assertEqual(bad_code, 1)
        self.assertIn("negative", err)

        # Resolve clears problems_waiting by default and records auditable evidence
        res_code, res_out, _ = _run_cli(
            "resolve",
            "GQ-B07-003",
            "--status",
            "answered",
            "--summary",
            "Deterministic replay reduced runner flake rate to 0% across 200 runs",
            "--evidence",
            "docs/receipts/replay-proof.json",
            "--resolved-at",
            "2027-01-01",
            "--index",
            str(self.index_path),
            "--json",
        )
        self.assertEqual(res_code, 0)
        resolved = json.loads(res_out)["record"]
        self.assertEqual(resolved["status"], "answered")
        self.assertEqual(resolved["problems_waiting"], 0)
        self.assertEqual(resolved["resolution"]["evidence"], "docs/receipts/replay-proof.json")

        # Answered question never surfaces in next
        next_code, next_out, _ = _run_cli(
            "next", "--pillar", "bedrock", "--include-testing", "--limit", "10", "--index", str(self.index_path), "--json"
        )
        self.assertEqual(next_code, 0)
        ids = [item["record"]["id"] for item in json.loads(next_out)["results"]]
        self.assertNotIn("GQ-B07-003", ids)

    def test_query_filters_and_free_text(self) -> None:
        code, out, _ = _run_cli(
            "query", "--pillar", "bedrock", "--q", "incremental AST verification", "--index", str(self.index_path), "--json"
        )
        self.assertEqual(code, 0)
        rows = json.loads(out)["records"]
        self.assertEqual(rows[0]["id"], "GQ-B07-001")


class MergeImportTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.index_path = self.dir / "canonical-index.json"
        self.base_doc = {
            "schema": gq.SCHEMA_ID,
            "records": [
                _sample_record(
                    "GQ-B01-001",
                    bundle="B01-architecture",
                    domain="architecture",
                    pillar="architecture",
                    question="What module granularity minimizes cross-package invalidation during autonomous edits?",
                    times_asked=2,
                    problems_waiting=1,
                ),
            ],
        }
        gq.save_index_atomic(self.base_doc, self.index_path, root=ROOT)

    def test_merge_import_deduplicates_preserves_provenance_and_is_idempotent(self) -> None:
        import_file = self.dir / "external-bank.jsonl"
        import_rows = [
            # 1. Duplicate by ID from another store -> merge provenance & sum telemetry
            {
                "id": "GQ-B01-001",
                "bundle": "B01-architecture",
                "sub_domain": "monorepo-physics",
                "question": "What module granularity minimizes cross-package invalidation during autonomous edits?",
                "first_falsifier": "Replay 20 PRs across three module splits and assert invalidation stays under 5%.",
                "times_asked": 3,
                "problems_waiting": 2,
            },
            # 2. Duplicate by normalized question text under a legacy alias ID -> deduplicate, preserve imported_from_id
            {
                "id": "MGQ-099",
                "frontier": "Architecture",
                "question": "  what module granularity minimizes   cross-package invalidation during autonomous edits? ",
                "falsifier": "Measure invalidation fan-out across 20 synthetic module boundary commits; falsified above 5%.",
                "times_asked": 1,
                "problems_waiting": 0,
            },
            # 3. Net-new unique record -> added cleanly without deleting existing records
            {
                "id": "MGQ-101",
                "frontier": "Post-Code Specs",
                "question": "Can schema-first codegen replace hand-written CRUD handlers with zero runtime regressions?",
                "falsifiers": [
                    "Compile 10 CRUD routes strictly from schema specs; falsified if any integration test fails.",
                    "Measure handwritten glue lines; falsified if above 50 lines.",
                ],
                "state": "measuring",
                "times_asked": 4,
                "problems_waiting": 1,
            },
        ]
        import_file.write_text("\n".join(json.dumps(r) for r in import_rows) + "\n", encoding="utf-8")

        # Dry-run does not modify disk
        dry_code, dry_out, _ = _run_cli(
            "merge-import",
            str(import_file),
            "--source-id",
            "vault-export",
            "--dry-run",
            "--index",
            str(self.index_path),
            "--json",
        )
        self.assertEqual(dry_code, 0)
        dry_report = json.loads(dry_out)
        self.assertEqual(dry_report["added"], 1)
        self.assertEqual(dry_report["merged_duplicates"], 2)
        self.assertEqual(dry_report["total_records"], 2)
        self.assertEqual(len(gq.load_index(self.index_path)["records"]), 1)

        # Real merge applies atomically
        code, out, _ = _run_cli(
            "merge-import",
            str(import_file),
            "--source-id",
            "vault-export",
            "--index",
            str(self.index_path),
            "--json",
        )
        self.assertEqual(code, 0)
        report = json.loads(out)
        self.assertEqual(report["added"], 1)
        self.assertEqual(report["merged_duplicates"], 2)
        self.assertEqual(report["total_records"], 2)

        merged_doc = gq.load_index(self.index_path)
        by_id = {r["id"]: r for r in merged_doc["records"]}
        self.assertEqual(set(by_id), {"GQ-B01-001", "MGQ-101"})
        # Telemetry summed cleanly: 2 + 3 + 1 = 6; waiting: 1 + 2 + 0 = 3
        self.assertEqual(by_id["GQ-B01-001"]["times_asked"], 6)
        self.assertEqual(by_id["GQ-B01-001"]["problems_waiting"], 3)
        # All 3 provenance sources preserved (original + GQ-B01-001 import + MGQ-099 alias)
        self.assertEqual(len(by_id["GQ-B01-001"]["provenance"]), 3)
        self.assertIn("MGQ-099", [p.get("imported_from_id") for p in by_id["GQ-B01-001"]["provenance"]])
        # Net-new record mapped state "measuring" -> "testing" and joined falsifiers list
        self.assertEqual(by_id["MGQ-101"]["status"], "testing")
        self.assertIn("Compile 10 CRUD routes", by_id["MGQ-101"]["falsifiable_test"])

        # Re-importing the exact same file is 100% idempotent (no double-counted telemetry!)
        code_again, out_again, _ = _run_cli(
            "merge-import",
            str(import_file),
            "--source-id",
            "vault-export",
            "--index",
            str(self.index_path),
            "--json",
        )
        self.assertEqual(code_again, 0)
        report_again = json.loads(out_again)
        self.assertEqual(report_again["added"], 0)
        self.assertEqual(report_again["merged_duplicates"], 0)
        self.assertEqual(report_again["unchanged_idempotent"], 3)
        reloaded = {r["id"]: r for r in gq.load_index(self.index_path)["records"]}
        self.assertEqual(reloaded["GQ-B01-001"]["times_asked"], 6)
        self.assertEqual(reloaded["GQ-B01-001"]["problems_waiting"], 3)


class PlantedFaultValidationTest(unittest.TestCase):
    def _base_doc(self) -> dict:
        return {
            "schema": gq.SCHEMA_ID,
            "records": [
                _sample_record("GQ-B07-901"),
                _sample_record(
                    "GQ-B07-902",
                    question="Can zero-copy snapshots cut agent workspace boot latency under 50ms?",
                ),
            ],
        }

    def test_planted_duplicate_id_fails(self) -> None:
        doc = self._base_doc()
        doc["records"][1]["id"] = "GQ-B07-901"
        errs = gq.validate_document(doc, root=ROOT)
        self.assertTrue(any("duplicate id" in e.lower() for e in errs), errs)

    def test_planted_duplicate_question_text_fails(self) -> None:
        doc = self._base_doc()
        doc["records"][1]["question"] = "  " + doc["records"][0]["question"].upper() + "  "
        errs = gq.validate_document(doc, root=ROOT)
        self.assertTrue(any("duplicate question" in e.lower() for e in errs), errs)

    def test_planted_missing_or_placeholder_falsifiable_test_fails(self) -> None:
        for bad_value in ("", "   ", "TBD", "N/A", "todo", "short", "1234567890123"):
            with self.subTest(bad_value=bad_value):
                doc = self._base_doc()
                doc["records"][0]["falsifiable_test"] = bad_value
                errs = gq.validate_document(doc, root=ROOT)
                self.assertTrue(errs, f"Expected failure for falsifiable_test={bad_value!r}")

        doc_missing = self._base_doc()
        del doc_missing["records"][0]["falsifiable_test"]
        errs = gq.validate_document(doc_missing, root=ROOT)
        self.assertTrue(any("falsifiable_test" in e for e in errs), errs)

    def test_planted_malformed_schema_variants_fail(self) -> None:
        mutations = [
            ("wrong schema const", lambda d: d.update(schema="wrong.schema/99")),
            ("unknown extra field", lambda d: d["records"][0].update(bogus_field=123)),
            ("invalid status", lambda d: d["records"][0].update(status="archived")),
            ("invalid pillar", lambda d: d["records"][0].update(pillar="unknown-pillar")),
            ("negative times_asked", lambda d: d["records"][0].update(times_asked=-1)),
            ("boolean problems_waiting", lambda d: d["records"][0].update(problems_waiting=True)),
            ("empty provenance", lambda d: d["records"][0].update(provenance=[])),
            ("invalid id pattern", lambda d: d["records"][0].update(id="bad id with spaces")),
            ("answered without resolution", lambda d: d["records"][0].update(status="answered")),
            (
                "open with resolution",
                lambda d: d["records"][0].update(
                    resolution={"summary": "Done", "evidence": "receipt.json", "resolved_at": "2027-01-01"}
                ),
            ),
        ]
        for label, mutate in mutations:
            with self.subTest(case=label):
                doc = copy.deepcopy(self._base_doc())
                mutate(doc)
                errs = gq.validate_document(doc, root=ROOT)
                self.assertTrue(errs, f"Planted fault '{label}' was NOT caught!")

    def test_planted_privacy_leak_fails_validation_and_import(self) -> None:
        doc = self._base_doc()
        home_leak = "/ho" + "me/alice/private-repo"
        doc["records"][0]["question"] = f"Why does {home_leak} break incremental checks?"
        errs = gq.validate_document(doc, root=ROOT)
        self.assertTrue(any("privacy" in e.lower() for e in errs), errs)

        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            idx = tdir / "idx.json"
            gq.save_index_atomic(self._base_doc(), idx, root=ROOT)
            bad_import = tdir / "leak.jsonl"
            mail_leak = "private.person" + "@corp-domain.org"
            bad_import.write_text(
                json.dumps(
                    {
                        "id": "MGQ-999",
                        "question": f"Contact {mail_leak} about internal rollout?",
                        "falsifier": "Check logs on internal server and fail if any error appears.",
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            code, _, err = _run_cli("merge-import", str(bad_import), "--index", str(idx))
            self.assertEqual(code, 1)
            self.assertIn("privacy", err.lower())
            # Original index untouched
            self.assertEqual(len(gq.load_index(idx)["records"]), 2)

    def test_planted_dropped_shelf_record_caught_by_check_sources(self) -> None:
        doc = gq.load_index(gq.DEFAULT_INDEX)
        doc["records"] = doc["records"][:-1]
        errs = gq.validate_document(doc, root=ROOT, check_sources=True)
        self.assertTrue(any("missing 1 shelf record" in e for e in errs), errs)

    def test_save_index_atomic_refuses_corrupt_doc_and_preserves_disk(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "canonical-index.json"
            good = self._base_doc()
            gq.save_index_atomic(good, path, root=ROOT)
            before = path.read_text(encoding="utf-8")

            bad = copy.deepcopy(good)
            bad["records"][1]["id"] = bad["records"][0]["id"]
            with self.assertRaises(ValueError):
                gq.save_index_atomic(bad, path, root=ROOT)
            self.assertEqual(path.read_text(encoding="utf-8"), before)


if __name__ == "__main__":
    unittest.main()
