"""Compile a directory of five JSONL tables into a deterministic market atlas."""

import argparse
import json
from graphlib import CycleError, TopologicalSorter
from pathlib import Path

TABLES = ("entities", "edges", "tools", "usecases", "open_questions")
POLICY = Path(__file__).resolve().parents[2] / "schemas/licence-allowlist.json"
RATINGS = {"low": 1, "unknown": 2, "medium": 2, "high": 3}
NEED = {"yes": 0, "partial": 0.5, "unknown": 0.5, "no": 1}
STATES = {"up", "walled", "parked", "nxdomain", "error"}


def liveness(observations):
    """Replay oldest first. A third consecutive miss is not a new death."""
    if not isinstance(observations, list):
        raise ValueError("observations must be a list")
    misses = 0
    events = []
    for index, state in enumerate(observations):
        if not isinstance(state, str) or state not in STATES:
            raise ValueError(f"invalid observation at index {index}")
        misses = 0 if state in ("up", "walled") else misses + 1
        if misses == 2:
            events.append({"event": "died", "index": index})
    return {"last": observations[-1] if observations else None, "misses": misses,
            "alive": misses < 2 if observations else None, "events": events}


def rating(row, field, scale=RATINGS):
    value = row.get(field, "unknown")
    if not isinstance(value, str) or value not in scale:
        raise ValueError(f"{row['id']}: invalid {field}")
    return value


def score_tool(row, allowed):
    value = rating(row, "copy_value")
    effort = rating(row, "copy_effort")
    owned = rating(row, "already_have", NEED)
    licence = row.get("licence")
    reusable = isinstance(licence, str) and licence in allowed
    score = RATINGS[value] * (4 - RATINGS[effort]) * NEED[owned]
    return dict(row, copy_value=value, copy_effort=effort, already_have=owned,
                reference_only=not reusable, copy_score=score if reusable else 0)


def required(row, key):
    value = row.get(key)
    if not isinstance(value, str) or not value.strip() or value.strip() != value:
        raise ValueError(f"expected a non-blank {key}")
    return value


def read_table(path):
    rows = {}
    with path.open(encoding="utf-8") as source:
        for number, line in enumerate(source, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
                if not isinstance(row, dict):
                    raise ValueError("expected an object")
                key = required(row, "id")
                if key in rows:
                    raise ValueError(f"duplicate id {key}")
                rows[key] = row
            except ValueError as exc:
                raise ValueError(f"{path.name}:{number}: {exc}") from exc
    return dict(sorted(rows.items()))


def lookup(table, key, owner):
    if not isinstance(key, str) or key not in table:
        raise ValueError(f"{owner}: broken foreign key {key!r}")
    return table[key]


def compile_atlas(directory):
    entities, edges, tools, cases, questions = (
        read_table(directory / f"{name}.jsonl") for name in TABLES
    )
    if not entities:
        raise ValueError("expected at least one entity")
    policy = json.loads(POLICY.read_text(encoding="utf-8"))
    allowed = set(policy["allowed"]) - set(policy["reference_only_spdx"])
    unknowns = []

    def track(table, row, fields):
        for field in fields:
            if row.get(field) in (None, "", "unknown", "none"):
                unknowns.append({"table": table, "id": row["id"], "field": field})

    for key, row in entities.items():
        required(row, "name")
        impact, fit = rating(row, "impact"), rating(row, "fit")
        entity = dict(row, impact=impact, fit=fit, rank=RATINGS[impact] * RATINGS[fit],
                      liveness=liveness(row.get("observations", [])), incoming=[], outgoing=[],
                      usecase_ids=[], question_ids=[])
        entities[key] = entity
        track("entities", entity, ("impact", "fit"))

    graph = TopologicalSorter()
    for key, edge in edges.items():
        source = lookup(entities, edge.get("from"), key)
        target = lookup(entities, edge.get("to"), key)
        source["outgoing"].append(key)
        target["incoming"].append(key)
        graph.add(target["id"], source["id"])
    try:
        graph.prepare()
    except CycleError as exc:
        raise ValueError(f"cycle in edges: {exc.args[1]}") from exc

    for key, row in tools.items():
        required(row, "name")
        tools[key] = score_tool(row, allowed)
        track("tools", tools[key], ("copy_value", "copy_effort", "already_have", "licence"))

    unused = set(tools)
    for key, case in cases.items():
        required(case, "name")
        entity = lookup(entities, case.get("entity_id"), key)
        entity["usecase_ids"].append(key)
        ids = case.get("tool_ids")
        if not isinstance(ids, list):
            raise ValueError(f"{key}: expected tool_ids list")
        for tool_id in ids:
            lookup(tools, tool_id, key)
            unused.discard(tool_id)
        if len(set(ids)) != len(ids):
            raise ValueError(f"{key}: duplicate tool_ids")
        case["tool_ids"] = sorted(ids)
        case["gap"] = not any(not tools[t]["reference_only"] for t in ids)

    for key, question in questions.items():
        required(question, "question")
        lookup(entities, question.get("entity_id"), key)["question_ids"].append(key)
    if unused:
        raise ValueError(f"orphan tools: {sorted(unused)}")
    for key, entity in entities.items():
        if not any(entity[f] for f in ("incoming", "outgoing", "usecase_ids", "question_ids")):
            raise ValueError(f"orphan entity: {key}")

    catalog = dict(entities=entities, edges=edges, tools=tools, usecases=cases,
                   open_questions=questions, unknowns=unknowns)
    catalog["metrics"] = {
        **{name: len(catalog[name]) for name in TABLES},
        "unknown_fields": len(unknowns),
        "gaps": sum(case["gap"] for case in cases.values()),
        "reference_only": sum(tool["reference_only"] for tool in tools.values()),
        "died": sum(len(e["liveness"]["events"]) for e in entities.values()),
    }
    return catalog


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--out", type=Path, default=Path("."))
    args = parser.parse_args()
    try:
        catalog = compile_atlas(args.directory)
        args.out.mkdir(parents=True, exist_ok=True)
        for name, data in (("catalog", catalog), ("metrics", catalog["metrics"])):
            text = json.dumps(data, sort_keys=True, ensure_ascii=False, indent=2, allow_nan=False)
            (args.out / f"{name}.json").write_text(text + "\n", encoding="utf-8")
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
