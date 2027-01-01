"""Write web/index.html from the shelf manifests.   python3 web/build.py [--check]"""
import html
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "web" / "index.html"
REPO = "https://github.com/siso-os/great-library"
STATE = {"held-here": "Held here", "pointer": "A link", "template": "The form only"}
ORDER = [
    "god-questions", "ui-hub", "software-hub", "books", "declassified", "people-graph", "world-graph", "ideas",
    "architecture-patterns", "frontier-patterns", "merge-vcs", "formal-verif", "ast-gates", "dst-ci-sandbox", "rust-db-media", "frontier-labs", "sit-on-top-atlas", "vertical-atlas",
    "os-coverage-map", "security-os", "observability-sre-os",
    "compliance-privacy-os", "identity-auth-os", "finops-money-os", "game-studio",
]
CSS = """
:root{color-scheme:light dark;--ink:#1c1a17;--soft:#5d574e;--page:#faf8f4;--line:#ddd7cc;--link:#9a3d07}
@media(prefers-color-scheme:dark){:root{--ink:#f3efe8;--soft:#b3aca0;--page:#171512;--line:#38342d;--link:#ff9a5c}}
*{box-sizing:border-box}
body{margin:0;background:var(--page);color:var(--ink);font:17px/1.55 system-ui,sans-serif}
main{max-width:60rem;margin:0 auto;padding:clamp(2rem,6vw,5rem) 1rem}
h1{font-size:clamp(2.2rem,6vw,3.6rem);line-height:1.05;letter-spacing:-.03em;margin:0 0 1rem;text-wrap:balance}
.lead{max-width:38rem;margin:0 0 3rem;color:var(--soft);font-size:1.15rem}
ul{list-style:none;margin:0;padding:0;border-top:1px solid var(--line)}
li{display:grid;gap:.25rem 2rem;padding:1.25rem 0;border-bottom:1px solid var(--line)}
h2{font-size:1.2rem;margin:0}
li p{margin:0}
.meta{color:var(--soft);font-size:.95rem}
a{color:var(--link);text-underline-offset:.2em;display:inline-block;padding:.35rem 0}
a:focus-visible{outline:3px solid var(--link);outline-offset:3px}
footer{margin-top:2.5rem;color:var(--soft)}
@media(min-width:48rem){li{grid-template-columns:14rem 1fr}.meta{grid-column:2}}
"""


def page():
    rows = []
    for name in ORDER:
        m = json.loads((ROOT / "catalogs" / name / "manifest.json").read_text())
        e = {k: html.escape(str(m.get(k, ""))) for k in ("title", "what", "warning", "licence")}
        note = f" {e['warning']}" if e["warning"] else ""
        rows.append(f'<li><h2><a href="{REPO}/tree/main/catalogs/{name}">{e["title"]}</a></h2><p>{e["what"]}{note}</p>'
                    f'<p class="meta">{STATE[m["state"]]}. Licence: {e["licence"]}.</p></li>')
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>The Great Library</title>
<meta name="description" content="A public shelf of things worth looking up before you build.">
<style>{CSS}</style>
</head>
<body>
<main>
<h1>The Great Library</h1>
<p class="lead">Things worth looking up before you build. Read it while you build. Nothing you ship ever needs it.</p>
<ul>
{chr(10).join(rows)}
</ul>
<footer><a href="{REPO}">See the code and every source on GitHub</a></footer>
</main>
</body>
</html>
"""


if __name__ == "__main__":
    if sys.argv[1:] == ["--check"]:
        same = OUT.exists() and OUT.read_text() == page()
        print("web/index.html is up to date" if same else "web/index.html is out of date: run python3 web/build.py")
        sys.exit(0 if same else 1)
    OUT.write_text(page())
    print(f"wrote {OUT.relative_to(ROOT)}")
