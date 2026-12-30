"""Synthetic tests for claims.claim_fields."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from claims import claim_fields


class TestClaimFields(unittest.TestCase):
    def test_taxonomy_reads_dict_or_list_shapes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "synth").mkdir()
            (root / "synth/taxonomy.json").write_text(json.dumps({"topics": ["evals", "systems", "business"]}))
            self.assertEqual(claim_fields.taxonomy(root=root), ["evals", "systems", "business"])

            explicit = root / "custom.json"
            explicit.write_text(json.dumps([{"id": "compilers"}, {"slug": "storage"}]))
            self.assertEqual(claim_fields.taxonomy(path=explicit), ["compilers", "storage"])

    def test_validate_accepts_valid_advice_and_prediction(self):
        topics = ["evals", "systems"]
        got = claim_fields.validate(
            {"importance": 4, "primary_topic": "evals", "speaker": "ada-example"},
            topics,
            "advice",
        )
        self.assertEqual(got, {"importance": 4, "primary_topic": "evals", "speaker": "ada-example"})

        pred = claim_fields.validate(
            {
                "importance": 5,
                "primary_topic": "systems",
                "speaker": "grace-example",
                "horizon": "2028-06",
                "resolves_if": "Measured p99 drops below 50 ms.",
            },
            topics,
            "prediction",
        )
        self.assertEqual(pred["status"], "open")
        self.assertEqual(pred["horizon"], "2028-06")

    def test_validate_rejects_bad_importance_topic_speaker_and_prediction_fields(self):
        topics = ["evals"]
        for bad in (
            {"importance": True, "primary_topic": "evals", "speaker": "ada"},
            {"importance": 6, "primary_topic": "evals", "speaker": "ada"},
            {"importance": 3, "primary_topic": "unknown", "speaker": "ada"},
            {"importance": 3, "primary_topic": "evals", "speaker": "Ada Example"},
        ):
            with self.assertRaises(ValueError):
                claim_fields.validate(bad, topics, "advice")

        for bad_pred in (
            {"importance": 3, "primary_topic": "evals", "speaker": "ada", "horizon": "next-year", "resolves_if": "x"},
            {"importance": 3, "primary_topic": "evals", "speaker": "ada", "horizon": None, "resolves_if": "   "},
        ):
            with self.assertRaises(ValueError):
                claim_fields.validate(bad_pred, topics, "prediction")


if __name__ == "__main__":
    unittest.main()
