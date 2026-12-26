# Great Library: for agents

A build-time shelf. Never import it, call it or ship it from a client's running system.

## Find an answer

1. `python3 engines/library/library.py find <your question>` lists five places. Open the first.
2. `path#ID` means one entry: search the file for that ID. Never read a whole `tier-1` file.
3. `python3 engines/library/library.py shelves` lists every shelf, its licence and whether it is held here.

## Change something

1. Data goes in `catalogs/<shelf>/`, code in `engines/<shelf>/`. Layers: `schemas` → `catalogs` → `engines` → `web`.
2. New material needs an entry in `SOURCES.json`: repository, full commit, licence, changes, what was held out.
3. A licence outside `schemas/licence-allowlist.json` means a pointer, never a copy.
4. No real private person, home path, private address, email, phone number or key, in tests either. In doubt, leave it out.
5. Run `python3 engines/library/check.py`, then the tests of the engine you touched, as `.github/workflows/ci.yml` does.
6. After a change to a shelf, run `python3 web/build.py`.

Decision: [ADR-0001](docs/decisions/ADR-0001-great-library-boundary.md).
