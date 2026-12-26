"""Emit and verify site-facts.json directly from repo catalogs and the sealed benchmark receipt.

    python3 engines/library/emit_site_facts.py
    python3 engines/library/emit_site_facts.py --check

Standard library only, offline, deterministic, <2s.
"""
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
import library  # noqa: E402

RECEIPT_REL = "docs/receipts/library-bench.json"
OUT_REL = "site-facts.json"


def _load_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def compute_facts(root=ROOT):
    """Compute schema 'siso.site-facts/1' purely from files on disk (zero hardcoded counts)."""
    layers = _load_json(root / "layers.json")
    allowlist = _load_json(root / "schemas/licence-allowlist.json")
    sources = _load_json(root / "SOURCES.json")
    receipt_path = root / RECEIPT_REL
    if not receipt_path.exists():
        raise FileNotFoundError(
            f"missing {RECEIPT_REL}: run python3 engines/library/library.py bench --write-receipt {RECEIPT_REL}"
        )
    receipt = _load_json(receipt_path)

    manifests = {
        p.parent.name: _load_json(p)
        for p in sorted((root / "catalogs").glob("*/manifest.json"))
    }

    # God Questions: directly count Tier 0, Tier 1 JSONL records, and Tier 2 pointers
    crown_questions = _load_json(root / "catalogs/god-questions/tier-0-crown-12.json")["questions"]
    tier1_files = sorted((root / "catalogs/god-questions/tier-1").glob("*.jsonl"))
    tier1_count = sum(
        sum(1 for line in p.read_text(encoding="utf-8").splitlines() if line.strip())
        for p in tier1_files
    )
    tier2_data = _load_json(root / "catalogs/god-questions/tier-2-pointers.json")

    # UI Hub: directly count curated looks held in this repo
    looks = _load_json(root / "catalogs/ui-hub/looks.json")["looks"]

    # Books: manifest schemas + published index count from manifest
    book_schemas = sorted((root / "catalogs/books/manifests/schemas").glob("*.json"))

    # Declassified Records: directly count collections and verified archive sources
    declassified_collections = _load_json(root / "catalogs/declassified/collections.json")["collections"]
    declassified_sources = _load_json(root / "catalogs/declassified/source-index.json")["sources"]
    declassified_official = sum(1 for s in declassified_sources if s.get("official") is True)

    # People Graph: directly count v3 DDL and synthetic sample SQL files; 0 real people held here
    pg_v3_ddl = sorted((root / "catalogs/people-graph/schema/v3/ddl").glob("*.sql"))
    pg_v3_samples = sorted((root / "catalogs/people-graph/schema/v3/sample").glob("*.sql"))

    license_first_line = (root / "LICENSE").read_text(encoding="utf-8").splitlines()[0].strip()
    repo_licence = "MIT" if license_first_line.startswith("MIT License") else license_first_line

    return {
        "schema": "siso.site-facts/1",
        "repository": "siso-os/great-library",
        "domain": "great-library",
        "ships_to_clients": layers["ships_to_clients"],
        "licence": repo_licence,
        "generated_from": "engines/library/emit_site_facts.py",
        "verified_at": receipt["measured_at"],
        "sources_pinned_on": sources["pinned_on"],
        "sources_count": len(sources["sources"]),
        "shelves_total": len(manifests),
        "urls": {
            "site": "https://library.sisolabs.space",
            "ui": "https://ui.sisolabs.space",
            "labs": "https://www.sisolabs.space",
            "repository": "https://github.com/siso-os/great-library",
        },
        "licence_fence": {
            "allowed_spdx": allowlist["allowed"],
            "reference_only_spdx": allowlist.get("reference_only_spdx", []),
            "client_promotion_strict_permissive_only": "MPL-2.0" not in allowlist["allowed"],
        },
        "catalogs": {
            "god_questions": {
                "state": manifests["god-questions"]["state"],
                "licence": manifests["god-questions"]["licence"],
                "crown_tier_0": len(crown_questions),
                "tier_1_bundles": len(tier1_files),
                "tier_1_questions": tier1_count,
                "total_held_here": len(crown_questions) + tier1_count,
                "tier_2_experiment_pointers": len(tier2_data["experiments"]),
            },
            "ui_hub": {
                "state": manifests["ui-hub"]["state"],
                "licence": manifests["ui-hub"]["licence"],
                "looks_held_here": len(looks),
                "engine": manifests["ui-hub"]["engine"],
                "ships_to_clients": manifests["ui-hub"]["ships_to_clients"],
                "live_catalog_url": "https://ui.sisolabs.space",
            },
            "books": {
                "state": manifests["books"]["state"],
                "licence": manifests["books"]["licence"],
                "published_index_books": manifests["books"]["entries"],
                "manifest_schemas": len(book_schemas),
                "engine": manifests["books"]["engine"],
                "releases_url": manifests["books"]["pointer"]["url"],
            },
            "declassified": {
                "state": manifests["declassified"]["state"],
                "licence": manifests["declassified"]["licence"],
                "collections": len(declassified_collections),
                "sources": len(declassified_sources),
                "official_sources": declassified_official,
                "total_entries": len(declassified_collections) + len(declassified_sources),
                "engine": manifests["declassified"]["engine"],
            },
            "people_graph": {
                "state": manifests["people-graph"]["state"],
                "licence": manifests["people-graph"]["licence"],
                "status": "schema_and_engine_only_zero_real_people",
                "people_held_here": manifests["people-graph"]["entries"],
                "v3_ddl_files": len(pg_v3_ddl),
                "v3_sample_files": len(pg_v3_samples),
                "pii_audit": manifests["people-graph"]["pii_audit"],
                "engine": manifests["people-graph"]["engine"],
            },
            "software_hub": {
                "state": manifests["software-hub"]["state"],
                "licence": manifests["software-hub"]["licence"],
                "entries_copied_here": manifests["software-hub"]["entries"],
                "pointer_url": manifests["software-hub"]["pointer"]["url"],
            },
            "world_graph": {
                "state": manifests["world-graph"]["state"],
                "licence": manifests["world-graph"]["licence"],
                "entries_copied_here": manifests["world-graph"]["entries"],
                "pointer_url": manifests["world-graph"]["pointer"]["url"],
            },
            "ideas": {
                "state": manifests["ideas"]["state"],
                "licence": manifests["ideas"]["licence"],
                "status": "schema_template_only",
                "entries_held_here": manifests["ideas"]["entries"],
            },
        },
        "benchmark": {
            "receipt_path": RECEIPT_REL,
            "command": receipt["command"],
            "measured_at": receipt["measured_at"],
            "measured_on_commit": receipt["measured_on_commit"],
            "inputs_sha256": receipt["inputs_sha256"],
            "records_indexed": receipt["records_indexed"],
            "passed": receipt["score"]["passed"],
            "total": receipt["score"]["total"],
            "pass_at": receipt["score"]["pass_at"],
            "passed_gate": receipt["score"]["passed_gate"],
            "token_budget": receipt["token_budget"],
            "median_tokens": receipt["tokens"]["median"],
            "max_tokens": receipt["tokens"]["max"],
            "elapsed_ms": receipt["elapsed_ms"],
        },
    }


def render_facts(root=ROOT):
    return json.dumps(compute_facts(root), indent=2) + "\n"


def check_facts(root=ROOT):
    """Verify site-facts.json matches live catalogs AND the benchmark receipt matches current inputs."""
    errors = []
    receipt_path = root / RECEIPT_REL
    if not receipt_path.exists():
        return [f"missing {RECEIPT_REL}"]
    receipt = _load_json(receipt_path)
    if not receipt.get("score", {}).get("passed_gate"):
        errors.append(f"{RECEIPT_REL}: benchmark receipt did not pass its gate")
    live_hash = library.inputs_sha256(root)
    if receipt.get("inputs_sha256") != live_hash:
        errors.append(
            f"{RECEIPT_REL}: inputs_sha256 drift (receipt={receipt.get('inputs_sha256')}, live={live_hash}); "
            f"re-run python3 engines/library/library.py bench --write-receipt {RECEIPT_REL}"
        )
    out_path = root / OUT_REL
    expected = render_facts(root)
    if not out_path.exists():
        errors.append(f"missing {OUT_REL}: run python3 engines/library/emit_site_facts.py")
    elif out_path.read_text(encoding="utf-8") != expected:
        errors.append(f"{OUT_REL} is out of date: run python3 engines/library/emit_site_facts.py")
    return errors


def main(argv):
    t0 = time.perf_counter()
    if argv == ["--check"]:
        errors = check_facts(ROOT)
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        if errors:
            for err in errors:
                print(f"FAIL site-facts: {err}", file=sys.stderr)
            return 1
        facts = compute_facts(ROOT)
        b = facts["benchmark"]
        c = facts["catalogs"]
        print(
            f"ok   site-facts ({elapsed_ms} ms): "
            f"{c['god_questions']['total_held_here']} god-questions, "
            f"{c['ui_hub']['looks_held_here']} ui-looks, "
            f"{c['declassified']['total_entries']} declassified, "
            f"bench {b['passed']}/{b['total']} (<= {b['token_budget']} tok)"
        )
        return 0
    if not argv:
        rendered = render_facts(ROOT)
        (ROOT / OUT_REL).write_text(rendered, encoding="utf-8")
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        print(f"wrote {OUT_REL} ({elapsed_ms} ms)")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
