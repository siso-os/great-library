"""Check anonymous quotations against source text and publish verified evidence."""

import argparse
import json
import re
from html import escape
from http.client import HTTPException
from pathlib import Path
from urllib.parse import unquote, urlsplit

FIELDS = {"url", "quote", "verdict"}
IDENTIFIER = re.compile(r"@\w|\+?\d(?:[ .()-]*\d){8,}")
PROFILE = re.compile(r"/(?:u|users?|profiles?|authors?)/|[?&](?:user(?:name)?|author|email|handle|phone)=", re.I)


def anonymous_text(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("expected non-empty text")
    if IDENTIFIER.search(value):
        raise ValueError("remove handles and personal identifiers")
    return value


def check_verdict(row, *, checked=False):
    """Permit only public evidence fields. Do not echo rejected data in errors."""
    if not isinstance(row, dict) or row.keys() - FIELDS - ({"seen"} if checked else set()):
        raise ValueError("unexpected field in anonymous evidence")
    url = row.get("url")
    if not isinstance(url, str) or re.search(r'[\s\\<>"\x00-\x1f]', url):
        raise ValueError("expected a public HTTP(S) URL")
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        raise ValueError("invalid source URL") from None
    decoded = unquote(url)
    if (parts.scheme not in ("http", "https") or not parts.hostname or parts.username is not None
            or port == 0 or "@" in decoded or PROFILE.search(decoded)):
        raise ValueError("expected an anonymous HTTP(S) URL")
    anonymous_text(row.get("quote"))
    if "verdict" in row:
        anonymous_text(row["verdict"])


def verify_quotes(quotes, sources):
    """Resolve each URL once from a mapping or callable returning plain text or None."""
    cache = {}
    results = []
    for row in quotes:
        check_verdict(row)
        url = row["url"]
        if url not in cache:
            try:
                text = sources(url) if callable(sources) else sources.get(url)
            except (OSError, HTTPException, UnicodeError):
                text = None
            if text is not None and not isinstance(text, str):
                raise ValueError("source must be text or null")
            cache[url] = text
        text = cache[url]
        seen = None if text is None else row["quote"] in text
        results.append(dict(row, seen=seen))
    return results


STYLE = """
:root{color-scheme:light dark;--paper:#faf8f4;--ink:#1c1a17;--rule:#ddd7cc;--link:#9a3d07}
@media(prefers-color-scheme:dark){
 :root{--paper:#171512;--ink:#f3efe8;--rule:#38342d;--link:#ff9a5c}
}
body{margin:auto;padding:clamp(2rem,6vw,5rem) 1rem;max-width:44rem;overflow-wrap:anywhere;
 background:var(--paper);color:var(--ink);font:1.05rem/1.55 system-ui,sans-serif}
h1{font-size:clamp(2rem,6vw,3.5rem);line-height:1.1;letter-spacing:-.03em;margin:0}
article{border-top:1px solid var(--rule);padding:1.5rem 0}
h2{font-size:1.1rem;margin:0}
blockquote{margin:1rem 0;font:1.35rem/1.5 Georgia,serif;white-space:pre-wrap}
a{display:inline-block;max-width:100%;padding:.7rem 0;color:var(--link);text-underline-offset:.2em}
a:focus-visible{outline:3px solid;outline-offset:3px}
"""


def render_page(title, verified):
    """Publish only rows that passed verification. The caller supplies verify_quotes output."""
    heading = escape(anonymous_text(title))
    articles = []
    for number, row in enumerate(verified, 1):
        check_verdict(row, checked=True)
        if row.get("seen") is not True:
            raise ValueError(f"citation {number} is unverified")
        url = escape(row["url"])
        verdict = escape(row.get("verdict", f"Evidence {number}"))
        articles.append(f'<article id="evidence-{number}"><h2>{verdict}</h2>'
                        f'<blockquote cite="{url}">{escape(row["quote"])}</blockquote>'
                        f'<a href="{url}" rel="noreferrer">[{number}] {url}</a></article>')
    if not articles:
        raise ValueError("no evidence to publish")
    count = len(articles)
    summary = "1 excerpt matched" if count == 1 else f"{count} excerpts matched"
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{heading}</title>
<style>{STYLE}</style>
</head>
<body>
<main>
<h1>{heading}</h1>
<p>{summary} the supplied source text.</p>
{chr(10).join(articles)}
</main>
</body>
</html>
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("--out", type=Path, help="write HTML only if every quote matches")
    args = parser.parse_args()
    try:
        data = json.loads(args.input.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or set(data) != {"title", "quotes", "sources"}:
            raise ValueError("expected title, quotes and sources")
        if not isinstance(data["quotes"], list) or not isinstance(data["sources"], dict):
            raise ValueError("expected a quotes list and sources object")
        anonymous_text(data["title"])
        verified = verify_quotes(data["quotes"], data["sources"])
        print(json.dumps(verified, sort_keys=True, ensure_ascii=False))
        if args.out:
            page = render_page(data["title"], verified)
            args.out.write_text(page, encoding="utf-8")
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
