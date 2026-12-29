import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { performance } from 'node:perf_hooks';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

import { buildPartsGraph, canonicalJson, DEFAULT_ROOT } from '../bin/parts-graph-build.mjs';
import { runBomQuery } from '../bin/siso-library-query';

const BUILD_CLI = fileURLToPath(new URL('../bin/parts-graph-build.mjs', import.meta.url));
const QUERY_CLI = fileURLToPath(new URL('../bin/siso-library-query', import.meta.url));

function writeFile(root, relPath, content) {
  const full = join(root, relPath);
  mkdirSync(dirname(full), { recursive: true });
  writeFileSync(full, content, 'utf8');
}

function makeFixture(t) {
  const root = mkdtempSync(join(tmpdir(), 'gl-parts-graph-'));
  t.after(() => rmSync(root, { recursive: true, force: true }));

  writeFile(
    root,
    'schemas/licence-allowlist.json',
    JSON.stringify({
      schema: 'great-library.licence-allowlist/1',
      allowed: ['MIT', 'Apache-2.0', 'BSD-2-Clause', 'BSD-3-Clause', 'ISC', '0BSD', 'CC0-1.0'],
      reference_only_spdx: ['MPL-2.0'],
    })
  );

  writeFile(
    root,
    'catalogs/frontier-patterns/manifest.json',
    JSON.stringify({ id: 'frontier-patterns', title: 'Frontier patterns', state: 'held-here', licence: 'MIT' })
  );
  writeFile(
    root,
    'catalogs/frontier-patterns/shards/agency-os.sync.offline-pos-engine.shard.json',
    JSON.stringify({
      id: 'agency-os.sync.offline-pos-engine',
      title: 'Offline POS Engine',
      pillar: 'agency-os',
      sub_pillar: 'sync/offline-pos',
      kind: 'contract',
      tier: 0,
      stage: 'reasoned',
      wired_in: [],
      why_10x: 'Offline checkout durability',
      reasoning: ['Queues sales locally while disconnected.'],
      sources: [
        { type: 'url', ref: 'https://github.com/electric-sql/pglite', licence: 'Apache-2.0' },
        { type: 'url', ref: 'https://example.org/unlicensed' },
      ],
    })
  );

  writeFile(
    root,
    'catalogs/vertical-atlas/manifest.json',
    JSON.stringify({ id: 'vertical-atlas', title: 'Vertical Market Atlas', state: 'held-here', licence: 'MIT' })
  );
  writeFile(
    root,
    'catalogs/vertical-atlas/shop-retail.json',
    JSON.stringify({
      schema: 'siso.vertical-atlas/1',
      id: 'shop-retail',
      title: 'Retail Operations',
      industry_slugs: ['shop-retail', 'vn-retail-shop'],
      licence: 'MIT',
      capabilities: [
        {
          job_id: 'job.retail.pos-checkout',
          domain: 'pos-checkout',
          title: 'Offline POS Checkout',
          summary: 'Counter checkout and shift close.',
          tier: 0,
          status: 'ready',
          licence: 'MIT',
          replaces: ['proprietary-cloud-pos'],
          recommended_packages: [
            {
              repo: 'electric-sql/pglite',
              url: 'https://github.com/electric-sql/pglite',
              role: 'embedded-postgres',
              licence: 'Apache-2.0',
            },
          ],
          evidence_paths: ['catalogs/frontier-patterns/shards/agency-os.sync.offline-pos-engine.shard.json'],
        },
      ],
    })
  );

  return root;
}

test('parts-graph-build is deterministic and passes --check on isolated fixture', (t) => {
  const root = makeFixture(t);
  const first = spawnSync(process.execPath, [BUILD_CLI, '--root', root], { encoding: 'utf8' });
  assert.equal(first.status, 0, first.stderr);
  const firstBytes = readFileSync(join(root, 'catalogs/parts-graph.json'), 'utf8');

  const checkOk = spawnSync(process.execPath, [BUILD_CLI, '--root', root, '--check'], { encoding: 'utf8' });
  assert.equal(checkOk.status, 0, checkOk.stderr);

  const second = spawnSync(process.execPath, [BUILD_CLI, '--root', root], { encoding: 'utf8' });
  assert.equal(second.status, 0, second.stderr);
  const secondBytes = readFileSync(join(root, 'catalogs/parts-graph.json'), 'utf8');
  assert.equal(firstBytes, secondBytes);
});

test('parts-graph-build hard-fails on planted GPL, AGPL, MPL-2.0, and unknown licences', (t) => {
  for (const badSpdx of ['GPL-3.0', 'AGPL-3.0', 'MPL-2.0', 'UNKNOWN-LICENCE']) {
    const root = makeFixture(t);
    const catalogPath = join(root, 'catalogs/vertical-atlas/shop-retail.json');
    const doc = JSON.parse(readFileSync(catalogPath, 'utf8'));
    doc.capabilities[0].recommended_packages[0].licence = badSpdx;
    writeFileSync(catalogPath, JSON.stringify(doc), 'utf8');

    const res = spawnSync(process.execPath, [BUILD_CLI, '--root', root], { encoding: 'utf8' });
    assert.equal(res.status, 1, `Expected failure for ${badSpdx}`);
    assert.match(res.stderr, /Licence violation/);
  }
});

test('siso-library-query refuses tampered parts-graph containing GPL, AGPL, or MPL entries', (t) => {
  const root = makeFixture(t);
  assert.equal(spawnSync(process.execPath, [BUILD_CLI, '--root', root]).status, 0);
  const graphPath = join(root, 'catalogs/parts-graph.json');
  const cleanGraph = JSON.parse(readFileSync(graphPath, 'utf8'));

  for (const [label, mutate] of [
    ['GPL job licence', (g) => { g.jobs[0].licence = 'GPL-3.0'; }],
    ['AGPL source licence', (g) => { g.jobs[0].sources[0].licence = 'AGPL-3.0'; }],
    ['MPL-2.0 job licence', (g) => { g.jobs[0].licence = 'MPL-2.0'; }],
    ['missing licence', (g) => { delete g.jobs[0].licence; }],
  ]) {
    const tampered = structuredClone(cleanGraph);
    mutate(tampered);
    const tamperedPath = join(root, 'tampered-graph.json');
    writeFileSync(tamperedPath, canonicalJson(tampered), 'utf8');

    for (const args of [
      ['--root', root, '--graph', tamperedPath, '--for-industry', 'vn-retail-shop', '--json'],
      ['--root', root, '--graph', tamperedPath, '--licence-check', '--json'],
    ]) {
      const res = spawnSync(process.execPath, [QUERY_CLI, ...args], { encoding: 'utf8' });
      assert.equal(res.status, 1, `${label} must fail closed`);
      assert.equal(res.stdout, '', `${label} must emit no BOM stdout`);
      assert.match(res.stderr, /licence fence violation/);
    }
  }
});

test('live repository parts-graph.json passes --check and Tier-0 agency-os shard audit', () => {
  const checkRes = spawnSync(process.execPath, [BUILD_CLI, '--check', '--json'], {
    cwd: DEFAULT_ROOT,
    encoding: 'utf8',
  });
  assert.equal(checkRes.status, 0, checkRes.stderr);
  const checkPayload = JSON.parse(checkRes.stdout);
  assert.equal(checkPayload.ok, true);
  assert.ok(checkPayload.jobs >= 900);

  const graph = buildPartsGraph(DEFAULT_ROOT);
  const audit = graph.tier0_wiring_audit;
  assert.equal(audit.core_agency_os_coverage_complete, true);
  assert.deepEqual(audit.core_agency_os_domains_missing, []);
  assert.ok(audit.total_tier0_shards >= 50);
  assert.equal(audit.agency_os_tier0_shards.length, 6);
  assert.equal(graph.licence_fence.gpl_agpl_entries, 0);
});

test('live siso-library-query emits valid BOM for vn-retail-shop and agency under 100ms', () => {
  const expectedJobs = {
    'vn-retail-shop': [
      'job.retail.pos-checkout',
      'job.retail.inventory-ledger',
      'job.retail.landed-cost',
      'job.retail.multi-currency-fx',
      'job.retail.vat-einvoice',
      'job.retail.shipping-carriers',
      'job.retail.bank-reconciliation',
      'job.retail.customer-crm-debts',
      'job.retail.storefront-order-intake',
      'job.retail.offline-pwa',
      'job.retail.thermal-printing',
      'job.retail.analytics-margin-bi',
    ],
    agency: [
      'job.agency.client-intake',
      'job.agency.projects-milestones',
      'job.agency.approvals-signoff',
      'job.agency.claims-expenses',
      'job.agency.revshare-retainers',
      'job.agency.targets-kpis',
      'job.agency.room-automations',
      'job.agency.client-drive-files',
      'job.agency.video-content-edits',
      'job.agency.billing-invoicing',
      'job.agency.role-portals',
    ],
  };

  for (const [industry, requiredJobIds] of Object.entries(expectedJobs)) {
    // 1. Offline query latency (fresh disk read + parse + full strict allowlist audit + filter + serialize): <100ms
    const querySamplesMs = [];
    let serializedFromEngine = null;
    for (let i = 0; i < 5; i += 1) {
      const t0 = performance.now();
      const rep = runBomQuery({
        root: DEFAULT_ROOT,
        graph: null,
        forIndustry: industry,
        domain: null,
        search: null,
        licenceCheck: true,
        limit: null,
      });
      const jsonText = JSON.stringify(rep);
      querySamplesMs.push(performance.now() - t0);
      if (serializedFromEngine === null) serializedFromEngine = jsonText;
      else assert.equal(jsonText, serializedFromEngine, 'In-process BOM JSON must be deterministic');
    }
    const sortedQuery = [...querySamplesMs].sort((a, b) => a - b);
    const medianQueryMs = sortedQuery[Math.floor(sortedQuery.length / 2)];
    assert.ok(
      medianQueryMs < 100,
      `Expected <100ms offline query latency for ${industry}, got ${medianQueryMs.toFixed(1)}ms`
    );

    // 2. End-to-end fresh-process CLI determinism and contract check
    let firstStdout = null;
    for (let i = 0; i < 3; i += 1) {
      const res = spawnSync(process.execPath, [QUERY_CLI, '--for-industry', industry, '--json'], {
        cwd: DEFAULT_ROOT,
        encoding: 'utf8',
      });
      assert.equal(res.status, 0, res.stderr);
      if (firstStdout === null) firstStdout = res.stdout;
      else assert.equal(res.stdout, firstStdout, 'CLI BOM JSON must be byte-for-byte deterministic');
    }

    const report = JSON.parse(firstStdout);
    assert.equal(report.schema, 'siso.library-bom/1');
    assert.equal(report.licence_audit.passed, true);
    assert.equal(report.licence_audit.gpl_agpl_entries, 0);
    assert.equal(report.licence_audit.violations, 0);

    const ids = new Set(report.bom.map((j) => j.id));
    for (const jid of requiredJobIds) {
      assert.ok(ids.has(jid), `${industry} BOM missing required job_id ${jid}`);
    }
  }

  // Verify --domain, --search, and --licence-check filters
  const domainRes = spawnSync(process.execPath, [QUERY_CLI, '--domain', 'thermal-printing', '--json'], {
    cwd: DEFAULT_ROOT,
    encoding: 'utf8',
  });
  assert.equal(domainRes.status, 0, domainRes.stderr);
  const domainReport = JSON.parse(domainRes.stdout);
  assert.ok(domainReport.bom.some((j) => j.id === 'job.retail.thermal-printing'));

  const searchRes = spawnSync(process.execPath, [QUERY_CLI, '--search', 'esc/pos receipt', '--json'], {
    cwd: DEFAULT_ROOT,
    encoding: 'utf8',
  });
  assert.equal(searchRes.status, 0, searchRes.stderr);
  const searchReport = JSON.parse(searchRes.stdout);
  assert.equal(searchReport.bom[0].id, 'job.retail.thermal-printing');

  const licRes = spawnSync(process.execPath, [QUERY_CLI, '--licence-check', '--json'], {
    cwd: DEFAULT_ROOT,
    encoding: 'utf8',
  });
  assert.equal(licRes.status, 0, licRes.stderr);
  const licReport = JSON.parse(licRes.stdout);
  assert.equal(licReport.licence_audit.passed, true);
  assert.equal(licReport.licence_audit.gpl_agpl_entries, 0);
});
