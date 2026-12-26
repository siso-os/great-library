"""Ask the Great Library. Standard library only, no network.

    python3 engines/library/library.py shelves
    python3 engines/library/library.py find how do agents avoid merge conflicts
    python3 engines/library/library.py bench
"""
import collections
import json
import math
import re
import sys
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


def rel(path):
    return path.relative_to(ROOT).as_posix()


def records():
    """(where, title, text). Pages first, then single entries inside the big lists."""
    pages = [ROOT / "README.md", ROOT / "SOURCES.json", ROOT / "_archive/README.md", ROOT / "catalogs/ui-hub/NOTICE"]
    pages += sorted((ROOT / "docs").rglob("*.md")) + sorted((ROOT / "catalogs").glob("*/README.md"))
    pages += sorted((ROOT / "catalogs").glob("*/manifest.json")) + sorted((ROOT / "catalogs/books/manifests/schemas").glob("*.json"))
    pages += [ROOT / "schemas/licence-allowlist.json", ROOT / "catalogs/god-questions/tier-2-pointers.json"]
    for p in pages:
        text = p.read_text()
        head = re.search(r"^# (.+)$", text, re.M) if p.suffix == ".md" else None
        yield rel(p), head[1] if head else rel(p), text
    crown = ROOT / "catalogs/god-questions/tier-0-crown-12.json"
    for q in json.loads(crown.read_text())["questions"]:
        yield rel(crown), q["question"], f"crown question {q['domain']} {q['question']}"
    for p in sorted((ROOT / "catalogs/god-questions/tier-1").glob("*.jsonl")):
        for line in p.read_text().splitlines():
            q = json.loads(line)
            yield f"{rel(p)}#{q['id']}", q["question"], " ".join((q["question"], q["sub_domain"], q["current_cliff"]))
    path = ROOT / "catalogs/declassified/collections.json"
    for c in json.loads(path.read_text())["collections"]:
        yield f"{rel(path)}#{c['id']}", c["title"], f"declassified collection {c['title']} {c['scope']}"
    path = ROOT / "catalogs/ui-hub/looks.json"
    for look in json.loads(path.read_text())["looks"]:
        yield f"{rel(path)}#{look['i']}", f"{look['n']}: {look['one']}", f"look {look['n']} {look['one']}"


def find(ask, limit=5):
    rows = list(records())
    counts = [collections.Counter(words(text) + 3 * words(title) + 2 * words(where)) for where, title, text in rows]
    size = [sum(c.values()) for c in counts]
    mean, wanted, scored = sum(size) / len(size), set(words(ask)), []
    seen = collections.Counter(w for c in counts for w in wanted if c[w])
    for i, c in enumerate(counts):
        score = sum(math.log(1 + len(rows) / seen[w]) * c[w] * 2.2 / (c[w] + 1.2 * (0.25 + 0.75 * size[i] / mean))
                    for w in wanted if c[w])
        if score:  # a page explains its shelf, so it comes before single entries that merely share its words
            scored.append((score * (1 if "#" in rows[i][0] else 1.5), i))
    return [(rows[i][0], rows[i][1]) for _, i in sorted(scored, key=lambda x: (-x[0], x[1]))[:limit]]


def show(hits):
    return "\n".join(f"{where}\n    {title}" for where, title in hits)


def tokens(text):
    return math.ceil(len(text) / 4)


def opened(where):
    """What a reader sees: the whole page, or one entry of a list."""
    path, _, item = where.partition("#")
    text = (ROOT / path).read_text()
    if not item:
        return text
    if path.endswith(".jsonl"):
        return next(line for line in text.splitlines() if json.loads(line)["id"] == item)
    data = json.loads(text)
    rows = data.get("collections") or data["looks"]
    return json.dumps(next(r for r in rows if r.get("id", r.get("i")) == item))


def bench():
    spec, rows = json.loads((ROOT / "schemas/discovery-benchmark.json").read_text()), []
    for q in spec["questions"]:
        if not re.search(q["answer"], (ROOT / q["answer_in"]).read_text()):
            rows.append((q["id"], False, 0, "the answer is not in its own page"))
            continue
        hits = find(q["ask"])
        used, ok = tokens((ROOT / "AGENTS.md").read_text()) + tokens(show(hits)), False
        for where, _ in hits:
            text = opened(where)
            used += tokens(text)
            if where.partition("#")[0] == q["answer_in"] and re.search(q["answer"], where + text):
                ok = True
                break
        rows.append((q["id"], ok and used <= spec["token_budget"], used, "" if ok else "not among the pages find lists"))
    return spec, rows


def main(argv):
    if argv[:1] == ["shelves"]:
        for p in sorted((ROOT / "catalogs").glob("*/manifest.json")):
            m = json.loads(p.read_text())
            print(f"{m['id']:14} {m['state']:10} {m['licence']:10} {m['what']}")
        return 0
    if argv[:1] == ["find"] and argv[1:]:
        hits = find(" ".join(argv[1:]))
        print(show(hits) or "nothing found")
        return 0 if hits else 1
    if argv == ["bench"]:
        spec, rows = bench()
        for name, ok, used, why in rows:
            print(f"{'ok  ' if ok else 'MISS'} {name:20} {used:6} tokens {why}")
        good = sum(ok for _, ok, _, _ in rows)
        print(f"{good}/{len(rows)} reached within {spec['token_budget']} tokens (needs {spec['pass_at']}). This measures the path, not a model.")
        return 0 if good >= spec["pass_at"] else 1
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
