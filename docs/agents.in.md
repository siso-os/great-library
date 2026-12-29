# Great Library for agents

Use this shelf while building. Never import it, call it or ship it from a client's running system.

## Find an answer

1. `python3 engines/library/library.py find [--shelf <id>] [--tag <tag>] [--json] <your question>` lists matching places. Open the first.
2. `python3 engines/library/library.py pull <entry-id-or-owner/repo> [--json]` prints a verified, SHA-pinned intake recipe (licence check, zero-clone inspect command, shallow pinned fetch, and `SOURCES.json` stanza).
3. For `path#ID`, search the file for that ID. Never read a whole `tier-1` file.
4. `python3 engines/library/library.py shelves` describes each shelf and its licence.

<!-- inventory -->

## Change something

1. Put data in `catalogs/<shelf>/` and code in `engines/<shelf>/`. Follow the order in `layers.json`.
2. Record the repository, full commit or hash, licence, changes and exclusions in `SOURCES.json`.
3. For licences outside the allowed list in `schemas/licence-allowlist.json`, keep only a pointer.
4. Keep real private people, home paths, private addresses, emails, phone numbers and keys out of every file, including tests.
5. Stage new inputs. Edit `docs/agents.in.md` to change this page. After changing the boot text, run the commands below. Other changes leave `ECOSYSTEM.json`, `site-facts.json` and the benchmark receipt alone: `--check-tree` lets them lag, and `release/*` refreshes them for the strict `--check`.

```sh
python3 engines/library/emit_site_facts.py --boot
python3 engines/library/library.py bench --write-receipt docs/receipts/library-bench.json
python3 engines/library/emit_site_facts.py
python3 web/build.py
python3 engines/library/check.py
python3 engines/library/emit_site_facts.py --check-tree
python3 web/build.py --check
```

Run the affected engine tests in `.github/workflows/ci.yml`. Use `python3 engines/library/emit_site_facts.py --native` for detailed shelf and benchmark figures. See `docs/decisions/ADR-0001-great-library-boundary.md`.
