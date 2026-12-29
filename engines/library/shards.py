"""Validate siso.shard/1 records and project active contracts into the search index."""
import datetime as dt
import json
from urllib.parse import urlsplit

import schema

CONTRACT = schema.load("shard.schema.json")
PRE_WIRING = {"found", "reasoned", "admitted"}


def unique(items):
    if len(dict(items)) != len(items):
        raise ValueError("duplicate JSON key")
    return dict(items)


def timestamp(value):
    return dt.datetime.fromisoformat(value.replace("Z", "+00:00"))


def validate(shard, now):
    errors = schema.errors(shard, CONTRACT)
    if errors:
        return errors
    stage = shard["stage"]
    if stage in {"admitted", "wired", "proven"} and not shard["target_consumers"]:
        errors.append("missing target_consumers")
    if stage in {"wired", "proven"} and not shard["wired_in"]:
        errors.append("missing wired_in")
    if stage in PRE_WIRING and shard["wired_in"]:
        errors.append("premature wired_in")
    if stage == "proven" and "proof_receipt" not in shard:
        errors.append("missing proof_receipt")
    if stage == "cut" and not (shard.get("cut_reason") and shard.get("graveyard_ref")):
        errors.append("missing cut_reason or graveyard_ref")
    if shard["kind"] == "url_pack" and not any(s["type"] == "url" for s in shard["sources"]):
        errors.append("url_pack needs a URL")
    for source in shard["sources"]:
        if source["type"] == "url":
            url = urlsplit(source["ref"])
            if url.scheme != "https" or not url.hostname or url.username is not None or any(c.isspace() for c in source["ref"]):
                errors.append("expected public HTTPS source")
    try:
        created, updated = timestamp(shard["created_at"]), timestamp(shard["updated_at"])
        entered = timestamp(shard.get("stage_entered_at", shard["created_at"]))
        if not created <= entered <= updated <= now:
            errors.append("invalid stage chronology")
        start = timestamp(shard["renewal"]["at"]) if "renewal" in shard else entered
        if not entered <= start <= updated:
            errors.append("renewal outside stage")
        if stage in PRE_WIRING and (now - start).total_seconds() > shard["ttl_days"] * 86400:
            errors.append("past ttl_days")
        if "proof_receipt" in shard and timestamp(shard["proof_receipt"]["verified_at"]) > updated:
            errors.append("proof after last update")
    except ValueError:
        errors.append("invalid timestamp")
    return errors


def check_transition(old, new):
    stages = CONTRACT["properties"]["stage"]["enum"]
    if old["id"] != new["id"] or old["created_at"] != new["created_at"]:
        raise ValueError("shard identity changed")
    previous, current = old["stage"], new["stage"]
    if previous == current:
        return
    if previous == "cut" or (current != "cut" and stages.index(current) != stages.index(previous) + 1):
        raise ValueError(f"illegal transition {previous} -> {current}")


def load(directory, now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    active, retired, seen = {}, {}, set()
    for path in sorted(directory.rglob("*.shard.json")):
        shard = json.loads(path.read_text(), object_pairs_hook=unique)
        errors = validate(shard, now)
        if errors:
            raise ValueError(f"{path.name}: {', '.join(errors)}")
        key = shard["id"]
        if key in seen:
            raise ValueError(f"duplicate shard id {key}")
        seen.add(key)
        if shard["stage"] == "cut":
            retired[key] = (shard["cut_reason"], shard["graveyard_ref"])
        else:
            active[path.relative_to(directory).as_posix()] = shard
    if not seen:
        raise ValueError("no shards")
    graveyard = {}
    graveyard_path = directory / "graveyard.jsonl"
    if graveyard_path.exists():
        for line in graveyard_path.read_text().splitlines():
            item = json.loads(line, object_pairs_hook=unique)
            if not isinstance(item, dict) or not isinstance(item.get("id"), str) or item["id"] in graveyard:
                raise ValueError("missing or duplicate graveyard id")
            fields = ("id", "cut_reason", "graveyard_ref", "title", "pillar", "sub_pillar", "kind")
            if set(item) - set(fields) or any(schema.errors(v, CONTRACT["properties"][k]) for k, v in item.items()):
                raise ValueError("invalid graveyard entry")
            graveyard[item["id"]] = (item.get("cut_reason"), item.get("graveyard_ref"))
    if graveyard != retired:
        raise ValueError("graveyard.jsonl must match cut ids, reasons and references")
    return active


def project(path, document, *, write=False):
    """Keep local tags, pilot metadata and citations. Derive contract fields from shards."""
    active = load(path.parent / "shards")
    for row in document["entries"]:
        name = row["id"].split("/")[-1] + ".shard.json"
        shard = active.pop(name, None)
        if not shard:
            raise ValueError(f"{name} missing, cut or indexed twice")
        fields = {key: shard[key] for key in ("title", "pillar", "stage", "success_criteria", "falsifier")}
        fields.update(shard="shards/" + name, summary=" ".join(shard["reasoning"]))
        if not write and any(row.get(key) != value for key, value in fields.items()):
            raise ValueError(f"{name} differs from the index, run admission_gate.py --write-index")
        row.update(fields)
    if active:
        raise ValueError(f"unindexed shards: {sorted(active)}")
    if write:
        path.write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n")
