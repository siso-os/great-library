"""Exercise the real generators on isolated copies of the tracked Git inputs."""
import atexit
import datetime
import functools
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

try:
    import fcntl
except ImportError:  # pragma: no cover
    fcntl = None

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import emit_site_facts as emit  # noqa: E402
import library  # noqa: E402

ROOT = emit.ROOT
EMITTER = "engines/library/emit_site_facts.py"
OUTPUTS = ("AGENTS.md", "ECOSYSTEM.json", "site-facts.json")


def encoded(data):
    return (json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode()


def _clone_dir(src, dst):
    proc = subprocess.run(["cp", "--reflink=auto", "-a", str(src), str(dst)], capture_output=True, check=False)
    if proc.returncode != 0:
        if dst.exists():
            shutil.rmtree(dst)
        shutil.copytree(src, dst)


def _build_checkout_template(dest):
    subprocess.run(["git", "checkout-index", "--all", f"--prefix={dest}/"], cwd=ROOT, check=True)
    subprocess.run(["git", "init", "-q"], cwd=dest, check=True)
    subprocess.run(["git", "add", "-f", "."], cwd=dest, check=True)
    # A routine change may leave ROOT's generated files old. Strict tests start from a refreshed copy.
    for args in ((EMITTER, "--boot"), ("engines/library/library.py", "bench", "--write-receipt", emit.RECEIPT_REL), (EMITTER,)):
        run(dest, *args)
    subprocess.run(["git", "add", "-f", "."], cwd=dest, check=True)
    return dest


@functools.lru_cache(maxsize=1)
def _checkout_template():
    shared = os.environ.get("GL_TEST_SHARED_CACHE")
    if shared and fcntl is not None:
        cache_dir = Path(shared)
        target = cache_dir / "site-facts-repo"
        if (target / ".git" / "index").is_file():
            return target
        with open(cache_dir / "site-facts-repo.lock", "w", encoding="utf-8") as lock_file:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
            if not (target / ".git" / "index").is_file():
                staging = cache_dir / f"site-facts-repo-staging-{os.getpid()}"
                _build_checkout_template(staging)
                os.replace(staging, target)
            return target
    tmp = tempfile.mkdtemp(prefix="gl-site-facts-template-")
    atexit.register(shutil.rmtree, tmp, True)
    return _build_checkout_template(Path(tmp) / "repo")


def checkout(dest):
    _clone_dir(_checkout_template(), dest)
    return dest


def run(root, *args, seed=1, success=True):
    proc = subprocess.run([sys.executable, "-B", *args], cwd=root, capture_output=True, text=True,
                          env={**os.environ, "TZ": "UTC", "PYTHONHASHSEED": str(seed)})
    if (proc.returncode == 0) != success:
        raise AssertionError(f"{args} exited {proc.returncode}\n{proc.stdout}\n{proc.stderr}")
    return proc.stdout + proc.stderr


class SiteFactsGate(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = checkout(Path(tmp.name) / "first")
        self.receipt = self.root / emit.RECEIPT_REL

    def test_live_repo_passes_under_two_seconds_without_a_new_measurement(self):
        with patch.object(library, "run_bench_receipt", side_effect=AssertionError("receipt re-timed")):
            t0 = time.perf_counter()
            self.assertEqual(emit.check_tree(ROOT), [])
            self.assertLess(time.perf_counter() - t0, 2.0)
        facts = json.loads(run(self.root, EMITTER, "--native"))
        self.assertEqual(facts["schema"], "siso.site-facts/1")
        self.assertFalse(facts["ships_to_clients"])
        self.assertNotIn("MPL-2.0", facts["licence_fence"]["allowed_spdx"])
        self.assertIn("MPL-2.0", facts["licence_fence"]["reference_only_spdx"])
        self.assertTrue(facts["licence_fence"]["client_promotion_strict_permissive_only"])
        self.assertEqual(facts["catalogs"]["god_questions"]["total_held_here"], 809)
        self.assertEqual(facts["catalogs"]["ui_hub"]["looks_held_here"], 133)
        self.assertEqual(facts["catalogs"]["books"]["published_index_books"], 79071)
        self.assertEqual(facts["catalogs"]["declassified"]["total_entries"], 94)
        self.assertEqual(facts["catalogs"]["people_graph"]["people_held_here"], 0)
        self.assertTrue(facts["benchmark"]["passed_gate"])

    def test_two_clean_renders_equal_git_blobs(self):
        second = checkout(self.root.parent / "second path")
        for seed, root in enumerate((self.root, second), 1):
            for name in (*OUTPUTS, "web/index.html"):
                (root / name).unlink()
            run(root, EMITTER, seed=seed)
            run(root, "web/build.py", seed=seed)
            for name in (*OUTPUTS, "web/index.html", emit.RECEIPT_REL):
                raw = (root / name).read_bytes()
                self.assertEqual(raw, subprocess.check_output(["git", "show", ":" + name], cwd=root))
                self.assertFalse(raw.startswith(b"\xef\xbb\xbf"))
                self.assertEqual(raw, raw.rstrip(b"\r\n") + b"\n")
                if name.endswith(".json"):
                    self.assertEqual(raw, encoded(json.loads(raw)))
            run(root, EMITTER, "--check")

    def test_input_digest_uses_git_blob_bytes_and_modes(self):
        entries = subprocess.check_output(["git", "ls-files", "--stage", "-z"], cwd=self.root)
        inputs = []
        for row in entries.rstrip(b"\0").split(b"\0"):
            metadata, name = row.split(b"\t", 1)
            mode, oid, _ = metadata.split()
            if name.decode() not in (*OUTPUTS, "web/index.html", emit.RECEIPT_REL):
                inputs.append((name, mode, oid))
        batch = b"".join(oid + b"\n" for _, _, oid in inputs)
        blobs = io.BytesIO(subprocess.check_output(["git", "cat-file", "--batch"], input=batch, cwd=self.root))
        digest = sha256()
        for name, mode, oid in inputs:
            actual, kind, size = blobs.readline().split()
            self.assertEqual((actual, kind), (oid, b"blob"))
            blob = blobs.read(int(size))
            self.assertEqual(blobs.read(1), b"\n")
            digest.update(b"\0".join((name, mode, sha256(blob).hexdigest().encode())) + b"\n")
        self.assertEqual(digest.hexdigest(), json.loads((self.root / "site-facts.json").read_bytes())["inputsSha256"])

    def test_inventory_and_receipt_have_separate_seals(self):
        doc = json.loads((self.root / "ECOSYSTEM.json").read_bytes())
        self.assertEqual(set(doc), {"schema", "inspection"})
        record = doc["inspection"]
        self.assertEqual(doc["schema"], "siso.ecosystem/1")
        self.assertEqual(record["status"], "verified")
        self.assertEqual(record["boot_bytes"], (self.root / "AGENTS.md").stat().st_size)
        self.assertLessEqual(record["boot_bytes"], 4096)
        self.assertEqual(record["counts"]["components"], 7)
        self.assertEqual(record["counts"]["capabilities.shelf"], 25)
        self.assertEqual(record["counts"]["catalogs.frontier_patterns.entries_held_here"], 174)
        self.assertEqual(record["counts"]["catalogs.architecture_patterns.entries_held_here"], 15)
        for group in ("components", "edges", "sources", "capabilities", "checks", "benchmarks"):
            self.assertEqual(record["counts"][group], len(record[group]))
        facts = json.loads((self.root / "site-facts.json").read_bytes())
        self.assertEqual(facts["schema"], "siso.site-facts/2")
        self.assertEqual(facts["inventorySha256"], sha256(encoded(record)).hexdigest())
        self.assertEqual(facts["inputsSha256"], record["inputsSha256"])
        self.assertEqual(facts["results"], list(record["receipts"].values()))
        result, = facts["results"]
        self.assertEqual(result["sha256"], sha256(self.receipt.read_bytes()).hexdigest())
        self.assertEqual(result["measuredInputsSha256"], library.inputs_sha256(self.root))
        self.assertEqual(result["value"], json.loads(self.receipt.read_bytes())["score"]["passed"])

    def test_sources_preserve_modes_destinations_and_both_pin_types(self):
        path = self.root / "SOURCES.json"
        data = json.loads(path.read_bytes())
        source = data["sources"][0]
        source.update(commit=None, sha256="a" * 64)
        path.write_bytes(encoded(data))
        indexed = {row["id"]: row for row in emit.origins(self.root)}
        self.assertEqual(len(indexed), len(data["sources"]))
        for original in data["sources"]:
            row = indexed[original["id"]]
            self.assertEqual(row["into"], original["into"])
            self.assertEqual(row["license"], original["licence"])
            if original["origin_visibility"] == "private":
                self.assertIsNone(row["repo"])
            if original["commit"]:
                self.assertEqual(row["pin"], "git:" + original["commit"])
                self.assertEqual(row["kind"], "external" if original["mode"] == "pointer" else original["mode"])
        self.assertEqual(indexed[source["id"]]["pin"], "sha256:" + "a" * 64)
        self.assertEqual(indexed["great-library"]["kind"], "local")
        self.assertIsNone(indexed["great-library"]["pin"])

    def test_out_of_date_bytes_and_crlf_are_rejected(self):
        for name in OUTPUTS:
            path = self.root / name
            raw = path.read_bytes()
            path.write_bytes(raw.replace(b"\n", b"\r\n"))
            self.assertIn(f"{name} is out of date", run(self.root, EMITTER, "--check", success=False))
            path.write_bytes(raw)

    def test_drifted_catalog_count_is_rejected(self):
        path = self.root / "catalogs/ui-hub/looks.json"
        data = json.loads(path.read_bytes())
        data["looks"].pop()
        path.write_bytes(encoded(data))
        errors = emit.check_facts(self.root)
        self.assertTrue(any("out of date" in e for e in errors), errors)
        self.assertTrue(any("inputs_sha256 drift" in e for e in errors), errors)

    def test_forged_score_fails_even_with_regenerated_facts_and_valid_hash(self):
        receipt = json.loads(self.receipt.read_bytes())
        receipt["score"]["passed"] += 1
        self.assertIs(receipt["score"]["passed_gate"], True)
        self.assertEqual(receipt["inputs_sha256"], library.inputs_sha256(self.root))
        self.receipt.write_bytes(encoded(receipt))
        run(self.root, EMITTER)
        facts = json.loads((self.root / "site-facts.json").read_bytes())
        self.assertEqual(facts["results"][0]["value"], receipt["score"]["passed"])
        error = run(self.root, EMITTER, "--check", success=False)
        self.assertIn("score disagrees", error)
        self.assertNotIn("out of date", error)

    def test_forged_tokens_rows_threshold_or_hash_are_rejected(self):
        raw = self.receipt.read_bytes()
        for field, reason in (("tokens", "tokens disagrees"), ("questions", "question rows"),
                              ("score", "score disagrees"), ("inputs_sha256", "inputs_sha256 drift")):
            with self.subTest(field=field):
                receipt = json.loads(raw)
                if field == "tokens":
                    receipt[field]["passed_median"] += 1
                elif field == "questions":
                    receipt[field][0]["tokens"] += 1
                elif field == "score":
                    receipt[field]["pass_at"] -= 1
                else:
                    receipt[field] = "0" * 64
                self.receipt.write_bytes(encoded(receipt))
                run(self.root, EMITTER)
                self.assertIn(reason, run(self.root, EMITTER, "--check", success=False))

    def test_boot_edit_changes_the_replay_and_oversized_template_fails(self):
        boot = self.root / "AGENTS.md"
        boot.write_bytes(boot.read_bytes() + b"one extra line\n")
        error = run(self.root, EMITTER, "--check", success=False)
        self.assertNotIn("inputs_sha256 drift", error)  # a generated page is not an input
        self.assertIn("question rows differ", error)
        self.assertIn("AGENTS.md is out of date", error)
        template = self.root / "docs/agents.in.md"
        template.write_text("<!-- inventory -->\n" + "é" * 2048 + "\n", encoding="utf-8")
        self.assertIn("4096", run(self.root, EMITTER, "--boot", success=False))

    def stage(self, name, data):
        (self.root / name).write_bytes(data)
        subprocess.run(["git", "add", "-f", name], cwd=self.root, check=True)

    def test_check_tree_accepts_unrelated_edits_that_make_strict_check_fail(self):
        run(self.root, EMITTER, "--check-tree")
        for name in ("README.md", "engines/library/holdings.py", "docs/decisions/ADR-0001-great-library-boundary.md"):
            self.stage(name, (self.root / name).read_bytes() + b"\n# one more line\n")
        self.stage("docs/one-more-page.md", b"# One more page\n\nNothing here.\n")
        strict = run(self.root, EMITTER, "--check", success=False)
        self.assertIn("ECOSYSTEM.json is out of date", strict)
        self.assertIn("inputs_sha256 drift", strict)
        self.assertIn("ok ", run(self.root, EMITTER, "--check-tree"))

    def test_check_tree_rejects_every_planted_corruption(self):
        names = (*OUTPUTS, emit.RECEIPT_REL, emit.TEMPLATE, "layers.json", "SOURCES.json", "catalogs/ui-hub/manifest.json")
        clean = {name: (self.root / name).read_bytes() for name in names}

        def edit(name, change):
            data = json.loads(clean[name])
            change(data)
            return name, encoded(data)

        def reseal(change):
            """Damage the inventory and fix its seal, so only the deeper check can object."""
            name, eco = edit("ECOSYSTEM.json", change)
            seal = sha256(encoded(json.loads(eco)["inspection"])).hexdigest()
            return [(name, eco), edit("site-facts.json", lambda d: d.update(inventorySha256=seal))]

        eco, facts, receipt = "ECOSYSTEM.json", "site-facts.json", emit.RECEIPT_REL
        faults = {
            "schema": ([edit(eco, lambda d: d.update(schema="siso.ecosystem/9"))], "invalid schema"),
            "inspection schema": (reseal(lambda d: d["inspection"].update(schema="other/1")), "invalid inspection schema"),
            "facts schema": ([edit(facts, lambda d: d.update(schema="siso.site-facts/1"))], "site-facts.json: invalid schema"),
            "boot_bytes": (reseal(lambda d: d["inspection"].update(boot_bytes=1)), "boot_bytes 1"),
            "seal": ([edit(facts, lambda d: d.update(inventorySha256="0" * 64))], "inventorySha256 drift"),
            "unsealed inventory": ([edit(eco, lambda d: d["inspection"]["sources"][0].update(license="GPL"))], "inventorySha256 drift"),
            "inputs": ([edit(facts, lambda d: d.update(inputsSha256="0" * 64))], "inputsSha256 differs"),
            "public count": ([edit(facts, lambda d: d["counts"][0].update(value=9999))], "counts differ"),
            "public result": ([edit(facts, lambda d: d["results"][0].update(value=9999))], "results differ"),
            "inventory count": (reseal(lambda d: d["inspection"]["counts"].update(edges=99)), "count of edges"),
            "lost field": (reseal(lambda d: d["inspection"].pop("edges")), "invalid inspection input"),
            "not JSON": ([(eco, b"<<<<<<< ours\n")], "invalid inspection input"),
            "not canonical": ([(facts, clean[facts] + b"\n")], "not canonical"),
            "hand-edited boot page": ([("AGENTS.md", clean["AGENTS.md"].replace(b"licence", b"license", 1))], "AGENTS.md: text"),
            "template without its page": ([(emit.TEMPLATE, clean[emit.TEMPLATE] + b"new rule\n")], "AGENTS.md: text"),
            "boot page over budget": ([(emit.TEMPLATE, clean[emit.TEMPLATE] + b"x" * 4096 + b"\n")], "4096"),
            "forged score": ([edit(receipt, lambda d: d["score"].update(passed=d["score"]["passed"] + 1))], "score disagrees"),
            "forged row": ([edit(receipt, lambda d: d["questions"][0].update(tokens=1))], "tokens disagrees"),
            "lost row": ([edit(receipt, lambda d: d["questions"].pop())], "do not match the specification"),
            "swapped receipt": ([edit(receipt, lambda d: d.update(elapsed_ms=1.5))], "result differs"),
            "broken layers": ([("layers.json", b"{}\n")], "invalid inspection input"),
            "broken sources": ([("SOURCES.json", b"[]\n")], "invalid inspection input"),
            "wrong shelf id": ([edit("catalogs/ui-hub/manifest.json", lambda d: d.update(id="other"))], "wrong shelf id"),
        }
        for label, (edits, message) in faults.items():
            with self.subTest(fault=label):
                for name, data in edits:
                    self.assertNotEqual(data, clean[name])
                    self.stage(name, data)
                errors = emit.check_tree(self.root)
                for name, _ in edits:
                    self.stage(name, clean[name])
                self.assertTrue(any(message in error for error in errors), errors)
        self.assertEqual(emit.check_facts(self.root), [])

    def test_check_tree_rejects_unstaged_missing_or_unstable_outputs_and_a_failed_gate(self):
        path = self.root / "site-facts.json"
        raw = path.read_bytes()
        path.write_bytes(raw + b"\n")
        self.assertIn("index differs", run(self.root, EMITTER, "--check-tree", success=False))
        path.unlink()
        self.assertIn("missing tracked site-facts.json", run(self.root, EMITTER, "--check-tree", success=False))
        path.write_bytes(raw)
        good = emit.render(self.root)
        with patch.object(emit, "render", side_effect=[good, {**good, "ECOSYSTEM.json": b"other"}]):
            self.assertEqual(emit.check_tree(self.root), ["ECOSYSTEM.json: two renders differ"])
        spec, rows = library.bench(self.root)
        with patch.object(library, "bench", return_value=(spec, [(row[0], False, *row[2:]) for row in rows])):
            self.assertEqual(emit.check_tree(self.root), ["the benchmark does not pass its gate on this tree"])

    def test_ci_is_strict_on_release_branches_only(self):
        ci = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
        self.assertRegex(ci, r"HEAD_REF: \$\{\{ github\.head_ref \}\}\n +run: \|\n"
                             r' +if \[\[ "\$HEAD_REF" == release/\* \]\]; then\n +python3 -B \S+emit_site_facts\.py --check\n'
                             r" +else\n +python3 -B \S+emit_site_facts\.py --check-tree\n +fi\n")

    def test_web_drift_is_rejected_by_the_native_check(self):
        run(self.root, "web/build.py", "--check")
        path = self.root / "web/index.html"
        path.write_bytes(path.read_bytes() + b"<!-- extra line -->\n")
        self.assertIn("out of date", run(self.root, "web/build.py", "--check", success=False))

    def test_untracked_files_cannot_enter_either_hash_or_either_document(self):
        before = {p: (self.root / p).read_bytes() for p in OUTPUTS}
        for name in ("docs/extra.md", "catalogs/extra/manifest.json", "catalogs/god-questions/tier-1/extra.jsonl",
                     "catalogs/books/manifests/schemas/extra.json", "catalogs/people-graph/schema/v3/ddl/extra.sql"):
            path = self.root / name
            path.parent.mkdir(exist_ok=True)
            path.write_text("untracked\n")
        run(self.root, EMITTER)
        self.assertEqual(before, {p: (self.root / p).read_bytes() for p in OUTPUTS})
        run(self.root, EMITTER, "--check")

    def test_receipt_writer_round_trips_cleanly(self):
        _, _, receipt = library.run_bench_receipt(self.root)
        self.assertEqual(receipt["schema"], "great-library.bench-receipt/1")
        self.assertEqual(receipt["command"], "python3 engines/library/library.py bench")
        self.assertGreaterEqual(receipt["score"]["passed"], receipt["score"]["pass_at"])
        self.assertTrue(receipt["score"]["passed_gate"])
        self.assertGreater(receipt["elapsed_ms"], 0.0)
        receipt["elapsed_ms"] = 678.9
        self.receipt.write_bytes(encoded(receipt))
        self.assertEqual(emit.verify_receipt(self.root), [])
        self.assertEqual(emit.compute_facts(self.root)["benchmark"]["elapsed_ms"], 678.9)


def validate_contract(path):
    """Evaluate the vocabulary of the SHA-pinned inspection-v1 schema in public CI."""
    contract = json.loads(path.read_bytes())
    types = {"null": (type(None),), "boolean": (bool,), "integer": (int,), "number": (int, float),
             "object": (dict,), "array": (list,), "string": (str,)}
    keywords = set(("$schema $id $comment $defs title description examples x-conformance $ref type const enum "
                    "anyOf oneOf if then else minimum maximum pattern format minItems uniqueItems items "
                    "required properties propertyNames additionalProperties maxProperties").split())

    def matches(value, rule):
        if isinstance(rule, bool):
            return rule
        if rule.keys() - keywords:
            raise ValueError(f"unsupported contract keywords {rule.keys() - keywords}")
        if "$ref" in rule:
            target = contract
            for key in rule["$ref"].split("/")[1:]:
                target = target[key]
            return matches(value, target)
        if "type" in rule:
            names = rule["type"] if isinstance(rule["type"], list) else [rule["type"]]
            if not any(type(value) in types[name] for name in names):
                return False
        if "const" in rule and encoded(value) != encoded(rule["const"]):
            return False
        if "enum" in rule and value not in rule["enum"]:
            return False
        if "anyOf" in rule and not any(matches(value, option) for option in rule["anyOf"]):
            return False
        if "oneOf" in rule and sum(matches(value, option) for option in rule["oneOf"]) != 1:
            return False
        if "if" in rule:
            branch = "then" if matches(value, rule["if"]) else "else"
            if not matches(value, rule.get(branch, True)):
                return False
        if type(value) in (int, float):
            return rule.get("minimum", value) <= value <= rule.get("maximum", value)
        if isinstance(value, str):
            if "format" in rule:
                if rule["format"] != "date-time":
                    raise ValueError("unsupported contract format")
                datetime.datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
            return re.search(rule.get("pattern", ""), value) is not None
        if isinstance(value, list):
            if rule.get("uniqueItems") and len({encoded(v) for v in value}) != len(value):
                return False
            return len(value) >= rule.get("minItems", 0) and all(matches(v, rule.get("items", True)) for v in value)
        if isinstance(value, dict):
            if len(value) > rule.get("maxProperties", len(value)) or set(rule.get("required", [])) - value.keys():
                return False
            for key, item in value.items():
                if not matches(key, rule.get("propertyNames", True)):
                    return False
                child = rule.get("properties", {}).get(key, rule.get("additionalProperties", True))
                if not matches(item, child):
                    return False
        return True

    case = unittest.TestCase()
    base = next(example for example in contract["examples"] if example["id"] == "great-library")
    for vector in contract["x-conformance"]:
        if vector["base"] == base["id"]:
            case.assertEqual(matches(base | vector["patch"], contract), vector["error"] is None)
    for filename, name in (("ECOSYSTEM.json", "ecosystem"), ("site-facts.json", "facts")):
        raw = (ROOT / filename).read_bytes()
        data = json.loads(raw)
        case.assertEqual(raw, encoded(data))
        case.assertTrue(matches(data, contract["$defs"][name]), filename)
        record = data.get("inspection", data)
        for key in ("id", "domain", "repository", "source", "visibility", "root"):
            if name == "ecosystem" or key in ("id", "domain"):
                case.assertEqual(record[key], base[key])
    print("ok   inspection-v1 ecosystem, site facts and great-library conformance vectors")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--contract"]:
        validate_contract(Path(sys.argv[2]))
    else:
        unittest.main()
