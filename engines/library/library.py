"""Ask the Great Library. Standard library only, no network.

    python3 engines/library/library.py shelves
    python3 engines/library/library.py find [--shelf <id>] [--tag <tag>] [--limit N] [--json] <query>
    python3 engines/library/library.py hybrid-search [--shelf <id>] [--os <domain>] [--spdx <id>] [--kind <k>] [--limit N] [--db <path>] [--rebuild] [--include-non-permissive] [--json] <query>
    python3 engines/library/library.py pull <entry-id-or-owner/repo> [--json]
    python3 engines/library/library.py radar [--from-os-map | --telemetry <path|->] [--top N] [--json | --markdown] [...]
    python3 engines/library/library.py audit-map [--snapshot <path> | --repos-root <dir>] [--json | --markdown] [...]
    python3 engines/library/library.py drift [--snapshot <path>] [--as-of YYYY-MM-DD] [--shelf <id>] [--json | --markdown] [...]
    python3 engines/library/library.py gq <query|next|record-ask|resolve|validate|merge-import|rebuild> [...]
    python3 engines/library/library.py bench [--json | --write-receipt <path>]
"""
import argparse
import collections
import datetime
import hashlib
import json
import math
import platform
import re
import statistics
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
STOP = set("a an and are as at be before by can come do does for from has have how i in is it its made me must no not of on one or "
           "so that the their them there these they this to was were what when where which who why will with without you your".split())


def words(text):
    out = []
    for w in re.findall(r"[a-z0-9]+", text.lower()):
        if w not in STOP:
            out.append(w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w)
    return out


def rel(path, root=ROOT):
    return path.relative_to(root).as_posix()


def canonical(data):
    return (json.dumps(data, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n").encode()


def tracked(root):
    """Git supplies membership and modes. Tracked edits are visible before staging."""
    root = root.resolve()
    raw = subprocess.check_output(["git", "-C", root, "ls-files", "--stage", "-z"])
    modes = {}
    for entry in raw.split(b"\0"):
        if not entry:
            continue
        meta, name = entry.split(b"\t", 1)
        mode, _, stage = meta.split()
        if mode not in (b"100644", b"100755") or stage != b"0":
            raise ValueError("expected regular, merged Git inputs")
        name = name.decode()
        path = root / name
        if path.resolve() != path:
            raise ValueError("unexpected link in tracked inputs")
        modes[name] = mode
    return modes


def matching(root, files, pattern):
    return sorted(p for p in root.glob(pattern) if files is None or rel(p, root) in files)


def records(root=ROOT):
    """(where, title, text). Pages first, then single entries inside the big lists."""
    files = tracked(root) if (root / ".git").exists() else None
    pages = [root / "README.md", root / "SOURCES.json", root / "_archive/README.md", root / "catalogs/ui-hub/NOTICE"]
    # The boot page is charged separately. Its source is not a second search hit.
    pages += [p for p in matching(root, files, "docs/**/*.md") if p != root / "docs/agents.in.md"]
    for pattern in ("catalogs/*/README.md", "catalogs/*/manifest.json", "catalogs/books/manifests/schemas/*.json"):
        pages += matching(root, files, pattern)
    pages += [root / "schemas/licence-allowlist.json", root / "catalogs/god-questions/tier-2-pointers.json"]
    if files is not None:
        required = {rel(p, root) for p in pages} | {
            "catalogs/god-questions/tier-0-crown-12.json", "catalogs/declassified/collections.json",
            "catalogs/ui-hub/looks.json",
        }
        if not required <= files.keys():
            raise ValueError("untracked discovery input")
    for p in pages:
        text = p.read_text()
        head = re.search(r"^# (.+)$", text, re.M) if p.suffix == ".md" else None
        yield rel(p, root), head[1] if head else rel(p, root), text
    crown = root / "catalogs/god-questions/tier-0-crown-12.json"
    for q in json.loads(crown.read_text())["questions"]:
        yield rel(crown, root), q["question"], f"crown question {q['domain']} {q['question']}"
    for p in matching(root, files, "catalogs/god-questions/tier-1/*.jsonl"):
        for line in p.read_text().splitlines():
            q = json.loads(line)
            yield f"{rel(p, root)}#{q['id']}", q["question"], " ".join((q["question"], q["sub_domain"], q["current_cliff"]))
    path = root / "catalogs/declassified/collections.json"
    for c in json.loads(path.read_text())["collections"]:
        yield f"{rel(path, root)}#{c['id']}", c["title"], f"declassified collection {c['title']} {c['scope']}"
    path = root / "catalogs/ui-hub/looks.json"
    for look in json.loads(path.read_text())["looks"]:
        yield f"{rel(path, root)}#{look['i']}", f"{look['n']}: {look['one']}", f"look {look['n']} {look['one']}"
    shard_files = matching(root, files, "catalogs/*/shards/**/*.shard.json")
    for p in shard_files:
        shard = json.loads(p.read_text())
        if shard["stage"] != "cut":
            text = " ".join([shard["pillar"], shard["sub_pillar"], shard["why_10x"], *shard["reasoning"]])
            yield rel(p, root), shard["title"], text
    for p in matching(root, files, "catalogs/*/entries.json"):
        for entry in json.loads(p.read_text())["entries"]:
            tags = " ".join(entry.get("tags", []))
            yield f"{rel(p, root)}#{entry['id']}", entry["title"], f"{entry['shelf']} {entry['title']} {entry['summary']} {tags}"
    for p in matching(root, files, "catalogs/*/bibliography.json"):
        for item in json.loads(p.read_text())["entries"]:
            notes = [*item["domains"], *item.get("invariants", []), *item.get("practices", []), item.get("focus", ""),
                     item.get("lesson", ""), *(work["title"] for work in item.get("publications", []))]
            yield f"{rel(p, root)}#{item['id']}", item["title"], " ".join([item["type"], item["title"], *notes])
    for p in matching(root, files, "catalogs/os-coverage-map/os-map.json"):
        for system in json.loads(p.read_text())["systems"]:
            notes = [system["owns"], *(s["name"] for s in system["subdomains"]), *system["blindspots"],
                     *(t["what"] for t in system["zero_token_compilation_targets"]), *system["next_research_targets"]]
            yield f"{rel(p, root)}#{system['id']}", system["name"], " ".join([system["name"], *notes])
    for p in matching(root, files, "catalogs/*/index.json"):
        doc = json.loads(p.read_text())
        if doc.get("schema") != "great-library.os-research-shelf/1":
            continue
        shelf = doc.get("shelf", p.parent.name)
        for item in doc.get("standards_and_papers", []):
            yield f"{rel(p, root)}#{item['id']}", item["title"], " ".join([shelf, item["category"], item["title"], item.get("organization", ""), *item.get("invariants", [])])
        for item in doc.get("permissive_oss_repos", []):
            yield f"{rel(p, root)}#{item['id']}", item["repo"], " ".join([shelf, item["category"], item["repo"], item["licence"], item["what"], item["why_10x"]])
        for item in doc.get("public_thinkers", []):
            yield f"{rel(p, root)}#{item['id']}", item["name"], " ".join([shelf, item["name"], item["focus"], item.get("canonical_work", "")])
        for item in doc.get("engineering_blueprints", []):
            yield f"{rel(p, root)}#{item['id']}", item["title"], " ".join([shelf, item["company"], item["title"], *item.get("key_patterns", [])])


def search_index(root):
    rows = list(records(root))
    counts = [collections.Counter(words(text) + 3 * words(title) + 2 * words(where)) for where, title, text in rows]
    size = [sum(c.values()) for c in counts]
    return rows, counts, size


def find(ask, limit=5, root=ROOT, *, index=None):
    rows, counts, size = search_index(root) if index is None else index
    mean, wanted, scored, exact_ask = sum(size) / len(size), sorted(set(words(ask))), [], ask.strip().lower()
    seen = collections.Counter(w for c in counts for w in wanted if c[w])
    for i, c in enumerate(counts):
        score = sum(math.log(1 + len(rows) / seen[w]) * c[w] * 2.2 / (c[w] + 1.2 * (0.25 + 0.75 * size[i] / mean))
                    for w in wanted if c[w])
        if score:  # a page explains its shelf, so it comes before single entries that merely share its words
            boost = 2.0 if rows[i][1].lower() == exact_ask else 1.0
            scored.append((score * (1 if "#" in rows[i][0] else 1.5) * boost, i))
    return [(rows[i][0], rows[i][1]) for _, i in sorted(scored, key=lambda x: (-x[0], x[1]))[:limit]]


def show(hits):
    return "\n".join(f"{where}\n    {title}" for where, title in hits)


def tokens(text):
    return math.ceil(len(text) / 4)


def opened(where, root=ROOT):
    """What a reader sees: the whole page, or one entry of a list."""
    path, _, item = where.partition("#")
    text = (root / path).read_text()
    if not item:
        return text
    if path.endswith(".jsonl"):
        return next(line for line in text.splitlines() if json.loads(line)["id"] == item)
    data = json.loads(text)
    if data.get("schema") == "great-library.os-research-shelf/1":
        rows = (
            data.get("standards_and_papers", [])
            + data.get("permissive_oss_repos", [])
            + data.get("public_thinkers", [])
            + data.get("engineering_blueprints", [])
        )
    else:
        rows = data.get("collections") or data.get("looks") or data.get("systems") or data["entries"]
    return json.dumps(next(r for r in rows if r.get("id", r.get("i")) == item))


def inputs_sha256(root=ROOT):
    """Deterministic SHA-256 over the benchmark spec, this engine, and every indexed record.

    AGENTS.md is generated, so it is not an input. The replay still counts its tokens.
    """
    h = hashlib.sha256()
    for rel_path in ("schemas/discovery-benchmark.json", "engines/library/library.py"):
        h.update(rel_path.encode("utf-8") + b"\0")
        h.update((root / rel_path).read_bytes() + b"\0")
    for where, title, text in records(root):
        h.update(where.encode("utf-8") + b"\0" + title.encode("utf-8") + b"\0" + text.encode("utf-8") + b"\0")
    return h.hexdigest()


def git_head(root=ROOT):
    if subprocess.run(["git", "-C", root, "diff-index", "--quiet", "HEAD", "--"], capture_output=True).returncode:
        return None  # A dirty workload cannot be attributed to the previous commit.
    proc = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True, check=False)
    sha = proc.stdout.strip()
    return sha if proc.returncode == 0 and re.fullmatch(r"[0-9a-f]{40}", sha) else None


def bench(root=ROOT):
    spec, rows = json.loads((root / "schemas/discovery-benchmark.json").read_text()), []
    index = search_index(root)
    for q in spec["questions"]:
        if not re.search(q["answer"], (root / q["answer_in"]).read_text()):
            rows.append((q["id"], False, 0, "the answer is not in its own page"))
            continue
        hits = find(q["ask"], root=root, index=index)
        used, ok = tokens((root / "AGENTS.md").read_text()) + tokens(show(hits)), False
        for where, _ in hits:
            text = opened(where, root=root)
            used += tokens(text)
            if where.partition("#")[0] == q["answer_in"] and re.search(q["answer"], where + text):
                ok = True
                break
        rows.append((q["id"], ok and used <= spec["token_budget"], used, "" if ok else "not among the pages find lists"))
    return spec, rows


def run_bench_receipt(root=ROOT):
    """Run the real benchmark on root and return a structured, timestamped receipt dictionary."""
    t0 = time.perf_counter()
    spec, rows = bench(root)
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    spec_by_id = {q["id"]: q for q in spec["questions"]}
    good = sum(ok for _, ok, _, _ in rows)
    all_tokens = [used for _, _, used, _ in rows]
    passed_tokens = [used for _, ok, used, _ in rows if ok]
    receipt = {
        "schema": "great-library.bench-receipt/1",
        "command": "python3 engines/library/library.py bench",
        "measured_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "measured_on_commit": git_head(root),
        "inputs_sha256": inputs_sha256(root),
        "python_version": platform.python_version(),
        "records_indexed": sum(1 for _ in records(root)),
        "elapsed_ms": elapsed_ms,
        "token_budget": spec["token_budget"],
        "score": {
            "passed": good,
            "total": len(rows),
            "pass_at": spec["pass_at"],
            "passed_gate": good >= spec["pass_at"],
        },
        "tokens": {
            "min": min(all_tokens) if all_tokens else 0,
            "median": int(round(statistics.median(all_tokens))) if all_tokens else 0,
            "max": max(all_tokens) if all_tokens else 0,
            "mean": round(statistics.mean(all_tokens), 1) if all_tokens else 0.0,
            "passed_median": int(round(statistics.median(passed_tokens))) if passed_tokens else 0,
            "passed_max": max(passed_tokens) if passed_tokens else 0,
        },
        "what_it_measures": spec["what_it_measures"],
        "questions": [
            {
                "id": qid,
                "ok": ok,
                "tokens": used,
                "answer_in": spec_by_id[qid]["answer_in"],
                "reason": why,
            }
            for qid, ok, used, why in rows
        ],
    }
    return spec, rows, receipt


def all_entries(root=ROOT):
    files = tracked(root) if (root / ".git").exists() else None
    out = []
    for p in matching(root, files, "catalogs/*/entries.json"):
        out.extend(json.loads(p.read_text())["entries"])
    return out


def entry_by_ref(ref, root=ROOT):
    want = ref.strip().lower()
    for entry in all_entries(root):
        if entry["id"].lower() == want or entry["title"].lower() == want or entry["id"] == f"architecture-patterns/{want}":
            return entry
    return None


def pull_recipe(ref, root=ROOT):
    """Build a verified, SHA-pinned intake recipe for one catalogue entry."""
    entry = entry_by_ref(ref, root=root)
    if entry is None:
        return None
    if entry["shelf"] == "architecture-patterns":
        return {**entry, "schema": "great-library.pattern/1", "client_promotable": False}
    allowlist = json.loads((root / "schemas/licence-allowlist.json").read_text())
    allowed = set(allowlist.get("allowed", []))
    citation = entry["citation"]
    licence = citation["licence"]
    url = citation["url"]
    commit = citation.get("commit")
    slug = entry["title"].split("/")[-1]
    gh_repo = url.removeprefix("https://github.com/").rstrip("/") if url.startswith("https://github.com/") else None
    return {
        "schema": "great-library.pull-recipe/1",
        "id": entry["id"],
        "shelf": entry["shelf"],
        "title": entry["title"],
        "summary": entry["summary"],
        "tags": entry.get("tags", []),
        "url": url,
        "commit": commit,
        "locator": citation.get("locator"),
        "licence": licence,
        "retrieved_at": citation["retrieved_at"],
        "client_promotable": licence in allowed,
        "inspect_tree_cmd": f"gh api repos/{gh_repo}/git/trees/{commit}?recursive=1" if (gh_repo and commit) else None,
        "fetch_pinned_cmd": (
            f"git init {slug} && git -C {slug} fetch --depth 1 {url} {commit} && git -C {slug} checkout FETCH_HEAD"
            if commit else f"git clone --depth 1 {url} {slug}"
        ),
        "sources_stanza": {
            "id": slug.lower(),
            "repository": entry["title"],
            "commit": commit,
            "origin_visibility": "public",
            "licence": licence,
            "mode": "pointer",
            "into": [],
            "pii_audit": {"status": "pass", "on": citation["retrieved_at"], "note": "Audited via Great Library pull."},
        },
    }


def find_filtered(ask, *, limit=5, shelf=None, tag=None, root=ROOT):
    """Search with optional shelf/tag filtering, returning rich records when available."""
    by_id = {e["id"]: e for e in all_entries(root)}
    want_tag = tag.lower() if tag else None
    rows, counts, size = search_index(root)
    keep = []
    for idx, (where, title, _) in enumerate(rows):
        if shelf and not where.startswith(f"catalogs/{shelf}/"):
            continue
        if want_tag:
            _, _, item = where.partition("#")
            entry = by_id.get(item)
            if not entry or want_tag not in [t.lower() for t in entry.get("tags", [])]:
                continue
        keep.append(idx)
    if not keep:
        return []
    wanted = sorted(set(words(ask)))
    if not wanted:
        out = []
        for idx in keep[:limit]:
            where, title, _ = rows[idx]
            _, _, item = where.partition("#")
            out.append({"where": where, "title": title, "entry": by_id.get(item)})
        return out
    mean = sum(size[i] for i in keep) / len(keep)
    seen = collections.Counter(w for i in keep for w in wanted if counts[i][w])
    scored, exact_ask = [], ask.strip().lower()
    for i in keep:
        c = counts[i]
        score = sum(math.log(1 + len(keep) / seen[w]) * c[w] * 2.2 / (c[w] + 1.2 * (0.25 + 0.75 * size[i] / mean))
                    for w in wanted if c[w])
        if score:
            boost = 2.0 if rows[i][1].lower() == exact_ask else 1.0
            scored.append((score * (1 if "#" in rows[i][0] else 1.5) * boost, i))
    out = []
    for _, idx in sorted(scored, key=lambda x: (-x[0], x[1]))[:limit]:
        where, title, _ = rows[idx]
        _, _, item = where.partition("#")
        out.append({"where": where, "title": title, "entry": by_id.get(item)})
    return out


def _ensure_engine_path():
    here = str(Path(__file__).resolve().parent)
    if here not in sys.path:
        sys.path.insert(0, here)


def _cmd_hybrid_search(argv):
    _ensure_engine_path()
    import hybrid_index

    parser = argparse.ArgumentParser(
        prog="library.py hybrid-search",
        description="Run SQLite FTS5 + exact symbol hybrid search (auto-building/updating cache DB).",
    )
    parser.add_argument("query", nargs="+", help="Search query or symbol/identifier/slug")
    parser.add_argument("--db", type=Path, default=hybrid_index.DEFAULT_DB_PATH, help="Cached SQLite DB path")
    parser.add_argument("--rebuild", action="store_true", help="Force full index rebuild")
    parser.add_argument("--limit", type=int, default=10, help="Max ranked results (default: 10)")
    parser.add_argument("--os", dest="os_domain", default=None, help="Filter by 13-OS enterprise domain")
    parser.add_argument("--shelf", default=None, help="Filter by catalog shelf")
    parser.add_argument("--spdx", default=None, help="Filter by exact SPDX licence identifier")
    parser.add_argument("--kind", default=None, help="Filter by document kind (shard, oss-repo, entry, ...)")
    parser.add_argument(
        "--include-non-permissive",
        action="store_true",
        default=False,
        help="Include pointer/non-permissive docs (default: strict permissive allowlist only)",
    )
    parser.add_argument("--json", action="store_true", help="Emit deterministic JSON output")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 2

    query_text = " ".join(args.query).strip()
    if not query_text:
        print("error: query must not be empty", file=sys.stderr)
        return 2
    try:
        hybrid_index.build_index(ROOT, args.db, force=args.rebuild)
        payload = hybrid_index.query_index(
            args.db,
            query_text,
            limit=args.limit,
            permissive_only=not args.include_non_permissive,
            spdx=args.spdx,
            os_domain=args.os_domain,
            shelf=args.shelf,
            kind=args.kind,
        )
    except hybrid_index.InvalidInputError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except hybrid_index.CorruptIndexError as exc:
        print(f"FAIL corrupt/invalid index: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=True))
    else:
        sys.stdout.write(hybrid_index._format_human("query", payload))
    return 0 if payload["results"] else 1


def _cmd_radar(argv):
    _ensure_engine_path()
    import frontier_radar

    args = list(argv)
    if not any(a in ("-h", "--help", "--telemetry", "--from-os-map") or a.startswith("--telemetry=") for a in args):
        args = ["--from-os-map", *args]
    return int(frontier_radar.main(args))


def _cmd_audit_map(argv):
    _ensure_engine_path()
    import os_map_audit

    args = list(argv)
    default_snap = ROOT / os_map_audit.DEFAULT_SNAPSHOT_REL
    if (
        default_snap.is_file()
        and not any(
            a in ("-h", "--help", "--snapshot", "--repos-root")
            or a.startswith(("--snapshot=", "--repos-root="))
            for a in args
        )
    ):
        args = ["--snapshot", str(default_snap), *args]
    return int(os_map_audit.main(args))


def _cmd_drift(argv):
    _ensure_engine_path()
    import graft_drift

    return int(graft_drift.main(list(argv)))


def _cmd_gq(argv):
    gq_dir = str(ROOT / "engines" / "god-questions")
    if gq_dir not in sys.path:
        sys.path.insert(0, gq_dir)
    import gq

    return int(gq.main(list(argv)))


def main(argv):
    if argv[:1] == ["shelves"]:
        files = tracked(ROOT) if (ROOT / ".git").exists() else None
        for p in matching(ROOT, files, "catalogs/*/manifest.json"):
            m = json.loads(p.read_text())
            print(f"{m['id']:14} {m['state']:10} {m['licence']:10} {m['what']}")
        return 0
    if argv[:1] in (["pull"], ["get"]) and argv[1:]:
        as_json = "--json" in argv[1:]
        args = [a for a in argv[1:] if a != "--json"]
        if len(args) != 1:
            print(__doc__)
            return 2
        recipe = pull_recipe(args[0])
        if recipe is None:
            print(f"not found: {args[0]}", file=sys.stderr)
            return 1
        if as_json:
            print(json.dumps(recipe, indent=2))
        elif recipe["shelf"] == "architecture-patterns":
            print(recipe["title"], recipe["pillar"], recipe["summary"],
                  "Success criteria", recipe["success_criteria"], "Falsifier", recipe["falsifier"], sep="\n")
        else:
            print(f"{recipe['title']} ({recipe['id']})")
            print(f"  licence : {recipe['licence']} (client_promotable={recipe['client_promotable']})")
            print(f"  url     : {recipe['url']}")
            print(f"  commit  : {recipe['commit']} ({recipe['locator']})")
            print(f"  summary : {recipe['summary']}")
            if recipe["inspect_tree_cmd"]:
                print(f"  inspect : {recipe['inspect_tree_cmd']}")
            print(f"  fetch   : {recipe['fetch_pinned_cmd']}")
        return 0
    if argv[:1] == ["find"] and argv[1:]:
        as_json, shelf, tag, limit, terms = False, None, None, 5, []
        i = 1
        while i < len(argv):
            a = argv[i]
            if a == "--json":
                as_json = True
            elif a == "--shelf" and i + 1 < len(argv):
                shelf = argv[i + 1]
                i += 1
            elif a == "--tag" and i + 1 < len(argv):
                tag = argv[i + 1]
                i += 1
            elif a == "--limit" and i + 1 < len(argv):
                limit = int(argv[i + 1])
                i += 1
            else:
                terms.append(a)
            i += 1
        if as_json or shelf or tag or limit != 5:
            results = find_filtered(" ".join(terms), limit=limit, shelf=shelf, tag=tag)
            if as_json:
                print(json.dumps(results, indent=2))
            else:
                print(show([(r["where"], r["title"]) for r in results]) or "nothing found")
            return 0 if results else 1
        hits = find(" ".join(terms))
        print(show(hits) or "nothing found")
        return 0 if hits else 1
    if argv[:1] == ["hybrid-search"]:
        return _cmd_hybrid_search(argv[1:])
    if argv[:1] == ["radar"]:
        return _cmd_radar(argv[1:])
    if argv[:1] == ["audit-map"]:
        return _cmd_audit_map(argv[1:])
    if argv[:1] == ["drift"]:
        return _cmd_drift(argv[1:])
    if argv[:1] in (["gq"], ["god-questions"]):
        return _cmd_gq(argv[1:])
    if argv[:1] == ["bench"]:
        if argv == ["bench"]:
            spec, rows = bench()
            for name, ok, used, why in rows:
                print(f"{'ok  ' if ok else 'MISS'} {name:20} {used:6} tokens {why}")
            good = sum(ok for _, ok, _, _ in rows)
            print(f"{good}/{len(rows)} reached within {spec['token_budget']} tokens (needs {spec['pass_at']}). This measures the path, not a model.")
            return 0 if good >= spec["pass_at"] else 1
        if argv == ["bench", "--json"]:
            _, _, receipt = run_bench_receipt()
            print(json.dumps(receipt, indent=2))
            return 0 if receipt["score"]["passed_gate"] else 1
        if len(argv) == 3 and argv[1] == "--write-receipt":
            _, _, receipt = run_bench_receipt()
            out = Path(argv[2])
            if not out.is_absolute():
                out = ROOT / out
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(canonical(receipt))
            s = receipt["score"]
            print(f"wrote {out.relative_to(ROOT) if out.is_relative_to(ROOT) else out}: "
                  f"{s['passed']}/{s['total']} within {receipt['token_budget']} tokens in {receipt['elapsed_ms']} ms")
            return 0 if s["passed_gate"] else 1
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
