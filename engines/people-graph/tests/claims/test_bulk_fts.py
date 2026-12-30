"""Synthetic tests for claims.bulk_fts."""
from __future__ import annotations

import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from claims import bulk_fts


ALIASES = {
    "ada-example": {"names": ["ada example", "ada"], "slugs": ["ada-example", "chief-eng"]},
    "grace-example": {"names": ["grace example", "grace"], "slugs": ["grace-example"]},
}


def _make_bulk_db(path: Path) -> Path:
    con = sqlite3.connect(path)
    con.execute(
        """CREATE TABLE doc (
            id TEXT PRIMARY KEY,
            source TEXT,
            pillar TEXT,
            speaker_slug TEXT,
            speaker_name TEXT,
            title TEXT,
            date TEXT,
            url TEXT,
            rights TEXT,
            chars INTEGER
        )"""
    )
    con.execute(
        "CREATE VIRTUAL TABLE doc_fts USING fts5(id UNINDEXED, speaker_slug, title, text, tokenize='porter unicode61')"
    )
    rows = [
        (
            "doc-1",
            "letters",
            "systems",
            "chief-eng",
            "Ada Example",
            "Annual Engineering Letter 2025",
            "2025-03-01",
            "https://example.org/letters/2025",
            "MIT",
            180,
            "Measure latency with real benchmarks before rewriting parsers; keep hot loops allocation-free.",
        ),
        (
            "doc-2",
            "essays",
            "strategy",
            "grace-example",
            "Grace Example",
            "On First Principles",
            "2024-09-12",
            "https://example.org/essays/first-principles",
            "MIT",
            160,
            "Boil problems down to their fundamental constraints and reason up instead of copying by analogy.",
        ),
    ]
    for doc_id, src, pil, sp_s, sp_n, title, dt, url, rights, chars, text in rows:
        con.execute("INSERT INTO doc VALUES (?,?,?,?,?,?,?,?,?,?)", (doc_id, src, pil, sp_s, sp_n, title, dt, url, rights, chars))
        con.execute("INSERT INTO doc_fts VALUES (?,?,?,?)", (doc_id, sp_s, title, text))
    con.commit()
    con.close()
    return path


class TestBulkFts(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="bulk-fts-test-")
        self.addCleanup(self.tmp.cleanup)
        self.db = _make_bulk_db(Path(self.tmp.name) / "god-source-bulk-fts.sqlite")

    def test_missing_db_fails_open(self):
        missing = Path(self.tmp.name) / "does-not-exist.sqlite"
        with mock.patch.dict(os.environ, {"PEOPLE_GRAPH_BULK_DB": str(missing)}):
            self.assertIsNone(bulk_fts.default_db())
            self.assertEqual(bulk_fts.search("benchmarks"), [])
            self.assertIsNone(bulk_fts.stats())

    def test_alias_resolution_and_person_filter(self):
        self.assertEqual(bulk_fts.find_people("What does Ada Example say about parsers?", aliases=ALIASES), ["ada-example"])
        self.assertIn("chief-eng", bulk_fts.slugs_for("ada-example", aliases=ALIASES))
        hits = bulk_fts.search("benchmarks parsers", person="ada-example", limit=5, db_path=self.db, aliases=ALIASES)
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["id"], "doc-1")
        self.assertEqual(hits[0]["person"], "ada-example")
        self.assertEqual(bulk_fts.search("benchmarks parsers", person="grace-example", limit=5, db_path=self.db, aliases=ALIASES), [])

    def test_stats_punctuation_safety_and_passage_window(self):
        st = bulk_fts.stats(self.db)
        self.assertIsNotNone(st)
        self.assertEqual((st["docs"], st["speakers"]), (2, 2))
        hits = bulk_fts.search('first-principles (analogy) AND/OR "constraints" ???', person="grace-example", db_path=self.db, aliases=ALIASES)
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["speaker"], "grace-example")

        long_text = "filler words here " * 80 + "pay the strong builder double and hire on proof " + "more filler " * 80
        got = bulk_fts._passage(long_text, "is a strong builder worth it, or hire on proof?")
        self.assertIn("pay the strong builder double and hire on proof", got)
        self.assertLessEqual(len(got), bulk_fts.PASSAGE + 2)


if __name__ == "__main__":
    unittest.main()
