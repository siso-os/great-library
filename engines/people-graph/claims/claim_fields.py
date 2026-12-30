"""Shared claim annotations and validation for transcript/written-work extraction and enrichment.

Stdlib only. Caller supplies a taxonomy file path or repository root (or sets PEOPLE_GRAPH_REPO).
"""
from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path

ROOT = Path(os.environ.get("PEOPLE_GRAPH_REPO", "."))
VERSION = "claims-v2-ai"
RULES = """Assess importance from 1 to 5: would a serious AI builder or executive still care in six months?
1 trivia or advertising, 2 narrow implementation detail, 3 useful scoped insight, 4 durable decision guidance,
5 unusually consequential and well supported. primary_topic must be exactly one supplied taxonomy ID.
speaker is the actual person speaking, as a lowercase kebab-case slug. Distinguish the speaker from people
they quote or discuss. Use unknown if the evidence does not identify a person. For predictions, horizon is
YYYY or YYYY-MM only if a deadline is supported, otherwise null. resolves_if is one observable test of the
forecast, faithful to its scope; never invent a deadline. status is open."""


def taxonomy(root: Path | str | None = None, path: Path | str | None = None) -> list[str]:
    """Load the allowed primary_topic IDs from synth/taxonomy.json (or explicit path)."""
    base = Path(root) if root is not None else ROOT
    target = Path(path) if path is not None else base / "synth/taxonomy.json"
    if target.exists():
        raw = target.read_bytes()
    else:
        for ref in ("origin/main", "origin/synth", "synth"):
            git = subprocess.run(["git", "show", f"{ref}:synth/taxonomy.json"], cwd=base, capture_output=True)
            if git.returncode == 0:
                raw = git.stdout
                break
        else:
            raise FileNotFoundError("synth/taxonomy.json has not landed in the checkout or fetched branches")
    data = json.loads(raw)
    if isinstance(data, dict):
        data = data.get("topics", data)
    if isinstance(data, dict):
        keys = list(data)
    else:
        keys = [r if isinstance(r, str) else r.get("id") or r["slug"] for r in data]
    if not keys or any(not isinstance(k, str) or not k for k in keys):
        raise ValueError("invalid topic taxonomy")
    return keys


def validate(claim: dict, topics, kind: str) -> dict:
    importance = claim.get("importance")
    if type(importance) is not int or not 1 <= importance <= 5 or claim.get("primary_topic") not in topics:
        raise ValueError("invalid importance or primary_topic")
    speaker = claim.get("speaker")
    if not isinstance(speaker, str) or not re.fullmatch(r"[\w]+(?:-[\w]+)*", speaker):
        raise ValueError("invalid speaker")
    fields = dict(importance=importance, primary_topic=claim["primary_topic"], speaker=speaker)
    if kind == "prediction":
        horizon = claim.get("horizon")
        if horizon is not None and not re.fullmatch(r"\d{4}(?:-(?:0[1-9]|1[0-2]))?", str(horizon)):
            raise ValueError("invalid prediction horizon")
        test = claim.get("resolves_if")
        if not isinstance(test, str) or not test.strip():
            raise ValueError("missing prediction resolution test")
        fields.update(horizon=str(horizon) if horizon is not None else None, resolves_if=test.strip(), status="open")
    return fields
