"""Rank claims by who said them, when, and how important they are: person weight x recency x importance.

Reads ranking parameters from watchlist/ranking.json, ratings from watchlist/ratings.json and
watchlist/links.json, and attention weights from graph/weights.jsonl under the configured repo root.

Per person and question, only the newest statement is the current view. Older ones are kept as
history and capped so they never outrank the person's newer view. Stdlib only.
"""
from __future__ import annotations

import json
import math
import os
import re
from datetime import date as _date
from functools import lru_cache
from pathlib import Path

REPO = Path(os.environ.get("PEOPLE_GRAPH_REPO", "."))
TIER_W = {"S": 4, "A": 3, "B": 2, "C": 1}


def _repo_str(repo: str | Path | None) -> str:
    return str(REPO if repo is None else repo)


def _load(p: Path, empty):
    return json.loads(p.read_text()) if p.exists() else empty


@lru_cache(maxsize=4)
def conf(repo: str | None = None):
    return _load(Path(_repo_str(repo)) / "watchlist/ranking.json", {})


@lru_cache(maxsize=4)
def ratings(repo: str | None = None):
    return _load(Path(_repo_str(repo)) / "watchlist/ratings.json", {"areas": {}, "people": {}})


@lru_cache(maxsize=4)
def links(repo: str | None = None):
    return _load(Path(_repo_str(repo)) / "watchlist/links.json", {})


@lru_cache(maxsize=4)
def weights(repo: str | None = None):
    """{slug: {"parts": {...}, "tier": ...}} from graph/weights.jsonl."""
    p = Path(_repo_str(repo)) / "graph/weights.jsonl"
    out = {}
    if p.exists():
        for line in p.read_text().splitlines():
            if line.strip():
                r = json.loads(line)
                out[r["slug"]] = r
    return out


_AREA_WORD_RE = re.compile(r"[a-z0-9][a-z0-9+#.-]*")


@lru_cache(maxsize=4096)
def _areas_for_cached(joined: str, repo: str) -> tuple[str, ...]:
    words = set(_AREA_WORD_RE.findall(joined))
    blob = " " + joined.replace("-", " ") + " "
    scored = []
    for area, a in ratings(repo).get("areas", {}).items():
        hit = sum(1 for k in a.get("keywords", []) if (k in words if " " not in k else f" {k} " in blob))
        if hit:
            scored.append((hit, area))
    scored.sort(reverse=True)
    return tuple(a for h, a in scored if h >= max(1, scored[0][0] // 2))[:2] if scored else ()


def areas_for(texts, repo: str | None = None):
    """The rating areas a question (or a claim's tags) is about: areas whose keywords appear in the text."""
    joined = " ".join(str(t) for t in texts if t).lower()
    if not joined:
        return []
    return list(_areas_for_cached(joined, _repo_str(repo)))


def rating(slug, areas=(), repo: str | None = None):
    """Owner rating of one person: (tier, area). When `areas` is given, only a rating in one of those areas applies
    (no cross-area S-tier spillover from unrelated domains). When `areas` is empty, return their best rating."""
    rpath = _repo_str(repo)
    rs = ratings(rpath).get("people", {}).get(slug, [])
    if areas:
        for area in areas:
            for r in rs:
                if r.get("area") == area and r.get("tier") in TIER_W:
                    return r["tier"], area
        return None, None
    best = [(TIER_W.get(r.get("tier"), 0), r.get("tier"), r.get("area")) for r in rs]
    entry = links(rpath).get(slug, {}) or {}
    lr = entry.get("rating") or {}
    if (entry.get("kind") != "channel" or entry.get("host_person")) and lr.get("tier"):
        best.append((TIER_W.get(lr["tier"], 0), lr["tier"], "overall"))
    best = [b for b in best if b[0]]
    if not best:
        return None, None
    _, tier, area = max(best)
    return tier, area


def person_weight(slug, areas=(), repo: str | None = None):
    """(weight, tier, area). Rating first; attention parts break ties inside a tier."""
    rpath = _repo_str(repo)
    w = conf(rpath).get("weight", {})
    tier, area = rating(slug, areas, rpath)
    parts = (weights(rpath).get(slug) or {}).get("parts") or {}
    other = min(w.get("other_cap", 45), sum(v for k, v in parts.items() if k != "rating"))
    value = w.get("base", 1.0) + w.get("per_rating_point", 0.1) * 3 * TIER_W.get(tier, 0) + w.get("per_other_point", 0.02) * other
    return round(value, 4), tier, area


def half_life(kind, primary_topic=None, areas=(), lane=None, repo: str | None = None):
    """Days, or None for no decay (e.g. evergreen business principles)."""
    c = conf(_repo_str(repo))
    nd = c.get("no_decay", {})
    if (lane and lane in nd.get("lanes", [])) or (primary_topic and primary_topic in nd.get("primary_topics", [])) \
            or (set(areas or ()) & set(nd.get("areas", []))):
        return None
    hl = c.get("half_life_days", {})
    return hl.get(kind or "default", hl.get("default", 180))


def days_between(d, today):
    try:
        a = _date.fromisoformat(str(d)[:10])
    except ValueError:
        return None
    return (today - a).days


def recency(d, today, hl):
    """0.5 ** (age / half-life). Undated statements count as two half-lives old; no half-life means no decay."""
    if hl is None:
        return 1.0
    age = days_between(d, today) if d else None
    if age is None:
        return 0.25
    return 0.5 ** (max(0, age) / hl)


def importance_factor(imp, repo: str | None = None):
    step = conf(_repo_str(repo)).get("importance", {}).get("per_step", 0.25)
    imp = imp if isinstance(imp, (int, float)) and 1 <= imp <= 5 else 3
    return 1 + step * (imp - 3)


def _today(today):
    if today is None:
        return _date.today()
    return today if isinstance(today, _date) else _date.fromisoformat(str(today)[:10])


TRACK_MIN_PUBLISHED = 10
TRACK_MAX_DELTA = 0.15


def _date_key(d) -> str:
    """Sort key for ISO dates: real dates sort chronologically, non-dates (None, empty, 'undated') sort last."""
    s = str(d or "").strip()
    return s[:10] if s and s[0].isdigit() else ""


@lru_cache(maxsize=4)
def _track_stats(db_path: str, mtime_ns: int):
    """Map speaker slug/name -> (published_count, weighted_hits) from track.sqlite."""
    import sqlite3
    out = {}
    try:
        con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        try:
            for speaker, verdict in con.execute(
                "SELECT speaker, verdict FROM resolution WHERE verdict IN ('right', 'wrong', 'partly') "
                "AND quote_check = 'ok'"
            ):
                if not speaker:
                    continue
                key = str(speaker).strip().lower()
                n, hits = out.get(key, (0, 0.0))
                out[key] = (n + 1, hits + (1.0 if verdict == "right" else 0.5 if verdict == "partly" else 0.0))
        finally:
            con.close()
    except sqlite3.Error:
        return {}
    return out


def _default_track_db() -> Path:
    env = os.environ.get("PEOPLE_GRAPH_KNOWLEDGE") or os.environ.get("SISO_KNOWLEDGE")
    if env:
        return Path(env) / "track.sqlite"
    xdg = os.environ.get("XDG_DATA_HOME")
    return (Path(xdg) if xdg else Path.home() / ".local/share") / "people-graph/track.sqlite"


def track_multiplier(slug, track_db=None, min_published: int = TRACK_MIN_PUBLISHED) -> float:
    """Evidence-gated prediction calibration factor in [0.85, 1.15].
    Returns 1.0 whenever track.sqlite is absent or the speaker has fewer than min_published verified verdicts,
    so low-sample noise never perturbs rankings and configured S/A/B/C tier ordering is never inverted."""
    if not slug:
        return 1.0
    p = Path(_default_track_db() if track_db is None else track_db)
    if not p.exists():
        return 1.0
    try:
        mtime = p.stat().st_mtime_ns
    except OSError:
        return 1.0
    stats = _track_stats(str(p), mtime)
    key = str(slug).strip().lower()
    rec = stats.get(key) or stats.get(key.replace("-", " "))
    if not rec or rec[0] < min_published:
        return 1.0
    rate = rec[1] / rec[0]
    delta = max(-TRACK_MAX_DELTA, min(TRACK_MAX_DELTA, (rate - 0.5) * 2.0 * TRACK_MAX_DELTA))
    return round(1.0 + delta, 4)


def score(c, today=None, areas=None, lane=None, who=None, repo: str | None = None, track_db=None):
    """One statement's rank: {"score", "weight", "tier", "area", "recency", "half_life", "track_multiplier"}."""
    rpath = _repo_str(repo)
    today = _today(today)
    slug = who or c.get("person") or c.get("speaker")
    if areas is None:
        tags = c.get("topics") or []
        tags = tags.split() if isinstance(tags, str) else tags
        areas = areas_for([*tags, c.get("primary_topic") or ""], rpath)
    w, tier, area = person_weight(slug, areas, rpath)
    hl = half_life(c.get("kind"), c.get("primary_topic"), areas, lane, rpath)
    r = recency(c.get("date"), today, hl)
    tm = track_multiplier(slug, track_db=track_db) if c.get("kind") == "prediction" else 1.0
    s = w * r * importance_factor(c.get("importance"), rpath) * tm
    return {"score": round(s, 4), "weight": w, "tier": tier, "area": area, "recency": round(r, 4), "half_life": hl,
            "track_multiplier": tm}


def current_view(claims, who=lambda c: c.get("speaker"), key="rank"):
    """Mark each person's newest statement(s) as their current view and the rest as history, newest first.
    Every claim must already carry c[key]["score"]. An older statement's score is capped just below the newest one
    above it, so it never outranks the person's newer view. Returns current views by score, then history by score."""
    by = {}
    for c in claims:
        by.setdefault(who(c), []).append(c)
    current, history = [], []
    for _, cs in by.items():
        cs.sort(key=lambda c: (_date_key(c.get("date")), c[key]["score"]), reverse=True)
        newest = _date_key(cs[0].get("date"))
        cap = math.inf
        for c in cs:
            c["current"] = _date_key(c.get("date")) == newest
            if not c["current"]:
                c[key]["score"] = round(min(c[key]["score"], cap * 0.999), 4)
            cap = min(cap, c[key]["score"])
            (current if c["current"] else history).append(c)
    current.sort(key=lambda c: -c[key]["score"])
    history.sort(key=lambda c: -c[key]["score"])
    return current + history


def point_score(evidence, today=None, lane=None, who=lambda c: c.get("person"), repo: str | None = None):
    """A briefing point: the sum over its distinct people of their newest cited statement's score."""
    best = {}
    for c in evidence:
        s = score(c, today, lane=lane, who=who(c), repo=repo)
        p = who(c)
        prev = best.get(p)
        dk = _date_key(c.get("date"))
        if prev is None or (dk, s["score"]) > prev:
            best[p] = (dk, s["score"])
    return sum(v for _, v in best.values())
