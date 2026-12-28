import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { test } from 'node:test'
import { fileURLToPath } from 'node:url'
import { scan } from '../license_split_scan.mjs'

function fixture(t) {
  const root = mkdtempSync(join(tmpdir(), 'split-'))
  t.after(() => rmSync(root, { recursive: true, force: true }))
  const write = (file, text) => {
    mkdirSync(dirname(join(root, file)), { recursive: true })
    writeFileSync(join(root, file), text)
  }
  const pkg = (dir, name, license) => write(dir + '/package.json', JSON.stringify({ name, license }))
  write('package.json', JSON.stringify({ private: true, workspaces: ['packages/*', 'apps/*'] }))
  pkg('packages/grid', '@demo/grid', 'MIT')
  pkg('apps/server', '@demo/server', 'AGPL-3.0-only')
  write('apps/server/index.ts', "import '@demo/grid'")
  return { root, write, pkg }
}

test('a reverse edge, strings and comments do not disqualify a split', t => {
  const { root, write } = fixture(t)
  write('packages/grid/src/main.ts', `// import '@demo/server'
    const sample = "require('@demo/server')"
    /* export * from '@demo/server' */`)
  const receipt = scan(root)
  assert.equal(receipt.status, 'permissive_clean')
  assert.equal(receipt.edges.length, 1)
  assert.deepEqual(scan(root), receipt)
  assert.ok(!JSON.stringify(receipt).includes(root))
})

test('planted MIT to AGPL import fails the CLI and identifies the edge', t => {
  const { root, write } = fixture(t)
  write('packages/grid/index.ts', "import {\n Store } from '@demo/server/store'")
  const cli = fileURLToPath(new URL('../license_split_scan.mjs', import.meta.url))
  const result = spawnSync(process.execPath, [cli, root], { encoding: 'utf8' })
  assert.equal(result.status, 1)
  const receipt = JSON.parse(result.stdout)
  assert.equal(receipt.status, 'contaminated')
  assert.deepEqual(receipt.violations, [{
    from: 'packages/grid', to: 'apps/server', file: 'packages/grid/index.ts', specifier: '@demo/server/store',
  }])
})

test('relative re-exports, side effects, require and literal dynamic imports cross the fence', t => {
  const { root, write, pkg } = fixture(t)
  for (const license of ['MIT', 'ISC', 'Apache-2.0']) {
    pkg('packages/grid', '@demo/grid', license)
    for (const code of [
      "export * from '../../apps/server/index'", "import '@demo/server'",
      "const x = require('@demo/server')", "import('@demo/server')",
    ]) {
      write('packages/grid/index.ts', code)
      assert.equal(scan(root).status, 'contaminated', code)
    }
  }
})

test('unknown intermediate package cannot hide a forbidden destination', t => {
  const { root, write, pkg } = fixture(t)
  pkg('packages/bridge', 'bridge', undefined)
  write('packages/grid/index.js', "import 'bridge'")
  write('packages/bridge/index.js', "import '@demo/grid'")
  assert.equal(scan(root).status, 'ambiguous')
  write('packages/bridge/index.js', "import '@demo/grid'; export * from '@demo/server'")
  for (const license of ['GPL-2.0-or-later', 'NOASSERTION']) {
    pkg('apps/server', '@demo/server', license)
    assert.equal(scan(root).status, 'contaminated')
  }
})

test('computed imports, unknown aliases, invalid manifests and parse errors need review', t => {
  const { root, write } = fixture(t)
  for (const code of ["require(name)", "import '$alias/server'", "import '../../../outside'", 'export const =']) {
    write('packages/grid/index.ts', code)
    assert.equal(scan(root).status, 'ambiguous', code)
  }
  write('packages/grid/index.ts', '')
  write('apps/server/package.json', '{')
  assert.equal(scan(root).status, 'ambiguous')
})
