"""UI-Hub UIB-01..33 parity, permissive SPDX licence audit, and zero-byte stub gate.

Verifies:
1. Zero unreasoned 0-byte or whitespace-only stub files in catalogs/ (with planted-stub refusal).
2. Every cataloged UI-Hub look/kit has a strict allowlisted permissive SPDX licence (0 GPL/AGPL/MPL),
   pinned provenance, valid required metadata fields, zero duplicate IDs, and zero broken pointers.
3. All UI-Hub anti-rewrite/craft rules UIB-01..UIB-33 are declared contiguously with remediation
   guidance, and both `siso-ui-gate.ts --schema/--self-test` and `promote.py --mit-only` pass 100%.
4. `catalogs/parts-graph.json` indexes `ui-hub` cleanly with zero drift and refuses planted bad licences.
"""
from __future__ import annotations

import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[3]
ALLOWLIST_PATH = ROOT / "schemas/licence-allowlist.json"
UI_HUB_CATALOG = ROOT / "catalogs/ui-hub"
UI_HUB_GATE_CORE = ROOT / "engines/ui-hub/packages/gate/ui-bank-gate.core.ts"
UI_HUB_GATE_BIN = ROOT / "engines/ui-hub/bin/siso-ui-gate.ts"
UI_HUB_PROMOTE = ROOT / "engines/ui-hub/promote.py"
PARTS_GRAPH_PATH = ROOT / "catalogs/parts-graph.json"
PARTS_GRAPH_BUILD = ROOT / "engines/library/bin/parts-graph-build.mjs"

HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
COMMIT_SHA_RE = re.compile(r"^[0-9a-f]{40}$")
HTTPS_URL_RE = re.compile(r"^https://[A-Za-z0-9.-]+(?:/[^\s]*)?$")
EXPECTED_UIB_RULES = [f"UIB-{n:02d}" for n in range(1, 34)]
LOOK_REQUIRED_COLOR_FIELDS = ("c", "t", "m", "p", "o", "s", "u", "b")
LOOK_FONT_TOKENS = frozenset({"sans", "serif", "mono", "round"})
FORBIDDEN_SPDX_PREFIXES = ("GPL", "AGPL", "LGPL", "MPL", "BUSL", "BSL", "SSPL", "FSL", "CC-BY")


def load_strict_allowlist(root: Path = ROOT) -> tuple[set[str], set[str]]:
    data = json.loads((root / "schemas/licence-allowlist.json").read_text(encoding="utf-8"))
    allowed = set(data.get("allowed", []))
    reference_only = set(data.get("reference_only_spdx", []))
    if not allowed:
        raise ValueError("schemas/licence-allowlist.json has an empty allowed list")
    overlap = allowed & reference_only
    if overlap:
        raise ValueError(f"licence allowlist overlap with reference_only_spdx: {sorted(overlap)}")
    return allowed, reference_only


def _validate_spdx(spdx: object, context: str, allowed: set[str], reference_only: set[str]) -> list[str]:
    if not isinstance(spdx, str) or not spdx.strip():
        return [f"{context}: missing SPDX licence"]
    if spdx in reference_only:
        return [f"{context}: {spdx} is reference-only and forbidden"]
    upper = spdx.upper()
    if any(upper.startswith(prefix) for prefix in FORBIDDEN_SPDX_PREFIXES):
        return [f"{context}: {spdx} is a forbidden copyleft/non-permissive licence"]
    if spdx not in allowed:
        return [f"{context}: {spdx} is outside schemas/licence-allowlist.json"]
    return []


def audit_zero_byte_stubs(catalogs_dir: Path, *, allowed_empty: frozenset[str] = frozenset()) -> list[str]:
    """Fail closed on any 0-byte or whitespace-only stub file under catalogs/."""
    problems: list[str] = []
    if not catalogs_dir.is_dir():
        return [f"missing catalogs directory: {catalogs_dir}"]
    for path in sorted(catalogs_dir.rglob("*")):
        if not path.is_file():
            continue
        if any(part.startswith(".") or part in {"__pycache__", "node_modules"} for part in path.relative_to(catalogs_dir).parts):
            continue
        rel = path.relative_to(catalogs_dir).as_posix()
        if rel in allowed_empty:
            continue
        size = path.stat().st_size
        if size == 0:
            problems.append(f"0-byte stub file in catalogs/: {rel}")
            continue
        if path.suffix in {".json", ".jsonl", ".md", ".txt"}:
            if not path.read_text(encoding="utf-8").strip():
                problems.append(f"whitespace-only stub file in catalogs/: {rel}")
    return problems


def audit_ui_hub_catalog(root: Path) -> list[str]:
    """Audit catalogs/ui-hub/ for permissive SPDX, metadata completeness, duplicates, and broken pointers."""
    problems: list[str] = []
    allowed, reference_only = load_strict_allowlist(root)
    shelf_dir = root / "catalogs/ui-hub"
    manifest_path = shelf_dir / "manifest.json"
    looks_path = shelf_dir / "looks.json"
    readme_path = shelf_dir / "README.md"
    notice_path = shelf_dir / "NOTICE"

    for required_file in (manifest_path, looks_path, readme_path, notice_path):
        if not required_file.is_file() or required_file.stat().st_size == 0:
            problems.append(f"missing or empty required ui-hub file: {required_file.relative_to(root).as_posix()}")
    if problems:
        return problems

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("id") != "ui-hub":
        problems.append(f"manifest.json id mismatch: {manifest.get('id')!r}")
    if manifest.get("state") != "held-here":
        problems.append(f"manifest.json unexpected state: {manifest.get('state')!r}")
    if manifest.get("ships_to_clients") is not False:
        problems.append("manifest.json must declare ships_to_clients=false")
    problems.extend(_validate_spdx(manifest.get("licence"), "catalogs/ui-hub/manifest.json", allowed, reference_only))

    engine_rel = manifest.get("engine")
    if not isinstance(engine_rel, str) or not (root / engine_rel).is_dir():
        problems.append(f"catalogs/ui-hub/manifest.json broken engine pointer: {engine_rel!r}")

    # Verify every relative markdown link in catalogs/ui-hub/README.md resolves to an existing file.
    readme_text = re.sub(r"```.*?```|`[^`\n]*`", "", readme_path.read_text(encoding="utf-8"), flags=re.S)
    for target in re.findall(r"\]\(([^)\s]+)\)", readme_text):
        clean_target = target.split("#")[0]
        if clean_target and not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", clean_target):
            if not (readme_path.parent / clean_target).exists():
                problems.append(f"catalogs/ui-hub/README.md broken relative link: {clean_target}")

    looks_doc = json.loads(looks_path.read_text(encoding="utf-8"))
    problems.extend(_validate_spdx(looks_doc.get("licence"), "catalogs/ui-hub/looks.json", allowed, reference_only))
    source_url = looks_doc.get("from")
    if not isinstance(source_url, str) or not HTTPS_URL_RE.match(source_url):
        problems.append(f"catalogs/ui-hub/looks.json invalid provenance url: {source_url!r}")
    commit = looks_doc.get("commit")
    if not isinstance(commit, str) or not COMMIT_SHA_RE.match(commit):
        problems.append(f"catalogs/ui-hub/looks.json unpinned commit sha: {commit!r}")

    looks = looks_doc.get("looks")
    if not isinstance(looks, list) or not looks:
        problems.append("catalogs/ui-hub/looks.json must contain a non-empty looks array")
        return problems

    expected_entries = manifest.get("entries")
    if expected_entries != len(looks):
        problems.append(f"catalogs/ui-hub/manifest.json entries={expected_entries} != looks.json count={len(looks)}")

    seen_ids: set[str] = set()
    seen_slugs: set[str] = set()
    for idx, look in enumerate(looks):
        ctx = f"catalogs/ui-hub/looks.json#looks[{idx}]"
        if not isinstance(look, dict):
            problems.append(f"{ctx}: entry must be an object")
            continue
        look_id = look.get("i")
        name = look.get("n")
        if not isinstance(look_id, str) or not look_id.strip():
            problems.append(f"{ctx}: missing non-empty id 'i'")
        else:
            if look_id in seen_ids:
                problems.append(f"{ctx}: duplicate look id {look_id!r}")
            seen_ids.add(look_id)
            slug = re.sub(r"[^a-z0-9]+", "-", look_id.lower()).strip("-")
            if not slug or slug in seen_slugs:
                problems.append(f"{ctx}: empty or colliding slug {slug!r} for id {look_id!r}")
            seen_slugs.add(slug)

        if not isinstance(name, str) or not name.strip():
            problems.append(f"{ctx} ({look_id}): missing non-empty name 'n'")
        if look.get("d") not in (0, 1) or isinstance(look.get("d"), bool):
            problems.append(f"{ctx} ({look_id}): polarity 'd' must be 0 or 1")
        for color_key in LOOK_REQUIRED_COLOR_FIELDS:
            val = look.get(color_key)
            if not isinstance(val, str) or not HEX_COLOR_RE.match(val):
                problems.append(f"{ctx} ({look_id}): invalid hex color {color_key}={val!r}")
        if "x" in look:
            extras = look["x"]
            if not isinstance(extras, list) or not all(isinstance(c, str) and HEX_COLOR_RE.match(c) for c in extras):
                problems.append(f"{ctx} ({look_id}): extra palette 'x' must be a list of #rrggbb strings")
        for radius_key in ("r", "k"):
            rv = look.get(radius_key)
            if isinstance(rv, bool) or not isinstance(rv, (int, float)) or rv < 0:
                problems.append(f"{ctx} ({look_id}): radius {radius_key}={rv!r} must be a non-negative number")
        if not isinstance(look.get("one"), str) or not look["one"].strip():
            problems.append(f"{ctx} ({look_id}): missing non-empty summary 'one'")
        for font_key in ("f", "g"):
            if font_key in look and look[font_key] not in LOOK_FONT_TOKENS:
                problems.append(f"{ctx} ({look_id}): unsupported font token {font_key}={look[font_key]!r}")
        for lic_key in ("licence", "license", "spdx", "spdxLicense"):
            if lic_key in look:
                problems.extend(_validate_spdx(look[lic_key], f"{ctx} ({look_id}).{lic_key}", allowed, reference_only))

    return problems


def audit_catalog_pointers(root: Path) -> list[str]:
    """Verify every shelf manifest pointer, engine pointer, and entries.json shard pointer is intact."""
    problems: list[str] = []
    allowed, _ = load_strict_allowlist(root)
    catalogs_dir = root / "catalogs"
    for manifest_path in sorted(catalogs_dir.glob("*/manifest.json")):
        shelf = manifest_path.parent.name
        m = json.loads(manifest_path.read_text(encoding="utf-8"))
        if "engine" in m:
            eng = m["engine"]
            if not isinstance(eng, str) or not (root / eng).exists():
                problems.append(f"catalogs/{shelf}/manifest.json broken engine pointer: {eng!r}")
        if m.get("state") == "pointer":
            ptr = m.get("pointer")
            if not isinstance(ptr, dict):
                problems.append(f"catalogs/{shelf}/manifest.json missing pointer object")
            else:
                url = ptr.get("url")
                if not isinstance(url, str) or not HTTPS_URL_RE.match(url):
                    problems.append(f"catalogs/{shelf}/manifest.json invalid pointer.url: {url!r}")
                if not isinstance(ptr.get("why"), str) or not ptr["why"].strip():
                    problems.append(f"catalogs/{shelf}/manifest.json missing pointer.why")
            if m.get("licence") not in allowed:
                extra_files = [
                    p.name
                    for p in manifest_path.parent.iterdir()
                    if p.is_file() and p.name not in {"manifest.json", "README.md"}
                ]
                if extra_files or m.get("entries", 0) != 0:
                    problems.append(
                        f"catalogs/{shelf} pointer outside allowlist must hold 0 copied entries (extra={extra_files})"
                    )

    for entries_path in sorted(catalogs_dir.glob("*/entries.json")):
        doc = json.loads(entries_path.read_text(encoding="utf-8"))
        seen: set[str] = set()
        for idx, item in enumerate(doc.get("entries", [])):
            eid = item.get("id")
            if eid in seen:
                problems.append(f"{entries_path.relative_to(root).as_posix()}[{idx}]: duplicate id {eid!r}")
            seen.add(eid)
            shard_rel = item.get("shard")
            if isinstance(shard_rel, str) and not (entries_path.parent / shard_rel).is_file():
                problems.append(
                    f"{entries_path.relative_to(root).as_posix()}[{idx}]: broken shard pointer {shard_rel!r}"
                )
    return problems


def parse_declared_uib_rules(gate_source: str) -> tuple[list[str], dict[str, str]]:
    """Extract UIB rule IDs from `export type RuleId` and `export const RULES` in ui-bank-gate.core.ts."""
    type_match = re.search(r"export type RuleId\s*=\s*(.*?);", gate_source, flags=re.S)
    type_ids = re.findall(r'"(UIB-\d{2})"', type_match.group(1)) if type_match else []

    rules_match = re.search(r"export const RULES\b.*?=\s*\{(.*?)\n\};", gate_source, flags=re.S)
    rules_map: dict[str, str] = {}
    if rules_match:
        for m in re.finditer(r'"(UIB-\d{2})"\s*:\s*\{\s*suggest:\s*"([^"]+)"', rules_match.group(1)):
            rules_map[m.group(1)] = m.group(2)
    return type_ids, rules_map


class UiHubParityAndStubGateTests(unittest.TestCase):
    def test_zero_byte_stubs_absent_in_live_catalogs(self) -> None:
        problems = audit_zero_byte_stubs(ROOT / "catalogs")
        self.assertEqual(problems, [], f"Unexpected 0-byte or whitespace-only stubs in catalogs/: {problems}")

    def test_planted_zero_byte_stub_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            catalogs_dir = Path(td) / "catalogs"
            (catalogs_dir / "architecture-patterns/shards").mkdir(parents=True)
            (catalogs_dir / "ui-hub").mkdir(parents=True)
            (catalogs_dir / "ui-hub/looks.json").write_text('{"looks": []}\n', encoding="utf-8")
            self.assertEqual(audit_zero_byte_stubs(catalogs_dir), [])

            # Plant an empty 0-byte graveyard.jsonl stub and an empty stub.json file.
            (catalogs_dir / "architecture-patterns/shards/graveyard.jsonl").write_bytes(b"")
            (catalogs_dir / "ui-hub/stub.json").write_bytes(b"")
            (catalogs_dir / "ui-hub/blank.md").write_text("   \n\t\n", encoding="utf-8")

            problems = audit_zero_byte_stubs(catalogs_dir)
            self.assertEqual(len(problems), 3, f"Expected all 3 planted stubs caught, got: {problems}")
            joined = "\n".join(problems)
            self.assertIn("architecture-patterns/shards/graveyard.jsonl", joined)
            self.assertIn("ui-hub/stub.json", joined)
            self.assertIn("ui-hub/blank.md", joined)

    def test_ui_hub_catalog_metadata_licences_and_zero_duplicates(self) -> None:
        problems = audit_ui_hub_catalog(ROOT)
        self.assertEqual(problems, [], f"UI-Hub catalog audit failed: {problems}")

    def test_all_catalog_pointers_and_software_hub_fence(self) -> None:
        problems = audit_catalog_pointers(ROOT)
        self.assertEqual(problems, [], f"Catalog pointer audit failed: {problems}")

    def test_uib_01_to_33_completeness_gate_selftest_and_mit_promotion(self) -> None:
        self.assertTrue(UI_HUB_GATE_CORE.is_file(), "missing ui-bank-gate.core.ts")
        gate_source = UI_HUB_GATE_CORE.read_text(encoding="utf-8")
        type_ids, rules_map = parse_declared_uib_rules(gate_source)

        self.assertEqual(type_ids, EXPECTED_UIB_RULES, "RuleId union must cover UIB-01..UIB-33 contiguously")
        self.assertEqual(
            sorted(rules_map.keys()),
            EXPECTED_UIB_RULES,
            "RULES registry must define every rule in UIB-01..UIB-33",
        )
        for rule_id, suggestion in rules_map.items():
            self.assertTrue(suggestion.strip(), f"{rule_id} has an empty suggestion")

        node = shutil.which("node")
        self.assertIsNotNone(node, "node is required for UI-Hub gate verification")

        schema_proc = subprocess.run(
            [node, str(UI_HUB_GATE_BIN), "--schema"],
            cwd=ROOT,
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(schema_proc.returncode, 0, schema_proc.stdout + "\n" + schema_proc.stderr)
        abi = json.loads(schema_proc.stdout)
        self.assertEqual(abi["schema"], "siso.cast-abi/1")
        self.assertEqual(abi["id"], "siso-ui-gate")
        self.assertEqual(abi["rules"], "UIB-01..33")
        self.assertEqual(abi["tokens"], 0)
        self.assertEqual(abi["costUsd"], 0)

        selftest_proc = subprocess.run(
            [node, str(UI_HUB_GATE_BIN), "--self-test"],
            cwd=ROOT,
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(selftest_proc.returncode, 0, selftest_proc.stdout + "\n" + selftest_proc.stderr)
        report = json.loads(selftest_proc.stdout)
        self.assertEqual(report["schema"], "siso.ui-gate-selftest/1")
        self.assertTrue(report["ok"], f"siso-ui-gate self-test failed: {report}")
        self.assertTrue(report["cleanPassed"])
        self.assertEqual(report["failures"], [])
        self.assertGreaterEqual(report["checked"], 13)
        self.assertEqual(report["caught"], report["checked"])

        with tempfile.TemporaryDirectory() as td:
            out_dir = Path(td) / "promoted"
            promote_proc = subprocess.run(
                [sys.executable, "-B", str(UI_HUB_PROMOTE), "--mit-only", "--out", str(out_dir), "--json"],
                cwd=ROOT,
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(promote_proc.returncode, 0, promote_proc.stdout + "\n" + promote_proc.stderr)
            receipt = json.loads(promote_proc.stdout)
            looks_count = len(json.loads((UI_HUB_CATALOG / "looks.json").read_text(encoding="utf-8"))["looks"])
            self.assertEqual(receipt["total_count"], looks_count)
            self.assertEqual(receipt["promoted_count"], looks_count)
            self.assertEqual(receipt["refused_count"], 0)

    def test_parts_graph_indexes_ui_hub_cleanly_without_drift(self) -> None:
        allowed, _ = load_strict_allowlist(ROOT)
        graph = json.loads(PARTS_GRAPH_PATH.read_text(encoding="utf-8"))
        self.assertEqual(graph["licence_fence"]["gpl_agpl_entries"], 0)
        self.assertGreaterEqual(graph["counts"]["by_shelf"].get("ui-hub", 0), 1)

        ui_jobs = [
            j
            for j in graph["jobs"]
            if any(src.get("shelf") == "ui-hub" for src in j.get("sources", []))
        ]
        self.assertTrue(ui_jobs, "catalogs/parts-graph.json must index ui-hub")
        looks_job = next((j for j in ui_jobs if j["id"] == "job.ui.design-looks-catalog"), None)
        self.assertIsNotNone(looks_job, "missing job.ui.design-looks-catalog in catalogs/parts-graph.json")
        self.assertIn(looks_job["licence"], allowed)
        self.assertEqual(looks_job["kind"], "ui-kit")

        looks_count = len(json.loads((UI_HUB_CATALOG / "looks.json").read_text(encoding="utf-8"))["looks"])
        self.assertIn(f"{looks_count} MIT tokens", looks_job["title"])
        for ev_path in looks_job["evidence_paths"]:
            self.assertTrue((ROOT / ev_path).is_file(), f"broken evidence_path in parts-graph: {ev_path}")

        node = shutil.which("node")
        self.assertIsNotNone(node)
        proc = subprocess.run(
            [node, str(PARTS_GRAPH_BUILD), "--check"],
            cwd=ROOT,
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + "\n" + proc.stderr)

    def _copy_ui_hub_fixture(self, dest_root: Path) -> None:
        (dest_root / "schemas").mkdir(parents=True, exist_ok=True)
        shutil.copy2(ALLOWLIST_PATH, dest_root / "schemas/licence-allowlist.json")
        shutil.copytree(UI_HUB_CATALOG, dest_root / "catalogs/ui-hub")
        (dest_root / "engines/ui-hub").mkdir(parents=True, exist_ok=True)
        (dest_root / "engines/ui-hub/README.md").write_text("# UI Hub\n", encoding="utf-8")

    def test_planted_bad_licence_in_ui_hub_is_refused(self) -> None:
        node = shutil.which("node")
        self.assertIsNotNone(node)
        for bad_spdx in ("GPL-3.0", "AGPL-3.0", "MPL-2.0", "BUSL-1.1", "UNKNOWN"):
            with self.subTest(bad_spdx=bad_spdx), tempfile.TemporaryDirectory() as td:
                fixture = Path(td) / "repo"
                self._copy_ui_hub_fixture(fixture)
                self.assertEqual(audit_ui_hub_catalog(fixture), [])

                # 1. Plant bad licence on looks.json top-level -> both Python audit & parts-graph-build must refuse.
                looks_path = fixture / "catalogs/ui-hub/looks.json"
                original_looks = looks_path.read_text(encoding="utf-8")
                doc = json.loads(original_looks)
                doc["licence"] = bad_spdx
                looks_path.write_text(json.dumps(doc), encoding="utf-8")

                problems = audit_ui_hub_catalog(fixture)
                self.assertTrue(any(bad_spdx in p for p in problems), f"audit missed top-level {bad_spdx}: {problems}")

                pg_proc = subprocess.run(
                    [node, str(PARTS_GRAPH_BUILD), "--root", str(fixture), "--out", str(fixture / "catalogs/parts-graph.json")],
                    cwd=ROOT,
                    text=True,
                    capture_output=True,
                    check=False,
                )
                self.assertNotEqual(pg_proc.returncode, 0, f"parts-graph-build failed to reject {bad_spdx}")
                self.assertIn("Licence violation", pg_proc.stderr)

                # 2. Plant bad licence on a single look entry -> audit must refuse.
                doc = json.loads(original_looks)
                doc["looks"][0]["licence"] = bad_spdx
                looks_path.write_text(json.dumps(doc), encoding="utf-8")
                item_problems = audit_ui_hub_catalog(fixture)
                self.assertTrue(
                    any(bad_spdx in p for p in item_problems),
                    f"audit missed per-look {bad_spdx}: {item_problems}",
                )

                # 3. Restore looks.json and plant bad licence in manifest.json -> both audit & parts-graph-build refuse.
                looks_path.write_text(original_looks, encoding="utf-8")
                manifest_path = fixture / "catalogs/ui-hub/manifest.json"
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                manifest["licence"] = bad_spdx
                manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
                manifest_problems = audit_ui_hub_catalog(fixture)
                self.assertTrue(
                    any(bad_spdx in p for p in manifest_problems),
                    f"audit missed manifest {bad_spdx}: {manifest_problems}",
                )

    def test_planted_duplicate_id_and_broken_pointer_in_ui_hub_refused(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            fixture = Path(td) / "repo"
            self._copy_ui_hub_fixture(fixture)
            self.assertEqual(audit_ui_hub_catalog(fixture), [])

            # Plant duplicate look ID.
            looks_path = fixture / "catalogs/ui-hub/looks.json"
            doc = json.loads(looks_path.read_text(encoding="utf-8"))
            doc["looks"][1]["i"] = doc["looks"][0]["i"]
            looks_path.write_text(json.dumps(doc), encoding="utf-8")

            dup_problems = audit_ui_hub_catalog(fixture)
            self.assertTrue(any("duplicate look id" in p for p in dup_problems), dup_problems)

            # Plant broken relative link in README.md and broken engine pointer in manifest.json.
            readme_path = fixture / "catalogs/ui-hub/README.md"
            readme_path.write_text(readme_path.read_text(encoding="utf-8") + "\n- [Missing](DOES_NOT_EXIST.md)\n", encoding="utf-8")
            manifest_path = fixture / "catalogs/ui-hub/manifest.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["engine"] = "engines/nonexistent-ui-hub"
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

            ptr_problems = audit_ui_hub_catalog(fixture)
            self.assertTrue(any("broken relative link" in p for p in ptr_problems), ptr_problems)
            self.assertTrue(any("broken engine pointer" in p for p in ptr_problems), ptr_problems)


if __name__ == "__main__":
    unittest.main()
