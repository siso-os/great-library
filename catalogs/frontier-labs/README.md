# Frontier Open-Source Labs

Audited, commit-pinned catalogue of **219** strictly permissive open-source repositories across **AnomalyCo** (org + core engineers), **Cloudflare**, **Vercel Labs**, **Earendil Works**, **OpenClaw**, **Rivet**, **Storytold**, **Nexu**, **Oxc/VoidZero**, **JDX**, **Antithesis**, **Turso**, **DuckDB**, **Kyutai Labs**, **MLX**, **LiveKit**, **MoQ**, **Ghostty**, **Omacom**, and 2026 breakout labs.

Every entry in [`entries.json`](entries.json) was live-verified on `2026-12-27` with a 40-character HEAD commit SHA and filtered strictly against [`schemas/licence-allowlist.json`](../../schemas/licence-allowlist.json) (`MIT`, `Apache-2.0`, `BSD-2-Clause`, `BSD-3-Clause`, `ISC`, `0BSD`, `CC0-1.0`). Specialist entries already catalogued in [`ast-gates`](../ast-gates/README.md), [`dst-ci-sandbox`](../dst-ci-sandbox/README.md), [`formal-verif`](../formal-verif/README.md), [`merge-vcs`](../merge-vcs/README.md), and [`rust-db-media`](../rust-db-media/README.md) are not duplicated here (7 cross-shelf entries).

## Pull Protocol for Agents

Agents on any project can search and pull verified recipes offline without cloning whole repositories:

```sh
# 1. Search this shelf by capability, lab, or domain tag
python3 engines/library/library.py find --shelf frontier-labs --json "voice dictation hyprland"
python3 engines/library/library.py find --shelf frontier-labs --tag lab:anomalyco --limit 20 --json ""

# 2. Generate a verified, SHA-pinned intake recipe (licence gate, zero-clone tree inspect, shallow fetch, SOURCES.json stanza)
python3 engines/library/library.py pull frontier-labs/anomalyco/isocast --json
```

- **Zero-clone inspection first:** run the recipe's `inspect_tree_cmd` (`gh api repos/<owner>/<repo>/git/trees/<sha>?recursive=1`) to verify fit before fetching code.
- **Exact SHA pinning:** run `fetch_pinned_cmd` (`git fetch --depth 1 <url> <sha>`) and record `sources_stanza` in the destination repository's `SOURCES.json`.
- **Never promote outside the fence:** items in the watchlist below are excluded from `entries.json` and must never be vendored into MIT/permissive deliverables.

## Coverage Snapshot

- **Top labs represented:** `anomalyco` (46), `kitlangton` (11), `vercel-labs` (8), `R44VC0RP` (6), `cloudflare` (5), `storytold` (5), `jlongster` (4), `openclaw` (4), `Brendonovich` (3), `nexu-io` (3), `vercel` (3), `rivet-dev` (3), `Hona` (2), `Tarquinen` (2), `kommander` (2), `neriousy` (2), `garrytan` (2), `ggml-org` (2), `earendil-works` (2), `jdx` (2), `FiloSottile` (2), `1jehuang` (2), `livekit` (2), `erkamyaman` (2), `n0-computer` (2), `noctalia-dev` (2)
- **Domains:** `anomalyco-stack` (46), `anomalyco-team` (33), `agent-runtime` (17), `ml-infra` (12), `storage-search` (12), `security-kernel` (12), `voice-ai` (11), `toolchain` (9), `sandbox` (9), `creative` (8), `lang-compiler` (8), `security` (7), `ui-terminal` (7), `ai-ops` (6), `media-stream` (6), `browser-ui` (4), `local-first-db` (4), `formal-dst` (4), `dst-verif` (4)

## Verified Licence Traps & Reference-Only Watchlist (Excluded from `entries.json`)

The repositories below were audited directly from `LICENSE` / `Cargo.toml` / `package.json` files and are **excluded** from the permissive JSON catalogue (copyleft, source-available, closed-source, custom commercial, or missing root licence). Use copyleft tools only as isolated external CLIs/MCPs and study unlicensed projects for architectural concepts only.

| Repository | Audited Licence / Status | Why Excluded | Permissive Alternative |
|---|---|---|---|
| `karpathy/autoresearch` | `UNLICENSED-ROOT (README says MIT, no LICENSE file)` | 103k-star 2026 breakout has NO root LICENSE file on GitHub; README mentions MIT, which creates redistribution ambiguity until upstream adds  | karpathy/nanochat (MIT, proper LICENSE file) or garrytan/g-harness-evals (MIT) |
| `remotion-dev/remotion` | `Custom-Commercial` | Custom commercial company licence required. | anomalyco/bloodshot, nexu-io/html-video, dmtrKovalenko/fframes |
| `BurntSushi/ripgrep` | `Unlicense` | Outside strict permissive allowlist (Unlicense) | See permissive entries in `entries.json` |
| `daytonaio/daytona` | `CLOSED` | Core codebase moved closed-source in June 2026. | earendil-works/gondolin, smol-machines/smolvm, arcboxlabs/arcbox |
| `tldraw/tldraw` | `Custom-Commercial` | Custom commercial licence required. | excalidraw/excalidraw, nexu-io/open-design |
| `charmbracelet/crush` | `FSL-1.1-MIT` | Functional Source License (GitHub badge shows NOASSERTION). | anomalyco/opencode, earendil-works/pi |
| `vercel/satori` | `MPL-2.0` | Weak file-level copyleft MPL-2.0; safe as an unmodified dependency but not in the strictly permissive tier. | 1jehuang/mermaid-rs-renderer (MIT) or vercel-labs/json-render (Apache-2.0) |
| `convex/convex-backend` | `FSL-1.1-Apache-2.0` | Source-available Functional Source License (GitHub badge shows NOASSERTION). | tursodatabase/turso, electric-sql/pglite |
| `inngest/inngest` | `SSPL-1.0` | Server Side Public License (non-permissive). | earendil-works/absurd |
| `restatedev/restate` | `BSL-1.1` | Business Source License 1.1 (non-permissive). | earendil-works/absurd, rivet-dev/rivet |
| `Tarquinen/opencode-dynamic-context-pruning` | `AGPL-3.0` | Outside strict permissive allowlist (AGPL-3.0) | See permissive entries in `entries.json` |
| `BurntSushi/quickcheck` | `Unlicense` | Outside strict permissive allowlist (Unlicense) | See permissive entries in `entries.json` |
| `anomalyco/baku` | `GPL-3.0-or-later` | Outside strict permissive allowlist (GPL-3.0-or-later) | See permissive entries in `entries.json` |
| `storytold/artcraft-services` | `Custom ArtCraft Fair-Source (WIP)` | GitHub reports NOASSERTION; root LICENSE.md is a custom WIP fair-source license, unlike the individual pure-Rust Craft apps which are dual M | storytold/wordcraft, storytold/lightcraft, storytold/figcraft, storytold/boxcraft (all MIT/Apache-2.0) |
| `cloudflare/cf-terraforming` | `MPL-2.0` | File-level copyleft MPL-2.0; note before modifying/vendoring source files. | cloudflare/cf (Apache-2.0) |
| `anomalyco/openmono` | `OFL-1.1` | Outside strict permissive allowlist (OFL-1.1) | See permissive entries in `entries.json` |
| `R44VC0RP/pgrok` | `NONE` | Outside strict permissive allowlist (NONE) | See permissive entries in `entries.json` |
| `badlogic/sitegeist` | `AGPL-3.0` | Network copyleft AGPL-3.0 license; cannot be embedded in permissive proprietary SaaS without disclosure obligations. | vercel-labs/agent-browser (Apache-2.0) |
| `openclaw/nix-openclaw` | `AGPL-3.0` | GitHub reports NOASSERTION; root LICENSE is GNU Affero GPL v3 despite core openclaw repos being MIT. | openclaw/openclaw (MIT) or jdx/mise (MIT) |
| `justrach/codegraff` | `Modified AGPL-3.0` | GitHub reports NOASSERTION; root LICENSE is a modified GNU Affero GPL v3 requiring source disclosure for networked modifications. | earendil-works/pi (MIT) or vercel-labs/fx (Apache-2.0) |
| `justrach/kuri` | `SSPL-1.0 (with Author Exception)` | GitHub reports NOASSERTION; root LICENSE starts with an SSPL Section 7 exception wrapper — non-permissive copyleft base. | vercel-labs/agent-browser (Apache-2.0) or agent-sh/computer-use-linux (MIT) |
| `anomalyco/crypt` | `NONE` | Outside strict permissive allowlist (NONE) | See permissive entries in `entries.json` |
| `Brendonovich/MacroGraph` | `AGPL-3.0` | Outside strict permissive allowlist (AGPL-3.0) | See permissive entries in `entries.json` |
| `Ataraxy-Labs/inspect` | `FSL-1.1-ALv2` | GitHub reports NOASSERTION; root LICENSE.md is Functional Source License 1.1 (unlike sibling repos sem, weave, and flint which are permissiv | Ataraxy-Labs/sem (Apache-2.0) or Ataraxy-Labs/weave (Apache-2.0) |
| `R44VC0RP/superlocal` | `NONE` | Outside strict permissive allowlist (NONE) | See permissive entries in `entries.json` |
| `kommander/oc-plugin-vault-tec` | `NONE` | Outside strict permissive allowlist (NONE) | See permissive entries in `entries.json` |
| `R44VC0RP/opensend` | `NONE` | Outside strict permissive allowlist (NONE) | See permissive entries in `entries.json` |
| `Tarquinen/oc-tps` | `NONE` | Outside strict permissive allowlist (NONE) | See permissive entries in `entries.json` |
| `thdxr/environment` | `NONE` | Outside strict permissive allowlist (NONE) | See permissive entries in `entries.json` |
| `anomalyco/thorn` | `NONE` | Outside strict permissive allowlist (NONE) | See permissive entries in `entries.json` |
| `anomalyco/grim` | `NONE` | Outside strict permissive allowlist (NONE) | See permissive entries in `entries.json` |
| `simonklee/opencode-native-preview` | `NONE` | Outside strict permissive allowlist (NONE) | See permissive entries in `entries.json` |
| `simonklee/godis` | `NOASSERTION` | Outside strict permissive allowlist (NOASSERTION) | See permissive entries in `entries.json` |
| `Hona/dotnet-opencode` | `NONE` | Outside strict permissive allowlist (NONE) | See permissive entries in `entries.json` |
| `justrach/devswarm` | `AGPL-3.0` | AGPL-3.0 copyleft MCP/code-graph platform; do not vendor into permissive stacks. | justrach/codedb (BSD-3-Clause) or Ataraxy-Labs/sem (Apache-2.0) |
| `s2-streamstore/y-s2` | `AGPL-3.0` | Network copyleft AGPL-3.0 license despite core s2-streamstore/s2 and cachey being MIT. | s2-streamstore/s2 (MIT) |
| `storytold/tokencraft` | `AGPL-3.0-only` | Cargo.toml and root LICENSE specify AGPL-3.0-only, breaking the Craft suite's usual MIT/Apache-2.0 pattern. | yetone/magpie (MIT) or steipete/CodexBar (MIT) |
| `1jehuang/justrust` | `FSL-1.1-MIT` | GitHub reports NOASSERTION; root LICENSE is Functional Source License 1.1 (competing-use restriction prior to MIT conversion). | jdx/mr-boxington (MIT) or Ataraxy-Labs/flint (MIT) |
| `anomalyco/flicks` | `UNLICENSED` | Outside strict permissive allowlist (UNLICENSED) | See permissive entries in `entries.json` |
| `arcboxlabs/pppoe-half-bridge` | `AGPL-3.0` | AGPL-3.0 license in an org whose main microVM runtime (arcbox) is Apache-2.0. | cloudflare/boringtun (BSD-3-Clause) |
| `anomalyco/clip` | `NONE` | Outside strict permissive allowlist (NONE) | See permissive entries in `entries.json` |
| `anomalyco/radiant` | `NONE` | Outside strict permissive allowlist (NONE) | See permissive entries in `entries.json` |
| `anomalyco/jobmail` | `NONE` | Outside strict permissive allowlist (NONE) | See permissive entries in `entries.json` |
| `anomalyco/casket` | `NONE` | Outside strict permissive allowlist (NONE) | See permissive entries in `entries.json` |
| `anomalyco/bellhop` | `NONE` | Outside strict permissive allowlist (NONE) | See permissive entries in `entries.json` |
| `aixisstudio/Wiretap` | `AGPL-3.0` | 2026 eBPF firewall breakout is AGPL-3.0. | See permissive entries in `entries.json` |
| `BaaRai/ARTEX` | `AGPL-3.0` | 2026 autonomous pentesting breakout (54k+ stars) is AGPL-3.0. | See permissive entries in `entries.json` |
| `boxd-sh/virtax` | `Mixed (Apache-2.0 edge / PolyForm Noncommercial 1.0.0 core)` | GitHub reports NOASSERTION; core engine is source-available PolyForm Noncommercial 1.0.0 with a Small Company Exception. | See permissive entries in `entries.json` |
| `containers/bubblewrap` | `LGPL-2.1` | GitHub reports NOASSERTION; LICENSE file is LGPL-2.1. Meanwhile containers/crun and containers/podman-compose are GPL-2.0. | See permissive entries in `entries.json` |
| `debpalash/VoiceStudio` | `AGPL-3.0` | Top 2026 voice-studio breakout (136k+ stars) is strong network copyleft AGPL-3.0. Prefer MIT jamiepine/voicebox or Apache-2.0 Qwen3-TTS/Omni | See permissive entries in `entries.json` |
| `fishaudio/fish-speech` | `Custom (Fish Audio Community License v1.0, Oct 2026)` | GitHub reports NOASSERTION; LICENSE file restricts commercial use above revenue thresholds and restricts hosted services without a separate  | See permissive entries in `entries.json` |
| `helix-editor/helix` | `MPL-2.0` | Weak file-level copyleft MPL-2.0 (same applies to helix-editor/nucleo, oxidecomputer/hubris, oxidecomputer/progenitor, asterinas/asterinas,  | See permissive entries in `entries.json` |
| `mksglu/context-mode` | `Elastic License 2.0 (ELv2)` | GitHub reports NOASSERTION; LICENSE file is ELv2 (source-available, bans providing as a managed service). | See permissive entries in `entries.json` |
| `moonbitlang/moonbit-compiler` | `MoonBit Public Source License v1` | GitHub reports NOASSERTION; LICENSE.TXT is the source-available MoonBit Public Source License v1 (not OSI-permissive), although moonbitlang/ | See permissive entries in `entries.json` |
| `mrnote-ai/MRNote` | `AGPL-3.0` | 2026 CRDT workspace breakout is AGPL-3.0. | See permissive entries in `entries.json` |
| `NodeDB-Lab/nodedb` | `BSL-1.1` | GitHub reports NOASSERTION; Business Source License 1.1 converting 2030-12-01. | See permissive entries in `entries.json` |
| `oven-sh/bun` | `MIT (Bun code) + LGPL-2.0 (static JavaScriptCore/WebKit)` | GitHub reports NOASSERTION; LICENSE.md explicitly flags static linking against LGPL-2.0 JavaScriptCore/WebKit. | See permissive entries in `entries.json` |
| `roc-lang/roc` | `UPL-1.0` | OSI-approved Universal Permissive License 1.0; noted separately as it sits outside the strict 8-SPDX whitelist. | See permissive entries in `entries.json` |
| `tinyhumansai/openhuman` | `GPL-3.0` | 2026 Rust agent harness breakout (43k+ stars) is GPL-3.0. | See permissive entries in `entries.json` |
| `trailofbits/algo` | `AGPL-3.0` | Many legacy Trail of Bits repos are copyleft (algo/manticore/semgrep-rules AGPL-3.0, graphtage LGPL-3.0, skills CC-BY-SA-4.0); contrast with | See permissive entries in `entries.json` |
| `ultralytics/ultralytics` | `AGPL-3.0` | ultralytics, yolov5, yolov3, and JSON2YOLO are AGPL-3.0 requiring source disclosure or commercial licensing for proprietary SaaS. | See permissive entries in `entries.json` |
| `unslothai/unsloth-zoo` | `LGPL-3.0` | unsloth core is Apache-2.0, but unsloth-zoo and notebooks are LGPL-3.0. | See permissive entries in `entries.json` |
