"""Exercise the real discovery index and the newcomer benchmark offline."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import library  # noqa: E402


class Discovery(unittest.TestCase):
    def test_ui_source_finds_notice_in_first_five(self):
        spec = json.loads((library.ROOT / "schemas/discovery-benchmark.json").read_text())
        question = next(q for q in spec["questions"] if q["id"] == "ui-source")
        hits = library.find(question["ask"], limit=5)
        self.assertIn("catalogs/ui-hub/NOTICE", [where for where, _ in hits])

    def test_all_twenty_questions_reach_their_answers(self):
        _, rows = library.bench()
        self.assertEqual(len(rows), 20)
        self.assertEqual([qid for qid, ok, _, _ in rows if not ok], [])


def load_tests(loader, tests, pattern):
    """Each individually addressable entry should be findable by its own title."""
    index = library.search_index(library.ROOT)
    for where, title, _ in index[0]:
        if "#" not in where:
            continue

        def find_by_title(where=where, title=title):
            hits = library.find(title, limit=5, index=index)
            if (where, title) not in hits:
                raise AssertionError(f"{where} missing for {title!r}: {hits}")

        find_by_title.__name__ = f"find_by_title({where})"
        tests.addTest(unittest.FunctionTestCase(find_by_title))
    return tests
