# Architecture patterns

The 15 [reasoning shards](shards/) supply the contracts in the [search index](entries.json). Each gives a decision rule, observable success criteria and a counterexample that would defeat the claim. The criteria are proposed acceptance tests. The pilot measurements describe individual samples. The [intake ledger](DISTILL-LEDGER.jsonl) records the SHA-256 hashes of the December 29 inputs for [VOID](shards/void.shard.json), [design DNA](shards/design-dna.shard.json), [shared shell](shards/shared-shell.shard.json), [minimum evidence](shards/minimum-evidence.shard.json) and [SPA seams](shards/spa-seams.shard.json).

Under ADR-0031, the library holds the reference material while the `pillar` field names the domain that would implement the contract. Use the shelf during design and review. Deployed software must work with the library switched off.

Run these commands at the repository root.

```sh
python3 engines/library/library.py find --shelf architecture-patterns --tag bedrock rollback
python3 engines/library/library.py find --tag ui-hub --json 21st.dev
python3 engines/library/library.py pull spa-seams
```

For a pattern, `pull` returns the local contract. The citation identifies the public synthesis and its locator names the research topic. The original research material stays outside this repository.

## Maintain a shard

The [schema](../../schemas/shard.schema.json) defines the library profile of `siso.shard/1`. Each shard names a target and links to public background reading. A target is a proposed consumer. Only `wired_in` identifies a current caller.

Advance one stage per PR from `found` through `reasoned`, `admitted`, `wired` and `proven`. Record the stage entry time and update time in UTC. A wired shard needs a caller and a proven shard needs a proof receipt. Before wiring, review by the deadline in `ttl_days`. To renew, record `renewal.at` and `renewal.reason`. Editing the text alone does not reset the clock.

To retire an idea at any stage, retain its shard as `cut`, remove its search row and append the same `id`, `cut_reason` and `graveyard_ref` to `shards/graveyard.jsonl` (created on first retirement). This prevents reintroducing a rejected idea under the same ID.

Run the following after editing shard content. The index keeps its own search tags, citation locators and UI Hub filter. The gate rejects stale contract fields, duplicate IDs and missing shards.

```sh
python3 engines/library/admission_gate.py catalogs/architecture-patterns/shards
python3 engines/library/admission_gate.py --write-index catalogs/architecture-patterns/entries.json
```

## Check a catalog

```sh
python3 engines/library/admission_gate.py catalogs/architecture-patterns/entries.json
GL_BASE_SHA=$(git rev-parse origin/main) python3 engines/library/check.py
```

The first command checks each record in an `entries`, `frameworks` or `patterns` array. Both `success_criteria` and `falsifier` must be nonblank strings. The receipt reports the supplied `closure_complete` separately from the calculated `admission_status`. Add `--base previous.json` to check growth against an earlier catalog.

The second command reproduces the PR comparison across shelves. CI uses the base commit from the pull request. At ten times the previous positive count or more, declare a new `answer_release` identifier or `qualified_consumer` name at the top of `entries.json`. Shelves with other storage formats use the count and declaration in their manifest. A reviewer checks the declared use. New shelves have no growth ratio.

## Check a workspace licence split

```sh
npm ci --prefix engines/ui-hub --ignore-scripts --no-audit --no-fund
node engines/library/license_split_scan.mjs path/to/checkout
node --test engines/library/tests/test_license_split_scan.mjs
```

The first command installs the existing pinned TypeScript parser. The scanner reads local source without running the target. It checks nested package manifests including applications outside workspace globs, skipping Git metadata and installed dependencies. It follows package names, subpaths, relative paths, re-exports, literal imports and `require` calls in JS and TS source.

| JSON status | Meaning |
|---|---|
| `permissive_clean` | At least one MIT, Apache-2.0 or ISC package and no detected crossing or unresolved finding |
| `contaminated` | A permissive package reaches an AGPL, GPL or NOASSERTION package |
| `ambiguous` | Review is needed, for example for missing licences, unsupported aliases or computed imports |

Both gates exit nonzero on rejection. A clean split only covers the observed local graph. Check external dependencies, licence notices, custom resolver rules, generated code and an isolated build and render separately.
