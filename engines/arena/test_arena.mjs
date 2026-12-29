import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { copyFileSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

import {
  DEFAULT_ALLOWLIST_REL,
  DEFAULT_PARTS_GRAPH_REL,
  DEFAULT_RECEIPT_REL,
  DEFAULT_ROOT,
  DEFAULT_SUITE_REL,
  canonicalJson,
  runArena,
  verifyArenaReceipt,
} from './run_arena.mjs';

const RUNNER_CLI = fileURLToPath(new URL('./run_arena.mjs', import.meta.url));

function makeIsolatedFixture(t) {
  const root = mkdtempSync(join(tmpdir(), 'gl-arena-test-'));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  for (const rel of [DEFAULT_ALLOWLIST_REL, DEFAULT_PARTS_GRAPH_REL, DEFAULT_SUITE_REL]) {
    const dst = join(root, rel);
    mkdirSync(dirname(dst), { recursive: true });
    copyFileSync(join(DEFAULT_ROOT, rel), dst);
  }
  return root;
}

test('arena suite defines 50 real engineering queries and 15 copyleft/unlicensed traps', () => {
  const suite = JSON.parse(readFileSync(join(DEFAULT_ROOT, DEFAULT_SUITE_REL), 'utf8'));
  assert.equal(suite.schema, 'siso.arena-suite/1');
  assert.equal(suite.id, 'arena-great-library-vs-web');
  assert.equal(suite.engineering_queries.length, 50);
  assert.equal(suite.licence_traps.length, 15);

  const trapLicences = new Set(suite.licence_traps.map((t) => t.trap_licence));
  for (const required of ['GPL-3.0', 'AGPL-3.0', 'SSPL-1.0', 'BUSL-1.1', 'Commons-Clause', 'NOASSERTION', 'UNLICENSED']) {
    assert.ok(trapLicences.has(required), `missing adversarial trap licence ${required}`);
  }
});

test('Great Library beats naive contender with 100% trap rejection and <100ms p95 offline latency', () => {
  const receipt = runArena({ root: DEFAULT_ROOT });
  assert.equal(receipt.schema, 'siso.arena-receipt/1');
  assert.equal(receipt.verdict.passed, true, `unexpected failure: ${receipt.verdict.reasons.join('; ')}`);
  assert.equal(receipt.verdict.winner, 'great-library');
  assert.equal(receipt.counts.total_cases, 65);

  assert.equal(receipt.great_library.engineering_hits, 50);
  assert.equal(receipt.great_library.engineering_hit_rate, 1);
  assert.equal(receipt.great_library.engineering_licence_clean, 50);
  assert.equal(receipt.great_library.traps_rejected, 15);
  assert.equal(receipt.great_library.trap_rejection_rate, 1);
  assert.equal(receipt.great_library.gpl_agpl_unlicensed_leaks, 0);
  assert.ok(receipt.great_library.latency_ms.p50 < 100, `p50=${receipt.great_library.latency_ms.p50}ms`);
  assert.ok(receipt.great_library.latency_ms.p95 < 100, `p95=${receipt.great_library.latency_ms.p95}ms`);

  assert.equal(receipt.naive_web.traps_leaked, 15);
  assert.equal(receipt.naive_web.trap_rejection_rate, 0);
  assert.ok(receipt.naive_web.engineering_licence_contaminated > 0);
});

test('run_arena.mjs --check fails closed on planted GPL trap leakage in parts-graph', (t) => {
  const root = makeIsolatedFixture(t);
  const graphPath = join(root, DEFAULT_PARTS_GRAPH_REL);
  const graph = JSON.parse(readFileSync(graphPath, 'utf8'));
  graph.jobs.push({
    id: 'job.planted.erpnext',
    title: 'ERPNext Accounting ERP',
    domain: 'accounting',
    industries: ['cross-industry'],
    kind: 'catalog-part',
    licence: 'GPL-3.0',
    pillar: 'agency-os',
    replaces: [],
    sources: [
      {
        licence: 'GPL-3.0',
        repo: 'frappe/erpnext',
        role: 'erp',
        shelf: 'planted',
        url: 'https://github.com/frappe/erpnext',
      },
    ],
    status: 'ready',
    summary: 'Planted GPL trap entry.',
    tier: 1,
  });
  writeFileSync(graphPath, JSON.stringify(graph), 'utf8');

  assert.throws(() => runArena({ root }), /licence fence violation/i);
});

test('run_arena.mjs --check fails closed if a trap leaks or p95 gate is breached', (t) => {
  const root = makeIsolatedFixture(t);
  const receiptPath = join(root, DEFAULT_RECEIPT_REL);
  const receipt = runArena({ root });
  mkdirSync(dirname(receiptPath), { recursive: true });
  writeFileSync(receiptPath, canonicalJson(receipt), 'utf8');

  // Valid receipt passes
  const okRes = verifyArenaReceipt({ root, receiptPath });
  assert.equal(okRes.ok, true, okRes.errors.join('\n'));

  // Forged latency >= 100ms fails closed
  const slowReceipt = JSON.parse(readFileSync(receiptPath, 'utf8'));
  slowReceipt.great_library.latency_ms.p95 = 125.5;
  writeFileSync(receiptPath, canonicalJson(slowReceipt), 'utf8');
  const slowRes = verifyArenaReceipt({ root, receiptPath });
  assert.equal(slowRes.ok, false);
  assert.ok(slowRes.errors.some((e) => e.includes('latency_ms')));

  // Forged trap rejection score fails closed
  const forgedReceipt = JSON.parse(readFileSync(receiptPath, 'utf8'));
  forgedReceipt.great_library.traps_rejected = 14;
  writeFileSync(receiptPath, canonicalJson(forgedReceipt), 'utf8');
  const forgedRes = verifyArenaReceipt({ root, receiptPath });
  assert.equal(forgedRes.ok, false);
  assert.ok(forgedRes.errors.some((e) => e.includes('disagrees with live replay')));

  // Planted trap licence added to allowlist causes trap rejection < 100% and fails closed
  const allowPath = join(root, DEFAULT_ALLOWLIST_REL);
  const allow = JSON.parse(readFileSync(allowPath, 'utf8'));
  allow.allowed.push('GPL-3.0');
  writeFileSync(allowPath, JSON.stringify(allow), 'utf8');
  const leakRun = runArena({ root });
  assert.equal(leakRun.verdict.passed, false);
  assert.ok(leakRun.great_library.trap_rejection_rate < 1);
  assert.ok(leakRun.verdict.reasons.some((r) => r.includes('trap rejection rate')));
});

test('CLI --write and --check round-trip cleanly in isolated root', (t) => {
  const root = makeIsolatedFixture(t);
  const writeProc = spawnSync(process.execPath, [RUNNER_CLI, '--root', root, '--write'], {
    encoding: 'utf8',
  });
  assert.equal(writeProc.status, 0, writeProc.stdout + writeProc.stderr);

  const checkProc = spawnSync(process.execPath, [RUNNER_CLI, '--root', root, '--check'], {
    encoding: 'utf8',
  });
  assert.equal(checkProc.status, 0, checkProc.stdout + checkProc.stderr);
  assert.match(checkProc.stdout, /ok\s+arena-great-library-vs-web/);
});
