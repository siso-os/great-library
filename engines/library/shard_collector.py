"""Collect, distill and query siso.shard/1 records without a model or network."""
import argparse
import datetime as dt
from hashlib import sha256
from itertools import groupby
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import unicodedata

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check  # noqa: E402
import shards  # noqa: E402

FIELDS = shards.CONTRACT["properties"]
STAGES = FIELDS["stage"]["enum"]
GROUP = ("pillar", "sub_pillar", "tier", "stage")
ARRAYS = ("reasoning", "sources", "target_consumers", "wired_in")
TOKEN = re.compile(r"\b(?:sk-[\w-]{16,}|bearer\s+[\w.-]{8,}|(?:access[_-]?token|api[_-]?key|token)\s*[:=]\s*\S+)", re.I)


def fold(text):
    return "".join(c for c in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(c))


def deny_patterns():
    source = os.getenv("SISO_OSS_DENY_FILE")
    path = Path(source) if source else Path.home() / ".local/state/siso-oss/deny.txt"
    if not source and not path.exists():
        return []
    patterns = []
    for line in path.read_text(encoding="utf-8").splitlines():
        term = line.strip()
        if not term or term.startswith("#"):
            continue
        if term.startswith("/") and term.endswith("/"):
            pattern = term[1:-1]
        elif re.search(r"[\\\[\]()?*+|^${}]", term):
            pattern = term
        else:
            words = re.split(r"[\s_.-]+", fold(term))
            pattern = r"(?<![^\W_])" + r"[\s_.-]*".join(map(re.escape, words)) + r"(?![^\W_])"
        rule = re.compile(pattern, re.I)
        if rule.search(""):
            raise ValueError("empty deny pattern")
        patterns.append(rule)
    return patterns


def public(record, patterns):
    # Check decoded text, including nested source notes and proof receipts.
    text = json.dumps(record, ensure_ascii=False)
    text.encode("utf-8")
    normalized = fold(text) if patterns else text
    return not (check.HOME.search(text) or check.EMAIL.search(text) or TOKEN.search(text)
                or check.leaks(text) or any(rule.search(normalized) for rule in patterns))


def read_shard(path, now, patterns):
    if path.is_symlink() or not path.is_file():
        raise ValueError("expected regular shard file")
    try:
        raw = path.read_bytes()
        row = json.loads(raw.decode("utf-8"), object_pairs_hook=shards.unique)
        errors = shards.validate(row, now)
        safe = public(row, patterns)
    except (ValueError, RecursionError):
        raise ValueError("invalid JSON, duplicate key or malformed value") from None
    if not safe:
        raise ValueError("private text")
    if errors:
        # Unknown keys may themselves contain private material.
        raise ValueError(", ".join("unknown field" if " has unknown field " in e else e for e in errors))
    return row, raw


def union(items):
    unique = {}
    for item in items:
        unique.setdefault(json.dumps(item, sort_keys=True), item)
    return list(unique.values())


def merge(old, incoming, now):
    shards.check_transition(old, incoming)
    newer = shards.timestamp(incoming["updated_at"]) > shards.timestamp(old["updated_at"])
    result = dict(incoming if newer or incoming["stage"] != old["stage"] else old)
    if not newer:
        result["updated_at"] = old["updated_at"]
    for field in ARRAYS:
        result[field] = union(old[field] + incoming[field])
    errors = shards.validate(result, now)
    if errors:
        raise ValueError(", ".join(errors))
    return result


def discover(roots):
    files = set()
    for root in roots:
        if not root.is_dir():
            raise ValueError("expected a shard directory")
        files.update(root.resolve().rglob("*.shard.json"))
    return sorted(files)


def graveyard_updates(directory, original, records):
    path = directory / "graveyard.jsonl"
    # The existing ledger is verified by shards.load. Only append new retirements.
    fields = ("id", "cut_reason", "graveyard_ref")
    additions = []
    for key, row in sorted(records.items()):
        if row["stage"] != "cut":
            continue
        prior = original.get(key)
        if path.exists() and prior and prior["stage"] == "cut":
            if any(row[k] != prior[k] for k in fields):
                raise ValueError("conflicting graveyard entry")
            continue
        additions.append({k: row[k] for k in fields})
    if not additions:
        return {}
    return append_jsonl(path, additions)


def append_jsonl(path, entries):
    if not entries and path.exists():
        return {}
    prior = path.read_bytes().decode("utf-8") if path.exists() else ""
    if prior and not prior.endswith("\n"):
        prior += "\n"
    return {path: prior + "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in entries)}


def bedrock_updates(path, sources, now, patterns):
    """Bedrock scanIntake matches the original bytes by hash, even after a move."""
    if path.is_symlink() or path.name.endswith(".shard.json") or path.name == "graveyard.jsonl":
        raise ValueError("choose a separate distillation ledger")
    seen = set()
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                entry = json.loads(line, object_pairs_hook=shards.unique)
                if not isinstance(entry, dict) or not isinstance(entry.get("rawSha256"), str):
                    raise ValueError("invalid distillation ledger")
                ids = entry.get("promotedIds", [])
                if not isinstance(ids, list) or not all(isinstance(key, str) for key in ids):
                    raise ValueError("invalid distillation ledger")
                seen.update((entry["rawSha256"], key) for key in ids)
    additions = []
    for name, digest, key in sources:
        if (digest, key) not in seen:
            if not public(name, patterns):
                raise ValueError("private ledger path")
            additions.append(dict(rawPath=name, rawSha256=digest, distilledAtUtc=now.isoformat().replace("+00:00", "Z"),
                                  promotedIds=[key]))
            seen.add((digest, key))
    return append_jsonl(path, additions)


def render(value):
    return json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def write_files(outputs):
    # Finish validation and stage every output before replacing any destination.
    pending = {}
    try:
        for path, text in outputs.items():
            if path.is_symlink() or (path.exists() and not path.is_file()):
                raise ValueError("expected a regular output file")
            path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as tmp:
                pending[path] = Path(tmp.name)
                tmp.write(text)
        for path, tmp in pending.items():
            if path.exists():
                tmp.chmod(path.stat().st_mode & 0o777)
            tmp.replace(path)
    finally:
        for tmp in pending.values():
            tmp.unlink(missing_ok=True)


def catalog(directory, now, patterns):
    rows, paths = {}, {}
    if directory is None or not directory.exists():
        return rows, paths
    graveyard = directory / "graveyard.jsonl"
    files = discover([directory])
    if graveyard.is_symlink() or any(path.is_symlink() or not path.is_file() for path in files):
        raise ValueError("expected regular catalog files")
    if graveyard.exists() and (files or graveyard.stat().st_size):
        try:
            shards.load(directory, now)
        except ValueError:
            raise ValueError("invalid existing catalog or graveyard") from None
    # load() omits cut records. Keep them here to enforce terminal transitions.
    for path in files:
        row, _ = read_shard(path, now, patterns)
        key = row["id"]
        if key in rows:
            raise ValueError("duplicate catalog id")
        rows[key], paths[key] = row, path
    return rows, paths


def batch(roots, receipt, directory=None, ledger=None, intake_refs=None):
    now = dt.datetime.now(dt.timezone.utc)
    patterns = deny_patterns()
    roots = [root.resolve() for root in roots]
    prefixes = {}
    if intake_refs:
        if not ledger or len(intake_refs) != len(roots) or len(set(intake_refs)) != len(roots):
            raise ValueError("use one distinct --intake-ref per input directory with --ledger")
        if any(not re.fullmatch(r"[\w-][\w.-]*(?:/[\w-][\w.-]*)*", ref) for ref in intake_refs):
            raise ValueError("expected relative intake references")
        if any(a.is_relative_to(b) for i, a in enumerate(roots) for j, b in enumerate(roots) if i != j):
            raise ValueError("intake references require non-overlapping directories")
        prefixes = dict(zip(roots, intake_refs))
    original, paths = catalog(directory, now, patterns)
    rows = original.copy()
    rejected = receipt["rejected"]
    candidates, sources = [], []
    roots = sorted(set(roots))
    for number, path in enumerate(discover(roots), 1):
        try:
            row, raw = read_shard(path, now, patterns)
            if ledger:
                root = next(root for root in roots if path.is_relative_to(root))
                name = Path(prefixes.get(root, "")) / path.relative_to(root)
                sources.append((name.as_posix(), sha256(raw).hexdigest(), row["id"]))
            candidates.append((shards.timestamp(row["updated_at"]), STAGES.index(row["stage"]), number, row))
        except ValueError as error:
            rejected.append({"input": number, "reason": str(error)})
    # Break timestamp ties by stage and then sorted input path, independent of argv order.
    for _, _, number, row in sorted(candidates):
        key = row["id"]
        old = rows.get(key)
        try:
            if old is None:
                rows[key] = {**row, **{field: union(row[field]) for field in ARRAYS}}
                receipt["added_count"] += 1
            else:
                merged = merge(old, row, now)
                if key in original:
                    # The final diff against the catalog must also be a legal single step.
                    shards.check_transition(original[key], merged)
                rows[key] = merged
                receipt["unchanged_count" if old == merged else "merged_count"] += 1
        except ValueError as error:
            rejected.append({"input": number, "reason": str(error)})
    outputs = {}
    if directory is not None and not rejected:
        for key, row in sorted(rows.items()):
            if original.get(key) == row:
                continue
            path = paths.get(key, directory / (key + ".shard.json"))
            if key not in paths and (path.exists() or path.is_symlink()):
                raise ValueError("catalog filename belongs to another id")
            outputs[path] = render(row)
        if candidates:
            outputs.update(graveyard_updates(directory, original, rows))
            if ledger:
                outputs.update(bedrock_updates(ledger, sources, now, patterns))
    ordered = sorted(rows.values(), key=lambda r: (r["pillar"], r["sub_pillar"], r["tier"],
                                                   STAGES.index(r["stage"]), r["id"]))
    return ordered, outputs


def distill(rows, args):
    paths = [path for path in (args.out, args.markdown) if path]
    if len(set(path.resolve() for path in paths)) != len(paths) or any(
            path.name.endswith(".shard.json") or path.name == "graveyard.jsonl" for path in paths):
        raise ValueError("choose separate index and backlog outputs outside shard files")
    groups = []
    backlog = []
    for values, records in groupby(rows, key=lambda r: tuple(r[field] for field in GROUP)):
        entries = list(records)
        unwired = [r for r in entries if not r["wired_in"]]
        groups.append({**dict(zip(GROUP, values)), "entries": entries, "unwired": [r["id"] for r in unwired]})
        if unwired:
            backlog.append((values, unwired))
    outputs = {args.out: render({"groups": groups})}
    if args.markdown:
        lines = ["# Unwired shards", ""]
        # Stable sorting keeps catalog order within each tier across pillars.
        for values, unwired in sorted(backlog, key=lambda item: item[0][GROUP.index("tier")]):
            lines.extend(["## {} / {} / tier {} / {}".format(*values), ""])
            for row in unwired:
                description = " ".join((row["title"] + " — " + row["why_10x"]).split())
                lines.append(f'- `{row["id"]}` {description}')
            lines.append("")
        outputs[args.markdown] = "\n".join(lines)
    write_files(outputs)


def query(rows, args):
    filters = {k: getattr(args, k) for k in (*GROUP, "kind") if getattr(args, k) is not None}
    words = args.search.casefold().split()
    matches = []
    for row in rows:
        if any(row[k] != v for k, v in filters.items()) or (args.unwired and row["wired_in"]):
            continue
        if words:
            text = json.dumps(row, ensure_ascii=False).casefold()
            if not all(word in text for word in words):
                continue
        matches.append(row)
    if args.format == "json":
        print(render(matches), end="")
    else:
        fields = ("id", *GROUP, "kind", "title", "why_10x")
        print("\t".join(fields))
        for row in matches:
            print("\t".join(" ".join(str(row[k]).split()) for k in fields))


def main(argv=None):
    parser = argparse.ArgumentParser(prog="siso-shard-collect", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    collect = commands.add_parser("collect", help="validate and merge a whole batch")
    collect.add_argument("--from", dest="roots", type=Path, nargs="+", action="extend", required=True)
    collect.add_argument("--into", type=Path, required=True)
    collect.add_argument("--ledger", type=Path, help="record raw input hashes in Bedrock DISTILL-LEDGER.jsonl")
    collect.add_argument("--intake-ref", action="append", help="logical ledger prefix per directory, in --from order")
    collect.add_argument("--dry-run", action="store_true")
    collect.add_argument("--json", action="store_true")
    index = commands.add_parser("distill", help="group contracts and list unwired ideas")
    index.add_argument("--out", type=Path, required=True)
    index.add_argument("--markdown", type=Path)
    lookup = commands.add_parser("query", help="filter contracts offline")
    for command in (index, lookup):
        command.add_argument("--shards", dest="roots", type=Path, nargs="+", action="extend", required=True)
    for field in (*GROUP, "kind"):
        lookup.add_argument("--" + field.replace("_", "-"), choices=FIELDS[field].get("enum"),
                            type=int if field == "tier" else str)
    lookup.add_argument("--unwired", action="store_true")
    lookup.add_argument("--search", default="")
    lookup.add_argument("--format", choices=("json", "table"), default="table")
    args = parser.parse_args(argv)
    receipt = dict(added_count=0, merged_count=0, unchanged_count=0, rejected=[])
    try:
        rows, outputs = batch(args.roots, receipt, getattr(args, "into", None), getattr(args, "ledger", None),
                              getattr(args, "intake_ref", None))
        if not receipt["rejected"]:
            if args.command == "distill":
                distill(rows, args)
            elif args.command == "query":
                query(rows, args)
            elif not args.dry_run:
                write_files(outputs)
    except (OSError, UnicodeError, json.JSONDecodeError, re.error, RecursionError):
        receipt["rejected"].append({"reason": "cannot read or write catalog, inputs or privacy rules"})
    except ValueError as error:
        receipt["rejected"].append({"reason": str(error)})
    if args.command == "collect" and args.json:
        print(json.dumps(receipt, sort_keys=True))
    elif receipt["rejected"]:
        for error in receipt["rejected"]:
            print("rejected", error.get("input", "catalog"), error["reason"], file=sys.stderr)
    elif args.command == "collect":
        print("added {added_count}, merged {merged_count}, unchanged {unchanged_count}".format(**receipt))
    return int(bool(receipt["rejected"]))


if __name__ == "__main__":
    sys.exit(main())
