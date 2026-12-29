#!/usr/bin/env node
import { existsSync, lstatSync, mkdirSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join, relative, resolve, sep } from "node:path";
import { parseArgs } from "node:util";
import { exportFiles, registry, showcase } from "../packages/cli/index.ts";
import type { Example, Files } from "../packages/cli/index.ts";
import { parseJson } from "../packages/contract/index.ts";
import { isPresetId, PRESET_IDS } from "../packages/dna/index.ts";
import { isScannable, scanSource } from "../packages/gate/index.ts";
import type { Finding } from "../packages/gate/index.ts";
import { ORGAN_IDS } from "../packages/organs/index.ts";
import { EXAMPLE_APPS } from "./build-examples.ts";

const help = `siso-ui list [--json]
siso-ui add <example> [--look <preset>] [--out <dir>] [--format react|html|both]
siso-ui showcase [--out <dir>]
siso-ui check <dir> [--json]
siso-ui registry [--out <dir>]`;
const root = resolve(import.meta.dirname, "..");
const read = (path: string) => readFileSync(path, "utf8");
const json = (path: string) => parseJson(read(path), path);

function example(name: string): Example {
  if (!EXAMPLE_APPS.includes(name)) throw new Error(`Unknown example: ${name}. Run siso-ui list.`);
  const dir = join(root, "examples", name);
  const data = join(dir, "data.json");
  const screens = readdirSync(join(dir, "screens")).filter(f => f.endsWith(".spec.json")).sort();
  return {
    name, edg: json(join(dir, "edg.json")), brand: json(join(dir, "brand.json")),
    screens: screens.map(f => json(join(dir, "screens", f))),
    ...(existsSync(data) ? { data: json(data) } : {}),
  };
}

// Ship editable pure TypeScript, without the bank's HTML renderers, CLI or private package imports.
function reactRuntime(): Files {
  const files: Files = { "runtime/LICENSE": read(join(root, "LICENSE")) };
  const copy = (path: string) => {
    const source = read(join(root, "packages", path));
    files[`runtime/${path}`] = source.replace(/(from "\.[^"]+)\.ts"/g, '$1"');
  };
  for (const file of readdirSync(join(root, "packages/contract")).sort()) {
    if (file === "index.ts" || file.endsWith(".core.ts")) copy(`contract/${file}`);
  }
  copy("organs/shared.core.ts");
  const exports = ['export * from "./shared.core";'];
  for (const id of ORGAN_IDS) {
    for (const file of readdirSync(join(root, "packages/organs", id)).sort()) {
      if (!file.endsWith(".core.ts") || file === "render.core.ts") continue;
      copy(`organs/${id}/${file}`);
      exports.push(`export * from "./${id}/${file.slice(0, -3)}";`);
    }
  }
  files["runtime/organs/index.ts"] = exports.join("\n") + "\n";
  return files;
}

// Check the whole batch before writing. A repeat install must never erase hand edits.
function write(out: string, files: Files): void {
  const pending = new Map<string, string>();
  for (const [name, content] of Object.entries(files)) {
    const target = resolve(out, name);
    if (!target.startsWith(out + sep)) throw new Error(`Unsafe output path: ${target}`);
    for (let dir = dirname(target); dir !== out; dir = dirname(dir)) {
      const entry = lstatSync(dir, { throwIfNoEntry: false });
      if (entry && !entry.isDirectory()) {
        throw new Error(`Unsafe output path: ${target}`);
      }
    }
    const existing = lstatSync(target, { throwIfNoEntry: false });
    if (!existing) pending.set(target, content);
    else if (!existing.isFile() || read(target) !== content) throw new Error(`Refusing to overwrite ${target}. Choose another --out directory.`);
  }
  for (const [path, content] of pending) {
    mkdirSync(dirname(path), { recursive: true });
    writeFileSync(path, content, { flag: "wx" });
    console.log(path);
  }
  if (!pending.size) console.log(`Already up to date: ${out}`);
}

const ignored = new Set(["node_modules", ".git", "dist", "build", ".next", ".out", "coverage", ".turbo"]);
function check(dir: string, asJson: boolean): number {
  const findings: Finding[] = [];
  let files = 0;
  function visit(folder: string): void {
    for (const entry of readdirSync(folder, { withFileTypes: true })) {
      const path = join(folder, entry.name);
      if (entry.isDirectory() && !ignored.has(entry.name)) visit(path);
      if (!entry.isFile() || !isScannable(path)) continue;
      files++;
      const file = relative(dir, path).split(sep).join("/");
      // Bank authoring rules and the escape-slot contract are internal. In shadcn,
      // data-slot is a styling hook and carries no loading/error state requirement.
      findings.push(...scanSource(file, read(path)).findings.filter(f => f.rule >= "UIB-08" && f.rule !== "UIB-14"));
    }
  }
  visit(dir);
  if (asJson) console.log(JSON.stringify({ files, findings }));
  else {
    for (const f of findings) console.log(`${f.file}:${f.line} [${f.rule}] ${f.message} — ${f.suggest}`);
    console.log(`${files} file(s), ${findings.length} finding(s)`);
  }
  return findings.length ? 1 : 0;
}

function main(args: string[]): number {
  const [command, ...rest] = args;
  if (!command || command === "--help" || command === "-h") { console.log(help); return 0; }
  const { values, positionals } = parseArgs({
    args: rest, allowPositionals: true,
    options: { json: { type: "boolean" }, out: { type: "string" }, format: { type: "string" }, look: { type: "string" } },
  });
  const allowed = command === "add" ? ["out", "format", "look"] : command === "list" || command === "check" ? ["json"] : ["out"];
  for (const key of Object.keys(values)) {
    if (!allowed.includes(key)) throw new Error(`Unexpected --${key} for ${command}`);
  }
  const [target] = positionals;
  if (positionals.length !== (command === "add" || command === "check" ? 1 : 0)) throw new Error(help);
  if (command === "list") {
    console.log(values.json ? JSON.stringify({ examples: EXAMPLE_APPS, looks: PRESET_IDS })
      : `Examples\n  ${EXAMPLE_APPS.join("\n  ")}\nLooks\n  ${PRESET_IDS.join("\n  ")}`);
  } else if (command === "check" && target) {
    return check(resolve(target), values.json === true);
  } else if (command === "add" && target) {
    const format = values.format ?? "both";
    if (!["react", "html", "both"].includes(format)) throw new Error("Expected --format react|html|both");
    if (values.look !== undefined && !isPresetId(values.look)) throw new Error(`Unknown look: ${values.look}. Run siso-ui list.`);
    const app = example(target);
    write(resolve(values.out ?? join("siso-ui", target)), exportFiles(app, format === "html" ? {} : reactRuntime(), format, values.look));
  } else if (command === "registry" || command === "showcase") {
    const apps = EXAMPLE_APPS.map(example);
    write(resolve(values.out ?? join("siso-ui", command)), command === "showcase"
      ? { "index.html": showcase(apps) } : registry(apps, reactRuntime()));
  } else throw new Error(help);
  return 0;
}

try { process.exitCode = main(process.argv.slice(2)); }
catch (error) {
  console.error(`siso-ui: ${error instanceof Error ? error.message : String(error)}`);
  process.exitCode = 2;
}
