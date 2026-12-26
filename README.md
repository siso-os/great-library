# The Great Library

A public shelf of things worth looking up before you build: hard questions, design looks, books, government records and the shape of a people graph.
Read it while you build. Nothing you ship ever needs it.

## Look something up

```bash
git clone https://github.com/siso-os/great-library && cd great-library
python3 engines/library/library.py shelves
python3 engines/library/library.py find how do agents avoid merge conflicts
```

It needs Python 3.11 or newer and nothing else. It never uses the internet.

## The shelves

| Shelf | What is on it | Held here? |
|---|---|---|
| [God Questions](catalogs/god-questions/README.md) | 809 open questions about building software with AI | Yes |
| [UI Hub](catalogs/ui-hub/README.md) | Colours, corners and type in the style of well-known products. For looking, not for shipping | Yes |
| [Software Hub](catalogs/software-hub/README.md) | Paid software and the open source that does its job | A link: its licence keeps it in its own repository |
| [Books](catalogs/books/README.md) | How to index 79,071 public-domain books | The method. The databases are downloads |
| [Declassified Records](catalogs/declassified/README.md) | Where government records live, and how to read them | Yes |
| [People Graph](catalogs/people-graph/README.md) | The schema for a graph of people who made things | The schema. No people |
| [World Graph](catalogs/world-graph/README.md) | Public datasets, read where they already live | A link and the format |
| [Ideas](catalogs/ideas/README.md) | The form an idea fills in before it is published | The form. No ideas yet |

## The rules

- **Build time only.** A client's system must keep running with this library switched off. [Why](docs/decisions/ADR-0001-great-library-boundary.md).
- **Licence fence.** Only MIT, Apache-2.0, BSD, ISC, MPL-2.0 and CC0-1.0 files live here. Anything else is a link.
- **No private people, no secrets.** The checks fail on home paths, private addresses, emails, phone numbers and keys.
- **Every file has a source.** [SOURCES.json](SOURCES.json) gives the repository, the exact commit, what we changed and what we left out.

## How it is laid out

`schemas/` → `catalogs/` → `engines/` → `web/`. A folder may use the ones before it, never the ones after ([layers.json](layers.json)).
`docs/` holds decisions. `_archive/` holds retired work, and nothing may import it.

## Check it

```bash
python3 engines/library/check.py
python3 engines/library/library.py bench
```

The second asks 20 questions as a newcomer would. At least 19 answers must be reachable within 15,000 tokens. It measures the path to the
answer. It does not run a model.

Part of [SISO Labs](https://github.com/siso-os). Code is [MIT](LICENSE).
