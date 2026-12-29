#!/usr/bin/env python3
"""Offline-First Upstream Graft-Drift & OSV Tombstone Checker for siso-os/great-library.

Zero-dependency Python 3.11+ stdlib gate (`siso.graft-drift/1`) that audits all
pinned OSS repositories/SHAs across `catalogs/*/index.json`, `catalogs/*/manifest.json`,
and `catalogs/*/entries.json` against an optional deterministic upstream status &
OSV/KEV snapshot (`--snapshot <json>`).

Detects and emits deterministic tombstones:
- `REVOKE_LICENSE_FLIP`: permissive pin flipped upstream to GPL/AGPL/LGPL/MPL/BUSL/SSPL/NONE
  or any SPDX outside `schemas/licence-allowlist.json`.
- `ARCHIVE_UPSTREAM`: upstream repository archived, deleted, disabled, or removed.
- `VULNERABLE_PIN`: known OSV / GitHub Advisory / CISA KEV vulnerability matching
  the pinned commit SHA, tag, or version.
- `STALE_PIN`: pinned entry older than `--max-age-days`.

Automatically maps every tombstoned repository/entry back to affected `siso.shard/1`
shards across `catalogs/*/shards/**/*.shard.json` for automatic re-verification.

Exit codes:
    0  clean (no drift or revocations)
    1  drift / revocation tombstones detected
    2  input / usage / schema error
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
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

SCHEMA_REPORT = "siso.graft-drift/1"
SCHEMA_SNAPSHOT = "siso.graft-drift-snapshot/1"
DEFAULT_MAX_AGE_DAYS = 180

TOMBSTONE_REVOKE_LICENSE_FLIP = "REVOKE_LICENSE_FLIP"
TOMBSTONE_ARCHIVE_UPSTREAM = "ARCHIVE_UPSTREAM"
TOMBSTONE_VULNERABLE_PIN = "VULNERABLE_PIN"
TOMBSTONE_STALE_PIN = "STALE_PIN"

ALL_TOMBSTONE_KINDS = (
    TOMBSTONE_REVOKE_LICENSE_FLIP,
    TOMBSTONE_ARCHIVE_UPSTREAM,
    TOMBSTONE_VULNERABLE_PIN,
    TOMBSTONE_STALE_PIN,
)

ARCHIVED_STATUSES = frozenset({"archived", "deleted", "disabled", "dmca", "gone", "404", "removed"})
NON_PERMISSIVE_FAMILIES = ("GPL", "AGPL", "LGPL", "MPL", "BUSL", "BSL", "SSPL", "FSL", "NONE", "NOASSERTION", "PROPRIETARY", "UNLICENSED")

GITHUB_SLUG_RE = re.compile(r"github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)", re.I)
ISO_DATE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})")
SEMVER_RE = re.compile(r"^v?(\d+)(?:\.(\d+))?(?:\.(\d+))?")
RANGE_PRED_RE = re.compile(r"^(<=|>=|<|>|==|=)\s*(.+)$")


class GraftDriftError(Exception):
    """Base error for graft-drift checker."""


class InvalidInputError(GraftDriftError):
    """Invalid CLI flags, missing files, or invalid JSON/schema (exit code 2)."""


def _extract_github_slug(text: str | None) -> str | None:
    if not text or not isinstance(text, str):
        return None
    m = GITHUB_SLUG_RE.search(text)
    if not m:
        return None
    slug = m.group(1).rstrip("/").lower()
    if slug.endswith(".git"):
        slug = slug[:-4]
    parts = slug.split("/")
    if len(parts) >= 2:
        return f"{parts[0]}/{parts[1]}"
    return None


def _norm_repo(raw: str | None) -> str | None:
    if not raw or not isinstance(raw, str):
        return None
    slug = _extract_github_slug(raw)
    if slug:
        return slug
    cleaned = raw.strip().lower().strip("/")
    if cleaned.endswith(".git"):
        cleaned = cleaned[:-4]
    if "/" in cleaned and len(cleaned.split("/")) == 2 and " " not in cleaned:
        return cleaned
    return None


def _parse_iso_date(value: Any) -> dt.date | None:
    if not isinstance(value, str):
        return None
    m = ISO_DATE_RE.match(value.strip())
    if not m:
        return None
    try:
        return dt.date.fromisoformat(m.group(1))
    except ValueError:
        return None


def _parse_semver(raw: str) -> tuple[int, int, int] | None:
    m = SEMVER_RE.match(raw.strip())
    if not m:
        return None
    major = int(m.group(1))
    minor = int(m.group(2) or 0)
    patch = int(m.group(3) or 0)
    return (major, minor, patch)


def _version_matches(pinned_version: str, spec: str) -> bool:
    """Match a pinned version string against an exact version or comparator predicate."""
    spec_clean = spec.strip()
    if spec_clean == "*":
        return True
    pin_clean = pinned_version.strip().lstrip("vV")
    if pin_clean.lower() == spec_clean.lstrip("vV").lower():
        return True
    # Support comma-separated AND predicates like ">=1.0.0,<1.2.4"
    parts = [p.strip() for p in spec_clean.split(",") if p.strip()]
    if not parts:
        return False
    pin_sv = _parse_semver(pinned_version)
    if pin_sv is None:
        return False
    matched_any_pred = False
    for part in parts:
        m = RANGE_PRED_RE.match(part)
        if not m:
            if _parse_semver(part) == pin_sv:
                matched_any_pred = True
                continue
            return False
        matched_any_pred = True
        op, target = m.group(1), m.group(2)
        target_sv = _parse_semver(target)
        if target_sv is None:
            return False
        if op == "<" and not (pin_sv < target_sv):
            return False
        if op == "<=" and not (pin_sv <= target_sv):
            return False
        if op == ">" and not (pin_sv > target_sv):
            return False
        if op == ">=" and not (pin_sv >= target_sv):
            return False
        if op in ("=", "==") and not (pin_sv == target_sv):
            return False
    return matched_any_pred


def _commit_matches(pinned_sha: str | None, candidate: str) -> bool:
    if not pinned_sha or not candidate:
        return False
    p = pinned_sha.strip().lower()
    c = candidate.strip().lower()
    if p == c:
        return True
    # Allow unambiguous prefix match (>= 7 hex chars)
    if len(c) >= 7 and len(p) >= 7 and (p.startswith(c) or c.startswith(p)):
        return True
    return False


def _load_allowlist(root: Path) -> tuple[frozenset[str], frozenset[str]]:
    path = root / "schemas" / "licence-allowlist.json"
    if not path.is_file():
        raise InvalidInputError(f"missing licence allowlist: {path}")
    try:
        data = json.loads(path.read_bytes())
        allowed = frozenset(str(x) for x in data["allowed"])
        ref_only = frozenset(str(x) for x in data.get("reference_only_spdx", []))
        return allowed, ref_only
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise InvalidInputError(f"invalid licence allowlist {path}: {exc}") from exc


def _classify_license_family(spdx: str) -> str:
    upper = spdx.strip().upper()
    if not upper or upper in {"NONE", "NOASSERTION", "UNLICENSED"}:
        return "NONE"
    for fam in NON_PERMISSIVE_FAMILIES:
        if upper == fam or upper.startswith(fam + "-") or upper.startswith(fam + "."):
            return fam
    return upper


def discover_pins(root: Path, *, shelf_filter: str | None = None) -> list[dict[str, Any]]:
    """Discover all pinned OSS repositories/SHAs across index.json, manifest.json, and entries.json."""
    catalogs_dir = root / "catalogs"
    if not catalogs_dir.is_dir():
        raise InvalidInputError(f"catalogs directory not found: {catalogs_dir}")

    pins: list[dict[str, Any]] = []
    seen_pin_keys: set[tuple[str, str, str]] = set()

    def _add(pin: dict[str, Any]) -> None:
        if shelf_filter and pin["shelf"] != shelf_filter:
            return
        key = (pin["shelf"], pin["source_kind"], pin["entry_id"])
        if key in seen_pin_keys:
            return
        seen_pin_keys.add(key)
        pins.append(pin)

    # 1. catalogs/*/index.json (permissive_oss_repos)
    for path in sorted(catalogs_dir.glob("*/index.json")):
        shelf = path.parent.name
        if shelf_filter and shelf != shelf_filter:
            continue
        try:
            doc = json.loads(path.read_bytes())
        except (OSError, ValueError) as exc:
            raise InvalidInputError(f"invalid JSON in {path}: {exc}") from exc
        if not isinstance(doc, dict):
            continue
        rel = path.relative_to(root).as_posix()
        for item in doc.get("permissive_oss_repos", []) or []:
            if not isinstance(item, dict):
                continue
            repo = _norm_repo(item.get("repo")) or _norm_repo(item.get("url"))
            if not repo:
                continue
            entry_id = str(item.get("id", repo))
            spdx = str(item.get("licence", item.get("license", doc.get("licence", "")))).strip()
            sha = str(item.get("commit", "")).strip() or None
            tag = str(item.get("tag", "")).strip() or None
            version = str(item.get("version", "")).strip() or None
            pinned_date = (
                str(item.get("retrieved_at") or item.get("pinned_at") or item.get("verified_at") or "").strip() or None
            )
            _add({
                "shelf": shelf,
                "source_kind": "index.json",
                "source_path": f"{rel}#{entry_id}",
                "entry_id": entry_id,
                "repo": repo,
                "url": str(item.get("url", f"https://github.com/{repo}")),
                "pinned_spdx": spdx,
                "pinned_sha": sha,
                "pinned_tag": tag,
                "pinned_version": version,
                "pinned_date": pinned_date,
                "shelf_state": "held-here",
            })

    # 2. catalogs/*/manifest.json (pointer repos)
    for path in sorted(catalogs_dir.glob("*/manifest.json")):
        shelf = path.parent.name
        if shelf_filter and shelf != shelf_filter:
            continue
        try:
            doc = json.loads(path.read_bytes())
        except (OSError, ValueError) as exc:
            raise InvalidInputError(f"invalid JSON in {path}: {exc}") from exc
        if not isinstance(doc, dict):
            continue
        ptr = doc.get("pointer")
        if not isinstance(ptr, dict):
            continue
        repo = _norm_repo(ptr.get("url"))
        if not repo:
            continue
        rel = path.relative_to(root).as_posix()
        spdx = str(ptr.get("licence", doc.get("licence", ""))).strip()
        sha = str(ptr.get("commit", "")).strip() or None
        _add({
            "shelf": shelf,
            "source_kind": "manifest.json",
            "source_path": rel,
            "entry_id": f"manifest:{shelf}",
            "repo": repo,
            "url": str(ptr.get("url", "")),
            "pinned_spdx": spdx,
            "pinned_sha": sha,
            "pinned_tag": str(ptr.get("tag", "")).strip() or None,
            "pinned_version": str(ptr.get("version", "")).strip() or None,
            "pinned_date": str(ptr.get("retrieved_at", "")).strip() or None,
            "shelf_state": str(doc.get("state", "pointer")),
        })

    # 3. catalogs/*/entries.json (external GitHub pinned citations)
    for path in sorted(catalogs_dir.glob("*/entries.json")):
        shelf = path.parent.name
        if shelf_filter and shelf != shelf_filter:
            continue
        try:
            doc = json.loads(path.read_bytes())
        except (OSError, ValueError) as exc:
            raise InvalidInputError(f"invalid JSON in {path}: {exc}") from exc
        if not isinstance(doc, dict):
            continue
        rel = path.relative_to(root).as_posix()
        for item in doc.get("entries", []) or []:
            if not isinstance(item, dict):
                continue
            cit = item.get("citation")
            if not isinstance(cit, dict):
                continue
            repo = _norm_repo(cit.get("url"))
            if not repo or repo == "siso-os/great-library":
                continue
            entry_id = str(item.get("id", repo))
            spdx = str(cit.get("licence", cit.get("license", ""))).strip()
            sha = str(cit.get("commit", "")).strip() or None
            locator = str(cit.get("locator", ""))
            tag = None
            version = None
            m_tag = re.search(r"\btag:([^\s,;]+)", locator)
            if m_tag:
                tag = m_tag.group(1)
                version = tag
            _add({
                "shelf": shelf,
                "source_kind": "entries.json",
                "source_path": f"{rel}#{entry_id}",
                "entry_id": entry_id,
                "repo": repo,
                "url": str(cit.get("url", "")),
                "pinned_spdx": spdx,
                "pinned_sha": sha,
                "pinned_tag": tag,
                "pinned_version": version,
                "pinned_date": str(cit.get("retrieved_at", "")).strip() or None,
                "shelf_state": "held-here",
            })

    pins.sort(key=lambda p: (p["shelf"], p["source_kind"], p["repo"], p["entry_id"]))
    return pins


def index_shard_repo_refs(root: Path) -> tuple[dict[str, list[dict[str, str]]], dict[str, dict[str, str]]]:
    """Map every GitHub repo slug (and entry ID) referenced by active siso.shard/1 files."""
    catalogs_dir = root / "catalogs"
    repo_to_shards: dict[str, list[dict[str, str]]] = defaultdict(list)
    shards_by_id: dict[str, dict[str, str]] = {}

    for path in sorted(catalogs_dir.glob("*/shards/**/*.shard.json")):
        try:
            shard = json.loads(path.read_bytes())
        except (OSError, ValueError):
            continue
        if not isinstance(shard, dict) or shard.get("stage") == "cut":
            continue
        sid = str(shard.get("id", path.stem))
        shelf = path.relative_to(catalogs_dir).parts[0]
        rel = path.relative_to(root).as_posix()
        meta = {
            "shard_id": sid,
            "shelf": shelf,
            "path": rel,
            "stage": str(shard.get("stage", "")),
            "title": str(shard.get("title", sid)),
        }
        shards_by_id[sid] = meta

        found_repos: set[str] = set()
        for src in shard.get("sources", []) or []:
            if not isinstance(src, dict):
                continue
            for field in ("ref", "note"):
                for m in GITHUB_SLUG_RE.finditer(str(src.get(field, ""))):
                    slug = _norm_repo("github.com/" + m.group(1))
                    if slug:
                        found_repos.add(slug)
        for text_chunk in [
            str(shard.get("why_10x", "")),
            " ".join(str(r) for r in shard.get("reasoning", []) or []),
        ]:
            for m in GITHUB_SLUG_RE.finditer(text_chunk):
                slug = _norm_repo("github.com/" + m.group(1))
                if slug:
                    found_repos.add(slug)

        for repo in sorted(found_repos):
            repo_to_shards[repo].append(meta)

    for repo in repo_to_shards:
        repo_to_shards[repo].sort(key=lambda m: (m["shelf"], m["shard_id"]))
    return dict(repo_to_shards), shards_by_id


def load_snapshot(path: Path) -> dict[str, Any]:
    """Load and strictly validate an upstream status + OSV/KEV snapshot JSON."""
    if not path.is_file():
        raise InvalidInputError(f"snapshot file not found: {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise InvalidInputError(f"failed to parse snapshot JSON {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise InvalidInputError(f"snapshot root must be a JSON object: {path}")

    schema = data.get("schema")
    if schema is not None and schema != SCHEMA_SNAPSHOT:
        raise InvalidInputError(f"unsupported snapshot schema {schema!r} (expected {SCHEMA_SNAPSHOT!r})")

    raw_repos = data.get("repos", {})
    if not isinstance(raw_repos, dict):
        raise InvalidInputError("snapshot 'repos' must be a JSON object")

    raw_advisories = data.get("advisories", [])
    if not isinstance(raw_advisories, list):
        raise InvalidInputError("snapshot 'advisories' must be a JSON list")

    repos_norm: dict[str, dict[str, Any]] = {}
    for key, val in raw_repos.items():
        if not isinstance(val, dict):
            raise InvalidInputError(f"snapshot repos[{key!r}] must be an object")
        norm = _norm_repo(key)
        if not norm:
            raise InvalidInputError(f"snapshot repos key {key!r} is not a valid owner/repo slug")
        repos_norm[norm] = val

    advisories_by_repo: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for repo_slug, info in repos_norm.items():
        repo_advs = info.get("advisories", [])
        if repo_advs is not None:
            if not isinstance(repo_advs, list):
                raise InvalidInputError(f"snapshot repos[{repo_slug!r}].advisories must be a list")
            for adv in repo_advs:
                if not isinstance(adv, dict):
                    raise InvalidInputError(f"snapshot advisory in {repo_slug!r} must be an object")
                advisories_by_repo[repo_slug].append(adv)

    for idx, adv in enumerate(raw_advisories):
        if not isinstance(adv, dict):
            raise InvalidInputError(f"snapshot advisories[{idx}] must be an object")
        repo_slug = _norm_repo(adv.get("repo"))
        if not repo_slug:
            raise InvalidInputError(f"snapshot advisories[{idx}] missing valid 'repo' field")
        advisories_by_repo[repo_slug].append(adv)

    return {
        "schema": schema or SCHEMA_SNAPSHOT,
        "observed_at": data.get("observed_at"),
        "repos": repos_norm,
        "advisories_by_repo": dict(advisories_by_repo),
    }


def _advisory_matches_pin(adv: dict[str, Any], pin: dict[str, Any], snap_repo: dict[str, Any] | None) -> tuple[bool, str]:
    """Determine if an OSV/KEV advisory matches a pinned commit, tag, or version."""
    pinned_sha = pin.get("pinned_sha")
    pinned_tag = pin.get("pinned_tag") or (str(snap_repo.get("pinned_tag", "")).strip() if snap_repo else None)
    pinned_ver = pin.get("pinned_version") or (str(snap_repo.get("pinned_version", "")).strip() if snap_repo else None) or pinned_tag

    fixed_in = str(adv.get("fixed_in", "")).strip()
    if fixed_in:
        if pinned_sha and _commit_matches(pinned_sha, fixed_in):
            return False, ""
        if pinned_ver and _parse_semver(pinned_ver) and _parse_semver(fixed_in):
            if _parse_semver(pinned_ver) >= _parse_semver(fixed_in):
                return False, ""

    affected_commits = adv.get("affected_commits", []) or []
    affected_tags = adv.get("affected_tags", []) or []
    affected_versions = adv.get("affected_versions", []) or []

    for c in affected_commits:
        if isinstance(c, str) and _commit_matches(pinned_sha, c):
            return True, f"pinned commit {pinned_sha} matches affected commit {c}"

    if pinned_tag:
        for t in affected_tags:
            if isinstance(t, str) and t.strip().lower() == pinned_tag.strip().lower():
                return True, f"pinned tag {pinned_tag} matches affected tag {t}"

    if pinned_ver:
        for v in affected_versions:
            if isinstance(v, str) and _version_matches(pinned_ver, v):
                return True, f"pinned version {pinned_ver} matches affected version spec {v!r}"

    # Wildcard / unpinned advisory explicitly targeting all commits/versions of the repo
    if "*" in affected_commits or "*" in affected_versions or adv.get("affects_all") is True:
        return True, "advisory affects all pinned revisions of repository"

    return False, ""


def check_graft_drift(
    root: Path = ROOT,
    *,
    snapshot_path: Path | None = None,
    snapshot_data: dict[str, Any] | None = None,
    max_age_days: int = DEFAULT_MAX_AGE_DAYS,
    as_of: dt.date | None = None,
    shelf_filter: str | None = None,
) -> dict[str, Any]:
    """Run deterministic offline + snapshot-driven graft-drift & tombstone verification."""
    if max_age_days < 0:
        raise InvalidInputError("--max-age-days must be >= 0")

    allowed, ref_only = _load_allowlist(root)
    pins = discover_pins(root, shelf_filter=shelf_filter)
    repo_to_shards, _ = index_shard_repo_refs(root)

    snapshot: dict[str, Any] | None = None
    if snapshot_path is not None:
        snapshot = load_snapshot(snapshot_path)
    elif snapshot_data is not None:
        # Validate inline snapshot dicts with the same strict rules
        repos_norm: dict[str, dict[str, Any]] = {}
        advisories_by_repo: dict[str, list[dict[str, Any]]] = defaultdict(list)
        if snapshot_data.get("schema") not in (None, SCHEMA_SNAPSHOT):
            raise InvalidInputError(f"unsupported snapshot schema {snapshot_data.get('schema')!r}")
        for k, v in (snapshot_data.get("repos") or {}).items():
            norm = _norm_repo(k)
            if not norm or not isinstance(v, dict):
                raise InvalidInputError(f"invalid snapshot repo entry {k!r}")
            repos_norm[norm] = v
            for adv in v.get("advisories", []) or []:
                advisories_by_repo[norm].append(adv)
        for adv in snapshot_data.get("advisories", []) or []:
            norm = _norm_repo(adv.get("repo"))
            if not norm:
                raise InvalidInputError("snapshot advisory missing valid 'repo'")
            advisories_by_repo[norm].append(adv)
        snapshot = {
            "schema": SCHEMA_SNAPSHOT,
            "observed_at": snapshot_data.get("observed_at"),
            "repos": repos_norm,
            "advisories_by_repo": dict(advisories_by_repo),
        }

    if as_of is None:
        snap_obs = _parse_iso_date(snapshot["observed_at"]) if snapshot else None
        as_of = snap_obs or dt.datetime.now(dt.timezone.utc).date()

    tombstones: list[dict[str, Any]] = []
    affected_shards_map: dict[str, dict[str, Any]] = {}

    def _emit_tombstone(
        *,
        kind: str,
        severity: str,
        action: str,
        pin: dict[str, Any],
        reason: str,
        details: dict[str, Any],
    ) -> None:
        linked_shards = repo_to_shards.get(pin["repo"], [])
        shard_ids = [s["shard_id"] for s in linked_shards]
        tid = f"tombstone:{kind.lower()}:{pin['shelf']}:{pin['entry_id']}"
        if kind == TOMBSTONE_VULNERABLE_PIN and details.get("advisory_id"):
            tid = f"{tid}:{details['advisory_id']}"

        entry = {
            "id": tid,
            "kind": kind,
            "severity": severity,
            "action": action,
            "shelf": pin["shelf"],
            "source_kind": pin["source_kind"],
            "source_path": pin["source_path"],
            "entry_id": pin["entry_id"],
            "repo": pin["repo"],
            "pinned_sha": pin["pinned_sha"],
            "pinned_spdx": pin["pinned_spdx"],
            "reason": reason,
            "details": details,
            "affected_shards": shard_ids,
        }
        tombstones.append(entry)

        for sm in linked_shards:
            sid = sm["shard_id"]
            if sid not in affected_shards_map:
                affected_shards_map[sid] = {
                    "shard_id": sid,
                    "shelf": sm["shelf"],
                    "path": sm["path"],
                    "stage": sm["stage"],
                    "action": "reverify",
                    "tombstone_kinds": set(),
                    "tombstone_ids": [],
                    "repos": set(),
                }
            affected_shards_map[sid]["tombstone_kinds"].add(kind)
            affected_shards_map[sid]["tombstone_ids"].append(tid)
            affected_shards_map[sid]["repos"].add(pin["repo"])

    for pin in pins:
        repo = pin["repo"]
        pinned_spdx = pin["pinned_spdx"]
        is_pointer = pin["shelf_state"] == "pointer"

        # 0. Offline allowlist check on held-here pins
        if not is_pointer and pinned_spdx and pinned_spdx not in allowed:
            fam = _classify_license_family(pinned_spdx)
            _emit_tombstone(
                kind=TOMBSTONE_REVOKE_LICENSE_FLIP,
                severity="CRITICAL",
                action="REVOKE_AND_QUARANTINE",
                pin=pin,
                reason=f"held-here pin {repo} declares non-permissive SPDX {pinned_spdx} ({fam})",
                details={
                    "pinned_spdx": pinned_spdx,
                    "upstream_spdx": pinned_spdx,
                    "license_family": fam,
                    "reference_only": pinned_spdx in ref_only,
                },
            )

        snap_repo = snapshot["repos"].get(repo) if snapshot else None
        snap_advs = snapshot["advisories_by_repo"].get(repo, []) if snapshot else []

        # 1. License flip check against upstream snapshot
        if snap_repo is not None:
            raw_up_spdx = snap_repo.get("spdx", snap_repo.get("licence", snap_repo.get("license")))
            if raw_up_spdx is not None:
                up_spdx = str(raw_up_spdx).strip() or "NONE"
                if up_spdx not in allowed and (not is_pointer or pinned_spdx in allowed):
                    fam = _classify_license_family(up_spdx)
                    _emit_tombstone(
                        kind=TOMBSTONE_REVOKE_LICENSE_FLIP,
                        severity="CRITICAL",
                        action="REVOKE_AND_QUARANTINE",
                        pin=pin,
                        reason=f"upstream license flipped from {pinned_spdx or 'UNKNOWN'} to {up_spdx} ({fam})",
                        details={
                            "pinned_spdx": pinned_spdx,
                            "upstream_spdx": up_spdx,
                            "license_family": fam,
                            "reference_only": up_spdx in ref_only,
                        },
                    )

            # 2. Archived / deleted upstream repository check
            up_status = str(snap_repo.get("status", "active")).strip().lower()
            is_archived = bool(snap_repo.get("archived")) or up_status == "archived"
            is_deleted = bool(snap_repo.get("deleted")) or up_status in (ARCHIVED_STATUSES - {"archived"})
            if is_archived or is_deleted:
                state_label = "deleted" if is_deleted else "archived"
                _emit_tombstone(
                    kind=TOMBSTONE_ARCHIVE_UPSTREAM,
                    severity="HIGH",
                    action="FREEZE_AND_FIND_REPLACEMENT",
                    pin=pin,
                    reason=f"upstream repository {repo} is {state_label} (status={up_status})",
                    details={
                        "archived": is_archived,
                        "deleted": is_deleted,
                        "upstream_status": up_status,
                        "archived_at": snap_repo.get("archived_at"),
                    },
                )

        # 3. OSV / KEV advisory matching
        for adv in snap_advs:
            matched, why = _advisory_matches_pin(adv, pin, snap_repo)
            if not matched:
                continue
            adv_id = str(adv.get("id", adv.get("cve", "UNKNOWN-ADVISORY")))
            is_kev = bool(adv.get("kev")) or str(adv.get("source", "")).upper() == "CISA-KEV"
            raw_sev = str(adv.get("severity", "HIGH")).upper()
            severity = "CRITICAL" if is_kev else raw_sev
            _emit_tombstone(
                kind=TOMBSTONE_VULNERABLE_PIN,
                severity=severity,
                action="PATCH_OR_REVOKE",
                pin=pin,
                reason=f"{adv_id} ({'CISA-KEV' if is_kev else severity}): {why}",
                details={
                    "advisory_id": adv_id,
                    "cve": adv.get("cve"),
                    "source": adv.get("source", "OSV"),
                    "kev": is_kev,
                    "summary": adv.get("summary", ""),
                    "fixed_in": adv.get("fixed_in"),
                },
            )

        # 4. Staleness check (commit_date / retrieved_at vs --max-age-days)
        pin_date = _parse_iso_date(snap_repo.get("commit_date")) if snap_repo else None
        if pin_date is None:
            pin_date = _parse_iso_date(pin.get("pinned_date"))
        age_days: int | None = None
        if snap_repo and isinstance(snap_repo.get("pin_age_days"), int):
            age_days = int(snap_repo["pin_age_days"])
        elif pin_date is not None:
            age_days = (as_of - pin_date).days

        if age_days is not None and age_days > max_age_days:
            _emit_tombstone(
                kind=TOMBSTONE_STALE_PIN,
                severity="MEDIUM",
                action="REVERIFY_PIN",
                pin=pin,
                reason=f"pinned revision for {repo} is {age_days} days old (exceeds max_age_days={max_age_days})",
                details={
                    "age_days": age_days,
                    "max_age_days": max_age_days,
                    "pin_date": pin_date.isoformat() if pin_date else None,
                    "as_of": as_of.isoformat(),
                    "head_sha": snap_repo.get("head_sha") if snap_repo else None,
                },
            )

    # Strictly deterministic ordering
    severity_rank = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}
    tombstones.sort(
        key=lambda t: (
            severity_rank.get(t["severity"], 9),
            t["kind"],
            t["shelf"],
            t["repo"],
            t["entry_id"],
            t["id"],
        )
    )

    affected_shards: list[dict[str, Any]] = []
    for sid in sorted(affected_shards_map):
        row = affected_shards_map[sid]
        affected_shards.append({
            "shard_id": row["shard_id"],
            "shelf": row["shelf"],
            "path": row["path"],
            "stage": row["stage"],
            "action": row["action"],
            "tombstone_kinds": sorted(row["tombstone_kinds"]),
            "tombstone_ids": sorted(set(row["tombstone_ids"])),
            "repos": sorted(row["repos"]),
        })

    by_kind = {k: 0 for k in ALL_TOMBSTONE_KINDS}
    by_kind.update(Counter(t["kind"] for t in tombstones))

    by_source_kind = dict(sorted(Counter(p["source_kind"] for p in pins).items()))
    by_shelf = dict(sorted(Counter(p["shelf"] for p in pins).items()))

    status = "clean" if not tombstones else "drift_detected"
    return {
        "schema": SCHEMA_REPORT,
        "status": status,
        "as_of": as_of.isoformat(),
        "max_age_days": max_age_days,
        "snapshot_used": str(snapshot_path) if snapshot_path else ("inline" if snapshot_data is not None else None),
        "summary": {
            "pins_checked": len(pins),
            "unique_repos": len({p["repo"] for p in pins}),
            "tombstones_total": len(tombstones),
            "by_kind": by_kind,
            "affected_shards_total": len(affected_shards),
            "pins_by_source_kind": by_source_kind,
            "pins_by_shelf": by_shelf,
        },
        "tombstones": tombstones,
        "affected_shards": affected_shards,
    }


def render_markdown(report: dict[str, Any]) -> str:
    s = report["summary"]
    lines = [
        "# Upstream Graft-Drift & OSV Tombstone Report",
        "",
        f"- **Status**: `{report['status']}` (`as_of={report['as_of']}`, `max_age_days={report['max_age_days']}`)",
        f"- **Pins checked**: {s['pins_checked']} across {s['unique_repos']} unique OSS repositories",
        f"- **Tombstones emitted**: {s['tombstones_total']} "
        f"(license flips: {s['by_kind'][TOMBSTONE_REVOKE_LICENSE_FLIP]}, "
        f"archived: {s['by_kind'][TOMBSTONE_ARCHIVE_UPSTREAM]}, "
        f"vulnerable: {s['by_kind'][TOMBSTONE_VULNERABLE_PIN]}, "
        f"stale: {s['by_kind'][TOMBSTONE_STALE_PIN]})",
        f"- **Affected `siso.shard/1` targets for re-verification**: {s['affected_shards_total']}",
    ]
    if report["tombstones"]:
        lines.extend([
            "",
            "## Tombstones",
            "",
            "| Kind | Severity | Shelf | Repo | Action | Reason |",
            "|---|---|---|---|---|---|",
        ])
        for t in report["tombstones"]:
            reason = t["reason"].replace("|", r"\|")
            lines.append(
                f"| `{t['kind']}` | `{t['severity']}` | `{t['shelf']}` | `{t['repo']}` | `{t['action']}` | {reason} |"
            )
    if report["affected_shards"]:
        lines.extend([
            "",
            "## Affected Shards Flagged for Re-Verification",
            "",
            "| Shard ID | Shelf | Tombstone Kinds | Repos |",
            "|---|---|---|---|",
        ])
        for sh in report["affected_shards"]:
            kinds = ", ".join(f"`{k}`" for k in sh["tombstone_kinds"])
            repos = ", ".join(f"`{r}`" for r in sh["repos"])
            lines.append(f"| `{sh['shard_id']}` | `{sh['shelf']}` | {kinds} | {repos} |")
    return "\n".join(lines) + "\n"


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python3 -m engines.library.graft_drift",
        description="Offline-first upstream graft-drift, license flip, and OSV/KEV tombstone checker.",
    )
    parser.add_argument("--root", type=Path, default=ROOT, help="Repository root (default: auto-detected)")
    parser.add_argument("--snapshot", type=Path, default=None, help="Optional upstream status/OSV snapshot JSON")
    parser.add_argument(
        "--max-age-days",
        type=int,
        default=DEFAULT_MAX_AGE_DAYS,
        help=f"Maximum allowed pin age in days before STALE_PIN (default: {DEFAULT_MAX_AGE_DAYS})",
    )
    parser.add_argument("--as-of", default=None, help="Reference ISO date YYYY-MM-DD for deterministic age checks")
    parser.add_argument("--shelf", default=None, help="Restrict audit to a single catalog shelf")
    parser.add_argument("--write-tombstones", type=Path, default=None, help="Write emitted tombstones to JSONL file")
    parser.add_argument("--json", action="store_true", help="Emit deterministic siso.graft-drift/1 JSON (default)")
    parser.add_argument("--markdown", action="store_true", help="Emit deterministic Markdown summary report")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    try:
        args = _parse_args(sys.argv[1:] if argv is None else argv)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 2

    as_of_date: dt.date | None = None
    if args.as_of is not None:
        as_of_date = _parse_iso_date(args.as_of)
        if as_of_date is None or len(args.as_of.strip()) != 10:
            sys.stderr.write(f"error: invalid --as-of date {args.as_of!r} (expected YYYY-MM-DD)\n")
            return 2

    try:
        report = check_graft_drift(
            args.root,
            snapshot_path=args.snapshot,
            max_age_days=args.max_age_days,
            as_of=as_of_date,
            shelf_filter=args.shelf,
        )
    except InvalidInputError as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 2

    if args.write_tombstones is not None:
        out_path = Path(args.write_tombstones)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        lines = [json.dumps(t, ensure_ascii=False, sort_keys=True) for t in report["tombstones"]]
        out_path.write_text(("\n".join(lines) + "\n") if lines else "", encoding="utf-8")

    if args.markdown and not args.json:
        sys.stdout.write(render_markdown(report))
    else:
        sys.stdout.write(json.dumps(report, indent=2, ensure_ascii=False, sort_keys=True) + "\n")

    return 0 if report["summary"]["tombstones_total"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
