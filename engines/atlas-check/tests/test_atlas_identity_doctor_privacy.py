"""Focused regression tests for identity resolution, atom helpers, Atlas doctor checks, and privacy/portability fences."""
from __future__ import annotations

import io
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ENGINE = Path(__file__).resolve().parents[1]
REPO_ROOT = ENGINE.parents[1]
LIBRARY_ENGINE = REPO_ROOT / "engines" / "library"
for p in (str(ENGINE), str(LIBRARY_ENGINE)):
    if p not in sys.path:
        sys.path.insert(0, p)

import atoms  # noqa: E402
import check as library_check  # noqa: E402
import doctor  # noqa: E402
import identity  # noqa: E402
from collect import books as books_mod  # noqa: E402
from collect import repo_cards as repo_cards_mod  # noqa: E402


def build_atlas_index(path: Path, *, bad_atoms=None, atoms_by_file=None, doubled_author=False):
    """Create a real SQLite Atlas index matching doctor.py's schema."""
    path.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(path)
    c.executescript(
        """
        CREATE TABLE meta (k TEXT PRIMARY KEY, v TEXT);
        CREATE TABLE entity (
            id TEXT PRIMARY KEY,
            type TEXT NOT NULL,
            name TEXT NOT NULL,
            kind TEXT,
            date TEXT,
            sources TEXT DEFAULT '',
            foundry_tier TEXT,
            rating TEXT
        );
        CREATE TABLE ident (
            entity TEXT NOT NULL,
            kind TEXT NOT NULL,
            value TEXT NOT NULL
        );
        CREATE TABLE edge (
            s TEXT NOT NULL,
            p TEXT NOT NULL,
            o TEXT NOT NULL,
            at TEXT DEFAULT ''
        );
        CREATE TABLE claim (
            id TEXT PRIMARY KEY,
            speaker_entity TEXT,
            speaker_how TEXT,
            talk_entity TEXT
        );
        CREATE TABLE claim_about (
            claim_id TEXT,
            entity TEXT
        );
        CREATE TABLE mention (
            text TEXT,
            entity TEXT
        );
        CREATE TABLE speaker_stats (
            entity TEXT PRIMARY KEY
        );
        CREATE TABLE alias (
            entity TEXT NOT NULL,
            key TEXT NOT NULL,
            name TEXT NOT NULL
        );
        """
    )
    meta_rows = [
        ("built_at", "2026-12-26T12:00:00Z"),
        ("bad_atoms", json.dumps(bad_atoms or {})),
        ("atoms_by_file", json.dumps(atoms_by_file if atoms_by_file is not None else {"books.jsonl": 100, "people_v2.jsonl": 200})),
    ]
    c.executemany("INSERT INTO meta VALUES (?, ?)", meta_rows)
    c.executemany(
        "INSERT INTO entity VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        [
            ("person:alex", "person", "Alex Rivera", None, None, "people_v2,books", "A", "5"),
            ("person:sam", "person", "Sam Chen", None, None, "graph_import", None, None),
            ("org:example-labs", "org", "Example Labs", None, None, "people_v2,graph_import", None, None),
            ("work:book-1", "work", "Example Book", "book", "1990", "books", None, None),
            ("work:prod-1", "work", "Example Tool", "tool", "2026", "products", None, None),
            ("work:repo-1", "work", "example/repo", "repo", "2025", "repo_cards", None, None),
            ("work:vid-1", "work", "Example Talk", "talk", "2026-06-01", "graph_import", None, None),
        ],
    )
    c.executemany(
        "INSERT INTO ident VALUES (?, ?, ?)",
        [
            ("person:alex", "github", "alexrivera"),
            ("person:alex", "gutenberg_agent", "rivera, alex|1980-"),
            ("person:alex", "wikidata", "Q999001"),
            ("org:example-labs", "ror", "012345678"),
            ("org:example-labs", "x", "examplelabs"),
            ("org:example-labs", "wikidata", "Q999002"),
            ("work:repo-1", "github", "example/repo"),
            ("work:vid-1", "youtube_video", "abcdefghijk"),
        ],
    )
    edges = [
        ("person:alex", "authored", "work:book-1", "1990"),
        ("work:prod-1", "made_by", "org:example-labs", "2026"),
    ]
    if doubled_author:
        edges.append(("person:alex", "authored", "work:book-1", "1990"))
    c.executemany("INSERT INTO edge VALUES (?, ?, ?, ?)", edges)
    c.executemany(
        "INSERT INTO claim VALUES (?, ?, ?, ?)",
        [
            ("c1", "person:alex", "slug", "work:vid-1"),
            ("c2", "person:alex", "credited speaker", "work:vid-1"),
            ("c3", None, "placeholder", "work:vid-1"),
        ],
    )
    c.executemany("INSERT INTO claim_about VALUES (?, ?)", [("c1", "org:example-labs"), ("c2", None)])
    c.executemany("INSERT INTO mention VALUES (?, ?)", [("Example Labs", "org:example-labs"), ("Unknown Co", None)])
    c.executemany("INSERT INTO speaker_stats VALUES (?)", [("person:alex",)])
    c.executemany("INSERT INTO alias VALUES (?, ?, ?)", [("person:alex", "alex rivera", "Alex Rivera")])
    c.commit()
    c.close()


class IdentityTests(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)
        (self.d / "graph").mkdir()
        (self.d / "watchlist").mkdir()
        (self.d / "graph/aliases.json").write_text(
            json.dumps(
                {
                    "alex-r": {"to": "alex", "why": "short form"},
                    "alex-old": {"to": "alex-r", "why": "chain"},
                    "loop-a": {"to": "loop-b", "why": "cycle"},
                    "loop-b": {"to": "loop-a", "why": "cycle"},
                    "sam@example-podcast": {"to": "sam-chen", "why": "host first name"},
                }
            ),
            encoding="utf-8",
        )
        (self.d / "graph/people.jsonl").write_text(
            "\n".join(
                [
                    json.dumps({"slug": "alex", "name": "Alex Rivera", "aliases": ["A. Rivera"]}),
                    json.dumps({"slug": "jordan-lee", "name": "Jordan Lee"}),
                    json.dumps({"slug": "sam-chen", "name": "Sam Chen"}),
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        (self.d / "watchlist/links.json").write_text(
            json.dumps({"alex": {"name": "Alex Rivera", "aliases": ["Alex - Example Show"]}}),
            encoding="utf-8",
        )
        self.idn = identity.Identity(self.d)

    def test_fold_and_placeholder(self):
        self.assertEqual(identity.fold("guest:Elena Schäfer"), "elena-schafer")
        self.assertEqual(identity.fold("O’Brien"), "obrien")
        self.assertTrue(identity.placeholder(""))
        self.assertTrue(identity.placeholder("unknown-speaker-2"))
        self.assertTrue(identity.placeholder("guest-host"))
        self.assertFalse(identity.placeholder("alex-rivera"))

    def test_canon_chains_feed_scopes_and_cycles(self):
        self.assertEqual(self.idn.canon("alex-old"), "alex")
        self.assertEqual(self.idn.canon("sam", feed="example-podcast"), "sam-chen")
        self.assertEqual(self.idn.canon("sam", feed="other-show"), "sam")
        # Cycle must terminate without infinite recursion
        self.assertIn(self.idn.canon("loop-a"), ("loop-a", "loop-b"))

    def test_by_name_handles_middle_initials(self):
        self.assertEqual(self.idn.by_name("Jordan W. Lee"), "jordan-lee")
        self.assertEqual(self.idn.by_name("Alex Rivera"), "alex")
        self.assertIsNone(self.idn.by_name("Nobody At All"))

    def test_resolve_aliases_rosters_first_names_and_placeholders(self):
        self.assertEqual(self.idn.resolve("sam", feed="example-podcast"), ("sam-chen", "alias"))
        self.assertEqual(self.idn.resolve("alex-old"), ("alex", "alias"))
        self.assertEqual(self.idn.resolve("jordan-lee"), ("jordan-lee", "slug"))
        self.assertEqual(
            self.idn.resolve("jlee", roster=[{"slug": "jlee", "name": "Jordan Lee"}]),
            ("jordan-lee", "name"),
        )
        # Single first name disambiguated against roster, or isolated per feed when ambiguous/absent
        self.assertEqual(
            self.idn.resolve("jordan", feed="other-show", roster=[{"slug": "x", "name": "Jordan Lee"}]),
            ("jordan-lee", "name"),
        )
        self.assertEqual(self.idn.resolve("taylor", feed="feed-a"), ("taylor--feed-a", "new first name"))
        self.assertEqual(self.idn.resolve("taylor", feed="feed-b"), ("taylor--feed-b", "new first name"))
        # Placeholder credited to only speaker, else remains None
        self.assertEqual(self.idn.resolve("unknown", feed="other-show", named=["alex-old"]), ("alex", "only speaker"))
        self.assertEqual(
            self.idn.resolve("unknown", feed="other-show", named=["alex", "jordan-lee"]),
            (None, "placeholder"),
        )

    def test_owner_of_channel(self):
        self.assertEqual(self.idn.owner_of_channel("Alex - Example Show"), "alex")
        self.assertEqual(self.idn.owner_of_channel("alex-live"), "alex")
        self.assertIsNone(self.idn.owner_of_channel("unrelated-channel"))


class AtomsHelperTests(unittest.TestCase):
    def test_domain_person_only_and_org_key(self):
        self.assertEqual(atoms.domain("person", "openalex", "A123"), "papers")
        self.assertEqual(atoms.domain("org", "openalex", "I123"), "organisations")
        self.assertEqual(atoms.domain("person", "people_v2", "bk:x"), "books")
        self.assertEqual(atoms.domain("person", "people_v2", "gh:x"), "github")
        self.assertEqual(atoms.domain("person", "people_v2", "yt:x"), "youtube_x")
        self.assertTrue(atoms.person_only("orcid", "0000-0001-2345-6789"))
        self.assertTrue(atoms.person_only("openalex", "A123"))
        self.assertFalse(atoms.person_only("openalex", "I123"))
        self.assertEqual(atoms.org_key("Example Labs, PBC (United States)"), "example labs")
        self.assertEqual(atoms.speaker_name("Łukasz Nowak"), "łukasz nowak")
        with self.assertRaises(AssertionError):
            atoms.ent("invalid_type", "X")
        with self.assertRaises(AssertionError):
            atoms.ent("person", "X", unknown_kind="1")


class DoctorTests(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)
        self.db = self.d / "atlas.sqlite"
        self.prior = self.d / "prior.sqlite"
        self.repo = self.d / "repo"
        claims_dir = self.repo / "library" / "show-a" / "2026-06-01_abcdefghijk"
        claims_dir.mkdir(parents=True)
        (claims_dir / "claims.jsonl").write_text('{"id":"c1"}\n{"id":"c2"}\n{"id":"c3"}\n', encoding="utf-8")
        build_atlas_index(self.db)
        build_atlas_index(self.prior, atoms_by_file={"books.jsonl": 100, "people_v2.jsonl": 200})

    def test_measure_and_run_pass_on_healthy_index(self):
        buf = io.StringIO()
        ok, m, _ = doctor.run(
            self.db,
            against=self.prior,
            timing=True,
            as_json=True,
            out=buf,
            library_dir=self.repo / "library",
            use_source_counts=False,
        )
        self.assertTrue(ok)
        payload = json.loads(buf.getvalue())
        self.assertTrue(payload["ok"])
        self.assertEqual(m["claims_in_index"], 3)
        self.assertEqual(m["claims_in_library"], 3)
        self.assertEqual(m["claims_in_index_share"], 1.0)
        self.assertEqual(m["cross_domain_people"], 1)
        self.assertEqual(m["cross_domain_orgs"], 1)
        self.assertEqual(m["cross_domain_entities"], 2)
        self.assertEqual(m["wikidata_entities"], 2)
        self.assertEqual(m["book_authors_with_wikidata"], 1)
        self.assertEqual(m["book_author_edges_doubled"], 0)
        self.assertEqual(m["collector_kept_share"], 1.0)
        self.assertIn("standard_query_ms", m)
        self.assertGreaterEqual(m["slowest_standard_query_ms"], 0.0)

    def test_planted_faults_fail_doctor_gate(self):
        # 1. Collector shrink below 0.95 floor
        shrunk = self.d / "shrunk.sqlite"
        build_atlas_index(shrunk, atoms_by_file={"books.jsonl": 50, "people_v2.jsonl": 200})
        buf = io.StringIO()
        ok, m, _ = doctor.run(shrunk, against=self.prior, timing=False, as_json=True, out=buf, use_source_counts=False)
        self.assertFalse(ok)
        self.assertEqual(m["collector_kept_share"], 0.5)
        self.assertIn("collector_kept_share", json.loads(buf.getvalue())["failed"])

        # 2. Bad atom lines fail
        bad = self.d / "bad.sqlite"
        build_atlas_index(bad, bad_atoms={"books.jsonl": 2})
        ok, _, _ = doctor.run(bad, timing=False, as_json=True, out=io.StringIO(), use_source_counts=False)
        self.assertFalse(ok)

        # 3. Doubled book author edges fail
        doubled = self.d / "doubled.sqlite"
        build_atlas_index(doubled, doubled_author=True)
        ok, m, _ = doctor.run(doubled, timing=False, as_json=True, out=io.StringIO(), use_source_counts=False)
        self.assertFalse(ok)
        self.assertEqual(m["book_author_edges_doubled"], 1)

    def test_cli_main_supports_floors_and_fails_closed_on_missing_paths(self):
        floors_file = self.d / "floors.json"
        floors_file.write_text(json.dumps({"books": 1, "repo_cards": 1, "bad_atom_lines": 0}), encoding="utf-8")
        self.assertEqual(
            doctor.main(["--db", str(self.db), "--floors", str(floors_file), "--repo", str(self.repo), "--no-timing", "--no-source-counts", "--json"]),
            0,
        )
        floors_file.write_text(json.dumps({"books": 999}), encoding="utf-8")
        self.assertEqual(
            doctor.main(["--db", str(self.db), "--floors", str(floors_file), "--no-timing", "--no-source-counts", "--json"]),
            1,
        )
        self.assertEqual(doctor.main(["--db", str(self.d / "missing.sqlite")]), 1)
        self.assertEqual(doctor.main(["--db", str(self.db), "--floors", str(self.d / "missing.json")]), 1)


class PrivacyAndPortabilityTests(unittest.TestCase):
    """Privacy-fence and portability checks across every file in engines/atlas-check/."""

    def test_all_atlas_check_files_pass_library_privacy_and_layer_rules(self):
        files = [p.relative_to(REPO_ROOT).as_posix() for p in sorted(ENGINE.rglob("*")) if p.is_file() and "__pycache__" not in p.parts]
        self.assertTrue(files)
        self.assertEqual(library_check.check_privacy(REPO_ROOT, files), [])
        self.assertEqual(library_check.check_layers(REPO_ROOT, files), [])
        forbidden = [
            re.compile(r"SISO_" + r"Workspace"),
            re.compile(r"foundry-" + r"data"),
            re.compile(r"\.ts\." + r"net"),
            re.compile(r"(?<!\w)_" + r"archive(?!\w)"),
            re.compile(r"data-map-" + r"nightly\.sh"),
        ]
        for rel in files:
            text = (REPO_ROOT / rel).read_text(encoding="utf-8")
            for pat in forbidden:
                self.assertIsNone(pat.search(text), f"{rel} matched forbidden portability pattern {pat.pattern}")

    def test_default_paths_derive_strictly_from_environment(self):
        with mock.patch.dict(os.environ, {"HOME": "/tmp/example-home", "XDG_DATA_HOME": "/tmp/example-xdg"}, clear=True):
            self.assertEqual(atoms.default_home(), Path("/tmp/example-xdg/atlas"))
            self.assertEqual(atoms.default_domains_dir(), Path("/tmp/example-xdg/atlas/domains"))
            self.assertEqual(books_mod.default_books_db(), Path("/tmp/example-xdg/atlas/domains/books/books.sqlite"))
            self.assertEqual(books_mod.default_people_db(), Path("/tmp/example-xdg/atlas/domains/people/people_v2.sqlite"))
            self.assertEqual(repo_cards_mod.default_cards_db(), Path("/tmp/example-xdg/atlas/domains/github/identity/identity.sqlite"))
        with mock.patch.dict(
            os.environ,
            {
                "ATLAS_HOME": "/tmp/custom-atlas",
                "ATLAS_DOMAINS_DIR": "/tmp/custom-domains",
                "ATLAS_BOOKS_DB": "/tmp/explicit/books.sqlite",
                "ATLAS_PEOPLE_DB": "/tmp/explicit/people.sqlite",
                "ATLAS_CARDS_DB": "/tmp/explicit/cards.sqlite",
                "ATLAS_REPO": "/tmp/custom-repo",
            },
            clear=True,
        ):
            self.assertEqual(atoms.default_home(), Path("/tmp/custom-atlas"))
            self.assertEqual(atoms.default_domains_dir(), Path("/tmp/custom-domains"))
            self.assertEqual(atoms.default_repo(), Path("/tmp/custom-repo"))
            self.assertEqual(identity.default_repo(), Path("/tmp/custom-repo"))
            self.assertEqual(books_mod.default_books_db(), Path("/tmp/explicit/books.sqlite"))
            self.assertEqual(books_mod.default_people_db(), Path("/tmp/explicit/people.sqlite"))
            self.assertEqual(repo_cards_mod.default_cards_db(), Path("/tmp/explicit/cards.sqlite"))


if __name__ == "__main__":
    unittest.main()
