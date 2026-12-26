import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from many import many  # noqa: E402

RED = "import sys; sys.stderr.write('FAIL: test_x (a.B)\\nboom\\n'); sys.exit(1)"


class Many(unittest.TestCase):
    def test_counts_every_red_run_and_names_the_test(self):
        red, fell, first = many(4, 2, [sys.executable, "-c", RED])
        self.assertEqual((red, dict(fell)), (4, {"test_x": 4}))
        self.assertIn("boom", first["test_x"])

    def test_green_runs_are_not_red(self):
        self.assertEqual(many(3, 3, [sys.executable, "-c", "pass"])[0], 0)
