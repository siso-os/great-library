# Formal Verification

Pinned open-source pointers for theorem provers, bounded model checkers, differential spec testing, and SAT solving.

Every entry in [`entries.json`](entries.json) is pinned from live GitHub metadata on 2026-12-27 and filtered to strict permissive licences (`MIT`, `Apache-2.0`, `BSD-2-Clause`, `BSD-3-Clause`, `ISC`).

| Repository | Default branch | Licence | Commit | Summary |
|---|---|---|---|---|
| [rattle-foundation/rattle](https://github.com/rattle-foundation/rattle) | `main` | `Apache-2.0` | `6e5902018c4f` | Rust-like systems language with an integrated proof assistant that checks code against attached contracts; use it when you want compiled code backed by machine-checked functional proofs. |
| [Krshs90/rattle-guard](https://github.com/Krshs90/rattle-guard) | `main` | `MIT` | `8d59a82dbd9a` | Static contract auditor for Rattle that checks whether contracts are strong enough to reject wrong implementations; use it when guarding against vacuous or weak proofs during review or CI. |
| [leanprover/lean4](https://github.com/leanprover/lean4) | `master` | `Apache-2.0` | `10a199ed5bdc` | Dependently typed functional language and interactive theorem prover; use it when formalizing specifications, protocols, or mathematical invariants that require full proof checking. |
| [model-checking/kani](https://github.com/model-checking/kani) | `main` | `MIT OR Apache-2.0` | `25d30eb6adb3` | Bit-precise bounded model checker for Rust built on CBMC; use it when verifying safety properties, panics, and unsafe invariants over all inputs up to a bound. |
| [camshaft/bolero](https://github.com/camshaft/bolero) | `master` | `MIT` | `968b6b3510ac` | Unified property-testing, fuzzing, and bounded model-checking harness front-end for Rust; use it when you want one test target runnable under proptest, libFuzzer, or Kani. |
| [cedar-policy/cedar-spec](https://github.com/cedar-policy/cedar-spec) | `main` | `Apache-2.0` | `031ba9512ee8` | Formal definitional model of the Cedar authorization language with differential randomized testing utilities; use it when specifying policy semantics or checking an evaluator against a reference spec. |
| [arminbiere/cadical](https://github.com/arminbiere/cadical) | `master` | `MIT` | `601d873c26b9` | Simplified CDCL SAT solver in C++ with incremental solving and proof logging; use it when embedding Boolean satisfiability solving inside verifiers, synthesizers, or constraint checkers. |
| [komplexkonjugat/blood-oath](https://github.com/komplexkonjugat/blood-oath) | `main` | `MIT` | `695f1aa7809b` | Experimental proof layer for Blood that keeps a reviewed specification guarantee attached to optimized Blood IR; use it when exploring proof-carrying optimization inside the Blood toolchain. |
