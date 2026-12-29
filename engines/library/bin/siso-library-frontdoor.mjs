#!/usr/bin/env node
/**
 * Front-Door README live collection counter and relative dead-link gate.
 *
 *   node engines/library/bin/siso-library-frontdoor.mjs --write
 *   node engines/library/bin/siso-library-frontdoor.mjs --check
 *   node engines/library/bin/siso-library-frontdoor.mjs --json
 *
 * Zero network calls and zero external dependencies: every count is computed
 * directly from tracked/on-disk files under the repository root.
 */
import { existsSync, readdirSync, readFileSync, realpathSync, writeFileSync } from 'node:fs';
import { dirname, join, relative, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

export const START_MARKER = '<!-- frontdoor-counts:start -->';
export const END_MARKER = '<!-- frontdoor-counts:end -->';

const SCRIPT_PATH = realpathSync(fileURLToPath(import.meta.url));
export const DEFAULT_ROOT = resolve(dirname(SCRIPT_PATH), '../../..');
const SOURCE_PREFIX = 'https://github.com/siso-os/great-library/blob/main/';

function readJson(filePath) {
  return JSON.parse(readFileSync(filePath, 'utf8'));
}

function walkFiles(dir, predicate, out = []) {
  if (!existsSync(dir)) return out;
  for (const entry of readdirSync(dir, { withFileTypes: true }).sort((a, b) => a.name.localeCompare(b.name))) {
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

function toPosix(relPath) {
  return relPath.split('\\').join('/');
}

function fmt(n) {
  return Number(n).toLocaleString('en-US');
}

function countShardShelf(root, shelfId, manifestLicence, allowedSet) {
  const shelfDir = join(root, 'catalogs', shelfId);
  const shardsDir = join(shelfDir, 'shards');
  const shardFiles = walkFiles(shardsDir, (_full, name) => name.endsWith('.shard.json'));

  let curated = null;
  if (shelfId === 'architecture-patterns' && existsSync(join(shelfDir, 'entries.json'))) {
    const entriesDoc = readJson(join(shelfDir, 'entries.json'));
    curated = new Map((entriesDoc.entries ?? []).map((entry) => [entry.shard, entry]));
  }

  let activeShards = 0;
  let cutShards = 0;
  let wiredShards = 0;
  let unwiredShards = 0;
  let reusableShards = 0;
  let excludedShards = 0;
  let reasoningBullets = 0;
  let reusableReferences = 0;
  let excludedReferences = 0;

  for (const file of shardFiles) {
    const row = readJson(file);
    if (row.stage === 'cut') {
      cutShards += 1;
      continue;
    }
    activeShards += 1;

    const relToShelf = toPosix(relative(shelfDir, file));
    const expectedUrl = `${SOURCE_PREFIX}catalogs/${shelfId}/${relToShelf}`;
    let effectiveLicence = row.licence === undefined || row.licence === manifestLicence ? manifestLicence : null;
    if (curated !== null) {
      const entry = curated.get(relToShelf) ?? {};
      const citation = entry.citation ?? {};
      if (citation.url !== expectedUrl || citation.licence !== manifestLicence) {
        effectiveLicence = null;
      }
    }

    if (!effectiveLicence || !allowedSet.has(effectiveLicence)) {
      excludedShards += 1;
      continue;
    }

    reusableShards += 1;
    if (Array.isArray(row.wired_in) && row.wired_in.length > 0) {
      wiredShards += 1;
    } else {
      unwiredShards += 1;
    }

    const bullets = Array.isArray(row.reasoning) ? row.reasoning.length : 0;
    reasoningBullets += bullets;

    // Background references carry independent rights and never inherit the shelf licence.
    const sources = Array.isArray(row.sources) ? row.sources : [];
    for (const src of sources) {
      if (typeof src?.licence === 'string' && allowedSet.has(src.licence)) {
        reusableReferences += 1;
      } else {
        excludedReferences += 1;
      }
    }
  }

  return {
    activeShards,
    cutShards,
    wiredShards,
    unwiredShards,
    reusableShards,
    excludedShards,
    reasoningBullets,
    reusableReferences,
    excludedReferences,
    curatedEntries: curated ? curated.size : 0,
  };
}

function countEntriesShelf(entriesPath, allowedSet) {
  const doc = readJson(entriesPath);
  const entries = Array.isArray(doc.entries) ? doc.entries : [];
  let reusable = 0;
  let excluded = 0;
  for (const entry of entries) {
    const spdx = entry?.citation?.licence ?? entry?.licence ?? null;
    if (typeof spdx === 'string' && allowedSet.has(spdx)) {
      reusable += 1;
    } else {
      excluded += 1;
    }
  }
  return { total: entries.length, reusable, excluded };
}

function countGodQuestions(shelfDir) {
  const crownPath = join(shelfDir, 'tier-0-crown-12.json');
  const crown = existsSync(crownPath) ? (readJson(crownPath).questions ?? []).length : 0;
  const tier1Files = walkFiles(join(shelfDir, 'tier-1'), (_full, name) => name.endsWith('.jsonl'));
  let tier1 = 0;
  for (const file of tier1Files) {
    const lines = readFileSync(file, 'utf8').split('\n').filter((line) => line.trim().length > 0);
    tier1 += lines.length;
  }
  const tier2Path = join(shelfDir, 'tier-2-pointers.json');
  const tier2 = existsSync(tier2Path) ? (readJson(tier2Path).experiments ?? []).length : 0;
  return {
    crown,
    tier1Bundles: tier1Files.length,
    tier1,
    totalHeld: crown + tier1,
    tier2Pointers: tier2,
  };
}

export function computeCounts(root = DEFAULT_ROOT) {
  const repoRoot = resolve(root);
  const allowlistPath = join(repoRoot, 'schemas', 'licence-allowlist.json');
  if (!existsSync(allowlistPath)) {
    throw new Error(`Missing licence allowlist: ${allowlistPath}`);
  }
  const allowlist = readJson(allowlistPath);
  const allowedSpdx = Array.isArray(allowlist.allowed) ? [...allowlist.allowed] : [];
  const referenceOnlySpdx = Array.isArray(allowlist.reference_only_spdx) ? [...allowlist.reference_only_spdx] : [];
  const allowedSet = new Set(allowedSpdx);

  const catalogsDir = join(repoRoot, 'catalogs');
  if (!existsSync(catalogsDir)) {
    throw new Error(`Missing catalogs directory: ${catalogsDir}`);
  }

  const shelfDirs = readdirSync(catalogsDir, { withFileTypes: true })
    .filter((entry) => entry.isDirectory() && !entry.name.startsWith('.'))
    .map((entry) => entry.name)
    .sort((a, b) => a.localeCompare(b));

  const shardsTotal = {
    active: 0,
    cut: 0,
    wired: 0,
    unwired: 0,
    reusable: 0,
    excluded: 0,
    reasoningBullets: 0,
    reusableReferences: 0,
    excludedReferences: 0,
    shelves: {},
  };

  const modulesTotal = {
    shelves: 0,
    total: 0,
    reusable: 0,
    excluded: 0,
  };

  const stateCounts = { 'held-here': 0, pointer: 0, template: 0 };
  const collections = [];

  for (const shelfId of shelfDirs) {
    const shelfDir = join(catalogsDir, shelfId);
    const manifestPath = join(shelfDir, 'manifest.json');
    if (!existsSync(manifestPath)) continue;
    const manifest = readJson(manifestPath);
    const state = manifest.state ?? 'unknown';
    const licence = manifest.licence ?? 'unknown';
    if (Object.hasOwn(stateCounts, state)) {
      stateCounts[state] += 1;
    }

    const link = existsSync(join(shelfDir, 'README.md'))
      ? `catalogs/${shelfId}/README.md`
      : `catalogs/${shelfId}`;

    let heldSummary = '';
    const detail = {};

    if (existsSync(join(shelfDir, 'shards'))) {
      const s = countShardShelf(repoRoot, shelfId, licence, allowedSet);
      shardsTotal.active += s.activeShards;
      shardsTotal.cut += s.cutShards;
      shardsTotal.wired += s.wiredShards;
      shardsTotal.unwired += s.unwiredShards;
      shardsTotal.reusable += s.reusableShards;
      shardsTotal.excluded += s.excludedShards;
      shardsTotal.reasoningBullets += s.reasoningBullets;
      shardsTotal.reusableReferences += s.reusableReferences;
      shardsTotal.excludedReferences += s.excludedReferences;
      shardsTotal.shelves[shelfId] = s;
      Object.assign(detail, s);
      heldSummary = `${fmt(s.reusableShards)} active shards, ${fmt(s.reasoningBullets)} reasoning bullets`;
      if (s.excludedShards > 0) {
        heldSummary += ` (${fmt(s.excludedShards)} excluded)`;
      }
      // architecture-patterns uses entries.json as the index of its shards. Other shard shelves list repositories there.
      if (shelfId !== 'architecture-patterns' && existsSync(join(shelfDir, 'entries.json'))) {
        const e = countEntriesShelf(join(shelfDir, 'entries.json'), allowedSet);
        modulesTotal.shelves += 1;
        modulesTotal.total += e.total;
        modulesTotal.reusable += e.reusable;
        modulesTotal.excluded += e.excluded;
        detail.modules = e;
        heldSummary += `, ${fmt(e.reusable)} licence-checked modules`;
        if (e.excluded > 0) {
          heldSummary += ` (${fmt(e.excluded)} excluded)`;
        }
      }
    } else if (existsSync(join(shelfDir, 'entries.json'))) {
      const e = countEntriesShelf(join(shelfDir, 'entries.json'), allowedSet);
      modulesTotal.shelves += 1;
      modulesTotal.total += e.total;
      modulesTotal.reusable += e.reusable;
      modulesTotal.excluded += e.excluded;
      Object.assign(detail, e);
      heldSummary = `${fmt(e.reusable)} licence-checked modules`;
      if (e.excluded > 0) {
        heldSummary += ` (${fmt(e.excluded)} excluded)`;
      }
    } else if (shelfId === 'god-questions') {
      const gq = countGodQuestions(shelfDir);
      Object.assign(detail, gq);
      heldSummary = `${fmt(gq.totalHeld)} questions (${fmt(gq.crown)} crown, ${fmt(gq.tier1)} Tier 1 in ${fmt(gq.tier1Bundles)} bundles; ${fmt(gq.tier2Pointers)} Tier-2 pointers)`;
    } else if (shelfId === 'ui-hub' && existsSync(join(shelfDir, 'looks.json'))) {
      const looks = (readJson(join(shelfDir, 'looks.json')).looks ?? []).length;
      detail.looks = looks;
      heldSummary = `${fmt(looks)} curated looks`;
    } else if (shelfId === 'declassified' && existsSync(join(shelfDir, 'collections.json'))) {
      const colCount = (readJson(join(shelfDir, 'collections.json')).collections ?? []).length;
      const sourcesList = existsSync(join(shelfDir, 'source-index.json'))
        ? (readJson(join(shelfDir, 'source-index.json')).sources ?? [])
        : [];
      const officialCount = sourcesList.filter((s) => s.official === true).length;
      detail.collections = colCount;
      detail.sources = sourcesList.length;
      detail.officialSources = officialCount;
      detail.total = colCount + sourcesList.length;
      heldSummary = `${fmt(detail.total)} records (${fmt(colCount)} collections, ${fmt(sourcesList.length)} sources, ${fmt(officialCount)} official)`;
    } else if (shelfId === 'books') {
      const schemas = walkFiles(join(shelfDir, 'manifests', 'schemas'), (_full, name) => name.endsWith('.json'));
      detail.manifestSchemas = schemas.length;
      heldSummary = `${fmt(schemas.length)} manifest schemas held here (index pointer in manifest)`;
    } else if (shelfId === 'people-graph') {
      const ddl = walkFiles(join(shelfDir, 'schema', 'v3', 'ddl'), (_full, name) => name.endsWith('.sql'));
      const samples = walkFiles(join(shelfDir, 'schema', 'v3', 'sample'), (_full, name) => name.endsWith('.sql'));
      detail.realPeople = Number(manifest.entries ?? 0);
      detail.v3DdlFiles = ddl.length;
      detail.v3SampleFiles = samples.length;
      heldSummary = `${fmt(detail.realPeople)} real people (schema & synthetic fixtures only: ${fmt(ddl.length)} DDL, ${fmt(samples.length)} samples)`;
    } else if (shelfId === 'vertical-atlas') {
      const catFiles = walkFiles(shelfDir, (_full, name) => name.endsWith('.json') && name !== 'manifest.json');
      let capabilities = 0;
      for (const file of catFiles) {
        const doc = readJson(file);
        capabilities += Array.isArray(doc.capabilities) ? doc.capabilities.length : 0;
      }
      detail.catalogs = catFiles.length;
      detail.capabilities = capabilities;
      heldSummary = `${fmt(catFiles.length)} white-label catalogs (${fmt(capabilities)} capabilities)`;
    } else if (shelfId === 'os-coverage-map' && existsSync(join(shelfDir, 'os-map.json'))) {
      const { systems } = readJson(join(shelfDir, 'os-map.json'));
      detail.systems = systems.length;
      detail.subdomains = systems.reduce((n, system) => n + system.subdomains.length, 0);
      heldSummary = `${fmt(detail.systems)} operating systems (${fmt(detail.subdomains)} subdomains)`;
    } else if (existsSync(join(shelfDir, 'index.json')) && readJson(join(shelfDir, 'index.json')).schema === 'great-library.os-research-shelf/1') {
      const doc = readJson(join(shelfDir, 'index.json'));
      const repos = Array.isArray(doc.permissive_oss_repos) ? doc.permissive_oss_repos : [];
      const standards = Array.isArray(doc.standards_and_papers) ? doc.standards_and_papers : [];
      const thinkers = Array.isArray(doc.public_thinkers) ? doc.public_thinkers : [];
      const blueprints = Array.isArray(doc.engineering_blueprints) ? doc.engineering_blueprints : [];
      const total = repos.length + standards.length + thinkers.length + blueprints.length;
      const reusable = repos.filter((r) => allowedSet.has(r.licence)).length;
      detail.total = total;
      detail.permissiveRepos = reusable;
      detail.standardsAndPapers = standards.length;
      detail.publicThinkers = thinkers.length;
      detail.engineeringBlueprints = blueprints.length;
      heldSummary = `${fmt(total)} entries (${fmt(reusable)} licence-checked repos, ${fmt(standards.length)} standards/papers, ${fmt(thinkers.length)} thinkers, ${fmt(blueprints.length)} blueprints)`;
    } else if (state === 'pointer') {
      detail.copiedHere = 0;
      heldSummary = '0 copied here (pointer only)';
    } else if (state === 'template') {
      detail.entriesHere = 0;
      heldSummary = '0 entries (schema template only)';
    } else {
      const files = walkFiles(shelfDir, (_full, name) => name !== 'manifest.json' && name !== 'README.md');
      detail.files = files.length;
      heldSummary = `${fmt(files.length)} files`;
    }

    collections.push({
      id: shelfId,
      title: manifest.title ?? shelfId,
      state,
      licence,
      link,
      heldSummary,
      detail,
    });
  }

  const enginesDir = join(repoRoot, 'engines');
  const engines = existsSync(enginesDir)
    ? readdirSync(enginesDir, { withFileTypes: true })
        .filter((entry) => entry.isDirectory() && !entry.name.startsWith('.') && entry.name !== '__pycache__')
        .map((entry) => {
          const name = entry.name;
          const readmeRel = `engines/${name}/README.md`;
          const link = existsSync(join(repoRoot, readmeRel)) ? readmeRel : `engines/${name}`;
          return { id: name, link };
        })
        .sort((a, b) => a.id.localeCompare(b.id))
    : [];

  return {
    schema: 'great-library.frontdoor-counts/1',
    licences: {
      allowed: allowedSpdx,
      referenceOnly: referenceOnlySpdx,
    },
    shards: shardsTotal,
    reusableModules: modulesTotal,
    collections: {
      total: collections.length,
      byState: stateCounts,
      items: collections,
    },
    engines: {
      total: engines.length,
      items: engines,
    },
  };
}

export function renderCountsBlock(counts) {
  const { shards, reusableModules, collections, engines, licences } = counts;
  const lines = [
    'Computed live from this repository on disk by [`engines/library/bin/siso-library-frontdoor.mjs`](engines/library/bin/siso-library-frontdoor.mjs).',
    '',
    '| Dimension | On disk today |',
    '|---|---|',
    `| Verified active shards | **${fmt(shards.reusable)}** permissive shards (${fmt(shards.wired)} wired, ${fmt(shards.unwired)} unwired, ${fmt(shards.excluded)} licence-excluded, ${fmt(shards.cut)} cut) |`,
    `| Distilled reasoning bullets | **${fmt(shards.reasoningBullets)}** bullets across active permissive shards |`,
    `| Licence-checked reusable catalog modules | **${fmt(reusableModules.reusable)}** entries across ${fmt(reusableModules.shelves)} curated source shelves (${fmt(reusableModules.excluded)} excluded) |`,
    `| Background shard references | **${fmt(shards.reusableReferences)}** permissive references; **${fmt(shards.excludedReferences)}** non-permissive or unlicensed background references counted separately and omitted by \`siso-library-query\` |`,
    `| Collections (shelves) | **${fmt(collections.total)}** shelves (${fmt(collections.byState['held-here'])} held-here, ${fmt(collections.byState.pointer)} pointer, ${fmt(collections.byState.template)} template) |`,
    `| Offline engines | **${fmt(engines.total)}** engines: ${engines.items.map((e) => `[${e.id}](${e.link})`).join(', ')} |`,
    `| Strict permissive licence allowlist | **${fmt(licences.allowed.length)}** allowed SPDX (${licences.allowed.map((s) => `\`${s}\``).join(', ')}); **${fmt(licences.referenceOnly.length)}** reference-only (${licences.referenceOnly.map((s) => `\`${s}\``).join(', ')}) |`,
    '',
    '| Collection | State | Licence | Held on disk |',
    '|---|---|---|---|',
  ];

  for (const col of collections.items) {
    lines.push(`| [${col.title}](${col.link}) | \`${col.state}\` | \`${col.licence}\` | ${col.heldSummary} |`);
  }

  return lines.join('\n');
}

export function extractBlock(markdown) {
  const startMatches = markdown.split(START_MARKER).length - 1;
  const endMatches = markdown.split(END_MARKER).length - 1;
  if (startMatches !== 1 || endMatches !== 1) {
    throw new Error(
      `Expected exactly one ${START_MARKER} and one ${END_MARKER} marker (found ${startMatches} start, ${endMatches} end)`
    );
  }
  const startIdx = markdown.indexOf(START_MARKER);
  const endIdx = markdown.indexOf(END_MARKER);
  if (startIdx > endIdx) {
    throw new Error(`${START_MARKER} must appear before ${END_MARKER}`);
  }
  const before = markdown.slice(0, startIdx + START_MARKER.length);
  const inner = markdown.slice(startIdx + START_MARKER.length, endIdx);
  const after = markdown.slice(endIdx);
  return { before, inner: inner.replace(/^\r?\n/, '').replace(/\r?\n$/, ''), after };
}

export function rewriteMarkdown(markdown, renderedBlock) {
  const { before, after } = extractBlock(markdown);
  return `${before}\n${renderedBlock}\n${after}`;
}

function stripInlineCode(line) {
  // Replace backtick code spans with spaces to preserve positions while skipping code examples.
  return line.replace(/(`+)([^`]*?)\1/g, (match) => ' '.repeat(match.length));
}

function extractRelativeTarget(rawTarget) {
  let target = rawTarget.trim();
  if (!target) return null;
  if (target.startsWith('<') && target.endsWith('>')) {
    target = target.slice(1, -1).trim();
  } else {
    // Strip optional Markdown link title: (path "title") or (path 'title')
    const spaceIdx = target.search(/\s/);
    if (spaceIdx !== -1) {
      target = target.slice(0, spaceIdx);
    }
  }
  if (!target || target.startsWith('#') || target.startsWith('//')) return null;
  if (/^[a-zA-Z][a-zA-Z0-9+.-]*:/.test(target)) return null;
  const clean = target.split('#')[0].split('?')[0];
  if (!clean) return null;
  try {
    return decodeURIComponent(clean);
  } catch {
    return clean;
  }
}

export function findDeadRelativeLinks(readmePath, markdown) {
  const baseDir = dirname(resolve(readmePath));
  const lines = markdown.split(/\r?\n/);
  const dead = [];

  let inFence = false;
  let fenceChar = '';
  let fenceLen = 0;

  for (let i = 0; i < lines.length; i += 1) {
    const rawLine = lines[i];
    const lineNo = i + 1;
    const fenceMatch = rawLine.match(/^\s{0,3}(`{3,}|~{3,})/);
    if (fenceMatch) {
      const marker = fenceMatch[1];
      if (!inFence) {
        inFence = true;
        fenceChar = marker[0];
        fenceLen = marker.length;
      } else if (marker[0] === fenceChar && marker.length >= fenceLen) {
        inFence = false;
      }
      continue;
    }
    if (inFence) continue;

    const line = stripInlineCode(rawLine);
    const candidates = [];

    // Inline Markdown links and images: [text](target) / ![alt](target)
    const mdLinkRe = /!?\[[^\]]*\]\(([^)\n]+)\)/g;
    for (const match of line.matchAll(mdLinkRe)) {
      candidates.push(match[1]);
    }

    // Reference link definitions: [id]: target
    const refDefMatch = line.match(/^\s{0,3}\[[^\]]+\]:\s*(\S+)/);
    if (refDefMatch) {
      candidates.push(refDefMatch[1]);
    }

    // HTML href="..." / src="..."
    const htmlAttrRe = /\b(?:href|src)\s*=\s*"([^"\n]+)"/g;
    for (const match of line.matchAll(htmlAttrRe)) {
      candidates.push(match[1]);
    }

    for (const raw of candidates) {
      const target = extractRelativeTarget(raw);
      if (!target) continue;
      const resolvedPath = resolve(baseDir, target);
      if (!existsSync(resolvedPath)) {
        dead.push({ line: lineNo, raw: raw.trim(), target });
      }
    }
  }

  return dead;
}

function displayPath(root, filePath) {
  const rel = toPosix(relative(resolve(root), resolve(filePath)));
  return rel && !rel.startsWith('..') ? rel : filePath;
}

export function checkReadme(root = DEFAULT_ROOT, readmePath = join(resolve(root), 'README.md')) {
  const counts = computeCounts(root);
  const expected = renderCountsBlock(counts);
  const absReadme = resolve(readmePath);
  const shownReadme = displayPath(root, absReadme);
  const errors = [];

  if (!existsSync(absReadme)) {
    return { ok: false, counts, errors: [`Missing README file: ${shownReadme}`], deadLinks: [] };
  }

  const markdown = readFileSync(absReadme, 'utf8');
  try {
    const { inner } = extractBlock(markdown);
    if (inner !== expected) {
      const actualLines = inner.split(/\r?\n/);
      const expectedLines = expected.split(/\r?\n/);
      const maxLen = Math.max(actualLines.length, expectedLines.length);
      const diffs = [];
      for (let i = 0; i < maxLen; i += 1) {
        if (actualLines[i] !== expectedLines[i]) {
          diffs.push(
            `  block line ${i + 1}:\n    expected: ${expectedLines[i] ?? '<missing>'}\n    actual:   ${actualLines[i] ?? '<missing>'}`
          );
          if (diffs.length >= 6) break;
        }
      }
      errors.push(
        `Stale count block in ${shownReadme} (run node engines/library/bin/siso-library-frontdoor.mjs --write):\n${diffs.join('\n')}`
      );
    }
  } catch (err) {
    errors.push(`Count block error in ${shownReadme}: ${err.message}`);
  }

  const deadLinks = findDeadRelativeLinks(absReadme, markdown);
  for (const link of deadLinks) {
    errors.push(`Dead relative link in ${shownReadme}:${link.line}: ${link.raw} (missing ${link.target})`);
  }

  return { ok: errors.length === 0, counts, errors, deadLinks };
}

const HELP = `Usage: siso-library-frontdoor.mjs [options]

Compute live Great Library counts from disk and enforce README count & link freshness.

Options:
  --write           Update delimited count block in README.md from disk
  --check           Fail non-zero if count block is stale or any relative link is broken
  --json            Print live computed counts as canonical JSON
  --root <dir>      Repository root (default: auto-detected from script location)
  --readme <path>   README path (default: <root>/README.md)
  -h, --help        Show this help`;

export function parseArgs(argv) {
  let write = false;
  let check = false;
  let json = false;
  let help = false;
  let root = DEFAULT_ROOT;
  let readme = null;

  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (arg === '--write') write = true;
    else if (arg === '--check') check = true;
    else if (arg === '--json') json = true;
    else if (arg === '-h' || arg === '--help') help = true;
    else if (arg === '--root') {
      if (i + 1 >= argv.length) throw new Error('--root requires a directory path');
      root = resolve(argv[++i]);
    } else if (arg === '--readme') {
      if (i + 1 >= argv.length) throw new Error('--readme requires a file path');
      readme = resolve(argv[++i]);
    } else {
      throw new Error(`Unknown option: ${arg}`);
    }
  }

  if (write && check) {
    throw new Error('Cannot combine --write and --check');
  }

  return {
    write,
    check,
    json,
    help,
    root,
    readme: readme ?? join(root, 'README.md'),
  };
}

export function main(argv) {
  let opts;
  try {
    opts = parseArgs(argv);
  } catch (err) {
    process.stderr.write(`siso-library-frontdoor: ${err.message}\n`);
    return 2;
  }

  if (opts.help) {
    process.stdout.write(`${HELP}\n`);
    return 0;
  }

  if (opts.json && !opts.write && !opts.check) {
    const counts = computeCounts(opts.root);
    process.stdout.write(`${JSON.stringify(counts, null, 2)}\n`);
    return 0;
  }

  if (opts.write) {
    const counts = computeCounts(opts.root);
    const block = renderCountsBlock(counts);
    const current = readFileSync(opts.readme, 'utf8');
    const updated = rewriteMarkdown(current, block);
    writeFileSync(opts.readme, updated, 'utf8');
    const verify = checkReadme(opts.root, opts.readme);
    if (!verify.ok) {
      for (const err of verify.errors) {
        process.stderr.write(`FAIL ${err}\n`);
      }
      return 1;
    }
    process.stdout.write(
      `wrote ${displayPath(opts.root, opts.readme)} (${fmt(counts.shards.reusable)} shards, ${fmt(counts.shards.reasoningBullets)} bullets, ${fmt(counts.reusableModules.reusable)} modules, ${fmt(counts.collections.total)} shelves, ${fmt(counts.engines.total)} engines; 0 dead relative links)\n`
    );
    return 0;
  }

  if (opts.check) {
    const result = checkReadme(opts.root, opts.readme);
    if (!result.ok) {
      for (const err of result.errors) {
        process.stderr.write(`FAIL ${err}\n`);
      }
      return 1;
    }
    process.stdout.write(
      `ok   ${displayPath(opts.root, opts.readme)} (${fmt(result.counts.shards.reusable)} shards, ${fmt(result.counts.shards.reasoningBullets)} bullets, ${fmt(result.counts.reusableModules.reusable)} modules, ${fmt(result.counts.collections.total)} shelves, ${fmt(result.counts.engines.total)} engines; 0 dead relative links)\n`
    );
    return 0;
  }

  // Default: print rendered block to stdout.
  const counts = computeCounts(opts.root);
  process.stdout.write(`${renderCountsBlock(counts)}\n`);
  return 0;
}

if (
  process.argv[1] &&
  existsSync(process.argv[1]) &&
  realpathSync(process.argv[1]) === realpathSync(fileURLToPath(import.meta.url))
) {
  process.exitCode = main(process.argv.slice(2));
}
