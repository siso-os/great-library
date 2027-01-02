"""The repository's own rules. Every rule fails closed: a file it cannot read is a finding, not a pass.

    python3 engines/library/check.py

GL_DENY_FILE=<file> adds private words, one a line. Keep that file out of git: a public list of private names is a leak.
"""
import ast
import ipaddress
import json
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import admission_gate  # noqa: E402
import schema  # noqa: E402

ROOT_FILES = {"README.md", "LICENSE", "AGENTS.md", "SOURCES.json", "layers.json", ".gitattributes", ".gitignore", "site-facts.json",
              "ECOSYSTEM.json", "bedrock-ci.json", "wiring-gate.config.json"}
FOLDERS = {"schemas", "catalogs", "engines", "web", "docs", "_archive", "arena"}
SHELVES = {
    "god-questions", "ui-hub", "software-hub", "books", "declassified", "people-graph", "world-graph", "ideas",
    "architecture-patterns", "frontier-patterns", "merge-vcs", "formal-verif", "ast-gates", "dst-ci-sandbox", "rust-db-media", "frontier-labs", "sit-on-top-atlas", "vertical-atlas",
    "os-coverage-map", "security-os", "observability-sre-os",
    "compliance-privacy-os", "identity-auth-os", "finops-money-os", "game-studio",
}
CODE = {".py", ".ts", ".tsx", ".js", ".mjs", ".cjs", ".sh"}
BINARY = {".png", ".webp", ".gif", ".jpg", ".jpeg", ".woff2", ".ico"}
FENCE = ["MIT", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "ISC", "0BSD", "CC0-1.0"]
REFERENCE_ONLY_SPDX = ["MPL-2.0"]

HOME = re.compile(r"(?:/" + r"Users/|/" + r"home/|/" + r"Volumes/|[A-Z]:\\" + r"Users\\)([\w.-]+)")
STAND_IN = {"user", "example", "x", "me"}
EMAIL = re.compile(r"(?<![\w.%+/-])[\w.%+-]+@((?:[\w-]+\.)+[A-Za-z]{2,})")
SAFE_MAIL = re.compile(r"(?:^|\.)(?:example(?:\.\w+)?|test|invalid|localhost|users\.noreply\.github\.com)$", re.I)
NOT_MAIL = {"py", "ts", "js", "json", "md", "sql", "yml", "tsx", "css", "html"}  # a package at a version is not a person
IP = re.compile(r"(?<![\d.])\d{1,3}(?:\.\d{1,3}){3}(?![\d.])(?:/\d+\b)?")
PHONE = re.compile(r"(?<![\w.+-])\+\d{1,3}[ .-]?\(?\d{2,4}\)?(?:[ .-]?\d{2,4}){2,3}(?![\w-])")
SECRETS = {
    "private key": r"-----BEGIN (?:[A-Z]+ )?PRIVATE " + r"KEY-----",
    "GitHub token": r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_\w{30,})",
    "AWS key": r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b",
    "API key": r"\b(?:sk|rk|pk)[-_](?:live|ant|proj|or)[-_][A-Za-z0-9_-]{16,}",
    "Google key": r"\bAIza[0-9A-Za-z_-]{35}\b",
    "Slack token": r"\bxox[abprs]-[A-Za-z0-9-]{10,}",
    "JWT": r"\beyJ[A-Za-z0-9_-]{15,}\.eyJ[A-Za-z0-9_-]{15,}\.[A-Za-z0-9_-]{10,}",
    "password in a link": r"[a-z][a-z0-9+]*://[^\s/:@'\"<>{}$]+:[^\s/@'\"<>{}$]+@",
}
SECRETS = {name: re.compile(p) for name, p in SECRETS.items()}


def tracked(root):
    """Every file git holds or would add, so a leak is found before the commit as well as after it."""
    out = subprocess.run(["git", "-C", str(root), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                         check=True, capture_output=True).stdout.decode()
    return sorted({p for p in out.split("\0") if p and (root / p).exists()})


def private_ip(text):
    # The complete RFC 3927 range is a public standard. Keep blocking individual hosts.
    if text == "169.254.0.0/16":
        return False
    try:
        ip = ipaddress.ip_address(text.partition("/")[0])
    except ValueError:
        return False
    shared = ip in ipaddress.ip_network((0x64400000, 10))  # the shared range private networks use
    return (ip.is_private and not ip.is_loopback and not ip.is_unspecified) or shared


def leaks(text, deny=()):
    """[(line, what)] for everything that should not be public. It never repeats the value it found."""
    found = []
    for n, line in enumerate(text.splitlines(), 1):
        if any(m[1].lower() not in STAND_IN for m in HOME.finditer(line)):
            found.append((n, "a home or disk path"))
        for m in EMAIL.finditer(line):
            if not SAFE_MAIL.search(m[1]) and m[1].rsplit(".", 1)[1].lower() not in NOT_MAIL:
                found.append((n, "an email address"))
        if any(private_ip(m[0]) for m in IP.finditer(line)):
            found.append((n, "a private network address"))
        if PHONE.search(line):
            found.append((n, "a phone number"))
        found += [(n, f"a secret ({name})") for name, p in SECRETS.items() if p.search(line)]
        low = line.lower()
        found += [(n, "a private word") for w in deny if re.search(rf"(?<![a-z0-9]){re.escape(w)}(?![a-z0-9])", low)]
    return found


def check_layout(root, files):
    tops = {p.split("/")[0] for p in files if "/" in p and not p.startswith(".github/")}
    found = [f"{t}/ is not one of the seven folders" for t in sorted(tops - FOLDERS)]
    found += [f"{t}/ is missing" for t in sorted(FOLDERS - tops)]
    loose = {p for p in files if "/" not in p}
    found += [f"{p} does not belong at the top" for p in sorted(loose - ROOT_FILES)]
    found += [f"{p} is missing" for p in sorted(ROOT_FILES - loose)]
    shelves = {p.split("/")[1] for p in files if p.startswith("catalogs/") and p.count("/") > 1}
    if shelves != SHELVES:
        found.append(f"catalogs/ differs from the known shelves: {sorted(shelves ^ SHELVES)}")
    return found + [f"{p} is a link; use a file" for p in files if (root / p).is_symlink()]


def check_layers(root, files):
    layers = json.loads((root / "layers.json").read_text())
    if layers.get("order") != ["schemas", "catalogs", "engines", "web"] or layers.get("ships_to_clients") is not False:
        return ["layers.json must keep the order schemas, catalogs, engines, web, and never ship to clients"]
    found, order, allowed = [], layers["order"], tuple(p + "/" for p in layers["code_in_catalogs"])
    use = re.compile(r"\b(?:import|from|require|source)\b|sys\.path|import\.meta\.url|\bPath\(|os\.path")
    for p in files:
        top = p.split("/")[0]
        if Path(p).suffix not in CODE or top == "docs":
            continue
        if top in {"schemas", "_archive", "arena"} or (top == "catalogs" and not p.startswith(allowed)):
            found.append(f"{p}: {top}/ holds no code")
            continue
        text = (root / p).read_text()
        if p.startswith("engines/library/"):
            continue  # these files name the folders in order to check them
        for n, line in enumerate(text.splitlines(), 1):
            if use.search(line) and re.search(r"(?<!\w)_archive(?!\w)", line):
                found.append(f"{p}:{n} uses _archive")
            later = order[order.index(top) + 1:] if top in order else []
            if use.search(line) and any(re.search(rf"(?:\.\./|[\"']){f}(?:/|[\"'])", line) for f in later if f != "engines"):
                found.append(f"{p}:{n} uses a later layer")
        if p.endswith(".py"):
            for node in ast.walk(ast.parse(text)):
                names = [a.name for a in node.names] if isinstance(node, ast.Import) else \
                    [node.module or ""] if isinstance(node, ast.ImportFrom) else []
                if any(x.split(".")[0] == "_archive" for x in names):
                    found.append(f"{p}:{node.lineno} imports _archive")
    return found


def check_client_promotion_licence(spdx, allowlist=None):
    """Fail closed for client promotion: only strict permissive SPDX in allowed may pass."""
    data = allowlist if allowlist is not None else json.loads((schema.ROOT / "schemas/licence-allowlist.json").read_text())
    allow = set(data.get("allowed", []))
    ref_only = set(data.get("reference_only_spdx", []))
    if not isinstance(spdx, str) or not spdx.strip():
        return False, "missing SPDX licence identifier"
    if spdx in ref_only:
        return False, f"{spdx} is reference-only and hard-rejected for client promotion"
    if spdx not in allow:
        return False, f"{spdx} is outside the strict permissive client-promotion fence"
    return True, f"{spdx} is permitted for client promotion"


def is_client_promotable(spdx, root=schema.ROOT):
    data = json.loads((Path(root) / "schemas/licence-allowlist.json").read_text())
    ok, _ = check_client_promotion_licence(spdx, data)
    return ok


def check_licences(root, files):
    allowlist = json.loads((root / "schemas/licence-allowlist.json").read_text())
    allow = allowlist["allowed"]
    ref_only = allowlist.get("reference_only_spdx", [])
    found = [] if allow == FENCE else ["schemas/licence-allowlist.json no longer matches the strict permissive fence in check.py"]
    if ref_only != REFERENCE_ONLY_SPDX:
        found.append("schemas/licence-allowlist.json reference_only_spdx no longer matches check.py")
    overlap = sorted(set(allow) & set(ref_only))
    if overlap:
        found.append(f"schemas/licence-allowlist.json places reference-only licences in allowed: {overlap}")
    if not (root / "LICENSE").read_text().startswith("MIT License"):
        found.append("LICENSE is not MIT")
    for name in sorted(SHELVES):
        path = root / "catalogs" / name / "manifest.json"
        if not path.exists():
            found.append(f"catalogs/{name} has no manifest.json")
            continue
        m = json.loads(path.read_text())
        found += [f"catalogs/{name}/manifest.json: {e}" for e in schema.errors(m, schema.load("shelf.schema.json"))]
        if m.get("id") != name:
            found.append(f"catalogs/{name}/manifest.json has the id of another shelf")
        extra = [p for p in files if p.startswith(f"catalogs/{name}/") and Path(p).name not in {"manifest.json", "README.md"}]
        if m.get("licence") not in allow and (m.get("state") != "pointer" or extra):
            found.append(f"catalogs/{name} is {m.get('licence')}, which is outside the fence, but holds more than a pointer")
        if m.get("state") == "pointer" and "pointer" not in m:
            found.append(f"catalogs/{name} is a pointer with nothing to point at")
    said = re.compile(r'"(?:licen[cs]e|spdx(?:License|_license)?)"\s*:\s*"([A-Za-z0-9][\w.+-]*)"', re.I)
    for p in files:
        if p.startswith("catalogs/") and p.endswith((".json", ".jsonl")) and not p.endswith("manifest.json"):
            bad = {x for x in said.findall((root / p).read_text()) if x not in allow}
            found += [f"{p} holds an entry under {x}" for x in sorted(bad)]
        if Path(p).name in {"package.json", "package-lock.json"}:
            bad = {x for x in said.findall((root / p).read_text()) if x not in allow}
            found += [f"{p} depends on {x}" for x in sorted(bad)]
    return found


def check_sources(root, files):
    data = json.loads((root / "SOURCES.json").read_text())
    found = [f"SOURCES.json: {e}" for e in schema.errors(data, schema.load("sources.schema.json"))]
    if found:
        return found
    allow, ids = json.loads((root / "schemas/licence-allowlist.json").read_text())["allowed"], [s["id"] for s in data["sources"]]
    found += [f"SOURCES.json lists {i} twice" for i in sorted({i for i in ids if ids.count(i) > 1})]
    for s in data["sources"]:
        if s["mode"] == "copied" and s["licence"] not in allow:
            found.append(f"SOURCES.json: {s['id']} is copied under {s['licence']}, which is outside the fence")
        if s["mode"] == "copied" and s["pii_audit"]["status"] == "held":
            found.append(f"SOURCES.json: {s['id']} is copied but its privacy audit says held")
        if s["commit"] is None and "sha256" not in s and s["id"] != "great-library":
            found.append(f"SOURCES.json: {s['id']} has neither a commit nor a hash")
        found += [f"SOURCES.json: {s['id']} names {p}, which is not here" for p in s["into"] if not (root / p).exists()]
    for name in sorted(SHELVES):
        m = json.loads((root / "catalogs" / name / "manifest.json").read_text())
        found += [f"catalogs/{name} names an unlisted source {i}" for i in m["sources"] if i not in ids]
    covered = [p for s in data["sources"] for p in s["into"]]
    for p in files:
        if p.startswith(("engines/", "catalogs/")) and Path(p).name not in {"manifest.json", "README.md"}:
            if not any(p == c or p.startswith(c + "/") for c in covered):
                found.append(f"{p} comes from no listed source")
    return found


def check_entries(root, files):
    found, one, seen = [], schema.load("god-question.schema.json"), {}
    for p in files:
        if p.endswith(".json"):
            json.loads((root / p).read_text())
        if re.fullmatch(r"catalogs/god-questions/tier-1/.+\.jsonl", p):
            for n, line in enumerate((root / p).read_text().splitlines(), 1):
                q = json.loads(line)
                found += [f"{p}:{n} {e}" for e in schema.errors(q, one)]
                if q["bundle"] != Path(p).stem or q["id"] in seen:
                    found.append(f"{p}:{n} is in the wrong bundle or listed twice")
                seen[q["id"]] = p
    crown = json.loads((root / "catalogs/god-questions/tier-0-crown-12.json").read_text())["questions"]
    entries = json.loads((root / "catalogs/god-questions/manifest.json").read_text())["entries"]
    if len(crown) != 12 or len(seen) + 12 != entries:
        found.append(f"god-questions manifest says {entries}; the shelf holds {len(crown)} + {len(seen)}")
    canonical_gq_path = root / "catalogs/god-questions/canonical-index.json"
    if canonical_gq_path.is_file():
        gq_schema = schema.load("god-question-index.schema.json")
        gq_doc = json.loads(canonical_gq_path.read_text())
        found += [f"catalogs/god-questions/canonical-index.json: {e}" for e in schema.errors(gq_doc, gq_schema)]
        gq_seen = set()
        for idx, rec in enumerate(gq_doc.get("records", [])):
            rid = rec.get("id")
            if rid in gq_seen:
                found.append(f"catalogs/god-questions/canonical-index.json[{idx}] duplicate id {rid!r}")
            gq_seen.add(rid)
            if not isinstance(rec.get("falsifiable_test"), str) or len(rec["falsifiable_test"].strip()) < 10:
                found.append(f"catalogs/god-questions/canonical-index.json[{idx}] missing falsifiable_test")
        tier2 = json.loads((root / "catalogs/god-questions/tier-2-pointers.json").read_text()).get("experiments", [])
        expected_gq_ids = {q["id"] for q in crown} | set(seen) | {e["id"] for e in tier2}
        missing_gq = sorted(expected_gq_ids - gq_seen)
        if missing_gq:
            found.append(
                f"catalogs/god-questions/canonical-index.json is missing {len(missing_gq)} shelf record(s): {missing_gq[0]}"
            )
    for path, name in (("catalogs/ideas/template.json", "idea"), ("catalogs/world-graph/example.json", "world-graph-manifest"),
                       ("schemas/discovery-benchmark.json", "benchmark")):
        found += [f"{path}: {e}" for e in schema.errors(json.loads((root / path).read_text()), schema.load(name + ".schema.json"))]
    found.extend(admission_gate.check_catalogs(root, os.environ.get("GL_BASE_SHA")))
    entry_schema = schema.load("entry.schema.json")
    seen_entries = set()
    for p in files:
        if re.fullmatch(r"catalogs/[^/]+/entries\.json", p):
            shelf = Path(p).parent.name
            doc = json.loads((root / p).read_text())
            items = doc.get("entries", [])
            if doc.get("shelf") != shelf or not isinstance(items, list):
                found.append(f"{p}: shelf mismatch or missing entries list")
                continue
            for i, item in enumerate(items):
                found += [f"{p}[{i}] {e}" for e in schema.errors(item, entry_schema)]
                if shelf == admission_gate.SHELF and "pillar" not in item:
                    found.append(f"{p}[{i}] missing pillar")
                eid = item.get("id")
                if item.get("shelf") != shelf or eid in seen_entries:
                    found.append(f"{p}[{i}] has wrong shelf or duplicate id {eid!r}")
                seen_entries.add(eid)
            expected = json.loads((root / "catalogs" / shelf / "manifest.json").read_text())["entries"]
            if len(items) != expected:
                found.append(f"{shelf} manifest says {expected}; entries.json holds {len(items)}")
    parts_graph_path = root / "catalogs/parts-graph.json"
    if parts_graph_path.is_file():
        job_schema = schema.load("job-id.schema.json")
        pg = json.loads(parts_graph_path.read_text())
        jobs = pg.get("jobs", [])
        if pg.get("schema") != "siso.parts-graph/1" or not isinstance(jobs, list):
            found.append("catalogs/parts-graph.json: invalid schema or missing jobs list")
        else:
            seen_jobs = set()
            for i, job in enumerate(jobs):
                found += [f"catalogs/parts-graph.json[{i}] {e}" for e in schema.errors(job, job_schema)]
                jid = job.get("id")
                if jid in seen_jobs:
                    found.append(f"catalogs/parts-graph.json[{i}] duplicate job id {jid!r}")
                seen_jobs.add(jid)
    return found


def check_privacy(root, files):
    source = os.environ.get("GL_DENY_FILE")
    deny = [w.strip().lower() for w in Path(source).read_text().splitlines() if w.strip()] if source else []
    found = []
    for p in files:
        found += [f"{p} has {what} in its name" for _, what in leaks(p, deny)]
        if Path(p).suffix.lower() in BINARY:
            found.append(f"{p} is a picture or font: nothing here can read it, so it stays out")
            continue
        try:
            text = (root / p).read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            found.append(f"{p} cannot be read as text")
            continue
        if len(text) > 1_500_000:
            found.append(f"{p} is over 1.5 MB")
        found += [f"{p}:{n} has {what}" for n, what in leaks(text, deny)]
    return found


def check_links(root, files):
    found = []
    for p in files:
        if not p.endswith(".md") or p.startswith("engines/ui-hub/packages/"):
            continue
        text = re.sub(r"```.*?```|`[^`\n]*`", "", (root / p).read_text(), flags=re.S)
        for target in re.findall(r"\]\(([^)\s]+)\)", text):
            target = target.split("#")[0]
            if target and not re.match(r"[a-z]+:", target) and not (root / p).parent.joinpath(target).exists():
                found.append(f"{p} links to {target}, which is not here")
    return found


CHECKS = {"layout": check_layout, "layers": check_layers, "licences": check_licences, "sources": check_sources,
          "entries": check_entries, "privacy": check_privacy, "links": check_links}


def run(root):
    files = tracked(root)
    result = {}
    for name, fn in CHECKS.items():
        try:
            result[name] = fn(root, files)
        except Exception as e:  # a check that cannot run has not passed
            result[name] = [f"could not run: {type(e).__name__}: {e}"]
    return files, result


def main():
    files, result = run(schema.ROOT)
    for name, found in result.items():
        print(f"{'FAIL' if found else 'ok  '} {name}")
        for line in found[:40]:
            print("     " + line)
        if len(found) > 40:
            print(f"     and {len(found) - 40} more")
    bad = sum(map(len, result.values()))
    print(f"{len(files)} files, {bad} problems")
    return 1 if bad or not files else 0


if __name__ == "__main__":
    sys.exit(main())
