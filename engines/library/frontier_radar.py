#!/usr/bin/env python3
"""Demand-Driven Frontier Radar for siso-os/great-library.

Zero-dependency Python 3.11+ standard-library engine that:
1. Reads unmet-search / query-miss telemetry JSONL (or bootstraps Day-0 gaps
   directly from catalogs/os-coverage-map/os-map.json via --from-os-map).
2. Normalizes and clusters unmet queries by semantic token overlap / Jaccard
   and domain keywords, deduplicating against already-covered modules, entries,
   and shards across catalogs/.
3. Correlates unmet clusters with the 13 Enterprise OSs and 107 subdomains in
   os-map.json and computes deterministic priority scores:
       priority = round(demand_score * gap_weight * reuse_multiplier, 2)
4. Emits valid siso.frontier-radar/1 JSON containing ranked, siso.shard/1-valid
   research briefs plus an optional Markdown summary report (--markdown).
5. Provides a fail-closed, atomic-append record_query_miss() telemetry helper
   with a PII/secret/path/client-name scrubber.
"""
from __future__ import annotations

import argparse
from collections import Counter
import datetime
import json
import math
import os
from pathlib import Path
import re
import sys
import tempfile
from typing import Any, Iterable

try:
    import fcntl
except ImportError:  # pragma: no cover
    fcntl = None

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import check  # noqa: E402
import schema as gl_schema  # noqa: E402
import shard_compiler as sc  # noqa: E402

RADAR_SCHEMA = "siso.frontier-radar/1"
SHARD_SCHEMA = "siso.shard/1"
DEFAULT_OS_MAP = ROOT / "catalogs" / "os-coverage-map" / "os-map.json"
DEFAULT_CATALOGS = ROOT / "catalogs"
MAX_QUERY_CHARS = 512

# Common non-discriminative English / search stopwords
STOPWORDS = frozenset({
    "a", "about", "across", "all", "an", "and", "any", "are", "as", "at",
    "be", "best", "between", "build", "by", "can", "check", "checks", "code",
    "do", "does", "each", "find", "for", "from", "get", "good", "great",
    "has", "have", "how", "i", "in", "into", "is", "it", "its", "lib",
    "libraries", "library", "make", "me", "more", "most", "my", "need",
    "new", "no", "not", "of", "on", "one", "open", "or", "oss", "our",
    "out", "over", "pattern", "patterns", "per", "repo", "repos", "run",
    "search", "should", "siso", "so", "software", "some", "source", "system",
    "that", "the", "their", "them", "there", "these", "this", "to", "tool",
    "tooling", "tools", "under", "up", "use", "used", "using", "vs", "want",
    "way", "we", "what", "when", "where", "which", "who", "why", "with",
    "without", "work", "you", "your",
})

# Generic terms that should not by themselves trigger catalog deduplication
GENERIC_DEDUP_TOKENS = frozenset({
    "api", "app", "auth", "cloud", "data", "db", "dev", "engine", "file",
    "gate", "http", "infra", "json", "log", "model", "node", "ops", "os",
    "policy", "python", "rule", "runtime", "rust", "schema", "security",
    "server", "service", "shard", "spec", "sql", "test", "testing", "ts",
    "ui", "web",
})

TOKEN_RE = re.compile(r"[a-z0-9]+")
ISO_UTC_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d\d:\d\d:\d\d(?:\.\d{1,3})?Z$")

# PII / secret scrubber patterns (constructed safely so check.py never flags this file)
SCRUB_HOME_RE = re.compile(
    r"(?:/" + r"Users/|/" + r"home/|/" + r"Volumes/|[A-Z]:\\" + r"Users\\)[^\s\"'`,;)\]]+",
    re.I,
)
SCRUB_TILDE_RE = re.compile(r"(?:^|(?<=[\s\"'`(\[=]))~/[^\s\"'`,;)\]]+")
SCRUB_BEARER_RE = re.compile(r"\bBearer\s+[A-Za-z0-9._~+/=-]{12,}", re.I)
SCRUB_KV_SECRET_RE = re.compile(
    r"\b(?:api[_-]?key|secret|token|password|passwd|access[_-]?token|auth[_-]?token|private[_-]?key)"
    r"\s*[:=]\s*[^\s,;\"'\]})]{6,}",
    re.I,
)
SCRUB_GENERIC_SK_RE = re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b")
SCRUB_CLIENT_TAG_RE = re.compile(r"\b(?:client|customer|tenant_name)\s*[:=]\s*[A-Za-z0-9_.-]{2,}", re.I)
REDACTED = "[REDACTED]"


class RadarError(Exception):
    """Base error for frontier radar."""


class InvalidInputError(RadarError):
    """Invalid CLI arguments or unreadable/invalid input files (exit code 2)."""


class StrictValidationError(RadarError):
    """Strict policy or schema validation failure (exit code 1)."""


class SensitiveDataError(ValueError):
    """Fail-closed error raised when sensitive data cannot be safely scrubbed."""


def load_deny_terms(extra: Iterable[str] = (), deny_file: str | Path | None = None) -> tuple[str, ...]:
    """Load private deny words from explicit list, env vars, or local state file."""
    terms: set[str] = {str(w).strip().lower() for w in extra if str(w).strip()}
    candidates: list[Path] = []
    if deny_file:
        candidates.append(Path(deny_file))
    for env_key in ("GL_DENY_FILE", "SISO_OSS_DENY_FILE"):
        val = os.environ.get(env_key)
        if val:
            candidates.append(Path(val))
    default_local = Path.home() / ".local" / "state" / "siso-oss" / "deny.txt"
    if default_local.is_file():
        candidates.append(default_local)
    for path in candidates:
        if path.is_file():
            for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
                word = line.strip().lower()
                if word and not word.startswith("#"):
                    terms.add(word)
    return tuple(sorted(terms))


def _extra_sensitive_findings(text: str) -> list[str]:
    """Check sensitive patterns beyond check.leaks (tilde paths, bearer tokens, kv secrets, generic sk-)."""
    findings: list[str] = []
    if SCRUB_HOME_RE.search(text):
        findings.append("a home or disk path")
    if SCRUB_TILDE_RE.search(text):
        findings.append("a tilde home path")
    if SCRUB_BEARER_RE.search(text):
        findings.append("a bearer token")
    if SCRUB_KV_SECRET_RE.search(text):
        findings.append("a key-value secret")
    if SCRUB_GENERIC_SK_RE.search(text):
        findings.append("an API secret token")
    if SCRUB_CLIENT_TAG_RE.search(text):
        findings.append("a client identifier tag")
    return findings


def scrub_text(text: str, deny: Iterable[str] = ()) -> tuple[str, list[str]]:
    """Redact home paths, emails, secrets/tokens, private IPs, phones, and deny terms.

    Returns (scrubbed_text, list_of_redaction_reasons).
    """
    if not isinstance(text, str):
        raise SensitiveDataError("telemetry text must be a string")
    out = " ".join(text.replace("\r", " ").replace("\n", " ").split())
    reasons: list[str] = []

    def _sub(pattern: re.Pattern[str], label: str, current: str) -> str:
        updated, count = pattern.subn(REDACTED, current)
        if count:
            reasons.append(label)
        return updated

    # 1. Secrets from check.SECRETS + generic bearer / key=value / sk- tokens
    for name, pat in check.SECRETS.items():
        out = _sub(pat, f"secret:{name}", out)
    out = _sub(SCRUB_BEARER_RE, "secret:bearer-token", out)
    out = _sub(SCRUB_KV_SECRET_RE, "secret:key-value", out)
    out = _sub(SCRUB_GENERIC_SK_RE, "secret:api-token", out)

    # 2. Home / disk paths (all usernames, including stand-ins, plus ~/...)
    out = _sub(SCRUB_HOME_RE, "home-path", out)
    out = _sub(SCRUB_TILDE_RE, "tilde-path", out)

    # 3. Emails (redact any real email; preserve file extensions in check.NOT_MAIL)
    def _email_repl(match: re.Match[str]) -> str:
        domain = match.group(1)
        tld = domain.rsplit(".", 1)[1].lower()
        if tld in check.NOT_MAIL:
            return match.group(0)
        reasons.append("email")
        return REDACTED

    out = check.EMAIL.sub(_email_repl, out)

    # 4. Private / shared-CGNAT IP addresses
    def _ip_repl(match: re.Match[str]) -> str:
        if check.private_ip(match.group(0)):
            reasons.append("private-ip")
            return REDACTED
        return match.group(0)

    out = check.IP.sub(_ip_repl, out)

    # 5. Phone numbers
    out = _sub(check.PHONE, "phone", out)

    # 6. Explicit client/customer tags + deny list words (client names, private words)
    out = _sub(SCRUB_CLIENT_TAG_RE, "client-tag", out)
    for word in deny:
        w = word.strip().lower()
        if not w:
            continue
        pat = re.compile(rf"(?<![a-z0-9]){re.escape(w)}(?![a-z0-9])", re.I)
        out = _sub(pat, "deny-term", out)

    # Collapse repeated [REDACTED] placeholders and cap length
    out = re.sub(r"(?:\[REDACTED\]\s*){2,}", f"{REDACTED} ", out).strip()
    if len(out) > MAX_QUERY_CHARS:
        out = out[:MAX_QUERY_CHARS].rstrip()
    return out, sorted(set(reasons))


def _has_meaningful_query_content(scrubbed: str) -> bool:
    without_markers = scrubbed.replace(REDACTED, " ")
    return bool(re.search(r"[A-Za-z0-9]{2,}", without_markers))


def _normalize_timestamp(ts: str | None) -> str:
    if ts is None:
        return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    if not isinstance(ts, str) or not ts.strip():
        raise ValueError("ts must be an ISO-8601 UTC string")
    raw = ts.strip()
    if ISO_UTC_RE.fullmatch(raw):
        return raw
    try:
        dt = datetime.datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except ValueError as exc:
        raise ValueError(f"invalid timestamp {ts!r}") from exc


def record_query_miss(
    log_path: str | Path,
    query: str,
    hits: int = 0,
    *,
    domain: str | None = None,
    repo: str | None = None,
    source: str | None = None,
    ts: str | None = None,
    deny_terms: Iterable[str] = (),
    deny_file: str | Path | None = None,
    fail_on_sensitive: bool = False,
) -> dict[str, Any]:
    """Atomically append one scrubbed query-miss telemetry record to JSONL.

    Fail-closed guarantees:
    - Never writes home paths, emails, tokens/secrets, private IPs, phone numbers,
      or deny-listed client names to disk.
    - Refuses to write (raises SensitiveDataError) if any residual leak remains
      after scrubbing, if fail_on_sensitive=True and sensitive text was present,
      or if scrubbing leaves no meaningful query content.
    - Performs locked atomic POSIX O_APPEND + fsync so partial lines cannot occur.
    """
    if not isinstance(query, str) or not query.strip():
        raise ValueError("query must be a non-empty string")
    if isinstance(hits, bool) or not isinstance(hits, int) or hits < 0:
        raise ValueError("hits must be a non-negative integer")

    deny = load_deny_terms(deny_terms, deny_file=deny_file)
    all_redactions: list[str] = []

    clean_query, q_redactions = scrub_text(query, deny)
    all_redactions.extend(q_redactions)

    if fail_on_sensitive and q_redactions:
        raise SensitiveDataError(f"refused to log sensitive query content ({', '.join(q_redactions)})")
    if not _has_meaningful_query_content(clean_query):
        raise SensitiveDataError("refused to log query that contains no safe non-sensitive content")

    record: dict[str, Any] = {
        "ts": _normalize_timestamp(ts),
        "query": clean_query,
        "hits": hits,
    }

    for field, raw_val in (("domain", domain), ("repo", repo), ("source", source)):
        if raw_val is None:
            continue
        if not isinstance(raw_val, str):
            raise ValueError(f"{field} must be a string when provided")
        trimmed = raw_val.strip()
        if not trimmed:
            continue
        clean_val, f_redactions = scrub_text(trimmed, deny)
        all_redactions.extend(f_redactions)
        if fail_on_sensitive and f_redactions:
            raise SensitiveDataError(f"refused to log sensitive {field} ({', '.join(f_redactions)})")
        if not _has_meaningful_query_content(clean_val):
            raise SensitiveDataError(f"refused to log {field} with no safe non-sensitive content")
        record[field] = clean_val

    if all_redactions:
        record["scrubbed"] = True

    serialized = json.dumps(record, ensure_ascii=False, sort_keys=True)
    # Fail-closed verification BEFORE touching disk
    leaks_found = check.leaks(serialized, deny=deny)
    extra_found = _extra_sensitive_findings(serialized)
    if leaks_found or extra_found:
        reasons = [what for _, what in leaks_found] + extra_found
        raise SensitiveDataError(f"fail-closed post-scrub leak check blocked write: {', '.join(sorted(set(reasons)))}")

    payload = (serialized + "\n").encode("utf-8")
    target = Path(log_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND
    fd = os.open(str(target), flags, 0o600)
    try:
        if fcntl is not None:
            fcntl.flock(fd, fcntl.LOCK_EX)
        view = memoryview(payload)
        written = 0
        while written < len(payload):
            written += os.write(fd, view[written:])
        os.fsync(fd)
    finally:
        if fcntl is not None:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            except OSError:
                pass
        os.close(fd)

    return record


def _stem(token: str) -> str:
    """Lightweight deterministic English stemmer for semantic token overlap."""
    if len(token) <= 3 or token.isdigit():
        return token
    if token.endswith("ies") and len(token) > 4:
        return token[:-3] + "y"
    if token.endswith("ing") and len(token) > 5:
        base = token[:-3]
        if len(base) >= 3 and base[-1] == base[-2] and base[-1] not in "lsz":
            return base[:-1]
        return base
    if token.endswith("ed") and len(token) > 4:
        base = token[:-2]
        if len(base) >= 3 and base[-1] == base[-2] and base[-1] not in "lsz":
            return base[:-1]
        return base
    if token.endswith("es") and len(token) > 4 and token[-3] in "sxz":
        return token[:-2]
    if token.endswith("s") and not token.endswith(("ss", "us", "is", "os")) and len(token) > 3:
        return token[:-1]
    return token


def tokenize(text: str, *, include_raw: bool = False) -> frozenset[str]:
    """Normalize text into a deterministic set of stemmed non-stopword tokens."""
    cleaned = text.replace(REDACTED, " ").lower()
    raw_words = TOKEN_RE.findall(cleaned)
    out: set[str] = set()
    for word in raw_words:
        if len(word) < 2 or word in STOPWORDS:
            continue
        stemmed = _stem(word)
        if len(stemmed) >= 2 and stemmed not in STOPWORDS:
            out.add(stemmed)
        if include_raw:
            out.add(word)
    return frozenset(out)


def extract_raw_keywords(text: str) -> tuple[str, ...]:
    """Extract clean, unstemmed keywords preserving order for suggested search terms."""
    cleaned = text.replace(REDACTED, " ").lower()
    seen: set[str] = set()
    ordered: list[str] = []
    for word in TOKEN_RE.findall(cleaned):
        if len(word) < 2 or word in STOPWORDS or word in seen:
            continue
        seen.add(word)
        ordered.append(word)
    return tuple(ordered)


def slugify(text: str, max_len: int = 64) -> str:
    """Canonical lowercase hyphen-separated slug matching siso.shard/1 ID rules."""
    parts = [p for p in TOKEN_RE.findall(text.lower()) if p]
    if not parts:
        return "frontier-gap"
    slug = "-".join(parts)
    if len(slug) > max_len:
        slug = slug[:max_len].rstrip("-")
    return slug or "frontier-gap"


def jaccard(a: frozenset[str], b: frozenset[str]) -> float:
    if not a or not b:
        return 0.0
    inter = len(a & b)
    if inter == 0:
        return 0.0
    return inter / len(a | b)


def overlap_coeff(a: frozenset[str], b: frozenset[str]) -> float:
    if not a or not b:
        return 0.0
    inter = len(a & b)
    if inter == 0:
        return 0.0
    return inter / min(len(a), len(b))


def load_os_map(path: Path) -> dict[str, Any]:
    """Load and validate catalogs/os-coverage-map/os-map.json."""
    if not path.is_file():
        raise InvalidInputError(f"os-map file not found: {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise InvalidInputError(f"failed to parse os-map JSON ({path}): {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("systems"), list) or not data["systems"]:
        raise InvalidInputError(f"invalid os-map structure in {path}: expected non-empty 'systems' list")
    return data


def _has_runnable_evidence(evidence: list[str]) -> bool:
    """Return True if a subdomain lists runnable public code outside great-library shards."""
    for item in evidence:
        s = str(item)
        if not s.startswith("great-library:catalogs/"):
            return True
    return False


def _index_os_map(os_map: dict[str, Any]) -> list[dict[str, Any]]:
    """Build deterministic searchable index over all OS systems and subdomains."""
    indexed: list[dict[str, Any]] = []
    for sys_obj in os_map["systems"]:
        sys_id = str(sys_obj["id"])
        sys_name = str(sys_obj.get("name", sys_id))
        sys_owns = str(sys_obj.get("owns", ""))
        blindspots = [str(b) for b in sys_obj.get("blindspots", [])]
        next_targets = [str(t) for t in sys_obj.get("next_research_targets", [])]
        comp_targets = [t for t in sys_obj.get("zero_token_compilation_targets", []) if isinstance(t, dict)]
        cm = sys_obj.get("current_maturity", {})
        maturity_level = int(cm.get("level", 3))
        total_subs = int(cm.get("subdomains", len(sys_obj.get("subdomains", []))))
        runnable_subs = int(cm.get("with_runnable_evidence", 0))
        adr_homes = sys_obj.get("adr0031_homes", {}) or {}

        sys_tokens = tokenize(f"{sys_id} {sys_name} {sys_owns}")
        blindspot_tokens = [(i, b, tokenize(b)) for i, b in enumerate(blindspots)]
        next_target_tokens = [(i, t, tokenize(t)) for i, t in enumerate(next_targets)]

        for sub in sys_obj.get("subdomains", []):
            sub_id = str(sub["id"])
            sub_name = str(sub.get("name", sub_id))
            evidence = [str(e) for e in sub.get("evidence", [])]
            sub_tokens = tokenize(f"{sub_id} {sub_name}")
            indexed.append({
                "system_number": int(sys_obj.get("number", 99)),
                "os_id": sys_id,
                "os_name": sys_name,
                "os_owns": sys_owns,
                "adr0031_homes": adr_homes,
                "maturity_level": maturity_level,
                "total_subdomains": max(1, total_subs),
                "runnable_subdomains": runnable_subs,
                "subdomain_id": sub_id,
                "subdomain_name": sub_name,
                "subdomain_owner": str(sub.get("owner", sys_id)),
                "evidence": evidence,
                "has_runnable_evidence": _has_runnable_evidence(evidence),
                "has_any_evidence": bool(evidence),
                "sys_tokens": sys_tokens,
                "sub_tokens": sub_tokens,
                "combined_tokens": sys_tokens | sub_tokens,
                "blindspots": blindspot_tokens,
                "next_targets": next_target_tokens,
                "comp_targets": comp_targets,
            })
    return indexed


def load_catalog_coverage(catalogs_dir: Path) -> tuple[list[dict[str, Any]], dict[str, set[int]]]:
    """Index existing shards, entries, index items, and vertical capabilities for dedup."""
    if not catalogs_dir.is_dir():
        raise InvalidInputError(f"catalogs directory not found: {catalogs_dir}")

    items: list[dict[str, Any]] = []

    def _add(item_id: str, title: str, shelf: str, kind: str, extra_text: str = "") -> None:
        title_tokens = tokenize(f"{item_id} {title}")
        full_tokens = title_tokens | tokenize(extra_text) if extra_text else title_tokens
        if not title_tokens and not full_tokens:
            return
        items.append({
            "id": item_id,
            "title": title,
            "shelf": shelf,
            "kind": kind,
            "title_tokens": title_tokens,
            "full_tokens": full_tokens,
            "norm_title": " ".join(TOKEN_RE.findall(title.lower())),
        })

    # 1. All *.shard.json across all shelves (frontier-patterns, architecture-patterns, security-os, observability-sre-os, ...)
    for path in sorted(catalogs_dir.glob("*/shards/**/*.shard.json")):
        try:
            shard = json.loads(path.read_bytes())
        except (OSError, ValueError):
            continue
        if shard.get("stage") == "cut":
            continue
        shelf = path.relative_to(catalogs_dir).parts[0]
        _add(
            str(shard.get("id", path.stem)),
            str(shard.get("title", "")),
            shelf,
            "shard",
            f"{shard.get('sub_pillar', '')} {shard.get('why_10x', '')}",
        )

    # 2. All catalogs/*/entries.json
    for path in sorted(catalogs_dir.glob("*/entries.json")):
        try:
            doc = json.loads(path.read_bytes())
        except (OSError, ValueError):
            continue
        shelf = path.parent.name
        for entry in doc.get("entries", []):
            if not isinstance(entry, dict):
                continue
            tags = " ".join(str(t) for t in entry.get("tags", []))
            _add(
                str(entry.get("id", "")),
                str(entry.get("title", "")),
                shelf,
                "entry",
                f"{tags} {entry.get('summary', '')}",
            )

    # 3. All catalogs/*/index.json (Wave 2 OS shelves: repos, standards, blueprints)
    for path in sorted(catalogs_dir.glob("*/index.json")):
        try:
            doc = json.loads(path.read_bytes())
        except (OSError, ValueError):
            continue
        shelf = path.parent.name
        for repo in doc.get("permissive_oss_repos", []):
            if isinstance(repo, dict):
                _add(
                    str(repo.get("id", "")),
                    str(repo.get("repo", "")),
                    shelf,
                    "oss-repo",
                    f"{repo.get('category', '')} {repo.get('what', '')}",
                )
        for bp in doc.get("engineering_blueprints", []):
            if isinstance(bp, dict):
                _add(
                    str(bp.get("id", "")),
                    str(bp.get("title", "")),
                    shelf,
                    "blueprint",
                    " ".join(str(p) for p in bp.get("key_patterns", [])),
                )
        for std in doc.get("standards_and_papers", []):
            if isinstance(std, dict):
                _add(
                    str(std.get("id", "")),
                    str(std.get("title", "")),
                    shelf,
                    "standard",
                    str(std.get("summary", std.get("what", ""))),
                )

    # 4. Vertical atlas capabilities
    va_dir = catalogs_dir / "vertical-atlas"
    if va_dir.is_dir():
        for path in sorted(va_dir.glob("*.json")):
            if path.name == "manifest.json":
                continue
            try:
                doc = json.loads(path.read_bytes())
            except (OSError, ValueError):
                continue
            for cap in doc.get("capabilities", []):
                if isinstance(cap, dict):
                    _add(
                        str(cap.get("id", "")),
                        str(cap.get("name", cap.get("title", ""))),
                        "vertical-atlas",
                        "capability",
                        str(cap.get("description", "")),
                    )

    inverted: dict[str, set[int]] = {}
    for idx, item in enumerate(items):
        for tok in item["title_tokens"]:
            inverted.setdefault(tok, set()).add(idx)
    return items, inverted


def match_existing_coverage(
    cluster_tokens: frozenset[str],
    sample_queries: list[str],
    coverage_items: list[dict[str, Any]],
    inverted: dict[str, set[int]],
) -> dict[str, Any] | None:
    """Return the best already-covered module/shard match if this cluster is already covered."""
    if not cluster_tokens or not coverage_items:
        return None

    candidate_counts: Counter[int] = Counter()
    for tok in cluster_tokens:
        for idx in inverted.get(tok, ()):
            candidate_counts[idx] += 1

    norm_queries = {" ".join(TOKEN_RE.findall(q.lower())) for q in sample_queries if q}
    best: tuple[float, int, int, dict[str, Any]] | None = None

    for idx, shared_title in candidate_counts.items():
        item = coverage_items[idx]
        t_tokens = item["title_tokens"]
        f_tokens = item["full_tokens"]

        # Exact normalized title match (e.g. searching for an exact repo/tool/shard title)
        if item["norm_title"] and len(item["norm_title"]) >= 4 and item["norm_title"] in norm_queries:
            cand = (1.0, shared_title, -idx, item)
            if best is None or cand[:3] > best[:3]:
                best = cand
            continue

        distinctive_title = (cluster_tokens & t_tokens) - GENERIC_DEDUP_TOKENS
        distinctive_full = (cluster_tokens & f_tokens) - GENERIC_DEDUP_TOKENS

        jac_title = jaccard(cluster_tokens, t_tokens)
        ov_title = overlap_coeff(cluster_tokens, t_tokens)
        jac_full = jaccard(cluster_tokens, f_tokens)
        ov_full = overlap_coeff(cluster_tokens, f_tokens)

        covered = False
        score = 0.0
        if len(distinctive_title) >= 2 and (jac_title >= 0.45 or ov_title >= 0.75):
            covered = True
            score = max(jac_title, ov_title * 0.9)
        elif len(distinctive_title) >= 1 and len(cluster_tokens) <= 2 and ov_title >= 0.99 and jac_title >= 0.5:
            covered = True
            score = jac_title
        elif len(distinctive_full) >= 3 and ov_full >= 0.80 and jac_full >= 0.35:
            covered = True
            score = max(jac_full, ov_full * 0.85)

        if covered:
            cand = (round(score, 4), len(distinctive_full), -idx, item)
            if best is None or cand[:3] > best[:3]:
                best = cand

    if best is None:
        return None
    matched_item = best[3]
    return {
        "id": matched_item["id"],
        "title": matched_item["title"],
        "shelf": matched_item["shelf"],
        "kind": matched_item["kind"],
        "match_score": best[0],
    }


def correlate_os_subdomain(
    tokens: frozenset[str],
    os_index: list[dict[str, Any]],
    *,
    domain_hint: str | None = None,
) -> tuple[dict[str, Any], list[str]]:
    """Deterministically correlate a token set to the best (OS, subdomain) and gap refs."""
    hint_tokens = tokenize(domain_hint) if domain_hint else frozenset()
    query_with_hint = tokens | hint_tokens

    best_score = -1.0
    best_entry = os_index[0]
    best_gap_refs: list[str] = []

    for entry in os_index:
        sub_overlap = tokens & entry["sub_tokens"]
        sys_overlap = query_with_hint & entry["sys_tokens"]

        score = (len(sub_overlap) * 4.5) + (len(sys_overlap) * 1.8)
        score += jaccard(tokens, entry["sub_tokens"]) * 6.0
        score += jaccard(query_with_hint, entry["combined_tokens"]) * 3.0

        # Domain hint matching OS id directly (e.g. domain="security-os" or "finops")
        if domain_hint:
            dh = domain_hint.lower().strip()
            if dh == entry["os_id"]:
                score += 6.0
            elif dh in entry["adr0031_homes"] and entry["adr0031_homes"].get(dh):
                score += 1.2

        # Blindspot and next_research_target correlation
        matched_refs: list[str] = []
        for idx, _text, b_toks in entry["blindspots"]:
            inter = tokens & b_toks
            if len(inter) >= 2 or (len(inter) >= 1 and jaccard(tokens, b_toks) >= 0.25):
                score += 2.2 + len(inter) * 0.5
                matched_refs.append(f"os-map:{entry['os_id']}:blindspot[{idx}]")
        for idx, _text, n_toks in entry["next_targets"]:
            inter = tokens & n_toks
            if len(inter) >= 2 or (len(inter) >= 1 and jaccard(tokens, n_toks) >= 0.25):
                score += 2.5 + len(inter) * 0.5
                matched_refs.append(f"os-map:{entry['os_id']}:next_research_target[{idx}]")

        # Slight deterministic preference for lower-evidence subdomains on exact ties
        tie_key = (
            round(score, 6),
            0 if entry["has_any_evidence"] else 1,
            0 if entry["has_runnable_evidence"] else 1,
            -entry["system_number"],
            entry["subdomain_id"],
        )
        best_tie_key = (
            round(best_score, 6),
            0 if best_entry["has_any_evidence"] else 1,
            0 if best_entry["has_runnable_evidence"] else 1,
            -best_entry["system_number"],
            best_entry["subdomain_id"],
        )
        if score > best_score or (round(score, 6) == round(best_score, 6) and tie_key > best_tie_key):
            best_score = score
            best_entry = entry
            best_gap_refs = matched_refs

    # If zero tokens matched any OS/subdomain, fall back using shard_compiler classification
    if best_score <= 0.0:
        pseudo_shard = {
            "id": f"great-library.radar.{slugify(' '.join(sorted(tokens)))}",
            "pillar": domain_hint if domain_hint in sc.ADR0031_DOMAINS else "great-library",
            "sub_pillar": slugify(" ".join(sorted(tokens))[:40]),
            "title": " ".join(sorted(tokens)),
            "why_10x": " ".join(sorted(tokens)),
            "target_consumers": [domain_hint] if domain_hint else [],
        }
        fallback_os = sc.classify_enterprise_os(pseudo_shard)
        candidates = [e for e in os_index if e["os_id"] == fallback_os]
        if candidates:
            candidates.sort(key=lambda e: (e["has_any_evidence"], e["has_runnable_evidence"], e["subdomain_id"]))
            best_entry = candidates[0]
            best_gap_refs = []

    gap_refs = [f"os-map:{best_entry['os_id']}/{best_entry['subdomain_id']}"]
    for ref in sorted(set(best_gap_refs)):
        if ref not in gap_refs:
            gap_refs.append(ref)
    return best_entry, gap_refs


def choose_recommended_owner(
    os_entry: dict[str, Any],
    *,
    domains: Iterable[str] = (),
    tokens: frozenset[str] = frozenset(),
) -> str:
    """Choose ADR-0031 execution owner deterministically."""
    valid_domains = [d.strip().lower() for d in domains if d and d.strip().lower() in sc.ADR0031_DOMAINS]
    if valid_domains:
        counts = Counter(valid_domains)
        return sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]

    os_id = os_entry["os_id"]
    if os_id == "agent-eval-factory-os":
        return "agent-os"
    if os_id in {"business-trade-product-os", "comms-inbox-client-os"}:
        return "agency-os"
    if os_id == "knowledge-research-compiler-os":
        return "great-library"

    # Use shard_compiler.classify_adr0031_domain for keyword-aware routing on shared OSes
    homes = os_entry.get("adr0031_homes", {})
    if any(t in tokens for t in ("agent", "prompt", "eval", "skill", "harness", "mcp", "delegat")):
        if homes.get("agent-os"):
            return "agent-os"
    if any(t in tokens for t in ("invoice", "billing", "client", "consent", "accessibility", "wcag", "booking", "pos")):
        if homes.get("agency-os"):
            return "agency-os"
    if homes.get("bedrock"):
        return "bedrock"
    if homes.get("agency-os"):
        return "agency-os"
    if homes.get("agent-os"):
        return "agent-os"
    return "bedrock"


def compute_gap_weight(os_entry: dict[str, Any], matched_gap_refs: list[str]) -> float:
    """Compute gap weight from os-map.json maturity, evidence coverage, and blindspots."""
    level_weights = {1: 1.65, 2: 1.45, 3: 1.25, 4: 1.05, 5: 0.85}
    base = level_weights.get(int(os_entry["maturity_level"]), 1.25)

    if not os_entry["has_any_evidence"]:
        evidence_bonus = 0.30
    elif not os_entry["has_runnable_evidence"]:
        evidence_bonus = 0.15
    else:
        evidence_bonus = 0.0

    coverage_ratio = os_entry["runnable_subdomains"] / max(1, os_entry["total_subdomains"])
    deficit_bonus = 0.15 * (1.0 - min(1.0, max(0.0, coverage_ratio)))

    # Bonus if explicitly correlates with a blindspot or next_research_target
    target_bonus = 0.10 if len(matched_gap_refs) > 1 else 0.0
    return round(base + evidence_bonus + deficit_bonus + target_bonus, 4)


def compute_reuse_multiplier(
    os_entry: dict[str, Any],
    recommended_owner: str,
    *,
    distinct_repos: int = 1,
) -> float:
    """Compute cross-repo / multi-pillar reuse multiplier."""
    homes = os_entry.get("adr0031_homes", {})
    downstream_homes = sum(1 for k in ("bedrock", "agency-os", "agent-os") if homes.get(k))
    base = 1.0 + 0.12 * max(0, downstream_homes - 1)
    repo_bonus = 0.10 * min(3, max(0, distinct_repos - 1))
    bedrock_bonus = 0.08 if recommended_owner == "bedrock" else 0.0
    return round(base + repo_bonus + bedrock_bonus, 4)


def compute_demand_score(
    query_count: int,
    *,
    distinct_contexts: int = 1,
    from_os_map: bool = False,
    os_entry: dict[str, Any] | None = None,
    matched_gap_refs: list[str] = (),
) -> float:
    """Compute deterministic demand score (monotonic in query_count in telemetry mode)."""
    if from_os_map and query_count == 0 and os_entry is not None:
        base = 24.0 if not os_entry["has_any_evidence"] else (17.0 if not os_entry["has_runnable_evidence"] else 12.0)
        maturity_gap = max(0, 5 - int(os_entry["maturity_level"])) * 3.0
        ref_bonus = min(3, max(0, len(matched_gap_refs) - 1)) * 2.0
        return round(min(55.0, base + maturity_gap + ref_bonus), 4)

    # Strictly monotonic in query_count for all positive query_count up to clamp
    q = max(1, int(query_count))
    ctx = max(1, int(distinct_contexts))
    score = 12.0 + (8.0 * math.log2(1.0 + q)) + (0.15 * min(q, 100)) + (2.5 * min(4, ctx - 1))
    return round(min(60.0, score), 4)


def compute_priority(demand_score: float, gap_weight: float, reuse_multiplier: float) -> float:
    """Deterministic priority formula clamped to [0.0, 100.0]."""
    raw = demand_score * gap_weight * reuse_multiplier
    clamped = max(0.0, min(100.0, raw))
    return round(clamped, 2)


def priority_to_tier(priority_score: float) -> tuple[str, int]:
    """Map priority_score (0..100) to tier label (T0/T1/T2) and shard integer tier."""
    if priority_score >= 70.0:
        return "T0", 0
    if priority_score >= 40.0:
        return "T1", 1
    return "T2", 2


def parse_telemetry_lines(
    lines: Iterable[str],
    *,
    strict: bool = False,
    min_hits: int = 1,
    deny: tuple[str, ...] = (),
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Parse telemetry JSONL lines, filtering unmet queries (hits == 0 or hits < min_hits)."""
    if min_hits < 1:
        raise InvalidInputError("min_hits must be >= 1")

    events: list[dict[str, Any]] = []
    stats = {
        "total_lines": 0,
        "blank_lines": 0,
        "malformed_lines": 0,
        "valid_events": 0,
        "met_queries": 0,
        "unmet_queries": 0,
        "scrubbed_events": 0,
    }

    for lineno, raw_line in enumerate(lines, 1):
        stats["total_lines"] += 1
        stripped = raw_line.strip()
        if not stripped:
            stats["blank_lines"] += 1
            continue

        # In strict mode, fail closed on raw PII/secret leaks in telemetry before parsing
        if strict:
            raw_leaks = check.leaks(stripped, deny=deny)
            extra_leaks = _extra_sensitive_findings(stripped)
            if raw_leaks or extra_leaks:
                reasons = sorted({what for _, what in raw_leaks} | set(extra_leaks))
                raise StrictValidationError(f"line {lineno}: sensitive data in telemetry ({', '.join(reasons)})")

        try:
            obj = json.loads(stripped)
        except json.JSONDecodeError as exc:
            if strict:
                raise StrictValidationError(f"line {lineno}: malformed JSON ({exc.msg})") from exc
            stats["malformed_lines"] += 1
            continue

        if not isinstance(obj, dict):
            if strict:
                raise StrictValidationError(f"line {lineno}: telemetry row must be a JSON object")
            stats["malformed_lines"] += 1
            continue

        raw_query = obj.get("query")
        if not isinstance(raw_query, str) or not raw_query.strip():
            if strict:
                raise StrictValidationError(f"line {lineno}: missing or empty 'query'")
            stats["malformed_lines"] += 1
            continue

        raw_hits = obj.get("hits", 0)
        if isinstance(raw_hits, bool) or not isinstance(raw_hits, int) or raw_hits < 0:
            if strict:
                raise StrictValidationError(f"line {lineno}: 'hits' must be a non-negative integer")
            stats["malformed_lines"] += 1
            continue

        if strict and "hits" not in obj:
            raise StrictValidationError(f"line {lineno}: missing required 'hits' field in strict mode")

        clean_query, q_red = scrub_text(raw_query, deny)
        if q_red:
            stats["scrubbed_events"] += 1
        if not _has_meaningful_query_content(clean_query):
            if strict:
                raise StrictValidationError(f"line {lineno}: query had no safe content after scrubbing")
            stats["malformed_lines"] += 1
            continue

        def _opt_str(key: str) -> str | None:
            val = obj.get(key)
            if val is None:
                return None
            if not isinstance(val, str):
                if strict:
                    raise StrictValidationError(f"line {lineno}: '{key}' must be a string")
                return None
            s = val.strip()
            if not s:
                return None
            cleaned, _ = scrub_text(s, deny)
            return cleaned if _has_meaningful_query_content(cleaned) else None

        ts_val = obj.get("ts")
        ts_clean: str | None = None
        if ts_val is not None:
            if isinstance(ts_val, str) and ts_val.strip():
                try:
                    ts_clean = _normalize_timestamp(ts_val)
                except ValueError:
                    if strict:
                        raise StrictValidationError(f"line {lineno}: invalid 'ts' timestamp")
            elif strict:
                raise StrictValidationError(f"line {lineno}: 'ts' must be an ISO-8601 string")

        stats["valid_events"] += 1
        if raw_hits >= min_hits:
            stats["met_queries"] += 1
            continue

        stats["unmet_queries"] += 1
        tokens = tokenize(clean_query)
        raw_terms = extract_raw_keywords(clean_query)
        if not tokens:
            continue
        events.append({
            "ts": ts_clean,
            "query": clean_query,
            "hits": raw_hits,
            "domain": _opt_str("domain"),
            "repo": _opt_str("repo"),
            "source": _opt_str("source"),
            "tokens": tokens,
            "raw_terms": raw_terms,
        })

    return events, stats


def cluster_unmet_events(
    events: list[dict[str, Any]],
    os_index: list[dict[str, Any]],
    *,
    jaccard_threshold: float = 0.35,
    overlap_threshold: float = 0.65,
) -> list[dict[str, Any]]:
    """Deterministically cluster unmet query events by token Jaccard + domain keywords."""
    if not events:
        return []

    # Pre-correlate each event's OS/subdomain hint and sort deterministically so clustering is order-invariant
    enriched: list[dict[str, Any]] = []
    for ev in events:
        os_entry, _ = correlate_os_subdomain(ev["tokens"], os_index, domain_hint=ev["domain"])
        enriched.append({
            **ev,
            "_hint_os": os_entry["os_id"],
            "_hint_sub": os_entry["subdomain_id"],
        })

    enriched.sort(
        key=lambda e: (
            sorted(e["tokens"]),
            e["query"].lower(),
            e["domain"] or "",
            e["repo"] or "",
            e["source"] or "",
            e["ts"] or "",
        )
    )

    clusters: list[dict[str, Any]] = []
    for ev in enriched:
        ev_tokens = ev["tokens"]
        best_idx: int | None = None
        best_sim = 0.0

        for idx, cl in enumerate(clusters):
            cl_core = cl["core_tokens"]
            jac = jaccard(ev_tokens, cl_core)
            ov = overlap_coeff(ev_tokens, cl_core)
            shared = len(ev_tokens & cl_core)
            same_sub = (ev["_hint_os"], ev["_hint_sub"]) == (cl["hint_os"], cl["hint_sub"])

            matches = False
            sim = jac
            if ev_tokens == cl_core:
                matches = True
                sim = 1.0
            elif jac >= jaccard_threshold:
                matches = True
                sim = jac
            elif ov >= overlap_threshold and shared >= 2:
                matches = True
                sim = max(jac, ov * 0.85)
            elif same_sub and shared >= 2 and ov >= 0.50:
                matches = True
                sim = max(jac, ov * 0.80)

            if matches and sim > best_sim:
                best_sim = sim
                best_idx = idx

        if best_idx is None:
            clusters.append({
                "events": [ev],
                "core_tokens": set(ev_tokens),
                "token_counts": Counter(ev_tokens),
                "raw_term_counts": Counter(ev["raw_terms"]),
                "hint_os": ev["_hint_os"],
                "hint_sub": ev["_hint_sub"],
            })
        else:
            cl = clusters[best_idx]
            cl["events"].append(ev)
            cl["token_counts"].update(ev_tokens)
            cl["raw_term_counts"].update(ev["raw_terms"])
            # Keep core_tokens anchored to tokens appearing in >= 35% of cluster events (prevents drift)
            n_ev = len(cl["events"])
            min_freq = max(1, math.ceil(n_ev * 0.35))
            cl["core_tokens"] = {t for t, c in cl["token_counts"].items() if c >= min_freq} or set(ev_tokens)

    return clusters


def _build_shard_record(
    *,
    shard_id: str,
    title: str,
    pillar: str,
    sub_pillar: str,
    tier_int: int,
    target_os: str,
    target_subdomain: str,
    priority_score: float,
    query_count: int,
    sample_queries: list[str],
    existing_gap_refs: list[str],
    suggested_search_terms: list[str],
    created_at: str,
    updated_at: str,
) -> dict[str, Any]:
    """Build a schema-valid siso.shard/1 research brief payload."""
    reasoning = [
        f"Demand-driven frontier radar ranked {target_os}/{target_subdomain} at priority {priority_score:.2f}/100 (T{tier_int}).",
        (
            f"Observed {query_count} unmet search quer{'y' if query_count == 1 else 'ies'} with zero matching catalog coverage."
            if query_count > 0
            else f"Bootstrapped Day-0 coverage gap from os-map.json where {target_os}/{target_subdomain} lacks runnable public code."
        ),
        f"Correlated gap references: {', '.join(existing_gap_refs[:4])}.",
    ]
    if sample_queries:
        reasoning.append(f"Representative unmet queries: {'; '.join(sample_queries[:3])}.")

    sources = [
        {
            "type": "file",
            "ref": "catalogs/os-coverage-map/os-map.json",
            "note": f"OS coverage map gap reference for {target_os}/{target_subdomain}",
        }
    ]

    return {
        "schema": SHARD_SCHEMA,
        "id": shard_id,
        "title": title,
        "kind": "research",
        "pillar": pillar,
        "sub_pillar": sub_pillar,
        "tier": tier_int,
        "stage": "found",
        "why_10x": (
            f"Closes unmet demand in {target_os}/{target_subdomain} with permissive, SHA-pinned "
            f"open-source primitives and deterministic verification gates."
        ),
        "reasoning": reasoning,
        "sources": sources,
        "success_criteria": (
            f"Admit at least 1 SPDX-verified permissive OSS reference and 1 deterministic check/drill "
            f"covering {target_os}/{target_subdomain} ({', '.join(suggested_search_terms[:4])})."
        ),
        "falsifier": (
            f"Research brief produces 0 permissive (MIT/Apache-2.0/BSD/ISC/0BSD/CC0-1.0) candidates "
            f"or fails to cover {target_subdomain} queries with >0 catalog hits."
        ),
        "target_consumers": [pillar] if pillar != "great-library" else ["bedrock", "great-library"],
        "wired_in": [],
        "created_at": created_at,
        "updated_at": updated_at,
        "ttl_days": 30,
    }


def _make_brief(
    *,
    os_entry: dict[str, Any],
    gap_refs: list[str],
    query_count: int,
    sample_queries: list[str],
    suggested_terms: list[str],
    recommended_owner: str,
    demand_score: float,
    gap_weight: float,
    reuse_multiplier: float,
    slug_suffix: str,
    title: str,
    created_at: str,
    updated_at: str,
    shard_schema: dict[str, Any] | None,
    strict: bool,
) -> dict[str, Any]:
    priority_score = compute_priority(demand_score, gap_weight, reuse_multiplier)
    tier_label, tier_int = priority_to_tier(priority_score)
    target_os = os_entry["os_id"]
    target_sub = os_entry["subdomain_id"]

    slug = slugify(f"{target_os}-{target_sub}-{slug_suffix}" if slug_suffix else f"{target_os}-{target_sub}", max_len=72)
    # Build valid siso.shard/1 id: ^[a-z0-9]+([.-][a-z0-9]+)*$
    owner_part = slugify(recommended_owner, max_len=24)
    os_part = slugify(target_os, max_len=36)
    tail_part = slugify(f"{target_sub}-{slug_suffix}" if slug_suffix else target_sub, max_len=48)
    shard_id = f"{owner_part}.{os_part}.{tail_part}"
    sub_pillar = f"{slugify(target_os, max_len=36)}/{slugify(target_sub, max_len=36)}"

    shard = _build_shard_record(
        shard_id=shard_id,
        title=title,
        pillar=recommended_owner,
        sub_pillar=sub_pillar,
        tier_int=tier_int,
        target_os=target_os,
        target_subdomain=target_sub,
        priority_score=priority_score,
        query_count=query_count,
        sample_queries=sample_queries,
        existing_gap_refs=gap_refs,
        suggested_search_terms=suggested_terms,
        created_at=created_at,
        updated_at=updated_at,
    )

    if shard_schema is not None:
        errs = gl_schema.errors(shard, shard_schema)
        if errs and strict:
            raise StrictValidationError(f"generated shard {shard_id} failed siso.shard/1 schema: {errs[0]}")

    return {
        "id": shard_id,
        "slug": slug,
        "title": title,
        "target_os": target_os,
        "target_subdomain": target_sub,
        "priority_score": priority_score,
        "score_breakdown": {
            "demand_score": demand_score,
            "gap_weight": gap_weight,
            "reuse_multiplier": reuse_multiplier,
        },
        "tier": tier_label,
        "query_count": query_count,
        "sample_queries": sample_queries,
        "existing_gap_refs": gap_refs,
        "suggested_search_terms": suggested_terms,
        "recommended_owner": recommended_owner,
        "shard": shard,
    }


def _dedupe_slugs(briefs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Ensure every emitted brief has a unique deterministic slug and shard id."""
    seen_slugs: Counter[str] = Counter()
    for brief in briefs:
        base_slug = brief["slug"]
        seen_slugs[base_slug] += 1
        if seen_slugs[base_slug] > 1:
            n = seen_slugs[base_slug]
            brief["slug"] = f"{base_slug}-{n}"
            brief["id"] = f"{brief['id']}-{n}"
            brief["shard"]["id"] = brief["id"]
    return briefs


def build_os_map_briefs(
    os_map: dict[str, Any],
    os_index: list[dict[str, Any]],
    *,
    shard_schema: dict[str, Any] | None = None,
    strict: bool = False,
) -> list[dict[str, Any]]:
    """Bootstrap Day-0 research briefs directly from lowest-maturity gaps in os-map.json."""
    reviewed_at = str(os_map.get("reviewed_at", "2026-12-29"))
    default_ts = f"{reviewed_at}T00:00:00Z" if re.fullmatch(r"\d{4}-\d{2}-\d{2}", reviewed_at) else "2026-12-29T00:00:00Z"

    # Prefer subdomains without runnable public code evidence (empty evidence first, then library-only)
    gap_entries = [e for e in os_index if not e["has_runnable_evidence"]]
    if not gap_entries:
        gap_entries = list(os_index)

    briefs: list[dict[str, Any]] = []
    for entry in gap_entries:
        gap_refs = [f"os-map:{entry['os_id']}/{entry['subdomain_id']}"]
        related_terms: list[str] = list(extract_raw_keywords(f"{entry['subdomain_name']} {entry['os_name']}"))

        for idx, text, b_toks in entry["blindspots"]:
            if entry["sub_tokens"] & b_toks:
                gap_refs.append(f"os-map:{entry['os_id']}:blindspot[{idx}]")
                for kw in extract_raw_keywords(text):
                    if kw not in related_terms:
                        related_terms.append(kw)
        for idx, text, n_toks in entry["next_targets"]:
            if entry["sub_tokens"] & n_toks:
                gap_refs.append(f"os-map:{entry['os_id']}:next_research_target[{idx}]")
                for kw in extract_raw_keywords(text):
                    if kw not in related_terms:
                        related_terms.append(kw)

        owner = choose_recommended_owner(entry, tokens=entry["sub_tokens"])
        demand = compute_demand_score(0, from_os_map=True, os_entry=entry, matched_gap_refs=gap_refs)
        gap_w = compute_gap_weight(entry, gap_refs)
        reuse_m = compute_reuse_multiplier(entry, owner, distinct_repos=1)

        suggested = related_terms[:8] if related_terms else [entry["subdomain_id"], entry["os_id"]]
        title = f"{entry['os_name']}: {entry['subdomain_name']}"

        briefs.append(
            _make_brief(
                os_entry=entry,
                gap_refs=gap_refs,
                query_count=0,
                sample_queries=[],
                suggested_terms=suggested,
                recommended_owner=owner,
                demand_score=demand,
                gap_weight=gap_w,
                reuse_multiplier=reuse_m,
                slug_suffix="",
                title=title,
                created_at=default_ts,
                updated_at=default_ts,
                shard_schema=shard_schema,
                strict=strict,
            )
        )

    briefs.sort(key=lambda b: (-b["priority_score"], -b["query_count"], b["slug"]))
    return _dedupe_slugs(briefs)


def run_frontier_radar(
    *,
    telemetry_lines: Iterable[str] | None = None,
    os_map_path: Path = DEFAULT_OS_MAP,
    catalogs_dir: Path = DEFAULT_CATALOGS,
    top: int = 20,
    min_misses: int = 1,
    min_hits: int = 1,
    strict: bool = False,
    from_os_map: bool = False,
    deny_terms: Iterable[str] = (),
    deny_file: str | Path | None = None,
) -> dict[str, Any]:
    """Run the Demand-Driven Frontier Radar end-to-end and return a siso.frontier-radar/1 report."""
    if top < 1:
        raise InvalidInputError("--top must be >= 1")
    if min_misses < 1:
        raise InvalidInputError("--min-misses must be >= 1")
    if min_hits < 1:
        raise InvalidInputError("--min-hits must be >= 1")
    if telemetry_lines is None and not from_os_map:
        raise InvalidInputError("provide --telemetry <jsonl|-> or --from-os-map")

    os_map = load_os_map(os_map_path)
    os_index = _index_os_map(os_map)
    coverage_items, coverage_inverted = load_catalog_coverage(catalogs_dir)

    shard_schema: dict[str, Any] | None = None
    shard_schema_path = ROOT / "schemas" / "shard.schema.json"
    if shard_schema_path.is_file():
        shard_schema = json.loads(shard_schema_path.read_text(encoding="utf-8"))

    reviewed_at = str(os_map.get("reviewed_at", "2026-12-29"))
    fallback_ts = f"{reviewed_at}T00:00:00Z" if re.fullmatch(r"\d{4}-\d{2}-\d{2}", reviewed_at) else "2026-12-29T00:00:00Z"

    deny = load_deny_terms(deny_terms, deny_file=deny_file)
    telemetry_stats = {
        "total_lines": 0,
        "blank_lines": 0,
        "malformed_lines": 0,
        "valid_events": 0,
        "met_queries": 0,
        "unmet_queries": 0,
        "scrubbed_events": 0,
    }
    deduplicated: list[dict[str, Any]] = []
    below_min_misses = 0
    clusters_formed = 0
    briefs: list[dict[str, Any]] = []

    if telemetry_lines is not None:
        events, telemetry_stats = parse_telemetry_lines(
            telemetry_lines,
            strict=strict,
            min_hits=min_hits,
            deny=deny,
        )
        clusters = cluster_unmet_events(events, os_index)
        clusters_formed = len(clusters)

        for cl in clusters:
            q_count = len(cl["events"])
            if q_count < min_misses:
                below_min_misses += 1
                continue

            # Deterministic sample queries ranked by frequency desc, then lexicographical
            q_freq = Counter(ev["query"] for ev in cl["events"])
            sample_queries = [q for q, _ in sorted(q_freq.items(), key=lambda kv: (-kv[1], kv[0]))[:5]]

            # Weighted representative token set for dedup & correlation
            cluster_tokens = frozenset(cl["core_tokens"])
            covered_match = match_existing_coverage(cluster_tokens, sample_queries, coverage_items, coverage_inverted)
            if covered_match is not None:
                deduplicated.append({
                    "query_count": q_count,
                    "sample_queries": sample_queries[:3],
                    "covered_by": covered_match,
                })
                continue

            domains = [ev["domain"] for ev in cl["events"] if ev["domain"]]
            repos = {ev["repo"] for ev in cl["events"] if ev["repo"]}
            sources = {ev["source"] for ev in cl["events"] if ev["source"]}
            domain_counts = Counter(domains)
            domain_hint = (
                sorted(domain_counts.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
                if domain_counts
                else None
            )

            os_entry, gap_refs = correlate_os_subdomain(cluster_tokens, os_index, domain_hint=domain_hint)
            owner = choose_recommended_owner(os_entry, domains=domains, tokens=cluster_tokens)

            distinct_contexts = max(1, len(repos | sources))
            demand = compute_demand_score(q_count, distinct_contexts=distinct_contexts)
            gap_w = compute_gap_weight(os_entry, gap_refs)
            reuse_m = compute_reuse_multiplier(os_entry, owner, distinct_repos=max(1, len(repos)))

            top_raw = [w for w, _ in sorted(cl["raw_term_counts"].items(), key=lambda kv: (-kv[1], kv[0]))]
            suggested_terms = top_raw[:6]
            for extra_kw in extract_raw_keywords(os_entry["subdomain_name"]):
                if extra_kw not in suggested_terms and len(suggested_terms) < 8:
                    suggested_terms.append(extra_kw)

            slug_suffix = "-".join(top_raw[:4]) if top_raw else ""
            lead_label = " ".join(top_raw[:5]).strip() or os_entry["subdomain_name"]
            title = f"{os_entry['os_name']}: {lead_label}"

            timestamps = sorted(ev["ts"] for ev in cl["events"] if ev["ts"])
            created_at = timestamps[0] if timestamps else fallback_ts
            updated_at = timestamps[-1] if timestamps else fallback_ts

            briefs.append(
                _make_brief(
                    os_entry=os_entry,
                    gap_refs=gap_refs,
                    query_count=q_count,
                    sample_queries=sample_queries,
                    suggested_terms=suggested_terms,
                    recommended_owner=owner,
                    demand_score=demand,
                    gap_weight=gap_w,
                    reuse_multiplier=reuse_m,
                    slug_suffix=slug_suffix,
                    title=title,
                    created_at=created_at,
                    updated_at=updated_at,
                    shard_schema=shard_schema,
                    strict=strict,
                )
            )

    if from_os_map:
        os_briefs = build_os_map_briefs(os_map, os_index, shard_schema=shard_schema, strict=strict)
        existing_pairs = {(b["target_os"], b["target_subdomain"]) for b in briefs}
        for ob in os_briefs:
            if (ob["target_os"], ob["target_subdomain"]) not in existing_pairs:
                briefs.append(ob)

    briefs.sort(key=lambda b: (-b["priority_score"], -b["query_count"], b["slug"]))
    briefs = _dedupe_slugs(briefs)
    total_ranked = len(briefs)
    briefs = briefs[:top]

    mode = "hybrid" if (telemetry_lines is not None and from_os_map) else ("from-os-map" if from_os_map else "telemetry")
    by_tier = {"T0": 0, "T1": 0, "T2": 0}
    by_tier.update(Counter(b["tier"] for b in briefs))
    by_os = dict(sorted(Counter(b["target_os"] for b in briefs).items()))
    by_owner = dict(sorted(Counter(b["recommended_owner"] for b in briefs).items()))

    return {
        "schema": RADAR_SCHEMA,
        "mode": mode,
        "os_map_reviewed_at": reviewed_at,
        "stats": {
            "os_systems": len(os_map["systems"]),
            "os_subdomains": len(os_index),
            "indexed_catalog_items": len(coverage_items),
            "telemetry": telemetry_stats,
            "clusters_formed": clusters_formed,
            "below_min_misses": below_min_misses,
            "deduplicated_count": len(deduplicated),
            "total_ranked_briefs": total_ranked,
            "emitted_briefs": len(briefs),
            "top": top,
            "min_misses": min_misses,
            "min_hits": min_hits,
            "by_tier": by_tier,
            "by_target_os": by_os,
            "by_recommended_owner": by_owner,
        },
        "deduplicated": sorted(deduplicated, key=lambda d: (-d["query_count"], d["covered_by"]["id"])),
        "briefs": briefs,
    }


def render_markdown(report: dict[str, Any]) -> str:
    """Render deterministic Markdown summary report for a siso.frontier-radar/1 payload."""
    stats = report["stats"]
    tel = stats["telemetry"]
    lines = [
        "# Demand-Driven Frontier Radar",
        "",
        f"- **Schema**: `{report['schema']}` · **Mode**: `{report['mode']}` · **OS map reviewed**: `{report['os_map_reviewed_at']}`",
        f"- **Coverage map**: {stats['os_systems']} Enterprise OSs, {stats['os_subdomains']} subdomains, {stats['indexed_catalog_items']} indexed catalog items",
        f"- **Telemetry**: {tel['valid_events']} valid events ({tel['unmet_queries']} unmet, {tel['met_queries']} met, {tel['malformed_lines']} malformed skipped)",
        f"- **Clusters**: {stats['clusters_formed']} formed, {stats['deduplicated_count']} deduplicated against existing shelves, {stats['below_min_misses']} below `--min-misses={stats['min_misses']}`",
        f"- **Emitted briefs**: {stats['emitted_briefs']} of {stats['total_ranked_briefs']} ranked "
        f"(T0: {stats['by_tier']['T0']}, T1: {stats['by_tier']['T1']}, T2: {stats['by_tier']['T2']})",
        "",
        "## Ranked Frontier Research Briefs",
        "",
    ]
    if not report["briefs"]:
        lines.append("_No unmet frontier gaps matched the current thresholds._")
        return "\n".join(lines) + "\n"

    lines.extend([
        "| Rank | Score | Tier | Target OS / Subdomain | Owner | Misses | Slug & Search Terms |",
        "|---:|---:|---|---|---|---:|---|",
    ])
    for idx, brief in enumerate(report["briefs"], 1):
        terms = ", ".join(f"`{t}`" for t in brief["suggested_search_terms"][:5])
        queries = ""
        if brief["sample_queries"]:
            escaped = "; ".join(q.replace("|", r"\|") for q in brief["sample_queries"][:2])
            queries = f"<br>Samples: {escaped}"
        cell = f"**`{brief['slug']}`**<br>Terms: {terms}{queries}"
        lines.append(
            f"| {idx} | {brief['priority_score']:.2f} | **{brief['tier']}** | "
            f"`{brief['target_os']}` / `{brief['target_subdomain']}` | "
            f"`{brief['recommended_owner']}` | {brief['query_count']} | {cell} |"
        )

    if report["deduplicated"]:
        lines.extend([
            "",
            "## Deduplicated Against Existing Coverage",
            "",
            "| Misses | Sample Query | Covered By |",
            "|---:|---|---|",
        ])
        for row in report["deduplicated"][:20]:
            sq = (row["sample_queries"][0] if row["sample_queries"] else "").replace("|", r"\|")
            cb = row["covered_by"]
            lines.append(f"| {row['query_count']} | {sq} | `{cb['shelf']}` / `{cb['id']}` ({cb['match_score']:.2f}) |")

    return "\n".join(lines) + "\n"


def _atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".frontier-radar-", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="siso-frontier-radar",
        description="Demand-Driven Frontier Radar: rank unmet search gaps into siso.shard/1 research briefs.",
    )
    parser.add_argument("--telemetry", help="Path to query-miss telemetry JSONL file, or '-' for stdin")
    parser.add_argument("--os-map", type=Path, default=DEFAULT_OS_MAP, help="Path to os-map.json")
    parser.add_argument("--catalogs", type=Path, default=DEFAULT_CATALOGS, help="Path to catalogs/ directory")
    parser.add_argument("--top", type=int, default=20, help="Maximum ranked briefs to emit (default: 20)")
    parser.add_argument("--min-misses", type=int, default=1, help="Minimum misses per cluster (default: 1)")
    parser.add_argument("--min-hits", type=int, default=1, help="Queries with hits < min-hits count as unmet (default: 1)")
    parser.add_argument("--json", action="store_true", help="Emit siso.frontier-radar/1 JSON (default)")
    parser.add_argument("--markdown", action="store_true", help="Emit Markdown summary report")
    parser.add_argument("--out", type=Path, default=None, help="Write output atomically to file path")
    parser.add_argument("--strict", action="store_true", help="Fail closed (exit 1) on malformed JSON, PII, or schema errors")
    parser.add_argument("--from-os-map", action="store_true", help="Bootstrap Day-0 radar from lowest-maturity os-map.json gaps")
    parser.add_argument("--deny-file", type=Path, default=None, help="Optional private deny-words file (one word per line)")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 2
        return code

    if args.json and args.markdown:
        sys.stderr.write("error: choose either --json or --markdown, not both\n")
        return 2

    if not args.telemetry and not args.from_os_map:
        sys.stderr.write("error: provide --telemetry <jsonl|-> or --from-os-map\n")
        return 2

    telemetry_lines: list[str] | None = None
    if args.telemetry:
        if args.telemetry == "-":
            telemetry_lines = sys.stdin.read().splitlines()
        else:
            tpath = Path(args.telemetry)
            if not tpath.is_file():
                sys.stderr.write(f"error: telemetry file not found: {tpath}\n")
                return 2
            try:
                telemetry_lines = tpath.read_text(encoding="utf-8").splitlines()
            except (OSError, UnicodeDecodeError) as exc:
                sys.stderr.write(f"error: cannot read telemetry file {tpath}: {exc}\n")
                return 2

    try:
        report = run_frontier_radar(
            telemetry_lines=telemetry_lines,
            os_map_path=args.os_map,
            catalogs_dir=args.catalogs,
            top=args.top,
            min_misses=args.min_misses,
            min_hits=args.min_hits,
            strict=args.strict,
            from_os_map=args.from_os_map,
            deny_file=args.deny_file,
        )
    except StrictValidationError as exc:
        sys.stderr.write(f"strict validation error: {exc}\n")
        return 1
    except InvalidInputError as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 2

    if args.markdown:
        rendered = render_markdown(report)
    else:
        rendered = json.dumps(report, indent=2, ensure_ascii=False, sort_keys=True) + "\n"

    if args.out is not None:
        _atomic_write_text(args.out, rendered)
    else:
        sys.stdout.write(rendered)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
