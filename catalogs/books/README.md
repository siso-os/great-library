# Books

An index over 79,071 public-domain books from Project Gutenberg: who wrote what, when they lived, what it is about, and where the text is. This shelf
holds the method. The databases are [downloads](https://github.com/siso-os/siso-book-library/releases).

## Get the index

```bash
curl -LO https://github.com/siso-os/siso-book-library/releases/download/index-v1/books.sqlite.gz
gunzip books.sqlite.gz
```

## Read one book by byte range

Every book sits in a large archive at a known offset, so you can fetch one without downloading the rest. `locator.sqlite`, in the same downloads,
gives the archive, offset and length for each book number.

```bash
curl -r "$OFFSET-$((OFFSET+LENGTH-1))" -L https://github.com/siso-os/siso-book-library/releases/download/payload-v1/gutenberg-001.tar | gunzip
```

## What is here

- [manifests/schemas](manifests/schemas): what a book source must say about itself.
- [index/tier_queries.sql](index/tier_queries.sql): the reading lists.
- [docs](docs): the contracts for sources, text and people.
- The builders: [engines/books](../../engines/books/README.md).
