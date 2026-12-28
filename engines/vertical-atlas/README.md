# Vertical atlas

Build an offline map of an industry from five UTF-8 JSONL files. Each line holds one object
with an ID unique within its table. Start from the repository root using Python 3.11 or later.

```sh
mkdir -p scratch/coffee
cat > scratch/coffee/entities.jsonl <<'JSON'
{"id":"mill","name":"Mill","impact":"medium","fit":"high"}
{"id":"shop","name":"Coffee shop","impact":"high","fit":"unknown","observations":["up","error"]}
JSON
echo '{"id":"supply","from":"mill","to":"shop"}' > scratch/coffee/edges.jsonl
echo '{"id":"till","name":"Till","licence":"MIT","copy_value":"high","copy_effort":"low","already_have":"no"}' > scratch/coffee/tools.jsonl
cat > scratch/coffee/usecases.jsonl <<'JSON'
{"id":"sales","name":"Take orders","entity_id":"shop","tool_ids":["till"]}
{"id":"weigh","name":"Weigh beans","entity_id":"mill","tool_ids":[]}
JSON
echo '{"id":"q","entity_id":"shop","question":"Does the till work offline?"}' > scratch/coffee/open_questions.jsonl
python3 engines/vertical-atlas/compiler.py scratch/coffee --out scratch/coffee
python3 engines/vertical-atlas/ask.py --catalog scratch/coffee/catalog.json entity shop
```

The compiler writes `catalog.json` and `metrics.json` to the current directory by default.
The query CLI reads only the catalog. Replace `entity shop` with any of these queries.

| Query | Result |
|---|---|
| `top-copy` | Reusable tools with outstanding work, highest score first, ties by ID |
| `gaps` | Use cases with no tool eligible for reuse, including those with only restricted options |
| `unknowns` | Missing ratings, unknown licences and all open questions |
| `summary` | The same counts as `metrics.json` |

## Input rules

Keep all five files, even if some are empty. Edges point from one entity to another and must form
a directed acyclic graph. Each entity must have an edge, use case or question. Each tool needs at
least one use case. Use an empty `tool_ids` list for an unmet need. Input rows may be reordered
without changing the output. Only observation order carries time information.

- Entity rank is `impact × fit`. Ratings are `low` (1), `medium` (2) or `high` (3).
  Missing and `unknown` ratings score 2 and remain visible in `unknowns`.
- Copy score is `copy_value × (4 − copy_effort) × remaining need`. For `already_have`,
  `no` gives 1, `partial` or `unknown` gives 0.5 and `yes` gives 0.
  A missing or unlisted SPDX licence makes a tool reference-only with score 0.
  Check the [allowlist](../../schemas/licence-allowlist.json) and verify the actual licence before copying.
- Supply `observations` oldest first. An `up` or `walled` response resets the miss count.
  Two consecutive misses (`parked`, `nxdomain`, `error`) emit one `died` event at the second
  observation's zero-based index. Recovery restores liveness and keeps the history.
  With no observations, `alive` is null. The summary counts events across all observations.
