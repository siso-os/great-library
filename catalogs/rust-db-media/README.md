# Rust DB, Security & Media

Pinned open-source pointers for SQL parsing, connection pooling, secret validation, streaming media, perceptual metrics, zero-copy archives, and SIMD JSON.

Every entry in [`entries.json`](entries.json) is pinned from live GitHub metadata on 2026-12-27 and filtered to strict permissive licences (`MIT`, `Apache-2.0`, `BSD-2-Clause`, `BSD-3-Clause`, `ISC`).

| Repository | Default branch | Licence | Commit | Summary |
|---|---|---|---|---|
| [pganalyze/pg_query.rs](https://github.com/pganalyze/pg_query.rs) | `main` | `MIT` | `706ca5bf89df` | Rust bindings to PostgreSQL's own SQL parser for parsing, deparsing, and normalizing queries; use it when you need exact Postgres grammar fidelity rather than an approximate dialect parser. |
| [apache/datafusion-sqlparser-rs](https://github.com/apache/datafusion-sqlparser-rs) | `main` | `Apache-2.0` | `0238f5fe6215` | Extensible pure-Rust SQL lexer and parser covering multiple SQL dialects; use it when analyzing or transforming SQL without linking C libraries or requiring strict Postgres-only parsing. |
| [postgresml/pgcat](https://github.com/postgresml/pgcat) | `main` | `MIT` | `5b038813eb14` | PostgreSQL connection pooler in Rust with sharding, read-write load balancing, and failover; use it when scaling client connections or routing queries across Postgres replicas and shards. |
| [mongodb/kingfisher](https://github.com/mongodb/kingfisher) | `main` | `Apache-2.0` | `4377c08f1f8d` | Secret scanner in Rust that detects leaked credentials, validates them, and maps blast radius; use it when gating repositories and artifacts for live secret exposure with CLI or embedded bindings. |
| [algesten/str0m](https://github.com/algesten/str0m) | `main` | `MIT OR Apache-2.0` | `83e8d745fac1` | Sans-I/O WebRTC implementation in Rust that separates protocol state from sockets and timers; use it when embedding WebRTC into a custom runtime, server loop, or deterministic simulation. |
| [harlanc/xiu](https://github.com/harlanc/xiu) | `master` | `MIT` | `5f54c78532f3` | Pure-Rust live media server supporting RTMP, RTSP, SRT, WebRTC, HLS, HTTP-FLV, and Media-over-QUIC; use it when ingesting or relaying live streams across protocols with a single binary. |
| [imazen/fast-ssim2](https://github.com/imazen/fast-ssim2) | `main` | `BSD-2-Clause` | `f69929e751c6` | Rust implementation of the SSIMULACRA2 perceptual image quality metric; use it when scoring compression quality or detecting visual regressions in image and media pipelines. |
| [rkyv/rkyv](https://github.com/rkyv/rkyv) | `main` | `MIT` | `d963abc24301` | Zero-copy deserialization framework for Rust that reads archived byte buffers in place; use it when startup latency or allocation overhead makes parsing large structured caches too expensive. |
| [cloudwego/sonic-rs](https://github.com/cloudwego/sonic-rs) | `main` | `Apache-2.0` | `b7a54be58ad8` | SIMD-accelerated JSON serialization and parsing library for Rust; use it when JSON throughput or lazy field extraction is a measured bottleneck on x86_64 or aarch64 targets. |
