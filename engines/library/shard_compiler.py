#!/usr/bin/env python3
"""Zero-Token 188-Shard Compiler for siso-os/great-library.

Reads all active shards from catalogs/frontier-patterns/shards/*.shard.json and
catalogs/architecture-patterns/shards/*.shard.json offline at $0 (<200ms),
enforces schemas/licence-allowlist.json strictly, classifies every unwired shard
by ADR-0031 domain, 13-OS Enterprise taxonomy, compilation artifact type, and
deterministic priority score, and emits deterministic JSON or Markdown execution
batches for spare-token agents.
"""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import re
import sys
import time
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
SHARD_SHELVES = ("frontier-patterns", "architecture-patterns")
ADR0031_DOMAINS = ("bedrock", "agency-os", "agent-os")
ARTIFACT_TYPES = (
    "static-check",
    "live-drill",
    "runtime-primitive",
    "machine-guard",
    "agent-hook",
)
ENTERPRISE_OS_TAXONOMY = (
    "security-os",
    "observability-sre-os",
    "compliance-privacy-sovereignty-os",
    "identity-auth-secrets-os",
    "data-storage-resilience-os",
    "testing-verification-chaos-os",
    "machine-compute-infra-os",
    "supply-chain-release-os",
    "finops-billing-money-os",
    "comms-inbox-client-os",
    "knowledge-research-compiler-os",
    "business-trade-product-os",
    "agent-eval-factory-os",
)

# Known non-permissive or reference-only upstream repos so even unannotated URLs
# are dropped cleanly under --permissive-only.
KNOWN_NON_PERMISSIVE_REPOS = frozenset({
    "airensoft/ovenmediaengine",
    "anantys-oss/koan",
    "beancount/beancount",
    "cloudquery/cloudquery",
    "dequelabs/axe-core",
    "dubinc/dub.link",
    "getlago/lago",
    "gitroomhq/postiz-app",
    "goauthentik/authentik",
    "grafana/k6",
    "hashicorp/vault",
    "hledgerorg/hledger",
    "hmgle/graftcp",
    "keksiqc/shako",
    "linkstackorg/linkstack",
    "logto-io/logto",
    "miantiao-me/sink",
    "mutonby/openshorts",
    "notai-tech/nudenet",
    "openbao/openbao",
    "ovenmedialabs/ovenmediaengine",
    "privacyidea/privacyidea",
    "remotion-dev/remotion",
    "sagernet/sing-box",
    "getsops/sops",
    "teableio/teable",
    "turbot/steampipe",
    "zitadel/zitadel",
})

EXPLICIT_LICENCE_RE = re.compile(r"\blicen[cs]e\s*=\s*([^\s|,;]+(?:\s*\+\s*[^\s|,;]+)?)", re.I)
EXPLICIT_TRAP_RE = re.compile(
    r"\b(?:read-only\s+trap|take-code-separate|do\s+not\s+copy|source-available|"
    r"proprietary|agpl/ee|copyleft|noassertion|odc-by|licence-ouverte)\b",
    re.I,
)
DENIED_SPDX_TOKEN_RE = re.compile(
    r"(?<![a-z0-9-])(agpl(?:-\d+(?:\.\d+)?)?|gpl(?:-\d+(?:\.\d+)?)?|lgpl(?:-\d+(?:\.\d+)?)?|"
    r"sspl(?:-\d+(?:\.\d+)?)?|busl(?:-\d+(?:\.\d+)?)?|mpl(?:-\d+(?:\.\d+)?)?|"
    r"fsl(?:-\d+(?:\.\d+)?)?|cc-by(?:-\d+(?:\.\d+)?)?|cc-by-sa(?:-\d+(?:\.\d+)?)?)(?![a-z0-9-])",
    re.I,
)
REPLACING_CONTEXT_RE = re.compile(
    r"\b(?:replac(?:e|es|ing)|alternative\s+to|instead\s+of|eliminat(?:e|es|ing)|avoid(?:s|ing)?)\s+"
    r"(?:an?\s+)?(?:agpl|gpl|lgpl|sspl|busl|mpl|copyleft)",
    re.I,
)
GITHUB_SLUG_RE = re.compile(r"github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)", re.I)
CONCRETE_FALSIFIER_RE = re.compile(
    r"(?:\b0\b|\b100%|\b\d+\s*(?:ms|s|%|x|kb|mb|gb|days?|hours?)\b|[<>]=?|\bzero\b|\bany\b|\bnever\b|\breject|\bfails?\b)",
    re.I,
)


def load_allowlist(root: Path) -> tuple[frozenset[str], frozenset[str]]:
    """Read strict permissive SPDX allowlist and reference-only list from schemas/licence-allowlist.json."""
    data = json.loads((root / "schemas" / "licence-allowlist.json").read_bytes())
    allowed = frozenset(data["allowed"])
    ref_only = frozenset(data.get("reference_only_spdx", []))
    return allowed, ref_only


def _extract_github_slug(ref: str) -> str | None:
    match = GITHUB_SLUG_RE.search(ref)
    if not match:
        return None
    slug = match.group(1).rstrip("/").lower()
    if slug.endswith(".git"):
        slug = slug[:-4]
    return slug


def check_source_permissive(
    source: dict[str, Any],
    allowed: frozenset[str],
    ref_only: frozenset[str],
) -> tuple[bool, str | None]:
    """Return (is_permissive, drop_reason). Strictly enforces schemas/licence-allowlist.json."""
    ref = str(source.get("ref", ""))
    note = str(source.get("note", ""))

    # 1. Explicit JSON licence/license/spdx field on source object
    for key in ("licence", "license", "spdx", "spdx_license", "spdxLicense"):
        val = source.get(key)
        if val is not None:
            spdx = str(val).strip()
            if spdx in ref_only:
                return False, f"reference-only licence {spdx}"
            if spdx not in allowed:
                return False, f"disallowed licence {spdx}"
            return True, None

    # 2. Known non-permissive GitHub repository watchlist
    slug = _extract_github_slug(ref)
    if slug and slug in KNOWN_NON_PERMISSIVE_REPOS:
        return False, f"known non-permissive repo {slug}"

    # 3. Explicit license=<SPDX> annotation in source note
    explicit = EXPLICIT_LICENCE_RE.search(note)
    if explicit:
        raw_lic = explicit.group(1).strip().rstrip(".,;)")
        if raw_lic in ref_only:
            return False, f"reference-only licence {raw_lic}"
        if raw_lic not in allowed:
            return False, f"disallowed licence {raw_lic}"
        return True, None

    # 4. Explicit trap / copyleft / source-available markers in note
    if EXPLICIT_TRAP_RE.search(note):
        return False, "non-permissive or trap annotation in note"

    # 5. Standalone/parenthetical copyleft or weak-copyleft token in note,
    #    ignoring positive replacement phrases like "BSD-2 replacing AGPL".
    cleaned_note = REPLACING_CONTEXT_RE.sub("", note)
    denied = DENIED_SPDX_TOKEN_RE.search(cleaned_note)
    if denied:
        token = denied.group(1).upper()
        return False, f"non-permissive licence mention ({token})"

    return True, None


def classify_adr0031_domain(shard: dict[str, Any]) -> str:
    """Map every shard deterministically to its ADR-0031 execution domain."""
    pillar = shard["pillar"]
    if pillar in ADR0031_DOMAINS:
        return pillar

    # Route great-library shards to their downstream execution domain
    consumers = {c.lower() for c in shard.get("target_consumers", [])}
    sub = shard.get("sub_pillar", "").lower()
    text = f"{shard['id']} {sub} {shard['title']} {shard['why_10x']}".lower()

    if any(k in sub for k in ("ui-bank", "media/", "software-replacements")):
        return "agency-os"
    if any(k in sub for k in ("shard-collector", "evals/", "retrieval/")):
        return "agent-os"
    if any(k in sub for k in ("catalogs/licensing", "supplychain/", "zero-disk/", "governance/", "epistemics/", "foundry/", "graph/")):
        return "bedrock"

    if "bedrock" in consumers or "siso-ecosystem" in consumers:
        return "bedrock"
    if "agent-os" in consumers:
        return "agent-os"
    if "agency-os" in consumers:
        return "agency-os"

    if any(k in text for k in ("agent", "eval", "prompt", "skill", "harness", "retrieval")):
        return "agent-os"
    if any(k in text for k in ("ui", "client", "invoice", "ledger", "agency", "vertical")):
        return "agency-os"
    return "bedrock"


def classify_enterprise_os(shard: dict[str, Any]) -> str:
    """Map every shard deterministically into the canonical 13-OS taxonomy (catalogs/os-coverage-map/os-map.json)."""
    sub = shard.get("sub_pillar", "").lower()
    sid = shard.get("id", "").lower()
    pillar = shard.get("pillar", "").lower()
    header = f"{sid} {sub} {shard['title']}".lower()
    text = f"{header} {shard['why_10x']}".lower()

    # 1. Identity, Auth & Secrets OS
    if (
        sub in {"formal/authz-prover", "security/auth-matrix", "governance/multi-tenant-rooms", "security/capability-sandbox", "security/secret-brokering", "ai/action-runtime"}
        or any(k in header for k in ("authz", "oauth", "oidc", "webauthn", "zanzibar", "openfga", "spicedb", "cedar", "rooms-and-roles", "tenant-isolated", "host-session", "spiffe", "rebac", "principal-route-matrix", "secret-broker"))
    ):
        return "identity-auth-secrets-os"

    # 2. FinOps, Billing & Money OS
    if (
        sub.startswith(("finance/", "economics/", "governor/"))
        or "money-harness" in sub
        or any(k in header for k in ("bitemporal-ledger", "double-entry", "tigerbeetle", "cost-per-accepted-change", "idiot-index", "quota-reset", "finops", "billing", "money"))
    ):
        return "finops-billing-money-os"

    # 3. Compliance, Privacy & Sovereignty OS
    if (
        sub.startswith(("compliance/", "policy/"))
        or sub in {"governance/people-data-minimization", "governance/evidence-and-doc-gc", "catalogs/licensing", "trust-contract/evidence"}
        or any(k in header for k in ("lawful-basis", "minimization", "gdpr", "soc2", "compliance", "license-trap", "licence-trap", "disclosure", "subscription-tos"))
    ):
        return "compliance-privacy-sovereignty-os"

    # 4. Supply-Chain & Release OS
    if (
        sub.startswith(("supplychain/", "release/", "deploy/", "packs/"))
        or any(k in header for k in ("slsa", "graft-drift", "crater-consumer", "fleet-rollout", "sdk-conformance"))
    ):
        return "supply-chain-release-os"

    # 5. Security OS
    if (
        sub == "security"
        or sub.startswith(("security/", "scan/", "spawn/", "trust-contract/"))
        or ".security." in sid
        or any(k in header for k in ("prompt-injection", "privdrop", "quarantine", "taint-graph", "sandbox"))
    ):
        return "security-os"

    # 6. Data, Storage & Resilience/DR OS
    if (
        sub.startswith(("database/", "storage/", "disk/", "zero-disk/", "columnar/", "graph/", "incremental/", "sync/", "bi/", "memory/"))
        or sub == "machine-kernel/disk-safety"
        or any(k in header for k in ("parquet", "duckdb", "postgres", "bitemporal", "crdt", "outbox", "dbsp", "offline-pos", "cow-safe", "zero-footer", "petabyte-lake"))
    ):
        return "data-storage-resilience-os"

    # 7. Observability & SRE OS
    if (
        sub.startswith(("observability/", "telemetry/", "postmortems/", "testloop/rr-replay"))
        or any(k in header for k in ("postmortem", "quality-wall", "metering", "pace-tick", "observability", "telemetry", "rr-replay", "28-production-laws"))
    ):
        return "observability-sre-os"

    # 8. Testing, Verification & Chaos OS
    if (
        sub == "ci"
        or sub.startswith(("ci/", "verification/", "formal/", "dst/", "bench/", "conformance/", "immune-system/", "migration/"))
        or any(k in sid for k in (".ci.", ".verification.", ".formal.", ".dst.", ".bench.", ".immune."))
    ):
        return "testing-verification-chaos-os"

    # 9. Comms, Inbox & Client OS (messaging, media/streaming/WebRTC, client edge/link hubs)
    if (
        sub.startswith(("messaging", "media/", "edge/", "distribution"))
        or any(k in header for k in (".media.", "webrtc", "whip-rtmp", "clipper", "remotion", "film", "streaming-voice", "link-hub", "inbox", "comms"))
    ):
        return "comms-inbox-client-os"

    # 10. Knowledge & Research Compiler Meta-OS
    if (
        pillar == "great-library"
        or sub.startswith(("catalogs/", "epistemics", "knowledge/", "retrieval/", "docs/", "foundry", "pipeline/frontier-radar", "research"))
        or any(k in header for k in ("great-library", "archival-record", "contradiction-rot", "revisit-ledger", "findability", "frbr"))
    ):
        return "knowledge-research-compiler-os"

    # 11. Machine, Compute & Infra OS
    if (
        sub.startswith(("fleet/", "machine-kernel/", "compute", "hosting/", "ops", "proxy", "inference"))
        or sub in {"code-kernel/block-lifecycle", "code-kernel/composition", "code-kernel/modules", "code-kernel/qualification"}
        or any(k in header for k in ("worktree", "process-density", "gpu-pool", "work-stealing", "code-kernel"))
    ):
        return "machine-compute-infra-os"

    # 12. Business & Trade Product OS (Agency OS product, UI/design systems, business compilers)
    if (
        pillar == "agency-os"
        or sub == "ui"
        or sub.startswith(("ui/", "ui-bank/", "rendering", "product/", "compiler/business-spec"))
        or ".ui." in sid
        or any(k in text for k in ("business-spec", "discovery-factory", "organ-compiler"))
    ):
        return "business-trade-product-os"

    # 13. Agent & Eval Factory OS (evals, routing, context, hooks, skills, orchestration, execution, compounding, runtime, mcp-gateway)
    return "agent-eval-factory-os"


def classify_artifact_type(shard: dict[str, Any]) -> str:
    """Classify each shard into one of 5 executable compilation artifact types."""
    kind = shard.get("kind", "").lower()
    sub = shard.get("sub_pillar", "").lower()
    header = f"{shard['id']} {sub} {shard['title']}".lower()
    text = f"{header} {shard['why_10x']}".lower()

    # 1. Machine guards (host, disk, GPU, sandbox, privdrop, process density, leases, quarantine)
    if (
        sub.startswith(("disk/", "machine-kernel/", "fleet/", "spawn/", "compute"))
        or sub in {"security/privdrop", "security/script-quarantine", "security/secret-brokering", "security/capability-sandbox"}
        or any(k in header for k in ("cow-safe", "privdrop", "quarantine", "secret-broker", "gpu-pool", "process-density", "disk-safety", "sandbox", "worktree", "lease"))
    ):
        return "machine-guard"

    # 2. Live drills (benchmarks, DST, simulation, replay, mutation, shadow parity, failover/five-sink)
    if (
        kind == "benchmark"
        or sub.startswith(("dst/", "bench/", "migration/", "testloop/", "postmortems/"))
        or any(k in header for k in ("mutation", "simulation", "shadow-parity", "rr-replay", "five-sink", "drill", "chaos", "failover", "arena", "bisect"))
    ):
        return "live-drill"

    # 3. Runtime primitives (explicit data/ledger/media/workflow/sync/compiler/storage engines)
    if sub.startswith(("finance/", "database/", "sync/", "storage/", "media/", "workflow/", "columnar/", "zero-disk/", "incremental/", "graph/", "edge/", "bi/", "ai/")):
        return "runtime-primitive"

    # 4. Agent hooks (agent lifecycle, context diet/compaction, model routing, skills, hooks, evals, compounding, MCP)
    if (
        sub.startswith(("hooks/", "skills", "context", "routing/", "evals", "compounding/", "orchestration", "mcp-gateway/", "governor/", "policy/", "iteration/", "methodology/"))
        or (shard.get("pillar") == "agent-os" and any(k in header for k in ("hook", "routing", "compaction", "masking", "skill", "cantrip", "eval", "bandit", "taint", "hitl", "quota", "agent")))
    ):
        return "agent-hook"

    # 5. Static checks ($0 AST/lint/schema/formal/license/conformance/xray/audit/gate checks)
    if (
        sub.startswith(("formal/", "verification/", "ci/", "scan/", "supplychain/", "governance/", "immune-system/", "conformance/", "epistemics", "catalogs/"))
        or any(k in text for k in ("static", "lint", "ast", "prover", "verifier", "xray", "x-ray", "conformance", "gate", "audit", "allowlist", "schema", "licence", "license"))
    ):
        return "static-check"

    # 6. Remaining core engines default to runtime primitives
    return "runtime-primitive"


def compute_priority_score(shard: dict[str, Any], artifact_type: str) -> tuple[int, dict[str, int]]:
    """Deterministic 0..100 priority score from tier, bullet density, falsifier, and $0 leverage."""
    tier_map = {0: 40, 1: 30, 2: 18, 3: 8}
    tier_points = tier_map.get(int(shard.get("tier", 3)), 8)

    reasoning = shard.get("reasoning", [])
    bullet_count = len(reasoning)
    avg_len = (sum(len(b) for b in reasoning) / bullet_count) if bullet_count else 0.0
    length_bonus = 5 if avg_len >= 80 else (3 if avg_len >= 45 else (1 if bullet_count else 0))
    bullet_density_points = min(20, min(15, bullet_count * 3) + length_bonus)

    falsifier = str(shard.get("falsifier", "")).strip()
    if not falsifier:
        falsifier_points = 0
    else:
        falsifier_points = 10 + (5 if CONCRETE_FALSIFIER_RE.search(falsifier) else 0)

    artifact_leverage = {
        "static-check": 20,
        "machine-guard": 18,
        "agent-hook": 16,
        "live-drill": 14,
        "runtime-primitive": 12,
    }.get(artifact_type, 12)
    stage_bonus = {"admitted": 5, "reasoned": 3, "found": 0}.get(shard.get("stage", "found"), 0)
    zero_token_leverage_points = min(25, artifact_leverage + stage_bonus)

    total = tier_points + bullet_density_points + falsifier_points + zero_token_leverage_points
    return total, {
        "tier_points": tier_points,
        "bullet_density_points": bullet_density_points,
        "falsifier_points": falsifier_points,
        "zero_token_leverage_points": zero_token_leverage_points,
    }


def compile_shards(
    root: Path = ROOT,
    *,
    permissive_only: bool = True,
    domain: str | None = None,
    enterprise_os: str | None = None,
    artifact_type: str | None = None,
    tier_filter: str | None = None,
    batch_size: int = 10,
    limit: int | None = None,
) -> dict[str, Any]:
    """Read, filter, classify, score, and batch all unwired shards offline."""
    if batch_size < 1:
        raise ValueError("batch_size must be >= 1")

    allowed, ref_only = load_allowlist(root)

    tiers: set[int] | None = None
    if tier_filter is not None:
        if tier_filter == "<=1":
            tiers = {0, 1}
        else:
            tiers = {int(tier_filter)}

    total_shards = 0
    wired_shards = 0
    cut_shards = 0
    unwired_total = 0
    excluded_shards = 0
    excluded_references = 0
    items: list[dict[str, Any]] = []

    for shelf in SHARD_SHELVES:
        shelf_dir = root / "catalogs" / shelf
        shards_dir = shelf_dir / "shards"
        manifest_path = shelf_dir / "manifest.json"
        if not shards_dir.is_dir() or not manifest_path.is_file():
            continue
        shelf_licence = json.loads(manifest_path.read_bytes()).get("licence")

        for path in sorted(shards_dir.rglob("*.shard.json")):
            shard = json.loads(path.read_bytes())
            total_shards += 1

            stage = shard.get("stage", "")
            if stage == "cut":
                cut_shards += 1
                continue
            if stage in {"wired", "proven"} or bool(shard.get("wired_in")):
                wired_shards += 1
                continue

            unwired_total += 1

            # Strict shelf/shard licence enforcement
            shard_licence = shard.get("licence", shelf_licence)
            if permissive_only and shard_licence not in allowed:
                excluded_shards += 1
                continue

            # Filter source references strictly by schemas/licence-allowlist.json
            permissive_sources: list[dict[str, Any]] = []
            dropped_sources: list[dict[str, str]] = []
            for src in shard.get("sources", []):
                if permissive_only:
                    ok, reason = check_source_permissive(src, allowed, ref_only)
                    if not ok:
                        excluded_references += 1
                        dropped_sources.append({"ref": str(src.get("ref", "")), "reason": reason or "disallowed"})
                        continue
                permissive_sources.append(src)

            target_domain = classify_adr0031_domain(shard)
            target_os = classify_enterprise_os(shard)
            target_artifact = classify_artifact_type(shard)
            score, breakdown = compute_priority_score(shard, target_artifact)

            if domain and target_domain != domain:
                continue
            if enterprise_os and target_os != enterprise_os:
                continue
            if artifact_type and target_artifact != artifact_type:
                continue
            if tiers is not None and int(shard.get("tier", 3)) not in tiers:
                continue

            rel_path = path.relative_to(root).as_posix()
            items.append({
                "id": shard["id"],
                "title": shard["title"],
                "shelf": shelf,
                "path": rel_path,
                "licence": shard_licence,
                "source_pillar": shard["pillar"],
                "sub_pillar": shard["sub_pillar"],
                "kind": shard["kind"],
                "tier": int(shard["tier"]),
                "stage": stage,
                "adr0031_domain": target_domain,
                "enterprise_os": target_os,
                "artifact_type": target_artifact,
                "priority_score": score,
                "score_breakdown": breakdown,
                "reasoning_count": len(shard.get("reasoning", [])),
                "why_10x": shard["why_10x"],
                "success_criteria": shard["success_criteria"],
                "falsifier": shard["falsifier"],
                "target_consumers": list(shard.get("target_consumers", [])),
                "permissive_sources": permissive_sources,
                "dropped_reference_count": len(dropped_sources),
                "dropped_references": dropped_sources,
            })

    # Strictly deterministic sort
    items.sort(
        key=lambda row: (
            -row["priority_score"],
            row["tier"],
            row["adr0031_domain"],
            row["enterprise_os"],
            row["id"],
        )
    )

    if limit is not None:
        items = items[:limit]

    batches: list[dict[str, Any]] = []
    for idx in range(0, len(items), batch_size):
        chunk = items[idx : idx + batch_size]
        batch_num = (idx // batch_size) + 1
        domains_in_batch = sorted({c["adr0031_domain"] for c in chunk})
        os_in_batch = sorted({c["enterprise_os"] for c in chunk})
        batches.append({
            "batch": batch_num,
            "count": len(chunk),
            "domains": domains_in_batch,
            "enterprise_oses": os_in_batch,
            "min_priority_score": min(c["priority_score"] for c in chunk),
            "max_priority_score": max(c["priority_score"] for c in chunk),
            "shard_ids": [c["id"] for c in chunk],
        })

    by_domain = {d: 0 for d in ADR0031_DOMAINS}
    by_domain.update(Counter(r["adr0031_domain"] for r in items))

    by_os = {os_name: 0 for os_name in ENTERPRISE_OS_TAXONOMY}
    by_os.update(Counter(r["enterprise_os"] for r in items))

    by_artifact = {a: 0 for a in ARTIFACT_TYPES}
    by_artifact.update(Counter(r["artifact_type"] for r in items))

    by_tier = {str(t): 0 for t in range(4)}
    by_tier.update(Counter(str(r["tier"]) for r in items))

    by_stage = dict(sorted(Counter(r["stage"] for r in items).items()))
    by_source_pillar = dict(sorted(Counter(r["source_pillar"] for r in items).items()))

    stats = {
        "total_shards": total_shards,
        "wired_shards": wired_shards,
        "cut_shards": cut_shards,
        "unwired_shards": unwired_total,
        "compiled_shards": len(items),
        "excluded_shards": excluded_shards,
        "excluded_references": excluded_references,
        "permissive_only": permissive_only,
        "allowlist": sorted(allowed),
        "batch_size": batch_size,
        "batch_count": len(batches),
        "by_domain": by_domain,
        "by_enterprise_os": by_os,
        "by_artifact_type": by_artifact,
        "by_tier": by_tier,
        "by_stage": by_stage,
        "by_source_pillar": by_source_pillar,
    }

    return {
        "schema": "great-library.shard-compiler/1",
        "stats": stats,
        "batches": batches,
        "items": items,
    }


def render_markdown(compiled: dict[str, Any], *, stats_only: bool = False) -> str:
    """Render deterministic Markdown summary or agent execution batches."""
    stats = compiled["stats"]
    lines = [
        "# Zero-Token Great Library Shard Build Queue",
        "",
        f"- **Total shards scanned**: {stats['total_shards']} "
        f"({stats['wired_shards']} wired, {stats['unwired_shards']} unwired, {stats['cut_shards']} cut)",
        f"- **Compiled queue size**: {stats['compiled_shards']} shards across {stats['batch_count']} batches "
        f"(batch size {stats['batch_size']})",
        f"- **Licence fence (`--permissive-only={stats['permissive_only']}`)**: "
        f"{stats['excluded_shards']} shards excluded, {stats['excluded_references']} non-permissive references dropped",
        "",
        "## Breakdown by ADR-0031 Domain",
        "",
        "| Domain | Shards |",
        "|---|---:|",
    ]
    for dom, count in stats["by_domain"].items():
        lines.append(f"| `{dom}` | {count} |")

    lines.extend([
        "",
        "## Breakdown by Compilation Artifact Type",
        "",
        "| Artifact Type | Shards |",
        "|---|---:|",
    ])
    for art, count in stats["by_artifact_type"].items():
        lines.append(f"| `{art}` | {count} |")

    lines.extend([
        "",
        "## Breakdown by 13-OS Enterprise Taxonomy",
        "",
        "| Enterprise OS | Shards |",
        "|---|---:|",
    ])
    for os_name, count in stats["by_enterprise_os"].items():
        lines.append(f"| `{os_name}` | {count} |")

    if stats_only:
        return "\n".join(lines) + "\n"

    by_id = {item["id"]: item for item in compiled["items"]}
    for batch in compiled["batches"]:
        lines.extend([
            "",
            f"## Batch {batch['batch']} ({batch['count']} shards · score {batch['min_priority_score']}–{batch['max_priority_score']})",
            "",
            f"Domains: {', '.join(f'`{d}`' for d in batch['domains'])} · "
            f"OSes: {', '.join(f'`{o}`' for o in batch['enterprise_oses'])}",
            "",
            "| Score | Tier | Domain | Enterprise OS | Artifact | Shard ID | Deliverable & Falsifier |",
            "|---:|---:|---|---|---|---|---|",
        ])
        for sid in batch["shard_ids"]:
            item = by_id[sid]
            why = " ".join(item["why_10x"].split()).replace("|", r"\|")
            falsifier = " ".join(item["falsifier"].split()).replace("|", r"\|")
            title = " ".join(item["title"].split()).replace("|", r"\|")
            ref_info = f"{len(item['permissive_sources'])} refs"
            if item["dropped_reference_count"]:
                ref_info += f" ({item['dropped_reference_count']} non-permissive dropped)"
            cell = f"**{title}** ({ref_info})<br>Why: {why}<br>Falsifier: {falsifier}"
            lines.append(
                f"| {item['priority_score']} | T{item['tier']} | `{item['adr0031_domain']}` | "
                f"`{item['enterprise_os']}` | `{item['artifact_type']}` | `{item['id']}` | {cell} |"
            )

    return "\n".join(lines) + "\n"


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Compile unwired Great Library shards into deterministic zero-token execution batches."
    )
    parser.add_argument("--root", type=Path, default=ROOT, help="Repository root (default: auto-detected)")
    parser.add_argument("--domain", choices=ADR0031_DOMAINS, help="Filter by target ADR-0031 domain")
    parser.add_argument("--os", dest="enterprise_os", choices=ENTERPRISE_OS_TAXONOMY, help="Filter by 13-OS taxonomy")
    parser.add_argument("--artifact", choices=ARTIFACT_TYPES, help="Filter by compilation artifact type")
    parser.add_argument("--tier", choices=("0", "1", "2", "3", "<=1"), help="Filter by shard tier")
    parser.add_argument("--batch-size", type=int, default=10, help="Shards per execution batch (default: 10)")
    parser.add_argument("--limit", type=int, default=None, help="Cap number of compiled shards returned")
    parser.add_argument(
        "--permissive-only",
        action="store_true",
        default=True,
        help="Enforce schemas/licence-allowlist.json strictly (enabled by default)",
    )
    parser.add_argument(
        "--include-all-refs",
        action="store_true",
        default=False,
        help="Disable permissive-only filtering (for auditing dropped refs only)",
    )
    parser.add_argument("--stats", action="store_true", help="Output summary statistics only")
    parser.add_argument("--json", action="store_true", help="Emit deterministic JSON output")
    parser.add_argument("--markdown", action="store_true", help="Emit deterministic Markdown execution batches")
    parser.add_argument("--timing", action="store_true", help="Print offline execution latency to stderr")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    t0 = time.perf_counter()
    args = parse_args(sys.argv[1:] if argv is None else argv)
    permissive_only = not args.include_all_refs

    compiled = compile_shards(
        args.root,
        permissive_only=permissive_only,
        domain=args.domain,
        enterprise_os=args.enterprise_os,
        artifact_type=args.artifact,
        tier_filter=args.tier,
        batch_size=args.batch_size,
        limit=args.limit,
    )

    if args.json:
        payload = {"schema": compiled["schema"], "stats": compiled["stats"]} if args.stats else compiled
        sys.stdout.write(json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=True) + "\n")
    else:
        sys.stdout.write(render_markdown(compiled, stats_only=args.stats))

    if args.timing:
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        sys.stderr.write(f"shard_compiler: compiled {compiled['stats']['compiled_shards']} shards in {elapsed_ms:.1f}ms\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
