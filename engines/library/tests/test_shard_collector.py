"""Run the shipped CLI against isolated batches and the real catalog loader."""
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import shards  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]
CLI = ROOT / "engines/library/bin/siso-shard-collect"
CALLER = {"repo": "example", "path": "router.py"}
SOURCE = {"type": "url", "ref": "https://example.org/paper"}


def shard(key="routing", **changes):
    return {
        "schema": "siso.shard/1", "id": key, "title": "Routing", "kind": "pattern",
        "pillar": "agent-os", "sub_pillar": "routing/models", "tier": 0, "stage": "found",
        "why_10x": "Avoid 10x redundant calls.", "reasoning": ["Cache the plan."],
        "sources": [SOURCE], "success_criteria": "One lookup per plan.",
        "falsifier": "A second call on a cache hit.", "target_consumers": ["router"], "wired_in": [],
        "created_at": "2025-01-01T00:00:00Z", "updated_at": "2025-01-02T00:00:00Z",
        "ttl_days": 36500, **changes,
    }


def put(directory, row, name="input"):
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / (name + ".shard.json")
    path.write_text(json.dumps(row), encoding="utf-8")
    return path


def snapshot(root):
    return {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}


class Collector(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.a, self.b, self.dest = (self.root / x for x in ("a", "b", "catalog"))
        self.deny = self.root / "deny.txt"
        self.deny.write_text("# local test rules\nrestricted phrase\n/blocked[0-9]+/\n")

    def cli(self, *args, ok=True, default_rules=False):
        env = {**os.environ, "HOME": str(self.root), "SISO_OSS_DENY_FILE": str(self.deny)}
        if default_rules:
            del env["SISO_OSS_DENY_FILE"]
        proc = subprocess.run([sys.executable, "-m", "engines.library.shard_collector", *args],
                              cwd=ROOT, text=True, capture_output=True, env=env)
        self.assertEqual(proc.returncode, 0 if ok else 1, proc.stdout + proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)
        return proc.stdout

    def collect(self, *inputs, **options):
        return json.loads(self.cli("collect", "--from", *inputs, "--into", self.dest, "--json", **options))

    def test_frontier_catalog_ledger_and_generated_views(self):
        shelf = ROOT / "catalogs/frontier-patterns"
        directory = shelf / "shards"
        shards.load(directory)  # includes the per-shelf graveyard and lifecycle checks
        ids = {json.loads(p.read_text())["id"] for p in directory.rglob("*.shard.json")}
        self.assertEqual(len(ids), json.loads((shelf / "manifest.json").read_text())["entries"])
        promoted = set()
        for line in (shelf / "DISTILL-LEDGER.jsonl").read_text().splitlines():
            entry = json.loads(line)
            self.assertRegex(entry["rawPath"], r"^intake/[\w.-]+/[\w.-]+\.shard\.json$")
            self.assertRegex(entry["rawSha256"], r"^[a-f0-9]{64}$")
            promoted.update(entry["promotedIds"])
        self.assertEqual(ids, promoted)
        self.cli("distill", "--shards", directory, "--out", self.root / "index.json",
                 "--markdown", self.root / "backlog.md")
        for name in ("index.json", "backlog.md"):
            self.assertEqual((self.root / name).read_bytes(), (shelf / name).read_bytes(), name)

    def test_fan_out_dry_run_and_replay(self):
        put(self.a / "nested", shard())
        put(self.b, shard("second"))
        (self.a / "unrelated.json").write_text("{")
        expected = dict(added_count=2, merged_count=0, unchanged_count=0, rejected=[])
        self.assertEqual(self.collect(self.b, self.a, "--dry-run"), expected)
        self.assertFalse(self.dest.exists())
        self.assertEqual(self.collect(self.a, self.b), expected)
        self.assertEqual(len(shards.load(self.dest)), 2)
        before = snapshot(self.dest)
        self.assertEqual(self.collect(self.b, self.a, self.a)["unchanged_count"], 2)
        self.assertEqual(snapshot(self.dest), before)

    def test_lossless_union_and_order_independent_of_arguments(self):
        first = shard(stage="wired", wired_in=[CALLER], reasoning=["first", "shared"])
        second = shard(stage="wired", title="Revised", updated_at="2025-01-02T00:00:00.1Z",
                       reasoning=["shared", "last", "last"], target_consumers=["router", "next"],
                       wired_in=[CALLER, dict(CALLER, symbol="run")],
                       sources=[dict(reversed(list(SOURCE.items()))), dict(SOURCE, note="new"), {"type": "paper", "ref": "b"}])
        put(self.a, first)
        put(self.b, second)
        receipt = self.collect(self.b, self.a)
        self.assertEqual(receipt, dict(added_count=1, merged_count=1, unchanged_count=0, rejected=[]))
        result = shards.load(self.dest)["routing.shard.json"]
        self.assertEqual(result, dict(second, reasoning=["first", "shared", "last"]))
        before = snapshot(self.dest)
        self.assertEqual(self.collect(self.a, self.b)["unchanged_count"], 2)
        self.assertEqual(snapshot(self.dest), before)
        self.dest = self.root / "reverse"
        self.assertEqual(self.collect(self.a, self.b), receipt)
        self.assertEqual(snapshot(self.dest), before)

    def test_existing_file_preserves_name_identity_and_unique_evidence(self):
        path = put(self.dest / "nested", shard(), "legacy")
        put(self.a, shard(stage="reasoned", reasoning=["New evidence."], sources=[dict(SOURCE, note="repeat")]))
        self.assertEqual(self.collect(self.a)["merged_count"], 1)
        merged = json.loads(path.read_text())
        self.assertEqual(merged["created_at"], shard()["created_at"])
        self.assertEqual(merged["stage"], "reasoned")
        self.assertEqual(merged["reasoning"], ["Cache the plan.", "New evidence."])
        self.assertEqual(merged["sources"], [SOURCE, dict(SOURCE, note="repeat")])
        self.assertEqual(len(shards.load(self.dest)), 1)

    def test_faults_reject_the_entire_batch_and_report_every_invalid_input(self):
        put(self.dest, shard("existing"))
        before = snapshot(self.dest)
        put(self.a, shard("valid"))
        faults = [{k: v for k, v in shard().items() if k != field}
                  for field in ("why_10x", "falsifier", "success_criteria")]
        faults += [None, shard(tier=True), shard(updated_at="invalid"),
                   shard(updated_at="2025-02-30T00:00:00Z"), shard(ttl_days=1),
                   shard(sources=[dict(SOURCE, ref="http://example.org")])]
        for n, bad in enumerate(faults):
            put(self.b, bad, str(n))
        put(self.b, {}, "truncated").write_text("{")
        put(self.b, {}, "duplicate").write_text(json.dumps(shard()).replace('"type":', '"type":"file","type":'))
        receipt = self.collect(self.a, self.b, ok=False)
        self.assertEqual(len(receipt["rejected"]), len(faults) + 2)
        self.assertEqual(snapshot(self.dest), before)

    def test_illegal_transition_identity_change_and_resurrection(self):
        put(self.dest, shard())
        before = snapshot(self.dest)
        for row in (shard(stage="wired", wired_in=[CALLER]), shard(created_at="2024-01-01T00:00:00Z")):
            put(self.a, row)
            self.assertTrue(self.collect(self.a, ok=False)["rejected"])
            self.assertEqual(snapshot(self.dest), before)
        put(self.a, shard(stage="cut", cut_reason="failed", graveyard_ref="trial"))
        self.collect(self.a)
        self.assertEqual(shards.load(self.dest), {})
        retired = snapshot(self.dest)
        put(self.a, shard())
        self.assertTrue(self.collect(self.a, ok=False)["rejected"])
        self.assertEqual(snapshot(self.dest), retired)

    def test_older_evidence_and_existing_graveyard(self):
        path = put(self.dest, shard(title="Current", updated_at="2025-02-01T00:00:00Z"))
        put(self.a, shard(reasoning=["Older experiment."]))
        self.collect(self.a)
        merged = json.loads(path.read_text())
        self.assertEqual(merged["title"], "Current")
        self.assertEqual(merged["updated_at"], "2025-02-01T00:00:00Z")
        self.assertEqual(merged["reasoning"], ["Cache the plan.", "Older experiment."])
        (self.dest / "graveyard.jsonl").write_text(json.dumps({"id": "routing"}) + "\n")
        before = snapshot(self.dest)
        put(self.a, shard("new"))
        self.collect(self.a, ok=False)
        self.assertEqual(snapshot(self.dest), before)

    def test_filename_collision_cannot_overwrite_a_different_id(self):
        put(self.dest, shard("existing"), "routing")
        before = snapshot(self.dest)
        put(self.a, shard())
        self.collect(self.a, ok=False)
        self.assertEqual(snapshot(self.dest), before)

    def test_invalid_jump_between_inputs_never_creates_destination(self):
        put(self.a, shard())
        put(self.b, shard(stage="wired", wired_in=[CALLER]))
        self.assertIn("illegal transition", str(self.collect(self.b, self.a, ok=False)))
        self.assertFalse(self.dest.exists())

    def test_private_values_refused_without_echo(self):
        for value in ("/" + "home/user/notes", "/" + "Users/example/notes", "user" + "@" + "example.org",
                      "gh" + "p_" + "a1" * 18, "RESTRICTED_phrase", "Blocked42"):
            put(self.a, shard(sources=[dict(SOURCE, note=value)]))
            receipt = self.collect(self.a, ok=False)
            self.assertNotIn(value, str(receipt))
            self.assertFalse(self.dest.exists())
        default = self.root / ".local/state/siso-oss/deny.txt"
        default.parent.mkdir(parents=True)
        self.deny.rename(default)
        self.assertTrue(self.collect(self.a, default_rules=True, ok=False)["rejected"])
        self.assertFalse(self.dest.exists())

    def test_link_local_standard_is_public_but_host_addresses_are_private(self):
        put(self.a, shard(reasoning=["Block the RFC 3927 range 169.254.0.0/16."]))
        self.assertEqual(self.collect(self.a)["added_count"], 1)
        for suffix in ("0.0", "0.0/24", "1.2", "1.2/16"):
            put(self.b, shard(reasoning=["169.254." + suffix]))
            self.assertTrue(self.collect(self.b, ok=False)["rejected"])

    def test_logical_intake_refs_follow_argument_order_and_disambiguate_filenames(self):
        first = put(self.a, shard())
        second = put(self.b, shard("second"))
        ledger = self.root / "DISTILL-LEDGER.jsonl"
        args = ("--ledger", ledger, "--intake-ref", "intake/b")
        for extra in ((), ("--intake-ref", "../bad"), ("--intake-ref", "intake/b"),
                      ("--intake-ref", "/absolute"), ("--intake-ref", "blocked123")):
            self.collect(self.b, self.a, *args, *extra, ok=False)
            self.assertFalse(ledger.exists())
            self.assertFalse(self.dest.exists())
        self.collect(self.b, self.a, *args, "--intake-ref", "intake/a")
        rows = [json.loads(line) for line in ledger.read_text().splitlines()]
        self.assertEqual({r["rawPath"]: r["rawSha256"] for r in rows},
                         {"intake/a/input.shard.json": sha256(first.read_bytes()).hexdigest(),
                          "intake/b/input.shard.json": sha256(second.read_bytes()).hexdigest()})

    def test_bedrock_ledger_hashes_original_bytes_and_only_records_accepted_batches(self):
        raw = put(self.a / "nested", shard())
        raw.write_bytes(raw.read_bytes() + b"\r\n")
        ledger = self.a / "DISTILL-LEDGER.jsonl"
        self.collect(self.a, "--ledger", ledger, "--dry-run")
        self.assertFalse(ledger.exists())
        self.collect(self.a, "--ledger", ledger)
        before = ledger.read_bytes()
        entry = json.loads(before)
        self.assertEqual(entry["rawPath"], "nested/input.shard.json")
        self.assertEqual(entry["rawSha256"], sha256(raw.read_bytes()).hexdigest())
        self.assertEqual(entry["promotedIds"], ["routing"])
        self.assertTrue(entry["distilledAtUtc"].endswith("Z"))
        self.collect(self.a, "--ledger", ledger)
        self.assertEqual(ledger.read_bytes(), before)
        put(self.b, shard("second"))
        bad = put(self.b, shard("bad", tier=8), "bad")
        self.collect(self.b, "--ledger", ledger, ok=False)
        self.assertEqual(ledger.read_bytes(), before)
        bad.unlink()
        self.collect(self.b, "--ledger", ledger)
        self.assertTrue(ledger.read_bytes().startswith(before))
        self.assertEqual(len(ledger.read_text().splitlines()), 2)

    def test_unsafe_ledger_path_rejects_catalog_too(self):
        put(self.a, shard(), "blocked123")
        ledger = self.a / "DISTILL-LEDGER.jsonl"
        self.collect(self.a, "--ledger", ledger, ok=False)
        self.assertFalse(ledger.exists())
        self.assertFalse(self.dest.exists())

    def test_distill_is_reproducible_and_query_combines_filters(self):
        put(self.a, shard("z", stage="wired", wired_in=[CALLER]), "wired")
        put(self.a, shard("b", pillar="bedrock", tier=3))
        put(self.b, shard("a"))
        index, backlog = self.root / "index.json", self.root / "backlog.md"
        for roots in ((self.a, self.b), (self.b, self.a)):
            self.cli("distill", "--shards", *roots, "--out", index, "--markdown", backlog)
            if roots[0] == self.a:
                before = (index.read_bytes(), backlog.read_bytes())
            self.assertEqual((index.read_bytes(), backlog.read_bytes()), before)
        groups = json.loads(index.read_text())["groups"]
        self.assertEqual([g["unwired"] for g in groups], [["a"], [], ["b"]])
        self.assertIn("Avoid 10x", backlog.read_text())
        self.assertNotIn("`z`", backlog.read_text())
        put(self.b, shard("early", pillar="great-library", tier=0), "early")
        self.cli("distill", "--shards", self.a, self.b, "--out", index, "--markdown", backlog)
        self.assertLess(backlog.read_text().index("`early`"), backlog.read_text().index("`b`"))
        result = self.cli("query", "--shards", self.a, "--shards", self.b, "--pillar", "agent-os",
                          "--unwired", "--search", "CACHE lookup", "--sub-pillar", "routing/models",
                          "--tier", "0", "--kind", "pattern", "--stage", "found", "--format", "json")
        self.assertEqual(json.loads(result), [shard("a")])
        table = subprocess.check_output([CLI, "query", "--shards", self.a, "--tier", "3"], cwd=self.root,
                                        env={**os.environ, "SISO_OSS_DENY_FILE": str(self.deny)}, text=True)
        self.assertEqual(len(table.splitlines()), 2)
        self.assertIn("bedrock", table)
