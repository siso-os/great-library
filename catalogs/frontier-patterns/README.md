# Frontier patterns

Start with the [unwired backlog](backlog.md), ranked from tier 0 upward. Open a matching [shard](shards/) for its reasoning, sources, success criteria and falsifier. The [index](index.json) groups the full records by pillar, sub-pillar, tier and stage.

The December 28 sweeps supplied 39 and 35 public records. The [ledger](DISTILL-LEDGER.jsonl) identifies the input batch and SHA-256 of each original file. Batch names describe where a record came from. Use its `pillar` for ownership under ADR-0031. All 74 started at `reasoned` with no recorded callers. A target consumer is a proposal.

Run these commands at the repository root to search, validate and regenerate the two views offline.

```sh
cli=engines/library/bin/siso-shard-collect
shelf=catalogs/frontier-patterns
$cli query --shards "$shelf/shards" --pillar agent-os --unwired
python3 engines/library/library.py find --shelf frontier-patterns prefix stability
python3 engines/library/admission_gate.py "$shelf/shards"
$cli distill --shards "$shelf/shards" --out "$shelf/index.json" --markdown "$shelf/backlog.md"
```

For new batches, follow the [collector instructions](../../engines/library/README.md) and [shard lifecycle](../architecture-patterns/README.md#maintain-a-shard). Keep this shelf separate from the 15 architecture contracts and their curated search rows.
