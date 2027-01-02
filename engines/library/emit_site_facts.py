"""Generate the boot page, inspection and public facts from tracked inputs, offline.

    python3 engines/library/emit_site_facts.py --boot
    python3 engines/library/library.py bench --write-receipt docs/receipts/library-bench.json
    python3 engines/library/emit_site_facts.py
    python3 engines/library/emit_site_facts.py --check       # byte for byte, for release/*
    python3 engines/library/emit_site_facts.py --check-tree  # for every other change
    python3 engines/library/emit_site_facts.py --native
"""
import datetime
from hashlib import sha256
import json
import math
import re
import statistics
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
import library  # noqa: E402

RECEIPT_REL = "docs/receipts/library-bench.json"
OUT_REL = "site-facts.json"
BOOT = "AGENTS.md"
TEMPLATE = "docs/agents.in.md"
ECOSYSTEM = "ECOSYSTEM.json"
OUTPUTS = [BOOT, ECOSYSTEM, OUT_REL]
EXTERNAL_OUTPUTS = ["web/index.html"]  # generated too, but written and checked by web/build.py
KINDS = ("cli", "hook", "mcp", "part", "shelf", "skill", "unit")
BENCH = "library-bench"
ID = "great-library"


def _unique(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("duplicate JSON key")
    return data


def _load_json(path):
    return json.loads(path.read_bytes().decode(), object_pairs_hook=_unique)


def shelf_manifests(root, files):
    if TEMPLATE not in files:
        raise ValueError(f"missing tracked input {TEMPLATE}")
    return {p.parent.name: _load_json(p) for p in library.matching(root, files, "catalogs/*/manifest.json")}


def boot_page(root, manifests):
    template = (root / TEMPLATE).read_bytes().decode()
    if template.count("<!-- inventory -->") != 1:
        raise ValueError(f"{TEMPLATE} needs one inventory marker")
    lines = [f"## {len(manifests)} shelves", ""]
    for name, shelf in manifests.items():
        if name != shelf["id"]:
            raise ValueError(f"wrong shelf id in catalogs/{name}/manifest.json")
        lines.append(f"- {name} ({shelf['state']}, {shelf['licence']})")
    page = template.replace("<!-- inventory -->", "\n".join(lines)).encode()
    if len(page) > 4096 or not page.endswith(b"\n") or b"\r" in page or page.startswith(b"\xef\xbb\xbf"):
        raise ValueError(f"{BOOT} must fit in 4096 UTF-8 bytes with LF endings and no BOM")
    return page


def compute_facts(root=ROOT, *, files=None, manifests=None):
    """Keep the native site-facts/1 detail available to existing consumers."""
    if files is None:
        files = library.tracked(root)
    layers = _load_json(root / "layers.json")
    allowlist = _load_json(root / "schemas/licence-allowlist.json")
    sources = _load_json(root / "SOURCES.json")
    receipt_path = root / RECEIPT_REL
    if not receipt_path.exists():
        raise FileNotFoundError(
            f"missing {RECEIPT_REL}: run python3 engines/library/library.py bench --write-receipt {RECEIPT_REL}"
        )
    receipt = _load_json(receipt_path)

    if manifests is None:
        manifests = shelf_manifests(root, files)

    # God Questions: directly count Tier 0, Tier 1 JSONL records, and Tier 2 pointers
    crown_questions = _load_json(root / "catalogs/god-questions/tier-0-crown-12.json")["questions"]
    tier1_files = library.matching(root, files, "catalogs/god-questions/tier-1/*.jsonl")
    tier1_count = sum(
        sum(1 for line in p.read_text(encoding="utf-8").splitlines() if line.strip())
        for p in tier1_files
    )
    tier2_data = _load_json(root / "catalogs/god-questions/tier-2-pointers.json")
    canonical_gq_data = _load_json(root / "catalogs/god-questions/canonical-index.json")

    # UI Hub: directly count curated looks held in this repo
    looks = _load_json(root / "catalogs/ui-hub/looks.json")["looks"]

    # Books: manifest schemas + published index count from manifest
    book_schemas = library.matching(root, files, "catalogs/books/manifests/schemas/*.json")

    # Declassified Records: directly count collections and verified archive sources
    declassified_collections = _load_json(root / "catalogs/declassified/collections.json")["collections"]
    declassified_sources = _load_json(root / "catalogs/declassified/source-index.json")["sources"]
    declassified_official = sum(1 for s in declassified_sources if s.get("official") is True)

    # People Graph: directly count v3 DDL and synthetic sample SQL files; 0 real people held here
    pg_v3_ddl = library.matching(root, files, "catalogs/people-graph/schema/v3/ddl/*.sql")
    pg_v3_samples = library.matching(root, files, "catalogs/people-graph/schema/v3/sample/*.sql")

    # Vertical Market Atlas: directly count tracked white-label catalogs and capabilities
    va_files = [
        p for p in library.matching(root, files, "catalogs/vertical-atlas/*.json")
        if p.name != "manifest.json"
    ]
    va_capabilities = sum(len(_load_json(p).get("capabilities", [])) for p in va_files)

    license_first_line = (root / "LICENSE").read_text(encoding="utf-8").splitlines()[0].strip()
    repo_licence = "MIT" if license_first_line.startswith("MIT License") else license_first_line

    return {
        "schema": "siso.site-facts/1",
        "repository": "siso-os/great-library",
        "domain": "great-library",
        "ships_to_clients": layers["ships_to_clients"],
        "licence": repo_licence,
        "generated_from": "engines/library/emit_site_facts.py",
        "verified_at": receipt["measured_at"],
        "sources_pinned_on": sources["pinned_on"],
        "sources_count": len(sources["sources"]),
        "shelves_total": len(manifests),
        "urls": {
            "site": "https://library.sisolabs.space",
            "ui": "https://ui.sisolabs.space",
            "labs": "https://www.sisolabs.space",
            "repository": "https://github.com/siso-os/great-library",
        },
        "licence_fence": {
            "allowed_spdx": allowlist["allowed"],
            "reference_only_spdx": allowlist.get("reference_only_spdx", []),
            "client_promotion_strict_permissive_only": "MPL-2.0" not in allowlist["allowed"],
        },
        "catalogs": {
            "god_questions": {
                "state": manifests["god-questions"]["state"],
                "licence": manifests["god-questions"]["licence"],
                "engine": manifests["god-questions"].get("engine"),
                "crown_tier_0": len(crown_questions),
                "tier_1_bundles": len(tier1_files),
                "tier_1_questions": tier1_count,
                "total_held_here": len(crown_questions) + tier1_count,
                "tier_2_experiment_pointers": len(tier2_data["experiments"]),
                "canonical_index_records": len(canonical_gq_data["records"]),
            },
            "ui_hub": {
                "state": manifests["ui-hub"]["state"],
                "licence": manifests["ui-hub"]["licence"],
                "looks_held_here": len(looks),
                "engine": manifests["ui-hub"]["engine"],
                "ships_to_clients": manifests["ui-hub"]["ships_to_clients"],
                "live_catalog_url": "https://ui.sisolabs.space",
            },
            "books": {
                "state": manifests["books"]["state"],
                "licence": manifests["books"]["licence"],
                "published_index_books": manifests["books"]["entries"],
                "manifest_schemas": len(book_schemas),
                "engine": manifests["books"]["engine"],
                "releases_url": manifests["books"]["pointer"]["url"],
            },
            "declassified": {
                "state": manifests["declassified"]["state"],
                "licence": manifests["declassified"]["licence"],
                "collections": len(declassified_collections),
                "sources": len(declassified_sources),
                "official_sources": declassified_official,
                "total_entries": len(declassified_collections) + len(declassified_sources),
                "engine": manifests["declassified"]["engine"],
            },
            "people_graph": {
                "state": manifests["people-graph"]["state"],
                "licence": manifests["people-graph"]["licence"],
                "status": "schema_and_engine_only_zero_real_people",
                "people_held_here": manifests["people-graph"]["entries"],
                "v3_ddl_files": len(pg_v3_ddl),
                "v3_sample_files": len(pg_v3_samples),
                "pii_audit": manifests["people-graph"]["pii_audit"],
                "engine": manifests["people-graph"]["engine"],
            },
            "software_hub": {
                "state": manifests["software-hub"]["state"],
                "licence": manifests["software-hub"]["licence"],
                "entries_copied_here": manifests["software-hub"]["entries"],
                "pointer_url": manifests["software-hub"]["pointer"]["url"],
            },
            "world_graph": {
                "state": manifests["world-graph"]["state"],
                "licence": manifests["world-graph"]["licence"],
                "entries_copied_here": manifests["world-graph"]["entries"],
                "pointer_url": manifests["world-graph"]["pointer"]["url"],
            },
            "frontier_patterns": {
                "state": manifests["frontier-patterns"]["state"],
                "licence": manifests["frontier-patterns"]["licence"],
                "entries_held_here": len(library.matching(root, files, "catalogs/frontier-patterns/shards/**/*.shard.json")),
            },
            "ideas": {
                "state": manifests["ideas"]["state"],
                "licence": manifests["ideas"]["licence"],
                "status": "schema_template_only",
                "entries_held_here": manifests["ideas"]["entries"],
            },
            "vertical_atlas": {
                "state": manifests["vertical-atlas"]["state"],
                "licence": manifests["vertical-atlas"]["licence"],
                "catalogs_held_here": len(va_files),
                "capabilities_held_here": va_capabilities,
                "engine": manifests["vertical-atlas"]["engine"],
            },
            **{
                shelf_id.replace("-", "_"): {
                    "state": manifests[shelf_id]["state"],
                    "licence": manifests[shelf_id]["licence"],
                    "entries_held_here": len(_load_json(root / "catalogs" / shelf_id / "entries.json")["entries"]),
                }
                for shelf_id in ("architecture-patterns", "merge-vcs", "formal-verif", "ast-gates", "dst-ci-sandbox", "rust-db-media", "frontier-labs", "sit-on-top-atlas", "game-studio")
            },
        },
        "benchmark": {
            "receipt_path": RECEIPT_REL,
            "command": receipt["command"],
            "measured_at": receipt["measured_at"],
            "measured_on_commit": receipt["measured_on_commit"],
            "inputs_sha256": receipt["inputs_sha256"],
            "records_indexed": receipt["records_indexed"],
            "passed": receipt["score"]["passed"],
            "total": receipt["score"]["total"],
            "pass_at": receipt["score"]["pass_at"],
            "passed_gate": receipt["score"]["passed_gate"],
            "token_budget": receipt["token_budget"],
            "median_tokens": receipt["tokens"]["median"],
            "max_tokens": receipt["tokens"]["max"],
            "elapsed_ms": receipt["elapsed_ms"],
        },
    }


def ref(path, pointer=None):
    return {"path": path, "line": 1, "pointer": pointer}


def inventory_hash(root, files):
    """Hash tracked definitions separately from generated pages and timed evidence."""
    digest = sha256()
    for name, mode in sorted(files.items()):
        if name in OUTPUTS or name in EXTERNAL_OUTPUTS or name == RECEIPT_REL:
            continue
        blob = sha256((root / name).read_bytes()).hexdigest().encode()
        digest.update(name.encode() + b"\0" + mode + b"\0" + blob + b"\n")
    return digest.hexdigest()


def origins(root):
    rows = []
    for i, source in enumerate(_load_json(root / "SOURCES.json")["sources"]):
        kind = {"copied": "copied", "pointer": "external", "held": "held"}[source["mode"]]
        if source["commit"]:
            pin = "git:" + source["commit"]
        elif "sha256" in source:
            pin = "sha256:" + source["sha256"]
        elif source["id"] == ID:
            kind, pin = "local", None
        else:
            raise ValueError("missing source pin")
        rows.append({
            "id": source["id"], "kind": kind, "pin": pin,
            "repo": source["repository"] if source.get("origin_visibility") == "public" else None,
            "license": source["licence"], "into": source["into"], "evidence": ref("SOURCES.json", f"/sources/{i}"),
        })
    return sorted(rows, key=lambda row: row["id"])


def graph(root):
    layers = _load_json(root / "layers.json")
    components, edges = [], []
    for group in ("order", "outside_the_order"):
        for i, folder in enumerate(layers[group]):
            evidence = ref("layers.json", f"/{group}/{i}")
            ordered = group == "order"
            components.append({
                "id": folder.lstrip("_"), "path": folder, "layer": folder if ordered else None,
                "bucket": None, "ships": layers["ships_to_clients"], "evidence": evidence,
            })
            if ordered:
                for earlier in layers[group][:i]:
                    edges.append({"from": f"{ID}/{folder}", "to": f"{ID}/{earlier}",
                                  "kind": "allows", "evidence": evidence})
    return (sorted(components, key=lambda row: row["id"]),
            sorted(edges, key=lambda row: (row["from"], row["to"])))


def inspection(root, files, manifests, boot, native):
    components, edges = graph(root)
    capabilities = [
        {"kind": "shelf", "id": name, "owner": "catalogs", "mode": "read",
         "evidence": ref(f"catalogs/{name}/manifest.json")}
        for name in manifests
    ]
    checks = [
        {"id": name, "argv": ["python3", "-B", path, *args], "evidence": ref(path)}
        for name, path, *args in (
            ("inventory", "engines/library/emit_site_facts.py", "--check-tree"),
            ("repo", "engines/library/check.py"),
            ("web", "web/build.py", "--check"),
        )
    ]
    benchmarks = [{
        "id": BENCH, "argv": ["python3", "-B", "engines/library/library.py", "bench"],
        "unit": "questions", "direction": "higher", "receipt": RECEIPT_REL, "maxAgeDays": 14,
        "evidence": ref("schemas/discovery-benchmark.json", "/pass_at"),
    }]
    bench = native["benchmark"]
    result = {
        "id": BENCH, "status": "measured" if bench["passed_gate"] else "failed",
        "value": bench["passed"] if bench["passed_gate"] else None, "unit": "questions",
        "receipt": RECEIPT_REL, "sha256": sha256((root / RECEIPT_REL).read_bytes()).hexdigest(),
        "measuredInputsSha256": bench["inputs_sha256"], "measuredAt": bench["measured_at"],
        "evidence": ref(RECEIPT_REL, "/score/passed"),
    }
    record = {
        "schema": "siso.inspection/1", "id": ID, "domain": ID,
        "repository": native["repository"], "source": native["repository"], "root": None,
        "visibility": "public", "inputsSha256": inventory_hash(root, files), "status": "verified",
        "boot_bytes": len(boot), "components": components, "edges": edges, "sources": origins(root),
        "capabilities": capabilities, "checks": checks, "benchmarks": benchmarks,
        "outputs": OUTPUTS, "receipts": {BENCH: result},
    }
    counts = {name: len(record[name]) for name in ("components", "edges", "sources", "capabilities", "checks", "benchmarks")}
    for kind in KINDS:
        counts["capabilities." + kind] = sum(row["kind"] == kind for row in capabilities)
    for shelf, detail in native["catalogs"].items():
        counts.update({f"catalogs.{shelf}.{key}": value for key, value in detail.items() if type(value) is int})
    record["counts"] = counts
    return record


def render(root=ROOT):
    files = library.tracked(root)
    for path in (RECEIPT_REL, "layers.json", "SOURCES.json", "LICENSE", "schemas/discovery-benchmark.json",
                 "schemas/licence-allowlist.json", "catalogs/god-questions/tier-0-crown-12.json",
                 "catalogs/god-questions/tier-2-pointers.json", "catalogs/god-questions/canonical-index.json",
                 "catalogs/declassified/collections.json",
                 "catalogs/declassified/source-index.json", "catalogs/ui-hub/looks.json"):
        if path not in files:
            raise ValueError(f"missing tracked input {path}")
    manifests = shelf_manifests(root, files)
    boot = boot_page(root, manifests)
    native = compute_facts(root, files=files, manifests=manifests)
    record = inspection(root, files, manifests, boot, native)
    facts = {
        "schema": "siso.site-facts/2", "id": ID, "domain": ID,
        "inputsSha256": record["inputsSha256"], "inventorySha256": sha256(library.canonical(record)).hexdigest(),
        "version": None, "license": native["licence"], "siteUrl": native["urls"]["site"],
        "docsUrl": native["urls"]["repository"] + "#readme", "demoUrl": None,
        "counts": [{"id": key, "value": value, "rule": key, "evidence": ref(ECOSYSTEM, f"/inspection/counts/{key}")}
                   for key, value in sorted(record["counts"].items())],
        "results": list(record["receipts"].values()),
    }
    return {
        BOOT: boot,
        ECOSYSTEM: library.canonical({"schema": "siso.ecosystem/1", "inspection": record}),
        OUT_REL: library.canonical(facts),
    }


def render_facts(root=ROOT):
    return render(root)[OUT_REL].decode()


def verify_receipt(root, *, fresh=True):
    """Replay search without a timer and independently score the recorded question rows.

    With fresh=False the receipt may describe an older tree. Its own rows must still add up,
    answer today's questions, and today's replay must pass the gate.
    """
    receipt = _load_json(root / RECEIPT_REL)
    errors = []
    if (root / RECEIPT_REL).read_bytes() != library.canonical(receipt):
        errors.append(f"{RECEIPT_REL} is not canonical JSON")
    if not re.fullmatch("[0-9a-f]{64}", receipt["inputs_sha256"]):
        errors.append(f"{RECEIPT_REL}: inputs_sha256 is not a digest")
    if fresh and receipt["inputs_sha256"] != library.inputs_sha256(root):
        errors.append(f"{RECEIPT_REL}: inputs_sha256 drift, refresh the benchmark receipt")
    elapsed = receipt["elapsed_ms"]
    if type(elapsed) not in (float, int) or not math.isfinite(elapsed) or elapsed <= 0:
        errors.append("invalid recorded elapsed_ms")
    datetime.datetime.strptime(receipt["measured_at"], "%Y-%m-%dT%H:%M:%SZ")
    spec, replay = library.bench(root)
    questions = receipt["questions"]
    expected = [
        {"id": qid, "answer_in": question["answer_in"], "ok": ok, "tokens": used, "reason": reason}
        for question, (qid, ok, used, reason) in zip(spec["questions"], replay, strict=True)
    ]
    if fresh and library.canonical(questions) != library.canonical(expected):
        errors.append("benchmark question rows differ from untimed replay")
        return errors
    if [(q["id"], q["answer_in"]) for q in questions] != [(q["id"], q["answer_in"]) for q in expected]:
        errors.append("benchmark question rows do not match the specification")
        return errors
    if any(type(q["ok"]) is not bool or type(q["tokens"]) is not int or q["tokens"] < 0 for q in questions):
        errors.append("benchmark question rows are malformed")
        return errors
    if sum(q["ok"] for q in expected) < spec["pass_at"]:
        errors.append("the benchmark does not pass its gate on this tree")
    used = [q["tokens"] for q in questions]
    passed = [q["tokens"] for q in questions if q["ok"] and q["tokens"] <= spec["token_budget"]]
    gate = len(passed) >= spec["pass_at"]
    if not gate or receipt["score"]["passed_gate"] is not True:
        errors.append("benchmark receipt did not pass its gate")
    fields = {
        "schema": "great-library.bench-receipt/1", "command": "python3 engines/library/library.py bench",
        "what_it_measures": spec["what_it_measures"], "records_indexed": sum(1 for _ in library.records(root)) if fresh else receipt["records_indexed"],
        "token_budget": spec["token_budget"],
        "score": {"passed": len(passed), "total": len(used), "pass_at": spec["pass_at"], "passed_gate": gate},
        "tokens": {"min": min(used), "max": max(used), "median": round(statistics.median(used)),
                   "mean": round(statistics.mean(used), 1), "passed_max": max(passed, default=0),
                   "passed_median": round(statistics.median(passed)) if passed else 0},
    }
    for name, value in fields.items():
        if library.canonical(receipt[name]) != library.canonical(value):
            errors.append(f"{RECEIPT_REL}: {name} disagrees with benchmark rows or specification")
    return errors


def committed_problems(root):
    """Do the committed outputs agree with each other? They may be older than the tree."""
    errors = []

    def expect(ok, detail):
        if not ok:
            errors.append(detail)

    files = library.tracked(root)
    missing = [f"missing tracked {path}" for path in OUTPUTS if path not in files or not (root / path).is_file()]
    if missing:
        return missing
    for path in (*OUTPUTS, RECEIPT_REL):
        staged = subprocess.check_output(["git", "-C", root, "show", ":" + path])
        expect(staged == (root / path).read_bytes(), f"{path}: the index differs from the worktree")
    boot = (root / BOOT).read_bytes()
    document, facts, receipt = (_load_json(root / path) for path in (ECOSYSTEM, OUT_REL, RECEIPT_REL))
    for path, data in ((ECOSYSTEM, document), (OUT_REL, facts)):
        expect((root / path).read_bytes() == library.canonical(data), f"{path}: not canonical JSON")
    expect(set(document) == {"schema", "inspection"} and document["schema"] == "siso.ecosystem/1", f"{ECOSYSTEM}: invalid schema")
    record = document["inspection"]
    expect(record["schema"] == "siso.inspection/1" and record["id"] == record["domain"] == ID
           and record["status"] == "verified" and record["outputs"] == OUTPUTS,
           f"{ECOSYSTEM}: invalid inspection schema, identity, status or outputs")
    expect(re.fullmatch("[0-9a-f]{64}", record["inputsSha256"]), f"{ECOSYSTEM}: inputsSha256 is not a digest")
    expect(record["boot_bytes"] == len(boot) and 0 < len(boot) <= 4096,
           f"{ECOSYSTEM}: boot_bytes {record['boot_bytes']}, {BOOT} has {len(boot)}")
    for group in ("components", "edges", "sources", "capabilities", "checks", "benchmarks"):
        expect(record["counts"][group] == len(record[group]), f"{ECOSYSTEM}: count of {group}")
    for kind in KINDS:
        expect(record["counts"]["capabilities." + kind] == sum(row["kind"] == kind for row in record["capabilities"]),
               f"{ECOSYSTEM}: count of capabilities.{kind}")
    owners = {row["id"] for row in record["components"]}
    ends = {f"{ID}/{owner}" for owner in owners}
    expect(all({row["from"], row["to"]} <= ends for row in record["edges"]), f"{ECOSYSTEM}: edge endpoint")
    expect(all(row["owner"] in owners for row in record["capabilities"]), f"{ECOSYSTEM}: capability owner")
    expect(facts["schema"] == "siso.site-facts/2" and facts["id"] == facts["domain"] == ID, f"{OUT_REL}: invalid schema or identity")
    expect(facts["inventorySha256"] == sha256(library.canonical(record)).hexdigest(), f"{OUT_REL}: inventorySha256 drift")
    expect(facts["inputsSha256"] == record["inputsSha256"], f"{OUT_REL}: inputsSha256 differs from {ECOSYSTEM}")
    expect({row["id"]: row["value"] for row in facts["counts"]} == record["counts"], f"{OUT_REL}: counts differ from {ECOSYSTEM}")
    expect(facts["results"] == list(record["receipts"].values()), f"{OUT_REL}: results differ from {ECOSYSTEM}")
    result = record["receipts"][BENCH]
    expect((result["sha256"], result["value"], result["measuredInputsSha256"], result["measuredAt"])
           == (sha256((root / RECEIPT_REL).read_bytes()).hexdigest(), receipt["score"]["passed"],
               receipt["inputs_sha256"], receipt["measured_at"]), f"{ECOSYSTEM}: result differs from {RECEIPT_REL}")
    # The shelf list may lag, but policy prose may not: an edit to the boot template must ship its page.
    before, after = (root / TEMPLATE).read_bytes().split(b"<!-- inventory -->")
    listing = boot[len(before):len(boot) - len(after)]
    expect(boot.startswith(before) and boot.endswith(after)
           and re.fullmatch(rb"## \d+ shelves\n(?:\n- [^\n]+)+", listing), f"{BOOT}: text differs from {TEMPLATE}")
    return errors


def check_tree(root=ROOT):
    """For routine PRs: the tree renders, twice alike, and the committed outputs agree with each other.

    Counts, the whole-tree digest and the timed receipt may be out of date, so two PRs
    need not edit the same generated line. release/* refreshes them and runs --check.
    """
    try:
        first, second = render(root), render(root)
        errors = [f"{path}: two renders differ" for path in first if first[path] != second[path]]
        return errors + committed_problems(root) + verify_receipt(root, fresh=False)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.CalledProcessError) as exc:
        return [f"invalid inspection input: {exc!r}"]


def check_facts(root=ROOT):
    try:
        outputs = render(root)
        files = library.tracked(root)
        errors = []
        for path, expected in outputs.items():
            actual = root / path
            if path not in files or not actual.is_file():
                errors.append(f"missing tracked {path}")
            elif actual.read_bytes() != expected:
                errors.append(f"{path} is out of date: run python3 engines/library/emit_site_facts.py")
        if (root / BOOT).is_file():
            errors.extend(verify_receipt(root))
        return errors
    except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError) as exc:
        return [f"invalid inspection input: {exc}"]


def main(argv):
    if argv in (["--check"], ["--check-tree"]):
        errors = check_facts() if argv == ["--check"] else check_tree()
        for error in errors:
            print(f"FAIL {error}", file=sys.stderr)
        if not errors:
            print("ok   AGENTS.md, ECOSYSTEM.json, site-facts.json and benchmark receipt")
        return int(bool(errors))
    if argv == ["--native"]:
        print(json.dumps(compute_facts(), indent=2))
        return 0
    if argv == ["--boot"]:
        outputs = {BOOT: boot_page(ROOT, shelf_manifests(ROOT, library.tracked(ROOT)))}
    elif not argv:
        outputs = render()
    else:
        print(__doc__)
        return 2
    for path, data in outputs.items():
        (ROOT / path).write_bytes(data)
        print(f"wrote {path} ({len(data)} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
