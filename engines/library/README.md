# Collect reasoning shards offline

Run these commands at the repository root. Each scout writes one [siso.shard/1](../../schemas/shard.schema.json) record per `*.shard.json` file. Use a single collector after the scouts finish. The commands use Python's standard library and make no model or network calls.

```sh
cli=engines/library/bin/siso-shard-collect
$cli collect --from scratch/scouts/a scratch/scouts/b --into scratch/catalog --dry-run --json
$cli collect --from scratch/scouts --into scratch/catalog --ledger scratch/scouts/DISTILL-LEDGER.jsonl
$cli distill --shards scratch/catalog --out scratch/index.json --markdown scratch/backlog.md
$cli query --shards catalogs/architecture-patterns/shards --pillar agent-os --unwired --search routing --format json
```

`python3 -m engines.library.shard_collector` runs the same CLI. A rejection exits nonzero and prevents the entire batch from being written. Receipt counts describe proposed changes. Input numbers start at one in sorted path order. The privacy check reads `SISO_OSS_DENY_FILE` or the local `~/.local/state/siso-oss/deny.txt` when present.

For each ID the catalog comes first, followed by inputs ordered by update time, stage and path. Exact duplicates in reasoning, sources, consumers and callers collapse in first-seen order. Creation time is immutable. A legal stage advance takes precedence, then the latest update wins, with the first record winning ties. Existing filenames stay in place. Follow the [shelf admission steps](../../catalogs/architecture-patterns/README.md#maintain-a-shard) to publish a catalog change and refresh its search rows.

To distinguish batches with the same filenames, pass one distinct, relative `--intake-ref` per input directory in argument order. For example, `--from scratch/a scratch/b --intake-ref intake/a --intake-ref intake/b` prefixes each ledger path with the matching reference. The backlog ranks unwired records by ascending tier, preserving catalog order within each tier.

The optional ledger records one entry per new raw file hash with its intake-relative path, UTC collection time and shard ID. [Bedrock's distiller](https://github.com/siso-os/siso-ecosystem/blob/653959280f5f5dfb337e0093ae900f96ca97155a/packages/scar-promote/compound/distill.ts) reads these hashes and owns cross-mapping and promotion decisions. Here, `distill` groups records by pillar, sub-pillar, tier and stage. The backlog includes every record with no callers. `query` accepts multiple directories, exact field filters and case-insensitive search terms that must all match.

## Demand-Driven Frontier Radar

Rank unmet search telemetry (or Day-0 coverage gaps directly from [os-map.json](../../catalogs/os-coverage-map/os-map.json)) into deterministic `siso.frontier-radar/1` reports containing `siso.shard/1`-compatible research briefs:

```sh
engines/library/bin/siso-frontier-radar --from-os-map --top 20 --json --strict
engines/library/bin/siso-frontier-radar --telemetry scratch/misses.jsonl --min-misses 2 --markdown --out scratch/radar.md
```

Use `engines.library.frontier_radar.record_query_miss()` to atomically append scrubbed query-miss telemetry (fails closed on home paths, emails, tokens, private IPs, or deny-listed names). Exit codes: `0` valid report, `1` strict policy/schema failure, `2` invalid input or CLI error.

## Single Front Door (`library.py`)

`engines/library/library.py` exposes all four engines directly alongside `shelves`, `find`, `pull`, and `bench` (standard library only, no network):

```sh
python3 -B engines/library/library.py hybrid-search "RLS" --json
python3 -B engines/library/library.py radar --top 10 --markdown
python3 -B engines/library/library.py audit-map --markdown
python3 -B engines/library/library.py drift --as-of 2026-12-29 --json
```

`hybrid-search` auto-builds and incrementally verifies the cached SQLite FTS5 + symbol index whenever `source_hash` changes. `radar` defaults to `--from-os-map` when no `--telemetry` is given, and `audit-map` defaults to `catalogs/os-coverage-map/evidence-snapshot.json` when no `--snapshot` or `--repos-root` is given.
