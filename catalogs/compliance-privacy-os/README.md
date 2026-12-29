# Compliance & Privacy OS

Global research shelf for **Compliance & Privacy OS** (`catalogs/compliance-privacy-os/`). Holds authoritative standards, foundational privacy white papers, **100% SPDX-verified permissive OSS engines**, public academic researchers, and production engineering blueprints.

- **Licence**: `MIT` (strictly enforces [`schemas/licence-allowlist.json`](../../schemas/licence-allowlist.json))
- **ADR-0031 Domains**: `bedrock` (static compliance/policy gates, audit anchoring, host posture), `agency-os` (tenant crypto-shredding, consent, DSR pipelines, DP analytics), `agent-os` (AI Act / NIST AI RMF disclosure & oversight)
- **Machine Index**: [`index.json`](index.json) (40 entries: 10 standards/papers, 18 permissive OSS repos, 6 public thinkers, 6 engineering blueprints)

## 1. Standards & Foundational Papers

| ID | Standard / Paper | Focus |
|---|---|---|
| `cpo-std-gdpr-2016-679` | EU GDPR (Regulation 2016/679) | Lawful basis, minimization, Art. 17 erasure, Art. 25 PbD, 72h breach notice |
| `cpo-std-soc2-tsc` | AICPA SOC 2 Type II TSC | Continuous control evidence, change attestation, least-privilege reviews |
| `cpo-std-iso-27001-27701` | ISO/IEC 27001:2022 & 27701:2019 | ISMS + PIMS controller/processor controls and sub-processor registers |
| `cpo-std-nist-privacy-framework` | NIST Privacy Framework & SP 800-53r5 | Identify/Govern/Control/Communicate/Protect-P risk architecture |
| `cpo-std-nist-oscal` | NIST OSCAL | Machine-readable JSON/YAML control catalogs, SSPs, and CI assessments |
| `cpo-paper-dwork-roth-dp` | Dwork & Roth (2014) | Formal $(\varepsilon, \delta)$-differential privacy and composition theorems |
| `cpo-paper-reardon-secure-deletion` | Reardon et al. (IEEE S&P 2013) | Cryptographic erasure (crypto-shredding) across immutable backups |
| `cpo-std-edpb-sovereignty-schrems2` | EDPB Rec. 01/2020 | Regional data sovereignty, geo-fenced KMS, transfer impact safeguards |
| `cpo-std-w3c-dpv-gpc` | W3C DPV & Global Privacy Control | Machine-readable consent taxonomy and `Sec-GPC: 1` opt-out enforcement |
| `cpo-std-eu-ai-act-nist-airmf` | EU AI Act & NIST AI RMF 1.0 | Risk-tiered AI governance, provenance, and human-oversight controls |

## 2. SPDX-Verified Permissive OSS Repositories

Every repository below is verified against `schemas/licence-allowlist.json` (`MIT`, `Apache-2.0`, `BSD-2-Clause`, `BSD-3-Clause`, `ISC`, `0BSD`, `CC0-1.0`) and pinned to a verified 40-character HEAD commit in [`index.json`](index.json).

| Repository | SPDX | Category | Why 10x |
|---|---|---|---|
| `google/differential-privacy` | `Apache-2.0` | Differential Privacy | Bounded $(\varepsilon,\delta)$-DP libraries for C++, Go, Java, SQL |
| `opendp/opendp` | `MIT` | Differential Privacy | Proof-checked Rust + Python DP framework |
| `open-policy-agent/opa` | `Apache-2.0` | Policy-as-Code | Declarative Rego policy evaluation across infra and APIs |
| `open-policy-agent/conftest` | `Apache-2.0` | Policy-as-Code | Zero-token CI policy gates over Terraform/K8s/JSON/YAML |
| `data-privacy-stack/presidio` | `MIT` | PII Detection | Context-aware PII detection and redaction (formerly `microsoft/presidio`) |
| `osquery/osquery` | `Apache-2.0` | Host Compliance | SQL-queryable host posture (`Apache-2.0 OR GPL-2.0-only`; SISO elects `Apache-2.0`) |
| `ethyca/fides` | `Apache-2.0` | Privacy Engineering | Archived Apache-2.0 reference for privacy-as-code taxonomy & DSR graphs |
| `ComplianceAsCode/content` | `BSD-3-Clause` | Hardening Baselines | Curated CIS/STIG/ISO/HIPAA machine-readable baseline checks |
| `prowler-cloud/prowler` | `Apache-2.0` | Cloud CSPM | Multi-cloud GDPR/SOC 2/ISO 27001 posture scanner |
| `kyverno/kyverno` | `Apache-2.0` | Admission Control | Kubernetes-native policy validation and attestation gates |
| `bridgecrewio/checkov` | `Apache-2.0` | IaC Compliance | Graph static analysis for Terraform/Helm/K8s compliance |
| `kubescape/kubescape` | `Apache-2.0` | Cluster Compliance | CNCF cluster compliance and RBAC/SBOM verification |
| `oscal-compass/compliance-trestle` | `Apache-2.0` | OSCAL Automation | Git-native NIST OSCAL authoring and CI validation SDK |
| `in-toto/in-toto` | `Apache-2.0` | Attestation | Cryptographic build and deployment step attestation |
| `sigstore/rekor` | `Apache-2.0` | Transparency Log | Append-only Merkle log for external audit-chain anchoring |
| `orestbida/cookieconsent` | `MIT` | Consent Management | Zero-dependency GDPR/ePrivacy opt-in gating |
| `kiprotect/klaro` | `BSD-3-Clause` | Consent Management | Declarative purpose-based consent manager with GPC support |
| `google/trillian` | `Apache-2.0` | Verifiable Audit Log | Merkle tree store for cryptographic audit inclusion proofs |

## 3. Licence Fence & Exclusion Watchlist

The following notable tools were audited and **excluded from copyable entries** in `index.json` under `schemas/licence-allowlist.json`:

| Project | Verified Licence | Disposition |
|---|---|---|
| `cloudquery/cloudquery` | `MPL-2.0` | **Reference-only** (`reference_only_spdx`); hard-rejected for client promotion/copying |
| `turbot/steampipe` | `AGPL-3.0` | **Hard-excluded** (copyleft); use `osquery` (`Apache-2.0`) or `prowler` (`Apache-2.0`) instead |

## 4. Public Researchers & Engineering Blueprints

- **Thinkers**: Cynthia Dwork, Salil Vadhan, Latanya Sweeney, Helen Nissenbaum, Lorrie Faith Cranor, Dan Boneh.
- **Blueprints**: Cloudflare Data Localization Suite, Google Plume/RAPPOR DP pipelines, Apple Data Protection & Crypto-Erasure, Meta Privacy-Aware Infrastructure Policy Zones, Stripe Compliance-as-Code Enclaves, Uber Automated PII Discovery & DSR Orchestration.
