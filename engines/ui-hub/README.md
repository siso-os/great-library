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

It needs Node 22.18 or newer. The looks are on [the shelf](../../catalogs/ui-hub/README.md). `packages/edg/spec.ts` is a copy of Bedrock's file, so fix it
there.
