"""Import what a local People Graph repository already knows (graph/, library/, watchlist/) as Atlas atoms. No network.

  python3 engines/atlas-check/collect/graph_import.py [--repo PATH] [--atlas-home PATH]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ENGINE_ROOT = Path(__file__).resolve().parents[1]
if str(ENGINE_ROOT) not in sys.path:
    sys.path.insert(0, str(ENGINE_ROOT))
from atoms import ATOMS, Writer, default_repo, ent  # noqa: E402
import identity  # noqa: E402  the same speaker -> person resolution the claims index uses

YT = re.compile(r"(?:youtube\.com/watch\?v=|youtu\.be/|youtube\.com/live/)([\w-]{11})")
CH = re.compile(r"youtube\.com/(?:channel/(UC[\w-]{22})|@([\w.-]+))")

# Source maps may also describe audiences and groups, e.g. "Core and partner engineers".
GROUP_CREDIT = re.compile(
    r"\b(?:teams?|speakers|guests|engineers|presenters|staff|hosts|researchers|"
    r"instructors|contributors|customers|advocates|scientists|panelists)\s*$",
    re.I,
)


def jl(repo: Path, rel_path: str):
    p = Path(repo) / rel_path
    return [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()] if p.exists() else []


def year(s):
    m = re.match(r"(\d{4}(?:-\d\d(?:-\d\d)?)?)", str(s or ""))
    return m.group(1) if m else None


def venue_ent(f):
    ids = {"slug": f["slug"]}
    if f.get("channel_id"):
        ids["youtube_channel"] = f["channel_id"]
    elif f.get("url"):
        ids["url"] = f["url"].rstrip("/")
    return ent("venue", f.get("name") or f["slug"], **ids)


def collect_graph(*, repo: Path, atoms_dir: Path | None = None):
    repo = Path(repo)
    orgs = {o["slug"]: o for o in jl(repo, "graph/orgs.jsonl")}
    feeds = {f["slug"]: f for f in jl(repo, "graph/feeds.jsonl")}
    people = jl(repo, "graph/people.jsonl")
    accounts = jl(repo, "graph/accounts.jsonl")
    acc_ids = {}
    for a in accounts:
        u = a.get("url") or ""
        if a.get("kind") == "github" and "github.com/" in u:
            acc_ids.setdefault(a["person"], {})["github"] = u.rstrip("/").split("/")[-1]
        elif a.get("kind") == "x" and a.get("handle"):
            acc_ids.setdefault(a["person"], {})["x"] = a["handle"].lstrip("@")
    lab_talks = {r["slug"]: r for r in jl(repo, "watchlist/lab-speakers.jsonl")}

    def org_ent(slug):
        o = orgs.get(slug, {"name": slug})
        ids = {"slug": slug}
        if o.get("url"):
            ids["url"] = o["url"].rstrip("/")
        return ent("org", o.get("name") or slug, **ids)

    with Writer("graph_import", reset=True, atoms_dir=atoms_dir) as w:
        for f in feeds.values():
            w.add(
                venue_ent(f),
                "kind_of",
                ent("topic", f"venue:{f.get('kind') or 'other'}"),
                f.get("url") or "graph/feeds.jsonl",
                videos=f.get("videos"),
                transcripts=f.get("transcripts"),
            )
        for o in orgs.values():
            if o.get("group"):
                w.add(org_ent(o["slug"]), "part_of", ent("org", o["group"], slug=o["group"]), "graph/orgs.jsonl")
        names = {p["slug"]: p["name"] for p in people}
        for p in people:
            if (
                p.get("from") == ["AI dev source map"]
                and not p.get("orgs")
                and not acc_ids.get(p["slug"])
                and GROUP_CREDIT.search(p["name"])
            ):
                continue
            ids = {"slug": p["slug"], **acc_ids.get(p["slug"], {})}
            if p.get("aie_slug"):
                ids["aie"] = p["aie_slug"]
            me = ent("person", p["name"], **ids)
            for o in p.get("orgs") or []:
                ev = (o.get("evidence") or [{}])[0]
                w.add(
                    me,
                    "affiliated",
                    org_ent(o["org"]),
                    ev.get("url") or "graph/people.jsonl",
                    start=o.get("first"),
                    end=o.get("last"),
                    conf=0.7 if "unverified" in str(o.get("from")) else 0.9,
                    role=o.get("role"),
                )
            for fs in p.get("feeds") or []:
                if fs in feeds:
                    w.add(me, "spoke_at", venue_ent(feeds[fs]), feeds[fs].get("url") or "graph/feeds.jsonl", conf=0.8)
            for t in (lab_talks.get(p["slug"]) or {}).get("talks") or []:
                m = YT.search(t.get("url") or "")
                wk = ent(
                    "work",
                    t.get("title") or t["url"],
                    **({"youtube_video": m.group(1)} if m else {"url": t["url"]}),
                )
                w.add(me, "appeared_in", wk, t["url"], at=year(t.get("date")), role="speaker")
                if t.get("venue"):
                    w.add(wk, "published_at", ent("venue", t["venue"]), t["url"], at=year(t.get("date")))
        # every distilled source: the talk, its venue (the library folder's owner) and each speaker who said something,
        # under the graph slug identity.py resolves them to, so each named claim speaker is one Atlas person
        idn = identity.Identity(repo)
        lib = repo / "library"
        for meta in sorted(lib.glob("*/*/meta.json")):
            m = json.loads(meta.read_text(encoding="utf-8"))
            owner = meta.parent.parent.name
            vid = meta.parent.name.split("_", 1)[-1]
            url = m.get("url") or f"https://www.youtube.com/watch?v={vid}"
            wk = ent(
                "work",
                m.get("title") or vid,
                **({"youtube_video": vid} if YT.search(url) or len(vid) == 11 else {"url": url}),
            )
            when = year(m.get("date") or meta.parent.name.split("_")[0])
            venue = venue_ent(feeds[owner]) if owner in feeds else ent("venue", owner, slug=owner)
            w.add(wk, "published_at", venue, url, at=when)
            speakers = {}
            roster = {
                identity.fold(r.get("slug")): r.get("name")
                for r in m.get("speakers") or []
                if isinstance(r, dict)
            }
            cp = meta.parent / "claims.jsonl"
            if cp.exists():
                cs = [json.loads(line) for line in cp.read_text(encoding="utf-8").splitlines() if line.strip()]
                named = {c["speaker"] for c in cs if isinstance(c.get("speaker"), str)}
                for c in cs:
                    sp, _ = idn.resolve(c.get("speaker"), owner, m.get("speakers"), named)
                    if sp:
                        speakers[sp] = speakers.get(sp, 0) + 1
            for sp, n in speakers.items():
                nm = names.get(sp) or roster.get(sp) or sp.split("--")[0].replace("-", " ").title()
                who = ent("person", nm, slug=sp)
                w.add(who, "said", wk, url, at=when, claims=n)
                w.add(who, "appeared_in", wk, url, at=when, role="speaker")
        return w.n, w.path


def main(argv=None):
    ap = argparse.ArgumentParser(description="Import local People Graph JSON/JSONL files as Atlas atoms (no network).")
    ap.add_argument("--repo", type=Path, default=None, help="Repository root containing graph/, library/, watchlist/ (or ATLAS_REPO)")
    ap.add_argument("--atlas-home", type=Path, default=None, help="Atlas home directory (or ATLAS_HOME)")
    args = ap.parse_args(argv)
    repo = args.repo or default_repo()
    atoms_dir = (args.atlas_home / "atoms") if args.atlas_home is not None else ATOMS
    n, path = collect_graph(repo=repo, atoms_dir=atoms_dir)
    print(f"graph_import: {n} atoms -> {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
