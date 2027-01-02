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

import eval_gates  # noqa: E402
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
        # 12 Tier-0 + 797 Tier-1 + 5 Tier-2 + 12 Bedrock Moonshot MGQ + 19 Bedrock Stratum-06 GQ/DQ = 845
        self.assertEqual(count, 845)

    def test_live_index_contains_merged_bedrock_moonshot_and_stratum06_records(self) -> None:
        doc = gq.load_index(gq.DEFAULT_INDEX)
        by_id = {r["id"]: r for r in doc["records"]}
        for expected_id in ("MGQ-001", "MGQ-093", "MGQ-260", "GQ-002", "GQ-011", "GQ-022", "GQ-DQ-A", "GQ-DQ-B", "GQ-DQ-C"):
            self.assertIn(expected_id, by_id, f"Missing merged Bedrock record {expected_id}")
            provs = by_id[expected_id]["provenance"]
            self.assertTrue(
                any(p.get("repository") == "siso-os/siso-ecosystem" for p in provs),
                f"{expected_id} missing pinned siso-ecosystem provenance",
            )
        # Tier-2 records preserve both shelf and Bedrock registry provenance
        gq001_sources = {p["source_id"] for p in by_id["GQ-001"]["provenance"]}
        self.assertIn("siso-ecosystem", gq001_sources)
        self.assertIn("bedrock-gq-registry", gq001_sources)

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
        self.assertEqual(payload["records"], 845)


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
        # Drop an actual shelf record (Tier-0/1/2), not a trailing merged MGQ-* record.
        doc["records"] = [r for r in doc["records"] if r["id"] != "CROWN-B01"]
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


class DirectoryMergeAndEvalGatesTest(unittest.TestCase):
    def test_merge_import_directory_and_dq_normalization(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            idx_path = tdir / "canonical-index.json"
            reg_dir = tdir / "registry"
            reg_dir.mkdir()
            base_doc = {"schema": gq.SCHEMA_ID, "records": [_sample_record("GQ-001")]}
            gq.save_index_atomic(base_doc, idx_path, root=ROOT)

            (reg_dir / "GQ-099.json").write_text(
                json.dumps(
                    {
                        "id": "GQ-099",
                        "question": "Can directory-based registry imports preserve exact per-file provenance?",
                        "state": "live",
                        "falsifiers": ["Import a 2-file directory twice; falsified if counts drift or provenance drops."],
                    }
                ),
                encoding="utf-8",
            )
            (reg_dir / "DQ-X.json").write_text(
                json.dumps(
                    {
                        "id": "DQ-X",
                        "question": "Does derived-question ID normalization preserve imported_from_id cleanly?",
                        "state": "derived",
                        "falsifier": "Inspect merged record provenance; falsified if imported_from_id != DQ-X.",
                    }
                ),
                encoding="utf-8",
            )

            code, out, err = _run_cli(
                "merge-import",
                str(reg_dir),
                "--source-id",
                "reg-dir-test",
                "--source-path",
                "GOD-QUESTIONS/registry",
                "--index",
                str(idx_path),
                "--json",
            )
            self.assertEqual(code, 0, err)
            report = json.loads(out)
            self.assertEqual(report["added"], 2)
            self.assertEqual(report["total_records"], 3)

            merged = {r["id"]: r for r in gq.load_index(idx_path)["records"]}
            self.assertIn("GQ-099", merged)
            self.assertEqual(merged["GQ-099"]["status"], "testing")
            self.assertEqual(merged["GQ-099"]["provenance"][0]["path"], "GOD-QUESTIONS/registry/GQ-099.json")
            self.assertIn("GQ-DQ-X", merged)
            self.assertEqual(merged["GQ-DQ-X"]["provenance"][0]["imported_from_id"], "DQ-X")

            # Re-importing the exact directory is 100% idempotent
            code2, out2, _ = _run_cli(
                "merge-import",
                str(reg_dir),
                "--source-id",
                "reg-dir-test",
                "--source-path",
                "GOD-QUESTIONS/registry",
                "--index",
                str(idx_path),
                "--json",
            )
            self.assertEqual(code2, 0)
            self.assertEqual(json.loads(out2)["unchanged_idempotent"], 2)

    def test_calibrate_gate_accepts_strong_judge_and_rejects_natwest_trap(self) -> None:
        good_pairs = [
            {"id": f"p{i}", "humanPass": i % 2 == 0, "judgePass": i % 2 == 0, "judgeRun2Pass": i % 2 == 0}
            for i in range(80)
        ]
        good_file = {"judgeModel": "model-alpha", "promptHash": "sha256:abc123", "pairs": good_pairs}
        res_ok = eval_gates.calibrate_judge(good_file)
        self.assertTrue(res_ok["accepted"], res_ok["reasons"])
        self.assertEqual(res_ok["metrics"]["kappa"], 1.0)
        self.assertEqual(res_ok["metrics"]["mcc"], 1.0)

        # Planted NatWest trap: 100% self-consistency, near-zero human agreement
        trap_pairs = [
            {"id": f"t{i}", "humanPass": i < 40, "judgePass": (i % 2 == 0), "judgeRun2Pass": (i % 2 == 0)}
            for i in range(80)
        ]
        trap_file = {"judgeModel": "model-trap", "promptHash": "sha256:deadbeef", "pairs": trap_pairs}
        res_bad = eval_gates.calibrate_judge(trap_file)
        self.assertFalse(res_bad["accepted"])
        self.assertTrue(any("self-consistency" in r.lower() for r in res_bad["reasons"]), res_bad["reasons"])

        with tempfile.TemporaryDirectory() as tmp:
            p_good = Path(tmp) / "good.json"
            p_bad = Path(tmp) / "bad.json"
            p_good.write_text(json.dumps(good_file), encoding="utf-8")
            p_bad.write_text(json.dumps(trap_file), encoding="utf-8")
            c_ok, out_ok, _ = _run_cli("calibrate", str(p_good), "--json")
            self.assertEqual(c_ok, 0)
            self.assertTrue(json.loads(out_ok)["accepted"])
            c_bad, out_bad, _ = _run_cli("calibrate", str(p_bad), "--json")
            self.assertEqual(c_bad, 1)
            self.assertFalse(json.loads(out_bad)["accepted"])

    def test_ablate_gate_selects_cheaper_qualifying_arm_and_rejects_regression(self) -> None:
        runs = []
        for case_id in ("c1", "c2", "c3"):
            for rep in (1, 2, 3):
                runs.append({"caseId": case_id, "arm": "minimal", "replicate": rep, "passed": case_id == "c1", "tokens": 100})
                runs.append({"caseId": case_id, "arm": "domain", "replicate": rep, "passed": True, "tokens": 300})
                runs.append({"caseId": case_id, "arm": "full", "replicate": rep, "passed": True, "tokens": 900})
        res = eval_gates.ablate_skill_prose(runs)
        self.assertTrue(res["accepted"])
        self.assertEqual(res["decision"], "keep-domain")

        # Planted regression: domain fails a case minimal always passes -> falls back to full (or delete-to-minimal)
        regressed = copy.deepcopy(runs)
        for r in regressed:
            if r["caseId"] == "c1" and r["arm"] in ("domain", "full") and r["replicate"] == 1:
                r["passed"] = False
        res_reg = eval_gates.ablate_skill_prose(regressed)
        self.assertFalse(res_reg["accepted"])
        self.assertEqual(res_reg["decision"], "delete-to-minimal")
        self.assertEqual(res_reg["regressions"]["domain"], ["c1"])

        with tempfile.TemporaryDirectory() as tmp:
            rf = Path(tmp) / "runs.json"
            rf.write_text(json.dumps({"results": runs}), encoding="utf-8")
            code, out, _ = _run_cli("ablate", str(rf), "--json")
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(out)["decision"], "keep-domain")

    def test_detect_registry_conflicts_catches_duplicates_and_stale_reviews(self) -> None:
        report = eval_gates.detect_registry_conflicts(
            [
                {"id": "GQ-001", "file": "GQ-001.json", "falsifiable_test": "Concrete test criterion", "review_due_at": "2026-01-01"},
                {"id": "GQ-001", "file": "WRONG.json", "falsifiable_test": ""},
            ],
            today="2027-01-02",
        )
        self.assertFalse(report["ok"])
        kinds = {c["kind"] for c in report["conflicts"]}
        self.assertIn("duplicate-id", kinds)
        self.assertIn("filename-id-mismatch", kinds)
        warn_kinds = {w["kind"] for w in report["warnings"]}
        self.assertIn("stale-review", warn_kinds)
        self.assertIn("no-falsifier", warn_kinds)


class ExecutableFalsifiersTest(unittest.TestCase):
    EXPECTED_IDS = (
        "GQ-B07-013",
        "GQ-DQ-B",
        "GQ-DQ-C",
        "GQ-B07-006",
        "MGQ-231",
        "GQ-B01-044",
        "GQ-B01-038",
        "GQ-B05-020",
        "GQ-B05-022",
        "GQ-B04-043",
    )

    def test_probes_catalog_and_suite_all_hold_deterministically(self) -> None:
        code_list, out_list, err_list = _run_cli("probes", "--json")
        self.assertEqual(code_list, 0, err_list)
        listed = json.loads(out_list)
        self.assertEqual(listed["count"], 10)
        self.assertEqual(tuple(p["question_id"] for p in listed["probes"]), self.EXPECTED_IDS)

        code_all, out_all, err_all = _run_cli("probe", "--all", "--json")
        self.assertEqual(code_all, 0, err_all)
        suite = json.loads(out_all)
        self.assertEqual(suite["schema"], "great-library.god-questions-probe-suite/1")
        self.assertEqual(suite["total"], 10)
        self.assertEqual(suite["held"], 10)
        self.assertEqual(suite["falsified"], 0)
        self.assertEqual(suite["blocked"], 0)

        # Verify each upgraded record in canonical-index.json carries matching executable_falsifier binding
        doc = gq.load_index(gq.DEFAULT_INDEX)
        by_id = {r["id"]: r for r in doc["records"]}
        for qid in self.EXPECTED_IDS:
            rec = by_id[qid]
            self.assertEqual(rec["status"], "testing")
            self.assertIn("executable-falsifier", rec["tags"])
            self.assertIsInstance(rec.get("executable_falsifier"), dict)
            self.assertEqual(rec["executable_falsifier"]["catalog_ref"], f"catalogs/god-questions/executable-falsifiers.json#{qid}")

    def test_each_probe_exits_0_1_and_2_deterministically_on_control_fault_and_invalid_inputs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)

            def _write(name: str, payload: object) -> Path:
                p = tdir / name
                p.write_text(json.dumps(payload), encoding="utf-8")
                return p

            # 1. GQ-B07-013 canary-rejection-gate
            f1 = _write("f1.json", {"validator_mode": "degraded-noop"})
            b1 = _write("b1.json", {"validator_mode": "bogus"})

            # 2. GQ-DQ-B git-byte-boundary
            art_file = tdir / "artifact.bin"
            art_file.write_bytes(b"deterministic-payload")
            f2 = _write(
                "f2.json",
                {
                    "blobs": [{"path": "huge.bin", "size_bytes": 70 * 1024 * 1024}],
                    "artifacts": [{"id": "a1", "path": str(art_file), "sha256": "0" * 64}],
                },
            )
            b2 = _write("b2.json", {"blobs": [], "artifacts": [{"id": "missing", "path": str(tdir / "nope.bin"), "sha256": "0" * 64}]})

            # 3. GQ-DQ-C claim-rederivation
            src_json = _write("src.json", {"items": [1, 2, 3]})
            f3 = _write("f3.json", {"claims": [{"name": "inflated", "reported": 99, "source_path": str(src_json), "kind": "json_len", "key": "items"}]})
            b3 = _write("b3.json", {"claims": [{"name": "missing", "reported": 1, "source_path": str(tdir / "missing.json"), "kind": "json_len"}]})

            # 4. GQ-B07-006 fail-fast-gate-scheduler (adversarial trace where only slow first gate fails)
            f4 = _write(
                "f4.json",
                {
                    "commits": [
                        {
                            "commit_id": f"adv-{i}",
                            "gates": [
                                {"name": "slow", "latency_ms": 1000.0, "failed": True},
                                {"name": "fast", "latency_ms": 10.0, "failed": False},
                            ],
                        }
                        for i in range(12)
                    ]
                },
            )
            b4 = _write("b4.json", {"commits": []})

            # 5. MGQ-231 cryptographic-reality-ledger (tampered chain -> exit 1; missing key rotation -> exit 2)
            import falsifiers as fmod

            tampered_ledger = fmod._build_default_reality_ledger(20)
            tampered_ledger["events"][5]["payload"]["revision"] = 777777
            f5 = _write("f5.json", tampered_ledger)
            b5 = _write("b5.json", {"events": [], "keys": {}})

            # 6. GQ-B01-044 ledger-webhook-arbitration (planted silent overwrite on contradiction -> exit 1; too few -> exit 2)
            bad_pairs = fmod._default_arbitration_pairs()[:20]
            contra_id = next(p["id"] for p in bad_pairs if p["is_true_contradiction"])
            f6 = _write("f6.json", {"pairs": bad_pairs, "decision_override": {contra_id: "auto-advance-webhook"}})
            b6 = _write("b6.json", {"pairs": bad_pairs[:3]})

            # 7. GQ-B01-038 tenant-quota-backpressure (disabled admission -> exit 1; bad weights -> exit 2)
            bad_wl = fmod._default_tenant_quota_workload()
            bad_wl["admission_mode"] = "disabled"
            f7 = _write("f7.json", bad_wl)
            b7 = _write("b7.json", {"weights": {"isolate_ms": -1}, "tenants": {}, "events": []})

            # 8. GQ-B05-020 turn0-zero-sum-budget (uncompensated token growth -> exit 1; malformed -> exit 2)
            f8 = _write(
                "f8.json",
                {
                    "cap_tokens": 1024,
                    "baseline_surfaces": {"agents_md": 500, "skills": 200},
                    "proposed_surfaces": {"agents_md": 500, "skills": 260},
                },
            )
            b8 = _write("b8.json", {"cap_tokens": 1024})

            # 9. GQ-B05-022 output-compression-fidelity (naive truncator drops exit code & signals -> exit 1; empty -> exit 2)
            f9 = _write("f9.json", {"compressor_mode": "naive-truncate", "fixtures": fmod._default_failure_fixtures()[:12]})
            b9 = _write("b9.json", {"fixtures": []})

            # 10. GQ-B04-043 retry-spiral-early-abort (undetectable spirals -> exit 1; too few -> exit 2)
            evasive_trajs = []
            for i in range(6):
                evasive_trajs.append(
                    {
                        "id": f"sp-{i}",
                        "is_spiral": True,
                        "turns": [
                            {"turn": 1, "error_trace": f"unique_alpha_{i}", "tests_passed": 1, "diff_hash": f"d1-{i}", "tokens": 2000},
                            {"turn": 2, "error_trace": f"distinct_beta_{i}", "tests_passed": 2, "diff_hash": f"d2-{i}", "tokens": 3000},
                            {"turn": 3, "error_trace": f"unrelated_gamma_{i}", "tests_passed": 3, "diff_hash": f"d3-{i}", "tokens": 4000},
                        ],
                    }
                )
                evasive_trajs.append(
                    {
                        "id": f"cv-{i}",
                        "is_spiral": False,
                        "turns": [
                            {"turn": 1, "error_trace": f"err_one_{i}", "tests_passed": 1, "diff_hash": f"c1-{i}", "tokens": 2000},
                            {"turn": 2, "error_trace": f"err_two_{i}", "tests_passed": 4, "diff_hash": f"c2-{i}", "tokens": 2500},
                        ],
                    }
                )
            f10 = _write("f10.json", {"trajectories": evasive_trajs})
            b10 = _write("b10.json", {"trajectories": evasive_trajs[:2]})

            cases = [
                ("GQ-B07-013", f1, b1),
                ("GQ-DQ-B", f2, b2),
                ("GQ-DQ-C", f3, b3),
                ("GQ-B07-006", f4, b4),
                ("MGQ-231", f5, b5),
                ("GQ-B01-044", f6, b6),
                ("GQ-B01-038", f7, b7),
                ("GQ-B05-020", f8, b8),
                ("GQ-B05-022", f9, b9),
                ("GQ-B04-043", f10, b10),
            ]
            for qid, fault_path, blocked_path in cases:
                with self.subTest(question_id=qid):
                    c0, o0, _ = _run_cli("probe", qid, "--json")
                    self.assertEqual(c0, 0, o0)
                    self.assertEqual(json.loads(o0)["verdict"], "held")

                    c1, o1, _ = _run_cli("probe", qid, "--input", str(fault_path), "--json")
                    self.assertEqual(c1, 1, o1)
                    self.assertEqual(json.loads(o1)["verdict"], "falsified")

                    c2, o2, _ = _run_cli("probe", qid, "--input", str(blocked_path), "--json")
                    self.assertEqual(c2, 2, o2)
                    self.assertEqual(json.loads(o2)["verdict"], "blocked")

    def test_validate_falsifiers_catalog_catches_planted_dangling_probe_and_mismatch(self) -> None:
        doc = gq.load_index(gq.DEFAULT_INDEX)
        by_id = {r["id"]: r for r in doc["records"]}
        f_doc = json.loads((ROOT / gq.DEFAULT_FALSIFIERS_REL).read_text(encoding="utf-8"))
        self.assertEqual(gq.validate_falsifiers_catalog(f_doc, records_by_id=by_id, root=ROOT), [])

        # Planted unregistered probe_id
        bad_reg = copy.deepcopy(f_doc)
        bad_reg["probes"][0]["probe_id"] = "nonexistent-probe"
        errs_reg = gq.validate_falsifiers_catalog(bad_reg, records_by_id=by_id, root=ROOT)
        self.assertTrue(any("not implemented" in e for e in errs_reg), errs_reg)

        # Planted binding mismatch in canonical index
        bad_by_id = copy.deepcopy(by_id)
        del bad_by_id["GQ-B07-013"]["executable_falsifier"]
        errs_bind = gq.validate_falsifiers_catalog(f_doc, records_by_id=bad_by_id, root=ROOT)
        self.assertTrue(any("missing executable_falsifier binding" in e for e in errs_bind), errs_bind)

        # Planted privacy leak in executable-falsifiers spec
        bad_priv = copy.deepcopy(f_doc)
        bad_priv["probes"][0]["spec"] = "Check " + "/ho" + "me/alice/private-repo/logs deterministically across fixtures."
        errs_priv = gq.validate_falsifiers_catalog(bad_priv, records_by_id=by_id, root=ROOT)
        self.assertTrue(any("privacy" in e.lower() for e in errs_priv), errs_priv)

    def test_unknown_probe_target_exits_2(self) -> None:
        code, out, _ = _run_cli("probe", "GQ-DOES-NOT-EXIST", "--json")
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(out)["verdict"], "blocked")


if __name__ == "__main__":
    unittest.main()
