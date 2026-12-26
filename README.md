<p align="center">
  <a href="https://library.sisolabs.space">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/siso-os/great-library/media/hero-dark.webp">
      <source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/siso-os/great-library/media/hero-light.webp">
      <img src="https://raw.githubusercontent.com/siso-os/great-library/media/hero-dark.webp" width="100%" alt="The Great Library offline search and benchmark terminal demo">
    </picture>
  </a>
</p>

<h1 align="center">The Great Library</h1>

<p align="center"><strong>Look it up offline in under 15,000 tokens before your agent guesses wrong: 809 frontier engineering questions, 133 curated UI looks + compiler, a 79,071-book index method, and 67 declassified archive records — stdlib Python, strict permissive SPDX, zero network calls.</strong></p>

<p align="center">
  <a href="https://library.sisolabs.space"><strong>Library Site</strong></a> ·
  <a href="https://ui.sisolabs.space"><strong>UI Hub</strong></a> ·
  <a href="#10-second-proof">10-Second Proof</a> ·
  <a href="#measured-proof">Measured Proof</a> ·
  <a href="https://www.sisolabs.space">SISO Labs</a>
</p>

<p align="center">
  <a href="https://github.com/siso-os/great-library/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/siso-os/great-library/ci.yml?branch=main&label=CI&style=flat-square" alt="CI status"></a>
  <a href="docs/receipts/library-bench.json"><img src="https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fraw.githubusercontent.com%2Fsiso-os%2Fgreat-library%2Fmain%2Fsite-facts.json&query=%24.benchmark.passed&label=bench&suffix=%2F20&color=ff6a2b&style=flat-square" alt="Offline benchmark score from site-facts.json"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/licence-MIT-111110?style=flat-square" alt="MIT License"></a>
</p>

> **Why opt-in, never compulsory RAG:** In our blinded agent evaluations, compulsory RAG lost **4W–12L** and added **+19% tokens** versus a clean baseline. The Great Library is built for **opt-in, bounded task packs only** — read what you need during build time, verify its source and SPDX fence, and leave nothing coupled to client production.

---

## 10-Second Proof

Requires Python 3.11+ and nothing else. Zero third-party packages. Zero network calls.

```bash
git clone https://github.com/siso-os/great-library && cd great-library
python3 engines/library/library.py find how do agents avoid merge conflicts
python3 engines/library/library.py bench
python3 engines/library/emit_site_facts.py --check
```

---

## Measured Proof

Every figure below is computed directly from this checkout and enforced in CI (`emit_site_facts.py --check` + `check.py`). Wall-clock timing, per-question tokens, and the SHA-256 input seal live in [`docs/receipts/library-bench.json`](docs/receipts/library-bench.json) and [`site-facts.json`](site-facts.json).

| Check / Benchmark | Measured Result | Budget / Bar | Machine-Readable Receipt |
|---|---|---|---|
| Offline BM25 discovery bench (`20` newcomer questions, no LLM) | **19 / 20** reached (`1` honest miss: `ui-source`) | `>= 19 / 20` within `15,000` tok | [`docs/receipts/library-bench.json`](docs/receipts/library-bench.json) |
| Token path across all 20 benchmark questions | **719** median / **3,864** max tokens (`998` records indexed) | `<= 15,000` tokens / query | [`docs/receipts/library-bench.json`](docs/receipts/library-bench.json) |
| Strict permissive SPDX client-promotion fence | **7** allowed (`MIT`, `Apache-2.0`, `BSD-2/3`, `ISC`, `0BSD`, `CC0-1.0`); `MPL-2.0` reference-only | Rejects `MPL-2.0`, `AGPL-3.0`, `BUSL-1.1`, `FSL-1.1-Apache-2.0` | [`schemas/licence-allowlist.json`](schemas/licence-allowlist.json) |
| Zero-drift site facts generator (`emit_site_facts.py --check`) | **0** drift across all 8 shelves + receipt SHA-256 | `< 2,000 ms`, `$0` offline | [`site-facts.json`](site-facts.json) |
| UI Hub DNA compiler, EDG v2, App Genome & anti-rewrite gate | **331 / 331** tests, **186** files law-checked (`0` findings) | `0` fail, `0` skip, `0` runtime deps | [`engines/ui-hub/package.json`](engines/ui-hub/package.json) |
| MIT-only UI Hub → shadcn `registry.json` compiler (`promote.py`) | **133 / 133** looks promoted (`0` refused), **12 / 12** unit & planted-bug tests | Strict permissive SPDX, transitive closure, pinned provenance & safety gates | [`engines/ui-hub/README.md`](engines/ui-hub/README.md) |

---

## Populated Catalogs & Engines

| Shelf | What Ships Here (Measured) | Engine / Live Surface |
|---|---|---|
| **[God Questions](catalogs/god-questions/README.md)** | **809** public engineering frontier questions (**12** Tier-0 crown + **797** Tier-1 across **11** bundles + **5** Tier-2 Bedrock experiment pointers) | [`engines/library/library.py`](engines/library/library.py) |
| **[UI Hub](catalogs/ui-hub/README.md)** | **133** curated product design looks (`looks.json`) + Design DNA compiler, EDG v2, App Genome & anti-rewrite gate (**catalogue only — never ships raw to clients**) | [`engines/ui-hub`](engines/ui-hub/README.md) · [ui.sisolabs.space](https://ui.sisolabs.space) |
| **[Books](catalogs/books/README.md)** | Reproducible indexing method, **3** manifest JSON schemas & SQL reading-list queries for the **79,071**-book public-domain Gutenberg release index | [`engines/books`](engines/books/README.md) |
| **[Declassified Records](catalogs/declassified/README.md)** | **67** catalogued entries (**30** archive collections + **37** verified sources, **32** official) using the four-truth custody model | [`engines/declassified/verify_module.py`](engines/declassified/verify_module.py) |
| **Offline BM25 Engine** | Zero-dependency stdlib BM25 index over **998** records (`shelves`, `find`, `bench --write-receipt`) + `emit_site_facts.py` zero-drift gate | [`engines/library`](engines/library/library.py) · [library.sisolabs.space](https://library.sisolabs.space) |

### Schemas, Pointers & Extensibility

Four additional shelves hold clean contracts and pointers rather than copied raw data, preserving privacy and licence boundaries:

- **[People Graph](catalogs/people-graph/README.md):** v2 + hash-locked v3 SQL schemas (**9** DDL files + **4** synthetic sample fixtures + Python engine); **0** real private people held in git.
- **[Software Hub](catalogs/software-hub/README.md):** Pinned commit pointer to open-source replacements for paid software (`CC-BY-4.0` stays outside the strict permissive copy fence).
- **[World Graph](catalogs/world-graph/README.md):** Public dataset manifest schema (`world-graph-manifest.schema.json`) + live index at [library.sisolabs.space](https://library.sisolabs.space/?s=world).
- **[Ideas](catalogs/ideas/README.md):** Falsifier-first proposal schema (`idea.schema.json`) ready for cleared public submissions.

### SISO Labs Four-Domain Map

Per [ADR-0001](docs/decisions/ADR-0001-great-library-boundary.md) (mirroring SISO ADR-0031), everything at [SISO Labs](https://www.sisolabs.space) lives in one of four domains:

| Domain | Role | Runtime Client Dependency? |
|---|---|---|
| **Bedrock** | Verification kernel, formal cores, planted scars, machine reliability | Build & verify |
| **Agency OS** | Shipped client Business OS & MIT-cleared UI kit | **Yes** (runs client businesses) |
| **Agent OS** | Multi-agent harness, leases, evals, zero-polling lander | Never |
| **Great Library** *(this repo)* | Build-time public reference catalogs & offline lookup | **Never** (`ships_to_clients: false`) |

---

## Licence Fence, Checks & Boundary

- **Build time only:** Switch this library off and every client business keeps running ([`layers.json`](layers.json): `schemas/` → `catalogs/` → `engines/` → `web/`, `ships_to_clients: false`).
- **Strict permissive client-promotion fence:** Only `MIT`, `Apache-2.0`, `BSD-2-Clause`, `BSD-3-Clause`, `ISC`, `0BSD`, and `CC0-1.0` may live in [`schemas/licence-allowlist.json`](schemas/licence-allowlist.json) `allowed`. `MPL-2.0` is segregated under `reference_only_spdx` and hard-rejected for client promotion alongside `AGPL-3.0`, `BUSL-1.1`, and `FSL-1.1-Apache-2.0`.
- **Zero private data & full provenance:** [`check.py`](engines/library/check.py) fails closed on home paths, private IPs, emails, phone numbers, secrets, and unlisted files; [`SOURCES.json`](SOURCES.json) pins every origin commit and held-out audit item.

```bash
python3 engines/library/check.py                         # layout, layers, MIT fence, sources, entries, privacy, links
python3 -m unittest discover -s engines/library/tests  # planted-fault, MIT-fence & site-facts drift tests
python3 engines/library/library.py bench               # 20-question offline discovery benchmark
python3 engines/library/emit_site_facts.py --check     # <2s $0 zero-drift site-facts gate
```

---

## License & Trademarks

Code and original schemas in this repository are licensed under the [MIT License](LICENSE). Third-party product names referenced in UI Hub looks belong to their respective owners without endorsement ([NOTICE](catalogs/ui-hub/NOTICE)). **SISO®** and **SISO Labs®** names and marks remain trademarks of SISO Labs.
