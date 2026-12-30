# People Graph engine

Builds, matches and queries a people graph. The schema is on [its shelf](../../catalogs/people-graph/README.md). You bring your own data.

| Folder | What it does |
|---|---|
| `build_v3/` | Builds the graph twice and proves both are the same |
| `claims/` | Validates claims, searches FTS5 archives, and ranks speakers and statements. [How](claims/README.md) |
| `identity_v3/` | Proposes, accepts and undoes identity claims. [How](identity_v3/README.md) |
| `sources/` | Turns public source records into observations |
| `loaders/` | Loads books, code owners and channels into version 2 |
| `query_v3/`, `api/`, `mcp/`, `viewer/` | Read-only ways to ask |
| `integration/` | Checks that old and new versions agree |

```bash
cd engines/people-graph
for s in build_v3 claims loaders_youtube query_v3 sources_creators_media; do python3 -m unittest discover -s tests/$s -t . || exit 1; done
for s in identity_v3 integration_parallel sources_software_ai; do PYTHONPATH=. python3 -m unittest discover -s tests/$s || exit 1; done
```
