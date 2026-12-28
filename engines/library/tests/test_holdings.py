import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import holdings  # noqa: E402


class Holdings(unittest.TestCase):
    def test_dead_links_are_named(self):
        with tempfile.TemporaryDirectory() as folder:
            page = Path(folder, "README.md")
            Path(folder, "here.md").write_text("x")
            page.write_text('[a](here.md) [b](gone.md) <a href="https://example.com/no">c</a>')
            self.assertEqual(holdings.dead_links(page, online=lambda url: False), ["gone.md", "https://example.com/no"])

    def test_only_the_marked_block_changes(self):
        text = f"top\n{holdings.START}\nold\n{holdings.END}\nbottom\n"
        self.assertEqual(holdings.rewrite(text, "new"), f"top\n{holdings.START}\nnew\n{holdings.END}\nbottom\n")
        with self.assertRaises(ValueError):
            holdings.rewrite("no markers", "new")

    def test_an_empty_count_stops_the_run(self):
        with self.assertRaises(ValueError):
            holdings.table([("x", "X", "what", "https://example.com", lambda s: "")], "2026-01-01")


if __name__ == "__main__":
    unittest.main()
