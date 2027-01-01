#!/usr/bin/env python3
"""Zero-Token Federated Hybrid Index (SQLite FTS5 + Symbols) for siso-os/great-library.

Builds and queries an offline, deterministic SQLite FTS5 + exact symbol-token
hybrid search index (`siso.hybrid-index/1`) across all Great Library `catalogs/`
shelves, `manifest.json` / `index.json` / `entries.json` records, `os-map.json`,
and compiled `*.shard.json` files using only Python 3.11+ stdlib + built-in
`sqlite3` FTS5.

CLI usage:
    python3 -m engines.library.hybrid_index build --db /tmp/gl.sqlite3 --json
    python3 -m engines.library.hybrid_index query "RLS" --db /tmp/gl.sqlite3 --json
    python3 -m engines.library.hybrid_index stats --db /tmp/gl.sqlite3 --json
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import tempfile
import time
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import shard_compiler as sc  # noqa: E402

SCHEMA_ID = "siso.hybrid-index/1"
DB_SCHEMA_VERSION = "1"
DEFAULT_DB_PATH = Path(tempfile.gettempdir()) / "siso-great-library-hybrid-index.sqlite3"

GITHUB_SLUG_RE = re.compile(r"github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)", re.I)
LEX_TOKEN_RE = re.compile(r"[a-z0-9]+")
SYM_TOKEN_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_./:-]*")
CAMEL_SPLIT_RE = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
SEG_SPLIT_RE = re.compile(r"[./:]+")
SQLITE_MAGIC = b"SQLite format 3\x00"
STRIP_CHARS = "`'\".,;:()[]{}<> \t\n\r"

REQUIRED_TABLES = frozenset({"meta", "docs", "doc_symbols", "docs_fts"})
SHELF_TO_OS_DOMAIN = {
    "security-os": "security-os",
    "observability-sre-os": "observability-sre-os",
    "compliance-privacy-os": "compliance-privacy-sovereignty-os",
    "identity-auth-os": "identity-auth-secrets-os",
    "finops-money-os": "finops-billing-money-os",
    "ast-gates": "testing-verification-chaos-os",
    "formal-verif": "testing-verification-chaos-os",
    "dst-ci-sandbox": "testing-verification-chaos-os",
    "merge-vcs": "machine-compute-infra-os",
    "rust-db-media": "data-storage-resilience-os",
    "frontier-labs": "agent-eval-factory-os",
    "ui-hub": "business-trade-product-os",
    "vertical-atlas": "business-trade-product-os",
    "software-hub": "business-trade-product-os",
    "game-studio": "business-trade-product-os",
    "books": "knowledge-research-compiler-os",
    "declassified": "knowledge-research-compiler-os",
    "god-questions": "knowledge-research-compiler-os",
    "ideas": "knowledge-research-compiler-os",
    "os-coverage-map": "knowledge-research-compiler-os",
    "people-graph": "knowledge-research-compiler-os",
    "sit-on-top-atlas": "knowledge-research-compiler-os",
    "world-graph": "knowledge-research-compiler-os",
    "architecture-patterns": "knowledge-research-compiler-os",
    "frontier-patterns": "knowledge-research-compiler-os",
}


class HybridIndexError(Exception):
    """Base operational error for the hybrid index."""


class CorruptIndexError(HybridIndexError):
    """Fail-closed error raised when an index DB is corrupt or schema-mismatched."""


class InvalidInputError(HybridIndexError):
    """Invalid CLI arguments or missing repository inputs (exit code 2)."""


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


def _norm_sym(value: str) -> str:
    return value.strip(STRIP_CHARS).lower()


def _expand_symbol_tokens(raw_values: list[tuple[str, str, float]]) -> list[tuple[str, str, float]]:
    """Expand raw (token, kind, weight) pairs into normalized exact lookup entries."""
    best: dict[tuple[str, str], float] = {}
    strip_chars = STRIP_CHARS

    for raw, kind, weight in raw_values:
        if not raw or not isinstance(raw, str):
            continue
        trimmed = raw.strip(strip_chars)
        if not trimmed or len(trimmed) > 160:
            continue
        norm = trimmed.lower()
        key = (norm, kind)
        if weight > best.get(key, 0.0):
            best[key] = weight

        # Repo slugs: index full owner/repo AND repo name
        if kind == "repo" and "/" in norm:
            owner, _, repo_name = norm.partition("/")
            if repo_name:
                w = weight * 0.9 if weight * 0.9 > 1.5 else 1.5
                k = (repo_name, "slug")
                if w > best.get(k, 0.0):
                    best[k] = w
            if owner:
                w = weight * 0.5 if weight * 0.5 > 0.8 else 0.8
                k = (owner, "slug")
                if w > best.get(k, 0.0):
                    best[k] = w
        elif kind in ("id", "symbol", "slug"):
            # CamelCase splits only when mixed case is actually present
            if trimmed != norm and not trimmed.isupper():
                camel_parts = CAMEL_SPLIT_RE.split(trimmed)
                if len(camel_parts) > 1:
                    w = weight * 0.7 if weight * 0.7 > 1.0 else 1.0
                    for part in camel_parts:
                        p = part.strip(strip_chars).lower()
                        if len(p) >= 2:
                            k = (p, "symbol")
                            if w > best.get(k, 0.0):
                                best[k] = w
            if "." in norm or "/" in norm or ":" in norm:
                segs = SEG_SPLIT_RE.split(norm)
            else:
                segs = (norm,)
            w_seg = weight * 0.75 if weight * 0.75 > 1.0 else 1.0
            w_dash = weight * 0.55 if weight * 0.55 > 0.8 else 0.8
            w_under = weight * 0.6 if weight * 0.6 > 0.9 else 0.9
            for seg in segs:
                if len(seg) >= 2 and seg != norm:
                    k = (seg, "slug")
                    if w_seg > best.get(k, 0.0):
                        best[k] = w_seg
                if "-" in seg:
                    for sub in seg.split("-"):
                        if len(sub) >= 2:
                            k = (sub, "symbol")
                            if w_dash > best.get(k, 0.0):
                                best[k] = w_dash
                if "_" in seg:
                    for sub in seg.split("_"):
                        if len(sub) >= 2:
                            k = (sub, "symbol")
                            if w_under > best.get(k, 0.0):
                                best[k] = w_under

    return [(sym, kind, weight) for (sym, kind), weight in best.items()]


def _load_allowlist(root: Path) -> frozenset[str]:
    path = root / "schemas" / "licence-allowlist.json"
    if not path.is_file():
        raise InvalidInputError(f"missing licence allowlist: {path}")
    try:
        data = json.loads(path.read_bytes())
        return frozenset(str(x) for x in data["allowed"])
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise InvalidInputError(f"invalid licence allowlist {path}: {exc}") from exc


def _collect_input_files(root: Path) -> list[tuple[str, Path]]:
    """Deterministically collect all catalog input files via fast os.scandir."""
    catalogs_dir = root / "catalogs"
    if not catalogs_dir.is_dir():
        raise InvalidInputError(f"catalogs directory not found: {catalogs_dir}")

    selected: list[tuple[str, Path]] = []
    allowlist_path = root / "schemas" / "licence-allowlist.json"
    if allowlist_path.is_file():
        selected.append(("schemas/licence-allowlist.json", allowlist_path))

    def _walk_shards(shelf: str, shards_root: Path) -> None:
        stack = [(f"catalogs/{shelf}/shards", shards_root)]
        while stack:
            rel_prefix, cur_dir = stack.pop()
            try:
                with os.scandir(cur_dir) as it:
                    for entry in it:
                        name = entry.name
                        if entry.is_dir(follow_symlinks=False):
                            stack.append((f"{rel_prefix}/{name}", Path(entry.path)))
                        elif name.endswith(".shard.json") and entry.is_file(follow_symlinks=False):
                            selected.append((f"{rel_prefix}/{name}", Path(entry.path)))
            except OSError:
                continue

    with os.scandir(catalogs_dir) as top_it:
        for shelf_entry in top_it:
            if not shelf_entry.is_dir(follow_symlinks=False):
                continue
            shelf = shelf_entry.name
            shelf_path = Path(shelf_entry.path)
            with os.scandir(shelf_path) as s_it:
                for entry in s_it:
                    name = entry.name
                    if entry.is_file(follow_symlinks=False):
                        if name in ("manifest.json", "entries.json", "index.json", "bibliography.json"):
                            selected.append((f"catalogs/{shelf}/{name}", Path(entry.path)))
                        elif shelf == "os-coverage-map" and name == "os-map.json":
                            selected.append((f"catalogs/{shelf}/{name}", Path(entry.path)))
                        elif shelf == "god-questions" and name == "tier-0-crown-12.json":
                            selected.append((f"catalogs/{shelf}/{name}", Path(entry.path)))
                        elif shelf == "ui-hub" and name == "looks.json":
                            selected.append((f"catalogs/{shelf}/{name}", Path(entry.path)))
                        elif shelf == "declassified" and name in ("collections.json", "source-index.json"):
                            selected.append((f"catalogs/{shelf}/{name}", Path(entry.path)))
                        elif shelf == "vertical-atlas" and name.endswith(".json"):
                            selected.append((f"catalogs/{shelf}/{name}", Path(entry.path)))
                    elif entry.is_dir(follow_symlinks=False):
                        if name == "shards":
                            _walk_shards(shelf, Path(entry.path))
                        elif shelf == "god-questions" and name == "tier-1":
                            with os.scandir(entry.path) as t1_it:
                                for t1 in t1_it:
                                    if t1.name.endswith(".jsonl") and t1.is_file(follow_symlinks=False):
                                        selected.append((f"catalogs/god-questions/tier-1/{t1.name}", Path(t1.path)))

    selected.sort(key=lambda item: item[0])
    return selected


def _read_and_hash_inputs(root: Path, input_files: list[tuple[str, Path]] | None = None) -> tuple[str, list[tuple[str, bytes]]]:
    """Read all input files once and compute their deterministic SHA-256."""
    files = input_files if input_files is not None else _collect_input_files(root)
    h = hashlib.sha256()
    h.update(f"{SCHEMA_ID}\0v{DB_SCHEMA_VERSION}\0".encode("utf-8"))
    blobs: list[tuple[str, bytes]] = []
    for rel, path in files:
        raw = path.read_bytes()
        h.update(rel.encode("utf-8") + b"\0" + hashlib.sha256(raw).digest() + b"\n")
        blobs.append((rel, raw))
    return h.hexdigest(), blobs


def compute_source_hash(root: Path, input_files: list[tuple[str, Path]] | None = None) -> str:
    """Compute a deterministic SHA-256 over all source inputs and schema version."""
    digest, _ = _read_and_hash_inputs(root, input_files)
    return digest


def _infer_os_domain(shelf: str, text_hint: str = "", explicit_os: str | None = None) -> str:
    if explicit_os and explicit_os in sc.ENTERPRISE_OS_TAXONOMY:
        return explicit_os
    if shelf in SHELF_TO_OS_DOMAIN:
        return SHELF_TO_OS_DOMAIN[shelf]
    low = f"{shelf} {text_hint}".lower()
    if any(k in low for k in ("rls", "auth", "oauth", "oidc", "rbac", "rebac", "spiffe", "secret")):
        return "identity-auth-secrets-os"
    if any(k in low for k in ("slsa", "sbom", "supply", "graft", "osv")):
        return "supply-chain-release-os"
    if any(k in low for k in ("ledger", "accounting", "billing", "finops", "invoice", "payment", "vietqr")):
        return "finops-billing-money-os"
    if any(k in low for k in ("tmpfs", "otel", "telemetry", "alert", "slo", "sre", "canary")):
        return "observability-sre-os"
    if any(k in low for k in ("privacy", "gdpr", "compliance", "pii", "sovereign")):
        return "compliance-privacy-sovereignty-os"
    if any(k in low for k in ("security", "vuln", "cve", "sandbox", "taint")):
        return "security-os"
    return "knowledge-research-compiler-os"


def _make_doc(
    *,
    doc_key: str,
    shelf: str,
    kind: str,
    doc_id: str,
    title: str,
    spdx: str,
    allowed: frozenset[str],
    os_domain: str,
    repo: str | None,
    sha: str | None,
    source_path: str,
    body: str,
    raw_symbols: list[tuple[str, str, float]],
) -> dict[str, Any]:
    clean_spdx = (spdx or "UNKNOWN").strip()
    clean_repo = repo.lower().strip() if isinstance(repo, str) and repo.strip() else None
    clean_sha = sha.strip() if isinstance(sha, str) and sha.strip() else None

    sym_inputs: list[tuple[str, str, float]] = [
        (doc_id, "id", 2.5),
        (shelf, "domain", 1.2),
        (os_domain, "domain", 1.3),
        *raw_symbols,
    ]
    if clean_repo:
        sym_inputs.append((clean_repo, "repo", 2.5))
    expanded = _expand_symbol_tokens(sym_inputs)
    symbols_text = " ".join({sym for sym, _, _ in expanded})
    clean_body = " ".join(str(body).split())
    snippet = clean_body[:240]

    return {
        "doc_key": doc_key,
        "shelf": shelf,
        "kind": kind,
        "id": doc_id,
        "title": " ".join(str(title).split()),
        "spdx": clean_spdx,
        "permissive": 1 if clean_spdx in allowed else 0,
        "os_domain": os_domain,
        "repo": clean_repo,
        "sha": clean_sha,
        "source_path": source_path,
        "body": clean_body,
        "symbols_text": symbols_text,
        "symbols": expanded,
        "snippet": snippet,
    }


def collect_documents(
    root: Path,
    *,
    input_blobs: list[tuple[str, bytes]] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Collect all normalized index documents across every shelf in Great Library."""
    if input_blobs is None:
        _, blobs = _read_and_hash_inputs(root)
    else:
        blobs = input_blobs

    allowed: frozenset[str] | None = None
    for rel, raw in blobs:
        if rel == "schemas/licence-allowlist.json":
            try:
                allowed = frozenset(str(x) for x in json.loads(raw)["allowed"])
            except (ValueError, KeyError, TypeError) as exc:
                raise InvalidInputError(f"invalid licence allowlist: {exc}") from exc
            break
    if allowed is None:
        allowed = _load_allowlist(root)

    # Load all shelf manifests first so every shelf has default licence & metadata
    manifests: dict[str, dict[str, Any]] = {}
    for rel, raw in blobs:
        parts = rel.split("/")
        if len(parts) == 3 and parts[0] == "catalogs" and parts[2] == "manifest.json":
            manifests[parts[1]] = json.loads(raw)

    docs: list[dict[str, Any]] = []
    seen_keys: set[str] = set()
    counts_by_kind: dict[str, int] = defaultdict(int)

    def _append(doc: dict[str, Any]) -> None:
        key = doc["doc_key"]
        if key in seen_keys:
            return
        seen_keys.add(key)
        docs.append(doc)
        counts_by_kind[doc["kind"]] += 1

    # 1. Shelf manifests (covers all 24+ shelves including pointer & template shelves)
    for shelf_id in sorted(manifests):
        m = manifests[shelf_id]
        ptr = m.get("pointer") if isinstance(m.get("pointer"), dict) else {}
        repo = _extract_github_slug(ptr.get("url"))
        sha = ptr.get("commit") if isinstance(ptr.get("commit"), str) else None
        spdx = str(m.get("licence", "UNKNOWN"))
        os_dom = _infer_os_domain(shelf_id, str(m.get("what", "")))
        raw_syms = [
            (shelf_id, "slug", 2.0),
            (str(m.get("title", "")), "symbol", 1.2),
        ]
        if m.get("engine"):
            raw_syms.append((str(m["engine"]), "symbol", 1.0))
        _append(_make_doc(
            doc_key=f"manifest:{shelf_id}",
            shelf=shelf_id,
            kind="shelf-manifest",
            doc_id=f"shelf:{shelf_id}",
            title=str(m.get("title", shelf_id)),
            spdx=spdx,
            allowed=allowed,
            os_domain=os_dom,
            repo=repo,
            sha=sha,
            source_path=f"catalogs/{shelf_id}/manifest.json",
            body=f"{m.get('what', '')} state={m.get('state', '')} unit={m.get('unit', '')} {ptr.get('why', '')}",
            raw_symbols=raw_syms,
        ))

    # 2. Iterate remaining collected catalog blobs deterministically
    for rel, raw in blobs:
        if not rel.startswith("catalogs/"):
            continue
        parts = rel.split("/")
        shelf = parts[1]
        fname = parts[-1]
        shelf_lic = str(manifests.get(shelf, {}).get("licence", "MIT"))

        if fname == "manifest.json":
            continue

        # 2a. Compiled shards (*.shard.json)
        if fname.endswith(".shard.json") and "shards" in parts:
            shard = json.loads(raw)
            if shard.get("stage") == "cut":
                continue
            sid = str(shard.get("id", fname[:-11]))
            spdx = str(shard.get("licence", shelf_lic))
            os_dom = sc.classify_enterprise_os(shard)
            sources = shard.get("sources", []) if isinstance(shard.get("sources"), list) else []
            primary_repo: str | None = None
            primary_sha: str | None = None
            raw_syms: list[tuple[str, str, float]] = [
                (str(shard.get("sub_pillar", "")), "slug", 1.6),
                (str(shard.get("pillar", "")), "domain", 1.1),
                (str(shard.get("kind", "")), "tag", 0.8),
            ]
            source_notes: list[str] = []
            for src in sources:
                if not isinstance(src, dict):
                    continue
                ref = str(src.get("ref", ""))
                note = str(src.get("note", ""))
                source_notes.append(f"{ref} {note}")
                slug = _extract_github_slug(ref)
                if slug:
                    raw_syms.append((slug, "repo", 1.8))
                    if primary_repo is None:
                        primary_repo = slug
                        if isinstance(src.get("commit"), str):
                            primary_sha = src["commit"]
            for consumer in shard.get("target_consumers", []) or []:
                if isinstance(consumer, str):
                    raw_syms.append((consumer, "symbol", 1.1))
            for wired in shard.get("wired_in", []) or []:
                if isinstance(wired, dict):
                    if wired.get("symbol"):
                        raw_syms.append((str(wired["symbol"]), "symbol", 2.0))
                    if wired.get("path"):
                        raw_syms.append((str(wired["path"]), "symbol", 1.4))

            body = " ".join([
                str(shard.get("pillar", "")),
                str(shard.get("sub_pillar", "")),
                str(shard.get("why_10x", "")),
                " ".join(str(r) for r in shard.get("reasoning", []) or []),
                str(shard.get("success_criteria", "")),
                str(shard.get("falsifier", "")),
                " ".join(source_notes),
            ])
            _append(_make_doc(
                doc_key=f"shard:{shelf}:{sid}",
                shelf=shelf,
                kind="shard",
                doc_id=sid,
                title=str(shard.get("title", sid)),
                spdx=spdx,
                allowed=allowed,
                os_domain=os_dom,
                repo=primary_repo,
                sha=primary_sha,
                source_path=rel,
                body=body,
                raw_symbols=raw_syms,
            ))
            continue

        # 2b. entries.json
        if len(parts) == 3 and fname == "entries.json":
            doc = json.loads(raw)
            for item in doc.get("entries", []):
                if not isinstance(item, dict):
                    continue
                eid = str(item.get("id", ""))
                if not eid:
                    continue
                cit = item.get("citation") if isinstance(item.get("citation"), dict) else {}
                spdx = str(cit.get("licence", cit.get("license", shelf_lic)))
                repo = _extract_github_slug(cit.get("url"))
                sha = cit.get("commit") if isinstance(cit.get("commit"), str) else None
                tags = [str(t) for t in item.get("tags", []) or []]
                raw_syms = [(t, "tag", 1.5) for t in tags]
                if item.get("pillar"):
                    raw_syms.append((str(item["pillar"]), "domain", 1.1))
                if item.get("shard"):
                    raw_syms.append((str(item["shard"]), "symbol", 1.5))
                if repo:
                    raw_syms.append((repo, "repo", 2.4))
                # If title looks like owner/repo or package identifier, boost it as symbol
                title = str(item.get("title", eid))
                if "/" in title and " " not in title.strip():
                    raw_syms.append((title.strip(), "repo", 2.4))
                body = " ".join([
                    str(item.get("summary", "")),
                    " ".join(tags),
                    str(item.get("success_criteria", "")),
                    str(item.get("falsifier", "")),
                    str(cit.get("locator", "")),
                ])
                os_dom = _infer_os_domain(shelf, f"{title} {body}")
                _append(_make_doc(
                    doc_key=f"entry:{shelf}:{eid}",
                    shelf=shelf,
                    kind="entry",
                    doc_id=eid,
                    title=title,
                    spdx=spdx,
                    allowed=allowed,
                    os_domain=os_dom,
                    repo=repo,
                    sha=sha,
                    source_path=f"{rel}#{eid}",
                    body=body,
                    raw_symbols=raw_syms,
                ))
            continue

        # 2c. index.json (OS research shelves)
        if len(parts) == 3 and fname == "index.json":
            doc = json.loads(raw)
            if doc.get("schema") != "great-library.os-research-shelf/1":
                continue
            ent_os = _infer_os_domain(shelf, explicit_os=doc.get("enterprise_os"))
            for repo_item in doc.get("permissive_oss_repos", []):
                if not isinstance(repo_item, dict):
                    continue
                rid = str(repo_item.get("id", ""))
                repo_slug = str(repo_item.get("repo", "")).strip()
                url_slug = _extract_github_slug(repo_item.get("url"))
                final_repo = (url_slug or repo_slug).lower() if (url_slug or repo_slug) else None
                spdx = str(repo_item.get("licence", shelf_lic))
                sha = repo_item.get("commit") if isinstance(repo_item.get("commit"), str) else None
                cat = str(repo_item.get("category", ""))
                siso_dom = str(repo_item.get("siso_domain", ""))
                raw_syms = [
                    (cat, "tag", 1.5),
                    (siso_dom, "domain", 1.2),
                ]
                if final_repo:
                    raw_syms.append((final_repo, "repo", 2.5))
                body = " ".join([
                    cat,
                    str(repo_item.get("what", "")),
                    str(repo_item.get("why_10x", "")),
                    str(repo_item.get("verification_note", "")),
                ])
                _append(_make_doc(
                    doc_key=f"index-repo:{shelf}:{rid}",
                    shelf=shelf,
                    kind="oss-repo",
                    doc_id=rid,
                    title=repo_slug or rid,
                    spdx=spdx,
                    allowed=allowed,
                    os_domain=ent_os,
                    repo=final_repo,
                    sha=sha,
                    source_path=f"{rel}#{rid}",
                    body=body,
                    raw_symbols=raw_syms,
                ))
            for std in doc.get("standards_and_papers", []):
                if not isinstance(std, dict):
                    continue
                sid = str(std.get("id", ""))
                raw_syms = [
                    (str(std.get("category", "")), "tag", 1.4),
                    (str(std.get("organization", "")), "symbol", 1.3),
                    (str(std.get("siso_domain", "")), "domain", 1.1),
                ]
                body = " ".join([
                    str(std.get("organization", "")),
                    str(std.get("category", "")),
                    " ".join(str(inv) for inv in std.get("invariants", []) or []),
                ])
                _append(_make_doc(
                    doc_key=f"index-std:{shelf}:{sid}",
                    shelf=shelf,
                    kind="standard",
                    doc_id=sid,
                    title=str(std.get("title", sid)),
                    spdx=shelf_lic,
                    allowed=allowed,
                    os_domain=ent_os,
                    repo=_extract_github_slug(std.get("url")),
                    sha=None,
                    source_path=f"{rel}#{sid}",
                    body=body,
                    raw_symbols=raw_syms,
                ))
            for bp in doc.get("engineering_blueprints", []):
                if not isinstance(bp, dict):
                    continue
                bid = str(bp.get("id", ""))
                raw_syms = [
                    (str(bp.get("company", "")), "symbol", 1.3),
                    (str(bp.get("siso_domain", "")), "domain", 1.1),
                ]
                body = " ".join([
                    str(bp.get("company", "")),
                    " ".join(str(k) for k in bp.get("key_patterns", []) or []),
                ])
                _append(_make_doc(
                    doc_key=f"index-bp:{shelf}:{bid}",
                    shelf=shelf,
                    kind="blueprint",
                    doc_id=bid,
                    title=str(bp.get("title", bid)),
                    spdx=shelf_lic,
                    allowed=allowed,
                    os_domain=ent_os,
                    repo=_extract_github_slug(bp.get("url")),
                    sha=None,
                    source_path=f"{rel}#{bid}",
                    body=body,
                    raw_symbols=raw_syms,
                ))
            for th in doc.get("public_thinkers", []):
                if not isinstance(th, dict):
                    continue
                tid = str(th.get("id", ""))
                raw_syms = [
                    (str(th.get("name", "")), "symbol", 1.6),
                    (str(th.get("affiliation", "")), "tag", 1.1),
                ]
                body = f"{th.get('affiliation', '')} {th.get('focus', '')} {th.get('canonical_work', '')}"
                _append(_make_doc(
                    doc_key=f"index-thinker:{shelf}:{tid}",
                    shelf=shelf,
                    kind="thinker",
                    doc_id=tid,
                    title=str(th.get("name", tid)),
                    spdx=shelf_lic,
                    allowed=allowed,
                    os_domain=ent_os,
                    repo=_extract_github_slug(th.get("url")),
                    sha=None,
                    source_path=f"{rel}#{tid}",
                    body=body,
                    raw_symbols=raw_syms,
                ))
            continue

        # 2d. bibliography.json
        if len(parts) == 3 and fname == "bibliography.json":
            doc = json.loads(raw)
            os_dom = _infer_os_domain(shelf)
            for item in doc.get("entries", []):
                if not isinstance(item, dict):
                    continue
                bid = str(item.get("id", ""))
                domains = [str(d) for d in item.get("domains", []) or []]
                raw_syms = [(d, "tag", 1.4) for d in domains]
                raw_syms.append((str(item.get("type", "")), "tag", 0.9))
                pubs = [str(w.get("title", "")) for w in item.get("publications", []) or [] if isinstance(w, dict)]
                body = " ".join([
                    str(item.get("type", "")),
                    " ".join(domains),
                    " ".join(str(x) for x in item.get("invariants", []) or []),
                    " ".join(str(x) for x in item.get("practices", []) or []),
                    str(item.get("focus", "")),
                    str(item.get("lesson", "")),
                    " ".join(pubs),
                ])
                _append(_make_doc(
                    doc_key=f"bib:{shelf}:{bid}",
                    shelf=shelf,
                    kind="bibliography",
                    doc_id=bid,
                    title=str(item.get("title", bid)),
                    spdx=shelf_lic,
                    allowed=allowed,
                    os_domain=os_dom,
                    repo=_extract_github_slug(item.get("url")),
                    sha=None,
                    source_path=f"{rel}#{bid}",
                    body=body,
                    raw_symbols=raw_syms,
                ))
            continue

        # 2e. os-coverage-map/os-map.json
        if rel == "catalogs/os-coverage-map/os-map.json":
            doc = json.loads(raw)
            for sys_obj in doc.get("systems", []):
                if not isinstance(sys_obj, dict):
                    continue
                sys_id = str(sys_obj.get("id", ""))
                sys_name = str(sys_obj.get("name", sys_id))
                sys_owns = str(sys_obj.get("owns", ""))
                subs = sys_obj.get("subdomains", []) or []
                body = " ".join([
                    sys_owns,
                    " ".join(str(s.get("name", "")) for s in subs if isinstance(s, dict)),
                    " ".join(str(b) for b in sys_obj.get("blindspots", []) or []),
                    " ".join(str(t.get("what", "")) for t in sys_obj.get("zero_token_compilation_targets", []) or [] if isinstance(t, dict)),
                    " ".join(str(n) for n in sys_obj.get("next_research_targets", []) or []),
                ])
                _append(_make_doc(
                    doc_key=f"os-map:sys:{sys_id}",
                    shelf="os-coverage-map",
                    kind="os-system",
                    doc_id=sys_id,
                    title=sys_name,
                    spdx=shelf_lic,
                    allowed=allowed,
                    os_domain=sys_id,
                    repo=None,
                    sha=None,
                    source_path=f"{rel}#{sys_id}",
                    body=body,
                    raw_symbols=[(sys_id, "domain", 2.2)],
                ))
                for sub in subs:
                    if not isinstance(sub, dict):
                        continue
                    sub_id = str(sub.get("id", ""))
                    sub_name = str(sub.get("name", sub_id))
                    ev = " ".join(str(e) for e in sub.get("evidence", []) or [])
                    _append(_make_doc(
                        doc_key=f"os-map:sub:{sys_id}:{sub_id}",
                        shelf="os-coverage-map",
                        kind="os-subdomain",
                        doc_id=f"{sys_id}/{sub_id}",
                        title=f"{sys_name}: {sub_name}",
                        spdx=shelf_lic,
                        allowed=allowed,
                        os_domain=sys_id,
                        repo=None,
                        sha=None,
                        source_path=f"{rel}#{sys_id}/{sub_id}",
                        body=f"{sub_name} {sys_owns} {ev}",
                        raw_symbols=[(sub_id, "slug", 2.0), (sys_id, "domain", 1.5)],
                    ))
            continue

        # 2f. god-questions
        if rel == "catalogs/god-questions/tier-0-crown-12.json":
            doc = json.loads(raw)
            for q in doc.get("questions", []):
                if not isinstance(q, dict):
                    continue
                qid = str(q.get("id", ""))
                _append(_make_doc(
                    doc_key=f"gq:t0:{qid}",
                    shelf="god-questions",
                    kind="god-question",
                    doc_id=qid,
                    title=str(q.get("question", qid)),
                    spdx=shelf_lic,
                    allowed=allowed,
                    os_domain="knowledge-research-compiler-os",
                    repo=None,
                    sha=None,
                    source_path=f"{rel}#{qid}",
                    body=f"crown question {q.get('domain', '')} {q.get('question', '')}",
                    raw_symbols=[(str(q.get("domain", "")), "tag", 1.3)],
                ))
            continue

        if rel.startswith("catalogs/god-questions/tier-1/") and fname.endswith(".jsonl"):
            for line in raw.decode("utf-8").splitlines():
                if not line.strip():
                    continue
                q = json.loads(line)
                qid = str(q.get("id", ""))
                _append(_make_doc(
                    doc_key=f"gq:t1:{qid}",
                    shelf="god-questions",
                    kind="god-question",
                    doc_id=qid,
                    title=str(q.get("question", qid)),
                    spdx=shelf_lic,
                    allowed=allowed,
                    os_domain="knowledge-research-compiler-os",
                    repo=None,
                    sha=None,
                    source_path=f"{rel}#{qid}",
                    body=f"{q.get('bundle', '')} {q.get('sub_domain', '')} {q.get('current_cliff', '')} {q.get('question', '')}",
                    raw_symbols=[(str(q.get("bundle", "")), "tag", 1.2), (str(q.get("sub_domain", "")), "tag", 1.2)],
                ))
            continue

        # 2g. ui-hub/looks.json
        if rel == "catalogs/ui-hub/looks.json":
            doc = json.loads(raw)
            for look in doc.get("looks", []):
                if not isinstance(look, dict):
                    continue
                lid = str(look.get("i", ""))
                name = str(look.get("n", lid))
                one = str(look.get("one", ""))
                _append(_make_doc(
                    doc_key=f"ui-look:{lid}",
                    shelf="ui-hub",
                    kind="ui-look",
                    doc_id=lid,
                    title=f"{name}: {one}" if one else name,
                    spdx=shelf_lic,
                    allowed=allowed,
                    os_domain="business-trade-product-os",
                    repo=None,
                    sha=None,
                    source_path=f"{rel}#{lid}",
                    body=f"ui look {name} {one}",
                    raw_symbols=[(name, "symbol", 1.8)],
                ))
            continue

        # 2h. declassified
        if rel == "catalogs/declassified/collections.json":
            doc = json.loads(raw)
            for col in doc.get("collections", []):
                if not isinstance(col, dict):
                    continue
                cid = str(col.get("id", ""))
                _append(_make_doc(
                    doc_key=f"declassified:col:{cid}",
                    shelf="declassified",
                    kind="declassified-collection",
                    doc_id=cid,
                    title=str(col.get("title", cid)),
                    spdx=shelf_lic,
                    allowed=allowed,
                    os_domain="knowledge-research-compiler-os",
                    repo=None,
                    sha=None,
                    source_path=f"{rel}#{cid}",
                    body=f"{col.get('theme', '')} {col.get('scope', '')}",
                    raw_symbols=[(str(col.get("theme", "")), "tag", 1.3)],
                ))
            continue

        if rel == "catalogs/declassified/source-index.json":
            doc = json.loads(raw)
            for src in doc.get("sources", []):
                if not isinstance(src, dict):
                    continue
                sid = str(src.get("id", ""))
                _append(_make_doc(
                    doc_key=f"declassified:src:{sid}",
                    shelf="declassified",
                    kind="declassified-source",
                    doc_id=sid,
                    title=str(src.get("name", sid)),
                    spdx=shelf_lic,
                    allowed=allowed,
                    os_domain="knowledge-research-compiler-os",
                    repo=None,
                    sha=None,
                    source_path=f"{rel}#{sid}",
                    body=f"{src.get('owner', '')} {src.get('jurisdiction', '')} {src.get('source_class', '')} {src.get('locator', '')}",
                    raw_symbols=[(str(src.get("owner", "")), "symbol", 1.4), (str(src.get("jurisdiction", "")), "tag", 1.1)],
                ))
            continue

        # 2i. vertical-atlas/*.json
        if shelf == "vertical-atlas" and fname.endswith(".json"):
            doc = json.loads(raw)
            stem = fname[:-5]
            for cap in doc.get("capabilities", []):
                if not isinstance(cap, dict):
                    continue
                cid = str(cap.get("job_id", cap.get("id", "")))
                if not cid:
                    continue
                spdx = str(cap.get("licence", shelf_lic))
                pkgs = cap.get("recommended_packages", []) or []
                primary_repo: str | None = None
                raw_syms: list[tuple[str, str, float]] = [
                    (str(cap.get("domain", "")), "tag", 1.5),
                    *[(str(r), "tag", 1.1) for r in cap.get("replaces", []) or []],
                ]
                pkg_notes: list[str] = []
                for pkg in pkgs:
                    if not isinstance(pkg, dict):
                        continue
                    rslug = str(pkg.get("repo", "")).strip().lower() or _extract_github_slug(pkg.get("url"))
                    if rslug:
                        raw_syms.append((rslug, "repo", 1.8))
                        if primary_repo is None:
                            primary_repo = rslug
                    pkg_notes.append(f"{rslug or ''} {pkg.get('role', '')}")
                body = f"{cap.get('summary', '')} {' '.join(pkg_notes)}"
                _append(_make_doc(
                    doc_key=f"va:{stem}:{cid}",
                    shelf="vertical-atlas",
                    kind="vertical-capability",
                    doc_id=cid,
                    title=str(cap.get("title", cap.get("name", cid))),
                    spdx=spdx,
                    allowed=allowed,
                    os_domain="business-trade-product-os",
                    repo=primary_repo,
                    sha=None,
                    source_path=f"{rel}#{cid}",
                    body=body,
                    raw_symbols=raw_syms,
                ))

    docs.sort(key=lambda d: (d["shelf"], d["kind"], d["id"], d["doc_key"]))
    return docs, dict(sorted(counts_by_kind.items()))


def _open_readonly(db_path: Path) -> sqlite3.Connection:
    if not db_path.is_file():
        raise CorruptIndexError(f"index database not found: {db_path}")
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        return conn
    except sqlite3.Error as exc:
        raise CorruptIndexError(f"cannot open index database {db_path}: {exc}") from exc


def verify_index(db_path: Path, *, deep: bool = False, conn: sqlite3.Connection | None = None) -> dict[str, str]:
    """Fail-closed integrity & schema verification of an existing SQLite FTS5 index."""
    db_path = Path(db_path)
    if not db_path.is_file():
        raise CorruptIndexError(f"index database not found: {db_path}")
    try:
        with open(db_path, "rb") as fh:
            header = fh.read(16)
    except OSError as exc:
        raise CorruptIndexError(f"cannot read index database {db_path}: {exc}") from exc
    if header != SQLITE_MAGIC:
        raise CorruptIndexError(f"corrupt sqlite header in {db_path}")

    owns_conn = conn is None
    if conn is None:
        conn = _open_readonly(db_path)
    try:
        if deep:
            try:
                qc = conn.execute("PRAGMA quick_check").fetchone()
            except sqlite3.DatabaseError as exc:
                raise CorruptIndexError(f"corrupt sqlite database {db_path}: {exc}") from exc
            if not qc or qc[0] != "ok":
                raise CorruptIndexError(f"sqlite integrity check failed for {db_path}: {qc[0] if qc else 'unknown'}")

        tables = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type IN ('table', 'virtual table')").fetchall()
        }
        missing = sorted(REQUIRED_TABLES - tables)
        if missing:
            raise CorruptIndexError(f"index schema mismatch in {db_path}: missing tables {missing}")

        meta = {row["key"]: row["value"] for row in conn.execute("SELECT key, value FROM meta").fetchall()}
        if meta.get("schema") != SCHEMA_ID:
            raise CorruptIndexError(
                f"index schema mismatch in {db_path}: got {meta.get('schema')!r}, expected {SCHEMA_ID!r}"
            )
        if meta.get("schema_version") != DB_SCHEMA_VERSION:
            raise CorruptIndexError(
                f"index schema_version mismatch in {db_path}: got {meta.get('schema_version')!r}, expected {DB_SCHEMA_VERSION!r}"
            )
        if not meta.get("source_hash") or not re.fullmatch(r"[0-9a-f]{64}", meta["source_hash"]):
            raise CorruptIndexError(f"index metadata missing valid source_hash in {db_path}")

        actual_docs = conn.execute("SELECT COUNT(*) FROM docs").fetchone()[0]
        expected_docs = int(meta.get("doc_count", "-1"))
        if actual_docs != expected_docs:
            raise CorruptIndexError(
                f"index doc_count mismatch in {db_path}: meta says {expected_docs}, table has {actual_docs}"
            )

        # Probe FTS5 & doc_symbols tables to fail closed on corrupted index pages
        conn.execute("SELECT rowid FROM docs_fts LIMIT 1").fetchall()
        conn.execute("SELECT doc_rowid FROM doc_symbols LIMIT 1").fetchall()
        return meta
    except sqlite3.Error as exc:
        raise CorruptIndexError(f"sqlite failure verifying {db_path}: {exc}") from exc
    finally:
        if owns_conn:
            conn.close()


def build_index(
    root: Path = ROOT,
    db_path: Path = DEFAULT_DB_PATH,
    *,
    force: bool = False,
) -> dict[str, Any]:
    """Build (or skip if unchanged) the deterministic SQLite FTS5 + Symbols index."""
    t0 = time.perf_counter()
    db_path = Path(db_path)
    source_hash, input_blobs = _read_and_hash_inputs(root)

    if db_path.exists():
        if not force:
            # Fail closed if existing DB is corrupt or schema-mismatched
            meta = verify_index(db_path, deep=False)
            if meta.get("source_hash") == source_hash:
                elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                return {
                    "schema": SCHEMA_ID,
                    "db_path": str(db_path),
                    "rebuilt": False,
                    "skipped_reason": "source_hash_unchanged",
                    "source_hash": source_hash,
                    "doc_count": int(meta["doc_count"]),
                    "shelf_count": int(meta.get("shelf_count", "0")),
                    "shard_count": int(meta.get("shard_count", "0")),
                    "symbol_count": int(meta.get("symbol_count", "0")),
                    "elapsed_ms": elapsed_ms,
                }

    docs, counts_by_kind = collect_documents(root, input_blobs=input_blobs)
    shelves = sorted({d["shelf"] for d in docs})
    shard_count = counts_by_kind.get("shard", 0)

    db_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".hybrid-index-", suffix=".sqlite3.tmp", dir=str(db_path.parent))
    os.close(fd)
    tmp_path = Path(tmp_name)

    try:
        conn = sqlite3.connect(str(tmp_path))
        try:
            conn.executescript(
                """
                PRAGMA synchronous = OFF;
                PRAGMA journal_mode = OFF;
                PRAGMA locking_mode = EXCLUSIVE;
                PRAGMA temp_store = MEMORY;
                PRAGMA cache_size = -16384;

                CREATE TABLE meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );

                CREATE TABLE docs (
                    rowid INTEGER PRIMARY KEY,
                    doc_key TEXT NOT NULL UNIQUE,
                    shelf TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    spdx TEXT NOT NULL,
                    permissive INTEGER NOT NULL,
                    os_domain TEXT NOT NULL,
                    repo TEXT,
                    sha TEXT,
                    source_path TEXT NOT NULL,
                    snippet TEXT NOT NULL
                );

                CREATE TABLE doc_symbols (
                    symbol TEXT NOT NULL,
                    doc_rowid INTEGER NOT NULL,
                    kind TEXT NOT NULL,
                    weight REAL NOT NULL
                );

                CREATE VIRTUAL TABLE docs_fts USING fts5(
                    id,
                    title,
                    symbols,
                    body,
                    shelf,
                    os_domain,
                    tokenize='porter unicode61'
                );
                """
            )

            doc_rows: list[tuple[Any, ...]] = []
            fts_rows: list[tuple[Any, ...]] = []
            sym_rows: list[tuple[Any, ...]] = []

            for rowid, doc in enumerate(docs, 1):
                doc_rows.append((
                    rowid,
                    doc["doc_key"],
                    doc["shelf"],
                    doc["kind"],
                    doc["id"],
                    doc["title"],
                    doc["spdx"],
                    doc["permissive"],
                    doc["os_domain"],
                    doc["repo"],
                    doc["sha"],
                    doc["source_path"],
                    doc["snippet"],
                ))
                fts_rows.append((
                    rowid,
                    doc["id"],
                    doc["title"],
                    doc["symbols_text"],
                    doc["body"],
                    doc["shelf"],
                    doc["os_domain"],
                ))
                for sym, sym_kind, weight in doc["symbols"]:
                    sym_rows.append((sym, rowid, sym_kind, weight))

            with conn:
                conn.executemany(
                    "INSERT INTO docs(rowid, doc_key, shelf, kind, id, title, spdx, permissive, os_domain, repo, sha, source_path, snippet) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    doc_rows,
                )
                conn.executemany(
                    "INSERT INTO docs_fts(rowid, id, title, symbols, body, shelf, os_domain) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    fts_rows,
                )
                conn.executemany(
                    "INSERT INTO doc_symbols(symbol, doc_rowid, kind, weight) VALUES (?, ?, ?, ?)",
                    sym_rows,
                )
                conn.execute("CREATE INDEX idx_docs_shelf ON docs(shelf)")
                conn.execute("CREATE INDEX idx_docs_os_domain ON docs(os_domain)")
                conn.execute("CREATE INDEX idx_docs_permissive ON docs(permissive)")
                conn.execute("CREATE INDEX idx_doc_symbols_symbol ON doc_symbols(symbol)")
                meta_items = [
                    ("schema", SCHEMA_ID),
                    ("schema_version", DB_SCHEMA_VERSION),
                    ("source_hash", source_hash),
                    ("doc_count", str(len(docs))),
                    ("shelf_count", str(len(shelves))),
                    ("shard_count", str(shard_count)),
                    ("symbol_count", str(len(sym_rows))),
                    ("counts_by_kind", json.dumps(counts_by_kind, sort_keys=True)),
                    ("shelves", json.dumps(shelves)),
                    ("built_at", dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")),
                ]
                conn.executemany("INSERT INTO meta(key, value) VALUES (?, ?)", meta_items)
        finally:
            conn.close()

        os.replace(tmp_path, db_path)
    except Exception:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    return {
        "schema": SCHEMA_ID,
        "db_path": str(db_path),
        "rebuilt": True,
        "source_hash": source_hash,
        "doc_count": len(docs),
        "shelf_count": len(shelves),
        "shard_count": shard_count,
        "symbol_count": len(sym_rows),
        "counts_by_kind": counts_by_kind,
        "elapsed_ms": elapsed_ms,
    }


def _build_fts_match_expr(tokens: list[str]) -> str:
    if not tokens:
        return ""
    quoted = ['"' + t.replace('"', '""') + '"' for t in tokens]
    return " OR ".join(quoted)


def _extract_query_terms(query: str) -> tuple[str, list[str], list[str]]:
    raw = query.strip()
    norm_full = _norm_sym(raw)
    sym_candidates: list[str] = []
    if norm_full:
        sym_candidates.append(norm_full)
    for m in SYM_TOKEN_RE.findall(raw):
        nm = _norm_sym(m)
        if nm and nm not in sym_candidates:
            sym_candidates.append(nm)
        # Also include slash/dot tail for repo/shard queries
        if "/" in nm:
            _, _, tail = nm.partition("/")
            if tail and tail not in sym_candidates:
                sym_candidates.append(tail)
    lex_tokens: list[str] = []
    for tok in LEX_TOKEN_RE.findall(raw.lower()):
        if tok not in lex_tokens:
            lex_tokens.append(tok)
    return norm_full, sym_candidates, lex_tokens


def query_index(
    db_path: Path,
    query: str,
    *,
    limit: int = 10,
    permissive_only: bool = True,
    spdx: str | None = None,
    os_domain: str | None = None,
    shelf: str | None = None,
    kind: str | None = None,
) -> dict[str, Any]:
    """Query the SQLite FTS5 + Symbols hybrid index deterministically."""
    if not isinstance(query, str) or not query.strip():
        raise InvalidInputError("query must be a non-empty string")
    if limit < 1:
        raise InvalidInputError("limit must be >= 1")

    t0 = time.perf_counter()
    norm_full, sym_candidates, lex_tokens = _extract_query_terms(query)
    if not sym_candidates and not lex_tokens:
        raise InvalidInputError("query contains no searchable tokens")

    where_clauses: list[str] = []
    filter_params: list[Any] = []
    if permissive_only:
        where_clauses.append("d.permissive = 1")
    if spdx:
        where_clauses.append("d.spdx = ?")
        filter_params.append(spdx.strip())
    if os_domain:
        where_clauses.append("d.os_domain = ?")
        filter_params.append(os_domain.strip())
    if shelf:
        where_clauses.append("d.shelf = ?")
        filter_params.append(shelf.strip())
    if kind:
        where_clauses.append("d.kind = ?")
        filter_params.append(kind.strip())
    filter_sql = (" AND " + " AND ".join(where_clauses)) if where_clauses else ""

    bm25_scores: dict[int, float] = {}
    sym_boosts: dict[int, float] = defaultdict(float)
    matched_on: dict[int, set[str]] = defaultdict(set)

    db_file = Path(db_path)
    conn = _open_readonly(db_file)
    try:
        meta = verify_index(db_file, deep=False, conn=conn)
        # 1. BM25 full-text recall across id, title, symbols, body, shelf, os_domain
        fts_expr = _build_fts_match_expr(lex_tokens)
        if fts_expr:
            # Fetch generous candidate pool so hybrid re-ranking is exact
            candidate_cap = max(limit * 10, 100)
            sql = (
                "SELECT f.rowid AS rowid, bm25(docs_fts, 5.0, 4.0, 3.0, 1.0, 1.5, 1.5) AS raw_bm25 "
                "FROM docs_fts AS f "
                "JOIN docs AS d ON d.rowid = f.rowid "
                f"WHERE docs_fts MATCH ?{filter_sql} "
                "ORDER BY raw_bm25 ASC, d.shelf ASC, d.id ASC "
                "LIMIT ?"
            )
            try:
                rows = conn.execute(sql, [fts_expr, *filter_params, candidate_cap]).fetchall()
            except sqlite3.Error as exc:
                raise CorruptIndexError(f"FTS5 query failed on {db_path}: {exc}") from exc
            for row in rows:
                rid = int(row["rowid"])
                # SQLite bm25() returns negative scores (more negative = better)
                pos = max(0.0, -float(row["raw_bm25"]))
                bm25_scores[rid] = pos
                matched_on[rid].add("bm25")

        # 2. Exact symbol / identifier / repo / slug / domain boost via doc_symbols
        if sym_candidates:
            placeholders = ",".join("?" for _ in sym_candidates)
            sql_sym = (
                "SELECT s.doc_rowid AS rowid, s.symbol AS symbol, s.kind AS sym_kind, s.weight AS weight, "
                "d.id AS doc_id, d.repo AS doc_repo "
                "FROM doc_symbols AS s "
                "JOIN docs AS d ON d.rowid = s.doc_rowid "
                f"WHERE s.symbol IN ({placeholders}){filter_sql}"
            )
            sym_rows = conn.execute(sql_sym, [*sym_candidates, *filter_params]).fetchall()
            for row in sym_rows:
                rid = int(row["rowid"])
                sym = str(row["symbol"])
                skind = str(row["sym_kind"])
                weight = float(row["weight"])
                doc_id_low = str(row["doc_id"]).lower()
                doc_repo_low = str(row["doc_repo"]).lower() if row["doc_repo"] else ""

                if sym == norm_full and (sym == doc_id_low or (doc_repo_low and sym == doc_repo_low)):
                    sym_boosts[rid] += 25.0
                    matched_on[rid].add("exact_id" if sym == doc_id_low else "exact_repo")
                elif sym == norm_full and skind in {"id", "repo", "slug", "symbol"}:
                    sym_boosts[rid] += 10.0 * weight
                    matched_on[rid].add(f"exact_{skind}")
                elif skind in {"id", "repo"}:
                    sym_boosts[rid] += 6.0 * weight
                    matched_on[rid].add(f"symbol_{skind}")
                elif skind in {"slug", "symbol"}:
                    sym_boosts[rid] += 4.5 * weight
                    matched_on[rid].add("symbol")
                elif skind == "domain":
                    sym_boosts[rid] += 3.5 * weight
                    matched_on[rid].add("domain")
                else:
                    sym_boosts[rid] += 3.0 * weight
                    matched_on[rid].add("tag")

        candidate_ids = sorted(set(bm25_scores) | set(sym_boosts))
        if not candidate_ids:
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            return {
                "schema": SCHEMA_ID,
                "query": query,
                "source_hash": meta["source_hash"],
                "filters": {
                    "permissive_only": permissive_only,
                    "spdx": spdx,
                    "os_domain": os_domain,
                    "shelf": shelf,
                    "kind": kind,
                },
                "total_candidates": 0,
                "elapsed_ms": elapsed_ms,
                "results": [],
            }

        # Hydrate all candidate docs in a single query
        placeholders = ",".join("?" for _ in candidate_ids)
        doc_rows = conn.execute(
            f"SELECT rowid, doc_key, shelf, kind, id, title, spdx, permissive, os_domain, repo, sha, source_path, snippet "
            f"FROM docs WHERE rowid IN ({placeholders})",
            candidate_ids,
        ).fetchall()

        ranked: list[dict[str, Any]] = []
        for row in doc_rows:
            rid = int(row["rowid"])
            bm25_val = bm25_scores.get(rid, 0.0)
            sym_val = sym_boosts.get(rid, 0.0)
            # Small bonus when title contains the exact normalized phrase
            title_low = str(row["title"]).lower()
            if norm_full and len(norm_full) >= 2 and norm_full in title_low:
                sym_val += 3.0
                matched_on[rid].add("title_exact")
            # Bonus when both BM25 and symbol match agree (hybrid fusion bonus)
            if bm25_val > 0.0 and sym_val > 0.0:
                hybrid_bonus = 2.0
            else:
                hybrid_bonus = 0.0
            total_score = round(bm25_val + sym_val + hybrid_bonus, 6)
            ranked.append({
                "shelf": str(row["shelf"]),
                "id": str(row["id"]),
                "kind": str(row["kind"]),
                "title": str(row["title"]),
                "spdx": str(row["spdx"]),
                "permissive": bool(row["permissive"]),
                "os_domain": str(row["os_domain"]),
                "repo": row["repo"],
                "sha": row["sha"],
                "source_path": str(row["source_path"]),
                "score": total_score,
                "bm25_score": round(bm25_val, 6),
                "symbol_boost": round(sym_val, 6),
                "matched_on": sorted(matched_on[rid]),
                "_doc_key": str(row["doc_key"]),
            })

        ranked.sort(key=lambda r: (-r["score"], r["shelf"], r["id"], r["_doc_key"]))
        results = []
        for r in ranked[:limit]:
            r.pop("_doc_key", None)
            results.append(r)

        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return {
            "schema": SCHEMA_ID,
            "query": query,
            "source_hash": meta["source_hash"],
            "filters": {
                "permissive_only": permissive_only,
                "spdx": spdx,
                "os_domain": os_domain,
                "shelf": shelf,
                "kind": kind,
            },
            "total_candidates": len(ranked),
            "elapsed_ms": elapsed_ms,
            "results": results,
        }
    finally:
        conn.close()


def index_stats(db_path: Path, *, deep: bool = True) -> dict[str, Any]:
    """Return verified statistics for a built SQLite FTS5 hybrid index."""
    t0 = time.perf_counter()
    db_path = Path(db_path)
    conn = _open_readonly(db_path)
    try:
        meta = verify_index(db_path, deep=deep, conn=conn)
        by_shelf = {
            str(row["shelf"]): int(row["cnt"])
            for row in conn.execute("SELECT shelf, COUNT(*) AS cnt FROM docs GROUP BY shelf ORDER BY shelf").fetchall()
        }
        by_kind = {
            str(row["kind"]): int(row["cnt"])
            for row in conn.execute("SELECT kind, COUNT(*) AS cnt FROM docs GROUP BY kind ORDER BY kind").fetchall()
        }
        by_os = {
            str(row["os_domain"]): int(row["cnt"])
            for row in conn.execute("SELECT os_domain, COUNT(*) AS cnt FROM docs GROUP BY os_domain ORDER BY os_domain").fetchall()
        }
        permissive_docs = int(conn.execute("SELECT COUNT(*) FROM docs WHERE permissive = 1").fetchone()[0])
        non_permissive_docs = int(conn.execute("SELECT COUNT(*) FROM docs WHERE permissive = 0").fetchone()[0])
        pinned_repos = int(conn.execute("SELECT COUNT(*) FROM docs WHERE repo IS NOT NULL").fetchone()[0])
    finally:
        conn.close()

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    return {
        "schema": SCHEMA_ID,
        "schema_version": meta["schema_version"],
        "db_path": str(db_path),
        "db_size_bytes": db_path.stat().st_size,
        "source_hash": meta["source_hash"],
        "built_at": meta.get("built_at"),
        "doc_count": int(meta["doc_count"]),
        "shelf_count": len(by_shelf),
        "shard_count": int(meta.get("shard_count", "0")),
        "symbol_count": int(meta.get("symbol_count", "0")),
        "permissive_docs": permissive_docs,
        "non_permissive_docs": non_permissive_docs,
        "pinned_repo_docs": pinned_repos,
        "by_shelf": by_shelf,
        "by_kind": by_kind,
        "by_os_domain": by_os,
        "elapsed_ms": elapsed_ms,
    }


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python3 -m engines.library.hybrid_index",
        description="Zero-Token Federated Hybrid Index (SQLite FTS5 + Symbols) for Great Library.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_build = sub.add_parser("build", help="Build or incrementally verify the SQLite FTS5 + Symbols index.")
    p_build.add_argument("--root", type=Path, default=ROOT, help="Repository root (default: auto-detected)")
    p_build.add_argument("--db", type=Path, default=DEFAULT_DB_PATH, help="Output SQLite DB path")
    p_build.add_argument("--force", action="store_true", help="Rebuild even if source_hash is unchanged or DB exists")
    p_build.add_argument("--json", action="store_true", help="Emit deterministic JSON output")

    p_query = sub.add_parser("query", help="Run a hybrid BM25 + exact symbol query.")
    p_query.add_argument("query", help="Search query or symbol/identifier/slug")
    p_query.add_argument("--root", type=Path, default=ROOT, help="Repository root (used with --auto-build)")
    p_query.add_argument("--db", type=Path, default=DEFAULT_DB_PATH, help="SQLite DB path")
    p_query.add_argument("--auto-build", action="store_true", help="Build index if DB does not yet exist")
    p_query.add_argument("--limit", type=int, default=10, help="Max ranked results (default: 10)")
    p_query.add_argument("--os", dest="os_domain", default=None, help="Filter by 13-OS enterprise domain")
    p_query.add_argument("--shelf", default=None, help="Filter by catalog shelf")
    p_query.add_argument("--spdx", default=None, help="Filter by exact SPDX licence identifier")
    p_query.add_argument("--kind", default=None, help="Filter by document kind (shard, oss-repo, entry, ...)")
    p_query.add_argument(
        "--include-non-permissive",
        action="store_true",
        default=False,
        help="Include pointer/non-permissive docs (default: strict permissive allowlist only)",
    )
    p_query.add_argument("--json", action="store_true", help="Emit deterministic JSON output")

    p_stats = sub.add_parser("stats", help="Inspect verified index statistics.")
    p_stats.add_argument("--db", type=Path, default=DEFAULT_DB_PATH, help="SQLite DB path")
    p_stats.add_argument("--json", action="store_true", help="Emit deterministic JSON output")

    return parser.parse_args(argv)


def _format_human(command: str, payload: dict[str, Any]) -> str:
    if command == "build":
        verb = "rebuilt" if payload["rebuilt"] else "up-to-date"
        return (
            f"hybrid_index ({verb}): {payload['doc_count']} docs across {payload['shelf_count']} shelves "
            f"({payload['shard_count']} shards, {payload['symbol_count']} symbols) in {payload['elapsed_ms']}ms\n"
            f"db: {payload['db_path']} hash: {payload['source_hash'][:16]}\n"
        )
    if command == "stats":
        return (
            f"hybrid_index stats ({payload['schema']} v{payload['schema_version']}): "
            f"{payload['doc_count']} docs, {payload['shelf_count']} shelves, "
            f"{payload['shard_count']} shards, {payload['symbol_count']} symbols "
            f"({payload['db_size_bytes']} bytes)\n"
        )
    lines = [
        f"query={payload['query']!r} hits={len(payload['results'])}/{payload['total_candidates']} "
        f"({payload['elapsed_ms']}ms)"
    ]
    for i, r in enumerate(payload["results"], 1):
        repo_part = f" repo={r['repo']}" if r["repo"] else ""
        lines.append(
            f"  {i:2d}. [{r['score']:.2f}] ({r['shelf']} | {r['spdx']} | {r['os_domain']}) "
            f"{r['id']} — {r['title']}{repo_part} [{','.join(r['matched_on'])}]"
        )
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    try:
        args = _parse_args(sys.argv[1:] if argv is None else argv)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 2

    try:
        if args.command == "build":
            payload = build_index(args.root, args.db, force=args.force)
        elif args.command == "query":
            if args.auto_build and not Path(args.db).exists():
                build_index(args.root, args.db, force=False)
            payload = query_index(
                args.db,
                args.query,
                limit=args.limit,
                permissive_only=not args.include_non_permissive,
                spdx=args.spdx,
                os_domain=args.os_domain,
                shelf=args.shelf,
                kind=args.kind,
            )
        elif args.command == "stats":
            payload = index_stats(args.db)
        else:
            raise InvalidInputError(f"unknown command: {args.command}")
    except InvalidInputError as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 2
    except CorruptIndexError as exc:
        sys.stderr.write(f"FAIL corrupt/invalid index: {exc}\n")
        return 1

    if args.json:
        sys.stdout.write(json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=True) + "\n")
    else:
        sys.stdout.write(_format_human(args.command, payload))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
