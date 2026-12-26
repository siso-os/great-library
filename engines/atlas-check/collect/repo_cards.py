"""Every GitHub repo card held in local domain stores as a work: name, stars, language, created and pushed dates.
Read-only.

  python3 engines/atlas-check/collect/repo_cards.py [--cards-db PATH] [--people-db PATH] [--atlas-home PATH] [--full]

A repo is joined to its owner only where an id proves who that is: the owner's login is a GitHub id people_v2 or
github_orgs already gave to a person or an org (and so is in the Atlas). Other owners stay a login on the repo
(x.owner), because a bare login does not say whether it is a person or a company.

Incremental and sequential-read friendly for stores on slow or shared storage:
- When both databases, the github_orgs atoms and this code are as the last clean run left them (atoms.Inputs), the last
  atoms stay and nothing else is read.
- Otherwise each store is read from a copy made with one sequential read (atoms.store), each table front to back
  (NOT INDEXED), with deterministic full_name, rowid ordering.
- Each repo's new atoms are compared with its atoms in the last file, read alongside (both in full_name order), so the
  log says how many repos changed, arrived or left; when none did, the last file stays as it was.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from itertools import groupby
from pathlib import Path

ENGINE_ROOT = Path(__file__).resolve().parents[1]
if str(ENGINE_ROOT) not in sys.path:
    sys.path.insert(0, str(ENGINE_ROOT))
from atoms import ATOMS, STAGE, Inputs, Writer, default_domains_dir, ent, read_atoms, store  # noqa: E402
from collect.books import default_people_db  # noqa: E402


def default_cards_db() -> Path:
    env = os.environ.get("ATLAS_CARDS_DB")
    if env:
        return Path(env).expanduser()
    return default_domains_dir() / "github" / "identity" / "identity.sqlite"


CARDS = default_cards_db()
PEOPLE = default_people_db()
FULL = re.compile(r"[\w.-]+/[\w.-]+", re.ASCII)


def known_logins(*, people_db: Path | None = None, atoms_dir: Path | None = None, stage_dir: Path | None = None):
    """(GitHub login -> (type, name, ids) for owners the Atlas already holds, how people_v2 was read). Two front-to-back
    scans joined in memory. A login two people hold goes to the first by person rowid, then by value, keeping joins
    deterministic across SQLite versions."""
    best = {}
    people_path = Path(people_db) if people_db is not None else default_people_db()
    if people_path.exists():
        with store(people_path, stage_dir=stage_dir) as (pv, how):
            people = {
                pid: (rowid, name, kind)
                for rowid, pid, name, kind in pv.execute(
                    "SELECT rowid, person_id, name, kind FROM person NOT INDEXED WHERE state IN ('linked', 'tracked')"
                )
            }
            for pid, value in pv.execute(
                "SELECT person_id, value FROM external_ids NOT INDEXED WHERE platform = 'github_login'"
            ):
                p = people.get(pid)
                login = (value or "").strip().lstrip("@").lower()
                if p is None or not re.fullmatch(r"[\w-]+", login, re.ASCII):
                    continue
                rank = (p[0], value)
                if login not in best or rank < best[login][0]:
                    best[login] = (rank, pid, p[1], p[2])
    else:
        how = f"{people_path.name} absent"
    out = {
        login: ("org" if kind == "organisation" else "person", name, {"people_v2": pid, "github": login})
        for login, (_, pid, name, kind) in best.items()
    }
    base_atoms = Path(atoms_dir) if atoms_dir is not None else ATOMS
    gh = base_atoms / "github_orgs.jsonl"
    if gh.exists():
        for a in read_atoms(gh):
            for e in (a["s"], a["o"]):
                login = (e.get("ids") or {}).get("github", "")
                if login and "/" not in login and e["type"] in ("person", "org"):
                    out.setdefault(login.lower(), (e["type"], e["name"], {"github": login.lower()}))
    return out, how


def cards(db):
    """Every card in full_name order, ties by rowid (the order the full_name index gives), read front to back."""
    return db.execute(
        "SELECT full_name, stars, language, created_at, pushed_at, description, topics_json, archived, fork "
        "FROM repo_card NOT INDEXED ORDER BY full_name, rowid"
    )


class Last:
    """The last atoms file, read alongside the new atoms (both in full_name order): which repos changed, arrived, went.
    `ok` is False when there is no last file or a line in it is not a repo atom in order; then nothing is compared."""

    def __init__(self, path):
        path = Path(path)
        self.f = open(path, encoding="utf-8") if path.exists() else None
        self.had = self.ok = self.f is not None
        self.changed = self.new = self.gone = 0
        self.groups = self._groups()
        self.cur = next(self.groups, None)

    def _groups(self):
        prev = None
        for name, lines in groupby(self.f or (), key=self._name):
            if name is None or (prev is not None and name <= prev):
                self.ok = False
                return
            prev = name
            yield name, [line.rstrip("\n") for line in lines]

    @staticmethod
    def _name(line):
        try:
            return json.loads(line)["s"]["name"]
        except (ValueError, KeyError, TypeError):
            return None

    def see(self, name, lines):
        """The new atoms of one repo, as written (lines without the newline)."""
        while self.ok and self.cur is not None and self.cur[0] < name:
            self.gone += 1
            self.cur = next(self.groups, None)
        if self.ok and self.cur is not None and self.cur[0] == name:
            self.changed += self.cur[1] != lines
            self.cur = next(self.groups, None)
        else:
            self.new += 1

    def finish(self):
        """True when every repo's atoms are what the last file holds, line for line."""
        while self.ok and self.cur is not None:
            self.gone += 1
            self.cur = next(self.groups, None)
        if self.f:
            self.f.close()
        return self.ok and not (self.changed or self.new or self.gone)

    def summary(self):
        if not self.ok:
            return "last file unreadable, not compared" if self.had else "no last file"
        return f"vs the last file {self.changed} changed, {self.new} new, {self.gone} gone"


def main(argv=None):
    ap = argparse.ArgumentParser(description="GitHub repo cards from local SQLite store as Atlas atoms (read-only).")
    ap.add_argument("--cards-db", type=Path, default=None, help="Path to identity.sqlite (or ATLAS_CARDS_DB)")
    ap.add_argument("--people-db", type=Path, default=None, help="Path to people_v2.sqlite (or ATLAS_PEOPLE_DB)")
    ap.add_argument("--atlas-home", type=Path, default=None, help="Atlas home directory (or ATLAS_HOME)")
    ap.add_argument("--full", action="store_true", help="collect even when nothing it reads has changed")
    a = ap.parse_args(argv)
    cards_db = a.cards_db or default_cards_db()
    people_db = a.people_db or default_people_db()
    atoms_dir = (a.atlas_home / "atoms") if a.atlas_home is not None else ATOMS
    stage_dir = (a.atlas_home / "stage") if a.atlas_home is not None else STAGE
    t0 = time.monotonic()
    inputs = Inputs(
        "repo_cards",
        [cards_db, people_db, atoms_dir / "github_orgs.jsonl"],
        code=[__file__],
        atoms_dir=atoms_dir,
    )
    last = None if a.full else inputs.unchanged()
    if last:
        print(
            f"repo_cards: {last['repos']} repos, {last['joined']} joined to a known owner, {last['atoms']} atoms; "
            f"inputs unchanged since {last['at']}, kept in {time.monotonic() - t0:.1f}s -> {inputs.atoms}"
        )
        return 0
    owners, read = known_logins(people_db=people_db, atoms_dir=atoms_dir, stage_dir=stage_dir)
    repo = ent("topic", "work:repo")
    n = joined = 0
    before = Last(inputs.atoms)
    with store(cards_db, stage_dir=stage_dir) as (db, how), Writer("repo_cards", reset=True, atoms_dir=atoms_dir) as w:
        for full, rows in groupby(cards(db), key=lambda r: r[0]):
            if not full or not FULL.fullmatch(full):
                continue
            lines = []
            for _, stars, lang, created, pushed, desc, topics, archived, fork in rows:
                key = full.lower()
                url = f"https://github.com/{key}"
                wk = ent("work", full, github=key, url=url)
                try:
                    tags = json.loads(topics or "[]")[:8]
                except ValueError:
                    tags = []
                x = {
                    "stars": stars,
                    "language": lang,
                    "pushed": (pushed or "")[:10] or None,
                    "description": (desc or "")[:200] or None,
                    "topics": tags or None,
                    "archived": bool(archived) or None,
                    "fork": bool(fork) or None,
                    "owner": key.split("/")[0],
                }
                lines.append(
                    w.add(
                        wk,
                        "kind_of",
                        repo,
                        url,
                        at=(created or "")[:10] or None,
                        **{k: v for k, v in x.items() if v is not None},
                    )
                )
                n += 1
                o = owners.get(key.split("/")[0])
                if o:
                    lines.append(w.add(wk, "owned_by", ent(o[0], o[1], **o[2]), url, conf=0.95))
                    joined += 1
            before.see(full, lines)
        if before.finish():
            w.discard()  # every repo as it was: keep the last file, untouched
    inputs.save(repos=n, joined=joined, atoms=w.n, changed=before.changed, new=before.new, gone=before.gone)
    print(
        f"repo_cards: {n} repos, {joined} joined to a known owner, {w.n} atoms; {before.summary()}"
        f"{', last file kept' if w.kept else ''} in {time.monotonic() - t0:.0f}s ({read}; {how}) -> {w.path}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
