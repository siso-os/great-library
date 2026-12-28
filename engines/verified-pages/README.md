# Verified pages

Check exact excerpts against saved plain text and produce a standalone HTML report.
Run this example from the repository root with Python 3.11 or later.

```sh
mkdir -p scratch
cat > scratch/report.json <<'JSON'
{
  "title": "Coffee shop inventory",
  "quotes": [
    {"url":"https://example.org/stock","verdict":"Weigh each batch","quote":"Count by weight."},
    {"url":"https://example.org/orders","verdict":"Check the receipt","quote":"Record each delivery."}
  ],
  "sources": {
    "https://example.org/stock": "Instructions. Count by weight. Record totals.",
    "https://example.org/orders": "Record each delivery."
  }
}
JSON
python3 engines/verified-pages/verify.py scratch/report.json --out scratch/report.html
```

The CLI prints checked rows as JSON. Omit `--out` to inspect the evidence alone.
Each row requires an HTTP(S) URL and a nonblank quote. A verdict is optional.
Case, punctuation, Unicode and whitespace must match exactly.

| `seen` | Meaning |
|---|---|
| `true` | The source contains the excerpt verbatim |
| `false` | The source was available and the excerpt was absent |
| `null` | The source was unavailable, absent from the mapping or explicitly null |

With `--out`, empty or unverified evidence exits nonzero and leaves any previous file untouched.
Each published excerpt links to its source. A match establishes the wording only.
Review conclusions and source quality separately.

In Python, `verify_quotes(quotes, sources)` also accepts a callable that returns plain text
or `None` for each URL. It looks up each URL once. Fetch errors such as timeouts count as
unavailable. Supply `None` for blocked pages. Pass the returned rows to `render_page(title, verified)`.
The CLI always rechecks raw quotes and rejects supplied `seen` flags.

Use anonymized excerpts and public document links. The checker rejects additional fields,
including author and contact metadata, and detects common handles and profile URLs.
Review free text and URLs for identifying details before saving input. The report includes
only the title, verdicts, quotes and citations.
