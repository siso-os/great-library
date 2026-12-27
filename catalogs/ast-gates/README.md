# AST & Code Gates

Pinned open-source pointers for static AST gates, structural linting, incremental analyzers, and explicit capability-gated modules.

Every entry in [`entries.json`](entries.json) is pinned from live GitHub metadata on 2026-12-27 and filtered to strict permissive licences (`MIT`, `Apache-2.0`, `BSD-2-Clause`, `BSD-3-Clause`, `ISC`).

| Repository | Default branch | Licence | Commit | Summary |
|---|---|---|---|---|
| [oxc-project/oxc](https://github.com/oxc-project/oxc) | `main` | `MIT` | `78c61d44548f` | High-performance Rust suite of JavaScript and TypeScript parsers, linters, transformers, and resolvers; use it when building fast static checks or AST gates over JS/TS repositories. |
| [biomejs/gritql](https://github.com/biomejs/gritql) | `main` | `MIT` | `b9e923aa431c` | Declarative query language and engine for searching, linting, and rewriting source code by syntax pattern; use it when enforcing structural rules or codemods across multiple languages without writing custom AST visitors. |
| [salsa-rs/salsa](https://github.com/salsa-rs/salsa) | `master` | `MIT OR Apache-2.0` | `9c5986a9c2eb` | Incremental, on-demand query computation framework in Rust modeled on compiler query systems; use it when building analyzers, linters, or language servers that must recompute only affected results after edits. |
| [anomalyco/blood](https://github.com/anomalyco/blood) | `dev` | `MIT` | `542dbe747edc` | Pre-alpha systems programming language with explicit effect and capability declarations; use it when experimenting with compile-time capability gating and native compilation, noting breaking changes before 1.0. |
| [build-on-blood/blood-cages](https://github.com/build-on-blood/blood-cages) | `main` | `MIT` | `f64adea4efe3` | Small pure Blood security and policy checks with empty capabilities exported as C ABI shared libraries; use it when isolating stateless input validation or spend-cap checks behind a zero-capability boundary. |
| [build-on-blood/blood-factory](https://github.com/build-on-blood/blood-factory) | `main` | `MIT` | `97bdb107eb08` | Starter build pipeline turning declarative capability specs into compile-gated, reproducible, tested Blood artifacts; use it when packaging Blood modules under explicit allowed-effect rules. |
