#!/usr/bin/env python3
"""Unit and planted-fault tests for engines/library/hybrid_index.py."""
from __future__ import annotations

import io
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import hybrid_index as hi  # noqa: E402


def _write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def _make_synthetic_repo(base: Path) -> Path:
    """Create a minimal synthetic Great Library tree for controlled planted tests."""
    _write_json(
        base / "schemas" / "licence-allowlist.json",
        {
            "allowed": ["MIT", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "ISC", "0BSD", "CC0-1.0"],
            "reference_only_spdx": ["MPL-2.0"],
        },
    )
    _write_json(
        base / "catalogs" / "security-os" / "manifest.json",
        {
            "schema": "great-library.shelf/1",
            "id": "security-os",
            "title": "Security OS",
            "what": "Security controls and primitives.",
            "state": "held-here",
            "licence": "MIT",
            "ships_to_clients": False,
            "entries": 2,
            "unit": "entries",
            "sources": ["great-library"],
            "pii_audit": "pass",
        },
    )
    _write_json(
        base / "catalogs" / "security-os" / "entries.json",
        {
            "shelf": "security-os",
            "entries": [
                {
                    "id": "security-os/loose-mentions",
                    "shelf": "security-os",
                    "title": "General Architecture Notes on Networking",
                    "summary": (
                        "Mentions ZetaGateToken repeatedly: ZetaGateToken ZetaGateToken ZetaGateToken "
                        "ZetaGateToken ZetaGateToken ZetaGateToken ZetaGateToken ZetaGateToken."
                    ),
                    "tags": ["networking"],
                    "citation": {
                        "url": "https://github.com/example/network-notes",
                        "licence": "MIT",
                        "commit": "1111111111111111111111111111111111111111",
                        "retrieved_at": "2026-12-28",
                    },
                },
                {
                    "id": "ZetaGateToken",
                    "shelf": "security-os",
                    "title": "Exact Symbol Primitive",
                    "summary": "Canonical implementation of the token gate.",
                    "tags": ["token-gate"],
                    "citation": {
                        "url": "https://github.com/example/zetagate",
                        "licence": "Apache-2.0",
                        "commit": "2222222222222222222222222222222222222222",
                        "retrieved_at": "2026-12-28",
                    },
                },
            ],
        },
    )
    _write_json(
        base / "catalogs" / "finops-money-os" / "manifest.json",
        {
            "schema": "great-library.shelf/1",
            "id": "finops-money-os",
            "title": "FinOps & Money OS",
            "what": "Ledgers and payment rails including VietQR and double-entry accounting.",
            "state": "held-here",
            "licence": "MIT",
            "ships_to_clients": False,
            "entries": 1,
            "unit": "entries",
            "sources": ["great-library"],
            "pii_audit": "pass",
        },
    )
    _write_json(
        base / "catalogs" / "finops-money-os" / "index.json",
        {
            "schema": "great-library.os-research-shelf/1",
            "shelf": "finops-money-os",
            "enterprise_os": "finops-billing-money-os",
            "licence": "MIT",
            "permissive_oss_repos": [
                {
                    "id": "fmo-vietqr-ledger",
                    "repo": "example/vietqr-ledger",
                    "url": "https://github.com/example/vietqr-ledger",
                    "licence": "Apache-2.0",
                    "commit": "3333333333333333333333333333333333333333",
                    "category": "vietqr-payments",
                    "what": "VietQR payment reconciliation and accounting ledger.",
                    "why_10x": "Zero-fee QR settlement verification.",
                    "siso_domain": "agency-os",
                }
            ],
            "standards_and_papers": [],
            "public_thinkers": [],
            "engineering_blueprints": [],
        },
    )
    _write_json(
        base / "catalogs" / "software-hub" / "manifest.json",
        {
            "schema": "great-library.shelf/1",
            "id": "software-hub",
            "title": "Software Hub",
            "what": "Pointer-only catalog outside the strict permissive fence.",
            "state": "pointer",
            "licence": "CC-BY-4.0",
            "ships_to_clients": False,
            "entries": 0,
            "unit": "products copied here",
            "sources": ["software-killers"],
            "pii_audit": "not-applicable",
            "pointer": {
                "url": "https://github.com/example/software-killers",
                "commit": "4444444444444444444444444444444444444444",
                "licence": "CC-BY-4.0",
                "why": "CC-BY-4.0 stays pointer-only.",
            },
        },
    )
    return base


class HybridIndexLiveTests(unittest.TestCase):
    """Tests against the real siso-os/great-library repository."""

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmpdir = tempfile.TemporaryDirectory()
        cls.db_path = Path(cls._tmpdir.name) / "live-hybrid.sqlite3"
        cls.build_result = hi.build_index(ROOT, cls.db_path, force=True)

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmpdir.cleanup()

    def test_live_build_covers_all_shelves_and_shards(self) -> None:
        res = self.build_result
        self.assertEqual(res["schema"], "siso.hybrid-index/1")
        self.assertTrue(res["rebuilt"])
        self.assertGreaterEqual(res["shelf_count"], 24)
        self.assertGreaterEqual(res["shard_count"], 189)
        self.assertGreater(res["doc_count"], 2000)
        self.assertEqual(len(res["source_hash"]), 64)

        stats = hi.index_stats(self.db_path, deep=True)
        self.assertEqual(stats["doc_count"], res["doc_count"])
        self.assertEqual(stats["shelf_count"], res["shelf_count"])
        self.assertIn("os-coverage-map", stats["by_shelf"])
        self.assertIn("frontier-patterns", stats["by_shelf"])
        self.assertIn("finops-money-os", stats["by_shelf"])
        self.assertIn("security-os", stats["by_shelf"])

    def test_unchanged_catalogs_skip_rebuild(self) -> None:
        res = hi.build_index(ROOT, self.db_path, force=False)
        self.assertFalse(res["rebuilt"])
        self.assertEqual(res["skipped_reason"], "source_hash_unchanged")
        self.assertEqual(res["source_hash"], self.build_result["source_hash"])
        self.assertEqual(res["doc_count"], self.build_result["doc_count"])

    def test_live_queries_return_relevant_hits_under_100ms(self) -> None:
        expectations = {
            "RLS": ("rls", "row"),
            "webhook": ("webhook",),
            "SLSA": ("slsa",),
            "tmpfs": ("tmpfs",),
            "accounting": ("accounting", "ledger"),
        }
        for query, expected_substrings in expectations.items():
            res = hi.query_index(self.db_path, query, limit=5)
            self.assertEqual(res["schema"], "siso.hybrid-index/1")
            self.assertLess(res["elapsed_ms"], 100.0, f"query {query!r} took {res['elapsed_ms']}ms")
            self.assertTrue(res["results"], f"expected hits for {query!r}")
            top = res["results"][0]
            for field in ("shelf", "id", "title", "spdx", "repo", "sha", "score", "matched_on"):
                self.assertIn(field, top)
            blob = f"{top['id']} {top['title']} {top['shelf']}".lower()
            self.assertTrue(
                any(sub in blob for sub in expected_substrings),
                f"top hit for {query!r} was {top['id']!r} ({top['title']!r})",
            )
            self.assertTrue(top["permissive"])

    def test_exact_repo_slug_provenance(self) -> None:
        res = hi.query_index(self.db_path, "tigerbeetle/tigerbeetle", limit=5)
        self.assertTrue(res["results"])
        top = res["results"][0]
        self.assertEqual(top["repo"], "tigerbeetle/tigerbeetle")
        self.assertEqual(top["spdx"], "Apache-2.0")
        self.assertTrue(top["sha"])
        self.assertIn("exact_repo", top["matched_on"])

    def test_os_domain_and_spdx_filters(self) -> None:
        res_os = hi.query_index(self.db_path, "ledger", os_domain="finops-billing-money-os", limit=10)
        self.assertTrue(res_os["results"])
        for row in res_os["results"]:
            self.assertEqual(row["os_domain"], "finops-billing-money-os")

        res_spdx = hi.query_index(self.db_path, "ledger", spdx="Apache-2.0", limit=10)
        self.assertTrue(res_spdx["results"])
        for row in res_spdx["results"]:
            self.assertEqual(row["spdx"], "Apache-2.0")

    def test_permissive_filter_excludes_pointer_non_permissive(self) -> None:
        default_res = hi.query_index(self.db_path, "software-hub", limit=10, permissive_only=True)
        for row in default_res["results"]:
            self.assertTrue(row["permissive"])
            self.assertNotEqual(row["spdx"], "CC-BY-4.0")

        all_res = hi.query_index(self.db_path, "software-hub", limit=10, permissive_only=False)
        self.assertTrue(any(r["shelf"] == "software-hub" and r["spdx"] == "CC-BY-4.0" for r in all_res["results"]))

    def test_deterministic_ordering(self) -> None:
        r1 = hi.query_index(self.db_path, "RLS", limit=10)["results"]
        r2 = hi.query_index(self.db_path, "RLS", limit=10)["results"]
        self.assertEqual(r1, r2)


class HybridIndexPlantedFaultTests(unittest.TestCase):
    """Planted-fault and fail-closed unit tests on isolated synthetic repos."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp_path = Path(self._tmp.name)
        self.repo = _make_synthetic_repo(self.tmp_path / "repo")
        self.db_path = self.tmp_path / "idx.sqlite3"
        hi.build_index(self.repo, self.db_path, force=True)

    def test_exact_symbol_boost_beats_loose_text_mentions(self) -> None:
        res = hi.query_index(self.db_path, "ZetaGateToken", limit=5)
        self.assertGreaterEqual(len(res["results"]), 2)
        first, second = res["results"][0], res["results"][1]
        self.assertEqual(first["id"], "ZetaGateToken")
        self.assertEqual(second["id"], "security-os/loose-mentions")
        self.assertGreater(first["symbol_boost"], second["symbol_boost"])
        self.assertIn("exact_id", first["matched_on"])

    def test_vietqr_query_and_permissive_filter(self) -> None:
        res = hi.query_index(self.db_path, "VietQR", os_domain="finops-billing-money-os", limit=5)
        self.assertTrue(res["results"])
        self.assertEqual(res["results"][0]["id"], "fmo-vietqr-ledger")
        self.assertEqual(res["results"][0]["repo"], "example/vietqr-ledger")

    def test_corrupt_db_garbage_fails_closed(self) -> None:
        bad_db = self.tmp_path / "garbage.sqlite3"
        bad_db.write_bytes(b"NOT A VALID SQLITE DATABASE AT ALL" * 10)
        with self.assertRaises(hi.CorruptIndexError):
            hi.query_index(bad_db, "VietQR")
        with self.assertRaises(hi.CorruptIndexError):
            hi.index_stats(bad_db)
        with self.assertRaises(hi.CorruptIndexError):
            hi.build_index(self.repo, bad_db, force=False)
        # Explicit --force can atomically recover
        rebuilt = hi.build_index(self.repo, bad_db, force=True)
        self.assertTrue(rebuilt["rebuilt"])

    def test_schema_mismatch_fails_closed(self) -> None:
        conn = sqlite3.connect(str(self.db_path))
        try:
            with conn:
                conn.execute("UPDATE meta SET value = '999' WHERE key = 'schema_version'")
        finally:
            conn.close()
        with self.assertRaises(hi.CorruptIndexError):
            hi.query_index(self.db_path, "VietQR")

    def test_doc_count_tamper_fails_closed(self) -> None:
        conn = sqlite3.connect(str(self.db_path))
        try:
            with conn:
                conn.execute("UPDATE meta SET value = '99999' WHERE key = 'doc_count'")
        finally:
            conn.close()
        with self.assertRaises(hi.CorruptIndexError):
            hi.query_index(self.db_path, "VietQR")

    def test_missing_table_fails_closed(self) -> None:
        conn = sqlite3.connect(str(self.db_path))
        try:
            with conn:
                conn.execute("DROP TABLE doc_symbols")
        finally:
            conn.close()
        with self.assertRaises(hi.CorruptIndexError):
            hi.query_index(self.db_path, "VietQR")

    def test_cli_exit_codes_0_1_2(self) -> None:
        out = io.StringIO()
        err = io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc_build = hi.main(["build", "--root", str(self.repo), "--db", str(self.db_path), "--json"])
        self.assertEqual(rc_build, 0)
        parsed = json.loads(out.getvalue())
        self.assertEqual(parsed["schema"], "siso.hybrid-index/1")
        self.assertFalse(parsed["rebuilt"])

        out2, err2 = io.StringIO(), io.StringIO()
        with redirect_stdout(out2), redirect_stderr(err2):
            rc_query = hi.main(["query", "ZetaGateToken", "--db", str(self.db_path), "--json"])
        self.assertEqual(rc_query, 0)
        self.assertEqual(json.loads(out2.getvalue())["results"][0]["id"], "ZetaGateToken")

        # Exit 1 on missing/corrupt DB
        missing_db = self.tmp_path / "does-not-exist.sqlite3"
        out3, err3 = io.StringIO(), io.StringIO()
        with redirect_stdout(out3), redirect_stderr(err3):
            rc_missing = hi.main(["stats", "--db", str(missing_db), "--json"])
        self.assertEqual(rc_missing, 1)

        # Exit 2 on invalid empty query
        out4, err4 = io.StringIO(), io.StringIO()
        with redirect_stdout(out4), redirect_stderr(err4):
            rc_invalid = hi.main(["query", "   ", "--db", str(self.db_path), "--json"])
        self.assertEqual(rc_invalid, 2)


if __name__ == "__main__":
    unittest.main()
