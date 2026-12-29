#!/usr/bin/env python3
"""Unit and planted-fault tests for engines/library/graft_drift.py."""
from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
import datetime as dt
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import graft_drift as gd  # noqa: E402


def _write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def _make_synthetic_repo(base: Path) -> Path:
    """Build a minimal isolated Great Library tree with pinned OSS entries + shards."""
    _write_json(
        base / "schemas" / "licence-allowlist.json",
        {
            "allowed": ["MIT", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "ISC", "0BSD", "CC0-1.0"],
            "reference_only_spdx": ["MPL-2.0"],
        },
    )
    _write_json(
        base / "catalogs" / "finops-money-os" / "manifest.json",
        {
            "schema": "great-library.shelf/1",
            "id": "finops-money-os",
            "title": "FinOps & Money OS",
            "what": "Ledgers and billing engines.",
            "state": "held-here",
            "licence": "MIT",
            "ships_to_clients": False,
            "entries": 2,
            "unit": "entries",
            "sources": ["great-library"],
            "pii_audit": "pass",
        },
    )
    _write_json(
        base / "catalogs" / "finops-money-os" / "index.json",
        {
            "schema": "great-library.os-research-shelf/1",
            "shelf": "finops-money-os",
            "enterprise_os": "finops-billing-money-os",
            "licence": "MIT",
            "permissive_oss_repos": [
                {
                    "id": "fmo-alpha",
                    "repo": "acme/alpha-ledger",
                    "url": "https://github.com/acme/alpha-ledger",
                    "licence": "MIT",
                    "commit": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
                    "tag": "v1.2.0",
                    "version": "1.2.0",
                    "retrieved_at": "2026-12-20",
                    "category": "ledger",
                    "what": "Alpha ledger.",
                    "why_10x": "Fast.",
                    "siso_domain": "agency-os",
                },
                {
                    "id": "fmo-beta",
                    "repo": "acme/beta-billing",
                    "url": "https://github.com/acme/beta-billing",
                    "licence": "Apache-2.0",
                    "commit": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
                    "tag": "v2.0.1",
                    "version": "2.0.1",
                    "retrieved_at": "2026-12-25",
                    "category": "billing",
                    "what": "Beta billing.",
                    "why_10x": "Exact.",
                    "siso_domain": "agency-os",
                },
            ],
            "standards_and_papers": [],
            "public_thinkers": [],
            "engineering_blueprints": [],
        },
    )
    _write_json(
        base / "catalogs" / "security-os" / "manifest.json",
        {
            "schema": "great-library.shelf/1",
            "id": "security-os",
            "title": "Security OS",
            "what": "Security tooling.",
            "state": "held-here",
            "licence": "MIT",
            "ships_to_clients": False,
            "entries": 1,
            "unit": "entries",
            "sources": ["great-library"],
            "pii_audit": "pass",
        },
    )
    _write_json(
        base / "catalogs" / "security-os" / "entries.json",
        {
            "shelf": "security-os",
            "entries": [
                {
                    "id": "sec-gamma",
                    "shelf": "security-os",
                    "title": "acme/gamma-scanner",
                    "summary": "Scanner.",
                    "tags": ["scanner"],
                    "citation": {
                        "url": "https://github.com/acme/gamma-scanner",
                        "licence": "BSD-3-Clause",
                        "commit": "cccccccccccccccccccccccccccccccccccccccc",
                        "retrieved_at": "2026-01-01",
                        "locator": "tag:v0.9.0",
                    },
                }
            ],
        },
    )
    _write_json(
        base / "catalogs" / "frontier-patterns" / "shards" / "agency-os.finance.alpha-ledger.shard.json",
        {
            "schema": "siso.shard/1",
            "id": "agency-os.finance.alpha-ledger",
            "title": "Alpha Ledger Contract",
            "kind": "contract",
            "pillar": "agency-os",
            "sub_pillar": "finance/ledger",
            "tier": 0,
            "stage": "admitted",
            "why_10x": "Uses acme/alpha-ledger.",
            "reasoning": ["Backed by https://github.com/acme/alpha-ledger"],
            "sources": [
                {"type": "url", "ref": "https://github.com/acme/alpha-ledger", "note": "MIT ledger"}
            ],
            "success_criteria": "Zero drift.",
            "falsifier": "License flip passes.",
            "target_consumers": ["agency-os"],
            "wired_in": [],
            "created_at": "2026-12-20T00:00:00Z",
            "updated_at": "2026-12-20T00:00:00Z",
            "ttl_days": 60,
        },
    )
    return base


class GraftDriftLiveTests(unittest.TestCase):
    """Tests against the live siso-os/great-library checkout."""

    def test_live_offline_audit_is_clean(self) -> None:
        report = gd.check_graft_drift(ROOT, as_of=dt.date(2026, 12, 29), max_age_days=180)
        self.assertEqual(report["schema"], "siso.graft-drift/1")
        self.assertEqual(report["status"], "clean")
        self.assertGreaterEqual(report["summary"]["pins_checked"], 500)
        self.assertGreaterEqual(report["summary"]["unique_repos"], 450)
        self.assertEqual(report["summary"]["tombstones_total"], 0)
        self.assertEqual(report["tombstones"], [])

    def test_live_planted_license_flip_flags_real_shards(self) -> None:
        snapshot = {
            "schema": "siso.graft-drift-snapshot/1",
            "observed_at": "2026-12-29T00:00:00Z",
            "repos": {
                "tigerbeetle/tigerbeetle": {"spdx": "AGPL-3.0", "archived": False},
            },
        }
        report = gd.check_graft_drift(ROOT, snapshot_data=snapshot, as_of=dt.date(2026, 12, 29))
        self.assertEqual(report["status"], "drift_detected")
        self.assertGreaterEqual(report["summary"]["by_kind"][gd.TOMBSTONE_REVOKE_LICENSE_FLIP], 1)
        self.assertGreaterEqual(report["summary"]["affected_shards_total"], 1)
        for sh in report["affected_shards"]:
            self.assertEqual(sh["action"], "reverify")
            self.assertIn(gd.TOMBSTONE_REVOKE_LICENSE_FLIP, sh["tombstone_kinds"])
            self.assertIn("tigerbeetle/tigerbeetle", sh["repos"])


class GraftDriftPlantedFaultTests(unittest.TestCase):
    """Planted-fault unit tests on an isolated synthetic catalog tree."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp_path = Path(self._tmp.name)
        self.repo = _make_synthetic_repo(self.tmp_path / "repo")

    def test_planted_license_flip_mit_to_agpl_and_other_disallowed_spdx(self) -> None:
        for flipped_spdx, expected_family in (
            ("AGPL-3.0", "AGPL"),
            ("GPL-3.0-only", "GPL"),
            ("LGPL-3.0", "LGPL"),
            ("MPL-2.0", "MPL"),
            ("BUSL-1.1", "BUSL"),
            ("SSPL-1.0", "SSPL"),
            ("NONE", "NONE"),
        ):
            snap = {
                "schema": "siso.graft-drift-snapshot/1",
                "observed_at": "2026-12-29T00:00:00Z",
                "repos": {"acme/alpha-ledger": {"spdx": flipped_spdx}},
            }
            report = gd.check_graft_drift(
                self.repo,
                snapshot_data=snap,
                as_of=dt.date(2026, 12, 29),
                max_age_days=500,
            )
            self.assertEqual(report["status"], "drift_detected", f"missed flip to {flipped_spdx}")
            flips = [t for t in report["tombstones"] if t["kind"] == gd.TOMBSTONE_REVOKE_LICENSE_FLIP]
            self.assertEqual(len(flips), 1)
            self.assertEqual(flips[0]["severity"], "CRITICAL")
            self.assertEqual(flips[0]["action"], "REVOKE_AND_QUARANTINE")
            self.assertEqual(flips[0]["details"]["upstream_spdx"], flipped_spdx)
            self.assertEqual(flips[0]["details"]["license_family"], expected_family)
            self.assertEqual(flips[0]["affected_shards"], ["agency-os.finance.alpha-ledger"])

    def test_planted_archived_and_deleted_upstream(self) -> None:
        snap = {
            "schema": "siso.graft-drift-snapshot/1",
            "observed_at": "2026-12-29T00:00:00Z",
            "repos": {
                "acme/alpha-ledger": {"spdx": "MIT", "archived": True, "archived_at": "2026-12-28"},
                "acme/beta-billing": {"spdx": "Apache-2.0", "deleted": True, "status": "404"},
            },
        }
        report = gd.check_graft_drift(
            self.repo, snapshot_data=snap, as_of=dt.date(2026, 12, 29), max_age_days=500
        )
        archived = [t for t in report["tombstones"] if t["kind"] == gd.TOMBSTONE_ARCHIVE_UPSTREAM]
        self.assertEqual(len(archived), 2)
        repos_flagged = {t["repo"] for t in archived}
        self.assertEqual(repos_flagged, {"acme/alpha-ledger", "acme/beta-billing"})
        self.assertEqual(report["affected_shards"][0]["shard_id"], "agency-os.finance.alpha-ledger")

    def test_planted_osv_and_kev_vulnerability_matching(self) -> None:
        snap = {
            "schema": "siso.graft-drift-snapshot/1",
            "observed_at": "2026-12-29T00:00:00Z",
            "repos": {
                "acme/alpha-ledger": {
                    "spdx": "MIT",
                    "advisories": [
                        {
                            "id": "GHSA-aaaa-1111-bbbb",
                            "cve": "CVE-2026-40001",
                            "source": "OSV",
                            "kev": True,
                            "severity": "HIGH",
                            "summary": "Remote code execution in ledger parser.",
                            "affected_commits": ["aaaaaaaa"],  # 8-char prefix match
                            "fixed_in": "v1.2.1",
                        }
                    ],
                },
                "acme/beta-billing": {
                    "spdx": "Apache-2.0",
                    "advisories": [
                        {
                            "id": "GHSA-safe-fixed",
                            "cve": "CVE-2025-00001",
                            "severity": "HIGH",
                            "affected_versions": ["<2.0.0"],
                            "fixed_in": "2.0.0",
                        }
                    ],
                },
            },
            "advisories": [
                {
                    "id": "OSV-2026-9999",
                    "repo": "acme/gamma-scanner",
                    "cve": "CVE-2026-40099",
                    "severity": "HIGH",
                    "affected_versions": ["<1.0.0"],
                    "fixed_in": "1.0.0",
                }
            ],
        }
        report = gd.check_graft_drift(
            self.repo, snapshot_data=snap, as_of=dt.date(2026, 12, 29), max_age_days=500
        )
        vulns = [t for t in report["tombstones"] if t["kind"] == gd.TOMBSTONE_VULNERABLE_PIN]
        self.assertEqual(len(vulns), 2)
        by_repo = {t["repo"]: t for t in vulns}
        self.assertIn("acme/alpha-ledger", by_repo)
        self.assertIn("acme/gamma-scanner", by_repo)
        self.assertNotIn("acme/beta-billing", by_repo)  # fixed_in 2.0.0 <= 2.0.1
        # KEV elevates severity to CRITICAL
        self.assertEqual(by_repo["acme/alpha-ledger"]["severity"], "CRITICAL")
        self.assertTrue(by_repo["acme/alpha-ledger"]["details"]["kev"])
        self.assertEqual(by_repo["acme/alpha-ledger"]["affected_shards"], ["agency-os.finance.alpha-ledger"])

    def test_planted_staleness_past_max_age_days(self) -> None:
        # sec-gamma was retrieved 2026-01-01 -> 362 days old on 2026-12-29
        report = gd.check_graft_drift(self.repo, as_of=dt.date(2026, 12, 29), max_age_days=180)
        stale = [t for t in report["tombstones"] if t["kind"] == gd.TOMBSTONE_STALE_PIN]
        self.assertEqual(len(stale), 1)
        self.assertEqual(stale[0]["repo"], "acme/gamma-scanner")
        self.assertEqual(stale[0]["details"]["age_days"], 362)

        # Raising max_age_days above 362 clears it cleanly
        clean = gd.check_graft_drift(self.repo, as_of=dt.date(2026, 12, 29), max_age_days=400)
        self.assertEqual(clean["status"], "clean")
        self.assertEqual(clean["summary"]["tombstones_total"], 0)

    def test_deterministic_ordering_and_markdown_and_jsonl(self) -> None:
        snap_path = self.tmp_path / "snap.json"
        _write_json(
            snap_path,
            {
                "schema": "siso.graft-drift-snapshot/1",
                "observed_at": "2026-12-29T00:00:00Z",
                "repos": {
                    "acme/alpha-ledger": {"spdx": "AGPL-3.0", "archived": True},
                    "acme/beta-billing": {"spdx": "Apache-2.0", "commit_date": "2025-01-01"},
                },
            },
        )
        r1 = gd.check_graft_drift(self.repo, snapshot_path=snap_path, as_of=dt.date(2026, 12, 29), max_age_days=180)
        r2 = gd.check_graft_drift(self.repo, snapshot_path=snap_path, as_of=dt.date(2026, 12, 29), max_age_days=180)
        self.assertEqual(r1, r2)
        # Severity order: CRITICAL (REVOKE_LICENSE_FLIP) before HIGH (ARCHIVE_UPSTREAM) before MEDIUM (STALE_PIN)
        kinds = [t["kind"] for t in r1["tombstones"]]
        self.assertEqual(kinds[0], gd.TOMBSTONE_REVOKE_LICENSE_FLIP)
        self.assertIn(gd.TOMBSTONE_ARCHIVE_UPSTREAM, kinds)
        self.assertIn(gd.TOMBSTONE_STALE_PIN, kinds)

        md = gd.render_markdown(r1)
        self.assertIn("REVOKE_LICENSE_FLIP", md)
        self.assertIn("agency-os.finance.alpha-ledger", md)

    def test_cli_exit_codes_0_1_2(self) -> None:
        # Exit 0 when clean
        out0, err0 = io.StringIO(), io.StringIO()
        with redirect_stdout(out0), redirect_stderr(err0):
            rc0 = gd.main(["--root", str(self.repo), "--as-of", "2026-12-29", "--max-age-days", "400", "--json"])
        self.assertEqual(rc0, 0)
        self.assertEqual(json.loads(out0.getvalue())["status"], "clean")

        # Exit 1 when planted license flip triggers tombstone + write JSONL
        snap_path = self.tmp_path / "flip.json"
        tomb_jsonl = self.tmp_path / "tombstones.jsonl"
        _write_json(
            snap_path,
            {
                "schema": "siso.graft-drift-snapshot/1",
                "observed_at": "2026-12-29T00:00:00Z",
                "repos": {"acme/alpha-ledger": {"spdx": "AGPL-3.0"}},
            },
        )
        out1, err1 = io.StringIO(), io.StringIO()
        with redirect_stdout(out1), redirect_stderr(err1):
            rc1 = gd.main([
                "--root", str(self.repo),
                "--snapshot", str(snap_path),
                "--as-of", "2026-12-29",
                "--max-age-days", "400",
                "--write-tombstones", str(tomb_jsonl),
                "--json",
            ])
        self.assertEqual(rc1, 1)
        self.assertEqual(json.loads(out1.getvalue())["summary"]["by_kind"][gd.TOMBSTONE_REVOKE_LICENSE_FLIP], 1)
        lines = [json.loads(ln) for ln in tomb_jsonl.read_text(encoding="utf-8").splitlines() if ln.strip()]
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0]["kind"], gd.TOMBSTONE_REVOKE_LICENSE_FLIP)

        # Exit 2 on missing snapshot, invalid schema, bad --as-of, negative --max-age-days
        for bad_args in (
            ["--root", str(self.repo), "--snapshot", str(self.tmp_path / "missing.json")],
            ["--root", str(self.repo), "--as-of", "not-a-date"],
            ["--root", str(self.repo), "--max-age-days", "-5"],
        ):
            o, e = io.StringIO(), io.StringIO()
            with redirect_stdout(o), redirect_stderr(e):
                rc = gd.main(bad_args)
            self.assertEqual(rc, 2, f"expected exit 2 for {bad_args}, got {rc}")

        bad_schema = self.tmp_path / "bad-schema.json"
        _write_json(bad_schema, {"schema": "wrong/99", "repos": {}})
        o, e = io.StringIO(), io.StringIO()
        with redirect_stdout(o), redirect_stderr(e):
            rc_bad = gd.main(["--root", str(self.repo), "--snapshot", str(bad_schema)])
        self.assertEqual(rc_bad, 2)


if __name__ == "__main__":
    unittest.main()
