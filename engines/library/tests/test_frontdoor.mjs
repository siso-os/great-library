import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { mkdirSync, mkdtempSync, readFileSync, rmSync, symlinkSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

import {
  DEFAULT_ROOT,
  END_MARKER,
  START_MARKER,
  checkReadme,
  computeCounts,
  findDeadRelativeLinks,
  renderCountsBlock,
} from '../bin/siso-library-frontdoor.mjs';

const CLI = fileURLToPath(new URL('../bin/siso-library-frontdoor.mjs', import.meta.url));
const QUERY_CLI = fileURLToPath(new URL('../bin/siso-library-query', import.meta.url));

function writeFile(root, relPath, content) {
  const full = join(root, relPath);
  mkdirSync(dirname(full), { recursive: true });
  writeFileSync(full, content, 'utf8');
}

function makeFixture(t) {
  const root = mkdtempSync(join(tmpdir(), 'gl-frontdoor-'));
  t.after(() => rmSync(root, { recursive: true, force: true }));

  writeFile(
    root,
    'schemas/licence-allowlist.json',
    JSON.stringify({
      allowed: ['MIT', 'Apache-2.0', 'BSD-2-Clause', 'BSD-3-Clause', 'ISC', '0BSD', 'CC0-1.0'],
      reference_only_spdx: ['MPL-2.0'],
    })
  );

  // Frontier shard shelf: 1 permissive active shard (2 bullets, 1 MIT ref + 1 unlicensed ref)
  writeFile(
    root,
    'catalogs/frontier-patterns/manifest.json',
    JSON.stringify({ id: 'frontier-patterns', title: 'Frontier patterns', state: 'held-here', licence: 'MIT' })
  );
  writeFile(root, 'catalogs/frontier-patterns/README.md', '# Frontier patterns\n');
  writeFile(
    root,
    'catalogs/frontier-patterns/shards/alpha.shard.json',
    JSON.stringify({
      id: 'agent-os.test.alpha',
      title: 'Alpha shard',
      pillar: 'agent-os',
      sub_pillar: 'test',
      kind: 'pattern',
      tier: 0,
      stage: 'reasoned',
      wired_in: [],
      why_10x: 'Clear contract',
      reasoning: ['Bullet one', 'Bullet two'],
      sources: [
        { type: 'url', ref: 'https://example.org/mit', licence: 'MIT' },
        { type: 'url', ref: 'https://example.org/unlicensed' },
      ],
    })
  );

  // Curated module shelf: 2 permissive modules + 1 excluded MPL-2.0 module
  writeFile(
    root,
    'catalogs/sit-on-top-atlas/manifest.json',
    JSON.stringify({ id: 'sit-on-top-atlas', title: 'Sit-On-Top Atlas', state: 'held-here', licence: 'MIT' })
  );
  writeFile(root, 'catalogs/sit-on-top-atlas/README.md', '# Atlas\n');
  writeFile(
    root,
    'catalogs/sit-on-top-atlas/entries.json',
    JSON.stringify({
      shelf: 'sit-on-top-atlas',
      entries: [
        { id: 'sit/a', title: 'A', citation: { licence: 'MIT' } },
        { id: 'sit/b', title: 'B', citation: { licence: 'Apache-2.0' } },
        { id: 'sit/c', title: 'C', citation: { licence: 'MPL-2.0' } },
      ],
    })
  );

  // Pointer shelf
  writeFile(
    root,
    'catalogs/software-hub/manifest.json',
    JSON.stringify({ id: 'software-hub', title: 'Software Hub', state: 'pointer', licence: 'CC-BY-4.0' })
  );
  writeFile(root, 'catalogs/software-hub/README.md', '# Software Hub\n');

  // Engine
  writeFile(root, 'engines/library/README.md', '# Library engine\n');
  writeFile(root, 'engines/library/bin/siso-library-frontdoor.mjs', '// stub\n');

  // README with markers and valid relative links
  writeFile(
    root,
    'README.md',
    [
      '# Fixture Library',
      '',
      'Intro prose stays untouched.',
      '',
      START_MARKER,
      'stale placeholder',
      END_MARKER,
      '',
      'See [Frontier](catalogs/frontier-patterns/README.md#top) and [Engine](engines/library/README.md "Engine docs").',
      '',
      '```markdown',
      '[ignored-in-fence](catalogs/nonexistent-in-code.md)',
      '```',
      '',
      'Inline code `[ignored-inline](missing-inline.md)` is skipped too.',
      '',
    ].join('\n')
  );

  return root;
}

function runCli(args, { bin = process.execPath, script = CLI, cwd = DEFAULT_ROOT } = {}) {
  const argv = script ? [script, ...args] : args;
  return spawnSync(bin, argv, { cwd, encoding: 'utf8' });
}

test('fixture --write computes live counts, preserves surrounding prose, and passes --check', (t) => {
  const root = makeFixture(t);

  // Before --write, placeholder fails --check
  const initialCheck = runCli(['--check', '--root', root]);
  assert.equal(initialCheck.status, 1);
  assert.match(initialCheck.stderr, /Stale count block/);

  // Run --write
  const writeRes = runCli(['--write', '--root', root]);
  assert.equal(writeRes.status, 0, writeRes.stderr);
  assert.match(writeRes.stdout, /wrote README\.md/);

  const written = readFileSync(join(root, 'README.md'), 'utf8');
  assert.match(written, /Intro prose stays untouched\./);
  assert.match(written, /\*\*1\*\* permissive shards/);
  assert.match(written, /\*\*2\*\* bullets across active permissive shards/);
  assert.match(written, /\*\*2\*\* entries across 1 curated source shelves \(1 excluded\)/);
  assert.match(written, /\*\*1\*\* permissive references; \*\*1\*\* non-permissive or unlicensed/);

  // Now --check passes
  const checkRes = runCli(['--check', '--root', root]);
  assert.equal(checkRes.status, 0, checkRes.stderr);
  assert.match(checkRes.stdout, /ok\s+README\.md/);

  // Add a second permissive shard + an AGPL-3.0 shard -> stale until --write
  writeFile(
    root,
    'catalogs/frontier-patterns/shards/beta.shard.json',
    JSON.stringify({
      id: 'bedrock.test.beta',
      title: 'Beta shard',
      pillar: 'bedrock',
      sub_pillar: 'test',
      kind: 'pattern',
      tier: 1,
      stage: 'wired',
      wired_in: ['repo/file.ts'],
      why_10x: 'Wired check',
      reasoning: ['One', 'Two', 'Three'],
      sources: [{ type: 'url', ref: 'https://example.org/gpl', licence: 'GPL-3.0' }],
    })
  );
  writeFile(
    root,
    'catalogs/frontier-patterns/shards/blocked.shard.json',
    JSON.stringify({
      id: 'bedrock.test.blocked',
      title: 'Blocked shard',
      pillar: 'bedrock',
      sub_pillar: 'test',
      kind: 'pattern',
      tier: 1,
      stage: 'reasoned',
      wired_in: [],
      why_10x: 'Blocked licence',
      reasoning: ['Should not count'],
      licence: 'AGPL-3.0',
      sources: [],
    })
  );

  // Planted drift on disk must fail --check
  const staleDiskCheck = runCli(['--check', '--root', root]);
  assert.equal(staleDiskCheck.status, 1);
  assert.match(staleDiskCheck.stderr, /Stale count block/);

  // --write updates counts and passes --check again
  const rewriteRes = runCli(['--write', '--root', root]);
  assert.equal(rewriteRes.status, 0, rewriteRes.stderr);
  const updated = readFileSync(join(root, 'README.md'), 'utf8');
  assert.match(updated, /\*\*2\*\* permissive shards \(1 wired, 1 unwired, 1 licence-excluded, 0 cut\)/);
  assert.match(updated, /\*\*5\*\* bullets across active permissive shards/);
  assert.equal(runCli(['--check', '--root', root]).status, 0);
});

test('planted stale count inside README fails --check with exact diff diagnostics', (t) => {
  const root = makeFixture(t);
  assert.equal(runCli(['--write', '--root', root]).status, 0);

  const readmePath = join(root, 'README.md');
  const tampered = readFileSync(readmePath, 'utf8').replace('**2** bullets', '**999** bullets');
  writeFileSync(readmePath, tampered, 'utf8');

  const res = runCli(['--check', '--root', root]);
  assert.equal(res.status, 1);
  assert.match(res.stderr, /Stale count block/);
  assert.match(res.stderr, /expected:.*\*\*2\*\* bullets/);
  assert.match(res.stderr, /actual:.*\*\*999\*\* bullets/);
});

test('planted dead relative Markdown and HTML links fail --check with line numbers', (t) => {
  const root = makeFixture(t);
  assert.equal(runCli(['--write', '--root', root]).status, 0);

  const readmePath = join(root, 'README.md');
  const appended =
    readFileSync(readmePath, 'utf8') +
    '\nBroken md [missing shelf](catalogs/missing-shelf/README.md#frag).\n' +
    'Broken html <a href="docs/missing-doc.md">doc</a>.\n';
  writeFileSync(readmePath, appended, 'utf8');

  const res = runCli(['--check', '--root', root]);
  assert.equal(res.status, 1);
  assert.match(res.stderr, /Dead relative link in README\.md:\d+: catalogs\/missing-shelf\/README\.md#frag/);
  assert.match(res.stderr, /Dead relative link in README\.md:\d+: docs\/missing-doc\.md/);

  // Unit check of dead link scanner ignores fenced code, inline code, external URLs, and anchors
  const dead = findDeadRelativeLinks(
    readmePath,
    [
      '[ext](https://example.com/nope)',
      '[anchor](#local-heading)',
      '`[inline](missing.md)`',
      '```',
      '[fenced](missing.md)',
      '```',
      '[real-missing](does/not/exist.md "title")',
    ].join('\n')
  );
  assert.equal(dead.length, 1);
  assert.equal(dead[0].line, 7);
  assert.equal(dead[0].target, 'does/not/exist.md');
});

test('symlink invocation passes both with node and direct executable from another working directory', (t) => {
  const linkDir = mkdtempSync(join(tmpdir(), 'gl-frontdoor-link-'));
  t.after(() => rmSync(linkDir, { recursive: true, force: true }));

  const linkPath = join(linkDir, 'siso-library-frontdoor');
  symlinkSync(CLI, linkPath);

  // Direct execution via symlink from an unrelated cwd (tests realpathSync entry-point guard + DEFAULT_ROOT)
  const direct = spawnSync(linkPath, ['--check'], { cwd: linkDir, encoding: 'utf8' });
  assert.equal(direct.status, 0, direct.stderr || direct.stdout);
  assert.match(direct.stdout, /ok\s+README\.md/);

  // Node execution via symlink against fixture
  const fixtureRoot = makeFixture(t);
  const viaNodeWrite = spawnSync(process.execPath, [linkPath, '--write', '--root', fixtureRoot], {
    cwd: linkDir,
    encoding: 'utf8',
  });
  assert.equal(viaNodeWrite.status, 0, viaNodeWrite.stderr || viaNodeWrite.stdout);
  assert.match(viaNodeWrite.stdout, /wrote README\.md/);
});

test('live repository README passes --check and matches siso-library-query --stats exactly', () => {
  const check = checkReadme(DEFAULT_ROOT);
  assert.equal(check.ok, true, check.errors.join('\n'));
  assert.equal(check.deadLinks.length, 0);

  const queryRes = spawnSync(QUERY_CLI, ['--stats', '--json'], { cwd: DEFAULT_ROOT, encoding: 'utf8' });
  assert.equal(queryRes.status, 0, queryRes.stderr);
  const queryStats = JSON.parse(queryRes.stdout);

  const counts = computeCounts(DEFAULT_ROOT);
  assert.equal(counts.shards.reusable, queryStats.matched);
  assert.equal(counts.shards.reasoningBullets, queryStats.reasoning_bullets);
  assert.equal(counts.shards.excluded, queryStats.excluded_shards);
  assert.equal(counts.shards.excludedReferences, queryStats.excluded_references);
  assert.ok(renderCountsBlock(counts).includes(`**${counts.shards.reusable}** permissive shards`));
  assert.equal(resolve(DEFAULT_ROOT), resolve(dirname(CLI), '../../..'));
});
