"""The God Source index: rank people by quality, depth, authority, and separable owner rating.

Quality (best 200 pieces judged blind), depth (useful items held), authority (who names them),
and optional owner rating combined using watchlist/god_source.json. `evidence_rank` excludes
the owner rating so every placement stays inspectable. Stdlib only.
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path

REPO = Path(os.environ.get("PEOPLE_GRAPH_REPO", "."))
FORMATS = ("posts", "talks", "texts")


def _rows(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()] if path.exists() else []


def tiers(repo: Path | None = None) -> dict[str, str]:
    """Best tier per person: any area in ratings.json, or the overall one in links.json."""
    base = Path(repo) if repo is not None else REPO
    order, best = "SABC", {}
    ratings_path = base / "watchlist/ratings.json"
    rated = json.loads(ratings_path.read_text()).get("people", {}) if ratings_path.exists() else {}
    found = [(slug, r.get("tier")) for slug, rows in rated.items() for r in rows]
    links = base / "watchlist/links.json"
    if links.exists():
        found += [(slug, (p.get("rating") or {}).get("tier")) for slug, p in json.loads(links.read_text()).items()
                  if isinstance(p, dict)]
    for slug, tier in found:
        if tier and tier in order and (slug not in best or order.index(tier) < order.index(best[slug])):
            best[slug] = tier
    return best


def rank(repo: Path | None = None) -> list[dict]:
    base = Path(repo) if repo is not None else REPO
    rule = json.loads((base / "watchlist/god_source.json").read_text())
    signal = _rows(base / "graph/signal.jsonl")
    votes = {r["slug"]: r["named_by"] + (rule["authority"]["strong_vote"] - 1) * r.get("strong", 0)
             for r in _rows(base / "graph/authority.jsonl")}
    names = {r["slug"]: r["name"] for r in _rows(base / "graph/people.jsonl")}
    ours, w = tiers(base), rule["weights"]
    out = []
    for r in signal:
        slug = r["slug"]
        if r.get("kind", "person") not in ("person", "host"):
            continue
        n = sum(r.get(f, {}).get("n", 0) for f in FORMATS)
        useful = sum(r.get(f, {}).get("useful", 0) for f in FORMATS)
        part = {
            "quality": r["best200"],
            "depth": min(1.0, math.log1p(useful) / math.log1p(rule["depth"]["full_marks_items"])),
            "authority": min(1.0, math.log1p(votes.get(slug, 0)) / math.log1p(rule["authority"]["full_marks_votes"])),
            "ours": rule["ours"]["tier"].get(ours.get(slug), 0.0),
        }
        pts = {name: round(w[name] * v, 1) for name, v in part.items()}
        evidence = sum(v for name, v in pts.items() if name != "ours")
        out.append({"slug": slug, "name": names.get(slug) or slug.replace("-", " ").title(), "score": round(evidence + pts["ours"], 1),
                    "evidence_score": round(evidence, 1), "tier": ours.get(slug), "points": pts, "items": n,
                    "useful": round(useful), "host": r.get("kind") == "host", "named_by": votes.get(slug, 0),
                    "thin": n < rule["thin"]["items"], "best": r.get("best", [])})
    for place, r in enumerate(sorted(out, key=lambda r: (-r["evidence_score"], r["slug"])), 1):
        r["evidence_rank"] = place
    out.sort(key=lambda r: (-r["score"], r["slug"]))
    for place, r in enumerate(out, 1):
        r["rank"] = place
    return out


def cmd_god(a, repo: Path | None = None):
    rows = rank(repo)
    if a.person:
        rows = [r for r in rows if a.person.lower() in (r["slug"], r["name"].lower())]
        if not rows:
            raise SystemExit(f"{a.person}: nothing scored yet, so no place.")
    if a.evidence:
        rows.sort(key=lambda r: r["evidence_rank"])
    rows = rows[: a.limit]
    if a.json:
        return print(json.dumps(rows, ensure_ascii=False, indent=1))
    print("  #  score  person                    tier  quality depth fame ours   useful/held  without our rating")
    for r in rows:
        p = r["points"]
        print(f"{r['rank']:3}  {r['score']:5.1f}  {r['name'][:24]:24}  {r['tier'] or '-':4}  {p['quality']:7} {p['depth']:5} {p['authority']:4} "
              f"{p['ours']:4}   {r['useful']}/{r['items']}{' THIN' if r['thin'] else ''}{' (mostly interviews of others)' if r['host'] else ''}  #{r['evidence_rank']}")
        if a.person:
            print("\nBest of theirs, by the blind judge:\n" + "\n".join(f"  {b['score']}  {b['url']}" for b in r["best"]))


def register(sub):
    s = sub.add_parser("god", help="the God Source index: who is most worth reading, and why")
    s.add_argument("person", nargs="?", help="one person's place, points and best links")
    s.add_argument("--limit", type=int, default=30)
    s.add_argument("--evidence", action="store_true", help="order without our own rating")
    s.add_argument("--json", action="store_true")
    s.set_defaults(f=cmd_god)
