# Claims, ranking, and FTS5 bridge

Standard-library-only modules for validating extracted claims, searching local primary-source FTS5 archives, and ranking claims and speakers. Bring your own taxonomy, corpus, and rating files.

| Module | What it does |
|---|---|
| `claim_fields.py` | Validates claim importance (`1..5`), `primary_topic` against a taxonomy, kebab-case speaker slugs, and prediction resolution tests |
| `bulk_fts.py` | Read-only SQLite FTS5 bridge with punctuation-safe queries, caller-supplied alias expansion, and passage windowing (fails open when absent) |
| `rank.py` | Scores statements by person weight, topic-scoped tier rating, kind-aware recency half-life, current-view capping, and prediction track-record calibration |
| `god_rank.py` | Ranks people by blind-judged quality, depth, authority, and separable owner rating (`evidence_rank` excludes owner rating) |

## Configuration

Every file path comes from function arguments or environment variables with neutral XDG defaults (`$XDG_DATA_HOME/people-graph` or `~/.local/share/people-graph`):

- `PEOPLE_GRAPH_REPO`: repository root containing `synth/taxonomy.json`, `watchlist/*.json`, and `graph/*.jsonl`
- `PEOPLE_GRAPH_KNOWLEDGE`: directory containing optional `god-source-bulk-fts.sqlite` and `track.sqlite`
- `PEOPLE_GRAPH_BULK_DB`: explicit path to the FTS5 SQLite database

## Tests

```bash
cd engines/people-graph
python3 -m unittest discover -s tests/claims -t .
```
