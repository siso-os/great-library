"""The doctor: is the Atlas SQLite index whole? Prints each join rate beside its floor and exits 1 when one is under
it. rebuild.py runs it on every new build before swapping the file in.

  python3 engines/atlas-check/doctor.py [--db PATH] [--against PATH] [--floors PATH] [--json] [--no-timing]

--against is the index the new one replaces: a collector whose atoms fell below collector_kept_share of what that
index was built from fails the check (a truncated or broken atoms file must not replace the prior index).
"""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import sqlite3
import statistics
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
from atoms import DOMAINS, HOME, default_domains_dir, default_repo, domain, stamp  # noqa: E402

FLOORS = Path(os.environ["ATLAS_FLOORS"]).expanduser() if os.environ.get("ATLAS_FLOORS") else (HERE / "floors.json")
COUNTS = HOME / "source_counts.json"
DEFAULT_FLOORS = {
    "bad_atom_lines": 0,
    "book_author_edges_doubled": 0,
    "collector_kept_share": 0.95,
}
UPPER_BOUND_METRICS = {"slowest_standard_query_ms", "bad_atom_lines", "book_author_edges_doubled"}


def cross_domain(c):
    """{'person': n, 'org': n}: records holding ids from two or more domains (atoms.DOMAINS), the book author who is
    also a GitHub account, the lab with a ROR id and an X account. One grouped pass over ident, no join."""
    c.create_function("id_domain", 3, domain, deterministic=True)
    kinds = sorted(set(DOMAINS) | {"openalex", "people_v2"})
    rows = c.execute(
        f"""SELECT substr(entity, 1, instr(entity, ':') - 1), count(*) FROM (
        SELECT entity FROM ident WHERE kind IN ({','.join('?' * len(kinds))})
          AND ((entity >= 'person:' AND entity < 'person;') OR (entity >= 'org:' AND entity < 'org;'))
        GROUP BY entity HAVING count(DISTINCT id_domain(substr(entity, 1, instr(entity, ':') - 1), kind, value)) >= 2)
        GROUP BY 1""",
        kinds,
    ).fetchall()
    return {t: n for t, n in rows}


def library_count(library_dir: Path | None = None) -> int:
    """Count non-empty claim lines under <repo>/library/*/*/claims.jsonl."""
    base = Path(library_dir) if library_dir is not None else (default_repo() / "library")
    if not base.exists():
        return 0
    total = 0
    for claims_file in sorted(base.glob("*/*/claims.jsonl")):
        with open(claims_file, encoding="utf-8") as f:
            total += sum(1 for line in f if line.strip())
    return total


def source_counts(
    *,
    books_db: Path | None = None,
    cards_db: Path | None = None,
    counts_path: Path | None = None,
):
    """Live counts of external SQLite stores (read-only), so floors follow stores as they grow. Each count is cached
    beside the Atlas home with the stamp of the database and its -wal and recomputed only when those change."""
    cache_file = Path(counts_path) if counts_path is not None else COUNTS
    try:
        cache = json.loads(cache_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cache = {}
    domains = default_domains_dir()
    books_path = Path(books_db) if books_db is not None else Path(
        os.environ.get("ATLAS_BOOKS_DB", domains / "books" / "books.sqlite")
    ).expanduser()
    cards_path = Path(cards_db) if cards_db is not None else Path(
        os.environ.get("ATLAS_CARDS_DB", domains / "github" / "identity" / "identity.sqlite")
    ).expanduser()
    out, fresh = {}, {}
    targets = (
        ("books", books_path, "SELECT count(*) FROM book"),
        ("repo_cards", cards_path, "SELECT count(DISTINCT lower(full_name)) FROM repo_card"),
    )
    for key, p, sql in targets:
        if p.exists():
            st = [stamp(p), stamp(p.with_name(p.name + "-wal"))]
            hit = cache.get(key)
            if isinstance(hit, dict) and hit.get("stamp") == st and isinstance(hit.get("n"), int):
                out[key] = hit["n"]
                continue
            try:
                with contextlib.closing(sqlite3.connect(f"{p.resolve().as_uri()}?mode=ro", uri=True)) as c:
                    out[key] = c.execute(sql).fetchone()[0]
                fresh[key] = {"stamp": st, "n": out[key], "at": time.strftime("%Y-%m-%d %H:%M", time.gmtime())}
            except sqlite3.Error:
                pass
    if fresh:
        try:
            cache_file.parent.mkdir(parents=True, exist_ok=True)
            tmp = cache_file.with_name(cache_file.name + ".partial")
            tmp.write_text(json.dumps({**cache, **fresh}, indent=1) + "\n", encoding="utf-8")
            tmp.replace(cache_file)
        except OSError:
            pass
    return out


foundry_counts = source_counts


def standard_timings(db):
    """Run deterministic read-only queries against an Atlas SQLite index (median of 3 runs in ms)."""
    queries = (
        ("entity person", "SELECT count(*) FROM entity WHERE type = 'person'"),
        ("ident wikidata", "SELECT count(*) FROM ident WHERE kind = 'wikidata'"),
        ("edge authored", "SELECT count(*) FROM edge WHERE p = 'authored'"),
        ("claim total", "SELECT count(*) FROM claim"),
    )
    times = {}
    with contextlib.closing(sqlite3.connect(f"{Path(db).resolve().as_uri()}?mode=ro", uri=True)) as c:
        for label, sql in queries:
            runs = []
            for _ in range(3):
                t = time.perf_counter()
                c.execute(sql).fetchone()
                runs.append((time.perf_counter() - t) * 1000.0)
            times[label] = round(statistics.median(runs), 1)
    return times


def measure(db, against=None, timing=True, *, library_dir=None, timing_fn=None):
    with contextlib.closing(sqlite3.connect(f"{Path(db).resolve().as_uri()}?mode=ro", uri=True)) as c:
        q = lambda s, *a: c.execute(s, a).fetchone()[0]
        meta = dict(c.execute("SELECT k, v FROM meta").fetchall())
        m = {}
        lib = library_count(library_dir)
        m["claims_in_index"] = q("SELECT count(*) FROM claim")
        m["claims_in_library"] = lib
        m["claims_in_index_share"] = m["claims_in_index"] / lib if lib else 0.0
        named = q("SELECT count(*) FROM claim WHERE speaker_how IS NOT 'placeholder'")
        m["named_speaker_claims"] = named
        m["named_speaker_one_person"] = q(
            "SELECT count(*) FROM claim c JOIN entity e ON e.id = c.speaker_entity "
            "AND e.type = 'person' WHERE c.speaker_how IS NOT 'placeholder'"
        )
        m["named_speaker_one_person_share"] = m["named_speaker_one_person"] / named if named else 0.0
        m["unnamed_speaker_claims"] = q("SELECT count(*) FROM claim WHERE speaker_how = 'placeholder'")
        m["credited_speaker_claims"] = q("SELECT count(*) FROM claim WHERE speaker_how = 'credited speaker'")
        m["claims_with_talk"] = q("SELECT count(talk_entity) FROM claim")
        # a speaker split: another Atlas person carries the speaker's exact full name
        m["speakers_with_namesakes"] = q(
            """SELECT count(*) FROM speaker_stats s JOIN entity e ON e.id = s.entity
            WHERE instr(e.name, ' ') > 0 AND EXISTS (SELECT 1 FROM alias a JOIN alias b ON b.key = a.key AND b.entity != a.entity
            JOIN entity o ON o.id = b.entity AND o.type = 'person' WHERE a.entity = e.id AND a.name = e.name)"""
        )
        m["about_mentions"] = q("SELECT count(*) FROM claim_about")
        m["about_resolved"] = q("SELECT count(*) FROM claim_about WHERE entity IS NOT NULL")
        m["about_resolved_share"] = m["about_resolved"] / m["about_mentions"] if m["about_mentions"] else 0.0
        m["about_strings"] = q("SELECT count(*) FROM mention")
        m["about_strings_resolved"] = q("SELECT count(*) FROM mention WHERE entity IS NOT NULL")
        m["products"] = q("SELECT count(*) FROM entity WHERE type = 'work' AND kind IN ('product', 'model', 'tool')")
        m["products_with_maker"] = q(
            "SELECT count(DISTINCT e.id) FROM entity e JOIN edge x ON x.s = e.id AND x.p = 'made_by' "
            "WHERE e.type = 'work' AND e.kind IN ('product', 'model', 'tool')"
        )
        m["books"] = q("SELECT count(*) FROM entity WHERE type = 'work' AND kind = 'book'")
        m["books_with_author"] = q(
            "SELECT count(DISTINCT x.o) FROM entity w CROSS JOIN edge x ON x.o = w.id AND x.p = 'authored' "
            "WHERE w.type = 'work' AND w.kind = 'book'"
        )
        # a book author is the same record as a person from another source when that record holds a Wikidata QID
        # (matched on name and birth year) or an id or atoms from a collector other than the book catalogues
        authors = [
            r[0]
            for r in c.execute(
                "SELECT DISTINCT x.s FROM entity w CROSS JOIN edge x ON x.o = w.id AND x.p = 'authored' "
                "CROSS JOIN entity a ON a.id = x.s AND a.type = 'person' WHERE w.type = 'work' AND w.kind = 'book'"
            )
        ]
        wd = other = 0
        for chunk in range(0, len(authors), 5000):
            part = json.dumps(authors[chunk:chunk + 5000])
            wd += q(
                "SELECT count(DISTINCT entity) FROM ident WHERE kind = 'wikidata' AND entity IN (SELECT value FROM json_each(?))",
                part,
            )
            other += q(
                """SELECT count(*) FROM entity e WHERE e.id IN (SELECT value FROM json_each(?)) AND (
                      EXISTS (SELECT 1 FROM ident i WHERE i.entity = e.id AND (i.kind = 'wikidata' OR (i.kind NOT IN
                        ('people_v2', 'gutenberg_agent', 'url') ) OR (i.kind = 'people_v2' AND i.value NOT LIKE 'bk:%')))
                      OR replace(replace(e.sources, 'people_v2', ''), 'books', '') GLOB '*[a-z]*')""",
                part,
            )
        m["book_authors"] = len(authors)
        m["book_authors_with_wikidata"] = wd
        m["book_authors_one_record"] = other
        m["book_authors_one_record_share"] = other / len(authors) if authors else 0.0
        m["book_author_edges_doubled"] = q(
            """SELECT count(*) FROM (SELECT 1 FROM edge x CROSS JOIN entity w ON w.id = x.o
            AND w.type = 'work' AND w.kind = 'book' WHERE x.p = 'authored' GROUP BY x.s, x.o, x.at HAVING count(*) > 1)"""
        )
        m["repo_cards"] = q(
            "SELECT count(DISTINCT i.entity) FROM ident i CROSS JOIN entity e ON e.id = i.entity AND e.type = 'work' "
            "WHERE i.kind = 'github' AND instr(i.value, '/') > 0"
        )
        yt = c.execute(
            "SELECT count(*), count(e.date) FROM entity e WHERE e.type = 'work' AND e.id IN "
            "(SELECT entity FROM ident WHERE kind = 'youtube_video')"
        ).fetchone()
        m["youtube_works"], m["youtube_dated"] = yt
        m["youtube_dated_share"] = yt[1] / yt[0] if yt[0] else 0.0
        m["people"] = q("SELECT count(*) FROM entity WHERE type = 'person'")
        m["foundry_tiered_people"] = q("SELECT count(*) FROM entity WHERE foundry_tier IS NOT NULL")
        m["rated_people"] = q("SELECT count(*) FROM entity WHERE rating IS NOT NULL")
        linked = cross_domain(c)
        m["cross_domain_people"], m["cross_domain_orgs"] = linked.get("person", 0), linked.get("org", 0)
        m["cross_domain_entities"] = m["cross_domain_people"] + m["cross_domain_orgs"]
        held = m["people"] + q("SELECT count(*) FROM entity WHERE type = 'org'")
        m["cross_domain_share"] = m["cross_domain_entities"] / held if held else 0.0
        m["wikidata_entities"] = q(
            "SELECT count(DISTINCT entity) FROM ident WHERE kind = 'wikidata' AND "
            "((entity >= 'person:' AND entity < 'person;') OR (entity >= 'org:' AND entity < 'org;'))"
        )
        bad = json.loads(meta.get("bad_atoms") or "{}")
        m["bad_atom_lines"] = sum(bad.values())
        m["bad_atom_files"] = sorted(bad)
        m["built_at"] = meta.get("built_at")
        now = json.loads(meta.get("atoms_by_file") or "{}")

    kept, shrunk = 1.0, {}
    if against and Path(against).exists():
        try:
            with contextlib.closing(sqlite3.connect(f"{Path(against).resolve().as_uri()}?mode=ro", uri=True)) as old:
                row = old.execute("SELECT v FROM meta WHERE k = 'atoms_by_file'").fetchone()
            before = json.loads(row[0]) if row else {}
        except sqlite3.Error:
            before = {}
        for f, n in before.items():
            share = now.get(f, 0) / n if n else 1.0
            if share < 1.0:
                shrunk[f] = round(share, 4)
            kept = min(kept, share)
    m["collector_kept_share"] = kept
    m["collectors_shrunk"] = shrunk
    if timing:
        times = timing_fn(db) if timing_fn is not None else standard_timings(db)
        if times:
            m["standard_query_ms"] = times
            m["slowest_standard_query_ms"] = max(times.values())
    return m


def judge(m, floors_map):
    """[(name, value, floor, ok)] for every floor."""
    out = []
    for k, f in floors_map.items():
        if k.startswith("_") or k not in m:
            continue
        v = m[k]
        ok = v <= f if k in UPPER_BOUND_METRICS else v >= f
        out.append((k, v, f, ok))
    return out


def fmt(v):
    if isinstance(v, float) and v <= 1.5:
        return f"{100 * v:.1f}%"
    if isinstance(v, float):
        return f"{v:,.0f}"
    return f"{v:,}" if isinstance(v, int) else str(v)


def report(m, verdict):
    lines = [f"doctor: index built {m.get('built_at')}"]
    for k, v, f, ok in verdict:
        lines.append(f"  {'PASS' if ok else 'FAIL'}  {k:34} {fmt(v):>12}   floor {fmt(f)}")
    lines.append(
        f"  claims {m['claims_in_index']:,} of {m['claims_in_library']:,} in library/; named speakers "
        f"{m['named_speaker_one_person']:,} of {m['named_speaker_claims']:,} on one person; unnamed "
        f"{m['unnamed_speaker_claims']:,} (credited from the talk {m['credited_speaker_claims']:,})"
    )
    lines.append(
        f"  about: {m['about_resolved']:,} of {m['about_mentions']:,} mentions, {m['about_strings_resolved']:,} of "
        f"{m['about_strings']:,} strings; products {m['products']:,} ({m['products_with_maker']:,} with a maker)"
    )
    lines.append(
        f"  book authors: {m['book_authors']:,} people credited on {m['books_with_author']:,} of {m['books']:,} books; "
        f"{m['book_authors_one_record']:,} the same record as a person from another source "
        f"({m['book_authors_with_wikidata']:,} by a Wikidata QID matched on name and birth year); "
        f"author credits stored twice: {m['book_author_edges_doubled']:,}"
    )
    lines.append(
        f"  YouTube works dated {m['youtube_dated']:,} of {m['youtube_works']:,}; books {m['books']:,}; repo cards "
        f"{m['repo_cards']:,}; people {m['people']:,} ({m['rated_people']} rated, "
        f"{m['foundry_tiered_people']} source-tiered); speakers with namesakes {m['speakers_with_namesakes']:,}"
    )
    if "cross_domain_people" in m:
        lines.append(
            f"  linked across domains (books, papers, GitHub, YouTube/X, organisations): "
            f"{m['cross_domain_people']:,} people and {m['cross_domain_orgs']:,} orgs, "
            f"{100 * m['cross_domain_share']:.2f}% of people and orgs; {m['wikidata_entities']:,} hold a Wikidata QID"
        )
    if m.get("bad_atom_files"):
        lines.append(f"  bad atom lines in: {', '.join(m['bad_atom_files'])}")
    if m.get("collectors_shrunk"):
        lines.append(
            "  collectors smaller than last build: "
            + ", ".join(f"{k} {100 * v:.1f}%" for k, v in m["collectors_shrunk"].items())
        )
    if m.get("standard_query_ms"):
        lines.append(
            "  standard queries (ms, median of 3): "
            + ", ".join(f"{k} {v}" for k, v in m["standard_query_ms"].items())
        )
    return "\n".join(lines)


def floors(
    foundry=True,
    *,
    floors_path: Path | None = None,
    books_db: Path | None = None,
    cards_db: Path | None = None,
    counts_path: Path | None = None,
):
    if floors_path is not None:
        f = json.loads(Path(floors_path).read_text(encoding="utf-8"))
    elif FLOORS.exists():
        f = json.loads(FLOORS.read_text(encoding="utf-8"))
    else:
        f = dict(DEFAULT_FLOORS)
    if foundry:  # the floor follows the external stores when present, never dropping below configured floors
        for k, n in source_counts(books_db=books_db, cards_db=cards_db, counts_path=counts_path).items():
            if k in f:
                f[k] = max(f[k], n)
    return f


def run(
    db,
    against=None,
    timing=True,
    as_json=False,
    out=sys.stdout,
    *,
    floors_path: Path | None = None,
    library_dir: Path | None = None,
    use_source_counts: bool = True,
    books_db: Path | None = None,
    cards_db: Path | None = None,
    counts_path: Path | None = None,
    timing_fn=None,
):
    m = measure(db, against, timing, library_dir=library_dir, timing_fn=timing_fn)
    verdict = judge(
        m,
        floors(
            foundry=use_source_counts,
            floors_path=floors_path,
            books_db=books_db,
            cards_db=cards_db,
            counts_path=counts_path,
        ),
    )
    ok = all(v[3] for v in verdict)
    if as_json:
        print(
            json.dumps(
                {
                    "ok": ok,
                    "metrics": m,
                    "floors": {k: f for k, _, f, _ in verdict},
                    "failed": [k for k, _, _, good in verdict if not good],
                },
                indent=1,
                default=str,
            ),
            file=out,
        )
    else:
        print(report(m, verdict), file=out)
        print("doctor: " + ("PASS" if ok else "FAIL: " + ", ".join(k for k, _, _, good in verdict if not good)), file=out)
    return ok, m, verdict


def main(argv=None):
    ap = argparse.ArgumentParser(description="Verify join rates, schema invariants, and shrink guards on an Atlas SQLite index.")
    ap.add_argument("--db", default=str(HOME / "atlas.sqlite"), help="Path to Atlas SQLite index")
    ap.add_argument("--against", help="Prior index this one replaces (collector shrink check)")
    ap.add_argument("--floors", type=Path, default=None, help="JSON floor policy file (or ATLAS_FLOORS)")
    ap.add_argument("--repo", type=Path, default=None, help="Repository root for library/ claims count (or ATLAS_REPO)")
    ap.add_argument("--books-db", type=Path, default=None, help="Optional books.sqlite path for dynamic book floor")
    ap.add_argument("--cards-db", type=Path, default=None, help="Optional identity.sqlite path for dynamic repo_cards floor")
    ap.add_argument("--counts-cache", type=Path, default=None, help="Optional JSON cache path for source counts")
    ap.add_argument("--no-source-counts", action="store_true", help="Do not raise floors from local source databases")
    ap.add_argument("--json", action="store_true", help="Emit machine-readable JSON verdict")
    ap.add_argument("--no-timing", action="store_true", help="Skip standard query timing checks")
    a = ap.parse_args(argv)
    if not Path(a.db).exists():
        print(f"doctor: no index at {a.db}")
        return 1
    if a.floors is not None and not a.floors.exists():
        print(f"doctor: floors file not found at {a.floors}")
        return 1
    library_dir = (a.repo / "library") if a.repo is not None else None
    ok, _, _ = run(
        a.db,
        a.against,
        not a.no_timing,
        a.json,
        floors_path=a.floors,
        library_dir=library_dir,
        use_source_counts=not a.no_source_counts,
        books_db=a.books_db,
        cards_db=a.cards_db,
        counts_path=a.counts_cache,
    )
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
