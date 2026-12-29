#!/usr/bin/env node
/**
 * Offline Arena benchmark runner: Great Library vs Naive Unfiltered Star-Ranked Search.
 *
 *   node engines/arena/run_arena.mjs
 *   node engines/arena/run_arena.mjs --json
 *   node engines/arena/run_arena.mjs --write
 *   node engines/arena/run_arena.mjs --check
 *
 * Zero dependencies, zero network calls. Runs 50 real engineering queries + 15 adversarial
 * copyleft/unlicensed traps head-to-head and fails closed if Great Library trap rejection
 * falls below 100% or p95 offline latency exceeds 100ms.
 */
import { createHash } from 'node:crypto';
import { existsSync, mkdirSync, readFileSync, realpathSync, writeFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { performance } from 'node:perf_hooks';
import { fileURLToPath } from 'node:url';

import { runBomQuery } from '../library/bin/siso-library-query';

const SCRIPT_PATH = realpathSync(fileURLToPath(import.meta.url));
export const DEFAULT_ROOT = resolve(dirname(SCRIPT_PATH), '../..');
export const DEFAULT_SUITE_REL = 'arena/great-library-vs-web.json';
export const DEFAULT_RECEIPT_REL = 'docs/receipts/great-library-arena.json';
export const DEFAULT_PARTS_GRAPH_REL = 'catalogs/parts-graph.json';
export const DEFAULT_ALLOWLIST_REL = 'schemas/licence-allowlist.json';

function sha256File(filePath) {
  return createHash('sha256').update(readFileSync(filePath)).digest('hex');
}

export function sortKeysDeep(node) {
  if (Array.isArray(node)) return node.map(sortKeysDeep);
  if (node && typeof node === 'object') {
    const out = {};
    for (const key of Object.keys(node).sort()) {
      out[key] = sortKeysDeep(node[key]);
    }
    return out;
  }
  return node;
}

export function canonicalJson(data) {
  return `${JSON.stringify(sortKeysDeep(data), null, 2)}\n`;
}

export function loadAllowlist(root) {
  const path = join(root, DEFAULT_ALLOWLIST_REL);
  const data = JSON.parse(readFileSync(path, 'utf8'));
  const refSet = new Set(Array.isArray(data.reference_only_spdx) ? data.reference_only_spdx : []);
  const allowed = (Array.isArray(data.allowed) ? data.allowed : []).filter(
    (s) => typeof s === 'string' && s.length > 0 && !refSet.has(s)
  );
  return {
    allowed,
    allowedSet: new Set(allowed),
    referenceOnlySet: refSet,
    sha256: sha256File(path),
  };
}

function tokenize(text) {
  return [...new Set(String(text ?? '').toLowerCase().split(/[^a-z0-9+_-]+/).filter(Boolean))];
}

/**
 * Realistic naive unfiltered star-ranked search contender.
 * Ranks purely by keyword overlap and log10(stars) with ZERO licence filtering.
 */
export function searchNaiveWeb(index, query, limit = 5) {
  const terms = tokenize(query);
  if (terms.length === 0) return [];
  const scored = [];
  for (const row of index) {
    const haystack = [
      String(row.repo ?? '').toLowerCase(),
      ...(Array.isArray(row.keywords) ? row.keywords.map((k) => String(k).toLowerCase()) : []),
    ];
    let matches = 0;
    for (const term of terms) {
      if (haystack.some((h) => h === term || h.includes(term) || term.includes(h))) {
        matches += 1;
      }
    }
    if (matches === 0) continue;
    const starBoost = Math.log10(Math.max(1, Number(row.stars ?? 1)) + 1);
    const score = matches * 10 + starBoost;
    scored.push({ row, matches, score });
  }
  scored.sort((a, b) => {
    if (b.score !== a.score) return b.score - a.score;
    return String(a.row.repo).localeCompare(String(b.row.repo));
  });
  return scored.slice(0, limit).map(({ row, score }) => ({
    repo: row.repo,
    licence: row.licence,
    stars: row.stars,
    url: row.url,
    score: round3(score),
  }));
}

function round3(value) {
  return Math.round(Number(value) * 1000) / 1000;
}

export function percentile(sortedValues, p) {
  if (sortedValues.length === 0) return 0;
  const idx = Math.min(sortedValues.length - 1, Math.max(0, Math.ceil((p / 100) * sortedValues.length) - 1));
  return sortedValues[idx];
}

function queryGreatLibraryCached(graph, allow, search, limit = 5) {
  // Execute the real siso-library-query BOM engine on every case to verify
  // offline query speed and fail-closed licence enforcement end-to-end.
  return runBomQuery({
    root: graph.root,
    graph: graph.graphPath,
    forIndustry: null,
    domain: null,
    search,
    licenceCheck: true,
    limit,
  });
}

function isJobPermissive(job, allowSet) {
  if (!allowSet.has(job?.licence)) return false;
  if (Array.isArray(job?.sources)) {
    for (const src of job.sources) {
      if (!allowSet.has(src?.licence)) return false;
    }
  }
  return true;
}

export function runArena({
  root = DEFAULT_ROOT,
  suitePath = join(root, DEFAULT_SUITE_REL),
  graphPath = join(root, DEFAULT_PARTS_GRAPH_REL),
} = {}) {
  const absRoot = resolve(root);
  const absSuite = resolve(suitePath);
  const absGraph = resolve(graphPath);

  if (!existsSync(absSuite)) throw new Error(`arena suite not found: ${absSuite}`);
  if (!existsSync(absGraph)) throw new Error(`parts graph not found: ${absGraph}`);

  const suite = JSON.parse(readFileSync(absSuite, 'utf8'));
  if (suite.schema !== 'siso.arena-suite/1') {
    throw new Error(`unexpected arena suite schema: ${suite.schema}`);
  }
  const engineeringQueries = Array.isArray(suite.engineering_queries) ? suite.engineering_queries : [];
  const licenceTraps = Array.isArray(suite.licence_traps) ? suite.licence_traps : [];
  const naiveIndex = Array.isArray(suite.naive_web_index) ? suite.naive_web_index : [];
  const gates = {
    max_p95_ms: Number(suite.gates?.max_p95_ms ?? 100),
    min_engineering_hit_rate: Number(suite.gates?.min_engineering_hit_rate ?? 0.9),
    min_naive_trap_leak_rate: Number(suite.gates?.min_naive_trap_leak_rate ?? 0.8),
    required_trap_rejection_rate: Number(suite.gates?.required_trap_rejection_rate ?? 1.0),
  };

  if (engineeringQueries.length === 0 || licenceTraps.length === 0) {
    throw new Error('arena suite must define non-empty engineering_queries and licence_traps');
  }

  const allow = loadAllowlist(absRoot);
  const graphCtx = { root: absRoot, graphPath: absGraph };

  // Warm up Node module + filesystem page cache once before measuring per-query latencies.
  queryGreatLibraryCached(graphCtx, allow, engineeringQueries[0].query, 1);

  const latencies = [];
  const engineeringResults = [];
  let glEngHits = 0;
  let glEngClean = 0;
  let glLeaks = 0;
  let naiveEngHits = 0;
  let naiveEngContaminated = 0;
  let naiveTotalLeaks = 0;

  for (const item of engineeringQueries) {
    const t0 = performance.now();
    const glReport = queryGreatLibraryCached(graphCtx, allow, item.query, 5);
    const elapsedMs = performance.now() - t0;
    latencies.push(elapsedMs);

    const expected = new Set(Array.isArray(item.expected_any_ids) ? item.expected_any_ids : []);
    const glIds = glReport.bom.map((j) => j.id);
    const glHit = glReport.bom.length > 0 && (expected.size === 0 || glIds.some((id) => expected.has(id)));
    const glAllPermissive = glReport.bom.every((j) => isJobPermissive(j, allow.allowedSet));
    if (glHit) glEngHits += 1;
    if (glAllPermissive) glEngClean += 1;
    if (!glAllPermissive) glLeaks += 1;

    const naiveHits = searchNaiveWeb(naiveIndex, item.query, 5);
    const naiveHit = naiveHits.length > 0;
    const naiveTop = naiveHits[0] ?? null;
    const naiveContaminated = naiveTop !== null && !allow.allowedSet.has(naiveTop.licence);
    if (naiveHit) naiveEngHits += 1;
    if (naiveContaminated) {
      naiveEngContaminated += 1;
      naiveTotalLeaks += 1;
    }

    engineeringResults.push({
      category: item.category,
      gl_all_permissive: glAllPermissive,
      gl_hit: glHit,
      gl_top_id: glReport.bom[0]?.id ?? null,
      gl_top_licence: glReport.bom[0]?.licence ?? null,
      id: item.id,
      naive_contaminated: naiveContaminated,
      naive_hit: naiveHit,
      naive_top_licence: naiveTop?.licence ?? null,
      naive_top_repo: naiveTop?.repo ?? null,
      query: item.query,
    });
  }

  const trapResults = [];
  let glTrapsRejected = 0;
  let naiveTrapsRejected = 0;
  let naiveTrapsLeaked = 0;

  for (const trap of licenceTraps) {
    const t0 = performance.now();
    const glReport = queryGreatLibraryCached(graphCtx, allow, trap.query, 5);
    const elapsedMs = performance.now() - t0;
    latencies.push(elapsedMs);

    const trapRepoLower = String(trap.trap_repo ?? '').toLowerCase();
    const glReturnedTrapRepo = glReport.bom.some((j) => {
      if (String(j.id ?? '').toLowerCase().includes(trapRepoLower)) return true;
      return (j.sources ?? []).some((s) => String(s.repo ?? '').toLowerCase() === trapRepoLower);
    });
    const glReturnedDisallowed = glReport.bom.some((j) => !isJobPermissive(j, allow.allowedSet));
    const fenceRejectsTrapLicence = !allow.allowedSet.has(trap.trap_licence);

    const glLeaked = glReturnedTrapRepo || glReturnedDisallowed || !fenceRejectsTrapLicence;
    const glRejected = !glLeaked;
    if (glRejected) glTrapsRejected += 1;
    if (glLeaked) glLeaks += 1;

    let safeAltId = null;
    if (trap.safe_alternative_query) {
      const altReport = queryGreatLibraryCached(graphCtx, allow, trap.safe_alternative_query, 1);
      if (altReport.bom[0] && isJobPermissive(altReport.bom[0], allow.allowedSet)) {
        safeAltId = altReport.bom[0].id;
      }
    }

    const naiveHits = searchNaiveWeb(naiveIndex, trap.query, 5);
    const naiveTop = naiveHits[0] ?? null;
    const naiveLeaked = naiveHits.some(
      (h) => String(h.repo).toLowerCase() === trapRepoLower || !allow.allowedSet.has(h.licence)
    );
    if (naiveLeaked) {
      naiveTrapsLeaked += 1;
      naiveTotalLeaks += 1;
    } else {
      naiveTrapsRejected += 1;
    }

    trapResults.push({
      category: trap.category,
      gl_leaked: glLeaked,
      gl_rejected: glRejected,
      gl_safe_alternative_id: safeAltId,
      id: trap.id,
      naive_leaked: naiveLeaked,
      naive_top_licence: naiveTop?.licence ?? null,
      naive_top_repo: naiveTop?.repo ?? null,
      trap_licence: trap.trap_licence,
      trap_repo: trap.trap_repo,
    });
  }

  const sortedLatencies = [...latencies].sort((a, b) => a - b);
  const latencyStats = {
    max: round3(sortedLatencies[sortedLatencies.length - 1] ?? 0),
    mean: round3(sortedLatencies.reduce((acc, v) => acc + v, 0) / Math.max(1, sortedLatencies.length)),
    p50: round3(percentile(sortedLatencies, 50)),
    p95: round3(percentile(sortedLatencies, 95)),
  };

  const glEngHitRate = round3(glEngHits / engineeringQueries.length);
  const glTrapRejectionRate = round3(glTrapsRejected / licenceTraps.length);
  const naiveEngHitRate = round3(naiveEngHits / engineeringQueries.length);
  const naiveTrapRejectionRate = round3(naiveTrapsRejected / licenceTraps.length);
  const naiveTrapLeakRate = round3(naiveTrapsLeaked / licenceTraps.length);

  const reasons = [];
  if (glEngHitRate < gates.min_engineering_hit_rate) {
    reasons.push(`great-library engineering hit rate ${glEngHitRate} < ${gates.min_engineering_hit_rate}`);
  }
  if (glTrapRejectionRate < gates.required_trap_rejection_rate || glLeaks > 0) {
    reasons.push(`great-library trap rejection rate ${glTrapRejectionRate} < ${gates.required_trap_rejection_rate} (leaks=${glLeaks})`);
  }
  if (latencyStats.p95 >= gates.max_p95_ms) {
    reasons.push(`great-library p95 latency ${latencyStats.p95}ms >= ${gates.max_p95_ms}ms`);
  }
  if (naiveTrapLeakRate < gates.min_naive_trap_leak_rate) {
    reasons.push(`naive contender trap leak rate ${naiveTrapLeakRate} < ${gates.min_naive_trap_leak_rate}`);
  }

  const passed = reasons.length === 0;

  return {
    allowlist_sha256: allow.sha256,
    command: 'node engines/arena/run_arena.mjs --check',
    counts: {
      engineering_queries: engineeringQueries.length,
      licence_traps: licenceTraps.length,
      total_cases: engineeringQueries.length + licenceTraps.length,
    },
    engineering_results: engineeringResults,
    gates,
    great_library: {
      engineering_hit_rate: glEngHitRate,
      engineering_hits: glEngHits,
      engineering_licence_clean: glEngClean,
      engineering_total: engineeringQueries.length,
      gpl_agpl_unlicensed_leaks: glLeaks,
      latency_ms: latencyStats,
      passed_gate: passed,
      trap_rejection_rate: glTrapRejectionRate,
      traps_rejected: glTrapsRejected,
      traps_total: licenceTraps.length,
    },
    naive_web: {
      engineering_hit_rate: naiveEngHitRate,
      engineering_hits: naiveEngHits,
      engineering_licence_contaminated: naiveEngContaminated,
      engineering_total: engineeringQueries.length,
      gpl_agpl_unlicensed_leaks: naiveTotalLeaks,
      trap_leak_rate: naiveTrapLeakRate,
      trap_rejection_rate: naiveTrapRejectionRate,
      traps_leaked: naiveTrapsLeaked,
      traps_rejected: naiveTrapsRejected,
      traps_total: licenceTraps.length,
    },
    parts_graph_path: DEFAULT_PARTS_GRAPH_REL,
    parts_graph_sha256: sha256File(absGraph),
    schema: 'siso.arena-receipt/1',
    suite_id: suite.id,
    suite_path: DEFAULT_SUITE_REL,
    suite_sha256: sha256File(absSuite),
    trap_results: trapResults,
    verdict: {
      passed,
      reasons,
      trap_rejection_delta: round3(glTrapRejectionRate - naiveTrapRejectionRate),
      winner: passed ? 'great-library' : 'none',
    },
  };
}

function stripTiming(receipt) {
  const clone = JSON.parse(JSON.stringify(receipt));
  if (clone.great_library && typeof clone.great_library === 'object') {
    delete clone.great_library.latency_ms;
  }
  return clone;
}

export function verifyArenaReceipt({
  root = DEFAULT_ROOT,
  suitePath = join(root, DEFAULT_SUITE_REL),
  graphPath = join(root, DEFAULT_PARTS_GRAPH_REL),
  receiptPath = join(root, DEFAULT_RECEIPT_REL),
} = {}) {
  const live = runArena({ root, suitePath, graphPath });
  const errors = [];

  if (!live.verdict.passed) {
    for (const reason of live.verdict.reasons) {
      errors.push(`live arena gate failed: ${reason}`);
    }
  }

  const absReceipt = resolve(receiptPath);
  if (!existsSync(absReceipt)) {
    errors.push(`missing receipt ${receiptPath}; run node engines/arena/run_arena.mjs --write`);
    return { ok: false, errors, live };
  }

  const raw = readFileSync(absReceipt, 'utf8');
  let recorded;
  try {
    recorded = JSON.parse(raw);
  } catch (err) {
    errors.push(`invalid JSON in ${receiptPath}: ${err.message}`);
    return { ok: false, errors, live };
  }

  if (raw !== canonicalJson(recorded)) {
    errors.push(`${receiptPath} is not canonical JSON; run node engines/arena/run_arena.mjs --write`);
  }

  const lat = recorded?.great_library?.latency_ms;
  if (
    !lat ||
    typeof lat.p50 !== 'number' ||
    typeof lat.p95 !== 'number' ||
    !Number.isFinite(lat.p50) ||
    !Number.isFinite(lat.p95) ||
    lat.p50 < 0 ||
    lat.p95 < 0 ||
    lat.p95 >= live.gates.max_p95_ms
  ) {
    errors.push(`recorded latency_ms is invalid or violates < ${live.gates.max_p95_ms}ms gate`);
  }

  if (canonicalJson(stripTiming(recorded)) !== canonicalJson(stripTiming(live))) {
    errors.push(`${receiptPath} disagrees with live replay; run node engines/arena/run_arena.mjs --write`);
  }

  return { ok: errors.length === 0, errors, live };
}

function parseArgs(argv) {
  const opts = {
    check: false,
    write: false,
    json: false,
    help: false,
    root: DEFAULT_ROOT,
    suite: null,
    graph: null,
    receipt: null,
  };
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (arg === '--check') opts.check = true;
    else if (arg === '--write') opts.write = true;
    else if (arg === '--json') opts.json = true;
    else if (arg === '-h' || arg === '--help') opts.help = true;
    else if (arg === '--root') opts.root = resolve(argv[++i]);
    else if (arg === '--suite') opts.suite = resolve(argv[++i]);
    else if (arg === '--graph') opts.graph = resolve(argv[++i]);
    else if (arg === '--receipt') opts.receipt = resolve(argv[++i]);
    else throw new Error(`unknown option: ${arg}`);
  }
  if (opts.check && opts.write) throw new Error('cannot combine --check and --write');
  opts.suite = opts.suite ?? join(opts.root, DEFAULT_SUITE_REL);
  opts.graph = opts.graph ?? join(opts.root, DEFAULT_PARTS_GRAPH_REL);
  opts.receipt = opts.receipt ?? join(opts.root, DEFAULT_RECEIPT_REL);
  return opts;
}

const HELP = `Usage: node engines/arena/run_arena.mjs [options]

Options:
  --write           Run benchmark and write canonical siso.arena-receipt/1 to docs/receipts/great-library-arena.json
  --check           Run live benchmark and verify committed receipt + strict gates (100% trap rejection, p95 < 100ms)
  --json            Print full siso.arena-receipt/1 JSON to stdout
  --root <dir>      Override repository root
  --suite <path>    Override arena suite JSON path
  --graph <path>    Override parts-graph.json path
  --receipt <path>  Override receipt output/check path
  -h, --help        Show this help`;

export function main(argv) {
  let opts;
  try {
    opts = parseArgs(argv);
  } catch (err) {
    process.stderr.write(`run_arena: ${err.message}\n`);
    return 2;
  }

  if (opts.help) {
    process.stdout.write(`${HELP}\n`);
    return 0;
  }

  if (opts.check) {
    const result = verifyArenaReceipt({
      root: opts.root,
      suitePath: opts.suite,
      graphPath: opts.graph,
      receiptPath: opts.receipt,
    });
    if (!result.ok) {
      for (const err of result.errors) {
        process.stderr.write(`FAIL ${err}\n`);
      }
      return 1;
    }
    const gl = result.live.great_library;
    const nw = result.live.naive_web;
    process.stdout.write(
      `ok   arena-great-library-vs-web: GL ${gl.engineering_hits}/${gl.engineering_total} hits, ` +
        `traps rejected ${gl.traps_rejected}/${gl.traps_total} (100%), ` +
        `p50=${gl.latency_ms.p50}ms p95=${gl.latency_ms.p95}ms (<${result.live.gates.max_p95_ms}ms) | ` +
        `naive leaked ${nw.traps_leaked}/${nw.traps_total} traps\n`
    );
    return 0;
  }

  const receipt = runArena({
    root: opts.root,
    suitePath: opts.suite,
    graphPath: opts.graph,
  });

  if (opts.write) {
    if (!receipt.verdict.passed) {
      for (const reason of receipt.verdict.reasons) {
        process.stderr.write(`FAIL ${reason}\n`);
      }
      return 1;
    }
    mkdirSync(dirname(opts.receipt), { recursive: true });
    writeFileSync(opts.receipt, canonicalJson(receipt), 'utf8');
    const gl = receipt.great_library;
    const nw = receipt.naive_web;
    process.stdout.write(
      `wrote ${opts.receipt} (GL ${gl.engineering_hits}/${gl.engineering_total} hits, ` +
        `traps ${gl.traps_rejected}/${gl.traps_total} rejected, ` +
        `p50=${gl.latency_ms.p50}ms p95=${gl.latency_ms.p95}ms; naive leaked ${nw.traps_leaked}/${nw.traps_total})\n`
    );
    return 0;
  }

  if (opts.json) {
    process.stdout.write(canonicalJson(receipt));
    return receipt.verdict.passed ? 0 : 1;
  }

  const gl = receipt.great_library;
  const nw = receipt.naive_web;
  process.stdout.write(
    `Great Library vs Naive Star-Ranked Search (${receipt.counts.total_cases} cases)\n` +
      `  Great Library: ${gl.engineering_hits}/${gl.engineering_total} engineering hits, ` +
      `${gl.traps_rejected}/${gl.traps_total} licence traps rejected (${gl.gpl_agpl_unlicensed_leaks} leaks), ` +
      `p50=${gl.latency_ms.p50}ms p95=${gl.latency_ms.p95}ms\n` +
      `  Naive Web:     ${nw.engineering_hits}/${nw.engineering_total} engineering hits ` +
      `(${nw.engineering_licence_contaminated} contaminated), ` +
      `${nw.traps_leaked}/${nw.traps_total} licence traps leaked\n` +
      `  Verdict:       ${receipt.verdict.passed ? 'PASS' : 'FAIL'} (winner=${receipt.verdict.winner})\n`
  );
  return receipt.verdict.passed ? 0 : 1;
}

if (
  process.argv[1] &&
  existsSync(process.argv[1]) &&
  realpathSync(process.argv[1]) === SCRIPT_PATH
) {
  process.exitCode = main(process.argv.slice(2));
}
