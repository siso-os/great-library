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

<p align="center"><strong>An index of what the world already knows, distilled into what it takes to run a business.</strong></p>

<p align="center">
  <a href="https://library.sisolabs.space"><strong>Library site</strong></a> ·
  <a href="#start-in-one-minute">Start</a> ·
  <a href="#what-is-inside">What is inside</a> ·
  <a href="#goal-and-benchmarks">Benchmarks</a> ·
  <a href="https://ui.sisolabs.space">UI Hub</a> ·
  <a href="https://www.sisolabs.space">SISO Labs</a>
</p>

<p align="center">
  <a href="https://github.com/siso-os/great-library/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/siso-os/great-library/ci.yml?branch=main&label=CI&style=flat-square" alt="CI status"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/licence-MIT-111110?style=flat-square" alt="MIT licence"></a>
</p>

<!-- video: the two-minute tour of the Library goes here -->

## Why it exists

Most software problems are already solved somewhere. The answer sits in a library nobody opened, a talk nobody watched or a book nobody read.
An agent that does not look first builds it again, and worse.

**The aim:** every component library, every piece of software, every repository, every public dataset, every book and every trade on Earth,
indexed, judged and ready to use. We are not there. The table below says how far we are.

## What is inside

Each row is a collection, with the count its source gave on the date shown.

<!-- holdings:start -->
Counted 2026-12-28 by `engines/library/holdings.py` in [Great Library](https://github.com/siso-os/great-library).

| Collection | What it answers | Held today |
|---|---|---|
| [Screen parts](https://ui.sisolabs.space/browse) | Which component to take, with its licence and install line | 121,160 parts seen from 1,895 libraries. 85,938 install today |
| [Design looks](https://github.com/siso-os/great-library/blob/main/catalogs/ui-hub/looks.json) | How well-known products set colour, corners and type | 133 looks |
| [Software, paid and free](https://software.sisolabs.space/) | What can replace a paid product, and what you lose | 87,475 paid products, 74,186 open source projects, 5,747 compared one by one |
| [Jobs software does](https://software.sisolabs.space/jobs) | What each kind of software is for | 356 jobs |
| [GitHub projects](https://library.sisolabs.space/repos/) | Who has already built it | 3,363,261 with 10 stars or more. 23,778 rated |
| [Companies](https://companies.sisolabs.space/) | Who exists and who owns whom | 9,044,635 companies, 560,694 ownership links |
| [Public indexes of the world](https://library.sisolabs.space/indexes/) | Where the world keeps its lists | 13,993 public lists found. 72 rows of our own lists |
| [World Graph data map](https://library.sisolabs.space/data/) | Which public dataset answers a question | 125 data sources mapped |
| [Books](https://github.com/siso-os/great-library/tree/main/catalogs/books) | Who wrote what, and where the text is | 79,071 public-domain books indexed, 77,540 with full text |
| [Book graph](https://github.com/siso-os/great-library/tree/main/catalogs/books) | How books, authors and ideas connect | Planned. Not built yet |
| [Engineers' and founders' talks](https://source.sisolabs.space/) | What they said, linked to the second | 1,767 talks read into 127,336 quoted points |
| [Lauren Tan's talks](https://source.sisolabs.space/p/poteto/) | How to run large teams of coding agents | 12 talks, 1,125 points |
| [Industries studied](https://library.sisolabs.space/industries/) | How a trade works and where software is missing | 29 industries. A full workflow exists for only some |
| [AI models](https://models.sisolabs.space/) | Which model to buy and at what price | 1,446 models tested, 735 priced |
| [Agent tools and lessons](https://agents.sisolabs.space/) | What works when agents do the work | 156 tools judged, 62 answers |
| [Bedrock's scars](https://github.com/siso-os/siso-ecosystem/blob/ad465b4251ffade4479137c6e82e5ca28a39e340/SCARS.json) | Mistakes already made, each turned into a lesson | 45 scars, 27 enforced rules |
| [Architecture patterns](https://github.com/siso-os/great-library/tree/main/catalogs/architecture-patterns) | Which contract to use and how to test it | 15 patterns |
| [Frontier patterns](https://github.com/siso-os/great-library/tree/main/catalogs/frontier-patterns) | Which proposals to test across the four pillars | 174 shards |
| [God Questions](https://github.com/siso-os/great-library/tree/main/catalogs/god-questions) | What is still unsolved in engineering | 809 questions |
| [Frontier lab code](https://github.com/siso-os/great-library/tree/main/catalogs/frontier-labs) | What the best labs have published | 219 repositories |
| [Sit-on-top sources](https://github.com/siso-os/great-library/tree/main/catalogs/sit-on-top-atlas) | What to build on instead of rebuilding | 462 permissive sources |
| [Security holes](https://radar.sisolabs.space/) | Which holes are being used now | 1,821 exploited holes listed |
| [Languages and toolchains](https://languages.sisolabs.space/) | What to write it in | 5,865 languages, 421 frameworks and toolchains |
<!-- holdings:end -->

## The knowledge behind this

How we treat every collection:

1. **Look at all of it.** Count what exists outside, and keep the address.
2. **Hold what we can.** Index it, with its licence and its source.
3. **Pick.** Rate it, try it and say what we would take and why.

Some sources we only point at. A pointer is not a copy, and this repository holds fewer records than the sites it links to.
[`site-facts.json`](site-facts.json) counts what is in git.

## Start in one minute

You need Git and Python 3.11 or newer. No packages, no network after the clone.

```bash
git clone https://github.com/siso-os/great-library && cd great-library
python3 engines/library/library.py find how do agents avoid merge conflicts
python3 engines/library/library.py shelves
python3 engines/library/library.py pull <owner/repo>   # a pinned, licence-checked way to take one
```

Search frontier and architecture patterns with `engines/library/bin/siso-library-query --pillar agent-os --tier '<=1' --status unwired --query "prefix stability" --limit 5 --json`.
Use `--markdown` (default) for a table or `--stats` for counts before the limit. `--permissive-only` is always on. The licence covers the linked shard. Unlicensed background references are counted separately and omitted.

Reading is opt-in. In our blinded test, forcing an agent to search the library first lost 4 to 12 against no library and used 19% more tokens.
Ask it when it covers your subject.

For offline market research, [compile an industry atlas](engines/vertical-atlas/README.md) from five JSONL tables
and run `python3 engines/vertical-atlas/ask.py top-copy` to rank reusable tools.
[Verify quotations](engines/verified-pages/README.md) against saved text with
`python3 engines/verified-pages/verify.py report.json --out report.html`. The report is written only when every excerpt matches.

## Goal and benchmarks

**Goal:** the first place a person or an agent looks, because it is faster and more often right than a web search.

| Benchmark | The bar | Measure it |
|---|---|---|
| A newcomer's 22 questions are answered offline ([receipt](docs/receipts/library-bench.json)) | at least 21 of 22, each within 15,000 tokens | `python3 engines/library/library.py bench` |
| Published figures match the files | no drift | `python3 engines/library/emit_site_facts.py --check` |
| Only permissive licences can be copied into client work ([list](schemas/licence-allowlist.json)) | no exceptions | `python3 engines/library/check.py` |
| Every link on this page opens | no dead link | `python3 engines/library/holdings.py --check README.md` |
| Counts on this page are fresh | rewritten from the sources | `python3 engines/library/holdings.py --write README.md` |
| UI Hub compiler and its planted-bug tests | all pass | `cd engines/ui-hub && npm ci && npm run verify` |

## The shelves in this repository

| Shelf | What is here |
|---|---|
| [God Questions](catalogs/god-questions/README.md) | The open engineering questions |
| [UI Hub](catalogs/ui-hub/README.md) | Design looks and the [compiler](engines/ui-hub/README.md). A catalogue: nothing here ships raw to a client |
| [Books](catalogs/books/README.md) | The indexing method, schemas and reading lists. [The engine](engines/books/README.md) |
| [Declassified records](catalogs/declassified/README.md) | Where the published files are, with who holds them |
| [World Graph](catalogs/world-graph/README.md) | The manifest format for a public dataset |
| [Software Hub](catalogs/software-hub/README.md) | A pinned pointer to the list of free replacements |
| [Frontier labs](catalogs/frontier-labs/README.md) | Code the leading labs published |
| [Sit-on-top atlas](catalogs/sit-on-top-atlas/README.md) | Sources to build on |
| [Ideas](catalogs/ideas/README.md) | A proposal format that says how the idea could be proved wrong |
| [Architecture patterns](catalogs/architecture-patterns/README.md) | Search design contracts, check catalog growth and scan workspace licence boundaries |
| [Frontier patterns](catalogs/frontier-patterns/README.md) | Review [unwired proposals by tier](catalogs/frontier-patterns/backlog.md) or run `engines/library/bin/siso-shard-collect query --shards catalogs/frontier-patterns/shards --pillar agent-os --unwired` |
| [AST gates](catalogs/ast-gates/README.md), [Simulation testing](catalogs/dst-ci-sandbox/README.md), [Formal verification](catalogs/formal-verif/README.md), [Merge and version control](catalogs/merge-vcs/README.md), [Rust databases and media](catalogs/rust-db-media/README.md) | Short shelves of picked engineering sources |

The offline search is [`engines/library`](engines/library/library.py).

## Where it sits

| Part | Its job | Runs in a client's business? |
|---|---|---|
| [Bedrock](https://github.com/siso-os/siso-ecosystem) | Checks that stop known mistakes | When building and verifying |
| [Agency OS](https://business-os.sisolabs.space) | The software a business runs on | Yes |
| [Agent OS](https://github.com/siso-os/agent-os) | The agents that build it | Never |
| **Great Library** | What they read while building | Never |

The boundary is [ADR-0001](docs/decisions/ADR-0001-great-library-boundary.md). Switch this library off and every client business keeps running.

## Licence and checks

- **Copy rule:** only `MIT`, `Apache-2.0`, `BSD-2-Clause`, `BSD-3-Clause`, `ISC`, `0BSD` and `CC0-1.0` may be copied into client work. Everything else stays a pointer.
- **No private data:** [`check.py`](engines/library/check.py) fails on home paths, private addresses, emails, phone numbers, secrets and unlisted files. [`SOURCES.json`](SOURCES.json) pins where each thing came from.

```bash
python3 engines/library/check.py
python3 -m unittest discover -s engines/library/tests
python3 -m unittest discover -s engines -p 'test_*.py'
```

Every PR runs [Bedrock v3.43.0](https://github.com/siso-os/siso-ecosystem/tree/ad465b4251ffade4479137c6e82e5ca28a39e340/packages/wiring-gate) on every tracked `*.shard.json` and checks the [release pins](wiring-gate.config.json). To reproduce the job with Node 22.18 or later, check out that revision beside this repository as `../bedrock` and run `node ../bedrock/bin/siso-ci.ts run --clock pr` here. Stage new shards first.

Code and schemas are [MIT](LICENSE). Product names in the UI Hub looks belong to their owners, who have not endorsed this ([notice](catalogs/ui-hub/NOTICE)).
**SISO®** and **SISO Labs®** are trademarks of SISO Labs.
