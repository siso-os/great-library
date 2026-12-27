# Merge & VCS

Pinned open-source pointers for entity-level merging, Git-compatible version control, and structural or high-performance diffing.

Every entry in [`entries.json`](entries.json) is pinned from live GitHub metadata on 2026-12-27 and filtered to strict permissive licences (`MIT`, `Apache-2.0`, `BSD-2-Clause`, `BSD-3-Clause`, `ISC`).

| Repository | Default branch | Licence | Commit | Summary |
|---|---|---|---|---|
| [Ataraxy-Labs/weave](https://github.com/Ataraxy-Labs/weave) | `main` | `MIT OR Apache-2.0` | `8542cc4fec01` | Entity-level Git merge driver that reduces false conflicts when parallel edits touch the same file; use it when line-based three-way merges collide across independent branches. |
| [jj-vcs/jj](https://github.com/jj-vcs/jj) | `main` | `Apache-2.0` | `2fb9383f75ef` | Git-compatible distributed version control system with first-class conflicts and an undoable operation log; use it when you want stacked changes and safer rebases on top of existing Git repositories. |
| [Wilfred/difftastic](https://github.com/Wilfred/difftastic) | `master` | `MIT` | `b1c45a0af5a2` | Syntax-aware structural diff tool that compares files by parsed tree instead of lines; use it when reviewing refactors where formatting or indentation noise hides logic changes. |
| [pascalkuthe/imara-diff](https://github.com/pascalkuthe/imara-diff) | `master` | `Apache-2.0` | `f02e46a737c4` | Fast Rust diff library implementing Histogram and Myers algorithms with bounded worst-case behavior; use it when embedding diff computation in tools or Git utilities that must stay predictable on large files. |
