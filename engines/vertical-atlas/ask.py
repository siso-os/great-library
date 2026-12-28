"""Query a compiled atlas without opening the source tables."""

import argparse
import json
from pathlib import Path


def query(catalog, recipe, entity_id=None):
    if recipe == "summary":
        return catalog["metrics"]
    if recipe == "top-copy":
        candidates = (t for t in catalog["tools"].values()
                      if not t["reference_only"] and t["copy_score"] > 0)
        return sorted(candidates, key=lambda t: (-t["copy_score"], t["id"]))
    if recipe == "gaps":
        return [case for case in catalog["usecases"].values() if case["gap"]]
    if recipe == "unknowns":
        return {"fields": catalog["unknowns"], "questions": list(catalog["open_questions"].values())}
    if recipe != "entity":
        raise ValueError("unknown query")
    entity = catalog["entities"].get(entity_id)
    if entity is None:
        raise ValueError(f"unknown entity {entity_id}")
    cases = [catalog["usecases"][key] for key in entity["usecase_ids"]]
    ids = sorted({tool for case in cases for tool in case["tool_ids"]})
    return {
        "entity": entity,
        "edges": [catalog["edges"][key] for key in entity["incoming"] + entity["outgoing"]],
        "usecases": cases,
        "tools": [catalog["tools"][key] for key in ids],
        "open_questions": [catalog["open_questions"][key] for key in entity["question_ids"]],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, default=Path("catalog.json"))
    commands = parser.add_subparsers(dest="recipe", required=True)
    for name in ("summary", "top-copy", "gaps", "unknowns"):
        commands.add_parser(name)
    commands.add_parser("entity").add_argument("entity_id")
    args = parser.parse_args()
    try:
        catalog = json.loads(args.catalog.read_text(encoding="utf-8"))
        result = query(catalog, args.recipe, getattr(args, "entity_id", None))
        print(json.dumps(result, sort_keys=True, indent=2, ensure_ascii=False))
    except (OSError, ValueError, KeyError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
