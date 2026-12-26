"""Every book held in local domain stores (Project Gutenberg and Internet Archive) as a work, its authors as people.
Read-only.

  python3 engines/atlas-check/collect/books.py [--books-db PATH] [--people-db PATH] [--passages-db PATH] [--no-wikidata]

An author is joined to an existing person only where an id proves it: a people_v2 store credits the book to a
`bk:<name>|<years>` person (person_content, domain book), and that person is in the Atlas through the people_v2
collector. An author people_v2 does not know gets a Gutenberg agent id from the same name and years, so all their books
share one person. Neither is ever merged with anyone by name alone.

Wikidata lists the Project Gutenberg authors it knows (property P1938) with their birth dates. An author whose name and
birth year match exactly one of them carries that QID, so the build makes them one record with any other source that
holds the QID. The answer is cached in raw/books/wikidata_gutenberg.csv for 30 days. Pass --no-wikidata or set
ATLAS_OFFLINE=1 to stay strictly offline.

Each author is stored under the name as written ("Thomas Jefferson"), with the catalogue form ("Jefferson, Thomas") as
an alias, and each book credit is written once (the people_v2 collector leaves books held here to this collector).
"""
from __future__ import annotations

import argparse
import csv
import os
import re
import sqlite3
import sys
import time
import urllib.parse
import urllib.request
from contextlib import closing
from pathlib import Path

ENGINE_ROOT = Path(__file__).resolve().parents[1]
if str(ENGINE_ROOT) not in sys.path:
    sys.path.insert(0, str(ENGINE_ROOT))
from atoms import ATOMS, RAW, Writer, default_domains_dir, ent, fold, raw_dir  # noqa: E402


def default_books_db() -> Path:
    env = os.environ.get("ATLAS_BOOKS_DB")
    if env:
        return Path(env).expanduser()
    return default_domains_dir() / "books" / "books.sqlite"


def default_passages_db() -> Path:
    env = os.environ.get("ATLAS_PASSAGES_DB")
    if env:
        return Path(env).expanduser()
    return default_domains_dir() / "books" / "passage_summary.sqlite"


def default_people_db() -> Path:
    env = os.environ.get("ATLAS_PEOPLE_DB")
    if env:
        return Path(env).expanduser()
    return default_domains_dir() / "people" / "people_v2.sqlite"


BOOKS = default_books_db()
PASSAGES = default_passages_db()
PEOPLE = default_people_db()
NOT_PEOPLE = {"various", "anonymous", "unknown"}
ROLE = re.compile(r"\s*\[([^\]]+)\]\s*$")
YEARS = re.compile(
    r",\s*((?:BCE?\s*)?\d{1,4}\??(?:\s*BCE?)?\s*-\s*(?:\d{1,4}\??(?:\s*BCE?)?)?|(?:approximately\s+)?\d{1,4}\??-?)\s*$"
)


def ro(p: Path):
    return closing(sqlite3.connect(f"{Path(p).resolve().as_uri()}?mode=ro", uri=True))


def _has_table(db: sqlite3.Connection, name: str) -> bool:
    row = db.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)).fetchone()
    return row is not None


def parse_authors(s):
    """'Burnand, F. C. (Francis Cowley), 1836-1917 [Editor]; Various' -> [(display name, key, years, role)]."""
    out = []
    for part in (s or "").split("; "):
        part = part.strip()
        if not part:
            continue
        role = "author"
        m = ROLE.search(part)
        if m:
            role, part = m.group(1).lower(), part[:m.start()].strip()
        years = ""
        m = YEARS.search(part)
        if m:
            years, part = m.group(1).replace(" ", ""), part[:m.start()].strip()
        base = re.sub(r"\s*\([^)]*\)", "", part).strip().rstrip(",")
        if "," in base:
            last, first = [x.strip() for x in base.split(",", 1)]
            name = f"{first} {last}".strip()
        else:
            name = base
        if not name:
            continue
        out.append((name, part.lower(), years, role))
    return out


def display_name(name, pid=""):
    """A people_v2 book person's catalogue name ("Jefferson, Thomas") as written ("Thomas Jefferson")."""
    if not str(pid).startswith("bk:") or "," not in (name or ""):
        return name
    got = parse_authors(name)
    return got[0][0] if got else name


WDQS = "https://query.wikidata.org/sparql"
QUERY = """SELECT ?p ?birth ?label WHERE { ?p wdt:P1938 ?g . OPTIONAL { ?p wdt:P569 ?birth }
  OPTIONAL { ?p rdfs:label ?label . FILTER(lang(?label) = "en") } }"""


def wikidata_authors(max_age_days=30, *, cache_path: Path | None = None, allow_network: bool = True, raw_base=None):
    """{(folded name, birth year): QID or None when two share it}, for everyone Wikidata says is a Gutenberg author."""
    cache = Path(cache_path) if cache_path is not None else raw_dir("books", raw_base=raw_base) / "wikidata_gutenberg.csv"
    offline = not allow_network or bool(os.environ.get("ATLAS_OFFLINE"))
    if not offline and (not cache.exists() or time.time() - cache.stat().st_mtime > max_age_days * 86400):
        req = urllib.request.Request(
            WDQS + "?" + urllib.parse.urlencode({"query": QUERY}),
            headers={"User-Agent": "atlas-books/1.0 (read-only, cached monthly)", "Accept": "text/csv"},
        )
        for attempt in range(3):
            try:
                with urllib.request.urlopen(req, timeout=300) as r:
                    body = r.read()
                cache.parent.mkdir(parents=True, exist_ok=True)
                tmp = cache.with_suffix(".partial")
                tmp.write_bytes(body)
                tmp.replace(cache)
                break
            except Exception as e:  # no answer: keep the last cache, or no QIDs this run
                print(f"books: Wikidata query failed ({type(e).__name__}), attempt {attempt + 1}", file=sys.stderr)
                time.sleep(30)
    if not cache.exists():
        return {}
    out = {}
    with open(cache, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            m = re.match(r"(-?)0*(\d{1,4})-", row.get("birth") or "")
            if not m or not row.get("label"):
                continue
            qid = row["p"].rsplit("/", 1)[1]
            key = (fold(row["label"]), ("-" if m.group(1) else "") + m.group(2))
            out[key] = None if key in out and out[key] != qid else qid
    return out


def birth_year(years):
    m = re.match(r"(BCE?)?\s*(\d{1,4})(\s*BCE?)?(?:\?)?(?:-|$)", years or "")
    return None if not m or "?" in (years or "").split("-")[0] else ("-" if (m.group(1) or m.group(3)) else "") + m.group(2)


def author(name, key, years, ids, wd):
    """The author's entity, with a QID when name and birth year match exactly one Wikidata Gutenberg author."""
    full = re.search(r"\(([^)]+)\)", key)  # "burnand, f. c. (francis cowley)" -> also try "Francis Cowley Burnand"
    names = [name] + ([f"{full.group(1)} {name.split()[-1]}"] if full and name.split() else [])
    b = birth_year(years)
    for n in names:
        q = wd.get((fold(n), b)) if b else None
        if q:
            return ent("person", name, wikidata=q, **ids)
    return ent("person", name, **ids)


def collect_books(
    *,
    books_db: Path,
    people_db: Path | None = None,
    passages_db: Path | None = None,
    atoms_dir: Path | None = None,
    raw_base: Path | None = None,
    wikidata_cache: Path | None = None,
    allow_network: bool = True,
):
    wd = wikidata_authors(cache_path=wikidata_cache, allow_network=allow_network, raw_base=raw_base)
    n_wd = 0
    credited, known = {}, set()
    if people_db is not None and Path(people_db).exists():
        with ro(people_db) as pv:
            cols = {r[1] for r in pv.execute("PRAGMA table_info(person)")}
            by_expr = "p.birth_year" if "birth_year" in cols else "NULL"
            for pid, gid, role, name, by in pv.execute(
                f"SELECT c.person_id, c.content_ref, c.role, p.name, {by_expr} FROM person_content c "
                "JOIN person p USING (person_id) WHERE c.domain = 'book' AND p.state IN ('linked', 'tracked')"
            ):
                credited.setdefault(str(gid), []).append((pid, role, name, by))
            known = {r[0] for r in pv.execute("SELECT person_id FROM person WHERE person_id LIKE 'bk:%'")}
    passages = {}
    if passages_db is not None and Path(passages_db).exists():
        with ro(passages_db) as ps:
            passages = {
                str(g): (n, w) for g, n, w in ps.execute("SELECT gid, passage_count, word_count FROM book_passages")
            }
    n_books = n_by_id = n_by_agent = 0
    with ro(books_db) as db, Writer("books", reset=True, atoms_dir=atoms_dir) as w:
        subjects = {}
        if _has_table(db, "book_subject"):
            for gid, subj in db.execute("SELECT gid, subject FROM book_subject ORDER BY gid, subject"):
                subjects.setdefault(str(gid), []).append(subj)
        book = ent("topic", "work:book")
        author_kind = ent("topic", "person:book author")
        aliased = set()
        for gid, title, authors, lang, issued in db.execute(
            "SELECT gid, title, authors, language, issued FROM book ORDER BY gid"
        ):
            gid = str(gid)
            url = f"https://www.gutenberg.org/ebooks/{gid}"
            wk = ent("work", " ".join((title or f"Gutenberg {gid}").split())[:300], url=url, gutenberg=gid)
            extra = {"language": lang, "gutenberg_issued": issued, "subjects": subjects.get(gid, [])[:6]}
            if gid in passages:
                extra.update(passages=passages[gid][0], words=passages[gid][1])
            w.add(wk, "kind_of", book, url, **{k: v for k, v in extra.items() if v})
            n_books += 1
            credits = []
            if gid in credited:  # people_v2 already says who wrote it: the same person ids its collector emits
                for pid, role, name, by in credited[gid]:
                    shown = display_name(name, pid)
                    key = pid[3:].split("|")[0] if pid.startswith("bk:") else (name or "").lower()
                    years = pid.split("|", 1)[1] if pid.startswith("bk:") and "|" in pid else (str(by) if by else "")
                    credits.append((author(shown, key, years, {"people_v2": pid}, wd), name, role, 0.95))
                    n_by_id += 1
            else:
                for name, key, years, role in parse_authors(authors):
                    if key in NOT_PEOPLE or name.lower() in NOT_PEOPLE:
                        continue
                    pid = f"bk:{key}|{years}"
                    ids = {"people_v2": pid} if pid in known else {"gutenberg_agent": f"{key}|{years}"}
                    written = next(
                        (p.strip()[:len(key)] for p in (authors or "").split("; ") if p.strip().lower().startswith(key)),
                        None,
                    )
                    credits.append((author(name, key, years, ids, wd), written, role, 0.9))
                    n_by_agent += 1
            for who, catalogue, role, conf in credits:
                w.add(who, "authored", wk, url, role=role, conf=conf)
                n_wd += "wikidata" in who["ids"]
                if who["ids"].get("people_v2", "").startswith("bk:") or "gutenberg_agent" in who["ids"]:
                    seen_as = catalogue
                    if seen_as and seen_as != who["name"] and (str(who["ids"]), seen_as) not in aliased:
                        aliased.add((str(who["ids"]), seen_as))  # the catalogue form, as an alias (never the shown name)
                        w.add(ent("person", seen_as, **who["ids"]), "kind_of", author_kind, url, alias=True)
        if _has_table(db, "book_external"):
            for ext, title, year, lang in db.execute(
                "SELECT ext_id, title, year, language FROM book_external ORDER BY ext_id"
            ):
                url = f"https://archive.org/details/{ext}"
                w.add(
                    ent("work", " ".join((title or ext).split())[:300], url=url),
                    "kind_of",
                    book,
                    url,
                    at=year,
                    language=lang,
                    source="internet_archive",
                )
                n_books += 1
        return {
            "books": n_books,
            "by_id": n_by_id,
            "by_agent": n_by_agent,
            "wikidata": n_wd,
            "atoms": w.n,
            "path": w.path,
        }


def main(argv=None):
    ap = argparse.ArgumentParser(description="Collect books and author credits from local SQLite stores as Atlas atoms.")
    ap.add_argument("--books-db", type=Path, default=None, help="Path to books.sqlite (or ATLAS_BOOKS_DB)")
    ap.add_argument("--people-db", type=Path, default=None, help="Path to people_v2.sqlite (or ATLAS_PEOPLE_DB)")
    ap.add_argument("--passages-db", type=Path, default=None, help="Path to passage_summary.sqlite (or ATLAS_PASSAGES_DB)")
    ap.add_argument("--atlas-home", type=Path, default=None, help="Atlas home directory (or ATLAS_HOME)")
    ap.add_argument("--wikidata-cache", type=Path, default=None, help="Optional CSV cache of Wikidata Gutenberg authors")
    ap.add_argument("--no-wikidata", action="store_true", help="Do not fetch Wikidata over the network (use cache if present)")
    args = ap.parse_args(argv)
    books_db = args.books_db or default_books_db()
    people_db = args.people_db or default_people_db()
    passages_db = args.passages_db or default_passages_db()
    atoms_dir = (args.atlas_home / "atoms") if args.atlas_home is not None else ATOMS
    raw_base = (args.atlas_home / "raw") if args.atlas_home is not None else RAW
    res = collect_books(
        books_db=books_db,
        people_db=people_db,
        passages_db=passages_db,
        atoms_dir=atoms_dir,
        raw_base=raw_base,
        wikidata_cache=args.wikidata_cache,
        allow_network=not args.no_wikidata,
    )
    print(
        f"books: {res['books']} books, {res['by_id']} author credits joined by people_v2 id, "
        f"{res['by_agent']} by Gutenberg agent, {res['wikidata']} carrying a Wikidata QID (name and birth year); "
        f"{res['atoms']} atoms -> {res['path']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
