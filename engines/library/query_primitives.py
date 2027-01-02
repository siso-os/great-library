"""Reusable knowledge-query & cross-index discovery primitives ported from Bedrock.

Absorbs the high-signal, zero-dependency primitives from Bedrock's retired `kb` and
`knowledge` packages without copying Bedrock-local vault/radar glue:
- Software-domain stemming, synonym canonicalization, and phrasal pairing (`packages/kb/words.ts`)
- IDF-weighted query coverage and honest known-vs-gap scoring (`packages/kb/ask.ts`)
- Tied-vs-loose open-question relevance gating (`packages/kb/open.ts`)
- Live `superseded_by` successor chasing and token-budgeted brief formatting (`packages/knowledge/query.ts`)
"""
from __future__ import annotations

import collections
import math
import re
from pathlib import Path
from typing import Any

# Stop words that carry no topic in a software engineering query (from packages/kb/words.ts).
FILLER = frozenset(
    (
        "a about actually after again all already also am an and another any anyone anything are as ask at avoid away "
        "be because been before being best better between big both but by can come correct could did do does doing done "
        "each else ever every find for from get give go going good got had handle happen has have he help her here him "
        "his how i if in into is it its just keep kind know let like long look lot made make many may me might more "
        "most much must my need never new no not now of off ok on once one only or other our out over own pick please "
        "put really right same say see set should show so some someone something still stop such take tell than that "
        "the their them then there these they thing think this those to too true try two under up us use used using "
        "very want was way we well were what when where whether which while who why will with without work worse would "
        "yes yet you your"
    ).split()
)

# Software synonym equivalence classes (each group maps to the stemmed head word).
SYNONYM_GROUPS: tuple[str, ...] = (
    "flaky flake flakiness intermittent randomly",
    "postgres postgresql pg",
    "typescript ts",
    "javascript js",
    "pr prs",
    "price money currency cent",
    "idempotent idempotency",
    "monolith microservice",
    "timeout deadline",
    "permission authorization authorisation",
    "login logout signin signout signup auth authentication",
    "judge grader grade evaluator",
    "invalid illegal bad",
    "impossible unrepresentable",
    "cost expensive spend bill",
    "licence license",
    "colour color",
    "delete remove",
    "fast quick speed",
    "slow latency",
    "doc documentation",
    "screen page",
    "agent subagent",
    "secure security safe",
    "kubernetes k8s",
    "secret credential",
    "verify proof prove",
)

PAIRED_WORDS: tuple[str, ...] = (
    "login",
    "logout",
    "signin",
    "signout",
    "signup",
    "setup",
    "backup",
    "rollback",
    "rollout",
    "timeout",
    "shutdown",
    "startup",
    "cleanup",
    "lookup",
    "fallback",
    "handover",
)

_SUFFIX_CUT_RE = re.compile(r"^(?:(.{3,})(?:ing|ed)|(.{4,})ion)$")
_DOUBLE_CONSONANT_RE = re.compile(r"([^aeiouls])\1$")
_PAIRED_SPLIT_RE = re.compile(r"^(.+)(in|out|up|down|back|over)$")

# Thresholds ported from packages/kb/ask.ts and packages/kb/open.ts.
KNOWN_COVERAGE_THRESHOLD = 0.55
TIED_GQ_MIN_COVER = 0.22
LOOSE_GQ_MIN_COVER = 0.34


def stem(word: str) -> str:
    """One spelling per software word: caching, cached, and cache normalize identically."""
    w = word.lower()
    if len(w) > 4 and w.endswith("ies"):
        w = w[:-3] + "y"
    elif len(w) > 3 and w.endswith("s") and not w.endswith(("ss", "us", "is")):
        w = w[:-1]
    if len(w) > 5 and w.endswith("ly"):
        w = w[:-2]
    m = _SUFFIX_CUT_RE.match(w)
    if m:
        cut = m.group(1) or m.group(2)
        if cut and re.search(r"[aeiouy]", cut):
            w = _DOUBLE_CONSONANT_RE.sub(r"\1", cut)
    return w[:-1] if len(w) > 3 and w.endswith("e") else w


_ALIAS_MAP: dict[str, str] = {}
for _group in SYNONYM_GROUPS:
    _stemmed = [stem(tok) for tok in _group.split()]
    _head = _stemmed[0]
    for _tok in _stemmed:
        _ALIAS_MAP[_tok] = _head

_CANON_CACHE: dict[str, str] = {}


def canon(word: str) -> str:
    """Canonical stemmed/synonym token for comparison."""
    key = word.lower()
    hit = _CANON_CACHE.get(key)
    if hit is not None:
        return hit
    st = stem(key)
    res = _ALIAS_MAP.get(st, st)
    _CANON_CACHE[key] = res
    return res


_PAIRS: dict[tuple[str, str], str] = {}
_PAIR_SECONDS: set[str] = set()
for _one in PAIRED_WORDS:
    _m = _PAIRED_SPLIT_RE.match(_one)
    if _m:
        _first, _second = stem(_m.group(1)), _m.group(2)
        _PAIRS[(_first, _second)] = _one
        _PAIR_SECONDS.add(_second)


def _pair_tokens(first: str, second: str) -> str | None:
    if second not in _PAIR_SECONDS or first.endswith("s"):
        return None
    return _PAIRS.get((stem(first), second))


def spoken(text: str) -> list[str]:
    """Extract topic-bearing spoken words with phrasal pairing ('logged out' -> 'logout')."""
    raw = re.findall(r"[a-z0-9]{2,}", str(text).lower())
    out: list[str] = []
    n = len(raw)
    for i, w in enumerate(raw):
        nxt = raw[i + 1] if i + 1 < n else ""
        paired = _pair_tokens(w, nxt)
        if paired is not None:
            out.append(paired)
            continue
        prev = raw[i - 1] if i > 0 else ""
        if prev and _pair_tokens(prev, w) is not None:
            continue
        if w in FILLER or (w.endswith("s") and w[:-1] in FILLER):
            continue
        out.append(w)
    return out


def canonical_words(text: str) -> list[str]:
    """Canonical software-domain tokens for text."""
    return [canon(w) for w in spoken(text)]


def estimate_tokens(text: str) -> int:
    """Fast deterministic token count estimate (4 chars/token, ceil)."""
    return math.ceil(len(text) / 4)


def idf_weight(term: str, doc_freq: dict[str, int], total_docs: int) -> float:
    return math.log(1.0 + max(1, total_docs) / (doc_freq.get(term, 0) + 0.5))


def idf_coverage(
    query_terms: list[str],
    doc_terms: set[str],
    doc_freq: dict[str, int],
    total_docs: int,
) -> float:
    """Share of query IDF weight present in doc_terms (0.0 to 1.0)."""
    unique_q = list(dict.fromkeys(query_terms))
    if not unique_q:
        return 0.0
    total_w = sum(idf_weight(t, doc_freq, total_docs) for t in unique_q)
    if total_w <= 0.0:
        return 0.0
    hit_w = sum(idf_weight(t, doc_freq, total_docs) for t in unique_q if t in doc_terms)
    return hit_w / total_w


WORLD_GRAPH_SHELVES = frozenset(
    {
        "world-graph",
        "sit-on-top-atlas",
        "vertical-atlas",
        "os-coverage-map",
        "declassified",
    }
)

SHELF_TO_PILLAR_HINT: dict[str, str] = {
    "architecture-patterns": "architecture",
    "merge-vcs": "architecture",
    "ast-gates": "bedrock",
    "formal-verif": "bedrock",
    "dst-ci-sandbox": "bedrock",
    "security-os": "bedrock",
    "observability-sre-os": "bedrock",
    "ui-hub": "ui-hub",
    "game-studio": "ui-hub",
    "people-graph": "great-library",
    "world-graph": "great-library",
    "sit-on-top-atlas": "great-library",
    "books": "great-library",
    "software-hub": "great-library",
    "declassified": "great-library",
    "frontier-labs": "agent-os",
    "frontier-patterns": "agent-os",
    "vertical-atlas": "agency-os",
    "finops-money-os": "agency-os",
    "compliance-privacy-os": "platform",
    "identity-auth-os": "platform",
    "os-coverage-map": "platform",
    "rust-db-media": "platform",
}


def shelf_of_where(where: str) -> str | None:
    path = where.partition("#")[0]
    parts = path.split("/")
    if len(parts) >= 2 and parts[0] == "catalogs":
        return parts[1]
    return None


def classify_index_group(where: str) -> str:
    """Route a Great Library record into one of four discovery indices."""
    path, _, item_id = where.partition("#")
    shelf = shelf_of_where(where)
    if shelf == "god-questions":
        return "god_questions"
    if shelf == "people-graph" or "-thinker-" in item_id:
        return "people_graph"
    if shelf in WORLD_GRAPH_SHELVES:
        return "world_graph"
    return "oss_catalogs"


def resolve_live_successor(
    rec: dict[str, Any],
    by_id: dict[str, dict[str, Any]],
    *,
    allowed_statuses: set[str],
    max_hops: int = 5,
) -> tuple[dict[str, Any], str]:
    """Chase `resolution.superseded_by` to a live record (ported from packages/knowledge/query.ts)."""
    current = rec
    visited = {str(current.get("id", ""))}
    for _ in range(max_hops):
        if str(current.get("status", "")) in allowed_statuses:
            return current, ("match" if current is rec else "successor")
        res = current.get("resolution")
        nxt_id = res.get("superseded_by") if isinstance(res, dict) else None
        if not isinstance(nxt_id, str) or not nxt_id.strip() or nxt_id in visited:
            break
        nxt = by_id.get(nxt_id.strip())
        if nxt is None:
            break
        visited.add(nxt_id.strip())
        current = nxt
    return current, ("match" if current is rec else "successor")


def rank_cross_index_questions(
    query: str,
    gq_doc: dict[str, Any],
    *,
    domain: str | None = None,
    pillar: str | None = None,
    pillar_hints: set[str] | None = None,
    shelf_hints: set[str] | None = None,
    limit: int = 3,
    include_testing: bool = False,
    compute_leverage_fn: Any = None,
) -> list[dict[str, Any]]:
    """Rank top relevant open God Questions for a cross-index query using IDF coverage + leverage.

    Applies the packages/kb/open.ts tied-vs-loose coverage gate so irrelevant queries never
    inject unrelated God Questions, and follows `superseded_by` links to live questions.
    """
    records = gq_doc.get("records", [])
    if not isinstance(records, list) or not records:
        return []

    allowed_statuses = {"open", "testing"} if include_testing else {"open"}
    by_id = {str(r.get("id", "")): r for r in records if isinstance(r, dict)}

    q_terms = list(dict.fromkeys(canonical_words(query)))
    raw_tokens = re.findall(r"[a-z0-9-]+", query.lower())
    explicit_ids = {t.upper() for t in raw_tokens if re.fullmatch(r"(?:crown-b\d{2}|gq-[a-z0-9-]+|mgq-\d{3,5})", t)}

    doc_tokens: list[tuple[dict[str, Any], set[str], set[str]]] = []
    df: dict[str, int] = collections.Counter()
    for rec in records:
        if not isinstance(rec, dict):
            continue
        q_set = set(canonical_words(f"{rec.get('title', '')} {rec.get('question', '')}"))
        full_text = " ".join(
            [
                str(rec.get("id", "")),
                str(rec.get("title", "")),
                str(rec.get("domain", "")),
                str(rec.get("pillar", "")),
                str(rec.get("bundle", "")),
                " ".join(str(t) for t in rec.get("tags", [])),
                str(rec.get("question", "")),
                str(rec.get("infinite_metric", "")),
                str(rec.get("falsifiable_test", "")),
            ]
        )
        full_set = set(canonical_words(full_text))
        doc_tokens.append((rec, q_set, full_set))
        for tok in full_set:
            df[tok] += 1

    total_docs = len(doc_tokens)
    domain_norm = domain.strip().lower() if domain else None
    pillar_norm = pillar.strip().lower() if pillar else None
    hints_pillars = {p.lower() for p in (pillar_hints or set())}
    hints_shelves = {s.lower() for s in (shelf_hints or set())}

    candidates: list[tuple[tuple[float, float, str], dict[str, Any]]] = []
    seen_out_ids: set[str] = set()

    for rec, q_set, full_set in doc_tokens:
        rec_id = str(rec.get("id", ""))
        rec_domain = str(rec.get("domain", "")).lower()
        rec_pillar = str(rec.get("pillar", "")).lower()
        rec_bundle = str(rec.get("bundle", "")).lower()
        rec_tags = {str(t).lower() for t in rec.get("tags", [])}

        if domain_norm and (
            domain_norm not in rec_domain and domain_norm not in rec_bundle and domain_norm not in rec_tags
        ):
            continue
        if pillar_norm and rec_pillar != pillar_norm:
            continue

        direct_id_match = rec_id.upper() in explicit_ids
        cover = 1.0 if direct_id_match else idf_coverage(q_terms, full_set, df, total_docs)
        shared_in_q = sum(1 for t in q_terms if t in q_set)
        shared_total = sum(1 for t in q_terms if t in full_set)

        tied = (
            direct_id_match
            or (domain_norm is not None)
            or (pillar_norm is not None)
            or (rec_pillar in hints_pillars)
            or bool(hints_shelves & rec_tags)
            or any(s in rec_domain for s in hints_shelves)
        )

        if q_terms and not direct_id_match:
            min_cover = TIED_GQ_MIN_COVER if tied else LOOSE_GQ_MIN_COVER
            min_shared = 1 if (tied or len(q_terms) <= 2) else 2
            if shared_total < min_shared or cover < min_cover:
                continue
        elif not q_terms and not (domain_norm or pillar_norm):
            continue

        # Follow superseded_by to a live open/testing question if matched record is retired/answered.
        live_rec, via = resolve_live_successor(rec, by_id, allowed_statuses=allowed_statuses)
        if str(live_rec.get("status", "")) not in allowed_statuses:
            continue
        live_id = str(live_rec.get("id", ""))

        if compute_leverage_fn is not None:
            lev_score, breakdown = compute_leverage_fn(live_rec, q_terms)
        else:
            lev_score = int(live_rec.get("problems_waiting", 0)) * 100
            breakdown = {"total": lev_score}

        relevance_score = round(
            (cover * 100.0)
            + (shared_in_q * 18.0)
            + (25.0 if tied else 0.0)
            + (50.0 if direct_id_match else 0.0)
            + min(float(lev_score), 200.0) * 0.25,
            3,
        )

        entry = {
            "id": live_id,
            "tier": live_rec.get("tier"),
            "pillar": live_rec.get("pillar"),
            "domain": live_rec.get("domain"),
            "status": live_rec.get("status"),
            "question": live_rec.get("question"),
            "falsifiable_test": live_rec.get("falsifiable_test"),
            "times_asked": live_rec.get("times_asked", 0),
            "problems_waiting": live_rec.get("problems_waiting", 0),
            "coverage": round(cover, 4),
            "leverage_score": lev_score,
            "relevance_score": relevance_score,
            "via": via,
            "matched_id": rec_id if via == "successor" else None,
            "score_breakdown": breakdown,
        }
        candidates.append(((-relevance_score, -float(lev_score), live_id), entry))

    candidates.sort(key=lambda item: item[0])
    out: list[dict[str, Any]] = []
    for _, entry in candidates:
        if entry["id"] in seen_out_ids:
            continue
        seen_out_ids.add(entry["id"])
        out.append(entry)
        if len(out) >= max(1, limit):
            break
    return out


def format_brief_budgeted(result: dict[str, Any], *, budget: int = 400) -> str:
    """Format a cross-index brief strictly bounded to <= `budget` estimated tokens.

    Ported from packages/knowledge/query.ts token-budgeted formatting and
    packages/kb/ask.ts honest known-vs-gap framing.
    """
    budget = max(60, int(budget))
    query = result.get("query", "")
    known = bool(result.get("known", False))
    top_cov = result.get("top_coverage", 0.0)
    by_index = result.get("by_index", {})
    gqs = result.get("god_questions", [])
    telemetry = result.get("telemetry_recorded")

    header = (
        f"KNOWN ({top_cov:.0%} coverage) — Great Library brief for: {query}"
        if known
        else f"GAP ({top_cov:.0%} coverage) — No single catalog entry clearly settles: {query}"
    )

    lines: list[str] = [header]

    def _try_add(line: str) -> bool:
        candidate = "\n".join([*lines, line]) + "\n"
        if estimate_tokens(candidate) <= budget:
            lines.append(line)
            return True
        return False

    sections = (
        ("OSS & Catalogs", by_index.get("oss_catalogs", [])),
        ("People Graph", by_index.get("people_graph", [])),
        ("World Graph", by_index.get("world_graph", [])),
    )
    for label, hits in sections:
        if not hits:
            continue
        if not _try_add(f"[{label}]"):
            break
        for h in hits[:3]:
            row = f"- {h['title']} ({h['where']})"
            if not _try_add(row):
                break

    if gqs:
        if _try_add("[Open God Questions]"):
            for q in gqs[:3]:
                via_note = f" [successor of {q['matched_id']}]" if q.get("via") == "successor" else ""
                q_line = f"- {q['id']} ({q['pillar']}/{q['domain']}, {q['status']}){via_note}: {q['question']}"
                if not _try_add(q_line):
                    # Clip to remaining budget if at least one GQ should appear when space allows.
                    remaining_chars = max(0, budget * 4 - len("\n".join(lines)) - 8)
                    if remaining_chars >= 40:
                        lines.append(q_line[: remaining_chars - 3].rstrip() + "...")
                    break
                f_line = f"  Falsifier: {q['falsifiable_test']}"
                _try_add(f_line)

    if telemetry:
        _try_add(
            f"[Telemetry] recorded ask on {telemetry['id']} "
            f"(times_asked={telemetry['times_asked']}, problems_waiting={telemetry['problems_waiting']})"
        )

    rendered = "\n".join(lines) + "\n"
    if estimate_tokens(rendered) > budget:
        rendered = rendered[: max(1, budget * 4 - 4)].rstrip() + "...\n"
    return rendered
