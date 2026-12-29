"""Run the arena-great-library-vs-web benchmark suite and Clean-Room compiler checks under Python CI."""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[3]
ARENA_RUNNER = ROOT / "engines/arena/run_arena.mjs"
ARENA_TEST = ROOT / "engines/arena/test_arena.mjs"
ARENA_RECEIPT = ROOT / "docs/receipts/great-library-arena.json"
COMPILER = ROOT / "engines/clean-room-compiler/compile_pack.py"
COMPILER_TEST_DIR = ROOT / "engines/clean-room-compiler"


class ArenaAndCleanRoomGate(unittest.TestCase):
    def test_node_arena_unit_and_planted_fault_suite(self):
        node = shutil.which("node")
        self.assertIsNotNone(node, "node is required to run arena tests")
        proc = subprocess.run(
            [node, "--test", str(ARENA_TEST)],
            cwd=ROOT,
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + "\n" + proc.stderr)

    def test_arena_receipt_check_passes_strict_gates(self):
        node = shutil.which("node")
        self.assertIsNotNone(node)
        proc = subprocess.run(
            [node, str(ARENA_RUNNER), "--check"],
            cwd=ROOT,
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + "\n" + proc.stderr)
        self.assertIn("ok   arena-great-library-vs-web:", proc.stdout)

        receipt = json.loads(ARENA_RECEIPT.read_text(encoding="utf-8"))
        self.assertEqual(receipt["schema"], "siso.arena-receipt/1")
        self.assertEqual(receipt["counts"]["engineering_queries"], 50)
        self.assertEqual(receipt["counts"]["licence_traps"], 15)
        self.assertEqual(receipt["great_library"]["trap_rejection_rate"], 1)
        self.assertEqual(receipt["great_library"]["gpl_agpl_unlicensed_leaks"], 0)
        self.assertLess(receipt["great_library"]["latency_ms"]["p95"], 100)
        self.assertTrue(receipt["verdict"]["passed"])

    def test_clean_room_compiler_suite_and_check_pass(self):
        proc_check = subprocess.run(
            [sys.executable, "-B", str(COMPILER), "--check"],
            cwd=ROOT,
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(proc_check.returncode, 0, proc_check.stdout + "\n" + proc_check.stderr)
        self.assertIn("ok   clean-room-compiler:", proc_check.stdout)

        proc_tests = subprocess.run(
            [sys.executable, "-B", "-m", "unittest", "discover", "-s", str(COMPILER_TEST_DIR), "-p", "test_*.py"],
            cwd=ROOT,
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(proc_tests.returncode, 0, proc_tests.stdout + "\n" + proc_tests.stderr)


if __name__ == "__main__":
    unittest.main()
