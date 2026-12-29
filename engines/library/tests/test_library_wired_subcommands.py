"""End-to-end tests for the four engine subcommands wired into engines/library/library.py."""
from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

LIB_DIR = Path(__file__).resolve().parents[1]
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import library  # noqa: E402


def _run_cli(*argv: str) -> tuple[int, str]:
    buf = io.StringIO()
    with redirect_stdout(buf):
        code = library.main(list(argv))
    return code, buf.getvalue()


class WiredSubcommandsTest(unittest.TestCase):
    def test_hybrid_search_builds_cache_and_queries_json_and_human(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "hybrid.sqlite3"
            code, out = _run_cli("hybrid-search", "RLS", "--db", str(db), "--limit", "5", "--json")
            self.assertEqual(code, 0, out)
            self.assertTrue(db.exists())
            payload = json.loads(out)
            self.assertEqual(payload["schema"], "siso.hybrid-index/1")
            self.assertTrue(payload["results"])

            # Second call reuses the fresh cached DB and works in human mode.
            code2, out2 = _run_cli("hybrid-search", "RLS", "--db", str(db), "--limit", "3")
            self.assertEqual(code2, 0, out2)
            self.assertIn("query='RLS'", out2)

    def test_hybrid_search_no_match_returns_one(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "hybrid.sqlite3"
            code, out = _run_cli("hybrid-search", "zzzznonexistenttoken9999", "--db", str(db), "--json")
            self.assertEqual(code, 1)
            self.assertEqual(json.loads(out)["results"], [])

    def test_radar_defaults_to_os_map_json_and_markdown(self) -> None:
        code, out = _run_cli("radar", "--top", "5", "--json")
        self.assertEqual(code, 0, out)
        payload = json.loads(out)
        self.assertEqual(payload["schema"], "siso.frontier-radar/1")
        self.assertLessEqual(len(payload["briefs"]), 5)

        code_md, out_md = _run_cli("radar", "--top", "3", "--markdown")
        self.assertEqual(code_md, 0, out_md)
        self.assertIn("#", out_md)

    def test_audit_map_defaults_to_repo_snapshot_and_passes(self) -> None:
        code, out = _run_cli("audit-map", "--json")
        self.assertEqual(code, 0, out)
        payload = json.loads(out)
        self.assertEqual(payload["schema"], "siso.os-map-audit/1")
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["findings"], [])

    def test_drift_delegates_to_graft_drift(self) -> None:
        code, out = _run_cli("drift", "--as-of", "2026-12-29", "--json")
        self.assertIn(code, (0, 1))
        payload = json.loads(out)
        self.assertEqual(payload["schema"], "siso.graft-drift/1")
        self.assertIn("summary", payload)

    def test_bench_passes_all_22(self) -> None:
        spec, rows = library.bench()
        self.assertEqual(len(rows), 22)
        self.assertEqual(sum(ok for _, ok, _, _ in rows), 22)
        self.assertGreaterEqual(22, spec["pass_at"])


if __name__ == "__main__":
    unittest.main()
