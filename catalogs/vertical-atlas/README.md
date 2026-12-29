# Vertical Market Atlas

Strictly white-label vertical capability catalogs for industry builds, cross-linked to
canonical `siso.job-id/1` entries in [`catalogs/parts-graph.json`](../parts-graph.json)
and verified against [`schemas/licence-allowlist.json`](../../schemas/licence-allowlist.json).

## Catalogs

| Catalog | Industry slugs | Capabilities | Licence |
|---|---|---:|---|
| [`shop-retail.json`](shop-retail.json) | `shop-retail`, `vn-retail-shop`, `retail`, `wholesale` | 12 | `MIT` |
| [`agency.json`](agency.json) | `agency`, `creative-agency`, `digital-agency`, `ops-agency` | 11 | `MIT` |

## Verify and query offline

```sh
node engines/library/bin/parts-graph-build.mjs --check
python3 engines/vertical-atlas/compiler.py --check --json
engines/library/bin/siso-library-query --for-industry vn-retail-shop --json
engines/library/bin/siso-library-query --for-industry agency --json
```
