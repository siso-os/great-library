# Books engine

Builds the book index and its release files from two manifests. The contracts are on [the shelf](../../catalogs/books/README.md).

```bash
cd engines/books
curl -O https://www.gutenberg.org/cache/epub/feeds/pg_catalog.csv
python3 scripts/build_books_module.py --csv pg_catalog.csv --db books.sqlite --retrieved-at "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
python3 -m unittest discover -s tests
```
