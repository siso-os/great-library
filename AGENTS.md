# Great Library for agents

Use this shelf while building. Never import it, call it or ship it from a client's running system.

## Find an answer

1. `python3 engines/library/library.py find <your question>` lists five places. Open the first.
2. For `path#ID`, search the file for that ID. Never read a whole `tier-1` file.
3. `python3 engines/library/library.py shelves` describes each shelf and its licence.

## 13 shelves

- ast-gates (held-here, MIT)
- books (held-here, MIT)
- declassified (held-here, MIT)
- dst-ci-sandbox (held-here, MIT)
- formal-verif (held-here, MIT)
- god-questions (held-here, MIT)
- ideas (template, MIT)
- merge-vcs (held-here, MIT)
- people-graph (held-here, MIT)
- rust-db-media (held-here, MIT)
- software-hub (pointer, CC-BY-4.0)
- ui-hub (held-here, MIT)
- world-graph (pointer, MIT)

## Change something

1. Put data in `catalogs/<shelf>/` and code in `engines/<shelf>/`. Follow the order in `layers.json`.
2. Record the repository, full commit or hash, licence, changes and exclusions in `SOURCES.json`.
3. For licences outside the allowed list in `schemas/licence-allowlist.json`, keep only a pointer.
4. Keep real private people, home paths, private addresses, emails, phone numbers and keys out of every file, including tests.
5. Stage new inputs. Edit `docs/agents.in.md` to change this page. After changing the boot text or discovery inputs, run the first two commands below. Regenerate the inventory and web page before checking them.

```sh
python3 engines/library/emit_site_facts.py --boot
python3 engines/library/library.py bench --write-receipt docs/receipts/library-bench.json
python3 engines/library/emit_site_facts.py
python3 web/build.py
python3 engines/library/check.py
python3 engines/library/emit_site_facts.py --check
python3 web/build.py --check
```

Run the affected engine tests in `.github/workflows/ci.yml`. Use `python3 engines/library/emit_site_facts.py --native` for detailed shelf and benchmark figures. See `docs/decisions/ADR-0001-great-library-boundary.md`.
