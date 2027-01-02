"""Deterministic evaluation gates ported from Bedrock's retired god-questions package.

Zero external dependencies, zero network calls (Python 3.11+ stdlib only):
- FABLE-2 LLM-judge calibration gate (Cohen's kappa, SE, 95% lower bound, MCC,
  NatWest self-consistency anti-pattern check, judgeModel & promptHash binding).
- 3-arm skill/prose ablation gate (full / domain / minimal, >=3 cases, >=3 independent
  replicates per arm, minimum lift >= 0.1, zero regressions on cases minimal always passes).
- Pure registry ID-conflict & review-staleness detector.
"""
from __future__ import annotations

import json
import math
import re
from typing import Any

CALIBRATION_DEFAULTS: dict[str, float | int] = {
    "min_samples": 73,
    "min_kappa": 0.9,
    "min_mcc": 0.9,
    "min_kappa_lower_bound": 0.8,
}

ABLATION_ARMS: tuple[str, ...] = ("full", "domain", "minimal")
ABLATION_RULE: dict[str, float | int] = {
    "min_cases": 3,
    "min_replicates": 3,
    "min_lift": 0.1,
}


def _r4(value: float | None) -> float | None:
    return None if value is None else round(value, 4)


def parse_json_or_lines(text: str) -> Any:
    """Parse either a single JSON document or newline-delimited JSON lines."""
    stripped = text.strip()
    if not stripped:
        raise ValueError("input is empty")
    try:
        return json.loads(stripped)
    except ValueError:
        rows = []
        for lineno, line in enumerate(stripped.splitlines(), 1):
            part = line.strip()
            if not part:
                continue
            try:
                rows.append(json.loads(part))
            except ValueError as exc:
                raise ValueError(f"line {lineno}: invalid JSON ({exc})") from exc
        if not rows:
            raise ValueError("input is empty")
        return rows


def parse_calibration_pairs(text: str) -> dict[str, Any]:
    """Parse human-vs-judge calibration pairs JSON or JSONL."""
    parsed = parse_json_or_lines(text)
    if isinstance(parsed, list):
        wrapper: dict[str, Any] = {"pairs": parsed}
    elif isinstance(parsed, dict):
        wrapper = parsed
    else:
        raise ValueError("pairs must be an array or {judgeModel, promptHash, pairs: [...]}")

    raw_pairs = wrapper.get("pairs")
    if not isinstance(raw_pairs, list):
        raise ValueError("pairs must be an array or {judgeModel, promptHash, pairs: [...]}")

    seen_ids: set[str] = set()
    normalized_pairs: list[dict[str, Any]] = []
    for idx, row in enumerate(raw_pairs, 1):
        if not isinstance(row, dict):
            raise ValueError(f"pair {idx}: not an object")
        hp = row.get("humanPass", row.get("human_pass"))
        jp = row.get("judgePass", row.get("judge_pass"))
        if not isinstance(hp, bool) or not isinstance(jp, bool):
            raise ValueError(f"pair {idx}: humanPass and judgePass must be booleans")
        item: dict[str, Any] = {"humanPass": hp, "judgePass": jp}
        if "judgeRun2Pass" in row or "judge_run2_pass" in row:
            jr2 = row.get("judgeRun2Pass", row.get("judge_run2_pass"))
            if not isinstance(jr2, bool):
                raise ValueError(f"pair {idx}: judgeRun2Pass must be boolean")
            item["judgeRun2Pass"] = jr2
        if "id" in row:
            rid = row["id"]
            if not isinstance(rid, str) or not rid.strip():
                raise ValueError(f"pair {idx}: id must be a non-empty string")
            if rid in seen_ids:
                raise ValueError(f"duplicate id {rid}")
            seen_ids.add(rid)
            item["id"] = rid
        normalized_pairs.append(item)

    judge_model = wrapper.get("judgeModel", wrapper.get("judge_model", ""))
    prompt_hash = wrapper.get("promptHash", wrapper.get("prompt_hash", ""))
    return {
        "judgeModel": judge_model if isinstance(judge_model, str) else "",
        "promptHash": prompt_hash if isinstance(prompt_hash, str) else "",
        "pairs": normalized_pairs,
    }


def calibration_metrics(pairs: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute confusion matrix, precision/recall/F1, Cohen's kappa + SE + 95% LB, MCC, and self-consistency."""
    tp = fp = fn = tn = 0
    for row in pairs:
        hp = bool(row["humanPass"])
        jp = bool(row["judgePass"])
        if jp and hp:
            tp += 1
        elif jp:
            fp += 1
        elif hp:
            fn += 1
        else:
            tn += 1

    n = len(pairs)
    precision = tp / (tp + fp) if (tp + fp) else None
    recall = tp / (tp + fn) if (tp + fn) else None
    f1 = (
        (2.0 * precision * recall) / (precision + recall)
        if precision is not None and recall is not None and (precision + recall) > 0
        else None
    )
    po = (tp + tn) / n if n else None
    denom_prod = (tp + fp) * (tp + fn) * (tn + fp) * (tn + fn)
    mcc = (tp * tn - fp * fn) / math.sqrt(denom_prod) if denom_prod > 0 else None
    pe = ((tp + fp) * (tp + fn) + (fn + tn) * (fp + tn)) / (n * n) if n else None
    kappa = (po - pe) / (1.0 - pe) if (po is not None and pe is not None and pe < 1.0) else None
    kappa_se = (
        math.sqrt((po * (1.0 - po)) / (n * ((1.0 - pe) ** 2)))
        if (po is not None and pe is not None and pe < 1.0 and n > 0)
        else None
    )
    kappa_lb = kappa - 1.96 * kappa_se if (kappa is not None and kappa_se is not None) else None

    with_run2 = [row for row in pairs if isinstance(row.get("judgeRun2Pass"), bool)]
    self_consistency = (
        sum(1 for row in with_run2 if row["judgePass"] == row["judgeRun2Pass"]) / len(with_run2)
        if with_run2
        else None
    )

    return {
        "n": n,
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "precision": _r4(precision),
        "recall": _r4(recall),
        "f1": _r4(f1),
        "agreement": _r4(po),
        "mcc": _r4(mcc),
        "kappa": _r4(kappa),
        "kappaSe": _r4(kappa_se),
        "kappaLowerBound": _r4(kappa_lb),
        "selfConsistency": _r4(self_consistency),
        "selfConsistencyN": len(with_run2),
    }


def calibrate_judge(
    pairs_file: dict[str, Any],
    *,
    min_samples: int = int(CALIBRATION_DEFAULTS["min_samples"]),
    min_kappa: float = float(CALIBRATION_DEFAULTS["min_kappa"]),
    min_mcc: float = float(CALIBRATION_DEFAULTS["min_mcc"]),
    min_kappa_lower_bound: float = float(CALIBRATION_DEFAULTS["min_kappa_lower_bound"]),
) -> dict[str, Any]:
    """Run the FABLE-2 LLM-judge calibration gate."""
    metrics = calibration_metrics(pairs_file["pairs"])
    reasons: list[str] = []

    if metrics["n"] < min_samples:
        reasons.append(
            f"only {metrics['n']} labelled pair(s); need >= {min_samples} "
            "(a lower bound of 0.8 needs kappa >= 0.90 on n >= 73)"
        )
    if metrics["kappa"] is None:
        reasons.append("kappa undefined (a rater that never varies has nothing to agree on)")
    elif metrics["kappa"] < min_kappa:
        reasons.append(f"kappa {metrics['kappa']} < {min_kappa}")

    if metrics["mcc"] is None:
        reasons.append("MCC undefined (a rater that never varies has no correlation with humans)")
    elif metrics["mcc"] < min_mcc:
        reasons.append(f"MCC {metrics['mcc']} < {min_mcc}")

    if metrics["kappaLowerBound"] is not None and metrics["kappaLowerBound"] < min_kappa_lower_bound:
        reasons.append(f"95% kappa lower bound {metrics['kappaLowerBound']} < {min_kappa_lower_bound}")

    judge_model = str(pairs_file.get("judgeModel", "")).strip()
    prompt_hash = str(pairs_file.get("promptHash", "")).strip()
    if not judge_model:
        reasons.append("receipt does not bind the judge model id (judgeModel)")
    if not prompt_hash:
        reasons.append("receipt does not bind the judge prompt hash (promptHash)")

    if reasons and metrics["selfConsistency"] is not None and metrics["selfConsistency"] >= 0.9:
        reasons.append(
            f"self-consistency {metrics['selfConsistency']} is high but proves nothing: "
            "a judge can be consistently wrong (NatWest: 0.97 self-consistency, 0.04 human correlation)"
        )

    return {
        "schema": "great-library.judge-calibration/1",
        "accepted": len(reasons) == 0,
        "thresholds": {
            "minSamples": min_samples,
            "minKappa": min_kappa,
            "minMcc": min_mcc,
            "minKappaLowerBound": min_kappa_lower_bound,
        },
        "metrics": metrics,
        "judgeModel": judge_model,
        "promptHash": prompt_hash,
        "reasons": reasons,
    }


def parse_ablation_runs(text: str) -> list[dict[str, Any]]:
    """Parse 3-arm skill/prose ablation runs from JSON or JSONL."""
    parsed = parse_json_or_lines(text)
    raw = parsed.get("results") if isinstance(parsed, dict) else parsed
    if not isinstance(raw, list):
        raise ValueError("results must be an array or {results: [...]}")

    runs: list[dict[str, Any]] = []
    for idx, row in enumerate(raw, 1):
        if not isinstance(row, dict):
            raise ValueError(f"result {idx}: not an object")
        case_id = row.get("caseId", row.get("case_id"))
        arm = row.get("arm")
        replicate = row.get("replicate")
        passed = row.get("passed")
        tokens = row.get("tokens")
        if not isinstance(case_id, str) or not case_id.strip():
            raise ValueError(f"result {idx}: caseId must be a string")
        if arm not in ABLATION_ARMS:
            raise ValueError(f"result {idx}: arm must be one of {', '.join(ABLATION_ARMS)}")
        if isinstance(replicate, bool) or not isinstance(replicate, int):
            raise ValueError(f"result {idx}: replicate must be an integer")
        if not isinstance(passed, bool):
            raise ValueError(f"result {idx}: passed must be boolean")
        if isinstance(tokens, bool) or not isinstance(tokens, (int, float)) or not math.isfinite(tokens) or tokens < 0:
            raise ValueError(f"result {idx}: tokens must be a non-negative finite number")
        runs.append(
            {
                "caseId": case_id,
                "arm": arm,
                "replicate": replicate,
                "passed": passed,
                "tokens": float(tokens),
            }
        )
    return runs


def ablate_skill_prose(
    runs: list[dict[str, Any]],
    *,
    min_cases: int = int(ABLATION_RULE["min_cases"]),
    min_replicates: int = int(ABLATION_RULE["min_replicates"]),
    min_lift: float = float(ABLATION_RULE["min_lift"]),
) -> dict[str, Any]:
    """Run the 3-arm (full/domain/minimal) skill/prose ablation gate."""
    reasons: list[str] = []
    cases = sorted({r["caseId"] for r in runs})
    if len(cases) < min_cases:
        reasons.append(f"only {len(cases)} case(s); need >= {min_cases}")

    def _slice(case_id: str, arm: str) -> list[dict[str, Any]]:
        return [r for r in runs if r["caseId"] == case_id and r["arm"] == arm]

    incomplete: list[str] = []
    for case_id in cases:
        for arm in ABLATION_ARMS:
            reps = _slice(case_id, arm)
            if len(reps) < min_replicates:
                incomplete.append(f"{case_id}/{arm} ({len(reps)})")
            if len({r["replicate"] for r in reps}) != len(reps):
                reasons.append(f"{case_id}/{arm} repeats a replicate number: runs are not independent")
    if incomplete:
        reasons.append(f"need >= {min_replicates} replicates in every case and arm; short: {', '.join(incomplete)}")

    def _arm_stats(arm: str) -> dict[str, Any]:
        rs = [r for r in runs if r["arm"] == arm]
        if not rs:
            return {"runs": 0, "passRate": None, "meanTokens": None}
        return {
            "runs": len(rs),
            "passRate": _r4(sum(1 for r in rs if r["passed"]) / len(rs)),
            "meanTokens": _r4(sum(r["tokens"] for r in rs) / len(rs)),
        }

    arms = {arm: _arm_stats(arm) for arm in ABLATION_ARMS}
    min_pr = arms["minimal"]["passRate"]
    lift = {
        arm: _r4(arms[arm]["passRate"] - min_pr) if (arms[arm]["passRate"] is not None and min_pr is not None) else None
        for arm in ("full", "domain")
    }

    regressions: dict[str, list[str]] = {"full": [], "domain": []}
    for arm in ("full", "domain"):
        for case_id in cases:
            min_reps = _slice(case_id, "minimal")
            if min_reps and all(r["passed"] for r in min_reps) and any(not r["passed"] for r in _slice(case_id, arm)):
                regressions[arm].append(case_id)

    if reasons:
        return {
            "schema": "great-library.skill-ablation/1",
            "accepted": False,
            "reasons": reasons,
            "cases": len(cases),
            "arms": arms,
            "decision": "invalid",
            "lift": lift,
            "regressions": regressions,
        }

    qualifying = [
        arm
        for arm in ("domain", "full")
        if (lift[arm] is not None and lift[arm] >= min_lift and not regressions[arm])
    ]
    qualifying.sort(key=lambda arm: (arms[arm]["meanTokens"] or 0.0, arm))
    if not qualifying:
        reg_all = [*regressions["full"], *regressions["domain"]]
        reg_note = f"; regressions {', '.join(reg_all)}" if reg_all else ""
        reasons.append(
            f"no arm beats minimal by >= {min_lift} without regressing a case "
            f"(lift full {lift['full']}, domain {lift['domain']}{reg_note}): "
            "delete the prose to the minimal arm, do not reword it"
        )
        return {
            "schema": "great-library.skill-ablation/1",
            "accepted": False,
            "reasons": reasons,
            "cases": len(cases),
            "arms": arms,
            "decision": "delete-to-minimal",
            "lift": lift,
            "regressions": regressions,
        }

    best = qualifying[0]
    return {
        "schema": "great-library.skill-ablation/1",
        "accepted": True,
        "reasons": reasons,
        "cases": len(cases),
        "arms": arms,
        "decision": "keep-full" if best == "full" else "keep-domain",
        "lift": lift,
        "regressions": regressions,
    }


def detect_registry_conflicts(records: list[dict[str, Any]], *, today: str | None = None) -> dict[str, Any]:
    """Pure conflict & review-staleness detector (ported from Bedrock packages/god-questions/src/conflicts.ts)."""
    conflicts: list[dict[str, str]] = []
    warnings: list[dict[str, str]] = []
    by_id: dict[str, list[dict[str, Any]]] = {}
    for rec in records:
        rid = str(rec.get("id", ""))
        by_id.setdefault(rid, []).append(rec)

    for rid, items in sorted(by_id.items()):
        if len(items) > 1:
            conflicts.append(
                {
                    "kind": "duplicate-id",
                    "id": rid,
                    "detail": f"{rid} is defined {len(items)} times",
                }
            )

    if today is not None and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", today):
        raise ValueError(f"today {today!r} must be YYYY-MM-DD")

    for rec in records:
        rid = str(rec.get("id", ""))
        src_file = rec.get("file")
        if isinstance(src_file, str) and src_file and src_file != f"{rid}.json":
            conflicts.append(
                {
                    "kind": "filename-id-mismatch",
                    "id": rid,
                    "detail": f"{src_file} holds {rid}; expected {rid}.json",
                }
            )
        falsifier = rec.get("falsifiable_test") or rec.get("falsifiers")
        if not falsifier:
            warnings.append({"kind": "no-falsifier", "id": rid, "detail": f"{rid} has no falsifier"})
        due = rec.get("review_due_at") or rec.get("reviewDueAt")
        if today is not None and isinstance(due, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", due) and due < today:
            warnings.append({"kind": "stale-review", "id": rid, "detail": f"{rid} overdue since {due}"})

    return {"ok": len(conflicts) == 0, "conflicts": conflicts, "warnings": warnings}
