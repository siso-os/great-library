# ADR-0001. The Great Library is a build-time shelf

Date: 2026-12-26 · Status: accepted

## The decision

The Great Library is read while building. A client's production system never needs it at runtime. It mirrors SISO's ADR-0031, which places
everything SISO makes in one of four domains: Bedrock, Agency OS, Agent OS and the Great Library.

**The test:** switch the library off. If only a search, a pick or an idea gets worse, the thing belongs here. If a client's business stops, it
does not.

## What follows

1. **No runtime calls.** A product may copy a cleared entry in while it is being built. It may not load anything from here when it runs. Every
   shelf says `ships_to_clients: false`.
2. **The UI Hub is not the UI kit.** Looks collected from the outside world live here. Components that ship belong to Agency OS.
3. **The licence fence.** Ship-ready files here are strict permissive SPDX only: MIT, Apache-2.0, BSD-2-Clause, BSD-3-Clause, ISC, 0BSD or
   CC0-1.0. Weak-copyleft licences such as MPL-2.0 live under `reference_only_spdx` and are hard-rejected for client promotion. Everything else is
   a pointer.
4. **The privacy fence.** This repository is public and git remembers. Records about real private people, tenants or clients never enter it. When
   a file is in doubt it is held out, and `SOURCES.json` says so.
5. **Pointers over copies.** Bedrock owns the live registry of Tier 2 questions, so this repository links to a fixed commit of it.

## Why

A public repository gives everyone the same shelf. A runtime dependency on it would let a bad entry, or an outage, reach a client's customers.

## What would change this

A client product that must read live public data at runtime. It would get its own service with its own promises, not this repository.
