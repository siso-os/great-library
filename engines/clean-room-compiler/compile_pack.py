#!/usr/bin/env python3
"""Clean-Room Knowledge Pack Compiler (siso.knowledge-pack/1).

Zero-dependency Python 3.12+ offline compiler that joins five Great Library shelves
into a strictly clean-room, licence-audited, source-cited JSON Knowledge Pack:
  - catalogs/parts-graph.json (allowlisted OSS parts)
  - catalogs/vertical-atlas/ (white-label vertical capabilities)
  - catalogs/god-questions/ (relevant Crown-12 & Tier-1 engineering principles)
  - catalogs/frontier-patterns/ (cited reasoning shards, stripping unverified/non-permissive refs)
  - catalogs/people-graph/ (MIT v3 ontology & schema patterns; strictly 0 real people)

Every compiled item and input catalog passes fail-closed gates for:
  1. Strict permissive SPDX licences only (schemas/licence-allowlist.json)
  2. Verified non-empty citations (URL + 64-hex SHA-256 + repo path + permissive licence)
  3. Zero privacy / client-name / path / email / secret leaks

Usage:
    python3 engines/clean-room-compiler/compile_pack.py --target vn-retail-shop
    python3 engines/clean-room-compiler/compile_pack.py --target agency --out /tmp/agency-pack.json
    python3 engines/clean-room-compiler/compile_pack.py --target platform-ci --json
    python3 engines/clean-room-compiler/compile_pack.py --check
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from hashlib import sha256
import ipaddress
import json
import os
from pathlib import Path
import re
import sys
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
SOURCE_PREFIX = "https://github.com/siso-os/great-library/blob/main/"
ALLOWLIST_REL = "schemas/licence-allowlist.json"
PARTS_GRAPH_REL = "catalogs/parts-graph.json"
VERTICAL_ATLAS_REL = "catalogs/vertical-atlas"
GOD_QUESTIONS_REL = "catalogs/god-questions"
FRONTIER_PATTERNS_REL = "catalogs/frontier-patterns"
PEOPLE_GRAPH_REL = "catalogs/people-graph"

HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
HTTPS_URL_RE = re.compile(r"^https://[^\s]+$")

# Public-safe leak patterns (never embed real private names or secrets).
HOME_PATH_RE = re.compile(r"(?:/" + r"Users/|/" + r"home/|/" + r"Volumes/|[A-Z]:\\" + r"Users\\)([\w.-]+)")
STAND_IN_USERS = {"user", "example", "x", "me"}
EMAIL_RE = re.compile(r"(?<![\w.%+/-])[\w.%+-]+@((?:[\w-]+\.)+[A-Za-z]{2,})")
SAFE_EMAIL_RE = re.compile(
    r"(?:^|\.)(?:example(?:\.\w+)?|test|invalid|localhost|users\.noreply\.github\.com)$", re.I
)
NOT_EMAIL_EXT = {"py", "ts", "js", "json", "md", "sql", "yml", "tsx", "css", "html"}
IP_RE = re.compile(r"(?<![\d.])\d{1,3}(?:\.\d{1,3}){3}(?![\d.])(?:/\d+\b)?")
PHONE_RE = re.compile(r"(?<![\w.+-])\+\d{1,3}[ .-]?\(?\d{2,4}\)?(?:[ .-]?\d{2,4}){2,3}(?![\w-])")
SECRET_PATTERNS = {
    "private key": re.compile(r"-----BEGIN (?:[A-Z]+ )?PRIVATE " + r"KEY-----"),
    "GitHub token": re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_\w{30,})"),
    "AWS key": re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    "API key": re.compile(r"\b(?:sk|rk|pk)[-_](?:live|ant|proj|or)[-_][A-Za-z0-9_-]{16,}"),
    "Google key": re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"),
    "Slack token": re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"),
    "JWT": re.compile(r"\beyJ[A-Za-z0-9_-]{15,}\.eyJ[A-Za-z0-9_-]{15,}\.[A-Za-z0-9_-]{10,}"),
    "password in URL": re.compile(r"[a-z][a-z0-9+]*://[^\s/:@'\"<>{}$]+:[^\s/@'\"<>{}$]+@"),
}
BUILT_IN_DENY_WORDS = (
    "client-only-secret",
    "private-client-internal",
    "confidential-client-name",
)


class CleanRoomError(ValueError):
    """Base error for fail-closed clean-room knowledge pack compilation."""


class LicenceViolationError(CleanRoomError):
    """Raised when any primary catalog item carries a disallowed or unknown SPDX licence."""


class PrivacyViolationError(CleanRoomError):
    """Raised when any private word, client name, path, email, IP, phone, or secret is detected."""


class CitationViolationError(CleanRoomError):
    """Raised when any compiled item lacks a valid source citation (URL, SHA-256, path, licence)."""


@dataclass(frozen=True)
class TargetProfile:
    slug: str
    title: str
    industry_slugs: tuple[str, ...]
    pillars: tuple[str, ...]
    god_bundles: tuple[str, ...]
    keywords: tuple[str, ...]


BUILTIN_TARGETS: dict[str, TargetProfile] = {
    "vn-retail-shop": TargetProfile(
        slug="vn-retail-shop",
        title="Multi-Branch Offline-First Retail & Wholesale Shop Pack",
        industry_slugs=("vn-retail-shop", "shop-retail", "retail", "wholesale"),
        pillars=("agency-os", "bedrock"),
        god_bundles=("B01", "B07", "B09"),
        keywords=(
            "pos",
            "retail",
            "inventory",
            "ledger",
            "landed",
            "currency",
            "fx",
            "vat",
            "einvoice",
            "invoice",
            "shipping",
            "carrier",
            "reconciliation",
            "crm",
            "debt",
            "storefront",
            "offline",
            "pwa",
            "thermal",
            "barcode",
            "pglite",
            "duckdb",
            "parquet",
            "bitemporal",
        ),
    ),
    "shop-retail": TargetProfile(
        slug="shop-retail",
        title="Multi-Branch Offline-First Retail & Wholesale Shop Pack",
        industry_slugs=("shop-retail", "vn-retail-shop", "retail", "wholesale"),
        pillars=("agency-os", "bedrock"),
        god_bundles=("B01", "B07", "B09"),
        keywords=(
            "pos",
            "retail",
            "inventory",
            "ledger",
            "landed",
            "currency",
            "fx",
            "vat",
            "einvoice",
            "invoice",
            "shipping",
            "carrier",
            "reconciliation",
            "crm",
            "debt",
            "storefront",
            "offline",
            "pwa",
            "thermal",
            "barcode",
            "pglite",
            "duckdb",
            "parquet",
            "bitemporal",
        ),
    ),
    "agency": TargetProfile(
        slug="agency",
        title="Multi-Client Digital & Operations Agency Pack",
        industry_slugs=("agency", "creative-agency", "digital-agency", "ops-agency"),
        pillars=("agency-os", "agent-os"),
        god_bundles=("B01", "B02", "B08", "B09"),
        keywords=(
            "agency",
            "approvals",
            "signoff",
            "billing",
            "invoice",
            "retainer",
            "revshare",
            "intake",
            "portal",
            "milestone",
            "drive",
            "kpi",
            "automation",
            "sla",
            "claims",
            "expense",
            "video",
            "content",
            "cedar",
            "openfga",
            "taint",
            "ui",
            "shadcn",
        ),
    ),
    "platform-ci": TargetProfile(
        slug="platform-ci",
        title="Platform Engineering, Fast CI & Formal Verification Pack",
        industry_slugs=("cross-industry",),
        pillars=("bedrock", "agent-os"),
        god_bundles=("B01", "B04", "B05", "B07", "B11"),
        keywords=(
            "ci",
            "sandbox",
            "formal",
            "verification",
            "lean4",
            "tla",
            "bolero",
            "cadical",
            "smt",
            "authz",
            "ast",
            "gritql",
            "oxc",
            "nextest",
            "buck2",
            "typescript-go",
            "flakemetry",
            "difftastic",
            "jj",
            "merge",
            "outbox",
            "recovery",
            "rollback",
            "rollout",
            "migration",
            "prefix",
            "runtime",
        ),
    ),
}


def resolve_target(target: str) -> TargetProfile:
    slug = target.strip().lower()
    if not slug or not re.fullmatch(r"[a-z0-9][a-z0-9._-]*", slug):
        raise CleanRoomError(f"invalid target slug: {target!r}")
    if slug in BUILTIN_TARGETS:
        return BUILTIN_TARGETS[slug]
    tokens = tuple(sorted({tok for tok in re.split(r"[-_./]+", slug) if len(tok) >= 2}))
    if not tokens:
        raise CleanRoomError(f"target slug produced no searchable tokens: {target!r}")
    return TargetProfile(
        slug=slug,
        title=f"Clean-Room Domain Pack: {slug}",
        industry_slugs=(slug, "cross-industry"),
        pillars=("agency-os", "agent-os", "bedrock", "great-library"),
        god_bundles=("B01", "B07"),
        keywords=tokens,
    )


def canonical_json_bytes(data: Any) -> bytes:
    return (json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n").encode("utf-8")


def file_sha256(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def load_allowlist(root: Path) -> tuple[set[str], set[str], str]:
    path = root / ALLOWLIST_REL
    if not path.is_file():
        raise LicenceViolationError(f"missing licence allowlist at {ALLOWLIST_REL}")
    data = json.loads(path.read_text(encoding="utf-8"))
    raw_allowed = data.get("allowed")
    raw_ref_only = data.get("reference_only_spdx", [])
    if not isinstance(raw_allowed, list) or not raw_allowed:
        raise LicenceViolationError("licence allowlist has empty or invalid allowed list")
    ref_only = {s for s in raw_ref_only if isinstance(s, str) and s.strip()}
    allowed = {s for s in raw_allowed if isinstance(s, str) and s.strip()} - ref_only
    if not allowed:
        raise LicenceViolationError("licence allowlist resolves to empty strict-permissive set")
    return allowed, ref_only, file_sha256(path)


def assert_permissive_licence(spdx: Any, where: str, allowed: set[str], ref_only: set[str]) -> str:
    if not isinstance(spdx, str) or not spdx.strip():
        raise LicenceViolationError(f"{where}: missing or empty SPDX licence")
    value = spdx.strip()
    if value in ref_only:
        raise LicenceViolationError(f"{where}: reference-only licence {value!r} is forbidden in clean-room packs")
    if value not in allowed:
        raise LicenceViolationError(f"{where}: disallowed or unknown licence {value!r}")
    return value


def _is_private_ip(text: str) -> bool:
    if text == "169.254.0.0/16":
        return False
    try:
        ip = ipaddress.ip_address(text.partition("/")[0])
    except ValueError:
        return False
    shared = ip in ipaddress.ip_network((0x64400000, 10))
    return (ip.is_private and not ip.is_loopback and not ip.is_unspecified) or shared


def collect_deny_words(deny_file: Path | None = None, deny_words: list[str] | tuple[str, ...] = ()) -> tuple[str, ...]:
    words: set[str] = {w.lower() for w in BUILT_IN_DENY_WORDS}
    env_file = os.environ.get("GL_DENY_FILE")
    for candidate in (Path(env_file) if env_file else None, deny_file):
        if candidate is not None:
            if not candidate.is_file():
                raise PrivacyViolationError(f"deny file does not exist: {candidate.name}")
            for line in candidate.read_text(encoding="utf-8").splitlines():
                w = line.strip().lower()
                if w and not w.startswith("#"):
                    words.add(w)
    for w in deny_words:
        cleaned = str(w).strip().lower()
        if cleaned:
            words.add(cleaned)
    return tuple(sorted(words))


def scan_text_privacy(text: str, deny_words: tuple[str, ...]) -> list[str]:
    """Return privacy finding labels without ever echoing sensitive values."""
    findings: list[str] = []
    if any(m.group(1).lower() not in STAND_IN_USERS for m in HOME_PATH_RE.finditer(text)):
        findings.append("home or disk path")
    for m in EMAIL_RE.finditer(text):
        domain = m.group(1)
        if not SAFE_EMAIL_RE.search(domain) and domain.rsplit(".", 1)[-1].lower() not in NOT_EMAIL_EXT:
            findings.append("email address")
            break
    if any(_is_private_ip(m.group(0)) for m in IP_RE.finditer(text)):
        findings.append("private network address")
    if PHONE_RE.search(text):
        findings.append("phone number")
    for name, pattern in SECRET_PATTERNS.items():
        if pattern.search(text):
            findings.append(f"secret ({name})")
    low = text.lower()
    for word in deny_words:
        if re.search(rf"(?<![a-z0-9]){re.escape(word)}(?![a-z0-9])", low):
            findings.append("private or client deny-word")
            break
    return findings


def assert_clean_privacy(node: Any, path: str, deny_words: tuple[str, ...]) -> None:
    if isinstance(node, str):
        hits = scan_text_privacy(node, deny_words)
        if hits:
            raise PrivacyViolationError(f"{path}: privacy gate rejected content ({', '.join(hits)})")
    elif isinstance(node, list):
        for idx, item in enumerate(node):
            assert_clean_privacy(item, f"{path}[{idx}]", deny_words)
    elif isinstance(node, dict):
        for key, value in node.items():
            assert_clean_privacy(str(key), f"{path}.<key:{key}>", deny_words)
            assert_clean_privacy(value, f"{path}.{key}", deny_words)


def assert_valid_citation(citation: Any, where: str, allowed: set[str], ref_only: set[str]) -> None:
    if not isinstance(citation, dict):
        raise CitationViolationError(f"{where}: missing citation object")
    url = citation.get("url")
    path = citation.get("path")
    digest = citation.get("sha256")
    licence = citation.get("licence")
    if not isinstance(url, str) or not HTTPS_URL_RE.match(url):
        raise CitationViolationError(f"{where}: citation.url must be a valid https:// URL")
    if not isinstance(path, str) or not path.strip():
        raise CitationViolationError(f"{where}: citation.path must be a non-empty relative path")
    if not isinstance(digest, str) or not HEX64_RE.fullmatch(digest):
        raise CitationViolationError(f"{where}: citation.sha256 must be a 64-hex SHA-256 digest")
    assert_permissive_licence(licence, f"{where}.citation.licence", allowed, ref_only)


def _keyword_score(text: str, keywords: tuple[str, ...]) -> int:
    low = text.lower()
    score = 0
    for kw in keywords:
        if re.search(rf"(?<![a-z0-9]){re.escape(kw)}(?![a-z0-9])", low):
            score += 3
        elif kw in low:
            score += 1
    return score


def _load_vertical_capabilities(
    root: Path,
    profile: TargetProfile,
    allowed: set[str],
    ref_only: set[str],
    deny_words: tuple[str, ...],
) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    va_dir = root / VERTICAL_ATLAS_REL
    if not va_dir.is_dir():
        raise CleanRoomError(f"missing vertical atlas directory {VERTICAL_ATLAS_REL}")
    manifest_path = va_dir / "manifest.json"
    if manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        assert_permissive_licence(manifest.get("licence"), f"{VERTICAL_ATLAS_REL}/manifest.json", allowed, ref_only)

    items: list[dict[str, Any]] = []
    source_files: list[dict[str, str]] = []
    target_industries = set(profile.industry_slugs)

    for path in sorted(va_dir.glob("*.json")):
        if path.name == "manifest.json":
            continue
        rel = path.relative_to(root).as_posix()
        digest = file_sha256(path)
        doc = json.loads(path.read_text(encoding="utf-8"))
        assert_clean_privacy(doc, rel, deny_words)
        doc_licence = assert_permissive_licence(doc.get("licence"), f"{rel}.licence", allowed, ref_only)
        doc_slugs = {str(s).lower() for s in doc.get("industry_slugs", [])}
        industry_match = bool(doc_slugs & target_industries)
        caps = doc.get("capabilities", [])
        if not isinstance(caps, list):
            raise CleanRoomError(f"{rel}: capabilities must be a list")

        matched_any = False
        for idx, cap in enumerate(caps):
            cap_where = f"{rel}.capabilities[{idx}]"
            cap_licence = assert_permissive_licence(cap.get("licence", doc_licence), f"{cap_where}.licence", allowed, ref_only)
            pkgs = cap.get("recommended_packages", [])
            checked_pkgs = []
            for p_idx, pkg in enumerate(pkgs):
                pkg_lic = assert_permissive_licence(pkg.get("licence"), f"{cap_where}.recommended_packages[{p_idx}].licence", allowed, ref_only)
                pkg_url = pkg.get("url")
                if not isinstance(pkg_url, str) or not HTTPS_URL_RE.match(pkg_url):
                    raise CitationViolationError(f"{cap_where}.recommended_packages[{p_idx}]: missing valid url")
                checked_pkgs.append({
                    "licence": pkg_lic,
                    "repo": pkg.get("repo"),
                    "role": pkg.get("role"),
                    "url": pkg_url,
                })

            haystack = " ".join([
                str(cap.get("job_id", "")),
                str(cap.get("domain", "")),
                str(cap.get("title", "")),
                str(cap.get("summary", "")),
                " ".join(cap.get("replaces", [])),
            ])
            score = _keyword_score(haystack, profile.keywords)
            if not industry_match and score < 4:
                continue

            matched_any = True
            items.append({
                "catalog_id": doc.get("id"),
                "citation": {
                    "licence": cap_licence,
                    "path": rel,
                    "sha256": digest,
                    "url": f"{SOURCE_PREFIX}{rel}",
                },
                "domain": cap.get("domain"),
                "evidence_paths": sorted(cap.get("evidence_paths", [])),
                "job_id": cap.get("job_id"),
                "licence": cap_licence,
                "recommended_packages": checked_pkgs,
                "replaces": list(cap.get("replaces", [])),
                "status": cap.get("status"),
                "summary": cap.get("summary"),
                "tier": cap.get("tier"),
                "title": cap.get("title"),
            })
        if matched_any:
            source_files.append({"licence": doc_licence, "path": rel, "sha256": digest})

    items.sort(key=lambda r: (r["tier"] if isinstance(r.get("tier"), int) else 9, str(r.get("job_id", ""))))
    return items, source_files


def _load_oss_parts(
    root: Path,
    profile: TargetProfile,
    allowed: set[str],
    ref_only: set[str],
    deny_words: tuple[str, ...],
    max_parts: int,
) -> tuple[list[dict[str, Any]], dict[str, str]]:
    pg_path = root / PARTS_GRAPH_REL
    if not pg_path.is_file():
        raise CleanRoomError(f"missing parts graph at {PARTS_GRAPH_REL}")
    pg_digest = file_sha256(pg_path)
    pg = json.loads(pg_path.read_text(encoding="utf-8"))
    jobs = pg.get("jobs")
    if pg.get("schema") != "siso.parts-graph/1" or not isinstance(jobs, list):
        raise CleanRoomError(f"{PARTS_GRAPH_REL}: invalid schema or missing jobs list")

    # Fail-closed licence & privacy validation over all jobs in parts-graph.
    target_industries = set(profile.industry_slugs)
    target_pillars = set(profile.pillars)
    scored: list[tuple[int, dict[str, Any]]] = []

    for idx, job in enumerate(jobs):
        where = f"{PARTS_GRAPH_REL}.jobs[{idx}]({job.get('id', '?')})"
        assert_clean_privacy(job, where, deny_words)
        job_lic = assert_permissive_licence(job.get("licence"), f"{where}.licence", allowed, ref_only)
        sources = job.get("sources")
        if not isinstance(sources, list) or not sources:
            raise CitationViolationError(f"{where}: missing sources citation list")
        verified_sources = []
        for s_idx, src in enumerate(sources):
            src_lic = assert_permissive_licence(src.get("licence"), f"{where}.sources[{s_idx}].licence", allowed, ref_only)
            src_url = src.get("url")
            if not isinstance(src_url, str) or not HTTPS_URL_RE.match(src_url):
                raise CitationViolationError(f"{where}.sources[{s_idx}]: missing valid https:// url")
            verified_sources.append({
                "licence": src_lic,
                "repo": src.get("repo"),
                "role": src.get("role"),
                "shelf": src.get("shelf"),
                "url": src_url,
            })

        job_inds = {str(s).lower() for s in job.get("industries", [])}
        direct_industry = bool((job_inds - {"cross-industry"}) & target_industries)
        pillar_match = job.get("pillar") in target_pillars
        haystack = " ".join([
            str(job.get("id", "")),
            str(job.get("domain", "")),
            str(job.get("title", "")),
            str(job.get("summary", "")),
            " ".join(job.get("replaces", [])),
            " ".join(str(s.get("repo") or "") + " " + str(s.get("role") or "") for s in verified_sources),
        ])
        kw_score = _keyword_score(haystack, profile.keywords)
        if not direct_industry and kw_score < 3:
            continue

        rank = kw_score + (12 if direct_industry else 0) + (4 if job.get("kind") == "vertical-capability" else 0) + (2 if pillar_match else 0)
        primary_url = verified_sources[0]["url"]
        scored.append((
            rank,
            {
                "citation": {
                    "licence": job_lic,
                    "path": PARTS_GRAPH_REL,
                    "sha256": pg_digest,
                    "url": primary_url,
                },
                "domain": job.get("domain"),
                "id": job.get("id"),
                "industries": sorted(job.get("industries", [])),
                "kind": job.get("kind"),
                "licence": job_lic,
                "pillar": job.get("pillar"),
                "replaces": list(job.get("replaces", [])),
                "sources": verified_sources,
                "status": job.get("status"),
                "summary": job.get("summary"),
                "tier": job.get("tier"),
                "title": job.get("title"),
            },
        ))

    scored.sort(key=lambda pair: (-pair[0], pair[1]["tier"] if isinstance(pair[1].get("tier"), int) else 9, str(pair[1].get("id", ""))))
    selected = [item for _, item in scored[:max_parts]]
    return selected, {"licence": "MIT", "path": PARTS_GRAPH_REL, "sha256": pg_digest}


def _load_god_questions(
    root: Path,
    profile: TargetProfile,
    allowed: set[str],
    ref_only: set[str],
    deny_words: tuple[str, ...],
    max_tier1: int,
) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    gq_dir = root / GOD_QUESTIONS_REL
    manifest = json.loads((gq_dir / "manifest.json").read_text(encoding="utf-8"))
    shelf_licence = assert_permissive_licence(manifest.get("licence"), f"{GOD_QUESTIONS_REL}/manifest.json", allowed, ref_only)

    crown_path = gq_dir / "tier-0-crown-12.json"
    crown_rel = crown_path.relative_to(root).as_posix()
    crown_digest = file_sha256(crown_path)
    crown_doc = json.loads(crown_path.read_text(encoding="utf-8"))
    assert_clean_privacy(crown_doc, crown_rel, deny_words)

    target_bundles = set(profile.god_bundles)
    results: list[dict[str, Any]] = []
    source_files: list[dict[str, str]] = [{"licence": shelf_licence, "path": crown_rel, "sha256": crown_digest}]

    for q in crown_doc.get("questions", []):
        bundle = str(q.get("bundle", ""))
        haystack = f"{q.get('domain', '')} {q.get('question', '')}"
        if bundle in target_bundles or _keyword_score(haystack, profile.keywords) >= 3:
            results.append({
                "bundle": bundle,
                "citation": {
                    "licence": shelf_licence,
                    "path": crown_rel,
                    "sha256": crown_digest,
                    "url": f"{SOURCE_PREFIX}{crown_rel}#{q['id']}",
                },
                "domain": q.get("domain"),
                "id": q["id"],
                "licence": shelf_licence,
                "north_star": list(q.get("north_star", [])),
                "question": q.get("question"),
                "tier": 0,
            })

    tier1_scored: list[tuple[int, dict[str, Any]]] = []
    tier1_files_used: dict[str, str] = {}
    for path in sorted((gq_dir / "tier-1").glob("*.jsonl")):
        rel = path.relative_to(root).as_posix()
        digest = file_sha256(path)
        prefix = path.stem.split("-", 1)[0]
        for line_no, raw_line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if not raw_line.strip():
                continue
            row = json.loads(raw_line)
            assert_clean_privacy(row, f"{rel}:{line_no}", deny_words)
            haystack = f"{row.get('sub_domain', '')} {row.get('question', '')} {row.get('first_falsifier', '')}"
            kw = _keyword_score(haystack, profile.keywords)
            score = kw + (4 if prefix in target_bundles else 0)
            if kw < 3:
                continue
            tier1_scored.append((
                score,
                {
                    "bundle": row.get("bundle"),
                    "citation": {
                        "licence": shelf_licence,
                        "path": rel,
                        "sha256": digest,
                        "url": f"{SOURCE_PREFIX}{rel}#{row['id']}",
                    },
                    "domain": row.get("sub_domain"),
                    "first_falsifier": row.get("first_falsifier"),
                    "id": row["id"],
                    "licence": shelf_licence,
                    "question": row.get("question"),
                    "tier": 1,
                },
            ))
            tier1_files_used[rel] = digest

    tier1_scored.sort(key=lambda pair: (-pair[0], str(pair[1]["id"])))
    chosen_t1 = [item for _, item in tier1_scored[:max_tier1]]
    used_t1_paths = {item["citation"]["path"] for item in chosen_t1}
    for rel in sorted(used_t1_paths):
        source_files.append({"licence": shelf_licence, "path": rel, "sha256": tier1_files_used[rel]})

    results.sort(key=lambda r: (r["tier"], r["id"]))
    results.extend(chosen_t1)
    return results, source_files


def _load_frontier_patterns(
    root: Path,
    profile: TargetProfile,
    allowed: set[str],
    ref_only: set[str],
    deny_words: tuple[str, ...],
    max_patterns: int,
) -> tuple[list[dict[str, Any]], int, list[dict[str, str]]]:
    fp_dir = root / FRONTIER_PATTERNS_REL
    manifest = json.loads((fp_dir / "manifest.json").read_text(encoding="utf-8"))
    shelf_licence = assert_permissive_licence(manifest.get("licence"), f"{FRONTIER_PATTERNS_REL}/manifest.json", allowed, ref_only)

    ledger_hashes: dict[str, str] = {}
    ledger_path = fp_dir / "DISTILL-LEDGER.jsonl"
    if ledger_path.is_file():
        for line in ledger_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            entry = json.loads(line)
            raw_sha = entry.get("rawSha256")
            if isinstance(raw_sha, str) and HEX64_RE.fullmatch(raw_sha):
                for pid in entry.get("promotedIds", []):
                    ledger_hashes[str(pid)] = raw_sha

    target_pillars = set(profile.pillars)
    scored: list[tuple[int, dict[str, Any], int]] = []

    for shard_path in sorted((fp_dir / "shards").rglob("*.shard.json")):
        rel = shard_path.relative_to(root).as_posix()
        digest = file_sha256(shard_path)
        row = json.loads(shard_path.read_text(encoding="utf-8"))
        if row.get("stage") == "cut":
            continue
        assert_clean_privacy(row, rel, deny_words)

        declared_licence = row.get("licence", shelf_licence)
        shard_licence = assert_permissive_licence(declared_licence, f"{rel}.licence", allowed, ref_only)

        haystack = " ".join([
            str(row.get("id", "")),
            str(row.get("title", "")),
            str(row.get("sub_pillar", "")),
            str(row.get("why_10x", "")),
            " ".join(str(b) for b in row.get("reasoning", [])),
        ])
        kw = _keyword_score(haystack, profile.keywords)
        pillar_match = row.get("pillar") in target_pillars
        if kw < 3:
            continue

        # Strip unverified or non-permissive background references so they never enter the pack.
        verified_refs = []
        stripped = 0
        for src in row.get("sources", []):
            src_lic = src.get("licence")
            src_ref = src.get("ref")
            if (
                isinstance(src_lic, str)
                and src_lic in allowed
                and src_lic not in ref_only
                and isinstance(src_ref, str)
                and HTTPS_URL_RE.match(src_ref)
            ):
                verified_refs.append({
                    "licence": src_lic,
                    "note": src.get("note", ""),
                    "url": src_ref,
                })
            else:
                stripped += 1

        rank = kw + (5 if pillar_match else 0) + (3 if row.get("tier") == 0 else 0)
        citation: dict[str, Any] = {
            "licence": shard_licence,
            "path": rel,
            "sha256": digest,
            "url": f"{SOURCE_PREFIX}{rel}",
        }
        if row.get("id") in ledger_hashes:
            citation["distill_ledger_sha256"] = ledger_hashes[row["id"]]

        scored.append((
            rank,
            {
                "citation": citation,
                "falsifier": row.get("falsifier"),
                "id": row.get("id"),
                "kind": row.get("kind"),
                "licence": shard_licence,
                "pillar": row.get("pillar"),
                "reasoning": list(row.get("reasoning", []))[:4],
                "sub_pillar": row.get("sub_pillar"),
                "tier": row.get("tier"),
                "title": row.get("title"),
                "verified_references": verified_refs,
                "why_10x": row.get("why_10x"),
            },
            stripped,
        ))

    scored.sort(key=lambda triple: (-triple[0], triple[1]["tier"] if isinstance(triple[1].get("tier"), int) else 9, str(triple[1].get("id", ""))))
    selected = scored[:max_patterns]
    items = [item for _, item, _ in selected]
    stripped_total = sum(s for _, _, s in selected)
    source_files = [
        {"licence": item["licence"], "path": item["citation"]["path"], "sha256": item["citation"]["sha256"]}
        for item in items
    ]
    return items, stripped_total, source_files


def _load_people_graph_patterns(
    root: Path,
    allowed: set[str],
    ref_only: set[str],
    deny_words: tuple[str, ...],
) -> tuple[list[dict[str, Any]], int, list[dict[str, str]]]:
    pg_dir = root / PEOPLE_GRAPH_REL
    manifest = json.loads((pg_dir / "manifest.json").read_text(encoding="utf-8"))
    shelf_licence = assert_permissive_licence(manifest.get("licence"), f"{PEOPLE_GRAPH_REL}/manifest.json", allowed, ref_only)
    if manifest.get("entries", 0) != 0:
        raise PrivacyViolationError(f"{PEOPLE_GRAPH_REL}/manifest.json must hold 0 real people entries")

    artifacts_path = pg_dir / "schema/v3/ARTIFACTS.sha256"
    pinned_hashes: dict[str, str] = {}
    if artifacts_path.is_file():
        for line in artifacts_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split(None, 1)
            if len(parts) == 2 and HEX64_RE.fullmatch(parts[0]):
                pinned_hashes[parts[1].strip()] = parts[0]

    patterns: list[dict[str, Any]] = []
    source_files: list[dict[str, str]] = []
    stripped = 0

    ddl_dir = pg_dir / "schema/v3/ddl"
    for sql_path in sorted(ddl_dir.glob("*.sql")):
        rel_to_pg = sql_path.relative_to(pg_dir).as_posix()
        rel_to_root = sql_path.relative_to(root).as_posix()
        actual_sha = file_sha256(sql_path)
        expected_sha = pinned_hashes.get(rel_to_pg)
        if expected_sha is not None and expected_sha != actual_sha:
            # Strip any schema artifact whose hash does not match ARTIFACTS.sha256.
            stripped += 1
            continue
        text = sql_path.read_text(encoding="utf-8")
        assert_clean_privacy(text, rel_to_root, deny_words)
        first_comment = next(
            (ln.lstrip("- ").strip() for ln in text.splitlines() if ln.strip().startswith("--") and ln.lstrip("- ").strip()),
            sql_path.stem.replace("_", " "),
        )
        patterns.append({
            "citation": {
                "licence": shelf_licence,
                "path": rel_to_root,
                "sha256": actual_sha,
                "url": f"{SOURCE_PREFIX}{rel_to_root}",
            },
            "id": f"people-graph.v3.ddl.{sql_path.stem}",
            "kind": "schema-ontology-pattern",
            "licence": shelf_licence,
            "summary": first_comment,
            "title": sql_path.stem.replace("_", " "),
        })
        source_files.append({"licence": shelf_licence, "path": rel_to_root, "sha256": actual_sha})

    # Audit PROVENANCE.json sources: count any unverified source lacking a URL/hash as stripped.
    prov_path = pg_dir / "schema/v3/PROVENANCE.json"
    if prov_path.is_file():
        prov = json.loads(prov_path.read_text(encoding="utf-8"))
        for src in prov.get("sources", []):
            if not (isinstance(src.get("url"), str) and HTTPS_URL_RE.match(src["url"]) and src.get("blob_sha")):
                stripped += 1

    return patterns, stripped, source_files


def audit_compiled_pack(
    pack: dict[str, Any],
    allowed: set[str],
    ref_only: set[str],
    deny_words: tuple[str, ...],
) -> None:
    """Fail-closed final audit over every section, citation, licence, and byte of the pack."""
    if pack.get("schema") != "siso.knowledge-pack/1":
        raise CleanRoomError("compiled pack has invalid schema identifier")
    assert_clean_privacy(pack, "pack", deny_words)

    for section in ("oss_parts", "vertical_capabilities", "god_questions", "frontier_patterns", "people_graph_patterns"):
        rows = pack.get(section)
        if not isinstance(rows, list):
            raise CleanRoomError(f"pack.{section} must be a list")
        for idx, row in enumerate(rows):
            where = f"pack.{section}[{idx}]"
            assert_permissive_licence(row.get("licence"), f"{where}.licence", allowed, ref_only)
            assert_valid_citation(row.get("citation"), where, allowed, ref_only)
            for p_idx, pkg in enumerate(row.get("recommended_packages", [])):
                assert_permissive_licence(pkg.get("licence"), f"{where}.recommended_packages[{p_idx}].licence", allowed, ref_only)
            for s_idx, src in enumerate(row.get("sources", [])):
                assert_permissive_licence(src.get("licence"), f"{where}.sources[{s_idx}].licence", allowed, ref_only)
            for r_idx, ref in enumerate(row.get("verified_references", [])):
                assert_permissive_licence(ref.get("licence"), f"{where}.verified_references[{r_idx}].licence", allowed, ref_only)


def compile_pack(
    target: str,
    *,
    root: Path = ROOT,
    deny_file: Path | None = None,
    deny_words: list[str] | tuple[str, ...] = (),
    max_parts: int = 30,
    max_patterns: int = 20,
    max_tier1_questions: int = 12,
) -> dict[str, Any]:
    abs_root = Path(root).resolve()
    profile = resolve_target(target)
    allowed, ref_only, allowlist_sha = load_allowlist(abs_root)
    active_deny = collect_deny_words(deny_file=deny_file, deny_words=deny_words)

    vertical_caps, va_sources = _load_vertical_capabilities(abs_root, profile, allowed, ref_only, active_deny)
    oss_parts, pg_source = _load_oss_parts(abs_root, profile, allowed, ref_only, active_deny, max_parts=max_parts)
    god_questions, gq_sources = _load_god_questions(
        abs_root, profile, allowed, ref_only, active_deny, max_tier1=max_tier1_questions
    )
    frontier_patterns, stripped_fp, fp_sources = _load_frontier_patterns(
        abs_root, profile, allowed, ref_only, active_deny, max_patterns=max_patterns
    )
    people_graph_patterns, stripped_pg, people_sources = _load_people_graph_patterns(
        abs_root, allowed, ref_only, active_deny
    )

    if not oss_parts and not vertical_caps and not frontier_patterns:
        raise CleanRoomError(f"target {profile.slug!r} matched zero clean-room items")

    all_sources_map: dict[str, dict[str, str]] = {}
    for s in [
        {"licence": "MIT", "path": ALLOWLIST_REL, "sha256": allowlist_sha},
        pg_source,
        *va_sources,
        *gq_sources,
        *fp_sources,
        *people_sources,
    ]:
        all_sources_map[s["path"]] = s
    sources_manifest = [all_sources_map[k] for k in sorted(all_sources_map)]

    total_items = (
        len(oss_parts)
        + len(vertical_caps)
        + len(god_questions)
        + len(frontier_patterns)
        + len(people_graph_patterns)
    )

    pack: dict[str, Any] = {
        "audit": {
            "allowed_spdx": sorted(allowed),
            "allowlist_sha256": allowlist_sha,
            "citations_verified": total_items,
            "clean_room_verified": True,
            "disallowed_licence_count": 0,
            "privacy_violations": 0,
            "real_people_count": 0,
            "reference_only_excluded": sorted(ref_only),
            "stripped_unverified_references": stripped_fp + stripped_pg,
        },
        "compiler": "engines/clean-room-compiler/compile_pack.py",
        "counts": {
            "frontier_patterns": len(frontier_patterns),
            "god_questions": len(god_questions),
            "oss_parts": len(oss_parts),
            "people_graph_patterns": len(people_graph_patterns),
            "total_items": total_items,
            "vertical_capabilities": len(vertical_caps),
        },
        "frontier_patterns": frontier_patterns,
        "god_questions": god_questions,
        "oss_parts": oss_parts,
        "people_graph_patterns": people_graph_patterns,
        "schema": "siso.knowledge-pack/1",
        "ships_to_clients": False,
        "sources_manifest": sources_manifest,
        "target": {
            "god_bundles": list(profile.god_bundles),
            "industry_slugs": list(profile.industry_slugs),
            "pillars": list(profile.pillars),
            "slug": profile.slug,
            "title": profile.title,
        },
        "vertical_capabilities": vertical_caps,
    }

    audit_compiled_pack(pack, allowed, ref_only, active_deny)
    pack["pack_sha256"] = sha256(canonical_json_bytes(pack)).hexdigest()
    return pack


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compile a clean-room, licence-audited siso.knowledge-pack/1 JSON pack.")
    parser.add_argument("--target", help="Target industry or domain slug (e.g. vn-retail-shop, agency, platform-ci).")
    parser.add_argument("--root", type=Path, default=ROOT, help="Repository root directory.")
    parser.add_argument("--out", type=Path, default=None, help="Write canonical JSON pack to this file.")
    parser.add_argument("--deny-file", type=Path, default=None, help="Optional file of private/client deny words.")
    parser.add_argument("--deny-word", action="append", default=[], help="Extra private/client word to reject (repeatable).")
    parser.add_argument("--max-parts", type=int, default=30, help="Maximum OSS parts to include.")
    parser.add_argument("--max-patterns", type=int, default=20, help="Maximum frontier patterns to include.")
    parser.add_argument("--list-targets", action="store_true", help="List built-in target profiles and exit.")
    parser.add_argument("--check", action="store_true", help="Verify compilation & gates across targets (or compare against --out).")
    parser.add_argument("--json", action="store_true", help="Emit canonical JSON (default on stdout).")
    args = parser.parse_args(argv)

    if args.list_targets:
        payload = [{"slug": k, "title": v.title} for k, v in sorted(BUILTIN_TARGETS.items())]
        sys.stdout.write(canonical_json_bytes(payload).decode("utf-8"))
        return 0

    try:
        if args.check:
            targets = [args.target] if args.target else ["vn-retail-shop", "agency", "platform-ci"]
            summaries = []
            for slug in targets:
                pack = compile_pack(
                    slug,
                    root=args.root,
                    deny_file=args.deny_file,
                    deny_words=args.deny_word,
                    max_parts=args.max_parts,
                    max_patterns=args.max_patterns,
                )
                if args.out and len(targets) == 1:
                    expected = canonical_json_bytes(pack)
                    if not args.out.is_file() or args.out.read_bytes() != expected:
                        print(f"FAIL {args.out} is missing or out of date for target {slug}", file=sys.stderr)
                        return 1
                summaries.append(
                    f"{slug}({pack['counts']['total_items']} items, 0 leaks, sha256={pack['pack_sha256'][:12]})"
                )
            print("ok   clean-room-compiler: " + ", ".join(summaries))
            return 0

        if not args.target:
            parser.error("--target is required unless --check or --list-targets is set")

        pack = compile_pack(
            args.target,
            root=args.root,
            deny_file=args.deny_file,
            deny_words=args.deny_word,
            max_parts=args.max_parts,
            max_patterns=args.max_patterns,
        )
        encoded = canonical_json_bytes(pack)
        if args.out:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_bytes(encoded)
            print(f"wrote {args.out} ({len(encoded)} bytes, {pack['counts']['total_items']} items, sha256={pack['pack_sha256'][:12]})")
        else:
            sys.stdout.write(encoded.decode("utf-8"))
        return 0
    except CleanRoomError as exc:
        print(f"FAIL clean-room-compiler: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
