"""Verify the parallel stdlib test runner catches planted faults and runs every discovered test."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import run_tests  # noqa: E402

RUNNER = Path(__file__).resolve().parents[1] / "run_tests.py"
TESTS_DIR = Path(__file__).resolve().parent


def invoke_runner(*args):
    return subprocess.run(
        [sys.executable, "-B", str(RUNNER), *args],
        capture_output=True,
        text=True,
        check=False,
    )


class ParallelRunner(unittest.TestCase):
    def test_planted_failing_test_exits_nonzero(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "test_pass.py").write_text(
                "import unittest\n"
                "class PassCase(unittest.TestCase):\n"
                "    def test_ok(self):\n"
                "        self.assertEqual(2 + 2, 4)\n",
                encoding="utf-8",
            )
            (root / "test_fail.py").write_text(
                "import unittest\n"
                "class FailCase(unittest.TestCase):\n"
                "    def test_planted_fault(self):\n"
                "        self.assertEqual(1, 2, 'planted fault')\n",
                encoding="utf-8",
            )
            proc = invoke_runner("-s", str(root), "-j", "2")
            output = proc.stdout + proc.stderr
            self.assertNotEqual(proc.returncode, 0, output)
            self.assertIn("Ran 2 tests", output)
            self.assertIn("FAIL: test_fail.FailCase.test_planted_fault", output)
            self.assertIn("FAILED (failures=1)", output)

    def test_planted_error_and_broken_import_exit_nonzero(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "test_boom.py").write_text(
                "import unittest\n"
                "class Boom(unittest.TestCase):\n"
                "    def test_error(self):\n"
                "        raise RuntimeError('planted boom')\n",
                encoding="utf-8",
            )
            (root / "test_bad_import.py").write_text(
                "import definitely_missing_module_for_planted_check\n",
                encoding="utf-8",
            )
            proc = invoke_runner("-s", str(root), "-j", "2")
            output = proc.stdout + proc.stderr
            self.assertNotEqual(proc.returncode, 0, output)
            self.assertIn("Ran 2 tests", output)
            self.assertIn("ERROR:", output)
            self.assertIn("errors=2", output)

    def test_empty_suite_exits_nonzero(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = invoke_runner("-s", tmp, "-j", "2")
            output = proc.stdout + proc.stderr
            self.assertNotEqual(proc.returncode, 0, output)
            self.assertIn("ERROR:", output)

    def test_runs_all_modules_load_tests_and_isolates_worker_tmpdir(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            marker_dir = root / "markers"
            marker_dir.mkdir()
            (root / "test_alpha.py").write_text(
                "import os, tempfile, unittest\n"
                "from pathlib import Path\n"
                f"MARKERS = Path({str(marker_dir)!r})\n"
                "class Alpha(unittest.TestCase):\n"
                "    def test_tmpdir_is_isolated(self):\n"
                "        td = Path(tempfile.gettempdir())\n"
                "        self.assertTrue(td.name.startswith('gl-test-worker-'), str(td))\n"
                "        self.assertEqual(os.environ.get('TMPDIR'), str(td))\n"
                "        (MARKERS / 'alpha.ok').write_text('ok', encoding='utf-8')\n",
                encoding="utf-8",
            )
            (root / "test_dynamic.py").write_text(
                "import unittest\n"
                "from pathlib import Path\n"
                f"MARKERS = Path({str(marker_dir)!r})\n"
                "class StaticOne(unittest.TestCase):\n"
                "    def test_static(self):\n"
                "        self.assertTrue(MARKERS.is_dir())\n"
                "def load_tests(loader, tests, pattern):\n"
                "    for i in range(70):\n"
                "        def check(idx=i):\n"
                "            if idx < 0:\n"
                "                raise AssertionError(idx)\n"
                "        check.__name__ = f'dynamic_{i}'\n"
                "        tests.addTest(unittest.FunctionTestCase(check))\n"
                "    return tests\n",
                encoding="utf-8",
            )
            proc = invoke_runner("-s", str(root), "-j", "3")
            output = proc.stdout + proc.stderr
            self.assertEqual(proc.returncode, 0, output)
            self.assertIn("Ran 72 tests", output)
            self.assertIn("OK", output)
            self.assertTrue((marker_dir / "alpha.ok").is_file())

    def test_lpt_chunk_planner_covers_every_index_once(self):
        modules = [
            ("", "test_small.py", 1000, 3),
            ("", "test_heavy.py", 16000, 13),
            ("", "test_huge.py", 2400, 1711),
        ]
        chunks = run_tests.plan_chunks(modules, workers=4)
        self.assertEqual(chunks[0][1], "test_huge.py")
        covered = {}
        for _rel, filename, start, end, total in chunks:
            self.assertLess(start, end)
            self.assertLessEqual(end, total)
            covered.setdefault(filename, []).extend(range(start, end))
        self.assertEqual(sorted(covered["test_small.py"]), list(range(3)))
        self.assertEqual(sorted(covered["test_heavy.py"]), list(range(13)))
        self.assertEqual(sorted(covered["test_huge.py"]), list(range(1711)))

    def test_discovers_every_library_test_module(self):
        discovered = {name for _rel, name, _size in run_tests.discover_module_files(TESTS_DIR)}
        on_disk = {p.name for p in TESTS_DIR.glob("test_*.py")}
        self.assertEqual(discovered, on_disk)
        self.assertIn("test_run_tests.py", discovered)


if __name__ == "__main__":
    unittest.main()
