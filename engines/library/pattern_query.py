"""Search frontier and architecture patterns offline, ranked by relevance then tier and ID."""
from collections import Counter
import getopt
from glob import glob
import json
from pathlib import Path
import sys
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
SOURCE = "https://github.com/siso-os/great-library/blob/main/"
PILLARS = ("bedrock", "agent-os", "agency-os", "great-library")
TIERS = range(4)


def read(path):
    return json.loads(path.read_bytes())


def catalog(root):
    """Read the same active shards as the backlog, plus curated architecture tags and citations."""
    for shelf in ("frontier-patterns", "architecture-patterns", "security-os", "observability-sre-os"):
        directory = root / "catalogs" / shelf
        if not (directory / "manifest.json").is_file():
            continue
        licence = read(directory / "manifest.json").get("licence")
        curated = None
        if shelf == "architecture-patterns":
            curated = {e["shard"]: e for e in read(directory / "entries.json")["entries"]}
        for name in glob("shards/**/*.shard.json", root_dir=directory, recursive=True):
            row = read(directory / name)
            if row["stage"] == "cut":
                continue
            name = Path(name).as_posix()
            url = f"{SOURCE}catalogs/{shelf}/{name}"
            licence_for_row = licence if row.get("licence", licence) == licence else None
            tags = [row["sub_pillar"], row["kind"]]
            if curated is not None:
                entry = curated.get(name, {})
                tags.extend(entry.get("tags", []))
                citation = entry.get("citation", {})
                if citation.get("url") != url or citation.get("licence") != licence:
                    licence_for_row = None
            yield {
                "id": row["id"], "title": row["title"], "pillar": row["pillar"], "tier": row["tier"],
                "status": "wired" if row["wired_in"] else "unwired",
                "summary": row["why_10x"], "tags": tags,
                "reasoning": row["reasoning"], "url": url, "licence": licence_for_row,
                "sources": row["sources"],
            }


def rank(row, terms):
    """Require every term. Count each once at its strongest field, regardless of shard length."""
    if not terms:
        return 0, row["reasoning"][:2]
    fields = [(8, row["title"].casefold()), (6, row["id"].casefold()),
              (4, " ".join(row["tags"]).casefold()), (2, row["summary"].casefold())]
    bullets = []
    found = set()
    for bullet in row["reasoning"]:
        text = bullet.casefold()
        hits = {term for term in terms if term in text}
        if hits:
            found.update(hits)
            bullets.append((len(hits), bullet))
    score = 0
    for term in terms:
        weight = next((points for points, text in fields if term in text), int(term in found))
        if not weight:
            return None
        score += weight
    best = [bullet for _, bullet in sorted(bullets, key=lambda pair: -pair[0])]
    return score, best[:2]


def search(args, root=ROOT):
    allowed = read(root / "schemas/licence-allowlist.json")["allowed"]
    terms = tuple(dict.fromkeys(args.query.casefold().split()))
    tiers = TIERS
    if args.tier is not None:
        tiers = (0, 1) if args.tier == "<=1" else (int(args.tier),)
    results = []
    excluded = references = bullets = 0
    for row in catalog(root):
        if (args.pillar and row["pillar"] != args.pillar) or row["tier"] not in tiers:
            continue
        if args.status != "all" and args.status != row["status"]:
            continue
        match = rank(row, terms)
        if match is None:
            continue
        if row["licence"] not in allowed:
            excluded += 1
            continue
        # Background references have independent rights. Never inherit the shelf's licence.
        sources = row.pop("sources")
        row["references"] = [s for s in sources if s.get("licence") in allowed]
        references += len(sources) - len(row["references"])
        bullets += len(row["reasoning"])
        row["score"], row["reasoning"] = match
        results.append(row)
    report = dict(matched=len(results), reasoning_bullets=bullets,
                  excluded_shards=excluded, excluded_references=references)
    if args.stats:
        counts = Counter((r["pillar"], r["tier"], r["status"]) for r in results)
        report["stats"] = [
            dict(pillar=p, tier=t, wired=counts[p, t, "wired"], unwired=counts[p, t, "unwired"])
            for p in PILLARS if not args.pillar or p == args.pillar
            for t in TIERS if t in tiers
        ]
    else:
        results.sort(key=lambda r: (-r["score"], r["tier"], r["id"]))
        report["results"] = results[:args.limit]
    return report


def markdown(report):
    from html import escape

    print(f"{report['matched']} matches · {report['reasoning_bullets']} reasoning bullets · "
          f"licence exclusions: {report['excluded_shards']} shards, {report['excluded_references']} references\n")
    if "stats" in report:
        print("| Pillar | Tier | Wired | Unwired |\n|---|---:|---:|---:|")
        for row in report["stats"]:
            print("| {pillar} | {tier} | {wired} | {unwired} |".format(**row))
    else:
        print("| ID | Pillar | Tier | Status | Source | Title and reasoning |\n|---|---|---:|---|---|---|")
        for row in report["results"]:
            detail = "<br>• ".join(escape(" ".join(s.split()), quote=False).replace("|", r"\|")
                                   for s in [row["title"], *row["reasoning"]])
            print("| {id} | {pillar} | {tier} | {status} | [{licence}]({url}) | ".format(**row) + detail + " |")


HELP = """Usage: siso-library-query [options]

Search offline by relevance, then tier and ID. All keywords must match.
  --pillar bedrock|agent-os|agency-os|great-library
  --tier 0|1|2|3|'<=1'
  --status unwired|wired|all    Use recorded callers (default all)
  --query "keywords"           Search titles, IDs, tags, summaries and reasoning
  --limit N                    Show at most N results (default 10)
  --permissive-only            Enforce the repository SPDX allowlist (always on)
  --stats                      Count all matches before the limit
  --json | --markdown          Output format (default Markdown)
  -h, --help                   Show this help"""


def parse(argv):
    options, rest = getopt.getopt(argv, "h", [
        "pillar=", "tier=", "status=", "query=", "limit=", "permissive-only", "stats", "json", "markdown", "help",
    ])
    flags = dict(options)
    if "-h" in flags or "--help" in flags:
        print(HELP)
        sys.exit(0)
    if rest or ("--json" in flags and "--markdown" in flags):
        raise ValueError("unexpected arguments or conflicting output formats")
    for flag, choices in (("--pillar", PILLARS), ("--tier", ("0", "1", "2", "3", "<=1")),
                          ("--status", ("wired", "unwired", "all"))):
        if flag in flags and flags[flag] not in choices:
            raise ValueError(f"{flag} must be one of {', '.join(choices)}")
    limit = flags.get("--limit", "10")
    if not limit.isdecimal() or int(limit) < 1:
        raise ValueError("--limit must be positive")
    return SimpleNamespace(
        pillar=flags.get("--pillar"), tier=flags.get("--tier"), status=flags.get("--status", "all"),
        query=flags.get("--query", ""), limit=int(limit), stats="--stats" in flags, json="--json" in flags,
    )


def main(argv):
    try:
        args = parse(argv)
        report = search(args)
    except (getopt.GetoptError, OSError, ValueError, KeyError, TypeError) as error:
        print(f"siso-library-query: {error}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    else:
        markdown(report)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
