#!/usr/bin/env python3
"""MIT-Only UI Hub Promotion & shadcn Registry v2 Compiler.

Reads UI Hub catalogs (such as catalogs/ui-hub/looks.json or component catalogs),
enforces four fail-closed legal, transitive SPDX, provenance, and safety/privacy
gates, and compiles promoted items into deterministic shadcn Registry v2 outputs:

  - registry.json          (valid shadcn Registry v2 schema)
  - all.json               (full promoted + refused index with reason codes)
  - PROMOTION-RECEIPT.json (deterministic SHA-256 receipt)

Usage:
    python3 engines/ui-hub/promote.py --mit-only --out <dir> \\
        [--source <catalog-or-json>] [--ids id1,id2] [--json]

Standard library only (Python 3.12+). Zero external runtime dependencies.
"""

from __future__ import annotations

import argparse
import collections
import dataclasses
import hashlib
import ipaddress
import json
import re
import subprocess
import sys
from pathlib import Path, PurePosixPath
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SOURCE = ROOT / "catalogs" / "ui-hub"
DEFAULT_ALLOWLIST = ROOT / "schemas" / "licence-allowlist.json"

REGISTRY_SCHEMA = "https://ui.shadcn.com/schema/registry.json"
REGISTRY_NAME = "siso-great-library"
REGISTRY_HOMEPAGE = "https://github.com/siso-os/great-library"
INDEX_SCHEMA = "siso.uihub-promotion-index/1"
RECEIPT_SCHEMA = "siso.uihub-promotion-receipt/1"

# Canonical structured refusal reason codes
REASON_NON_PERMISSIVE_LICENSE = "NON_PERMISSIVE_LICENSE"
REASON_TRANSITIVE_LICENSE = "TRANSITIVE_LICENSE_VIOLATION"
REASON_UNPINNED_PROVENANCE = "UNPINNED_PROVENANCE"
REASON_PRIVACY_OR_SECURITY = "PRIVACY_OR_SECURITY_VIOLATION"

# Defensive deny prefixes that may never appear in the allowlist itself
FORBIDDEN_ALLOWLIST_PREFIXES = (
    "MPL-",
    "GPL-",
    "LGPL-",
    "AGPL-",
    "FSL-",
    "BSL-",
    "BUSL-",
    "SSPL-",
    "RSAL",
    "CC-BY",
    "PROPRIETARY",
    "UNKNOWN",
    "UNLICENSED",
)

VALID_REGISTRY_TYPES = frozenset(
    {
        "registry:block",
        "registry:component",
        "registry:file",
        "registry:hook",
        "registry:lib",
        "registry:page",
        "registry:style",
        "registry:theme",
        "registry:ui",
    }
)

HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
SLUG_BAD_RE = re.compile(r"[^a-z0-9]+")
COMMIT_SHA_RE = re.compile(r"^[0-9a-fA-F]{40}(?:[0-9a-fA-F]{24})?$")
SEMVER_PIN_RE = re.compile(
    r"^v?(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)"
    r"(?:-[0-9A-Za-z][0-9A-Za-z.-]*)?(?:\+[0-9A-Za-z.-]+)?$"
)
SHA256_HEX_RE = re.compile(r"^[0-9a-fA-F]{64}$")
HTTPS_SOURCE_RE = re.compile(
    r"^https://[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?(?::\d+)?(?:/[^\s]*)?$"
)
REPO_SLUG_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")

FLOATING_PIN_TOKENS = frozenset(
    {
        "auto",
        "canary",
        "current",
        "dev",
        "develop",
        "edge",
        "floating",
        "head",
        "latest",
        "main",
        "master",
        "next",
        "nightly",
        "stable",
        "trunk",
        "unpinned",
    }
)

# Gate 4 patterns (split where needed so source contains zero literal secrets or home paths)
HOME_PATH_RE = re.compile(
    r"(?:/" + r"Users/|/" + r"home/|/" + r"Volumes/|[A-Z]:\\" + r"Users\\)"
)
IPV4_RE = re.compile(r"(?<![\d.])\d{1,3}(?:\.\d{1,3}){3}(?![\d.])")
TAILNET_NETWORK = ipaddress.ip_network((0x64400000, 10))
TAILNET_HOST_RE = re.compile(
    r"(?i)(?:^|[^a-z0-9_-])(?:[a-z0-9-]+\.)*ts" + r"\.net(?=$|[^a-z0-9_-])"
)
WIN_DRIVE_RE = re.compile(r"^[A-Za-z]:")

SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("private_key", re.compile(r"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE " + r"KEY-----")),
    ("github_token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})\b")),
    ("aws_key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("api_key", re.compile(r"\b(?:sk|rk|pk)[-_](?:live|test|ant|proj|or)[-_][A-Za-z0-9_-]{12,}\b")),
    ("google_key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("slack_token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b")),
    ("jwt_token", re.compile(r"\beyJ[A-Za-z0-9_-]{15,}\.eyJ[A-Za-z0-9_-]{15,}\.[A-Za-z0-9_-]{10,}\b")),
    ("url_credentials", re.compile(r"[a-z][a-z0-9+.-]*://[^\s/:@'\"<>{}$]+:[^\s/@'\"<>{}$]+@")),
)

SECURITY_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "remote_shell_pipe",
        re.compile(r"(?i)\b(?:curl|wget)\b[^\n|;]{0,200}\|\s*(?:sudo\s+)?(?:ba|z|da|k)?sh\b"),
    ),
    ("dynamic_eval", re.compile(r"\beval\s*\(|\[\s*['\"]eval['\"]\s*\]\s*\(")),
    ("dynamic_function_ctor", re.compile(r"\bnew\s+Function\s*\(")),
    ("remote_script_injection", re.compile(r"(?i)<script\b[^>]*\bsrc\s*=\s*(?:\\?['\"`])?(?:https?:)?//")),
    ("javascript_uri", re.compile(r"(?i)\bjavascript\s*:")),
)

SYSTEM_FONT_STACKS: dict[str, str] = {
    "sans": "ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, sans-serif",
    "serif": "ui-serif, Georgia, Cambria, serif",
    "mono": "ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace",
    "round": "ui-rounded, ui-sans-serif, system-ui, sans-serif",
}

LICENCE_KEYS = ("licence", "license", "spdx", "spdx_license", "spdxLicense")
SOURCE_KEYS = ("source_url", "source_repo", "source", "from", "repository")
PIN_KEYS = ("commit_sha", "commit", "pin", "version")
TRANSITIVE_BUCKETS = (
    "dependencies",
    "devDependencies",
    "dev_dependencies",
    "fonts",
    "icons",
    "assets",
    "sub_packages",
    "transitive_dependencies",
)
PEER_LICENSE_KEYS = ("peer_licenses", "peer_licences", "peerLicenses")


class PromotionError(RuntimeError):
    """Fatal configuration, input, or allowlist failure (fail-closed)."""


@dataclasses.dataclass(frozen=True)
class Allowlist:
    schema: str
    allowed: frozenset[str]
    reference_only: frozenset[str]
    sha256: str


@dataclasses.dataclass(frozen=True)
class Reason:
    code: str
    gate: str
    detail: str

    def to_dict(self) -> dict[str, str]:
        return {"code": self.code, "gate": self.gate, "detail": self.detail}


@dataclasses.dataclass(frozen=True)
class Candidate:
    raw_id: str
    name: str
    item_type: str
    title: str
    description: str
    raw_item: dict[str, Any]
    inherited_licence: Any
    inherited_source: Any
    inherited_pin: Any
    files: list[dict[str, str]]
    css_vars: dict[str, dict[str, str]] | None
    pre_reasons: tuple[Reason, ...] = ()


def canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return sha256_bytes(text.encode("utf-8"))


def slugify(value: str) -> str:
    slug = SLUG_BAD_RE.sub("-", value.strip().lower()).strip("-")
    return slug


def git_head_sha(repo_root: Path = ROOT) -> str | None:
    proc = subprocess.run(
        ["git", "-C", str(repo_root), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=False,
    )
    sha = proc.stdout.strip()
    if proc.returncode == 0 and COMMIT_SHA_RE.fullmatch(sha):
        return sha
    return None


def load_allowlist(path: Path = DEFAULT_ALLOWLIST) -> Allowlist:
    if not path.is_file():
        raise PromotionError(f"licence allowlist not found: {path.name}")
    raw = path.read_bytes()
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PromotionError(f"invalid licence allowlist JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise PromotionError("licence allowlist must be a JSON object")
    allowed_raw = data.get("allowed")
    ref_raw = data.get("reference_only_spdx", [])
    if (
        not isinstance(allowed_raw, list)
        or not allowed_raw
        or not all(isinstance(x, str) and x.strip() for x in allowed_raw)
    ):
        raise PromotionError("licence allowlist 'allowed' must be a non-empty list of SPDX strings")
    if not isinstance(ref_raw, list) or not all(isinstance(x, str) and x.strip() for x in ref_raw):
        raise PromotionError("licence allowlist 'reference_only_spdx' must be a list of SPDX strings")

    allowed = frozenset(x.strip() for x in allowed_raw)
    ref_only = frozenset(x.strip() for x in ref_raw)

    overlap = sorted(allowed & ref_only)
    if overlap:
        raise PromotionError(
            f"allowlist fence violation: reference-only SPDX present in allowed: {overlap}"
        )
    for spdx in sorted(allowed):
        upper = spdx.upper()
        if any(upper.startswith(prefix) for prefix in FORBIDDEN_ALLOWLIST_PREFIXES):
            raise PromotionError(
                f"allowlist fence violation: non-permissive SPDX '{spdx}' present in allowed"
            )

    schema_name = str(data.get("schema", "great-library.licence-allowlist/1"))
    return Allowlist(
        schema=schema_name,
        allowed=allowed,
        reference_only=ref_only,
        sha256=sha256_bytes(raw),
    )


def _strip_package_version(spec: str) -> str:
    """Return base package name from 'pkg@1.2.3' or '@scope/pkg@1.2.3'."""
    s = spec.strip()
    if not s:
        return s
    if s.startswith("@"):
        idx = s.find("@", 1)
        return s[:idx] if idx > 0 else s
    idx = s.find("@")
    return s[:idx] if idx > 0 else s


def _extract_single_field(
    raw_item: dict[str, Any],
    keys: tuple[str, ...],
    inherited: Any = None,
) -> tuple[Any, bool, str | None]:
    """Return (value, explicitly_present, conflict_detail)."""
    present: list[tuple[str, Any]] = [(k, raw_item[k]) for k in keys if k in raw_item]
    if not present:
        return inherited, False, None
    non_empty = [
        (k, v.strip() if isinstance(v, str) else v)
        for k, v in present
        if v is not None and (not isinstance(v, str) or v.strip() != "")
    ]
    if not non_empty:
        return present[0][1], True, None
    distinct = {json.dumps(v, sort_keys=True) for _, v in non_empty}
    if len(distinct) > 1:
        names = ", ".join(k for k, _ in non_empty)
        return non_empty[0][1], True, f"conflicting declarations across keys ({names})"
    return non_empty[0][1], True, None


def _compile_look_css(look: dict[str, Any], slug: str, licence: str, source: str, pin: str) -> tuple[str, dict[str, dict[str, str]], list[Reason]]:
    reasons: list[Reason] = []
    required_colors = ("c", "t", "m", "p", "o", "s", "u", "b")
    colors: dict[str, str] = {}
    for key in required_colors:
        val = look.get(key)
        if not isinstance(val, str) or not HEX_COLOR_RE.fullmatch(val):
            reasons.append(
                Reason(
                    REASON_PRIVACY_OR_SECURITY,
                    "look_validation",
                    f"invalid or missing hex color token '{key}'",
                )
            )
            colors[key] = "#000000"
        else:
            colors[key] = val.lower()

    extra_raw = look.get("x", [])
    if extra_raw is not None:
        if not isinstance(extra_raw, list) or not all(
            isinstance(x, str) and HEX_COLOR_RE.fullmatch(x) for x in extra_raw
        ):
            reasons.append(
                Reason(
                    REASON_PRIVACY_OR_SECURITY,
                    "look_validation",
                    "invalid extra palette color array 'x'",
                )
            )

    def _safe_num(val: Any, default: float) -> float:
        if isinstance(val, bool) or not isinstance(val, (int, float)):
            return default
        return float(val)

    radius_card = max(0, min(64, int(round(_safe_num(look.get("r"), 8)))))
    radius_control = max(0, min(999, int(round(_safe_num(look.get("k"), 8)))))
    weight = max(100, min(900, int(round(_safe_num(look.get("w"), 600)))))
    tracking = round(_safe_num(look.get("l"), 0.0), 4)
    polarity = "dark" if look.get("d") == 1 else "light"

    head_key = look.get("f", "sans")
    body_key = look.get("g", "sans")
    if head_key not in SYSTEM_FONT_STACKS:
        reasons.append(
            Reason(
                REASON_TRANSITIVE_LICENSE,
                "transitive_closure",
                f"unrecognized look heading font family '{head_key}' (must be a system stack or licensed font)",
            )
        )
        head_stack = SYSTEM_FONT_STACKS["sans"]
    else:
        head_stack = SYSTEM_FONT_STACKS[head_key]

    if body_key not in SYSTEM_FONT_STACKS:
        reasons.append(
            Reason(
                REASON_TRANSITIVE_LICENSE,
                "transitive_closure",
                f"unrecognized look body font family '{body_key}' (must be a system stack or licensed font)",
            )
        )
        body_stack = SYSTEM_FONT_STACKS["sans"]
    else:
        body_stack = SYSTEM_FONT_STACKS[body_key]

    css_vars = {
        polarity: {
            "background": colors["c"],
            "foreground": colors["t"],
            "card": colors["s"],
            "card-foreground": colors["t"],
            "popover": colors["u"],
            "popover-foreground": colors["t"],
            "primary": colors["p"],
            "primary-foreground": colors["o"],
            "secondary": colors["u"],
            "secondary-foreground": colors["t"],
            "muted": colors["u"],
            "muted-foreground": colors["m"],
            "accent": colors["u"],
            "accent-foreground": colors["t"],
            "border": colors["b"],
            "input": colors["b"],
            "ring": colors["p"],
            "radius": f"{radius_card}px",
        }
    }

    css_lines = [
        f"/* {slug} ({polarity}) — SPDX: {licence or 'UNSPECIFIED'} — source: {source or 'UNSPECIFIED'} @ {pin or 'UNSPECIFIED'} */",
        ":root {",
        f"  color-scheme: {polarity};",
        f"  --background: {colors['c']};",
        f"  --foreground: {colors['t']};",
        f"  --card: {colors['s']};",
        f"  --card-foreground: {colors['t']};",
        f"  --popover: {colors['u']};",
        f"  --popover-foreground: {colors['t']};",
        f"  --primary: {colors['p']};",
        f"  --primary-foreground: {colors['o']};",
        f"  --secondary: {colors['u']};",
        f"  --secondary-foreground: {colors['t']};",
        f"  --muted: {colors['u']};",
        f"  --muted-foreground: {colors['m']};",
        f"  --accent: {colors['u']};",
        f"  --accent-foreground: {colors['t']};",
        f"  --border: {colors['b']};",
        f"  --input: {colors['b']};",
        f"  --ring: {colors['p']};",
        f"  --radius: {radius_card}px;",
        f"  --ui-radius-control: {radius_control}px;",
        f"  --ui-font-display: {head_stack};",
        f"  --ui-font-body: {body_stack};",
        f"  --ui-font-mono: {SYSTEM_FONT_STACKS['mono']};",
        f"  --ui-display-weight: {weight};",
        f"  --ui-tracking: {tracking}em;",
        "}",
        "",
    ]
    return "\n".join(css_lines), css_vars, reasons


def _candidate_from_look(
    look: dict[str, Any],
    idx: int,
    top_licence: Any,
    top_source: Any,
    top_pin: Any,
    top_extra: dict[str, Any],
) -> Candidate:
    raw_id = str(look.get("i") or look.get("id") or f"look-{idx}")
    slug = slugify(raw_id) or f"look-{idx}"
    display_name = look.get("n") or look.get("title") or raw_id
    title = f"In the style of {display_name}" if isinstance(display_name, str) else slug
    description = str(look.get("one") or look.get("description") or "")

    merged_raw = dict(look)
    for bucket in (*TRANSITIVE_BUCKETS, *PEER_LICENSE_KEYS):
        if bucket not in merged_raw and bucket in top_extra:
            merged_raw[bucket] = top_extra[bucket]

    eff_licence, _, _ = _extract_single_field(merged_raw, LICENCE_KEYS, top_licence)
    eff_source, _, _ = _extract_single_field(merged_raw, SOURCE_KEYS, top_source)
    eff_pin, _, _ = _extract_single_field(merged_raw, PIN_KEYS, top_pin)

    css_text, css_vars, pre_reasons = _compile_look_css(
        look,
        slug,
        str(eff_licence) if isinstance(eff_licence, str) else "",
        str(eff_source) if isinstance(eff_source, str) else "",
        str(eff_pin) if isinstance(eff_pin, str) else "",
    )
    files = [
        {
            "path": f"themes/{slug}.css",
            "type": "registry:file",
            "target": f"styles/themes/{slug}.css",
            "content": css_text,
        }
    ]
    return Candidate(
        raw_id=raw_id,
        name=slug,
        item_type="registry:theme",
        title=title,
        description=description,
        raw_item=merged_raw,
        inherited_licence=top_licence,
        inherited_source=top_source,
        inherited_pin=top_pin,
        files=files,
        css_vars=css_vars,
        pre_reasons=tuple(pre_reasons),
    )


def _normalize_files(raw_item: dict[str, Any], slug: str, item_type: str) -> tuple[list[dict[str, str]], list[Reason]]:
    reasons: list[Reason] = []
    files_out: list[dict[str, str]] = []
    raw_files = raw_item.get("files")
    if raw_files is not None:
        if not isinstance(raw_files, list):
            reasons.append(
                Reason(
                    REASON_PRIVACY_OR_SECURITY,
                    "safety_privacy",
                    "files field must be a list of file objects",
                )
            )
            return [], reasons
        for idx, entry in enumerate(raw_files):
            if not isinstance(entry, dict):
                reasons.append(
                    Reason(
                        REASON_PRIVACY_OR_SECURITY,
                        "safety_privacy",
                        f"files[{idx}] must be an object",
                    )
                )
                continue
            path = entry.get("path")
            if not isinstance(path, str) or not path.strip():
                reasons.append(
                    Reason(
                        REASON_PRIVACY_OR_SECURITY,
                        "safety_privacy",
                        f"files[{idx}] is missing a valid path",
                    )
                )
                continue
            ftype = entry.get("type") or item_type
            if not isinstance(ftype, str) or ftype not in VALID_REGISTRY_TYPES:
                ftype = "registry:file"
            content = entry.get("content", "")
            if not isinstance(content, str):
                content = json.dumps(content, sort_keys=True)
            obj: dict[str, str] = {
                "path": path,
                "type": ftype,
                "content": content,
            }
            target = entry.get("target")
            if isinstance(target, str) and target.strip():
                obj["target"] = target
            files_out.append(obj)
    else:
        for field in ("code", "template", "content", "css"):
            val = raw_item.get(field)
            if isinstance(val, str):
                ext = "css" if field == "css" else "tsx"
                default_path = raw_item.get("file_path")
                path = default_path if isinstance(default_path, str) and default_path.strip() else f"components/{slug}.{ext}"
                files_out.append(
                    {
                        "path": path,
                        "type": item_type,
                        "content": val,
                    }
                )
                break

    files_out.sort(key=lambda f: (f["path"], f["type"]))
    return files_out, reasons


def _candidate_from_generic(
    item: dict[str, Any],
    idx: int,
    top_licence: Any,
    top_source: Any,
    top_pin: Any,
) -> Candidate:
    raw_id_val = item.get("id") or item.get("name") or item.get("i") or f"item-{idx}"
    raw_id = str(raw_id_val)
    name_val = item.get("name") or raw_id
    slug = slugify(str(name_val)) or f"item-{idx}"
    raw_type = item.get("type", "registry:component")
    item_type = raw_type if isinstance(raw_type, str) and raw_type in VALID_REGISTRY_TYPES else "registry:component"
    title = str(item.get("title") or item.get("n") or name_val)
    description = str(item.get("description") or item.get("summary") or item.get("one") or "")
    files, pre_reasons = _normalize_files(item, slug, item_type)
    css_vars = item.get("cssVars") if isinstance(item.get("cssVars"), dict) else None
    return Candidate(
        raw_id=raw_id,
        name=slug,
        item_type=item_type,
        title=title,
        description=description,
        raw_item=item,
        inherited_licence=top_licence,
        inherited_source=top_source,
        inherited_pin=top_pin,
        files=files,
        css_vars=css_vars,
        pre_reasons=tuple(pre_reasons),
    )


def _load_json_payload(path: Path) -> tuple[list[Candidate], bytes]:
    raw = path.read_bytes()
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PromotionError(f"invalid JSON in {path.name}: {exc}") from exc

    candidates: list[Candidate] = []
    if isinstance(data, dict) and isinstance(data.get("looks"), list):
        top_licence, _, _ = _extract_single_field(data, LICENCE_KEYS)
        top_source, _, _ = _extract_single_field(data, SOURCE_KEYS)
        top_pin, _, _ = _extract_single_field(data, PIN_KEYS)
        top_extra = {k: data[k] for k in (*TRANSITIVE_BUCKETS, *PEER_LICENSE_KEYS) if k in data}
        for idx, look in enumerate(data["looks"]):
            if not isinstance(look, dict):
                raise PromotionError(f"{path.name}: looks[{idx}] must be an object")
            candidates.append(
                _candidate_from_look(look, idx, top_licence, top_source, top_pin, top_extra)
            )
        return candidates, raw

    if isinstance(data, dict) and (isinstance(data.get("items"), list) or isinstance(data.get("components"), list)):
        rows = data["items"] if isinstance(data.get("items"), list) else data["components"]
        top_licence, _, _ = _extract_single_field(data, LICENCE_KEYS)
        top_source, _, _ = _extract_single_field(data, SOURCE_KEYS)
        top_pin, _, _ = _extract_single_field(data, PIN_KEYS)
        for idx, row in enumerate(rows):
            if not isinstance(row, dict):
                raise PromotionError(f"{path.name}: item[{idx}] must be an object")
            candidates.append(_candidate_from_generic(row, idx, top_licence, top_source, top_pin))
        return candidates, raw

    if isinstance(data, list):
        for idx, row in enumerate(data):
            if not isinstance(row, dict):
                raise PromotionError(f"{path.name}: element[{idx}] must be an object")
            candidates.append(_candidate_from_generic(row, idx, None, None, None))
        return candidates, raw

    if isinstance(data, dict) and any(k in data for k in ("id", "name", "i")):
        candidates.append(_candidate_from_generic(data, 0, None, None, None))
        return candidates, raw

    raise PromotionError(
        f"unsupported catalog JSON structure in {path.name}: expected looks[], items[], components[], or item array"
    )


def load_source(source_path: Path) -> tuple[list[Candidate], list[tuple[str, bytes]]]:
    """Load candidates from a directory or JSON file and return (candidates, [(rel_label, raw_bytes)])."""
    if not source_path.exists():
        raise PromotionError(f"source path does not exist: {source_path.name}")

    files_to_read: list[tuple[str, Path]] = []
    if source_path.is_file():
        files_to_read.append((source_path.name, source_path))
    elif source_path.is_dir():
        for name in ("looks.json", "items.json", "components.json", "catalog.json"):
            candidate_file = source_path / name
            if candidate_file.is_file():
                files_to_read.append((name, candidate_file))
        for sub in ("components", "items"):
            subdir = source_path / sub
            if subdir.is_dir():
                for child in sorted(subdir.glob("*.json")):
                    files_to_read.append((f"{sub}/{child.name}", child))
        if not files_to_read:
            raise PromotionError(f"no UI Hub catalog JSON files found in directory: {source_path.name}")
    else:
        raise PromotionError(f"source path is neither a file nor directory: {source_path.name}")

    all_candidates: list[Candidate] = []
    fingerprints: list[tuple[str, bytes]] = []
    for rel_label, fpath in files_to_read:
        loaded, raw_bytes = _load_json_payload(fpath)
        all_candidates.extend(loaded)
        fingerprints.append((rel_label, raw_bytes))
    return all_candidates, fingerprints


def _check_spdx_value(spdx: Any, allowlist: Allowlist, subject: str, reason_code: str, gate: str) -> Reason | None:
    if not isinstance(spdx, str) or not spdx.strip():
        return Reason(reason_code, gate, f"{subject}: missing SPDX licence identifier")
    clean = spdx.strip()
    if clean in allowlist.reference_only:
        return Reason(
            reason_code,
            gate,
            f"{subject}: '{clean}' is reference-only (reference_only_spdx) and hard-rejected for client promotion",
        )
    if clean not in allowlist.allowed:
        return Reason(
            reason_code,
            gate,
            f"{subject}: '{clean}' is outside the strict permissive SPDX allowlist",
        )
    return None


def check_spdx_gate(candidate: Candidate, allowlist: Allowlist) -> tuple[str | None, list[Reason]]:
    """Gate 1: Strict permissive SPDX check on the component itself."""
    val, _, conflict = _extract_single_field(
        candidate.raw_item, LICENCE_KEYS, candidate.inherited_licence
    )
    reasons: list[Reason] = []
    if conflict:
        reasons.append(Reason(REASON_NON_PERMISSIVE_LICENSE, "spdx_allowlist", conflict))
    err = _check_spdx_value(
        val,
        allowlist,
        subject=f"item '{candidate.raw_id}'",
        reason_code=REASON_NON_PERMISSIVE_LICENSE,
        gate="spdx_allowlist",
    )
    if err is not None:
        reasons.append(err)
        return (val.strip() if isinstance(val, str) and val.strip() else None), reasons
    return str(val).strip(), reasons


def _parse_peer_licenses(
    raw_obj: dict[str, Any],
    allowlist: Allowlist,
    reasons: list[Reason],
    closure_records: list[dict[str, Any]],
) -> dict[str, tuple[str | None, bool]]:
    """Parse and validate peer_licenses; returns {name: (spdx, is_allowed)}."""
    peer_map: dict[str, tuple[str | None, bool]] = {}
    for key in PEER_LICENSE_KEYS:
        if key not in raw_obj or raw_obj[key] is None:
            continue
        val = raw_obj[key]
        if isinstance(val, dict):
            for pkg, entry in sorted(val.items()):
                if isinstance(entry, str):
                    spdx = entry.strip() or None
                elif isinstance(entry, dict):
                    extracted, _, conflict = _extract_single_field(entry, LICENCE_KEYS)
                    if conflict:
                        reasons.append(
                            Reason(
                                REASON_TRANSITIVE_LICENSE,
                                "transitive_closure",
                                f"peer_licenses['{pkg}']: {conflict}",
                            )
                        )
                    spdx = extracted.strip() if isinstance(extracted, str) and extracted.strip() else None
                else:
                    spdx = None
                err = _check_spdx_value(
                    spdx,
                    allowlist,
                    subject=f"peer_licenses['{pkg}']",
                    reason_code=REASON_TRANSITIVE_LICENSE,
                    gate="transitive_closure",
                )
                ok = err is None
                if err is not None:
                    reasons.append(err)
                peer_map[pkg] = (spdx, ok)
                base = _strip_package_version(pkg)
                if base and base not in peer_map:
                    peer_map[base] = (spdx, ok)
                closure_records.append({"name": pkg, "licence": spdx, "allowed": ok})
        elif isinstance(val, list):
            for idx, entry in enumerate(val):
                if isinstance(entry, str):
                    spdx = entry.strip() or None
                    err = _check_spdx_value(
                        spdx,
                        allowlist,
                        subject=f"peer_licenses[{idx}]",
                        reason_code=REASON_TRANSITIVE_LICENSE,
                        gate="transitive_closure",
                    )
                    ok = err is None
                    if err is not None:
                        reasons.append(err)
                    closure_records.append({"name": f"peer[{idx}]", "licence": spdx, "allowed": ok})
                elif isinstance(entry, dict):
                    pkg = str(entry.get("name") or entry.get("id") or entry.get("package") or f"peer[{idx}]")
                    extracted, _, conflict = _extract_single_field(entry, LICENCE_KEYS)
                    if conflict:
                        reasons.append(
                            Reason(
                                REASON_TRANSITIVE_LICENSE,
                                "transitive_closure",
                                f"peer_licenses['{pkg}']: {conflict}",
                            )
                        )
                    spdx = extracted.strip() if isinstance(extracted, str) and extracted.strip() else None
                    err = _check_spdx_value(
                        spdx,
                        allowlist,
                        subject=f"peer_licenses['{pkg}']",
                        reason_code=REASON_TRANSITIVE_LICENSE,
                        gate="transitive_closure",
                    )
                    ok = err is None
                    if err is not None:
                        reasons.append(err)
                    peer_map[pkg] = (spdx, ok)
                    base = _strip_package_version(pkg)
                    if base and base not in peer_map:
                        peer_map[base] = (spdx, ok)
                    closure_records.append({"name": pkg, "licence": spdx, "allowed": ok})
                else:
                    reasons.append(
                        Reason(
                            REASON_TRANSITIVE_LICENSE,
                            "transitive_closure",
                            f"peer_licenses[{idx}] has invalid type",
                        )
                    )
        else:
            reasons.append(
                Reason(
                    REASON_TRANSITIVE_LICENSE,
                    "transitive_closure",
                    f"{key} must be an object or list",
                )
            )
    return peer_map


def _validate_transitive_object(
    obj: dict[str, Any],
    allowlist: Allowlist,
    peer_map: dict[str, tuple[str | None, bool]],
    reasons: list[Reason],
    closure: dict[str, list[dict[str, Any]]],
    direct_deps: list[str],
    depth: int = 0,
) -> None:
    if depth > 16:
        reasons.append(
            Reason(
                REASON_TRANSITIVE_LICENSE,
                "transitive_closure",
                "transitive dependency graph exceeded maximum recursion depth (16)",
            )
        )
        return

    local_peers = dict(peer_map)
    nested_peer_records: list[dict[str, Any]] = []
    if depth > 0:
        local_peers.update(_parse_peer_licenses(obj, allowlist, reasons, nested_peer_records))
        closure["peer_licenses"].extend(nested_peer_records)

    for bucket in TRANSITIVE_BUCKETS:
        if bucket not in obj or obj[bucket] is None:
            continue
        raw_val = obj[bucket]
        closure_key = bucket if bucket in closure else "dependencies"
        is_direct_dep = depth == 0 and bucket == "dependencies"

        if isinstance(raw_val, list):
            for idx, entry in enumerate(raw_val):
                if isinstance(entry, str):
                    spec = entry.strip()
                    if not spec:
                        reasons.append(
                            Reason(
                                REASON_TRANSITIVE_LICENSE,
                                "transitive_closure",
                                f"{bucket}[{idx}]: empty dependency entry",
                            )
                        )
                        continue
                    if is_direct_dep:
                        direct_deps.append(spec)
                    base = _strip_package_version(spec)
                    match = local_peers.get(spec) or local_peers.get(base)
                    if match is None:
                        reasons.append(
                            Reason(
                                REASON_TRANSITIVE_LICENSE,
                                "transitive_closure",
                                f"{bucket} '{spec}': missing declared permissive SPDX license",
                            )
                        )
                        closure[closure_key].append({"name": spec, "licence": None, "allowed": False})
                    else:
                        spdx, ok = match
                        if not ok:
                            reasons.append(
                                Reason(
                                    REASON_TRANSITIVE_LICENSE,
                                    "transitive_closure",
                                    f"{bucket} '{spec}': non-permissive license '{spdx}'",
                                )
                            )
                        closure[closure_key].append({"name": spec, "licence": spdx, "allowed": ok})
                elif isinstance(entry, dict):
                    dep_name = str(
                        entry.get("name")
                        or entry.get("package")
                        or entry.get("id")
                        or entry.get("path")
                        or f"{bucket}[{idx}]"
                    )
                    version = entry.get("version")
                    if is_direct_dep:
                        if isinstance(version, str) and version.strip() and "@" not in dep_name[1:]:
                            direct_deps.append(f"{dep_name}@{version.strip()}")
                        else:
                            direct_deps.append(dep_name)

                    extracted, explicit, conflict = _extract_single_field(entry, LICENCE_KEYS)
                    if conflict:
                        reasons.append(
                            Reason(
                                REASON_TRANSITIVE_LICENSE,
                                "transitive_closure",
                                f"{bucket} '{dep_name}': {conflict}",
                            )
                        )
                    spdx: Any = extracted
                    if not explicit:
                        base = _strip_package_version(dep_name)
                        match = local_peers.get(dep_name) or local_peers.get(base)
                        if match is not None:
                            spdx = match[0]

                    err = _check_spdx_value(
                        spdx,
                        allowlist,
                        subject=f"{bucket} '{dep_name}'",
                        reason_code=REASON_TRANSITIVE_LICENSE,
                        gate="transitive_closure",
                    )
                    ok = err is None
                    if err is not None:
                        reasons.append(err)
                    closure[closure_key].append(
                        {
                            "name": dep_name,
                            "licence": spdx.strip() if isinstance(spdx, str) and spdx.strip() else None,
                            "allowed": ok,
                        }
                    )
                    _validate_transitive_object(
                        entry,
                        allowlist,
                        local_peers,
                        reasons,
                        closure,
                        direct_deps,
                        depth=depth + 1,
                    )
                else:
                    reasons.append(
                        Reason(
                            REASON_TRANSITIVE_LICENSE,
                            "transitive_closure",
                            f"{bucket}[{idx}]: expected string or object",
                        )
                    )
        elif isinstance(raw_val, dict):
            for dep_name, entry in sorted(raw_val.items()):
                if is_direct_dep:
                    if isinstance(entry, dict) and isinstance(entry.get("version"), str) and entry["version"].strip() and "@" not in dep_name[1:]:
                        direct_deps.append(f"{dep_name}@{entry['version'].strip()}")
                    else:
                        direct_deps.append(dep_name)
                if isinstance(entry, str):
                    val_str = entry.strip()
                    if val_str in allowlist.allowed:
                        closure[closure_key].append({"name": dep_name, "licence": val_str, "allowed": True})
                    else:
                        base = _strip_package_version(dep_name)
                        match = local_peers.get(dep_name) or local_peers.get(base)
                        if match is not None and match[1]:
                            closure[closure_key].append({"name": dep_name, "licence": match[0], "allowed": True})
                        else:
                            err = _check_spdx_value(
                                val_str,
                                allowlist,
                                subject=f"{bucket} '{dep_name}'",
                                reason_code=REASON_TRANSITIVE_LICENSE,
                                gate="transitive_closure",
                            )
                            if err is not None:
                                reasons.append(err)
                            closure[closure_key].append({"name": dep_name, "licence": val_str or None, "allowed": False})
                elif isinstance(entry, dict):
                    extracted, explicit, conflict = _extract_single_field(entry, LICENCE_KEYS)
                    if conflict:
                        reasons.append(
                            Reason(
                                REASON_TRANSITIVE_LICENSE,
                                "transitive_closure",
                                f"{bucket} '{dep_name}': {conflict}",
                            )
                        )
                    spdx = extracted
                    if not explicit:
                        base = _strip_package_version(dep_name)
                        match = local_peers.get(dep_name) or local_peers.get(base)
                        if match is not None:
                            spdx = match[0]
                    err = _check_spdx_value(
                        spdx,
                        allowlist,
                        subject=f"{bucket} '{dep_name}'",
                        reason_code=REASON_TRANSITIVE_LICENSE,
                        gate="transitive_closure",
                    )
                    ok = err is None
                    if err is not None:
                        reasons.append(err)
                    closure[closure_key].append(
                        {
                            "name": dep_name,
                            "licence": spdx.strip() if isinstance(spdx, str) and spdx.strip() else None,
                            "allowed": ok,
                        }
                    )
                    _validate_transitive_object(
                        entry,
                        allowlist,
                        local_peers,
                        reasons,
                        closure,
                        direct_deps,
                        depth=depth + 1,
                    )
                else:
                    reasons.append(
                        Reason(
                            REASON_TRANSITIVE_LICENSE,
                            "transitive_closure",
                            f"{bucket} '{dep_name}': invalid metadata value",
                        )
                    )
        else:
            reasons.append(
                Reason(
                    REASON_TRANSITIVE_LICENSE,
                    "transitive_closure",
                    f"{bucket} must be a list or object",
                )
            )


def check_transitive_closure_gate(
    candidate: Candidate, allowlist: Allowlist
) -> tuple[list[str], dict[str, list[dict[str, Any]]], list[Reason]]:
    """Gate 2: Full transitive SPDX closure over dependencies, fonts, icons, assets, peer_licenses."""
    reasons: list[Reason] = []
    closure: dict[str, list[dict[str, Any]]] = {
        "dependencies": [],
        "fonts": [],
        "icons": [],
        "assets": [],
        "peer_licenses": [],
    }
    direct_deps: list[str] = []
    peer_map = _parse_peer_licenses(
        candidate.raw_item, allowlist, reasons, closure["peer_licenses"]
    )
    _validate_transitive_object(
        candidate.raw_item,
        allowlist,
        peer_map,
        reasons,
        closure,
        direct_deps,
        depth=0,
    )
    return sorted(set(direct_deps)), closure, reasons


def _is_valid_source(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    s = value.strip()
    if not s:
        return False
    if HTTPS_SOURCE_RE.fullmatch(s):
        return True
    if REPO_SLUG_RE.fullmatch(s):
        return True
    return False


def _is_immutable_pin(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    s = value.strip()
    if not s:
        return False
    low = s.lower()
    if low in FLOATING_PIN_TOKENS:
        return False
    if COMMIT_SHA_RE.fullmatch(s):
        return True
    if SEMVER_PIN_RE.fullmatch(s):
        tokens = set(re.split(r"[-.+]", low))
        if tokens & FLOATING_PIN_TOKENS:
            return False
        return True
    return False


def check_provenance_gate(candidate: Candidate) -> tuple[str | None, str | None, list[Reason]]:
    """Gate 3: Non-empty source_url/source_repo and immutable commit_sha/semver pin."""
    reasons: list[Reason] = []
    source_val, _, src_conflict = _extract_single_field(
        candidate.raw_item, SOURCE_KEYS, candidate.inherited_source
    )
    if src_conflict:
        reasons.append(Reason(REASON_UNPINNED_PROVENANCE, "pinned_provenance", src_conflict))
    if not _is_valid_source(source_val):
        reasons.append(
            Reason(
                REASON_UNPINNED_PROVENANCE,
                "pinned_provenance",
                "missing or invalid source_url/source_repo (must be https:// URL or owner/repo)",
            )
        )
        source_clean = source_val.strip() if isinstance(source_val, str) and source_val.strip() else None
    else:
        source_clean = str(source_val).strip()

    # Check commit_sha/commit first if explicitly present; never fall back to version if commit_sha is invalid
    pin_val: Any
    if "commit_sha" in candidate.raw_item or "commit" in candidate.raw_item:
        pin_val, _, pin_conflict = _extract_single_field(candidate.raw_item, ("commit_sha", "commit"))
    else:
        pin_val, _, pin_conflict = _extract_single_field(
            candidate.raw_item, PIN_KEYS, candidate.inherited_pin
        )

    if pin_conflict:
        reasons.append(Reason(REASON_UNPINNED_PROVENANCE, "pinned_provenance", pin_conflict))
    if not _is_immutable_pin(pin_val):
        reasons.append(
            Reason(
                REASON_UNPINNED_PROVENANCE,
                "pinned_provenance",
                "missing or floating pin (requires 40/64-hex commit SHA or exact semver; main/latest/ranges forbidden)",
            )
        )
        pin_clean = pin_val.strip() if isinstance(pin_val, str) and pin_val.strip() else None
    else:
        pin_clean = str(pin_val).strip()

    supplied_hash = candidate.raw_item.get("content_sha256")
    if supplied_hash is not None:
        if not isinstance(supplied_hash, str) or not SHA256_HEX_RE.fullmatch(supplied_hash.strip()):
            reasons.append(
                Reason(
                    REASON_UNPINNED_PROVENANCE,
                    "pinned_provenance",
                    "supplied content_sha256 must be a valid 64-character hex digest",
                )
            )

    return source_clean, pin_clean, reasons


def _walk_strings(value: Any, path: str = "item") -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    if isinstance(value, str):
        found.append((path, value))
    elif isinstance(value, dict):
        for k in sorted(value.keys(), key=str):
            found.extend(_walk_strings(value[k], f"{path}.{k}"))
    elif isinstance(value, list):
        for idx, elem in enumerate(value):
            found.extend(_walk_strings(elem, f"{path}[{idx}]"))
    return found


def _is_forbidden_ip(ip_str: str) -> str | None:
    try:
        addr = ipaddress.ip_address(ip_str)
    except ValueError:
        return None
    if addr in TAILNET_NETWORK:
        return "tailnet_ip_cgnat"
    if addr.is_private and not addr.is_loopback and not addr.is_unspecified:
        return "private_ip_address"
    return None


def _check_safe_relative_path(raw_path: str) -> str | None:
    if not raw_path or "\x00" in raw_path:
        return "empty or null-byte file path"
    if raw_path.startswith(("/", "\\")) or WIN_DRIVE_RE.match(raw_path):
        return "absolute file path is forbidden"
    parts = PurePosixPath(raw_path.replace("\\", "/")).parts
    if ".." in parts:
        return "path traversal segment '..' is forbidden"
    return None


def check_safety_privacy_gate(candidate: Candidate) -> list[Reason]:
    """Gate 4: Fail closed on secrets, home paths, Tailnet/private IPs, .ts.net, path traversal, or script/exec injection."""
    reasons: list[Reason] = []
    seen_hits: set[tuple[str, str]] = set()

    def _add(category: str, location: str) -> None:
        key = (category, location)
        if key not in seen_hits:
            seen_hits.add(key)
            reasons.append(
                Reason(
                    REASON_PRIVACY_OR_SECURITY,
                    "safety_privacy",
                    f"{category} detected in {location}",
                )
            )

    for idx, fobj in enumerate(candidate.files):
        for pkey in ("path", "target"):
            if pkey in fobj:
                err = _check_safe_relative_path(fobj[pkey])
                if err is not None:
                    _add(f"unsafe_file_path({err})", f"files[{idx}].{pkey}")

    strings_to_scan = _walk_strings(candidate.raw_item, "metadata")
    for idx, fobj in enumerate(candidate.files):
        for k in ("path", "target", "content"):
            if k in fobj:
                strings_to_scan.append((f"files[{idx}].{k}", fobj[k]))

    for location, text in strings_to_scan:
        if HOME_PATH_RE.search(text):
            _add("home_or_volume_path", location)
        if TAILNET_HOST_RE.search(text):
            _add("tailnet_hostname", location)
        for m in IPV4_RE.finditer(text):
            ip_kind = _is_forbidden_ip(m.group(0))
            if ip_kind is not None:
                _add(ip_kind, location)
        for label, pattern in SECRET_PATTERNS:
            if pattern.search(text):
                _add(f"secret({label})", location)
        for label, pattern in SECURITY_PATTERNS:
            if pattern.search(text):
                _add(label, location)

    return reasons


def compute_content_sha256(
    name: str,
    item_type: str,
    title: str,
    description: str,
    dependencies: list[str],
    files: list[dict[str, str]],
    css_vars: dict[str, dict[str, str]] | None,
) -> str:
    payload: dict[str, Any] = {
        "name": name,
        "type": item_type,
        "title": title,
        "description": description,
        "dependencies": dependencies,
        "files": files,
    }
    if css_vars is not None:
        payload["cssVars"] = css_vars
    return sha256_text(canonical_json(payload))


def _dedupe_reasons(reasons: list[Reason]) -> list[Reason]:
    seen: set[tuple[str, str, str]] = set()
    out: list[Reason] = []
    for r in reasons:
        key = (r.code, r.gate, r.detail)
        if key not in seen:
            seen.add(key)
            out.append(r)
    return out


def compile_promotion(
    source_path: Path = DEFAULT_SOURCE,
    allowlist_path: Path = DEFAULT_ALLOWLIST,
    ids: list[str] | None = None,
    repo_root: Path = ROOT,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Evaluate all candidates fail-closed and return (registry, all_index, receipt)."""
    allowlist = load_allowlist(allowlist_path)
    candidates, fingerprints = load_source(source_path)

    # Filter by --ids if supplied (matching raw_id or slugified name); fail closed on unknown ID
    normalized_ids: list[str] = []
    if ids is not None:
        normalized_ids = sorted({x.strip() for x in ids if x.strip()})
        if not normalized_ids:
            raise PromotionError("--ids was provided but contained no valid identifiers")
        wanted = set(normalized_ids)
        matched = [c for c in candidates if c.raw_id in wanted or c.name in wanted]
        found_keys = {c.raw_id for c in matched} | {c.name for c in matched}
        missing = sorted(x for x in wanted if x not in found_keys)
        if missing:
            raise PromotionError(f"requested --ids not found in source: {', '.join(missing)}")
        candidates = matched

    # Deterministic input hash (independent of local absolute temp directories)
    input_hasher = hashlib.sha256()
    for rel_label, raw_bytes in sorted(fingerprints, key=lambda x: x[0]):
        input_hasher.update(rel_label.encode("utf-8") + b"\0" + raw_bytes + b"\0")
    if normalized_ids:
        input_hasher.update(b"ids\0" + ",".join(normalized_ids).encode("utf-8") + b"\0")
    inputs_sha256 = input_hasher.hexdigest()

    # Sort candidates deterministically by (name, raw_id)
    candidates.sort(key=lambda c: (c.name, c.raw_id))

    # Detect duplicate slugs deterministically
    slug_counts = collections.Counter(c.name for c in candidates)

    # Pass 1: evaluate all four gates per candidate
    evaluations: list[dict[str, Any]] = []
    for cand in candidates:
        reasons: list[Reason] = list(cand.pre_reasons)

        if slug_counts[cand.name] > 1:
            reasons.append(
                Reason(
                    REASON_PRIVACY_OR_SECURITY,
                    "registry_uniqueness",
                    f"duplicate registry item slug '{cand.name}'",
                )
            )

        licence_clean, r1 = check_spdx_gate(cand, allowlist)
        reasons.extend(r1)

        direct_deps, closure, r2 = check_transitive_closure_gate(cand, allowlist)
        reasons.extend(r2)

        source_clean, pin_clean, r3 = check_provenance_gate(cand)
        reasons.extend(r3)

        r4 = check_safety_privacy_gate(cand)
        reasons.extend(r4)

        content_hash = compute_content_sha256(
            name=cand.name,
            item_type=cand.item_type,
            title=cand.title,
            description=cand.description,
            dependencies=direct_deps,
            files=cand.files,
            css_vars=cand.css_vars,
        )

        raw_reg_deps = cand.raw_item.get("registryDependencies") or cand.raw_item.get("registry_dependencies") or []
        reg_deps: list[str] = []
        if isinstance(raw_reg_deps, list):
            for idx, rdep in enumerate(raw_reg_deps):
                if isinstance(rdep, str) and rdep.strip():
                    reg_deps.append(rdep.strip())
                elif isinstance(rdep, dict):
                    rname = str(rdep.get("name") or rdep.get("id") or f"registryDep[{idx}]")
                    extracted, _, _ = _extract_single_field(rdep, LICENCE_KEYS)
                    err = _check_spdx_value(
                        extracted,
                        allowlist,
                        subject=f"registryDependencies '{rname}'",
                        reason_code=REASON_TRANSITIVE_LICENSE,
                        gate="transitive_closure",
                    )
                    if err is not None:
                        reasons.append(err)
                    reg_deps.append(rname)
                else:
                    reasons.append(
                        Reason(
                            REASON_TRANSITIVE_LICENSE,
                            "transitive_closure",
                            f"registryDependencies[{idx}] has invalid type",
                        )
                    )
        elif raw_reg_deps is not None:
            reasons.append(
                Reason(
                    REASON_TRANSITIVE_LICENSE,
                    "transitive_closure",
                    "registryDependencies must be a list",
                )
            )

        evaluations.append(
            {
                "candidate": cand,
                "licence": licence_clean,
                "source": source_clean,
                "pin": pin_clean,
                "dependencies": direct_deps,
                "registry_dependencies": sorted(set(reg_deps)),
                "closure": closure,
                "content_sha256": content_hash,
                "reasons": _dedupe_reasons(reasons),
            }
        )

    # Pass 2: fixpoint propagation for intra-catalog registryDependencies
    by_key: dict[str, dict[str, Any]] = {}
    for ev in evaluations:
        by_key[ev["candidate"].name] = ev
        by_key[ev["candidate"].raw_id] = ev

    changed = True
    while changed:
        changed = False
        for ev in evaluations:
            for rdep in ev["registry_dependencies"]:
                target = by_key.get(rdep) or by_key.get(slugify(rdep))
                if target is None:
                    # Unknown registry dependency not in batch -> check if declared in peer_licenses
                    peer_allowed = any(
                        p["name"] == rdep and p["allowed"] for p in ev["closure"]["peer_licenses"]
                    )
                    if not peer_allowed:
                        new_reason = Reason(
                            REASON_TRANSITIVE_LICENSE,
                            "transitive_closure",
                            f"registryDependency '{rdep}' is not in the promoted catalog and has no allowlisted SPDX declaration",
                        )
                        if new_reason not in ev["reasons"]:
                            ev["reasons"].append(new_reason)
                            changed = True
                elif target["reasons"]:
                    new_reason = Reason(
                        REASON_TRANSITIVE_LICENSE,
                        "transitive_closure",
                        f"registryDependency '{rdep}' was refused by promotion gates",
                    )
                    if new_reason not in ev["reasons"]:
                        ev["reasons"].append(new_reason)
                        changed = True

    # Build deterministic outputs
    registry_items: list[dict[str, Any]] = []
    all_items: list[dict[str, Any]] = []
    refusal_counter: collections.Counter[str] = collections.Counter()

    for ev in evaluations:
        cand: Candidate = ev["candidate"]
        reasons: list[Reason] = _dedupe_reasons(ev["reasons"])
        reason_codes = sorted({r.code for r in reasons})
        promoted = len(reasons) == 0

        if promoted:
            reg_item: dict[str, Any] = {
                "name": cand.name,
                "type": cand.item_type,
                "title": cand.title,
                "description": cand.description,
                "dependencies": ev["dependencies"],
                "files": cand.files,
                "meta": {
                    "licence": ev["licence"],
                    "source": ev["source"],
                    "pin": ev["pin"],
                    "sha256": ev["content_sha256"],
                },
            }
            if ev["registry_dependencies"]:
                reg_item["registryDependencies"] = ev["registry_dependencies"]
            if cand.css_vars is not None:
                reg_item["cssVars"] = cand.css_vars
            registry_items.append(reg_item)
        else:
            for code in reason_codes:
                refusal_counter[code] += 1

        privacy_blocked = REASON_PRIVACY_OR_SECURITY in reason_codes
        all_entry: dict[str, Any] = {
            "id": cand.name if privacy_blocked else cand.raw_id,
            "name": cand.name,
            "type": cand.item_type,
            "title": "[REDACTED:PRIVACY_OR_SECURITY_VIOLATION]" if privacy_blocked else cand.title,
            "verdict": "promoted" if promoted else "refused",
            "reason_codes": reason_codes,
            "reasons": [r.to_dict() for r in reasons],
            "licence": ev["licence"],
            "source": None if privacy_blocked else ev["source"],
            "pin": None if privacy_blocked else ev["pin"],
            "content_sha256": ev["content_sha256"],
            "dependencies": [] if privacy_blocked else ev["dependencies"],
            "transitive_closure": (
                {
                    "dependencies": [],
                    "fonts": [],
                    "icons": [],
                    "assets": [],
                    "peer_licenses": [],
                }
                if privacy_blocked
                else ev["closure"]
            ),
        }
        all_items.append(all_entry)

    refusal_breakdown = dict(sorted(refusal_counter.items()))
    promoted_count = len(registry_items)
    refused_count = len(all_items) - promoted_count

    registry: dict[str, Any] = {
        "$schema": REGISTRY_SCHEMA,
        "name": REGISTRY_NAME,
        "homepage": REGISTRY_HOMEPAGE,
        "items": registry_items,
    }

    all_index: dict[str, Any] = {
        "schema": INDEX_SCHEMA,
        "mit_only": True,
        "allowlist_schema": allowlist.schema,
        "allowed_spdx": sorted(allowlist.allowed),
        "summary": {
            "total": len(all_items),
            "promoted": promoted_count,
            "refused": refused_count,
            "refusal_breakdown": refusal_breakdown,
        },
        "items": all_items,
    }

    registry_text = json.dumps(registry, indent=2, ensure_ascii=False) + "\n"
    all_text = json.dumps(all_index, indent=2, ensure_ascii=False) + "\n"

    receipt: dict[str, Any] = {
        "schema": RECEIPT_SCHEMA,
        "mit_only": True,
        "git_sha": git_head_sha(repo_root),
        "inputs_sha256": inputs_sha256,
        "allowlist_sha256": allowlist.sha256,
        "total_count": len(all_items),
        "promoted_count": promoted_count,
        "refused_count": refused_count,
        "refusal_breakdown": refusal_breakdown,
        "outputs_sha256": {
            "all.json": sha256_text(all_text),
            "registry.json": sha256_text(registry_text),
        },
    }
    return registry, all_index, receipt


def write_promotion_outputs(
    out_dir: Path,
    registry: dict[str, Any],
    all_index: dict[str, Any],
    receipt: dict[str, Any],
) -> dict[str, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    registry_path = out_dir / "registry.json"
    all_path = out_dir / "all.json"
    receipt_path = out_dir / "PROMOTION-RECEIPT.json"

    registry_path.write_text(
        json.dumps(registry, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    all_path.write_text(
        json.dumps(all_index, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    receipt_path.write_text(
        json.dumps(receipt, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return {
        "registry.json": registry_path,
        "all.json": all_path,
        "PROMOTION-RECEIPT.json": receipt_path,
    }


def _parse_ids(raw_values: list[str] | None) -> list[str] | None:
    if not raw_values:
        return None
    out: list[str] = []
    for raw in raw_values:
        for part in raw.split(","):
            part = part.strip()
            if part:
                out.append(part)
    return out


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="MIT-only UI Hub promotion gate and shadcn Registry v2 compiler (fail-closed)."
    )
    parser.add_argument(
        "--mit-only",
        action="store_true",
        help="Enforce strict permissive SPDX allowlist only (always enforced fail-closed).",
    )
    parser.add_argument(
        "--out",
        required=True,
        type=Path,
        help="Output directory for registry.json, all.json, and PROMOTION-RECEIPT.json.",
    )
    parser.add_argument(
        "--source",
        type=Path,
        default=DEFAULT_SOURCE,
        help="Source UI Hub catalog directory or JSON file (default: catalogs/ui-hub).",
    )
    parser.add_argument(
        "--allowlist",
        type=Path,
        default=DEFAULT_ALLOWLIST,
        help="Path to SPDX licence allowlist JSON (default: schemas/licence-allowlist.json).",
    )
    parser.add_argument(
        "--ids",
        action="append",
        help="Comma-separated item IDs or slugs to compile (repeatable).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit machine-readable JSON receipt summary to stdout.",
    )
    parser.add_argument(
        "--fail-on-refusal",
        action="store_true",
        help="Exit with code 1 if any candidate item is refused.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        registry, all_index, receipt = compile_promotion(
            source_path=args.source,
            allowlist_path=args.allowlist,
            ids=_parse_ids(args.ids),
            repo_root=ROOT,
        )
        write_promotion_outputs(args.out, registry, all_index, receipt)
    except PromotionError as exc:
        if args.json:
            print(json.dumps({"ok": False, "error": str(exc)}, indent=2))
        else:
            print(f"FAIL promote: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(receipt, indent=2, ensure_ascii=False))
    else:
        breakdown = receipt["refusal_breakdown"]
        breakdown_str = (
            ", ".join(f"{k}={v}" for k, v in breakdown.items()) if breakdown else "none"
        )
        print(
            f"ok   uihub-promote (mit-only): "
            f"promoted={receipt['promoted_count']} refused={receipt['refused_count']} "
            f"total={receipt['total_count']} refusals=[{breakdown_str}]"
        )

    if args.fail_on_refusal and receipt["refused_count"] > 0:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
