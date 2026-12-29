#!/usr/bin/env node
/**
 * Deterministic Unified Job-ID Parts Graph Compiler (siso.job-id/1).
 *
 *   node engines/library/bin/parts-graph-build.mjs
 *   node engines/library/bin/parts-graph-build.mjs --check
 *   node engines/library/bin/parts-graph-build.mjs --root <dir> --out <file>
 *
 * Zero external dependencies, offline-only. Scans catalogs/ and
 * catalogs/vertical-atlas/, hard-fails on any GPL/AGPL/reference-only/unknown
 * licence against schemas/licence-allowlist.json, validates every job entry
 * against schemas/job-id.schema.json, and writes canonical catalogs/parts-graph.json.
 */
import { existsSync, readdirSync, readFileSync, realpathSync, writeFileSync } from 'node:fs';
import { dirname, join, relative, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const SCRIPT_PATH = realpathSync(fileURLToPath(import.meta.url));
export const DEFAULT_ROOT = resolve(dirname(SCRIPT_PATH), '../../..');
const REPO_BLOB_PREFIX = 'https://github.com/siso-os/great-library/blob/main/';

const CORE_AGENCY_OS_TIER0_DOMAINS = [
  'ai/action-runtime',
  'compiler/business-spec',
  'deploy/fleet-rollout',
  'finance/bitemporal-ledger',
  'sync/offline-pos',
  'ui/verification',
];

function readJson(filePath) {
  return JSON.parse(readFileSync(filePath, 'utf8'));
}

function toPosix(relPath) {
  return relPath.split('\\').join('/');
}

function walkFiles(dir, predicate, out = []) {
  if (!existsSync(dir)) return out;
  const entries = readdirSync(dir, { withFileTypes: true }).sort((a, b) => a.name.localeCompare(b.name));
  for (const entry of entries) {
    if (entry.name.startsWith('.') || entry.name === '__pycache__' || entry.name === 'node_modules') continue;
    const full = join(dir, entry.name);
    if (entry.isDirectory()) {
      walkFiles(full, predicate, out);
    } else if (entry.isFile() && predicate(full, entry.name)) {
      out.push(full);
    }
  }
  return out;
}

export function canonicalJson(value) {
  function sortDeep(node) {
    if (Array.isArray(node)) return node.map(sortDeep);
    if (node && typeof node === 'object') {
      const sorted = {};
      for (const key of Object.keys(node).sort()) {
        sorted[key] = sortDeep(node[key]);
      }
      return sorted;
    }
    return node;
  }
  return `${JSON.stringify(sortDeep(value))}\n`;
}

export function loadAllowlist(root) {
  const allowlistPath = join(root, 'schemas', 'licence-allowlist.json');
  if (!existsSync(allowlistPath)) {
    throw new Error(`Missing licence allowlist: ${allowlistPath}`);
  }
  const data = readJson(allowlistPath);
  const allowed = Array.isArray(data.allowed) ? [...data.allowed] : [];
  const referenceOnly = Array.isArray(data.reference_only_spdx) ? [...data.reference_only_spdx] : [];
  const refSet = new Set(referenceOnly);
  const strictAllowed = allowed.filter((spdx) => typeof spdx === 'string' && spdx.length > 0 && !refSet.has(spdx));
  if (strictAllowed.length === 0) {
    throw new Error('Licence allowlist has no permitted SPDX identifiers');
  }
  return {
    schema: data.schema ?? 'great-library.licence-allowlist/1',
    allowed: strictAllowed,
    allowedSet: new Set(strictAllowed),
    referenceOnly,
    referenceOnlySet: refSet,
  };
}

function assertAllowedLicence(spdx, context, allow) {
  if (typeof spdx !== 'string' || spdx.trim().length === 0) {
    throw new Error(`Licence violation (${context}): missing SPDX licence identifier`);
  }
  if (allow.referenceOnlySet.has(spdx)) {
    throw new Error(`Licence violation (${context}): ${spdx} is reference-only and forbidden in parts-graph`);
  }
  if (!allow.allowedSet.has(spdx)) {
    throw new Error(`Licence violation (${context}): ${spdx} is outside schemas/licence-allowlist.json`);
  }
  return spdx;
}

function slugifyDomain(raw) {
  const clean = String(raw ?? 'general')
    .toLowerCase()
    .replace(/[^a-z0-9._/-]+/g, '-')
    .replace(/^[^a-z0-9]+/, '')
    .replace(/-+/g, '-')
    .replace(/[-/]+$/, '');
  return clean || 'general';
}

function inferIndustriesForShard(row) {
  const pillar = row.pillar;
  const sub = String(row.sub_pillar ?? '').toLowerCase();
  const id = String(row.id ?? '').toLowerCase();
  const out = new Set();

  if (pillar === 'agency-os') {
    if (sub.includes('pos') || sub.includes('sync') || id.includes('pos')) {
      out.add('shop-retail');
      out.add('vn-retail-shop');
    }
    if (
      sub.includes('finance') ||
      sub.includes('bi') ||
      sub.includes('workflow') ||
      sub.includes('compiler') ||
      sub.includes('edge') ||
      sub.includes('ui') ||
      sub.includes('ai') ||
      sub.includes('runtime') ||
      sub.includes('deploy') ||
      sub.includes('packs') ||
      sub.includes('migration')
    ) {
      out.add('shop-retail');
      out.add('vn-retail-shop');
      out.add('agency');
    }
    if (sub.includes('product') || sub.includes('distribution') || sub.includes('rendering')) {
      out.add('agency');
    }
  }

  if (out.size === 0) {
    out.add('cross-industry');
  }
  return [...out].sort();
}

function inferIndustriesForShelfEntry(shelfId, entry) {
  const tags = Array.isArray(entry.tags) ? entry.tags.map((t) => String(t).toLowerCase()) : [];
  const summary = String(entry.summary ?? '').toLowerCase();
  const out = new Set();

  if (shelfId === 'rust-db-media') {
    if (tags.includes('media') || tags.includes('streaming') || tags.includes('webrtc')) {
      out.add('agency');
    }
    if (tags.includes('postgres') || tags.includes('sql') || tags.includes('security')) {
      out.add('shop-retail');
      out.add('vn-retail-shop');
      out.add('agency');
    }
  } else if (shelfId === 'sit-on-top-atlas') {
    if (tags.some((t) => t.includes('commerce') || t.includes('finance') || t.includes('geo') || t.includes('retail'))) {
      out.add('shop-retail');
      out.add('vn-retail-shop');
    }
    if (tags.some((t) => t.includes('marketing') || t.includes('media') || t.includes('finance') || t.includes('company'))) {
      out.add('agency');
    }
  } else if (shelfId === 'architecture-patterns') {
    if (entry.pillar === 'agency-os' || summary.includes('tenant') || summary.includes('module')) {
      out.add('shop-retail');
      out.add('vn-retail-shop');
      out.add('agency');
    }
  }

  if (out.size === 0) {
    out.add('cross-industry');
  }
  return [...out].sort();
}

function inferDomainForShelfEntry(shelfId, entry) {
  const tags = Array.isArray(entry.tags) ? entry.tags : [];
  const subvertical = tags.find((t) => typeof t === 'string' && t.startsWith('subvertical:'));
  if (subvertical) return slugifyDomain(subvertical.slice('subvertical:'.length));
  const domainTag = tags.find((t) => typeof t === 'string' && t.startsWith('domain:'));
  if (domainTag) return slugifyDomain(domainTag.slice('domain:'.length));
  return slugifyDomain(shelfId);
}

function trimSummary(text, maxLen = 160) {
  if (typeof text !== 'string') return undefined;
  const clean = text.replace(/\s+/g, ' ').trim();
  if (!clean) return undefined;
  if (clean.length <= maxLen) return clean;
  const cut = clean.slice(0, maxLen - 1);
  const space = cut.lastIndexOf(' ');
  return `${(space > 80 ? cut.slice(0, space) : cut).trimEnd()}…`;
}

function extractGithubRepo(url) {
  if (typeof url !== 'string') return null;
  const match = /^https:\/\/github\.com\/([A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+)/.exec(url);
  return match ? match[1].replace(/\.git$/, '') : null;
}

export function validateJobEntry(entry, allow) {
  const errors = [];
  const required = ['id', 'domain', 'industries', 'title', 'licence', 'status', 'sources', 'replaces', 'evidence_paths'];
  for (const field of required) {
    if (!(field in entry)) errors.push(`missing required field ${field}`);
  }
  if (typeof entry.id !== 'string' || !/^[a-z0-9][a-z0-9:._/-]+$/.test(entry.id)) {
    errors.push(`invalid id ${JSON.stringify(entry.id)}`);
  }
  if (typeof entry.domain !== 'string' || !/^[a-z0-9][a-z0-9._/-]+$/.test(entry.domain)) {
    errors.push(`invalid domain ${JSON.stringify(entry.domain)}`);
  }
  if (!Array.isArray(entry.industries) || entry.industries.length === 0) {
    errors.push('industries must be a non-empty array');
  } else {
    for (const ind of entry.industries) {
      if (typeof ind !== 'string' || !/^[a-z0-9][a-z0-9-]+$/.test(ind)) {
        errors.push(`invalid industry slug ${JSON.stringify(ind)}`);
      }
    }
  }
  if (typeof entry.title !== 'string' || entry.title.trim().length === 0) {
    errors.push('title must be a non-empty string');
  }
  if (!allow.allowedSet.has(entry.licence)) {
    errors.push(`licence ${JSON.stringify(entry.licence)} is not in strict allowlist`);
  }
  if (!['wired', 'ready', 'unwired', 'pointer'].includes(entry.status)) {
    errors.push(`invalid status ${JSON.stringify(entry.status)}`);
  }
  if (!Array.isArray(entry.sources)) {
    errors.push('sources must be an array');
  } else {
    for (const [idx, src] of entry.sources.entries()) {
      if (!src || typeof src !== 'object') {
        errors.push(`sources[${idx}] must be an object`);
        continue;
      }
      if (typeof src.shelf !== 'string' || src.shelf.length === 0) {
        errors.push(`sources[${idx}].shelf missing`);
      }
      if (!allow.allowedSet.has(src.licence)) {
        errors.push(`sources[${idx}].licence ${JSON.stringify(src.licence)} is not in strict allowlist`);
      }
    }
  }
  if (!Array.isArray(entry.replaces)) {
    errors.push('replaces must be an array');
  }
  if (!Array.isArray(entry.evidence_paths) || entry.evidence_paths.length === 0) {
    errors.push('evidence_paths must be a non-empty array');
  }
  if (errors.length > 0) {
    throw new Error(`Invalid job entry ${entry.id ?? '<unknown>'}: ${errors.join('; ')}`);
  }
}

export function buildPartsGraph(root = DEFAULT_ROOT) {
  const repoRoot = resolve(root);
  const allow = loadAllowlist(repoRoot);
  const catalogsDir = join(repoRoot, 'catalogs');
  if (!existsSync(catalogsDir)) {
    throw new Error(`Missing catalogs directory: ${catalogsDir}`);
  }

  const jobsById = new Map();
  const shelfCounts = {};
  const excludedPointerShelves = [];
  let excludedShardReferences = 0;
  const tier0Shards = [];

  function addJob(job) {
    validateJobEntry(job, allow);
    if (jobsById.has(job.id)) {
      throw new Error(`Duplicate job_id in parts graph: ${job.id}`);
    }
    jobsById.set(job.id, job);
  }

  // 1. Vertical Market Atlas catalogs (highest priority canonical job IDs)
  const verticalDir = join(catalogsDir, 'vertical-atlas');
  if (existsSync(verticalDir)) {
    const manifestPath = join(verticalDir, 'manifest.json');
    if (existsSync(manifestPath)) {
      const m = readJson(manifestPath);
      assertAllowedLicence(m.licence, 'catalogs/vertical-atlas/manifest.json', allow);
    }
    const verticalFiles = readdirSync(verticalDir)
      .filter((name) => name.endsWith('.json') && name !== 'manifest.json')
      .sort((a, b) => a.localeCompare(b));

    let verticalCount = 0;
    for (const fileName of verticalFiles) {
      const fullPath = join(verticalDir, fileName);
      const relPath = toPosix(relative(repoRoot, fullPath));
      const doc = readJson(fullPath);
      assertAllowedLicence(doc.licence, relPath, allow);
      const industrySlugs = Array.isArray(doc.industry_slugs) ? [...new Set(doc.industry_slugs)].sort() : [];
      if (industrySlugs.length === 0) {
        throw new Error(`${relPath}: missing industry_slugs`);
      }
      const caps = Array.isArray(doc.capabilities) ? doc.capabilities : [];
      for (const cap of caps) {
        const capLicence = assertAllowedLicence(cap.licence, `${relPath}#${cap.job_id}`, allow);
        const sources = [
          {
            shelf: 'vertical-atlas',
            url: `${REPO_BLOB_PREFIX}${relPath}`,
            role: 'vertical-spec',
            licence: capLicence,
          },
        ];
        const pkgs = Array.isArray(cap.recommended_packages) ? cap.recommended_packages : [];
        for (const pkg of pkgs) {
          const pkgLicence = assertAllowedLicence(pkg.licence, `${relPath}#${cap.job_id}:${pkg.repo ?? pkg.name}`, allow);
          const src = {
            shelf: 'vertical-atlas',
            licence: pkgLicence,
          };
          if (pkg.repo) src.repo = pkg.repo;
          if (pkg.url) src.url = pkg.url;
          if (pkg.role) src.role = pkg.role;
          sources.push(src);
        }
        const evidence = Array.isArray(cap.evidence_paths) && cap.evidence_paths.length > 0
          ? [...new Set([relPath, ...cap.evidence_paths])].sort()
          : [relPath];
        for (const ev of evidence) {
          if (!existsSync(join(repoRoot, ev))) {
            throw new Error(`${relPath}#${cap.job_id}: evidence_path does not exist: ${ev}`);
          }
        }
        addJob({
          id: cap.job_id,
          domain: slugifyDomain(cap.domain),
          industries: industrySlugs,
          title: cap.title,
          summary: cap.summary,
          kind: 'vertical-capability',
          pillar: 'agency-os',
          tier: typeof cap.tier === 'number' ? cap.tier : 0,
          licence: capLicence,
          status: cap.status ?? 'ready',
          sources,
          replaces: Array.isArray(cap.replaces) ? [...cap.replaces].sort() : [],
          evidence_paths: evidence,
        });
        verticalCount += 1;
      }
    }
    shelfCounts['vertical-atlas'] = verticalCount;
  }

  // 2. Scan all other shelf directories deterministically
  const shelfDirs = readdirSync(catalogsDir, { withFileTypes: true })
    .filter((entry) => entry.isDirectory() && !entry.name.startsWith('.') && entry.name !== 'vertical-atlas')
    .map((entry) => entry.name)
    .sort((a, b) => a.localeCompare(b));

  for (const shelfId of shelfDirs) {
    const shelfDir = join(catalogsDir, shelfId);
    const manifestPath = join(shelfDir, 'manifest.json');
    if (!existsSync(manifestPath)) continue;
    const manifest = readJson(manifestPath);
    const manifestRel = `catalogs/${shelfId}/manifest.json`;

    if (manifest.state === 'pointer' && !allow.allowedSet.has(manifest.licence)) {
      excludedPointerShelves.push({
        shelf: shelfId,
        reason: 'pointer_outside_strict_permissive_allowlist',
      });
      shelfCounts[shelfId] = 0;
      continue;
    }

    const shelfLicence = assertAllowedLicence(manifest.licence, manifestRel, allow);
    let count = 0;

    // 2a. Shard shelves (frontier-patterns, architecture-patterns)
    const shardsDir = join(shelfDir, 'shards');
    if (existsSync(shardsDir)) {
      let curatedByShard = null;
      const entriesPath = join(shelfDir, 'entries.json');
      if (shelfId === 'architecture-patterns' && existsSync(entriesPath)) {
        const entriesDoc = readJson(entriesPath);
        curatedByShard = new Map((entriesDoc.entries ?? []).map((e) => [e.shard, e]));
      }

      const shardFiles = walkFiles(shardsDir, (_full, name) => name.endsWith('.shard.json'));
      for (const file of shardFiles) {
        const row = readJson(file);
        if (row.stage === 'cut') continue;
        const relPath = toPosix(relative(repoRoot, file));
        const relToShelf = toPosix(relative(shelfDir, file));
        const shardLicence = assertAllowedLicence(row.licence ?? shelfLicence, relPath, allow);

        if (curatedByShard !== null) {
          const curated = curatedByShard.get(relToShelf);
          if (curated?.citation?.licence) {
            assertAllowedLicence(curated.citation.licence, `${entriesPath}#${curated.id}`, allow);
          }
        }

        const sources = [
          {
            shelf: shelfId,
            url: `${REPO_BLOB_PREFIX}${relPath}`,
            role: 'shard',
            licence: shardLicence,
          },
        ];
        for (const src of Array.isArray(row.sources) ? row.sources : []) {
          if (typeof src?.licence === 'string' && allow.allowedSet.has(src.licence)) {
            const item = { shelf: shelfId, licence: src.licence };
            if (typeof src.ref === 'string' && src.ref.startsWith('https://')) {
              item.url = src.ref;
              const repo = extractGithubRepo(src.ref);
              if (repo) item.repo = repo;
            }
            sources.push(item);
          } else {
            excludedShardReferences += 1;
          }
        }

        const wired = Array.isArray(row.wired_in) && row.wired_in.length > 0;
        const jobId = `shard.${row.id}`;
        const job = {
          id: jobId,
          domain: slugifyDomain(row.sub_pillar ?? shelfId),
          industries: inferIndustriesForShard(row),
          title: row.title,
          summary: trimSummary(row.why_10x, 160),
          kind: 'shard',
          pillar: row.pillar,
          tier: row.tier,
          licence: shardLicence,
          status: wired ? 'wired' : 'unwired',
          sources,
          replaces: [],
          evidence_paths: [relPath],
        };
        addJob(job);
        count += 1;

        if (row.tier === 0) {
          tier0Shards.push({
            id: row.id,
            job_id: jobId,
            pillar: row.pillar,
            sub_pillar: row.sub_pillar,
            stage: row.stage,
            wired,
            wired_in_count: Array.isArray(row.wired_in) ? row.wired_in.length : 0,
            licence: shardLicence,
            evidence_path: relPath,
          });
        }
      }
      // architecture-patterns uses entries.json as the index of its shards. Other shard shelves list repositories there.
      if (shelfId === 'architecture-patterns' || !existsSync(join(shelfDir, 'entries.json'))) {
        shelfCounts[shelfId] = count;
        continue;
      }
    }

    // 2b. Curated entries.json shelves
    const entriesPath = join(shelfDir, 'entries.json');
    if (existsSync(entriesPath)) {
      const entriesRel = `catalogs/${shelfId}/entries.json`;
      const doc = readJson(entriesPath);
      const entries = Array.isArray(doc.entries) ? doc.entries : [];
      for (const entry of entries) {
        const spdx = assertAllowedLicence(
          entry?.citation?.licence ?? entry?.licence ?? shelfLicence,
          `${entriesRel}#${entry.id}`,
          allow
        );
        const src = {
          shelf: shelfId,
          licence: spdx,
        };
        if (typeof entry?.citation?.url === 'string' && entry.citation.url.startsWith('https://')) {
          src.url = entry.citation.url;
          const repo = extractGithubRepo(entry.citation.url);
          if (repo) src.repo = repo;
        }
        if (typeof entry?.citation?.commit === 'string' && /^[0-9a-f]{40}$/.test(entry.citation.commit)) {
          src.commit = entry.citation.commit;
        }

        const job = {
          id: `part.${entry.id}`,
          domain: inferDomainForShelfEntry(shelfId, entry),
          industries: inferIndustriesForShelfEntry(shelfId, entry),
          title: entry.title,
          summary: trimSummary(entry.summary, 140),
          kind: 'catalog-part',
          licence: spdx,
          status: 'ready',
          sources: [src],
          replaces: [],
          evidence_paths: [entriesRel],
        };
        if (entry.pillar) job.pillar = entry.pillar;
        addJob(job);
        count += 1;
      }
      shelfCounts[shelfId] = count;
      continue;
    }

    // 2c. UI Hub looks.json
    if (shelfId === 'ui-hub' && existsSync(join(shelfDir, 'looks.json'))) {
      const looksRel = 'catalogs/ui-hub/looks.json';
      const looksDoc = readJson(join(shelfDir, 'looks.json'));
      const looksLicence = assertAllowedLicence(looksDoc.licence ?? shelfLicence, looksRel, allow);
      const looks = Array.isArray(looksDoc.looks) ? looksDoc.looks : [];
      const srcBase = {
        shelf: 'ui-hub',
        licence: looksLicence,
      };
      if (typeof looksDoc.from === 'string' && looksDoc.from.startsWith('https://')) {
        srcBase.url = looksDoc.from;
        const repo = extractGithubRepo(looksDoc.from);
        if (repo) srcBase.repo = repo;
      }
      if (typeof looksDoc.commit === 'string' && /^[0-9a-f]{40}$/.test(looksDoc.commit)) {
        srcBase.commit = looksDoc.commit;
      }
      addJob({
        id: 'job.ui.design-looks-catalog',
        domain: 'ui-design-system',
        industries: ['agency', 'cross-industry', 'shop-retail', 'vn-retail-shop'],
        title: `Curated UI Design Looks (${looks.length} MIT tokens)`,
        summary: `Curated MIT design tokens across ${looks.length} reference looks (color, surface, radius, typography) for rapid white-label storefront and portal theming.`,
        kind: 'ui-kit',
        pillar: 'agency-os',
        tier: 1,
        licence: looksLicence,
        status: 'ready',
        sources: [srcBase],
        replaces: ['custom-brand-token-sheets'],
        evidence_paths: [looksRel, manifestRel],
      });
      count += 1;
      shelfCounts[shelfId] = count;
      continue;
    }

    // 2d. Other permissive shelves (books, declassified, god-questions, ideas, people-graph, world-graph)
    addJob({
      id: `shelf.${shelfId}`,
      domain: slugifyDomain(shelfId),
      industries: ['cross-industry'],
      title: manifest.title ?? shelfId,
      summary: trimSummary(manifest.what ?? shelfId, 160),
      kind: 'shelf-reference',
      licence: shelfLicence,
      status: manifest.state === 'pointer' ? 'pointer' : 'ready',
      sources: [
        {
          shelf: shelfId,
          url: manifest.pointer?.url ?? `${REPO_BLOB_PREFIX}${manifestRel}`,
          licence: shelfLicence,
        },
      ],
      replaces: [],
      evidence_paths: [manifestRel],
    });
    count += 1;
    shelfCounts[shelfId] = count;
  }

  const jobs = [...jobsById.values()].sort((a, b) => a.id.localeCompare(b.id));
  const sortedTier0 = tier0Shards.sort((a, b) => a.id.localeCompare(b.id));
  const agencyTier0 = sortedTier0.filter((s) => s.pillar === 'agency-os');
  const agencyTier0Domains = new Set(agencyTier0.map((s) => s.sub_pillar));
  const missingCoreDomains = CORE_AGENCY_OS_TIER0_DOMAINS.filter((d) => !agencyTier0Domains.has(d));

  const industriesIndex = {};
  const domainsSet = new Set();
  for (const job of jobs) {
    domainsSet.add(job.domain);
    for (const ind of job.industries) {
      industriesIndex[ind] = (industriesIndex[ind] ?? 0) + 1;
    }
  }

  return {
    schema: 'siso.parts-graph/1',
    job_schema: 'siso.job-id/1',
    generated_by: 'engines/library/bin/parts-graph-build.mjs',
    licence_fence: {
      schema: allow.schema,
      allowed_spdx: allow.allowed,
      gpl_agpl_entries: 0,
      excluded_pointer_shelves: excludedPointerShelves,
      excluded_shard_references: excludedShardReferences,
    },
    counts: {
      jobs: jobs.length,
      domains: domainsSet.size,
      shelves: Object.keys(shelfCounts).length,
      by_shelf: shelfCounts,
      by_industry: industriesIndex,
    },
    tier0_wiring_audit: {
      total_tier0_shards: sortedTier0.length,
      wired_tier0_shards: sortedTier0.filter((s) => s.wired).length,
      unwired_tier0_shards: sortedTier0.filter((s) => !s.wired).length,
      core_agency_os_domains_required: CORE_AGENCY_OS_TIER0_DOMAINS,
      core_agency_os_domains_missing: missingCoreDomains,
      core_agency_os_coverage_complete: missingCoreDomains.length === 0,
      agency_os_tier0_shards: agencyTier0,
    },
    jobs,
  };
}

function parseArgs(argv) {
  const opts = { root: DEFAULT_ROOT, out: null, check: false, json: false };
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (arg === '--check') opts.check = true;
    else if (arg === '--json') opts.json = true;
    else if (arg === '--root' && argv[i + 1]) opts.root = resolve(argv[++i]);
    else if (arg === '--out' && argv[i + 1]) opts.out = resolve(argv[++i]);
    else if (arg === '-h' || arg === '--help') {
      console.log('Usage: parts-graph-build.mjs [--root <dir>] [--out <file>] [--check] [--json]');
      process.exit(0);
    } else {
      throw new Error(`Unknown argument: ${arg}`);
    }
  }
  if (!opts.out) opts.out = join(opts.root, 'catalogs', 'parts-graph.json');
  return opts;
}

function main(argv) {
  try {
    const opts = parseArgs(argv);
    const graph = buildPartsGraph(opts.root);
    const encoded = canonicalJson(graph);

    if (opts.check) {
      if (!existsSync(opts.out)) {
        console.error(`FAIL missing ${opts.out}: run node engines/library/bin/parts-graph-build.mjs`);
        return 1;
      }
      const actual = readFileSync(opts.out, 'utf8');
      if (actual !== encoded) {
        console.error(`FAIL ${opts.out} is out of date: run node engines/library/bin/parts-graph-build.mjs`);
        return 1;
      }
      if (opts.json) {
        console.log(JSON.stringify({ ok: true, jobs: graph.counts.jobs, tier0: graph.tier0_wiring_audit }));
      } else {
        console.log(`ok   catalogs/parts-graph.json (${graph.counts.jobs} jobs, ${graph.counts.domains} domains, 0 licence violations)`);
      }
      return 0;
    }

    writeFileSync(opts.out, encoded, 'utf8');
    if (opts.json) {
      console.log(JSON.stringify({ wrote: opts.out, bytes: Buffer.byteLength(encoded), counts: graph.counts }));
    } else {
      console.log(`wrote ${opts.out} (${Buffer.byteLength(encoded)} bytes, ${graph.counts.jobs} jobs)`);
    }
    return 0;
  } catch (err) {
    console.error(`parts-graph-build: ${err.message}`);
    return 1;
  }
}

const isEntry = process.argv[1] && realpathSync(resolve(process.argv[1])) === SCRIPT_PATH;
if (isEntry) {
  process.exitCode = main(process.argv.slice(2));
}
