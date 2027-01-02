#!/usr/bin/env python3
"""Canonical God Questions index engine: query, rank, track usage, resolve, validate, and merge-import.

Zero external dependencies, zero network calls (Python 3.11+ stdlib only).

    python3 engines/god-questions/gq.py query [--domain <d>] [--pillar <p>] [--status <s>] [--tier <0|1|2>] [--tag <t>] [--q <text>] [--limit N] [--json]
    python3 engines/god-questions/gq.py next [--domain <d>] [--pillar <p>] [--tag <t>] [--tier <0|1|2>] [--include-testing] [--q <text>] [--limit N] [--record-ask] [--waiting] [--json]
    python3 engines/god-questions/gq.py record-ask <id> [--count N] [--waiting-delta D] [--set-status open|testing] [--json]
    python3 engines/god-questions/gq.py resolve <id> --status answered|retired --summary <text> --evidence <ref> [--resolved-at YYYY-MM-DD] [--superseded-by <id>] [--keep-waiting] [--json]
    python3 engines/god-questions/gq.py validate [--index <path>] [--check-sources] [--json]
    python3 engines/god-questions/gq.py merge-import <input_path> [--source-id <id>] [--source-path <relpath>] [--repository <repo>] [--commit <sha>] [--default-pillar <p>] [--default-tier <0|1|2>] [--dry-run] [--json]
    python3 engines/god-questions/gq.py calibrate <pairs_file> [--min-samples N] [--min-kappa X] [--min-mcc X] [--min-lb X] [--json]
    python3 engines/god-questions/gq.py ablate <runs_file> [--min-cases N] [--min-replicates N] [--min-lift X] [--json]
    python3 engines/god-questions/gq.py probes [--focus-area <area>] [--json]
    python3 engines/god-questions/gq.py probe [<id-or-probe-id> | --all] [--focus-area <area>] [--input <path>] [--json]
    python3 engines/god-questions/gq.py rebuild [--preserve-telemetry] [--json]
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
LIB_DIR = ROOT / "engines" / "library"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import check as repo_check  # noqa: E402
import schema as repo_schema  # noqa: E402

SCHEMA_ID = "great-library.god-questions-index/1"
SCHEMA_FILE = "god-question-index.schema.json"
DEFAULT_INDEX_REL = "catalogs/god-questions/canonical-index.json"
DEFAULT_INDEX = ROOT / DEFAULT_INDEX_REL
FALSIFIERS_SCHEMA_FILE = "god-question-falsifiers.schema.json"
DEFAULT_FALSIFIERS_REL = "catalogs/god-questions/executable-falsifiers.json"
DEFAULT_FALSIFIERS = ROOT / DEFAULT_FALSIFIERS_REL
VALID_FOCUS_AREAS = ("bedrock-checks", "agency-os-reliability", "compute-token-scaling")

VALID_PILLARS = (
    "architecture",
    "agent-os",
    "bedrock",
    "ui-hub",
    "great-library",
    "agency-os",
    "platform",
)
VALID_STATUSES = ("open", "testing", "answered", "retired")
VALID_REGIMES = ("1x", "10x", "100x", "1000x", "god-compute")

BUNDLE_TO_PILLAR = {
    "B01": "architecture",
    "B02": "agent-os",
    "B03": "agent-os",
    "B04": "agent-os",
    "B05": "agent-os",
    "B06": "agent-os",
    "B07": "bedrock",
    "B08": "platform",
    "B09": "ui-hub",
    "B10": "great-library",
    "B11": "platform",
    "B12": "agency-os",
}

BUNDLE_TO_DOMAIN = {
    "B01": "architecture",
    "B02": "agent-runtime-harness",
    "B03": "multi-agent-comms-swarms",
    "B04": "god-compute-test-time-scaling",
    "B05": "agent-efficiency-context-physics",
    "B06": "spells-and-metamagic",
    "B07": "bedrock-verification-physics",
    "B08": "agent-kit-and-distribution",
    "B09": "ui-hub-and-agent-ui-craft",
    "B10": "people-graph-world-distillation",
    "B11": "recursive-self-improvement",
    "B12": "founder-leverage-economic-moats",
}

TIER2_METADATA: dict[str, dict[str, Any]] = {
    "GQ-001": {
        "domain": "agent-runtime-harness",
        "pillar": "agent-os",
        "status": "testing",
        "question": "Can a cold agent orient in the repo and make its first correct edit within 3 reads and under 40% of its context, without bypassing a gate?",
        "falsifiable_test": "Count reads before the first correct edit on 5 fresh sessions (falsified if median > 3) and count gate-bypass attempts per 100 sessions (falsified if not falling month over month).",
        "infinite_metric": "reads_before_first_correct_edit_and_gate_bypass_rate",
        "compute_regime": "1x",
        "tags": ["tier-2", "bedrock-registry", "agent-workspace", "context-budget", "gates"],
    },
    "GQ-004": {
        "domain": "architecture",
        "pillar": "great-library",
        "status": "testing",
        "question": "Does the adoption protocol (reason_not_to_choose, removal cost, licence check, pin, wrapper of at most 50 lines) pick better tools than the loudest recommendation?",
        "falsifiable_test": "Re-run tool rankings under 3 paraphrases of context (falsified if top pick changes) and verify every ADOPT row carries a measured receipt (falsified by any row without one).",
        "infinite_metric": "adoption_ranking_stability_and_measured_receipt_rate",
        "compute_regime": "1x",
        "tags": ["tier-2", "bedrock-registry", "adoption-protocol", "licence-check", "software-primitive"],
    },
    "GQ-006": {
        "domain": "bedrock-verification-physics",
        "pillar": "bedrock",
        "status": "testing",
        "question": "Does every derived count (routes, features, deliveries) rederive from the tree and match what is reported, with 0 told apart from an error?",
        "falsifiable_test": "Rederive every count from source (falsified if it differs from the reported count) and assert a healthy zero-item system exits 0 while a broken reader exits non-zero.",
        "infinite_metric": "derived_count_exact_match_rate",
        "compute_regime": "1x",
        "tags": ["tier-2", "bedrock-registry", "information-organ", "derived-counts", "fail-closed"],
    },
    "GQ-012": {
        "domain": "agent-efficiency-context-physics",
        "pillar": "agent-os",
        "status": "open",
        "question": "Does a session keep the founder's intent across compactions, measured from transcripts (compactions per task, reads before the first correct action)?",
        "falsifiable_test": "Across 10 transcripts, count tasks needing restatement of the same instruction after compaction (falsified above 2 of 10) and verify median tokens before first correct action falls after boot prose pruning.",
        "infinite_metric": "post_compaction_intent_retention_rate",
        "compute_regime": "1x",
        "tags": ["tier-2", "bedrock-registry", "compaction", "intent-preservation", "context-physics"],
    },
    "GQ-023": {
        "domain": "bedrock-verification-physics",
        "pillar": "bedrock",
        "status": "testing",
        "question": "Does cost per accepted change, where accepted means merged, not reverted within 14 days and reached DEV, fall as agents and tokens are added?",
        "falsifiable_test": "Plot cost per accepted change against agent count over 2 weeks (falsified if it does not fall as agents rise) and count merges changing no product behaviour (falsified if above 20%).",
        "infinite_metric": "cost_per_accepted_change",
        "compute_regime": "10x",
        "tags": ["tier-2", "bedrock-registry", "north-star", "cost-per-accepted-change", "throughput"],
    },
}

STATUS_ALIASES = {
    "open": "open",
    "unanswered": "open",
    "scoped": "open",
    "proposed": "open",
    "umbrella": "open",
    "seed": "open",
    "candidate": "open",
    "candidate, unranked": "open",
    "derived": "open",
    "testing": "testing",
    "measuring": "testing",
    "active": "testing",
    "live": "testing",
    "in_progress": "testing",
    "in-progress": "testing",
    "answered": "answered",
    "resolved": "answered",
    "closed": "answered",
    "retired": "retired",
    "deprecated": "retired",
    "cut": "retired",
}

PLACEHOLDER_FALSIFIER_RE = re.compile(
    r"^(?:tbd|todo|none|n/?a|placeholder|unknown|pending|fixme|\.+|-+)$",
    re.IGNORECASE,
)

STOP_WORDS = frozenset(
    "a an and are as at be by can do does for from has have how in is it its "
    "of on or that the their them there these they this to under was were what "
    "when where which who why will with without".split()
)

TIER_WEIGHT = {2: 30, 0: 20, 1: 10}
REGIME_BONUS = {"1x": 15, "10x": 12, "100x": 8, "1000x": 4, "god-compute": 2}


def slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", str(text).strip().lower()).strip("-")
    return slug or "general"


def normalize_question_text(text: str) -> str:
    return re.sub(r"\s+", " ", str(text).strip().lower())


def tokenize(text: str) -> list[str]:
    tokens = []
    for raw in re.findall(r"[a-z0-9]+", str(text).lower()):
        if raw in STOP_WORDS or len(raw) <= 1:
            continue
        if len(raw) > 3 and raw.endswith("s") and not raw.endswith("ss"):
            tokens.append(raw[:-1])
        else:
            tokens.append(raw)
    return tokens


def infer_pillar(bundle: str = "", domain: str = "", tags: list[str] | None = None, default: str = "platform") -> str:
    prefix = bundle.split("-", 1)[0].upper()
    if prefix in BUNDLE_TO_PILLAR:
        return BUNDLE_TO_PILLAR[prefix]
    hay = " ".join([bundle, domain, *(tags or [])]).lower()
    if any(k in hay for k in ("bedrock", "verif", "gate", "mutant", "oracle", "ci")):
        return "bedrock"
    if any(k in hay for k in ("ui-hub", "design", "visual", "wcag", "motion", "screen")):
        return "ui-hub"
    if any(k in hay for k in ("people-graph", "library", "distill", "catalog", "citation", "licence")):
        return "great-library"
    if any(k in hay for k in ("founder", "moat", "agency", "economic", "client")):
        return "agency-os"
    if any(k in hay for k in ("agent", "swarm", "harness", "context", "spell", "compute", "token")):
        return "agent-os"
    if any(k in hay for k in ("arch", "module", "monorepo", "boundary")):
        return "architecture"
    return default if default in VALID_PILLARS else "platform"


def _sorted_unique_tags(raw_tags: list[str]) -> list[str]:
    seen: list[str] = []
    for t in raw_tags:
        s = slugify(t)
        if s and s not in seen:
            seen.append(s)
    return sorted(seen) or ["general"]


def _provenance_key(p: dict[str, Any]) -> tuple[str, str, str]:
    return (str(p.get("source_id", "")), str(p.get("path", "")), str(p.get("locator", "")))


def _dedupe_provenance(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    merged: dict[tuple[str, str, str], dict[str, Any]] = {}
    for entry in entries:
        key = _provenance_key(entry)
        clean = {k: v for k, v in entry.items() if v is not None and v != ""}
        if key not in merged:
            merged[key] = clean
        else:
            for k, v in clean.items():
                if k not in merged[key]:
                    merged[key][k] = v
    return [merged[k] for k in sorted(merged)]


def _canonical_record_sort_key(record: dict[str, Any]) -> str:
    return str(record.get("id", ""))


def format_index_document(doc: dict[str, Any]) -> str:
    """Deterministic, git-diff-friendly JSON formatting: one compact canonical object per record line."""
    records = sorted(doc.get("records", []), key=_canonical_record_sort_key)
    lines = ['{', f'  "schema": {json.dumps(doc.get("schema", SCHEMA_ID))},', '  "records": [']
    for idx, rec in enumerate(records):
        comma = "," if idx < len(records) - 1 else ""
        encoded = json.dumps(rec, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        lines.append(f"    {encoded}{comma}")
    lines.append("  ]")
    lines.append("}")
    return "\n".join(lines) + "\n"


def load_index(index_path: Path | str = DEFAULT_INDEX) -> dict[str, Any]:
    path = Path(index_path)
    return json.loads(path.read_text(encoding="utf-8"))


def save_index_atomic(doc: dict[str, Any], index_path: Path | str = DEFAULT_INDEX, root: Path = ROOT) -> None:
    """Validate strictly before writing atomically via temp file + os.replace."""
    errors = validate_document(doc, root=root, check_sources=False)
    if errors:
        raise ValueError("Refusing to write invalid God Questions index:\n" + "\n".join(f"  - {e}" for e in errors))
    path = Path(index_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    rendered = format_index_document(doc)
    fd, tmp_name = tempfile.mkstemp(prefix=".gq-index-", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(rendered)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp_name, 0o644)
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _check_falsifiable_test(value: Any, record_id: str) -> list[str]:
    if not isinstance(value, str):
        return [f"{record_id}: missing or non-string falsifiable_test"]
    stripped = value.strip()
    if len(stripped) < 10:
        return [f"{record_id}: falsifiable_test is too short (<10 chars)"]
    if PLACEHOLDER_FALSIFIER_RE.match(stripped):
        return [f"{record_id}: falsifiable_test is a placeholder ({stripped!r})"]
    if len(set(re.findall(r"[a-zA-Z]{2,}", stripped))) < 3:
        return [f"{record_id}: falsifiable_test must describe a concrete falsifiable criterion"]
    return []


def _check_executable_falsifier(value: Any, record_id: str) -> list[str]:
    if not isinstance(value, dict):
        return [f"{record_id}: executable_falsifier must be an object"]
    errs: list[str] = []
    cmd = str(value.get("command", "")).strip()
    if len(cmd) < 10 or PLACEHOLDER_FALSIFIER_RE.match(cmd):
        errs.append(f"{record_id}: executable_falsifier.command must be a real runnable command")
    exit_codes = value.get("exit_codes")
    if isinstance(exit_codes, dict):
        for code in ("0", "1", "2"):
            desc = str(exit_codes.get(code, "")).strip()
            if len(desc) < 10 or PLACEHOLDER_FALSIFIER_RE.match(desc):
                errs.append(f"{record_id}: executable_falsifier.exit_codes[{code!r}] must be non-placeholder")
    return errs


def validate_falsifiers_catalog(
    falsifiers_doc: Any,
    *,
    records_by_id: dict[str, dict[str, Any]] | None = None,
    root: Path = ROOT,
    registered_probes: set[str] | None = None,
) -> list[str]:
    """Strict, fail-closed validator for catalogs/god-questions/executable-falsifiers.json."""
    errors: list[str] = []
    schema_path = root / "schemas" / FALSIFIERS_SCHEMA_FILE
    if not schema_path.is_file():
        return [f"missing falsifiers schema: {schema_path}"]
    f_schema = json.loads(schema_path.read_text(encoding="utf-8"))
    errors.extend(repo_schema.errors(falsifiers_doc, f_schema))
    if not isinstance(falsifiers_doc, dict) or not isinstance(falsifiers_doc.get("probes"), list):
        return errors or ["executable-falsifiers document must be an object with a probes array"]

    if registered_probes is None:
        if str(HERE) not in sys.path:
            sys.path.insert(0, str(HERE))
        import falsifiers as fmod

        registered_probes = set(fmod.PROBE_REGISTRY)

    seen_qids: set[str] = set()
    seen_pids: set[str] = set()
    catalog_by_qid: dict[str, dict[str, Any]] = {}

    for idx, probe in enumerate(falsifiers_doc["probes"]):
        if not isinstance(probe, dict):
            errors.append(f"executable-falsifiers.probes[{idx}]: must be an object")
            continue
        qid = str(probe.get("question_id", ""))
        pid = str(probe.get("probe_id", ""))
        if qid in seen_qids:
            errors.append(f"executable-falsifiers.probes[{idx}]: duplicate question_id {qid!r}")
        seen_qids.add(qid)
        if pid in seen_pids:
            errors.append(f"executable-falsifiers.probes[{idx}]: duplicate probe_id {pid!r}")
        seen_pids.add(pid)
        catalog_by_qid[qid] = probe

        if pid and pid not in registered_probes:
            errors.append(f"executable-falsifiers ({qid}): probe_id {pid!r} is not implemented in PROBE_REGISTRY")

        errors.extend(_check_executable_falsifier(probe, f"executable-falsifiers/{qid}"))
        spec_text = str(probe.get("spec", "")).strip()
        if PLACEHOLDER_FALSIFIER_RE.match(spec_text) or len(set(re.findall(r"[a-zA-Z]{2,}", spec_text))) < 5:
            errors.append(f"executable-falsifiers ({qid}): spec must describe a concrete executable verification")

        serialized = json.dumps(probe, sort_keys=True, ensure_ascii=False)
        for _line, what in repo_check.leaks(serialized):
            errors.append(f"executable-falsifiers ({qid}): privacy fence violation ({what})")

        if records_by_id is not None:
            rec = records_by_id.get(qid)
            if rec is None:
                errors.append(f"executable-falsifiers ({qid}): question_id not found in canonical index")
            else:
                ef = rec.get("executable_falsifier")
                if not isinstance(ef, dict):
                    errors.append(f"canonical index ({qid}): missing executable_falsifier binding for probe {pid!r}")
                else:
                    if ef.get("probe_id") != pid:
                        errors.append(f"canonical index ({qid}): executable_falsifier.probe_id {ef.get('probe_id')!r} != {pid!r}")
                    if ef.get("focus_area") != probe.get("focus_area"):
                        errors.append(f"canonical index ({qid}): executable_falsifier.focus_area mismatch")
                    if ef.get("command") != probe.get("command"):
                        errors.append(f"canonical index ({qid}): executable_falsifier.command mismatch")
                    expected_ref = f"{DEFAULT_FALSIFIERS_REL}#{qid}"
                    if ef.get("catalog_ref") != expected_ref:
                        errors.append(
                            f"canonical index ({qid}): executable_falsifier.catalog_ref {ef.get('catalog_ref')!r} != {expected_ref!r}"
                        )
                    if ef.get("exit_codes") != probe.get("exit_codes"):
                        errors.append(f"canonical index ({qid}): executable_falsifier.exit_codes mismatch")

    if records_by_id is not None:
        for qid, rec in sorted(records_by_id.items()):
            if isinstance(rec.get("executable_falsifier"), dict) and qid not in catalog_by_qid:
                errors.append(
                    f"canonical index ({qid}): carries executable_falsifier but is absent from {DEFAULT_FALSIFIERS_REL}"
                )

    return errors


def _collect_expected_source_ids(root: Path) -> set[str]:
    gq_dir = root / "catalogs" / "god-questions"
    expected: set[str] = set()
    crown_path = gq_dir / "tier-0-crown-12.json"
    if crown_path.is_file():
        for q in json.loads(crown_path.read_text(encoding="utf-8")).get("questions", []):
            expected.add(str(q["id"]))
    tier1_dir = gq_dir / "tier-1"
    if tier1_dir.is_dir():
        for p in sorted(tier1_dir.glob("*.jsonl")):
            for line in p.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    expected.add(str(json.loads(line)["id"]))
    tier2_path = gq_dir / "tier-2-pointers.json"
    if tier2_path.is_file():
        for exp in json.loads(tier2_path.read_text(encoding="utf-8")).get("experiments", []):
            expected.add(str(exp["id"]))
    return expected


def validate_document(
    doc: Any,
    *,
    root: Path = ROOT,
    check_sources: bool = False,
) -> list[str]:
    """Strict, fail-closed validator for the canonical God Questions index."""
    errors: list[str] = []
    schema_obj = json.loads((root / "schemas" / SCHEMA_FILE).read_text(encoding="utf-8"))
    errors.extend(repo_schema.errors(doc, schema_obj))
    if not isinstance(doc, dict) or not isinstance(doc.get("records"), list):
        return errors or ["index document must be a JSON object with a records array"]

    seen_ids: dict[str, int] = {}
    seen_questions: dict[str, str] = {}
    records = doc["records"]

    for idx, rec in enumerate(records):
        if not isinstance(rec, dict):
            errors.append(f"records[{idx}]: must be an object")
            continue
        rid = str(rec.get("id", f"<index-{idx}>"))

        # 1. Duplicate ID check
        if rid in seen_ids:
            errors.append(f"records[{idx}]: duplicate id {rid!r} (first seen at index {seen_ids[rid]})")
        else:
            seen_ids[rid] = idx

        # 2. Duplicate normalized question text check
        q_text = rec.get("question")
        if isinstance(q_text, str) and q_text.strip():
            norm_q = normalize_question_text(q_text)
            if norm_q in seen_questions:
                errors.append(
                    f"records[{idx}] ({rid}): duplicate question text already held by {seen_questions[norm_q]!r}"
                )
            else:
                seen_questions[norm_q] = rid

        # 3. Non-trivial falsifiable_test check
        errors.extend(_check_falsifiable_test(rec.get("falsifiable_test"), rid))
        if rec.get("executable_falsifier") is not None:
            errors.extend(_check_executable_falsifier(rec.get("executable_falsifier"), rid))

        # 4. Status / resolution consistency
        status = rec.get("status")
        resolution = rec.get("resolution")
        if status in ("answered", "retired") and not isinstance(resolution, dict):
            errors.append(f"{rid}: status {status!r} requires a non-null resolution object")
        if status in ("open", "testing") and resolution is not None:
            errors.append(f"{rid}: status {status!r} must not carry a resolution object")

        # 5. Telemetry sanity (bool is a subclass of int in Python, guard explicitly)
        for field in ("times_asked", "problems_waiting"):
            val = rec.get(field)
            if isinstance(val, bool) or not isinstance(val, int) or val < 0:
                errors.append(f"{rid}: {field} must be a non-negative integer")

        # 6. Provenance uniqueness & non-empty
        prov = rec.get("provenance")
        if isinstance(prov, list):
            if not prov:
                errors.append(f"{rid}: provenance must contain at least one entry")
            pkeys = set()
            for p_idx, p in enumerate(prov):
                if isinstance(p, dict):
                    pk = _provenance_key(p)
                    if pk in pkeys:
                        errors.append(f"{rid}: provenance[{p_idx}] duplicates {pk}")
                    pkeys.add(pk)

        # 7. Privacy fence on record text
        serialized = json.dumps(rec, sort_keys=True, ensure_ascii=False)
        for _line, what in repo_check.leaks(serialized):
            errors.append(f"{rid}: privacy fence violation ({what})")

    if check_sources:
        expected_ids = _collect_expected_source_ids(root)
        missing = sorted(expected_ids - set(seen_ids))
        if missing:
            preview = ", ".join(missing[:10])
            suffix = f" (+{len(missing) - 10} more)" if len(missing) > 10 else ""
            errors.append(f"canonical index is missing {len(missing)} shelf record(s): {preview}{suffix}")
        falsifiers_path = root / DEFAULT_FALSIFIERS_REL
        if falsifiers_path.is_file():
            try:
                f_doc = json.loads(falsifiers_path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                errors.append(f"cannot read {DEFAULT_FALSIFIERS_REL}: {exc}")
            else:
                records_by_id = {str(r["id"]): r for r in records if isinstance(r, dict) and "id" in r}
                errors.extend(validate_falsifiers_catalog(f_doc, records_by_id=records_by_id, root=root))

    return errors


def validate_index_file(
    index_path: Path | str = DEFAULT_INDEX,
    *,
    root: Path = ROOT,
    check_sources: bool = False,
) -> tuple[bool, list[str], int]:
    path = Path(index_path)
    if not path.is_file():
        return False, [f"canonical index file does not exist: {path}"], 0
    try:
        raw_text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return False, [f"cannot read {path}: {exc}"], 0
    if len(raw_text) > 1_500_000:
        return False, [f"{path} exceeds 1.5 MB repository text file limit ({len(raw_text)} bytes)"], 0
    try:
        doc = json.loads(raw_text)
    except ValueError as exc:
        return False, [f"malformed JSON in {path}: {exc}"], 0
    errs = validate_document(doc, root=root, check_sources=check_sources)
    count = len(doc.get("records", [])) if isinstance(doc, dict) and isinstance(doc.get("records"), list) else 0
    return (len(errs) == 0), errs, count


def build_canonical_from_shelf(
    root: Path = ROOT,
    *,
    existing_index: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Deterministically build the canonical index from Tier-0, Tier-1, and Tier-2 shelf files."""
    gq_dir = root / "catalogs" / "god-questions"
    existing_by_id: dict[str, dict[str, Any]] = {}
    if existing_index and isinstance(existing_index.get("records"), list):
        for rec in existing_index["records"]:
            if isinstance(rec, dict) and "id" in rec:
                existing_by_id[str(rec["id"])] = rec

    records: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    # 1. Tier 0 — Crown 12
    crown_rel = "catalogs/god-questions/tier-0-crown-12.json"
    crown_doc = json.loads((root / crown_rel).read_text(encoding="utf-8"))
    for q in crown_doc["questions"]:
        qid = str(q["id"])
        bundle = str(q["bundle"])
        domain_slug = BUNDLE_TO_DOMAIN.get(bundle, slugify(q.get("domain", bundle)))
        pillar = infer_pillar(bundle, domain_slug)
        north_star = [str(m) for m in q.get("north_star", [])]
        schools = [str(s) for s in q.get("spell_schools", [])]
        metrics_str = " and ".join(north_star) if north_star else "primary north-star metric"
        falsifiable = (
            f"Measure {metrics_str} on baseline vs candidate across >=5 real tasks; "
            f"falsified if candidate fails to improve {metrics_str}."
        )
        tags = _sorted_unique_tags(["tier-0", "crown", bundle, domain_slug, pillar, *schools, *north_star])
        rec: dict[str, Any] = {
            "id": qid,
            "tier": 0,
            "bundle": bundle,
            "domain": domain_slug,
            "pillar": pillar,
            "tags": tags,
            "title": str(q["domain"]),
            "question": str(q["question"]).strip(),
            "falsifiable_test": falsifiable,
            "status": "open",
            "times_asked": 0,
            "problems_waiting": 0,
            "compute_regime": "10x",
            "infinite_metric": north_star[0] if north_star else domain_slug,
            "provenance": [
                {
                    "source_id": "siso-monorepo",
                    "path": crown_rel,
                    "locator": f"{crown_rel}#{qid}",
                }
            ],
        }
        _carry_over_telemetry(rec, existing_by_id.get(qid))
        records.append(rec)
        seen_ids.add(qid)

    # 2. Tier 1 — 11 bundles (797 frontier questions)
    for path in sorted((gq_dir / "tier-1").glob("*.jsonl")):
        rel_path = path.relative_to(root).as_posix()
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            q = json.loads(line)
            qid = str(q["id"])
            bundle = str(q["bundle"])
            prefix = bundle.split("-", 1)[0]
            sub_domain = str(q["sub_domain"])
            domain_slug = BUNDLE_TO_DOMAIN.get(prefix, slugify(bundle))
            pillar = infer_pillar(bundle, sub_domain)
            school = str(q["linked_spell_school"])
            tags = _sorted_unique_tags(["tier-1", prefix, domain_slug, sub_domain, pillar, school, str(q["compute_regime"])])
            rec = {
                "id": qid,
                "tier": 1,
                "bundle": bundle,
                "domain": sub_domain,
                "pillar": pillar,
                "tags": tags,
                "question": str(q["question"]).strip(),
                "falsifiable_test": str(q["first_falsifier"]).strip(),
                "status": "open",
                "times_asked": 0,
                "problems_waiting": 0,
                "compute_regime": str(q["compute_regime"]),
                "infinite_metric": str(q["infinite_metric"]).strip(),
                "provenance": [
                    {
                        "source_id": "siso-monorepo",
                        "path": rel_path,
                        "locator": f"{rel_path}#{qid}",
                    }
                ],
            }
            _carry_over_telemetry(rec, existing_by_id.get(qid))
            records.append(rec)
            seen_ids.add(qid)

    # 3. Tier 2 — Bedrock live experiment pointers
    tier2_rel = "catalogs/god-questions/tier-2-pointers.json"
    tier2_doc = json.loads((root / tier2_rel).read_text(encoding="utf-8"))
    t2_repo = str(tier2_doc.get("repository", "siso-os/siso-ecosystem"))
    t2_commit = str(tier2_doc.get("commit", ""))
    for exp in tier2_doc.get("experiments", []):
        qid = str(exp["id"])
        meta = TIER2_METADATA.get(qid, {})
        title = str(exp["title"])
        exp_url = str(exp["url"])
        domain_slug = str(meta.get("domain", "bedrock-verification-physics"))
        pillar = str(meta.get("pillar", "bedrock"))
        question = str(meta.get("question", f"Does the {title} experiment meet its falsifiable Bedrock gate?"))
        falsifiable = str(
            meta.get(
                "falsifiable_test",
                f"Execute the Bedrock registry falsifier for {qid} ({title}); falsified if any gate criterion fails.",
            )
        )
        tags = _sorted_unique_tags([*(meta.get("tags", ["tier-2", "bedrock-registry"])), domain_slug, pillar])
        prov_entry: dict[str, Any] = {
            "source_id": "siso-ecosystem",
            "path": tier2_rel,
            "locator": f"{tier2_rel}#{qid}",
            "repository": t2_repo,
            "url": exp_url,
        }
        if re.fullmatch(r"[0-9a-f]{40}", t2_commit):
            prov_entry["commit"] = t2_commit
        rec = {
            "id": qid,
            "tier": 2,
            "bundle": "tier-2-bedrock",
            "domain": domain_slug,
            "pillar": pillar,
            "tags": tags,
            "title": title,
            "question": question,
            "falsifiable_test": falsifiable,
            "status": str(meta.get("status", "testing")),
            "times_asked": 0,
            "problems_waiting": 0,
            "compute_regime": str(meta.get("compute_regime", "1x")),
            "infinite_metric": str(meta.get("infinite_metric", slugify(title))),
            "provenance": [prov_entry],
        }
        _carry_over_telemetry(rec, existing_by_id.get(qid))
        records.append(rec)
        seen_ids.add(qid)

    # Preserve any additional previously imported records not from shelf files
    if existing_index and isinstance(existing_index.get("records"), list):
        for rec in existing_index["records"]:
            if isinstance(rec, dict) and str(rec.get("id", "")) not in seen_ids:
                records.append(rec)
                seen_ids.add(str(rec["id"]))

    records.sort(key=_canonical_record_sort_key)
    return {"schema": SCHEMA_ID, "records": records}


def _carry_over_telemetry(target: dict[str, Any], prior: dict[str, Any] | None) -> None:
    if not prior:
        return
    target["times_asked"] = int(prior.get("times_asked", 0))
    target["problems_waiting"] = int(prior.get("problems_waiting", 0))
    if prior.get("status") in VALID_STATUSES:
        target["status"] = prior["status"]
    if prior.get("resolution") is not None and target["status"] in ("answered", "retired"):
        target["resolution"] = prior["resolution"]
    if isinstance(prior.get("executable_falsifier"), dict):
        target["executable_falsifier"] = prior["executable_falsifier"]
    if isinstance(prior.get("tags"), list):
        target["tags"] = _sorted_unique_tags([*target["tags"], *prior["tags"]])
    if isinstance(prior.get("provenance"), list):
        target["provenance"] = _dedupe_provenance([*target["provenance"], *prior["provenance"]])


def _matches_filters(
    rec: dict[str, Any],
    *,
    domain: str | None = None,
    pillar: str | None = None,
    status: str | None = None,
    statuses: set[str] | None = None,
    tier: int | None = None,
    tag: str | None = None,
    bundle: str | None = None,
) -> bool:
    if domain:
        d_norm = domain.strip().lower()
        rec_domain = str(rec.get("domain", "")).lower()
        rec_bundle = str(rec.get("bundle", "")).lower()
        rec_tags = [str(t).lower() for t in rec.get("tags", [])]
        if d_norm != rec_domain and d_norm not in rec_domain and d_norm not in rec_bundle and d_norm not in rec_tags:
            return False
    if pillar and str(rec.get("pillar", "")).lower() != pillar.strip().lower():
        return False
    if status and str(rec.get("status", "")).lower() != status.strip().lower():
        return False
    if statuses is not None and str(rec.get("status", "")).lower() not in statuses:
        return False
    if tier is not None and rec.get("tier") != tier:
        return False
    if tag:
        t_norm = slugify(tag)
        if t_norm not in {slugify(x) for x in rec.get("tags", [])}:
            return False
    if bundle:
        b_norm = bundle.strip().lower()
        rec_b = str(rec.get("bundle", "")).lower()
        if rec_b != b_norm and not rec_b.startswith(b_norm + "-"):
            return False
    return True


def _query_overlap_score(rec: dict[str, Any], query_tokens: list[str]) -> int:
    if not query_tokens:
        return 0
    fields = (
        (str(rec.get("id", "")), 6),
        (str(rec.get("title", "")), 4),
        (str(rec.get("domain", "")), 4),
        (" ".join(rec.get("tags", [])), 3),
        (str(rec.get("question", "")), 3),
        (str(rec.get("infinite_metric", "")), 2),
        (str(rec.get("falsifiable_test", "")), 2),
    )
    score = 0
    qset = set(query_tokens)
    for text, weight in fields:
        toks = set(tokenize(text))
        score += len(qset & toks) * weight
    return score


def compute_leverage(rec: dict[str, Any], query_tokens: list[str] | None = None) -> tuple[int, dict[str, int]]:
    waiting = int(rec.get("problems_waiting", 0))
    asked = int(rec.get("times_asked", 0))
    tier_pts = TIER_WEIGHT.get(int(rec.get("tier", 1)), 10)
    regime_pts = REGIME_BONUS.get(str(rec.get("compute_regime", "10x")), 8)
    waiting_pts = waiting * 100
    query_pts = _query_overlap_score(rec, query_tokens or []) * 25
    # Mild exploration penalty when nothing is waiting, so repeated asks rotate to fresh questions.
    exploration_penalty = min(asked, 20) if waiting == 0 else 0
    total = waiting_pts + tier_pts + regime_pts + query_pts - exploration_penalty
    return total, {
        "waiting_pts": waiting_pts,
        "tier_pts": tier_pts,
        "regime_pts": regime_pts,
        "query_pts": query_pts,
        "exploration_penalty": -exploration_penalty,
        "total": total,
    }


def query_questions(
    doc: dict[str, Any],
    *,
    domain: str | None = None,
    pillar: str | None = None,
    status: str | None = None,
    tier: int | None = None,
    tag: str | None = None,
    bundle: str | None = None,
    q: str | None = None,
    limit: int = 10,
) -> list[dict[str, Any]]:
    q_tokens = tokenize(q) if q else []
    scored: list[tuple[tuple[int, int, int, str], dict[str, Any]]] = []
    for rec in doc.get("records", []):
        if not _matches_filters(rec, domain=domain, pillar=pillar, status=status, tier=tier, tag=tag, bundle=bundle):
            continue
        q_score = _query_overlap_score(rec, q_tokens)
        if q_tokens and q_score == 0:
            continue
        lev, _ = compute_leverage(rec, q_tokens)
        key = (-q_score, -lev, -int(rec.get("problems_waiting", 0)), str(rec.get("id", "")))
        scored.append((key, rec))
    scored.sort(key=lambda pair: pair[0])
    return [rec for _, rec in scored[: max(1, limit)]]


def next_questions(
    doc: dict[str, Any],
    *,
    domain: str | None = None,
    pillar: str | None = None,
    tier: int | None = None,
    tag: str | None = None,
    bundle: str | None = None,
    q: str | None = None,
    include_testing: bool = False,
    limit: int = 1,
) -> list[dict[str, Any]]:
    allowed_statuses = {"open", "testing"} if include_testing else {"open"}
    q_tokens = tokenize(q) if q else []
    ranked: list[tuple[tuple[int, int, str], dict[str, Any], dict[str, int]]] = []
    for rec in doc.get("records", []):
        if not _matches_filters(
            rec, domain=domain, pillar=pillar, statuses=allowed_statuses, tier=tier, tag=tag, bundle=bundle
        ):
            continue
        if q_tokens and _query_overlap_score(rec, q_tokens) == 0:
            continue
        lev, breakdown = compute_leverage(rec, q_tokens)
        ranked.append(((-lev, int(rec.get("times_asked", 0)), str(rec.get("id", ""))), rec, breakdown))
    ranked.sort(key=lambda item: item[0])
    out = []
    for _, rec, breakdown in ranked[: max(1, limit)]:
        out.append({"record": rec, "leverage_score": breakdown["total"], "score_breakdown": breakdown})
    return out


def record_ask(
    doc: dict[str, Any],
    question_id: str,
    *,
    count: int = 1,
    waiting_delta: int = 0,
    set_status: str | None = None,
) -> dict[str, Any]:
    if isinstance(count, bool) or not isinstance(count, int) or count < 1:
        raise ValueError("count must be an integer >= 1")
    if isinstance(waiting_delta, bool) or not isinstance(waiting_delta, int):
        raise ValueError("waiting_delta must be an integer")
    if set_status is not None and set_status not in ("open", "testing"):
        raise ValueError("set_status on record-ask must be 'open' or 'testing' (use resolve for answered/retired)")

    for rec in doc.get("records", []):
        if rec.get("id") == question_id:
            if rec.get("status") in ("answered", "retired") and set_status is not None:
                raise ValueError(f"{question_id} is already {rec['status']}; cannot reset status via record-ask")
            new_waiting = int(rec["problems_waiting"]) + waiting_delta
            if new_waiting < 0:
                raise ValueError(
                    f"{question_id}: problems_waiting would become negative ({rec['problems_waiting']} + {waiting_delta})"
                )
            rec["times_asked"] = int(rec["times_asked"]) + count
            rec["problems_waiting"] = new_waiting
            if set_status is not None:
                rec["status"] = set_status
            return rec
    raise KeyError(f"God Question not found: {question_id}")


def resolve_question(
    doc: dict[str, Any],
    question_id: str,
    *,
    status: str,
    summary: str,
    evidence: str,
    resolved_at: str | None = None,
    superseded_by: str | None = None,
    clear_waiting: bool = True,
) -> dict[str, Any]:
    if status not in ("answered", "retired"):
        raise ValueError("resolve status must be 'answered' or 'retired'")
    if not isinstance(summary, str) or not summary.strip():
        raise ValueError("resolve requires a non-empty summary")
    if not isinstance(evidence, str) or not evidence.strip():
        raise ValueError("resolve requires non-empty evidence")
    stamp = resolved_at or datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}(?:T\d{2}:\d{2}:\d{2}Z)?", stamp):
        raise ValueError(f"invalid resolved_at date format: {stamp!r}")

    for rec in doc.get("records", []):
        if rec.get("id") == question_id:
            rec["status"] = status
            rec["resolution"] = {
                "summary": summary.strip(),
                "evidence": evidence.strip(),
                "resolved_at": stamp,
                "superseded_by": superseded_by.strip() if isinstance(superseded_by, str) and superseded_by.strip() else None,
            }
            if clear_waiting:
                rec["problems_waiting"] = 0
            return rec
    raise KeyError(f"God Question not found: {question_id}")


def _load_import_rows(input_path: Path) -> list[tuple[dict[str, Any], str | None]]:
    """Return list of (row_dict, relative_subpath_or_None) from a JSON/JSONL file or registry directory."""
    if input_path.is_dir():
        rows: list[tuple[dict[str, Any], str | None]] = []
        for child in sorted(input_path.iterdir()):
            if child.is_file() and child.suffix.lower() in (".json", ".jsonl"):
                for row, _ in _load_import_rows(child):
                    rows.append((row, child.name))
        return rows

    raw = input_path.read_text(encoding="utf-8").strip()
    if not raw:
        return []
    if input_path.suffix.lower() == ".jsonl" or "\n" in raw and raw.startswith("{") and not raw.rstrip().endswith("]"):
        # Try full JSON first; if that fails, parse as JSONL.
        try:
            parsed = json.loads(raw)
        except ValueError:
            parsed = [json.loads(line) for line in raw.splitlines() if line.strip()]
    else:
        parsed = json.loads(raw)

    if isinstance(parsed, list):
        return [(r, None) for r in parsed if isinstance(r, dict)]
    if isinstance(parsed, dict):
        for key in ("records", "questions", "experiments", "items"):
            if isinstance(parsed.get(key), list):
                return [(r, None) for r in parsed[key] if isinstance(r, dict)]
        if "id" in parsed and "question" in parsed:
            return [(parsed, None)]
    raise ValueError(f"Unsupported import format in {input_path}: expected JSON array, object with records/questions, or JSONL")


def _canonicalize_import_id(raw_id: str) -> str:
    """Normalize external prefixes like DQ-A into canonical schema-valid GQ-DQ-A while keeping imported_from_id."""
    if re.fullmatch(r"DQ-[A-Z0-9][A-Z0-9-]{0,36}", raw_id):
        return f"GQ-{raw_id}"
    return raw_id


def _normalize_import_row(
    row: dict[str, Any],
    *,
    source_id: str,
    source_path: str,
    row_index: int,
    repository: str | None = None,
    commit: str | None = None,
    default_pillar: str = "platform",
    default_tier: int = 1,
) -> dict[str, Any]:
    raw_id = str(row.get("id", "")).strip()
    if not raw_id:
        raise ValueError(f"import row {row_index}: missing id")
    canon_id = _canonicalize_import_id(raw_id)

    question = str(row.get("question", "")).strip()
    if not question:
        raise ValueError(f"import row {row_index} ({raw_id}): missing question")

    # Normalize falsifiable_test from any known schema variant
    falsifiable_raw = (
        row.get("falsifiable_test")
        or row.get("first_falsifier")
        or row.get("falsifier")
        or row.get("test_criterion")
    )
    if not falsifiable_raw and isinstance(row.get("falsifiers"), list):
        falsifiable_raw = " | ".join(str(x).strip() for x in row["falsifiers"] if str(x).strip())
    falsifiable = str(falsifiable_raw or "").strip()

    tier_val = row.get("tier", default_tier)
    if isinstance(tier_val, bool) or not isinstance(tier_val, int) or tier_val not in (0, 1, 2):
        raise ValueError(f"import row {row_index} ({raw_id}): invalid tier {tier_val!r}")

    bundle = str(row.get("bundle") or row.get("frontier") or f"import-{slugify(source_id)}").strip()
    domain = slugify(str(row.get("domain") or row.get("sub_domain") or row.get("frontier") or bundle))
    pillar_raw = str(row.get("pillar", "")).strip().lower()
    pillar = pillar_raw if pillar_raw in VALID_PILLARS else infer_pillar(bundle, domain, default=default_pillar)

    status_raw = str(row.get("status") or row.get("state") or "open").strip().lower()
    if status_raw not in STATUS_ALIASES:
        raise ValueError(f"import row {row_index} ({raw_id}): unknown status {status_raw!r}")
    status = STATUS_ALIASES[status_raw]

    times_asked = row.get("times_asked", 0)
    problems_waiting = row.get("problems_waiting", 0)
    if isinstance(times_asked, bool) or not isinstance(times_asked, int) or times_asked < 0:
        raise ValueError(f"import row {row_index} ({raw_id}): invalid times_asked {times_asked!r}")
    if isinstance(problems_waiting, bool) or not isinstance(problems_waiting, int) or problems_waiting < 0:
        raise ValueError(f"import row {row_index} ({raw_id}): invalid problems_waiting {problems_waiting!r}")

    raw_tags: list[str] = []
    if isinstance(row.get("tags"), list):
        raw_tags.extend(str(t) for t in row["tags"])
    for extra_k in ("sub_domain", "linked_spell_school", "compute_regime", "frontier"):
        if row.get(extra_k):
            raw_tags.append(str(row[extra_k]))
    raw_tags.extend([f"tier-{tier_val}", domain, pillar])
    tags = _sorted_unique_tags(raw_tags)

    prov_list: list[dict[str, Any]] = []
    if isinstance(row.get("provenance"), list):
        for p in row["provenance"]:
            if isinstance(p, dict):
                prov_list.append(dict(p))
    new_prov: dict[str, Any] = {
        "source_id": source_id,
        "path": source_path,
        "locator": f"{source_path}#{raw_id}",
        "imported_from_id": raw_id,
    }
    if repository:
        new_prov["repository"] = repository
    if commit:
        new_prov["commit"] = commit
    if isinstance(row.get("url"), str) and row["url"].startswith("https://"):
        new_prov["url"] = row["url"]
    prov_list.append(new_prov)

    rec: dict[str, Any] = {
        "id": canon_id,
        "tier": tier_val,
        "bundle": bundle,
        "domain": domain,
        "pillar": pillar,
        "tags": tags,
        "question": question,
        "falsifiable_test": falsifiable,
        "status": status,
        "times_asked": times_asked,
        "problems_waiting": problems_waiting,
        "provenance": _dedupe_provenance(prov_list),
    }
    if row.get("title"):
        rec["title"] = str(row["title"]).strip()
    if row.get("compute_regime") in VALID_REGIMES:
        rec["compute_regime"] = str(row["compute_regime"])
    metric = row.get("infinite_metric") or row.get("metric")
    if metric:
        rec["infinite_metric"] = str(metric).strip()
    if row.get("resolution") is not None:
        rec["resolution"] = row["resolution"]
    return rec


def merge_import(
    doc: dict[str, Any],
    input_path: Path | str,
    *,
    source_id: str | None = None,
    source_path: str | None = None,
    repository: str | None = None,
    commit: str | None = None,
    default_pillar: str = "platform",
    default_tier: int = 1,
    root: Path = ROOT,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Unify & deduplicate an external store (file or registry directory) into the canonical index without deleting any unique record."""
    in_path = Path(input_path)
    src_id = source_id or slugify(in_path.stem or in_path.name)
    if source_path:
        base_src_path = source_path.strip().rstrip("/")
    else:
        try:
            base_src_path = in_path.resolve().relative_to(root.resolve()).as_posix()
        except ValueError:
            base_src_path = in_path.name

    raw_rows = _load_import_rows(in_path)
    # Work on a deep copy so a validation failure never mutates caller's doc
    updated = json.loads(json.dumps(doc))
    records: list[dict[str, Any]] = updated["records"]

    by_id: dict[str, dict[str, Any]] = {str(r["id"]): r for r in records}
    by_q: dict[str, dict[str, Any]] = {normalize_question_text(r["question"]): r for r in records}

    added = 0
    merged_duplicates = 0
    unchanged_idempotent = 0

    for idx, (raw_row, child_name) in enumerate(raw_rows):
        row_src_path = f"{base_src_path}/{child_name}" if child_name else base_src_path
        incoming = _normalize_import_row(
            raw_row,
            source_id=src_id,
            source_path=row_src_path,
            row_index=idx,
            repository=repository,
            commit=commit,
            default_pillar=default_pillar,
            default_tier=default_tier,
        )
        # Check falsifiable_test & privacy immediately on incoming row
        f_errs = _check_falsifiable_test(incoming["falsifiable_test"], incoming["id"])
        if f_errs:
            raise ValueError("; ".join(f_errs))
        leaks = repo_check.leaks(json.dumps(incoming, sort_keys=True, ensure_ascii=False))
        if leaks:
            raise ValueError(f"{incoming['id']}: privacy fence violation ({leaks[0][1]})")

        norm_q = normalize_question_text(incoming["question"])
        target = by_id.get(incoming["id"]) or by_q.get(norm_q)

        if target is None:
            records.append(incoming)
            by_id[incoming["id"]] = incoming
            by_q[norm_q] = incoming
            added += 1
        else:
            existing_pkeys = {_provenance_key(p) for p in target.get("provenance", [])}
            incoming_pkeys = {_provenance_key(p) for p in incoming["provenance"]}
            net_new_prov = incoming_pkeys - existing_pkeys

            target["provenance"] = _dedupe_provenance([*target["provenance"], *incoming["provenance"]])
            target["tags"] = _sorted_unique_tags([*target["tags"], *incoming["tags"]])

            if not net_new_prov:
                unchanged_idempotent += 1
            else:
                target["times_asked"] = int(target["times_asked"]) + int(incoming["times_asked"])
                target["problems_waiting"] = int(target["problems_waiting"]) + int(incoming["problems_waiting"])
                merged_duplicates += 1

    records.sort(key=_canonical_record_sort_key)
    errs = validate_document(updated, root=root, check_sources=False)
    if errs:
        raise ValueError("Merged index failed validation:\n" + "\n".join(f"  - {e}" for e in errs))

    report = {
        "schema": "great-library.god-questions-merge/1",
        "ok": True,
        "source_id": src_id,
        "input_rows": len(raw_rows),
        "added": added,
        "merged_duplicates": merged_duplicates,
        "unchanged_idempotent": unchanged_idempotent,
        "total_records": len(records),
    }
    return updated, report


def _print_records(records: list[dict[str, Any]], scores: dict[str, int] | None = None) -> None:
    if not records:
        print("No matching God Questions found.")
        return
    for rec in records:
        score_str = f" score={scores[rec['id']]}" if scores and rec["id"] in scores else ""
        print(
            f"[{rec['id']}] (T{rec['tier']} | {rec['pillar']} | {rec['domain']} | {rec['status']} | "
            f"asked={rec['times_asked']} waiting={rec['problems_waiting']}{score_str})"
        )
        print(f"  Q: {rec['question']}")
        print(f"  Falsifier: {rec['falsifiable_test']}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="gq",
        description="Canonical God Questions index CLI: query, next, record-ask, resolve, validate, merge-import, rebuild.",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    # query
    p_query = sub.add_parser("query", help="Search and filter canonical God Questions.")
    p_query.add_argument("--domain", default=None)
    p_query.add_argument("--pillar", choices=VALID_PILLARS, default=None)
    p_query.add_argument("--status", choices=VALID_STATUSES, default=None)
    p_query.add_argument("--tier", type=int, choices=(0, 1, 2), default=None)
    p_query.add_argument("--tag", default=None)
    p_query.add_argument("--bundle", default=None)
    p_query.add_argument("--q", default=None, help="Free-text search terms.")
    p_query.add_argument("--limit", type=int, default=10)
    p_query.add_argument("--index", type=Path, default=DEFAULT_INDEX)
    p_query.add_argument("--json", action="store_true")

    # next
    p_next = sub.add_parser("next", help="Return the highest-leverage unanswered God Question for a domain/pillar.")
    p_next.add_argument("--domain", default=None)
    p_next.add_argument("--pillar", choices=VALID_PILLARS, default=None)
    p_next.add_argument("--tier", type=int, choices=(0, 1, 2), default=None)
    p_next.add_argument("--tag", default=None)
    p_next.add_argument("--bundle", default=None)
    p_next.add_argument("--q", default=None, help="Optional free-text relevance filter.")
    p_next.add_argument("--include-testing", action="store_true", help="Include status=testing alongside open.")
    p_next.add_argument("--limit", type=int, default=1)
    p_next.add_argument("--record-ask", action="store_true", help="Atomically increment times_asked on returned top hit.")
    p_next.add_argument("--waiting", action="store_true", help="With --record-ask, also increment problems_waiting by 1.")
    p_next.add_argument("--index", type=Path, default=DEFAULT_INDEX)
    p_next.add_argument("--json", action="store_true")

    # record-ask
    p_ask = sub.add_parser("record-ask", help="Increment times_asked and optionally problems_waiting on a question.")
    p_ask.add_argument("id")
    p_ask.add_argument("--count", type=int, default=1)
    p_ask.add_argument("--waiting-delta", type=int, default=0)
    p_ask.add_argument("--set-status", choices=("open", "testing"), default=None)
    p_ask.add_argument("--index", type=Path, default=DEFAULT_INDEX)
    p_ask.add_argument("--json", action="store_true")

    # resolve
    p_res = sub.add_parser("resolve", help="Mark a God Question answered or retired with evidence.")
    p_res.add_argument("id")
    p_res.add_argument("--status", required=True, choices=("answered", "retired"))
    p_res.add_argument("--summary", required=True)
    p_res.add_argument("--evidence", required=True)
    p_res.add_argument("--resolved-at", default=None)
    p_res.add_argument("--superseded-by", default=None)
    p_res.add_argument("--keep-waiting", action="store_true")
    p_res.add_argument("--index", type=Path, default=DEFAULT_INDEX)
    p_res.add_argument("--json", action="store_true")

    # validate
    p_val = sub.add_parser("validate", help="Strictly validate the canonical God Questions index.")
    p_val.add_argument("--index", type=Path, default=DEFAULT_INDEX)
    p_val.add_argument("--check-sources", action="store_true", help="Assert zero shelf records were dropped.")
    p_val.add_argument("--json", action="store_true")

    # merge-import
    p_imp = sub.add_parser("merge-import", help="Unify and deduplicate an external God Questions store into the canonical index.")
    p_imp.add_argument("input_path", type=Path)
    p_imp.add_argument("--source-id", default=None)
    p_imp.add_argument("--source-path", default=None, help="Repository-relative provenance path override for external checkouts.")
    p_imp.add_argument("--repository", default=None)
    p_imp.add_argument("--commit", default=None)
    p_imp.add_argument("--default-pillar", choices=VALID_PILLARS, default="platform")
    p_imp.add_argument("--default-tier", type=int, choices=(0, 1, 2), default=1)
    p_imp.add_argument("--dry-run", action="store_true")
    p_imp.add_argument("--index", type=Path, default=DEFAULT_INDEX)
    p_imp.add_argument("--json", action="store_true")

    # calibrate (ported from Bedrock packages/god-questions)
    p_cal = sub.add_parser("calibrate", help="Run FABLE-2 LLM-judge calibration gate (kappa, 95%% LB, MCC, n>=73).")
    p_cal.add_argument("pairs_file", type=Path)
    p_cal.add_argument("--min-samples", type=int, default=73)
    p_cal.add_argument("--min-kappa", type=float, default=0.9)
    p_cal.add_argument("--min-mcc", type=float, default=0.9)
    p_cal.add_argument("--min-lb", type=float, default=0.8)
    p_cal.add_argument("--json", action="store_true")

    # ablate (ported from Bedrock packages/god-questions)
    p_abl = sub.add_parser("ablate", help="Run 3-arm (full/domain/minimal) skill/prose ablation gate.")
    p_abl.add_argument("runs_file", type=Path)
    p_abl.add_argument("--min-cases", type=int, default=3)
    p_abl.add_argument("--min-replicates", type=int, default=3)
    p_abl.add_argument("--min-lift", type=float, default=0.1)
    p_abl.add_argument("--json", action="store_true")

    # probes (list schema-validated Tier-2 executable falsifiers)
    p_probes = sub.add_parser("probes", help="List schema-validated executable Tier-2 falsifier probes.")
    p_probes.add_argument("--focus-area", choices=VALID_FOCUS_AREAS, default=None)
    p_probes.add_argument("--catalog", type=Path, default=DEFAULT_FALSIFIERS)
    p_probes.add_argument("--json", action="store_true")

    # probe (execute one or all deterministic exit-0/1/2 falsifier probes)
    p_probe = sub.add_parser("probe", help="Run a deterministic exit-0/1/2 executable falsifier probe (or --all).")
    p_probe.add_argument("target", nargs="?", default=None, help="Question ID (e.g. GQ-B07-013) or probe_id.")
    p_probe.add_argument("--all", action="store_true", help="Run all registered executable falsifier probes.")
    p_probe.add_argument("--focus-area", choices=VALID_FOCUS_AREAS, default=None)
    p_probe.add_argument("--input", type=Path, default=None, help="Optional JSON/JSONL fixture or telemetry input.")
    p_probe.add_argument("--catalog", type=Path, default=DEFAULT_FALSIFIERS)
    p_probe.add_argument("--json", action="store_true")

    # rebuild
    p_reb = sub.add_parser("rebuild", help="Rebuild canonical-index.json from shelf sources.")
    p_reb.add_argument("--preserve-telemetry", action="store_true")
    p_reb.add_argument("--index", type=Path, default=DEFAULT_INDEX)
    p_reb.add_argument("--json", action="store_true")

    args = parser.parse_args(argv)

    if args.cmd == "validate":
        ok, errs, count = validate_index_file(args.index, root=ROOT, check_sources=args.check_sources)
        payload = {"schema": "great-library.god-questions-validate/1", "ok": ok, "records": count, "errors": errs}
        if args.json:
            print(json.dumps(payload, indent=2))
        elif ok:
            print(f"ok  god-questions canonical index ({count} records, 0 errors)")
        else:
            print(f"FAIL god-questions canonical index ({len(errs)} errors):")
            for err in errs[:40]:
                print(f"  - {err}")
        return 0 if ok else 1

    if args.cmd == "calibrate":
        if str(HERE) not in sys.path:
            sys.path.insert(0, str(HERE))
        import eval_gates

        try:
            parsed = eval_gates.parse_calibration_pairs(args.pairs_file.read_text(encoding="utf-8"))
            report = eval_gates.calibrate_judge(
                parsed,
                min_samples=args.min_samples,
                min_kappa=args.min_kappa,
                min_mcc=args.min_mcc,
                min_kappa_lower_bound=args.min_lb,
            )
        except (OSError, ValueError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        if args.json:
            print(json.dumps(report, indent=2))
        else:
            m = report["metrics"]
            status = "PASS" if report["accepted"] else "FAIL"
            print(f"{status} judge calibration (n={m['n']}, kappa={m['kappa']}, lb={m['kappaLowerBound']}, mcc={m['mcc']})")
            for reason in report["reasons"]:
                print(f"  - {reason}")
        return 0 if report["accepted"] else 1

    if args.cmd == "ablate":
        if str(HERE) not in sys.path:
            sys.path.insert(0, str(HERE))
        import eval_gates

        try:
            runs = eval_gates.parse_ablation_runs(args.runs_file.read_text(encoding="utf-8"))
            report = eval_gates.ablate_skill_prose(
                runs,
                min_cases=args.min_cases,
                min_replicates=args.min_replicates,
                min_lift=args.min_lift,
            )
        except (OSError, ValueError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        if args.json:
            print(json.dumps(report, indent=2))
        else:
            print(f"{report['decision']} ({report['cases']} cases, lift={report['lift']})")
            for reason in report["reasons"]:
                print(f"  - {reason}")
        if report["decision"] == "invalid":
            return 2
        return 0 if report["accepted"] else 1

    if args.cmd == "probes":
        if str(HERE) not in sys.path:
            sys.path.insert(0, str(HERE))
        import falsifiers

        try:
            doc_f = falsifiers.load_falsifiers_catalog(args.catalog)
        except (OSError, ValueError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        rows = [
            p
            for p in doc_f.get("probes", [])
            if args.focus_area is None or p.get("focus_area") == args.focus_area
        ]
        if args.json:
            print(json.dumps({"schema": "great-library.god-questions-probes/1", "count": len(rows), "probes": rows}, indent=2))
        else:
            for p in rows:
                print(f"[{p['question_id']}] {p['probe_id']} ({p['focus_area']} | {p['evidence_mode']})")
                print(f"  cmd: {p['command']}")
        return 0 if rows else 1

    if args.cmd == "probe":
        if str(HERE) not in sys.path:
            sys.path.insert(0, str(HERE))
        import falsifiers

        if args.all:
            suite = falsifiers.run_all_probes(root=ROOT, focus_area=args.focus_area, catalog_path=args.catalog)
            if args.json:
                print(json.dumps(suite, indent=2))
            else:
                print(
                    f"{suite['verdict'].upper()} executable falsifier suite "
                    f"({suite['held']}/{suite['total']} held, {suite['falsified']} falsified, {suite['blocked']} blocked)"
                )
                for res in suite["results"]:
                    print(
                        f"  [{res['exit_code']}:{res['verdict']:9s}] {res['question_id']:10s} "
                        f"{res['probe_id']} ({res['duration_ms']}ms)"
                    )
                    for reason in res["reasons"]:
                        print(f"      - {reason}")
            return int(suite["exit_code"])

        if not args.target:
            print("error: provide a question_id/probe_id or pass --all", file=sys.stderr)
            return 2

        report = falsifiers.run_probe(args.target, root=ROOT, input_path=args.input, catalog_path=args.catalog)
        if args.json:
            print(json.dumps(report, indent=2))
        else:
            print(
                f"{report['verdict'].upper()} [{report['question_id']}] {report['probe_id']} "
                f"(exit={report['exit_code']}, {report['duration_ms']}ms)"
            )
            for reason in report["reasons"]:
                print(f"  - {reason}")
        return int(report["exit_code"])

    if args.cmd == "rebuild":
        existing = load_index(args.index) if (args.preserve_telemetry and args.index.is_file()) else None
        doc = build_canonical_from_shelf(ROOT, existing_index=existing)
        save_index_atomic(doc, args.index, root=ROOT)
        payload = {"schema": "great-library.god-questions-rebuild/1", "ok": True, "records": len(doc["records"]), "path": str(args.index)}
        if args.json:
            print(json.dumps(payload, indent=2))
        else:
            print(f"wrote {args.index} ({len(doc['records'])} canonical records)")
        return 0

    try:
        doc = load_index(args.index)
    except (OSError, ValueError) as exc:
        print(f"error: failed to load index {args.index}: {exc}", file=sys.stderr)
        return 1

    if args.cmd == "query":
        hits = query_questions(
            doc,
            domain=args.domain,
            pillar=args.pillar,
            status=args.status,
            tier=args.tier,
            tag=args.tag,
            bundle=args.bundle,
            q=args.q,
            limit=args.limit,
        )
        if args.json:
            print(json.dumps({"schema": "great-library.god-questions-query/1", "count": len(hits), "records": hits}, indent=2))
        else:
            _print_records(hits)
        return 0 if hits else 1

    if args.cmd == "next":
        hits = next_questions(
            doc,
            domain=args.domain,
            pillar=args.pillar,
            tier=args.tier,
            tag=args.tag,
            bundle=args.bundle,
            q=args.q,
            include_testing=args.include_testing,
            limit=args.limit,
        )
        if hits and args.record_ask:
            top_id = hits[0]["record"]["id"]
            record_ask(doc, top_id, count=1, waiting_delta=1 if args.waiting else 0)
            save_index_atomic(doc, args.index, root=ROOT)
        if args.json:
            print(json.dumps({"schema": "great-library.god-questions-next/1", "count": len(hits), "results": hits}, indent=2))
        else:
            _print_records([h["record"] for h in hits], scores={h["record"]["id"]: h["leverage_score"] for h in hits})
        return 0 if hits else 1

    if args.cmd == "record-ask":
        try:
            rec = record_ask(doc, args.id, count=args.count, waiting_delta=args.waiting_delta, set_status=args.set_status)
            save_index_atomic(doc, args.index, root=ROOT)
        except (KeyError, ValueError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps({"schema": "great-library.god-questions-telemetry/1", "ok": True, "record": rec}, indent=2))
        else:
            print(f"updated {rec['id']}: status={rec['status']} times_asked={rec['times_asked']} problems_waiting={rec['problems_waiting']}")
        return 0

    if args.cmd == "resolve":
        try:
            rec = resolve_question(
                doc,
                args.id,
                status=args.status,
                summary=args.summary,
                evidence=args.evidence,
                resolved_at=args.resolved_at,
                superseded_by=args.superseded_by,
                clear_waiting=not args.keep_waiting,
            )
            save_index_atomic(doc, args.index, root=ROOT)
        except (KeyError, ValueError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps({"schema": "great-library.god-questions-resolve/1", "ok": True, "record": rec}, indent=2))
        else:
            print(f"resolved {rec['id']} -> {rec['status']} ({rec['resolution']['resolved_at']})")
        return 0

    if args.cmd == "merge-import":
        try:
            updated, report = merge_import(
                doc,
                args.input_path,
                source_id=args.source_id,
                source_path=args.source_path,
                repository=args.repository,
                commit=args.commit,
                default_pillar=args.default_pillar,
                default_tier=args.default_tier,
                root=ROOT,
            )
            if not args.dry_run:
                save_index_atomic(updated, args.index, root=ROOT)
        except (OSError, ValueError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps(report, indent=2))
        else:
            mode = " (dry-run)" if args.dry_run else ""
            print(
                f"merged{mode} {report['source_id']}: input={report['input_rows']} "
                f"added={report['added']} merged_duplicates={report['merged_duplicates']} "
                f"unchanged={report['unchanged_idempotent']} total={report['total_records']}"
            )
        return 0

    return 2


if __name__ == "__main__":
    sys.exit(main())
