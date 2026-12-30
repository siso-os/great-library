"""Synthetic tests for claims.rank."""
from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from claims import rank


TODAY = date(2026, 11, 28)
RANKING_RULE = {
    "weight": {"base": 1.0, "per_rating_point": 0.1, "per_other_point": 0.02, "other_cap": 45},
    "importance": {"per_step": 0.25},
    "no_decay": {"lanes": ["business"], "primary_topics": ["business"], "areas": []},
    "half_life_days": {"prediction": 180, "position": 180, "advice": 540, "edge_case": 365, "experience": 365, "fact": 365, "default": 180},
}


def _claim(who, days_ago, kind="prediction", imp=3, topic="models", tags=("open-weights",)):
    return {
        "speaker": who,
        "person": who,
        "kind": kind,
        "importance": imp,
        "primary_topic": topic,
        "topics": list(tags),
        "date": (TODAY - timedelta(days=days_ago)).isoformat(),
    }


class TestRank(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="rank-fixture-")
        self.addCleanup(self.tmp.cleanup)
        d = Path(self.tmp.name)
        (d / "watchlist").mkdir()
        (d / "graph").mkdir()
        (d / "watchlist/ranking.json").write_text(json.dumps(RANKING_RULE))
        (d / "watchlist/ratings.json").write_text(json.dumps({
            "areas": {
                "model-training": {"keywords": ["open-weights", "training"]},
                "offers": {"keywords": ["pricing", "offer"]},
            },
            "people": {
                "rated-s": [{"area": "model-training", "tier": "S"}],
                "biz-s": [{"area": "offers", "tier": "S"}],
            },
        }))
        (d / "watchlist/links.json").write_text(json.dumps({}))
        rows = [
            {"slug": "rated-s", "parts": {"rating": 12, "sources": 0, "claims": 0}},
            {"slug": "loud-unrated", "parts": {"rating": 0, "sources": 30, "claims": 15, "feeds": 8, "learned_from": 9}},
            {"slug": "biz-s", "parts": {"rating": 12}},
        ]
        (d / "graph/weights.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
        self.repo = str(d)

    def s(self, c, **kw):
        return rank.score(c, TODAY, repo=self.repo, **kw)["score"]

    def test_rated_recent_beats_unrated_old(self):
        for kind in ("prediction", "position", "advice", "edge_case", "experience", "fact"):
            self.assertGreater(self.s(_claim("rated-s", 30, kind)), self.s(_claim("loud-unrated", 548, kind)), kind)

    def test_no_decay_and_half_lives(self):
        biz = _claim("biz-s", 548, "advice", topic="business", tags=("pricing",))
        ai_price = _claim("biz-s", 548, "position", topic="products", tags=("pricing",))
        self.assertEqual(rank.score(biz, TODAY, repo=self.repo)["half_life"], None)
        self.assertEqual(rank.score(ai_price, TODAY, repo=self.repo)["half_life"], 180)
        self.assertAlmostEqual(rank.score(_claim("rated-s", 180, "prediction"), TODAY, repo=self.repo)["recency"], 0.5, places=3)
        self.assertAlmostEqual(rank.score(_claim("rated-s", 540, "advice"), TODAY, repo=self.repo)["recency"], 0.5, places=3)

    def test_current_view_caps_older_and_undated(self):
        older = _claim("rated-s", 400, imp=5)
        newer = _claim("rated-s", 3, imp=1)
        undated = {**_claim("rated-s", 1, imp=5), "date": "undated"}
        for c in (older, newer, undated):
            c["rank"] = rank.score(c, TODAY, repo=self.repo)
        older["rank"]["score"] = newer["rank"]["score"] * 3
        undated["rank"]["score"] = newer["rank"]["score"] * 5
        out = rank.current_view([undated, older, newer], who=lambda c: c["speaker"])
        self.assertEqual(out[0], newer)
        self.assertTrue(newer["current"])
        self.assertFalse(older["current"])
        self.assertFalse(undated["current"])

    def test_no_cross_area_spillover_and_point_score(self):
        self.assertEqual(rank.rating("biz-s", ("model-training",), repo=self.repo), (None, None))
        self.assertEqual(rank.rating("biz-s", ("offers",), repo=self.repo), ("S", "offers"))
        a = [_claim("rated-s", 10), _claim("rated-s", 300)]
        self.assertAlmostEqual(rank.point_score(a[:1], TODAY, repo=self.repo), rank.point_score(a, TODAY, repo=self.repo))

    def test_track_multiplier_gates_by_sample_and_prediction_only(self):
        db = Path(self.repo) / "track.sqlite"
        with sqlite3.connect(db) as con:
            con.execute("CREATE TABLE resolution (speaker TEXT, verdict TEXT, quote_check TEXT)")
            for _ in range(9):
                con.execute("INSERT INTO resolution VALUES ('small-n', 'right', 'ok')")
            for _ in range(10):
                con.execute("INSERT INTO resolution VALUES ('strong-hit', 'right', 'ok')")
            for _ in range(10):
                con.execute("INSERT INTO resolution VALUES ('weak-hit', 'wrong', 'ok')")
        self.assertEqual(rank.track_multiplier("small-n", track_db=db), 1.0)
        self.assertEqual(rank.track_multiplier("strong-hit", track_db=db), 1.15)
        self.assertEqual(rank.track_multiplier("weak-hit", track_db=db), 0.85)
        self.assertEqual(rank.score(_claim("strong-hit", 30, kind="advice"), TODAY, repo=self.repo, track_db=db)["track_multiplier"], 1.0)
        self.assertEqual(rank.score(_claim("strong-hit", 30, kind="prediction"), TODAY, repo=self.repo, track_db=db)["track_multiplier"], 1.15)


if __name__ == "__main__":
    unittest.main()
