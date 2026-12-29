# Global Security OS

Pick a domain, open its contract and turn the success criteria and falsifier into a test. The 12 contracts are proposals at stage `reasoned`: none has a recorded caller yet.

| Domain | Test this | Repositories | Reading |
|---|---|---|---|
| AppSec and web/API security | [contract](shards/security-os.appsec.request-authorization-and-parser-agreement.shard.json) | 10 | 8 |
| AuthN, AuthZ and identity | [contract](shards/security-os.identity.sender-constrained-tokens-and-revocation.shard.json) | 17 | 18 |
| Cryptography and secrets management | [contract](shards/security-os.crypto-secrets.misuse-resistant-crypto-and-key-lifecycle.shard.json) | 14 | 15 |
| Supply chain and build integrity | [contract](shards/security-os.supply-chain.provenance-pinned-and-reachable-dependencies.shard.json) | 25 | 13 |
| AI and agentic security | [contract](shards/security-os.ai-agentic.taint-tracked-agents-without-the-trifecta.shard.json) | 11 | 10 |
| Cloud, network and container security | [contract](shards/security-os.cloud-network.deny-by-default-egress-and-kernel-sandboxes.shard.json) | 18 | 9 |
| Data security, privacy and compliance | [contract](shards/security-os.data-privacy.data-map-minimization-and-provable-erasure.shard.json) | 4 | 7 |
| Database and financial integrity | [contract](shards/security-os.financial-integrity.maker-checker-ledger-and-replay-safe-webhooks.shard.json) | 3 | 7 |
| Vulnerability management and offensive verification | [contract](shards/security-os.offensive-verification.planted-bug-crucibles-and-exploitability-queue.shard.json) | 20 | 13 |
| Detection, incident response and forensics | [contract](shards/security-os.detection-response.tamper-evident-logs-and-multichannel-deadman.shard.json) | 8 | 3 |
| Browser and client security | [contract](shards/security-os.browser-client.strict-csp-trusted-types-and-origin-isolation.shard.json) | 5 | 4 |
| Multi-tenant and sovereign isolation | [contract](shards/security-os.tenant-isolation.forced-rls-per-tenant-keys-and-two-tenant-probe.shard.json) | 4 | 4 |

Run these at the repository root. `pull` prints a pinned intake recipe and does not download code.

```sh
python3 engines/library/library.py find --shelf security-os prompt injection
python3 engines/library/library.py find --shelf security-os --tag domain:supply-chain --limit 20 --json ""
python3 engines/library/library.py pull security-os/sigstore/cosign --json
engines/library/bin/siso-library-query --search "prompt injection"
```

## What is here

- [`shards/`](shards/) holds one contract per domain in the same `siso.shard/1` format as [frontier patterns](../frontier-patterns/README.md). [`index.json`](index.json) groups them by owner.
- [`entries.json`](entries.json) holds 99 repositories, each with its licence and commit read on 2026-12-29. A dual licence names the option chosen.
- [`bibliography.json`](bibliography.json) holds 57 standards and papers with the invariants to test, 11 authors and 10 engineering organisations. Authors appear only as writers of public work, with no contact details. Three links that refused the automated check are marked.

A repository's listing is not a security review of it. Scan and fuzz only systems you are authorized to test.

## Reference only

These are useful, but their terms fall outside the [licence allowlist](../../schemas/licence-allowlist.json). Do not copy their code or text here or into client work.

| Repository | Licence seen on 2026-12-29 | Why it is not in `entries.json` | Permissive option |
|---|---|---|---|
| `containers/bubblewrap` | LGPL-2.1 | Run as a separate unmodified program. Do not copy its source. | `google/nsjail` |
| `seccomp/libseccomp` | LGPL-2.1 | Weak copyleft library. | `google/nsjail` policies or `gvisor/gvisor` |
| `openbao/openbao` | MPL-2.0 | Weak copyleft. Reference-only in the licence allowlist. | `external-secrets/external-secrets` with a cloud KMS |
| `getsops/sops` | MPL-2.0 | Weak copyleft. Reference-only in the licence allowlist. | `FiloSottile/age` |
| `hashicorp/vault` | BUSL-1.1 | Source-available from version 1.15. | `external-secrets/external-secrets` |
| `Infisical/infisical` | Mixed: MIT plus a commercial `ee/` | Directory-level split needs review before any copy. | `external-secrets/external-secrets` |
| `trufflesecurity/trufflehog` | AGPL-3.0 | Network copyleft. | `gitleaks/gitleaks`, `mongodb/kingfisher` |
| `semgrep/semgrep` | LGPL-2.1 | Weak copyleft engine. | `joernio/joern`, `meta/infer` |
| `semgrep/semgrep-rules` | Semgrep Rules License | Source-available. Not an open-source licence. | Rules you write yourself |
| `trailofbits/semgrep-rules` | AGPL-3.0 | Network copyleft. | Rules you write yourself |
| `trailofbits/skills` | CC-BY-SA-4.0 | Share-alike text. | Read and cite |
| `trailofbits/buttercup` | AGPL-3.0 | Network copyleft. | `google/oss-fuzz` |
| `AFLplusplus/AFLplusplus` | AGPL-3.0 | GitHub now reports AGPL-3.0 at the root. | `rust-fuzz/cargo-fuzz`, `google/oss-fuzz` |
| `gravitational/teleport` | AGPL-3.0 | Network copyleft. | `pomerium/pomerium`, `smallstep/certificates` |
| `Velocidex/velociraptor` | AGPL-3.0 | Network copyleft. | `osquery/osquery`, `google/timesketch` |
| `wazuh/wazuh` | Mixed: AGPL-3.0-or-later and GPL-2.0 | Copyleft. | `falcosecurity/falco`, `osquery/osquery` |
| `ossec/ossec-hids` | GPL-2.0 | Copyleft. | `falcosecurity/falco` |
| `SigmaHQ/sigma` | DRL-1.1 | Detection Rule License, outside the allowlist. | `falcosecurity/falco` rules |
| `goauthentik/authentik` | Mixed: MIT, CC BY-SA docs and a commercial directory | Directory-level split needs review. | `keycloak/keycloak`, `dexidp/dex` |
| `codenotary/immudb` | BUSL-1.1 | Source-available. | `transparency-dev/tessera` |
| `meta-llama/PurpleLlama` | Llama 3.2 Community License at the root | Custom terms with use limits. | `NVIDIA/garak`, `microsoft/PyRIT` |
| `OWASP/ASVS` | CC-BY-SA-4.0 | Share-alike text. Cite requirement IDs, do not copy the wording. | Own tests keyed by ASVS ID |
| `OWASP/CheatSheetSeries` | CC-BY-SA-4.0 | Share-alike text. | Read and cite |
| `OWASP/wstg` | CC-BY-SA-4.0 | Share-alike text. | Read and cite |
| `renovatebot/renovate` | AGPL-3.0 | Network copyleft. Running it as an external service is a separate decision. | `dependabot/dependabot-core` |

## Keep it correct

Run at the repository root after changing a shard. `index.json` is generated, so do not edit it.

```sh
python3 engines/library/admission_gate.py catalogs/security-os/shards
engines/library/bin/siso-shard-collect distill --shards catalogs/security-os/shards --out catalogs/security-os/index.json
python3 -m unittest engines/library/tests/test_os_shelves.py
```
