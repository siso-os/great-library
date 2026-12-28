// ci-fast.yml checks out the pinned Bedrock source beside the consumer.
import assert from 'node:assert/strict';
import { execFileSync, spawnSync } from 'node:child_process';
import { copyFileSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import test from 'node:test';

const cli = '../bedrock/packages/wiring-gate/bin/wiring-gate.ts';

function gate(exit, ...args) {
  const result = spawnSync(process.execPath, [cli, ...args], { encoding: 'utf8' });
  assert.equal(result.status, exit, result.stderr || result.stdout);
  const receipt = JSON.parse(result.stdout);
  assert.equal(receipt.ok, exit === 0);
  return receipt;
}

function scratch(t) {
  const dir = mkdtempSync(join(tmpdir(), 'wiring-gate-'));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  return dir;
}

test('validate every tracked shard together, including new shelves', t => {
  const dir = scratch(t);
  const files = execFileSync('git', ['ls-files', '-z', '--', '*.shard.json', 'graveyard.jsonl', '*/graveyard.jsonl'],
    { encoding: 'utf8' }).split('\0').filter(Boolean);
  const shards = files.filter(file => file.endsWith('.shard.json'));
  // Bedrock reads one ledger per input root. Preserve the original shard bytes and paths.
  for (const file of shards) {
    mkdirSync(join(dir, dirname(file)), { recursive: true });
    copyFileSync(file, join(dir, file));
  }
  const ledgers = files.filter(file => file.endsWith('graveyard.jsonl'));
  writeFileSync(join(dir, 'graveyard.jsonl'), ledgers.map(file => readFileSync(file, 'utf8').trimEnd()).filter(Boolean).join('\n'));
  assert.equal(gate(0, 'validate-shards', dir).shards, shards.length);
});

test('a wired shard without a caller fails for missing evidence', t => {
  const dir = scratch(t);
  const shard = JSON.parse(readFileSync('catalogs/architecture-patterns/shards/p12.shard.json', 'utf8'));
  writeFileSync(join(dir, 'planted.shard.json'), JSON.stringify({ ...shard, stage: 'wired', wired_in: [] }));
  const result = gate(1, 'validate-shards', dir);
  assert.ok(result.errors.some(e => e.code === 'required' && e.path.endsWith('.wired_in')));
});

test('the workflow and checkout pins must both match the certified release', t => {
  const dir = scratch(t);
  const { pins } = JSON.parse(readFileSync('wiring-gate.config.json', 'utf8'));
  const path = '.github/workflows/ci.yml';
  const source = readFileSync(path, 'utf8');
  mkdirSync(join(dir, dirname(path)), { recursive: true });
  const consumers = pins.consumers.filter(c => c.path.startsWith('.github/workflows/'));
  const config = join(dir, 'wiring-gate.config.json');
  writeFileSync(config, JSON.stringify({ pins: { ...pins, consumers } }));
  writeFileSync(join(dir, path), source);
  assert.equal(gate(0, 'check-pins', config).checks.pins.observations.length, 2);
  writeFileSync(join(dir, path), source.replace('ref: ' + pins.latest, 'ref: main'));
  const result = gate(1, 'check-pins', config);
  assert.ok(result.checks.pins.errors.some(e => e.code === 'unknown-pin'));
});
