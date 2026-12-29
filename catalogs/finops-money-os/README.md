# FinOps & Money OS

Global research shelf for **FinOps & Money OS** (`catalogs/finops-money-os/`). Holds authoritative financial/FinOps standards, foundational ledger papers, **100% SPDX-verified permissive OSS engines**, public practitioners, and production engineering blueprints.

- **Licence**: `MIT` (strictly enforces [`schemas/licence-allowlist.json`](../../schemas/licence-allowlist.json))
- **ADR-0031 Domains**: `bedrock` (FinOps shift-left CI gates, OpenCost/Infracost/Karpenter/Cloud Custodian, zero-egress architecture, exact money harnesses), `agency-os` (TigerBeetle/Formance/Blnk double-entry ledgers, idempotent payments, UBL/Peppol e-invoicing, Dinero/Decimal arithmetic), `agent-os` (OpenMeter real-time token/quota metering & cost-per-accepted-change budgets)
- **Machine Index**: [`index.json`](index.json) (43 entries: 10 standards/papers, 21 permissive OSS repos, 6 public thinkers, 6 engineering blueprints)

## 1. Standards & Foundational Papers

| ID | Standard / Paper | Focus |
|---|---|---|
| `fmo-std-finops-focus` | FinOps Foundation FOCUS v1.0/v1.1 | Normalized multi-cloud billing & effective-cost schema (spec reference only) |
| `fmo-paper-tigerbeetle-architecture` | TigerBeetle Architecture | 128-byte accounts/transfers, strict double-entry OLTP, VOPR DST |
| `fmo-paper-stripe-idempotency-ledger` | Stripe Idempotency & Ledger | Atomic idempotency keys, recovery points, append-only postings |
| `fmo-std-formance-numscript` | Formance Numscript DSL | Declarative multi-leg splits, escrow holds, value-conservation checks |
| `fmo-std-ubl-peppol-en16931` | OASIS UBL & Peppol BIS 3.0 (EN 16931) | Structured global/EU e-invoicing and Schematron tax validation |
| `fmo-std-iso-20022` | ISO 20022 (`pain`/`pacs`/`camt`) | Global payment initiation, clearing, and bank reconciliation |
| `fmo-std-iso-4217-minor-units` | ISO 4217 & Fixed-Point Arithmetic | Integer minor-unit money math, zero IEEE-754 float bugs |
| `fmo-std-finops-framework` | Cloud FinOps Framework | Unit economics, zero-egress design, Spot/Preemptible orchestration |
| `fmo-paper-bitemporal-accounting` | Bitemporal Accounting | Immutable append-only journals separating `valid_time` and `recorded_time` |
| `fmo-std-pci-dss-v4-scope-minimization` | PCI-DSS v4.0 Scope Minimization | Vaulted network tokens keeping PANs out of application ledgers |

## 2. SPDX-Verified Permissive OSS Repositories

Every repository below is verified against `schemas/licence-allowlist.json` (`MIT`, `Apache-2.0`, `BSD-2-Clause`, `BSD-3-Clause`, `ISC`, `0BSD`, `CC0-1.0`) and pinned to a verified 40-character HEAD commit in [`index.json`](index.json).

| Repository | SPDX | Category | Why 10x |
|---|---|---|---|
| `tigerbeetle/tigerbeetle` | `Apache-2.0` | Double-Entry DB | 1M+ TPS distributed Zig financial accounting database + DST |
| `formancehq/ledger` | `MIT` | Programmable Ledger | Immutable double-entry ledger on Postgres + Numscript |
| `formancehq/numscript` | `MIT` | Accounting DSL | Declarative multi-party split & fee conservation language |
| `opencost/opencost` | `Apache-2.0` | FinOps Allocation | CNCF real-time K8s/cloud cost & egress monitoring + FOCUS |
| `infracost/infracost` | `Apache-2.0` | Shift-Left FinOps | PR-level IaC/Terraform monthly cost diffs before merge |
| `dinerojs/dinero.js` | `MIT` | Money Arithmetic | Immutable currency-safe TypeScript money math & allocation |
| `shopspring/decimal` | `MIT` | Money Arithmetic | Arbitrary-precision fixed-point decimals for Go |
| `openmeterio/openmeter` | `Apache-2.0` | Usage Metering | Real-time CloudEvents token/API metering & hard quotas |
| `killbill/killbill` | `Apache-2.0` | Recurring Billing | Subscriptions, proration, invoicing, and dunning engine |
| `blnkfinance/blnk` | `Apache-2.0` | Double-Entry Ledger | Lightweight Go ledger with holds and external reconciliation |
| `juspay/hyperswitch` | `Apache-2.0` | Payment Switch | Rust multi-PSP payment orchestrator with smart retries |
| `ledger/ledger` | `BSD-3-Clause` | Plain-Text Ledger | Fast C++ permissive plain-text double-entry engine |
| `cloud-custodian/cloud-custodian` | `Apache-2.0` | FinOps Governance | Automated YAML cloud waste & idle-resource remediation |
| `phax/ph-ubl` | `Apache-2.0` | UBL / Peppol | Reference OASIS UBL & Peppol BIS e-invoicing validator |
| `moov-io/ach` | `Apache-2.0` | Payment Rails | Deterministic NACHA ACH file generation & validation in Go |
| `scurker/currency.js` | `MIT` | Money Arithmetic | Tiny integer-backed JS/TS money helper |
| `MikeMcl/big.js` | `MIT` | Money Arithmetic | Zero-dep arbitrary-precision decimal arithmetic for JS |
| `paupino/rust-decimal` | `MIT` | Money Arithmetic | Stack-allocated 128-bit exact decimal math in Rust |
| `stripe/stripe-go` | `MIT` | Payment Patterns | Canonical idempotency-key retry & webhook HMAC verification |
| `kubernetes-sigs/karpenter` | `Apache-2.0` | Spot Autoscaling | Continuous pod bin-packing & automated Spot consolidation |
| `sustainable-computing-io/kepler` | `Apache-2.0` | Energy FinOps | eBPF per-process/container power & energy cost attribution |

## 3. Licence Fence & Exclusion Watchlist

Audited and **excluded from copyable code entries** in `index.json` under `schemas/licence-allowlist.json`:

| Project | Verified Licence | Disposition |
|---|---|---|
| `beancount/beancount` | `GPL-2.0` | **Hard-excluded** (copyleft); use `ledger/ledger` (`BSD-3-Clause`) or `formancehq/ledger` (`MIT`) |
| `hledgerorg/hledger` | `GPL-3.0` | **Hard-excluded** (copyleft) |
| `getlago/lago` | `AGPL-3.0` | **Hard-excluded** (copyleft); use `openmeterio/openmeter` (`Apache-2.0`) or `killbill/killbill` (`Apache-2.0`) |
| `FinOps-Open-Cost-and-Usage-Spec/FOCUS_Spec` | `CC-BY-4.0` | **Specification reference only** (documentation licence, excluded from code-copyable entries) |

## 4. Public Practitioners & Engineering Blueprints

- **Practitioners**: Joran Dirk Greef, Brandur Leach, Martin Fowler, J.R. Storment & Mike Fuller, Martin Kleppmann, Corey Quinn.
- **Blueprints**: Stripe Immutable Ledger & Reconciliation, Block/Square Books Double-Entry Service, Uber Global Multi-Leg Order Accounting, Cloudflare Zero-Egress R2/Edge Economics, Airbnb Automated FinOps Attribution & Spot Compute, Netflix Continuous Cloud Efficiency.
