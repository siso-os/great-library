"""Import local People v2 identities and supported public content links as Atlas atoms.

  python3 engines/atlas-check/collect/people_v2.py [--db PATH] [--books-db PATH] [--atlas-home PATH] [--full]

Designed for large SQLite stores on slow or shared storage where random indexed seeks stall under contention:
- a run whose inputs (people_v2.sqlite, books.sqlite and this code) are as the last clean run left them keeps the
  last atoms (atoms.Inputs);
- otherwise the store is read from a copy made with one sequential read (atoms.store), each table front to back
  (NOT INDEXED), joined in memory in the deterministic order of the indexed joins;
- new atoms that are byte for byte the last file leave that file untouched.
"""
from __future__ import annotations

import argparse
import re
import sqlite3
import sys
import time
from contextlib import closing
from pathlib import Path

ENGINE_ROOT = Path(__file__).resolve().parents[1]
if str(ENGINE_ROOT) not in sys.path:
    sys.path.insert(0, str(ENGINE_ROOT))
from atoms import ATOMS, STAGE, Inputs, Writer, ent, store  # noqa: E402
from collect import books, graph_import  # noqa: E402
from collect.books import default_books_db, default_people_db, display_name  # noqa: E402
from collect.graph_import import year  # noqa: E402

DB = default_people_db()
PROFILES = {
    "github_login": ("github", r"[\w-]+", "https://github.com/{}"),
    "youtube_channel_id": ("youtube_channel", r"UC[\w-]{22}", "https://www.youtube.com/channel/{}"),
    "wikidata": ("wikidata", r"Q[1-9][0-9]*", "https://www.wikidata.org/wiki/{}"),
    "orcid": ("orcid", r"[0-9]{4}(?:-[0-9]{4}){2}-[0-9]{3}[0-9X]", "https://orcid.org/{}"),
    "x_handle": ("x", r"[A-Za-z0-9_]{1,15}", "https://x.com/{}"),
}
ELIGIBLE = "state IN ('linked', 'tracked')"


def eligible(db):
    """person_id -> (name, kind, primary_tier) for every linked or tracked person, read front to back. A TEXT primary
    key may hold NULL; such a row has no id to join on, so it is left out."""
    return {
        pid: (name, kind, tier)
        for pid, name, kind, tier in db.execute(
            f"SELECT person_id, name, kind, primary_tier FROM person NOT INDEXED WHERE {ELIGIBLE} AND person_id IS NOT NULL"
        )
    }


def collect_identities(db, writer, people):
    """Each person's supported profile ids, people by person_id and ids by (platform, value), matching the deterministic
    order of ORDER BY p.person_id, e.platform, e.value; a person with none gets one bare identity atom."""
    ids = {}
    placeholders = ", ".join("?" for _ in PROFILES)
    for pid, platform, value, confidence in db.execute(
        f"SELECT person_id, platform, value, confidence FROM external_ids NOT INDEXED WHERE platform IN ({placeholders})",
        tuple(PROFILES),
    ):
        if pid in people:
            ids.setdefault(pid, []).append((platform, value, confidence))
    for pid in sorted(people):
        name, kind, _ = people[pid]
        typ = "org" if kind == "organisation" else "person"
        name = display_name(name, pid)  # "Jefferson, Thomas" (a bk: catalogue person) -> "Thomas Jefferson"
        topic = ent("topic", f"{typ}:{'identity' if typ == 'person' else 'organization'}")
        found = False
        for platform, value, confidence in sorted(ids.get(pid, ()), key=lambda r: r[:2]):
            id_kind, pattern, url = PROFILES[platform]
            value = value.strip().lstrip("@")
            if not re.fullmatch(pattern, value, re.ASCII):
                continue
            profile = ent(typ, name, people_v2=pid, **{id_kind: value})
            writer.add(profile, "kind_of", topic, url.format(value), conf=confidence)
            found = True
        if not found:
            writer.add(ent(typ, name, people_v2=pid), "kind_of", topic, "people_v2.sqlite")


def collect_tiers(writer, people):
    """Upstream source tiers (person.primary_tier, S to D) as their own field: kind_of topic "foundry_tier:<tier>".
    Kept apart from local editorial ratings."""
    for pid in sorted(people):
        name, kind, tier = people[pid]
        if tier is None:
            continue
        typ = "org" if kind == "organisation" else "person"
        writer.add(
            ent(typ, name, people_v2=pid),
            "kind_of",
            ent("topic", f"foundry_tier:{tier}"),
            "people_v2.sqlite",
            source="people_v2.primary_tier",
        )


def collect_content(db, writer, people, *, books_db: Path | None = None):
    held = set()
    books_path = Path(books_db) if books_db is not None else default_books_db()
    if books_path.exists():
        with closing(sqlite3.connect(f"{books_path.resolve().as_uri()}?mode=ro", uri=True)) as b:
            held = {str(r[0]) for r in b.execute("SELECT gid FROM book")}
    rows = db.execute(
        """
        SELECT person_id, domain, content_ref, role, title, json_extract(meta_json, '$.published_at'),
               json_extract(meta_json, '$.created_at'), observed_at
        FROM person_content NOT INDEXED
        WHERE (domain = 'github' AND role IN ('author', 'owner'))
           OR (domain = 'book' AND role = 'author')
           OR (domain = 'youtube_channel' AND role IN ('host', 'owner'))
           OR (domain = 'youtube_video' AND role IN ('author', 'host'))
        ORDER BY person_id, domain, content_ref, role
        """
    )
    for pid, domain, ref, role, title, published, created, observed in rows:
        if pid not in people:
            continue
        name, kind, _ = people[pid]
        typ = "org" if kind == "organisation" else "person"
        who = ent(typ, name, people_v2=pid)
        if domain == "github" and re.fullmatch(r"[\w-]+/[\w.-]+", ref, re.ASCII):
            url = f"https://github.com/{ref.lower()}"
            wk = ent("work", ref, github=ref.lower(), url=url)
            if role == "owner":
                writer.add(wk, "owned_by", who, url, at=year(observed))
            elif typ == "org":
                writer.add(wk, "made_by", who, url, at=year(created), role=role)
            else:
                writer.add(who, "authored", wk, url, at=year(created), role=role)
        elif domain == "book" and typ == "person" and re.fullmatch(r"[0-9]+", ref) and ref not in held:
            # a book books.sqlite holds is credited by the books collector, once; only the rest originate here
            url = f"https://www.gutenberg.org/ebooks/{ref}"
            writer.add(
                ent(typ, display_name(name, pid), people_v2=pid),
                "authored",
                ent("work", title or f"Gutenberg {ref}", url=url, gutenberg=ref),
                url,
                role=role,
            )
        elif domain == "youtube_channel" and re.fullmatch(r"UC[\w-]{22}", ref, re.ASCII):
            url = f"https://www.youtube.com/channel/{ref}"
            venue = ent("venue", title or ref, youtube_channel=ref)
            writer.add(who, "runs" if typ == "org" else "hosts", venue, url, role=role)
        elif domain == "youtube_video" and typ == "person" and re.fullmatch(r"[\w-]{11}", ref, re.ASCII):
            url = f"https://www.youtube.com/watch?v={ref}"
            wk = ent("work", title or ref, youtube_video=ref)
            predicate = "appeared_in" if role == "host" else "authored"
            writer.add(who, predicate, wk, url, at=year(published), role=role)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Collect People v2 identities and content links as Atlas atoms.")
    parser.add_argument("--db", type=Path, default=None, help="Path to people_v2.sqlite (or ATLAS_PEOPLE_DB)")
    parser.add_argument("--books-db", type=Path, default=None, help="Path to books.sqlite (or ATLAS_BOOKS_DB)")
    parser.add_argument("--atlas-home", type=Path, default=None, help="Atlas home directory (or ATLAS_HOME)")
    parser.add_argument("--full", action="store_true", help="collect even when nothing it reads has changed")
    args = parser.parse_args(argv)
    people_db = args.db or default_people_db()
    books_db = args.books_db or default_books_db()
    atoms_dir = (args.atlas_home / "atoms") if args.atlas_home is not None else ATOMS
    stage_dir = (args.atlas_home / "stage") if args.atlas_home is not None else STAGE
    t0 = time.monotonic()
    inputs = Inputs(
        "people_v2",
        [people_db, books_db],
        code=[__file__, books.__file__, graph_import.__file__],
        atoms_dir=atoms_dir,
    )
    last = None if args.full else inputs.unchanged()
    if last:
        print(
            f"people_v2: {last['atoms']} atoms; inputs unchanged since {last['at']}, kept in "
            f"{time.monotonic() - t0:.1f}s -> {inputs.atoms}"
        )
        return 0
    with store(people_db, stage_dir=stage_dir) as (db, how):
        people = eligible(db)
        with Writer("people_v2", reset=True, atoms_dir=atoms_dir) as writer:
            collect_identities(db, writer, people)
            collect_tiers(writer, people)
            collect_content(db, writer, people, books_db=books_db)
            writer.close(keep_identical=True)
    inputs.save(atoms=writer.n)
    print(
        f"people_v2: {writer.n} atoms; {'same as the last file, kept it' if writer.kept else 'new file'} in "
        f"{time.monotonic() - t0:.0f}s ({how}) -> {writer.path}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
