#!/usr/bin/env python3
"""Check pattern completeness and compare catalog growth with a separate baseline."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

import shards

SHELF = "architecture-patterns"


def nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def entries(document):
    if isinstance(document, dict):
        for key in ("entries", "frameworks", "patterns"):
            if isinstance(document.get(key), list):
                return document[key]
    raise ValueError("expected an entries, frameworks or patterns array")


def growth_problems(count, previous, document, base):
    if not previous or count < 10 * previous:
        return []
    for key in ("answer_release", "qualified_consumer"):
        value = document.get(key)
        if nonempty(value) and value.strip() != str(base.get(key, "")).strip():
            return []
    return ["growth >=10x requires a new answer_release or qualified_consumer"]


def evaluate(document, base=None, *, patterns=True):
    rows = entries(document)
    previous = len(entries(base)) if base is not None else None
    problems = []
    if patterns and not rows:
        problems.append("empty pattern catalog")
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            problems.append(f"row {index} is not an object")
            continue
        if patterns or row.get("kind") in ("framework", "pattern"):
            for key in ("success_criteria", "falsifier"):
                if not nonempty(row.get(key)):
                    problems.append(f"row {index} missing {key}")
    problems.extend(growth_problems(len(rows), previous, document, base))
    return {
        "closure_complete": document.get("closure_complete") is True,
        "admission_status": "rejected" if problems else "admitted",
        "base_rows": previous, "rows": len(rows), "problems": problems,
    }


def check_catalogs(root, base_ref=None):
    """Compare against Git, never a self-reported old row count in the PR."""
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=root, text=True, stderr=subprocess.PIPE)

    paths = sorted(root.glob("catalogs/*/entries.json"))
    if base_ref:
        paths.extend(p for p in sorted(root.glob("catalogs/*/manifest.json"))
                     if not p.with_name("entries.json").exists())
    previous = set(git("ls-tree", "-r", "--name-only", base_ref, "catalogs").splitlines()) if base_ref else set()
    for name in sorted(previous):
        if name.startswith(f"catalogs/{SHELF}/shards/") and name.endswith(".shard.json"):
            if not (root / name).exists():
                yield f"{name}: cut the shard instead of deleting it"
                continue
            shards.check_transition(json.loads(git("show", f"{base_ref}:{name}")), json.loads((root / name).read_text()))
    for path in paths:
        name = path.relative_to(root).as_posix()
        base = json.loads(git("show", f"{base_ref}:{name}")) if name in previous else None
        doc = json.loads(path.read_text())
        if path.name == "manifest.json":
            problems = growth_problems(doc["entries"], base["entries"], doc, base) if base else []
        else:
            patterns = path.parent.name == SHELF
            problems = evaluate(doc, base, patterns=patterns)["problems"]
            if patterns:
                shards.project(path, doc)
        yield from (f"{name}: {problem}" for problem in problems)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("catalog", type=Path)
    parser.add_argument("--base", type=Path, help="previous catalog, for growth checks")
    parser.add_argument("--write-index", action="store_true", help="refresh contract fields from the canonical shards")
    args = parser.parse_args()
    try:
        path = args.catalog
        if path.is_dir():
            active = shards.load(path)
            result = {"admission_status": "admitted", "active_shards": len(active)}
        elif path.name.endswith(".shard.json"):
            shards.load(path.parent)
            result = {"admission_status": "admitted", "shard": path.name}
        else:
            doc = json.loads(path.read_text())
            if isinstance(doc, dict) and doc.get("shelf") == SHELF:
                shards.project(path, doc, write=args.write_index)
            result = evaluate(doc, json.loads(args.base.read_text()) if args.base else None)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        result = {"admission_status": "rejected", "closure_complete": False, "problems": [str(exc)]}
    print(json.dumps(result, sort_keys=True))
    return int(result["admission_status"] != "admitted")


if __name__ == "__main__":
    sys.exit(main())
