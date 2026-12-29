#!/usr/bin/env python3
"""Count every collection from its published source and write the table into a page.

    python3 engines/library/holdings.py                      # print the table
    python3 engines/library/holdings.py --write README.md    # rewrite the block between the markers, then check links
    python3 engines/library/holdings.py --check README.md    # fail on a dead link

This is the one script here that uses the network. A source that does not answer, or a number that has moved
out of its field, stops the run: a page keeps its old dated count rather than gain a guessed one.
`--only a,b` picks rows. `--extra rows.json` adds rows of your own: a list of
{"id", "name", "what", "page", "command"}, where the command prints the count.
"""

import argparse
import datetime
import json
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
START, END = "<!-- holdings:start -->", "<!-- holdings:end -->"
AGENT = {"User-Agent": "great-library-holdings"}

SITE = "https://library.sisolabs.space"
INDEX = SITE + "/indexes/index.json"
UI = "https://ui.sisolabs.space"
SOFTWARE = "https://software.sisolabs.space"
SOURCE = "https://source.sisolabs.space"
GL = "https://github.com/siso-os/great-library"
BEDROCK = "https://github.com/siso-os/siso-ecosystem"
BEDROCK_REVISION = next(source["commit"] for source in json.loads((ROOT / "SOURCES.json").read_text())["sources"]
                        if source["id"] == "siso-ecosystem")
BEDROCK_RAW = f"https://raw.githubusercontent.com/siso-os/siso-ecosystem/{BEDROCK_REVISION}/"


def fetch(url, method="GET"):
    request = urllib.request.Request(url, headers=AGENT, method=method)
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read()


class Sources:
    """Each source is read once per run."""

    def __init__(self):
        self.seen = {}

    def text(self, url):
        if url not in self.seen:
            self.seen[url] = fetch(url).decode()
        return self.seen[url]

    def data(self, url):
        return json.loads(self.text(url))

    def held(self, key):
        return next(row["n"] for row in self.data(INDEX)["held"] if row["id"] == key)

    def shelf(self, key):
        facts = json.loads((ROOT / "site-facts.json").read_text())
        return next(row["value"] for row in facts["counts"] if row["id"] == key)


def ui_parts(s):
    found = re.search(r"([\d,]+) interface parts you can install now, of the ([\d,]+) we know", s.text(UI + "/llms.txt"))
    libraries = s.data(UI + "/data/stats.json")["libraries"]
    return f"{found[2]} parts seen from {libraries:,} libraries. {found[1]} install today"


def software(s):
    d = s.data(SOFTWARE + "/d/stats.json")
    return f"{d['paid']:,} paid products, {d['open']:,} open source projects, {d['checked']:,} compared one by one"


def talks(s):
    d = s.data(SOURCE + "/api/index.json")["counts"]
    return f"{d['talks']:,} talks read into {d['claims']:,} quoted points"


# id, name, what it answers, page a reader opens, count
ROWS = [
    ("ui-parts", "Screen parts", "which component to take, with its licence and install line", UI + "/browse", ui_parts),
    ("looks", "Design looks", "how well-known products set colour, corners and type", GL + "/blob/main/catalogs/ui-hub/looks.json",
     lambda s: f"{s.shelf('catalogs.ui_hub.looks_held_here'):,} looks"),
    ("software", "Software, paid and free", "what can replace a paid product, and what you lose", SOFTWARE + "/", software),
    ("jobs", "Jobs software does", "what each kind of software is for", SOFTWARE + "/jobs",
     lambda s: f"{s.held('software-jobs'):,} jobs"),
    ("repos", "GitHub projects", "who has already built it", SITE + "/repos/",
     lambda s: f"{s.held('repos'):,} with 10 stars or more. {s.held('rated-repos'):,} rated"),
    ("companies", "Companies", "who exists and who owns whom", "https://companies.sisolabs.space/",
     lambda s: f"{s.held('companies'):,} companies, {s.held('company-links'):,} ownership links"),
    ("indexes", "Public indexes of the world", "where the world keeps its lists", SITE + "/indexes/",
     lambda s: f"{s.held('public-indexes'):,} public lists found. {len(s.data(INDEX)['held']):,} rows of our own lists"),
    ("world-graph", "World Graph data map", "which public dataset answers a question", SITE + "/data/",
     lambda s: f"{len(s.data(SITE + '/data/sources.json')['sources']):,} data sources mapped"),
    ("books", "Books", "who wrote what, and where the text is", GL + "/tree/main/catalogs/books",
     lambda s: f"{s.held('gutenberg'):,} public-domain books indexed, {s.held('book-texts'):,} with full text"),
    ("book-graph", "Book graph", "how books, authors and ideas connect", GL + "/tree/main/catalogs/books",
     lambda s: "Planned. Not built yet"),
    ("talks", "Engineers' and founders' talks", "what they said, linked to the second", SOURCE + "/", talks),
    ("lauren-tan", "Lauren Tan's talks", "how to run large teams of coding agents", SOURCE + "/p/poteto/",
     lambda s: "{talks:,} talks, {claims_total:,} points".format(**s.data(SOURCE + "/api/person/poteto.json"))),
    ("industries", "Industries studied", "how a trade works and where software is missing", SITE + "/industries/",
     lambda s: f"{s.held('industries'):,} industries. A full workflow exists for only some"),
    ("models", "AI models", "which model to buy and at what price", "https://models.sisolabs.space/",
     lambda s: f"{s.held('ai-models'):,} models tested, {s.held('ai-prices'):,} priced"),
    ("agent-tools", "Agent tools and lessons", "what works when agents do the work", "https://agents.sisolabs.space/",
     lambda s: f"{s.held('agent-tools'):,} tools judged, {s.held('agent-answers'):,} answers"),
    ("scars", "Bedrock's scars", "mistakes already made, each turned into a lesson", f"{BEDROCK}/blob/{BEDROCK_REVISION}/SCARS.json",
     lambda s: f"{len(s.data(BEDROCK_RAW + 'SCARS.json')['scars']):,} scars, {len(s.data(BEDROCK_RAW + 'rules.json')['rules']):,} enforced rules"),
    ("architecture-patterns", "Architecture patterns", "which contract to use and how to test it",
     GL + "/tree/main/catalogs/architecture-patterns",
     lambda s: f"{s.shelf('catalogs.architecture_patterns.entries_held_here'):,} patterns"),
    ("frontier-patterns", "Frontier patterns", "which proposals to test across the four pillars",
     GL + "/tree/main/catalogs/frontier-patterns",
     lambda s: f"{s.shelf('catalogs.frontier_patterns.entries_held_here'):,} shards"),
    ("questions", "God Questions", "what is still unsolved in engineering", GL + "/tree/main/catalogs/god-questions",
     lambda s: f"{s.shelf('catalogs.god_questions.total_held_here'):,} questions"),
    ("labs", "Frontier lab code", "what the best labs have published", GL + "/tree/main/catalogs/frontier-labs",
     lambda s: f"{s.shelf('catalogs.frontier_labs.entries_held_here'):,} repositories"),
    ("atlas", "Sit-on-top sources", "what to build on instead of rebuilding", GL + "/tree/main/catalogs/sit-on-top-atlas",
     lambda s: f"{s.shelf('catalogs.sit_on_top_atlas.entries_held_here'):,} permissive sources"),
    ("security", "Security holes", "which holes are being used now", "https://radar.sisolabs.space/",
     lambda s: f"{s.held('exploited'):,} exploited holes listed"),
    ("languages", "Languages and toolchains", "what to write it in", "https://languages.sisolabs.space/",
     lambda s: f"{s.held('coding-languages'):,} languages, {s.held('frameworks'):,} frameworks and toolchains"),
]


def extra_rows(path):
    def counter(command):
        return lambda s: subprocess.run(command, shell=True, check=True, capture_output=True, text=True).stdout.strip()

    return [(r["id"], r["name"], r["what"], r["page"], counter(r["command"])) for r in json.loads(Path(path).read_text())]


def table(rows, today, sources=None):
    sources = sources or Sources()
    lines = [f"Counted {today} by `engines/library/holdings.py` in [Great Library]({GL}).", "",
             "| Collection | What it answers | Held today |", "|---|---|---|"]
    for _, name, what, page, count in rows:
        value = count(sources)
        if not value:
            raise ValueError(f"{name}: the source gave no count")
        lines.append(f"| [{name}]({page}) | {what[0].upper()}{what[1:]} | {value} |")
    return "\n".join(lines)


def rewrite(text, block):
    if text.count(START) != 1 or text.count(END) != 1 or text.index(START) > text.index(END):
        raise ValueError(f"the page needs one {START} before one {END}")
    return text[: text.index(START) + len(START)] + "\n" + block + "\n" + text[text.index(END):]


def links(text):
    text = re.sub(r"```.*?```", "", text, flags=re.S)
    return sorted(set(re.findall(r"\]\(([^)\s]+)\)", text) + re.findall(r'(?:href|src|srcset)="([^"\s]+)"', text)))


def alive(url):
    for method in ("HEAD", "GET"):
        try:
            fetch(url, method)
            return True
        except urllib.error.HTTPError as error:
            if method == "GET":
                # A site that refuses scripts still has the page.
                return error.code in (403, 429, 999)
        except OSError:
            if method == "GET":
                return False


def dead_links(page, online=alive):
    page = Path(page)
    found = []
    for link in links(page.read_text()):
        if link.startswith(("#", "mailto:")):
            continue
        if link.startswith(("http://", "https://")):
            if not online(link):
                found.append(link)
        elif not (page.parent / link.split("#")[0]).exists():
            found.append(link)
    return found


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--write", metavar="PAGE")
    parser.add_argument("--check", metavar="PAGE")
    parser.add_argument("--only")
    parser.add_argument("--extra")
    args = parser.parse_args(argv)
    if not args.check:
        rows = ROWS + (extra_rows(args.extra) if args.extra else [])
        if args.only:
            by_id = {row[0]: row for row in rows}
            rows = [by_id[key] for key in args.only.split(",")]
        block = table(rows, datetime.date.today().isoformat())
        if not args.write:
            print(block)
            return 0
        page = Path(args.write)
        page.write_text(rewrite(page.read_text(), block))
    page = args.check or args.write
    dead = dead_links(page)
    for link in dead:
        print(f"dead link in {page}: {link}", file=sys.stderr)
    print(f"{page}: {len(dead)} dead links")
    return 1 if dead else 0


if __name__ == "__main__":
    sys.exit(main())
