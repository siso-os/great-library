import datetime as dt
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import schema  # noqa: E402
import shards  # noqa: E402

SHELF = schema.ROOT / "catalogs/architecture-patterns"
NOW = dt.datetime(2026, 12, 29, tzinfo=dt.timezone.utc)


class Lifecycle(unittest.TestCase):
    def setUp(self):
        self.row = json.loads((SHELF / "shards/p12.shard.json").read_text())

    def test_required_fields_and_types(self):
        self.assertEqual(shards.validate(self.row, NOW), [])
        for field in shards.CONTRACT["required"]:
            planted = self.row.copy()
            del planted[field]
            self.assertTrue(shards.validate(planted, NOW), field)
        for field, value in (("tier", True), ("tier", 4), ("ttl_days", 0), ("pillar", "unknown"),
                             ("reasoning", [" "]), ("sources", []), ("stage", "done"),
                             ("sources", [{"type": "url", "ref": "relative"}])):
            self.assertTrue(shards.validate({**self.row, field: value}, NOW), field)

    def test_wiring_and_proof_need_evidence(self):
        self.assertTrue(shards.validate(dict(self.row, stage="admitted", target_consumers=[]), NOW))
        self.assertTrue(shards.validate(dict(self.row, stage="wired"), NOW))
        wired = dict(self.row, stage="wired", wired_in=[{"repo": "example", "path": "gate.py"}])
        self.assertFalse(shards.validate(wired, NOW))
        proven = dict(wired, stage="proven")
        self.assertTrue(shards.validate(proven, NOW))
        proven["proof_receipt"] = dict(command="check", after="passed", verified_at=proven["updated_at"])
        self.assertFalse(shards.validate(proven, NOW))

    def test_stage_and_expiry_cannot_be_bypassed_by_an_edit(self):
        shards.check_transition(self.row, dict(self.row, stage="admitted"))
        with self.assertRaises(ValueError):
            shards.check_transition(self.row, dict(self.row, stage="proven"))
        later = NOW + dt.timedelta(days=31)
        self.row["updated_at"] = "2027-01-28T00:00:00Z"
        self.assertIn("past ttl_days", shards.validate(self.row, later))
        self.row["renewal"] = {"at": self.row["updated_at"], "reason": "repeat experiment"}
        self.assertFalse(shards.validate(self.row, later))

    def test_cut_requires_matching_grave_and_cannot_return(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            graveyard = directory / "graveyard.jsonl"
            path = directory / "p12.shard.json"
            path.write_text(json.dumps(self.row))
            self.assertEqual(len(shards.load(directory, NOW)), 1)
            cut = dict(self.row, stage="cut", cut_reason="failed trial", graveyard_ref="trial-1")
            path.write_text(json.dumps(cut))
            with self.assertRaisesRegex(ValueError, "graveyard"):
                shards.load(directory, NOW)
            grave = {k: cut[k] for k in ("id", "cut_reason", "graveyard_ref")}
            for value in ("", json.dumps(dict(grave, graveyard_ref="other"))):
                graveyard.write_text(value)
                with self.assertRaisesRegex(ValueError, "graveyard"):
                    shards.load(directory, NOW)
            graveyard.write_text(json.dumps(grave))
            self.assertEqual(shards.load(directory, NOW), {})
            path.write_text(json.dumps(self.row))
            with self.assertRaisesRegex(ValueError, "graveyard"):
                shards.load(directory, NOW)

    def test_index_drift(self):
        path = SHELF / "entries.json"
        doc = json.loads(path.read_text())
        doc["entries"][0]["success_criteria"] = "changed in index alone"
        with self.assertRaisesRegex(ValueError, "differs"):
            shards.project(path, doc)
