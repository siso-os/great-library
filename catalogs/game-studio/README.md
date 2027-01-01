# Game Studio & Open-Source Games

Verified build-time catalog of **185 strict-permissive (`MIT`, `Apache-2.0`, `BSD-2-Clause`, `ISC`, `CC0-1.0`) open-source games, FPS/voxel/multiplayer engines, Roblox/Luau kits and toolchains, 2025–2026 vibe-era game repos, and game-asset / open-AI-model libraries**, paired with a pinned index pointer to the **511.99 GB SISO Asset Bank**.

> **Strict permissive fence:** Only verified strict-permissive SPDX records live in [`entries.json`](entries.json). Copyleft (`GPL`, `AGPL`, `LGPL`), weak-copyleft (`MPL-2.0`), attribution-only (`CC-BY`, `CC-BY-SA`), source-available / community-restricted AI model weights, non-commercial packs, Roblox Limited Use templates, and repos with proprietary asset traps are intentionally held out of this public MIT catalog. Where a repo's code is MIT/Apache-2.0 but bundled art or textures carry a different licence, the entry notes code-only reuse.

## Held in `entries.json` (185 entries)

| Source Stream | Permissive Entries | Focus |
|---|---:|---|
| `source:oss-games` | 72 | Open-source FPS, voxel, networking, physics, and multiplayer game codebases |
| `source:roblox-oss` | 44 | Official MIT Roblox repos, Luau combat/game kits, Rojo/Wally/Lune toolchains, UI/ECS/net libraries, MCP & skill hubs |
| `source:vibe-era` | 41 | 2025–2026 vibe-coding era open-source games, browser 3D/FPS engines, and agent game-dev skill packs |
| `source:asset-library` | 28 | CC0-1.0 and MIT/Apache-2.0 3D/voxel/audio/UI asset packs and open commercial AI 3D/audio models |

### SPDX Breakdown

| Licence | Entries |
|---|---:|
| `MIT` | 139 |
| `CC0-1.0` | 22 |
| `Apache-2.0` | 20 |
| `ISC` | 3 |
| `BSD-2-Clause` | 1 |

## SISO Asset Bank Pointer (511.99 GB Across 7 Releases)

The companion archive at [`https://asset-bank.siso-show.pages.dev`](https://asset-bank.siso-show.pages.dev) (pinned in [`SOURCES.json`](../../SOURCES.json) as `siso-asset-bank` at commit `04a5ba60917c5c9d8fbb8e5771b81c2ac996185f`) holds **511.99 GB** (`511,985,686,418` bytes) of mirrored open-source game repos, CC0/CC-BY art packs, city/map/mocap datasets, and commercial-use AI models across 7 GitHub Releases (`games-2026-11`, `art-2026-11`, `art-polyhaven-2026-11`, `art-ambientcg-2026-11`, `data-2026-11`, `models-2026-11`, `shop-2026-11`).

| Asset Bank Shelf | Public Index | Verified Scale (2026-11-07) |
|---|---|---|
| **Games** | `/data/games.json`, `/data/osgameclones.json` | 3,299 catalogued osgameclones projects, 631 reviewed entries (287 `TAKE-CODE`, 11 `TAKE-BOTH`, 72 `TAKE-ART`, 233 `READ-ONLY`), 492 mirrored repos |
| **Art** | `/data/art.json` | 5,563 art packs (Poly Haven 2,387, ambientCG 2,928, Kenney 192, KayKit, Quaternius, OpenGameArt, Google Fonts, audio; 136.52 GB) |
| **Data** | `/data/data.json` | 32 city, building-footprint, OSM/Overture map, terrain, and motion-capture datasets (124.79 GB) |
| **Models** | `/data/models.json` | 21 commercial-use open AI models for 3D, rigging, textures, depth/normals, voice, music, and small LMs (195.51 GB) |
| **Shop** | `/data/shop.json` | 501 reviewed commerce/POS/3D-product entries (327 mirrored repos) |

Because the Asset Bank mixes strict-permissive assets with CC-BY, ODbL, MPL-2.0, and read-only reference rows, it is tracked as a pointer source rather than copied wholesale into this MIT repository. Always verify each item's `code_license` / `art_license` at the pinned commit before reuse.

## Offline Lookup

```sh
python3 engines/library/library.py find --shelf game-studio voxel fps
python3 engines/library/library.py find --shelf game-studio --tag spdx:cc0-1.0 3d models
python3 engines/library/library.py find --shelf game-studio --tag roblox luau
```
