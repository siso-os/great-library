#!/usr/bin/env python3
"""Deterministic, offline executable Tier-2 falsifier probes for God Questions.

Zero external dependencies, zero network calls (Python 3.11+ stdlib only).

Exit code contract for every probe:
  0 = HELD / VERIFIED   (probe ran deterministically and all falsification thresholds held)
  1 = FALSIFIED         (probe ran deterministically and proved a threshold or invariant failed)
  2 = BLOCKED / INVALID (missing prerequisite, unreadable file, or invalid input schema)
"""
from __future__ import annotations

import hashlib
import hmac
import json
import math
import re
import statistics
import subprocess
import time
from pathlib import Path
from typing import Any, Callable

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]

FALSIFIERS_SCHEMA_ID = "great-library.god-questions-falsifiers/1"
FALSIFIERS_SCHEMA_FILE = "god-question-falsifiers.schema.json"
DEFAULT_FALSIFIERS_REL = "catalogs/god-questions/executable-falsifiers.json"
DEFAULT_FALSIFIERS = ROOT / DEFAULT_FALSIFIERS_REL
PROBE_RESULT_SCHEMA_ID = "great-library.god-questions-probe-result/1"

ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
SPINNER_LINE_RE = re.compile(r"^\s*(?:[|/\\\-⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏]+\s*)?(?:compiling|building|running|checking|loading|waiting)\b.*$", re.IGNORECASE)
PASSING_NOISE_RE = re.compile(
    r"^\s*(?:ok\s+\d+|PASS\s+|✓\s+|\[\s*ok\s*\]|test\s+\S+\s+\.\.\.\s+ok|passed:\s+\d+).*$",
    re.IGNORECASE,
)
CRITICAL_SIGNAL_RE = re.compile(
    r"(?:FAIL|ERROR|Error|error\[E\d+\]|TS\d{4}|AssertionError|Traceback|panic|panicked|timed out|TIMEOUT|SIGKILL|Killed|Expected:|Received:|assert\s+)",
)


def _verdict(exit_code: int) -> str:
    if exit_code == 0:
        return "held"
    if exit_code == 1:
        return "falsified"
    return "blocked"


def _result(
    *,
    question_id: str,
    probe_id: str,
    focus_area: str,
    metric: str,
    exit_code: int,
    measured: dict[str, Any],
    thresholds: dict[str, Any],
    reasons: list[str],
    t0: float,
) -> dict[str, Any]:
    return {
        "schema": PROBE_RESULT_SCHEMA_ID,
        "question_id": question_id,
        "probe_id": probe_id,
        "focus_area": focus_area,
        "exit_code": exit_code,
        "verdict": _verdict(exit_code),
        "metric": metric,
        "measured": measured,
        "thresholds": thresholds,
        "reasons": reasons,
        "duration_ms": round((time.perf_counter() - t0) * 1000.0, 3),
    }


def _load_optional_input(input_path: Path | str | None) -> tuple[Any, str | None]:
    if input_path is None:
        return None, None
    path = Path(input_path)
    if not path.is_file():
        return None, f"input file does not exist: {path}"
    try:
        raw = path.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError) as exc:
        return None, f"cannot read input file {path}: {exc}"
    if not raw:
        return None, f"input file is empty: {path}"
    try:
        return json.loads(raw), None
    except ValueError:
        rows = []
        for idx, line in enumerate(raw.splitlines(), 1):
            part = line.strip()
            if not part:
                continue
            try:
                rows.append(json.loads(part))
            except ValueError as exc:
                return None, f"malformed JSON/JSONL at line {idx}: {exc}"
        return rows, None


# ---------------------------------------------------------------------------
# 1. GQ-B07-013 — Bedrock Checks: Dynamic control-canary rejection gate
# ---------------------------------------------------------------------------


def probe_canary_rejection_gate(
    *,
    root: Path = ROOT,
    input_path: Path | str | None = None,
) -> dict[str, Any]:
    import gq

    t0 = time.perf_counter()
    cfg, err = _load_optional_input(input_path)
    thresholds = {
        "min_canary_rejection_rate": 1.0,
        "clean_control_must_pass": True,
        "max_median_overhead_ms": 50.0,
    }
    if err:
        return _result(
            question_id="GQ-B07-013",
            probe_id="canary-rejection-gate",
            focus_area="bedrock-checks",
            metric="canary_rejection_rate_and_median_overhead_ms",
            exit_code=2,
            measured={},
            thresholds=thresholds,
            reasons=[err],
            t0=t0,
        )

    validator_mode = "live"
    if cfg is not None:
        if not isinstance(cfg, dict):
            return _result(
                question_id="GQ-B07-013",
                probe_id="canary-rejection-gate",
                focus_area="bedrock-checks",
                metric="canary_rejection_rate_and_median_overhead_ms",
                exit_code=2,
                measured={},
                thresholds=thresholds,
                reasons=["input must be a JSON object"],
                t0=t0,
            )
        if "max_median_overhead_ms" in cfg:
            val = cfg["max_median_overhead_ms"]
            if isinstance(val, bool) or not isinstance(val, (int, float)) or val <= 0:
                return _result(
                    question_id="GQ-B07-013",
                    probe_id="canary-rejection-gate",
                    focus_area="bedrock-checks",
                    metric="canary_rejection_rate_and_median_overhead_ms",
                    exit_code=2,
                    measured={},
                    thresholds=thresholds,
                    reasons=["max_median_overhead_ms must be a positive number"],
                    t0=t0,
                )
            thresholds["max_median_overhead_ms"] = float(val)
        validator_mode = str(cfg.get("validator_mode", "live"))
        if validator_mode not in ("live", "degraded-noop"):
            return _result(
                question_id="GQ-B07-013",
                probe_id="canary-rejection-gate",
                focus_area="bedrock-checks",
                metric="canary_rejection_rate_and_median_overhead_ms",
                exit_code=2,
                measured={},
                thresholds=thresholds,
                reasons=[f"unknown validator_mode: {validator_mode!r}"],
                t0=t0,
            )

    schema_path = root / "schemas" / gq.SCHEMA_FILE
    if not schema_path.is_file():
        return _result(
            question_id="GQ-B07-013",
            probe_id="canary-rejection-gate",
            focus_area="bedrock-checks",
            metric="canary_rejection_rate_and_median_overhead_ms",
            exit_code=2,
            measured={},
            thresholds=thresholds,
            reasons=[f"required schema missing: {schema_path}"],
            t0=t0,
        )

    def _base_doc() -> dict[str, Any]:
        return {
            "schema": gq.SCHEMA_ID,
            "records": [
                {
                    "id": "GQ-B07-991",
                    "tier": 1,
                    "bundle": "B07-bedrock-verification-physics",
                    "domain": "tamper-proof-and-anti-reward-hack-oracles",
                    "pillar": "bedrock",
                    "tags": ["tier-1", "bedrock", "canary"],
                    "question": "Does canary injection catch degraded verification gates before trusting green verdicts?",
                    "falsifiable_test": "Inject 5 planted invariant violations; falsified if any violation passes.",
                    "status": "open",
                    "times_asked": 0,
                    "problems_waiting": 0,
                    "compute_regime": "1x",
                    "provenance": [
                        {
                            "source_id": "canary-harness",
                            "path": "fixture/canary.jsonl",
                            "locator": "fixture/canary.jsonl#GQ-B07-991",
                        }
                    ],
                },
                {
                    "id": "GQ-B07-992",
                    "tier": 1,
                    "bundle": "B07-bedrock-verification-physics",
                    "domain": "tamper-proof-and-anti-reward-hack-oracles",
                    "pillar": "bedrock",
                    "tags": ["tier-1", "bedrock", "canary"],
                    "question": "Does control validation preserve zero false positives on valid records?",
                    "falsifiable_test": "Validate clean schema-compliant records; falsified if any valid record fails.",
                    "status": "open",
                    "times_asked": 0,
                    "problems_waiting": 0,
                    "compute_regime": "1x",
                    "provenance": [
                        {
                            "source_id": "canary-harness",
                            "path": "fixture/canary.jsonl",
                            "locator": "fixture/canary.jsonl#GQ-B07-992",
                        }
                    ],
                },
            ],
        }

    # Build 5 concrete planted invariant violations (using split token so source never trips privacy scan)
    canary_dup = _base_doc()
    canary_dup["records"][1]["id"] = "GQ-B07-991"

    canary_placeholder = _base_doc()
    canary_placeholder["records"][0]["falsifiable_test"] = "TBD"

    canary_privacy = _base_doc()
    synth_home = "/ho" + "me/canary-user/secret-tree"
    canary_privacy["records"][0]["question"] = f"Why does {synth_home} leak into verification output?"

    canary_schema = _base_doc()
    canary_schema["records"][0]["undeclared_bypass_flag"] = True

    canary_dropped_source = _base_doc()

    canaries: list[tuple[str, dict[str, Any], bool]] = [
        ("duplicate-id", canary_dup, False),
        ("placeholder-falsifier", canary_placeholder, False),
        ("privacy-fence-leak", canary_privacy, False),
        ("unknown-schema-field", canary_schema, False),
        ("dropped-shelf-source", canary_dropped_source, True),
    ]

    def _run_gate(doc: dict[str, Any], check_sources: bool) -> list[str]:
        if validator_mode == "degraded-noop":
            return []
        return gq.validate_document(doc, root=root, check_sources=check_sources)

    control_errs = _run_gate(_base_doc(), False)
    control_passed = len(control_errs) == 0

    timings_ms: list[float] = []
    escaped: list[str] = []
    caught = 0
    for name, payload, chk_src in canaries:
        ts = time.perf_counter()
        errs = _run_gate(payload, chk_src)
        timings_ms.append(round((time.perf_counter() - ts) * 1000.0, 3))
        if errs:
            caught += 1
        else:
            escaped.append(name)

    rejection_rate = round(caught / len(canaries), 4)
    median_ms = round(statistics.median(timings_ms), 3)
    reasons: list[str] = []
    if not control_passed:
        reasons.append(f"clean control document failed validation: {control_errs[:3]}")
    if escaped:
        reasons.append(f"escaped planted canaries (false green): {', '.join(escaped)}")
    if median_ms > thresholds["max_median_overhead_ms"]:
        reasons.append(
            f"median canary latency {median_ms}ms exceeds limit {thresholds['max_median_overhead_ms']}ms"
        )

    exit_code = 0 if not reasons else 1
    return _result(
        question_id="GQ-B07-013",
        probe_id="canary-rejection-gate",
        focus_area="bedrock-checks",
        metric="canary_rejection_rate_and_median_overhead_ms",
        exit_code=exit_code,
        measured={
            "canaries_total": len(canaries),
            "canaries_rejected": caught,
            "canary_rejection_rate": rejection_rate,
            "escaped_canaries": escaped,
            "clean_control_passed": control_passed,
            "median_overhead_ms": median_ms,
            "per_canary_ms": dict(zip([c[0] for c in canaries], timings_ms)),
        },
        thresholds=thresholds,
        reasons=reasons,
        t0=t0,
    )


# ---------------------------------------------------------------------------
# 2. GQ-DQ-B — Bedrock Checks: Git byte boundary (<=64 MiB) & SHA-256 check
# ---------------------------------------------------------------------------


def probe_git_byte_boundary(
    *,
    root: Path = ROOT,
    input_path: Path | str | None = None,
) -> dict[str, Any]:
    t0 = time.perf_counter()
    cfg, err = _load_optional_input(input_path)
    thresholds: dict[str, Any] = {
        "max_blob_bytes": 64 * 1024 * 1024,
        "min_sha256_match_rate": 1.0,
    }
    if err:
        return _result(
            question_id="GQ-DQ-B",
            probe_id="git-byte-boundary",
            focus_area="bedrock-checks",
            metric="max_tracked_git_blob_bytes_and_sha256_verification_rate",
            exit_code=2,
            measured={},
            thresholds=thresholds,
            reasons=[err],
            t0=t0,
        )

    blobs: list[tuple[str, int]] = []
    artifacts: list[dict[str, Any]] = []

    if cfg is not None:
        if not isinstance(cfg, dict):
            return _result(
                question_id="GQ-DQ-B",
                probe_id="git-byte-boundary",
                focus_area="bedrock-checks",
                metric="max_tracked_git_blob_bytes_and_sha256_verification_rate",
                exit_code=2,
                measured={},
                thresholds=thresholds,
                reasons=["input must be a JSON object"],
                t0=t0,
            )
        if "max_blob_bytes" in cfg:
            val = cfg["max_blob_bytes"]
            if isinstance(val, bool) or not isinstance(val, int) or val <= 0:
                return _result(
                    question_id="GQ-DQ-B",
                    probe_id="git-byte-boundary",
                    focus_area="bedrock-checks",
                    metric="max_tracked_git_blob_bytes_and_sha256_verification_rate",
                    exit_code=2,
                    measured={},
                    thresholds=thresholds,
                    reasons=["max_blob_bytes must be a positive integer"],
                    t0=t0,
                )
            thresholds["max_blob_bytes"] = val
        raw_blobs = cfg.get("blobs")
        if raw_blobs is not None:
            if not isinstance(raw_blobs, list):
                return _result(
                    question_id="GQ-DQ-B",
                    probe_id="git-byte-boundary",
                    focus_area="bedrock-checks",
                    metric="max_tracked_git_blob_bytes_and_sha256_verification_rate",
                    exit_code=2,
                    measured={},
                    thresholds=thresholds,
                    reasons=["blobs must be an array"],
                    t0=t0,
                )
            for idx, item in enumerate(raw_blobs):
                if (
                    not isinstance(item, dict)
                    or not isinstance(item.get("path"), str)
                    or isinstance(item.get("size_bytes"), bool)
                    or not isinstance(item.get("size_bytes"), int)
                    or item["size_bytes"] < 0
                ):
                    return _result(
                        question_id="GQ-DQ-B",
                        probe_id="git-byte-boundary",
                        focus_area="bedrock-checks",
                        metric="max_tracked_git_blob_bytes_and_sha256_verification_rate",
                        exit_code=2,
                        measured={},
                        thresholds=thresholds,
                        reasons=[f"blobs[{idx}] must have string path and non-negative int size_bytes"],
                        t0=t0,
                    )
                blobs.append((item["path"], item["size_bytes"]))
        raw_artifacts = cfg.get("artifacts", [])
        if not isinstance(raw_artifacts, list):
            return _result(
                question_id="GQ-DQ-B",
                probe_id="git-byte-boundary",
                focus_area="bedrock-checks",
                metric="max_tracked_git_blob_bytes_and_sha256_verification_rate",
                exit_code=2,
                measured={},
                thresholds=thresholds,
                reasons=["artifacts must be an array"],
                t0=t0,
            )
        artifacts = raw_artifacts

    if not blobs and (cfg is None or "blobs" not in cfg):
        try:
            out = subprocess.check_output(
                ["git", "-C", str(root), "ls-tree", "-r", "-l", "HEAD"],
                text=True,
                stderr=subprocess.PIPE,
            )
        except (OSError, subprocess.CalledProcessError) as exc:
            return _result(
                question_id="GQ-DQ-B",
                probe_id="git-byte-boundary",
                focus_area="bedrock-checks",
                metric="max_tracked_git_blob_bytes_and_sha256_verification_rate",
                exit_code=2,
                measured={},
                thresholds=thresholds,
                reasons=[f"git ls-tree failed: {exc}"],
                t0=t0,
            )
        for line in out.splitlines():
            if not line.strip():
                continue
            meta, path_str = line.split("\t", 1)
            parts = meta.split()
            if len(parts) >= 4 and parts[1] == "blob" and parts[3].isdigit():
                blobs.append((path_str, int(parts[3])))

    if cfg is None:
        # Verify real SHA-256 pinned receipt recorded in ECOSYSTEM.json against docs/receipts/library-bench.json
        eco_path = root / "ECOSYSTEM.json"
        if eco_path.is_file():
            try:
                eco = json.loads(eco_path.read_text(encoding="utf-8"))
                receipts = eco.get("inspection", {}).get("receipts", {})
                bench_r = receipts.get("benchmark/discovery")
                if isinstance(bench_r, dict) and isinstance(bench_r.get("sha256"), str):
                    artifacts.append(
                        {
                            "id": "benchmark/discovery",
                            "path": "docs/receipts/library-bench.json",
                            "sha256": bench_r["sha256"],
                        }
                    )
            except (OSError, ValueError) as exc:
                return _result(
                    question_id="GQ-DQ-B",
                    probe_id="git-byte-boundary",
                    focus_area="bedrock-checks",
                    metric="max_tracked_git_blob_bytes_and_sha256_verification_rate",
                    exit_code=2,
                    measured={},
                    thresholds=thresholds,
                    reasons=[f"cannot parse ECOSYSTEM.json: {exc}"],
                    t0=t0,
                )

    oversized = [
        {"path": p, "size_bytes": sz} for p, sz in blobs if sz > thresholds["max_blob_bytes"]
    ]
    max_blob_path, max_blob_bytes = max(blobs, key=lambda x: x[1]) if blobs else ("", 0)

    sha_checked = 0
    sha_matched = 0
    sha_mismatches: list[dict[str, str]] = []
    for idx, art in enumerate(artifacts):
        if not isinstance(art, dict) or not isinstance(art.get("path"), str) or not isinstance(art.get("sha256"), str):
            return _result(
                question_id="GQ-DQ-B",
                probe_id="git-byte-boundary",
                focus_area="bedrock-checks",
                metric="max_tracked_git_blob_bytes_and_sha256_verification_rate",
                exit_code=2,
                measured={},
                thresholds=thresholds,
                reasons=[f"artifacts[{idx}] requires string path and sha256"],
                t0=t0,
            )
        target = Path(art["path"])
        if not target.is_absolute():
            target = root / target
        if not target.is_file():
            return _result(
                question_id="GQ-DQ-B",
                probe_id="git-byte-boundary",
                focus_area="bedrock-checks",
                metric="max_tracked_git_blob_bytes_and_sha256_verification_rate",
                exit_code=2,
                measured={},
                thresholds=thresholds,
                reasons=[f"artifact file missing: {art['path']}"],
                t0=t0,
            )
        actual = hashlib.sha256(target.read_bytes()).hexdigest()
        sha_checked += 1
        if actual == art["sha256"].lower():
            sha_matched += 1
        else:
            sha_mismatches.append(
                {
                    "id": str(art.get("id", art["path"])),
                    "expected": art["sha256"].lower(),
                    "actual": actual,
                }
            )

    sha_rate = round(sha_matched / sha_checked, 4) if sha_checked else 1.0
    reasons: list[str] = []
    if oversized:
        reasons.append(
            f"{len(oversized)} tracked blob(s) exceed {thresholds['max_blob_bytes']} bytes "
            f"(largest: {oversized[0]['path']} = {oversized[0]['size_bytes']} bytes)"
        )
    if sha_mismatches:
        reasons.append(
            f"{len(sha_mismatches)} artifact(s) failed SHA-256 verification (first: {sha_mismatches[0]['id']})"
        )

    return _result(
        question_id="GQ-DQ-B",
        probe_id="git-byte-boundary",
        focus_area="bedrock-checks",
        metric="max_tracked_git_blob_bytes_and_sha256_verification_rate",
        exit_code=0 if not reasons else 1,
        measured={
            "tracked_blobs_checked": len(blobs),
            "max_blob_bytes": max_blob_bytes,
            "max_blob_path": max_blob_path,
            "oversized_blobs": oversized,
            "sha256_artifacts_checked": sha_checked,
            "sha256_match_rate": sha_rate,
            "sha256_mismatches": sha_mismatches,
        },
        thresholds=thresholds,
        reasons=reasons,
        t0=t0,
    )


# ---------------------------------------------------------------------------
# 3. GQ-DQ-C — Bedrock Checks: Claim & count re-derivation from named sources
# ---------------------------------------------------------------------------


def probe_claim_rederivation(
    *,
    root: Path = ROOT,
    input_path: Path | str | None = None,
) -> dict[str, Any]:
    t0 = time.perf_counter()
    cfg, err = _load_optional_input(input_path)
    thresholds = {"min_exact_match_rate": 1.0, "max_mismatched_claims": 0}
    if err:
        return _result(
            question_id="GQ-DQ-C",
            probe_id="claim-rederivation",
            focus_area="bedrock-checks",
            metric="claim_source_rederivation_exact_match_rate",
            exit_code=2,
            measured={},
            thresholds=thresholds,
            reasons=[err],
            t0=t0,
        )

    checks: list[dict[str, Any]] = []

    if cfg is not None:
        if not isinstance(cfg, dict) or not isinstance(cfg.get("claims"), list) or not cfg["claims"]:
            return _result(
                question_id="GQ-DQ-C",
                probe_id="claim-rederivation",
                focus_area="bedrock-checks",
                metric="claim_source_rederivation_exact_match_rate",
                exit_code=2,
                measured={},
                thresholds=thresholds,
                reasons=["input must be a JSON object with non-empty 'claims' array"],
                t0=t0,
            )
        for idx, claim in enumerate(cfg["claims"]):
            if not isinstance(claim, dict) or not isinstance(claim.get("name"), str) or not isinstance(claim.get("source_path"), str):
                return _result(
                    question_id="GQ-DQ-C",
                    probe_id="claim-rederivation",
                    focus_area="bedrock-checks",
                    metric="claim_source_rederivation_exact_match_rate",
                    exit_code=2,
                    measured={},
                    thresholds=thresholds,
                    reasons=[f"claims[{idx}] requires string name and source_path"],
                    t0=t0,
                )
            src = Path(claim["source_path"])
            if not src.is_absolute():
                src = root / src
            if not src.is_file():
                return _result(
                    question_id="GQ-DQ-C",
                    probe_id="claim-rederivation",
                    focus_area="bedrock-checks",
                    metric="claim_source_rederivation_exact_match_rate",
                    exit_code=2,
                    measured={},
                    thresholds=thresholds,
                    reasons=[f"claim {claim['name']!r}: named source missing ({claim['source_path']})"],
                    t0=t0,
                )
            kind = claim.get("kind", "json_len")
            try:
                if kind == "jsonl_lines":
                    derived = sum(1 for ln in src.read_text(encoding="utf-8").splitlines() if ln.strip())
                elif kind == "json_len":
                    data = json.loads(src.read_text(encoding="utf-8"))
                    key = claim.get("key")
                    target = data[key] if key else data
                    derived = len(target)
                elif kind == "json_field":
                    data = json.loads(src.read_text(encoding="utf-8"))
                    derived = data[claim["key"]]
                else:
                    return _result(
                        question_id="GQ-DQ-C",
                        probe_id="claim-rederivation",
                        focus_area="bedrock-checks",
                        metric="claim_source_rederivation_exact_match_rate",
                        exit_code=2,
                        measured={},
                        thresholds=thresholds,
                        reasons=[f"claims[{idx}]: unknown kind {kind!r}"],
                        t0=t0,
                    )
            except (OSError, ValueError, KeyError, TypeError) as exc:
                return _result(
                    question_id="GQ-DQ-C",
                    probe_id="claim-rederivation",
                    focus_area="bedrock-checks",
                    metric="claim_source_rederivation_exact_match_rate",
                    exit_code=2,
                    measured={},
                    thresholds=thresholds,
                    reasons=[f"claim {claim['name']!r}: cannot re-derive from source ({exc})"],
                    t0=t0,
                )
            reported = claim.get("reported")
            checks.append(
                {
                    "name": claim["name"],
                    "source": claim["source_path"],
                    "reported": reported,
                    "derived": derived,
                    "matched": reported == derived,
                }
            )
    else:
        # Live repo re-derivation across God Questions shelf + canonical index + executable falsifiers
        gq_dir = root / "catalogs" / "god-questions"
        required_files = [
            gq_dir / "manifest.json",
            gq_dir / "tier-0-crown-12.json",
            gq_dir / "tier-2-pointers.json",
            gq_dir / "canonical-index.json",
            gq_dir / "executable-falsifiers.json",
        ]
        for req in required_files:
            if not req.is_file():
                return _result(
                    question_id="GQ-DQ-C",
                    probe_id="claim-rederivation",
                    focus_area="bedrock-checks",
                    metric="claim_source_rederivation_exact_match_rate",
                    exit_code=2,
                    measured={},
                    thresholds=thresholds,
                    reasons=[f"required source file missing: {req.relative_to(root).as_posix()}"],
                    t0=t0,
                )
        try:
            manifest = json.loads((gq_dir / "manifest.json").read_text(encoding="utf-8"))
            crown = json.loads((gq_dir / "tier-0-crown-12.json").read_text(encoding="utf-8"))["questions"]
            tier2 = json.loads((gq_dir / "tier-2-pointers.json").read_text(encoding="utf-8"))["experiments"]
            canonical = json.loads((gq_dir / "canonical-index.json").read_text(encoding="utf-8"))["records"]
            falsifiers_doc = json.loads((gq_dir / "executable-falsifiers.json").read_text(encoding="utf-8"))["probes"]
            tier1_ids: set[str] = set()
            for p in sorted((gq_dir / "tier-1").glob("*.jsonl")):
                for ln in p.read_text(encoding="utf-8").splitlines():
                    if ln.strip():
                        tier1_ids.add(str(json.loads(ln)["id"]))
        except (OSError, ValueError, KeyError) as exc:
            return _result(
                question_id="GQ-DQ-C",
                probe_id="claim-rederivation",
                focus_area="bedrock-checks",
                metric="claim_source_rederivation_exact_match_rate",
                exit_code=2,
                measured={},
                thresholds=thresholds,
                reasons=[f"failed to read shelf sources: {exc}"],
                t0=t0,
            )

        canonical_by_id = {str(r["id"]): r for r in canonical}
        expected_shelf_ids = {str(q["id"]) for q in crown} | tier1_ids | {str(e["id"]) for e in tier2}
        missing_shelf = len(expected_shelf_ids - set(canonical_by_id))
        bound_probes = sum(
            1
            for pr in falsifiers_doc
            if pr["question_id"] in canonical_by_id
            and isinstance(canonical_by_id[pr["question_id"]].get("executable_falsifier"), dict)
            and canonical_by_id[pr["question_id"]]["executable_falsifier"].get("probe_id") == pr["probe_id"]
        )
        checks = [
            {
                "name": "tier_0_crown_count",
                "source": "catalogs/god-questions/tier-0-crown-12.json",
                "reported": 12,
                "derived": len(crown),
                "matched": len(crown) == 12,
            },
            {
                "name": "manifest_entries_matches_tier0_plus_tier1",
                "source": "catalogs/god-questions/manifest.json",
                "reported": manifest["entries"],
                "derived": len(crown) + len(tier1_ids),
                "matched": manifest["entries"] == len(crown) + len(tier1_ids),
            },
            {
                "name": "canonical_index_missing_shelf_records",
                "source": "catalogs/god-questions/canonical-index.json",
                "reported": 0,
                "derived": missing_shelf,
                "matched": missing_shelf == 0,
            },
            {
                "name": "executable_falsifiers_bound_in_canonical_index",
                "source": "catalogs/god-questions/executable-falsifiers.json",
                "reported": len(falsifiers_doc),
                "derived": bound_probes,
                "matched": bound_probes == len(falsifiers_doc),
            },
        ]

    mismatched = [c for c in checks if not c["matched"]]
    match_rate = round((len(checks) - len(mismatched)) / len(checks), 4) if checks else 0.0
    reasons = [
        f"claim {c['name']!r} drift: reported={c['reported']!r} vs derived={c['derived']!r} ({c['source']})"
        for c in mismatched
    ]
    return _result(
        question_id="GQ-DQ-C",
        probe_id="claim-rederivation",
        focus_area="bedrock-checks",
        metric="claim_source_rederivation_exact_match_rate",
        exit_code=0 if not reasons else 1,
        measured={
            "claims_checked": len(checks),
            "claims_matched": len(checks) - len(mismatched),
            "mismatched_claims": len(mismatched),
            "exact_match_rate": match_rate,
            "details": checks,
        },
        thresholds=thresholds,
        reasons=reasons,
        t0=t0,
    )


# ---------------------------------------------------------------------------
# 4. GQ-B07-006 — Bedrock Checks: Fail-fast p_fail/latency_ms gate scheduler
# ---------------------------------------------------------------------------


def _default_failing_commits() -> list[dict[str, Any]]:
    """Deterministic 60-commit failing patch corpus with shifting failure distributions.

    Models a realistic Bedrock gate suite where ~93% of broken patches fail fast/medium gates
    (schema-lint, incremental typecheck, unit-core, integration-db) with a mid-corpus regime
    shift, while ~7% fail exclusively on the slow e2e-browser gate.
    """
    commits: list[dict[str, Any]] = []
    for i in range(60):
        regime_b = i >= 30
        schema_fail = (i % 3 == 0) if not regime_b else (i % 6 == 0)
        typecheck_fail = (i % 4 == 1) if not regime_b else (i % 2 == 0)
        unit_fail = (i % 5 == 2) or (regime_b and i % 3 == 1)
        integration_fail = (i % 7 == 3) or (not (schema_fail or typecheck_fail or unit_fail) and i % 17 != 0)
        e2e_fail = not (schema_fail or typecheck_fail or unit_fail or integration_fail)
        commits.append(
            {
                "commit_id": f"c-{i:03d}",
                "gates": [
                    {"name": "e2e-browser", "latency_ms": 1800.0, "failed": e2e_fail},
                    {"name": "integration-db", "latency_ms": 600.0, "failed": integration_fail},
                    {"name": "unit-core", "latency_ms": 120.0, "failed": unit_fail},
                    {"name": "typecheck-inc", "latency_ms": 45.0, "failed": typecheck_fail},
                    {"name": "schema-lint", "latency_ms": 15.0, "failed": schema_fail},
                ],
            }
        )
    return commits


def _percentile(values: list[float], pct: float) -> float:
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, math.ceil((pct / 100.0) * len(ordered)) - 1))
    return round(ordered[idx], 3)


def probe_fail_fast_gate_scheduler(
    *,
    root: Path = ROOT,
    input_path: Path | str | None = None,
) -> dict[str, Any]:
    _ = root
    t0 = time.perf_counter()
    cfg, err = _load_optional_input(input_path)
    thresholds: dict[str, Any] = {
        "min_commits": 10,
        "min_red_recall": 1.0,
        "min_p90_reduction_pct": 20.0,
    }
    if err:
        return _result(
            question_id="GQ-B07-006",
            probe_id="fail-fast-gate-scheduler",
            focus_area="bedrock-checks",
            metric="p90_time_to_first_red_reduction_pct",
            exit_code=2,
            measured={},
            thresholds=thresholds,
            reasons=[err],
            t0=t0,
        )

    if cfg is None:
        commits = _default_failing_commits()
    else:
        if isinstance(cfg, dict):
            commits = cfg.get("commits")
            if "min_p90_reduction_pct" in cfg:
                thresholds["min_p90_reduction_pct"] = float(cfg["min_p90_reduction_pct"])
        elif isinstance(cfg, list):
            commits = cfg
        else:
            commits = None
        if not isinstance(commits, list):
            return _result(
                question_id="GQ-B07-006",
                probe_id="fail-fast-gate-scheduler",
                focus_area="bedrock-checks",
                metric="p90_time_to_first_red_reduction_pct",
                exit_code=2,
                measured={},
                thresholds=thresholds,
                reasons=["input must contain a 'commits' list"],
                t0=t0,
            )

    failing_commits: list[dict[str, Any]] = []
    for idx, c in enumerate(commits):
        if not isinstance(c, dict) or not isinstance(c.get("gates"), list) or not c["gates"]:
            return _result(
                question_id="GQ-B07-006",
                probe_id="fail-fast-gate-scheduler",
                focus_area="bedrock-checks",
                metric="p90_time_to_first_red_reduction_pct",
                exit_code=2,
                measured={},
                thresholds=thresholds,
                reasons=[f"commits[{idx}] missing non-empty gates list"],
                t0=t0,
            )
        has_red = False
        for g in c["gates"]:
            if (
                not isinstance(g, dict)
                or not isinstance(g.get("name"), str)
                or isinstance(g.get("latency_ms"), bool)
                or not isinstance(g.get("latency_ms"), (int, float))
                or g["latency_ms"] <= 0
                or not isinstance(g.get("failed"), bool)
            ):
                return _result(
                    question_id="GQ-B07-006",
                    probe_id="fail-fast-gate-scheduler",
                    focus_area="bedrock-checks",
                    metric="p90_time_to_first_red_reduction_pct",
                    exit_code=2,
                    measured={},
                    thresholds=thresholds,
                    reasons=[f"commits[{idx}] contains malformed gate object"],
                    t0=t0,
                )
            if g["failed"]:
                has_red = True
        if has_red:
            failing_commits.append(c)

    if len(failing_commits) < thresholds["min_commits"]:
        return _result(
            question_id="GQ-B07-006",
            probe_id="fail-fast-gate-scheduler",
            focus_area="bedrock-checks",
            metric="p90_time_to_first_red_reduction_pct",
            exit_code=2,
            measured={"failing_commits": len(failing_commits)},
            thresholds=thresholds,
            reasons=[f"only {len(failing_commits)} failing commit(s); need >= {thresholds['min_commits']}"],
            t0=t0,
        )

    # Discounted online Smith-rule bandit: score(g) = p_fail_hat(g) / latency_ms_hat(g)
    decay = 0.92
    stats: dict[str, dict[str, float]] = {}
    fixed_ttfr: list[float] = []
    bandit_ttfr: list[float] = []
    bandit_caught = 0

    for c in failing_commits:
        gates = c["gates"]
        # Fixed order time-to-first-red
        elapsed = 0.0
        for g in gates:
            elapsed += float(g["latency_ms"])
            if g["failed"]:
                break
        fixed_ttfr.append(elapsed)

        # Online bandit order: rank by (ewma_fails + 1) / (ewma_runs + 2) / ewma_latency
        def _rank_key(g: dict[str, Any]) -> tuple[float, float, str]:
            st = stats.get(g["name"])
            if st is None:
                p_hat = 0.5
                lat_hat = float(g["latency_ms"])
            else:
                p_hat = (st["fails"] + 1.0) / (st["runs"] + 2.0)
                lat_hat = max(0.1, st["lat_sum"] / max(1e-6, st["runs"]))
            return (-(p_hat / lat_hat), float(g["latency_ms"]), g["name"])

        ordered = sorted(gates, key=_rank_key)
        b_elapsed = 0.0
        found_red = False
        for g in ordered:
            b_elapsed += float(g["latency_ms"])
            st = stats.setdefault(g["name"], {"runs": 0.0, "fails": 0.0, "lat_sum": 0.0})
            st["runs"] = st["runs"] * decay + 1.0
            st["fails"] = st["fails"] * decay + (1.0 if g["failed"] else 0.0)
            st["lat_sum"] = st["lat_sum"] * decay + float(g["latency_ms"])
            if g["failed"]:
                found_red = True
                break
        if found_red:
            bandit_caught += 1
        bandit_ttfr.append(b_elapsed)

    fixed_p50 = _percentile(fixed_ttfr, 50)
    fixed_p90 = _percentile(fixed_ttfr, 90)
    bandit_p50 = _percentile(bandit_ttfr, 50)
    bandit_p90 = _percentile(bandit_ttfr, 90)
    p90_reduction_pct = round(((fixed_p90 - bandit_p90) / fixed_p90) * 100.0, 2) if fixed_p90 > 0 else 0.0
    red_recall = round(bandit_caught / len(failing_commits), 4)

    reasons: list[str] = []
    if red_recall < thresholds["min_red_recall"]:
        reasons.append(f"red recall {red_recall} < {thresholds['min_red_recall']}")
    if p90_reduction_pct < thresholds["min_p90_reduction_pct"]:
        reasons.append(
            f"p90 time-to-first-red reduction {p90_reduction_pct}% < {thresholds['min_p90_reduction_pct']}% "
            f"(fixed={fixed_p90}ms vs bandit={bandit_p90}ms)"
        )

    return _result(
        question_id="GQ-B07-006",
        probe_id="fail-fast-gate-scheduler",
        focus_area="bedrock-checks",
        metric="p90_time_to_first_red_reduction_pct",
        exit_code=0 if not reasons else 1,
        measured={
            "failing_commits": len(failing_commits),
            "red_recall": red_recall,
            "fixed_p50_ms": fixed_p50,
            "fixed_p90_ms": fixed_p90,
            "bandit_p50_ms": bandit_p50,
            "bandit_p90_ms": bandit_p90,
            "p90_reduction_pct": p90_reduction_pct,
        },
        thresholds=thresholds,
        reasons=reasons,
        t0=t0,
    )


# ---------------------------------------------------------------------------
# 5. MGQ-231 — Agency OS Reliability: Cryptographic Reality Ledger
# ---------------------------------------------------------------------------


def _sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _merkle_root(leaves: list[str]) -> str:
    if not leaves:
        return _sha256_hex(b"")
    level = list(leaves)
    while len(level) > 1:
        if len(level) % 2 == 1:
            level.append(level[-1])
        nxt: list[str] = []
        for i in range(0, len(level), 2):
            nxt.append(_sha256_hex((level[i] + ":" + level[i + 1]).encode("utf-8")))
        level = nxt
    return level[0]


def _event_canonical_bytes(ev: dict[str, Any]) -> bytes:
    core = {
        "seq": ev["seq"],
        "event_id": ev["event_id"],
        "kind": ev["kind"],
        "ts_epoch": ev["ts_epoch"],
        "expires_epoch": ev["expires_epoch"],
        "key_id": ev["key_id"],
        "prev_hash": ev["prev_hash"],
        "payload": ev["payload"],
    }
    return json.dumps(core, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _sign_event(canonical_bytes: bytes, key_material: str) -> str:
    return hmac.new(key_material.encode("utf-8"), canonical_bytes, hashlib.sha256).hexdigest()


def _build_default_reality_ledger(n_events: int = 500) -> dict[str, Any]:
    kinds = ("deploy", "db_migration", "invoice", "backup_restore", "security_scan")
    keys = {
        "k-epoch-1": "synthetic-offline-test-key-epoch-1",
        "k-epoch-2": "synthetic-offline-test-key-epoch-2",
        "k-revoked": "synthetic-offline-test-key-revoked",
    }
    base_ts = 1_790_000_000
    events: list[dict[str, Any]] = []
    prev_hash = "0" * 64
    for seq in range(n_events):
        key_id = "k-epoch-1" if seq < 250 else "k-epoch-2"
        ev: dict[str, Any] = {
            "seq": seq,
            "event_id": f"ev-{seq:04d}",
            "kind": kinds[seq % len(kinds)],
            "ts_epoch": base_ts + seq * 60,
            "expires_epoch": base_ts + n_events * 60 + 86400,
            "key_id": key_id,
            "prev_hash": prev_hash,
            "payload": {"tenant": f"tenant-{(seq % 10) + 1:02d}", "revision": seq + 1},
        }
        cbytes = _event_canonical_bytes(ev)
        ev["signature"] = _sign_event(cbytes, keys[key_id])
        ev["receipt_hash"] = _sha256_hex(cbytes + b":" + ev["signature"].encode("utf-8"))
        prev_hash = ev["receipt_hash"]
        events.append(ev)

    return {
        "key_rotation_policy": {"max_events_per_key": 250, "grace_window_sec": 3600},
        "keys": keys,
        "revoked_keys": ["k-revoked"],
        "now_epoch": base_ts + n_events * 60 + 100,
        "events": events,
        "merkle_root": _merkle_root([e["receipt_hash"] for e in events]),
    }


def _verify_reality_ledger_once(ledger: dict[str, Any]) -> list[str]:
    errs: list[str] = []
    keys = ledger.get("keys", {})
    revoked = set(ledger.get("revoked_keys", []))
    policy = ledger.get("key_rotation_policy", {})
    max_per_key = int(policy.get("max_events_per_key", 0))
    now_epoch = int(ledger.get("now_epoch", 0))
    events = ledger.get("events", [])
    expected_root = ledger.get("merkle_root", "")

    prev_hash = "0" * 64
    seen_ids: set[str] = set()
    key_counts: dict[str, int] = {}
    leaves: list[str] = []

    for idx, ev in enumerate(events):
        if ev.get("seq") != idx:
            errs.append(f"seq mismatch at {idx}: got {ev.get('seq')}")
            break
        eid = ev.get("event_id")
        if eid in seen_ids:
            errs.append(f"duplicate event_id {eid}")
            break
        seen_ids.add(eid)
        if ev.get("prev_hash") != prev_hash:
            errs.append(f"broken hash chain at {eid}")
            break
        kid = ev.get("key_id")
        if kid in revoked:
            errs.append(f"revoked key {kid} used at {eid}")
            break
        if kid not in keys:
            errs.append(f"unknown key {kid} at {eid}")
            break
        key_counts[kid] = key_counts.get(kid, 0) + 1
        if max_per_key > 0 and key_counts[kid] > max_per_key:
            errs.append(f"key {kid} exceeded rotation cap {max_per_key} at {eid}")
            break
        if int(ev.get("expires_epoch", 0)) < now_epoch:
            errs.append(f"expired receipt at {eid}")
            break
        cbytes = _event_canonical_bytes(ev)
        expected_sig = _sign_event(cbytes, keys[kid])
        if not hmac.compare_digest(str(ev.get("signature", "")), expected_sig):
            errs.append(f"invalid signature at {eid}")
            break
        expected_hash = _sha256_hex(cbytes + b":" + expected_sig.encode("utf-8"))
        if ev.get("receipt_hash") != expected_hash:
            errs.append(f"receipt hash mismatch at {eid}")
            break
        prev_hash = expected_hash
        leaves.append(expected_hash)

    if not errs and _merkle_root(leaves) != expected_root:
        errs.append("merkle_root mismatch")
    return errs


def _plant_10_ledger_tampers(base: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    tampers: list[tuple[str, dict[str, Any]]] = []
    n = len(base["events"])
    keys = base["keys"]

    def _clone() -> dict[str, Any]:
        return json.loads(json.dumps(base))

    # 1. Historical payload edit
    t1 = _clone()
    t1["events"][17]["payload"]["revision"] = 999999
    tampers.append(("payload-edit", t1))

    # 2. Broken prev_hash link
    t2 = _clone()
    t2["events"][42]["prev_hash"] = "f" * 64
    tampers.append(("broken-prev-hash", t2))

    # 3. Forged signature
    t3 = _clone()
    t3["events"][99]["signature"] = "0" * 64
    tampers.append(("forged-signature", t3))

    # 4. Tampered receipt_hash leaf
    t4 = _clone()
    t4["events"][123]["receipt_hash"] = "a" * 64
    tampers.append(("tampered-receipt-hash", t4))

    # 5. Revoked key signing (re-hashed, still must fail offline revocation check)
    t5 = _clone()
    ev5 = t5["events"][200]
    ev5["key_id"] = "k-revoked"
    c5 = _event_canonical_bytes(ev5)
    ev5["signature"] = _sign_event(c5, keys["k-revoked"])
    ev5["receipt_hash"] = _sha256_hex(c5 + b":" + ev5["signature"].encode("utf-8"))
    tampers.append(("revoked-key-receipt", t5))

    # 6. Expired receipt timestamp
    t6 = _clone()
    ev6 = t6["events"][250 % n]
    ev6["expires_epoch"] = t6["now_epoch"] - 10
    c6 = _event_canonical_bytes(ev6)
    ev6["signature"] = _sign_event(c6, keys[ev6["key_id"]])
    ev6["receipt_hash"] = _sha256_hex(c6 + b":" + ev6["signature"].encode("utf-8"))
    tampers.append(("expired-receipt", t6))

    # 7. Sequence gap
    t7 = _clone()
    t7["events"][300 % n]["seq"] = 999
    tampers.append(("sequence-gap", t7))

    # 8. Key rotation cap violation (re-sign 251st event with k-epoch-1)
    t8 = _clone()
    ev8 = t8["events"][min(250, n - 1)]
    ev8["key_id"] = "k-epoch-1"
    c8 = _event_canonical_bytes(ev8)
    ev8["signature"] = _sign_event(c8, keys["k-epoch-1"])
    ev8["receipt_hash"] = _sha256_hex(c8 + b":" + ev8["signature"].encode("utf-8"))
    tampers.append(("key-rotation-overflow", t8))

    # 9. Duplicate event_id
    t9 = _clone()
    t9["events"][min(350, n - 1)]["event_id"] = t9["events"][0]["event_id"]
    tampers.append(("duplicate-event-id", t9))

    # 10. Merkle root tampering
    t10 = _clone()
    t10["merkle_root"] = "b" * 64
    tampers.append(("merkle-root-tamper", t10))

    return tampers


def probe_cryptographic_reality_ledger(
    *,
    root: Path = ROOT,
    input_path: Path | str | None = None,
) -> dict[str, Any]:
    _ = root
    t0 = time.perf_counter()
    cfg, err = _load_optional_input(input_path)
    thresholds: dict[str, Any] = {
        "min_events": 10,
        "min_tamper_detection_rate": 1.0,
        "max_verify_ms": 50.0,
        "require_key_rotation_policy": True,
    }
    if err:
        return _result(
            question_id="MGQ-231",
            probe_id="cryptographic-reality-ledger",
            focus_area="agency-os-reliability",
            metric="offline_merkle_verify_ms_and_tamper_detection_rate",
            exit_code=2,
            measured={},
            thresholds=thresholds,
            reasons=[err],
            t0=t0,
        )

    if cfg is None:
        ledger = _build_default_reality_ledger(500)
        run_planted_tampers = True
    else:
        if not isinstance(cfg, dict):
            return _result(
                question_id="MGQ-231",
                probe_id="cryptographic-reality-ledger",
                focus_area="agency-os-reliability",
                metric="offline_merkle_verify_ms_and_tamper_detection_rate",
                exit_code=2,
                measured={},
                thresholds=thresholds,
                reasons=["ledger input must be a JSON object"],
                t0=t0,
            )
        if "max_verify_ms" in cfg:
            thresholds["max_verify_ms"] = float(cfg["max_verify_ms"])
        ledger = cfg
        run_planted_tampers = bool(cfg.get("run_planted_tampers", False))

    policy = ledger.get("key_rotation_policy")
    if (
        not isinstance(policy, dict)
        or isinstance(policy.get("max_events_per_key"), bool)
        or not isinstance(policy.get("max_events_per_key"), int)
        or policy["max_events_per_key"] < 1
    ):
        return _result(
            question_id="MGQ-231",
            probe_id="cryptographic-reality-ledger",
            focus_area="agency-os-reliability",
            metric="offline_merkle_verify_ms_and_tamper_detection_rate",
            exit_code=2,
            measured={},
            thresholds=thresholds,
            reasons=["key_rotation_policy with positive max_events_per_key is undefined"],
            t0=t0,
        )

    events = ledger.get("events")
    if not isinstance(events, list) or len(events) < thresholds["min_events"]:
        return _result(
            question_id="MGQ-231",
            probe_id="cryptographic-reality-ledger",
            focus_area="agency-os-reliability",
            metric="offline_merkle_verify_ms_and_tamper_detection_rate",
            exit_code=2,
            measured={"events": len(events) if isinstance(events, list) else 0},
            thresholds=thresholds,
            reasons=[f"ledger must contain >= {thresholds['min_events']} events"],
            t0=t0,
        )

    tv0 = time.perf_counter()
    intact_errs = _verify_reality_ledger_once(ledger)
    verify_ms = round((time.perf_counter() - tv0) * 1000.0, 3)

    tampers_caught = 0
    tampers_total = 0
    escaped_tampers: list[str] = []
    if run_planted_tampers:
        tampers = _plant_10_ledger_tampers(ledger)
        tampers_total = len(tampers)
        for label, mutated in tampers:
            if _verify_reality_ledger_once(mutated):
                tampers_caught += 1
            else:
                escaped_tampers.append(label)

    tamper_rate = round(tampers_caught / tampers_total, 4) if tampers_total else 1.0
    reasons: list[str] = []
    if intact_errs:
        reasons.append(f"intact ledger failed offline verification: {intact_errs[0]}")
    if escaped_tampers:
        reasons.append(f"escaped planted tampers: {', '.join(escaped_tampers)}")
    if verify_ms >= thresholds["max_verify_ms"]:
        reasons.append(f"offline verification latency {verify_ms}ms >= {thresholds['max_verify_ms']}ms")

    return _result(
        question_id="MGQ-231",
        probe_id="cryptographic-reality-ledger",
        focus_area="agency-os-reliability",
        metric="offline_merkle_verify_ms_and_tamper_detection_rate",
        exit_code=0 if not reasons else 1,
        measured={
            "events_verified": len(events),
            "intact_verified": len(intact_errs) == 0,
            "verify_ms": verify_ms,
            "tampers_total": tampers_total,
            "tampers_caught": tampers_caught,
            "tamper_detection_rate": tamper_rate,
            "escaped_tampers": escaped_tampers,
        },
        thresholds=thresholds,
        reasons=reasons,
        t0=t0,
    )


# ---------------------------------------------------------------------------
# 6. GQ-B01-044 — Agency OS Reliability: Ledger/Webhook/Cache arbitration
# ---------------------------------------------------------------------------

VALID_TRANSITIONS: dict[str, set[str]] = {
    "pending": {"authorized", "settled", "failed"},
    "authorized": {"settled", "voided", "failed"},
    "settled": {"refunded"},
    "failed": set(),
    "voided": set(),
    "refunded": set(),
}


def arbitrate_payment_pair(pair: dict[str, Any]) -> str:
    """Deterministic single-authority reconciler for (ledger, webhook, cache) state tuples."""
    ledger = pair["ledger"]
    webhook = pair["webhook"]
    cache = pair["cache"]

    # Hard contradiction checks first — never silently overwrite conflicting money/terminal state.
    if ledger["currency"] != webhook["currency"]:
        return "quarantine"
    if ledger["idempotency_key"] == webhook["idempotency_key"]:
        if ledger["amount_cents"] != webhook["amount_cents"]:
            return "quarantine"
        if ledger["status"] == webhook["status"]:
            if cache["version"] < ledger["version"] or cache["status"] != ledger["status"]:
                return "auto-resolve-cache"
            return "auto-noop-duplicate"
        # Same idempotency key with conflicting terminal states
        if webhook["status"] not in VALID_TRANSITIONS.get(ledger["status"], set()):
            return "quarantine"

    if ledger["amount_cents"] != webhook["amount_cents"]:
        return "quarantine"

    if webhook["version"] > ledger["version"]:
        if webhook["status"] in VALID_TRANSITIONS.get(ledger["status"], set()):
            return "auto-advance-webhook"
        return "quarantine"

    if webhook["version"] == ledger["version"] and webhook["status"] != ledger["status"]:
        return "quarantine"

    if cache["version"] < ledger["version"] or cache["status"] != ledger["status"]:
        return "auto-resolve-cache"

    return "auto-noop-duplicate"


def _default_arbitration_pairs() -> list[dict[str, Any]]:
    pairs: list[dict[str, Any]] = []
    for i in range(100):
        mod = i % 4
        amt = 10000 + i * 250
        ikey = f"ik-{i:04d}"
        if mod == 0:
            # Stale cache behind authoritative ledger
            pairs.append(
                {
                    "id": f"pair-{i:03d}",
                    "ledger": {"idempotency_key": ikey, "version": 3, "status": "settled", "amount_cents": amt, "currency": "USD"},
                    "webhook": {"idempotency_key": ikey, "version": 3, "status": "settled", "amount_cents": amt, "currency": "USD"},
                    "cache": {"version": 1, "status": "pending"},
                    "expected": "auto-resolve-cache",
                    "is_true_contradiction": False,
                }
            )
        elif mod == 1:
            # Exact duplicate webhook replay
            pairs.append(
                {
                    "id": f"pair-{i:03d}",
                    "ledger": {"idempotency_key": ikey, "version": 2, "status": "settled", "amount_cents": amt, "currency": "USD"},
                    "webhook": {"idempotency_key": ikey, "version": 2, "status": "settled", "amount_cents": amt, "currency": "USD"},
                    "cache": {"version": 2, "status": "settled"},
                    "expected": "auto-noop-duplicate",
                    "is_true_contradiction": False,
                }
            )
        elif mod == 2:
            # Valid causal advance from out-of-order webhook
            pairs.append(
                {
                    "id": f"pair-{i:03d}",
                    "ledger": {"idempotency_key": ikey, "version": 1, "status": "pending", "amount_cents": amt, "currency": "USD"},
                    "webhook": {"idempotency_key": f"ik-next-{i:04d}", "version": 2, "status": "settled", "amount_cents": amt, "currency": "USD"},
                    "cache": {"version": 1, "status": "pending"},
                    "expected": "auto-advance-webhook",
                    "is_true_contradiction": False,
                }
            )
        else:
            # True contradiction: amount mismatch or illegal terminal-state split-brain
            if (i // 4) % 2 == 0:
                pairs.append(
                    {
                        "id": f"pair-{i:03d}",
                        "ledger": {"idempotency_key": ikey, "version": 2, "status": "settled", "amount_cents": amt, "currency": "USD"},
                        "webhook": {"idempotency_key": ikey, "version": 2, "status": "settled", "amount_cents": amt + 500, "currency": "USD"},
                        "cache": {"version": 2, "status": "settled"},
                        "expected": "quarantine",
                        "is_true_contradiction": True,
                    }
                )
            else:
                pairs.append(
                    {
                        "id": f"pair-{i:03d}",
                        "ledger": {"idempotency_key": ikey, "version": 3, "status": "refunded", "amount_cents": amt, "currency": "USD"},
                        "webhook": {"idempotency_key": f"ik-conflict-{i:04d}", "version": 4, "status": "authorized", "amount_cents": amt, "currency": "USD"},
                        "cache": {"version": 3, "status": "refunded"},
                        "expected": "quarantine",
                        "is_true_contradiction": True,
                    }
                )
    return pairs


def probe_ledger_webhook_arbitration(
    *,
    root: Path = ROOT,
    input_path: Path | str | None = None,
) -> dict[str, Any]:
    _ = root
    t0 = time.perf_counter()
    cfg, err = _load_optional_input(input_path)
    thresholds: dict[str, Any] = {
        "min_pairs": 10,
        "max_silent_corruptions": 0,
        "min_exact_accuracy": 0.95,
    }
    if err:
        return _result(
            question_id="GQ-B01-044",
            probe_id="ledger-webhook-arbitration",
            focus_area="agency-os-reliability",
            metric="contradiction_quarantine_precision_and_exact_arbitration_accuracy",
            exit_code=2,
            measured={},
            thresholds=thresholds,
            reasons=[err],
            t0=t0,
        )

    decision_override: dict[str, str] = {}
    if cfg is None:
        pairs = _default_arbitration_pairs()
    else:
        if not isinstance(cfg, dict) or not isinstance(cfg.get("pairs"), list):
            return _result(
                question_id="GQ-B01-044",
                probe_id="ledger-webhook-arbitration",
                focus_area="agency-os-reliability",
                metric="contradiction_quarantine_precision_and_exact_arbitration_accuracy",
                exit_code=2,
                measured={},
                thresholds=thresholds,
                reasons=["input must be a JSON object with a 'pairs' array"],
                t0=t0,
            )
        pairs = cfg["pairs"]
        if isinstance(cfg.get("decision_override"), dict):
            decision_override = {str(k): str(v) for k, v in cfg["decision_override"].items()}

    if len(pairs) < thresholds["min_pairs"]:
        return _result(
            question_id="GQ-B01-044",
            probe_id="ledger-webhook-arbitration",
            focus_area="agency-os-reliability",
            metric="contradiction_quarantine_precision_and_exact_arbitration_accuracy",
            exit_code=2,
            measured={"pairs": len(pairs)},
            thresholds=thresholds,
            reasons=[f"only {len(pairs)} pair(s); need >= {thresholds['min_pairs']}"],
            t0=t0,
        )

    exact = 0
    silent_corruptions = 0
    true_contradictions = 0
    quarantined_contradictions = 0

    for idx, pair in enumerate(pairs):
        if (
            not isinstance(pair, dict)
            or not isinstance(pair.get("ledger"), dict)
            or not isinstance(pair.get("webhook"), dict)
            or not isinstance(pair.get("cache"), dict)
            or not isinstance(pair.get("expected"), str)
        ):
            return _result(
                question_id="GQ-B01-044",
                probe_id="ledger-webhook-arbitration",
                focus_area="agency-os-reliability",
                metric="contradiction_quarantine_precision_and_exact_arbitration_accuracy",
                exit_code=2,
                measured={},
                thresholds=thresholds,
                reasons=[f"pairs[{idx}] missing ledger/webhook/cache/expected fields"],
                t0=t0,
            )
        pid = str(pair.get("id", f"pair-{idx}"))
        try:
            decision = decision_override.get(pid) or arbitrate_payment_pair(pair)
        except KeyError as exc:
            return _result(
                question_id="GQ-B01-044",
                probe_id="ledger-webhook-arbitration",
                focus_area="agency-os-reliability",
                metric="contradiction_quarantine_precision_and_exact_arbitration_accuracy",
                exit_code=2,
                measured={},
                thresholds=thresholds,
                reasons=[f"pairs[{idx}] missing key {exc}"],
                t0=t0,
            )
        if decision == pair["expected"]:
            exact += 1
        is_contra = bool(pair.get("is_true_contradiction", pair["expected"] == "quarantine"))
        if is_contra:
            true_contradictions += 1
            if decision == "quarantine":
                quarantined_contradictions += 1
            else:
                silent_corruptions += 1

    accuracy = round(exact / len(pairs), 4)
    quarantine_recall = round(quarantined_contradictions / true_contradictions, 4) if true_contradictions else 1.0
    reasons: list[str] = []
    if silent_corruptions > thresholds["max_silent_corruptions"]:
        reasons.append(f"{silent_corruptions} true contradiction(s) suffered silent overwrite instead of quarantine")
    if accuracy < thresholds["min_exact_accuracy"]:
        reasons.append(f"exact arbitration accuracy {accuracy} < {thresholds['min_exact_accuracy']}")

    return _result(
        question_id="GQ-B01-044",
        probe_id="ledger-webhook-arbitration",
        focus_area="agency-os-reliability",
        metric="contradiction_quarantine_precision_and_exact_arbitration_accuracy",
        exit_code=0 if not reasons else 1,
        measured={
            "pairs_total": len(pairs),
            "exact_matches": exact,
            "exact_accuracy": accuracy,
            "true_contradictions": true_contradictions,
            "quarantined_contradictions": quarantined_contradictions,
            "quarantine_recall": quarantine_recall,
            "silent_corruptions": silent_corruptions,
        },
        thresholds=thresholds,
        reasons=reasons,
        t0=t0,
    )


# ---------------------------------------------------------------------------
# 7. GQ-B01-038 — Agency OS Reliability: Unified multi-resource tenant quota
# ---------------------------------------------------------------------------


def _default_tenant_quota_workload() -> dict[str, Any]:
    weights = {
        "isolate_ms": 0.5,
        "db_iops": 2.0,
        "storage_blocks": 1.0,
        "llm_tokens": 0.25,
    }
    tenants = {
        "tenant-burst": {"capacity": 500.0, "refill_per_sec": 200.0, "role": "noisy-neighbor"},
        "tenant-steady": {"capacity": 500.0, "refill_per_sec": 200.0, "role": "steady"},
    }
    events: list[dict[str, Any]] = []
    for tick in range(80):
        ts_ms = tick * 25.0
        # Steady tenant consumes 4 credits/25ms = 160 credits/s (< 200/s refill)
        events.append(
            {
                "ts_ms": ts_ms,
                "tenant": "tenant-steady",
                "isolate_ms": 2.0,
                "db_iops": 1.0,
                "storage_blocks": 0.0,
                "llm_tokens": 4.0,
            }
        )
        # Noisy neighbor stays quiet until t=500ms, then fires 120 credits per 25ms (4800/s burst)
        if ts_ms >= 500.0:
            events.append(
                {
                    "ts_ms": ts_ms,
                    "tenant": "tenant-burst",
                    "isolate_ms": 40.0,
                    "db_iops": 20.0,
                    "storage_blocks": 10.0,
                    "llm_tokens": 200.0,
                }
            )
    return {"weights": weights, "tenants": tenants, "events": events, "admission_mode": "enforced"}


def probe_tenant_quota_backpressure(
    *,
    root: Path = ROOT,
    input_path: Path | str | None = None,
) -> dict[str, Any]:
    _ = root
    t0 = time.perf_counter()
    cfg, err = _load_optional_input(input_path)
    thresholds: dict[str, Any] = {
        "max_enforcement_lag_ms": 250.0,
        "max_steady_tenant_false_rejections": 0,
        "max_post_breach_leaks": 0,
    }
    if err:
        return _result(
            question_id="GQ-B01-038",
            probe_id="tenant-quota-backpressure",
            focus_area="agency-os-reliability",
            metric="quota_enforcement_lag_ms_and_steady_tenant_isolation",
            exit_code=2,
            measured={},
            thresholds=thresholds,
            reasons=[err],
            t0=t0,
        )

    workload = _default_tenant_quota_workload() if cfg is None else cfg
    if not isinstance(workload, dict):
        return _result(
            question_id="GQ-B01-038",
            probe_id="tenant-quota-backpressure",
            focus_area="agency-os-reliability",
            metric="quota_enforcement_lag_ms_and_steady_tenant_isolation",
            exit_code=2,
            measured={},
            thresholds=thresholds,
            reasons=["workload must be a JSON object"],
            t0=t0,
        )
    weights = workload.get("weights")
    tenants = workload.get("tenants")
    events = workload.get("events")
    admission_mode = str(workload.get("admission_mode", "enforced"))
    required_resources = ("isolate_ms", "db_iops", "storage_blocks", "llm_tokens")

    if (
        not isinstance(weights, dict)
        or any(
            r not in weights
            or isinstance(weights[r], bool)
            or not isinstance(weights[r], (int, float))
            or weights[r] <= 0
            for r in required_resources
        )
    ):
        return _result(
            question_id="GQ-B01-038",
            probe_id="tenant-quota-backpressure",
            focus_area="agency-os-reliability",
            metric="quota_enforcement_lag_ms_and_steady_tenant_isolation",
            exit_code=2,
            measured={},
            thresholds=thresholds,
            reasons=["weights must map isolate_ms, db_iops, storage_blocks, llm_tokens to positive numbers"],
            t0=t0,
        )
    if not isinstance(tenants, dict) or not tenants or not isinstance(events, list) or not events:
        return _result(
            question_id="GQ-B01-038",
            probe_id="tenant-quota-backpressure",
            focus_area="agency-os-reliability",
            metric="quota_enforcement_lag_ms_and_steady_tenant_isolation",
            exit_code=2,
            measured={},
            thresholds=thresholds,
            reasons=["tenants and events must be non-empty"],
            t0=t0,
        )

    state: dict[str, dict[str, Any]] = {}
    for tid, spec in tenants.items():
        if not isinstance(spec, dict) or float(spec.get("capacity", 0)) <= 0:
            return _result(
                question_id="GQ-B01-038",
                probe_id="tenant-quota-backpressure",
                focus_area="agency-os-reliability",
                metric="quota_enforcement_lag_ms_and_steady_tenant_isolation",
                exit_code=2,
                measured={},
                thresholds=thresholds,
                reasons=[f"tenant {tid!r} must define positive capacity"],
                t0=t0,
            )
        state[tid] = {
            "tokens": float(spec["capacity"]),
            "capacity": float(spec["capacity"]),
            "refill_per_sec": float(spec.get("refill_per_sec", 0.0)),
            "role": str(spec.get("role", "steady")),
            "last_ts": 0.0,
            "first_breach_ts": None,
            "first_reject_ts": None,
            "admitted": 0,
            "rejected": 0,
            "post_breach_leaks": 0,
        }

    for ev in sorted(events, key=lambda e: float(e["ts_ms"])):
        tid = ev["tenant"]
        if tid not in state:
            continue
        st = state[tid]
        ts = float(ev["ts_ms"])
        dt_sec = max(0.0, (ts - st["last_ts"]) / 1000.0)
        st["tokens"] = min(st["capacity"], st["tokens"] + dt_sec * st["refill_per_sec"])
        st["last_ts"] = ts

        cost = sum(float(ev.get(r, 0.0)) * float(weights[r]) for r in required_resources)
        exceeds = cost > st["tokens"]
        if exceeds and st["first_breach_ts"] is None:
            st["first_breach_ts"] = ts

        if admission_mode == "disabled":
            # Simulates missing/broken backpressure -> admits past zero
            st["tokens"] -= cost
            st["admitted"] += 1
            if exceeds:
                st["post_breach_leaks"] += 1
        elif exceeds:
            st["rejected"] += 1
            if st["first_reject_ts"] is None:
                st["first_reject_ts"] = ts
        else:
            st["tokens"] -= cost
            st["admitted"] += 1

    max_lag_ms = 0.0
    unthrottled_breaches = 0
    post_breach_leaks = 0
    steady_false_rejections = 0

    for tid, st in state.items():
        post_breach_leaks += st["post_breach_leaks"]
        if st["role"] == "steady":
            steady_false_rejections += st["rejected"]
        if st["first_breach_ts"] is not None:
            if st["first_reject_ts"] is None:
                unthrottled_breaches += 1
            else:
                lag = st["first_reject_ts"] - st["first_breach_ts"]
                max_lag_ms = max(max_lag_ms, lag)

    reasons: list[str] = []
    if unthrottled_breaches > 0:
        reasons.append(f"{unthrottled_breaches} tenant budget breach(es) never triggered admission cutoff")
    if post_breach_leaks > thresholds["max_post_breach_leaks"]:
        reasons.append(f"{post_breach_leaks} request(s) leaked past tenant credit budget")
    if max_lag_ms > thresholds["max_enforcement_lag_ms"]:
        reasons.append(f"quota enforcement lag {max_lag_ms}ms > {thresholds['max_enforcement_lag_ms']}ms")
    if steady_false_rejections > thresholds["max_steady_tenant_false_rejections"]:
        reasons.append(f"well-behaved tenant suffered {steady_false_rejections} false rejection(s)")

    return _result(
        question_id="GQ-B01-038",
        probe_id="tenant-quota-backpressure",
        focus_area="agency-os-reliability",
        metric="quota_enforcement_lag_ms_and_steady_tenant_isolation",
        exit_code=0 if not reasons else 1,
        measured={
            "enforcement_lag_ms": round(max_lag_ms, 3),
            "unthrottled_breaches": unthrottled_breaches,
            "post_breach_leaks": post_breach_leaks,
            "steady_tenant_false_rejections": steady_false_rejections,
            "per_tenant": {
                tid: {"admitted": st["admitted"], "rejected": st["rejected"], "role": st["role"]}
                for tid, st in state.items()
            },
        },
        thresholds=thresholds,
        reasons=reasons,
        t0=t0,
    )


# ---------------------------------------------------------------------------
# 8. GQ-B05-020 — Compute/Token Scaling: CI zero-sum Turn-0 token cap
# ---------------------------------------------------------------------------


def _eval_zero_sum_pr(
    cap_tokens: int,
    baseline_surfaces: dict[str, int],
    proposed_surfaces: dict[str, int],
) -> tuple[bool, int, int, int]:
    base_total = sum(int(v) for v in baseline_surfaces.values())
    prop_total = sum(int(v) for v in proposed_surfaces.values())
    net_delta = prop_total - base_total
    accepted = prop_total <= cap_tokens and net_delta <= 0
    return accepted, base_total, prop_total, net_delta


def probe_turn0_zero_sum_budget(
    *,
    root: Path = ROOT,
    input_path: Path | str | None = None,
) -> dict[str, Any]:
    t0 = time.perf_counter()
    cfg, err = _load_optional_input(input_path)
    thresholds: dict[str, Any] = {
        "max_boot_bytes": 4096,
        "max_boot_tokens": 1024,
        "max_net_token_delta": 0,
    }
    if err:
        return _result(
            question_id="GQ-B05-020",
            probe_id="turn0-zero-sum-budget",
            focus_area="compute-token-scaling",
            metric="turn0_boot_tokens_and_zero_sum_delta_enforcement",
            exit_code=2,
            measured={},
            thresholds=thresholds,
            reasons=[err],
            t0=t0,
        )

    boot_path = root / "AGENTS.md"
    if not boot_path.is_file():
        return _result(
            question_id="GQ-B05-020",
            probe_id="turn0-zero-sum-budget",
            focus_area="compute-token-scaling",
            metric="turn0_boot_tokens_and_zero_sum_delta_enforcement",
            exit_code=2,
            measured={},
            thresholds=thresholds,
            reasons=[f"boot surface file missing: {boot_path}"],
            t0=t0,
        )

    boot_bytes = len(boot_path.read_bytes())
    boot_tokens = math.ceil(boot_bytes / 4)
    reasons: list[str] = []

    if cfg is not None:
        if (
            not isinstance(cfg, dict)
            or not isinstance(cfg.get("baseline_surfaces"), dict)
            or not isinstance(cfg.get("proposed_surfaces"), dict)
        ):
            return _result(
                question_id="GQ-B05-020",
                probe_id="turn0-zero-sum-budget",
                focus_area="compute-token-scaling",
                metric="turn0_boot_tokens_and_zero_sum_delta_enforcement",
                exit_code=2,
                measured={},
                thresholds=thresholds,
                reasons=["input requires baseline_surfaces and proposed_surfaces dicts"],
                t0=t0,
            )
        cap_tokens = int(cfg.get("cap_tokens", thresholds["max_boot_tokens"]))
        thresholds["max_boot_tokens"] = cap_tokens
        accepted, base_total, prop_total, net_delta = _eval_zero_sum_pr(
            cap_tokens, cfg["baseline_surfaces"], cfg["proposed_surfaces"]
        )
        if prop_total > cap_tokens:
            reasons.append(f"proposed Turn-0 tokens {prop_total} exceed cap {cap_tokens}")
        if net_delta > thresholds["max_net_token_delta"]:
            reasons.append(
                f"uncompensated Turn-0 token growth (+{net_delta} tokens) without equal eviction offset"
            )
        return _result(
            question_id="GQ-B05-020",
            probe_id="turn0-zero-sum-budget",
            focus_area="compute-token-scaling",
            metric="turn0_boot_tokens_and_zero_sum_delta_enforcement",
            exit_code=0 if (accepted and not reasons) else 1,
            measured={
                "live_boot_bytes": boot_bytes,
                "live_boot_tokens_est": boot_tokens,
                "baseline_tokens": base_total,
                "proposed_tokens": prop_total,
                "net_token_delta": net_delta,
            },
            thresholds=thresholds,
            reasons=reasons,
            t0=t0,
        )

    # Default hybrid check: live repo AGENTS.md cap + deterministic zero-sum PR control checks
    if boot_bytes > thresholds["max_boot_bytes"]:
        reasons.append(f"live AGENTS.md is {boot_bytes} bytes (> {thresholds['max_boot_bytes']} byte cap)")
    if boot_tokens > thresholds["max_boot_tokens"]:
        reasons.append(f"live AGENTS.md estimated tokens {boot_tokens} > {thresholds['max_boot_tokens']}")

    baseline = {"agents_md": boot_tokens, "skill_stubs": 180, "tool_index": 120}
    cap = sum(baseline.values()) + 64
    balanced_pr = {"agents_md": boot_tokens - 25, "skill_stubs": 205, "tool_index": 120}
    bloat_pr = {"agents_md": boot_tokens, "skill_stubs": 230, "tool_index": 120}

    balanced_ok, _, _, balanced_delta = _eval_zero_sum_pr(cap, baseline, balanced_pr)
    bloat_ok, _, _, bloat_delta = _eval_zero_sum_pr(cap, baseline, bloat_pr)

    if not balanced_ok:
        reasons.append(f"zero-sum gate falsely rejected eviction-balanced PR (delta={balanced_delta})")
    if bloat_ok:
        reasons.append(f"zero-sum gate failed to reject uncompensated bloat PR (delta=+{bloat_delta})")

    return _result(
        question_id="GQ-B05-020",
        probe_id="turn0-zero-sum-budget",
        focus_area="compute-token-scaling",
        metric="turn0_boot_tokens_and_zero_sum_delta_enforcement",
        exit_code=0 if not reasons else 1,
        measured={
            "live_boot_bytes": boot_bytes,
            "live_boot_tokens_est": boot_tokens,
            "balanced_eviction_pr_accepted": balanced_ok,
            "uncompensated_bloat_pr_rejected": not bloat_ok,
        },
        thresholds=thresholds,
        reasons=reasons,
        t0=t0,
    )


# ---------------------------------------------------------------------------
# 9. GQ-B05-022 — Compute/Token Scaling: Output compression fidelity (100% recall)
# ---------------------------------------------------------------------------


def compress_command_output(raw_stdout: str, exit_code: int) -> dict[str, Any]:
    """Deterministic ANSI-stripper + passing-noise compactor preserving 100% failure signals & exit codes."""
    clean = ANSI_ESCAPE_RE.sub("", raw_stdout)
    lines = clean.splitlines()
    kept: list[str] = []
    suppressed = 0
    for idx, line in enumerate(lines):
        stripped = line.strip()
        if not stripped:
            suppressed += 1
            continue
        if CRITICAL_SIGNAL_RE.search(line):
            kept.append(line)
            continue
        if SPINNER_LINE_RE.match(line) or PASSING_NOISE_RE.match(line):
            suppressed += 1
            continue
        # Keep lines immediately following a critical error line (e.g. diff/frame detail)
        if idx > 0 and CRITICAL_SIGNAL_RE.search(lines[idx - 1]):
            kept.append(line)
            continue
        suppressed += 1

    header = f"[exit={exit_code} suppressed={suppressed}]"
    compressed = "\n".join([header, *kept]) if kept else header
    return {
        "exit_code": exit_code,
        "compressed": compressed,
        "raw_bytes": len(raw_stdout.encode("utf-8")),
        "compressed_bytes": len(compressed.encode("utf-8")),
    }


def _default_failure_fixtures() -> list[dict[str, Any]]:
    fixtures: list[dict[str, Any]] = []
    noise_block = "\n".join(
        [
            f"\x1b[32m✓\x1b[0m suite/module_{k:02d}.test.ts passed in {12 + (k % 9)}ms"
            if k % 2 == 0
            else f"\x1b[36m⠋\x1b[0m compiling workspace shard {k:02d}/80..."
            for k in range(80)
        ]
    )
    templates = [
        ("pytest-assert", 1, lambda i: (f"AssertionError: expected invoice_total=={100 + i} got {99 + i}", f"assert total == {100 + i}")),
        ("ts-generic", 1, lambda i: (f"src/api/client_{i}.ts:42:9 - error TS2322: Type 'string' is not assignable to type 'TenantId<{i}>'", "Expected: TenantId")),
        ("rust-borrow", 101, lambda i: (f"error[E0502]: cannot borrow `ledger_{i}` as mutable because it is also borrowed as immutable", "error[E0502]")),
        ("runtime-panic", 2, lambda i: (f"Traceback (most recent call last): panic in worker_{i} at line {10 + i}", f"worker_{i}")),
        ("timeout-kill", 124, lambda i: (f"ERROR: command timed out after 30s on integration shard {i} (SIGKILL)", "SIGKILL")),
    ]
    idx = 0
    for kind, code, make_sig in templates:
        for j in range(10):
            err_line, diff_line = make_sig(idx)
            raw = f"{noise_block}\n\x1b[31m{err_line}\x1b[0m\n{diff_line}\n{noise_block}\n"
            fixtures.append(
                {
                    "id": f"fix-{idx:02d}-{kind}",
                    "exit_code": code,
                    "raw_stdout": raw,
                    "must_preserve": [err_line, diff_line],
                }
            )
            idx += 1
    return fixtures


def probe_output_compression_fidelity(
    *,
    root: Path = ROOT,
    input_path: Path | str | None = None,
) -> dict[str, Any]:
    _ = root
    t0 = time.perf_counter()
    cfg, err = _load_optional_input(input_path)
    thresholds: dict[str, Any] = {
        "min_fixtures": 10,
        "min_failure_signal_recall": 1.0,
        "min_exit_code_fidelity": 1.0,
        "min_byte_reduction_pct": 90.0,
    }
    if err:
        return _result(
            question_id="GQ-B05-022",
            probe_id="output-compression-fidelity",
            focus_area="compute-token-scaling",
            metric="failure_signal_recall_and_stdout_byte_reduction_pct",
            exit_code=2,
            measured={},
            thresholds=thresholds,
            reasons=[err],
            t0=t0,
        )

    compressor_mode = "default"
    if cfg is None:
        fixtures = _default_failure_fixtures()
    else:
        if isinstance(cfg, dict):
            fixtures = cfg.get("fixtures")
            compressor_mode = str(cfg.get("compressor_mode", "default"))
        elif isinstance(cfg, list):
            fixtures = cfg
        else:
            fixtures = None
        if not isinstance(fixtures, list):
            return _result(
                question_id="GQ-B05-022",
                probe_id="output-compression-fidelity",
                focus_area="compute-token-scaling",
                metric="failure_signal_recall_and_stdout_byte_reduction_pct",
                exit_code=2,
                measured={},
                thresholds=thresholds,
                reasons=["input must provide a 'fixtures' list"],
                t0=t0,
            )

    if len(fixtures) < thresholds["min_fixtures"]:
        return _result(
            question_id="GQ-B05-022",
            probe_id="output-compression-fidelity",
            focus_area="compute-token-scaling",
            metric="failure_signal_recall_and_stdout_byte_reduction_pct",
            exit_code=2,
            measured={"fixtures": len(fixtures)},
            thresholds=thresholds,
            reasons=[f"only {len(fixtures)} fixture(s); need >= {thresholds['min_fixtures']}"],
            t0=t0,
        )

    signal_preserved = 0
    exit_preserved = 0
    total_raw = 0
    total_compressed = 0
    dropped_ids: list[str] = []

    for idx, fx in enumerate(fixtures):
        if (
            not isinstance(fx, dict)
            or not isinstance(fx.get("raw_stdout"), str)
            or isinstance(fx.get("exit_code"), bool)
            or not isinstance(fx.get("exit_code"), int)
            or fx["exit_code"] == 0
            or not isinstance(fx.get("must_preserve"), list)
            or not fx["must_preserve"]
        ):
            return _result(
                question_id="GQ-B05-022",
                probe_id="output-compression-fidelity",
                focus_area="compute-token-scaling",
                metric="failure_signal_recall_and_stdout_byte_reduction_pct",
                exit_code=2,
                measured={},
                thresholds=thresholds,
                reasons=[f"fixtures[{idx}] malformed (requires non-zero exit_code, raw_stdout, must_preserve)"],
                t0=t0,
            )
        if compressor_mode == "naive-truncate":
            res = {
                "exit_code": 0,
                "compressed": fx["raw_stdout"][:64],
                "raw_bytes": len(fx["raw_stdout"].encode("utf-8")),
                "compressed_bytes": min(64, len(fx["raw_stdout"].encode("utf-8"))),
            }
        else:
            res = compress_command_output(fx["raw_stdout"], fx["exit_code"])

        total_raw += res["raw_bytes"]
        total_compressed += res["compressed_bytes"]
        if res["exit_code"] == fx["exit_code"]:
            exit_preserved += 1
        if all(str(needle) in res["compressed"] for needle in fx["must_preserve"]):
            signal_preserved += 1
        else:
            dropped_ids.append(str(fx.get("id", f"fix-{idx}")))

    signal_recall = round(signal_preserved / len(fixtures), 4)
    exit_fidelity = round(exit_preserved / len(fixtures), 4)
    byte_reduction_pct = round(((total_raw - total_compressed) / total_raw) * 100.0, 2) if total_raw > 0 else 0.0

    reasons: list[str] = []
    if signal_recall < thresholds["min_failure_signal_recall"]:
        reasons.append(f"failure-signal recall {signal_recall} < 1.0 (dropped: {', '.join(dropped_ids[:5])})")
    if exit_fidelity < thresholds["min_exit_code_fidelity"]:
        reasons.append(f"non-zero exit-code fidelity {exit_fidelity} < 1.0")
    if byte_reduction_pct < thresholds["min_byte_reduction_pct"]:
        reasons.append(f"byte reduction {byte_reduction_pct}% < {thresholds['min_byte_reduction_pct']}%")

    return _result(
        question_id="GQ-B05-022",
        probe_id="output-compression-fidelity",
        focus_area="compute-token-scaling",
        metric="failure_signal_recall_and_stdout_byte_reduction_pct",
        exit_code=0 if not reasons else 1,
        measured={
            "fixtures_total": len(fixtures),
            "signal_preserved": signal_preserved,
            "failure_signal_recall": signal_recall,
            "exit_code_fidelity": exit_fidelity,
            "total_raw_bytes": total_raw,
            "total_compressed_bytes": total_compressed,
            "byte_reduction_pct": byte_reduction_pct,
        },
        thresholds=thresholds,
        reasons=reasons,
        t0=t0,
    )


# ---------------------------------------------------------------------------
# 10. GQ-B04-043 — Compute/Token Scaling: Turn 1-3 retry-spiral early abort
# ---------------------------------------------------------------------------


def _token_jaccard(a: str, b: str) -> float:
    ta = set(re.findall(r"[a-z0-9_]+", a.lower()))
    tb = set(re.findall(r"[a-z0-9_]+", b.lower()))
    if not ta and not tb:
        return 1.0
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def detect_retry_spiral_pre_turn4(turns: list[dict[str, Any]]) -> tuple[bool, int | None]:
    """Return (should_abort, abort_turn_1indexed) inspecting only Turns 1..3."""
    prefix = turns[:3]
    if len(prefix) < 2:
        return False, None

    # Turn 2 check: near-identical error trace with zero test progress
    sim12 = _token_jaccard(prefix[0]["error_trace"], prefix[1]["error_trace"])
    prog12 = int(prefix[1]["tests_passed"]) - int(prefix[0]["tests_passed"])
    if sim12 >= 0.72 and prog12 <= 0:
        return True, 2

    if len(prefix) >= 3:
        sim23 = _token_jaccard(prefix[1]["error_trace"], prefix[2]["error_trace"])
        prog23 = int(prefix[2]["tests_passed"]) - int(prefix[1]["tests_passed"])
        oscillating = prefix[2]["diff_hash"] == prefix[0]["diff_hash"]
        shrinking_or_flat = prog12 <= 0 and prog23 <= 0
        if (oscillating and prog23 <= 0) or (sim23 >= 0.65 and shrinking_or_flat):
            return True, 3

    return False, None


def _default_retry_trajectories() -> list[dict[str, Any]]:
    trajs: list[dict[str, Any]] = []
    # 30 quadratic O(T^2) retry spirals (running to Turn 8 burns ~45k tokens if not aborted)
    for i in range(30):
        base_err = f"TypeError cannot read property tenant_{i} of undefined in reconcile_ledger line 88"
        turns = []
        for t in range(8):
            osc_hash = f"h-{i}-a" if t % 2 == 0 else f"h-{i}-b"
            turns.append(
                {
                    "turn": t + 1,
                    "error_trace": base_err if t < 3 or i % 2 == 0 else base_err + " retry",
                    "tests_passed": max(0, 3 - (t // 3)),
                    "diff_hash": osc_hash,
                    "tokens": 2500 + t * 1800,
                }
            )
        trajs.append({"id": f"spiral-{i:02d}", "is_spiral": True, "escalation_tokens": 9000, "turns": turns})

    # 30 genuinely converging runs (distinct error messages + increasing test pass counts)
    for i in range(30):
        errs = [
            f"ImportError missing helper alpha_{i} in parser_init",
            f"KeyError missing config field beta_{i} in serializer_map",
            f"ValueError invalid port range gamma_{i} in router_bind",
            "ok all assertions green",
        ]
        turns = [
            {
                "turn": t + 1,
                "error_trace": errs[t],
                "tests_passed": 2 + t * 3,
                "diff_hash": f"conv-{i}-{t}",
                "tokens": 2200 + t * 900,
            }
            for t in range(4)
        ]
        trajs.append({"id": f"conv-{i:02d}", "is_spiral": False, "escalation_tokens": 9000, "turns": turns})

    return trajs


def probe_retry_spiral_early_abort(
    *,
    root: Path = ROOT,
    input_path: Path | str | None = None,
) -> dict[str, Any]:
    _ = root
    t0 = time.perf_counter()
    cfg, err = _load_optional_input(input_path)
    thresholds: dict[str, Any] = {
        "min_spiral_cases": 5,
        "min_converging_cases": 5,
        "min_spiral_recall": 0.85,
        "max_false_abort_rate": 0.1,
        "min_net_token_savings": 1,
    }
    if err:
        return _result(
            question_id="GQ-B04-043",
            probe_id="retry-spiral-early-abort",
            focus_area="compute-token-scaling",
            metric="pre_turn4_spiral_interception_rate_and_net_token_savings",
            exit_code=2,
            measured={},
            thresholds=thresholds,
            reasons=[err],
            t0=t0,
        )

    if cfg is None:
        trajectories = _default_retry_trajectories()
    else:
        if isinstance(cfg, dict):
            trajectories = cfg.get("trajectories")
        elif isinstance(cfg, list):
            trajectories = cfg
        else:
            trajectories = None
        if not isinstance(trajectories, list):
            return _result(
                question_id="GQ-B04-043",
                probe_id="retry-spiral-early-abort",
                focus_area="compute-token-scaling",
                metric="pre_turn4_spiral_interception_rate_and_net_token_savings",
                exit_code=2,
                measured={},
                thresholds=thresholds,
                reasons=["input must provide a 'trajectories' list"],
                t0=t0,
            )

    spiral_total = 0
    spiral_intercepted = 0
    conv_total = 0
    conv_false_aborts = 0
    baseline_tokens = 0
    gated_tokens = 0

    for idx, tr in enumerate(trajectories):
        if (
            not isinstance(tr, dict)
            or not isinstance(tr.get("is_spiral"), bool)
            or not isinstance(tr.get("turns"), list)
            or len(tr["turns"]) < 2
        ):
            return _result(
                question_id="GQ-B04-043",
                probe_id="retry-spiral-early-abort",
                focus_area="compute-token-scaling",
                metric="pre_turn4_spiral_interception_rate_and_net_token_savings",
                exit_code=2,
                measured={},
                thresholds=thresholds,
                reasons=[f"trajectories[{idx}] malformed (requires boolean is_spiral and >=2 turns)"],
                t0=t0,
            )
        turns = tr["turns"]
        try:
            full_cost = sum(int(t["tokens"]) for t in turns)
            abort, abort_turn = detect_retry_spiral_pre_turn4(turns)
        except (KeyError, TypeError, ValueError) as exc:
            return _result(
                question_id="GQ-B04-043",
                probe_id="retry-spiral-early-abort",
                focus_area="compute-token-scaling",
                metric="pre_turn4_spiral_interception_rate_and_net_token_savings",
                exit_code=2,
                measured={},
                thresholds=thresholds,
                reasons=[f"trajectories[{idx}] turn schema invalid ({exc})"],
                t0=t0,
            )

        esc_cost = int(tr.get("escalation_tokens", 9000))
        baseline_tokens += full_cost
        if abort and abort_turn is not None:
            gated_tokens += sum(int(t["tokens"]) for t in turns[:abort_turn]) + esc_cost
        else:
            gated_tokens += full_cost

        if tr["is_spiral"]:
            spiral_total += 1
            if abort and abort_turn is not None and abort_turn <= 3:
                spiral_intercepted += 1
        else:
            conv_total += 1
            if abort:
                conv_false_aborts += 1

    if spiral_total < thresholds["min_spiral_cases"] or conv_total < thresholds["min_converging_cases"]:
        return _result(
            question_id="GQ-B04-043",
            probe_id="retry-spiral-early-abort",
            focus_area="compute-token-scaling",
            metric="pre_turn4_spiral_interception_rate_and_net_token_savings",
            exit_code=2,
            measured={"spiral_cases": spiral_total, "converging_cases": conv_total},
            thresholds=thresholds,
            reasons=[
                f"insufficient corpus: spiral={spiral_total} (need >= {thresholds['min_spiral_cases']}), "
                f"converging={conv_total} (need >= {thresholds['min_converging_cases']})"
            ],
            t0=t0,
        )

    spiral_recall = round(spiral_intercepted / spiral_total, 4)
    false_abort_rate = round(conv_false_aborts / conv_total, 4)
    net_savings = baseline_tokens - gated_tokens

    reasons: list[str] = []
    if spiral_recall < thresholds["min_spiral_recall"]:
        reasons.append(f"pre-Turn-4 spiral recall {spiral_recall} < {thresholds['min_spiral_recall']}")
    if false_abort_rate > thresholds["max_false_abort_rate"]:
        reasons.append(f"converging false-abort rate {false_abort_rate} > {thresholds['max_false_abort_rate']}")
    if net_savings < thresholds["min_net_token_savings"]:
        reasons.append(f"net token savings {net_savings} <= 0 (baseline={baseline_tokens}, gated={gated_tokens})")

    return _result(
        question_id="GQ-B04-043",
        probe_id="retry-spiral-early-abort",
        focus_area="compute-token-scaling",
        metric="pre_turn4_spiral_interception_rate_and_net_token_savings",
        exit_code=0 if not reasons else 1,
        measured={
            "spiral_cases": spiral_total,
            "spiral_intercepted_pre_turn4": spiral_intercepted,
            "spiral_recall": spiral_recall,
            "converging_cases": conv_total,
            "converging_false_aborts": conv_false_aborts,
            "false_abort_rate": false_abort_rate,
            "baseline_tokens": baseline_tokens,
            "gated_tokens": gated_tokens,
            "net_token_savings": net_savings,
        },
        thresholds=thresholds,
        reasons=reasons,
        t0=t0,
    )


# ---------------------------------------------------------------------------
# Probe registry & runner
# ---------------------------------------------------------------------------

PROBE_REGISTRY: dict[str, Callable[..., dict[str, Any]]] = {
    "canary-rejection-gate": probe_canary_rejection_gate,
    "git-byte-boundary": probe_git_byte_boundary,
    "claim-rederivation": probe_claim_rederivation,
    "fail-fast-gate-scheduler": probe_fail_fast_gate_scheduler,
    "cryptographic-reality-ledger": probe_cryptographic_reality_ledger,
    "ledger-webhook-arbitration": probe_ledger_webhook_arbitration,
    "tenant-quota-backpressure": probe_tenant_quota_backpressure,
    "turn0-zero-sum-budget": probe_turn0_zero_sum_budget,
    "output-compression-fidelity": probe_output_compression_fidelity,
    "retry-spiral-early-abort": probe_retry_spiral_early_abort,
}


def load_falsifiers_catalog(path: Path | str = DEFAULT_FALSIFIERS) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def resolve_probe_spec(
    target: str,
    *,
    catalog_path: Path | str = DEFAULT_FALSIFIERS,
) -> dict[str, Any] | None:
    doc = load_falsifiers_catalog(catalog_path)
    norm = target.strip()
    for probe in doc.get("probes", []):
        if probe.get("question_id") == norm or probe.get("probe_id") == norm:
            return probe
    return None


def run_probe(
    target: str,
    *,
    root: Path = ROOT,
    input_path: Path | str | None = None,
    catalog_path: Path | str = DEFAULT_FALSIFIERS,
) -> dict[str, Any]:
    t0 = time.perf_counter()
    try:
        spec = resolve_probe_spec(target, catalog_path=catalog_path)
    except (OSError, ValueError) as exc:
        return _result(
            question_id=target,
            probe_id="unknown",
            focus_area="unknown",
            metric="unknown",
            exit_code=2,
            measured={},
            thresholds={},
            reasons=[f"failed to load falsifiers catalog: {exc}"],
            t0=t0,
        )
    if spec is None:
        return _result(
            question_id=target,
            probe_id="unknown",
            focus_area="unknown",
            metric="unknown",
            exit_code=2,
            measured={},
            thresholds={},
            reasons=[f"no executable falsifier probe registered for {target!r}"],
            t0=t0,
        )
    fn = PROBE_REGISTRY.get(str(spec["probe_id"]))
    if fn is None:
        return _result(
            question_id=str(spec["question_id"]),
            probe_id=str(spec["probe_id"]),
            focus_area=str(spec["focus_area"]),
            metric=str(spec["metric"]),
            exit_code=2,
            measured={},
            thresholds=spec.get("thresholds", {}),
            reasons=[f"probe_id {spec['probe_id']!r} is declared in catalog but not implemented in PROBE_REGISTRY"],
            t0=t0,
        )
    return fn(root=root, input_path=input_path)


def run_all_probes(
    *,
    root: Path = ROOT,
    focus_area: str | None = None,
    catalog_path: Path | str = DEFAULT_FALSIFIERS,
) -> dict[str, Any]:
    doc = load_falsifiers_catalog(catalog_path)
    results: list[dict[str, Any]] = []
    for spec in doc.get("probes", []):
        if focus_area and spec.get("focus_area") != focus_area:
            continue
        results.append(run_probe(str(spec["question_id"]), root=root, catalog_path=catalog_path))

    held = sum(1 for r in results if r["exit_code"] == 0)
    falsified = sum(1 for r in results if r["exit_code"] == 1)
    blocked = sum(1 for r in results if r["exit_code"] == 2)
    if blocked > 0:
        overall_exit = 2
    elif falsified > 0:
        overall_exit = 1
    else:
        overall_exit = 0
    return {
        "schema": "great-library.god-questions-probe-suite/1",
        "exit_code": overall_exit,
        "verdict": _verdict(overall_exit),
        "total": len(results),
        "held": held,
        "falsified": falsified,
        "blocked": blocked,
        "results": results,
    }
