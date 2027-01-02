<p align="center">
  <a href="https://library.sisolabs.space">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/siso-os/great-library/media/hero-dark.webp">
      <source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/siso-os/great-library/media/hero-light.webp">
      <img src="https://raw.githubusercontent.com/siso-os/great-library/media/hero-dark.webp" width="100%" alt="The Great Library offline search and benchmark in a terminal">
    </picture>
  </a>
</p>

<h1 align="center">The Great Library</h1>

<p align="center"><strong>An index of what the world already knows about software, screens, books and architecture — we went through the libraries, here is everything, and here is what we picked.</strong></p>

<p align="center">
  <a href="#why-great-library-exists">Why it exists</a> ·
  <a href="#what-is-inside">What is inside</a> ·
  <a href="#cli-usage">CLI usage</a> ·
  <a href="#what-it-beats-and-how-licence-hygiene-works">Licence hygiene</a> ·
  <a href="#where-it-sits">Where it sits</a> ·
  <a href="#checks-and-benchmarks">Checks</a>
</p>

<p align="center">
  <a href="https://github.com/siso-os/great-library/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/siso-os/great-library/ci.yml?branch=main&label=CI&style=flat-square" alt="CI status"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/licence-MIT-111110?style=flat-square" alt="MIT licence"></a>
</p>

## Why Great Library exists

An index of what the world already knows about software, screens, books and architecture — we went through the libraries, here is everything, and here is what we picked.

Most engineering problems are already solved somewhere. The answer sits in an open-source library nobody opened, a design system nobody inspected, a book nobody read, or an architecture contract nobody wrote down. An engineer or coding agent that does not look first rebuilds it from scratch and repeats avoidable mistakes.

**The aim:** index, verify, and curate reusable open-source libraries, UI components, public-domain books, public datasets, and architectural patterns so builders can inspect prior art before writing code. That is an aim, not a finished state — every number below is computed directly from the files held in this repository on disk today.

How every collection is treated:

1. **Survey what exists.** Catalog the libraries, datasets, books, and contracts with pinned provenance in [`SOURCES.json`](SOURCES.json).
2. **Hold only what passes the licence and privacy fences.** Keep strict permissive-licence records on disk and leave everything outside the fence as a pointer.
3. **Curate what to pick.** Distill reasoning shards, acceptance tests, falsifiers, and curated source shelves so a builder can query what to reuse and why.

## What is inside

Every count in the tables below is computed live from this repository on disk by [`engines/library/bin/siso-library-frontdoor.mjs`](engines/library/bin/siso-library-frontdoor.mjs) and verified in CI. Machine-readable inspection facts live in [`site-facts.json`](site-facts.json) and [`ECOSYSTEM.json`](ECOSYSTEM.json).

<!-- frontdoor-counts:start -->
Computed live from this repository on disk by [`engines/library/bin/siso-library-frontdoor.mjs`](engines/library/bin/siso-library-frontdoor.mjs).

| Dimension | On disk today |
|---|---|
| Verified active shards | **212** permissive shards (1 wired, 211 unwired, 0 licence-excluded, 0 cut) |
| Distilled reasoning bullets | **1,269** bullets across active permissive shards |
| Licence-checked reusable catalog modules | **1,081** entries across 10 curated source shelves (0 excluded) |
| Background shard references | **0** permissive references; **1,070** non-permissive or unlicensed background references counted separately and omitted by `siso-library-query` |
| Collections (shelves) | **25** shelves (22 held-here, 2 pointer, 1 template) |
| Offline engines | **11** engines: [arena](engines/arena/README.md), [atlas-check](engines/atlas-check/README.md), [books](engines/books/README.md), [clean-room-compiler](engines/clean-room-compiler/README.md), [declassified](engines/declassified), [god-questions](engines/god-questions/README.md), [library](engines/library/README.md), [people-graph](engines/people-graph/README.md), [ui-hub](engines/ui-hub/README.md), [verified-pages](engines/verified-pages/README.md), [vertical-atlas](engines/vertical-atlas/README.md) |
| Strict permissive licence allowlist | **7** allowed SPDX (`MIT`, `Apache-2.0`, `BSD-2-Clause`, `BSD-3-Clause`, `ISC`, `0BSD`, `CC0-1.0`); **1** reference-only (`MPL-2.0`) |

| Collection | State | Licence | Held on disk |
|---|---|---|---|
| [Architecture patterns](catalogs/architecture-patterns/README.md) | `held-here` | `MIT` | 15 active shards, 80 reasoning bullets |
| [AST & Code Gates](catalogs/ast-gates/README.md) | `held-here` | `MIT` | 6 licence-checked modules |
| [Books](catalogs/books/README.md) | `held-here` | `MIT` | 3 manifest schemas held here (index pointer in manifest) |
| [Compliance & Privacy OS](catalogs/compliance-privacy-os/README.md) | `held-here` | `MIT` | 40 entries (18 licence-checked repos, 10 standards/papers, 6 thinkers, 6 blueprints) |
| [Declassified Records](catalogs/declassified/README.md) | `held-here` | `MIT` | 94 records (36 collections, 58 sources, 53 official) |
| [DST, CI & Sandboxing](catalogs/dst-ci-sandbox/README.md) | `held-here` | `MIT` | 26 licence-checked modules |
| [FinOps & Money OS](catalogs/finops-money-os/README.md) | `held-here` | `MIT` | 47 entries (25 licence-checked repos, 10 standards/papers, 6 thinkers, 6 blueprints) |
| [Formal Verification](catalogs/formal-verif/README.md) | `held-here` | `MIT` | 10 licence-checked modules |
| [Frontier Open-Source Labs](catalogs/frontier-labs/README.md) | `held-here` | `MIT` | 230 licence-checked modules |
| [Frontier patterns](catalogs/frontier-patterns/README.md) | `held-here` | `MIT` | 174 active shards, 1,029 reasoning bullets |
| [Game Studio & Open-Source Games](catalogs/game-studio/README.md) | `held-here` | `MIT` | 185 licence-checked modules |
| [God Questions](catalogs/god-questions/README.md) | `held-here` | `MIT` | 809 questions (12 crown, 797 Tier 1 in 11 bundles; 5 Tier-2 pointers) |
| [Ideas](catalogs/ideas/README.md) | `template` | `MIT` | 0 entries (schema template only) |
| [Identity & Auth OS](catalogs/identity-auth-os/README.md) | `held-here` | `MIT` | 48 entries (26 licence-checked repos, 10 standards/papers, 6 thinkers, 6 blueprints) |
| [Merge & VCS](catalogs/merge-vcs/README.md) | `held-here` | `MIT` | 4 licence-checked modules |
| [Observability and SRE OS](catalogs/observability-sre-os/README.md) | `held-here` | `MIT` | 11 active shards, 75 reasoning bullets, 47 licence-checked modules |
| [Master OS coverage map](catalogs/os-coverage-map/README.md) | `held-here` | `MIT` | 13 operating systems (107 subdomains) |
| [People Graph](catalogs/people-graph/README.md) | `held-here` | `MIT` | 0 real people (schema & synthetic fixtures only: 9 DDL, 4 samples) |
| [Rust DB, Security & Media](catalogs/rust-db-media/README.md) | `held-here` | `MIT` | 12 licence-checked modules |
| [Global Security OS](catalogs/security-os/README.md) | `held-here` | `MIT` | 12 active shards, 85 reasoning bullets, 99 licence-checked modules |
| [Sit-On-Top Internet Data Atlas](catalogs/sit-on-top-atlas/README.md) | `held-here` | `MIT` | 462 licence-checked modules |
| [Software Hub](catalogs/software-hub/README.md) | `pointer` | `CC-BY-4.0` | 0 copied here (pointer only) |
| [UI Hub](catalogs/ui-hub/README.md) | `held-here` | `MIT` | 133 curated looks |
| [Vertical Market Atlas](catalogs/vertical-atlas/README.md) | `held-here` | `MIT` | 2 white-label catalogs (23 capabilities) |
| [World Graph](catalogs/world-graph/README.md) | `pointer` | `MIT` | 0 copied here (pointer only) |
<!-- frontdoor-counts:end -->

### CLI usage

You need Git and Python 3.11+ (plus Node.js 22+ for the front-door counter, licence split scanner, and UI Hub checks). Offline queries require no network access after cloning.

#### Search frontier and architecture shards (`siso-library-query`)

```bash
git clone https://github.com/siso-os/great-library && cd great-library

# Ranked offline search across frontier patterns and architecture contracts
engines/library/bin/siso-library-query \
  --pillar agent-os --tier '<=1' --status unwired \
  --query "prefix stability" --limit 5

# Machine-readable JSON output or full counts before the display limit
engines/library/bin/siso-library-query --stats --json
engines/library/bin/siso-library-query --pillar bedrock --tier 0 --markdown
```

`--permissive-only` is always enforced. The licence covers the linked shard; unlicensed or non-permissive background references are counted separately and omitted from copy output.

#### Search all shelves, pull pinned sources, and collect shards

```bash
# Offline full-library search, shelf listing, and SHA-pinned source intake recipe
python3 engines/library/library.py find how do agents avoid merge conflicts
python3 engines/library/library.py shelves
python3 engines/library/library.py pull <owner/repo>

# Inspect unwired frontier proposals or collect/distill new shard batches
engines/library/bin/siso-shard-collect query --shards catalogs/frontier-patterns/shards --pillar agent-os --unwired

# Refresh or verify the live README counts and relative dead-link gate
node engines/library/bin/siso-library-frontdoor.mjs --write
node engines/library/bin/siso-library-frontdoor.mjs --check

# Query, rank, track usage telemetry, validate, or merge-import canonical God Questions
python3 engines/god-questions/gq.py next --pillar bedrock --json
python3 engines/god-questions/gq.py query --domain architecture --q "monorepo" --limit 5
python3 engines/god-questions/gq.py record-ask GQ-B07-001 --waiting-delta 1 --set-status testing
python3 engines/god-questions/gq.py validate --check-sources
```

Additional offline tools in this repository:

- Browse [unwired frontier proposals by tier](catalogs/frontier-patterns/backlog.md) or [architecture contracts](catalogs/architecture-patterns/README.md).
- Compile an [offline industry atlas](engines/vertical-atlas/README.md) and rank reusable tools with `python3 engines/vertical-atlas/ask.py top-copy`.
- [Verify verbatim quotations](engines/verified-pages/README.md) offline against saved source text with `python3 engines/verified-pages/verify.py report.json --out report.html`.
- Inspect the [offline search engine](engines/library/library.py) and [UI Hub compiler](engines/ui-hub/README.md).

## What it beats and how licence hygiene works

### What it beats (and where not to use it)

- **Deterministic offline lookup vs ad-hoc web search:** queries run locally against tracked files and return exact file paths, shard IDs, and pinned provenance in [`SOURCES.json`](SOURCES.json) rather than drifting web snippets with missing licences.
- **Live counts from disk vs stale documentation:** [`siso-library-frontdoor.mjs`](engines/library/bin/siso-library-frontdoor.mjs) and [`emit_site_facts.py`](engines/library/emit_site_facts.py) compute counts directly from tracked files and fail CI if the README, `site-facts.json`, or relative links drift.
- **Opt-in by design:** query the library when your task touches a shelf it covers; do not force unrelated tasks through a mandatory pre-read.

### Strict permissive licence hygiene

- **Copy/reuse allowlist ([`schemas/licence-allowlist.json`](schemas/licence-allowlist.json)):** only strict permissive SPDX licences (`MIT`, `Apache-2.0`, `BSD-2-Clause`, `BSD-3-Clause`, `ISC`, `0BSD`, `CC0-1.0`) may live as copyable or client-promotable material in this repository.
- **Reference-only and copyleft exclusion:** weak-copyleft (`MPL-2.0`), copyleft (`GPL`, `AGPL`, `LGPL`), source-available (`BUSL`, `FSL`, `SSPL`), and `CC-BY-4.0` are excluded from client promotion and kept pointer-only (for example, [`catalogs/software-hub`](catalogs/software-hub/README.md) is pointer-only under `CC-BY-4.0`).
- **Background references never inherit a shard's licence:** [`siso-library-query`](engines/library/bin/siso-library-query) always enforces the allowlist on both shards and their background references, omitting unverified or non-permissive references from reusable output and counting them separately.
- **Workspace split scanning & privacy fence:** [`engines/library/license_split_scan.mjs`](engines/library/license_split_scan.mjs) audits workspace imports so permissive packages never import copyleft packages. [`engines/library/check.py`](engines/library/check.py) fails closed on home paths, private network addresses, emails, phone numbers, secrets, symlinks, and unlisted files. The [`people-graph`](catalogs/people-graph/README.md) shelf holds schema, engine, and synthetic fixtures only — zero real people.

## Where it sits

| Part | Its job | Runs in a client's business? |
|---|---|---|
| [Bedrock](https://github.com/siso-os/siso-ecosystem) | Checks that stop known mistakes | When building and verifying |
| [Agency OS](https://business-os.sisolabs.space) | The software a business runs on | Yes |
| [Agent OS](https://github.com/siso-os/agent-os) | The agents that build it | Never |
| **Great Library** | What they read while building | Never |

The architectural boundary is recorded in [ADR-0001](docs/decisions/ADR-0001-great-library-boundary.md) and enforced by [`layers.json`](layers.json) (`ships_to_clients: false`). Switch this library off and every client business keeps running.

## Checks and benchmarks

Every check below runs offline against the repository on disk:

| Gate | What it proves | Command |
|---|---|---|
| Front-door counts & relative links | Every README count matches disk and every relative link resolves | `node engines/library/bin/siso-library-frontdoor.mjs --check` |
| Repository rules & privacy fence | Layout, layer order, strict permissive licences, sources, entries, privacy, and Markdown links | `python3 engines/library/check.py` |
| Planted-fault library test suite | Checks catch planted licence, count, link, privacy, and shard faults | `python3 -B engines/library/run_tests.py` |
| Discovery benchmark ([spec](schemas/discovery-benchmark.json), [receipt](docs/receipts/library-bench.json)) | Newcomer questions resolve offline within the token budget | `python3 engines/library/library.py bench` |
| Arena benchmark ([suite](arena/great-library-vs-web.json), [receipt](docs/receipts/great-library-arena.json)) | 50 engineering queries + 15 copyleft/unlicensed traps at 100% trap rejection and `<100ms` p95 offline latency | `node engines/arena/run_arena.mjs --check` |
| Clean-Room Knowledge Pack compiler ([docs](engines/clean-room-compiler/README.md)) | Licence-audited, source-cited `siso.knowledge-pack/1` bundles with fail-closed privacy & citation gates | `python3 engines/clean-room-compiler/compile_pack.py --check` |
| Canonical God Questions index ([docs](engines/god-questions/README.md)) | Strict schema, duplicate-ID, falsifiable-test, privacy, and zero-dropped-record validation across all 845 unified records (including absorbed Bedrock Moonshot & Stratum-06 questions) | `python3 engines/god-questions/gq.py validate --check-sources` |
| Cross-index discovery & Bedrock migration ([audit](docs/MIGRATION-FROM-BEDROCK.md)) | Unified `search` / `brief` across OSS catalogs, People Graph, World Graph, and open God Questions (with optional `--record-ask`) plus FABLE-2 calibration and 3-arm ablation gates | `python3 engines/library/library.py search "people graph" --json` |
| Site facts & inspection seals | `AGENTS.md`, `ECOSYSTEM.json`, `site-facts.json`, and benchmark receipt agree with each other on every PR, and match tracked inputs byte for byte on `release/*` | `python3 engines/library/emit_site_facts.py --check-tree` (strict: `--check`) |
| Static catalogue page | [`web/index.html`](web/index.html) matches shelf manifests | `python3 web/build.py --check` |
| UI Hub compiler & planted-bug gates | MIT-only promotion compiler and workspace licence split tests pass | `cd engines/ui-hub && npm ci && npm run verify` |

Every PR also runs [Bedrock v3.51.3](https://github.com/siso-os/siso-ecosystem/tree/653959280f5f5dfb337e0093ae900f96ca97155a/packages/wiring-gate) on every tracked `*.shard.json` and checks the [release pins](wiring-gate.config.json). To reproduce that job locally with Node 22.18 or later, check out that revision beside this repository as `../bedrock` and run `node ../bedrock/bin/siso-ci.ts run --clock pr` here.

Code and schemas are [MIT](LICENSE). Product names in the UI Hub looks belong to their owners, who have not endorsed this ([notice](catalogs/ui-hub/NOTICE)).
**SISO®** and **SISO Labs®** are trademarks of SISO Labs.
