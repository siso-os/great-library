# Migration from Bedrock (`siso-ecosystem`) Knowledge Packages

Under **ADR-0031** and [ADR-0001](decisions/ADR-0001-great-library-boundary.md), all open-source catalogs, knowledge indexing, and canonical God Questions live in `siso-os/great-library`, while Bedrock (`siso-os/siso-ecosystem`) stays focused on fast verification checks and build/runtime primitives.

This audit maps every capability from the 4 misplaced Bedrock knowledge packages (`packages/god-questions`, `packages/kb`, `packages/knowledge`, `packages/labs-gen`) pinned at Bedrock commit `9ab40642233cf9f50af2cbe80c0b112e4ed94e8c` so Wave 3C can delete them safely from `siso-ecosystem` with zero lost questions or verification math.

## 1. God Questions Data Absorbed (814 -> 845 Canonical Records)

All public, PII-audited God Questions records from Bedrock have been unified into [`catalogs/god-questions/canonical-index.json`](../catalogs/god-questions/canonical-index.json) via idempotent `gq.py merge-import` with pinned commit provenance:

| Bedrock Source | Input Rows | Added | Provenance-Merged | Canonical Location |
|---|---:|---:|---:|---|
| `GOD-QUESTIONS/registry/*.json` | 5 | 0 | 5 | [`canonical-index.json`](../catalogs/god-questions/canonical-index.json) (`GQ-001`, `GQ-004`, `GQ-006`, `GQ-012`, `GQ-023`) |
| `GOD-QUESTIONS/moonshot-pack/moonshot-questions.jsonl` | 12 | 12 | 0 | [`canonical-index.json`](../catalogs/god-questions/canonical-index.json) (`MGQ-001`..`MGQ-260`) |
| `corpus/strata/06-founder-intent-and-god-questions.json` | 23 | 19 | 4 | [`canonical-index.json`](../catalogs/god-questions/canonical-index.json) (`GQ-002`..`GQ-022`, `GQ-DQ-A`..`GQ-DQ-C`) |

## 2. Package-by-Package Capability Disposition

### `packages/god-questions`

| Bedrock Module | Capability | Disposition | Canonical Home in Great Library |
|---|---|---|---|
| `src/registry.ts`, `src/project.ts` | Read registry JSON files, build deterministic index | **Absorbed** | [`engines/god-questions/gq.py`](../engines/god-questions/gq.py) (`merge-import` supports files & directories; `rebuild`, `query`, `next`, `record-ask`, `resolve`) |
| `src/conflicts.ts`, `src/falsify.ts` | Duplicate-ID, falsifier presence, stale-review & single-registry checks | **Absorbed** | [`engines/god-questions/gq.py`](../engines/god-questions/gq.py) (`validate --check-sources`) + [`engines/god-questions/eval_gates.py`](../engines/god-questions/eval_gates.py) (`detect_registry_conflicts`) |
| `src/judge-calibrate.ts`, `bin/siso-judge-calibrate.ts` | FABLE-2 LLM-judge calibration gate (Cohen's kappa, SE, 95% LB, MCC, `n>=73`, NatWest self-consistency trap check) | **Ported** | [`engines/god-questions/eval_gates.py`](../engines/god-questions/eval_gates.py) + `python3 engines/library/library.py gq calibrate` |
| `src/skill-ablate.ts`, `bin/siso-skill-ablate.ts` | 3-arm (`full`/`domain`/`minimal`) skill/prose ablation gate (`minLift`, zero regressions, cheapest arm wins) | **Ported** | [`engines/god-questions/eval_gates.py`](../engines/god-questions/eval_gates.py) + `python3 engines/library/library.py gq ablate` |
| `src/json-lines.ts`, `src/cli.ts`, `bin/*` | JSONL parser and TS CLI wrappers | **Redundant** | Native Python stdlib CLI in [`engines/god-questions/gq.py`](../engines/god-questions/gq.py) |

### `packages/kb`

| Bedrock Module | Capability | Disposition | Canonical Home in Great Library |
|---|---|---|---|
| `words.ts` | Software-domain stemmer, synonym equivalence (`pg`/`postgres`, `flaky`/`intermittent`, `licence`/`license`, `verify`/`proof`, etc.), and phrasal pairing (`logged out -> logout`) | **Ported** | [`engines/library/query_primitives.py`](../engines/library/query_primitives.py) (`stem`, `canon`, `spoken`, `canonical_words`) |
| `ask.ts` | IDF-weighted query coverage and honest `KNOWN` vs `GAP` signal | **Ported** | [`engines/library/query_primitives.py`](../engines/library/query_primitives.py) + `python3 engines/library/library.py search` / `brief` |
| `open.ts` | Tied-vs-loose IDF coverage gate for surfacing relevant open God Questions without noise | **Ported** | [`engines/library/query_primitives.py`](../engines/library/query_primitives.py) (`rank_cross_index_questions`) wired into `library.py search` & `brief` |
| `hot.ts`, `cold.ts`, `feeds.ts`, `lessons.ts`, `map.ts`, `propose.ts`, `query.ts`, `record.ts`, `status.ts`, `wanted.ts`, `parse.ts` | Bedrock-local vault (`siso-bedrock-vault`), `STACK-DECISIONS.json`, and `packages/radar` glue | **Redundant** | Superseded by [`engines/library/library.py`](../engines/library/library.py) (`find`, `search`, `brief`, `hybrid-search`, `radar`, `audit-map`, `drift`) and [`engines/library/hybrid_index.py`](../engines/library/hybrid_index.py) |

### `packages/knowledge`

| Bedrock Module | Capability | Disposition | Canonical Home in Great Library |
|---|---|---|---|
| `query.ts` | BM25 search, live `superseded_by` successor chasing, and strict token-budgeted brief formatting | **Ported** | [`engines/library/query_primitives.py`](../engines/library/query_primitives.py) (`resolve_live_successor`, `format_brief_budgeted`) + `python3 engines/library/library.py brief --budget N` |
| `compiler.ts`, `schema.ts`, `inventory.ts`, `forensic.ts`, `text.ts` | Corpus schema checks, dead-citation/link audit, privacy redaction, binary/bloat gates, compiled Tier-1 index | **Already in Great Library** | [`engines/library/check.py`](../engines/library/check.py), [`engines/library/admission_gate.py`](../engines/library/admission_gate.py), [`engines/library/shard_compiler.py`](../engines/library/shard_compiler.py), [`engines/clean-room-compiler/compile_pack.py`](../engines/clean-room-compiler/compile_pack.py) |
| `world.ts`, `world-visuals.ts`, `reader.html` | Knowledge World deck projections and standalone HTML viewer | **Redundant / Out of scope** | Static catalogue build lives in [`web/build.py`](../web/build.py); client visual decks belong in `agency-os` / `ui-hub`, not Bedrock or Great Library |

### `packages/labs-gen`

| Bedrock Module | Capability | Disposition | Canonical Home in Great Library |
|---|---|---|---|
| `src/layers.ts`, `src/graph.ts` | `layers.json` boundary enforcement and cycle/inversion checks | **Already in Great Library** | [`engines/library/check.py`](../engines/library/check.py) (`check_layers`) + [`layers.json`](../layers.json); Bedrock keeps `packages/scan` & `packages/wiring-gate` for TS repos |
| `src/scan.ts`, `src/strip.ts`, `src/extract.ts`, `src/cockpit.ts`, `src/model.ts`, `src/render.ts`, `src/generate.ts`, `bin/siso-labs-gen.ts` | On-demand TypeScript repo architecture page & `STACK-DECISIONS.json` cockpit HTML generator | **Redundant (Bedrock-only docgen)** | Repo facts & static views live in [`engines/library/emit_site_facts.py`](../engines/library/emit_site_facts.py) + [`web/build.py`](../web/build.py). Safe to remove from Bedrock without copying into Great Library |

## 3. Wave 3C Safe Deletion Checklist (Bedrock)

Before deleting `packages/{god-questions,kb,knowledge,labs-gen}` in `siso-os/siso-ecosystem`, Wave 3C can rely on:

1. **Zero lost God Questions:** `python3 engines/god-questions/gq.py validate --check-sources` validates all **845** unified records (Tier 0 Crown 12, Tier 1 Frontier 797, Tier 2 Bedrock 5, Bedrock Moonshot 12, Bedrock Stratum-06 19).
2. **Unified cross-index discovery:** `python3 engines/library/library.py search <query>` and `brief <query> --budget 400` cross-feed OSS catalogs, People Graph, World Graph, and open God Questions (with optional `--record-ask` telemetry).
3. **Evaluation gates preserved:** `python3 engines/library/library.py gq calibrate` and `gq ablate` preserve FABLE-2 judge calibration and 3-arm prose ablation with zero dependencies.
