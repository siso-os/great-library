# Sit-On-Top Internet Data Atlas

Verified build-time catalog of **462 strict-permissive (`CC0-1.0`, `MIT`, `Apache-2.0`, `BSD`) high-value websites, open-government registries, benchmark hubs, and bulk open datasets** across all 12 major internet verticals.

Every entry records:
- **What concentrated value/moat** the source provides (why builders rely on it)
- **Exact ingestion surface** (`bulk_dump`, `open_json_api`, `github_raw`, `parquet_s3_hf`, `rss_sitemap_html`, `mcp_endpoint`)
- **Estimated scale** and **build-time synthesis play** (index sites, offline reference tables, verification gates)

> **Strict permissive fence:** Only `public_permissive` HTTPS sources live in `entries.json`. Attribution-only (`CC-BY`, `ODbL`, `OGL`), internal-research, and ToS-restricted sites from the broader 1,502-site survey are intentionally held out of this public MIT repository.

## Coverage Across All 12 Verticals

| Vertical | Permissive Entries |
|---|---|
| `law-gov-records` | 58 |
| `meta-datasets-directories` | 58 |
| `ui-design` | 48 |
| `math-science` | 48 |
| `media-knowledge-consumer` | 46 |
| `security-reliability` | 44 |
| `geo-realestate-ops` | 40 |
| `dev-infra` | 40 |
| `finance-macro-companies` | 34 |
| `ai-benchmarks` | 31 |
| `marketing-web` | 10 |
| `startups-saas` | 5 |

## Ingestion Surface Breakdown

| Method | Permissive Entries |
|---|---|
| `github_raw` | 173 |
| `open_json_api` | 146 |
| `bulk_dump` | 104 |
| `parquet_s3_hf` | 20 |
| `rss_sitemap_html` | 19 |

## Offline Lookup

```sh
python3 engines/library/library.py find --shelf sit-on-top-atlas sec edgar bulk
python3 engines/library/library.py find --shelf sit-on-top-atlas --tag method:bulk_dump benchmark
```
