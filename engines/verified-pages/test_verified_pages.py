import json
import subprocess
import sys
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path
from unittest.mock import Mock

from verify import check_verdict, render_page, verify_quotes

URL = "https://example.org/stock?item=beans&unit=kg"
ROW = {"url": URL, "quote": "Count by weight.", "verdict": "Weigh each batch"}


class Citations(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []
        self.cites = []
        self.tags = []

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        if tag == "a":
            self.links.append(dict(attrs)["href"])
        if tag == "blockquote":
            self.cites.append(dict(attrs)["cite"])


class EvidenceTests(unittest.TestCase):
    def test_match_is_verbatim_and_does_not_mutate_input(self):
        fetch = Mock(return_value="Instructions. Count by weight. Record totals.")
        rows = [ROW, dict(ROW, quote="Count by volume."), dict(ROW, quote="Count  by weight."),
                dict(ROW, quote="count by weight.")]
        checked = verify_quotes(rows, fetch)
        self.assertIs(checked[0]["seen"], True)
        for result in checked[1:]:
            self.assertIs(result["seen"], False)
        fetch.assert_called_once_with(URL)
        self.assertNotIn("seen", ROW)

    def test_unavailable_is_distinct_from_reachable_empty(self):
        for sources in ({}, {URL: None}, Mock(side_effect=TimeoutError), Mock(side_effect=OSError)):
            with self.subTest(sources=sources):
                result = verify_quotes([ROW], sources)
                self.assertIsNone(result[0]["seen"])
                self.assertIsNone(json.loads(json.dumps(result))[0]["seen"])
        self.assertIs(verify_quotes([ROW], {URL: ""})[0]["seen"], False)

    def test_url_is_mandatory_and_web_only(self):
        missing = dict(ROW)
        del missing["url"]
        with self.assertRaises(ValueError):
            check_verdict(missing)
        for url in ("", None, "/stock", "https:///path", "javascript:void(0)", "https://bad url",
                    "https://example.org:bad", "https://example.org/\n"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                verify_quotes([dict(ROW, url=url)], {})

    def test_no_poster_metadata_or_embedded_handles(self):
        for field in ("author", "handle", "poster", "username", "email", "phone", "metadata"):
            with self.subTest(field=field), self.assertRaises(ValueError):
                verify_quotes([{**ROW, field: "@example"}], {})
        for changes in ({"quote": "Ask @example"}, {"verdict": "Contact desk@example.org"},
                        {"url": "https://example.org/%40example"},
                        {"url": "https://example.org/profile/example"},
                        {"url": "https://example.org/stock?username=example"},
                        {"url": "https://name@example.org/stock"}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                verify_quotes([{**ROW, **changes}], {})
        with self.assertRaises(ValueError):
            render_page("@example", [dict(ROW, seen=True)])

    def test_empty_quote_and_preasserted_match_are_rejected(self):
        for changes in ({"quote": "  "}, {"quote": None}, {"seen": True}, {"verdict": ""}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                verify_quotes([{**ROW, **changes}], {URL: ROW["quote"]})

    def test_page_fails_closed(self):
        for rows in ([], [ROW], [dict(ROW, seen=True, author="example")],
                     [dict(ROW, seen=True), dict(ROW, seen=None)], [dict(ROW, seen=False)],
                     [dict(ROW, seen=1)], [dict(ROW, seen="true")]):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                render_page("Inventory", rows)

    def test_each_citation_survives_escaping(self):
        second = {"url": "https://example.org/orders", "quote": "<script> & café",
                  "verdict": "Price < cost"}
        rows = [ROW, second, ROW]
        verified = verify_quotes(rows, {r["url"]: r["quote"] for r in rows})
        page = render_page("Orders & stock", verified)
        self.assertEqual(page, render_page("Orders & stock", verified))
        parsed = Citations()
        parsed.feed(page)
        self.assertEqual(parsed.links, [r["url"] for r in rows])
        self.assertEqual(parsed.cites, parsed.links)
        self.assertNotIn("script", parsed.tags)
        self.assertIn("Orders &amp; stock", page)
        self.assertIn("&lt;script&gt; &amp; café", page)
        self.assertIn("Price &lt; cost", page)

    def test_cli_only_writes_on_success(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "report.json"
            out = path.with_suffix(".html")
            command = [sys.executable, Path(__file__).with_name("verify.py"), path, "--out", out]
            for text, expected in ((None, None), ("No match", False), (ROW["quote"], True)):
                data = {"title": "Stock", "quotes": [ROW], "sources": {URL: text}}
                path.write_text(json.dumps(data), encoding="utf-8")
                result = subprocess.run(command, capture_output=True)
                self.assertIs(json.loads(result.stdout)[0]["seen"], expected)
                self.assertEqual(result.returncode == 0, expected is True)
                self.assertEqual(out.exists(), expected is True)
            self.assertIn(ROW["quote"], out.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
