# God Questions Engine

Zero-dependency Python 3.11+ offline engine for the canonical God Questions index ([`catalogs/god-questions/canonical-index.json`](../../catalogs/god-questions/canonical-index.json)), validated against [`schemas/god-question-index.schema.json`](../../schemas/god-question-index.schema.json).

## Why this engine exists

God Questions previously lived across separate Tier-0, Tier-1, Tier-2, and external stores with no unified schema, no leverage ranker, and zero live usage telemetry (`times_asked: 0`, `problems_waiting: 0`). This engine provides ONE canonical, schema-validated contract and CLI so agents, Bedrock, and Agent OS workflows can:

1. Query or pull the highest-leverage unanswered God Question for any domain or pillar.
2. Record real demand (`times_asked`, `problems_waiting`) atomically whenever an agent or workflow consults or blocks on a question.
3. Resolve or retire questions with auditable evidence.
4. Merge and deduplicate external God Question stores cleanly with full provenance and zero deleted unique records.
5. Validate every invariant fail-closed (schema, duplicate IDs, duplicate questions, non-placeholder falsifiable tests, status/resolution rules, and privacy fence).

## CLI commands

Run directly via `python3 engines/god-questions/gq.py` or through `python3 engines/library/library.py gq`:

```bash
# 1. Query by pillar, domain, status, tier, tag, or free text
python3 engines/god-questions/gq.py query --pillar bedrock --q "verification" --limit 5 --json

# 2. Pick the highest-leverage unanswered question for a domain/pillar (and optionally record usage)
python3 engines/god-questions/gq.py next --pillar agent-os --json
python3 engines/god-questions/gq.py next --domain architecture --record-ask --waiting --json

# 3. Record agent usage telemetry (times_asked and problems_waiting)
python3 engines/god-questions/gq.py record-ask GQ-B07-001 --count 1 --waiting-delta 1 --set-status testing

# 4. Resolve or retire a question with measured evidence
python3 engines/god-questions/gq.py resolve GQ-B07-001 \
  --status answered \
  --summary "Incremental AST gate cut median verification latency below 500ms" \
  --evidence "docs/receipts/library-bench.json"

# 5. Strictly validate the canonical index (and verify zero dropped shelf records)
python3 engines/god-questions/gq.py validate --check-sources --json

# 6. Merge and deduplicate an external JSON, JSONL, or registry directory with provenance
python3 engines/god-questions/gq.py merge-import path/to/questions.jsonl \
  --source-id external-bank --default-pillar agent-os --dry-run --json

# 7. Run FABLE-2 LLM-judge calibration and 3-arm skill/prose ablation gates (ported from Bedrock)
python3 engines/god-questions/gq.py calibrate path/to/pairs.json --json
python3 engines/god-questions/gq.py ablate path/to/runs.json --json

# 8. List and execute deterministic exit-0/1/2 Tier-2 falsifier probes
python3 engines/god-questions/gq.py probes --json
python3 engines/god-questions/gq.py probe GQ-B07-013 --json
python3 engines/god-questions/gq.py probe --all --json
```

## Leverage ranking (`next`)

`next` ranks eligible questions (`status == "open"`, or `open | testing` with `--include-testing`) deterministically:

- `problems_waiting * 100` — unblocked engineering work waiting on an answer always wins.
- `tier_weight` — Tier 2 active Bedrock experiment (`+30`), Tier 0 Crown (`+20`), Tier 1 Frontier (`+10`).
- `compute_regime` accessibility bonus — cheapest falsifiable lever first (`1x: +15`, `10x: +12`, `100x: +8`, `1000x: +4`, `god-compute: +2`).
- `query_relevance * 25` — token overlap when `--q` is supplied.
- `-min(times_asked, 20)` when `problems_waiting == 0` — mild exploration decay so agents do not loop on one unblocked question.
- Tie-breaker: lexicographic `id`.

## Tests

```bash
python3 -m unittest discover -s engines/god-questions -p 'test_*.py' -v
```
