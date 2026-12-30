"""Optional read-only SQLite FTS5 bridge for searching a local primary-source text archive.

Provides zero-token, sub-50ms search over harvested primary sources (transcripts, essays, letters,
books, papers) when a person or topic has few or zero distilled claims yet.

Always fails open (returns [] / None) if the optional SQLite file is absent (e.g. in CI).
Callers bring their own data and optional alias map. Stdlib only.
"""
from __future__ import annotations

import os
import re
import sqlite3
from pathlib import Path


def _default_know() -> Path:
    env = os.environ.get("PEOPLE_GRAPH_KNOWLEDGE")
    if env:
        return Path(env)
    xdg = os.environ.get("XDG_DATA_HOME")
    return (Path(xdg) if xdg else Path.home() / ".local/share") / "people-graph"


KNOW = _default_know()

# Optional canonical slug -> {"names": [...], "slugs": [...]} mapping supplied by callers.
ALIASES: dict[str, dict[str, list[str]]] = {}


def default_db(know: Path | None = None, extra_paths: tuple[Path, ...] = ()) -> Path | None:
    """Locate the optional bulk FTS5 SQLite index if present on this machine."""
    env = os.environ.get("PEOPLE_GRAPH_BULK_DB")
    if env is not None:
        p = Path(env)
        return p if env and p.is_file() else None
    k = know or _default_know()
    candidates = (*extra_paths, k / "god-source-bulk-fts.sqlite")
    for cand in candidates:
        if cand.is_file():
            return cand
    return None


def _connect(db_path: Path | str | None = None, extra_paths: tuple[Path, ...] = ()) -> sqlite3.Connection | None:
    p = Path(db_path) if db_path else default_db(extra_paths=extra_paths)
    if not p or not p.is_file():
        return None
    try:
        return sqlite3.connect(f"file:{p}?mode=ro", uri=True, timeout=2.0)
    except sqlite3.Error:
        return None


def canonical_slug(person: str, aliases: dict[str, dict[str, list[str]]] | None = None) -> str:
    table = ALIASES if aliases is None else aliases
    pl = (person or "").strip().lower()
    if pl in table:
        return pl
    for slug, info in table.items():
        if pl in info.get("slugs", ()) or pl in info.get("names", ()):
            return slug
    return pl


def slugs_for(person: str, aliases: dict[str, dict[str, list[str]]] | None = None) -> list[str]:
    table = ALIASES if aliases is None else aliases
    pl = (person or "").strip().lower()
    if not pl:
        return []
    canon = canonical_slug(pl, table)
    out = [pl]
    if canon in table:
        out += [canon] + list(table[canon].get("slugs", ()))
    return list(dict.fromkeys(out))


def name_words_for(person: str, aliases: dict[str, dict[str, list[str]]] | None = None) -> set[str]:
    table = ALIASES if aliases is None else aliases
    canon = canonical_slug(person, table)
    raw = [person, canon]
    if canon in table:
        raw += list(table[canon].get("names", ())) + list(table[canon].get("slugs", ()))
    return {w.lower() for n in raw for w in re.split(r"[\s._-]+", n or "") if len(w) > 1}


def find_people(
    q: str,
    db_path: Path | str | None = None,
    aliases: dict[str, dict[str, list[str]]] | None = None,
    extra_paths: tuple[Path, ...] = (),
) -> list[str]:
    """Match people mentioned in a natural-language question via aliases or DB speaker_name."""
    table = ALIASES if aliases is None else aliases
    ql = (q or "").lower()
    if not ql:
        return []
    hits: list[str] = []
    for slug, info in table.items():
        cands = [slug.replace("-", " ")] + list(info.get("names", ()))
        if any(n and re.search(rf"\b{re.escape(n.lower())}\b", ql) for n in cands):
            hits.append(slug)
    if hits:
        return hits
    con = _connect(db_path, extra_paths=extra_paths)
    if not con:
        return []
    try:
        for slug, name in con.execute("SELECT DISTINCT speaker_slug, speaker_name FROM doc WHERE speaker_name IS NOT NULL"):
            nl = (name or "").strip().lower()
            if " " in nl and len(nl) >= 6 and re.search(rf"\b{re.escape(nl)}\b", ql):
                hits.append(canonical_slug(slug or nl.replace(" ", "-"), table))
    except sqlite3.Error:
        return []
    finally:
        con.close()
    return list(dict.fromkeys(hits))


def _safe_fts_query(raw: str) -> str:
    """Ensure a query string is valid for FTS5 MATCH; fallback to OR-quoted alphanumeric tokens."""
    s = (raw or "").strip()
    if not s:
        return ""
    if '"' in s and (" OR " in s or " AND " in s):
        return s
    toks = list(dict.fromkeys(re.findall(r"[a-z0-9]{2,}", s.lower())))
    return " OR ".join(f'"{t}"' for t in toks[:16])


PASSAGE = 700  # characters: enough to follow the point without opening the link


def _passage(text: str, query: str) -> str:
    """The stretch of a chunk that holds most of the words asked for, cut at spaces."""
    text = re.sub(r"\s+", " ", text or "").strip()
    if len(text) <= PASSAGE:
        return text
    low = text.lower()
    stems = {w[:5] for w in re.findall(r"[a-z0-9]{4,}", (query or "").lower())}
    at = max(range(0, len(text) - PASSAGE // 2, PASSAGE // 4), key=lambda i: (sum(w in low[i:i + PASSAGE] for w in stems), -i))
    cut = text[at:at + PASSAGE]
    return ("…" + cut.split(" ", 1)[-1] if at else cut).rsplit(" ", 1)[0] + "…"


def search(
    query: str,
    person: str | None = None,
    limit: int = 8,
    db_path: Path | str | None = None,
    aliases: dict[str, dict[str, list[str]]] | None = None,
    extra_paths: tuple[Path, ...] = (),
) -> list[dict]:
    """Search the bulk FTS5 SQLite index read-only. Returns [] if DB is missing or query empty."""
    table = ALIASES if aliases is None else aliases
    fq = _safe_fts_query(query)
    if not fq or limit <= 0:
        return []
    con = _connect(db_path, extra_paths=extra_paths)
    if not con:
        return []
    try:
        sql = (
            "SELECT d.id, d.speaker_slug, d.speaker_name, d.source, d.pillar, d.title, d.date, d.url, "
            "f.text "
            "FROM doc_fts f JOIN doc d ON d.id = f.id WHERE doc_fts MATCH ?"
        )
        args: list = [fq]
        if person:
            slugs = slugs_for(person, table)
            canon = canonical_slug(person, table)
            names = [canon.replace("-", " ")] + list(table.get(canon, {}).get("names", ()))
            marks = ",".join("?" * len(slugs))
            like_clauses = " OR ".join("lower(d.speaker_name) LIKE ?" for _ in names)
            sql += f" AND (lower(d.speaker_slug) IN ({marks}) OR {like_clauses})"
            args += slugs + [f"%{n.lower()}%" for n in names]
        sql += " ORDER BY bm25(doc_fts) LIMIT ?"
        args.append(limit * 2)
        try:
            rows = con.execute(sql, args).fetchall()
        except sqlite3.OperationalError:
            toks = list(dict.fromkeys(re.findall(r"[a-z0-9]{2,}", (query or "").lower())))
            if not toks:
                return []
            args[0] = " OR ".join(f'"{t}"' for t in toks[:12])
            rows = con.execute(sql, args).fetchall()
    except sqlite3.Error:
        return []
    finally:
        con.close()

    seen: set[tuple[str, str]] = set()
    out: list[dict] = []
    for doc_id, sp_slug, sp_name, src, pillar, title, dt, url, text in rows:
        key = (doc_id or "", text or "")
        if key in seen:
            continue
        seen.add(key)
        out.append({
            "id": doc_id,
            "person": canonical_slug(sp_slug or "", table),
            "speaker": sp_slug or "",
            "speaker_name": sp_name or sp_slug or "",
            "source": src or "bulk-fts",
            "pillar": pillar or "",
            "title": title or "",
            "date": dt or "",
            "url": url or "",
            "text": _passage(text, query),
            "kind": "bulk-fts",
        })
        if len(out) >= limit:
            break
    return out


def stats(db_path: Path | str | None = None, extra_paths: tuple[Path, ...] = ()) -> dict | None:
    """Return summary counts for the bulk FTS5 SQLite index, or None if unavailable."""
    p = Path(db_path) if db_path else default_db(extra_paths=extra_paths)
    con = _connect(p, extra_paths=extra_paths)
    if not con:
        return None
    try:
        docs, speakers, chars, sources = con.execute(
            "SELECT COUNT(*), COUNT(DISTINCT speaker_slug), COALESCE(SUM(chars), 0), COUNT(DISTINCT source) FROM doc"
        ).fetchone()
        chunks = con.execute("SELECT COUNT(*) FROM doc_fts").fetchone()[0]
        return {
            "path": str(p),
            "docs": docs,
            "chunks": chunks,
            "speakers": speakers,
            "chars": chars,
            "sources": sources,
        }
    except sqlite3.Error:
        return None
    finally:
        con.close()
