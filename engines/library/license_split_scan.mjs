#!/usr/bin/env node
// GQ-004. Parse source without loading any module or build configuration from the target.
import { readFileSync, readdirSync } from 'node:fs'
import { isBuiltin } from 'node:module'
import { join, posix, resolve } from 'node:path'
import { pathToFileURL } from 'node:url'
import ts from '../ui-hub/node_modules/typescript/lib/typescript.js'

const permissive = new Set(['MIT', 'Apache-2.0', 'ISC'])
const blocked = /^(?:AGPL|GPL)|^NOASSERTION$/
const sourceFile = /\.[cm]?[jt]sx?$/

function collect(root, problems, dir = '.') {
  const files = []
  for (const entry of readdirSync(join(root, dir), { withFileTypes: true })) {
    if (['.git', 'node_modules'].includes(entry.name)) continue
    const path = posix.join(dir, entry.name)
    if (entry.isSymbolicLink()) problems.add('unscanned symlink: ' + path)
    else if (entry.isDirectory()) files.push(...collect(root, problems, path))
    else if (entry.isFile()) files.push(path)
  }
  return files
}

function imports(file, text, issue) {
  const ast = ts.createSourceFile(file, text, ts.ScriptTarget.Latest)
  if (ast.parseDiagnostics.length) issue('syntax error')
  const found = []
  function visit(node) {
    let spec
    if (ts.isImportDeclaration(node) || ts.isExportDeclaration(node)) spec = node.moduleSpecifier
    else if (ts.isExternalModuleReference(node)) spec = node.expression
    else if (ts.isCallExpression(node) &&
             (node.expression.kind === ts.SyntaxKind.ImportKeyword ||
              (ts.isIdentifier(node.expression) && node.expression.text === 'require'))) {
      spec = node.arguments[0]
      if (!spec) issue('missing import target')
    }
    if (spec) {
      if (ts.isStringLiteralLike(spec)) found.push(spec.text)
      else issue('computed import')
    }
    ts.forEachChild(node, visit)
  }
  visit(ast)
  return found
}

function nearest(map, dir) {
  while (dir !== '.' && !map.has(dir)) dir = posix.dirname(dir)
  return map.get(dir)
}

export function scan(root) {
  const problems = new Set()
  const files = collect(root, problems).sort()
  const read = path => readFileSync(join(root, path), 'utf8')
  const packages = new Map()
  const names = new Map()
  for (const path of files.filter(f => posix.basename(f) === 'package.json')) {
    const dir = posix.dirname(path)
    let doc
    try {
      doc = JSON.parse(read(path))
    } catch {
      problems.add('invalid manifest: ' + path)
    }
    const name = typeof doc?.name === 'string' ? doc.name : null
    const license = typeof doc?.license === 'string' ? doc.license.trim() : null
    if (dir === '.' && !license && files.some(f => f.endsWith('/package.json'))) continue
    if (!permissive.has(license) && !blocked.test(license)) problems.add('unknown license: ' + path)
    if (license === 'NOASSERTION') problems.add('unverified license: ' + path)
    if (name && names.has(name)) problems.add('duplicate package: ' + name)
    if (name) names.set(name, dir)
    packages.set(dir, { dir, name, license, dependencies: {
      ...doc?.dependencies, ...doc?.devDependencies, ...doc?.peerDependencies, ...doc?.optionalDependencies,
    } })
  }

  const edges = []
  const issues = new Map()
  const reachable = new Set()
  for (const pkg of packages.values()) {
    if (permissive.has(pkg.license)) reachable.add(pkg.dir)
    issues.set(pkg.dir, new Set())
  }
  if (!reachable.size) problems.add('no permissive package')
  for (const path of files.filter(f => sourceFile.test(f))) {
    const dir = posix.dirname(path)
    const owner = nearest(packages, dir)
    if (!owner) continue
    const issue = reason => issues.get(owner.dir).add(reason + ': ' + path)
    for (const spec of imports(path, read(path), issue)) {
      const key = spec.split('/').slice(0, spec.startsWith('@') ? 2 : 1).join('/')
      let to
      if (spec.startsWith('.')) {
        const target = posix.join(dir, spec)
        if (target !== '..' && !target.startsWith('../')) to = nearest(packages, target)?.dir
      } else if (names.has(key)) {
        to = names.get(key)
      } else if (isBuiltin(spec) || (Object.hasOwn(owner.dependencies, key) &&
                 !/^(workspace|link|file|npm):/.test(owner.dependencies[key]))) {
        continue
      }
      if (to === undefined) issue('unresolved import')
      else if (to !== owner.dir) edges.push({ from: owner.dir, to, file: path, specifier: spec })
    }
  }

  // Follow intermediate packages too, including cycles and unclassified bridges.
  const outgoing = new Map()
  for (const edge of edges) {
    if (!outgoing.has(edge.from)) outgoing.set(edge.from, [])
    outgoing.get(edge.from).push(edge)
  }
  const violations = []
  for (const from of reachable) {
    for (const problem of issues.get(from)) problems.add(problem)
    for (const edge of outgoing.get(from) ?? []) {
      if (blocked.test(packages.get(edge.to).license)) violations.push(edge)
      else reachable.add(edge.to)
    }
  }
  return {
    status: violations.length ? 'contaminated' : problems.size ? 'ambiguous' : 'permissive_clean',
    packages: Array.from(packages.values(), ({ dir, name, license }) => ({ dir, name, license })),
    edges, violations, problems: [...problems].sort(),
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  let result
  try {
    result = scan(resolve(process.argv[2]))
  } catch {
    result = { status: 'ambiguous', problems: ['cannot scan target directory'] }
  }
  console.log(JSON.stringify(result))
  process.exitCode = result.status === 'permissive_clean' ? 0 : 1
}
