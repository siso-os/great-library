"""Compile JSONL market atlases and validate white-label Vertical Market Atlas catalogs.

Two offline stdlib-only modes:
1. Validate committed vertical catalogs against schemas/licence-allowlist.json,
   privacy/white-label deny rules, and catalogs/parts-graph.json job_id links:
       python3 engines/vertical-atlas/compiler.py --check [--json]
2. Compile a directory of five JSONL tables into a deterministic market atlas:
       python3 engines/vertical-atlas/compiler.py <directory> --out <dir>
"""

import argparse
import ipaddress
import json
import os
import re
import sys
from graphlib import CycleError, TopologicalSorter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TABLES = ("entities", "edges", "tools", "usecases", "open_questions")
POLICY = ROOT / "schemas/licence-allowlist.json"
DEFAULT_VERTICAL_DIR = ROOT / "catalogs/vertical-atlas"
DEFAULT_PARTS_GRAPH = ROOT / "catalogs/parts-graph.json"
RATINGS = {"low": 1, "unknown": 2, "medium": 2, "high": 3}
NEED = {"yes": 0, "partial": 0.5, "unknown": 0.5, "no": 1}
STATES = {"up", "walled", "parked", "nxdomain", "error"}

# Public-safe leak patterns (never embed private names literally in public code).
HOME_PATH_RE = re.compile(r"(?:/Users/|/home/|/Volumes/|[A-Z]:\\Users\\)([\w.-]+)")
STAND_IN_USERS = {"user", "example", "x", "me"}
EMAIL_RE = re.compile(r"(?<![\w.%+/-])[\w.%+-]+@((?:[\w-]+\.)+[A-Za-z]{2,})")
SAFE_EMAIL_RE = re.compile(r"(?:^|\.)(?:example(?:\.\w+)?|test|invalid|localhost|users\.noreply\.github\.com)$", re.I)
IP_RE = re.compile(r"(?<![\d.])\d{1,3}(?:\.\d{1,3}){3}(?![\d.])(?:/\d+\b)?")
PHONE_RE = re.compile(r"(?<![\w.+-])\+\d{1,3}[ .-]?\(?\d{2,4}\)?(?:[ .-]?\d{2,4}){2,3}(?![\w-])")
BUILT_IN_WHITE_LABEL_DENY = (
    "client-only-secret",
    "private-client-internal",
)


def liveness(observations):
    """Replay oldest first. A third consecutive miss is not a new death."""
    if not isinstance(observations, list):
        raise ValueError("observations must be a list")
    misses = 0
    events = []
    for index, state in enumerate(observations):
        if not isinstance(state, str) or state not in STATES:
            raise ValueError(f"invalid observation at index {index}")
        misses = 0 if state in ("up", "walled") else misses + 1
        if misses == 2:
            events.append({"event": "died", "index": index})
    return {"last": observations[-1] if observations else None, "misses": misses,
            "alive": misses < 2 if observations else None, "events": events}


def rating(row, field, scale=RATINGS):
    value = row.get(field, "unknown")
    if not isinstance(value, str) or value not in scale:
        raise ValueError(f"{row['id']}: invalid {field}")
    return value


def score_tool(row, allowed):
    value = rating(row, "copy_value")
    effort = rating(row, "copy_effort")
    owned = rating(row, "already_have", NEED)
    licence = row.get("licence")
    reusable = isinstance(licence, str) and licence in allowed
    score = RATINGS[value] * (4 - RATINGS[effort]) * NEED[owned]
    return dict(row, copy_value=value, copy_effort=effort, already_have=owned,
                reference_only=not reusable, copy_score=score if reusable else 0)


def required(row, key):
    value = row.get(key)
    if not isinstance(value, str) or not value.strip() or value.strip() != value:
        raise ValueError(f"expected a non-blank {key}")
    return value


def read_table(path):
    rows = {}
    with path.open(encoding="utf-8") as source:
        for number, line in enumerate(source, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
                if not isinstance(row, dict):
                    raise ValueError("expected an object")
                key = required(row, "id")
                if key in rows:
                    raise ValueError(f"duplicate id {key}")
                rows[key] = row
            except ValueError as exc:
                raise ValueError(f"{path.name}:{number}: {exc}") from exc
    return dict(sorted(rows.items()))


def lookup(table, key, owner):
    if not isinstance(key, str) or key not in table:
        raise ValueError(f"{owner}: broken foreign key {key!r}")
    return table[key]


def compile_atlas(directory):
    entities, edges, tools, cases, questions = (
        read_table(directory / f"{name}.jsonl") for name in TABLES
    )
    if not entities:
        raise ValueError("expected at least one entity")
    policy = json.loads(POLICY.read_text(encoding="utf-8"))
    allowed = set(policy["allowed"]) - set(policy["reference_only_spdx"])
    unknowns = []

    def track(table, row, fields):
        for field in fields:
            if row.get(field) in (None, "", "unknown", "none"):
                unknowns.append({"table": table, "id": row["id"], "field": field})

    for key, row in entities.items():
        required(row, "name")
        impact, fit = rating(row, "impact"), rating(row, "fit")
        entity = dict(row, impact=impact, fit=fit, rank=RATINGS[impact] * RATINGS[fit],
                      liveness=liveness(row.get("observations", [])), incoming=[], outgoing=[],
                      usecase_ids=[], question_ids=[])
        entities[key] = entity
        track("entities", entity, ("impact", "fit"))

    graph = TopologicalSorter()
    for key, edge in edges.items():
        source = lookup(entities, edge.get("from"), key)
        target = lookup(entities, edge.get("to"), key)
        source["outgoing"].append(key)
        target["incoming"].append(key)
        graph.add(target["id"], source["id"])
    try:
        graph.prepare()
    except CycleError as exc:
        raise ValueError(f"cycle in edges: {exc.args[1]}") from exc

    for key, row in tools.items():
        required(row, "name")
        tools[key] = score_tool(row, allowed)
        track("tools", tools[key], ("copy_value", "copy_effort", "already_have", "licence"))

    unused = set(tools)
    for key, case in cases.items():
        required(case, "name")
        entity = lookup(entities, case.get("entity_id"), key)
        entity["usecase_ids"].append(key)
        ids = case.get("tool_ids")
        if not isinstance(ids, list):
            raise ValueError(f"{key}: expected tool_ids list")
        for tool_id in ids:
            lookup(tools, tool_id, key)
            unused.discard(tool_id)
        if len(set(ids)) != len(ids):
            raise ValueError(f"{key}: duplicate tool_ids")
        case["tool_ids"] = sorted(ids)
        case["gap"] = not any(not tools[t]["reference_only"] for t in ids)

    for key, question in questions.items():
        required(question, "question")
        lookup(entities, question.get("entity_id"), key)["question_ids"].append(key)
    if unused:
        raise ValueError(f"orphan tools: {sorted(unused)}")
    for key, entity in entities.items():
        if not any(entity[f] for f in ("incoming", "outgoing", "usecase_ids", "question_ids")):
            raise ValueError(f"orphan entity: {key}")

    catalog = dict(entities=entities, edges=edges, tools=tools, usecases=cases,
                   open_questions=questions, unknowns=unknowns)
    catalog["metrics"] = {
        **{name: len(catalog[name]) for name in TABLES},
        "unknown_fields": len(unknowns),
        "gaps": sum(case["gap"] for case in cases.values()),
        "reference_only": sum(tool["reference_only"] for tool in tools.values()),
        "died": sum(len(e["liveness"]["events"]) for e in entities.values()),
    }
    return catalog


def _is_private_ip(token):
    if token == "169.254.0.0/16":
        return False
    try:
        ip = ipaddress.ip_address(token.partition("/")[0])
    except ValueError:
        return False
    shared = ip in ipaddress.ip_network((0x64400000, 10))
    return (ip.is_private and not ip.is_loopback and not ip.is_unspecified) or shared


def _load_deny_words(extra_words=()):
    words = [w.strip().lower() for w in BUILT_IN_WHITE_LABEL_DENY if w.strip()]
    for env_var in ("GL_DENY_FILE", "SISO_OSS_DENY_FILE"):
        raw = os.environ.get(env_var)
        if raw:
            deny_path = Path(raw)
            if deny_path.is_file():
                for line in deny_path.read_text(encoding="utf-8").splitlines():
                    cleaned = line.strip()
                    if cleaned and not cleaned.startswith("#"):
                        words.append(cleaned.lower())
    for word in extra_words:
        cleaned = str(word).strip().lower()
        if cleaned:
            words.append(cleaned)
    return sorted(set(words))


def _scan_white_label(text, label, deny_words):
    findings = []
    for line_no, line in enumerate(text.splitlines(), 1):
        if any(m[1].lower() not in STAND_IN_USERS for m in HOME_PATH_RE.finditer(line)):
            findings.append(f"{label}:{line_no}: forbidden local home/disk path")
        for m in EMAIL_RE.finditer(line):
            if not SAFE_EMAIL_RE.search(m[1]):
                findings.append(f"{label}:{line_no}: forbidden email address")
        if any(_is_private_ip(m[0]) for m in IP_RE.finditer(line)):
            findings.append(f"{label}:{line_no}: forbidden private IP address")
        if PHONE_RE.search(line):
            findings.append(f"{label}:{line_no}: forbidden phone number")
        low = line.lower()
        for word in deny_words:
            if re.search(rf"(?<![a-z0-9]){re.escape(word)}(?![a-z0-9])", low):
                findings.append(f"{label}:{line_no}: forbidden brand/client term")
    return findings


def validate_vertical_catalogs(
    catalogs_dir=DEFAULT_VERTICAL_DIR,
    parts_graph_path=DEFAULT_PARTS_GRAPH,
    allowlist_path=POLICY,
    repo_root=ROOT,
    deny_words=(),
):
    """Validate white-label vertical catalogs against licence fence, privacy rules, and parts-graph job IDs."""
    catalogs_dir = Path(catalogs_dir)
    parts_graph_path = Path(parts_graph_path)
    allowlist_path = Path(allowlist_path)
    repo_root = Path(repo_root)

    policy = json.loads(allowlist_path.read_text(encoding="utf-8"))
    ref_only = set(policy.get("reference_only_spdx", []))
    allowed = sorted(set(policy.get("allowed", [])) - ref_only)
    allowed_set = set(allowed)

    if not parts_graph_path.is_file():
        raise ValueError(f"missing parts graph at {parts_graph_path}")
    parts_graph = json.loads(parts_graph_path.read_text(encoding="utf-8"))
    jobs_by_id = {job["id"]: job for job in parts_graph.get("jobs", []) if isinstance(job, dict) and "id" in job}

    deny = _load_deny_words(deny_words)
    catalog_files = sorted(
        p for p in catalogs_dir.glob("*.json")
        if p.name != "manifest.json"
    )
    if not catalog_files:
        raise ValueError(f"no vertical catalogs found in {catalogs_dir}")

    errors = []
    summary_catalogs = []
    seen_job_ids = set()
    total_capabilities = 0
    total_packages = 0
    linked_capabilities = 0
    licence_violations = 0
    forbidden_term_hits = 0

    for path in catalog_files:
        raw_text = path.read_text(encoding="utf-8")
        wl_hits = _scan_white_label(raw_text, path.name, deny)
        forbidden_term_hits += len(wl_hits)
        errors.extend(wl_hits)

        doc = json.loads(raw_text)
        if doc.get("schema") != "siso.vertical-atlas/1":
            errors.append(f"{path.name}: expected schema 'siso.vertical-atlas/1'")
        cat_id = doc.get("id")
        if not isinstance(cat_id, str) or not cat_id.strip():
            errors.append(f"{path.name}: missing non-empty id")
        cat_licence = doc.get("licence")
        if cat_licence not in allowed_set:
            licence_violations += 1
            errors.append(f"{path.name}: disallowed catalog licence {cat_licence!r}")

        slugs = doc.get("industry_slugs")
        if not isinstance(slugs, list) or not slugs or not all(isinstance(s, str) and s.strip() for s in slugs):
            errors.append(f"{path.name}: industry_slugs must be a non-empty list of strings")
            slugs = []

        caps = doc.get("capabilities")
        if not isinstance(caps, list) or not caps:
            errors.append(f"{path.name}: capabilities must be a non-empty list")
            caps = []

        cat_domains = []
        cat_job_ids = []
        for idx, cap in enumerate(caps):
            total_capabilities += 1
            prefix = f"{path.name}[{idx}]"
            job_id = cap.get("job_id")
            if not isinstance(job_id, str) or not job_id.strip():
                errors.append(f"{prefix}: missing job_id")
                continue
            if job_id in seen_job_ids:
                errors.append(f"{prefix}: duplicate job_id {job_id!r}")
            seen_job_ids.add(job_id)
            cat_job_ids.append(job_id)

            domain = cap.get("domain")
            if not isinstance(domain, str) or not domain.strip():
                errors.append(f"{prefix} ({job_id}): missing domain")
            else:
                cat_domains.append(domain)

            cap_licence = cap.get("licence")
            if cap_licence not in allowed_set:
                licence_violations += 1
                errors.append(f"{prefix} ({job_id}): disallowed capability licence {cap_licence!r}")

            pkgs = cap.get("recommended_packages")
            if not isinstance(pkgs, list) or not pkgs:
                errors.append(f"{prefix} ({job_id}): recommended_packages must be a non-empty list")
                pkgs = []
            for p_idx, pkg in enumerate(pkgs):
                total_packages += 1
                pkg_lic = pkg.get("licence") if isinstance(pkg, dict) else None
                if pkg_lic not in allowed_set:
                    licence_violations += 1
                    pkg_name = pkg.get("repo", f"pkg[{p_idx}]") if isinstance(pkg, dict) else f"pkg[{p_idx}]"
                    errors.append(f"{prefix} ({job_id}): disallowed package licence {pkg_lic!r} on {pkg_name}")

            evidence = cap.get("evidence_paths")
            if not isinstance(evidence, list) or not evidence:
                errors.append(f"{prefix} ({job_id}): evidence_paths must be a non-empty list")
            else:
                for rel_ev in evidence:
                    if not isinstance(rel_ev, str) or not (repo_root / rel_ev).exists():
                        errors.append(f"{prefix} ({job_id}): missing evidence_path {rel_ev!r}")

            graph_job = jobs_by_id.get(job_id)
            if graph_job is None:
                errors.append(f"{prefix} ({job_id}): job_id not found in parts-graph.json")
            else:
                linked_capabilities += 1
                if graph_job.get("licence") not in allowed_set:
                    licence_violations += 1
                    errors.append(f"{prefix} ({job_id}): linked parts-graph job has disallowed licence")
                if domain and graph_job.get("domain") != domain:
                    errors.append(
                        f"{prefix} ({job_id}): domain mismatch ({domain!r} vs parts-graph {graph_job.get('domain')!r})"
                    )

        summary_catalogs.append({
            "id": cat_id,
            "file": path.name,
            "title": doc.get("title", ""),
            "industry_slugs": sorted(set(slugs)),
            "licence": cat_licence,
            "capabilities": len(caps),
            "domains": sorted(set(cat_domains)),
            "job_ids": sorted(cat_job_ids),
        })

    return {
        "schema": "siso.vertical-atlas-check/1",
        "ok": len(errors) == 0,
        "allowed_spdx": allowed,
        "catalogs_count": len(summary_catalogs),
        "capabilities_total": total_capabilities,
        "capabilities_linked": linked_capabilities,
        "packages_verified": total_packages,
        "licence_violations": licence_violations,
        "forbidden_term_hits": forbidden_term_hits,
        "gpl_agpl_entries": licence_violations,
        "catalogs": summary_catalogs,
        "errors": errors,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", nargs="?", type=Path, help="Five-table JSONL atlas directory to compile")
    parser.add_argument("--out", type=Path, default=Path("."), help="Output directory for compiled JSONL atlas")
    parser.add_argument("--check", action="store_true", help="Validate white-label vertical catalogs against parts-graph.json")
    parser.add_argument("--json", action="store_true", help="Emit deterministic JSON summary (with --check)")
    parser.add_argument("--catalogs-dir", type=Path, default=DEFAULT_VERTICAL_DIR, help="Directory of vertical-atlas JSON catalogs")
    parser.add_argument("--parts-graph", type=Path, default=DEFAULT_PARTS_GRAPH, help="Path to catalogs/parts-graph.json")
    parser.add_argument("--allowlist", type=Path, default=POLICY, help="Path to schemas/licence-allowlist.json")
    parser.add_argument("--repo-root", type=Path, default=ROOT, help="Repository root for resolving evidence_paths")
    parser.add_argument("--deny-word", action="append", default=[], help="Additional forbidden brand/client word to reject")
    args = parser.parse_args(argv)

    if args.check:
        try:
            report = validate_vertical_catalogs(
                catalogs_dir=args.catalogs_dir,
                parts_graph_path=args.parts_graph,
                allowlist_path=args.allowlist,
                repo_root=args.repo_root,
                deny_words=args.deny_word,
            )
        except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
            report = {
                "schema": "siso.vertical-atlas-check/1",
                "ok": False,
                "errors": [str(exc)],
            }
        if args.json:
            print(json.dumps(report, sort_keys=True, ensure_ascii=False, indent=2))
        else:
            if report["ok"]:
                print(
                    f"ok   vertical-atlas ({report['catalogs_count']} catalogs, "
                    f"{report['capabilities_linked']}/{report['capabilities_total']} capabilities linked, "
                    f"{report['packages_verified']} packages verified, 0 licence violations)"
                )
            else:
                for err in report["errors"]:
                    print(f"FAIL {err}", file=sys.stderr)
        return 0 if report["ok"] else 1

    if args.directory is None:
        parser.error("provide either <directory> or --check")

    try:
        catalog = compile_atlas(args.directory)
        args.out.mkdir(parents=True, exist_ok=True)
        for name, data in (("catalog", catalog), ("metrics", catalog["metrics"])):
            text = json.dumps(data, sort_keys=True, ensure_ascii=False, indent=2, allow_nan=False)
            (args.out / f"{name}.json").write_text(text + "\n", encoding="utf-8")
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    return 0


if __name__ == "__main__":
    sys.exit(main())
