"""The atom: one dated, sourced fact. Every Atlas collector writes atoms through `Writer`; builders read them.
Standard library only, portable across Linux and macOS hosts.

All storage paths are configurable via environment variables (`ATLAS_HOME`, `ATLAS_DOMAINS_DIR`, `ATLAS_REPO`,
`ATLAS_STAGE`, `ATLAS_STAGE_KEEP_FREE`, `ATLAS_COLLECT_FULL`) or explicit function parameters.
"""
from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import os
import re
import shutil
import sqlite3
import tempfile
import time
import unicodedata
from pathlib import Path


def default_home() -> Path:
    env = os.environ.get("ATLAS_HOME")
    if env:
        return Path(env).expanduser()
    xdg = os.environ.get("XDG_DATA_HOME")
    base = Path(xdg).expanduser() if xdg else (Path.home() / ".local" / "share")
    return base / "atlas"


def default_domains_dir() -> Path:
    env = os.environ.get("ATLAS_DOMAINS_DIR")
    if env:
        return Path(env).expanduser()
    return default_home() / "domains"


def default_repo() -> Path:
    env = os.environ.get("ATLAS_REPO")
    if env:
        return Path(env).expanduser()
    return Path.cwd()


HOME = default_home()
ATOMS = HOME / "atoms"
RAW = HOME / "raw"
STAGE = HOME / "stage"  # private copies of the stores a collector reads (store()); rebuild.py empties it after each one
# Bytes the disk under STAGE keeps free after a copy so staging never exhausts host disk space.
STAGE_KEEP_FREE = float(os.environ.get("ATLAS_STAGE_KEEP_FREE", 6e9))
REPO = default_repo()
SEEDS = REPO / "atlas" / "seeds"

TYPES = {"person", "org", "venue", "work", "topic"}
PREDICATES = {
    "affiliated",    # person -> org (start/end)
    "founded",       # person -> org
    "member_of",     # person -> org (e.g. public member of a GitHub org)
    "authored",      # person -> work (paper, repo, post)
    "appeared_in",   # person -> work (talk, episode), x.role: speaker | guest | host | panelist
    "spoke_at",      # person -> venue (derived from appeared_in + published_at, or stated directly)
    "hosts",         # person -> venue
    "published_at",  # work -> venue
    "made_by",       # work -> org (a model, product or repo an org shipped)
    "owned_by",      # work -> person or org (e.g. a GitHub repository's owner)
    "part_of",       # org -> org (sub-lab), venue -> venue (an edition of a series)
    "runs",          # org -> venue (a lab's own channel, a company's conference)
    "about",         # work -> topic
    "said",          # person -> work (a distilled claim's source; x.claims = count)
    "kind_of",       # any -> topic named "<type>:<kind>", e.g. venue -> "venue:podcast", org -> "org:frontier-lab"
    "same_as",       # any -> the same thing as another source types it: people_v2 lists every YouTube channel as a
                     # person; Wikidata says some are an organisation's. The build makes one entity of the object's type
}
ID_KINDS = {
    "speaker", "openalex", "orcid", "wikidata", "ror", "github", "youtube_channel", "youtube_video",
    "youtube_playlist", "x", "url", "openreview", "dblp", "semantic_scholar", "people_v2", "aie", "slug",
    "rss", "arxiv", "doi",
    "product",          # a product, model or tool listed in atlas/seeds/products.json (its slug)
    "gutenberg",        # a Project Gutenberg book number
    "gutenberg_agent",  # a Gutenberg author people_v2 does not know: "<last, first>|<years>"
    "lei",              # a company's Legal Entity Identifier (from Wikidata, P1278)
}
# The collection an id of a person or an organisation originates from. A record holding ids from two is linked across
# domains (the doctor counts them): the book author with a GitHub account, the lab with a ROR id and an X account.
# wikidata is the spine that joins them, not a domain of its own; url and slug name no collection.
DOMAINS = {
    "gutenberg_agent": "books",
    "orcid": "papers",
    "dblp": "papers",
    "semantic_scholar": "papers",
    "openreview": "papers",
    "github": "github",
    "youtube_channel": "youtube_x",
    "youtube_playlist": "youtube_x",
    "x": "youtube_x",
    "speaker": "youtube_x",
    "aie": "youtube_x",
    "ror": "organisations",
    "lei": "organisations",
}
PEOPLE_V2_DOMAINS = {"bk": "books", "gh": "github", "yt": "youtube_x"}  # people_v2 ids indicate source domain
# Ids only a person holds: a scholar's or a book author's (people_v2 "bk:", an OpenAlex "A" author), a speaker we
# list, a human's QID, a person's slug. A record holding one is someone, so a same_as never makes it an organisation.
PERSON_ONLY = {"orcid", "dblp", "semantic_scholar", "openreview", "gutenberg_agent", "aie", "wikidata", "slug"}


def fold(s):
    """Lowercase ASCII fold for matching: 'Łukasz Nowak' -> 'lukasz nowak'."""
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]+", " ", s)).strip()


def speaker_name(name):
    """Fold case and accents without dropping non-Latin speaker names."""
    chars = unicodedata.normalize("NFKD", name.casefold())
    text = "".join(c for c in chars if not unicodedata.combining(c))
    return " ".join(re.findall(r"[^\W_]+", text)) or name.strip().casefold()


def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", fold(s)).strip("-")


def domain(type_, kind, value):
    """The domain (DOMAINS) an id of a person or an organisation belongs to, or None. An OpenAlex id is an author
    (papers) on a person and an institution (organisations) on an organisation."""
    if kind == "openalex":
        return "papers" if type_ == "person" else "organisations"
    if kind == "people_v2":
        return PEOPLE_V2_DOMAINS.get((value or "").split(":", 1)[0])
    return DOMAINS.get(kind)


def person_only(kind, value):
    """True for an id of a person record that proves the record is an individual (PERSON_ONLY)."""
    return kind in PERSON_ONLY or (kind == "openalex" and value[:1] == "A") or (kind == "people_v2" and value[:3] == "bk:")


ORG_SUFFIX = re.compile(r"\b(inc|llc|ltd|limited|pbc|corp|corporation|co|gmbh|sa|sas|plc|the)\b")


def org_key(name):
    """'Example Labs, PBC' and 'example labs' -> 'example labs'; '(United States)' country tags dropped."""
    n = re.sub(r"\([^)]*\)", " ", name or "")
    return re.sub(r"\s+", " ", ORG_SUFFIX.sub(" ", fold(n))).strip()


def ent(type_, name, **ids):
    """An entity reference: ent('person', 'Alex Rivera', openalex='A50...')."""
    assert type_ in TYPES, type_
    bad = set(ids) - ID_KINDS
    assert not bad, f"unknown id kinds {bad}"
    return {"type": type_, "name": (name or "").strip(), "ids": {k: str(v) for k, v in ids.items() if v}}


class Writer:
    """Append atoms for one collector. Use as a context manager; `reset=True` starts the file over."""

    def __init__(self, collector, reset=False, *, path=None, atoms_dir=None):
        base = Path(atoms_dir) if atoms_dir is not None else ATOMS
        self.path = Path(path) if path is not None else base / f"{collector}.jsonl"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.by = collector
        self.n = 0
        # A reset writes beside the old file and replaces it only on a clean close, so a build never reads half a run.
        self.reset = reset
        self.kept = False  # set by close(keep_identical=True) or discard(): the old atoms file stayed
        self.tmp = self.path.with_name(self.path.name + ".partial") if reset else self.path
        self.f = open(self.tmp, "w" if reset else "a", encoding="utf-8")

    def add(self, s, p, o, src, at=None, start=None, end=None, conf=1.0, **x):
        """Write one atom; returns its line (without the newline)."""
        assert p in PREDICATES, p
        assert s.get("name") or s.get("ids"), s
        assert o.get("name") or o.get("ids"), o
        a = {"s": s, "p": p, "o": o, "src": src, "by": self.by, "conf": round(conf, 3)}
        for k, v in (("at", at), ("start", start), ("end", end)):
            if v:
                a[k] = str(v)
        if x:
            a["x"] = x
        line = json.dumps(a, ensure_ascii=False)
        self.f.write(line + "\n")
        self.n += 1
        return line

    def close(self, ok=True, keep_identical=False):
        """Finish: a reset Writer's new file replaces the old one. With keep_identical, new atoms that are byte for
        byte the old file are dropped and the old file is kept as it was (self.kept)."""
        if self.f.closed:
            return
        self.f.close()
        if self.reset and ok:
            if keep_identical and same_bytes(self.path, self.tmp):
                self.tmp.unlink()
                self.kept = True
            else:
                self.tmp.replace(self.path)

    def discard(self):
        """Close and leave the atoms file as it was: the caller knows the new atoms are the old ones."""
        if not self.f.closed:
            self.f.close()
        if self.reset:
            self.tmp.unlink(missing_ok=True)
        self.kept = True

    def __enter__(self):
        return self

    def __exit__(self, exc_type, *e):
        self.close(ok=exc_type is None)


def same_bytes(a, b):
    a, b = Path(a), Path(b)
    if not a.exists() or not b.exists() or a.stat().st_size != b.stat().st_size:
        return False
    with open(a, "rb") as x, open(b, "rb") as y:
        while True:
            p, q = x.read(1 << 20), y.read(1 << 20)
            if p != q:
                return False
            if not p:
                return True


def stamp(path):
    """[inode, size, mtime in ns] of a file, None when it is missing: what says a file changed without reading it."""
    try:
        st = os.stat(path)
    except FileNotFoundError:
        return None
    return [st.st_ino, st.st_size, st.st_mtime_ns]


def young(mtime_ns):
    """Was this file written so shortly before now that one more write could leave the same time on it? Linux moves the
    time of its files in ticks of some milliseconds, other file systems in up to two seconds. git checks the same."""
    return mtime_ns > time.time_ns() - 2 * 10**9


def sha256_file(path, chunk=8 << 20):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(chunk), b""):
            h.update(block)
    return h.hexdigest()


def seen(path):
    """Its stamp, and for a young file its hash too: the stamp alone would miss a rewrite of the same length."""
    st = stamp(path)
    return [*st, sha256_file(path)] if st and young(st[2]) else st


def as_seen(path, was):
    """Is the file still what `seen` told then?"""
    return stamp(path) == (was and was[:3]) and (not was or len(was) == 3 or sha256_file(path) == was[3])


class Inputs:
    """Lets a collector skip a run when nothing it reads has changed. After a clean run `save` records, beside the
    atoms (atoms/.state/<collector>.json), the stamp of every input file (a SQLite database's -wal too, where its
    commits land first; with the hash of one written within the last 2 seconds), a hash of the collector's code and
    the stamp of the atoms file it wrote. `unchanged` returns that record when all of it still holds, so the atoms on
    disk are what a run now would write. A file another program replaced or edited, or a run that died before `save`,
    means collecting again. ATLAS_COLLECT_FULL=1 always collects.

        inputs = Inputs("people_v2", [DB, BOOKS], code=[__file__])   # before reading anything: a write that lands
        last = inputs.unchanged()                                    # mid-run shows up as a new stamp next run
        ...collect...
        inputs.save(atoms=w.n)
    """

    def __init__(self, collector, files, code=(), *, atoms_dir=None):
        base = Path(atoms_dir) if atoms_dir is not None else ATOMS
        self.path = base / ".state" / f"{collector}.json"
        self.atoms = base / f"{collector}.jsonl"
        files = [Path(f) for f in files if f is not None]
        files += [f.with_name(f.name + "-wal") for f in files if f.suffix in (".sqlite", ".db")]
        h = hashlib.sha256()
        for c in sorted({str(Path(c).resolve()) for c in (*code, __file__)}):
            h.update(Path(c).read_bytes())
        self.key = {"files": {str(f): seen(f) for f in files}, "code": h.hexdigest()}

    def last(self):
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def unchanged(self):
        last = self.last()
        if os.environ.get("ATLAS_COLLECT_FULL") or not last:
            return None
        key = last.get("key") or {}
        files = key.get("files") or {}
        if key.get("code") != self.key["code"] or files.keys() != self.key["files"].keys():
            return None
        if not all(as_seen(f, was) for f, was in files.items()):
            return None
        if last.get("atoms_stamp") != stamp(self.atoms) or not self.atoms.exists():
            return None
        return last

    def save(self, **counts):
        """Record a clean run: call it after the Writer closed, so the atoms file is the one this run leaves."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        rec = {
            "at": time.strftime("%Y-%m-%d %H:%M", time.gmtime()),
            "key": self.key,
            "atoms_stamp": stamp(self.atoms),
            **counts,
        }
        tmp = self.path.with_name(self.path.name + ".partial")
        tmp.write_text(json.dumps(rec, indent=1) + "\n", encoding="utf-8")
        tmp.replace(self.path)
        return rec


def stage(path, chunk=8 << 20, *, stage_dir=None, keep_free=None):
    """(copy, note): a private copy of a SQLite store under STAGE made with one sequential read, or (None, why not).

    External SQLite stores may sit on slow or shared storage where random 4 KiB page seeks stall under contention,
    whereas 8 MiB sequential copies run at full disk throughput. A copy is made only when no commit waits in a -wal,
    when the disk under STAGE keeps STAGE_KEEP_FREE after it, and is kept only when the store did not change under it.
    ATLAS_STAGE=off reads every store where it is."""
    src = Path(path).resolve()
    wal = src.with_name(src.name + "-wal")
    if os.environ.get("ATLAS_STAGE") == "off":
        return None, "staging off"
    if (stamp(wal) or [0, 0])[1]:
        return None, "commits wait in its -wal"
    size = src.stat().st_size
    target_stage = Path(stage_dir) if stage_dir is not None else STAGE
    min_free = STAGE_KEEP_FREE if keep_free is None else keep_free
    target_stage.mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(target_stage).free
    if free - size < min_free:
        return None, f"{free / 1e9:.1f} GB free, too little to copy {size / 1e9:.1f} GB"
    before, t = stamp(src), time.monotonic()
    dst = Path(tempfile.mkdtemp(prefix=f"{src.stem}-", dir=target_stage)) / src.name
    try:
        with open(src, "rb", buffering=0) as a, open(dst, "wb") as b:
            with contextlib.suppress(AttributeError, OSError):
                fcntl.fcntl(a, fcntl.F_NOCACHE, 1)  # macOS: read past page cache, leave other jobs' pages be
            while buf := a.read(chunk):
                b.write(buf)
    except BaseException:
        shutil.rmtree(dst.parent, ignore_errors=True)
        raise
    if stamp(src) != before or (stamp(wal) or [0, 0])[1]:
        shutil.rmtree(dst.parent, ignore_errors=True)
        return None, "it changed while it was copied"
    return dst, f"staged {size / 2**30:.2f} GiB in {time.monotonic() - t:.0f}s"


@contextlib.contextmanager
def store(path, *, stage_dir=None, keep_free=None):
    """A read-only connection to a SQLite store, and a note on how it is read: from a copy stage() made (removed on
    the way out) or, when it made none, from the store where it is."""
    copy, note = stage(path, stage_dir=stage_dir, keep_free=keep_free)
    uri = f"{copy.as_uri()}?immutable=1" if copy else f"{Path(path).resolve().as_uri()}?mode=ro"
    try:
        with contextlib.closing(sqlite3.connect(uri, uri=True)) as db:
            yield db, f"{Path(path).name} {note}" if copy else f"{Path(path).name} read in place ({note})"
    finally:
        if copy:
            shutil.rmtree(copy.parent, ignore_errors=True)


def raw_dir(collector, *, raw_base=None):
    d = (Path(raw_base) if raw_base is not None else RAW) / collector
    d.mkdir(parents=True, exist_ok=True)
    return d


def read_atoms(path):
    with open(path, encoding="utf-8") as f:
        for line in f:
            if line.strip():
                yield json.loads(line)
