"""One speaker -> one graph person. Every reader of claims (the index, the briefing, the queue, the atlas export) asks
this module, so a person is never split across two slugs.

The decisions live in git: graph/aliases.json maps a slug to the person it means.
  {"alex-rivera": {"to": "alex", "why": "..."}}          everywhere
  {"sam@example-podcast": {"to": "sam-chen", ...}}       only on that feed (a first name a host goes by)
Names originate from graph/people.jsonl and watchlist/links.json (name + aliases). Nothing here calls a model.

    Identity(repo).resolve("jordan-patel", feed="jpatel")          -> ("jpatel", "name")
    Identity(repo).resolve("unknown", feed="alex", roster=[...])   -> ("alex", "only speaker")  # one person in source
"""
from __future__ import annotations

import json
import os
import re
import unicodedata
from functools import lru_cache
from pathlib import Path


def default_repo() -> Path:
    env = os.environ.get("ATLAS_REPO")
    if env:
        return Path(env).expanduser()
    return Path.cwd()


# A slot, not a person: the distiller could not name the speaker.
PLACEHOLDER = re.compile(
    r"(?:guest-|channel-)?(?:unknown|unidentified|unnamed|anonymous|speaker|narrator|host|hosts|"
    r"audience|audience-member|interviewer|moderator|panel|panelist|panelists|guest|guests|presenter|"
    r"co-host|cohost|voice|voiceover|clip|caller|participant|attendee|questioner|other|multiple|"
    r"various|none|n-a|null|unknown-speaker|unknown-guest)(?:-\d+|-[a-z])?"
)


def fold(s) -> str:
    """'Elena Schäfer' / 'guest:Elena Schäfer' / 'elena-schäfer' -> 'elena-schafer'."""
    s = str(s or "").removeprefix("guest:").replace("’", "").replace("'", "")
    s = "".join(c for c in unicodedata.normalize("NFKD", s.casefold()) if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")


def placeholder(slug) -> bool:
    return not slug or bool(PLACEHOLDER.fullmatch(fold(slug)))


def _jl(p: Path):
    return [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()] if p.exists() else []


class Identity:
    def __init__(self, repo: Path | None = None):
        self.repo = Path(repo) if repo is not None else default_repo()
        p = self.repo / "graph" / "aliases.json"
        self.aliases = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
        self.people = {r["slug"]: r for r in _jl(self.repo / "graph" / "people.jsonl")}
        lp = self.repo / "watchlist" / "links.json"
        self.tracked = json.loads(lp.read_text(encoding="utf-8")) if lp.exists() else {}
        self.names = {}  # folded name or alias -> slug; tracked people win, then graph people
        for slug, person in self.people.items():
            for n in [person.get("name")] + (person.get("aliases") or []):
                if n and len(fold(n)) > 3:
                    self.names.setdefault(fold(n), slug)
        for slug, tracked in self.tracked.items():
            for n in [tracked.get("name")] + (tracked.get("aliases") or []):
                if n and len(fold(n)) > 3:
                    self.names[fold(n)] = slug
        for slug in list(self.people) + list(self.tracked):
            self.names[slug] = self.canon(slug)
        # feed names -> feed slug, so a queue row's channel label ("Alex - Example Show") finds its owner
        self.channels = {}
        for slug, tracked in self.tracked.items():
            for n in [tracked.get("name")] + (tracked.get("aliases") or []):
                if n:
                    self.channels[fold(n)] = slug

    def canon(self, slug, feed=None):
        """Follow graph/aliases.json: a feed-scoped row first, then the global chain."""
        s = str(slug or "")
        if not re.fullmatch(r"[a-z0-9-]+", s):
            s = fold(s)
        if feed:
            hit = self.aliases.get(f"{s}@{fold(feed)}") or self.aliases.get(f"{s}@{feed}")
            if hit:
                s = hit["to"]
        seen = set()
        while s in self.aliases and s not in seen:
            seen.add(s)
            s = self.aliases[s]["to"]
        return s

    def known(self, slug) -> bool:
        return slug in self.people or slug in self.tracked

    def by_name(self, name):
        """A display name -> a graph slug, or None."""
        f = fold(name)
        if not f:
            return None
        if f in self.aliases:
            return self.canon(f)
        if f in self.names:
            return self.canon(self.names[f])
        parts = f.split("-")
        if len(parts) >= 3 and all(len(x) == 1 for x in parts[1:-1]):  # Jordan W. Lee -> jordan-lee
            short = f"{parts[0]}-{parts[-1]}"
            if short in self.names:
                return self.canon(self.names[short])
        return None

    def resolve(self, speaker, feed=None, roster=None, named=None):
        """(slug, how) for one claim's speaker, or (None, "placeholder") when the source does not say who.
        roster: the source's meta.json speakers; named: the other speaker slugs on the same source's claims."""
        raw = speaker if isinstance(speaker, str) else (speaker[0] if isinstance(speaker, list) and speaker else "")
        if placeholder(raw):
            who = set()
            for sp in roster or []:
                if not isinstance(sp, dict):
                    continue
                s_, _ = self._named(sp.get("slug") or sp.get("name"), feed, roster=None)
                if s_ and not placeholder(s_):
                    who.add(s_)
            for n in named or []:
                if not placeholder(n):
                    s_, _ = self._named(n, feed, roster)
                    who.add(s_)
            if len(who) == 1:  # one person in the whole source: the unnamed lines are theirs
                return who.pop(), "only speaker"
            return None, "placeholder"
        return self._named(raw, feed, roster)

    @lru_cache(maxsize=200_000)
    def _cached(self, raw, feed, roster_names):
        s = fold(raw)
        scoped = self.aliases.get(f"{s}@{fold(feed)}") if feed else None
        if scoped:
            return self.canon(scoped["to"]), "alias"
        if s in self.aliases:
            return self.canon(s), "alias"
        if self.known(s):
            return self.canon(s), "slug"
        for rs, rn in roster_names:  # the roster spells the name out ("alex-rivera" -> "Alex Rivera")
            if rs == s and rn:
                hit = self.by_name(rn)
                if hit:
                    return hit, "name"
        hit = self.by_name(s)
        if hit:
            return hit, "name"
        if "-" not in s and feed:
            # A first name or surname alone ("sam", "rivera"): the one roster or host name that has it, else a person
            # known only on this feed. Two Sams on two feeds are never merged by name.
            pool = [rn for _, rn in roster_names if rn] + [
                self.people.get(feed, {}).get("name") or self.tracked.get(feed, {}).get("name") or ""
            ]
            hits = {fold(n) for n in pool if n and s in fold(n).split("-") and "-" in fold(n)}
            if len(hits) == 1:
                full = hits.pop()
                return self.by_name(full) or full, "name"
            return f"{s}--{fold(feed)}", "new first name"
        return s, "new"

    def _named(self, raw, feed=None, roster=None):
        rn = tuple((fold(sp.get("slug")), sp.get("name")) for sp in roster or [] if isinstance(sp, dict))
        return self._cached(str(raw), str(feed or ""), rn)

    def owner_of_channel(self, label):
        """'Alex - Example Show' (a queue row's channel) -> 'alex', when it is a tracked person's own channel."""
        f = fold(label)
        if f in self.channels:
            return self.channels[f]
        for slug, tracked in self.tracked.items():
            if f == slug or f.startswith(slug + "-") and fold(tracked.get("name", "")).split("-")[0] == slug:
                return slug
        return None


@lru_cache(maxsize=4)
def default(repo: str | None = None) -> Identity:
    return Identity(Path(repo) if repo is not None else default_repo())
