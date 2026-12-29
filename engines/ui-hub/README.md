# UI Hub engine

Turns a look and a short screen description into a finished page, then checks it for contrast, layout and slop. It is for trying looks out while you
design. The UI kit that ships in Agency OS is separate.

```bash
cd engines/ui-hub
npm ci
npm run verify           # rules, types and tests
npm run build:examples   # three example apps, into .out/
npm run gate -- <path>   # check your own screens
```

### Export an example with `siso-ui`

Run these commands from `engines/ui-hub`. The offline showcase lets you switch examples, screens and looks, inspect the React source and copy the matching export command.

```bash
npm run ui -- list --json
npm run ui -- showcase --out .out/showcase
npm run ui -- add agency-ops --look warm-atelier --format both --out .out/agency
npm run ui -- check .out/agency --json
npm run ui -- registry --out .out/registry
```

Open `.out/showcase/index.html` locally. Choose `html`, `react` or `both` for `add`. Exports refuse to overwrite edits. The registry contains the bundled examples as editable shadcn blocks.

### MIT-only shadcn `registry.json` promotion compiler

Compiles UI Hub catalogs into a deterministic shadcn Registry v2 bundle (`registry.json`, `all.json`, `PROMOTION-RECEIPT.json`) behind four fail-closed gates (strict permissive SPDX allowlist, full transitive dep/font/icon/asset closure, pinned provenance, and privacy/security scanning):

```bash
python3 engines/ui-hub/promote.py --mit-only --out /tmp/uihub-registry --json
python3 -m unittest discover -s engines/ui-hub/tests -v
```

It needs Node 22.18 or newer for the TypeScript compiler, and Python 3.12+ (stdlib only) for `promote.py`. The looks are on [the shelf](../../catalogs/ui-hub/README.md). `packages/edg/spec.ts` is a copy of Bedrock's file, so fix it
there.
