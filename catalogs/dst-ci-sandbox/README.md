# DST, CI & Sandboxing

Pinned open-source pointers for syscall filtering, eBPF, deterministic testing, mutation testing, fast linking, cross-building, and dependency auditing.

Every entry in [`entries.json`](entries.json) is pinned from live GitHub metadata on 2026-12-27 and filtered to strict permissive licences (`MIT`, `Apache-2.0`, `BSD-2-Clause`, `BSD-3-Clause`, `ISC`).

| Repository | Default branch | Licence | Commit | Summary |
|---|---|---|---|---|
| [rust-vmm/seccompiler](https://github.com/rust-vmm/seccompiler) | `main` | `Apache-2.0 OR BSD-3-Clause` | `c05f20798917` | Rust library for compiling high-level syscall filters into Linux seccomp-bpf programs; use it as a reference for seccomp-bpf jailing, noting this standalone repository is archived and active code moved to the rust-vmm monorepo. |
| [aya-rs/aya](https://github.com/aya-rs/aya) | `main` | `MIT OR Apache-2.0` | `a71aed620f5c` | Pure-Rust eBPF library and toolchain for writing, loading, and attaching kernel programs; use it when building Linux observability, tracing, or syscall-policy enforcement tools without relying on libbpf. |
| [tokio-rs/turmoil](https://github.com/tokio-rs/turmoil) | `main` | `MIT` | `5388c6a008a2` | Deterministic network simulation harness for async Rust distributed systems built on Tokio; use it when reproducing partitions, latency, and reorder bugs reliably under seeded runs in CI. |
| [awslabs/shuttle](https://github.com/awslabs/shuttle) | `main` | `Apache-2.0` | `401a2b833058` | Randomized concurrency testing library for Rust that replaces sync primitives to explore thread interleavings; use it when finding deadlocks and race conditions deterministically without flaky stress loops. |
| [nextest-rs/nextest](https://github.com/nextest-rs/nextest) | `main` | `MIT OR Apache-2.0` | `b24dbd1a9503` | Parallel test runner for Rust with per-test process isolation, retries, and clean reporting; use it when replacing cargo test in CI to speed up runs and eliminate cross-test state leaks. |
| [wild-linker/wild](https://github.com/wild-linker/wild) | `main` | `MIT OR Apache-2.0` | `bd4f633527fc` | Fast incremental linker for Linux and WebAssembly written in Rust; use it when edit-compile-link loops in large Rust or C/C++ builds are dominated by linking time. |
| [rust-cross/cargo-zigbuild](https://github.com/rust-cross/cargo-zigbuild) | `main` | `MIT` | `2d7628f79c96` | Cargo subcommand that uses Zig as a C linker to cross-compile Rust crates for target glibc versions; use it when building portable Linux or cross-platform binaries from a single CI host. |
| [axodotdev/cargo-dist](https://github.com/axodotdev/cargo-dist) | `main` | `MIT OR Apache-2.0` | `96b686daf95e` | Release packaging and installer generator for Rust CLI binaries and libraries; use it when automating multi-platform archives, checksums, and install scripts from Cargo metadata. |
| [sourcefrog/cargo-mutants](https://github.com/sourcefrog/cargo-mutants) | `main` | `MIT` | `a7a932249b05` | Mutation testing tool for Rust that injects small faults and checks whether tests fail; use it when measuring whether CI tests actually catch behavioral regressions beyond line coverage. |
| [j178/prek](https://github.com/j178/prek) | `main` | `MIT` | `cb03e4674ea7` | Fast Rust reimplementation of pre-commit for running Git hooks with drop-in configuration support; use it when hook setup or execution latency slows down local commits and CI checks. |
| [EmbarkStudios/cargo-deny](https://github.com/EmbarkStudios/cargo-deny) | `main` | `MIT OR Apache-2.0` | `20320c6fdfe3` | Cargo plugin that audits dependency graphs for licences, advisories, bans, and duplicate crates; use it when enforcing SPDX allowlists and supply-chain policy gates in Rust CI. |
