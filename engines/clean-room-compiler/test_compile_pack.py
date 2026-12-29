"""Unit and planted-fault tests for the Clean-Room Knowledge Pack Compiler."""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
import compile_pack  # noqa: E402


def _build_fixture(root: Path) -> Path:
    """Create a minimal, self-contained copy of the five shelves needed by compile_pack."""
    (root / "schemas").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(ROOT / "schemas/licence-allowlist.json", root / "schemas/licence-allowlist.json")

    (root / "catalogs/vertical-atlas").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(ROOT / "catalogs/vertical-atlas/manifest.json", root / "catalogs/vertical-atlas/manifest.json")
    shutil.copyfile(ROOT / "catalogs/vertical-atlas/shop-retail.json", root / "catalogs/vertical-atlas/shop-retail.json")
    shutil.copyfile(ROOT / "catalogs/vertical-atlas/agency.json", root / "catalogs/vertical-atlas/agency.json")

    shutil.copyfile(ROOT / "catalogs/parts-graph.json", root / "catalogs/parts-graph.json")

    (root / "catalogs/god-questions/tier-1").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(ROOT / "catalogs/god-questions/manifest.json", root / "catalogs/god-questions/manifest.json")
    shutil.copyfile(
        ROOT / "catalogs/god-questions/tier-0-crown-12.json",
        root / "catalogs/god-questions/tier-0-crown-12.json",
    )
    shutil.copyfile(
        ROOT / "catalogs/god-questions/tier-1/B01-architecture.jsonl",
        root / "catalogs/god-questions/tier-1/B01-architecture.jsonl",
    )

    (root / "catalogs/frontier-patterns/shards").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(ROOT / "catalogs/frontier-patterns/manifest.json", root / "catalogs/frontier-patterns/manifest.json")
    shutil.copyfile(
        ROOT / "catalogs/frontier-patterns/DISTILL-LEDGER.jsonl",
        root / "catalogs/frontier-patterns/DISTILL-LEDGER.jsonl",
    )
    for shard_name in (
        "agency-os.sync.offline-pos-engine.shard.json",
        "agency-os.finance.bitemporal-double-entry-ledger.shard.json",
        "agency-os.ai.tenant-isolated-action-runtime.shard.json",
    ):
        shutil.copyfile(
            ROOT / "catalogs/frontier-patterns/shards" / shard_name,
            root / "catalogs/frontier-patterns/shards" / shard_name,
        )

    (root / "catalogs/people-graph/schema/v3/ddl").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(ROOT / "catalogs/people-graph/manifest.json", root / "catalogs/people-graph/manifest.json")
    shutil.copyfile(
        ROOT / "catalogs/people-graph/schema/v3/ARTIFACTS.sha256",
        root / "catalogs/people-graph/schema/v3/ARTIFACTS.sha256",
    )
    shutil.copyfile(
        ROOT / "catalogs/people-graph/schema/v3/PROVENANCE.json",
        root / "catalogs/people-graph/schema/v3/PROVENANCE.json",
    )
    shutil.copyfile(
        ROOT / "catalogs/people-graph/schema/v3/ddl/00_metadata_policy.sql",
        root / "catalogs/people-graph/schema/v3/ddl/00_metadata_policy.sql",
    )
    return root


class CleanRoomCompilerLiveTests(unittest.TestCase):
    def test_builtin_targets_compile_deterministically_with_full_citations(self):
        for target, expect_vertical in (("vn-retail-shop", True), ("agency", True), ("platform-ci", False)):
            with self.subTest(target=target):
                pack_a = compile_pack.compile_pack(target, root=ROOT)
                pack_b = compile_pack.compile_pack(target, root=ROOT)
                self.assertEqual(compile_pack.canonical_json_bytes(pack_a), compile_pack.canonical_json_bytes(pack_b))
                self.assertEqual(pack_a["schema"], "siso.knowledge-pack/1")
                self.assertFalse(pack_a["ships_to_clients"])
                self.assertTrue(pack_a["audit"]["clean_room_verified"])
                self.assertEqual(pack_a["audit"]["disallowed_licence_count"], 0)
                self.assertEqual(pack_a["audit"]["privacy_violations"], 0)
                self.assertEqual(pack_a["audit"]["real_people_count"], 0)
                self.assertGreater(pack_a["counts"]["oss_parts"], 0)
                self.assertGreater(pack_a["counts"]["god_questions"], 0)
                self.assertGreater(pack_a["counts"]["frontier_patterns"], 0)
                self.assertGreater(pack_a["counts"]["people_graph_patterns"], 0)
                if expect_vertical:
                    self.assertGreater(pack_a["counts"]["vertical_capabilities"], 0)
                # Background unverified refs in frontier-patterns / people-graph are stripped and counted.
                self.assertGreater(pack_a["audit"]["stripped_unverified_references"], 0)

    def test_cli_check_passes_on_live_repo(self):
        proc = subprocess.run(
            [sys.executable, "-B", str(HERE / "compile_pack.py"), "--check"],
            cwd=ROOT,
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("ok   clean-room-compiler:", proc.stdout)


class CleanRoomPlantedFaultTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = _build_fixture(Path(tmp.name) / "repo")

    def test_planted_gpl_agpl_unknown_licence_traps_are_rejected(self):
        for bad_licence in ("GPL-3.0", "AGPL-3.0", "MPL-2.0", "SSPL-1.0", "BUSL-1.1", "NOASSERTION", ""):
            with self.subTest(bad_licence=bad_licence):
                tmp_sub = tempfile.TemporaryDirectory()
                self.addCleanup(tmp_sub.cleanup)
                sub_root = _build_fixture(Path(tmp_sub.name) / "repo")
                pg_path = sub_root / "catalogs/parts-graph.json"
                pg = json.loads(pg_path.read_text(encoding="utf-8"))
                pg["jobs"][0]["licence"] = bad_licence
                pg_path.write_text(json.dumps(pg), encoding="utf-8")

                with self.assertRaises(compile_pack.LicenceViolationError):
                    compile_pack.compile_pack("vn-retail-shop", root=sub_root)

    def test_planted_gpl_in_vertical_recommended_package_is_rejected(self):
        va_path = self.root / "catalogs/vertical-atlas/shop-retail.json"
        doc = json.loads(va_path.read_text(encoding="utf-8"))
        doc["capabilities"][0]["recommended_packages"][0]["licence"] = "AGPL-3.0"
        va_path.write_text(json.dumps(doc), encoding="utf-8")

        with self.assertRaises(compile_pack.LicenceViolationError):
            compile_pack.compile_pack("vn-retail-shop", root=self.root)

    def test_planted_client_name_leak_is_rejected_without_echoing_secret(self):
        # Synthetic client marker planted in vertical catalog description.
        va_path = self.root / "catalogs/vertical-atlas/agency.json"
        doc = json.loads(va_path.read_text(encoding="utf-8"))
        planted_token = "acme-synthetic-client-corp"
        doc["capabilities"][0]["summary"] += f" Built exclusively for {planted_token}."
        va_path.write_text(json.dumps(doc), encoding="utf-8")

        with self.assertRaises(compile_pack.PrivacyViolationError) as ctx:
            compile_pack.compile_pack("agency", root=self.root, deny_words=[planted_token])
        self.assertNotIn(planted_token, str(ctx.exception))

        # Built-in private marker also rejected even without explicit deny_words.
        doc["capabilities"][0]["summary"] = "Includes private-client-internal data."
        va_path.write_text(json.dumps(doc), encoding="utf-8")
        with self.assertRaises(compile_pack.PrivacyViolationError):
            compile_pack.compile_pack("agency", root=self.root)

    def test_planted_home_path_and_email_leaks_are_rejected(self):
        shard_path = self.root / "catalogs/frontier-patterns/shards/agency-os.sync.offline-pos-engine.shard.json"
        shard = json.loads(shard_path.read_text(encoding="utf-8"))
        shard["why_10x"] += " See /" + "Users/ada/private-notes.md"
        shard_path.write_text(json.dumps(shard), encoding="utf-8")
        with self.assertRaises(compile_pack.PrivacyViolationError):
            compile_pack.compile_pack("vn-retail-shop", root=self.root)

        shard["why_10x"] = "Contact ada" + "@" + "company.io for details."
        shard_path.write_text(json.dumps(shard), encoding="utf-8")
        with self.assertRaises(compile_pack.PrivacyViolationError):
            compile_pack.compile_pack("vn-retail-shop", root=self.root)

    def test_planted_missing_citation_is_rejected(self):
        pg_path = self.root / "catalogs/parts-graph.json"
        pg = json.loads(pg_path.read_text(encoding="utf-8"))
        pg["jobs"][0]["sources"] = []
        pg_path.write_text(json.dumps(pg), encoding="utf-8")

        with self.assertRaises(compile_pack.CitationViolationError):
            compile_pack.compile_pack("vn-retail-shop", root=self.root)

        # Also test direct audit_compiled_pack catches missing sha256/url citations.
        allowed, ref_only, _ = compile_pack.load_allowlist(ROOT)
        pack = compile_pack.compile_pack("vn-retail-shop", root=ROOT)
        pack["oss_parts"][0]["citation"]["sha256"] = "not-a-sha"
        with self.assertRaises(compile_pack.CitationViolationError):
            compile_pack.audit_compiled_pack(pack, allowed, ref_only, ())

    def test_unverified_and_non_permissive_shard_background_refs_are_stripped(self):
        shard_path = self.root / "catalogs/frontier-patterns/shards/agency-os.sync.offline-pos-engine.shard.json"
        shard = json.loads(shard_path.read_text(encoding="utf-8"))
        shard["sources"] = [
            {"type": "url", "ref": "https://github.com/electric-sql/pglite", "licence": "Apache-2.0", "note": "ok"},
            {"type": "url", "ref": "https://github.com/frappe/erpnext", "licence": "GPL-3.0", "note": "copyleft"},
            {"type": "url", "ref": "https://example.org/unverified", "note": "no licence"},
        ]
        shard_path.write_text(json.dumps(shard), encoding="utf-8")

        pack = compile_pack.compile_pack("vn-retail-shop", root=self.root)
        matched = [p for p in pack["frontier_patterns"] if p["id"] == "agency-os.sync.offline-pos-engine"]
        self.assertEqual(len(matched), 1)
        refs = matched[0]["verified_references"]
        self.assertEqual(len(refs), 1)
        self.assertEqual(refs[0]["licence"], "Apache-2.0")
        self.assertGreaterEqual(pack["audit"]["stripped_unverified_references"], 2)


if __name__ == "__main__":
    unittest.main()
