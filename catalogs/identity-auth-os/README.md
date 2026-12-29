# Identity & Auth OS

Global research shelf for **Identity & Auth OS** (`catalogs/identity-auth-os/`). Holds authoritative authentication/authorization standards, foundational papers, **100% SPDX-verified permissive OSS engines**, public security researchers, and production engineering blueprints.

- **Licence**: `MIT` (strictly enforces [`schemas/licence-allowlist.json`](../../schemas/licence-allowlist.json))
- **ADR-0031 Domains**: `bedrock` (SPIFFE/SPIRE workload identity, BeyondCorp IAP, envelope encryption/KMS, JWT/JOSE checks), `agency-os` (OAuth 2.1/OIDC, passkeys/WebAuthn, Zanzibar ReBAC, Better Auth), `agent-os` (Cedar/OpenFGA capability sandboxing & taint-aware tool authorization)
- **Machine Index**: [`index.json`](index.json) (48 entries: 10 standards/papers, 26 permissive OSS repos, 6 public thinkers, 6 engineering blueprints)

## 1. Standards & Foundational Papers

| ID | Standard / Paper | Focus |
|---|---|---|
| `iao-std-oauth-2-1` | OAuth 2.1 (IETF draft) | Mandatory PKCE S256, no implicit/ROPC grants, exact redirect URI match |
| `iao-std-oidc-core-1-0` | OpenID Connect Core 1.0 | Signed ID tokens, JWKS rotation, pairwise subject IDs |
| `iao-std-fapi-2-0` | FAPI 2.0 Security Profile | Financial-grade OAuth with PAR, DPoP/mTLS sender-constrained tokens |
| `iao-std-webauthn-fido2` | W3C WebAuthn & FIDO2 CTAP2 | Origin-bound phishing-resistant passkeys and hardware keys |
| `iao-paper-google-zanzibar` | Google Zanzibar (USENIX ATC 2019) | Global ReBAC tuples, Zookies (new-enemy prevention), Leopard index |
| `iao-std-spiffe-spire` | SPIFFE / SPIRE (CNCF) | Attested short-lived X.509/JWT SVID workload identities |
| `iao-paper-google-beyondcorp` | Google BeyondCorp (2014) | Zero-trust identity-aware access proxy with device + user posture |
| `iao-std-envelope-kms-rotation` | NIST SP 800-57 & Envelope Encryption | KEK/DEK hierarchy, AEAD + AAD tenant binding, automated rotation |
| `iao-std-rfc9449-dpop-rfc8705-mtls` | RFC 9449 (DPoP) & RFC 8705 (mTLS) | Sender-constrained tokens defeating stolen bearer replay |
| `iao-std-nist-sp-800-63b` | NIST SP 800-63B | AAL1–AAL3 assurance levels, breached-password checks, MFA rules |

## 2. SPDX-Verified Permissive OSS Repositories

Every repository below is verified against `schemas/licence-allowlist.json` (`MIT`, `Apache-2.0`, `BSD-2-Clause`, `BSD-3-Clause`, `ISC`, `0BSD`, `CC0-1.0`) and pinned to a verified 40-character HEAD commit in [`index.json`](index.json).

| Repository | SPDX | Category | Why 10x |
|---|---|---|---|
| `ory/hydra` | `Apache-2.0` | OAuth 2.1 / OIDC | OpenID Certified OAuth/OIDC token server in Go |
| `ory/kratos` | `Apache-2.0` | Identity Mgmt | Headless user/passkey/TOTP/recovery identity engine |
| `ory/keto` | `Apache-2.0` | Zanzibar ReBAC | Global relationship-based permission engine |
| `dexidp/dex` | `Apache-2.0` | Federation | CNCF OIDC broker unifying SAML/LDAP/social enterprise IdPs |
| `go-webauthn/webauthn` | `BSD-3-Clause` | WebAuthn/FIDO2 | Production Go FIDO2/passkey registration and assertion library |
| `MasterKale/SimpleWebAuthn` | `MIT` | WebAuthn/FIDO2 | TypeScript browser + server WebAuthn/passkey libraries |
| `spiffe/spire` | `Apache-2.0` | Workload Identity | CNCF attested short-lived SVIDs replacing static service secrets |
| `authzed/spicedb` | `Apache-2.0` | Zanzibar ReBAC | Production ReBAC DB with ZedTokens (Zookies) and schema DSL |
| `openfga/openfga` | `Apache-2.0` | Zanzibar ReBAC | CNCF ReBAC + conditional tuples (ABAC+ReBAC) |
| `better-auth/better-auth` | `MIT` | TS Auth Framework | Self-hosted TypeScript auth with orgs, RBAC, passkeys, OIDC |
| `oslo-project/crypto` | `MIT` | Auth Primitives | Runtime-agnostic TS crypto primitives (successor to `lucia-auth/oslo`) |
| `oslo-project/webauthn` | `MIT` | WebAuthn/FIDO2 | Minimal WebAuthn attestation & assertion verifier |
| `FiloSottile/age` | `BSD-3-Clause` | Encryption | Modern misuse-resistant X25519 + ChaCha20-Poly1305 file encryption |
| `tink-crypto/tink-go` | `Apache-2.0` | KMS / AEAD | Misuse-resistant envelope encryption & keyset rotation (active `google/tink` successor) |
| `tink-crypto/tink-java` | `Apache-2.0` | KMS / AEAD | Wire-compatible Tink envelope encryption for JVM |
| `oauth2-proxy/oauth2-proxy` | `MIT` | Access Proxy | Zero-code OIDC/OAuth2 reverse proxy for internal apps |
| `keycloak/keycloak` | `Apache-2.0` | Enterprise IdP | Full-featured CNCF OIDC/SAML/FAPI/WebAuthn IdP |
| `pomerium/pomerium` | `Apache-2.0` | BeyondCorp IAP | Context-aware zero-trust access proxy replacing VPNs |
| `smallstep/certificates` | `Apache-2.0` | Internal PKI | Automated short-lived X.509 & SSH Certificate Authority |
| `panva/node-oidc-provider` | `MIT` | OAuth 2.1 / FAPI | OpenID Certified Node.js OIDC/FAPI 2.0/DPoP provider |
| `panva/jose` | `MIT` | JWT / JOSE | Zero-dep WebCrypto JWT/JWS/JWE/JWKS library |
| `golang-jwt/jwt` | `MIT` | JWT / JOSE | Idiomatic Go JWT verification with strict alg allowlisting |
| `authelia/authelia` | `Apache-2.0` | SSO / MFA | Lightweight Go forward-auth SSO & passkey portal |
| `cedar-policy/cedar` | `Apache-2.0` | Formal Authz | Formally verified Rust authorization policy engine |
| `apache/casbin` | `Apache-2.0` | Access Control | Multi-language embedded RBAC/ABAC/domain enforcement |
| `aws/aws-encryption-sdk-python` | `Apache-2.0` | KMS Envelope | Key-committing AEAD envelope encryption with AAD enforcement |

## 3. Licence Fence & Exclusion Watchlist

Audited and **excluded from copyable entries** in `index.json` under `schemas/licence-allowlist.json`:

| Project | Verified Licence | Disposition |
|---|---|---|
| `getsops/sops` | `MPL-2.0` | **Reference-only** (`reference_only_spdx`); use `FiloSottile/age` (`BSD-3-Clause`) or `tink-crypto/tink-go` (`Apache-2.0`) |
| `openbao/openbao` | `MPL-2.0` | **Reference-only** (`reference_only_spdx`); external process only, never vendor/copy |
| `logto-io/logto` | `MPL-2.0` | **Reference-only** (`reference_only_spdx`); use `better-auth` (`MIT`) or `ory/hydra` (`Apache-2.0`) |
| `zitadel/zitadel` | `AGPL-3.0` | **Hard-excluded** (copyleft) |
| `hashicorp/vault` | `BUSL-1.1` | **Hard-excluded** (source-available) |
| `goauthentik/authentik` | Mixed MIT + Proprietary `enterprise/` | **Hard-excluded** from copyable shelf due to mixed proprietary enterprise licensing |

## 4. Public Researchers & Engineering Blueprints

- **Thinkers**: Aaron Parecki, Filippo Valsorda, Daniel Fett, Ruoming Pang, Rory Ward & Betsy Beyer, Filip Skokan.
- **Blueprints**: Google Zanzibar ReBAC + Zookies, Google BeyondCorp IAP, AWS Cedar + KMS Envelope Encryption, Cloudflare Short-Lived Edge Identity, GitHub OIDC Workload Federation & Passkeys, Multi-Tenant ReBAC + Postgres RLS Defense-in-Depth.
