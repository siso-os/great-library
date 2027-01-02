# Engines

Code that reads the shelves. It may use `schemas/` and `catalogs/`. It never runs on a client's system.

| Engine | What it does | Test it, from the top folder |
|---|---|---|
| [library](library) | Search, the discovery benchmark and this repository's own checks | `python3 -m unittest discover -s engines/library/tests` |
| [god-questions](god-questions/README.md) | Query, rank, track usage telemetry, resolve, validate, and merge-import the canonical God Questions index | `python3 -m unittest discover -s engines/god-questions -p 'test_*.py'` |
| [vertical-atlas](vertical-atlas/README.md) | Join market data, rank reusable tools and track gaps and open questions | `python3 -m unittest discover -s engines/vertical-atlas` |
| [verified-pages](verified-pages/README.md) | Check verbatim quotes offline and publish a cited HTML report | `python3 -m unittest discover -s engines/verified-pages` |
| [atlas-check](atlas-check/README.md) | Atlas atom collectors, speaker identity resolver, index doctor, safe rebuild runner, and flaky-test checker | `python3 -m unittest discover -s engines/atlas-check/tests` |
| [people-graph](people-graph/README.md) | Builds, matches and queries a people graph | See its page |
| [books](books/README.md) | Builds the book index | `cd engines/books && python3 -m unittest discover -s tests` |
| [declassified](declassified) | Checks the declassified shelf | `python3 engines/declassified/verify_module.py` |
| [ui-hub](ui-hub/README.md) | Compiles looks, checks screens, and compiles MIT-only shadcn `registry.json` bundles | `cd engines/ui-hub && npm ci && npm run verify && python3 -m unittest discover -s tests` |
