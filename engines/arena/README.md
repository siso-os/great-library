# Arena Benchmark Engine

Offline, zero-dependency head-to-head benchmark comparing Great Library (`engines/library/bin/siso-library-query` over `catalogs/parts-graph.json`) against a realistic unfiltered star-ranked search contender across 50 engineering/architecture queries and 15 adversarial copyleft/source-available/unlicensed traps.

## Usage

```bash
# Run live arena benchmark
node engines/arena/run_arena.mjs

# Emit canonical siso.arena-receipt/1 JSON to stdout
node engines/arena/run_arena.mjs --json

# Regenerate docs/receipts/great-library-arena.json
node engines/arena/run_arena.mjs --write

# Verify live benchmark and committed receipt (fails closed if trap rejection < 100% or p95 >= 100ms)
node engines/arena/run_arena.mjs --check

# Run unit and planted-fault tests
node --test engines/arena/test_arena.mjs
```
