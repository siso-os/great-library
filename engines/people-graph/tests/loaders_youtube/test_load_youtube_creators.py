from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "loaders"))
import load_youtube_creators as L  # noqa: E402


def graph(tmp: Path) -> str:
    db = tmp / "g.sqlite"
    con = sqlite3.connect(db)
    con.executescript((ROOT.parents[1] / "catalogs" / "people-graph" / "schema" / "people_schema_v2.sql").read_text())
    con.executemany("INSERT INTO person (person_id, name, state, origin, built_at) VALUES (?, ?, 'linked', ?, 'x')",
                    [("gh:examplecast-io", "Example Maker", "github"), ("yt:old_examplecast", "Examplecast", "youtube")])
    con.executemany("INSERT INTO external_ids (person_id, platform, value) VALUES (?, ?, ?)",
                    [("gh:examplecast-io", "x_handle", "examplecast_dev"), ("yt:old_examplecast", "youtube_channel_id", "UCexamplecast00000000000")])
    con.commit()
    return str(db)


class LoadYoutubeCreators(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.db = graph(self.tmp)
        rows = [
            {"rank": 1, "tier": "S", "score": 100, "handle": "@samplesolo", "channel_id": "UCsamplesolo00000000000A", "title": "Sample Solo",
             "name": "Sample Solo", "kind": "human", "x_handle": "samplesolo_x", "x_source": "youtube"},
            {"rank": 2, "tier": "S", "score": 99, "handle": "@examplecast", "channel_id": "UCexamplecast00000000000", "title": "Examplecast",
             "name": "Examplecast", "kind": "human", "x_handle": "examplecast_dev", "x_source": "youtube"},
            {"rank": 3, "tier": "S", "score": 98, "handle": "@example-pair", "channel_id": "UCsamplepair00000000000A", "title": "Example Pair",
             "name": "Example Pair", "kind": "organisation", "show": True, "x_handle": None},
        ]
        self.ranked = self.tmp / "r.jsonl"
        self.ranked.write_text("".join(json.dumps(r) + "\n" for r in rows))

    def q(self, sql: str):
        return sqlite3.connect(self.db).execute(sql).fetchall()

    def test_dry_run_writes_nothing(self) -> None:
        stats, _ = L.load(self.db, str(self.ranked), apply=False)
        self.assertEqual(2, stats["new"])
        self.assertEqual([], self.q("SELECT * FROM person_content"))

    def test_channel_id_wins_over_x_handle_and_new_people_are_namespaced(self) -> None:
        _, out = L.load(self.db, str(self.ranked), apply=True)
        self.assertEqual({"@samplesolo": "yt:samplesolo", "@examplecast": "yt:old_examplecast", "@example-pair": "yt:example_pair"},
                         {h: pid for _, h, pid, _ in out})
        self.assertEqual([("yt:example_pair", "host")], self.q("SELECT person_id, role FROM person_content WHERE content_ref = 'UCsamplepair00000000000A'"))
        self.assertEqual([("organisation",)], self.q("SELECT kind FROM person WHERE person_id = 'yt:example_pair'"))

    def test_load_twice_is_the_same_graph(self) -> None:
        L.load(self.db, str(self.ranked), apply=True)
        before = self.q("SELECT count(*) FROM person"), self.q("SELECT count(*) FROM external_ids"), self.q("SELECT count(*) FROM person_content")
        L.load(self.db, str(self.ranked), apply=True)
        self.assertEqual(before, (self.q("SELECT count(*) FROM person"), self.q("SELECT count(*) FROM external_ids"), self.q("SELECT count(*) FROM person_content")))

    def test_atlas_adds_unknown_channels_as_tracked_and_joins_known_ones(self) -> None:
        atlas = self.tmp / "a.json"
        atlas.write_text(json.dumps([
            {"channel": "Examplecast", "url": "https://www.youtube.com/channel/UCexamplecast00000000000", "hits": 5, "total_views": 10, "keywords": ["js"]},
            {"channel": "Sample Late", "url": "https://www.youtube.com/channel/UCsamplelate00000000000A", "hits": 782, "total_views": 1000000, "keywords": ["AI agents"]},
            {"channel": "Sample Late", "url": "https://www.youtube.com/channel/UCsamplelate00000000000A", "hits": 437, "total_views": 1, "keywords": []},
            {"channel": "No URL", "url": "NA", "hits": 1805},
        ]))
        self.assertEqual({"channels": 2, "new_people": 1, "already_in_graph": 1}, L.load_atlas(self.db, [str(atlas)], apply=True))
        self.assertEqual([("unknown", "tracked")], self.q("SELECT kind, state FROM person WHERE person_id = 'yt:UCsamplelate00000000000A'"))
        self.assertEqual([(782.0,)], self.q("SELECT score FROM person_content WHERE content_ref = 'UCsamplelate00000000000A'"))

    def test_facts_add_x_and_claim_a_shared_handle_without_merging(self) -> None:
        L.load(self.db, str(self.ranked), apply=True)
        facts = self.tmp / "f.jsonl"
        facts.write_text(json.dumps({"ok": True, "channel_id": "UCsamplepair00000000000A", "subscribers": 13300, "videos": 4,
                                     "last_upload": "3 days ago", "x_handle": "examplecast_dev"}) + "\n")
        self.assertEqual({"live": 1, "x_handles": 1, "claims": 2, "not_in_graph": 0}, L.load_facts(self.db, str(facts), apply=True))
        self.assertEqual({("gh:examplecast-io", "yt:example_pair"), ("yt:example_pair", "yt:old_examplecast")},
                         set(self.q("SELECT person_a, person_b FROM identity_claim WHERE status = 'proposed'")))
        meta = json.loads(self.q("SELECT meta_json FROM person_content WHERE person_id = 'yt:example_pair'")[0][0])
        self.assertEqual((13300, 4), (meta["subscribers"], meta["videos"]))


if __name__ == "__main__":
    unittest.main()
