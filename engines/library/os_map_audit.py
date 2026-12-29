#!/usr/bin/env python3
"""Live auto-recomputing OS coverage map auditor & shard wired_in verifier.

Zero-dependency Python 3.11+ standard-library auditor (OS #11 Anti-Stale Gate)
that verifies ``catalogs/os-coverage-map/os-map.json`` and active compiled shards
from ``frontier-patterns`` and ``architecture-patterns`` against either:

- an offline deterministic JSON snapshot (``--snapshot <file>``), or
- local sibling repository checkouts (``--repos-root <dir>``).

Every rule fails closed:
- Missing, unpinned, or invalid evidence paths never count toward maturity.
- Recorded maturity higher than verified evidence fails with ``maturity_inflation``.
- Level 5 (``drilled``) requires verified runnable code AND a verified dated
  ``drill_receipt`` on every subdomain.
- Shards declaring ``wired_in`` paths that do not exist fail with
  ``broken_shard_wired_in``.
- Active shards whose cited target files already exist in live repos are flagged
  as ``wired`` (or ``partial``) to eliminate stale duplicate work across waves.

Exits ``0`` when clean, ``1`` when inflation/drift/broken links are detected,
and ``2`` on input or usage error. Emits deterministic ``siso.os-map-audit/1``
JSON by default (or Markdown with ``--markdown``).
"""
from __future__ import annotations

import argparse
from collections import Counter
import datetime as dt
import json
from pathlib import Path
import re
import sys
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import shard_compiler  # noqa: E402

SCHEMA_AUDIT = "siso.os-map-audit/1"
SCHEMA_SNAPSHOT = "siso.os-map-snapshot/1"
DEFAULT_MAP_REL = "catalogs/os-coverage-map/os-map.json"
DEFAULT_SNAPSHOT_REL = "catalogs/os-coverage-map/evidence-snapshot.json"

HOMES = frozenset({"great-library", "bedrock", "agency-os", "agent-os"})
LABELS = (
    "unmapped",
    "mapped",
    "sourced",
    "partly in code",
    "code in every subdomain",
    "drilled",
)
REQUIRED_TARGET_KINDS = frozenset({"check", "drill", "runtime"})
SHARD_SHELVES_OS = ("security-os", "observability-sre-os")
SHARD_SHELVES_COMPILED = shard_compiler.SHARD_SHELVES

REPO_ALIASES = {
    "great-library": "great-library",
    "siso-os/great-library": "great-library",
    "siso-ecosystem": "siso-ecosystem",
    "siso-os/siso-ecosystem": "siso-ecosystem",
    "siso-os-ecosystem": "siso-ecosystem",
    "bedrock-machine": "bedrock-machine",
    "siso-os/bedrock-machine": "bedrock-machine",
    "agent-os": "agent-os",
    "siso-os/agent-os": "agent-os",
    "siso": "siso",
    "sisodias/siso": "siso",
}
CONSUMER_REPO_PREFIXES = {
    "great-library": "great-library",
    "bedrock": "siso-ecosystem",
    "siso-ecosystem": "siso-ecosystem",
    "bedrock-machine": "bedrock-machine",
    "agent-os": "agent-os",
    "agency-os": "siso",
    "siso": "siso",
}
LOCAL_DIR_CANDIDATES = {
    "great-library": ("great-library",),
    "siso-ecosystem": ("siso-ecosystem", "siso-os-ecosystem"),
    "bedrock-machine": ("bedrock-machine",),
    "agent-os": ("agent-os",),
    "siso": ("siso",),
}

EXPLICIT_REPO_PATH_RE = re.compile(
    r"\b(siso-ecosystem|bedrock-machine|agent-os|great-library|siso):([A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*)"
)
ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _load_json(path: Path) -> tuple[Any | None, str | None]:
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        return None, f"cannot read {path}: {exc}"
    try:
        return json.loads(raw), None
    except json.JSONDecodeError as exc:
        return None, f"invalid JSON in {path}: {exc}"


def _norm_repo(raw: str) -> str:
    return REPO_ALIASES.get(raw.strip().lower(), raw.strip())


def _norm_rel_path(raw: str) -> tuple[str | None, str | None]:
    cleaned = raw.strip().rstrip(".,;:)\"'`").rstrip("/")
    if not cleaned:
        return None, "empty path"
    if cleaned.startswith("/") or re.match(r"^[A-Za-z]:\\", cleaned):
        return None, f"absolute path not allowed: {raw!r}"
    if "\\" in cleaned or "\x00" in cleaned:
        return None, f"invalid path separator in {raw!r}"
    parts = cleaned.split("/")
    if any(p in ("", ".", "..") for p in parts):
        return None, f"non-canonical or traversal path not allowed: {raw!r}"
    return "/".join(parts), None


def _parse_evidence_ref(entry: str) -> tuple[str | None, str | None, str | None]:
    if not isinstance(entry, str) or ":" not in entry:
        return None, None, f"malformed evidence ref {entry!r} (expected repo:path)"
    raw_repo, _, raw_path = entry.partition(":")
    repo = _norm_repo(raw_repo)
    if not repo:
        return None, None, f"missing repo in evidence ref {entry!r}"
    norm_path, err = _norm_rel_path(raw_path)
    if err or norm_path is None:
        return None, None, f"invalid path in evidence ref {entry!r}: {err}"
    return repo, norm_path, None


def _valid_iso_date(value: Any) -> bool:
    if not isinstance(value, str) or not ISO_DATE_RE.match(value):
        return False
    try:
        dt.date.fromisoformat(value)
    except ValueError:
        return False
    return True


def _is_runnable_evidence(repo: str, rel_path: str) -> bool:
    """Library catalog shelves count as sourced material, not runnable code."""
    return not (repo == "great-library" and rel_path.startswith("catalogs/"))


NON_WIRING_CANDIDATE_EXACT = frozenset({
    "README.md",
    "docs",
    "crates",
    "packages",
    "bin",
    "ci",
    "engines",
    "catalogs",
    "schemas",
})


def _is_viable_wiring_candidate(repo: str, rel_path: str) -> bool:
    """Filter out generic docs/root-folder mentions from implicit shard wiring inference."""
    if not _is_runnable_evidence(repo, rel_path):
        return False
    if rel_path in NON_WIRING_CANDIDATE_EXACT:
        return False
    if rel_path.startswith(("docs/", "GOD-QUESTIONS/")):
        return False
    if rel_path.lower().endswith(".md"):
        return False
    return True


def build_snapshot_index(snapshot: dict[str, Any]) -> tuple[dict[str, dict[str, Any]] | None, list[str]]:
    """Build O(1) file and directory lookup tables from an offline snapshot JSON."""
    if not isinstance(snapshot, dict):
        return None, ["snapshot root must be a JSON object"]
    schema = snapshot.get("schema")
    if schema is not None and schema != SCHEMA_SNAPSHOT:
        return None, [f"unsupported snapshot schema {schema!r} (expected {SCHEMA_SNAPSHOT!r})"]
    repos = snapshot.get("repos")
    if not isinstance(repos, dict):
        return None, ["snapshot missing 'repos' object"]

    index: dict[str, dict[str, Any]] = {}
    errors: list[str] = []
    for raw_name, entry in sorted(repos.items()):
        name = _norm_repo(raw_name)
        if not isinstance(entry, dict):
            errors.append(f"snapshot repo {raw_name!r} must be an object")
            continue
        raw_paths = entry.get("paths")
        if not isinstance(raw_paths, list) or not all(isinstance(p, str) for p in raw_paths):
            errors.append(f"snapshot repo {raw_name!r} must have a list of string 'paths'")
            continue
        files: set[str] = set()
        dirs: set[str] = set()
        for rp in raw_paths:
            norm, err = _norm_rel_path(rp)
            if err or norm is None:
                errors.append(f"snapshot repo {raw_name!r}: {err}")
                continue
            files.add(norm)
            parts = norm.split("/")
            for i in range(1, len(parts)):
                dirs.add("/".join(parts[:i]))
        raw_dirs = entry.get("dirs", [])
        if isinstance(raw_dirs, list):
            for rd in raw_dirs:
                if isinstance(rd, str):
                    norm, err = _norm_rel_path(rd)
                    if not err and norm is not None:
                        dirs.add(norm)
        revision = entry.get("revision")
        if revision is not None and not isinstance(revision, str):
            errors.append(f"snapshot repo {raw_name!r} revision must be a string or null")
            revision = None
        index[name] = {
            "revision": revision,
            "files": frozenset(files),
            "dirs": frozenset(dirs),
        }
    if errors:
        return None, errors
    return index, []


def _resolve_local_repo_dir(repo: str, repos_root: Path) -> Path | None:
    for candidate in LOCAL_DIR_CANDIDATES.get(repo, (repo,)):
        path = repos_root / candidate
        if path.is_dir():
            return path
    return None


def repo_path_exists(
    repo: str,
    rel_path: str,
    *,
    root: Path,
    snapshot_index: dict[str, dict[str, Any]] | None,
    repos_root: Path | None,
) -> tuple[bool, str | None]:
    """Verify whether ``repo:rel_path`` exists in local tree, snapshot, or sibling checkout."""
    norm_repo = _norm_repo(repo)
    norm_path, err = _norm_rel_path(rel_path)
    if err or norm_path is None:
        return False, err or "invalid path"

    # Self-repo paths are always verified against the actual checkout on disk.
    if norm_repo == "great-library":
        candidate = root / norm_path
        if candidate.exists():
            return True, None
        return False, f"missing local path great-library:{norm_path}"

    if snapshot_index is not None:
        info = snapshot_index.get(norm_repo)
        if info is None:
            return False, f"repo {norm_repo!r} missing from snapshot"
        if norm_path in info["files"] or norm_path in info["dirs"]:
            return True, None
        return False, f"missing in snapshot {norm_repo}:{norm_path}"

    if repos_root is not None:
        repo_dir = _resolve_local_repo_dir(norm_repo, repos_root)
        if repo_dir is None:
            return False, f"missing local checkout for repo {norm_repo!r} under {repos_root}"
        if (repo_dir / norm_path).exists():
            return True, None
        return False, f"missing local path {norm_repo}:{norm_path}"

    return False, f"cannot verify external path {norm_repo}:{norm_path} without --snapshot or --repos-root"


def _load_os_shelf_shard_ids(root: Path) -> set[str]:
    ids: set[str] = set()
    for shelf in SHARD_SHELVES_OS:
        shards_dir = root / "catalogs" / shelf / "shards"
        if not shards_dir.is_dir():
            continue
        for path in sorted(shards_dir.rglob("*.shard.json")):
            data, err = _load_json(path)
            if not err and isinstance(data, dict) and isinstance(data.get("id"), str):
                ids.add(data["id"])
    return ids


def _finding(kind: str, message: str, *, scope: str = "os-map", target: str = "") -> dict[str, str]:
    return {
        "kind": kind,
        "scope": scope,
        "target": target,
        "message": message,
    }


def _compute_maturity(
    *,
    total: int,
    verified_sourced: int,
    verified_runnable: int,
    verified_drilled: int,
) -> tuple[int, str]:
    if total > 0 and verified_runnable == total and verified_drilled == total:
        return 5, LABELS[5]
    if total > 0 and verified_runnable == total:
        return 4, LABELS[4]
    if verified_runnable > 0:
        return 3, LABELS[3]
    if verified_sourced > 0:
        return 2, LABELS[2]
    return 1, LABELS[1]


def audit_os_map(
    doc: dict[str, Any],
    *,
    root: Path,
    snapshot_index: dict[str, dict[str, Any]] | None,
    repos_root: Path | None,
    allow_missing_external: bool = False,
) -> tuple[dict[str, Any], list[dict[str, str]]]:
    """Audit ``os-map.json`` structure, evidence paths, and anti-inflation maturity."""
    findings: list[dict[str, str]] = []
    if not isinstance(doc, dict):
        return {}, [_finding("invalid_schema", "os-map.json must be a JSON object")]

    systems = doc.get("systems")
    if not isinstance(systems, list):
        return {}, [_finding("invalid_schema", "os-map.json missing 'systems' list")]

    evidence_revisions = doc.get("evidence_revisions", {})
    if not isinstance(evidence_revisions, dict):
        findings.append(_finding("invalid_schema", "evidence_revisions must be an object"))
        evidence_revisions = {}

    if snapshot_index is not None:
        for repo, expected_rev in sorted(evidence_revisions.items()):
            info = snapshot_index.get(_norm_repo(repo))
            if info is None:
                continue
            snap_rev = info.get("revision")
            if isinstance(expected_rev, str) and isinstance(snap_rev, str) and snap_rev != expected_rev:
                findings.append(
                    _finding(
                        "revision_mismatch",
                        f"{repo} revision mismatch: map pins {expected_rev}, snapshot has {snap_rev}",
                        target=repo,
                    )
                )

    ids = [s.get("id") for s in systems if isinstance(s, dict)]
    numbers = [s.get("number") for s in systems if isinstance(s, dict)]
    if len(ids) != 13 or len(set(ids)) != 13 or numbers != list(range(1, 14)):
        findings.append(
            _finding(
                "invalid_system_list",
                f"expected 13 distinct systems numbered 1..13, got {len(ids)} ({len(set(ids))} distinct)",
            )
        )
    valid_system_ids = {i for i in ids if isinstance(i, str)}

    all_subdomains: list[str] = []
    for s in systems:
        if isinstance(s, dict) and isinstance(s.get("subdomains"), list):
            for sd in s["subdomains"]:
                if isinstance(sd, dict) and isinstance(sd.get("id"), str):
                    all_subdomains.append(sd["id"])
    for dup in sorted({sid for sid in all_subdomains if all_subdomains.count(sid) > 1}):
        findings.append(_finding("duplicate_subdomain", f"subdomain {dup!r} is listed more than once", target=dup))

    os_shard_ids = _load_os_shelf_shard_ids(root)
    system_reports: list[dict[str, Any]] = []
    total_subdomains = 0
    total_verified_runnable = 0
    total_evidence_refs = 0
    total_verified_evidence = 0
    inflation_count = 0
    drift_count = 0
    missing_evidence_count = 0

    for system in systems:
        if not isinstance(system, dict):
            findings.append(_finding("invalid_schema", "system entry must be an object"))
            continue
        sys_id = str(system.get("id", "<unknown>"))
        adr_homes = system.get("adr0031_homes")
        if not isinstance(adr_homes, dict) or set(adr_homes.keys()) != HOMES:
            findings.append(
                _finding("invalid_homes", f"{sys_id} does not declare the four ADR-0031 homes", target=sys_id)
            )
        for key in ("subdomains", "blindspots", "zero_token_compilation_targets", "next_research_targets"):
            if not system.get(key):
                findings.append(_finding("missing_section", f"{sys_id} has empty or missing {key}", target=sys_id))

        rows = system.get("subdomains", [])
        if not isinstance(rows, list):
            rows = []

        verified_sourced = 0
        verified_runnable = 0
        verified_drilled = 0
        missing_paths_for_sys: list[str] = []
        subdomain_reports: list[dict[str, Any]] = []

        for sd in rows:
            if not isinstance(sd, dict):
                findings.append(_finding("invalid_schema", f"{sys_id} has non-object subdomain", target=sys_id))
                continue
            sd_id = str(sd.get("id", "<unknown>"))
            owner = sd.get("owner")
            if owner not in valid_system_ids:
                findings.append(
                    _finding(
                        "broken_owner",
                        f"subdomain {sd_id!r} owned by unknown system {owner!r}",
                        target=f"{sys_id}.{sd_id}",
                    )
                )
            ev_list = sd.get("evidence", [])
            if not isinstance(ev_list, list):
                findings.append(
                    _finding("invalid_schema", f"{sys_id}.{sd_id} evidence must be a list", target=f"{sys_id}.{sd_id}")
                )
                ev_list = []

            sd_verified: list[str] = []
            sd_missing: list[str] = []
            sd_has_runnable = False

            for entry in ev_list:
                total_evidence_refs += 1
                repo, rel_path, parse_err = _parse_evidence_ref(entry)
                if parse_err or repo is None or rel_path is None:
                    missing_evidence_count += 1
                    sd_missing.append(str(entry))
                    findings.append(
                        _finding(
                            "missing_evidence_path",
                            f"{sys_id}.{sd_id}: {parse_err}",
                            target=f"{sys_id}.{sd_id}",
                        )
                    )
                    continue
                if repo != "great-library" and repo not in evidence_revisions:
                    findings.append(
                        _finding(
                            "unpinned_repo",
                            f"{sys_id}.{sd_id} cites unpinned repo {repo!r}: {entry}",
                            target=f"{sys_id}.{sd_id}",
                        )
                    )
                exists, why = repo_path_exists(
                    repo,
                    rel_path,
                    root=root,
                    snapshot_index=snapshot_index,
                    repos_root=repos_root,
                )
                if exists:
                    total_verified_evidence += 1
                    sd_verified.append(f"{repo}:{rel_path}")
                    if _is_runnable_evidence(repo, rel_path):
                        sd_has_runnable = True
                else:
                    if allow_missing_external and repo != "great-library":
                        continue
                    missing_evidence_count += 1
                    sd_missing.append(f"{repo}:{rel_path}")
                    missing_paths_for_sys.append(f"{repo}:{rel_path}")
                    findings.append(
                        _finding(
                            "missing_evidence_path",
                            f"{sys_id}.{sd_id} cites missing evidence {repo}:{rel_path} ({why})",
                            target=f"{sys_id}.{sd_id}",
                        )
                    )

            if sd_verified:
                verified_sourced += 1
            if sd_has_runnable:
                verified_runnable += 1

            # Optional dated drill receipt required for level 5 maturity
            sd_drilled = False
            drill_receipt = sd.get("drill_receipt")
            if drill_receipt is not None:
                if (
                    isinstance(drill_receipt, dict)
                    and _valid_iso_date(drill_receipt.get("date"))
                    and isinstance(drill_receipt.get("path"), str)
                ):
                    dr_repo, dr_path, dr_err = _parse_evidence_ref(drill_receipt["path"])
                    if not dr_err and dr_repo and dr_path:
                        dr_ok, dr_why = repo_path_exists(
                            dr_repo,
                            dr_path,
                            root=root,
                            snapshot_index=snapshot_index,
                            repos_root=repos_root,
                        )
                        if dr_ok and sd_has_runnable:
                            sd_drilled = True
                        else:
                            findings.append(
                                _finding(
                                    "missing_drill_receipt",
                                    f"{sys_id}.{sd_id} drill_receipt unavailable ({dr_why or 'no runnable code'})",
                                    target=f"{sys_id}.{sd_id}",
                                )
                            )
                else:
                    findings.append(
                        _finding(
                            "invalid_drill_receipt",
                            f"{sys_id}.{sd_id} drill_receipt must contain valid ISO 'date' and 'path'",
                            target=f"{sys_id}.{sd_id}",
                        )
                    )
            if sd_drilled:
                verified_drilled += 1

            subdomain_reports.append({
                "id": sd_id,
                "owner": owner,
                "verified_evidence": sd_verified,
                "missing_evidence": sd_missing,
                "has_runnable_evidence": sd_has_runnable,
                "has_drill_receipt": sd_drilled,
            })

        n_sub = len(rows)
        total_subdomains += n_sub
        total_verified_runnable += verified_runnable

        computed_level, computed_label = _compute_maturity(
            total=n_sub,
            verified_sourced=verified_sourced,
            verified_runnable=verified_runnable,
            verified_drilled=verified_drilled,
        )
        computed = {
            "level": computed_level,
            "label": computed_label,
            "subdomains": n_sub,
            "with_runnable_evidence": verified_runnable,
        }
        recorded = system.get("current_maturity")
        if not isinstance(recorded, dict):
            inflation_count += 1
            findings.append(
                _finding("invalid_schema", f"{sys_id} current_maturity must be an object", target=sys_id)
            )
            recorded_level = -1
            recorded_runnable = -1
            status = "invalid"
        else:
            recorded_level = recorded.get("level")
            recorded_runnable = recorded.get("with_runnable_evidence")
            if (
                isinstance(recorded_level, int) and recorded_level > computed_level
            ) or (
                isinstance(recorded_runnable, int) and recorded_runnable > verified_runnable
            ):
                inflation_count += 1
                status = "inflated"
                findings.append(
                    _finding(
                        "maturity_inflation",
                        f"{sys_id} recorded maturity {recorded} exceeds verified evidence {computed}",
                        target=sys_id,
                    )
                )
            elif recorded != computed:
                drift_count += 1
                status = "drift"
                findings.append(
                    _finding(
                        "maturity_drift",
                        f"{sys_id} recorded maturity {recorded} differs from computed {computed}",
                        target=sys_id,
                    )
                )
            else:
                status = "ok"

        targets = system.get("zero_token_compilation_targets", [])
        if isinstance(targets, list):
            kinds = {t.get("kind") for t in targets if isinstance(t, dict)}
            if kinds != REQUIRED_TARGET_KINDS:
                findings.append(
                    _finding(
                        "incomplete_targets",
                        f"{sys_id} compilation targets must cover check, drill, and runtime (got {sorted(str(k) for k in kinds)})",
                        target=sys_id,
                    )
                )
            for t in targets:
                if not isinstance(t, dict):
                    continue
                if t.get("home") not in HOMES:
                    findings.append(
                        _finding(
                            "invalid_target_home",
                            f"{sys_id} targets unknown home {t.get('home')!r}",
                            target=sys_id,
                        )
                    )
                shard_ref = t.get("shard")
                if shard_ref is not None and shard_ref not in os_shard_ids:
                    findings.append(
                        _finding(
                            "missing_target_shard",
                            f"{sys_id} targets missing OS shard {shard_ref!r}",
                            target=sys_id,
                        )
                    )

        system_reports.append({
            "number": system.get("number"),
            "id": sys_id,
            "status": status,
            "recorded_maturity": recorded,
            "computed_maturity": computed,
            "verified_sourced_subdomains": verified_sourced,
            "verified_drilled_subdomains": verified_drilled,
            "missing_evidence_paths": missing_paths_for_sys,
            "subdomains": subdomain_reports,
        })

    summary = {
        "systems": len(system_reports),
        "subdomains": total_subdomains,
        "with_runnable_evidence": total_verified_runnable,
        "evidence_refs": total_evidence_refs,
        "verified_evidence_refs": total_verified_evidence,
        "missing_evidence_refs": missing_evidence_count,
        "maturity_inflation_count": inflation_count,
        "maturity_drift_count": drift_count,
    }
    return {
        "summary": summary,
        "systems": system_reports,
    }, findings


def extract_shard_targets(shard: dict[str, Any]) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """Extract declared ``wired_in`` targets and explicit path-based candidate targets."""
    declared: list[dict[str, str]] = []
    seen_declared: set[tuple[str, str]] = set()
    raw_wired = shard.get("wired_in", [])
    if isinstance(raw_wired, list):
        for entry in raw_wired:
            if not isinstance(entry, dict):
                continue
            repo_raw = str(entry.get("repo", "")).strip()
            path_raw = str(entry.get("path", "")).strip()
            if not repo_raw or not path_raw:
                continue
            repo = _norm_repo(repo_raw)
            norm_path, err = _norm_rel_path(path_raw)
            if err or norm_path is None:
                declared.append({"repo": repo, "path": path_raw, "source": "wired_in"})
                continue
            key = (repo, norm_path)
            if key not in seen_declared:
                seen_declared.add(key)
                item = {"repo": repo, "path": norm_path, "source": "wired_in"}
                symbol = entry.get("symbol")
                if isinstance(symbol, str) and symbol:
                    item["symbol"] = symbol
                declared.append(item)

    candidates: list[dict[str, str]] = []
    seen_candidates: set[tuple[str, str]] = set()

    def _add_candidate(repo: str, path_raw: str, source: str) -> None:
        norm_path, err = _norm_rel_path(path_raw)
        if err or norm_path is None:
            return
        # Pure catalog shelves, generic READMEs, and root folders never infer runtime wiring.
        if not _is_viable_wiring_candidate(repo, norm_path):
            return
        key = (repo, norm_path)
        if key not in seen_candidates and key not in seen_declared:
            seen_candidates.add(key)
            candidates.append({"repo": repo, "path": norm_path, "source": source})

    # 1. Explicit repo:path references in shard text fields
    text_parts: list[str] = []
    for src in shard.get("sources", []) if isinstance(shard.get("sources"), list) else []:
        if isinstance(src, dict):
            text_parts.append(str(src.get("ref", "")))
            text_parts.append(str(src.get("note", "")))
    for bullet in shard.get("reasoning", []) if isinstance(shard.get("reasoning"), list) else []:
        text_parts.append(str(bullet))
    text_parts.append(str(shard.get("success_criteria", "")))
    text_parts.append(str(shard.get("falsifier", "")))
    blob = "\n".join(text_parts)
    for raw_repo, raw_path in EXPLICIT_REPO_PATH_RE.findall(blob):
        _add_candidate(_norm_repo(raw_repo), raw_path, "citation")

    # 2. Path-qualified target_consumers entries (e.g. bedrock/packages/formal)
    consumers = shard.get("target_consumers", [])
    if isinstance(consumers, list):
        for consumer in consumers:
            if not isinstance(consumer, str) or "/" not in consumer:
                continue
            prefix, _, rest = consumer.partition("/")
            mapped_repo = CONSUMER_REPO_PREFIXES.get(prefix.strip().lower())
            if mapped_repo and rest:
                _add_candidate(mapped_repo, rest, "target_consumer")

    candidates.sort(key=lambda c: (c["repo"], c["path"]))
    return declared, candidates


def audit_shards(
    root: Path,
    *,
    snapshot_index: dict[str, dict[str, Any]] | None,
    repos_root: Path | None,
) -> tuple[dict[str, Any], list[dict[str, str]]]:
    """Cross-check active compiled shards against live repo paths or offline snapshot."""
    findings: list[dict[str, str]] = []
    records: list[dict[str, Any]] = []
    cut_shards = 0
    declared_wired_shards = 0
    stale_unwired_candidates: list[str] = []
    stale_partial_candidates: list[str] = []
    status_counts: Counter[str] = Counter()
    by_os: dict[str, Counter[str]] = {}

    for shelf in SHARD_SHELVES_COMPILED:
        shards_dir = root / "catalogs" / shelf / "shards"
        if not shards_dir.is_dir():
            continue
        for path in sorted(shards_dir.rglob("*.shard.json")):
            shard, err = _load_json(path)
            if err or not isinstance(shard, dict):
                findings.append(
                    _finding(
                        "invalid_shard",
                        err or f"{path} must be a JSON object",
                        scope="shard-wiring",
                        target=str(path),
                    )
                )
                continue
            stage = str(shard.get("stage", ""))
            if stage == "cut":
                cut_shards += 1
                continue

            sid = str(shard.get("id", path.stem))
            enterprise_os = shard_compiler.classify_enterprise_os(shard)
            adr_domain = shard_compiler.classify_adr0031_domain(shard)
            declared, candidates = extract_shard_targets(shard)

            verified_declared: list[str] = []
            missing_declared: list[str] = []
            for target in declared:
                ok, why = repo_path_exists(
                    target["repo"],
                    target["path"],
                    root=root,
                    snapshot_index=snapshot_index,
                    repos_root=repos_root,
                )
                ref = f"{target['repo']}:{target['path']}"
                if ok:
                    verified_declared.append(ref)
                else:
                    missing_declared.append(ref)
                    findings.append(
                        _finding(
                            "broken_shard_wired_in",
                            f"shard {sid} declares wired_in {ref}, which could not be verified ({why})",
                            scope="shard-wiring",
                            target=sid,
                        )
                    )

            verified_candidates: list[str] = []
            missing_candidates: list[str] = []
            for target in candidates:
                ok, _ = repo_path_exists(
                    target["repo"],
                    target["path"],
                    root=root,
                    snapshot_index=snapshot_index,
                    repos_root=repos_root,
                )
                ref = f"{target['repo']}:{target['path']}"
                if ok:
                    verified_candidates.append(ref)
                else:
                    missing_candidates.append(ref)

            if declared:
                declared_wired_shards += 1
                if verified_declared and not missing_declared:
                    wiring_status = "wired"
                elif verified_declared:
                    wiring_status = "partial"
                else:
                    wiring_status = "unwired"
            elif candidates:
                if verified_candidates and not missing_candidates:
                    wiring_status = "wired"
                elif verified_candidates:
                    wiring_status = "partial"
                else:
                    wiring_status = "unwired"
            else:
                wiring_status = "unwired"

            is_stale_unwired = stage not in {"wired", "proven"} and wiring_status == "wired"
            is_stale_partial = stage not in {"wired", "proven"} and wiring_status == "partial"
            if is_stale_unwired:
                stale_unwired_candidates.append(sid)
            elif is_stale_partial:
                stale_partial_candidates.append(sid)

            status_counts[wiring_status] += 1
            by_os.setdefault(enterprise_os, Counter())[wiring_status] += 1

            records.append({
                "id": sid,
                "shelf": shelf,
                "stage": stage,
                "adr0031_domain": adr_domain,
                "enterprise_os": enterprise_os,
                "wiring_status": wiring_status,
                "declared_wired": bool(declared),
                "stale_unwired_candidate": is_stale_unwired,
                "verified_targets": sorted(set(verified_declared + verified_candidates)),
                "missing_targets": sorted(set(missing_declared + missing_candidates)),
            })

    records.sort(key=lambda r: (r["id"], r["shelf"]))
    unwired_stage_count = sum(1 for r in records if r["stage"] not in {"wired", "proven"})

    by_os_summary = {
        os_name: {
            "wired": by_os.get(os_name, Counter())["wired"],
            "partial": by_os.get(os_name, Counter())["partial"],
            "unwired": by_os.get(os_name, Counter())["unwired"],
        }
        for os_name in shard_compiler.ENTERPRISE_OS_TAXONOMY
    }

    return {
        "total_active_shards": len(records),
        "unwired_stage_shards": unwired_stage_count,
        "declared_wired_shards": declared_wired_shards,
        "cut_shards": cut_shards,
        "counts": {
            "wired": status_counts["wired"],
            "partial": status_counts["partial"],
            "unwired": status_counts["unwired"],
        },
        "stale_unwired_candidates": sorted(stale_unwired_candidates),
        "stale_partial_candidates": sorted(stale_partial_candidates),
        "by_enterprise_os": by_os_summary,
        "shards": records,
    }, findings


def run_audit(
    *,
    root: Path = ROOT,
    map_path: Path | None = None,
    snapshot_path: Path | None = None,
    repos_root: Path | None = None,
) -> dict[str, Any]:
    """Run full OS coverage map & shard wiring audit. Returns ``siso.os-map-audit/1`` dict."""
    resolved_root = root.resolve()
    resolved_map = (map_path or (resolved_root / DEFAULT_MAP_REL)).resolve()

    doc, err = _load_json(resolved_map)
    if err or not isinstance(doc, dict):
        raise ValueError(err or f"{resolved_map} must be a JSON object")

    snapshot_index: dict[str, dict[str, Any]] | None = None
    resolved_snapshot: Path | None = None
    mode = "self-only"
    if snapshot_path is not None:
        resolved_snapshot = snapshot_path.resolve()
        snap_doc, snap_err = _load_json(resolved_snapshot)
        if snap_err or not isinstance(snap_doc, dict):
            raise ValueError(snap_err or f"{resolved_snapshot} must be a JSON object")
        snapshot_index, snap_errors = build_snapshot_index(snap_doc)
        if snap_errors or snapshot_index is None:
            raise ValueError("; ".join(snap_errors))
        mode = "snapshot"
    elif repos_root is not None:
        if not repos_root.is_dir():
            raise ValueError(f"--repos-root directory does not exist: {repos_root}")
        repos_root = repos_root.resolve()
        mode = "repos-root"
    else:
        default_snap = resolved_root / DEFAULT_SNAPSHOT_REL
        if default_snap.is_file():
            resolved_snapshot = default_snap.resolve()
            snap_doc, snap_err = _load_json(resolved_snapshot)
            if snap_err or not isinstance(snap_doc, dict):
                raise ValueError(snap_err or f"{resolved_snapshot} must be a JSON object")
            snapshot_index, snap_errors = build_snapshot_index(snap_doc)
            if snap_errors or snapshot_index is None:
                raise ValueError("; ".join(snap_errors))
            mode = "snapshot"

    os_report, os_findings = audit_os_map(
        doc,
        root=resolved_root,
        snapshot_index=snapshot_index,
        repos_root=repos_root,
    )
    shard_report, shard_findings = audit_shards(
        resolved_root,
        snapshot_index=snapshot_index,
        repos_root=repos_root,
    )
    findings = sorted(
        os_findings + shard_findings,
        key=lambda f: (f["scope"], f["kind"], f["target"], f["message"]),
    )
    ok = len(findings) == 0
    return {
        "schema": SCHEMA_AUDIT,
        "ok": ok,
        "exit_code": 0 if ok else 1,
        "mode": mode,
        "evidence_revisions": dict(sorted(doc.get("evidence_revisions", {}).items()))
        if isinstance(doc.get("evidence_revisions"), dict)
        else {},
        "os_map": os_report,
        "shard_wiring": shard_report,
        "findings": findings,
    }


def render_markdown(report: dict[str, Any]) -> str:
    """Render concise Markdown summary of an ``siso.os-map-audit/1`` report."""
    summary = report["os_map"]["summary"]
    sw = report["shard_wiring"]
    lines = [
        "# OS Coverage Map & Shard Wiring Audit",
        "",
        f"- **Status**: {'PASS' if report['ok'] else 'FAIL'} (`{len(report['findings'])}` findings)",
        f"- **Mode**: `{report['mode']}`",
        f"- **OS Map**: {summary['systems']} systems, "
        f"{summary['with_runnable_evidence']}/{summary['subdomains']} subdomains with verified runnable code, "
        f"{summary['verified_evidence_refs']}/{summary['evidence_refs']} evidence refs verified",
        f"- **Shards**: {sw['total_active_shards']} active ({sw['unwired_stage_shards']} non-wired stage, "
        f"{sw['cut_shards']} cut) — "
        f"`{sw['counts']['wired']}` wired, `{sw['counts']['partial']}` partial, `{sw['counts']['unwired']}` unwired",
        "",
        "| # | OS | Status | Verified Runnable | Level |",
        "|---:|---|---|---:|---:|",
    ]
    for sys_rep in report["os_map"]["systems"]:
        comp = sys_rep["computed_maturity"]
        lines.append(
            f"| {sys_rep['number']} | `{sys_rep['id']}` | `{sys_rep['status']}` | "
            f"{comp['with_runnable_evidence']}/{comp['subdomains']} | L{comp['level']} {comp['label']} |"
        )
    if report["findings"]:
        lines.extend(["", "## Findings", ""])
        for f in report["findings"]:
            lines.append(f"- `{f['kind']}` ({f['target'] or f['scope']}): {f['message']}")
    return "\n".join(lines) + "\n"


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Audit catalogs/os-coverage-map/os-map.json and verify shard wired_in status offline."
    )
    parser.add_argument("--root", type=Path, default=ROOT, help="great-library repository root")
    parser.add_argument("--map", dest="map_path", type=Path, default=None, help="Path to os-map.json")
    source_group = parser.add_mutually_exclusive_group()
    source_group.add_argument("--snapshot", type=Path, default=None, help="Offline deterministic snapshot JSON")
    source_group.add_argument("--repos-root", type=Path, default=None, help="Local sibling repositories root")
    parser.add_argument("--json", action="store_true", help="Emit deterministic JSON report (default)")
    parser.add_argument("--markdown", action="store_true", help="Emit human-readable Markdown summary")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    try:
        report = run_audit(
            root=args.root,
            map_path=args.map_path,
            snapshot_path=args.snapshot,
            repos_root=args.repos_root,
        )
    except ValueError as exc:
        sys.stderr.write(f"os_map_audit: input error: {exc}\n")
        return 2

    if args.markdown and not args.json:
        sys.stdout.write(render_markdown(report))
    else:
        sys.stdout.write(json.dumps(report, indent=2, ensure_ascii=False, sort_keys=True) + "\n")
    return int(report["exit_code"])


if __name__ == "__main__":
    raise SystemExit(main())
