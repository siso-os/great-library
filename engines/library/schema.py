"""The part of JSON Schema this repository uses, in the standard library. An unknown keyword is an error, never ignored."""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCHEMAS = ROOT / "schemas"
NOTES = {"$schema", "$id", "title", "description"}
KNOWN = NOTES | {"type", "properties", "required", "additionalProperties", "items", "enum", "const", "pattern",
                 "minLength", "minItems", "maxItems", "minimum", "$ref"}
TYPES = {"object": dict, "array": list, "string": str, "null": type(None)}


def is_type(value, name):
    if name == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    return isinstance(value, TYPES[name])


def errors(value, schema, at="$"):
    unknown = set(schema) - KNOWN
    if unknown:
        raise ValueError(f"schema at {at} uses unsupported keywords {sorted(unknown)}")
    if "$ref" in schema:
        return errors(value, load(schema["$ref"]), at)
    if "const" in schema and (value != schema["const"] or type(value) is not type(schema["const"])):
        return [f"{at} must be {schema['const']!r}"]
    if "enum" in schema and value not in schema["enum"]:
        return [f"{at} must be one of {schema['enum']}"]
    if "type" in schema:
        names = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        if not any(is_type(value, n) for n in names):
            return [f"{at} must be {' or '.join(names)}"]
    found = []
    if isinstance(value, str):
        if len(value) < schema.get("minLength", 0):
            found.append(f"{at} is empty")
        if "pattern" in schema and not re.search(schema["pattern"], value):
            found.append(f"{at} does not match {schema['pattern']}")
    if isinstance(value, int) and "minimum" in schema and value < schema["minimum"]:
        found.append(f"{at} is below {schema['minimum']}")
    if isinstance(value, list):
        if not schema.get("minItems", 0) <= len(value) <= schema.get("maxItems", len(value)):
            found.append(f"{at} has {len(value)} items")
        for i, item in enumerate(value):
            found += errors(item, schema.get("items", {}), f"{at}[{i}]")
    if isinstance(value, dict):
        known = schema.get("properties", {})
        found += [f"{at} is missing {k}" for k in schema.get("required", []) if k not in value]
        for k, v in value.items():
            if k in known:
                found += errors(v, known[k], f"{at}.{k}")
            elif schema.get("additionalProperties") is False:
                found.append(f"{at} has unknown field {k}")
    return found


def load(name):
    return json.loads((SCHEMAS / name).read_text())
