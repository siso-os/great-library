"""Check the operating-system map, the two OS shelves and planted faults in each rule."""
import copy
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "engines/library"))
import check  # noqa: E402
import library  # noqa: E402
import shards  # noqa: E402

SHELVES = ("security-os", "observability-sre-os")
HOMES = {"great-library", "bedrock", "agency-os", "agent-os"}
LABELS = ("unmapped", "mapped", "sourced", "partly in code", "code in every subdomain", "drilled")
COMMON = {"id", "type", "title", "domains", "link_check"}
FIELDS = {
    "standard": COMMON | {"year", "publisher", "url", "invariants"},
    "paper": COMMON | {"year", "publisher", "url", "invariants"},
    "author": COMMON | {"focus", "lesson", "publications"},
    "organisation": COMMON | {"url", "practices", "references"},
}


def read(path):
    return json.loads((ROOT / path).read_text())


def map_problems(doc, shard_ids):
    """Every subdomain has one home, every owner exists and maturity follows from the evidence."""
    found, systems = [], doc["systems"]
    ids = [s["id"] for s in systems]
    if len(ids) != 13 or len(set(ids)) != 13 or [s["number"] for s in systems] != list(range(1, 14)):
        found.append("expected 13 distinct systems in order")
    subdomains = [d["id"] for s in systems for d in s["subdomains"]]
    found += [f"{i} is listed twice" for i in sorted({i for i in subdomains if subdomains.count(i) > 1})]
    for system in systems:
        name, rows = system["id"], system["subdomains"]
        if set(system["adr0031_homes"]) != HOMES:
            found.append(f"{name} does not name the four ADR-0031 homes")
        for key in ("subdomains", "blindspots", "zero_token_compilation_targets", "next_research_targets"):
            if not system[key]:
                found.append(f"{name} has no {key}")
        found += [f"{d['id']} is owned by unknown {d['owner']}" for d in rows if d["owner"] not in ids]
        for path in (e for d in rows for e in d["evidence"]):
            repo, _, rest = path.partition(":")
            if repo == "great-library" and not (ROOT / rest).exists():
                found.append(f"{name} cites missing {rest}")
            elif repo != "great-library" and repo not in doc["evidence_revisions"]:
                found.append(f"{name} cites unpinned {repo}")
        runnable = sum(any(not e.startswith("great-library:catalogs/") for e in d["evidence"]) for d in rows)
        level = 4 if runnable == len(rows) else 3 if runnable else 2 if any(d["evidence"] for d in rows) else 1
        if system["current_maturity"] != {"level": level, "label": LABELS[level], "subdomains": len(rows),
                                          "with_runnable_evidence": runnable}:
            found.append(f"{name} maturity does not match its evidence")
        targets = system["zero_token_compilation_targets"]
        if {t["kind"] for t in targets} != {"check", "drill", "runtime"}:
            found.append(f"{name} needs a check, a drill and a runtime target")
        found += [f"{name} targets missing shard {t['shard']}" for t in targets if "shard" in t and t["shard"] not in shard_ids]
        found += [f"{name} targets unknown home {t['home']}" for t in targets if t["home"] not in HOMES]
    return found


def bibliography_problems(doc, domains):
    found, ids = [], [e["id"] for e in doc["entries"]]
    if len(ids) != len(set(ids)):
        found.append("duplicate bibliography id")
    for e in doc["entries"]:
        extra = set(e) - FIELDS[e["type"]]
        missing = FIELDS[e["type"]] - set(e) - {"link_check"}
        if extra or missing:
            found.append(f"{e['id']} has the wrong fields: {sorted(extra | missing)}")
        if not e["domains"] or not set(e["domains"]) <= domains:
            found.append(f"{e['id']} has an unknown domain")
        links = [e.get("url", "https://")] + [w["url"] for w in e.get("publications", []) + e.get("references", [])]
        if not all(u.startswith("https://") for u in links):
            found.append(f"{e['id']} needs https links")
        if any(not e.get(k, True) for k in ("invariants", "practices", "publications", "references")):
            found.append(f"{e['id']} has an empty list")
    return found


class CoverageMap(unittest.TestCase):
    def setUp(self):
        self.doc = read("catalogs/os-coverage-map/os-map.json")
        self.shards = {s["id"] for shelf in SHELVES for s in shards.load(ROOT / "catalogs" / shelf / "shards").values()}

    def test_map_is_complete_and_has_one_owner_per_subdomain(self):
        self.assertEqual(map_problems(self.doc, self.shards), [])
        self.assertEqual(read("catalogs/os-coverage-map/manifest.json")["entries"], len(self.doc["systems"]))

    def test_planted_faults_are_named(self):
        def plant(change):
            doc = copy.deepcopy(self.doc)
            change(doc["systems"])
            return " ".join(map_problems(doc, self.shards))
        self.assertIn("listed twice", plant(lambda s: s[1]["subdomains"].append(s[0]["subdomains"][0])))
        self.assertIn("maturity does not match", plant(lambda s: s[2]["current_maturity"].update(level=5, label="drilled")))
        self.assertIn("unknown nobody", plant(lambda s: s[0]["subdomains"][0].update(owner="nobody")))
        self.assertIn("missing engines/none", plant(lambda s: s[0]["subdomains"][0]["evidence"].append("great-library:engines/none")))
        self.assertIn("missing shard", plant(lambda s: s[0]["zero_token_compilation_targets"][0].update(shard="gone")))
        self.assertIn("expected 13", plant(lambda s: s.pop()))


class Shelves(unittest.TestCase):
    def test_every_domain_has_a_contract_a_repository_and_reading(self):
        for shelf, size in (("security-os", 12), ("observability-sre-os", 11)):
            with self.subTest(shelf=shelf):
                active = shards.load(ROOT / "catalogs" / shelf / "shards").values()
                domains = {s["sub_pillar"].split("/")[1] for s in active}
                self.assertEqual(len(domains), size)
                entries = read(f"catalogs/{shelf}/entries.json")["entries"]
                tags = {t.removeprefix("domain:") for e in entries for t in e["tags"] if t.startswith("domain:")}
                self.assertEqual(tags, domains)
                bibliography = read(f"catalogs/{shelf}/bibliography.json")
                self.assertEqual(bibliography_problems(bibliography, domains), [])
                self.assertEqual({d for e in bibliography["entries"] for d in e["domains"]}, domains)

    def test_index_matches_the_shards(self):
        for shelf in SHELVES:
            groups = read(f"catalogs/{shelf}/index.json")["groups"]
            indexed = {e["id"]: e for g in groups for e in g["entries"]}
            active = {s["id"]: s for s in shards.load(ROOT / "catalogs" / shelf / "shards").values()}
            self.assertEqual(indexed, active, "run siso-shard-collect distill")

    def test_repositories_are_pinned_permissive_and_never_also_reference_only(self):
        for shelf in SHELVES:
            entries = read(f"catalogs/{shelf}/entries.json")["entries"]
            for e in entries:
                licence = e["citation"]["licence"]
                self.assertTrue(check.is_client_promotable(licence), e["id"])
                self.assertIn(f"spdx:{licence.lower()}", e["tags"])
                self.assertRegex(e["citation"]["commit"], r"^[0-9a-f]{40}$")
            readme = (ROOT / "catalogs" / shelf / "README.md").read_text()
            excluded = {m.lower() for m in re.findall(r"^\| `([^`]+/[^`]+)` \|", readme, re.M)}
            self.assertGreater(len(excluded), 10)
            self.assertEqual(excluded & {e["title"].lower() for e in entries}, set())

    def test_a_contact_field_or_unknown_domain_is_refused(self):
        doc = read("catalogs/security-os/bibliography.json")
        person = next(e for e in doc["entries"] if e["type"] == "author")
        person["contact"] = "none"
        person["domains"] = ["elsewhere"]
        found = " ".join(bibliography_problems(doc, {"appsec"}))
        self.assertIn("wrong fields: ['contact']", found)
        self.assertIn("unknown domain", found)

    def test_search_reaches_contracts_reading_and_the_map(self):
        asks = {"security-os": "webhook replay ledger approval", "observability-sre-os": "deadman silence delivery receipt",
                "os-coverage-map": "e-invoicing reconciliation chargebacks"}
        for shelf, ask in asks.items():
            hits = [h["where"] for h in library.find_filtered(ask, shelf=shelf)]
            self.assertTrue(any("/shards/" in h or "os-map.json#" in h for h in hits), hits)
        for hit in library.find_filtered("Ross Anderson economics", shelf="security-os", limit=1):
            self.assertIn("ross-anderson", hit["where"])
            self.assertIn("Why Cryptosystems Fail", library.opened(hit["where"]))


if __name__ == "__main__":
    unittest.main()
