"""Run the front-door live counter and dead-link gate tests under the Python CI suite."""
from pathlib import Path
import shutil
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[3]
CLI = ROOT / "engines/library/bin/siso-library-frontdoor.mjs"
NODE_TEST = Path(__file__).resolve().with_name("test_frontdoor.mjs")


class FrontdoorGate(unittest.TestCase):
    def test_node_planted_fault_and_symlink_suite(self):
        node = shutil.which("node")
        self.assertIsNotNone(node, "node is required to run siso-library-frontdoor tests")
        proc = subprocess.run(
            [node, "--test", str(NODE_TEST)],
            cwd=ROOT,
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + "\n" + proc.stderr)

    def test_live_readme_passes_frontdoor_check(self):
        node = shutil.which("node")
        self.assertIsNotNone(node, "node is required to run siso-library-frontdoor.mjs")
        proc = subprocess.run(
            [node, str(CLI), "--check"],
            cwd=ROOT,
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + "\n" + proc.stderr)
        self.assertIn("ok   README.md", proc.stdout)


if __name__ == "__main__":
    unittest.main()
