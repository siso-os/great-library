"""Plan CI job execution with fail-closed PR-result reuse and path-aware skipping.

Standard library only, no network calls.

    python3 engines/library/ci_plan.py --event pull_request --base-sha <sha> --head-sha <sha>
    python3 engines/library/ci_plan.py --event push --ref refs/heads/main --head-sha <sha> \\
        --base-sha <before> --repo owner/name --runs-json runs.json --jobs-json jobs.json
    python3 engines/library/ci_plan.py --pick-candidate runs.json --sha <sha> --repo owner/name
"""
import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW_PATH = ".github/workflows/ci.yml"
PLANNER_PATH = "engines/library/ci_plan.py"
SHA_RE = re.compile(r"^[0-9a-f]{40}$")
ZERO_SHA = "0" * 40
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")

OPTIONAL_JOBS = ("people-graph", "ui-hub")
LIBRARY_SHELF_STEPS = ("declassified", "atlas-check", "books")
ALL_GATES = ("library", *OPTIONAL_JOBS, *LIBRARY_SHELF_STEPS)

# Changing any of these triggers a full run across every job and shelf step.
GLOBAL_FULL_PATHS = (
    WORKFLOW_PATH,
    PLANNER_PATH,
    "schemas/licence-allowlist.json",
)

# Exact path prefixes for shelf-scoped jobs and library sub-steps.
SCOPED_PREFIXES = {
    "people-graph": ("catalogs/people-graph/", "engines/people-graph/"),
    "ui-hub": ("catalogs/ui-hub/", "engines/ui-hub/",
               "engines/library/license_split_scan.mjs", "engines/library/tests/test_license_split_scan.mjs"),
    "declassified": ("catalogs/declassified/", "engines/declassified/"),
    "atlas-check": ("engines/atlas-check/",),
    "books": ("catalogs/books/", "engines/books/"),
}

# Changes limited to these doc, metadata, generated-fact, web, or core-library
# paths still run the core `library` job, while skipping unrelated heavy jobs.
SAFE_CORE_EXACT = {
    "README.md",
    "AGENTS.md",
    "LICENSE",
    "SOURCES.json",
    "layers.json",
    ".gitignore",
    "site-facts.json",
    "ECOSYSTEM.json",
    "_archive/README.md",
    "catalogs/parts-graph.json",
    ".github/workflows/readme-media.yml",
}
SAFE_CORE_PREFIXES = (
    "docs/",
    "schemas/",
    "web/",
    "engines/library/",
    "catalogs/god-questions/",
    "catalogs/ideas/",
    "catalogs/software-hub/",
    "catalogs/world-graph/",
    "catalogs/merge-vcs/",
    "catalogs/formal-verif/",
    "catalogs/architecture-patterns/",
    "catalogs/frontier-patterns/",
    "catalogs/ast-gates/",
    "catalogs/dst-ci-sandbox/",
    "catalogs/rust-db-media/",
    "catalogs/frontier-labs/",
    "catalogs/sit-on-top-atlas/",
    "catalogs/vertical-atlas/",
    "catalogs/os-coverage-map/",
    "catalogs/security-os/",
    "catalogs/observability-sre-os/",
    "catalogs/compliance-privacy-os/",
    "catalogs/identity-auth-os/",
    "catalogs/finops-money-os/",
    "catalogs/game-studio/",
    "engines/vertical-atlas/",
    "engines/god-questions/",
    "arena/",
    "engines/arena/",
    "engines/clean-room-compiler/",
    ".github/tapes/",
    "_archive/",
)


def is_full_sha(value):
    return isinstance(value, str) and SHA_RE.fullmatch(value) is not None and value != ZERO_SHA


def full_plan(reason, mode="full"):
    plan = {
        "mode": mode,
        "reused": False,
        "reused_run_id": "",
        "reason": _clean_reason(reason),
    }
    for gate in ALL_GATES:
        plan[gate] = True
    return plan


def _clean_reason(text):
    return " ".join(str(text).replace("\r", " ").replace("\n", " ").split())[:200]


def _normalize_repo(repo):
    if not isinstance(repo, str):
        return ""
    repo = repo.strip()
    return repo.lower() if REPO_RE.fullmatch(repo) else ""


def _changed_files(root, base_sha, head_sha):
    if not (is_full_sha(base_sha) and is_full_sha(head_sha)):
        return None, "missing or invalid base/head SHA"
    try:
        proc = subprocess.run(
            ["git", "-C", str(root), "diff", "--name-only", "--no-renames", "-z", f"{base_sha}...{head_sha}"],
            check=True,
            capture_output=True,
        )
    except (OSError, subprocess.CalledProcessError) as exc:
        return None, f"git diff failed ({type(exc).__name__})"
    raw = proc.stdout.decode("utf-8", errors="surrogateescape")
    paths = sorted({p for p in raw.split("\0") if p})
    return paths, ""


def _changed_files_two_dot(root, base_sha, head_sha):
    if not (is_full_sha(base_sha) and is_full_sha(head_sha)):
        return None, "missing or invalid base/head SHA"
    try:
        proc = subprocess.run(
            ["git", "-C", str(root), "diff", "--name-only", "--no-renames", "-z", f"{base_sha}..{head_sha}"],
            check=True,
            capture_output=True,
        )
    except (OSError, subprocess.CalledProcessError) as exc:
        return None, f"git diff failed ({type(exc).__name__})"
    raw = proc.stdout.decode("utf-8", errors="surrogateescape")
    paths = sorted({p for p in raw.split("\0") if p})
    return paths, ""


def _touches_global(paths):
    return any(p in GLOBAL_FULL_PATHS for p in paths)


def _is_safe_core_path(path):
    return path in SAFE_CORE_EXACT or path.startswith(SAFE_CORE_PREFIXES)


def classify_paths(paths):
    """Return dict of gate -> bool for a list of changed repository-relative paths."""
    if paths is None:
        return None, "changed path list unavailable"
    if not paths:
        return None, "empty changed path list"
    if _touches_global(paths):
        return {gate: True for gate in ALL_GATES}, "global CI or licence-fence file changed"

    gates = {gate: False for gate in ALL_GATES}
    gates["library"] = True
    unknown = []

    for path in paths:
        matched_scope = False
        for gate, prefixes in SCOPED_PREFIXES.items():
            if path.startswith(prefixes):
                gates[gate] = True
                matched_scope = True
        if not matched_scope and not _is_safe_core_path(path):
            unknown.append(path)

    if unknown:
        return {gate: True for gate in ALL_GATES}, f"unclassified path changed: {unknown[0]}"

    active = [g for g in ALL_GATES if g != "library" and gates[g]]
    if not active:
        return gates, "doc/metadata or core library change only"
    return gates, f"scoped change affecting {', '.join(active)}"


def _load_json_file(path):
    if not path:
        return None, "no file supplied"
    try:
        return json.loads(Path(path).read_text(encoding="utf-8")), ""
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        return None, f"cannot parse JSON ({type(exc).__name__})"


def pick_verified_pr_run(runs_data, current_sha, current_repo):
    """Pick the newest completed pull_request run for an exact SHA and repo, if green.

    Fails closed (returns None, reason) on SHA mismatch, non-success conclusion on
    the newest completed run, missing fields, fork/different repo, or wrong workflow path.
    """
    if not is_full_sha(current_sha):
        return None, "current SHA missing or invalid"
    expected_repo = _normalize_repo(current_repo)
    if not expected_repo:
        return None, "repository name missing or invalid"
    if not isinstance(runs_data, dict) or not isinstance(runs_data.get("workflow_runs"), list):
        return None, "invalid workflow_runs payload"

    matches = []
    for run in runs_data["workflow_runs"]:
        if not isinstance(run, dict):
            continue
        if run.get("event") != "pull_request":
            continue
        if run.get("status") != "completed":
            continue
        head_sha = run.get("head_sha")
        if head_sha != current_sha:
            continue
        workflow_path = run.get("path")
        if workflow_path != WORKFLOW_PATH:
            continue
        repo_obj = run.get("repository")
        head_repo_obj = run.get("head_repository")
        repo_name = _normalize_repo(repo_obj.get("full_name")) if isinstance(repo_obj, dict) else ""
        head_repo_name = _normalize_repo(head_repo_obj.get("full_name")) if isinstance(head_repo_obj, dict) else ""
        if repo_name != expected_repo or head_repo_name != expected_repo:
            continue
        run_id = run.get("id")
        if type(run_id) is not int or run_id <= 0:
            continue
        run_number = run.get("run_number") if type(run.get("run_number")) is int else 0
        run_attempt = run.get("run_attempt") if type(run.get("run_attempt")) is int else 0
        matches.append((run_number, run_attempt, run_id, run))

    if not matches:
        return None, "no matching completed pull_request run for exact head SHA"

    matches.sort(key=lambda item: (item[0], item[1], item[2]), reverse=True)
    _, _, run_id, newest = matches[0]
    if newest.get("conclusion") != "success":
        return None, f"newest pull_request run {run_id} concluded {newest.get('conclusion')!r}"
    return newest, ""


def _evaluate_reuse(root, current_sha, base_sha, current_repo, runs_data, jobs_data):
    run, reason = pick_verified_pr_run(runs_data, current_sha, current_repo)
    if run is None:
        return None, reason

    run_id = str(run["id"])
    if not isinstance(jobs_data, dict) or not isinstance(jobs_data.get("jobs"), list) or not jobs_data["jobs"]:
        return None, f"missing jobs payload for PR run {run_id}"

    # Verify the push diff does not touch CI/planner files (never trust self-modified checks).
    paths, diff_err = _changed_files_two_dot(root, base_sha, current_sha)
    if paths is not None and _touches_global(paths):
        return None, "push modifies CI workflow, planner, or licence allowlist"

    job_conclusions = {}
    for job in jobs_data["jobs"]:
        if not isinstance(job, dict):
            return None, f"malformed job entry in PR run {run_id}"
        name = job.get("name")
        if not isinstance(name, str) or not name:
            return None, f"missing job name in PR run {run_id}"
        if job.get("status") != "completed":
            return None, f"job {name} not completed in PR run {run_id}"
        conclusion = job.get("conclusion")
        if conclusion not in ("success", "skipped"):
            return None, f"job {name} concluded {conclusion!r} in PR run {run_id}"
        job_conclusions[name] = conclusion

    if job_conclusions.get("library") != "success":
        return None, f"library job did not succeed in PR run {run_id}"

    if paths is None:
        # Without a verified diff, every optional job must have succeeded explicitly.
        for job_name in OPTIONAL_JOBS:
            if job_conclusions.get(job_name) != "success":
                return None, f"job {job_name} was not explicitly verified and diff failed ({diff_err})"
        return {
            "mode": "reuse",
            "reused": True,
            "reused_run_id": run_id,
            "reason": _clean_reason(f"reused verified PR run {run_id} for exact SHA {current_sha[:12]}"),
            **{gate: False for gate in ALL_GATES},
        }, ""

    classified, cls_reason = classify_paths(paths)
    if classified is None:
        return None, f"cannot verify skipped jobs ({cls_reason})"

    for job_name in OPTIONAL_JOBS:
        conclusion = job_conclusions.get(job_name)
        if conclusion == "success":
            continue
        if conclusion == "skipped" and not classified[job_name]:
            continue
        return None, f"job {job_name} was {conclusion!r} in PR run {run_id} but required by diff"

    return {
        "mode": "reuse",
        "reused": True,
        "reused_run_id": run_id,
        "reason": _clean_reason(f"reused verified PR run {run_id} for exact SHA {current_sha[:12]}"),
        **{gate: False for gate in ALL_GATES},
    }, ""


def plan_ci(
    event_name,
    *,
    root=ROOT,
    ref="",
    base_sha="",
    head_sha="",
    repo="",
    runs_data=None,
    jobs_data=None,
    changed_paths=None,
):
    """Compute a deterministic, fail-closed CI execution plan."""
    if event_name == "schedule":
        return full_plan("scheduled run always verifies every check")
    if event_name == "workflow_dispatch":
        return full_plan("manual dispatch always verifies every check")

    if event_name == "push":
        if ref == "refs/heads/main" and runs_data is not None:
            reused, reason = _evaluate_reuse(root, head_sha, base_sha, repo, runs_data, jobs_data)
            if reused is not None:
                return reused
            return full_plan(f"main push full verification ({reason})")
        if ref == "refs/heads/main":
            return full_plan("main push without verified PR run always verifies every check")
        return full_plan(f"push to {ref or 'unknown ref'} verifies every check")

    if event_name == "pull_request":
        if changed_paths is None:
            paths, err = _changed_files(root, base_sha, head_sha)
            if paths is None:
                return full_plan(f"pull_request diff unavailable ({err})")
        else:
            paths = sorted({p for p in changed_paths if p})
        gates, reason = classify_paths(paths)
        if gates is None:
            return full_plan(f"pull_request classification unavailable ({reason})")
        is_full = all(gates[g] for g in ALL_GATES)
        return {
            "mode": "full" if is_full else "path-aware",
            "reused": False,
            "reused_run_id": "",
            "reason": _clean_reason(reason),
            **gates,
        }

    return full_plan(f"unknown event {event_name!r} verifies every check")


def format_github_outputs(plan):
    lines = [
        f"mode={plan['mode']}",
        f"reused={'true' if plan['reused'] else 'false'}",
        f"reused_run_id={plan['reused_run_id']}",
        f"reason={_clean_reason(plan['reason'])}",
    ]
    for gate in ALL_GATES:
        key = "run_" + gate.replace("-", "_")
        lines.append(f"{key}={'true' if plan[gate] else 'false'}")
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description="Compute fail-closed CI execution plan.")
    parser.add_argument("--pick-candidate", help="Path to workflow runs JSON; prints matching run ID or empty string.")
    parser.add_argument("--sha", default="", help="Exact 40-char lowercase commit SHA (used with --pick-candidate).")
    parser.add_argument("--event", default="", help="GitHub event name.")
    parser.add_argument("--ref", default="", help="GitHub ref (e.g. refs/heads/main).")
    parser.add_argument("--base-sha", default="", help="PR base SHA or push before SHA.")
    parser.add_argument("--head-sha", default="", help="PR head SHA or push SHA.")
    parser.add_argument("--repo", default="", help="Repository owner/name.")
    parser.add_argument("--runs-json", default="", help="Optional path to GitHub workflow_runs JSON.")
    parser.add_argument("--jobs-json", default="", help="Optional path to GitHub run jobs JSON.")
    parser.add_argument("--root", default=str(ROOT), help="Repository root.")
    parser.add_argument("--github-output", default="", help="Optional file path to append GitHub Actions outputs.")
    parser.add_argument("--json", action="store_true", help="Print plan as JSON.")
    args = parser.parse_args(argv)

    if args.pick_candidate:
        runs_data, _ = _load_json_file(args.pick_candidate)
        run, _ = pick_verified_pr_run(runs_data, args.sha, args.repo)
        if run is not None:
            print(run["id"])
        return 0

    runs_data = None
    if args.runs_json:
        loaded, _ = _load_json_file(args.runs_json)
        runs_data = loaded if loaded is not None else {}

    jobs_data = None
    if args.jobs_json:
        loaded, _ = _load_json_file(args.jobs_json)
        jobs_data = loaded if loaded is not None else {}

    plan = plan_ci(
        args.event,
        root=Path(args.root),
        ref=args.ref,
        base_sha=args.base_sha,
        head_sha=args.head_sha,
        repo=args.repo,
        runs_data=runs_data,
        jobs_data=jobs_data,
    )

    if args.github_output:
        with open(args.github_output, "a", encoding="utf-8") as handle:
            handle.write(format_github_outputs(plan))

    if args.json:
        print(json.dumps(plan, sort_keys=True))
    else:
        print(format_github_outputs(plan), end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
