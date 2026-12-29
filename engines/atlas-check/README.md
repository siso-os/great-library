# Atlas check

Portable, standard-library-only Atlas verification, atom collectors, identity resolution, and safe rebuild tooling.

## Tools

| File | What it does |
|---|---|
| `many.py` | Runs one test command many times in parallel and counts intermittent failures |
| `atoms.py` | Dated, sourced JSONL atom format, atomic `Writer`, incremental `Inputs` stamping, and sequential SQLite `stage()`/`store()` |
| `identity.py` | Deterministic speaker-to-person canonicalization across aliases, rosters, and channel labels |
| `collect/books.py` | Read-only collector for Project Gutenberg and Internet Archive book SQLite stores (optional cached Wikidata QID joins; `--no-wikidata` / `ATLAS_OFFLINE=1` stays offline) |
| `collect/graph_import.py` | Offline collector for local People Graph JSON/JSONL records and distilled claims |
| `collect/people_v2.py` | Incremental front-to-back SQLite collector for People v2 identities, tiers, and public content links |
| `collect/repo_cards.py` | Incremental front-to-back SQLite collector for GitHub repository cards with streaming diffing |
| `doctor.py` | Verifies index join rates, cross-domain links, shrink guards (`--against`), and query timings against JSON floors |
| `rebuild.py` | Disk-guarded, locked, input-gated atomic rebuild runner with process-group timeouts and stale-lock recovery |

## Configuration

Every path comes from CLI flags or environment variables with neutral defaults (`$XDG_DATA_HOME/atlas` or `~/.local/share/atlas`):

- `ATLAS_HOME`: base directory for `atoms/`, `raw/`, `stage/`, `atlas.sqlite`, `rebuild.lock`, and logs
- `--builder PATH` overrides `ATLAS_BUILDER`. Supply a Python script that writes the new SQLite index to the path passed via `--out`. By default the runner looks for `build.py` beside `rebuild.py`. This checkout does not include that script. A missing builder records a failure in `status.jsonl` and exits 1 with the live index intact.
- `ATLAS_DOMAINS_DIR`: base directory for external SQLite domain stores (`books/books.sqlite`, `people/people_v2.sqlite`, `github/identity/identity.sqlite`)
- `ATLAS_BOOKS_DB`, `ATLAS_PASSAGES_DB`, `ATLAS_PEOPLE_DB`, `ATLAS_CARDS_DB`: explicit SQLite paths
- `ATLAS_REPO`, `ATLAS_KNOWLEDGE_DIR`: local repository and transcript directories for `identity.py`, `graph_import.py`, `doctor.py`, and `rebuild.py`
- `ATLAS_FLOORS`, `ATLAS_INPUT_GATE`, `ATLAS_HOST_FLOOR_GB`, `ATLAS_STAGE`, `ATLAS_STAGE_KEEP_FREE`, `ATLAS_TIMEOUTS`, `ATLAS_OFFLINE`: runtime knobs

## Usage

```bash
python3 engines/atlas-check/many.py 100 8 python3 -m unittest engines/atlas-check/tests/test_many.py
python3 engines/atlas-check/doctor.py --db /path/to/atlas.sqlite --json
python3 engines/atlas-check/rebuild.py --builder /path/to/build.py --collect none
python3 -m unittest discover -s engines/atlas-check/tests
```
