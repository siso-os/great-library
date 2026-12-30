"""Synthetic tests for claims.god_rank."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from claims import god_rank


RULE = {
    "weights": {"quality": 45, "depth": 20, "authority": 20, "ours": 15},
    "depth": {"full_marks_items": 200},
    "authority": {"full_marks_votes": 100, "strong_vote": 2},
    "ours": {"tier": {"S": 1.0, "A": 0.7, "B": 0.4, "C": 0.2}},
    "thin": {"items": 50},
}


def _lines(rows):
    return "".join(json.dumps(r) + "\n" for r in rows)


class TestGodRank(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="god-rank-")
        self.addCleanup(self.tmp.cleanup)
        self.d = Path(self.tmp.name)
        for sub in ("watchlist", "graph"):
            (self.d / sub).mkdir()
        (self.d / "watchlist/god_source.json").write_text(json.dumps(RULE))
        (self.d / "watchlist/ratings.json").write_text(json.dumps({"people": {"rated": [{"tier": "S"}, {"tier": "B"}]}}))
        (self.d / "graph/people.jsonl").write_text("")
        (self.d / "graph/authority.jsonl").write_text(_lines([{"slug": "famous", "named_by": 300, "strong": 0}]))

    def ranked(self, *rows):
        (self.d / "graph/signal.jsonl").write_text(_lines(rows))
        return {r["slug"]: r for r in god_rank.rank(self.d)}

    @staticmethod
    def person(slug, best200, n=1000, useful=200, kind="person"):
        return {"slug": slug, "kind": kind, "best200": best200, "talks": {"n": n, "useful": useful}}

    def test_noise_costs_nothing(self):
        r = self.ranked(self.person("quiet", 0.8, 300), self.person("noisy", 0.8, 20000))
        self.assertEqual(r["quiet"]["evidence_score"], r["noisy"]["evidence_score"])

    def test_fame_alone_does_not_win(self):
        r = self.ranked(self.person("famous", 0.1), self.person("useful", 0.8))
        self.assertLess(r["useful"]["rank"], r["famous"]["rank"])

    def test_thin_flag_and_person_filter(self):
        r = self.ranked(
            self.person("new", 0.1, 40, 20),
            self.person("proven", 0.8),
            self.person("a-show", 1.0, kind="show"),
            self.person("host", 0.5, kind="host"),
        )
        self.assertTrue(r["new"]["thin"])
        self.assertFalse(r["proven"]["thin"])
        self.assertNotIn("a-show", r)
        self.assertTrue(r["host"]["host"])

    def test_owner_rating_is_separable(self):
        r = self.ranked(self.person("rated", 0.5), self.person("better", 0.6))
        self.assertLess(r["rated"]["rank"], r["better"]["rank"])
        self.assertLess(r["better"]["evidence_rank"], r["rated"]["evidence_rank"])
        self.assertEqual(r["rated"]["tier"], "S")


if __name__ == "__main__":
    unittest.main()
