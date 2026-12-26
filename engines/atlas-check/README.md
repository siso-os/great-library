# Atlas check

`many.py` runs one test command many times at once and counts which tests fall over.

```bash
python3 engines/atlas-check/many.py 100 8 python3 -m unittest tests/test_x.py
```

The Atlas collectors for books, people and repositories are not here. They read private stores, so they were held out.
